"""Synthetic radios, local prefix files and Linux capability messages."""
import csv
from dataclasses import replace
from io import StringIO
import socket
import struct
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

from linkwatch import wifi_signal, wifi_vendor
from linkwatch.wifi import Point, channel
from linkwatch.wifi_channels import Advice, Survey
from linkwatch.wifi_distance import FOOT, Reference, reference_key
from linkwatch.wifi_export import csv_snapshot
from test_wifi import sample
from test_wifi_signal import DONE, FAMILY, attr, packet

NOW = 500


def point(i, freq=2437, name=b'Studio', prefix='9C', suffix=1, **changes):
    return replace(Point(f'ap{i}', name, f'{prefix}:05:D6:01:{i:02X}:{suffix:02X}', 98, freq, NOW, dbm=-42),
                   **changes)


def radio(*points):
    return replace(sample().radio, points=points, active_ap='/', state=30)


class ChannelTests(unittest.TestCase):
    def test_hidden_virtual_networks_on_three_bands(self):
        rows = []
        for i, freq in enumerate((2437, 5320, 6935)):
            p = point(i, freq, suffix=i)
            rows.extend((p, replace(p, path=p.path+'x', bssid='A2'+p.bssid[2:], ssid=b'', rsn=0x100),
                         replace(p, path=p.path+'y', bssid='A6'+p.bssid[2:], ssid=b'\0\0', dbm=-43)))
        survey = Survey(radio(*reversed(rows)), NOW)
        self.assertFalse(survey.shared)
        self.assertEqual(survey.counts, {2437: 1, 5320: 1, 6935: 1})
        self.assertEqual(len(survey.companions), 6)
        for row in rows:
            self.assertIsNone(survey.advice(row))
        for row in rows[::3]:
            other = point(42, row.freq, name=b'Studio')
            survey = Survey(radio(*rows, other), NOW)
            self.assertEqual(survey.shared, {row.path: 2, other.path: 2})
            self.assertEqual(survey.advice(row).neighbours, 1)
            self.assertNotEqual(survey.advice(row).suggested, channel(row.freq)[1])

    def test_do_not_merge_named_radios_unrelated_hidden_or_ambiguous_matches(self):
        p = point(4)
        hidden = replace(p, path='hidden', bssid='A2'+p.bssid[2:], ssid=b'')
        for other in (replace(hidden, ssid=b'Guest'), replace(hidden, ssid=p.ssid),
                      replace(hidden, bssid='10'+p.bssid[2:]), replace(hidden, dbm=-60),
                      replace(hidden, signal=20, dbm=None), point(5, name=b'', prefix='A2')):
            self.assertEqual(radio(p, other).shared_channels(NOW), {p.path: 2, other.path: 2})
        self.assertFalse(radio(p, replace(hidden, dbm=None)).shared_channels(NOW))
        self.assertFalse(Survey(radio(p, replace(hidden, freq=5180)), NOW).companions)
        rival = replace(p, path='rival', bssid='10'+p.bssid[2:])
        self.assertEqual(Survey(radio(p, rival, hidden), NOW).counts, {2437: 3})
        self.assertEqual(Survey(radio(p, replace(p, path='dup')), NOW).counts, {2437: 1})

    def test_range_limits_before_rounding_and_counting(self):
        a, b = point(1), point(2)
        r = radio(a, b)
        for unit, limit in (('m', 21), ('ft', 70*FOOT), ('off', 21)):
            key = reference_key(r, b)
            for value in (limit - .001, limit, limit + .001):
                refs = {key: Reference(b.dbm, value)}
                survey = Survey(r, NOW, unit, refs)
                self.assertEqual(bool(survey.shared), value <= limit)
                self.assertEqual(survey.advice(a) is not None, value <= limit)
                self.assertEqual(survey.shared, r.shared_channels(NOW, unit, refs))
        self.assertFalse(radio(a, replace(b, dbm=-80)).shared_channels(NOW))
        self.assertFalse(radio(a, replace(b, dbm=-147)).shared_channels(NOW))
        self.assertTrue(radio(a, replace(b, dbm=None)).shared_channels(NOW))
        self.assertEqual(radio(a, b, point(3, dbm=-95)).shared_channels(NOW), {a.path: 2, b.path: 2})
        self.assertFalse(radio(a, replace(b, seen=NOW-121)).shared_channels(NOW))
        self.assertFalse(radio(a, replace(b, freq=5975)).shared_channels(NOW))

    def test_selection_uses_same_band_and_avoids_adjacent_channels_and_dfs(self):
        a, b = point(1), point(2)
        survey = Survey(radio(a, b, point(3, 2417), point(4, 2462, dbm=-85), point(5, 5955)), NOW)
        self.assertEqual(survey.advice(a), Advice(6, 11, 2, 0))
        self.assertEqual(survey.advice(a, {2412}), Advice(6, 1, 2, 1))
        self.assertIsNone(survey.advice(a, set()).suggested)
        for freq, allowed, expected in ((5180, {5180, 5200, 5260}, 40), (5320, {5745, 5260}, 149),
                                        (6935, {5975, 5955}, 5), (58320, {60480}, 2), (4910, {4920}, None)):
            c, d = point(1, freq), point(2, freq)
            survey = Survey(radio(c,d), NOW)
            self.assertEqual(survey.advice(c, allowed).suggested, expected)
        tied = Survey(radio(a, b, point(3, 2412), point(4, 2462)), NOW)
        self.assertIsNone(tied.advice(b).suggested)

    def test_linux_channel_query_is_passive_and_respects_device_flags(self):
        def row(freq, flag=0):
            return attr(1, struct.pack('=I',freq)) + (attr(flag, b'') if flag else b'')

        freqs = (row(5180), row(5200, 2), row(5220, 3), row(5260, 5), row(5240, 16))
        nested = attr(1, attr(1, b''.join(attr(i,v) for i,v in enumerate(freqs))))
        def message(attrs, phy=4):
            return packet(39, 2, b'\x03\x01\0\0' + attr(1,struct.pack('=I',phy)) + attr(22, attrs), 2)

        info = message(nested)
        six = message(attr(3, attr(1, attr(0, row(5975, 3)) + attr(1, row(6055, 2)))))
        sock = MagicMock()
        sock.recvmsg.side_effect = [(item, [], 0, (0,0)) for item in (FAMILY, info, six, DONE)]
        r = radio(point(1, 5180))
        with patch.object(socket, 'if_nametoindex', return_value=23), patch.object(socket, 'socket') as factory:
            factory.return_value.__enter__.return_value = sock
            enriched, = wifi_signal.capabilities((r,), Event())
            self.assertEqual(enriched.frequencies, {5180,5975})
            self.assertEqual(enriched.identity, r.identity)
            self.assertEqual([a.args[0][16] for a in sock.sendto.call_args_list], [3, 1])
            self.assertEqual(sock.sendto.call_args.args[0][20:], attr(3,struct.pack('=I',23))+attr(174,b''))
            sock.recvmsg.side_effect = [(item, [], 0, (0,0)) for item in (FAMILY, info, message(nested, 9), DONE)]
            self.assertEqual(wifi_signal.capabilities((r,), Event()), (r,))
            sock.recvmsg.side_effect = [(FAMILY, [], 0, (0,0)), (info, [], 0, (0,0)), TimeoutError()]
            self.assertEqual(wifi_signal.capabilities((r,), Event()), (r,))
            factory.side_effect = OSError()
            self.assertEqual(wifi_signal.capabilities((r,), Event()), (r,))
        self.assertEqual(wifi_signal._frequencies({22: attr(1,attr(1,attr(0,row(2412,2))))}), frozenset())
        self.assertIsNone(wifi_signal._frequencies({}))


