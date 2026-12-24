"""Preference migration, section navigation and draft edits."""
import json
import os
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from linkwatch.appearance import DEFAULT_HIGHLIGHT, HIGHLIGHTS, THEME_NAMES, TRACE_HIGHLIGHTS, appearance
from linkwatch.core import Settings, Snapshot
from linkwatch.discovery import Adapter, inventory_signature

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFrame, QMessageBox,
                                    QLineEdit, QScrollArea, QStyle, QStyleOptionSpinBox, QWidget)
    from linkwatch.app import SettingsDialog
    from linkwatch.preference_widgets import HighlightDialog
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


class AppearanceSettingsTests(unittest.TestCase):
    def test_new_themes_keep_a_downgrade_safe_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            for name in THEME_NAMES:
                settings = Settings(theme=name, accent='Coral', developer_highlight='#3E81F6',
                                    interface='eth2', adapter_id='wired', expected_speed=2500,
                                    aliases={'wired': 'Office'}, save_adapter_usage=True)
                settings.save(path)
                self.assertEqual(Settings.load(path), settings)
                self.assertEqual(settings.theme_accent, '#3e81f6' if name == 'The Developer' else 'Coral')
                data = json.loads(path.read_text())
                if name in ('Skyline', 'The Developer', 'Graphite'):
                    self.assertEqual((data['theme'], data['theme_v2']), ('Dark', name))
                else:
                    self.assertEqual(data['theme'], name)
                    self.assertNotIn('theme_v2', data)
                data.pop('theme_v2', None)
                del data['developer_highlight']
                path.write_text(json.dumps(data))
                old = Settings.load(path)
                self.assertEqual(old, replace(settings, theme=data['theme'], developer_highlight=DEFAULT_HIGHLIGHT))

    def test_axi_official_swatches_and_legacy_values(self):
        self.assertEqual(DEFAULT_HIGHLIGHT, '#ffc53d')
        self.assertEqual(HIGHLIGHTS['Electric Blue'], '#3b82f6')
        self.assertEqual(HIGHLIGHTS['Crimson Red'], '#ef4444')
        colors = appearance('The Developer', DEFAULT_HIGHLIGHT)
        self.assertEqual((colors.bg, colors.panel, colors.card, colors.border, colors.ink),
                         ('#15181d', '#222731', '#2b313d', '#3a4250', '#0c0e12'))
        self.assertEqual((colors.good, colors.warn, colors.bad, colors.meta),
                         ('#2fd38a', '#ff7a2f', '#ff5252', '#4ec3ff'))
        self.assertEqual((colors.tx, colors.traffic_total), (colors.muted, colors.fg))
        with tempfile.TemporaryDirectory() as tmp:
            for old in ('#ffc440', '#8a5cf6', '#112233'):
                path = Path(tmp) / 'theme.json'
                Settings(theme='The Developer', developer_highlight=old).save(path)
                self.assertEqual(Settings.load(path).theme_accent, old)

    def test_developer_highlights_are_readable_and_keep_graph_series_distinct(self):
        def contrast(ink, surface):
            def luminance(rgb):
                channels = [channel / 255 for channel in bytes.fromhex(rgb[1:])]
                return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
                           for w, v in zip((.2126, .7152, .0722), channels))

            a, b = sorted((luminance(ink), luminance(surface)))
            return (b + .05) / (a + .05)

        self.assertEqual(len(HIGHLIGHTS), 12)
        self.assertEqual(list(TRACE_HIGHLIGHTS.items())[:12], list(HIGHLIGHTS.items()))
        self.assertEqual(list(TRACE_HIGHLIGHTS)[12:], ['Sakura Pink', 'Magenta', 'Forest Green', 'Garnet Red'])
        self.assertEqual(len(set(TRACE_HIGHLIGHTS.values())), 16)
        for value in (*TRACE_HIGHLIGHTS.values(), '#000000', '#ffffff', '#b1bfce', '#35d4ee', '#ff8ba1'):
            with self.subTest(rgb=value):
                colors = appearance('The Developer', value)
                self.assertEqual(len({colors.traffic_total, colors.accent, colors.tx}), 3)
                for ink in (colors.accent, colors.tx, colors.traffic_total):
                    self.assertGreaterEqual(contrast(ink, colors.card), 4.5)
                self.assertEqual(colors.selected, value.lower())
                self.assertGreaterEqual(contrast(colors.selected, colors.on_selected), 4.5)
                legacy = appearance('The Developer', value, 'Legacy')
                self.assertGreaterEqual(contrast(legacy.selected, legacy.bg), 4.5)
        garnet = appearance('The Developer', TRACE_HIGHLIGHTS['Garnet Red'])
        self.assertEqual((garnet.selected, garnet.on_selected), ('#9b1b30', '#ffffff'))
        colors = appearance('Skyline', 'Pink')
        self.assertTrue(colors.light)
        for ink in (colors.fg, colors.accent, colors.tx, colors.muted, colors.good, colors.warn, colors.bad):
            self.assertGreaterEqual(contrast(ink, colors.card), 4.5)

    def test_beta10_highlight_migrates_without_rewriting_the_legacy_colour(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            payload = {'theme': 'Dark', 'theme_v2': 'The Developer', 'developer_highlight': '#B13CCE',
                       'ui_style': 'Legacy', 'aliases': {'wired': 'Study'}}
            path.write_text(json.dumps(payload))
            earlier = Settings.load(path)
            self.assertEqual(earlier.theme_accent, '#b13cce')
            self.assertEqual(replace(earlier, ui_style='Trace').theme_accent, '#b13cce')
            self.assertEqual(json.loads(path.read_text()), payload)
            for shade in list(TRACE_HIGHLIGHTS.values())[12:]:
                new = replace(earlier, ui_style='Trace', trace_developer_highlight=shade.upper())
                new.save(path)
                saved = Settings.load(path)
                self.assertEqual(saved, new)
                self.assertEqual(saved.theme_accent, shade)
                self.assertEqual(replace(saved, ui_style='Legacy').theme_accent, earlier.theme_accent)
                self.assertEqual(json.loads(path.read_text())['developer_highlight'], earlier.theme_accent)
                self.assertEqual(replace(saved, theme='Dark').theme_accent, 'Pink')
            earlier.save(path)
            self.assertNotIn('trace_developer_highlight', json.loads(path.read_text()))

    def test_legacy_accents_migrate_without_changing_device_settings(self):
        original = Settings(interface='eth1', adapter_id='nic', notifications=False,
                            expected_speed=2500, aliases={'nic': 'Desk'},
                            speed_profiles={'nic': (2500, True)})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            for old_accent in ('Pink', 'Coral', 'Tangerine'):
                with self.subTest(accent=old_accent):
                    legacy = asdict(original)
                    del legacy['accent']
                    legacy['theme'] = old_accent
                    path.write_text(json.dumps(legacy))
                    migrated = Settings.load(path)
                    self.assertEqual(migrated, replace(original, theme='Dark', accent=old_accent))
                    alternate = replace(migrated, theme='Aero')
                    alternate.save(path)
                    self.assertEqual(Settings.load(path), alternate)

    def test_traffic_view_migrates_from_earlier_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            path.write_text(json.dumps({'theme': 'Vapourwave'}))
            migrated = Settings.load(path)
            self.assertEqual((migrated.theme, migrated.traffic_view), ('Vapourwave', 'overlay'))
            replace(migrated, traffic_view='tabs').save(path)
            self.assertEqual(Settings.load(path).traffic_view, 'tabs')
            path.write_text(json.dumps({'traffic_view': []}))
            with self.assertRaises(ValueError):
                Settings.load(path)

    def test_invalid_appearance_values_fail_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'settings.json'
            for key, value in [('theme', 'Neon'), ('theme', []), ('accent', 'Green'), ('accent', {}),
                               ('developer_highlight', []), ('developer_highlight', '#xyzxyz'),
                               ('trace_developer_highlight', []), ('trace_developer_highlight', '#123'),
                               ('developer_highlight', '#ff000000'), ('developer_highlight', '#ffffff\n')]:
                with self.subTest(key=key, value=value):
                    path.write_text(json.dumps({key: value}))
                    with self.assertRaises(ValueError):
                        Settings.load(path)


@unittest.skipIf(QApplication is None, 'PySide6 is required for widget tests')
class AppearanceDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def dialog(self, settings, devices=None, sample=None, login=False):
        sample = sample or Snapshot(settings.interface)
        with patch('linkwatch.preferences.autostart_enabled', return_value=login):
            dialog = SettingsDialog(settings, None, devices or {}, lambda: sample)
        dialog.show()
        self.qt.processEvents()
        # No app.exec() in this fixture. Retire the modal children and the
        # old stylesheet before the next case changes the application style.
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.Type.DeferredDelete)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog

    def test_about_box_uses_motion_preference_and_existing_website(self):
        dialog = self.dialog(Settings(reduce_motion=False))
        dialog.sections.setCurrentRow(dialog.sections.count()-1)
        self.qt.processEvents()
        button = dialog.website
        self.assertTrue(button.isVisible())
        self.assertFalse(button.icon().isNull())
        self.assertEqual(button.text(), 'iruixos.com')
        with patch.object(button, 'allows_motion', side_effect=lambda: not button.property('reduceMotion')):
            button.hovered = True
            button.update_lid()
            key = button.icon().cacheKey()
            button.lid.setCurrentTime(button.lid.duration())
            self.assertEqual(button.lid.currentValue(), 1.)
            self.assertNotEqual(button.icon().cacheKey(), key)
            dialog.reduce_motion.setChecked(True)
            self.assertEqual(button.lid.currentValue(), 0.)
            dialog.theme.setCurrentText('The Developer')
            self.assertFalse(button.icon().isNull())
        with patch.object(dialog, '_open_url') as opened:
            button.click()
            opened.assert_called_once_with('https://iruixos.com/#linkwatch')

    def test_dark_accent_is_conditional_and_remembered(self):
        original = Settings(expected_speed=0, accent='Coral')
        dialog = self.dialog(original)
        accent_label = dialog.form.labelForField(dialog.accent)
        self.assertTrue(dialog.accent.isVisible())
        self.assertTrue(accent_label.isVisible())
        dialog.accent.setCurrentText('Tangerine')
        for theme in ('Retro Terminal', 'Aero', 'Vapourwave'):
            with self.subTest(theme=theme):
                dialog.theme.setCurrentText(theme)
                self.assertFalse(accent_label.isVisible())
                self.assertFalse(dialog.accent.isVisible())
                self.assertFalse(dialog.accent.isEnabled())
        dialog.accept()
        committed = dialog.settings()
        self.assertEqual((committed.theme, committed.accent), ('Vapourwave', 'Tangerine'))

        reopened = self.dialog(committed)
        self.assertFalse(reopened.accent.isVisible())
        reopened.theme.setCurrentText('Dark')
        self.assertTrue(reopened.accent.isEnabled())
        self.assertTrue(reopened.form.labelForField(reopened.accent).isVisible())
        self.assertEqual(reopened.accent.currentText(), 'Tangerine')
        reopened.reject()
        self.assertEqual(committed.theme, 'Vapourwave')

    def test_save_button_remains_visible_on_short_displays(self):
        dialog = self.dialog(Settings())
        dialog.resize(560, 360)
        self.qt.processEvents()
        scroll = dialog.pages.currentWidget()
        self.assertIsInstance(scroll, QScrollArea)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        buttons = dialog.findChild(QDialogButtonBox)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        top = save.mapTo(dialog, QPoint())
        self.assertTrue(dialog.rect().contains(save.rect().translated(top)))
        self.assertTrue(save.isVisible())
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        self.qt.processEvents()
        self.assertEqual(save.mapTo(dialog, QPoint()), top)
        QTest.mouseClick(save, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_sections_keyboard_navigation_and_theme_tiles(self):
        dialog = self.dialog(Settings())
        dialog.resize(792, 586)
        self.qt.processEvents()
        self.assertEqual(dialog.sections.count(), dialog.pages.count())
        self.assertEqual(dialog.pages.currentWidget().accessibleName(), 'Appearance')
        dialog.sections.setFocus()
        QTest.keyClick(dialog.sections, Qt.Key.Key_Down)
        self.assertEqual(dialog.pages.currentWidget().accessibleName(), 'Adapter')
        QTest.keyClick(dialog.sections, Qt.Key.Key_Home)
        self.assertTrue(dialog.theme.checkedButton().isVisible())
        changes = []
        dialog.theme_preview.connect(lambda theme, accent: changes.append((theme, accent)))
        QTest.mouseClick(dialog.theme.button(1), Qt.MouseButton.LeftButton, pos=QPoint(20, 15))
        self.assertEqual(changes, [('Graphite', 'Pink')])
        self.assertFalse(dialog.accent.isVisible())
        self.assertEqual(dialog.theme.columns, 4)
        for key, expected in ((Qt.Key.Key_Down, 'Skyline'), (Qt.Key.Key_Left, 'Vapourwave'),
                              (Qt.Key.Key_Up, 'Dark'), (Qt.Key.Key_End, 'The Developer'),
                              (Qt.Key.Key_Home, 'Dark')):
            QTest.keyClick(dialog.theme.checkedButton(), key)
            self.assertEqual(dialog.theme.currentText(), expected)
        self.assertTrue(dialog.accent.isVisible())
        dialog.accent.setCurrentText('Coral')
        self.assertEqual(changes[-1], ('Dark', 'Coral'))

    def test_theme_tiles_reflow_and_keyboard_follows_visible_rows(self):
        dialog = self.dialog(Settings())
        self.assertEqual(tuple(t.text() for t in dialog.theme.buttons()), THEME_NAMES)
        self.assertEqual(THEME_NAMES[-2:], ('Skyline', 'The Developer'))
        for width, columns in ((792, 4), (560, 2), (669, 2), (670, 3), (769, 3), (770, 4), (792, 4)):
            dialog.resize(width, 586)
            self.qt.processEvents()
            self.assertEqual(dialog.theme.columns, columns)
            tiles = dialog.theme.buttons()
            for i, tile in enumerate(tiles):
                row, col = divmod(i, columns)
                self.assertEqual(dialog.theme.grid.itemAtPosition(row, col).widget(), tile)
                self.assertTrue(tile.isVisible())
                self.assertFalse(tile.grab().isNull())
                self.assertTrue(all(not tile.geometry().intersects(t.geometry()) for t in tiles[:i]))
            dialog.theme.setCurrentText('Dark')
            QTest.keyClick(tiles[0], Qt.Key.Key_Down)
            self.assertEqual(dialog.theme.currentText(), THEME_NAMES[columns])
            QTest.keyClick(dialog.theme.checkedButton(), Qt.Key.Key_End)
            self.assertTrue(dialog.highlight.isVisible())
            self.assertFalse(dialog.accent.isVisible())

    def test_custom_highlight_live_preview_cancel_commit_and_defaults(self):
        original = Settings(theme='The Developer', accent='Tangerine', developer_highlight=HIGHLIGHTS['Violet Purple'])
        dialog = self.dialog(original)
        changes = []
        dialog.theme_preview.connect(lambda theme, accent: changes.append((theme, accent)))

        def edit(picker):
            picker.show()
            self.qt.processEvents()
            self.assertEqual(picker.presets.checkedButton().text(), 'Violet Purple')
            QTest.keyClick(picker.presets.checkedButton(), Qt.Key.Key_Up)
            self.assertEqual(picker.field.text(), HIGHLIGHTS['Refined Cyan'].upper())
            for i, (name, ink) in enumerate(TRACE_HIGHLIGHTS.items()):
                tile = picker.presets.button(i)
                QTest.mouseClick(tile, Qt.MouseButton.LeftButton)
                self.assertEqual(picker.field.text(), ink.upper())
                self.assertEqual(changes[-1], ('The Developer', ink))
                self.assertEqual(picker.presets.checkedButton().text(), name)
            picker.reset.click()
            self.assertEqual(picker.value, DEFAULT_HIGHLIGHT)
            for invalid in ('', '##012345', '12345', '#12345678', 'red', '98xx12'):
                picker.field.setText(invalid)
                self.assertFalse(picker.apply.isEnabled())
                self.assertEqual(dialog.developer_highlight, DEFAULT_HIGHLIGHT)
            picker.field.setText(' 10aB09 ')
            self.assertTrue(picker.apply.isEnabled())
            self.assertIsNone(picker.presets.checkedButton())
            self.assertEqual(changes[-1], ('The Developer', '#10ab09'))
            if cancel:
                QTest.keyClick(picker, Qt.Key.Key_Escape)
            else:
                picker.apply.click()
            return picker.result()

        with patch.object(HighlightDialog, 'exec', edit):
            for cancel in (True, False):
                dialog.choose_highlight()
                expected = original.developer_highlight if cancel else '#10ab09'
                self.assertEqual(dialog.settings().theme_accent, expected)
                self.assertEqual(dialog.settings().developer_highlight, original.developer_highlight)
                self.assertEqual(changes[-1], ('The Developer', expected))
        dialog.theme.setCurrentText('Skyline')
        self.assertFalse(dialog.accent.isVisible() or dialog.highlight.isVisible())
        dialog.theme.setCurrentText('Dark')
        self.assertEqual(changes[-1], ('Dark', 'Tangerine'))
        dialog.theme.setCurrentText('The Developer')
        self.assertEqual(changes[-1], ('The Developer', '#10ab09'))
        self.assertEqual(dialog.draft.developer_highlight, original.developer_highlight)
        dialog.restore_defaults()
        self.assertEqual(dialog.settings().developer_highlight, DEFAULT_HIGHLIGHT)
        self.assertIsNone(dialog.settings().trace_developer_highlight)
        self.assertEqual(dialog.settings().theme, 'Dark')

    def test_legacy_picker_has_no_hex_control_and_preserves_a_previous_custom_value(self):
        original = Settings(theme='The Developer', ui_style='Legacy', developer_highlight='#123456')
        dialog = self.dialog(original)
        self.assertNotIn('hex', dialog.highlight_note.text().lower())
        self.assertEqual(dialog.highlight.text(), 'Saved colour…')

        def edit(picker):
            picker.show()
            self.qt.processEvents()
            self.assertEqual([tile.text() for tile in picker.presets.buttons()], list(HIGHLIGHTS))
            self.assertFalse(picker.findChildren(QLineEdit))
            self.assertIsNone(picker.presets.checkedButton())
            self.assertEqual(picker.value, original.developer_highlight)
            if action != 'keep':
                picker.reset.click()
                self.assertEqual(picker.value, DEFAULT_HIGHLIGHT)
                QTest.keyClick(picker.presets.button(0), Qt.Key.Key_End)
                self.assertEqual(picker.value, HIGHLIGHTS['Electric Cyan'])
                self.assertEqual(dialog.highlight.text(), 'Electric Cyan…')
            if action == 'cancel':
                picker.reject()
            else:
                picker.apply.click()
            return picker.result()

        with patch.object(HighlightDialog, 'exec', edit):
            for action in ('keep', 'cancel', 'save'):
                dialog.choose_highlight()
                expected = HIGHLIGHTS['Electric Cyan'] if action == 'save' else '#123456'
                self.assertEqual(dialog.settings().theme_accent, expected)
        dialog.ui_style.setCurrentText('Trace')
        self.assertEqual(dialog.settings().theme_accent, '#123456')
        self.assertIn('hex', dialog.highlight_note.text().lower())

    def test_trace_only_swatches_and_keyboard_navigation_follow_the_layout(self):
        # An older custom hex matching a new preset must stay unnamed in Legacy.
        old = TRACE_HIGHLIGHTS['Sakura Pink']
        dialog = self.dialog(Settings(theme='The Developer', developer_highlight=old))

        def edit(picker):
            picker.show()
            self.qt.processEvents()
            self.assertIsNotNone(picker.findChild(QLineEdit, 'highlightHex'))
            self.assertEqual(picker.presets.checkedButton().text(), 'Sakura Pink')
            QTest.keyClick(picker.presets.checkedButton(), Qt.Key.Key_End)
            self.assertEqual(picker.presets.checkedButton().text(), 'Garnet Red')
            self.assertEqual(picker.field.text(), TRACE_HIGHLIGHTS['Garnet Red'].upper())
            picker.apply.click()
            return picker.result()

        with patch.object(HighlightDialog, 'exec', edit):
            dialog.choose_highlight()
        for style, label in [('Legacy', 'Saved colour'), ('Trace', 'Garnet Red')]:
            dialog.ui_style.setCurrentText(style)
            self.assertEqual(dialog.highlight.text(), label + '…')
            self.assertEqual(dialog.theme.highlight, dialog.developer_highlight)
        saved = dialog.settings()
        self.assertEqual(saved.theme_accent, TRACE_HIGHLIGHTS['Garnet Red'])
        self.assertEqual(saved.developer_highlight, old)

    def test_adapter_review_and_drafts_survive_page_and_device_switches(self):
        devices = {'eth0': Adapter('eth0', 'wired', 'Ethernet', True, False),
                   'wlan0': Adapter('wlan0', 'wifi', 'Wireless', True, True)}
        settings = Settings(interface='eth0', adapter_id='wired', expected_speed=0)
        dialog = self.dialog(settings, devices, Snapshot('eth0', state='UP', speed=2500))
        self.assertTrue(dialog.review_note.isVisible())
        self.assertEqual(dialog.pages.currentWidget().accessibleName(), 'Adapter')
        dialog.alias.setText('Office')
        dialog.use_speed.click()
        self.assertEqual(dialog.speed.value(), 2500)
        dialog.auto_speed.click()
        self.assertTrue(dialog.speed.isEnabled())
        dialog.speed.setValue(1000)
        dialog.iface.setCurrentIndex(dialog.iface.findData('wlan0'))
        self.assertEqual(dialog.alias.text(), '')
        self.assertFalse(dialog.speed.isEnabled())
        self.assertIn('Wi-Fi', dialog.speed_note.text())
        dialog.alias.setText('Roaming')
        dialog.sections.setCurrentRow(2)
        dialog.interval.setValue(11)
        dialog.sections.setCurrentRow(1)
        dialog.iface.setCurrentIndex(dialog.iface.findData('eth0'))
        self.assertEqual((dialog.alias.text(), dialog.speed.value()), ('Office', 1000))
        self.assertFalse(dialog.auto_speed.isChecked())
        saved = dialog.settings()
        self.assertEqual(saved.aliases, {'wired': 'Office', 'wifi': 'Roaming'})
        self.assertEqual(saved.reviewed_inventory, inventory_signature(devices))
        self.assertEqual((saved.reviewed_adapter, saved.interval), ('wired', 11))
        self.assertFalse(settings.aliases)
        reopened = self.dialog(saved, devices)
        self.assertEqual(reopened.pages.currentWidget().accessibleName(), 'Appearance')
        self.assertTrue(reopened.review_note.isHidden())

    def test_defaults_are_reversible_and_do_not_reset_devices_or_updates(self):
        settings = Settings(adapter_id='nic', aliases={'nic': 'Lab'}, expected_speed=500,
                            auto_speed=False, interval=7, hardware_interval=120, auto_select=False,
                            ui_style='Legacy', table_density='Compact', reduce_motion=True, trace_traffic_view='overlay',
                            theme='Aero', accent='Coral', traffic_view='tabs', notifications=False,
                            log_drops=True, exclude_firewall=False, journal_exclusions=('noise',),
                            startup_mode='window', automatic_updates=False, include_prereleases=True,
                            update_interval_hours=12, speed_profiles={'other': (10, False)})
        dialog = self.dialog(settings, login=True)
        with patch('linkwatch.core.Settings.save') as write:
            dialog.defaults.click()
            new = dialog.settings()
            dialog.reject()
            write.assert_not_called()
        self.assertEqual(settings.theme, 'Aero')
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertTrue(dialog.autostart.isChecked())
        defaults = Settings()
        for field in ('interval', 'hardware_interval', 'auto_select', 'theme', 'accent', 'traffic_view',
                      'ui_style', 'trace_traffic_view', 'table_density', 'reduce_motion',
                      'notifications', 'log_drops', 'exclude_firewall', 'journal_exclusions', 'startup_mode'):
            self.assertEqual(getattr(new, field), getattr(defaults, field), field)
        for field in ('interface', 'adapter_id', 'aliases', 'speed_profiles', 'expected_speed',
                      'auto_speed', 'automatic_updates', 'include_prereleases', 'update_interval_hours'):
            self.assertEqual(getattr(new, field), getattr(settings, field), field)

    def test_invalid_filter_returns_to_the_field_before_save(self):
        dialog = self.dialog(Settings())
        for text in ('x' * 201, '\n'.join(str(i) for i in range(51))):
            dialog.exclusions.setPlainText(text)
            dialog.sections.setCurrentRow(0)
            with patch.object(QMessageBox, 'warning') as warning:
                dialog.validate()
                warning.assert_called_once()
            self.assertTrue(dialog.isVisible())
            self.assertTrue(dialog.exclusions.isVisible())
            self.assertEqual(dialog.pages.currentWidget().accessibleName(), 'Events')
        dialog.exclusions.setPlainText('  hello  \nworld\nhello\n\n')
        dialog.validate()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.settings().journal_exclusions, ('hello', 'world'))

    def test_small_pages_fit_and_controls_remain_separate(self):
        dialog = self.dialog(Settings(adapter_id='nic'), {
            'enp6s0': Adapter('enp6s0', 'nic', 'Long model name ' * 10, True, False)})
        dialog.resize(560, 360)
        for theme in THEME_NAMES:
            dialog.theme.setCurrentText(theme)
            for index in range(dialog.sections.count()):
                dialog.sections.setCurrentRow(index)
                self.qt.processEvents()
                page = dialog.pages.currentWidget()
                with self.subTest(theme=theme, page=page.accessibleName()):
                    self.assertEqual(page.horizontalScrollBar().maximum(), 0)
                    self.assertTrue(dialog.defaults.isVisible())
                    for card in page.findChildren(QFrame, 'settingsCard'):
                        controls = [w for w in card.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                                    if w.isVisible()]
                        for i, control in enumerate(controls):
                            self.assertTrue(card.rect().contains(control.geometry()), control.objectName())
                            for other in controls[i+1:]:
                                self.assertFalse(control.geometry().intersects(other.geometry()),
                                                 (control.objectName(), other.objectName()))

    def test_interval_steppers_and_keyboard_input(self):
        dialog = self.dialog(Settings())
        dialog.sections.setCurrentRow(2)
        self.qt.processEvents()
        field = dialog.interval
        option = QStyleOptionSpinBox()
        field.initStyleOption(option)
        for part, value in ((QStyle.SubControl.SC_SpinBoxUp, 3), (QStyle.SubControl.SC_SpinBoxDown, 2)):
            rect = field.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, part, field)
            QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=rect.center())
            self.assertEqual(field.value(), value)
        QTest.keyClick(field, Qt.Key.Key_Up)
        self.assertEqual(field.value(), 3)
