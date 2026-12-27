"""Short-lived, single-client firewall process. No listener, profile, GUI or shell.

The private channel understands only inventory reads, an optional silent resolver
read, and structured changes against an exact inventory. It never accepts a
command, executable path, option string, rule listing or file from the client.
"""
from __future__ import annotations

from dataclasses import asdict
import fcntl
import hashlib
import json
import os
import select
import socket
import struct
import sys

from . import firewall_access as access
from .firewall import ADMIN_MINUTES, DEFAULT_ADMIN_MINUTES, Change, FirewallError, Host, Spec, plan, require, risks
from .systemtools import OUTPUT_LIMIT, SYSTEM_PATH, session_time

SEALS = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
HEADER = struct.Struct('!iI')
REQUEST_LIMIT = 4096
ENDED = 'The Admin session ended. Refresh the rules and choose Admin to start a new session.'
CHANGED = 'The firewall changed outside LinkWatch. Refresh and review the new rules.'


def read_bytes(channel, size, deadline, cancel=None):
    """Never extend the boot-clock deadline for activity, sleep or partial frames."""
    data = bytearray()
    while len(data) < size:
        if session_time() >= deadline or cancel is not None and cancel.is_set():
            raise TimeoutError
        try:
            block = channel.recv(min(size - len(data), 65536))
        except socket.timeout:
            continue
        if not block:
            raise EOFError
        data.extend(block)
    return bytes(data)


def reply(channel, code, text):
    body = text.encode('utf-8')
    require(len(body) <= OUTPUT_LIMIT)
    channel.sendall(HEADER.pack(code, len(body)) + body)


def fingerprint(report):
    data = json.dumps(asdict(report), sort_keys=True, separators=(',', ':')).encode('ascii')
    return hashlib.sha256(data).hexdigest()


def encode_change(proposal, confirmed):
    report, change = proposal.before, proposal.change
    return dict(action='apply', view=report.view, before=fingerprint(report),
                operation=change.operation, scope=report.scopes.index(change.scope),
                spec=asdict(change.spec) if change.spec else None,
                original=report.rules.index(change.original) if change.original else None,
                value=change.value, prepend=change.prepend, simple_port=change.simple_port,
                anchor=report.rules.index(change.anchor) if change.anchor else None,
                confirmed=confirmed == 'APPLY')


def _item(items, index):
    require(type(index) is int and 0 <= index < len(items))
    return items[index]


def decode_change(report, request):
    require(set(request) == {'action', 'view', 'before', 'operation', 'scope', 'spec', 'original',
                             'value', 'prepend', 'simple_port', 'anchor', 'confirmed'})
    require(request['before'] == fingerprint(report), CHANGED)
    require(request['action'] == 'apply' and type(request['confirmed']) is bool
            and type(request['operation']) is str and type(request['value']) is str)
    fields = request['spec']
    if fields is not None:
        require(isinstance(fields, dict) and set(fields) == set(Spec.__dataclass_fields__))
    scope = _item(report.scopes, request['scope'])
    original, anchor = (None if n is None else _item(report.rules, n)
                        for n in (request['original'], request['anchor']))
    change = Change(request['operation'], scope, Spec(**fields) if fields is not None else None,
                    original, request['value'], request['prepend'], request['simple_port'], anchor)
    proposal = plan(report, change)
    # The GUI separately checks the user's addresses/routes and the typed phrase.
    # Check all risks independent of that private network context again here.
    require(request['confirmed'] or not risks(proposal, Host(complete=True)), 'Review and confirm this change.')
    return proposal


def dispatch(request, manager, domains, expires, cancel, run):
    """Rebuild native arguments locally from the current manager's typed data."""
    access._check(expires, cancel)
    require(manager in access.TOOLS and isinstance(request, dict))
    if request == {'action': 'dns'}:
        require(domains)
        return run('resolvectl', access.CACHE_READ)
    view = request.get('view')
    require(type(view) is int and view in range(4 if manager == 'firewalld' else 1))
    if request == {'action': 'read', 'view': view}:
        if manager == 'firewalld':
            require(access._firewalld_state(run) == 'active', 'firewalld is no longer active.')
        return run(access.TOOLS[manager], access._reading(manager, view))
    require(request.get('action') == 'apply')
    current = access.inspect(manager, view, True, run=run)
    proposal = decode_change(current, request)
    access._submit(proposal, expires, cancel, run)
    return 0, ''


class _Peer:
    def __init__(self, channel):
        self.channel = channel

    def is_set(self):
        # Requests are sequential. Disconnect or unexpected pipelining cancels
        # the next operation, including the second half of an edit.
        try:
            return bool(select.select([self.channel], [], [], 0)[0])
        except (OSError, ValueError):
            return True


def serve(channel, manager, domains, minutes=DEFAULT_ADMIN_MINUTES, *, execute=access.execute):
    # Only the original launch can select a duration. IPC can never reset this deadline.
    deadline = session_time() + access.admin_seconds(minutes)
    cancel = _Peer(channel)

    def run(name, args, elevated=False):
        access._check(deadline, cancel)
        # Already running under the single approval. Never call pkexec here.
        return execute(name, args, False, cancel=cancel, expires=deadline)

    channel.settimeout(.5)
    reply(channel, 0, str(deadline))
    while session_time() < deadline:
        size, = struct.unpack('!I', read_bytes(channel, 4, deadline))
        require(0 < size <= REQUEST_LIMIT)
        request = json.loads(read_bytes(channel, size, deadline).decode('utf-8'))
        try:
            code, text = dispatch(request, manager, domains, deadline, cancel, run)
        except FirewallError as exc:
            reply(channel, -1, str(exc))
        else:
            reply(channel, code, text)


def main():
    try:
        require(os.geteuid() == 0 and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode)
        require(fcntl.fcntl(0, fcntl.F_GET_SEALS) & SEALS == SEALS)
        require(len(sys.argv) == 5 and sys.argv[1] == 'LinkWatch-Firewall'
                and sys.argv[2] in access.TOOLS and sys.argv[3] in ('rules', 'rules-and-dns')
                and sys.argv[4] in tuple(map(str, ADMIN_MINUTES)))
        with socket.socket(fileno=1) as channel:
            pid, uid, _ = struct.unpack('3i', channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            require(channel.family == socket.AF_UNIX and pid == os.getppid()
                    and str(uid) == os.environ.get('PKEXEC_UID'))
            os.environ.clear()
            os.environ.update(PATH=SYSTEM_PATH, LC_ALL='C.UTF-8')
            os.chdir('/')
            os.umask(0o077)
            serve(channel, sys.argv[2], sys.argv[3] == 'rules-and-dns', int(sys.argv[4]))
    except (OSError, ValueError, EOFError, RecursionError, TypeError):
        return
