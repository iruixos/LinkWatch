"""Local drafts and the final review. These dialogs never run a system command."""
from __future__ import annotations

from html import escape

from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton)

from .system_dialog import SystemDialog, _choice, _label
from .firewall import (ACTIONS, DIRECTIONS, INTERFACE, MANAGERS, Change, FirewallError, Spec, comparison,
                       plan, policy_options, require, risks)
from .firewall_history import restore_plans
from .preference_widgets import Check
from .tracewidgets import tint


class RuleEditor(SystemDialog):
    def __init__(self, parent, report, original=None, draft=None):
        super().__init__(parent, 'Edit rule' if original else 'New rule',
                         f'{MANAGERS[report.backend]}  ·  {report.mode}  ·  Applies to all matching apps',
                         'Review…', (590, 658 if draft else 598))
        self.report, self.original, self.draft = report, original, draft
        self.proposal = None
        old = original.spec if original else None
        if draft:
            self.body.addWidget(_label(draft.summary, 'reviewNote'))
            self.body.addWidget(_label('Check the direction and port. The connection is a snapshot. '
                                        'A rule can also affect other local addresses or services.'))
        self.form = form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        self.body.addLayout(form)
        self.direction = _choice([('', 'Choose direction…'), *DIRECTIONS.items()])
        self.scope = _choice([])
        self.action = _choice([('', 'Choose action…'), *ACTIONS.items()])
        self.peer = QLineEdit()
        self.peer.setPlaceholderText('IPv4, IPv6 or CIDR')
        self.peer.setMaxLength(256)
        self.any_peer = Check('Any address')
        self.protocol = _choice([('tcp', 'TCP'), ('udp', 'UDP'), ('any', 'Any protocol')])
        self.port = QLineEdit()
        self.port.setPlaceholderText('1–65535')
        self.port.setMaxLength(16)
        self.all_ports = Check('All ports')
        self.adapter = _choice([('', 'All interfaces')])
        self.adapter.setAccessibleName('Interface')
        self.interface = QLineEdit()
        self.interface.setAccessibleName('Custom interface name')
        self.interface.setPlaceholderText('Interface name, e.g. wg0')
        self.interface.setMaxLength(64)
        for title, control in (('Direction', self.direction), ('Scope', self.scope), ('Action', self.action),
                               ('Remote peer', self.peer), ('Protocol', self.protocol), ('Service port', self.port)):
            control.setAccessibleName(title)
            if control is self.scope and report.backend == 'ufw':
                control.hide()
                continue
            if control is self.peer or control is self.port:
                row = QHBoxLayout()
                row.setSpacing(8)
                row.addWidget(control, 1)
                row.addWidget(self.any_peer if control is self.peer else self.all_ports)
                form.addRow(title, row)
            else:
                form.addRow(title, control)
        if report.backend != 'firewalld':
            # Snapshot the full inventory, including unmonitored and virtual
            # devices. A hotplug while editing must never change the selection.
            window = parent.window()
            aliases = getattr(getattr(window, 'settings', None), 'aliases', {})
            for name, device in getattr(window, 'adapters', {}).items():
                if name == 'lo':
                    continue
                self.adapter.addItem(device.display(aliases), name)
                if not INTERFACE.fullmatch(name):
                    item = self.adapter.model().item(self.adapter.count() - 1)
                    item.setEnabled(False)
                    item.setToolTip('This name cannot be represented safely in a rule.')
            self.adapter.addItem('lo (Loopback)', 'lo')
            self.adapter.addItem('Custom', None)
            form.addRow('Interface', self.adapter)
            form.addRow('Name', self.interface)
            saved = old.interface if old else ''
            index = self.adapter.findData(saved)
            if index < 0:
                self.interface.setText(saved)
                index = self.adapter.count() - 1
            self.adapter.setCurrentIndex(index)
            self.adapter.currentIndexChanged.connect(self._interface_changed)
            self._interface_changed()
        else:
            self.adapter.hide()
            self.interface.hide()
        self.note = _label('')
        self.body.addWidget(self.note)
        self.body.addStretch()
        self.problem = _label('', 'settingsStatus')
        self.buttons.insertWidget(0, self.problem, 1)
        self.next.clicked.connect(self.prepare)
        self.any_peer.toggled.connect(self.peer.setDisabled)
        self.all_ports.toggled.connect(self.port.setDisabled)
        self.protocol.currentIndexChanged.connect(self._protocol)
        self.direction.currentIndexChanged.connect(self._direction)
        self.scope.currentIndexChanged.connect(self._description)
        self.direction.setEnabled(not old)
        self.scope.setEnabled(not old and report.backend != 'ufw')
        self.action.setCurrentIndex(self.action.findData(old.action if old else ''))
        self.peer.setText(old.peer if old else draft.peer if draft else '')
        self.any_peer.setChecked(bool(old and not old.peer))
        self.protocol.setCurrentIndex(self.protocol.findData(old.protocol if old else draft.protocol if draft else 'tcp'))
        direction = old.direction if old else draft.direction if draft else ''
        if direction:
            self.direction.setCurrentIndex(self.direction.findData(direction))
        else:
            self._direction()
        if old:
            self.port.setText(str(old.port) if old.port else '')
            self.all_ports.setChecked(not old.port)
        self._protocol()

    def _interface_changed(self):
        custom = self.adapter.currentIndex() >= 0 and self.adapter.currentData() is None
        self.form.setRowVisible(self.interface, custom)
        self.adapter.setToolTip('Use the exact Linux interface name.' if custom else
                                '<span>' + escape(self.adapter.currentText()) + '</span>')

    def _protocol(self):
        any_protocol = self.protocol.currentData() == 'any'
        if any_protocol:
            self.all_ports.setChecked(True)
        self.all_ports.setEnabled(not any_protocol)

    def _direction(self):
        direction = self.direction.currentData()
        options = [s for s in self.report.scopes if s.direction == direction]
        self.scope.clear()
        if len(options) != 1:
            self.scope.addItem('Choose scope…' if options else 'No matching scope', None)
        for scope in options:
            self.scope.addItem(scope.title, scope)
        if self.original:
            self.scope.setCurrentIndex(next(i for i, s in enumerate(options, int(len(options) != 1))
                                            if s == self.original.scope))
        if self.draft:
            port = self.draft.peer_port if direction == 'out' else self.draft.local_port if direction else 0
            self.port.setText(str(port) if port else '')
        self._description()

    def _description(self):
        direction, scope = self.direction.currentData(), self.scope.currentData()
        if not direction:
            note = 'Inbound matches the remote source and local port. Outbound matches the remote destination and port.'
        elif not scope and self.report.backend == 'firewalld' and direction == 'out' and self.report.view < 2:
            note = 'For outbound traffic choose Policies and an existing policy from HOST in the Firewall tab.'
        elif not scope:
            note = 'Choose an existing scope that handles this direction.'
        else:
            note = ('Remote source and local destination port.' if direction == 'in'
                    else 'Remote destination and its service port.')
            if self.report.backend == 'firewalld':
                note += '  Applies to the entire selected zone or policy.'
            if scope.context:
                note += '  ' + scope.context
        self.note.setText(note)

    def prepare(self):
        try:
            direction, scope = self.direction.currentData(), self.scope.currentData()
            require(direction and scope, 'Choose a direction and an existing scope.')
            peer = self.peer.text().strip()
            require(peer or self.any_peer.isChecked(), 'Enter a peer or choose Any address.')
            raw = self.port.text().strip()
            if not self.all_ports.isChecked():
                require(raw.isascii() and raw.isdigit() and len(raw) <= 5 and 1 <= int(raw) <= 65535,
                        'Enter a port from 1 to 65535 or choose All ports.')
            require(self.adapter.currentIndex() >= 0, 'Choose an interface or All interfaces.')
            interface = self.adapter.currentData()
            if interface is None:
                interface = self.interface.text().strip()
                require(interface, 'Enter a custom interface name or choose All interfaces.')
            spec = Spec(direction, self.action.currentData(), '' if self.any_peer.isChecked() else peer,
                        self.protocol.currentData(), 0 if self.all_ports.isChecked() else int(raw), interface)
            self.proposal = plan(self.report, Change('Edit' if self.original else 'Add', scope, spec, self.original))
        except FirewallError as exc:
            self.problem.setText(str(exc))
            return
        self.accept()


