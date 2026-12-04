from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

LAB = Path(__file__).resolve().parents[1] / 'labs/rpst/object_storage'

def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], text=True, capture_output=True, check=True).stdout.strip()

class CopyExistingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='oci-copy-existing-')
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base/'source'
        shutil.copytree(LAB, self.source)
        (self.source/'config/lab.env').write_text('GITHUB_REPOSITORY=test-owner/test-repo\n')
        (self.source/'.state').mkdir()
        (self.source/'.state/old.json').write_text('do not copy')
        (self.source/'.generated').mkdir()
        (self.source/'.generated/old.json').write_text('do not copy')
        self.target = self.base/'target'
        self.target.mkdir()
        git(self.target, 'init', '--initial-branch', 'main')
        git(self.target, 'config', 'user.name', 'Lab test')
        git(self.target, 'config', 'user.email', 'lab@example.invalid')

    def copy(self):
        return subprocess.run(['bash', str(self.source/'scripts/copy-to-repo.sh'), str(self.target)], text=True, capture_output=True)

    def test_existing_commits_are_preserved(self):
        (self.target/'README.md').write_text('Existing guide\n')
        (self.target/'.gitignore').write_text('existing.cache\n')
        (self.target/'.gitattributes').write_text('existing.txt text\n')
        (self.target/'.github/workflows').mkdir(parents=True)
        (self.target/'.github/workflows/existing.yml').write_text('name: Existing\n')
        git(self.target,'add','.')
        git(self.target,'commit','-m','Existing project')
        head = git(self.target,'rev-parse','HEAD')
        result = self.copy()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(git(self.target,'rev-parse','HEAD'),head)
        self.assertEqual((self.target/'README.md').read_text(),'Existing guide\n')
        self.assertEqual((self.target/'.github/workflows/existing.yml').read_text(),'name: Existing\n')
        self.assertTrue((self.target/'OCI-WIF-LAB.md').is_file())
        self.assertTrue((self.target/'OCI-WIF-LAB.en.md').is_file())
        self.assertIn('](OCI-WIF-LAB.en.md)', (self.target/'OCI-WIF-LAB.md').read_text())
        self.assertIn('](OCI-WIF-LAB.md)', (self.target/'OCI-WIF-LAB.en.md').read_text())
        self.assertTrue((self.target/'.github/workflows/oci-wif-integration.yml').is_file())
        self.assertEqual(git(self.target,'check-ignore','config/lab.env'),'config/lab.env')
        self.assertFalse((self.target/'.state').exists())
        self.assertFalse((self.target/'.generated').exists())
        self.assertEqual(git(self.target,'diff','--cached','--name-only'),'')

    def test_collision_stops_before_copying_or_merging(self):
        (self.target/'requirements.txt').write_text('existing-dependency\n')
        (self.target/'.gitignore').write_text('existing.cache\n')
        git(self.target,'add','.')
        git(self.target,'commit','-m','Existing requirements')
        result = self.copy()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('requirements.txt',result.stderr)
        self.assertEqual(git(self.target,'status','--porcelain'),'')
        self.assertEqual((self.target/'.gitignore').read_text(),'existing.cache\n')
        self.assertFalse((self.target/'scripts').exists())

    def test_empty_initialized_repository_is_supported(self):
        result=self.copy()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue((self.target/'scripts/configure.sh').is_file())
        self.assertTrue((self.target/'config/lab.env').is_file())
        self.assertEqual(git(self.target,'branch','--show-current'),'main')

if __name__ == '__main__':
    unittest.main(verbosity=2)
