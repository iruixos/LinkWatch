from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from build_release import build
from linkwatch.core import VERSION


class SourceReleaseTests(unittest.TestCase):
    def test_extracted_release_contains_helper_and_rebuilds(self):
        with TemporaryDirectory() as temp:
            target = Path(temp)
            archive = build(target)
            prefix = f'iruixos-linkwatch-{VERSION}'
            self.assertEqual(archive.name, f'{prefix}.zip')
            digest = sha256(archive.read_bytes()).hexdigest()
            self.assertEqual((target / 'SHA256SUMS').read_text(), f'{digest}  {archive.name}\n')
            with ZipFile(archive) as bundle:
                for name, mode in (
                    ('install.sh', 0o755), ('install-traffic-helper.sh', 0o755),
                    ('native/traffic-counter.c', 0o644), ('LICENSE', 0o644),
                    ('packaging/appimage/AppRun', 0o755), ('packaging/appimage/arch-qt.sh', 0o755),
                    ('packaging/appimage/portable-runtime-x86_64', 0o755),
                    ('.github/workflows/appimage.yml', 0o644),
                    ('packaging/updater/public.pem', 0o644),
                    ('packaging/updater/coordination.py', 0o644),
                    ('packaging/updater/releases.py', 0o644),
                    ('packaging/updater/supervisor.py', 0o644),
                    ('linkwatch/updates.py', 0o644), ('sign_updates.py', 0o644), ('.gitattributes', 0o644),
                    ('linkwatch/activity.py', 0o644), ('linkwatch/activitycontroller.py', 0o644),
                    ('linkwatch/activityview.py', 0o644), ('linkwatch/socketdiag.py', 0o644),
                    ('linkwatch/usage.py', 0o644), ('linkwatch/activitystore.py', 0o644),
                    ('linkwatch/usageview.py', 0o644), ('linkwatch/usageplot.py', 0o644),
                    ('tests/test_usage.py', 0o644),
                    ('linkwatch/skyline.png', 0o644),
                    ('linkwatch/adapterview.py', 0o644), ('linkwatch/monitor.py', 0o644),
                    ('linkwatch/trace.py', 0o644), ('linkwatch/traceaxi.py', 0o644),
                    ('linkwatch/tracegraph.py', 0o644),
                    ('linkwatch/tracewidgets.py', 0o644), ('linkwatch/tracepages.py', 0o644),
                    ('tests/test_trace.py', 0o644),
                    ('linkwatch/networkinfo.py', 0o644), ('linkwatch/tunnels.py', 0o644),
                    ('linkwatch/routes.py', 0o644), ('tests/test_networkinfo.py', 0o644),
                    ('tests/test_tunnels.py', 0o644), ('tests/test_routes.py', 0o644),
                    ('tests/test_multimonitor.py', 0o644), ('docs/axi-design.txt', 0o644),
                    ('docs/monitoring.md', 0o644), ('docs/general.png', 0o644),
                    ('docs/preferences-adapters.png', 0o644), ('docs/adapters.png', 0o644),
                    ('docs/connections.png', 0o644),
                    ('tests/test_usage_ui.py', 0o644),
                ):
                    entry = bundle.getinfo(f'{prefix}/{name}')
                    self.assertEqual((entry.external_attr >> 16) & 0o777, mode, name)
                bundle.extractall(target)
            source = target / prefix
            subprocess.run([sys.executable, 'build_release.py'], cwd=source,
                           check=True, stdout=subprocess.PIPE)
            self.assertEqual((source / 'dist' / archive.name).read_bytes(), archive.read_bytes())
            public = source / 'packaging/updater/public.pem'
            public.write_bytes(public.read_bytes() + b'additional credentials')
            failed = subprocess.run([sys.executable, 'build_release.py'], cwd=source, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual((source / 'dist' / archive.name).read_bytes(), archive.read_bytes())
