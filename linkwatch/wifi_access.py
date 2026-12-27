"""Small NetworkManager client. No root helper, secret retrieval or radio toggle.

Only explicitly requested scans and reviewed operations use mutating methods.
A connection is tied to a device and a specific object from its AP list.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
import pwd
import re

from .systemtools import RequestError, installed, run_system, session_time
from .wifi_signal import measured
from .wifi import (CHANGED, MALFORMED, NM, PROFILE, ROOT, SECURITY, WIFI, WIRELESS,
                   Config, Profile, Target, WifiError, radios, require, saved_profile, valid_path)

OFFLINE = 'NetworkManager is unavailable. Check the system service and access to the system bus.'
STALE = 'The saved profile changed or is no longer available. Review the current settings.'
DENIED = 'NetworkManager declined the request. Check permissions and your desktop authentication agent.'
REFUSED = 'The access point did not connect. Check range, credentials and the desktop Wi-Fi agent.'
NO_CHANGE = 'Change at least one setting before reviewing.'


@dataclass(frozen=True)
class Choice:
    action: str
    target: Target
    profile: Profile | None = None
    config: Config | None = None
    remember: bool = False
    lock: bool = False

    def validate(self, now):
        self.target.check(self.action, self.profile, now)
        require(type(self.remember) is bool and type(self.lock) is bool)
        require(not (self.remember or self.lock) or self.action == 'Connect' and self.profile is None)
        require(self.action != 'Disconnect' or self.profile is None)
        require((self.config is not None) == (self.action == 'Edit'))
        if self.config is not None:
            require(self.config.changes(self.profile.config, self.target.point), NO_CHANGE)


def _new_args(choice):
    """Structured busctl arguments for a personal profile. The desktop supplies secrets."""
    point, radio = choice.target.point, choice.target.radio
    user = pwd.getpwuid(os.getuid()).pw_name
    require(re.fullmatch(r'[^:\s\x00]{1,128}', user) and user.isprintable(),
            'Set up a personal Wi-Fi profile using the system settings.')
    auth = point.new_auth
    require(auth and valid_path(point.path, 'AccessPoint') and valid_path(radio.path, 'Devices'))
    args = ['a{sa{sv}}ooa{sv}', '2' if auth == 'open' else '3',
            'connection', '3', 'type', 's', WIFI, 'autoconnect', 'b', 'false',
            'permissions', 'as', '1', 'user:' + user + ':']
    pin = choice.lock or not choice.remember
    args += [WIFI, '2' if pin else '1', 'ssid', 'ay', str(len(point.ssid)), *map(str, point.ssid)]
    if pin:
        args += ['bssid', 'ay', '6', *map(str, bytes.fromhex(point.bssid.replace(':', '')))]
    if auth != 'open':
        password = auth in ('sae', 'wpa-psk')
        args += [SECURITY, '2' if password else '1', 'key-mgmt', 's', auth]
        if password:
            # Agent-owned on request, otherwise explicitly not saved.
            args += ['psk-flags', 'u', '1' if choice.remember else '2']
    args += [radio.path, point.path, '1', 'persist', 's', 'disk' if choice.remember else 'volatile']
    return tuple(args)


def _tool(name, args, timeout, cancel):
    path = installed(name)
    require(path, f'Wi-Fi needs the system {name} tool. Check the NetworkManager and systemd packages.')
    return run_system([path, *args], timeout=timeout, cancel=cancel)


class Network:
    def __init__(self, cancel):
        self.cancel = cancel

    def _check(self):
        require(not self.cancel.is_set(), 'Request interrupted. Refresh the current connection.')

    def _call(self, path, interface, method, args=(), *, write=False, reason=OFFLINE):
        self._check()
        wait = 35 if write else 4
        cmd = ('--system', '--no-pager', '--json=short', '--auto-start=no', f'--timeout={wait}s',
               '--allow-interactive-authorization=' + ('yes' if write else 'no'),
               'call', NM, path, interface, method, *args)
        code, text = _tool('busctl', cmd, wait + 2, self.cancel)
        if code:
            if any(sub in text.lower() for sub in ('denied', 'permission', 'authorized', 'authoriz', 'authenticat')):
                raise WifiError(DENIED)
            raise WifiError(reason)
        if not text:
            return []
        try:
            result = json.loads(text)
            require(isinstance(result, dict) and isinstance(result.get('data'), list))
            return result['data']
        except (ValueError, RecursionError):
            raise WifiError(MALFORMED) from None

    def _objects(self):
        data = self._call('/org/freedesktop', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects')
        require(len(data) == 1 and isinstance(data[0], dict))
        return data[0]

    def read(self, *, signals=True):
        devices = radios(self._objects())
        return measured(devices, self.cancel) if signals else devices

    @staticmethod
    def _pick(devices, radio):
        item = next((d for d in devices if d.path == radio.path and d.name == radio.name), None)
        require(item, CHANGED)
        return item

    def scan(self, selected):
        current = self._pick(self.read(signals=False), selected)
        require(not current.unavailable, current.unavailable)
        require(valid_path(current.path, 'Devices'))
        self._call(current.path, WIRELESS, 'RequestScan', ('a{sv}', '0'), write=True,
                   reason='NetworkManager could not start a scan. Wait a few seconds before trying again.')
        deadline = session_time() + 20
        while session_time() < deadline and not self.cancel.wait(.5):
            data = self._call(current.path, 'org.freedesktop.DBus.Properties', 'Get',
                              ('ss', WIRELESS, 'LastScan'), reason=CHANGED)
            require(data and isinstance(data[0], dict) and type(data[0].get('data')) is int)
            if data[0]['data'] > current.scanned:
                devices = self.read()
                if self._pick(devices, selected).scanned > current.scanned:
                    return devices
        raise WifiError('No completed scan was reported. Previous results may be out of date.')

    def _profile(self, path, objects, radio):
        require(valid_path(path, 'Settings') and path in radio.profiles, STALE)
        info = self._call(path, PROFILE, 'GetSettings', reason=STALE)
        require(info and isinstance(info[0], dict))
        return saved_profile(path, info[0], objects, radio)

    def target(self, radio, point, *, profiles=True):
        objects = self._objects()
        latest = self._pick(radios(objects), radio)
        require(latest.identity == radio.identity, CHANGED)
        latest, = measured((latest,), self.cancel)
        point = latest.select(point)
        matches = []
        incomplete = False
        if profiles:
            deadline = session_time() + 10
            for path in latest.profiles[:128]:
                self._check()
                if session_time() >= deadline:
                    incomplete = True
                    break
                try:
                    found = self._profile(path, objects, latest)
                    if found and found.ssid == point.ssid:
                        matches.append(found)
                except RequestError:
                    incomplete = True
            incomplete |= len(latest.profiles) > 128
        self._check()
        matches.sort(key=lambda p: (p.path != latest.profile, not p.matches(point), p.config.name, p.uuid))
        return Target(latest, point, tuple(matches), incomplete)

    def _preflight(self, choice):
        choice.validate(session_time())
        objects = self._objects()
        prior = choice.target
        current = self._pick(radios(objects), prior.radio)
        require(current.identity == prior.radio.identity, CHANGED)
        point = current.select(prior.point)
        profile = choice.profile
        if profile:
            require(self._profile(profile.path, objects, current) == profile, STALE)
        Target(current, point, (profile,) if profile else ()).check(choice.action, profile, session_time())
        self._check()

    def apply(self, choice):
        self._preflight(choice)
        profile = choice.profile
        point, radio = choice.target.point, choice.target.radio
        if choice.action in ('Edit', 'Forget'):
            if choice.action == 'Edit':
                changes = choice.config.changes(profile.config, point)
                code, _ = _tool('nmcli', ('--wait', '25', 'connection', 'modify', 'uuid', profile.uuid,
                                          *(item for pair in changes for item in pair)), 28, self.cancel)
                require(not code, 'Could not update the profile. Check permissions and refresh its settings.')
            else:
                self._call(profile.path, PROFILE, 'Delete', write=True, reason=STALE)
            return self._verify_profile(choice)
        if choice.action == 'Disconnect':
            self._call(ROOT, NM, 'DeactivateConnection', ('o', radio.connection), write=True, reason=CHANGED)
            return self._verify_connection(choice, '')
        if profile:
            result = self._call(ROOT, NM, 'ActivateConnection', ('ooo', profile.path, radio.path, point.path),
                                write=True, reason=REFUSED)
            require(result and valid_path(result[0], 'ActiveConnection'))
            connection = result[0]
        else:
            result = self._call(ROOT, NM, 'AddAndActivateConnection2', _new_args(choice),
                                write=True, reason=REFUSED)
            require(len(result) >= 2 and valid_path(result[1], 'ActiveConnection'))
            connection = result[1]
        return self._verify_connection(choice, connection)

    def _verify_profile(self, choice):
        profile, radio = choice.profile, choice.target.radio
        objects = self._objects()
        if choice.action == 'Forget':
            require(profile.path not in objects, 'Removal could not be verified. Check system settings.')
            return 'Saved profile removed. Other profiles for this network are unchanged.'
        # A BSSID restriction can remove a profile from AvailableConnections.
        updated = self._profile(profile.path, objects, radio)
        require(updated and updated.uuid == profile.uuid and updated.config == choice.config,
                'Profile changes could not be verified. Check system settings.')
        return 'Saved profile verified. Changes apply on the next connection.'

    def _verify_connection(self, choice, connection):
        radio, point = choice.target.radio, choice.target.point
        start = session_time()
        deadline = start + (90 if connection else 15)
        seen = False
        while session_time() < deadline and not self.cancel.wait(.6):
            current = self._pick(self.read(signals=False), radio)
            if not connection:
                if current.connection != radio.connection:
                    if current.current:
                        return 'Previous session ended. NetworkManager is connecting again. Check the active row.'
                    if current.state in (20, 30, 120):
                        return 'Disconnected. NetworkManager may reconnect automatically.'
            else:
                if current.connection == connection:
                    seen = True
                    if current.state == 100 and current.current:
                        require(current.current.key == point.key,
                                'NetworkManager joined a different access point. Check the active BSSID.')
                        require(current.current.security == point.security,
                                'Wi-Fi security differs from Review. Check the current connection.')
                        return f'Connected on {radio.name}  ·  Verified {point.bssid}'
                elif seen or current.state == 120 or (current.state == 30 and session_time() - start > 6):
                    raise WifiError(REFUSED)
        self._check()
        raise WifiError('The result could not be verified in time. Check the current Wi-Fi connection.')
