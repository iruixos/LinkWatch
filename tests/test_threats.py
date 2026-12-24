"""No network, journal or resolver access. All observations use documentation ranges."""
from dataclasses import replace
from ipaddress import ip_address
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from linkwatch import threats
from linkwatch.activity import Endpoint, Row
from linkwatch.core import Settings
from linkwatch.firewall import Draft, FirewallError
from test_activity import example, sample
from test_firewall import native, payload, ufw, zones

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from linkwatch import threatwatch
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication=None


def ips():
    return '\n'.join(f'203.0.113.{i}' for i in range(1, 125)).encode()


def domains():
    return ('# title\n0.0.0.0 bad.example\n*.wild.example\n' +
            '\n'.join(f'Host{i}.Example.' for i in range(1,125))).encode()


def blocked(incoming=True):
    packet=('IN=eth0 OUT= SRC=203.0.113.4 DST=192.0.2.1 PROTO=TCP SPT=55321 DPT=22' if incoming else
            'IN= OUT=eth0 SRC=192.0.2.1 DST=203.0.113.4 PROTO=UDP SPT=55321 DPT=53')
    return {'_BOOT_ID':'boot','_TRANSPORT':'kernel','MESSAGE':'[UFW BLOCK] '+packet,
            '__MONOTONIC_TIMESTAMP':int(time.monotonic()*1e6)}


class Lists(unittest.TestCase):
    def test_syntax_case_wildcards_hosts_and_domain_boundaries(self):
        for key in threats.FEEDS:
            if key.endswith('ips'):
                self.assertIn(ip_address('203.0.113.4'),threats.parse(key,ips()))
                continue
            values=threats.parse(key,domains())
            for name in ('bad.example','WWw.BAD.example.','a.wild.example','host12.example'):
                self.assertTrue(threats.listed(name,values))
            for name in ('badexample','notbad.example','bad.example.com','bad.example/path','127.0.0.1'):
                self.assertFalse(threats.listed(name,values))
        self.assertEqual(threats.domain('Bücher.example'),'xn--bcher-kva.example')
        self.assertEqual(threats.domain('a..example'),'')
        self.assertEqual(threats.canonical('::ffff:203.0.113.4'),ip_address('203.0.113.4'))

    def test_reject_short_corrupt_html_unknown_and_oversized(self):
        for kind,body in [('ips',b''),('ips',b'1.2.3.4'),('domains',b'bad.site\n'*200),
                          ('ips',b'<html>bad response</html>\n'*200),('custom',ips()),('domains',b'\xff')]:
            with self.assertRaises(FirewallError):
                threats.parse(kind,body)
        with patch.object(threats,'MAX_BYTES',20),self.assertRaises(FirewallError):
            threats.parse('ips',ips())

    def test_download_uses_fixed_https_origin_never_follows_redirects(self):
        response=Mock(status=302,length=None)
        with patch.object(threats,'HTTPSConnection') as connection:
            request=connection.return_value
            request.getresponse.return_value.__enter__.return_value=response
            with self.assertRaises(FirewallError):
                threats.download('hagezi_ips',Event())
            context = connection.call_args.kwargs['context']
            connection.assert_called_once_with('raw.githubusercontent.com',timeout=10,context=context)
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, threats.ssl.CERT_REQUIRED)
            args=request.request.call_args
            self.assertEqual(args.args,('GET','/hagezi/dns-blocklists/main/ips/tif.txt'))
            self.assertEqual(args.kwargs['headers'],{'User-Agent':'LinkWatch','Accept-Encoding':'identity'})
            request.close.assert_called_once()
            response.status=200
            response.read1.side_effect=[ips(),b'']
            self.assertEqual(threats.download('hagezi_ips',Event()),ips())
            response.read1.side_effect=[b'']
            response.length=120
            with self.assertRaises(FirewallError):
                threats.download('hagezi_ips',Event())
            response.length=threats.MAX_BYTES+1
            with self.assertRaises(FirewallError):
                threats.download('hagezi_ips',Event())

    def test_daily_cache_manual_refresh_failure_expiry_and_permissions(self):
        with TemporaryDirectory() as d:
            folder=Path(d)
            fetch=Mock(return_value=ips())
            result=threats.load('ips',Event(),directory=folder,fetch=fetch)
            path=folder/'ips.txt'
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(path.read_bytes(),ips())
            self.assertEqual(len(result.entries),124)
            threats.load('ips',Event(),directory=folder,fetch=fetch)
            self.assertEqual(fetch.call_count,1)
            threats.load('ips',Event(),True,directory=folder,fetch=fetch)
            self.assertEqual(fetch.call_count,2)
            for days in (1,7):
                stamp=time.time()-days*86400-1
                os.utime(path,(stamp,stamp))
                fetch.return_value=b'incomplete'
                feed=threats.load('ips',Event(),directory=folder,fetch=fetch)
                self.assertEqual(feed.usable(time.time()),days<7)
                self.assertIn('failed',feed.status(time.time()))
                self.assertEqual(path.read_bytes(),ips())
            self.assertEqual(fetch.call_count,4)

    def test_cancelled_list_cannot_replace_previous_data(self):
        with TemporaryDirectory() as d:
            stop=Event()
            stop.set()
            with self.assertRaises(FirewallError):
                threats.load('ips',stop,True,directory=Path(d),fetch=Mock(return_value=ips()))
            self.assertFalse(list(Path(d).iterdir()))

    def test_cache_limits_to_live_dns_answers_for_listed_names(self):
        def record(name,ip,until=150):
            return {'rrs':[{'rr':{'key':{'name':name},'address':list(ip_address(ip).packed)}}],
                    'until':until*1_000_000}
        data=[{'protocol':'dns','cache':[record('bad.example','203.0.113.4'),
               record('go.bad.example','2001:db8::4',300),record('ok.example','192.0.2.1'),
               record('bad.example','203.0.113.77',70),{'until':123,'rrs':None}]},
              {'protocol':'mdns','cache':[record('bad.example','192.0.2.2')]}]
        hits=threats.cache_matches(json.dumps(data),{'bad.example'},100)
        self.assertEqual(hits,{ip_address('203.0.113.4'):[('bad.example',150)],
                               ip_address('2001:db8::4'):[('go.bad.example',160)]})
        with self.assertRaises(FirewallError):
            threats.cache_matches('text',set(),100)


