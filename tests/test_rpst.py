import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / 'labs/rpst/object_storage'
spec = importlib.util.spec_from_file_location('validate_oci', ROOT / 'scripts/validate_oci.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

class Response(io.BytesIO):
    def __init__(self, data):
        super().__init__(json.dumps(data).encode())

class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            'OCI_REGION': 'us-ashburn-1',
            'OCI_DOMAIN_URL': 'https://idcs-test.identity.oraclecloud.com:443',
            'OCI_CLIENT_ID': 'test-client', 'OCI_CLIENT_SECRET': 'test-secret-value',
            'OCI_NAMESPACE': 'testnamespace', 'OCI_BUCKET': 'test-bucket',
            'EXPECTED_REPOSITORY': 'test-owner/test-repo',
            'GITHUB_REPOSITORY': 'test-owner/test-repo',
            'EXPECTED_BRANCH': 'main', 'GITHUB_REF': 'refs/heads/main',
            'OIDC_AUDIENCE': 'oci-github-actions-lab', 'OCI_RES_TYPE': 'githubactions',
            'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token?x=1',
            'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'test-github-request-token',
        }

    def test_exchange_key_and_sdk_signer_are_consistent(self):
        calls = []
        def open_request(request, timeout):
            calls.append(request)
            return Response({'value': 'github.jwt.value'} if len(calls) == 1 else {'token': 'rpst.jwt.value'})
        opener = SimpleNamespace(open=open_request)
        original_client = runner.oci.object_storage.ObjectStorageClient
        clients = []
        def make_client(*args, **kwargs):
            # Instanciar o SDK real sem fazer chamada de rede.
            real = original_client(*args, **kwargs)
            clients.append(real)
            real.list_objects = lambda **kw: SimpleNamespace(status=200, data=SimpleNamespace(objects=[]))
            return real
        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), patch.object(runner.urllib.request, 'build_opener', return_value=opener), patch.object(runner.oci.object_storage, 'ObjectStorageClient', side_effect=make_client), contextlib.redirect_stdout(output):
            runner.main()
        self.assertEqual(len(calls), 2)
        body = parse_qs(calls[1].data.decode())
        self.assertEqual(body['requested_token_type'], ['urn:oci:token-type:oci-rpst'])
        self.assertEqual(body['rpst_exp'], ['20'])
        self.assertEqual(body['res_type'], ['githubactions'])
        public_bytes = clients[0].base_client.signer.private_key.public_key().public_bytes(
            runner.serialization.Encoding.DER, runner.serialization.PublicFormat.SubjectPublicKeyInfo)
        self.assertEqual(body['public_key'], [runner.base64.b64encode(public_bytes).decode()])
        visible = '\n'.join(line for line in output.getvalue().splitlines() if not line.startswith('::add-mask::'))
        self.assertNotIn('test-secret-value', visible)
        self.assertNotIn('rpst.jwt.value', visible)
        self.assertIn('HTTP 200', visible)

    def test_wrong_branch_never_requests_token(self):
        self.env['GITHUB_REF'] = 'refs/heads/another'
        with patch.dict(os.environ, self.env, clear=True), patch.object(runner.urllib.request, 'build_opener') as build:
            with self.assertRaises(SystemExit):
                runner.main()
            build.assert_not_called()

    def test_exchange_rejection_never_calls_object_storage(self):
        count = 0
        def open_request(request, timeout):
            nonlocal count
            count += 1
            if count == 1:
                return Response({'value': 'github.jwt.value'})
            raise HTTPError(request.full_url, 401, 'Unauthorized', {}, None)
        with patch.dict(os.environ, self.env, clear=True), patch.object(runner.urllib.request, 'build_opener', return_value=SimpleNamespace(open=open_request)), patch.object(runner.oci.object_storage, 'ObjectStorageClient') as client, contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(SystemExit, 'HTTP 401'):
                runner.main()
            client.assert_not_called()

