import contextlib
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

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


    def test_forward_commands_to_retained_runtime(self):
        main = launcher['main']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            saved = root / 'installer/macos/gitlab-native'
            execute = Mock()
            # execv never returns. Simulate this in the launcher.
            execute.side_effect = SystemExit(0)
            fake_runtime = {'safe_root': lambda path: Path(path)}
            with patch.dict(main.__globals__, {'execute': execute, 'retained_runtime': Mock(return_value=saved)}), \
                    patch('runpy.run_path', return_value=fake_runtime), \
                    patch.object(sys, 'argv', ['gitlab', '--instance', str(root), 'check']):
                with self.assertRaises(SystemExit):
                    main()
            execute.assert_called_once_with(saved, ['--instance', str(root), 'check'])

    def test_configure_api_on_existing_instance(self):
        main = launcher['main']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            saved = root / 'installer/macos/gitlab-native'
            instance = Mock()
            instance.lock.return_value = contextlib.nullcontext()
            fake_runtime = {'safe_root': lambda path: Path(path), 'Instance': Mock(return_value=instance),
                            'platform_check': Mock()}
            with patch.dict(main.__globals__, {'retained_runtime': Mock(return_value=saved)}), \
                    patch('runpy.run_path', return_value=fake_runtime), \
                    patch.object(main.__globals__['api_limits'], 'set_limit') as limit, \
                    patch.object(sys, 'argv', ['gitlab', '--instance', str(root), 'configure',
                                               '--api-max-request-mib', '1024']):
                main()
                limit.assert_called_once_with(root, 1024)
                instance.lock.assert_called_once_with()

    def test_configure_api_rate_profile_on_existing_instance(self):
        main = launcher['main']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            saved = root / 'installer/macos/gitlab-native'
            instance = Mock()
            instance.lock.return_value = contextlib.nullcontext()
            fake_runtime = {'safe_root': lambda path: Path(path), 'Instance': Mock(return_value=instance),
                            'platform_check': Mock()}
            with patch.dict(main.__globals__, {'retained_runtime': Mock(return_value=saved)}), \
                    patch('runpy.run_path', return_value=fake_runtime), \
                    patch.object(main.__globals__['api_limits'], 'apply_rate_patch') as apply_patch, \
                    patch.object(main.__globals__['api_limits'], 'set_rate_profile') as profile, \
                    patch.object(sys, 'argv', ['gitlab', '--instance', str(root), 'configure',
                                               '--api-rate-profile', 'ai']):
                main()
                instance.ensure_no_jobs.assert_called_once_with()
                apply_patch.assert_called_once_with(root, ROOT)
                profile.assert_called_once_with(root, 'ai')

    def test_restart_waits_for_legacy_shutdown(self):
        main = launcher['main']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            saved = root / 'installer/macos/gitlab-native'
            instance = Mock()
            execute = Mock(side_effect=SystemExit(0))
            fake_runtime = {'safe_root': lambda path: Path(path), 'Instance': Mock(return_value=instance)}
            with patch.dict(main.__globals__, {'execute': execute, 'retained_runtime': Mock(return_value=saved)}), \
                    patch('runpy.run_path', return_value=fake_runtime), \
                    patch('subprocess.run') as stop, \
                    patch.object(sys, 'argv', ['gitlab', '--instance', str(root), 'restart']):
                with self.assertRaises(SystemExit):
                    main()
                stop.assert_called_once_with([sys.executable, '-B', str(saved), '--instance', str(root), 'stop'], check=True)
                instance.wait_stopped.assert_called_once_with()
                execute.assert_called_once_with(saved, ['--instance', str(root), 'start'])


if __name__ == '__main__':
    unittest.main()
