"""Host manager status, preflight, recovery and execution of reviewed plans.

The separate status check authorises only a single fixed read. Admin sessions
use a private helper. Code shared with that helper has no GUI dependencies.
"""
from __future__ import annotations

from dataclasses import replace
from ipaddress import ip_address
import os
from pathlib import Path

from . import firewall_parse
from .systemtools import RequestError, installed, run_system, session_time
from .firewall import ADMIN_MINUTES, MANAGERS, FirewallError, Host, Report, plan, require, risks, verify

TOOLS = {'ufw': 'ufw', 'firewalld': 'firewall-cmd', 'nftables': 'nft'}
MAX_RULES = 5000
CACHE_READ = ('--no-ask-password', '--no-pager', '--json=short', 'show-cache')


def admin_seconds(minutes):
    """Validate the selected limit on both sides of the approval boundary."""
    require(type(minutes) is int and minutes in ADMIN_MINUTES, 'Invalid Admin session duration.')
    return minutes * 60


def execute(name, args, elevated=False, *, cancel=None, expires=None):
    path = installed(name)
    require(path, 'A required system tool is unavailable or has unsafe permissions.')
    cmd = [path, *args]
    if elevated:
        # Verify status… in Preferences. No individual write can request elevation.
        require(any(name == tool and tuple(args) == _reading(manager, view)
                    for manager, tool in TOOLS.items() for view in range(4)),
                'Use an unlocked firewall session to make changes.')
        auth = installed('pkexec')
        require(auth and name in TOOLS.values(), 'Admin needs polkit (pkexec) and a desktop authentication agent.')
        cmd[:0] = [auth, '--disable-internal-agent']
    try:
        code, text = run_system(cmd, timeout=100 if elevated else 4, cancel=cancel, expires=expires)
    except RequestError as exc:
        raise FirewallError(str(exc)) from exc
    if elevated and code in (126, 127):
        raise FirewallError('Authorization cancelled or unavailable. Check your desktop polkit agent.')
    return code, text


def _service(run, name):
    try:
        code, text = run('systemctl', ('--no-ask-password', 'is-active', name + '.service'))
        if text in ('active', 'inactive', 'failed', 'activating', 'deactivating'):
            return text
    except FirewallError:
        pass
    return 'unknown'


def _firewalld_state(run):
    # Use the bus daemon itself. Addressing an absent service could start it.
    try:
        code, value = run('busctl', ('--system', '--no-pager', '--auto-start=no', 'call', 'org.freedesktop.DBus',
                                    '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner', 's',
                                    'org.fedoraproject.FirewallD1'))
        if not code and value in ('b true', 'b false'):
            return 'active' if value.endswith('true') else 'inactive'
    except FirewallError:
        pass
    return _service(run, 'firewalld')


def _ufw_config():
    try:
        value = Path('/etc/ufw/ufw.conf').read_text()
    except (OSError, UnicodeError):
        return 'unknown'
    for line in value.splitlines():
        if line.strip().lower() in ('enabled=yes', 'enabled=no'):
            return 'enabled' if line.strip().lower().endswith('yes') else 'disabled'
    return 'unknown'


def _reading(manager, view):
    if manager == 'ufw':
        return ('status', 'verbose')
    if manager == 'nftables':
        return ('--json', '--handle', 'list', 'ruleset')
    return (('--permanent',) if view % 2 else ()) + (
        '--list-all-policies' if view >= 2 else '--list-all-zones',)


def _guard(run, cancel, expires=None):
    if run is not execute or cancel is None:
        return run

    def guarded(name, args, elevated=False):
        return execute(name, args, elevated, cancel=cancel, expires=expires)

    return guarded


