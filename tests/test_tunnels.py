"""Synthetic tunnel evidence. Never require a running client, root or a key."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from linkwatch.core import Store
from linkwatch.discovery import Adapter
from linkwatch.networkinfo import LinkInfo
from linkwatch.tunnels import (Profile, Timeline, active_profiles, collect_network,
                               identify_tunnel, latest_handshake)

UUID = '01234567-89ab-cdef-0123-456789abcdef'
PATH = '/org/freedesktop/NetworkManager/ActiveConnection/99'


def link(name='tun0', kind='tun', state='UP', index=2):
    return LinkInfo(name, index, kind, state)


class Identification(unittest.TestCase):
    def test_provider_evidence_is_a_hint(self):
        cases = (
            ('gpd0', 'tun', 'GlobalProtect', 'TUN'),
            ('fortisslvpn0', 'tun', 'FortiClient', 'TUN'),
            ('expressvpn', 'tun', 'ExpressVPN', 'TUN'),
            ('lightway0', 'tun', 'ExpressVPN', 'Lightway'),
            ('wgpia0', 'wireguard', 'Private Internet Access', 'WireGuard'),
            ('nordlynx', 'wireguard', 'NordVPN', 'WireGuard'),
            ('proton0', 'tun', 'Proton VPN', 'TUN'),
            ('mullvad', 'wireguard', 'Mullvad', 'WireGuard'),
            ('tailscale0', 'tun', 'Tailscale', 'TUN'),
            ('zt01234567', 'tap', 'ZeroTier', 'TAP'),
            ('office', 'wireguard', '', 'WireGuard'),
            ('private', 'ovpn-dco-v2', '', 'OpenVPN'),
            ('ipsec0', 'xfrm', '', 'IPsec / XFRM'),
        )
        for name, kind, provider, protocol in cases:
            with self.subTest(name=name):
                item = identify_tunnel(link(name, kind))
                self.assertTrue(item.vpn)
                self.assertEqual(item.provider, provider)
                self.assertEqual(item.protocol, protocol)
                self.assertEqual(item.state, 'Interface up')
                self.assertIn('unverified', item.reason)
                if provider:
                    self.assertIn('provider hint', item.evidence)

    def test_ambiguous_tun_and_explicit_overrides(self):
        for device in (link(), link('tap1', 'tap'), link('vpn0', '')):
            tunnel = identify_tunnel(device)
            self.assertFalse(tunnel.vpn)
            self.assertIn('unconfirmed', tunnel.evidence)
            self.assertTrue(identify_tunnel(device, mode='vpn').vpn)
        self.assertIsNone(identify_tunnel(link('wg0', 'wireguard'), mode='ignore'))
        self.assertIsNone(identify_tunnel(link('private0', '')))
        self.assertTrue(identify_tunnel(link('private0', ''), mode='vpn').vpn)

    def test_containers_and_leak_protection_are_not_automatic_vpns(self):
        for name, kind in [('wg1', 'veth'), ('nordvpn', 'bridge'), ('proton0', 'dummy'),
                           ('vpn-killswitch', 'tun'), ('ipv6leak', 'tap'), ('pia0', 'vlan')]:
            self.assertIsNone(identify_tunnel(link(name, kind)))

    def test_wireguard_recency_idle_never_means_disconnected(self):
        device = link('office', 'wireguard')
        for timestamp, state, label in [(None, 'Interface up', 'Unavailable'),
                (0, 'Interface up', 'None seen'), (99998, 'Connected', '2s ago'),
                (99820, 'Connected', '3m ago'), (99819, 'Interface up', '3m ago'),
                (82700, 'Interface up', '4h ago'), (10, 'Interface up', '1d ago'),
                (100001, 'Interface up', 'Check clock')]:
            result = identify_tunnel(device, Profile(stage='configured'), handshake=timestamp, now=100000)
            self.assertEqual((result.state, result.handshake_text(100000)), (state, label))
        device.state = 'DOWN'
        self.assertEqual(identify_tunnel(device, handshake=99, now=100).state, 'Disconnected')

    def test_handshakes_are_reduced_to_one_timestamp(self):
        reader = Mock(return_value='peer-a\t399\npeer-b\t400\npeer-c\t0\n')
        self.assertEqual(latest_handshake('office', reader), 400)
        reader.assert_called_once_with('wg', 'show', 'office', 'latest-handshakes')
        for token in ('all', 'interfaces', '-h', '../../key', 'too long', ''):
            self.assertIsNone(latest_handshake(token, reader))
        self.assertEqual(reader.call_count, 1)
        for data in (None, 'invalid', 'peer -1', 'peer 9\nkey 10 extra', 'peer 9999999999999'):
            self.assertIsNone(latest_handshake('office', lambda *args: data))

    def test_only_checked_wireguard_is_queried_and_physical_is_excluded(self):
        devices = {n: Adapter(n, n, '', n == 'eth0', False) for n in ('eth0', 'wg0', 'wg1', 'wg2')}
        links = {n: link(n, 'wireguard') for n in devices}
        reader = Mock(side_effect=['', 'opaque\t111'])
        with patch('linkwatch.tunnels.link_details', return_value=links), \
                patch('linkwatch.tunnels.system_resolvers', return_value=()):
            report = collect_network(devices, ['eth0', 'wg0', 'wg2'], {'wg2':'ignore'}, True, reader)
        self.assertEqual(set(report.tunnels), {'wg0', 'wg1'})
        self.assertEqual(set(report.links), {'eth0', 'wg0', 'wg2'})
        self.assertEqual(reader.call_count, 2)
        self.assertNotIn('opaque', repr(report))
        self.assertNotIn('wg1', str(reader.call_args_list))

    def test_managed_vpn_maps_to_unique_address_not_parent_wifi(self):
        for code, stage, state in [(1, 'starting', 'Connecting'), (4, 'starting', 'Connecting'),
                                   (5, 'active', 'Connected'), (6, 'down', 'Disconnected'),
                                   (7, 'down', 'Disconnected')]:
            with self.subTest(code=code):
                devices = {'tun0':link(), 'tun1':link('tun1', index=3)}
                devices['tun0'].add_address('192.0.2.2/24')
                profile = f'{UUID}:vpn:wlan0:activated:Proton VPN\\: private label'
                generic = f'{UUID}:tun:tun0:activated:generic'
                detail = (f'GENERAL.DBUS-PATH:{PATH}\nGENERAL.IP-IFACE:wlan0\n'
                          'IP4.ADDRESS[1]:192.0.2.2/24\nvpn.service-type:org.freedesktop.NetworkManager.openvpn')
                for listing in [profile + '\n' + generic, generic + '\n' + profile]:
                    reader = Mock(side_effect=[listing, detail, f'u {code}\n'])
                    result = active_profiles(devices, reader)
                    self.assertTrue(result.complete)
                    self.assertEqual(result, {'tun0':Profile('Proton VPN', 'OpenVPN', stage, True)})
                    self.assertEqual(identify_tunnel(devices['tun0'], result['tun0']).state, state)
                    self.assertNotIn('private label', repr(result))
                    self.assertNotIn('secrets', str(reader.call_args_list))
                    self.assertEqual(reader.call_args.args[-1], 'VpnState')

    def test_nm_unavailable_unresolvable_and_ambiguous(self):
        links = {'tun0':link(), 'tun1':link('tun1', index=3)}
        for info in links.values():
            info.add_address('192.0.2.2/24')
        profile = f'{UUID}:vpn:wlan0:activated:Private'
        self.assertIsNone(active_profiles(links, Mock(return_value=None)))
        for listed, detail in [('bad', ''), (profile, None), (profile, 'IP4.ADDRESS:192.0.2.2/24'),
                               ('--bad:vpn:tun1:activated:Invalid', '')]:
            profiles = active_profiles(links, Mock(side_effect=[listed, detail]))
            self.assertFalse(profiles)
            self.assertFalse(profiles.complete)
        self.assertTrue(active_profiles(links, Mock(return_value='')).complete)

    def test_nm_wireguard_configuration_not_connection_confirmation(self):
        info = link('work', 'wireguard')
        listing = f'{UUID}:wireguard:work:activated:NordVPN personal profile'
        profiles = active_profiles({'work':info}, Mock(return_value=listing))
        item = identify_tunnel(info, profiles['work'])
        self.assertEqual((item.provider, item.state), ('NordVPN', 'Interface up'))
        self.assertNotIn('personal', repr(item))


class History(unittest.TestCase):
    def setUp(self):
        self.timeline = Timeline('boot')
        self.connected = identify_tunnel(link(), Profile('FortiClient', 'OpenConnect', 'active', True))

    def observe(self, state, t, physical=None, wall=None):
        return self.timeline.observe(replace(self.connected, state=state, reason='Evidence'),
                                     physical or {}, t if wall is None else wall, t)

    def test_first_sample_quiet_and_no_repeated_down(self):
        self.assertIsNone(self.observe('Connected', 1)[1])
        event = self.observe('Disconnected', 2, {'eth0':'UP'})[1]
        self.assertEqual(event.kind, 'vpn_disconnected')
        self.assertIn('were up', event.message)
        self.assertIsNone(self.observe('Disconnected', 3)[1])
        self.assertIn('interruption', self.observe('Connected', 4)[1].message)

    def test_weak_evidence_does_not_restore_or_split_a_confirmed_session(self):
        self.observe('Connected', 0)
        self.observe('Disconnected', 1)
        for state in ('Unknown', 'Interface up'):
            self.assertIsNone(self.observe(state, 2)[1])
        self.assertIn('4.0 s', self.observe('Connected', 5)[1].message)
        self.assertIsNone(self.observe('Interface up', 11)[1])
        self.assertIsNone(self.observe('Connected', 12)[1])

    def test_reconnect_physical_context_and_clock_discontinuity(self):
        self.observe('Connected', 1)
        self.timeline.note_drop('eth0', 4)
        tunnel, event = self.observe('Connecting', 5, {'eth0':'MISSING'})
        self.assertEqual((tunnel.state, event.kind), ('Reconnecting', 'vpn_reconnecting'))
        self.assertIn('within 10s on eth0', event.message)
        self.assertIsNone(self.observe('Connecting', 6)[1])
        restored = self.observe('Connected', 7, wall=700)[1]
        self.assertEqual(restored.kind, 'vpn_restored')
        self.assertIn('Duration unknown', restored.message)
        self.assertNotIn('within 10s', self.observe('Disconnected', 25, {'eth0':'UP'})[1].message)

    def test_disconnected_start_unconfirmed_return_and_mode_reset(self):
        self.assertIsNone(self.observe('Disconnected', 0)[1])
        self.assertEqual(self.observe('Connected', 1)[1].kind, 'vpn_connected')
        self.timeline.keep(set())
        self.assertIsNone(self.observe('Interface up', 2)[1])
        self.assertEqual(self.observe('Disconnected', 3)[1].kind, 'tunnel_down')
        self.assertEqual(self.observe('Interface up', 4)[1].kind, 'tunnel_up')

    def test_plugin_removed_while_tun_stays_up_requires_definitive_samples(self):
        old = self.connected
        self.timeline.observe(old, {}, 1, 1)
        device = identify_tunnel(link())
        for i, plugin_list in enumerate([None, frozenset(), None, frozenset()], 2):
            old = self.timeline.reconcile('tun0', old, device, plugin_list)
            self.assertEqual(old.state, 'Unknown')
            self.assertIsNone(self.timeline.observe(old, {}, i, i)[1])
        down = self.timeline.reconcile('tun0', old, device, frozenset())
        self.assertEqual(self.timeline.observe(down, {}, 6, 6)[1].kind, 'vpn_disconnected')
        self.assertEqual(self.timeline.reconcile('tun0', down, self.connected, {'tun0'}), self.connected)

    def test_combined_history_excludes_unchecked_and_keeps_kernel_stats_separate(self):
        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'test.db')
            try:
                self.observe('Connected', 1)
                down = self.observe('Disconnected', 2)[1]
                for dev in ('tun0', 'vpn1', 'wg2'):
                    store.add(replace(down, adapter=dev))
                rows = store.query(('tun0', 'wg2'), 'boot', source='vpn')
                self.assertEqual({row['adapter'] for row in rows}, {'tun0', 'wg2'})
                self.assertEqual(store.stats('tun0', 'boot').losses, 0)
                self.assertEqual(store.outages('tun0', 'boot'), [])
            finally:
                store.close()
