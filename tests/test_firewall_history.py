"""Synthetic local histories only. Inject the OS reader and writer for all changes."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from linkwatch import firewall_access as access
from linkwatch.firewall import Change, FirewallError, plan, verify
from linkwatch.firewall_history import History, MAX_COUNT, restore_plans
from test_firewall import HOST, native, payload, ufw, zones

FIRST=('22/tcp','ALLOW IN','192.0.2.44')
NEXT=('443/tcp','ALLOW IN','192.0.2.50')
LAST=('123/udp','DENY IN','203.0.113.2')


class Snapshots(unittest.TestCase):
    def setUp(self):
        profile=TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        self.folder=Path(profile.name)/'snapshots'
        self.history=History(self.folder)
        self.base=ufw(FIRST,NEXT)

    def test_private_data_roundtrip_and_current_view_filter(self):
        name=self.history.save(self.base,'Manual')
        self.assertEqual(self.folder.stat().st_mode & 0o777,0o700)
        path=self.folder/name
        self.assertEqual(path.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.base,self.history.read(name).report)
        self.history.save(zones(),'Before policy')
        self.history.save(zones(view=1),'Manual')
        self.assertEqual(len(self.history.records(self.base)[0]),1)
        self.assertEqual(len(self.history.records(zones(view=1))[0]),1)
        self.assertEqual(self.history.records(zones(view=2)),([],0))
        self.history.remove(name)
        self.assertEqual(self.history.records(self.base),([],0))
        self.assertNotIn('arguments',next(self.folder.iterdir()).read_text())

    def test_session_only_and_retention_pruning(self):
        old=self.history.save(self.base,'Manual')
        with patch('linkwatch.firewall_history.time.time',return_value=time.time()+86400*8):
            self.assertEqual(self.history.records(self.base),([],0))
        self.assertFalse((self.folder/old).exists())
        self.history.save(self.base,'Manual')
        self.history.days=0
        self.history.prune()
        self.assertFalse(list(self.folder.iterdir()))
        name=self.history.save(self.base,'Manual')
        self.assertEqual(self.history.read(name).report,self.base)
        self.assertFalse(list(self.folder.iterdir()))
        self.assertEqual(History(self.folder,0).records(self.base),([],0))

    def test_bound_count_and_do_not_prune_unrelated_files(self):
        first=self.history.save(self.base,'Manual')
        note=self.folder/'readme'
        note.write_text('keep')
        for _ in range(MAX_COUNT):
            self.history.save(self.base,'Manual')
        self.assertFalse((self.folder/first).exists())
        self.assertEqual(len(self.history.records(self.base)[0]),MAX_COUNT)
        self.assertEqual(note.read_text(),'keep')

    def test_foreign_insecure_invalid_and_linked_data_rejected(self):
        name=self.history.save(self.base,'Manual')
        path=self.folder/name
        with patch('linkwatch.firewall_history._machine',return_value='another computer'):
            self.assertEqual(self.history.records(self.base),([],1))
        path.chmod(0o644)
        with self.assertRaises(FirewallError):
            self.history.read(name)
        path.chmod(0o600)
        doc=json.loads(path.read_text())
        doc['report']['rules'][0]['spec']['peer']='not an IP'
        path.write_text(json.dumps(doc))
        with self.assertRaises(FirewallError):
            self.history.read(name)
        path.unlink()
        path.symlink_to(self.folder.parent/'unrelated')
        with self.assertRaises(FirewallError):
            self.history.remove(name)
        self.assertTrue(path.is_symlink())
        with self.assertRaises(FirewallError):
            self.history.read('../unsafe')
        self.folder.chmod(0o755)
        with self.assertRaises(FirewallError):
            self.history.save(self.base,'Manual')

    def test_restore_is_conservative_about_scope_unrepresented_rules_and_order(self):
        self.assertEqual(restore_plans(self.base,self.base),())
        before=ufw(FIRST,LAST)
        for after in (zones(),ufw(LAST,FIRST),ufw(('ssh','LIMIT IN','Anywhere')),
                      replace(before,status='inactive')):
            with self.subTest(after=after.title),self.assertRaises(FirewallError):
                restore_plans(before,after)
        with self.assertRaises(FirewallError):
            restore_plans(zones(),zones(view=1))

    def test_plans_only_missing_supported_fields_in_safe_order(self):
        current=ufw(NEXT,LAST)
        target=ufw(FIRST,('443/tcp','DENY IN','192.0.2.50'))
        target=replace(target,logging='medium')
        commands=restore_plans(current,target)
        self.assertEqual([c.change.operation for c in commands],['Add','Edit','Delete','Logging'])
        self.assertEqual(commands[0].steps[0].arguments[0],'prepend')
        self.assertEqual(commands[1].change.original,current.rules[0])
        self.assertEqual(commands[-1].steps[0].arguments,('logging','medium'))
        self.assertFalse(any('flush' in step.arguments for p in commands for step in p.steps))

    def test_saved_handles_are_not_used_on_native_restore(self):
        criteria=[payload('ip','saddr','192.0.2.13')]
        before=native(dict(handle=100,expr=[*criteria,{'accept':None}]))
        target=native(dict(handle=11,expr=[*criteria,{'drop':None}]))
        changes=restore_plans(before,target)
        self.assertEqual(len(changes),1)
        self.assertIn('100',changes[0].steps[0].arguments)
        self.assertNotIn('11',changes[0].steps[0].arguments)
        self.assertFalse(restore_plans(target,native(dict(handle=81,expr=[*criteria,{'drop':None}]))))

    def test_preserve_simple_ports_firewalld_views_and_opaque_services(self):
        current=zones(view=1,ports='443/tcp')
        target=zones(view=1,ports='443/tcp 445/tcp')
        p,=restore_plans(current,target)
        self.assertEqual(p.steps[0].arguments,('--permanent','--zone=public','--add-port=445/tcp'))
        self.assertEqual(verify(p,target).change.operation,'Delete')
        with self.assertRaises(FirewallError):
            restore_plans(current,replace(target,rules=target.rules[1:]))

    def test_undo_never_moves_delete_past_another_rule(self):
        c=Change('Delete',self.base.rules[0].scope,original=self.base.rules[0])
        self.assertIsNone(verify(plan(self.base,c),ufw(NEXT)))
        with self.assertRaises(FirewallError):
            verify(plan(self.base,c),ufw(NEXT,LAST))

    def attempt(self, states, run, *, confirm='APPLY', host=HOST, remove=False):
        record=self.history.read(self.history.save(self.base,'Manual'))
        if remove:
            self.history.remove(record.name)
        proposals=restore_plans(ufw(),record.report)
        with patch.object(access,'inspect',side_effect=states), patch.object(access,'surroundings',return_value=host):
            return access.restore(self.history,record,proposals,HOST,confirm,access.session_time()+200,Event(),run=run)

    def test_restore_requires_unchanged_snapshot_review_live_rules_and_routes(self):
        for states,extra in (([ufw()],dict(confirm='')),([ufw()],dict(remove=True)),
                             ([ufw(FIRST)],{}),([ufw()],dict(host=replace(HOST,dns=())))):
            run=Mock()
            with self.assertRaises(FirewallError):
                self.attempt(states,run,**extra)
            run.assert_not_called()

    def test_interrupted_restore_stops_after_last_verified_step(self):
        run=Mock(side_effect=[(0,'ok'),FirewallError('Cancelled')])
        with self.assertRaisesRegex(FirewallError,'Verified 1 of 2'):
            self.attempt([ufw(),ufw(FIRST)],run)
        self.assertEqual(run.call_count,2)
        records=self.history.records(self.base)[0]
        self.assertEqual(records[0].source,'Before restore')
        self.assertEqual(records[0].report,ufw())
        run=Mock(return_value=(0,'ok'))
        with self.assertRaisesRegex(FirewallError,'Verified 0 of 2'):
            self.attempt([ufw(),ufw(LAST)],run)
        self.assertEqual(run.call_count,1)

    def test_success_verifies_all_changes_and_keeps_recovery(self):
        run=Mock(return_value=(0,'ok'))
        result=self.attempt([ufw(),ufw(FIRST),self.base],run)
        self.assertIn('Restore verified',result)
        self.assertEqual(run.call_count,2)
        self.assertEqual(len(self.history.records(self.base)[0]),2)

    def test_middle_ufw_insert_resolves_the_live_number_and_checks_the_result(self):
        cross=('192.0.2.1 53/udp','DENY OUT','Anywhere')
        before=ufw(FIRST,LAST,cross)
        after=ufw(FIRST,NEXT,LAST,cross)
        p,=restore_plans(before,after)
        self.assertEqual(p.change.anchor,before.rules[1])
        text=('Status: active\n[ 1] 192.0.2.1 53/udp  DENY OUT  Anywhere   (out)\n'
              '[ 2] 22/tcp   ALLOW IN    192.0.2.44\n[ 3] 123/udp DENY IN 203.0.113.2')
        submit=Mock(side_effect=[(0,text),(0,'Rule inserted')])
        access._submit(p,access.session_time()+200,Event(),submit)
        self.assertEqual(submit.call_args_list[0].args,('ufw',('status','numbered'),True))
        self.assertEqual(submit.call_args_list[1].args[1][:2],('insert','3'))
        self.assertEqual(verify(p,after).change.operation,'Delete')
        with self.assertRaises(FirewallError):
            verify(p,ufw(FIRST,LAST,NEXT,cross))
        for bad in (text.replace(' 2]',' 5]'), text.replace('192.0.2.44','192.0.2.45'),
                    text.replace('203.0.113.2','203.0.113.3'),text.partition('[ 3]')[0]):
            run=Mock(return_value=(0,bad))
            with self.assertRaises(FirewallError):
                access._submit(p,access.session_time()+200,Event(),run)
            self.assertEqual(run.call_count,1)

    def test_nft_mid_chain_restore_and_undo_both_use_current_handle(self):
        def item(port,handle):
            return dict(handle=handle,expr=[payload('tcp','dport',port),{'accept':None}])
        before=native(item(22,7),item(443,15))
        after=native(item(22,7),item(80,18),item(443,15))
        historical=native(item(22,1),item(80,2),item(443,3))
        p,=restore_plans(before,historical)
        self.assertEqual(p.steps[0].arguments[:7],('insert','rule','inet','filter','input','position','15'))
        inverse=verify(p,after)
        self.assertEqual(verify(inverse,before),p)
        for anchor in (historical.rules[-1],replace(before.rules[1],handle=0)):
            with self.assertRaises(FirewallError):
                plan(before,replace(p.change,anchor=anchor))
        with self.assertRaises(FirewallError):
            verify(p,native(item(22,7),item(443,15),item(80,18)))
