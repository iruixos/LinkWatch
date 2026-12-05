from pathlib import Path
import tempfile
import os
import unittest
from unittest.mock import patch
import installer

class InstallTests(unittest.TestCase):
    def test_install_update_uninstall(self):
        with tempfile.TemporaryDirectory(prefix='linkwatch install ') as td:
            base = Path(td)
            env = {'XDG_DATA_HOME': str(base/'data'), 'XDG_CONFIG_HOME': str(base/'config'), 'XDG_STATE_HOME': str(base/'state')}
            with patch.dict(os.environ, env):
                installer.install('--autostart')
                root, menu, startup = installer.locations()
                self.assertTrue((root/'linkwatch-launch').is_file())
                self.assertTrue((root/'linkwatch/discovery.py').is_file())
                self.assertTrue((root/'linkwatch/brandcredit.py').is_file())
                bundled_files = ('brandheader.py', 'brand-cube.svg', 'brand-wordmark.svg',
                                 'network-hardware.svg', 'traffic.py', 'trafficgraph.py', 'neighbors.py')
                source = Path(installer.__file__).resolve().parent / 'linkwatch'
                for name in bundled_files:
                    installed = root / 'linkwatch' / name
                    self.assertEqual(installed.read_bytes(), (source / name).read_bytes())
                    installed.unlink()
                self.assertTrue(menu.is_file())
                self.assertIn('--minimized', startup.read_text())
                state = base/'state/iruixos-linkwatch/events.sqlite3'
                state.parent.mkdir(parents=True)
                state.write_text('preserve')
                installer.install('')
                self.assertTrue(startup.exists())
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
                for name in bundled_files:
                    self.assertFalse((root / 'linkwatch' / name).exists())
                self.assertEqual(unrelated.read_bytes(), b'preserve')
                self.assertEqual(state.read_text(), 'preserve')
