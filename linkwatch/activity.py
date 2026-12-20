"""Immutable observations and the short-lived, in-memory socket inventory."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv6Address
import itertools
import unicodedata

from .routes import Route


TABLES = (('TCP', 4), ('TCP', 6), ('UDP', 4), ('UDP', 6))
MAX_SOCKETS = 8192
RECENT_SECONDS = 3.0
TCP_STATES = {
    1: 'Established', 2: 'SYN sent', 3: 'SYN received', 4: 'FIN wait 1',
    5: 'FIN wait 2', 6: 'Time wait', 7: 'Closed', 8: 'Close wait',
    9: 'Last ACK', 10: 'Listening', 11: 'Closing', 12: 'SYN received',
    13: 'Bound',
}


def plain(text: str, limit: int = 80) -> str:
    """Bound text from procfs and DNS, including bidi and terminal controls."""
    return ''.join(c if c.isprintable() and unicodedata.category(c) != 'Cf'
                   else ' ' for c in text[:limit]).strip()


@dataclass(frozen=True, slots=True)
class Endpoint:
    ip: IPv4Address | IPv6Address
    port: int
    zone: str = ''

    @property
    def address(self) -> str:
        if isinstance(self.ip, IPv6Address) and self.ip.ipv4_mapped:
            return f'::ffff:{self.ip.ipv4_mapped}'
        return str(self.ip) + ('%' + self.zone if self.zone else '')

    @property
    def loopback(self) -> bool:
        ip = self.ip.ipv4_mapped if isinstance(self.ip, IPv6Address) else None
        return (ip or self.ip).is_loopback

    @property
    def sort_key(self):
        return self.ip.version, int(self.ip), self.zone, self.port

    def __str__(self):
        host = self.address
        return f'[{host}]:{self.port}' if self.ip.version == 6 else f'{host}:{self.port}'


@dataclass(frozen=True, slots=True)
class Owner:
    uid: int
    pid: int
    start: int
    name: str
    executable: str = ''  # Digest of UID + normalized path. Never a path.
    label: str = ''


@dataclass(frozen=True, slots=True)
class Socket:
    protocol: str
    local: Endpoint
    peer: Endpoint | None
    state: int
    uid: int
    inode: int
    cookie: int | None = None
    interface: str = ''
    owners: tuple[Owner, ...] = ()
    owner_status: str = 'Unknown'
    tcp_bytes: tuple[int, int] | None = None  # Received, acknowledged
    # A route can change while the same socket and counters survive.
    route: Route = field(default_factory=Route, compare=False)

    @property
    def table(self):
        return self.protocol, self.local.ip.version

    @property
    def listener(self):
        return self.state == 10 if self.protocol == 'TCP' else self.peer is None

    @property
    def state_name(self) -> str:
        if self.protocol == 'UDP':
            return 'Bound' if self.peer is None else 'Default peer'
        return TCP_STATES.get(self.state, 'Unknown')

    @property
    def binding(self) -> str:
        if self.local.ip.is_unspecified:
            return 'Wildcard'
        return 'Loopback' if self.local.loopback else 'Specific address'

    @property
    def application(self) -> str:
        if not self.owners:
            return self.owner_status
        name = self.owners[0].name
        return name if len(self.owners) == 1 else f'{name} +{len(self.owners) - 1}'

    @property
    def has_cookie(self):
        return self.cookie not in (None, 0, 0xffffffffffffffff)

    @property
    def identity(self):
        # Namespace and boot are checked once for the whole sample. Cookies
        # survive a handshake, but reconnecting a socket can change its peer.
        endpoints = (self.table, self.uid, self.local, self.peer, self.interface)
        if self.has_cookie:
            return endpoints + ('cookie', self.cookie)
        if self.inode and self.owners:
            generation = tuple((o.uid, o.pid, o.start) for o in self.owners)
            return endpoints + ('inode', self.inode, generation)
        return None


@dataclass(frozen=True, slots=True)
class Table:
    key: tuple[str, int]
    source: str
    sockets: tuple[Socket, ...] = ()
    complete: bool = True
    reason: str = ''


@dataclass(frozen=True, slots=True)
class Snapshot:
    generation: int
    boot: str
    namespace: int
    wall: float
    mono: float
    boottime: float
    tables: tuple[Table, ...]
    owners_complete: bool = True

    @property
    def partial(self):
        return (not self.owners_complete or len(self.tables) != len(TABLES)
                or any(not t.complete or t.source != 'diag' for t in self.tables))

    @property
    def available(self):
        return any(t.complete or t.sockets for t in self.tables)


@dataclass(frozen=True, slots=True)
class Row:
    key: int
    socket: Socket
    first: float
    last: float
    evidence: str = ''
    missing_since: float | None = None
    stale: bool = False

    @property
    def direction(self):
        if self.socket.listener:
            return self.socket.binding
        if self.evidence == 'SYN sent':
            return 'Likely outbound'
        if self.evidence == 'SYN received':
            return 'Likely inbound'
        return 'Unknown' if self.socket.protocol == 'TCP' else '—'


class Inventory:
    """A failed dump never supplies negative evidence about a socket."""
    def __init__(self):
        self._keys = itertools.count()
        self.clear()

    def clear(self):
        self.rows: tuple[Row, ...] = ()
        self.previous: Snapshot | None = None
        self.last_success: float | None = None
        self.limited = False

    def expire(self, now: float):
        self.rows = tuple(row for row in self.rows if row.missing_since is None
                          or now - row.missing_since < RECENT_SECONDS)

    def mark_stale(self):
        """An unreadable snapshot never tells us a socket disappeared."""
        self.rows = tuple(replace(r, stale=True) if r.missing_since is None and not r.stale
                          else r for r in self.rows)

    def update(self, sample: Snapshot):
        old = self.previous
        if old and ((old.boot, old.namespace, old.generation) !=
                    (sample.boot, sample.namespace, sample.generation)
                    or sample.mono < old.mono
                    or abs((sample.boottime - old.boottime) - (sample.mono - old.mono)) > 1):
            self.clear()
        self.previous = sample
        if any(t.complete for t in sample.tables):
            self.last_success = sample.wall

        complete = {t.key for t in sample.tables if t.complete}
        current = [r for r in self.rows if r.missing_since is None]
        active = {r.socket.identity: r for r in current if r.socket.identity is not None}
        # Even when there is no usable identity, keep a row selectable for
        # display while its exact description remains unique. Never transfer
        # timing or direction evidence through these weak matches.
        weak = {r.socket: r for r in current if r.socket.identity is None}
        sockets = [s for table in sample.tables for s in table.sockets]
        counts = Counter(s.identity or s for s in sockets)
        previous_counts = Counter(r.socket.identity or r.socket for r in current)
        seen = set()
        fresh = []
        for sock in sockets:
            identity = sock.identity
            key = identity or sock
            unique = counts[key] == 1 and previous_counts[key] == 1
            prior = (active.get(identity) if identity else weak.get(sock)) if unique else None
            if prior:
                seen.add(prior.key)
            same = prior and identity and not prior.stale
            evidence = prior.evidence if same else ''
            if not evidence and sock.protocol == 'TCP' and sock.state in (2, 3, 12):
                evidence = sock.state_name
            fresh.append(Row(prior.key if prior else next(self._keys), sock,
                             prior.first if same else sample.wall, sample.wall, evidence))

        # Losing the cookie or owner when falling back to procfs isn't
        # evidence of a disappearance. Avoid displaying the same socket
        # twice when the backend or owner visibility changes.
        def observed_endpoint(s):
            return s.table, s.local, s.peer, s.uid, s.inode
        endpoints = {observed_endpoint(s) for s in sockets}
        without_cookie = {observed_endpoint(s) for s in sockets if not s.has_cookie}
        recent = []
        for row in self.rows:
            if row.key in seen:
                continue
            if row.missing_since is not None:
                if sample.mono - row.missing_since < RECENT_SECONDS:
                    recent.append(row)
            elif row.socket.table not in complete:
                if not counts[row.socket.identity or row.socket]:
                    recent.append(replace(row, stale=True))
            elif (observed_endpoint(row.socket) not in endpoints or
                  (row.socket.has_cookie and observed_endpoint(row.socket) not in without_cookie
                   and not counts[row.socket.identity])):
                recent.append(replace(row, missing_since=sample.mono))
        self.limited = len(fresh) + len(recent) > MAX_SOCKETS
        self.rows = tuple((fresh + recent)[:MAX_SOCKETS])
