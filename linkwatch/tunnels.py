"""Local VPN evidence and transitions. No external probes or client commands."""
from __future__ import annotations

from dataclasses import dataclass, replace
import csv
from ipaddress import ip_interface
import re
import time

from .core import Event, duration, valid_iface
from .networkinfo import LinkInfo, LocalReader, link_details, system_resolvers

# Only fixed labels leave the collector. Profile names, D-Bus paths, UUIDs,
# peer keys and addresses are never written to tunnel events or diagnostics.
_BRANDS = (
    ('GlobalProtect', r'global[ _-]?protect|^gpd\d+$'),
    ('FortiClient', r'forti(?:client|ssl|vpn)|fortinet|fortisslvpn'),
    ('ExpressVPN', r'express[ _-]?vpn|^lightway\d*$'),
    ('Private Internet Access', r'private[ _-]?internet[ _-]?access|(?:^|[\W_])pia(?:$|[\W_]|\d)|^wgpia'),
    ('NordVPN', r'nord[ _-]?(?:lynx|vpn|whisper)'),
    ('Proton VPN', r'proton[ _-]?vpn|^proton\d+$|^proton[ _-]?(?:wg|tun)'),
    ('Mullvad', r'mullvad'),
    ('Tailscale', r'^tailscale\d*$'),
    ('ZeroTier', r'zerotier|^zt[a-z0-9]{8}$'),
)
_KINDS = {'wireguard': 'WireGuard', 'ovpn': 'OpenVPN', 'ovpn-dco': 'OpenVPN',
          'ovpn-dco-v2': 'OpenVPN', 'xfrm': 'IPsec / XFRM', 'vti': 'IPsec / VTI',
          'vti6': 'IPsec / VTI', 'tun': 'TUN', 'tap': 'TAP'}
_SERVICES = {'openvpn': 'OpenVPN', 'openconnect': 'OpenConnect', 'fortisslvpn': 'Fortinet SSL VPN',
             'strongswan': 'IPsec', 'libreswan': 'IPsec', 'vpnc': 'IPsec', 'pptp': 'PPTP',
             'l2tp': 'L2TP', 'sstp': 'SSTP', 'wireguard': 'WireGuard'}
_RECENT = 180  # UI recency window, never a peer timeout.


@dataclass(frozen=True)
class Profile:
    provider: str = ''
    protocol: str = ''
    stage: str = ''
    managed_vpn: bool = False


@dataclass(frozen=True)
class Tunnel:
    name: str
    index: int | None
    provider: str
    protocol: str
    evidence: str
    state: str
    reason: str
    vpn: bool = True
    handshake: int | None = None
    plugin: bool = False

    @property
    def title(self):
        return ' · '.join(x for x in (self.provider, self.protocol) if x) or 'VPN'

    def handshake_text(self, now=None):
        if self.protocol != 'WireGuard':
            return '—'
        if self.handshake is None:
            return 'Unavailable'
        if not self.handshake:
            return 'None seen'
        age = int((time.time() if now is None else now) - self.handshake)
        if age < 0:
            return 'Check clock'
        if age < 60:
            return f'{age}s ago'
        if age < 3600:
            return f'{age//60}m ago'
        if age < 86400:
            return f'{age//3600}h ago'
        return f'{age//86400}d ago'


def _brand(*values):
    return next((name for name, pattern in _BRANDS
                 if any(re.search(pattern, value, re.I) for value in values)), '')


def _protocol_hint(*values):
    text = ' '.join(values).casefold()
    if re.search(r'wireguard|nordlynx|^wg(?:\d+|[-_].*|pia\d*)?(?:$| )', text):
        return 'WireGuard'
    if re.search(r'open[ _-]?vpn|\bovpn', text):
        return 'OpenVPN'
    if 'lightway' in text:
        return 'Lightway'
    return ''


