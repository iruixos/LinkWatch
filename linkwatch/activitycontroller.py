"""Schedule one cancellable inventory scan and explicit, scoped name lookups."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from ipaddress import ip_address
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot, SLOT
from PySide6.QtNetwork import QHostInfo

from .activity import Inventory, RECENT_SECONDS, Row, Snapshot, plain
from .socketdiag import collect, SCAN_SECONDS
from .usage import Traffic, observe
from .routes import annotate


@dataclass(frozen=True, slots=True)
class ViewState:
    rows: tuple[Row, ...] = ()
    status: str = 'Checking…'
    explanation: str = ''
    success: float | None = None
    traffic: Traffic = Traffic()


class _Scan(threading.Thread):
    """The worker never touches Qt, a controller, a database or the dashboard."""
    def __init__(self, reader, generation, boot, previous, interval, vpns=None):
        super().__init__(name='linkwatch-sockets', daemon=True)
        self.reader = reader
        self.vpns = vpns
        self.generation = generation
        self.boot = boot
        self.cancel = threading.Event()
        self.result: Snapshot | None = None
        self.previous = previous
        self.interval = interval
        self.traffic = None
        self.started = time.monotonic()

    def run(self):
        try:
            result = self.reader(self.generation, self.boot, self.cancel)
            if result is not None and not self.cancel.is_set():
                if self.vpns is not None:
                    # Optional route evidence must never cost a socket snapshot.
                    try:
                        result = annotate(result, self.vpns, self.cancel)
                    except Exception:
                        pass
                self.traffic = observe(self.previous, result, self.interval)
            if not self.cancel.is_set():
                self.result = result
        except Exception:
            # An OS/driver failure must not escape the callback, leak names
            # in an exception or bring down adapter monitoring.
            self.result = None
        finally:
            self.previous = None
            if self.cancel.is_set():
                self.result = self.traffic = None


def _suspend_offset():
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


class ActivityController(QObject):
    changed = Signal(object)
    measured = Signal(object)
    observed = Signal(object)
    invalidated = Signal()
    interval = 2.0

    def __init__(self, boot, parent=None, reader=collect):
        super().__init__(parent)
        self.boot = boot
        self.reader = reader
        self.inventory = Inventory()
        self.vpn_interfaces = frozenset()
        self.mode = 'visible'
        self.previous = None
        self.traffic = Traffic()
        self.generation = 0
        self.visible = self.paused = self.closed = False
        self.job = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._tick)
        self.state = ViewState()
        self.due = 0.
        self.failures = 0
        self._offset = _suspend_offset()

    @property
    def running(self):
        return (not self.paused and not self.closed and
                (self.mode == 'background' or self.mode == 'visible' and self.visible))

    def configure(self, mode, interval, *, reset=False):
        if not self.closed and (reset or (mode, interval) != (self.mode, self.interval)):
            self.mode, self.interval = mode, interval
            self.paused = False
            self.reset()

    def _publish(self, status, explanation=''):
        self.state = ViewState(self.inventory.rows, status, explanation,
                               self.inventory.last_success, self.traffic)
        self.changed.emit(self.state)

    def _invalidate(self):
        self.generation += 1
        self.timer.stop()
        if self.job is not None:
            self.job.cancel.set()
            self.job.previous = self.job.result = self.job.traffic = None
        self.invalidated.emit()
        self.inventory.clear()
        self.previous = None
        self.traffic = Traffic()
        self.due = 0.
        self.failures = 0
        self._offset = _suspend_offset()

    def reset(self):
        self._invalidate()
        if self.mode == 'off':
            self._publish('Off', 'Turn on network activity in Preferences → Monitoring.')
        else:
            self._publish('Paused' if self.paused else 'Checking…')
        if self.running:
            self.timer.start(0)

    def set_visible(self, visible):
        if self.closed or visible == self.visible:
            return
        self.visible = visible
        if self.mode == 'background':
            # Keep the two-sample baseline but release the hidden socket
            # model, selection, DNS results and any open detail view.
            self.invalidated.emit()
            self.inventory.clear()
            self.traffic = Traffic()
            self._publish('Paused' if self.paused else 'Checking…')
            if visible and self.running and self.job is None:
                self.due = 0.
                self.timer.start(0)
            return
        self.paused = False
        self.reset()

    def set_paused(self, paused):
        if self.closed or self.mode == 'off' or not self.visible or paused == self.paused:
            return
        self.paused = paused
        if paused:
            frozen = self.state
            self._invalidate()
            self.state = ViewState(frozen.rows, 'Paused', 'All socket collection is paused.',
                                   frozen.success, frozen.traffic)
            self.changed.emit(self.state)
        else:
            self.reset()

    def shutdown(self):
        self.closed = True
        self.visible = False
        self.reset()
        if self.job is not None:
            # All regular reads have a deadline. Do not let a hung procfs
            # syscall delay an upgrade or let an old reply reach the UI.
            self.job.join(.15)
            self.job = None

    def _accept(self, sample, traffic=None):
        if not self.running or sample.generation != self.generation or sample.boot != self.boot:
            return
        if self.previous is not None and sample.mono <= self.previous.mono:
            return
        if self.visible:
            self.inventory.update(sample)
        notes = []
        for table in sample.tables:
            label = f'{table.key[0]} IPv{table.key[1]}'
            if not table.complete:
                notes.append(f'{label} · {table.reason or "Incomplete"}')
            elif table.source == 'proc':
                notes.append(f'{label} · procfs fallback, no binding or cookie')
        if not sample.owners_complete:
            notes.append('Some owners could not be read or belong to another user.')
        if not sample.namespace:
            notes.append('Network namespace unknown. TCP rates are unavailable.')
        if self.inventory.limited:
            notes.append('Row limit reached.')
        if not sample.available:
            self._failure(notes)
            return
        self.failures = 0
        if traffic is None:
            traffic = observe(self.previous, sample, self.interval)
        self.previous = sample
        self.observed.emit(sample)
        for block in traffic.intervals:
            self.measured.emit(block)
        if not self.visible:
            return
        self.traffic = traffic
        self._publish('Partial visibility' if sample.partial or notes else 'Live', '\n'.join(notes))

    def _failure(self, notes=()):
        self.failures = min(4, self.failures + 1)
        self.previous = None
        self.traffic = Traffic()
        if not self.visible:
            return
        self.inventory.mark_stale()
        self._publish('Stale' if self.inventory.last_success is not None else 'Unavailable',
                      '\n'.join((*notes, 'Cannot read local sockets. Retrying automatically.')))

    @Slot()
    def _tick(self):
        if not self.running:
            return
        try:
            self._advance()
        except Exception:
            self._failure()
            self.timer.start(4000)

    def _advance(self):
        if abs(_suspend_offset() - self._offset) > 1:
            self.reset()
            return
        now = time.monotonic()
        if self.job is not None:
            job = self.job
            if job.is_alive():
                if now - job.started > SCAN_SECONDS + .35 and not job.cancel.is_set():
                    job.cancel.set()
                    self._failure()
                    self.due = now + self.interval
                self.timer.start(150 if job.cancel.is_set() else 40)
                return
            self.job = None
            if not job.cancel.is_set() and job.generation == self.generation:
                if job.result is None:
                    self._failure()
                else:
                    self._accept(job.result, job.traffic)
                self.due = max(now + .1, job.started + self.interval * (2 ** self.failures))
        if not self.running:
            return
        if now >= self.due:
            job = _Scan(self.reader, self.generation, self.boot, self.previous, self.interval,
                        self.vpn_interfaces if self.visible else None)
            job.start()
            self.job = job
            self.timer.start(40)
            return
        before = len(self.inventory.rows)
        self.inventory.expire(now)
        if len(self.inventory.rows) != before:
            self._publish(self.state.status, self.state.explanation)
        next_tick = min((r.missing_since + RECENT_SECONDS for r in self.inventory.rows
                         if r.missing_since is not None), default=self.due)
        self.timer.start(max(10, int(1000 * (min(next_tick, self.due) - now))))


class ReverseNames(QObject):
    """One user-initiated lookup, with a short, session-only result cache."""
    finished = Signal(str)
    resolved = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self._expired)
        self.cache = OrderedDict()
        self.request = None
        self.target = ''

    def cancel(self):
        self.timeout.stop()
        request, self.request = self.request, None
        if request is not None:
            QHostInfo.abortHostLookup(request)
        self.target = ''

    def clear(self):
        self.cancel()
        self.cache.clear()

    def lookup(self, address):
        self.cancel()
        cached = self.cache.get(address)
        if cached and cached[0] > time.monotonic():
            self.cache.move_to_end(address)
            if cached[1] != 'No reverse name found':
                self.resolved.emit(address, cached[1])
            self.finished.emit(cached[1])
            return
        self.target = address
        try:
            # The receiver/slot overload returns an ID for cancellation.
            request = QHostInfo.lookupHost(address, self, SLOT('_reply(QHostInfo)'))
            if request is None or request < 0:
                raise ValueError
            self.request = request
            self.timeout.start(4500)
        except (TypeError, ValueError, RuntimeError, OSError):
            self.cancel()
            self.finished.emit('Lookup unavailable')

    @Slot(QHostInfo)
    def _reply(self, info):
        if self.request is None or info.lookupId() != self.request:
            return
        self.request = None
        self.timeout.stop()
        host = plain(info.hostName(), 253)
        success = info.error() == QHostInfo.HostInfoError.NoError and bool(host)
        if success:
            # Some resolvers return the numeric input in a different spelling.
            try:
                ip_address(host)
            except ValueError:
                pass
            else:
                success = False
        result = host if success else 'No reverse name found'
        self.cache[self.target] = (time.monotonic() + (180 if success else 30), result)
        if len(self.cache) > 32:
            self.cache.popitem(last=False)
        if success:
            self.resolved.emit(self.target, host)
        self.target = ''
        self.finished.emit(result)

    def _expired(self):
        self.cancel()
        self.finished.emit('Lookup timed out')
