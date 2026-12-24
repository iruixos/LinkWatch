"""Explicit actions for the selected link. No probing or automatic IP changes."""
from __future__ import annotations

from dataclasses import replace
from ipaddress import ip_address, ip_interface
from threading import Event

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QFormLayout, QLineEdit, QPushButton, QSizePolicy,
                               QStackedWidget, QWidget)

from .ipsettings import CHANGED, IPConfig, METHODS
from .ipprofiles import Profiles
from .networkfiles import MANAGERS, DHCPCD, IFUP, IWD_IP, NETWORKD, NETPLAN
from .profile_access import Protected
from .profile_helper import BACKUP
from .jobs import Request
from .preference_widgets import Check, NumberField
from .system_dialog import SystemDialog, _choice, _label
from .systemtools import RequestError


def gateways(link):
    """Allow only usable, unscoped numeric gateway addresses for this link."""
    result = []
    for item in link.gateways if link else ():
        try:
            ip = ip_address(item)
        except ValueError:
            continue
        if (ip.is_unspecified or ip.is_loopback or ip.is_multicast or str(ip) == '255.255.255.255'
                or ip.version == 6 and (ip.is_link_local or ip.scope_id or ip.ipv4_mapped)):
            continue
        if ip not in result:
            result.append(ip)
    return tuple(str(ip) for ip in sorted(result, key=lambda ip: ip.version))


def _row(form, label, field):
    field.setAccessibleName(label)
    caption = _label(label, 'settingsCaption')
    caption.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
    caption.setWordWrap(False)
    caption.setMinimumWidth(142)
    caption.setBuddy(field)
    form.addRow(caption, field)
    return caption


def _form():
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setSpacing(9)
    return form


class RouterDialog(SystemDialog):
    area = 'General'

    def __init__(self, parent, link):
        super().__init__(parent, 'Router administration',
                         f'Choose the web address for the gateway on {link.name}. '
                         'Only your browser will contact that address.', 'Open in browser', (550, 380))
        self.link = link
        form = _form()
        self.body.addLayout(form)
        self.gateway = _choice((ip, ip) for ip in gateways(link))
        self.service = _choice(((443, 'HTTPS · 443'), (80, 'HTTP · 80'), (444, 'HTTPS · 444'),
                                (8443, 'HTTPS · 8443'), (10443, 'HTTPS · 10443'), (0, 'Other HTTPS port')))
        self.port = NumberField()
        self.port.setRange(1, 65535)
        self.port.setValue(9443)
        _row(form, 'Gateway', self.gateway)
        _row(form, 'Web service', self.service)
        self.custom = _row(form, 'HTTPS port', self.port)
        self.preview = _label('', 'settingsCaption')
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                             Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.body.addWidget(self.preview)
        self.note = _label('')
        self.body.addWidget(self.note)
        self.status = _label('')
        self.body.addWidget(self.status)
        self.body.addStretch()
        self.copy = QPushButton('Copy address')
        self.copy.setAutoDefault(False)
        self.buttons.insertWidget(0, self.copy)
        self.copy.clicked.connect(self._copy)
        self.service.currentIndexChanged.connect(self._update)
        self.port.valueChanged.connect(self._update)
        self.gateway.currentIndexChanged.connect(self._update)
        self.next.clicked.connect(self._open)
        self._update()

    def _update(self):
        service = self.service.currentData()
        self.custom.setVisible(not service)
        self.port.setVisible(not service)
        self.url = QUrl()
        self.url.setScheme('http' if service == 80 else 'https')
        self.url.setHost(self.gateway.currentData() or '')
        if service not in (80, 443):
            self.url.setPort(service or self.port.value())
        self.url.setPath('/')
        self.next.setEnabled(bool(self.url.host()) and self.url.isValid())
        self.copy.setEnabled(self.next.isEnabled())
        self.next.setText('Open in browser')
        self.status.clear()
        self.status.hide()
        self.preview.setText(self.url.toString())
        self.note.setText('HTTP is unencrypted. Avoid entering credentials over HTTP.' if service == 80 else
                          'Check the address and browser certificate before signing in.')

    def _copy(self):
        QApplication.clipboard().setText(self.preview.text())
        self.status.setText('Address copied.')
        self.status.show()

    def _open(self):
        current = self.parent().general.link
        if (not current or (current.name, current.index) != (self.link.name, self.link.index)
                or self.gateway.currentData() not in gateways(current)):
            self.status.setText('The gateway changed. Close this window and refresh the link details.')
        elif not QDesktopServices.openUrl(self.url):
            self.status.setText('Could not launch your browser. Copy the address to open it manually.')
        else:
            # On Wayland, Qt can still be waiting for this window's activation
            # token when openUrl returns. Closing it here drops the request.
            self.cancel.setText('Close')
            self.next.setText('Open again')
            self.status.setText('Browser launch requested. If nothing opens, copy the address.')
        self.status.show()


