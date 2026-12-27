"""Beta 18 regressions using only local, synthetic inputs."""
import csv
from dataclasses import replace
import os
from pathlib import Path
import socket
import sqlite3
import ssl
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from linkwatch import discovery, startup, threats
from linkwatch.core import Event, Settings, Store, export_csv, search_events
from linkwatch.eventinfo import Association, event_message, explanation, kernel_peer, parse_association
from linkwatch.systemtools import session_time
from linkwatch.wifi_access import Choice
from linkwatch.wireless import Wireless
from test_wifi import sample


class Portability(unittest.TestCase):
    def test_frozen_tls_uses_system_roots_and_honors_overrides(self):
        with (patch.object(threats.sys, 'frozen', True, create=True),
              patch.object(ssl, 'get_default_verify_paths', return_value=SimpleNamespace(cafile=None)) as paths,
              patch.object(ssl, 'create_default_context') as context,
              patch.dict(os.environ, {}, clear=True)):
            for file in ('/etc/ssl/certs/ca-certificates.crt', '/etc/ssl/cert.pem',
                         '/etc/pki/tls/certs/ca-bundle.crt'):
                with patch.object(Path, 'is_file', autospec=True, side_effect=lambda p: str(p)==file):
                    threats._list_context()
                    context.assert_called_once_with(cafile=file)
                    context.reset_mock()
            for key in ('SSL_CERT_FILE','SSL_CERT_DIR'):
                with patch.dict(os.environ, {key:'/invalid'}):
                    threats._list_context()
                    context.assert_called_once_with()
                    context.reset_mock()
            paths.return_value.cafile = '/system/default'
            threats._list_context()
            context.assert_called_once_with()

    def test_failure_hints_do_not_echo_user_content(self):
        for kind, hint in ((ssl.SSLCertVerificationError,'Certificate'),(ssl.SSLError,'TLS'),
                           (socket.gaierror,'DNS'),(TimeoutError,'timed out'),(OSError,'reach'),
                           (ValueError,'format')):
            message = threats._problem(kind('https://private.example/download?key=secret-value'))
            self.assertIn(hint,message)
            self.assertNotIn('private',message)
            self.assertNotIn('secret',message)

    def test_desktop_file_id_uses_the_running_image_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'applications'
            folder.mkdir()
            image = root / 'LinkWatch Test.AppImage'
            image.touch()
            app = folder / 'iruixos_linkwatch_beta.desktop'
            other = root / 'other.AppImage'
            other.touch()
            launcher = '[Desktop Entry]\nType=Application\nExec=env EXAMPLE=yes "{}" %U\n'
            alternate = folder / 'other.desktop'
            alternate.write_text(launcher.format(other))
            with patch.dict(os.environ, APPIMAGE=str(image), XDG_DATA_HOME=str(root),
                            GIO_LAUNCHED_DESKTOP_FILE=str(alternate)):
                self.assertEqual(startup.desktop_id(), startup.APP_ID)
                app.write_text(launcher.format(image))
                self.assertEqual(startup.desktop_id(), app.stem)
                app.write_text(launcher.format(image)+'Hidden=true\n')
                self.assertEqual(startup.desktop_id(), startup.APP_ID)
                app.write_text(launcher.format(other))
                self.assertEqual(startup.desktop_id(), startup.APP_ID)
                alternate.write_text(launcher.format(image))
                self.assertEqual(startup.desktop_id(), alternate.stem)


