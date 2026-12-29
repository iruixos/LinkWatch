"""LinkWatch preferences. All pages edit one draft until the user saves."""
from __future__ import annotations

from dataclasses import replace
from html import escape
import os

from PySide6.QtCore import QSize, Qt, QUrl, Signal, qVersion
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QStackedWidget, QVBoxLayout, QWidget)

from .appearance import ACCENTS, UI_STYLES, appearance, developer_highlights, preferences_style
from .brandcredit import WebsiteButton
from .core import APP, VERSION, Settings, snapshot, valid_iface
from .discovery import adapter_identity, bind_adapter, inventory_signature, needs_review
from .firewall import ADMIN_MINUTES, MANAGERS, NOTICE
from .firewall_access import inspect as inspect_firewall
from .jobs import Request
from .list_editor import ListEditor, ListPurpose
from .list_sources import FEEDS, MAX_LISTS
from .header_art import brand_icon
from .preference_widgets import (AdapterCheck, Check, Choice, ElidedCheck, HighlightDialog,
                                 NumberField, ThemePicker, preference_card as _card, section_icon)
from .updates import UpdatesPage
from .startup import autostart_enabled
from .traffic import HELPER


def _text(value, style='settingsNote'):
    label = QLabel(value)
    label.setObjectName(style)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _button(title, name):
    button = WebsiteButton(title) if name == 'website' else QPushButton(title)
    button.setObjectName(name)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _check(box, title, enabled, note=''):
    control = Check(title)
    control.setChecked(enabled)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    box.addWidget(control)
    if note:
        control.setAccessibleDescription(note)
        box.addWidget(_text(note))
    return control


def _row(box, title, control):
    form = QFormLayout()
    form.setContentsMargins(0, 0, 0, 0)
    form.setSpacing(9)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    caption = _text(title, 'settingsCaption')
    caption.setWordWrap(False)
    caption.setBuddy(control)
    control.setAccessibleName(title)
    if isinstance(control, QComboBox):
        control.setCursor(Qt.CursorShape.PointingHandCursor)
    if isinstance(control, (QComboBox, QSpinBox)):
        control.setMinimumWidth(194)
        control.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    form.addRow(caption, control)
    if isinstance(control, (QComboBox, QSpinBox)):
        form.setAlignment(control, Qt.AlignmentFlag.AlignRight)
    box.addLayout(form)
    return form


def _interval(box, title, minimum, maximum, value, description):
    field = NumberField()
    field.setRange(minimum, maximum)
    field.setSuffix(' s')
    field.setValue(value)
    field.setAccessibleDescription(description)
    _row(box, title, field)
    box.addWidget(_text(description))
    return field


