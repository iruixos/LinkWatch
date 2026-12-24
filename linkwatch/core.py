"""Read-only Linux interface observation and persistent event handling.

No Qt dependency, root access, network probes, or network configuration changes.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import tempfile
import time
from bisect import bisect_left
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from heapq import merge
from itertools import groupby, islice
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from .firewall import ADMIN_MINUTES, DEFAULT_ADMIN_MINUTES
from .list_sources import CustomList, from_settings, trusted_feeds, validate_lists
from .appearance import ACCENTS, DEFAULT_HIGHLIGHT, THEME_NAMES, UI_STYLES, valid_highlight

if TYPE_CHECKING:
    from .neighbors import NeighborSnapshot

VERSION = '1.1.0-beta.18'
IS_BETA = '-beta.' in VERSION
APP = 'iruixos LinkWatch Beta' if IS_BETA else 'iruixos LinkWatch'
# A separate beta download has its own settings, event database and login
# entry. A signed update of an existing AppImage keeps its original profile.
SIDE_BETA = IS_BETA and not (os.environ.get('APPIMAGE') and os.environ.get('LINKWATCH_UPDATE_FD')
                             and os.environ.pop('LINKWATCH_IN_PLACE_BETA', '') == '1')
PROFILE = 'iruixos-linkwatch-beta' if SIDE_BETA else 'iruixos-linkwatch'
WIFI_SIGNAL_MODES = ('percent', 'dbm', 'both')
WIFI_DISTANCE_UNITS = ('m', 'ft', 'off')
UPDATE_INTERVALS = (0, 1, 6, 12, 24)  # Hours after a check. Zero means startup only.
SYS_NET = Path('/sys/class/net')
SYS_MODULE = Path('/sys/module')
BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
ERROR_COUNTERS = ('rx_errors', 'tx_errors', 'rx_crc_errors', 'rx_frame_errors',
                  'rx_length_errors', 'rx_fifo_errors', 'rx_missed_errors',
                  'tx_carrier_errors', 'tx_aborted_errors', 'tx_fifo_errors',
                  'tx_heartbeat_errors', 'tx_window_errors', 'collisions')
DROP_COUNTERS = ('rx_dropped', 'tx_dropped')
CARRIER_COUNTERS = ('carrier_changes', 'carrier_up_count', 'carrier_down_count')
TRAFFIC_COUNTERS = ('rx_bytes', 'tx_bytes', 'rx_packets', 'tx_packets')


def xdg(env: str, default: str) -> Path:
    value = os.environ.get(env)
    return Path(value).expanduser() if value and Path(value).is_absolute() else Path.home() / default


def diagnostic_env() -> dict[str, str]:
    """Desktop sessions sometimes leave the distribution's sbin tools off PATH."""
    paths = [p for p in os.get_exec_path() if os.path.isabs(p)]
    paths.extend(directory for directory in ('/usr/sbin', '/sbin', '/usr/bin', '/bin') if directory not in paths)
    return dict(os.environ, LC_ALL='C', PATH=os.pathsep.join(paths))


def config_dir() -> Path:
    return xdg('XDG_CONFIG_HOME', '.config') / PROFILE


def state_dir() -> Path:
    return xdg('XDG_STATE_HOME', '.local/state') / PROFILE


def boot_id() -> str:
    return BOOT_ID.read_text().strip().replace('-', '')


