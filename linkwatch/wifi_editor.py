"""Profile choices and review for one access point. No credential fields."""
from __future__ import annotations

import re

from PySide6.QtWidgets import QFormLayout, QLineEdit

from . import wifi_distance as distance
from .preference_widgets import Check, NumberField
from .system_dialog import SystemDialog, _choice, _label
from .systemtools import session_time
from .wifi import Config, METERED, WifiError, channel
from .wifi_access import Choice


class WifiDialog(SystemDialog):
    area = 'Wi-Fi'


def _subtitle(parent, target):
    point = target.point
    strength = point.strength(getattr(parent, 'signal_mode', 'percent'))
    return (f'{point.name}  ·  {point.bssid}\n{target.radio.name}  ·  {target.radio.manager}  ·  '
            f'{point.security}  ·  {point.band}  ·  {strength}')


class DistanceDialog(WifiDialog):
    """Configure display units or calibrate just this AP using one fresh reading."""

    def __init__(self, parent, point, reference):
        super().__init__(parent, 'Distance estimates',
                         'RSSI is the received signal strength in dBm. Walls and transmitter power '
                         'can make the estimated distance very different from the actual distance.',
                         'Apply', (565, 510))
        self.point = point
        self.reference = reference
        self.unit = parent.distance_unit
        self.units = _choice((('m', 'Metres (m)'), ('ft', 'Feet (ft)'), ('off', 'Off')))
        self.units.setAccessibleName('Distance units')
        self.units.setCurrentIndex(self.units.findData(self.unit))
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.body.addLayout(form)
        form.addRow('Show distance in', self.units)
        if point:
            self.body.addWidget(_label(point.name + '  ·  ' + point.bssid, 'settingsCaption'))
        items = [('auto', 'Use the indoor model')]
        if reference:
            items.insert(0, ('keep', 'Keep this calibration'))
        if point and distance.can_calibrate(point, session_time()):
            items.append(('calibrate', 'Use a known distance'))
        self.basis = _choice(items)
        self.basis.setAccessibleName('Distance reference')
        self.known = QLineEdit()
        self.known.setMaxLength(12)
        self.known.setAccessibleName('Known distance')
        self.details = QFormLayout()
        self.details.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.details.addRow('Reference', self.basis)
        self.details.addRow('Distance (m)', self.known)
        self.suffix = self.details.labelForField(self.known)
        self.body.addLayout(self.details)
        self.preview = _label('', 'settingsCaption')
        self.hint = _label('')
        self.body.addWidget(self.preview)
        self.body.addWidget(self.hint)
        self.body.addStretch()
        self.body.addWidget(_label('Calibration is specific to this adapter, BSSID and frequency. '
                                   'Closing Wi-Fi or choosing Off clears all calibrations.'))
        self.units.currentIndexChanged.connect(self._units)
        self.basis.currentIndexChanged.connect(self._preview)
        self.known.textChanged.connect(self._preview)
        self.next.clicked.connect(self._save)
        self._preview()

    def _metres(self):
        text = self.known.text().strip().replace(',', '.')
        if not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', text):
            return None
        return round(float(text) * (distance.FOOT if self.unit == 'ft' else 1), 6)

    def _units(self):
        metres = self._metres()
        new = self.units.currentData()
        if new == 'off':
            self.known.clear()
        elif metres is not None:
            converted = metres / (distance.FOOT if new == 'ft' else 1)
            self.known.setText(f'{converted:.6f}'.rstrip('0').rstrip('.'))
        self.unit = new
        self._preview()

    def _preview(self):
        p, unit, now = self.point, self.unit, session_time()
        mode = self.basis.currentData()
        enabled = unit != 'off' and p is not None
        calibrate = enabled and mode == 'calibrate'
        self.details.setRowVisible(0, enabled)
        self.details.setRowVisible(1, calibrate)
        self.basis.setEnabled(enabled and self.basis.count() > 1)
        self.suffix.setText(f'Distance ({unit})')
        self.known.setPlaceholderText('For example, 10' if unit == 'ft' else 'For example, 3')
        self.next.setEnabled(True)
        self.preview.clear()
        self.calibration = None
        if not enabled:
            self.hint.setText('Hide the distance column and leave estimated values blank in CSV exports.'
                              if unit == 'off' else 'Select an access point to see its estimate and calibration options.')
            return
        self.calibration = self.reference if mode == 'keep' else None
        power = p.strength('dbm')
        if calibrate:
            metres = self._metres()
            self.next.setEnabled(False)
            if not distance.can_calibrate(p, now):
                self.hint.setText('This reading has expired. Cancel and scan again before calibrating.')
                return
            if metres is None or not 0.1 <= metres <= 300:
                bounds = '0.33–984 ft' if unit == 'ft' else '0.1–300 m'
                self.hint.setText(f'Enter the distance to this access point when {power} was recorded ({bounds}).')
                return
            self.calibration = distance.Reference(p.dbm, metres)
            self.next.setEnabled(True)
        ref = self.calibration or distance.nominal(p)
        value = distance.display(distance.estimate(p, now, self.calibration), unit)
        self.preview.setText(f'RSSI  {power}     ·     Estimated distance  {value}')
        if not ref:
            self.hint.setText('Estimates are available on the 2.4, 5 and 6 GHz bands.')
        elif not distance.usable(p, now):
            self.hint.setText('Scan again for a recent RSSI. Some drivers provide only a percentage.')
        else:
            basis = 'Calibrated' if self.calibration else 'Assumed'
            length = distance.distance_text(ref.metres, unit)
            self.hint.setText(f'{basis} reference of {ref.dbm:.1f} dBm at {length} {unit}. '
                              f'The model assumes a {10 * distance.EXPONENT:g} dB drop when distance increases tenfold.' +
                              (' Scan again to calibrate with a fresh reading.'
                               if not distance.can_calibrate(p, now) else ''))

    def _save(self):
        self._preview()
        if self.next.isEnabled():
            self.accept()