class Context(unittest.TestCase):
    def test_matching_band_and_channel_is_not_ssid_or_search_dependent(self):
        radio = sample().radio
        a,b = radio.points
        now = session_time()
        a = replace(a,seen=now-160,freq=2412)
        b = replace(b,ssid=b'Other',seen=now,freq=2412)
        radio = replace(radio,points=(a,b),active_ap=a.path,state=100)
        self.assertEqual(radio.shared_channels(now), {a.path:2,b.path:2})
        for point in (replace(b,freq=5955),replace(b,freq=2417),replace(b,seen=now-125),
                      replace(b,freq=0),replace(b,bssid=a.bssid)):
            self.assertFalse(replace(radio,points=(a,point)).shared_channels(now))
        self.assertFalse(replace(radio,state=30).shared_channels(now))

    def test_counter_and_access_point_information(self):
        row = dict(kind='hardware_error', message='rx_crc_errors: +1 (total 2); fdir_overflow: +1 (total 6)')
        self.assertEqual(event_message(row),row['message'])
        detail = event_message(row,details=True)
        for word in ('integrity','Flow Director','packet loss','cumulative'):
            self.assertIn(word,detail)
        self.assertIn('reset',explanation('hardware_reset',''))
        self.assertEqual(explanation('kernel_info','fdir_overflow: +1'), '')
        text = ('Connected to 02:00:00:00:ef:01 (on wlan0)\n\tSSID: Cafe <2>\n'
                '\tfreq: 2412\n\tsignal: -52 dBm\n\ttx bitrate: 144.4 MBit/s\n')
        evidence = parse_association(text,144)
        for word in ('BSSID 02:00:00:00:EF:01','SSID Cafe <2>','RSSI -52 dBm','2.4 GHz Ch 1','144 Mbps'):
            self.assertIn(word,evidence.describe())
        self.assertIsNone(parse_association('Not connected.',None))
        self.assertFalse(kernel_peer('wlan0: connection tracking is enabled', evidence))
        raw = 'wlan0: deauthenticating from 02:00:00:00:ef:02 (local address=02:00:00:00:ef:01)'
        self.assertNotIn('Cafe',kernel_peer(raw,evidence))
        self.assertIn('RSSI unavailable',kernel_peer(raw,evidence))
        historical = kernel_peer('wlan0: BSSID=02:00:00:00:EF:03 SSID="Roam" freq=5180 RSSI=-45 dBm')
        for word in ('SSID Roam','BSSID 02:00:00:00:EF:03','RSSI -45','5 GHz Ch 36'):
            self.assertIn(word,historical)

    def test_iw_fallback_is_passive_only_for_opted_in_observations(self):
        radio = sample().radio
        a,b = radio.points
        with patch.object(discovery.subprocess,'run',side_effect=FileNotFoundError), patch(
                'linkwatch.wifi_signal.inventory',return_value=((a,b),b.path,0)) as cache:
            self.assertIsNone(discovery.wireless_rate('wlan0'))
            cache.assert_not_called()
            self.assertEqual(discovery.wireless_rate('wlan0',True),(None,Association.point(b)))
            cache.assert_called_once()

    def test_existing_database_search_and_export_keep_the_raw_message(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'events.sqlite'
            db = sqlite3.connect(path)
            db.execute('CREATE TABLE events(id INTEGER PRIMARY KEY, adapter TEXT, boot TEXT, timestamp REAL, '
                       'source TEXT, severity TEXT, kind TEXT, message TEXT, cursor TEXT, monotonic REAL, '
                       'UNIQUE(adapter,cursor))')
            db.execute("INSERT INTO events VALUES(1,'wlan0','boot',2,'kernel','info','kernel_info','prior',NULL,1)")
            db.commit()
            db.close()
            store = Store(path)
            try:
                self.assertEqual(store.query('wlan0')[0]['ap_info'],'')
                text = 'wlan0: associated'
                note = Association('02:00:00:00:00:01','North Café',-54,2412).describe()
                store.add(Event('wlan0','boot',3,'kernel','info','kernel_info',text,ap_info=note))
                rows = search_events(path, ('wlan0',None,None,None,'CAFÉ'),Settings(),lambda:False)
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['message'],text)
                self.assertIn('RSSI -54 dBm',event_message(rows[0]))
                self.assertEqual(len(store.query('wlan0', search='02:00:00:00:00:01')),1)
                export = path.with_suffix('.csv')
                self.assertEqual(export_csv(export,store.export_rows('wlan0')),2)
                with export.open() as stream:
                    item = next(csv.DictReader(stream))
                    self.assertEqual((item['message'],item['access_point']),(text,note))
            finally:
                store.close()


os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from test_multimonitor import dashboard, report, settings
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


