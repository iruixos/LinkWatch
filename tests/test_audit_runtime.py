"""Qt runtime regressions using a private SQLite database and synthetic adapters."""
from contextlib import ExitStack
from concurrent.futures import Future
import csv
from dataclasses import replace
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from linkwatch.core import Event, Settings, Snapshot, Store, export_csv
from linkwatch.discovery import Adapter
from linkwatch.hardware import Hardware
from linkwatch.neighbors import Neighbor, NeighborSnapshot

BOOT = 'f1' * 16

try:
    import PySide6
except ModuleNotFoundError:
    PySide6 = None

if PySide6:
    from PySide6.QtCore import QEvent, QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QDialog
    from linkwatch import app


@unittest.skipUnless(PySide6, 'requires PySide6')
class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'}):
            cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.settings = Settings(interface='eth0', expected_speed=1000, adapter_id='original',
                                 auto_speed=False, notifications=False, auto_select=False)
        self.adapters = {'eth0': Adapter('eth0', 'original', 'Original Ethernet', True, False)}
        self.current = Snapshot('eth0', 'UP', speed=1000)
        self.discover = stack.enter_context(patch.object(app, 'discover', return_value=self.adapters))
        self.snapshot = stack.enter_context(patch.object(app, 'snapshot', return_value=self.current))
        stack.enter_context(patch.object(app, 'collect', return_value=Hardware('eth0')))
        stack.enter_context(patch.object(app, 'collect_neighbors', return_value=NeighborSnapshot('eth0', status='No advertisements')))
        stack.enter_context(patch.object(Settings, 'save'))
        classifier = stack.enter_context(patch.object(app, 'TrafficClassifier'))
        classifier.return_value.status = ''
        classifier.return_value.sample.return_value.status = ''
        stack.enter_context(patch.object(app.JournalReader, '_spawn'))
        self.store = Store(self.directory / 'events.sqlite3')
        self.window = app.MainWindow(self.settings, self.store, BOOT, dict(self.adapters))
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.Type.DeferredDelete)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.shutdown)

    def event(self, kind, wall, mono, boot=BOOT):
        self.store.add(Event('eth0', boot, wall, 'kernel', 'info', kind,
                             'kernel ' + kind, monotonic=mono))

    def test_hardware_report_follows_driver_and_uses_available_counters(self):
        window = self.window
        window.current = replace(self.current, wireless=True, counters={'rx_errors': 4})
        window.hardware = Hardware('eth0', stats={'tx_retries':31, 'queue 1: bytes':3200},
            info={'driver':'mt7921u', 'version':'test', 'USB ID':'f0a1:dead'}, status={'stats':'Available'})
        window.render_hardware()
        window.update_status()
        text = window.hardware_text.toPlainText()
        self.assertIn('tx_retries: 31', text)
        self.assertIn('queue 1: bytes: 3,200', text)
        self.assertNotIn('tx_timeout_count', text)
        self.assertNotIn('TRANSCEIVER', text)
        self.assertIn('mt7921u', window.adapter_info.text())
        self.assertIn('USB ID: f0a1:dead', window.adapter_info.text())
        window.hardware = Hardware('eth0', status={'stats':'Operation not supported'})
        window.render_hardware()
        self.assertIn('LINUX INTERFACE COUNTERS', window.hardware_text.toPlainText())
        self.assertIn('rx_errors: 4', window.hardware_text.toPlainText())
        self.assertNotIn('tx_retries', window.hardware_text.toPlainText())
        window.hardware = Hardware('other', status={'stats':'Operation not supported'})
        window.render_hardware()
        self.assertNotIn('rx_errors', window.hardware_text.toPlainText())

    def test_reconnect_replays_evidence_without_old_notifications(self):
        self.window.notify = Mock()
        with patch.object(app.time, 'monotonic', return_value=250):
            self.window.journal.start()
        # An older journal record has a newer wall clock due to a clock correction.
        for cursor, wall, mono in [('old', 5000, 240), ('new', 4000, 251), ('new', 4000, 251)]:
            self.window.journal.record.emit({'MESSAGE': 'eth0: link down', '__CURSOR': cursor,
                '__REALTIME_TIMESTAMP': str(wall * 1000000), '__MONOTONIC_TIMESTAMP': str(mono * 1000000),
                '_BOOT_ID': BOOT})
        self.assertEqual(len(self.store.query('eth0', BOOT, source='kernel')), 2)
        self.window.notify.assert_called_once()
        self.assertEqual(self.window.notify.call_args.args[0].cursor, 'new')

    def test_chart_uses_current_boot_and_details_use_monotonic_samples(self):
        now = time.time()
        self.event('link_down', now - 10, 100)
        self.event('link_up', now - 7, 103)
        self.event('link_down', now - 20, 400, 'previous')
        # Wall clock discontinuity between sample and outage.
        self.store.sample(Snapshot('eth0', 'UP', mono=95, wall=now - 2000), BOOT, (12.5, 20))
        w = self.window
        w.outage_scope.setCurrentIndex(2)
        w.refresh_outages()
        self.assertEqual(sum(w.outage_chart.counts), 1)
        w.outage_table.selectRow(0)
        self.assertIn('RX peak 12.5', w.outage_detail.toPlainText())
        w.outage_scope.setCurrentIndex(3)
        w.refresh_outages()
        self.assertEqual(sum(w.outage_chart.counts), 2)
        w.outage_table.selectRow(1)
        w.outage_scope.setCurrentIndex(2)
        w.refresh_outages()
        self.assertEqual(w.outage_table.selectionModel().selectedRows(), [])
        self.assertEqual(w.outage_detail.toPlainText(), '')

    def test_preferences_keeps_manual_edits_with_reviewed_hardware(self):
        w = self.window
        replacement = Adapter('eth0', 'replacement', 'New Ethernet', True, False)

        def save_during_swap(dialog):
            dialog.speed.setValue(777)
            self.discover.return_value = {'eth0': replacement}
            self.snapshot.return_value = replace(self.current, speed=2500)
            w.inventory_at = 0
            w.check_inventory()
            return QDialog.DialogCode.Accepted

        with patch.object(app.SettingsDialog, 'exec', save_during_swap):
            w.open_preferences()
        self.assertEqual(w.settings.adapter_id, 'replacement')
        self.assertEqual(w.settings.expected_speed, 2500)
        self.assertEqual(w.settings.speed_profiles['original'], (777, False))
        self.assertEqual(w.settings.reviewed_adapter, 'original')

    def test_state_directory_and_activation_socket_have_the_same_scope(self):
        name = app.activation_server_name
        self.assertEqual(name(self.directory), name(self.directory / '.'))
        self.assertNotEqual(name(self.directory), name(self.directory.parent))
        self.assertEqual(name(Path.home() / '.local/state' / app.PROFILE),
                         f'{app.APP_ID}-{os.getuid()}')

    def test_login_before_devices_selects_once_and_respects_a_pin(self):
        usb = Adapter('eth1', 'usb', 'Dock', True, False)
        self.discover.return_value = {'eth1': usb}
        self.snapshot.return_value = replace(self.current, interface='eth1', speed=2500)
        for automatic in (True, False):
            with self.subTest(automatic=automatic):
                settings = replace(self.settings, auto_select=automatic)
                w = app.MainWindow(settings, Store(self.directory / f'late-{automatic}.sqlite3'), BOOT, {})
                try:
                    self.assertEqual('Waiting' in w.friendly_name(), automatic)
                    with patch.object(app, 'default_routes', return_value={'eth1'}):
                        self.assertEqual(w.check_inventory(), automatic)
                    self.assertEqual(w.settings.interface, 'eth1' if automatic else 'eth0')
                    self.assertEqual(w.settings.adapter_id, 'usb' if automatic else 'original')
                    self.assertEqual(w.settings.expected_speed, 2500 if automatic else 1000)
                    self.assertFalse(w.waiting_for_adapter)
                    # Unplugging the dock after startup cannot silently move the graph.
                    w.inventory_at = 0
                    with patch.object(app, 'discover', return_value=self.adapters):
                        self.assertFalse(w.check_inventory())
                    self.assertEqual(w.settings.interface, 'eth1' if automatic else 'eth0')
                finally:
                    w.shutdown()
                    w.deleteLater()

    def test_hotplug_before_next_inventory_resets_the_right_profile(self):
        w = self.window
        w.inventory_at = float('inf')
        w.previous = w.current = replace(self.current, ifindex=7, counters={'rx_errors':0})
        w.hardware = Hardware('eth0', info={'USB ID':'ab12:1234'}, status={'driver':'Available'})
        self.snapshot.return_value = replace(self.current, speed=2500, ifindex=42, counters={'rx_errors':56})
        self.discover.return_value = {'eth0':Adapter('eth0', 'dock', 'New USB Ethernet', True, False)}
        w.poll()
        self.assertEqual(w.settings.adapter_id, 'dock')
        self.assertEqual(w.settings.speed_profiles['original'], (1000, False))
        self.assertEqual(w.settings.expected_speed, 2500)
        self.assertFalse(w.hardware.info)
        self.assertFalse(any(e['kind']=='counter_error' for e in self.store.query('eth0', BOOT)))
        # Re-registration of the same adapter also needs a clean baseline.
        self.snapshot.return_value = replace(w.current, ifindex=43)
        with patch.object(w, 'start_monitor', wraps=w.start_monitor) as restarted:
            w.poll()
        restarted.assert_called_once()
        self.assertEqual(w.current.ifindex, 43)
        self.assertEqual(w.settings.expected_speed, 2500)

    def test_missing_adapter_clears_stale_driver_details(self):
        w = self.window
        w.hardware = Hardware('eth0', stats={'rx_crc_errors':7}, status={'stats':'Available'})
        w.render_hardware()
        self.assertIn('rx_crc_errors', w.hardware_text.toPlainText())
        self.snapshot.return_value = Snapshot('eth0')
        w.poll()
        self.assertFalse(w.hardware_text.toPlainText())
        self.assertIn('Waiting', w.hardware_status.text())
        self.snapshot.return_value = self.current
        w.poll()
        self.assertFalse(w.hardware.stats)
        self.assertEqual(w.settings.expected_speed, 1000)

    def test_lldp_port_change_survives_restart_and_exports_once(self):
        w = self.window
        first = Neighbor('aa:bb', '2', 'USW', 'Port 2')
        second = Neighbor('aa:bb', '4', 'USW', 'Port 4')
        def deliver(peers, when, status=''):
            future = Future()
            future.set_result(NeighborSnapshot('eth0', peers, status, when, when - 10))
            w.neighbor_future = future
            w.neighbor_next = float('inf')
            w.refresh()

        deliver((first,), 100)
        self.assertIn('Connected switch: USW · Port 2 (2)', w.neighbor_info.text())
        deliver((), 101, 'No advertisements')
        self.assertIn('Last seen: USW', w.neighbor_info.text())
        self.assertIn('No advertisements', w.neighbor_info.text())
        w.reset_neighbor_query()
        stale = Future()
        stale.set_running_or_notify_cancel()
        w.neighbor_future = stale
        self.snapshot.return_value = replace(self.current, state='DOWN')
        w.poll()
        stale.set_result(NeighborSnapshot('eth0', (second,)))
        w.refresh()
        self.assertIn('Last seen: USW · Port 2', w.neighbor_info.text())
        self.assertIn('Interface down', w.neighbor_info.text())
        self.snapshot.return_value = self.current
        w.start_monitor()
        self.assertIn('Last seen: USW', w.neighbor_info.text())
        deliver((second,), 102)
        deliver((replace(second, system_name='Renamed'),), 103)
        self.assertIn('Connected switch: Renamed', w.neighbor_info.text())
        self.assertEqual(w.store.stats('eth0', BOOT).losses, 0)

        w.source.setCurrentText('LLDP')
        w.refresh_table()
        path = self.directory / 'neighbors.csv'
        export_csv(path, w.store.query(*w.filter_args(), settings=w.settings))
        with path.open(newline='') as stream:
            records = list(csv.DictReader(stream))
        self.assertEqual([r['event'] for r in records], ['neighbor_changed', 'neighbor_discovered'])
        self.assertEqual(records[0]['monotonic_seconds'], '92.0')
        self.assertIn('Port 2', records[0]['message'])
        self.assertIn('Port 4', records[0]['message'])
        self.assertIsNone(w.store.last_neighbors('eth0', 'different-device'))

    def test_lldp_ignores_pending_result_when_interface_changes(self):
        w = self.window
        future = Future()
        future.set_running_or_notify_cancel()
        w.neighbor_future = future
        w.settings = replace(w.settings, interface='eth1', adapter_id='another-nic')
        w.adapters = {'eth1': Adapter('eth1', 'another-nic', 'NIC', True, False)}
        self.snapshot.return_value = Snapshot('eth1', state='DOWN')
        w.start_monitor()
        future.set_result(NeighborSnapshot('eth0', (Neighbor('aa:bb', '2'),)))
        w.refresh()
        self.assertIn('Interface down', w.neighbor_info.text())
        self.assertEqual(w.store.query('eth1', BOOT, source='lldp'), [])


