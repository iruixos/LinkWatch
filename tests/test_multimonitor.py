"""Synthetic multi-adapter dashboard. All keys, addresses and names are fixtures."""
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from ipaddress import ip_address
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from linkwatch.core import Event, Settings, Snapshot, Store
from linkwatch.discovery import Adapter, bind_adapter, inventory_signature, startup_selection
from linkwatch.traffic import TrafficReading
from linkwatch.networkinfo import LinkInfo
from linkwatch.tunnels import Report, identify_tunnel
from linkwatch.routes import Route

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from linkwatch import app
    from linkwatch.activity import Inventory
    from linkwatch.activitycontroller import ViewState, _Scan
    from linkwatch.appearance import THEME_NAMES
    from linkwatch.usage import observe
    from test_activity import sample
    from test_usage import flow
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


BOOT = 'a' * 32


def devices():
    return {d.name:d for d in [
        Adapter('enp5s0', 'wired', '2.5 Gigabit Ethernet', True, False),
        Adapter('wlan0', 'radio', 'Intel Wi-Fi 7', True, True),
        Adapter('wg0', 'virtual:wg0', 'virtual interface', False, False),
        Adapter('tun0', 'virtual:tun0', 'virtual interface', False, False)]}


def settings():
    group = {k:v.identity for k,v in devices().items() if k != 'tun0'}
    return Settings(interface='enp5s0', adapter_id='wired', expected_speed=2500, auto_speed=False,
                    monitored=group, reviewed_adapter='wired', reviewed_inventory=inventory_signature(devices()),
                    automatic_updates=False, notifications=False, traffic_view='tabs',
                    speed_profiles={'radio':(866, True)})


def report():
    office = LinkInfo('enp5s0', 2, state='UP', mac='02:11:22:33:44:55')
    office.add_address('192.0.2.42/24')
    office.add_address('2001:db8:2::42/64')
    office.add_ip('gateways', '192.0.2.1')
    office.add_ip('dns', '192.0.2.10')
    office.add_ip('dns', '2001:db8:2::10')
    office.dns_source = 'NetworkManager'
    office.add_ip('dhcp', '192.0.2.3')
    wifi = LinkInfo('wlan0', 3, state='UP')
    wifi.add_address('198.51.100.14/26')
    vpn = LinkInfo('wg0', 4, 'wireguard', 'UP')
    vpn.add_address('10.10.0.2/32')
    vpn.on_link.add(4)
    tun = LinkInfo('tun0', 5, 'tun', 'UP')
    tunnels = {'wg0': identify_tunnel(vpn, handshake=int(time.time()) - 27),
               'tun0': identify_tunnel(tun)}
    return Report(time.monotonic(), tunnels, {v.name:v for v in (office, wifi, vpn)},
                  (ip_address('127.0.0.53'),), True)