MOCK_CLI = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
kind=pathlib.Path(sys.argv[0]).name
a=sys.argv[1:]
p=pathlib.Path(os.environ['MOCK_STATE'])
s=json.loads(p.read_text()) if p.exists() else {'calls':[]}
s['calls'].append([kind,a])
def save(): p.write_text(json.dumps(s))
def done(value=None):
    save()
    if value is not None: print(json.dumps(value))
    sys.exit(0)
if kind=='gh':
    if a[0]=='api' and a[1].endswith('/actions/oidc/customization/sub'):
        if os.environ.get('MOCK_CUSTOM_SUB')=='1': done({'use_default':False,'sub_claim_prefix':'repository_owner:example'})
        if os.environ.get('MOCK_CLASSIC_SUB')=='1': done({'use_default':True,'use_immutable_subject':False,'sub_claim_prefix':'repo:test-owner/test-repo'})
        done({'use_default':True,'use_immutable_subject':True,'sub_claim_prefix':'repo:test-owner@67890/test-repo@12345'})
    if a[0]=='api': done({'id':12345,'permissions':{'admin':True}})
    if a[:2]==['workflow','list']: done([{'id':77,'path':'.github/workflows/oci-wif-integration.yml'}])
    if a[:2]==['workflow','disable']: s['workflow_disabled']=True; done()
    if a[:2]==['variable','list']: done([{'name':n} for n in ('OCI_CLIENT_ID','OCI_REGION','OCI_DOMAIN_URL','OCI_NAMESPACE','OCI_BUCKET','EXPECTED_REPOSITORY','EXPECTED_BRANCH','OIDC_AUDIENCE','OCI_RES_TYPE')])
    if a[:2]==['secret','list']: done([{'name':'OCI_CLIENT_SECRET'}] if s.get('secret_sent') else [])
    if a[:2]==['secret','delete']: s['secret_sent']=False; done()
    if a[:2]==['variable','delete']: s.setdefault('variables_deleted',[]).append(a[2]); done()
    if a[:2]==['secret','set']:
        assert sys.stdin.read()=='test-only-secret-value'
        if os.environ.get('MOCK_FAIL_SECRET')=='1':
            save(); sys.exit(1)
        s['secret_sent']=True
    done()
pos=next(i for i,v in enumerate(a) if v in ('iam','os','identity-domains'))
c=a[pos:pos+3]
if c==['iam','region-subscription','list']: done({'data':[{'is-home-region':True,'region-name':'us-ashburn-1'}]})
if c==['iam','compartment','get']:
    save(); print('ocid1.tenancy.oc1..test'); sys.exit(0)
if c==['iam','domain','list']: done({'data':[{'id':'ocid1.domain.oc1..test','url':'https://idcs-fixture.identity.oraclecloud.com'}]})
if c==['os','bucket','get']: done({'data':{'compartment-id':'ocid1.compartment.oc1..fixture'}})
if c==['identity-domains','identity-propagation-trust','list']: done({'data':{'resources':[{'id':'trust-test'}] if s.get('trust_created') else []}})
if c in (['identity-domains','app','create'],['identity-domains','app','get']):
    if c[-1]=='create':
        s['app_creates']=s.get('app_creates',0)+1
        payload=json.loads(pathlib.Path(a[a.index('--from-json')+1][7:]).read_text())
        assert payload['clientType']=='confidential' and payload['isOAuthClient'] is True
        assert 'adminRoles' not in payload and 'grantedAppRoles' not in payload
    data={'id':'app-test','name':'client-test','display-name':'github-actions-oidc-lab'}
    if '--attributes' not in a or a[a.index('--attributes')+1]=='id,name,clientSecret': data['client-secret']='test-only-secret-value'
    done({'data':data})
if c==['identity-domains','app-status-changer','put']: done({'data':{'active':True}})
if c==['identity-domains','identity-propagation-trust','get']: done({'data':{'id':'trust-test','name':'github-actions-oidc-lab','issuer':'https://token.actions.githubusercontent.com'}})
if c==['iam','policy','get']: done({'data':{'id':'policy-test','name':'github-actions-oidc-lab','compartment-id':'ocid1.compartment.oc1..fixture'}})
if c==['iam','policy','delete']:
    s['policy_deletes']=s.get('policy_deletes',0)+1; done()
