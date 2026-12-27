"""Trace layout for LinkWatch. The monitor, settings and tab identities are shared."""
from __future__ import annotations

from html import escape
import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QBoxLayout, QDialog,
    QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTableView, QTableWidget, QTableWidgetItem,
    QTreeView, QVBoxLayout, QWidget)

from . import traceaxi
from .appearance import (AXI_CONTROL_OFFSET, AXI_HOVER_OFFSET, AXI_OFFSET,
                         AXI_PANEL, AXI_RULE, appearance)
from .core import LABELS, duration, local_time
from .tracegraph import TraceTraffic, clock
from .tracepages import AdapterDetails, Facts, HardwareCards, OutageSummary
from .tracewidgets import AdapterTitle, Inspector, badge, icon, mark, mono, paint_tools, spark, text, tint, tool
from .trafficgraph import _readout
from .eventinfo import event_message

PAGES = ('General', 'Events', 'Outages && stability', 'Hardware diagnostics', 'Network activity', 'Adapters && VPN', 'Firewall')
SHORT = ('General', 'Events', 'Stability', 'Hardware', 'Activity', 'Adapters', 'Firewall')
GLYPHS = ('general', 'events', 'stability', 'hardware', 'activity', 'adapters', 'vpn')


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
        if c.ink:
            self._paint_outlined(p, c)
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.isChecked()
        tiny = self.height() < 44
        border = c.accent if self.hasFocus() else c.border
        bg = tint(c.panel, c.accent, .12) if active else c.card if self.underMouse() else c.panel
        p.setPen(QPen(QColor(border), 2 if self.hasFocus() else 1))
        p.setBrush(QColor(bg))
        w, h = self.width(), self.height()
        p.drawRoundedRect(QRectF(.5, .5, w-1, h-1), 4, 4)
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

    def _paint_outlined(self, p, c):
        active = self.isChecked()
        tiny = self.height() < 44
        hover = self.underMouse() and not self.isDown()
        lift = 3 if hover and not self.window().trace.reduce_motion else 0
        if tiny:
            r = self.rect().adjusted(0, 0, -AXI_CONTROL_OFFSET, -AXI_CONTROL_OFFSET)
            inner = traceaxi.block(p, r, c.selected if active else c.card if hover else c.panel, c.ink,
                                   offset=AXI_CONTROL_OFFSET if active or lift else 0)
            if self.hasFocus():
                p.setPen(QColor(c.fg))
                p.drawRect(r.adjusted(0, 0, -1, -1))
            x, y = inner.left()+10, inner.center().y()
            p.save()
            p.translate(x, y)
            p.rotate(45)
            traceaxi.block(p, QRect(-5, -5, 10, 10), self.ink, c.ink, AXI_RULE)
            p.restore()
            p.setFont(mono(11))
            p.setPen(QColor(c.on_selected if active else c.fg))
            area = inner.adjusted(21, 0, -3, 0)
            p.drawText(area, Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, area.width()))
            return

        # The card and its hit target stay put in the rail. Only its painted
        # face lifts. A selected glyph identifies focus independently of status.
        r = self.rect().adjusted(3, 3, -AXI_OFFSET-1, -AXI_OFFSET-1).translated(-lift, -lift)
        inner = traceaxi.block(p, r, c.card if hover else c.panel, c.ink, AXI_PANEL,
                               AXI_HOVER_OFFSET if lift else AXI_OFFSET)
        if self.hasFocus():
            p.setPen(QPen(QColor(c.accent), AXI_RULE))
            p.drawRect(inner.adjusted(1, 1, -1, -1))
        cx = inner.left() + (10 if inner.width() >= 230 else 5)
        cy = inner.y() + inner.height()//2
        size = 36 if inner.height() >= 49 else 30
        glyph = QRect(cx, cy-size//2, size, size)
        traceaxi.block(p, glyph, c.selected if active else c.bg, c.ink)
        inset = (size-20)//2
        icon(self.glyph, c.on_selected if active else c.muted, 20, axi=True).paint(
            p, glyph.adjusted(inset, inset, -inset, -inset))

        left = glyph.right() + 9
        room = inner.right()-left-5
        label = self.font()
        label.setPixelSize(14 if size > 30 else 13)
        label.setWeight(QFont.Weight.ExtraBold)
        p.setFont(label)
        p.setPen(QColor(c.fg))
        name = p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, room)
        width = p.fontMetrics().horizontalAdvance(name)
        p.drawText(left, cy-20, room, 20, Qt.AlignmentFlag.AlignVCenter, name)
        label.setPixelSize(10)
        p.setFont(label)
        status = p.fontMetrics().elidedText(self.state.upper(), Qt.TextElideMode.ElideRight, room-14)
        chip = QRect(left, cy, p.fontMetrics().horizontalAdvance(status)+14, 20)
        traceaxi.block(p, chip, self.ink if self.ink != c.muted else c.card, c.ink)
        p.setPen(QColor(c.ink if self.ink != c.muted else c.muted))
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, status)
        start = left + max(chip.width(), width) + 9
        right = inner.right()-9
        if right-start >= 91:
            p.setFont(mono(12))
            right -= 63
            for i, (glyph, ink) in enumerate((('rx', c.accent), ('tx', c.tx))):
                y = cy-19+i*19
                icon(glyph, ink, 14, axi=True).paint(p, right+4, y+2, 14, 14)
                p.setPen(QColor(ink))
                p.drawText(right+19, y, 44, 18, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           _rate_number(self.rates[i] if self.rates else None))
        spark(p, QRectF(start, cy-12, right-start, 24), self.series, c.accent if active else c.control, axi=True)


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
            card.clicked.connect(lambda checked=False, item=card: self._focus(item))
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