@contextmanager
def dashboard(qt, config=None):
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        catalogue = devices()
        config = config or settings()
        current = {name:Snapshot(name, state='UP', ifindex=i+2, speed=(2500,866,None,None)[i],
                   driver=('igc','iwlwifi','wireguard','tun')[i], driver_version='6.12',
                   pci='0000:05:00.0' if not i else None, mtu=1420 if i==2 else 1500,
                   duplex='Full' if not i else None, wireless=i==1, mono=time.monotonic()-2, wall=time.time()-120,
                   counters={'rx_bytes':1000, 'tx_bytes':250, 'carrier_changes':0,
                             'rx_errors':0, 'tx_errors':0, 'rx_dropped':0, 'tx_dropped':0,
                             'rx_crc_errors':0, 'carrier_down_count':0})
                   for i,name in enumerate(catalogue)}

        def classifier():
            instance = Mock(status='')
            instance.sample.return_value = TrafficReading((1.,.1),(2.,.2))
            return instance

        def snap(name):
            return current.get(name, Snapshot(name))

        for name in ('tick_neighbors', 'tick_hardware'):
            stack.enter_context(patch.object(app.MainWindow, name))
        stack.enter_context(patch.object(app, 'collect_network', side_effect=lambda *_:report()))
        stack.enter_context(patch.object(app, 'discover', side_effect=lambda:dict(catalogue)))
        stack.enter_context(patch.object(app, 'snapshot', side_effect=snap))
        stack.enter_context(patch('linkwatch.preferences.snapshot', side_effect=snap))
        stack.enter_context(patch.object(app, 'wireless_rate', return_value=866))
        stack.enter_context(patch.object(app, 'TrafficClassifier', side_effect=classifier))
        stack.enter_context(patch.object(app.JournalReader, 'start'))
        stack.enter_context(patch.object(app.QSystemTrayIcon, 'show'))
        stack.enter_context(patch.object(Settings, 'save', autospec=True))
        store = Store(folder / 'events.sqlite3')
        w = app.MainWindow(config, store, BOOT, dict(catalogue))
        w.timer.stop()
        w.refresh_timer.stop()
        if w.network_job is not None:
            w.network_job.result(timeout=2)
            w.network_job = None
        w.network_next = w.inventory_at = float('inf')
        w.activity.controller.reader = lambda g, b, c:replace(sample(generation=g), boot=b)
        w.show()
        qt.processEvents()
        try:
            w._accept_network(report())
            w.refresh()
            yield SimpleNamespace(window=w, current=current, devices=catalogue, folder=folder)
        finally:
            w.hide()
            w.shutdown()
            w.deleteLater()
            qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qt.processEvents()


