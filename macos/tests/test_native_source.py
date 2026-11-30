import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from native_source import (UPSTREAM, archive_commit, copy_installer, fetch_pinned,
                           git_environment, installer_digest, load_lock, patch_series, validate_ref)


class NativeSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.tap = self.root / 'tap'
        (self.tap / 'macos').mkdir(parents=True)
        (self.tap / 'patches').mkdir()
        (self.tap / 'macos/tool.py').write_text('print("ok")\n')
        (self.tap / 'patches/series').write_text('# empty\n')

    def test_lock(self):
        lock = load_lock(Path(__file__).resolve().parents[2])
        self.assertEqual(lock['tag'], 'v' + lock['version'])
        for change in ({'commit': 'HEAD'}, {'tag': 'master'}, {'url': 'https://example.invalid'}):
            with self.assertRaises(ValueError):
                validate_ref(dict(lock, **change), UPSTREAM['gitlab'])

    def test_digest_and_copy(self):
        digest = installer_digest(self.tap)
        dest = self.root / 'app'
        dest.mkdir()
        copy_installer(self.tap, dest, digest)
        self.assertEqual(installer_digest(dest), digest)
        (self.tap / 'macos/tool.py').write_text('changed')
        self.assertNotEqual(installer_digest(self.tap), digest)
        with self.assertRaises(ValueError):
            copy_installer(self.tap, dest, digest)

    def test_ignored_bytecode(self):
        digest = installer_digest(self.tap)
        cache = self.tap / 'macos/__pycache__'
        cache.mkdir()
        (cache / 'tool.pyc').write_bytes(b'junk')
        self.assertEqual(installer_digest(self.tap), digest)

    def test_existing_file_not_overwritten(self):
        dest = self.root / 'app'
        (dest / 'macos').mkdir(parents=True)
        (dest / 'macos/tool.py').write_text('keep')
        with self.assertRaises(ValueError):
            copy_installer(self.tap, dest, installer_digest(self.tap))
        self.assertEqual((dest / 'macos/tool.py').read_text(), 'keep')

    def test_patch_series(self):
        self.assertEqual(patch_series(self.tap), [])
        (self.tap / 'patches/fix.patch').write_text('example')
        (self.tap / 'patches/series').write_text('fix.patch\n')
        self.assertEqual(patch_series(self.tap), [self.tap / 'patches/fix.patch'])
        for value in ('../outside.patch', 'fix.patch\nfix.patch', 'missing.patch'):
            (self.tap / 'patches/series').write_text(value)
            with self.assertRaises(ValueError):
                patch_series(self.tap)

    def test_real_git_tag_and_archive(self):
        repo = self.root / 'remote'
        repo.mkdir()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(repo), *args], text=True).strip()
        git('init', '-q')
        (repo / 'VERSION').write_text('19.6.2\n')
        git('add', 'VERSION')
        git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'release')
        sha = git('rev-parse', 'HEAD')
        git('tag', 'v19.6.2')
        env = git_environment()
        fetched = self.root / 'fetched'
        self.assertEqual(fetch_pinned(fetched, repo.as_uri(), 'v19.6.2', sha, env), sha)
        dest = self.root / 'source'
        dest.mkdir()
        archive_commit(fetched, sha, dest, env)
        self.assertEqual((dest / 'VERSION').read_text(), '19.6.2\n')
        self.assertFalse((dest / '.git').exists())
        with self.assertRaisesRegex(ValueError, 'pinned'):
            fetch_pinned(self.root / 'wrong', repo.as_uri(), 'v19.6.2', '0' * 40, env)


if __name__ == '__main__':
    unittest.main()
