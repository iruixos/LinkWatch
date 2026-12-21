"""Bounded session-only threat matches from existing LinkWatch observations."""
from __future__ import annotations

from collections import OrderedDict, deque
from threading import Event
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .firewall import FirewallError
from .firewall_access import CACHE_READ, execute, inspect
from .jobs import Request
from .threats import (DAY, EXPIRES, FEEDS, Alert, Feed, Finding, assess, blocked_record, cache_matches,
                      canonical, domain, listed, load, related_listeners, socket_draft)


def _boot_time():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _local_cache(entries, session=None):
    # show-cache is a polkit operation in its own right. A background observation
    # must never request interactive authentication, even after a list refresh.
    code, text = execute('resolvectl', CACHE_READ)
    if code and session is not None and session.alive and session.domains:
        code, text = session.cache()
    if code:
        raise FirewallError('Local cache unavailable.')
    return cache_matches(text, frozenset().union(*(feed.entries for feed in entries)), _boot_time())


class ThreatWatch(QObject):
    changed = Signal()
    alert = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.requests = {key: Request(self) for key in FEEDS}
        self.resolver = Request(self)
        self.session = None
        self.lookup_generation = 0
        self.reader = Request(self)
        self.backend = 'auto'
        self.evidence = {}
        self.sequence = None
        self.clock = QTimer(self)
        self.clock.setInterval(60_000)
        self.clock.timeout.connect(self.check)
        self.cancel = Event()
        self.selected = ()
        self.blocked = False
        self.mode = 'off'
        self.feeds = {}
        self.next_check = {}
        self.history = deque(maxlen=100)
        self.seen = OrderedDict()
        self.names = {}
        self.reverse_names = {}
        self.cache_status = ''
        self.report = None
        self.report_until = 0
        self.next_lookup = self.next_notify = 0.
        self.since = time.monotonic()

    def configure(self, settings):
        selected = tuple(key for key in FEEDS if settings.firewall_enabled and getattr(settings, 'threat_' + key))
        self.mode = settings.activity_mode
        if (self.selected, self.blocked, self.backend) != (selected, settings.threat_blocked, settings.firewall_backend):
            self.stop()
            self.cancel = Event()
            self.selected = selected
            self.backend = settings.firewall_backend
            self.blocked = settings.threat_blocked
            self.since = time.monotonic()
            if selected:
                self.clock.start()
                self.check()
        self.changed.emit()

    def stop(self):
        self.cancel.set()
        self.selected = ()
        self.set_session(None)
        self.clock.stop()
        self.feeds.clear()
        self.next_check.clear()
        self.names.clear()
        self.reverse_names.clear()
        self.cache_status = ''
        self.next_lookup = self.next_notify = 0.
        self.report = None
        self.report_until = 0
        self.clear()

    def clear(self):
        self.history.clear()
        self.seen.clear()
        self.evidence.clear()
        self.sequence = None
        self.changed.emit()

    @property
    def busy(self):
        return any(self.requests[key].isActive() for key in self.selected)

    def check(self, force=False):
        now = time.time()
        if self.selected and self.mode != 'off' and self.report_until <= _boot_time() and not self.reader.isActive():
            self.report = None
            cancel, backend = self.cancel, self.backend

            def finish(report, error):
                if not cancel.is_set() and self.report_until <= _boot_time():
                    self.inventory(report)

            self.reader.submit(lambda: inspect(backend), finish)
        for kind in self.selected:
            previous = self.feeds.get(kind)
            if not self.requests[kind].isActive() and (
                    force or self.next_check.get(kind, 0) <= now or previous and previous.updated > now):
                self._fetch(kind, force or bool(previous and previous.note))
        self.changed.emit()

    def _fetch(self, kind, force):
        cancel = self.cancel

        def finish(feed, error):
            if cancel.is_set():
                if kind in self.selected:
                    self.check()
                return
            feed = feed or Feed(kind, frozenset(), 0, 'List unavailable')
            self.feeds[kind] = feed
            if kind.endswith('domains'):
                self.names.clear()
                self.reverse_names.clear()
                self.next_lookup = 0.
            self.next_check[kind] = time.time() + 3600 if feed.note else feed.updated + DAY
            self.changed.emit()

        self.requests[kind].submit(lambda: load(kind, cancel, force), finish)

    def summary(self):
        if not self.selected:
            return 'Alerts are off. Choose lists in Preferences → Firewall.'
        lines = [self.feeds[key].status(time.time()) if key in self.feeds
                 else FEEDS[key][0] + ' · Loading…' for key in self.selected]
        if any(k.endswith('domains') for k in self.selected):
            lines.append(self.cache_status or 'Domain checks use local DNS evidence when available.')
        activity = {'visible': 'Socket checks run while viewing live Network activity.',
                    'off': 'Socket checks are off in Monitoring.',
                    'background': 'Background socket checks follow Network activity.'}[self.mode]
        lines.append(activity + (' Block logs included.' if self.blocked else ' Logged blocks excluded.'))
        return '\n'.join(lines)

    def inventory(self, report):
        # Only a recent live inventory is useful. Never consult saved-only policy as live.
        if self.selected and report and report.status == 'active' and not report.saved and not report.conflict:
            self.report = report
            self.report_until = _boot_time() + 180
        else:
            self.report = None
            self.report_until = _boot_time() + 150 if report else 0
        self.changed.emit()

    def _available(self, suffix):
        now = time.time()
        return tuple(self.feeds[k] for k in self.selected if k.endswith(suffix)
                     and k in self.feeds and self.feeds[k].usable(now))

    @property
    def lists_ready(self):
        return bool(self._available('ips') or self._available('domains'))

    def set_session(self, session):
        if self.session is session:
            return
        self.session = session
        self.lookup_generation += 1
        self.names.clear()
        self.next_lookup = 0.
        self.cache_status = ''
        self.changed.emit()

    def _lookup(self, now, domains):
        if not domains or now < self.next_lookup or self.resolver.isActive():
            return
        self.next_lookup = now + 15
        cancel, session, generation = self.cancel, self.session, self.lookup_generation

        def done(matches, error):
            if (cancel.is_set() or generation != self.lookup_generation or session and not session.alive
                    or any(self.feeds.get(feed.kind) is not feed for feed in domains)):
                return
            self.names = matches or {}
            if error:
                self.cache_status = ('DNS cache unavailable · manual lookups only' if session else
                                     'DNS cache unavailable · use manual lookups or choose Admin to retry')
                self.next_lookup = _boot_time() + 300
            else:
                self.cache_status = 'Local DNS cache available · shared IPs may produce false matches'
            self.changed.emit()

        self.resolver.submit(lambda: _local_cache(domains, session), done)

    def reverse(self, address, name):
        """Only names returned by a lookup that the user requested."""
        try:
            ip = canonical(address.split('%')[0])
        except ValueError:
            return
        if not any(listed(name, feed.entries) for feed in self._available('domains')):
            if self.reverse_names.pop(ip, None):
                self.changed.emit()
            return
        if ip not in self.reverse_names and len(self.reverse_names) >= 64:
            self.reverse_names.pop(next(iter(self.reverse_names)))
        self.reverse_names[ip] = (domain(name), _boot_time() + 180)
        self.changed.emit()

    def _match(self, ip, now, ips, domains):
        sources = [feed.title for feed in ips if ip in feed.entries]
        if domains:
            for mapping, title in ((self.names, 'DNS cache'), (self.reverse_names, 'Manual lookup')):
                entry = mapping.get(ip)
                if entry and entry[1] > now:
                    hits = [feed.title for feed in domains if listed(entry[0], feed.entries)]
                    if hits:
                        return entry[0], ' + '.join(sources + hits) + ' · ' + title
        return (str(ip), ' + '.join(sources)) if sources else None

    def current(self, rows):
        """Project unexpired evidence onto this live inventory, independent of alert history.

        The keys live only as long as the view holds these exact socket objects.
        No new downloads, DNS queries, firewall reads or authentication here.
        """
        if not self.selected or self.mode == 'off':
            return {}, 0
        now = _boot_time()
        ips, domains = self._available('ips'), self._available('domains')
        if not ips and not domains:
            return {}, 0
        report = self.report if now < self.report_until else None
        remaining = min(feed.updated + EXPIRES - time.time() for feed in (*ips, *domains))
        if report:
            remaining = min(remaining, self.report_until - now)
        findings = {}
        peers = {}
        for row in rows:
            sock = row.socket
            if row.stale or row.missing_since is not None or sock.listener or not sock.peer:
                continue
            ip = canonical(sock.peer.ip)
            if ip not in peers:
                peers[ip] = self._match(ip, now, ips, domains)
            match = peers[ip]
            if not match:
                continue
            draft = socket_draft(sock, row.evidence)
            if not draft:
                continue
            assessment = assess(report, draft)
            if assessment == 'Likely block' and not self.blocked:
                continue
            is_domain = match[0] != draft.peer
            if is_domain:
                for mapping in (self.names, self.reverse_names):
                    entry = mapping.get(ip)
                    if entry and entry[1] > now:
                        remaining = min(remaining, entry[1] - now)
            direct = not is_domain or any(ip in feed.entries for feed in ips)
            findings[id(sock)] = Finding(*match, f'{sock.protocol} · {sock.peer}', assessment, is_domain, direct)
        related_listeners(rows, findings)
        return findings, max(.1, remaining)

    def observe(self, sample):
        if not self.selected or self.mode == 'off':
            return
        now = _boot_time()
        ips, domains = self._available('ips'), self._available('domains')
        self._lookup(now, domains)
        if not ips and not domains:
            return
        changed = False
        sequence = sample.generation, sample.boot, sample.namespace
        prior = self.evidence if self.sequence == sequence else {}
        self.evidence, self.sequence = {}, sequence
        for table in sample.tables:
            for sock in table.sockets:
                if not sock.peer or sock.listener:
                    continue
                match = self._match(canonical(sock.peer.ip), now, ips, domains)
                if match:
                    key = sock.identity if sock.has_cookie else None
                    evidence = sock.state_name if sock.state in (2, 3, 12) else prior.get(key, '')
                    if key and evidence:
                        self.evidence[key] = evidence
                    draft = socket_draft(sock, evidence)
                    if draft:
                        changed |= self._add(draft, match, now)
        if changed:
            self.changed.emit()

    def journal(self, record, boot, live_after):
        if not self.selected or not self.blocked:
            return
        draft = blocked_record(record, boot, max(self.since, live_after))
        if draft:
            now = _boot_time()
            ips, domains = self._available('ips'), self._available('domains')
            match = self._match(canonical(draft.peer), now, ips, domains)
            if match and self._add(draft, match, now, logged=True):
                self.changed.emit()

    def _add(self, draft, match, now, logged=False):
        port = draft.local_port if draft.direction == 'in' else draft.peer_port
        key = draft.peer, draft.source, draft.protocol, draft.direction, port, match[0], logged
        if self.seen.get(key, 0) > now:
            return False
        outcome = 'Logged block' if logged else assess(self.report if now < self.report_until else None, draft)
        if outcome == 'Likely block' and not self.blocked:
            return False
        self.seen[key] = now + 300
        self.seen.move_to_end(key)
        if len(self.seen) > 1024:
            self.seen.popitem(last=False)
        self.history.appendleft(Alert(time.time(), draft, *match, outcome))
        if now >= self.next_notify:
            self.next_notify = now + 60
            self.alert.emit()
        return True
