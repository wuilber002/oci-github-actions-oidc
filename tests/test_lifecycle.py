import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class Backend:
    def __init__(self, module):
        self.m = module
        self.items = {}
        self.events = []
        self.variables = {}
        self.secrets = {}
        self.fail_secret = False
        self.fail_user_delete = False

    def oci(self, *args):
        self.events.append(args)
        if 'raw-request' in args:
            method=args[args.index('--http-method')+1]
            uri=args[args.index('--target-uri')+1]
            if '/IdentityPropagationTrusts' in uri:
                if method in ('POST','PUT'):
                    if getattr(self,'reject_trust',False) and method=='POST':
                        return {'status':'400 Bad Request','data':{'scimType':'invalidValue','detail':'Invalid trust rule.'},'headers':{'opc-request-id':'trust-request-123'}}
                    payload=json.loads(Path(args[args.index('--request-body')+1][7:]).read_text())
                    assert payload['oauthClients']==['test-client']
                    assert 'claimValidations' not in payload
                    assert payload['clientClaimName']=='aud'
                    assert payload['clientClaimValues']==['test-audience']
                    assert payload['impersonationServiceUsers'][0]['value']=='user-id'
                    assert payload['subjectClaimName']=='sub'
                    assert payload['impersonationServiceUsers'][0]['rule']=='sub eq repo:test-owner@67890/test-repo@12345:ref:refs/heads/main'
                    data=dict(payload,id='identity-propagation-trust-id')
                    self.items['identity-propagation-trust',data['id']]=data
                    return {'status':'201 Created','data':data,'headers':{}}
                assert method=='GET'
                return {'status':'200 OK','data':self.items['identity-propagation-trust','identity-propagation-trust-id'],'headers':{}}
            if method=='POST':
                if getattr(self,'reject_service_user',False):
                    return {'status':'400 Bad Request','data':{'status':'400','scimType':'invalidValue','detail':'Unsupported serviceUser attribute.'},'headers':{'opc-request-id':'scim-request-123'}}
                payload=json.loads(Path(args[args.index('--request-body')+1][7:]).read_text())
                extension='urn:ietf:params:scim:schemas:oracle:idcs:extension:user:User'
                assert payload[extension]['serviceUser'] is True
                assert payload['schemas']==['urn:ietf:params:scim:schemas:core:2.0:User']
                assert 'urnietfparamsscimschemasoracleidcsextensionuserUser' not in payload
                data=dict(payload,id='user-id',ocid='ocid1.user.oc1..fixture')
                if getattr(self,'return_regular_user',False):
                    data[extension]={'serviceUser':False}
                self.items['user','user-id']=data
                return {'status':'201 Created','data':data,'headers':{}}
            assert method=='GET'
            return {'status':'200 OK','data':self.items['user','user-id'],'headers':{}}
        if args[:3] == ('iam', 'region-subscription', 'list'):
            return {'data': [{'region-name': 'us-ashburn-1', 'is-home-region': True}]}
        if args[:3] == ('os', 'bucket', 'get'):
            return {'data': {'compartment-id': 'ocid1.compartment.oc1..fixture'}}
        if args[:2] == ('iam', 'policy'):
            action = args[2]
            if action == 'list':
                return {'data': [v for (k, _), v in self.items.items() if k == 'policy']}
            resource = 'policy'
        else:
            assert args[0] == 'identity-domains', args
            resource, action = args[1:3]
        if resource == 'app-roles':
            return {'data': {'resources': [{'id': 'user-admin-role', 'admin-role': True, 'app': {'value': 'idcs-app'}}]}}
        if action == 'list':
            singular = {'apps': 'app', 'users': 'user', 'groups': 'group'}.get(resource, resource)
            return {'data': {'resources': [v for (k, _), v in self.items.items() if k == singular]}}
        if resource == 'app-status-changer':
            return {'data': {}}
        if action == 'create':
            payload = json.loads(Path(args[args.index('--from-json') + 1][7:]).read_text())
            key = resource + '-id'
            data = dict(payload, id=key)
            if resource == 'app':
                data.update(name='test-client', **{'client-secret': 'test-secret-value'})
            if resource in ('user', 'group'):
                data['ocid'] = 'ocid1.' + resource + '.oc1..fixture'
            self.items[resource, key] = data
            if resource == 'identity-propagation-trust':
                assert payload['subjectType'] == 'User'
                assert payload['oauthClients'] == ['test-client']
                assert len(payload['claimValidations']) == 5
                assert '*' not in payload['impersonationServiceUsers'][0]['rule']
                assert payload['impersonationServiceUsers'][0]['value'] == 'user-id'
                assert payload['clientClaimValues'] == ['repo:test-owner/test-repo:ref:refs/heads/main']
            if resource == 'user':
                assert payload['urnietfparamsscimschemasoracleidcsextensionuserUser']['serviceUser'] is True
                assert 'password' not in payload
            if resource == 'app':
                assert 'appRoles' not in payload
            if resource == 'group':
                assert payload['members'] == [{'value': 'user-id', 'type': 'User'}]
            if resource == 'policy':
                data['compartment-id'] = payload['compartmentId']
                assert 'group id ocid1.group.oc1..fixture' in payload['statements'][0]
                assert "target.bucket.name = 'test-bucket'" in payload['statements'][0]
            return {'data': data}
        option = '--' + resource + '-id'
        key = args[args.index(option) + 1]
        if action == 'get':
            return {'data': self.items[resource, key]}
        if action == 'delete':
            if resource == 'user' and self.fail_user_delete:
                raise RuntimeError('simulated user delete failure')
            del self.items[resource, key]
            return {}
        raise AssertionError(args)

    def gh(self, program, args, payload=None, parse=True):
        assert program == 'gh'
        self.events.append(tuple(['gh'] + args))
        if args[0] == 'api':
            if args[1].endswith('/actions/oidc/customization/sub'):
                return {'use_default': True, 'use_immutable_subject': True, 'sub_claim_prefix': 'repo:test-owner@67890/test-repo@12345'}
            return {'id': 12345, 'name': 'test-repo', 'owner': {'login': 'test-owner', 'id': 67890}, 'permissions': {'admin': True}}
        category, action = args[:2]
        if category == 'workflow':
            return [{'id': 7, 'path': '.github/workflows/oci-' + self.m.KIND + '-integration.yml'}] if action == 'list' else ''
        store = self.variables if category == 'variable' else self.secrets
        if action == 'list':
            return [{'name': name} for name in store]
        if action == 'set':
            if category == 'secret':
                assert payload == 'test-secret-value'
                if self.fail_secret:
                    raise RuntimeError('simulated secret upload failure')
            store[args[2]] = payload or args[args.index('--body') + 1]
        if action == 'delete':
            store.pop(args[2], None)
        return ''


