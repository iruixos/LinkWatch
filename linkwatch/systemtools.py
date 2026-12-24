"""Bounded native program execution shared by the opt-in system tools."""
from __future__ import annotations

import os
from pathlib import Path
import selectors
import stat
import subprocess
from threading import Thread
import time
import unicodedata

SYSTEM_PATH = '/usr/sbin:/usr/bin:/sbin:/bin'
OUTPUT_LIMIT = 4 * 1024 * 1024


class RequestError(ValueError):
    """A short, safe message for a native operation."""


def plain(text: str, limit: int = 80) -> str:
    """Bound text from procfs and DNS, including bidi and terminal controls."""
    return ''.join(c if c.isprintable() and unicodedata.category(c) != 'Cf'
                   else ' ' for c in text[:limit]).strip()


def session_time():
    # Suspend time counts against the short UI authorization window.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def installed(name):
    """Never use the caller's PATH, AppDir, or a user-writable system tool."""
    if name not in ('ufw', 'nft', 'firewall-cmd', 'nmcli', 'pkexec', 'python3', 'systemctl', 'resolvectl', 'busctl',
                    'networkctl', 'netplan', 'ifquery', 'ifup', 'ifdown', 'dhcpcd', 'wpa_cli'):
        return None
    for folder in SYSTEM_PATH.split(':'):
        try:
            entry = Path(folder) / name
            path = entry.resolve(strict=True)
            if not stat.S_ISREG(path.stat().st_mode) or not os.access(path, os.X_OK):
                continue
            if all(p.stat().st_uid == 0 and not p.stat().st_mode & 0o022 for p in (path, *path.parents)):
                # Debian implements both commands as links to ifup. argv[0]
                # selects the operation, including read-only validation!
                if name in ('ifquery', 'ifdown'):
                    if entry.lstat().st_uid or any(p.stat().st_uid or p.stat().st_mode & 0o022
                                                   for p in entry.parents):
                        continue
                    return str(entry)
                return str(path)
        except (OSError, RuntimeError):
            pass
    return None


def _reap(child):
    if child.poll() is not None:
        return
    try:
        child.kill()
        child.wait(timeout=.5)
    except (OSError, subprocess.TimeoutExpired):
        # A host command may already have changed identity. Never escalate
        # just to stop it or keep the interface waiting for its exit.
        Thread(target=child.wait, daemon=True, name='linkwatch-reap').start()


def run_system(cmd, *, timeout, cancel=None, expires=None):
    env = dict(PATH=SYSTEM_PATH, LC_ALL='C.UTF-8', LANG='C.UTF-8', SYSTEMD_PAGER='cat', SYSTEMD_COLORS='0')
    limit = time.monotonic() + timeout
    data = bytearray()
    try:
        def current():
            if (cancel is not None and cancel.is_set()) or (expires is not None and session_time() >= expires):
                raise RequestError('Request interrupted. Refresh to verify any pending change.')

        current()
        child = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 cwd='/', env=env, close_fds=True)
        try:
            with child.stdout, selectors.DefaultSelector() as poll:
                poll.register(child.stdout, selectors.EVENT_READ)
                while True:
                    current()
                    remaining = limit - time.monotonic()
                    if remaining <= 0:
                        raise RequestError('System request timed out. Check the current state before retrying.')
                    if not poll.select(min(.25, remaining)):
                        continue
                    block = os.read(child.stdout.fileno(), 65536)
                    if not block:
                        break
                    data.extend(block)
                    if len(data) > OUTPUT_LIMIT:
                        raise RequestError('The system response exceeds the safe display limit.')
                code = child.wait(timeout=max(.05, limit - time.monotonic()))
        finally:
            _reap(child)
    except (OSError, subprocess.TimeoutExpired):
        raise RequestError('Could not complete the system request. Refresh before trying again.') from None
    return code, data.decode('utf-8', 'replace').strip()