@unittest.skipIf(QApplication is None,'Needs Qt')
class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def test_event_and_activity_filters_reset_the_model(self):
        with dashboard(self.qt,settings()) as demo:
            w = demo.window
            defaults = w.filter_args()
            self.assertTrue(w.event_reset.isHidden())
            w.show_vpn_history()
            self.assertTrue(w.event_reset.isVisible())
            w.severity.setCurrentIndex(2)
            w.search.setText('example')
            self.assertIn('Search',w.event_reset.toolTip())
            w.event_reset.click()
            self.assertEqual(w.filter_args(),defaults)
            self.assertTrue(w.event_reset.isHidden())
            a = w.activity
            w.tabs.setCurrentWidget(a)
            a.search.setText('example')
            a.family.setCurrentIndex(1)
            a.protocol.setCurrentIndex(1)
            a.scope.setCurrentIndex(1)
            a.hide_loopback.setChecked(True)
            self.assertTrue(a.filter_reset.isVisible())
            self.assertTrue(a.model.hide_loopback)
            a.filter_reset.click()
            self.assertFalse(a.model.hide_loopback or a.model.family or a.model.query or a.model.protocol)
            self.assertEqual(a.scope.currentData(),'all')
            self.assertTrue(a.filter_reset.isHidden())
            for choice,reset in ((w.overview.filter,w.overview.filter_reset),(w.outage_scope,w.outage_reset),
                                 (a.usage.period,a.usage.filter_reset)):
                choice.setCurrentIndex(1)
                self.assertFalse(reset.isHidden())
                reset.click()
                self.assertEqual(choice.currentIndex(),0)
                self.assertTrue(reset.isHidden())

    def test_lists_and_general_shortcuts_without_firewall(self):
        with dashboard(self.qt,replace(settings(),firewall_enabled=False)) as demo:
            w = demo.window
            w.resize(840,680)
            w._accept_network(report())
            self.qt.processEvents()
            inspector = w.trace.inspector
            self.assertFalse(hasattr(w, 'lists_button'))
            for button in (inspector.wifi,inspector.router,inspector.edit_ip):
                self.assertTrue(button.isVisible() and button.isEnabled())
            w.tabs.setCurrentWidget(w.activity)
            with patch.object(w,'open_preferences') as opened:
                w.activity.lists_button.click()
                opened.assert_called_once_with(lists=True)
            self.assertTrue(w.activity.lists_button.isVisible() and w.activity.refresh_lists.isVisible())

    def test_short_popups_and_wireless_highlights_keep_all_rows(self):
        radio = sample().radio
        a,b = radio.points
        b = replace(b,freq=a.freq,seen=session_time(),ssid=b'Guest')
        radio = replace(radio,points=(replace(a,seen=session_time()),b))
        for theme in ('The Developer','Dark'):
            with dashboard(self.qt,replace(settings(),theme=theme)) as demo, patch.object(
                    Wireless,'read',return_value=(radio,)):
                w = demo.window
                w.trace.inspector.wifi.click()
                p = w.wifi_window
                for _ in range(125):
                    if not p.job.isActive():
                        break
                    QTest.qWait(15)
                self.assertFalse(p.job.isActive())
                p.resize(705,492)
                for selector in (p.repeat,p.band,p.units):
                    selector.showPopup()
                    self.qt.processEvents()
                    view = selector.view()
                    self.assertFalse(view.verticalScrollBar().isVisible())
                    self.assertFalse(view.horizontalScrollBar().isVisible())
                    last = view.visualRect(selector.model().index(selector.count()-1,0))
                    self.assertLess(last.bottom(),view.viewport().height())
                    selector.hidePopup()
                selected = p._selected()
                p.overlap.click()
                self.assertEqual(p._selected(),selected)
                self.assertEqual(p.model.shared[b.path],2)
                p.search.setText('guest')
                self.assertEqual(p.model.rowCount(),1)
                self.assertIn('2 APs share this channel',p.info.text())
                self.assertTrue(p.filter_reset.isVisible())
                p.filter_reset.click()
                self.assertFalse(p.filter_reset.isVisible())
                self.assertTrue(p.overlap.isChecked())
                self.assertEqual(p.model.rowCount(),2)
                p.close()

    def test_monitored_access_point_actions_roaming_and_privacy(self):
        target = sample()
        a,b = target.radio.points
        with dashboard(self.qt,settings()) as demo:
            w = demo.window
            watch = w.watches['wlan0']
            watch.wifi_started = session_time()
            w._wifi_seen(watch,Association.point(a))
            w._wifi_seen(watch,Association.point(replace(a,dbm=-46)))
            w._wifi_seen(watch,Association.point(b))
            w._wifi_action(Choice('Connect',target),'Connected','',a)
            rows = w.store.query('wlan0',source='wifi')
            self.assertEqual([row['kind'] for row in rows],['wifi_action','wifi_roam','wifi_connected'])
            for row in rows[:2]:
                for expected in (a.bssid,b.bssid,'RSSI','SSID'):
                    self.assertIn(expected,row['ap_info'])
            self.assertIn('-46 dBm',rows[1]['ap_info'])
            w.settings = replace(w.settings,log_wifi=False)
            w._wifi_action(Choice('Connect',target),'Connected','',a)
            self.assertEqual(len(w.store.query('wlan0',source='wifi')),3)
            self.assertIsNone(w._recent_ap(watch))
