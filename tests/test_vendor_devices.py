"""Driver diversity fixtures. These are simulated devices, not model certifications."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from linkwatch.core import Settings, changes, counter_delta, snapshot
from linkwatch.discovery import bind_adapter, identify, parse_wireless_rate, traffic_delta
from linkwatch.hardware import Hardware, collect, hardware_changes, parse_stats


class VendorDeviceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.net = self.base / 'net'
        self.udev = self.base / 'udev'
        self.udev.mkdir()
        self.iface = self.net / 'adapter0'
        self.iface.mkdir(parents=True)
        (self.iface / 'ifindex').write_text('8')
        (self.iface / 'carrier').write_text('1')
        (self.iface / 'type').write_text('1')
        ids = patch('linkwatch.discovery.database_names', return_value=('', ''))
        self.ids = ids.start()
        self.addCleanup(ids.stop)

    def attach(self, device, driver):
        device.mkdir(parents=True, exist_ok=True)
        path = self.base / 'drivers' / driver
        path.mkdir(parents=True, exist_ok=True)
        (device / 'driver').unlink(missing_ok=True)
        (device / 'driver').symlink_to(path)
        (self.iface / 'device').unlink(missing_ok=True)
        (self.iface / 'device').symlink_to(device)

    def usb(self, driver, vendor='Chipset', model='Wireless Adapter'):
        usb = self.base / 'usb2' / '2-1' / '2-1.4'
        self.attach(usb / '2-1.4:1.0', driver)
        for key, value in dict(busnum='2', devnum='4', idVendor='f0a1', idProduct='dead',
                               serial='hidden-serial', speed='5000', product=model,
                               manufacturer=vendor).items():
            (usb / key).write_text(value)
        return usb

    def adapter(self):
        return identify('adapter0', self.net, self.udev)

    def test_pci_and_usb_driver_fallback_with_sparse_sysfs(self):
        pci = self.base / '0000:01:00.0'
        for brand, driver, wireless in (('Intel', 'iwlwifi', True), ('Intel', 'igc', False),
                                        ('MediaTek', 'mt7921e', True), ('Realtek', 'r8169', False)):
            with self.subTest(driver=driver):
                self.attach(pci, driver)
                (self.udev / '+pci:0000:01:00.0').write_text('E:ID_VENDOR_FROM_DATABASE=' + brand)
                dev = self.adapter()
                self.assertIn(brand, dev.friendly)
                self.assertIs(dev.wireless, wireless)
                self.assertIs(snapshot('adapter0', self.net).wireless, wireless)
        for driver in ('mt7921u', 'mt76x2u', 'rtw88_8822bu', 'rtl8xxxu', 'ath9k_htc'):
            with self.subTest(driver=driver):
                self.usb(driver)
                self.assertTrue(self.adapter().wireless)
                self.assertTrue(snapshot('adapter0', self.net).wireless)

    def test_generic_usb_descriptions_use_specific_local_names_and_preserve_profiles(self):
        for name, driver, generic, model in (
            ('TP-LINK', 'rtw88_8822bu', '802.11ac WLAN Adapter', 'TP-Link Archer'),
            ('D-Link', 'mt76x2u', 'Wireless Adapter', 'Wireless AC'),
            ('NETGEAR', 'mt7921u', '802.11ax WLAN Adapter', 'Wi-Fi 6E'),
            ('ASUS', 'rtl8xxxu', '802.11n NIC', 'USB Wireless N'),
        ):
            with self.subTest(name=name):
                self.usb(driver, 'Chipset', generic)
                props = self.udev / 'c189:131'
                props.unlink(missing_ok=True)
                first = self.adapter()
                settings = replace(bind_adapter(Settings(), first.name, {first.name:first}),
                                   aliases={first.identity:'Travel'}, expected_speed=300, auto_speed=False)
                props.write_text(f'E:ID_VENDOR_FROM_DATABASE={name}\nE:ID_MODEL_FROM_DATABASE={model}')
                dev = self.adapter()
                self.assertTrue(dev.physical and dev.wireless)
                self.assertEqual(dev.friendly, model if name == 'TP-LINK' else f'{name} {model}')
                self.assertEqual(first.identity, dev.identity)
                saved = bind_adapter(settings, dev.name, {dev.name:dev})
                self.assertEqual(dev.display(saved.aliases), 'adapter0 (Travel)')
                self.assertEqual((saved.expected_speed, saved.auto_speed), (300, False))

    def test_usb_ethernet_is_not_wifi_and_bus_speed_is_not_link_speed(self):
        for driver in ('r8152', 'rtl8152u', 'ax88179_178a', 'cdc_ether'):
            with self.subTest(driver=driver):
                self.usb(driver, 'TP-Link', 'USB 10/100/1000 LAN')
                self.ids.return_value = 'TP-Link', 'Ethernet model'
                self.assertFalse(self.adapter().wireless)
                self.assertEqual(self.adapter().friendly, 'TP-Link Ethernet model')
                with patch('linkwatch.hardware.run_read', return_value=('', 'Operation not supported')):
                    hw = collect('adapter0', root=self.net)
                self.assertEqual(hw.info, {'driver':driver, 'USB ID':'f0a1:dead', 'USB bus speed':'5000 Mb/s'})
                self.assertNotIn('hidden-serial', str(hw))
                self.assertFalse(hw.stats)
                self.assertIsNone(snapshot('adapter0', self.net).speed)
                (self.iface / 'speed').write_text('1000')
                self.assertEqual(snapshot('adapter0', self.net).speed, 1000)
                (self.iface / 'speed').unlink()

    def test_new_driver_with_kernel_or_udev_markers(self):
        self.usb('new_driver', 'Unknown', 'Device')
        self.assertFalse(self.adapter().wireless)
        for key in ('DEVTYPE=wlan', 'ID_NET_NAME_PATH=wlp3s0u4', 'ID_NET_NAME_MAC=wlx0123456789ab'):
            (self.udev / 'n8').write_text('E:' + key)
            self.assertTrue(self.adapter().wireless)
        (self.udev / 'n8').unlink()
        (self.iface / 'uevent').write_text('INTERFACE=adapter0\nDEVTYPE=wlan\nIFINDEX=8\n')
        self.assertTrue(self.adapter().wireless)
        self.assertTrue(snapshot('adapter0', self.net).wireless)
        with patch('linkwatch.hardware.run_read', return_value=('', 'Permission denied')) as run:
            hw = collect('adapter0', root=self.net)
        self.assertEqual([call.args[0][1] for call in run.call_args_list], ['-S', '-i'])
        self.assertEqual(hw.status['module'], 'Not applicable to Wi-Fi')
        self.assertEqual(hw.info['driver'], 'new_driver')
        self.assertEqual(hw.status['stats'], 'Permission denied')
        self.assertFalse(hw.stats)

    def test_driver_labels_use_last_separator_and_all_readings_are_unsigned(self):
        stats = parse_stats('NIC statistics:\n rx[0]/bytes: 12\nQueue 1: RX: 0\n signal: -90\n'
                            'tx_retries: 12\nrx_missed: 8\nrx_missed: 9\njunk: NaN\n'
                            'bad: 18446744073709551616\n valid: 18446744073709551615\n'
                            ' : 3\nbad: １２３\nlong: ' + '9' * 5000)
        self.assertEqual(stats, {'rx[0]/bytes':12, 'Queue 1: RX':0, 'tx_retries':12,
                                 'rx_missed':9, 'valid':2**64 - 1})
        old = Hardware('adapter0', stats=stats)
        self.assertEqual(hardware_changes(old, replace(old, stats={'tx_retries':25, 'rx_missed':13}), 'boot'), [])

    def test_index_reuse_does_not_mix_adapter_counters(self):
        first = snapshot('adapter0', self.net)
        self.assertEqual(first.ifindex, 8)
        first = replace(first, counters={'rx_bytes':100, 'tx_bytes':400, 'rx_errors':0})
        second = replace(first, wall=first.wall+1, mono=first.mono+1,
                         counters={'rx_bytes':500, 'tx_bytes':5000, 'rx_errors':7})
        self.assertEqual(counter_delta(first, second, 1), (400, 4600))
        new = replace(second, ifindex=9)
        self.assertIsNone(counter_delta(first, new, 1))
        self.assertEqual(traffic_delta(first, new), 0)
        self.assertEqual(changes(first, new, Settings(), 'boot'), [])

    def test_unplug_mid_sample_discards_mixed_readings(self):
        from linkwatch.core import number
        indices = iter([8, 9])
        def read(path, *args):
            return next(indices) if path.name == 'ifindex' else number(path, *args)
        with patch('linkwatch.core.number', side_effect=read):
            self.assertEqual(snapshot('adapter0', self.net).state, 'MISSING')

    def test_rate_units_and_unavailable_wireless_links(self):
        for raw, expected in [('1.2 GBit/s', 1200), ('54000 KBit/s', 54),
                              ('866.7 MBit/s HE-MCS 8', 867), ('0.0 MBit/s', None),
                              ('unknown', None), ('54.3.2 MBit/s', None)]:
            self.assertEqual(parse_wireless_rate(f'Connected to test\n\ttx bitrate: {raw}'), expected)
        self.assertIsNone(parse_wireless_rate('Not connected.\n\ttx bitrate: 54 MBit/s'))