def _vpn_details(reader, uuid, links, device):
    fields = 'GENERAL.DBUS-PATH,GENERAL.IP-IFACE,vpn.service-type,IP4.ADDRESS,IP6.ADDRESS'
    text = reader('nmcli', '-t', '-e', 'no', '-f', fields,
                  'connection', 'show', '--active', 'uuid', uuid)
    service = path = iface = ''
    addresses = set()
    for line in (text or '').splitlines():
        key, _, value = line.partition(':')
        key = key.partition('[')[0]
        if key == 'vpn.service-type':
            service = value.rsplit('.', 1)[-1].casefold()
        elif key == 'GENERAL.DBUS-PATH':
            path = value
        elif key == 'GENERAL.IP-IFACE':
            iface = value
        elif key in ('IP4.ADDRESS', 'IP6.ADDRESS'):
            try:
                addresses.add(ip_interface(value).ip)
            except ValueError:
                pass
    # DEVICE for a VPN can name its underlying Wi-Fi/Ethernet link. Only
    # associate to a virtual candidate. Refuse ambiguous matches.
    matches = {n for n, info in links.items() if any(a.ip in addresses for a in info.addresses)}
    candidates = {n for n in (iface, device) if n in links and links[n].kind not in ('bridge', 'veth')}
    if matches:
        candidates = candidates & matches or matches
    if len(candidates) != 1:
        return '', '', ''
    stage = ''
    if re.fullmatch(r'/org/freedesktop/NetworkManager/ActiveConnection/[0-9]+', path):
        result = reader('busctl', '--system', '--timeout=1s', 'get-property',
                        'org.freedesktop.NetworkManager', path,
                        'org.freedesktop.NetworkManager.VPN.Connection', 'VpnState')
        stage = {'u 1': 'starting', 'u 2': 'starting', 'u 3': 'starting', 'u 4': 'starting',
                 'u 5': 'active', 'u 6': 'down', 'u 7': 'down'}.get((result or '').strip(), '')
    return candidates.pop(), service, stage


class Profiles(dict):
    """An incomplete list cannot establish that a managed VPN ended."""
    complete = True


def active_profiles(links, reader):
    """Read only active metadata. Never ask a VPN plugin for its settings or secrets."""
    text = reader('nmcli', '-t', '-e', 'yes', '-f', 'UUID,TYPE,DEVICE,STATE,NAME',
                  'connection', 'show', '--active')
    if text is None:
        return None
    profiles, conflicts = Profiles(), set()
    for line in text.splitlines():
        try:
            uuid, kind, device, state, name = next(csv.reader(
                [line], delimiter=':', escapechar='\\', quoting=csv.QUOTE_NONE, strict=True))
        except (ValueError, csv.Error, StopIteration):
            profiles.complete = False
            continue
        if kind not in ('vpn', 'wireguard', 'tun', 'ip-tunnel'):
            continue
        service = stage = ''
        if kind == 'vpn':
            if not re.fullmatch(r'[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12}', uuid):
                profiles.complete = False
                continue
            device, service, stage = _vpn_details(reader, uuid, links, device)
            if not device or not service:
                profiles.complete = False
        if device not in links:
            continue
        if not stage and kind in ('vpn', 'wireguard'):
            stage = {'activated': 'active' if kind == 'vpn' else 'configured',
                     'activating': 'starting', 'deactivated': 'down'}.get(state, '')
        profile = Profile(_brand(name, service), _SERVICES.get(service or kind, '') or _protocol_hint(name),
                          stage, kind == 'vpn')
        # NetworkManager also creates a generic TUN connection for many
        # plugin devices. Real VPN metadata has precedence in either order.
        old = profiles.get(device)
        if old and old.managed_vpn:
            if profile.managed_vpn:
                conflicts.add(device)
            continue
        profiles[device] = profile
    for name in conflicts:
        profiles.complete = False
        profiles.pop(name, None)
    return profiles


def latest_handshake(name, reader):
    if not valid_iface(name) or name.startswith('-') or name in ('all', 'interfaces'):
        return None
    output = reader('wg', 'show', name, 'latest-handshakes')
    if output is None:
        return None
    latest = 0
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 2 or not re.fullmatch(r'[0-9]{1,12}', fields[1]):
            return None
        latest = max(latest, int(fields[1]))
    return latest