@unittest.skipUnless(PySide6, 'requires PySide6')
class JournalProcessTests(unittest.TestCase):
    def test_probe_replay_disconnect_retry_and_stop(self):
        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'}):
            qt = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            # A local journalctl fixture writes a complete last record without a newline.
            fixture = Path(tmp) / 'journalctl'
            fixture.write_text(f'#!{sys.executable}\n' +
                'import sys\n'
                'if "-f" in sys.argv:\n'
                '    print("invalid json")\n'
                '    print(\'{"MESSAGE":"follow"}\', end="")\n'
                '    sys.exit(3)\n'
                'print(\'{"__CURSOR":"probe"}\')\n')
            fixture.chmod(0o700)
            reader = app.JournalReader()
            loop = QEventLoop()
            states, records = [], []
            reader.record.connect(records.append)
            def on_status(state, _detail):
                states.append(state)
                if state == 'unavailable':
                    loop.quit()
            reader.status.connect(on_status)
            timeout = QTimer()
            timeout.setSingleShot(True)
            timeout.timeout.connect(loop.quit)
            with patch.dict(os.environ, {'PATH': tmp + os.pathsep + os.environ['PATH']}):
                try:
                    for attempt in range(2):
                        if attempt:
                            reader.retry.start(1)
                        else:
                            reader.start()
                        timeout.start(3000)
                        loop.exec()
                        self.assertTrue(timeout.isActive(), states)
                        timeout.stop()
                        self.assertTrue(reader.retry.isActive())
                finally:
                    reader.stop()
                    timeout.stop()
            self.assertEqual(states, ['checking', 'live', 'unavailable'] * 2)
            self.assertEqual(records, [{'MESSAGE': 'follow'}] * 2)
            self.assertFalse(reader.retry.isActive())
            self.assertIsNone(reader.process)
