"""Offscreen checks of dashboard layout, appearance and interaction."""
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    from linkwatch import app
    from linkwatch.appearance import ACCENTS
    from linkwatch.brandcredit import BrandCredit
    from linkwatch.core import Event, Settings, Snapshot, Store
    from linkwatch.discovery import Adapter, inventory_signature
    from linkwatch.neighbors import NeighborSnapshot
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, 'PySide6 is required for widget tests')
class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        device = Adapter('enp6s0', 'test-adapter', 'Intel Corporation 82599 10 Gigabit Network Connection', True, False)
        self.adapters = {device.name: device}
        settings = Settings(interface=device.name, adapter_id=device.identity, notifications=False,
                            reviewed_adapter=device.identity, reviewed_inventory=inventory_signature(self.adapters))
        current = Snapshot(device.name, state='UP', speed=10000, driver='ixgbe')
        neighbors = patch.object(app, 'collect_neighbors', return_value=NeighborSnapshot(
            device.name, status='No advertisements'))
        neighbors.start()
        self.addCleanup(neighbors.stop)
        with (patch.object(app.MainWindow, 'read_current', return_value=current),
              patch.object(app.JournalReader, 'start'), patch.object(app.MainWindow, 'tick_hardware'),
              patch.object(app.Settings, 'save'), patch.object(app.QSystemTrayIcon, 'show'),
              patch.object(app, 'TrafficClassifier') as classifier):
            classifier.return_value.status = ''
            self.window = app.MainWindow(settings, Store(Path(temp.name) / 'test.sqlite'), 'test-boot', self.adapters)
        self.window.timer.stop()
        self.window.refresh_timer.stop()
        self.window.show()
        self.qt.processEvents()
        self.addCleanup(self.dispose)

    def dispose(self):
        self.window.hide()
        self.window.shutdown()
        self.window.deleteLater()
        self.qt.processEvents()

    def test_adapter_header_uses_available_space(self):
        title = self.window.adapter_title
        name = self.window.friendly_name()
        self.window.resize(1160, 846)
        self.qt.processEvents()
        self.assertEqual(title.text(), name)
        self.assertGreaterEqual(title.contentsRect().width(), title.fontMetrics().horizontalAdvance(name))
        self.assertLessEqual(title.height(), 2 * title.fontMetrics().height())
        self.assertLess(title.geometry().right(), self.window.prefs.geometry().left())
        self.assertNotIn(name, self.window.adapter_info.text())
        wide = title.width()
        self.window.resize(850, 680)
        self.qt.processEvents()
        self.assertLess(title.width(), wide)
        title.setText('enp6s0 (' + 'Long custom adapter alias ' * 5 + '<end>)')
        self.qt.processEvents()
        self.assertLess(title.width(), title.fontMetrics().horizontalAdvance(title.text()))
        self.assertIn('&lt;end&gt;', title.toolTip())
        self.assertEqual(title.accessibleName(), title.text())
        self.assertFalse(title.wordWrap())
        self.assertTrue(self.window.prefs.isVisible())
        self.assertLessEqual(self.window.width(), 850)

    def test_credit_animation_and_reduced_motion(self):
        credit = self.window.brand_credit
        self.window.prefs.setFocus()
        with patch.object(BrandCredit, 'allows_motion', return_value=True):
            self.qt.sendEvent(credit, QEvent(QEvent.Type.Leave))
            self.qt.sendEvent(credit, QEvent(QEvent.Type.Enter))
            self.assertEqual(credit.lid.endValue(), 1.)
            credit.lid.setCurrentTime(credit.lid.duration())
            box = credit.rect()
            box.setWidth(4 + credit.box_size)
            opened = credit.grab(box).toImage()
            self.qt.sendEvent(credit, QEvent(QEvent.Type.Leave))
            credit.lid.setCurrentTime(credit.lid.duration())
            self.assertEqual(credit.lid.currentValue(), 0.)
            self.assertNotEqual(opened, credit.grab(box).toImage())
            credit.setFocus()
            self.qt.processEvents()
            self.assertEqual(credit.lid.endValue(), 1.)
        with patch.object(BrandCredit, 'allows_motion', return_value=False):
            credit.update_lid()
            self.assertEqual(credit.lid.currentValue(), 0.)

    def test_credit_activation_and_dashboard_accents(self):
        credit = self.window.brand_credit
        with patch('linkwatch.brandcredit.QDesktopServices.openUrl', return_value=True) as launch:
            self.window.settings = replace(self.window.settings, theme='Dark', accent='Tangerine')
            self.window.apply_theme()
            self.assertEqual(credit.accent.name(), ACCENTS['Tangerine'][0])
            self.assertEqual(self.window.banner.accent.name(), ACCENTS['Tangerine'][1])
            launch.assert_not_called()
            QTest.mouseClick(credit, Qt.MouseButton.LeftButton)
            QTest.keyClick(credit, Qt.Key.Key_Return)
            QTest.keyClick(credit, Qt.Key.Key_Space)
            self.assertEqual([call.args[0].toString() for call in launch.call_args_list],
                             ['https://iruixos.com'] * 3)

    def test_appearance_preferences_preserve_monitor_and_history(self):
        w = self.window
        w.graph.push((12.5, 7.5))
        samples = tuple(w.graph.samples)
        revision = w.store.revision
        saved_file = self.profile / 'settings.json'

        def choose(theme, result):
            def edit(dialog):
                dialog.theme.setCurrentText(theme)
                return result
            with patch.object(app.SettingsDialog, 'exec', edit):
                w.open_preferences()

        with (patch.object(app, 'discover', return_value=self.adapters),
              patch.object(w, 'tick_hardware'), patch.object(w, 'start_monitor') as restart,
              patch.object(w.journal, 'stop') as stop,
              patch('linkwatch.core.config_dir', return_value=self.profile)):
            choose('Aero', QDialog.DialogCode.Rejected)
            self.assertEqual(w.settings.theme, 'Dark')
            self.assertFalse(saved_file.exists())
            for name in ('Retro Terminal', 'Aero', 'Vapourwave', 'Dark'):
                choose(name, QDialog.DialogCode.Accepted)
                self.assertEqual(w.settings.theme, name)
                self.assertEqual(Settings.load(saved_file), w.settings)
                self.assertEqual(tuple(w.graph.samples), samples)
                self.assertEqual(w.store.revision, revision)
            restart.assert_not_called()
            stop.assert_not_called()

    def test_traffic_layout_save_cancel_and_classification_gaps(self):
        w = self.window
        current = w.current
        before = replace(current, counters={'rx_bytes': 100, 'tx_bytes': 100})
        w.previous = before
        after = replace(before, mono=before.mono + 2, wall=before.wall + 2,
                        counters={'rx_bytes': 500100, 'tx_bytes': 250100})
        reading = w.traffic_classifier.sample.return_value
        reading.local, reading.internet, reading.status = (.6, .3), (1.2, .5), ''
        with (patch.object(w, 'check_inventory', return_value=False),
              patch.object(w, 'read_current', return_value=after)):
            w.poll()
        self.assertEqual(w.graph.samples[-1], ((2., 1.), (.6, .3), (1.2, .5)))

        def choose(mode, result):
            def edit(dialog):
                dialog.traffic_view.setCurrentIndex(dialog.traffic_view.findData(mode))
                return result
            with patch.object(app.SettingsDialog, 'exec', edit):
                w.open_preferences()

        history = tuple(w.graph.samples)
        with (patch.object(app, 'discover', return_value=self.adapters),
              patch.object(w, 'tick_hardware'), patch.object(w, 'start_monitor') as restart,
              patch('linkwatch.core.config_dir', return_value=self.profile)):
            choose('tabs', QDialog.DialogCode.Accepted)
            self.assertEqual(Settings.load(self.profile / 'settings.json').traffic_view, 'tabs')
            self.assertTrue(w.graph.tabs.isVisible())
            self.assertEqual([w.graph.tabs.tabText(i) for i in range(3)],
                             ['All traffic', 'Local only', 'Internet only'])
            w.graph.tabs.setCurrentIndex(1)
            self.assertIn('600.0 kb/s', w.graph.readout.text())
            w.graph.tabs.setCurrentIndex(2)
            self.assertIn('1.2 Mb/s', w.graph.readout.text())
            choose('overlay', QDialog.DialogCode.Rejected)
            self.assertEqual(w.graph.mode, 'tabs')
            choose('overlay', QDialog.DialogCode.Accepted)
            self.assertFalse(w.graph.tabs.isVisible())
            self.assertEqual(tuple(w.graph.samples), history)
            restart.assert_not_called()

        reading.local, reading.internet, reading.status = None, None, 'Counter unavailable'
        with (patch.object(w, 'check_inventory', return_value=False),
              patch.object(w, 'read_current', return_value=replace(after, mono=after.mono + 2, wall=after.wall + 2))):
            w.poll()
        self.assertEqual(w.graph.samples[-1], ((0., 0.), None, None))
        self.assertEqual(w.graph.notice.text(), 'Counter unavailable')

    def test_branded_banner_renders_at_both_sizes(self):
        banner = self.window.banner
        self.assertEqual(banner.accessibleName(), 'iruixos LinkWatch')
        self.assertTrue(all(svg.isValid() for svg in (banner.mark, banner.wordmark, banner.illustration)))
        heights = []
        for width, height in ((850, 680), (1160, 846)):
            self.window.resize(width, height)
            self.qt.processEvents()
            heights.append(banner.height())
            self.assertEqual(banner.width(), self.window.centralWidget().viewport().width())
            image = banner.grab().toImage()
            # The magenta-to-orange rule reaches both sides of the rendered banner.
            left = image.pixelColor(2, image.height() - 2)
            right = image.pixelColor(image.width() - 3, image.height() - 2)
            self.assertGreater(left.blue(), right.blue())
            self.assertLess(left.green(), right.green())
        self.assertLess(*heights)

    def test_banner_leaves_room_for_history_and_selected_details(self):
        w = self.window
        w.resize(1160, 846)
        w.store.add(Event(w.settings.interface, w.boot, 100, 'monitor', 'info', 'monitor', 'Test event'))
        w.refresh_table()
        self.qt.processEvents()
        self.assertFalse(w.detail.isVisible())
        self.assertGreaterEqual(w.table.viewport().height(), w.table.rowHeight(0) * 2)
        self.assertEqual(w.centralWidget().verticalScrollBar().maximum(), 0)
        w.table.selectRow(0)
        self.qt.processEvents()
        self.assertTrue(w.detail.isVisible())
        self.assertIn(w.displayed_rows[0]['message'], w.detail.toPlainText())
        w.table.clearSelection()
        w.resize(850, 680)
        self.qt.processEvents()
        self.assertFalse(w.detail.isVisible())
        self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(), 0)
        self.assertGreater(w.centralWidget().verticalScrollBar().maximum(), 0)
