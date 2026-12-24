"""The live Network activity tab. Socket data never enters the event model."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from functools import lru_cache
from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox,
    QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QPushButton, QSizePolicy, QTableView, QVBoxLayout)

from .activity import plain
from .firewall import Draft
from .trafficgraph import format_rate
from .controls import FilterReset, list_status
from .traceaxi import TraceChoice, TracePanel
from .tracewidgets import Inspector, icon, mono, status_color, tint
from .activitycontroller import ActivityController, ReverseNames, ViewState
from .activitystore import UsageWorker
from .core import state_dir
from .usage import Credit, Interval
from .usageview import Applications, UsageView, match_style


def _label(text='', role='', *, selectable=False):
    item = QLabel()
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setText(text)
    if role:
        item.setProperty('role', role)
    if selectable:
        item.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                     Qt.TextInteractionFlag.TextSelectableByKeyboard)
    return item


def _time(timestamp, date=False):
    if timestamp is None:
        return '—'
    return datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d  %H:%M:%S' if date else '%H:%M:%S')


def _tooltip(text):
    return '<span>' + escape(text).replace('\n', '<br>') + '</span>'


def _owner_text(row):
    item = row.socket
    if item.owners:
        return '  ·  '.join(f'{o.name} (PID {o.pid})' for o in item.owners[:8]) + (
            f'  ·  +{len(item.owners) - 8} more' if len(item.owners) > 8 else '')
    return {'Restricted': 'Another user · process details are restricted',
            'Exited or changed': 'Process exited or changed during the scan'}.get(
                item.owner_status, 'No readable process matched this socket')


def _cells(row, listening):
    item = row.socket
    state = ('Last observed' if row.missing_since is not None else
             'Stale' if row.stale else item.state_name)
    return (item.application, item.protocol + str(item.local.ip.version), str(item.local),
            item.binding if listening else (str(item.peer) if item.peer else '—'),
            state, item.route.label if listening else row.direction, item.route.label)


def _pid(socket):
    return socket.owners[0].pid if len(socket.owners) == 1 else None


@lru_cache(maxsize=128)
def _initial(letter, ink, panel, outline=''):
    # Cache a single glyph, never a process name, address or owner record.
    pix = QPixmap(42, 42)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    if outline:
        p.fillRect(pix.rect(), QColor(outline))
        p.fillRect(pix.rect().adjusted(6, 6, -6, -6), QColor(panel))
    else:
        p.setBrush(QColor(tint(panel, ink, .14)))
        p.drawRoundedRect(pix.rect(), 6, 6)
    p.setPen(QColor(ink))
    p.setFont(mono(25))
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, letter)
    p.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


class SocketModel(QAbstractTableModel):
    headings = (('Application', 'Protocol', 'Local endpoint', 'Remote endpoint', 'State', 'Direction', 'Route hint'),
                ('Application', 'Protocol', 'Local endpoint', 'Bind scope', 'State', 'Adapter hint', 'Route hint'))

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_rows = ()
        self._labels = {}
        self._search_text = {}
        self._fixed = mono(12)
        self.keys = []
        self.records = {}
        self.findings = {}
        self.shown_findings = {}
        self.matches_only = False
        self.listening = False
        self.protocol = self.family = self.query = ''
        self.hide_loopback = False
        self.routes = None
        self.column = 0
        self.descending = False
        self.colors = None
        self.trace = False

    @property
    def all_rows(self):
        return self._all_rows

    @all_rows.setter
    def all_rows(self, rows):
        # Row and Socket are immutable. Never carry endpoints, routes or process
        # names across inventories, including pause, hide and adapter changes.
        if rows is not self._all_rows or not isinstance(rows, tuple):
            self._labels.clear()
            self._search_text.clear()
            self._all_rows = rows

    def _labels_for(self, row):
        if row.key not in self._labels:
            self._labels[row.key] = _cells(row, row.socket.listener)
        return self._labels[row.key]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 7

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if self.trace and section == 5:
                return 'PID'
            if self.trace and self.listening and section == 6:
                return 'Adapter hint'
            return self.headings[self.listening][section]
        return None

    def row_at(self, index):
        if index.isValid() and 0 <= index.row() < len(self.keys):
            return self.records[self.keys[index.row()]]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.row_at(index)
        if row is None:
            return None
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if self.trace and col == 5:
                return str(_pid(row.socket) or '—')
            return self._labels_for(row)[col]
        hit = self.shown_findings.get(row.key)
        if hit:
            if role == Qt.ItemDataRole.AccessibleDescriptionRole:
                return hit.details
            if self.colors:
                style = match_style(self.colors, role, col, hit.trusted, 2 if self.listening else 3)
                if style is not None:
                    return style
        if self.trace and role == Qt.ItemDataRole.FontRole and col in (1, 2, 3, 5, 6):
            return self._fixed
        if self.trace and self.colors and role == Qt.ItemDataRole.DecorationRole:
            c = self.colors
            if col == 0:
                name = row.socket.application
                if c.ink:
                    return _initial(name[:1].upper(), c.fg if row.socket.owners else c.muted, c.card, c.ink)
                inks = (c.accent, c.tx, c.warn, c.rx or c.muted)
                ink = inks[sum(map(ord, name)) % len(inks)] if row.socket.owners else c.muted
                return _initial(name[:1].upper(), ink, c.panel)
            if col == 6 and row.socket.route.vpn:
                return icon('vpn', c.accent, 15, axi=bool(c.ink))
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == (5 if self.listening and not self.trace else 6):
                text = row.socket.route.detail
            elif col == 0 or self.trace and col == 5:
                text = _owner_text(row)
            else:
                text = self._labels_for(row)[col]
            return _tooltip(hit.details + '\n\n' + text if hit else text)
        if role == Qt.ItemDataRole.ForegroundRole and self.colors:
            if row.missing_since is not None or row.stale:
                return QColor(self.colors.muted)
            if col == 4 and row.socket.state_name in ('Listening', 'Established', 'Bound'):
                return QColor(self.colors.good)
            if col == 1 or (col == 6 and row.socket.route.vpn and row.socket.route.evidence == 'route'):
                return QColor(self.colors.accent)
        return None

    def _matches(self, row):
        item = row.socket
        if self.listening != item.listener or not item.route.matches(self.routes):
            return False
        if self.protocol and item.protocol != self.protocol:
            return False
        if self.family and item.local.ip.version != self.family:
            return False
        if self.hide_loopback and (item.local.loopback or (item.peer and item.peer.loopback)):
            return False
        finding = self.findings.get(id(item))
        if self.matches_only and not finding:
            return False
        if self.query:
            if finding and self.query in finding.summary.casefold():
                return True
            if row.key not in self._search_text:
                self._search_text[row.key] = (' '.join(self._labels_for(row)) + ' ' + _owner_text(row)).casefold()
            return self.query in self._search_text[row.key]
        return True

    def _sort_key(self, row):
        item = row.socket
        if self.column == 0:
            return item.application.casefold()
        if self.column == 1:
            return item.table
        if self.column == 2:
            return item.local.sort_key
        if self.column == 3 and not self.listening:
            return item.peer.sort_key if item.peer else (0,)
        if self.trace and self.column == 5:
            return _pid(item) or 0
        return self._labels_for(row)[self.column].casefold()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if 0 <= column < 7:
            self.column = column
            self.descending = order == Qt.SortOrder.DescendingOrder
            self.reconcile()

    def reconcile(self):
        # Diff row keys instead of recreating a QTableWidget every two seconds.
        # Only reorder when necessary, remapping persistent selection indexes.
        rows = [r for r in self.all_rows if self._matches(r)]
        rows.sort(key=lambda r: (self._sort_key(r), r.key), reverse=self.descending)
        records = {r.key: r for r in rows}
        desired = list(records)
        prior = self.shown_findings
        self.shown_findings = {r.key: hit for r in rows if (hit := self.findings.get(id(r.socket)))}
        removed = []
        for i, key in enumerate(self.keys):
            if key not in records:
                if removed and removed[-1][1] == i - 1:
                    removed[-1][1] = i
                else:
                    removed.append([i, i])
        if len(removed) > 64:
            # Thousands of alternating single-row changes are more expensive
            # than a single reset. The view restores the selected socket key.
            self.beginResetModel()
            self.keys, self.records = desired, records
            self.endResetModel()
            return
        parent = QModelIndex()
        for start, end in reversed(removed):
            self.beginRemoveRows(parent, start, end)
            del self.keys[start:end+1]
            self.endRemoveRows()
        added = [k for k in desired if k not in self.records]
        previous, self.records = self.records, records
        if added:
            self.beginInsertRows(parent, len(self.keys), len(self.keys) + len(added) - 1)
            self.keys.extend(added)
            self.endInsertRows()
        if self.keys != desired:
            self.layoutAboutToBeChanged.emit()
            before = self.persistentIndexList()
            positions = {key: i for i, key in enumerate(desired)}
            after = [self.index(positions[self.keys[x.row()]], x.column()) for x in before]
            self.keys = desired
            self.changePersistentIndexList(before, after)
            self.layoutChanged.emit()
        changed = [i for i, key in enumerate(self.keys) if key in previous and
                   (previous[key].socket != records[key].socket or
                    previous[key].socket.route != records[key].socket.route or
                    previous[key].stale != records[key].stale or
                    previous[key].missing_since != records[key].missing_since or
                    previous[key].evidence != records[key].evidence or
                    prior.get(key) != self.shown_findings.get(key))]
        if changed:
            self.dataChanged.emit(self.index(changed[0], 0), self.index(changed[-1], 6))


def _socket_rates(row, traffic):
    """Only pair a rate with the exact socket observation that supplied it."""
    current = not row.socket.listener and row.missing_since is None and not row.stale
    flow = next((f for f in traffic.flows if f.socket is row.socket), None) if current else None
    rates = flow.rates(traffic.elapsed) if flow and traffic.elapsed > 0 else None
    reason = flow.reason if flow else 'No current TCP interval for this socket.'
    return format_rate(rates[0] if rates else None), format_rate(rates[1] if rates else None), reason


class SocketDetails(QDialog):
    """Freeze one observation so a selection change cannot retarget a lookup."""
    def __init__(self, row, resolver, parent):
        super().__init__(parent)
        self.setWindowTitle('LinkWatch · Socket details')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName('socketDetails')
        self.resolver = resolver
        self.resolver.finished.connect(self.lookup_done)
        item = row.socket
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 16)
        box.setSpacing(10)
        title = _label(item.application, 'section')
        title.setWordWrap(True)
        box.addWidget(title)
        self.socket_key = row.key
        self.match = _label('', selectable=True)
        self.match.setWordWrap(True)
        self.match.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        box.addWidget(self.match)
        self.show_match(parent.model.findings.get(id(item)), parent.model.colors)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        box.addLayout(grid)

        def detail(caption, value, *, single_line=False):
            n = grid.rowCount()
            grid.addWidget(_label(caption, 'muted'), n, 0, Qt.AlignmentFlag.AlignTop)
            if single_line:
                # A full reverse name can be 253 characters with no spaces.
                # Keep the original copyable even when it exceeds the dialog.
                label = QLineEdit(value)
                label.setAccessibleName(caption)
                label.setReadOnly(True)
                label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                label.setCursorPosition(0)
            else:
                label = _label(value, selectable=True)
                label.setWordWrap(True)
            grid.addWidget(label, n, 1)
            return label

        detail('Owner', _owner_text(row))
        detail('Socket', f'{item.protocol}  ·  IPv{item.local.ip.version}  ·  {item.state_name}')
        detail('Local endpoint', str(item.local))
        if item.listener:
            detail('Bind scope', item.binding)
        else:
            detail('Remote endpoint', str(item.peer) if item.peer else '—')
            detail('Direction', row.direction + (f'  ·  observed {row.evidence}' if row.evidence else ''))
            if parent.model.trace and item.protocol == 'TCP':
                rx, tx, reason = _socket_rates(row, parent.state.traffic)
                detail('TCP rates', f'RX {rx}    Sent (ACK) {tx}').setToolTip(_tooltip(reason))
        detail('Bound interface', item.interface or ('No explicit binding' if item.has_cookie else 'Unavailable'))
        detail('Adapter hint' if item.listener else 'Route hint', item.route.detail)
        detail('First observed', _time(row.first, True))
        detail('Last observed', _time(row.last, True))
        if item.listener:
            note = 'A local bind does not establish whether a firewall allows access.'
        elif item.protocol == 'UDP':
            note = 'A default UDP peer does not prove data was transferred.'
        elif row.evidence:
            note = 'Direction is inferred from a TCP handshake observed during this session.'
        else:
            note = 'LinkWatch did not see the handshake. Port numbers alone cannot establish direction.'
        guidance = _label(note + ' Socket data covers all interfaces in this network namespace.', 'muted')
        guidance.setWordWrap(True)
        box.addWidget(guidance)
        self.target = item.peer or item.local
        lookup_allowed = not self.target.ip.is_unspecified
        if lookup_allowed:
            self.name = detail('Reverse name', 'Not requested', single_line=True)
            info = _label('A lookup sends this IP to your system resolver. A name can change and does '
                          'not identify a website you visited.', 'muted')
            info.setWordWrap(True)
            box.addWidget(info)
        box.addStretch()
        buttons = QHBoxLayout()
        copy = QPushButton('Copy IP')
        copy.setToolTip('Copy the remote IP, or the local IP for a listening port')
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.target.address))
        buttons.addWidget(copy)
        if lookup_allowed:
            self.lookup = QPushButton('Look up name')
            self.lookup.clicked.connect(self.request_name)
            buttons.addWidget(self.lookup)
        buttons.addStretch()
        close = QPushButton('Close')
        close.setDefault(True)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        box.addLayout(buttons)
        self.finished.connect(self.resolver.cancel)
        # Reserve the real wrapped height for shared process names.
        self.ensurePolished()
        width = max(530, self.minimumSizeHint().width())
        self.resize(width, max(390, box.totalHeightForWidth(width)))

    def show_match(self, hit, colors):
        self.match.setText(hit.details if hit else '')
        self.match.setVisible(bool(hit))
        status_color(self.match, (colors.good if hit.trusted else colors.warn) if hit and colors else '')

    def request_name(self):
        self.name.setText('Looking up…')
        self.name.setToolTip('')
        self.lookup.setEnabled(False)
        self.resolver.lookup(self.target.address)

    def lookup_done(self, text):
        self.name.setText(text)
        self.name.setCursorPosition(0)
        self.name.setToolTip(_tooltip(text))
        self.lookup.setEnabled(True)


class SocketInspector(Inspector):
    """Follow a selected socket key. Never let a name cross row boundaries."""
    def __init__(self, page):
        super().__init__('Connection details', page.table)
        self.resolver = ReverseNames(self)
        self.resolver.finished.connect(self._resolved)
        self.target = None
        self.rates = _label('')
        self.rates.setTextFormat(Qt.TextFormat.RichText)
        self.rates.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.box.insertWidget(1, self.rates)
        self.name = QLineEdit()
        self.name.setAccessibleName('Reverse name')
        self.name.setReadOnly(True)
        self.name.hide()
        self.box.insertWidget(self.box.count()-1, self.name)
        self.copy = QPushButton('Copy address')
        self.copy.clicked.connect(page.copy_address)
        self.lookup = QPushButton('Look up name')
        self.lookup.setToolTip('Send this IP to your system resolver. A reverse name can change.')
        self.lookup.clicked.connect(self.request)
        self.actions.addWidget(self.copy)
        self.actions.addWidget(self.lookup)

    def clear(self):
        if self.target is not None:
            self.resolver.clear()
            self.target = None
            self.name.clear()
            self.name.hide()
            self.rates.clear()
            self.rates.setToolTip('')
            super().clear()

    def request(self):
        if self.target and self.lookup.isEnabled():
            self.name.setText('Looking up…')
            self.name.show()
            self.lookup.setEnabled(False)
            self.resolver.lookup(self.target[1])

    def _resolved(self, value):
        if self.target:
            self.name.setText(value)
            self.name.setCursorPosition(0)
            self.lookup.setEnabled(True)

    def show_row(self, row, traffic, c, hit=None):
        item = row.socket
        endpoint = item.peer or item.local
        target = row.key, endpoint.address
        changed = self.target != target
        if changed:
            self.clear()
            self.target = target
            self.lookup.setEnabled(not endpoint.ip.is_unspecified)
        self.heading.setText('Listening port' if item.listener else 'Connection details')
        fields = [('Process ID', _pid(item) or '—'), ('Protocol', item.protocol+str(item.local.ip.version)),
                  ('Local endpoint', item.local),
                  ('Bind scope', item.binding) if item.listener else ('Remote endpoint', item.peer or '—')]
        if not item.listener:
            fields.append(('Direction', row.direction))
        fields += [('State', _cells(row, item.listener)[4]), ('Adapter hint' if item.listener else 'Route hint', item.route.label),
                   ('First observed', _time(row.first)), ('Last observed', _time(row.last))]
        rx, tx, reason = _socket_rates(row, traffic)
        self.rates.setVisible(not item.listener)
        self.rates.setText(f'<span style="color:{c.rx or c.accent}">↙ RX {rx}</span>'
                           f' &nbsp; &nbsp; <span style="color:{c.tx}">↗ Sent (ACK) {tx}</span>')
        self.rates.setToolTip(reason)
        note = item.route.detail
        if item.listener:
            note += ' A local bind does not establish reachability.'
        elif item.protocol == 'UDP':
            note += ' A default peer does not prove transfer.'
        if not endpoint.ip.is_unspecified:
            note += '\n\nLook up name sends this IP to your system resolver.'
        if hit:
            fields.insert(0, ('Related peer' if hit.related else 'List match', hit.indicator))
            note = hit.details + '\n\n' + note
        self.present(item.application, fields, note, changed=changed, colors=c)


class ActivityPage(TracePanel):
    lists_requested = Signal()
    clear_failed = Signal()
    firewall_requested = Signal(object)

    def __init__(self, boot, parent=None, *, data_path=None):
        super().__init__(parent)
        self.setObjectName('activityPane')
        self.controller = ActivityController(boot, self)
        self.worker = UsageWorker(data_path or state_dir() / 'activity.sqlite3')
        self.clear_timer = QTimer(self)
        self.clear_timer.setInterval(120)
        self.clear_timer.timeout.connect(self._clear_result)
        self.usage = UsageView(self.worker)
        self.applications = Applications()
        self.active = False
        self.view = 0
        self.baselines = {}
        self.monitored = {}
        self.known_interfaces = ()
        self.controller.measured.connect(self._record)
        self.resolver = ReverseNames(self)
        self.dialog = None
        self.watch = None
        self.match_expiry = QTimer(self)
        self.match_expiry.setSingleShot(True)
        self.match_expiry.timeout.connect(self._indicators_changed)
        self.state = ViewState()
        self._batch = False
        self._selected_key = None
        self.model = SocketModel(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(5)

        nav = QHBoxLayout()
        self.nav = nav
        nav.setSpacing(6)
        self.views = QButtonGroup(self)
        for i, caption in enumerate(('Connections', 'Listening ports', 'Applications', 'Usage')):
            button = QPushButton(caption)
            button.setCheckable(True)
            button.setChecked(i == 0)
            self.views.addButton(button, i)
            nav.addWidget(button)
        self.views.idClicked.connect(self._switch)
        nav.addSpacing(6)
        self.interface = ''
        self.adapter = _label('', 'muted')
        self.adapter.setObjectName('adapterNote')
        self.adapter.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        nav.addWidget(self.adapter, 1)
        self.status = _label('', 'muted')
        nav.addWidget(self.status)
        layout.addLayout(nav)

        bar = QHBoxLayout()
        self.filters = bar
        bar.setSpacing(6)
        self.scope = TraceChoice()
        self.scope.setAccessibleName('Adapter and VPN filter')
        self.scope.setToolTip('Filter this network namespace by local route estimate, explicit binding or local address. '
                              'VPN routes requires a kernel route estimate. The dashboard option follows the selected adapter.')
        self.scope.addItem('All interfaces', 'all')
        self.scope.addItem('Dashboard', 'focus')
        self.scope.addItem('Monitored', 'monitored')
        self.scope.addItem('VPN routes', 'vpn')
        self.scope.addItem('Unknown adapter', 'unknown')
        self.scope.setMaximumWidth(175)
        self.scope.currentIndexChanged.connect(self._filter)
        bar.addWidget(self.scope)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Filter app, PID, IP or port…')
        self.search.setAccessibleName('Filter sockets by application, process ID, address or port')
        self.search.setMaxLength(128)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(85)
        bar.addWidget(self.search, 1)
        self.protocol = TraceChoice()
        self.protocol.setAccessibleName('Protocol')
        self.protocol.addItems(['All protocols', 'TCP', 'UDP'])
        self.family = TraceChoice()
        self.family.setAccessibleName('Address family')
        self.family.addItems(['Any IP', 'IPv4', 'IPv6'])
        self.hide_loopback = QCheckBox('Hide loopback')
        self.pause = QPushButton('Pause')
        self.pause.setCheckable(True)
        self.pause.setToolTip('Freeze this view and stop socket collection')
        for item in (self.protocol, self.family, self.hide_loopback, self.pause):
            bar.addWidget(item)
        self.matches = QPushButton('Matches')
        self.matches.setAccessibleName('Show only connections, related binds or apps with list matches')
        self.matches.setCheckable(True)
        self.matches.hide()
        self.matches.toggled.connect(self._filter)
        bar.insertWidget(2, self.matches)
        self.pause.toggled.connect(self.controller.set_paused)
        self.search.textChanged.connect(self._filter)
        self.protocol.currentIndexChanged.connect(self._filter)
        self.family.currentIndexChanged.connect(self._filter)
        self.hide_loopback.toggled.connect(self._filter)
        layout.addLayout(bar)

        self.table = QTableView()
        self.table.setAccessibleName('Live connections')
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setMinimumHeight(107)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(25)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.horizontalHeader().setMinimumSectionSize(54)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.activated.connect(self.inspect)
        self.table.selectionModel().selectionChanged.connect(self._selection)
        self.empty = _label('', 'muted')
        self.empty.setParent(self.table.viewport())
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.table.viewport().installEventFilter(self)
        content = QHBoxLayout()
        content.setSpacing(8)
        content.addWidget(self.table, 1)
        self.inspector = SocketInspector(self)
        content.addWidget(self.inspector)
        # A nested layout with an explicit stretch keeps half the height even
        # when both its children are hidden. The socket table already expands.
        layout.addLayout(content)
        layout.addWidget(self.applications, 1)
        layout.addWidget(self.usage, 1)
        self.applications.hide()
        self.usage.hide()
        footer = QHBoxLayout()
        self.brief = _label('', 'muted')
        self.brief.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.filter_reset = FilterReset(self._filter, ('Adapter', self.scope), ('Search', self.search),
                                        ('Protocol', self.protocol), ('Address family', self.family),
                                        ('Hide loopback', self.hide_loopback), ('Matches', self.matches))
        footer.addWidget(self.filter_reset)
        footer.addWidget(self.brief, 1)
        self.lists_button = QPushButton('Lists…')
        self.lists_button.clicked.connect(self.lists_requested)
        footer.addWidget(self.lists_button)
        self.refresh_lists = QPushButton()
        self.refresh_lists.clicked.connect(lambda: self.watch.check(True))
        list_status(self.lists_button, self.refresh_lists, self.watch)
        footer.addWidget(self.refresh_lists)
        self.history = QPushButton('View history')
        self.history.setToolTip('Choose an application to see its observed TCP usage across all interfaces.')
        self.history.clicked.connect(self._view_history)
        self.history.hide()
        footer.addWidget(self.history)
        self.copy = QPushButton('Copy address')
        self.copy.setToolTip('Copy the endpoint including its port (Ctrl+C)')
        self.copy.clicked.connect(self.copy_address)
        self.details = QPushButton('Details…')
        self.details.setToolTip('Inspect this observation or look up an IP address')
        self.details.clicked.connect(self.inspect)
        footer.addWidget(self.copy)
        footer.addWidget(self.details)
        layout.addLayout(footer)
        self.applications.activated.connect(self.inspect)
        self.applications.selectionModel().selectionChanged.connect(self._selection)
        for view in (self.table, self.applications):
            shortcut = QShortcut(QKeySequence.StandardKey.Copy, view)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.copy_address)
        self.firewall_enabled = False
        for table in (self.table, self.applications):
            table.customContextMenuRequested.connect(lambda point, view=table: self._firewall_menu(view, point))
        self.controller.changed.connect(self.present)
        self.controller.invalidated.connect(self._cancel)
        self._filter()

    def set_watch(self, watch):
        self.watch = watch
        watch.changed.connect(self._indicators_changed)
        self._indicators_changed()

    def _check_matches(self):
        self.match_expiry.stop()
        previous = self.model.findings
        findings = {}
        if ((self.active or self.controller.visible) and self.view < 3 and self.watch
                and self.state.status in ('Live', 'Partial visibility')):
            findings, seconds = self.watch.current(self.state.rows)
            if seconds:
                self.match_expiry.start(min(60_000, int(seconds * 1000) + 10))
        self.model.findings = findings
        if self.dialog:
            hit = next((findings.get(id(r.socket)) for r in self.state.rows
                        if r.key == self.dialog.socket_key), None)
            self.dialog.show_match(hit, self.model.colors)
        return previous != findings

    def _indicators_changed(self):
        list_status(self.lists_button, self.refresh_lists, self.watch)
        if self._check_matches() or self.matches.isChecked():
            self._filter()
        else:
            self._match_button()

    def _match_button(self):
        available = bool(self.watch and self.watch.selected and self.watch.mode != 'off')
        self.matches.setVisible(available and self.view != 3)
        if not available:
            self.matches.setToolTip('')
            self.matches.setAccessibleDescription('')
            return
        if self.view == 2:
            groups = [node for node in self.applications.entries.roots if node.hits]
            count, trusted = len(groups), sum(node.trusted for node in groups)
        else:
            count = len(self.model.shown_findings)
            trusted = sum(hit.trusted for hit in self.model.shown_findings.values())
        label = ('connection', 'listening port', 'application', '')[self.view]
        if count != 1:
            label += 's'
        ready = self.watch.lists_ready
        self.matches.setText(f'Matches · {count:,}' if ready else 'Waiting…')
        self.matches.setEnabled(bool(count or self.matches.isChecked()))
        tip = (f'{count:,} matching {label} within the current filters. Show only matches. '
               'A warning is a reason to investigate. A list match alone cannot prove malicious activity.'
               if ready else 'No current list is available. Check Preferences → Lists.')
        if trusted:
            tip += f' {trusted:,} trusted only. Watch matches take priority.'
        if self.view == 1:
            tip += ' A match can come from an application name or a peer sharing the local bind.'
        tip += '\n\n' + self.watch.summary()
        self.matches.setToolTip(_tooltip(tip))
        self.matches.setAccessibleDescription(tip)
        c = self.model.colors
        good = bool(count and count == trusted)
        self.matches.setIcon(icon('good' if good else 'alert', c.good if good else c.warn if count else c.muted,
                                  15, axi=bool(c.ink)) if c and not self.matches.isChecked() else QIcon())

    def set_appearance(self, colors):
        self.model.colors = colors
        self._match_button()
        self.table.viewport().update()
        self.applications.entries.colors = colors
        self.applications.viewport().update()
        self.usage.set_appearance(colors)

    def set_trace(self, enabled):
        self.usage.set_trace(enabled)
        if enabled != self.model.trace:
            self.model.trace = enabled
            header = self.table.horizontalHeader()
            header.moveSection(header.visualIndex(5), 1 if enabled else 5)
            self.table.setColumnHidden(6, self.model.listening and not enabled)
            self.table.setIconSize(QSize(21, 21) if enabled else QSize(16, 16))
            self.table.verticalHeader().setDefaultSectionSize(32 if enabled else 25)
            self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 6)
            self.filters.removeWidget(self.search)
            self.filters.insertWidget(0 if enabled else 1, self.search, 1)
            if enabled:
                self.nav.addWidget(self.pause)
            else:
                self.filters.addWidget(self.pause)
            self.layout().setSpacing(9 if enabled else 5)
            self.layout().setContentsMargins(10, 9 if enabled else 6, 10, 9 if enabled else 6)
            self._fit_columns(self.table.viewport().width())
            self._filter()
        else:
            self._selection()
            self._summary()
        self._pause_icon()

    def _pause_icon(self):
        if self.model.trace and self.model.colors:
            self.pause.setIcon(icon('play' if self.controller.paused else 'pause', self.model.colors.muted, 14, axi=bool(self.model.colors.ink)))
        else:
            self.pause.setIcon(QIcon())

    def eventFilter(self, obj, event):
        if obj is self.table.viewport() and event.type() == QEvent.Type.Resize:
            self.empty.setGeometry(obj.rect().adjusted(6, 0, -6, 0))
            if event.size().width() != event.oldSize().width():
                self._fit_columns(event.size().width())
        return super().eventFilter(obj, event)

    def _fit_columns(self, width):
        # The final column expands. Users can widen address columns for IPv6.
        if self.model.trace:
            flexible = max(325, width-374)
            app = int(.26*flexible)
            local = int(.37*flexible)
            for i, size in enumerate((app, 81, local, flexible-app-local, 107, 66, 117)):
                self.table.setColumnWidth(i, size)
            return
        fixed = (78, 102, 106, 0 if self.model.listening else 117)
        flexible = max(330, width - sum(fixed))
        app = int(.28 * flexible)
        local = int(.36 * flexible)
        for i, w in enumerate((app, fixed[0], local, flexible-app-local, fixed[1], fixed[2])):
            self.table.setColumnWidth(i, w)

    def _firewall_draft(self, view, index):
        if (not self.firewall_enabled or not index.isValid() or self.controller.paused
                or self.state.status in ('Stale', 'Off', 'Unavailable', 'Paused')):
            return None
        if view is self.applications:
            node = index.internalPointer()
            if node.level != 2 or not node.flows:
                return None
            row = next((r for r in self.state.rows if r.socket is node.flows[0].socket), None)
        else:
            row = self.model.row_at(index)
        if not row or row.stale or row.missing_since is not None or not (row.socket.listener or row.socket.peer):
            return None
        return Draft.from_row(row)

    def rule_choices(self):
        """Copy only the fields offered by a live context menu before clearing the tab."""
        if self.controller.paused or self.state.status in ('Stale', 'Off', 'Unavailable', 'Paused'):
            return ()
        return tuple(dict.fromkeys(replace(Draft.from_row(row), source=owner.name)
                                   for row in self.state.rows if not row.stale and row.missing_since is None
                                   and (row.socket.listener or row.socket.peer)
                                   for owner in row.socket.owners if owner.name))

    def _firewall_menu(self, view, point):
        # Freeze the endpoint before showing a popup. New samples can move the row.
        draft = self._firewall_draft(view, view.indexAt(point))
        if draft:
            menu = QMenu(self)
            action = menu.addAction('Create firewall rule…')
            action.triggered.connect(lambda: self.firewall_requested.emit(draft)
                                     if self.firewall_enabled and self.active else None)
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(view.viewport().mapToGlobal(point))

    def configure(self, settings, clear=False):
        self.firewall_enabled = settings.firewall_enabled
        for view in (self.table, self.applications):
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu if self.firewall_enabled else
                                      Qt.ContextMenuPolicy.DefaultContextMenu)
        save_adapter = settings.save_adapter_usage
        save_apps = settings.save_app_usage
        if clear or save_adapter != self.usage.save_adapter:
            self.baselines.clear()
        reset = clear or save_apps != self.usage.save_apps
        if clear:
            self.worker.clear()
            self.clear_timer.start()
        self.controller.configure(settings.activity_mode, settings.activity_interval, reset=reset)
        self.usage.configure(settings.activity_mode, save_adapter, save_apps, clear)
        self._summary()

    def _clear_result(self):
        result = self.worker.take_clear_result()
        if result is not None:
            self.clear_timer.stop()
            if not result:
                self.clear_failed.emit()

    def _record(self, block):
        save = self.usage.save_adapter if block.scope == 'adapter' else self.usage.save_apps
        self.worker.submit(block, save)
        self.usage.dirty = True

    @property
    def adapter_baseline(self):
        return self.baselines.get(self.interface)

    @adapter_baseline.setter
    def adapter_baseline(self, value):
        self.baselines[self.interface] = value

    def record_adapter(self, old, new, delta, identity, boot):
        key = identity or 'interface:' + new.interface
        if (self.controller.closed or self.controller.boot != boot
                or self.monitored.get(new.interface) != key):
            return
        # Identity by object ties the interval to this monitor generation.
        # A focus change keeps each chain. Clear, rebind and opt-in break it.
        baseline = self.baselines.get(new.interface)
        if baseline and new.mono <= baseline.mono:
            return
        if old is not None and baseline is old and delta is not None:
            credit = Credit(key, '', *delta)
            self._record(Interval('adapter', old.wall, new.wall, new.mono - old.mono, (credit,)))
        self.baselines[new.interface] = new

    def set_adapter(self, interface, identity='', *, watches=None, reset=True):
        self.interface = plain(interface, 32)
        key = identity or 'interface:' + interface
        if watches is None:
            self.baselines.clear()
            self.monitored = {interface: key}
        else:
            self.monitored = {name: w.identity or 'interface:' + name for name, w in watches.items()}
            self.baselines = {name: value for name, value in self.baselines.items()
                              if name in watches and value is watches[name].previous}
        self.usage.set_adapter(self.interface, key)
        self.set_interfaces(self.known_interfaces, self.controller.vpn_interfaces, force=True)
        if reset:
            self.controller.reset()
            self.search.clear()

    def set_interfaces(self, names, vpns, *, force=False):
        names = tuple(names)
        self.controller.vpn_interfaces = frozenset(vpns)
        if not force and self.known_interfaces == names:
            return
        self.known_interfaces = names
        current = self.scope.currentData()
        self.scope.blockSignals(True)
        while self.scope.count() > 5:
            self.scope.removeItem(5)
        for name in dict.fromkeys((*self.monitored, *names)):
            self.scope.addItem(plain(name, 32), 'if:' + name)
        self.scope.setCurrentIndex(max(0, self.scope.findData(current)))
        self.scope.blockSignals(False)
        self._filter()

    def _route_selection(self):
        value = self.scope.currentData()
        if value == 'all':
            return None
        if value == 'focus':
            return {self.interface}
        if value == 'monitored':
            return set(self.monitored)
        if value == 'vpn' and self.view == 1:
            return 'vpn-binding'
        return {value[3:]} if value.startswith('if:') else value

    def _cancel(self):
        self.inspector.clear()
        self.resolver.clear()
        if self.dialog is not None:
            self.dialog.close()

    def set_active(self, active):
        self.active = active
        self.controller.set_visible(active and self.view != 3)
        self.usage.paused = self.controller.paused
        self.usage.set_active(active and self.view == 3)
        if not active:
            self.match_expiry.stop()
            self.matches.setChecked(False)
            self.search.clear()
            self.table.clearSelection()

    def shutdown(self):
        self.inspector.clear()
        self.clear_timer.stop()
        self.match_expiry.stop()
        self.usage.set_active(False)
        self.controller.shutdown()
        self.worker.shutdown()
        self.search.clear()

    def _switch(self, index):
        if index == self.view:
            return
        self.view = index
        self.scope.setItemText(3, 'VPN interfaces' if index == 1 else 'VPN routes')
        for item in (self.scope, self.search, self.protocol, self.family, self.hide_loopback,
                     self.pause, self.brief, self.lists_button, self.refresh_lists):
            item.setVisible(index != 3)
        for item in (self.table, self.copy, self.details):
            item.setVisible(index < 2)
        self.applications.setVisible(index == 2)
        self.usage.setVisible(index == 3)
        if index != 2:
            self.applications.entries.findings = {}
            self.applications.replace_nodes([])
        if index < 2 and self.model.listening != bool(index):
            self.model.listening = bool(index)
            self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 6)
            self.table.setColumnHidden(6, bool(index) and not self.model.trace)
            self._fit_columns(self.table.viewport().width())
            if index and not self.model.trace and self.model.column == 6:
                self.table.sortByColumn(5, self.table.horizontalHeader().sortIndicatorOrder())
            self.table.setAccessibleName('Listening ports' if index else 'Live connections')
        self.set_active(self.active or self.controller.visible)
        self._check_matches()
        self._filter()

    def present(self, state):
        self.state = state
        self._check_matches()
        self.usage.paused = self.controller.paused
        self.pause.setChecked(self.controller.paused)
        self.pause.setText('Resume' if self.controller.paused else 'Pause')
        self._pause_icon()
        self.pause.setEnabled(self.controller.mode != 'off')
        self.pause.setToolTip('Start a fresh socket inventory' if self.controller.paused
                              else 'Freeze the view and pause all socket monitoring, including background checks')
        self._filter()

    def _filter(self, *_):
        self.model.routes = self._route_selection()
        self.model.query = self.search.text().strip().casefold()
        self.model.protocol = self.protocol.currentText() if self.protocol.currentIndex() else ''
        self.model.family = (0, 4, 6)[self.family.currentIndex()]
        self.model.hide_loopback = self.hide_loopback.isChecked()
        if self.matches.isChecked() and (not self.watch or self.watch.mode == 'off'
                                         or not self.watch.lists_ready or self.state.status == 'Paused'):
            self.matches.blockSignals(True)
            self.matches.setChecked(False)
            self.matches.blockSignals(False)
        self.filter_reset.sync(visible=self.view != 3)
        self.model.matches_only = self.matches.isChecked()
        self.model.all_rows = self.state.rows if self.view < 2 else ()
        if self.view == 2:
            self.applications.entries.groups(self.state.traffic, self.model.query, self.model.protocol,
                                             self.model.family, self.model.hide_loopback, self.model.routes,
                                             findings=self.model.findings, matches_only=self.model.matches_only)
            message = {'Off': 'Socket monitoring is off. Open Preferences → Monitoring to enable it.',
                       'Checking…': 'Reading local sockets…',
                       'Unavailable': 'Socket inventory unavailable. Retrying automatically.',
                       'Stale': 'Waiting for a fresh TCP sample.'}
            self.applications.empty.setText(message.get(self.state.status, 'No matching application sockets'))
        self._batch = True
        try:
            self.model.reconcile()
            if self._selected_key in self.model.records:
                idx = self.model.keys.index(self._selected_key)
                if not self.table.selectionModel().isRowSelected(idx, QModelIndex()):
                    self.table.selectRow(idx)
            else:
                self.table.clearSelection()
        finally:
            self._batch = False
        n = self.model.rowCount()
        self._match_button()
        state = self.state
        self._summary()
        if self.view != 3:
            tip = 'Last successful local read · ' + _time(state.success)
            self.status.setToolTip(_tooltip(tip + ('\n' + state.explanation if state.explanation else '')))
            self.status.setAccessibleDescription(state.explanation)
        self.empty.setVisible(n == 0)
        if not n and self.view < 2:
            self.empty.setText({'Unavailable': 'Socket inventory unavailable. Retrying automatically.',
                                'Off': 'Socket monitoring is off. Open Preferences → Monitoring to enable it.',
                                'Stale': 'No current observations. Retrying automatically.',
                                'Checking…': 'Reading local sockets…',
                                'Paused': 'Paused · No matching sockets'}.get(state.status, 'No matching sockets'))
        self._selection()

    def _summary(self):
        colors = self.model.colors
        status_color(self.status, colors.state_ink(self.state.status)
                     if colors and self.model.trace and self.view != 3 else '')
        if self.view == 3:
            a = 'Saved' if self.usage.save_adapter else 'Session'
            b = 'Saved' if self.usage.save_apps else 'Session'
            self.status.setText(f'Adapter · {a}    Apps · {b}')
            self.status.setToolTip('Session totals reset on exit. Saved totals cover up to 90 days.')
            self.status.setAccessibleDescription(self.status.toolTip())
            self.adapter.setText('')
            self.adapter.setToolTip('')
            return
        available = self.width() - sum(b.sizeHint().width() for b in self.views.buttons()) - 68
        count = len(self.applications.entries.roots) if self.view == 2 else self.model.rowCount()
        status = f'{count:,} shown  ·  {self.state.status}'
        timestamp = _time(self.state.success) if self.state.success is not None else ''
        text = status + ('  ·  Last read ' + timestamp if timestamp else '')
        graph = 'Adapter graph · ' + self.interface
        metrics = self.adapter.fontMetrics()
        if metrics.horizontalAdvance(text) + metrics.horizontalAdvance(graph) > available:
            text = status + (' · ' + timestamp if timestamp else '')
            graph = 'Graph · ' + self.interface
        if metrics.horizontalAdvance(text) + metrics.horizontalAdvance(graph) > available:
            text = self.state.status + (' · ' + timestamp if timestamp else '')
            graph = self.interface
        self.status.setText(text)
        space = max(0, available - metrics.horizontalAdvance(text))
        tip = (f'The traffic graph follows {self.interface}. '
               'Socket observations do not prove which interface carried traffic.')
        if self.view == 2 and self.applications.entries.summary:
            summary = self.applications.entries.summary
            tip = f'{summary}\nTotals follow the filters and exclude loopback.\n' + tip
            for candidate in (summary + '  ·  ' + graph, summary):
                if metrics.horizontalAdvance(candidate) <= space:
                    graph = candidate
                    break
        self.adapter.setToolTip(_tooltip(tip))
        self.adapter.setText(metrics.elidedText(graph, Qt.TextElideMode.ElideRight, space))

    def selected(self):
        if self.view == 2 and self.model.trace:
            sock = self.applications.selected_socket()
            if sock is not None:
                return next((row for row in self.state.rows if row.socket is sock), None)
            return None
        selected = self.table.selectionModel().selectedRows()
        return self.model.row_at(selected[0]) if selected else None

    def _view_history(self):
        target = self.applications.selected_application()
        if self.view == 2 and target:
            self.usage.show_application(*target)
            self.views.button(3).click()
            self.usage.plot.setFocus()

    def _selection(self, *_):
        if self._batch:
            return
        row = self.selected()
        self._selected_key = row.key if row and self.view < 2 else None
        inline = bool(row and self.model.trace and self.model.colors and self.width() >= 1100 and self.view < 2)
        if inline:
            self.inspector.show_row(row, self.state.traffic, self.model.colors, self.model.findings.get(id(row.socket)))
        else:
            self.inspector.clear()
        application = self.view == 2 and self.model.trace
        self.history.setVisible(self.view == 2)
        self.history.setEnabled(self.view == 2 and self.applications.selected_application() is not None)
        self.copy.setVisible((self.view < 2 or application) and not inline)
        self.details.setVisible(self.view < 2 or application)
        self.copy.setEnabled(row is not None)
        self.details.setEnabled(row is not None)
        if self.controller.paused:
            text = 'All socket monitoring is paused, including background checks. Adapter sampling continues.'
        elif self.view == 2:
            text = 'Select an app for history. Expand a process to inspect its sockets.'
            if self.applications.selectionModel().hasSelection():
                text = ('History covers the whole app across all interfaces, excluding loopback.'
                        if self.history.isEnabled() else
                        'App history requires an identified executable and excludes loopback.')
        elif row:
            text = (f'{_owner_text(row)}  ·  First {_time(row.first)}  ·  Last observed {_time(row.last)}'
                    + ('  ·  Shared' if row.socket.owner_status == 'Shared' else ''))
        elif self.state.status in ('Unavailable', 'Stale', 'Paused'):
            text = self.state.explanation.splitlines()[-1] if self.state.explanation else self.state.status
        elif self.state.status == 'Partial visibility' and self.state.explanation:
            text = self.state.explanation.splitlines()[0] + '  ·  Hover over the status for details.'
        elif self.model.listening:
            text = 'A listening port or UDP bind does not prove reachability. Select a row for details.'
        else:
            text = 'Route hints use local observations. Marks, proxies and policy rules can change the actual path.'
        warning, trusted = '', False
        if self.view == 2:
            warning, trusted = self.applications.selected_match()
        elif row and (hit := self.model.findings.get(id(row.socket))):
            warning, trusted = hit.details, hit.trusted
        colors = self.model.colors
        status_color(self.brief, (colors.good if trusted else colors.warn) if warning and colors else '')
        if warning:
            text = warning.replace('\n', '  ·  ')
        self.brief.setToolTip(_tooltip(text))
        self.brief.setAccessibleName(text)
        self.brief.setText(self.brief.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight,
                                                             max(100, self.brief.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._summary()
        self._selection()

    def copy_address(self):
        row = self.selected()
        if row:
            QApplication.clipboard().setText(str(row.socket.peer or row.socket.local))

    def inspect(self, *_):
        row = self.selected()
        if row is None or self.dialog is not None:
            return
        self.dialog = SocketDetails(row, self.resolver, self)
        self.dialog.finished.connect(self._closed)
        self.dialog.open()

    def _closed(self, *_):
        self.dialog = None