class PolicyEditor(SystemDialog):
    def __init__(self, parent, report, scope, logging=False):
        operation = 'Logging' if logging else 'Policy'
        current = report.logging if logging else scope.policy
        target = 'UFW logging' if logging else scope.title + ' · default policy'
        super().__init__(parent, target, f'{report.mode}  ·  Current setting  {current}', 'Review…', (520, 300))
        options = ('off', 'low', 'medium', 'high', 'full') if logging else policy_options(report, scope)
        self.choice = _choice((value, value) for value in options if value != current)
        self.choice.setAccessibleName(target)
        self.body.addWidget(self.choice)
        self.body.addWidget(_label('This changes how UFW logs traffic for all interfaces.' if logging else
                                   'The default applies when no earlier rule decides the outcome.'))
        self.body.addStretch()
        self.proposal = None

        def prepare():
            self.proposal = plan(report, Change(operation, scope, value=self.choice.currentData()))
            self.accept()

        self.next.clicked.connect(prepare)


class ReviewDialog(SystemDialog):
    """The last screen on every write path, including deletion and policies."""

    def __init__(self, parent, proposal, host, *, undo=False, restore=None):
        self.proposal = proposal
        self.warnings = risks(proposal, host)
        report, change = proposal.before, proposal.change
        op = {'Policy': 'Change policy', 'Logging': 'Change logging'}.get(change.operation, change.operation + ' rule')
        scope = 'All interfaces' if change.operation == 'Logging' else change.scope.title
        title = 'Review undo  ·  ' if undo else 'Review  ·  '
        rows = comparison(proposal)
        if restore:
            entry, plans = restore
            title, op = 'Review restore  ·  ', f'{len(plans)} pending'
            scope = entry.title
            rows = tuple(_restore_row(i, p) for i, p in enumerate(plans, 1))
            warnings = [warning for p in plans for warning in risks(p, host)]
            self.warnings = ('Restore runs in the order shown. If it stops, earlier changes can remain in effect.',
                             *dict.fromkeys(warnings))
        super().__init__(parent, title + op, f'{MANAGERS[report.backend]}  ·  {scope}  ·  {report.mode}',
                         'Apply restore' if restore else 'Apply change', (725, 660 if self.warnings else 484))
        self.cancel.setText('Cancel')
        self.next.clicked.connect(self.confirm)
        self.next.setEnabled(not self.warnings)
        self.next.setAccessibleName('Apply reviewed restore' if restore else 'Apply reviewed change')
        p = self.colors
        if restore:
            self.body.addWidget(_label('Only differences are shown. Keep local access available. '
                                       'A fresh snapshot is saved before the first action.', 'reviewNote'))
        elif change.scope.context:
            self.body.addWidget(_label(change.scope.context))
        header = ('Change', 'Current', 'From snapshot') if restore else ('Field', 'Current', 'Proposed')
        self.comparison(header, rows, removing=change.operation == 'Delete' and not restore)
        if self.warnings:
            self.body.addWidget(_label('Check the impact before applying', 'settingsStatus'))
            warnings = _label('\n'.join('•  ' + x for x in self.warnings))
            warnings.setStyleSheet(f'QLabel {{ background: {tint(p.panel, p.warn, .09)}; color: {p.fg}; '
                                   f'border-left: 3px solid {p.warn}; padding: 9px; }}')
            self.body.addWidget(warnings)
        if not restore:
            self.body.addWidget(_label('  →  '.join(s.label for s in proposal.steps), 'settingsCaption'))
        self.body.addWidget(_label(report.note + '  This change uses your current Admin session. '
                                   'You apply changes at your own risk. Keep a way '
                                   'to restore access locally.'))
        self.body.addStretch()
        self.confirmation = QLineEdit()
        self.confirmation.setAccessibleName('Type APPLY to confirm the risks')
        self.confirmation.setMaxLength(32)
        self.confirmation.setFixedWidth(106)
        self.buttons.insertWidget(0, self.confirmation)
        self.confirmation.setVisible(bool(self.warnings))
        if self.warnings:
            prompt = _label('Type APPLY to confirm the risks', 'settingsCaption')
            prompt.setMinimumWidth(120)
            self.buttons.insertWidget(0, prompt, 2)
            self.confirmation.textChanged.connect(lambda value: self.next.setEnabled(value == 'APPLY'))
            self.confirmation.setFocus()
        else:
            self.cancel.setFocus()

    def confirm(self):
        if not self.warnings or self.confirmation.text() == 'APPLY':
            self.accept()


