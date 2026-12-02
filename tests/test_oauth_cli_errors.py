import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO=Path(__file__).resolve().parents[1]


class SafeCliErrorsTests(unittest.TestCase):
    def setUp(self):
        previous=Path.cwd()
        self.addCleanup(os.chdir,previous)
        spec=importlib.util.spec_from_file_location('oauth_safe_error_manager',REPO/'labs/oauth/scripts/manage.py')
        self.manager=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.manager)

    def test_structured_error_shows_actionable_fields_only(self):
        error={'status':400,'code':'InvalidAttribute','message':'Invalid serviceUser attribute.',
            'opc-request-id':'request-123','headers':{'Authorization':'Bearer hidden-header'},
            'request_body':{'clientSecret':'hidden-response-secret'}}
        result=SimpleNamespace(returncode=1,stdout='',stderr='ServiceError:\n'+json.dumps(error))
        with patch.object(self.manager.subprocess,'run',return_value=result):
            with self.assertRaises(RuntimeError) as caught:
                self.manager.call('oci',['identity-domains','user','create'])
        text=str(caught.exception)
        for expected in ('HTTP 400','InvalidAttribute','serviceUser','request-123','Como corrigir'):
            self.assertIn(expected,text)
        self.assertNotIn('hidden-header',text)
        self.assertNotIn('hidden-response-secret',text)

    def test_message_masks_credentials_and_private_keys(self):
        self.manager.remember_secret('test-app-secret-123456789')
        message='serviceUser rejected; test-app-secret-123456789; Bearer abcdefghijklmnop; '
        message+='-----BEGIN PRIVATE KEY-----\nprivate-material\n-----END PRIVATE KEY-----; '
        message+='eyJhbGciOiJSUzI1NiJ9.abcdefghijklmno.pqrstuvwxyz12345; cli-private-material'
        with patch.dict(os.environ,{'OCI_CLI_KEY_CONTENT':'cli-private-material'},clear=True):
            text=self.manager.oci_error_details(json.dumps({'status':400,'message':message}))
        for forbidden in ('test-app-secret-123456789','abcdefghijklmnop','private-material','eyJhbGci','cli-private-material'):
            self.assertNotIn(forbidden,text)
        self.assertIn('serviceUser rejected',text)

    def test_github_stderr_remains_hidden(self):
        result=SimpleNamespace(returncode=1,stdout='',stderr='unexpected secret in stderr')
        with patch.object(self.manager.subprocess,'run',return_value=result):
            with self.assertRaises(RuntimeError) as caught:
                self.manager.call('gh',['secret','set','OAUTH_CLIENT_SECRET'],payload='secret')
        self.assertNotIn('unexpected secret',str(caught.exception))

    def test_cli_usage_error_is_actionable(self):
        text=self.manager.oci_error_details('Usage: oci identity-domains user create\nError: Missing option(s) --schemas.\n')
        self.assertIn('--schemas',text)
        self.assertIn('Validacao do CLI',text)


    def test_raw_request_keeps_authentication_and_uses_target_uri(self):
        result=SimpleNamespace(returncode=0,stdout='{}',stderr='')
        environment={'OCI_CLI_ENDPOINT':'https://unused.example','OCI_CLI_AUTH':'api_key','OCI_CLI_KEY_CONTENT':'dummy-key-material'}
        with patch.dict(os.environ,environment,clear=True), patch.object(self.manager.subprocess,'run',return_value=result) as run:
            self.manager.call('oci',['--output','json','raw-request','--target-uri','https://idcs-fixture.identity.oraclecloud.com/admin/v1/Users'])
            inherited=run.call_args.kwargs['env']
            self.assertNotIn('OCI_CLI_ENDPOINT',inherited)
            self.assertEqual(inherited['OCI_CLI_AUTH'],'api_key')
            self.assertEqual(inherited['OCI_CLI_KEY_CONTENT'],'dummy-key-material')

    def test_absent_code_does_not_print_none(self):
        text=self.manager.oci_error_details(json.dumps({'status':400,'code':None,'message':'Bad request'}))
        self.assertNotIn('codigo None',text)


if __name__=='__main__':
    unittest.main()