class IPFields(QWidget):
    def __init__(self, saved, link, manager):
        super().__init__()
        self.saved = saved
        self.manager = manager
        self.link = link
        v = saved.version
        form = _form()
        form.setContentsMargins(0, 0, 0, 0)
        self.setLayout(form)
        auto = 'Automatic (DHCP)' if v == 4 else 'Automatic (router / DHCPv6)'
        self.multi = manager in ('NetworkManager', NETWORKD, NETPLAN)
        modes = [('auto', auto), ('manual', 'Manual (static)')]
        if self.multi:
            modes.append(('mixed', 'Automatic + static address'))
        if (v == 6 and manager not in ('ConnMan', IWD_IP)
                and (manager != NETPLAN or saved.method == 'dhcp')):
            modes.append(('dhcp', 'DHCPv6 only'))
        self.method = _choice(modes)
        method = 'mixed' if saved.method == 'auto' and saved.addresses else saved.method
        self.method.setCurrentIndex(self.method.findData(method))
        _row(form, 'Address type', self.method)
        primary = ip_interface(saved.addresses[0]) if saved.addresses else None
        mask = str(primary.netmask if v == 4 else primary.network.prefixlen) if primary else ''
        self.address = QLineEdit(str(primary.ip) if primary else '')
        self.mask = QLineEdit(mask)
        self.mask.setPlaceholderText('255.255.255.0 or 24' if v == 4 else '64')
        self.extra = QLineEdit(', '.join(saved.addresses[1:]))
        self.extra.setPlaceholderText('Optional addresses with /prefix')
        self.gateway = QLineEdit(saved.gateway)
        self.gateway.setPlaceholderText('No default route' if saved.never_default else 'Optional')
        self.dns = QLineEdit(', '.join(saved.dns))
        self.dns.setPlaceholderText(f'IPv{v} addresses, separated by commas')
        self.automatic_dns = Check('Also use DNS from the network')
        self.automatic_dns.setChecked(not saved.ignore_dns)
        _row(form, 'IP address', self.address)
        _row(form, 'Netmask / prefix' if v == 4 else 'Prefix length', self.mask)
        self.extra_label = _row(form, 'More addresses', self.extra)
        _row(form, 'Gateway', self.gateway)
        _row(form, 'DNS servers', self.dns)
        if self.multi:
            form.addRow('', self.automatic_dns)
        else:
            self.automatic_dns.hide()
        self.reject = QLineEdit(', '.join(saved.reject), self)
        exclusions = v == 4 and manager in ('NetworkManager', NETWORKD, DHCPCD)
        self.exclusions = exclusions
        if exclusions:
            self.reject.setPlaceholderText('Optional DHCP server IPs or subnets')
            _row(form, 'Reject DHCP from', self.reject)
        else:
            self.reject.hide()
        for field in self.findChildren(QLineEdit):
            field.setMaxLength(max(4096, len(field.text())))
        def active(items):
            return ', '.join(str(item) for item in items if item.version == v) or '—'
        note = (f'Current address: {active(link.addresses)}    Gateway: {active(link.gateways)}\n'
                f'Current DNS: {active(link.dns)}')
        if v == 4:
            note += f'\nDHCP server: {active(link.dhcp)}. The lease identifies the server.'
            if exclusions:
                note += ' You can reject offers by IP or subnet.'
        if manager in ('ConnMan', IWD_IP):
            note += '\nUse an empty DNS list for the network’s defaults.'
        if manager == IFUP:
            note += '\nDNS options require a compatible resolver integration such as resolvconf.'
        self.current = _label(note)
        form.addRow(self.current)
        self.method.currentIndexChanged.connect(self._enable)
        self._enable()

    def _enable(self):
        mode = self.method.currentData()
        manual = mode in ('manual', 'mixed') or mode == 'dhcp' and bool(self.saved.addresses)
        for field in (self.address, self.mask, self.extra):
            field.setEnabled(manual)
        self.gateway.setEnabled(manual and not self.saved.never_default)
        self.extra.setVisible(manual and self.multi)
        self.extra_label.setVisible(manual and self.multi)
        form = self.layout()
        for field in (self.address, self.mask, self.gateway):
            form.setRowVisible(field, manual)
        if self.multi:
            form.setRowVisible(self.automatic_dns, mode != 'manual')
        if self.exclusions:
            form.setRowVisible(self.reject, mode != 'manual')

    def proposal(self):
        mode = self.method.currentData()
        addresses = gateway = ''
        if self.address.isEnabled():
            if not self.address.text().strip() or not self.mask.text().strip():
                raise RequestError('Enter the address and its netmask or prefix.')
            addresses = self.address.text().strip() + '/' + self.mask.text().strip().removeprefix('/')
            if self.extra.text().strip():
                addresses += ',' + self.extra.text()
            gateway = self.gateway.text().strip()
            if self.manager == IWD_IP and not gateway:
                raise RequestError('Enter a gateway for a static iwd address.')
        ignore = self.saved.ignore_dns if mode == 'manual' else not self.automatic_dns.isChecked()
        reject = ','.join(self.saved.reject) if mode == 'manual' else self.reject.text()
        return IPConfig.parse(self.saved.version, 'auto' if mode == 'mixed' else mode, addresses,
                              gateway, self.dns.text(), 'yes' if ignore else 'no',
                              'yes' if self.saved.never_default else 'no', reject)


