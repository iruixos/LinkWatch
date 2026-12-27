"""Read a managed link and apply a confirmed, typed set of profile changes.

Only the IP fields shown for review may become nmcli arguments. No secrets,
connection names, shell fragments or arbitrary properties enter the write.
"""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address, ip_interface, IPv4Network
import json
import re
from socket import if_nametoindex
from uuid import UUID

from .systemtools import RequestError, installed, run_system

CHANGED = 'The adapter or connection changed. Refresh and review the current settings.'
UNMANAGED = 'Select a connected Ethernet or Wi-Fi adapter managed by NetworkManager.'
UNAVAILABLE = 'Could not read this NetworkManager profile. Check the connection and your access.'
NM = 'org.freedesktop.NetworkManager'
FIELDS = ('method', 'addresses', 'gateway', 'dns', 'ignore-auto-dns', 'never-default')
LABELS = ('Address method', 'Addresses', 'Gateway', 'DNS servers', 'Ignore automatic DNS',
          'Never the default route', 'Reject DHCP offers from')
METHODS = {'auto': 'Automatic', 'manual': 'Manual (static)', 'dhcp': 'DHCPv6 only'}


def _require(ok, message=UNAVAILABLE):
    if not ok:
        raise RequestError(message)


def _address(value, version, label, *, local=False):
    try:
        address = ip_address(value.strip())
    except ValueError:
        address = None
    _require(address and address.version == version and '%' not in str(address)
             and not address.is_multicast and not address.is_unspecified
             and (local or not address.is_loopback) and str(address) != '255.255.255.255',
             f'Enter a valid IPv{version} {label}.')
    return address


def _prefix(text, version):
    text = text.strip().removeprefix('/')
    if version == 4 and '.' in text:
        try:
            network = IPv4Network('0.0.0.0/' + text)
            if str(network.netmask) == text and network.prefixlen:
                return network.prefixlen
        except ValueError:
            pass
    elif re.fullmatch('[0-9]{1,3}', text) and 0 < int(text) <= (32 if version == 4 else 128):
        return int(text)
    raise RequestError('Enter a contiguous IPv4 netmask or prefix from 1 to 32.' if version == 4
                       else 'Enter an IPv6 prefix from 1 to 128.')


def _items(text):
    items = tuple(value for value in re.split(r'[,\s]+', text.strip()) if value)
    _require(len(items) <= 64, 'Use at most 64 values per field.')
    return items


def _host(value, version):
    text, _, bits = value.partition('/')
    host = _address(text, version, 'address')
    interface = ip_interface(f'{host}/{_prefix(bits, version)}')
    _require(version != 4 or interface.network.prefixlen >= 31 or
             host not in (interface.network.network_address, interface.network.broadcast_address),
             'Use a host address within the subnet.')
    return interface


def _reject(value):
    text, slash, bits = value.partition('/')
    server = _address(text, 4, 'DHCP server')
    return f'{server}/{_prefix(bits, 4)}' if slash else str(server)


@dataclass(frozen=True)
class IPConfig:
    version: int
    method: str
    addresses: tuple[str, ...]
    gateway: str
    dns: tuple[str, ...]
    ignore_dns: bool
    never_default: bool
    reject: tuple[str, ...] = ()

    @classmethod
    def parse(cls, version, method, addresses, gateway, dns, ignore_dns, never_default, reject=''):
        _require(version in (4, 6) and (method in ('auto', 'manual') or version == 6 and method == 'dhcp'),
                 'This address method is managed outside the editor.')
        _require(ignore_dns in ('yes', 'no') and never_default in ('yes', 'no'))
        hosts = tuple(_host(item, version) for item in _items(addresses))
        _require(hosts or method != 'manual', 'Enter a static address and prefix.')
        _require(len({h.ip for h in hosts}) == len(hosts), 'Remove duplicate IP addresses.')
        if gateway:
            gw = _address(gateway, version, 'gateway')
            _require(never_default == 'no', 'This profile does not allow a default route.')
            _require(hosts and all(gw != h.ip for h in hosts) and
                     ((version == 6 and gw.is_link_local) or any(
                         gw in h.network and (version == 6 or h.network.prefixlen >= 31 or
                         gw not in (h.network.network_address, h.network.broadcast_address)) for h in hosts)),
                     'Use a different, reachable gateway on the selected subnet.')
            gateway = str(gw)
        servers = tuple(str(_address(item, version, 'DNS server', local=True)) for item in _items(dns))
        excluded = tuple(_reject(item) for item in _items(reject))
        _require(len(set(servers)) == len(servers) and len(set(excluded)) == len(excluded),
                 'Remove duplicate server entries.')
        _require(version == 4 or not excluded)
        return cls(version, method, tuple(map(str, hosts)), gateway, servers,
                   ignore_dns == 'yes', never_default == 'yes', excluded)

    def values(self):
        values = (self.method, ','.join(self.addresses), self.gateway, ','.join(self.dns),
                  'yes' if self.ignore_dns else 'no', 'yes' if self.never_default else 'no')
        return values + ((','.join(self.reject),) if self.version == 4 else ())

    def changes(self, new):
        _require(new.version == self.version and self.never_default == new.never_default, CHANGED)
        _require(IPConfig.parse(self.version, *new.values()) == new)
        fields = FIELDS + ('dhcp-reject-servers',)
        return tuple((f'ipv{self.version}.{field}', label, old, value)
                     for field, label, old, value in zip(fields, LABELS, self.values(), new.values())
                     if old != value)