class WifiEditor(WifiDialog):
    def __init__(self, parent, target, action):
        point = target.point
        super().__init__(parent, {'Connect': 'Connect to access point', 'Edit': 'Edit configuration',
                                  'Forget': 'Forget a saved profile'}[action],
                         _subtitle(parent, target), 'Review…', (580, 570 if action == 'Edit' else 470))
        self.target, self.action, self.proposal = target, action, None
        self.manager = target.radio.manager
        self.native = self.manager == 'NetworkManager'
        self.body.addWidget(_label(self.manager + ' profile', 'settingsCaption'))
        items = [(i, f'{p.config.name}  ·  {p.auth}  ·  {p.uuid[:8]}')
                 for i, p in enumerate(target.profiles) if action == 'Connect' or not p.transient]
        if action == 'Connect' and self.native:
            items.append((-1, 'New personal connection'))
        elif action == 'Connect' and not items and self.manager != 'wpa_supplicant':
            items.append((-1, 'Connect using the system agent'))
        self.profiles = _choice(items)
        self.profiles.setAccessibleName(self.manager + ' profile')
        self.body.addWidget(self.profiles)
        if target.incomplete:
            self.body.addWidget(_label('Some profiles were unavailable. Check system settings before creating a duplicate.'))
        self.info = _label('', 'settingsCaption')
        self.body.addWidget(self.info)
        if action == 'Edit':
            self.name = QLineEdit()
            self.auto = Check('Connect automatically when available')
            self.priority = NumberField()
            self.priority.setRange(-999, 999)
            self.metered = _choice(enumerate(METERED))
            self.pin = _choice(())
            form = QFormLayout()
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            for title, field in (('Profile name', self.name), ('Auto-connect', self.auto),
                                 ('Priority', self.priority), ('Data use', self.metered), ('Access point', self.pin)):
                if self.native or field is (self.priority if self.manager == 'wpa_supplicant' else self.auto):
                    form.addRow(title, field)
                    field.setAccessibleName(title)
            self.body.addLayout(form)
            self.body.addWidget(_label('Higher priority wins among automatic connections. Restricting a profile to '
                                       'one BSSID can prevent roaming. Use General for IP and DNS.' if self.native else
                                       'wpa_supplicant priority changes affect this session only.' if self.manager == 'wpa_supplicant'
                                       else 'This setting applies to the entire saved network.'))
        if action == 'Connect':
            self.remember = Check('Save a personal profile for future use')
            self.pin = Check('Restrict the saved profile to this BSSID')
            self.body.addWidget(self.remember)
            self.body.addWidget(self.pin)
            self.remember.toggled.connect(self._remember)
            self.body.addWidget(_label('NetworkManager handles credentials through the desktop Wi-Fi agent. '
                                       'LinkWatch never asks for or stores your password.' if self.native else
                                       f'{self.manager} chooses the BSSID and handles credentials. It may save the '
                                       'connection. LinkWatch will check the resulting access point.'))
        self.body.addStretch()
        self.status = _label('', 'settingsStatus')
        self.body.addWidget(self.status)
        self.profiles.currentIndexChanged.connect(self._load)
        self.next.clicked.connect(self._review)
        if action == 'Connect' and self.native:
            best = next((i for i, p in enumerate(target.profiles)
                         if p.matches(point) and not p.active_elsewhere), -1)
            self.profiles.setCurrentIndex(self.profiles.findData(best))
        self._load()

    @property
    def profile(self):
        i = self.profiles.currentData()
        return self.target.profiles[i] if i is not None and i >= 0 else None

    def _remember(self):
        self.pin.setEnabled(self.remember.isChecked())
        if not self.remember.isChecked():
            self.pin.setChecked(False)

    def _load(self):
        p = self.profile
        if self.action == 'Connect':
            self.remember.setVisible(self.native and not p)
            self.pin.setVisible(self.native and not p)
            self._remember()
        if self.action == 'Edit':
            for control in (self.name, self.auto, self.priority, self.metered, self.pin):
                control.setEnabled(bool(p))
        if p:
            c = p.config
            self.info.setText(f'BSSID   {c.pin or "Any"}     ·     IPv4   {p.ipv4}     ·     IPv6   {p.ipv6}' +
                              ('     ·     Temporary' if p.transient else ''))
            if self.action == 'Edit':
                self.name.setText(c.name)
                self.auto.setChecked(c.auto)
                self.priority.setValue(c.priority)
                self.metered.setCurrentIndex(self.metered.findData(c.metered))
                self.pin.clear()
                self.pin.addItem('Allow roaming', '')
                self.pin.addItem('Only  ' + self.target.point.bssid, self.target.point.bssid)
                if c.pin and c.pin != self.target.point.bssid:
                    self.pin.addItem('Keep  ' + c.pin, c.pin)
                self.pin.setCurrentIndex(self.pin.findData(c.pin))
        elif self.action == 'Connect' and not self.native:
            self.info.setText('Use a configured network.' if self.manager == 'wpa_supplicant'
                              else 'The service may prompt through its registered agent.')
        elif self.action == 'Connect':
            self.info.setText('Temporary by default. The new profile will be removed on disconnect. '
                              'A saved profile starts with automatic connection off.')
        else:
            self.info.setText('No saved profile is available for this SSID on this interface.')
        try:
            self.target.check(self.action, p, session_time())
        except WifiError as exc:
            self.next.setEnabled(False)
            self.status.setText(str(exc))
        else:
            self.next.setEnabled(True)
            self.status.clear()

    def _review(self):
        profile = self.profile
        config = None
        if self.action == 'Edit':
            config = Config(self.name.text(), self.auto.isChecked(), self.priority.value(),
                            self.metered.currentData(), self.pin.currentData())
        new = self.action == 'Connect' and not profile
        choice = Choice(self.action, self.target, profile, config, bool(new and self.remember.isChecked()),
                        bool(new and self.pin.isChecked()))
        try:
            choice.validate(session_time())
        except WifiError as exc:
            self.status.setText(str(exc))
            return
        self.proposal = choice
        self.accept()


