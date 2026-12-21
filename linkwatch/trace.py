"""Trace layout for LinkWatch. The monitor, settings and tab identities are shared."""
from __future__ import annotations

from html import escape
import time

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QComboBox, QDialog,
    QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

from .appearance import appearance
from .core import LABELS, duration, local_time, sampled_uptime
from .tracegraph import TraceTraffic, clock
from .tracepages import AdapterDetails, Facts, HardwareCards, OutageSummary
from .tracewidgets import Inspector, badge, icon, mark, mono, paint_tools, spark, text, tint, tool
from .trafficgraph import _readout

PAGES = ('General', 'Events', 'Outages && stability', 'Hardware diagnostics', 'Network activity', 'Adapters && VPN')
SHORT = ('General', 'Events', 'Stability', 'Hardware', 'Activity', 'Adapters')
GLYPHS = ('general', 'events', 'stability', 'hardware', 'activity', 'adapters')


def connection(watch, tunnel, c):
    if tunnel:
        name = tunnel.state
        glyph = 'vpn' if tunnel.vpn and name == 'Connected' else 'tunnel'
        return glyph, name, c.state_ink(name)
    s = watch.current
    return 'wifi' if s.wireless else 'ethernet', s.state.capitalize(), c.state_ink(s.state)


def rule(vertical=False):
    line = QFrame()
    line.setObjectName('traceRule')
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


def _rate_number(rate):
    if rate is None:
        return '—'
    if 0 < rate < .1:
        return '<0.1'
    return f'{rate:.1f}' if rate < 1000 else f'{rate/1000:.1f}G'


def _last(watch):
    return watch.history[-1][0] if watch.history else None


class AdapterCard(QAbstractButton):
    """One accessible focus target with a bounded sparkline and two live rates."""
    def __init__(self, parent):
        super().__init__(parent)
        self.name = ''
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def present(self, watch, title, tunnel, colors, selected):
        self.name = watch.name
        self.colors = colors
        self.glyph, self.state, self.ink = connection(watch, tunnel, colors)
        self.series = [v[0][0] if v[0] else None for v in list(watch.history)[-24:]]
        self.rates = _last(watch)
        self.setChecked(selected)
        self.setAccessibleName(f'{self.name} · {self.state}')
        self.setAccessibleDescription(f'{title} · {_readout(self.rates)}')
        self.setToolTip(f'<span>{escape(title)} · {escape(self.state)}<br>{_readout(self.rates)}</span>')
        self.update()

    def paintEvent(self, _event):
        if not self.name:
            return
        c = self.colors
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.isChecked()
        tiny = self.height() < 44
        border = c.accent if self.hasFocus() else c.border
        bg = tint(c.panel, c.accent, .12) if active else c.card if self.underMouse() else c.panel
        p.setPen(QPen(QColor(border), 2 if self.hasFocus() else 1))
        p.setBrush(QColor(bg))
        w, h = self.width(), self.height()
        corner = 0 if c.ink else 4
        p.drawRoundedRect(QRectF(.5, .5, w-1, h-1), corner, corner)
        if active and not tiny:
            p.fillRect(QRectF(1.5, 1.5, 3, h-3), QColor(c.accent))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.ink))
        if tiny:
            p.drawEllipse(QPointF(13, h/2), 3.5, 3.5)
            p.setFont(mono())
            p.setPen(QColor(c.accent if active else c.fg))
            p.drawText(24, 0, w-28, h, Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, w-29))
            p.end()
            return
        pad = 15 if w > 240 else 10
        icon(self.glyph, c.accent if active else c.muted, 18).paint(p, pad, int(h/2)-9, 18, 18)
        p.setPen(QPen(QColor(bg), 1.5))
        p.drawEllipse(QPointF(pad+17, h/2+7), 4.4, 4.4)
        x = pad+29
        p.setFont(mono(13))
        p.setPen(QColor(c.fg))
        name_width = p.fontMetrics().horizontalAdvance(self.name)
        p.drawText(x, int(h/2)-20, w-x-8, 21, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, w-x-8))
        font = self.font()
        font.setPixelSize(11)
        p.setFont(font)
        p.setPen(QColor(self.ink))
        state_width = p.fontMetrics().horizontalAdvance(self.state)
        p.drawText(x, int(h/2), w-x-8, 19, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.state, Qt.TextElideMode.ElideRight, w-x-8))
        start = x + max(name_width, state_width) + 11
        rates = w >= 234 and w-start >= 83
        end = w-pad-(65 if rates else 0)
        spark(p, QRectF(start, h/2-14, end-start, 28), self.series,
              (c.rx or c.accent) if active else c.muted)
        if rates:
            p.setFont(mono())
            for i, (sign, ink) in enumerate((('↙', c.rx or c.accent), ('↗', c.tx))):
                p.setPen(QColor(ink))
                value = _rate_number(self.rates[i] if self.rates else None)
                p.drawText(end, int(h/2)-19+i*19, 65, 19,
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f'{sign} {value}')
        p.end()


