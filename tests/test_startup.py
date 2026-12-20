"""Per-user desktop integration, including upgrades from the old installer."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from linkwatch import startup
from linkwatch.core import Settings


class StartupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='LinkWatch desktop ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, XDG_CONFIG_HOME=str(self.root), APPIMAGE='')
        env.start()
        self.addCleanup(env.stop)
        self.path = self.root / 'autostart' / f'{startup.APP_ID}.desktop'

    def test_old_profile_and_explicit_modes(self):
        path = self.root / 'settings.json'
        path.write_text('{"theme":"Aero"}')
        previous = Settings.load(path)
        self.assertEqual(previous.startup_mode, 'login-tray')
        for mode in ('window', 'tray', 'login-tray'):
            expected = replace(previous, startup_mode=mode)
            expected.save(path)
            self.assertEqual(Settings.load(path), expected)
        path.write_text('{"startup_mode":true}')
        with self.assertRaises(ValueError):
            Settings.load(path)
        self.assertFalse(self.path.exists())

    def test_desktop_disabling_is_respected(self):
        self.assertFalse(startup.autostart_enabled())
        legacy = startup.desktop_entry(self.root, True).replace(' --login\n', ' --minimized\n')
        startup.write_atomic(self.path, legacy)
        self.assertTrue(startup.autostart_enabled())
        for disabled in (legacy + 'Hidden=true\n', legacy.replace('enabled=true', 'enabled=false')):
            startup.write_atomic(self.path, disabled)
            self.assertFalse(startup.autostart_enabled())
            startup.save_preferences(Settings(), Settings(theme='Aero'), None)
            self.assertEqual(self.path.read_text(), disabled)

    def test_appimage_keeps_stable_quoted_path(self):
        image = self.root / 'LinkWatch 100% $HOME.appimage'
        image.touch(mode=0o755)
        with patch.dict(os.environ, APPIMAGE=str(image), APPDIR='/tmp/.mount_LinkWatch'):
            startup.save_preferences(Settings(), Settings(), True)
        text = self.path.read_text()
        self.assertIn(f'Exec="{self.root}/LinkWatch 100%% \\\\$HOME.appimage" --login\n', text)
        self.assertNotIn('/tmp/.mount_', text)
        self.assertTrue(startup.autostart_enabled())
        if shutil.which('desktop-file-validate'):
            subprocess.run(['desktop-file-validate', self.path], check=True)
        with patch.dict(os.environ, APPIMAGE=str(image), APPDIR='/tmp/appimage_extracted_abc'):
            extracted = startup.login_entry()
            self.assertIn('" --appimage-extract-and-run --login\n', extracted)
            self.assertNotIn('appimage_extracted_', extracted)
        startup.save_preferences(Settings(), Settings(), False)
        self.assertFalse(self.path.exists())

    def test_checkout_uses_module_and_working_directory(self):
        entry = startup.login_entry()
        self.assertIn(' -m linkwatch --login\n', entry)
        self.assertIn(f'Path={Path(__file__).resolve().parents[1]}\n', entry)
        with patch.dict(os.environ, APPIMAGE=str(self.root / 'missing.AppImage')):
            with self.assertRaises(ValueError):
                startup.save_preferences(Settings(), Settings(startup_mode='tray'), True)

    def test_restricted_autostart_and_fuse_free_desktop(self):
        with patch.object(Path, 'open', side_effect=PermissionError):
            self.assertFalse(startup.autostart_enabled())
        with patch.dict(os.environ, APPDIR='', APPIMAGE_EXTRACT_AND_RUN='1'):
            text = startup.desktop_entry(None, True, appimage=self.root / 'LinkWatch.AppImage')
            self.assertIn('" --appimage-extract-and-run --login\n', text)
            self.assertEqual(text.count('--appimage-extract-and-run'), 1)
        self.assertFalse(self.path.exists())

    def test_failed_updates_do_not_change_other_setting(self):
        old = Settings(theme='Aero')
        old.save()
        new = replace(old, startup_mode='tray')
        with patch.object(startup, 'write_atomic', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                startup.save_preferences(old, new, True)
        self.assertFalse(self.path.exists())
        self.assertEqual(Settings.load(), old)
        startup.write_atomic(self.path, startup.login_entry())
        with patch.object(Settings, 'save', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                startup.save_preferences(old, new, False)
        self.assertTrue(startup.autostart_enabled())