if c==['identity-domains','identity-propagation-trust','delete']:
    s['trust_deletes']=s.get('trust_deletes',0)+1; s['trust_created']=False; done()
if c==['identity-domains','app','delete']:
    if os.environ.get('MOCK_FAIL_CLEANUP_APP')=='1': save(); sys.exit(1)
    s['app_deletes']=s.get('app_deletes',0)+1; done()
if c==['identity-domains','identity-propagation-trust','create']:
    payload=json.loads(pathlib.Path(a[a.index('--from-json')+1][7:]).read_text())
    assert payload['oauthClients']==['client-test'] and len(payload['claimValidations'])==5
    assert len(payload['claimPropagations'])==3
    claims={c['name']:c['value'] for c in payload['claimValidations']}
    assert claims['sub']=='repo:test-owner@67890/test-repo@12345:ref:refs/heads/main'
    assert claims['repository']=='test-owner/test-repo'
    assert claims['repository_id']=='12345'
    assert claims['workflow_ref']=='test-owner/test-repo/.github/workflows/oci-wif-integration.yml@refs/heads/main'
    assert 'ref' not in claims
    s['trust_created']=True; s['trust_creates']=s.get('trust_creates',0)+1
    done({'data':{'id':'trust-test'}})
if c==['iam','policy','create']:
    assert a[a.index('--region')+1]=='us-ashburn-1'
    payload=json.loads(pathlib.Path(a[a.index('--statements')+1][7:]).read_text())
    assert len(payload)==1 and 'inspect objects' in payload[0] and 'test-bucket' in payload[0]
    s['policy_creates']=s.get('policy_creates',0)+1
    done({'data':{'id':'policy-test'}})