def _summary(choice):
    target, profile = choice.target, choice.profile
    radio, point = target.radio, target.point
    if choice.action == 'Edit':
        before, after = profile.config, choice.config
        return (('Profile', before.name, after.name),
                ('Auto-connect', 'Enabled' if before.auto else 'Off', 'Enabled' if after.auto else 'Off'),
                ('Priority', str(before.priority), str(after.priority)),
                ('Data use', METERED[before.metered], METERED[after.metered]),
                ('BSSID', before.pin or 'Allow roaming', after.pin or 'Allow roaming'))
    if choice.action == 'Forget':
        return (('Profile', profile.config.name, 'Removed'), ('BSSID', profile.config.pin or 'Any access point', '—'),
                ('Profile ID', profile.uuid, '—'))
    current = radio.current
    after = point if choice.action == 'Connect' else None
    manager_choice = after and radio.manager != 'NetworkManager'
    return (('SSID', current.name if current else 'Disconnected', after.name if after else 'Disconnected'),
            ('BSSID', current.bssid if current else '—', 'Service chooses' if manager_choice else after.bssid if after else '—'),
            ('Security', current.security if current else '—', after.security if after else '—'),
            ('Channel', str(channel(current.freq)[1] or '—') if current else '—',
             'Service chooses' if manager_choice else str(channel(after.freq)[1] or '—') if after else '—'))


