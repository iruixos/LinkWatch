"""Opt-in, local indicator checks. No peer or DNS name appears in a download."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from heapq import merge
from http.client import HTTPSConnection, HTTPException
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import sys
from threading import Lock
import tempfile
import time

from .core import PROFILE, xdg
from .list_sources import FEEDS, domain, public_url
from .firewall import Draft, FirewallError, require

HOST = 'raw.githubusercontent.com'
DAY = 86400
EXPIRES = 7 * DAY
MAX_BYTES = 12 * 1024 * 1024
MAX_ENTRIES = 400_000
MAX_CUSTOM_BYTES = 4 * 1024 * 1024
MAX_CUSTOM_ENTRIES = 100_000
_CACHE_LOCK = Lock()


@dataclass(frozen=True)
class Feed:
    kind: str
    entries: frozenset
    updated: float
    note: str = ''
    label: str = ''
    local: bool = False
    ranges: tuple = ()

    @property
    def title(self):
        return self.label or FEEDS[self.kind][0]

    def contains_ip(self, ip):
        if ip in self.entries:
            return True
        if not self.ranges:
            return False
        spans = self.ranges[ip.version == 6]
        value = int(ip)
        i = bisect_right(spans, (value, 1 << 128))
        return bool(i and spans[i - 1][1] >= value)

    def usable(self, now):
        return bool(self.entries) and (self.local or 0 <= now - self.updated < EXPIRES)

    def status(self, now):
        if not self.usable(now):
            return self.title + ' · ' + (self.note or 'List unavailable or expired')
        stamp = 'Local' if self.local else time.strftime('%d %b %H:%M', time.localtime(self.updated))
        suffix = ' · ' + self.note if self.note else ''
        count = len(self.entries)
        unit = 'entry' if count == 1 else 'entries'
        return f'{self.title} · {count:,} {unit} · {stamp}{suffix}'


def listed(name, domains):
    name = domain(name, host=True)
    if name and '.' not in name:
        return name in domains
    while '.' in name:
        if name in domains:
            return True
        name = name.partition('.')[2]
    return False


def _intervals(networks):
    """Sorted, disjoint ranges for logarithmic lookup, even for an IPv6 /0."""
    output = []
    for version in (4, 6):
        ranges = []
        for net in sorted((n for n in networks if n.version == version), key=lambda n: int(n.network_address)):
            start, end = int(net.network_address), int(net.broadcast_address)
            if ranges and ranges[-1][1] + 1 >= start:
                ranges[-1] = (ranges[-1][0], max(end, ranges[-1][1]))
            else:
                ranges.append((start, end))
        output.append(tuple(ranges))
    return tuple(output)


def parse_custom(source, body):
    """Accept a complete list in the selected grammar or reject it as a unit."""
    require(0 < len(body) <= MAX_CUSTOM_BYTES, 'Invalid list size.')
    try:
        text = body.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    except UnicodeError:
        raise FirewallError('Use UTF-8 plain text.') from None
    require(text.count('\n') <= 2 * MAX_CUSTOM_ENTRIES, 'Too many lines.')
    entries, networks = set(), set()
    for index, raw in enumerate(text.split('\n'), 1):
        # Validate the raw line first, including comments. Never let strip(),
        # splitlines() or IDNA normalization discard a control character.
        require(len(raw) <= 4096 and raw.replace('\t', ' ').isprintable() and not raw.lstrip().startswith('#!'),
                f'Check line {index}. Use plain text without scripts, hidden controls or long lines.')
        value = raw.partition('#')[0].strip()
        if not value or (source.kind == 'domains' and (value == '!' or value.startswith('! '))):
            continue
        try:
            if len(value) > 320:
                raise ValueError
            if source.kind == 'ips':
                if '%' in value:
                    raise ValueError
                if '/' in value:
                    if not re.fullmatch('[0-9]{1,3}', value.partition('/')[2]):
                        raise ValueError
                    net = ip_network(value, strict=True)
                    if net.version == 6 and net.network_address.ipv4_mapped:
                        net = ip_network((net.network_address.ipv4_mapped, net.prefixlen - 96))
                    networks.add(net)
                else:
                    entries.add(canonical(value))
            elif source.kind == 'domains':
                fields = value.split()
                hosts = len(fields) > 1 and fields[0] in ('0.0.0.0', '127.0.0.1', '::', '::1')
                if not hosts and len(fields) != 1:
                    raise ValueError
                for host in (fields[1:] if hosts else fields):
                    if host.startswith('||') and host.endswith('^'):
                        host = host[2:-1]
                    name = domain(host.removeprefix('*.'), host=True)
                    if not name:
                        raise ValueError
                    entries.add(name)
            else:
                # Literal process names only. Quote names with spaces to
                # distinguish them from pasted prose or command lines.
                if len(value) > 1 and value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]
                    if value != value.strip():
                        raise ValueError
                elif ' ' in value:
                    raise ValueError
                if (len(value) > 128 or not any(c.isalnum() for c in value)
                        or any(not (c.isalnum() or c in ' ._+-') for c in value)):
                    raise ValueError
                entries.add(value.casefold())
        except ValueError:
            hint = {'ips': 'an IP address or CIDR network', 'domains': 'a domain, hostname or hosts entry',
                    'apps': 'a literal name or fragment, with double quotes around names containing spaces'}
            raise FirewallError(f'Check line {index}. Expected {hint[source.kind]}.') from None
        if source.kind == 'apps':
            require(len(entries) <= 32, 'Use up to 32 application names per list.')
        require(len(entries) + len(networks) <= MAX_CUSTOM_ENTRIES, 'Use up to 100,000 entries per list.')
    require(entries or networks, 'Enter at least one entry.')
    return Feed(source.key, frozenset(entries | networks), time.time(), label=source.name,
                local=not source.url, ranges=_intervals(networks) if networks else ())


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


def _list_context():
    """The portable build's Debian OpenSSL may have no CA file on Arch or Fedora."""
    if (getattr(sys, 'frozen', False) and 'SSL_CERT_FILE' not in os.environ
            and 'SSL_CERT_DIR' not in os.environ and not ssl.get_default_verify_paths().cafile):
        for bundle in ('/etc/ssl/certs/ca-certificates.crt', '/etc/ssl/cert.pem',
                       '/etc/pki/tls/certs/ca-bundle.crt'):
            if Path(bundle).is_file():
                return ssl.create_default_context(cafile=bundle)
    return ssl.create_default_context()


