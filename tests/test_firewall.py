"""Offline policy, parser and safety checks. No system firewall tool is invoked."""
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from linkwatch import firewall_access as access, firewall_parse as parse
from linkwatch.core import Settings
from linkwatch.firewall import (Change, FirewallError, Host, Spec, Step,
                                comparison, network, overlaps, plan, risks, verify)
from linkwatch.networkinfo import LinkInfo


def ufw(*rows):
    return parse.ufw('\n'.join((
        'Status: active', 'Logging: on (low)', 'Default: deny (incoming), allow (outgoing), deny (routed)',
        'New profiles: skip', '', 'To                         Action      From',
        '--                         ------      ----',
        *(f'{dst:<27}{action:<12}{src}' for dst, action, src in rows)
    )))


def zones(*rich, view=0, ports=''):
    header = 'public (active)\n  target: default\n  interfaces: wlan0' if view < 2 else (
        'host-egress (active)\n  target: CONTINUE\n  ingress-zones: HOST\n  egress-zones: ANY')
    return parse.firewalld('\n'.join((header, '  services: ssh', '  ports: ' + ports, '  rich rules:',
                                       *('    ' + r for r in rich))), view)


def native(*rules, name='input', table='filter', family='inet', extra=()):
    entries = [{'table': dict(family=family, name=table)},
               {'chain': dict(family=family, table=table, name=name, hook='input',
                              type='filter', policy='accept', prio=0)}]
    entries.extend({'rule': dict(family=family, table=table, chain=name, **r)} for r in rules)
    return parse.nftables(json.dumps({'nftables': entries + list(extra)}))


def payload(protocol, field, value):
    return {'match': {'op': '==', 'left': {'payload': {'protocol': protocol, 'field': field}}, 'right': value}}


HOST = Host(('192.0.2.1', '2001:db8:1::1'), ('192.0.2.14',), ('192.0.2.53',),
            ('203.0.113.10',), True)
BLOCK = Spec('out', 'deny', '198.51.100.8', 'tcp', 5050)


def add(report, spec=BLOCK):
    return plan(report, Change('Add', next(s for s in report.scopes if s.direction == spec.direction), spec))


