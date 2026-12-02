import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
STUB = r'''#!/usr/bin/env python3
import json,os,pathlib,sys
a=sys.argv[1:]
path=pathlib.Path(os.environ['PREP_CALLS'])
calls=json.loads(path.read_text()) if path.exists() else []
calls.append([pathlib.Path(sys.argv[0]).name,a]); path.write_text(json.dumps(calls))
if pathlib.Path(sys.argv[0]).name=='gh':
    print(json.dumps({'id':12345,'full_name':os.environ.get('PREP_REPOSITORY','test-owner/test-repo'),'default_branch':'main','permissions':{'admin':True}}))
else:
    if 'region-subscription' in a: data=[{'is-home-region':True,'region-name':'us-ashburn-1'}]
    elif 'domain' in a:
        domain={'id':'ocid1.domain.oc1..fixture','display-name':'Lab','url':'https://idcs-fixture.identity.oraclecloud.com','lifecycle-state':'ACTIVE'}
        if 'get' in a: data=domain
        elif os.environ.get('MULTIPLE_DOMAINS')=='1': data=[domain,dict(domain,id='ocid1.domain.oc1..other',**{'display-name':'Other'})]
        else: data=[domain]
    else: raise RuntimeError('Unexpected call')
    print(json.dumps({'data':data}))
'''


class PrepareEnvironmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'lab'
        shutil.copytree(REPO / 'labs/oauth', self.root)
        subprocess.run(['git', 'init', '--initial-branch', 'main'], cwd=self.root, check=True, capture_output=True)
        subprocess.run(['git', 'remote', 'add', 'origin', 'https://github.com/test-owner/test-repo.git'], cwd=self.root, check=True)
        config = self.base / 'oci-config'
        config.write_text('[TEST]\ntenancy=ocid1.tenancy.oc1..fixture\nregion=us-ashburn-1\n')
        binaries = self.base / 'bin'
        binaries.mkdir()
        for tool in ('oci', 'gh'):
            path = binaries / tool
            path.write_text(STUB)
            path.chmod(0o700)
        self.calls = self.base / 'calls.json'
        self.env = dict(os.environ, PATH=str(binaries)+os.pathsep+os.environ['PATH'],
            OCI_CLI_CONFIG_FILE=str(config), PREP_CALLS=str(self.calls))

    def run_prepare(self, mode, *extra, multiple=False):
        return subprocess.run(['bash', 'scripts/prepare-env.sh', mode, '--profile', 'TEST', *extra],
            cwd=self.root, env=dict(self.env, MULTIPLE_DOMAINS='1' if multiple else '0'), capture_output=True, text=True)

    def test_plan_apply_and_cleanup_without_cloud_mutations(self):
        result = self.run_prepare('plan')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'config/lab.env').exists())
        result = self.run_prepare('apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        content = (self.root / 'config/lab.env').read_text()
        self.assertIn('GITHUB_REPOSITORY=test-owner/test-repo', content)
        self.assertIn('OCI_APP_NAME=github-oauth-12345-app', content)
        self.assertIn('OCI_DOMAIN_URL=https://idcs-fixture.identity.oraclecloud.com', content)
        self.assertNotIn('OCI_CLIENT_SECRET=', content)
        self.assertEqual(self.run_prepare('apply').returncode, 0)
        for _, args in json.loads(self.calls.read_text()):
            self.assertFalse({'create','delete','put','patch','set'} & set(args))
        record = self.root / '.state/resources.json'
        record.write_text(json.dumps({'cleanup_complete': True}))
        for _ in range(2):
            cleaned = subprocess.run(['bash','scripts/cleanup.sh','apply'],cwd=self.root,env=self.env,capture_output=True,text=True)
            self.assertEqual(cleaned.returncode,0,cleaned.stderr)
        self.assertFalse((self.root / 'config/lab.env').exists())

    def test_multiple_domains_require_explicit_selection(self):
        result = self.run_prepare('apply', multiple=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--domain-id', result.stderr)
        self.assertFalse((self.root / 'config/lab.env').exists())
        result = self.run_prepare('apply', '--domain-id', 'ocid1.domain.oc1..fixture', multiple=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_refresh_cannot_change_live_configuration(self):
        self.assertEqual(self.run_prepare('apply').returncode, 0)
        before = (self.root / 'config/lab.env').read_bytes()
        (self.root / '.state/resources.json').write_text(json.dumps({'app_id':'existing-app'}))
        result = self.run_prepare('apply', '--refresh', '--name', 'another-name')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('estado de integracao', result.stderr)
        self.assertEqual((self.root / 'config/lab.env').read_bytes(), before)

    def test_cleanup_preserves_user_edits(self):
        self.assertEqual(self.run_prepare('apply').returncode, 0)
        env = self.root / 'config/lab.env'
        env.write_text(env.read_text()+'# operator notes\n')
        result = self.run_prepare('cleanup')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(env.exists())
        self.assertIn('preservado', result.stdout)

    def test_discovered_names_with_example_substring_are_valid(self):
        self.env['PREP_REPOSITORY'] = 'test-owner/myexample-project'
        subprocess.run(['git','remote','set-url','origin','https://github.com/test-owner/myexample-project.git'],cwd=self.root,check=True)
        result = self.run_prepare('apply')
        self.assertEqual(result.returncode,0,result.stderr)
        checked = subprocess.run(['bash','scripts/configure.sh','check'],cwd=self.root,env=self.env,capture_output=True,text=True)
        self.assertEqual(checked.returncode,0,checked.stderr)


    def native_environment(self):
        for key in list(self.env):
            if key.startswith('OCI_CLI_'):
                self.env.pop(key)
        home = self.base / 'empty-home'
        home.mkdir(exist_ok=True)
        self.env.update(HOME=str(home), OCI_CLI_TENANCY='ocid1.tenancy.oc1..environment',
            OCI_CLI_REGION='sa-saopaulo-1', OCI_CLI_AUTH='api_key',
            OCI_CLI_USER='ocid1.user.oc1..environment', OCI_CLI_FINGERPRINT='dummy-fingerprint',
            OCI_CLI_KEY_CONTENT='DUMMY_PRIVATE_KEY_MUST_NOT_BE_SAVED')

    def run_native(self, mode, *extra):
        return subprocess.run(['bash','scripts/prepare-env.sh',mode,*extra],cwd=self.root,
            env=self.env,capture_output=True,text=True)

    def test_environment_only_without_any_config_file(self):
        self.native_environment()
        result = self.run_native('apply')
        self.assertEqual(result.returncode,0,result.stderr)
        content = (self.root / 'config/lab.env').read_text()
        self.assertIn('OCI_REGION=sa-saopaulo-1',content)
        self.assertIn('OCI_ADMIN_AUTH=inherit',content)
        self.assertIn('OCI_ADMIN_PROFILE=inherit',content)
        output = result.stdout + result.stderr + content
        for path in list((self.root / '.generated').rglob('*')) + list((self.root / '.state').rglob('*')):
            if path.is_file():
                output += path.read_text()
        self.assertNotIn('DUMMY_PRIVATE_KEY_MUST_NOT_BE_SAVED',output)
        self.assertNotIn('OCI_CLI_KEY_CONTENT',content)
        for tool,args in json.loads(self.calls.read_text()):
            if tool=='oci':
                for option in ('--auth','--profile','--config-file'):
                    self.assertNotIn(option,args)

    def test_environment_takes_precedence_over_profile_metadata(self):
        self.env.update(OCI_CLI_TENANCY='ocid1.tenancy.oc1..environment',OCI_CLI_REGION='sa-saopaulo-1',OCI_CLI_AUTH='api_key')
        result = self.run_prepare('plan')
        self.assertEqual(result.returncode,0,result.stderr)
        plan = json.loads((self.root / '.generated/environment-plan.json').read_text())
        self.assertEqual(plan['parameters']['OCI_REGION'],'sa-saopaulo-1')
        for tool,args in json.loads(self.calls.read_text()):
            if tool=='oci' and 'region-subscription' in args:
                self.assertEqual(args[args.index('--tenancy-id')+1],'ocid1.tenancy.oc1..environment')
                self.assertNotIn('--auth',args)

    def test_explicit_auth_and_region_override_environment(self):
        self.env.update(OCI_CLI_REGION='us-phoenix-1',OCI_CLI_AUTH='api_key')
        result = self.run_prepare('apply','--auth','security_token','--region','sa-saopaulo-1')
        self.assertEqual(result.returncode,0,result.stderr)
        content = (self.root / 'config/lab.env').read_text()
        self.assertIn('OCI_ADMIN_AUTH=security_token',content)
        self.assertIn('OCI_REGION=sa-saopaulo-1',content)
        for tool,args in json.loads(self.calls.read_text()):
            if tool=='oci':
                self.assertEqual(args[args.index('--auth')+1],'security_token')

    def test_missing_metadata_has_actionable_error(self):
        self.native_environment()
        self.env.pop('OCI_CLI_TENANCY')
        result = self.run_native('plan')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('OCI_CLI_TENANCY',result.stderr)
        self.assertIn('--tenancy-id',result.stderr)
        self.assertNotIn('DUMMY_PRIVATE_KEY_MUST_NOT_BE_SAVED',result.stderr)

    def test_administration_can_inherit_cli_authentication(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('env_manager',self.root/'scripts/manage.py')
        manager = importlib.util.module_from_spec(spec)
        previous = Path.cwd()
        try:
            spec.loader.exec_module(manager)
            manager.E={'OCI_ADMIN_PROFILE':'inherit','OCI_ADMIN_AUTH':'inherit'}
            calls=[]
            def capture(program,args,**kwargs):
                calls.append((program,args))
                return {}
            manager.call=capture
            manager.oci('identity-domains','users','list')
            self.assertEqual(calls[0][0],'oci')
            self.assertNotIn('--profile',calls[0][1])
            self.assertNotIn('--auth',calls[0][1])
        finally:
            os.chdir(previous)


    def test_explicit_repository_works_without_local_git(self):
        shutil.rmtree(self.root / '.git')
        result = self.run_prepare('apply','--repository','test-owner/test-repo')
        self.assertEqual(result.returncode,0,result.stderr)
        content = (self.root / 'config/lab.env').read_text()
        self.assertIn('GITHUB_REPOSITORY=test-owner/test-repo',content)

    def test_missing_local_git_explains_explicit_repository(self):
        shutil.rmtree(self.root / '.git')
        result = self.run_prepare('plan')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('--repository dono/repositorio',result.stderr)
        self.assertNotIn('Confira login',result.stderr)
        self.assertFalse(self.calls.exists())


if __name__ == '__main__':
    unittest.main()
