"""Read the signed, stable LinkWatch AppImage feed using only Python and OpenSSL."""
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
from urllib.parse import urljoin, urlsplit

ROOT = 'https://github.com/iruixos/LinkWatch/releases'
HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
EDITIONS = ('x86_64-system-qt', 'x86_64-v3', 'x86_64')
LIMIT = 65536
MAX_SIZE = 512 * 1024 * 1024
NAME = 'updates-v1.json'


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
    require(isinstance(version, str) and re.fullmatch(r'(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}', version))
    require(type(revision) is int and 1 <= revision < 10**9)
    return (*map(int, version.split('.')), revision)


def suffix(revision):
    return '' if revision == 1 else f'-r{revision}'


@dataclass(frozen=True)
class Release:
    version: str
    revision: int
    size: int
    digest: str
    url: str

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


def authenticate(raw, signature, key, edition):
    verify_signature(raw, signature, key)
    try:
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise UpdateError('invalid') from exc
    require(type(doc) is dict and set(doc) == {
        'schema', 'app', 'platform', 'channel', 'version', 'tag', 'expires', 'targets'})
    require(type(doc['schema']) is int and doc['schema'] == 1 and doc['app'] == 'LinkWatch'
            and doc['channel'] == 'stable' and doc['platform'] == 'linux-appimage')
    require(type(doc['expires']) is int and doc['expires'] > time.time(), 'expired')
    version, tag = doc['version'], doc['tag']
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
            chosen = Release(version, rev, size, digest, f'{ROOT}/download/{tag}/{name}')
    require(tag == 'v' + version + suffix(max(t['revision'] for t in targets)))
    require(chosen, 'edition')
    return chosen


@contextmanager
def response(url, maximum, *, exact=False):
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
                    raise UpdateError('missing')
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


def metadata(leaf, limit):
    with response(f'{ROOT}/latest/download/{leaf}', limit) as reply:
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


def latest(key, edition):
    for attempt in range(2):
        try:
            raw = metadata(NAME, LIMIT)
            signature = metadata(NAME + '.sig', 64)
            return authenticate(raw, signature, key, edition), raw, signature
        except UpdateError as exc:
            if attempt or str(exc) not in ('offline', 'signature'):
                raise
            time.sleep(1)


def download(release, output, progress):
    digest = hashlib.sha256()
    received = 0
    deadline = time.monotonic() + 600
    next_report = 0
    with response(release.url, release.size, exact=True) as reply:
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
