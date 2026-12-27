"""Exercise the real widgets offline. No native authorization or tool execution."""
from contextlib import ExitStack
from dataclasses import replace
from threading import Event
from ipaddress import ip_address
import time
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QMenu
    from linkwatch import app, firewall_access as access
    from linkwatch.activity import Endpoint, Row
    from linkwatch.threats import Feed
    from linkwatch.activitycontroller import ViewState
    from linkwatch.firewall import Change, FirewallError, Spec, plan
    from linkwatch.firewall_editor import PolicyEditor, ReviewDialog, RuleEditor, SnapshotDialog
    from linkwatch.firewall_history import restore_plans
    from linkwatch.preferences import SettingsDialog
    from test_activity import example, sample
    from test_firewall import HOST, add, kde_connect, native, ufw, zones
    from test_multimonitor import dashboard, settings
    from test_usage import flow
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication=None


@unittest.skipIf(QApplication is None,'Requires PySide6')
class Interface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt=QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.report=ufw(('22/tcp','ALLOW IN','192.0.2.0/24'),('OpenSSH','LIMIT IN','Anywhere'))
        self.sessions=self.stack.enter_context(patch('linkwatch.firewallview.AdminSession'))
        self.sessions.return_value.manager='ufw'
        self.sessions.return_value.domains=False
        self.sessions.return_value.expires=access.session_time()+300
        self.sessions.return_value.alive=True
        self.probe=self.stack.enter_context(patch.object(access,'inspect',return_value=self.report))
        self.system=self.stack.enter_context(patch('linkwatch.preferences.inspect_firewall',return_value=self.report))
        self.write=self.stack.enter_context(patch.object(access,'commit',return_value='Request accepted'))
        self.restore=self.stack.enter_context(patch.object(access,'restore',return_value='Restored'))
        self.stack.enter_context(patch.object(access,'surroundings',return_value=HOST))
        self.stack.enter_context(patch('linkwatch.threatwatch.load',side_effect=AssertionError('unexpected download')))
        self.stack.enter_context(patch('linkwatch.threatwatch.inspect',side_effect=AssertionError('unexpected read')))
        self.stack.enter_context(patch.object(app,'save_preferences'))

    def open(self,enabled=True):
        env=self.stack.enter_context(dashboard(self.qt,replace(settings(),firewall_enabled=enabled)))
        self.w=env.window
        self.page=self.w.firewall_page
        self.w.resize(1050,735)
        self.qt.processEvents()
        return self.page

    def wait(self,request=None):
        timer=request or self.page.job
        for _ in range(125):
            self.qt.processEvents()
            if not timer.isActive():
                return
            QTest.qWait(12)
        self.fail('System request did not finish')

    def unlock(self):
        page=self.open()
        self.w.tabs.setCurrentWidget(page)
        self.wait()
        self.assertFalse(page.unlocked)
        self.assertTrue(page.admin.isEnabled())
        self.assertFalse(any(b.isEnabled() for b in page.actions[:5]))
        page.admin.click()
        self.wait()
        self.assertTrue(page.unlocked)
        self.assertTrue(page.snapshots.isEnabled())
        self.assertIn('admin',self.w.read_only.text().lower())
        return page

    def test_disabled_and_enable_rollback_saved_switch_and_legacy(self):
        page=self.open(False)
        self.assertEqual(self.w.tabs.count(),6)
        self.assertEqual(self.w.tabs.indexOf(page),-1)
        self.assertFalse(self.w.activity.firewall_enabled)
        self.probe.assert_not_called()
        self.system.assert_not_called()
        enabled=replace(self.w.settings,firewall_enabled=True)
        app.save_preferences.side_effect=OSError()
        with patch.object(QMessageBox,'warning'):
            self.w._save_editor_settings(enabled,None)
        self.assertEqual(self.w.tabs.count(),6)
        app.save_preferences.side_effect=None
        self.w._save_editor_settings(enabled,None)
        self.assertEqual(self.w.tabs.count(),7)
        self.assertTrue(self.w.activity.firewall_enabled)
        self.w.trace.go(6)
        self.wait()
        self.assertIs(self.w.tabs.currentWidget(),page)
        self.w.apply_theme('The Developer','#ffc33d','Legacy')
        self.assertEqual(self.w.tabs.tabText(6),'Firewall')
        self.w._save_editor_settings(replace(enabled,firewall_enabled=False),None)
        self.assertEqual(self.w.tabs.count(),6)
        self.assertFalse(self.w.activity.firewall_enabled)
        self.assertFalse(page.active or page.watch.selected)
        self.write.assert_not_called()

    def test_preferences_disclaimer_protected_status_and_off_defaults(self):
        self.open(False)
        w=self.w
        dlg=SettingsDialog(w.settings,w,dict(w.adapters),lambda:w.current)
        dlg.show()
        self.system.assert_not_called()
        dlg.sections.setCurrentRow(dlg.firewall_index)
        self.wait(dlg.firewall_request)
        self.system.assert_called_once_with('auto',admin=False)
        self.assertIn('Active',dlg.manager_state.text())
        dlg.verify.click()
        self.wait(dlg.firewall_request)
        self.system.assert_called_with('auto',admin=True)
        self.assertFalse(dlg.module.isChecked() or dlg.acknowledge.isEnabled())
        self.assertTrue(dlg.feed_ips.isEnabled())
        self.assertFalse(dlg.admin_time.isEnabled())
        self.assertEqual(dlg.admin_time.currentData(),5)
        dlg.module.click()
        self.assertTrue(dlg.admin_time.isEnabled())
        self.assertEqual([dlg.admin_time.itemData(i) for i in range(dlg.admin_time.count())],[1,5,10,15,30])
        dlg.admin_time.setCurrentIndex(dlg.admin_time.findData(15))
        with patch.object(QMessageBox,'warning') as warning:
            dlg.validate()
            warning.assert_called_once()
        self.assertFalse(dlg.settings().firewall_enabled)
        dlg.acknowledge.click()
        dlg.feed_domains.click()
        dlg.hagezi_ips.click()
        dlg.include_blocked.click()
        dlg.retention.setCurrentIndex(dlg.retention.findData(30))
        new=dlg.settings()
        self.assertTrue(new.firewall_enabled and new.threat_domains and new.threat_hagezi_ips and new.threat_blocked)
        self.assertFalse(new.threat_hagezi_domains or new.threat_ips)
        self.assertEqual(new.firewall_snapshot_days,30)
        self.assertEqual(new.firewall_admin_minutes,15)
        dlg.module.click()
        self.assertTrue(dlg.settings().threat_domains and dlg.settings().threat_hagezi_ips)
        self.assertFalse(dlg.settings().threat_blocked)
        self.assertFalse(dlg.acknowledge.isChecked())
        dlg.restore_defaults()
        self.assertEqual(dlg.settings().firewall_snapshot_days,7)
        self.assertEqual(dlg.settings().firewall_admin_minutes,5)
        self.assertFalse(dlg.settings().firewall_enabled)
        dlg.reject()
        self.probe.assert_not_called()
        self.write.assert_not_called()

    def test_protected_prompt_and_single_admin_session(self):
        page=self.open()
        locked=replace(self.report,status='unknown',rules=(),scopes=())
        self.probe.return_value=locked
        self.w.apply_theme('The Developer','#f22699','Trace')
        with patch.object(type(self.w.brand_credit),'allows_motion',return_value=True):
            self.w.tabs.setCurrentWidget(page)
            self.wait()
            self.assertTrue(page.padlock.isVisible() and page.unlock_button.isVisible())
            self.assertFalse(page.padlock.pixmap().isNull())
            self.assertTrue(page.empty.text().startswith('Use Admin'))
            self.assertLess(page.padlock.geometry().bottom(),page.empty.geometry().top())
            self.assertLess(page.empty.geometry().bottom(),page.unlock_button.geometry().top())
            self.assertEqual(page.admin.pulse.state(),page.admin.pulse.State.Running)
            self.assertEqual(page.admin.pulse.loopCount(),2)
            page.views.button(2).click()
            self.assertFalse(page.unlock_button.isVisible() or page.padlock.isVisible())
            page.views.button(0).click()
            self.assertEqual(page.admin.pulse.state(),page.admin.pulse.State.Stopped)
            page.search.setText('empty')
            self.assertFalse(page.unlock_button.isVisible())
            page.search.clear()
            self.probe.return_value=self.report
            page.unlock_button.click()
            self.wait()
        self.assertTrue(page.unlocked)
        self.assertFalse(page.unlock_button.isVisible() or page.padlock.isVisible())
        self.sessions.assert_called_once_with('ufw',False,5)
        self.write.assert_not_called()

    def test_reduced_motion_conflicts_and_configured_deadline(self):
        page=self.open()
        locked=replace(self.report,status='unknown',rules=(),scopes=())
        self.probe.return_value=locked
        with patch.object(type(self.w.brand_credit),'allows_motion',return_value=False):
            self.w.tabs.setCurrentWidget(page)
            self.wait()
        self.assertTrue(page.unlock_button.isVisible())
        self.assertEqual(page.admin.pulse.state(),page.admin.pulse.State.Stopped)
        for unavailable in (replace(locked,conflict='Mixed backends'),replace(locked,status='inactive')):
            self.probe.return_value=unavailable
            page.refresh()
            self.wait()
            self.assertFalse(page.admin.isEnabled() or page.unlock_button.isVisible() or page.padlock.isVisible())
        self.probe.return_value=self.report
        page.refresh()
        self.wait()
        page.admin.click()
        self.wait()
        helper=page.session
        self.w._save_editor_settings(replace(self.w.settings,firewall_admin_minutes=30),None)
        self.wait()
        helper.close.assert_called_once()
        self.assertFalse(page.unlocked)
        self.assertIn('30 minutes',page.admin.toolTip())
        self.sessions.return_value.expires=access.session_time()+1800
        page.admin.click()
        self.wait()
        self.sessions.assert_called_with('ufw',False,30)
        self.assertTrue(page.unlocked)
        self.assertRegex(page.admin.text(),r'^Lock · (30:00|29:5[5-9])$')
        self.write.assert_not_called()

    def test_tab_navigation_retains_deadline_but_expiry_and_hide_drop_authority(self):
        page=self.unlock()
        page.table.selectRow(0)
        self.assertTrue(page.actions[1].isEnabled())
        page.table.selectRow(1)
        self.assertFalse(page.actions[2].isEnabled())
        page.watch.report=page.report
        page.expires=0
        page._tick()
        self.assertFalse(page.unlocked or page.report)
        self.assertIsNone(page.watch.report)
        page.refresh()
        self.wait()
        page.admin.click()
        self.wait()
        session, expires = page.session, page.expires
        self.w.tabs.setCurrentWidget(self.w.general)
        self.assertTrue(page.authorized and page.admin.isVisible())
        self.assertIs(page.admin.parentWidget(), self.w.header)
        self.assertFalse(page.unlocked or page.actions[0].isEnabled())
        self.w.tabs.setCurrentWidget(page)
        self.wait()
        self.assertTrue(page.unlocked)
        self.assertIs(page.session,session)
        self.assertEqual(page.expires,expires)
        self.w.tabs.setCurrentWidget(self.w.general)
        self.w.hide()
        self.assertFalse(page.unlocked or page.report)
        self.write.assert_not_called()

    def test_one_unlock_across_views_list_refresh_and_preferences_with_fixed_deadline(self):
        page=self.unlock()
        session=page.session
        deadline=page.expires
        for section in (1,2,0):
            page.views.button(section).click()
            self.assertTrue(page.unlocked)
            page.refresh_button.click()
            self.wait()
            self.assertIs(page.session,session)
            self.assertEqual(page.expires,deadline)
            self.assertIs(self.probe.call_args.kwargs['run'],session.read)
        page.watch.check(True)
        self.assertIs(page.watch.session,session)
        w=self.w
        dlg=SettingsDialog(w.settings,w,dict(w.adapters),lambda:w.current)
        dlg.show()
        dlg.sections.setCurrentRow(dlg.firewall_index)
        self.wait(dlg.firewall_request)
        dlg.verify.click()
        self.wait(dlg.firewall_request)
        self.system.assert_called_with('ufw',admin=True,run=session.read)
        dlg.reject()
        page.configure(replace(w.settings,firewall_snapshot_days=30))
        self.assertEqual(page.expires,deadline)
        self.assertIs(page.session,session)
        session.start.assert_called_once()
        self.sessions.assert_called_once_with('ufw',False,5)
        page.admin.click()
        self.wait()
        session.close.assert_called_once()
        self.assertIsNone(page.watch.session)
        self.assertFalse(page.authorized or page.unlocked)
        self.assertTrue(page.admin.isEnabled())
        self.write.assert_not_called()

    def test_empty_firewalld_view_does_not_revoke_session(self):
        self.sessions.return_value.manager='firewalld'
        self.probe.return_value=zones()
        page=self.unlock()
        self.probe.return_value=replace(zones(view=2),rules=(),scopes=())
        page.view.setCurrentIndex(2)
        self.wait()
        self.assertTrue(page.authorized)
        self.assertFalse(page.unlocked or page.actions[0].isEnabled())
        self.probe.return_value=zones()
        page.view.setCurrentIndex(0)
        self.wait()
        self.assertTrue(page.unlocked)
        self.sessions.return_value.start.assert_called_once()
        self.sessions.return_value.close.assert_not_called()

    def test_cancel_while_waiting_for_polkit_discards_late_authority(self):
        page=self.open()
        self.w.tabs.setCurrentWidget(page)
        self.wait()
        release=Event()
        self.addCleanup(release.set)
        self.sessions.return_value.start.side_effect=lambda: release.wait(2)
        page.admin.click()
        self.assertEqual(page.admin.text(),'Cancel')
        page.admin.click()
        release.set()
        self.wait()
        self.assertFalse(page.authorized or page.unlocked or page.watch.session)
        self.assertTrue(page.admin.isEnabled())
        self.sessions.return_value.start.assert_called_once()
        self.sessions.return_value.close.assert_called_once()
        self.write.assert_not_called()

    def test_minimise_compact_wifi_and_manager_switch_end_the_session(self):
        page=self.unlock()
        w=self.w
        w.showMinimized()
        self.qt.processEvents()
        self.assertIsNone(page.session)
        w.showNormal()
        self.qt.processEvents()
        self.wait()
        self.assertFalse(page.authorized)
        page.admin.click()
        self.wait()
        self.assertTrue(page.authorized)
        w.trace.set_compact(True)
        self.assertIsNone(page.session)
        w.trace.set_compact(False)
        self.wait()
        page.admin.click()
        self.wait()
        self.assertTrue(page.authorized)
        with patch('linkwatch.wifi_access.Network.read',return_value=()):
            w.open_wifi()
            self.wait(w.wifi_window.job)
            w.wifi_window.close()
        self.assertTrue(page.authorized)
        with patch.object(w.wifi_window,'mutating',True):
            w._wifi_access()
        self.assertIsNone(page.session)
        self.wait()
        page.admin.click()
        self.wait()
        self.assertTrue(page.authorized)
        page.configure(replace(w.settings,firewall_backend='nftables'))
        self.assertIsNone(page.session)
        self.assertEqual(self.sessions.return_value.close.call_count,4)
        self.write.assert_not_called()

    def test_unavailable_and_cancelled_admin_are_safe(self):
        page=self.open()
        self.probe.side_effect=[self.report,FirewallError('Authorization cancelled')]
        self.w.tabs.setCurrentWidget(page)
        self.wait()
        page.admin.click()
        self.wait()
        self.assertFalse(page.unlocked)
        self.assertEqual(page.report,self.report)
        self.assertTrue(page.admin.isEnabled())
        self.assertIn('cancelled',page.status.text())
        self.assertFalse(page.actions[0].isEnabled())
        self.write.assert_not_called()

    def test_context_freezes_socket_rejects_stale_and_asks_for_ambiguous_direction(self):
        page=self.open()
        w=self.w
        p=w.activity
        w.tabs.setCurrentWidget(p)
        p.controller.timer.stop()
        row=Row(4,example(),1,3)
        p.present(ViewState((row,),'Live','',3))
        self.qt.processEvents()
        idx=p.model.index(0,0)
        self.assertTrue(idx.isValid())
        point=p.table.visualRect(idx).center()
        p.table.customContextMenuRequested.emit(point)
        menu=next(m for m in p.findChildren(QMenu) if m.isVisible())
        self.assertEqual(menu.actions()[0].text(),'Create firewall rule…')
        p.present(ViewState((),'Live','',4))
        menu.actions()[0].trigger()
        menu.close()
        self.wait()
        self.assertIs(w.tabs.currentWidget(),page)
        self.assertEqual(page.draft.peer,'203.0.113.4')
        self.assertEqual(page.draft.direction,'')
        editor=RuleEditor(page,self.report,draft=page.draft)
        self.assertEqual(editor.direction.currentData(),'')
        editor.prepare()
        self.assertFalse(editor.proposal)
        editor.direction.setCurrentIndex(editor.direction.findData('in'))
        self.assertEqual(editor.local_port.text(),'52021')
        editor.direction.setCurrentIndex(editor.direction.findData('out'))
        self.assertEqual(editor.peer_port.text(),'443')
        editor.action.setCurrentIndex(editor.action.findData('deny'))
        editor.prepare()
        self.assertEqual(editor.proposal.change.spec,Spec('out','deny','203.0.113.4','tcp',443,
                                                            source_port=52021,local='192.0.2.10'))
        p.present(ViewState((replace(row,stale=True),),'Stale','',4))
        self.assertIsNone(p._firewall_draft(p.table,p.model.index(0,0)))
        self.write.assert_not_called()

    def load_matches(self):
        page = self.open()
        w, p, watch = self.w, self.w.activity, page.watch
        w.resize(1320,812)
        w.tabs.setCurrentWidget(p)
        c = p.controller
        c.timer.stop()
        watch.mode='visible'
        watch.selected=('ips',)
        watch.feeds={'ips': Feed('ips',frozenset({ip_address('203.0.113.4')}),time.time())}
        watch.changed.emit()
        hit=flow()
        quiet=replace(flow(2),peer=Endpoint(ip_address('192.0.2.1'),443))
        other=replace(flow(3,pid=73),peer=Endpoint(ip_address('192.0.2.3'),443))
        bound=replace(flow(4),state=10,peer=None)
        c._accept(replace(sample(hit,quiet,other,bound),boot=c.boot,generation=c.generation))
        self.qt.processEvents()
        return p,watch

    def test_live_match_filter_details_sort_and_clearing(self):
        p,watch=self.load_matches()
        self.assertTrue(p.matches.isVisible() and p.matches.isEnabled())
        self.assertEqual(p.matches.text(),'Matches · 1')
        self.assertEqual(p.model.rowCount(),3)
        p.table.sortByColumn(3,Qt.SortOrder.DescendingOrder)
        p.matches.click()
        self.assertEqual(p.model.rowCount(),1)
        self.assertIn('IPsum',p.model.index(0,0).data(Qt.ItemDataRole.AccessibleDescriptionRole))
        self.assertIn('IP list match',p.model.index(0,3).data(Qt.ItemDataRole.ToolTipRole))
        self.assertIsNotNone(p.model.index(0,3).data(Qt.ItemDataRole.BackgroundRole))
        p.table.selectRow(0)
        self.assertIn('IPsum',p.brief.accessibleName())
        self.assertIn('IPsum',p.inspector.note.text())
        watch.clear()
        self.assertEqual(p.model.rowCount(),1)
        p.inspect()
        self.assertIn('203.0.113.4',p.dialog.match.text())
        watch.selected=()
        watch.changed.emit()
        self.assertFalse(p.matches.isVisible() or p.matches.isChecked() or p.dialog.match.text())
        self.assertEqual(p.model.rowCount(),3)
        self.assertFalse(p.model.shown_findings or p.empty.isVisible())
        p.dialog.close()
        self.assertFalse(watch.history)
        self.write.assert_not_called()
        self.sessions.assert_not_called()

    def test_related_listener_and_only_the_exact_application_branch(self):
        p,watch=self.load_matches()
        p.views.button(1).click()
        self.assertEqual(p.model.rowCount(),1)
        p.matches.click()
        self.assertIn('Related peer',p.model.index(0,0).data(Qt.ItemDataRole.ToolTipRole))
        p.matches.click()
        p.views.button(2).click()
        tree=p.applications
        m=tree.entries
        self.assertEqual(p.matches.text(),'Matches · 1')
        root=m.index(0,0)
        self.assertEqual(m.rowCount(root),2)
        self.assertIn('1 matching socket',root.data(Qt.ItemDataRole.AccessibleDescriptionRole))
        tree.expand(root)
        tree.setCurrentIndex(root)
        self.assertIn('1 matching socket',p.brief.accessibleName())
        self.assertFalse(root.data(Qt.ItemDataRole.DecorationRole).isNull())
        nodes=[m.index(i,0,root) for i in range(2)]
        affected=[node for node in nodes if node.data(Qt.ItemDataRole.AccessibleDescriptionRole)]
        self.assertEqual(len(affected),1)
        child=affected[0]
        self.assertEqual(m.rowCount(child),2)
        self.assertEqual(sum(bool(m.index(i,0,child).data(Qt.ItemDataRole.AccessibleDescriptionRole))
                             for i in range(2)),1)
        p.matches.click()
        root=m.index(0,0)
        self.assertEqual(m.rowCount(root),1)
        self.assertEqual(m.rowCount(m.index(0,0,root)),1)
        self.assertIn('203.0.113.4',m.index(0,0,m.index(0,0,root)).data())
        p.search.setText('IPsum')
        self.assertEqual(m.rowCount(),1)
        p.search.setText('192.0.2.3')
        self.assertFalse(m.rowCount())
        p.search.clear()
        p.views.button(3).click()
        self.assertFalse(p.matches.isVisible())
        self.assertFalse(p.model.findings or p.match_expiry.isActive())
        self.assertFalse(m.findings)
        self.sessions.assert_not_called()

    def test_domain_lookup_updates_selection_and_times_out_without_another_scan(self):
        p,watch=self.load_matches()
        watch.selected=('domains',)
        watch.feeds={'domains':Feed('domains',frozenset({'bad.example'}),time.time())}
        watch.changed.emit()
        self.assertFalse(p.model.shown_findings)
        watch.reverse('203.0.113.4','host.bad.example')
        self.assertEqual(len(p.model.shown_findings),1)
        p.search.setText('bad.example')
        self.assertEqual(p.model.rowCount(),1)
        p.table.selectRow(0)
        self.assertIn('Manual lookup',p.brief.accessibleName())
        watch.reverse_names[ip_address('203.0.113.4')]=[('host.bad.example',access.session_time()+.15)]
        p.present(p.state)
        QTest.qWait(350)
        self.assertFalse(p.model.shown_findings)
        self.assertEqual(p.model.rowCount(),0)
        p.search.clear()
        watch.reverse('203.0.113.4','host.bad.example')
        p.pause.click()
        self.assertFalse(p.model.shown_findings or p.match_expiry.isActive())
        self.sessions.assert_not_called()

    def test_application_socket_leaf_and_listening_port(self):
        self.open()
        p=self.w.activity
        self.w.tabs.setCurrentWidget(p)
        p.views.button(2).click()
        c=p.controller
        c.timer.stop()
        s=flow()
        c._accept(replace(sample(s,t=1),boot=c.boot,generation=c.generation))
        c._accept(replace(sample(replace(s,tcp_bytes=(8001000,9003000)),t=3),boot=c.boot,generation=c.generation))
        tree=p.applications
        root=tree.entries.index(0,0)
        child=tree.entries.index(0,0,root)
        leaf=tree.entries.index(0,0,child)
        self.assertTrue(leaf.isValid())
        self.assertIsNone(p._firewall_draft(tree,root))
        self.assertIsNone(p._firewall_draft(tree,child))
        self.assertEqual(p._firewall_draft(tree,leaf).peer_port,443)
        p.views.button(1).click()
        p.present(ViewState((Row(5,replace(example(state=10),peer=None),1,3),),'Live','',3))
        listener=p._firewall_draft(p.table,p.model.index(0,0))
        self.assertEqual((listener.direction,listener.peer,listener.local_port),('in','',52021))
        editor=RuleEditor(self.page,self.report,draft=listener)
        self.assertFalse(editor.any_peer.isChecked())
        editor.prepare()
        self.assertIsNone(editor.proposal)

    def test_review_dialog_risky_changes_need_exact_phrase_and_button(self):
        page=self.open()
        for change in (add(self.report,Spec('out','deny','192.0.2.1','udp',53)),
                       add(self.report,Spec('out','deny','0.0.0.0/0')),
                       plan(self.report,Change('Delete',self.report.scopes[0],original=self.report.rules[0])),
                       plan(self.report,Change('Policy',self.report.scopes[1],value='deny'))):
            dialog=ReviewDialog(page,change,HOST)
            dialog.show()
            self.qt.processEvents()
            self.assertIn('Current',[c.text() for c in dialog.cells])
            self.assertIn('Proposed',[c.text() for c in dialog.cells])
            self.assertTrue(dialog.confirmation.isVisible())
            for value in ('','apply','APPLY ','yes','APPLY!'):
                dialog.confirmation.setText(value)
                self.assertFalse(dialog.next.isEnabled())
                dialog.confirm()
                self.assertTrue(dialog.isVisible())
            dialog.confirmation.setText('APPLY')
            self.assertTrue(dialog.next.isEnabled())
            QTest.keyClick(dialog.confirmation,Qt.Key.Key_Return)
            self.assertTrue(dialog.isVisible())
            dialog.next.click()
            self.assertEqual(dialog.result(),QDialog.DialogCode.Accepted)
        self.write.assert_not_called()

    def test_ufw_application_rules_show_family_ports_and_require_review(self):
        self.probe.return_value=kde_connect()
        page=self.unlock()
        self.assertEqual(page.model.rowCount(),2)
        for i,family in enumerate((4,6)):
            page.table.selectRow(i)
            self.assertFalse(page.actions[1].isEnabled())
            self.assertTrue(page.actions[2].isEnabled())
            self.assertIn('KDE Connect',page.model.index(i,2).data())
            self.assertIn('TCP/UDP',page.model.index(i,3).data())
            self.assertIn(f'IPv{family}',page.details.text())
            self.assertIn('1714:1764/udp',page.details.text())
            with patch.object(ReviewDialog,'exec',return_value=QDialog.DialogCode.Rejected) as review:
                page.actions[2].click()
                self.wait()
                review.assert_called_once()
        page.search.setText('1714:1764/tcp')
        self.assertEqual(page.model.rowCount(),2)
        self.write.assert_not_called()

    def test_deletion_cancel_approval_verify_and_inverse(self):
        page=self.unlock()
        page.table.selectRow(0)
        with patch.object(ReviewDialog,'exec',return_value=QDialog.DialogCode.Rejected):
            page.actions[2].click()
            self.wait()
        self.write.assert_not_called()
        def accept(d):
            d.confirmation.setText('APPLY')
            d.next.click()
            return d.result()
        with patch.object(ReviewDialog,'exec',accept):
            page.actions[2].click()
            self.wait()
        self.write.assert_called_once()
        self.assertEqual(self.write.call_args.args[0].change.operation,'Delete')
        self.assertEqual(self.write.call_args.args[2],'APPLY')
        self.assertIs(self.write.call_args.kwargs['history'],page.history)
        self.assertTrue(page.unlocked)
        self.sessions.return_value.start.assert_called_once()
        self.assertTrue(page.verify_button.isVisible())
        self.probe.return_value=ufw(('OpenSSH','LIMIT IN','Anywhere'))
        page.verify_button.click()
        self.wait()
        self.assertTrue(page.unlocked)
        self.assertFalse(page.undo.isVisible())  # An append would change rule order.
        self.assertIn('Verified',page.status.text())


    def test_snapshot_capture_manual_and_restore_use_a_distinct_final_review(self):
        page=self.unlock()
        with patch.object(SnapshotDialog,'exec',side_effect=[QDialog.DialogCode.Rejected]):
            page.snapshots.click()
            self.wait()
        self.assertEqual(page.history.records(self.report),([],0))
        def take_or_close(dialog):
            if dialog.entries:
                dialog.reject()
            else:
                dialog._take()
            return dialog.result()
        with patch.object(SnapshotDialog,'exec',take_or_close):
            page.snapshots.click()
            self.wait()
        saved=page.history.records(self.report)[0][0]
        self.assertEqual(saved.source,'Manual')
        dialog=SnapshotDialog(page,self.report,[saved],0,7)
        self.assertFalse(dialog.next.isEnabled())
        dialog.reject()
        changed=ufw(('22/tcp','DENY IN','192.0.2.0/24'),('OpenSSH','LIMIT IN','Anywhere'),
                    ('198.51.100.8 5050/tcp','DENY OUT','Anywhere'))
        self.probe.return_value=changed
        page.refresh()
        self.wait()
        self.assertTrue(page.unlocked)
        def review(dialog):
            dialog._review()
            return dialog.result()
        def confirm(dialog):
            self.assertIn('Review restore',dialog.windowTitle())
            self.assertTrue(dialog.warnings)
            self.assertFalse(dialog.next.isEnabled())
            self.assertIn('From snapshot',[c.text() for c in dialog.cells])
            dialog.confirmation.setText('APPLY')
            dialog.next.click()
            return dialog.result()
        with patch.object(SnapshotDialog,'exec',review),patch.object(ReviewDialog,'exec',confirm):
            page.snapshots.click()
            self.wait()
        self.restore.assert_called_once()
        args=self.restore.call_args.args
        self.assertEqual(args[1:5],(saved,restore_plans(changed,saved.report),HOST,'APPLY'))
        self.assertTrue(page.unlocked)
        self.sessions.return_value.start.assert_called_once()
        self.write.assert_not_called()

    def test_verified_undo_goes_back_through_review(self):
        page=self.unlock()
        proposed=add(self.report)
        self.assertFalse(page.undo.isVisible())
        with patch.object(ReviewDialog,'exec',return_value=QDialog.DialogCode.Accepted):
            page._review(proposed)
            self.wait()
        self.probe.return_value=ufw(('22/tcp','ALLOW IN','192.0.2.0/24'),('OpenSSH','LIMIT IN','Anywhere'),
                                   ('198.51.100.8 5050/tcp','DENY OUT','Anywhere'))
        page.verify_button.click()
        self.wait()
        self.assertTrue(page.undo.isVisible())
        with patch.object(ReviewDialog,'exec',return_value=QDialog.DialogCode.Rejected) as review:
            page.undo.click()
            self.wait()
            review.assert_called_once()
        self.write.assert_called_once()
        self.assertTrue(page.unlocked)

    def test_change_logging_and_defaults_require_review(self):
        page=self.unlock()
        page.views.button(1).click()
        page.table.selectRow(0)
        self.assertTrue(page.actions[3].isEnabled())
        self.assertTrue(page.actions[4].isEnabled())
        def select(dialog):
            dialog.next.click()
            return dialog.result()
        with patch.object(PolicyEditor,'exec',select),patch.object(
                ReviewDialog,'exec',return_value=QDialog.DialogCode.Rejected) as review:
            page.actions[3].click()
            self.wait()
            page.actions[4].click()
            self.wait()
        self.assertEqual(review.call_count,2)
        self.write.assert_not_called()

    def test_rule_picker_lists_full_inventory_and_validates_custom(self):
        page=self.open()
        editor=RuleEditor(page,self.report)
        self.assertEqual(editor.adapter.currentText(),'All interfaces')
        self.assertEqual(editor.adapter.currentData(),'')
        self.assertTrue(editor.interface.isHidden())
        names=[editor.adapter.itemData(i) for i in range(editor.adapter.count())]
        self.assertEqual(names,['','enp5s0','wlan0','wg0','tun0','lo',None])
        self.assertNotIn('tun0',self.w.settings.monitored)
        self.assertIn('Intel Wi-Fi',editor.adapter.itemText(2))
        editor.direction.setCurrentIndex(editor.direction.findData('out'))
        editor.action.setCurrentIndex(editor.action.findData('deny'))
        editor.peer.setText('192.0.2.16')
        editor.peer_port.setText('443')
        editor.adapter.setCurrentIndex(-1)
        editor.prepare()
        self.assertIsNone(editor.proposal)
        editor.adapter.setCurrentText('Custom')
        self.assertFalse(editor.interface.isHidden())
        for name in ('   ','wg0;echo','bad name','x'*16):
            editor.interface.setText(name)
            editor.prepare()
            self.assertIsNone(editor.proposal)
        editor.adapter.setCurrentIndex(editor.adapter.findData('tun0'))
        self.assertTrue(editor.interface.isHidden())
        editor.prepare()
        self.assertEqual(editor.proposal.change.spec.interface,'tun0')
        self.assertEqual(editor.proposal.steps[0].arguments[2:4],('on','tun0'))
        self.write.assert_not_called()

    def test_rule_picker_preserves_missing_names_and_scopes_nftables(self):
        page=self.open()
        for name in ('enp5s0','vpn2'):
            report=ufw(('22/tcp on '+name,'ALLOW IN','192.0.2.2'))
            d=RuleEditor(page,report,original=report.rules[0])
            if name=='vpn2':
                self.assertEqual(d.adapter.currentText(),'Custom')
                self.assertEqual(d.interface.text(),name)
            else:
                self.assertEqual(d.adapter.currentData(),name)
            d.local_port.setText('123')
            d.prepare()
            self.assertEqual(d.proposal.change.spec.interface,name)
        d=RuleEditor(page,native())
        d.direction.setCurrentIndex(d.direction.findData('in'))
        d.action.setCurrentIndex(d.action.findData('allow'))
        d.peer.setText('192.0.2.2')
        d.local_port.setText('123')
        d.adapter.setCurrentText('Custom')
        d.interface.setText('vlan.44')
        d.prepare()
        self.assertIn('iifname',d.proposal.steps[0].arguments)
        self.assertIn('"vlan.44"',d.proposal.steps[0].arguments)
        d=RuleEditor(page,zones())
        d.direction.setCurrentIndex(d.direction.findData('in'))
        self.assertTrue(d.adapter.isHidden() and d.interface.isHidden())
        self.assertIn('entire selected zone',d.note.text())
        self.write.assert_not_called()

    def test_editor_does_not_broaden_zero_port_or_network(self):
        page=self.open()
        d=RuleEditor(page,self.report)
        d.direction.setCurrentIndex(d.direction.findData('out'))
        d.action.setCurrentIndex(d.action.findData('deny'))
        for host,port in [('192.0.2.1/24','53'),('','53'),('192.0.2.1','0'),('192.0.2.1','655350')]:
            d.peer_port.setText(port)
            d.peer.setText(host)
            d.prepare()
            self.assertIsNone(d.proposal)
        d.peer_port.setText('53')
        d.prepare()
        self.assertEqual(d.proposal.change.spec.port,53)
        d=RuleEditor(page,zones())
        d.direction.setCurrentIndex(d.direction.findData('out'))
        self.assertIsNone(d.scope.currentData())
        self.assertIn('Policies',d.note.text())
        d.reject()

    def test_compact_and_large_layouts_in_both_styles(self):
        page=self.unlock()
        for style in ('Trace','Legacy'):
            for theme in ('Dark','Skyline','The Developer'):
                self.w.apply_theme(theme,ui_style=style)
                for size in ((840,680),(1360,906)):
                    self.w.resize(*size)
                    for i in range(3):
                        page.views.button(i).click()
                        self.qt.processEvents()
                        self.assertGreaterEqual(page.width(),700)
                        self.assertGreaterEqual(page.stack.currentWidget().height(),80,(style,theme,size,i))
                        self.assertTrue(page.admin.isVisible())
                        self.assertLessEqual(page.admin.geometry().right(),page.width())
                        self.assertGreater(page.search.width(),90)
                        if style=='Trace' and theme=='The Developer':
                            bar=self.w.tabs.tabBar()
                            self.assertGreaterEqual(bar.tabRect(0).left(),0)
                            self.assertLessEqual(bar.tabRect(6).right(),bar.width())

    def test_two_endpoints_keep_real_values_before_direction_and_custom_picker_requires_a_socket(self):
        from linkwatch.firewall import Draft
        page = self.open()
        initial = Draft('Waterfox', '203.0.113.4', 'tcp', 52096, 443, '', '192.0.2.10')
        second = replace(initial, source='Waterfox Child', local_port=52097, peer_port=80)
        editor = RuleEditor(page, self.report, draft=initial, choices=(second, replace(initial, source='Mail')))
        editor.show()
        self.assertEqual((editor.local_port.text(), editor.peer_port.text()), ('52096', '443'))
        self.assertEqual((editor.local.text(), editor.peer.text()), ('192.0.2.10', '203.0.113.4'))
        editor.next.click()
        self.assertEqual(editor.step, 0)
        self.assertIn('outbound', editor.problem.text())
        editor.application.setCurrentText('Custom')
        editor.pattern.setText('terFOX')
        self.assertEqual(editor.connection.count(), 3)
        self.assertFalse(editor.connection.currentData())
        editor.direction.setCurrentIndex(editor.direction.findData('out'))
        editor.next.click()
        self.assertEqual(editor.step, 0)
        editor.connection.setCurrentIndex(editor.connection.findData(second))
        self.assertEqual(editor.local_port.text(), '52097')
        self.assertEqual(editor.peer_port.text(), '80')
        editor.direction.setCurrentIndex(editor.direction.findData('in'))
        editor.next.click()
        self.assertEqual(editor.step, 1)
        self.assertEqual(editor._spec('deny').source_port, 80)
        editor.back.click()
        editor.direction.setCurrentIndex(editor.direction.findData('out'))
        editor.next.click()
        self.assertEqual(editor._spec('deny').source_port, 52097)
        editor.next.click()
        self.assertEqual(editor.step, 2)
        editor.action.setCurrentIndex(editor.action.findData('deny'))
        editor.back.click()
        editor.any_local_port.setChecked(True)
        editor.next.click()
        self.assertEqual(editor.action.currentData(), 'deny')
        editor.next.click()
        self.assertEqual(editor.proposal.change.spec, Spec('out','deny',initial.peer,'tcp',80,local=initial.local))
        self.assertNotIn('Waterfox',' '.join(editor.proposal.steps[0].arguments))
        editor.deleteLater()
        self.write.assert_not_called()

    def test_firewalld_requires_explicit_port_choice_and_same_address_family(self):
        from linkwatch.firewall import Draft
        page = self.open()
        initial = Draft('Browser', '203.0.113.45', 'tcp', 52096, 443, 'out', '192.0.2.1')
        editor = RuleEditor(page, zones(view=2), draft=initial)
        editor.show()
        editor.next.click()
        editor.next.click()
        self.assertEqual(editor.step, 1)
        self.assertIn('one port', editor.problem.text())
        self.assertEqual(editor.peer_port.text(), '443')
        editor.any_local_port.setChecked(True)
        editor.family.setCurrentIndex(editor.family.findData(6))
        editor.next.click()
        self.assertEqual(editor.step, 1)
        editor.family.setCurrentIndex(editor.family.findData(4))
        editor.next.click()
        self.assertEqual(editor.step, 2)
        editor.action.setCurrentIndex(editor.action.findData('allow'))
        editor.next.click()
        spec = editor.proposal.change.spec
        self.assertEqual((spec.source_port, spec.port, spec.source), (0,443,initial.local))
        editor.deleteLater()

    def test_multi_list_review_and_back_keep_all_choices_and_enforce_staleness(self):
        from linkwatch.firewall import Draft
        from test_list_rules import group
        page = self.unlock()
        one = group('203.0.113.1', 'Primary', True)
        two = group('203.0.113.1\n203.0.113.3', 'Other')
        watch = page.watch
        from linkwatch.list_sources import CustomList
        from linkwatch.jobs import Request
        watch.selected = (one.feed.kind, two.feed.kind, 'domains')
        watch.feeds = {s.feed.kind:s.feed for s in (one, two)}
        watch.custom = {s.feed.kind:CustomList(s.feed.title, 'ips', text='203.0.113.1') for s in (one, two)}
        for key in watch.custom:
            watch.requests[key] = Request(watch)
        watch.trusted = {one.feed.kind}
        editor = RuleEditor(page, self.report, draft=Draft('Mail', '198.51.100.8', 'tcp', 52096, 443, 'out'))
        editor.show()
        editor.next.click()
        self.assertEqual(editor.step,1)
        self.assertEqual(len(editor.list_choices),2)
        editor.use_lists.click()
        self.assertFalse(editor.peer.isVisible())
        editor.next.click()
        self.assertEqual(editor.step,1)
        for check, _ in editor.list_choices.values():
            check.click()
        self.assertEqual(editor.targets, ('203.0.113.1','203.0.113.3'))
        editor.any_local_port.click()
        editor.next.click()
        editor.action.setCurrentIndex(editor.action.findData('deny'))
        editor.next.click()
        self.assertEqual(len(editor.batch.proposals), 2)
        self.assertTrue(all(p.change.spec.peer_port == 443 and not p.change.spec.local_port
                            for p in editor.batch.proposals))
        review = ReviewDialog(page,editor.proposal,HOST,editor=editor)
        self.assertIn('Review changes',review.windowTitle())
        self.assertFalse(review.next.isEnabled())
        self.assertTrue(any('Trusted' in text for text in review.warnings))
        values = [c.text() for c in review.cells]
        self.assertTrue(all(address in values for address in editor.targets))
        review.back.click()
        self.assertTrue(review.go_back)
        editor.show()
        editor.back.click()
        self.assertTrue(editor.use_lists.isChecked())
        self.assertEqual(editor.step,1)
        self.assertTrue(all(check.isChecked() for check,_ in editor.list_choices.values()))
        watch.feeds[one.feed.kind] = replace(one.feed, updated=time.time()+1)
        editor.next.click()
        self.assertIn('changed',editor.problem.text())
        with patch('linkwatch.list_rules.apply') as write:
            page._apply(editor.proposal,HOST,'APPLY',batch=editor.batch)
            self.assertIn('changed',page.status.text())
            write.assert_not_called()
        editor.reject()
        self.write.assert_not_called()

    def test_admin_is_red_off_tab_and_lock_still_ends_the_only_session(self):
        page=self.unlock()
        self.w.tabs.setCurrentWidget(self.w.events_page)
        self.qt.processEvents()
        self.assertTrue(page.admin.isVisible() and page.authorized)
        self.assertIn(self.w.colors.bad,page.admin.styleSheet())
        self.assertIn('Lock · ',page.admin.text())
        page.admin.click()
        self.qt.processEvents()
        self.assertFalse(page.authorized or page.session or page.admin.isVisible())
        self.assertNotIn(self.w.colors.bad,page.admin.styleSheet())
        self.sessions.return_value.close.assert_called_once()

    def test_outbound_draft_waits_for_firewalld_inventory_before_choosing_policies(self):
        from linkwatch.firewall import Draft
        page=self.open()
        self.probe.side_effect=[zones(),zones(view=2)]
        draft=Draft('Browser','192.0.2.1','tcp',57812,443,'out')
        self.w._firewall_draft(draft)
        self.wait()
        self.assertEqual(page.view.currentIndex(),2)
        self.assertEqual(page.report.view,2)
        self.assertFalse(page.unlocked)
        self.assertEqual(page.draft,draft)
        self.assertTrue(all(not c.args[2] for c in self.probe.call_args_list))
        page.view.setCurrentIndex(0)
        self.probe.side_effect=None
        self.wait()
        self.assertEqual(page.view.currentIndex(),0)

    def test_alert_count_and_private_notification_open_the_list(self):
        from linkwatch.firewall import Draft
        from linkwatch.threats import Alert
        page=self.open()
        self.w.settings=replace(self.w.settings,notifications=True)
        draft=Draft('Browser','192.0.2.11','tcp',45678,443,'out')
        page.watch.history.append(Alert(100.,draft,draft.peer,'IPsum','Rules unverified'))
        page.watch.changed.emit()
        self.assertEqual(self.w.tabs.tabText(6),'Firewall · 1')
        with patch.object(self.w.tray,'isVisible',return_value=True),patch.object(self.w.tray,'showMessage') as notice:
            page.watch.alert.emit()
            self.assertNotIn(draft.peer,str(notice.call_args))
            notice.assert_called_once()
        with patch.object(self.w,'show_window'):
            self.w._notice_clicked()
        self.wait()
        self.assertIs(self.w.tabs.currentWidget(),page)
        self.assertEqual(page.section,2)
        page.watch.clear()
        self.assertEqual(self.w.tabs.tabText(6),'Firewall')