def inspect(backend='auto', view=0, admin=False, *, run=execute, cancel=None):
    run = _guard(run, cancel)
    require(backend in MANAGERS and view in range(4))
    tools = [key for key, name in TOOLS.items() if installed(name)]
    ufw = _service(run, 'ufw') if 'ufw' in tools else 'unavailable'
    daemon = _firewalld_state(run) if 'firewalld' in tools else 'unavailable'
    native = _service(run, 'nftables') if 'nftables' in tools else 'unavailable'
    configured = _ufw_config() if 'ufw' in tools else 'unknown'
    ufw_live = ufw == 'active' or configured == 'enabled'
    if backend == 'auto':
        backend = ('firewalld' if daemon == 'active' else 'ufw' if ufw_live else
                   'nftables' if native == 'active' else next(iter(tools), 'auto'))
    if backend not in tools:
        return Report(backend, 'unavailable', 'No supported system tool found for this selection.')
    if backend == 'firewalld' and daemon != 'active':
        return Report(backend, 'inactive' if daemon == 'inactive' else 'unknown',
                      'No active firewalld service detected. Use your system tools to manage it.', view=view)
    conflict = ''
    if (backend != 'firewalld' and daemon == 'active') or (backend != 'ufw' and ufw_live):
        conflict = 'Another firewall manager appears active. Review only to avoid conflicting changes.'
    code, text = run(TOOLS[backend], _reading(backend, view), admin)
    if code:
        if admin:
            raise FirewallError('The system could not read that ruleset. Check the selected manager and permissions.')
        hint = {'ufw': f'UFW configured {configured} · service {ufw}',
                'nftables': f'nftables service {native} · loaded rules unverified',
                'firewalld': 'firewalld service active'}[backend]
        return Report(backend, 'unknown', hint + '. Rule access may require authorization.', view=view)
    if backend == 'ufw':
        report = firewall_parse.ufw(text)
    elif backend == 'firewalld':
        report = firewall_parse.firewalld(text, view)
    else:
        report = firewall_parse.nftables(text)
    require(len(report.rules) <= MAX_RULES and len(report.scopes) <= 512,
            'Too many firewall entries to present safely. Use the system manager.')
    return replace(report, conflict=report.conflict or conflict)


def surroundings():
    """Re-use monitor sources for this review only, including other adapters and VPNs."""
    from .core import list_adapters
    from .networkinfo import LocalReader, link_details, system_resolvers

    links = link_details(list_adapters(), LocalReader())
    gateways = {str(ip) for src in links.values() for ip in src.gateways}
    local = {str(addr.ip) for src in links.values() for addr in src.addresses}
    dns = {str(ip) for src in links.values() for ip in (*src.dns, *src.dhcp)}
    dns.update(str(ip) for ip in system_resolvers())
    remote = []
    for value in os.getenv('SSH_CONNECTION', '').split()[::2]:
        try:
            remote.append(str(ip_address(value)))
        except ValueError:
            pass
    return Host(tuple(sorted(gateways)), tuple(sorted(local)), tuple(sorted(dns)), tuple(remote),
                bool(gateways and local and dns))


def _check(expires, cancel):
    require(not cancel.is_set() and session_time() < expires,
            'The admin session ended. Unlock and review again.')


def _read_live(before, run):
    # firewalld normally exposes live inventory to the user. Avoid unnecessary
    # polkit prompts when this particular read is already permitted.
    if before.backend == 'firewalld':
        report = inspect(before.backend, before.view, False, run=run)
        if report.status != 'unknown':
            return report
    return inspect(before.backend, before.view, True, run=run)


def _snapshot(history, report, source):
    try:
        history.save(report, source)
    except (OSError, ValueError) as exc:
        raise FirewallError('Snapshot failed. No change submitted. Check storage and snapshot preferences.') from exc


def commit(proposal, host, confirmed, expires, cancel, *, run=execute, history=None, session=None):
    """Only invoked after Review. Re-derive the plan and fail closed on any stale input."""
    run = session.read if session else _guard(run, cancel, expires)
    before = proposal.before
    require(plan(before, proposal.change) == proposal, 'The requested operation changed. Review it again.')
    require(not risks(proposal, host) or confirmed == 'APPLY', 'Type APPLY to confirm this risk.')

    _check(expires, cancel)
    latest = _read_live(before, run)
    require(latest == before, 'The firewall changed outside LinkWatch. Refresh and review the new rules.')
    require(surroundings() == host, 'Network conditions changed. Review the risks again.')
    _check(expires, cancel)
    if history is not None:
        _snapshot(history, before, 'Before ' + proposal.change.operation.lower())
    if session:
        _check(expires, cancel)
        session.apply(proposal, confirmed)
    else:
        _submit(proposal, expires, cancel, run)
    return 'System request accepted. Verify the result before leaving this tab to check for an exact undo.'


