"""Bounded session-only threat matches from existing LinkWatch observations."""
from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
from threading import Event
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .firewall import FirewallError
from .firewall_access import CACHE_READ, execute, inspect
from .jobs import Request
from .threats import (DAY, EXPIRES, FEEDS, Alert, Feed, Finding, RuleCoverage, assess, blocked_record, cache_matches,
                      canonical, domain, forget_cache, listed, load, related_listeners, socket_draft)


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


@dataclass(frozen=True)
class _Match:
    indicator: str
    source: str
    rating: str
    direct: bool = False
    expires: float | None = None


def _combine(peer, app):
    if not (peer and app):
        return peer or app
    rating = peer.rating if peer.rating == app.rating else 'conflict'
    return _Match(peer.indicator, f'{peer.source} · App {app.indicator} ({app.source})',
                  rating, peer.direct, peer.expires)


class ThreatWatch(QObject):
    changed = Signal()
    history_changed = Signal()
    alert = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.requests = {key: Request(self) for key in FEEDS}
        self.custom = {}
        self.trusted = frozenset()
        self.cleanup_note = ''
        self.waiting = {}
        self.firewall = False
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
        custom = {item.key: item for item in settings.custom_lists}
        selected = tuple(key for key in FEEDS if getattr(settings, 'threat_' + key))
        selected += tuple(key for key, item in custom.items() if item.enabled)
        trusted = frozenset(settings.trusted_feeds) | {k for k, v in custom.items() if v.trusted}
        self.mode = settings.activity_mode
        if self.mode == 'off' and not settings.firewall_enabled:
            selected = ()
        blocked = settings.threat_blocked and settings.firewall_enabled
        if ((self.selected, self.blocked, self.backend, self.firewall, self.custom, self.trusted) !=
                (selected, blocked, settings.firewall_backend, settings.firewall_enabled, custom, trusted)):
            self.stop()
            self.cleanup_note = ''
            for key in self.custom.keys() - custom.keys():
                try:
                    forget_cache(self.custom[key])
                except OSError:
                    self.cleanup_note = 'A removed list could not be cleared from the local cache.'
            self.cancel = Event()
            self.selected = selected
            self.custom = custom
            self.trusted = trusted
            self.firewall = settings.firewall_enabled
            self.backend = settings.firewall_backend
            self.blocked = blocked
            self.since = time.monotonic()
            for key in selected:
                if key not in self.requests:
                    self.requests[key] = Request(self)
            for key in tuple(self.requests):
                if key not in FEEDS and key not in selected and not self.requests[key].isActive():
                    self.requests.pop(key).deleteLater()
            if selected:
                self.clock.start()
                self.check()
        self.changed.emit()

    def stop(self):
        self.cancel.set()
        self.waiting.clear()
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
        return bool(self.waiting) or any(self.requests[key].isActive() for key in self.selected)

    def check(self, force=False, *, only=None):
        now = time.time()
        if (self.firewall and self.selected and self.mode != 'off'
                and self.report_until <= _boot_time() and not self.reader.isActive()):
            self.report = None
            cancel, backend = self.cancel, self.backend

            def finish(report, error):
                if not cancel.is_set() and self.report_until <= _boot_time():
                    self.inventory(report)

            self.reader.submit(lambda: inspect(backend), finish)
        if isinstance(only, str):
            only = {only}
        for kind in self.selected:
            if only is not None and kind not in only:
                continue
            previous = self.feeds.get(kind)
            if not self.requests[kind].isActive() and (
                    force or self.next_check.get(kind, 0) <= now or previous and previous.updated > now):
                self.waiting[kind] = force or self.waiting.get(kind, False) or bool(previous and previous.note)
        self._start_pending()
        self.changed.emit()

    def _start_pending(self):
        available = 4 - sum(job.isActive() for job in self.requests.values())
        for kind in tuple(self.waiting)[:max(0, available)]:
            self._fetch(kind, self.waiting.pop(kind))

    def _fetch(self, kind, force):
        cancel, source = self.cancel, self.custom.get(kind)

        def finish(feed, error):
            if cancel.is_set():
                if kind not in FEEDS and kind not in self.selected:
                    self.requests.pop(kind).deleteLater()
                self.check()
                return
            feed = feed or Feed(kind, frozenset(), 0, 'List unavailable', source.name if source else '')
            self.feeds[kind] = feed
            if kind.endswith('domains'):
                self.names.clear()
                self.reverse_names.clear()
                self.next_lookup = 0.
            self.next_check[kind] = (float('inf') if feed.local else
                                     time.time() + 3600 if feed.note else feed.updated + DAY)
            self._start_pending()
            self.changed.emit()

        self.requests[kind].submit(lambda: load(kind, cancel, force, source=source) if source else
                                   load(kind, cancel, force), finish)

    def status(self, key):
        if key not in self.selected:
            return 'Off'
        if key in self.waiting or self.requests.get(key) and self.requests[key].isActive():
            return 'Refreshing…'
        feed = self.feeds.get(key)
        return feed.status(time.time()).removeprefix(feed.title + ' · ') if feed else 'Loading…'

    def summary(self):
        if not self.selected:
            return self.cleanup_note or 'Alerts are off. Choose lists in Preferences → Lists.'
        lines = []
        for key in self.selected[:4]:
            title = FEEDS[key][0] if key in FEEDS else self.custom[key].name
            lines.append(title + (' · Trusted' if key in self.trusted else '') + ' · ' + self.status(key))
        if len(self.selected) > 4:
            lines.append(f'{len(self.selected)-4} more enabled. Open Lists to see all sources.')
        if self.cleanup_note:
            lines.append(self.cleanup_note)
        if any(k.endswith('domains') for k in self.selected):
            lines.append(self.cache_status or 'Domain checks use local DNS evidence when available.')
        activity = {'visible': 'Socket checks run while viewing live Network activity.',
                    'off': 'Socket checks are off in Monitoring.',
                    'background': 'Background socket checks follow Network activity.'}[self.mode]
        lines.append(activity + (' Block logs included.' if self.blocked else ' Logged blocks excluded.'))
        return '\n'.join(lines)

    @property
    def report(self):
        return self._report

    @report.setter
    def report(self, report):
        self._report = report
        self._coverage = None

    def _assessment(self, draft, now):
        report = self.report if now < self.report_until else None
        if report and draft.direction and self._coverage is None:
            self._coverage = RuleCoverage(report)
        return assess(report, draft, self._coverage)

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
        return bool(self._available('ips') or self._available('domains') or self._available('apps'))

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
                self.cache_status = ('DNS cache unavailable · manual lookups only' if session or not self.firewall else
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
        self.reverse_names[ip] = [(domain(name, host=True), _boot_time() + 180)]
        self.changed.emit()

    def _match(self, ip, now, ips, domains):
        hits = [feed for feed in ips if feed.contains_ip(ip)]
        direct = bool(hits)
        sources = [self._title(feed) for feed in hits]
        chosen, watched_name, expires = str(ip), False, None
        if domains:
            for mapping, title in ((self.names, 'DNS cache'), (self.reverse_names, 'Manual lookup')):
                for name, expiry in mapping.get(ip, ()):
                    if expiry <= now:
                        continue
                    matched = [feed for feed in domains if listed(name, feed.entries)]
                    if not matched:
                        continue
                    hits.extend(matched)
                    watched = any(f.kind not in self.trusted for f in matched)
                    if expires is None or watched and not watched_name:
                        chosen, watched_name = name, watched
                    expires = min(expires, expiry) if expires is not None else expiry
                    sources.extend(self._title(feed) + ' · ' + title for feed in matched)
        if hits:
            return _Match(chosen, ' + '.join(dict.fromkeys(sources)), self._rating(hits), direct, expires)
        return None

    def _title(self, feed):
        return feed.title + (' (Trusted)' if feed.kind in self.trusted else '')

    def _rating(self, hits):
        trusted = sum(feed.kind in self.trusted for feed in hits)
        return 'trusted' if trusted == len(hits) else 'conflict' if trusted else 'watch'

    def _app_match(self, sock, apps, cache):
        # Inspect all visible owners. A trusted co-owner cannot hide a warning.
        result = None
        for owner in sock.owners:
            name = owner.name.casefold()
            if name not in cache:
                hits = [feed for feed in apps if any(part in name for part in feed.entries)]
                cache[name] = _Match(owner.name, ' + '.join(self._title(f) for f in hits),
                                     self._rating(hits)) if hits else None
            result = _combine(result, cache[name])
        return result

    def current(self, rows):
        """Project unexpired evidence onto live rows, independently of alert history."""
        if not self.selected or self.mode == 'off':
            return {}, 0
        now = _boot_time()
        ips, domains, apps = self._available('ips'), self._available('domains'), self._available('apps')
        if not (ips or domains or apps):
            return {}, 0
        report = self.report if now < self.report_until else None
        remaining = min((feed.updated + EXPIRES - time.time() for feed in (*ips, *domains) if not feed.local),
                        default=60.)
        if report:
            remaining = min(remaining, self.report_until - now)
        findings, peers, owners = {}, {}, {}
        for row in rows:
            sock = row.socket
            if row.stale or row.missing_since is not None:
                continue
            app = self._app_match(sock, apps, owners) if apps else None
            if sock.listener or not sock.peer:
                if app:
                    findings[id(sock)] = Finding(app.indicator, app.source, f'{sock.protocol} · {sock.local}',
                                                 'Local bind', False, False, application=True, rating=app.rating)
                continue
            ip = canonical(sock.peer.ip)
            if ip not in peers:
                peers[ip] = self._match(ip, now, ips, domains)
            match = _combine(peers[ip], app)
            if not match:
                continue
            draft = socket_draft(sock, row.evidence)
            if not draft:
                continue
            assessment = self._assessment(draft, now)
            if assessment == 'Likely block' and not self.blocked:
                continue
            if match.expires is not None:
                remaining = min(remaining, match.expires - now)
            findings[id(sock)] = Finding(match.indicator, match.source, f'{sock.protocol} · {sock.peer}',
                                         assessment, match.expires is not None, match.direct,
                                         application=not peers[ip], rating=match.rating)
        related_listeners(rows, findings)
        return findings, max(.1, remaining)

    def observe(self, sample):
        if not self.selected or self.mode == 'off':
            return
        now = _boot_time()
        ips, domains, apps = self._available('ips'), self._available('domains'), self._available('apps')
        self._lookup(now, domains)
        if not (ips or domains or apps):
            return
        changed = False
        peers, owners = {}, {}
        sequence = sample.generation, sample.boot, sample.namespace
        prior = self.evidence if self.sequence == sequence else {}
        self.evidence, self.sequence = {}, sequence
        for table in sample.tables:
            for sock in table.sockets:
                if not sock.peer or sock.listener:
                    continue
                ip = canonical(sock.peer.ip)
                if ip not in peers:
                    peers[ip] = self._match(ip, now, ips, domains)
                app = self._app_match(sock, apps, owners) if apps else None
                match = _combine(peers[ip], app)
                if match and match.rating != 'trusted':
                    key = sock.identity if sock.has_cookie else None
                    evidence = sock.state_name if sock.state in (2, 3, 12) else prior.get(key, '')
                    if key and evidence:
                        self.evidence[key] = evidence
                    draft = socket_draft(sock, evidence)
                    if draft:
                        changed |= self._add(draft, match, now)
        if changed:
            self.history_changed.emit()

    def journal(self, record, boot, live_after):
        if not self.selected or not self.blocked:
            return
        draft = blocked_record(record, boot, max(self.since, live_after))
        if draft:
            now = _boot_time()
            ips, domains = self._available('ips'), self._available('domains')
            match = self._match(canonical(draft.peer), now, ips, domains)
            if match and self._add(draft, match, now, logged=True):
                self.history_changed.emit()

    def _add(self, draft, match, now, logged=False):
        port = draft.local_port if draft.direction == 'in' else draft.peer_port
        if match.rating == 'trusted':
            return False
        key = draft.peer, draft.source, draft.protocol, draft.direction, port, match.indicator, match.rating, logged
        if self.seen.get(key, 0) > now:
            return False
        outcome = 'Logged block' if logged else self._assessment(draft, now)
        if outcome == 'Likely block' and not self.blocked:
            return False
        self.seen[key] = now + 300
        self.seen.move_to_end(key)
        if len(self.seen) > 1024:
            self.seen.popitem(last=False)
        source = ('Conflicting lists · ' if match.rating == 'conflict' else '') + match.source
        self.history.appendleft(Alert(time.time(), draft, match.indicator, source, outcome))
        if now >= self.next_notify:
            self.next_notify = now + 60
            self.alert.emit()
        return True
