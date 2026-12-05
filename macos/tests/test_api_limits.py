from pathlib import Path
import tempfile
import unittest

from api_limits import KEY, MARKER, RATE_KEYS, RATE_MARKER, set_limit, set_rate_profile


class ApiLimitsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / 'app/config/puma.rb'
        self.config.parent.mkdir(parents=True)
        self.original = b'# frozen_string_literal: true\n\nworkers 2\n'
        self.config.write_bytes(self.original)
        self.config.chmod(0o600)

    def test_set_update_and_idempotence(self):
        self.assertTrue(set_limit(self.root, 1024))
        result = self.config.read_bytes()
        self.assertIn(b'1073741824', result)
        self.assertTrue(result.startswith(b'# frozen_string_literal: true\n'))
        self.assertTrue(result.endswith(b'workers 2\n'))
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertFalse(set_limit(self.root, 1024))
        self.assertTrue(set_limit(self.root, 300))
        result = self.config.read_bytes()
        self.assertEqual(result.count(MARKER), 1)
        self.assertIn(b'314572800', result)

    def test_profiles_preserve_request_limit(self):
        set_limit(self.root, 1024)
        self.assertTrue(set_rate_profile(self.root, 'ai'))
        content = self.config.read_bytes()
        for key, value in zip(RATE_KEYS, (1048576000, 300, 1048576000, 60)):
            self.assertIn(key + b'" = "' + str(value).encode() + b'"', content)
        self.assertIn(b'1073741824', content)
        self.assertFalse(set_rate_profile(self.root, 'ai'))
        self.assertTrue(set_limit(self.root, 300))
        self.assertTrue(set_rate_profile(self.root, 'default'))
        self.assertEqual(self.config.read_bytes().count(RATE_MARKER), 1)
        self.assertEqual(self.config.read_bytes().count(MARKER), 1)
        self.assertIn(b'314572800', self.config.read_bytes())
        self.assertIn(b'10485760', self.config.read_bytes())
        self.assertIn(b'20971520', self.config.read_bytes())

    def test_request_limit_after_profile(self):
        set_rate_profile(self.root, 'ai')
        set_limit(self.root, 1024)
        self.assertFalse(set_rate_profile(self.root, 'ai'))
        self.assertFalse(set_limit(self.root, 1024))

    def test_reject_unmanaged_override(self):
        content = self.original + b'ENV["' + KEY + b'"] = "100"\n'
        self.config.write_bytes(content)
        with self.assertRaisesRegex(ValueError, 'Unmanaged'):
            set_limit(self.root, 1024)
        self.assertEqual(self.config.read_bytes(), content)

    def test_max_request_size_for_large_base64_assets(self):
        self.assertTrue(set_limit(self.root, 1536))
        self.assertIn(b'1610612736', self.config.read_bytes())
        self.assertFalse(set_limit(self.root, 1536))
        # The 1000 MiB rate threshold is separate from the request size cap.
        self.assertTrue(set_rate_profile(self.root, 'ai'))
        self.assertIn(b'1610612736', self.config.read_bytes())

    def test_reject_invalid_size(self):
        for size in (0, -1, 1537):
            with self.assertRaises(ValueError):
                set_limit(self.root, size)
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_reject_symlink(self):
        target = self.root / 'target'
        target.write_bytes(self.original)
        self.config.unlink()
        self.config.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'regular'):
            set_limit(self.root, 1024)
        self.assertEqual(target.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()