@dataclass(frozen=True)
class Device:
    name: str
    index: int
    kind: str
    path: str
    active: str
    uuid: str
    version: int
    manager: str = 'NetworkManager'
    token: str = ''


@dataclass(frozen=True)
class Profile:
    device: Device
    families: tuple[IPConfig | None, IPConfig | None]

    def changes(self, new):
        _require(self.device == new.device and len(new.families) == 2, CHANGED)
        changes = []
        for before, after in zip(self.families, new.families):
            _require((before is None) == (after is None), CHANGED)
            if before:
                changes.extend(before.changes(after))
        _require(changes, 'No changes to review.')
        return changes


class Connections:
    def __init__(self, cancel):
        self.cancel = cancel

    def _nm(self, *args, write=False):
        path = installed('nmcli')
        _require(path, 'Install NetworkManager and its nmcli tool to edit IP settings.')
        wait = 35 if write else 5
        code, text = run_system([path, '--colors', 'no', '--wait', str(wait), *args],
                                timeout=wait+2, cancel=self.cancel)
        _require(not code, 'NetworkManager did not confirm the save. Check authorization and refresh.'
                 if write else UNAVAILABLE)
        return text

    def _get(self, fields, *args):
        values = self._nm('--escape', 'no', '-g', ','.join(fields), *args).splitlines()
        _require(len(values) == len(fields))
        return values

    def _bus(self, path, method, *args):
        tool = installed('busctl')
        if not tool:
            return None
        write = method == 'Reapply'
        wait = 35 if write else 4
        code, text = run_system([tool, '--system', '--no-pager', '--json=short', '--auto-start=no',
                                f'--timeout={wait}s', '--allow-interactive-authorization=' + ('yes' if write else 'no'),
                                'call', NM, path, NM + '.Device', method, *args],
                                timeout=wait+2, cancel=self.cancel)
        return None if code else text

    def _device(self, name, index):
        _require(index and re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,14}', name), UNMANAGED)
        try:
            _require(if_nametoindex(name) == index, CHANGED)
        except OSError:
            raise RequestError(CHANGED) from None
        kind, state, path, active, uuid = self._get(
            ('GENERAL.TYPE', 'GENERAL.STATE', 'GENERAL.DBUS-PATH', 'GENERAL.CON-PATH', 'GENERAL.CON-UUID'),
            'device', 'show', name)
        _require(kind in ('ethernet', 'wifi') and state.partition(' ')[0] == '100'
                 and re.fullmatch('/org/freedesktop/NetworkManager/Devices/[0-9]+', path)
                 and re.fullmatch('/org/freedesktop/NetworkManager/ActiveConnection/[0-9]+', active), UNMANAGED)
        try:
            _require(str(UUID(uuid)) == uuid, CHANGED)
            version = 0
            result = self._bus(path, 'GetAppliedConnection', 'u', '0')
            if result:
                settings, version = json.loads(result)['data']
                _require(settings['connection']['uuid']['data'] == uuid
                         and type(version) is int and version > 0, CHANGED)
        except (ValueError, TypeError, KeyError, RecursionError):
            raise RequestError(CHANGED) from None
        return Device(name, index, kind, path, active, uuid, version)

    def _families(self, device):
        fields = [f'ipv{v}.{key}' for v in (4, 6) for key in FIELDS + (('dhcp-reject-servers',) if v == 4 else ())]
        values = self._get([*fields, 'connection.type', 'connection.uuid'], 'connection', 'show', 'uuid', device.uuid)
        _require(values[-1] == device.uuid and values[-2] ==
                 ('802-3-ethernet' if device.kind == 'ethernet' else '802-11-wireless'), CHANGED)
        families = []
        for version, settings in ((4, values[:7]), (6, values[7:-2])):
            try:
                families.append(IPConfig.parse(version, *settings))
            except RequestError:
                # Never simplify an unsupported address/DNS form, even on save.
                families.append(None)
        _require(any(families), 'This profile uses IP settings the editor cannot safely change.')
        return tuple(families)

    def read(self, name, index):
        device = self._device(name, index)
        return Profile(device, self._families(device))

    def apply(self, original, proposal, live):
        changes = original.changes(proposal)
        dev = original.device
        _require(not live or dev.version, CHANGED)
        _require(self.read(dev.name, dev.index) == original, CHANGED)
        args = [item for key, _, _, value in changes for item in (key, value)]
        try:
            self._nm('connection', 'modify', 'uuid', dev.uuid, *args, write=True)
            _require(self._families(dev) == proposal.families)
        except RequestError:
            raise RequestError('Could not verify the save. Check authorization and refresh the profile '
                               'before retrying. No live reapply was requested.') from None
        if not live:
            return 'Profile saved and verified. Reconnect to use these settings.'
        try:
            _require(self._device(dev.name, dev.index) == dev, CHANGED)
            # Empty settings = use the saved profile. The device rejects a
            # changed version atomically, including a switch to another AP/profile.
            result = self._bus(dev.path, 'Reapply', 'a{sa{sv}}tu', '0', str(dev.version), '0')
            _require(result is not None)
        except RequestError:
            return ('Profile saved and verified. Live application was not confirmed. Check the link '
                    'and reconnect to use the saved settings if needed.')
        return 'Profile saved and verified. NetworkManager accepted the live changes. Check the link details.'
