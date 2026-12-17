"""AppImage update protocol, package identity and safe replacement tests."""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from linkwatch.core import Settings, VERSION

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packaging/updater'))
import installation
import releases
from releases import UpdateError
sys.path.pop(0)


class SettingsTests(unittest.TestCase):
    def test_automatic_update_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'settings.json'
            config.write_text('{}')
            old = Settings.load(config)
            self.assertTrue(old.automatic_updates)
            replace(old, automatic_updates=False).save(config)
            self.assertFalse(Settings.load(config).automatic_updates)
            config.write_text('{"automatic_updates":"no"}')
            with self.assertRaises(ValueError):
                Settings.load(config)


@unittest.skipUnless(shutil.which('openssl'), 'OpenSSL is required for signed fixture tests')
class ReleaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.key = self.folder / 'public.pem'
        self.private = self.folder / 'private.pem'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'ED25519', '-out', self.private], check=True)
        subprocess.run(['openssl', 'pkey', '-in', self.private, '-pubout', '-out', self.key], check=True)
        self.edition = 'x86_64-system-qt'
        self.info = dict(version=VERSION, revision=1, edition=self.edition, channel='stable',
                         app='LinkWatch', key_sha256='0'*64)
        self.data = b'image' + installation.identity(dict(self.info, version='2.0.10'))
        self.target = dict(edition=self.edition, name='LinkWatch-2.0.10-x86_64-system-qt.AppImage',
                           revision=1, size=len(self.data), sha256=hashlib.sha256(self.data).hexdigest())
        self.doc = dict(schema=1, app='LinkWatch', platform='linux-appimage', version='2.0.10',
                        channel='stable', tag='v2.0.10', expires=int(time.time()) + 300, targets=[self.target])

    def sign(self, raw):
        file = self.folder / 'manifest'
        file.write_bytes(raw)
        return subprocess.check_output(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', self.private, '-in', file])

    def release(self):
        raw = json.dumps(self.doc).encode()
        signature = self.sign(raw)
        return releases.authenticate(raw, signature, self.key, self.edition), raw, signature

    def test_numerical_version_and_tagged_download(self):
        item, _, _ = self.release()
        self.assertGreater(item.number, releases.order('2.0.9', 25))
        self.assertLess(item.number, releases.order('2.0.10', 2))
        self.assertEqual(item.url, 'https://github.com/iruixos/LinkWatch/releases/download/v2.0.10/'
                                   'LinkWatch-2.0.10-x86_64-system-qt.AppImage')

    def test_signature_required_before_parsing(self):
        _, raw, signature = self.release()
        for data, sig in ((raw + b' ', signature), (b'{', signature), (raw, signature[:-1])):
            with self.assertRaises(UpdateError):
                releases.authenticate(data, sig, self.key, self.edition)
        with self.assertRaisesRegex(UpdateError, 'edition'):
            releases.authenticate(raw, signature, self.key, 'x86_64-v3')

    def test_signed_bad_metadata(self):
        for field, value in [('schema', True), ('app', 'Vocum'), ('platform', 'flatpak'),
                             ('tag', '../v2.0.10'), ('version', '2.0.10alpha2'),
                             ('channel', 'preview'), ('expires', 1), ('targets', [self.target]*2)]:
            with self.subTest(field=field), patch.dict(self.doc, {field: value}), self.assertRaises(UpdateError):
                self.release()
        for field, value in [('name', '../update'), ('name', 'https://example.org'), ('size', True),
                             ('sha256', 'a'*63), ('size', releases.MAX_SIZE+1), ('revision', 0)]:
            with self.subTest(field=field), patch.dict(self.target, {field: value}), self.assertRaises(UpdateError):
                self.release()
        duplicate = json.dumps(self.doc).replace('{', '{"schema": 1, ', 1).encode()
        with self.assertRaises(UpdateError):
            releases.authenticate(duplicate, self.sign(duplicate), self.key, self.edition)

    def test_no_untrusted_redirects(self):
        with patch('http.client.HTTPSConnection') as connection:
            reply = connection.return_value.getresponse.return_value.__enter__.return_value
            reply.status = 302
            for target in ['http://github.com/x', 'https://github.com.evil.invalid', 'file:///tmp/x',
                           'https://token@github.com/', '//example.org', '/loop']:
                connection.reset_mock()
                reply.getheader.return_value = target
                with self.subTest(target=target), self.assertRaises(UpdateError):
                    releases.metadata(releases.NAME, releases.LIMIT)
                self.assertLessEqual(connection.call_count, 5)
                self.assertTrue(all(call.args[0] == 'github.com' for call in connection.call_args_list))

    def test_network_failures_and_limits(self):
        with patch('http.client.HTTPSConnection') as connection:
            reply = connection.return_value.getresponse.return_value.__enter__.return_value
            for status, error in ((404, 'missing'), (429, 'limited'), (403, 'limited'), (503, 'offline')):
                reply.status = status
                with self.subTest(status=status), self.assertRaisesRegex(UpdateError, error):
                    releases.metadata(releases.NAME, releases.LIMIT)
            reply.status = 200
            reply.getheader.side_effect = lambda name, default=None: '70000' if name == 'Content-Length' else default
            with self.assertRaises(UpdateError):
                releases.metadata(releases.NAME, releases.LIMIT)
            reply.read1.assert_not_called()
            connection.return_value.request.side_effect = TimeoutError
            with self.assertRaisesRegex(UpdateError, 'offline'):
                releases.metadata(releases.NAME, releases.LIMIT)

    def test_refetch_mismatched_metadata_only_once(self):
        item, raw, signature = self.release()
        for last in (signature, b'x' * 64):
            with patch('releases.metadata', side_effect=[raw, b'x' * 64, raw, last]) as get, \
                 patch('time.sleep') as backoff:
                if last == signature:
                    self.assertEqual(releases.latest(self.key, self.edition)[0], item)
                else:
                    with self.assertRaisesRegex(UpdateError, 'signature'):
                        releases.latest(self.key, self.edition)
                self.assertEqual(get.call_count, 4)
                backoff.assert_called_once()

    def test_reject_damaged_or_excess_data(self):
        item, _, _ = self.release()
        for payload in [self.data[1:], b'X' + self.data[1:], self.data+b'X']:
            with patch('releases.response', return_value=io.BytesIO(payload)), self.assertRaises(UpdateError):
                releases.download(item, io.BytesIO(), lambda *a: None)

    def copy(self):
        image = self.folder / 'renamed.AppImage'
        image.write_bytes(b'old' + installation.identity(self.info))
        image.chmod(0o700)
        return image

    def installation(self, image=None, info=None):
        install = installation.Installation(image or self.copy(), info or self.info, self.key)
        def close():
            for name in ('image_fd', 'parent_fd', 'folder_fd'):
                fd = getattr(install, name, None)
                if fd is not None:
                    os.close(fd)
        self.addCleanup(close)
        return install

    @contextmanager
    def fixture_feed(self, payload=None):
        real_run = subprocess.run
        with patch('installation.latest', return_value=self.release()), \
             patch('releases.response', return_value=io.BytesIO(payload or self.data)), \
             patch('installation.subprocess.run') as runner:
            def probe(args, **kwargs):
                if args[-1] == '--version':
                    return subprocess.CompletedProcess(args, 0, stdout=b'2.0.10\n')
                return real_run(args, **kwargs)
            runner.side_effect = probe
            yield

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_damaged_download_not_executable(self):
        install = self.installation()
        with self.fixture_feed(b'truncated'), self.assertRaisesRegex(UpdateError, 'corrupt'):
            install.check(lambda *a: None)
        self.assertFalse(install.pending.exists())
        self.assertFalse((install.folder / 'partial').exists())
        self.assertIsNone(install.release)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_recheck_pending_before_exit(self):
        install = self.installation()
        old = install.image.read_bytes()
        with self.fixture_feed():
            install.check(lambda *a: None)
        install.pending.write_bytes(b'tampered')
        with self.assertRaisesRegex(UpdateError, 'corrupt'):
            install.prepare()
        self.assertEqual(install.image.read_bytes(), old)
        # A rejected attempt leaves the running copy accessible to other launches.
        self.installation(install.image)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_multiple_sessions_block_restart(self):
        install = self.installation()
        second = self.installation(install.image)
        with self.fixture_feed():
            install.check(lambda *a: None)
        with self.assertRaisesRegex(UpdateError, 'busy'):
            second.reserve()
        with self.assertRaisesRegex(UpdateError, 'busy'):
            install.prepare()
        fcntl.flock(second.image_fd, fcntl.LOCK_UN)
        install.prepare()
        self.assertIn('trial', json.loads(install.state_file.read_text()))

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_previous_signed_release_cannot_be_replayed_or_replaced(self):
        install = self.installation()
        with self.fixture_feed():
            install.check(lambda *a: None)
        with patch.dict(self.doc, {'version': '2.0.9', 'tag': 'v2.0.9'}), \
             patch.dict(self.target, {'name': self.target['name'].replace('2.0.10', '2.0.9')}), \
             self.fixture_feed(), self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.check(lambda *a: None)
        with patch.dict(self.target, {'sha256': 'a' * 64}), self.fixture_feed(), \
             self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.check(lambda *a: None)
        self.assertEqual(install.pending.read_bytes(), self.data)
        self.assertIsNone(install.release)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_interrupted_exchange_reconciles_only_recorded_files(self):
        install = self.installation()
        with self.fixture_feed():
            install.check(lambda *a: None)
        install.prepare()
        install.swap()
        fcntl.flock(install.folder_fd, fcntl.LOCK_UN)
        resumed = self.installation(install.image, dict(self.info, version='2.0.10'))
        old = install.pending.read_bytes()
        resumed.pending.write_bytes(b'unknown file')
        with self.assertRaisesRegex(UpdateError, 'changed'):
            resumed.reserve()
        self.assertIn('trial', json.loads(resumed.state_file.read_text()))
        resumed.pending.write_bytes(old)
        resumed.reserve()
        self.assertNotIn('trial', json.loads(resumed.state_file.read_text()))
        self.assertEqual(install.image.read_bytes(), self.data)
        self.assertEqual(resumed.pending.read_bytes(), old)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_insufficient_space_preserves_previous_image(self):
        install = self.installation()
        old = install.image.read_bytes()
        with self.fixture_feed(), patch('shutil.disk_usage') as usage, self.assertRaisesRegex(UpdateError, 'space'):
            usage.return_value.free = 0
            install.check(lambda *a: None)
        self.assertFalse(install.pending.exists())
        self.assertEqual(install.image.read_bytes(), old)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_recheck_live_after_exit(self):
        install = self.installation()
        with self.fixture_feed():
            install.check(lambda *a: None)
        install.prepare()
        install.image.unlink()
        install.image.write_bytes(b'a different file')
        install.image.chmod(0o700)
        with self.assertRaisesRegex(UpdateError, 'changed'):
            install.swap()
        self.assertEqual(install.image.read_bytes(), b'a different file')

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_no_edition_substitution_or_linked_files(self):
        original = self.copy()
        alias = self.folder / 'alias'
        alias.symlink_to(original)
        with self.assertRaises(UpdateError):
            installation.Installation(alias, self.info, self.key)
        with self.assertRaises(UpdateError):
            installation.Installation(original, dict(self.info, edition='x86_64-v3'), self.key)
        os.link(original, self.folder / 'hard')
        with self.assertRaises(UpdateError):
            installation.Installation(original, self.info, self.key)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_same_or_newer_local_version_does_not_download(self):
        install = self.installation()
        with patch('installation.latest', return_value=self.release()), patch('installation.download') as fetch:
            for local in ('2.0.10', '3.0.0'):
                install.current = releases.order(local, 1)
                self.assertIsNone(install.check(lambda *a: None))
            fetch.assert_not_called()
            self.assertFalse(install.folder.exists())
