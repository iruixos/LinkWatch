"""Choose the IP owner of this particular link before reading or writing."""
from __future__ import annotations

from hashlib import sha256
from ipaddress import ip_address, ip_interface
import json
from socket import if_nametoindex

from . import networkfiles
from .ipsettings import CHANGED, Connections, Device, IPConfig, Profile, _require
from .managerbus import Bus, CONNMAN, IWD, device_name, value
from .systemtools import RequestError, installed
from .wifi import NM

AMBIGUOUS = 'Multiple services claim this adapter. Resolve the conflict in system network settings first.'


def _connman_family(props, version, dns):
    family = value(props, f'IPv{version}.Configuration', {})
    method = value(family, 'Method')
    if method in (None, 'off', 'fixed', '6to4'):
        return None
    _require(method in ('dhcp', 'auto', 'manual'))
    address = gateway = ''
    if method == 'manual':
        prefix = value(family, 'Netmask' if version == 4 else 'PrefixLength')
        address = f'{value(family, "Address")}/{prefix}'
        gateway = value(family, 'Gateway', '')
    servers = ','.join(s for s in dns if ip_address(s).version == version)
    return IPConfig.parse(version, 'manual' if method == 'manual' else 'auto',
                          address, gateway, servers, 'no', 'no')


def _connman_profile(name, index, path, props):
    _require(value(props, 'Type') in ('wifi', 'ethernet') and value(props, 'State') in ('online', 'ready')
             and not value(props, 'Immutable'), 'This ConnMan service is inactive or read-only.')
    dns = value(props, 'Nameservers.Configuration', [])
    families = tuple(_connman_family(props, version, dns) for version in (4, 6))
    _require(any(families), 'This ConnMan service uses fixed or disabled addresses.')
    config = [props.get(key) for key in ('IPv4.Configuration', 'IPv6.Configuration', 'Nameservers.Configuration')]
    token = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    device = Device(name, index, value(props, 'Type'), path, path, 'Active service', 1, 'ConnMan', token)
    return Profile(device, families)


def _connman_commands(original, proposal, props):
    original.changes(proposal)
    commands = []
    dns, dns_changed = [], False
    saved_dns = value(props, 'Nameservers.Configuration', [])
    for version, before, after in zip((4, 6), original.families, proposal.families):
        if not before:
            dns.extend(s for s in saved_dns if ip_address(s).version == version)
            continue
        _require(not after.reject and not after.ignore_dns and len(after.addresses) <= 1
                 and (after.method == 'manual' or after.method == 'auto' and not after.addresses),
                 'Use one static address or automatic settings with ConnMan.')
        dns.extend(after.dns)
        dns_changed |= before.dns != after.dns
        if (before.method, before.addresses, before.gateway) == (after.method, after.addresses, after.gateway):
            continue
        key = f'IPv{version}.Configuration'
        method = 'dhcp' if version == 4 and after.method == 'auto' else after.method
        values = [('Method', 's', method)]
        if after.addresses:
            address = ip_interface(after.addresses[0])
            values.append(('Address', 's', str(address.ip)))
            values.append(('Netmask', 's', str(address.netmask)) if version == 4 else
                          ('PrefixLength', 'y', str(address.network.prefixlen)))
            if after.gateway:
                values.append(('Gateway', 's', after.gateway))
        privacy = value(value(props, key), 'Privacy')
        if version == 6 and privacy in ('disabled', 'enabled', 'preferred'):
            values.append(('Privacy', 's', privacy))
        commands.append(('sv', key, 'a{sv}', str(len(values)), *(x for row in values for x in row)))
    if dns_changed:
        commands.append(('sv', 'Nameservers.Configuration', 'as', str(len(dns)), *dns))
    return commands


class Profiles:
    def __init__(self, cancel):
        self.cancel = cancel
        self.bus = Bus(cancel)
        self.nm = Connections(cancel)

    def _iwd(self, name):
        # Running iwd alone says nothing about IP ownership. It may be a
        # Wi-Fi backend of another service. Require positive daemon evidence.
        try:
            info, = self.bus.call(IWD, '/net/connman/iwd', IWD + '.Daemon', 'GetInfo')
        except RequestError:
            return None
        if value(info, 'NetworkConfigurationEnabled') is not True:
            return None
        objects = self.bus.iwd()
        for path, obj in objects.items():
            if value(obj.get(IWD+'.Device'), 'Name') != name:
                continue
            station = obj.get(IWD+'.Station')
            if value(station, 'State') != 'connected':
                continue
            network = objects.get(value(station, 'ConnectedNetwork'), {}).get(IWD+'.Network')
            known = objects.get(value(network, 'KnownNetwork'), {}).get(IWD+'.KnownNetwork')
            _require(value(info, 'StateDirectory') == '/var/lib/iwd' and known
                     and value(network, 'Device') == path and value(network, 'Connected') is True
                     and value(known, 'Name') == value(network, 'Name')
                     and value(known, 'Type') == value(network, 'Type'), networkfiles.COMPLEX)
            return value(known, 'Name'), value(known, 'Type')
        return None

    def _owner(self, name, index):
        networkfiles.validate_link(name, index)
        _require(if_nametoindex(name) == index, CHANGED)
        services = self.bus.names() if installed('busctl') else ()
        nm = False
        if NM in services or not services and installed('nmcli'):
            managed, = self.nm._get(['GENERAL.NM-MANAGED'], 'device', 'show', name)
            _require(managed in ('yes', 'no'))
            nm = managed == 'yes'
        conn = [(p, v) for p, v in self.bus.services().items() if device_name(v) == name and
                value(v, 'State') in ('online', 'ready')] if CONNMAN in services else []
        source = networkfiles.identify(name, index)
        wifi = self._iwd(name) if IWD in services else None
        _require(int(nm) + len(conn) + bool(source) + bool(wifi) <= 1, AMBIGUOUS)
        if nm:
            return 'NetworkManager', None
        if conn:
            return 'ConnMan', conn[0]
        if wifi:
            return networkfiles.IWD_IP, wifi
        _require(source, 'No supported IP manager owns this adapter. Check the service or bring the link up first.')
        return source, None

    def read(self, name, index, *, authorize=False):
        manager, data = self._owner(name, index)
        if manager == 'NetworkManager':
            return self.nm.read(name, index)
        if manager == 'ConnMan':
            return _connman_profile(name, index, *data)
        from .profile_access import load
        return load(manager, name, index, self.cancel, authorize)

    def apply(self, original, proposal, live):
        original.changes(proposal)
        device = original.device
        manager, data = self._owner(device.name, device.index)
        _require(manager == device.manager, CHANGED)
        if manager == 'NetworkManager':
            return self.nm.apply(original, proposal, live)
        if manager == 'ConnMan':
            _require(live and _connman_profile(device.name, device.index, *data) == original, CHANGED)
            commands = _connman_commands(original, proposal, data[1])
            try:
                for args in commands:
                    self.bus.call(CONNMAN, device.path, CONNMAN+'.Service', 'SetProperty', *args, write=True)
                current = self.read(device.name, device.index)
                _require(current.device.path == device.path and current.families == proposal.families)
            except (RequestError, OSError, AttributeError):
                raise RequestError('ConnMan could not confirm all settings. Some changes may already be live. '
                                   'Refresh and check the connection before retrying.') from None
            return 'ConnMan saved the profile. Settings verified. Check the live connection.'
        from .profile_access import save
        return save(original, proposal, live, self.cancel)
