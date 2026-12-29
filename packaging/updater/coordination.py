"""Local iruixos update preferences v1. The AppImage supervisor is the only client.

No file is created unless the user has explicitly linked this product in Verity.
The app still verifies and approves every build using its normal installer.
"""
from contextlib import contextmanager
import calendar
import ctypes
from datetime import datetime, timezone
import time
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import stat
import struct
import tempfile

from releases import UpdateError, require


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), 'sync')
    return data


def valid_choices(data):
    return (type(data) is dict and set(data) == {'automatic', 'include_prereleases', 'interval'}
            and type(data['automatic']) is bool and type(data['include_prereleases']) is bool
            and type(data['interval']) is int and data['interval'] in (0, 1, 6, 12, 24))


def preferences(data):
    return {key: data[key] for key in ('automatic', 'include_prereleases', 'interval')}


def deadline(code, at):
    if code == 'resume':
        return 0
    if code == 'indefinite':
        return 1
    if code == 'month':
        start = datetime.fromtimestamp(at, timezone.utc)
        year, month = start.year + (start.month == 12), start.month % 12 + 1
        day = min(start.day, calendar.monthrange(year, month)[1])
        return int(start.replace(year=year, month=month, day=day).timestamp())
    hours = {'6h': 6, '12h': 12, 'day': 24, 'week': 168, 'fortnight': 336}
    require(isinstance(code, str) and code in hours, 'sync')
    return at + hours[code] * 3600


def verify(data, app):
    original = data
    if app == 'Verity' and type(data) is dict and 'pause_all' in data:
        require(type(data['pause_all']) is int and 0 <= data['pause_all'] <= 253402300799, 'sync')
        data = dict(data)
        del data['pause_all']

    require(type(data) is dict and set(data) ==
            {'schema', 'app', 'generation', 'linked', 'automatic', 'interval', 'include_prereleases', 'holds', 'pause_until'}
            and type(data['pause_until']) is int and 0 <= data['pause_until'] <= 253402300799
            and type(data['schema']) is int and data['schema'] == 1 and data['app'] == app
            and type(data['generation']) is int and 0 < data['generation'] < 2**32
            and type(data['linked']) is bool and valid_choices(preferences(data)), 'sync')
    holds = data['holds']
    require(type(holds) is list and len(holds) <= 128
            and all(isinstance(key, str) and re.fullmatch('[0-9a-f]{64}', key) for key in holds)
            and len(holds) == len(set(holds)), 'sync')
    require(app != 'Verity' or not data['linked'] and not holds, 'sync')
    return original


def state_directory():
    state = Path(os.environ.get('XDG_STATE_HOME', ''))
    if not state.is_absolute():
        home = Path(os.environ.get('HOME', ''))
        if not home.is_absolute():
            return None
        state = home / '.local/state'
    return state / 'org.iruixos.verity' / 'coordination-v1'


def safe_directory(path):
    require(path.is_absolute() and '..' not in path.parts and os.getuid() != 0, 'sync')
    for current in (*reversed(path.parents), path):
        saved = current.lstat()
        sticky = current in (Path('/tmp'), Path('/var/tmp')) and saved.st_mode & stat.S_ISVTX
        require(stat.S_ISDIR(saved.st_mode) and (sticky or (saved.st_uid in (0, os.getuid(), Path('/').stat().st_uid)
                and not saved.st_mode & 0o022)), 'sync')
    require(saved.st_uid == os.getuid() and not saved.st_mode & 0o077, 'sync')
    return saved


def read(path, app):
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    safe_directory(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
                and not st.st_mode & 0o077 and st.st_size <= 16384, 'sync')
        raw = os.read(fd, 16385)
        require(len(raw) == st.st_size, 'sync')
        return verify(json.loads(raw.decode('utf-8'), object_pairs_hook=unique), app)
    finally:
        os.close(fd)


