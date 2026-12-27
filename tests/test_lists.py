"""Offline list validation, bounded refreshes and local observations."""
from dataclasses import replace
from ipaddress import ip_address
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from linkwatch import threats
from linkwatch.activity import Row
from linkwatch.core import Settings
from linkwatch.firewall import FirewallError
from linkwatch.list_sources import (CustomList, MAX_LISTS, MAX_TEXT, import_text, public_url,
                                   validate_lists)
from test_activity import example, sample

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from linkwatch import threatwatch
except ModuleNotFoundError as exc:
    if exc.name != 'PySide6':
        raise
    QApplication = None


def parse(kind, text):
    item = CustomList('Example', kind, text=text)
    return threats.parse_custom(item, text.encode('utf-8'))


URL = 'https://lists.example/list.txt'


class Sources(unittest.TestCase):
    def test_ip_ranges_mapped_addresses_and_boundaries(self):
        feed = parse('ips', '# Locations\n::ffff:192.0.2.3\n192.0.2.3\n203.0.113.8/29\n'
                     '203.0.113.16/28\n203.0.113.16/30\n2001:db8::/48\n::ffff:198.51.100.0/120')
        self.assertEqual(len(feed.entries), 6)
        for address in ('192.0.2.3', '203.0.113.8', '203.0.113.31', '198.51.100.255', '2001:db8::1'):
            self.assertTrue(feed.contains_ip(ip_address(address)))
        for address in ('192.0.2.4', '203.0.113.7', '203.0.113.32', '2001:db8:1::1', '::1'):
            self.assertFalse(feed.contains_ip(ip_address(address)))
        self.assertTrue(parse('ips', '::/0').contains_ip(ip_address('ffff::1')))
        self.assertTrue(feed.usable(time.time() + 90 * 86400))

    def test_host_formats_and_app_fragments(self):
        hosts = parse('domains', '\ufeff! Title\r\n0.0.0.0\ta.example b.example  # detail\n*.Bücher.example.\n'
                      '||listed.example^\nprinter\n::1 example.test')
        for name in ('a.example', 'B.EXAMPLE.', 'b.bücher.example', 'www.listed.example', 'printer', 'example.test'):
            self.assertTrue(threats.listed(name, hosts.entries))
        for name in ('a.example.com', 'notlisted.example', 'new.printer', '127.0.0.1'):
            self.assertFalse(threats.listed(name, hosts.entries))
        apps = parse('apps', 'WaterFox\nweb-helper\nwaterfox\n"Web Content"\neditor++\norg.app')
        self.assertEqual(apps.entries, {'waterfox', 'web-helper', 'web content', 'editor++', 'org.app'})

    def test_reject_entire_invalid_list_including_comment_controls(self):
        for kind, first, cases in (
                ('ips', '192.0.2.1', ('203.0.113.19/24', '192.0.2.0/255.255.255.0', '::1%lo', '192.0.2.4:443',
                                      '999.2.3.4', '10', '127.1', '192.0.2.1,198.51.100.1')),
                ('domains', 'example.test', ('https://example.org', 'www.*.example', '1.2.3.4', 'mail@host',
                                              'a..test', 'a_b', 'bad .example', 'a:53', 'foo/bar')),
                ('apps', 'Waterfox', ('this is prose', 'foo.*', '"shell | tool"', 'a && b', '$(cmd)', '../file',
                                       '--', 'a' * 129, 'app;next', '"unclosed name'))):
            for value in (*cases, '<html>not a list</html>', '{"item":"host"}', '#!/bin/sh',
                          'hidden\u202econtrol', 'invisible\u200bname', 'a\x00b', '# \x01', 'a\u2028b', '#'*4097):
                with self.subTest(kind=kind, value=value[:24]), self.assertRaisesRegex(FirewallError, 'line 2'):
                    parse(kind, first + '\n' + value)
            with self.assertRaises(FirewallError):
                parse(kind, '# no entries\n\n')
        with self.assertRaises(FirewallError):
            parse('apps', '\n'.join(f'App{i}' for i in range(33)))
        source = CustomList('Test', 'ips', url=URL)
        for raw in (b'\xff\x01', b'\x7fELF', b'PK\x03\x04', b'', b'x' * (threats.MAX_CUSTOM_BYTES + 1)):
            with self.assertRaises(FirewallError):
                threats.parse_custom(source, raw)
        with patch.object(threats, 'MAX_CUSTOM_ENTRIES', 1), self.assertRaises(FirewallError):
            parse('ips', '192.0.2.1\n192.0.2.2')

    def test_settings_storage_private_limits_and_separate_switches(self):
        items = (CustomList('Office', 'ips', text='192.0.2.0/24', enabled=False, trusted=True),
                 CustomList('People', 'domains', url=URL),
                 CustomList('Apps', 'apps', text='waterfox'))
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'prefs.json'
            config = Settings(custom_lists=items, threat_ips=True, trusted_feeds=('hagezi_ips',))
            config.save(path)
            loaded = Settings.load(path)
            self.assertEqual(loaded.custom_lists, items)
            self.assertTrue(loaded.custom_lists[0].trusted)
            self.assertEqual(loaded.trusted_feeds, ('hagezi_ips',))
            self.assertFalse(loaded.threat_hagezi_ips or loaded.custom_lists[1].trusted)
            self.assertTrue(loaded.domain_checks and loaded.threat_ips)
            self.assertFalse(loaded.firewall_enabled)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(items[0].key, replace(items[0], enabled=True).key)
        self.assertNotEqual(items[1].key, replace(items[1], url=URL + '.v2').key)
        for bad in ((items[0], replace(items[0], name='OFFICE')), (replace(items[0], name='IPsum · level 3'),),
                    tuple(replace(items[0], name=str(i)) for i in range(MAX_LISTS + 1))):
            with self.assertRaises(FirewallError):
                validate_lists(bad)
        for change in ({'name': '<test>\n'}, {'kind': 'other'}, {'enabled': 1}, {'trusted': 1}, {'text': 'a'*(MAX_TEXT + 1)},
                       {'url': URL}, {'text': ''}, {'text': '', 'kind': 'apps', 'url': URL}):
            with self.assertRaises(FirewallError):
                replace(items[0], **change)

    def test_import_is_a_bounded_regular_utf8_copy(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'addresses'
            path.write_bytes(b'\xef\xbb\xbf192.0.2.8')
            self.assertEqual(import_text(path), '192.0.2.8')
            link = path.parent / 'link'
            link.symlink_to(path)
            pipe = path.parent / 'pipe'
            os.mkfifo(pipe)
            for candidate in (path.parent, link, pipe, path.parent / 'missing'):
                with self.assertRaises(FirewallError):
                    import_text(candidate)
            for body in (b'\xff', b'a' * (MAX_TEXT + 1)):
                path.write_bytes(body)
                with self.assertRaises(FirewallError):
                    import_text(path)

    def test_direct_https_only_no_redirect_credentials_query_or_private_host(self):
        self.assertEqual(public_url(URL), ('lists.example', '/list.txt'))
        for raw in ('http://lists.example/file', 'file:///etc/hosts', 'https://127.0.0.1/list',
                    'https://[::1]/host', 'https://host.local/file', 'https://localhost/file',
                    'https://user:pass@lists.example/a', 'https://lists.example:8443/x',
                    'https://host.example//second.example/file', URL + '?key', URL + '#item',
                    URL + '\t', URL + '\r\nx:', 'https://bad.example\\a/file'):
            with self.subTest(raw=raw), self.assertRaises(FirewallError):
                public_url(raw)
        def address(ip):
            return (socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443))

        with patch.object(threats.socket, 'getaddrinfo') as lookup, patch.object(threats.socket, 'socket') as opened:
            client = threats._PublicHTTPS('lists.example', timeout=6)
            for ip in ('127.0.0.1', '192.168.1.1', '169.254.1.1', '0.0.0.0', '224.1.2.3',
                       '::1', 'fe80::1', '::ffff:10.0.0.1', 'fc00::1', 'ff02::1', '100.64.1.2'):
                lookup.return_value = [address('8.8.8.8'), address(ip)]
                with self.subTest(ip=ip), self.assertRaises(FirewallError):
                    client.connect()
            opened.assert_not_called()
            lookup.reset_mock()
            lookup.return_value = [address('8.8.8.8')]
            with patch.object(threats.ssl, 'create_default_context') as context:
                client.connect()
                lookup.assert_called_once_with('lists.example.', 443, type=socket.SOCK_STREAM)
                opened.return_value.connect.assert_called_once_with(('8.8.8.8', 443))
                context.return_value.wrap_socket.assert_called_once_with(opened.return_value, server_hostname='lists.example')

    def test_response_type_size_and_complete_read(self):
        item = CustomList('Public', 'domains', url=URL)
        with patch.object(threats, '_PublicHTTPS') as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status, response.length = 200, None
            headers = {'Content-Type': 'text/plain; charset=utf-8'}
            response.getheader.side_effect = headers.get
            response.read1.side_effect = [b'sample.test', b'']
            self.assertEqual(threats.download(item, Event()), b'sample.test')
            for code, length, mime, encoding in ((302, None, 'text/plain', 'identity'),
                                                  (200, threats.MAX_CUSTOM_BYTES + 1, '', 'identity'),
                                                  (200, None, 'text/html', 'identity'),
                                                  (200, None, 'text/plain', 'gzip')):
                response.status, response.length = code, length
                headers.update({'Content-Type': mime, 'Content-Encoding': encoding})
                with self.assertRaises(FirewallError):
                    threats.download(item, Event())
            self.assertEqual(response.read1.call_count, 2)
            self.assertEqual(connection.return_value.close.call_count, 5)

    def test_failed_refresh_never_publishes_partial_results_or_extends_expiry(self):
        item = CustomList('Checked', 'ips', url=URL)
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            stop = Event()
            fetch = Mock(return_value=b'192.0.2.2\n')
            def read():
                return threats.load(item.key, stop, True, source=item, directory=folder, fetch=fetch)
            good = read()
            cache = folder / (item.key + '.txt')
            body, modified = cache.read_bytes(), cache.stat().st_mtime
            fetch.return_value = b'192.0.2.7\n<html>error</html>'
            failed = read()
            self.assertEqual(failed.entries, good.entries)
            self.assertIn('line 2', failed.note)
            self.assertEqual((cache.read_bytes(), cache.stat().st_mtime), (body, modified))
            os.utime(cache, (1, 1))
            self.assertFalse(read().entries)
            fetch.side_effect = lambda *_: stop.set() or b'192.0.2.7'
            with self.assertRaises(FirewallError):
                read()
            self.assertEqual(cache.read_bytes(), body)
            threats.forget_cache(item, directory=folder)
            self.assertFalse(cache.exists())


