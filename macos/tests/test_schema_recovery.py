from pathlib import Path
import tempfile
import unittest

from repair_schema import STATE, archive_attempt, patched_code, verify_failed_log

CLI = Path(__file__).resolve().parents[1] / 'gitlab-native'
FAILED = (
    '+ initdb -D /tmp/db\n'
    '+ bundle exec rake gitlab:setup\n'
    'psql:/tmp/app/db/structure.sql:52817: ERROR:  out of shared memory\n'
    'HINT:  You might need to increase "max_locks_per_transaction".\n'
    'psql --single-transaction --file /tmp/app/db/structure.sql gitlabhq_production\n'
    'Tasks: TOP => db:reset => db:setup => db:schema:load\n'
)


class SchemaRecoveryTests(unittest.TestCase):
    def test_exact_failed_log(self):
        verify_failed_log(FAILED)
        for invalid in (FAILED + '+ bundle exec rake gitlab:setup\n',
                        FAILED.replace('--single-transaction', ''),
                        FAILED.replace('out of shared memory', 'other error'),
                        FAILED.replace('db:schema:load', 'db:seed')):
            with self.assertRaises(ValueError):
                verify_failed_log(invalid)

    def test_patch_roundtrip(self):
        original, corrected = patched_code(CLI.read_text())
        self.assertEqual(corrected, CLI.read_bytes())
        self.assertNotEqual(original, corrected)
        self.assertEqual(patched_code(original.decode()), (original, corrected))
        with self.assertRaises(ValueError):
            patched_code('print("unknown")')

    def test_archive_keeps_database_and_build_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in STATE[:-1]:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            (root / STATE[-1]).mkdir(parents=True)
            (root / STATE[-1] / 'PG_VERSION').write_text('17')
            (root / '.built-gems').write_text('ok')
            backup = archive_attempt(root)
            for name in STATE:
                self.assertFalse((root / name).exists())
                self.assertTrue((backup / name).exists())
            self.assertEqual((backup / STATE[-1] / 'PG_VERSION').read_text(), '17')
            self.assertTrue((root / '.built-gems').exists())

    def test_archive_rolls_back_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / STATE[0]).write_text('ok')
            with self.assertRaises(FileNotFoundError):
                archive_attempt(root)
            self.assertEqual((root / STATE[0]).read_text(), 'ok')


if __name__ == '__main__':
    unittest.main()
