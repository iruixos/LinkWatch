"""Synthetic per-radio cache and service replies. Never access an actual radio."""
from __future__ import annotations

from dataclasses import replace
import struct
from threading import Event
import unittest
from unittest.mock import Mock, patch

from linkwatch import wireless as w
from linkwatch import wifi_signal as signal
from linkwatch.wifi import Point, PSK, WifiError
from linkwatch.wifi_access import Choice, Network
from linkwatch.systemtools import RequestError, session_time

D = '/net/connman/iwd/0/4'
NETWORK = D + '/54657374_psk'
KNOWN = '/net/connman/iwd/54657374_psk'
CONN = '/net/connman/service/wifi_020000000001_54657374_managed_psk'


def props(**kwargs):
    return {key:{'data':value} for key, value in kwargs.items()}


def station(active=False, auto=False):
    return {D: {w.IW_DEV:props(Name='wl0', Powered=True),
                w.STATION:props(State='connected' if active else 'disconnected',
                                ConnectedNetwork=NETWORK if active else '')},
            NETWORK:{w.NETWORK:props(Name='Test', Device=D, Type='psk', KnownNetwork=KNOWN, Connected=active)},
            KNOWN:{w.KNOWN:props(AutoConnect=auto)}}


def services(active=False, auto=False):
    return {CONN:props(Type='wifi', Ethernet=props(Interface='wl0'), Security=['psk'], Name='Test',
                       State='ready' if active else 'idle', AutoConnect=auto, Favorite=True)}