class IPReview(SystemDialog):
    area = 'IP settings'

    def __init__(self, parent, original, proposal, live):
        device = original.device
        super().__init__(parent, 'Review IP settings', f'{device.name}  ·  {device.manager}  ·  {device.uuid}',
                         'Save and apply' if live else 'Save profile', (700, 550))
        def describe(value):
            return METHODS.get(value, value.replace(',', ', ') or 'None')
        rows = [(key.split('.')[0].replace('ipv', 'IPv') + ' · ' + label, describe(old), describe(new))
                for key, label, old, new in original.changes(proposal)]
        self.comparison(('Setting', 'Saved', 'Requested'), rows)
        self.body.addWidget(_label('This changes the saved profile for everyone using it. '
                                   'A wrong address, gateway or DNS setting can interrupt remote access.'))
        if device.manager in MANAGERS:
            self.body.addWidget(_label('System authorization is required for this file. A protected previous copy '
                                       f'will be saved beside it as .{device.path}{BACKUP}.'))
        if device.manager == 'ConnMan':
            warning = 'ConnMan applies each change immediately. A failure can leave some changes in effect.'
        elif device.manager == IWD_IP:
            warning = 'iwd watches its saved networks. Reconnect to pick up the new IP settings.'
        elif not live:
            warning = 'Only save the settings. A later reconnect or service reload will activate them.'
        elif device.manager == IFUP:
            warning = 'ifupdown will take this adapter down and bring it back up, interrupting all its connections.'
        elif device.manager in (NETWORKD, NETPLAN):
            warning = 'The service will reload configuration and reconfigure this link. Other pending changes may take effect.'
        else:
            warning = (f'{device.manager} will reapply the saved profile now, including other pending '
                       'profile changes. This can interrupt your connection.')
        self.body.addWidget(_label(warning, 'settingsCaption'))
        self.body.addStretch()
        self.cancel.setFocus()
        self.next.clicked.connect(self.accept)