@unittest.skipIf(QApplication is None, 'Requires PySide6')
class ListUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def wait(self, active):
        for _ in range(200):
            self.qt.processEvents()
            if not active():
                return
            QTest.qWait(10)
        self.fail('List operation still pending')

    def prefs(self, config, parent=None):
        from PySide6.QtCore import QEvent
        from linkwatch.core import Snapshot
        from linkwatch.preferences import SettingsDialog
        with patch('linkwatch.preferences.autostart_enabled', return_value=False):
            dialog = SettingsDialog(config, parent, {}, lambda: Snapshot(config.interface))
        dialog.sections.setCurrentRow(dialog.lists_index)
        dialog.show()
        self.qt.processEvents()
        if parent is None:
            self.addCleanup(self.qt.sendPostedEvents, None, QEvent.Type.DeferredDelete)
            self.addCleanup(dialog.deleteLater)
            self.addCleanup(dialog.close)
        return dialog

    def test_invalid_paste_and_import_do_not_replace_existing_draft(self):
        from PySide6.QtCore import QMimeData
        from linkwatch.list_editor import ListEditor
        from PySide6.QtWidgets import QMessageBox
        dialog = self.prefs(Settings())
        item = CustomList('Addresses', 'ips', text='192.0.2.2')
        editor = ListEditor(dialog, (), item)
        editor.show()
        self.qt.processEvents()
        editor.entries.selectAll()
        data = QMimeData()
        data.setText('192.0.2.8\n<html>file</html>')
        editor.entries.insertFromMimeData(data)
        self.wait(editor.validation.isActive)
        self.assertEqual(editor.entries.toPlainText(), item.text)
        self.assertIn('line 2', editor.problem.text())
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'untrusted.txt'
            with (patch('linkwatch.list_editor.QFileDialog.getOpenFileName', return_value=(str(path), '')),
                  patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as prompt):
                path.write_bytes(b'192.0.2.5\n\x00null')
                editor.browse.click()
                self.wait(editor.validation.isActive)
                self.assertEqual(editor.entries.toPlainText(), item.text)
                prompt.assert_not_called()
                path.write_bytes(b'192.0.2.3\n198.51.100.0/24')
                editor.browse.click()
                self.wait(editor.validation.isActive)
                self.assertEqual(editor.entries.toPlainText(), path.read_text())
                prompt.assert_called_once()
        editor.entries.selectAll()
        data.setText('192.0.2.10\r\n2001:db8::1')
        editor.entries.insertFromMimeData(data)
        self.wait(editor.validation.isActive)
        self.assertEqual(editor.entries.toPlainText(), '192.0.2.10\n2001:db8::1')
        self.assertIn('2 unique entries', editor.problem.text())
        editor.entries.undo()
        self.assertIn('198.51.100.0/24', editor.entries.toPlainText())
        editor.entries.setPlainText('192.0.2.4\n199.501.1.1')
        editor.save.click()
        self.wait(editor.validation.isActive)
        self.assertTrue(editor.isVisible())
        self.assertIsNone(editor.item)
        self.assertIn('line 2', editor.problem.text())
        editor.entries.setPlainText('192.0.2.4')
        editor.save.click()
        self.wait(editor.validation.isActive)
        self.assertEqual(editor.item, replace(item, text='192.0.2.4'))
        self.assertFalse(dialog.settings().custom_lists)

    def test_url_preview_checks_but_does_not_activate_or_cache(self):
        from linkwatch.list_editor import ListEditor
        dialog = self.prefs(Settings())
        editor = ListEditor(dialog, ())
        editor.show()
        editor.kind.setCurrentIndex(editor.kind.findData('domains'))
        editor.source.setCurrentIndex(1)
        editor.name.setText('Example')
        editor.url.setText('file:///private')
        with patch('linkwatch.list_editor.download', return_value=b'bad url') as fetch, patch.object(threats, '_save') as saved:
            editor.save.click()
            self.assertTrue(editor.isVisible())
            fetch.assert_not_called()
            editor.url.setText(URL)
            editor.check.click()
            self.wait(editor.validation.isActive)
            self.assertIn('line 1', editor.problem.text())
            self.assertIsNone(editor.item)
            fetch.return_value = b'example.test\nexample.test\n'
            editor.check.click()
            self.wait(editor.validation.isActive)
            self.assertIn('1 unique entry', editor.problem.text())
            self.assertEqual(fetch.call_count, 2)
            self.assertFalse(editor.entries.toPlainText())
            editor.kind.setCurrentIndex(editor.kind.findData('apps'))
            self.assertFalse(editor.source.isEnabled() or editor.url.isVisible())
            editor.reject()
            self.assertFalse(dialog.settings().custom_lists)
            saved.assert_not_called()

    def test_add_edit_delete_offline_and_cancel(self):
        from PySide6.QtWidgets import QDialog, QMessageBox
        from linkwatch.list_editor import ListEditor
        first = CustomList('Team', 'domains', text='team.example')
        renamed = replace(first, name='QA')
        original = Settings(custom_lists=(first,), theme='The Developer')
        dialog = self.prefs(original)
        self.assertFalse(dialog.module.isChecked())
        dialog.feed_domains.click()
        self.assertTrue(dialog.settings().threat_domains)
        dialog.list_rows[first.key][0].click()
        self.assertEqual(dialog.settings().custom_lists, (replace(first, enabled=False),))
        self.assertFalse(dialog.refresh_all.isEnabled())
        editor = ListEditor(dialog, (first,))
        editor.show()
        editor.name.setText('team')
        editor.entries.setPlainText('192.0.2.3')
        editor.save.click()
        self.assertIn('unique', editor.problem.text())
        editor.reject()
        def edit(widget):
            widget.item = renamed
            return QDialog.DialogCode.Accepted
        with patch.object(ListEditor, 'exec', edit):
            dialog._edit_list(first)
        self.assertEqual(dialog.settings().custom_lists, (renamed,))
        dialog.restore_defaults()
        self.assertEqual(dialog.settings().custom_lists, (replace(renamed, enabled=False),))
        self.assertFalse(dialog.settings().threat_domains)
        def remove(widget):
            widget._delete()
            return widget.result()
        with patch.object(ListEditor, 'exec', remove), patch.object(
                QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            dialog._edit_list(renamed)
        self.assertFalse(dialog.settings().custom_lists)
        with patch.object(ListEditor, 'exec', edit):
            dialog.add_list.click()
        self.assertEqual(dialog.settings().custom_lists, (renamed,))
        dialog.reject()
        self.assertEqual(original.custom_lists, (first,))

    def test_shared_lists_work_with_firewall_disabled_and_only_refresh_saved_selections(self):
        from test_multimonitor import dashboard, settings
        item = CustomList('My networks', 'ips', text='203.0.113.0/24')
        apps = CustomList('Selected apps', 'apps', text='owSE')
        dns = CustomList('My hostnames', 'domains', text='blocked.example')
        original = replace(settings(), custom_lists=(item, apps, dns), firewall_enabled=False, activity_mode='visible')
        with (patch.object(threatwatch, 'inspect') as inspect, patch.object(threatwatch, '_local_cache', return_value={}),
              patch.object(threatwatch, 'load', wraps=threats.load) as loader, dashboard(self.qt, original) as env):
            w = env.window
            watch = w.firewall_page.watch
            self.wait(lambda: watch.busy)
            inspect.assert_not_called()
            self.assertEqual(loader.call_count, 3)
            sock = example()
            watch.reverse(str(sock.peer.ip), 'test.blocked.example')
            watch.observe(sample(sock))
            self.assertTrue(watch.history)
            self.assertIn('My networks', watch.history[0].source)
            self.assertIn('Selected apps', watch.history[0].source)
            matched, _ = watch.current((Row(0, sock, 1, 1),))
            self.assertTrue(matched[id(sock)].domain and matched[id(sock)].direct)
            self.assertFalse(watch.current((Row(0, sock, 1, 1, stale=True),))[0])
            loader.reset_mock()
            dialog = self.prefs(original, w)
            dialog.list_rows[apps.key][0].click()
            dialog.list_rows[item.key][1].click()
            self.wait(lambda: watch.busy)
            self.assertEqual(loader.call_count, 1)
            self.assertEqual(loader.call_args.args[0], item.key)
            self.assertTrue(loader.call_args.args[2])
            loader.reset_mock()
            dialog.refresh_all.click()
            self.wait(lambda: watch.busy)
            self.assertEqual({call.args[0] for call in loader.call_args_list}, {item.key, dns.key})
            dialog.reject()
            self.qt.processEvents()
            self.qt.sendPostedEvents()
            with patch.object(w, 'open_preferences') as preferences:
                w.activity.lists_button.click()
                preferences.assert_called_once_with(lists=True)
                preferences.reset_mock()
                w.firewall_page.lists_button.click()
                preferences.assert_called_once_with(lists=True)
            watch.configure(replace(original, custom_lists=(apps,)))
            self.wait(lambda: watch.busy)
            listener = replace(sock, state=10, peer=None)
            other = replace(sock, owners=(), owner_status='Browser')
            rows = tuple(Row(i, s, 1, 1) for i, s in enumerate((sock, listener, other)))
            matched, _ = watch.current(rows)
            self.assertEqual(set(matched), {id(sock), id(listener)})
            self.assertTrue(all(hit.application for hit in matched.values()))
            watch.configure(replace(original, activity_mode='off'))
            self.assertFalse(watch.selected or watch.history or watch.feeds)
            inspect.assert_not_called()

    def test_trust_is_independent_of_enabling_and_reversible_before_save(self):
        item = CustomList('Office', 'ips', text='192.0.2.2', enabled=False, trusted=True)
        original = Settings(custom_lists=(item,), trusted_feeds=('domains',))
        dialog = self.prefs(original)
        self.assertIs(dialog.list_purpose['domains'].currentData(), True)
        self.assertIs(dialog.list_purpose[item.key].currentData(), True)
        dialog.list_purpose['domains'].setCurrentIndex(0)
        dialog.list_purpose['ips'].setCurrentIndex(1)
        dialog.list_purpose[item.key].setCurrentIndex(0)
        staged = dialog.settings()
        self.assertEqual(staged.trusted_feeds, ('ips',))
        self.assertFalse(staged.custom_lists[0].trusted or staged.threat_ips or staged.custom_lists[0].enabled)
        dialog.reject()
        self.assertTrue(original.custom_lists[0].trusted)
        self.assertEqual(original.trusted_feeds, ('domains',))

    def test_trusted_watch_and_shared_owner_conflict(self):
        watch = threatwatch.ThreatWatch(None)
        self.addCleanup(watch.stop)
        alerts = []
        watch.alert.connect(lambda *args: alerts.append(args))
        trusted = CustomList('Team', 'ips', text='203.0.113.0/24', trusted=True)
        watched = CustomList('Check', 'apps', text='client')
        watch.configure(Settings(custom_lists=(trusted, watched)))
        self.wait(lambda: watch.busy)
        sock = example()
        def finding(item):
            watch.observe(sample(item))
            hits, _ = watch.current((Row(0, item, 1, 1),))
            return hits[id(item)]
        hit = finding(sock)
        self.assertTrue(hit.trusted)
        self.assertIn('Trusted', hit.details)
        self.assertFalse(watch.history or alerts)
        other = replace(sock.owners[0], name='NewClient', pid=43)
        mixed = replace(sock, owners=(*sock.owners, other))
        hit = finding(mixed)
        self.assertFalse(hit.trusted)
        self.assertEqual(hit.rating, 'conflict')
        self.assertIn('NewClient', hit.details)
        self.assertIn('Conflicting lists', watch.history[0].source)
        watch.configure(Settings(custom_lists=(replace(trusted, enabled=False), watched)))
        self.wait(lambda: watch.busy)
        self.assertEqual(finding(mixed).rating, 'watch')
        self.assertNotIn(trusted.key, watch.selected)

    def test_both_domain_names_retained_until_their_individual_expiry(self):
        watch = threatwatch.ThreatWatch(None)
        self.addCleanup(watch.stop)
        trusted = CustomList('Home', 'domains', text='home.example', trusted=True)
        check = CustomList('Check', 'domains', text='other.example')
        watch.configure(Settings(custom_lists=(trusted, check)))
        self.wait(lambda: watch.busy)
        sock = example()
        now = threatwatch._boot_time()
        def record(name, ttl):
            return {'until': int((now + ttl)*1_000_000), 'rrs': [
                {'rr': {'key': {'name': name}, 'address': list(sock.peer.ip.packed)}}]}
        for order in ((record('other.example', 10), record('home.example', 40)),
                      (record('home.example', 40), record('other.example', 10))):
            watch.names = threats.cache_matches(json.dumps([{'protocol': 'dns', 'cache': order}]),
                                                {'home.example', 'other.example'}, now)
            rows = (Row(0, sock, 1, 1),)
            hits, ttl = watch.current(rows)
            self.assertEqual(hits[id(sock)].rating, 'conflict')
            self.assertEqual(hits[id(sock)].indicator, 'other.example')
            self.assertLessEqual(ttl, 10)
            with patch.object(threatwatch, '_boot_time', return_value=now + 12):
                self.assertTrue(watch.current(rows)[0][id(sock)].trusted)
            with patch.object(threatwatch, '_boot_time', return_value=now + 42):
                self.assertFalse(watch.current(rows)[0])

    def test_stale_refresh_cannot_restore_removed_source(self):
        watch = threatwatch.ThreatWatch(None)
        self.addCleanup(watch.stop)
        release, started = Event(), Event()
        self.addCleanup(release.set)
        old = CustomList('Test', 'ips', text='192.0.2.5')
        new = replace(old, text='192.0.2.6')
        def load(*args, source=None, **kwargs):
            if source == old:
                started.set()
                release.wait(3)
            return parse('ips', source.text)
        with patch.object(threatwatch, 'load', side_effect=load):
            watch.configure(Settings(custom_lists=(old,)))
            self.assertTrue(started.wait(1))
            watch.configure(Settings(custom_lists=(new,)))
            release.set()
            self.wait(lambda: watch.busy)
            self.assertEqual(watch.feeds[new.key].entries, {ip_address('192.0.2.6')})
            watch.configure(Settings(custom_lists=()))
            self.assertNotIn(new.key, watch.requests)
            self.assertFalse(watch.selected or watch.feeds or watch.history)
