"""Typed firewall changes. No Qt, privilege acquisition or process execution."""
from __future__ import annotations

from dataclasses import dataclass, replace
from ipaddress import ip_address, ip_network
import re

from .systemtools import RequestError

NOTICE = ('Make firewall changes at your own risk. LinkWatch is provided without warranty. '
          'To the extent allowed by law, iruixos and the contributors accept no liability for damage, '
          'data loss, service interruptions, loss of access or other losses arising from its use. '
          'Your rights that cannot legally be waived are unaffected.')

ADMIN_MINUTES = (1, 5, 10, 15, 30)
DEFAULT_ADMIN_MINUTES = 5

MANAGERS = {'auto': 'Automatic', 'ufw': 'UFW', 'firewalld': 'firewalld', 'nftables': 'nftables'}
VIEWS = ('Zones · live', 'Zones · saved', 'Policies · live', 'Policies · saved')
DIRECTIONS = {'in': 'Inbound', 'out': 'Outbound'}
ACTIONS = {'allow': 'Allow', 'deny': 'Deny', 'reject': 'Reject'}
VERDICTS = {'allow': 'accept', 'deny': 'drop', 'reject': 'reject'}
IDENTIFIER = re.compile(r'[a-zA-Z_][a-zA-Z0-9_-]{0,62}')
INTERFACE = re.compile(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,14}')
PROFILE_NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._+-]*(?: [a-zA-Z0-9][a-zA-Z0-9._+-]*)*')
PROFILE_PORT = re.compile(r'([1-9][0-9]{0,4})(?::([1-9][0-9]{0,4}))?/(tcp|udp)')


class FirewallError(RequestError):
    """A short, safe explanation for the user."""


def require(condition, message='That change is unavailable for this firewall.'):
    if not condition:
        raise FirewallError(message)


def network(value: str) -> str:
    """Only literal hosts and canonical networks, never names or implicit broadening."""
    try:
        if not isinstance(value, str) or not value or '%' in value or len(value) > 60 or value.count('/') > 1:
            raise ValueError
        if '/' in value and not re.fullmatch(r'[0-9]{1,3}', value.partition('/')[2]):
            raise ValueError
        net = ip_network(value, strict=True)
        if net.prefixlen == net.max_prefixlen and net.network_address.is_unspecified:
            raise FirewallError('Use an actual peer, or specify 0.0.0.0/0 or ::/0 for a whole family.')
        return str(net.network_address) if net.prefixlen == net.max_prefixlen else str(net)
    except FirewallError:
        raise
    except (ValueError, TypeError):
        raise FirewallError('Enter an IPv4 or IPv6 address or a network with a valid prefix. '
                            'For a subnet use its network address.') from None


@dataclass(frozen=True)
class Draft:
    """A snapshot from a live socket or a match, with no authority to change it."""
    source: str
    peer: str
    protocol: str
    local_port: int
    peer_port: int
    direction: str = ''

    @classmethod
    def from_row(cls, row):
        sock = row.socket
        direction = 'in' if sock.listener or row.evidence == 'SYN received' else (
            'out' if row.evidence == 'SYN sent' else '')
        ip = sock.peer.ip if sock.peer else None
        peer = str(getattr(ip, 'ipv4_mapped', None) or ip) if ip else ''
        return cls(sock.application, peer, sock.protocol.lower(), sock.local.port,
                   sock.peer.port if sock.peer else 0, direction)

    @property
    def summary(self):
        peer = f'{self.peer} · peer port {self.peer_port or "—"}' if self.peer else 'Listening port'
        return f'{self.source}  ·  {self.protocol.upper()}  ·  {peer}  ·  local port {self.local_port or "—"}'