class Evidence(unittest.TestCase):
    def test_direction_ports_and_mapped_peers(self):
        outbound=threats.socket_draft(example(state=2))
        self.assertEqual(outbound,Draft('Browser','203.0.113.4','tcp',52021,443,'out','192.0.2.10'))
        self.assertEqual(threats.socket_draft(example()).direction,'')
        self.assertEqual(threats.socket_draft(example(state=3)).direction,'in')
        self.assertIsNone(threats.socket_draft(example(state=10)))
        mapped=replace(example(),peer=replace(example().peer,ip=ip_address('::ffff:203.0.113.4')))
        self.assertEqual(threats.socket_draft(mapped).peer,'203.0.113.4')

    def test_only_fresh_kernel_block_messages(self):
        for incoming in (True,False):
            record=blocked(incoming)
            hit=threats.blocked_record(record,'boot',0)
            self.assertEqual(hit.peer,'203.0.113.4')
            self.assertEqual(hit.direction,'in' if incoming else 'out')
            self.assertEqual(hit.local_port if incoming else hit.peer_port,22 if incoming else 53)
            self.assertIsNone(threats.blocked_record(record,'different',0))
            self.assertIsNone(threats.blocked_record(record,'boot',time.monotonic()+1))
        record=blocked()
        for attrs in ({'_TRANSPORT':'journal'},{'MESSAGE':record['MESSAGE'].replace('BLOCK','ALLOW')},
                      {'MESSAGE':record['MESSAGE'].replace('OUT= ','OUT=eth1 ')},{'MESSAGE':[]},
                      {'__MONOTONIC_TIMESTAMP':'x'}, {'MESSAGE':record['MESSAGE'].replace('DPT=22','DPT=0')}):
            self.assertIsNone(threats.blocked_record({**record,**attrs},'boot',0))

    def test_explicit_deny_requires_scope_and_direction(self):
        draft=threats.socket_draft(example(state=2))
        row=('203.0.113.0/24 443/tcp','DENY OUT','Anywhere')
        self.assertEqual(threats.assess(ufw(row),draft),'Likely block')
        self.assertEqual(threats.assess(ufw(row),replace(draft,direction='')),'Direction unknown')
        self.assertEqual(threats.assess(ufw(row),replace(draft,direction='in')),'No explicit block seen')
        self.assertEqual(threats.assess(ufw(row),replace(draft,peer_port=23)),'No explicit block seen')
        self.assertEqual(threats.assess(ufw(('443/tcp','ALLOW OUT','Anywhere'),row),draft),'Allow rule seen')
        self.assertNotEqual(threats.assess(ufw((row[0],row[1],'Anywhere on eth0')),draft),'Likely block')
        self.assertEqual(threats.assess(zones(view=3),draft),'Rules unverified')
        drop=native(dict(expr=[payload('ip','saddr','203.0.113.4'),{'drop':None}],handle=3))
        self.assertEqual(threats.assess(drop,replace(draft,direction='in')),'Likely block')


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class SilentCache(unittest.TestCase):
    def test_observation_never_requests_authorization_and_disallows_unscoped_helpers(self):
        command=('--no-ask-password','--no-pager','--json=short','show-cache')
        for session in (None,Mock(alive=False,domains=True),Mock(alive=True,domains=False)):
            with patch.object(threatwatch,'execute',return_value=(1,'Authorization required')) as run:
                with self.assertRaises(FirewallError):
                    threatwatch._local_cache((),session)
                run.assert_called_once_with('resolvectl',command)
                if session:
                    session.cache.assert_not_called()
                    session.start.assert_not_called()

    def test_unprivileged_first_then_same_active_session_no_prompt_or_retry(self):
        session=Mock(alive=True,domains=True)
        session.cache.return_value=(0,'[]')
        with patch.object(threatwatch,'execute',side_effect=[(0,'[]'),(1,''),(1,'')]) as run:
            self.assertEqual(threatwatch._local_cache((),session),{})
            session.cache.assert_not_called()
            self.assertEqual(threatwatch._local_cache((),session),{})
            session.cache.assert_called_once()
            session.cache.return_value=(1,'Access denied')
            with self.assertRaises(FirewallError):
                threatwatch._local_cache((),session)
            self.assertEqual(session.cache.call_count,2)
            self.assertTrue(all('--no-ask-password' in c.args[1] for c in run.call_args_list))
            session.start.assert_not_called()


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class SessionChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt=QApplication.instance() or QApplication([])

    def setUp(self):
        def load(key, cancel, force=False):
            values=threats.parse(key,ips() if key.endswith('ips') else domains())
            return threats.Feed(key,values,time.time())
        for name, replacement in [('load',Mock(side_effect=load)),('inspect',Mock(return_value=ufw())),
                                  ('_local_cache',Mock(return_value={}))]:
            mocked=patch.object(threatwatch,name,replacement)
            mocked.start()
            self.addCleanup(mocked.stop)
        self.watch=threatwatch.ThreatWatch(None)
        self.addCleanup(self.watch.stop)

    def drain(self):
        for _ in range(100):
            if not (self.watch.busy or self.watch.resolver.isActive() or self.watch.reader.isActive()):
                return
            QTest.qWait(12)
        self.fail('Outstanding synthetic reads')

    def test_off_no_probe_no_download_no_saved_alerts(self):
        self.watch.configure(Settings(threat_ips=True, activity_mode='off'))
        self.watch.observe(sample(example()))
        self.watch.check(True)
        self.watch.journal(blocked(),'boot',0)
        self.assertFalse(self.watch.history)
        self.assertFalse(self.watch.clock.isActive())
        self.watch.configure(Settings(firewall_enabled=True))
        threatwatch.inspect.assert_not_called()
        threatwatch.load.assert_not_called()
        threatwatch._local_cache.assert_not_called()

    def test_selection_daily_retry_expiry_stop_and_manual_refresh(self):
        config=Settings(firewall_enabled=True,threat_hagezi_ips=True)
        self.watch.configure(config)
        self.drain()
        self.assertEqual(self.watch.selected,('hagezi_ips',))
        self.assertEqual(threatwatch.load.call_count,1)
        self.assertEqual(threatwatch.inspect.call_args.args,('auto',))
        self.watch.check()
        self.assertEqual(threatwatch.load.call_count,1)
        self.watch.check(True)
        self.drain()
        self.assertEqual(threatwatch.load.call_count,2)
        now=time.time()
        with patch('linkwatch.threatwatch.time.time',return_value=now+86401):
            threatwatch.load.side_effect=None
            threatwatch.load.return_value=replace(self.watch.feeds['hagezi_ips'],note='Refresh failed · cached')
            self.watch.check()
            self.drain()
            self.assertAlmostEqual(self.watch.next_check['hagezi_ips'],now+86401+3600)
        self.watch.observe(sample(example()))
        self.assertEqual(len(self.watch.history),1)
        self.assertIn('HaGeZi',self.watch.history[0].source)
        self.watch.configure(replace(config,firewall_enabled=False,threat_hagezi_ips=False))
        self.assertFalse(self.watch.history or self.watch.feeds or self.watch.seen)
        self.assertFalse(self.watch.clock.isActive())

    def test_current_rows_are_independent_of_notifications_and_stop_at_expiry(self):
        watch = self.watch
        watch.configure(Settings(firewall_enabled=True,threat_ips=True))
        self.drain()
        mapped = replace(example(), peer=Endpoint(ip_address('::ffff:203.0.113.4'), 443))
        row = Row(2, mapped, 0, 1, 'SYN sent')
        watch.clear()
        self.assertFalse(watch.history)
        hits, ttl = watch.current((row,))
        self.assertGreater(ttl,0)
        self.assertEqual(hits[id(mapped)].indicator,'203.0.113.4')
        self.assertFalse(hits[id(mapped)].domain)
        self.assertIn('IPsum',hits[id(mapped)].summary)
        self.assertFalse(watch.history)
        for inactive in (replace(row, stale=True),replace(row,missing_since=1)):
            self.assertFalse(watch.current((inactive,))[0])
        watch.inventory(ufw(('203.0.113.4 443/tcp','DENY OUT','Anywhere')))
        self.assertFalse(watch.current((row,))[0])
        watch.blocked=True
        self.assertIn('Likely block',watch.current((row,))[0][id(mapped)].details)
        watch.feeds['ips']=replace(watch.feeds['ips'], updated=time.time()-threats.EXPIRES)
        self.assertFalse(watch.current((row,))[0])
        threatwatch._local_cache.assert_not_called()
        threatwatch.load.assert_called_once()

    def test_current_domain_evidence_tracks_cache_manual_and_session_boundaries(self):
        watch=self.watch
        watch.configure(Settings(firewall_enabled=True,threat_hagezi_domains=True))
        self.drain()
        sock=example()
        rows=(Row(1,sock,0,1),)
        session=Mock()
        watch.set_session(session)
        watch.names[sock.peer.ip]=[('listed.bad.example',threatwatch._boot_time()+10)]
        hits,ttl=watch.current(rows)
        self.assertIn('DNS cache',hits[id(sock)].details)
        self.assertIn('does not prove',hits[id(sock)].details)
        self.assertLessEqual(ttl,10)
        watch.set_session(None)
        self.assertFalse(watch.current(rows)[0])
        watch.reverse(str(sock.peer.ip),'a.bad.example')
        hits,ttl=watch.current(rows)
        self.assertTrue(hits[id(sock)].domain)
        self.assertIn('Manual lookup',hits[id(sock)].summary)
        self.assertLessEqual(ttl,180)
        with patch.object(threatwatch,'_boot_time',return_value=threatwatch._boot_time()+181):
            self.assertFalse(watch.current(rows)[0])
        watch.feeds['ips']=threats.Feed('ips',frozenset({sock.peer.ip}),time.time())
        watch.selected=('ips','hagezi_domains')
        self.assertIn('IP and domain',watch.current(rows)[0][id(sock)].summary)
        watch.reverse(str(sock.peer.ip),'unlisted.example')
        self.assertFalse(watch.current(rows)[0][id(sock)].domain)
        watch.mode='off'
        self.assertFalse(watch.current(rows)[0])
        session.cache.assert_not_called()
        threatwatch._local_cache.assert_not_called()

    def test_listeners_require_unique_compatible_bind_and_peer_evidence(self):
        watch=self.watch
        watch.configure(Settings(firewall_enabled=True,threat_hagezi_ips=True))
        self.drain()
        connection=example()
        listener=replace(example(2,10),local=Endpoint(ip_address('0.0.0.0'),52021),peer=None)
        def flagged(client=connection, server=listener, evidence='',extra=()):
            rows=(Row(0,client,0,1,evidence),Row(1,server,0,1),*extra)
            hits,_=watch.current(rows)
            if id(server) in hits:
                self.assertTrue(hits[id(server)].related)
                self.assertIn('Related peer',hits[id(server)].summary)
                return True
            return False
        self.assertTrue(flagged())
        self.assertTrue(flagged(evidence='SYN received',client=replace(connection,owners=())))
        self.assertTrue(flagged(client=replace(connection,protocol='UDP'),
                                server=replace(listener,protocol='UDP',state=7)))
        self.assertFalse(flagged(evidence='SYN sent'))
        self.assertFalse(flagged(client=replace(connection,owners=())))
        self.assertFalse(flagged(client=replace(connection,uid=999)))
        self.assertFalse(flagged(client=replace(connection,protocol='UDP')))
        self.assertFalse(flagged(client=replace(connection,owners=(replace(connection.owners[0],start=101),))))
        self.assertFalse(flagged(server=replace(listener,local=connection.peer)))
        self.assertFalse(flagged(server=replace(listener,local=Endpoint(ip_address('192.0.2.11'),52021))))
        self.assertFalse(flagged(server=replace(listener,local=Endpoint(ip_address('::'),52021))))
        self.assertFalse(flagged(server=replace(listener,interface='tun0')))
        self.assertFalse(flagged(extra=(Row(3,replace(listener,cookie=8),0,1),)))
        self.assertFalse(flagged(extra=(Row(3,replace(listener,local=connection.local,cookie=8),0,1),)))
        self.assertFalse(watch.current((Row(0,listener,0,1),))[0])
        self.assertFalse(watch.current((Row(0,connection,0,1,stale=True),Row(1,listener,0,1)))[0])

    def test_live_start_hashless_unknowns_and_blocked_choice(self):
        signal=Mock()
        self.watch.alert.connect(signal)
        config=Settings(firewall_enabled=True,threat_ips=True)
        self.watch.configure(config)
        self.drain()
        rules=ufw(('203.0.113.4 443/tcp','DENY OUT','Anywhere'))
        self.watch.inventory(rules)
        self.watch.observe(sample(example(state=2)))
        self.watch.observe(sample(example(state=1)))
        self.watch.journal(blocked(),'boot',0)
        self.assertFalse(self.watch.history)
        self.watch.configure(replace(config,threat_blocked=True))
        self.drain()
        self.watch.inventory(rules)
        self.watch.observe(sample(example(state=2)))
        self.watch.observe(sample(example(state=1)))
        self.assertEqual(len(self.watch.history),1)
        self.assertEqual(self.watch.history[0].assessment,'Likely block')
        self.watch.journal(blocked(),'boot',0)
        self.assertEqual(len(self.watch.history),2)
        self.assertEqual(self.watch.history[0].assessment,'Logged block')
        signal.assert_called_once()
        self.watch.clear()
        self.watch.observe(sample(example(cookie=None)))
        self.assertEqual(self.watch.history[0].assessment,'Direction unknown')

    def test_manual_and_local_cache_match_without_automatic_dns(self):
        self.watch.configure(Settings(firewall_enabled=True,threat_hagezi_domains=True))
        self.drain()
        self.watch.reverse('203.0.113.4','a.bad.example')
        self.watch.observe(sample(example()))
        self.drain()
        self.assertIn('Manual lookup',self.watch.history[0].source)
        self.watch.clear()
        self.watch.reverse_names.clear()
        self.watch.names[ip_address('203.0.113.4')]=[('bad.example',threatwatch._boot_time()+30)]
        self.watch.observe(sample(example()))
        self.assertIn('DNS cache',self.watch.history[0].source)
        self.watch.clear()
        self.watch.names[ip_address('203.0.113.4')]=[('bad.example',0)]
        self.watch.observe(sample(example()))
        self.assertFalse(self.watch.history)
        threatwatch._local_cache.assert_called_once()

    def test_list_refresh_and_lock_cannot_reopen_or_keep_a_protected_lookup(self):
        watch=self.watch
        watch.configure(Settings(firewall_enabled=True,threat_domains=True,activity_mode='background'))
        self.drain()
        session=Mock(alive=True,domains=True)
        watch.set_session(session)
        names={ip_address('203.0.113.4'):[('bad.example',threatwatch._boot_time()+30)]}
        threatwatch._local_cache.side_effect=lambda *_: names.copy()
        for _ in range(2):
            watch.check(True)
            self.drain()
            watch.observe(sample(example()))
            self.drain()
            self.assertEqual(watch.names,names)
            self.assertIs(threatwatch._local_cache.call_args.args[1],session)
        self.assertEqual(threatwatch._local_cache.call_count,2)
        watch.next_lookup=0
        watch.observe(sample(example()))
        watch.set_session(None)
        self.drain()
        self.assertFalse(watch.names or watch.cache_status)
        threatwatch._local_cache.side_effect=FirewallError('Unavailable')
        watch.observe(sample(example()))
        self.drain()
        self.assertIsNone(threatwatch._local_cache.call_args.args[1])
        self.assertIn('DNS cache unavailable', watch.cache_status)
        self.assertFalse(watch.names)
        session.start.assert_not_called()

    def test_latest_observations_only_and_rate_limited(self):
        config=Settings(firewall_enabled=True,threat_ips=True,threat_hagezi_ips=True)
        self.watch.configure(config)
        self.drain()
        notices=Mock()
        self.watch.alert.connect(notices)
        sock=example()
        sockets=[replace(sock,cookie=i,peer=replace(sock.peer,ip=ip_address(f'203.0.113.{i}')))
                 for i in range(1,125)]
        self.watch.observe(sample(*sockets))
        self.assertEqual(len(self.watch.history),100)
        self.assertIn('HaGeZi',self.watch.history[0].source)
        self.assertIn('IPsum',self.watch.history[0].source)
        self.watch.observe(sample(*sockets))
        notices.assert_called_once()
        self.watch.clear()
        self.assertFalse(self.watch.history)
        self.watch.configure(replace(config,activity_mode='off'))
        self.watch.observe(sample(*sockets))
        self.assertFalse(self.watch.history)

    def test_disabling_during_a_request_drops_the_result(self):
        stop=Event()
        def fetch(kind,cancel,force):
            stop.wait(1)
            return threats.Feed(kind,threats.parse('ips',ips()),time.time())
        threatwatch.load.side_effect=fetch
        self.watch.configure(Settings(firewall_enabled=True,threat_ips=True))
        self.watch.configure(Settings())
        stop.set()
        QTest.qWait(160)
        self.assertFalse(self.watch.history or self.watch.feeds)