class Profiles(unittest.TestCase):
    def test_round_trip_single_and_multiple(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            path.write_text('{"interface":"wlan0"}')
            old = Settings.load(path)
            self.assertEqual(old.interfaces, ('wlan0',))
            self.assertTrue(old.auto_select)
            new = replace(settings(), tunnel_modes={'virtual:tun0':'vpn'}, vpn_notifications=False)
            new.save(path)
            actual = Settings.load(path)
            self.assertEqual(actual, new)
            self.assertFalse(actual.auto_select)
            self.assertEqual(set(actual.interfaces), {'wg0','enp5s0','wlan0'})
            self.assertEqual(bind_adapter(new, 'wg0', {}).adapter_id, 'virtual:wg0')

    def test_reject_malformed_monitor_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'settings.json'
            for key, value in [('monitored', {'not-selected':'other'}), ('monitored', []),
                               ('monitored', {'eth0':None}), ('monitored', {'eth0':'id','../dev':'unsafe'}),
                               ('monitored', {'eth0':'id','lo':'loopback'}), ('vpn_notifications',1),
                               ('tunnel_modes', {'id':'unrecognized'}), ('tunnel_modes', [])]:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    path.write_text(json.dumps({'interface':'eth0', key:value}))
                    Settings.load(path)

    def test_pinned_group_and_missing_primary_survive_restart_without_selecting_another(self):
        new = bind_adapter(settings(), 'wg0', devices())
        with patch('linkwatch.discovery.discover', return_value={'enp5s0': devices()['enp5s0']}), \
                patch('linkwatch.discovery.snapshot', return_value=Snapshot('wg0')), \
                patch('linkwatch.discovery.time.sleep') as sleep:
            result, _ = startup_selection(new)
        self.assertEqual(result.interface, 'wg0')
        self.assertEqual(result.adapter_id, 'virtual:wg0')
        self.assertEqual(result.monitored, new.monitored)
        sleep.assert_not_called()


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class MultiAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.fixture = stack.enter_context(dashboard(self.qt))
        self.w = self.fixture.window

    def step(self, changes=None):
        for amount, (name, s) in enumerate(self.fixture.current.items(), 1):
            counters = dict(s.counters)
            counters.update(rx_bytes=counters.get('rx_bytes',0)+amount*250000,
                            tx_bytes=counters.get('tx_bytes',0)+amount*125000)
            self.fixture.current[name] = replace(s, wall=s.wall+2, mono=s.mono+2, counters=counters,
                                                 **(changes or {}).get(name, {}))
        self.w.poll()

    def test_simultaneous_histories_switch_without_restart_or_double_credit(self):
        w = self.w
        original = dict(w.watches)
        with patch.object(w.activity, '_record') as recorded, patch.object(w.journal, 'start') as start:
            self.step()
            w.focus_choice.setCurrentIndex(w.focus_choice.findData('wlan0'))
            self.assertEqual(w.settings.expected_speed, 866)
            self.assertEqual(w.graph.samples[-1][0], (2.,1.))
            self.step()
            w.show_adapter('wg0')
            self.assertEqual(w.graph.samples[-1][0], (3.,1.5))
            self.assertEqual(w.metric_titles['speed'].text(), 'LAST HANDSHAKE')
            self.step()
            w.show_adapter('enp5s0')
            self.assertEqual(w.graph.samples[-1][0], (1.,.5))
            self.assertEqual(w.metric_titles['speed'].text(), 'NEGOTIATED SPEED')
            self.assertEqual(w.settings.expected_speed, 2500)
            self.assertEqual(w.watches, original)
            self.assertEqual(len({id(watch.classifier) for watch in w.watches.values()}),3)
            self.assertEqual(recorded.call_count, 9)
            for key, rx in [('wired',250000), ('radio',500000), ('virtual:wg0',750000)]:
                credits = [c for call in recorded.call_args_list for c in call.args[0].credits if c.identity == key]
                self.assertEqual(sum(c.rx for c in credits), 3*rx)
            start.assert_not_called()
            for watch in w.watches.values():
                self.assertEqual(len(watch.history), 3)
                watch.classifier.start.assert_called_once_with(watch.name)

    def test_scoped_hotplug_preserves_other_traffic(self):
        w = self.w
        self.step()
        other = w.watches['wlan0']
        previous = w.watches['wg0']
        self.step({'wg0':{'ifindex':114}})
        self.assertIs(w.watches['wlan0'], other)
        self.assertEqual(len(other.history), 2)
        self.assertIsNot(previous, w.watches['wg0'])
        previous.classifier.stop.assert_called_once()
        self.assertFalse(w.watches['wg0'].history)
        self.assertNotIn('wg0', w.activity.controller.vpn_interfaces)
        w._accept_network(report())
        self.assertNotIn('wg0', w.tunnels)

    def test_interface_vanishes_and_returns_with_radio_context(self):
        w = self.w
        del self.fixture.devices['wg0']
        del self.fixture.devices['wlan0']
        w.inventory_at = 0
        self.step({'wg0':{'state':'MISSING', 'ifindex':None},'wlan0':{'state':'MISSING', 'ifindex':None}})
        self.assertEqual(w.tunnels['wg0'].state, 'Disconnected')
        self.assertNotIn('wg0', w.activity.controller.vpn_interfaces)
        events = w.store.query('wg0', source='vpn')
        self.assertEqual(len(events), 1)
        self.assertIn('wlan0', events[0]['message'])
        self.assertEqual(w.timeline.stats['wg0'].count, 1)
        w._accept_network(replace(report(), tunnels={}))
        self.assertEqual(w.tunnels['wg0'].state, 'Disconnected')
        self.fixture.devices.update(devices())
        self.step({'wg0':{'state':'UP','ifindex':4},'wlan0':{'state':'UP','ifindex':3}})
        w._accept_network(report())
        self.assertEqual(w.timeline.stats['wg0'].completed, 1)
        self.assertEqual(w.store.query('wg0', source='vpn')[0]['kind'], 'vpn_restored')
        self.assertEqual(w.store.stats('wg0', BOOT).losses, 0)
        w.show_vpn_history()
        self.assertIs(w.tabs.currentWidget(), w.events_page)
        self.assertEqual(set(r['kind'] for r in w.displayed_rows), {'vpn_disconnected','vpn_restored'})

    def test_toggle_checks_draft_validation_alias_and_vpn_override(self):
        w = self.w
        dlg = app.SettingsDialog(w.settings, w, w.adapters, lambda:w.current)
        self.addCleanup(dlg.deleteLater)
        dlg.sections.setCurrentRow(dlg.adapter_index)
        dlg.show()
        self.qt.processEvents()
        self.assertFalse(dlg.auto_select.isEnabled())
        dlg.checks['tun0'].click()
        dlg.iface.setCurrentIndex(dlg.iface.findData('tun0'))
        self.assertTrue(dlg.tunnel_mode.isVisible())
        dlg.tunnel_mode.setCurrentIndex(dlg.tunnel_mode.findData('vpn'))
        dlg.alias.setText('Work tunnel')
        dlg.checks['tun0'].click()
        self.assertNotEqual(dlg.iface.currentData(), 'tun0')
        dlg.checks['tun0'].click()
        dlg.iface.setCurrentIndex(dlg.iface.findData('tun0'))
        self.assertEqual(dlg.alias.text(), 'Work tunnel')
        self.assertEqual(dlg.tunnel_mode.currentData(),'vpn')
        self.assertEqual(dlg.settings().tunnel_modes['virtual:tun0'],'vpn')
        for box in dlg.checks.values():
            if box.isChecked():
                box.click()
        with patch.object(app.QMessageBox, 'warning') as warning:
            dlg.validate()
            warning.assert_called_once()
        self.assertNotEqual(dlg.result(), dlg.DialogCode.Accepted)
        dlg.checks['wlan0'].click()
        self.assertTrue(dlg.auto_select.isEnabled())
        self.assertEqual(dlg.settings().interfaces, ('wlan0',))
        dlg.reject()
        self.assertEqual(w.settings, settings())

    def test_events_come_from_one_reader_and_filter_by_selected_adapter(self):
        w = self.w
        for name in (*w.settings.interfaces, 'tun0'):
            record = {'MESSAGE':f'{name}: link down', '__CURSOR':name, '_BOOT_ID':BOOT,
                      '__REALTIME_TIMESTAMP':'30000000','__MONOTONIC_TIMESTAMP':'10000000'}
            w.on_journal_record(record)
            w.on_journal_record(record)
        w.source.setCurrentText('Kernel')
        w.all_events.setChecked(True)
        self.assertCountEqual([r['adapter'] for r in w.displayed_rows], w.settings.interfaces)
        w.show_adapter('wlan0')
        w.all_events.setChecked(False)
        self.assertEqual([r['adapter'] for r in w.displayed_rows], ['wlan0'])
        self.assertFalse(w.store.query('tun0', source='kernel'))

    def test_notifications_are_per_adapter_and_vpn_opt_out_is_independent(self):
        w = self.w
        w.settings = replace(w.settings, notifications=True)
        outage = Event('enp5s0', BOOT, 12, 'kernel','critical','link_down','Offline')
        vpn = Event('wg0', BOOT, 12, 'vpn','warning','vpn_disconnected','Offline')
        with patch.object(w.tray,'isVisible',return_value=True), patch.object(w.tray,'showMessage') as message:
            w.notify(outage)
            w.notify(outage)
            w.notify(replace(outage, adapter='wlan0'))
            w.notify(replace(outage, adapter='wg0'))
            self.assertEqual(message.call_count, 2)
            w.settings = replace(w.settings, vpn_notifications=False)
            w.notify(vpn)
            self.assertEqual(message.call_count, 2)
            w.settings = replace(w.settings, vpn_notifications=True)
            w.notify(vpn)
            w.notify(vpn)
            self.assertEqual(message.call_count, 3)
            self.assertIn('VPN', message.call_args.args[0])

    def test_general_is_volatile_switches_and_clears_when_hidden(self):
        w = self.w
        w.tabs.setCurrentWidget(w.general)
        w._accept_network(report())
        fields = w.general.fields
        self.assertEqual(fields['Netmask'].text(), '255.255.255.0')
        self.assertEqual(fields['DHCPv4 server'].text(), '192.0.2.3')
        self.assertEqual(fields['Adapter DNS'].text(), '192.0.2.10\n2001:db8:2::10')
        self.assertEqual(fields['System resolver'].text(), '127.0.0.53')
        with patch.object(app.QApplication, 'clipboard') as clipboard:
            w.general.copy.click()
            self.assertIn('192.0.2.42', clipboard.return_value.setText.call_args.args[0])
        w.network_job = None
        w.show_adapter('wlan0')
        self.assertNotIn('192.0.2.42', fields['IPv4 address'].text())
        w._accept_network(report())
        self.assertEqual(fields['Netmask'].text(), '255.255.255.192')
        w.hide()
        w._accept_network(report())
        self.assertFalse(w.general.copy.isEnabled())
        self.assertTrue(all(f.text() == '—' for f in fields.values()))
        self.assertNotIn('192.0.2.42', repr([dict(row) for row in w.store.query(w.settings.interfaces)]))

    def test_overview_filters_keeps_selection_and_switches_dashboard(self):
        w, page = self.w, self.w.overview
        w.tabs.setCurrentWidget(page)
        self.step()
        w.refresh()
        self.assertEqual(page.table.rowCount(), 3)
        self.assertEqual(page.table.item(1,3).text(), '2.0 Mb/s')
        page.filter.setCurrentIndex(1)
        self.assertEqual(page.table.rowCount(), 2)
        page.table.selectRow(1)
        self.assertFalse(page.focus.isEnabled())
        page.table.selectRow(0)
        w.refresh()
        self.assertTrue(page.focus.isEnabled())
        page.focus.click()
        self.assertEqual(w.focus.name, 'wg0')
        self.assertFalse(page.focus.isEnabled())
        page.filter.setCurrentIndex(2)
        self.assertEqual(page.table.rowCount(), 4)

    def test_stale_failed_and_missing_reports_cannot_show_old_addresses(self):
        w = self.w
        w.tabs.setCurrentWidget(w.general)
        w.network_next = float('inf')
        sample = report()
        sample.links['enp5s0'].index = 55
        w._accept_network(sample)
        self.assertFalse(w.general.copy.isEnabled())
        for generation in (w.network_generation-1, w.network_generation):
            job = w.network_job = Future()
            w.job_generation = generation
            if generation != w.network_generation:
                job.set_result(report())
            else:
                job.set_exception(RuntimeError('Sensitive data'))
            w.tick_network()
            self.assertFalse(w.general.copy.isEnabled())
            self.assertNotIn('Sensitive data', w.general.status.text())

    def test_route_filters_follow_focus_and_keep_apps_distinct(self):
        w, p = self.w, self.w.activity
        entries = [replace(flow(i+1), route=r) for i,r in enumerate(
                   [Route('wg0','route',True), Route('enp5s0','route'), Route('wg0','address',True), Route()])]
        inv = Inventory()
        first = sample(*entries)
        inv.update(first)
        p.present(ViewState(inv.rows, 'Test', '', 100, observe(None, first, 2)))
        for mode, total in [('monitored',3), ('unknown',1), ('vpn',1), ('if:wg0',2), ('focus',1)]:
            p.scope.setCurrentIndex(p.scope.findData(mode))
            self.assertEqual(p.model.rowCount(), total)
        w.show_adapter('wg0')
        self.assertEqual(p.model.rowCount(), 2)
        p.views.button(2).click()
        p.scope.setCurrentIndex(p.scope.findData('all'))
        model = p.applications.entries
        self.assertEqual(model.index(0,1).data(), 'Mixed · VPN')
        p.scope.setCurrentIndex(p.scope.findData('vpn'))
        self.assertEqual(model.index(0,1).data(), 'VPN · wg0')
        self.assertEqual(model.index(0,2).data(), '0 / 1')

    def test_background_scan_does_not_consult_routes(self):
        with patch('linkwatch.activitycontroller.annotate', side_effect=lambda s,*_:s) as lookup:
            reader = lambda *_:sample(flow())
            _Scan(reader,1,BOOT,None,2).run()
            lookup.assert_not_called()
            _Scan(reader,2,BOOT,None,2,{'wg0'}).run()
            lookup.assert_called_once()

    def test_tabs_and_toolbar_work_with_each_theme_at_minimum_size(self):
        w = self.w
        w.resize(850,680)
        for theme in THEME_NAMES:
            with self.subTest(theme=theme):
                w.apply_theme(theme)
                for page in (w.general, w.overview):
                    w.tabs.setCurrentWidget(page)
                    w._accept_network(report())
                    self.qt.processEvents()
                    self.assertGreater(w.focus_choice.width(), 40)
                    self.assertLess(w.focus_choice.geometry().right(), w.prefs.x())
                    self.assertGreater(page.height(), 150)
                    self.assertLessEqual(page.width(), 850)
                    self.assertEqual(w.tabs.currentWidget(), page)

    def test_general_opens_first_and_visible_history_refreshes_by_page(self):
        w = self.w
        self.assertIs(w.tabs.widget(0), w.general)
        self.assertIs(w.tabs.currentWidget(), w.general)
        with patch.object(w, 'refresh_table') as events, patch.object(w, 'refresh_outages') as outages:
            w.event_revision = -1
            w.refresh()
            events.assert_not_called()
            outages.assert_not_called()
            w.tabs.setCurrentWidget(w.events_page)
            events.assert_called_once()
            outages.assert_not_called()
            w.tabs.setCurrentWidget(w.outages_page)
            outages.assert_called_once()
            events.assert_called_once()

    def test_dashboard_footer_fits_with_focused_tunnel(self):
        w = self.w
        w.resize(1360, 906)
        w.show_adapter('wg0')
        for theme in THEME_NAMES:
            w.apply_theme(theme)
            for page in (w.general, w.overview):
                with self.subTest(theme=theme, page=page):
                    w.tabs.setCurrentWidget(page)
                    w._accept_network(report())
                    self.qt.processEvents()
                    self.qt.processEvents()
                    self.assertEqual(w.centralWidget().verticalScrollBar().maximum(), 0)
                    self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(), 0)

    def test_one_failed_read_clears_stale_data_without_a_phantom_outage(self):
        w = self.w
        w._accept_network(report())
        self.assertTrue(w.general.copy.isEnabled())
        self.assertIn('wg0', w.activity.controller.vpn_interfaces)
        w.network_job = Future()
        w.job_generation = w.network_generation
        w.network_next = float('inf')
        w.network_job.set_exception(OSError('private data'))
        w.tick_network()
        self.assertFalse(w.general.copy.isEnabled())
        self.assertNotIn('private data', w.general.status.text())
        self.assertEqual(w.tunnels['wg0'].state, 'Unknown')
        self.assertNotIn('wg0', w.activity.controller.vpn_interfaces)
        w._accept_network(report())
        self.assertIn('wg0', w.activity.controller.vpn_interfaces)
        self.assertFalse(w.store.query('wg0', source='vpn'))

    def test_optional_route_failure_preserves_socket_table(self):
        record = sample(flow())
        worker = _Scan(lambda *_: record, 1, BOOT, None, 2, {'wg0'})
        with patch('linkwatch.activitycontroller.annotate', side_effect=RuntimeError('bad data')):
            worker.run()
        self.assertIs(worker.result, record)
        self.assertIsNotNone(worker.traffic)

    def test_long_tunnel_labels_fit_compact_dashboard(self):
        w = self.w
        w.resize(850, 680)
        w.show_adapter('wg0')
        # Use only the specified label, not a pending simulated recovery.
        if w.network_job:
            w.network_job.result(timeout=2)
            w.network_job = None
        w.network_next = float('inf')
        for theme in THEME_NAMES:
            w.apply_theme(theme)
            for state in ('Interface down', 'Reconnecting', 'Disconnected'):
                with self.subTest(theme=theme, state=state):
                    w.tunnels['wg0'] = replace(report().tunnels['wg0'], state=state, handshake=None)
                    w.refresh()
                    self.qt.processEvents()
                    self.qt.processEvents()
                    self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(), 0)
                    self.assertEqual(w.metrics['link'][0].text(), state)
