"""Discover LinkWatch releases on GitHub and verify signed AppImages with OpenSSL."""
from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.etree import ElementTree

ROOT = 'https://github.com/iruixos/LinkWatch/releases'
DATES_URL = 'https://api.github.com/repos/iruixos/LinkWatch/releases?per_page=30'
DATES_TIMEOUT = 4
HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
EDITIONS = ('x86_64-system-qt', 'x86_64-v3', 'x86_64')
LIMIT = 65536
MAX_SIZE = 512 * 1024 * 1024
NAME = 'updates-v1.json'
ATOM = '{http://www.w3.org/2005/Atom}'
ATOM_LIMIT = 1024 * 1024
MAX_ENTRIES = 5
MAX_PARALLEL = 3
MAX_CHOICES = 10  # Only an explicit visit to the version picker reads this far.
PICKER_CACHE_SECONDS = 300
PICKER_SCAN_SECONDS = 45
PART = r'(0|[1-9][0-9]{0,8})'
VERSION = re.compile(rf'{PART}\.{PART}\.{PART}(?:-?(alpha|beta|rc)\.?([1-9][0-9]{{0,8}}))?')
STAGES = ('alpha', 'beta', 'rc', None)


class UpdateError(Exception):
    """Report only a fixed code to the GUI. URLs can contain temporary access tokens."""


def require(condition, code='invalid'):
    if not condition:
        raise UpdateError(code)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def order(version, revision):
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    require(match)
    require(type(revision) is int and 1 <= revision < 10**9)
    major, minor, patch, stage, serial = match.groups()
    return int(major), int(minor), int(patch), STAGES.index(stage), int(serial or 0), revision


def channel_for(version):
    return 'stable' if order(version, 1)[3] == STAGES.index(None) else 'preview'


def suffix(revision):
    return '' if revision == 1 else f'-r{revision}'


def valid_tag(tag):
    return (isinstance(tag, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,127}', tag)
            and '..' not in tag and not tag.endswith('.'))


def asset_url(name, source_tag=None):
    # Stable builds use GitHub's own Latest selection for each signed filename.
    # Historical and preview downloads use only tags discovered in this repository.
    if source_tag is None:
        return f'{ROOT}/latest/download/{name}'
    require(valid_tag(source_tag), 'tag')
    return f'{ROOT}/download/{quote(source_tag, safe="")}/{name}'


@dataclass(frozen=True)
class Release:
    version: str
    revision: int
    size: int
    digest: str
    name: str
    source_tag: str | None = None
    # Latest uses a tag-independent URL. Retain its signed label for display metadata only.
    label: str = field(default='', compare=False)

    @property
    def url(self):
        return asset_url(self.name, self.source_tag)

    @property
    def number(self):
        return order(self.version, self.revision)


def verify_signature(raw, signature, key):
    require(0 < len(raw) <= LIMIT and len(signature) == 64)
    # Ed25519 is a one-shot operation. OpenSSL needs a seekable input file.
    with tempfile.TemporaryDirectory(prefix='linkwatch-signature-') as tmp:
        message = Path(tmp) / 'manifest'
        proof = Path(tmp) / 'signature'
        message.write_bytes(raw)
        proof.write_bytes(signature)
        executable = '/usr/bin/openssl'
        env = None
        if getattr(sys, 'frozen', False):
            private = Path(sys._MEIPASS)
            executable = private.parent / 'openssl'
            env = dict(os.environ, LD_LIBRARY_PATH=str(private))
        try:
            result = subprocess.run([executable, 'pkeyutl', '-verify', '-pubin', '-inkey', key,
                                     '-rawin', '-in', message, '-sigfile', proof],
                                    capture_output=True, stdin=subprocess.DEVNULL, timeout=8, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UpdateError('openssl') from exc
        require(result.returncode == 0, 'signature')


def authenticate(raw, signature, key, edition, *, source_tag=None, allow_preview=False):
    verify_signature(raw, signature, key)
    try:
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise UpdateError('invalid') from exc
    require(type(doc) is dict and set(doc) == {
        'schema', 'app', 'platform', 'channel', 'version', 'tag', 'expires', 'targets'})
    require(type(doc['schema']) is int and doc['schema'] == 1 and doc['app'] == 'LinkWatch'
            and doc['platform'] == 'linux-appimage')
    require(type(doc['expires']) is int and doc['expires'] > time.time(), 'expired')
    version = doc['version']
    require(doc['channel'] == channel_for(version))
    require(doc['channel'] == 'stable' or allow_preview, 'channel')
    # Preserve the original signed schema. The label is never used to build a URL.
    require(valid_tag(doc['tag']) and (source_tag is None or valid_tag(source_tag)), 'tag')
    targets = doc['targets']
    require(type(targets) is list and 0 < len(targets) <= len(EDITIONS))
    seen = set()
    chosen = None
    for item in targets:
        require(type(item) is dict and set(item) == {'name', 'edition', 'revision', 'size', 'sha256'})
        build, rev, size, digest = item['edition'], item['revision'], item['size'], item['sha256']
        order(version, rev)
        require(build in EDITIONS and build not in seen)
        seen.add(build)
        name = f'LinkWatch-{version}-{build}{suffix(rev)}.AppImage'
        require(item['name'] == name and type(size) is int and 20 <= size <= MAX_SIZE)
        require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest))
        if build == edition:
            chosen = Release(version, rev, size, digest, name, source_tag, doc['tag'])
    require(chosen, 'edition')
    return chosen