def _submit(proposal, expires, cancel, run):
    before = proposal.before
    for index, step in enumerate(proposal.steps):
        try:
            _check(expires, cancel)
            if before.backend == 'firewalld':
                require(_firewalld_state(run) == 'active', 'firewalld is no longer active.')
            arguments = step.arguments
            if before.backend == 'ufw':
                change = proposal.change
                spec = change.spec or (change.original.spec if change.original else None)
                if spec and spec.profile:
                    # Delete by the exact named rule and family, never a transient number.
                    code, text = run('ufw', ('app', 'info', spec.profile), True)
                    require(code == 0, 'The UFW application profile is unavailable. Refresh the rules.')
                    firewall_parse.ufw_profile_info(text, spec)
                    _check(expires, cancel)
                    if change.original:
                        code, text = run('ufw', ('status', 'numbered'), True)
                        require(code == 0 and firewall_parse.ufw_numbered(text).count(change.original.detail) == 1,
                                'The UFW application rule is no longer unique. Refresh the rules.')
                        _check(expires, cancel)
            if before.backend == 'ufw' and proposal.change.anchor:
                code, text = run('ufw', ('status', 'numbered'), True)
                require(code == 0, 'Could not verify the UFW insertion point.')
                number = firewall_parse.ufw_position(text, before, proposal.change.anchor)
                arguments = ('insert', str(number), *arguments[1:])
                _check(expires, cancel)
            code, text = run(TOOLS[before.backend], arguments, True)
            require(code == 0 and not any(s in text.lower() for s in
                    ('could not delete', 'skipping ', 'error:', 'warning:', 'not_enabled', 'already_enabled')),
                    'The firewall did not confirm the change. Check the rules before trying again.')
        except FirewallError as exc:
            if index:
                raise FirewallError('The new rule was submitted but removal was not confirmed. '
                                    'Both rules may remain. Check the firewall now.') from exc
            raise


def restore(history, entry, proposals, host, confirmed, expires, cancel, *, run=execute, session=None):
    """A reviewed sequence with verification between writes. No whole-ruleset imports."""
    from .firewall_history import restore_plans

    run = session.read if session else _guard(run, cancel, expires)
    require(confirmed == 'APPLY' and proposals, 'Type APPLY to confirm this restore.')
    _check(expires, cancel)
    require(history.read(entry.name) == entry, 'The snapshot changed. Review the restore again.')
    first = proposals[0].before
    require(restore_plans(first, entry.report) == proposals, 'The restore changed. Review it again.')
    current = _read_live(first, run)
    require(current == first, 'The firewall changed outside LinkWatch. Refresh and review the new rules.')
    done = 0
    for approved in proposals:
        try:
            _check(expires, cancel)
            next_plan = plan(current, approved.change)
            require(next_plan.steps == approved.steps, 'The actions no longer match Review.')
            require(surroundings() == host, 'Network conditions changed. Review again.')
            if not done:
                _check(expires, cancel)
                _snapshot(history, current, 'Before restore')
            if session:
                _check(expires, cancel)
                session.apply(next_plan, confirmed)
            else:
                _submit(next_plan, expires, cancel, run)
            _check(expires, cancel)
            current = _read_live(current, run)
            verify(next_plan, current)
            done += 1
        except FirewallError as exc:
            raise FirewallError(f'Restore stopped. Verified {done} of {len(proposals)} changes. '
                                f'The last step may have taken effect. Refresh the rules. {exc}') from exc
    require(not restore_plans(current, entry.report), 'Result differs from the snapshot. Refresh the rules.')
    return f'Restore verified. All {done} changes match the selected snapshot.'
