"""Read and render single-adapter IP settings for Linux file-backed managers.

The on-disk target comes from live manager state, never a path supplied by the
editor. Only concrete, unambiguous profiles can be changed. The same parser
is run again on the proposed bytes before opening any configuration for save.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from ipaddress import ip_address, ip_interface
from pathlib import Path
import re
import stat
import sys

from .ipsettings import CHANGED, Device, IPConfig, Profile, _require
from .systemtools import RequestError

NETWORKD = 'systemd-networkd'
NETPLAN = 'Netplan'
IFUP = 'ifupdown'
DHCPCD = 'dhcpcd'
IWD_IP = 'iwd'
MANAGERS = (NETWORKD, NETPLAN, IFUP, DHCPCD, IWD_IP)
COMPLEX = ('This profile has shared, generated or advanced settings. '
           'Use the owning service’s configuration tool to preserve them.')
LIMIT = 512 * 1024


def validate_link(name, index):
    _require(type(index) is int and index > 0 and isinstance(name, str)
             and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}', name) and name != 'lo', CHANGED)


def _small(path):
    with path.open('rb') as stream:
        data = stream.read(LIMIT + 1)
    _require(len(data) <= LIMIT, COMPLEX)
    return data.decode('utf-8')


def _runtime(path):
    try:
        return _small(path)
    except FileNotFoundError:
        return ''


def _network_file(index, root):
    fields = dict(line.split('=', 1) for line in _runtime(root / f'run/systemd/netif/links/{index}').splitlines()
                  if '=' in line and not line.startswith('#'))
    if fields.get('ADMIN_STATE') not in ('configured', 'configuring'):
        return ''
    return fields.get('NETWORK_FILE', '')


def dhcpcd_instance(name, root=Path('/')):
    for candidate in (f'dhcpcd/{name}.pid', f'dhcpcd/{name}-4.pid', f'dhcpcd-{name}.pid', f'dhcpcd-{name}-4.pid'):
        pid = _runtime(root / 'run' / candidate).strip()
        if pid.isdecimal() and len(pid) <= 10 and _runtime(root / f'proc/{pid}/comm').strip() == 'dhcpcd':
            args = _runtime(root / f'proc/{pid}/cmdline').split('\0')[1:]
            _require(not any(arg.startswith(('-f', '--config')) for arg in args), COMPLEX)
            return ('-4', name) if candidate.endswith(name+'-4.pid') else (name,)
    return ()


def identify(name, index, root=Path('/')):
    validate_link(name, index)
    path = _network_file(index, root)
    found = []
    if path:
        found.append(NETPLAN if path.startswith('/run/systemd/network/10-netplan-') else NETWORKD)
    if f'{name}={name}' in _runtime(root / 'run/network/ifstate').splitlines():
        found.append(IFUP)
    if not found and dhcpcd_instance(name, root):
        # ifupdown can invoke dhcpcd itself. Do not take over that child.
        found.append(DHCPCD)
    _require(len(found) <= 1, 'More than one file-based service claims this adapter.')
    return found[0] if found else ''


def _trusted(path, root):
    # The sealed helper always uses /. Tests use disposable trees.
    _require(path.is_relative_to(root) and '..' not in path.parts, COMPLEX)
    for parent in (path, *path.parents):
        info = parent.lstat()
        _require(not stat.S_ISLNK(info.st_mode) and
                 (root != Path('/') or info.st_uid == 0 and not info.st_mode & 0o022), COMPLEX)
        if parent == path:
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, COMPLEX)
        if parent == root:
            break
    return path


def _bool(value, default=False):
    if value is None:
        return default
    if value in ('yes', 'true', 'on', '1', True):
        return True
    _require(value in ('no', 'false', 'off', '0', False), COMPLEX)
    return False


def _config(v, method, addresses, gateways, dns, ignore=False, reject=()):
    hosts = [a for a in addresses if ip_interface(a).version == v]
    routes = [g for g in gateways if ip_address(g).version == v]
    servers = [s for s in dns if ip_address(s).version == v]
    if not hosts and not method:
        _require(not routes and not servers, COMPLEX)
        return None
    _require(len(routes) <= 1, COMPLEX)
    return IPConfig.parse(v, method or 'manual', ','.join(hosts), next(iter(routes), ''), ','.join(servers),
                          'yes' if ignore else 'no', 'no', ','.join(reject))


def _networkd(data, name):
    sections = {}
    section = ''
    lines = data.splitlines(keepends=True)
    entries = {}
    for i, line in enumerate(lines):
        text = line.strip()
        if not text or text.startswith(('#', ';')):
            continue
        _require(not text.endswith('\\'), COMPLEX)
        if text.startswith('['):
            section = text
            _require(section not in ('[Route]', '[Address]', '[DHCPServer]', '[RoutingPolicyRule]'), COMPLEX)
            sections.setdefault(section, []).append(i)
            continue
        key, sep, value = text.partition('=')
        _require(sep, COMPLEX)
        entries.setdefault((section, key.strip()), []).append((i, value.strip()))

    def values(section, key):
        return [s for _, s in entries.get((section, key), [])]

    def single(section, key, default=None):
        items = values(section, key)
        _require(len(items) <= 1, COMPLEX)
        return items[0] if items else default

    def words(section, key):
        return ' '.join(values(section, key)).split()

    net, v4, v6, ra = '[Network]', '[DHCPv4]', '[DHCPv6]', '[IPv6AcceptRA]'
    _require(single('[Match]', 'Name') == name and len(sections.get(net, ())) == 1, COMPLEX)
    method = single(net, 'DHCP', 'no')
    d4 = method == 'ipv4' if method in ('ipv4', 'ipv6') else _bool(method)
    d6 = method == 'ipv6' if method in ('ipv4', 'ipv6') else d4
    accepts = _bool(single(net, 'IPv6AcceptRA'), True)
    _require(not values('[DHCP]', 'UseDNS') and not values(v4, 'AllowList') and
             not values(v4, 'BlackList') and not values(v4, 'WhiteList'), COMPLEX)
    dns6 = _bool(single(v6, 'UseDNS'), True)
    ra_dns = _bool(single(ra, 'UseDNS'), True)
    _require(not d6 or not accepts or dns6 == ra_dns, COMPLEX)
    shared = (words(net, 'Address'), words(net, 'Gateway'), words(net, 'DNS'))
    a = _config(4, 'auto' if d4 else '', *shared, not _bool(single(v4, 'UseDNS'), True), words(v4, 'DenyList'))
    b = _config(6, 'auto' if accepts else 'dhcp' if d6 else '', *shared, not (ra_dns if accepts else dns6))

    def render(families):
        new4, new6 = families
        selected = [item for item in families if item]
        changes = {}
        if (a and a.method != new4.method) or (b and b.method != new6.method):
            use4 = bool(new4 and new4.method == 'auto')
            use6 = d6 if not b or b.method == new6.method else new6.method in ('dhcp', 'auto')
            changes[net, 'DHCP'] = ['yes' if use4 and use6 else 'ipv4' if use4 else 'ipv6' if use6 else 'no']
            if b and b.method != new6.method:
                changes[net, 'IPv6AcceptRA'] = ['yes' if new6.method == 'auto' else 'no']
                # A client waiting for an RA cannot obtain a lease when the
                # same profile explicitly disables router advertisements.
                without = single(v6, 'WithoutRA')
                _require(without in (None, 'no', 'solicit'), COMPLEX)
                if new6.method == 'dhcp':
                    changes[v6, 'WithoutRA'] = ['solicit']
                elif without == 'solicit':
                    changes[v6, 'WithoutRA'] = []
        for attr, key in (('addresses', 'Address'), ('gateway', 'Gateway'), ('dns', 'DNS')):
            if any(before and getattr(before, attr) != getattr(after, attr)
                   for before, after in zip((a, b), families)):
                changes[net, key] = ([item.gateway for item in selected if item.gateway] if key == 'Gateway'
                                     else [s for item in selected for s in getattr(item, attr)])
        if a and a.reject != new4.reject:
            changes[v4, 'DenyList'] = [' '.join(new4.reject)] if new4.reject else []
        for old, new, targets in ((a, new4, (v4,)), (b, new6, (v6, ra))):
            if old and old.ignore_dns != new.ignore_dns:
                for target in targets:
                    changes[target, 'UseDNS'] = ['no' if new.ignore_dns else 'yes']
        output = lines.copy()
        extra = {}
        for (group, key), values_ in changes.items():
            for i, _ in entries.get((group, key), []):
                output[i] = ''
            extra.setdefault(group, []).extend(f'{key}={s}\n' for s in values_)
        for group, additions in extra.items():
            if group in sections:
                header = sections[group][-1]
                output[header] = output[header].rstrip() + '\n' + ''.join(additions)
            elif additions:
                output.extend(['\n', group + '\n', *additions])
        return ''.join(output)
    return (a, b), render


def _interface_sources(root, name):
    """Require the exact stanza to be included by the main configuration."""
    main = root / 'etc/network/interfaces'
    directory = main.parent / 'interfaces.d'
    included = {main}
    paths = [main, *(p for p in directory.glob('*') if p.is_file() and not p.name.startswith('.'))]
    candidates = []
    for path in paths:
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', path.name):
            continue
        data = _small(_trusted(path, root))
        if re.search(r'(?m)^\s*iface\s+' + re.escape(name) + r'\s', data):
            candidates.append(path)
        for line in data.splitlines():
            parts = line.split()
            if not parts or parts[0] not in ('source', 'source-directory'):
                continue
            _require(path == main and len(parts) == 2, COMPLEX)
            target = parts[1].removeprefix('/etc/network/').rstrip('/')
            if parts[0] == 'source-directory':
                _require(target == 'interfaces.d', COMPLEX)
                included.update(p for p in paths[1:] if re.fullmatch('[a-zA-Z0-9_-]+', p.name))
            else:
                _require(re.fullmatch(r'interfaces\.d/[a-zA-Z0-9_*.-]+', target), COMPLEX)
                included.update(p for p in paths[1:] if p.match(target))
    _require(all(path in included for path in candidates), COMPLEX)
    return candidates


def _interfaces(data, name):
    lines = data.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines)
              if re.match(r'^\s*(?:iface|auto|allow-\S+|mapping|source|source-directory)\s', line)]
    indexed, families = {}, [None, None]
    for i, end in zip(starts, starts[1:] + [len(lines)]):
        header = lines[i].split()
        if header[:2] != ['iface', name]:
            continue
        _require(len(header) == 4 and header[2] in ('inet', 'inet6'), COMPLEX)
        number = int(header[2] == 'inet6')
        v = (4, 6)[number]
        _require(number not in indexed and header[3] in ('dhcp', 'static', 'auto'), COMPLEX)
        options, indices = {}, []
        for at in range(i+1, end):
            words = lines[at].split()
            if not words or words[0].startswith('#'):
                continue
            _require(not lines[at].rstrip().endswith('\\'), COMPLEX)
            if words[0] in ('address', 'netmask', 'gateway', 'dns-nameservers'):
                _require(words[0] not in options and len(words) >= 2, COMPLEX)
                options[words[0]] = words[1:]
                indices.append(at)
            elif words[0] in ('up', 'down', 'pre-up', 'post-up', 'pre-down', 'post-down', 'pointopoint',
                              'broadcast', 'network'):
                raise RequestError(COMPLEX)
        method = {'dhcp': 'auto' if number == 0 else 'dhcp', 'auto':'auto', 'static':'manual'}[header[3]]
        addresses = options.get('address', [])
        if addresses and '/' not in addresses[0]:
            _require(len(options.get('netmask', [])) == 1, COMPLEX)
            addresses[0] += '/' + options['netmask'][0]
        _require(len(addresses) == int(method == 'manual') and len(options.get('gateway', [])) <= 1, COMPLEX)
        families[number] = IPConfig.parse(v, method, ','.join(addresses), ''.join(options.get('gateway', [])),
                                          ','.join(options.get('dns-nameservers', [])), 'no', 'no')
        indexed[number] = i, indices
    _require(indexed, COMPLEX)

    def render(configs):
        output = lines.copy()
        for n, (i, indices) in indexed.items():
            item = configs[n]
            if item == families[n]:
                continue
            _require(len(item.addresses) == int(item.method == 'manual') and not item.reject
                     and not item.ignore_dns, COMPLEX)
            mode = 'static' if item.method == 'manual' else 'auto' if n and item.method == 'auto' else 'dhcp'
            updated = [f'iface {name} {"inet6" if n else "inet"} {mode}\n']
            if item.addresses:
                updated.append(f'    address {item.addresses[0]}\n')
            if item.gateway:
                updated.append(f'    gateway {item.gateway}\n')
            if item.dns:
                updated.append('    dns-nameservers ' + ' '.join(item.dns) + '\n')
            output[i] = ''.join(updated)
            for at in indices:
                output[at] = ''
        return ''.join(output)
    return tuple(families), render


def _dhcpcd_profile(data, name):
    lines = data.splitlines(keepends=True)
    scope, start, keys, indices = '', None, {}, []
    rejected = []
    for i, line in enumerate(lines):
        text = line.strip()
        if not text or text.startswith('#'):
            continue
        words = text.split()
        if words[0] in ('interface', 'ssid', 'profile', 'fallback'):
            scope = text
            if words == ['interface', name]:
                _require(start is None, COMPLEX)
                scope, start = name, i
            continue
        if scope not in ('', name):
            continue
        _require(words[0] not in ('include', 'noipv4', 'nodhcp', 'inform', 'denyinterfaces', 'allowinterfaces',
                                  'whitelist', 'anonymous'),
                 COMPLEX)
        if words[0] == 'blacklist':
            _require(scope == name and len(words) == 2, COMPLEX)
            rejected.append(words[1])
            indices.append(i)
        if words[0] == 'static':
            key, _, value_ = text[7:].partition('=')
            _require(scope == name and key in ('ip_address', 'routers', 'domain_name_servers')
                     and key not in keys, COMPLEX)
            keys[key] = value_
            indices.append(i)
    _require(start is not None, COMPLEX)
    cfg = IPConfig.parse(4, 'manual' if 'ip_address' in keys else 'auto', keys.get('ip_address', ''),
                         keys.get('routers', ''), keys.get('domain_name_servers', ''), 'no', 'no', ','.join(rejected))

    def render(configs):
        item = configs[0]
        _require(len(item.addresses) == int(item.method == 'manual') and not item.ignore_dns, COMPLEX)
        output = lines.copy()
        output[start] = lines[start].rstrip() + '\n' + ''.join('blacklist ' + ip + '\n' for ip in item.reject)
        for key, val in (('ip_address', ''.join(item.addresses)), ('routers', item.gateway),
                         ('domain_name_servers', ' '.join(item.dns))):
            if val:
                output[start] += f'static {key}={val}\n'
        for i in indices:
            output[i] = ''
        return ''.join(output)
    return (cfg, None), render


def _iwd_filename(wifi):
    _require(isinstance(wifi, tuple) and len(wifi) == 2, CHANGED)
    name, security = wifi
    _require(isinstance(name, str) and 0 < len(name.encode()) <= 32 and '\0' not in name
             and security in ('psk', 'open', '8021x'), COMPLEX)
    base = name if re.fullmatch('[a-zA-Z0-9_ -]+', name) else '=' + name.encode().hex()
    return f'{base}.{security}'


def _iwd_profile(data):
    # iwd monitors these files. Leave the entire non-IP content byte-for-byte
    # intact, including encrypted keys and certificates. Never enable IPv6
    # when the network inherits an unknown global policy.
    lines = data.splitlines(keepends=True)
    headers, values, indices = {}, {4:{}, 6:{}}, {4:[], 6:[]}
    section = None
    for i, line in enumerate(lines):
        text = line.strip()
        if not text or text.startswith('#'):
            continue
        if text.startswith('['):
            section = {'[IPv4]':4, '[IPv6]':6}.get(text)
            if section:
                _require(section not in headers, COMPLEX)
                headers[section] = i
            continue
        if section:
            key, eq, value = text.partition('=')
            key = key.strip()
            _require(eq and key not in values[section] and key != 'Broadcast', COMPLEX)
            values[section][key] = value.strip()
            if key in ('Address', 'Gateway', 'DNS', 'Netmask'):
                indices[section].append(i)

    def family(v):
        cfg = values[v]
        if v == 6 and not _bool(cfg.get('Enabled')):
            return None
        host = cfg.get('Address', '')
        gateway = cfg.get('Gateway', '')
        _require(bool(host) == bool(gateway) and ('Netmask' not in cfg or v == 4 and host), COMPLEX)
        if host and v == 4:
            host += '/' + cfg.get('Netmask', '255.255.255.0')
        elif host and '/' not in host:
            host += '/128'
        return IPConfig.parse(v, 'manual' if host else 'auto', host, gateway, cfg.get('DNS', ''), 'no', 'no')

    families = family(4), family(6)

    def render(configs):
        output = lines.copy()
        for before, item in zip(families, configs):
            if before == item:
                continue
            _require(item.method in ('auto', 'manual') and not item.ignore_dns and not item.reject
                     and len(item.addresses) == int(item.method == 'manual'), COMPLEX)
            v, block = item.version, f'[IPv{item.version}]\n'
            if item.addresses:
                _require(item.gateway, 'Enter a gateway for a static iwd address.')
                address = ip_interface(item.addresses[0])
                block += (f'Address={address.ip}\nNetmask={address.netmask}\n' if v == 4
                          else f'Address={address}\n')
                block += f'Gateway={item.gateway}\n'
            if item.dns:
                block += 'DNS=' + ' '.join(item.dns) + '\n'
            for at in indices[v]:
                output[at] = ''
            if v in headers:
                output[headers[v]] = block
            else:
                output.extend(['\n', block])
        return ''.join(output)
    return families, render


def _yaml():
    # Ubuntu and Debian ship the netplan CLI and PyYAML in dist-packages.
    # The privileged interpreter runs isolated with site processing disabled.
    if sys.flags.isolated and sys.flags.no_site and '/usr/lib/python3/dist-packages' not in sys.path:
        sys.path.append('/usr/lib/python3/dist-packages')
    try:
        import yaml
        return yaml
    except ImportError:
        raise RequestError('Netplan editing needs the distribution’s python3-yaml package.') from None


def _np_mapping(source, name, key):
    """Find an exact link, excluding YAML constructs shared across devices."""
    yaml = _yaml()
    try:
        if any(isinstance(t, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken)) for t in yaml.scan(source)):
            raise RequestError(COMPLEX)
        tree = yaml.compose(source, Loader=yaml.SafeLoader)
        if tree is None:
            return None
        for group in ('ethernets', 'wifis'):
            node = tree
            for component in ('network', group, key):
                _require(isinstance(node, yaml.MappingNode), COMPLEX)
                values = [val for k, val in node.value if k.value == component]
                if not values:
                    break
                _require(len(values) == 1, COMPLEX)
                node = values[0]
            else:
                _require(isinstance(node, yaml.MappingNode) and not node.flow_style, COMPLEX)
                _require(len({k.value for k, _ in node.value}) == len(node.value), COMPLEX)
                raw = yaml.safe_load(source)['network'][group][key]
                concrete = raw.get('set-name', raw.get('match', {}).get('name', key))
                _require(concrete == name and raw.get('renderer', 'networkd') == 'networkd', COMPLEX)
                return node, raw
    except (yaml.YAMLError, AttributeError, TypeError, KeyError, RecursionError):
        raise RequestError(COMPLEX) from None
    return None


def _netplan(data, name, key):
    yaml = _yaml()
    node, cfg = _np_mapping(data, name, key)
    _require(not any(k in cfg for k in ('routing-policy', 'openvswitch', 'networkmanager', 'ipv6-address-token')),
             COMPLEX)
    addresses = cfg.get('addresses', [])
    servers = cfg.get('nameservers', {})
    routes = cfg.get('routes', [])
    _require(isinstance(addresses, list) and all(isinstance(a, str) and '/' in a for a in addresses)
             and isinstance(servers, dict) and isinstance(routes, list), COMPLEX)
    defaults = {}
    for i, route in enumerate(routes):
        if route.get('to') in ('default', '0.0.0.0/0', '::/0'):
            v = ip_address(route['via']).version
            _require(v not in defaults and 'table' not in route, COMPLEX)
            defaults[v] = i
    gateways = [routes[i]['via'] for i in defaults.values()]
    families = []
    for v in (4, 6):
        if cfg.get(f'gateway{v}'):
            gateways.append(cfg[f'gateway{v}'])
        dhcp = _bool(cfg.get(f'dhcp{v}'))
        ra = v == 6 and _bool(cfg.get('accept-ra'), True)
        mode = 'auto' if ra or v == 4 and dhcp else 'dhcp' if dhcp else ''
        override = cfg.get(f'dhcp{v}-overrides', {})
        use_dns = _bool(override.get('use-dns'), True)
        if v == 6:
            ra_dns = _bool(cfg.get('ra-overrides', {}).get('use-dns'), True)
            # One checkbox cannot describe two independently configured DNS
            # policies. Never silently replace one with the other's setting.
            _require(not (ra and dhcp) or use_dns == ra_dns,
                     'This profile has different IPv6 DNS policies for DHCP and router advertisements.')
            if ra or (not dhcp and 'use-dns' not in override):
                use_dns = ra_dns
        families.append(_config(v, mode, addresses, gateways, servers.get('addresses', []),
                                not use_dns))

    def render(configs):
        # Only replace changed IP keys in this one mapping. In particular do
        # not re-serialise access-points, credentials or other interfaces.
        updated = dict(cfg)
        selected = [item for item in configs if item]
        pending = routes.copy()
        for old, new in zip(families, configs):
            if not old or old == new:
                continue
            v = new.version
            _require(not new.reject, COMPLEX)
            if old.method != new.method:
                # Netplan cannot set networkd's WithoutRA=solicit. Retain
                # existing DHCP-only profiles, but do not create broken ones.
                _require(new.method != 'dhcp', 'Use automatic IPv6 or edit DHCPv6 in the system network settings.')
                updated[f'dhcp{v}'] = new.method in ('auto', 'dhcp')
                if v == 6:
                    updated['accept-ra'] = new.method == 'auto'
            if old.gateway != new.gateway:
                updated.pop(f'gateway{v}', None)
                if v in defaults:
                    i = defaults[v]
                    pending[i] = dict(routes[i], via=new.gateway) if new.gateway else None
                elif new.gateway:
                    pending.append({'to':'default', 'via':new.gateway})
            if old.addresses != new.addresses:
                updated['addresses'] = [a for c in selected for a in c.addresses]
            if old.dns != new.dns:
                updated['nameservers'] = dict(servers, addresses=[s for c in selected for s in c.dns])
            if old.ignore_dns != new.ignore_dns or (old.method != new.method and new.method == 'auto'):
                # Limit edits to active sources. Netplan < 1.1 will reject
                # ra-overrides in the independent validation before a save.
                groups = []
                if updated.get(f'dhcp{v}'):
                    groups.append(f'dhcp{v}-overrides')
                if v == 6 and _bool(updated.get('accept-ra'), True):
                    groups.append('ra-overrides')
                for group in groups:
                    prior = cfg.get(group, {})
                    if _bool(prior.get('use-dns'), True) == new.ignore_dns:
                        updated[group] = {**prior, 'use-dns':not new.ignore_dns}
        if pending != routes:
            updated['routes'] = [r for r in pending if r]
        if updated.get('dhcp4') and updated.get('dhcp6'):
            _require(updated.get('dhcp4-overrides', {}) == updated.get('dhcp6-overrides', {}),
                     'Netplan needs matching DHCP overrides when both address families use DHCP.')
        lines = data.splitlines(keepends=True)
        indent = ' ' * node.start_mark.column
        additions, edits = [], []
        existing = {k.value:(k, v) for k, v in node.value}
        for k in cfg.keys() | updated.keys():
            if cfg.get(k) == updated.get(k):
                continue
            rendered = yaml.safe_dump({k:updated[k]}, sort_keys=False, width=1000) if k in updated else ''
            block = ''.join(indent + line for line in rendered.splitlines(keepends=True))
            if k not in cfg:
                additions.append(block)
            else:
                start, end = existing[k]
                last = end.end_mark.line + int(end.end_mark.column > node.start_mark.column)
                edits.append((start.start_mark.line, last, block))
        for start, end, block in sorted(edits, reverse=True):
            lines[start:end] = [block]
        lines.insert(node.start_mark.line, ''.join(sorted(additions)))
        result = ''.join(lines)
        mapped = _np_mapping(result, name, key)
        _require(mapped and mapped[1] == updated, COMPLEX)
        return result
    return tuple(families), render


@dataclass
class Document:
    profile: Profile
    path: Path
    text: str = field(repr=False)
    parser: object
    render: object

    def propose(self, updated):
        self.profile.changes(updated)
        rendered = self.render(updated.families)
        _require(len(rendered.encode()) <= LIMIT and self.parser(rendered)[0] == updated.families, COMPLEX)
        return rendered


def read_document(manager, name, index, root=Path('/'), *, wifi=None):
    source = identify(name, index, root)
    _require(manager in MANAGERS and (source == manager or manager == IWD_IP and not source), CHANGED)
    candidates = []
    if manager in (NETWORKD, NETPLAN):
        filename = Path(_network_file(index, root)).name
        prefixes = {filename, '.network', 'network'}
        prefixes.update(filename[:i+1]+'.network' for i, ch in enumerate(filename) if ch == '-')
        for directory in ('etc', 'run', 'usr/local/lib', 'usr/lib'):
            for prefix in prefixes:
                _require(not any((root/directory/'systemd/network'/(prefix+'.d')).glob('*.conf')), COMPLEX)
    if manager == NETWORKD:
        source = _network_file(index, root)
        _require(re.fullmatch(r'/etc/systemd/network/[A-Za-z0-9_.-]+\.network', source), COMPLEX)
        path = root / source[1:]
        candidates.append(path)
        parser = lambda data: _networkd(data, name)
    elif manager == NETPLAN:
        match = re.fullmatch(r'/run/systemd/network/10-netplan-([A-Za-z0-9_.-]+)\.network', _network_file(index, root))
        _require(match, COMPLEX)
        key = match[1]
        for directory in ('etc', 'run', 'usr/lib'):
            for path in (root / directory / 'netplan').glob('*.yaml'):
                if _np_mapping(_small(_trusted(path, root)), name, key):
                    _require(directory == 'etc', COMPLEX)
                    candidates.append(path)
        parser = lambda data: _netplan(data, name, key)
    elif manager == IFUP:
        candidates = _interface_sources(root, name)
        parser = lambda data: _interfaces(data, name)
    elif manager == IWD_IP:
        candidates.append(root / 'var/lib/iwd' / _iwd_filename(wifi))
        parser = _iwd_profile
    else:
        candidates.append(root / 'etc/dhcpcd.conf')
        parser = lambda data: _dhcpcd_profile(data, name)
    _require(len(candidates) == 1, COMPLEX)
    path = _trusted(candidates[0], root)
    data = _small(path)
    families, render = parser(data)
    _require(any(families), COMPLEX)
    token = sha256((str(path) + '\0' + data).encode()).hexdigest()
    dev = Device(name, index, 'profile', path.name, '', path.name, 1, manager, token)
    return Document(Profile(dev, families), path, data, parser, render)
