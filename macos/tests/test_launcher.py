import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest

from native_source import installer_digest, load_lock

ROOT = Path(__file__).resolve().parents[2]
launcher = runpy.run_path(str(ROOT / 'gitlab'))
default_instance = launcher['default_instance']
retained_runtime = launcher['retained_runtime']


class LauncherTests(unittest.TestCase):
    def test_default_and_legacy(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            self.assertEqual(default_instance(home), home / '.gitlab')
            (home / '.gitlab-native').mkdir()
            self.assertEqual(default_instance(home), home / '.gitlab-native')
            (home / '.gitlab').mkdir()
            with self.assertRaisesRegex(ValueError, 'specify --instance'):
                default_instance(home)

    def test_retained_runtime_and_fingerprint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            installer = root / 'installer'
            (installer / 'macos').mkdir(parents=True)
            (installer / 'patches').mkdir()
            shutil.copyfile(ROOT / 'macos/upstream.json', installer / 'macos/upstream.json')
            metadata = root / 'instance.json'
            lock = load_lock(installer)
            for name in ('gitlab-native', 'gitlab'):
                script = installer / 'macos' / name
                script.write_text('# test\n')
                metadata.write_text(json.dumps({
                    'uid': os.getuid(), 'root': str(root),
                    'version': lock['version'], 'upstream_commit': lock['commit'],
                    'revision': installer_digest(installer),
                }))
                metadata.chmod(0o600)
                self.assertEqual(retained_runtime(root), script)
                script.write_text('# changed\n')
                with self.assertRaisesRegex(ValueError, 'fingerprint'):
                    retained_runtime(root)
                script.unlink()


if __name__ == '__main__':
    unittest.main()
