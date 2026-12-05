from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from linkwatch.core import Settings, Store, Snapshot, Event, journal_event, sampled_uptime, related_events
from linkwatch.hardware import Hardware, parse_stats, parse_info, parse_module, collect, hardware_changes, module_alarms
from test_core import record, event, IFACE, PCI, BOOT

class V11(unittest.TestCase):
    def test_firewall_and_custom_filter(self):
        msg='[UFW BLOCK] IN=enp6s0 OUT= SRC=192.0.2.1'
        r=record(msg,100,1)
        self.assertIsNone(journal_event(r,IFACE,PCI,BOOT))
        e=journal_event(r,IFACE,PCI,BOOT,replace(Settings(),exclude_firewall=False))
        self.assertEqual(e.kind,'kernel_info')
        prefs=replace(Settings(),journal_exclusions=('example', 'NIC Link'))
        self.assertIsNone(journal_event(record(f'{IFACE}: example info',100,2),IFACE,PCI,BOOT,prefs))
        self.assertEqual(journal_event(record(f'ixgbe {PCI} {IFACE}: NIC Link is Down',100,3),IFACE,PCI,BOOT,prefs).kind,'link_down')
        with tempfile.TemporaryDirectory() as td:
            store=Store(Path(td)/'db'); store.add(e); store.add(event('link_down',100,3))
            self.assertEqual(len(store.query(IFACE,settings=prefs)),1)
            self.assertEqual(len(store.query(IFACE)),2)
            store.close()
    def test_old_config_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'settings.json';p.write_text('{"interface":"enp6s0","theme":"Coral"}')
            s=Settings.load(p);self.assertTrue(s.exclude_firewall);self.assertEqual((s.theme,s.accent),('Dark','Coral'))
            s=replace(s,journal_exclusions=('routine info',),hardware_interval=60);s.save(p);self.assertEqual(Settings.load(p),s)
    def test_boot_pairing_and_correlation(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(Path(td)/'db')
            for e in [event('link_up',90,1),event('link_down',100,2),event('link_down',101,3),event('link_up',105,4),event('observed_up',106,5,source='sysfs'),event('link_down',200,6),event('link_up',201,7,boot='b'*32),event('observed_down',106,8,boot='b'*32,source='sysfs')]:store.add(e)
            a=store.outages(IFACE);self.assertEqual(len(a),2);self.assertIsNone(a[0].end);self.assertEqual(a[1].seconds,5)
            r=related_events(store.query(IFACE),a[1]);self.assertEqual([x['kind'] for x in r],['observed_up']);store.close()
    def test_sample_coverage_and_retention(self):
        with tempfile.TemporaryDirectory() as td:
            store=Store(Path(td)/'db')
            for t,state in [(10,'UP'),(12,'UP'),(14,'DOWN'),(16,'DOWN'),(18,'UP'),(100,'UP'),(102,'UP')]:
                store.sample(Snapshot(IFACE,state,wall=t,mono=t),BOOT,(1,2) if state=='UP' else None)
            store.sample(Snapshot(IFACE,'UP',wall=104,mono=1),'b'*32,None)
            self.assertEqual(sampled_uptime(store.samples(IFACE,0,110),3),(4,2,4))
            store.prune_samples(14*86400+15);self.assertEqual(len(list(store.samples(IFACE,0,110))),5);store.close()
    def test_hardware_parser_deltas_and_unavailable(self):
        stats=parse_stats('NIC statistics:\n rx_crc_errors: 3\n lsc_int: 21\n tx_timeout_count: 0\n rx_queue_0_bytes: 50000000\n junk: no')
        self.assertEqual(stats['rx_crc_errors'],3);self.assertEqual(stats['lsc_int'],21)
        old=Hardware(IFACE,stats=stats)
        new=Hardware(IFACE,stats={**stats,'rx_crc_errors':4,'lsc_int':22,'tx_timeout_count':1,'rx_queue_0_bytes':99999999})
        events=hardware_changes(old,new,BOOT);self.assertEqual([e.kind for e in events],['hardware_error','hardware_link']);self.assertNotIn('rx_crc_errors',events[0].message)
        self.assertEqual(hardware_changes(old,Hardware(IFACE),BOOT),[])
        self.assertEqual(hardware_changes(new,old,BOOT)[0].kind,'hardware_reset')
        self.assertEqual(parse_info('bus-info: 0000:06:00.0')['bus-info'],PCI)
        self.assertEqual(parse_module('Module temperature: 40.1 degrees C\nVendor name: TEST')['Module temperature'],'40.1 degrees C')
    def test_collect_without_root(self):
        with patch('linkwatch.hardware.run_read', side_effect=[('NIC statistics:\n lsc_int: 21','Available'),('driver: ixgbe\nfirmware-version: 0.00 0x80000707 1.2074.0','Available'),('','Operation not permitted')]) as run:
            result=collect(IFACE,root=Path('/nonexistent'))
        self.assertEqual([x.args[0] for x in run.call_args_list],[['ethtool','-S',IFACE],['ethtool','-i',IFACE],['ethtool','-m',IFACE]])
        self.assertEqual(result.stats['lsc_int'],21);self.assertEqual(result.status['module'],'Operation not permitted');self.assertEqual(result.module,{})
    def test_explicit_module_alarms(self):
        old=Hardware(IFACE,module={'Module temperature high alarm':'Off'})
        new=Hardware(IFACE,module={'Module temperature high alarm':'On'},status={'module':'Available'})
        self.assertEqual(module_alarms(old,new,BOOT)[0].severity,'warning')
        self.assertEqual(module_alarms(new,new,BOOT),[])
        self.assertEqual(module_alarms(new,Hardware(IFACE,module={'Module temperature high alarm':'Off'},status={'module':'Available'}),BOOT)[0].severity,'info')
