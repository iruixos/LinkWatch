"""Read-only, bounded Linux route estimates for visible socket views.

RTM_GETROUTE asks the local kernel for its current output interface. It does
not send a probe, resolve an address, spawn a command with endpoint arguments
or establish whether an application sent data. Socket marks, namespaces,
proxies and routing changes can make the real path different.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from ipaddress import ip_address
import os
import socket
import struct
import time

from .core import valid_iface


@dataclass(frozen=True, slots=True)
class Route:
    name: str = ''
    evidence: str = ''
    vpn: bool = False

    @property
    def label(self):
        if not self.name:
            return 'Unknown'
        if self.name == 'lo':
            return 'Loopback'
        prefix = {'bound': 'Bind', 'address': 'IP'}.get(self.evidence, 'VPN' if self.vpn else '')
        return (prefix + ' · ' if prefix else '') + self.name

    @property
    def detail(self):
        note = {
            'route': 'Current kernel route estimate. Marks, proxies and policy rules may change the path.',
            'bound': 'Explicit socket binding. This alone does not establish traffic or reachability.',
            'address': 'Local address belongs to this interface. The actual route is unknown.',
            'loopback': 'Local loopback endpoint.',
        }.get(self.evidence, 'No reliable adapter match for this observation.')
        return self.label + ' · ' + note

    def matches(self, selected):
        if selected == 'vpn':
            return self.vpn and self.evidence == 'route'
        if selected == 'vpn-binding':
            return self.vpn and self.evidence in ('bound', 'address')
        if selected == 'unknown':
            return not self.name
        return selected is None or self.name in selected


# linux/netlink.h, rtnetlink.h, if_addr.h. Ports and addresses use network
# byte order. Avoid adding an iproute2 dependency to socket inventory.
_HEADER = struct.Struct('=IHHII')
_RT = struct.Struct('=BBBBBBBBI')
_IFADDR = struct.Struct('=BBBBI')
_NEWADDR, _GETADDR, _NEWROUTE, _GETROUTE = 20, 22, 24, 26
_DONE, _ERROR = 3, 2
_DST, _SRC, _OIF, _UID, _PROTO, _SPORT, _DPORT = 1, 2, 4, 25, 27, 28, 29
MAX_QUERIES = 512


def _attr(kind, data):
    return struct.pack('=HH', 4 + len(data), kind) + data + bytes(-len(data) % 4)


def _attrs(data):
    pos = 0
    while pos < len(data):
        if len(data) - pos < 4:
            raise ValueError
        length, kind = struct.unpack_from('=HH', data, pos)
        if length < 4 or pos + length > len(data):
            raise ValueError
        yield kind, data[pos+4:pos+length]
        pos += (length + 3) & ~3
    if pos != len(data):
        raise ValueError


def _ip(endpoint):
    return getattr(endpoint.ip, 'ipv4_mapped', None) or endpoint.ip


def _request(item):
    local, peer = _ip(item.local), _ip(item.peer)
    if (local.version != peer.version or peer.is_multicast or peer.is_unspecified
            or local.is_unspecified or (peer.version == 6 and peer.is_link_local)):
        return None
    family = socket.AF_INET if peer.version == 4 else socket.AF_INET6
    bits = len(peer.packed) * 8
    proto = socket.IPPROTO_TCP if item.protocol == 'TCP' else socket.IPPROTO_UDP
    return (_RT.pack(family, bits, bits, 0, 0, 0, 0, 0, 0)
            + _attr(_DST, peer.packed) + _attr(_SRC, local.packed)
            + _attr(_UID, struct.pack('=I', item.uid)) + _attr(_PROTO, bytes([proto]))
            + _attr(_SPORT, struct.pack('!H', item.local.port))
            + _attr(_DPORT, struct.pack('!H', item.peer.port)))


def _messages(data, seq, port):
    pos = 0
    while pos < len(data):
        if len(data) - pos < _HEADER.size:
            raise ValueError
        length, kind, flags, number, receiver = _HEADER.unpack_from(data, pos)
        if (length < _HEADER.size or pos + length > len(data) or flags & 16
                or number != seq or receiver not in (0, port)):
            raise ValueError
        yield kind, data[pos+_HEADER.size:pos+length]
        pos += (length + 3) & ~3
    if pos != len(data):
        raise ValueError


class _Reader:
    def __init__(self, sock, deadline, cancel):
        self.sock, self.deadline, self.cancel = sock, deadline, cancel
        sock.bind((0, 0))
        self.port = sock.getsockname()[0]
        self.indexes = {i: n for i, n in socket.if_nameindex() if valid_iface(n)}
        self.seq = 0

    def _bound_time(self):
        remaining = self.deadline - time.monotonic()
        if self.cancel.is_set() or remaining <= 0:
            raise TimeoutError
        self.sock.settimeout(min(remaining, .025))

    def _exchange(self, kind, payload):
        self.seq += 1
        dump = kind == _GETADDR
        header = _HEADER.pack(_HEADER.size+len(payload), kind, 0x301 if dump else 1, self.seq, self.port)
        self._bound_time()
        self.sock.sendto(header + payload, (0, 0))
        while True:
            self._bound_time()
            data, _, flags, sender = self.sock.recvmsg(65536)
            if sender != (0, 0) or not data or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                raise ValueError
            for tag, body in _messages(data, self.seq, self.port):
                if tag == _ERROR:
                    if dump:
                        raise ValueError
                    return
                if tag == _DONE:
                    if not dump or (body and struct.unpack_from('=i', body)[0]):
                        raise ValueError
                    return
                if tag != (_NEWADDR if dump else _NEWROUTE):
                    raise ValueError
                yield body
            if not dump:
                return

    def addresses(self):
        unique = {}
        for body in self._exchange(_GETADDR, _IFADDR.pack(socket.AF_UNSPEC, 0, 0, 0, 0)):
            family, _, flags, _, index = _IFADDR.unpack_from(body)
            if family not in (socket.AF_INET, socket.AF_INET6) or flags & 0x48:
                continue
            fields = dict(_attrs(body[_IFADDR.size:]))
            addr = fields.get(2) or fields.get(1)  # IFA_LOCAL, IFA_ADDRESS
            if addr:
                ip = ip_address(addr)
                name = self.indexes.get(index, '')
                if unique.setdefault(ip, name) != name:
                    unique[ip] = ''
        return unique

    def lookup(self, request):
        for body in self._exchange(_GETROUTE, request):
            route = _RT.unpack_from(body)
            if route[0] != request[0] or route[7] not in (1, 2):  # unicast or local
                return ''
            interface = dict(_attrs(body[_RT.size:])).get(_OIF)
            if interface:
                return self.indexes.get(struct.unpack('=I', interface)[0], '')
        return ''


def annotate(sample, vpns, cancel, *, seconds=.08):
    """A route or address lookup failure must not fail a socket table."""
    deadline = time.monotonic() + seconds
    result, addresses = {}, {}
    uid = os.getuid()
    if not sample.namespace or cancel.is_set():
        return sample
    try:
        with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE) as sock:
            reader = _Reader(sock, deadline, cancel)
            addresses = reader.addresses()
            for table in sample.tables:
                for item in table.sockets:
                    if (not item.peer or item.listener or item.interface or item.uid != uid
                            or item.peer.loopback or item.local.loopback or len(result) >= MAX_QUERIES):
                        continue
                    query = _request(item)
                    if query is not None:
                        result[id(item)] = reader.lookup(query)
    except (OSError, ValueError, OverflowError, AttributeError, struct.error):
        pass
    if cancel.is_set():
        return sample

    def mapped(s):
        if s.local.loopback or s.peer and s.peer.loopback:
            route = Route('lo', 'loopback')
        elif s.interface:
            route = Route(s.interface, 'bound', s.interface in vpns)
        elif name := result.get(id(s)):
            route = Route(name, 'route', name in vpns)
        elif name := addresses.get(_ip(s.local)):
            route = Route(name, 'address', name in vpns)
        else:
            return s
        return replace(s, route=route)

    return replace(sample, tables=tuple(replace(t, sockets=tuple(map(mapped, t.sockets))) for t in sample.tables))
