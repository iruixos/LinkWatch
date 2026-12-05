import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace

from linkwatch.core import (Settings, Snapshot, Event, Store, snapshot, journal_event,
                            outage_stats, changes, rates, export_csv, valid_iface, list_adapters)

BOOT = 'a' * 32
IFACE = 'enp6s0'
PCI = '0000:06:00.0'


def record(message, ts, seq, mono=None, boot=BOOT):
    return {'MESSAGE': message, '__REALTIME_TIMESTAMP': str(int(ts * 1e6)),
            '__MONOTONIC_TIMESTAMP': str(int((ts if mono is None else mono) * 1e6)),
            '__CURSOR': 'cursor-' + str(seq), '_BOOT_ID': boot}


def event(kind, ts, seq, boot=BOOT, source='kernel', mono=None):
    return Event(IFACE, boot, ts, source, 'critical' if kind == 'link_down' else 'info',
                 kind, kind, f'{boot}-{seq}' if source == 'kernel' else None, ts if mono is None else mono)


class JournalTests(unittest.TestCase):
    def test_user_exact_messages(self):
        for message, kind in [('NIC Link is Down', 'link_down'),
                              ('NIC Link is Up 10 Gbps, Flow Control: RX/TX', 'link_up')]:
            e = journal_event(record(f'ixgbe {PCI} {IFACE}: {message}', 100, 1), IFACE, PCI, BOOT)
            self.assertEqual(e.kind, kind)
            self.assertEqual(e.source, 'kernel')
            self.assertEqual(e.timestamp, 100)

    def test_other_device_and_protocol(self):
        for message in ['ixgbe 0000:07:00.0 enp7s0: NIC Link is Down',
                        'ixgbe 0000:07:00.0 enp6s01: NIC Link is Down',
                        'IPv6: ADDRCONF(NETDEV_CHANGE): enp6s0: link becomes ready']:
            self.assertIsNone(journal_event(record(message, 100, 1), IFACE, PCI, BOOT))

    def test_pci_error_and_driver_reset(self):
        for message, kind in [(f'pcieport {PCI}: AER: Corrected error received', 'driver_error'),
                              (f'ixgbe {PCI}: Resetting adapter', 'driver_reset')]:
            self.assertEqual(journal_event(record(message, 100, 1), IFACE, PCI, BOOT).kind, kind)

    def test_malformed(self):
        self.assertIsNone(journal_event({'MESSAGE': 'enp6s0: link down'}, IFACE, PCI, BOOT))
        self.assertIsNone(journal_event({'MESSAGE': None}, IFACE, PCI, BOOT))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'history.sqlite3'
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_exact_user_outages_replay_persistence(self):
        # 19:49:15→19:49:20 and 23:47:51→23:47:54: 5 + 3 seconds.
        times = [19*3600+49*60+15, 19*3600+49*60+20, 23*3600+47*60+51, 23*3600+47*60+54]
        items = [journal_event(record(f'ixgbe {PCI} {IFACE}: NIC Link is {"Down" if i%2==0 else "Up 10 Gbps, Flow Control: RX/TX"}', ts, i), IFACE, PCI, BOOT) for i, ts in enumerate(times)]
        for e in items:
            self.assertTrue(self.store.add(e))
            self.assertFalse(self.store.add(e))
        self.store.add(event('observed_down', times[0]+1, 7, source='sysfs'))
        self.store.add(event('observed_up', times[1]+1, 8, source='sysfs'))
        stats = self.store.stats(IFACE, BOOT)
        self.assertEqual((stats.losses, stats.completed, stats.seconds, stats.longest, stats.last_duration), (2, 2, 8, 5, 3))
        self.assertEqual(len(self.store.query(IFACE, source='kernel')), 4)
        self.assertEqual(len(self.store.query(IFACE, severity='critical', source='kernel')), 2)
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.stats(IFACE, BOOT).seconds, 8)
        self.assertFalse(self.store.add(items[0]))

    def test_boot_boundaries_and_duplicates(self):
        self.store.add(event('link_up', 1, 0))  # Initial link-up, no outage.
        self.store.add(event('link_down', 2, 1))
        self.store.add(event('link_down', 3, 2))  # Driver repeated down message.
        self.store.add(event('link_up', 7, 3))
        self.store.add(event('link_down', 8, 4))
        self.store.add(event('link_up', 9, 5, boot='b'*32))
        stats = self.store.stats(IFACE, BOOT)
        self.assertEqual((stats.losses, stats.completed, stats.seconds, stats.open_since), (2, 1, 5, 8))
        self.assertEqual(self.store.stats(IFACE, 'b'*32).losses, 0)

    def test_monotonic_timestamp_not_wall_clock(self):
        self.store.add(event('link_down', 1000, 1, mono=10))
        self.store.add(event('link_up', 900, 2, mono=15))  # Wall-clock correction
        self.assertEqual(self.store.stats(IFACE, BOOT).seconds, 5)

    def test_export_and_search(self):
        self.store.add(Event(IFACE, BOOT, 100, 'kernel', 'warning', 'driver_error', '=dangerous', 'c', 5))
        self.store.add(Event(IFACE, BOOT, 101, 'sysfs', 'warning', 'counter_error', 'rx_crc_errors: +2'))
        rows = self.store.query(IFACE, search='CRC')
        self.assertEqual(len(rows), 1)
        target = Path(self.temp.name) / 'export.csv'
        self.assertEqual(export_csv(target, self.store.query(IFACE, limit=None)), 2)
        with target.open() as f:
            records = list(csv.DictReader(f))
        self.assertEqual(records[1]['message'], "'=dangerous")
        self.assertIn('+00:00', records[0]['timestamp_utc'])


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.old = Snapshot(IFACE, 'UP', 10000, 'full', counters={'rx_bytes':100, 'tx_bytes':100, 'rx_crc_errors':0, 'rx_errors':0, 'rx_dropped':0, 'carrier_down_count':1}, wall=100, mono=100)

    def test_counter_anomalies_and_short_drop(self):
        new = replace(self.old, wall=102, mono=102, counters={**self.old.counters, 'rx_crc_errors':2, 'rx_errors':2, 'rx_dropped':3, 'carrier_down_count':2})
        events = changes(self.old, new, self.settings, BOOT)
        self.assertEqual([e.kind for e in events], ['carrier_counter', 'counter_error'])
        self.assertIn('carrier_down_count: +1', events[0].message)
        self.assertIn('rx_crc_errors: +2', events[1].message)
        self.assertIn('counter_drop', [e.kind for e in changes(self.old, new, replace(self.settings, log_drops=True), BOOT)])

    def test_carrier_and_speed(self):
        down = replace(self.old, state='DOWN', speed=None)
        self.assertEqual(changes(self.old, down, self.settings, BOOT)[0].kind, 'observed_down')
        restored = replace(self.old, speed=1000)
        self.assertEqual([e.kind for e in changes(down, restored, self.settings, BOOT)], ['observed_up','speed_low'])
        self.assertEqual(changes(self.old, replace(self.old, state='ADMIN DOWN'), self.settings, BOOT)[0].kind, 'state_change')
        self.assertEqual(changes(self.old, Snapshot(IFACE), self.settings, BOOT)[0].kind, 'state_change')

    def test_counter_reset_and_rates(self):
        new = replace(self.old, wall=102, mono=102, counters={**self.old.counters, 'rx_bytes':250000100, 'tx_bytes':125000100})
        self.assertEqual(rates(self.old, new, 2), (1000, 500))
        self.assertIsNone(rates(self.old, replace(new, wall=1000), 2))
        self.assertIsNone(rates(self.old, replace(new, counters={'rx_bytes':0,'tx_bytes':0}), 2))
        self.assertEqual(changes(self.old, replace(new, counters={'rx_bytes':0,'tx_bytes':0}), self.settings, BOOT)[0].kind, 'counter_reset')

    def test_snapshot_fake_sysfs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'net'
            dev = root / IFACE
            (dev / 'statistics').mkdir(parents=True)
            for name, value in {'flags':'0x1003', 'carrier':'1', 'speed':'10000', 'duplex':'full', 'mtu':'1500', 'carrier_down_count':'2', 'statistics/rx_crc_errors':'3'}.items():
                (dev / name).write_text(value)
            pci = Path(td) / PCI
            pci.mkdir()
            driver = Path(td) / 'ixgbe'
            driver.mkdir()
            (pci/'driver').symlink_to(driver)
            (dev/'device').symlink_to(pci)
            modules = Path(td) / 'modules'
            (modules/'ixgbe').mkdir(parents=True)
            (modules/'ixgbe/version').write_text('6.5.9')
            s = snapshot(IFACE, root, modules)
            self.assertEqual((s.state, s.speed, s.driver, s.driver_version, s.pci), ('UP',10000,'ixgbe','6.5.9',PCI))
            self.assertEqual(s.counters['rx_crc_errors'],3)
            self.assertEqual(list_adapters(root), [IFACE])
            self.assertEqual(snapshot('missing', root, modules).state, 'MISSING')
            (dev/'flags').write_text('0x1002')
            self.assertEqual(snapshot(IFACE, root, modules).state,'ADMIN DOWN')

    def test_settings_validation(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/'settings.json'
            original = Settings(IFACE,10000,2,'Tangerine',False,True)
            original.save(path)
            self.assertEqual(Settings.load(path),original)
            path.write_text('{"interface":"../../etc"}')
            with self.assertRaises(ValueError):
                Settings.load(path)
        self.assertTrue(valid_iface(IFACE))
        self.assertFalse(valid_iface('../eth0'))


if __name__ == '__main__':
    unittest.main()
