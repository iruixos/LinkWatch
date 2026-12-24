"""One reviewed, local IP operation in an isolated system interpreter.

No path, command, file contents, credentials or free-form configuration from
the GUI. Rediscover the owner and source after polkit, then compare the
original fingerprint and independently parse all requested settings.
"""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from socket import if_nametoindex
import stat
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event
from zipfile import ZipFile

from .ipprofiles import Profiles
from .ipsettings import CHANGED, IPConfig, _require
from .networkfiles import (COMPLEX, DHCPCD, IFUP, IWD_IP, MANAGERS, NETPLAN, NETWORKD,
                           dhcpcd_instance, read_document)
from .systemtools import RequestError, installed, run_system

SEALS = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
BACKUP = '.linkwatch-previous'
FAILED = 'Could not verify the updated configuration.'


def encode(families):
    return [item.values() if item else None for item in families]


def decode(values):
    _require(isinstance(values, list) and len(values) == 2)
    result = []
    for version, fields in zip((4, 6), values):
        if fields is None:
            result.append(None)
            continue
        _require(isinstance(fields, list) and len(fields) == (7 if version == 4 else 6)
                 and all(isinstance(x, str) and len(x) <= 8192 for x in fields))
        result.append(IPConfig.parse(version, *fields))
    return tuple(result)


def _run(tool, *args):
    exe = installed(tool)
    _require(exe, 'The network service’s system tool is unavailable.')
    if tool in ('ifquery', 'ifup', 'ifdown'):
        _require(Path(exe).name == tool, 'Cannot verify the ifupdown operation.')
    code, _ = run_system([exe, *args], timeout=30)
    _require(not code, 'The system network tool did not accept these settings.')


def _validate(manager, name, rendered):
    if manager in (NETPLAN, IFUP):
        with TemporaryDirectory(dir='/run', prefix='linkwatch-check-') as directory:
            if manager == NETPLAN:
                tree = Path(directory) / 'etc/netplan'
                tree.mkdir(parents=True)
                cfg = tree / 'check.yaml'
                cfg.write_text(rendered)
                cfg.chmod(0o600)
                _run('netplan', 'get', '--root-dir', directory, 'version')
            else:
                path = Path(directory) / 'interfaces'
                path.write_text(rendered)
                _run('ifquery', '-i', str(path), name)


def _activate(manager, name, index):
    if manager in (NETWORKD, NETPLAN):
        if manager == NETPLAN:
            _run('netplan', 'generate')
        _run('networkctl', 'reload')
        _run('networkctl', 'reconfigure', str(index))
    elif manager == IFUP:
        _run('ifup', name)
    elif manager == DHCPCD:
        args = dhcpcd_instance(name)
        _require(args, CHANGED)
        _run('dhcpcd', '-n', *args)


def _replace(path, data, info=None):
    with NamedTemporaryFile(dir=path.parent, prefix='.linkwatch-', delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(data)
            out.flush()
            if info:
                os.fchown(out.fileno(), info.st_uid, info.st_gid)
                os.fchmod(out.fileno(), stat.S_IMODE(info.st_mode))
                for attr in os.listxattr(path):
                    if attr in ('security.selinux', 'system.posix_acl_access'):
                        os.setxattr(temporary, attr, os.getxattr(path, attr))
            os.fsync(out.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _same_file(path, info, data):
    current = path.lstat()
    # A read can change atime. Compare identity, metadata change time and
    # bytes instead, including changes made by a concurrent editor.
    return (stat.S_ISREG(current.st_mode) and os.path.samestat(current, info)
            and current.st_ctime_ns == info.st_ctime_ns and path.read_bytes() == data)


def _save(document, updated, live, *, check_link=False):
    directory = os.open(document.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RequestError('Another profile change is in progress. Refresh before trying again.') from None
        return _save_locked(document, updated, live, check_link)
    finally:
        os.close(directory)


def _save_locked(document, updated, live, check_link):
    device = document.profile.device
    name, index, manager = device.name, device.index, device.manager
    path = document.path
    original = document.text.encode()
    rendered = document.propose(updated)
    _validate(manager, name, rendered)
    info = path.lstat()
    _require(_same_file(path, info, original), CHANGED)
    if check_link:
        owner, wifi = Profiles(Event())._owner(name, index)
        _require(owner == manager and read_document(owner, name, index, wifi=wifi).profile == document.profile,
                 CHANGED)
    backup = path.with_name('.' + path.name + BACKUP)
    _replace(backup, original)
    down = live and manager == IFUP
    replaced = False
    try:
        if down:
            _run('ifdown', name)
        _require(_same_file(path, info, original), CHANGED)
        if check_link:
            _require(if_nametoindex(name) == index, CHANGED)
        _replace(path, rendered.encode(), info)
        replaced = True
        _require(path.read_bytes() == rendered.encode(), FAILED)
        if live:
            if check_link:
                _require(if_nametoindex(name) == index, CHANGED)
            _activate(manager, name, index)
        _require(path.read_bytes() == rendered.encode(), FAILED)
    except (OSError, RequestError):
        try:
            if replaced:
                _require(path.read_bytes() == rendered.encode(), CHANGED)
                _replace(path, original, info)
                _require(path.read_bytes() == original, FAILED)
            _require(path.read_bytes() == original, CHANGED)
            if down or live and replaced:
                if check_link:
                    _require(if_nametoindex(name) == index, CHANGED)
                _activate(manager, name, index)
        except (OSError, RequestError):
            raise RequestError('The change failed and recovery is unconfirmed. Check the connection and '
                               'the protected previous copy before making another change.') from None
        raise RequestError('The change failed. The original file is in place. Check live connectivity.') from None
    return ('Saved and verified. The network service accepted the request. Check connectivity.' if live else
            'Profile saved and verified. The new settings take effect on the next service reload or restart.')


def run(payload):
    from dataclasses import replace
    name, index, manager = (payload[k] for k in ('name', 'index', 'manager'))
    original = payload.get('token')
    _require(manager in MANAGERS)
    owner, wifi = Profiles(Event())._owner(name, index)
    _require(owner == manager, CHANGED)
    document = read_document(manager, name, index, wifi=wifi)
    profile = document.profile
    if payload.get('action') == 'read':
        return {'filename':profile.device.path, 'token':profile.device.token, 'families':encode(profile.families)}
    _require(payload.get('action') in ('save', 'apply') and original == profile.device.token, CHANGED)
    _require(manager != IWD_IP or payload['action'] == 'save', CHANGED)
    proposal = replace(profile, families=decode(payload['families']))
    return {'message':_save(document, proposal, payload['action'] == 'apply', check_link=True)}


def main():
    os.umask(0o077)
    try:
        _require(os.geteuid() == 0 and sys.flags.isolated and sys.flags.no_site
                 and fcntl.fcntl(0, fcntl.F_GET_SEALS) & SEALS == SEALS)
        with ZipFile('/proc/self/fd/0') as archive:
            _require(archive.getinfo('request.json').file_size <= 65536)
            payload = json.loads(archive.read('request.json'))
        result = run(payload)
    except RequestError as exc:
        result = {'error':str(exc)}
    except Exception:
        result = {'error':COMPLEX}
    print(json.dumps(result, ensure_ascii=True))
