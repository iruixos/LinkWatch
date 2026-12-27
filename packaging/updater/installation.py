"""Same-filesystem staging and reversible replacement of one LinkWatch AppImage."""
from __future__ import annotations

import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

from releases import (CheckConnections, UpdateError, authenticate, channel_for, download, latest, order, require,
                      selected_release, unique, version_choices)

# The builder appends a build identity after the SquashFS payload. It prevents a
# stale APPIMAGE pointing to an unrelated executable from becoming our target.
MARKER = b'\0LinkWatch-AppImage-v1\0'


def identity(info):
    raw = json.dumps(info, sort_keys=True, separators=(',', ':')).encode()
    return MARKER + hashlib.sha256(raw).digest()


def digest(path):
    hasher = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def regular(path):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
            and not st.st_mode & 0o6022 and st.st_mode & stat.S_IXUSR, 'manual')
    return st


def matches(path, info):
    marker = identity(info)
    with path.open('rb') as stream:
        stream.seek(-len(marker), os.SEEK_END)
        return stream.read() == marker


def lock(fd, mode):
    try:
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise UpdateError('busy') from exc


def exchange(parent, name, folder):
    """Both paths always exist. An unsupported filesystem leaves both intact."""
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise UpdateError('manual') from exc
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(parent, os.fsencode(name), folder, b'pending', 2):  # RENAME_EXCHANGE
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def clean_env():
    env = os.environ.copy()
    if getattr(sys, 'frozen', False):
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    for name in ('APPDIR', 'APPIMAGE', 'ARGV0', 'OWD', 'APPIMAGE_EXTRACT_AND_RUN',
                 'APPIMAGE_MOUNT', 'TARGET_APPIMAGE', 'LINKWATCH_UPDATE_FD', 'LINKWATCH_UPDATE_ACK',
                 'LINKWATCH_RESTART', 'LINKWATCH_UPDATE_RESULT', 'LINKWATCH_SIDE_BETA', 'LINKWATCH_IN_PLACE_BETA'):
        env.pop(name, None)
    return env


def command(image, *args):
    """Preserve how the outer image was opened, never replay user-supplied arguments."""
    extract = (Path(os.getenv('APPDIR', '')).name.startswith('appimage_extracted_')
               or 'APPIMAGE_EXTRACT_AND_RUN' in os.environ)
    return [str(image), *(['--appimage-extract-and-run'] if extract else []), *args]