@dataclass(frozen=True)
class Spec:
    direction: str
    action: str
    peer: str  # Explicit IP or network. Empty is both address families.
    protocol: str = 'any'
    port: int = 0  # Service port, i.e. destination port in either direction.
    interface: str = ''
    # UFW application rules expand to one or more rows in verbose status.
    # Keep the exact services for review, snapshots and privileged revalidation.
    profile: str = ''
    services: str = ''

    def checked(self):
        require(all(isinstance(value, str) for value in
                    (self.direction, self.action, self.peer, self.protocol, self.interface,
                     self.profile, self.services)))
        require(self.direction in DIRECTIONS, 'Choose inbound or outbound.')
        require(self.action in ACTIONS, 'Choose an action.')
        require(self.protocol in ('tcp', 'udp', 'any'), 'Choose TCP, UDP or any protocol.')
        require(type(self.port) is int and 0 <= self.port <= 65535, 'Use port 1–65535 or Any.')
        require(not self.port or self.protocol != 'any', 'Choose TCP or UDP for a service port.')
        require(not self.interface or INTERFACE.fullmatch(self.interface), 'Check the interface name.')
        if self.profile or self.services:
            require(self.peer and not self.port and self.protocol == 'any'
                    and 0 < len(self.profile) <= 64 and PROFILE_NAME.fullmatch(self.profile)
                    and self.profile.lower() not in ('any', 'all', 'anywhere', 'v6', 'default')
                    and 0 < len(self.services) <= 256, 'Invalid UFW application profile.')
            parts = self.services.split('|')
            require(len(parts) <= 16 and len(set(parts)) == len(parts))
            for entry in parts:
                match = PROFILE_PORT.fullmatch(entry)
                require(match and int(match[1]) <= int(match[2] or match[1]) <= 65535,
                        'Invalid UFW application service.')
        return replace(self, peer=network(self.peer) if self.peer else '')

    @property
    def ranges(self):
        if not self.profile:
            return ((self.protocol, self.port, self.port or 65535),)
        return tuple((m[3], int(m[1]), int(m[2] or m[1]))
                     for m in map(PROFILE_PORT.fullmatch, self.services.split('|')))

    def covers(self, protocol, port):
        return any(proto in ('any', protocol) and start <= port <= end
                   for proto, start, end in self.ranges)

    @property
    def service(self):
        if self.profile:
            return self.profile + ' · ' + self.services.replace('|', ', ')
        proto = self.protocol.upper() if self.protocol != 'any' else 'Any protocol'
        return f'{proto}  {self.port}' if self.port else f'{proto} · all ports'

    @property
    def address(self):
        return self.peer or 'Any address'

    @property
    def family(self):
        return ip_network(self.peer).version if self.peer else 0


@dataclass(frozen=True)
class Scope:
    # UFW host direction, firewalld zone/policy or native table and base chain.
    kind: str
    name: str
    direction: str
    policy: str = ''
    table: str = ''
    context: str = ''

    @property
    def title(self):
        if self.kind == 'ufw':
            return DIRECTIONS.get(self.direction, 'Forwarded')
        if self.kind in ('zone', 'policy'):
            return f'{self.name} · {self.kind}'
        return f'{self.kind} {self.table} / {self.name}'


@dataclass(frozen=True)
class Rule:
    scope: Scope
    detail: str
    spec: Spec | None = None  # Unknown expressions stay strictly view-only.
    handle: int = 0
    form: str = ''  # firewalld simple port or rich rule
    protected: Spec | None = None  # Match-only guard for UFW metadata we cannot reproduce

    @property
    def description(self):
        spec = self.spec or self.protected
        if spec and spec.profile:
            return f'{self.detail}  ·  IPv{spec.family}  ·  ' + spec.services.replace('|', ', ')
        return self.detail

    @property
    def family(self):
        # IPv4 and IPv6 UFW rules occupy separate lists for each direction.
        if self.scope.kind != 'ufw':
            return 0
        spec = self.spec or self.protected
        return spec.family if spec else 6 if '(v6)' in self.detail else 4