class Link:
    def __init__(self, app, install):
        self.app = app
        image = getattr(install, 'image', None)
        root = state_directory()
        self.path = None
        self.data = None
        self.error = False
        self.global_pause = 0
        if root is not None and isinstance(image, Path) and image.is_absolute():
            self.path = root / (app.lower() + '.json')
            self.copy = hashlib.sha256(os.fsencode(image)).hexdigest()
        self.refresh()

    def refresh(self):
        if not self.path:
            return False
        old = self.data, self.error, self.global_pause
        try:
            data = read(self.path, self.app)
            # A deleted or damaged record cannot silently reenable local checks.
            require(not self.linked or data is not None, 'sync')
            global_policy = read(self.path.with_name('verity.json'), 'Verity') if data and data['linked'] else None
            self.global_pause = (global_policy or {}).get('pause_all', 0)
            self.data, self.error = data, False
        except (UpdateError, OSError, ValueError, RecursionError):
            self.error = True
        return old != (self.data, self.error, self.global_pause)

    @property
    def linked(self):
        return self.data is not None and self.data['linked']

    @property
    def held(self):
        return self.linked and self.copy in self.data['holds']

    def describe(self):
        if self.error:
            return {'error': True}
        if not self.linked:
            return {}
        return dict(generation=self.data['generation'], preferences=preferences(self.data), held=self.held,
                    pause_until=self.data['pause_until'], pause_all=self.global_pause)

    def validate_request(self, msg):
        require(not self.error, 'sync')
        if not self.linked:
            return
        if msg['type'] in ('check', 'install'):
            require(not self.held, 'held')
        if msg['type'] == 'check':
            require(msg.get('automatic', False) is False, 'sync')
        if msg['type'] in ('check', 'select', 'versions', 'switch') and 'include_prereleases' in msg:
            require(msg['include_prereleases'] is self.data['include_prereleases'], 'sync')

    @contextmanager
    def locked(self):
        require(not self.error, 'sync')
        if self.path is None or (self.data is None and not self.path.parent.is_dir()):
            yield None
            return
        parent = self.path.parent
        original = safe_directory(parent)
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(os.path.samestat(original, os.fstat(fd)) and os.path.samestat(original, parent.lstat())
                    and self.data == read(self.path, self.app), 'sync')
            yield fd
        finally:
            os.close(fd)

    def write(self, fd, choices, held, pause='keep'):
        require(self.linked and valid_choices(choices) and type(held) is bool, 'sync')
        holds = [h for h in self.data['holds'] if h != self.copy] + ([self.copy] if held else [])
        until = self.data['pause_until'] if pause == 'keep' else deadline(pause, int(time.time()))
        value = verify(dict(self.data, **choices, holds=holds, pause_until=until,
                            generation=self.data['generation'] + 1), self.app)
        parent = self.path.parent
        with tempfile.NamedTemporaryFile(mode='wb', dir=parent, delete=False) as out:
            try:
                out.write((json.dumps(value, separators=(',', ':')) + '\n').encode())
                out.flush()
                os.fsync(out.fileno())
                require(os.path.samestat(os.fstat(fd), parent.lstat())
                        and os.path.samestat(os.fstat(out.fileno()), os.lstat(out.name))
                        and self.data == read(self.path, self.app), 'sync')
                os.replace(Path(out.name).name, self.path.name, src_dir_fd=fd, dst_dir_fd=fd)
                os.fsync(fd)
                self.data = value
            finally:
                try:
                    os.unlink(Path(out.name).name, dir_fd=fd)
                except FileNotFoundError:
                    pass

    def save(self, msg):
        require(self.linked and type(msg.get('generation')) is int
                and self.data['generation'] == msg['generation']
                and set(msg) == {'type', 'preferences', 'held', 'generation', 'pause'}, 'sync')
        with self.locked() as fd:
            self.write(fd, msg['preferences'], msg['held'], msg['pause'])

    def swap(self, install):
        """Only reached after the GUI reviewed the exact digest and quit.
        The ordinary update path can never invoke a version switch.
        """
        with self.locked() as fd:
            if self.linked:
                item, chosen = install.release, install.selected
                preview = chosen.prerelease if chosen is not None else item.source_tag is not None
                require(not preview or self.data['include_prereleases'], 'channel')
                require(chosen is not None or (not self.held and item.number > install.current), 'held')
                current = preferences(self.data)
                choices = current.copy()
                if not preview and (chosen is not None or install.info['channel'] == 'preview'):
                    choices['include_prereleases'] = False
                # Exact selections are pinned in either client, even an upgrade.
                hold = chosen is not None
                # Commit the conservative choice first. If the disk fails
                # between writes, a hold or an opt-out remains safe.
                if choices != current or hold != self.held:
                    self.write(fd, choices, hold)
            install.swap()

    def watch(self):
        """Monitor the shared directory, or just its creation under XDG state."""
        if not self.path:
            return -1, ()
        fd = -1
        try:
            libc = ctypes.CDLL(None)
            fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            if fd < 0:
                return -1, ()
            parent = self.path.parent
            # Never create a directory on behalf of an unlinked copy. Do
            # not monitor the home directory, other apps or the entire disk.
            for attempt in range(3):
                target = parent
                names = (os.fsencode(self.path.name), b'verity.json')
                for _ in range(2):
                    if target.is_dir():
                        break
                    names, target = (os.fsencode(target.name),), target.parent
                if not target.is_dir() or (target == Path.home() and os.environ.get('XDG_STATE_HOME') != str(target)):
                    break
                # CLOSE_WRITE, MOVED_TO/FROM, DELETE, CREATE, ATTRIB and
                # directory move/deletion. Reject symlinks and non-directories.
                mask = 0x03000fcc
                if libc.inotify_add_watch(fd, os.fsencode(target), mask) < 0:
                    break
                if target == parent or not (target / os.fsdecode(names[0])).is_dir():
                    return fd, names
                # A directory appeared during registration. Start again.
                os.close(fd)
                fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
                if fd < 0:
                    return -1, ()
        except (AttributeError, OSError, RuntimeError):
            pass
        if fd >= 0:
            os.close(fd)
        return -1, ()

    def messages(self, stream):
        """Keep the existing launcher asleep between GUI and filesystem events.
        Each command and swap also checks the record without relying on events.
        """
        watch, names = self.watch()
        try:
            if watch < 0:
                while line := stream.readline(4097):
                    yield line
                return
            buf = b''
            reader = stream.fileno()
            header = struct.Struct('iIII')
            yield None  # close the gap between construction and registration
            while True:
                poll = select.poll()
                poll.register(reader, select.POLLIN)
                if watch >= 0:
                    poll.register(watch, select.POLLIN)
                ready = dict(poll.poll())
                if watch in ready:
                    events = os.read(watch, 65536)
                    offset, changed, renew = 0, False, False
                    while offset < len(events):
                        _, flags, _, size = header.unpack_from(events, offset)
                        offset += header.size
                        name = events[offset:offset+size].split(b'\0', 1)[0]
                        offset += size
                        if not name or name in names:
                            changed = True
                            renew |= not name or len(names) == 1
                    if renew:
                        os.close(watch)
                        watch, names = self.watch()
                    if changed:
                        yield None
                if reader in ready:
                    chunk = os.read(reader, 4096)
                    if not chunk:
                        return
                    buf += chunk
                    while b'\n' in buf:
                        line, buf = buf.split(b'\n', 1)
                        yield line + b'\n'
                    if len(buf) >= 4096:
                        return
        finally:
            if watch >= 0:
                os.close(watch)
