"""One explicitly authorised firewall helper per visible Admin session.

Use the isolated system interpreter. A signed AppImage can be a user-only FUSE
mount, so give pkexec a sealed, pinned copy of just the helper on fd 0. The
peer on fd 1 is private and cannot be reconnected. No executable installation,
credentials, writable code path, global policy grant or listening socket.
"""
from __future__ import annotations

import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
from threading import Event, Lock, Thread
from zipfile import ZipFile, ZipInfo

from . import firewall_access as access
from .firewall import DEFAULT_ADMIN_MINUTES, FirewallError, require
from .firewall_helper import ENDED, HEADER, REQUEST_LIMIT, SEALS, encode_change, read_bytes
from .systemtools import OUTPUT_LIMIT, SYSTEM_PATH, installed, session_time

# These same files are included as data in the portable edition. Test the
# fingerprint whenever changing them. Do not import the rest of LinkWatch.
HELPER_FILES = ('systemtools.py', 'firewall.py', 'firewall_parse.py', 'firewall_access.py', 'firewall_helper.py')
HELPER_SHA256 = 'aa41295a830c35d361debcfdccc7d750682a4a8039650481df977d3da5bb349b'
DENIED = 'Authorization cancelled or unavailable. Check your desktop polkit agent.'
UNAVAILABLE = 'Admin needs polkit (pkexec), a desktop authentication agent and system Python 3.10 or newer.'


def helper_code():
    base = Path(__file__).parent
    modules = [((base / name).read_bytes()) for name in HELPER_FILES]
    require(sha256(b'\x00'.join(modules)).hexdigest() == HELPER_SHA256,
            'The firewall helper files do not match this build. Reinstall LinkWatch.')
    return modules


def _sealed():
    modules = helper_code()
    file = os.fdopen(os.memfd_create('LinkWatch-Firewall', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING), 'w+b')
    try:
        with ZipFile(file, 'w') as archive:
            archive.writestr(ZipInfo('__main__.py'), 'from linkwatch.firewall_helper import main\nmain()\n')
            archive.writestr(ZipInfo('linkwatch/__init__.py'), '')
            for name, code in zip(HELPER_FILES, modules):
                archive.writestr(ZipInfo('linkwatch/' + name), code)
        file.seek(0)
        fcntl.fcntl(file, fcntl.F_ADD_SEALS, SEALS)
        return file
    except BaseException:
        file.close()
        raise


def _launch(peer, manager, domains, minutes):
    access.admin_seconds(minutes)
    auth, interpreter = installed('pkexec'), installed('python3')
    require(auth and interpreter and hasattr(os, 'memfd_create'), UNAVAILABLE)
    with _sealed() as helper:
        args = [auth, '--disable-internal-agent', interpreter, '-I', '-S', '-B', '/proc/self/fd/0',
                'LinkWatch-Firewall', manager, 'rules-and-dns' if domains else 'rules', str(minutes)]
        return subprocess.Popen(args, stdin=helper, stdout=peer, stderr=subprocess.DEVNULL,
                                env=dict(PATH=SYSTEM_PATH, LC_ALL='C.UTF-8'), cwd='/', close_fds=True)


class AdminSession:
    """Only start() can ask for authorisation, and only once for this object."""

    def __init__(self, manager, domains, minutes=DEFAULT_ADMIN_MINUTES):
        require(manager in access.TOOLS)
        self.minutes = minutes
        self.limit = access.admin_seconds(minutes)
        self.manager = manager
        self.domains = bool(domains)
        self.expires = 0.
        self.child = self.channel = None
        self.closed = Event()
        self.busy = Lock()
        self.cleanup = Lock()
        self.waiting = False

    @property
    def alive(self):
        return (not self.closed.is_set() and self.child is not None and
                session_time() < self.expires and self.child.poll() is None)

    def start(self):
        with self.busy:
            require(not self.closed.is_set() and not self.child, ENDED)
            try:
                self.channel, peer = socket.socketpair()
                with peer:
                    self.channel.settimeout(.25)
                    require(not self.closed.is_set(), ENDED)
                    self.child = _launch(peer, self.manager, self.domains, self.minutes)
                code, text = self._receive(session_time() + 100)
                deadline = float(text)
                now = session_time()
                require(code == 0 and now < deadline <= now + self.limit and not self.closed.is_set(), ENDED)
                self.expires = deadline
            except FirewallError:
                self.close()
                raise
            except (OSError, ValueError, EOFError):
                status = None
                if self.child:
                    try:
                        status = self.child.wait(timeout=.2)
                    except subprocess.TimeoutExpired:
                        pass
                self.close()
                raise FirewallError(DENIED if status in (126, 127) else
                                    'Could not start the Admin session. ' + UNAVAILABLE) from None

    def close(self):
        self.closed.set()
        # A worker may be waiting for polkit or for a command. Closing the
        # channel prevents any subsequent request even if approval arrives late.
        # close() can race with start(). Inspect resources again if the worker
        # obtained a descriptor or child just after cancellation.
        with self.cleanup:
            if self.channel and self.channel.fileno() >= 0:
                try:
                    self.channel.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self.channel.close()
            if self.child and not self.waiting and self.child.poll() is None:
                self.waiting = True
                Thread(target=self.child.wait, daemon=True, name='linkwatch-firewall-exit').start()

    def _receive(self, deadline):
        def take(count):
            return read_bytes(self.channel, count, deadline, self.closed)
        code, length = HEADER.unpack(take(HEADER.size))
        require(length <= OUTPUT_LIMIT, ENDED)
        return code, take(length).decode('utf-8')

    def _request(self, request):
        data = json.dumps(request, separators=(',', ':')).encode('ascii')
        require(len(data) <= REQUEST_LIMIT)
        with self.busy:
            require(self.alive, ENDED)
            try:
                self.channel.sendall(struct.pack('!I', len(data)) + data)
                code, text = self._receive(self.expires)
            except (OSError, ValueError, EOFError):
                self.close()
                raise FirewallError(ENDED) from None
            require(code >= 0, text or ENDED)
            return code, text

    def read(self, name, args, elevated=False):
        """Adapter for native inventory reads. No user command travels over IPC."""
        require(self.alive, ENDED)
        if name in ('busctl', 'systemctl') and not elevated:
            return access.execute(name, args, cancel=self.closed, expires=self.expires)
        require(name == access.TOOLS[self.manager])
        for view in range(4 if self.manager == 'firewalld' else 1):
            if args == access._reading(self.manager, view):
                return self._request(dict(action='read', view=view))
        raise FirewallError('Unexpected firewall read.')

    def cache(self):
        require(self.domains, 'DNS cache access is off for this session.')
        return self._request(dict(action='dns'))

    def apply(self, proposal, confirmed):
        require(proposal.before.backend == self.manager)
        code, _ = self._request(encode_change(proposal, confirmed))
        require(code == 0, 'Check the live rules before retrying.')
