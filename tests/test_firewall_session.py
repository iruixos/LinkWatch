"""Exercise the actual session framing against an in-process, unprivileged fixture."""
from contextlib import ExitStack
from dataclasses import replace
import fcntl
from io import BytesIO
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from linkwatch import firewall_access as access, firewall_helper as helper, firewall_session as client
from linkwatch.firewall import Change, FirewallError, Host, Spec, plan
from test_firewall import HOST, add, ufw

STATUS = ('Status: active\nLogging: on (low)\nDefault: deny (incoming), allow (outgoing), deny (routed)\n'
          'New profiles: skip\n\nTo                         Action      From\n'
          '--                         ------      ----\n')


class HelperProcess:
    """Substitute only the process launch and the native command runner."""

    def __init__(self, peer, manager, domains, minutes, execute):
        self.error = None

        def worker(channel):
            with channel:
                try:
                    helper.serve(channel, manager, domains, minutes, execute=execute)
                except (OSError, EOFError, FirewallError):
                    pass
                except BaseException as exc:
                    self.error = exc
        self.thread = threading.Thread(target=worker, args=(peer.dup(),), daemon=True)
        self.thread.start()

    def poll(self):
        return None if self.thread.is_alive() else 0

    def wait(self, timeout=2):
        self.thread.join(timeout)
        if self.thread.is_alive():
            raise subprocess.TimeoutExpired('fixture', timeout)
        if self.error:
            raise self.error
        return 0