@dataclass(frozen=True)
class Report:
    backend: str
    status: str  # active / inactive / unknown / unavailable
    note: str
    scopes: tuple[Scope, ...] = ()
    rules: tuple[Rule, ...] = ()
    logging: str = ''
    view: int = 0
    conflict: str = ''

    @property
    def saved(self):
        return self.backend == 'firewalld' and self.view in (1, 3)

    @property
    def mode(self):
        if self.backend == 'firewalld':
            return VIEWS[self.view]
        return 'Live until reload' if self.backend == 'nftables' else 'Live and saved'

    @property
    def editable(self):
        return self.status == 'active' and bool(self.scopes) and not self.conflict

    @property
    def title(self):
        return MANAGERS[self.backend] + ' · ' + {
            'active': 'Active', 'inactive': 'Inactive', 'unknown': 'Unverified',
            'unavailable': 'Unavailable'}[self.status]


@dataclass(frozen=True)
class Change:
    operation: str  # Add, Edit, Delete, Policy, Logging
    scope: Scope
    spec: Spec | None = None
    original: Rule | None = None
    value: str = ''
    prepend: bool = False
    simple_port: bool = False
    anchor: Rule | None = None  # Insert before this current rule, never a saved index.


@dataclass(frozen=True)
class Step:
    arguments: tuple[str, ...]
    label: str


@dataclass(frozen=True)
class Plan:
    before: Report
    change: Change
    steps: tuple[Step, ...]


def policy_options(report, scope):
    if report.backend == 'ufw':
        return ('allow', 'deny', 'reject')
    if report.backend == 'nftables':
        return ('accept', 'drop')
    if report.saved:
        return ('ACCEPT', 'DROP', 'REJECT', 'default' if scope.kind == 'zone' else 'CONTINUE')
    return ()


def _ufw(spec):
    peer = spec.peer or 'any'
    src, dst = (peer, 'any') if spec.direction == 'in' else ('any', peer)
    args = [spec.action, spec.direction]
    if spec.interface:
        args += ['on', spec.interface]
    if spec.protocol != 'any':
        args += ['proto', spec.protocol]
    args += ['from', src, 'to', dst]
    if spec.profile:
        args += ['app', spec.profile]
    elif spec.port:
        args += ['port', str(spec.port)]
    return tuple(args)


def _firewalld(spec):
    require(not spec.interface, 'Choose the firewalld zone or policy for this interface.')
    fields = ['rule']
    if spec.peer:
        fields += [f'family="ipv{spec.family}"', 'source' if spec.direction == 'in' else 'destination',
                   f'address="{spec.peer}"']
    if spec.port:
        fields += ['port', f'port="{spec.port}"', f'protocol="{spec.protocol}"']
    elif spec.protocol != 'any':
        fields += ['protocol', f'value="{spec.protocol}"']
    require(len(fields) > 1, 'Specify an address, a protocol or a port for a rich rule.')
    fields.append(VERDICTS[spec.action])
    return ' '.join(fields)


def _nft(spec):
    parts = []
    inbound = spec.direction == 'in'
    if spec.interface:
        parts += ['iifname' if inbound else 'oifname', f'"{spec.interface}"']
    if spec.peer:
        parts += ['ip' if spec.family == 4 else 'ip6', 'saddr' if inbound else 'daddr', spec.peer]
    if spec.port:
        parts += [spec.protocol, 'dport', str(spec.port)]
    elif spec.protocol != 'any':
        parts += ['meta', 'l4proto', spec.protocol]
    return (*parts, VERDICTS[spec.action])


def _rule_args(report, scope, spec, old=None, *, delete=False):
    if report.backend == 'ufw':
        return (('delete',) if delete else ()) + _ufw(spec)
    if report.backend == 'firewalld':
        prefix = (('--permanent',) if report.saved else ()) + (f'--{scope.kind}={scope.name}',)
        if delete and old.form == 'port':
            return (*prefix, f'--remove-port={spec.port}/{spec.protocol}')
        # Rebuild from validated fields. Never pass raw output back to the tool.
        return (*prefix, ('--remove-rich-rule=' if delete else '--add-rich-rule=') + _firewalld(spec))
    require(scope.kind == 'inet' or not spec.peer or spec.family == (6 if scope.kind == 'ip6' else 4),
            'The address family must match the selected table.')
    target = ('rule', scope.kind, scope.table, scope.name)
    if old:
        require(type(old.handle) is int and 0 < old.handle < 2**64)
        target += ('handle', str(old.handle))
        return ('delete', *target) if delete else ('replace', *target, *_nft(spec))
    return ('add', *target, *_nft(spec))


