"""Offscreen application trees, report navigation and preference transactions."""
from dataclasses import replace
from datetime import date
from ipaddress import ip_address
import os
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from linkwatch import app
    from linkwatch.activity import Endpoint
    from linkwatch.activitycontroller import ViewState
    from linkwatch.activitystore import Query
    from linkwatch.usage import DAY, Credit, Interval, observe, period_dates
    from test_activity import sample
    from test_usage import flow
    import test_dashboard
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class UsageGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        self.case = test_dashboard.DashboardTests()
        self.case.qt = self.qt
        self.addCleanup(self.qt.sendPostedEvents,None,QEvent.Type.DeferredDelete)
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.win = self.case.window
        self.win.tick_neighbors = self.win.tick_hardware = lambda:None
        self.p = self.win.activity
        self.c = self.p.controller
        self.c.reader = Mock(side_effect=lambda g,b,c: replace(sample(flow(),generation=g),boot=b))
        self.usage = self.p.usage
        self.tree = self.p.applications
        self.db = self.case.profile/'activity.sqlite3'

    def wait(self, condition, timeout=2):
        end = time.monotonic()+timeout
        while not condition() and time.monotonic()<end:
            QTest.qWait(10)
        self.assertTrue(condition())

    def show(self, index):
        self.win.tabs.setCurrentWidget(self.p)
        self.p.views.button(index).click()
        self.c.timer.stop()
        self.qt.processEvents()

    def accept(self, *items, t=1):
        self.c._accept(replace(sample(*items,t=t,generation=self.c.generation),
                               boot=self.win.boot,wall=time.time()-30+t))

    def test_tree_executable_process_socket_sort_filter_and_pause(self):
        self.show(2)
        a = flow()
        b = flow(2,pid=99)
        other = flow(3,identity='another',pid=155)
        udp = replace(flow(4,name='Voice',identity='voice',pid=177),protocol='UDP',tcp_bytes=None)
        loop = replace(flow(5),peer=Endpoint(ip_address('127.0.0.1'),4040))
        self.accept(a,b,other,udp,loop)
        fast = replace(a,tcp_bytes=(11000000,9250000))
        self.accept(fast,b,other,udp,loop,t=3)
        model = self.tree.entries
        self.assertEqual(model.rowCount(),4)
        root = model.index(0,0)
        self.assertEqual(root.data(),'Browser · test-b')
        self.assertEqual(model.index(0,2).data(),'2 / 2')
        self.assertEqual(model.index(0,3).data(),'12.00')
        self.assertEqual(model.index(0,4).data(),'1.00')
        self.assertEqual(model.index(3,3).data(),'—')
        self.tree.expand(root)
        self.assertEqual(model.rowCount(root),2)
        child = model.index(0,0,root)
        self.assertIn('PID 42',child.data())
        self.tree.expand(child)
        ix = model.index(0,0,child)
        self.assertEqual(ix.data(),'203.0.113.4:443')
        self.assertEqual(ix.parent(),child)
        self.assertIn('192.0.2.10',ix.data(Qt.ItemDataRole.ToolTipRole))
        self.tree.setCurrentIndex(ix)
        self.accept(b,other,udp,loop,replace(fast,tcp_bytes=(11000001,9666666)),t=5)
        self.assertEqual(self.tree.currentIndex().data(),'203.0.113.4:443')
        self.assertTrue(self.tree.isExpanded(self.tree.currentIndex().parent()))
        self.tree.sortByColumn(3,Qt.SortOrder.AscendingOrder)
        self.assertEqual(model.index(0,3).data(),'0.00')
        self.assertEqual(model.index(3,3).data(),'—')
        self.assertEqual(self.tree.currentIndex().data(),'203.0.113.4:443')
        self.p.hide_loopback.click()
        self.assertEqual(model.rowCount(),3)
        self.p.search.setText('PID absent')
        self.assertFalse(model.roots)
        self.p.search.setText('155')
        self.assertEqual(model.rowCount(),1)
        self.p.search.clear()
        self.p.protocol.setCurrentText('UDP')
        self.assertEqual(model.index(0,0).data(),'Voice')
        self.p.pause.click()
        self.assertFalse(self.c.running)
        self.assertEqual(model.rowCount(),1)
        self.p.pause.click()
        self.assertTrue(self.c.running)
        self.assertFalse(model.roots)

    def test_5000_flows_with_lazy_children_and_no_hidden_socket_retention(self):
        self.show(2)
        inputs = [flow(i+1,identity=f'key-{i%20}',pid=i+1000,name=f'app-{i%20}') for i in range(5000)]
        traffic = observe(sample(*inputs),sample(*inputs,t=3),2)
        self.p.present(ViewState((), 'Live', '', 3, traffic))
        self.assertEqual(len(self.tree.entries.roots),20)
        self.assertEqual(self.tree.entries.index(0,2).data(),'250 / 250')
        self.tree.expand(self.tree.entries.index(0,0))
        self.assertEqual(self.tree.entries.rowCount(self.tree.entries.index(0,0)),250)
        self.win.tabs.setCurrentIndex(0)
        self.assertFalse(self.tree.entries.roots)
        self.assertFalse(self.c.previous)
        self.assertFalse(self.db.exists())

    def test_visible_background_off_and_stale_generation(self):
        self.show(0)
        self.assertTrue(self.c.running)
        self.accept(flow())
        self.p.views.button(3).click()
        self.assertFalse(self.c.running)
        self.assertIsNone(self.c.previous)
        self.wait(lambda:self.usage.result is not None)
        self.c.reader.assert_not_called()
        self.assertFalse(self.db.exists())
        self.p.configure(replace(self.win.settings,activity_mode='background',activity_interval=9))
        self.c.timer.stop()
        self.assertTrue(self.c.running)
        self.assertEqual(self.c.interval,9)
        self.win.hide()
        self.assertTrue(self.c.running)
        self.assertFalse(self.c.visible)
        self.accept(flow())
        self.accept(flow(tx=9_000_211),t=3)
        self.assertFalse(self.p.model.records)
        self.assertFalse(self.c.inventory.rows)
        self.assertFalse(self.tree.entries.roots)
        self.win.show()
        self.wait(lambda:self.usage.result is not None and self.usage.result.apps is not None)
        self.assertEqual(self.usage.result.apps.tx,211)
        self.p.views.button(2).click()
        self.p.pause.click()
        self.win.hide()
        self.assertFalse(self.c.running)
        self.win.show()
        self.p.pause.click()
        self.assertTrue(self.c.running)
        stale = replace(sample(flow(),generation=self.c.generation),boot=self.win.boot)
        self.p.configure(replace(self.win.settings,activity_mode='off'))
        self.c._accept(stale)
        self.assertFalse(self.c.running)
        self.assertIsNone(self.c.previous)
        self.assertFalse(self.c.timer.isActive())
        self.assertFalse(self.p.pause.isEnabled())
        self.assertIn('off',self.tree.empty.text())

    def test_adapter_exact_once_new_baseline_on_rebind_clear_and_opt_in(self):
        w,p = self.win,self.p
        p.configure(replace(w.settings,activity_mode='off'))
        self.show(3)
        old = replace(w.current,counters={'rx_bytes':43,'tx_bytes':25})
        w.previous = p.adapter_baseline = old
        new = replace(old,mono=old.mono+2,wall=old.wall+2,counters={'rx_bytes':2000043,'tx_bytes':500025})
        with (patch.object(w,'check_inventory',return_value=False),patch.object(w,'learn_current_speed'),
              patch.object(w,'read_current',return_value=new),patch.object(w,'update_status'),
              patch.object(w.graph,'push') as push):
            w.poll()
        self.assertEqual(push.call_args.args[0],(8.,2.))
        p.record_adapter(old,new,(2_000_000,500_000),w.settings.adapter_id,w.boot)
        newer = replace(new,mono=new.mono+2,wall=new.wall+2)
        p.record_adapter(new,newer,(1,1),'changed-id',w.boot)
        p.record_adapter(new,newer,(1,1),w.settings.adapter_id,'new boot')
        self.wait(lambda:self.usage.result and self.usage.result.adapter)
        total = self.usage.result.adapter
        self.assertEqual((total.rx,total.tx,total.seconds),(2_000_000,500_000,2.))
        self.assertEqual(self.usage.table.item(0,3).text(),'2.38 MiB')
        self.assertFalse(self.usage.result.apps)
        self.assertFalse(self.c.running)
        self.assertFalse(self.db.exists())
        p.configure(replace(w.settings,save_adapter_usage=True,activity_mode='off'))
        p.record_adapter(new,newer,(1,1),w.settings.adapter_id,w.boot)
        end = replace(newer,mono=newer.mono+2,wall=newer.wall+2)
        p.record_adapter(newer,end,(13,17),w.settings.adapter_id,w.boot)
        self.wait(lambda:self.usage.result and self.usage.result.adapter)
        self.assertEqual(self.usage.result.adapter.rx,13)
        self.assertTrue(self.db.exists())
        p.set_adapter(new.interface,'replacement')
        p.record_adapter(newer,end,(13,17),'replacement',w.boot)
        self.wait(lambda:self.usage.result is not None)
        self.assertFalse(self.usage.result.adapter)
        p.configure(w.settings,clear=True)
        self.wait(lambda:not p.clear_timer.isActive())
        self.assertIsNone(p.adapter_baseline)

    def test_switch_periods_while_hidden_live_collection_stays_stopped(self):
        self.show(3)
        self.wait(lambda:self.usage.result is not None)
        u = self.usage
        self.assertEqual(u.query.start,date.today())
        self.assertFalse(u.next.isEnabled())
        for index,grain in enumerate(('day','week','month')):
            u.period.setCurrentIndex(index)
            start,end = period_dates(grain,date.today())
            self.assertEqual((u.query.start,u.query.end),(start,end))
            u.previous.click()
            self.assertEqual(u.query.end,start)
            u.next.click()
            self.assertFalse(u.next.isEnabled())
            u.previous.click()
            u.current.click()
            self.assertEqual(u.query.start,start)
        self.wait(lambda:u.result is not None)
        self.assertEqual(u.query,u.result.query)
        self.assertEqual(u.table.item(1,1).text(),'—')
        self.assertFalse(self.db.exists())
        self.c.reader.assert_not_called()
        self.win.hide()
        self.assertFalse(u.timer.isActive())
        self.assertEqual(u.table.rowCount(),0)
        self.assertIsNone(u.result)

    def test_preferences_cancel_failure_restore_and_clear_only_on_save(self):
        w,p = self.win,self.p
        self.show(3)
        original = w.settings
        def edit(dialog):
            self.assertEqual(dialog.sections.currentRow(),dialog.monitoring_index)
            dialog.activity_mode.setCurrentIndex(dialog.activity_mode.findData('background'))
            dialog.activity_interval.setValue(11)
            dialog.save_adapter_usage.setChecked(True)
            dialog.save_app_usage.setChecked(True)
            with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Cancel):
                dialog.clear_usage.click()
                self.assertFalse(dialog.clear_requested)
            with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
                dialog.clear_usage.click()
                self.assertTrue(dialog.clear_requested)
            self.assertFalse(self.c.running)
            self.assertFalse(self.db.exists())
            return QDialog.DialogCode.Accepted
        def cancel(dialog):
            edit(dialog)
            dialog.restore_defaults()
            self.assertFalse(dialog.clear_requested)
            self.assertEqual(dialog.activity_mode.currentData(),'visible')
            self.assertEqual(dialog.activity_interval.value(),2)
            self.assertFalse(dialog.save_app_usage.isChecked())
            self.assertFalse(dialog.save_adapter_usage.isChecked())
            self.assertEqual(dialog.settings().include_prereleases,original.include_prereleases)
            self.assertEqual(dialog.settings().automatic_updates,original.automatic_updates)
            edit(dialog)
            return QDialog.DialogCode.Rejected
        with (patch.object(app,'discover',return_value=w.adapters),patch.object(w,'start_monitor') as restart,
              patch.object(p.worker,'clear',wraps=p.worker.clear) as clear,
              patch.object(app,'save_preferences') as save):
            with patch.object(app.SettingsDialog,'exec',cancel):
                self.usage.options.click()
            save.assert_not_called()
            clear.assert_not_called()
            self.assertFalse(self.c.running)
            with (patch.object(app.SettingsDialog,'exec',edit),patch.object(QMessageBox,'warning') as warning):
                save.side_effect = OSError()
                self.usage.options.click()
                warning.assert_called_once()
                self.assertEqual(w.settings,original)
                self.assertFalse(self.c.running)
                clear.assert_not_called()
                save.side_effect = None
                self.usage.options.click()
                clear.assert_called_once()
                self.assertTrue(w.settings.save_adapter_usage and w.settings.save_app_usage)
                self.assertTrue(self.c.running)
                self.assertEqual(self.c.interval,11)
                self.c.timer.stop()
                self.wait(lambda:not p.clear_timer.isActive())
                warning.assert_called_once()
            restart.assert_not_called()

    def test_corrupt_clear_warns_without_touching_events(self):
        self.db.write_bytes(b'damaged')
        before = self.win.store.revision
        with patch.object(QMessageBox,'warning') as warning:
            self.p.configure(self.win.settings,True)
            self.wait(lambda:warning.called)
            self.assertIn('Could not clear',warning.call_args.args[2])
            self.assertFalse(self.p.clear_timer.isActive())
        self.assertEqual(self.db.read_bytes(),b'damaged')
        self.assertEqual(before,self.win.store.revision)

    def test_background_analytics_redacted_in_export(self):
        self.p.configure(replace(self.win.settings,activity_mode='background',save_app_usage=True))
        self.c.timer.stop()
        self.accept(flow(name='DistinctiveTestName'))
        self.accept(flow(name='DistinctiveTestName',rx=8_000_023),t=3)
        self.show(3)
        self.wait(lambda:self.usage.result and self.usage.result.apps)
        self.assertIn(b'DistinctiveTestName',self.db.read_bytes())
        self.assertNotIn(b'203.0.113.4',self.db.read_bytes())
        self.assertNotIn(b'test-browser',self.db.read_bytes())
        target = self.case.profile/'diagnostic.json'
        with (patch.object(app.QFileDialog,'getSaveFileName',return_value=(str(target),'')),
              patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes),
              patch.object(QMessageBox,'information')):
            self.win.export_diagnostics()
        for f in [target,*self.case.profile.glob('test.sqlite*')]:
            self.assertNotIn(b'DistinctiveTestName',f.read_bytes())
            self.assertNotIn(b'203.0.113.4',f.read_bytes())

    def test_all_appearances_normal_and_small(self):
        win = self.win
        for theme,accent in [('Dark','Pink'),('Dark','Coral'),('Dark','Tangerine'),
                             ('Aero','Pink'),('Retro Terminal','Pink'),('Vapourwave','Pink'),
                             ('Skyline','Pink'),('The Developer','#ffc440')]:
            win.apply_theme(theme,accent)
            for size in [(1160,830),(850,680)]:
                win.resize(*size)
                for page,view in [(2,self.tree),(3,self.usage.table)]:
                    self.show(page)
                    if page==2:
                        self.accept(flow())
                        self.accept(flow(tx=9_000_099),t=3)
                    self.qt.processEvents()
                    self.qt.processEvents()
                    self.assertEqual(win.centralWidget().horizontalScrollBar().maximum(),0)
                    self.assertEqual(view.horizontalScrollBar().maximum(),0)
                    self.assertGreaterEqual(view.viewport().height(),50)
                    if size[0]==1160:
                        self.assertEqual(win.centralWidget().verticalScrollBar().maximum(),0)
                    self.assertEqual(self.tree.entries.colors,win.colors)
                    self.assertEqual(self.usage.colors,win.colors)
