import runpy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from repair_postgres import revisions, verify_init_log

CLI = Path(__file__).resolve().parents[1] / 'gitlab-native'
Instance = runpy.run_path(str(CLI))['Instance']


class PostgresRecoveryTests(unittest.TestCase):
    def test_repair_round_trip(self):
        fixed = CLI.read_bytes()
        original, corrected = revisions(fixed.decode())
        self.assertNotEqual(original, fixed)
        self.assertEqual(corrected, fixed)
        self.assertEqual(revisions(original.decode()), (original, corrected))

    def test_reject_unknown_code(self):
        with self.assertRaises(ValueError):
            revisions('print("unrelated")')

    def test_reject_partial_or_destructive_init_log(self):
        good = '\n+ initdb -D /tmp/db\nSuccess. You can now start the database server using:\n'
        verify_init_log(good)
        for bad in ('+ initdb -D /tmp/db\n', good + '+ createdb gitlabhq_production\n',
                    good + '+ bundle exec rake gitlab:setup\n'):
            with self.assertRaises(ValueError):
                verify_init_log(bad)

    def test_locale_in_agent(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = Instance(Path(temp))
            env = {key: 'value' for key in ('HOME', 'TMPDIR', 'GEM_HOME', 'GEM_PATH',
                   'BUNDLE_GEMFILE', 'BUNDLE_PATH', 'BUNDLE_WITHOUT', 'BUNDLE_DEPLOYMENT',
                   'RAILS_ENV', 'GIT_CONFIG_NOSYSTEM', 'GIT_CONFIG_GLOBAL', 'PGPASSFILE')}
            env['PATH'] = '/usr/bin:/bin'
            instance.runtime_env = Mock(return_value=env)
            instance.service_args = Mock(return_value={'postgres': ['sh'], 'redis': ['sh']})
            self.assertEqual(instance.agent('postgres')['EnvironmentVariables']['LC_ALL'], 'C')
            self.assertNotIn('LC_ALL', instance.agent('redis')['EnvironmentVariables'])

    def test_retry_before_setup_does_not_repeat_initdb(self):
        with tempfile.TemporaryDirectory() as temp:
            instance = Instance(Path(temp))
            instance.require_current_revision = Mock()
            instance.ensure_no_jobs = Mock()
            marks = {'built-' + stage for stage in ('workhorse', 'shell', 'gitaly', 'gems', 'yarn')}
            instance.marked = marks.__contains__
            instance.mark = marks.add
            instance.start_backend = Mock(side_effect=RuntimeError('not ready'))
            instance.stop = Mock()
            pg = instance.data / 'postgres'
            def initdb(*args, **kwargs):
                pg.mkdir(parents=True)
                (pg / 'PG_VERSION').write_text('17')
            instance.command = Mock(side_effect=initdb)
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, 'not ready'):
                    instance.init()
            self.assertEqual(instance.command.call_count, 1)
            self.assertIn('pg-cluster-created', marks)
            self.assertNotIn('setup-attempted', marks)
            marks.add('setup-attempted')
            with self.assertRaisesRegex(RuntimeError, 'setup already attempted'):
                instance.init()
            self.assertEqual(instance.command.call_count, 1)


if __name__ == '__main__':
    unittest.main()
