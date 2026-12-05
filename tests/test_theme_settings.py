"""Preference migration and visibility of the Dark-only accent."""
import json
import os
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from linkwatch.core import Settings, Snapshot

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication, QDialogButtonBox, QScrollArea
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

    def dialog(self, settings):
        dialog = SettingsDialog(settings, None, {}, lambda: Snapshot(settings.interface))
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
        scroll = dialog.findChild(QScrollArea)
        buttons = dialog.findChild(QDialogButtonBox)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        self.assertTrue(dialog.rect().contains(buttons.geometry()))
        self.assertTrue(buttons.button(QDialogButtonBox.StandardButton.Save).isVisible())
