"""No packets, privileges or address lookups. Feed Linux reply fixtures to the reader."""
from dataclasses import replace
from ipaddress import ip_address
import os
import socket
import struct
import threading
import unittest
from unittest.mock import Mock, patch

from linkwatch import routes
from linkwatch.activity import Endpoint, Inventory
from linkwatch.routes import Route
from test_activity import sample, example


def sockets(snapshot):
    return [s for t in snapshot.tables for s in t.sockets]


def packet(kind, payload, seq=1, flags=0):
    return routes._HEADER.pack(16 + len(payload), kind, flags, seq, 33) + payload


def addr(index, value):
    address = ip_address(value)
    family = socket.AF_INET if address.version == 4 else socket.AF_INET6
    return routes._IFADDR.pack(family, 24, 0, 0, index) + routes._attr(2, address.packed)


class Estimates(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.item = replace(example(), uid=os.getuid())

    def test_estimate_versus_address_or_binding(self):
        vpn = Route('wg0', 'route', True)
        for item in [Route('wg0', 'address', True), Route('wg0', 'bound', True)]:
            self.assertTrue(item.matches({'eth0', 'wg0'}))
            self.assertTrue(item.matches('vpn-binding'))
            self.assertFalse(item.matches('vpn'))
            self.assertNotIn('VPN', item.label)
        self.assertTrue(vpn.matches('vpn'))
        self.assertIn('estimate', vpn.detail)
        self.assertTrue(Route().matches('unknown'))
        self.assertTrue(Route('lo', 'loopback').matches(None))
        self.assertFalse(Route('lo', 'loopback').matches('vpn'))

    def test_query_uses_current_socket_tuple_and_uid(self):
        for protocol in ('TCP', 'UDP'):
            body = routes._request(replace(self.item, protocol=protocol))
            self.assertEqual(routes._RT.unpack_from(body)[:3], (socket.AF_INET, 32, 32))
            attrs = dict(routes._attrs(body[routes._RT.size:]))
            self.assertEqual(attrs[routes._SRC], self.item.local.ip.packed)
            self.assertEqual(attrs[routes._DST], self.item.peer.ip.packed)
            self.assertEqual(attrs[routes._SPORT], struct.pack('!H', self.item.local.port))
            self.assertEqual(attrs[routes._DPORT], struct.pack('!H', self.item.peer.port))
            self.assertEqual(attrs[routes._UID], struct.pack('=I', os.getuid()))
            self.assertEqual(attrs[routes._PROTO], bytes([6 if protocol == 'TCP' else 17]))

    def test_ipv6_mapped_and_ambiguous_requests(self):
        def query(source, dest):
            return routes._request(replace(self.item, local=Endpoint(ip_address(source), 42),
                                           peer=Endpoint(ip_address(dest), 123)))
        self.assertEqual(query('2001:db8::1', '2001:db8::2')[0], socket.AF_INET6)
        self.assertEqual(query('::ffff:192.0.2.1', '::ffff:192.0.2.3')[0], socket.AF_INET)
        for src, peer in [('fe80::1', 'fe80::2'), ('0.0.0.0', '192.0.2.1'),
                          ('192.0.2.1', '224.0.0.1'), ('2001:db8::1', '192.0.2.1')]:
            self.assertIsNone(query(src, peer))

    def test_netlink_reply_uses_output_index_and_ignores_duplicate_address(self):
        sock = Mock()
        sock.getsockname.return_value = (33, 0)
        data = (packet(20, addr(1, '192.0.2.1')) + packet(20, addr(2, '192.0.2.1'))
                + packet(20, addr(2, '2001:db8::42')) + packet(3, b''))
        response = (routes._RT.pack(socket.AF_INET, 32, 0, 0, 254, 0, 0, 1, 0)
                    + routes._attr(4, struct.pack('=I', 2)))
        sock.recvmsg.side_effect = [(data, [], 0, (0, 0)), (packet(24, response, 2), [], 0, (0, 0))]
        with patch('socket.if_nameindex', return_value=[(1, 'eth0'), (2, 'wg0')]):
            reader = routes._Reader(sock, float('inf'), self.cancel)
            addresses = reader.addresses()
            self.assertFalse(addresses[ip_address('192.0.2.1')])
            self.assertEqual(addresses[ip_address('2001:db8::42')], 'wg0')
            self.assertEqual(reader.lookup(routes._request(self.item)), 'wg0')
            self.assertEqual(sock.sendto.call_count, 2)
            for call in sock.sendto.call_args_list:
                self.assertEqual(call.args[1], (0, 0))

    def test_wrong_sender_truncation_bad_sequence_and_interrupt_rejected(self):
        for data, flags, sender in [(packet(3, b''), 0, (7, 0)), (b'bad', 0, (0, 0)),
                                    (packet(3, b'', 2), 0, (0, 0)), (packet(3, b''), socket.MSG_TRUNC, (0, 0)),
                                    (packet(3, b'', flags=16), 0, (0, 0))]:
            sock = Mock()
            sock.getsockname.return_value = (33, 0)
            sock.recvmsg.return_value = data, [], flags, sender
            with patch('socket.if_nameindex', return_value=[]):
                reader = routes._Reader(sock, float('inf'), self.cancel)
                with self.assertRaises(ValueError):
                    reader.addresses()
        with self.assertRaises(ValueError):
            list(routes._attrs(b'\x02\x00\x01\x00'))

    def test_only_estimate_our_connected_sockets(self):
        fixture = sample(self.item, replace(self.item, cookie=2, uid=self.item.uid+1),
                         replace(self.item, cookie=3, interface='eth0'),
                         replace(self.item, cookie=4, peer=None, state=10),
                         replace(self.item, cookie=5, peer=Endpoint(ip_address('127.0.0.1'), 80)))
        with patch('socket.socket'), patch.object(routes, '_Reader') as Reader:
            reader = Reader.return_value
            reader.addresses.return_value = {self.item.local.ip:'eth0'}
            reader.lookup.return_value = 'wg0'
            annotated = routes.annotate(fixture, {'wg0'}, self.cancel)
            reader.lookup.assert_called_once()
        self.assertEqual([s.route for s in sockets(annotated)],
                         [Route('wg0', 'route', True), Route('eth0', 'address'),
                          Route('eth0', 'bound'), Route('eth0', 'address'), Route('lo', 'loopback')])
        self.assertEqual(fixture, annotated)
        table = Inventory()
        table.update(fixture)
        keys = [r.key for r in table.rows]
        table.update(replace(annotated, mono=3, boottime=3))
        self.assertEqual(keys, [r.key for r in table.rows])
        self.assertTrue(table.rows[0].socket.route.vpn)

    def test_budget_cancellation_missing_namespace_and_denied_route_socket(self):
        fixture = sample(self.item, replace(self.item, cookie=3, interface='wg0'))
        with patch('socket.socket', side_effect=PermissionError) as opened:
            annotated = routes.annotate(fixture, {'wg0'}, self.cancel)
            self.assertEqual(sockets(annotated)[0].route, Route())
            self.assertEqual(sockets(annotated)[1].route.evidence, 'bound')
            self.cancel.set()
            self.assertIs(routes.annotate(fixture, set(), self.cancel), fixture)
            self.cancel.clear()
            routes.annotate(replace(fixture, namespace=None), set(), self.cancel)
            opened.assert_called_once()
        with patch('socket.socket') as opened, patch('socket.if_nameindex', return_value=[]):
            routes.annotate(fixture, set(), self.cancel, seconds=0)
            opened.return_value.__enter__.return_value.sendto.assert_not_called()

    def test_query_count_is_bounded(self):
        with patch('socket.socket'), patch.object(routes, '_Reader') as Reader, \
                patch.object(routes, 'MAX_QUERIES', 3):
            reader = Reader.return_value
            reader.addresses.return_value = {}
            reader.lookup.return_value = ''
            routes.annotate(sample(*(replace(self.item, cookie=i) for i in range(40))), set(), self.cancel)
            self.assertEqual(reader.lookup.call_count, 3)
