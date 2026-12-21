"""Profile choices and review for one access point. No credential fields."""
from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLineEdit

from .preference_widgets import Check, NumberField
from .system_dialog import SystemDialog, _choice, _label
from .systemtools import session_time
from .wifi import Config, METERED, WifiError, channel
from .wifi_access import Choice


class WifiDialog(SystemDialog):
    area = 'Wi-Fi'


def _subtitle(target):
    point = target.point
    return f'{point.name}  ·  {point.bssid}\n{target.radio.name}  ·  {point.security}  ·  {point.band}  ·  {point.signal}%'


class WifiEditor(WifiDialog):
    def __init__(self, parent, target, action):
        point = target.point
        super().__init__(parent, {'Connect': 'Connect to access point', 'Edit': 'Edit configuration',
                                  'Forget': 'Forget a saved profile'}[action],
                         _subtitle(target), 'Review…', (580, 570 if action == 'Edit' else 470))
        self.target, self.action, self.proposal = target, action, None
        self.body.addWidget(_label('NetworkManager profile', 'settingsCaption'))
        items = [(i, f'{p.config.name}  ·  {p.auth}  ·  {p.uuid[:8]}')
                 for i, p in enumerate(target.profiles) if action == 'Connect' or not p.transient]
        if action == 'Connect':
            items.append((-1, 'New personal connection'))
        self.profiles = _choice(items)
        self.profiles.setAccessibleName('NetworkManager profile')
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
                form.addRow(title, field)
                field.setAccessibleName(title)
            self.body.addLayout(form)
            self.body.addWidget(_label('Higher priority wins among automatic connections. Restricting a profile to '
                                       'one BSSID can prevent roaming. Use system settings for passwords, IP and DNS.'))
        if action == 'Connect':
            self.remember = Check('Save a personal profile for future use')
            self.pin = Check('Restrict the saved profile to this BSSID')
            self.body.addWidget(self.remember)
            self.body.addWidget(self.pin)
            self.remember.toggled.connect(self._remember)
            self.body.addWidget(_label('NetworkManager handles credentials through the desktop Wi-Fi agent. '
                                       'LinkWatch never asks for or stores your password.'))
        self.body.addStretch()
        self.status = _label('', 'settingsStatus')
        self.body.addWidget(self.status)
        self.profiles.currentIndexChanged.connect(self._load)
        self.next.clicked.connect(self._review)
        if action == 'Connect':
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
            self.remember.setVisible(not p)
            self.pin.setVisible(not p)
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
    return (('SSID', current.name if current else 'Disconnected', after.name if after else 'Disconnected'),
            ('BSSID', current.bssid if current else '—', after.bssid if after else '—'),
            ('Security', current.security if current else '—', after.security if after else '—'),
            ('Channel', str(channel(current.freq)[1] or '—') if current else '—',
             str(channel(after.freq)[1] or '—') if after else '—'))


class WifiReview(WifiDialog):
    def __init__(self, parent, choice):
        target, action = choice.target, choice.action
        apply = {'Edit': 'Save configuration', 'Forget': 'Forget profile'}.get(action, action)
        super().__init__(parent, 'Review  ·  ' + apply, _subtitle(target), apply, (640, 505))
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
        self.body.addWidget(_label(message, 'settingsNote'))
        self.body.addStretch()
        self.ack = None
        if action == 'Forget' or action == 'Connect' and target.point.security in ('Open', 'Enhanced open'):
            self.ack = Check('Remove this saved profile permanently' if action == 'Forget'
                             else 'I understand this network does not authenticate the access point')
            self.body.addWidget(self.ack)
            self.next.setEnabled(False)
            self.ack.toggled.connect(self.next.setEnabled)
        self.next.clicked.connect(self.accept)
