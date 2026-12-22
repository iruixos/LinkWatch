"""Local drafts and the final review. These dialogs never run a system command."""
from __future__ import annotations

from dataclasses import replace
from html import escape
from threading import Event

from PySide6.QtCore import QSignalBlocker, QSize, Qt

from PySide6.QtWidgets import (QFormLayout, QFrame, QHBoxLayout, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from . import list_rules
from .list_sources import FEEDS
from .system_dialog import SystemDialog, _choice, _label
from .firewall import (ACTIONS, DIRECTIONS, INTERFACE, MANAGERS, Change, Draft, FirewallError, Spec,
                       comparison, network,
                       plan, policy_options, require, risks)
from .firewall_history import restore_plans
from .jobs import Request
from .preference_widgets import Check, ElidedCheck, section_icon
from .tracewidgets import tint


class RuleEditor(SystemDialog):
    """A frozen traffic sample can seed a rule. Only typed endpoints go to the helper."""

    STEPS = (('Traffic', 'Monitoring', 'Start with a connection or enter the rule manually.'),
             ('Endpoints', 'Adapter', 'Check both ends of the traffic before choosing an action.'),
             ('Rule', 'Firewall', 'Choose the action and where the rule applies.'))

    def __init__(self, parent, report, original=None, draft=None, *, choices=()):
        title = 'Edit rule' if original else 'New rule'
        watch = getattr(parent, 'watch', None)
        has_lists = not original and watch and any(key.endswith('ips') for key in watch.selected)
        super().__init__(parent, title, '', 'Next', (792, 680 if has_lists else 564))
        self.setMinimumSize(610, 365)
        self.report, self.original, self.draft = report, original, draft
        self.proposal = self.batch = None
        self.watch = watch
        self.step = 0
        self.activity = getattr(parent.window(), 'activity', None)
        self.read_job = Request(self)
        self.read_cancel = Event()
        self.finished.connect(lambda *_: self.read_cancel.set())
        self._sidebar(title)
        self.panels = []
        self._traffic(choices)
        self._endpoints()
        self._rule(parent)
        self.body.addStretch()
        self.problem = _label('', 'settingsStatus')
        self.problem.setStyleSheet(f'color: {self.colors.warn}; padding: 5px 14px;')
        self.layout().insertWidget(1, self.problem)
        self.buttons.removeWidget(self.cancel)
        self.buttons.insertWidget(0, self.cancel)
        self.back = QPushButton('Back')
        self.back.setAutoDefault(False)
        self.buttons.insertWidget(self.buttons.indexOf(self.next), self.back)
        self.back.clicked.connect(lambda: self._go(self.step - 1))
        self.next.clicked.connect(lambda: self._go(self.step + 1) if self.step < 2 else self.prepare())
        self.steps.currentRowChanged.connect(self._go)
        self.direction.currentIndexChanged.connect(self._direction)
        self.protocol.currentIndexChanged.connect(self._protocol)
        self.scope.currentIndexChanged.connect(self._description)
        self.direction.setEnabled(not original)
        self.scope.setEnabled(not original and report.backend != 'ufw')
        self._seed(original.spec if original else draft)
        if original:
            self.action.setCurrentIndex(self.action.findData(original.spec.action))
        else:
            self._populate_apps(draft)
        self._show_step(0)

    def _sidebar(self, title):
        rail = QFrame()
        rail.setObjectName('settingsRail')
        rail.setFixedWidth(173)
        self.content.insertWidget(0, rail)
        sidebar = QVBoxLayout(rail)
        sidebar.setContentsMargins(10, 20, 10, 16)
        sidebar.setSpacing(12)
        sidebar.addWidget(_label(title, 'settingsRailTitle'))
        self.steps = QListWidget()
        self.steps.setObjectName('settingsSections')
        self.steps.setAccessibleName('Firewall rule steps')
        self.steps.setIconSize(QSize(19, 19))
        self.steps.setFrameShape(QFrame.Shape.NoFrame)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.steps.setCursor(Qt.CursorShape.PointingHandCursor)
        for name, symbol, _ in self.STEPS:
            art = section_icon(symbol, self.colors.accent, selected_ink=self.colors.highlight_ink or None)
            self.steps.addItem(QListWidgetItem(art, name))
        sidebar.addWidget(self.steps, 1)
        sidebar.addWidget(_label(MANAGERS[self.report.backend], 'settingsHeading'))
        sidebar.addWidget(_label(self.report.mode))

    def _page(self):
        page = QWidget()
        page.setObjectName('settingsPage')
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)
        self.panels.append(page)
        self.body.addWidget(page)
        return layout

    @staticmethod
    def _form(layout):
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(form)
        return form

    def _traffic(self, choices):
        page = self._page()
        self.choices = tuple(choices)
        if not self.original:
            self.app_form = form = self._form(page)
            self.application = _choice([])
            self.application.setAccessibleName('Application')
            picker = QHBoxLayout()
            picker.setSpacing(8)
            picker.addWidget(self.application, 1)
            self.reload_apps = QPushButton('Read apps')
            self.reload_apps.setAutoDefault(False)
            self.reload_apps.setToolTip('Read one local Network activity snapshot. No system authorization is used.')
            self.reload_apps.setEnabled(bool(self.activity and self.activity.controller.mode != 'off'
                                             and not self.activity.controller.paused))
            self.reload_apps.clicked.connect(self._read_apps)
            picker.addWidget(self.reload_apps)
            form.addRow('Application', picker)
            self.pattern = QLineEdit()
            self.pattern.setAccessibleName('Part of application name')
            self.pattern.setMaxLength(128)
            self.pattern.setPlaceholderText('Part of a name, e.g. fox')
            self.connection = _choice([])
            self.connection.setAccessibleName('Observed connection or listening port')
            form.addRow('Name contains', self.pattern)
            form.addRow('Connection', self.connection)
            self.application.currentIndexChanged.connect(self._filter_apps)
            self.pattern.textChanged.connect(self._filter_apps)
            self.connection.currentIndexChanged.connect(self._use_connection)
            self.app_status = _label('')
            page.addWidget(self.app_status)
        self.direction = _choice([('', 'Choose direction…'), *DIRECTIONS.items()])
        self.protocol = _choice([('tcp', 'TCP'), ('udp', 'UDP'), ('any', 'Any protocol')])
        form = self._form(page)
        for name, field in (('Direction', self.direction), ('Protocol', self.protocol)):
            field.setAccessibleName(name)
            form.addRow(name, field)
        self.flow = _label('')
        page.addWidget(self.flow)
        page.addWidget(_label('The application picker finds observed endpoints. The firewall rule applies '
                              'to every app using them. Use Lists to watch names across future connections.'
                              if not self.original else 'This rule applies to all apps matching its endpoints.',
                              'reviewNote'))

    def _read_apps(self):
        if self.read_cancel.is_set():
            self.read_cancel = Event()
        controller = self.activity.controller
        if self.read_job.isActive() or controller.mode == 'off' or controller.paused:
            return
        reader, generation, boot, cancel = controller.reader, controller.generation, controller.boot, self.read_cancel
        self.reload_apps.setEnabled(False)
        self.app_status.setText('Reading local connections…')

        def ready(sample, error):
            self.reload_apps.setEnabled(True)
            if cancel.is_set():
                return
            if controller.generation != generation or controller.mode == 'off' or controller.paused:
                self.app_status.setText('Network activity changed. Resume monitoring and read apps again.')
                self.reload_apps.setEnabled(controller.mode != 'off' and not controller.paused)
                return
            if error or not sample or not sample.available:
                self.app_status.setText(error or 'No current socket information available.')
                return
            self.choices = self.socket_choices(sample)
            self._populate_apps(self.draft)
            self.app_status.setText('Updated the application list. Your selected connection stays fixed.')

        self.read_job.submit(lambda: reader(generation, boot, cancel), ready)

    @staticmethod
    def socket_choices(sample):
        if not sample:
            return ()
        return tuple(dict.fromkeys(replace(Draft.from_socket(sock), source=owner.name)
                                   for table in sample.tables for sock in table.sockets
                                   if sock.listener or sock.peer for owner in sock.owners if owner.name))

    def _populate_apps(self, selected):
        # Keep the exact originating socket selectable, including a listener,
        # a journal record or a socket that closed before the wizard opened.
        if not self.choices and self.activity:
            self.choices = self.socket_choices(self.activity.controller.previous)
        if selected:
            self.choices = tuple(dict.fromkeys((selected, *self.choices)))
        with QSignalBlocker(self.application):
            self.application.clear()
            self.application.addItem('Manual entry', '')
            for name in sorted({d.source for d in self.choices if d.source}, key=str.casefold):
                self.application.addItem(name, name)
            self.application.addItem('Custom', None)
            if selected:
                self.application.setCurrentIndex(self.application.findData(selected.source))
        self._filter_apps(selected=selected)

    def _filter_apps(self, *_, selected=None):
        name = self.application.currentData()
        custom = name is None
        self.app_form.setRowVisible(self.pattern, custom)
        self.app_form.setRowVisible(self.connection, name != '')
        query = self.pattern.text().strip().casefold() if custom else ''
        matches = [d for d in self.choices if (query and query in d.source.casefold() if custom else d.source == name)]
        with QSignalBlocker(self.connection):
            self.connection.clear()
            self.connection.addItem('Choose connection…' if matches else 'No matching connections', None)
            for item in matches:
                label = f'{item.source}  ·  {item.protocol.upper()}  ·  {item.local or "*"}:{item.local_port}'
                label += f'  ↔  {item.peer}:{item.peer_port}' if item.peer else '  ·  Listening'
                self.connection.addItem(label, item)
                self.connection.setItemData(self.connection.count()-1, '<span>' + escape(item.summary) + '</span>',
                                            Qt.ItemDataRole.ToolTipRole)
            if selected and selected in matches:
                self.connection.setCurrentIndex(matches.index(selected)+1)
            elif len(matches) == 1 and not custom:
                self.connection.setCurrentIndex(1)
        self._use_connection()

    def _use_connection(self):
        chosen = self.connection.currentData()
        if self.draft != chosen:
            self.draft = chosen
            self._seed(chosen)
        if chosen:
            status = 'Snapshot selected. Check that both ports still apply before you continue.'
        elif self.application.currentData() != '':
            count = self.connection.count()-1
            status = f'{count} matching sockets. Select one to fill both endpoints.'
        elif not self.reload_apps.isEnabled():
            status = 'Enable Network activity and resume monitoring to read apps.'
        else:
            status = 'Use Read apps for a current snapshot of visible connections and listening ports.'
        self.app_status.setText(status)
        self.connection.setToolTip('<span>' + escape(status) + '</span>')

    def _endpoints(self):
        page = self._page()
        self.family = _choice([(0, 'Automatic'), (4, 'IPv4 only'), (6, 'IPv6 only')])
        self.family.setAccessibleName('IP family')
        self._form(page).addRow('IP family', self.family)
        self.local_title, self.local, self.any_local, self.local_port, self.any_local_port = self._endpoint(page, 'Local')
        self.peer_title, self.peer, self.any_peer, self.peer_port, self.any_peer_port = self._endpoint(page, 'Remote')
        self.port_note = _label('')
        page.addWidget(self.port_note)

    def _endpoint(self, layout, label):
        box = QFrame()
        box.setObjectName('settingsCard')
        layout.addWidget(box)
        rows = QVBoxLayout(box)
        rows.setContentsMargins(13, 10, 13, 11)
        title = _label(label, 'settingsHeading')
        rows.addWidget(title)
        form = self._form(rows)
        if label == 'Remote' and not self.original:
            self.remote_form = form
            self._list_picker(rows)
        controls = []
        for name, hint in (('Address', 'IPv4, IPv6 or network prefix'), ('Port', '1–65535')):
            field = QLineEdit()
            field.setMaxLength(256 if name == 'Address' else 16)
            field.setPlaceholderText(hint)
            field.setAccessibleName(f'{label} {name.lower()}')
            any_value = Check('Any')
            any_value.setAccessibleName(f'Any {label.lower()} {name.lower()}')
            row = QHBoxLayout()
            row.setSpacing(9)
            row.addWidget(field, 1)
            row.addWidget(any_value)
            form.addRow(name, row)
            if name == 'Address':
                any_value.toggled.connect(field.setDisabled)
            else:
                any_value.toggled.connect(self._protocol)
            controls.extend((field, any_value))
        return title, *controls

    def _list_picker(self, rows):
        self.use_lists = Check('Use IP lists for the remote address')
        self.list_box = QWidget()
        layout = QVBoxLayout(self.list_box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.list_job = Request(self)
        self.list_choices = {}
        self.targets = ()
        self.selected_lists = ()
        rows.addWidget(self.use_lists)
        rows.addWidget(self.list_box)
        if self.watch:
            for key in self.watch.selected:
                if not key.endswith('ips'):
                    continue
                feed = self.watch.feeds.get(key)
                source = list_rules.AddressList(feed, key in self.watch.trusted) if feed else None
                name = (source.label if source else FEEDS[key][0] if key in FEEDS
                        else self.watch.custom[key].name)
                caption = f'{name}  ·  {len(feed.entries):,}' if source and source.usable() else name + ' · unavailable'
                check = ElidedCheck(caption)
                check.setToolTip(escape(caption))
                check.setEnabled(bool(source and source.usable()))
                check.toggled.connect(self._choose_lists)
                layout.addWidget(check)
                self.list_choices[key] = (check, source)
        self.list_status = _label('')
        layout.addWidget(self.list_status)
        layout.addWidget(_label('Enable IP lists in Preferences → Lists. Rules keep the reviewed addresses. '
                                'DNS and application lists stay local.'))
        self.use_lists.toggled.connect(self._choose_lists)
        self.list_box.hide()

    def _choose_lists(self):
        using = self.use_lists.isChecked()
        self.remote_form.setRowVisible(0, not using)
        self.list_box.setVisible(using)
        self.targets = ()
        self.selected_lists = tuple(src for check, src in self.list_choices.values() if check.isChecked() and src)
        selected = self.selected_lists
        self.problem.hide()
        if not using:
            return
        if not selected:
            self.list_status.setText('Select one or more lists.' if any(
                c.isEnabled() for c, _ in self.list_choices.values()) else 'Enable or refresh an IP list first.')
            return
        self.list_status.setText('Checking addresses…')

        def ready(targets, error):
            if selected != self.selected_lists or not self.use_lists.isChecked():
                self._choose_lists()
                return
            self.targets = targets or ()
            self.list_status.setText(error or self._target_description())

        if self.list_job.isActive():
            return
        if sum(len(s.feed.entries) for s in selected) > 256:
            self.list_job.submit(lambda: list_rules.addresses(selected), ready)
        else:
            try:
                ready(list_rules.addresses(selected), '')
            except FirewallError as exc:
                ready(None, str(exc))

    def _target_description(self):
        count = len(self.targets)
        if count == 1:
            return f'IP lists · {self.targets[0]}'
        return f'IP lists · {count} addresses or networks after combining exact ranges'

    def _using_lists(self):
        return not self.original and self.use_lists.isChecked()

    def _rule(self, parent):
        page = self._page()
        self.summary = _label('', 'reviewNote')
        page.addWidget(self.summary)
        self.form = form = self._form(page)
        self.action = _choice([('', 'Choose action…'), *ACTIONS.items()])
        self.action.setAccessibleName('Action')
        form.addRow('Action', self.action)
        self.scope = _choice([])
        self.scope.setAccessibleName('Scope')
        if self.report.backend != 'ufw':
            form.addRow('Scope', self.scope)
        self.adapter = _choice([('', 'All interfaces')])
        self.adapter.setAccessibleName('Interface')
        self.interface = QLineEdit()
        self.interface.setAccessibleName('Custom interface name')
        self.interface.setPlaceholderText('Interface name, e.g. wg0')
        self.interface.setMaxLength(64)
        if self.report.backend != 'firewalld':
            # Snapshot all adapters, including unmonitored and virtual devices.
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
            saved = self.original.spec.interface if self.original else ''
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
        page.addWidget(self.note)
        page.addWidget(_label('Review compares the exact change with the current rules. '
                              'Nothing is applied until you confirm.'))

    def _interface_changed(self):
        custom = self.adapter.currentIndex() >= 0 and self.adapter.currentData() is None
        self.form.setRowVisible(self.interface, custom)
        self.adapter.setToolTip('Use the exact Linux interface name.' if custom else
                                '<span>' + escape(self.adapter.currentText()) + '</span>')

    def _seed(self, source):
        if not self.original:
            self.use_lists.setChecked(False)
        self._manual_defaults = source is None
        self.direction.setCurrentIndex(self.direction.findData(source.direction if source else ''))
        self._direction()
        self.protocol.setCurrentIndex(self.protocol.findData(source.protocol if source else 'tcp'))
        self.family.setCurrentIndex(0)
        self.local.setText(source.local if source else '')
        self.any_local.setChecked(not self.local.text())
        self.peer.setText(source.peer if source else '')
        # A listening socket has no peer. Require a deliberate address or Any.
        self.any_peer.setChecked(bool(self.original and not self.peer.text()))
        for field, toggle, value in ((self.local_port, self.any_local_port, source and source.local_port),
                                     (self.peer_port, self.any_peer_port, source and source.peer_port)):
            field.setText(str(value) if value else '')
            toggle.setChecked(bool(source and not value))
        self._protocol()

    def _protocol(self):
        any_protocol = self.protocol.currentData() == 'any'
        for field, toggle in ((self.local_port, self.any_local_port), (self.peer_port, self.any_peer_port)):
            toggle.setEnabled(not any_protocol)
            field.setEnabled(not any_protocol and not toggle.isChecked())
        if any_protocol:
            note = 'Any protocol matches every port. Switch to TCP or UDP to use the port fields.'
        elif self.report.backend == 'firewalld':
            note = 'A firewalld rich rule supports one port condition. Choose Any for at least one port.'
        else:
            note = 'Client ports often change. Choose Any for a port that should vary across connections.'
        self.port_note.setText(note)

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
        inbound = direction == 'in'
        if direction and self._manual_defaults:
            self._manual_defaults = False
            (self.any_peer_port if inbound else self.any_local_port).setChecked(True)
        self.local_title.setText('Local  ·  ' + ('Destination' if inbound else 'Source'))
        self.peer_title.setText('Remote  ·  ' + ('Source' if inbound else 'Destination'))
        self._description()

    def _description(self):
        direction, scope = self.direction.currentData(), self.scope.currentData()
        if not direction:
            note = 'Choose the direction of the first packet. Established sockets may not show who initiated them.'
        elif not scope and self.report.backend == 'firewalld' and direction == 'out' and self.report.view < 2:
            note = 'For outbound traffic choose Policies and an existing policy from HOST in the Firewall tab.'
        elif not scope:
            note = 'Choose an existing scope that handles this direction.'
        else:
            note = ('Remote source → local destination.' if direction == 'in' else 'Local source → remote destination.')
            if self.report.backend == 'firewalld':
                note += '  Applies to the entire selected zone or policy.'
            if scope.context:
                note += '  ' + scope.context
        self.flow.setText(note)
        self.note.setText(note)

    def _check_traffic(self):
        if not self.original:
            require(self.application.currentData() == '' or self.connection.currentData(),
                    'Choose an observed connection or select Manual entry.')
        direction = self.direction.currentData()
        require(direction, 'Choose inbound or outbound.')
        require(any(s.direction == direction for s in self.report.scopes),
                'This firewall view has no scope for that direction.')
        return direction

    def _spec(self, action, interface=''):
        direction = self._check_traffic()
        proto = self.protocol.currentData()

        def address(field, toggle):
            if toggle.isChecked():
                return ''
            value = field.text().strip()
            require(value, 'Enter the ' + field.accessibleName().lower() + ' or choose Any.')
            return network(value)

        def port(field, toggle):
            if proto == 'any' or toggle.isChecked():
                return 0
            raw = field.text().strip()
            require(raw.isascii() and raw.isdigit() and len(raw) <= 5 and 1 <= int(raw) <= 65535,
                    'Enter a ' + field.accessibleName().lower() + ' from 1 to 65535 or choose Any.')
            return int(raw)

        local = address(self.local, self.any_local)
        if self._using_lists():
            require(self.targets, self.list_status.text())
            require(all(source.current(self.watch) for source in self.selected_lists),
                    'A list changed or expired. Reopen the rule to use current entries.')
            peer = self.targets[0]
            family = self.family.currentData()
            if family or local:
                expected = family or (6 if ':' in local else 4)
                require(all((6 if ':' in target else 4) == expected for target in self.targets),
                        'Some list entries are outside the selected address family. No addresses were omitted.')
        else:
            peer = address(self.peer, self.any_peer)
        local_port = port(self.local_port, self.any_local_port)
        peer_port = port(self.peer_port, self.any_peer_port)
        source, dest = (peer_port, local_port) if direction == 'in' else (local_port, peer_port)
        require(self.report.backend != 'firewalld' or not (source and dest),
                'Choose Any for one port. firewalld cannot combine both in a rich rule.')
        family = self.family.currentData()
        if family and not (peer or local):
            peer = '::/0' if family == 6 else '0.0.0.0/0'
        spec = Spec(direction, action, peer, proto, dest, interface, source_port=source, local=local).checked()
        require(not family or spec.family == family, 'Use addresses from the selected IP family.')
        return spec

    def _go(self, index):
        if not 0 <= index < len(self.STEPS):
            return
        failure_step = self.step
        try:
            if index > self.step:
                self._check_traffic()
                if index == 2:
                    failure_step = 1
                    spec = self._spec('allow')
                    via = f'  ·  {self.draft.source}' if self.draft else ''
                    remote = self._target_description() if self._using_lists() else spec.peer or 'Any'
                    self.summary.setText(
                        f'{DIRECTIONS[spec.direction]}  ·  {spec.protocol.upper()}{via}\n'
                        f'Local    {spec.local or "Any"}  ·  port {spec.local_port or "Any"}\n'
                        f'Remote    {remote}  ·  port {spec.peer_port or "Any"}')
            self._show_step(index)
        except FirewallError as exc:
            self._show_step(failure_step)
            self._error(str(exc))

    def _show_step(self, index):
        self.step = index
        with QSignalBlocker(self.steps):
            self.steps.setCurrentRow(index)
        name, _, intro = self.STEPS[index]
        self.heading.setText(name)
        self.intro.setText(intro)
        for i, page in enumerate(self.panels):
            page.setVisible(i == index)
        self.problem.hide()
        self.back.setVisible(index > 0)
        self.next.setText('Review…' if index == 2 else 'Next')
        self.scroll.verticalScrollBar().setValue(0)
        if index == 0:
            (self.protocol if self.original else self.application).setFocus()
        elif index == 2:
            self.action.setFocus()

    def _error(self, message):
        self.problem.setText(message)
        self.problem.show()

    def prepare(self):
        self.proposal = self.batch = None
        try:
            require(self.adapter.currentIndex() >= 0, 'Choose an interface or All interfaces.')
            interface = self.adapter.currentData()
            if interface is None:
                interface = self.interface.text().strip()
                require(interface, 'Enter a custom interface name or choose All interfaces.')
            spec = self._spec(self.action.currentData(), interface)
            scope = self.scope.currentData()
            require(scope, 'Choose an existing scope.')
            if self._using_lists():
                self.batch = list_rules.prepare(self.report, scope, spec, self.selected_lists, self.targets)
                self.proposal = self.batch.proposals[0]
            else:
                self.proposal = plan(self.report, Change('Edit' if self.original else 'Add', scope, spec, self.original))
        except FirewallError as exc:
            self._error(str(exc))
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

    def __init__(self, parent, proposal, host, *, undo=False, restore=None, editor=None):
        self.go_back = False
        self.proposal = proposal
        self.warnings = risks(proposal, host)
        report, change = proposal.before, proposal.change
        op = {'Policy': 'Change policy', 'Logging': 'Change logging'}.get(change.operation, change.operation + ' rule')
        scope = 'All interfaces' if change.operation == 'Logging' else change.scope.title
        title = 'Review undo  ·  ' if undo else 'Review changes  ·  ' if editor else 'Review  ·  '
        rows = comparison(proposal)
        batch = getattr(editor, 'batch', None)
        if batch:
            op = 'Add IP list rules'
            rows = batch.rows()
            self.warnings = batch.warnings(host)
        if restore:
            entry, plans = restore
            title, op = 'Review restore  ·  ', f'{len(plans)} pending'
            scope = entry.title
            rows = tuple(_restore_row(i, p) for i, p in enumerate(plans, 1))
            warnings = [warning for p in plans for warning in risks(p, host)]
            self.warnings = ('Restore runs in the order shown. If it stops, earlier changes can remain in effect.',
                             *dict.fromkeys(warnings))
        super().__init__(parent, title + op, f'{MANAGERS[report.backend]}  ·  {scope}  ·  {report.mode}',
                         'Apply restore' if restore else 'Apply change', (725, 740 if batch else 660 if self.warnings else 484))
        self.cancel.setText('Cancel')
        if editor:
            self.back = QPushButton('Back')
            self.back.setAutoDefault(False)
            self.back.clicked.connect(self._back)
            self.buttons.insertWidget(self.buttons.indexOf(self.next), self.back)
            if batch:
                self.body.addWidget(_label(f'{len(batch.proposals)} new · {len(batch.existing)} already present. '
                                            'Applies to all applications. Review every address below.', 'reviewNote'))
            elif isinstance(editor, RuleEditor):
                origin = f'Based on a snapshot of {editor.draft.source}. ' if editor.draft else ''
                self.body.addWidget(_label(origin + 'This rule affects every application matching these endpoints.',
                                           'reviewNote'))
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
        # List and restore comparisons can run to dozens of rows. Put the
        # risk notice in view before the user reaches the address list.
        long_review = bool(batch or restore)
        if not long_review:
            self.comparison(header, rows, removing=change.operation == 'Delete')
        if self.warnings:
            self.body.addWidget(_label('Check the impact before applying', 'settingsStatus'))
            warnings = _label('\n'.join('•  ' + x for x in self.warnings))
            warnings.setStyleSheet(f'QLabel {{ background: {tint(p.panel, p.warn, .09)}; color: {p.fg}; '
                                   f'border-left: 3px solid {p.warn}; padding: 9px; }}')
            self.body.addWidget(warnings)
        if long_review:
            self.comparison(header, rows)
        if not restore:
            steps = (f'Add and verify {len(batch.proposals)} list rules' if batch else
                     '  →  '.join(s.label for s in proposal.steps))
            self.body.addWidget(_label(steps, 'settingsCaption'))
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

    def _back(self):
        self.go_back = True
        self.reject()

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