def read_text(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return None


def number(path: Path, base: int = 10) -> int | None:
    try:
        return int(read_text(path) or '', base)
    except ValueError:
        return None


def list_adapters(root: Path = SYS_NET) -> list[str]:
    try:
        # Hardware interfaces first; keep virtual devices available as well.
        return sorted((p.name for p in root.iterdir() if p.name != 'lo'),
                      key=lambda n: (not (root / n / 'device').exists(), n))
    except OSError:
        return []


def valid_iface(name: str) -> bool:
    # Linux interface names are <= 15 bytes and cannot contain a slash or colon.
    return bool(isinstance(name, str) and name and name not in {'.', '..'}
                and not re.search(r'[\ud800-\udfff]', name) and len(name.encode()) <= 15
                and not any(c.isspace() or c in '/:\x00' for c in name))


def wireless_device(path: Path, driver: str | None = None) -> bool:
    if (path / 'wireless').exists() or (path / 'phy80211').exists():
        return True
    if 'DEVTYPE=wlan' in (read_text(path / 'uevent') or '').splitlines():
        return True
    # A sparse sysfs view may expose only the bound driver. Match Wi-Fi
    # driver families narrowly, never a vendor, link rate or interface name.
    if driver is None:
        link = path / 'device/driver'
        driver = link.resolve().name if link.exists() else ''
    return bool(re.fullmatch(
        r'iwlwifi|iwlegacy|mt(?:76[0-9x]+|79[0-9]+)[eu]|rt2800usb|ath9k_htc|ath1[012]k_pci|'
        r'rtl8xxxu|rtl8[78][0-9]+[a-z]+|rtw(?:88|89)?_?8[0-9]+[a-z]+|brcmfmac',
        driver.lower()))


@dataclass(frozen=True)
class Settings:
    interface: str = 'enp6s0'
    expected_speed: int = 10000
    interval: int = 2
    theme: str = 'Dark'
    notifications: bool = True
    log_drops: bool = False
    exclude_firewall: bool = True
    journal_exclusions: tuple[str, ...] = ()
    hardware_interval: int = 30
    auto_select: bool = True
    auto_speed: bool = True
    adapter_id: str = ''
    speed_profiles: dict[str, tuple[int, bool]] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    reviewed_inventory: str = ''
    reviewed_adapter: str = ''
    legacy_speed: bool = False
    accent: str = 'Pink'
    traffic_view: str = 'overlay'
    startup_mode: str = 'login-tray'
    automatic_updates: bool = True
    include_prereleases: bool = False
    update_interval_hours: int = 6
    activity_mode: str = 'visible'
    activity_interval: int = 2
    save_adapter_usage: bool = False
    save_app_usage: bool = False
    developer_highlight: str = DEFAULT_HIGHLIGHT
    # An empty group is the original single-adapter profile. Keep identities
    # for absent devices so changing the view cannot lose their calibration.
    monitored: dict[str, str] = field(default_factory=dict)
    tunnel_modes: dict[str, str] = field(default_factory=dict)
    vpn_notifications: bool = True
    ui_style: str = 'Trace'
    trace_traffic_view: str = 'tabs'
    table_density: str = 'Standard'
    reduce_motion: bool = False
    # The original key belongs to Legacy and remains usable by older builds.
    # Until the two colours differ, both inherit the user's existing choice.
    trace_developer_highlight: str | None = None
    firewall_enabled: bool = False
    firewall_backend: str = 'auto'
    firewall_snapshot_days: int = 7
    firewall_admin_minutes: int = DEFAULT_ADMIN_MINUTES
    threat_ips: bool = False
    threat_domains: bool = False
    threat_hagezi_ips: bool = False
    threat_hagezi_domains: bool = False
    threat_blocked: bool = False
    wifi_signal: str = 'percent'
    wifi_distance: str = 'm'
    custom_lists: tuple[CustomList, ...] = ()
    trusted_feeds: tuple[str, ...] = ()
    log_wifi: bool = True

    @property
    def domain_checks(self):
        return (self.threat_domains or self.threat_hagezi_domains
                or any(item.enabled and item.kind == 'domains' for item in self.custom_lists))

    @property
    def interfaces(self) -> tuple[str, ...]:
        return tuple(self.monitored) if self.interface in self.monitored else (self.interface,)

    def highlight_for(self, ui_style: str) -> str:
        if ui_style == 'Trace' and self.trace_developer_highlight is not None:
            return self.trace_developer_highlight
        return self.developer_highlight

    @property
    def theme_accent(self) -> str:
        return self.highlight_for(self.ui_style) if self.theme == 'The Developer' else self.accent

    def __post_init__(self):
        validate_lists(self.custom_lists)
        if trusted_feeds(self.trusted_feeds) != self.trusted_feeds:
            raise ValueError('Invalid built-in list classifications.')
        if (type(self.firewall_snapshot_days) is not int or self.firewall_snapshot_days not in (0, 1, 7, 30, 90)
                or type(self.firewall_admin_minutes) is not int or self.firewall_admin_minutes not in ADMIN_MINUTES
                or self.firewall_backend not in ('auto', 'ufw', 'firewalld', 'nftables')
                or any(type(flag) is not bool for flag in
                       (self.firewall_enabled, self.threat_ips, self.threat_domains,
                        self.threat_hagezi_ips, self.threat_hagezi_domains, self.threat_blocked))):
            raise ValueError('Invalid firewall preferences.')
        if self.wifi_signal not in WIFI_SIGNAL_MODES:
            raise ValueError('Unknown Wi-Fi signal display.')
        if self.wifi_distance not in WIFI_DISTANCE_UNITS:
            raise ValueError('Unknown Wi-Fi distance unit.')
        if self.ui_style not in UI_STYLES:
            raise ValueError('Unknown UI style.')
        if self.table_density not in ('Standard', 'Compact') or type(self.reduce_motion) is not bool:
            raise ValueError('Invalid display preferences.')
        if (not isinstance(self.monitored, dict) or len(self.monitored) > 1000
                or any(not valid_iface(k) or k == 'lo' or not isinstance(v, str)
                       or not 0 < len(v) <= 200 for k, v in self.monitored.items())):
            raise ValueError('Invalid monitored adapters.')
        if (not isinstance(self.tunnel_modes, dict) or len(self.tunnel_modes) > 1000
                or any(not isinstance(k, str) or not 0 < len(k) <= 200
                       or v not in ('vpn', 'ignore') for k, v in self.tunnel_modes.items())
                or type(self.vpn_notifications) is not bool):
            raise ValueError('Invalid VPN preferences.')
        if self.interface in self.monitored and self.auto_select:
            object.__setattr__(self, 'auto_select', False)
        if self.activity_mode not in ('off', 'visible', 'background'):
            raise ValueError('Unknown network activity mode.')
        if type(self.activity_interval) is not int or not 1 <= self.activity_interval <= 30:
            raise ValueError('Network activity interval must be 1–30 seconds.')
        if type(self.save_adapter_usage) is not bool or type(self.save_app_usage) is not bool:
            raise ValueError('Invalid usage preference.')
        if type(self.automatic_updates) is not bool or type(self.include_prereleases) is not bool:
            raise ValueError('Invalid update preference.')
        if type(self.update_interval_hours) is not int or self.update_interval_hours not in UPDATE_INTERVALS:
            raise ValueError('Invalid automatic update interval.')
        if self.startup_mode not in ('window', 'tray', 'login-tray'):
            raise ValueError('Unknown startup mode.')
        if any(mode not in ('overlay', 'tabs') for mode in (self.traffic_view, self.trace_traffic_view)):
            raise ValueError('Unknown live traffic view.')
        if not isinstance(self.accent, str) or self.accent not in ACCENTS:
            raise ValueError('Unknown Dark theme accent.')
        if not valid_highlight(self.developer_highlight):
            raise ValueError('The Developer highlight must be a six-digit hex colour.')
        object.__setattr__(self, 'developer_highlight', self.developer_highlight.lower())
        if self.trace_developer_highlight is not None:
            if not valid_highlight(self.trace_developer_highlight):
                raise ValueError('The Trace highlight must be a six-digit hex colour.')
            trace = self.trace_developer_highlight.lower()
            object.__setattr__(self, 'trace_developer_highlight', trace if trace != self.developer_highlight else None)
        # Up through 1.2 the theme field held a Dark accent, including in
        # positional constructors. Normalize both those callers and old JSON.
        if isinstance(self.theme, str) and self.theme in ACCENTS:
            object.__setattr__(self, 'accent', self.theme)
            object.__setattr__(self, 'theme', 'Dark')
        elif self.theme not in THEME_NAMES:
            raise ValueError('Unknown appearance theme.')

    @classmethod
    def initial(cls) -> 'Settings':
        adapters = list_adapters()
        return cls(interface='enp6s0' if 'enp6s0' in adapters or not adapters else adapters[0],
                   expected_speed=0, notifications=not SIDE_BETA, automatic_updates=not SIDE_BETA)

    @classmethod
    def load(cls, path: Path | None = None) -> 'Settings':
        path = path or config_dir() / 'settings.json'
        if not path.exists():
            return cls.initial()
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            raise ValueError('Settings must be a JSON object.')
        defaults = cls()
        name = data.get('interface', defaults.interface)
        speed = data.get('expected_speed', 0)
        interval = data.get('interval', defaults.interval)
        theme = data.get('theme', defaults.theme)
        if theme == 'Dark' and data.get('theme_v2') in ('Skyline', 'The Developer', 'Graphite'):
            theme = data['theme_v2']
        # Earlier versions have no style. A newer layout name must not
        # invalidate the user's monitoring choices on downgrade.
        style = data.get('ui_style', defaults.ui_style)
        notifications = data.get('notifications', defaults.notifications)
        log_drops = data.get('log_drops', defaults.log_drops)
        if not isinstance(name, str) or not valid_iface(name):
            raise ValueError('Invalid network interface in settings.')
        if type(speed) is not int or not 0 <= speed <= 1000000:
            raise ValueError('Expected speed must be 0–1000000 Mbps.')
        if type(interval) is not int or not 1 <= interval <= 60:
            raise ValueError('Sampling interval must be 1–60 seconds.')
        if type(notifications) is not bool or type(log_drops) is not bool:
            raise ValueError('Invalid boolean setting.')
        exclude = data.get('exclude_firewall', True)
        exclusions = data.get('journal_exclusions', [])
        hw = data.get('hardware_interval', 30)
        if type(exclude) is not bool or not isinstance(exclusions, list) or len(exclusions) > 50 or any(not isinstance(x, str) or not x.strip() or len(x) > 200 for x in exclusions):
            raise ValueError('Invalid journal exclusions.')
        if type(hw) is not int or not 10 <= hw <= 300:
            raise ValueError('Hardware interval must be 10–300 seconds.')
        # Older releases stored a single explicit threshold. Preserve it for
        # their previously selected interface, and prompt for review on upgrade.
        legacy = 'auto_speed' not in data and 'expected_speed' in data
        auto_select = data.get('auto_select', True)
        auto_speed = data.get('auto_speed', not legacy)
        adapter_id = data.get('adapter_id', '')
        reviewed_inventory = data.get('reviewed_inventory', '')
        reviewed_adapter = data.get('reviewed_adapter', '')
        legacy = data.get('legacy_speed', legacy)
        if any(type(v) is not bool for v in (auto_select, auto_speed, legacy)) or any(not isinstance(v, str) or len(v)>200 for v in (adapter_id, reviewed_inventory, reviewed_adapter)):
            raise ValueError('Invalid adapter discovery preferences.')
        raw_profiles = data.get('speed_profiles', {})
        aliases = data.get('aliases', {})
        if not isinstance(raw_profiles, dict) or len(raw_profiles)>1000 or any(not isinstance(k,str) or len(k)>200 or not isinstance(v,list) or len(v)!=2 or type(v[0]) is not int or not 0<=v[0]<=1000000 or type(v[1]) is not bool for k,v in raw_profiles.items()):
            raise ValueError('Invalid saved adapter speed profiles.')
        if not isinstance(aliases,dict) or len(aliases)>1000 or any(not isinstance(k,str) or len(k)>200 or not isinstance(v,str) or len(v)>100 or any(c in v for c in '\r\n\x00') for k,v in aliases.items()):
            raise ValueError('Invalid adapter aliases.')
        monitored = data.get('monitored', {})
        if monitored and (not isinstance(monitored, dict) or name not in monitored):
            raise ValueError('Choose a dashboard adapter from the monitored adapters.')
        return cls(name, speed, interval, theme, notifications, log_drops, exclude, tuple(exclusions), hw,
                   auto_select, auto_speed, adapter_id, {k:tuple(v) for k,v in raw_profiles.items()}, aliases,
                   reviewed_inventory, reviewed_adapter, legacy, accent=data.get('accent', defaults.accent),
                   traffic_view=data.get('traffic_view', defaults.traffic_view),
                   trace_traffic_view=data.get('trace_traffic_view', defaults.trace_traffic_view),
                   table_density=data.get('table_density', defaults.table_density),
                   reduce_motion=data.get('reduce_motion', defaults.reduce_motion),
                   startup_mode=data.get('startup_mode', defaults.startup_mode),
                   automatic_updates=data.get('automatic_updates', defaults.automatic_updates),
                   include_prereleases=data.get('include_prereleases', defaults.include_prereleases),
                   update_interval_hours=data.get('update_interval_hours', defaults.update_interval_hours),
                   activity_mode=data.get('activity_mode', defaults.activity_mode),
                   activity_interval=data.get('activity_interval', defaults.activity_interval),
                   save_adapter_usage=data.get('save_adapter_usage', defaults.save_adapter_usage),
                   save_app_usage=data.get('save_app_usage', defaults.save_app_usage),
                   developer_highlight=data.get('developer_highlight', defaults.developer_highlight),
                   trace_developer_highlight=data.get('trace_developer_highlight'),
                   monitored=monitored, tunnel_modes=data.get('tunnel_modes', {}),
                   vpn_notifications=data.get('vpn_notifications', True),
                   firewall_enabled=data.get('firewall_enabled', False),
                   firewall_backend=data.get('firewall_backend', 'auto'),
                   firewall_snapshot_days=data.get('firewall_snapshot_days', 7),
                   firewall_admin_minutes=data.get('firewall_admin_minutes', DEFAULT_ADMIN_MINUTES),
                   threat_ips=data.get('threat_ips', False),
                   threat_domains=data.get('threat_domains', False),
                   threat_hagezi_ips=data.get('threat_hagezi_ips', False),
                   threat_hagezi_domains=data.get('threat_hagezi_domains', False),
                   threat_blocked=data.get('threat_blocked', False),
                   custom_lists=from_settings(data.get('custom_lists', [])),
                   trusted_feeds=trusted_feeds(data.get('trusted_feeds', [])),
                   log_wifi=data.get('log_wifi', defaults.log_wifi) is True,
                   wifi_signal=data.get('wifi_signal') if data.get('wifi_signal') in WIFI_SIGNAL_MODES
                   else defaults.wifi_signal,
                   wifi_distance=data.get('wifi_distance') if data.get('wifi_distance') in WIFI_DISTANCE_UNITS
                   else defaults.wifi_distance,
                   ui_style=style if style in UI_STYLES else defaults.ui_style)

    def save(self, path: Path | None = None) -> None:
        path = path or config_dir() / 'settings.json'
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, name = tempfile.mkstemp(dir=path.parent)
        temp = Path(name)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                # 1.0.10 and earlier betas reject the whole profile for an
                # unknown theme. Give them a usable theme after a downgrade.
                data = vars(self).copy()
                data['custom_lists'] = [vars(item) for item in self.custom_lists]
                if self.trace_developer_highlight is None:
                    del data['trace_developer_highlight']
                if self.theme in ('Skyline', 'The Developer', 'Graphite'):
                    data.update(theme='Dark', theme_v2=self.theme)
                json.dump(data, stream, indent=2)
                stream.write('\n')
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


@dataclass(frozen=True)
class Snapshot:
    interface: str
    state: str = 'MISSING'
    speed: int | None = None
    duplex: str | None = None
    driver: str | None = None
    driver_version: str | None = None
    pci: str | None = None
    mtu: int | None = None
    counters: dict[str, int] = field(default_factory=dict)
    wall: float = field(default_factory=time.time)
    mono: float = field(default_factory=time.monotonic)
    wireless: bool = False
    ifindex: int | None = None

    def replaced_by(self, other: 'Snapshot') -> bool:
        """A name can be reused after hotplug, even between two UP samples."""
        return (self.ifindex is not None and other.ifindex is not None
                and self.ifindex != other.ifindex)


def snapshot(name: str, root: Path = SYS_NET, modules: Path = SYS_MODULE) -> Snapshot:
    if not valid_iface(name):
        raise ValueError('Invalid interface name.')
    p = root / name
    if not p.exists():
        return Snapshot(name)
    index = number(p / 'ifindex')
    flags = number(p / 'flags', 16)
    carrier = number(p / 'carrier')
    state = ('ADMIN DOWN' if flags is not None and not (flags & 1) else
             'UP' if carrier == 1 else 'DOWN' if carrier == 0 else 'UNKNOWN')
    speed = number(p / 'speed') if state == 'UP' else None
    if speed is not None and (speed <= 0 or speed == 0xffffffff):
        speed = None
    driver = pci = version = None
    try:
        driver_path = p / 'device/driver'
        if driver_path.exists():
            driver = driver_path.resolve().name
            version = read_text(modules / driver / 'version')
        device = p / 'device'
        if device.exists():
            candidate = device.resolve().name
            if re.fullmatch(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]', candidate):
                pci = candidate
    except OSError:
        pass
    counters = {}
    for key in ERROR_COUNTERS + DROP_COUNTERS + TRAFFIC_COUNTERS + CARRIER_COUNTERS:
        val = number(p / (key if key in CARRIER_COUNTERS else f'statistics/{key}'))
        if val is not None and val >= 0:
            counters[key] = val
    result = Snapshot(name, state, speed, read_text(p / 'duplex') if state == 'UP' else None,
                      driver, version, pci, number(p / 'mtu'), counters,
                      wireless=wireless_device(p, driver or ''), ifindex=index)
    # Discard mixed readings if an interface vanished during these file reads.
    return result if number(p / 'ifindex') == index else Snapshot(name)


@dataclass(frozen=True)
class Event:
    adapter: str
    boot: str
    timestamp: float
    source: str
    severity: str
    kind: str
    message: str
    cursor: str | None = None
    monotonic: float | None = None
    ap_info: str = ''


LABELS = {
    'link_down': 'Link lost', 'link_up': 'Link restored / up', 'driver_reset': 'Driver reset',
    'driver_error': 'Driver / PCIe error', 'driver_warning': 'Driver warning',
    'kernel_info': 'Kernel information', 'observed_down': 'Carrier lost (sampled)',
    'observed_up': 'Carrier up (sampled)', 'state_change': 'Interface state changed',
    'carrier_counter': 'Carrier counter changed', 'counter_error': 'Error counters increased',
    'counter_drop': 'Drop counters increased', 'counter_reset': 'Counters reset',
    'speed_change': 'Link speed changed', 'speed_low': 'Below expected speed',
    'duplex_warning': 'Half duplex', 'monitor': 'Monitor status',
    'hardware_error': 'Hardware counters increased', 'hardware_reset': 'Hardware counters reset',
    'hardware_link': 'Hardware link interrupts', 'hardware_flow': 'Flow-control counters',
    'hardware_pressure': 'Queue pressure counters', 'module_alarm': 'Transceiver alarm',
    'vpn_connected': 'VPN connected', 'vpn_reconnecting': 'VPN reconnecting',
    'vpn_disconnected': 'VPN disconnected', 'vpn_restored': 'VPN restored',
    'tunnel_up': 'Tunnel interface up', 'tunnel_down': 'Tunnel interface down',
    'wifi_connected': 'Wi-Fi connected', 'wifi_disconnected': 'Wi-Fi disconnected',
    'wifi_roam': 'Wi-Fi access point changed', 'wifi_action': 'Wi-Fi action',
    'neighbor_discovered': 'Neighbor discovered', 'neighbor_changed': 'Neighbor changed',
}


def contains_token(text: str, token: str | None, *, ignore_case: bool = False) -> bool:
    flags = re.I if ignore_case else 0
    return bool(token and re.search(r'(?<![\w.-])' + re.escape(token) + r'(?![\w.-])', text, flags))


def is_firewall(message: str) -> bool:
    return bool(re.match(r'^\s*\[UFW(?:\s+[^\]]+)?\]', message, re.I))


def journal_event(record: dict, iface: str, pci: str | None, current_boot: str, settings: Settings | None = None) -> Event | None:
    if not isinstance(record, dict):
        return None
    msg = record.get('MESSAGE')
    if isinstance(msg, list):  # journalctl encodes non-UTF-8 messages as byte arrays.
        try:
            msg = bytes(msg).decode('utf-8', 'replace')
        except (ValueError, TypeError):
            return None
    if not isinstance(msg, str) or not (contains_token(msg, iface) or contains_token(msg, pci, ignore_case=True)):
        return None
    # Ignore protocol readiness messages; they are not physical carrier changes.
    # Preserve all other matching records, with exact raw kernel text.
    if re.search(r'ADDRCONF\(|IPv6:.*link (?:becomes|is not) ready', msg, re.I):
        return None
    settings = settings or Settings()
    firewall = is_firewall(msg)
    if settings.exclude_firewall and firewall:
        return None
    low = msg.casefold()
    if firewall:
        kind, sev = 'kernel_info', 'info'
    elif re.search(r'\b(?:nic )?link (?:is |has gone )?down\b|\blink lost\b', low):
        kind, sev = 'link_down', 'critical'
    elif re.search(r'\b(?:nic )?link (?:is |has come )?up\b', low):
        kind, sev = 'link_up', 'info'
    elif re.search(r'\breset(?:ting|s)?\b|\breinitializ\w*\b', low):
        kind, sev = 'driver_reset', 'warning'
    elif re.search(r'\b(?:error|failed|failure|fault|timeout|timed out|watchdog|hang|hung|fatal|aer|uncorrectable|corrected)\b', low):
        kind, sev = 'driver_error', 'warning'
    elif re.search(r'\b(?:warn(?:ing)?|overheat\w*|unsupported|degraded)\b', low):
        kind, sev = 'driver_warning', 'warning'
    else:
        kind, sev = 'kernel_info', 'info'
    if kind == 'kernel_info' and any(x.casefold() in low for x in settings.journal_exclusions):
        return None
    try:
        stamps = []
        for field_name in ('__REALTIME_TIMESTAMP', '__MONOTONIC_TIMESTAMP'):
            value = record[field_name]
            if type(value) is not int and not (isinstance(value, str) and value.isascii() and value.isdecimal()):
                return None
            usec = int(value)
            if not 0 <= usec < (1 << 64):
                return None
            stamps.append(usec / 1e6)
        timestamp, monotonic = stamps
        # Reject dates the history view and exports cannot represent.
        datetime.fromtimestamp(timestamp).astimezone()
        cursor = record['__CURSOR']
        if not isinstance(cursor, str) or not cursor:
            return None
        boot = record.get('_BOOT_ID', current_boot).replace('-', '').lower()
        if not re.fullmatch(r'[a-f0-9]{32}', boot):
            return None
        msg.encode('utf-8')
        cursor.encode('utf-8')
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        return None
    return Event(iface, boot, timestamp, 'kernel', sev, kind, msg, cursor, monotonic)


def changes(old: Snapshot, new: Snapshot, settings: Settings, boot: str) -> list[Event]:
    """Sampled observations, deliberately not merged into kernel outage counts."""
    if old.interface != new.interface or old.replaced_by(new):
        return []
    events: list[Event] = []
    def add(kind: str, severity: str, message: str) -> None:
        events.append(Event(new.interface, boot, new.wall, 'sysfs', severity, kind, message,
                            monotonic=new.mono))
    if old.state != new.state:
        if old.state == 'UP' and new.state == 'DOWN':
            add('observed_down', 'critical', 'Carrier changed from UP to DOWN between samples.')
        elif old.state == 'DOWN' and new.state == 'UP':
            add('observed_up', 'info', 'Carrier changed from DOWN to UP between samples.')
        else:
            add('state_change', 'warning' if new.state in {'MISSING', 'UNKNOWN'} else 'info',
                f'Interface state: {old.state} → {new.state}.')
    if new.state == 'UP' and new.speed is not None:
        if not new.wireless and old.state == 'UP' and old.speed is not None and old.speed != new.speed:
            add('speed_change', 'warning' if new.speed < old.speed else 'info',
                f'Negotiated speed: {old.speed:,} → {new.speed:,} Mbps.')
        if settings.expected_speed and not (new.wireless and settings.auto_speed) and new.speed < settings.expected_speed and (old.state != 'UP' or old.speed is None or (old.speed >= settings.expected_speed if new.wireless else old.speed != new.speed)):
            add('speed_low', 'warning', f'Negotiated {new.speed:,} Mbps; expected at least {settings.expected_speed:,} Mbps.')
    if new.state == 'UP' and (new.duplex or '').lower() == 'half' and (old.state != 'UP' or old.duplex != new.duplex):
        add('duplex_warning', 'warning', 'Adapter reports half-duplex operation.')
    if old.state == 'MISSING' or new.state == 'MISSING':
        return events  # A device disappearing is not a counter reset.
    delta = {k: v - old.counters[k] for k, v in new.counters.items() if k in old.counters}
    reset = [k for k, v in delta.items() if v < 0]
    if reset:
        add('counter_reset', 'warning', 'Counters decreased (reset, reload or wrap): ' + ', '.join(reset))
    for keys, kind, severity in ((CARRIER_COUNTERS, 'carrier_counter', 'warning'),
                                 (ERROR_COUNTERS, 'counter_error', 'warning'),
                                 (DROP_COUNTERS, 'counter_drop', 'warning')):
        if kind == 'counter_drop' and not settings.log_drops:
            continue
        changed = [f'{k}: +{delta[k]:,} (total {new.counters[k]:,})' for k in keys if delta.get(k, 0) > 0]
        if changed:
            add(kind, severity, '; '.join(changed))
    return events


def counter_delta(old: Snapshot | None, new: Snapshot, interval: int) -> tuple[int, int] | None:
    """The graph and Usage must reject exactly the same counter discontinuities."""
    if (old is None or old.interface != new.interface or old.state != 'UP' or new.state != 'UP'
            or old.replaced_by(new)):
        return None
    elapsed = new.mono - old.mono
    wall_elapsed = new.wall - old.wall
    if not 0 < elapsed <= max(3, interval * 1.5) or wall_elapsed <= 0 or abs(wall_elapsed - elapsed) > 1:
        return None
    if any(old.counters[k] != new.counters[k] for k in CARRIER_COUNTERS
           if k in old.counters and k in new.counters):
        return None
    try:
        diffs = [new.counters[k] - old.counters[k] for k in ('rx_bytes', 'tx_bytes')]
    except KeyError:
        return None
    if any(v < 0 for v in diffs):
        return None
    return diffs[0], diffs[1]


def byte_rates(delta: tuple[int, int], elapsed: float) -> tuple[float, float]:
    return delta[0] * 8 / elapsed / 1e6, delta[1] * 8 / elapsed / 1e6


def rates(old: Snapshot | None, new: Snapshot, interval: int) -> tuple[float, float] | None:
    delta = counter_delta(old, new, interval)
    return byte_rates(delta, new.mono - old.mono) if delta is not None else None


@dataclass(frozen=True)
class OutageStats:
    losses: int = 0
    completed: int = 0
    seconds: float = 0.0
    longest: float = 0.0
    open_since: float | None = None
    last_duration: float | None = None


def outage_stats(events: Iterable[tuple[str, float, float | None]]) -> OutageStats:
    """Ordered (kind, wall, monotonic) kernel events for ONE boot and adapter."""
    losses = completed = 0
    durations: list[float] = []
    pending: tuple[float, float | None] | None = None
    for kind, wall, mono in events:
        if kind == 'link_down' and pending is None:
            pending = (wall, mono)
            losses += 1
        elif kind == 'link_up' and pending is not None:
            start_wall, start_mono = pending
            duration = mono - start_mono if mono is not None and start_mono is not None else wall - start_wall
            if duration >= 0:
                durations.append(duration)
                completed += 1
            pending = None
    return OutageStats(losses, completed, sum(durations), max(durations, default=0.0),
                       pending[0] if pending else None, durations[-1] if durations else None)


def _event_rows(db, adapter: str | tuple[str, ...], boot: str | None = None, severity: str | None = None,
                source: str | None = None, search: str = '', limit: int | None = 500,
                settings: Settings | None = None) -> Iterable[sqlite3.Row]:
    adapters = [adapter] if isinstance(adapter, str) else list(dict.fromkeys(adapter))
    if not adapters or limit == 0:
        return []
    # With multiple adapters, SQLite can sort the entire matching log
    # before LIMIT. Merge a small number of already ordered
    # index scans, with a single cursor for large adapter inventories.
    split = (limit is None or limit > 0) and 1 < len(adapters) <= 32
    args = [] if split else adapters.copy()
    conditions = ['adapter = ?' if split else 'adapter IN (' + ','.join('?' for _ in args) + ')']
    for col, value in (('boot', boot), ('severity', severity), ('source', source)):
        if value:
            conditions.append(f'{col} = ?')
            args.append(value)
    if settings is not None:
        if settings.exclude_firewall:
            conditions.append("NOT (source='kernel' AND instr(message,'[')>0 AND is_ufw(message))")
        for term in settings.journal_exclusions:
            conditions.append("NOT (source='kernel' AND kind='kernel_info' AND instr(casefold(message),?)>0)")
            args.append(term.casefold())
    if search:
        conditions.append('(instr(casefold(message), ?) > 0 OR instr(casefold(kind), ?) > 0 '
                          'OR (ap_info != \'\' AND instr(casefold(ap_info), ?) > 0))')
        args += [search.casefold()] * 3
    sql = 'SELECT * FROM events WHERE ' + ' AND '.join(conditions) + ' ORDER BY timestamp DESC, id DESC'
    if limit is not None:
        sql += ' LIMIT ?'
        args.append(limit)
    if split:
        streams = [db.execute(sql, [name, *args]) for name in adapters]
        return islice(merge(*streams, key=itemgetter('timestamp', 'id'), reverse=True), limit)
    return db.execute(sql, args)


@contextmanager
def _reader(path, cancelled):
    """Worker-owned, read-only connection. Never create a missing profile."""
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)
    try:
        db.row_factory = sqlite3.Row
        db.set_progress_handler(cancelled, 4096)
        db.execute('BEGIN')
        yield db
    finally:
        db.close()


