import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs


ROOT = Path(__file__).resolve().parents[1] / 'labs/rpst/aidp'
spec = importlib.util.spec_from_file_location('aidp_exchange', ROOT / 'scripts/exchange_rpst.py')
exchange = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exchange)


class Response(io.BytesIO):
    def __init__(self, body):
        super().__init__(json.dumps(body).encode())


class AidpExchangeTests(unittest.TestCase):
    def test_exchange_creates_restricted_cli_profile(self):
        calls = []

        def open_request(request, timeout):
            calls.append(request)
            return Response({'value': 'github.jwt.value'} if len(calls) == 1 else {'token': 'rpst.jwt.value'})

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / 'github-output'
            env = {
                'OCI_REGION': 'sa-saopaulo-1',
                'OCI_TENANCY_OCID': 'ocid1.tenancy.oc1..test',
                'OCI_AIDP_ID': 'ocid1.test.oc1..aidp',
                'OCI_DOMAIN_URL': 'https://idcs-test.identity.oraclecloud.com:443',
                'OCI_CLIENT_ID': 'client-test',
                'OCI_CLIENT_SECRET': 'secret-test-value',
                'EXPECTED_REPOSITORY': 'test-owner/test-repo',
                'EXPECTED_BRANCH': 'main',
                'OIDC_AUDIENCE': 'aidp-test',
                'OCI_RES_TYPE': 'githubactions',
                'GITHUB_REPOSITORY': 'test-owner/test-repo',
                'GITHUB_REF': 'refs/heads/main',
                'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token',
                'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'request-token',
                'RUNNER_TEMP': str(root),
                'GITHUB_OUTPUT': str(output),
            }
            log = io.StringIO()
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(exchange.urllib.request, 'build_opener',
                                 return_value=SimpleNamespace(open=open_request)), \
                    contextlib.redirect_stdout(log):
                exchange.main()

            outputs = dict(line.split('=', 1) for line in output.read_text().splitlines())
            self.assertEqual(outputs['oci_config_profile'], 'RPST')
            self.assertEqual(outputs['oci_region'], 'sa-saopaulo-1')
            self.assertEqual(outputs['oci_aidp_id'], 'ocid1.test.oc1..aidp')
            for name in ('oci_config_file', 'oci_security_token_file', 'oci_private_key_file'):
                created = Path(outputs[name])
                self.assertTrue(created.is_file())
                self.assertEqual(stat.S_IMODE(created.stat().st_mode), 0o600)
            self.assertIn('security_token_file=' + outputs['oci_security_token_file'],
                          Path(outputs['oci_config_file']).read_text())
            self.assertIn('key_file=' + outputs['oci_private_key_file'],
                          Path(outputs['oci_config_file']).read_text())
            self.assertEqual(Path(outputs['oci_security_token_file']).read_text(), 'rpst.jwt.value\n')
            private_key = Path(outputs['oci_private_key_file']).read_text()
            self.assertNotIn('BEGIN PRIVATE KEY', log.getvalue())
            self.assertNotIn(private_key.splitlines()[1], log.getvalue())
            request_body = parse_qs(calls[1].data.decode())
            self.assertEqual(request_body['requested_token_type'], ['urn:oci:token-type:oci-rpst'])
            visible = '\n'.join(line for line in log.getvalue().splitlines()
                                if not line.startswith('::add-mask::'))
            self.assertNotIn('secret-test-value', visible)
            self.assertNotIn('rpst.jwt.value', visible)


class AidpSharedPolicyTests(unittest.TestCase):
    def test_shared_policy_configuration_is_safe_and_the_template_is_rendered(self):
        context = {
            'compartment_ocid': 'ocid1.compartment.oc1..test',
            'domain_ocid': 'ocid1.domain.oc1..test',
            'repository': 'test-owner/test-repo',
            'repository_id': '12345',
            'workflow_ref': 'test-owner/test-repo/.github/workflows/oci-aidp-rpst.yml@refs/heads/main',
        }
        rendered = subprocess.run(
            ['jq', '-f', str(ROOT / 'scripts/render.jq')],
            input=json.dumps(context), text=True, capture_output=True, check=True,
        ).stdout
        self.assertIn('ocid1.compartment.oc1..test', rendered)
        self.assertIn("request.principal.ext_repository_id = '12345'", rendered)
        self.assertNotIn(r'\($c.', rendered)

        configure = (ROOT / 'scripts/configure.sh').read_text()
        cleanup = (ROOT / 'scripts/cleanup.sh').read_text()
        example = (ROOT / 'config/lab.env.example').read_text()
        self.assertIn('OCI_EXISTING_POLICY_OCID=', example)
        self.assertIn('--if-match "$POLICY_ETAG"', configure)
        self.assertIn('policy_mode shared', configure)
        self.assertIn('policy_mode shared_preexisting', configure)
        self.assertIn('Retomando estado anterior com uma policy compartilhada', configure)
        self.assertIn('policy_statement_removed', cleanup)
        self.assertIn('--if-match "$policy_etag"', cleanup)
        self.assertIn('"$POLICY_MODE" == created', cleanup)
        self.assertIn('"$POLICY_MODE" == shared', cleanup)


if __name__ == '__main__':
    unittest.main()
