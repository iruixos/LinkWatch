"""The system Qt image must stay independent of the build machine's CPU tier."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

from linkwatch.core import VERSION
from linkwatch.startup import APP_ID


ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / 'packaging/appimage'


@unittest.skipUnless(platform.machine() == 'x86_64' and shutil.which('mksquashfs')
                     and shutil.which('readelf'), 'requires x86-64 Linux AppImage build tools')
class SystemQtImageTests(unittest.TestCase):
    def test_payload_contains_only_portable_assets_and_uses_system_python(self):
        with tempfile.TemporaryDirectory(prefix='LinkWatch image ') as tmp:
            directory = Path(tmp)
            subprocess.run([sys.executable, PACKAGING / 'build.py', '--system-qt', '--runtime',
                            PACKAGING / 'portable-runtime-x86_64', '--output-dir', directory],
                           check=True, stdout=subprocess.DEVNULL)
            image = directory / f'LinkWatch-{VERSION}-x86_64-system-qt.AppImage'
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            self.assertEqual(image.with_suffix('.AppImage.sha256').read_text(), f'{digest}  {image.name}\n')
            subprocess.run([image, '--appimage-extract'], cwd=directory, check=True,
                           stdout=subprocess.DEVNULL)
            appdir = directory / 'squashfs-root'
            desktop = (appdir / f'{APP_ID}.desktop').read_text()
            self.assertIn(f'X-AppImage-Version={VERSION}\n', desktop)
            self.assertIn(f'Icon={APP_ID}\n', desktop)
            public = appdir / 'usr/updates/public.pem'
            self.assertEqual(public.read_bytes(), (ROOT / 'packaging/updater/public.pem').read_bytes())
            self.assertEqual((appdir / 'usr/share/linkwatch/CHANGELOG.md').read_bytes(),
                             (ROOT / 'CHANGELOG.md').read_bytes())
            self.assertEqual((appdir / 'usr/share/linkwatch/linkwatch/skyline.png').read_bytes(),
                             (ROOT / 'linkwatch/skyline.png').read_bytes())
            for name in ('wifi_channels.py', 'wifi_vendor.py'):
                self.assertEqual((appdir / 'usr/share/linkwatch/linkwatch' / name).read_bytes(),
                                 (ROOT / 'linkwatch' / name).read_bytes())
            der = subprocess.check_output(['openssl', 'pkey', '-pubin', '-in', public, '-outform', 'DER'])
            details = subprocess.check_output([image, '--appimage-extract-and-run', '--update-info'])
            channel = 'stable' if VERSION.replace('.', '').isdigit() else 'preview'
            self.assertEqual(json.loads(details), dict(app='LinkWatch', version=VERSION, revision=1,
                edition='x86_64-system-qt', channel=channel, key_sha256=hashlib.sha256(der).hexdigest()))
            self.assertEqual(details.strip(), (appdir / 'usr/updates/build.json').read_bytes())
            self.assertTrue((appdir / 'usr/updates/supervisor.py').is_file())
            self.assertEqual((appdir / 'usr/share/licenses/LinkWatch/axi-design.txt').read_bytes(),
                             (ROOT / 'docs/axi-design.txt').read_bytes())
            for path in appdir.rglob('*'):
                if path.is_file():
                    with path.open('rb') as content:
                        self.assertNotEqual(content.read(4), b'\x7fELF', str(path))
            self.assertEqual((appdir / 'run-linkwatch').read_text().splitlines()[0], '#!/usr/bin/python3 -I')
            # Python -I must ignore even an unusable user-supplied PYTHONHOME.
            env = {**os.environ, 'PYTHONHOME': '/nonexistent-linkwatch-test'}
            available = subprocess.run(['/usr/bin/python3', '-I', '-c',
                                        'from PySide6 import QtCore, QtGui, QtNetwork, QtSvg, QtWidgets'],
                                       capture_output=True)
            if available.returncode == 0:
                version = subprocess.check_output([appdir / 'AppRun', '--version'], cwd=directory,
                                                  env=env, text=True).strip()
                self.assertEqual(version, VERSION)

            helper = directory / "LinkWatch user's helper"
            subprocess.run([image, '--appimage-extract-and-run', '--extract-traffic-helper', helper.name],
                           cwd=directory, check=True, capture_output=True)
            for name in ('install-traffic-helper.sh', 'native/traffic-counter.c', 'LICENSE'):
                self.assertEqual((helper / name).read_bytes(), (ROOT / name).read_bytes())
            self.assertTrue(os.access(helper / 'install-traffic-helper.sh', os.X_OK))
            if shutil.which('cc'):
                subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                                '-o', directory / 'traffic-counter', helper / 'native/traffic-counter.c'],
                               check=True)

            # A user must be able to extract on a machine without the GUI runtime.
            launcher = appdir / 'AppRun'
            (appdir / 'run-linkwatch').unlink()
            subprocess.run([launcher, '--extract-traffic-helper', directory / 'offline-helper'],
                           check=True, capture_output=True)
            existing = helper / 'install-traffic-helper.sh'
            existing.write_text('keep me')
            link = directory / 'helper-link'
            link.symlink_to(helper, target_is_directory=True)
            for args in ([], [helper], [link], [helper, 'extra']):
                outcome = subprocess.run([launcher, '--extract-traffic-helper', *args], capture_output=True)
                self.assertNotEqual(outcome.returncode, 0)
            self.assertEqual(existing.read_text(), 'keep me')