def search_events(path, filters, settings, cancelled):
    with _reader(path, cancelled) as db:
        db.create_function('is_ufw', 1, is_firewall, deterministic=True)
        db.create_function('casefold', 1, str.casefold, deterministic=True)
        return list(_event_rows(db, *filters, settings=settings))


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(path, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.create_function('is_ufw', 1, is_firewall, deterministic=True)
        self.db.create_function('casefold', 1, str.casefold, deterministic=True)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, adapter TEXT NOT NULL, boot TEXT NOT NULL,
            timestamp REAL NOT NULL, source TEXT NOT NULL, severity TEXT NOT NULL,
            kind TEXT NOT NULL, message TEXT NOT NULL, cursor TEXT, monotonic REAL,
            ap_info TEXT NOT NULL DEFAULT '',
            UNIQUE(adapter, cursor)
        );
        CREATE INDEX IF NOT EXISTS events_adapter_time ON events(adapter, timestamp DESC, id DESC);
        CREATE INDEX IF NOT EXISTS events_adapter_boot_time ON events(adapter, boot, timestamp DESC, id DESC);
        CREATE INDEX IF NOT EXISTS events_adapter_boot_kind ON events(adapter, boot, kind, monotonic);
        CREATE INDEX IF NOT EXISTS events_observation_clock ON events(adapter, boot, monotonic)
            WHERE source IN ('sysfs','ethtool');
        CREATE TABLE IF NOT EXISTS samples (
            adapter TEXT NOT NULL, boot TEXT NOT NULL, timestamp REAL NOT NULL,
            mono REAL NOT NULL, state TEXT NOT NULL, rx REAL, tx REAL,
            PRIMARY KEY(adapter, boot, mono)
        );
        CREATE INDEX IF NOT EXISTS samples_adapter_time ON samples(adapter,timestamp);
        CREATE TABLE IF NOT EXISTS last_neighbors (
            adapter TEXT NOT NULL, device_id TEXT NOT NULL, timestamp REAL NOT NULL,
            identities TEXT NOT NULL, summary TEXT NOT NULL, detail TEXT NOT NULL,
            PRIMARY KEY(adapter, device_id)
        );
        ''')
        if 'ap_info' not in {col[1] for col in self.db.execute('PRAGMA table_info(events)')}:
            self.db.execute("ALTER TABLE events ADD COLUMN ap_info TEXT NOT NULL DEFAULT ''")
        path.chmod(0o600)
        self.revision = 0

    def add(self, event: Event) -> bool:
        with self.db:
            inserted = self._insert_event(event)
        if inserted:
            self.revision += 1
        return inserted

    def _insert_event(self, event: Event) -> bool:
        cur = self.db.execute('''INSERT OR IGNORE INTO events
          (adapter, boot, timestamp, source, severity, kind, message, cursor, monotonic, ap_info)
          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
          (event.adapter, event.boot, event.timestamp, event.source, event.severity,
           event.kind, event.message, event.cursor, event.monotonic, event.ap_info))
        return bool(cur.rowcount)

    def last_neighbors(self, adapter: str, device_id: str):
        return self.db.execute('SELECT * FROM last_neighbors WHERE adapter=? AND device_id=?',
                               (adapter, device_id)).fetchone()

    def observe_neighbors(self, sample: NeighborSnapshot, device_id: str, boot: str):
        """Commit the new baseline and any corresponding history row together."""
        if not sample.peers:
            raise ValueError('Neighbor observations require at least one advertised peer.')
        peers = sorted(sample.peers, key=lambda peer: peer.identity)
        identities = json.dumps([peer.identity for peer in peers])
        summary = ' / '.join(peer.label for peer in peers)
        detail = ' / '.join(f'{peer.label} [chassis {peer.chassis_id}]' for peer in peers)
        previous = self.last_neighbors(sample.interface, device_id)
        changed = previous is None or previous['identities'] != identities
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO last_neighbors VALUES (?,?,?,?,?,?)',
                            (sample.interface, device_id, sample.timestamp, identities, summary, detail))
            if changed:
                kind = 'neighbor_changed' if previous else 'neighbor_discovered'
                message = f'{previous["detail"]} → {detail}' if previous else detail
                self._insert_event(Event(sample.interface, boot, sample.timestamp, 'lldp', 'info',
                                         kind, message, monotonic=sample.mono))
        if changed:
            self.revision += 1

    def query(self, adapter: str | tuple[str, ...], boot: str | None = None, severity: str | None = None,
              source: str | None = None, search: str = '', limit: int | None = 500, settings: Settings | None = None) -> list[sqlite3.Row]:
        return list(_event_rows(self.db, adapter, boot, severity, source, search, limit, settings))

    def export_rows(self, *filters, settings=None):
        """Stream the complete result directly to the CSV writer."""
        return _event_rows(self.db, *filters, limit=None, settings=settings)

    def _link_events(self, adapter: str, boot: str | None):
        sql = """SELECT id, boot, kind, timestamp, monotonic, message FROM events
                 WHERE adapter=? AND source='kernel' AND kind IN ('link_down','link_up')"""
        args = [adapter]
        if boot is not None:
            sql += ' AND boot=?'
            args.append(boot)
        rows = self.db.execute(sql + ' ORDER BY boot, monotonic, id', args)
        for _, group in groupby(rows, key=itemgetter('boot')):
            first = next(group)
            if first['monotonic'] is not None:  # SQLite sorts NULLs first.
                yield first
                yield from group
            else:
                yield from _order_mixed_clocks([first, *group])

    def stats(self, adapter: str, boot: str) -> OutageStats:
        return outage_stats((r['kind'], r['timestamp'], r['monotonic'])
                            for r in self._link_events(adapter, boot))

    def sample(self, snap: Snapshot, boot: str, rate: tuple[float, float] | None) -> None:
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO samples VALUES (?,?,?,?,?,?,?)',
                            (snap.interface, boot, snap.wall, snap.mono, snap.state,
                             *(rate if rate is not None else (None, None))))

    def prune_samples(self, now: float, days: int = 14) -> None:
        with self.db:
            self.db.execute('DELETE FROM samples WHERE timestamp < ?', (now - days*86400,))

    def samples(self, adapter: str, since: float, until: float, boot: str | None = None,
                *, monotonic: bool = False):
        if monotonic and boot is None:
            raise ValueError('Boot-relative sample times require a boot ID.')
        clock = 'mono' if monotonic else 'timestamp'
        sql = f'SELECT * FROM samples WHERE adapter=? AND {clock} BETWEEN ? AND ?'
        args = [adapter, since, until]
        if boot is not None:
            sql += ' AND boot=?'
            args.append(boot)
        return self.db.execute(sql + ' ORDER BY boot, mono', args)

    def outages(self, adapter: str, boot: str | None = None, *, chronological: bool = False):
        if chronological and boot is None:
            raise ValueError('Boot-relative outage order requires a boot ID.')
        return pair_outages(self._link_events(adapter, boot), chronological=chronological)

    def related(self, adapter: str, outage: Outage, margin: float = 10):
        wall, mono = _observation_bounds(outage, margin)
        select = """SELECT * FROM events WHERE adapter=? AND boot=?
                    AND source IN ('sysfs','ethtool') AND """
        if mono is None:
            sql = select + 'timestamp BETWEEN ? AND ?'
            args = (adapter, outage.boot, *wall)
        else:
            # Separate disjoint ranges so SQLite can use an index on each clock.
            sql = (select + 'monotonic BETWEEN ? AND ? UNION ALL ' +
                   select + 'monotonic IS NULL AND timestamp BETWEEN ? AND ?')
            args = (adapter, outage.boot, *mono, adapter, outage.boot, *wall)
        return list(self.db.execute(sql + ' ORDER BY timestamp DESC, id DESC', args))

    def close(self) -> None:
        self.db.close()


