"""NetworkManager Wi-Fi observations and validated, explicit user choices.

SSID bytes are the identity. Human-readable labels are never command arguments.
No scanning, authentication or other system access takes place in this module.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .systemtools import RequestError

NM = 'org.freedesktop.NetworkManager'
ROOT = '/org/freedesktop/NetworkManager'
DEVICE = NM + '.Device'
WIRELESS = DEVICE + '.Wireless'
AP = NM + '.AccessPoint'
ACTIVE = NM + '.Connection.Active'
PROFILE = NM + '.Settings.Connection'
WIFI = '802-11-wireless'
SECURITY = WIFI + '-security'
METERED = ('Automatic', 'Metered', 'Unmetered')
BANDS = ('2.4 GHz', '5 GHz', '6 GHz', '60 GHz')
CHANGED = 'The adapter, connection or access point changed. Refresh and select it again.'
MALFORMED = 'NetworkManager returned an incomplete response. Refresh and try again.'
MAX_AGE = 120
PSK, EAP, SAE, OWE, TRANSITION, SUITE_B = 0x100, 0x200, 0x400, 0x800, 0x1000, 0x2000


class WifiError(RequestError):
    """Message safe for display. Never include raw output from a system tool."""


def require(condition, reason=MALFORMED):
    if not condition:
        raise WifiError(reason)


def valid_path(path, kind):
    return isinstance(path, str) and re.fullmatch(ROOT + '/' + kind + r'/[0-9]{1,12}', path) is not None


def _octets(value):
    require(isinstance(value, list) and len(value) <= 32 and
            all(type(x) is int and 0 <= x <= 255 for x in value))
    return bytes(value)


def mac(value):
    if isinstance(value, list):
        value = _octets(value).hex(':')
    require(isinstance(value, str) and re.fullmatch(r'(?:[A-Fa-f0-9]{2}:){5}[A-Fa-f0-9]{2}', value)
            and not int(value[:2], 16) & 1 and value != '00:00:00:00:00:00')
    return value.upper()


def label(ssid):
    if not ssid or not any(ssid):
        return 'Hidden network'
    try:
        name = ssid.decode('utf-8')
        if name.isprintable() and name == name.strip():
            return name
    except UnicodeDecodeError:
        pass
    return 'Hex · ' + ssid.hex().upper()


def channel(freq):
    """Return band and channel for centre frequency in MHz."""
    if freq == 2484:
        return BANDS[0], 14
    if 2412 <= freq <= 2472 and not (freq - 2407) % 5:
        return BANDS[0], (freq - 2407) // 5
    if 4910 <= freq <= 4980 and not freq % 5:
        return '4.9 GHz', (freq - 4000) // 5
    if 5000 < freq <= 5895 and not freq % 5:
        return BANDS[1], (freq - 5000) // 5
    if freq == 5935:
        return BANDS[2], 2
    if 5955 <= freq <= 7115 and not freq % 5:
        return BANDS[2], (freq - 5950) // 5
    if 58320 <= freq <= 70200 and not (freq - 56160) % 2160:
        return BANDS[3], (freq - 56160) // 2160
    return 'Other', 0


@dataclass(frozen=True)
class Point:
    path: str
    ssid: bytes
    bssid: str
    signal: int | None
    freq: int
    seen: int
    flags: int = 0
    wpa: int = 0
    rsn: int = 0
    mode: int = 2
    max_rate: int = 0
    dbm: float | None = None

    def strength(self, mode):
        percent = f'{self.signal}%' if self.signal is not None else '—%'
        power = f'{self.dbm:.0f} dBm' if self.dbm is not None else '— dBm'
        return power if mode == 'dbm' or self.signal is None else (percent + ' · ' + power if mode == 'both' else percent)

    @property
    def name(self):
        return label(self.ssid)

    @property
    def key(self):
        return self.ssid, self.bssid

    @property
    def identity(self):
        # A change to the AP's security after Review invalidates the selection.
        return self.path, self.key, self.flags, self.wpa, self.rsn, self.mode

    @property
    def band(self):
        return channel(self.freq)[0]

    @property
    def security(self):
        if self.rsn & SUITE_B:
            return 'WPA3 Enterprise'
        if (self.rsn | self.wpa) & EAP:
            return 'Enterprise'
        if self.rsn & SAE:
            return 'WPA2/3' if self.rsn & PSK else 'WPA3'
        if self.rsn & (OWE | TRANSITION):
            return 'Enhanced open'
        if self.rsn & PSK:
            return 'WPA2'
        if self.wpa & PSK:
            return 'WPA'
        if self.wpa or self.rsn:
            return 'Unknown'
        return 'Legacy privacy' if self.flags & 1 else 'Open'

    @property
    def new_auth(self):
        # Do not guess an enterprise identity or silently fall back to open.
        return {'WPA2': 'wpa-psk', 'WPA2/3': 'sae', 'WPA3': 'sae',
                'Enhanced open': 'owe', 'Open': 'open'}.get(self.security, '')

    def recent(self, now):
        return self.seen >= 0 and -2 <= now - self.seen <= MAX_AGE


@dataclass(frozen=True)
class Radio:
    path: str
    name: str
    state: int
    unavailable: str
    scanned: int  # LastScan in CLOCK_BOOTTIME milliseconds
    active_ap: str
    connection: str
    profile: str
    profiles: tuple[str, ...]
    points: tuple[Point, ...]
    skipped: int = 0
    manager: str = 'NetworkManager'
    unmanaged: bool = False

    @property
    def current(self):
        return next((p for p in self.points if self.active_ap == p.path), None)

    @property
    def identity(self):
        return (self.manager, self.path, self.name, self.connection, self.profile, self.active_ap,
                self.current.identity if self.current else None, self.state)

    def select(self, point):
        same = [p for p in self.points if p.bssid == point.bssid]
        require(len(same) == 1 and same[0].identity == point.identity, CHANGED)
        return same[0]

    def shared_channels(self, now):
        """Count distinct BSSIDs on the same known band and primary channel.

        Use the full radio inventory, so searching for one AP won't hide a
        neighbour. An active association is evidence even with an old scan.
        """
        groups, keys = {}, {}
        for point in self.points:
            if not point.recent(now) and not (self.state == 100 and point.path == self.active_ap):
                continue
            key = channel(point.freq)
            if key[1]:
                keys[point.path] = key
                groups.setdefault(key, set()).add(point.bssid)
        return {path: len(groups[key]) for path, key in keys.items() if len(groups[key]) > 1}


@dataclass(frozen=True)
class Config:
    name: str
    auto: bool
    priority: int
    metered: int
    pin: str

    def changes(self, old, point):
        require(isinstance(self.name, str) and type(self.auto) is bool and
                type(self.priority) is int and -999 <= self.priority <= 999
                and type(self.metered) is int and self.metered in range(3)
                and self.pin in ('', old.pin, point.bssid), 'Check the saved network options.')
        if self.name != old.name:
            require(0 < len(self.name) <= 96 and self.name == self.name.strip()
                    and self.name.isprintable() and self.name[0] not in '+-',
                    'Use a printable profile name of up to 96 characters without leading signs or spaces.')
        return tuple((key, new) for key, new, prior in (
            ('connection.id', self.name, old.name),
            ('connection.autoconnect', 'yes' if self.auto else 'no', 'yes' if old.auto else 'no'),
            ('connection.autoconnect-priority', str(self.priority), str(old.priority)),
            ('connection.metered', ('unknown', 'yes', 'no')[self.metered], ('unknown', 'yes', 'no')[old.metered]),
            (WIFI + '.bssid', self.pin, old.pin)) if new != prior)


@dataclass(frozen=True)
class Profile:
    path: str
    uuid: str
    ssid: bytes
    auth: str
    config: Config
    transient: bool
    active_elsewhere: bool
    ipv4: str
    ipv6: str

    def matches(self, point):
        return self.ssid == point.ssid and (not self.config.pin or self.config.pin == point.bssid) and {
            'open': point.security == 'Open',
            'owe': point.security == 'Enhanced open',
            'sae': bool(point.rsn & SAE),
            'wpa-psk': bool(point.rsn & PSK),
            'wpa-eap': bool(point.rsn & EAP),
            'wpa-eap-suite-b-192': bool(point.rsn & SUITE_B),
        }.get(self.auth, False)


@dataclass(frozen=True)
class Target:
    radio: Radio
    point: Point
    profiles: tuple[Profile, ...]
    incomplete: bool = False
    service: str = ''

    @property
    def connected(self):
        return self.point.path == self.radio.active_ap and self.radio.state == 100

    def check(self, action, profile, now):
        require(action in ('Connect', 'Disconnect', 'Edit', 'Forget'), 'Choose an available action.')
        require(not self.radio.unavailable, self.radio.unavailable)
        self.radio.select(self.point)
        if action == 'Disconnect':
            require(self.connected and (self.radio.manager != 'NetworkManager' or
                                        valid_path(self.radio.connection, 'ActiveConnection')), CHANGED)
            return
        require(profile is None or profile in self.profiles, CHANGED)
        if self.radio.manager != 'NetworkManager':
            require(self.service, 'The manager has no matching network with this name and security. Refresh first.')
            if action == 'Connect':
                require(not self.connected and self.radio.state in (30, 100), CHANGED)
                require(self.point.mode == 2 and any(self.point.ssid) and self.point.recent(now),
                        'Choose a recently seen named access point.')
                require(self.radio.manager != 'wpa_supplicant' or profile,
                        'Configure the network in wpa_supplicant first.')
                require(not self.radio.current or self.radio.current.ssid != self.point.ssid,
                        'This manager already has the network connected and chooses the access point itself.')
            else:
                require(profile, 'Choose a saved network.')
                if action == 'Forget':
                    require(not profile.active_elsewhere and self.radio.profile != profile.path,
                            'Disconnect this network on all adapters first.')
            return
        if action == 'Connect':
            require(not self.connected, 'This access point is already connected.')
            require(self.radio.state in (30, 100, 120), 'Wait for the current connection attempt to finish.')
            require(self.point.mode == 2 and any(self.point.ssid),
                    'Use system Wi-Fi settings for a hidden network or a non-infrastructure connection.')
            require(self.point.recent(now), 'This access point could be out of range. Scan again.')
            if profile:
                require(profile.matches(self.point), 'Check this profile’s security and BSSID restriction.')
                require(not profile.active_elsewhere, 'This profile is active on a different adapter.')
            else:
                require(self.point.new_auth, 'Configure a compatible profile in the system Wi-Fi settings first.')
        else:
            require(profile is not None and not profile.transient, 'Choose a saved profile.')
            if action == 'Forget':
                require(profile.path != self.radio.profile and not profile.active_elsewhere,
                        'Disconnect this profile before forgetting it.')


def _props(attrs):
    require(isinstance(attrs, dict))
    return {k: v['data'] for k, v in attrs.items() if isinstance(v, dict) and 'data' in v}


def _point(path, attrs):
    p = _props(attrs)
    require(valid_path(path, 'AccessPoint'))
    values = [p.get(key) for key in ('Strength', 'Frequency', 'LastSeen', 'Flags', 'WpaFlags', 'RsnFlags', 'Mode')]
    require(all(type(n) is int and -1 <= n <= 2**32-1 for n in values)
            and 0 <= values[0] <= 100 and 0 < values[1] < 100000 and min(values[3:]) >= 0)
    rate = p.get('MaxBitrate', 0)
    return Point(path, _octets(p.get('Ssid')), mac(p.get('HwAddress')), *values,
                 rate if type(rate) is int and 0 < rate < 2**32 else 0)


def radios(objects):
    """Read one consistent ObjectManager result. Never merge matching SSIDs."""
    require(isinstance(objects, dict) and ROOT in objects)
    root = _props(objects[ROOT].get(NM))
    result = []
    for path, obj in objects.items():
        if not valid_path(path, 'Devices') or WIRELESS not in obj:
            continue
        d, w = _props(obj.get(DEVICE)), _props(obj[WIRELESS])
        name, state = d.get('Interface'), d.get('State')
        if d.get('DeviceType') != 2 or not isinstance(name, str) or not name.isprintable():
            continue
        active, connection = w.get('ActiveAccessPoint', '/'), d.get('ActiveConnection', '/')
        profile = _props(objects.get(connection, {}).get(ACTIVE, {})).get('Connection', '/')
        profiles = list(dict.fromkeys([profile, *d.get('AvailableConnections', [])]))
        reason = ''
        if not root.get('WirelessHardwareEnabled'):
            reason = 'The wireless hardware switch is off. Check the device or airplane mode.'
        elif not root.get('WirelessEnabled'):
            reason = 'Wi-Fi is off. Enable it in system settings to scan.'
        elif not d.get('Managed') or state == 10:
            reason = 'This interface is not managed by NetworkManager.'
        elif state in (0, 20):
            reason = 'This interface is unavailable. Check the driver and radio switch.'
        elif w.get('Mode') in (1, 3, 4):
            reason = 'Wi-Fi is in ad-hoc, hotspot or mesh mode. Use system settings.'
        points, skipped = [], 0
        for key in dict.fromkeys([active, *w.get('AccessPoints', [])]):
            if key == '/':
                continue
            try:
                points.append(_point(key, objects.get(key, {}).get(AP, {})))
            except WifiError:
                skipped += 1
        require(type(state) is int and type(w.get('LastScan', -1)) is int)
        unmanaged = d.get('Managed') is False or ('Managed' not in d and state == 10)
        result.append(Radio(path, name, state, reason, w.get('LastScan', -1), active, connection,
                            profile, tuple(s for s in profiles if valid_path(s, 'Settings')), tuple(points), skipped,
                            unmanaged=unmanaged))
    return tuple(sorted(result, key=lambda r: r.name))


def saved_profile(path, settings, objects, radio):
    """GetSettings excludes secrets. Only retain fields needed for this interface."""
    require(valid_path(path, 'Settings') and path in radio.profiles)
    c = _props(settings.get('connection'))
    if c.get('type') != WIFI or c.get('interface-name', radio.name) != radio.name:
        return None
    w = _props(settings.get(WIFI))
    if w.get('mode', 'infrastructure') != 'infrastructure':
        return None
    sec = _props(settings.get(SECURITY, {}))
    auth = sec.get('key-mgmt', 'unknown' if SECURITY in settings or w.get('security') else 'open')
    raw = _props(objects.get(path, {}).get(PROFILE))
    key, name = c.get('uuid'), c.get('id')
    require(isinstance(key, str) and re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', key)
            and isinstance(name, str) and name.isprintable() and len(name) <= 256 and isinstance(auth, str))
    config = Config(name, c.get('autoconnect', True), c.get('autoconnect-priority', 0),
                    c.get('metered', 0), mac(w['bssid']) if w.get('bssid') else '')
    require(type(config.auto) is bool and type(config.priority) is int and type(config.metered) is int
            and config.metered in range(3))
    other = any(_props(entry[ACTIVE]).get('Connection') == path
                for k, entry in objects.items() if ACTIVE in entry and k != radio.connection)
    return Profile(path, key, _octets(w.get('ssid')), auth, config,
                   bool(raw.get('Unsaved', True) or raw.get('Flags', 0)), other,
                   _props(settings.get('ipv4', {})).get('method', '—'),
                   _props(settings.get('ipv6', {})).get('method', '—'))
