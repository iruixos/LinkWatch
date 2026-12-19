"""No network dependencies. Test local evidence and the lifetime of a displayed row."""
from dataclasses import replace
from ipaddress import ip_address
import unittest
from unittest.mock import patch

from linkwatch.activity import (TABLES, Endpoint, Owner, Socket, Table, Snapshot, Inventory, plain)


def example(cookie=1, state=1, protocol='TCP'):
    return Socket(protocol, Endpoint(ip_address('192.0.2.10'), 52021),
                  Endpoint(ip_address('203.0.113.4'), 443), state, 1000, 1245, cookie,
                  owners=(Owner(1000, 5, 100, 'Browser'),), owner_status='Known')


def sample(*sockets, t=1, generation=1, incomplete=()):
    return Snapshot(generation, 'boot', 15, 1700000000 + t, t, t, tuple(
        Table(key, 'diag', tuple(s for s in sockets if s.table == key), key not in incomplete)
        for key in TABLES))


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.view = Inventory()

    def test_evidence_survives_handshake_but_never_inferred_from_port(self):
        for state, expected in [(1, 'Unknown'), (2, 'Likely outbound'), (3, 'Likely inbound'),
                                (12, 'Likely inbound')]:
            self.view.clear()
            self.view.update(sample(example(state=state)))
            self.view.update(sample(example(), t=3))
            self.assertEqual(self.view.rows[0].direction, expected)
            self.assertEqual(self.view.rows[0].first, 1700000001)
            self.assertEqual(self.view.rows[0].last, 1700000003)

    def test_same_tuple_distinct_cookie_and_reuse(self):
        self.view.update(sample(example(1, 2), example(2)))
        keys = [r.key for r in self.view.rows]
        self.assertEqual(len(set(keys)), 2)
        self.view.update(sample(example(2), example(1), t=3))
        self.assertEqual([r.key for r in self.view.rows], keys[::-1])
        self.assertEqual(self.view.rows[0].direction, 'Unknown')
        self.view.update(sample(replace(example(), peer=Endpoint(ip_address('203.0.113.5'), 443)), t=5))
        self.assertNotIn(self.view.rows[0].key, keys)
        self.assertEqual(self.view.rows[0].direction, 'Unknown')

    def test_listener_and_udp_binding(self):
        for ip, scope in [('0.0.0.0', 'Wildcard'), ('::', 'Wildcard'), ('127.0.0.2', 'Loopback'),
                          ('::1', 'Loopback'), ('192.0.2.36', 'Specific address')]:
            for proto, stage in [('TCP', 10), ('UDP', 7)]:
                sock = replace(example(protocol=proto, state=stage), local=Endpoint(ip_address(ip), 80), peer=None)
                self.assertTrue(sock.listener)
                self.assertEqual(sock.binding, scope)
        udp = example(protocol='UDP', state=1)
        self.assertFalse(udp.listener)
        self.view.update(sample(udp))
        self.assertEqual(udp.state_name, 'Default peer')
        self.assertEqual(self.view.rows[0].direction, '—')

    def test_partial_table_does_not_expire_other_rows(self):
        udp = example(7, 1, 'UDP')
        self.view.update(sample(example(), udp))
        original = self.view.rows[0]
        self.view.update(sample(t=3, incomplete=[('TCP', 4)]))
        still_here, gone = self.view.rows
        self.assertEqual(still_here, replace(original, stale=True))
        self.assertEqual(gone.missing_since, 3)
        self.view.expire(5.999)
        self.assertEqual(len(self.view.rows), 2)
        self.view.expire(6)
        self.assertEqual(self.view.rows, (still_here,))
        self.view.update(sample(example(), t=8))
        self.assertEqual(self.view.rows[0].key, original.key)
        self.assertFalse(self.view.rows[0].stale)

    def test_failed_read_recovery_rebind_and_wake(self):
        self.view.update(sample(example(state=2)))
        self.view.update(sample(t=3, incomplete=TABLES))
        self.assertTrue(self.view.rows[0].stale)
        self.assertEqual(self.view.last_success, 1700000001)
        self.assertIsNone(self.view.rows[0].missing_since)
        for field, value in [('namespace', 55), ('boot', 'other'), ('generation', 9), ('boottime', 20)]:
            self.view.clear()
            self.view.update(sample(example(state=2)))
            self.view.update(replace(sample(example(), t=3), **{field:value}))
            self.assertEqual(self.view.rows[0].direction, 'Unknown')
            self.assertEqual(self.view.rows[0].first, 1700000003)

    def test_inode_and_process_generation_fallback(self):
        initial = example(None, 2)
        self.view.update(sample(initial))
        self.view.update(sample(example(None), t=2))
        self.assertEqual(self.view.rows[0].direction, 'Likely outbound')
        self.view.update(sample(replace(initial, state=1, owners=(Owner(1000,5,300,'Browser'),)), t=4))
        self.assertEqual(self.view.rows[0].direction, 'Unknown')
        self.assertEqual(self.view.rows[0].first, 1700000004)
        for cookie in (None, 0, 0xffffffffffffffff):
            invisible = replace(example(cookie), inode=0)
            self.assertIsNone(invisible.identity)
            self.view.clear()
            self.view.update(sample(invisible, invisible))
            self.assertEqual(len({r.key for r in self.view.rows}), 2)

    def test_fallback_switch_avoids_duplicates_and_does_not_carry_evidence(self):
        self.view.update(sample(example(state=2)))
        self.view.update(sample(example(None), t=3))
        single, = self.view.rows
        self.assertEqual(single.direction, 'Unknown')
        self.view.update(sample(example(2), t=5))
        single, = self.view.rows
        self.assertNotEqual(single.first, 1700000001)
        self.view.update(sample(example(3), t=7))
        self.assertEqual(len(self.view.rows), 2)
        self.assertEqual(self.view.rows[1].missing_since, 7)

    def test_unknown_owner_disappears_briefly_without_reusing_its_identity(self):
        sock = replace(example(None, 2), inode=0, owners=())
        self.view.update(sample(sock))
        self.view.update(sample(t=3))
        self.assertEqual(self.view.rows[0].missing_since, 3)
        self.view.update(sample(sock,t=4))
        self.assertNotEqual(self.view.rows[0].key, self.view.rows[1].key)
        self.view.expire(6)
        self.assertEqual(len(self.view.rows), 1)

    def test_recent_rows_expire_and_never_resurrect_old_handshake(self):
        self.view.update(sample(example(state=2)))
        self.view.update(sample(t=3))
        self.view.update(sample(example(), t=4))
        self.assertEqual(self.view.rows[0].direction, 'Unknown')
        self.assertNotEqual(self.view.rows[0].key, self.view.rows[-1].key)
        self.view.expire(6.1)
        self.assertEqual(len(self.view.rows), 1)

    def test_scoped_mapped_and_hostile_text(self):
        self.assertEqual(str(Endpoint(ip_address('fe80::1'), 53, 'lan1')), '[fe80::1%lan1]:53')
        mapped = Endpoint(ip_address('::ffff:127.0.0.2'), 25)
        self.assertEqual(str(mapped), '[::ffff:127.0.0.2]:25')
        self.assertTrue(mapped.loopback)
        self.assertEqual(plain('a\u202eb\nc\t\x00d'), 'a b c  d')
        self.assertEqual(len(plain('a'*1000)), 80)
        self.assertLess(Endpoint(ip_address('10.0.0.2'), 800).sort_key,
                        Endpoint(ip_address('10.0.0.10'), 80).sort_key)

    def test_bounded_rows_prioritize_fresh(self):
        with patch('linkwatch.activity.MAX_SOCKETS', 4):
            for t in range(25):
                self.view.update(sample(*(example(4*t+j+1) for j in range(4)), t=t))
                self.assertEqual(len(self.view.rows), 4)
                self.assertTrue(all(row.missing_since is None for row in self.view.rows))
        self.assertTrue(self.view.limited)
        self.view.clear()
        self.assertFalse(self.view.rows)
        self.assertIsNone(self.view.previous)
