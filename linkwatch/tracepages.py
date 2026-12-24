"""Trace readouts for hardware, link stability and adapter comparison."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QPushButton, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget)

from .core import duration, local_time
from .hardware import SUMMARY
from .controls import FilterReset
from .traceaxi import TracePanel
from .tracewidgets import icon, mono, spark, status_color, text
from .tracegraph import clock


class Facts(TracePanel):
    """A scrollable two-column card. Never force the window to fit a device name."""
    def __init__(self, caption, glyph):
        super().__init__()
        self.setObjectName('traceCard')
        self.glyph = glyph
        box = QVBoxLayout(self)
        box.setContentsMargins(11, 5, 11, 6)
        box.setSpacing(4)
        self.head = QHBoxLayout()
        self.symbol = QLabel()
        self.title = text(caption, 'traceTitle')
        self.head.addWidget(self.symbol)
        self.head.addWidget(self.title)
        self.head.addStretch()
        box.addLayout(self.head)
        self.table = t = QTableWidget(0, 2)
        t.setObjectName('traceFacts')
        t.setAccessibleName(caption)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.setMinimumHeight(48)
        t.horizontalHeader().hide()
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().hide()
        t.verticalHeader().setMinimumSectionSize(20)
        t.verticalHeader().setDefaultSectionSize(29)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(t, 1)
        self.last = None

    def present(self, pairs, c):
        if self.last == (pairs, c):
            return
        self.last = (pairs, c)
        self.symbol.setPixmap(icon(self.glyph, c.accent, 17, axi=bool(c.ink)).pixmap(QSize(17, 17), self.devicePixelRatioF()))
        self.table.setRowCount(len(pairs))
        for i, pair in enumerate(pairs):
            for j, value in enumerate(pair):
                value = str(value) if value is not None and value != '' else '—'
                cell = self.table.item(i, j)
                if not cell:
                    cell = QTableWidgetItem()
                    if j:
                        cell.setFont(mono(12))
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(i, j, cell)
                color = c.fg if j else c.muted
                if j and pair[0] in ('State', 'Status', 'LLDP', 'Transceiver'):
                    color = c.state_ink(value)
                cell.setForeground(QColor(color))
                cell.setText(value)
                cell.setToolTip(escape(value))


class HardwareCards(QWidget):
    """Readable live summary, plus the existing complete copyable driver report."""
    def __init__(self):
        super().__init__()
        self.setObjectName('traceGap')
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setSpacing(9)
        self.device = Facts('Device', 'hardware')
        self.link = Facts('Link', 'ethernet')
        self.counters = Facts('Counters', 'activity')
        self.module = Facts('Neighbour and module', 'adapters')
        for i, card in enumerate((self.device, self.link, self.counters, self.module)):
            grid.addWidget(card, *divmod(i, 2))
        self.search = QLineEdit()
        self.search.setPlaceholderText('Filter counters…')
        self.search.setAccessibleName('Filter hardware counters')
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(210)
        self.search.setMinimumWidth(80)
        self.filter_reset = FilterReset(self._filter, ('Counters', self.search))
        self.counters.head.addWidget(self.filter_reset)
        self.counters.head.addWidget(self.search)
        self.search.textChanged.connect(self._filter)
        self.data = ()
        self.data_source = None
        self.colors = None
        self.note = text('Counters are cumulative. A dash means the reading is unavailable. '
                         'Use Events to see observed changes.', 'traceSub', stretch=True)
        self.note.setMinimumHeight(19)
        grid.addWidget(self.note, 2, 0, 1, 2)

    def _filter(self):
        if self.colors:
            query = self.search.text().casefold().strip()
            rows = [(k, f'{v:,}') for k, v in self.data if query in k.casefold()]
            self.counters.present(rows or [('No matching counters' if query else 'No counters available', '—')], self.colors)

    def present(self, w):
        c, s, hw = w.colors, w.current, w.hardware
        recolor = self.colors != c
        self.colors = c
        missing = s.state == 'MISSING'
        info = {} if missing else hw.info
        tunnel = w.tunnels.get(s.interface)
        self.device.present([('Adapter', w.adapter_title.text()), ('Interface', s.interface),
             ('Driver', s.driver or info.get('driver')), ('Driver version', s.driver_version or info.get('version')),
             ('Firmware', info.get('firmware-version')), ('Bus', info.get('bus-info') or s.pci),
             ('USB ID', info.get('USB ID')), ('USB bus speed', info.get('USB bus speed'))], c)
        self.link.present([('State', tunnel.state if tunnel else s.state),
             ('Protocol' if tunnel else 'Type', tunnel.protocol if tunnel else 'Wi-Fi' if s.wireless else
              'Ethernet' if w.focus.physical else 'Virtual'),
             ('Speed', '—' if tunnel else w.metrics['speed'][0].text()), ('Duplex', s.duplex),
             ('MTU', s.mtu), ('Last result', local_time(hw.timestamp) if hw.status and not missing else None)], c)
        data = {} if missing else hw.stats or s.counters
        self.counters.title.setText('Driver counters' if hw.stats and not missing else 'Linux counters')
        if data is not self.data_source or recolor:
            self.data_source = data
            self.data = tuple((k, data[k]) for k in dict.fromkeys((*SUMMARY, *sorted(data))) if k in data)
            self._filter()
        if tunnel:
            title = 'Tunnel'
            module = [('Service', tunnel.title), ('Detection', tunnel.evidence), ('Status', tunnel.state),
                      ('Handshake', tunnel.handshake_text()), ('Evidence', tunnel.reason)]
        else:
            title = 'Wireless' if s.wireless else 'Neighbour and module'
            if s.wireless:
                module = [('Interface', s.interface), ('Driver', s.driver), ('Reference', w.metrics['speed'][1].text())]
            else:
                peer = None if missing else w.focus.last_neighbor
                module = [('LLDP', w.focus.neighbor_status if not missing else '—'),
                          ('Last neighbour', peer['summary'] if peer else None),
                          ('Last seen', local_time(peer['timestamp']) if peer else None),
                          ('Transceiver', hw.status.get('module') if not missing else None)]
            if not missing:
                module.extend(hw.module.items())
        self.module.title.setText(title)
        self.module.present(module, c)


class OutageSummary(TracePanel):
    """Counts refer to the selected journal period. Tunnel counts refer to this session."""
    def __init__(self, window):
        super().__init__()
        self.setObjectName('traceCard')
        self.w = window
        self.rows = ()
        self.items = []
        grid = QGridLayout(self)
        grid.setContentsMargins(14, 8, 14, 8)
        grid.setSpacing(4)
        for i in range(4):
            title = text('', 'traceSub', stretch=True)
            value = text('', 'traceMetric', stretch=True)
            title.setMinimumHeight(17)
            value.setMinimumHeight(22)
            grid.addWidget(title, 0, i)
            grid.addWidget(value, 1, i)
            grid.setColumnStretch(i, 1)
            self.items.append((title, value))
        self.setFixedHeight(62)

    def present(self, rows=None):
        w = self.w
        if rows is not None:
            self.rows = rows
        tunnel = w.tunnels.get(w.settings.interface)
        if tunnel:
            values = [('Tunnel state', tunnel.state), ('Session interruptions', w.metrics['outages'][0].text()),
                      ('Completed downtime', w.metrics['downtime'][0].text()),
                      ('Last handshake', tunnel.handshake_text())]
        else:
            complete = [o.seconds for o in self.rows if o.seconds is not None]
            partial = w.journal_state != 'live'
            known = self.rows or not partial
            values = [('Kernel losses', str(len(self.rows)) if known else '—'),
                      ('Completed downtime', duration(sum(complete)) if complete or not partial else '—'),
                      ('Longest outage', duration(max(complete, default=None))),
                      ('Unpaired', str(sum(o.end is None for o in self.rows)) if known else '—')]
        for (caption, number), (title, value) in zip(self.items, values):
            caption.setText(title)
            number.setText(value)
            status_color(number, w.colors.state_ink(value) if title == 'Tunnel state' else '')
            number.setAccessibleName(f'{title} · {value}')


class HistoryDelegate(QStyledItemDelegate):
    """Draw a receive sparkline only for rows inside the visible viewport."""
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        page = self.parent()
        if not page.saved:
            return
        name = page.table.item(index.row(), 0)
        if not name:
            return
        watches, _, _, _, c = page.saved
        watch = watches.get(name.data(Qt.ItemDataRole.UserRole))
        if watch:
            bounds = QRectF(option.rect).adjusted(9, 9, -9, -9)
            spark(painter, bounds, [v[0][0] if v[0] else None for v in list(watch.history)[-36:]],
                  c.rx or c.accent, axi=bool(c.ink))


class AdapterDetails(TracePanel):
    """Compact hardware and tunnel evidence for the selected comparison row."""
    def __init__(self, window):
        super().__init__()
        self.setObjectName('traceCard')
        self.w = window
        self.name = None
        self.history_key = None
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 6, 12, 8)
        box.setSpacing(6)
        head = QHBoxLayout()
        self.heading = text('', 'traceTitle', stretch=True)
        head.addWidget(self.heading, 1)
        self.events = QPushButton('Open event log  →')
        self.events.setObjectName('traceLink')
        self.events.clicked.connect(self.open_events)
        head.addWidget(self.events)
        box.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setColumnMinimumWidth(2, 18)
        self.fields = []
        for i in range(6):
            label = text('', 'traceSub')
            value = text('', 'traceData', stretch=True)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value.setMinimumHeight(21)
            row, col = divmod(i, 2)
            grid.addWidget(label, row, col*3)
            grid.addWidget(value, row, col*3+1)
            grid.setColumnStretch(col*3+1, 1)
            self.fields.append((label, value))
        box.addLayout(grid)
        self.recent = text('', 'traceSub', stretch=True)
        self.recent.setMinimumHeight(22)
        box.addWidget(self.recent)

    def open_events(self):
        if self.name in self.w.watches:
            self.w.show_adapter(self.name)
            self.w.trace.show_event()

    def present(self):
        w = self.w
        if not self.isVisible() or not w.overview.saved:
            return
        name = self.name = w.overview._selected()
        watch = w.watches.get(name)
        current = watch.current if watch else None
        tunnel = w.tunnels.get(name)
        self.heading.setText(w.friendly_name(name) if name else 'No selected adapter')
        self.events.setVisible(bool(watch))
        values = [('Interface', name), ('Driver', current.driver if current else None),
                  ('MTU', current.mtu if current else None),
                  ('Detection' if tunnel else 'Duplex', tunnel.evidence if tunnel else current.duplex if current else None),
                  ('Handshake' if tunnel else 'Link speed', tunnel.handshake_text() if tunnel and watch else
                   f'{current.speed:,} Mbps' if current and current.speed else None),
                  ('Tunnel state' if tunnel else 'Carrier', tunnel.state if tunnel and watch else
                   current.state if current else 'Unmonitored')]
        for (label, field), (title, value) in zip(self.fields, values):
            label.setText(title)
            field.setText(str(value) if value else '—')
            status_color(field, w.colors.state_ink(value) if title in ('Carrier', 'Tunnel state') else '')
        key = (name, w.store.revision, bool(watch))
        if self.history_key != key:
            self.history_key = key
            rows = w.store.query(name, w.boot, limit=1, settings=w.settings) if watch else ()
            if rows:
                event = rows[0]
                self.recent.setText(f'Last event    {clock(event["timestamp"])}    {event["message"]}')
            else:
                self.recent.setText('No events for this adapter this boot.' if watch else 'Select a monitored adapter to see events.')