class Session(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.calls = []
        self.status = STATUS

        def run(name, args, elevated=False, **kwargs):
            self.calls.append((name,args,elevated))
            if name == 'systemctl':
                return 0,'active'
            if name == 'ufw':
                return (0,self.status) if args == ('status','verbose') else (0,'Rule added')
            if name == 'resolvectl' and args == access.CACHE_READ:
                return 0,'[]'
            raise AssertionError('Unexpected command')

        def launch(peer, manager, domains, minutes):
            child = HelperProcess(peer, manager, domains, minutes, run)
            self.addCleanup(child.wait)
            return child

        self.launch = self.stack.enter_context(patch.object(client,'_launch',side_effect=launch))
        self.stack.enter_context(patch.object(access,'installed',side_effect=lambda name: name if name=='ufw' else None))
        self.stack.enter_context(patch.object(access,'execute',side_effect=run))
        self.stack.enter_context(patch.object(access,'_ufw_config',return_value='enabled'))
        self.stack.enter_context(patch.object(access,'surroundings',return_value=HOST))

    def start(self, domains=True, minutes=5):
        session=client.AdminSession('ufw', domains, minutes)
        session.start()
        self.addCleanup(session.close)
        return session

    def test_one_approval_for_inventory_dns_commit_and_verification(self):
        session=self.start()
        deadline=session.expires
        self.assertTrue(session.alive)
        self.assertLessEqual(deadline,access.session_time()+300)
        self.assertGreater(deadline,access.session_time()+295)
        report=access.inspect('ufw',admin=True,run=session.read)
        self.assertEqual(report,ufw())
        self.assertEqual(session.cache(),(0,'[]'))
        proposal=add(report)
        access.commit(proposal,HOST,'APPLY',deadline,threading.Event(),session=session)
        self.assertIn(('ufw',proposal.steps[0].arguments,False),self.calls)
        self.assertEqual(access.inspect('ufw',admin=True,run=session.read),report)
        self.assertEqual(session.cache(),(0,'[]'))
        self.assertEqual(deadline,session.expires)
        self.assertFalse(any(elevated for _,_,elevated in self.calls))
        self.assertEqual(self.launch.call_count,1)
        session.close()
        session.close()
        self.assertFalse(session.alive)
        self.assertEqual(session.child.wait(),0)
        for operation in (session.start,session.cache,lambda:session.apply(proposal,'APPLY')):
            with self.assertRaises(FirewallError):
                operation()
        self.launch.assert_called_once()

    def test_read_and_change_requests_cannot_supply_a_command_or_other_manager(self):
        session=self.start(False)
        for name,args in (('ufw',('disable',)), ('ufw',('status','numbered')),
                          ('nft',access._reading('nftables',0)), ('python3',('-c','pass'))):
            with self.assertRaises(FirewallError):
                session.read(name,args,True)
        with self.assertRaises(FirewallError):
            session.cache()
        for request in ({'action':'dns'}, {'action':'read','view':False}, {'action':'read','view':1},
                        {'action':'read','view':0,'extra':'anything'}, {'action':'enable','view':0}):
            with self.assertRaises(FirewallError):
                session._request(request)
        self.assertFalse(self.calls)
        self.assertEqual(session.read('ufw',('status','verbose')),(0,STATUS))
        self.assertTrue(session.alive)
        self.launch.assert_called_once()

    def test_modified_or_stale_plan_risky_confirmation_and_expiry(self):
        session=self.start()
        proposal=add(ufw())
        encoded=helper.encode_change(proposal,'APPLY')
        self.assertEqual(helper.decode_change(ufw(),encoded),proposal)
        for extra in ({'before':'q'}, {'scope':-1}, {'scope':False}, {'confirmed':'yes'},
                      {'command':[]}, {'operation':'Reset'}, {'prepend':1},
                      {'spec':dict(encoded['spec'],port=True)}, {'spec':dict(encoded['spec'],interface='with space')}):
            with self.assertRaises(FirewallError):
                session._request({**encoded,**extra})
        risky=add(ufw(),Spec('out','deny','0.0.0.0/0'))
        with self.assertRaisesRegex(FirewallError,'confirm'):
            session.apply(risky,'')
        self.status=STATUS.replace('on (low)','on (high)')
        with self.assertRaisesRegex(FirewallError,'changed outside'):
            session.apply(proposal,'APPLY')
        self.assertTrue(all(name!='ufw' or args==('status','verbose') for name,args,_ in self.calls))
        with patch.object(client,'session_time',return_value=session.expires):
            self.assertFalse(session.alive)
            with self.assertRaises(FirewallError):
                session.cache()
        self.launch.assert_called_once()

    def test_limit_is_set_once_at_launch_and_both_sides_validate_it(self):
        for minutes in (1,5,10,15,30):
            with self.subTest(minutes=minutes):
                session=self.start(minutes=minutes)
                self.assertEqual(self.launch.call_args.args[-1],minutes)
                limit=session.expires-access.session_time()
                self.assertTrue(minutes*60-3 < limit <= minutes*60)
                deadline=session.expires
                for request in ({'action':'extend','minutes':30},{'action':'dns','minutes':30}):
                    with self.assertRaises(FirewallError):
                        session._request(request)
                self.assertEqual(session.cache(),(0,'[]'))
                self.assertEqual(session.expires,deadline)
                session.close()
        for invalid in (0, -1, 2, '5', 5., True, False, None, 31, 3600, [], {}):
            with self.subTest(invalid=invalid):
                with self.assertRaises(FirewallError):
                    client.AdminSession('ufw',False,invalid)
                with self.assertRaises(FirewallError):
                    helper.serve(None,'ufw',False,invalid)
        self.assertEqual(self.launch.call_count,5)

    def test_client_rejects_a_helper_grant_longer_than_requested(self):
        session=client.AdminSession('ufw',False,1)
        with patch.object(session,'_receive',return_value=(0,str(access.session_time()+300))):
            with self.assertRaises(FirewallError):
                session.start()
        self.assertTrue(session.closed.is_set())
        self.assertFalse(session.alive)

    def test_end_on_disconnect_cancel_or_incomplete_frame(self):
        session=self.start()
        session.channel.shutdown(socket.SHUT_RDWR)
        self.assertEqual(session.child.wait(),0)
        self.assertFalse(session.alive)
        with self.assertRaises(FirewallError):
            session.cache()
        session=self.start()
        session.channel.sendall(struct.pack('!I',helper.REQUEST_LIMIT+1))
        self.assertEqual(session.child.wait(),0)
        self.assertFalse(session.alive)
        session=self.start()
        session.channel.sendall(struct.pack('!I',150)+b'{}')
        session.close()
        self.assertEqual(session.child.wait(),0)
        self.assertFalse(self.calls)

    def test_short_helper_deadline_is_independent_of_client_and_requests(self):
        with patch.object(access,'admin_seconds',return_value=.25):
            session=self.start()
            session.expires+=100
            self.assertEqual(session.cache(),(0,'[]'))
            session.child.wait()
            self.assertFalse(session.alive)
            with self.assertRaises(FirewallError):
                session.cache()
        self.launch.assert_called_once()

    def test_denial_and_late_approval_are_not_retried(self):
        self.launch.side_effect=None
        self.launch.return_value=Mock(**{'poll.return_value':126, 'wait.return_value':126})
        session=client.AdminSession('ufw',False)
        with self.assertRaisesRegex(FirewallError,'cancelled'):
            session.start()
        self.assertTrue(session.closed.is_set())
        self.assertFalse(session.alive)
        with self.assertRaises(FirewallError):
            session.start()
        self.launch.assert_called_once()
        session=client.AdminSession('ufw',False)
        def cancelled(peer,*args):
            session.close()
            return Mock(**{'poll.return_value':0, 'wait.return_value':0})
        self.launch.side_effect=cancelled
        with self.assertRaises(FirewallError):
            session.start()
        self.assertFalse(session.alive)
        self.assertEqual(session.channel.fileno(),-1)
        self.assertFalse(self.calls)

    def test_cancel_between_edit_steps_does_not_issue_second_write(self):
        report=ufw(('22/tcp','ALLOW IN','192.0.2.4'))
        rule=report.rules[0]
        proposal=plan(report,Change('Edit',rule.scope,replace(rule.spec,port=2022),rule))
        self.assertEqual(len(proposal.steps),2)
        left,right=socket.socketpair()
        with left,right:
            peer=helper._Peer(left)
            def apply(*args):
                right.close()
                return 0,'Rule added'
            run=Mock(side_effect=apply)
            with self.assertRaisesRegex(FirewallError,'removal was not confirmed'):
                access._submit(proposal,access.session_time()+300,peer,run)
            run.assert_called_once()


class HelperContents(unittest.TestCase):
    def test_helper_source_is_pinned_and_minimal(self):
        modules=client.helper_code()
        self.assertEqual(len(modules),5)
        self.assertNotIn(b'PySide6',b''.join(modules))
        with patch.object(Path,'read_bytes',return_value=b'changed'):
            with self.assertRaisesRegex(FirewallError,'match this build'):
                client.helper_code()

    @unittest.skipUnless(hasattr(os,'memfd_create'),'Requires Linux memfd')
    def test_sealed_code_and_isolated_interpreter(self):
        with client._sealed() as file:
            self.assertEqual(fcntl.fcntl(file,fcntl.F_GET_SEALS)&helper.SEALS,helper.SEALS)
            with self.assertRaises(OSError):
                os.write(file.fileno(),b'x')
            with ZipFile(file) as archive:
                self.assertEqual(set(archive.namelist()),{'__main__.py','linkwatch/__init__.py',
                                 *('linkwatch/'+f for f in client.HELPER_FILES)})
        with patch.object(client,'installed',side_effect=lambda key:'/usr/bin/'+key), \
                patch.object(client.subprocess,'Popen') as popen:
            client._launch(1,'ufw',False,15)
            self.assertEqual(popen.call_args.args[0],
                ['/usr/bin/pkexec','--disable-internal-agent','/usr/bin/python3','-I','-S','-B',
                 '/proc/self/fd/0','LinkWatch-Firewall','ufw','rules','15'])
            self.assertNotIn('LD_LIBRARY_PATH',popen.call_args.kwargs['env'])
            self.assertEqual(popen.call_args.kwargs['cwd'],'/')
            self.assertTrue(popen.call_args.kwargs['close_fds'])

    def test_separate_verification_cannot_request_an_elevated_write_or_cache(self):
        with patch.object(access,'installed',return_value='/usr/bin/tool'),patch.object(access,'run_system') as run:
            for name,args in (('ufw',('reset',)), ('nft',('flush','ruleset')),
                              ('resolvectl',access.CACHE_READ),('firewall-cmd',('--reload',))):
                with self.assertRaises(FirewallError):
                    access.execute(name,args,True)
            run.assert_not_called()
