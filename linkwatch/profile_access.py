"""A new sealed helper for a protected read or one confirmed profile save."""
from __future__ import annotations

from dataclasses import dataclass
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile, ZipInfo

from .ipsettings import CHANGED, Device, Profile, _require
from .networkfiles import IWD_IP, NETPLAN, read_document
from .profile_helper import SEALS, decode, encode
from .systemtools import RequestError, SYSTEM_PATH, installed

PROFILE_FILES = ('systemtools.py', 'wifi.py', 'ipsettings.py', 'managerbus.py', 'ipprofiles.py',
                 'networkfiles.py', 'profile_helper.py')
PROFILE_SHA256 = '8ed8a9ca3f64462cc782cbc364f427cc889eab59399d35e80395ba60c2a11ebc'
DENIED = 'Authorization cancelled or unavailable. Check polkit, the desktop agent and system Python 3.10+.'


@dataclass(frozen=True)
class Protected:
    manager: str


def profile_code():
    modules = [(Path(__file__).parent / name).read_bytes() for name in PROFILE_FILES]
    _require(sha256(b'\x00'.join(modules)).hexdigest() == PROFILE_SHA256,
             'The IP helper does not match this build. Reinstall LinkWatch.')
    return modules


def _sealed(request):
    modules = profile_code()
    out = os.fdopen(os.memfd_create('LinkWatch-IP', os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING), 'w+b')
    try:
        with ZipFile(out, 'w') as archive:
            archive.writestr(ZipInfo('__main__.py'), 'from linkwatch.profile_helper import main\nmain()\n')
            archive.writestr(ZipInfo('linkwatch/__init__.py'), '')
            archive.writestr(ZipInfo('request.json'), json.dumps(request))
            for name, code in zip(PROFILE_FILES, modules):
                archive.writestr(ZipInfo('linkwatch/' + name), code)
        out.seek(0)
        fcntl.fcntl(out, fcntl.F_ADD_SEALS, SEALS)
        return out
    except BaseException:
        out.close()
        raise


def _request(manager, name, index, cancel, action, **data):
    auth, py = installed('pkexec'), installed('python3')
    _require(auth and py and hasattr(os, 'memfd_create'), DENIED)
    _require(not cancel.is_set(), CHANGED)
    with _sealed(dict(manager=manager, name=name, index=index, action=action, **data)) as helper:
        _require(not cancel.is_set(), CHANGED)
        try:
            proc = subprocess.run([auth, '--disable-internal-agent', py, '-I', '-S', '-B', '/proc/self/fd/0',
                                   'LinkWatch-IP', manager, name, action], stdin=helper, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, close_fds=True, timeout=320,
                                  cwd='/', env=dict(PATH=SYSTEM_PATH, LC_ALL='C.UTF-8'))
            _require(not proc.returncode and len(proc.stdout) <= 65536, DENIED)
            reply = json.loads(proc.stdout)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            raise RequestError('Could not confirm the network operation. Check the profile and live link.') from None
    if 'error' in reply:
        raise RequestError(reply['error'])
    return reply


def load(manager, name, index, cancel, authorize=False):
    if not authorize:
        if manager not in (NETPLAN, IWD_IP):
            try:
                return read_document(manager, name, index).profile
            except PermissionError:
                pass
        return Protected(manager)
    result = _request(manager, name, index, cancel, 'read')
    dev = Device(name, index, 'profile', result['filename'], '', result['filename'], 1, manager, result['token'])
    return Profile(dev, decode(result['families']))


def save(original, proposal, live, cancel):
    dev = original.device
    return _request(dev.manager, dev.name, dev.index, cancel, 'apply' if live else 'save',
                    token=dev.token, families=encode(proposal.families))['message']