def tls_context():
    # Debian's OpenSSL looks under /usr/lib/ssl. Fedora and Arch expose
    # their managed trust bundle under /etc/ssl instead. Respect explicit
    # certificate settings and never turn off hostname or chain checks.
    if (getattr(sys, 'frozen', False) and 'SSL_CERT_FILE' not in os.environ
            and 'SSL_CERT_DIR' not in os.environ and not ssl.get_default_verify_paths().cafile):
        bundle = Path('/etc/ssl/certs/ca-certificates.crt')
        if bundle.is_file():
            return ssl.create_default_context(cafile=bundle)
    return ssl.create_default_context()


class CheckConnections:
    """Reuse HTTPS connections only within a single check and its download."""

    def __init__(self):
        self.context = tls_context()
        self.lock = threading.Lock()
        self.idle = {host: [] for host in HOSTS}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        # All metadata workers have joined before selection or an error returns.
        for connections in self.idle.values():
            for conn in connections:
                conn.close()

    def take(self, host):
        with self.lock:
            return self.idle[host].pop() if self.idle[host] else None

    def put(self, host, conn):
        with self.lock:
            self.idle[host].append(conn)


def _get(conn, path):
    conn.request('GET', path, headers={'User-Agent': 'LinkWatch-Updater', 'Accept-Encoding': 'identity'})
    return conn.getresponse()


def _can_reuse(reply):
    if reply.will_close or reply.closed:
        return False
    # Python 3.11's read1() can exhaust Content-Length before isclosed()
    # becomes true. The response context closes the reader before pool.put().
    # Chunked bodies must reach the final chunk, including its trailers.
    return reply.isclosed() if reply.chunked else reply.length == 0


@contextmanager
def response(url, maximum, *, exact=False, missing='missing', connections=None):
    """HTTPS only, with a bounded set of GitHub asset redirects and no ambient credentials."""
    dates = url == DATES_URL
    # The optional picker API never shares connections with release assets.
    pool = None if dates else connections
    context = pool.context if pool else tls_context()
    for _ in range(5):
        parsed = urlsplit(url)
        require(parsed.scheme == 'https' and (dates or parsed.netloc in HOSTS) and not parsed.fragment, 'redirect')
        path = parsed.path + ('?' + parsed.query if parsed.query else '')
        host = parsed.hostname
        conn = pool.take(host) if pool else None
        reusable = False
        try:
            if conn is not None:
                try:
                    result = _get(conn, path)
                except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError):
                    # The server retired an idle connection. Retry this GET once
                    # on a fresh socket, never after receiving response headers.
                    conn.close()
                    conn = None
            if conn is None:
                conn = http.client.HTTPSConnection(host, timeout=DATES_TIMEOUT if dates else 15, context=context)
                result = _get(conn, path)
            with result as reply:
                if reply.status in (301, 302, 303, 307, 308):
                    require(not dates, 'redirect')
                    location = reply.getheader('Location')
                    require(location and len(location) <= 8192, 'redirect')
                    url = urljoin(url, location)
                    # Never wait for or buffer a redirect body just to reuse a socket.
                    reusable = pool and _can_reuse(reply)
                    continue
                if reply.status == 404:
                    raise UpdateError(missing)
                if reply.status in (403, 429):
                    raise UpdateError('limited')
                require(reply.status == 200, 'offline')
                require(reply.getheader('Content-Encoding', 'identity') == 'identity')
                length = reply.getheader('Content-Length')
                if length is not None:
                    require(length.isdecimal() and len(length) <= 10 and int(length) <= maximum)
                    require(not exact or int(length) == maximum, 'corrupt')
                yield reply
                reusable = pool and _can_reuse(reply)
                return
        except (OSError, http.client.HTTPException) as exc:
            raise UpdateError('offline') from exc
        finally:
            if reusable:
                pool.put(host, conn)
            elif conn is not None:
                conn.close()
    raise UpdateError('redirect')