def plan(report: Report, change: Change) -> Plan:
    """Derive all and only the operations that will appear in Review."""
    scope, op = change.scope, change.operation
    require(type(change.prepend) is bool and type(change.simple_port) is bool)
    require(not change.prepend or op == 'Add' and report.backend in ('ufw', 'nftables'))
    require(not change.simple_port or op == 'Add' and report.backend == 'firewalld')
    require(report.editable and scope in report.scopes and scope.direction in DIRECTIONS,
            'Unlock a current, active firewall and choose a scope.')
    if change.anchor is not None:
        require(op == 'Add' and report.backend in ('ufw', 'nftables') and not change.prepend
                and change.anchor.scope == scope and report.rules.count(change.anchor) == 1,
                'The insertion point is no longer unique. Refresh the rules.')
    if report.backend == 'ufw':
        require(scope.kind == 'ufw')
    elif report.backend == 'firewalld':
        require(report.view in range(4) and scope.kind == ('zone' if report.view < 2 else 'policy')
                and IDENTIFIER.fullmatch(scope.name))
    else:
        require(report.backend == 'nftables' and scope.kind in ('inet', 'ip', 'ip6')
                and IDENTIFIER.fullmatch(scope.name) and IDENTIFIER.fullmatch(scope.table))
    if op in ('Logging', 'Policy'):
        value = change.value
        require(change.original is None and change.spec is None)
        if op == 'Logging':
            require(report.backend == 'ufw' and value in ('off', 'low', 'medium', 'high', 'full'))
            require(report.logging and value != report.logging, 'Choose a different log level.')
            args = ('logging', value)
        else:
            require(scope.policy and value in policy_options(report, scope))
            require(value != scope.policy, 'Choose a different policy.')
            if report.backend == 'ufw':
                args = ('default', value, 'incoming' if scope.direction == 'in' else 'outgoing')
            elif report.backend == 'firewalld':
                args = ('--permanent', f'--{scope.kind}={scope.name}', f'--set-target={value}')
            else:
                args = ('add', 'chain', scope.kind, scope.table, scope.name, '{', 'policy', value, ';', '}')
        return Plan(report, change, (Step(args, 'Change ' + op.lower()),))

    old, spec = change.original, change.spec
    require(op in ('Add', 'Edit', 'Delete') and not change.value)
    require((old is None) == (op == 'Add') and (spec is None) == (op == 'Delete'))
    if old:
        require(old in report.rules and old.scope == scope and old.spec is not None
                and old.spec.checked() == old.spec and old.spec.direction == scope.direction,
                'That rule is unavailable or view-only. Refresh the rules.')
        if old.spec.profile:
            require(report.backend == 'ufw' and op == 'Delete' and report.rules.count(old) == 1,
                    'UFW application profiles can only be removed as a complete rule.')
    steps = []
    if spec:
        spec = spec.checked()
        if spec.profile:
            require(report.backend == 'ufw' and op == 'Add',
                    'A UFW application profile cannot be edited as a port rule.')
        change = replace(change, spec=spec)
        require(spec.direction == scope.direction, 'Choose a scope that matches this direction.')
        require(not old or spec != old.spec, 'Change at least one field before reviewing.')
        if report.backend == 'ufw' and old and not spec.peer:
            raise FirewallError('Edit one UFW family at a time. Use 0.0.0.0/0 for IPv4 or ::/0 for IPv6.')
        for r in report.rules:
            if r == old or r.scope != scope or not (r.spec or r.protected):
                continue
            require(r.spec != spec, 'That rule is already present.')
            if report.backend == 'ufw':
                other = replace(r.spec or r.protected, action=spec.action)
                if spec.profile:
                    require(replace(other, services=spec.services) != spec,
                            'That application rule already exists. Check the current profile.')
                require(other != spec and not (other.peer in ('0.0.0.0/0', '::/0')
                        and not spec.peer and replace(other, peer='') == spec),
                        'UFW would change an existing rule. Edit that rule directly.')
        args = _rule_args(report, scope, spec, old)
        label = 'Replace rule' if old and report.backend == 'nftables' else 'Add rule'
        if change.prepend:
            args = ('prepend', *args) if report.backend == 'ufw' else ('insert', *args[1:])
            label = 'Insert at start of chain'
        elif change.anchor:
            if report.backend == 'ufw':
                # Verbose status groups rows by direction. Look up the actual
                # insertion number with a separate current numbered read in _submit.
                require(change.anchor.spec and spec.family == change.anchor.family,
                        'Cannot safely identify this UFW insertion point. Use the system tools.')
                args = ('insert', *args)
            else:
                handle = change.anchor.handle
                require(type(handle) is int and 0 < handle < 2**64)
                args = ('insert', *args[1:5], 'position', str(handle), *args[5:])
            label = 'Insert before ' + change.anchor.detail
        elif change.simple_port:
            require(not spec.peer and spec.action == 'allow' and spec.port and not spec.interface)
            args = (*args[:-1], f'--add-port={spec.port}/{spec.protocol}')
            label = 'Restore simple port'
        steps.append(Step(args, label))
    if old and (not spec or report.backend != 'nftables'):
        # UFW changes the verdict in place when all other fields match.
        if spec and report.backend == 'ufw' and replace(old.spec, action=spec.action) == spec:
            steps[0] = replace(steps[0], label='Update UFW action')
        else:
            label = ('Remove this entire IPv' + str(old.spec.family) + ' application rule'
                     if old.spec.profile else 'Remove original rule')
            steps.append(Step(_rule_args(report, scope, old.spec, old, delete=True), label))
    return Plan(report, change, tuple(steps))


