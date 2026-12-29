"""Exercise real GUI upgrades on disposable AppImages, without a web server.

Run explicitly as a regular user. All test transport and button automation are
inserted only in the temporary builds. No production code supports test feeds.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKER = ROOT / 'packaging/appimage'
sys.path.insert(0, str(ROOT))
from linkwatch.core import VERSION
sys.path.pop(0)
prefix, patch = re.match(r'^(\d+\.\d+)\.(\d+)', VERSION).groups()
FIRST = VERSION
NEXT, FINAL, BROKEN = (f'{prefix}.{int(patch) + i}' for i in range(1, 4))
PREVIEW = FINAL + '-rc.1'
PREVIEW_TAG = 'early-access'
if VERSION in ('1.1.0', '1.1.1'):
    # Promote the last beta, using disposable test keys and instrumented copies.
    FIRST, NEXT = '1.0.9', '1.0.10'
    PREVIEW, FINAL, BROKEN = '1.1.0-beta.19', VERSION, f'{prefix}.{int(patch)+1}'
    PREVIEW_TAG = 'beta-1.1.0-19'
elif '-beta.' in VERSION:
    # Exercise the actual beta identifier between the two prior stable
    # fixtures and the final build. Keep the live AppImage's original path.
    NEXT, FIRST = re.findall(r'^## (\d+\.\d+\.\d+)(?:\s|$)',
                             (ROOT / 'CHANGELOG.md').read_text(), re.M)[:2]
    PREVIEW, FINAL = VERSION, VERSION.split('-beta.')[0]
    PREVIEW_TAG = 'beta-' + FINAL + '-' + VERSION.split('-beta.')[1]
    BROKEN = f'{prefix}.{int(patch)+1}'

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
        if (Path.home() / 'offline').exists():
            raise OSError('Pilot network disconnected')
        name = self.path.split('/')[-1]
        stable = Path.home() / 'release'
        preview = Path.home() / 'preview'
        # The feed and Latest routes are independent of the signed labels.
        root = '/iruixos/LinkWatch/releases'
        content, location = None, None
        if self.host == 'api.github.com':
            assert self.path == '/repos/iruixos/LinkWatch/releases?per_page=30'
            content = json.dumps([dict(tag_name=(folder / 'github-tag').read_text(),
                                       published_at='2026-12-18T12:00:00Z')
                                  for folder in (stable, preview) if folder.exists()]).encode()
        elif self.host == 'github.com':
            if self.path == root + '.atom':
                content = (b'<truncated' if (Path.home() / 'broken-feed').exists()
                           else (Path.home() / 'releases.atom').read_bytes())
            elif self.path == root + '/latest/download/' + name:
                location = 'https://github.com' + root + '/download/' + (stable / 'github-tag').read_text() + '/' + name
            else:
                for folder in (stable, preview):
                    if folder.exists() and self.path == root + '/download/' + (folder / 'github-tag').read_text() + '/' + name:
                        if (folder / name).is_file():
                            location = 'https://release-assets.githubusercontent.com/' + folder.name + '/' + name
                        break
        else:
            assert self.host == 'release-assets.githubusercontent.com'
            content = (Path.home() / self.path.lstrip('/')).read_bytes()
        if content is None:
            status = '302 Found\r\nLocation: ' + location if location else '404 Not Found'
            data = f'HTTP/1.1 {status}\r\nContent-Length: 0\r\n\r\n'.encode()
        else:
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
        def pilot_progress(target, percent):
            if target and percent in (0, 100):
                version = window.version_label
                assert target in version.text() and f'({percent}%)' in version.text()
                assert ('verifying' if percent else 'downloading') in version.text()
                assert not version.ready
                pilot_event(f'footer {target} {percent}%')
        dialog.download_changed.connect(pilot_progress)
        def pilot():
            if dialog.confirmation is not None:
                success = dialog.confirmation
                assert dialog.isVisible() and app.activeModalWidget() is success
                assert success.parent() is window.preferences_dialog is dialog.editor
                assert success.title.text() == f'LinkWatch {VERSION} installed'
                assert success.notes.toPlainText().strip() == f'Changes for {VERSION}.'
                assert dialog.periodic.isActive() and not window.version_label.ready
                success.dismiss.click()
                assert dialog.confirmation is None and app.activeModalWidget() is dialog.editor
                dialog.editor.reject()
                assert not dialog.isVisible()
                pilot_event('updated with matching release notes')
                window.quit_app()
                return
            state = dialog.state
            if mode == 'reconnect' and state == 'error':
                assert dialog.periodic.isActive() and dialog.periodic.interval() == 60_000
                assert not dialog.isVisible() and not dialog.notice_pending
                (Path.home() / 'offline').unlink()
                pilot_event('offline, retry scheduled')
                dialog.periodic.start(10)
                PilotTimer.singleShot(80, pilot)
                return
            if mode == 'disabled':
                assert dialog.supported and state == 'idle' and not dialog.auto.isActive()
                assert not dialog.periodic.isActive()
                pilot_event('disabled')
                window.quit_app()
                return
            if state == 'idle' and not dialog.supported and not dialog.channel:
                pilot_event(f'{state} {dialog.channel} {dialog.status}, {os.environ.get("APPIMAGE")} / {os.environ.get("APPDIR")}')
                app.exit(54)
                return
            if mode == 'pick-stable' and state == 'current':
                broken_feed = Path.home() / 'broken-feed'
                if not dialog.isVisible():
                    broken_feed.touch()
                    dialog.present()
                    dialog.choose_version.click()
                    pilot_event('browsing signed versions')
                assert dialog.browsing and not dialog.periodic.isActive()
                if not dialog.loading_versions:
                    item = dialog.picker.versions.currentData()
                    assert item['latest'] and item['downgrade'] and not item['prerelease']
                    assert 'Published' in dialog.picker.versions.toolTip() and 'published_at' not in item
                    assert dialog.include_prereleases.isChecked()
                    if broken_feed.exists():
                        assert dialog.picker.warning.isVisible() and dialog.picker.refresh.text() == 'Retry'
                        broken_feed.unlink()
                        pilot_event('retrying incomplete list')
                        dialog.picker.refresh.click()
                    else:
                        assert not dialog.picker.warning.isVisible()
                        pilot_event('selected stable ' + item['version'])
                        dialog.picker.prepare.click()
                PilotTimer.singleShot(80, pilot)
                return
            if state in ('idle', 'checking', 'progress', 'installing'):
                assert dialog.isVisible() == (state == 'installing' or
                                              (mode == 'pick-stable' and bool(getattr(dialog, 'selection', None))))
                PilotTimer.singleShot(80, pilot)
                return
            if mode == 'later' and state == 'current':
                # Change Latest after startup. Accelerate only the test copy's next timer.
                if (Path.home() / 'available').exists():
                    assert dialog.periodic.isActive() and dialog.periodic.interval() == 6 * 3_600_000
                    assert not dialog.isVisible() and not window.version_label.ready
                    window.hide()
                    (Path.home() / 'release').rename(Path.home() / 'initial')
                    (Path.home() / 'available').rename(Path.home() / 'release')
                    pilot_event('scheduled in tray')
                    dialog.periodic.start(120)
                PilotTimer.singleShot(80, pilot)
                return
            pilot_event(state + ' ' + dialog.status)
            if state == 'ready' and mode == 'later':
                assert not window.isVisible() and not dialog.isVisible()
                assert window.version_label.ready and dialog.notice_pending
                window.show_window()
            if state == 'ready' or mode == 'rollback':
                assert dialog.isVisible() and app.activeModalWidget() is dialog.editor
            else:
                assert not dialog.isVisible()  # silent current build or background error
            if state == 'ready':
                assert not dialog.periodic.isActive() and window.version_label.ready
                if mode == 'pick-stable':
                    assert 'downgrade' in dialog.install.text() and dialog.include_prereleases.isChecked()
                dialog.editor.grab().save(str(Path.home() / 'ready.png'))
                if mode == 'later':
                    dialog.dismiss.click()
                    assert dialog.isVisible() and not dialog.restart and not dialog.install.isVisible()
                    assert dialog.dismiss.text() == 'Review download'
                    dialog.editor.reject()
                    assert not dialog.isVisible()
                    assert window.version_label.ready and not dialog.periodic.isActive()
                    window.version_label.click()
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
    (project / 'docs').mkdir()
    shutil.copy2(ROOT / 'docs/axi-design.txt', project / 'docs/axi-design.txt')
    source = project / 'linkwatch/core.py'
    original = source.read_text()
    source.write_text(re.sub(r"^VERSION = .*", f"VERSION = '{version}'", original, flags=re.M))
    (project / 'CHANGELOG.md').write_text(
        f'# Changelog\n\n## 99.0.0\n\nUnrelated entry.\n\n## {version} · Test date\n\n'
        f'Changes for **{version}**.\n\n## 0.0.1\n\nEarlier entry.\n', encoding='utf-8')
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
    image = work / f'LinkWatch-{version}-{edition}.AppImage'
    if edition == 'x86_64':
        subprocess.run([sys.executable, '-B', project / 'packaging/appimage/portable.py'],
                       cwd=project, check=True, stdout=subprocess.DEVNULL)
        (project / 'dist' / image.name).rename(image)
    else:
        subprocess.run([sys.executable, '-B', project / 'packaging/appimage/build.py',
                        *(['--system-qt'] if edition == 'x86_64-system-qt' else []),
                        '--runtime', PACKER / 'portable-runtime-x86_64', '--output-dir', work],
                       check=True, stdout=subprocess.DEVNULL)
    require(image.is_file(), f'Expected {edition} AppImage')
    return image


def publish(work, version, image):
    metadata = work / (version + '-signed')
    subprocess.run([sys.executable, '-B', work / version / 'sign_updates.py', 'create',
                    '--out', metadata, '--key', work / 'pilot.pem',
                    '--passphrase-file', work / 'passphrase', image],
                   check=True, stdout=subprocess.DEVNULL)
    folder = work / ('preview' if version == PREVIEW else 'release')
    folder.mkdir(exist_ok=True)
    tag = PREVIEW_TAG if '-beta.' in version else 'release-' + version
    require(json.loads((metadata / 'updates-v1.json').read_text())['tag'] == tag,
            'Unexpected default release label')
    (folder / 'github-tag').write_text(PREVIEW_TAG if version == PREVIEW else tag)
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
    old, new, preview, final, broken = (make_fixture(work, v, edition)
                                        for v in (FIRST, NEXT, PREVIEW, FINAL, BROKEN))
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
            if scenario != 'pick-stable':
                require('api.github.com' not in requests.read_text(), 'Date API used outside version picker')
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
    publish(work, PREVIEW, preview)
    (work / 'releases.atom').write_text(
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        '<entry><title>LinkWatch test build</title><link rel="alternate" '
        f'href="https://github.com/iruixos/LinkWatch/releases/tag/{PREVIEW_TAG}"/></entry>'
        '<entry><title>LinkWatch release</title><link rel="alternate" '
        f'href="https://github.com/iruixos/LinkWatch/releases/tag/release-{NEXT}"/></entry></feed>')

    def check_public_assets(version=NEXT, name='release', image=new):
        return subprocess.run([sys.executable, '-B', work / version / 'sign_updates.py', 'verify',
                               '--github', '--out', work / name, image],
                              env=env, text=True, capture_output=True, timeout=30)

    profile = json.loads(settings.read_text())
    settings.write_text(json.dumps(dict(profile, automatic_updates=False)))
    network, _ = run('disabled', [FIRST + ' disabled'])
    require(not network and checksum(live) == checksum(old), 'Checked for updates with opt-out enabled')
    settings.write_text(json.dumps(dict(profile, automatic_updates=True)))
    tag = work / 'release/github-tag'
    uploaded = work / 'release' / new.name
    uploaded.unlink()
    failed = check_public_assets()
    require(failed.returncode != 0 and 'asset_missing' in failed.stderr, failed)
    network, _ = run('missing-image', [FIRST + ' error', 'AppImage is missing'])
    require(checksum(live) == checksum(old) and '/download/release-' + NEXT + '/' + new.name in network,
            'Missing upload did not fail safely')
    shutil.copy2(new, uploaded)
    tag.write_text('custom-public-tag')
    checked = check_public_assets()
    require(checked.returncode == 0 and 'Verified public download' in checked.stdout, checked)
    (work / 'release').rename(work / 'available')
    publish(work, FIRST, old)
    network, count = run('later', [FIRST + ' scheduled in tray', FIRST + ' ready'])
    require(network.count('github.com /iruixos/LinkWatch/releases/latest/download/updates-v1.json\n') == 2,
            'Expected one startup check and one scheduled check')
    require(checksum(live) == checksum(old) and network.count(new.name) == 3, 'Later or initial download failed')
    require('/download/custom-public-tag/' + new.name in network and '.atom' not in network,
            'Stable download guessed the tag or requested the pre-release feed')
    if screenshot:
        shutil.copy2(work / 'ready.png', screenshot)
    tag.write_text('release-' + NEXT)
    network, current = run('restart', [FIRST + ' ready', NEXT + ' updated'])
    require(checksum(live) == checksum(new) and new.name not in network, 'Did not reuse staged file')
    require(network.count('github.com /iruixos/LinkWatch/releases/latest/download/updates-v1.json\n') == 1,
            'Duplicate startup check')
    require(current > count, 'Previous events lost')
    network, _ = run('current', [NEXT + ' current'])
    require('.AppImage' not in network and '.atom' not in network, 'Stable check requested a pre-release')
    (work / 'offline').touch()
    network, _ = run('reconnect', [NEXT + ' offline, retry scheduled', NEXT + ' current'])
    require('.AppImage' not in network and checksum(live) == checksum(new), 'Retry altered the current build')
    checked = check_public_assets(PREVIEW, 'preview', preview)
    require(checked.returncode == 0 and PREVIEW_TAG in checked.stdout, checked)
    settings.write_text(json.dumps(dict(json.loads(settings.read_text()), include_prereleases=True)))
    network, _ = run('preview', [NEXT + ' ready Pre-release ' + PREVIEW, PREVIEW + ' updated',
                                 NEXT + ' footer ' + PREVIEW + ' 0%', NEXT + ' footer ' + PREVIEW + ' 100%'])
    require('releases.atom' in network and f'/download/{PREVIEW_TAG}/' + preview.name in network
            and checksum(live) == checksum(preview), 'Opt-in did not use the Atom tag')
    settings.write_text(json.dumps(dict(json.loads(settings.read_text()), include_prereleases=False)))
    network, before_return = run('no-downgrade', [PREVIEW + ' current'])
    require('.AppImage' not in network and '.atom' not in network, 'Opt-out caused a downgrade')
    if '-beta.' in PREVIEW:
        # Simulate quitting and replacing just the executable with a trusted
        # stable copy. Leave the update record, login entry and profile intact.
        replacement = work / 'return.AppImage'
        shutil.copy2(new, replacement)
        replacement.replace(live)
        network, after_return = run('manual-return', [NEXT + ' current'])
        require(checksum(live) == checksum(new) and after_return > before_return
                and '.atom' not in network and '.AppImage' not in network
                and not json.loads(settings.read_text())['include_prereleases'],
                'Returning to stable lost history or re-enabled previews')
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), include_prereleases=True)))
        run('opt-in-again', [NEXT + ' ready', PREVIEW + ' updated'])
        require(checksum(live) == checksum(preview), 'Could not opt back in after manual return')
        network, returned = run('pick-stable', [PREVIEW + ' retrying incomplete list',
                                                PREVIEW + ' selected stable ' + NEXT, NEXT + ' updated'])
        require(checksum(live) == checksum(new) and returned > after_return and '.AppImage' not in network
                and not json.loads(settings.read_text())['include_prereleases'],
                'The version picker failed to restore the verified stable copy or leave previews')
        network, _ = run('stable-only', [NEXT + ' current'])
        require('.atom' not in network and '.AppImage' not in network, 'Returned to previews unexpectedly')
        settings.write_text(json.dumps(dict(json.loads(settings.read_text()), include_prereleases=True)))
        run('return-to-preview', [NEXT + ' ready', PREVIEW + ' updated'])
    publish(work, FINAL, final)
    network, _ = run('stable', [PREVIEW + ' ready', FINAL + ' updated'])
    require(checksum(live) == checksum(final), 'Final release did not replace preview')
    if '-beta.' in PREVIEW:
        require('releases.atom' not in network, 'Beta ignored the stable handoff')
        require(not json.loads(settings.read_text())['include_prereleases'], 'Final kept preview opt-in')
        network, _ = run('stable-only', [FINAL + ' current'])
        require('.atom' not in network, 'Final continued checking previews')
    publish(work, BROKEN, broken)
    run('rollback', [FINAL + ' ready', FINAL + ' error', 'previous copy is intact'])
    require(checksum(live) == checksum(final), 'Rollback failed')
    network, _ = run('quarantine', [FINAL + ' error', 'failed to start earlier'])
    require('.AppImage' not in network and checksum(live) == checksum(final), 'Retried a failed release')
    print('Verified tags, scheduled tray check, ready reminder, Atom opt-in, stable return, Later, '
          'restart, release notes, profile, rollback and quarantine.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshot', type=Path)
    editions = parser.add_mutually_exclusive_group()
    editions.add_argument('--bundled', action='store_true', help='Exercise a local v3 bundle on Arch')
    editions.add_argument('--portable', action='store_true', help='Exercise the portable Debian 12 build')
    args = parser.parse_args()
    edition = 'x86_64' if args.portable else 'x86_64-v3' if args.bundled else 'x86_64-system-qt'
    with tempfile.TemporaryDirectory(prefix='LinkWatch pilot ') as tmp:
        pilot(Path(tmp), args.screenshot, edition)