class VendorTests(unittest.TestCase):
    def setUp(self):
        wifi_vendor.registry.cache_clear()
        self.addCleanup(wifi_vendor.registry.cache_clear)

    def test_hwdb_prefix_priority_and_local_addresses(self):
        hwdb = ''.join(f'OUI:{s}*\n ID_OUI_FROM_DATABASE={owner}\n\n' for s,owner in (
            ('9C05D6','Large'), ('9C05D60','Medium'), ('9C05D6010','Small'), ('080000','Private')))
        with patch.object(wifi_vendor,'_read',return_value=hwdb) as read:
            self.assertEqual(wifi_vendor.vendor('9c:05:d6:01:00:01'), 'Small')
            self.assertEqual(wifi_vendor.vendor('9C:05:D6:02:00:01'), 'Medium')
            self.assertEqual(wifi_vendor.vendor('9C:05:D6:10:00:01'), 'Large')
            for address in ('08:00:00:00:00:01', '00:00:00:00:00:00', '9E:05:D6:01:00:01',
                            '9D:05:D6:01:00:01', 'not an address', '10:05:D6:01:00:01'):
                self.assertFalse(wifi_vendor.vendor(address))
            read.assert_called_once()

    def test_ieee_text_ranges_missing_files_and_export(self):
        data = ('9C-05-D6  (hex)  Large\n9C05D6  (base 16)\t=Large\n'
                '9C-05-D6  (hex)  Medium\n100000-1FFFFF  (base 16)\tMedium\n'
                '9C-05-D6  (hex)  Small\n1C1000-1C1FFF  (base 16)\tSmall\n')
        with patch.object(wifi_vendor,'_read',side_effect=lambda path:data if path.endswith('oui.txt') else ''):
            self.assertEqual(wifi_vendor.vendor('9C:05:D6:1C:10:00'), 'Small')
            self.assertEqual(wifi_vendor.vendor('9C:05:D6:1C:20:00'), 'Medium')
            r = radio(point(1), point(2,prefix='A2'))
            rows = list(csv.DictReader(StringIO(csv_snapshot(r, r.points).decode())))
            self.assertEqual([row['vendor'] for row in rows], ["'=Large", ''])
        wifi_vendor.registry.cache_clear()
        with patch('pathlib.Path.open', side_effect=PermissionError()):
            self.assertEqual(wifi_vendor.vendor('9C:05:D6:01:00:01'), '')
