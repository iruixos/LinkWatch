"""AppImage entry point. The desktop never receives signing credentials or file operations."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
import threading
import time

FROZEN = getattr(sys, 'frozen', False)
HERE = (Path(sys._MEIPASS).parents[2] / 'updates' if FROZEN else Path(__file__).resolve().parent)
APPDIR = HERE.parents[1]
GUI = APPDIR / 'run-linkwatch'
KEY = HERE / 'public.pem'
EXIT_UPDATE = 42

# The frozen import table already contains these modules. Other builds run
# under Python -I and load only from the packaged updater directory.
if not FROZEN:
    sys.path.insert(0, str(HERE))
from coordination import Link, preferences
from installation import Installation, clean_env, command, digest, regular
from releases import PICKER_CACHE_SECONDS, UpdateError, publication_dates, require


def in_place_beta(image, env):
    """Remember an opted-in upgrade without moving or copying the user's data.

    The updater replaces the file at its original path. A separately saved or
    renamed beta defaults to its own profile, even alongside a running stable.
    """
    state = Path(env.get('XDG_STATE_HOME', ''))
    if not state.is_absolute():
        state = Path.home() / '.local/state'
    token = hashlib.sha256(os.fsencode(image)).hexdigest()
    marker = state / 'iruixos-linkwatch' / 'beta-upgrades' / token
    upgrading = (env.get('LINKWATCH_UPDATE_RESULT') == 'updated'
                 and env.get('LINKWATCH_UPDATE_ACK') and env.get('LINKWATCH_SIDE_BETA') != '1')
    try:
        if upgrading:
            marker.mkdir(mode=0o700, parents=True, exist_ok=True)
        return marker.is_dir()
    except OSError:
        # Read-only state must not prevent a normal upgrade handoff.
        return bool(upgrading)


def acknowledge(info):
    raw = os.environ.pop('LINKWATCH_UPDATE_ACK', '')
    if not raw.isdecimal() or len(raw) > 8 or int(raw) < 3:
        return
    fd = int(raw)
    try:
        if stat.S_ISFIFO(os.fstat(fd).st_mode):
            try:
                os.write(fd, f"{info['version']} {info['revision']}\n".encode())
            finally:
                os.close(fd)
    except OSError:
        pass


def launch(install, visible, result):
    """Run the outer image and wait only for its new primary GUI, never a worker."""
    env = clean_env()
    if install.side_beta:
        env['LINKWATCH_SIDE_BETA'] = '1'
    env['LINKWATCH_RESTART'] = 'window' if visible else 'tray'
    env['LINKWATCH_UPDATE_RESULT'] = result
    read, write = os.pipe()
    try:
        env['LINKWATCH_UPDATE_ACK'] = str(write)
        try:
            proc = subprocess.Popen(command(install.image), cwd=install.parent, env=env, pass_fds=(write,),
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            return 'failed'
        finally:
            os.close(write)
        expected = install.release if result == 'updated' else None
        ready = (f"{expected.version} {expected.revision}\n" if expected else
                 f"{install.info['version']} {install.info['revision']}\n").encode()
        if select.select([read], [], [], 40)[0] and os.read(read, 128) == ready:
            return 'started'
        try:
            proc.wait(timeout=2)
            return 'failed'
        except subprocess.TimeoutExpired:
            # A slow application may be waiting for a desktop or a user dialog.
            # Never start a second copy or overwrite an image with a live GUI.
            return 'waiting'
    finally:
        os.close(read)


def restart(install, visible, link=None):
    try:
        link.swap(install) if link is not None else install.swap()
        status = launch(install, visible, 'updated')
        if status == 'started':
            install.finish()
        elif status == 'failed':
            install.restore()
            # The restored file is again the original, currently locked inode.
            os.close(install.image_fd)
            return int(launch(install, visible, 'restored') == 'failed')
        return 0
    except (OSError, UpdateError, ValueError) as error:
        print(f'LinkWatch could not complete the update ({error}).', file=sys.stderr)
        # Reopen only the positively identified original. A sync error can
        # happen after exchange, so do not assume which name it occupies.
        try:
            install.check_dirs()
            regular(install.image)
            if digest(install.image) == install.old_hash:
                os.close(install.image_fd)
                return int(launch(install, visible, 'unchanged') == 'failed')
        except (OSError, UpdateError):
            pass
        return 1


class Session:
    def __init__(self, channel, install, info):
        self.channel = channel
        self.install = install
        self.link = None
        self.info = info
        self.confirmed = None
        self.visible = True
        self.dates = {}
        self.dates_until = 0

    def send(self, kind, **data):
        os.write(self.channel[1], (json.dumps(dict(type=kind, **data)) + '\n').encode())

    def progress(self, item, received):
        self.send('progress', version=item.version, revision=item.revision, id=item.digest,
                  received=received, total=item.size)

    def version_rows(self, choices, refresh):
        # A date is display text only. Keep the optional API out of normal checks
        # and never let it suppress a signed build or trigger a rate-limit retry.
        expired = time.monotonic() >= self.dates_until
        if choices and choices.warning != 'limited' and (refresh or expired):
            try:
                dates = publication_dates()
            except (UpdateError, OSError):
                dates = None
            # Cache unavailable dates too, but don't extend existing dates on failure.
            if expired or dates is not None:
                self.dates = dates or {}
                self.dates_until = time.monotonic() + PICKER_CACHE_SECONDS
        visible_dates = self.dates if time.monotonic() < self.dates_until else {}
        return [dict(self.describe(c.release, c.prerelease),
                     published_at=visible_dates.get(c.release.source_tag or c.release.label, ''))
                for c in choices]

    def describe(self, item, early):
        return dict(version=item.version, revision=item.revision, id=item.digest,
                    prerelease=early, latest=item.source_tag is None,
                    downgrade=item.number < self.install.current)

    def share(self, *, saved=False, conflict=False):
        """Invalidate every offer and picker selection tied to an old generation."""
        if self.install:
            self.install.release = self.install.selected = None
            self.install.choices.clear()
        self.send('coordination', verity=self.link.describe(), saved=saved, conflict=conflict)

    def serve(self):
        try:
            with os.fdopen(self.channel[0], 'rb') as stream:
                started = False
                self.link = Link('LinkWatch', self.install)
                for line in self.link.messages(stream):
                    if line is None:
                        changed = self.link.refresh()
                        if started and changed:
                            self.share()
                        continue
                    if len(line) > 4096 or not line.endswith(b'\n'):
                        break
                    msg = json.loads(line)
                    if not isinstance(msg, dict):
                        break
                    kind = msg.get('type')
                    if not started:
                        if kind != 'started' or msg.get('version') != self.info['version']:
                            break
                        started = True
                        acknowledge(self.info)
                        self.send('hello', supported=self.install is not None, verity=self.link.describe(),
                                  result=os.environ.get('LINKWATCH_UPDATE_RESULT', ''))
                        continue
                    try:
                        require(self.install, 'manual')
                        if self.link.refresh():
                            self.share(conflict=True)
                            continue
                        if kind == 'sync_preferences':
                            try:
                                self.link.save(msg)
                            except (UpdateError, OSError, ValueError, RecursionError):
                                self.link.refresh()
                                self.share(conflict=True)
                            else:
                                self.share(saved=True)
                            continue
                        generation = msg.pop('verity_generation', None)
                        if ((self.link.linked and (type(generation) is not int
                                                  or generation != self.link.data['generation']))
                                or (not self.link.linked and generation is not None)):
                            self.share(conflict=True)
                            continue
                        self.link.validate_request(msg)
                        if kind == 'versions':
                            previews = msg.get('include_prereleases', False)
                            refresh = msg.get('refresh', False)
                            require(type(previews) is bool and type(refresh) is bool)
                            choices = self.install.list_versions(include_prereleases=previews, refresh=refresh)
                            self.send('versions', warning=choices.warning,
                                      items=self.version_rows(choices, refresh))
                        elif kind == 'select':
                            require(isinstance(msg.get('id'), str), 'selection')
                            release = self.install.select(msg['id'], self.progress)
                            self.send('ready', selected=True,
                                      **self.describe(release, self.install.selected.prerelease))
                        elif kind == 'check':
                            previews = msg.get('include_prereleases', False)
                            require(type(previews) is bool)
                            self.send('checking')
                            release = self.install.check(self.progress, include_prereleases=previews)
                            if release:
                                self.send('ready', version=release.version, revision=release.revision,
                                          prerelease=release.source_tag is not None, id=release.digest)
                            else:
                                self.send('current')
                        elif kind in ('install', 'switch'):
                            item = self.install.release
                            require(item and msg.get('id') == item.digest and type(msg.get('visible')) is bool,
                                    'changed')
                            # The normal update handshake cannot authorize a version switch.
                            require((kind == 'switch') == (self.install.selected is not None), 'selection')
                            require(kind == 'switch' or item.number > self.install.current, 'downgrade')
                            if self.link.refresh():
                                self.share(conflict=True)
                                continue
                            self.install.prepare()
                            self.visible = msg['visible']
                            self.confirmed = time.monotonic()
                            self.send('quit', id=item.digest)
                            return
                        else:
                            self.send('error', code='invalid')
                    except UpdateError as exc:
                        self.send('versions' if kind == 'versions' else 'error', code=str(exc))
                    except (ValueError, OSError, TypeError, RecursionError) as exc:
                        print(f'LinkWatch update error ({type(exc).__name__}).', file=sys.stderr)
                        self.send('versions' if kind == 'versions' else 'error', code='storage')
        except (ValueError, OSError, RecursionError):
            pass
        finally:
            os.close(self.channel[1])


def main():
    os.umask(0o077)
    info = json.loads((HERE / 'build.json').read_bytes())
    install = None
    try:
        require(Path(os.environ['APPDIR']).resolve() == APPDIR, 'manual')
        require(APPDIR.name.startswith(('.mount_', 'appimage_extracted_')), 'manual')
        install = Installation(Path(os.environ['APPIMAGE']), info, KEY)
    except UpdateError as exc:
        # An exclusive image lock spans the old GUI's shutdown and exchange.
        # Don't race that handoff by starting another primary in the middle.
        if str(exc) == 'busy':
            return 0
    except (KeyError, ValueError, OSError):
        pass  # Monitoring always works, even on read-only installations.
    from_gui, send = os.pipe()
    receive, to_gui = os.pipe()
    session = Session((from_gui, to_gui), install, info)
    env = dict(os.environ, LINKWATCH_UPDATE_FD=f'{receive},{send}')
    if FROZEN:
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    env.pop('LINKWATCH_IN_PLACE_BETA', None)
    if '-beta.' in info['version'] and os.environ.get('APPIMAGE'):
        regular_profile = in_place_beta(os.environ['APPIMAGE'], os.environ)
        if regular_profile:
            env['LINKWATCH_IN_PLACE_BETA'] = '1'
        if install is not None:
            install.side_beta = not regular_profile
    for name in ('LINKWATCH_UPDATE_ACK', 'LINKWATCH_UPDATE_RESULT', 'LINKWATCH_SIDE_BETA'):
        env.pop(name, None)
    proc = subprocess.Popen([GUI, *sys.argv[1:]], env=env, pass_fds=(receive, send))
    os.close(receive)
    os.close(send)
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda number, frame: proc.send_signal(number))
    # Network waits cannot hold a normal quit open. Only the installer handshake
    # can request a swap, and the child must also return the reserved exit code.
    worker = threading.Thread(target=session.serve, daemon=True)
    worker.start()
    result = proc.wait()
    if result == EXIT_UPDATE and session.confirmed is not None and time.monotonic() - session.confirmed < 60:
        worker.join(timeout=1)
        return restart(install, session.visible, session.link)
    return result if result >= 0 else 128 - result


if __name__ == '__main__':
    sys.exit(main())
