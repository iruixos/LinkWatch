"""Linux BSS cache fixtures. Never open a radio, scan or talk to a system service."""
import csv
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

from linkwatch import wifi_signal as signal
from linkwatch.core import Settings
from linkwatch.wifi_access import Network
from linkwatch.wifi_export import csv_snapshot
from test_wifi import MAC, objects, sample


def attr(tag, data):
    return struct.pack('=HH', 4 + len(data), tag) + data + bytes(-len(data) % 4)


def packet(kind, seq, data, flags=0):
    return struct.pack('=IHHII', len(data)+16, kind, flags, seq, 53) + data


FAMILY = packet(16, 1, b'\x01\x02\0\0' + attr(1, struct.pack('=H', 39)))
DONE = packet(3, 2, bytes(4))


def reading(*, index=23, frequency=5180, signal=-4975, mac=MAC, seen=None, quality=False):
    bss = attr(1, bytes.fromhex(mac.replace(':', ''))) + attr(2, struct.pack('=I', frequency))
    bss += attr(8, b'\x56') if quality else attr(7, struct.pack('=i', signal))
    bss += attr(10, struct.pack('=I', 280)) if seen is None else attr(15, struct.pack('=Q', seen*10**9))
    return packet(39, 2, b'\x22\x01\0\0' + attr(3, struct.pack('=I', index)) + attr(47 | 0x8000, bss), 2)


class SignalMeasurements(unittest.TestCase):
    def setUp(self):
        self.socket = MagicMock()
        self.cancel = Event()
        self.radio = sample().radio
        self.index = patch.object(socket, 'if_nametoindex', return_value=23)
        self.open = patch.object(socket, 'socket')
        self.lookup = self.index.start()
        self.create = self.open.start()
        self.addCleanup(self.index.stop)
        self.addCleanup(self.open.stop)
        self.create.return_value.__enter__.return_value = self.socket
        self.responses(reading(), DONE)

    def responses(self, *data, flags=0, peer=(0, 0)):
        self.socket.recvmsg.side_effect = [(msg, [], flags, peer) for msg in (FAMILY, *data)]

    def measurements(self):
        return signal.measured((self.radio,), self.cancel)[0]

    def test_passive_read_and_signed_hundredths_of_dbm(self):
        with patch.object(Network,'_objects',return_value=objects()):
            radio, = Network(self.cancel).read()
        self.assertEqual(radio.points[1].signal,85)
        self.assertEqual(radio.points[1].dbm,-49.75)
        self.assertEqual(radio.points[1].strength('dbm'),'-50 dBm')
        self.assertEqual(radio.points[1].strength('both'),'85% · -50 dBm')
        self.assertIsNone(radio.points[0].dbm)
        self.assertEqual(radio.points[0].strength('dbm'),'— dBm')
        self.assertEqual(radio.identity,self.radio.identity)
        self.lookup.assert_called_once_with('wlan0')
        self.create.assert_called_once_with(socket.AF_NETLINK, socket.SOCK_RAW, 16)
        requests = [call.args for call in self.socket.sendto.call_args_list]
        self.assertEqual([a[1] for a in requests], [(0,0),(0,0)])
        self.assertEqual([a[0][16] for a in requests],[3,32])
        self.assertEqual(struct.unpack_from('=HH', requests[1][0], 4), (39,0x301))
        self.assertEqual(requests[1][0][20:],attr(3,struct.pack('=I',23)))
        self.assertIn(b'nl80211\0', requests[0][0])

    def test_multipart_only_same_radio_frequency_address_and_age(self):
        a,b=self.radio.points
        self.responses(reading(index=50)+reading(frequency=2412), reading(seen=b.seen-11), DONE)
        self.assertEqual(self.measurements(),self.radio)
        self.responses(reading(seen=b.seen)+reading(mac=a.bssid,frequency=a.freq,signal=-6700)+DONE)
        result=self.measurements()
        self.assertEqual([p.dbm for p in result.points],[-67,-49.75])
        self.assertEqual(result.current.strength('both'),'53% · -67 dBm')

    def test_no_estimates_or_partial_malformed_or_stale_results(self):
        for packets in ((reading(quality=True), DONE), (reading(), reading(), DONE), (reading(signal=0), DONE),
                        (reading(signal=900), DONE), (reading(signal=-19999), DONE),
                        (reading(),packet(3,2,bytes(4),16)), (reading(),packet(3,2,struct.pack('=i',-5))),
                        (reading(), packet(2,2,bytes(4))), (reading(),packet(3,7,bytes(4))),
                        (b'bad',), (packet(39,2,b'\x22\0\0\0\x01\0\0\0'),), (reading()[:-1],)):
            self.responses(*packets)
            self.assertEqual(self.measurements(),self.radio)
        self.responses(reading(),DONE,flags=socket.MSG_TRUNC)
        self.assertEqual(self.measurements(),self.radio)
        self.responses(reading(),DONE,peer=(55,0))
        self.assertEqual(self.measurements(),self.radio)
        self.socket.recvmsg.side_effect=TimeoutError()
        self.assertEqual(self.measurements(),self.radio)
        self.lookup.side_effect=PermissionError()
        self.assertEqual(self.measurements(),self.radio)

    def test_avoids_radio_access_on_disabled_empty_or_cancelled_reads(self):
        original=self.radio
        for radio in (replace(original,unavailable='Wi-Fi is off.'),replace(original,points=())):
            self.radio=radio
            self.assertEqual(self.measurements(),radio)
        self.cancel.set()
        self.radio=original
        self.assertEqual(self.measurements(),original)
        self.lookup.assert_not_called()
        self.create.assert_not_called()