class AdapterRail(QWidget):
    def __init__(self, window, compact=False):
        super().__init__()
        self.setObjectName('traceRail')
        self.window = window
        self.compact = compact
        self.setFixedHeight(33 if compact else 75)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.before = tool('left', 'Previous adapters', lambda: self.shift(-1), size=26)
        self.after = tool('right', 'More adapters', lambda: self.shift(1), size=26)
        self.manage = tool('gear', 'Select monitored adapters', lambda: window.open_preferences(adapters=True), size=32)
        row.addWidget(self.before)
        self.items = QHBoxLayout()
        self.items.setSpacing(6 if compact else 8)
        row.addLayout(self.items, 1)
        row.addWidget(self.after)
        row.addWidget(self.manage)
        self.manage.setVisible(not compact)
        self.cards = []
        self.offset = 0
        self.focus = None
        self.limit = 1

    def shift(self, direction):
        self.offset += direction*self.limit
        self.present()

    def present(self):
        w = self.window
        names = list(w.watches)
        if not names:
            return
        count = len(names)
        width = self.width() - (0 if self.compact else 40)
        step = 91 if self.compact else 175
        overflow = count*step > width
        previous_limit = self.limit
        self.limit = min(count, max(1, (width - (68 if overflow else 0)) // step))
        if self.focus != w.settings.interface or previous_limit != self.limit:
            self.focus = w.settings.interface
            self.offset = names.index(self.focus)//self.limit*self.limit
        self.offset = min(max(0, self.offset), count-self.limit)
        self.before.setVisible(overflow)
        self.after.setVisible(overflow)
        self.before.setEnabled(self.offset > 0)
        self.after.setEnabled(self.offset+self.limit < count)
        while len(self.cards) < self.limit:
            # Parent controls before layout. Reparenting during a hidden
            # resize can leave Qt's inherited updates-disabled flag set.
            card = AdapterCard(self)
            card.clicked.connect(lambda _, item=card: self._focus(item))
            self.cards.append(card)
            self.items.addWidget(card, 1)
        for i, card in enumerate(self.cards):
            if self.updatesEnabled() and not card.updatesEnabled():
                card.setUpdatesEnabled(True)
            card.setVisible(i < self.limit)
            if i < self.limit:
                name = names[self.offset+i]
                card.present(w.watches[name], w.friendly_name(name), w.tunnels.get(name), w.colors, name == self.focus)

    def _focus(self, item):
        self.window.show_adapter(item.name)
        self.present()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.focus = None
            self.present()


class RecentEvents(QFrame):
    open_event = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName('traceCard')
        self.setMinimumHeight(154)
        self.rows = []
        self.dense = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 0)
        layout.setSpacing(3)
        heading = QHBoxLayout()
        heading.setContentsMargins(15, 0, 10, 0)
        heading.addWidget(text('Recent events', 'traceTitle'), 1)
        self.open_log = QPushButton('Open log  →')
        self.open_log.setObjectName('traceLink')
        self.open_log.clicked.connect(lambda: self.open_event.emit(None))
        heading.addWidget(self.open_log)
        layout.addLayout(heading)
        self.table = t = QTableWidget(0, 4)
        t.setObjectName('traceRecent')
        t.setAccessibleName('Recent events for this adapter, current boot')
        t.verticalHeader().hide()
        t.horizontalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(40)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.setMinimumHeight(84)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setCursor(Qt.CursorShape.PointingHandCursor)
        t.setIconSize(QSize(16, 16))
        h = t.horizontalHeader()
        h.setMinimumSectionSize(18)
        h.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        t.setColumnWidth(0, 91)
        t.setColumnWidth(1, 214)
        t.setColumnWidth(3, 27)
        t.cellClicked.connect(self._open)
        t.cellActivated.connect(self._open)
        layout.addWidget(t, 1)
        self.empty = text('No events for this adapter this boot.', 'traceSub')
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)

    def _open(self, row, _column):
        if 0 <= row < len(self.rows):
            self.open_event.emit(self.rows[row]['id'])

    def present(self, rows, c):
        self.rows = rows
        self.empty.setVisible(not rows)
        self.table.setVisible(bool(rows))
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            kind = row['kind']
            if kind == 'link_down':
                glyph, ink = 'lost', c.bad
            elif kind in ('link_up', 'observed_up', 'vpn_restored', 'tunnel_up'):
                glyph, ink = 'link', c.good
            elif row['source'] == 'lldp':
                glyph, ink = 'adapters', c.rx or c.accent
            elif row['severity'] != 'info':
                glyph, ink = 'alert', c.bad if row['severity'] == 'critical' else c.warn
            else:
                glyph, ink = 'info', c.rx or c.accent
            name = LABELS.get(kind, kind)
            tip = f'<span>{escape(local_time(row["timestamp"]))} · {escape(row["source"])}<br>{escape(row["message"])}</span>'
            for j, value in enumerate((clock(row['timestamp']), name, row['message'].replace('\n', ' '), '')):
                item = QTableWidgetItem(value)
                item.setToolTip(tip)
                if j == 0:
                    item.setFont(mono(12))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j == 1:
                    item.setIcon(icon(glyph, ink, 16))
                else:
                    item.setForeground(QColor(c.muted))
                if j == 3:
                    item.setIcon(icon('right', c.muted, 14))
                self.table.setItem(i, j, item)
        self.table.setUpdatesEnabled(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        small = self.width() < 620
        self.table.setColumnWidth(0, 78 if small else 91)
        self.table.setColumnWidth(1, 170 if small else 220)
        self.table.verticalHeader().setDefaultSectionSize(28 if self.dense else 35 if self.height() < 275 else 41)


class LinkInspector(QFrame):
    """A compact view of General's transient fields. Clear both views together."""
    def __init__(self, window):
        super().__init__()
        self.w = window
        self.report = None
        self.setObjectName('traceCard')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(13, 4, 4, 7)
        outer.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(3)
        self.heading = text('Link inspector', 'traceTitle')
        head.addWidget(self.heading, 1)
        self.copy = tool('copy', 'Copy network details', window.general.copy_details)
        self.reload = tool('refresh', 'Refresh network details', window.refresh_network)
        self.expand = tool('expand', 'Open complete link details', self.show_details)
        for b in (self.copy, self.reload, self.expand):
            head.addWidget(b)
        outer.addLayout(head)
        self.identity = identity = QHBoxLayout()
        self.symbol = QLabel()
        identity.addWidget(self.symbol)
        self.name = text('', stretch=True)
        identity.addWidget(self.name, 1)
        self.state = text()
        identity.addWidget(self.state)
        identity.addSpacing(8)
        outer.addLayout(identity)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(80)
        contents = QWidget()
        grid = QGridLayout(contents)
        grid.setContentsMargins(0, 0, 9, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(0)
        grid.setColumnStretch(1, 1)
        self.fields = {}
        self.keys = ('Interface', 'Link speed', 'Driver', *window.general.fields)
        for name in self.keys:
            i = len(self.fields)
            caption = text(name, 'traceSub')
            grid.addWidget(caption, i, 0)
            value = text('', 'traceData', stretch=True)
            value.setMinimumHeight(21)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(value, i, 1)
            self.fields[name] = value
        grid.setRowStretch(len(self.keys), 1)
        self.scroll.setWidget(contents)
        outer.addWidget(self.scroll, 1)
        self.status = text('', 'traceSub', stretch=True)
        self.status.setMinimumHeight(17)
        outer.addWidget(self.status)
        self.copy.setEnabled(False)
        window.general.link_changed.connect(self.sync_fields)

    def sync_fields(self):
        g = self.w.general
        self.copy.setEnabled(g.copy.isEnabled())
        self.status.setText(g.status.text())
        self.reload.setToolTip('Refresh network details · ' + escape(g.status.text()))
        for name, value in g.fields.items():
            self.fields[name].setText(value.text())
        if self.report is not None:
            self._write_report()

    def present(self, name, glyph, state, ink):
        w = self.w
        self.name.setText(name)
        self.symbol.setPixmap(icon(glyph, w.colors.fg, 18).pixmap(QSize(18, 18), self.devicePixelRatioF()))
        badge(self.state, state, ink, w.colors.panel)
        s = w.current
        self.fields['Interface'].setText(s.interface)
        self.fields['Link speed'].setText(w.metrics['speed'][0].text() if s.interface not in w.tunnels else '—')
        self.fields['Driver'].setText(s.driver or w.hardware.info.get('driver') or '—')
        if self.report is not None:
            self._write_report()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        height = event.size().height()
        row_height = 21 if height >= 325 else 18
        for value in self.fields.values():
            value.setMinimumHeight(row_height)
        for i in range(self.identity.count()):
            widget = self.identity.itemAt(i).widget()
            if widget:
                widget.setVisible(height >= 294)

    def _write_report(self):
        w = self.w
        lines = [self.name.text(), self.state.text(), self.status.text(), '']
        lines.extend(f'{k}    {v.text()}' for k, v in self.fields.items())
        lines.extend(['', w.adapter_info.text(), w.neighbor_info.text(), w.counter_info.text(), '',
                      w.journal_label.text(), w.status_detail.text(),
                      'System resolver applies across the computer. A dash means unavailable or unconfigured.'])
        value = '\n'.join(lines)
        if self.report.toPlainText() != value:
            pos = self.report.verticalScrollBar().value()
            self.report.setPlainText(value)
            self.report.verticalScrollBar().setValue(pos)

    def show_details(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('LinkWatch · Link inspector')
        layout = QVBoxLayout(dialog)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName('Link details and adapter telemetry')
        layout.addWidget(self.report)
        self._write_report()
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.resize(625, min(605, self.w.height()-42))
        try:
            dialog.exec()
        finally:
            self.report.clear()
            self.report = None
            dialog.deleteLater()


class Metrics(QFrame):
    def __init__(self, window):
        super().__init__()
        self.setObjectName('traceCard')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 0, 8)
        row.setSpacing(0)
        self.items = []
        for i in range(4):
            if i:
                row.addWidget(rule(True))
            target = window.hardware_page if i == 0 else window.outages_page
            button = QPushButton()
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            button.setObjectName('traceLink')
            button.setAccessibleDescription('Open hardware diagnostics' if i == 0 else 'Open stability history')
            button.clicked.connect(lambda _checked=False, page=target: window.tabs.setCurrentWidget(page))
            pair = QHBoxLayout(button)
            pair.setContentsMargins(14, 0, 14, 0)
            pair.setSpacing(5)
            caption = text('', 'traceSub', stretch=True)
            number = text('', 'traceMetric')
            for child in (caption, number):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            pair.addWidget(caption, 1)
            pair.addWidget(number)
            row.addWidget(button, 1)
            self.items.append((caption, number, button))
        self.known = '—'
        self.known_note = 'Insufficient samples'
        self.reset()

    def reset(self):
        self.next_uptime = 0.

    def present(self, w):
        now = time.time()
        name = w.settings.interface
        tunnel = w.tunnels.get(name)
        if not tunnel and now >= self.next_uptime:
            up, down, unknown = sampled_uptime(w.store.samples(name, now-86400, now), max(3, w.settings.interval*1.5))
            known = up + down
            self.known = f'{up/known:.2%}' if known else '—'
            self.known_note = (f'24 h sampled uptime · {duration(known)} known · {duration(unknown)} ambiguous. '
                               'Gaps and transitions are excluded.')
            self.next_uptime = now + (60 if known else max(2, w.settings.interval))
        values = {k: (v.text(), detail.text()) for k, (v, detail) in w.metrics.items()}
        titles = ('Negotiated', 'Sampled uptime', 'Kernel losses', 'Downtime')
        if tunnel:
            titles = ('Handshake' if tunnel.protocol == 'WireGuard' else 'Interface',
                      'Protocol', 'Interruptions', 'Downtime')
        data = [values['speed'], (tunnel.protocol, tunnel.evidence) if tunnel else (self.known, self.known_note),
                values['outages'], values['downtime']]
        small = self.width() < 1010
        for (caption, number, button), title, (value, note) in zip(self.items, titles, data):
            if caption.text() != title:
                caption.setText(title)
            button.setToolTip(f'<span>{escape(f"{title} · {value} · {note}")}<br>'
                              f'{button.accessibleDescription()}</span>')
            button.setAccessibleName(f'{title} · {value}')
            number.setText(value)
            number.setAccessibleName(f'{title} · {value}')
            gap = 8 if small else 17
            button.layout().setContentsMargins(gap, 0, gap, 0)
            px = 12 if small and len(value) > 8 else 14 if small else 16
            ink = w.colors.warn if title == 'Negotiated' and w.low_speed else w.colors.fg
            if title == 'Interface':
                ink = w.colors.state_ink(value)
            style = f'font-size: {px}px; color: {ink};'
            if number.styleSheet() != style:
                number.setStyleSheet(style)


class RateButton(QAbstractButton):
    """Pin or hide the graph without losing the active table or its selection."""
    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(255, 32)
        self.values = []
        self.colors = appearance('Dark', 'Pink')
        self.rates = None

    def present(self, w):
        self.values = [p[0][0] if p[0] else None for p in list(w.focus.history)[-20:]]
        self.rates = _last(w.focus)
        self.colors = w.colors
        label = 'Hide live graph' if self.isChecked() else 'Pin live graph'
        self.setAccessibleName(label)
        self.setToolTip(f'{label} · {_readout(self.rates)}')
        self.setAccessibleDescription(_readout(self.rates))
        self.update()

    def paintEvent(self, event):
        c = self.colors
        p = QPainter(self)
        if self.hasFocus() or self.underMouse() or self.isChecked():
            p.setPen(QPen(QColor(c.accent if self.hasFocus() else c.border)))
            p.setBrush(QColor(c.card))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 3, 3)
        if self.width() >= 235:
            spark(p, QRectF(7, 6, self.width()-207, 20), self.values, c.rx or c.accent)
        p.setFont(mono())
        gigabit = self.rates and max(self.rates) >= 1000
        for i, (sign, ink) in enumerate((('↙', c.rx or c.accent), ('↗', c.tx))):
            p.setPen(QColor(ink))
            if gigabit:
                value = self.rates[i]
                number = '<0.01' if 0 < value < 10 else f'{value/1000:.2f}'
            else:
                number = _rate_number(self.rates[i] if self.rates else None)
            p.drawText(self.width()-195+i*65, 0, 65, self.height(), Qt.AlignmentFlag.AlignVCenter, f'{sign} {number}')
        p.setPen(QColor(c.muted))
        p.drawText(self.width()-65, 0, 40, self.height(), Qt.AlignmentFlag.AlignVCenter,
                   'Gb/s' if gigabit else 'Mb/s')
        icon('pin', c.accent if self.isChecked() else c.muted).paint(p, self.width()-22, 7, 16, 16)
        p.end()


class TraceDashboard(QObject):
    """Switch presentation without replacing a sampler, tab, controller or updater."""
    def __init__(self, window):
        super().__init__(window)
        self.w = w = window
        self.enabled = self.compact = False
        self._header()
        self._footer()
        self._pages()
        self._shortcuts()
        self.events = Inspector('Event details', w.table)
        self.copy_event = QPushButton('Copy event')
        self.copy_event.clicked.connect(self._copy_event)
        self.events.actions.addWidget(self.copy_event)
        self.open_pair = QPushButton('View outage')
        self.open_pair.setObjectName('tracePrimary')
        self.open_pair.clicked.connect(self._event_outage)
        self.events.actions.addWidget(self.open_pair)
        w.event_content.addWidget(self.events)
        self._secondary_pages()
        self.reset()

    def _header(self):
        w = self.w
        bar = w.header.layout()
        self.brand = QPushButton(' LinkWatch')
        self.brand.setObjectName('traceBrand')
        self.brand.setAccessibleName('LinkWatch · General')
        self.brand.setToolTip('Go to General')
        self.brand.setIconSize(QSize(29, 29))
        self.brand.clicked.connect(lambda: w.tabs.setCurrentWidget(w.general))
        bar.insertWidget(0, self.brand)
        self.divider = rule(True)
        self.divider.setFixedHeight(21)
        bar.insertWidget(1, self.divider)
        self.state = text('')
        bar.insertWidget(bar.indexOf(w.adapter_title), self.state)
        self.pin = RateButton()
        self.pin.clicked.connect(self.show_page)
        self.clock = text('', 'traceTime')
        self.clock_icon = QLabel()
        self.mini_button = tool('mini', 'Compact monitor (Ctrl+M)', lambda: self.set_compact(True))
        for item in (self.pin, self.clock_icon, self.clock, self.mini_button):
            bar.insertWidget(bar.indexOf(w.prefs), item)
        self.more = tool('more', 'More options', self.menu)
        bar.addWidget(self.more)
        self.header_widgets = (self.brand, self.divider, self.state, self.clock_icon, self.clock,
                               self.mini_button, self.pin, self.more)

    def _footer(self):
        w = self.w
        foot = w.footer.layout()
        self.journal = QPushButton()
        self.journal.setObjectName('traceLink')
        self.journal.clicked.connect(self.journal_info)
        self.frequency = text('', 'traceSub')
        foot.insertWidget(0, self.journal)
        foot.insertWidget(1, self.frequency)

    def _pages(self):
        w = self.w
        self.home = QWidget()
        self.home.setObjectName('traceGeneral')
        w.general.layout().addWidget(self.home)
        layout = QVBoxLayout(self.home)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.rail = AdapterRail(w)
        layout.addWidget(self.rail)
        self.traffic = TraceTraffic()
        self.traffic.plot.outage_requested.connect(self.show_outage)
        layout.addWidget(self.traffic)
        self.metrics = Metrics(w)
        layout.addWidget(self.metrics)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.recent = RecentEvents()
        self.recent.open_event.connect(self.show_event)
        cards.addWidget(self.recent, 64)
        self.inspector = LinkInspector(w)
        cards.addWidget(self.inspector, 36)
        layout.addLayout(cards, 1)

        self.pin_holder = QWidget()
        self.pin_holder.setObjectName('tracePin')
        QVBoxLayout(self.pin_holder).setContentsMargins(16, 8, 16, 0)
        self.pin_holder.hide()
        w.outer.insertWidget(w.outer.indexOf(w.tabs), self.pin_holder)
        self.notice = QPushButton()
        self.notice.hide()
        self.notice.setAccessibleName('Monitoring status')
        self.notice.clicked.connect(self._explain)
        w.outer.insertWidget(w.outer.indexOf(w.tabs), self.notice)

        self.mini = QWidget()
        self.mini.hide()
        w.outer.addWidget(self.mini, 1)
        panel = QVBoxLayout(self.mini)
        panel.setContentsMargins(13, 9, 13, 12)
        panel.setSpacing(7)
        head = QHBoxLayout()
        self.mini_mark = QLabel()
        head.addWidget(self.mini_mark)
        head.addWidget(text('LinkWatch', 'traceHeading'), 1)
        self.back = tool('expand', 'Return to dashboard (Ctrl+M)', lambda: self.set_compact(False))
        head.addWidget(self.back)
        panel.addLayout(head)
        focus = QHBoxLayout()
        self.mini_focus = QComboBox()
        self.mini_focus.setObjectName('traceFocus')
        self.mini_focus.setMaximumWidth(166)
        self.mini_focus.setAccessibleName('Compact monitor adapter')
        self.mini_focus.activated.connect(lambda i: w.show_adapter(self.mini_focus.itemData(i)))
        focus.addWidget(self.mini_focus)
        self.mini_state = text()
        focus.addWidget(self.mini_state)
        focus.addStretch()
        self.speed = text('', 'traceTime')
        focus.addWidget(self.speed)
        panel.addLayout(focus)
        self.latest = QPushButton()
        self.latest.clicked.connect(lambda: self.show_event(self.rows[0]['id'] if self.rows else None))
        panel.addWidget(self.latest)
        self.mini_rail = AdapterRail(w, compact=True)
        panel.addWidget(self.mini_rail)

    def _secondary_pages(self):
        w = self.w
        self.hardware = HardwareCards()
        w.hardware_page.layout().addWidget(self.hardware, 1)
        self.raw = QPushButton('Full report')
        self.raw.setCheckable(True)
        self.raw.toggled.connect(self._hardware_view)
        w.hardware_page.layout().itemAt(0).layout().insertWidget(2, self.raw)
        layout = w.outages_page.layout()
        self.outage_summary = OutageSummary(w)
        layout.insertWidget(1, self.outage_summary)
        self.outage_info = Inspector('Incident details', w.outage_table)
        self.context = QPushButton('Samples and related events…')
        self.context.clicked.connect(self._show_context)
        self.outage_info.actions.addWidget(self.context)
        w.outage_content.addWidget(self.outage_info)
        self.tunnel_info = Facts('Tunnel evidence', 'vpn')
        self.vpn_history = QPushButton('VPN history')
        self.vpn_history.clicked.connect(w.show_vpn_history)
        self.tunnel_info.head.addWidget(self.vpn_history)
        w.outage_content.addWidget(self.tunnel_info, 1)
        self.adapter_details = AdapterDetails(w)
        w.overview.layout().insertWidget(2, self.adapter_details)
        w.overview.table.itemSelectionChanged.connect(self.adapter_details.present)

    def _hardware_view(self):
        cards = self.enabled and not self.raw.isChecked()
        self.hardware.setVisible(cards)
        self.w.hardware_text.setVisible(not cards)
        self.raw.setText('Show cards' if self.raw.isChecked() else 'Full report')
        if cards and self.w.watches:
            self.hardware.present(self.w)

    def _show_context(self):
        dialog = QDialog(self.w)
        dialog.setWindowTitle('LinkWatch · Outage observations')
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText(self.w.outage_detail.toPlainText())
        details.setAccessibleName('Related observations and throughput samples')
        layout.addWidget(details)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.resize(720, 520)
        dialog.exec()
        dialog.deleteLater()

    def show_tunnel(self):
        w = self.w
        tunnel = w.tunnels.get(w.settings.interface) if self.enabled else None
        for item in (w.outage_scope, w.outage_export, w.outage_chart, w.outage_table, w.stability):
            item.setVisible(not tunnel)
        self.tunnel_info.setVisible(bool(tunnel))
        w.outage_title.setText(('Tunnel interruptions' if tunnel else 'Kernel outages') if self.enabled
                               else 'KERNEL OUTAGES  ·  RELATED OBSERVATIONS')
        if not tunnel:
            return False
        self.outage_summary.present()
        self.outage_info.clear()
        w.outage_detail.hide()
        self.tunnel_info.present([('Service', tunnel.title), ('Interface', tunnel.name),
                                  ('Evidence', tunnel.evidence), ('Observation', tunnel.reason),
                                  ('State', tunnel.state), ('Last handshake', tunnel.handshake_text()),
                                  ('Monitoring', 'Session observations, separate from kernel link losses'),
                                  ('Peer activity', 'An idle peer alone cannot establish a disconnection')], w.colors)
        return True

    def outage_details(self, loss):
        w = self.w
        inline = self.enabled and w.width() >= 1100
        w.outage_detail.setVisible(not self.enabled or (loss is not None and not inline))
        if not loss or not inline or not self.tunnel_info.isHidden():
            self.outage_info.clear()
            return
        self.outage_info.present(duration(loss.seconds) if loss.seconds is not None else 'No paired recovery',
            [('Interface', w.settings.interface), ('Link lost', local_time(loss.start)),
             ('Restored', local_time(loss.end) if loss.end is not None else '—'),
             ('Source', 'Kernel journal'), ('Boot', loss.boot)], loss.restored or
            'An unpaired loss does not establish whether the link is still down.', changed=True)

    def _secondary_style(self):
        w, enabled, c = self.w, self.enabled, self.w.colors
        self.raw.setVisible(enabled)
        self._hardware_view()
        self.outage_summary.setVisible(enabled)
        w.outage_revision = -1
        self.show_tunnel()
        w.outage_table.setShowGrid(not enabled)
        w.hardware_title.setText('Device readings' if enabled else 'DRIVER / FIRMWARE / TRANSCEIVER')
        w.hardware_refresh.setText('Refresh' if enabled else 'Refresh hardware')
        w.hardware_export.setText('Export report' if enabled else 'Export diagnostic report')
        w.overview.set_trace(enabled)
        self.adapter_details.setVisible(enabled)
        for button, shape in ((w.hardware_refresh, 'refresh'), (w.hardware_export, 'export'),
                              (w.outage_export, 'export'), (w.event_export, 'export'),
                              (self.copy_event, 'copy')):
            button.setIcon(icon(shape, c.muted, 15) if enabled else QIcon())
        for title in (w.hardware_title, w.outage_title, w.event_title):
            title.setObjectName('traceTitle' if enabled else '')
        w.event_title.setText('Event history' if enabled else 'EVENT HISTORY')
        w.search.setMaximumWidth(16777215 if enabled else 210)
        w.event_bar.removeWidget(w.search)
        w.event_bar.insertWidget(0 if enabled else w.event_bar.count()-1, w.search, 1 if enabled else 0)
        w.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter if enabled else Qt.AlignmentFlag.AlignCenter)
        # Adding a column invalidates selectedRows() until the new column
        # is also selected. Preserve the record across a style preview.
        selected = w.table.selectionModel().selectedRows()
        w.table.setColumnCount(6 if enabled else 5)
        if enabled:
            w.table.setHorizontalHeaderLabels(['Local time', 'Severity', 'Source', 'Event', 'Details', 'Adapter'])
            h = w.table.horizontalHeader()
            h.moveSection(h.visualIndex(5), 1)
            h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        if selected:
            w.table.selectRow(selected[0].row())

    def _shortcuts(self):
        w = self.w
        self.shortcuts = []
        for key, action in [('Ctrl+M', lambda: self.set_compact(not self.compact)),
                            ('Ctrl+,', w.open_preferences), ('Ctrl+F', self.search),
                            ('F1', self.keys), ('Esc', self.dismiss)] + [
                (f'Alt+{i+1}', lambda index=i: self.go(index)) for i in range(w.tabs.count())]:
            shortcut = QShortcut(QKeySequence(key), w)
            shortcut.activated.connect(action)
            self.shortcuts.append(shortcut)
        copy = QShortcut(QKeySequence.StandardKey.Copy, w.table)
        copy.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy.activated.connect(self._copy_event)
        self.shortcuts.append(copy)

    def keys(self):
        QMessageBox.information(self.w, 'LinkWatch · Keyboard shortcuts',
            'Alt+1 through Alt+6    Open a dashboard section\n'
            'Ctrl+Tab / Ctrl+Shift+Tab    Next / previous section\n'
            'Ctrl+M    Compact monitor or full dashboard\n'
            'Ctrl+,    Preferences\nCtrl+F    Search events or live sockets\n'
            'Ctrl+C    Copy selected event or endpoint\n'
            '← / →    Inspect traffic samples with chart focus\n'
            '↑ / ↓    Move between table rows\nEsc    Close details or return to the dashboard\n'
            'F1    Keyboard shortcuts\nCtrl+Q    Quit monitoring')

    def go(self, index):
        if self.compact:
            self.set_compact(False)
        self.w.tabs.setCurrentIndex(index)

    def dismiss(self):
        w = self.w
        if self.compact:
            self.set_compact(False)
        elif w.tabs.currentWidget() is w.activity:
            view = w.activity.applications if w.activity.view == 2 else w.activity.table
            view.clearSelection()
        elif w.tabs.currentWidget() is w.events_page:
            w.table.clearSelection()
        elif w.tabs.currentWidget() is w.outages_page:
            w.outage_table.clearSelection()
        elif self.traffic.plot.hasFocus():
            self.traffic.plot._inspect(-1)

    def search(self):
        w = self.w
        if self.compact:
            self.set_compact(False)
        if w.tabs.currentWidget() is w.activity and w.activity.view != 3:
            field = w.activity.search
        else:
            w.tabs.setCurrentWidget(w.events_page)
            field = w.search
        field.setFocus()
        field.selectAll()

    def menu(self):
        w = self.w
        menu = QMenu(w)
        menu.addAction('Preferences…', w.open_preferences)
        menu.addAction('Select adapters…', lambda: w.open_preferences(adapters=True))
        menu.addAction('Compact monitor', lambda: self.set_compact(True))
        if w.tabs.currentWidget() is not w.general:
            menu.addAction('Hide live graph' if self.pin.isChecked() else 'Pin live graph', self.pin.click)
        menu.addSeparator()
        menu.addAction('Journal status', self.journal_info)
        menu.addAction('AppImage updates', w.updates.present)
        menu.addAction('Keyboard shortcuts', self.keys)
        menu.addAction('About LinkWatch', lambda: w.open_preferences(about=True))
        menu.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        menu.deleteLater()

    def journal_info(self):
        w = self.w
        box = QMessageBox(w)
        box.setWindowTitle('LinkWatch · Journal status')
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(w.journal_label.text())
        box.setInformativeText(w.status_detail.text())
        box.exec()

    def _explain(self):
        w = self.w
        if w.current.interface in w.tunnels:
            w.show_vpn_history()
        elif w.current.state == 'DOWN':
            w.tabs.setCurrentWidget(w.outages_page)
        elif w.low_speed:
            w.open_preferences(adapters=True)
        else:
            self.journal_info()

    def apply(self, enabled):
        w = self.w
        c = w.colors
        changed = self.enabled != enabled
        if self.compact and not enabled:
            self.set_compact(False)
        self.enabled = enabled
        w.banner.setVisible(not enabled)
        w.legacy_summary.setVisible(not enabled)
        w.general.legacy.setVisible(not enabled)
        self.home.setVisible(enabled)
        w.header.setObjectName('traceHeader' if enabled else 'legacyHeader')
        w.footer.setObjectName('traceFooter' if enabled else 'legacyFooter')
        w.tabs.setObjectName('traceTabs' if enabled else '')
        w.tabs.tabBar().setObjectName('traceNav' if enabled else '')
        w.focus_choice.setObjectName('traceFocus' if enabled else '')
        w.prefs.setObjectName('traceTool' if enabled else '')
        w.prefs.setIcon(icon('settings', c.muted, 19) if enabled else QIcon())
        w.prefs.setIconSize(QSize(19, 19))
        w.prefs.setText('' if enabled else 'Preferences')
        if enabled:
            w.prefs.setFixedSize(30, 30)
        else:
            w.prefs.setMinimumSize(0, 0)
            w.prefs.setMaximumSize(16777215, 16777215)
        w.adapter_title.setStyleSheet('font-size: 13px; color: ' + c.muted + ';' if enabled
                                      else 'font-size: 15px; font-weight: 600;')
        w.adapter_caption.setVisible(not enabled)
        w.focus_choice.setVisible(enabled or len(w.watches) > 1)
        w.header.layout().setContentsMargins(*( (14, 0, 14, 0) if enabled else (0, 0, 0, 0) ))
        w.header.layout().setSpacing(9 if enabled else 12)
        for item in self.header_widgets:
            item.setVisible(enabled)
        if enabled:
            self.clock_icon.setPixmap(icon('clock', c.muted, 14).pixmap(QSize(14, 14), w.devicePixelRatioF()))
            paint_tools(w, c)
        else:
            w.header.setMinimumHeight(0)
            w.header.setMaximumHeight(16777215)
        w.outer.setContentsMargins(*( (0, 0, 0, 0) if enabled else (20, 8, 20, 8) ))
        w.outer.setSpacing(0 if enabled else 7)
        self.journal.setVisible(enabled)
        self.frequency.setVisible(enabled)
        foot = w.footer.layout()
        foot.setSpacing(13 if enabled else 4)
        foot.setContentsMargins(*( (15, 2, 12, 2) if enabled else (0, 0, 0, 0) ))
        if changed:
            for position, item in enumerate((w.brand_credit, w.version_label)):
                foot.removeWidget(item)
                foot.insertWidget(-1 if enabled else 2+position, item)
        w.read_only.setText('Read-only' if enabled else '·  read-only monitoring')
        for shortcut in self.shortcuts:
            shortcut.setEnabled(enabled)
        for i, glyph in enumerate(GLYPHS):
            w.tabs.setTabIcon(i, icon(glyph, c.muted, 17, c.accent) if enabled else QIcon())
            w.tabs.setTabToolTip(i, PAGES[i].replace('&&', '&') if enabled else '')
        w.tabs.setIconSize(QSize(17, 17))
        w.activity.set_trace(enabled)
        self._secondary_style()
        self.traffic.set_appearance(c)
        self.traffic.set_mode(w.settings.trace_traffic_view, self.compact)
        self.revision = -1
        if w.watches:
            w._set_adapter_title()
            self._focus_icons()
        # A style change can coincide with an unchanged palette. Re-polish
        # the renamed controls so the new selectors apply immediately.
        for widget in (w.header, w.footer, w.tabs, w.tabs.tabBar(), w.focus_choice, w.prefs):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self.show_page()

    def set_density(self, dense):
        w = self.w
        self.recent.dense = dense
        sizes = ((w.table, 33, 28), (w.activity.table, 32, 25), (w.activity.usage.table, 32, 25),
                 (w.outage_table, 35, 30), (w.overview.table, 47, 30),
                 (self.recent.table, 35 if self.recent.height() < 275 else 41, 28))
        for table, trace, legacy in sizes:
            header = table.verticalHeader()
            height = (28 if table in (w.overview.table, self.recent.table) else 24) if dense else (
                trace if self.enabled else legacy)
            if header.defaultSectionSize() != height:
                header.setDefaultSectionSize(height)
        height = 24 if dense else 32 if self.enabled else 25
        w.activity.applications.setStyleSheet(f'QTreeView::item {{ min-height: {height}px; }}')

    def _focus_icons(self):
        w = self.w
        self.mini_focus.clear()
        for name in w.watches:
            self.mini_focus.addItem(name, name)
        self.mini_focus.setCurrentIndex(self.mini_focus.findData(w.settings.interface))
        self.glyphs = {}
        self._sync_icons()

    def _sync_icons(self):
        w = self.w
        for i, (name, watch) in enumerate(w.watches.items()):
            glyph = connection(watch, w.tunnels.get(name), w.colors)[0] if self.enabled else ''
            if self.glyphs.get(name) != glyph:
                self.glyphs[name] = glyph
                symbol = icon(glyph, w.colors.muted, 18) if glyph else QIcon()
                w.focus_choice.setItemIcon(i, symbol)
                self.mini_focus.setItemIcon(i, symbol)

    def reset(self):
        self.revision = -1
        self.rows = ()
        self.outages = ()
        self.metrics.reset()
        self.adapter_details.history_key = None
        self.inspector.scroll.verticalScrollBar().setValue(0)
        if self.w.watches:
            self._focus_icons()

    def show_page(self):
        w = self.w
        general = w.tabs.currentWidget() is w.general
        pinned = self.enabled and not self.compact and not general and self.pin.isChecked()
        self.pin.setVisible(self.enabled and not general)
        self.pin_holder.setVisible(pinned)
        container = self.mini if self.compact else self.pin_holder if pinned else self.home
        if self.traffic.parentWidget() is not container:
            if self.compact:
                self.mini.layout().insertWidget(2, self.traffic, 1)
            elif pinned:
                self.pin_holder.layout().addWidget(self.traffic)
            else:
                self.home.layout().insertWidget(1, self.traffic)
            self.traffic.show()
        self.fit()
        if self.enabled and w.watches:
            self.pin.present(w)
            if pinned or general or self.compact:
                self.traffic.present(w.focus, w.settings.interval, self.outages)
        elif not self.enabled:
            self.notice.hide()

    def fit(self):
        w = self.w
        small = w.width() < 1010
        short = w.height() < 760
        for i, name in enumerate(SHORT if self.enabled and small else PAGES):
            if w.tabs.tabText(i) != name:
                w.tabs.setTabText(i, name)
        if self.enabled:
            w.header.setFixedHeight(46 if short else 54)
            self.clock_icon.setVisible(not small)
            self.clock.setVisible(not small)
            self.pin.setFixedWidth(202 if small else 255)
            self.rail.setFixedHeight(52 if short else 65 if w.height() < 860 else 77)
            self.metrics.setFixedHeight(45 if short else 52)
            if self.compact:
                self.traffic.setMinimumHeight(140)
                self.traffic.setMaximumHeight(16777215)
            elif self.traffic.parentWidget() is self.pin_holder:
                self.traffic.setFixedHeight(max(154, min(230, round(w.height()*.23))))
            else:
                base = round(w.height()*.31) - 20 - (26 if self.notice.isVisible() else 0)
                self.traffic.setFixedHeight(max(162, min(410, base)))
            w.read_only.setVisible(not small)
        else:
            w.read_only.show()
        layout = (self.enabled, w.width() >= 1100, w.tabs.currentIndex())
        if layout == getattr(self, '_detail_layout', None):
            return
        self._detail_layout = layout
        if w.tabs.currentWidget() is w.events_page or not self.enabled:
            w.show_selected()
        if w.tabs.currentWidget() is w.outages_page or not self.enabled:
            selected = w.outage_table.selectionModel().selectedRows()
            self.outage_details(w.outage_rows[selected[0].row()] if selected else None)

    def set_compact(self, enabled):
        if not self.enabled or self.compact == enabled:
            return
        w = self.w
        if enabled:
            self.normal_geometry = w.normalGeometry()
            self.prior_state = w.windowState() & ~Qt.WindowState.WindowMinimized
            w.showNormal()
            w.setMinimumSize(390, 335)
        self.compact = enabled
        for item in (w.header, w.tabs, w.footer):
            item.setVisible(not enabled)
        self.mini.setVisible(enabled)
        self.notice.hide()
        self.traffic.set_mode(w.settings.trace_traffic_view, enabled)
        self.show_page()
        if enabled:
            w.resize(456, 424)
            self.back.setFocus()
        else:
            w.setMinimumSize(840, 680)
            # restoreGeometry constrains a large normal window to the screen
            # and can resize it even when the user has not moved the monitor.
            w.setGeometry(self.normal_geometry)
            w.setWindowState(self.prior_state)
            self.mini_button.setFocus()
        w.sync_activity()
        w.refresh()

    def _alert(self):
        w = self.w
        if w.current.interface in w.tunnels:
            tunnel = w.tunnels[w.current.interface]
            if tunnel.state in ('Disconnected', 'Interface down'):
                return f'{tunnel.title} · {tunnel.state}. Open tunnel history  →'
        elif w.current.state == 'DOWN':
            return 'Carrier down. Completed downtime only includes paired recoveries. Open stability  →'
        elif w.low_speed:
            return f'Link speed below the configured minimum of {w.settings.expected_speed:,} Mbps. Review adapter  →'
        if w.journal_state == 'unavailable':
            return 'Sampled mode · Kernel journal unavailable. Outage history may be incomplete. View status  →'
        return ''

    def present(self):
        w = self.w
        s = w.settings
        c = w.colors
        name = s.interface
        tunnel = w.tunnels.get(name)
        self._sync_icons()
        glyph, state, ink = connection(w.focus, tunnel, c)
        brand = mark(c, ink)
        self.brand.setIcon(brand)
        self.mini_mark.setPixmap(brand.pixmap(QSize(26, 26), w.devicePixelRatioF()))
        shown_state = 'Link ' + state.lower() if state in ('Up', 'Down') else state
        for label in (self.state, self.mini_state):
            badge(label, '▪  ' + shown_state, ink, c.panel)
            label.setToolTip(escape(w.metrics['link'][1].text()))
        self.clock.setText(clock(time.time()))
        self.frequency.setText(f'{len(w.watches)} monitored     Every {s.interval} s')
        status = {'live':'Journal live', 'checking':'Checking journal', 'unavailable':'Sampled mode'}[w.journal_state]
        self.journal.setText('●  ' + status)
        self.journal.setToolTip(escape(w.journal_label.text()))
        color = c.good if w.journal_state == 'live' else c.warn
        style = f'color: {color}; font-size: 11px;'
        if self.journal.styleSheet() != style:
            self.journal.setStyleSheet(style)
        is_home = w.tabs.currentWidget() is w.general
        notice = self._alert() if is_home and not self.compact else ''
        changed = self.notice.isHidden() == bool(notice)
        self.notice.setVisible(bool(notice))
        if notice:
            self.notice.setText(notice.replace('&', '&&'))
            style = f'color: {c.warn}; background: {tint(c.bg,c.warn,.07)}; border: 0; padding: 5px;'
            if self.notice.styleSheet() != style:
                self.notice.setStyleSheet(style)
        if changed:
            self.fit()
        if not is_home:
            self.pin.present(w)
            if w.tabs.currentWidget() is w.hardware_page and not self.raw.isChecked():
                self.hardware.present(w)
            elif w.tabs.currentWidget() is w.overview:
                self.adapter_details.present()
        if not (is_home or self.compact or self.pin.isChecked()):
            return
        revision = (w.store.revision, bool(tunnel))
        if self.revision != revision:
            self.revision = revision
            self.rows = w.store.query(name, w.boot, limit=40, settings=s)
            self.outages = () if tunnel else w.store.outages(name, w.boot, chronological=True)
            self.recent.present(self.rows, c)
        self.traffic.present(w.focus, s.interval, self.outages if not tunnel else ())
        multiple = len(w.watches) > 1
        if self.compact:
            self.speed.setText(w.metrics['speed'][0].text())
            self.mini_rail.setVisible(multiple)
            if multiple:
                self.mini_rail.present()
            if self.rows:
                event = self.rows[0]
                name = LABELS.get(event['kind'], event['kind'])
                self.latest.setText(f'{name}    ·    {clock(event["timestamp"])}'.replace('&', '&&'))
                self.latest.setToolTip(escape(event['message']))
            else:
                self.latest.setText('Open event log')
                self.latest.setToolTip('')
        elif is_home:
            self.rail.setVisible(multiple)
            if multiple:
                self.rail.present()
            self.metrics.present(w)
            self.inspector.present(w.adapter_title.text(), glyph, state, ink)

    def show_event(self, record_id=None):
        w = self.w
        if self.compact:
            self.set_compact(False)
        filters = (w.all_events, w.scope, w.severity, w.source, w.search)
        for control in filters:
            control.blockSignals(True)
        w.all_events.setChecked(False)
        for choice in (w.scope, w.severity, w.source):
            choice.setCurrentIndex(0)
        w.search.clear()
        for control in filters:
            control.blockSignals(False)
        w.table.clearSelection()
        if w.tabs.currentWidget() is w.events_page:
            w.refresh_table()
        else:
            w.tabs.setCurrentWidget(w.events_page)
        w.table.scrollToTop()
        for i, row in enumerate(w.displayed_rows):
            if row['id'] == record_id:
                w.table.selectRow(i)
                w.table.scrollToItem(w.table.item(i, 0))
                break
        w.table.setFocus()

    def _selected(self):
        indices = self.w.table.selectionModel().selectedRows()
        if indices:
            return self.w.displayed_rows[indices[0].row()]
        return None

    def format_event(self, item, row, column):
        c = self.w.colors
        if column == 0:
            item.setFont(mono())
            if self.w.scope.currentIndex() == 0 and time.localtime(row['timestamp'])[:3] == time.localtime()[:3]:
                item.setText(clock(row['timestamp']))
        elif column == 1:
            glyph, color = {'critical': ('lost', c.bad), 'warning': ('alert', c.warn)}.get(
                row['severity'], ('info', c.rx or c.accent))
            if row['kind'] in ('link_up', 'observed_up', 'vpn_restored', 'tunnel_up'):
                glyph, color = 'link', c.good
            item.setIcon(icon(glyph, color, 15))
        elif column == 4:
            item.setForeground(QColor(c.muted))
        elif column == 5:
            item.setFont(mono())

    def _copy_event(self):
        if self._selected():
            QApplication.clipboard().setText(self.w.detail.toPlainText())

    def event_details(self, row):
        if row is None or not self.enabled or self.w.width() < 1100:
            self.events.clear()
            return False
        name = LABELS.get(row['kind'], row['kind'])
        pair = (row['adapter'] == self.w.settings.interface and row['source'] == 'kernel'
                and row['kind'] in ('link_down', 'link_up'))
        self.open_pair.setVisible(pair)
        self.events.present(name, [('Local time', local_time(row['timestamp'])), ('Adapter', row['adapter']),
                                   ('Severity', row['severity'].capitalize()), ('Source', row['source']),
                                   ('Boot', row['boot'])], row['message'], changed=True)
        return True

    def _event_outage(self):
        row = self._selected()
        if row:
            for loss in self.w.store.outages(row['adapter'], row['boot']):
                if row['timestamp'] in (loss.start, loss.end):
                    self.show_outage(loss)
                    return
        QMessageBox.information(self.w, 'Outage history', 'This event has no corresponding retained outage.')

    def show_outage(self, loss):
        w = self.w
        if self.compact:
            self.set_compact(False)
        w.outage_scope.setCurrentIndex(2 if loss.boot == w.boot else 3)
        w.tabs.setCurrentWidget(w.outages_page)
        w.outage_table.clearSelection()
        for i, row in enumerate(w.outage_rows):
            if (row.boot, row.start) == (loss.boot, loss.start):
                w.outage_table.selectRow(i)
                w.outage_table.scrollToItem(w.outage_table.item(i, 0))
                w.outage_table.setFocus()
                break
