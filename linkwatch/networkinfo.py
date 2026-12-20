"""In-memory Linux address information. Run only on a bounded worker.

All commands query local state. No DNS resolution or access to a VPN config
file. A system resolver is a separate observation from an interface's DNS.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import fcntl
from ipaddress import ip_address, ip_interface, IPv6Address
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import time

from .core import SYS_NET, diagnostic_env, number, read_text, valid_iface


class LocalReader:
    """One shared time budget, even on machines with many interfaces."""
    def __init__(self, seconds=3.5):
        self.until = time.monotonic() + seconds

    def __call__(self, *args):
        remaining = self.until - time.monotonic()
        if remaining <= 0:
            return None
        try:
            proc = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=diagnostic_env(),
                                  timeout=min(1., remaining))
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode or len(proc.stdout) > 4 * 1024 * 1024:
            return None
        return proc.stdout.decode('utf-8', 'replace')

    def objects(self, *args):
        try:
            value = json.loads(self(*args) or '[]')
        except (ValueError, RecursionError):
            return ()
        return [o for o in value if isinstance(o, dict)] if isinstance(value, list) else ()


@dataclass
class LinkInfo:
    name: str
    index: int | None = None
    kind: str = ''
    state: str = 'UNKNOWN'
    mac: str = ''
    addresses: list = field(default_factory=list)
    gateways: list = field(default_factory=list)
    dns: list = field(default_factory=list)
    dhcp: list = field(default_factory=list)
    on_link: set = field(default_factory=set)
    dns_source: str = ''

    def add_address(self, value):
        try:
            address = ip_interface(value)
        except ValueError:
            return
        if not address.ip.is_unspecified and address not in self.addresses:
            self.addresses.append(address)

    def add_ip(self, field, value):
        try:
            addr = ip_address(value.split('#')[0].split('%')[0])
        except (AttributeError, ValueError):
            return
        values = getattr(self, field)
        if not addr.is_unspecified and addr not in values:
            values.append(addr)


def _kernel_link(name, root):
    path = root / name
    info = LinkInfo(name, number(path / 'ifindex'))
    kind = next((s[8:] for s in (read_text(path / 'uevent') or '').splitlines()
                 if s.startswith('DEVTYPE=')), '')
    tun = number(path / 'tun_flags', 0)
    info.kind = ('tap' if tun & 2 else 'tun') if tun is not None else kind
    flags = number(path / 'flags', 16)
    carrier = number(path / 'carrier')
    info.state = ('MISSING' if not path.exists() else
                  'ADMIN DOWN' if flags is not None and not (flags & 1) else
                  'UP' if carrier == 1 else 'DOWN' if carrier == 0 else 'UNKNOWN')
    mac = read_text(path / 'address') or ''
    if re.fullmatch(r'(?i)([a-f0-9]{2}:){5}[a-f0-9]{2}', mac) and mac != '00:00:00:00:00:00':
        info.mac = mac
    return info


def _ip_details(links, objects):
    for item in objects:
        name = item.get('ifname')
        if not isinstance(name, str) or name not in links:
            continue
        info = links[name]
        if info.state == 'MISSING' or (info.index is not None and info.index != item.get('ifindex', info.index)):
            continue
        details = item.get('linkinfo')
        if isinstance(details, dict):
            kind = details.get('info_kind')
            data = details.get('info_data')
            if kind == 'tun' and isinstance(data, dict) and data.get('type') == 'tap':
                kind = 'tap'
            if isinstance(kind, str) and not (kind == 'tun' and info.kind == 'tap'):
                info.kind = kind
        addresses = item.get('addr_info')
        if not isinstance(addresses, list):
            continue
        for value in addresses:
            if isinstance(value, dict) and not (value.get('tentative') or value.get('dadfailed')):
                info.add_address(f"{value.get('local')}/{value.get('prefixlen')}")


def _fallback_addresses(links, proc):
    """Legacy primary IPv4 plus procfs IPv6 when iproute2 isn't available."""
    for info in links.values():
        if info.state == 'MISSING' or any(a.version == 4 for a in info.addresses):
            continue
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                request = struct.pack('256s', info.name.encode())
                address, mask = (socket.inet_ntoa(fcntl.ioctl(sock.fileno(), request_id, request)[20:24])
                                 for request_id in (0x8915, 0x891b))  # SIOCGIFADDR, SIOCGIFNETMASK
            info.add_address(address + '/' + mask)
        except OSError:
            pass
    for line in (read_text(proc / 'if_inet6') or '').splitlines():
        try:
            ip, index, prefix, _, flags, name = line.split()
            if name in links and not int(flags, 16) & 0x48 and links[name].index in (None, int(index, 16)):
                links[name].add_address(f'{IPv6Address(int(ip, 16))}/{int(prefix, 16)}')
        except ValueError:
            continue


