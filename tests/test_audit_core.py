import csv
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from linkwatch.core import (Event, Outage, Settings, Snapshot, Store, export_csv,
                            journal_event, rates, related_events, snapshot)
from test_core import BOOT, IFACE, PCI, record


class AuditCoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root / 'events.sqlite3')
        self.addCleanup(self.store.close)

    def add(self, kind, wall, mono, *, source='kernel', boot=BOOT, adapter=IFACE):
        self.store.add(Event(adapter, boot, wall, source, 'info', kind, kind, monotonic=mono))

    def test_open_outage_window_is_ten_seconds_per_side(self):
        outage = Outage(BOOT, 100, None, None, 20, None)
        self.add('mono-edge', 400, 30, source='sysfs')  # clock changed
        self.add('wall-edge', 90, None, source='ethtool')
        self.add('outside', 100, 31, source='ethtool')
        self.add('wall-outside', 111, None, source='sysfs')
        self.add('irrelevant', 100, 20)
        self.add('other-boot', 100, 20, source='sysfs', boot='other')
        self.add('other-nic', 100, 20, source='sysfs', adapter='wifi0')
        expected = ['mono-edge', 'wall-edge']
        self.assertEqual([r['kind'] for r in self.store.related(IFACE, outage)], expected)
        self.assertEqual([r['kind'] for r in related_events(self.store.query(IFACE), outage)], expected)
        wall_only = replace(outage, start_mono=None)
        self.assertEqual([r['kind'] for r in self.store.related(IFACE, wall_only)], ['outside', 'wall-edge'])

    def test_legacy_missing_monotonic_pairs_with_timestamped_recovery(self):
        self.add('link_down', 1700000000, None)
        self.add('link_up', 1700000005, 105)
        self.add('link_down', 1700000008, 108)
        self.add('link_up', 1700000010, None)
        self.assertEqual(self.store.stats(IFACE, BOOT).seconds, 7)
        rows = self.store.outages(IFACE, BOOT, chronological=True)
        self.assertEqual([o.seconds for o in rows], [5, 2])
        self.assertEqual(self.store.outages(IFACE), list(reversed(rows)))

    def test_monotonic_context_and_chronological_metrics_survive_clock_step(self):
        self.add('link_down', 1700001000, 1000)
        self.add('link_up', 1700001004, 1004)
        self.add('link_down', 1700000000, 1100)  # clock stepped back
        self.assertIsNone(self.store.outages(IFACE, BOOT, chronological=True)[-1].end)
        snap = Snapshot(IFACE, 'UP', wall=1700001000, mono=1000)
        self.store.sample(snap, BOOT, (2, 3))
        self.store.sample(replace(snap, wall=1700000001, mono=1101), BOOT, (6, 7))
        self.store.sample(replace(snap, mono=1102), 'other', (8, 9))
        rows = self.store.samples(IFACE, 1090, 1110, BOOT, monotonic=True)
        self.assertEqual([r['rx'] for r in rows], [6])

    def test_partial_settings_learn_and_save_uses_private_temporary_file(self):
        path = self.root / 'settings.json'
        path.write_text('{"interface":"eth0","theme":"Coral"}')
        settings = Settings.load(path)
        self.assertTrue(settings.auto_speed)
        self.assertEqual(settings.expected_speed, 0)
        unrelated = self.root / 'unrelated'
        unrelated.write_text('keep')
        path.with_suffix('.tmp').symlink_to(unrelated)
        settings.save(path)
        self.assertEqual(unrelated.read_text(), 'keep')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(Settings.load(path), settings)

    def test_rates_reject_suspends_gaps_and_carrier_interruptions(self):
        old = Snapshot(IFACE, 'UP', wall=100, mono=10, counters={'rx_bytes':1, 'tx_bytes':1, 'carrier_changes':4})
        good = replace(old, wall=102, mono=12, counters={'rx_bytes':101, 'tx_bytes':101, 'carrier_changes':4})
        self.assertIsNotNone(rates(old, good, 2))
        for bad in (replace(good, wall=107, mono=17), replace(good, wall=108),
                    replace(good, counters={**good.counters, 'carrier_changes':6})):
            with self.subTest(bad=bad):
                self.assertIsNone(rates(old, bad, 2))

    def test_unknown_unsigned_kernel_speed(self):
        iface = self.root / IFACE
        iface.mkdir()
        (iface / 'carrier').write_text('1')
        (iface / 'speed').write_text('4294967295')
        self.assertIsNone(snapshot(IFACE, self.root).speed)

    def test_journal_rejects_unusable_metadata_and_distinct_interface_case(self):
        valid = record(IFACE + ': Link down', 100, 1)
        for field, value in (('__REALTIME_TIMESTAMP', '9' * 400), ('__REALTIME_TIMESTAMP', '9999999999999999999'),
                             ('__MONOTONIC_TIMESTAMP', -2), ('__REALTIME_TIMESTAMP', True),
                             ('_BOOT_ID', ''), ('__CURSOR', '\ud800'),
                             ('MESSAGE', IFACE + ': invalid \ud800'),
                             ('MESSAGE', IFACE.upper() + ': Link down')):
            with self.subTest(field=field, value=repr(value)):
                self.assertIsNone(journal_event({**valid, field: value}, IFACE, PCI, BOOT))
        raw = {**valid, 'MESSAGE': 'driver 0000:AB:06.0: Link down'}
        self.assertEqual(journal_event(raw, IFACE, '0000:ab:06.0', BOOT).kind, 'link_down')

    def test_unicode_literal_filters_agree_between_replay_and_history(self):
        raw = record(IFACE + ': Straße', 100, 1)
        prefs = replace(Settings(), journal_exclusions=('STRASSE',))
        self.assertIsNone(journal_event(raw, IFACE, PCI, BOOT, prefs))
        self.store.add(journal_event(raw, IFACE, PCI, BOOT))
        self.assertEqual(self.store.query(IFACE, settings=prefs), [])
        self.assertEqual(len(self.store.query(IFACE, search='STRASSE')), 1)

    def test_csv_protects_interface_and_message_cells_without_changing_history(self):
        item = Event('=eth', BOOT, 100, 'kernel', 'info', 'kernel_info', ' \t+1')
        self.store.add(item)
        path = self.root / 'history.csv'
        export_csv(path, self.store.query(item.adapter))
        with path.open(newline='') as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(row['adapter'], "'=eth")
        self.assertEqual(row['message'], "' \t+1")
        self.assertEqual(self.store.query(item.adapter)[0]['message'], item.message)
