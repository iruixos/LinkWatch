"""History selection, streaming exports and slow read cancellation."""
import csv
from pathlib import Path
import sqlite3
import tempfile
from threading import Event as Flag
import unittest
from unittest.mock import patch

from linkwatch.core import Event, Settings, Store, export_csv, read_uptime, sampled_uptime, search_events
from test_multimonitor import BOOT, QApplication, dashboard


class History(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'sample #1?.db'
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)

    def test_multi_adapter_order_ties_and_streamed_export(self):
        names = ('eth0', 'eth1', 'eth2')
        store = self.store
        with store.db:
            for i in range(1200):
                store._insert_event(Event(names[i % 3], BOOT, i//10, 'kernel', 'info', 'kernel_info',
                                          ('[ufw block]' if i % 6 == 0 else 'Straße' if i % 5 == 0
                                           else 'Ethernet') + f' {i}'))
            store._insert_event(Event(names[0], 'b'*32, 300, 'kernel', 'info', 'kernel_info', 'Previous boot'))
            store._insert_event(Event(names[1], BOOT, 300, 'monitor', 'warning', 'link_down', 'Link lost'))
        filters = ((*names, names[0]), BOOT, 'info', 'kernel', '')
        config = Settings(exclude_firewall=True, journal_exclusions=('STRASSE',))
        expected = [r[0] for r in store.db.execute(
            "SELECT id FROM events WHERE boot=? AND message LIKE 'Ethernet %' ORDER BY timestamp DESC,id DESC",
            (BOOT,))]
        self.assertGreater(len(expected), 500)
        self.assertEqual([r['id'] for r in store.query(*filters, settings=config)], expected[:500])
        self.assertEqual([r['id'] for r in search_events(self.path, filters, config, lambda: False)], expected[:500])
        self.assertEqual([r['id'] for r in store.export_rows(*filters, settings=config)], expected)
        self.assertEqual(list(store.export_rows((), settings=config)), [])
        self.assertEqual(store.query(names, limit=0), [])
        large = names + tuple('dummy'+str(i) for i in range(35))
        self.assertEqual(store.query(large, *filters[1:], settings=config), store.query(*filters, settings=config))
        self.assertEqual(store.query(names, search='LINK_DOWN')[0]['message'], 'Link lost')
        self.assertEqual(len(store.query(names, search='STRASSE')), 200)
        csv_path = self.path.with_suffix('.csv')
        self.assertEqual(export_csv(csv_path, store.export_rows(*filters, settings=config)), len(expected))
        with csv_path.open() as stream:
            self.assertEqual(len(list(csv.reader(stream))), len(expected)+1)

    def test_uptime_windows_match_existing_estimates_with_gaps_and_reboots(self):
        now = 1_800_000
        rows = [(BOOT, now-86_406, 1, 'DOWN'), (BOOT, now-86_404, 3, 'DOWN'),
                (BOOT, now-30, 17, 'UP'), (BOOT, now-28, 19, 'UP'), (BOOT, now-26, 21, 'DOWN'),
                (BOOT, now-40, 23, 'DOWN'), ('b'*32, now-10, 1, 'DOWN'), ('b'*32, now-8, 3, 'DOWN')]
        with self.store.db:
            self.store.db.executemany("INSERT INTO samples(adapter,boot,timestamp,mono,state) VALUES('eth0',?,?,?,?)",
                                      rows)
        expected = {days: sampled_uptime(self.store.samples('eth0', now-86400*days, now), 3) for days in (1, 7)}
        self.assertEqual(expected, {1: (2, 2, 2), 7: (2, 4, 2)})
        self.assertEqual(read_uptime(self.path, 'eth0', now, 3, (1, 7), lambda: False), expected)
        self.assertFalse(read_uptime(self.path, 'eth0', now, 3, (1, 7), lambda: True))
        absent = self.path.with_name('missing.db')
        with self.assertRaises(sqlite3.OperationalError):
            read_uptime(absent, 'eth0', now, 3, (1,), lambda: False)
        with self.assertRaises(sqlite3.OperationalError):
            search_events(absent, ('eth0',), Settings(), lambda: False)
        self.assertFalse(absent.exists())


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class LiveHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def wait(self, request):
        from PySide6.QtTest import QTest
        for _ in range(300):
            self.qt.processEvents()
            if not request.isActive():
                return
            QTest.qWait(10)
        self.fail('Timed out waiting for the history worker')

    def test_repeat_navigation_and_adapter_switch(self):
        with dashboard(self.qt) as env:
            w = env.window
            def add(adapter, timestamp):
                w.store.add(Event(adapter, BOOT, timestamp, 'monitor', 'info', 'test', adapter))
            add('enp5s0', 100)
            add('wlan0', 101)
            w.all_events.setChecked(False)
            w.event_revision = -1
            with patch.object(w.store, 'query', wraps=w.store.query) as query:
                def full_queries():
                    # General has its own smaller recent records view.
                    return sum(call.kwargs.get('limit', 500) == 500 for call in query.call_args_list)
                w.tabs.setCurrentWidget(w.events_page)
                self.assertEqual(full_queries(), 1)
                self.assertTrue(all(row['adapter'] == 'enp5s0' for row in w.displayed_rows))
                w.tabs.setCurrentWidget(w.general)
                w.tabs.setCurrentWidget(w.events_page)
                self.assertEqual(full_queries(), 1)
                add('enp5s0', 102)
                w.refresh()
                self.assertEqual(full_queries(), 2)
                w.show_adapter('wlan0')
                self.assertEqual({r['adapter'] for r in w.displayed_rows}, {'wlan0'})
            w.tabs.setCurrentWidget(w.outages_page)
            self.wait(w.uptime_job)
            self.assertEqual(w.uptime_key[0], 'wlan0')
            w.show_adapter('enp5s0')
            self.wait(w.uptime_job)
            self.assertEqual(w.uptime_key[0], 'enp5s0')

    def test_stale_search_cannot_replace_cleared_or_newer_results(self):
        with dashboard(self.qt) as env:
            w = env.window
            for i, term in enumerate(('alpha', 'bravo', 'charlie')):
                w.store.add(Event('enp5s0', BOOT, 100+i, 'monitor', 'info', 'test', term))
            w.tabs.setCurrentWidget(w.events_page)
            baseline = list(w.displayed_rows)
            w.search.clearFocus()
            for term in ('', 'bravo'):
                with self.subTest(term=term):
                    started, release = Flag(), Flag()
                    def slow(path, filters, settings, cancelled):
                        if filters[-1] == 'alpha':
                            started.set()
                            release.wait(4)
                        return search_events(path, filters, settings, lambda: False)
                    with patch('linkwatch.app.search_events', side_effect=slow):
                        try:
                            w.search.setText('alpha')
                            w.refresh_table()
                            self.assertTrue(started.wait(1))
                            w.search.setText(term)
                            w.refresh_table()
                            if not term:
                                self.assertEqual(w.displayed_rows, baseline)
                        finally:
                            release.set()
                        self.wait(w.history_job)
                        if term:
                            self.assertEqual([r['message'] for r in w.displayed_rows], [term])
                        else:
                            self.assertEqual(w.displayed_rows, baseline)
                        self.assertIsNone(w.history_pending)
