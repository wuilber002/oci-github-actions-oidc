import base64
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('runner', REPO / 'labs/upst/scripts/validate.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(json.dumps(data).encode())


class RunnerTests(unittest.TestCase):
    def env(self, kind):
        return dict(LAB_KIND=kind, OCI_DOMAIN_URL='https://idcs-fixture.identity.oraclecloud.com',
            OCI_CLIENT_ID='test-client', OCI_CLIENT_SECRET='sensitive-secret+value', OIDC_AUDIENCE='test-audience',
            EXPECTED_REPOSITORY='test-owner/test-repo', GITHUB_REPOSITORY='test-owner/test-repo',
            EXPECTED_BRANCH='main', GITHUB_REF='refs/heads/main', OCI_SERVICE_USER_ID='service-id',
            OCI_SCOPE='urn:opc:idm:__myscopes__', OCI_REGION='us-ashburn-1',
            OCI_NAMESPACE='testnamespace', OCI_BUCKET='test-bucket', OCI_SERVICE_USER_OCID='ocid1.user.oc1..fixture',
            ACTIONS_ID_TOKEN_REQUEST_URL='https://github.example/oidc?x=1', ACTIONS_ID_TOKEN_REQUEST_TOKEN='request-secret')

    def test_oauth_exchanges_real_subject_and_calls_users_with_bearer(self):
        calls = []
        def request(req, timeout):
            calls.append(req)
            return Response([{'value': 'github.jwt.value'}, {'access_token': 'sensitive-access-token'}, {'id': 'service-id'}][len(calls)-1])
        output = io.StringIO()
        with patch.dict(os.environ, self.env('oauth'), clear=True), patch.object(runner.urllib.request, 'build_opener', return_value=SimpleNamespace(open=request)), contextlib.redirect_stdout(output):
            runner.main()
        body = parse_qs(calls[1].data.decode())
        self.assertEqual(body['requested_token_type'], ['urn:ietf:params:oauth:token-type:access_token'])
        self.assertEqual(body['subject_token'], ['github.jwt.value'])
        self.assertNotIn('public_key', body)
        self.assertIn('/admin/v1/Users/service-id?attributes=id,userName', calls[2].full_url)
        self.assertEqual(calls[2].get_header('Authorization'), 'Bearer sensitive-access-token')
        self.assertEqual(base64.b64decode(calls[1].get_header('Authorization').split()[1]).decode(), 'test-client:sensitive-secret%2Bvalue')
        visible = '\n'.join(line for line in output.getvalue().splitlines() if not line.startswith('::add-mask::'))
        self.assertNotIn('sensitive-', visible)
        self.assertIn('GetUser retornou HTTP 200', visible)

    def test_upst_key_matches_sdk_signer_and_subject(self):
        import oci
        from cryptography.hazmat.primitives import serialization
        claims = base64.urlsafe_b64encode(json.dumps({'sub': 'ocid1.user.oc1..fixture'}).encode()).decode().rstrip('=')
        token = 'e30.' + claims + '.signature'
        calls, clients = [], []
        def request(req, timeout):
            calls.append(req)
            return Response({'value': 'github.jwt.value'} if len(calls) == 1 else {'token': token})
        original = oci.object_storage.ObjectStorageClient
        def client(*args, **kwargs):
            real = original(*args, **kwargs)
            clients.append(real)
            real.list_objects = lambda **kw: SimpleNamespace(status=200, data=SimpleNamespace(objects=[]))
            return real
        with patch.dict(os.environ, self.env('upst'), clear=True), patch.object(runner.urllib.request, 'build_opener', return_value=SimpleNamespace(open=request)), patch.object(oci.object_storage, 'ObjectStorageClient', side_effect=client), contextlib.redirect_stdout(io.StringIO()):
            runner.main()
        body = parse_qs(calls[1].data.decode())
        self.assertEqual(body['requested_token_type'], ['urn:oci:token-type:oci-upst'])
        public = clients[0].base_client.signer.private_key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.assertEqual(body['public_key'], [base64.b64encode(public).decode()])

    def test_negative_rejection_does_not_call_resource(self):
        for case in ('wrong-audience', 'bad-secret'):
            with self.subTest(case=case):
                env = dict(self.env('oauth'), TEST_CASE=case)
                calls = []
                def request(req, timeout):
                    calls.append(req)
                    if len(calls) == 1:
                        self.assertEqual('audience=test-audience-invalid' in req.full_url, case == 'wrong-audience')
                        return Response({'value': 'github.jwt.value'})
                    raise HTTPError(req.full_url, 401, 'rejected', {}, None)
                output = io.StringIO()
                with patch.dict(os.environ, env, clear=True), patch.object(runner.urllib.request, 'build_opener', return_value=SimpleNamespace(open=request)), contextlib.redirect_stdout(output):
                    runner.main()
                self.assertEqual(len(calls), 2)
                self.assertIn('Teste negativo aprovado', output.getvalue())

    def test_unexpected_acceptance_fails_negative_test(self):
        calls = []
        def request(req, timeout):
            calls.append(req)
            return Response({'value': 'github.jwt.value'} if len(calls) == 1 else {'access_token': 'unexpected-token'})
        with patch.dict(os.environ, dict(self.env('oauth'), TEST_CASE='wrong-audience'), clear=True), patch.object(runner.urllib.request, 'build_opener', return_value=SimpleNamespace(open=request)), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(SystemExit, 'troca foi aceita'):
                runner.main()

    def test_wrong_branch_stops_before_network(self):
        with patch.dict(os.environ, dict(self.env('oauth'), GITHUB_REF='refs/heads/other'), clear=True), patch.object(runner.urllib.request, 'build_opener') as opener:
            with self.assertRaisesRegex(SystemExit, 'branch diferente'):
                runner.main()
            opener.assert_not_called()


if __name__ == '__main__':
    unittest.main()
