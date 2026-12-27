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
    from PySide6.QtCore import QDate, QEvent, QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from linkwatch import app
    from linkwatch.activity import Endpoint
    from linkwatch.activitycontroller import ViewState
    from linkwatch.activitystore import Query
    from linkwatch.usage import DAY, Credit, Interval, midnight, observe, period_dates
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

    def ready(self):
        u = self.usage
        self.wait(lambda: u.result is not None and u.result.query == u.query and not u.waiting)
        self.qt.processEvents()
        return u.result

    def test_inactive_socket_layout_releases_its_space_on_every_switch(self):
        w, p = self.win, self.p
        origin = QPoint(0, 0)
        for style, theme, accent in (('Trace','The Developer','#f527a5'), ('Trace','Dark','Pink'),
                                     ('Legacy','The Developer','#ffc53d')):
            w.apply_theme(theme,accent,style)
            for size in ((1896,1128),(850,680)):
                w.resize(*size)
                for page in (0,2,3,1,3,2):
                    self.show(page)
                    self.qt.processEvents()
                    controls = p.views.button(3) if page == 3 else p.search
                    target = (p.table,p.table,p.applications,p.usage)[page]
                    gap = target.mapTo(p,origin).y() - controls.mapTo(p,origin).y() - controls.height()
                    self.assertLessEqual(gap,16,(style,size,page,gap))
                    self.assertGreaterEqual(gap,0)
                    self.assertTrue(target.isVisible())
                    if page >= 2:
                        self.assertFalse(p.table.isVisible())
                        self.assertFalse(p.inspector.isVisible())
        w.apply_theme('The Developer','#f527a5','Trace')
        w.trace.pin.click()
        self.show(3)
        self.assertTrue(w.trace.pin_holder.isVisible())
        self.assertLessEqual(p.usage.y()-p.views.button(3).geometry().bottom(),16)

    def test_history_from_application_or_child_uses_executable_and_survives_period_change(self):
        self.win.apply_theme('The Developer','#f527a5','Trace')
        self.show(2)
        a = flow(name='waterfox-bin',identity='waterfox')
        b = flow(2,name='waterfox-bin',identity='different',pid=51)
        self.accept(a,b)
        self.accept(replace(a,tcp_bytes=(8004000,9002000)),b,t=3)
        tree, p, u = self.tree,self.p,self.usage
        self.assertFalse(p.history.isEnabled())
        root = tree.entries.index(0,0)
        tree.setCurrentIndex(root)
        self.assertTrue(p.history.isEnabled())
        tree.expand(root)
        tree.setCurrentIndex(tree.entries.index(0,0,root))
        p.history.click()
        self.assertEqual(p.view,3)
        self.assertFalse(self.c.running)
        result = self.ready()
        self.assertTrue(u.plot.isVisible())
        self.assertEqual(result.query.executable,'waterfox')
        self.assertEqual(result.history.total.rx,4000)
        self.assertEqual(sum(v.tx for v in result.history.buckets if v),2000)
        self.assertEqual(len(result.history.buckets),24)
        self.assertEqual(u.table.currentRow(),2)
        self.assertIn('waterfox-bin',u.plot.accessibleName())
        self.assertEqual(u.plot.source,u.table.item(2,0).text().strip())
        u.toggle.click()
        self.assertIsNone(self.ready().history)
        self.assertEqual([i.row() for i in u.table.selectionModel().selectedRows()],[2])
        u.toggle.click()
        self.assertEqual(self.ready().history,result.history)
        self.assertFalse(tree.entries.roots)
        u.period.setCurrentIndex(2)
        month = self.ready()
        self.assertEqual(month.history.key,result.history.key)
        self.assertEqual(month.history.total,result.history.total)
        self.assertFalse(self.db.exists())
        self.win.hide()
        self.qt.processEvents()
        self.assertIsNone(u.plot.history)
        self.assertFalse(u.plot.source or u.executable or u.app_label or u.key)
        self.assertNotIn('waterfox',u.plot.toolTip())

    def test_no_history_link_for_anonymous_or_loopback_sockets(self):
        self.show(2)
        self.accept(replace(flow(),owners=()),
                    replace(flow(2),peer=Endpoint(ip_address('127.0.0.1'),5555)))
        self.assertEqual(len(self.tree.entries.roots),2)
        for row in (0,1):
            self.tree.setCurrentIndex(self.tree.entries.index(row,0))
            self.assertFalse(self.p.history.isEnabled())

    def test_custom_dates_history_selection_drill_down_and_collapse(self):
        w, p, u = self.win,self.p,self.usage
        w.apply_theme('Dark','Pink','Trace')
        w.resize(840,680)
        self.show(3)
        today = date.today()
        for n in range(8):
            start = midnight(today-n*DAY)+3600
            p._record(Interval('apps',start,start+2,2,(
                Credit('browser','Waterfox',100+n,50),
                Credit('other','Other',300 if n else 1,5))))
        self.ready()
        u.period.setCurrentIndex(u.period.findData('custom'))
        u.start_date.setDate(QDate(today-3*DAY))
        u.end_date.setDate(QDate(today-DAY))
        result = self.ready()
        self.assertEqual((result.query.start,result.query.end),(today-3*DAY,today))
        self.assertTrue(u.start_date.isVisible() and u.end_date.isVisible())
        self.assertEqual(u.start_date.minimumDate(),QDate(today-89*DAY))
        self.assertEqual(u.end_date.maximumDate(),QDate(today))
        self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(),0)
        self.assertEqual(u.table.item(3,0).text().strip(),'Waterfox')
        u.table.selectRow(3)
        selected = self.ready()
        self.assertEqual([b.rx for b in selected.history.buckets],[103,102,101])
        self.assertEqual(selected.history.total.tx,150)
        self.assertEqual(u.plot.source,'Waterfox')
        u.table.selectRow(2)
        u.table.selectRow(3)
        self.assertEqual(self.ready().history,selected.history)
        self.assertEqual(u.plot.source,'Waterfox')
        self.assertTrue(u.plot.has_points)
        self.assertFalse(u.plot.message)
        u.plot.setFocus()
        QTest.keyClick(u.plot,Qt.Key.Key_Home)
        QTest.keyClick(u.plot,Qt.Key.Key_Right)
        self.assertIn('102 received',u.plot.accessibleDescription())
        QTest.keyClick(u.plot,Qt.Key.Key_Return)
        day = self.ready()
        self.assertEqual(day.query.start,today-2*DAY)
        self.assertEqual(day.history.buckets[1].rx,102)
        self.assertEqual(day.history.key,selected.history.key)
        self.assertTrue(u.current.isEnabled())
        self.assertEqual(u.period.currentText(),'Day')
        self.assertTrue(u.return_to_range.isVisible())
        self.assertEqual(w.centralWidget().horizontalScrollBar().maximum(),0)
        u.return_to_range.click()
        self.assertEqual(self.ready().history,selected.history)
        self.assertFalse(u.return_to_range.isVisible())
        u.plot.grab()
        QTest.mouseClick(u.plot,Qt.MouseButton.LeftButton,pos=u.plot.plot.center())
        self.assertEqual(self.ready().history,day.history)
        u.current.click()
        self.assertEqual(self.ready().history.total.rx,100)
        self.assertEqual(u.table.currentRow(),2)
        height = u.table.height()
        u.toggle.click()
        self.assertIsNone(self.ready().history)
        self.assertFalse(u.plot.isVisible())
        self.assertGreater(u.table.height(),height+60)
        u.toggle.click()
        self.assertEqual(self.ready().history.total.rx,100)
        u.period.setCurrentIndex(3)
        self.ready()
        u.start_date.setDate(QDate(today))
        self.assertEqual(u.start_date.date(),u.end_date.date())
        self.assertEqual(len(self.ready().history.buckets),24)
        u.table.selectRow(1)
        self.assertEqual(self.ready().history.total.rx,101)
        p.configure(w.settings,clear=True)
        self.assertFalse(self.ready().history.total)
        self.assertFalse(u.key or u.executable or u.app_label)
        self.assertFalse(self.c.running)

    def test_date_popup_keyboard_and_sparse_history(self):
        w, p, u = self.win,self.p,self.usage
        w.apply_theme('The Developer','#f527a5','Trace')
        self.show(3)
        today = date.today()
        start = midnight(today-4*DAY)+3600
        p._record(Interval('apps',start,start+2,2,(Credit('browser','Waterfox',0,0),)))
        self.ready()
        u.period.setCurrentIndex(u.period.findData('custom'))
        field = u.start_date
        calendar = field.calendarWidget()
        self.qt.processEvents()
        QTest.mouseClick(field,Qt.MouseButton.LeftButton,pos=QPoint(field.width()-10,field.height()//2))
        self.wait(calendar.isVisible)
        QTest.keyClick(calendar.focusWidget() or calendar,Qt.Key.Key_Left)
        QTest.keyClick(calendar.focusWidget() or calendar,Qt.Key.Key_Return)
        self.wait(lambda:not calendar.isVisible())
        report = self.ready()
        self.assertEqual(report.query.start,today-7*DAY)
        u.table.selectRow(2)
        self.ready()
        self.assertTrue(u.plot.has_points)
        u.plot.grab()
        QTest.keyClick(u.plot,Qt.Key.Key_Home)
        self.assertIn('No observations',u.plot.accessibleDescription())
        for _ in range(3):
            QTest.keyClick(u.plot,Qt.Key.Key_Right)
        self.assertIn('0 combined bytes',u.plot.accessibleDescription())
        QTest.keyClick(u.plot,Qt.Key.Key_End)
        QTest.keyClick(u.plot,Qt.Key.Key_Return)
        self.assertFalse(self.ready().history.total)
        self.assertIn('No observations',u.plot.message)
        self.assertEqual(u.plot.height(),58)
        u.return_to_range.click()
        self.assertEqual(self.ready().query.start,today-7*DAY)
        self.assertEqual(u.plot.source,'Waterfox')

    def test_legacy_starts_collapsed_and_chart_choice_survives_style_preview(self):
        self.show(3)
        u = self.usage
        self.assertFalse(u.toggle.isChecked())
        self.win.apply_theme('Dark','Pink','Trace')
        self.assertTrue(u.toggle.isChecked())
        u.toggle.click()
        self.win.apply_theme('Dark','Pink','Legacy')
        self.assertFalse(u.toggle.isChecked())
        u.toggle.click()
        self.win.apply_theme('Dark','Pink','Trace')
        self.assertFalse(u.toggle.isChecked())
        self.win.apply_theme('Dark','Pink','Legacy')
        self.assertTrue(u.toggle.isChecked())
        self.assertFalse(self.c.running)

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
        self.assertEqual(model.summary,'TCP ↓ 12.00  ↑ 1.00 Mb/s  ·  3/4 non-loopback sockets measured')
        self.assertIn(model.summary,self.p.adapter.toolTip())
        self.assertEqual(model.index(3,3).data(),'—')
        self.tree.expand(root)
        self.assertEqual(model.rowCount(root),2)
        child = model.index(0,0,root)
        self.assertIn('PID 42',child.data())
        self.tree.expand(child)
        self.assertIn('3/4 non-loopback',model.summary)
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
        self.assertFalse(model.summary)
        self.p.search.setText('155')
        self.assertEqual(model.rowCount(),1)
        self.assertIn('1/1 non-loopback',model.summary)
        self.p.search.clear()
        self.p.protocol.setCurrentText('UDP')
        self.assertEqual(model.index(0,0).data(),'Voice')
        self.assertEqual(model.summary,'0/1 non-loopback sockets measured')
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
            self.usage.options.click()
            w.preferences_dialog.done(cancel(w.preferences_dialog))
            save.assert_not_called()
            clear.assert_not_called()
            self.assertFalse(self.c.running)
            with patch.object(QMessageBox,'warning') as warning:
                save.side_effect = OSError()
                self.usage.options.click()
                w.preferences_dialog.done(edit(w.preferences_dialog))
                warning.assert_called_once()
                self.assertEqual(w.settings,original)
                self.assertFalse(self.c.running)
                clear.assert_not_called()
                save.side_effect = None
                self.usage.options.click()
                w.preferences_dialog.done(edit(w.preferences_dialog))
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
