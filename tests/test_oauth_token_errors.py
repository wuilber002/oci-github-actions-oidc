import importlib.util
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

REPO=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('oauth_runner_errors',REPO/'labs/oauth/scripts/validate.py')
runner=importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class OAuthTokenErrors(unittest.TestCase):
    def setUp(self):
        runner.SENSITIVE_VALUES.clear()

    def error(self,body,status=401):
        return HTTPError('https://example.invalid/token',status,'rejected',{'opc-request-id':'request-123'},io.BytesIO(json.dumps(body).encode()))

    def test_401_reports_only_error_fields_and_hint(self):
        error=self.error({'error':'invalid_client','error_description':'Client authentication failed.','access_token':'hidden-token','extra':'hidden-extra'})
        with self.assertRaises(SystemExit) as caught:
            runner.request(SimpleNamespace(open=lambda *a,**kw: (_ for _ in ()).throw(error)),None,'Troca de token')
        text=str(caught.exception)
        for value in ('HTTP 401','invalid_client','Client authentication failed','request-123','Como corrigir'):
            self.assertIn(value,text)
        self.assertNotIn('hidden-token',text)
        self.assertNotIn('hidden-extra',text)

    def test_description_redacts_known_credentials_and_tokens(self):
        runner.SENSITIVE_VALUES.update(('actual.github.jwt','encoded-basic-value'))
        with patch.dict(os.environ,{'OCI_CLIENT_SECRET':'private+secret'},clear=True):
            text=runner.safe_oauth_error(self.error({'error':'invalid_grant','error_description':'private+secret private%2Bsecret actual.github.jwt Basic encoded-basic-value access_token=unknown-value'}))
        for value in ('private+secret','private%2Bsecret','actual.github.jwt','encoded-basic-value','unknown-value'):
            self.assertNotIn(value,text)

    def test_non_json_body_is_not_logged(self):
        error=self.error({})
        error.fp=io.BytesIO(b'<html>private-response</html>')
        text=runner.safe_oauth_error(error)
        self.assertNotIn('private-response',text)

    def test_negative_rejection_remains_accepted_without_body(self):
        error=self.error({'error':'invalid_client','error_description':'do-not-print'})
        output=io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(output):
            result=runner.request(SimpleNamespace(open=lambda *a,**kw: (_ for _ in ()).throw(error)),None,'Troca de token',True)
        self.assertIsNone(result)
        self.assertIn('Teste negativo aprovado',output.getvalue())
        self.assertNotIn('do-not-print',output.getvalue())


if __name__=='__main__':
    unittest.main()
