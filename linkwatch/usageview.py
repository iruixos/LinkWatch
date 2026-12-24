"""The Applications tree and calendar report share no adapter event models."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from html import escape

from PySide6.QtCore import QAbstractItemModel, QDate, QModelIndex, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QHBoxLayout,
    QLabel, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QToolButton, QTreeView, QVBoxLayout, QWidget)

from .activitystore import Query, RETENTION
from .core import byte_rates
from .controls import FilterReset
from .traceaxi import TraceChoice, TraceDate
from .tracewidgets import icon, tint
from .usage import DAY, midnight, period_dates
from .usageplot import UsagePlot, byte_size, coverage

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


def _matches(flow, query, protocol, family, hide_loopback, routes=None, *, finding=None):
    s = flow.socket
    if (not s.route.matches(routes) or (protocol and s.protocol != protocol) or (family and s.local.ip.version != family)
            or (hide_loopback and flow.loopback)):
        return False
    if not query or finding and query in finding.summary.casefold():
        return True
    return query in (f'{flow.label} {s.protocol} {s.local} {s.peer or ""} {s.route.label} ' +
                     ' '.join(f'{o.name} {o.pid}' for o in s.owners)).casefold()


def match_style(c, role, col, trusted, endpoint=None):
    """Use separate symbols as well as colours for trusted matches and warnings."""
    ink = c.good if trusted else c.warn
    if not col and role == ROLE.DecorationRole:
        return icon('good' if trusted else 'alert', ink, 17, ink, axi=bool(c.ink))
    if col in (0, endpoint) and role == ROLE.ForegroundRole:
        return QColor(ink)
    if role == ROLE.BackgroundRole:
        return QColor(tint(c.card, ink, .09))


class _Node:
    """A group, a process or a single flow. Expand children on demand."""
    def __init__(self, parent, key, label, flows, elapsed, findings):
        self.parent = parent
        self.row = 0
        self.key = key
        self.flows = flows
        self.hits = tuple(findings[id(f.socket)] for f in flows if id(f.socket) in findings) if findings else ()
        self.trusted = bool(self.hits) and all(h.trusted for h in self.hits)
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

    @property
    def warning(self):
        if not self.hits:
            return ''
        if self.level == 2:
            return self.hits[0].details
        count = len(self.hits)
        hits = self.hits if self.trusted else tuple(h for h in self.hits if not h.trusted)
        detail = '\n'.join(dict.fromkeys(hit.details for hit in hits[:3]))
        return (f'{count} matching socket{"s" if count != 1 else ""}  ·  Expand to inspect each peer.\n'
                + detail + '\nCheck each socket before drawing conclusions about the program.')

    def tooltip(self):
        reasons = sorted({f.reason for f in self.flows if f.reason})
        text = [self.values[0], f'{self.values[2]} sockets measured']
        if self.hits:
            text.append(self.warning)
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
        self.findings = {}
        self.colors = None
        self.elapsed = 0.
        self.peaks = (0., 0.)
        self.summary = ''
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

    def groups(self, traffic, *filters, findings=None, matches_only=False):
        self.findings = findings or {}
        groups = defaultdict(list)
        sockets = measured = received = sent = 0
        for flow in traffic.flows:
            finding = self.findings.get(id(flow.socket))
            if (finding or not matches_only) and _matches(flow, *filters, finding=finding):
                groups[flow.application, flow.loopback].append(flow)
                if not flow.loopback:
                    sockets += 1
                    if flow.amount is not None:
                        measured += 1
                        received += flow.amount[0]
                        sent += flow.amount[1]
        self.summary = ''
        if sockets:
            self.summary = f'{measured:,}/{sockets:,} non-loopback sockets measured'
            if measured and traffic.elapsed > 0:
                rx, tx = byte_rates((received, sent), traffic.elapsed)
                self.summary = f'TCP ↓ {_rate(rx)}  ↑ {_rate(tx)} Mb/s  ·  ' + self.summary
        names = defaultdict(set)
        for key, flows in groups.items():
            names[flows[0].label].add(key[0])
        roots = []
        for key, flows in groups.items():
            name = flows[0].label
            if len(names[name]) > 1:
                name += ' · ' + key[0][:6]
            roots.append(_Node(None, key, name, flows, traffic.elapsed, self.findings))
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
                    children.append(_Node(node, (*node.key, key), name, flows, self.elapsed, self.findings))
            else:
                for i, flow in enumerate(node.flows):
                    sock = flow.socket
                    label = str(sock.peer) if sock.peer else f'Bound · {sock.local}'
                    key = (*node.key, sock.identity or (sock.local, sock.peer, i))
                    children.append(_Node(node, key, label, [flow], self.elapsed, self.findings))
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
        if node.hits:
            if role == ROLE.AccessibleDescriptionRole:
                return node.warning
            if self.colors and (style := match_style(self.colors, role, col, node.trusted)) is not None:
                return style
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

    def selected_match(self):
        rows = self.selectionModel().selectedRows()
        if rows:
            node = rows[0].internalPointer()
            return node.warning, node.trusted
        return '', False

    def selected_socket(self):
        rows = self.selectionModel().selectedRows()
        if rows:
            node = rows[0].internalPointer()
            if node.level == 2:
                return node.flows[0].socket
        return None

    def selected_application(self):
        """Resolve even a child selection to its unique, non-loopback executable."""
        rows = self.selectionModel().selectedRows()
        if rows:
            node = rows[0].internalPointer()
            flow = node.flows[0]
            if not flow.loopback and flow.owner and flow.owner.executable:
                return flow.owner.executable, flow.label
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
        self._parent_period = None
        self.page = 0
        self.result = self.query = self.colors = None
        self.mode, self.save_adapter, self.save_apps = 'visible', False, False
        self.adapter = self.interface = ''
        self._reset_target()
        self._date_limit = None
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
        for name, key in (('Today', 'day'), ('This week', 'week'), ('This month', 'month'),
                          ('Custom dates', 'custom')):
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
        self.return_to_range = QPushButton('‹ Back to range')
        self.return_to_range.clicked.connect(self._restore_period)
        self.start_date = TraceDate()
        self.end_date = TraceDate()
        self.through = QLabel('to')
        for field, name in ((self.start_date, 'First day'), (self.end_date, 'Last day, inclusive')):
            field.setAccessibleName(name)
            field.setCalendarPopup(True)
            field.setDisplayFormat('dd MMM yyyy')
            field.setKeyboardTracking(False)
            calendar = field.calendarWidget()
            calendar.setMinimumSize(326, 226)
            calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
            for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
                calendar.setWeekdayTextFormat(day, QTextCharFormat())
        self._limit_dates(date.today())
        self.start_date.dateChanged.connect(self._edit_dates)
        self.end_date.dateChanged.connect(self._edit_dates)
        self.span = _caption()
        # Legacy's banner and chart share the same window as this report.
        self.trace = False
        self._charts = {False: False, True: True}
        self.toggle = QPushButton('Show chart')
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._toggle_chart)
        self.options = QPushButton('Monitoring…')
        self.options.clicked.connect(self.preferences)
        for widget in (self.return_to_range, self.period, self.previous, self.next, self.current, self.start_date, self.through,
                       self.end_date, self.span, self.toggle, self.options):
            bar.addWidget(widget, 1 if widget is self.span else 0)
        self.filter_reset = FilterReset(self.home, ('Period', self.period))
        self._date_controls()
        layout.addLayout(bar)
        self.plot = UsagePlot()
        self.plot.day_requested.connect(self._open_day)
        layout.addWidget(self.plot)
        self.plot.hide()
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName('Usage by source and application')
        self.table.setAccessibleDescription('Select a row to chart its history for the chosen period.')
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
        self.table.itemSelectionChanged.connect(self._select_source)
        footer = QHBoxLayout()
        self.note = _caption()
        footer.addWidget(self.filter_reset)
        footer.addWidget(self.note, 1)
        self.back = QPushButton('‹ Apps')
        self.more = QPushButton('More apps ›')
        self.back.clicked.connect(lambda: self.page_by(-1))
        self.more.clicked.connect(lambda: self.page_by(1))
        for widget in (self.back, self.more):
            footer.addWidget(widget)
            widget.hide()
        layout.addLayout(footer)

    def _reset_target(self):
        self.scope = 'apps'
        self.key = self.executable = self.app_label = ''

    def set_appearance(self, colors):
        self.colors = self.plot.colors = colors
        # A popup contains its own table. Dashboard row padding clips weekday
        # names and the dashboard's selection tint obscures the chosen date.
        for field in (self.start_date, self.end_date):
            calendar = field.calendarWidget()
            calendar.setStyleSheet(f"""
                QToolButton {{ color: {colors.fg}; padding: 5px; }}
                QToolButton:hover {{ background: {colors.card}; }}
                QTableView {{ border: 1px solid {colors.border}; }}
                QTableView::item {{ padding: 0; border: 0; }}
                QTableView::item:disabled {{ color: {colors.muted}; }}
                QTableView::item:enabled:hover {{ background: {tint(colors.panel, colors.accent, .18)}; }}
                QTableView::item:selected {{ background: {colors.selected}; color: {colors.on_selected}; }}
            """)
            for side, name in (('prev', 'left'), ('next', 'right')):
                button = calendar.findChild(QToolButton, f'qt_calendar_{side}month')
                if button:
                    button.setIcon(icon(name, colors.accent, axi=bool(colors.ink)))
        if self.result and self.result.query == self.query:
            self.present(self.result)

    def _limit_dates(self, today):
        if self._date_limit == today:
            return
        for field, initial in ((self.start_date, today - 6*DAY), (self.end_date, today)):
            with QSignalBlocker(field):
                field.setDateRange(QDate(today - (RETENTION - 1)*DAY), QDate(today))
                if self._date_limit is None:
                    field.setDate(QDate(initial))
        self._date_limit = today

    def _date_controls(self):
        self.filter_reset.sync(extra=('Date',) if self.anchor or self._parent_period else ())
        custom = self.period.currentData() == 'custom'
        self.return_to_range.setVisible(self._parent_period is not None)
        for i, (current, past) in enumerate((('Today', 'Day'), ('This week', 'Week'), ('This month', 'Month'))):
            self.period.setItemText(i, past if self.anchor and i == self.period.currentIndex() else current)
        for widget in (self.start_date, self.through, self.end_date):
            widget.setVisible(custom)
        for widget in (self.previous, self.next, self.current):
            widget.setVisible(not custom)

    def _edit_dates(self, value):
        if self.start_date.date() > self.end_date.date():
            other = self.end_date if self.sender() is self.start_date else self.start_date
            with QSignalBlocker(other):
                other.setDate(value)
        self.page = 0
        self.invalidate()

    def _open_day(self, day):
        today = date.today()
        if today - (RETENTION - 1)*DAY <= day <= today:
            if self.query and self.query.end > self.query.start + DAY:
                self._parent_period = self.period.currentIndex(), self.anchor, self.page
            with QSignalBlocker(self.period):
                self.period.setCurrentIndex(0)
            self.anchor = day if day != today else None
            self._date_controls()
            self.page = 0
            self.invalidate()

    def _restore_period(self):
        if self._parent_period is None:
            return
        index, self.anchor, self.page = self._parent_period
        self._parent_period = None
        with QSignalBlocker(self.period):
            self.period.setCurrentIndex(index)
        self._date_controls()
        self.invalidate()
        if self.toggle.isChecked():
            self.plot.setFocus()

    def set_trace(self, enabled):
        self.trace = enabled
        self.toggle.setChecked(self._charts[enabled])

    def _toggle_chart(self, visible):
        self._charts[self.trace] = visible
        self.toggle.setText('Hide chart' if visible else 'Show chart')
        self.plot.setVisible(visible)
        self.plot.set_series()
        if self.active:
            self.refresh()

    def _select_source(self):
        if self.result is None or not self.active:
            return
        rows = self.table.selectionModel().selectedRows()
        self._reset_target()
        if rows:
            row = rows[0].row()
            details_start = 3 if self.result.loopback else 2
            if row < details_start:
                self.scope = ('adapter', 'apps', 'loopback')[row]
            else:
                item = self.result.details[row - details_start]
                self.key, self.app_label = item.key, self.table.item(row, 0).text().strip()
        self.refresh()

    def show_application(self, executable, label):
        self._reset_target()
        self._parent_period = None
        self.executable, self.app_label = executable, label
        self.toggle.setChecked(True)
        self._open_day(date.today())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.plot.fit(self.height())

    def configure(self, mode, save_adapter, save_apps, clear=False):
        if clear or save_apps != self.save_apps:
            self._reset_target()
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
            self._reset_target()
        self.invalidate()

    def set_adapter(self, interface, identity):
        self.adapter = identity
        self.interface = interface
        self.invalidate()

    def home(self, *_):
        self.anchor = None
        self._parent_period = None
        self._date_controls()
        self.page = 0
        self.invalidate()

    def move_period(self, direction):
        today = date.today()
        grain = self.period.currentData()
        if grain == 'custom':
            return
        start, end = period_dates(grain, self.anchor or today)
        target = start - DAY if direction < 0 else end
        if target < today - (RETENTION - 1)*DAY or target > today:
            return
        self.anchor = target if target < period_dates(grain, today)[0] else None
        self._date_controls()
        self.page = 0
        self.invalidate()

    def page_by(self, direction):
        self.page = max(0, self.page + direction)
        self.invalidate()

    def invalidate(self):
        self.query = self.result = None
        self.dirty = self.waiting = False
        self.table.setRowCount(0)
        self.plot.set_series()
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
        self._limit_dates(today)
        custom = self.period.currentData() == 'custom'
        if custom:
            start, end = self.start_date.date().toPython(), self.end_date.date().toPython() + DAY
        else:
            start, end = period_dates(self.period.currentData(), self.anchor or today)
        scope = self.scope if self.toggle.isChecked() else ''
        request = Query(start, end, self.adapter, self.save_adapter, self.save_apps, self.page,
                        scope, '' if self.executable else self.key, self.executable)
        if request != self.query:
            if self.query and (self.query.start, self.query.end) != (start, end):
                self.result = None
                self.table.setRowCount(0)
            self.query = request
            self.plot.set_series(request, name='Usage history', message='Loading…')
            self.dirty, self.waiting = True, False
            self.previous.setEnabled(start > today - (RETENTION - 1)*DAY)
            self.next.setEnabled(end <= today)
            self.current.setEnabled(bool(self.anchor))
            span = start.strftime('%d %b %Y')
            if end != start + DAY:
                span += ' – ' + (end - DAY).strftime('%d %b %Y')
            days = (end-start).days
            self.span.setText(('1 day' if days == 1 else f'{days} days') if custom else span)
        reply = self.worker.take()
        if reply and reply.query == request:
            self.waiting = False
            # A quick A → B → A can return the previous report verbatim
            # while the plot is still showing the intermediate loading state.
            if reply != self.result or self.plot.history != reply.history:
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
        history = result.history
        if self.executable and history:
            # Keep the resolved row highlighted even when a collapsed chart
            # no longer requests buckets from the worker.
            self.key = history.key
        selected = self.key
        if self.scope == 'adapter':
            source = f'Adapter · {self.interface}'
        elif self.scope == 'loopback':
            source = 'Loopback TCP'
        elif self.key or self.executable:
            source = next((name.strip() for name, item in rows[count:] if item.key == selected), self.app_label)
        else:
            source = 'All apps · TCP'
        message = 'Usage history unavailable.' if result.query.scope and not history and result.warning else ''
        self.plot.set_series(result.query, history, source, message)
        self.plot.fit(self.height())
        pos = self.table.verticalScrollBar().value()
        blocker = QSignalBlocker(self.table)
        self.table.setUpdatesEnabled(False)
        try:
            self.table.clearSelection()
            self.table.setRowCount(len(rows))
            for row, (name, item) in enumerate(rows):
                values = (item.rx, item.tx, item.rx + item.tx) if item else ()
                sizes = tuple(byte_size(n) for n in values) if item else ('—',)*3
                cells = (name, *sizes, '   ' + coverage(item, period))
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
                    cell.setToolTip(_hint(name.strip() + '\n' + raw + '\n' + coverage(item, period)))
                    cell.setTextAlignment((ALIGN.AlignRight if 1 <= col <= 3 else ALIGN.AlignLeft) |
                                          ALIGN.AlignVCenter)
                    if self.colors:
                        color = ((self.colors.rx or self.colors.accent) if col == 1 else self.colors.tx if col == 2
                                 else self.colors.muted if col == 4 else self.colors.fg)
                        cell.setForeground(QColor(color))
                        font = cell.font()
                        font.setBold(row < count)
                        cell.setFont(font)
                if ((row >= count and key == selected) or
                        (row < count and self.scope == ('adapter', 'apps', 'loopback')[row]
                         and not self.key and not self.executable)):
                    self.table.setCurrentCell(row, 0)
            self.table.verticalScrollBar().setValue(pos)
        finally:
            self.table.setUpdatesEnabled(True)
            blocker.unblock()
        self.back.setVisible(self.page > 0)
        self.more.setVisible(result.more)
        mode = {'off': 'Socket monitoring off', 'visible': 'Live views only',
                'background': 'Background monitoring'}[self.mode]
        action = 'Select a row to chart its usage.' if self.toggle.isChecked() else 'Select a row and choose Show chart.'
        if history and self.plot.has_points and not self.plot.hourly:
            action += ' Click a day for hours.'
        info = mode + ' · ' + action + ' Apps count observed TCP only.'
        if not result.apps:
            if not result.query.start <= date.today() < result.query.end:
                info = mode + ' · No application observations for these dates. Choose another period to check history.'
            elif self.mode == 'off':
                info = 'Socket monitoring is off. Choose Monitoring to start observing applications.'
            else:
                info = mode + ' · Open Applications for two samples of an active TCP connection.'
        if self.paused:
            info = 'Socket monitoring is paused. Choose Resume in a live view to continue.'
        self.note.setText(result.warning or info)
        self.note.setToolTip(_hint((result.warning or info) + '\nTime observed counts measured intervals. '
            'Gaps are excluded. Hour and midnight splits are estimated.\n'
            'TCP sends count acknowledged bytes. UDP and QUIC are excluded. Adapter totals include all traffic.\n'
            'Loopback may include both ends of a connection.'))
