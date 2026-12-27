"""Offline tests of fixed list unions, endpoint fidelity and ordered rule assessment."""
from dataclasses import replace
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from linkwatch import firewall_access as access, list_rules
from linkwatch.firewall import Draft, FirewallError, Rule, Spec, comparison, overlaps, risks, verify
from linkwatch.firewall_helper import decode_change, encode_change
from linkwatch.firewall_history import History, restore_plans
from linkwatch.list_sources import CustomList
from linkwatch.threats import RuleCoverage, assess, parse_custom
from test_firewall import HOST, add, native, payload, ufw, zones


def group(text, name='Sites', trusted=False):
    item = CustomList(name, 'ips', text=text, trusted=trusted)
    return list_rules.AddressList(parse_custom(item, text.encode()), item.trusted)


class ListRules(unittest.TestCase):
    def setUp(self):
        self.groups = (group('192.0.2.10\n192.0.2.11', trusted=True),
                       group('192.0.2.11\n2001:db8::1', name='Extra'))
        self.targets = list_rules.addresses(self.groups)
        self.report = ufw()
        self.scope = next(s for s in self.report.scopes if s.direction == 'out')
        self.spec = Spec('out', 'deny', self.targets[0], 'tcp', 443)
        self.batch = list_rules.prepare(self.report, self.scope, self.spec, self.groups, self.targets)

    def test_exact_union_mixed_families_and_review(self):
        self.assertEqual(self.targets, ('192.0.2.10/31', '2001:db8::1'))
        rows = self.batch.rows()
        self.assertTrue(any('Trusted' in r[2] and 'Watch' in r[2] for r in rows))
        self.assertTrue(all(any(r[2] == a for r in rows) for a in self.targets))
        self.assertTrue(any('Trusted' in w for w in self.batch.warnings(HOST)))
        self.assertEqual(len(self.batch.proposals), 2)
        addresses = list_rules.addresses((group('198.51.100.0/25\n198.51.100.4\n198.51.100.128/26'),
                                          group('198.51.100.240\n198.51.100.241\n198.51.100.243')))
        self.assertEqual(addresses, ('198.51.100.0/25','198.51.100.128/26','198.51.100.240/31','198.51.100.243'))

    def test_review_skips_only_exact_existing_and_rejects_an_implicit_edit(self):
        existing = ufw(('192.0.2.10/31 443/tcp','DENY OUT','Anywhere'))
        batch = list_rules.prepare(existing, self.scope, self.spec, self.groups, self.targets)
        self.assertEqual(batch.existing, self.targets[:1])
        self.assertEqual(len(batch.proposals), 1)
        self.assertIn(('Remote 1', self.targets[0], self.targets[0]), batch.rows())
        with self.assertRaises(FirewallError):
            list_rules.prepare(existing, self.scope, replace(self.spec, action='allow'), self.groups, self.targets)
        with self.assertRaises(FirewallError):
            list_rules.prepare(self.report, self.scope, replace(self.spec, local='192.0.2.12'), self.groups, self.targets)

    def test_no_silent_truncation_or_hostname_resolution(self):
        entries = [f'203.0.113.{2*i+1}' for i in range(65)]
        self.assertEqual(len(list_rules.addresses((group('\n'.join(entries[:64])),))), 64)
        with self.assertRaisesRegex(FirewallError, '64'):
            list_rules.addresses((group('\n'.join(entries)),))
        for invalid in (replace(self.groups[0].feed, kind='domains'),
                        replace(self.groups[0].feed, updated=0, local=False),
                        replace(self.groups[0].feed, note='Refresh failed · cached')):
            with self.assertRaises(FirewallError):
                list_rules.addresses((list_rules.AddressList(invalid, False),))
        with self.assertRaises(FirewallError):
            list_rules.addresses((group('0.0.0.0'),))

    def test_batch_must_be_current_confirmed_and_identical_to_review(self):
        def check(batch=None, confirmed='APPLY', stale=False, cancelled=False):
            session = Mock()
            token = Event()
            if cancelled:
                token.set()
            history = Mock()
            with patch.object(access, '_read_live', return_value=zones() if stale else self.report), \
                 patch.object(access, 'surroundings', return_value=HOST), self.assertRaises(FirewallError):
                list_rules.apply(batch or self.batch, HOST, confirmed, access.session_time()+50, token,
                                 history=history, session=session)
            history.save.assert_not_called()
            session.apply.assert_not_called()
        check(confirmed='')
        check(stale=True)
        check(cancelled=True)
        check(replace(self.batch, targets=self.targets[:1]))
        check(replace(self.batch, proposals=self.batch.proposals[:1]))
        check(replace(self.batch, sources=(group('192.0.2.1'),)))
        watch = Mock(selected=[s.feed.kind for s in self.groups],
                     feeds={s.feed.kind:s.feed for s in self.groups}, trusted={self.groups[0].feed.kind})
        self.assertTrue(self.batch.current(watch))
        watch.feeds[self.groups[0].feed.kind] = replace(self.groups[0].feed)
        self.assertFalse(self.batch.current(watch))

    def test_revalidated_sequence_saves_one_snapshot_and_stops_after_any_drift(self):
        one = ufw(('192.0.2.10/31 443/tcp', 'DENY OUT', 'Anywhere'))
        two = ufw(('192.0.2.10/31 443/tcp', 'DENY OUT', 'Anywhere'),
                  ('2001:db8::1 443/tcp', 'DENY OUT', 'Anywhere (v6)'))
        for drift in (False, True):
            with TemporaryDirectory() as temp:
                history = History(Path(temp))
                session = Mock()
                with patch.object(access, '_read_live', side_effect=(self.report, two if drift else one, two)), \
                     patch.object(access, 'surroundings', return_value=HOST):
                    def submit():
                        return list_rules.apply(self.batch, HOST, 'APPLY', access.session_time()+50, Event(),
                                                history=history, session=session)
                    if drift:
                        with self.assertRaisesRegex(FirewallError, 'Verified 0 of 2'):
                            submit()
                        self.assertEqual(session.apply.call_count, 1)
                    else:
                        self.assertIn('Verified 2', submit())
                        self.assertEqual(session.apply.call_count, 2)
                        self.assertEqual(session.apply.call_args.args[0].before, one)
                snapshots = history.records(two)[0]
                self.assertEqual(len(snapshots), 1)
                self.assertEqual(snapshots[0].report, self.report)
                self.assertEqual(len(restore_plans(two, snapshots[0].report)), 2)


