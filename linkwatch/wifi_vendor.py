"""Look up public MAC prefixes locally. Never send or cache observed addresses."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from .systemtools import plain

HWDB = ('/usr/lib/udev/hwdb.d/20-OUI.hwdb', '/lib/udev/hwdb.d/20-OUI.hwdb')
IEEE = ('/usr/share/hwdata/oui.txt', '/usr/share/ieee-data/oui.txt',
        '/usr/share/ieee-data/mam.txt', '/usr/share/ieee-data/oui36.txt',
        '/usr/share/misc/oui.txt')
_MAC = re.compile(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}')
_SYSTEMD = re.compile(r'^OUI:([0-9A-F]{6,9})\*\r?\n[ \t]+ID_OUI_FROM_DATABASE=([^\r\n]+)', re.M)
_IEEE = re.compile(r'^(?:([0-9A-F-]{8})[ \t]+\(hex\)[^\n]*\n)?'
                   r'([0-9A-F]{6,9})(?:-([0-9A-F]{6}))?[ \t]+\(base 16\)[ \t]+([^\r\n]+)', re.M)


def _read(filename):
    try:
        with Path(filename).open('rb') as source:
            data = source.read(16 * 1024 * 1024 + 1)
            if len(data) <= 16 * 1024 * 1024:
                return data.decode('utf-8', errors='replace')
    except OSError:
        pass
    return ''


def _ieee(text):
    for prefix, start, end, name in _IEEE.findall(text):
        if end:
            # MA-M and MA-S files give a 24-bit prefix and a range below it.
            length = {0xfffff: 1, 0xfff: 3}.get(int(end, 16) - int(start, 16))
            if not prefix or not length or start[:length] != end[:length]:
                continue
            start = prefix.replace('-', '') + start[:length]
        yield start, name


@lru_cache(maxsize=1)
def registry():
    """Load the systemd OUI table once in the window's worker, with hwdata/IEEE fallbacks."""
    result = {}
    for source in HWDB:
        for prefix, name in _SYSTEMD.findall(_read(source)):
            result[prefix] = name
        if result:
            break
    if not result:
        for source in IEEE:
            for prefix, name in _ieee(_read(source)):
                result.setdefault(prefix, name)
    return result


def vendor(bssid):
    """Prefer 36 and 28 bit assignments over a shared 24 bit prefix."""
    address = bssid.upper()
    if not _MAC.fullmatch(address) or int(address[:2], 16) & 3 or address == '00:00:00:00:00:00':
        return ''
    compact = address.replace(':', '')
    names = registry()
    for size in (9, 7, 6):
        name = names.get(compact[:size])
        if name:
            return '' if name.casefold() in ('private', 'ieee registration authority') else plain(name, 160)
    return ''
