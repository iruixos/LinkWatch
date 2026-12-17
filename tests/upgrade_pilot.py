"""Exercise real GUI upgrades on disposable AppImages, without a web server.

Run explicitly as a regular user. All test transport and button automation are
inserted only in the temporary builds. No production code supports test feeds.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKER = ROOT / 'packaging/appimage'
FIRST, NEXT, BROKEN = '1.0.5', '1.0.6', '1.0.7'

# Exercise the normal HTTPS redirect and bounded response path, replacing only
# the connection at its network boundary with a local HTTP response.
TRANSPORT = r'''
import io
class FixtureConnection:
    def __init__(self, host, **kwargs):
        self.host = host

    def request(self, method, path, headers):
        assert method == 'GET' and 'Authorization' not in headers
        self.path = path
        with (Path.home() / 'requests').open('a') as log:
            print(self.host, path, file=log)

    def getresponse(self):
        name = self.path.split('/')[-1]
        folder = Path.home() / 'release'
        if self.host == 'github.com':
            if name.startswith('updates-v1.json'):
                assert self.path == '/iruixos/LinkWatch/releases/latest/download/' + name
            else:
                tag = json.loads((folder / 'updates-v1.json').read_text())['tag']
                assert self.path == '/iruixos/LinkWatch/releases/download/' + tag + '/' + name
            data = ('HTTP/1.1 302 Found\r\nLocation: https://release-assets.githubusercontent.com/'
                    + name + '\r\nContent-Length: 0\r\n\r\n').encode()
        else:
            assert self.host == 'release-assets.githubusercontent.com'
            content = (folder / name).read_bytes()
            data = f'HTTP/1.1 200 OK\r\nContent-Length: {len(content)}\r\n\r\n'.encode() + content
        self.makefile = lambda mode: io.BytesIO(data)
        result = http.client.HTTPResponse(self)
        result.begin()
        return result

    def close(self):
        pass
http.client.HTTPSConnection = FixtureConnection
'''

DRIVER = r'''
        # Offscreen pilot only. Trigger actual Qt controls in response to messages.
        from PySide6.QtCore import QTimer as PilotTimer
        mode = (Path.home() / 'scenario').read_text()
        dialog = window.updates
        def pilot_event(event):
            with (Path.home() / 'events').open('a') as log:
                print(VERSION, event, file=log, flush=True)
        def pilot():
            state = dialog.state
            if mode == 'disabled':
                assert dialog.supported and state == 'idle' and not dialog.auto.isActive()
                pilot_event('disabled')
                window.quit_app()
                return
            if state == 'idle' and not dialog.supported and not dialog.channel:
                pilot_event(f'{state} {dialog.channel} {dialog.status}, {os.environ.get("APPIMAGE")} / {os.environ.get("APPDIR")}')
                app.exit(54)
                return
            if state in ('idle', 'checking', 'progress', 'installing'):
                assert dialog.isVisible() == (state == 'installing')
                PilotTimer.singleShot(80, pilot)
                return
            pilot_event(state + ' ' + dialog.status)
            if state in ('ready', 'updated') or mode == 'rollback':
                assert dialog.isVisible() and app.activeModalWidget() is dialog
            else:
                assert not dialog.isVisible()  # silent current build or background error
            if state == 'ready':
                dialog.grab().save(str(Path.home() / 'ready.png'))
                if mode == 'later':
                    dialog.dismiss.click()
                    assert not dialog.isVisible() and not dialog.restart
                    window.version_label.linkActivated.emit('#updates')
                    assert dialog.isVisible()
                    dialog.dismiss.click()
                    window.quit_app()
                else:
                    dialog.install.click()
            else:
                window.quit_app()
        pilot_event('primary')
        PilotTimer.singleShot(3600 if mode == 'disabled' else 200, pilot)
        PilotTimer.singleShot(30000, lambda: app.exit(55))
'''


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_fixture(work, version, edition):
    """Use the unchanged packager in a temporary project with its own public key."""
    project = work / version
    project.mkdir()
    for name in ('packaging', 'linkwatch', 'native'):
        shutil.copytree(ROOT / name, project / name, ignore=shutil.ignore_patterns('__pycache__'))
    for name in ('installer.py', 'LICENSE', 'install-traffic-helper.sh', 'sign_updates.py'):
        shutil.copy2(ROOT / name, project / name)
    source = project / 'linkwatch/core.py'
    original = source.read_text()
    import re
    source.write_text(re.sub(r"^VERSION = .*", f"VERSION = '{version}'", original, flags=re.M))
    shutil.copy2(work / 'pilot.pub', project / 'packaging/updater/public.pem')
    client = project / 'packaging/updater/releases.py'
    client.write_text(client.read_text() + TRANSPORT)
    gui = project / 'linkwatch/app.py'
    content = gui.read_text()
    if version == BROKEN:
        content = content.replace('    os.umask(0o077)', '    return 24  # fail after the --version preflight')
    else:
        content = content.replace('        exit_code = app.exec()', DRIVER + '\n        exit_code = app.exec()')
    gui.write_text(content)
    subprocess.run([sys.executable, '-B', project / 'packaging/appimage/build.py',
                    *(['--system-qt'] if edition == 'x86_64-system-qt' else []),
                    '--runtime', PACKER / 'portable-runtime-x86_64', '--output-dir', work],
                   check=True, stdout=subprocess.DEVNULL)
    image = work / f'LinkWatch-{version}-{edition}.AppImage'
    require(image.is_file(), f'Expected {edition} AppImage')
    return image


def publish(work, version, image):
    metadata = work / (version + '-signed')
    subprocess.run([sys.executable, '-B', work / version / 'sign_updates.py', 'create',
                    '--out', metadata, '--key', work / 'pilot.pem',
                    '--passphrase-file', work / 'passphrase', image],
                   check=True, stdout=subprocess.DEVNULL)
    folder = work / 'release'
    folder.mkdir(exist_ok=True)
    shutil.copy2(image, folder / image.name)
    for name in ('updates-v1.json', 'updates-v1.json.sig'):
        shutil.copy2(metadata / name, folder / name)


def pilot(work, screenshot, edition):
    work = work.resolve()
    password = work / 'passphrase'
    password.write_text(secrets.token_hex(32))
    password.chmod(0o600)
    subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-aes-256-cbc',
                    '-pass', f'file:{password}', '-out', work / 'pilot.pem'], check=True)
    subprocess.run(['openssl', 'pkey', '-in', work / 'pilot.pem', '-passin', f'file:{password}',
                    '-pubout', '-out', work / 'pilot.pub'], check=True)
    old, new, broken = (make_fixture(work, v, edition) for v in (FIRST, NEXT, BROKEN))
    live = work / 'My LinkWatch – pilot.AppImage'
    shutil.copy2(old, live)
    env = dict(PATH=os.defpath, HOME=str(work), TMPDIR=str(work), QT_QPA_PLATFORM='offscreen',
               XDG_RUNTIME_DIR=str(work), XDG_CONFIG_HOME=str(work / 'config'),
               XDG_DATA_HOME=str(work / 'data'), XDG_STATE_HOME=str(work / 'state'))
    events, requests = work / 'events', work / 'requests'
    state = work / 'state/iruixos-linkwatch'
    settings = work / 'config/iruixos-linkwatch/settings.json'
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({'theme': 'Vapourwave', 'notifications': False}))
    autostart = work / 'config/autostart/org.iruixos.linkwatch.desktop'
    autostart.parent.mkdir()
    autostart.write_text(f'[Desktop Entry]\nExec="{live}" --login\n')
    desktop = checksum(autostart)

    def run(scenario, expected):
        events.write_text('')
        requests.write_text('')
        (work / 'scenario').write_text(scenario)
        outcome = subprocess.run([live, '--appimage-extract-and-run'], cwd=work, env=env,
                                 text=True, capture_output=True, timeout=55)
        log = events.read_text()
        try:
            require(outcome.returncode == 0, outcome)
            require(all(entry in log for entry in expected), log)
            require(not (state / 'instance.lock').exists(), 'Instance lock leaked')
            require(json.loads(settings.read_text())['theme'] == 'Vapourwave', 'Settings lost')
            require(checksum(autostart) == desktop, 'Changed login path')
            with sqlite3.connect(state / 'events.sqlite3') as db:
                count = db.execute("SELECT count(*) FROM events WHERE kind='monitor'").fetchone()[0]
                require(count > 0 and db.execute('PRAGMA quick_check').fetchone()[0] == 'ok', 'History damaged')
            print(scenario, log.strip().replace('\n', ' / '), flush=True)
            return requests.read_text(), count
        except Exception:
            print(log, requests.read_text(), outcome.stderr, file=sys.stderr)
            if (state / 'app.log').is_file():
                print((state / 'app.log').read_text()[-2048:], file=sys.stderr)
            raise

    publish(work, NEXT, new)
    profile = json.loads(settings.read_text())
    settings.write_text(json.dumps(dict(profile, automatic_updates=False)))
    network, _ = run('disabled', [FIRST + ' disabled'])
    require(not network and checksum(live) == checksum(old), 'Checked for updates with opt-out enabled')
    settings.write_text(json.dumps(dict(profile, automatic_updates=True)))
    network, count = run('later', [FIRST + ' ready'])
    require(checksum(live) == checksum(old) and network.count(new.name) == 2, 'Later or initial download failed')
    if screenshot:
        shutil.copy2(work / 'ready.png', screenshot)
    network, current = run('restart', [FIRST + ' ready', NEXT + ' updated'])
    require(checksum(live) == checksum(new) and new.name not in network, 'Did not reuse staged file')
    require(network.count('github.com /iruixos/LinkWatch/releases/latest/download/updates-v1.json\n') == 1,
            'Duplicate startup check')
    require(current > count, 'Previous events lost')
    network, _ = run('current', [NEXT + ' current'])
    require('.AppImage' not in network, 'Current version downloaded again')
    publish(work, BROKEN, broken)
    run('rollback', [NEXT + ' ready', NEXT + ' error', 'previous copy is intact'])
    require(checksum(live) == checksum(new), 'Rollback failed')
    network, _ = run('quarantine', [NEXT + ' error', 'failed to start earlier'])
    require('.AppImage' not in network and checksum(live) == checksum(new), 'Retried a failed release')
    print('Verified opt-out, Later, same-path restart, preserved profile, rollback and quarantine.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshot', type=Path)
    parser.add_argument('--bundled', action='store_true', help='Exercise a local v3 bundle on Arch')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='LinkWatch pilot ') as tmp:
        pilot(Path(tmp), args.screenshot, 'x86_64-v3' if args.bundled else 'x86_64-system-qt')
