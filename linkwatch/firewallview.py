"""Optional native firewall UI. Authorization is scoped to a visible, current inventory."""
from __future__ import annotations

from datetime import datetime
from html import escape
from threading import Event

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QStackedLayout, QTableView, QVBoxLayout)

from . import firewall_access as access
from .firewall import (ACTIONS, DIRECTIONS, MANAGERS, VIEWS, Change, FirewallError, plan,
                       policy_options, verify)
from .jobs import Request
from .firewall_editor import PolicyEditor, ReviewDialog, RuleEditor, SnapshotDialog
from .firewall_history import History
from .threatwatch import ThreatWatch
from .traceaxi import TraceChoice, TracePanel
from .tracewidgets import mono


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
    ('Action', 'Direction', 'Peer / expression', 'Service', 'Interface', 'Scope'),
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
        any_ip = {'ip': 'Any IPv4', 'ip6': 'Any IPv6'}.get(scope.kind, 'Any address')
        return (ACTIONS[spec.action], direction, spec.peer or any_ip, spec.service,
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
            if not query or query in ' '.join(values).casefold():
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
            return '<span>' + escape(value) + '</span>'
        if role == Qt.ItemDataRole.FontRole and (self.section, col) in ((0, 2), (2, 0), (2, 2)):
            return mono()
        if role == Qt.ItemDataRole.ForegroundRole and self.colors:
            if self.section == 0 and not col:
                return QColor({'Allow': self.colors.good, 'View only': self.colors.muted}.get(value, self.colors.warn))
            if self.section == 2 and col == 1:
                return QColor(self.colors.warn)


class FirewallPage(TracePanel):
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
        self.report = self.draft = self.dialog = None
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
        self.refresh_button.setToolTip('Lock editing and refresh the visible system rules without authorization.')
        bar.addWidget(self.refresh_button)
        self.admin = _button('Admin…', self._admin)
        bar.addWidget(self.admin)
        result = QHBoxLayout()
        body.addLayout(result)
        self.status = _label('muted', True)
        result.addWidget(self.status, 1)
        self.verify_button = _button('Verify change…', self._verify)
        self.verify_button.setToolTip('Authorize a new read to check the result against Review.')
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
        actions.addWidget(self.search, 1)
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
        self.empty = _label('muted', True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty)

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
        self.watch.alert.connect(self.notify)
        self._alerts()
        self._populate()


    @property
    def unlocked(self):
        return bool(self.active and self.report and self.report.editable
                    and not self.cancel.is_set() and access.session_time() < self.expires)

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
        changed = (self.enabled, self.backend, self.history.days) != (
            settings.firewall_enabled, settings.firewall_backend, days)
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
        self.watch.configure(settings)
        if changed:
            self.watch.inventory(None)
            self.view.blockSignals(True)
            self.view.setCurrentIndex(0)
            self.view.blockSignals(False)
            self.draft = None
            self.set_active(False)

    def set_appearance(self, theme, colors):
        self.theme = theme
        self.colors = self.model.colors = colors
        self.table.viewport().update()
        self._controls()

    def set_active(self, active):
        active = bool(active and self.enabled)
        if active == self.active:
            return
        self.active = active
        if active:
            self.refresh()
        else:
            self.draft = None
            self._lock()
            self.search.clear()
            self._populate()

    def shutdown(self):
        self.enabled = False
        self.set_active(False)
        self.cancel.set()
        self.watch.stop()
        self.prune_timer.stop()
        self.prune_retry.stop()
        self.history.memory.clear()

    def _lock(self):
        if self.clock.isActive():
            # End the use of protected inventory for alert classification too.
            self.watch.inventory(None)
        self.receipt = self.inverse = None
        self.cancel.set()
        self.expires = 0.
        self.clock.stop()
        self.report = None
        if self.dialog:
            self.dialog.reject()
        self.access_changed.emit()

    def _tick(self):
        if not self.unlocked:
            self._lock()
            self._status('Admin expired. Unlock and review again.')
            self._populate()
        else:
            self._controls()

    def _status(self, text='', *, failure=False):
        self.message, self.failure = text, failure
        self._controls()

    def _switch_view(self):
        self.route_draft = False
        if self.active:
            self.refresh()

    def _admin(self):
        if self.unlocked:
            self.refresh()
        else:
            self._read(True)

    def refresh(self):
        self._read(False)

    def _verify(self):
        if self.receipt:
            self._read(True, self.receipt)

    def _undo(self):
        if self.inverse and self.unlocked:
            self._review(self.inverse)

    def _read(self, admin, receipt=None):
        if not self.active or self.job.isActive():
            return
        self._lock()
        self.report = None
        token = self.cancel = Event()
        backend, view = self.backend, self.view.currentIndex()
        if receipt:
            backend, view = receipt.before.backend, receipt.before.view
        self._populate()

        def finish(report, error):
            if token.is_set() or not self.active:
                if self.active:
                    self.refresh()
                return
            self.report = report
            if self.route_draft and not admin:
                self.route_draft = False
                if self._route_draft():
                    return
            self.watch.inventory(report)
            if report:
                self.view.setVisible(report.backend == 'firewalld')
            if admin and report and report.editable:
                self.expires = access.session_time() + access.ADMIN_SECONDS
                self.clock.start()
                self.access_changed.emit()
            message = error
            if receipt and report:
                try:
                    self.inverse = verify(receipt, report)
                    message = ('Verified. The current rules match Review.' if self.inverse else
                               'Verified. The change matches Review. An exact undo is unavailable.')
                except FirewallError as exc:
                    error = message = str(exc)
            elif receipt:
                self.receipt = receipt
            self._status(message, failure=bool(error))
            self._populate()

        self.job.submit(lambda: access.inspect(backend, view, admin, cancel=token), finish)
        self._status('Waiting for system authorization…' if admin else 'Reading firewall status…')

    def _section(self, index):
        self.section = index
        self.views.button(index).setChecked(True)
        self.search.clear()
        self._populate()

    def show_draft(self, draft):
        if not self.enabled:
            return
        self.draft = draft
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
        self._controls()

    def show_alerts(self):
        self._section(2)

    def _alerts(self):
        total = len(self.watch.history)
        self.views.button(2).setText(f'Alerts · {total}' if total else 'Alerts')
        self.sources.setText(self.watch.summary())
        self.refresh_lists.setEnabled(bool(self.watch.selected) and not self.watch.busy)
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
                    if self.watch.selected else 'Choose IP addresses or domains in Preferences → Firewall.')
        elif not report or report.status != 'active':
            text = ('Use Admin to read protected rules.' if report and report.status == 'unknown' else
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
        self.admin.setEnabled(not busy and bool(report) and report.status in ('active', 'unknown')
                              and not report.conflict)
        self.admin.setToolTip('Lock now' if unlocked else 'Request system authorization for up to five minutes '
                              'of editing. Each change still needs Review and system approval.')
        remaining = max(0, int(self.expires - access.session_time()))
        self.admin.setText(f'Lock · {remaining // 60}:{remaining % 60:02}' if unlocked else 'Admin…')
        for control in (self.view, self.refresh_button, self.preferences_button):
            control.setEnabled(not busy)
        self.sources.setVisible(section == 2)
        self.refresh_lists.setVisible(section == 2)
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
        for item in (edit, delete):
            item.setEnabled(bool(ready and section == 0 and selected and selected.spec))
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
            detail = ('' if selected.spec else 'View only  ·  ') + selected.detail
        else:
            detail = ('Review compares the current and proposed settings before each change.' if unlocked else
                      'Admin unlocks editing for five minutes. Leaving this tab locks it again.')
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
            if self.admin.isEnabled():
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

    def _show(self, dialog):
        self.dialog = dialog
        try:
            return dialog.exec() == QDialog.DialogCode.Accepted and self.unlocked
        finally:
            self.dialog = None
            dialog.deleteLater()

    def _add(self):
        if self.unlocked:
            self._editor(RuleEditor(self, self.report, draft=self.draft))

    def _edit(self):
        if self.unlocked and self._selected():
            self._editor(RuleEditor(self, self.report, original=self._selected()))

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
        if self._show(editor) and editor.proposal:
            self._review(editor.proposal)

    def _snapshots(self, operation='', entry=None):
        if not self.unlocked or self.job.isActive():
            return
        report, token, history = self.report, self.cancel, self.history

        def work():
            if operation == 'take':
                current = access.inspect(report.backend, report.view, True, cancel=token)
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

    def _review(self, proposal, *, restore=None):
        if not self.unlocked or self.job.isActive() or self.report is not proposal.before:
            return
        token = self.cancel

        def ready(host, error):
            if token.is_set() or not self.unlocked:
                if self.active:
                    self.refresh()
                return
            self._status(error, failure=bool(error))
            if error:
                return
            final = ReviewDialog(self, proposal, host, undo=proposal is self.inverse, restore=restore)
            if self._show(final) and not token.is_set() and proposal.before is self.report:
                self._apply(proposal, host, final.confirmation.text(), restore=restore)

        self.job.submit(access.surroundings, ready)
        self._status('Checking local addresses, gateways and DNS servers…')

    def _apply(self, proposal, host, confirmed, *, restore=None):
        if not self.unlocked or self.job.isActive():
            return
        token, expires = self.cancel, self.expires
        self.writing = True
        self.access_changed.emit()

        def finish(message, error):
            self.writing = False
            visible = self.active and not token.is_set()
            self._lock()
            self.watch.inventory(None)
            if not error and visible and not restore:
                self.receipt = proposal
            if not error and not restore and proposal.change.operation == 'Add':
                self.draft = None
            self._status(error or (message if visible else 'Request finished. Refresh to check the current rules.'),
                         failure=bool(error))
            self._populate()

        history = self.history
        if restore:
            self.job.submit(lambda: access.restore(history, *restore, host, confirmed, expires, token), finish)
        else:
            self.job.submit(lambda: access.commit(proposal, host, confirmed, expires, token, history=history), finish)
        self._status('Rechecking the approved change and saving a snapshot. '
                     'You can cancel a system prompt to stop further actions.')