class Configuration(unittest.TestCase):
    def test_off_by_default_and_existing_profile_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.json'
            Settings().save(path)
            before = json.loads(path.read_text())
            for key in list(before):
                if key.startswith(('threat_', 'firewall_')):
                    del before[key]
            path.write_text(json.dumps(before))
            old = Settings.load(path)
            self.assertFalse(old.firewall_enabled or old.threat_ips or old.threat_domains or
                             old.threat_hagezi_ips or old.threat_hagezi_domains or old.threat_blocked)
            self.assertEqual((old.firewall_backend, old.firewall_snapshot_days), ('auto', 7))
            self.assertEqual(old.firewall_admin_minutes,5)
            new = replace(old, firewall_admin_minutes=15, firewall_enabled=True, firewall_backend='firewalld', threat_domains=True,
                          threat_hagezi_ips=True, threat_hagezi_domains=True, firewall_snapshot_days=30)
            new.save(path)
            self.assertEqual(Settings.load(path), new)

    def test_invalid_controls_rejected(self):
        for key, value in [('firewall_enabled', 'false'), ('threat_ips', 1), ('threat_domains', {}),
                           ('firewall_backend', '../manager'), ('firewall_snapshot_days', True),
                           ('firewall_admin_minutes', True), ('firewall_admin_minutes', 0),
                           ('firewall_admin_minutes', 60), ('firewall_admin_minutes', 5.0),
                           ('firewall_snapshot_days', 999), ('threat_hagezi_domains', 'yes')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                Settings(**{key: value})

    def test_only_unambiguous_networks(self):
        self.assertEqual(network('2001:0db8::a/128'), '2001:db8::a')
        self.assertEqual(network('192.0.2.1/32'), '192.0.2.1')
        for address in ('', 'any', 'hostname', '192.0.2.42/24', 'fe80::5%eth0', '::', '0.0.0.0',
                        '192.0.2.0/255.255.0.0', '192.0.2.3; other', '0.0.0.0/-1', '::1/0', '::/129'):
            with self.subTest(address=address), self.assertRaises(FirewallError):
                network(address)

    def test_no_raw_commands_or_unsupported_values(self):
        for attrs in (dict(interface='lo;'), dict(interface='-x'), dict(interface='br+'),
                      dict(port=65536), dict(port=-1), dict(port=True), dict(protocol='any'), dict(action='accept'),
                      dict(direction='forward'), dict(peer='1.2.3.4 --help'), dict(interface=[]), dict(peer=[])):
            with self.subTest(attrs=attrs), self.assertRaises(FirewallError):
                replace(BLOCK, **attrs).checked()
        with self.assertRaises(FirewallError):
            plan(ufw(), Change('Enable', ufw().scopes[0]))


def kde_connect():
    return ufw(*[(f'1714:1764/{proto} (KDE Connect{family})', 'ALLOW IN', 'Anywhere' + family)
                 for family in ('', ' (v6)') for proto in ('udp', 'tcp')])


class UFWProfiles(unittest.TestCase):
    def test_one_rule_per_family_exact_review_and_undo(self):
        report = kde_connect()
        self.assertEqual(len(report.rules), 2)
        for row, peer in zip(report.rules, ('0.0.0.0/0', '::/0')):
            self.assertEqual(row.spec.profile, 'KDE Connect')
            self.assertEqual(row.spec.services, '1714:1764/udp|1714:1764/tcp')
            change = plan(report, Change('Delete', row.scope, original=row))
            self.assertEqual(change.steps[0].arguments,
                             ('delete', 'allow', 'in', 'from', peer, 'to', 'any', 'app', 'KDE Connect'))
            info = {title: value for title, value, _ in comparison(change)}
            self.assertEqual(info['IP family'], f'IPv{row.family}')
            self.assertIn('1714:1764/tcp', info['Services'])
            self.assertIn('1714:1764/udp', info['Services'])
            self.assertTrue(any('KDE Connect' in warning for warning in risks(change, HOST)))
            self.assertNotIn('All service ports are affected.', risks(change, HOST))
            left = replace(report, rules=tuple(r for r in report.rules if r != row))
            inverse = verify(change, left)
            self.assertEqual(inverse.steps[0].arguments, change.steps[0].arguments[1:])
            self.assertEqual(verify(inverse, report), change)
            with self.assertRaises(FirewallError):
                plan(report, Change('Edit', row.scope, replace(row.spec,action='deny'), row))
            with self.assertRaises(FirewallError):
                add(report, replace(row.spec,services='443/tcp'))

    def test_unsafe_ambiguous_and_annotated_rules_stay_protected(self):
        for label in ('-flag','apps;who','No/Path','KDE (profile)','v6','any','a'*65):
            with self.assertRaises(FirewallError):
                replace(kde_connect().rules[0].spec, profile=label).checked()
        for services in ('', '0/tcp','20:19/udp','65536/tcp','443;echo','80/tcp|80/tcp','80/any'):
            with self.assertRaises(FirewallError):
                replace(kde_connect().rules[0].spec, services=services).checked()
        for backend in (native(),zones()):
            with self.assertRaises(FirewallError):
                add(backend,kde_connect().rules[0].spec)
        for kind, source in (('LIMIT IN','Anywhere'), ('ALLOW IN','Anywhere # memo'),
                             ('ALLOW IN','Anywhere (log)'), ('ALLOW IN','Anywhere (v6)')):
            item = ufw(('22/tcp (OpenSSH)',kind,source)).rules[0]
            self.assertIsNone(item.spec)
        a = ('22/tcp (OpenSSH)','ALLOW IN','Anywhere')
        for rows in ((a,a), (a,('23/tcp','DENY IN','Anywhere'),a)):
            report = ufw(*rows)
            self.assertFalse(any(r.spec and r.spec.profile for r in report.rules))
        rule = ufw(('22/tcp (OpenSSH)','ALLOW IN','Anywhere # memo'))
        with self.assertRaises(FirewallError):
            add(rule, ufw(a).rules[0].spec)

    def test_privileged_profile_check_rejects_mismatched_names_ports_and_duplicates(self):
        before=kde_connect()
        row=before.rules[0]
        proposal=plan(before,Change('Delete',row.scope,original=row))
        profile='Profile: KDE Connect\nTitle: Test\n\nPorts:\n  1714:1764/udp\n  1714:1764/tcp\n'
        numbered='Status: active\n[ 1] KDE Connect  ALLOW IN  Anywhere\n'
        for info,listing in ((profile.replace('KDE Connect','Other'),numbered),
                             (profile.replace('1714:1764/tcp','443/tcp'),numbered),
                             (profile,numbered+'[ 2] KDE Connect ALLOW IN Anywhere\n'),
                             (profile,numbered.replace('ALLOW IN','ALLOW OUT'))):
            runner=Mock(side_effect=[(0,info),(0,listing)])
            with self.assertRaises(FirewallError):
                access._submit(proposal,access.session_time()+60,threading.Event(),runner)
            self.assertTrue(all(call.args[1][0] in ('app','status') for call in runner.call_args_list))
        runner=Mock(side_effect=[(0,profile),(0,numbered),(0,'Rule deleted')])
        access._submit(proposal,access.session_time()+60,threading.Event(),runner)
        runner.assert_called_with('ufw',proposal.steps[0].arguments,True)

    def test_ranges_interface_outbound_and_coverage(self):
        from linkwatch.firewall import Draft
        from linkwatch.threats import assess
        report=ufw(('1714:1764/tcp (KDE Connect)','DENY IN','Anywhere'))
        for port,expected in ((1713,False),(1714,True),(1755,True),(1764,True),(1765,False)):
            draft=Draft('app','192.0.2.3','tcp',port,443,'in')
            self.assertEqual(assess(report,draft)=='Likely block',expected)
            self.assertNotEqual(assess(report,replace(draft,protocol='udp')),'Likely block')
            self.assertEqual(bool(overlaps(add(report,Spec('in','allow','192.0.2.3','tcp',port)))),expected)
        report=ufw(('2001:db8::24 1714:1764/tcp (KDE Connect)','ALLOW OUT','Anywhere (v6) on lo'))
        row=report.rules[0]
        self.assertEqual((row.family,row.spec.interface,row.spec.direction),(6,'lo','out'))
        self.assertEqual(plan(report,Change('Delete',row.scope,original=row)).steps[0].arguments,
                         ('delete','allow','out','on','lo','from','any','to','2001:db8::24','app','KDE Connect'))


class UFWTests(unittest.TestCase):
    def test_direction_port_family_and_metadata(self):
        report = ufw(('443/tcp', 'ALLOW IN', '192.0.2.1'),
                     ('2001:db8::3 53/udp', 'DENY OUT', 'Anywhere (v6) on lo'),
                     ('443/tcp (v6) on lo', 'REJECT IN', 'Anywhere (v6)'),
                     ('Anywhere/tcp (v6)', 'ALLOW OUT', 'Anywhere/tcp (v6) on lo'),
                     ('Anywhere', 'DENY IN', '2001:db8:1::/64'),
                     ('192.0.2.15', 'ALLOW IN', 'Anywhere'),
                     ('OpenSSH', 'LIMIT IN', 'Anywhere'),
                     ('5353/udp', 'ALLOW FWD', '192.0.2.0/24'))
        self.assertEqual(report.logging, 'low')
        self.assertEqual([s.policy for s in report.scopes], ['deny', 'allow'])
        self.assertEqual([r.spec for r in report.rules], [
            Spec('in','allow','192.0.2.1','tcp',443), Spec('out','deny','2001:db8::3','udp',53,'lo'),
            Spec('in','reject','::/0','tcp',443,'lo'), Spec('out','allow','::/0','tcp',0,'lo'),
            Spec('in','deny','2001:db8:1::/64'), Spec('in','allow','0.0.0.0/0',local='192.0.2.15'), None, None])
        self.assertFalse(parse.ufw('Status: inactive').editable)
        with self.assertRaises(FirewallError):
            parse.ufw('error')

    def test_exact_spec_avoids_deleting_another_family(self):
        report = ufw(('8443/tcp', 'ALLOW IN', 'Anywhere'), ('8443/tcp (v6)', 'ALLOW IN', 'Anywhere (v6)'))
        for r, peer in zip(report.rules, ('0.0.0.0/0', '::/0')):
            p = plan(report, Change('Delete', r.scope, original=r))
            self.assertEqual(p.steps[0].arguments,
                             ('delete', 'allow', 'in', 'proto', 'tcp', 'from', peer, 'to', 'any', 'port', '8443'))
            self.assertEqual(comparison(p)[0], ('Action','Allow',''))
            with self.assertRaises(FirewallError):
                plan(report, Change('Edit', r.scope, replace(r.spec, peer=''), r))
        with self.assertRaises(FirewallError):
            add(report, Spec('in','deny','','tcp',8443))

    def test_protected_log_comment_limit_and_bad_fields_are_read_only(self):
        for action, suffix in [('LIMIT IN', ''), ('ALLOW IN',' (log)'), ('DENY IN',' # existing'),
                               ('ALLOW IN',' (log-all) # saved')]:
            report = ufw(('2525/tcp', action, '192.0.2.11' + suffix))
            r = report.rules[0]
            self.assertIsNone(r.spec)
            with self.assertRaises(FirewallError):
                plan(report, Change('Delete',r.scope,original=r))
            with self.assertRaises(FirewallError):
                add(report, Spec('in','reject','192.0.2.11','tcp',2525))

    def test_actions_edits_and_reversible_verification(self):
        before = ufw()
        added = ufw(('198.51.100.8 5050/tcp','DENY OUT','Anywhere'))
        proposal = add(before)
        self.assertEqual(proposal.steps[0].arguments,
                         ('deny', 'out', 'proto','tcp','from','any','to','198.51.100.8','port','5050'))
        self.assertEqual(comparison(proposal)[0],('Action','','Deny'))
        undo = verify(proposal, added)
        self.assertEqual(undo.change.operation,'Delete')
        self.assertEqual(verify(undo, before),proposal)
        r = added.rules[0]
        edit = plan(added, Change('Edit',r.scope,replace(BLOCK,action='allow'),r))
        self.assertEqual(len(edit.steps),1)
        self.assertEqual(comparison(edit)[0],('Action','Deny','Allow'))
        moved = plan(added,Change('Edit',r.scope,replace(BLOCK,port=7890),r))
        self.assertEqual(len(moved.steps),2)
        self.assertEqual(moved.steps[1].arguments[0],'delete')
        with self.assertRaises(FirewallError):
            add(added,replace(BLOCK,action='allow'))
        with self.assertRaises(FirewallError):
            verify(proposal, replace(added,logging='off'))

    def test_default_policy_logging_and_no_unreviewed_extra_actions(self):
        report = ufw()
        s=report.scopes[1]
        p=plan(report,Change('Policy',s,value='deny'))
        self.assertEqual(p.steps[0].arguments,('default','deny','outgoing'))
        self.assertTrue(risks(p,HOST))
        for value in ('off','medium','high','full'):
            p=plan(report,Change('Logging',s,value=value))
            self.assertEqual(verify(p,replace(report,logging=value)).change.value,'low')
        for value in ('enable','reset','inactive','', 'low'):
            with self.assertRaises(FirewallError):
                plan(report,Change('Logging',s,value=value))


class FirewalldTests(unittest.TestCase):
    def test_live_saved_and_host_direction(self):
        rich='rule family="ipv6" destination address="2001:db8::5" port port="443" protocol="tcp" drop'
        for view in (2,3):
            report=zones(rich,view=view)
            rule=report.rules[-1]
            self.assertEqual(rule.spec,Spec('out','deny','2001:db8::5','tcp',443))
            args=plan(report,Change('Delete',rule.scope,original=rule)).steps[0].arguments
            self.assertEqual('--permanent' in args,view==3)
            self.assertIn('--policy=host-egress',args)
            self.assertEqual(args[-1],'--remove-rich-rule='+rich)
            self.assertNotIn('--reload',args)
        self.assertEqual(zones().scopes[0].direction,'in')
        self.assertFalse(parse.firewalld('',2).editable)
        self.assertFalse(parse.firewalld('forward\n  target: ACCEPT\n  ingress-zones: public\n  egress-zones: dmz\n  ports: 1000/tcp',2).editable)

    def test_port_action_and_complex_read_only(self):
        report=zones('rule priority="10" source address="192.0.2.4" reject',ports='80/tcp 1000-2000/udp')
        self.assertIsNone(report.rules[0].spec)  # service
        rule=report.rules[1]
        self.assertEqual(rule.spec,Spec('in','allow','','tcp',80))
        self.assertIsNone(report.rules[2].spec)
        self.assertIsNone(report.rules[3].spec)
        p=plan(report,Change('Delete',rule.scope,original=rule))
        self.assertEqual(p.steps[0].arguments,('--zone=public','--remove-port=80/tcp'))
        after=replace(report,rules=(report.rules[0],*report.rules[2:]))
        self.assertEqual(verify(p,after).steps[0].arguments,('--zone=public','--add-port=80/tcp'))
        with self.assertRaises(FirewallError):
            add(report,Spec('in','deny','192.0.2.4','tcp',80,'eth0'))

    def test_targets_are_saved_only(self):
        for view in range(4):
            current=zones(view=view)
            c=Change('Policy',current.scopes[0],value='DROP')
            if view%2:
                args=plan(current,c).steps[0].arguments
                self.assertEqual((args[0],args[-1]),('--permanent','--set-target=DROP'))
            else:
                with self.assertRaises(FirewallError):
                    plan(current,c)


class NftTests(unittest.TestCase):
    def test_handles_and_typed_filters(self):
        expressions=[{'match':{'op':'==','left':{'meta':{'key':'iifname'}},'right':'enp0s1'}},
                     payload('ip','saddr',{'prefix':{'addr':'192.0.2.0','len':24}}),
                     payload('udp','dport',5153), {'accept':None}]
        report=native(dict(handle=7,expr=expressions))
        row=report.rules[0]
        self.assertEqual(row.spec,Spec('in','allow','192.0.2.0/24','udp',5153,'enp0s1'))
        p=plan(report,Change('Edit',row.scope,replace(row.spec,action='deny'),row))
        self.assertEqual(p.steps[0].arguments,('replace','rule','inet','filter','input','handle','7',
                        'iifname','"enp0s1"','ip','saddr','192.0.2.0/24','udp','dport','5153','drop'))
        self.assertEqual(plan(report,Change('Delete',row.scope,original=row)).steps[0].arguments,
                         ('delete','rule','inet','filter','input','handle','7'))
        reject=native(dict(handle=7,expr=[payload('ip6','saddr','2001:db8::7'),
            {'reject':{'type':'icmpv6','expr':'port-unreachable'}}]))
        self.assertEqual(reject.rules[0].spec.action,'reject')

    def test_complex_or_annotated_rules_are_not_lossy_edits(self):
        report=native(dict(handle=1,expr=[{'counter':{'packets':2,'bytes':7}},{'accept':None}]),
                      dict(handle=2,expr=[{'drop':None}],comment='protected'),
                      dict(handle=3,expr=[payload('tcp','dport',0),{'drop':None}]),
                      dict(handle=4,expr=[{'jump':{'target':'policy'}}]),
                      dict(handle=5,expr=[{'reject':{'type':'tcp reset'}}]),
                      dict(handle=6,expr=[{'match':{'op':'!=','left':{},'right':22}},{'accept':None}]))
        for rule in report.rules:
            self.assertIsNone(rule.spec)
            with self.assertRaises(FirewallError):
                plan(report,Change('Delete',rule.scope,original=rule))
        self.assertEqual(native(dict(handle=1,expr=[{'counter':{'packets':100,'bytes':800}},{'accept':None}])).rules[0],
                         report.rules[0])

    def test_unknown_chain_and_manager_conflicts(self):
        self.assertFalse(native(name='legacy;').editable)
        self.assertFalse(native(table='firewalld').editable)
        self.assertFalse(native(extra=[{'chain':{'name':'ufw-user-input'}}]).editable)
        self.assertFalse(native(table='docker-network').editable)
        with self.assertRaises(FirewallError):
            add(native(family='ip'),Spec('in','deny','2001:db8::3'))
        self.assertFalse(parse.nftables('{"nftables":[]}').editable)
        with self.assertRaises(FirewallError):
            parse.nftables('not JSON')

    def test_invalid_tokens_and_arbitrary_policy_rejected(self):
        before=native()
        p=plan(before,Change('Policy',before.scopes[0],value='drop'))
        self.assertEqual(p.steps[0].arguments,('add','chain','inet','filter','input','{','policy','drop',';','}'))
        for key,value in [('kind','bridge'),('table','"filter"'),('name','x y')]:
            s=replace(before.scopes[0],**{key:value})
            with self.assertRaises(FirewallError):
                plan(replace(before,scopes=(s,)),Change('Policy',s,value='drop'))
        with self.assertRaises(FirewallError):
            plan(before,Change('Policy',before.scopes[0],value='drop ; }'))


class SafetyTests(unittest.TestCase):
    def test_own_gateway_dns_management_loopback_and_wide_match(self):
        for address, message in [('192.0.2.1','default gateway'), ('192.0.2.0/24','default gateway'),
                                 ('2001:db8:1::/64','default gateway'), ('192.0.2.14','local address'),
                                 ('192.0.2.53','DNS server'), ('203.0.113.10','remote login'),
                                 ('127.0.0.1','loopback'), ('::1','loopback'),
                                 ('0.0.0.0/0','default route'), ('::/0','default route'),
                                 ('','every address'),('198.51.0.0/16','broad network')]:
            with self.subTest(address=address):
                p=add(ufw(),replace(BLOCK,peer=address))
                self.assertIn(message, ' '.join(risks(p,HOST)))
        self.assertFalse(risks(add(ufw()),HOST))
        self.assertTrue(risks(add(ufw()),Host()))
        self.assertIn('remote access',' '.join(risks(add(ufw(),replace(BLOCK,port=22)),HOST)))
        self.assertIn('expose',' '.join(risks(add(ufw(),replace(BLOCK,direction='in',action='allow')),HOST)))

    def test_delete_allow_and_remove_block_both_get_reviewed(self):
        report=ufw(('192.0.2.1 53/udp','ALLOW OUT','Anywhere'),('198.51.100.8','DENY OUT','Anywhere'))
        for row,word in zip(report.rules,('may block your default gateway','previously denied')):
            p=plan(report,Change('Delete',row.scope,original=row))
            self.assertIn(word,' '.join(risks(p,HOST)))

    def test_overlaps_require_intersecting_scopes_networks_and_ports(self):
        report=ufw(('198.51.100.0/24 5050/tcp','ALLOW OUT','Anywhere'),
                   ('198.51.100.8 5060/tcp','ALLOW OUT','Anywhere'),
                   ('198.51.100.8 5050/udp','ALLOW OUT','Anywhere'),
                   ('5050/tcp','ALLOW IN','198.51.100.8'))
        proposal=add(report)
        self.assertEqual(overlaps(proposal),(report.rules[0],))
        self.assertIn('overlap',' '.join(risks(proposal,HOST)))

    def test_gateway_detection_across_all_local_links(self):
        link=LinkInfo('eth0',1)
        link.add_address('192.0.2.42/24')
        link.add_ip('gateways','192.0.2.1')
        link.add_ip('dns','192.0.2.2')
        with patch('linkwatch.core.list_adapters',return_value=['eth0']), \
             patch('linkwatch.networkinfo.link_details',return_value={'eth0':link}), \
             patch('linkwatch.networkinfo.system_resolvers',return_value=['127.0.0.53']), \
             patch.dict(os.environ, SSH_CONNECTION='203.0.113.10 5467 192.0.2.42 22'):
            host=access.surroundings()
        self.assertTrue(host.complete)
        self.assertEqual(host.gateways,('192.0.2.1',))
        self.assertIn('127.0.0.53',host.dns)
        self.assertIn('203.0.113.10',host.remote)


class AccessTests(unittest.TestCase):
    def test_detection_does_not_start_or_authenticate_services(self):
        def query(name,args,elevated=False):
            self.assertFalse(elevated)
            self.assertNotIn('start',args)
            if name=='busctl':
                self.assertIn('--auto-start=no',args)
                return 0,'b false'
            if name=='systemctl':
                return 3,'inactive'
            self.fail(name)
        with patch.object(access,'installed',side_effect=lambda n:n=='firewall-cmd'):
            self.assertEqual(access.inspect('auto',run=query).status,'inactive')
            self.assertEqual(access.inspect('ufw',run=query).status,'unavailable')
        with patch.object(access,'installed',return_value=None):
            self.assertEqual(access.inspect(run=query).status,'unavailable')

    def test_no_implicit_elevation_and_conflict_detection(self):
        def lookup(name,args,elevated=False):
            if name=='busctl':
                return 0,'b true'
            if name=='systemctl':
                return 0,'active'
            if name=='ufw':
                return (0,'Status: active') if elevated else (1,'Requires root')
            if name=='firewall-cmd':
                return 0,'public (active)\n  target: default'
            self.fail(name)
        with patch.object(access,'installed',return_value='/system/tool'),patch.object(access,'_ufw_config',return_value='enabled'):
            self.assertEqual(access.inspect(run=lookup).backend,'firewalld')
            self.assertFalse(access.inspect(run=lookup).editable)
            self.assertIn('configured enabled',access.inspect('ufw',run=lookup).note)
            self.assertFalse(access.inspect('ufw',admin=True,run=lookup).editable)

    def test_only_fixed_system_tools_with_sanitized_environment(self):
        self.assertIsNone(access.installed('/tmp/tool'))
        with patch.object(access,'installed',side_effect=lambda name:'/usr/bin/'+name), \
             patch('subprocess.Popen',side_effect=OSError()) as launch, \
             patch.dict(os.environ,PATH='/tmp',PYTHONPATH='/tmp',LD_LIBRARY_PATH='/tmp'):
            with self.assertRaises(FirewallError):
                access.execute('nft',access._reading('nftables',0),True)
            args=launch.call_args
            self.assertEqual(args.args[0],['/usr/bin/pkexec','--disable-internal-agent','/usr/bin/nft','--json','--handle','list','ruleset'])
            self.assertNotIn('LD_LIBRARY_PATH',args.kwargs['env'])
            self.assertNotIn('PYTHONPATH',args.kwargs['env'])
            self.assertNotIn('/tmp',args.kwargs['env']['PATH'])
            self.assertFalse(args.kwargs.get('shell',False))
            with self.assertRaises(FirewallError):
                access.execute('systemctl',('start',),True)
            with self.assertRaises(FirewallError):
                access.execute('ufw',('logging','medium'),True)
            self.assertEqual(launch.call_count,1)

    def test_change_requires_live_session_unmodified_plan_and_typed_acknowledgement(self):
        p=add(ufw(),replace(BLOCK,peer='0.0.0.0/0'))
        run=Mock(return_value=(0,'OK'))
        cancel=threading.Event()
        until=access.session_time()+60
        with patch.object(access,'inspect',return_value=p.before),patch.object(access,'surroundings',return_value=HOST):
            for bad,phrase,deadline in ((p,'',until), (p,'apply',until), (p,'APPLY',0),
                                     (replace(p,steps=(Step(('reset',),'test'),)),'APPLY',until)):
                with self.assertRaises(FirewallError):
                    access.commit(bad,HOST,phrase,deadline,cancel,run=run)
            cancel.set()
            with self.assertRaises(FirewallError):
                access.commit(p,HOST,'APPLY',until,cancel,run=run)
            run.assert_not_called()
            cancel.clear()
            access.commit(p,HOST,'APPLY',until,cancel,run=run)
            run.assert_called_once_with('ufw',p.steps[0].arguments,True)

    def test_no_write_when_rules_route_or_snapshot_change(self):
        p=add(ufw())
        run=Mock()
        history=Mock()
        history.save.side_effect=OSError()
        for state,host in ((replace(p.before,logging='off'),HOST),(p.before,replace(HOST,gateways=('192.0.2.8',))),
                           (p.before,HOST)):
            with patch.object(access,'inspect',return_value=state),patch.object(access,'surroundings',return_value=host):
                with self.assertRaises(FirewallError):
                    access.commit(p,HOST,'APPLY',access.session_time()+30,threading.Event(),run=run,history=history)
        run.assert_not_called()
        history.save.assert_called_once()

    def test_partial_edit_explained_without_retry(self):
        report=ufw(('198.51.100.8 5050/tcp','DENY OUT','Anywhere'))
        row=report.rules[0]
        p=plan(report,Change('Edit',row.scope,replace(row.spec,port=6060),row))
        for second in ((1,'error'), (0,'Could not delete non-existent rule'), FirewallError('Cancelled')):
            run=Mock(side_effect=[(0,'ok'),second])
            with patch.object(access,'inspect',return_value=report),patch.object(access,'surroundings',return_value=HOST):
                with self.assertRaisesRegex(FirewallError,'Both rules'):
                    access.commit(p,HOST,'APPLY',access.session_time()+30,threading.Event(),run=run)
            self.assertEqual(run.call_count,2)
