"""Optional native firewall UI. Authorization is scoped to a visible, current inventory."""
from __future__ import annotations

from datetime import datetime
from math import ceil
from html import escape
from threading import Event

from PySide6.QtCore import QAbstractTableModel, QEasingCurve, QModelIndex, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QStackedLayout, QTableView, QVBoxLayout, QWidget)

from . import firewall_access as access, list_rules
from .firewall import (ACTIONS, DEFAULT_ADMIN_MINUTES, DIRECTIONS, MANAGERS, VIEWS, Change, FirewallError, plan,
                       policy_options, verify)
from .jobs import Request
from .firewall_editor import PolicyEditor, ReviewDialog, RuleEditor, SnapshotDialog
from .firewall_history import History
from .firewall_session import AdminSession
from .threatwatch import ThreatWatch
from .controls import FilterReset, list_status
from .traceaxi import TraceChoice, TracePanel
from .tracewidgets import icon, mono


def _label(role='', wrap=False):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    label.setProperty('role', role)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


def _button(title, handler):
    button = QPushButton(title)
    button.clicked.connect(handler)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


HEADERS = (
    ('Action', 'Direction', 'Remote / local or expression', 'Service', 'Interface', 'Scope'),
    ('Direction', 'Scope', 'Default policy', 'Context', 'Rules'),
    ('Time', 'Match', 'Peer', 'Application', 'Direction', 'Evidence'),
)
WIDTHS = ((105, 106, 0, 158, 120, 168), (128, 200, 140, 0, 88), (88, 0, 182, 158, 115, 170))


def _row(section, entry, report):
    if section == 0:
        spec, scope = entry.spec, entry.scope
        direction = DIRECTIONS.get(scope.direction, 'Other')
        if not spec:
            return 'View only', direction, entry.detail, '—', '—', scope.title
        if spec.profile:
            peer = (f'Any IPv{spec.family}' if spec.peer in ('0.0.0.0/0', '::/0') else spec.peer)
            ports = spec.services.replace('|', ', ')
            if len(spec.ranges) == 2:
                (a, lo, hi), (b, start, end) = spec.ranges
                if {a, b} == {'tcp', 'udp'} and (lo, hi) == (start, end):
                    ports = (str(lo) if lo == hi else f'{lo}–{hi}') + ' TCP/UDP'
            return (ACTIONS[spec.action], direction, f'{peer}  ·  {spec.profile}', ports,
                    spec.interface or '—', scope.title)
        any_ip = {'ip': 'Any IPv4', 'ip6': 'Any IPv6'}.get(scope.kind, 'Any address')
        return (ACTIONS[spec.action], direction, spec.address if spec.local else spec.peer or any_ip, spec.service,
                spec.interface or '—', scope.title)
    if section == 1:
        return (DIRECTIONS[entry.direction], entry.title, entry.policy or 'Unknown', entry.context or '—',
                str(sum(r.scope == entry for r in report.rules)))
    draft = entry.draft
    return (datetime.fromtimestamp(entry.when).strftime('%H:%M:%S'), entry.indicator, draft.peer,
            draft.source, DIRECTIONS.get(draft.direction, 'Unknown'), entry.assessment)