raise RuntimeError('Unexpected CLI call: '+repr(c))
'''

class ConfigureTests(unittest.TestCase):
    def test_plan_and_resume_after_secret_upload_failure(self):
        with tempfile.TemporaryDirectory(prefix='oci-kit-test-') as td:
            temp = Path(td)
            repo = temp / 'repo'
            shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns('.git','.state','.generated','__pycache__'))
            self.assertFalse((repo/'.git').exists())
            self.assertTrue((repo/'.github/workflows/oci-wif-integration.yml').is_file())
            initialized = subprocess.run(['git','init','--initial-branch','main'],cwd=repo,text=True,capture_output=True)
            self.assertEqual(initialized.returncode,0,initialized.stderr)
            ignored = subprocess.run(['git','check-ignore','config/lab.env','.state/resources.json','.generated/context.json'],cwd=repo,text=True,capture_output=True)
            self.assertEqual(len(ignored.stdout.splitlines()),3)
            shutil.copy(repo/'config/lab.env.example', repo/'config/lab.env')
            example = (repo/'config/lab.env').read_text()
            configured = example.replace('example-owner/example-repo', 'test-owner/test-repo').replace('ocid1.compartment.oc1..SUBSTITUA_PELO_OCID', 'ocid1.compartment.oc1..fixture').replace('idcs-example.identity.oraclecloud.com', 'idcs-fixture.identity.oraclecloud.com').replace('example_namespace', 'testnamespace').replace('example-bucket', 'test-bucket')
            mockbin = temp/'bin'
            mockbin.mkdir()
            for name in ('oci','gh'):
                f = mockbin/name
                f.write_text(MOCK_CLI)
                f.chmod(0o700)
            env = dict(os.environ, PATH=str(mockbin)+os.pathsep+os.environ['PATH'], MOCK_STATE=str(temp/'backend.json'))
            def run(mode, failure=False, custom_subject=False, classic_subject=False):
                result = subprocess.run(['bash','scripts/configure.sh',mode],cwd=repo,env=dict(env,MOCK_FAIL_SECRET='1' if failure else '0', MOCK_CUSTOM_SUB='1' if custom_subject else '0', MOCK_CLASSIC_SUB='1' if classic_subject else '0'),text=True,capture_output=True)
                self.assertNotIn('test-only-secret-value', result.stdout + result.stderr)
                return result
            unconfigured = run('plan')
            self.assertNotEqual(unconfigured.returncode,0)
            self.assertIn('valores ficticios',unconfigured.stderr)
            self.assertFalse((temp/'backend.json').exists())
            # Regressao: configuracao salva por um editor Windows.
            (repo/'config/lab.env').write_bytes(configured.replace('\n', '\r\n').encode())
            custom_subject = run('plan', custom_subject=True)
            self.assertNotEqual(custom_subject.returncode, 0)
            self.assertIn('subject OIDC personalizado', custom_subject.stderr)
            self.assertEqual(
                [a for kind, a in json.loads((temp/'backend.json').read_text())['calls'] if kind == 'oci'],
                [],
            )
            classic_subject = run('plan', classic_subject=True)
            self.assertNotEqual(classic_subject.returncode, 0)
            self.assertIn('subject OIDC classico', classic_subject.stderr)
            self.assertEqual(
                [a for kind, a in json.loads((temp/'backend.json').read_text())['calls'] if kind == 'oci'],
                [],
            )
            planned = run('plan')
            self.assertEqual(planned.returncode,0,planned.stderr)
            state = json.loads((temp/'backend.json').read_text())
            self.assertFalse(any('create' in a or (k=='gh' and a[:2] in (['secret','set'],['variable','set'])) for k,a in state['calls']))
            failed = run('apply',failure=True)
            self.assertNotEqual(failed.returncode,0)
            finished = run('apply')
            self.assertEqual(finished.returncode,0,finished.stderr)
            state = json.loads((temp/'backend.json').read_text())
            self.assertEqual((state['app_creates'],state['trust_creates'],state['policy_creates']),(1,1,1))
            self.assertTrue(state['secret_sent'])
            def clean(mode, failure=False):
                result = subprocess.run(['bash','scripts/cleanup.sh',mode],cwd=repo,env=dict(env,MOCK_FAIL_CLEANUP_APP='1' if failure else '0'),text=True,capture_output=True)
                self.assertNotIn('test-only-secret-value',result.stdout+result.stderr)
                return result
            before=len(state['calls'])
            (repo/'config/lab.env').write_text(configured.replace('test-owner/test-repo','another-owner/another-repo'))
            mismatch=clean('plan')
            self.assertNotEqual(mismatch.returncode,0)
            self.assertEqual(len(json.loads((temp/'backend.json').read_text())['calls']),before)
            (repo/'config/lab.env').write_text(configured)
            planned_cleanup=clean('plan')
            self.assertEqual(planned_cleanup.returncode,0,planned_cleanup.stderr)
            after_plan=json.loads((temp/'backend.json').read_text())
            self.assertFalse(any('delete' in a or 'disable' in a for k,a in after_plan['calls'][before:]))
            failed_cleanup=clean('apply',failure=True)
            self.assertNotEqual(failed_cleanup.returncode,0)
            resumed_cleanup=clean('apply')
            self.assertEqual(resumed_cleanup.returncode,0,resumed_cleanup.stderr)
            state=json.loads((temp/'backend.json').read_text())
            self.assertEqual((state['policy_deletes'],state['trust_deletes'],state['app_deletes']),(1,1,1))
            self.assertEqual(len(state['variables_deleted']),9)
            self.assertFalse(state['secret_sent'])
            self.assertTrue(state['workflow_disabled'])
            before_repeat=len(state['calls'])
            self.assertEqual(clean('apply').returncode,0)
            self.assertEqual(len(json.loads((temp/'backend.json').read_text())['calls']),before_repeat)
            self.assertNotEqual(run('apply').returncode,0)
            for kind,args in state['calls']:
                self.assertFalse(kind=='gh' and args[:2]==['repo','delete'])
                self.assertFalse('bucket' in args and 'delete' in args)
                self.assertFalse('compartment' in args and 'delete' in args)
            for f in (repo/'.generated').rglob('*'):
                if f.is_file(): self.assertNotIn('test-only-secret-value',f.read_text())
            self.assertNotIn('test-only-secret-value',(repo/'.state/resources.json').read_text())

if __name__=='__main__':
    unittest.main(verbosity=2)
