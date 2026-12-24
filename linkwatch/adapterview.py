"""The General page and simultaneous adapter overview."""
from __future__ import annotations

from html import escape
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .tracepages import HistoryDelegate
from .tracewidgets import icon
from .controls import FilterReset
from .linktools import gateways
from .traceaxi import TraceChoice, TracePanel
from .trafficgraph import format_rate


def _text(value='', role=''):
    item = QLabel(value)
    item.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        item.setProperty('role', role)
    return item


def _join(values):
    return '\n'.join(map(str, values)) or '—'


def general_values(link, resolvers):
    ipv4 = [a for a in link.addresses if a.version == 4]
    return {
        'IPv4 address': _join(f'{a.ip} /{a.network.prefixlen}' for a in ipv4),
        'Netmask': _join(a.netmask for a in ipv4),
        'IPv6 / prefix': _join(a for a in link.addresses if a.version == 6),
        'MAC address': link.mac or '—',
        'Gateway': _join([*link.gateways, *(f'IPv{v} · on-link default' for v in sorted(link.on_link))]),
        'Adapter DNS': _join(link.dns),
        'DHCPv4 server': _join(link.dhcp),
        'System resolver': _join(resolvers),
    }


class GeneralPage(QFrame):
    refresh_requested = Signal()
    link_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName('generalHost')
        self.link = None
        container = QVBoxLayout(self)
        container.setSpacing(0)
        container.setContentsMargins(0, 0, 0, 0)
        self.legacy = QFrame()
        self.legacy.setObjectName('activityPane')
        container.addWidget(self.legacy)
        layout = QVBoxLayout(self.legacy)
        layout.setContentsMargins(11, 7, 11, 8)
        layout.setSpacing(6)
        header = QHBoxLayout()
        self.heading = _text('', 'section')
        header.addWidget(self.heading)
        self.status = _text('', 'muted')
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        header.addWidget(self.status, 1)
        self.wifi = QPushButton('Wi-Fi…')
        self.router = QPushButton('Router…')
        self.edit_ip = QPushButton('IP settings…')
        self.router.setEnabled(False)
        self.edit_ip.setEnabled(False)
        for button in (self.wifi, self.router, self.edit_ip):
            header.addWidget(button)
        self.copy = QPushButton('Copy details')
        self.copy.setToolTip('Copy local addresses and network settings to the clipboard')
        self.copy.clicked.connect(self.copy_details)
        self.reload = QPushButton('Refresh')
        self.reload.clicked.connect(self.refresh_requested)
        header.addWidget(self.copy)
        header.addWidget(self.reload)
        layout.addLayout(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumHeight(138)
        root = QWidget()
        columns = QHBoxLayout(root)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(10)
        self.fields = {}
        for title, rows in (
            ('LOCAL ADDRESSES', ('IPv4 address', 'Netmask', 'IPv6 / prefix', 'MAC address')),
            ('NETWORK SERVICES', ('Gateway', 'Adapter DNS', 'DHCPv4 server', 'System resolver'))):
            card = QFrame()
            card.setObjectName('metric')
            card.setProperty('networkGroup', True)
            grid = QGridLayout(card)
            grid.setContentsMargins(13, 9, 13, 9)
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(6)
            grid.addWidget(_text(title, 'section'), 0, 0, 1, 2)
            grid.setColumnStretch(1, 1)
            for i, name in enumerate(rows, 1):
                caption = _text(name, 'muted')
                grid.addWidget(caption, i, 0, Qt.AlignmentFlag.AlignTop)
                field = _text('—')
                field.setAccessibleName(name)
                field.setWordWrap(True)
                field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                              Qt.TextInteractionFlag.TextSelectableByKeyboard)
                field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                self.fields[name] = field
                grid.addWidget(field, i, 1)
            grid.setRowStretch(len(rows)+1, 1)
            columns.addWidget(card, 1)
        scroll.setWidget(root)
        layout.addWidget(scroll, 1)
        note = _text('System resolver applies across the computer and may be a local stub. '
                     'A dash means unavailable or unconfigured.', 'muted')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.copy.setEnabled(False)

    def show_link(self, name, link=None, resolvers=(), status='Reading local network settings…'):
        self.heading.setText(f'GENERAL   ·   {name}')
        present = link is not None and link.state != 'MISSING'
        self.link = link if present and name == link.name else None
        hosts = gateways(self.link)
        self.router.setEnabled(bool(hosts))
        self.router.setToolTip('Open router administration · ' + ', '.join(hosts) if hosts else
                               'No usable web gateway on this adapter. Refresh the link details.')
        self.edit_ip.setEnabled(bool(self.link and self.link.index))
        self.edit_ip.setToolTip('Edit IP settings for ' + name if self.edit_ip.isEnabled() else
                                'Refresh the link details before editing IP settings.')
        self.copy.setEnabled(present)
        values = general_values(link, resolvers) if present else {}
        if present and link.dns_source:
            status += f'   ·   DNS from {link.dns_source}'
        self.status.setText(status)
        self.status.setToolTip(escape(status))
        for key, field in self.fields.items():
            value = values.get(key, '—')
            if field.text() != value:
                field.setText(value)
                field.setToolTip(escape(value))
        self.link_changed.emit()

    def copy_details(self):
        if not self.copy.isEnabled():
            return
        lines = [self.heading.text()] + [f'{k} · {v.text()}' for k, v in self.fields.items()]
        QApplication.clipboard().setText('\n'.join(lines))
        self.status.setText('Copied network details')
        self.link_changed.emit()


