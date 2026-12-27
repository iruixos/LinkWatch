"""Per-radio selection of the Wi-Fi service. Never take over a managed device.

NetworkManager keeps its native per-BSSID API. Standalone services use their
own profile handles, with passive nl80211 observations for the BSSID table.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re
from socket import if_nametoindex

from .managerbus import Bus, CONNMAN, IWD, PROPERTIES, device_name, value
from .systemtools import RequestError, installed, run_system, session_time
from .wifi import CHANGED, NM, Config, Profile, Radio, Target, WifiError, require
from .wifi_access import DENIED, Network
from .wifi_signal import inventory

IW_DEV, STATION = IWD + '.Device', IWD + '.Station'
NETWORK, KNOWN = IWD + '.Network', IWD + '.KnownNetwork'
SERVICE = CONNMAN + '.Service'
SUPPLICANT = 'wpa_supplicant'


def wireless_names():
    return {p.name for p in Path('/sys/class/net').iterdir()
            if (p / 'phy80211').exists() and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,14}', p.name)}


def _security(point):
    return {'WPA2':'psk', 'WPA3':'psk', 'WPA2/3':'psk', 'Enterprise':'8021x',
            'WPA3 Enterprise':'8021x', 'Open':'open'}.get(point.security)


def _profile(path, point, auto, *, priority=0, active=False):
    return Profile(path, path.rsplit('/', 1)[-1], point.ssid, point.security,
                   Config(point.name, auto, priority, 0, ''), False, active, 'System', 'System')


def _ssid(text):
    # wpa_supplicant uses printf_encode for control responses.
    result = bytearray()
    chars = {'n':10, 'r':13, 't':9, 'e':27, '"':34, '\\':92}
    while text:
        if not text.startswith('\\'):
            result.extend(text[0].encode())
            text = text[1:]
        elif re.match(r'^\\x[0-9a-fA-F]{2}', text):
            result.append(int(text[2:4], 16))
            text = text[4:]
        elif len(text) >= 2 and text[1] in chars:
            result.append(chars[text[1]])
            text = text[2:]
        else:
            return b''
    return bytes(result)


class Wireless(Network):
    def __init__(self, cancel):
        super().__init__(cancel)
        self.bus = Bus(cancel)

    def _supplicant(self, name, *args):
        command = installed('wpa_cli')
        require(command and name in wireless_names(), 'The wpa_supplicant control tool is unavailable.')
        code, result = run_system([command, '-p', '/run/wpa_supplicant', '-i', name, *args],
                                  timeout=5, cancel=self.cancel)
        require(not code and result and not result.startswith(('FAIL', 'UNKNOWN', 'Could not')),
                'wpa_supplicant declined the request. Check the control socket permissions.')
        return result

    def read(self, *, signals=True):
        self._check()
        problem = None
        try:
            primary = super().read(signals=signals)
        except RequestError as exc:
            if str(exc) == DENIED or self.cancel.is_set():
                raise
            primary, problem = (), exc
        managed = {r.name for r in primary if not r.unmanaged}
        remaining = wireless_names() - managed
        if not remaining:
            if problem:
                raise problem
            return primary
        try:
            owners = self.bus.names()
        except RequestError:
            if problem:
                raise problem
            return primary
        # A failure of a running manager does not make its supplicant ours.
        if problem and NM in owners:
            raise problem
        if NM in owners:
            remaining &= {r.name for r in primary if r.unmanaged}
        self.conn = self.bus.services() if CONNMAN in owners else {}
        self.conn_wifi = None
        if CONNMAN in owners and not any(value(p, 'Type') == 'wifi' for p in self.conn.values()):
            # A fresh radio may have no cached services. GetTechnologies
            # separates that situation from a wired-only ConnMan installation.
            technologies = self.bus.services('GetTechnologies')
            self.conn_wifi = technologies.get('/net/connman/technology/wifi')
        self.iwd = self.bus.iwd() if IWD in owners else {}
        result = {r.name:r for r in primary}
        for name in sorted(remaining):
            self._check()
            try:
                radio = self._alternative(name)
            except OSError:
                continue
            except RequestError as exc:
                radio = self._passive(name, str(exc))
            if radio:
                result[name] = radio
            else:
                result[name] = self._passive(name, 'No single Wi-Fi service owns this radio. Showing cached observations.')
        if problem and not result:
            raise problem
        return tuple(result.values())

    def _passive(self, name, reason):
        points, active, skipped = inventory(name, self.cancel)
        return Radio('local/' + name, name, 100 if active else 30, reason, -1, active, '', '', (),
                     points, skipped, 'Read-only')

    def _services_for(self, name):
        only = wireless_names() == {name}
        return [(path, p) for path, p in self.conn.items() if value(p, 'Type') == 'wifi'
                and (device_name(p) == name or only and not device_name(p))]

    def _alternative(self, name):
        services = self._services_for(name)
        stations = [(path, obj) for path, obj in self.iwd.items()
                    if STATION in obj and value(obj.get(IW_DEV), 'Name') == name]
        index = if_nametoindex(name)
        reason = ''
        if services or self.conn_wifi and wireless_names() == {name}:
            manager = 'ConnMan'
            path = f'connman/{index}'
            if self.conn_wifi and not value(self.conn_wifi, 'Powered'):
                reason = 'ConnMan Wi-Fi is powered off. Check the device or airplane mode.'
            profile = connection = next((p for p, props in services
                                         if value(props, 'State') in ('ready', 'online')), '')
            busy = any(value(p, 'State') in ('association', 'configuration') for _, p in services)
        elif len(stations) == 1:
            manager = 'iwd'
            path, obj = stations[0]
            station = obj[STATION]
            if not value(obj[IW_DEV], 'Powered', False):
                reason = 'The iwd radio is powered off. Check the device or airplane mode.'
            state = value(station, 'State', '')
            busy = state not in ('connected', 'disconnected')
            connection = value(station, 'ConnectedNetwork', '') if state == 'connected' else ''
            profile = value(self.iwd.get(connection, {}).get(NETWORK), 'KnownNetwork', '')
        elif (not self.conn_wifi and not stations and (Path('/run/wpa_supplicant') / name).is_socket()
              and not any(value(p, 'Type') == 'wifi' and not device_name(p) for p in self.conn.values())):
            manager = SUPPLICANT
            path = f'wpa/{index}'
            response = self._supplicant(name, 'status')
            props = dict(line.split('=', 1) for line in response.splitlines() if '=' in line)
            state = props.get('wpa_state')
            busy = state not in ('COMPLETED', 'DISCONNECTED', 'INACTIVE', 'SCANNING')
            profile = connection = props.get('id', '') if state == 'COMPLETED' else ''
        else:
            return None
        points, active, skipped = inventory(name, self.cancel) if not reason else ((), '', 0)
        if if_nametoindex(name) != index:
            raise WifiError(CHANGED)
        scanned = int(1000 * max((p.seen for p in points), default=-1))
        state = 50 if busy else 100 if connection else 30
        return Radio(path, name, state, reason, scanned, active if connection else '', connection,
                     profile, (), points, skipped, manager)

    def _fresh(self, radio):
        current = self._pick(self.read(signals=False), radio)
        require(current.manager == radio.manager and current.identity == radio.identity, CHANGED)
        require(not current.unavailable, current.unavailable)
        return current

    def scan(self, selected):
        if selected.manager == 'NetworkManager':
            return super().scan(selected)
        radio = self._fresh(selected)
        if radio.manager == 'iwd':
            self.bus.call(IWD, radio.path, STATION, 'Scan', write=True)
        elif radio.manager == 'ConnMan':
            # ConnMan scans a technology. Do not start scans on other radios.
            require(wireless_names() == {radio.name}, 'ConnMan cannot scan just this radio on a multi-radio host.')
            self.bus.call(CONNMAN, '/net/connman/technology/wifi', CONNMAN+'.Technology', 'Scan', write=True)
            return self.read()
        else:
            require(self._supplicant(radio.name, 'scan') == 'OK', 'The wireless scan could not start.')
        deadline = session_time() + 20
        while session_time() < deadline and not self.cancel.wait(.65):
            devices = self.read()
            latest = self._pick(devices, radio)
            if latest.scanned > radio.scanned:
                return devices
        raise WifiError('No new scan results arrived. Check the radio and refresh.')

    def _iwd_target(self, radio, point):
        matches = [(path, obj[NETWORK]) for path, obj in self.iwd.items()
                   if NETWORK in obj and value(obj[NETWORK], 'Device') == radio.path
                   and value(obj[NETWORK], 'Name', '').encode() == point.ssid
                   and value(obj[NETWORK], 'Type') == _security(point)]
        require(len(matches) == 1, 'iwd has no unique matching network. Check its name and security.')
        service, props = matches[0]
        known = value(props, 'KnownNetwork')
        profiles = ()
        if known and known in self.iwd and KNOWN in self.iwd[known]:
            auto = value(self.iwd[known][KNOWN], 'AutoConnect')
            require(type(auto) is bool, CHANGED)
            active = any(value(obj.get(NETWORK), 'KnownNetwork') == known and
                         value(obj.get(NETWORK), 'Connected') for obj in self.iwd.values())
            profiles = (_profile(known, point, auto, active=active),)
        return Target(radio, point, profiles, service=service)

    def _connman_target(self, radio, point):
        kind = {'psk':'psk', 'open':'none', '8021x':'ieee8021x'}.get(_security(point))
        matches = [(path, p) for path, p in self._services_for(radio.name)
                   if value(p, 'Name', '').encode() == point.ssid and kind in value(p, 'Security', [])]
        require(len(matches) == 1, 'ConnMan has no unique matching network. Check its name and security.')
        service, props = matches[0]
        profiles = ()
        if value(props, 'Favorite') and not value(props, 'Immutable'):
            profiles = (_profile(service, point, value(props, 'AutoConnect', False)),)
        return Target(radio, point, profiles, service=service)

    def _wpa_target(self, radio, point):
        matches = []
        expected = {'psk':('WPA-PSK', 'SAE', 'FT-PSK', 'FT-SAE'),
                    '8021x':('WPA-EAP', 'FT-EAP'), 'open':('NONE',)}[_security(point)]
        for line in self._supplicant(radio.name, 'list_networks').splitlines()[1:]:
            row = line.split('\t')
            if len(row) == 3:  # Last empty flags column may be trimmed by run_system.
                row.append('')
            if (len(row) != 4 or not re.fullmatch('[0-9]{1,9}', row[0]) or _ssid(row[1]) != point.ssid
                    or row[2].upper() not in ('ANY', point.bssid)):
                continue
            require(len(matches) < 8, 'Too many matching profiles. Check wpa_supplicant settings.')
            auth = self._supplicant(radio.name, 'get_network', row[0], 'key_mgmt').split()
            if not set(auth).intersection(expected):
                continue
            priority = self._supplicant(radio.name, 'get_network', row[0], 'priority')
            require(re.fullmatch('-?[0-9]{1,3}', priority), 'Check the priority in wpa_supplicant settings.')
            matches.append(_profile(row[0], point, '[DISABLED]' not in row[3], priority=int(priority)))
        return Target(radio, point, tuple(matches), service=radio.path)

    def target(self, radio, point, *, profiles=True):
        if radio.manager == 'NetworkManager':
            return super().target(radio, point, profiles=profiles)
        current = self._fresh(radio)
        point = current.select(point)
        if not profiles:
            return Target(current, point, ())
        require(_security(point), 'Use system settings for this security type.')
        return {'iwd':self._iwd_target, 'ConnMan':self._connman_target,
                SUPPLICANT:self._wpa_target}[current.manager](current, point)

    def apply(self, choice):
        old = choice.target
        if old.radio.manager == 'NetworkManager':
            return super().apply(choice)
        action, profile = choice.action, choice.profile
        target = self.target(old.radio, old.point, profiles=action != 'Disconnect')
        require(target.service == old.service and target.profiles == old.profiles, CHANGED)
        require(not choice.remember and not choice.lock, CHANGED)
        replace(choice, target=target).validate(session_time())
        radio = target.radio
        manager = radio.manager
        if action == 'Edit':
            field = 'priority' if manager == SUPPLICANT else 'auto'
            updated = replace(profile.config, **{field:getattr(choice.config, field)})
            require(updated == choice.config, CHANGED)
        self._check()
        if manager == 'iwd':
            if action == 'Connect':
                self.bus.call(IWD, target.service, NETWORK, 'Connect', write=True, timeout=90)
            elif action == 'Disconnect':
                self.bus.call(IWD, radio.path, STATION, 'Disconnect', write=True)
            elif action == 'Forget':
                self.bus.call(IWD, profile.path, KNOWN, 'Forget', write=True)
            else:
                self.bus.call(IWD, profile.path, PROPERTIES, 'Set', 'ssv', KNOWN, 'AutoConnect', 'b',
                              str(updated.auto).lower(), write=True)
        elif manager == 'ConnMan':
            if action == 'Edit':
                self.bus.call(CONNMAN, target.service, SERVICE, 'SetProperty', 'sv', 'AutoConnect', 'b',
                              str(updated.auto).lower(), write=True)
            else:
                self.bus.call(CONNMAN, radio.connection if action == 'Disconnect' else target.service,
                              SERVICE, 'Remove' if action == 'Forget' else action, write=True, timeout=90)
        else:
            if action == 'Disconnect':
                args = ('disconnect',)
            elif action == 'Edit':
                args = ('set_network', profile.path, 'priority', str(updated.priority))
            else:
                args = ('select_network' if action == 'Connect' else 'remove_network', profile.path)
            require(self._supplicant(radio.name, *args) == 'OK', 'The requested change was not accepted.')
        if action in ('Edit', 'Forget'):
            check = self.target(radio, target.point)
            found = next((p for p in check.profiles if p.path == profile.path), None)
            require((not found if action == 'Forget' else found and found.config == updated),
                    'Could not verify the profile change. Check the saved network.')
            return 'Profile change verified.' + (' Only the running session changed.' if manager == SUPPLICANT else '')
        deadline = session_time() + (45 if action == 'Connect' else 15)
        while session_time() < deadline and not self.cancel.wait(.6):
            latest = self._pick(self.read(), radio)
            if action == 'Disconnect' and latest.state == 30:
                return 'Disconnection verified.'
            peer = latest.current
            if (action == 'Connect' and latest.state == 100 and peer and peer.ssid == target.point.ssid
                    and peer.security == target.point.security):
                if peer.bssid != target.point.bssid:
                    return f'Connected to this network. {manager} chose a different BSSID · {peer.bssid}.'
                return 'Connected · ' + peer.bssid
        raise WifiError('Could not verify the new association. Refresh to check the actual access point.')