class Installation:
    def __init__(self, image, info, key):
        self.image, self.info, self.key = image, info, key
        self.side_beta = False
        self.parent = image.parent
        require(os.getuid() == os.geteuid() != 0 and image.is_absolute()
                and image.resolve(strict=True) == image, 'manual')
        self.parent_stat = self.parent.stat()
        require(self.parent_stat.st_uid == os.getuid() and not self.parent_stat.st_mode & 0o022
                and os.access(self.parent, os.W_OK | os.X_OK), 'manual')
        self.original = regular(image)
        require(matches(image, info), 'manual')
        self.image_fd = os.open(image, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            require(os.path.samestat(self.original, os.fstat(self.image_fd)), 'changed')
            lock(self.image_fd, fcntl.LOCK_SH)
        except BaseException:
            os.close(self.image_fd)
            raise
        # Share the original lock and recovery record across preview/stable transitions.
        scope = (image.name, 'stable', info['edition'], info['key_sha256'])
        token = hashlib.sha256(os.fsencode('\0'.join(scope))).hexdigest()[:20]
        self.folder = self.parent / ('.linkwatch-update-' + token)
        self.pending = self.folder / 'pending'
        self.state_file = self.folder / 'state.json'
        self.folder_fd = None
        self.release = None
        self.choices = {}
        self.version_cache = {}
        self.selected = None
        self.current = order(info['version'], info['revision'])

    def reserve(self):
        if self.folder_fd is None:
            self.folder.mkdir(mode=0o700, exist_ok=True)
            st = self.folder.lstat()
            require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077
                    and st.st_dev == self.parent_stat.st_dev, 'manual')
            self.parent_fd = os.open(self.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
            self.folder_fd = os.open(self.folder, os.O_DIRECTORY | os.O_NOFOLLOW)
        lock(self.folder_fd, fcntl.LOCK_EX)
        self.check_dirs()
        self.check_original()
        self.state = {}
        if self.state_file.exists():
            saved = self.state_file.lstat()
            require(stat.S_ISREG(saved.st_mode) and saved.st_size <= 4096, 'changed')
            state = json.loads(self.state_file.read_text(), object_pairs_hook=unique)
            require(type(state) is dict, 'changed')
            self.state = state
        if 'trial' in self.state:
            # Reaching a new primary GUI proves this installation opened after
            # an interrupted exchange. Reconcile only the recorded pair.
            trial = self.state['trial']
            require(type(trial) is list and len(trial) == 2, 'changed')
            regular(self.pending)
            actual = [digest(self.image), digest(self.pending)]
            require(actual in (trial, trial[::-1]), 'changed')
            del self.state['trial']
            self.save()

    def check_original(self):
        actual = regular(self.image)
        require(os.path.samestat(self.original, actual)
                and self.original.st_ctime_ns == actual.st_ctime_ns
                and self.original.st_size == actual.st_size, 'changed')

    def check_dirs(self):
        require(os.path.samestat(self.parent_stat, self.parent.lstat())
                and os.path.samestat(self.parent_stat, os.fstat(self.parent_fd))
                and os.path.samestat(self.folder.lstat(), os.fstat(self.folder_fd))
                and self.image.resolve(strict=True) == self.image, 'changed')
        require(not self.parent.stat().st_mode & 0o022 and not self.folder.stat().st_mode & 0o077
                and os.access(self.parent, os.W_OK | os.X_OK), 'manual')

    def save(self):
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as out:
            out.write(json.dumps(self.state).encode())
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, self.state_file)
        os.fsync(self.folder_fd)

    def check(self, progress, *, include_prereleases=False):
        self.choices.clear()
        self.release = self.selected = None
        self.check_original()
        with CheckConnections() as connections:
            item, raw, sig = latest(self.key, self.info['edition'], include_prereleases=include_prereleases,
                                    current=self.current, connections=connections)
            require(item.source_tag is None or include_prereleases, 'channel')
            if item.number <= self.current:
                return None
            return self.stage_verified(item, raw, sig, progress, connections=connections)

    def list_versions(self, *, include_prereleases, refresh=False):
        """Browsing leaves any prepared update and the installed image alone."""
        self.choices.clear()
        self.check_original()
        choices = version_choices(self.key, self.info['edition'], self.current,
                                  include_prereleases=include_prereleases,
                                  cache=self.version_cache, refresh=refresh)
        offers = {choice.release.digest: choice for choice in choices}
        require(len(offers) == len(choices), 'conflict')
        self.choices = offers
        return choices

    def select(self, identity, progress):
        """An explicit choice is single-use and carries no URL or path from the GUI."""
        self.release = self.selected = None
        choice = self.choices.get(identity)
        self.choices.clear()
        require(choice and choice.release.number != self.current, 'selection')
        self.check_original()
        # A changed or withdrawn selection must disappear on the next browse.
        self.version_cache.pop(choice.release.source_tag, None)
        item, raw, sig = selected_release(self.key, self.info['edition'], choice)
        return self.stage_verified(item, raw, sig, progress, choice=choice)

    def stage_verified(self, item, raw, sig, progress, *, choice=None, connections=None):
        require(item.number > self.current if choice is None else item == choice.release, 'downgrade')
        # Current and offline checks leave no hidden files at the install path.
        self.reserve()
        require(self.state.get('failed') != item.digest, 'failed')
        self.remember(item, choice=choice)
        self.save()
        self.old_hash = digest(self.image)
        if self.pending.exists() or self.pending.is_symlink():
            regular(self.pending)
        if not self.pending.exists() or digest(self.pending) != item.digest:
            self.stage(item, progress, connections=connections)
        self.raw, self.sig = raw, sig
        self.validate(item)
        try:
            probe = subprocess.run(command(self.pending, '--version'), capture_output=True,
                                   stdin=subprocess.DEVNULL, env=clean_env(), timeout=25)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UpdateError('incompatible') from exc
        require(probe.returncode == 0 and probe.stdout.strip() == item.version.encode(), 'incompatible')
        self.release = item
        self.selected = choice
        return item

    def remember(self, item, *, choice=None):
        """Never lower automatic replay limits, even during an explicit downgrade."""
        current = [*item.number, item.digest]
        early = choice.prerelease if choice is not None else item.source_tag is not None
        record = 'highest_preview' if early else 'highest'
        advance = True
        for name in ('highest', 'highest_preview'):
            if name not in self.state:
                continue
            previous = self.state[name]
            require(type(previous) is list and len(previous) in (5, len(current))
                    and all(type(n) is int for n in previous[:-1]), 'changed')
            if len(previous) == 5:  # 1.0.4 and 1.0.5 recorded only stable releases.
                version = '.'.join(map(str, previous[:3]))
                previous = [*order(version, previous[3]), previous[4]]
            if current[:-1] == previous[:-1]:
                require(current == previous, 'downgrade')
            elif choice is not None:
                if name == record and current[:-1] < previous[:-1]:
                    advance = False
            elif name == 'highest' or record == 'highest_preview':
                require(current[:-1] > previous[:-1], 'downgrade')
        if advance:
            self.state[record] = current

    def stage(self, item, progress, *, connections=None):
        # Fixed scratch name inside an exclusively locked, owner-only directory.
        # Reclaim an interrupted transfer before checking the available space.
        scratch = self.folder / 'partial'
        scratch.unlink(missing_ok=True)
        require(shutil.disk_usage(self.folder).free > item.size + 1024 * 1024, 'space')
        try:
            with scratch.open('xb') as out:
                download(item, out, progress, connections=connections)
                out.flush()
                os.fchmod(out.fileno(), 0o700)
                os.fsync(out.fileno())
            self.check_dirs()
            os.replace(scratch, self.pending)
            os.fsync(self.folder_fd)
        finally:
            scratch.unlink(missing_ok=True)

    def validate(self, item):
        require(item and authenticate(self.raw, self.sig, self.key, self.info['edition'],
                                      source_tag=item.source_tag, allow_preview=item.source_tag is not None) == item,
                'signature')
        self.check_dirs()
        self.check_original()
        require(digest(self.image) == self.old_hash, 'changed')
        expected = dict(self.info, version=item.version, revision=item.revision, channel=channel_for(item.version))
        require(regular(self.pending).st_size == item.size and digest(self.pending) == item.digest,
                'corrupt')
        require(matches(self.pending, expected), 'incompatible')

    def prepare(self):
        try:
            lock(self.image_fd, fcntl.LOCK_EX)
            self.validate(self.release)
            require(shutil.disk_usage(self.folder).free > 1024 * 1024, 'space')
            # Write-ahead record. Its presence alone never authorizes a swap.
            self.state['trial'] = [self.old_hash, self.release.digest]
            self.save()
            os.fsync(self.parent_fd)
        except Exception:
            # A failed upgrade from a shared flock can lose the original lock.
            # Rejoin ordinary launches when installation is cancelled.
            lock(self.image_fd, fcntl.LOCK_SH)
            raise

    def swap(self):
        self.validate(self.release)
        exchange(self.parent_fd, self.image.name, self.folder_fd)
        self.sync()

    def sync(self):
        os.fsync(self.parent_fd)
        os.fsync(self.folder_fd)

    def restore(self):
        self.check_dirs()
        require(os.path.samestat(self.original, regular(self.pending))
                and digest(self.pending) == self.old_hash, 'changed')
        regular(self.image)
        with self.image.open('rb') as unsuccessful:
            lock(unsuccessful.fileno(), fcntl.LOCK_EX)
            require(digest(self.image) == self.release.digest, 'changed')
            exchange(self.parent_fd, self.image.name, self.folder_fd)
        self.sync()
        self.state['failed'] = self.release.digest
        self.finish()

    def finish(self):
        self.state.pop('trial', None)
        self.save()
