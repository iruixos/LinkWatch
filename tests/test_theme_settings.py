"""Preference migration, section navigation and draft edits."""
import json
import os
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from linkwatch.core import Settings, Snapshot
from linkwatch.discovery import Adapter, inventory_signature

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFrame, QMessageBox,
                                    QScrollArea, QStyle, QStyleOptionSpinBox, QWidget)
    from linkwatch.app import SettingsDialog
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


class AppearanceSettingsTests(unittest.TestCase):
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
            for key, value in [('theme', 'Neon'), ('theme', []), ('accent', 'Green'), ('accent', {})]:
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
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog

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
        self.assertEqual(changes, [('Retro Terminal', 'Pink')])
        self.assertFalse(dialog.accent.isVisible())
        for key, expected in ((Qt.Key.Key_Down, 'Vapourwave'), (Qt.Key.Key_Left, 'Aero'),
                              (Qt.Key.Key_Up, 'Dark'), (Qt.Key.Key_End, 'Vapourwave'),
                              (Qt.Key.Key_Home, 'Dark')):
            QTest.keyClick(dialog.theme.checkedButton(), key)
            self.assertEqual(dialog.theme.currentText(), expected)
        self.assertTrue(dialog.accent.isVisible())
        dialog.accent.setCurrentText('Coral')
        self.assertEqual(changes[-1], ('Dark', 'Coral'))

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
        for theme in ('Dark', 'Retro Terminal', 'Aero', 'Vapourwave'):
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
