import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from linkwatch.traffic import HELPER_MISSING, SECOND, TrafficClassifier


class PipeProcess:
    """A real nonblocking counter pipe with a controllable producer."""
    def __init__(self):
        read_fd, self.write_fd = os.pipe()
        self.stdout = os.fdopen(read_fd, 'rb', buffering=0)
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15

    def wait(self, timeout=None):
        return self.code

    def close(self):
        os.close(self.write_fd)
        self.stdout.close()

    def record(self, now, weight, drops=0, revision=1):
        counters = ' '.join(str(weight * k) for k in range(1, 5))
        os.write(self.write_fd, f'{now} {counters} {drops} {revision}\n'.encode())


class TrafficClassifierTests(unittest.TestCase):
    def setUp(self):
        self.now = 100 * SECOND
        self.clock = patch('linkwatch.traffic.time.monotonic_ns', side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.process = PipeProcess()
        self.addCleanup(self.process.close)
        self.factory = patch('linkwatch.traffic.subprocess.Popen', return_value=self.process)
        self.popen = self.factory.start()
        self.addCleanup(self.factory.stop)
        self.counter = TrafficClassifier()
        self.addCleanup(self.counter.stop)
        self.counter.start('enp6s0')

    def sample(self, weight, **kwargs):
        self.now += SECOND
        self.process.record(self.now, weight, **kwargs)
        return self.counter.sample(1)

    def test_four_series_use_original_monotonic_counter_deltas(self):
        self.assertIsNone(self.sample(99).local)
        reading = self.sample(125099)
        self.assertEqual(reading.local, (1.0, 2.0))
        self.assertEqual(reading.internet, (3.0, 4.0))
        self.assertEqual(self.sample(125099).internet, (0.0, 0.0))

    def test_drop_readdress_reset_and_long_gaps_do_not_publish_rates(self):
        self.sample(0)
        self.assertIn('dropped', self.sample(7, drops=1).status)
        self.assertIn('subnet', self.sample(8, drops=1, revision=2).status)
        self.assertIsNone(self.sample(1, drops=1, revision=2).local)
        self.assertIsNotNone(self.sample(2, drops=1, revision=2).local)
        self.now += 4 * SECOND
        self.assertIsNone(self.sample(1000000, drops=1, revision=2).internet)

    def test_one_minute_graph_uses_heartbeats_and_preserves_drop_history(self):
        self.process.record(self.now, 0)
        self.counter.drain()
        for n in range(1, 61):
            self.now += SECOND
            self.process.record(self.now, 125000 * n)
            self.counter.drain()
        self.assertEqual(self.counter.sample(60).local, (1.0, 2.0))
        self.now += SECOND
        self.process.record(self.now, 0, drops=3)
        self.counter.drain()
        self.now += SECOND
        self.process.record(self.now, 20, drops=3)
        self.assertIn('dropped', self.counter.sample(60).status)

    def test_partial_stale_and_invalid_records_never_become_zero(self):
        os.write(self.process.write_fd, str(self.now).encode())
        self.assertIsNone(self.counter.sample(1).local)
        os.write(self.process.write_fd, b' 1 2 3 4 0 1\n')
        self.assertIsNone(self.counter.sample(1).local)
        os.write(self.process.write_fd, b'invalid\n')
        reading = self.counter.sample(1)
        self.assertIsNone(reading.local)
        self.assertIn('Invalid', reading.status)

    def test_stuck_helper_and_missing_helper_recover_after_delay(self):
        self.now += 4 * SECOND
        self.assertIn('stopped updating', self.counter.sample(1).status)
        self.popen.side_effect = FileNotFoundError()
        self.now += 11 * SECOND
        self.assertEqual(self.counter.sample(1).status, HELPER_MISSING)
        self.counter.sample(1)
        self.assertEqual(self.popen.call_count, 2)
        replacement = PipeProcess()
        self.addCleanup(replacement.close)
        self.popen.side_effect = None
        self.popen.return_value = replacement
        self.now += 11 * SECOND
        self.counter.sample(1)
        replacement.record(self.now, 0)
        self.counter.drain()
        self.now += SECOND
        replacement.record(self.now, 125000)
        self.assertEqual(self.counter.sample(1).internet, (3.0, 4.0))

    def test_permission_exit_is_actionable_and_adapter_reset_closes_old_pipe(self):
        self.process.code = 21
        self.assertIn('capture access', self.counter.sample(1).status)
        self.assertTrue(self.process.stdout.closed)
        self.counter.start('../wrong')
        self.assertEqual(self.popen.call_count, 1)
        self.assertIsNone(self.counter.sample(1).internet)


class NativeCounterTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('cc'), 'native tests require a C compiler')
    def test_compiled_socket_filter_and_address_classifier(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / 'check-native-traffic'
            source = Path(__file__).with_name('traffic_native_fixture.c')
            subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                            str(source), '-o', str(program)], check=True)
            subprocess.run([program], check=True, timeout=5)