def _problem(error):
    # A URL, a server's response text or a local path can be sensitive.
    if isinstance(error, FirewallError):
        return str(error)
    if isinstance(error, ssl.SSLCertVerificationError):
        return 'Certificate verification failed. Check the system clock and trusted certificates.'
    if isinstance(error, ssl.SSLError):
        return 'Could not establish a secure TLS connection.'
    if isinstance(error, socket.gaierror):
        return 'DNS lookup failed. Check the connection and DNS settings.'
    if isinstance(error, TimeoutError):
        return 'Connection timed out.'
    if isinstance(error, HTTPException):
        return 'Invalid or incomplete HTTP response.'
    if isinstance(error, OSError):
        return 'Could not reach the list server.'
    return 'Invalid list format.'


class _PublicHTTPS(HTTPSConnection):
    """Use one validated resolution for both the address check and TLS connection."""
    def connect(self):
        targets = socket.getaddrinfo(self.host + '.', 443, type=socket.SOCK_STREAM)
        require(targets, 'List host unavailable.')
        for _, _, _, _, address in targets:
            ip = ip_address(address[0])
            require(ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local)
                    and (ip.version == 4 or not (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.is_site_local)),
                    'HTTPS lists need a public address.')
        context = _list_context()
        for family, kind, proto, _, address in targets[:4]:
            raw = socket.socket(family, kind, proto)
            try:
                raw.settimeout(self.timeout)
                raw.connect(address)
            except OSError:
                raw.close()
                continue
            try:
                self.sock = context.wrap_socket(raw, server_hostname=self.host)
                return
            except Exception:
                raw.close()
                raise
        raise FirewallError('List host unavailable.')


def download(kind, cancel):
    """No redirects, URL parameters, credentials, cookies, or observation data."""
    try:
        return _download(kind, cancel)
    except (OSError, HTTPException) as exc:
        raise FirewallError(_problem(exc)) from None


def _download(kind, cancel):
    if kind in FEEDS:
        path, maximum = FEEDS[kind][1], MAX_BYTES
        connection = HTTPSConnection(HOST, timeout=10, context=_list_context())
    else:
        host, path = public_url(kind.url)
        maximum = MAX_CUSTOM_BYTES
        connection = _PublicHTTPS(host, timeout=6)
    until = time.monotonic() + 35
    try:
        require(not cancel.is_set(), 'Cancelled.')
        connection.request('GET', path, headers={'User-Agent': 'LinkWatch', 'Accept-Encoding': 'identity'})
        with connection.getresponse() as response:
            require(response.status == 200, f'List server returned HTTP {response.status}.')
            require(response.length is None or response.length <= maximum, 'List exceeds the size limit.')
            if kind not in FEEDS:
                content = response.getheader('Content-Type', '').split(';')[0].strip().lower()
                encoding = response.getheader('Content-Encoding', 'identity').strip().lower()
                require(content in ('', 'text/plain', 'text/x-hosts', 'application/octet-stream')
                        and encoding == 'identity', 'Expected an uncompressed plain text list.')
            data = bytearray()
            while True:
                require(not cancel.is_set() and time.monotonic() < until, 'Download interrupted.')
                chunk = response.read1(65536)
                if not chunk:
                    break
                data.extend(chunk)
                require(len(data) <= maximum, 'List exceeds the size limit.')
            require(response.length in (None, 0), 'Incomplete download.')
            return bytes(data)
    finally:
        connection.close()