class HistoryModel(QAbstractTableModel):
    """Keep the original result rows and only format cells Qt asks for."""

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADINGS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADINGS[section]


class OutageModel(HistoryModel):
    HEADINGS = ('Link lost (local)', 'Restored (local)', 'Duration', 'Boot', 'Recovery')

    def replace(self, rows, boot):
        self.beginResetModel()
        self.rows, self.boot = rows, boot
        self.endResetModel()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows) or role not in (
                Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        row, column = self.rows[index.row()], index.column()
        if column == 0:
            text = local_time(row.start)
        elif column == 1:
            text = local_time(row.end) if row.end is not None else 'No paired recovery'
        elif column == 2:
            text = duration(row.seconds)
        elif column == 3:
            text = 'Current' if row.boot == self.boot else row.boot[:8]
        else:
            text = row.restored or 'Unpaired (not assumed active)'
        return text if role == Qt.ItemDataRole.DisplayRole else '<span>' + escape(text) + '</span>'


class EventModel(HistoryModel):
    """One query result for both layouts. Format only cells requested by Qt."""

    HEADINGS = ('Local time', 'Severity', 'Source', 'Event', 'Details', 'Adapter')
    SOURCES = {'kernel': 'Kernel', 'sysfs': 'Sampled', 'monitor': 'Monitor', 'ethtool': 'Hardware',
               'lldp': 'LLDP', 'vpn': 'VPN'}

    def __init__(self, parent):
        super().__init__(parent)
        self.fixed = mono()

    def replace(self, rows, colors, trace, combined, today):
        self.beginResetModel()
        self.rows = rows
        self.colors, self.trace, self.combined, self.today = colors, trace, combined, today
        self.inks = {'critical': QColor(colors.bad), 'warning': QColor(colors.warn), 'info': QColor(colors.muted)}
        self.endResetModel()

    def _text(self, row, column):
        if column == 0:
            stamp = row['timestamp']
            return clock(stamp) if self.today and time.localtime(stamp)[:3] == self.today else local_time(stamp)
        if column == 1:
            return row['severity'].capitalize() if self.trace else row['severity'].upper()
        if column == 2:
            return self.SOURCES.get(row['source'], row['source'])
        if column == 3:
            return LABELS.get(row['kind'], row['kind'])
        if column == 4:
            message = event_message(row)
            return f'{row["adapter"]}  ·  {message}' if self.combined and not self.trace else message
        return row['adapter']

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        row, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(row, column)
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = event_message(row, details=True) if column == 4 else self._text(row, column)
            return '<span>' + escape(tip).replace('\n', '<br>') + '</span>'
        if role == Qt.ItemDataRole.ForegroundRole:
            if column == 1:
                return self.inks.get(row['severity'])
            if column == 4 and self.trace:
                return self.inks['info']
        if self.trace:
            if role == Qt.ItemDataRole.FontRole and column in (0, 5):
                return self.fixed
            if role == Qt.ItemDataRole.DecorationRole and column == 1:
                c = self.colors
                glyph, color = {'critical': ('lost', c.bad), 'warning': ('alert', c.warn)}.get(
                    row['severity'], ('info', c.meta or c.rx or c.accent))
                if row['kind'] in ('link_up', 'observed_up', 'vpn_restored', 'tunnel_up'):
                    glyph, color = 'link', c.good
                return icon(glyph, color, 15, axi=bool(c.ink))
        return None


class RecentEvents(traceaxi.TracePanel):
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
                glyph, ink = 'info', c.meta or c.rx or c.accent
            name = LABELS.get(kind, kind)
            tip = f'<span>{escape(local_time(row["timestamp"]))} · {escape(row["source"])}<br>{escape(event_message(row, details=True)).replace(chr(10), "<br>")}</span>'
            for j, value in enumerate((clock(row['timestamp']), name, event_message(row).replace('\n', ' '), '')):
                item = QTableWidgetItem(value)
                item.setToolTip(tip)
                if j == 0:
                    item.setFont(mono(12))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if j == 1:
                    item.setIcon(icon(glyph, ink, 16, axi=bool(c.ink)))
                else:
                    item.setForeground(QColor(c.muted))
                if j == 3:
                    item.setIcon(icon('right', c.muted, 14, axi=bool(c.ink)))
                self.table.setItem(i, j, item)
        self.table.setUpdatesEnabled(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        small = self.width() < 620
        self.table.setColumnWidth(0, 78 if small else 91)
        self.table.setColumnWidth(1, 170 if small else 220)
        self.table.verticalHeader().setDefaultSectionSize(28 if self.dense else 35 if self.height() < 275 else 41)


class LinkInspector(traceaxi.TracePanel):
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
        self.heading = text('Link inspector', 'traceTitle', stretch=True)
        self.heading.setAccessibleName('Link inspector')
        head.addWidget(self.heading, 1)
        self.copy = tool('copy', 'Copy network details', window.general.copy_details)
        self.reload = tool('refresh', 'Refresh network details', window.refresh_network)
        self.expand = tool('expand', 'Open complete link details', self.show_details)
        self.wifi = tool('wifi', 'Open Wi-Fi networks', window.general.wifi.click)
        self.router = tool('router', 'Open router administration', window.general.router.click)
        self.edit_ip = tool('ip', 'Edit IP settings', window.general.edit_ip.click)
        for b in (self.wifi, self.router, self.edit_ip, self.copy, self.reload, self.expand):
            head.addWidget(b)
        self.router.setEnabled(False)
        self.edit_ip.setEnabled(False)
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
        contents = traceaxi.Readout()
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

    def set_outlined(self, enabled):
        contents = self.scroll.widget()
        contents.line = self.w.colors.border if enabled else ''
        contents.layout().setVerticalSpacing(AXI_RULE if enabled else 0)
        contents.update()
        self._fit_rows(self.height())

    def sync_fields(self):
        g = self.w.general
        self.copy.setEnabled(g.copy.isEnabled())
        for button, source in ((self.router, g.router), (self.edit_ip, g.edit_ip)):
            button.setEnabled(source.isEnabled())
            button.setToolTip(escape(source.toolTip()))
        self.status.setText(g.status.text())
        self.reload.setToolTip('Refresh network details · ' + escape(g.status.text()))
        for name, value in g.fields.items():
            self.fields[name].setText(value.text())
        if self.report is not None:
            self._write_report()

    def present(self, name, glyph, state, ink):
        w = self.w
        self.name.setText(name)
        self.symbol.setPixmap(icon(glyph, w.colors.fg, 18, axi=bool(w.colors.ink)).pixmap(QSize(18, 18), self.devicePixelRatioF()))
        badge(self.state, state, ink, w.colors)
        s = w.current
        self.fields['Interface'].setText(s.interface)
        self.fields['Link speed'].setText(w.metrics['speed'][0].text() if s.interface not in w.tunnels else '—')
        self.fields['Driver'].setText(s.driver or w.hardware.info.get('driver') or '—')
        if self.report is not None:
            self._write_report()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rows(event.size().height())
        width = event.size().width() - 219
        self.heading.setText('Link inspector' if width >= self.heading.fontMetrics().horizontalAdvance('Link inspector')
                             else 'Link')

    def _fit_rows(self, height):
        if self.scroll.widget().line:
            # Prefer the last resolver row to a duplicate of the adapter
            # name and status from the header on shorter dashboards.
            count = len(self.fields)
            identity = height >= 110 + count * (18+AXI_RULE)
            space = height - (110 if identity else 80)
            row_height = min(23, max(18, space//count-AXI_RULE))
        else:
            identity = height >= 294
            row_height = 21 if height >= 325 else 18
        for value in self.fields.values():
            value.setMinimumHeight(row_height)
        for i in range(self.identity.count()):
            widget = self.identity.itemAt(i).widget()
            if widget:
                widget.setVisible(identity)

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


class Metrics(traceaxi.TracePanel):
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
        self.outlined = self.stacked = False

    def set_outlined(self, enabled):
        if self.outlined == enabled:
            return
        self.outlined = enabled
        layout = self.layout()
        layout.setContentsMargins(*((8, 5, 8, 5) if enabled else (0, 8, 0, 8)))
        layout.setSpacing(8 if enabled else 0)
        for item in self.findChildren(QFrame, 'traceRule'):
            item.setVisible(not enabled)
        for _, _, button in self.items:
            button.setObjectName('traceStat' if enabled else 'traceLink')

    def fit(self, w, short):
        self.setFixedHeight((56 if short else 74) if self.outlined else 45 if short else 52)
        stacked = self.outlined and not short
        if self.stacked == stacked:
            return
        self.stacked = stacked
        for caption, number, button in self.items:
            line = button.layout()
            if self.stacked:
                line.setDirection(QBoxLayout.Direction.BottomToTop)
                line.setSpacing(0)
                line.setStretch(0, 0)
            else:
                line.setDirection(QBoxLayout.Direction.LeftToRight)
                line.setSpacing(5)
                line.setStretch(0, 1)
        if w.watches:
            self.present(w)

    def present(self, w):
        name = w.settings.interface
        tunnel = w.tunnels.get(name)
        if not tunnel:
            sample = w.uptime_for(1)
            if sample is None:
                uptime = ('—', w.uptime_status)
            else:
                up, down, unknown = sample
                known = up + down
                uptime = (f'{up/known:.2%}' if known else '—',
                          f'24 h sampled uptime · {duration(known)} known · {duration(unknown)} ambiguous. '
                          'Gaps and transitions are excluded.')
        values = {k: (v.text(), detail.text()) for k, (v, detail) in w.metrics.items()}
        titles = ('Negotiated', 'Sampled uptime', 'Kernel losses', 'Downtime')
        if tunnel:
            titles = ('Handshake' if tunnel.protocol == 'WireGuard' else 'Interface',
                      'Protocol', 'Interruptions', 'Downtime')
        data = [values['speed'], (tunnel.protocol, tunnel.evidence) if tunnel else uptime,
                values['outages'], values['downtime']]
        small = (w.width() if self.outlined else self.width()) < 1010
        for (caption, number, button), title, (value, note) in zip(self.items, titles, data):
            label = title.upper() if self.stacked else title
            if caption.text() != label:
                caption.setText(label)
            button.setToolTip(f'<span>{escape(f"{title} · {value} · {note}")}<br>'
                              f'{button.accessibleDescription()}</span>')
            button.setAccessibleName(f'{title} · {value}')
            number.setText(value)
            number.setAccessibleName(f'{title} · {value}')
            gap = 8 if small else 12 if self.outlined else 17
            button.layout().setContentsMargins(gap, 0, gap, 0)
            px = 12 if small and len(value) > 8 else 14 if small else 16
            if self.stacked:
                px = 19 if small else 21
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
        if c.ink:
            traceaxi.block(p, self.rect(), c.card if self.isChecked() else c.bg,
                           c.accent if self.hasFocus() or self.isChecked() else c.border if self.underMouse() else c.ink)
        elif self.hasFocus() or self.underMouse() or self.isChecked():
            p.setPen(QPen(QColor(c.accent if self.hasFocus() else c.border)))
            p.setBrush(QColor(c.card))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 3, 3)
        if self.width() < 235:
            spark(p, QRectF(7, 6, self.width()-36, 20), self.values, c.rx or c.accent, axi=bool(c.ink))
            icon('pin', c.accent if self.isChecked() else c.muted, axi=bool(c.ink)).paint(p, self.width()-22, 7, 16, 16)
            p.end()
            return
        spark(p, QRectF(7, 6, self.width()-207, 20), self.values, c.rx or c.accent, axi=bool(c.ink))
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
        icon('pin', c.accent if self.isChecked() else c.muted, axi=bool(c.ink)).paint(p, self.width()-22, 7, 16, 16)
        p.end()


class TraceDashboard(QObject):
    """Switch presentation without replacing a sampler, tab, controller or updater."""
    reduce_motion = False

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
        self._markers = {view: traceaxi.RowMarker(view) for view in w.tabs.findChildren(QAbstractItemView)
                         if isinstance(view, (QTableView, QTreeView)) and view.itemDelegateForColumn(0) is None}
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
        self.rate_corner = QWidget()
        corner = QHBoxLayout(self.rate_corner)
        corner.setContentsMargins(0, 0, 14, 4)
        corner.addWidget(self.pin)
        w.tabs.setCornerWidget(self.rate_corner, Qt.Corner.TopRightCorner)
        self.clock = text('', 'traceTime')
        self.clock_icon = QLabel()
        self.mini_button = tool('mini', 'Compact monitor (Ctrl+M)', lambda: self.set_compact(True))
        for item in (self.clock_icon, self.clock, self.mini_button):
            bar.insertWidget(bar.indexOf(w.prefs), item)
        self.more = tool('more', 'More options', self.menu)
        bar.addWidget(self.more)
        # Let show_page and fit own the pin and clock. Briefly showing both
        # on theme changes can leave the scroll area measuring a wide header.
        self.header_widgets = (self.brand, self.divider, self.state, self.mini_button, self.more)

    def _footer(self):
        w = self.w
        foot = w.footer.layout()
        w.read_only.setObjectName('traceReadOnly')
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
        self.mini.setObjectName('traceMini')
        self.mini.hide()
        w.outer.addWidget(self.mini, 1)
        panel = QVBoxLayout(self.mini)
        panel.setContentsMargins(13, 9, 13, 12)
        panel.setSpacing(7)
        head = QHBoxLayout()
        self.mini_mark = QLabel()
        head.addWidget(self.mini_mark)
        self.mini_title = AdapterTitle()
        self.mini_title.setObjectName('traceHeading')
        self.mini_title.setStyleSheet('')
        self.mini_title.setText('LinkWatch')
        head.addWidget(self.mini_title, 1)
        self.back = tool('expand', 'Return to dashboard (Ctrl+M)', lambda: self.set_compact(False))
        head.addWidget(self.back)
        panel.addLayout(head)
        focus = QHBoxLayout()
        self.mini_focus = traceaxi.TraceChoice()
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
        w.outage_reset.sync(visible=not tunnel)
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
            button.setIcon(icon(shape, c.muted, 15, axi=bool(c.ink)) if enabled else QIcon())
        w.event_title.setText('Event history' if enabled else 'EVENT HISTORY')
        w.search.setMaximumWidth(16777215 if enabled else 210)
        w.event_bar.removeWidget(w.search)
        w.event_bar.insertWidget(0 if enabled else w.event_bar.count()-1, w.search, 1 if enabled else 0)
        w.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter if enabled else Qt.AlignmentFlag.AlignCenter)
        w.table.setColumnHidden(5, not enabled)

    def _shortcuts(self):
        w = self.w
        self.shortcuts = []
        for key, action in [('Ctrl+M', lambda: self.set_compact(not self.compact)),
                            ('Ctrl+,', w.open_preferences), ('Ctrl+F', self.search),
                            ('F1', self.keys), ('Esc', self.dismiss)] + [
                (f'Alt+{i+1}', lambda index=i: self.go(index)) for i in range(len(PAGES))]:
            shortcut = QShortcut(QKeySequence(key), w)
            shortcut.activated.connect(action)
            self.shortcuts.append(shortcut)
        copy = QShortcut(QKeySequence.StandardKey.Copy, w.table)
        copy.setContext(Qt.ShortcutContext.WidgetShortcut)
        copy.activated.connect(self._copy_event)
        self.shortcuts.append(copy)

    def keys(self):
        QMessageBox.information(self.w, 'LinkWatch · Keyboard shortcuts',
            f'Alt+1 through Alt+{self.w.tabs.count()}    Open a dashboard section\n'
            'Ctrl+Tab / Ctrl+Shift+Tab    Next / previous section\n'
            'Ctrl+M    Compact monitor or full dashboard\n'
            'Ctrl+,    Preferences\nCtrl+F    Search events, sockets or firewall entries\n'
            'Ctrl+C    Copy selected event or endpoint\n'
            '← / →    Inspect traffic samples with chart focus\n'
            '↑ / ↓    Move between table rows\nEsc    Close details or return to the dashboard\n'
            'F1    Keyboard shortcuts\nCtrl+Q    Quit monitoring')

    def go(self, index):
        if index >= self.w.tabs.count():
            return
        if self.compact:
            self.set_compact(False)
        self.w.tabs.setCurrentIndex(index)

    def dismiss(self):
        w = self.w
        if self.compact:
            self.set_compact(False)
        elif w.tabs.currentWidget() is w.activity:
            view = (w.activity.usage.table if w.activity.view == 3 else
                    w.activity.applications if w.activity.view == 2 else w.activity.table)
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
        if w.tabs.currentWidget() is w.firewall_page:
            field = w.firewall_page.search
        elif w.tabs.currentWidget() is w.activity and w.activity.view != 3:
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
        menu.addAction('Wi-Fi networks…', lambda: w.open_wifi())
        w.list_menu(menu)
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

    def prepare_style(self, enabled, theme):
        """Set selectors before Qt resolves styles for these widgets and their children."""
        w = self.w
        c = w.colors
        if self.compact and not enabled:
            self.set_compact(False)
        w.header.setObjectName('traceHeader' if enabled else 'legacyHeader')
        w.footer.setObjectName('traceFooter' if enabled else 'legacyFooter')
        w.tabs.setObjectName('traceTabs' if enabled else '')
        w.tabs.tabBar().setObjectName('traceNav' if enabled else '')
        w.tabs.tabBar().setProperty('extended', w.tabs.count() > 6)
        w.focus_choice.setObjectName('traceFocus' if enabled else '')
        w.prefs.setObjectName('traceTool' if enabled else '')
        for title in (w.hardware_title, w.outage_title, w.event_title):
            title.setObjectName('traceTitle' if enabled else '')
        city = c.panel if enabled and theme == 'Skyline' else ''
        w.adapter_title.skyline = self.mini_title.skyline = city
        axi = enabled and bool(c.ink)
        w.outage_chart.outlined = axi
        self.metrics.set_outlined(axi)
        w.tabs.tabBar().axi = c if axi else None
        for view, marker in self._markers.items():
            marker.edge = c.accent
            view.setItemDelegateForColumn(0, marker if axi else None)
        for choice in (*w.findChildren(traceaxi.TraceChoice), *w.findChildren(traceaxi.TraceDate)):
            choice.caret = c.accent if axi else ''
        for panel in w.findChildren(traceaxi.TracePanel):
            nested = panel.parentWidget().objectName() in ('activityPane', 'panel', 'tracePage', 'traceGap')
            panel.ground = (c.panel if nested else c.bg) if axi else ''

    def firewall_count(self):
        w = self.w
        if w.tabs.indexOf(w.firewall_page) >= 0:
            self.fit()

    def access_label(self):
        w = self.w
        axi = self.enabled and bool(w.colors.ink)
        if getattr(w.link_dialog, 'mutating', False):
            label = 'Changing IP settings'
        elif w.wifi_window and w.wifi_window.mutating:
            label = 'Changing Wi-Fi'
        elif w.firewall_page.writing:
            label = 'Applying firewall change'
        elif w.firewall_page.authorized:
            label = 'Firewall admin'
        else:
            label = 'Read-only' if self.enabled else '·  read-only monitoring'
        w.read_only.setText(label.upper() if axi else label)

    def apply(self, enabled):
        w = self.w
        c = w.colors
        changed = self.enabled != enabled
        self.enabled = enabled
        axi = enabled and bool(c.ink)
        self.brand.setIconSize(QSize(39, 39) if axi else QSize(29, 29))
        self.divider.setFixedWidth(AXI_RULE if axi else 1)
        self.inspector.set_outlined(axi)
        self.home.layout().setSpacing(7 if axi else 10)
        self.recent.open_log.setText('OPEN LOG  →' if axi else 'Open log  →')
        w.banner.setVisible(not enabled)
        w.legacy_summary.setVisible(not enabled and w.tabs.currentWidget() is not w.firewall_page)
        w.general.legacy.setVisible(not enabled)
        self.home.setVisible(enabled)
        w.prefs.setIcon(icon('settings', c.muted, 19, axi=bool(c.ink)) if enabled else QIcon())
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
            self.clock_icon.setPixmap(icon('clock', c.muted, 14, axi=bool(c.ink)).pixmap(QSize(14, 14), w.devicePixelRatioF()))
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
            # Trace puts the credit at the far right. Legacy keeps its original footer.
            links = (w.version_label, w.brand_credit) if enabled else (w.brand_credit, w.version_label)
            for position, item in enumerate(links):
                foot.removeWidget(item)
                foot.insertWidget(-1 if enabled else 2+position, item)
            QWidget.setTabOrder(*links)
        self.access_label()
        for shortcut in self.shortcuts:
            shortcut.setEnabled(enabled and (shortcut.key() != QKeySequence('Alt+7') or w.tabs.count() == 7))
        for i, glyph in enumerate(GLYPHS[:w.tabs.count()]):
            w.tabs.setTabIcon(i, icon(glyph, c.muted, 17, c.highlight_ink or c.accent, axi=bool(c.ink)) if enabled else QIcon())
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
        self.show_page()

    def update_motion(self):
        w = self.w
        if not (self.enabled and w.colors.ink):
            return
        reduced = not w.brand_credit.allows_motion()
        if self.reduce_motion == reduced:
            return
        self.reduce_motion = reduced
        for bar in (w.tabs.tabBar(), self.traffic.scopes):
            bar.reduce_motion = reduced
            bar.update()
        body = w.tabs.parentWidget()
        body.setProperty('reduceMotion', reduced)
        for button in body.findChildren(QPushButton):
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()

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
                symbol = icon(glyph, w.colors.muted, 18, axi=bool(w.colors.ink)) if glyph else QIcon()
                w.focus_choice.setItemIcon(i, symbol)
                self.mini_focus.setItemIcon(i, symbol)

    def reset(self):
        self.revision = -1
        self.rows = ()
        self.outages = ()
        self.adapter_details.history_key = None
        self.inspector.scroll.verticalScrollBar().setValue(0)
        if self.w.watches:
            self._focus_icons()

    def show_page(self):
        w = self.w
        w.legacy_summary.setVisible(not self.enabled and w.tabs.currentWidget() is not w.firewall_page)
        general = w.tabs.currentWidget() is w.general
        pinned = self.enabled and not self.compact and not general and self.pin.isChecked()
        self.pin.setVisible(self.enabled and not general and not self.compact)
        self.rate_corner.setVisible(self.enabled and not general and not self.compact)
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
        axi = self.enabled and bool(w.colors.ink)
        small = w.width() < 1010
        count = w.tabs.count()
        total = len(w.firewall_page.watch.history)
        label = f'Firewall · {total}' if total else 'Firewall'
        captions = (*PAGES[:-1], label)[:count]
        show_rates = self.enabled and not self.compact and w.tabs.currentWidget() is not w.general
        bar = w.tabs.tabBar()
        room = w.width() - 38
        # Include the space for restoring the usual icons when resizing back up.
        restore = (17 - bar.iconSize().width()) * count if self.enabled else 0
        # Allow for Qt rounding each tab separately. Leave a little headroom
        # before expanding so repeated layouts at the threshold stay stable.
        expand = 14 if bar.tabText(3) == SHORT[3] else 0
        narrow_tabs = small or room < bar.full_width(captions) + restore + expand + (106 if show_rates else 0)
        short = w.height() < 760
        if (self.enabled or count > 6) and narrow_tabs:
            captions = (*SHORT[:-1], label)[:count]
        for i, name in enumerate(captions):
            if w.tabs.tabText(i) != name:
                w.tabs.setTabText(i, name)
        # Platform fonts differ. Keep the text and the alert count before
        # reserving space for decorative icons on a crowded tab strip.
        if self.enabled and not self.compact:
            spare = room - bar.sizeHint().width() - restore - (72 if show_rates else 0)
            size = 17 if spare >= 0 else 13 if spare >= -4 * count else 0
            if bar.iconSize().width() != size:
                w.tabs.setIconSize(QSize(size, size))
        # QTabWidget reserves its corner's size hint even when it is hidden.
        width = min(255, max(58, room - bar.sizeHint().width())) if show_rates else 0
        self.pin.setFixedWidth(width)
        self.rate_corner.setFixedWidth(width + 14 if show_rates else 0)
        self.rate_corner.layout().setContentsMargins(0, 0, 14, 7 if axi else 4)
        self.clock_icon.setVisible(self.enabled and not small)
        self.clock.setVisible(self.enabled and not small)
        if self.enabled:
            w.header.setFixedHeight(46 if short else 54)
            rail_height = 52 if short else 65 if w.height() < 860 else 77
            self.rail.setFixedHeight(max(62, rail_height) if axi else rail_height)
            self.metrics.fit(w, short or (axi and w.height() < 810))
            if self.compact:
                self.traffic.setMinimumHeight(140)
                self.traffic.setMaximumHeight(16777215)
            elif self.traffic.parentWidget() is self.pin_holder:
                self.traffic.setFixedHeight(max(154, min(230, round(w.height()*.23))))
            else:
                base = round(w.height()*.31) - 20 - (26 if self.notice.isVisible() else 0)
                if axi:
                    # Retain the inspector rows when the stat tiles gain a
                    # second line, without shrinking wide maximised charts.
                    base -= min(34, max(0, (1040-w.height())//4))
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
            badge(label, shown_state if c.ink else '▪  ' + shown_state, ink, c)
            label.setToolTip(escape(w.metrics['link'][1].text()))
        self.clock.setText(clock(time.time()))
        self.frequency.setText(f'{len(w.watches)} monitored     Every {s.interval} s')
        status = {'live':'Journal live', 'checking':'Checking journal', 'unavailable':'Sampled mode'}[w.journal_state]
        self.journal.setText(status.upper() if c.ink else '●  ' + status)
        self.journal.setToolTip(escape(w.journal_label.text()))
        color = c.good if w.journal_state == 'live' else c.warn
        style = traceaxi.chip(c, color) if c.ink else f'color: {color}; font-size: 11px;'
        if self.journal.styleSheet() != style:
            self.journal.setStyleSheet(style)
        is_home = w.tabs.currentWidget() is w.general
        notice = self._alert() if is_home and not self.compact else ''
        changed = self.notice.isHidden() == bool(notice)
        self.notice.setVisible(bool(notice))
        if notice:
            self.notice.setText(notice.replace('&', '&&'))
            if c.ink:
                style = (f'color: {c.warn}; background: {c.panel}; border: {AXI_PANEL}px solid {c.ink}; '
                         'padding: 4px; font-weight: 750;')
            else:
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
        w.event_reset.clear()
        w.table.clearSelection()
        w.history_delay.stop()
        if w.tabs.currentWidget() is w.events_page:
            w.refresh_table()
        else:
            w.tabs.setCurrentWidget(w.events_page)
        w.table.scrollToTop()
        for i, row in enumerate(w.displayed_rows):
            if row['id'] == record_id:
                w.table.selectRow(i)
                w.table.scrollTo(w.event_model.index(i, 0))
                break
        w.table.setFocus()

    def _selected(self):
        indices = self.w.table.selectionModel().selectedRows()
        if indices:
            return self.w.displayed_rows[indices[0].row()]
        return None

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
                                   ('Boot', row['boot'])], event_message(row, details=True), changed=True)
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
                w.outage_table.scrollTo(w.outage_model.index(i, 0))
                w.outage_table.setFocus()
                break
