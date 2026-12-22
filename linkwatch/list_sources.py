"""User-supplied indicator lists. Configuration is data, never a path or command."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import os
import re
import stat
from urllib.parse import urlsplit

from .firewall import FirewallError, require

FEEDS = {
    'ips': ('IPsum · level 3', '/stamparm/ipsum/master/levels/3.txt'),
    'domains': ('ShadowWhisperer · Malware', '/ShadowWhisperer/BlockLists/master/Lists/Malware'),
    'hagezi_ips': ('HaGeZi · TIF IPv4', '/hagezi/dns-blocklists/main/ips/tif.txt'),
    'hagezi_domains': ('HaGeZi · TIF Mini', '/hagezi/dns-blocklists/main/wildcard/tif.mini-onlydomains.txt'),
}
TYPES = {'ips': 'IP addresses and networks', 'domains': 'Domains and hostnames', 'apps': 'Application names'}
MAX_LISTS = 16
MAX_TEXT = 512 * 1024
MAX_TOTAL = 2 * MAX_TEXT
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')


def domain(value, *, host=False):
    if not isinstance(value, str) or len(value) > 254 or not value.isprintable():
        return ''
    try:
        name = value.removesuffix('.').lower()
        if not name.isascii():
            name = name.encode('idna').decode('ascii')
        labels = name.split('.')
        if (len(name) <= 253 and (host or len(labels) > 1) and not labels[-1].isdigit()
                and all(LABEL.fullmatch(label) for label in labels)):
            return name
    except UnicodeError:
        pass
    return ''


def public_url(url):
    """Accept only a direct, anonymous, standard-port HTTPS text resource."""
    message = 'Use a public https:// host and path without credentials, a query or a fragment.'
    require(isinstance(url, str) and 0 < len(url) <= 2048 and all('!' <= ch <= '~' for ch in url)
            and not any(ch in url for ch in ('?', '#', '@', '\\')), message)
    try:
        parts = urlsplit(url)
        host = domain(parts.hostname)
        require(parts.scheme == 'https' and host and parts.netloc.lower() in (host, host + ':443')
                and not host.endswith(('.localhost', '.local', '.internal', '.home.arpa'))
                and parts.path.startswith('/') and not parts.path.startswith('//'), message)
    except ValueError:
        raise FirewallError(message) from None
    return host, parts.path


@dataclass(frozen=True)
class CustomList:
    name: str
    kind: str
    text: str = ''
    url: str = ''
    enabled: bool = True
    trusted: bool = False

    def __post_init__(self):
        require(isinstance(self.name, str) and 0 < len(self.name) <= 48
                and self.name.isprintable() and self.name.strip() == self.name,
                'Use a list name with 1–48 printable characters.')
        require(isinstance(self.kind, str) and self.kind in TYPES and type(self.enabled) is bool
                and type(self.trusted) is bool,
                'Check the list type and selection.')
        require(isinstance(self.text, str) and isinstance(self.url, str) and bool(self.text) != bool(self.url),
                'Enter a list or a public HTTPS address.')
        if self.url:
            require(self.kind != 'apps', 'Application names are local only.')
            public_url(self.url)
        else:
            require(len(self.text.encode('utf-8')) <= MAX_TEXT, 'Use up to 512 KiB of text per list.')

    @property
    def key(self):
        # The type suffix is also how the observer selects the correct matcher.
        value = '\0'.join((self.name, self.kind, self.url))
        return 'user_' + sha256(value.encode()).hexdigest() + '_' + self.kind


def trusted_feeds(values):
    require(isinstance(values, (tuple, list)) and len(values) <= len(FEEDS)
            and all(type(key) is str and key in FEEDS for key in values)
            and len(set(values)) == len(values), 'Invalid built-in list classifications.')
    return tuple(values)


def validate_lists(items):
    require(isinstance(items, tuple) and len(items) <= MAX_LISTS, f'Use up to {MAX_LISTS} custom lists.')
    seen = {label.casefold() for label, _ in FEEDS.values()}
    total = 0
    for item in items:
        require(isinstance(item, CustomList), 'Invalid custom list.')
        require(item.name.casefold() not in seen, 'Choose a unique list name.')
        seen.add(item.name.casefold())
        total += len(item.text.encode('utf-8'))
    require(total <= MAX_TOTAL, 'Use up to 1 MiB in total for pasted or imported lists.')
    return items


def from_settings(data):
    require(type(data) is list and len(data) <= MAX_LISTS, 'Invalid custom lists.')
    try:
        return validate_lists(tuple(CustomList(**item) for item in data))
    except TypeError:
        raise FirewallError('Invalid custom list fields.') from None


def import_text(path: Path):
    # A file picker imports a copy. No file path is retained or re-opened.
    try:
        require(stat.S_ISREG(path.lstat().st_mode), 'Choose a regular text file.')
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY), 'rb') as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode), 'Choose a regular text file.')
            data = stream.read(MAX_TEXT + 1)
            require(len(data) <= MAX_TEXT, 'Choose a text file up to 512 KiB.')
            return data.decode('utf-8-sig')
    except (OSError, UnicodeError):
        raise FirewallError('Could not read that UTF-8 text file.') from None
