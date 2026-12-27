"""Byte accounting and calendar boundaries. No Qt, sockets or disk I/O here."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .activity import Snapshot, Socket
from .core import byte_rates

DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class Credit:
    """The only application information allowed to cross into storage."""
    identity: str
    label: str
    rx: int
    tx: int


@dataclass(frozen=True, slots=True)
class Interval:
    scope: str  # adapter, apps or loopback
    start: float  # UTC seconds
    end: float
    elapsed: float  # monotonic seconds
    credits: tuple[Credit, ...]
    partial: bool = False


@dataclass(frozen=True, slots=True)
class Flow:
    socket: Socket
    amount: tuple[int, int] | None
    reason: str

    @property
    def loopback(self):
        return self.socket.local.loopback or bool(self.socket.peer and self.socket.peer.loopback)

    @property
    def owner(self):
        return self.socket.owners[0] if len(self.socket.owners) == 1 else None

    @property
    def application(self):
        owner = self.owner
        if not owner:
            return 'Shared' if self.socket.owners else 'Unknown'
        return owner.executable or f'pid-{owner.uid}-{owner.pid}-{owner.start}'

    @property
    def label(self):
        return (self.owner.label or self.owner.name) if self.owner else self.application

    def rates(self, elapsed):
        return byte_rates(self.amount, elapsed) if self.amount is not None else None


@dataclass(frozen=True, slots=True)
class Traffic:
    flows: tuple[Flow, ...] = ()
    elapsed: float = 0.
    intervals: tuple[Interval, ...] = ()


def _candidates(sample):
    """A duplicate kernel cookie must not contribute through either row."""
    sockets = [s for t in sample.tables if t.source == 'diag' and t.complete
               for s in t.sockets if s.protocol == 'TCP' and s.peer and s.has_cookie]
    counts = Counter(s.cookie for s in sockets)
    return {s.identity: s for s in sockets if counts[s.cookie] == 1}


def _difference(sock, old, current):
    if sock.protocol != 'TCP':
        return None, 'UDP and QUIC byte counters are unavailable'
    if not sock.owners or sock.owner_status == 'Unconfirmed':
        return None, 'Owner unavailable'
    if len(sock.owners) != 1:
        return None, 'Shared socket'
    if not sock.owners[0].executable:
        return None, 'Executable unavailable'
    if sock.tcp_bytes is None:
        return None, 'TCP counters unavailable'
    if not sock.has_cookie or current.get(sock.identity) is not sock:
        return None, 'Incomplete or ambiguous socket observation'
    prior = old.get(sock.identity)
    if (not prior or prior.tcp_bytes is None or len(prior.owners) != 1
            or prior.owner_status == 'Unconfirmed'):
        return None, 'Waiting for two complete observations'
    a, b = prior.owners[0], sock.owners[0]
    if (a.uid, a.pid, a.start, a.executable) != (b.uid, b.pid, b.start, b.executable):
        return None, 'Process changed'
    rx, tx = (n - p for n, p in zip(sock.tcp_bytes, prior.tcp_bytes))
    if min(rx, tx) < 0:
        return None, 'TCP counter reset'
    return (rx, tx), ''


def observe(previous: Snapshot | None, sample: Snapshot, interval: int) -> Traffic:
    """Compare adjacent complete TCP families. Keep UDP visible with no rate."""
    elapsed = 0.
    old = {}
    if (previous and sample.namespace and sample.boot and
            (previous.generation, previous.boot, previous.namespace) ==
            (sample.generation, sample.boot, sample.namespace)):
        seconds = sample.mono - previous.mono
        if (0 < seconds <= max(3, interval * 1.5) and sample.wall > previous.wall
                and abs(sample.wall - previous.wall - seconds) <= 1
                and abs(sample.boottime - previous.boottime - seconds) <= 1):
            elapsed = seconds
            old = _candidates(previous)
    current = _candidates(sample)
    flows = []
    groups = ({}, {})
    incomplete = [False, False]
    for table in sample.tables:
        for sock in table.sockets:
            if sock.protocol == 'TCP' and (sock.listener or not sock.peer):
                continue
            flow = Flow(sock, *_difference(sock, old, current))
            flows.append(flow)
            loop = int(flow.loopback)
            if flow.amount is None:
                incomplete[loop] = True
                continue
            group = groups[loop]
            item = group.get(flow.application)
            rx, tx = flow.amount
            group[flow.application] = Credit(flow.application, flow.label,
                                              rx + (item.rx if item else 0),
                                              tx + (item.tx if item else 0))
    intervals = []
    for i, scope in enumerate(('apps', 'loopback')):
        if groups[i]:
            partial = (incomplete[i] or previous.partial or sample.partial
                       or not old.keys() <= current.keys())
            intervals.append(Interval(scope, previous.wall, sample.wall, elapsed,
                                      tuple(groups[i].values()), partial))
    return Traffic(tuple(flows), elapsed, tuple(intervals))


def period_dates(grain: str, anchor: date) -> tuple[date, date]:
    """Inclusive first date, exclusive end date. Weeks start on Monday."""
    if grain == 'month':
        start = anchor.replace(day=1)
        return start, (start + 31 * DAY).replace(day=1)
    if grain == 'week':
        start = anchor - anchor.weekday() * DAY
        return start, start + 7 * DAY
    return anchor, anchor + DAY


def midnight(day: date, zone=None) -> float:
    # A naive datetime.timestamp uses the host's local calendar rules at
    # that instant, including DST. A fixed offset from "now" would be wrong.
    return datetime(day.year, day.month, day.day, tzinfo=zone).timestamp()


def split_days(block: Interval, zone=None):
    """Yield (local date, interval, estimated). Never round both halves."""
    day = datetime.fromtimestamp(block.start, zone).date()
    boundary = midnight(day + DAY, zone)
    if boundary >= block.end:
        yield day, block, False
        return
    first, last = _partition(block, boundary)
    yield day, first, True
    yield datetime.fromtimestamp(boundary, zone).date(), last, True


def split_hours(block: Interval, zone=None):
    """Split a day-clipped interval by wall-clock hour. Fold repeated hours."""
    local = datetime.fromtimestamp(block.start, zone)
    boundary = round(block.start - local.microsecond / 1e6) + 3600 - local.minute * 60 - local.second
    if boundary >= block.end:
        yield local.hour, block, False
        return
    first, last = _partition(block, boundary)
    yield local.hour, first, True
    yield datetime.fromtimestamp(boundary, zone).hour, last, True


def _partition(block: Interval, boundary: float):
    # Valid sampling windows span at most 91 seconds. Work in integer µs
    # so that even large counters conserve every byte across a boundary.
    length = round((block.end - block.start) * 1e6)
    left = round((boundary - block.start) * 1e6)

    def share(value):
        return (value * left + length // 2) // length

    first, last = [], []
    for item in block.credits:
        rx, tx = share(item.rx), share(item.tx)
        first.append(Credit(item.identity, item.label, rx, tx))
        last.append(Credit(item.identity, item.label, item.rx-rx, item.tx-tx))
    seconds = share(round(block.elapsed * 1e6)) / 1e6
    return (Interval(block.scope, block.start, boundary, seconds, tuple(first), block.partial),
            Interval(block.scope, boundary, block.end, block.elapsed-seconds, tuple(last), block.partial))
