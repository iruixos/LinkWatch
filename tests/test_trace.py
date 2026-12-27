"""Trace and Legacy share live state. All activity and adapter data here are synthetic."""
from contextlib import ExitStack
from dataclasses import asdict, replace
from ipaddress import ip_address
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from linkwatch.appearance import ACCENTS, TRACE_HIGHLIGHTS, UI_STYLES, appearance
from linkwatch.core import Event, Settings

from test_multimonitor import QApplication, dashboard, report, settings

if QApplication is not None:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog
    from linkwatch import app
    from linkwatch.activity import Endpoint, Inventory
    from linkwatch.activitycontroller import ViewState
    from linkwatch.header_art import branded_svg
    from linkwatch.traffic import HELPER_SETUP_STATUSES
    from linkwatch.tracegraph import Frame, scale_for
    from linkwatch.usage import observe
    from test_activity import sample
    from test_usage import flow


class StyleSettings(unittest.TestCase):
    def test_clean_profile_and_settings_use_trace_and_iruixos_dark(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            with patch('linkwatch.core.list_adapters', return_value=['eth7']):
                fresh = Settings.load(path)
            self.assertEqual((fresh.ui_style, fresh.theme, fresh.accent), ('Trace', 'Dark', 'Pink'))
            self.assertEqual(fresh.interface, 'eth7')
            self.assertFalse(path.exists())
            path.write_text('{}')
            s = Settings.load(path)
        self.assertEqual(UI_STYLES, ('Trace', 'Legacy'))
        self.assertEqual((s.ui_style, s.theme, s.theme_accent), ('Trace', 'Dark', 'Pink'))
        self.assertEqual((s.trace_traffic_view, s.traffic_view), ('tabs', 'overlay'))
        self.assertEqual((s.table_density, s.reduce_motion), ('Standard', False))

    def test_dark_palette_reserves_green_for_positive_status(self):
        colors = appearance('Dark', 'Pink')
        self.assertEqual(colors.brand, ('#f527a5', '#fb4a79', '#ff923e'))
        self.assertEqual((colors.rx, colors.tx, colors.good), ('#ff62bc', '#ff923e', '#94dbac'))
        for state in ('Up', 'UP', 'Interface up', 'Enabled', 'Connected', 'Live', 'Established', 'Listening'):
            self.assertEqual(colors.state_ink(state), colors.good)
        for state in ('Down', 'Unknown', 'Off', 'Stale', 'Disabled', 'Last observed'):
            self.assertNotEqual(colors.state_ink(state), colors.good)
        for accent in ACCENTS:
            colors = appearance('Dark', accent)
            self.assertNotEqual(colors.rx, colors.tx)
            for ink in (colors.warn, colors.bad, colors.accent, colors.selected,
                        colors.rx, colors.tx, *colors.brand):
                r, g, b = bytes.fromhex(ink[1:])
                self.assertLessEqual(g, max(r, b), (accent, ink))

    def test_beta8_profile_retains_theme_highlight_and_adapters(self):
        old = replace(settings(), theme='The Developer', developer_highlight='#b13cce',
                      aliases={'radio': 'Study'}, accent='Coral', save_adapter_usage=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            payload = asdict(old)
            for field in ('ui_style', 'trace_traffic_view', 'table_density', 'reduce_motion'):
                del payload[field]
            payload.update(theme='Dark', theme_v2='The Developer')
            path.write_text(json.dumps(payload))
            previous = path.read_bytes()
            self.assertEqual(Settings.load(path), old)
            self.assertEqual(path.read_bytes(), previous)
            for invalid in (None, 'future style', ['Legacy']):
                path.write_text(json.dumps(dict(payload, ui_style=invalid)))
                self.assertEqual(Settings.load(path), old)
                with self.assertRaises(ValueError):
                    replace(old, ui_style=invalid)

    def test_saved_legacy_has_independent_graph_and_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            s = replace(settings(), ui_style='Legacy', trace_traffic_view='overlay',
                        theme='Graphite', table_density='Compact', reduce_motion=True)
            s.save(path)
            self.assertEqual(Settings.load(path), s)
            data = json.loads(path.read_text())
            self.assertEqual((data['ui_style'], data['theme'], data['theme_v2']), ('Legacy', 'Dark', 'Graphite'))
            for invalid in ({'trace_traffic_view': 'bars'}, {'reduce_motion': 'yes'}, {'table_density': '0'}):
                with self.assertRaises(ValueError):
                    replace(s, **invalid)


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class DashboardStyles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def settle(self):
        for _ in range(4):
            self.qt.processEvents()

    def open(self, config=None, size=(1360, 906)):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.env = stack.enter_context(dashboard(self.qt, config))
        w = self.env.window
        w.resize(*size)
        self.settle()
        return w

    def step(self):
        for name, snap in self.env.current.items():
            counters = dict(snap.counters)
            counters['rx_bytes'] += 250000
            counters['tx_bytes'] += 125000
            self.env.current[name] = replace(snap, counters=counters, mono=snap.mono+2, wall=snap.wall+2)
        self.env.window.poll()
        self.env.window.refresh()
        self.settle()

    def pair(self, w):
        end = time.time()
        for age, kind, severity in [(15, 'link_down', 'critical'), (10, 'link_up', 'info')]:
            w.store.add(Event('enp5s0', w.boot, end-age, 'kernel', severity, kind,
                              'Test ' + kind, monotonic=time.monotonic()-age))
        w.focus.record_traffic(end, ((3., .5), None, None))
        w.refresh()
        self.settle()
        return next(row['id'] for row in w.trace.rows if row['kind'] == 'link_down')

    def test_trace_identity_and_status_use_the_application_colours(self):
        w = self.open()
        self.assertEqual(w.ui_style, 'Trace')
        self.assertTrue(w.trace.home.isVisible())
        for item in (w.legacy_summary, w.general.legacy, w.banner):
            self.assertFalse(item.isVisible())
        c = w.colors
        w.journal_state = 'live'
        w.refresh()
        self.assertIn(c.good, w.trace.journal.styleSheet())
        self.assertIn(c.good, w.trace.inspector.state.styleSheet())
        self.assertEqual(w.trace.rail.cards[0].ink, c.good)
        self.assertIn(c.good, w.trace.state.styleSheet())
        self.assertEqual(w.trace.traffic.plot.series()[:2], (c.rx, c.tx))
        self.assertIn(c.good.encode(), branded_svg('icon.svg', c))
        self.assertNotIn(c.good, w.trace.traffic.rates.text())
        self.assertIn(c.rx, w.trace.traffic.rates.text())
        self.assertIn(c.tx, w.trace.traffic.rates.text())

    @staticmethod
    def solid_pixels(widget, colour):
        image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        pixel = QColor(colour).rgb().to_bytes(4, sys.byteorder)
        return bytes(image.constBits()).count(pixel) / image.devicePixelRatio()**2

    def test_developer_trace_uses_opaque_highlights_and_semantic_status_fills(self):
        w = self.open(replace(settings(), theme='The Developer'))
        t = w.trace
        w.journal_state = 'live'
        self.step()
        self.step()
        for highlight in ('#ffc53d', '#812dee', '#ffffff', '#123456', *list(TRACE_HIGHLIGHTS.values())[12:]):
            with self.subTest(highlight=highlight):
                w.apply_theme('The Developer', highlight)
                w.refresh()
                self.settle()
                c = w.colors
                for widget in (w.tabs.tabBar(), t.traffic.scopes, t.rail.cards[0]):
                    self.assertGreater(self.solid_pixels(widget, c.selected), 180)
                for widget in (t.state, t.inspector.state, t.journal):
                    self.assertGreater(self.solid_pixels(widget, c.good), 170)
                self.assertGreater(self.solid_pixels(t.traffic.plot, c.accent), 10)
                self.assertGreater(self.solid_pixels(t.traffic.plot, c.tx), 10)
                self.assertEqual(t.traffic.period.caret, c.accent)
        t.traffic.pause.click()
        self.assertGreater(self.solid_pixels(t.traffic.pause, c.selected), 120)
        w.journal_state = 'unavailable'
        w.refresh()
        self.settle()
        self.assertGreater(self.solid_pixels(t.journal, c.warn), 170)

    def test_developer_highlight_follows_preview_and_rolls_back_on_failure(self):
        original = replace(settings(), theme='The Developer', developer_highlight='#3e81f6',
                           trace_developer_highlight=TRACE_HIGHLIGHTS['Forest Green'])
        w = self.open(original)
        legacy = appearance('The Developer', original.developer_highlight, 'Legacy')
        trace = appearance('The Developer', original.theme_accent)
        self.assertEqual(w.colors, trace)

        def preview(dialog):
            dialog.ui_style.setCurrentText('Legacy')
            self.assertEqual(w.colors, legacy)
            dialog.ui_style.setCurrentText('Trace')
            self.assertEqual(w.colors, trace)
            dialog._preview_highlight(TRACE_HIGHLIGHTS['Magenta'])
            self.assertEqual(w.colors, appearance('The Developer', TRACE_HIGHLIGHTS['Magenta']))
            dialog.ui_style.setCurrentText('Legacy')
            self.assertEqual(w.colors, legacy)
            return result

        for result in (QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted):
            with patch.object(
                    app, 'save_preferences', side_effect=OSError('read only')), patch.object(
                        app.QMessageBox, 'warning') as warning:
                w.open_preferences()
                w.preferences_dialog.done(preview(w.preferences_dialog))
                self.assertEqual(warning.called, result == QDialog.DialogCode.Accepted)
            self.assertEqual(w.settings, original)
            self.assertEqual(w.ui_style, 'Trace')
            self.assertEqual(w.colors, trace)

    def test_trace_version_precedes_credit_and_legacy_keeps_its_footer(self):
        w = self.open(replace(settings(), theme='The Developer'), (840, 680))
        version, credit = w.version_label, w.brand_credit
        layout = w.footer.layout()
        for style in ('Trace', 'Legacy', 'Trace', 'Legacy', 'Trace'):
            w.apply_theme(ui_style=style)
            self.settle()
            left, right = (version, credit) if style == 'Trace' else (credit, version)
            self.assertEqual(layout.indexOf(left) + 1, layout.indexOf(right))
            if style == 'Trace':
                self.assertEqual(layout.indexOf(credit), layout.count() - 1)
            self.assertLess(left.geometry().right(), right.geometry().left())
            self.assertTrue(w.footer.rect().contains(right.geometry()))
            self.assertIs(left.nextInFocusChain(), right)
        version.set_download('1.1.0-rc.1', 38)
        self.settle()
        self.assertIn('38%', version.accessibleName())
        self.assertLess(version.geometry().right(), credit.geometry().left())
        version.set_download('', 0)
        with patch('linkwatch.brandcredit.QDesktopServices.openUrl', return_value=True) as launch:
            credit.click()
            self.assertEqual(launch.call_args.args[0].toString(), 'https://iruixos.com')

    def test_developer_trace_panel_edges_and_layout_are_scoped_to_the_style(self):
        w = self.open()
        t = w.trace
        original = tuple(w.watches.values())
        w.apply_theme('The Developer', ui_style='Trace')
        self.settle()
        c = w.colors
        panel = t.traffic
        image = panel.grab().toImage()
        scale = image.devicePixelRatio()

        def at(x, y):
            return image.pixelColor(round(x*scale), round(y*scale)).name()

        # Four-pixel outline and a hard six-pixel offset, with two clear corners.
        self.assertEqual(at(2, 16), c.ink)
        self.assertEqual(at(7, 16), c.panel)
        self.assertEqual(at(panel.width()-3, 2), c.bg)
        self.assertEqual(at(panel.width()-8, 18), c.ink)
        self.assertEqual(at(2, panel.height()-3), c.bg)
        self.assertEqual(at(18, panel.height()-8), c.ink)
        self.assertTrue(t.metrics.stacked)
        self.assertGreater(self.solid_pixels(w.read_only, c.meta), 50)
        bar = w.tabs.tabBar()
        for width in (1050, 840, 1050, 1160):
            w.resize(width, 830)
            self.settle()
            self.assertTrue(bar.rect().contains(bar.tabRect(bar.count()-1)))
        self.assertEqual(bar.tabText(3), 'Hardware diagnostics')
        w.resize(840, 680)
        self.settle()
        self.assertFalse(t.metrics.stacked)
        self.assertTrue(all(b.isVisible() and b.rect().contains(n.geometry()) for _, n, b in t.metrics.items))
        self.assertTrue(panel.scopes.rect().contains(panel.scopes.tabRect(2)))
        self.assertEqual(w.width(), 840)
        w.apply_theme('The Developer', ui_style='Legacy')
        self.settle()
        self.assertIsNone(w.tabs.tabBar().axi)
        self.assertFalse(w.focus_choice.caret)
        self.assertTrue(w.banner.isVisible())
        w.apply_theme('Dark', ui_style='Trace')
        self.settle()
        self.assertIsNone(w.tabs.tabBar().axi)
        self.assertIsNone(panel.scopes.axi)
        self.assertFalse(panel.ground or panel.period.caret)
        self.assertFalse(t.metrics.outlined)
        self.assertEqual(t.traffic.plot.series()[:2], ('#ff62bc', '#ff923e'))
        self.assertEqual(tuple(w.watches.values()), original)

    def test_developer_trace_selected_row_and_keyboard_navigation(self):
        w = self.open(replace(settings(), theme='The Developer', reduce_motion=True))
        t = w.trace
        self.pair(w)
        bar = w.tabs.tabBar()
        self.assertTrue(bar.reduce_motion and t.traffic.scopes.reduce_motion)
        t.traffic.scopes.setFocus()
        QTest.keyClick(t.traffic.scopes, Qt.Key.Key_Right)
        self.assertEqual(t.traffic.scopes.currentIndex(), 1)
        bar.setFocus()
        QTest.keyClick(bar, Qt.Key.Key_Right)
        self.settle()
        self.assertIs(w.tabs.currentWidget(), w.events_page)
        w.table.selectRow(0)
        self.settle()
        image = w.table.viewport().grab().toImage()
        scale = image.devicePixelRatio()
        first = round(w.table.rowHeight(0) / 2 * scale)
        self.assertEqual(image.pixelColor(round(scale), first).name(), w.colors.accent)
        self.assertEqual(image.pixelColor(round(5*scale), first).name(), w.colors.card)
        QTest.keyClick(w.table, Qt.Key.Key_Down)
        self.settle()
        self.assertEqual(w.table.currentIndex().row(), 1)
        self.assertTrue(t.events.isVisible())
        w.apply_theme('Skyline')
        self.assertIsNone(w.table.itemDelegateForColumn(0))
        self.assertIsNotNone(w.activity.applications.itemDelegateForColumn(3))

    def test_skyline_trace_uses_free_header_space_and_preserves_long_names(self):
        w = self.open(replace(settings(), theme='Skyline'))
        t = w.trace

        def check_waterfront(title):
            photo = title.grab().toImage()
            scale = photo.devicePixelRatio()
            start = round((title.fontMetrics().horizontalAdvance(title.text())+10)*scale)
            sky = photo.height()*3//4
            self.assertGreater(len({photo.pixelColor(x, sky).rgb() for x in range(start, photo.width())}), 20)
            fill = title.skyline
            title.skyline = ''
            plain = title.grab().toImage()
            title.skyline = fill
            self.assertEqual(photo.copy(0, 0, start, photo.height()), plain.copy(0, 0, start, plain.height()))
            self.assertNotEqual(photo, plain)

        check_waterfront(w.adapter_title)
        t.set_compact(True)
        self.settle()
        check_waterfront(t.mini_title)
        t.set_compact(False)
        w.resize(840, 680)
        self.settle()
        name = 'Example wireless network adapter ' * 8
        title = w.adapter_title
        title.setText(name)
        narrow = title.grab().toImage()
        title.skyline = ''
        self.assertEqual(narrow, title.grab().toImage())
        self.assertEqual(title.accessibleName(), name)
        w.apply_theme('Skyline', ui_style='Legacy')
        self.settle()
        self.assertFalse(title.skyline or t.mini_title.skyline)
        self.assertTrue(w.banner.isVisible())
        w.apply_theme('Dark', ui_style='Trace')
        self.settle()
        self.assertFalse(title.skyline or t.mini_title.skyline)

    def test_preview_cancel_restores_layout_options_and_selected_adapter(self):
        w = self.open(replace(settings(), traffic_view='overlay'))
        w.show_adapter('wlan0')
        self.step()
        original = w.settings
        watches = dict(w.watches)
        history = tuple(w.focus.history)

        def preview(d):
            self.assertEqual(d.ui_style.currentText(), 'Trace')
            d.traffic_view.setCurrentIndex(d.traffic_view.findData('overlay'))
            d.ui_style.setCurrentText('Legacy')
            self.assertTrue(w.banner.isVisible())
            self.assertTrue(w.general.legacy.isVisible())
            self.assertFalse(w.trace.home.isVisible())
            self.assertFalse(w.trace.enabled)
            d.theme.setCurrentText('Skyline')
            d.traffic_view.setCurrentIndex(d.traffic_view.findData('tabs'))
            d.density.setCurrentText('Compact')
            d.reduce_motion.setChecked(True)
            self.assertEqual(w.table.verticalHeader().defaultSectionSize(), 24)
            self.assertTrue(w.brand_credit.property('reduceMotion'))
            self.assertTrue(w.colors.light)
            self.assertEqual(w.graph.mode, 'tabs')
            self.assertEqual(w.settings, original)
            return QDialog.DialogCode.Rejected

        with patch.object(app, 'save_preferences') as save:
            w.open_preferences()
            w.preferences_dialog.done(preview(w.preferences_dialog))
            save.assert_not_called()
        self.assertEqual(w.settings, original)
        self.assertEqual(w.watches, watches)
        self.assertEqual(tuple(w.focus.history), history)
        self.assertEqual(w.ui_style, 'Trace')
        self.assertTrue(w.trace.enabled)
        self.assertFalse(w.colors.light)
        self.assertFalse(w.trace.traffic.overlay)
        self.assertEqual(w.graph.mode, 'overlay')
        self.assertFalse(w.brand_credit.property('reduceMotion'))
        self.assertEqual(w.table.verticalHeader().defaultSectionSize(), 33)

    def test_save_style_keeps_live_samplers_and_both_graph_choices(self):
        w = self.open()
        self.step()
        original = dict(w.watches)
        w.tabs.setCurrentWidget(w.events_page)

        def accept(d):
            d.traffic_view.setCurrentIndex(d.traffic_view.findData('overlay'))
            d.ui_style.setCurrentText('Legacy')
            self.assertEqual(d.traffic_view.currentData(), 'tabs')
            d.ui_style.setCurrentText('Trace')
            self.assertEqual(d.traffic_view.currentData(), 'overlay')
            d.ui_style.setCurrentText('Legacy')
            return QDialog.DialogCode.Accepted

        with patch.object(w.journal, 'stop') as stop:
            w.open_preferences()
            w.preferences_dialog.done(accept(w.preferences_dialog))
            stop.assert_not_called()
        self.assertEqual((w.settings.ui_style, w.settings.theme), ('Legacy', 'Dark'))
        self.assertEqual((w.settings.trace_traffic_view, w.settings.traffic_view), ('overlay', 'tabs'))
        self.assertIs(w.tabs.currentWidget(), w.events_page)
        self.assertFalse(any(s.isEnabled() for s in w.trace.shortcuts))
        self.assertEqual(w.watches, original)
        self.step()
        for watch in original.values():
            self.assertEqual(len(watch.history), 2)
        self.assertEqual(w.graph.samples[-1][0], (1., .5))

    def test_failed_write_and_restore_defaults(self):
        original = replace(settings(), ui_style='Legacy', theme='Aero', aliases={'wired': 'Studio'},
                           trace_traffic_view='overlay', table_density='Compact', reduce_motion=True)
        w = self.open(original)

        def reset(d):
            d.restore_defaults()
            new = d.settings()
            self.assertEqual((new.ui_style, new.theme, new.accent), ('Trace', 'Dark', 'Pink'))
            self.assertEqual((new.trace_traffic_view, new.traffic_view), ('tabs', 'overlay'))
            self.assertEqual(new.monitored, original.monitored)
            self.assertEqual(new.aliases, original.aliases)
            self.assertTrue(w.trace.enabled)
            return QDialog.DialogCode.Accepted

        with patch.object(
                app, 'save_preferences', side_effect=OSError('read only')), patch.object(
                    app.QMessageBox, 'warning') as warning:
            w.open_preferences()
            w.preferences_dialog.done(reset(w.preferences_dialog))
            warning.assert_called_once()
        self.assertFalse(w.trace.enabled)
        self.assertEqual(w.settings, original)
        self.assertTrue(w.banner.isVisible())
        self.assertTrue(w.brand_credit.property('reduceMotion'))
        self.assertEqual(w.colors, appearance('Aero', 'Pink'))

    def test_freeze_keeps_collecting_and_switching_focus_unfreezes(self):
        w = self.open()
        self.step()
        t = w.trace.traffic
        plot = t.plot
        self.assertEqual(plot.frame.times[-1], self.env.current['enp5s0'].wall)
        self.assertEqual(plot.frame.samples[-1][0], (1., .5))
        t.pause.click()
        frozen = plot.frame
        self.step()
        self.assertIs(plot.frame, frozen)
        self.assertTrue(plot.paused)
        self.assertEqual(len(t.live.samples), 2)
        t.pause.click()
        self.assertEqual(plot.frame, t.live)
        self.assertEqual(plot.frame.end, frozen.end+2)
        t.pause.click()
        w.show_adapter('wg0')
        self.assertFalse(plot.paused)
        self.assertIs(t.watch, w.watches['wg0'])
        self.assertEqual(plot.frame.samples, tuple(w.focus.history))

    def test_real_clock_time_windows_rates_and_keyboard_inspection(self):
        w = self.open()
        self.step()
        t = w.trace.traffic
        for i in range(95):
            w.focus.record_traffic(w.current.wall + 2*(i+1), ((i+1., 0), None, None))
        w.refresh()
        t.period.setCurrentIndex(0)
        plot = t.plot
        plot.grab()
        self.assertEqual((len(plot.frame.times), len(plot.frame.samples)), (90, 90))
        self.assertEqual((t.period.currentText(), len(plot.times)), ('1 min', 30))
        self.assertIn('95.0 Mb/s', plot.describe(plot.times[-1][0]))
        QTest.keyClick(plot, Qt.Key.Key_Home)
        self.assertEqual(plot.cursor_x, plot.times[0][0])
        QTest.keyClick(plot, Qt.Key.Key_Right)
        self.assertEqual(plot.cursor_x, plot.times[1][0])
        QTest.keyClick(plot, Qt.Key.Key_End)
        self.assertIn('95.0 Mb/s', plot.accessibleDescription())
        t.scopes.setCurrentIndex(2)
        self.assertEqual(plot.groups, (2,))
        self.assertIn('No reading', plot.describe(plot.times[-1][0]))
        t.present(w.focus, 5, ())
        self.assertEqual(t.period.currentText(), '150 s')
        self.assertEqual([scale_for(r, 0)[3] for r in (0, .0007, .026, 3.)],
                         ['Mb/s', 'b/s', 'kb/s', 'Mb/s'])

    def test_sampling_gaps_are_not_reported_as_zero_and_helper_is_optional(self):
        w = self.open()
        t = w.trace.traffic
        w.focus.graph_status = next(iter(HELPER_SETUP_STATUSES))
        for age, pair in [(40, (0., 0.)), (10, None), (0, (.02, .002))]:
            w.focus.record_traffic(w.current.wall - age, (pair, None, None))
        w.refresh()
        t.plot.grab()
        self.assertTrue(t.setup.isVisible())
        self.assertIn('20.0 kb/s', t.rates.accessibleName())
        xs = [x for x, _ in t.plot.times]
        self.assertIn('0.0 Mb/s', t.plot.describe(xs[0]))
        self.assertIn('No reading', t.plot.describe(xs[1]))
        self.assertEqual(t.plot.describe((xs[0]+xs[1])/2), 'No sample')
        t.scopes.setCurrentIndex(1)
        self.assertIn('—', t.rates.accessibleName())
        t.set_mode('overlay')
        self.assertEqual(t.plot.groups, (0, 1, 2))
        self.assertTrue(t.legend.isVisible())
        self.assertFalse(t.scopes.isVisible())
        w.focus.graph_status = ''
        w.refresh()
        self.assertFalse(t.setup.isVisible())

    def test_clock_rollback_does_not_mix_two_sets_of_samples(self):
        w = self.open()
        for stamp in (50, 52, 54, 49, 51):
            w.focus.record_traffic(stamp, ((stamp, 0), None, None))
        frame = Frame.read(w.focus, 2, ())
        self.assertEqual(frame.times, (49, 51))
        self.assertEqual([p[0][0] for p in frame.samples], [49, 51])
        self.assertEqual(len(w.focus.history), 5)

    def test_style_switch_keeps_the_selected_event_and_narrow_geometry(self):
        w = self.open(size=(840, 680))
        event_id = self.pair(w)
        w.trace.show_event(event_id)
        for style in ('Legacy', 'Trace', 'Legacy', 'Trace'):
            w.apply_theme(ui_style=style)
            self.settle()
            self.assertEqual(w.width(), 840)
            self.assertEqual(w.trace._selected()['id'], event_id)
            self.assertIn('Test link_down', w.detail.toPlainText())

    def test_outage_marker_opens_exact_pair_and_tunnel_has_no_carrier_markers(self):
        w = self.open()
        self.pair(w)
        plot = w.trace.traffic.plot
        plot.grab()
        self.assertEqual(len(plot.markers), 1)
        left, right, loss = plot.markers[0]
        self.assertIn('Link lost', plot.describe(left))
        QTest.mouseClick(plot, Qt.MouseButton.LeftButton,
                         pos=QPoint(round((left+right)/2), round(plot.area.center().y())))
        self.assertIs(w.tabs.currentWidget(), w.outages_page)
        self.assertEqual(w.outage_scope.currentIndex(), 2)
        self.assertEqual(w.outage_rows[w.outage_table.currentIndex().row()], loss)
        self.assertTrue(w.trace.outage_info.isVisible())
        w.show_adapter('wg0')
        self.assertTrue(w.trace.tunnel_info.isVisible())
        self.assertFalse(w.outage_table.isVisible())
        self.assertFalse(w.trace.outage_info.isVisible())
        w.tabs.setCurrentWidget(w.general)
        self.assertFalse(plot.frame.losses)
        w.show_adapter('enp5s0')
        w.tabs.setCurrentWidget(w.outages_page)
        self.assertFalse(w.trace.tunnel_info.isVisible())
        self.assertTrue(w.outage_table.isVisible())

    def test_recent_record_opens_full_log_then_paired_outage_and_copy(self):
        w = self.open()
        record = self.pair(w)
        w.search.setText('no match here')
        w.all_events.setChecked(True)
        recent = w.trace.recent
        i = next(i for i, row in enumerate(recent.rows) if row['id'] == record)
        recent.table.cellClicked.emit(i, 1)
        self.assertIs(w.tabs.currentWidget(), w.events_page)
        self.assertFalse(w.all_events.isChecked())
        self.assertFalse(w.search.text())
        self.assertEqual(w.trace._selected()['id'], record)
        self.assertTrue(w.trace.events.isVisible())
        self.assertIn('Test link_down', w.trace.events.note.text())
        w.trace.copy_event.click()
        self.assertIn('Test link_down', self.qt.clipboard().text())
        w.trace.events.prev.click()
        self.assertNotEqual(w.trace._selected()['id'], record)
        w.trace.events.next.click()
        self.assertEqual(w.trace._selected()['id'], record)
        w.resize(840, 680)
        self.settle()
        self.assertTrue(w.detail.isVisible())
        self.assertFalse(w.trace.events.isVisible())
        w.resize(1360, 906)
        self.settle()
        w.trace.open_pair.click()
        self.assertIs(w.tabs.currentWidget(), w.outages_page)
        self.assertEqual(len(w.outage_table.selectionModel().selectedRows()), 1)

    def test_mini_graph_has_space_below_preferences_on_other_tabs(self):
        w = self.open(replace(settings(), firewall_enabled=True))
        t, bar = w.trace, w.tabs.tabBar()
        self.assertTrue(t.pin.isHidden())
        self.assertEqual(bar.count(), 7)
        for theme in ('Dark', 'The Developer', 'Skyline', 'Retro Terminal'):
            w.apply_theme(theme, ui_style='Trace')
            for width in (840, 1010, 1238, 1596):
                w.resize(width, 720)
                for page in (w.events_page, w.outages_page, w.firewall_page):
                    w.tabs.setCurrentWidget(page)
                    self.settle()
                    with self.subTest(theme=theme, width=width, page=bar.currentIndex()):
                        corner = t.pin.mapTo(w, QPoint())
                        gear = w.prefs.mapTo(w, w.prefs.rect().center())
                        self.assertTrue(t.pin.isVisible())
                        self.assertGreater(corner.y(), w.prefs.mapTo(w, w.prefs.rect().bottomRight()).y())
                        self.assertLessEqual(corner.x(), gear.x())
                        self.assertGreater(corner.x()+t.pin.width(), gear.x())
                        self.assertTrue(bar.rect().contains(bar.tabRect(bar.count()-1)))
                        self.assertLess(bar.mapTo(w, bar.tabRect(bar.count()-1).topRight()).x(), corner.x())
                        self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(), 0)
                        layout = bar.tabText(3), bar.iconSize(), t.pin.width()
                        t.fit()
                        self.settle()
                        self.assertEqual(layout, (bar.tabText(3), bar.iconSize(), t.pin.width()))
        w.tabs.setCurrentWidget(w.general)
        self.assertTrue(t.pin.isHidden())
        w.apply_theme('Dark', ui_style='Legacy')
        w.tabs.setCurrentWidget(w.events_page)
        self.assertFalse(t.pin.isVisible())

    def test_pin_and_compact_mode_move_same_graph_then_restore_geometry_and_page(self):
        w = self.open()
        self.step()
        t = w.trace
        normal = w.geometry()
        w.tabs.setCurrentWidget(w.events_page)
        t.pin.click()
        self.assertTrue(t.traffic.isVisible())
        self.assertIs(t.traffic.parentWidget(), t.pin_holder)
        t.traffic.scopes.setCurrentIndex(1)
        t.set_compact(True)
        self.settle()
        self.assertTrue(t.compact)
        self.assertIs(t.traffic.parentWidget(), t.mini)
        self.assertFalse(w.tabs.isVisible())
        self.assertEqual(t.traffic.plot.groups, (0,))
        self.assertTrue(all(b.updatesEnabled() for b in t.mini_rail.cards))
        t.mini_rail.cards[1].click()
        self.assertEqual(w.settings.interface, 'wlan0')
        self.assertEqual(t.mini_focus.currentData(), 'wlan0')
        t.back.click()
        self.settle()
        self.assertEqual(w.geometry(), normal)
        self.assertIs(w.tabs.currentWidget(), w.events_page)
        self.assertIs(t.traffic.parentWidget(), t.pin_holder)
        self.assertEqual(t.traffic.plot.groups, (1,))
        w.tabs.setCurrentWidget(w.general)
        self.assertIs(t.traffic.parentWidget(), t.home)
        self.assertTrue(t.traffic.updatesEnabled())

    def test_shortcuts_and_tray_restore(self):
        w = self.open()
        w.activateWindow()
        self.settle()
        QTest.keyClick(w, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
        self.assertIs(w.tabs.currentWidget(), w.events_page)
        QTest.keyClick(w, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(w.search.hasFocus())
        QTest.keyClick(w, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(w.trace.compact)
        QTest.keyClick(w, Qt.Key.Key_Escape)
        self.assertFalse(w.trace.compact)
        w.showMaximized()
        self.settle()
        w.trace.set_compact(True)
        w.hide()
        w.show_window()
        self.settle()
        self.assertTrue(w.isMaximized())
        self.assertFalse(w.trace.compact)

    def test_addresses_change_with_the_active_adapter_and_clear_on_hide(self):
        w = self.open()
        view = w.trace.inspector
        field = view.fields['IPv4 address']
        self.assertIn('192.0.2.42', field.text())
        view.copy.click()
        self.assertIn('192.0.2.42', self.qt.clipboard().text())
        with patch.object(w, 'tick_network'):
            w.trace.rail.cards[1].click()
        self.assertFalse(view.copy.isEnabled())
        self.assertNotIn('192.0.2.42', field.toolTip())
        w._accept_network(report())
        self.assertIn('198.51.100.14', field.text())
        w.trace.set_compact(True)
        w._accept_network(report())
        self.assertFalse(view.copy.isEnabled())
        self.assertNotIn('198.51.100.14', field.accessibleName())
        w.show_window()
        w._accept_network(report())
        self.assertTrue(view.copy.isEnabled())
        w.hide()
        self.assertFalse(view.copy.isEnabled())
        self.assertNotIn('198.51.100.14', field.toolTip())

    def test_single_adapter_frees_rail_space_and_hardware_fallback_is_searchable(self):
        w = self.open(replace(settings(), monitored={}), (840, 680))
        self.assertFalse(w.trace.rail.isVisible())
        self.assertTrue(w.focus_choice.isVisible())
        w.tabs.setCurrentWidget(w.hardware_page)
        h = w.trace.hardware
        self.assertTrue(h.isVisible())
        self.assertEqual(h.counters.title.text(), 'Linux counters')
        h.search.setText('rx_bytes')
        self.assertEqual(h.counters.table.rowCount(), 1)
        self.assertEqual(h.counters.table.item(0, 0).text(), 'rx_bytes')
        w.hardware = app.Hardware('enp5s0', stats={'rx_bytes': 7205, 'tx_bytes': 17})
        w.refresh()
        self.assertEqual(h.counters.table.item(0, 1).text(), '7,205')
        w.trace.raw.click()
        self.assertTrue(w.hardware_text.isVisible())
        w.trace.raw.click()
        self.assertTrue(h.isVisible())
        w.trace.set_compact(True)
        self.assertFalse(w.trace.mini_rail.isVisible())

    def sockets(self, w):
        p = w.activity
        w.tabs.setCurrentWidget(p)
        p.controller.timer.stop()
        self.settle()
        items = (flow(), replace(flow(2, name='Music', pid=7), peer=Endpoint(ip_address('203.0.113.8'), 80)),
                 replace(flow(3, name='Server', pid=17), local=Endpoint(ip_address('0.0.0.0'), 8888),
                         peer=None, state=10))
        first = sample(*items)
        last = sample(*(replace(s, tcp_bytes=(8_250_000, 9_125_000)) for s in items), t=3)
        inventory = Inventory()
        inventory.update(first)
        inventory.update(last)
        state = ViewState(inventory.rows, 'Live', '', last.wall, observe(first, last, 2))
        p.present(state)
        self.assertEqual(p.model.rowCount(), 2)
        self.assertIn(w.colors.good, p.status.styleSheet())
        return p, state

    def test_inspector_uses_current_scrollbar_after_style_change(self):
        from PySide6.QtWidgets import QScrollArea, QScrollBar
        page, _ = self.sockets(self.open())
        pane = page.inspector
        scroll = pane.findChild(QScrollArea)
        scroll.setVerticalScrollBar(QScrollBar(Qt.Orientation.Vertical))
        self.settle()
        page.table.selectRow(0)
        self.assertTrue(pane.isVisible())
        self.assertEqual(scroll.verticalScrollBar().value(), 0)
        self.assertEqual(pane.target[0], page.selected().key)

    def test_inspector_rates_copy_and_selection_do_not_start_reverse_lookup(self):
        from PySide6.QtNetwork import QHostInfo
        w = self.open()
        with patch.object(QHostInfo, 'lookupHost', return_value=71) as lookup, patch.object(
                QHostInfo, 'abortHostLookup') as abort:
            page, state = self.sockets(w)
            pane = page.inspector
            page.table.selectRow(0)
            self.assertTrue(pane.isVisible())
            first = page.selected()
            self.assertEqual(pane.target, (first.key, first.socket.peer.address))
            self.assertEqual(page.table.horizontalHeader().visualIndex(5), 1)
            self.assertEqual(page.model.index(0, 5).data(), str(first.socket.owners[0].pid))
            self.assertIn('1.0 Mb/s', pane.rates.text())
            self.assertIn('500.0 kb/s', pane.rates.text())
            self.assertIn(w.colors.tx, pane.rates.text())
            pane.copy.click()
            self.assertEqual(self.qt.clipboard().text(), str(first.socket.peer))
            lookup.assert_not_called()
            pane.lookup.click()
            lookup.assert_called_once()
            self.assertEqual(lookup.call_args.args[0], first.socket.peer.address)
            self.assertFalse(pane.lookup.isEnabled())
            page.present(replace(state, rows=tuple(reversed(state.rows))))
            self.assertEqual(pane.target[0], first.key)
            abort.assert_not_called()
            pane.next.click()
            self.assertNotEqual(pane.target[0], first.key)
            abort.assert_called_once_with(71)
            late = QHostInfo(71)
            late.setHostName('late.example')
            pane.resolver._reply(late)
            self.assertFalse(pane.name.text())
            self.assertTrue(pane.lookup.isEnabled())
            pane.close_button.click()
            self.assertFalse(pane.isVisible())
            self.assertIsNone(page.selected())

    def test_compact_or_filtered_view_forgets_names_and_endpoints(self):
        w = self.open()
        page, state = self.sockets(w)
        pane = page.inspector
        for mode in ('filter', 'compact'):
            page.present(state)
            page.table.selectRow(0)
            pane.resolver.cache[pane.target[1]] = (time.monotonic()+10, 'fixture.example')
            pane.lookup.click()
            self.assertEqual(pane.name.text(), 'fixture.example')
            if mode == 'filter':
                page.search.setText('no such process')
            else:
                w.trace.set_compact(True)
                self.assertFalse(page.active)
                self.assertFalse(page.controller.running)
            self.assertFalse(pane.isVisible())
            self.assertFalse(pane.target)
            self.assertFalse(pane.name.text())
            self.assertFalse(pane.rates.text())
            self.assertFalse(pane.resolver.cache)
            for _, value in pane.fields:
                self.assertFalse(value.text())
                self.assertFalse(value.accessibleName())
                self.assertNotIn('203.0.113.', value.toolTip())
            page.search.clear()

    def test_wildcard_listener_disables_lookup_and_narrow_view_has_fallback(self):
        w = self.open()
        page, state = self.sockets(w)
        page.views.button(1).click()
        page.present(state)
        page.table.selectRow(0)
        pane = page.inspector
        self.assertTrue(pane.isVisible())
        self.assertFalse(pane.lookup.isEnabled())
        self.assertFalse(pane.rates.isVisible())
        self.assertIn('Listening port', pane.heading.text())
        self.assertIn('reachability', pane.note.text())
        w.resize(840, 680)
        self.settle()
        self.assertFalse(pane.isVisible())
        self.assertTrue(page.details.isEnabled())
        self.assertTrue(page.copy.isVisible())
        page.copy.click()
        self.assertIn('8888', self.qt.clipboard().text())
        w.apply_theme('Dark', 'Pink', 'Legacy')
        self.assertTrue(page.table.isColumnHidden(6))
        self.assertEqual(page.table.horizontalHeader().visualIndex(5), 5)
        self.assertFalse(pane.isVisible())

    def test_paged_rail_preserves_focus_and_all_watch_histories(self):
        w = self.open(size=(840, 680))
        self.step()
        rail = w.trace.rail
        for i in range(12):
            name = f'enp8s0f{i}'
            w.watches[name] = replace(w.focus, name=name, identity=name)
        rail.present()
        self.settle()
        self.assertTrue(rail.after.isVisible())
        self.assertFalse(rail.before.isEnabled())
        original = w.focus
        seen = set()
        for _ in range(len(w.watches)):
            seen.update(b.name for b in rail.cards if b.isVisible())
            if not rail.after.isEnabled():
                break
            rail.after.click()
        self.assertEqual(seen, set(w.watches))
        self.assertIs(w.focus, original)
        self.assertEqual(len(original.history), 1)
        rail.before.click()
        self.assertTrue(rail.after.isEnabled())

    def test_short_and_wide_layouts_leave_the_tabs_and_actions_reachable(self):
        w = self.open(replace(settings(), aliases={'wired': 'Very long device name ' * 3}))
        for size in ((840, 680), (1360, 906)):
            w.resize(*size)
            for index in range(6):
                w.tabs.setCurrentIndex(index)
                if index == 1:
                    w.trace.pin.click()
                self.settle()
                with self.subTest(index=index, size=size):
                    outer = w.centralWidget()
                    self.assertEqual(outer.horizontalScrollBar().maximum(), 0)
                    self.assertEqual(outer.verticalScrollBar().maximum(), 0)
                    self.assertTrue(w.header.rect().contains(w.prefs.geometry()))
                    self.assertTrue(w.tabs.tabBar().rect().contains(w.tabs.tabBar().tabRect(5)))
                    self.assertTrue(w.trace.traffic.updatesEnabled())
            w.trace.pin.click()

    def test_applications_opens_only_a_matching_leaf_and_keeps_the_observation(self):
        w = self.open()
        page, state = self.sockets(w)
        page.views.button(2).click()
        page.present(state)
        tree = page.applications
        model = tree.entries
        app_node = model.index(0, 0)
        tree.expand(app_node)
        pid = model.index(0, 0, app_node)
        tree.expand(pid)
        for node in (app_node, pid):
            tree.setCurrentIndex(node)
            tree.activated.emit(node)
            self.assertIsNone(page.dialog)
            self.assertFalse(page.details.isEnabled())
        leaf = model.index(0, 0, pid)
        tree.setCurrentIndex(leaf)
        item = tree.selected_socket()
        self.assertIsNotNone(item)
        self.assertTrue(page.details.isEnabled())
        page.copy.click()
        self.assertEqual(self.qt.clipboard().text(), str(item.peer or item.local))
        tree.activated.emit(leaf)
        self.assertEqual(page.dialog.target, item.peer or item.local)
        page.present(ViewState())
        self.assertIsNone(page.selected())
        self.assertFalse(page.copy.isEnabled())
        self.assertEqual(page.dialog.target, item.peer or item.local)
        page.dialog.close()
        self.assertIsNone(page.dialog)

    def test_stale_observations_do_not_reuse_old_rates(self):
        w = self.open()
        page, state = self.sockets(w)
        page.table.selectRow(0)
        self.assertIn('1.0 Mb/s', page.inspector.rates.text())
        page.present(replace(state, status='Stale', rows=tuple(replace(r, stale=True) for r in state.rows)))
        self.assertNotIn(w.colors.good, page.status.styleSheet())
        self.assertNotIn('1.0 Mb/s', page.inspector.rates.text())
        self.assertIn('—', page.inspector.rates.text())

    def test_metric_links_open_hardware_or_stability_for_the_same_adapter(self):
        w = self.open()
        watch = w.focus
        for i, (_, _, button) in enumerate(w.trace.metrics.items):
            w.tabs.setCurrentWidget(w.general)
            self.settle()
            self.assertTrue(button.isVisible())
            self.assertTrue(button.accessibleName())
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            self.assertIs(w.tabs.currentWidget(), w.hardware_page if i == 0 else w.outages_page)
            self.assertIs(w.focus, watch)
        w.tabs.setCurrentWidget(w.general)
        self.settle()
        w.resize(1160, 830)
        self.settle()
        self.assertEqual(w.trace.inspector.scroll.verticalScrollBar().maximum(), 0)
