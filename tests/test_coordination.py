"""Exercise the local preference boundary using only a disposable account."""
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
import fcntl
import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packaging/updater'))
import coordination as api
import supervisor
sys.path.pop(0)

APP = 'LinkWatch'


class Choices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = patch.dict(os.environ, {'XDG_STATE_HOME': tmp.name, 'HOME': tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.install = SimpleNamespace(image=root / 'My app.AppImage', current=(2,), selected=None,
                                       info={'channel': 'stable'}, release=None, choices={})
        self.path = api.state_directory() / (APP.lower() + '.json')
        self.profile = dict(schema=1, generation=1, app=APP, automatic=True, interval=6,
                            include_prereleases=False, holds=[], pause_until=0, linked=True)
        self.msg = dict(type='sync_preferences', preferences=dict(automatic=False, interval=12,
                        include_prereleases=True), generation=1, pause='week', held=True)
        self.applied = 0
        self.install.swap = self.swap

    def swap(self):
        self.applied += 1

    def store(self, data):
        self.path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        tmp = self.path.with_suffix('.new')
        tmp.write_text(json.dumps(data))
        tmp.chmod(0o600)
        os.replace(tmp, self.path)

    def link(self):
        self.store(self.profile)
        return api.Link(APP, self.install)

    def test_unlinked_never_enrolls(self):
        peer = api.Link(APP, self.install)
        self.assertEqual(peer.describe(), {})
        peer.validate_request(dict(type='check', automatic=True))
        self.assertFalse(self.path.parent.exists())
        self.store(dict(self.profile, linked=False))
        self.assertFalse(peer.linked)
        with self.assertRaises(api.UpdateError):
            peer.save(self.msg)

    def test_roundtrip_and_optimistic_concurrency(self):
        a = self.link()
        b = api.Link(APP, self.install)
        with patch('coordination.time.time', return_value=1234567890):
            a.save(self.msg)
        data = json.loads(self.path.read_bytes())
        self.assertEqual(data['generation'], 2)
        self.assertEqual(data['pause_until'], 1234567890 + 7*86400)
        self.assertEqual(data['holds'], [hashlib.sha256(os.fsencode(self.install.image)).hexdigest()])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(api.UpdateError):
            b.save(self.msg)
        self.assertTrue(b.refresh())
        self.assertEqual(a.describe(), b.describe())
        self.assertEqual(a.describe()['preferences'], self.msg['preferences'])
        other = api.Link(APP, SimpleNamespace(image=self.install.image.with_name('other')))
        self.assertFalse(other.held)
        b.save(dict(self.msg, generation=2, held=False, pause='resume'))
        a.refresh()
        self.assertFalse(a.held)
        self.assertEqual(a.describe()['pause_until'], 0)

    def test_strict_data_and_locks(self):
        peer = self.link()
        fd = os.open(self.path.parent, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                peer.save(self.msg)
        finally:
            os.close(fd)
        for invalid in [dict(pause='ten'), dict(generation=True), dict(held=1), dict(app='Other'),
                        dict(preferences=dict(self.msg['preferences'], interval=7)),
                        dict(preferences=dict(self.msg['preferences'], include_prereleases=1))]:
            with self.assertRaises(api.UpdateError):
                peer.save(dict(self.msg, **invalid))
        for invalid in [dict(schema=2), dict(generation=False), dict(app='Other'), dict(pause_until=-1),
                        dict(path='/tmp/path'), dict(holds=['0'*64]*2), dict(automatic=0)]:
            self.store(dict(self.profile, **invalid))
            peer.refresh()
            self.assertTrue(peer.error)
            with self.assertRaises(api.UpdateError):
                peer.validate_request(dict(type='check'))
        self.store(self.profile)
        self.path.write_text('{"schema":1,' + self.path.read_text()[1:])
        peer.refresh()
        self.assertTrue(peer.error)
        self.store(self.profile)
        target = self.path.with_suffix('.other')
        self.path.rename(target)
        self.path.symlink_to(target)
        peer.refresh()
        self.assertTrue(peer.error)
        self.assertEqual(json.loads(target.read_bytes()), self.profile)

    def test_confirmed_downgrade_holds_only_this_copy(self):
        peer = self.link()
        with self.assertRaises(api.UpdateError):
            peer.validate_request(dict(type='check', automatic=True))
        with self.assertRaises(api.UpdateError):
            peer.validate_request(dict(type='versions', include_prereleases=True))
        peer.validate_request(dict(type='check', automatic=False))
        self.install.release = SimpleNamespace(number=(1,), source_tag='release-1.0.0')
        with self.assertRaises(api.UpdateError):
            peer.swap(self.install)
        self.install.selected = SimpleNamespace(prerelease=False)
        peer.swap(self.install)
        self.assertTrue(peer.held)
        self.assertEqual(self.applied, 1)
        with self.assertRaises(api.UpdateError):
            peer.validate_request(dict(type='check'))
        peer.validate_request(dict(type='versions'))
        self.store(dict(self.profile, generation=3))
        with self.assertRaises(api.UpdateError):
            peer.swap(self.install)
        self.assertEqual(self.applied, 1)

    def test_channel_returns_to_stable(self):
        self.profile['include_prereleases'] = True
        peer = self.link()
        self.install.info['channel'] = 'preview'
        self.install.release = SimpleNamespace(number=(3,), source_tag=None)
        peer.swap(self.install)
        self.assertEqual(self.applied, 1)
        self.assertFalse(peer.data['include_prereleases'])
        self.assertFalse(peer.held)
        self.install.release = SimpleNamespace(number=(4,), source_tag='beta-4.0.0-1')
        with self.assertRaises(api.UpdateError):
            peer.swap(self.install)
        self.assertEqual(self.applied, 1)

    def test_calendar_month_and_indefinite(self):
        for a, b in [('2028-01-31T04:30:00', '2028-02-29T04:30:00'),
                     ('2026-12-29T17:10:00', '2027-01-29T17:10:00')]:
            start, end = [int(api.datetime.fromisoformat(t).replace(tzinfo=api.timezone.utc).timestamp())
                          for t in (a, b)]
            self.assertEqual(api.deadline('month', start), end)
        self.assertEqual(api.deadline('indefinite', 42), 1)
        self.assertEqual(api.deadline('resume', 42), 0)

    def test_link_while_open_and_resume(self):
        reader, writer = os.pipe()
        reply, out = os.pipe()
        info = dict(version='1.2.3', revision=1)
        session = supervisor.Session((reader, out), self.install, info)
        worker = threading.Thread(target=session.serve, daemon=True)
        worker.start()
        with os.fdopen(writer, 'wb', buffering=0) as request, os.fdopen(reply, 'rb', buffering=0) as stream:
            def receive():
                self.assertTrue(api.select.select([stream], [], [], 3)[0])
                return json.loads(stream.readline())['verity']
            request.write(json.dumps(dict(type='started', **info)).encode()+b'\n')
            self.assertEqual(receive(), {})
            self.store(dict(self.profile, pause_until=1))
            self.assertEqual(receive()['pause_until'], 1)
            global_file = self.path.with_name('verity.json')
            tmp = global_file.with_suffix('.new')
            tmp.write_text(json.dumps(dict(self.profile, linked=False, app='Verity', pause_all=1)))
            tmp.chmod(0o600)
            tmp.replace(global_file)
            event = receive()
            self.assertEqual(event['pause_all'], 1)
            self.store(dict(self.profile, generation=2, pause_until=0))
            event = receive()
            self.assertEqual((event['pause_all'], event['pause_until']), (1, 0))
            self.store(dict(self.profile, generation=3, linked=False))
            self.assertEqual(receive(), {})
        worker.join(3)
        self.assertFalse(worker.is_alive())

    def test_live_supervisor_revokes_selection_and_writes_choices(self):
        self.store(self.profile)
        read_fd, client = os.pipe()
        reply, write_fd = os.pipe()
        info = dict(version='1.2.3', revision=1)
        session = supervisor.Session((read_fd, write_fd), self.install, info)
        worker = threading.Thread(target=session.serve, daemon=True)
        worker.start()
        with os.fdopen(client, 'wb', buffering=0) as request, os.fdopen(reply, 'rb', buffering=0) as stream:
            def receive():
                self.assertTrue(api.select.select([stream], [], [], 3)[0])
                return json.loads(stream.readline())
            def send(data):
                request.write(json.dumps(data).encode()+b'\n')
                return receive()
            hello = send(dict(type='started', **info))
            self.assertEqual(hello['verity']['generation'], 1)
            saved = send(self.msg)
            self.assertTrue(saved['saved'])
            self.assertTrue(saved['verity']['held'])
            self.assertEqual(send(dict(type='check', automatic=True, verity_generation=2))['code'], 'held')
            self.install.choices['x'] = 'old'
            self.store(dict(self.profile, generation=3))
            event = receive()
            self.assertEqual(event['type'], 'coordination')
            self.assertEqual(event['verity']['generation'], 3)
            self.assertFalse(self.install.choices)
            self.assertTrue(send(self.msg)['conflict'])
            self.assertEqual(self.applied, 0)
        worker.join(3)
        self.assertFalse(worker.is_alive())


if __name__ == '__main__':
    unittest.main()
