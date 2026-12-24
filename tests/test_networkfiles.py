"""All operations target disposable files. No polkit, live service or real profile."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from linkwatch import networkfiles as files
from linkwatch import profile_access as access
from linkwatch import profile_helper as helper
from linkwatch.systemtools import RequestError
from test_ip_settings import cfg, manual


NETWORK = """[Match]
Name=eth0
[Network]
DHCP=ipv4
IPv6AcceptRA=no
DNS=192.0.2.1
# Keep unrelated options
LLMNR=no
[DHCPv4]
RouteMetric=73
"""
PLAN = """network:
  version: 2
  wifis:
    eth0:
      dhcp4: true
      accept-ra: false
      nameservers:
        search: [example.test]
      access-points:
        "Fixture SSID":
          password: 'synthetic-only'
      routes:
        - to: 198.51.100.0/24
          via: 192.0.2.5
  ethernets:
    eth1:
      dhcp4: true
      # Keep this comment
"""


class Files(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / 'etc/systemd/network'

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        return path

    def assign(self, relative, data, *, generated=''):
        ref = generated or relative
        self.write('run/systemd/netif/links/2', f'ADMIN_STATE=configured\nNETWORK_FILE=/{ref}\n')
        return self.write(relative, data)

    def read(self, manager):
        self.assertEqual(files.identify('eth0', 2, self.root), manager)
        return files.read_document(manager, 'eth0', 2, self.root)

    def test_networkd_repeated_keys_and_dual_stack(self):
        self.assign('etc/systemd/network/20-test.network', NETWORK.replace('DHCP=ipv4', 'DHCP=yes'))
        doc = self.read(files.NETWORKD)
        self.assertEqual(doc.profile.families, (cfg(dns='192.0.2.1'), cfg(6, 'dhcp')))
        proposed = replace(doc.profile, families=(manual(dns='192.0.2.2, 192.0.2.3', reject='192.0.2.10/32'),
                                                 doc.profile.families[1]))
        result = doc.propose(proposed)
        for key in ('LLMNR=no', 'RouteMetric=73', 'DenyList=192.0.2.10/32', 'DHCP=ipv6',
                    'DNS=192.0.2.2\nDNS=192.0.2.3', 'Gateway=192.0.2.1'):
            self.assertIn(key, result)
        self.assertEqual(doc.path.read_text(), doc.text)

    def test_networkd_dhcpv6_only_does_not_wait_for_a_disabled_ra(self):
        path = self.assign('etc/systemd/network/20-test.network', NETWORK.replace('IPv6AcceptRA=no', 'IPv6AcceptRA=yes'))
        doc = self.read(files.NETWORKD)
        after = replace(doc.profile, families=(doc.profile.families[0], cfg(6, 'dhcp')))
        text = doc.propose(after)
        self.assertIn('IPv6AcceptRA=no', text)
        self.assertIn('WithoutRA=solicit', text)
        path.write_text(text)
        doc = self.read(files.NETWORKD)
        text = doc.propose(replace(doc.profile, families=(doc.profile.families[0], cfg(6))))
        self.assertIn('IPv6AcceptRA=yes', text)
        self.assertNotIn('WithoutRA=', text)
        path.write_text(text + '\n[DHCPv6]\nWithoutRA=information-request\n')
        doc = self.read(files.NETWORKD)
        with self.assertRaises(RequestError):
            doc.propose(replace(doc.profile, families=after.families))

    def test_one_profile_no_broad_match_symlink_dropin_or_route(self):
        name = 'etc/systemd/network/20-test.network'
        for text in (NETWORK.replace('eth0', 'eth*'), NETWORK + '[Route]\nGateway=192.0.2.1\n',
                     NETWORK + 'AllowList=192.0.2.3\n'):
            self.assign(name, text)
            with self.assertRaises(RequestError):
                self.read(files.NETWORKD)
        path = self.assign(name, NETWORK)
        addition = self.write(name+'.d/50-test.conf', NETWORK)
        with self.assertRaises(RequestError):
            self.read(files.NETWORKD)
        addition.unlink()
        path.unlink()
        path.symlink_to(self.write('other', NETWORK))
        with self.assertRaises(RequestError):
            self.read(files.NETWORKD)
        for value in ('..', 'eth*', '-r', 'eth0/wlan0', 'lo', 'eth0\n'):
            with self.assertRaises(RequestError):
                files.identify(value, 2, self.root)

    def test_interfaces_preserve_other_stanzas(self):
        self.write('run/network/ifstate', 'eth0=eth0\n')
        head = 'auto lo\niface lo inet loopback\nallow-hotplug eth0\n'
        tail = 'iface eth1 inet dhcp\n'
        path = self.write('etc/network/interfaces', head+'iface eth0 inet dhcp\n'+tail)
        doc = self.read(files.IFUP)
        proposed = replace(doc.profile, families=(manual(dns='192.0.2.11'), None))
        result = doc.propose(proposed)
        self.assertEqual(result, head+'iface eth0 inet static\n    address 192.0.2.22/24\n'
                         '    gateway 192.0.2.1\n    dns-nameservers 192.0.2.11\n'+tail)
        path.write_text(result)
        self.assertEqual(self.read(files.IFUP).propose(replace(proposed, device=self.read(files.IFUP).profile.device,
                                                               families=doc.profile.families)), head+'iface eth0 inet dhcp\n'+tail)
        self.write('etc/network/interfaces.d/duplicate', 'iface eth0 inet dhcp\n')
        with self.assertRaises(RequestError):
            self.read(files.IFUP)

    def test_dhcpcd_needs_runtime_evidence_and_exact_section(self):
        self.write('etc/dhcpcd.conf', 'hostname\ninterface eth0\nmetric 20\ninterface eth1\nmetric 50\n')
        self.assertFalse(files.identify('eth0', 2, self.root))
        self.write('run/dhcpcd/eth0.pid', '123')
        self.write('proc/123/comm', 'dhcpcd\n')
        doc = self.read(files.DHCPCD)
        proposed = replace(doc.profile, families=(manual(dns='192.0.2.10'), None))
        result = doc.propose(proposed)
        self.assertIn('static ip_address=192.0.2.22/24', result)
        self.assertIn('metric 20\ninterface eth1\nmetric 50\n', result)
        result = doc.propose(replace(doc.profile, families=(cfg(reject='192.0.2.55'),None)))
        self.assertIn('blacklist 192.0.2.55\n', result)
        self.write('run/dhcpcd/eth0.pid', '')
        self.write('run/dhcpcd/eth0-4.pid', '123')
        self.assertEqual(files.dhcpcd_instance('eth0', self.root), ('-4','eth0'))
        self.write('proc/123/cmdline', 'dhcpcd\0-f\0/other\0eth0\0')
        with self.assertRaises(RequestError):
            files.identify('eth0',2,self.root)

    def test_only_active_ifupdown_sources_and_failed_down_recovery(self):
        self.write('run/network/ifstate', 'eth0=eth0\n')
        main = self.write('etc/network/interfaces', 'source-directory /etc/network/interfaces.d\n')
        path = self.write('etc/network/interfaces.d/wired.cfg', 'iface eth0 inet dhcp\n')
        with self.assertRaises(RequestError):
            self.read(files.IFUP)  # source-directory ignores names with dots
        main.write_text('source /etc/network/interfaces.d/*.cfg\n')
        doc = self.read(files.IFUP)
        proposed = replace(doc.profile, families=(manual(), None))
        with patch.object(helper, '_validate'), patch.object(helper, '_run',
                side_effect=[RequestError('failed during disconnect'), None]) as tool:
            with self.assertRaisesRegex(RequestError, 'original file'):
                helper._save(doc, proposed, True)
            self.assertEqual([call.args for call in tool.call_args_list], [('ifdown','eth0'),('ifup','eth0')])
        self.assertEqual(path.read_text(), 'iface eth0 inet dhcp\n')

    def test_iwd_dedicated_ip_preserves_protected_content_and_no_path_from_gui(self):
        data = '[Security]\nPreSharedKey=synthetic-only\n[IPv6]\nEnabled=true\n[Settings]\nAutoConnect=true\n'
        path = self.write('var/lib/iwd/Example Network.psk', data)
        wifi = 'Example Network', 'psk'
        doc = files.read_document(files.IWD_IP, 'eth0', 2, self.root, wifi=wifi)
        self.assertEqual(doc.profile.families, (cfg(), cfg(6)))
        self.assertNotIn('synthetic-only', repr(doc))
        self.assertNotIn('synthetic-only', str(helper.encode(doc.profile.families)))
        proposed = replace(doc.profile, families=(manual(), cfg(6, 'manual', '2001:db8::2/64', 'fe80::1')))
        rendered = doc.propose(proposed)
        self.assertIn(data.split('[IPv6]')[0], rendered)
        self.assertIn('Enabled=true\n[Settings]\nAutoConnect=true\n', rendered)
        self.assertIn('Netmask=255.255.255.0', rendered)
        self.assertIn('Address=2001:db8::2/64', rendered)
        path.write_text(rendered)
        current = files.read_document(files.IWD_IP, 'eth0', 2, self.root, wifi=wifi)
        reset = current.propose(replace(current.profile, families=doc.profile.families))
        self.assertNotIn('Gateway=', reset)
        self.assertEqual(files._iwd_filename(('../x','open')), '=2e2e2f78.open')
        for invalid in (None, ('','psk'), ('abc','../x'), ('x'*33, 'open')):
            with self.assertRaises(RequestError):
                files._iwd_filename(invalid)
        with patch.object(access, '_request') as call:
            self.assertIsInstance(access.load(files.IWD_IP, 'eth0', 2, Event()), access.Protected)
            call.assert_not_called()

    def test_netplan_only_touches_selected_network(self):
        try:
            files._yaml()
        except RequestError:
            self.skipTest('Netplan system package required')
        path = self.assign('etc/netplan/50-profile.yaml', PLAN, generated='run/systemd/network/10-netplan-eth0.network')
        doc = self.read(files.NETPLAN)
        proposed = replace(doc.profile, families=(manual(dns='192.0.2.9'), None))
        result = doc.propose(proposed)
        self.assertIn(PLAN[PLAN.index('      access-points:'):PLAN.index('      routes:')], result)
        self.assertIn(PLAN[PLAN.index('  ethernets:'):], result)
        self.assertIn('example.test', result)
        self.assertIn('198.51.100.0/24', result)
        self.assertNotIn('synthetic-only', str(helper.encode(doc.profile.families)))
        self.assertNotIn('synthetic-only', str(doc.profile))
        path.write_text(result)
        current = self.read(files.NETPLAN)
        result = current.propose(replace(current.profile, families=doc.profile.families))
        self.assertNotIn('192.0.2.22', result)
        self.assertIn('198.51.100.0/24', result)
        self.write('etc/netplan/other.yaml', PLAN)
        with self.assertRaises(RequestError):
            self.read(files.NETPLAN)

    def test_netplan_dns_includes_router_advertisements_and_preserves_separate_options(self):
        try:
            files._yaml()
        except RequestError:
            self.skipTest('Netplan system package required')
        original = ('network:\n  version: 2\n  ethernets:\n    eth0:\n'
                    '      accept-ra: true\n      ra-overrides:\n        use-domains: route\n')
        path = self.assign('etc/netplan/sample.yaml', original, generated='run/systemd/network/10-netplan-eth0.network')
        for dhcp in (False, True):
            path.write_text(original + ('      dhcp6: true\n' if dhcp else ''))
            doc = self.read(files.NETPLAN)
            changed = (None, cfg(6, dns='2001:db8::53', ignore='yes'))
            text = doc.propose(replace(doc.profile, families=changed))
            self.assertEqual(text.count('use-dns: false'), 1 + int(dhcp))
            self.assertEqual('dhcp6-overrides' in text, dhcp)
            self.assertIn('use-domains: route', text)
            path.write_text(text)
            reread = self.read(files.NETPLAN)
            self.assertEqual(reread.profile.families, changed)
            self.assertNotIn('use-dns: false', reread.propose(replace(reread.profile, families=doc.profile.families)))
            with self.assertRaises(RequestError):
                doc.propose(replace(doc.profile, families=(None, cfg(6, 'dhcp'))))
        path.write_text(original + '      dhcp6: true\n      dhcp6-overrides: {use-dns: false}\n')
        with self.assertRaisesRegex(RequestError, 'different IPv6 DNS policies'):
            self.read(files.NETPLAN)

    def test_stale_review_before_write_backup_and_recovery(self):
        path = self.assign('etc/systemd/network/20-single.network', NETWORK)
        path.chmod(0o640)
        doc = self.read(files.NETWORKD)
        proposed = replace(doc.profile, families=(manual(), None))
        path.write_text(NETWORK+'# changed independently\n')
        with patch.object(helper, '_run') as tool:
            with self.assertRaisesRegex(RequestError, 'changed'):
                helper._save(doc, proposed, True)
            path.write_text(NETWORK)
            self.assertIn('verified', helper._save(doc, proposed, False))
            tool.assert_not_called()
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            backup = path.with_name('.'+path.name+helper.BACKUP)
            self.assertEqual(backup.read_text(), NETWORK)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            path.write_text(NETWORK)
            tool.side_effect = [RequestError('synthetic'), None, None]
            with self.assertRaisesRegex(RequestError, 'original file'):
                helper._save(doc, proposed, True)
            self.assertEqual(path.read_text(), NETWORK)
            self.assertEqual(tool.call_count, 3)

    def test_parallel_saves_and_external_edits_are_rejected(self):
        import fcntl
        path = self.assign('etc/systemd/network/20-single.network', NETWORK)
        doc = self.read(files.NETWORKD)
        proposed = replace(doc.profile, families=(manual(), None))
        lock = os.open(path.parent, os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(RequestError, 'in progress'):
                helper._save(doc, proposed, False)
        finally:
            os.close(lock)
        original = helper._replace
        def concurrent(target, content, *meta):
            original(target, content, *meta)
            if target.name.endswith(helper.BACKUP):
                path.write_text(NETWORK+'# concurrent edit\n')
        with patch.object(helper, '_replace', side_effect=concurrent):
            with self.assertRaisesRegex(RequestError, 'unconfirmed'):
                helper._save(doc, proposed, False)
        self.assertTrue(path.read_text().endswith('# concurrent edit\n'))

    def test_pinned_helper_fixed_inputs_and_separate_protected_read(self):
        import fcntl
        values = [list(manual().values()), None]
        with access._sealed({'action':'read'}) as stream:
            self.assertEqual(fcntl.fcntl(stream, fcntl.F_GET_SEALS), helper.SEALS)
            with ZipFile(stream) as archive:
                self.assertEqual(json.loads(archive.read('request.json')), {'action':'read'})
                self.assertNotIn('linkwatch/app.py', archive.namelist())
        with patch.object(access, '_request') as call:
            self.assertIsInstance(access.load('Netplan', 'eth0', 2, Event()), access.Protected)
            call.assert_not_called()
        self.assertEqual(helper.decode(values), (manual(), None))
        values[0][0] = 'unexpected'
        with self.assertRaises(RequestError):
            helper.decode(values)
        with patch.object(access, 'PROFILE_SHA256', 'bad'), self.assertRaises(RequestError):
            access._sealed({})

    def test_ifupdown_multicall_preserves_the_requested_operation(self):
        for name in ('ifquery', 'ifdown', 'ifup'):
            actual = helper.installed(name)
            if actual:
                self.assertEqual(Path(actual).name, name)
        with (patch.object(helper, 'installed', return_value='/usr/sbin/ifup'),
              patch.object(helper, 'run_system') as run):
            for name in ('ifquery', 'ifdown'):
                with self.assertRaises(RequestError):
                    helper._run(name, 'eth0')
            run.assert_not_called()