class LifecycleTests(unittest.TestCase):
    def load(self, kind):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / kind
        shutil.copytree(REPO / 'labs' / kind, root)
        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        spec = importlib.util.spec_from_file_location('manager_' + kind, root / 'scripts/manage.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.E = dict(GITHUB_REPOSITORY='test-owner/test-repo', GITHUB_BRANCH='main',
            OCI_DOMAIN_URL='https://idcs-fixture.identity.oraclecloud.com', OCI_ADMIN_PROFILE='TEST',
            OCI_ADMIN_AUTH='security_token', OCI_APP_NAME='test-app', OCI_TRUST_NAME='test-trust',
            OCI_SERVICE_USER='test-service', OIDC_AUDIENCE='test-audience')
        if kind == 'oauth':
            module.E['OCI_SCOPE'] = 'urn:opc:idm:__myscopes__'
        else:
            module.E.update(OCI_REGION='us-ashburn-1', OCI_IAM_REGION='us-ashburn-1',
                OCI_COMPARTMENT_OCID='ocid1.compartment.oc1..fixture', OCI_NAMESPACE='testnamespace',
                OCI_BUCKET='test-bucket', OCI_GROUP_NAME='test-group', OCI_POLICY_NAME='test-policy')
        module.S = {}
        backend = Backend(module)
        module.oci, module.call = backend.oci, backend.gh
        return module, backend, root

    def exercise(self, kind):
        m, backend, root = self.load(kind)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            m.MODE = 'plan'
            m.configure()
            self.assertFalse(any('create' in event or 'set' in event for event in backend.events))
            self.assertFalse(m.STATE.exists())
            m.MODE = 'apply'
            backend.fail_secret = True
            with self.assertRaisesRegex(RuntimeError, 'secret upload'):
                m.configure()
            backend.fail_secret = False
            m.configure()
            creates = [e for e in backend.events if 'create' in e or ('raw-request' in e and 'POST' in e)]
            self.assertEqual(len(creates), 4 if kind == 'oauth' else 5)
            for path in list((root / '.generated').rglob('*')) + list((root / '.state').rglob('*')):
                if path.is_file():
                    self.assertNotIn('test-secret-value', path.read_text())
            m.MODE = 'plan'
            before = len(backend.events)
            original = m.E['GITHUB_REPOSITORY']
            m.E['GITHUB_REPOSITORY'] = 'another-owner/another-repo'
            with self.assertRaisesRegex(RuntimeError, 'nao corresponde'):
                m.cleanup()
            self.assertEqual(len(backend.events), before)
            m.E['GITHUB_REPOSITORY'] = original
            m.cleanup()
            self.assertFalse(any('delete' in e or 'disable' in e for e in backend.events[before:]))
            m.MODE = 'apply'
            backend.fail_user_delete = True
            with self.assertRaisesRegex(RuntimeError, 'user delete'):
                m.cleanup()
            backend.fail_user_delete = False
            m.cleanup()
            self.assertTrue(m.S['cleanup_complete'])
            self.assertFalse(backend.items)
            self.assertFalse(backend.variables)
            self.assertFalse(backend.secrets)
            previous = len(backend.events)
            m.cleanup()
            self.assertEqual(len(backend.events), previous)
            with self.assertRaisesRegex(RuntimeError, 'limpeza'):
                m.configure()
        self.assertNotIn('test-secret-value', output.getvalue())
        for event in backend.events:
            self.assertFalse(event[:3] in [('os', 'bucket', 'delete'), ('iam', 'compartment', 'delete'), ('gh', 'repo', 'delete')])

    def test_oauth_plan_apply_resume_cleanup(self):
        self.exercise('oauth')

    def test_upst_plan_apply_resume_cleanup(self):
        self.exercise('upst')

    def test_existing_trust_blocks_creation(self):
        m, backend, _ = self.load('oauth')
        backend.items['identity-propagation-trust', 'other-id'] = {'id': 'other-id'}
        m.MODE = 'plan'
        with self.assertRaisesRegex(RuntimeError, 'outra trust'):
            m.configure()
        self.assertFalse(any('create' in e for e in backend.events))


    def test_scim_400_detail_is_preserved_and_apply_resumes(self):
        m,backend,_=self.load('oauth')
        m.MODE='apply'
        backend.reject_service_user=True
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError,'Unsupported serviceUser attribute') as caught:
                m.configure()
            self.assertIn('HTTP 400',str(caught.exception))
            self.assertIn('scim-request-123',str(caught.exception))
            self.assertNotIn('user_id',m.S)
            self.assertIn('app_id',m.S)
            backend.reject_service_user=False
            m.configure()
        self.assertEqual(sum(e[:3]==('identity-domains','app','create') for e in backend.events),1)

    def test_trust_scim_error_preserves_state_and_resumes_without_duplicates(self):
        m,backend,_=self.load('oauth')
        m.MODE='apply'
        backend.reject_trust=True
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError,'Invalid trust rule') as caught:
                m.configure()
            self.assertIn('HTTP 400',str(caught.exception))
            self.assertIn('trust-request-123',str(caught.exception))
            self.assertTrue(all(k in m.S for k in ('app_id','user_id','grant_id')))
            self.assertNotIn('trust_id',m.S)
            self.assertFalse(backend.secrets)
            backend.reject_trust=False
            m.configure()
            m.configure()
        self.assertEqual(sum(e[:3]==('identity-domains','app','create') for e in backend.events),1)
        self.assertEqual(sum(e[:3]==('identity-domains','grant','create') for e in backend.events),1)
        self.assertEqual(sum('raw-request' in e and 'POST' in e and any('/Users' in a for a in e) for e in backend.events),1)
        self.assertIn('trust_id',m.S)

    def test_regular_user_is_recorded_for_cleanup_but_not_granted_privileges(self):
        m,backend,_=self.load('oauth')
        m.MODE='apply'
        backend.return_regular_user=True
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError,'nao confirmou serviceUser=true'):
                m.configure()
            self.assertIn('user_id',m.S)
            self.assertNotIn('grant_id',m.S)
            self.assertNotIn('trust_id',m.S)
            m.cleanup()
        self.assertFalse(backend.items)


if __name__ == '__main__':
    unittest.main()
