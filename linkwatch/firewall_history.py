"""Private snapshots of a single active firewall view and conservative restore planning.

Files are data, never command lines. Every proposed operation uses scopes and
handles from an authorized live read. Opaque rules must be unchanged.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time

from .core import read_text
from .firewall import (Change, FirewallError, Report, Rule, Scope, Spec, plan, require)

DAY = 86400
MAX_COUNT = 32
MAX_CHANGES = 64
MAX_SIZE = 8 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
NAME = re.compile(r'firewall-(\d{16})-[a-f0-9]{16}\.json')
INVALID = 'The snapshot is unreadable, expired or belongs to a different system.'
ACCESS = 'Cannot secure the snapshot folder. Check its owner, permissions and free space.'
DIFFERENT = 'The firewall manager, view or scopes have changed. No automatic restore is available.'
UNSUPPORTED = 'A view-only rule differs. Use the system firewall tools to restore it first.'


def _machine():
    identity = read_text(Path('/etc/machine-id')) or os.uname().nodename
    return hashlib.sha256(('LinkWatch firewall · ' + identity).encode()).hexdigest()


@dataclass(frozen=True)
class Snapshot:
    name: str
    source: str
    report: Report

    @property
    def created(self):
        return int(NAME.fullmatch(self.name)[1]) / 1e6

    @property
    def title(self):
        return datetime.fromtimestamp(self.created).strftime('%d %b %Y  %H:%M:%S') + '  ·  ' + self.source


def _decode(name, data):
    try:
        doc = json.loads(data)
        require(doc['format'] == 1 and doc['machine'] == _machine(), INVALID)
        source = doc['source']
        require(source in ('Manual', 'Before add', 'Before edit', 'Before delete',
                           'Before policy', 'Before logging', 'Before restore'), INVALID)
        report = doc['report']
        require(report['backend'] in ('ufw', 'firewalld', 'nftables')
                and type(report['view']) is int and report['view'] in range(4)
                and len(report['scopes']) <= 512 and len(report['rules']) <= 5000, INVALID)
        scopes = tuple(Scope(**s) for s in report.pop('scopes'))
        rules = []
        for row in report.pop('rules'):
            scope = Scope(**row.pop('scope'))
            for key in ('spec', 'protected'):
                if row.get(key) is not None:
                    row[key] = Spec(**row[key]).checked()
            rules.append(Rule(scope, **row))
        result = Report(scopes=scopes, rules=tuple(rules), **report)
        require(result.editable and isinstance(result.logging, str), INVALID)
        for scope in (*scopes, *(r.scope for r in rules)):
            require(all(isinstance(x, str) and len(x) <= 256 and (not x or x.isprintable())
                        for x in (scope.kind, scope.name, scope.direction, scope.policy, scope.table, scope.context)), INVALID)
        for rule in rules:
            require(isinstance(rule.detail, str) and len(rule.detail) <= 500 and rule.detail.isprintable()
                    and rule.form in ('', 'port', 'rich') and type(rule.handle) is int, INVALID)
            if rule.spec:
                require(rule.scope in scopes and rule.spec.direction == rule.scope.direction
                        and rule.spec == rule.spec.checked(), INVALID)
        return Snapshot(name, source, result)
    except (AttributeError, TypeError, KeyError, ValueError, RecursionError, OverflowError):
        raise FirewallError(INVALID) from None


class History:
    """One owner, no executable exports, atomic writes, time and size limits."""
    def __init__(self, folder, days=7):
        self.folder = Path(folder)
        self.days = days
        self.memory = {}

    def _files(self):
        if not self.folder.exists():
            return {}
        info = self.folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077, ACCESS)
        files = {}
        for path in self.folder.iterdir():
            if NAME.fullmatch(path.name):
                info = path.lstat()
                if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
                    files[path.name] = info.st_size
        return files

    def prune(self):
        now = time.time()
        try:
            files = self._files()
            size = count = 0
            for name in sorted(files, reverse=True):
                age = now - int(NAME.fullmatch(name)[1]) / 1e6
                if (not self.days or age >= self.days * DAY or count >= MAX_COUNT
                        or size + files[name] > MAX_TOTAL):
                    (self.folder / name).unlink(missing_ok=True)
                else:
                    size += files[name]
                    count += 1
        except OSError:
            raise FirewallError(ACCESS) from None

    def save(self, report, source):
        require(report.editable, 'Only active, editable views can be captured.')
        name = f'firewall-{int(time.time()*1e6):016d}-{secrets.token_hex(8)}.json'
        data = json.dumps(dict(format=1, machine=_machine(), source=source, report=asdict(report)),
                          separators=(',', ':')).encode()
        require(len(data) <= MAX_SIZE, 'This inventory exceeds the 8 MiB snapshot limit.')
        require(_decode(name, data).report == report, INVALID)
        if not self.days:
            self.memory[name] = data
            while len(self.memory) > MAX_COUNT or sum(map(len, self.memory.values())) > MAX_TOTAL:
                del self.memory[next(iter(self.memory))]
            return name
        temporary = None
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._files()
            with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.folder / name)
            temporary = None
            self.prune()
            require(self.read(name).report == report, ACCESS)
        except OSError:
            raise FirewallError(ACCESS) from None
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        return name

    def read(self, name):
        require(bool(NAME.fullmatch(name)), INVALID)
        if not self.days:
            require(name in self.memory, INVALID)
            return _decode(name, self.memory[name])
        require(0 <= time.time() - int(NAME.fullmatch(name)[1]) / 1e6 < self.days * DAY, INVALID)
        try:
            require(name in self._files(), INVALID)
            fd = os.open(self.folder / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                        and not info.st_mode & 0o077 and info.st_size <= MAX_SIZE, INVALID)
                data = stream.read(MAX_SIZE + 1)
                require(len(data) == info.st_size, INVALID)
            return _decode(name, data)
        except OSError:
            raise FirewallError(INVALID) from None

    def records(self, current):
        self.prune()
        names = self._files() if self.days else self.memory
        result, skipped = [], 0
        for name in sorted(names, reverse=True):
            try:
                entry = self.read(name)
            except FirewallError:
                skipped += 1
                continue
            if (entry.report.backend, entry.report.view) == (current.backend, current.view):
                result.append(entry)
        return result, skipped

    def remove(self, name):
        self.read(name)
        if self.days:
            (self.folder / name).unlink()
        else:
            del self.memory[name]


def _key(scope):
    return replace(scope, policy='')


def _group(rule):
    return _key(rule.scope), rule.family


def _match(rule):
    # nft and UFW can change an action in place. firewalld accepts multiple
    # verdicts for the same match and distinguishes simple ports from rich rules.
    if rule.spec is None:
        return ('opaque', rule.detail)
    if rule.scope.kind in ('zone', 'policy'):
        return (rule.form, rule.spec)
    return ('host', replace(rule.spec, action='allow'))


def _groups(report):
    groups = defaultdict(list)
    for row in report.rules:
        groups[_group(row)].append(row)
    return groups


def restore_plans(current, target):
    """Propose an ordered diff. Never flush, recreate a chain, or execute snapshot text."""
    require(current.editable and target.editable and current.backend == target.backend
            and current.view == target.view, DIFFERENT)
    scopes = {_key(s): s for s in current.scopes}
    require(len(scopes) == len(current.scopes) == len(target.scopes)
            and set(scopes) == {_key(s) for s in target.scopes}, DIFFERENT)
    live, desired = _groups(current), _groups(target)
    add, edit, remove, settings = [], [], [], []
    for group in dict.fromkeys((*live, *desired)):
        before, after = live[group], desired[group]
        if [(r.spec, r.form, r.detail if not r.spec else '') for r in before] == [
                (r.spec, r.form, r.detail if not r.spec else '') for r in after]:
            continue
        require(Counter(r.detail for r in before if not r.spec)
                == Counter(r.detail for r in after if not r.spec), UNSUPPORTED)
        scope = scopes.get(group[0])
        require(scope is not None, UNSUPPORTED)
        old, new = {_match(r): r for r in before}, {_match(r): r for r in after}
        require(len(old) == len(before) and len(new) == len(after),
                'Duplicate matches make an exact restore ambiguous. Review them with the system tools.')
        kept = [key for key in old if key in new]
        prefix, anchors = [], {}
        if current.backend != 'firewalld' and kept:
            require([key for key in new if key in old] == kept,
                    'Restoring would reorder existing rules. Use the system tools.')
            order = list(new)
            prefix = order[:order.index(kept[0])]
            anchor = None
            for key in reversed(order[len(prefix):]):
                if key in old:
                    anchor = old[key]
                elif anchor:
                    anchors[key] = anchor
        for key in reversed(prefix):
            add.append(Change('Add', scope, new[key].spec, prepend=True))
        for key, wanted in new.items():
            if key in prefix:
                continue
            if key not in old:
                add.append(Change('Add', scope, wanted.spec, simple_port=wanted.form == 'port',
                                  anchor=anchors.get(key)))
            elif old[key].spec != wanted.spec:
                edit.append(Change('Edit', scope, wanted.spec, old[key]))
        for key, existing in old.items():
            if key not in new:
                remove.append(Change('Delete', scope, original=existing))
    for desired_scope in target.scopes:
        existing = scopes[_key(desired_scope)]
        if existing.policy != desired_scope.policy:
            settings.append(Change('Policy', existing, value=desired_scope.policy))
    if current.logging != target.logging:
        settings.insert(0, Change('Logging', current.scopes[0], value=target.logging))
    changes = (*add, *edit, *remove, *settings)
    require(len(changes) <= MAX_CHANGES, 'More than 64 changes. Restore this large inventory with the system manager.')
    return tuple(plan(current, change) for change in changes)
