"""Offline Wi-Fi integration with the real dashboard and native Qt widgets."""
from contextlib import ExitStack
from dataclasses import replace
import os
from threading import Event
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    from linkwatch import wifi_access
    from linkwatch.wifi import ROOT, WifiError
    from linkwatch.wifi_access import Choice, Network
    from linkwatch.wifi_editor import WifiEditor, WifiReview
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

    def test_repeat_is_explicit_and_stops_on_cancel_switch_error_minimize_and_close(self):
        p = self.open()
        p.repeat.setCurrentIndex(1)
        self.assertFalse(p.timer.isActive())
        self.scan.assert_not_called()
        p.scan.click()
        self.wait()
        self.assertTrue(p.timer.isActive())
        self.assertEqual(p.scan.text(), 'Stop scans')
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
        self.w.hide()
        self.assertFalse(p.isVisible())
        self.assertFalse(p.history)