def _read(path, kind, now, source=None):
    # Cache files contain only public feed data. Never store hits, sockets or DNS answers.
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or not 0 <= now - info.st_mtime < EXPIRES):
                return None
            body = stream.read((MAX_CUSTOM_BYTES if source else MAX_BYTES) + 1)
            if source:
                return replace(parse_custom(source, body), updated=info.st_mtime)
            return Feed(kind, parse(kind, body), info.st_mtime)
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


def cache_folder():
    return xdg('XDG_CACHE_HOME', '.cache') / PROFILE / 'lists'


def forget_cache(source, *, directory=None):
    if source.url:
        with _CACHE_LOCK:
            ((directory or cache_folder()) / (source.key + '.txt')).unlink(missing_ok=True)


def load(kind, cancel, force=False, *, directory=None, fetch=download, source=None):
    require(kind in FEEDS if source is None else kind == source.key, 'Unknown list.')
    require(not cancel.is_set(), 'Cancelled.')
    if source and not source.url:
        return parse_custom(source, source.text.encode('utf-8'))
    folder = directory or cache_folder()
    path = folder / (kind + '.txt')
    now = time.time()
    previous = _read(path, kind, now, source)
    if previous and now - previous.updated < DAY and not force:
        return previous
    try:
        body = fetch(source or kind, cancel)
        feed = parse_custom(source, body) if source else Feed(kind, parse(kind, body), time.time())
    except (OSError, HTTPException, ValueError) as exc:
        if cancel.is_set():
            raise FirewallError('Cancelled.') from None
        reason = ' · ' + _problem(exc)
        if previous:
            return replace(previous, note='Refresh failed · cached' + reason)
        return Feed(kind, frozenset(), 0, 'Download failed · no current list' + reason,
                    source.name if source else '')
    try:
        with _CACHE_LOCK:
            require(not cancel.is_set(), 'Cancelled.')
            _save(path, body)
    except OSError:
        return replace(feed, note='Memory only')
    return feed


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
    associations = 0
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
                    name = domain(record['key']['name'], host=True)
                    if not listed(name, domains):
                        continue
                    packed = record['address']
                    if not isinstance(packed, list) or len(packed) not in (4, 16):
                        continue
                    ip = canonical(bytes(packed))
                    # Preserve distinct matching names that share an address.
                    # A later trusted name must never overwrite a warning.
                    entry_hit = (name, min(limit / 1e6, now + 60))
                    hits.setdefault(ip, []).append(entry_hit)
                    associations += 1
                    if associations >= 1024:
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
    return Draft.from_socket(sock, evidence)


@dataclass(frozen=True, slots=True)
class Finding:
    """Ephemeral list evidence for one current socket. Never written to usage history."""
    indicator: str
    source: str
    endpoint: str
    assessment: str
    domain: bool
    direct: bool
    related: bool = False
    application: bool = False
    rating: str = 'watch'

    @property
    def trusted(self):
        return self.rating == 'trusted'

    @property
    def summary(self):
        kind = ('Application' if self.application else 'IP and domain' if self.domain and self.direct
                else 'Domain' if self.domain else 'IP')
        prefix = {'watch': '', 'trusted': 'Trusted · ', 'conflict': 'Conflicting lists · '}[self.rating]
        return prefix + ('Related peer  ·  ' if self.related else '') + f'{kind} list match  ·  {self.indicator}  ·  {self.source}'

    @property
    def details(self):
        association = ('A current peer shares this local bind. The port itself is not listed.\n'
                       if self.related else '')
        caveat = ('Application names can be shared. Check the process before acting.' if self.application
                  else 'Shared IPs can cause false matches. DNS does not prove a visit.' if self.domain
                  else 'A listed peer alone does not establish malicious activity.')
        if self.trusted:
            caveat = 'This label reflects your list. It cannot establish safety or change firewall policy.'
        elif self.rating == 'conflict':
            caveat = 'Both Watch and Trusted match. The warning stays visible. ' + caveat
        return f'{self.summary}\n{self.endpoint}  ·  {self.assessment}\n{association}{caveat}'


