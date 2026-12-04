import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class GitHubGuideTests(unittest.TestCase):
    def exercise(self, scenario):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            catalog = base / 'catalog'
            shutil.copytree(REPO / 'labs/oauth', catalog / 'labs/oauth')
            remote = base / 'remote.git'
            target = catalog / 'labs/oauth' if scenario.startswith('copied') else base / 'target'
            binaries = base / 'bin'
            binaries.mkdir()
            gh = binaries / 'gh'
            gh.write_text('''#!/usr/bin/env bash
set -euo pipefail
if [[ "$1 $2" == 'repo clone' ]]; then
  git clone "$GUIDE_REMOTE" "$4"
elif [[ "$1 $2" == 'repo create' ]]; then
  [[ "$3" == test-owner/test-repo ]]
  git init --bare --initial-branch=main "$GUIDE_REMOTE"
  git remote add origin "$GUIDE_REMOTE"
  git push -u origin main
elif [[ "$1 $2" == 'repo edit' ]]; then
  [[ "$3 $4 $5" == 'test-owner/test-repo --default-branch main' ]]
else
  exit 90
fi
''')
            gh.chmod(0o700)
            env = dict(os.environ, PATH=str(binaries)+os.pathsep+os.environ['PATH'],
                GUIDE_REMOTE=str(remote), CATALOG_DIR=str(catalog), LAB_SOURCE_DIR=str(catalog / 'labs/oauth'), LAB='oauth',
                GITHUB_REPOSITORY='test-owner/test-repo', GITHUB_BRANCH='main', LAB_TARGET_DIR=str(target), WORKFLOW='oci-oauth-integration.yml',
                GIT_AUTHOR_NAME='Lab Test', GIT_AUTHOR_EMAIL='lab@example.invalid',
                GIT_COMMITTER_NAME='Lab Test', GIT_COMMITTER_EMAIL='lab@example.invalid')
            if scenario == 'copied-initialized':
                subprocess.run(['git','init','--initial-branch','main'],cwd=target,check=True,capture_output=True)
            if scenario == 'copied-incomplete':
                (target / '.gitignore').unlink()
            if scenario == 'target-exists':
                target.mkdir()
            if scenario == 'existing-history':
                seed = base / 'seed'
                seed.mkdir()
                subprocess.run(['git','init','--initial-branch','trunk'],cwd=seed,check=True,capture_output=True)
                (seed / 'README.md').write_text('Existing project\n')
                subprocess.run(['git','add','.'],cwd=seed,env=env,check=True)
                subprocess.run(['git','commit','-m','Existing history'],cwd=seed,env=env,check=True,capture_output=True)
                subprocess.run(['git','clone','--bare',str(seed),str(remote)],check=True,capture_output=True)
            elif scenario == 'existing-empty':
                subprocess.run(['git','init','--bare','--initial-branch','main',str(remote)],check=True,capture_output=True)
            guide = (REPO / 'docs/github-repository.md').read_text()
            section = guide.split('## 3B.' if scenario.startswith('existing') else '## 3A.',1)[1].split('\n## ',1)[0]
            commands = re.search(r'```bash\n(.*?)```',section,re.S).group(1)
            result = subprocess.run(['bash','-euc',commands],cwd=catalog,env=env,capture_output=True,text=True)
            if scenario in ('copied-incomplete','target-exists'):
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Copia incompleta' if scenario=='copied-incomplete' else 'destino ja existe',result.stderr)
                self.assertFalse(remote.exists())
                self.assertFalse((target / '.git').exists())
                return
            self.assertEqual(result.returncode,0,result.stderr)
            branch = 'trunk' if scenario=='existing-history' else 'main'
            files = subprocess.check_output(['git','--git-dir='+str(remote),'ls-tree','-r','--name-only','refs/heads/'+branch],text=True).splitlines()
            self.assertIn('.github/workflows/oci-oauth-integration.yml',files)
            self.assertIn('scripts/prepare_env.py',files)
            self.assertNotIn('config/lab.env',files)
            self.assertFalse(any(f.startswith(('.state/','.generated/')) for f in files))
            if scenario == 'existing-history':
                self.assertEqual((target / 'README.md').read_text(),'Existing project\n')
                self.assertIn('OCI-WIF-LAB.md',files)
                self.assertIn('OCI-WIF-LAB.en.md',files)
            if not scenario.startswith('existing'):
                self.assertIn('README.md',files)
                self.assertIn('README.en.md',files)
                self.assertNotIn('OCI-WIF-LAB.md',files)

    def test_new_repository(self):
        self.exercise('new')

    def test_empty_remote(self):
        self.exercise('existing-empty')

    def test_remote_with_history(self):
        self.exercise('existing-history')


    def test_already_copied_folder(self):
        self.exercise('copied')

    def test_already_initialized_copied_folder(self):
        self.exercise('copied-initialized')

    def test_missing_hidden_files_stops_before_publication(self):
        self.exercise('copied-incomplete')

    def test_existing_destination_stops_before_initialization(self):
        self.exercise('target-exists')

    def test_helper_rejects_incomplete_source_before_copying(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            source=base/'source'
            target=base/'target'
            shutil.copytree(REPO/'labs/oauth',source)
            (source/'.gitignore').unlink()
            target.mkdir()
            subprocess.run(['git','init','--initial-branch','main'],cwd=target,check=True,capture_output=True)
            result=subprocess.run(['bash',str(source/'scripts/copy-to-repo.sh'),str(target)],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Origem incompleta',result.stderr)
            self.assertFalse((target/'scripts').exists())
            self.assertFalse((target/'config').exists())


if __name__ == '__main__':
    unittest.main()
