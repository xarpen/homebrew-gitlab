import json
import os
from pathlib import Path
import tempfile
import unittest

from native_report import instance_report


class NativeReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'instance'

    def prepare(self):
        self.root.mkdir(mode=0o700)
        (self.root / 'logs').mkdir(mode=0o700)
        (self.root / 'instance.json').write_text(json.dumps({
            'uid': os.getuid(), 'root': str(self.root), 'version': '19.6.2', 'revision': 'a' * 64,
            'secret': 'do-not-include-this-value',
        }))

    def test_missing_instance(self):
        report = instance_report(self.root)
        self.assertFalse(report['prepared'])
        self.assertEqual(report['log_sizes_bytes'], {})
        self.assertFalse(self.root.exists())

    def test_report_metadata_only(self):
        self.prepare()
        (self.root / '.built-workhorse').write_text('ok')
        (self.root / 'logs/workhorse.log').write_text('secret token 123')
        (self.root / 'logs/custom-password.log').write_text('another secret')
        report = instance_report(self.root)
        self.assertTrue(report['prepared'])
        self.assertTrue(report['stages']['built-workhorse'])
        self.assertFalse(report['stages']['initialized'])
        self.assertEqual(report['log_sizes_bytes'], {'workhorse.log': 16})
        rendered = json.dumps(report)
        for secret in ('secret', 'token 123', 'custom-password', str(self.root)):
            self.assertNotIn(secret, rendered)

    def test_untrusted_metadata_and_log_symlink(self):
        self.prepare()
        (self.root / 'instance.json').write_text(json.dumps({
            'uid': os.getuid(), 'root': str(self.root), 'version': 'secret-value', 'revision': 'not-a-sha',
        }))
        (self.root / 'logs/gitaly.log').symlink_to(self.root / 'instance.json')
        report = instance_report(self.root)
        self.assertFalse(report['prepared'])
        self.assertIsNone(report['version'])
        self.assertIsNone(report['revision'])
        self.assertEqual(report['log_sizes_bytes'], {})

    def test_nonprivate_directory_rejected(self):
        self.root.mkdir(mode=0o755)
        with self.assertRaises(RuntimeError):
            instance_report(self.root)


if __name__ == '__main__':
    unittest.main()