def identify_tunnel(info: LinkInfo, profile=Profile(), *, mode='', handshake=None, now=None):
    """A TUN/TAP interface alone identifies neither a VPN client nor a working session."""
    if mode == 'ignore':
        return None
    name = info.name
    kind = _KINDS.get(info.kind, '')
    brand = profile.provider or _brand(name)
    hint = _protocol_hint(name)
    # Exclude common kill-switch, leak-protection and container interfaces.
    if mode != 'vpn' and (info.kind in ('bridge', 'veth', 'dummy', 'bond', 'vlan', 'vrf')
                          or re.search('kill.?switch|ipv6leak|leak.?pro', name, re.I)):
        return None
    if not (mode == 'vpn' or kind or brand or hint or profile.managed_vpn or profile.protocol
            or re.fullmatch(r'(?:tun|tap|vpn)[0-9]+', name, re.I)):
        return None
    if kind and kind not in ('TUN', 'TAP'):
        protocol, source = kind, 'Linux interface type'
    elif profile.protocol or hint:
        protocol = profile.protocol or hint
        source = 'NetworkManager' if profile.managed_vpn else 'Name hint'
    elif profile.managed_vpn:
        protocol, source = 'VPN', 'NetworkManager'
    else:
        protocol = kind or ('VPN' if mode == 'vpn' or brand else 'Tunnel')
        source = 'Marked as VPN' if mode == 'vpn' else 'Linux interface type' if kind else 'Name hint'
    vpn = bool(mode == 'vpn' or profile.managed_vpn or brand or
               protocol not in ('TUN', 'TAP', 'Tunnel', 'VPN'))
    if brand:
        source += ' · provider hint from ' + ('profile' if profile.provider else 'interface name')
    if not vpn:
        source += ' · VPN unconfirmed'
    state, reason = 'Unknown', 'Connection state unavailable'
    now = time.time() if now is None else now
    if profile.stage == 'starting':
        state, reason = 'Connecting', 'NetworkManager is establishing a connection'
    elif info.state in ('MISSING', 'ADMIN DOWN', 'DOWN') or profile.stage == 'down':
        state = 'Disconnected' if vpn else 'Interface down'
        reason = ('NetworkManager reported a disconnection' if profile.stage == 'down'
                  else 'Interface missing' if info.state == 'MISSING' else 'Interface down')
    elif profile.stage == 'active':
        state, reason = 'Connected', 'NetworkManager reports an active VPN session'
    elif handshake and 0 <= now - handshake <= _RECENT:
        state, reason = 'Connected', 'At least one peer handshook in the past 3 minutes'
    elif info.state == 'UP':
        state = 'Interface up'
        reason = ('NetworkManager profile active' if profile.stage == 'configured' else 'Link present')
        reason += ' · peer connectivity unverified'
    return Tunnel(name, info.index, brand, protocol, source, state, reason,
                  vpn, handshake, profile.managed_vpn)


@dataclass(frozen=True)
class Report:
    started: float
    tunnels: dict[str, Tunnel]
    links: dict[str, LinkInfo]
    resolvers: tuple
    general: bool
    # None means unverified (missing tools, permissions, ambiguous profile or timeout).
    plugins: frozenset[str] | None = None


def collect_network(devices, selected, modes, general=False, reader=None):
    """One bounded read for all selected links and the visible tunnel inventory."""
    started = time.monotonic()
    reader = reader or LocalReader()
    virtual = {name for name, device in devices.items() if not device.physical}
    requested = virtual.union(selected) if general else virtual
    links = link_details(requested, reader, general=general) if requested else {}
    candidates = {k: v for k, v in links.items() if k in virtual}
    profiles = active_profiles(candidates, reader) if candidates else None
    tunnels = {}
    for name, info in candidates.items():
        profile = (profiles or {}).get(name, Profile())
        mode = modes.get(devices[name].identity, '')
        tunnel = identify_tunnel(info, profile, mode=mode)
        if tunnel is None:
            continue
        if (tunnel.protocol == 'WireGuard' and name in selected
                and info.state not in ('MISSING', 'ADMIN DOWN', 'DOWN')):
            tunnel = identify_tunnel(info, profile, mode=mode,
                                     handshake=latest_handshake(name, reader))
        tunnels[name] = tunnel
    return Report(started, tunnels, {n: links[n] for n in selected if n in links} if general else {},
                  system_resolvers() if general else (), general,
                  frozenset(k for k, p in profiles.items() if p.managed_vpn)
                  if profiles is not None and profiles.complete else None)

_DOWN = ('Disconnected', 'Interface down')
_STARTING = ('Connecting', 'Reconnecting')
_UP = ('Connected', 'Interface up')


@dataclass
class Interruptions:
    count: int = 0
    seconds: float = 0.
    completed: int = 0
    unknown: int = 0


