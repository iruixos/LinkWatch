from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from linkwatch.core import Settings, Snapshot, changes
from linkwatch.discovery import (Adapter, identify, discover, choose_interface, inventory_signature,
    bind_adapter, needs_review, learn_speed, parse_wireless_rate, default_routes, startup_selection, traffic_delta)

ETH = Adapter('enp6s0', 'ethernet-id', '10Gtek Intel 82599', True, False)
WIFI = Adapter('wlan0', 'wifi-id', 'integrated', True, True)
USB = Adapter('wlan1', 'usb-id', 'TP-LINK AXE4500', True, True)
VPN = Adapter('tun0', 'virtual:tun0', 'virtual interface', False, False)
DEVICES = {a.name:a for a in (ETH,WIFI,USB,VPN)}

def snap(name, state='UP', speed=1000, rx=100, tx=100, mono=100, wireless=False):
    return Snapshot(name, state, speed, counters={'rx_bytes':rx, 'tx_bytes':tx}, mono=mono, wall=mono, wireless=wireless)

class DiscoveryTests(unittest.TestCase):
    def test_traffic_choice_excludes_virtual(self):
        before = {n:snap(n) for n in DEVICES}
        after = {n:snap(n, rx=1000 if n=='wlan1' else 101, mono=102) for n in DEVICES}
        after['tun0'] = snap('tun0', rx=100000000, mono=102)
        self.assertEqual(choose_interface(DEVICES,before,after,'enp6s0',{'enp6s0'}),'wlan1')
        after['wlan1'] = snap('wlan1','DOWN',speed=None,mono=102)
        self.assertEqual(choose_interface(DEVICES,before,after,'enp6s0',{'enp6s0'}),'enp6s0')

    def test_idle_route_and_pin_fallback(self):
        before = {n:snap(n) for n in DEVICES}
        after = {n:snap(n,mono=102) for n in DEVICES}
        self.assertEqual(choose_interface(DEVICES,before,after,'enp6s0',{'wlan0'}),'wlan0')
        self.assertEqual(choose_interface(DEVICES,before,after,'enp6s0',set()),'enp6s0')
        down = {n:snap(n,'DOWN',speed=None,mono=102) for n in DEVICES}
        self.assertEqual(choose_interface(DEVICES,before,down,'enp6s0',set()),'enp6s0')
        self.assertEqual(traffic_delta(snap('enp6s0',rx=1000),snap('enp6s0',rx=1,mono=102)),0)
        with patch('linkwatch.discovery.discover',return_value=DEVICES),patch('linkwatch.discovery.snapshot',return_value=snap('enp6s0',speed=10000)),patch('linkwatch.discovery.time.sleep') as wait:
            settings,_=startup_selection(Settings(auto_select=False,expected_speed=0))
            self.assertEqual(settings.interface,'enp6s0');wait.assert_not_called()

    def test_auto_speed_never_lowers_after_fault_and_profiles(self):
        s=bind_adapter(Settings(expected_speed=0),'enp6s0',DEVICES,snap('enp6s0',speed=10000))
        self.assertEqual(s.expected_speed,10000)
        self.assertEqual(learn_speed(s,snap('enp6s0',speed=1000)).expected_speed,10000)
        self.assertEqual(learn_speed(s,snap('enp6s0','DOWN',speed=None)).expected_speed,10000)
        w=bind_adapter(s,'wlan0',DEVICES,snap('wlan0',speed=866,wireless=True))
        self.assertEqual(w.expected_speed,866)
        self.assertEqual(bind_adapter(w,'enp6s0',DEVICES,snap('enp6s0',speed=1000)).expected_speed,10000)
        manual=replace(s,auto_speed=False,expected_speed=0)
        self.assertEqual(learn_speed(manual,snap('enp6s0',speed=10000)).expected_speed,0)
        pending=bind_adapter(Settings(expected_speed=0),'wlan1',DEVICES,snap('wlan1','DOWN',speed=None))
        self.assertEqual(pending.expected_speed,0)
        self.assertEqual(learn_speed(pending,snap('wlan1',speed=1201,wireless=True)).expected_speed,1201)

    def test_review_and_same_name_replacement(self):
        s=bind_adapter(Settings(expected_speed=0),'enp6s0',DEVICES,snap('enp6s0',speed=10000))
        self.assertTrue(needs_review(s,DEVICES))
        confirmed=replace(s,reviewed_inventory=inventory_signature(DEVICES),reviewed_adapter=s.adapter_id)
        self.assertFalse(needs_review(confirmed,DEVICES))
        self.assertFalse(needs_review(confirmed,{k:v for k,v in DEVICES.items() if k!='tun0'}))
        self.assertTrue(needs_review(confirmed,{k:v for k,v in DEVICES.items() if k!='wlan1'}))
        swapped={**DEVICES,'enp6s0':replace(ETH,identity='new-nic')}
        new=bind_adapter(confirmed,'enp6s0',swapped,snap('enp6s0',speed=2500))
        self.assertEqual(new.expected_speed,2500);self.assertTrue(needs_review(new,swapped))
        self.assertEqual(bind_adapter(new,'enp6s0',DEVICES,snap('enp6s0',speed=1000)).expected_speed,10000)

    def test_legacy_migration_and_alias_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'settings.json';p.write_text('{"interface":"enp6s0","expected_speed":10000,"theme":"Coral"}')
            old=Settings.load(p)
            self.assertTrue(old.legacy_speed);self.assertFalse(old.auto_speed)
            s=bind_adapter(old,'enp6s0',DEVICES,snap('enp6s0',speed=1000))
            self.assertEqual(s.expected_speed,10000);self.assertTrue(needs_review(s,DEVICES))
            s=bind_adapter(s,'wlan0',DEVICES,snap('wlan0',speed=600));s=replace(s,aliases={WIFI.identity:'Legion Wi-Fi'})
            s.save(p);self.assertEqual(Settings.load(p),s)
            self.assertEqual(WIFI.display(s.aliases),'wlan0 (Legion Wi-Fi)')

    def test_realistic_fake_sysfs_usb_and_integrated(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);net=root/'net';udev=root/'udev';net.mkdir();udev.mkdir()
            pci=root/'0000:05:00.0';pci.mkdir()
            usb=root/'1-3';usb.mkdir();usbif=usb/'1-3:1.0';usbif.mkdir()
            for k,v in {'idVendor':'2357','idProduct':'0123','manufacturer':'TP-LINK','product':'AXE4500','serial':'example'}.items(): (usb/k).write_text(v)
            for name,device,index in [('wlan0',pci,5),('wlan1',usbif,6)]:
                path=net/name;path.mkdir();(path/'wireless').mkdir();(path/'device').symlink_to(device);(path/'ifindex').write_text(str(index))
            (udev/'n5').write_text('E:ID_NET_NAME_ONBOARD=wlo1\n')
            adapters=discover(net,udev)
            self.assertTrue(adapters['wlan0'].wireless);self.assertIn('integrated',adapters['wlan0'].friendly)
            self.assertEqual(adapters['wlan1'].display(),'wlan1 (TP-LINK AXE4500)')
            (net/'wlan1'/'address').write_text('02:00:00:00:00:01')
            self.assertEqual(identify('wlan1',net,udev).identity,adapters['wlan1'].identity)
            (usb/'serial').write_text('different')
            self.assertNotEqual(identify('wlan1',net,udev).identity,adapters['wlan1'].identity)

    def test_wireless_rates_and_warning_policy(self):
        self.assertEqual(parse_wireless_rate('Connected to example (on wlan0)\n\ttx bitrate: 866.7 MBit/s MCS 9'),867)
        self.assertIsNone(parse_wireless_rate('Not connected.'))
        self.assertIsNone(parse_wireless_rate('Connected to example\n tx bitrate: unknown'))
        old=snap('wlan0',speed=867,wireless=True);new=replace(old,speed=433)
        settings=Settings(interface='wlan0',expected_speed=867,auto_speed=True)
        self.assertEqual(changes(old,new,settings,'boot'),[])
        manual=replace(settings,auto_speed=False,expected_speed=500)
        self.assertEqual([e.kind for e in changes(old,new,manual,'boot')],['speed_low'])
        self.assertEqual(changes(new,replace(new,speed=300),manual,'boot'),[])

    def test_route_parser(self):
        with tempfile.TemporaryDirectory() as td:
            a=Path(td)/'v4';b=Path(td)/'v6'
            a.write_text('Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\nwlan0 00000000 01020304 0003 0 0 600 00000000 0 0 0\n')
            b.write_text('0'*32+' 00 '+'0'*32+' 00 '+'0'*32+' 00000000 00000000 00000000 00000001 enp6s0\n')
            self.assertEqual(default_routes(a,b),{'wlan0','enp6s0'})
