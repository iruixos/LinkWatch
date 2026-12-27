"""Turn explicitly selected IP lists into a bounded, reviewed group of normal rules."""
from __future__ import annotations

from dataclasses import dataclass, replace
from heapq import merge
from ipaddress import IPv4Address, IPv6Address, summarize_address_range
import time

from . import firewall_access as access
from .firewall import (ACTIONS, DIRECTIONS, Change, FirewallError, Plan, network,
                       plan, require, risks, verify)
from .firewall_history import MAX_CHANGES
from .threats import Feed


@dataclass(frozen=True)
class AddressList:
    feed: Feed
    trusted: bool

    @property
    def label(self):
        return self.feed.title + (' · Trusted' if self.trusted else ' · Watch')

    def usable(self):
        return (self.feed.kind.endswith('ips') and self.feed.usable(time.time())
                and self.feed.note in ('', 'Memory only'))

    def current(self, watch):
        key = self.feed.kind
        return (key in watch.selected and watch.feeds.get(key) is self.feed
                and (key in watch.trusted) == self.trusted and self.usable())


def _spans(source):
    require(source.usable(), 'Use a current IP list. Refresh the list in Preferences and try again.')
    ranges = []
    for entry in source.feed.entries:
        if isinstance(entry, (IPv4Address, IPv6Address)):
            require(not entry.is_unspecified, 'Replace unspecified addresses with an explicit network.')
            ranges.append((entry.version, int(entry), int(entry)))
        else:
            ranges.append((entry.version, int(entry.network_address), int(entry.broadcast_address)))
    return sorted(ranges)


def addresses(sources):
    """Exact union only. Never round a range up, discard a family or take the first N entries."""
    require(sources, 'Choose at least one IP list.')
    result = []
    previous = None

    def add(family, start, last):
        address = IPv4Address if family == 4 else IPv6Address
        for subnet in summarize_address_range(address(start), address(last)):
            result.append(network(str(subnet)))
            require(len(result) <= MAX_CHANGES,
                    f'These lists need more than {MAX_CHANGES} rules. Choose a smaller list for a '
                    'reviewable change. Large lists can still highlight connections.')

    for family, start, last in merge(*(_spans(src) for src in sources)):
        if previous is not None:
            version, first, end = previous
            if version == family and start <= end + 1:
                previous = version, first, max(end, last)
                continue
            add(*previous)
        previous = family, start, last
    if previous is not None:
        add(*previous)
    require(result, 'The selected IP lists are empty.')
    return tuple(result)


@dataclass(frozen=True)
class Batch:
    sources: tuple[AddressList, ...]
    targets: tuple[str, ...]
    proposals: tuple[Plan, ...]
    existing: tuple[str, ...]

    def current(self, watch):
        return all(source.current(watch) for source in self.sources)

    def warnings(self, host):
        allowing = self.proposals[0].change.spec.action == 'allow'
        notes = ['Rules keep these addresses when a list changes or is removed. '
                 'If a step fails, earlier rules may remain. Use Snapshots to review a restore.']
        if any(s.trusted != allowing for s in self.sources):
            notes.append('This will allow addresses on a Watch list.' if allowing else
                         'This will block addresses on a Trusted list.')
        for proposal in self.proposals:
            notes.extend(risks(proposal, host))
        return tuple(dict.fromkeys(notes))

    def rows(self):
        first = self.proposals[0]
        spec = first.change.spec
        local = spec.local or 'Any address in the matching family'
        rows = [('Lists', '—', '\n'.join(source.label for source in self.sources)),
                ('Action', '', ACTIONS[spec.action]), ('Direction', '', DIRECTIONS[spec.direction]),
                ('Protocol', '', spec.protocol.upper()), ('Local address', '', local),
                ('Local port', '', str(spec.local_port or 'Any')), ('Remote port', '', str(spec.peer_port or 'Any')),
                ('Interface', '', spec.interface or 'All in scope')]
        for index, target in enumerate(self.targets, 1):
            rows.append((f'Remote {index}', target if target in self.existing else '', target))
        return rows


def prepare(report, scope, template, sources, targets):
    """Every candidate goes through the same typed planner as a single rule."""
    require(0 < len(targets) <= MAX_CHANGES and len(set(targets)) == len(targets), 'Check the list selection.')
    proposals, existing = [], []
    for peer in targets:
        spec = replace(template, peer=peer).checked()
        if any(row.scope == scope and row.spec == spec for row in report.rules):
            existing.append(peer)
            continue
        proposals.append(plan(report, Change('Add', scope, spec)))
    require(proposals, 'All selected rules are already present.')
    require(len(report.rules) + len(proposals) <= 5000, 'This would exceed the recoverable inventory size.')
    return Batch(sources, targets, tuple(proposals), tuple(existing))


def apply(batch, host, confirmed, expires, cancel, *, history, session):
    """Use the existing session and typed helper, with verification after every write."""
    require(confirmed == 'APPLY' and batch.proposals, 'Type APPLY to confirm the list rules.')
    access._check(expires, cancel)
    first = batch.proposals[0]
    current = first.before
    targets = addresses(batch.sources)
    require(prepare(current, first.change.scope, first.change.spec, batch.sources, targets) == batch,
            'The list rules changed. Review again.')
    require(access._read_live(current, session.read) == current, 'The firewall changed. Refresh and review again.')
    total, done = len(batch.proposals), 0
    for approved in batch.proposals:
        try:
            access._check(expires, cancel)
            require(all(source.usable() for source in batch.sources), 'A list expired. Refresh it and review again.')
            pending = plan(current, approved.change)
            require(pending.steps == approved.steps, 'The requested action changed. Review again.')
            require(access.surroundings() == host, 'Network conditions changed. Review again.')
            access._check(expires, cancel)
            if not done:
                access._snapshot(history, current, 'Before add')
            access._check(expires, cancel)
            session.apply(pending, confirmed)
            access._check(expires, cancel)
            current = access._read_live(current, session.read)
            verify(pending, current)
            done += 1
        except (OSError, FirewallError) as exc:
            raise FirewallError(f'List change stopped. Verified {done} of {total} rules. '
                                f'Check the firewall and the pre-change snapshot before retrying. {exc}') from exc
    return f'Verified {done} new list rule{"s" if done != 1 else ""}. Use Snapshots to review a restore.'
