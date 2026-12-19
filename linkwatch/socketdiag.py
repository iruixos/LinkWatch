"""Read-only Linux socket inventory. No packets, probes, elevation or DNS."""
from __future__ import annotations

from dataclasses import replace
import errno
import hashlib
from ipaddress import ip_address
import os
from pathlib import Path
import re
import socket
import struct
import sys
import time

from .activity import MAX_SOCKETS, TABLES, Endpoint, Owner, Snapshot, Socket, Table, plain


# linux/netlink.h, linux/sock_diag.h, linux/inet_diag.h. Native scalars
# except for the socket addresses and ports, which are in network order.
HEADER = struct.Struct('=IHHII')
REQUEST = struct.Struct('=BBBBI48x')
DIAG = 20  # SOCK_DIAG_BY_FAMILY
ERROR, DONE, OVERRUN = 2, 3, 4
MULTI, INTERRUPTED = 0x2, 0x10
DUMP_REQUEST = 0x301  # NLM_F_REQUEST | NLM_F_ROOT | NLM_F_MATCH
FAMILY = {4: socket.AF_INET, 6: socket.AF_INET6}
PROTOCOL = {'TCP': socket.IPPROTO_TCP, 'UDP': socket.IPPROTO_UDP}
INET_DIAG_INFO = 2
TCP_COUNTERS = struct.Struct('=QQ')
ACK_OFFSET = 120  # offsetof(struct tcp_info, tcpi_bytes_acked) in linux/tcp.h
FALLBACK = {errno.EACCES, errno.EPERM, errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT,
            errno.EOPNOTSUPP, errno.ENOENT, errno.ENOSYS, errno.EINVAL}
SCAN_SECONDS = 1.4
MAX_FDS = 100_000


class InvalidDump(ValueError):
    """An incomplete or malformed table has no authority to remove rows."""


def _endpoint(address, port, interface=''):
    ip = ip_address(address)
    zone = interface if ip.version == 6 and (ip.is_link_local or ip.is_multicast) else ''
    return Endpoint(ip, port, zone)


def _socket(key, local, peer, state, uid, inode, **fields):
    if (peer.ip.is_unspecified and peer.port == 0) or (key[0] == 'TCP' and state == 10):
        peer = None
    return Socket(key[0], local, peer, state, uid, inode, **fields)


def _diag_row(data, key, interfaces):
    if len(data) < 72 or data[0] != FAMILY[key[1]]:
        raise InvalidDump
    pos = 72
    counters = None
    while pos < len(data):
        if len(data) - pos < 4:
            raise InvalidDump
        length, kind = struct.unpack_from('=HH', data, pos)
        if length < 4 or pos + length > len(data):
            raise InvalidDump
        # Older kernels can return only a prefix. Never read through padding
        # into another attribute or interpret a UDP extension as tcp_info.
        if (key[0] == 'TCP' and kind == INET_DIAG_INFO
                and length >= 4 + ACK_OFFSET + TCP_COUNTERS.size):
            acked, received = TCP_COUNTERS.unpack_from(data, pos + 4 + ACK_OFFSET)
            counters = received, acked
        pos += (length + 3) & ~3
    if pos != len(data):
        raise InvalidDump

    port, remote = struct.unpack_from('!HH', data, 4)
    index, low, high = struct.unpack_from('=III', data, 40)
    uid, inode = struct.unpack_from('=II', data, 64)
    cookie = (high << 32) | low
    if cookie in (0, 0xffffffffffffffff):
        cookie = None
    if index and index not in interfaces:
        try:
            interfaces[index] = plain(socket.if_indextoname(index), 32) or str(index)
        except (ValueError, OverflowError, OSError):
            interfaces[index] = str(index)
    interface = interfaces.get(index, '')
    size = 4 if key[1] == 4 else 16
    local = _endpoint(data[8:8+size], port, interface)
    peer = _endpoint(data[24:24+size], remote, interface)
    return _socket(key, local, peer, data[1], uid, inode, cookie=cookie, interface=interface,
                   tcp_bytes=counters)


def _packet(packet, key, seq, port, interfaces):
    """Parse exactly one datagram. The kernel sender is checked by the caller."""
    rows, pos, done = [], 0, False
    if not packet:
        raise InvalidDump
    while pos < len(packet):
        if done or len(packet) - pos < HEADER.size:
            raise InvalidDump
        length, kind, flags, number, receiver = HEADER.unpack_from(packet, pos)
        if (length < HEADER.size or pos + length > len(packet) or
                number != seq or receiver not in (0, port) or flags & INTERRUPTED):
            raise InvalidDump
        data = packet[pos+HEADER.size:pos+length]
        pos += (length + 3) & ~3
        if pos > len(packet):
            raise InvalidDump
        if kind in (ERROR, DONE):
            if kind == ERROR and len(data) < 4:
                raise InvalidDump
            if data:
                if len(data) < 4:
                    raise InvalidDump
                error, = struct.unpack_from('=i', data)
                if error < 0:
                    raise OSError(-error, 'Socket inventory unavailable')
                if error > 0:
                    raise InvalidDump
            done = kind == DONE
        elif kind == DIAG and flags & MULTI:
            rows.append(_diag_row(data, key, interfaces))
        else:  # Includes NLMSG_OVERRUN
            raise InvalidDump
    return rows, done