def local_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]


def duration(value: float | None) -> str:
    if value is None:
        return '—'
    if value < 60:
        return f'{value:.1f} s'
    sec = int(value)
    hours, rest = divmod(sec, 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours}h {minutes:02}m {seconds:02}s' if hours else f'{minutes}m {seconds:02}s'


def csv_text(value: str) -> str:
    """Keep spreadsheet software from evaluating locally sourced text cells."""
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


def export_csv(path: Path, rows: Iterable[sqlite3.Row]) -> int:
    count = 0
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['timestamp_local', 'timestamp_utc', 'adapter', 'boot_id', 'source',
                         'severity', 'event', 'monotonic_seconds', 'message', 'access_point'])
        for row in rows:
            writer.writerow([datetime.fromtimestamp(row['timestamp']).astimezone().isoformat(),
                             datetime.fromtimestamp(row['timestamp'], timezone.utc).isoformat(),
                             *(csv_text(row[k]) for k in ('adapter', 'boot', 'source', 'severity', 'kind')),
                             row['monotonic'], csv_text(row['message']), csv_text(row['ap_info'])])
            count += 1
    return count


@dataclass(frozen=True)
class Outage:
    boot: str
    start: float
    end: float | None
    seconds: float | None
    start_mono: float | None
    end_mono: float | None
    restored: str = ''


