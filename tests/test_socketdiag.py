"""Synthetic Linux multipart dumps and temporary procfs trees, with no live sockets."""
from __future__ import annotations

from ipaddress import ip_address
import errno
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch

from linkwatch import socketdiag as diag
from linkwatch.activity import TABLES, Table


def message(payload=b'', kind=20, flags=2, seq=1, port=5):
    return struct.pack('=IHHII', len(payload)+16, kind, flags, seq, port) + payload + b'\x00'*(-len(payload)%4)


def record(local='192.0.2.1', peer='198.51.100.2', state=1, index=0, cookie=120):
    src = ip_address(local)
    dst = ip_address(peer)
    head = struct.pack('=BBBB', diag.FAMILY[src.version], state, 0, 0)
    return (head + struct.pack('!HH', 4550, 888 if int(dst) else 0)
            + struct.pack('=16s16s', src.packed, dst.packed)
            + struct.pack('=IIIIIIII', index, cookie, 0, 0, 1024, 288, os.getuid(), 991))


def proc_line(local='127.0.0.1', peer='0.0.0.0', inode=991):
    def token(address):
        packed = ip_address(address).packed
        return ''.join(f'{struct.unpack_from("=I", packed, pos)[0]:08X}'
                       for pos in range(0,len(packed),4))
    return (f'  0: {token(local)}:1F90 {token(peer)}:0000 0A 00000000:00000000 '
            f'00:00000000 00000000 {os.getuid()} 0 {inode} 1 0000000000000000\n')


class DiagTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.path = TemporaryDirectory()
        self.addCleanup(self.path.cleanup)
        self.proc = Path(self.path.name)
        self.net = self.proc / 'self/net'
        self.net.mkdir(parents=True)
        self.tcp = self.net / 'tcp'
        self.tcp.write_text(' sl local_address rem_address st tx_queue rx_queue tr '
                            'tm->when retrnsmt uid timeout inode\n'+proc_line())

    def read(self, packets, limit=50):
        channel = Mock()
        channel.getsockname.return_value = (5,0)
        channel.recvmsg.side_effect = packets
        with patch.object(diag.socket, 'socket') as create:
            create.return_value.__enter__.return_value = channel
            table = diag._dump(('TCP', 4),time.monotonic()+1,self.cancel,limit)
            request, addr = channel.sendto.call_args.args
            self.assertEqual(addr, (0,0))
            self.assertEqual(len(request), 72)
            self.assertEqual(diag.HEADER.unpack_from(request), (72, 20, 0x301, 1, 5))
            self.assertEqual(diag.REQUEST.unpack_from(request, 16), (socket.AF_INET, 6, 2, 0, 0xffffffff))
        return table

    def test_multipart_requires_clean_completion(self):
        payload = record() + struct.pack('=HHI',8,12,0)
        packet = message(payload)
        result = self.read([(packet, [], 0, (0,0)), (message(b'\0'*4,3), [], 0, (0,0))])
        self.assertTrue(result.complete)
        row, = result.sockets
        self.assertEqual((row.uid,row.inode,row.cookie), (os.getuid(),991,120))
        self.assertEqual(str(row.local), '192.0.2.1:4550')
        self.assertEqual(str(row.peer), '198.51.100.2:888')
        with self.assertRaises(TimeoutError):
            self.read([(packet, [], 0, (0,0)),TimeoutError()])
        with self.assertRaises(OSError):
            self.read([(message(struct.pack('=i',-errno.EPERM),2), [], 0, (0,0))])
        with self.assertRaises(OSError):
            self.read([(message(struct.pack('=i',-errno.ENOBUFS),3), [], 0, (0,0))])

    def test_reject_bad_sender_flags_sequence_truncation_and_alignment(self):
        packet = message(record())
        for invalid in [
                (packet, [], 0, (9,0)), (packet, [], socket.MSG_TRUNC, (0,0)),
                (packet, [], socket.MSG_CTRUNC, (0,0)), (packet, [], 0, (0,1))]:
            with self.assertRaises(diag.InvalidDump):
                self.read([invalid])
        for data in [b'',packet[:-1],packet[:14],packet+b'?',message(record(),seq=2),
                     message(record(),port=66),message(record(),flags=0),message(record(),flags=18),
                     message(record()[:-4]),message(record()+b'\x07\x00\x04\x00'),
                     message(record()+b'\x01\x00\x00\x00'),message(record()+b'\0'),
                     message(b'',3,18),message(b'',3)+packet,message(b'',4),message(b'',2),
                     message(b'x',3),message(record('::1','::2'))]:
            with self.subTest(size=len(data)), self.assertRaises(diag.InvalidDump):
                diag._packet(data, ('TCP',4),1,5,{})

    def test_scoped_udp_and_listeners(self):
        data = record('fe80::1','fe80::2',index=3)
        udp = diag._diag_row(data, ('UDP',6),{3:'lan0'})
        self.assertEqual(str(udp.peer),'[fe80::2%lan0]:888')
        self.assertFalse(udp.listener)
        bound = diag._diag_row(record('::','::',7), ('UDP',6),{})
        self.assertTrue(bound.listener)
        self.assertIsNone(bound.peer)
        listen = diag._diag_row(record(state=10), ('TCP',4),{})
        self.assertTrue(listen.listener)
        self.assertIsNone(listen.peer)

    def test_limits_and_cancel(self):
        result = self.read([(message(record())*2, [], 0,(0,0))],limit=1)
        self.assertFalse(result.complete)
        self.assertEqual(len(result.sockets), 1)
        self.cancel.set()
        stopped = diag._table(self.proc, TABLES[0],time.monotonic()+1,self.cancel,5)
        self.assertFalse(stopped.complete)

    def test_denial_falls_back_by_table(self):
        with patch.object(diag,'_dump',side_effect=PermissionError(errno.EPERM,'denied')):
            result = diag.collect(1,'boot',self.cancel,self.proc)
        self.assertTrue(result.partial)
        self.assertTrue(result.available)
        self.assertEqual(result.tables[0].source, 'proc')
        self.assertIsNone(result.tables[0].sockets[0].cookie)
        self.assertEqual([table.complete for table in result.tables], [True,False,False,False])
        for exc in (TimeoutError(),OSError(errno.ENOBUFS,'overflow'),diag.InvalidDump()):
            with patch.object(diag,'_dump',side_effect=exc):
                result = diag.collect(2,'boot',self.cancel,self.proc)
            self.assertFalse(result.available)

    def test_proc_endian_and_malformed_rows(self):
        for key,local,peer in [(('TCP',4),'192.0.2.48','0.0.0.0'),
                               (('TCP',6),'2001:db8:10:1::abcd','::')]:
            row = diag._proc_row(proc_line(local,peer),key)
            self.assertEqual(row.local.ip, ip_address(local))
            self.assertEqual(row.local.port,8080)
        for text in ['bad',proc_line().replace('1F90','-12b'),proc_line().replace('1F90','ab'),
                     proc_line().replace('0A','X!'),proc_line().replace('991','-2'),
                     proc_line(inode=2**64),proc_line('::','::')]:
            with self.assertRaises(diag.InvalidDump):
                diag._proc_row(text, ('TCP',4))

    def process(self, pid, name, start, descriptors=(7,8)):
        root = self.proc / str(pid)
        (root/'fd').mkdir(parents=True)
        stat = f'{pid} ({name}) R ' + '0 '*18 + str(start) + ' 100 200\n'
        (root/'stat').write_text(stat)
        for fd in descriptors:
            (root/'fd'/str(fd)).symlink_to('socket:[991]')
        return root

    def attribute(self, proc_uid=None):
        row = diag._proc_row(proc_line(), ('TCP',4))
        if proc_uid is not None:
            row = diag.replace(row, uid=proc_uid)
        tables, complete = diag._attribute([Table(('TCP',4),'proc',(row,))],
                                           self.proc,time.monotonic()+1,self.cancel)
        return tables[0].sockets[0],complete

    def test_owner_dedup_sharing_and_no_other_user(self):
        self.process(341,'demo) (app\u202e',254)
        item, complete = self.attribute()
        self.assertTrue(complete)
        self.assertEqual([(o.pid,o.start,o.name) for o in item.owners],[(341,254,'demo) (app')])
        self.process(899,'worker',18)
        item, complete = self.attribute()
        self.assertEqual(item.owner_status,'Shared')
        self.assertEqual(len(item.owners),2)
        with patch.object(diag,'_identity') as identity:
            item, complete = self.attribute(os.getuid()+1)
            identity.assert_not_called()
        self.assertFalse(complete)
        self.assertEqual(item.owner_status,'Restricted')
        self.assertFalse(item.owners)

    def test_executable_identity_without_storing_path_or_arguments(self):
        directory = self.process(37, 'process', 245)
        target = directory / 'exe'
        target.symlink_to('/private/project/../app/browser (deleted)')
        item, _ = self.attribute()
        owner, = item.owners
        self.assertEqual(owner.label, 'browser')
        self.assertNotIn('/private', repr(owner))
        self.assertTrue(owner.executable)
        target.unlink()
        target.symlink_to('/private/app/browser')
        self.assertEqual(self.attribute()[0].owners[0].executable, owner.executable)
        target.unlink()
        target.symlink_to('/different/app/browser')
        self.assertNotEqual(self.attribute()[0].owners[0].executable, owner.executable)

    def test_an_unrelated_process_needs_no_executable_lookup(self):
        directory = self.process(38, 'unrelated', 246, descriptors=())
        (directory/'fd'/'3').symlink_to('socket:[8765]')
        with patch.object(diag,'_executable') as lookup:
            self.attribute()
        lookup.assert_not_called()

    def test_tcp_info_prefix_boundaries_byte_order_and_udp(self):
        counters = struct.pack('=QQ', 2**42 + 3, 2**41 + 9)
        prefix = b'\0' * 120 + counters
        def attribute(payload, kind=2):
            return struct.pack('=HH',len(payload)+4,kind) + payload + bytes(-len(payload)%4)
        for length in (0, 8, 119, 120, 127, 128, 134, 135):
            data = record() + attribute(prefix[:length]) + attribute(b'\xff'*8, 1)
            self.assertIsNone(diag._diag_row(data, ('TCP',4), {}).tcp_bytes)
        for tail in (b'', b'\0'*144):
            data = record() + attribute(prefix + tail)
            self.assertEqual(diag._diag_row(data, ('TCP',4), {}).tcp_bytes, (2**41+9, 2**42+3))
            self.assertIsNone(diag._diag_row(data, ('UDP',4), {}).tcp_bytes)
        data = record('2001:db8::1','2001:db8::2') + attribute(b'x', 8) + attribute(prefix)
        self.assertEqual(diag._diag_row(data, ('TCP',6), {}).tcp_bytes, (2**41+9, 2**42+3))
        self.assertIsNone(diag._proc_row(proc_line(), ('TCP',4)).tcp_bytes)

    def test_unrelated_access_denial_does_not_disable_known_sockets(self):
        owner = diag.Owner(os.getuid(),301,44,'alpha','digest','alpha')
        for vanished, status in [(set(),'Known'), ({'socket:[991]'},'Unconfirmed')]:
            with patch.object(diag,'_owners',return_value=({'socket:[991]':[owner]},vanished,False)):
                item, complete = self.attribute()
            self.assertFalse(complete)
            self.assertEqual(item.owner_status,status)

    def test_exit_or_reuse_during_lookup(self):
        self.process(301,'alpha',44)
        seen = diag.Owner(os.getuid(),301,44,'alpha')
        for result in (FileNotFoundError(),diag.replace(seen,start=88)):
            with patch.object(diag,'_identity',side_effect=[seen,result]):
                item, complete = self.attribute()
            self.assertFalse(item.owners)
            self.assertFalse(complete)
            self.assertEqual(item.owner_status,'Exited or changed')
        with patch.object(diag,'_identity',side_effect=PermissionError()):
            item, complete = self.attribute()
        self.assertFalse(complete)
        self.assertEqual(item.owner_status,'Unknown')