@dataclass(frozen=True)
class Host:
    gateways: tuple[str, ...] = ()
    local: tuple[str, ...] = ()
    dns: tuple[str, ...] = ()
    remote: tuple[str, ...] = ()
    complete: bool = False


def risks(proposal: Plan, host: Host) -> tuple[str, ...]:
    """Check both sides. Removing an allow can disconnect just as adding a deny can."""
    result = []
    change = proposal.change
    collisions = overlaps(proposal)
    if collisions:
        other = next((r.spec for r in collisions if r.spec.action != change.spec.action), collisions[0].spec)
        count = 'One existing rule overlaps' if len(collisions) == 1 else f'{len(collisions)} existing rules overlap'
        result.append(f'{count} in this scope. Check rule order against '
                      f'{ACTIONS[other.action]} · {other.address} · {other.service}.')
    if change.operation == 'Policy':
        result.append('A default policy change can affect every unmatched connection and disconnect this device.')
    if change.operation == 'Logging' and change.value in ('off', 'high', 'full'):
        result.append('This setting can hide events or generate large volumes of identifying logs.')
    if len(proposal.steps) > 1:
        result.append('This edit takes two actions. If removal fails, both rules may remain. Review their order.')
    if proposal.before.backend == 'nftables' and change.operation != 'Logging':
        result.append('Native changes affect a live chain. Reloading its configuration may replace them.')
    if proposal.before.backend == 'firewalld' and change.operation == 'Policy':
        result.append('A zone or policy target can also affect forwarding between networks.')
    if change.original and change.original.form == 'port' and change.spec:
        result.append('This changes a simple firewalld port to a rich rule. Evaluation order may change.')
    same_block = bool(change.original and change.spec and change.original.spec.action != 'allow'
                      and change.spec.action != 'allow'
                      and replace(change.original.spec, action=change.spec.action) == change.spec)
    if change.original and change.original.spec.action != 'allow' and not same_block:
        result.append('Removing or relaxing a block can allow traffic that was previously denied.')
    family = {'ip': 4, 'ip6': 6}.get(change.scope.kind)
    for spec, deleting in ((change.original.spec if change.original else None, True), (change.spec, False)):
        if not spec or deleting and same_block:
            continue
        restrict = (spec.action == 'allow') == deleting
        network_name = spec.peer or {4: '0.0.0.0/0', 6: '::/0'}.get(family)
        net = ip_network(network_name) if network_name else None
        if spec.profile and not net.prefixlen:
            side = 'source' if spec.direction == 'in' else 'destination'
            result.append(f'The listed services match every IPv{spec.family} {side} ({network_name}).')
        elif not net or not net.prefixlen:
            result.append(f'This matches every address in {network_name or "both IP families"}. '
                          'It can affect all destinations reached by the default route.')
        elif net.prefixlen < (24 if net.version == 4 else 64):
            result.append(f'This rule covers a broad network ({net}).')
        if net and net.prefixlen and (net.is_loopback or net.is_link_local or net.is_multicast):
            result.append('This range can carry local services, discovery or neighbouring device traffic.')
        if spec.profile:
            action = 'removes' if deleting else 'restores'
            result.append(f'This {action} all listed services for the selected IPv{spec.family} '
                          f'{spec.profile} rule. The other address family is unchanged.')
        elif spec.port == 0:
            result.append('All service ports are affected.')
        critical = (22, 53, 67, 68, 123, 443, 500, 546, 547, 853, 1194, 3389, 4500, 5900, 51820)
        if spec.port in critical:
            result.append(f'Port {spec.port} may carry essential traffic or remote access.')
        if spec.profile and any(lo <= port <= hi for _, lo, hi in spec.ranges for port in critical):
            result.append('The profile includes ports used for essential traffic or remote access.')
        if not restrict and spec.direction == 'in':
            result.append('This may expose a service to incoming connections.')
        if not host.complete:
            result.append('Some routes, local addresses or DNS servers could not be verified.')
        profile_peers = []
        for title, addresses in (('default gateway', host.gateways), ('local address', host.local),
                                 ('DNS server', host.dns), ('remote login', host.remote),
                                 ('loopback', ('127.0.0.1', '::1'))):
            for address in addresses:
                if not net or ip_address(address) in net:
                    if spec.profile:
                        profile_peers.append(f'{title} ({address})')
                    else:
                        verb = 'may block' if restrict else 'includes'
                        result.append(f'The match {verb} your {title} ({address}).')
                    break
        if profile_peers:
            result.append('Peers in scope for these services include ' + ', '.join(profile_peers) + '.')
    return tuple(dict.fromkeys(result))