class AlternateWiFi(unittest.TestCase):
    def setUp(self):
        self.a = Point('wl0/a', b'Test', '02:00:00:00:00:01', None, 2412, session_time(),
                       1, 0, PSK, dbm=-48)
        self.b = replace(self.a, path='wl0/b', bssid='02:00:00:00:00:02', dbm=-57)
        self.client = w.Wireless(Event())
        self.client.bus = Mock()
        self.client.bus.names.return_value = {w.IWD}
        self.client.bus.iwd.return_value = station()
        self.client.bus.services.return_value = services()
        self.devices = self.enter_patch(w, 'wireless_names', return_value={'wl0'})
        self.enter_patch(w, 'if_nametoindex', return_value=4)
        self.primary = self.enter_patch(Network, 'read', return_value=())
        self.cache = self.enter_patch(w, 'inventory', return_value=((self.a, self.b), '', 0))
        self.enter_patch(self.client.cancel, 'wait', return_value=False)

    def enter_patch(self, *args, **kw):
        handle = patch.object(*args, **kw)
        self.addCleanup(handle.stop)
        return handle.start()

    def test_does_not_bypass_managed_device_or_denied_request(self):
        radio, = self.client.read()
        self.assertEqual(radio.manager, 'iwd')
        self.primary.return_value = (replace(radio, manager='NetworkManager'),)
        self.client.bus.reset_mock()
        self.assertEqual(self.client.read(), self.primary.return_value)
        self.client.bus.names.assert_not_called()
        self.primary.side_effect = WifiError(w.DENIED)
        with self.assertRaises(WifiError):
            self.client.read()
        self.client.bus.names.assert_not_called()
        self.primary.side_effect = RequestError('temporarily unavailable')
        self.client.bus.names.return_value = {w.NM, w.IWD}
        with self.assertRaises(RequestError):
            self.client.read()
        self.client.bus.iwd.assert_not_called()

    def test_iwd_explicit_scan_and_other_bssid_report(self):
        radio, = self.client.read()
        self.client.bus.call.assert_not_called()
        self.cache.side_effect = [((self.a,), '', 0), ((replace(self.a, seen=self.a.seen+1),), '', 0)]
        self.assertGreater(self.client.scan(radio)[0].scanned, radio.scanned)
        self.client.bus.call.assert_called_once_with(w.IWD, D, w.STATION, 'Scan', write=True)
        self.cache.side_effect = None
        t = self.client.target(radio, self.a)
        self.client.bus.iwd.side_effect = [station(), station(True)]
        self.cache.side_effect = [((self.a,self.b), '', 0), ((self.a,self.b), self.b.path, 0)]
        result = self.client.apply(Choice('Connect', t, t.profiles[0]))
        self.assertIn('different BSSID', result)
        self.assertIn(self.b.bssid, result)
        self.client.bus.call.assert_called_with(w.IWD, NETWORK, w.NETWORK, 'Connect', write=True, timeout=90)

    def test_networkmanager_and_iwd_can_manage_different_interfaces(self):
        from linkwatch.wifi import DEVICE, radios
        from test_wifi import D as native, objects
        obj = objects()
        obj[native][DEVICE]['Interface']['data'] = 'wl0'
        obj[native][DEVICE]['Managed']['data'] = False
        free, = radios(obj)
        wired_elsewhere = replace(free,name='wl1',path=native+'1',unmanaged=False,unavailable='')
        # A wording change or a localized message must not select the manager.
        self.primary.return_value = (replace(free,unavailable='Other manager'),wired_elsewhere)
        self.devices.return_value = {'wl0','wl1','wl2'}
        self.client.bus.names.return_value = {w.NM,w.IWD}
        self.assertEqual({r.name:r.manager for r in self.client.read()}, {'wl0':'iwd','wl1':'NetworkManager'})
        self.client.bus.names.return_value = {w.NM}
        self.assertEqual(self.client.read()[0].manager, 'Read-only')
        self.assertTrue(self.client.read()[0].unavailable)
        self.client.bus.call.assert_not_called()

    def test_iwd_newly_saved_profile_stops_a_connection_review(self):
        initial = station()
        del initial[NETWORK][w.NETWORK]['KnownNetwork']
        self.client.bus.iwd.side_effect = [initial,initial,station()]
        radio, = self.client.read()
        t = self.client.target(radio,self.a)
        self.assertFalse(t.profiles)
        with self.assertRaises(WifiError):
            self.client.apply(Choice('Connect',t))
        self.client.bus.call.assert_not_called()

    def test_initial_connman_scan_before_services_and_wired_only_manager(self):
        self.client.bus.names.return_value = {w.CONNMAN}
        wired = {'wired':props(Type='ethernet',Ethernet=props(Interface='eth0'))}
        self.client.bus.services.side_effect = [wired,{'/net/connman/technology/wifi':props(Powered=True)},wired,{}]
        radio, = self.client.read()
        self.assertEqual(radio.manager,'ConnMan')
        self.assertFalse(radio.unavailable)
        self.enter_patch(w.Path, 'is_socket',return_value=True)
        self.enter_patch(self.client,'_supplicant',return_value='wpa_state=DISCONNECTED')
        second, = self.client.read()
        self.assertEqual(second.manager,'wpa_supplicant')
        self.client.bus.call.assert_not_called()

    def test_iwd_changed_service_and_security_block_submission(self):
        radio, = self.client.read()
        t = self.client.target(radio, self.a)
        self.client.bus.iwd.return_value = station(auto=True)
        with self.assertRaises(WifiError):
            self.client.apply(Choice('Forget', t, t.profiles[0]))
        self.cache.return_value = ((replace(self.a, rsn=0),), '', 0)
        with self.assertRaises(WifiError):
            self.client.apply(Choice('Connect', t, t.profiles[0]))
        self.client.bus.call.assert_not_called()

    def test_iwd_and_connman_edit_autoconnect_and_verify(self):
        for name, service, config in ((w.IWD, self.client.bus.iwd, station),
                                      (w.CONNMAN, self.client.bus.services, services)):
            self.client.bus.names.return_value = {name}
            service.side_effect = [config(), config(), config(), config(auto=True)]
            radio, = self.client.read()
            t = self.client.target(radio, self.a)
            p, = t.profiles
            self.assertIn('verified', self.client.apply(Choice('Edit', t, p, replace(p.config, auto=True))))
            args = self.client.bus.call.call_args.args
            self.assertEqual(args[0], name)
            self.assertIn('AutoConnect', args)
            self.assertEqual(args[-1], 'true')

    def test_connman_follows_radio_and_refuses_scan_of_multiple_devices(self):
        self.client.bus.names.return_value = {w.CONNMAN}
        self.client.bus.services.return_value = services(True)
        self.cache.return_value = ((self.a,), self.a.path, 0)
        radio, = self.client.read()
        self.assertEqual(radio.manager, 'ConnMan')
        t = self.client.target(radio, self.a)
        with self.assertRaises(WifiError):
            Choice('Forget', t, t.profiles[0]).validate(session_time())
        self.devices.return_value = {'wl0','wl1'}
        with self.assertRaises(WifiError):
            self.client.scan(radio)
        self.client.bus.call.assert_not_called()

    def test_supplicant_known_profiles_only_and_no_secrets_or_disk_rewrite(self):
        self.client.bus.names.return_value = set()
        self.enter_patch(w.Path, 'is_socket', return_value=True)
        priority = '0'
        def answer(name, method, *args):
            nonlocal priority
            if method == 'status':
                return 'wpa_state=DISCONNECTED'
            if method == 'list_networks':
                return 'network id / ssid / bssid / flags\n7\tTe\\x73t\tany\t[DISABLED]'
            if method == 'get_network':
                return {'key_mgmt':'WPA-PSK', 'priority':priority}[args[1]]
            if method == 'set_network':
                self.assertEqual(args, ('7', 'priority', '4'))
                priority = '4'
                return 'OK'
            self.fail('Unrequested operation')
        self.enter_patch(self.client, '_supplicant', side_effect=answer)
        radio, = self.client.read()
        self.assertEqual(radio.manager, w.SUPPLICANT)
        t = self.client.target(radio, self.a)
        with self.assertRaises(WifiError):
            Choice('Connect', t).validate(session_time())
        p, = t.profiles
        self.assertIn('running session', self.client.apply(Choice('Edit', t, p, replace(p.config, priority=4))))

    def test_individual_bss_observations_include_measured_power_and_security(self):
        rsn = bytes.fromhex('0100000fac040100000fac040100000fac02')
        ies = b'\x00\x04Test' + bytes([48,len(rsn)]) + rsn
        bss = {5:struct.pack('=H', 17), 6:ies, 9:struct.pack('=I', 1)}
        raw = [(bss,self.a.bssid,2412,self.a.seen,-48), ({**bss,6:b'\x00\x09x'},self.b.bssid,2412,self.b.seen,-57)]
        with patch.object(signal, '_results', return_value=raw):
            rows, active, skipped = signal.inventory('wl0', Event())
        self.assertEqual(len(rows), 1)
        self.assertEqual((active, skipped), (rows[0].path, 1))
        self.assertEqual(rows[0].ssid, b'Test')
        self.assertEqual(rows[0].security, 'WPA2')
        self.assertIsNone(rows[0].signal)
        self.assertEqual(rows[0].strength('percent'), '-48 dBm')