def _time_left(deadline, cancel):
    remaining = deadline - time.monotonic()
    if remaining <= 0 or cancel.is_set():
        raise TimeoutError
    return remaining


def _dump(key, deadline, cancel, limit):
    if not sys.platform.startswith('linux') or not hasattr(socket, 'AF_NETLINK'):
        raise OSError(errno.EAFNOSUPPORT, 'Linux socket diagnostics required')
    # Each table has a dedicated socket. A failed dump cannot leak pieces of
    # a previous multipart reply into a later request.
    seq = 1
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, getattr(socket, 'NETLINK_SOCK_DIAG', 4)) as sock:
        sock.bind((0, 0))
        port = sock.getsockname()[0]
        extensions = 1 << (INET_DIAG_INFO - 1) if key[0] == 'TCP' else 0
        request = REQUEST.pack(FAMILY[key[1]], PROTOCOL[key[0]], extensions, 0, 0xffffffff)
        header = HEADER.pack(HEADER.size + len(request), DIAG, DUMP_REQUEST, seq, port)
        sock.settimeout(min(.1, _time_left(deadline, cancel)))
        sock.sendto(header + request, (0, 0))
        collected, interfaces = [], {}
        while True:
            sock.settimeout(min(.1, _time_left(deadline, cancel)))
            packet, _, flags, address = sock.recvmsg(256 * 1024)
            if address != (0, 0) or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                raise InvalidDump
            rows, done = _packet(packet, key, seq, port, interfaces)
            if len(collected) + len(rows) > limit:
                collected.extend(rows[:limit-len(collected)])
                return Table(key, 'diag', tuple(collected), False, 'Socket limit reached')
            collected.extend(rows)
            if done:
                return Table(key, 'diag', tuple(collected))


def _proc_address(token, family):
    size = 8 if family == 4 else 32
    if len(token) != size + 5 or token[size] != ':' or not re.fullmatch(
            r'[0-9a-fA-F]+:[0-9a-fA-F]{4}', token):
        raise InvalidDump
    # /proc prints host-endian 32-bit words, including all four IPv6 words.
    address = b''.join(struct.pack('=I', int(token[i:i+8], 16)) for i in range(0, size, 8))
    return _endpoint(address, int(token[-4:], 16))


def _proc_row(line, key):
    fields = line.split()
    if (len(fields) < 10 or not re.fullmatch(r'[0-9]+:', fields[0])
            or not re.fullmatch(r'[0-9a-fA-F]{2}', fields[3])
            or not all(re.fullmatch(r'[0-9]{1,20}', fields[i]) for i in (7, 8, 9))):
        raise InvalidDump
    uid, inode = int(fields[7]), int(fields[9])
    if uid > 0xffffffff or inode > 0xffffffffffffffff:
        raise InvalidDump
    local = _proc_address(fields[1], key[1])
    peer = _proc_address(fields[2], key[1])
    return _socket(key, local, peer, int(fields[3], 16), uid, inode)


def _proc_table(root, key, deadline, cancel, limit):
    filename = key[0].lower() + ('6' if key[1] == 6 else '')
    rows = []
    with (root / 'self' / 'net' / filename).open('r', encoding='ascii') as stream:
        header = stream.readline(1024).split()
        if (header[:2] != ['sl', 'local_address'] or len(header) < 4 or
                header[2] not in ('rem_address', 'remote_address') or header[3] != 'st'
                or 'inode' not in header):
            raise InvalidDump
        for line in stream:
            _time_left(deadline, cancel)
            if len(rows) >= limit:
                return Table(key, 'proc', tuple(rows), False, 'Socket limit reached')
            rows.append(_proc_row(line, key))
    return Table(key, 'proc', tuple(rows))


def _table(root, key, deadline, cancel, limit):
    if limit <= 0:
        return Table(key, 'unavailable', (), False, 'Socket limit reached')
    try:
        _time_left(deadline, cancel)
        try:
            return _dump(key, deadline, cancel, limit)
        except OSError as error:
            if error.errno not in FALLBACK:
                raise
        return _proc_table(root, key, deadline, cancel, limit)
    except TimeoutError:
        reason = 'Read timed out'
    except (OSError, ValueError, OverflowError, struct.error):
        reason = 'Access denied or incomplete read'
    return Table(key, 'unavailable', (), False, reason)


