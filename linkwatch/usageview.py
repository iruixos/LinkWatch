"""The Applications tree and calendar report share no adapter event models."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from html import escape

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QHBoxLayout,
    QLabel, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QTreeView, QVBoxLayout, QWidget)

from .activitystore import Query, RETENTION
from .core import byte_rates
from .traceaxi import TraceChoice
from .usage import DAY, midnight, period_dates

ROLE = Qt.ItemDataRole
ALIGN = Qt.AlignmentFlag


def _hint(text):
    return '<span>' + escape(text).replace('\n', '<br>') + '</span>'


def _rate(value):
    if value is None:
        return '—'
    if 0 < value < .001:
        return '<0.001'
    return f'{value:,.3f}' if 0 < value < 1 else f'{value:,.2f}'


def _matches(flow, query, protocol, family, hide_loopback, routes=None):
    s = flow.socket
    if (not s.route.matches(routes) or (protocol and s.protocol != protocol) or (family and s.local.ip.version != family)
            or (hide_loopback and flow.loopback)):
        return False
    if not query:
        return True
    return query in (f'{flow.label} {s.protocol} {s.local} {s.peer or ""} {s.route.label} ' +
                     ' '.join(f'{o.name} {o.pid}' for o in s.owners)).casefold()


class _Node:
    """A group, a process or a single flow. Expand children on demand."""
    def __init__(self, parent, key, label, flows, elapsed):
        self.parent = parent
        self.row = 0
        self.key = key
        self.flows = flows
        self.children = None
        self.level = parent.level + 1 if parent else 0
        measured = [f.amount for f in flows if f.amount is not None]
        self.rates = (byte_rates((sum(v[0] for v in measured), sum(v[1] for v in measured)), elapsed)
                      if measured and elapsed > 0 else (None, None))
        flow = flows[0]
        routes = {f.socket.route for f in flows}
        if flow.loopback:
            scope = 'Loopback'
        elif len(routes) == 1:
            scope = flow.socket.route.label
        else:
            scope = 'Mixed · VPN' if any(r.vpn and r.evidence == 'route' for r in routes) else 'Mixed'
        self.values = (label, scope, f'{len(measured)} / {len(flows)}',
                       _rate(self.rates[0]), _rate(self.rates[1]))
        self.order = (label.casefold(), scope, (len(measured), len(flows)), *self.rates)

    def tooltip(self):
        reasons = sorted({f.reason for f in self.flows if f.reason})
        text = [self.values[0], f'{self.values[2]} sockets measured']
        if self.level == 2:
            sock = self.flows[0].socket
            text.append(f'{sock.protocol} · IPv{sock.local.ip.version}')
            text.append(f'Local endpoint · {sock.local}')
            text.append(f'Remote endpoint · {sock.peer or "—"}')
        text.extend(sorted({f.socket.route.detail for f in self.flows})[:12])
        return _hint('\n'.join([*text, *reasons, 'TCP sends are counted when acknowledged.']))


class ApplicationModel(QAbstractItemModel):
    headers = ('Application / process / socket', 'Route hint', 'Measured',
               'TCP received · Mb/s', 'TCP sent (ACK) · Mb/s')

    def __init__(self, tree):
        super().__init__(tree)
        self.tree = tree
        self.roots = []
        self.colors = None
        self.elapsed = 0.
        self.peaks = (0., 0.)
        self.column = 3
        self.reverse = True

    def _sort(self, nodes):
        column = self.column
        nodes.sort(key=lambda n: n.order[0])
        nodes.sort(key=lambda n: n.order[column] if n.order[column] is not None else -1,
                   reverse=self.reverse)
        if column in (3, 4):
            nodes.sort(key=lambda n: n.order[column] is None)
        for row, node in enumerate(nodes):
            node.row = row
            if node.children:
                self._sort(node.children)

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if not 0 <= column < len(self.headers):
            return
        self.column = column
        self.reverse = order == Qt.SortOrder.DescendingOrder
        if self.roots:
            self.tree.replace_nodes(self.roots)

    def groups(self, traffic, *filters):
        groups = defaultdict(list)
        for flow in traffic.flows:
            if _matches(flow, *filters):
                groups[flow.application, flow.loopback].append(flow)
        names = defaultdict(set)
        for key, flows in groups.items():
            names[flows[0].label].add(key[0])
        roots = []
        for key, flows in groups.items():
            name = flows[0].label
            if len(names[name]) > 1:
                name += ' · ' + key[0][:6]
            roots.append(_Node(None, key, name, flows, traffic.elapsed))
        self.elapsed = traffic.elapsed
        self.peaks = tuple(max((node.rates[n] or 0 for node in roots), default=0.) for n in (0, 1))
        self.tree.replace_nodes(roots)

    def _children(self, parent):
        if not parent.isValid():
            return self.roots
        node = parent.internalPointer()
        if node.level >= 2 or parent.column() != 0:
            return ()
        if node.children is None:
            children = []
            if node.level == 0:
                groups = defaultdict(list)
                for f in node.flows:
                    owner = f.owner
                    groups[(owner.pid, owner.start) if owner else ()].append(f)
                for key, flows in groups.items():
                    owner = flows[0].owner
                    name = f'PID {owner.pid} · {owner.name}' if owner else 'No unique process'
                    children.append(_Node(node, (*node.key, key), name, flows, self.elapsed))
            else:
                for i, flow in enumerate(node.flows):
                    sock = flow.socket
                    label = str(sock.peer) if sock.peer else f'Bound · {sock.local}'
                    key = (*node.key, sock.identity or (sock.local, sock.peer, i))
                    children.append(_Node(node, key, label, [flow], self.elapsed))
            self._sort(children)
            node.children = children
        return node.children

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def rowCount(self, parent=QModelIndex()):
        return len(self._children(parent))

    def hasChildren(self, parent=QModelIndex()):
        if not parent.isValid():
            return bool(self.roots)
        return parent.column() == 0 and parent.internalPointer().level < 2

    def index(self, row, column, parent=QModelIndex()):
        children = self._children(parent)
        if 0 <= row < len(children) and 0 <= column < len(self.headers):
            return self.createIndex(row, column, children[row])
        return QModelIndex()

    def parent(self, index):
        if index.isValid():
            node = index.internalPointer().parent
            if node:
                return self.createIndex(node.row, 0, node)
        return QModelIndex()

    def headerData(self, section, orientation, role=ROLE.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self.headers):
            if role == ROLE.DisplayRole:
                return self.headers[section]
            if role == ROLE.ToolTipRole:
                return {2: 'Measured sockets / all visible sockets',
                        4: 'TCP sent (acknowledged) in Mb/s. Acknowledgements can lag.'}.get(
                            section, self.headers[section])
        return None

    def data(self, index, role=ROLE.DisplayRole):
        if not index.isValid():
            return None
        node, col = index.internalPointer(), index.column()
        if role == ROLE.DisplayRole:
            return node.values[col]
        if role == ROLE.ToolTipRole:
            return node.tooltip()
        if role == ROLE.TextAlignmentRole and col >= 2:
            return ALIGN.AlignRight | ALIGN.AlignVCenter
        if role == ROLE.ForegroundRole and self.colors:
            if col >= 3 and node.rates[col-3] is not None:
                return QColor((self.colors.rx or self.colors.accent) if col == 3 else self.colors.tx)
            if col == 1 or col >= 3:
                return QColor(self.colors.muted)
        return None


class _RateDelegate(QStyledItemDelegate):
    """Small proportional bars, always with a numeric reading alongside."""
    def paint(self, painter, option, index):
        model = index.model()
        side = index.column() - 3
        peak = model.peaks[side]
        rate = index.internalPointer().rates[side]
        if rate and peak and model.colors and not option.state & QStyle.StateFlag.State_Selected:
            rect = option.rect.adjusted(3, 4, -3, -4)
            rect.setWidth(max(2, round(rect.width() * rate / peak)))
            color = QColor(model.colors.tx if side else (model.colors.rx or model.colors.accent))
            if model.colors.ink:
                rect.setTop(rect.bottom() - 1)
            else:
                color.setAlpha(42)
            painter.fillRect(rect, color)
        super().paint(painter, option, index)


class Applications(QTreeView):
    def __init__(self):
        super().__init__()
        self.setAccessibleName('Live application TCP rates')
        self.entries = ApplicationModel(self)
        self.setModel(self.entries)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setIndentation(18)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setMinimumHeight(107)
        self.header().setSectionsMovable(False)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setDefaultAlignment(ALIGN.AlignLeft | ALIGN.AlignVCenter)
        for i, size in enumerate((143, 96, 166, 182), start=1):
            self.setColumnWidth(i, size)
        for i in (3, 4):
            self.setItemDelegateForColumn(i, _RateDelegate(self))
        self.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        self.setSortingEnabled(True)
        self.empty = QLabel(self.viewport())
        self.empty.setProperty('role', 'muted')
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty.setAlignment(ALIGN.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.hide()

    def selected_socket(self):
        rows = self.selectionModel().selectedRows()
        if rows:
            node = rows[0].internalPointer()
            if node.level == 2:
                return node.flows[0].socket
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect().adjusted(6, 0, -6, 0))

    def replace_nodes(self, roots):
        model = self.entries
        pos = self.verticalScrollBar().value()
        old = self.currentIndex()
        selected = old.internalPointer().key if old.isValid() else None
        expanded = set()

        def remember(nodes):
            for node in nodes:
                if node.children and self.isExpanded(model.createIndex(node.row, 0, node)):
                    expanded.add(node.key)
                    remember(node.children)

        def restore(nodes):
            for node in nodes:
                if node.key == selected:
                    self.setCurrentIndex(model.createIndex(node.row, 0, node))
                if node.key in expanded:
                    ix = model.createIndex(node.row, 0, node)
                    self.expand(ix)
                    restore(model._children(ix))

        if selected is not None or model.roots:
            remember(model.roots)
        self.setUpdatesEnabled(False)
        try:
            model.beginResetModel()
            model._sort(roots)
            model.roots = roots
            model.endResetModel()
            if selected is not None or expanded:
                restore(roots)
            self.verticalScrollBar().setValue(pos)
            self.empty.setVisible(not roots)
        finally:
            self.setUpdatesEnabled(True)


def _size(value):
    if value < 1024:
        return f'{value:,} B'
    for i, name in enumerate(('KiB', 'MiB', 'GiB', 'TiB', 'PiB', 'EiB'), 1):
        if value < 1024 ** (i+1) or i == 6:
            return f'{value / 1024**i:,.2f} {name}'


def _coverage(item, period):
    if not item:
        return 'No observations'
    seconds = int(item.seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    text = (f'{hours} h {minutes} min' if hours else
            f'{minutes} min {seconds} s' if minutes else f'{seconds} s' if seconds else '<1 s')
    if item.estimated:
        text += ' · split'
    return text + (' · partial' if item.partial or item.seconds < period else '')


def _caption(text=''):
    label = QLabel()
    label.setProperty('role', 'muted')
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


class UsageView(QWidget):
    """Request summaries only while visible. Navigation never starts a scan."""
    preferences = Signal()

    def __init__(self, worker):
        super().__init__()
        self.worker = worker
        self.active = self.dirty = self.waiting = self.paused = False
        self.anchor = None
        self.page = 0
        self.result = self.query = self.colors = None
        self.mode, self.save_adapter, self.save_apps = 'visible', False, False
        self.adapter = self.interface = ''
        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.refresh)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.period = TraceChoice()
        self.period.setAccessibleName('Usage period')
        for name, key in (('Today', 'day'), ('This week', 'week'), ('This month', 'month')):
            self.period.addItem(name, key)
        self.period.currentIndexChanged.connect(self.home)
        self.previous = QPushButton('‹')
        self.previous.setAccessibleName('Previous period')
        self.previous.setToolTip('Previous period')
        self.previous.clicked.connect(lambda: self.move_period(-1))
        self.next = QPushButton('›')
        self.next.setAccessibleName('Next period')
        self.next.setToolTip('Next period')
        self.next.clicked.connect(lambda: self.move_period(1))
        self.current = QPushButton('Current')
        self.current.clicked.connect(self.home)
        self.span = _caption()
        self.options = QPushButton('Monitoring…')
        self.options.clicked.connect(self.preferences)
        for widget in (self.period, self.previous, self.next, self.current, self.span, self.options):
            bar.addWidget(widget, 1 if widget is self.span else 0)
        layout.addLayout(bar)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName('Usage by source and application')
        self.table.setHorizontalHeaderLabels(['Source / application', 'Received', 'Sent', 'Combined', '   Time observed'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(107)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(25)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(ALIGN.AlignLeft | ALIGN.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, width in enumerate((111, 111, 111, 218), 1):
            self.table.setColumnWidth(i, width)
            if i < 4:
                self.table.horizontalHeaderItem(i).setTextAlignment(ALIGN.AlignRight | ALIGN.AlignVCenter)
        layout.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.note = _caption()
        footer.addWidget(self.note, 1)
        self.back = QPushButton('‹ Apps')
        self.more = QPushButton('More apps ›')
        self.back.clicked.connect(lambda: self.page_by(-1))
        self.more.clicked.connect(lambda: self.page_by(1))
        for widget in (self.back, self.more):
            footer.addWidget(widget)
            widget.hide()
        layout.addLayout(footer)

    def configure(self, mode, save_adapter, save_apps):
        self.mode, self.save_adapter, self.save_apps = mode, save_adapter, save_apps
        self.invalidate()

    def set_active(self, active):
        if self.active == active:
            return
        self.active = active
        if active:
            self.timer.start()
        else:
            self.timer.stop()
        self.invalidate()

    def set_adapter(self, interface, identity):
        self.adapter = identity
        self.interface = interface
        self.invalidate()

    def home(self, *_):
        self.anchor = None
        self.page = 0
        self.invalidate()

    def move_period(self, direction):
        today = date.today()
        grain = self.period.currentData()
        start, end = period_dates(grain, self.anchor or today)
        target = start - DAY if direction < 0 else end
        if target < today - (RETENTION - 1)*DAY or target > today:
            return
        self.anchor = target if target < period_dates(grain, today)[0] else None
        self.page = 0
        self.invalidate()

    def page_by(self, direction):
        self.page = max(0, self.page + direction)
        self.invalidate()

    def invalidate(self):
        self.query = self.result = None
        self.dirty = self.waiting = False
        self.table.setRowCount(0)
        self.note.setText('Loading usage…')
        self.note.setToolTip('')
        self.back.hide()
        self.more.hide()
        self.worker.request(None)
        if self.active:
            self.refresh()

    def refresh(self):
        if not self.active:
            return
        today = date.today()
        start, end = period_dates(self.period.currentData(), self.anchor or today)
        request = Query(start, end, self.adapter, self.save_adapter, self.save_apps, self.page)
        if request != self.query:
            self.query = request
            self.table.setRowCount(0)
            self.result = None
            self.dirty, self.waiting = True, False
            self.previous.setEnabled(start > today - (RETENTION - 1)*DAY)
            self.next.setEnabled(end <= today)
            self.current.setEnabled(bool(self.anchor))
            span = start.strftime('%d %b %Y')
            if end != start + DAY:
                span += ' – ' + (end - DAY).strftime('%d %b %Y')
            self.span.setText(span)
        reply = self.worker.take()
        if reply and reply.query == request:
            self.waiting = False
            if reply != self.result:
                self.present(reply)
        if self.dirty and not self.waiting:
            self.worker.request(request)
            self.waiting, self.dirty = True, False

    def present(self, result):
        self.result = result
        rows = [(f'Adapter · {self.interface}', result.adapter),
                ('Observed TCP · all interfaces', result.apps)]
        if result.loopback:
            rows.append(('Loopback TCP · separate', result.loopback))
        count = len(rows)
        period = midnight(result.query.end) - midnight(result.query.start)
        names = Counter(item.label for item in result.details)
        for item in result.details:
            label = item.label + (' · ' + item.key[:6] if names[item.label] > 1 else '')
            rows.append(('    ' + label, item))
        old = self.table.currentItem()
        selection = old.data(ROLE.UserRole) if old else None
        pos = self.table.verticalScrollBar().value()
        self.table.setUpdatesEnabled(False)
        try:
            self.table.clearSelection()
            self.table.setRowCount(len(rows))
            for row, (name, item) in enumerate(rows):
                values = (item.rx, item.tx, item.rx + item.tx) if item else ()
                sizes = tuple(_size(n) for n in values) if item else ('—',)*3
                cells = (name, *sizes, '   ' + _coverage(item, period))
                key = name if row < count else item.key
                raw = (f'{values[0]:,} received · {values[1]:,} sent · {values[2]:,} combined bytes'
                       if item else 'No valid measurements in this period.')
                for col, value in enumerate(cells):
                    cell = self.table.item(row, col)
                    if cell is None:
                        cell = QTableWidgetItem()
                        self.table.setItem(row, col, cell)
                    cell.setText(value)
                    cell.setData(ROLE.UserRole, key)
                    cell.setToolTip(_hint(name.strip() + '\n' + raw + '\n' + _coverage(item, period)))
                    cell.setTextAlignment((ALIGN.AlignRight if 1 <= col <= 3 else ALIGN.AlignLeft) |
                                          ALIGN.AlignVCenter)
                    if self.colors:
                        color = ((self.colors.rx or self.colors.accent) if col == 1 else self.colors.tx if col == 2
                                 else self.colors.muted if col == 4 else self.colors.fg)
                        cell.setForeground(QColor(color))
                        font = cell.font()
                        font.setBold(row < count)
                        cell.setFont(font)
                if key == selection:
                    self.table.setCurrentCell(row, 0)
            self.table.verticalScrollBar().setValue(pos)
        finally:
            self.table.setUpdatesEnabled(True)
        self.back.setVisible(self.page > 0)
        self.more.setVisible(result.more)
        mode = {'off': 'Socket monitoring off', 'visible': 'Live views only',
                'background': 'Background monitoring'}[self.mode]
        info = mode + ' · Apps count observed TCP only. Sends are acknowledged. Adapter totals include all traffic.'
        if not result.apps:
            info = mode + ' · Open Applications for two samples of an active TCP connection.'
            if self.mode == 'off':
                info = 'Socket monitoring is off. Choose Monitoring to start observing applications.'
        if self.paused:
            info = 'Socket monitoring is paused. Choose Resume in a live view to continue.'
        self.note.setText(result.warning or info)
        self.note.setToolTip(_hint((result.warning or info) + '\nTime observed counts measured intervals. '
            'Gaps are excluded. Splits at local midnight are estimated.\nLoopback may include both ends of a connection.'))