def _order_mixed_clocks(rows):
    """Project legacy wall-only rows onto the same clock as their boot's timed records."""
    anchors = sorted((r['timestamp'], r['monotonic']) for r in rows if r['monotonic'] is not None)
    if not anchors:
        return sorted(rows, key=itemgetter('timestamp', 'id'))
    walls = [wall for wall, _ in anchors]

    def order(row):
        mono = row['monotonic']
        if mono is None:
            wall = row['timestamp']
            i = bisect_left(walls, wall)
            nearest = anchors[max(0, i - 1):i + 1]
            ref_wall, ref_mono = min(nearest, key=lambda anchor: abs(anchor[0] - wall))
            mono = ref_mono + (wall - ref_wall)
        return mono, row['id']

    return sorted(rows, key=order)


def pair_outages(rows, *, chronological: bool = False) -> list[Outage]:
    """Pair exact kernel events by boot, never bridge a reboot or count sampled events."""
    pending = None
    result = []
    for row in rows:
        if pending is not None and pending['boot'] != row['boot']:
            result.append(Outage(pending['boot'], pending['timestamp'], None, None, pending['monotonic'], None))
            pending = None
        if row['kind'] == 'link_down' and pending is None:
            pending = row
        elif row['kind'] == 'link_up' and pending is not None:
            a, b = pending['monotonic'], row['monotonic']
            elapsed = b-a if a is not None and b is not None else row['timestamp']-pending['timestamp']
            result.append(Outage(row['boot'], pending['timestamp'], row['timestamp'], elapsed if elapsed >= 0 else None, a, b, row['message']))
            pending = None
    if pending is not None:
        result.append(Outage(pending['boot'], pending['timestamp'], None, None, pending['monotonic'], None))
    return result if chronological else sorted(result, key=lambda o: o.start, reverse=True)


