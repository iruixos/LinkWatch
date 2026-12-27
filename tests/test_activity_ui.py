"""Headless tests with synthetic sockets, delayed scans and mocked name lookups."""
import os
from dataclasses import replace
from ipaddress import ip_address
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtNetwork import QHostInfo
    from PySide6.QtTest import QTest
    from linkwatch import app
    from linkwatch.activity import Endpoint, Owner, Row, TABLES
    from linkwatch.activitycontroller import ViewState
    from linkwatch.activityview import ActivityPage
    from linkwatch.appearance import appearance
    from test_activity import sample, example
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        self.page = ActivityPage('boot')
        self.addCleanup(self.dispose)
        self.page.set_appearance(appearance('Dark','Pink'))
        self.page.resize(1100,252)
        self.page.show()
        self.c = self.page.controller
        self.c.reader = lambda generation,boot,cancel: sample(example(), generation=generation)
        self.qt.processEvents()

    def dispose(self):
        self.page.shutdown()
        self.page.close()
        self.page.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.qt.processEvents()

    def wait_for(self, test, timeout=1.4):
        start = time.monotonic()
        while not test() and time.monotonic() - start < timeout:
            self.qt.processEvents()
            time.sleep(.005)
        self.assertTrue(test())

    def show_rows(self):
        rows = (Row(4, example(1), 50, 60),
                Row(5, replace(example(2), peer=Endpoint(ip_address('203.0.113.10'), 443)), 50, 60),
                Row(6, replace(example(3), peer=Endpoint(ip_address('203.0.113.2'), 443)), 50, 60),
                Row(7, replace(example(4,7,'UDP'), local=Endpoint(ip_address('::1'), 12345), peer=None), 50, 60))
        self.page.present(ViewState(rows,'Live','',60))
        return rows

    def test_filters_pause_and_scoped_clearing(self):
        p = self.page
        self.c.set_visible(True)
        self.wait_for(lambda: p.model.rowCount()==1)
        p.pause.click()
        self.assertTrue(self.c.paused)
        self.assertFalse(self.c.timer.isActive())
        self.assertEqual(p.model.rowCount(),1)
        self.assertIn('Paused',p.status.text())
        p.search.setText('not-seen')
        self.assertFalse(p.empty.isHidden())
        p.search.setText('browsER')
        self.assertEqual(p.model.rowCount(),1)
        p.pause.click()
        self.wait_for(lambda: p.model.rowCount()==1)
        p.set_active(False)
        self.assertFalse(self.c.running)
        self.assertFalse(self.c.inventory.rows)
        self.assertFalse(self.c.timer.isActive())
        self.assertIsNone(self.c.inventory.previous)
        self.assertFalse(p.search.text())
        self.assertFalse(p.model.records)
        self.assertFalse(p.model.all_rows)

    def test_switch_views_numeric_sort_and_preserve_selection(self):
        p = self.page
        rows = self.show_rows()
        p.table.sortByColumn(3,Qt.SortOrder.AscendingOrder)
        self.assertEqual(p.model.keys,[6,4,5])
        p.table.selectRow(1)
        self.assertEqual(p.selected().key,4)
        p.present(ViewState(rows[:2],'Live'))
        self.assertEqual(p.selected().key,4)
        p.table.sortByColumn(3,Qt.SortOrder.DescendingOrder)
        self.assertEqual(p.selected().key,4)
        p.copy.click()
        self.assertEqual(self.qt.clipboard().text(),'203.0.113.4:443')
        self.qt.clipboard().clear()
        self.show_rows()
        p.protocol.setCurrentIndex(2)
        self.assertIsNone(p.selected())
        self.assertEqual(p.model.rowCount(),0)
        p.views.button(1).click()
        self.assertEqual(p.model.rowCount(),1)
        self.assertEqual(p.model.headerData(3,Qt.Orientation.Horizontal),'Bind scope')
        self.assertEqual(p.model.data(p.model.index(0,3)),'Loopback')
        p.hide_loopback.click()
        self.assertEqual(p.model.rowCount(),0)
        p.hide_loopback.click()
        p.family.setCurrentIndex(1)
        self.assertEqual(p.model.rowCount(),0)
        p.family.setCurrentIndex(2)
        self.assertEqual(p.model.rowCount(),1)
        p.table.selectRow(0)
        p.table.setFocus()
        QTest.keyClick(p.table,Qt.Key.Key_Return)
        self.qt.processEvents()
        self.assertIsNotNone(p.dialog)

    def test_no_lookup_until_requested_and_no_late_answer(self):
        p = self.page
        with (patch.object(QHostInfo,'lookupHost',return_value=12) as lookup,
              patch.object(QHostInfo,'abortHostLookup') as abort):
            self.show_rows()
            p.table.selectRow(0)
            p.details.click()
            self.assertIsNotNone(p.dialog)
            lookup.assert_not_called()
            p.dialog.lookup.click()
            self.assertEqual(lookup.call_args.args[0],'203.0.113.4')
            self.assertFalse(p.dialog.lookup.isEnabled())
            p.dialog.close()
            abort.assert_called_once_with(12)
            answer = QHostInfo(12)
            answer.setHostName('uncalled.example')
            p.resolver._reply(answer)
            self.assertFalse(p.resolver.cache)
            lookup.return_value = 13
            p.inspect()
            p.dialog.lookup.click()
            p.resolver._reply(answer)
            self.assertEqual(p.dialog.name.text(),'Looking up…')
            answer.setLookupId(13)
            answer.setHostName('<b>local</b>\u202e')
            p.resolver._reply(answer)
            self.assertTrue(p.dialog.name.isReadOnly())
            self.assertEqual(p.dialog.name.text(),'<b>local</b>')
            self.assertIn('&lt;b&gt;',p.dialog.name.toolTip())
            p.dialog.lookup.click()
            self.assertEqual(lookup.call_count,2)
            p.set_adapter('other0')
            self.assertFalse(p.resolver.cache)
            self.assertIsNone(p.dialog)

    def test_negative_cache_timeout_and_limits(self):
        names = self.page.resolver
        callback = Mock()
        names.finished.connect(callback)
        with (patch.object(QHostInfo,'lookupHost',return_value=7) as lookup,
              patch.object(QHostInfo,'abortHostLookup') as abort):
            names.lookup('192.0.2.1')
            names._expired()
            self.assertEqual(callback.call_args.args[0],'Lookup timed out')
            abort.assert_called_once_with(7)
            info = QHostInfo(7)
            info.setError(QHostInfo.HostInfoError.HostNotFound)
            for i in range(35):
                names.lookup(f'192.0.2.{i+1}')
                names._reply(info)
            self.assertEqual(len(names.cache),32)
            names.lookup('192.0.2.35')
            self.assertEqual(lookup.call_count,36)
            self.assertEqual(callback.call_args.args[0],'No reverse name found')
            numeric = QHostInfo(7)
            numeric.setHostName('2001:db8::10')
            names.lookup('2001:db8:0:0:0:0:0:10')
            names._reply(numeric)
            self.assertEqual(callback.call_args.args[0],'No reverse name found')

    def test_one_scan_coalesced_generation_and_bounded_shutdown(self):
        started = threading.Event()
        release = threading.Event()
        calls = []
        def reader(generation,boot,cancel):
            calls.append(generation)
            started.set()
            release.wait(3)
            return sample(example(), generation=generation)
        self.addCleanup(release.set)
        self.c.reader = reader
        self.c.set_visible(True)
        self.wait_for(started.is_set)
        self.page.set_adapter('demo0')
        self.c.set_paused(True)
        self.c.set_paused(False)
        for _ in range(15):
            self.c._tick()
        self.assertEqual(len(calls),1)
        self.assertFalse(self.c.inventory.rows)
        start = time.monotonic()
        self.c.shutdown()
        self.assertLess(time.monotonic()-start,.6)
        release.set()
        self.qt.processEvents()
        self.assertFalse(self.c.running)
        self.assertFalse(self.c.inventory.rows)
        self.assertFalse(self.c.timer.isActive())

    def test_bad_scan_and_suspend_reset(self):
        self.c.reader = Mock(side_effect=OSError('sensitive name'))
        self.c.set_visible(True)
        self.wait_for(lambda: self.c.state.status=='Unavailable')
        self.assertNotIn('sensitive',self.c.state.explanation)
        self.assertGreater(self.c.timer.remainingTime(),2000)
        self.c._accept(sample(example(),generation=self.c.generation))
        self.assertEqual(self.c.state.status,'Live')
        self.c._failure()
        self.assertTrue(self.c.state.rows[0].stale)
        self.c._accept(sample(example(),t=2,generation=self.c.generation))
        self.assertFalse(self.c.state.rows[0].stale)
        self.c._accept(sample(t=3,generation=self.c.generation,incomplete=TABLES))
        self.assertEqual(self.c.state.status,'Stale')
        self.assertTrue(self.c.state.rows[0].stale)
        g = self.c.generation
        with patch('linkwatch.activitycontroller._suspend_offset',return_value=self.c._offset+90):
            self.c._tick()
        self.assertGreater(self.c.generation,g)
        self.assertFalse(self.c.state.rows)
        self.c._accept(sample(example(),generation=g))
        self.assertFalse(self.c.state.rows)

    def test_partial_and_last_success_are_visible_with_no_hidden_reordering(self):
        p = self.page
        self.c.set_visible(True)
        a = example(1)
        b = example(2)
        self.c._accept(sample(a,b,generation=self.c.generation))
        keys = p.model.keys.copy()
        p.table.selectRow(1)
        self.c._accept(sample(b,a,t=3,generation=self.c.generation,incomplete=[('UDP',6)]))
        self.assertIn('Partial visibility', p.status.text())
        self.assertIn('Last read', p.status.text())
        self.assertIn('UDP IPv6', p.status.toolTip())
        self.assertEqual(p.model.keys, keys)
        self.assertEqual(p.selected().socket.cookie, 2)

    def test_5000_rows_churn_and_selection(self):
        p = self.page
        rows = tuple(Row(n,example(n+1),100,101) for n in range(5000))
        p.present(ViewState(rows,'Live'))
        p.table.selectRow(4000)
        self.assertEqual(p.model.rowCount(),5000)
        for i in range(8):
            addition = tuple(Row(5000+n+5000*i,example(n+1),102,103) for n in range(2500))
            p.present(ViewState(rows[::2]+addition,'Live'))
            self.assertEqual(p.selected().key,4000)
            self.assertEqual(len(p.model.records),5000)
            self.qt.processEvents()
            p.present(ViewState(rows,'Live'))
        p.search.setText('203.0.113.4')
        self.assertEqual(p.model.rowCount(),5000)
        p.search.setText('absent')
        self.assertFalse(p.model.keys)
        self.assertIsNone(p.selected())


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        # Use the same isolated Qt dashboard fixture as the stable tests.
        import test_dashboard
        self.dashboard = test_dashboard.DashboardTests()
        self.dashboard.qt = self.qt
        # The test suite shares QApplication without entering app.exec().
        # Drain deleteLater after the fixture closes so its themed widgets
        # and dialogs do not participate in later application-wide repaints.
        self.addCleanup(self.qt.sendPostedEvents, None, QEvent.Type.DeferredDelete)
        self.addCleanup(self.dashboard.doCleanups)
        self.dashboard.setUp()
        self.win = self.dashboard.window
        self.win.tick_hardware = self.win.tick_neighbors = lambda: None
        self.p = self.win.activity
        self.c = self.p.controller
        self.c.reader = Mock(side_effect=lambda generation,boot,cancel: replace(
            sample(example(), generation=generation),boot=boot))

    def test_visibility_adapter_replacement_and_freeze(self):
        w = self.win
        self.assertEqual([w.tabs.tabText(i) for i in range(w.tabs.count())],
                         ['General','Events','Outages && stability','Hardware diagnostics',
                          'Network activity','Adapters && VPN'])
        self.assertIs(w.tabs.currentWidget(), w.general)
        self.assertFalse(self.c.running)
        self.c.reader.assert_not_called()
        w.tabs.setCurrentWidget(self.p)
        self.assertTrue(self.c.running)
        w.showMinimized()
        self.qt.processEvents()
        self.assertFalse(self.c.running)
        w.showNormal()
        self.qt.processEvents()
        self.assertTrue(self.c.running)
        w.hide()
        self.assertFalse(self.c.running)
        w.show()
        self.assertTrue(self.c.running)
        self.p.search.setText('203.0.113.4')
        before = self.c.generation
        w.settings = replace(w.settings,adapter_id='replacement')
        with (patch.object(w.journal,'start'), patch.object(w,'read_current',return_value=w.current),
              patch.object(w.traffic_classifier,'start'),patch.object(w,'learn_current_speed')):
            w.start_monitor()
        w.timer.stop()
        self.assertGreater(self.c.generation,before)
        self.assertFalse(self.p.model.records)
        self.assertFalse(self.p.search.text())
        self.p.search.setText('new search')
        w.tabs.setCurrentIndex(0)
        self.assertFalse(self.c.running)
        self.assertFalse(self.p.search.text())

    def start_slow_reader(self):
        started, release = threading.Event(), threading.Event()
        def read(generation, boot, cancel):
            started.set()
            release.wait(2)
            return replace(sample(example(),generation=generation),boot=boot)
        self.addCleanup(release.set)
        self.c.reader = read
        self.win.tabs.setCurrentWidget(self.p)
        self.qt.processEvents()
        self.assertTrue(started.wait(.5))
        return self.c.job

    def assert_clean_quit(self, job, trigger):
        with patch.object(self.qt, 'quit') as quit_application:
            trigger()
            quit_application.assert_called_once_with()
        self.assertTrue(self.win.allow_close)
        start = time.monotonic()
        self.win.shutdown()
        self.assertLess(time.monotonic()-start,1.)
        self.assertTrue(job.cancel.is_set())
        self.assertTrue(self.c.closed)
        self.assertFalse(self.c.timer.isActive())
        self.assertFalse(self.c.state.rows)
        self.assertTrue(self.win.shutdown_complete)

    def test_ctrl_q_with_active_socket_worker(self):
        job = self.start_slow_reader()
        self.p.search.setFocus()
        self.qt.processEvents()
        self.assert_clean_quit(job, lambda: QTest.keyClick(self.p.search, Qt.Key.Key_Q,
                                                          Qt.KeyboardModifier.ControlModifier))

    def test_update_quit_with_active_socket_worker(self):
        job = self.start_slow_reader()
        dialog = self.dashboard.start_updates()
        offer = self.dashboard.ready_message()
        with patch.object(dialog, 'send') as send:
            dialog.startup_check()
            dialog.receive(offer)
            dialog.present()
            dialog.install.click()
            send.assert_called_with(type='install',id=offer['id'],visible=True)
            self.assert_clean_quit(job, lambda: dialog.receive({'type':'quit','id':offer['id']}))
            self.assertTrue(dialog.restart)

    def test_exports_and_event_store_contain_no_activity(self):
        w = self.win
        w.tabs.setCurrentWidget(self.p)
        revision = w.store.revision
        probe = replace(example(),owners=(Owner(1000,101,500,'APP_SENTINEL'),))
        self.c._accept(replace(sample(probe,generation=self.c.generation),boot=w.boot))
        self.p.resolver.cache['203.0.113.4'] = (9999999999,'HOST_SENTINEL')
        self.p.search.setText('APP_SENTINEL')
        self.assertEqual(self.p.model.rowCount(),1)
        folder = self.dashboard.profile
        files = [folder / name for name in ('diagnostic.json','events.csv','outages.csv')]
        with (patch.object(app.QFileDialog,'getSaveFileName',side_effect=[(str(f),'') for f in files]),
              patch.object(app.QMessageBox,'question',return_value=app.QMessageBox.StandardButton.Yes),
              patch.object(app.QMessageBox,'information')):
            w.export_diagnostics()
            w.export_history()
            w.export_outages()
        self.assertEqual(w.store.revision,revision)
        self.assertFalse((folder/'activity.sqlite3').exists())
        self.assertIn('settings',json.loads(files[0].read_text()))
        for f in [*files,*folder.glob('test.sqlite*')]:
            for secret in (b'APP_SENTINEL',b'203.0.113.4',b'HOST_SENTINEL'):
                self.assertNotIn(secret,f.read_bytes(),f.name)

    def test_long_reverse_name_preserves_window_and_copyable_text(self):
        w, p = self.win, self.p
        name = '.'.join(['a'*63,'b'*63,'c'*63,'d'*61])
        w.resize(850,680)
        w.tabs.setCurrentWidget(p)
        self.c.timer.stop()
        for theme in ('Dark','Aero','Retro Terminal','Vapourwave','Skyline','The Developer'):
            w.apply_theme(theme,'Pink')
            owners = tuple(Owner(1000, 91000+i, 32, 'f'*15) for i in range(12))
            sock = replace(example(), owners=owners, owner_status='Shared')
            p.present(ViewState((Row(1,sock,1,2),),'Partial visibility','',2))
            p.table.selectRow(0)
            p.inspect()
            p.dialog.lookup_done(name)
            self.qt.processEvents()
            self.assertLess(p.dialog.width(),w.width())
            self.assertLess(p.dialog.height(),w.height())
            self.assertGreaterEqual(p.dialog.height(),p.dialog.layout().totalHeightForWidth(p.dialog.width()))
            self.assertEqual(p.dialog.name.cursorPosition(),0)
            p.dialog.name.selectAll()
            self.assertEqual(p.dialog.name.selectedText(),name)
            self.assertIn('enp6s0',p.adapter.text())
            self.assertGreaterEqual(p.adapter.width(),p.adapter.fontMetrics().horizontalAdvance(p.adapter.text()))
            p.dialog.close()
            self.qt.processEvents()

    def test_theme_and_size(self):
        w = self.win
        for theme,accent in [('Dark','Pink'),('Dark','Coral'),('Dark','Tangerine'),
                             ('Aero','Pink'),('Retro Terminal','Pink'),('Vapourwave','Pink'),
                             ('Skyline','Pink'),('The Developer','#8a5cf6')]:
            w.apply_theme(theme,accent)
            for size in [(1160,830),(850,680)]:
                w.resize(*size)
                for page in (self.p, w.events_page, w.general):
                    w.tabs.setCurrentWidget(page)
                    self.qt.processEvents()
                    self.qt.processEvents()
                    self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(),0)
                    if size[0]==1160:
                        self.assertEqual(w.centralWidget().verticalScrollBar().maximum(),0)
                    if page is self.p:
                        self.assertEqual(self.p.table.horizontalScrollBar().maximum(),0)
                        self.assertGreaterEqual(self.p.table.viewport().height(),50)
                        self.assertGreaterEqual(self.p.search.width(),85)
                        self.assertEqual(self.p.model.colors,w.colors)
