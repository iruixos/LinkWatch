"""Beta 2 arithmetic, privacy, calendar and crash-isolation checks. No network."""
from dataclasses import replace
from datetime import date, timezone
from ipaddress import ip_address
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from linkwatch import activitystore as store
from linkwatch.activity import Owner, Endpoint, Table
from linkwatch.core import Settings, Snapshot, counter_delta, rates
from linkwatch.usage import Credit, Interval, DAY, midnight, observe, period_dates, split_days
from test_activity import sample, example


def flow(n=1, *, name='Browser', identity='test-browser', pid=42, rx=8_000_000, tx=9_000_000):
    return replace(example(n), owners=(Owner(1000, pid, 77, name, identity, name),),
                   tcp_bytes=(rx, tx))


class UsageTests(unittest.TestCase):
    def test_legacy_profiles_strict_choices_and_roundtrip(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'settings.json'
            path.write_text('{}')
            old = Settings.load(path)
            self.assertEqual((old.activity_mode, old.activity_interval), ('visible', 2))
            self.assertFalse(old.save_app_usage or old.save_adapter_usage)
            for mode, interval in [('off', 1), ('visible', 2), ('background', 30)]:
                new = replace(old, activity_mode=mode, activity_interval=interval,
                              save_adapter_usage=True, save_app_usage=True)
                new.save(path)
                self.assertEqual(Settings.load(path), new)
            for key, value in [('activity_mode','tray'), ('activity_mode', None),
                               ('activity_interval', True), ('activity_interval', 0),
                               ('activity_interval',31), ('activity_interval', 3.0),
                               ('save_adapter_usage',1), ('save_app_usage','false')]:
                with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                    path.write_text(json.dumps({key:value}))
                    Settings.load(path)

    def test_raw_adapter_bytes_rate_and_rejection_are_shared(self):
        old = Snapshot('eth0','UP',counters={'rx_bytes':33,'tx_bytes':41,'carrier_changes':2},mono=10,wall=1000)
        new = replace(old,mono=12,wall=1002,counters={'rx_bytes':2000033,'tx_bytes':500041,'carrier_changes':2})
        self.assertEqual(counter_delta(old,new,2), (2_000_000,500_000))
        self.assertEqual(rates(old,new,2), (8.,2.))
        self.assertEqual(counter_delta(old,replace(new,counters=old.counters),2),(0,0))
        for changes in [dict(interface='eth1'), dict(state='DOWN'), dict(state='MISSING'), dict(wall=1004),
                        dict(mono=10), dict(wall=1008,mono=18), dict(counters={}),
                        dict(counters={**new.counters,'tx_bytes':0}),
                        dict(counters={**new.counters,'carrier_changes':3})]:
            self.assertIsNone(counter_delta(old,replace(new,**changes),2))
            self.assertIsNone(rates(old,replace(new,**changes),2))
        self.assertIsNone(counter_delta(None,new,2))

    def test_first_sample_never_backfills_and_sent_means_acknowledged(self):
        old, new = sample(flow()), sample(flow(tx=9_250_000),t=3)
        first = observe(None,old,2)
        self.assertFalse(first.intervals)
        self.assertIsNone(first.flows[0].rates(0))
        result = observe(old,new,2)
        self.assertEqual(result.flows[0].rates(result.elapsed), (0.,1.))
        self.assertEqual(result.intervals[0].credits,(Credit('test-browser','Browser',0,250000),))
        idle = observe(old,replace(old,mono=3,wall=old.wall+2,boottime=3),2)
        self.assertEqual(idle.flows[0].rates(idle.elapsed), (0.,0.))

    def test_owner_cookie_and_time_discontinuities_require_a_fresh_pair(self):
        sock = flow()
        owner, = sock.owners
        old, new = sample(sock), sample(flow(tx=9200000),t=3)
        for edits in [dict(wall=old.wall),dict(wall=new.wall+3),dict(boottime=10),
                      dict(mono=old.mono),dict(boot='new'),dict(generation=2),dict(namespace=22),
                      dict(namespace=0),dict(mono=10,boottime=10,wall=old.wall+9)]:
            self.assertFalse(observe(old,replace(new,**edits),2).intervals,edits)
        for edits in [dict(tcp_bytes=None), dict(cookie=None), dict(cookie=123),
                      dict(owners=()), dict(owner_status='Unconfirmed'), dict(owners=(owner,replace(owner,pid=681))),
                      *(dict(owners=(replace(owner,**kw),)) for kw in [
                          dict(pid=43),dict(start=78),dict(uid=2000),dict(executable='other'),
                          dict(executable='')])]:
            different = replace(sock, **edits)
            self.assertFalse(observe(old,sample(different,t=3),2).intervals)
            self.assertFalse(observe(sample(different),new,2).intervals)
        self.assertFalse(observe(old,sample(flow(rx=1,tx=9900000),t=3),2).intervals)
        self.assertFalse(observe(old,sample(sock,sock,t=3),2).intervals)
        self.assertFalse(observe(sample(sock,sock),new,2).intervals)
        self.assertFalse(observe(old,sample(replace(sock,state=10,peer=None),t=3),2).flows)

    def test_partial_families_udp_and_loopback_are_independent(self):
        udp = replace(flow(2),protocol='UDP')
        loop = replace(flow(3),peer=Endpoint(ip_address('::ffff:127.0.0.2'),9000))
        old = sample(flow(),udp,loop)
        self.assertFalse(observe(sample(udp),sample(udp,t=3),2).intervals)
        for incomplete in [[('TCP',4)], [('TCP',6)]]:
            new = sample(flow(tx=9_000_001),udp,replace(loop,tcp_bytes=(8_000_099,9_000_003)),
                         t=3,incomplete=incomplete)
            report = observe(old,new,2)
            if ('TCP',4) in incomplete:
                self.assertFalse(report.intervals)
                self.assertFalse(observe(new,sample(flow(),t=5),2).intervals)
            else:
                self.assertEqual([(b.scope,b.credits[0].rx,b.credits[0].tx) for b in report.intervals],
                                 [('apps',0,1),('loopback',99,3)])
                self.assertTrue(all(b.partial for b in report.intervals))
                self.assertIsNone(report.flows[-1].amount)
        incomplete = replace(old,tables=(Table(('TCP',4),'proc',(flow(),)),))
        self.assertFalse(observe(incomplete,sample(flow(),t=3),2).intervals)

    def test_multiple_pids_merge_same_executable_only(self):
        sockets = [flow(1),flow(2,pid=99),flow(3,pid=101,identity='different')]
        new = [replace(s,tcp_bytes=(8_000_001,9_000_002)) for s in sockets]
        result = observe(sample(*sockets),sample(*new,t=3),2)
        self.assertEqual(result.intervals[0].credits, (Credit('test-browser','Browser',2,4),
                                                      Credit('different','Browser',1,2)))
        self.assertNotIn('203.0.113.',repr(result.intervals))

    def test_calendar_edges_and_byte_conservation(self):
        self.assertEqual(period_dates('week',date(2027,1,3)), (date(2026,12,28),date(2027,1,4)))
        self.assertEqual(period_dates('month',date(2024,2,29)), (date(2024,2,1),date(2024,3,1)))
        self.assertEqual(period_dates('month',date(2026,12,31)), (date(2026,12,1),date(2027,1,1)))
        midnight_utc = midnight(date(2027,1,1),timezone.utc)
        block = Interval('apps',midnight_utc-1,midnight_utc+3,4,
                         (Credit('exe','Editor',5,10), Credit('foo','foo',2**54+3,1)))
        first,last = list(split_days(block,timezone.utc))
        self.assertEqual((first[0],last[0]),(date(2026,12,31),date(2027,1,1)))
        self.assertTrue(first[2] and last[2])
        self.assertEqual((first[1].elapsed, last[1].elapsed), (1.,3.))
        self.assertEqual(first[1].credits[0], Credit('exe','Editor',1,3))
        for a,b,orig in zip(first[1].credits,last[1].credits,block.credits):
            self.assertEqual((a.rx+b.rx,a.tx+b.tx), (orig.rx,orig.tx))
        part, = split_days(replace(block,end=midnight_utc),timezone.utc)
        self.assertFalse(part[2])

    def test_dst_days_are_based_on_midnight_in_the_aggregation_zone(self):
        try:
            zone = ZoneInfo('America/New_York')
        except ZoneInfoNotFoundError:
            self.skipTest('Host has no IANA time zone files')
        for day, hours in [(date(2026,3,8),23),(date(2026,11,1),25)]:
            start, end = midnight(day,zone), midnight(day+DAY,zone)
            self.assertEqual(end-start,hours*3600)
            block = Interval('adapter',end-2,end+2,4,(Credit('nic','',7,9),))
            (left,x,_),(right,y,_) = split_days(block,zone)
            self.assertEqual((left,right),(day,day+DAY))
            self.assertEqual((x.credits[0].rx,y.credits[0].rx),(4,3))


class LedgerTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'profile'/'activity.sqlite3'
        self.day = date(2026,12,17)
        self.q = store.Query(self.day,self.day+DAY,'private-id',True,True)
        t = midnight(self.day,timezone.utc)+43200
        self.block = Interval('apps',t,t+2,2,(Credit('private-hash','Editor',5,2),
                                             Credit('other-hash','Browser',17,99)))

    def opened(self, path=None):
        db = store.Ledger(path or self.path,today=self.day)
        self.addCleanup(db.close)
        return db

    def test_duplicate_replays_new_sessions_and_private_storage(self):
        db = self.opened()
        for seq in (1,1,2,1):
            block = replace(self.block,start=self.block.start+2*(seq-1),end=self.block.end+2*(seq-1))
            db.write('session',[(seq,block)],today=self.day,zone=timezone.utc)
        self.assertEqual(db.total(self.q,'apps'),store.Total('','',44,202,4.,False,False))
        self.assertEqual(len(db.applications(self.q)),2)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777,0o700)
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        key = db.digest('private-hash')
        self.assertNotEqual(key,self.opened(self.path.parent/'other.sqlite3').digest('private-hash'))
        db.close()
        db = self.opened()
        self.assertEqual(db.digest('private-hash'),key)
        db.write('session',[(1,self.block),(2,self.block)],today=self.day,zone=timezone.utc)
        self.assertEqual(db.total(self.q,'apps').seconds,4.)
        db.write('reboot',[(1,self.block)],today=self.day,zone=timezone.utc)
        self.assertEqual(db.total(self.q,'apps').seconds,6.)
        self.assertTrue(db.total(self.q,'apps').partial)
        self.assertNotIn(b'private-hash', self.path.read_bytes())
        self.assertIn(b'Editor',self.path.read_bytes())
        db.clear()
        self.assertIsNone(db.total(self.q,'apps'))
        self.assertFalse(db.applications(self.q))
        self.assertNotIn(b'Editor', self.path.read_bytes())

    def test_adapter_identity_loopback_and_prune(self):
        db = self.opened()
        db.write('a',[(1,replace(self.block,scope='adapter',credits=(Credit('private-id','',200,100),))),
                      (2,replace(self.block,scope='loopback'))],today=self.day,zone=timezone.utc)
        self.assertEqual(db.total(self.q,'adapter').tx,100)
        self.assertIsNone(db.total(replace(self.q,adapter='another'),'adapter'))
        self.assertNotIn(b'private-id',self.path.read_bytes())
        self.assertIsNone(db.total(self.q,'apps'))
        self.assertFalse(db.applications(self.q))
        self.assertEqual(db.total(self.q,'loopback').rx,22)
        db.prune(self.day+89*DAY)
        self.assertTrue(db.total(self.q,'loopback'))
        db.prune(self.day+90*DAY)
        self.assertIsNone(db.total(self.q,'adapter'))
        self.assertIsNone(db.total(self.q,'loopback'))

    def test_midnight_storage_records_zone_utc_and_exact_sums(self):
        db = self.opened()
        t = midnight(self.day,timezone.utc)
        db.write('a',[(1,replace(self.block,start=t-1,end=t+1))],today=self.day,zone=timezone.utc)
        q = replace(self.q,start=self.day-DAY)
        self.assertEqual((db.total(q,'apps').rx,db.total(q,'apps').tx),(22,101))
        self.assertTrue(db.total(q,'apps').estimated)
        self.assertEqual(db.total(self.q,'apps').seconds,1.)
        self.assertEqual(db.db.execute("SELECT zone,min(first),max(last) FROM daily").fetchone(),
                         ('UTC',t-1,t+1))

    def test_paging_app_limit_and_once_per_source_coverage(self):
        db = self.opened()
        many = tuple(Credit(f'app-{n}','browser',10*n,3) for n in range(110))
        with patch.object(store,'MAX_APPS',105):
            db.write('many',[(1,replace(self.block,credits=many))],today=self.day,zone=timezone.utc)
        self.assertEqual(len(db.known),105)
        total = db.total(self.q,'apps')
        self.assertTrue(total.partial)
        self.assertEqual((total.seconds,total.rx),(2.,sum(10*i for i in range(110))))
        first = db.applications(self.q)
        second = db.applications(replace(self.q,page=1))
        third = db.applications(replace(self.q,page=2))
        self.assertEqual((len(first),len(second),len(third)),(51,51,5))
        self.assertEqual((first[0].rx,second[0].rx,third[0].rx),(1040,540,40))
        self.assertEqual(len({i.key for i in first[:50]+second[:50]+third}),105)

    def test_unsupported_version_symlink_and_failed_batch(self):
        db = self.opened()
        with self.assertRaises(OverflowError):
            db.write('a',[(1,self.block),(2,replace(self.block,credits=(
                Credit('bad','huge',1<<70,1),)))],today=self.day,zone=timezone.utc)
        self.assertIsNone(db.total(self.q,'apps'))
        self.assertFalse(db.known)
        db.write('a',[(1,self.block)],today=self.day,zone=timezone.utc)
        self.assertEqual(db.total(self.q,'apps').rx,22)
        db.db.execute('PRAGMA user_version=2')
        db.close()
        with self.assertRaises(ValueError):
            self.opened()
        alias = self.path.parent/'symlink'
        alias.symlink_to(self.path)
        with self.assertRaises(OSError):
            self.opened(alias)

    def test_hourly_split_preserves_bytes_time_and_measured_zero(self):
        db = self.opened()
        q = replace(self.q, scope='apps', executable='private-hash')
        noon = self.block.start
        across = replace(self.block, start=noon-.5, end=noon+1.5)
        idle = replace(self.block, start=noon+7200, end=noon+7202,
                       credits=(Credit('private-hash','Editor',0,0),))
        db.write('s', [(1, across), (2, idle)], today=self.day, zone=timezone.utc)
        h = db.history(q)
        self.assertEqual(len(h.buckets), 24)
        self.assertEqual(h.key, db.digest('private-hash'))
        self.assertEqual((h.total.rx, h.total.tx, h.total.seconds), (5, 2, 4.))
        self.assertEqual((h.buckets[11].rx, h.buckets[11].tx, h.buckets[11].seconds), (1, 1, .5))
        self.assertTrue(h.buckets[11].estimated and h.buckets[12].estimated)
        self.assertEqual((h.buckets[12].rx, h.buckets[12].tx), (4, 1))
        self.assertIsNone(h.buckets[13])
        self.assertEqual((h.buckets[14].rx, h.buckets[14].tx), (0, 0))
        self.assertFalse(h.incomplete)
        self.assertEqual(db.history(replace(q, executable='', key=h.key, page=4)), h)
        self.assertEqual(db.history(replace(q, executable='')).total, db.total(q, 'apps'))

    def test_history_range_identity_is_independent_of_label_and_page(self):
        db = self.opened()
        items = tuple(Credit(str(i),'Waterfox',i,4) for i in range(80))
        prior = replace(self.block, start=self.block.start-172800, end=self.block.end-172800,
                        credits=(Credit('2','Waterfox',44,6),))
        db.write('s', [(1, prior), (2, replace(self.block, credits=items))],
                 today=self.day, zone=timezone.utc)
        q = replace(self.q, scope='apps', executable='2', start=self.day-2*DAY)
        h = db.history(q)
        self.assertEqual((h.total.rx, h.total.tx), (46,10))
        self.assertEqual([p.rx if p else None for p in h.buckets], [44,None,2])
        self.assertIsNone(db.history(replace(q, executable='missing')).total)
        self.assertFalse(db.history(replace(q, executable='')).incomplete)
        self.assertNotIn(h.key, {t.key for t in db.applications(self.q)})
        self.assertEqual(db.history(replace(q, start=self.day)).total.rx, 2)
        self.assertEqual(len(db.history(replace(q, start=q.end-90*DAY)).buckets), 90)
        for start in (q.end, q.end-91*DAY):
            with self.assertRaises(ValueError):
                db.history(replace(q, start=start))

    def test_upgrade_keeps_legacy_days_and_downgrade_clear_removes_hours(self):
        db = self.opened()
        db.write('before', [(1, self.block)], today=self.day, zone=timezone.utc)
        # Recreate the exact Beta 11 table set and then open it with the new reader.
        db.db.executescript('DROP TRIGGER prune_hours; DROP TABLE hourly;')
        db.close()
        db = self.opened()
        q = replace(self.q, scope='apps', executable='other-hash')
        h = db.history(q)
        self.assertTrue(h.incomplete)
        self.assertEqual((h.total.rx, h.total.tx), (17, 99))
        self.assertFalse(any(h.buckets))
        self.assertEqual(db.history(replace(q, start=q.start-DAY)).buckets[-1], h.total)
        db.write('after', [(1, self.block)], today=self.day, zone=timezone.utc)
        mixed = db.history(q)
        self.assertTrue(mixed.incomplete)
        self.assertEqual(mixed.total.rx, 34)
        self.assertEqual(mixed.buckets[12].rx, 17)
        self.assertEqual(db.db.execute('PRAGMA user_version').fetchone(), (1,))
        with db.db:
            db.db.execute('DELETE FROM daily')
        self.assertEqual(db.db.execute('SELECT count(*) FROM hourly').fetchone(), (0,))
        db.write('after', [(2, self.block)], today=self.day, zone=timezone.utc)
        self.assertFalse(db.history(q).incomplete)
        db.prune(self.day + 90*DAY)
        self.assertEqual(db.db.execute('SELECT count(*) FROM hourly').fetchone(), (0,))

    def test_hourly_dst_rollover_and_repeated_hour(self):
        try:
            zone = ZoneInfo('America/Vancouver')
        except ZoneInfoNotFoundError:
            self.skipTest('Time zone data not installed')
        db = self.opened()
        for n, (day, hours) in enumerate(((date(2024,3,10), [1,3]), (date(2024,11,3), [1]))):
            stamp = midnight(day, zone) + 7200
            block = replace(self.block, start=stamp-1, end=stamp+1)
            db.write('s', [(n+1, block)], today=day, zone=zone)
            h = db.history(replace(self.q, start=day, end=day+DAY, scope='apps'))
            self.assertEqual([i for i,v in enumerate(h.buckets) if v], hours)
            self.assertEqual(sum(v.rx for v in h.buckets if v), 22)
            self.assertFalse(h.incomplete)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'profile'/'activity.sqlite3'
        self.q = store.Query(date.today()-DAY,date.today()+DAY,'device',False,False)
        t = time.time()
        self.block = Interval('apps', t-2,t,2,(Credit('abc','UniqueTestApp',55,17),))
        self.adapter = replace(self.block,scope='adapter',credits=(Credit('device','',21,11),))
        self.start_worker()

    def start_worker(self):
        self.worker = store.UsageWorker(self.path)
        self.addCleanup(self.worker.shutdown)

    def read(self, **changes):
        q = replace(self.q,**changes)
        self.worker.request(q)
        end = time.monotonic()+3
        while time.monotonic() < end:
            report = self.worker.take()
            if report:
                self.assertEqual(report.query,q)
                return report
            time.sleep(.005)
        self.fail('Worker did not reply')

    def test_history_query_uses_right_ledger_and_clears_all_series(self):
        self.worker.submit(self.block,False)
        self.worker.submit(self.adapter,True)
        self.worker.submit(replace(self.block,scope='loopback'),True)
        live = self.read(scope='apps', executable='abc').history
        self.assertEqual(live.total.rx,55)
        self.assertFalse(self.read(scope='apps',executable='abc',save_apps=True).history.total)
        self.assertEqual(self.read(scope='adapter',save_adapter=True).history.total.tx,11)
        self.assertEqual(self.read(scope='loopback',save_apps=True).history.total.tx,17)
        self.worker.submit(self.block,True)
        saved = self.read(scope='apps',executable='abc',save_apps=True).history
        self.assertNotEqual(saved.key,live.key)
        self.assertEqual(saved.total.rx,55)
        self.assertEqual(self.read(scope='apps',key=live.key).history.total.rx,110)
        self.assertIsNone(self.read().history)
        self.worker.clear()
        self.assertIsNone(self.read(scope='apps',key=saved.key,save_apps=True).history.total)
        self.assertIsNone(self.read(scope='apps',key=live.key).history.total)

    def test_default_session_only_independent_choices_and_no_backfill(self):
        self.worker.submit(self.block,False)
        self.worker.submit(self.adapter,False)
        self.assertEqual(self.read().apps.rx,55)
        self.assertFalse(self.path.exists())
        self.worker.submit(self.adapter,True)
        self.assertEqual(self.read(save_adapter=True).adapter.rx,21)
        self.assertNotIn(b'UniqueTestApp',self.path.read_bytes())
        self.assertIsNone(self.read(save_apps=True).apps)
        self.worker.submit(self.block,True)
        self.assertEqual(self.read(save_apps=True).apps.rx,55)
        self.assertEqual(self.read().apps.rx,110)
        self.worker.shutdown()
        self.assertFalse(self.worker.is_alive())
        self.start_worker()
        self.assertFalse(self.read().apps)
        report = self.read(save_adapter=True,save_apps=True)
        self.assertEqual((report.apps.rx,report.adapter.rx),(55,21))
        self.worker.clear()
        self.assertFalse(self.read(save_apps=True).apps)

    def test_queued_clear_invalidates_inflight_work_and_latest_request_wins(self):
        release, ready = threading.Event(), threading.Event()
        record = self.worker._record
        def hold(batch):
            ready.set()
            release.wait(3)
            record(batch)
        self.addCleanup(release.set)
        with patch.object(self.worker,'_record',hold):
            self.worker.submit(self.block,True)
            self.assertTrue(ready.wait(1))
            for _ in range(100):
                self.worker.submit(self.block,True)
            self.assertLessEqual(len(self.worker._pending),store.QUEUE_SIZE)
            self.assertTrue(self.worker._lost)
            self.worker.request(self.q)
            self.worker.clear()
            self.worker.submit(self.adapter,True)
            self.worker.request(replace(self.q,page=5))
            release.set()
            report = self.read(save_apps=True,save_adapter=True)
            self.assertIsNone(report.apps)
            self.assertFalse(report.warning)
            self.assertEqual(report.adapter.rx,21)
            self.assertIsNone(self.read().apps)

    def test_lock_or_corruption_cannot_block_session_totals_or_expose_private_values(self):
        ledger = store.Ledger(self.path)
        ledger.db.execute('BEGIN EXCLUSIVE')
        try:
            start = time.monotonic()
            self.worker.submit(self.block,True)
            self.assertLess(time.monotonic()-start,.1)
            report = self.read(save_apps=True)
            self.assertIn('unavailable',report.warning)
            self.assertNotIn('UniqueTestApp',report.warning)
            self.assertEqual(self.read().apps.rx,55)
        finally:
            ledger.close()
        self.worker.shutdown()
        self.path.write_bytes(b'not a database')
        self.start_worker()
        self.worker.submit(self.block,True)
        self.assertEqual(self.read().apps.rx,55)
        self.assertIn('unavailable',self.read(save_apps=True).warning)
        self.worker.clear()
        self.assertIn('Could not clear',self.read().warning)
        self.assertEqual(self.path.read_bytes(),b'not a database')

    def test_zone_change_drops_crossing_sample_and_preserves_old_totals(self):
        with patch.object(store,'local_zone',return_value='Etc/UTC'):
            self.worker.submit(self.block,False)
            self.assertEqual(self.read().apps.rx,55)
        with patch.object(store,'local_zone',return_value='America/Toronto'):
            self.worker.submit(self.block,False)
            self.assertEqual(self.read().apps.rx,55)
            self.worker.submit(self.block,False)
            self.assertEqual(self.read().apps.rx,110)