def sampled_uptime(rows, max_gap: float = 10) -> tuple[float, float, float]:
    """Return up, down, ambiguous seconds. Excludes gaps/reboots and wall-clock jumps.
    Endpoint agreement is a sampled estimate, not proof of uninterrupted carrier.
    """
    up = down = unknown = 0.0
    old = None
    for row in rows:
        if old is not None and old['boot'] == row['boot']:
            elapsed = row['mono'] - old['mono']
            wall = row['timestamp'] - old['timestamp']
            if 0 < elapsed <= max_gap and abs(elapsed-wall) <= 1:
                if old['state'] == row['state'] == 'UP': up += elapsed
                elif old['state'] == row['state'] == 'DOWN': down += elapsed
                else: unknown += elapsed
        old = row
    return up, down, unknown


def read_uptime(path: Path, adapter: str, now: float, max_gap: float, days, cancelled):
    """Read consistent windows on a worker-owned connection. Never create a missing history."""
    with _reader(path, cancelled) as db:
        result = {}
        for window in days:
            if cancelled():
                return {}
            rows = db.execute("""SELECT boot, mono, timestamp, state FROM samples
                                 WHERE adapter=? AND timestamp BETWEEN ? AND ?
                                 ORDER BY boot, mono""", (adapter, now-window*86400, now))
            result[window] = sampled_uptime(rows, max_gap)
        return result


def _observation_bounds(outage: Outage, margin: float):
    end = outage.start if outage.end is None else outage.end
    wall = min(outage.start, end) - margin, max(outage.start, end) + margin
    end_mono = outage.start_mono if outage.end is None else outage.end_mono
    mono = None
    if outage.start_mono is not None and end_mono is not None:
        mono = outage.start_mono - margin, end_mono + margin
    return wall, mono


def related_events(rows, outage: Outage, margin: float = 10):
    """Associate observations in a bounded same-boot window; never infer additional losses."""
    wall, mono = _observation_bounds(outage, margin)
    return [r for r in rows if r['boot'] == outage.boot and r['source'] in ('sysfs', 'ethtool') and
            (mono[0] <= r['monotonic'] <= mono[1]
             if mono is not None and r['monotonic'] is not None
             else wall[0] <= r['timestamp'] <= wall[1])]
