from concurrent.futures import Future
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import unittest
from unittest.mock import Mock, patch

from linkwatch.core import Settings, Snapshot
from linkwatch.discovery import (
    Adapter, bind_adapter, default_routes, learn_speed, startup_selection, wireless_rate,
)
from linkwatch.hardware import collect, run_read


class DeviceAuditTests(unittest.TestCase):
    lan = Adapter('eth0', 'lan-device', 'Ethernet', True, False)
    usb = Adapter('eth1', 'usb-device', 'USB Ethernet', True, False)

    def test_absent_legacy_device_recovers_manual_minimum_after_restart(self):
        for threshold in (2500, 0):
            with self.subTest(threshold=threshold), TemporaryDirectory() as directory:
                path = Path(directory) / 'settings.json'
                path.write_text(f'{{"interface": "eth1", "expected_speed": {threshold}}}')
                inventory = {self.lan.name: self.lan}
                current = Snapshot('eth0', 'UP', 1000)
                with patch('linkwatch.discovery.discover', return_value=inventory), \
                     patch('linkwatch.discovery.snapshot', return_value=current), \
                     patch('linkwatch.discovery.default_routes', return_value=set()):
                    settings, _ = startup_selection(Settings.load(path), delay=0)
                self.assertEqual((settings.interface, settings.expected_speed, settings.auto_speed),
                                 ('eth0', 1000, True))
                settings.save(path)
                inventory[self.usb.name] = self.usb
                restored = bind_adapter(Settings.load(path), 'eth1', inventory, Snapshot('eth1', 'UP', 100))
                self.assertEqual((restored.adapter_id, restored.expected_speed, restored.auto_speed),
                                 ('usb-device', threshold, False))
                self.assertNotIn('missing:eth1', restored.speed_profiles)
                replacement = replace(self.usb, identity='different-usb')
                swapped = bind_adapter(restored, 'eth1', {'eth1': replacement}, Snapshot('eth1', 'UP', 100))
                self.assertEqual((swapped.expected_speed, swapped.auto_speed), (100, True))

    def test_settings_for_currently_missing_device_follow_first_attachment(self):
        saved = Settings(interface='eth1', adapter_id='missing:eth1', auto_select=False,
                         expected_speed=5000, auto_speed=False,
                         aliases={'missing:eth1': 'Dock'})
        restored = bind_adapter(saved, 'eth1', {'eth1': self.usb}, Snapshot('eth1', 'UP', 1000))
        self.assertEqual((restored.expected_speed, restored.auto_speed), (5000, False))
        self.assertEqual(restored.aliases, {self.usb.identity: 'Dock'})

    def test_unsupported_speed_cannot_invalidate_saved_settings(self):
        settings = Settings(expected_speed=0)
        for speed in (-1, 2**32 - 1, 1000001):
            with self.subTest(speed=speed):
                self.assertEqual(learn_speed(settings, Snapshot(settings.interface, 'UP', speed)),
                                 settings)

    def test_iw_runs_in_a_stable_locale(self):
        with patch('linkwatch.discovery.subprocess.run') as query:
            query.return_value.returncode = 0
            query.return_value.stdout = 'Connected to example\n\ttx bitrate: 866.7 MBit/s'
            self.assertEqual(wireless_rate('wlp2s0'), 867)
            self.assertEqual(query.call_args.kwargs['env']['LC_ALL'], 'C')

    def test_desktop_tool_paths_are_local_to_the_diagnostic(self):
        with (patch.dict(os.environ, PATH='/usr/bin:.::/custom/bin'),
              patch('subprocess.run') as query):
            query.return_value.returncode = 0
            query.return_value.stdout = ''
            run_read(['ethtool', '-i', 'eth0'])
            wireless_rate('wlan0')
            self.assertEqual(query.call_count, 2)
            for call in query.call_args_list:
                env = call.kwargs['env']
                self.assertEqual(env['PATH'], '/usr/bin:/custom/bin:/usr/sbin:/sbin:/bin')
                self.assertEqual(env['LC_ALL'], 'C')
            self.assertEqual(os.environ['PATH'], '/usr/bin:.::/custom/bin')

    def test_wireless_startup_waits_for_live_rate(self):
        wlan = Adapter('wlan0', 'radio', 'Wireless', True, True)
        with patch('linkwatch.discovery.discover', return_value={wlan.name: wlan}), \
             patch('linkwatch.discovery.snapshot', return_value=Snapshot('wlan0', 'UP', 1000)):
            current, _ = startup_selection(Settings(interface='wlan0', auto_select=False))
        self.assertEqual(current.expected_speed, 0)

    @unittest.skipUnless(find_spec('PySide6'), 'PySide6 required for dashboard sampling')
    def test_wifi_worker_precedes_sysfs_and_rejects_stale_results(self):
        from linkwatch.app import MainWindow

        wifi = Adapter('wlan0', 'radio', 'Wireless', True, True)
        sample = Snapshot(wifi.name, 'UP', 1000, wireless=True)
        for value, expected in [(866, 866), (None, 1000), (OSError('driver error'), 1000)]:
            with self.subTest(value=value):
                first, late, unplugged, fresh = Future(), Future(), Future(), Future()
                state = SimpleNamespace(settings=Settings(interface=wifi.name),
                                        adapters={wifi.name: wifi}, previous=None,
                                        wifi_future=None, wifi_generation=0, wifi_cached=None,
                                        wifi_at=0, wifi_pool=Mock())
                state.name = wifi.name
                state.focus = state  # Exercise the per-adapter Wi-Fi cache.
                state.wifi_pool.submit.side_effect = [first, late, unplugged, fresh]
                with patch('linkwatch.app.snapshot', return_value=sample) as snapshot, \
                     patch('linkwatch.app.time.clock_gettime', return_value=10) as clock:
                    self.assertIsNone(MainWindow.read_current(state).speed)
                    if isinstance(value, Exception):
                        first.set_exception(value)
                        with self.assertLogs('linkwatch', level='ERROR'):
                            self.assertEqual(MainWindow.read_current(state).speed, expected)
                    else:
                        first.set_result(value)
                        self.assertEqual(MainWindow.read_current(state).speed, expected)
                    clock.return_value = 12
                    self.assertEqual(MainWindow.read_current(state).speed, expected)
                    late.set_result(433)
                    clock.return_value = 3600
                    self.assertIsNone(MainWindow.read_current(state).speed)
                    state.previous = sample
                    snapshot.return_value = Snapshot(wifi.name)  # detached before an iw result
                    self.assertEqual(MainWindow.read_current(state).state, 'MISSING')
                    state.previous = snapshot.return_value
                    unplugged.set_result(54)
                    snapshot.return_value = sample
                    self.assertIsNone(MainWindow.read_current(state).speed)
                    fresh.set_result(720)
                    self.assertEqual(MainWindow.read_current(state).speed, 720)

    def test_reject_default_route_does_not_affect_selection(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'route').write_text('Iface Destination Gateway Flags RefCnt Use Metric Mask\n'
                'eth0 00000000 00000000 0201 0 0 0 00000000\n'
                'eth1 00000000 00000000 0001 0 0 0 00000000\n')
            self.assertEqual(default_routes(path / 'route', path / 'absent'), {'eth1'})

    def test_usb_power_telemetry_is_labelled_without_pcie(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'eth1' / 'device'
            (target / 'power').mkdir(parents=True)
            (target / 'power' / 'runtime_status').write_text('active')
            (target / 'subsystem').symlink_to('/sys/bus/usb')
            with patch('linkwatch.hardware.run_read', return_value=('', 'unavailable')):
                hw = collect('eth1', root=root)
            self.assertNotIn('PCIe power/runtime_status', hw.info)
            self.assertEqual(hw.info['Runtime power status'], 'active')