def _routes(links, rows, family):
    for row in rows:
        name = row.get('dev')
        if (not isinstance(name, str) or name not in links or row.get('dst') != 'default'
                or not isinstance(row.get('flags', []), list)
                or row.get('type', 'unicast') != 'unicast' or 'linkdown' in (row.get('flags') or [])):
            continue
        if row.get('gateway'):
            links[name].add_ip('gateways', row['gateway'])
        else:
            links[name].on_link.add(family)


def _fallback_routes(links, proc, versions=(4, 6)):
    for version in versions:
        path = proc / ('route' if version == 4 else 'ipv6_route')
        for line in (read_text(path) or '').splitlines():
            fields = line.split()
            try:
                if version == 4:
                    name, dst, gateway, flags = fields[:4]
                    if dst != '00000000' or fields[7] != '00000000':
                        continue
                    addr = ip_address(struct.pack('=I', int(gateway, 16)))
                else:
                    name, gateway, flags = fields[9], fields[4], fields[8]
                    if int(fields[0], 16) or int(fields[1], 16):
                        continue
                    addr = IPv6Address(int(gateway, 16))
                bits = int(flags, 16)
                if name not in links or not bits & 1 or bits & 0x200:
                    continue
                if addr.is_unspecified:
                    links[name].on_link.add(version)
                else:
                    links[name].add_ip('gateways', str(addr))
            except (ValueError, IndexError, struct.error):
                continue


def parse_devices(links, text):
    info = None
    for line in text.splitlines():
        key, _, value = line.partition(':')
        key, value = key.partition('[')[0], value.strip()
        if key == 'GENERAL.DEVICE':
            info = links.get(value)
        elif info is not None:
            if key in ('IP4.ADDRESS', 'IP6.ADDRESS'):
                info.add_address(value)
            elif key in ('IP4.GATEWAY', 'IP6.GATEWAY'):
                info.add_ip('gateways', value)
            elif key in ('IP4.DNS', 'IP6.DNS'):
                info.add_ip('dns', value)
                if info.dns:
                    info.dns_source = 'NetworkManager'
            elif key == 'DHCP4.OPTION':
                option, _, ip = value.partition('=')
                if option.strip() in ('dhcp_server_identifier', 'server_identifier'):
                    info.add_ip('dhcp', ip.strip())


def _resolved(links, text):
    for line in text.splitlines():
        match = re.match(r'^Link (\d+) \((.+?)\):\s*(.+)$', line)
        if not match:
            continue
        info = links.get(match[2])
        if info and info.index in (None, int(match[1])) and not info.dns:
            for ip in match[3].split():
                info.add_ip('dns', ip)
            if info.dns:
                info.dns_source = 'systemd-resolved'


def _lease(info, leases):
    if not info.index or info.state != 'UP':
        return
    text = read_text(leases / str(info.index)) or ''
    lease = dict(s.split('=', 1) for s in text.splitlines() if s.startswith(
        ('SERVER_ADDRESS=', 'DNS=', 'ROUTER=', 'ADDRESS=')))
    if not any(lease.get('ADDRESS') == str(a.ip) for a in info.addresses):
        return
    info.add_ip('dhcp', lease.get('SERVER_ADDRESS'))
    for ip in lease.get('ROUTER', '').split():
        info.add_ip('gateways', ip)
    if not info.dns:
        for ip in lease.get('DNS', '').split():
            info.add_ip('dns', ip)
        if info.dns:
            info.dns_source = 'DHCP lease'


def system_resolvers(path=Path('/etc/resolv.conf')):
    result = []
    for line in (read_text(path) or '').splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == 'nameserver':
            try:
                addr = ip_address(fields[1])
            except ValueError:
                continue
            if addr not in result:
                result.append(addr)
    return tuple(result)


def link_details(names, reader, *, general=True, root=SYS_NET, proc=Path('/proc/net'),
                 leases=Path('/run/systemd/netif/leases')):
    links = {n: _kernel_link(n, root) for n in names if valid_iface(n)}
    _ip_details(links, reader.objects('ip', '-j', '-d', 'address', 'show'))
    if general:
        _fallback_addresses(links, proc)
        for family in (4, 6):
            rows = reader.objects('ip', '-j', f'-{family}', 'route', 'show', 'table', 'all', 'default')
            if rows:
                _routes(links, rows, family)
            else:
                _fallback_routes(links, proc, (family,))
        text = reader('nmcli', '-t', '-e', 'no', '-f',
                      'GENERAL.DEVICE,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS,IP6.ADDRESS,IP6.GATEWAY,IP6.DNS,DHCP4.OPTION',
                      'device', 'show')
        parse_devices(links, text or '')
        if any(not v.dns for v in links.values()):
            _resolved(links, reader('resolvectl', 'dns') or '')
        for info in links.values():
            _lease(info, leases)
    return links
