from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from linkwatch.neighbors import Neighbor, collect_neighbors, parse_neighbors


class NeighborTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.adapter = self.root / 'eth0'
        (self.adapter / 'device').mkdir(parents=True)
        (self.adapter / 'type').write_text('1\n')
        (self.adapter / 'carrier').write_text('1\n')

    def test_one_row_per_identity_and_fallback_labels(self):
        first = r'eth0:AA\:BB:swp4:USW\\office:SFP\:4'
        second = 'eth0:01:ethernet2::'
        data = '\n'.join((first, 'eth1:02:port:Other:port', second, first))
        peers = parse_neighbors(data, 'eth0')
        self.assertEqual(peers, (Neighbor('01', 'ethernet2'),
                                 Neighbor('AA:BB', 'swp4', r'USW\office', 'SFP:4')))
        self.assertEqual(peers[0].label, '01 · ethernet2')
        self.assertEqual(peers[1].identity, ('AA:BB', 'swp4'))
        self.assertEqual(peers[1].label, r'USW\office · SFP:4 (swp4)')
        self.assertEqual(peers, parse_neighbors('\n'.join(reversed(data.splitlines())), 'eth0'))

    def test_device_text_is_bounded_without_truncating_port_identity(self):
        peer = Neighbor('chassis', 'port' * 50, 'rack\x1b\u202eswitch', 'x' * 200)
        self.assertEqual(peer.identity, ('chassis', 'port' * 50))
        self.assertTrue(peer.label.startswith('rack switch · '))
        self.assertLess(len(peer.label), 220)
        self.assertIn('…', peer.label)

    @patch('linkwatch.neighbors.run_read')
    def test_reads_only_selected_device_and_distinguishes_missing_data(self, run):
        run.return_value = ('eth0:abc:port2:USW:Port 2', 'Available')
        result = collect_neighbors('eth0', self.root)
        self.assertEqual(result.peers, (Neighbor('abc', 'port2', 'USW', 'Port 2'),))
        self.assertEqual(run.call_args.args[0][-5:], ['device', 'lldp', 'list', 'ifname', 'eth0'])
        self.assertEqual(result.status, '')
        for stdout, status, expected in [
            ('', 'Available', 'No LLDP neighbor'),
            ('eth0::port2:name:port', 'Available', 'Could not read'),
            ('wrong-field-count', 'Available', 'Could not read'),
            ('', 'Permission denied', 'LLDP unavailable'),
        ]:
            with self.subTest(stdout=stdout, status=status):
                run.return_value = (stdout, status)
                result = collect_neighbors('eth0', self.root)
                self.assertFalse(result.peers)
                self.assertIn(expected, result.status)

    @patch('linkwatch.neighbors.run_read')
    def test_no_neighbor_query_for_down_wireless_virtual_or_missing_adapter(self, run):
        (self.adapter / 'carrier').write_text('0')
        self.assertIn('carrier', collect_neighbors('eth0', self.root).status)
        (self.adapter / 'carrier').write_text('1')
        (self.adapter / 'wireless').mkdir()
        self.assertIn('Ethernet', collect_neighbors('eth0', self.root).status)
        (self.adapter / 'wireless').rmdir()
        (self.adapter / 'device').rmdir()
        self.assertIn('Ethernet', collect_neighbors('eth0', self.root).status)
        self.assertIn('unavailable', collect_neighbors('absent', self.root).status)
        self.assertIn('Invalid', collect_neighbors('--help', self.root).status)
        run.assert_not_called()
