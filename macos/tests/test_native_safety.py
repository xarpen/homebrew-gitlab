import unittest
from pathlib import Path
from native_safety import clean_build_env, socket_path_fits, compatible_revision, initdb_args


class NativeSafetyTests(unittest.TestCase):
    def test_environment_allowlist(self):
        source = {'HOME': '/home/test', 'HTTPS_PROXY': 'http://proxy', 'LANG': 'C',
                  'DATABASE_URL': 'postgres://other', 'REDIS_URL': 'redis://other',
                  'RAILS_ENV': 'test', 'PGHOST': 'other', 'GIT_CONFIG_COUNT': '1',
                  'BUNDLE_GEMFILE': '/other/Gemfile', 'LD_PRELOAD': 'bad', 'PATH': '/other'}
        self.assertEqual(clean_build_env(source), {'HOME': '/home/test', 'HTTPS_PROXY': 'http://proxy', 'LANG': 'C'})

    def test_socket_length(self):
        self.assertTrue(socket_path_fits('/Users/test/.gitlab-native'))
        self.assertFalse(socket_path_fits('/' + 'a' * 100))

    def test_revision(self):
        a, b = 'a' * 64, 'b' * 64
        self.assertTrue(compatible_revision({'revision': a}, a))
        self.assertFalse(compatible_revision({'revision': a}, b))
        self.assertFalse(compatible_revision({'revision': 'main'}, 'main'))
        self.assertFalse(compatible_revision({}, a))

    def test_initdb_auth(self):
        args = initdb_args(Path('/tmp/gl-data'), 'test')
        self.assertIn('--auth-local=peer', args)
        self.assertIn('--auth-host=reject', args)
        self.assertNotIn('--auth=peer', args)
        self.assertEqual(args[2], Path('/tmp/gl-data/postgres'))


if __name__ == '__main__':
    unittest.main()
