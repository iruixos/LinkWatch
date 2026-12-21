"""Read firewall inventories conservatively. Unrecognised rules have no write action."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
import json
import re

from .systemtools import plain
from .firewall import (IDENTIFIER, VERDICTS, FirewallError, Report, Rule, Scope, Spec, require)

INVERSE = {v: k for k, v in VERDICTS.items()}
UNREADABLE = 'The firewall returned an unfamiliar rule format. No changes are available.'


def _simple(spec):
    try:
        return spec.checked()
    except (TypeError, ValueError):
        return None


def _ufw_spec(direction, dst, src, action):
    # UFW prints the local interface under To for input and From for output.
    # An app profile, source port, local-address constraint, comment or logging
    # flag must never be lost when expressing a rule as a simple form.
    local, peer = (dst, src) if direction == 'in' else (src, dst)
    local, _, interface = local.partition(' on ')
    if action not in ('ALLOW', 'DENY', 'REJECT') or ' on ' in peer:
        return None
    v6 = '(v6)' in local or '(v6)' in peer
    local = local.removesuffix(' (v6)')
    peer = peer.removesuffix(' (v6)')
    proto = 'any'
    port = 0
    if direction == 'in':
        if local not in ('Anywhere', 'Anywhere/tcp', 'Anywhere/udp'):
            parts = re.fullmatch(r'([0-9]{1,5})/(tcp|udp)', local)
            if not parts or not int(parts[1]):
                return None
            port, proto = int(parts[1]), parts[2]
    else:
        if local not in ('Anywhere', 'Anywhere/tcp', 'Anywhere/udp'):
            return None
        parts = re.fullmatch(r'(?:(\S+) )?([0-9]{1,5})/(tcp|udp)', peer)
        if parts:
            if not int(parts[2]):
                return None
            peer, port, proto = parts[1] or 'Anywhere', int(parts[2]), parts[3]
    if peer.endswith(('/tcp', '/udp')):
        peer, proto = peer.rsplit('/', 1)
    elif local.endswith(('/tcp', '/udp')) and not port:
        proto = local.rsplit('/', 1)[1]
    if peer == 'Anywhere':
        peer = '::/0' if v6 else '0.0.0.0/0'
    return _simple(Spec(direction, action.lower(), peer, proto, port, interface))


def _ufw_profile(direction, dst, src, action):
    """Recognise exactly one expanded application service, never a local-address filter."""
    match = re.fullmatch(r'(?:(\S+) )?([0-9:]+/(?:tcp|udp)) \(([^()]+)( \(v6\))?\)(?: on (\S+))?', dst)
    if not match:
        return None
    address, service, profile, marker, interface = match.groups()
    v6 = bool(marker)
    if direction == 'in':
        if address or src.endswith(' (v6)') and not v6 or src == 'Anywhere' and v6:
            return None
        peer = src.removesuffix(' (v6)')
    else:
        local, _, interface_out = src.partition(' on ')
        # An explicit IPv6 destination suppresses UFW's marker on the
        # application name. Require the source column to agree with the peer.
        if address and not marker:
            v6 = local == 'Anywhere (v6)'
        if interface or local != ('Anywhere (v6)' if v6 else 'Anywhere'):
            return None
        peer, interface = address or 'Anywhere', interface_out
    if peer == 'Anywhere':
        peer = '::/0' if v6 else '0.0.0.0/0'
    spec = _simple(Spec(direction, action.lower(), peer, interface=interface or '',
                        profile=profile, services=service))
    if not spec or spec.family != (6 if v6 else 4):
        return None
    # Numbered status represents the whole profile once per family.
    name = profile + (marker or '')
    if address:
        name = address + ' ' + name
    if direction == 'in' and interface:
        name += ' on ' + interface
    return spec, name


def _ufw_groups(rows):
    """Keep adjacent services together. Split, duplicate or invalid groups stay read-only."""
    grouped = []
    counts = Counter()
    keys = []
    for row in rows:
        spec = row.spec or row.protected
        if not spec or not spec.profile:
            grouped.append(row)
            keys.append(None)
            continue
        key = spec.direction, spec.profile.casefold(), spec.peer, spec.interface
        if keys and keys[-1] == key and row.detail == grouped[-1].detail:
            previous = grouped[-1]
            if bool(row.spec) == bool(previous.spec):
                first = previous.spec or previous.protected
                combined = _simple(replace(spec, services=first.services + '|' + spec.services))
                if combined:
                    grouped[-1] = (replace(previous, spec=combined) if row.spec
                                   else replace(previous, protected=combined))
                    continue
        counts[key] += 1
        keys.append(key)
        grouped.append(row)
    return tuple(replace(row, protected=row.spec, spec=None) if row.spec and key and counts[key] > 1 else row
                 for row, key in zip(grouped, keys))


def ufw_profile_info(text, spec):
    """The installed profile must still expand to all and only the reviewed ports."""
    lines = text.strip().splitlines()
    headers = [i for i, line in enumerate(lines) if line in ('Port:', 'Ports:')]
    require(len(headers) == 1 and lines[0] == 'Profile: ' + spec.profile
            and sum(line.startswith('Profile:') for line in lines) == 1
            and sorted(line.strip() for line in lines[headers[0]+1:]) == sorted(spec.services.split('|')),
            'The UFW application profile differs from the reviewed services. No change was made.')


def ufw(text):
    if text.strip() == 'Status: inactive':
        return Report('ufw', 'inactive', 'UFW is inactive. Change its state using your system tools.')
    require(text.startswith('Status: active'), UNREADABLE)
    match = re.search(r'^Default: (allow|deny|reject) \(incoming\), (allow|deny|reject) \(outgoing\)', text, re.M)
    log = re.search(r'^Logging: (off|on \((low|medium|high|full)\))', text, re.M)
    scopes = tuple(Scope('ufw', 'UFW', d, match[i] if match else '') for i, d in enumerate(('in', 'out'), 1))
    rules = []
    body = False
    for line in text.splitlines():
        if line.startswith('--'):
            body = True
            continue
        if not body or not line.strip():
            continue
        fields = re.fullmatch(r'(.{26,}?)\s*(ALLOW|DENY|REJECT|LIMIT)\s+(IN|OUT|FWD)\s+(.+)', line)
        item, protected, scope = None, None, Scope('ufw', 'UFW', 'other')
        if fields and fields[3] in ('IN', 'OUT'):
            direction = fields[3].lower()
            scope = scopes[direction == 'out']
            dst, src = fields[1].strip(), fields[4].strip()
            base = re.split(r'\s+(?:#|\(log(?:-all)?\))', src, maxsplit=1)[0].strip()
            readonly = base != src or fields[2] == 'LIMIT'
            action = 'ALLOW' if readonly else fields[2]
            item = _ufw_spec(direction, dst, base, action)
            if not item and (profile := _ufw_profile(direction, dst, base, action)):
                item, name = profile
                line = f'{name} {fields[2]} {fields[3]} {src}'
            if readonly:
                # UFW can overwrite a comment, log setting or LIMIT using an add.
                protected, item = item, None
        rules.append(Rule(scope, plain(' '.join(line.split()), 500), item, protected=protected))
    return Report('ufw', 'active', 'UFW user rules · earlier matches take precedence.',
                  scopes, _ufw_groups(rules), (log[2] or 'off') if log else '')


def ufw_numbered(text):
    message = 'Could not verify the current UFW rule listing. Refresh the rules.'
    require(text.startswith('Status: active'), message)
    rows = []
    for line in text.splitlines():
        if not line.lstrip().startswith('['):
            continue
        match = re.fullmatch(r'\[\s*(\d{1,6})\]\s+(.+)', line.strip())
        require(match and int(match[1]) == len(rows) + 1, message)
        rows.append(' '.join(match[2].split()).removesuffix(' (out)'))
    return rows


def ufw_position(text, report, anchor):
    """Only a fresh, unambiguous full numbered listing can supply a UFW index."""
    message = 'Could not verify the UFW insertion point. Refresh or restore with the system tools.'
    rows = ufw_numbered(text)
    require(anchor.spec is not None and Counter(rows) == Counter(r.detail for r in report.rules)
            and rows.count(anchor.detail) == 1, message)
    # Reordering within a family and direction changes evaluation order.
    group = [r.detail for r in report.rules if r.scope == anchor.scope and r.family == anchor.family]
    relevant = set(group)
    require([line for line in rows if line in relevant] == group, message)
    return rows.index(anchor.detail) + 1


def _rich(text, direction):
    # Accept only the exact subset emitted by the editor. For example, removing
    # a rule with a priority, rate limit or log expression would require all of it.
    endpoint = 'source' if direction == 'in' else 'destination'
    match = re.fullmatch(
        rf'rule(?: family="ipv([46])" {endpoint} address="([^"]+)")?'
        r'(?: port port="([0-9]{1,5})" protocol="(tcp|udp)"| protocol value="(tcp|udp)")?'
        r' (accept|drop|reject)', text)
    if not match or not (match[1] or match[3] or match[5]) or match[3] and not int(match[3]):
        return None
    spec = _simple(Spec(direction, INVERSE[match[6]], match[2] or '', match[4] or match[5] or 'any',
                        int(match[3] or 0)))
    if spec and spec.family == int(match[1] or 0):
        return spec
    return None


def firewalld(text, view=0):
    policies = view >= 2
    scopes, rules = [], []
    chunks = re.split(r'(?m)(?=^[^\s])', text)
    for block in chunks:
        if not block.strip():
            continue
        head, *lines = block.splitlines()
        name = head.split()[0]
        fields = {}
        for line in lines:
            key, sep, value = line.strip().partition(':')
            if sep and not key.startswith('rule '):
                fields[key] = value.strip()
        if 'target' not in fields:
            continue
        if fields['target'] == '%%REJECT%%':
            fields['target'] = 'REJECT'
        source, dest = fields.get('ingress-zones', ''), fields.get('egress-zones', '')
        direction = 'in'
        if policies:
            direction = 'out' if source == 'HOST' and dest else 'in' if dest == 'HOST' and source else 'other'
        context = (f'{source} → {dest}' if policies else
                   ' · '.join(x for x in (fields.get('interfaces'), fields.get('sources')) if x))
        scope = Scope('policy' if policies else 'zone', name, direction, fields['target'],
                      context=plain(context, 160))
        valid = bool(IDENTIFIER.fullmatch(name)) and direction != 'other'
        if valid:
            scopes.append(scope)
        for field in ('services', 'ports', 'protocols', 'source-ports', 'icmp-blocks', 'forward-ports'):
            for item in fields.get(field, '').split():
                spec = None
                port = re.fullmatch(r'([0-9]{1,5})/(tcp|udp)', item)
                if valid and field == 'ports' and port and int(port[1]):
                    spec = _simple(Spec(direction, 'allow', '', port[2], int(port[1])))
                rules.append(Rule(scope, plain(field + ' · ' + item, 300), spec, form='port' if spec else ''))
        for line in lines:
            line = line.strip()
            if line.startswith('rule '):
                rules.append(Rule(scope, plain(line, 500), _rich(line, direction) if valid else None, form='rich'))
    require(scopes or rules or policies and not text.strip(), UNREADABLE)
    return Report('firewalld', 'active',
                  ('Saved changes take effect on the next system reload.' if view % 2 else
                   'Live changes last until the next firewalld reload.') +
                  (' Outbound rules need an existing policy from HOST.' if policies else ''),
                  tuple(scopes), tuple(rules), view=view)


def _nft_spec(expressions, direction):
    if not isinstance(expressions, list) or not expressions or len(expressions) > 5:
        return None
    verdict = expressions[-1]
    if verdict not in ({'accept': None}, {'drop': None}, {'reject': None}, {'reject': {}},
                       {'reject': {'type': 'icmp', 'expr': 'port-unreachable'}},
                       {'reject': {'type': 'icmpv6', 'expr': 'port-unreachable'}},
                       {'reject': {'type': 'icmpx', 'expr': 'port-unreachable'}}):
        return None
    proto, peer, port, interface = 'any', '', 0, ''
    inbound = direction == 'in'
    for clause in expressions[:-1]:
        if not isinstance(clause, dict) or set(clause) != {'match'}:
            return None
        test = clause['match']
        if not isinstance(test, dict) or test.get('op') != '==' or set(test) != {'op', 'left', 'right'}:
            return None
        left, right = test['left'], test['right']
        if left == {'meta': {'key': 'iifname' if inbound else 'oifname'}}:
            if interface or not isinstance(right, str) or not right:
                return None
            interface = right
        elif left == {'meta': {'key': 'l4proto'}}:
            if proto != 'any' or right not in ('tcp', 'udp'):
                return None
            proto = right
        elif left in ({'payload': {'protocol': transport, 'field': 'dport'}} for transport in ('tcp', 'udp')):
            if proto != 'any' or type(right) is not int or right <= 0:
                return None
            proto, port = left['payload']['protocol'], right
        elif left in ({'payload': {'protocol': family, 'field': 'saddr' if inbound else 'daddr'}}
                      for family in ('ip', 'ip6')):
            if peer:
                return None
            if isinstance(right, dict) and set(right) == {'prefix'}:
                prefix = right['prefix']
                if not isinstance(prefix, dict) or set(prefix) != {'addr', 'len'}:
                    return None
                right = f"{prefix['addr']}/{prefix['len']}"
            if not isinstance(right, str) or not right or (
                    (':' in right) != (left['payload']['protocol'] == 'ip6')):
                return None
            peer = right
        else:
            return None
    return _simple(Spec(direction, INVERSE[next(iter(verdict))], peer, proto, port, interface))


def nftables(text):
    try:
        items = json.loads(text)['nftables']
    except (ValueError, TypeError, KeyError, RecursionError):
        raise FirewallError(UNREADABLE) from None
    require(isinstance(items, list) and all(isinstance(i, dict) for i in items), UNREADABLE)
    chains, rules, managed = {}, [], set()
    inactive = set()
    for item in items:
        table = item.get('table')
        if isinstance(table, dict):
            if table.get('name') == 'firewalld':
                managed.add('firewalld')
            if table.get('flags'):
                inactive.add((table.get('family'), table.get('name')))
        chain = item.get('chain')
        if not isinstance(chain, dict):
            continue
        family, name, table = (chain.get(k, '') for k in ('family', 'name', 'table'))
        if name.startswith(('ufw-', 'ufw6-')):
            managed.add('UFW')
        if (family not in ('ip', 'ip6', 'inet') or not IDENTIFIER.fullmatch(name)
                or not IDENTIFIER.fullmatch(table) or (family, table) in inactive
                or chain.get('type') != 'filter' or chain.get('hook') not in ('input', 'output')
                or chain.get('policy') not in ('accept', 'drop') or chain.get('flags')
                or table.lower().startswith(('firewalld', 'docker', 'libvirt', 'podman', 'netavark',
                                           'ufw', 'fail2ban', 'f2b', 'tailscale'))):
            continue
        direction = 'in' if chain['hook'] == 'input' else 'out'
        chains[(family, table, name)] = Scope(family, name, direction, chain['policy'], table,
                                              f"{chain['hook']} · priority {chain.get('prio', '—')}")
    for item in items:
        rule = item.get('rule')
        if not isinstance(rule, dict):
            continue
        key = (rule.get('family'), rule.get('table'), rule.get('chain'))
        scope = chains.get(key)
        if scope is None:
            continue
        handle = rule.get('handle')
        valid = type(handle) is int and 0 < handle < 2**64
        spec = (_nft_spec(rule.get('expr'), scope.direction)
                if valid and set(rule) == {'family', 'table', 'chain', 'handle', 'expr'} else None)
        body = json.dumps(rule.get('expr', []), separators=(',', ':'))
        # Counters change continuously. Uneditable expressions remain visible.
        body = re.sub(r'"(bytes|packets)":\d+', r'"\1":…', body)
        if rule.get('comment'):
            body = str(rule['comment']) + ' · ' + body
        rules.append(Rule(scope, plain(body, 500), spec, handle if valid else 0))
    conflict = ('Managed by ' + ', '.join(sorted(managed)) + '. Use that manager instead.') if managed else ''
    if not chains:
        return Report('nftables', 'unknown' if managed or any('chain' in i for i in items) else 'inactive',
                      conflict or 'No supported IPv4, IPv6 or inet input/output filter chains. '
                      'LinkWatch never creates tables or starts services.', conflict=conflict)
    return Report('nftables', 'active', 'Existing input and output filter chains only. Other hooks may also apply.',
                  tuple(chains.values()), tuple(rules), conflict=conflict)
