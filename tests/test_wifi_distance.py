"""Distance is a model of observed RSSI. All access points here are synthetic."""
import csv
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from linkwatch.core import Settings
from linkwatch.systemtools import session_time
from linkwatch.wifi_distance import (FOOT, Reference, can_calibrate, display, distance_text,
                                     estimate, nominal, reference_key)
from linkwatch.wifi_export import csv_snapshot
from test_wifi import sample


class DistanceTests(unittest.TestCase):
    def setUp(self):
        self.now = int(session_time())
        self.radio = sample().radio
        self.point = replace(self.radio.points[0], dbm=-65.0, seen=self.now)

    def test_log_distance_calibration_stronger_signal_and_frequency(self):
        p = self.point
        self.assertAlmostEqual(estimate(p, self.now, Reference(-35, 1)), 10)
        self.assertAlmostEqual(estimate(p, self.now, Reference(-65, 2.5)), 2.5)
        self.assertAlmostEqual(estimate(replace(p, dbm=-95), self.now, Reference(-65, 2.5)), 25)
        self.assertLess(estimate(replace(p, dbm=-60), self.now), estimate(p, self.now))
        self.assertAlmostEqual(estimate(replace(p, dbm=nominal(p).dbm), self.now), 1)
        self.assertLess(estimate(replace(p, freq=5180), self.now), estimate(p, self.now))
        self.assertLess(estimate(replace(p, freq=6115), self.now), estimate(replace(p, freq=5180), self.now))
        self.assertEqual(estimate(replace(p, signal=0), self.now), estimate(replace(p, signal=100), self.now))

    def test_never_guess_or_show_stale_measurements(self):
        for point in (replace(self.point, dbm=None), replace(self.point, dbm=0),
                      replace(self.point, dbm=float('nan')), replace(self.point, seen=-1),
                      replace(self.point, freq=58320), replace(self.point, freq=123),
                      replace(self.point, seen=self.now+90), replace(self.point, dbm=-148)):
            self.assertIsNone(estimate(point, self.now))
        self.assertTrue(can_calibrate(self.point, self.now+30))
        self.assertFalse(can_calibrate(self.point, self.now+31))
        self.assertIsNotNone(estimate(self.point, self.now+120))
        self.assertIsNone(estimate(self.point, self.now+121))
        for ref in (Reference(-40, -4), Reference(float('inf'), 1), Reference(-135, 0.1)):
            self.assertIsNone(estimate(self.point, self.now, ref))

    def test_units_round_only_after_conversion(self):
        self.assertEqual(display(10*FOOT, 'm'), '≈ 3 m')
        self.assertEqual(display(10*FOOT, 'ft'), '≈ 10 ft')
        self.assertEqual(distance_text(1, 'ft'), '3.3')
        self.assertEqual(distance_text(25.4, 'ft'), '83')
        self.assertEqual(distance_text(0.2, 'm'), '0.2')
        self.assertEqual(distance_text(164, 'm'), '160')
        self.assertEqual(distance_text(1, 'off'), '')
        self.assertEqual(display(None, 'ft'), '—')

    def test_reference_bound_to_one_radio_bssid_network_and_frequency(self):
        p, r = self.point, self.radio
        identity = reference_key(r, p)
        self.assertEqual(reference_key(r, replace(p, dbm=-72, seen=self.now+4)), identity)
        self.assertNotEqual(reference_key(replace(r, path=r.path+'3'), p), identity)
        self.assertNotEqual(reference_key(replace(r, name='wifi2'), p), identity)
        for change in (dict(bssid=r.points[1].bssid), dict(ssid=b'changed'), dict(freq=2437)):
            self.assertNotEqual(reference_key(r, replace(p, **change)), identity)

    def test_csv_uses_selected_unit_and_distinguishes_missing_calibrated_and_assumed(self):
        p, r = self.point, self.radio
        references = {reference_key(r,p): Reference(p.dbm, 6*FOOT)}
        rows = [p, replace(r.points[1], dbm=-70), replace(p, dbm=None), replace(p, seen=-1)]

        def report(unit):
            return list(csv.DictReader(StringIO(csv_snapshot(r, rows, unit, references).decode('utf-8'))))
        feet = report('ft')
        self.assertEqual([row['distance_basis'] for row in feet], ['calibrated','assumed','',''])
        self.assertEqual([row['distance_unit'] for row in feet], ['ft','ft','',''])
        self.assertEqual(feet[0]['estimated_distance'],'6')
        self.assertEqual(report('m')[0]['estimated_distance'],'1.8')
        self.assertEqual(feet[0]['signal_dbm'],'-65.0')
        self.assertEqual(feet[2]['signal_dbm'],'')
        for row in feet[2:]+report('off'):
            self.assertEqual((row['estimated_distance'],row['distance_unit'],row['distance_basis']), ('','',''))

    def test_preferences_allow_units_without_saving_observations(self):
        with TemporaryDirectory() as folder:
            file = Path(folder)/'settings.json'
            for unit in ('m', 'ft', 'off'):
                replace(Settings(), wifi_distance=unit, wifi_signal='both').save(file)
                saved = Settings.load(file)
                self.assertEqual((saved.wifi_distance,saved.wifi_signal), (unit,'both'))
                self.assertNotIn(self.point.bssid, file.read_text())
            for invalid in ('yd', 123, None, {}, []):
                file.write_text(json.dumps(dict(wifi_distance=invalid,wifi_signal='dbm')))
                saved = Settings.load(file)
                self.assertEqual((saved.wifi_distance,saved.wifi_signal), ('m','dbm'))
            self.assertRaises(ValueError, Settings, wifi_distance='yards')
