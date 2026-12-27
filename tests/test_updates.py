"""AppImage update protocol, package identity and safe replacement tests."""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, call, patch

from linkwatch.core import Settings, VERSION

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packaging/updater'))
import installation
import releases
import supervisor
from releases import UpdateError
sys.path.pop(0)
import sign_updates


class SettingsTests(unittest.TestCase):
    def test_automatic_update_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'settings.json'
            config.write_text('{}')
            old = Settings.load(config)
            self.assertTrue(old.automatic_updates)
            self.assertFalse(old.include_prereleases)
            self.assertEqual(old.update_interval_hours, 6)
            replace(old, automatic_updates=False, include_prereleases=True).save(config)
            self.assertFalse(Settings.load(config).automatic_updates)
            self.assertTrue(Settings.load(config).include_prereleases)
            for name in ('automatic_updates', 'include_prereleases'):
                config.write_text(json.dumps({name: 'no'}))
                with self.assertRaises(ValueError):
                    Settings.load(config)

    def test_update_schedule_migrates_and_only_accepts_supported_whole_hours(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / 'settings.json'
            config.write_text('{"automatic_updates": false}')
            settings = Settings.load(config)
            self.assertFalse(settings.automatic_updates)
            self.assertEqual(settings.update_interval_hours, 6)
            for hours in (0, 1, 6, 12, 24):
                replace(settings, update_interval_hours=hours).save(config)
                saved = Settings.load(config)
                self.assertEqual(saved.update_interval_hours, hours)
                self.assertFalse(saved.automatic_updates)
            for hours in (False, True, -1, 2, 6.0, '6', None, 25, 2**40):
                config.write_text(json.dumps({'update_interval_hours': hours}))
                with self.subTest(hours=hours), self.assertRaises(ValueError):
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
                        channel='stable', tag='release-2.0.10', expires=int(time.time()) + 300, targets=[self.target])

    def sign(self, raw):
        file = self.folder / 'manifest'
        file.write_bytes(raw)
        return subprocess.check_output(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', self.private, '-in', file])

    def release(self):
        raw = json.dumps(self.doc).encode()
        signature = self.sign(raw)
        return releases.authenticate(raw, signature, self.key, self.edition), raw, signature

    @contextmanager
    def release_clock(self):
        # Only record updater retries. subprocess can sleep while waiting for OpenSSL.
        with patch.object(releases, 'time', wraps=time) as clock:
            clock.sleep.return_value = None
            yield clock

    def test_numerical_version_and_latest_download(self):
        item, _, _ = self.release()
        self.assertGreater(item.number, releases.order('2.0.9', 25))
        self.assertLess(item.number, releases.order('2.0.10', 2))
        self.assertEqual(item.url, 'https://github.com/iruixos/LinkWatch/releases/latest/download/'
                                   'LinkWatch-2.0.10-x86_64-system-qt.AppImage')

    def test_portable_uses_private_verifier_without_changing_other_processes(self):
        raw, signature = self.pair('1.1.0-beta.7')
        private = self.folder / '_internal'
        private.mkdir()
        verifier = self.folder / 'openssl'
        verifier.symlink_to(shutil.which('openssl'))
        with (patch.object(sys, 'frozen', True, create=True),
              patch.object(sys, '_MEIPASS', str(private), create=True),
              patch.dict(os.environ, LD_LIBRARY_PATH='/example/original'),
              patch('releases.subprocess.run', wraps=subprocess.run) as run):
            releases.verify_signature(raw, signature, self.key)
            self.assertEqual(run.call_args.args[0][0], verifier)
            self.assertEqual(run.call_args.kwargs['env']['LD_LIBRARY_PATH'], str(private))
            self.assertEqual(os.environ['LD_LIBRARY_PATH'], '/example/original')
            with self.assertRaisesRegex(UpdateError, '^signature$'):
                releases.verify_signature(raw + b' ', signature, self.key)
            verifier.unlink()
            with self.assertRaisesRegex(UpdateError, '^openssl$'):
                releases.verify_signature(raw, signature, self.key)
            self.assertEqual(installation.clean_env()['PYINSTALLER_RESET_ENVIRONMENT'], '1')

    def test_portable_respects_host_ca_overrides_and_uses_distribution_bundle(self):
        with (patch.object(sys, 'frozen', True, create=True),
              patch.dict(os.environ, {}, clear=True),
              patch('ssl.get_default_verify_paths') as defaults, patch.object(Path, 'is_file', return_value=True),
              patch('ssl.create_default_context') as context):
            defaults.return_value.cafile = None
            releases.tls_context()
            context.assert_called_once_with(cafile=Path('/etc/ssl/certs/ca-certificates.crt'))
            for name in ('SSL_CERT_FILE', 'SSL_CERT_DIR'):
                with patch.dict(os.environ, {name: '/custom'}):
                    releases.tls_context()
                    context.assert_called_with()
            defaults.return_value.cafile = '/usr/lib/ssl/cert.pem'
            releases.tls_context()
            context.assert_called_with()
        context = releases.tls_context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, releases.ssl.CERT_REQUIRED)

    def test_no_tag_prefix_dependency_or_signed_url_override(self):
        for tag in ('v2.0.10', 'release-2.0.10', 'production', 'build.99', 'brand-xyz'):
            with self.subTest(tag=tag), patch.dict(self.doc, tag=tag):
                self.assertEqual(self.release()[0].url, releases.ROOT + '/latest/download/' + self.target['name'])
        for tag in ('../a', 'foo//bar', 'release-2.0.10/..', '', 'bad?token', '..', '\n', 42, []):
            with self.subTest(tag=tag), patch.dict(self.doc, tag=tag), self.assertRaisesRegex(UpdateError, '^tag$'):
                self.release()
        second = dict(self.target, edition='x86_64-v3', name='LinkWatch-2.0.10-x86_64-v3-r2.AppImage', revision=2)
        with patch.dict(self.doc, targets=[self.target, second], tag='release-2.0.10-r2'):
            self.assertTrue(self.release()[0].url.endswith('/latest/download/' + self.target['name']))

    def test_prerelease_order_and_channel(self):
        versions = ['1.0.0', '1.0.1alpha2', '1.0.1-alpha.10', '1.0.1beta1', '1.0.1-rc.2', '1.0.1', '1.0.10',
                    '1.1.0-beta.9', '1.1.0-beta.10', '1.1.0-rc.1', '1.1.0']
        numbers = [releases.order(v, 1) for v in versions]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertEqual(releases.channel_for(versions[1]), 'preview')
        self.assertEqual(releases.channel_for(versions[-1]), 'stable')
        for bad in ('1.0.0-preview', '1.0.0-rc.0', '1.0.0.rc.2', '1.0.0alpha', '1.0.1-rc.01', '1.0.0-rc.1/'):
            with self.subTest(bad=bad), self.assertRaises(UpdateError):
                releases.order(bad, 1)

    def atom(self, *hrefs):
        entries = ''.join(f'<entry><title>Fake 9.9.9</title><link rel="alternate" href="{href}"/></entry>'
                          for href in hrefs)
        return f'<feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'.encode()

    def test_atom_accepts_only_unique_same_repo_links(self):
        prefix = releases.ROOT + '/tag/'
        raw = self.atom('http://github.com/iruixos/LinkWatch/releases/tag/wrong',
                        'https://github.com/other/repo/releases/tag/test', 'https://elsewhere.invalid/',
                        prefix + '../file', prefix + '%2E%2E%2Fbad', prefix + 'tag?bad', prefix + 'bad#fragment',
                        prefix + 'valid', prefix + 'valid', prefix + 'early%2B1',
                        *(prefix + str(i) for i in range(10)))
        with patch('releases.read_small', return_value=raw) as request:
            tags = releases.atom_tags()
            self.assertEqual(tags, ['valid', 'early+1', '0', '1', '2'])
            request.assert_called_once_with('https://github.com/iruixos/LinkWatch/releases.atom',
                                            releases.ATOM_LIMIT, 'feed', connections=None)
        self.assertIn('/download/early%2B1/', releases.asset_url('file', 'early+1'))
        with self.assertRaises(UpdateError):
            releases.asset_url('file', 'evil/../../bad')

    def test_atom_rejects_bad_xml_and_ignores_html_links(self):
        for raw in (b'<not-a-feed/>', b'\xff', b'<feed>', b'<!DOCTYPE feed>' + self.atom(),
                    b'<!ENTITY x "a">' + self.atom(), self.atom().decode().encode('utf-16')):
            with patch('releases.read_small', return_value=raw), self.assertRaisesRegex(UpdateError, 'feed'):
                releases.atom_tags()
        html = self.atom().replace(b'</feed>', b'<entry><content><link href="' +
                                   (releases.ROOT + '/tag/bad').encode() + b'"/></content></entry></feed>')
        with patch('releases.read_small', return_value=html):
            self.assertEqual(releases.atom_tags(), [])
        with patch('releases.response', return_value=io.BytesIO(b'X' * (releases.ATOM_LIMIT + 1))), \
             self.assertRaises(UpdateError):
            releases.atom_tags()

    def pair(self, version):
        target = dict(self.target, name=self.target['name'].replace('2.0.10', version))
        doc = dict(self.doc, version=version, channel=releases.channel_for(version), targets=[target])
        raw = json.dumps(doc).encode()
        return raw, self.sign(raw)

    def metadata_for(self, stable, /, **tags):
        """Resolve by tag and file, independent of worker start/completion order."""
        def read(leaf, limit, source_tag=None, *, connections):
            self.assertIsInstance(connections, releases.CheckConnections)
            pair = stable if source_tag is None else tags[source_tag]
            self.assertIn((leaf, limit), [(releases.NAME, releases.LIMIT), (releases.NAME + '.sig', 64)])
            if pair is None:
                raise UpdateError('missing' if leaf == releases.NAME else 'signature_missing')
            return pair[leaf.endswith('.sig')]
        return read

    def test_stable_only_does_not_request_atom_or_offer_preview(self):
        pair = self.pair('2.0.11-rc.1')
        with patch('releases.atom_tags') as feed, patch('releases.metadata', side_effect=self.metadata_for(pair)):
            with self.assertRaisesRegex(UpdateError, 'channel'):
                releases.latest(self.key, self.edition)
            feed.assert_not_called()
        with patch('releases.atom_tags') as feed, patch('releases.metadata', side_effect=self.metadata_for(self.pair('2.0.10'))):
            self.assertIsNone(releases.latest(self.key, self.edition)[0].source_tag)
            feed.assert_not_called()

    def test_stable_pair_overlaps_and_waits_for_both_files(self):
        read = self.metadata_for(self.pair('2.0.10'))
        together = threading.Barrier(2, timeout=5)
        signature_read = threading.Event()

        def delayed(leaf, *args, **options):
            data = read(leaf, *args, **options)
            together.wait()
            if leaf == releases.NAME:
                self.assertTrue(signature_read.wait(5))
            else:
                signature_read.set()
            return data

        with patch('releases.metadata', side_effect=delayed) as fetch, patch('releases.atom_tags') as feed:
            result = releases.latest(self.key, self.edition)
            self.assertEqual(result[0].version, '2.0.10')
            self.assertEqual(fetch.call_count, 2)
            feed.assert_not_called()

    def test_stable_rate_limit_overrides_other_failure_without_retries(self):
        for limited in (releases.NAME, releases.NAME + '.sig'):
            def read(leaf, *args, **kwargs):
                raise UpdateError('limited' if leaf == limited else 'offline')

            with (self.subTest(limited=limited), patch('releases.metadata', side_effect=read),
                  patch('releases.atom_tags') as feed, self.release_clock() as clock,
                  self.assertRaisesRegex(UpdateError, '^limited$')):
                releases.latest(self.key, self.edition, include_prereleases=True)
            clock.sleep.assert_not_called()
            feed.assert_not_called()

    def test_parallel_previews_stay_bounded_and_ignore_completion_order(self):
        stable = self.pair('2.0.10')
        winner = self.pair('2.1.0beta4')
        tags = {'slow': winner, 'fast': self.pair('2.1.0beta3'), 'stable': stable,
                'later': self.pair('2.1.0beta2'), 'empty': None}
        read = self.metadata_for(stable, **tags)
        together = threading.Barrier(3, timeout=5)
        fast_finished = threading.Event()
        first_done = threading.Event()
        threads = set()

        def timed(leaf, limit, source_tag=None, **options):
            if source_tag in ('slow', 'fast', 'stable') and leaf == releases.NAME:
                threads.add(threading.current_thread())
                together.wait()
            if source_tag in ('later', 'empty'):
                self.assertTrue(first_done.is_set())
            if source_tag == 'stable':
                self.assertEqual(leaf, releases.NAME)  # Already verified through Latest.
            if source_tag == 'slow':
                self.assertTrue(fast_finished.wait(5))
                if leaf.endswith('.sig'):
                    first_done.set()
            if source_tag == 'fast' and leaf.endswith('.sig'):
                fast_finished.set()
            return read(leaf, limit, source_tag, **options)

        with patch('releases.atom_tags', return_value=list(tags)), patch('releases.metadata', side_effect=timed):
            result = releases.latest(self.key, self.edition, include_prereleases=True)
        self.assertEqual(result[1:], winner)
        self.assertEqual(result[0].source_tag, 'slow')
        self.assertEqual(len(threads), 3)
        for worker in threads - {threading.current_thread()}:
            self.assertTrue(worker.daemon)
            self.assertFalse(worker.is_alive())

    def test_preview_transport_failure_stops_next_batch(self):
        stable = self.pair('2.0.10')
        read = self.metadata_for(stable)
        for failure in ('offline', 'limited'):
            def unavailable(leaf, limit, source_tag=None, **options):
                if source_tag is None:
                    return read(leaf, limit, **options)
                self.assertIn(source_tag, ['first', 'second', 'third'])
                raise UpdateError(failure)

            with (self.subTest(failure=failure), patch('releases.metadata', side_effect=unavailable) as fetch,
                  patch('releases.atom_tags', return_value=['first', 'second', 'third', 'fourth', 'fifth']),
                  self.assertRaisesRegex(UpdateError, '^' + failure + '$')):
                releases.latest(self.key, self.edition, current=releases.order('2.0.10', 1),
                                include_prereleases=True)
            self.assertLessEqual(fetch.call_count, 5)

    def test_thread_limit_falls_back_to_serial_reads(self):
        read = self.metadata_for(self.pair('2.0.10'), test=self.pair('2.1.0beta3'))
        with (patch('releases.metadata', side_effect=read), patch('releases.atom_tags', return_value=['test']),
              patch('threading.Thread.start', side_effect=RuntimeError)):
            result = releases.latest(self.key, self.edition, include_prereleases=True)
        self.assertEqual(result[0].version, '2.1.0beta3')

    def test_picker_latest_first_verified_edition_and_channel_only(self):
        versions = ['1.0.9', '1.0.5', '1.1.0-beta.2', '1.0.10', '1.1.0-beta.1', '1.2.0']
        pairs = [self.pair(v) for v in versions]
        pairs.append((self.pair('1.0.8')[0], bytes(64)))
        with patch.dict(self.doc, expires=1):
            pairs.append(self.pair('1.0.7'))
        with patch.dict(self.target, edition='x86_64-v3',
                        name=self.target['name'].replace(self.edition, 'x86_64-v3')):
            pairs.append(self.pair('1.0.6'))
        for previews in (False, True):
            values = [*self.pair('1.0.10'), *(value for pair in pairs for value in pair)]
            with (patch('releases.metadata', side_effect=values),
                  patch('releases.atom_tags', return_value=[f'tag-{i}' for i in range(len(pairs))]),
                  patch('releases.download') as download):
                choices = releases.version_choices(self.key, self.edition, releases.order('1.1.0-beta.1', 1),
                                                   include_prereleases=previews)
                self.assertIsNone(choices[0].release.source_tag)
                self.assertEqual([(c.release.version, c.prerelease) for c in choices],
                                 [('1.0.10', False)] + ([('1.2.0', True), ('1.1.0-beta.2', True)]
                                                        if previews else []) + [('1.0.9', False)])
                download.assert_not_called()

    def test_first_portable_build_never_offers_a_different_stable_edition(self):
        stable = self.pair('1.0.10')
        current = releases.order('1.1.0-beta.7', 1)
        with patch.dict(self.target, edition='x86_64', name='LinkWatch-2.0.10-x86_64.AppImage'):
            beta = self.pair('1.1.0-beta.7')
            future = self.pair('1.1.0-beta.8')
        for previews in (False, True):
            with (patch('releases.metadata', side_effect=[*stable, *beta]),
                  patch('releases.atom_tags', return_value=['current']),
                  self.assertRaisesRegex(UpdateError, '^edition$')):
                releases.version_choices(self.key, 'x86_64', current, include_prereleases=previews)
        with (patch('releases.metadata', side_effect=[*stable, *beta, *future]),
              patch('releases.atom_tags', return_value=['current', 'future'])):
            choices = releases.version_choices(self.key, 'x86_64', current, include_prereleases=True)
        self.assertEqual([(c.release.version, c.prerelease) for c in choices], [('1.1.0-beta.8', True)])
        self.assertEqual(choices.warning, 'edition')
        with (patch('releases.metadata', side_effect=self.metadata_for(stable, future=future)),
              patch('releases.atom_tags', return_value=['future'])):
            self.assertEqual(releases.latest(self.key, 'x86_64', current=current,
                                             include_prereleases=True)[0].version, '1.1.0-beta.8')

    def test_switch_requires_the_matching_handshake_and_target(self):
        item, _, _ = self.release()
        install = MagicMock(current=releases.order('2.1.0-beta.1', 1), release=item,
                            selected=releases.Choice(item, False))
        request = dict(type='switch', id=item.digest, visible=True)
        for command, allowed in [(dict(request, type='install'), False),
                                 (dict(request, id='d'*64), False), (request, True)]:
            with self.subTest(command=command):
                read, write = os.pipe()
                receive, send = os.pipe()
                with os.fdopen(write, 'w') as stream:
                    print(json.dumps(dict(type='started', version=VERSION)), file=stream)
                    print(json.dumps(command), file=stream)
                session = supervisor.Session((read, send), install, self.info)
                with patch('supervisor.acknowledge'):
                    session.serve()
                with os.fdopen(receive) as stream:
                    response = [json.loads(line) for line in stream]
                self.assertEqual(response[-1]['type'], 'quit' if allowed else 'error')
                self.assertEqual(session.confirmed is not None, allowed)
                self.assertEqual(install.prepare.call_count, int(allowed))
                install.reset_mock()

    def test_picker_feed_failure_allows_verified_latest_and_rejects_changed_selection(self):
        current = releases.order('2.1.0-beta.1', 1)
        with patch('releases.metadata', side_effect=self.pair('2.0.10')), \
             patch('releases.atom_tags', side_effect=UpdateError('feed')), self.release_clock():
            choices = releases.version_choices(self.key, self.edition, current, include_prereleases=True)
        self.assertEqual([c.release.version for c in choices], ['2.0.10'])
        self.assertEqual(choices.warning, 'feed')
        with patch('releases.metadata', side_effect=self.pair('2.0.11')), \
             self.assertRaisesRegex(UpdateError, 'selection'):
            releases.selected_release(self.key, self.edition, choices[0])
        with patch.dict(self.doc, expires=1), patch('releases.metadata', side_effect=self.pair('2.0.10')), \
             self.assertRaisesRegex(UpdateError, 'expired'):
            releases.selected_release(self.key, self.edition, choices[0])
        original = self.pair('2.0.10')
        with patch.dict(self.target, sha256='f' * 64):
            different = self.pair('2.0.10')
        with patch('releases.metadata', side_effect=[*original, *different]), \
             patch('releases.atom_tags', return_value=['duplicate']), self.assertRaisesRegex(UpdateError, 'conflict'):
            releases.version_choices(self.key, self.edition, current, include_prereleases=True)

    def test_picker_recovers_from_transient_feed_and_signature_download_failure(self):
        raw, sig = self.pair('1.0.9')
        files = [*self.pair('1.0.10'), raw, UpdateError('offline'), sig]
        with (patch('releases.metadata', side_effect=files) as read,
              patch('releases.atom_tags', side_effect=[[], ['older']]) as feed, self.release_clock() as clock):
            result = releases.version_choices(self.key, self.edition, releases.order('1.1.0-beta.1', 1),
                                              include_prereleases=True)
        self.assertEqual([c.release.version for c in result], ['1.0.10', '1.0.9'])
        self.assertFalse(result.warning)
        self.assertEqual(feed.call_count, 2)
        self.assertEqual(clock.sleep.call_args_list, [call(0.5), call(0.5)])
        self.assertEqual(read.call_args_list[-1], read.call_args_list[-2])

    def test_picker_one_failed_tag_does_not_hide_later_releases(self):
        current = releases.order('1.1.0-beta.1', 1)
        files = [*self.pair('1.0.10'), UpdateError('offline'), UpdateError('offline'),
                 *self.pair('1.0.8'), *self.pair('1.0.7'), UpdateError('missing')]
        with (patch('releases.metadata', side_effect=files),
              patch('releases.atom_tags', return_value=['timeout', 'other', 'older', 'unsigned']),
              self.release_clock(), patch('releases.download') as download):
            result = releases.version_choices(self.key, self.edition, current, include_prereleases=False)
        self.assertEqual([c.release.version for c in result], ['1.0.10', '1.0.8', '1.0.7'])
        self.assertEqual(result.warning, 'offline')
        download.assert_not_called()

    def test_picker_stops_new_requests_after_rate_limit_or_scan_budget(self):
        stable = self.pair('1.0.10')
        current = releases.order('1.1.0-beta.1', 1)
        for reason in ('limited', 'offline'):
            def slow_feed(limit):
                if reason == 'offline':
                    clock.monotonic.return_value += releases.PICKER_SCAN_SECONDS
                return ['first', 'second']

            with (self.subTest(reason=reason),
                  patch('releases.metadata', side_effect=[*stable, UpdateError(reason)]) as read,
                  patch('releases.atom_tags', side_effect=slow_feed),
                  self.release_clock() as clock):
                clock.monotonic.return_value = 100
                result = releases.version_choices(self.key, self.edition, current, include_prereleases=False)
                self.assertEqual([c.release.version for c in result], ['1.0.10'])
                self.assertEqual(result.warning, reason)
                self.assertEqual(read.call_count, 2 if reason == 'offline' else 3)
                clock.sleep.assert_not_called()

    def test_picker_limits_and_stale_cache_cannot_bypass_filters(self):
        stable = self.pair('1.0.10')
        cache = {}

        def browse(previews, *files, refresh=False):
            with patch('releases.metadata', side_effect=[*stable, *files]):
                return releases.version_choices(self.key, self.edition, releases.order('1.1.0-beta.1', 1),
                                                 include_prereleases=previews, cache=cache, refresh=refresh)
        with (patch('releases.atom_tags', return_value=['new', 'old']) as feed,
              self.release_clock() as clock):
            clock.monotonic.return_value = 100
            first = browse(True, *self.pair('1.1.0-beta.2'), *self.pair('1.0.9'))
            self.assertEqual(len(first), 3)
            # A normal reopen reads Latest and Atom but rechecks saved signed tag pairs locally.
            self.assertEqual(browse(True), first)
            limited = browse(True, UpdateError('limited'), refresh=True)
            self.assertEqual(limited, first)
            self.assertEqual(limited.warning, 'limited')
            feed.side_effect = UpdateError('limited')
            clock.monotonic.return_value = 200
            result = browse(False)
            self.assertEqual([c.release.version for c in result], ['1.0.10', '1.0.9'])
            self.assertEqual(result.warning, 'limited')
            # Reopening never renews a cached manifest's original lifetime.
            clock.monotonic.return_value = 100 + releases.PICKER_CACHE_SECONDS
            self.assertEqual([c.release.version for c in browse(False)], ['1.0.10'])
            self.assertFalse(cache)
            clock.sleep.assert_not_called()

    def test_picker_cache_rechecks_expiry_and_never_masks_bad_or_withdrawn_files(self):
        current = releases.order('1.1.0-beta.1', 1)
        stable = self.pair('1.0.10')
        old = self.pair('1.0.9')
        for failure in ('signature', 'missing', 'expired', 'withdrawn'):
            with self.subTest(failure=failure), patch('releases.atom_tags', return_value=['old']) as feed:
                cache = {}
                with patch('releases.metadata', side_effect=[*stable, *old]):
                    releases.version_choices(self.key, self.edition, current, include_prereleases=False, cache=cache)
                now = int(time.time())
                files = list(stable)
                if failure == 'signature':
                    files.extend([old[0], bytes(64)])
                elif failure == 'missing':
                    files.append(UpdateError('missing'))
                elif failure == 'expired':
                    now = self.doc['expires']
                    with patch.dict(self.doc, expires=now + 30):
                        files = list(self.pair('1.0.10'))
                else:
                    feed.return_value = ['another']
                    files.append(UpdateError('missing'))
                with patch('releases.metadata', side_effect=files), self.release_clock() as clock:
                    clock.time.return_value = now
                    result = releases.version_choices(self.key, self.edition, current, include_prereleases=False,
                                                      cache=cache, refresh=failure != 'expired')
                self.assertEqual([c.release.version for c in result], ['1.0.10'])
                self.assertNotIn('old', cache)
                self.assertEqual(bool(result.warning), failure in ('signature', 'missing'))

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_cached_choice_must_still_match_a_fresh_signed_download(self):
        self.info.update(version='2.1.0-beta.1', channel='preview')
        install = self.installation()
        stable = self.pair('2.0.10')
        with patch.dict(self.target, sha256='a' * 64):
            old = self.pair('2.0.9')
        with (patch('releases.atom_tags', return_value=['old']),
              patch('releases.metadata', side_effect=[*stable, *old, *stable, *self.pair('2.0.8')]),
              patch('installation.download') as download):
            install.list_versions(include_prereleases=False)
            item = install.list_versions(include_prereleases=False)[1].release
            with self.assertRaisesRegex(UpdateError, 'selection'):
                install.select(item.digest, lambda *_: None)
            self.assertFalse(install.version_cache)
            download.assert_not_called()
            self.assertFalse(install.folder.exists())

    def test_beta_label_preview_gate_and_final_version(self):
        version, tag = '1.1.0-beta.7', 'beta-1.1.0-7'
        self.assertEqual(sign_updates.release_label('1.1.0-beta.1', 1), 'beta-1.1.0-1')
        self.assertEqual(sign_updates.release_label(version, 1), tag)
        self.assertEqual(sign_updates.release_label('1.1.0', 1), 'release-1.1.0')
        self.assertEqual(sign_updates.release_label('1.1.0', 2), 'release-1.1.0-r2')
        self.assertLess(releases.order('1.0.10', 1), releases.order(version, 1))
        self.assertLess(releases.order('1.1.0-beta.6', 1), releases.order(version, 1))
        self.assertLess(releases.order(version, 1), releases.order('1.1.0', 1))
        with patch.dict(self.doc, tag=tag):
            preview = self.pair(version)
        stable = self.pair('1.0.10')
        with patch('releases.metadata', side_effect=self.metadata_for(stable)), patch('releases.atom_tags') as feed:
            self.assertEqual(releases.latest(self.key, self.edition)[0].version, '1.0.10')
            feed.assert_not_called()
        with patch('releases.metadata', side_effect=self.metadata_for(preview)), self.assertRaisesRegex(UpdateError, 'channel'):
            releases.latest(self.key, self.edition)
        with patch('releases.metadata', side_effect=self.metadata_for(stable, **{tag:preview})), \
             patch('releases.atom_tags', return_value=[tag]):
            item, _, _ = releases.latest(self.key, self.edition, include_prereleases=True)
            self.assertEqual(item.version, version)
            self.assertIn(f'/download/{tag}/LinkWatch-{version}-', item.url)

    def test_beta_prefers_stable_handoff_before_next_cycle(self):
        stable = self.pair('1.1.0')
        preview = self.pair('1.2.0-beta.1')
        with (patch('releases.metadata', side_effect=self.metadata_for(stable, future=preview)),
              patch('releases.atom_tags', return_value=['future']) as feed):
            item, *_ = releases.latest(self.key, self.edition, include_prereleases=True,
                                       current=releases.order('1.1.0-beta.5', 1))
            self.assertEqual(item.version, '1.1.0')
            feed.assert_not_called()
            # A stable user explicitly joining the beta is still offered the newest preview.
            item, *_ = releases.latest(self.key, self.edition, include_prereleases=True,
                                       current=releases.order('1.0.10', 1))
            self.assertEqual(item.version, '1.2.0-beta.1')
            feed.assert_called_once()

    def test_beta_profile_follows_only_the_updated_image(self):
        env = {'XDG_STATE_HOME': str(self.folder / 'state')}
        live = self.folder / 'LinkWatch.AppImage'
        side = self.folder / 'Beta.AppImage'
        updated = dict(env, LINKWATCH_UPDATE_RESULT='updated', LINKWATCH_UPDATE_ACK='12')
        self.assertFalse(supervisor.in_place_beta(live, env))
        self.assertFalse(supervisor.in_place_beta(side, dict(updated, LINKWATCH_SIDE_BETA='1')))
        self.assertTrue(supervisor.in_place_beta(live, updated))
        self.assertTrue(supervisor.in_place_beta(live, env))
        self.assertFalse(supervisor.in_place_beta(side, env))
        self.assertFalse(supervisor.in_place_beta(live, dict(env, XDG_STATE_HOME=str(self.folder / 'other'))))

    def test_atom_selects_highest_verified_version_not_feed_order(self):
        stable = self.pair('2.0.10')
        early, newest = self.pair('2.0.11-beta.9'), self.pair('2.0.11-rc.1')
        altered = self.pair('9.9.9')[0]
        tags = {'beta': early, 'tampered': (altered, b'x' * 64), 'unrelated-label': newest,
                'old': self.pair('2.0.10-rc.1'), 'empty': None}
        with patch('releases.atom_tags', return_value=list(tags)), \
                patch('releases.metadata', side_effect=self.metadata_for(stable, **tags)):
            item, raw, sig = releases.latest(self.key, self.edition, include_prereleases=True)
        self.assertEqual((raw, sig), newest)
        self.assertEqual(item.version, '2.0.11-rc.1')
        self.assertEqual(item.url, releases.ROOT + '/download/unrelated-label/LinkWatch-2.0.11-rc.1-'
                                   'x86_64-system-qt.AppImage')

    def test_atom_reachability_distinct_from_rate_limit_and_invalid_feed(self):
        for failure in ('offline', 'limited', 'feed'):
            with patch('releases.atom_tags', side_effect=UpdateError(failure)), \
                 patch('releases.metadata', side_effect=self.metadata_for(self.pair('2.0.10'))), \
                 self.assertRaisesRegex(UpdateError, failure):
                releases.latest(self.key, self.edition, include_prereleases=True, current=releases.order('2.0.10', 1))

    def test_atom_optional_on_failure_and_never_replaces_stable_with_older_build(self):
        stable, older = self.pair('2.0.10'), self.pair('2.0.10-rc.2')
        with patch('releases.atom_tags', side_effect=UpdateError('feed')), \
             patch('releases.metadata', side_effect=self.metadata_for(stable)):
            item, _, _ = releases.latest(self.key, self.edition, include_prereleases=True,
                                        current=releases.order('2.0.9', 1))
            self.assertIsNone(item.source_tag)
        with patch('releases.atom_tags', side_effect=UpdateError('feed')), \
             patch('releases.metadata', side_effect=self.metadata_for(stable)), self.assertRaisesRegex(UpdateError, 'feed'):
            releases.latest(self.key, self.edition, include_prereleases=True, current=item.number)
        with patch('releases.atom_tags', return_value=['old']), \
             patch('releases.metadata', side_effect=self.metadata_for(stable, old=older)):
            result = releases.latest(self.key, self.edition, include_prereleases=True)
            self.assertEqual(result[0], item)

    def test_numeric_prerelease_and_missing_stable(self):
        candidate = self.pair('2.0.11')
        with patch('releases.atom_tags', return_value=['candidate']), \
             patch('releases.metadata', side_effect=self.metadata_for(None, candidate=candidate)):
            item, _, _ = releases.latest(self.key, self.edition, include_prereleases=True)
            self.assertEqual(item.source_tag, 'candidate')
            self.assertEqual(item.version, '2.0.11')

    def test_publisher_checks_atom_using_discovered_tag(self):
        item, raw, proof = self.release()
        with patch('sign_updates.atom_tags', return_value=['missing', 'real-name']), \
             patch('sign_updates.metadata', side_effect=[UpdateError('missing'), raw, proof]), \
             patch('sign_updates.download') as fetch, patch('builtins.print'):
            sign_updates.verify_github(raw, proof, [item], prerelease=True)
            self.assertIn('/download/real-name/', fetch.call_args.args[0].url)
        with patch('sign_updates.atom_tags', return_value=['mismatch']), \
             patch('sign_updates.metadata', side_effect=[raw, b'bad']), \
             patch('sign_updates.download') as fetch, self.assertRaisesRegex(UpdateError, 'signature'):
            sign_updates.verify_github(raw, proof, [item], prerelease=True)
        fetch.assert_not_called()

    def test_signature_required_before_parsing(self):
        _, raw, signature = self.release()
        for data, sig in ((raw + b' ', signature), (b'{', signature), (raw, signature[:-1])):
            with self.assertRaises(UpdateError):
                releases.authenticate(data, sig, self.key, self.edition)
        with self.assertRaisesRegex(UpdateError, 'edition'):
            releases.authenticate(raw, signature, self.key, 'x86_64-v3')

    def test_signed_bad_metadata(self):
        for field, value in [('schema', True), ('app', 'Vocum'), ('platform', 'flatpak'),
                             ('tag', '../release-2.0.10'), ('version', '2.0.10alpha2'),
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

    @staticmethod
    def http_reply(data=b'OK', *, redirect=None, close=False, framing=None):
        wire = b'HTTP/1.1 ' + (b'302 Found' if redirect else b'200 OK') + b'\r\n'
        if redirect:
            wire += b'Location: ' + redirect.encode() + b'\r\n'
        if close:
            wire += b'Connection: close\r\n'
        socket = MagicMock()
        framing = framing or f'Content-Length: {len(data)}'.encode()
        socket.makefile.return_value = io.BytesIO(wire + framing + b'\r\n\r\n' + data)
        reply = http.client.HTTPResponse(socket)
        reply.begin()
        return reply

    def test_connections_reused_by_host_for_one_check_only(self):
        origin, assets, next_check = MagicMock(), MagicMock(), MagicMock()
        target = 'https://release-assets.githubusercontent.com/asset'
        origin.getresponse.side_effect = [self.http_reply(b'', redirect=target) for _ in range(2)]
        assets.getresponse.side_effect = [self.http_reply(b'a'), self.http_reply(b'b')]
        next_check.getresponse.return_value = self.http_reply(b'c')
        with patch('http.client.HTTPSConnection', side_effect=[origin, assets, next_check]) as connect:
            with releases.CheckConnections() as pool:
                for expected in (b'a', b'b'):
                    self.assertEqual(releases.metadata(releases.NAME, releases.LIMIT, connections=pool), expected)
                origin.close.assert_not_called()
                assets.close.assert_not_called()
            origin.close.assert_called_once()
            assets.close.assert_called_once()
            with releases.CheckConnections() as fresh:
                self.assertEqual(releases.metadata(releases.NAME, releases.LIMIT, connections=fresh), b'c')
        next_check.close.assert_called_once()
        self.assertEqual([c.args[0] for c in connect.call_args_list],
                         ['github.com', 'release-assets.githubusercontent.com', 'github.com'])
        self.assertIs(connect.call_args_list[0].kwargs['context'], connect.call_args_list[1].kwargs['context'])
        self.assertIsNot(connect.call_args_list[0].kwargs['context'], connect.call_args_list[2].kwargs['context'])

    def test_exhausted_content_length_reuses_connection_even_if_reader_still_open(self):
        first, conn = self.http_reply(), MagicMock()
        conn.getresponse.side_effect = [first, self.http_reply(b'next')]
        # Simulate Python 3.11's read1() even on runtimes that close at length zero.
        with (patch.object(first, 'isclosed', return_value=False),
              patch('http.client.HTTPSConnection', return_value=conn) as connect,
              releases.CheckConnections() as pool):
            self.assertEqual(releases.read_small(releases.ROOT, 5, 'missing', connections=pool), b'OK')
            self.assertTrue(first.closed)
            self.assertEqual(releases.read_small(releases.ROOT, 5, 'missing', connections=pool), b'next')
            connect.assert_called_once()
        conn.close.assert_called_once()

    def test_only_reuse_complete_responses(self):
        chunked = b'Transfer-Encoding: chunked'
        body = b'2\r\nOK\r\n0\r\nX-End: yes\r\n\r\n'
        for case, reply, reads, reusable in (
                ('empty', self.http_reply(b''), [b''], True),
                ('truncated', self.http_reply(b'OK', framing=b'Content-Length: 4'), [b'OK', b''], False),
                ('complete chunked', self.http_reply(body, framing=chunked), [b'OK', b''], True),
                ('unread trailer', self.http_reply(body, framing=chunked), [b'OK'], False)):
            conn = MagicMock()
            conn.getresponse.return_value = reply
            with (self.subTest(case=case), patch('http.client.HTTPSConnection', return_value=conn),
                  releases.CheckConnections() as pool):
                with releases.response(releases.ROOT, 5, connections=pool) as stream:
                    for expected in reads:
                        self.assertEqual(stream.read1(5), expected)
                self.assertEqual(conn.close.called, not reusable)
            conn.close.assert_called_once()

    def test_stale_keepalive_retries_only_before_headers_and_only_once(self):
        for retry_ok in (True, False):
            old, fresh = MagicMock(), MagicMock()
            old.getresponse.side_effect = [self.http_reply(), http.client.RemoteDisconnected()]
            fresh.getresponse.side_effect = [self.http_reply(b'new') if retry_ok else BrokenPipeError()]
            with (self.subTest(retry_ok=retry_ok),
                  patch('http.client.HTTPSConnection', side_effect=[old, fresh]) as connect,
                  releases.CheckConnections() as pool):
                self.assertEqual(releases.read_small(releases.ROOT, 5, 'missing', connections=pool), b'OK')
                if retry_ok:
                    self.assertEqual(releases.read_small(releases.ROOT, 5, 'missing', connections=pool), b'new')
                else:
                    with self.assertRaisesRegex(UpdateError, '^offline$'):
                        releases.read_small(releases.ROOT, 5, 'missing', connections=pool)
                self.assertEqual(connect.call_count, 2)
                self.assertEqual(old.request.call_count, 2)
                self.assertEqual(old.request.call_args, fresh.request.call_args)
            old.close.assert_called_once()
            fresh.close.assert_called_once()

    def test_never_reuse_unread_body_or_close_response(self):
        first, second, third = MagicMock(), MagicMock(), MagicMock()
        first.getresponse.return_value = self.http_reply(b'unread', redirect=releases.ROOT + '/other')
        second.getresponse.return_value = self.http_reply(close=True)
        third.getresponse.return_value = self.http_reply(b'part')
        with (patch('http.client.HTTPSConnection', side_effect=[first, second, third]) as connect,
              releases.CheckConnections() as pool):
            self.assertEqual(releases.read_small(releases.ROOT, 5, 'missing', connections=pool), b'OK')
            with releases.response(releases.ROOT, 5, connections=pool) as reply:
                self.assertEqual(reply.read1(1), b'p')
            self.assertEqual(connect.call_count, 3)
            for conn in (first, second, third):
                conn.close.assert_called_once()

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

    def test_picker_dates_use_publication_time_and_only_valid_rows(self):
        stamp = '2026-12-19T04:01:02Z'
        rows = [dict(tag_name='release-1.0.0', created_at='2025-01-01T00:00:00Z',
                     updated_at='2027-04-01T00:00:00Z', published_at=stamp),
                dict(tag_name='early', prerelease=True, published_at=stamp),
                dict(tag_name='edited', updated_at=stamp), dict(tag_name='draft', draft=True, published_at=stamp),
                dict(tag_name='bad-day', published_at='2026-02-29T00:00:00Z'),
                dict(tag_name='url/path', published_at=stamp), dict(tag_name='bad', published_at=42), None]
        with patch('releases.read_small', return_value=json.dumps(rows).encode()) as request:
            self.assertEqual(releases.publication_dates(), {'release-1.0.0': stamp, 'early': stamp})
            request.assert_called_once_with('https://api.github.com/repos/iruixos/LinkWatch/releases?per_page=30',
                                            2*1024*1024, 'missing')
            for invalid in [b'{}', b'not json', b'\xff', b'[{"a":1,"a":2}]', json.dumps(rows * 4).encode()]:
                request.return_value = invalid
                with self.assertRaises(UpdateError):
                    releases.publication_dates()

    def test_picker_date_cache_is_optional_and_expires(self):
        release = self.release()[0]
        preview = replace(release, version='2.1.0-beta.1', source_tag='preview', digest='f'*64)
        choices = releases.VersionList([releases.Choice(release, False), releases.Choice(preview, True)], '')
        session = supervisor.Session(None, MagicMock(current=releases.order(VERSION, 1)), self.info)
        dates = {release.label: '2026-12-15T02:33:52Z', 'preview': '2026-12-18T11:23:00Z'}
        with (patch('supervisor.publication_dates', return_value=dates) as request,
              patch.object(supervisor, 'time', wraps=time) as clock):
            clock.monotonic.return_value = 10
            self.assertEqual(session.version_rows([], True), [])
            request.assert_not_called()
            rows = session.version_rows(choices, False)
            self.assertEqual([row['published_at'] for row in rows], list(dates.values()))
            self.assertEqual(session.version_rows(choices, False), rows)
            request.assert_called_once()
            request.side_effect = UpdateError('limited')
            clock.monotonic.return_value += 100
            self.assertEqual(session.version_rows(choices, True), rows)
            self.assertEqual(request.call_count, 2)
            clock.monotonic.return_value = 10 + releases.PICKER_CACHE_SECONDS
            choices.warning = 'limited'
            undated = [dict(row, published_at='') for row in rows]
            self.assertEqual(session.version_rows(choices, True), undated)
            self.assertEqual(request.call_count, 2)
            choices.warning = ''
            self.assertEqual(session.version_rows(choices, False), undated)
            self.assertEqual(session.version_rows(choices, False), undated)
            self.assertEqual(request.call_count, 3)

    def test_dates_do_not_expand_allowed_asset_hosts(self):
        with patch('http.client.HTTPSConnection') as connection:
            reply = connection.return_value.getresponse.return_value.__enter__.return_value
            reply.status = 302
            for source, target in [(releases.DATES_URL, releases.ROOT),
                                   (releases.ROOT + '.atom', releases.DATES_URL),
                                   ('https://api.github.com/other', releases.ROOT)]:
                reply.getheader.return_value = target
                with self.assertRaisesRegex(UpdateError, 'redirect'):
                    releases.read_small(source, 1024, 'missing')
            self.assertEqual(connection.call_count, 2)

    def test_missing_file_after_redirect_identifies_the_requested_asset(self):
        item, _, _ = self.release()
        with patch('http.client.HTTPSConnection') as connection:
            redirect, missing = MagicMock(), MagicMock()
            redirect.__enter__.return_value.status = 302
            redirect.__enter__.return_value.getheader.return_value = 'https://release-assets.githubusercontent.com/opaque'
            missing.__enter__.return_value.status = 404
            for query, code in [(lambda: releases.metadata(releases.NAME, releases.LIMIT), 'missing'),
                                (lambda: releases.metadata(releases.NAME + '.sig', 64), 'signature_missing'),
                                (lambda: releases.download(item, io.BytesIO(), lambda *_: None), 'asset_missing')]:
                connection.return_value.getresponse.side_effect = [redirect, missing]
                with self.subTest(code=code), self.assertRaisesRegex(UpdateError, '^' + code + '$'):
                    query()

    def test_check_public_release_uses_local_signed_urls_and_hashes(self):
        item, raw, proof = self.release()
        with patch('releases.response', side_effect=map(io.BytesIO, [raw, proof, self.data])) as get, \
             patch('builtins.print'):
            sign_updates.verify_github(raw, proof, [item])
            self.assertEqual([call.args[0] for call in get.call_args_list], [
                releases.ROOT + '/latest/download/updates-v1.json',
                releases.ROOT + '/latest/download/updates-v1.json.sig', item.url])
        for bodies, message in [([b'wrong'], 'updates-v1.json differs'),
                                ([raw, b'wrong'], 'updates-v1.json.sig differs'),
                                ([raw, proof, b'wrong'], 'latest/download/.*corrupt')]:
            with patch('releases.response', side_effect=map(io.BytesIO, bodies)), \
                 self.assertRaisesRegex(UpdateError, message):
                sign_updates.verify_github(raw, proof, [item])

    def test_refetch_mismatched_metadata_only_once(self):
        item, raw, signature = self.release()
        for last in (signature, b'x' * 64):
            proofs = iter([b'x' * 64, last])
            def fetch(leaf, limit, **kwargs):
                return raw if leaf == releases.NAME else next(proofs)
            with patch('releases.metadata', side_effect=fetch) as get, \
                 self.release_clock() as clock:
                if last == signature:
                    self.assertEqual(releases.latest(self.key, self.edition)[0], item)
                else:
                    with self.assertRaisesRegex(UpdateError, 'signature'):
                        releases.latest(self.key, self.edition)
                self.assertEqual(get.call_count, 4)
                clock.sleep.assert_called_once_with(1)

    def test_reject_damaged_or_excess_data(self):
        item, _, _ = self.release()
        for payload in [self.data[1:], b'X' + self.data[1:], self.data+b'X']:
            with patch('releases.response', return_value=io.BytesIO(payload)), self.assertRaises(UpdateError):
                releases.download(item, io.BytesIO(), lambda *a: None)

    def test_github_repository_not_yet_available(self):
        for previews in (True, False):
            with patch('releases.metadata', side_effect=UpdateError('missing')), \
                    patch('releases.atom_tags', side_effect=UpdateError('feed')), \
                    self.assertRaisesRegex(UpdateError, '^missing$'):
                releases.latest(self.key, self.edition, include_prereleases=previews)

    def test_no_stable_release_does_not_hide_a_bad_preview_signature(self):
        invalid = self.metadata_for(None, **{'release-0.10.0alpha3': (b'bad', bytes(64))})
        with patch('releases.metadata', side_effect=invalid), \
                patch('releases.atom_tags', return_value=['release-0.10.0alpha3']), \
                self.assertRaisesRegex(UpdateError, '^signature$'):
            releases.latest(self.key, self.edition, include_prereleases=True)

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
    def test_selected_downgrade_keeps_replay_protection_and_revalidates(self):
        self.info.update(version='2.1.0-beta.1', channel='preview')
        install = self.installation()
        item, raw, sig = self.release()
        install.reserve()
        saved = {'highest': [*releases.order('2.0.11', 1), 'b'*64],
                 'highest_preview': [*install.current, 'c'*64]}
        install.state = dict(saved)
        install.save()
        with self.fixture_feed(), patch('installation.download') as automatic:
            self.assertIsNone(install.check(lambda *_: None))
            automatic.assert_not_called()
        with (patch('releases.metadata', side_effect=[raw, sig]*4),
              patch('releases.atom_tags', return_value=[]), self.release_clock()):
            with self.assertRaisesRegex(UpdateError, 'selection'):
                install.select(item.digest, lambda *_: None)
            self.assertEqual(install.list_versions(include_prereleases=False)[0].release, item)
            with self.assertRaisesRegex(UpdateError, 'selection'):
                install.select('https://example.invalid/fake', lambda *_: None)
            install.list_versions(include_prereleases=False)
            with self.fixture_feed():
                self.assertEqual(install.select(item.digest, lambda *_: None), item)
        self.assertEqual(install.state, saved)
        self.assertEqual(json.loads(install.state_file.read_text()), saved)
        self.assertEqual(install.selected.release, item)
        self.assertFalse(install.choices)
        with self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.remember(item)
        install.pending.write_bytes(b'tampered')
        with self.assertRaisesRegex(UpdateError, 'corrupt'):
            install.prepare()

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_picker_never_reuses_unverified_or_failed_image(self):
        self.info.update(version='2.1.0')
        install = self.installation()
        item, raw, sig = self.release()
        choice = releases.Choice(item, False)
        install.reserve()
        install.state['failed'] = item.digest
        install.save()
        install.choices[item.digest] = choice
        with patch('releases.metadata', side_effect=[raw, sig]), \
             patch('installation.download') as fetch, self.assertRaisesRegex(UpdateError, 'failed'):
            install.select(item.digest, lambda *_: None)
        fetch.assert_not_called()
        install.state.clear()
        install.save()
        install.choices[item.digest] = choice
        with patch('releases.metadata', side_effect=[raw, sig]), self.fixture_feed(b'broken'), \
             self.assertRaisesRegex(UpdateError, 'corrupt'):
            install.select(item.digest, lambda *_: None)
        self.assertIsNone(install.release)
        self.assertFalse(install.pending.exists())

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
        with patch.dict(self.doc, {'version': '2.0.9', 'tag': 'release-2.0.9'}), \
             patch.dict(self.target, {'name': self.target['name'].replace('2.0.10', '2.0.9')}), \
             self.fixture_feed(), self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.check(lambda *a: None)
        with patch.dict(self.target, {'sha256': 'a' * 64}), self.fixture_feed(), \
             self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.check(lambda *a: None)
        self.assertEqual(install.pending.read_bytes(), self.data)
        self.assertIsNone(install.release)

    @unittest.skipIf(os.getuid() == 0, 'Desktop users only')
    def test_old_stable_record_and_previews_share_replay_protection(self):
        install = self.installation()
        item, _, _ = self.release()
        install.state = {'highest': [2, 0, 9, 1, 'a' * 64]}
        with self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.remember(replace(item, version='2.0.8', source_tag='early'))
        early = replace(item, source_tag='early', version='2.0.11')
        install.remember(early)
        install.remember(item)  # 2.0.10 stable is still eligible after declining 2.0.11.
        with self.assertRaisesRegex(UpdateError, 'downgrade'):
            install.remember(replace(early, source_tag=None, digest='b' * 64))
        install.remember(replace(early, source_tag=None))  # unchanged promotion
        self.assertEqual(install.state['highest'], [*early.number, early.digest])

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
    def test_retry_reclaims_partial_before_space_check_and_reports_target(self):
        install = self.installation()
        install.reserve()
        partial = install.folder / 'partial'
        partial.write_bytes(b'interrupted download')
        usage = shutil.disk_usage
        def space(folder):
            self.assertFalse(partial.exists())
            return usage(folder)
        progress = []
        with self.fixture_feed(), patch('shutil.disk_usage', side_effect=space):
            item = install.check(lambda target, received: progress.append((target, received)))
        self.assertEqual(progress, [(item, 0), (item, len(self.data))])
        self.assertFalse(partial.exists())
        self.assertEqual(install.pending.read_bytes(), self.data)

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
