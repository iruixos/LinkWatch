"""Discover LinkWatch releases on GitHub and verify signed AppImages with OpenSSL."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import http.client
import json
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import time
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.etree import ElementTree

ROOT = 'https://github.com/iruixos/LinkWatch/releases'
HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
EDITIONS = ('x86_64-system-qt', 'x86_64-v3', 'x86_64')
LIMIT = 65536
MAX_SIZE = 512 * 1024 * 1024
NAME = 'updates-v1.json'
ATOM = '{http://www.w3.org/2005/Atom}'
ATOM_LIMIT = 1024 * 1024
MAX_ENTRIES = 5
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
    # A pre-release candidate uses only a tag discovered from this repository.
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
        try:
            result = subprocess.run(['/usr/bin/openssl', 'pkeyutl', '-verify', '-pubin', '-inkey', key,
                                     '-rawin', '-in', message, '-sigfile', proof],
                                    capture_output=True, stdin=subprocess.DEVNULL, timeout=8)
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
            chosen = Release(version, rev, size, digest, name, source_tag)
    require(chosen, 'edition')
    return chosen


@contextmanager
def response(url, maximum, *, exact=False, missing='missing'):
    """HTTPS only, with a bounded set of GitHub asset redirects and no ambient credentials."""
    for _ in range(5):
        parsed = urlsplit(url)
        require(parsed.scheme == 'https' and parsed.netloc in HOSTS and not parsed.fragment, 'redirect')
        path = parsed.path + ('?' + parsed.query if parsed.query else '')
        conn = http.client.HTTPSConnection(parsed.hostname, timeout=15, context=ssl.create_default_context())
        try:
            conn.request('GET', path, headers={'User-Agent': 'LinkWatch-Updater', 'Accept-Encoding': 'identity'})
            with conn.getresponse() as reply:
                if reply.status in (301, 302, 303, 307, 308):
                    location = reply.getheader('Location')
                    require(location and len(location) <= 8192, 'redirect')
                    url = urljoin(url, location)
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
                return
        except (OSError, http.client.HTTPException) as exc:
            raise UpdateError('offline') from exc
        finally:
            conn.close()
    raise UpdateError('redirect')


def read_small(url, limit, missing):
    with response(url, limit, missing=missing) as reply:
        raw = bytearray()
        deadline = time.monotonic() + 30
        while len(raw) <= limit:
            chunk = reply.read1(limit + 1 - len(raw))
            if not chunk:
                break
            require(time.monotonic() < deadline, 'offline')
            raw.extend(chunk)
        require(len(raw) <= limit)
        return bytes(raw)


def metadata(leaf, limit, source_tag=None):
    missing = 'signature_missing' if leaf == NAME + '.sig' else 'missing'
    return read_small(asset_url(leaf, source_tag), limit, missing)


def atom_tags(limit=MAX_ENTRIES):
    """Discover bounded, same-repository release links. Titles and notes are untrusted."""
    raw = read_small(ROOT + '.atom', ATOM_LIMIT, 'feed')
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


def stable_release(key, edition):
    for attempt in range(2):
        try:
            raw = metadata(NAME, LIMIT)
            signature = metadata(NAME + '.sig', 64)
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
    try:
        stable, _, _ = stable_release(key, edition)
    except UpdateError as exc:
        if not include_prereleases or str(exc) not in ('missing', 'edition', 'expired', 'channel'):
            raise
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


def latest(key, edition, *, include_prereleases=False, current=None):
    if not include_prereleases:
        return stable_release(key, edition)
    best = None
    failure = None
    try:
        best = stable_release(key, edition)
    except UpdateError as exc:
        if str(exc) not in ('missing', 'edition', 'expired', 'channel'):
            raise
        failure = exc
    try:
        tags = atom_tags()
    except UpdateError as exc:
        if best and (current is None or best[0].number > current):
            return best
        raise UpdateError('feed') from exc
    # An Atom entry can describe an older release, a pre-release or a bare tag.
    # Compare only authenticated builds, never feed dates or title text.
    for tag in tags:
        try:
            raw = metadata(NAME, LIMIT, tag)
            if best and raw == best[1]:
                continue
            signature = metadata(NAME + '.sig', 64, tag)
            item = authenticate(raw, signature, key, edition, source_tag=tag, allow_preview=True)
        except UpdateError as exc:
            if str(exc) in ('limited', 'offline'):
                if not best or (current is not None and best[0].number <= current):
                    raise
                break
            continue
        if not best or item.number > best[0].number:
            best = item, raw, signature
    if not best:
        raise failure
    return best


def download(release, output, progress):
    digest = hashlib.sha256()
    received = 0
    deadline = time.monotonic() + 600
    next_report = 0
    with response(release.url, release.size, exact=True, missing='asset_missing') as reply:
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
                progress(received, release.size)
                next_report = now + 0.2
    require(received == release.size and digest.hexdigest() == release.digest, 'corrupt')