class AdaptersPage(TracePanel):
    focus_requested = Signal(str)
    manage_requested = Signal()
    history_requested = Signal()
    wifi_requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName('activityPane')
        self.rows = {}
        self.focused = ''
        self.saved = None
        self.trace = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 7, 11, 7)
        layout.setSpacing(6)
        header = QHBoxLayout()
        self.filter = TraceChoice()
        self.filter.setAccessibleName('Adapter list filter')
        self.filter.addItems(('Monitored', 'VPNs and tunnels', 'All adapters'))
        self.filter.currentIndexChanged.connect(self._refilter)
        header.addWidget(self.filter)
        self.filter_reset = FilterReset(self._refilter, ('Adapters', self.filter))
        header.addWidget(self.filter_reset)
        self.summary = _text('', 'muted')
        self.summary.setObjectName('adapterNote')
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        header.addWidget(self.summary, 1)
        self.wifi = QPushButton('Wi-Fi…')
        self.wifi.setToolTip('Browse wireless access points and manage Wi-Fi connections')
        self.wifi.clicked.connect(lambda: self.wifi_requested.emit(self._selected() or self.focused))
        header.addWidget(self.wifi)
        history = QPushButton('VPN history')
        history.setToolTip('Show VPN events and interruptions across monitored adapters')
        history.clicked.connect(self.history_requested)
        header.addWidget(history)
        manage = QPushButton('Select adapters…')
        manage.clicked.connect(self.manage_requested)
        header.addWidget(manage)
        layout.addLayout(header)
        self.table = table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(('Adapter', 'Service / type', 'State', 'Receive', 'Send', 'Handshake'))
        table.setAccessibleName('Adapters and VPN connections')
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(30)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in (0, 1):
            table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setMinimumSectionSize(95)
        table.setMinimumHeight(124)
        for col, width in ((2, 136), (3, 105), (4, 105), (5, 112)):
            table.setColumnWidth(col, width)
            if col in (3, 4, 5):
                table.horizontalHeaderItem(col).setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.itemSelectionChanged.connect(self._describe)
        table.itemActivated.connect(self._activate)
        layout.addWidget(table, 1)
        footer = QHBoxLayout()
        self.detail = _text('', 'muted')
        self.detail.setWordWrap(True)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        footer.addWidget(self.detail, 1)
        self.focus = QPushButton('Show on dashboard')
        self.focus.clicked.connect(self._activate)
        self.focus.setEnabled(False)
        footer.addWidget(self.focus)
        layout.addLayout(footer)

    def set_trace(self, enabled):
        if self.trace == enabled:
            return
        self.trace = enabled
        if enabled:
            self.table.setColumnCount(7)
            self.table.setHorizontalHeaderItem(6, QTableWidgetItem('Receive history'))
            self.table.horizontalHeader().moveSection(6, 3)
            self.table.setColumnWidth(6, 140)
            if not self.table.itemDelegateForColumn(6):
                self.table.setItemDelegateForColumn(6, HistoryDelegate(self))
        else:
            self.table.setColumnCount(6)
        self.table.verticalHeader().setDefaultSectionSize(47 if enabled else 30)
        self.focus.setText('Show on General' if enabled else 'Show on dashboard')
        self._fit()
        self._refilter()

    def _fit(self):
        if self.trace:
            self.table.setColumnHidden(6, self.width() < 990)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _selected(self):
        item = self.table.item(self.table.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _activate(self, *_):
        if self.focus.isEnabled():
            self.focus_requested.emit(self._selected())

    def _describe(self):
        name = self._selected()
        monitored, note = self.rows.get(name, (False, 'No matching adapters.'))
        self.focus.setEnabled(monitored and name != self.focused)
        self.detail.setText(note)
        self.detail.setToolTip(escape(note))

    def _refilter(self, *_):
        if self.saved:
            self.present(*self.saved)

    def present(self, watches, devices, tunnels, settings, colors):
        self.saved = watches, devices, tunnels, settings, colors
        old = self._selected()
        self.focused = settings.interface
        names = list(dict.fromkeys([*watches, *devices]))
        mode = self.filter.currentIndex()
        if mode == 0:
            names = list(watches)
        elif mode == 1:
            names = [n for n in names if n in tunnels]
        extra = sum(name not in watches for name in tunnels)
        summary = f'{len(watches)} monitored'
        if extra:
            summary += f'   ·   {extra} more tunnel{"s" if extra != 1 else ""} detected'
        self.summary.setText(summary)
        self.summary.setToolTip(escape(summary))
        self.rows = {}
        table = self.table
        table.blockSignals(True)
        table.setUpdatesEnabled(False)
        table.setRowCount(len(names))
        now = time.time()
        for row, name in enumerate(names):
            watch, device, tunnel = watches.get(name), devices.get(name), tunnels.get(name)
            state = watch.current.state if watch else 'Not monitored'
            kind = ('Not present' if not device else 'Wi-Fi' if device.wireless else
                    'Ethernet' if device.physical else 'Virtual')
            reason = ('Each row counts its own traffic. A tunnel and its physical adapter can carry the same bytes.'
                      if watch else 'Tick this adapter in Preferences to monitor its traffic and events.')
            handshake = '—'
            if tunnel:
                kind = tunnel.title
                if watch:
                    state = tunnel.state
                    handshake = tunnel.handshake_text(now)
                else:
                    state = 'Not monitored'
                reason = f'{tunnel.evidence}. {tunnel.reason}.'
                if not watch:
                    reason += ' Tick this adapter in Preferences to monitor it.'
                elif tunnel.protocol == 'WireGuard':
                    reason += (' No handshake data available to this user.' if tunnel.handshake is None
                               else ' An idle peer can go quiet without disconnecting.')
            alias = settings.aliases.get(watch.identity if watch else device.identity)
            label = name if not alias else f'{name} · {alias}'
            self.rows[name] = bool(watch), reason
            pair = watch.history[-1][0] if watch and watch.history and watch.current.state == 'UP' else None
            values = (label, kind, state, format_rate(pair[0] if pair else None),
                      format_rate(pair[1] if pair else None), handshake)
            for col, value in enumerate(values):
                item = table.item(row, col)
                if item is None:
                    item = QTableWidgetItem()
                    if col in (3, 4, 5):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    table.setItem(row, col, item)
                if item.text() != value:
                    item.setText(value)
                item.setToolTip(escape(value + ' · ' + reason))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, name)
                    if self.trace:
                        glyph = (('vpn' if tunnel.vpn else 'tunnel') if tunnel else
                                 'wifi' if device and device.wireless else 'ethernet')
                        item.setIcon(icon(glyph, colors.accent if name == self.focused else colors.muted, axi=bool(colors.ink)))
                    elif not item.icon().isNull():
                        item.setIcon(QIcon())
                    font = item.font()
                    font.setBold(name == self.focused)
                    item.setFont(font)
                ink = colors.muted if not watch else colors.fg
                if watch and col == 2:
                    ink = colors.state_ink(state)
                if watch and col in (3, 4) and pair:
                    ink = (colors.rx or colors.accent) if col == 3 else colors.tx
                item.setForeground(QColor(ink))
        if names:
            chosen = old if old in names else self.focused if self.focused in names else names[0]
            if self._selected() != chosen or not table.selectedItems():
                table.selectRow(names.index(chosen))
        table.setUpdatesEnabled(True)
        table.blockSignals(False)
        self._describe()