class IPDialog(SystemDialog):
    area = 'General'
    access_changed = Signal()

    def __init__(self, parent, link):
        super().__init__(parent, 'IP settings', f'{link.name}  ·  Checking which service manages this link…',
                         'Review changes…', (650, 690))
        self.theme = parent.theme
        self.link = link
        self.mutating = False
        self.stop = Event()
        self.job = Request(self)
        self.backend = Profiles(self.stop)
        self.protected = False
        self.tabs = _choice([])
        self.tabs.setAccessibleName('IP version to edit')
        self.tabs.hide()
        self.body.addWidget(self.tabs)
        self.pages = QStackedWidget()
        self.pages.setObjectName('ipPages')
        self.pages.hide()
        self.body.addWidget(self.pages)
        self.tabs.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.live = Check('Apply to this connection after saving')
        self.live.hide()
        self.body.addWidget(self.live)
        self.body.addStretch()
        self.status = _label('', 'settingsCaption')
        self.buttons.insertWidget(0, self.status, 1)
        self.next.setEnabled(False)
        self.next.clicked.connect(self._review)
        self.finished.connect(lambda: self.stop.set())
        self.job.submit(lambda: self.backend.read(link.name, link.index), self._loaded)

    def _loaded(self, profile, error):
        if self.stop.is_set():
            return
        if error:
            self.intro.setText(error)
            self.cancel.setText('Close')
            self.next.hide()
            return
        if isinstance(profile, Protected):
            self.intro.setText(f'{self.link.name}  ·  {profile.manager} uses protected configuration files. '
                               'Authorize a one-time read of IP settings. LinkWatch will show changes for '
                               'review and ask separately before saving.')
            self.protected = True
            self.next.setText('Authorize read…')
            self.next.setEnabled(True)
            return
        self.protected = False
        self.next.setText('Review changes…')
        self.original = profile
        manager = profile.device.manager
        self.fields = []
        for v, saved in zip((4, 6), profile.families):
            if saved:
                page = IPFields(saved, self.link, manager)
                self.pages.addWidget(page)
                self.tabs.addItem(f'IPv{v}', v)
                self.fields.append(page)
        self.tabs.show()
        self.pages.show()
        identifier = profile.device.uuid[:8] if manager == 'NetworkManager' else profile.device.uuid
        info = f'{self.link.name}  ·  {manager}  ·  {identifier}. Review changes before saving.'
        if len(self.fields) == 1:
            other = 6 if self.fields[0].saved.version == 4 else 4
            info += f' IPv{other} is disabled or uses settings outside this editor.'
        self.intro.setText(info)
        self.live.setChecked(bool(profile.device.version) and manager not in MANAGERS)
        self.live.setEnabled(bool(profile.device.version) and manager not in ('ConnMan', IWD_IP))
        self.live.setVisible(manager != IWD_IP)
        if manager == IWD_IP:
            self.body.addWidget(_label('Reconnect after saving to use the new iwd settings.'))
        if not profile.device.version:
            self.body.addWidget(_label('Could not verify the active version. Reconnect after saving.'))
        self.next.setEnabled(True)

    def _review(self):
        if self.job.isActive() or not self.next.isEnabled():
            return
        if self.protected:
            self.next.setEnabled(False)
            self.intro.setText('Waiting for system authorization to read this profile…')
            link = self.link
            self.job.submit(lambda: self.backend.read(link.name, link.index, authorize=True), self._loaded)
            return
        families = list(self.original.families)
        for i, page in enumerate(self.fields):
            try:
                families[0 if page.saved.version == 4 else 1] = page.proposal()
            except RequestError as exc:
                self.tabs.setCurrentIndex(i)
                self.status.setText(str(exc))
                return
        proposal = replace(self.original, families=tuple(families))
        live = self.live.isChecked()
        try:
            self.original.changes(proposal)
        except RequestError as exc:
            self.status.setText(str(exc))
            return
        review = IPReview(self, self.original, proposal, live)
        try:
            if review.exec() != review.DialogCode.Accepted or self.stop.is_set():
                return
        finally:
            review.deleteLater()
        current = self.parent().general.link
        if not current or (current.name, current.index) != (self.link.name, self.link.index):
            self.status.setText(CHANGED)
            return
        self.mutating = True
        self.access_changed.emit()
        for control in (self.cancel, self.next, self.live, self.tabs, self.pages):
            control.setEnabled(False)
        self.status.setText('Verifying the profile and saving…')
        self.job.submit(lambda: self.backend.apply(self.original, proposal, live), self._done)

    def _done(self, message, error):
        self.mutating = False
        self.access_changed.emit()
        self.intro.setText(error or message)
        self.heading.setText('Check IP settings' if error else 'IP settings saved')
        self.status.clear()
        for control in (self.tabs, self.pages, self.next, self.live):
            control.hide()
        self.cancel.setText('Close')
        self.cancel.setEnabled(True)
        self.parent().refresh_network()

    def reject(self):
        if not self.mutating:
            super().reject()
