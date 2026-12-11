"""Read cumulative IP byte counts from the optional native counter."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
import subprocess
import time

from .core import valid_iface


HELPER = Path('/usr/local/libexec/iruixos-linkwatch/traffic-counter')
HELPER_MISSING = 'Local and Internet rates need the optional traffic helper.'
HELPER_DENIED = 'Traffic helper access denied.'
HELPER_CAPTURE_DENIED = 'Traffic helper needs capture access.'
HELPER_SETUP_STATUSES = (HELPER_MISSING, HELPER_DENIED, HELPER_CAPTURE_DENIED)
WAITING = 'Waiting for a complete local/internet traffic interval…'
SECOND = 1_000_000_000


@dataclass(frozen=True)
class TrafficReading:
    local: tuple[float, float] | None = None
    internet: tuple[float, float] | None = None
    status: str = ''


@dataclass(frozen=True)
class _Counters:
    stamp: int
    local_rx: int
    local_tx: int
    internet_rx: int
    internet_tx: int
    drops: int
    revision: int

    @classmethod
    def from_line(cls, line: bytes) -> _Counters:
        fields = line.split()
        if len(fields) != 7 or any(len(field) > 20 or not field.isdigit() for field in fields):
            raise ValueError('Invalid counter record')
        return cls(*(int(field) for field in fields))

    def rate_since(self, old: _Counters, interval: int) -> TrafficReading:
        elapsed = (self.stamp - old.stamp) / SECOND
        if not 0 < elapsed <= max(3, interval * 1.5 + 0.5):
            return TrafficReading(status=WAITING)
        if self.revision != old.revision:
            return TrafficReading(status='Local subnets changed. Waiting for a new interval…')
        if self.drops != old.drops:
            return TrafficReading(status='Capture dropped packets during this interval.')
        delta = (self.local_rx - old.local_rx, self.local_tx - old.local_tx,
                 self.internet_rx - old.internet_rx, self.internet_tx - old.internet_tx)
        if min(delta) < 0:
            return TrafficReading(status=WAITING)
        rx, tx, wan_rx, wan_tx = (v * 8 / elapsed / 1_000_000 for v in delta)
        return TrafficReading((rx, tx), (wan_rx, wan_tx))


class TrafficClassifier:
    """One nonblocking counter pipe per monitored adapter, with automatic retry."""

    def __init__(self, helper: Path | None = None):
        self.helper = HELPER if helper is None else Path(helper)
        self.interface = ''
        self.process: subprocess.Popen | None = None
        self.buffer = b''
        self.latest: _Counters | None = None
        self.previous: _Counters | None = None
        self.started = self.retry_at = 0
        self.status = WAITING

    def start(self, interface: str) -> None:
        self.stop()
        if not valid_iface(interface):
            self.status = 'Waiting for a monitored adapter.'
            return
        self.interface = interface
        self._launch(time.monotonic_ns())

    def stop(self) -> None:
        self._close()
        self.interface = ''
        self.retry_at = 0
        self.status = WAITING

    def _close(self) -> None:
        proc = self.process
        self.process = None
        if proc:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=0.15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdout.close()
        self.buffer = b''
        self.latest = None
        self.previous = None

    def _fail(self, status: str, now: int) -> None:
        self._close()
        self.retry_at = now + 10 * SECOND
        self.status = status

    def _launch(self, now: int) -> None:
        try:
            self.process = subprocess.Popen(
                [str(self.helper), self.interface], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
            )
            os.set_blocking(self.process.stdout.fileno(), False)
        except FileNotFoundError:
            self._fail(HELPER_MISSING, now)
        except PermissionError:
            self._fail(HELPER_DENIED, now)
        except OSError:
            self._fail('Traffic helper unavailable. Retrying…', now)
        else:
            self.started = now
            self.status = WAITING

    def drain(self) -> None:
        """Consume heartbeats even when the dashboard's sample interval is 60 s."""
        now = time.monotonic_ns()
        if self.process is None and self.interface and now >= self.retry_at:
            self._launch(now)
        proc = self.process
        if not proc:
            return
        code = proc.poll()
        if code is not None:
            reason = {
                20: 'Waiting for the monitored interface.',
                21: HELPER_CAPTURE_DENIED,
                22: 'Linux packet accounting is unavailable. Retrying…',
                23: 'Traffic counters interrupted. Retrying…',
            }.get(code, 'Traffic helper stopped. Retrying…')
            self._fail(reason, now)
            return

        try:
            data = os.read(proc.stdout.fileno(), 65536)
        except BlockingIOError:
            data = b''
        except OSError:
            self._fail('Traffic counters interrupted. Retrying…', now)
            return

        now = time.monotonic_ns()

        lines = (self.buffer + data).split(b'\n')
        self.buffer = lines.pop()
        if len(self.buffer) > 160:
            self._fail('Invalid traffic counter record. Retrying…', now)
            return
        try:
            for line in lines:
                current = _Counters.from_line(line)
                if current.stamp > now or (self.latest and current.stamp <= self.latest.stamp):
                    raise ValueError('Invalid counter timestamp')
                if self.previous is None:
                    self.previous = current
                self.latest = current
        except ValueError:
            self._fail('Invalid traffic counter record. Retrying…', now)
            return
        if now - (self.latest.stamp if self.latest else self.started) > 3 * SECOND:
            self._fail('Traffic counters stopped updating. Retrying…', now)

    def sample(self, interval: int) -> TrafficReading:
        self.drain()
        if not self.process:
            return TrafficReading(status=self.status)
        old = self.previous
        self.previous = self.latest
        if self.latest is None or self.latest is old:
            return TrafficReading(status=WAITING)
        return self.latest.rate_since(old, interval)
