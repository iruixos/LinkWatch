"""One background owner for session totals and optional private usage history."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import date
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import threading
import time

from .activity import plain
from .usage import DAY, Interval, split_days, split_hours

RETENTION = 90
MAX_APPS = 4096
PAGE_SIZE = 50
QUEUE_SIZE = 48
BATCH_SIZE = 8


@dataclass(frozen=True, slots=True)
class Total:
    key: str
    label: str
    rx: int
    tx: int
    seconds: float
    partial: bool
    estimated: bool


@dataclass(frozen=True, slots=True)
class Query:
    start: date
    end: date
    adapter: str
    save_adapter: bool
    save_apps: bool
    page: int = 0
    # No scope means the chart is collapsed. A live selection uses the
    # executable digest, a Usage row the ledger-specific key. Never a path.
    scope: str = ''
    key: str = ''
    executable: str = ''


@dataclass(frozen=True, slots=True)
class History:
    key: str
    total: Total | None
    # A missing observation differs from a measured interval with zero bytes.
    buckets: tuple[Total | None, ...]

    @property
    def incomplete(self):
        """Earlier releases recorded daily totals without their hourly split."""
        if self.total is None:
            return False
        items = [item for item in self.buckets if item is not None]
        return (sum(item.rx for item in items) != self.total.rx or
                sum(item.tx for item in items) != self.total.tx or
                abs(sum(item.seconds for item in items) - self.total.seconds) > .000001)


@dataclass(frozen=True, slots=True)
class Report:
    query: Query
    adapter: Total | None = None
    apps: Total | None = None
    loopback: Total | None = None
    details: tuple[Total, ...] = ()
    more: bool = False
    warning: str = ''
    history: History | None = None


def _private_file(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError
    if info.st_mode & 0o077:
        path.parent.chmod(0o700)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise PermissionError
        if info.st_mode & 0o077:
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def local_zone():
    # Keep the zone used for each local day. Never store an arbitrary TZ path.
    tz = os.environ.get('TZ', '').lstrip(':')
    if not tz:
        try:
            tz = os.readlink('/etc/localtime')
        except OSError:
            return 'local/' + '/'.join(time.tzname)
    tz = tz.split('zoneinfo/')[-1]
    return 'local' if tz.startswith('/') else tz[:80]


_SCHEMA = (
    'CREATE TABLE IF NOT EXISTS config (name TEXT PRIMARY KEY, value BLOB NOT NULL)',
    '''CREATE TABLE IF NOT EXISTS watermark (
         session TEXT PRIMARY KEY, seq INTEGER NOT NULL, day TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS daily (
         scope TEXT NOT NULL, id TEXT NOT NULL, label TEXT NOT NULL,
         day TEXT NOT NULL, zone TEXT NOT NULL, first REAL NOT NULL, last REAL NOT NULL,
         rx INTEGER NOT NULL, tx INTEGER NOT NULL, usec INTEGER NOT NULL,
         partial INTEGER NOT NULL, estimated INTEGER NOT NULL,
         PRIMARY KEY(scope, id, day, zone)) WITHOUT ROWID''',
    'CREATE INDEX IF NOT EXISTS by_day ON daily(day,scope)',
)

# Keep the daily schema and version readable by older clients. Their clear and
# retention operations must remove associated hourly records too.
_HISTORY_SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS hourly (
         scope TEXT NOT NULL, id TEXT NOT NULL, day TEXT NOT NULL, zone TEXT NOT NULL,
         hour INTEGER NOT NULL, first REAL NOT NULL, last REAL NOT NULL,
         rx INTEGER NOT NULL, tx INTEGER NOT NULL, usec INTEGER NOT NULL,
         partial INTEGER NOT NULL, estimated INTEGER NOT NULL,
         PRIMARY KEY(scope, id, day, zone, hour)) WITHOUT ROWID''',
    '''CREATE TRIGGER IF NOT EXISTS prune_hours AFTER DELETE ON daily BEGIN
         DELETE FROM hourly WHERE scope=OLD.scope AND id=OLD.id AND day=OLD.day AND zone=OLD.zone;
       END''',
)

_ACCUMULATE = '''first=min(first,excluded.first), last=max(last,excluded.last),
    rx=rx+excluded.rx, tx=tx+excluded.tx, usec=usec+excluded.usec,
    partial=max(partial,excluded.partial,abs(last-excluded.first)>1),
    estimated=max(estimated,excluded.estimated)'''

_UPSERT = '''INSERT INTO daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(scope,id,day,zone) DO UPDATE SET label=excluded.label, ''' + _ACCUMULATE
_HOUR = '''INSERT INTO hourly VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(scope,id,day,zone,hour) DO UPDATE SET ''' + _ACCUMULATE

_COLUMNS = '''id, max(label), sum(rx), sum(tx), sum(usec),
    max(max(partial), count(DISTINCT zone)>1, max(last)-min(first)>sum(usec)/1e6+1),
    max(estimated)'''


def _total(row):
    if row is None:
        return None
    # A damaged or manually edited ledger must fail here on the worker,
    # never inside the dashboard's formatting or rendering callbacks.
    key, label, rx, tx, usec, partial, estimated = row
    if (not isinstance(key, str) or len(key) > 32 or not isinstance(label, str)
            or any(type(n) is not int or n < 0 for n in (rx, tx, usec, partial, estimated))):
        raise ValueError('Invalid usage record')
    return Total(key, plain(label), rx, tx, usec / 1e6, bool(partial), bool(estimated))


class Ledger:
    """Called only on the usage thread. An absent path means memory only."""
    def __init__(self, path: Path | None = None, *, today=None):
        if path is not None:
            _private_file(path)
        self.db = db = sqlite3.connect(path if path is not None else ':memory:', timeout=.15)
        self.pruned = None
        try:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA secure_delete=ON')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version not in (0, 1):
                raise ValueError('Unrecognized usage database')
            with db:
                if version == 0:
                    db.execute('BEGIN IMMEDIATE')
                    for statement in _SCHEMA:
                        db.execute(statement)
                    db.execute('INSERT INTO config VALUES(?,?)', ('key', secrets.token_bytes(32)))
                    db.execute('PRAGMA user_version=1')
                for statement in _HISTORY_SCHEMA:
                    db.execute(statement)
                self.key = db.execute("SELECT value FROM config WHERE name='key'").fetchone()[0]
                if not isinstance(self.key, bytes) or len(self.key) != 32:
                    raise ValueError('Invalid usage database')
            self.prune(today or date.today())
        except Exception:
            db.close()
            raise

    def close(self):
        self.db.close()

    def digest(self, identity):
        return hashlib.blake2b(identity.encode(), key=self.key, digest_size=16).hexdigest()

    def prune(self, today):
        if self.pruned == today:
            return
        before = (today - (RETENTION - 1) * DAY).isoformat()
        with self.db:
            self.db.execute('DELETE FROM daily WHERE day < ?', (before,))
            self.db.execute('DELETE FROM watermark WHERE day < ?', (before,))
        self.known = {r[0] for r in self.db.execute(
            "SELECT DISTINCT id FROM daily WHERE scope='apps' AND id != ''")}
        self.pruned = today

    def clear(self):
        with self.db:
            self.db.execute('DELETE FROM daily')
            self.db.execute('DELETE FROM hourly')
            self.db.execute('DELETE FROM watermark')
        self.known.clear()

    def write(self, session, batch, *, today=None, zone=None):
        """One FIFO producer. Commit its high-water mark with the data."""
        today = today or date.today()
        self.prune(today)
        label = local_zone() if zone is None else str(zone)
        added = set()
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            mark = self.db.execute('SELECT seq FROM watermark WHERE session=?', (session,)).fetchone()
            high = mark[0] if mark else -1
            for seq, block in batch:
                if seq <= high:
                    continue
                for day, part, estimated in split_days(block, zone):
                    if today - (RETENTION - 1) * DAY <= day <= today:
                        self._add(day.isoformat(), label, part, estimated, added)
                        for hour, fragment, split in split_hours(part, zone):
                            self._add(day.isoformat(), label, fragment, estimated or split, added, hour)
                high = seq
            self.db.execute('INSERT OR REPLACE INTO watermark VALUES(?,?,?)',
                            (session, high, today.isoformat()))
        self.known.update(added)

    def _add(self, day, zone, part, estimated, added, hour=None):
        statement = _UPSERT if hour is None else _HOUR

        def row(key, name, rx, tx, partial):
            prefix = (name, day, zone) if hour is None else (day, zone, hour)
            return (part.scope, key, *prefix, part.start, part.end, rx, tx,
                    round(part.elapsed * 1e6), partial, estimated)

        if part.scope == 'adapter':
            item, = part.credits
            self.db.execute(statement, row(self.digest(item.identity), '', item.rx, item.tx, part.partial))
            return
        # The empty key holds coverage ONCE for this entire observation,
        # regardless of socket count. Loopback has its own total only.
        rx = tx = 0
        rows = []
        partial = part.partial
        for item in part.credits:
            rx += item.rx
            tx += item.tx
            if part.scope == 'apps':
                key = self.digest(item.identity)
                if key not in self.known and key not in added:
                    if len(self.known) + len(added) >= MAX_APPS:
                        partial = True
                        continue
                    added.add(key)
                rows.append(row(key, item.label, item.rx, item.tx, part.partial))
        rows.append(row('', '', rx, tx, partial))
        self.db.executemany(statement, rows)

    def total(self, q, scope):
        key = self.digest(q.adapter) if scope == 'adapter' else ''
        return _total(self.db.execute(f'''SELECT {_COLUMNS} FROM daily
            WHERE scope=? AND id=? AND day>=? AND day<? GROUP BY id''',
            (scope, key, q.start.isoformat(), q.end.isoformat())).fetchone())

    def applications(self, q):
        result = self.db.execute(f'''SELECT {_COLUMNS} FROM daily
            WHERE scope='apps' AND day>=? AND day<? AND id!='' GROUP BY id
            ORDER BY sum(rx)+sum(tx) DESC, id LIMIT ? OFFSET ?''',
            (q.start.isoformat(), q.end.isoformat(), PAGE_SIZE + 1, q.page * PAGE_SIZE))
        return tuple(_total(row) for row in result)

    def history(self, q):
        """One stable source, independent of sort order, page and duplicate labels."""
        if q.scope == 'adapter':
            key = self.digest(q.adapter)
        elif q.scope == 'apps':
            key = self.digest(q.executable) if q.executable else q.key
        elif q.scope == 'loopback':
            key = ''
        else:
            raise ValueError('Invalid history source')
        days = (q.end - q.start).days
        if not 1 <= days <= RETENTION:
            raise ValueError('Invalid history period')
        params = (q.scope, key, q.start.isoformat(), q.end.isoformat())
        where = 'WHERE scope=? AND id=? AND day>=? AND day<?'
        total = _total(self.db.execute(
            f'SELECT {_COLUMNS} FROM daily {where} GROUP BY id', params).fetchone())
        buckets = [None] * (24 if days == 1 else days)
        if total is not None:
            if days == 1:
                # Names live only in the daily table.
                rows = self.db.execute(f'''SELECT hour, {_COLUMNS}
                    FROM (SELECT *, '' AS label FROM hourly {where}) GROUP BY hour''', params)
            else:
                rows = self.db.execute(f'SELECT day, {_COLUMNS} FROM daily {where} GROUP BY day', params)
            for stamp, *row in rows:
                i = stamp if days == 1 else (date.fromisoformat(stamp) - q.start).days
                if type(i) is not int or not 0 <= i < len(buckets):
                    raise ValueError('Invalid history interval')
                buckets[i] = _total(row)
        return History(key, total, tuple(buckets))


class UsageWorker(threading.Thread):
    """Bounded FIFO writes, one latest query and one replaceable reply.

    The UI never opens SQLite. Recording always feeds session totals. Enabling
    persistence only duplicates *future* intervals into the private ledger.
    """
    def __init__(self, path: Path):
        super().__init__(name='linkwatch-usage', daemon=True)
        self.path = path
        self._condition = threading.Condition()
        self._session = secrets.token_hex(16)
        self._seq = 0
        self._pending = deque()
        self._query = self._reply = None
        self._revision = 0
        self._clear = self._closing = False
        self._memory = self._disk = None
        self._lost = self._failed_clear = False
        self._clear_id = 0
        self._cleared = None
        self._last = {}

    def _wake(self):
        if self.ident is None:
            try:
                self.start()
            except RuntimeError:
                self._lost = True
                if self._clear:
                    self._clear = False
                    self._cleared = False
                if self._query is not None:
                    self._reply = Report(self._query, warning='Usage is unavailable. Try again later.')
                    self._query = None
                return
        self._condition.notify()

    def submit(self, block: Interval, save: bool):
        with self._condition:
            if self._closing:
                return
            if len(self._pending) >= QUEUE_SIZE:
                self._lost = True
                return
            self._seq += 1
            self._pending.append((self._seq, block, save))
            self._wake()

    def request(self, query: Query | None):
        with self._condition:
            if self._closing:
                return
            self._revision += 1
            self._reply = None
            self._query = query
            if query is not None:
                self._wake()

    def take(self):
        with self._condition:
            reply, self._reply = self._reply, None
            return reply

    def clear(self):
        with self._condition:
            if self._closing:
                return
            self._revision += 1
            self._pending.clear()
            self._reply = self._query = None
            self._clear = True
            self._clear_id += 1
            self._cleared = None
            self._lost = False
            self._wake()

    def take_clear_result(self):
        with self._condition:
            value, self._cleared = self._cleared, None
            return value

    def shutdown(self):
        with self._condition:
            self._closing = True
            self._query = self._reply = None
            self._condition.notify()
        if self.ident is not None:
            self.join(.6)

    def _ledger(self, saved):
        if not saved:
            if self._memory is None:
                self._memory = Ledger()
            return self._memory
        if self._disk is None:
            self._disk = Ledger(self.path)
        return self._disk

    def _work(self):
        with self._condition:
            self._condition.wait_for(lambda: self._clear or self._pending
                                     or self._query is not None or self._closing)
            if self._clear:
                self._clear = False
                return 'clear', self._clear_id
            if self._pending:
                return 'write', [self._pending.popleft()
                                 for _ in range(min(BATCH_SIZE, len(self._pending)))]
            if self._query is not None:
                query, self._query = self._query, None
                return 'read', (self._revision, query)
            return 'stop', None

    def _record(self, batch):
        zone = local_zone()
        memory, disk = [], []
        for seq, block, save in batch:
            # The first interval to straddle a zone change is ambiguous.
            # Do not move its bytes to an arbitrary local date.
            last_zone = self._last.get(block.scope)
            self._last[block.scope] = zone
            if last_zone is not None and last_zone != zone:
                self._lost = True
                continue
            memory.append((seq, block))
            if save:
                disk.append((seq, block))
        if memory:
            self._ledger(False).write(self._session, memory)
        if disk:
            self._ledger(True).write(self._session, disk)

    def _read(self, q):
        adapter = apps = loopback = history = None
        details = ()
        warnings = []
        try:
            ledger = self._ledger(q.save_adapter)
            ledger.prune(date.today())
            adapter = ledger.total(q, 'adapter')
        except Exception:
            warnings.append('Adapter totals unavailable.')
        try:
            ledger = self._ledger(q.save_apps)
            ledger.prune(date.today())
            apps = ledger.total(q, 'apps')
            loopback = ledger.total(q, 'loopback')
            details = ledger.applications(q)
        except Exception:
            warnings.append('Application totals unavailable.')
        if q.scope:
            try:
                history = self._ledger(q.save_adapter if q.scope == 'adapter' else q.save_apps).history(q)
            except Exception:
                warnings.append('Usage history unavailable.')
        if self._failed_clear:
            warnings.append('Could not clear saved usage. Check disk access and try again.')
        if self._lost:
            warnings.append('Some usage could not be recorded. Coverage is partial.')
        return Report(q, adapter, apps, loopback, details[:PAGE_SIZE],
                      len(details) > PAGE_SIZE, ' '.join(warnings), history)

    def run(self):
        try:
            while True:
                kind, data = self._work()
                if kind == 'stop':
                    return
                try:
                    if kind == 'clear':
                        self._last.clear()
                        self._failed_clear = True
                        if self._memory is not None:
                            self._memory.clear()
                        if self._disk is not None or self.path.exists():
                            self._ledger(True).clear()
                        self._failed_clear = False
                    elif kind == 'write':
                        self._record(data)
                    else:
                        rev, query = data
                        report = self._read(query)
                        with self._condition:
                            if rev == self._revision and not self._closing:
                                self._reply = report
                except Exception:
                    # Drop a failed batch. Never send paths or app names to
                    # the journal, fatal hook or updater.
                    self._lost = True
                finally:
                    if kind == 'clear':
                        with self._condition:
                            if self._clear_id == data:
                                self._cleared = not self._failed_clear
        finally:
            for ledger in (self._disk, self._memory):
                if ledger is not None:
                    ledger.close()