class PreferenceAndExport(unittest.TestCase):
    def test_missing_unsupported_and_valid_signal_preferences_roundtrip(self):
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/'settings.json'
            for mode in ('percent','dbm','both'):
                replace(Settings(),wifi_signal=mode).save(file)
                self.assertEqual(Settings.load(file).wifi_signal,mode)
            for invalid in ('bogus',None,[],12):
                file.write_text(json.dumps({'interface':'wlan9','wifi_signal':invalid}))
                restored=Settings.load(file)
                self.assertEqual((restored.interface,restored.wifi_signal),('wlan9','percent'))
            file.write_text('{}')
            self.assertEqual(Settings.load(file).wifi_signal,'percent')

    def test_safe_quoting_lossless_ssid_and_no_profile_or_secrets(self):
        radio=replace(sample().radio,name='-interface')
        names=(b'=1+1',b'+cmd',b'@value',b'-10',b'a,b "c"',b'\x00\xff',b'',b' \t=1\n', '湖畔'.encode())
        points=[replace(radio.points[1],ssid=name,dbm=-50.25,seen=-1) for name in names]
        raw=csv_snapshot(radio,points+[radio.current]).decode('utf-8')
        records=list(csv.DictReader(StringIO(raw)))
        self.assertEqual(len(records),len(names)+1)
        self.assertEqual([row['ssid'] for row in records[:4]],["'=1+1","'+cmd","'@value","'-10"])
        for row,name in zip(records,names):
            self.assertEqual(row['interface'],"'-interface")
            self.assertEqual(row['ssid_hex'],'0x'+name.hex().upper() if name else '')
            self.assertEqual(row['connected'],'no')
            self.assertEqual(row['last_seen_utc'],'')
            self.assertEqual(row['channel'],'36')
            self.assertEqual(row['frequency_mhz'],'5180')
            self.assertEqual(row['max_rate_mbps'],'1201.0')
            self.assertEqual(row['signal_dbm'],'-50.25')
            self.assertEqual(row['signal_percent'],'85')
            self.assertEqual(row['security'],'WPA2')
        self.assertEqual(records[4]['ssid'],'a,b "c"')
        self.assertEqual(records[6]['ssid'],'Hidden network')
        self.assertEqual(records[8]['ssid'],'湖畔')
        self.assertEqual(records[-1]['signal_dbm'],'')
        self.assertEqual(records[-1]['connected'],'yes')
        self.assertTrue(records[-1]['last_seen_utc'].endswith('+00:00'))
        for secret in (radio.profile,radio.path,radio.connection,'Saved profile','password'):
            self.assertNotIn(secret,raw)
        self.assertEqual(len({row['exported_utc'] for row in records}),1)