class Timeline:
    """Record transitions only for checked adapters and only within a session."""
    def __init__(self, boot):
        self.boot = boot
        self.last = {}
        self.interrupted = {}
        self.stats = {}
        self.physical_drops = {}
        self.absent = set()

    def keep(self, names):
        self.absent.intersection_update(names)
        for mapping in (self.last, self.interrupted, self.physical_drops, self.stats):
            for name in list(mapping):
                if name not in names:
                    del mapping[name]

    def reconcile(self, name, prior, current, plugins):
        """Some plugins leave a persistent TUN device after disconnect.

        Require two complete active lists before reporting this. Losing
        access to nmcli, replacing a device or a transient query failure
        cannot supply evidence of a VPN disconnection.
        """
        if (not prior or not prior.plugin or current and (
                current.plugin or current.index != prior.index or current.state in _DOWN)):
            self.absent.discard(name)
            return current
        if plugins is None or name in plugins:
            self.absent.discard(name)
        elif name in self.absent:
            return replace(prior, state='Disconnected', handshake=None,
                           reason='NetworkManager no longer lists this VPN session')
        else:
            self.absent.add(name)
        if prior.state in _DOWN:
            return prior
        return replace(prior, state='Unknown', handshake=None,
                       reason='Waiting for NetworkManager session information')

    def note_drop(self, name, mono):
        self.physical_drops[name] = mono

    def context(self, physical, mono):
        recent = sorted(name for name in physical
                        if 0 <= mono - self.physical_drops.get(name, -1000) <= 10)
        if recent:
            return 'Physical link loss also observed within 10s on ' + ', '.join(recent) + '.'
        if not physical:
            return 'No physical link monitored.'
        if all(s == 'UP' for s in physical.values()):
            return 'Monitored physical links were up at the last sample.'
        if any(s == 'UP' for s in physical.values()):
            return 'At least one monitored physical link was up.'
        return 'No monitored physical link was confirmed up.'

    def observe(self, tunnel, physical, wall=None, mono=None):
        wall = time.time() if wall is None else wall
        mono = time.monotonic() if mono is None else mono
        name = tunnel.name
        old = self.last.get(name)
        state = tunnel.state
        if old and tunnel.plugin and not old.plugin and old.state == 'Interface up' and state == 'Connecting':
            old = None  # First activation on an existing generic TUN device.
        if state == 'Unknown':
            return tunnel, None
        if state == 'Connecting' and old and (old.state in _UP or old.state in _DOWN
                                               or old.state == 'Reconnecting'):
            tunnel = replace(tunnel, state='Reconnecting')
            state = tunnel.state
        self.last[name] = tunnel
        if not old or state == old.state:
            return tunnel, None
        kind, severity = '', 'info'
        detail = tunnel.reason + '.'
        if state in (*_DOWN, 'Reconnecting') and old.state in _UP:
            if name not in self.interrupted:
                self.stats.setdefault(name, Interruptions()).count += 1
                self.interrupted[name] = (wall, mono, old.state == 'Connected')
            severity = 'warning'
            kind = ('vpn_reconnecting' if state == 'Reconnecting' else
                    'vpn_disconnected' if tunnel.vpn and old.state == 'Connected' else 'tunnel_down')
            detail += ' ' + self.context(physical, mono)
        elif state == 'Reconnecting' and old.state in _DOWN:
            kind = 'vpn_reconnecting'
        elif state in _DOWN and old.state in _STARTING:
            kind = 'vpn_disconnected' if tunnel.vpn else 'tunnel_down'
        elif state in _UP and name in self.interrupted:
            start, tick, confirmed = self.interrupted[name]
            # Seeing an interface reappear is weaker evidence than a
            # confirmed session. Never advertise that as VPN recovery.
            if state == 'Connected' or not confirmed:
                self.interrupted.pop(name)
                kind = 'vpn_restored' if state == 'Connected' else 'tunnel_up'
                elapsed = mono - tick
                stats = self.stats[name]
                if 0 <= elapsed and abs(wall - start - elapsed) <= 1:
                    stats.seconds += elapsed
                    stats.completed += 1
                    detail += f' Observed interruption · {duration(elapsed)}.'
                else:
                    stats.unknown += 1
                    detail += ' Duration unknown after a clock change or sleep.'
            # If a confirmed session was interrupted, a returning device
            # alone is not enough evidence for a recovery notification.
        elif state == 'Connected' and old.state in (*_DOWN, *_STARTING):
            kind = 'vpn_connected'
        elif state == 'Interface up' and old.state in _DOWN:
            kind = 'tunnel_up'
        if not kind:
            return tunnel, None
        return tunnel, Event(name, self.boot, wall, 'vpn', severity, kind,
                             f'{tunnel.title} · {state}. {detail}', monotonic=mono)