class Endpoints(unittest.TestCase):
    def setUp(self):
        self.spec = Spec('out', 'deny', '203.0.113.10', 'tcp', 443, source_port=52096, local='192.0.2.14')
        self.draft = Draft('Browser', '203.0.113.10', 'tcp', 52096, 443, 'out', '192.0.2.14')

    def test_ufw_two_addresses_and_two_ports_review_helper_verify_delete(self):
        for direction in ('in', 'out'):
            spec = replace(self.spec, direction=direction)
            proposal = add(ufw(), spec)
            args = ('deny', direction, 'proto', 'tcp', 'from', spec.source, 'port', '52096',
                    'to', spec.destination, 'port', '443')
            self.assertEqual(proposal.steps[0].arguments, args)
            before = ufw((spec.destination+' 443/tcp', 'DENY '+direction.upper(), spec.source+' 52096/tcp'))
            self.assertEqual(before.rules[0].spec, spec)
            undo = verify(proposal, before)
            self.assertEqual(undo.steps[0].arguments, ('delete', *args))
            self.assertEqual(decode_change(ufw(), encode_change(proposal, 'APPLY')), proposal)
            details = {title:new for title, _, new in comparison(proposal)}
            self.assertIn(spec.source, details['Source'])
            self.assertIn('52096', details['Source'])
            self.assertIn('443', details['Destination'])
            self.assertIn('Local' if direction == 'out' else 'Remote', details['Source'])
            self.assertTrue(any('52096' in msg for msg in risks(proposal, HOST)))
            with self.assertRaises(FirewallError):
                decode_change(ufw(), encode_change(proposal, ''))
            invalid = encode_change(proposal, 'APPLY')
            invalid['spec']['source_port'] = True
            with self.assertRaises(FirewallError):
                decode_change(ufw(), invalid)
        for change in ({'source_port': -1}, {'source_port': 65536}, {'source_port': 1.5},
                       {'local': 'localhost'}, {'local': '2001:db8::1'}, {'local': '192.0.2.4/24'},
                       {'protocol': 'any'}, {'port': 0, 'protocol': 'any'}):
            with self.assertRaises(FirewallError):
                replace(self.spec, **change).checked()
        for src in ('192.0.2.3 5152/udp', '192.0.2.3 5152', '192.0.2.3 0/tcp', '192.0.2.3 3:5/tcp'):
            self.assertIsNone(ufw(('443/tcp', 'ALLOW IN', src)).rules[0].spec)

    def test_nftables_and_firewalld_keep_supported_endpoints_only(self):
        spec = replace(self.spec, direction='in')
        expr = [payload('ip','saddr',spec.source),payload('ip','daddr',spec.destination),
                payload('tcp','sport',52096),payload('tcp','dport',443),{'drop':None}]
        rule = native(dict(handle=2,expr=expr)).rules[0]
        self.assertEqual(rule.spec, spec)
        self.assertEqual(add(native(), spec).steps[0].arguments[-13:],
                         ('ip','saddr',spec.source,'ip','daddr',spec.destination,'tcp','sport','52096',
                          'tcp','dport','443','drop'))
        for extra in (payload('tcp','sport',21),payload('udp','sport',21),payload('ip','daddr',spec.destination)):
            self.assertIsNone(native(dict(handle=4,expr=[extra,*expr])).rules[0].spec)
        with self.assertRaisesRegex(FirewallError, 'one port'):
            add(zones(), spec)
        rich = ('rule family="ipv4" source address="203.0.113.10" destination address="192.0.2.14" '
                'source-port port="52096" protocol="tcp" drop')
        self.assertEqual(zones(rich).rules[-1].spec, replace(spec, port=0))
        self.assertEqual(add(zones(), replace(spec, port=0)).steps[0].arguments[-1], '--add-rich-rule='+rich)

    def test_overlap_and_assessment_distinguish_both_ports_and_local_ip(self):
        report = ufw(('203.0.113.10 443/tcp', 'DENY OUT', '192.0.2.14 52096/tcp'))
        self.assertEqual(assess(report, self.draft), 'Likely block')
        for diff in ({'local':'192.0.2.15'}, {'local':''}, {'local_port':52999}, {'peer_port':444}):
            self.assertNotEqual(assess(report, replace(self.draft, **diff)), 'Likely block')
        for diff in ({'local':'192.0.2.15'}, {'source_port':60000}, {'peer':'203.0.113.11'}):
            self.assertFalse(overlaps(add(report, replace(self.spec, **diff))))
        self.assertEqual(overlaps(add(report, replace(self.spec, source_port=0))), report.rules)
        with TemporaryDirectory() as temp:
            h = History(Path(temp))
            saved = h.read(h.save(report,'Manual'))
            self.assertEqual(saved.report, report)
            self.assertEqual(restore_plans(ufw(), saved.report)[0].change.spec, self.spec)

    def test_index_preserves_order_scope_and_partial_evidence(self):
        base = ufw()
        scope = next(s for s in base.scopes if s.direction == 'out')
        broad = Rule(scope,'network',Spec('out','allow','203.0.113.0/24','tcp',443))
        exact = Rule(scope,'exact',self.spec)
        opaque = Rule(scope,'other')
        for rules, expected in (((exact, broad), 'Likely block'), ((broad, exact), 'Allow rule seen'),
                                ((opaque, exact), 'Check block scope'), ((exact, opaque), 'Likely block'),
                                ((opaque,), 'Rules partly verified')):
            report = replace(base, rules=rules)
            self.assertEqual(assess(report,self.draft), expected)
            self.assertEqual(assess(base,self.draft,RuleCoverage(report)), 'No explicit block seen')
        noise = [Rule(scope,'example',replace(self.spec, peer=str(ip_address(0xc0000200+i))))
                 for i in range(2000)]
        self.assertEqual(assess(replace(base,rules=(*noise,exact)),self.draft),'Likely block')