def related_listeners(rows, findings):
    """Attach peer evidence to a unique compatible live bind in the same snapshot.

    Match the local address or wildcard within the same protocol, family,
    device, scope and uid. Never infer a listener from a well-known port, a
    remote service port, or an observed outbound handshake.
    """
    if not findings:
        return
    binds = {}
    for row in rows:
        sock = row.socket
        if row.stale or row.missing_since is not None or not sock.listener or not sock.local.port:
            continue
        local = sock.local
        key = (sock.table, local.port, None if local.ip.is_unspecified else local.ip,
               sock.interface, local.zone)
        # Reused binds cannot be attributed to one listening socket.
        binds[key] = None if key in binds else sock
    if not binds:
        return
    for row in rows:
        sock = row.socket
        hit = findings.get(id(sock))
        evidence = row.evidence or sock.state_name
        if not hit or hit.application or sock.listener or evidence == 'SYN sent' or sock.local.ip.is_unspecified:
            continue
        local = sock.local
        keys = ((sock.table, local.port, ip, interface, zone)
                for ip in (local.ip, None) for interface in {sock.interface, ''} for zone in {local.zone, ''})
        candidates = [binds[k] for k in keys if k in binds]
        if len(candidates) != 1 or not (bound := candidates[0]) or bound.uid != sock.uid:
            continue
        same_process = False
        if bound.owners and sock.owners:
            if len(bound.owners) != 1 or len(sock.owners) != 1:
                continue
            a, b = bound.owners[0], sock.owners[0]
            same_process = (a.pid > 0 and a.start > 0 and
                            (a.uid, a.pid, a.start) == (b.uid, b.pid, b.start))
            if not same_process:
                continue
        if same_process or (sock.protocol == 'TCP' and evidence == 'SYN received'):
            old = findings.get(id(bound))
            if old and old.trusted != hit.trusted and old.rating != 'conflict':
                watched, trusted = (hit, old) if old.trusted else (old, hit)
                findings[id(bound)] = replace(watched, related=True, rating='conflict',
                                               source=watched.source + ' · ' + trusted.source)
            elif not old:
                findings[id(bound)] = replace(hit, related=True)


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
        local = fields.get('DST' if incoming else 'SRC', '')
        local = str(canonical(local)) if local else ''
        protocol = fields['PROTO'].lower()
        if protocol not in ('tcp', 'udp') or peer.is_unspecified:
            return None
        src, dst = int(fields['SPT']), int(fields['DPT'])
        if not (0 < src <= 65535 and 0 < dst <= 65535):
            return None
    except (ValueError, KeyError, TypeError, OverflowError):
        return None
    return Draft('Kernel log', str(peer), protocol, dst if incoming else src,
                 src if incoming else dst, 'in' if incoming else 'out', local)


class RuleCoverage:
    """A read-only index for one live inventory. Preserve first-match order across prefixes."""

    def __init__(self, report):
        self.report = report
        self.by_prefix = {}
        self.partial = False
        for index, row in enumerate(report.rules):
            spec = row.spec
            if not spec or spec.interface:
                self.partial = True
                continue
            network = ip_network(spec.peer) if spec.peer else None
            local = ip_network(spec.local) if spec.local else None
            mask = int(network.netmask) if network else 0
            address = int(network.network_address) if network else 0
            for family, kind in ((4, 'ip'), (6, 'ip6')):
                if (network and family != network.version
                        or row.scope.kind in ('ip', 'ip6') and row.scope.kind != kind):
                    continue
                prefixes = self.by_prefix.setdefault((spec.direction, family), {})
                bucket = prefixes.setdefault(mask, {})
                bucket.setdefault((address, spec.port), []).append((index, spec, local, self.partial))

    def assess(self, draft):
        peer = ip_address(draft.peer)
        port = draft.local_port if draft.direction == 'in' else draft.peer_port
        source_port = draft.peer_port if draft.direction == 'in' else draft.local_port
        prefixes = self.by_prefix.get((draft.direction, peer.version), {})
        streams = []
        for mask, bucket in prefixes.items():
            address = int(peer) & mask
            # An unspecified port also covers UFW service profiles and ranges.
            for number in ((0, port) if port else (0,)):
                matches = bucket.get((address, number))
                if matches:
                    streams.append(matches)
        for _, spec, local, partial in merge(*streams):
            if (not spec.covers(draft.protocol, port)
                    or spec.source_port and spec.source_port != source_port
                    or local and (not draft.local or ip_address(draft.local) not in local)):
                continue
            if spec.action == 'allow':
                return 'Allow rule seen'
            if partial or self.report.backend == 'firewalld':
                return 'Check block scope'
            if self.report.backend == 'nftables' and sum(
                    s.direction == draft.direction for s in self.report.scopes) != 1:
                return 'Check block scope'
            return 'Likely block'
        return 'Rules partly verified' if self.partial else 'No explicit block seen'


def assess(report, draft, coverage=None):
    """An inventory is evidence of possible coverage, never a packet verdict."""
    if not report or report.status != 'active' or report.saved or report.conflict:
        return 'Rules unverified'
    if not draft.direction:
        return 'Direction unknown'
    if coverage is None or coverage.report is not report:
        coverage = RuleCoverage(report)
    return coverage.assess(draft)
