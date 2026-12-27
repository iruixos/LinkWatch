"""Offline Wi-Fi integration with the real dashboard and native Qt widgets."""
from contextlib import ExitStack
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import os
from threading import Event
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog
    from linkwatch import wifi_access
    from linkwatch.wifi import ROOT, WifiError
    from linkwatch.wifi_access import Choice, Network
    from linkwatch.wifi_editor import DistanceDialog, WifiEditor, WifiReview
    from linkwatch.wifiview import band_colour
    from test_multimonitor import dashboard, settings
    from test_wifi import A, B, MAC, sample
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, 'Requires Qt')
class WifiInterface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.client = stack.enter_context(patch.object(wifi_access, '_tool', side_effect=AssertionError('unexpected system request')))
        self.target = sample()
        self.radio = self.target.radio
        self.other = replace(self.radio, path=ROOT+'/Devices/4', name='wifi2', active_ap='/', profile='/',
                             connection='/', state=30, points=())
        self.read = stack.enter_context(patch.object(Network, 'read', return_value=(self.radio, self.other)))
        self.scan = stack.enter_context(patch.object(Network, 'scan', return_value=(self.radio, self.other)))
        stack.enter_context(patch('linkwatch.wifiview.capabilities', side_effect=lambda radios, cancel: radios))
        self.review = stack.enter_context(patch.object(Network, 'target', return_value=self.target))
        self.write = stack.enter_context(patch.object(Network, 'apply', return_value='Verified'))
        self.w = stack.enter_context(dashboard(self.qt, settings())).window
        self.w.resize(900, 700)
        self.qt.processEvents()

    def wait(self):
        for _ in range(150):
            self.qt.processEvents()
            if not self.page.job.isActive():
                return
            QTest.qWait(14)
        self.fail('Wi-Fi request did not finish')

    def open(self):
        self.w.tabs.setCurrentWidget(self.w.overview)
        self.w.overview.wifi.click()
        self.page = self.w.wifi_window
        self.wait()
        self.assertTrue(self.page.isVisible())
        return self.page

    def test_vendor_column_and_channel_advice_follow_the_selected_bssid(self):
        a, b = self.radio.points
        a = replace(a, ssid=b'Studio', bssid='9C:05:D6:01:23:04', freq=6935, dbm=-30)
        b = replace(b, ssid=b'Studio', bssid='00:03:93:01:02:04', freq=6935, dbm=-40)
        hidden = replace(a, path=A+'8', ssid=b'', bssid='A2'+a.bssid[2:])
        distant = replace(b, path=B+'9', bssid='00:03:93:01:02:05', dbm=-90)
        r = replace(self.radio, points=(a,b,hidden,distant), frequencies=frozenset((6935, 5975, 6055)))
        self.read.return_value = (r, self.other)
        with patch('linkwatch.wifi_vendor.registry', return_value={'9C05D6': 'Ubiquiti', '000393': 'Apple'}):
            p = self.open()
            p.resize(1080,635)
            self.qt.processEvents()
            self.assertEqual(p.model.headerData(8, Qt.Orientation.Horizontal), 'Vendor')
            self.assertFalse(p.table.isColumnHidden(8))
            self.assertEqual(p.table.horizontalScrollBar().maximum(), 0)
            self.assertEqual(p.model.index(0,8).data(), 'Ubiquiti')
            self.assertEqual(p.model.index(2,8).data(), 'Local')
            self.assertIn('Try channel 5', p.advice.text())
            self.assertFalse(p.model.shared)
            p.overlap.click()
            self.assertEqual(p.model.shared, {a.path: 2, b.path: 2})
            p.table.sortByColumn(8, Qt.SortOrder.AscendingOrder)
            self.assertEqual(p.proxy.index(0,8).data(), 'Apple')
            p.search.setText('ubiQUiti')
            self.assertEqual(p.proxy.rowCount(), 1)
            self.assertIn('Try channel 5', p.advice.text())
            p.search.setText('Hidden network')
            self.assertIn('Likely shares a radio with Studio', p.advice.text())
            self.assertNotIn('Try channel', p.advice.text())
            p.search.clear()
            self.qt.processEvents()
            index = p.proxy.mapFromSource(p.model.index(1,0))
            QTest.mouseClick(p.table.viewport(), Qt.MouseButton.LeftButton,
                             pos=p.table.visualRect(index).center())
            self.assertEqual(p._selected(), b)
            self.assertIn('Try channel 5', p.advice.text())
            self.assertIn('1 → 0', p.advice.text())
            self.assertEqual(len({band_colour(band,p.colors) for band in ('2.4 GHz','5 GHz','6 GHz','60 GHz')}),4)
            p.interfaces.setCurrentIndex(1)
            self.assertFalse(p.advice.isVisible())
            self.assertFalse(p.model.shared)
            self.scan.assert_not_called()
            self.write.assert_not_called()

    def test_no_automatic_operation_interface_switch_and_refresh(self):
        self.assertIsNone(self.w.wifi_window)
        self.read.assert_not_called()
        p = self.open()
        self.scan.assert_not_called()
        self.assertEqual(p.interfaces.count(), 2)
        self.assertEqual(p.radio, self.radio)
        self.assertEqual(p._selected().path, A)
        self.assertEqual(p.connect_button.text(), 'Disconnect…')
        p.interfaces.setCurrentIndex(1)
        self.assertEqual(p.radio, self.other)
        self.assertIsNone(p._selected())
        self.assertFalse(p.connect_button.isEnabled())
        p.reload.click()
        self.wait()
        self.assertEqual(p.radio.name, 'wifi2')
        self.w.open_wifi('wlan0')
        self.assertEqual(p.radio, self.radio)
        self.scan.assert_not_called()
        self.client.assert_not_called()
        self.write.assert_not_called()

    def test_bssid_filter_and_signal_history_survive_resort_then_clear_on_close(self):
        p = self.open()
        p.search.setText(MAC.replace(':', '').lower())
        self.assertEqual(p._selected().path, B)
        self.assertEqual(p.connect_button.text(), 'Connect…')
        p.same.click()
        self.assertEqual(p.proxy.rowCount(), 2)
        p.band.setCurrentIndex(2)
        self.assertEqual(p.proxy.rowCount(), 1)
        p.band.setCurrentIndex(0)
        second = self.target.point
        moved = replace(second, signal=14, seen=second.seen+1)
        self.scan.return_value = (replace(self.radio, points=(moved, self.radio.current)),)
        p.scan.click()
        self.wait()
        self.assertEqual(p._selected().bssid, MAC)
        self.assertEqual(p.plot.values, (85, 14))
        self.scan.assert_called_once_with(self.radio)
        p.close()
        self.assertFalse(p.history)
        self.assertFalse(p.devices)
        self.assertFalse(p.model.rows)
        self.assertEqual(p.plot.values, ())
        self.assertIsNone(p.same_ssid)
        self.assertEqual(p.search.text(), '')

    def test_display_modes_sort_missing_last_without_losing_selection_or_scanning(self):
        a,b = self.radio.points
        c = replace(b,path=B+'8',bssid='02:16:11:A3:8F:22',signal=94)
        measured = replace(self.radio, points=(replace(a,dbm=-31),replace(b,dbm=-56),c))
        self.read.return_value=(measured,)
        p=self.open()
        self.assertEqual(p.units.currentData(),'percent')
        self.assertIn('53%',p.link.text())
        p.units.setCurrentIndex(p.units.findData('dbm'))
        self.assertEqual(p._selected().path,A)
        self.assertEqual(self.w.settings.wifi_signal,'dbm')
        self.assertIn('-31 dBm',p.link.text())
        self.assertIn('-31 dBm',p.info.text())
        self.assertNotIn('%',p.info.text())
        self.assertEqual(p.plot.power,(-31,))
        self.assertEqual([p.proxy.index(i,2).data() for i in range(3)],['-31 dBm','-56 dBm','— dBm'])
        p.table.sortByColumn(2,Qt.SortOrder.AscendingOrder)
        self.assertEqual([p.proxy.index(i,2).data() for i in range(3)],['-56 dBm','-31 dBm','— dBm'])
        p.table.selectRow(0)
        p.units.setCurrentIndex(p.units.findData('both'))
        self.assertEqual(self.w.settings.wifi_signal,'both')
        self.assertEqual(p._selected().path,B)
        self.assertIn('85% · -56 dBm',p.info.text())
        self.assertIn('53% · -31 dBm',p.link.text())
        self.assertIn('dBm',p.plot.accessibleName())
        p.close()
        p=self.open()
        self.assertEqual(p.units.currentData(),'both')
        self.scan.assert_not_called()
        self.write.assert_not_called()
        self.client.assert_not_called()

    def test_distance_sort_units_missing_and_age_keep_selection(self):
        a, b = self.radio.points
        c = replace(b,path=B+'7',bssid='02:16:11:A3:8F:22',signal=91)
        measured = replace(self.radio,points=(replace(a,dbm=-41),replace(b,dbm=-78),c))
        self.read.return_value=(measured,)
        p = self.open()
        self.assertEqual(p.distance_unit,'m')
        self.assertIn('RSSI -41 dBm',p.info.text())
        self.assertFalse(p.table.isColumnHidden(7))
        self.assertEqual(p.table.horizontalHeader().visualIndex(7),3)
        p.units.setCurrentIndex(p.units.findData('dbm'))
        self.assertEqual(p.model.headerData(2,Qt.Orientation.Horizontal),'RSSI')
        p.units.setCurrentIndex(p.units.findData('both'))
        self.assertIn('RSSI',p.model.headerData(2,Qt.Orientation.Horizontal))
        p.table.sortByColumn(7,Qt.SortOrder.AscendingOrder)
        self.assertEqual([p.proxy.index(i,1).data() for i in range(3)], [a.bssid,b.bssid,c.bssid])
        p.table.sortByColumn(7,Qt.SortOrder.DescendingOrder)
        self.assertEqual([p.proxy.index(i,1).data() for i in range(3)], [b.bssid,a.bssid,c.bssid])
        self.assertEqual(p.proxy.index(2,7).data(),'—')
        self.assertEqual(p._selected().bssid,a.bssid)
        self.assertTrue(p.proxy.index(0,7).data().endswith(' m'))
        p.set_distance('ft')
        self.assertTrue(p.proxy.index(0,7).data().endswith(' ft'))
        self.assertIn(' ft',p.info.text())
        with patch('linkwatch.wifiview.session_time',return_value=max(a.seen,b.seen)+121):
            p._ages()
            self.assertEqual([p.proxy.index(i,7).data() for i in range(3)], ['—']*3)
            self.assertIn('Scan again',p.info.text())
        p.set_distance('off')
        self.assertTrue(p.table.isColumnHidden(7))
        self.assertEqual(p.table.horizontalHeader().sortIndicatorSection(),2)
        self.assertNotIn('Est. distance',p.info.text())
        self.scan.assert_not_called()
        self.write.assert_not_called()

    def test_calibration_converts_units_rejects_bad_or_old_input_and_keeps_reference(self):
        a,b = self.radio.points
        point = replace(a,dbm=-55.25)
        p = self.open()
        d = DistanceDialog(p,point,None)
        d.basis.setCurrentIndex(d.basis.findData('calibrate'))
        for invalid in ('', '1 m', 'nan', '-1', '0', '301', '1e2'):
            d.known.setText(invalid)
            self.assertFalse(d.next.isEnabled(),invalid)
        d.known.setText('3,048')
        self.assertTrue(d.next.isEnabled())
        d.units.setCurrentIndex(d.units.findData('ft'))
        self.assertEqual(d.suffix.text(),'Distance (ft)')
        self.assertAlmostEqual(float(d.known.text()),10)
        self.assertIn('≈ 10 ft',d.preview.text())
        self.assertAlmostEqual(d.calibration.metres,3.048)
        self.assertEqual(d.calibration.dbm,-55.25)
        with patch('linkwatch.wifi_editor.session_time',return_value=a.seen+31):
            d.next.click()
            self.assertFalse(d.next.isEnabled())
            self.assertEqual(d.result(),QDialog.DialogCode.Rejected)
            self.assertIn('expired',d.hint.text())
        d.reject()
        for unavailable in (b, replace(point, seen=-1),replace(point, freq=58320),None):
            d = DistanceDialog(p,unavailable,None)
            self.assertEqual(d.basis.findData('calibrate'),-1)
            self.assertTrue(d.next.isEnabled())
            d.reject()

    def test_distance_dialog_cancel_save_removal_restart_and_automatic_scan_pause(self):
        a,b = self.radio.points
        measured = replace(self.radio,points=(replace(a,dbm=-53),replace(b,dbm=-71)))
        self.read.return_value=self.scan.return_value=(measured,)
        p = self.open()
        p.repeat.setCurrentIndex(p.repeat.findData(5))
        p.scan.click()
        self.wait()

        def set_feet(d):
            self.assertFalse(p.timer.isActive())
            self.assertFalse(p.export.isEnabled())
            d.units.setCurrentIndex(d.units.findData('ft'))
            d.basis.setCurrentIndex(d.basis.findData('calibrate'))
            d.known.setText('12')
            d.next.click()
            return d.result()

        with patch.object(DistanceDialog,'exec',set_feet):
            p._distance()
        self.assertTrue(p.timer.isActive())
        self.assertEqual(p.timer.interval(),5000)
        self.assertEqual(p.distance_unit,'ft')
        self.assertEqual(self.w.settings.wifi_distance,'ft')
        self.assertEqual(len(p.references),1)
        self.assertIn('≈ 12 ft',p.info.text())
        self.assertIn('Calibrated',p.info.text())
        self.assertEqual(p._selected().path,A)
        self.assertEqual(p.model.index(0,7).data(),'≈ 12 ft')
        p.scan.click()
        def cancel(d):
            self.assertEqual(d.basis.currentData(),'keep')
            d.units.setCurrentIndex(d.units.findData('off'))
            return QDialog.DialogCode.Rejected
        with patch.object(DistanceDialog,'exec',cancel):
            p._distance()
        self.assertTrue(p.references and p.distance.isEnabled())
        self.assertEqual(p.distance_unit,'ft')
        def reset(d):
            d.basis.setCurrentIndex(d.basis.findData('auto'))
            d.next.click()
            return d.result()
        with patch.object(DistanceDialog,'exec',reset):
            p._distance()
        self.assertFalse(p.references)
        self.assertIn('Indoor model',p.info.text())
        with patch.object(DistanceDialog,'exec',set_feet):
            p._distance()
        self.assertTrue(p.references)
        p.close()
        self.assertFalse(p.references)
        p=self.open()
        self.assertEqual(p.distance_unit,'ft')
        self.assertFalse(p.references)
        self.assertIn('Indoor model',p.info.text())
        self.scan.assert_called_once()
        self.write.assert_not_called()
        self.client.assert_not_called()

    def test_export_snapshot_uses_filtered_proxy_order_and_pauses_timer(self):
        p=self.open()
        self.assertTrue(p.export.isEnabled())
        p.repeat.setCurrentIndex(p.repeat.findData(5))
        p.scan.click()
        self.wait()
        self.assertTrue(p.timer.isActive())
        with TemporaryDirectory() as folder:
            path=Path(folder)/'wireless.csv'
            def accept(dialog):
                self.assertFalse(p.timer.isActive())
                self.assertFalse(p.export.isEnabled())
                self.assertEqual(dialog.defaultSuffix(),'csv')
                self.assertEqual(dialog.acceptMode(),QFileDialog.AcceptMode.AcceptSave)
                dialog.selectFile(str(path))
                return QDialog.DialogCode.Accepted
            with patch.object(QFileDialog,'exec',accept):
                p.export.click()
                self.assertTrue(p.timer.isActive())
                self.assertEqual(p.timer.interval(),5000)
                self.assertIn('Saved 2',p.status.text())
                with path.open() as data:
                    self.assertEqual([r['bssid'] for r in csv.DictReader(data)],[MAC,self.radio.current.bssid])
                self.assertEqual(path.stat().st_mode&0o777,0o600)
                p.table.sortByColumn(2,Qt.SortOrder.AscendingOrder)
                p.export.click()
                with path.open() as data:
                    self.assertEqual([r['bssid'] for r in csv.DictReader(data)],[self.radio.current.bssid,MAC])
                p.search.setText(MAC)
                p.export.click()
                with path.open() as data:
                    self.assertEqual([r['bssid'] for r in csv.DictReader(data)],[MAC])
                p.search.setText('Nothing to see')
                self.assertFalse(p.export.isEnabled())
            p.search.clear()
            with patch.object(QFileDialog,'exec',return_value=QDialog.DialogCode.Rejected), \
                    patch('linkwatch.wifiview.QSaveFile') as writer:
                p.export.click()
                writer.assert_not_called()
            self.assertTrue(p.timer.isActive())
            with patch.object(QFileDialog,'exec',accept),patch.object(QFileDialog,'selectedFiles',
                    return_value=[str(path/'not-a-directory.csv')]):
                p.export.click()
                self.assertIn('Could not save',p.status.text())
                self.assertTrue(path.is_file())
        self.scan.assert_called_once()
        self.write.assert_not_called()
        self.client.assert_not_called()

    def test_repeat_is_explicit_and_stops_on_cancel_switch_error_minimize_and_close(self):
        p = self.open()
        self.assertEqual([p.repeat.itemData(i) for i in range(p.repeat.count())],[0,5,15,30,60])
        p.repeat.setCurrentIndex(p.repeat.findData(5))
        self.assertFalse(p.timer.isActive())
        self.scan.assert_not_called()
        p.scan.click()
        self.wait()
        self.assertTrue(p.timer.isActive())
        self.assertEqual(p.scan.text(), 'Stop scans')
        self.assertEqual(p.timer.interval(),5000)
        self.assertEqual(p.timer.timerType(),Qt.TimerType.PreciseTimer)
        p.scan.click()
        self.assertFalse(p.timer.isActive())
        p.scan.click()
        self.wait()
        p.interfaces.setCurrentIndex(1)
        self.assertFalse(p.timer.isActive())
        p.interfaces.setCurrentIndex(0)
        p.scan.click()
        self.wait()
        p.showMinimized()
        self.qt.processEvents()
        self.assertFalse(p.timer.isActive())
        p.showNormal()
        self.scan.side_effect = WifiError('Temporarily unavailable')
        p.scan.click()
        self.wait()
        self.assertIn('Temporarily', p.status.text())
        self.assertFalse(p.timer.isActive())
        p.close()
        self.assertFalse(p.timer.isActive() or p.ticker.isActive())

    def test_inflight_scan_results_discarded_on_hide(self):
        p = self.open()
        release = Event()
        self.addCleanup(release.set)
        def slow(radio):
            release.wait(2)
            return (radio,)
        self.scan.side_effect = slow
        p.scan.click()
        self.assertTrue(p.job.isActive())
        self.assertFalse(p.interfaces.isEnabled())
        p.close()
        self.assertTrue(p.cancel.is_set())
        release.set()
        self.wait()
        self.assertFalse(p.history or p.devices)
        self.write.assert_not_called()

    def test_named_network_must_pass_two_reviews_and_explicit_final_click(self):
        p = self.open()
        p.table.selectRow(0)
        def editor(w):
            self.assertIsInstance(w, WifiEditor)
            w.next.click()
            return w.result()
        with patch.object(WifiEditor, 'exec', editor), \
                patch.object(WifiReview, 'exec', return_value=QDialog.DialogCode.Rejected) as review:
            p.connect_button.click()
            self.wait()
            self.assertEqual(self.review.call_args.args, (self.radio, self.target.point))
            review.assert_called_once()
            self.write.assert_not_called()
        with patch.object(WifiEditor, 'exec', editor), \
                patch.object(WifiReview, 'exec', return_value=QDialog.DialogCode.Accepted):
            p.connect_button.click()
            self.wait()
        self.write.assert_called_once_with(Choice('Connect', self.target, self.target.profiles[0]))
        self.assertFalse(p.mutating)
        self.assertEqual(p.status.text(), 'Verified')

    def test_disconnect_only_the_current_bssid_and_cancel_no_change(self):
        p = self.open()
        self.review.return_value = sample(active=B)
        p.table.selectRow(0)
        # Switch to a fresh inventory with B selected and active.
        self.read.return_value = (self.review.return_value.radio,)
        p.reload.click()
        self.wait()
        self.assertEqual(p.connect_button.text(), 'Disconnect…')
        with patch.object(WifiReview, 'exec', return_value=QDialog.DialogCode.Rejected) as review:
            p.connect_button.click()
            self.wait()
            self.assertFalse(self.review.call_args.kwargs['profiles'])
            review.assert_called_once()
        self.write.assert_not_called()

    def test_right_click_profile_actions_and_edit_review(self):
        p = self.open()
        index = p.proxy.index(0, 0)
        p.table.customContextMenuRequested.emit(p.table.visualRect(index).center())
        menu = p.menu
        self.assertTrue(menu.isVisible())
        self.assertEqual(menu.actions()[0].text(),'Connect…')
        self.assertIn('Edit configuration…',[a.text() for a in menu.actions()])
        menu.close()
        d = WifiEditor(p, self.target, 'Edit')
        d.show()
        d.next.click()
        self.assertIsNone(d.proposal)
        d.priority.setValue(70)
        d.auto.setChecked(False)
        d.pin.setCurrentIndex(d.pin.findData(MAC))
        d.next.click()
        proposal = d.proposal
        self.assertEqual(proposal.config.pin, MAC)
        self.assertEqual(proposal.config.priority, 70)
        r = WifiReview(p, proposal)
        r.show()
        self.qt.processEvents()
        for i in range(0, len(r.cells), 3):
            a,b,c = [x.geometry() for x in r.cells[i:i+3]]
            self.assertLess(a.right(), b.left())
            self.assertLess(b.right(), c.left())
        QTest.keyClick(r, Qt.Key.Key_Return)
        self.assertTrue(r.isVisible())
        r.reject()
        self.write.assert_not_called()

    def test_open_and_forget_extra_confirmation_and_temporary_defaults(self):
        p = self.open()
        target = sample(active=None)
        d = WifiEditor(p, target, 'Connect')
        d.profiles.setCurrentIndex(d.profiles.findData(-1))
        self.assertFalse(d.remember.isChecked())
        self.assertFalse(d.pin.isEnabled())
        d.next.click()
        self.assertFalse(d.proposal.remember)
        self.assertIsNone(d.proposal.profile)
        for proposal in (Choice('Forget', target, target.profiles[0]), Choice('Connect', sample(sec=0))):
            r = WifiReview(p, proposal)
            r.show()
            self.assertFalse(r.next.isEnabled())
            r.ack.setChecked(True)
            self.assertTrue(r.next.isEnabled())
            r.reject()
        self.write.assert_not_called()

    def test_stale_interface_and_no_profile_are_explained(self):
        p = self.open()
        self.review.side_effect = WifiError('Scan again')
        p.table.selectRow(0)
        p.connect_button.click()
        self.wait()
        self.assertIn('Scan again', p.status.text())
        self.write.assert_not_called()
        d = WifiEditor(p, replace(self.target,profiles=()), 'Edit')
        self.assertFalse(d.next.isEnabled())
        self.assertFalse(d.name.isEnabled())
        d.reject()
        self.read.side_effect = WifiError('NetworkManager is unavailable')
        p.reload.click()
        self.wait()
        self.assertIn('NetworkManager',p.status.text())
        self.assertFalse(p.scan.isEnabled() or p.edit.isEnabled())

    def test_small_windows_across_themes_and_styles(self):
        p = self.open()
        p.units.setCurrentIndex(p.units.findData('both'))
        for theme in ('Dark','The Developer','Skyline'):
            for style in ('Trace','Legacy'):
                with self.subTest(theme=theme, style=style):
                    self.w.apply_theme(theme,ui_style=style)
                    p.resize(705,492)
                    self.qt.processEvents()
                    self.assertGreater(p.search.width(),90)
                    self.assertGreater(p.table.columnWidth(0),95)
                    self.assertGreater(p.table.viewport().height(),55)
                    self.assertLess(p.scan.geometry().right(),p.width())
                    self.assertTrue(p.table.isColumnHidden(6))
                    self.assertTrue(p.edit.isVisible())
                    self.assertTrue(p.export.isVisible())
                    self.assertLess(p.copy.geometry().right(),p.export.x())
                    self.assertLess(p.export.geometry().right(),p.forget.x())
        self.w.hide()
        self.assertFalse(p.isVisible())
        self.assertFalse(p.history)
