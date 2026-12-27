from pathlib import Path
from contextlib import redirect_stderr
from io import StringIO
import subprocess
import tempfile
import os
import unittest
from unittest.mock import patch
import installer

class InstallTests(unittest.TestCase):
    def test_beta_and_regular_installer_have_independent_paths(self):
        from linkwatch.core import VERSION
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            with patch.dict(os.environ, {f'XDG_{k}_HOME': str(base / k) for k in ('DATA', 'STATE', 'CONFIG')}):
                beta = '-beta.' in VERSION
                profile = 'iruixos-linkwatch-beta' if beta else 'iruixos-linkwatch'
                desktop = 'org.iruixos.linkwatch.beta.desktop' if beta else 'org.iruixos.linkwatch.desktop'
                root, menu, startup = installer.locations()
                self.assertEqual(root, base / 'DATA' / profile)
                self.assertEqual(menu, base / 'DATA/applications' / desktop)
                self.assertEqual(startup, base / 'CONFIG/autostart' / desktop)
                self.assertEqual(installer.state_dir(), base / 'STATE' / profile)
                self.assertEqual(installer.config_dir(), base / 'CONFIG' / profile)

    def test_helper_options_combine_with_autostart(self):
        self.assertIsNone(installer.install_options([]).traffic_helper)
        for startup in ('--autostart', '--no-autostart'):
            for flag, expected in (('--with-traffic-helper', True), ('--without-traffic-helper', False)):
                for arguments in ([flag, startup], [startup, flag]):
                    options = installer.install_options(arguments)
                    self.assertEqual(options.autostart, startup)
                    self.assertIs(options.traffic_helper, expected)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            installer.install_options(['--with-traffic-helper', '--without-traffic-helper'])

    @patch('installer.subprocess.run')
    @patch('installer.sys.stdout.isatty', return_value=True)
    @patch('installer.sys.stdin.isatty', return_value=True)
    @patch('builtins.input')
    def test_optional_helper_setup(self, prompt, stdin_tty, stdout_tty, run):
        with patch('installer.os.access', return_value=False):
            stdin_tty.return_value = False
            installer.setup_traffic_helper(None)
            stdin_tty.return_value = True
            installer.setup_traffic_helper(False)
            prompt.assert_not_called()
            prompt.return_value = ''
            installer.setup_traffic_helper(None)
            prompt.assert_called_once()
            run.assert_not_called()
            prompt.return_value = 'yes'
            installer.setup_traffic_helper(None)
        root, _, _ = installer.locations()
        command = ['sudo', str(root / 'install-traffic-helper.sh')]
        run.assert_called_once_with(command, check=True)
        run.reset_mock()
        prompt.reset_mock()
        with patch('installer.os.access', return_value=True):
            installer.setup_traffic_helper(None)
            run.assert_not_called()
            installer.setup_traffic_helper(True)
        prompt.assert_not_called()
        run.assert_called_once_with(command, check=True)
        run.side_effect = subprocess.CalledProcessError(1, command)
        with self.assertRaisesRegex(RuntimeError, 'LinkWatch is installed.*Traffic helper setup failed'):
            installer.setup_traffic_helper(True)

    def test_install_update_uninstall(self):
        with tempfile.TemporaryDirectory(prefix='linkwatch install ') as td:
            base = Path(td)
            env = {'XDG_DATA_HOME': str(base/'data'), 'XDG_CONFIG_HOME': str(base/'config'), 'XDG_STATE_HOME': str(base/'state')}
            with patch.dict(os.environ, env):
                installer.install('--autostart')
                root, menu, startup = installer.locations()
                self.assertTrue((root/'linkwatch-launch').is_file())
                self.assertIn('exec /usr/bin/python3 -m linkwatch "$@"', (root/'linkwatch-launch').read_text())
                self.assertTrue((root/'linkwatch/discovery.py').is_file())
                self.assertTrue((root/'linkwatch/brandcredit.py').is_file())
                helper_script = root / 'install-traffic-helper.sh'
                helper_source = root / 'native/traffic-counter.c'
                self.assertTrue(os.access(helper_script, os.X_OK))
                self.assertEqual(helper_source.read_bytes(),
                                 (Path(installer.__file__).parent / 'native/traffic-counter.c').read_bytes())
                helper_script.unlink()
                helper_source.unlink()
                bundled_files = ('brandheader.py', 'header_art.py', 'preferences.py', 'preference_widgets.py',
                                 'brand-cube.svg', 'brand-wordmark.svg',
                                 'network-hardware.svg', 'traffic.py', 'trafficgraph.py', 'neighbors.py', 'startup.py')
                source = Path(installer.__file__).resolve().parent / 'linkwatch'
                for name in bundled_files:
                    installed = root / 'linkwatch' / name
                    self.assertEqual(installed.read_bytes(), (source / name).read_bytes())
                    installed.unlink()
                self.assertTrue(menu.is_file())
                self.assertIn(f'Exec="{root}/linkwatch-launch" --login\n', startup.read_text())
                self.assertNotIn('--login', menu.read_text())
                self.assertTrue(installer.autostart_enabled())
                state = base/'state'/installer.PROFILE/'events.sqlite3'
                state.parent.mkdir(parents=True)
                state.write_text('preserve')
                previous = startup.read_text().replace(' --login\n', ' --minimized\n')
                startup.write_text(previous)
                installer.install('')
                self.assertEqual(startup.read_text(), installer.desktop_entry(root, True))
                startup.write_text(previous + 'Hidden=true\n')
                installer.install('')
                self.assertEqual(startup.read_text(), previous + 'Hidden=true\n')
                self.assertFalse(installer.autostart_enabled())
                self.assertTrue(os.access(helper_script, os.X_OK))
                self.assertTrue(helper_source.is_file())
                for name in bundled_files:
                    self.assertEqual((root / 'linkwatch' / name).read_bytes(), (source / name).read_bytes())
                installer.install('--no-autostart')
                self.assertFalse(startup.exists())
                cache = root/'linkwatch/__pycache__'
                cache.mkdir(exist_ok=True)
                unrelated = cache/'user_script.cpython-314.pyc'
                unrelated.write_bytes(b'preserve')
                installer.uninstall()
                self.assertFalse(menu.exists())
                self.assertFalse((root/'linkwatch-launch').exists())
                self.assertFalse((root/'linkwatch/discovery.py').exists())
                self.assertFalse((root/'linkwatch/brandcredit.py').exists())
                self.assertFalse(helper_script.exists())
                self.assertFalse((root / 'native').exists())
                for name in bundled_files:
                    self.assertFalse((root / 'linkwatch' / name).exists())
                self.assertEqual(unrelated.read_bytes(), b'preserve')
                self.assertEqual(state.read_text(), 'preserve')