def comparison(proposal):
    """Rows for the final side-by-side panel. A missing side represents absence."""
    c = proposal.change
    if c.operation == 'Policy':
        return (('Default policy', c.scope.policy, c.value),)
    if c.operation == 'Logging':
        return (('UFW logging', proposal.before.logging, c.value),)
    profile = c.original.spec if c.original else c.spec
    if profile.profile:
        removing = c.operation == 'Delete'
        values = (('Action', ACTIONS[profile.action]), ('Direction', DIRECTIONS[profile.direction]),
                  ('IP family', f'IPv{profile.family}'), ('Peer', profile.address),
                  ('Application', profile.profile), ('Services', profile.services.replace('|', '\n')),
                  ('Interface', profile.interface or 'All in scope'))
        return tuple((title, value if removing else '', '' if removing else value) for title, value in values)
    def fields(spec):
        any_peer = {'ip': 'Any IPv4', 'ip6': 'Any IPv6'}.get(c.scope.kind, 'Any address')
        return (ACTIONS[spec.action], DIRECTIONS[spec.direction], spec.peer or any_peer, spec.service,
                spec.interface or 'All in scope') if spec else ('',) * 5
    return tuple(zip(('Action', 'Direction', 'Peer', 'Service', 'Interface'),
                     fields(c.original.spec if c.original else None), fields(c.spec)))