def _identity(directory, pid, uid):
    # Anchor both observations to the same proc directory, even if the PID
    # exits and is reused during the walk. Never open cmdline, environ or exe.
    if os.fstat(directory).st_uid != uid:
        raise PermissionError
    with os.fdopen(os.open('stat', os.O_RDONLY | os.O_CLOEXEC, dir_fd=directory), 'rb') as stream:
        value = stream.read(4096)
    left, right = value.find(b'('), value.rfind(b')')
    fields = value[right+1:].split()  # starts at field 3
    if (left < 1 or right <= left or len(fields) <= 19 or int(value[:left]) != pid
            or not fields[19].isdigit()):
        raise ValueError
    name = plain(value[left+1:right].decode('utf-8', 'replace')) or 'Unnamed process'
    return Owner(uid, pid, int(fields[19]), name)


def _executable(directory, owner):
    # Only inspect the symlink for a process that holds a matching socket.
    # No raw executable path leaves this function.
    try:
        target = os.readlink('exe', dir_fd=directory)
    except OSError:
        return owner
    if not target.startswith('/') or target.startswith('/memfd:'):
        return owner
    path = os.path.normpath(target.removesuffix(' (deleted)'))
    identity = hashlib.sha256(str(owner.uid).encode() + b'\0' + os.fsencode(path)).hexdigest()
    return replace(owner, executable=identity, label=plain(os.path.basename(path)) or 'Unnamed executable')


def _owners(root, uid, wanted, deadline, cancel):
    found, vanished = {}, set()
    complete, visited = True, 0
    if not wanted:
        return found, vanished, complete
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        with os.scandir(root) as processes:
            for entry in processes:
                if not entry.name.isdecimal():
                    continue
                _time_left(deadline, cancel)
                matches = {}
                try:
                    if entry.stat(follow_symlinks=False).st_uid != uid:
                        continue
                    directory = os.open(entry.path, flags)
                    try:
                        pid = int(entry.name)
                        owner = _identity(directory, pid, uid)
                        fds = os.open('fd', flags, dir_fd=directory)
                        try:
                            with os.scandir(fds) as handles:
                                for item in handles:
                                    visited += 1
                                    if visited > MAX_FDS:
                                        return found, vanished.union(found), False
                                    if visited % 64 == 0:
                                        _time_left(deadline, cancel)
                                    try:
                                        target = os.readlink(item.name, dir_fd=fds)
                                    except FileNotFoundError:
                                        continue
                                    if target in wanted:
                                        matches[target] = item.name
                            if matches:
                                owner = _executable(directory, owner)
                                after = _executable(directory, _identity(directory, pid, uid))
                                if after != owner:
                                    vanished.update(matches)
                                    continue
                            for target, name in matches.items():
                                if os.readlink(name, dir_fd=fds) == target:
                                    found.setdefault(target, []).append(owner)
                                else:
                                    vanished.add(target)
                        finally:
                            os.close(fds)
                    finally:
                        os.close(directory)
                except TimeoutError:
                    return found, vanished.union(found), False
                except (ProcessLookupError, FileNotFoundError):
                    vanished.update(matches)
                except (OSError, ValueError):
                    complete = False
                    vanished.update(matches)
    except OSError:
        return found, vanished.union(found), False
    return found, vanished, complete


def _attribute(tables, root, deadline, cancel):
    uid = os.getuid()
    wanted = {f'socket:[{s.inode}]' for t in tables for s in t.sockets if s.uid == uid and s.inode}
    found, vanished, complete = _owners(root, uid, wanted, deadline, cancel)

    def assign(s):
        if not s.inode:
            return s
        if s.uid != uid:
            return replace(s, owner_status='Restricted')
        target = f'socket:[{s.inode}]'
        owners = tuple(sorted(found.get(target, ()), key=lambda o: o.pid))
        if owners:
            # An unrelated inaccessible PID limits overall coverage. Only a
            # truncated walk or uncertainty about this inode invalidates it.
            status = ('Shared' if len(owners) > 1 else
                      'Unconfirmed' if target in vanished else 'Known')
            return replace(s, owners=owners, owner_status=status)
        return replace(s, owner_status='Exited or changed' if target in vanished else 'Unknown')

    result = tuple(replace(t, sockets=tuple(map(assign, t.sockets))) for t in tables)
    return result, complete and all(s.owners or not s.inode for t in result for s in t.sockets)


def collect(generation, boot, cancel, root=Path('/proc')):
    """One bounded, best-effort snapshot. Retry on the next scheduled tick."""
    mono = time.monotonic()
    uptime = time.clock_gettime(time.CLOCK_BOOTTIME)
    wall = time.time()
    deadline = mono + SCAN_SECONDS
    try:
        namespace = (root / 'self' / 'ns' / 'net').stat().st_ino
    except OSError:
        namespace = 0
    tables = []
    remaining = MAX_SOCKETS
    for key in TABLES:
        table = _table(root, key, min(deadline, time.monotonic() + .25), cancel, remaining)
        tables.append(table)
        remaining -= len(table.sockets)
    tables, complete = _attribute(tables, root, deadline, cancel)
    return Snapshot(generation, boot, namespace, wall, mono, uptime, tables, complete)
