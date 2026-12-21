"""Opt-in, local indicator checks. No peer or DNS name appears in a download."""
from __future__ import annotations

from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPException
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time

from .core import PROFILE, xdg
from .firewall import Draft, FirewallError, require

HOST = 'raw.githubusercontent.com'
FEEDS = {
    'ips': ('IPsum · level 3', '/stamparm/ipsum/master/levels/3.txt'),
    'domains': ('ShadowWhisperer · Malware', '/ShadowWhisperer/BlockLists/master/Lists/Malware'),
    'hagezi_ips': ('HaGeZi · TIF IPv4', '/hagezi/dns-blocklists/main/ips/tif.txt'),
    'hagezi_domains': ('HaGeZi · TIF Mini', '/hagezi/dns-blocklists/main/wildcard/tif.mini-onlydomains.txt'),
}
DAY = 86400
EXPIRES = 7 * DAY
MAX_BYTES = 12 * 1024 * 1024
MAX_ENTRIES = 400_000
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')


@dataclass(frozen=True)
class Feed:
    kind: str
    entries: frozenset
    updated: float
    note: str = ''

    @property
    def title(self):
        return FEEDS[self.kind][0]

    def usable(self, now):
        return bool(self.entries) and 0 <= now - self.updated < EXPIRES

    def status(self, now):
        if not self.usable(now):
            return self.title + ' · ' + (self.note or 'List unavailable or expired')
        stamp = time.strftime('%d %b %H:%M', time.localtime(self.updated))
        suffix = ' · ' + self.note if self.note else ''
        return f'{self.title} · {len(self.entries):,} entries · {stamp}{suffix}'


def domain(value):
    if not isinstance(value, str) or len(value) > 254:
        return ''
    try:
        name = value.removesuffix('.').lower()
        if not name.isascii():
            name = name.encode('idna').decode('ascii')
        labels = name.split('.')
        if (len(name) <= 253 and len(labels) > 1 and not labels[-1].isdigit()
                and all(LABEL.fullmatch(label) for label in labels)):
            return name
    except UnicodeError:
        pass
    return ''


def listed(name, domains):
    name = domain(name)
    while '.' in name:
        if name in domains:
            return True
        name = name.partition('.')[2]
    return False


def parse(kind, body):
    """Validate a complete list before replacing a known good copy."""
    require(kind in FEEDS and 0 < len(body) <= MAX_BYTES, 'Invalid list size.')
    entries, malformed = set(), 0
    try:
        text = body.decode('utf-8-sig')
    except UnicodeError:
        raise FirewallError('Invalid list encoding.') from None
    for raw in text.splitlines():
        value = raw.partition('#')[0].strip()
        if not value:
            continue
        if len(value) > 320:
            malformed += 1
        elif kind.endswith('ips'):
            try:
                if '%' in value:
                    raise ValueError
                entries.add(ip_address(value))
            except ValueError:
                malformed += 1
        else:
            fields = value.split()
            if len(fields) == 2 and fields[0] in ('0.0.0.0', '127.0.0.1', '::'):
                value = fields[1]
            name = domain(value.removeprefix('*.'))
            if name:
                entries.add(name)
            else:
                malformed += 1
        require(len(entries) <= MAX_ENTRIES and malformed <= 1000, 'Unexpected list format or size.')
    require(len(entries) >= 100 and malformed <= len(entries) // 50, 'List incomplete or invalid.')
    return frozenset(entries)


def download(kind, cancel):
    """Fixed HTTPS origin, no redirects, credentials, cookies, telemetry or URL parameters."""
    path = FEEDS[kind][1]
    connection = HTTPSConnection(HOST, timeout=10)
    until = time.monotonic() + 35
    try:
        require(not cancel.is_set(), 'Cancelled.')
        connection.request('GET', path, headers={'User-Agent': 'LinkWatch', 'Accept-Encoding': 'identity'})
        with connection.getresponse() as response:
            require(response.status == 200 and (response.length is None or response.length <= MAX_BYTES),
                    'Unexpected list response.')
            data = bytearray()
            while True:
                require(not cancel.is_set() and time.monotonic() < until, 'Download interrupted.')
                chunk = response.read1(65536)
                if not chunk:
                    break
                data.extend(chunk)
                require(len(data) <= MAX_BYTES, 'List exceeds the size limit.')
            require(response.length in (None, 0), 'Incomplete download.')
            return bytes(data)
    finally:
        connection.close()


def _read(path, kind, now):
    # Cache files contain only public feed data. Never store hits, sockets or DNS answers.
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or not 0 <= now - info.st_mtime < EXPIRES):
                return None
            return Feed(kind, parse(kind, stream.read(MAX_BYTES + 1)), info.st_mtime)
    except (ValueError, OSError):
        return None


def _save(path, body):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(body)
        os.replace(name, path)
        name = None
    finally:
        if name:
            Path(name).unlink(missing_ok=True)