class WifiReview(WifiDialog):
    def __init__(self, parent, choice):
        target, action = choice.target, choice.action
        apply = {'Edit': 'Save configuration', 'Forget': 'Forget profile'}.get(action, action)
        super().__init__(parent, 'Review  ·  ' + apply, _subtitle(parent, target), apply, (640, 505))
        self.choice = choice
        self.comparison(('Setting', 'Current', 'Requested'), _summary(choice),
                        removing=action in ('Disconnect', 'Forget'))
        if action == 'Connect':
            if choice.profile:
                c = choice.profile.config
                note = f'Use {c.name}  ·  {choice.profile.uuid[:8]}. Its roaming settings stay unchanged.'
            elif choice.remember:
                note = ('Save a new personal profile with auto-connect off. ' +
                        ('Restrict it to this access point.' if choice.lock else 'Allow roaming.'))
            else:
                note = 'Use only this access point for this session. Remove the temporary profile on disconnect.'
            self.body.addWidget(_label(note))
            message = ('Changing networks can interrupt calls, VPNs and remote access. '
                       'The driver may choose a different access point. LinkWatch will check the active BSSID.')
        elif action == 'Disconnect':
            message = ('This ends the selected session and can interrupt remote access. Temporary profiles expire. '
                       'NetworkManager may reconnect automatically.')
        elif action == 'Forget':
            message = ('Remove this entire NetworkManager profile, including its saved settings. '
                       'Other access points and users of this profile may be affected. There is no undo.')
        else:
            message = ('This changes the saved profile for every access point and user that shares it. '
                       'It takes effect on the next connection.')
        manager = target.radio.manager
        if manager != 'NetworkManager':
            if action == 'Connect':
                message = (f'{manager} chooses the access point for this network. This can interrupt remote access. '
                           + ('Selecting it temporarily disables other networks in this session.'
                              if manager == 'wpa_supplicant' else 'The service can save the connection and reconnect automatically.'))
            elif manager == 'wpa_supplicant' and action in ('Edit', 'Forget'):
                message = 'Only the running wpa_supplicant session changes. The on-disk profile stays as it is.'
                self.next.setText('Remove for session' if action == 'Forget' else 'Apply for session')
            elif action == 'Edit':
                message = 'Change automatic connection for this saved network across all its access points.'
            elif action == 'Forget':
                message = (f'Remove this entire {manager} network, including its saved settings. '
                           'Other access points and users may be affected. There is no undo.')
            elif action == 'Disconnect':
                message = (f'Ask {manager} to disconnect this interface. This can interrupt remote access. '
                           'You may need to reconnect manually.')
        self.body.addWidget(_label(message, 'settingsNote'))
        self.body.addStretch()
        self.ack = None
        if action == 'Forget' or action == 'Connect' and target.point.security in ('Open', 'Enhanced open'):
            self.ack = Check('Remove this network from the running session' if action == 'Forget' and manager == 'wpa_supplicant'
                             else 'Remove this saved profile permanently' if action == 'Forget'
                             else 'I understand this network does not authenticate the access point')
            self.body.addWidget(self.ack)
            self.next.setEnabled(False)
            self.ack.toggled.connect(self.next.setEnabled)
        self.next.clicked.connect(self.accept)