class FirewallTable(QAbstractTableModel):
    """Refresh snapshots as a whole. Selection never points at a reused rule number."""
    def __init__(self, parent):
        super().__init__(parent)
        self.section = 0
        self.rows = []
        self.colors = None

    def replace(self, section, entries, report, query):
        rows = []
        for entry in entries:
            values = _row(section, entry, report)
            if (not query or query in ' '.join(values).casefold()
                    or section == 0 and query in entry.description.casefold()):
                rows.append((entry, values))
        self.beginResetModel()
        self.rows = rows
        self.section = section
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS[self.section])

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return HEADERS[self.section][section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        values = self.rows[index.row()][1]
        col = index.column()
        value = values[col]
        if role == Qt.ItemDataRole.DisplayRole:
            return value
        if role == Qt.ItemDataRole.ToolTipRole:
            entry = self.rows[index.row()][0]
            if self.section == 0 and entry.spec and entry.spec.profile:
                value = entry.description
            return '<span>' + escape(value) + '</span>'
        if role == Qt.ItemDataRole.FontRole and (self.section, col) in ((0, 2), (2, 0), (2, 2)):
            return mono()
        if role == Qt.ItemDataRole.ForegroundRole and self.colors:
            if self.section == 0 and not col:
                return QColor({'Allow': self.colors.good, 'View only': self.colors.muted}.get(value, self.colors.warn))
            if self.section == 2 and col == 1:
                return QColor(self.colors.warn)


class AdminButton(QPushButton):
    """Two gentle edge pulses. Keep the label and the hit area still."""
    def __init__(self):
        super().__init__('Admin…')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.color = QColor()
        self.pulse = QVariantAnimation(self)
        self.pulse.setStartValue(0.)
        self.pulse.setKeyValueAt(.5, 1.)
        self.pulse.setEndValue(0.)
        self.pulse.setDuration(1350)
        self.pulse.setLoopCount(2)
        self.pulse.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.pulse.valueChanged.connect(lambda _: self.update())
        self.pulse.stateChanged.connect(lambda *_: self.update())

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.pulse.state() == QVariantAnimation.State.Running and self.isEnabled():
            painter = QPainter(self)
            color = QColor(self.color)
            color.setAlphaF(self.pulse.currentValue())
            painter.setPen(QPen(color, 2))
            painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
            painter.end()


class FirewallPage(TracePanel):
    lists_requested = Signal()
    preferences = Signal()
    access_changed = Signal()
    notify = Signal()

    def __init__(self, parent, folder):
        super().__init__(parent)
        self.history = History(folder)
        self.cleanup = Request(self)
        self.prune_retry = QTimer(self)
        self.prune_retry.setSingleShot(True)
        self.prune_retry.timeout.connect(self._prune)
        self.route_draft = False
        self.prune_timer = QTimer(self)
        self.prune_timer.setInterval(3_600_000)
        self.prune_timer.timeout.connect(self._prune)
        self.hide()
        self.setObjectName('activityPane')
        self.job = Request(self)
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._tick)
        self.watch = ThreatWatch(self)
        self.enabled = self.active = self.writing = False
        self.backend = 'auto'
        self.admin_minutes = DEFAULT_ADMIN_MINUTES
        self.prompt_shown = False
        self.session = None
        self.report = self.draft = self.dialog = None
        self.draft_choices = ()
        self.receipt = self.inverse = None
        self.expires = 0.
        self.cancel = Event()
        self.section = 0
        self.colors = None
        self.theme = ''
        self.message = ''
        self.failure = False

        body = QVBoxLayout(self)
        body.setContentsMargins(13, 10, 13, 10)
        body.setSpacing(7)
        bar = QHBoxLayout()
        body.addLayout(bar)
        self.state = _label()
        bar.addWidget(self.state, 1)
        self.view = TraceChoice()
        self.view.addItems(VIEWS)
        self.view.setAccessibleName('firewalld target and lifetime')
        self.view.currentIndexChanged.connect(self._switch_view)
        self.view.hide()
        bar.addWidget(self.view)
        self.snapshots = _button('Snapshots…', self._snapshots)
        self.snapshots.setToolTip('After Admin, save or restore this firewall view.')
        bar.addWidget(self.snapshots)
        self.preferences_button = _button('Preferences…', lambda: self.preferences.emit())
        bar.addWidget(self.preferences_button)
        self.refresh_button = _button('Refresh', self.refresh)
        self.refresh_button.setToolTip('Refresh this view without extending the current Admin session.')
        bar.addWidget(self.refresh_button)
        self.admin = AdminButton()
        self.admin.clicked.connect(self._admin)
        self.admin.hide()  # Owned by the shared main header once the window is assembled.
        result = QHBoxLayout()
        body.addLayout(result)
        self.status = _label('muted', True)
        result.addWidget(self.status, 1)
        self.verify_button = _button('Verify change…', self._verify)
        self.verify_button.setToolTip('Check a fresh read against Review using this Admin session.')
        self.undo = _button('Review undo…', self._undo)
        result.addWidget(self.verify_button)
        result.addWidget(self.undo)

        actions = QHBoxLayout()
        body.addLayout(actions)
        self.views = QButtonGroup(self)
        for index, title in enumerate(('Rules', 'Policies', 'Alerts')):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setChecked(index == 0)
            self.views.addButton(button, index)
            actions.addWidget(button)
        self.views.idClicked.connect(self._section)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Filter visible entries…')
        self.search.setAccessibleName('Filter visible firewall entries')
        self.search.textChanged.connect(self._populate)
        self.search.setClearButtonEnabled(True)
        actions.addWidget(self.search, 1)
        self.filter_reset = FilterReset(self._populate, ('Search', self.search))
        actions.addWidget(self.filter_reset)
        self.lists_button = _button('Lists…', self.lists_requested.emit)
        actions.addWidget(self.lists_button)
        self.refresh_lists = _button('Refresh lists', lambda: self.watch.check(True))
        actions.addWidget(self.refresh_lists)
        self.sources = _label('muted', True)
        body.addWidget(self.sources)

        pending = QHBoxLayout()
        body.addLayout(pending)
        self.pending = _label('section', True)
        pending.addWidget(self.pending, 1)
        self.discard = _button('Discard draft', self._discard)
        pending.addWidget(self.discard)

        self.stack = QStackedLayout()
        body.addLayout(self.stack, 1)
        self.model = FirewallTable(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setMinimumHeight(80)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(31)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(84)
        self.table.selectionModel().selectionChanged.connect(self._controls)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context)
        self.stack.addWidget(self.table)
        placeholder = QWidget()
        message = QVBoxLayout(placeholder)
        message.setContentsMargins(0, 0, 0, 0)
        message.setSpacing(12)
        message.addStretch()
        self.padlock = QLabel()
        self.padlock.setAccessibleName('Protected firewall rules')
        message.addWidget(self.padlock, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty = _label('muted', True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        message.addWidget(self.empty)
        self.unlock_button = _button('Admin…', self._admin)
        self.unlock_button.setObjectName('tracePrimary')
        self.unlock_button.setAccessibleName('Unlock protected rules with Admin')
        self.unlock_button.setMinimumWidth(120)
        message.addWidget(self.unlock_button, 0, Qt.AlignmentFlag.AlignHCenter)
        message.addStretch()
        self.stack.addWidget(placeholder)

        self.details = _label('muted', True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setMaximumHeight(72)
        body.addWidget(self.details)
        footer = QHBoxLayout()
        body.addLayout(footer)
        self.count = _label('muted')
        footer.addWidget(self.count, 1)
        self.actions = (
            _button('Add rule…', self._add),
            _button('Edit…', self._edit),
            _button('Delete…', self._delete),
            _button('Change policy…', self._policy),
            _button('Logging…', self._logging),
            _button('Clear alerts', self.watch.clear),
            _button('Create rule…', self._from_alert),
        )
        for button in self.actions:
            footer.addWidget(button)
        self.watch.changed.connect(self._alerts)
        self.watch.history_changed.connect(self._alerts)
        self.watch.alert.connect(self.notify)
        self._alerts()
        self._populate()


    @property
    def authorized(self):
        return bool(self.enabled and self.session and self.session.alive
                    and not self.cancel.is_set() and access.session_time() < self.expires)

    @property
    def unlocked(self):
        return bool(self.active and self.authorized and self.report and self.report.editable)

    def _prune(self):
        if self.job.isActive() or self.cleanup.isActive():
            self.prune_retry.start(500)
        else:
            self.prune_retry.stop()
            self.cleanup.submit(self.history.prune, self._pruned)

    def _pruned(self, value, error):
        if error:
            self._status(error, failure=True)

    def configure(self, settings):
        days = settings.firewall_snapshot_days
        changed = (self.enabled, self.backend) != (settings.firewall_enabled, settings.firewall_backend)
        duration_changed = self.admin_minutes != settings.firewall_admin_minutes
        self.admin_minutes = settings.firewall_admin_minutes
        if days != self.history.days or not settings.firewall_enabled:
            self.history.memory.clear()
        self.history.days = days
        if settings.firewall_enabled or self.history.folder.exists():
            self._prune()
            self.prune_timer.start()
        else:
            self.prune_timer.stop()
        self.enabled = settings.firewall_enabled
        self.backend = settings.firewall_backend
        domains = settings.domain_checks
        if self.session and (duration_changed or self.session.domains != domains):
            changed = True
        self.watch.configure(settings)
        if self.authorized and not changed:
            self.watch.set_session(self.session)
        if changed:
            self.watch.inventory(None)
            self.view.blockSignals(True)
            self.view.setCurrentIndex(0)
            self.view.blockSignals(False)
            self._discard()
            self.set_active(False)
        self._controls()

    def set_appearance(self, theme, colors):
        self.theme = theme
        self.colors = self.model.colors = colors
        self.admin.color = QColor(colors.accent)
        self.padlock.setPixmap(icon('lock', colors.selected if colors.ink else colors.accent, 60,
                                    axi=bool(colors.ink)).pixmap(QSize(60, 60), 2.))
        trace = getattr(self.window(), 'ui_style', '') == 'Trace'
        ink = colors.on_selected if trace else colors.accent
        self.unlock_button.setIcon(icon('unlock', ink, 17, axi=bool(colors.ink)))
        self.table.viewport().update()
        self._controls()

    def set_active(self, active, *, navigating=False):
        """Retain an approved session only while the full window stays visible."""
        active = bool(active and self.enabled)
        if active == self.active and (active or navigating or not self.session):
            return
        self.active = active
        self.prompt_shown = False
        if active:
            # Revalidate inventory (and any available Undo) with the same
            # helper. Neither a page change nor a read resets its deadline.
            if self.receipt and self.authorized:
                self._verify()
            else:
                self.refresh()
        else:
            self._discard()
            if not navigating or not self.authorized:
                # Includes a pending prompt. A late reply must not unlock.
                self._lock()
            self.search.clear()
            self._populate()
        self._controls()

    def shutdown(self):
        self.enabled = False
        self.set_active(False)
        self.cancel.set()
        self.watch.stop()
        self.prune_timer.stop()
        self.prune_retry.stop()
        self.history.memory.clear()

    def _lock(self):
        self.cancel.set()
        if self.session:
            self.session.close()
            self.session = None
            self.watch.set_session(None)
            self.watch.inventory(None)
        self.receipt = self.inverse = None
        self.expires = 0.
        self.clock.stop()
        self.report = None
        if self.dialog:
            self.dialog.reject()
        self.access_changed.emit()

    def _tick(self):
        if not self.authorized:
            self._lock()
            self._populate()
            if self.active and not self.job.isActive():
                self._read(False, feedback='Admin session ended. Choose Admin to unlock again.')
        else:
            self._controls()

    def _status(self, text='', *, failure=False):
        self.message, self.failure = text, failure
        self._controls()

    def _switch_view(self):
        self.route_draft = False
        if self.active:
            self.refresh()

    def lock(self):
        self._lock()
        self._populate()
        if self.active and not self.job.isActive():
            self.refresh()

    def _admin(self):
        if self.session:
            self.lock()
        elif self._can_start():
            self._read(True, start=True)

    def _can_start(self):
        return bool(self.active and not self.session and not self.job.isActive() and self.report
                    and self.report.backend in access.TOOLS and self.report.status in ('active', 'unknown')
                    and not self.report.conflict)

    def refresh(self):
        self._read(self.authorized)

    def _verify(self):
        if self.receipt and self.authorized:
            self._read(True, self.receipt)

    def _undo(self):
        if self.inverse and self.unlocked:
            self._review(self.inverse)

    def _read(self, admin, receipt=None, *, start=False, feedback='', failure=False):
        if self.job.isActive() or not (self.active or admin and self.authorized):
            return
        passive = self.report if start else None
        if start:
            # The concrete manager was selected by an unprivileged status read.
            manager = self.report.backend
            self._lock()
            self.cancel = Event()
            domains = any(key.endswith('domains') for key in self.watch.selected)
            self.session = AdminSession(manager, domains, self.admin_minutes)
        elif admin:
            if not self.authorized:
                self.lock()
                return
        else:
            self._lock()
            self.cancel = Event()
        token, session = self.cancel, self.session
        backend = session.manager if session else self.backend
        view = self.view.currentIndex() if backend in ('auto', 'firewalld') else 0
        if receipt:
            view = receipt.before.view
        self.report = self.receipt = self.inverse = None
        self._populate()

        def work():
            if start:
                session.start()
            if session:
                return access.inspect(backend, view, True, cancel=token, run=session.read)
            return access.inspect(backend, view, False, cancel=token)

        def finish(report, error):
            if token.is_set() or not (self.active or session and self.authorized):
                if self.active:
                    self.refresh()
                return
            if session:
                # An empty firewalld policies view is still a valid inventory.
                # Editing remains disabled until an editable scope is selected.
                if (not session.alive or not report or report.status != 'active'
                        or report.conflict or report.backend != backend):
                    message = error or (report.conflict or report.note if report else 'Admin session ended.')
                    self._lock()
                    if passive and not report:
                        self.report = passive
                        self._status(message, failure=True)
                    else:
                        self._status(message + ' Refresh to check status.', failure=True)
                    self._populate()
                    return
                self.expires = session.expires
                self.clock.start()
                self.watch.set_session(session)
                self.access_changed.emit()
            self.report = report
            if self.route_draft:
                self.route_draft = False
                if self._route_draft():
                    return
            self.watch.inventory(report)
            if report:
                self.view.setVisible(report.backend == 'firewalld')
            message = error or feedback
            if receipt and report:
                self.receipt = receipt
                try:
                    self.inverse = verify(receipt, report)
                    message = ('Verified. The current rules match Review.' if self.inverse else
                               'Verified. The change matches Review. An exact undo is unavailable.')
                except FirewallError as exc:
                    error = message = str(exc)
            self._status(message, failure=bool(error) or failure)
            self._populate()

        self.job.submit(work, finish)
        self._status('Waiting for system authorization…' if start else
                     'Verifying the requested change…' if receipt else 'Reading firewall status…')

    def _section(self, index):
        self.section = index
        self.views.button(index).setChecked(True)
        self.search.clear()
        self._populate()

    def show_draft(self, draft, choices=()):
        if not self.enabled:
            return
        self.draft = draft
        self.draft_choices = choices
        self._section(0)
        self.route_draft = self.job.isActive()
        if not self.route_draft:
            self._route_draft()
        self._controls()

    def _route_draft(self):
        if (self.draft and self.draft.direction == 'out' and self.report
                and self.report.backend == 'firewalld' and self.view.currentIndex() < 2):
            self.view.setCurrentIndex(self.view.currentIndex() + 2)
            return True
        return False

    def _discard(self):
        self.route_draft = False
        self.draft = None
        self.draft_choices = ()
        self._controls()

    def show_alerts(self):
        self._section(2)

    def _alerts(self):
        total = len(self.watch.history)
        self.views.button(2).setText(f'Alerts · {total}' if total else 'Alerts')
        self.sources.setText(self.watch.summary())
        list_status(self.lists_button, self.refresh_lists, self.watch)
        if self.section == 2:
            self._populate()

    def _populate(self):
        selected = self._selected() if self.section == 2 else None
        report = self.report
        if self.section == 2:
            entries = self.watch.history
        elif report:
            entries = report.scopes if self.section == 1 else report.rules
        else:
            entries = ()
        query = self.search.text().strip().casefold()
        self.model.replace(self.section, entries, report, query)
        self.table.setAccessibleName('Firewall ' + ('rules', 'policies', 'alerts')[self.section])
        self._fit_columns()
        if selected:
            for i, (entry, _) in enumerate(self.model.rows):
                if entry is selected:
                    self.table.selectRow(i)
                    break
        self.stack.setCurrentIndex(0 if self.model.rows else 1)
        if query:
            text = 'No entries match this filter.'
        elif self.section == 2:
            text = ('No matches seen in this session. Observations and lists may be incomplete.'
                    if self.watch.selected else 'Choose lists in Preferences → Lists.')
        elif not report or report.status != 'active':
            text = ('Use Admin to read protected rules.' if self._can_start() and report.status == 'unknown' else
                    'No active rules available in this view.')
        else:
            text = ('No supported host policies in this view.' if self.section else
                    'No rules in this view. Other chains, system defaults and services can still apply.')
        self.empty.setText(text)
        self._controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_columns()

    def _fit_columns(self):
        header = self.table.horizontalHeader()
        widths = WIDTHS[self.section]
        if self.width() < 1050:
            widths = ((90, 99, 0, 168, 106, 131), (110, 158, 125, 0, 84), (84, 0, 140, 108, 94, 148))[self.section]
        backend = self.report.backend if self.report else ''
        for i, width in enumerate(widths):
            hidden = ((self.section, i) in ((0, 5), (1, 1)) and backend == 'ufw'
                      or (self.section, i) == (0, 4) and backend == 'firewalld')
            self.table.setColumnHidden(i, hidden)
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive if width else QHeaderView.ResizeMode.Stretch)
            if width:
                self.table.setColumnWidth(i, width)

    def _selected(self):
        index = self.table.selectionModel().selectedRows()
        if index and self.model.section == self.section and 0 <= index[0].row() < len(self.model.rows):
            return self.model.rows[index[0].row()][0]
        return None

    def _controls(self):
        report, section, selected = self.report, self.section, self._selected()
        busy, unlocked = self.job.isActive(), self.unlocked
        ready = unlocked and not busy
        title = report.title + '  ·  ' + report.mode if report and report.status == 'active' else (
            report.title if report else MANAGERS[self.backend] + '  ·  Firewall')
        self.state.setText(title)
        self.state.setToolTip(title)
        text = self.message or (report.conflict or report.note if report else '')
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.verify_button.setVisible(bool(self.receipt))
        self.verify_button.setEnabled(not busy)
        self.undo.setVisible(bool(self.inverse and unlocked))
        self.undo.setEnabled(ready)
        self.snapshots.setEnabled(ready)
        if self.colors:
            p = self.colors
            ink = p.good if report and report.status == 'active' else p.fg
            self.state.setStyleSheet(f'color: {ink}; font-weight: 700;')
            self.status.setStyleSheet(f'color: {p.warn if self.failure or report and report.conflict else p.muted};')
        can_start = self._can_start()
        protected = bool(can_start and section != 2 and report.status == 'unknown' and not self.model.rows)
        show_prompt = protected and not self.search.text().strip()
        self.padlock.setVisible(show_prompt)
        self.unlock_button.setVisible(show_prompt)
        self.unlock_button.setEnabled(show_prompt)
        self.admin.setVisible(self.enabled and (self.active or bool(self.session)))
        self.admin.setEnabled(bool(self.session) or can_start)
        duration = '1 minute' if self.admin_minutes == 1 else f'{self.admin_minutes} minutes'
        description = (f'One system approval for up to {duration} across tabs. The prompt may name '
                       'Python and LinkWatch-Firewall. Use Lock in the header to end access early. '
                       'Hiding, minimising or switching to compact mode also locks it.')
        self.admin.setAccessibleName('Lock Firewall Admin' if self.authorized else
                                     'Cancel Firewall authorization' if self.session else 'Firewall Admin')
        self.admin.setToolTip(('End this Admin session now' if self.authorized else 'Cancel authorization')
                              if self.session else description)
        self.unlock_button.setToolTip(description)
        if self.colors:
            c = self.colors
            authorized = self.authorized
            ink = c.bad if authorized else c.accent
            self.admin.setIcon(icon('unlock' if authorized else 'lock', ink,
                                    16, axi=bool(c.ink)) if authorized or can_start else QIcon())
            style = (f'QPushButton {{ color: {c.bad}; background: {c.bg}; font-weight: 700; }}'
                     f'QPushButton:hover, QPushButton:focus {{ border-color: {c.bad}; }}' if authorized else
                     f'QPushButton {{ color: {c.accent}; }}' if can_start else '')
            if self.admin.styleSheet() != style:
                self.admin.setStyleSheet(style)
        if not protected:
            self.admin.pulse.stop()
        elif not self.prompt_shown and self.colors and self.isVisible():
            self.prompt_shown = True
            credit = getattr(self.window(), 'brand_credit', None)
            if credit and credit.allows_motion():
                self.admin.pulse.start()
        remaining = max(0, ceil(self.expires - access.session_time()))
        self.admin.setText(f'Lock · {remaining // 60}:{remaining % 60:02}' if self.authorized else
                           'Cancel' if self.session else 'Admin…')
        self.admin.setAccessibleDescription(self.admin.text() if self.authorized else self.admin.toolTip())
        for control in (self.view, self.refresh_button, self.preferences_button):
            control.setEnabled(not busy)
        self.sources.setVisible(section == 2)
        draft = self.draft if section == 0 else None
        self.pending.setVisible(bool(draft))
        self.discard.setVisible(bool(draft))
        self.discard.setEnabled(not busy)
        if draft:
            self.pending.setText('Draft  ·  ' + draft.summary + ('  ·  Choose Admin to edit' if not unlocked else ''))
        self.count.setText(f'{len(self.model.rows):,} shown  ·  ' + (
            'Applying…' if self.writing else 'Admin' if unlocked else 'Read-only'))
        add, edit, delete, policy, logging, clear, create = self.actions
        for i, button in enumerate(self.actions):
            button.setVisible((0, 0, 0, 1, 1, 2, 2)[i] == section)
        add.setText('Open draft…' if draft else 'Add rule…')
        add.setEnabled(ready)
        removable = bool(ready and section == 0 and selected and selected.spec)
        delete.setEnabled(removable)
        edit.setEnabled(removable and not selected.spec.profile)
        policy.setEnabled(bool(ready and section == 1 and selected and selected.policy and policy_options(report, selected)))
        logging.setVisible(bool(section == 1 and report and report.backend == 'ufw'))
        logging.setEnabled(bool(ready and report.logging))
        logging.setText('Logging · ' + report.logging + '…' if report and report.logging else 'Logging…')
        clear.setEnabled(bool(self.watch.history))
        create.setEnabled(bool(section == 2 and selected and not busy))
        if section == 2:
            detail = (f'{selected.indicator}  ·  {selected.source}  ·  {selected.draft.summary}' if selected else
                      'Last 100 alerts in memory. A match is a lead to check. DNS does not prove a site visit.')
        elif section == 1:
            detail = ('Choose the saved view to change a firewalld target. Changes take effect on the next reload.'
                      if report and report.backend == 'firewalld' and not report.saved else
                      'Changing defaults affects unmatched traffic. Keep an alternate way to restore access.')
        elif selected:
            detail = ('' if selected.spec else 'View only  ·  ') + selected.description
            if selected.spec and selected.spec.profile:
                detail += '  ·  Delete removes this family’s complete application rule.'
        else:
            detail = ('Review compares the current and proposed settings before each change.' if self.authorized else
                      f'Admin stays unlocked across tabs for up to {duration}. Use Lock in the header to end access.')
        self.details.setText(detail)
        self.details.setToolTip('<span>' + escape(detail) + '</span>')


    def _context(self, point):
        index = self.table.indexAt(point)
        if not index.isValid() or self.job.isActive():
            return
        self.table.selectRow(index.row())
        selected = self._selected()
        if not selected:
            return
        menu = QMenu(self)
        if self.section == 2:
            menu.addAction('Create firewall rule…', lambda: self.show_draft(selected.draft))
        elif not self.unlocked:
            if not self.session and self.admin.isEnabled():
                menu.addAction('Admin…', self._admin)
        else:
            for action in self.actions[:5]:
                if action.isVisible() and action.isEnabled():
                    menu.addAction(action.text(), action.click)
        if not menu.isEmpty():
            menu.exec(self.table.viewport().mapToGlobal(point))
        menu.deleteLater()

    def _from_alert(self):
        entry = self._selected()
        if self.section == 2 and entry:
            self.show_draft(entry.draft)

    def _show(self, dialog, *, keep=False):
        self.dialog = dialog
        try:
            return dialog.exec() == QDialog.DialogCode.Accepted and self.unlocked
        finally:
            self.dialog = None
            if not keep:
                dialog.deleteLater()

    def _add(self):
        if self.unlocked:
            self._editor(RuleEditor(self, self.report, draft=self.draft, choices=self.draft_choices))

    def _edit(self):
        row = self._selected()
        if self.unlocked and self.section == 0 and row and row.spec and not row.spec.profile:
            self._editor(RuleEditor(self, self.report, original=row))

    def _delete(self):
        row = self._selected()
        if self.unlocked and row:
            try:
                self._review(plan(self.report, Change('Delete', row.scope, original=row)))
            except FirewallError as exc:
                self._status(str(exc), failure=True)

    def _policy(self):
        if self.unlocked and self._selected():
            self._editor(PolicyEditor(self, self.report, self._selected()))

    def _logging(self):
        if self.unlocked:
            self._editor(PolicyEditor(self, self.report, self.report.scopes[0], logging=True))

    def _editor(self, editor):
        # Keep the form alive through preflight so Back can restore every field.
        if self._show(editor, keep=True) and editor.proposal:
            self._review(editor.proposal, editor=editor)
        else:
            editor.deleteLater()

    def _snapshots(self, operation='', entry=None):
        if not self.unlocked or self.job.isActive():
            return
        report, token, history, session = self.report, self.cancel, self.history, self.session

        def work():
            if operation == 'take':
                current = access.inspect(report.backend, report.view, True, cancel=token, run=session.read)
                if current != report or token.is_set():
                    raise FirewallError('The view changed. Refresh and try again.')
                history.save(current, 'Manual')
            elif operation == 'delete' and not token.is_set():
                history.remove(entry.name)
            return history.records(report)

        def ready(records, error):
            if token.is_set() or not self.unlocked:
                if self.active:
                    self.refresh()
                return
            self._status(error, failure=bool(error))
            if error:
                return
            listing = SnapshotDialog(self, report, *records, history.days)
            if not self._show(listing):
                return
            if listing.action == 'review':
                self._review(listing.restore[1][0], restore=listing.restore)
            elif listing.action:
                self._snapshots(listing.action, listing.entry)

        self.job.submit(work, ready)
        self._status('Checking the current inventory…' if operation == 'take' else 'Reading snapshots…')

    def _review(self, proposal, *, restore=None, editor=None):
        if not self.unlocked or self.job.isActive() or self.report is not proposal.before:
            if editor:
                editor.deleteLater()
            return
        token = self.cancel

        def ready(host, error):
            if token.is_set() or not self.unlocked or self.report is not proposal.before:
                if editor:
                    editor.deleteLater()
                if self.active:
                    self.refresh()
                return
            self._status(error, failure=bool(error))
            if error:
                if editor:
                    editor.deleteLater()
                return
            batch = getattr(editor, 'batch', None)
            if batch and not batch.current(self.watch):
                self._status('A list changed or expired. Open a new rule to review the current lists.', failure=True)
                editor.deleteLater()
                return
            final = ReviewDialog(self, proposal, host, undo=proposal is self.inverse, restore=restore,
                                 editor=editor)
            accepted = self._show(final)
            if self.unlocked and not token.is_set() and proposal.before is self.report:
                if accepted:
                    self._apply(proposal, host, final.confirmation.text(), restore=restore, batch=batch)
                elif final.go_back and editor:
                    self._editor(editor)
                    return
            if editor:
                editor.deleteLater()

        self.job.submit(access.surroundings, ready)
        self._status('Checking local addresses, gateways and DNS servers…')

    def _apply(self, proposal, host, confirmed, *, restore=None, batch=None):
        if not self.unlocked or self.job.isActive():
            return
        if batch and not batch.current(self.watch):
            self._status('A list changed during Review. No rules were submitted. Review the current lists.', failure=True)
            return
        token, expires, session = self.cancel, self.expires, self.session
        self.writing = True
        self.access_changed.emit()

        def finish(message, error):
            self.writing = False
            self.access_changed.emit()
            self.watch.inventory(None)
            if token.is_set() or not self.authorized:
                self._lock()
                self._status('Admin session ended. Refresh the rules to check the result.', failure=True)
                self._populate()
                return
            if not error and not restore and proposal.change.operation == 'Add':
                self._discard()
            # The previous inventory can no longer be edited. Read it again
            # under the original deadline, without retrying a failed write.
            self._read(True, None if error or restore or batch else proposal, feedback=error or message, failure=bool(error))

        history = self.history
        if batch:
            self.job.submit(lambda: list_rules.apply(batch, host, confirmed, expires, token,
                                                     history=history, session=session), finish)
        elif restore:
            self.job.submit(lambda: access.restore(history, *restore, host, confirmed, expires, token,
                                                   session=session), finish)
        else:
            self.job.submit(lambda: access.commit(proposal, host, confirmed, expires, token,
                                                  history=history, session=session), finish)
        self._status('Rechecking the approved change and saving a recovery snapshot.')