def load(kind, cancel, force=False, *, directory=None, fetch=download):
    require(kind in FEEDS, 'Unknown list.')
    folder = directory or xdg('XDG_CACHE_HOME', '.cache') / PROFILE / 'lists'
    path = folder / (kind + '.txt')
    now = time.time()
    previous = _read(path, kind, now)
    if previous and now - previous.updated < DAY and not force:
        return previous
    try:
        body = fetch(kind, cancel)
        values = parse(kind, body)
    except (OSError, HTTPException, ValueError):
        if previous:
            return Feed(kind, previous.entries, previous.updated, 'Refresh failed · cached')
        return Feed(kind, frozenset(), 0, 'Download failed · no current list')
    require(not cancel.is_set(), 'Cancelled.')
    note = ''
    try:
        _save(path, body)
    except OSError:
        note = 'Memory only'
    return Feed(kind, values, time.time(), note)


def canonical(address):
    if isinstance(address, IPv4Address):
        return address
    ip = address if isinstance(address, IPv6Address) else ip_address(address)
    return getattr(ip, 'ipv4_mapped', None) or ip


def cache_matches(text, domains, now):
    """Keep only unexpired listed A/AAAA associations, never the complete cache."""
    try:
        scopes = json.loads(text)
    except (ValueError, RecursionError):
        raise FirewallError('DNS cache format unavailable.') from None
    require(isinstance(scopes, list), 'DNS cache format unavailable.')
    hits = {}
    for scope in scopes:
        if not isinstance(scope, dict) or scope.get('protocol') != 'dns':
            continue
        for entry in scope.get('cache') or ():
            if not isinstance(entry, dict):
                continue
            limit = entry.get('until')
            if type(limit) is not int or limit / 1e6 <= now:
                continue
            for item in entry.get('rrs') or ():
                try:
                    record = item['rr']
                    name = domain(record['key']['name'])
                    if not listed(name, domains):
                        continue
                    packed = record['address']
                    if not isinstance(packed, list) or len(packed) not in (4, 16):
                        continue
                    ip = canonical(bytes(packed))
                    hits[ip] = (name, min(limit / 1e6, now + 60))
                    if len(hits) >= 1024:
                        return hits
                except (ValueError, KeyError, TypeError, OverflowError):
                    continue
    return hits


@dataclass(frozen=True)
class Alert:
    when: float
    draft: Draft
    indicator: str
    source: str
    assessment: str


def socket_draft(sock, evidence=''):
    if not sock.peer or sock.listener:
        return None
    peer = canonical(sock.peer.ip)
    if peer.is_unspecified:
        return None
    direction = {'SYN sent': 'out', 'SYN received': 'in'}.get(evidence or sock.state_name, '')
    return Draft(sock.application, str(peer), sock.protocol.lower(), sock.local.port, sock.peer.port, direction)


def blocked_record(record, boot, since):
    """Recognise explicit block prefixes only. Never infer a verdict from a generic packet log."""
    if (not isinstance(record, dict) or record.get('_TRANSPORT') != 'kernel'
            or record.get('_BOOT_ID') != boot):
        return None
    message = record.get('MESSAGE')
    if not isinstance(message, str) or len(message) > 4096:
        return None
    if not re.match(r'^(?:\[(?:UFW|NFT) (?:BLOCK|REJECT|DROP)\]|'
                    r'(?:filter_)?(?:IN|OUT)[\w-]*_(?:DENY|DROP|REJECT):?)\s', message):
        return None
    try:
        if not since <= int(record['__MONOTONIC_TIMESTAMP']) / 1e6 <= time.monotonic() + 1:
            return None
        fields = {}
        for item in message.split():
            name, sep, value = item.partition('=')
            if sep:
                fields.setdefault(name, value)
        incoming, outgoing = bool(fields.get('IN')), bool(fields.get('OUT'))
        if incoming == outgoing:
            return None  # forwarding or unknown
        peer = canonical(fields['SRC' if incoming else 'DST'])
        protocol = fields['PROTO'].lower()
        if protocol not in ('tcp', 'udp') or peer.is_unspecified:
            return None
        src, dst = int(fields['SPT']), int(fields['DPT'])
        if not (0 < src <= 65535 and 0 < dst <= 65535):
            return None
    except (ValueError, KeyError, TypeError, OverflowError):
        return None
    return Draft('Kernel log', str(peer), protocol, dst if incoming else src,
                 src if incoming else dst, 'in' if incoming else 'out')


def assess(report, draft):
    """An inventory is evidence of possible coverage, never a packet verdict."""
    if not report or report.status != 'active' or report.saved or report.conflict:
        return 'Rules unverified'
    if not draft.direction:
        return 'Direction unknown'
    peer = ip_address(draft.peer)
    port = draft.local_port if draft.direction == 'in' else draft.peer_port
    partial = False
    for row in report.rules:
        spec = row.spec
        if not spec or spec.interface:
            partial = True
            continue
        if (spec.direction != draft.direction or spec.protocol not in ('any', draft.protocol)
                or spec.port and port != spec.port or spec.peer and peer not in ip_network(spec.peer)
                or row.scope.kind == 'ip' and peer.version != 4
                or row.scope.kind == 'ip6' and peer.version != 6):
            continue
        # Zones, other chains, services, state and rule ordering may take precedence.
        if spec.action == 'allow':
            return 'Allow rule seen'
        if partial or report.backend == 'firewalld':
            return 'Check block scope'
        if report.backend == 'nftables' and sum(s.direction == draft.direction for s in report.scopes) != 1:
            return 'Check block scope'
        return 'Likely block'
    return 'Rules partly verified' if partial else 'No explicit block seen'