class SettingsDialog(QDialog):
    theme_preview = Signal(str, str)
    display_preview = Signal(str, str, str, bool)

    def __init__(self, settings: Settings, parent, adapters, current_snapshot, *, updates=None):
        super().__init__(parent)
        self.draft = settings
        self.adapters = adapters
        self.current_snapshot = current_snapshot
        self.setWindowTitle('LinkWatch preferences')
        self.setObjectName('settingsDialog')
        self.setMinimumSize(560, 350)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)
        self._sidebar(body)
        self.pages = QStackedWidget()
        self.pages.setObjectName('settingsPages')
        body.addWidget(self.pages, 1)
        self._appearance_page()
        self._adapter_page()
        self._monitoring_page()
        self._events_page()
        self._startup_page()
        self._firewall_page()
        self._lists_page()
        self.updates_index = self.pages.count()
        self.updates = updates or UpdatesPage(None)
        updates_page = self._page('Updates', '')
        updates_page.parentWidget().setProperty('updatesPage', True)
        updates_page.addWidget(self.updates)
        self.updates.attach(self, settings)
        self._about_page()
        for i in range(self.pages.count()):
            self.pages.widget(i).widget().layout().addStretch()
        self._footer(outer)
        self.sections.currentRowChanged.connect(self._change_page)
        self.sections.setCurrentRow(self.adapter_index if self.review else 0)
        self.sections.setFocus()
        self.iface.currentIndexChanged.connect(self.change_adapter)
        self.auto_speed.toggled.connect(self.change_speed_mode)
        self.update_speed_note()
        self.theme.currentTextChanged.connect(self._preview)
        self.accent.currentTextChanged.connect(self._preview)
        self.ui_style.currentTextChanged.connect(self._preview)
        self.traffic_view.currentIndexChanged.connect(self.preview_display)
        self.density.currentTextChanged.connect(self.preview_display)
        self.reduce_motion.toggled.connect(self.preview_display)
        self._preview()

        # Compare normalized controls, so newly discovered hardware and old
        # files with missing defaults do not count as unsaved user edits.
        self.original = self.snapshot_edits()
        room = self.screen().availableGeometry().size() - QSize(24, 48)
        if parent is not None:
            room = room.boundedTo(parent.size() - QSize(32, 48))
        self.resize(QSize(828, 650).boundedTo(room))

    def _change_page(self, index):
        self.pages.setCurrentIndex(index)
        self.save_button.setDefault(index != self.updates_index)
        if index == self.updates_index:
            self.updates.viewed()
        else:
            self.updates.leave_picker()

    def show_updates(self):
        self.sections.setCurrentRow(self.updates_index)
        self.updates.viewed()

    def snapshot_edits(self):
        draft = self.draft
        try:
            return self.settings()
        except ValueError:
            # An unfinished or invalid field must still prompt before restart.
            return None
        finally:
            self.draft = draft

    def has_edits(self):
        return (self.clear_requested or self.updates.shared_edits() or self.login_change() is not None or self.original is None
                or self.snapshot_edits() != self.original)

    def only_update_edits(self):
        if self.clear_requested or self.login_change() is not None or self.original is None:
            return False
        updated = replace(self.original, **self.updates.local_choices())
        return (updated != self.original or self.pages.currentIndex() == self.updates_index) and (
            self.snapshot_edits() == updated)

    def showEvent(self, event):
        super().showEvent(event)
        # QDialogButtonBox can make Save the default again when first shown.
        self.save_button.setDefault(self.pages.currentIndex() != self.updates_index)

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and self.pages.currentIndex() == self.updates_index):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.updates.browsing:
            self.updates.leave_picker()
            return
        super().keyPressEvent(event)

    def reject(self):
        if self.updates.state != 'installing' or self.updates.owner.allow_close:
            super().reject()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 670
        self.theme.set_columns(2 if compact else 3 if self.width() < 770 else 4)
        for i in range(self.pages.count()):
            self.pages.widget(i).widget().layout().setContentsMargins(
                13 if compact else 24, 20, 13 if compact else 24, 20)

    def _sidebar(self, body):
        rail = QFrame()
        rail.setObjectName('settingsRail')
        rail.setFixedWidth(196)
        body.addWidget(rail)
        sidebar = QVBoxLayout(rail)
        sidebar.setContentsMargins(12, 20, 12, 14)
        sidebar.setSpacing(13)
        header = QHBoxLayout()
        header.setSpacing(8)
        header.setContentsMargins(8, 0, 0, 0)
        self.mark = QLabel()
        self.mark.setFixedSize(28, 28)
        header.addWidget(self.mark)
        self.heading = _text('Preferences', 'settingsRailTitle')
        self.heading.setWordWrap(False)
        header.addWidget(self.heading, 1)
        sidebar.addLayout(header)
        self.sections = QListWidget()
        self.sections.setObjectName('settingsSections')
        self.sections.setAccessibleName('Preferences sections')
        self.sections.setIconSize(QSize(19, 19))
        self.sections.setFrameShape(QFrame.Shape.NoFrame)
        self.sections.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sections.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.sections.setCursor(Qt.CursorShape.PointingHandCursor)
        sidebar.addWidget(self.sections, 1)
        sidebar.addWidget(_text(f'LinkWatch  {VERSION}'), 0, Qt.AlignmentFlag.AlignHCenter)

    def _page(self, title, intro):
        self.sections.addItem(QListWidgetItem(title))
        scroll = QScrollArea()
        scroll.setObjectName('settingsScroll')
        scroll.setAccessibleName(title)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        content = QWidget()
        content.setObjectName('settingsPage')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(13)
        layout.addWidget(_text(title, 'settingsTitle'))
        if intro:
            layout.addWidget(_text(intro, 'settingsIntro'))
        scroll.setWidget(content)
        self.pages.addWidget(scroll)
        return layout

    def _appearance_page(self):
        page = self._page('Appearance', 'Preview a layout and theme. Cancel restores both.')
        page.setSpacing(11)
        self.ui_style = Choice()
        self.ui_style.setObjectName('uiStyle')
        self.ui_style.setAccessibleName('UI Style')
        self.ui_style.addItems(UI_STYLES)
        self.ui_style.setCurrentText(self.draft.ui_style)
        self.ui_style.setToolTip('Trace has a compact dashboard and mirrored traffic bars. '
                                 'Legacy keeps the banner, metric cards and line graph.')
        _row(page, 'UI Style', self.ui_style)
        self.theme = ThemePicker(page, self.draft.theme)
        accent_box = _card(page)
        self.accent_panel = accent_box.parentWidget()
        self.accent = Choice()
        for name, (ink, _) in ACCENTS.items():
            swatch = QPixmap(32, 32)
            swatch.fill(Qt.GlobalColor.transparent)
            painter = QPainter(swatch)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ink))
            painter.drawEllipse(3, 3, 26, 26)
            painter.end()
            self.accent.addItem(QIcon(swatch), name)
        self.accent.setCurrentText(self.draft.accent)
        self.form = _row(accent_box, 'Accent', self.accent)
        accent_box.addWidget(_text('Choose the highlight colour for iruixos Dark.'))
        developer = _card(page)
        self.highlight_panel = developer.parentWidget()
        self.highlight = _button('', 'chooseHighlight')
        self.highlight.clicked.connect(self.choose_highlight)
        _row(developer, 'Highlight colour', self.highlight)
        self.highlights = {style: self.draft.highlight_for(style) for style in UI_STYLES}
        self.highlight_note = _text('')
        developer.addWidget(self.highlight_note)
        traffic = _card(page)
        self.graph_views = {'Trace': self.draft.trace_traffic_view, 'Legacy': self.draft.traffic_view}
        self.graph_style = self.draft.ui_style
        self.traffic_view = Choice()
        self.traffic_view.addItem('Overlay (combined graph)', 'overlay')
        self.traffic_view.addItem('Separate tabs', 'tabs')
        self.traffic_view.setCurrentIndex(self.traffic_view.findData(self.graph_views[self.graph_style]))
        self.traffic_view.setToolTip('Local covers the adapter’s subnets and private or local-scope peers. '
                                     'Internet covers other IP peers visible on this adapter.')
        _row(traffic, 'Live traffic view', self.traffic_view)
        self.graph_note = _text('')
        traffic.addWidget(self.graph_note)
        self.density = Choice()
        self.density.addItems(('Standard', 'Compact'))
        self.density.setCurrentText(self.draft.table_density)
        _row(traffic, 'Table density', self.density)
        self.reduce_motion = _check(traffic, 'Reduce motion', self.draft.reduce_motion,
                                    'Use still controls for review and update indicators.')

    def preview_display(self, *_):
        self.website.setProperty('reduceMotion', self.reduce_motion.isChecked())
        self.website.update_lid()
        self.graph_views[self.graph_style] = self.traffic_view.currentData()
        self.display_preview.emit(self.graph_views['Trace'], self.graph_views['Legacy'],
                                  self.density.currentText(), self.reduce_motion.isChecked())

    @property
    def developer_highlight(self):
        return self.highlights[self.ui_style.currentText()]

    def choose_highlight(self):
        original = self.developer_highlight
        dialog = HighlightDialog(self, original, self.ui_style.currentText())
        dialog.preview.connect(self._preview_highlight)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.apply.isEnabled():
                self._preview_highlight(original)
        finally:
            dialog.deleteLater()

    def _preview_highlight(self, rgb):
        if rgb != self.developer_highlight:
            self.highlights[self.ui_style.currentText()] = rgb
            self._preview()

    def _preview(self):
        theme = self.theme.currentText()
        trace = self.ui_style.currentText() == 'Trace'
        self.graph_views[self.graph_style] = self.traffic_view.currentData()
        self.graph_style = self.ui_style.currentText()
        self.traffic_view.setItemText(1, 'Mirrored bars' if trace else 'Separate tabs')
        self.traffic_view.setCurrentIndex(self.traffic_view.findData(self.graph_views[self.graph_style]))
        self.graph_note.setText('Trace shows receive above zero and send below. Overlay compares all three scopes.'
                                if trace else 'Legacy can combine traffic or show each scope in its own tab.')
        self.theme.set_trace(trace)
        developer = theme == 'The Developer'
        accent = self.developer_highlight if developer else self.accent.currentText()
        dark = theme == 'Dark'
        self.accent_panel.setVisible(dark)
        self.accent.setEnabled(dark)
        self.highlight_panel.setVisible(developer)
        if developer:
            presets = developer_highlights(self.ui_style.currentText())
            name = next((name for name, rgb in presets.items() if rgb == accent),
                        accent.upper() if trace else 'Saved colour')
            swatch = QPixmap(32, 32)
            swatch.fill(QColor(accent))
            self.highlight.setIcon(QIcon(swatch))
            self.highlight.setText(name + '…')
            self.highlight.setAccessibleName(f'Highlight colour · {name}')
            self.highlight.setToolTip(f'Change highlight colour · {accent.upper() if trace else name}')
            self.highlight_note.setText('Choose a preset or enter a custom hex colour for Trace.'
                                        if trace else 'Choose a highlight preset for Legacy.')
        colors = appearance(theme, accent, self.ui_style.currentText())
        # Keep the selected section legible even with a bright accent.
        selection = QColor(colors.panel)
        highlight = QColor(colors.selected)
        selection.setRgb(*(round(base * .77 + ink * .23)
                           for base, ink in zip(selection.getRgb()[:3], highlight.getRgb()[:3])))
        self.setProperty('outlined', developer)
        self.setProperty('checkInk', colors.good if dark else '')
        self.theme.set_appearance(colors, colors.selected if developer else selection.name(), self.accent.currentText(), self.developer_highlight)
        icon = brand_icon(colors)
        self.mark.setPixmap(icon.pixmap(QSize(28, 28), self.devicePixelRatioF()))
        self.setWindowIcon(icon)
        for check in (self.updates.automatic_updates, self.updates.include_prereleases, self.updates.hold):
            check.setProperty('checkInk', '#ffffff' if theme == 'Aero' else '')
        for mark in (self.updates.icon, self.updates.picker.icon):
            mark.setPixmap(icon.pixmap(mark.size(), self.devicePixelRatioF()))
        self.website.set_appearance(colors)
        for index in range(self.sections.count()):
            item = self.sections.item(index)
            item.setIcon(section_icon(item.text(), colors.accent, selected_ink=colors.highlight_ink or None))
        self.setStyleSheet(preferences_style(theme, colors, colors.card if developer else selection.name()))
        self.theme_preview.emit(theme, accent)
        self.preview_display()

    def _adapter_page(self):
        settings = self.draft
        self.adapter_index = self.pages.count()
        self.review = bool(settings.adapter_id or self.adapters) and needs_review(settings, self.adapters)
        page = self._page('Adapter', '' if self.review else 'Tick the adapters to monitor together. Switch views on the dashboard.')
        self.review_note = _text('Check the interface and minimum speed, then save to confirm.', 'reviewNote')
        self.review_note.setVisible(self.review)
        page.addWidget(self.review_note)

        group = _card(page)
        self.group_title = _text('', 'settingsCaption')
        group.addWidget(self.group_title)
        self.checks = {}
        choices = tuple(dict.fromkeys([*settings.interfaces, *self.adapters]))
        tunnels = getattr(self.parent(), 'tunnels', {})
        for name in choices:
            item = self.adapters.get(name)
            tunnel = tunnels.get(name)
            if not item:
                description = 'Not present · wait for this adapter'
            else:
                description = settings.aliases.get(item.identity) or (tunnel.title if tunnel else item.friendly)
            check = self.checks[name] = AdapterCheck(name, description)
            check.setChecked(name in settings.interfaces)
            check.setToolTip(escape(check.caption))
            check.toggled.connect(self._selection_changed)
            group.addWidget(check)
        self.auto_select = _check(group, 'Select by traffic at launch', settings.auto_select)
        self.auto_select.setToolTip('With one adapter, let LinkWatch choose the busiest connected hardware at startup.')
        self.auto_select.setAccessibleDescription(self.auto_select.toolTip())
        self.group_note = _text('')
        group.addWidget(self.group_note)
        device = _card(page)
        self.iface = Choice()
        self.iface.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.iface.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.iface.setAccessibleName('Dashboard adapter')
        self.iface.setCursor(Qt.CursorShape.PointingHandCursor)
        for name in choices:
            item = self.adapters.get(name)
            title = item.display(settings.aliases) if item else f'{name} (not present)'
            if item and name in tunnels and item.identity not in settings.aliases:
                title = f'{name} ({tunnels[name].title})'
            self.iface.addItem(title, name)
            self.iface.setItemData(self.iface.count() - 1, escape(title), Qt.ItemDataRole.ToolTipRole)
        self.iface.setCurrentIndex(self.iface.findData(settings.interface))
        self.iface.setToolTip(escape(self.iface.currentText()))
        caption = _text('Dashboard adapter', 'settingsCaption')
        caption.setBuddy(self.iface)
        device.addWidget(caption)
        device.addWidget(self.iface)
        self.alias = QLineEdit(settings.aliases.get(settings.adapter_id, ''))
        self.alias.setMaxLength(100)
        self.alias.setPlaceholderText('Optional name for this adapter')
        _row(device, 'Friendly name', self.alias)
        self.tunnel_mode = Choice()
        for title, value in [('Detect automatically', ''), ('Treat as VPN', 'vpn'), ('Not a VPN', 'ignore')]:
            self.tunnel_mode.addItem(title, value)
        self.tunnel_form = _row(device, 'VPN detection', self.tunnel_mode)
        self._load_tunnel_mode()
        self._selection_changed(initial=True)

        threshold = _card(page)
        self.speed = NumberField()
        self.speed.setRange(0, 1_000_000)
        self.speed.setSpecialValueText('Not set / disabled')
        self.speed.setSuffix(' Mbps')
        self.speed.setValue(settings.expected_speed)
        self.speed.setEnabled(not settings.auto_speed)
        _row(threshold, 'Expected minimum speed', self.speed)
        self.auto_speed = _check(threshold, 'Learn speed automatically', settings.auto_speed)
        self.speed_note = _text('')
        threshold.addWidget(self.speed_note)
        self.use_speed = _button('Use current link speed', 'useCurrentSpeed')
        self.use_speed.clicked.connect(self.reset_speed)
        threshold.addWidget(self.use_speed, 0, Qt.AlignmentFlag.AlignLeft)

    def _selection_changed(self, *_args, initial=False):
        selected = [name for name, check in self.checks.items() if check.isChecked()]
        self.group_title.setText(f'Adapters to monitor   ·   {len(selected)} selected')
        if not initial:
            self.auto_select.setChecked(False)
        self.auto_select.setEnabled(len(selected) == 1)
        self.group_note.setText(
            'Choose at least one adapter.' if not selected else
            'All checked adapters stay active. Choose one below to edit its name and settings.' if len(selected) > 1 else
            'Turn this off to keep the same adapter at every launch.')
        for i in range(self.iface.count()):
            enabled = self.iface.itemData(i) in selected
            self.iface.model().item(i).setEnabled(enabled)
            self.iface.view().setRowHidden(i, not enabled)
        self.iface.setEnabled(bool(selected))
        if selected and self.iface.currentData() not in selected:
            self.iface.setCurrentIndex(self.iface.findData(selected[0]))

    def _load_tunnel_mode(self):
        item = self.adapters.get(self.draft.interface)
        enabled = not item or not item.physical
        self.tunnel_form.labelForField(self.tunnel_mode).setVisible(enabled)
        self.tunnel_mode.setVisible(enabled)
        mode = self.draft.tunnel_modes.get(self.draft.adapter_id, '')
        self.tunnel_mode.setCurrentIndex(self.tunnel_mode.findData(mode))

    def _monitoring_page(self):
        self.monitoring_index = self.pages.count()
        page = self._page('Monitoring', 'Choose what LinkWatch measures and which totals to keep.')
        self.interval = _interval(_card(page), 'Sampling interval', 1, 60, self.draft.interval,
                                  'Update the traffic graph and check link state and error counters every 1 to 60 seconds.')
        self.hw_interval = _interval(_card(page), 'Hardware polling interval', 10, 300, self.draft.hardware_interval,
                                     'Refresh driver and hardware diagnostics every 10 to 300 seconds.')
        page.addWidget(_text('LinkWatch follows kernel events continuously, even between samples.'))
        activity = _card(page)
        activity.addWidget(_text('Network activity', 'settingsCaption'))
        self.activity_mode = Choice()
        for label, key in (('Off', 'off'), ('Live views only', 'visible'), ('Include background', 'background')):
            self.activity_mode.addItem(label, key)
        self.activity_mode.setCurrentIndex(self.activity_mode.findData(self.draft.activity_mode))
        _row(activity, 'Socket monitoring', self.activity_mode)
        activity.addWidget(_text('Live views only checks sockets while Connections, Listening ports or '
                                 'Applications is visible. Include background keeps checking in the tray.'))
        self.activity_interval = _interval(activity, 'Socket interval', 1, 30, self.draft.activity_interval,
                                           'Check every 1 to 30 seconds. Short connections can be missed.')
        usage = _card(page)
        usage.addWidget(_text('Usage', 'settingsCaption'))
        self.save_adapter_usage = _check(usage, 'Save adapter totals', self.draft.save_adapter_usage,
                                         'Keep separate totals for every checked adapter, even with socket monitoring off.')
        self.save_app_usage = _check(usage, 'Save application totals', self.draft.save_app_usage,
                                     'Keep short executable names and observed TCP totals by hour and day. '
                                     'No addresses or paths are saved. Socket monitoring is set separately.')
        usage.addWidget(_text('Unsaved totals last for this session. Saving keeps hourly and daily totals for up to 90 days on this '
                              'computer. Turning saving off hides previous totals. Clear usage removes them.'))
        self.clear_requested = False
        self.clear_usage = _button('Clear usage…', 'clearUsage')
        self.clear_usage.clicked.connect(self._confirm_clear)
        usage.addWidget(self.clear_usage, 0, Qt.AlignmentFlag.AlignLeft)

    def _confirm_clear(self):
        if not self.clear_requested and QMessageBox.question(
                self, 'Clear usage?', 'Clear saved and session usage for all adapters and applications '
                'when you save preferences? Events and outage history will stay intact.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.clear_requested = not self.clear_requested
        self.clear_usage.setText('Undo clear on Save' if self.clear_requested else 'Clear usage…')

    def _events_page(self):
        self.events_index = self.pages.count()
        page = self._page('Events', 'Choose which events to log and when to show desktop notifications.')
        alerts = _card(page)
        self.notify = _check(alerts, 'Desktop notifications', self.draft.notifications,
                             'Notify me when LinkWatch detects a problem or the link recovers.')
        self.vpn_notify = _check(alerts, 'VPN alerts', self.draft.vpn_notifications,
                                 'Notify me when a monitored VPN is interrupted or recovers. Idle peers alone never trigger alerts.')
        self.vpn_notify.setEnabled(self.notify.isChecked())
        self.notify.toggled.connect(self.vpn_notify.setEnabled)
        self.drops = _check(alerts, 'Log RX/TX drops', self.draft.log_drops,
                            'Record increases in dropped packet counters. Busy adapters can generate many events.')
        self.log_wifi = _check(alerts, 'Log Wi-Fi access point details', self.draft.log_wifi,
                               'Store SSID, BSSID and signal for monitored Wi-Fi connections and actions. '
                               'These details can appear in exports. Turning this off preserves earlier records '
                               'and original kernel messages.')
        filters = _card(page)
        self.firewall = _check(filters, 'Hide routine UFW messages', self.draft.exclude_firewall,
                               'Also hide these firewall messages in existing history.')
        self.exclusions = QPlainTextEdit()
        self.exclusions.setAccessibleName('Additional kernel INFO exclusions')
        self.exclusions.setPlaceholderText('One phrase per line')
        self.exclusions.setPlainText('\n'.join(self.draft.journal_exclusions))
        self.exclusions.setFixedHeight(84)
        self.exclusions.setTabChangesFocus(True)
        caption = _text(self.exclusions.accessibleName(), 'settingsCaption')
        caption.setBuddy(self.exclusions)
        filters.addWidget(caption)
        filters.addWidget(self.exclusions)
        filters.addWidget(_text('Matching ignores case. Link and driver faults always remain visible.'))

    def _startup_page(self):
        page = self._page('Startup', 'Choose when LinkWatch starts and where the dashboard opens.')
        login = _card(page)
        self.autostart = _check(login, 'Start LinkWatch when I log in', False)
        try:
            self.login_enabled = autostart_enabled()
            self.autostart.setChecked(self.login_enabled)
            login.addWidget(_text('Start monitoring automatically when you sign in to this desktop account.'))
        except OSError as exc:
            self.login_enabled = None
            self.autostart.setEnabled(False)
            self.autostart.setToolTip(escape(str(exc)))
            login.addWidget(_text('The desktop login setting is unavailable. Saving will leave it unchanged.'))
        window = _card(page)
        self.startup_mode = Choice()
        self.startup_mode.addItem('Open the main window', 'window')
        self.startup_mode.addItem('Minimise to the system tray', 'tray')
        self.startup_mode.addItem('Minimise only at login', 'login-tray')
        self.startup_mode.setCurrentIndex(self.startup_mode.findData(self.draft.startup_mode))
        _row(window, 'Main window on startup', self.startup_mode)
        window.addWidget(_text('Applies on the next launch. If the desktop has no system tray, the main window opens.'))

    def _firewall_page(self):
        self.firewall_index = self.pages.count()
        page = self._page('Firewall', 'LinkWatch never starts or stops the system firewall. '
                          'Use your system tools to turn it on or off.')
        system = _card(page)
        self.manager = Choice()
        for key, title in MANAGERS.items():
            self.manager.addItem(title, key)
        self.manager.setCurrentIndex(self.manager.findData(self.draft.firewall_backend))
        _row(system, 'System firewall', self.manager)
        self.manager_state = _text('Checking status…', 'settingsCaption')
        system.addWidget(self.manager_state)
        self.verify = _button('Verify status…', 'verifyFirewall')
        self.verify.setToolTip('Read current system status with administrator authorization. No changes.')
        system.addWidget(self.verify)
        system.addWidget(_text('Verify reads status only. It uses an open Admin session for this manager '
                               'or asks for a separate, one-time read.'))
        self.firewall_request = Request(self)
        self.verify.clicked.connect(lambda: self._check_firewall(True))
        self.manager.currentIndexChanged.connect(lambda: self._check_firewall())
        self.sections.currentRowChanged.connect(lambda *_: self._check_firewall())

        module = _card(page)
        self.module = _check(module, 'Show Firewall in LinkWatch', self.draft.firewall_enabled,
                             'The optional Firewall tab can change system rules and policies after Admin '
                             'authorization and Review. Changes can cut off remote access, expose services '
                             'or interrupt transfers. Keep a backup and a way to recover locally.')
        module.addWidget(_text(NOTICE))
        self.acknowledge = _check(module, 'I understand the risks', self.draft.firewall_enabled)
        self.admin_time = Choice()
        for minutes in ADMIN_MINUTES:
            self.admin_time.addItem('1 minute' if minutes == 1 else f'{minutes} minutes', minutes)
        self.admin_time.setCurrentIndex(self.admin_time.findData(self.draft.firewall_admin_minutes))
        _row(module, 'Lock Admin after', self.admin_time)
        module.addWidget(_text('The timer starts after approval and continues across tabs. Use Lock in the '
                               'header to end access. Hiding or minimising the window, compact mode, Wi-Fi '
                               'changes and saving a new duration also end the session.'))
        self.retention = Choice()
        for days, label in ((0, 'Session only'), (1, '1 day'), (7, '7 days'), (30, '30 days'), (90, '90 days')):
            self.retention.addItem(label, days)
        self.retention.setCurrentIndex(self.retention.findData(self.draft.firewall_snapshot_days))
        _row(module, 'Keep snapshots', self.retention)
        module.addWidget(_text('Before a change, LinkWatch saves this firewall view, including rules and addresses, '
                               'in your private profile. It keeps up to 32 snapshots or 32 MiB. Shortening retention '
                               'removes older files on Save. Session only removes all saved snapshots and keeps '
                               'new ones in memory.'))
        alerts = _card(page)
        alerts.addWidget(_text('Threat alerts', 'settingsHeading'))
        alerts.addWidget(_text('Manage the lists shared with Network activity. You can keep checking live sockets '
                               'when Firewall is hidden.'))
        self.manage_lists = _button('Lists…', 'listAction')
        self.manage_lists.clicked.connect(lambda: self.sections.setCurrentRow(self.lists_index))
        alerts.addWidget(self.manage_lists, 0, Qt.AlignmentFlag.AlignLeft)
        self.module.toggled.connect(self._module_changed)

    def _lists_page(self):
        self.lists_index = self.pages.count()
        page = self._page('Lists', 'Watch warns about matches. Trusted highlights them in green. A Watch match '
                          'still warns if both apply. Neither changes firewall rules.')
        self.list_watch = getattr(getattr(self.parent(), 'firewall_page', None), 'watch', None)
        self.list_rows = {}
        self.list_purpose = {}
        self.custom_lists = list(self.draft.custom_lists)
        tools = QHBoxLayout()
        self.list_count = _text('', 'settingsCaption')
        self.add_list = _button('Add list…', 'listAction')
        self.add_list.clicked.connect(lambda: self._edit_list())
        self.refresh_all = _button('Refresh all', 'listAction')
        self.refresh_all.clicked.connect(lambda: self._refresh_lists())
        tools.addWidget(self.list_count, 1)
        tools.addWidget(self.refresh_all)
        tools.addWidget(self.add_list)
        page.addLayout(tools)
        self.list_note = _text('')
        page.addWidget(self.list_note)
        self.custom_box = _card(page)
        builtins = _card(page)
        builtins.addWidget(_text('Built-in lists', 'settingsHeading'))
        self.feed_ips = self._list_row(builtins, 'ips')
        self.hagezi_ips = self._list_row(builtins, 'hagezi_ips')
        self.feed_domains = self._list_row(builtins, 'domains')
        self.hagezi_domains = self._list_row(builtins, 'hagezi_domains')
        self.feed_options = (self.feed_ips, self.hagezi_ips, self.feed_domains, self.hagezi_domains)
        options = _card(page)
        self.include_blocked = _check(options, 'Include blocked traffic', self.draft.threat_blocked,
                                      'With Firewall enabled, include likely rule matches and new readable '
                                      'firewall block messages. Visibility depends on logging.')
        options.addWidget(_text('Enabled online lists refresh daily. Checks run locally and follow the Network '
                                'activity setting in Monitoring. DNS matches use available cache entries and '
                                'manual lookups. Shared addresses can give false matches. Protected DNS data is '
                                'available only during an Admin session.'))
        self._custom_rows()
        self.activity_mode.currentIndexChanged.connect(self._list_status)
        if self.list_watch:
            self.list_watch.changed.connect(self._list_status)

    def _list_row(self, box, key, item=None):
        name = item.name if item else FEEDS[key][0]
        enabled = item.enabled if item else getattr(self.draft, 'threat_' + key)
        panel = QWidget()
        line = QVBoxLayout(panel)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(2)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        toggle = ElidedCheck(name)
        toggle.setChecked(enabled)
        toggle.setToolTip(escape(name))
        actions.addWidget(toggle, 1)
        if item:
            edit = _button('Edit…', 'listAction')
            edit.setAccessibleName('Edit or delete ' + name)
            edit.setToolTip('Edit or delete this list')
            edit.clicked.connect(lambda: self._edit_list(item))
            actions.addWidget(edit)
        refresh = _button('Refresh', 'listAction')
        refresh.setAccessibleName('Refresh ' + name)
        refresh.clicked.connect(lambda: self._refresh_lists(key))
        actions.addWidget(refresh)
        line.addLayout(actions)
        status = _text('')
        details = QHBoxLayout()
        details.setContentsMargins(0, 0, 0, 0)
        details.addWidget(status, 1)
        purpose = ListPurpose(item.trusted if item else key in self.draft.trusted_feeds)
        purpose.setAccessibleName('Treatment for ' + name)
        self.list_purpose[key] = purpose
        details.addWidget(purpose)
        line.addLayout(details)
        box.addWidget(panel)
        self.list_rows[key] = (toggle, refresh, status, item)
        toggle.toggled.connect(self._feed_controls)
        return toggle

    def _custom_rows(self):
        for key in tuple(self.list_rows):
            if key not in FEEDS:
                self.list_rows.pop(key)
                self.list_purpose.pop(key)
        while self.custom_box.count():
            widget = self.custom_box.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.custom_box.addWidget(_text('Custom lists', 'settingsHeading'))
        if not self.custom_lists:
            self.custom_box.addWidget(_text('Add IP addresses, networks, domains, hostnames or partial app names.'))
        for item in self.custom_lists:
            self._list_row(self.custom_box, item.key, item)
        self.add_list.setEnabled(len(self.custom_lists) < MAX_LISTS)
        self._feed_controls()

    def _custom_selection(self):
        return tuple(replace(item, enabled=self.list_rows[item.key][0].isChecked(),
                             trusted=self.list_purpose[item.key].currentData()) for item in self.custom_lists)

    def _edit_list(self, item=None):
        selected = list(self._custom_selection())
        index = self.custom_lists.index(item) if item else len(selected)
        current = selected.pop(index) if item else None
        editor = ListEditor(self, tuple(selected), current)
        try:
            if editor.exec() == QDialog.DialogCode.Accepted:
                if editor.item:
                    selected.insert(index, editor.item)
                self.custom_lists = selected
                self._custom_rows()
        finally:
            editor.deleteLater()

    def _list_status(self, *_):
        watch = self.list_watch
        count = 0
        ready = False
        for key, (toggle, refresh, status, item) in self.list_rows.items():
            active = toggle.isChecked()
            count += active
            kind = item.kind if item else key.split('_')[-1]
            label = {'domains': 'DNS', 'ips': 'IP', 'apps': 'Apps'}[kind]
            saved = watch and key in watch.selected and (not item or item == watch.custom.get(key))
            if not active:
                message = 'Off'
            elif saved:
                message = watch.status(key)
            elif self.activity_mode.currentData() == 'off' and not self.module.isChecked():
                message = 'Monitoring off'
            else:
                message = 'Save preferences to start'
            status.setText(label + ' · ' + message)
            status.setToolTip(status.text())
            toggle.setAccessibleDescription(status.text())
            available = bool(active and saved and key not in watch.waiting and not watch.requests[key].isActive())
            refresh.setEnabled(available)
            refresh.setToolTip('Refresh the saved list now' if available else 'Only saved, active lists can refresh')
            ready |= available
        self.refresh_all.setEnabled(ready)
        self.list_count.setText(f'{count} enabled')
        if self.activity_mode.currentData() == 'off':
            note = 'Live socket checks are off. Enable Network activity in Monitoring to check connections.'
        else:
            note = 'Save preferences to apply list changes. Refresh checks saved lists immediately.'
        self.list_note.setText(note)

    def _refresh_lists(self, only=None):
        selected = {key for key, (_, refresh, _, _) in self.list_rows.items()
                    if (only is None or key == only) and refresh.isEnabled()}
        if self.list_watch and selected:
            self.list_watch.check(True, only=selected)

    def _module_changed(self, enabled):
        self.acknowledge.setChecked(False)
        if not enabled:
            self.include_blocked.setChecked(False)
        self._feed_controls()

    def _feed_controls(self):
        enabled = self.module.isChecked()
        self.acknowledge.setEnabled(enabled)
        self.admin_time.setEnabled(enabled)
        self.include_blocked.setEnabled(enabled and any(row[0].isChecked() for row in self.list_rows.values()))
        self._list_status()

    def _check_firewall(self, admin=False):
        if self.sections.currentRow() != self.firewall_index or self.firewall_request.isActive():
            return
        key = self.manager.currentData()
        self.verify.setEnabled(False)
        self.manager.setEnabled(False)
        page = getattr(self.parent(), 'firewall_page', None)
        session = page.session if (admin and page and page.authorized
                                   and key in (page.backend, page.session.manager)) else None
        self.manager_state.setText('Waiting for system authorization…' if admin and not session else 'Checking status…')

        def finish(report, failure):
            self.verify.setEnabled(True)
            self.manager.setEnabled(True)
            if self.manager.currentData() != key or (session and not session.alive):
                self._check_firewall()
            elif failure:
                self.manager_state.setText(failure)
            else:
                self.manager_state.setText(report.title + '  ·  ' + (report.conflict or report.note))

        def read():
            if session:
                return inspect_firewall(session.manager, admin=True, run=session.read)
            return inspect_firewall(key, admin=admin)

        self.firewall_request.submit(read, finish)

    def _about_page(self):
        page = self._page('About', 'Network monitoring, Wi-Fi and optional firewall management for Linux.')
        info = _card(page)
        info.addWidget(_text(f'{APP}  ·  {VERSION}  ·  MIT', 'settingsHeading'))
        info.addWidget(_text(f'Qt {qVersion()}'))
        self.about_updates = _button('Updates…', 'aboutUpdates')
        self.about_updates.clicked.connect(self.show_updates)
        info.addWidget(self.about_updates, 0, Qt.AlignmentFlag.AlignLeft)
        helper = _card(page)
        status = 'Installed' if os.access(HELPER, os.X_OK) else 'Not available'
        helper.addWidget(_text(f'Traffic helper  ·  {status}', 'settingsGood' if status == 'Installed'
                               else 'settingsCaption'))
        helper.addWidget(_text('The optional helper separates local and Internet traffic. '
                               'If setup is needed, use the info button on the Trace chart '
                               'or Helper setup in Legacy.'))
        links = QHBoxLayout()
        for title, name, address in (
                ('iruixos.com', 'website', 'https://iruixos.com/#linkwatch'),
                ('GitHub', 'github', 'https://github.com/iruixos/LinkWatch')):
            button = _button(title, name)
            if name == 'website':
                self.website = button
            button.setToolTip(address)
            button.clicked.connect(lambda _checked=False, url=address: self._open_url(url))
            links.addWidget(button)
        links.addStretch()
        page.addLayout(links)

    def _open_url(self, url):
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.information(self, APP, f'Open this address in your browser.\n{url}')

    def _footer(self, outer):
        footer = QFrame()
        footer.setObjectName('settingsFooter')
        row = QHBoxLayout(footer)
        row.setContentsMargins(20, 13, 20, 13)
        row.setSpacing(10)
        self.defaults = _button('Restore defaults', 'restoreDefaults')
        self.defaults.setToolTip('Reset general preferences. Keep adapter names, speed profiles, '
                                 'login registration and update settings.')
        self.defaults.setAccessibleDescription(self.defaults.toolTip())
        self.defaults.clicked.connect(self.restore_defaults)
        row.addWidget(self.defaults)
        row.addStretch()
        self.status = _text('', 'settingsStatus')
        self.status.hide()
        row.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        if buttons.layout().indexOf(save) < buttons.layout().indexOf(buttons.button(QDialogButtonBox.StandardButton.Cancel)):
            buttons.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        save.setText('Save preferences')
        save.setObjectName('saveSettings')
        self.save_button = save
        save.setDefault(True)
        for button in buttons.buttons():
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons, 0, Qt.AlignmentFlag.AlignRight)
        outer.addWidget(footer)

    def restore_defaults(self):
        # Preserve per-device calibration, aliases, the login entry and the
        # update choices. No writes until Save.
        defaults = Settings()
        self.ui_style.setCurrentText(defaults.ui_style)
        self.highlights = {style: defaults.highlight_for(style) for style in UI_STYLES}
        self.accent.setCurrentText(defaults.accent)
        self.theme.setCurrentText(defaults.theme)
        self._preview()
        self.graph_views = {'Trace': defaults.trace_traffic_view, 'Legacy': defaults.traffic_view}
        self.traffic_view.setCurrentIndex(self.traffic_view.findData(self.graph_views[self.graph_style]))
        self.density.setCurrentText(defaults.table_density)
        self.reduce_motion.setChecked(defaults.reduce_motion)
        self.preview_display()
        self.interval.setValue(defaults.interval)
        self.hw_interval.setValue(defaults.hardware_interval)
        self.activity_mode.setCurrentIndex(self.activity_mode.findData(defaults.activity_mode))
        self.activity_interval.setValue(defaults.activity_interval)
        self.save_adapter_usage.setChecked(defaults.save_adapter_usage)
        self.save_app_usage.setChecked(defaults.save_app_usage)
        self.clear_requested = False
        self.clear_usage.setText('Clear usage…')
        self.notify.setChecked(defaults.notifications)
        self.vpn_notify.setChecked(defaults.vpn_notifications)
        self.drops.setChecked(defaults.log_drops)
        self.log_wifi.setChecked(defaults.log_wifi)
        self.firewall.setChecked(defaults.exclude_firewall)
        self.module.setChecked(False)
        self.manager.setCurrentIndex(self.manager.findData(defaults.firewall_backend))
        self.admin_time.setCurrentIndex(self.admin_time.findData(defaults.firewall_admin_minutes))
        self.retention.setCurrentIndex(self.retention.findData(defaults.firewall_snapshot_days))
        for control in (self.acknowledge, *(row[0] for row in self.list_rows.values()), self.include_blocked):
            control.setChecked(False)
        for key in FEEDS:
            self.list_purpose[key].setCurrentIndex(0)
        self.exclusions.clear()
        self.auto_select.setChecked(defaults.auto_select and self.auto_select.isEnabled())
        self.startup_mode.setCurrentIndex(self.startup_mode.findData(defaults.startup_mode))
        self.status.setText('Defaults loaded')
        self.status.show()

    def selected_snapshot(self, name):
        current = self.current_snapshot()
        return current if name == current.interface else snapshot(name)

    def remember_draft(self):
        aliases = dict(self.draft.aliases)
        value = self.alias.text().strip()
        if value:
            aliases[self.draft.adapter_id] = value
        else:
            aliases.pop(self.draft.adapter_id, None)
        modes = dict(self.draft.tunnel_modes)
        mode = self.tunnel_mode.currentData()
        if mode and self.draft.adapter_id:
            modes[self.draft.adapter_id] = mode
        else:
            modes.pop(self.draft.adapter_id, None)
        self.draft = replace(self.draft, expected_speed=self.speed.value(), auto_speed=self.auto_speed.isChecked(),
                             aliases=aliases, tunnel_modes=modes)

    def change_adapter(self, *_):
        self.remember_draft()
        self.iface.setToolTip(escape(self.iface.currentText()))
        name = self.iface.currentData()
        if not name:
            return
        adapter = self.adapters.get(name)
        current = self.current_snapshot()
        # The monitor obtains the preferred Wi-Fi TX rate asynchronously.
        sample = current if current.interface == name else (
            None if adapter and adapter.wireless else snapshot(name))
        self.draft = bind_adapter(self.draft, name, self.adapters, sample)
        self._load_tunnel_mode()
        self.auto_speed.blockSignals(True)
        self.auto_speed.setChecked(self.draft.auto_speed)
        self.auto_speed.blockSignals(False)
        self.speed.setValue(self.draft.expected_speed)
        self.speed.setEnabled(not self.draft.auto_speed)
        self.alias.setText(self.draft.aliases.get(self.draft.adapter_id, ''))
        self.update_speed_note()

    def change_speed_mode(self, enabled):
        self.speed.setEnabled(not enabled)
        if enabled and not self.speed.value():
            self.reset_speed()
        self.update_speed_note()

    def reset_speed(self):
        s = self.selected_snapshot(self.iface.currentData())
        if s.state == 'UP' and s.speed:
            self.speed.setValue(s.speed)
        elif self.auto_speed.isChecked():
            self.speed.setValue(0)
        else:
            QMessageBox.information(self, APP, 'No current link speed is available. Connect the adapter or enter a manual threshold.')
        self.update_speed_note()

    def update_speed_note(self):
        item = self.adapters.get(self.iface.currentData())
        if not self.auto_speed.isChecked():
            note = 'Set the minimum in Mbps. Enter 0 to disable warnings. For Wi-Fi, choose a conservative minimum.'
        elif item and item.wireless:
            note = 'Wi-Fi rates vary. The learned speed is a reference only. Turn off automatic learning to set a warning threshold.'
        else:
            note = 'Keep the first usable speed as the baseline through outages. Use the current speed to learn a new baseline.'
        self.speed_note.setText(note)
        self.auto_speed.setAccessibleDescription(note)

    def validate(self):
        if self.only_update_edits():
            self.accept()
            return
        if not any(check.isChecked() for check in self.checks.values()):
            self.sections.setCurrentRow(self.adapter_index)
            next(iter(self.checks.values())).setFocus()
            QMessageBox.warning(self, APP, 'Choose at least one adapter to monitor.')
            return
        if not valid_iface(self.iface.currentData() or ''):
            self.sections.setCurrentRow(self.adapter_index)
            self.iface.setFocus()
            QMessageBox.warning(self, APP, 'Enter a valid Linux interface name.')
            return
        terms = self.exclusion_terms()
        if len(terms) > 50 or any(len(x) > 200 for x in terms):
            self.sections.setCurrentRow(self.events_index)
            self.exclusions.setFocus()
            QMessageBox.warning(self, APP, 'Use up to 50 exclusion lines, each no longer than 200 characters.')
            return
        if self.module.isChecked() and not self.acknowledge.isChecked():
            self.sections.setCurrentRow(self.firewall_index)
            self.acknowledge.setFocus()
            self.pages.currentWidget().ensureWidgetVisible(self.acknowledge)
            QMessageBox.warning(self, APP, 'Read the Firewall notice and acknowledge the risks before enabling '
                                'the module, or leave it off to continue monitoring.')
            return
        self.accept()

    def exclusion_terms(self):
        return tuple(dict.fromkeys(x.strip() for x in self.exclusions.toPlainText().splitlines() if x.strip()))

    def login_change(self):
        enabled = self.autostart.isChecked()
        # Older installer entries hard-coded --minimized. Replace them when
        # the user changes the startup mode, even if login stays enabled.
        mode_changed = self.startup_mode.currentData() != self.draft.startup_mode
        if self.login_enabled is not None and (enabled != self.login_enabled or (enabled and mode_changed)):
            return enabled
        return None

    def settings(self):
        self.remember_draft()
        self.graph_views[self.graph_style] = self.traffic_view.currentData()
        enabled = self.module.isChecked() and self.acknowledge.isChecked()
        selected = {name: adapter_identity(self.draft, name, self.adapters)
                    for name, check in self.checks.items() if check.isChecked()}
        return replace(self.draft, **self.updates.local_choices(), interval=self.interval.value(), theme=self.theme.currentText(),
                       ui_style=self.ui_style.currentText(),
                       monitored=selected if len(selected) > 1 else {}, vpn_notifications=self.vpn_notify.isChecked(),
                       activity_mode=self.activity_mode.currentData(), activity_interval=self.activity_interval.value(),
                       save_adapter_usage=self.save_adapter_usage.isChecked(),
                       save_app_usage=self.save_app_usage.isChecked(),
                       developer_highlight=self.highlights['Legacy'],
                       trace_developer_highlight=self.highlights['Trace'],
                       accent=self.accent.currentText(), traffic_view=self.graph_views['Legacy'],
                       trace_traffic_view=self.graph_views['Trace'],
                       table_density=self.density.currentText(), reduce_motion=self.reduce_motion.isChecked(),
                       startup_mode=self.startup_mode.currentData(),
                       notifications=self.notify.isChecked(), log_drops=self.drops.isChecked(),
                       log_wifi=self.log_wifi.isChecked(),
                       exclude_firewall=self.firewall.isChecked(), journal_exclusions=self.exclusion_terms(),
                       firewall_enabled=enabled, firewall_backend=self.manager.currentData(),
                       firewall_snapshot_days=self.retention.currentData(),
                       firewall_admin_minutes=self.admin_time.currentData(),
                       custom_lists=self._custom_selection(),
                       trusted_feeds=tuple(key for key in FEEDS if self.list_purpose[key].currentData()),
                       threat_ips=self.feed_ips.isChecked(),
                       threat_domains=self.feed_domains.isChecked(),
                       threat_hagezi_ips=self.hagezi_ips.isChecked(),
                       threat_hagezi_domains=self.hagezi_domains.isChecked(),
                       threat_blocked=enabled and self.include_blocked.isEnabled() and self.include_blocked.isChecked(),
                       hardware_interval=self.hw_interval.value(), auto_select=self.auto_select.isChecked(),
                       reviewed_inventory=inventory_signature(self.adapters), reviewed_adapter=self.draft.adapter_id)
