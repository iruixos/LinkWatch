"""Offscreen checks of dashboard layout, appearance and interaction."""
import os
import re
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QPushButton
    from linkwatch import app, updates
    from linkwatch.appearance import ACCENTS, THEME_NAMES
    from linkwatch.brandcredit import BrandCredit
    from linkwatch.core import Event, Settings, Snapshot, Store
    from linkwatch.discovery import Adapter, inventory_signature
    from linkwatch.neighbors import NeighborSnapshot
    from linkwatch.traffic import HELPER_MISSING, WAITING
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
        # Exercise the original dashboard and its banner, graph and footer.
        # Trace and transitions between the two styles have their own suite.
        settings = Settings(interface=device.name, adapter_id=device.identity, notifications=False, ui_style='Legacy',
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
        # processEvents() by itself leaves windows and modal dialogs in the
        # application until a real event loop processes their deferred deletes.
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.qt.processEvents()

    def test_ctrl_q_quits_from_a_dashboard_child_with_the_tray_available(self):
        with (patch.object(app.QSystemTrayIcon, 'isSystemTrayAvailable', return_value=True),
              patch.object(self.qt, 'quit') as quit_application):
            self.window.close()
            quit_application.assert_not_called()
            self.assertFalse(self.window.isVisible())
            self.window.show_window()
            self.window.prefs.setFocus()
            self.qt.processEvents()
            QTest.keyClick(self.window.prefs, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
            quit_application.assert_called_once_with()

    def test_preferences_keep_the_dashboard_maximized(self):
        w = self.window
        w.showMaximized()
        self.qt.processEvents()
        self.assertTrue(w.isMaximized())
        size = w.size()
        opened = []

        def cancel(dialog):
            opened.append((w.isMaximized(), w.size()))
            return QDialog.DialogCode.Rejected

        with (patch.object(app, 'discover', return_value=self.adapters),
              patch.object(w, 'tick_hardware')):
            w.prefs.click()
            w.preferences_dialog.done(cancel(w.preferences_dialog))
            self.assertEqual(opened, [(True, size)])
            self.assertTrue(w.isMaximized())
            self.assertEqual(w.size(), size)

    def test_activation_restores_the_previous_dashboard_state(self):
        w = self.window
        w.showMaximized()
        self.qt.processEvents()
        w.hide()
        w.tray_clicked(app.QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(w.isVisible())
        self.assertTrue(w.isMaximized())

        w.showMinimized()
        w.show_window()
        self.assertFalse(w.isMinimized())
        self.assertTrue(w.isMaximized())

        w.showNormal()
        w.showMinimized()
        w.show_window()
        self.assertFalse(w.isMinimized())
        self.assertFalse(w.isMaximized())

    def test_startup_modes_and_explicit_minimized_override(self):
        w = self.window
        with patch.object(app.QSystemTrayIcon, 'isSystemTrayAvailable', return_value=True):
            for mode in ('login-tray', 'tray', 'window'):
                w.settings = replace(w.settings, startup_mode=mode)
                for login in (True, False):
                    with self.subTest(mode=mode, login=login):
                        w.hide()
                        w.show_on_startup(login=login, minimized=False)
                        self.assertEqual(w.isVisible(), mode == 'window' or (mode == 'login-tray' and not login))
            w.hide()
            w.show_on_startup(login=False, minimized=True)
            self.assertFalse(w.isVisible())
            w.tray_clicked(app.QSystemTrayIcon.ActivationReason.Trigger)
            self.assertTrue(w.isVisible())

    def test_late_or_missing_tray(self):
        w = self.window
        w.hide()
        with (patch.object(app.QSystemTrayIcon, 'isSystemTrayAvailable', return_value=False) as tray,
              patch.object(app.QTimer, 'singleShot') as wait):
            w.show_on_startup(login=True, minimized=False)
            self.assertFalse(w.isVisible())
            wait.assert_called_once()
            tray.return_value = True
            wait.call_args.args[1]()
            self.assertFalse(w.isVisible())
            tray.return_value = False
            w.show_on_startup(login=True, minimized=False)
            wait.call_args.args[1]()
            self.assertTrue(w.isVisible())
            w.hide()
            w.show_on_startup(login=False, minimized=True)
            self.assertTrue(w.isVisible())

    def test_edit_startup_without_restarting_monitor(self):
        w = self.window
        desktop = self.profile / 'autostart' / f'{app.APP_ID}.desktop'
        desktop.parent.mkdir()
        desktop.write_text('[Desktop Entry]\nExec="/old/linkwatch-launch" --minimized\n')
        original = desktop.read_bytes()

        def choose(mode, login, accepted=True):
            def edit(dialog):
                self.assertEqual(dialog.autostart.isChecked(), desktop.exists())
                self.assertEqual(dialog.startup_mode.currentData(), w.settings.startup_mode)
                dialog.autostart.setChecked(login)
                dialog.startup_mode.setCurrentIndex(dialog.startup_mode.findData(mode))
                return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected
            w.open_preferences()
            w.preferences_dialog.done(edit(w.preferences_dialog))

        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile), APPIMAGE=''),
              patch.object(app, 'discover', return_value=self.adapters),
              patch.object(w, 'tick_hardware'), patch.object(w, 'start_monitor') as restart):
            choose('tray', False, accepted=False)
            self.assertEqual(w.settings.startup_mode, 'login-tray')
            self.assertEqual(desktop.read_bytes(), original)
            choose('window', True)
            self.assertIn(' --login\n', desktop.read_text())
            self.assertNotIn('--minimized', desktop.read_text())
            self.assertEqual(Settings.load().startup_mode, 'window')
            choose('window', False)
            self.assertFalse(desktop.exists())
            choose('tray', False)
            self.assertFalse(desktop.exists())
            self.assertEqual(Settings.load().startup_mode, 'tray')
            choose('tray', True)
            self.assertTrue(desktop.is_file())
            self.assertTrue(w.isVisible())
            restart.assert_not_called()

    def start_updates(self):
        for stub in (patch.object(app, 'discover', return_value=self.adapters),
                     patch.object(self.window, 'tick_hardware')):
            stub.start()
            self.addCleanup(stub.stop)
        dialog = self.window.updates
        dialog.receive({'type': 'hello', 'supported': True})
        self.assertTrue(dialog.auto.isActive())
        self.assertFalse(dialog.isVisible())
        return dialog

    def ready_message(self, revision=1):
        prefix, patch_number = re.match(r'^(\d+\.\d+)\.(\d+)', app.VERSION).groups()
        next_version = f'{prefix}.{int(patch_number) + 1}'
        return {'type': 'ready', 'version': next_version, 'revision': revision, 'id': 'a'*64}

    def test_linked_settings_share_choices_without_local_schedule_or_stale_offer(self):
        page = self.start_updates()
        independent = self.window.settings
        options = dict(automatic=True, interval=12, include_prereleases=False)
        shared = dict(generation=1, preferences=options, pause_until=0, pause_all=0, held=False)
        with patch.object(page, 'send') as send, patch.object(app, 'save_preferences'):
            page.receive(dict(type='coordination', verity=shared))
            self.assertFalse(page.auto.isActive() or page.periodic.isActive())
            page.present()
            self.assertTrue(page.hold.isVisible() and page.pause.isVisible())
            self.assertEqual(page.update_interval.currentData(), 12)
            self.assertFalse(page.include_prereleases.isChecked())
            page.include_prereleases.click()
            page.hold.click()
            page.pause.setCurrentIndex(page.pause.findData('month'))
            page.update_interval.setCurrentIndex(page.update_interval.findData(24))
            page.editor.save_button.click()
            new = dict(options, include_prereleases=True, interval=24)
            send.assert_called_once_with(type='sync_preferences', generation=1, held=True, pause='month',
                                         preferences=new)
            self.assertEqual(self.window.settings.include_prereleases, independent.include_prereleases)
            self.assertEqual(self.window.settings.update_interval_hours, independent.update_interval_hours)
            page.receive(dict(type='coordination', saved=True, verity=dict(
                shared, generation=2, preferences=new, held=True, pause_until=1)))
            page.present()
            self.assertTrue(page.hold.isChecked() and page.include_prereleases.isChecked())
            self.assertFalse(page.check_updates.isEnabled())
            self.assertGreater(page.pause.findData('resume'), 0)
            page.receive(dict(type='coordination', verity=dict(shared, generation=3)))
            self.assertFalse(page.hold.isChecked() or page.include_prereleases.isChecked())
            self.assertEqual(page.update_interval.currentData(), 12)
            self.assertTrue(page.check_updates.isEnabled())
            page.editor.reject()
            self.assertFalse(page.periodic.isActive())

    def test_all_update_shortcuts_reuse_preferences_and_keep_edits(self):
        w = self.window
        page = self.start_updates()
        with patch.object(page, 'send') as send, patch.object(app, 'save_preferences') as save:
            page.auto.stop()
            for style in ('Legacy', 'Trace'):
                w.open_preferences(about=True)
                editor = w.preferences_dialog
                editor.ui_style.setCurrentText(style)
                editor.alias.setText('Edited adapter')
                editor.about_updates.click()
                self.assertIs(editor, page.window())
                self.assertIs(editor, self.qt.activeModalWidget())
                self.assertEqual(editor.sections.currentItem().text(), 'Updates')
                for shortcut in (page.action.trigger, w.version_label.click):
                    editor.sections.setCurrentRow(editor.monitoring_index)
                    shortcut()
                    self.assertIs(w.preferences_dialog, editor)
                    self.assertTrue(page.isVisible())
                    self.assertEqual(editor.alias.text(), 'Edited adapter')
                self.assertFalse(page.isWindow())
                editor.reject()
                self.assertIsNone(w.preferences_dialog)
                self.assertIs(page.parent(), w)
            save.assert_not_called()
            send.assert_not_called()

    def test_unsaved_channel_is_manual_only_and_cancel_discards_late_result(self):
        page = self.start_updates()
        offer = dict(self.ready_message(), prerelease=True)
        with patch.object(page, 'send') as send:
            page.present()
            page.include_prereleases.click()
            page.startup_check()
            page.periodic_check()
            send.assert_not_called()
            page.check_updates.click()
            send.assert_called_once_with(type='check', include_prereleases=True)
            page.receive(dict(offer, type='progress', received=10, total=50))
            page.editor.reject()
            self.assertIsNone(page.editor)
            self.assertFalse(page.include_prereleases.isChecked())
            page.receive(dict(offer, type='progress', received=50, total=50))
            page.receive(offer)
            self.assertEqual(page.state, 'idle')
            self.assertFalse(self.window.version_label.ready or page.pending or page.notice_pending)
            self.assertFalse(page.isVisible())
            self.assertTrue(page.periodic.isActive())
            page.periodic_check()
            send.assert_called_with(type='check', include_prereleases=False)

    def test_cancel_channel_edit_restores_offer_until_another_check(self):
        page = self.start_updates()
        with patch.object(page, 'send') as send:
            page.startup_check()
            offer = self.ready_message()
            page.receive(offer)
            page.include_prereleases.click()
            self.assertFalse(page.install.isVisible() or self.window.version_label.ready)
            page.editor.reject()
            self.assertTrue(self.window.version_label.ready)
            self.assertEqual(page.pending, offer['id'])
            page.present()
            self.assertTrue(page.install.isVisible())
            page.include_prereleases.click()
            page.check_updates.click()
            page.receive(dict(offer, id='b'*64, prerelease=True))
            page.editor.reject()
            self.assertFalse(page.pending or self.window.version_label.ready)
            self.assertEqual(send.call_count, 2)

    def test_ready_during_an_edit_does_not_steal_focus_or_discard_the_draft(self):
        page = self.start_updates()
        w = self.window
        with patch.object(page, 'send') as send, patch.object(app, 'save_preferences') as save:
            page.startup_check()
            w.open_preferences(monitoring=True)
            editor = w.preferences_dialog
            editor.interval.setValue(8)
            page.receive(self.ready_message())
            page.show_pending()
            self.assertIs(self.qt.activeModalWidget(), editor)
            self.assertEqual(editor.sections.currentRow(), editor.monitoring_index)
            self.assertFalse(page.isVisible() or page.notice_pending)
            self.assertTrue(w.version_label.ready)
            editor.show_updates()
            self.assertTrue(page.install.isVisible())
            self.assertEqual(editor.interval.value(), 8)
            page.dismiss.click()
            self.assertEqual(page.title.text(), 'Restart postponed')
            self.assertTrue(page.isVisible() and page.deferred)
            editor.sections.setCurrentRow(editor.monitoring_index)
            editor.show_updates()
            self.assertTrue(page.install.isVisible())
            editor.reject()
            page.show_pending()
            self.assertIsNone(w.preferences_dialog)
            self.assertEqual(send.call_count, 1)
            save.assert_not_called()

    def test_restart_requires_explicit_consent_to_discard_unsaved_changes(self):
        page = self.start_updates()
        w = self.window
        answers = []

        def respond():
            message = self.qt.activeModalWidget()
            if isinstance(message, app.QMessageBox):
                answers.append((message.parent(), message.standardButton(message.defaultButton())))
                if len(answers) == 1:
                    message.defaultButton().click()
                else:
                    for button in message.buttons():
                        if message.buttonRole(button) == app.QMessageBox.ButtonRole.DestructiveRole:
                            button.click()
                            return
                    message.reject()

        with patch.object(page, 'send') as send, patch.object(app, 'save_preferences') as save:
            page.startup_check()
            page.receive(self.ready_message())
            editor = page.editor
            editor.alias.setText('Unsaved name')
            QTimer.singleShot(0, respond)
            page.install.click()
            self.assertEqual(answers, [(editor, app.QMessageBox.StandardButton.Cancel)])
            self.assertEqual(editor.alias.text(), 'Unsaved name')
            self.assertEqual(page.state, 'ready')
            self.assertEqual(send.call_count, 1)
            editor.alias.clear()
            page.update_interval.setCurrentIndex(page.update_interval.findData(12))
            QTimer.singleShot(0, respond)
            page.install.click()
            self.assertEqual(answers, [(editor, app.QMessageBox.StandardButton.Cancel)] * 2)
            send.assert_called_with(type='install', id=self.ready_message()['id'], visible=True)
            self.assertFalse(editor.isEnabled())
            editor.reject()
            self.assertTrue(editor.isVisible())
            page.receive(dict(type='error', code='busy'))
            self.assertTrue(editor.isEnabled())
            self.assertEqual(page.update_interval.currentData(), 12)
            self.assertEqual(w.settings.update_interval_hours, 6)
            save.assert_not_called()

    def test_save_only_updates_keeps_pending_hardware_review_and_samplers(self):
        w = self.window
        original = w.settings = replace(w.settings, reviewed_adapter='previous-device')
        page = self.start_updates()
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)),
              patch.object(w, 'start_monitor') as restart, patch.object(w, 'check_inventory') as scan):
            page.present()
            page.include_prereleases.click()
            page.editor.save_button.click()
            scan.assert_not_called()
            restart.assert_not_called()
            self.assertEqual(w.settings, replace(original, include_prereleases=True))
            self.assertEqual(Settings.load(), w.settings)

    def test_normal_updates_page_fits_without_scrolling_and_picker_handles_escape(self):
        page = self.start_updates()
        with patch.object(page, 'send'):
            page.auto.stop()
            page.present()
            editor = page.editor
            editor.resize(828, 650)
            for theme in THEME_NAMES:
                editor.theme.setCurrentText(theme)
                for _ in range(3):
                    self.qt.processEvents()
                scroll = editor.pages.currentWidget()
                self.assertEqual(scroll.verticalScrollBar().maximum(), 0, theme)
                self.assertEqual(editor.sections.verticalScrollBar().maximum(), 0, theme)
                self.assertEqual(page.interval_label.text(), 'Repeat after startup')
                self.assertEqual(page.update_interval.currentText(), 'Every 6 hours')
                page.choose_version.click()
                page.receive(dict(type='versions', items=[self.version_option()]))
                self.assertTrue(page.browsing and page.picker.prepare.isVisible())
                self.assertFalse(page.automatic_updates.isVisible())
                QTest.keyClick(page.picker.versions, Qt.Key.Key_Escape)
                self.assertTrue(editor.isVisible() and page.automatic_updates.isVisible())
                self.assertFalse(page.browsing)

    def test_version_link_opens_all_update_controls_and_saves_opt_out(self):
        w = self.window
        dialog = self.start_updates()
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send,
              patch.object(w, 'start_monitor') as restart):
            QTest.mouseClick(w.version_label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(25, w.version_label.rect().center().y()))
            self.qt.processEvents()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertTrue(dialog.automatic_updates.isChecked())
            send.assert_called_once_with(type='check', include_prereleases=False)
            dialog.automatic_updates.click()
            self.assertFalse(dialog.auto.isActive())
            self.assertTrue(w.settings.automatic_updates)
            self.assertFalse(dialog.editor.settings().automatic_updates)
            self.assertIs(self.qt.activeModalWidget(), w.preferences_dialog)
            self.assertEqual(dialog.editor.sections.currentItem().text(), 'Updates')
            dialog.receive({'type': 'error', 'code': 'offline'})
            self.assertFalse(dialog.periodic.isActive())
            send.reset_mock()
            dialog.startup_check()
            send.assert_not_called()
            dialog.check_updates.click()
            self.assertEqual(dialog.state, 'checking')
            self.assertFalse(dialog.check_updates.isVisible())
            dialog.check()
            dialog.startup_check()
            send.assert_called_once_with(type='check', include_prereleases=False)
            for code, text in [('missing', 'updates-v1.json on'), ('signature_missing', 'updates-v1.json.sig'),
                               ('asset_missing', 'AppImage is missing'), ('tag', 'signed release tag')]:
                dialog.receive({'type': 'error', 'code': code})
                self.assertIn(text, dialog.description.text())
                self.assertFalse(dialog.install.isVisible())
                self.assertTrue(dialog.open_release.isVisible())
            dialog.check_updates.click()
            dialog.receive({'type': 'current'})
            self.assertIn('latest version', dialog.description.text())
            self.assertTrue(dialog.check_updates.isVisible())
            self.assertFalse(dialog.open_release.isVisible())
            self.assertEqual(send.call_count, 2)
            dialog.editor.save_button.click()
            self.assertFalse(Settings.load().automatic_updates)
            self.assertFalse(w.settings.automatic_updates)
            self.assertIsNone(self.qt.activeModalWidget())
            restart.assert_not_called()

    def test_preview_opt_in_and_dismissed_offer_on_opt_out(self):
        dialog = self.start_updates()
        dialog.present()
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send:
            self.assertFalse(dialog.include_prereleases.isChecked())
            dialog.include_prereleases.click()
            self.assertFalse(Settings.load().include_prereleases)
            self.assertTrue(dialog.editor.settings().include_prereleases)
            self.assertTrue(Settings.load().automatic_updates)
            dialog.check_updates.click()
            self.assertFalse(dialog.include_prereleases.isEnabled())
            send.assert_called_once_with(type='check', include_prereleases=True)
            offer = self.ready_message()
            dialog.receive(dict(offer, prerelease=True, version=offer['version'] + '-rc.1'))
            self.assertIn('Pre-release', dialog.title.text())
            self.assertTrue(dialog.install.isVisible())
            self.assertTrue(self.window.version_label.ready)
            dialog.include_prereleases.click()
            self.assertFalse(Settings.load().include_prereleases)
            self.assertFalse(dialog.pending)
            self.assertFalse(dialog.install.isVisible())
            self.assertFalse(self.window.version_label.ready)
            self.assertTrue(dialog.periodic.isActive())
            dialog.request_restart()
            self.assertEqual(send.call_count, 1)
            dialog.check_updates.click()
            send.assert_called_with(type='check', include_prereleases=False)
            with self.assertRaises(ValueError):
                dialog.receive(dict(self.ready_message(), prerelease=True))

    def version_option(self, **fields):
        return dict(dict(id='e'*64, version='1.0.10', revision=1, prerelease=False,
                         latest=True, downgrade=True), **fields)

    def save_previews(self, dialog):
        dialog.present()
        dialog.include_prereleases.click()
        dialog.editor.save_button.click()
        self.assertTrue(Settings.load().include_prereleases)
        dialog.present()

    def test_version_picker_waits_for_consent_and_returns_to_stable(self):
        dialog = self.start_updates()
        dialog.present()
        stable = self.version_option()
        early = self.version_option(id='f'*64, version='1.1.0-beta.2', prerelease=True,
                                    latest=False, downgrade=False)
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send,
              patch.object(updates, 'SIDE_BETA', False), patch.object(self.window, 'quit_app') as quit_app):
            self.save_previews(dialog)
            dialog.choose_version.click()
            self.assertTrue(dialog.browsing)
            self.assertFalse(dialog.auto.isActive() or dialog.periodic.isActive())
            dialog.periodic_check()
            dialog.picker.prepare.click()
            send.assert_called_once_with(type='versions', include_prereleases=True, refresh=False)
            dialog.receive(dict(type='versions', items=[stable, early]))
            picker = dialog.picker
            self.assertEqual(picker.versions.currentData(), stable)
            self.assertIn('Latest stable', picker.versions.currentText())
            QTest.keyClick(picker.versions, Qt.Key.Key_Down)
            self.assertIn('Pre-release', picker.versions.currentText())
            self.assertIn('may be less stable', picker.detail.text())
            QTest.keyClick(picker.versions, Qt.Key.Key_Up)
            self.assertIn('turns off pre-releases', picker.detail.text())
            self.assertEqual(send.call_count, 1)
            picker.prepare.click()
            send.assert_called_with(type='select', id=stable['id'])
            self.assertFalse(dialog.browsing)
            self.assertTrue(Settings.load().include_prereleases)
            dialog.receive(dict(stable, type='ready', selected=True))
            self.assertIn('downgrade', dialog.install.text())
            self.assertIn('Pre-releases will be turned off', dialog.description.text())
            QTest.keyClick(dialog, Qt.Key.Key_Return)
            dialog.dismiss.click()
            self.assertTrue(Settings.load().include_prereleases)
            dialog.request_restart()
            self.assertEqual(send.call_count, 2)
            dialog.present()
            with patch.object(Settings, 'save', side_effect=OSError):
                dialog.install.click()
                self.assertTrue(dialog.setting_error.isVisible())
                self.assertEqual(dialog.state, 'ready')
                self.assertEqual(send.call_count, 2)
            dialog.install.click()
            send.assert_called_with(type='switch', id=stable['id'], visible=True)
            self.assertFalse(Settings.load().include_prereleases)
            self.assertTrue(Settings.load().automatic_updates)
            quit_app.assert_not_called()
            dialog.receive(dict(type='quit', id=stable['id']))
            quit_app.assert_called_once()

    def test_picker_retry_recovers_without_downloading_or_losing_selection(self):
        dialog = self.start_updates()
        dialog.present()
        picker = dialog.picker
        stable = self.version_option()
        older = self.version_option(id='b'*64, version='1.0.9', latest=False)
        with patch.object(dialog, 'send') as send:
            dialog.choose_version.click()
            self.assertFalse(picker.refresh.isEnabled())
            dialog.receive(dict(type='versions', items=[stable], warning='feed'))
            self.assertTrue(picker.warning.isVisible())
            self.assertEqual(picker.count.text(), '1 verified')
            self.assertIn('GitHub', picker.warning.text())
            self.assertEqual(picker.refresh.text(), 'Retry')
            self.assertTrue(picker.prepare.isEnabled())
            picker.refresh.click()
            picker.refresh.click()
            picker.prepare.click()
            self.assertEqual(send.call_count, 2)
            send.assert_called_with(type='versions', include_prereleases=False, refresh=True)
            self.assertFalse(picker.prepare.isEnabled() or picker.versions.isEnabled())
            dialog.receive(dict(type='versions', items=[stable, older], warning=''))
            self.assertFalse(picker.warning.isVisible())
            self.assertEqual(picker.count.text(), '2 verified')
            self.assertEqual(picker.refresh.text(), 'Refresh')
            picker.versions.setCurrentIndex(1)
            picker.refresh.click()
            dialog.receive(dict(type='versions', items=[stable, older], warning='limited'))
            self.assertIn('limiting', picker.warning.text())
            self.assertEqual(picker.versions.currentData(), older)
            self.assertTrue(all(call.kwargs['type'] == 'versions' for call in send.call_args_list))
            self.assertFalse(dialog.auto.isActive() or dialog.periodic.isActive())
            picker.refresh.click()
            picker.back.click()
            dialog.receive(dict(type='versions', items=[stable]))
            self.assertFalse(dialog.browsing)
            self.assertTrue(dialog.auto.isActive())
            self.assertFalse(dialog.selection or dialog.pending)

    def test_version_picker_groups_and_dates_are_display_only(self):
        dialog = self.start_updates()
        dialog.present()
        picker = dialog.picker
        combo = picker.versions
        stable = self.version_option()
        beta = self.version_option(id='c'*64, version='1.1.0-beta.3', latest=False, prerelease=True)
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send:
            dialog.include_prereleases.click()
            dialog.choose_version.click()
            dialog.receive(dict(type='versions', items=[dict(beta, published_at='bad'),
                                dict(stable, published_at='2026-12-18T00:13:27Z')]))
            self.assertEqual(picker.count.text(), '2 verified')
            self.assertEqual(combo.count(), 4)
            for row, text in ((0, 'Stable releases'), (2, 'Pre-releases')):
                self.assertEqual(combo.itemText(row), text)
                self.assertFalse(combo.model().index(row, 0).flags() & Qt.ItemFlag.ItemIsSelectable)
                self.assertIsNone(combo.itemData(row))
            self.assertEqual(combo.currentData(), stable)
            self.assertIn('Dec 2026', combo.currentText())
            self.assertIn('(local time)', combo.toolTip())
            self.assertFalse(combo.itemIcon(1).isNull() or combo.itemIcon(3).isNull())
            QTest.keyClick(combo, Qt.Key.Key_Down)
            self.assertEqual(combo.currentData(), beta)
            self.assertIn('Date unavailable', combo.currentText())
            picker.refresh.click()
            dialog.receive(dict(type='versions', items=[stable, dict(beta, published_at='2026-12-18T12:00:00Z')]))
            self.assertEqual(combo.currentData(), beta)
            self.assertIn('Dec 2026', combo.currentText())
            picker.prepare.click()
            send.assert_called_with(type='select', id=beta['id'])
            dialog.receive(dict(beta, type='ready', selected=True))
            self.assertEqual(dialog.state, 'ready')

    def test_no_matching_stable_copy_never_offers_a_downgrade(self):
        dialog = self.start_updates()
        dialog.present()
        picker = dialog.picker
        with patch.object(dialog, 'send') as send:
            dialog.choose_version.click()
            dialog.receive(dict(type='versions', code='edition'))
            self.assertEqual(picker.refresh.text(), 'Refresh')
            self.assertIn('stable', picker.detail.text())
            self.assertIn('separately', picker.detail.text())
            self.assertFalse(picker.prepare.isEnabled() or picker.versions.isEnabled())
            picker.prepare.click()
            send.assert_called_once_with(type='versions', include_prereleases=False, refresh=False)

    def test_picker_cancel_and_stale_list_preserve_ready_update(self):
        dialog = self.start_updates()
        dialog.present()
        with patch.object(dialog, 'send') as send:
            dialog.choose_version.click()
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
            self.assertFalse(dialog.browsing)
            self.assertFalse(dialog.auto.isActive() or dialog.check_updates.isEnabled())
            dialog.receive(dict(type='versions', items=[self.version_option()]))
            self.assertTrue(dialog.auto.isActive() and dialog.check_updates.isEnabled())
            self.assertEqual(dialog.picker.versions.count(), 0)
            dialog.check_updates.click()
            original = self.ready_message()
            dialog.receive(original)
            dialog.choose_version.click()
            dialog.request_restart()
            send.assert_called_with(type='versions', include_prereleases=False, refresh=False)
            dialog.receive(dict(type='versions', code='offline'))
            self.assertFalse(dialog.picker.prepare.isEnabled())
            self.assertIn('GitHub', dialog.picker.detail.text())
            self.assertEqual(dialog.picker.refresh.text(), 'Retry')
            dialog.picker.refresh.click()
            dialog.receive(dict(type='versions', items=[self.version_option()]))
            self.assertTrue(dialog.picker.prepare.isEnabled())
            dialog.picker.back.click()
            self.assertEqual(dialog.pending, original['id'])
            self.assertEqual(dialog.state, 'ready')
            self.assertTrue(self.window.version_label.ready)
            dialog.choose_version.click()
            dialog.receive(dict(type='versions', items=[]))
            self.assertFalse(dialog.picker.prepare.isEnabled())
            self.assertIn('Include pre-releases', dialog.picker.detail.text())

    def test_manually_selected_preview_can_be_deferred_and_dismissed_by_opt_out(self):
        dialog = self.start_updates()
        dialog.present()
        early = self.version_option(version='1.1.0-beta.2', prerelease=True, latest=False, downgrade=False)
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send):
            dialog.include_prereleases.click()
            dialog.choose_version.click()
            dialog.receive(dict(type='versions', items=[early]))
            dialog.picker.prepare.click()
            dialog.receive(dict(early, type='progress', received=20, total=100))
            self.assertIn(early['version'], self.window.version_label.text())
            dialog.receive(dict(early, type='progress', received=100, total=100))
            dialog.receive(dict(early, type='ready', selected=True))
            self.assertEqual(dialog.title.text(), 'Pre-release 1.1.0-beta.2 is ready')
            dialog.dismiss.click()
            self.assertTrue(self.window.version_label.ready)
            dialog.present()
            dialog.include_prereleases.click()
            self.assertFalse(dialog.install.isVisible())
            self.assertIsNone(dialog.selection)
            self.assertFalse(Settings.load().include_prereleases)
            dialog.request_restart()
            send.assert_called_with(type='select', id=early['id'])

    def test_picker_rejects_preview_after_opt_out_or_unexpected_target(self):
        dialog = self.start_updates()
        dialog.present()
        with patch.object(dialog, 'send'):
            dialog.choose_version.click()
            with self.assertRaises(ValueError):
                dialog.receive(dict(type='versions', items=[self.version_option(latest=False, prerelease=True)]))
            dialog.picker.back.click()
            dialog.choose_version.click()
            item = self.version_option()
            dialog.receive(dict(type='versions', items=[item]))
            dialog.picker.prepare.click()
            with self.assertRaises(ValueError):
                dialog.receive(dict(item, type='ready', selected=True, id='f'*64))
            with self.assertRaises(ValueError):
                dialog.receive(dict(item, type='ready', selected=False))
            self.assertFalse(dialog.install.isVisible())
            self.assertFalse(dialog.pending)

    def test_picker_actions_fit_small_dashboard_across_themes(self):
        def settle():
            # The scroll area allocates its viewport before its child's wrapped layout.
            for _ in range(3):
                self.qt.processEvents()

        w = self.window
        w.resize(850, 680)
        dialog = self.start_updates()
        dialog.present()
        with patch.object(dialog, 'send'):
            for theme in THEME_NAMES:
                dialog.editor.theme.setCurrentText(theme)
                dialog.receive(dict(type='error', code='missing'))
                dialog.editor.resize(560, 410)
                settle()
                for button in (dialog.choose_version, dialog.open_release, dialog.check_updates):
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(), (theme, button.text()))
                dialog.choose_version.click()
                item = self.version_option()
                dialog.receive(dict(type='versions', items=[item], warning='limited'))
                settle()
                self.assertLess(dialog.height(), w.height())
                self.assertLess(dialog.width(), w.width())
                self.assertTrue(dialog.picker.prepare.isVisible())
                self.assertTrue(dialog.picker.warning.isVisible())
                self.assertTrue(dialog.picker.refresh.isVisible())
                warning = dialog.picker.warning
                self.assertGreaterEqual(warning.height(), warning.heightForWidth(warning.width()), theme)
                for button in (dialog.picker.back, dialog.picker.refresh, dialog.picker.prepare):
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(), theme)
                self.assertFalse(dialog.install.isVisible())
                detail = dialog.picker.detail
                self.assertGreaterEqual(detail.height(), detail.heightForWidth(detail.width()), theme)
                dialog.picker.prepare.click()
                dialog.receive(dict(item, type='ready', selected=True))
                settle()
                for label in (dialog.title, dialog.description):
                    self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()), theme)
                for button in (dialog.choose_version, dialog.install, dialog.dismiss):
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(), (theme, button.text()))

    def test_failed_preference_save_keeps_the_original_choice(self):
        dialog = self.start_updates()
        dialog.present()
        with patch.object(Settings, 'save', side_effect=OSError), patch.object(app.QMessageBox, 'warning') as warning:
            dialog.update_interval.setCurrentIndex(dialog.update_interval.findData(24))
            dialog.automatic_updates.click()
            dialog.include_prereleases.click()
            dialog.editor.save_button.click()
            warning.assert_called_once()
        self.assertEqual(dialog.update_interval.currentData(), 6)
        self.assertEqual(self.window.settings.update_interval_hours, 6)
        self.assertFalse(dialog.periodic.isActive())
        self.assertFalse(dialog.include_prereleases.isChecked())
        self.assertFalse(self.window.settings.include_prereleases)
        self.assertTrue(dialog.automatic_updates.isChecked())
        self.assertTrue(self.window.settings.automatic_updates)
        self.assertTrue(dialog.auto.isActive())

    def test_update_schedule_persists_and_respects_opt_out_and_startup_only(self):
        w = self.window
        dialog = self.start_updates()
        dialog.present()
        interval = dialog.update_interval
        self.assertEqual([interval.itemData(i) for i in range(interval.count())], [0, 1, 6, 12, 24])
        self.assertEqual(interval.currentData(), 6)
        self.assertEqual(dialog.auto.interval(), 0)
        self.assertFalse(dialog.periodic.isActive())

        def save():
            dialog.editor.save_button.click()
            self.assertIsNone(dialog.editor)
            dialog.present()

        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send:
            interval.setCurrentIndex(interval.findData(0))
            self.assertEqual(w.settings.update_interval_hours, 6)
            save()
            self.assertTrue(dialog.auto.isActive())
            dialog.startup_check()
            dialog.receive({'type': 'current'})
            self.assertFalse(dialog.auto.isActive() or dialog.periodic.isActive())
            dialog.periodic_check()
            self.assertEqual(send.call_count, 1)
            self.assertEqual(Settings.load().update_interval_hours, 0)
            for hours in (1, 6, 12, 24):
                interval.setCurrentIndex(interval.findData(hours))
                save()
                self.assertEqual(Settings.load().update_interval_hours, hours)
                self.assertTrue(dialog.periodic.isActive())
                self.assertEqual(dialog.periodic.interval(), hours * 3_600_000)
            with patch.object(Settings, 'save', side_effect=OSError), patch.object(app.QMessageBox, 'warning') as warning:
                interval.setCurrentIndex(interval.findData(1))
                save()
                warning.assert_called_once()
                self.assertEqual(interval.currentData(), 24)
                self.assertEqual(dialog.periodic.interval(), 24 * 3_600_000)
            dialog.automatic_updates.click()
            self.assertFalse(interval.isEnabled() or dialog.periodic.isActive())
            save()
            self.assertFalse(Settings.load().automatic_updates)
            dialog.periodic_check()
            self.assertEqual(send.call_count, 1)
            dialog.check_updates.click()
            dialog.receive({'type': 'current'})
            self.assertEqual(send.call_count, 2)
            self.assertFalse(dialog.periodic.isActive())
            dialog.automatic_updates.click()
            self.assertTrue(interval.isEnabled())
            self.assertFalse(dialog.periodic.isActive())
            save()
            self.assertTrue(dialog.periodic.isActive())
            self.assertEqual(dialog.periodic.interval(), 24 * 3_600_000)
            self.assertEqual(w.settings.update_interval_hours, 24)
            interval.setCurrentIndex(interval.findData(0))
            save()
            self.assertFalse(dialog.periodic.isActive())
            self.assertEqual(send.call_count, 2)

    def test_retry_backoff_exhaustion_and_recovery(self):
        dialog = self.start_updates()
        regular = 6 * 3_600_000
        with patch.object(dialog, 'send') as send:
            self.qt.processEvents()
            send.assert_called_once_with(type='check', include_prereleases=False)
            for minutes in (1, 5, 15, 360, 1):
                self.assertEqual(dialog.state, 'checking')
                dialog.receive(dict(type='error', code='offline'))
                self.assertTrue(dialog.periodic.isActive())
                self.assertEqual(dialog.periodic.interval(), minutes * 60_000)
                self.assertEqual('retry automatically' in dialog.description.text(), minutes != 360)
                self.assertFalse(dialog.isVisible() or dialog.notice_pending)
                dialog.periodic_check()
            dialog.receive(dict(type='current'))
            self.assertEqual(dialog.periodic.interval(), regular)
            for code in ('limited', 'signature', 'expired', 'missing', 'offline'):
                dialog.periodic_check()
                dialog.receive(dict(type='error', code=code))
                self.assertEqual(dialog.periodic.interval(), 60_000 if code == 'offline' else regular)
            dialog.check()
            dialog.receive(dict(type='error', code='offline'))
            self.assertEqual(dialog.periodic.interval(), regular)
            self.assertNotIn('retry automatically', dialog.description.text())

    def test_cancel_retries_and_keep_one_shot_checks_one_shot(self):
        dialog = self.start_updates()
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send'):
            dialog.startup_check()
            dialog.receive(dict(type='error', code='offline'))
            dialog.present()
            dialog.update_interval.setCurrentIndex(dialog.update_interval.findData(0))
            dialog.editor.save_button.click()
            dialog.present()
            self.assertFalse(dialog.periodic.isActive())
            self.assertNotIn('retry automatically', dialog.description.text())
            dialog.check_updates.click()
            dialog.receive(dict(type='error', code='offline'))
            self.assertFalse(dialog.periodic.isActive())
            dialog.update_interval.setCurrentIndex(dialog.update_interval.findData(1))
            dialog.editor.save_button.click()
            dialog.present()
            self.assertEqual(dialog.periodic.interval(), 3_600_000)
            dialog.choose_version.click()
            dialog.receive(dict(type='versions', items=[self.version_option()]))
            dialog.picker.prepare.click()
            dialog.receive(dict(type='error', code='offline'))
            self.assertEqual(dialog.periodic.interval(), 3_600_000)
            self.assertIsNone(dialog.selection)
            dialog.periodic_check()
            dialog.receive(dict(type='error', code='offline'))
            dialog.automatic_updates.click()
            self.assertFalse(dialog.periodic.isActive())
            self.assertNotIn('retry automatically', dialog.description.text())

    def test_download_footer_click_through_and_validation(self):
        w = self.window
        dialog = self.start_updates()
        ready = self.ready_message(revision=2)
        start = dict(ready, type='progress', received=0, total=1000)
        button = w.version_label
        original = button.text()
        with patch.object(dialog, 'send') as send:
            dialog.startup_check()
            dialog.receive(start)
            self.assertIn('downloading… (0%)', button.text())
            width = button.sizeHint().width()
            dialog.receive(dict(start, received=299))
            self.assertEqual(button.text(), f"LinkWatch {ready['version']} r2 downloading… (29%)")
            self.assertIn(button.text(), button.accessibleName())
            self.assertFalse(button.ready or dialog.isVisible())
            button.click()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertEqual(dialog.progress.value(), 29)
            dialog.editor.reject()
            send.assert_called_once()
            for change in (dict(id='b'*64), dict(version='3.1.0'), dict(revision=1), dict(total=2000),
                           dict(received=298), dict(received=1001), dict(total=True), dict(received=True)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    dialog.receive(start | {'received': 300} | change)
            with self.assertRaises(ValueError):
                dialog.receive(ready)
            dialog.receive(dict(start, received=1000))
            self.assertIn('verifying… (100%)', button.text())
            self.assertFalse(button.ready)
            self.assertEqual(button.sizeHint().width(), width)
            with self.assertRaises(ValueError):
                dialog.receive(dict(ready, id='c'*64))
            dialog.receive(ready)
            self.assertEqual(button.text(), original)
            self.assertTrue(button.ready)
            self.assertIn(ready['version'], button.accessibleDescription())

    def test_interrupted_download_clears_footer_and_stays_quiet(self):
        dialog = self.start_updates()
        button = self.window.version_label
        progress = dict(self.ready_message(), type='progress', received=1, total=8)
        with patch.object(dialog, 'send'):
            dialog.startup_check()
            dialog.receive(progress)
            dialog.receive(dict(type='error', code='offline'))
            self.assertFalse(dialog.isVisible() or button.ready)
            self.assertIn('interrupted', dialog.description.text())
            self.assertEqual(dialog.periodic.interval(), 60_000)
            self.assertEqual(button.text(), f'LinkWatch {app.VERSION}')
            dialog.periodic_check()
            dialog.receive(dict(progress, id='b'*64))
            dialog.disconnect_parent()
            self.assertFalse(dialog.periodic.isActive() or button.ready)
            self.assertEqual(button.text(), f'LinkWatch {app.VERSION}')

    def test_scheduled_checks_in_tray_retry_after_failure_and_never_overlap(self):
        w = self.window
        w.hide()
        dialog = self.start_updates()
        with patch.object(dialog, 'send') as send, patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)):
            dialog.startup_check()
            self.assertFalse(dialog.auto.isActive() or dialog.periodic.isActive())
            dialog.receive({'type': 'current'})
            self.assertTrue(dialog.periodic.isSingleShot() and dialog.periodic.isActive())
            self.assertEqual(dialog.periodic.interval(), 6 * 3_600_000)
            dialog.periodic.start(0)
            self.qt.processEvents()
            self.assertEqual(dialog.state, 'checking')
            self.assertFalse(dialog.periodic.isActive())
            dialog.periodic_check()
            dialog.check()
            self.assertEqual(send.call_count, 2)
            dialog.receive({'type': 'error', 'code': 'offline'})
            self.assertFalse(w.isVisible() or dialog.isVisible() or dialog.notice_pending)
            self.assertTrue(dialog.periodic.isActive())
            self.assertEqual(dialog.periodic.interval(), 60_000)
            dialog.periodic.start(0)
            self.qt.processEvents()
            dialog.receive(dict(self.ready_message(), type='progress', received=4, total=8))
            self.assertFalse(w.version_label.ready)
            dialog.periodic_check()
            self.assertEqual(send.call_count, 3)
            dialog.receive(dict(self.ready_message(), type='progress', received=8, total=8))
            dialog.receive(self.ready_message())
            self.assertTrue(w.version_label.ready and dialog.notice_pending)
            self.assertFalse(w.isVisible() or dialog.isVisible() or dialog.periodic.isActive())
            w.show_window()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            dialog.update_interval.setCurrentIndex(dialog.update_interval.findData(1))
            dialog.dismiss.click()
            dialog.editor.save_button.click()
            dialog.periodic_check()
            dialog.show_pending()
            self.assertEqual(send.call_count, 3)
            self.assertFalse(dialog.isVisible() or dialog.periodic.isActive())
            self.assertTrue(w.version_label.ready)
            w.version_label.click()
            dialog.install.click()
            self.assertFalse(w.version_label.ready or dialog.update_interval.isEnabled())
            dialog.periodic_check()
            self.assertEqual(send.call_count, 4)
            dialog.receive({'type': 'error', 'code': 'busy'})
            self.assertTrue(dialog.periodic.isActive())
            self.assertEqual(dialog.periodic.interval(), 3_600_000)
            dialog.disconnect_parent()
            self.assertFalse(dialog.periodic.isActive())
            dialog.periodic_check()
            self.assertEqual(send.call_count, 4)

    def test_manual_check_replaces_timer_and_keeps_the_selected_channel(self):
        dialog = self.start_updates()
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send:
            dialog.present()
            dialog.include_prereleases.click()
            dialog.check_updates.click()
            self.assertFalse(dialog.auto.isActive() or dialog.periodic.isActive())
            dialog.receive({'type': 'current'})
            self.assertFalse(dialog.periodic.isActive())
            dialog.editor.save_button.click()
            dialog.present()
            self.assertTrue(dialog.periodic.isActive())
            dialog.check_updates.click()
            self.assertFalse(dialog.periodic.isActive())
            dialog.update_interval.setCurrentIndex(dialog.update_interval.findData(12))
            self.assertFalse(dialog.periodic.isActive())
            dialog.receive({'type': 'current'})
            dialog.editor.save_button.click()
            self.assertEqual(dialog.periodic.interval(), 12 * 3_600_000)
            dialog.periodic.start(0)
            self.qt.processEvents()
            self.assertEqual(send.call_count, 3)
            send.assert_called_with(type='check', include_prereleases=True)
            self.assertFalse(dialog.isVisible())

    def test_ready_version_pulses_continuously_and_later_preserves_it(self):
        w = self.window
        dialog = self.start_updates()
        link = w.version_label
        running = QAbstractAnimation.State.Running
        with patch.object(link, 'allows_motion', return_value=True), patch.object(dialog, 'send'):
            w.prefs.setFocus()
            self.qt.processEvents()
            before = link.geometry()
            idle = link.grab().toImage()
            dialog.startup_check()
            self.assertFalse(link.ready)
            dialog.receive(self.ready_message())
            dialog.dismiss.click()
            self.assertTrue(dialog.isVisible())
            self.assertFalse(dialog.install.isVisible())
            self.assertEqual(dialog.dismiss.text(), 'Review download')
            dialog.editor.reject()
            self.qt.processEvents()
            self.assertTrue(link.ready)
            self.assertEqual(link.pulse.state(), running)
            self.assertEqual(link.pulse.loopCount(), -1)
            expected = self.ready_message()['version'] + ' is ready'
            self.assertIn(expected, link.toolTip())
            self.assertIn(expected, link.accessibleDescription())
            link.pulse.setCurrentTime(0)
            low = link.grab().toImage()
            link.pulse.setCurrentTime(link.pulse.duration() // 2)
            self.assertNotEqual(idle, low)
            self.assertNotEqual(low, link.grab().toImage())
            link.pulse.setCurrentTime(2 * link.pulse.duration())
            self.assertEqual(low, link.grab().toImage())
            self.assertEqual(link.geometry(), before)
            for hide in (w.hide, w.showMinimized):
                hide()
                self.qt.processEvents()
                self.assertNotEqual(link.pulse.state(), running)
                w.show_window()
                self.qt.processEvents()
                self.assertEqual(link.pulse.state(), running)
                self.assertFalse(dialog.isVisible())
            w.settings = replace(w.settings, theme='Vapourwave')
            w.apply_theme()
            self.qt.processEvents()
            self.assertEqual(link.accent.name(), w.colors.accent)
            self.assertEqual(link.pulse.state(), running)
            with patch.object(link, 'allows_motion', return_value=False):
                link.update_motion()
                self.assertNotEqual(link.pulse.state(), running)
                self.assertTrue(link.ready)
                steady = link.grab().toImage()
                link.pulse.setCurrentTime(link.pulse.duration() // 2)
                self.assertEqual(steady, link.grab().toImage())
            QTest.keyClick(link, Qt.Key.Key_Return)
            self.assertTrue(dialog.isVisible() and dialog.install.isVisible())
            dialog.install.click()
            self.assertFalse(link.ready)
            self.assertNotIn('is ready', link.toolTip())
            self.assertNotEqual(link.pulse.state(), running)

    def test_manual_copy_needs_explicit_click_to_open_release_page(self):
        dialog = self.window.updates
        with patch.object(app.QDesktopServices, 'openUrl') as page, patch.object(dialog, 'send') as send:
            dialog.receive({'type': 'hello', 'supported': False})
            dialog.startup_check()
            self.assertFalse(dialog.auto.isActive())
            dialog.action.trigger()
            self.assertTrue(dialog.isVisible())
            self.assertFalse(dialog.automatic_updates.isVisible())
            self.assertFalse(dialog.interval_label.isVisible() or dialog.update_interval.isVisible())
            self.assertFalse(dialog.periodic.isActive())
            self.assertFalse(dialog.include_prereleases.isVisible())
            self.assertFalse(dialog.check_updates.isVisible())
            self.assertTrue(dialog.open_release.isVisible())
            page.assert_not_called()
            dialog.open_release.click()
            page.assert_called_once()
            send.assert_not_called()

    def test_modal_does_not_change_dashboard_geometry_or_scroll_position(self):
        w = self.window
        dialog = self.start_updates()
        area = w.centralWidget()

        def geometry():
            self.qt.processEvents()
            return (w.size(), area.viewport().size(), area.verticalScrollBar().maximum(),
                    area.verticalScrollBar().value(), w.banner.geometry(), w.prefs.geometry(),
                    w.metrics['link'][0].parentWidget().geometry(), w.tabs.geometry(),
                    w.table.viewport().size(), w.version_label.pos(), w.version_label.height())

        self.assertFalse(dialog.isWindow())
        self.assertFalse(area.isAncestorOf(dialog))
        for widget in (dialog.check_updates, dialog.install, dialog.open_release, dialog.automatic_updates,
                       dialog.include_prereleases, dialog.update_interval):
            self.assertTrue(dialog.isAncestorOf(widget))
        with patch.object(dialog, 'send'):
            dialog.startup_check()
            dialog.receive(dict(self.ready_message(), type='progress', received=4, total=8))
            self.assertFalse(dialog.isVisible())
            for theme in THEME_NAMES:
                w.settings = replace(w.settings, theme=theme)
                w.apply_theme()
                for width, height in ((1160, 830), (1160, 846), (850, 680)):
                    with self.subTest(theme=theme, size=(width, height)):
                        w.resize(width, height)
                        self.qt.processEvents()
                        scroll = area.verticalScrollBar()
                        if height >= 830:
                            self.assertEqual(scroll.maximum(), 0)
                            self.assertGreaterEqual(w.table.viewport().height(), 2 * w.table.verticalHeader().defaultSectionSize())
                        else:
                            scroll.setValue(scroll.maximum() // 2)
                        fixed = geometry()
                        dialog.action.trigger()
                        self.assertEqual(geometry(), fixed)
                        self.assertIs(self.qt.activeModalWidget(), dialog.editor)
                        self.assertTrue(dialog.progress.isVisible())
                        self.assertEqual(dialog.progress.value(), 50)
                        dialog.editor.reject()
                        self.assertEqual(geometry(), fixed)
            dialog.receive(dict(self.ready_message(), type='progress', received=8, total=8))
            dialog.receive(self.ready_message())
            self.assertEqual(geometry(), fixed)
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            dialog.dismiss.click()
            self.assertEqual(geometry(), fixed)

    def test_beta_final_after_later_leaves_previews_only_on_approval(self):
        dialog = self.start_updates()
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send') as send,
              patch.object(updates, 'IS_BETA', True), patch.object(updates, 'SIDE_BETA', False)):
            self.save_previews(dialog)
            dialog.startup_check()
            item = dict(self.ready_message(), version='1.1.0', prerelease=False)
            dialog.receive(item)
            self.assertIn('Pre-releases will be turned off', dialog.description.text())
            dialog.dismiss.click()
            self.assertTrue(Settings.load().include_prereleases)
            dialog.present()
            with patch.object(Settings, 'save', side_effect=OSError):
                dialog.install.click()
                self.assertEqual(dialog.state, 'ready')
                self.assertEqual(send.call_count, 1)
            dialog.install.click()
            send.assert_called_with(type='install', id=item['id'], visible=True)
            self.assertFalse(Settings.load().include_prereleases)
            self.assertTrue(Settings.load().automatic_updates)
            dialog.receive(dict(type='error', code='changed'))
            self.assertTrue(Settings.load().include_prereleases)
            self.assertTrue(dialog.include_prereleases.isChecked())
            dialog.check_updates.click()
            dialog.receive(item)
            dialog.install.click()
            self.assertFalse(Settings.load().include_prereleases)

    def test_beta_restart_disconnect_restores_channel(self):
        dialog = self.start_updates()
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send'),
              patch.object(updates, 'IS_BETA', True), patch.object(updates, 'SIDE_BETA', True)):
            dialog.present()
            self.save_previews(dialog)
            dialog.check_updates.click()
            dialog.receive(dict(self.ready_message(), prerelease=False))
            self.assertIn('regular profile', dialog.description.text())
            dialog.install.click()
            self.assertFalse(Settings.load().include_prereleases)
            dialog.disconnect_parent()
            self.assertTrue(Settings.load().include_prereleases)

    def test_ordinary_updates_within_channel_preserve_opt_in(self):
        dialog = self.start_updates()
        with (patch.dict(os.environ, XDG_CONFIG_HOME=str(self.profile)), patch.object(dialog, 'send')):
            dialog.present()
            self.save_previews(dialog)
            for beta in (True, False):
                with patch.object(updates, 'IS_BETA', beta), patch.object(updates, 'SIDE_BETA', False):
                    dialog.check_updates.click()
                    dialog.receive(dict(self.ready_message(), prerelease=beta))
                    dialog.install.click()
                    self.assertEqual(dialog.state, 'installing')
                    self.assertTrue(Settings.load().include_prereleases)
                    dialog.receive(dict(type='error', code='changed'))

    def test_ready_later_and_matching_exit(self):
        w = self.window
        dialog = self.start_updates()
        with patch.object(dialog, 'send') as send, patch.object(w, 'quit_app') as quit_app:
            dialog.startup_check()
            item = self.ready_message()
            dialog.receive(item)
            self.qt.processEvents()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertTrue(dialog.install.isVisible())
            self.assertFalse(dialog.install.isDefault())
            self.assertFalse(dialog.install.autoDefault())
            self.assertLessEqual(dialog.install.geometry().right(), dialog.width())
            self.assertEqual(dialog.dismiss.text(), 'Later')
            QTest.keyClick(dialog, Qt.Key.Key_Return)
            self.assertFalse(dialog.restart)
            self.assertIsNotNone(dialog.editor)
            self.assertFalse(dialog.editor.save_button.isDefault())
            self.assertEqual(send.call_count, 1)
            dialog.dismiss.click()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertTrue(dialog.deferred)
            dialog.request_restart()
            self.assertEqual(send.call_count, 1)
            dialog.dismiss.click()
            self.assertTrue(dialog.install.isVisible())
            for dismiss in (lambda: dialog.editor.close(), lambda: QTest.keyClick(dialog.editor, Qt.Key.Key_Escape)):
                dialog.action.trigger()
                dismiss()
                dialog.show_pending()
                self.assertFalse(dialog.isVisible())
                self.assertEqual(dialog.state, 'ready')
                self.assertFalse(dialog.restart)
            dialog.receive({'type': 'quit', 'id': item['id']})
            quit_app.assert_not_called()
            dialog.action.trigger()
            self.assertTrue(dialog.isVisible())
            dialog.install.click()
            dialog.request_restart()
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
            self.assertTrue(dialog.isVisible())
            self.assertEqual(send.call_count, 2)
            send.assert_called_with(type='install', id=item['id'], visible=True)
            dialog.receive({'type': 'quit', 'id': 'b'*64})
            quit_app.assert_not_called()
            dialog.receive({'type': 'quit', 'id': item['id']})
            quit_app.assert_called_once()
            self.assertTrue(dialog.restart)

    def test_background_check_waits_until_dashboard_is_opened(self):
        w = self.window
        w.hide()
        dialog = self.start_updates()
        w.settings = replace(w.settings, notifications=True)
        with (patch.object(dialog, 'send'), patch.object(w.tray, 'showMessage') as message,
              patch.object(w.tray, 'isVisible', return_value=True)):
            dialog.startup_check()
            dialog.receive({'type': 'error', 'code': 'offline'})
            self.assertFalse(w.isVisible())
            self.assertTrue(dialog.isHidden())
            self.assertIn('GitHub', dialog.description.text())
            dialog.check()
            dialog.receive(self.ready_message(revision=2))
            self.assertFalse(w.isVisible() or dialog.isVisible())
            self.assertIn('r2', dialog.title.text())
            message.assert_not_called()
            self.assertFalse(w.allow_close)
            w.show_window()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            dialog.dismiss.click()
            dialog.editor.reject()
            w.hide()
            w.show_window()
            self.assertFalse(dialog.isVisible())

    def test_ready_waits_for_another_modal_and_for_minimised_dashboard(self):
        w = self.window
        dialog = self.start_updates()
        other = QDialog(w)
        other.setModal(True)
        other.show()
        with patch.object(dialog, 'send'):
            dialog.startup_check()
            dialog.receive(self.ready_message())
            self.assertIs(self.qt.activeModalWidget(), other)
            self.assertFalse(dialog.isVisible())
            other.accept()
            w.showMinimized()
            dialog.show_pending()
            self.assertFalse(dialog.isVisible())
            w.show_window()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)

    def test_tray_dialog_can_restart_without_showing_hidden_dashboard(self):
        w = self.window
        w.hide()
        dialog = self.start_updates()
        with patch.object(dialog, 'send') as send:
            dialog.startup_check()
            item = self.ready_message()
            dialog.receive(item)
            dialog.action.trigger()
            self.assertFalse(w.isVisible())
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            dialog.install.click()
            send.assert_called_with(type='install', id=item['id'], visible=False)

    def test_success_shows_only_the_installed_release_then_returns_to_normal_controls(self):
        w = self.window
        dialog = w.updates
        with (patch.object(dialog, 'send') as send, patch.object(w, 'start_monitor') as restart,
              patch.object(updates, 'installed_notes', return_value=('', 'The **current** changes.'))):
            dialog.receive({'type': 'hello', 'supported': True, 'result': 'updated'})
            self.qt.processEvents()
            success = dialog.confirmation
            self.assertIsInstance(success, updates.UpdateConfirmation)
            self.assertIs(self.qt.activeModalWidget(), success)
            self.assertEqual(success.title.text(), f'LinkWatch {app.VERSION} installed')
            self.assertIs(success.parent(), dialog.editor)
            self.assertTrue(dialog.isVisible())
            self.assertFalse(dialog.auto.isActive())
            self.assertFalse(success.findChildren(QCheckBox))
            self.assertEqual(success.findChildren(QPushButton), [success.dismiss])
            self.assertTrue(success.notes.isReadOnly())
            self.assertFalse(success.notes.openLinks() or success.notes.openExternalLinks())
            self.assertEqual(success.notes.toPlainText(), 'The current changes.')
            self.assertFalse(success.notes.verticalScrollBar().isVisible())
            dialog.action.trigger()
            self.assertIs(self.qt.activeModalWidget(), success)
            self.assertFalse(dialog.notice_pending)
            success.dismiss.click()
            dialog.show_pending()
            self.assertIsNone(dialog.confirmation)
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertTrue(dialog.isVisible())
            dialog.editor.reject()
            w.version_label.click()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertEqual(dialog.title.text(), f'LinkWatch {app.VERSION}')
            self.assertTrue(dialog.check_updates.isVisible())
            self.assertTrue(dialog.automatic_updates.isVisible())
            dialog.editor.reject()
            send.assert_not_called()
            restart.assert_not_called()

    def test_confirmation_waits_for_dashboard_and_other_dialogs_once(self):
        w = self.window
        w.hide()
        dialog = w.updates
        dialog.receive({'type': 'hello', 'supported': True, 'result': 'updated'})
        self.assertTrue(dialog.notice_pending)
        self.assertIsNone(dialog.confirmation)
        self.assertFalse(dialog.isVisible())
        other = QDialog(w)
        other.setModal(True)
        other.show()
        w.show_window()
        self.assertIs(self.qt.activeModalWidget(), other)
        other.accept()
        w.showMinimized()
        dialog.show_pending()
        self.assertIsNone(dialog.confirmation)
        w.show_window()
        self.assertIs(self.qt.activeModalWidget(), dialog.confirmation)
        QTest.keyClick(dialog.confirmation, Qt.Key.Key_Escape)
        self.assertIsNone(dialog.confirmation)
        self.assertIs(self.qt.activeModalWidget(), dialog.editor)
        dialog.editor.reject()
        w.hide()
        w.show_window()
        self.assertIsNone(self.qt.activeModalWidget())
        self.assertFalse(dialog.isVisible() or dialog.notice_pending)

    def test_scheduled_offer_waits_for_the_previous_confirmation(self):
        w = self.window
        w.hide()
        dialog = w.updates
        with patch.object(dialog, 'send') as send:
            dialog.receive({'type': 'hello', 'supported': True, 'result': 'updated'})
            self.assertFalse(dialog.auto.isActive())
            self.assertTrue(dialog.periodic.isActive())
            send.assert_not_called()
            dialog.periodic.start(0)
            self.qt.processEvents()
            send.assert_called_once_with(type='check', include_prereleases=False)
            dialog.receive(self.ready_message())
            w.show_window()
            self.assertIs(self.qt.activeModalWidget(), dialog.confirmation)
            self.assertTrue(dialog.isVisible())
            dialog.confirmation.dismiss.click()
            dialog.show_pending()
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertTrue(dialog.install.isVisible())
            dialog.editor.reject()
            dialog.show_pending()
            self.assertFalse(dialog.isVisible())

    def test_long_notes_scroll_without_moving_title_close_button_or_dashboard(self):
        w = self.window
        w.resize(850, 680)
        dashboard = w.centralWidget().verticalScrollBar()
        notes = 'First change\n\n' + ('- A longer change\n' * 150) + '\n' + 'x' * 2048 + '\n\nLast change'
        for theme in THEME_NAMES:
            with self.subTest(theme=theme), patch.object(updates, 'installed_notes', return_value=('', notes)):
                w.settings = replace(w.settings, theme=theme)
                w.apply_theme()
                self.qt.processEvents()
                # Let the new theme's font metrics reach the scroll area before
                # measuring what opening the release notes changes.
                self.qt.sendPostedEvents(None, QEvent.Type.LayoutRequest)
                self.qt.processEvents()
                dashboard.setValue(dashboard.maximum() // 2)
                before = (w.size(), dashboard.maximum(), dashboard.value())
                w.updates.receive({'type': 'hello', 'supported': True, 'result': 'updated'})
                self.qt.processEvents()
                with closing(w.updates.confirmation) as success:
                    self.assertLessEqual(success.frameGeometry().width(), w.width())
                    self.assertLessEqual(success.frameGeometry().height(), w.height())
                    self.assertTrue(success.rect().contains(success.dismiss.geometry()))
                    self.assertTrue(success.rect().contains(success.title.geometry()))
                    fixed = (success.title.geometry(), success.dismiss.geometry(), success.size())
                    bar = success.notes.verticalScrollBar()
                    self.assertTrue(bar.isVisible())
                    self.assertGreater(bar.maximum(), 0)
                    self.assertEqual(bar.value(), 0)
                    self.assertEqual(success.notes.horizontalScrollBar().maximum(), 0)
                    bar.setValue(bar.maximum())
                    self.qt.processEvents()
                    self.assertEqual(fixed, (success.title.geometry(), success.dismiss.geometry(), success.size()))
                    self.assertEqual(before, (w.size(), dashboard.maximum(), dashboard.value()))
                self.assertIsNone(w.updates.confirmation)
                w.preferences_dialog.reject()
                self.assertEqual(before, (w.size(), dashboard.maximum(), dashboard.value()))

    def test_changelog_uses_exact_installed_section_with_or_without_a_date(self):
        with patch.dict(os.environ, APPDIR=''):
            date, body = updates.installed_notes()
            self.assertIn(body, (Path(__file__).resolve().parents[1] / 'CHANGELOG.md').read_text(encoding='utf-8'))
        folder = self.profile / 'usr/share/linkwatch'
        folder.mkdir(parents=True)
        changelog = folder / 'CHANGELOG.md'
        with patch.dict(os.environ, APPDIR=str(self.profile)):
            for version, date in [('1.0.8', 'December 16, 2026'), ('1.0.8-rc.1', '')]:
                with self.subTest(version=version), patch.object(updates, 'VERSION', version):
                    heading = version + (' · ' + date if date else '')
                    changelog.write_text(
                        f'# Changelog\n\n## {version}0\n\nLater\n\n## {version}-rc.2\n\nPreview\n'
                        f'\n## {heading}\n\n### Fixes\n\n- **This one**\n\n## 1.0.7\n\nOlder\n',
                        encoding='utf-8-sig')
                    self.assertEqual(updates.installed_notes(), (date, '### Fixes\n\n- **This one**'))

    def test_missing_or_unreadable_notes_still_confirm_the_update(self):
        folder = self.profile / 'usr/share/linkwatch'
        folder.mkdir(parents=True)
        changelog = folder / 'CHANGELOG.md'
        with patch.dict(os.environ, APPDIR=str(self.profile)):
            for content in (None, b'\xff', b'## 0.0.1\n\nOld', f'## {app.VERSION}\n\n## 0.0.1\n\nOld'.encode()):
                with self.subTest(content=content):
                    if content is not None:
                        changelog.write_bytes(content)
                    self.window.updates.receive({'type': 'hello', 'supported': True, 'result': 'updated'})
                    success = self.window.updates.confirmation
                    self.assertIn(app.VERSION, success.title.text())
                    self.assertEqual(success.notes.toPlainText(), 'No release notes were included for this version.')
                    self.assertFalse(success.notes.verticalScrollBar().isVisible())
                    QTest.keyClick(success, Qt.Key.Key_Return)
                    self.assertIsNone(self.window.updates.confirmation)
                    self.window.preferences_dialog.reject()

    def test_unsuccessful_restart_keeps_recovery_dialog(self):
        dialog = self.window.updates
        for result in ('restored', 'unchanged'):
            dialog.receive({'type': 'hello', 'supported': True, 'result': result})
            self.assertIs(self.qt.activeModalWidget(), dialog.editor)
            self.assertIsNone(dialog.confirmation)
            self.assertEqual(dialog.state, 'error')
            self.assertFalse(dialog.auto.isActive())
            dialog.editor.reject()
            dialog.show_pending()
            self.assertFalse(dialog.isVisible())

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
            w.open_preferences()
            w.preferences_dialog.done(edit(w.preferences_dialog))

        with (patch.object(app, 'discover', return_value=self.adapters),
              patch.object(w, 'tick_hardware'), patch.object(w, 'start_monitor') as restart,
              patch.object(w.journal, 'stop') as stop,
              patch('linkwatch.core.config_dir', return_value=self.profile)):
            choose('Aero', QDialog.DialogCode.Rejected)
            self.assertEqual(w.settings.theme, 'Dark')
            self.assertFalse(saved_file.exists())
            for name in (*THEME_NAMES[1:], 'Dark'):
                choose(name, QDialog.DialogCode.Accepted)
                self.assertEqual(w.settings.theme, name)
                self.assertEqual(Settings.load(saved_file), w.settings)
                self.assertEqual(tuple(w.graph.samples), samples)
                self.assertEqual(w.store.revision, revision)
            restart.assert_not_called()
            stop.assert_not_called()

    def test_live_theme_preview_rolls_back_on_cancel_and_write_failure(self):
        w = self.window
        baseline = w.banner.grab().toImage()
        initial = w.settings
        original = tuple(w.graph.samples)

        def edit(dialog):
            dialog.show()
            self.qt.processEvents()
            QTest.mouseClick(dialog.theme.button(THEME_NAMES.index('Aero')), Qt.MouseButton.LeftButton)
            self.qt.processEvents()
            self.assertEqual(w.settings, initial)
            self.assertEqual(w.banner.theme, 'Aero')
            self.assertEqual(w.colors, app.appearance('Aero', 'Pink'))
            self.assertNotEqual(w.banner.grab().toImage(), baseline)
            if cancel:
                QTest.keyClick(dialog, Qt.Key.Key_Escape)
            else:
                dialog.validate()
            return dialog.result()

        with (patch.object(app, 'discover', return_value=self.adapters),
              patch.object(app, 'save_preferences', side_effect=OSError('Unavailable')) as write,
              patch.object(app.QMessageBox, 'warning') as warning,
              patch.object(w, 'start_monitor') as restart, patch.object(w.journal, 'stop') as stop):
            for cancel in (True, False):
                w.open_preferences()
                edit(w.preferences_dialog)
                self.qt.processEvents()
                self.assertEqual(w.settings, initial)
                self.assertEqual(w.banner.grab().toImage(), baseline)
                self.assertEqual(w.graph.plot.colors, w.colors)
                self.assertEqual(tuple(w.graph.samples), original)
                self.assertFalse(w.preferences_open)
            restart.assert_not_called()
            stop.assert_not_called()
            write.assert_called_once()
            warning.assert_called_once()

    def test_skyline_city_link_state_and_theme_change(self):
        w = self.window
        w.apply_theme('Skyline')
        for state, stripe in [('UP', '#68d40d'), ('DOWN', '#ff1701'), ('UNKNOWN', '#ffd800')]:
            w.current = replace(w.current, state=state)
            w.update_status()
            self.assertEqual(w.metrics['link'][0].text(), state)
            self.assertEqual(w.metrics['link'][0].parentWidget().stripe, stripe)
        w.banner.grab()
        frame = w.banner.scene.toImage()
        self.assertEqual(frame.pixelColor(1, 1).name(), '#ffffff')
        # The middle of the photograph has detailed buildings below the sky.
        self.assertGreater(len({frame.pixelColor(x, frame.height()*3//4).name()
                                for x in range(frame.width()//3, frame.width()*2//3)}), 25)
        w.apply_theme('The Developer', '#000000')
        for value, _ in w.metrics.values():
            self.assertIsNone(value.parentWidget().stripe)
        self.assertEqual(w.graph.plot.colors, app.appearance('The Developer', '#000000', 'Legacy'))
        w.apply_theme('The Developer', '#b1bfce')
        self.assertEqual(len({w.graph.plot.series_color(i) for i in range(3)}), 3)

    def test_custom_highlight_preview_reverts_on_cancel_and_write_failure(self):
        w = self.window
        w.settings = replace(w.settings, theme='The Developer', accent='Coral', developer_highlight='#3e81f6')
        w.apply_theme()
        original = w.settings
        baseline = w.banner.grab().toImage()

        def edit(dialog):
            dialog._preview_highlight('#ff0000')
            self.assertEqual(w.colors, app.appearance('The Developer', '#ff0000', 'Legacy'))
            self.assertEqual(w.settings, original)
            self.assertNotEqual(w.banner.grab().toImage(), baseline)
            return result

        with (patch.object(app, 'discover', return_value=self.adapters), patch.object(w, 'tick_hardware'),
              patch.object(app, 'save_preferences', side_effect=OSError('Unavailable')) as save,
              patch.object(app.QMessageBox, 'warning') as warning):
            for result in (QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted):
                w.open_preferences()
                w.preferences_dialog.done(edit(w.preferences_dialog))
                self.assertEqual(w.settings, original)
                self.assertEqual(w.banner.grab().toImage(), baseline)
                self.assertEqual(w.graph.plot.colors, app.appearance('The Developer', '#3e81f6', 'Legacy'))
            save.assert_called_once()
            warning.assert_called_once()

    def test_each_header_uses_the_selected_palette_and_keeps_its_layout(self):
        w = self.window
        banner = w.banner
        size = banner.size()
        artwork = []
        for theme, accent in (('Dark', 'Pink'), ('Dark', 'Coral'), ('Dark', 'Tangerine'),
                              ('Retro Terminal', 'Pink'), ('Aero', 'Pink'), ('Vapourwave', 'Pink'),
                              ('Skyline', 'Pink'), ('The Developer', '#ffc440'), ('The Developer', '#8a5cf6')):
            with self.subTest(theme=theme, accent=accent):
                w.apply_theme(theme, accent)
                self.qt.processEvents()
                self.assertEqual(banner.size(), size)
                self.assertTrue(banner.wordmark.isValid() and banner.mark.isValid())
                frame = banner.grab().toImage()
                stripe = ('#ff1701',) * 3 if theme == 'Skyline' else w.colors.brand
                for fraction, ink in zip((0, .5, 1), stripe):
                    sample = frame.pixelColor(round((frame.width()-1)*fraction), frame.height()-2)
                    expected = app.QColor(ink)
                    for actual, target in zip(sample.getRgb(), expected.getRgb()):
                        self.assertLessEqual(abs(actual - target), 2)
                # Check the scene itself, independent of the title and bottom rule.
                self.assertNotIn(banner.scene.toImage(), artwork)
                artwork.append(banner.scene.toImage())
                before = banner.scene.cacheKey()
                banner.grab()
                self.assertEqual(banner.scene.cacheKey(), before)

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
            w.open_preferences()
            w.preferences_dialog.done(edit(w.preferences_dialog))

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

    def test_split_graph_explains_helper_setup_and_recovers_in_place(self):
        graph = self.window.graph
        graph.set_mode('tabs')
        graph.tabs.setCurrentIndex(1)
        graph.push((2., 1.), status=HELPER_MISSING)
        self.assertIn('RX —', graph.readout.text())
        self.assertTrue(graph.setup_button.isVisible())
        graph.setup_button.click()
        self.assertTrue(graph.setup_help.isVisible())
        installer = Path(__file__).resolve().parents[1] / 'install-traffic-helper.sh'
        self.assertIn(str(installer), graph.setup_help.text())
        graph.tabs.setCurrentIndex(2)
        self.assertTrue(graph.setup_help.isVisible())
        graph.push((2., 1.), status=WAITING)
        self.assertFalse(graph.setup_help.isVisible())
        self.assertFalse(graph.setup_button.isVisible())
        graph.push((2., 1.), (.6, .3), (1.2, .5))
        self.assertIn('1.2 Mb/s', graph.readout.text())
        graph.tabs.setCurrentIndex(1)
        self.assertIn('600.0 kb/s', graph.readout.text())

    def test_appimage_graph_help_uses_the_actual_executable_path(self):
        graph = self.window.graph
        image = "/home/test/AppImages/my LinkWatch.appimage"
        with (patch('linkwatch.trafficgraph.__file__', str(self.profile / 'linkwatch/trafficgraph.py')),
              patch.dict(os.environ, APPIMAGE=image)):
            graph.set_status(HELPER_MISSING)
            graph.setup_button.click()
        self.assertIn(f"'{image}' --appimage-extract-and-run --extract-traffic-helper", graph.setup_help.text())
        self.assertIn('&& sudo ./LinkWatch-helper/install-traffic-helper.sh', graph.setup_help.text())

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
        w.tabs.setCurrentWidget(w.events_page)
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