def read_small(url, limit, missing, *, connections=None):
    with response(url, limit, missing=missing, connections=connections) as reply:
        raw = bytearray()
        deadline = time.monotonic() + (DATES_TIMEOUT if url == DATES_URL else 30)
        while len(raw) <= limit:
            chunk = reply.read1(limit + 1 - len(raw))
            if not chunk:
                break
            require(time.monotonic() < deadline, 'offline')
            raw.extend(chunk)
        require(len(raw) <= limit)
        return bytes(raw)


def publication_dates():
    """Optional picker labels. GitHub Atom's updated time can reflect later edits."""
    raw = read_small(DATES_URL, 2 * 1024 * 1024, 'missing')
    try:
        rows = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise UpdateError('invalid') from exc
    require(isinstance(rows, list) and len(rows) <= 30)
    dates = {}
    for row in rows:
        if not isinstance(row, dict) or row.get('draft'):
            continue
        tag, stamp = row.get('tag_name'), row.get('published_at')
        if not valid_tag(tag) or not isinstance(stamp, str) or not re.fullmatch(
                r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', stamp):
            continue
        try:
            datetime.fromisoformat(stamp[:-1])
        except ValueError:
            continue
        dates[tag] = stamp
    return dates


def metadata(leaf, limit, source_tag=None, *, connections=None):
    missing = 'signature_missing' if leaf == NAME + '.sig' else 'missing'
    return read_small(asset_url(leaf, source_tag), limit, missing, connections=connections)


def atom_tags(limit=MAX_ENTRIES, *, connections=None):
    """Discover bounded, same-repository release links. Titles and notes are untrusted."""
    raw = read_small(ROOT + '.atom', ATOM_LIMIT, 'feed', connections=connections)
    try:
        xml = raw.decode('utf-8-sig')
        require(not re.search(r'<!DOCTYPE|<!ENTITY|\x00', xml, re.I), 'feed')
        feed = ElementTree.fromstring(xml)
    except (ValueError, ElementTree.ParseError) as exc:
        raise UpdateError('feed') from exc
    require(feed.tag == ATOM + 'feed', 'feed')
    prefix = ROOT + '/tag/'
    tags = []
    for entry in feed.iterfind(ATOM + 'entry'):
        for link in entry.iterfind(ATOM + 'link'):
            href = link.get('href', '')
            if link.get('rel', 'alternate') != 'alternate' or not href.startswith(prefix):
                continue
            tag = unquote(href[len(prefix):])
            if valid_tag(tag) and tag not in tags:
                tags.append(tag)
                if len(tags) == limit:
                    return tags
                break
    return tags


def _batch(read, requests):
    """Overlap a small batch of reads, then consume results in request order."""
    require(1 <= len(requests) <= MAX_PARALLEL)
    results = [Future() for _ in requests]

    def worker(i):
        try:
            results[i].set_result(read(requests[i]))
        except Exception as exc:
            results[i].set_exception(exc)

    # The supervisor already runs on a daemon thread. Executor shutdown hooks
    # would hold an ordinary quit open until slow network operations finished.
    threads = []
    try:
        for i in range(len(requests) - 1):
            thread = threading.Thread(target=worker, args=(i,), daemon=True)
            try:
                thread.start()
            except RuntimeError:  # A process/thread limit need not prevent a check.
                worker(i)
            else:
                threads.append(thread)
        worker(len(requests) - 1)
    finally:
        for thread in threads:
            thread.join()
    return results


def stable_release(key, edition, *, connections=None):
    for attempt in range(2):
        try:
            if connections is None:  # The on-demand version picker has its own request budget.
                raw = metadata(NAME, LIMIT)
                signature = metadata(NAME + '.sig', 64)
            else:
                manifest, proof = _batch(lambda args: metadata(*args, connections=connections),
                                         [(NAME, LIMIT), (NAME + '.sig', 64)])
                # A rate limit on either request must suppress retries and the feed.
                if any(str(job.exception()) == 'limited' for job in (manifest, proof)):
                    raise UpdateError('limited')
                raw, signature = manifest.result(), proof.result()
            return authenticate(raw, signature, key, edition), raw, signature
        except UpdateError as exc:
            if attempt or str(exc) not in ('offline', 'signature'):
                raise
            time.sleep(1)


@dataclass(frozen=True)
class Choice:
    release: Release
    prerelease: bool


@dataclass(frozen=True)
class CachedManifest:
    fetched: float
    raw: bytes
    signature: bytes


class VersionList(list[Choice]):
    """A usable list can still be incomplete if discovery was interrupted."""

    def __init__(self, items, warning):
        super().__init__(items)
        self.warning = warning


def picker_read(deadline, read, *args):
    """Retry a transient read once. Never retry a rate limit or an absent asset."""
    for attempt in range(2):
        require(time.monotonic() < deadline, 'offline')
        try:
            return read(*args)
        except UpdateError as exc:
            if attempt or str(exc) not in ('offline', 'feed'):
                raise
            time.sleep(0.5)


def picker_tags():
    # A published Latest with no usable release links is not a complete feed.
    tags = atom_tags(MAX_CHOICES)
    require(tags, 'feed')
    return tags


def version_choices(key, edition, current, *, include_prereleases, cache=None, refresh=False):
    """Build an on-demand menu. Only verified metadata can name a version."""
    stable = None
    missing_edition = False
    try:
        stable, _, _ = stable_release(key, edition)
    except UpdateError as exc:
        if not include_prereleases or str(exc) not in ('missing', 'edition', 'expired', 'channel'):
            raise
        missing_edition = str(exc) == 'edition'
    entries = {}
    if stable:
        entries[stable.number] = Choice(stable, False)
    # Cache only signed tag documents for this running AppImage. Always read
    # Latest live, recheck expiry and channel, and fetch again before staging.
    if cache is None:
        cache = {}
    deadline = time.monotonic() + PICKER_SCAN_SECONDS
    warning = ''
    online = True
    try:
        tags = picker_read(deadline, picker_tags)
    except UpdateError as exc:
        warning = 'limited' if str(exc) == 'limited' else 'feed'
        online = False
        tags = list(cache)
    # A successful feed removes withdrawn tags. Never extend the lifetime of
    # a cached pair just because the menu was opened again.
    retained = {}
    for tag in tags:
        saved = cache.get(tag)
        if saved and time.monotonic() - saved.fetched >= PICKER_CACHE_SECONDS:
            saved = None
        pair = saved
        if online and (refresh or not saved):
            try:
                raw = picker_read(deadline, metadata, NAME, LIMIT, tag)
                sig = picker_read(deadline, metadata, NAME + '.sig', 64, tag)
                pair = CachedManifest(time.monotonic(), raw, sig)
            except UpdateError as exc:
                code = str(exc)
                if code == 'limited':
                    warning, online = 'limited', False
                elif code == 'offline':
                    warning = 'offline'
                else:
                    # Older releases can predate the updater. A live rejection
                    # must never fall back to an old copy of that document.
                    if code != 'missing' or saved:
                        warning = warning or 'verification'
                    continue
        if pair is None:
            continue
        try:
            item = authenticate(pair.raw, pair.signature, key, edition, source_tag=tag,
                                allow_preview=include_prereleases)
        except UpdateError as exc:
            if str(exc) == 'openssl':
                warning = 'openssl'
                break
            if str(exc) not in ('edition', 'channel', 'expired'):
                warning = warning or 'verification'
            continue
        retained[tag] = pair
        # Atom has no pre-release flag. Treat numeric builds ahead of Latest
        # just as cautiously as an explicitly signed preview.
        early = channel_for(item.version) == 'preview' or not stable or item.number > stable.number
        if early and not include_prereleases:
            continue
        previous = entries.setdefault(item.number, Choice(item, early))
        if previous.release.digest != item.digest:
            cache.clear()
            raise UpdateError('conflict')
    cache.clear()
    cache.update(retained)
    # 1.0.4 and 1.0.5 cannot get back through GitHub's current release tags.
    choices = [entries[n] for n in sorted(entries, reverse=True)
               if n != current and n >= order('1.0.6', 1)]
    choices.sort(key=lambda choice: choice.release.source_tag is not None)
    if missing_edition and not warning:
        warning = 'edition'
    if warning and not choices:
        raise UpdateError(warning)
    return VersionList(choices[:MAX_CHOICES], warning)


def selected_release(key, edition, choice):
    """Reconfirm the exact offer even if Latest or a tag changed while browsing."""
    tag = choice.release.source_tag
    raw = metadata(NAME, LIMIT, tag)
    sig = metadata(NAME + '.sig', 64, tag)
    item = authenticate(raw, sig, key, edition, source_tag=tag, allow_preview=choice.prerelease)
    require(item == choice.release, 'selection')
    return item, raw, sig


def _tagged_metadata(tags, connections, stable):
    """Fetch independent tags in bounded groups. Never speculate on an AppImage."""
    limited = threading.Event()

    def read(tag):
        require(not limited.is_set(), 'limited')
        try:
            raw = metadata(NAME, LIMIT, tag, connections=connections)
            if stable and raw == stable[1]:
                return raw, None
            require(not limited.is_set(), 'limited')
            return raw, metadata(NAME + '.sig', 64, tag, connections=connections)
        except UpdateError as exc:
            if str(exc) == 'limited':
                limited.set()
            raise

    for start in range(0, len(tags), MAX_PARALLEL):
        group = tags[start:start + MAX_PARALLEL]
        yield from zip(group, _batch(read, group))


def latest(key, edition, *, include_prereleases=False, current=None, connections=None):
    with (nullcontext(connections) if connections else CheckConnections()) as session:
        return _latest(key, edition, include_prereleases, current, session)


def _latest(key, edition, include_prereleases, current, connections):
    if not include_prereleases:
        return stable_release(key, edition, connections=connections)
    best = None
    failure = None
    try:
        best = stable_release(key, edition, connections=connections)
        # A tester finishing this cycle should see its stable release even
        # when the first preview for the next cycle is already on GitHub.
        if current and current[3] != STAGES.index(None) and best[0].number > current:
            return best
    except UpdateError as exc:
        if str(exc) not in ('missing', 'edition', 'expired', 'channel'):
            raise
        failure = exc
    try:
        tags = atom_tags(connections=connections)
    except UpdateError as exc:
        if not best and str(failure) == 'missing' and str(exc) == 'feed':
            raise failure
        if best and (current is None or best[0].number > current):
            return best
        if str(exc) in ('offline', 'limited'):
            raise
        raise UpdateError('feed') from exc
    # An Atom entry can describe an older release, a pre-release or a bare tag.
    # Compare only authenticated builds, never feed dates or title text.
    for tag, result in _tagged_metadata(tags, connections, best):
        try:
            raw, signature = result.result()
            if signature is None or (best and raw == best[1]):
                continue
            item = authenticate(raw, signature, key, edition, source_tag=tag, allow_preview=True)
        except UpdateError as exc:
            if str(exc) in ('limited', 'offline'):
                if not best or (current is not None and best[0].number <= current):
                    raise
                break
            if not best and str(failure) in ('missing', 'channel') and str(exc) != 'missing':
                # A real preview with bad metadata deserves its own error even
                # when the project has never published a stable release.
                failure = exc
            continue
        if not best or item.number > best[0].number:
            best = item, raw, signature
    if not best:
        raise failure
    return best


def download(release, output, progress, *, connections=None):
    # Report the authenticated target even while waiting for the first bytes.
    progress(release, 0)
    digest = hashlib.sha256()
    received = 0
    deadline = time.monotonic() + 600
    next_report = 0
    with response(release.url, release.size, exact=True, missing='asset_missing', connections=connections) as reply:
        while True:
            require(time.monotonic() < deadline, 'offline')
            chunk = reply.read1(min(128 * 1024, release.size - received + 1))
            if not chunk:
                break
            received += len(chunk)
            require(received <= release.size, 'corrupt')
            digest.update(chunk)
            try:
                output.write(chunk)
            except OSError as exc:
                raise UpdateError('storage') from exc
            now = time.monotonic()
            if now >= next_report or received == release.size:
                progress(release, received)
                next_report = now + 0.2
    require(received == release.size and digest.hexdigest() == release.digest, 'corrupt')