def _restore_row(number, proposal):
    c = proposal.change
    title = f'{number}. {c.operation}\n{c.scope.title}'
    if c.operation in ('Policy', 'Logging'):
        caption, current, wanted = comparison(proposal)[0]
        return (f'{number}. {caption}' if c.operation == 'Logging' else title, current, wanted)

    def describe(spec, form):
        if not spec:
            return 'No rule'
        return (f'{ACTIONS[spec.action]} · {DIRECTIONS[spec.direction]} · {spec.address}\n'
                f'{spec.service} · {spec.interface or "All in scope"}' + (' · simple port' if form == 'port' else ''))

    old = describe(c.original.spec, c.original.form) if c.original else 'No rule'
    new = describe(c.spec, 'port' if c.simple_port else '') if c.spec else 'Rule removed'
    if c.prepend:
        new += '\nInsert first'
    elif c.anchor:
        new += '\nBefore ' + c.anchor.detail
    return title, old, new


class SnapshotDialog(SystemDialog):
    def __init__(self, parent, report, entries, skipped, days):
        lifetime = f'{days} days' if days > 1 else '1 day' if days else 'This session'
        super().__init__(parent, 'Firewall snapshots', f'{MANAGERS[report.backend]}  ·  {report.mode}  ·  {lifetime}',
                         'Review restore…', (680, 555))
        self.report = report
        self.entries = entries
        self.action = ''
        self.restore = None
        self.entry = None
        controls = QHBoxLayout()
        self.choice = _choice((i, entry.title) for i, entry in enumerate(entries))
        self.choice.setAccessibleName('Snapshot date and origin')
        controls.addWidget(self.choice, 1)
        take = QPushButton('Take snapshot')
        take.setAutoDefault(False)
        take.clicked.connect(self._take)
        controls.addWidget(take)
        self.body.addLayout(controls)
        self.summary = _label('', 'settingsCaption')
        self.body.addWidget(self.summary)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName('Snapshot inventory')
        self.detail.setMinimumHeight(110)
        self.body.addWidget(self.detail, 1)
        self.problem = _label('', 'settingsStatus')
        self.body.addWidget(self.problem)
        self.body.addWidget(_label('Only this manager and view are captured. A snapshot stores local rule details. '
                                   'Restore never starts a service or imports commands. '
                                   'Use your system tools for a full backup.'))
        if skipped:
            self.body.addWidget(_label(f'{skipped} unreadable or foreign snapshots skipped.', 'settingsStatus'))
        self.delete = QPushButton('Delete snapshot…')
        self.delete.setAutoDefault(False)
        self.delete.clicked.connect(self._delete)
        self.buttons.insertWidget(0, self.delete)
        self.choice.currentIndexChanged.connect(self._select)
        self.next.clicked.connect(self._review)
        self._select()

    def _select(self):
        self.next.setEnabled(False)
        self.delete.setEnabled(bool(self.entries))
        self.choice.setEnabled(bool(self.entries))
        self.problem.clear()
        if not self.entries:
            self.summary.setText('No snapshots yet for this manager and view.')
            return
        self.entry = self.entries[self.choice.currentData()]
        snapshot = self.entry.report
        lines = [f'{s.title}  ·  {s.policy or "—"}  {s.context}' for s in snapshot.scopes]
        if snapshot.logging:
            lines.append('Logging  ·  ' + snapshot.logging)
        lines.extend(f'{r.scope.title}  ·  {r.description}' for r in snapshot.rules)
        self.detail.setPlainText('\n'.join(lines))
        self.summary.setText(f'{len(snapshot.rules)} rules  ·  {len(snapshot.scopes)} scopes')
        try:
            changes = restore_plans(self.report, snapshot)
        except FirewallError as exc:
            self.problem.setText(str(exc))
            return
        if not changes:
            self.summary.setText('This snapshot matches the displayed configuration.')
            return
        self.summary.setText(self.summary.text() + f'  ·  {len(changes)} changes to restore')
        self.restore = self.entry, changes
        self.next.setEnabled(True)

    def _review(self):
        if self.restore and self.next.isEnabled():
            self.action = 'review'
            self.accept()

    def _take(self):
        self.action = 'take'
        self.accept()

    def _delete(self):
        if self.entry and QMessageBox.question(
                self, 'Delete snapshot?', 'Permanently remove this local snapshot?\n' + self.entry.title,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            self.action = 'delete'
            self.accept()