def overlaps(proposal):
    """Find intersecting explicit matches without claiming to evaluate the firewall."""
    c = proposal.change
    spec = c.spec
    if not spec:
        return ()
    network = ip_network(spec.peer) if spec.peer else None
    result = []
    for row in proposal.before.rules:
        other = row.spec
        if not other or row == c.original or row.scope != c.scope:
            continue
        if (other.interface and spec.interface and other.interface != spec.interface
                or not any((a == b or 'any' in (a, b)) and start <= hi and lo <= end
                           for a, start, end in spec.ranges for b, lo, hi in other.ranges)):
            continue
        if network and other.peer:
            peer = ip_network(other.peer)
            if network.version != peer.version or not network.overlaps(peer):
                continue
        result.append(row)
    return tuple(result)


def _expected_rules(report, rows):
    # firewalld sorts zones and rich rules. UFW and nft preserve evaluation order.
    if report.backend == 'firewalld':
        from collections import Counter
        return Counter(rows) == Counter(report.rules)
    return tuple(rows) == report.rules


def verify(proposal, current):
    """Compare a new authorized snapshot, returning an inverse only when representable.

    No writes or cached commands. Reversal itself is a new plan with its own
    preflight, side-by-side Review, risk confirmation and system authorization.
    """
    before, c = proposal.before, proposal.change
    mismatch = 'The result differs from the reviewed change. Inspect the current rules. Undo is unavailable.'
    require(current.editable and (before.backend, before.view) == (current.backend, current.view), mismatch)
    if c.operation == 'Logging':
        require(replace(before, logging=c.value) == current, mismatch)
        return plan(current, Change('Logging', c.scope, value=before.logging))
    if c.operation == 'Policy':
        scope = replace(c.scope, policy=c.value)
        expected = replace(before, scopes=tuple(scope if s == c.scope else s for s in before.scopes),
                           rules=tuple(replace(r, scope=scope) if r.scope == c.scope else r for r in before.rules))
        require(expected == current, mismatch)
        return plan(current, Change('Policy', scope, value=c.scope.policy))

    require(before.scopes == current.scopes and before.logging == current.logging, mismatch)
    old = c.original
    old_rows, new_rows = list(before.rules), list(current.rules)
    added = []
    if c.spec:
        specs = [c.spec]
        if current.backend == 'ufw' and not c.spec.peer:
            specs = [replace(c.spec, peer=peer) for peer in ('0.0.0.0/0', '::/0')]
        for spec in specs:
            matches = [r for r in new_rows if r.scope == c.scope and r.spec == spec]
            require(len(matches) == 1, mismatch)
            row = matches[0]
            require(current.backend != 'firewalld' or row.form == ('port' if c.simple_port else 'rich'), mismatch)
            if old and current.backend == 'nftables':
                require(old.handle == row.handle and old_rows.index(old) == new_rows.index(row), mismatch)
            if c.prepend or c.anchor:
                group = [r for r in current.rules if r.scope == c.scope and r.family == row.family]
                if c.anchor:
                    require(c.anchor in group and group.index(row) + 1 == group.index(c.anchor), mismatch)
                else:
                    require(group[0] == row, mismatch)
            added.append(row)
            new_rows.remove(row)
    if old:
        old_rows.remove(old)
    require(_expected_rules(replace(current, rules=tuple(new_rows)), old_rows), mismatch)
    if len(added) > 1:
        return None  # No implicit multi-family delete.
    if not old:
        return plan(current, Change('Delete', c.scope, original=added[0]))
    if old.form == 'port':
        if c.operation == 'Delete':
            return plan(current, Change('Add', c.scope, old.spec, simple_port=True))
        return None
    if c.operation == 'Delete' or len(proposal.steps) > 1:
        later = next((r for r in before.rules[before.rules.index(old) + 1:]
                      if r.scope == c.scope and r.family == old.family), None)
        if later:
            # Never offer an append that would move the original past another rule.
            if c.operation == 'Delete' and old.spec.profile and later.spec:
                return plan(current, Change('Add', c.scope, old.spec, anchor=later))
            if c.operation == 'Delete' and current.backend == 'nftables' and later.handle:
                return plan(current, Change('Add', c.scope, old.spec, anchor=later))
            return None
    if c.operation == 'Delete':
        return plan(current, Change('Add', c.scope, spec=old.spec))
    return plan(current, Change('Edit', c.scope, spec=old.spec, original=added[0]))
