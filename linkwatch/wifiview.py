"""On-demand Wi-Fi window. One row per AP, history only while this window is open."""
from __future__ import annotations

from collections import OrderedDict, deque
from datetime import datetime
from html import escape
from pathlib import Path
from threading import Event

from PySide6.QtCore import (QAbstractTableModel, QEvent, QFileDevice, QModelIndex, QPointF,
                           QSaveFile, QSize, QSortFilterProxyModel, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFileDialog, QFrame, QHeaderView, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QStackedLayout, QStyle, QStyledItemDelegate, QTableView,
    QVBoxLayout, QWidget)

from . import wifi_distance as distance
from .controls import FilterReset
from .core import WIFI_SIGNAL_MODES
from .jobs import Request
from .systemtools import session_time
from .traceaxi import TraceChoice, TracePanel
from .tracewidgets import icon, mono, tint
from .wifi import BANDS, WifiError, channel
from .wifi_access import Choice
from .wifi_channels import Survey
from .wifi_signal import capabilities
from .wifi_vendor import registry, vendor
from .wireless import Wireless
from .wifi_editor import DistanceDialog, WifiEditor, WifiReview
from .wifi_export import csv_snapshot

HEADERS = ('Network · SSID', 'Access point · BSSID', 'Signal', 'Band', 'Ch', 'Security', 'Last seen',
           'Est. distance', 'Vendor')
VENDOR_NOTE = ('Registered MAC prefix owner from the local hardware database. Local addresses have no reliable '
               'vendor prefix. A dash means no match was available.')
BAND_COLOURS = {
    '2.4 GHz': ('#27d4a2', '#007352'),
    '5 GHz': ('#ffae41', '#a24a00'),
    '6 GHz': ('#c297ff', '#7032ba'),
    '60 GHz': ('#58bdff', '#006aab'),
    '4.9 GHz': ('#ff829e', '#af2d52'),
}
ROLE = Qt.ItemDataRole
SORT = ROLE.UserRole + 1
MEASUREMENT_NOTE = ('Percentage is NetworkManager’s signal quality. RSSI is the signal power reported by the driver in dBm. '
                    'Values closer to zero are stronger. A dash means no matching measurement was available.')


DISTANCE_NOTE = ('Rough estimate from RSSI. Walls and transmitter power can greatly affect it. '
                 'Choose Distance… to switch between metres and feet, calibrate or turn estimates off.')


def band_colour(band, colors):
    return BAND_COLOURS[band][int(colors.light)]


def _observations(client, radio=None):
    devices = client.scan(radio) if radio else client.read()
    if any(device.points for device in devices):
        registry()  # Read the optional system tables once, outside the UI thread.
    return capabilities(devices, client.cancel)


def _age(seconds):
    if seconds < 0:
        return '—'
    if seconds < 5:
        return 'Just now'
    if seconds < 60:
        return f'{int(seconds)} s ago'
    if seconds < 3600:
        return f'{int(seconds / 60)} min ago'
    return f'{int(seconds / 3600)} h ago'


def _text(value='', role=''):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(value)
    if role:
        label.setProperty('role', role)
    return label


def _button(title, callback):
    button = QPushButton(title)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


class PointTable(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []
        self.current = ''
        self.colors = parent.colors
        self.mode = parent.signal_mode
        self.unit = parent.distance_unit
        self.references = parent.references
        self.radio = None
        self.survey = None
        self.shared = {}
        self.now = session_time()

    def replace(self, radio, query, band, ssid):
        rows = []
        for p in radio.points if radio else ():
            if ssid is not None and p.ssid != ssid or band and p.band != band:
                continue
            owner = 'Local' if int(p.bssid[:2], 16) & 2 else vendor(p.bssid) or '—'
            fields = (p.name, p.bssid, p.strength(self.mode), p.band, str(channel(p.freq)[1] or '—'), p.security,
                      '', '', owner)
            if query and query not in ' '.join((*fields, p.strength('both'), p.bssid.replace(':', ''), p.ssid.hex())).casefold():
                continue
            rows.append((p, fields))
        self.beginResetModel()
        self.radio, self.now = radio, session_time()
        self.current = radio.active_ap if radio and radio.state == 100 else ''
        self.analyse()
        self.rows = rows
        self.endResetModel()

    def analyse(self):
        self.survey = Survey(self.radio, self.now, self.unit, self.references) if self.radio else None
        self.shared = self.survey.shared if self.survey and self.parent().overlap.isChecked() else {}

    def distance(self, point):
        if self.unit == 'off' or self.radio is None:
            return None
        return distance.estimate(point, self.now, self.references.get(distance.reference_key(self.radio, point)))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=ROLE.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(HEADERS):
            return None
        if role == ROLE.ToolTipRole:
            return {2: MEASUREMENT_NOTE, 7: DISTANCE_NOTE, 8: VENDOR_NOTE}.get(section)
        if role == ROLE.DisplayRole:
            if section == 2:
                return {'percent': 'Signal', 'dbm': 'RSSI', 'both': 'Signal / RSSI'}[self.mode]
            return HEADERS[section]

    def data(self, index, role=ROLE.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        point, values = self.rows[index.row()]
        active, column = self.current == point.path, index.column()
        if role == ROLE.UserRole:
            return point
        if role == SORT:
            if column == 8:
                return values[8].casefold()
            if column == 7:
                return self.distance(point)
            if column == 2 and self.mode == 'dbm':
                return point.dbm
            return (point.name.casefold(), point.bssid, point.signal, point.freq, channel(point.freq)[1],
                    point.security, point.seen)[column]
        if role == ROLE.DisplayRole:
            if column == 7:
                return distance.display(self.distance(point), self.unit)
            if column == 6:
                return _age(session_time() - point.seen) if point.seen >= 0 else '—'
            if not column:
                marker = f'◆ Ch {channel(point.freq)[1]}  ' if point.path in self.shared else ''
                return ('●  ' if active else '') + marker + point.name
            return values[column]
        shared = self.shared.get(point.path)
        if role == ROLE.AccessibleTextRole and not column:
            detail = f', {shared} access points on {point.band} channel {channel(point.freq)[1]}' if shared else ''
            if point.path in self.survey.companions:
                detail += ', likely a hidden network on the same radio as ' + self.survey.companions[point.path].name
            return ('Connected to ' if active else '') + point.name + detail
        if role == ROLE.ToolTipRole:
            if column == 7:
                return DISTANCE_NOTE
            note = f'<br>{shared} APs on {point.band} channel {channel(point.freq)[1]}' if shared else ''
            if point.path in self.survey.companions:
                note += '<br>Likely shares a radio with ' + escape(self.survey.companions[point.path].name)
            return ('<span>' + ('Active access point<br>' if active else '') + escape(point.name) + note +
                    f'<br>{point.bssid}  ·  {escape(values[8])}<br>{point.freq} MHz  ·  {point.strength("both")}  ·  {point.security}' +
                    ('<br>' + VENDOR_NOTE if column == 8 else '') +
                    ('<br>' + MEASUREMENT_NOTE if column == 2 else '') + '</span>')
        if role == ROLE.TextAlignmentRole and column in (2, 7):
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role == ROLE.ForegroundRole:
            if active and not column:
                return QColor(self.colors.good)
            if column == 5 and point.security in ('Open', 'Legacy privacy', 'WPA'):
                return QColor(self.colors.warn)
            if column == 6 or not point.recent(session_time()) and not active:
                return QColor(self.colors.muted)
        if role == ROLE.FontRole and column in (1, 2, 7):
            return mono()


class PointProxy(QSortFilterProxyModel):
    def lessThan(self, left, right):
        if left.column() == 7 or left.column() == 2 and self.sourceModel().mode == 'dbm':
            a, b = left.data(SORT), right.data(SORT)
            if a is None or b is None:
                # Put missing measurements last in either direction.
                return a is not b and (a is None) == (self.sortOrder() == Qt.SortOrder.DescendingOrder)
            return a < b
        return super().lessThan(left, right)


class PointDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        p = index.data(ROLE.UserRole)
        if not p:
            return
        model = index.model().sourceModel()
        if p.path in model.shared:
            # Themed Qt styles may paint over a model's background brush.
            # Keep the selected row and add the same solid edge in every theme.
            marker = QColor(band_colour(p.band, model.colors))
            box = option.rect
            if index.column() == 0:
                painter.fillRect(box.x(), box.y(), 4, box.height(), marker)
            if not option.state & QStyle.StateFlag.State_Selected:
                marker.setAlpha(31)
                painter.fillRect(box, marker)
        if index.column() != 2 or option.rect.width() < QFontMetrics(mono()).horizontalAdvance(index.data()) + 54:
            return
        if model.mode == 'dbm' and p.dbm is None:
            return
        c = model.colors
        fill = c.good if p.path == model.current else c.rx or c.accent
        level = p.dbm if model.mode == 'dbm' else p.signal
        thresholds = (-151, -85, -75, -65, -55) if model.mode == 'dbm' else (0, 20, 40, 60, 80)
        painter.save()
        for i, threshold in enumerate(thresholds):
            h = 4 + 3 * i
            colour = fill if level > threshold else tint(c.panel, c.muted, .31)
            painter.fillRect(option.rect.x() + 9 + i * 7, option.rect.center().y() + 8 - h, 5, h, QColor(colour))
        painter.restore()


class SignalPlot(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.values = self.power = ()
        self.setMinimumSize(212, 76)
        self.setMaximumHeight(92)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setToolTip('Last 24 observations for this BSSID, equally spaced. '
                        'The two scales are 0–100% and −100 to −20 dBm RSSI. Gaps indicate missing power readings.')

    def present(self, samples):
        self.values = tuple(percent for _, percent, _ in samples)
        self.power = tuple(dbm for _, _, dbm in samples)
        series = []
        if self.owner.signal_mode != 'dbm':
            series.append('Percent  ' + ', '.join(str(v) for v in self.values))
        if self.owner.signal_mode != 'percent':
            series.append('RSSI dBm  ' + ', '.join(f'{v:.0f}' if v is not None else 'missing' for v in self.power))
        self.setAccessibleName('Signal history  ' + '  '.join(series))
        self.update()

    def _draw(self, painter, rect, values, low, high, ink):
        c = self.owner.colors
        painter.setPen(QColor(c.border))
        for y in (rect.top(), rect.center().y(), rect.bottom()):
            painter.drawLine(rect.left(), y, rect.right(), y)
        if not any(v is not None for v in values):
            if values:
                painter.setPen(QColor(c.muted))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, 'No dBm reading')
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(ink, 2))
        painter.setBrush(ink)
        last = None
        for i, value in enumerate(values):
            if value is None:
                last = None
                continue
            fraction = max(0, min(1, (value - low) / (high - low)))
            point = QPointF(rect.right() - (len(values)-1-i)*rect.width()/max(5, len(values)-1),
                            rect.bottom() - fraction * (rect.height()-1))
            if last is not None:
                painter.drawLine(last, point)
            painter.drawEllipse(point, 2, 2)
            last = point
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        c, mode = self.owner.colors, self.owner.signal_mode
        painter.setFont(mono(11))
        series = ((self.values, 0, 100, '0–100%', QColor(c.rx or c.accent)),
                  (self.power, -100, -20, '−100…−20 dBm', QColor(c.tx or c.accent)))
        if mode == 'both':
            half = self.height() // 2
            for i, (values, low, high, _, ink) in enumerate(series):
                top = i * half
                painter.setPen(ink)
                value = f'{values[-1]:.0f}' if values and values[-1] is not None else '—'
                painter.drawText(8, top + half//2 + 4, value + (' dBm' if i else '%'))
                rect = self.rect().adjusted(72, top+5, -10, top+half-self.height()-5)
                self._draw(painter, rect, values, low, high, ink)
        else:
            power = mode == 'dbm'
            values, low, high, scale, ink = series[power]
            rect = self.rect().adjusted(8, 25, -10, -6)
            painter.setPen(QColor(c.muted))
            painter.drawText(8, 15, ('RSSI  ·  ' if power else 'SIGNAL  ·  ') + scale)
            if len(values) > 1 and values[0] is not None and values[-1] is not None:
                caption = f'{values[-1] - values[0]:+.0f}' + (' dB' if power else ' pts')
                painter.setPen(ink)
                painter.drawText(rect.right() - painter.fontMetrics().horizontalAdvance(caption), 15, caption)
            self._draw(painter, rect, values, low, high, ink)
            if len(values) == 1 and values[0] is not None:
                painter.setPen(QColor(c.muted))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, 'Scan again to compare')
        painter.end()


class WifiWindow(QDialog):
    access_changed = Signal()
    signal_changed = Signal(str)
    distance_changed = Signal(str)
    operation = Signal(object, str, str, object)

    def __init__(self, parent, theme, colors):
        super().__init__(parent)
        self.setWindowTitle('Wi-Fi networks · LinkWatch')
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.theme, self.colors = theme, colors
        self.signal_mode = getattr(getattr(parent, 'settings', None), 'wifi_signal', 'percent')
        self.distance_unit = getattr(getattr(parent, 'settings', None), 'wifi_distance', 'm')
        self.references = OrderedDict()
        self.devices, self.radio = (), None
        self.history = OrderedDict()
        self.same_ssid = None
        self.preferred = ''
        self.job = Request(self)
        self.cancel = Event()
        self.mutating = False
        self.dialog = self.menu = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._repeat)
        self.ticker = QTimer(self)
        self.ticker.setInterval(5000)
        self.ticker.timeout.connect(self._ages)
        self.repeating = False
        self.setMinimumSize(700, 455)
        self.resize(QSize(1080, 635).boundedTo(self.screen().availableGeometry().size() - QSize(30, 66)))
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.canvas = QWidget()
        self.canvas.setObjectName('body')
        root.addWidget(self.canvas)
        layout = QVBoxLayout(self.canvas)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.panel = TracePanel()
        self.panel.setObjectName('activityPane')
        layout.addWidget(self.panel, 1)
        body = QVBoxLayout(self.panel)
        body.setSpacing(9)
        body.setContentsMargins(13, 12, 13, 12)
        bar = QHBoxLayout()
        body.addLayout(bar)
        self.glyph = _text()
        bar.addWidget(self.glyph)
        self.interfaces = TraceChoice()
        self.interfaces.setAccessibleName('Wi-Fi interface')
        self.interfaces.setMinimumContentsLength(8)
        self.interfaces.setSizeAdjustPolicy(TraceChoice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.interfaces.setMaximumWidth(176)
        self.interfaces.currentIndexChanged.connect(self._choose)
        bar.addWidget(self.interfaces)
        self.reload = _button('Refresh', self.refresh)
        self.reload.setToolTip('Read adapters and cached access points without requesting a scan')
        bar.addWidget(self.reload)
        self.link = _text()
        self.link.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.link, 1)
        self.repeat = TraceChoice()
        self.repeat.setAccessibleName('Delay after each completed scan')
        self.repeat.setToolTip('Choose an interval, then start scans. Your Wi-Fi service can limit scan frequency.')
        for sec in (0, 5, 15, 30, 60):
            self.repeat.addItem(f'Every {sec} s' if sec else 'Scan once', sec)
        self.repeat.currentIndexChanged.connect(self._interval)
        bar.addWidget(self.repeat)
        self.scan = _button('Scan now', self._scan)
        self.scan.setObjectName('tracePrimary')
        bar.addWidget(self.scan)
        filters = QHBoxLayout()
        body.addLayout(filters)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('Search SSID, BSSID, vendor, band or security…')
        self.search.setAccessibleName('Filter Wi-Fi results')
        self.search.textChanged.connect(self._filter)
        filters.addWidget(self.search, 1)
        self.same = _button('Same SSID', self._same)
        self.same.setToolTip('Compare access points with exactly the selected network name')
        self.same.setCheckable(True)
        filters.addWidget(self.same)
        self.overlap = _button('Overlap', self._highlight)
        self.overlap.setCheckable(True)
        self.overlap.setAccessibleName('Highlight access points sharing a band and channel')
        filters.addWidget(self.overlap)
        self.band = TraceChoice()
        self.band.setAccessibleName('Filter frequency band')
        self.band.addItem('All bands', '')
        for band in BANDS:
            self.band.addItem(band, band)
        self.band.currentIndexChanged.connect(self._filter)
        filters.addWidget(self.band)
        self.units = TraceChoice()
        self.units.setAccessibleName('Signal display')
        self.units.setToolTip(MEASUREMENT_NOTE)
        for mode, label in zip(WIFI_SIGNAL_MODES, ('%', 'dBm', 'Both')):
            self.units.addItem('Signal · ' + label, mode)
        self.units.setCurrentIndex(self.units.findData(self.signal_mode))
        self.units.currentIndexChanged.connect(self._units)
        filters.addWidget(self.units)
        self.count = _text('', 'muted')
        filters.addWidget(self.count)
        self.stack = QStackedLayout()
        body.addLayout(self.stack, 1)
        self.table = QTableView()
        self.model = PointTable(self)
        self.proxy = PointProxy(self)
        self.proxy.setSortRole(SORT)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(PointDelegate(self.table))
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setAccessibleName('Wi-Fi access points on selected interface')
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(33)
        header = self.table.horizontalHeader()
        header.moveSection(7, 3)
        header.moveSection(8, 6)
        header.setMinimumSectionSize(55)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.selectionModel().selectionChanged.connect(self._controls)
        self.table.doubleClicked.connect(self._primary)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context)
        self.table.viewport().installEventFilter(self)
        self.stack.addWidget(self.table)
        self.empty = _text('Reading Wi-Fi interfaces…', 'muted')
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty)
        info = QFrame()
        info.setObjectName('metric')
        detail = QVBoxLayout(info)
        detail.setContentsMargins(12, 5, 12, 5)
        detail.setSpacing(2)
        readings = QHBoxLayout()
        detail.addLayout(readings)
        self.info = _text()
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        readings.addWidget(self.info, 3)
        self.plot = SignalPlot(self)
        readings.addWidget(self.plot, 2)
        self.advice = _text()
        self.advice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.advice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail.addWidget(self.advice)
        body.addWidget(info)
        actions = QHBoxLayout()
        body.addLayout(actions)
        self.copy = _button('Copy BSSID', self._copy)
        self.forget = _button('Forget…', lambda: self._open('Forget'))
        self.edit = _button('Edit configuration…', lambda: self._open('Edit'))
        self.connect_button = _button('Connect…', self._primary)
        self.connect_button.setObjectName('tracePrimary')
        self.export = _button('Export CSV…', self._export)
        self.export.setToolTip('Save visible rows with SSIDs, BSSIDs, both signal units and any distance estimates. '
                               'These identifiers can reveal your location.')
        self.distance = _button('Distance…', self._distance)
        self.distance.setToolTip(DISTANCE_NOTE)
        actions.addWidget(self.copy)
        actions.addWidget(self.export)
        actions.addWidget(self.distance)
        actions.addStretch()
        for button in (self.forget, self.edit, self.connect_button):
            actions.addWidget(button)
        self.status = _text('', 'muted')
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(23)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer = QHBoxLayout()
        self.filter_reset = FilterReset(self._reset_filters, ('Search', self.search),
                                        ('Band', self.band), ('Same SSID', self.same))
        footer.addWidget(self.filter_reset)
        footer.addWidget(self.status, 1)
        layout.addLayout(footer)
        for key, callback in (('Ctrl+F', self._focus_search), ('F5', self.refresh),
                              ('Ctrl+E', self.export.click), ('Ctrl+C', self._copy)):
            shortcut = QShortcut(QKeySequence(key), self.table if key == 'Ctrl+C' else self)
            if key == 'Ctrl+C':
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
        self.set_appearance(theme, colors)
        self._controls()

    def set_appearance(self, theme, colors):
        self.theme = theme
        self.colors = self.model.colors = colors
        axi = bool(colors.ink) and self.parentWidget().ui_style == 'Trace'
        self.panel.ground = colors.bg if axi else ''
        self.glyph.setPixmap(icon('wifi', colors.accent, 21, axi=axi).pixmap(21, 21))
        self._columns()
        self.table.viewport().update()
        self.plot.update()
        self._controls()

    def show_for(self, name):
        if self.isVisible() and not self.job.isActive() and not self.dialog:
            for index, device in enumerate(self.devices):
                if name == device.name:
                    self.interfaces.setCurrentIndex(index)
                    break
        if not self.isVisible():
            self.preferred = name
            self.show()
            self.ticker.start()
            self.refresh()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and obj is self.table.viewport():
            self._columns()
        return super().eventFilter(obj, event)

    def _columns(self):
        text = {'percent': '100%', 'dbm': '-100 dBm', 'both': '100% · -100 dBm'}[self.signal_mode]
        show_distance = self.distance_unit != 'off'
        compact = self.width() < 950
        width = max(75 if compact else 108, QFontMetrics(mono()).horizontalAdvance(text) + (14 if compact else 61))
        heading = self.table.horizontalHeader().fontMetrics()
        extra = max(110, heading.horizontalAdvance(HEADERS[7]) + 28)
        widths = (max(160, QFontMetrics(mono()).horizontalAdvance('00:00:00:00:00:00') + 18),
                  width, 72, 55, 116, 94, extra, 145 if self.width() >= 1130 else 124)
        for column, size in enumerate(widths, 1):
            self.table.setColumnWidth(column, max(size, heading.horizontalAdvance(HEADERS[column]) + 24))
        self.table.setColumnHidden(7, not show_distance)
        available = self.table.viewport().width() - sum(self.table.columnWidth(i) for i in (1, 2, 3, 4, 5, 7, 8))
        self.table.setColumnHidden(6, available < 155 + max(widths[5], heading.horizontalAdvance(HEADERS[6]) + 24))
        # Leave the network name legible even on the smallest window. Columns
        # on the right can scroll into view without hiding channel or vendor.
        self.table.setColumnWidth(0, max(132 if compact else 155, available - self.table.columnWidth(6)))
        limit = '70 ft' if self.distance_unit == 'ft' else '21 m'
        key = ' &nbsp; '.join(f'<span style="color:{band_colour(b, self.colors)}">◆</span> {b}' for b in BANDS)
        self.overlap.setToolTip(f'<span>{key}<br>Show recent APs sharing a band and channel within {limit}. '
                                'Unknown distances count. Filters do not hide neighbours from the analysis.<br>'
                                'Likely hidden networks on one radio count together. Select a shared AP for channel advice.</span>')

    def _units(self):
        self.model.mode = self.signal_mode = self.units.currentData()
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 2, 2)
        self._columns()
        self._filter()
        self.signal_changed.emit(self.signal_mode)

    def set_distance(self, unit):
        self.model.unit = self.distance_unit = unit
        if unit == 'off':
            self.references.clear()
            if self.table.horizontalHeader().sortIndicatorSection() == 7:
                self.table.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self._columns()
        self._filter()

    def _distance(self):
        if self.dialog or self.job.isActive() or not self.isVisible():
            return
        self.timer.stop()
        point = self._selected()
        key = distance.reference_key(self.radio, point) if self.radio and point else None
        self.dialog = dialog = DistanceDialog(self, point, self.references.get(key))
        self._controls()
        try:
            if not dialog.exec() or not self.isVisible():
                return
            if key is not None:
                if dialog.calibration:
                    self.references[key] = dialog.calibration
                    self.references.move_to_end(key)
                    if len(self.references) > 256:
                        self.references.popitem(last=False)
                else:
                    self.references.pop(key, None)
            self.set_distance(dialog.unit)
            self.distance_changed.emit(self.distance_unit)
        finally:
            self.dialog = None
            dialog.deleteLater()
            if self.repeating and self.isVisible() and not self.isMinimized():
                self.timer.start(self.repeat.currentData() * 1000)
            self._controls()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and hasattr(self, 'timer'):
            self._stop()

    def hideEvent(self, event):
        # Qt can deliver a spontaneous hide while a minimised window is
        # still logically visible. Pause further scans but preserve selection.
        if self.isVisible() and (event.spontaneous() or self.isMinimized()):
            self._stop()
            super().hideEvent(event)
            return
        self.cancel.set()
        self.ticker.stop()
        self._stop()
        if self.dialog:
            self.dialog.reject()
        if self.menu:
            self.menu.close()
        self.radio, self.devices = None, ()
        self.overlap.setChecked(False)
        self.history.clear()
        self.references.clear()
        self.same_ssid = None
        self.same.setChecked(False)
        self.search.clear()
        self.band.setCurrentIndex(0)
        self.interfaces.clear()
        self._filter()
        self.status.clear()
        super().hideEvent(event)

    def _status(self, text, error=False):
        self.status.setStyleSheet(f'color: {self.colors.warn};' if error else '')
        self.status.setText(text)
        self._controls()

    def _ages(self):
        if self.model.rows:
            self.model.now = session_time()
            self.model.analyse()
            self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(len(self.model.rows)-1, len(HEADERS)-1))
        self._controls()

    def _highlight(self):
        # Repaint in place. Keep the selection, row order and export untouched.
        self._ages()

    def _reset_filters(self):
        self.same_ssid = None
        self._filter()

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _submit(self, work, done, message):
        if self.job.isActive() or not self.isVisible():
            return
        token = self.cancel = Event()
        client = Wireless(token)

        def finish(result, error):
            if self.mutating:
                self.mutating = False
                self.access_changed.emit()
            if token.is_set() or not self.isVisible():
                if self.isVisible():
                    self.refresh()
                return
            done(result, error)

        self.job.submit(lambda: work(client), finish)
        self._status(message)

    def refresh(self):
        if self.job.isActive():
            return
        self._stop()
        self._submit(_observations, self._read, 'Reading Wi-Fi interfaces and cached results…')

    def _read(self, devices, error):
        self._set_devices(devices or ())
        if error:
            self.empty.setText(error)
        self._status(error or self._note(), bool(error))

    def _note(self):
        radio = self.radio
        if not radio:
            return 'No managed Wi-Fi radio found. Check NetworkManager, iwd, ConnMan or wpa_supplicant.'
        if radio.unavailable:
            return radio.unavailable
        note = 'Cached results. Choose Scan now for a fresh reading.'
        if radio.scanned >= 0:
            note = 'Last scan  ·  ' + _age(max(0, session_time() - radio.scanned/1000)) + '  ·  ' + note
        return radio.manager + '  ·  ' + note + (f'   {radio.skipped} incomplete entries skipped.' if radio.skipped else '')

    def _set_devices(self, devices):
        self.devices = devices
        name = self.radio.name if self.radio else self.preferred
        self.interfaces.blockSignals(True)
        self.interfaces.clear()
        for item in devices:
            self.interfaces.addItem(item.name, item.path)
        self.interfaces.setCurrentIndex(next((i for i, d in enumerate(devices) if d.name == name),
                                             0 if devices else -1))
        self.interfaces.blockSignals(False)
        self._choose()

    def _choose(self):
        index = self.interfaces.currentIndex()
        new = self.devices[index] if 0 <= index < len(self.devices) else None
        switched = not new or not self.radio or (self.radio.path, self.radio.name) != (new.path, new.name)
        self.radio = new
        native = not new or new.manager == 'NetworkManager'
        self.units.setEnabled(native)
        self.units.blockSignals(True)
        mode = getattr(self.parent().settings, 'wifi_signal', 'percent') if native else 'dbm'
        if not native or switched:
            self.units.setCurrentIndex(self.units.findData(mode))
            self.model.mode = self.signal_mode = mode
            self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 2, 2)
            self._columns()
        self.units.blockSignals(False)
        self.units.setToolTip(MEASUREMENT_NOTE if native else 'This Wi-Fi service reports measured dBm only.')
        if switched:
            self._stop()
            self.same.setChecked(False)
            self.same_ssid = None
            self.search.clear()
            self.band.setCurrentIndex(0)
        if new:
            self.preferred = new.name
            for point in new.points:
                if point.seen < 0:
                    continue
                key = (new.path, point.key)
                samples = self.history.setdefault(key, deque(maxlen=24))
                if not samples or samples[-1][0] < point.seen:
                    samples.append((point.seen, point.signal, point.dbm))
                    self.history.move_to_end(key)
                elif samples[-1][0] == point.seen and samples[-1][2] is None and point.dbm is not None:
                    samples[-1] = (point.seen, point.signal, point.dbm)
                if len(self.history) > 512:
                    self.history.popitem(last=False)
        self._filter()
        self._status(self._note())

    def _interval(self):
        if self.repeating:
            self._stop()
        self._controls()

    def _stop(self):
        self.timer.stop()
        self.repeating = False
        self._controls()

    def _scan(self):
        if self.repeating:
            self._stop()
            self._status('Repeat scans stopped. An in-progress scan can still finish.')
        else:
            self.repeating = bool(self.repeat.currentData())
            self._repeat()

    def _repeat(self):
        if not self.radio or self.radio.unavailable or not self.isVisible() or self.isMinimized():
            self._stop()
            return
        if self.menu and self.menu.isVisible():
            self.timer.start(1500)
            return
        radio = self.radio

        def scanned(devices, error):
            if error:
                self._stop()
                self._status(error, True)
                return
            self._set_devices(devices)
            if self.radio and not self.radio.unavailable:
                if self.repeating:
                    seconds = self.repeat.currentData()
                    self.timer.start(seconds * 1000)
                    self._status(f'Scan complete  ·  Next in {seconds} s. Signal strength varies with obstacles and band.')
                else:
                    self._status('Scan complete. Signal strength varies with obstacles and band. '
                                 'Older access points can remain in the system cache.')
            else:
                self._stop()

        self._submit(lambda client: _observations(client, radio), scanned, f'Scanning on {radio.name}…')

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        return rows[0].data(ROLE.UserRole) if rows else None

    def _same(self, checked):
        point = self._selected()
        self.same_ssid = point.ssid if checked and point else None
        if checked:
            self.search.clear()
            self.band.setCurrentIndex(0)
        self._filter()

    def _filter(self):
        selected = self._selected()
        self.model.replace(self.radio, self.search.text().strip().casefold(), self.band.currentData(), self.same_ssid)
        total = len(self.radio.points) if self.radio else 0
        count = len(self.model.rows)
        self.count.setText(f'{count} of {total} APs' if count != total else f'{count} AP' + ('' if count == 1 else 's'))
        self.stack.setCurrentWidget(self.table if count else self.empty)
        if count:
            keys = [p.key for p, _ in self.model.rows]
            prefer = selected.key if selected else None
            if prefer not in keys and self.radio.current:
                prefer = self.radio.current.key
            if prefer in keys:
                self.table.selectRow(self.proxy.mapFromSource(self.model.index(keys.index(prefer), 0)).row())
            else:
                self.table.selectRow(0)
        elif not self.radio:
            self.empty.setText('No Wi-Fi interfaces available.\nRefresh after connecting a wireless adapter.')
        elif self.radio.unavailable:
            self.empty.setText(self.radio.unavailable)
        elif total:
            self.empty.setText('No matching access points. Check your search, band and Same SSID filter.')
        else:
            self.empty.setText('No access points in the cache. Choose Scan now to look for networks.')
        self._controls()

    def _link(self):
        current = self.radio.current if self.radio else None
        if current and self.radio.state == 100:
            strength = current.strength(self.signal_mode)
            space = self.link.width() - self.link.fontMetrics().horizontalAdvance('●     ·   ' + strength) - 4
            name = self.link.fontMetrics().elidedText(current.name, Qt.TextElideMode.ElideRight, max(0, space))
            self.link.setText(f'●  {name}   ·   {strength}' if name else strength)
            self.link.setStyleSheet(f'color: {self.colors.good}; font-weight: 600;')
            self.link.setToolTip(escape(current.name + '  ·  ' + current.bssid + '  ·  ' + strength))
        else:
            self.link.setText('Disconnected' if self.radio and self.radio.state == 30 else '')
            self.link.setToolTip('')
            self.link.setStyleSheet('')

    def _channel_advice(self, point):
        survey = self.model.survey
        text = detail = ''
        if survey and point:
            anchor = survey.companions.get(point.path)
            extra = survey.anchors[point.path]
            result = survey.advice(point, self.radio.frequencies)
            if result:
                if result.suggested:
                    text = (f'{point.band}  ·  Try channel {result.suggested} if supported'
                            f'  ·  Other nearby APs {result.neighbours} → {result.alternative}')
                else:
                    text = f'{point.band}  ·  Channel {result.current} is shared. No clearer channel found.'
                source = ('Common channels only. The adapter list is unavailable.' if self.radio.frequencies is None
                          else 'Candidates limited to common channels enabled on this adapter.')
                detail = (source + ' Compares other radios across the full scan, including adjacent 2.4 GHz channels. '
                          'Channel widths and traffic can change the result. Check the AP’s permitted channels '
                          'before changing it. LinkWatch does not apply changes.')
            elif anchor or extra:
                if anchor:
                    text = f'Likely shares a radio with {anchor.name}  ·  Counted together for overlap'
                else:
                    networks = 'hidden network' if extra == 1 else 'hidden networks'
                    text = f'Likely on this radio  ·  {extra} {networks}  ·  Counted once for overlap'
                detail = ('A hidden local address matches the last five bytes of one named AP on the same '
                          'band and channel with similar signal. This is an estimate. Each BSSID remains selectable.')
        self.advice.setVisible(bool(text))
        self.advice.setText(self.advice.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, max(500, self.width() - 110)))
        self.advice.setAccessibleName(text)
        self.advice.setToolTip(escape(text + '\n' + detail) if text else '')
        self.advice.setAccessibleDescription(detail)

    def _controls(self):
        self._link()
        p, radio = self._selected(), self.radio
        if self.model.radio is not radio:
            p = None  # A device switch can signal before the old selection is reset.
        self._channel_advice(p)
        busy = self.job.isActive() or self.dialog is not None
        available = bool(radio and not radio.unavailable)
        self.interfaces.setEnabled(not busy and bool(self.devices))
        self.reload.setEnabled(not busy)
        self.distance.setEnabled(not busy)
        self.scan.setEnabled(available and (not busy or self.repeating))
        self.scan.setText('Stop scans' if self.repeating else 'Start scans' if self.repeat.currentData() else 'Scan now')
        self.repeat.setEnabled(available and not busy)
        self.same.setEnabled(self.same.isChecked() or bool(p and any(p.ssid)))
        self.overlap.setEnabled(self.overlap.isChecked() or bool(radio and radio.points))
        hits = sum(point.path in self.model.shared for point, _ in self.model.rows)
        self.overlap.setText(f'Overlap · {hits}' if self.overlap.isChecked() else 'Overlap')
        self.copy.setEnabled(bool(p))
        self.export.setEnabled(bool(radio and self.proxy.rowCount()) and not busy)
        connected = bool(p and radio and p.path == radio.active_ap and radio.state == 100)
        self.connect_button.setText('Disconnect…' if connected else 'Connect…')
        ready = available and not busy and bool(p)
        link = ready and (connected or bool(p.mode == 2 and any(p.ssid) and p.recent(session_time())))
        self.connect_button.setEnabled(link)
        self.connect_button.setToolTip('Review the selected connection' if link else
                                      'Choose a recently seen, named access point. Scan again to refresh.')
        self.forget.setEnabled(ready)
        self.edit.setEnabled(ready)
        if not p or not radio:
            self.info.setText('Select an access point to compare signals and review connection options.')
            self.info.setToolTip('')
            self.plot.present(())
            return
        rate = f'  ·  Up to {p.max_rate/1000:g} Mb/s' if p.max_rate else ''
        if p.path in self.model.survey.shared:
            rate = f'  ·  {self.model.survey.shared[p.path]} APs share this channel'
        owner = vendor(p.bssid)
        note = ('Connected  ·  ' if connected else '') + p.name + ('  ·  ' + owner if owner else '')
        title = self.info.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, max(210, self.info.width()-10))
        self.info.setText(f'{title}\n{p.bssid}   ·   {p.strength(self.signal_mode)}  ·  {p.security}\n'
                          f'{p.freq} MHz  ·  Ch {channel(p.freq)[1] or "—"}{rate}')
        self.info.setToolTip(escape(note + '  ·  ' + p.bssid + '  ·  ' + p.strength('both') + '  ·  ' + p.security))
        if self.distance_unit != 'off':
            metres = self.model.distance(p)
            calibrated = distance.reference_key(radio, p) in self.references
            source = 'Calibrated' if calibrated else 'Indoor model'
            reading = 'RSSI ' + p.strength('dbm') + '  ·  ' if self.signal_mode == 'percent' and p.dbm is not None else ''
            if metres is None:
                source = 'No RSSI' if p.dbm is None else 'Scan again' if not p.recent(self.model.now) else 'Outside model'
            self.info.setText(self.info.text() + f'\n{reading}Est. distance {distance.display(metres, self.distance_unit)}  ·  {source}')
            self.info.setToolTip(self.info.toolTip() + '\n' + DISTANCE_NOTE)
        self.plot.present(self.history.get((radio.path, p.key), ()))

    def _copy(self):
        point = self._selected()
        if point:
            QApplication.clipboard().setText(point.bssid)
            self._status('Copied the selected access point’s BSSID.')

    def _export(self):
        if not self.export.isEnabled() or not self.isVisible():
            return
        # Freeze this view before entering the nested file-dialog event loop.
        self.timer.stop()
        points = tuple(self.proxy.index(i, 0).data(ROLE.UserRole) for i in range(self.proxy.rowCount()))
        data = csv_snapshot(self.radio, points, self.distance_unit, self.references)
        self.dialog = dialog = QFileDialog(self, 'Export visible Wi-Fi access points', str(Path.home()),
                                          'CSV files (*.csv)')
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix('csv')
        dialog.selectFile(datetime.now().strftime('linkwatch-wifi-%Y%m%d-%H%M%S.csv'))
        self._controls()
        try:
            if not dialog.exec() or not self.isVisible() or not dialog.selectedFiles():
                return
            output = QSaveFile(dialog.selectedFiles()[0])
            owner = QFileDevice.Permission.ReadOwner | QFileDevice.Permission.WriteOwner
            if (not output.open(QFileDevice.OpenModeFlag.WriteOnly) or not output.setPermissions(owner)
                    or output.write(data) != len(data) or not output.commit()):
                self._status('Could not save the CSV. Check the destination and available space.', True)
                return
            count = len(points)
            self._status(f'Saved {count} access point' + ('s' if count != 1 else '') + ' to CSV.')
        finally:
            self.dialog = None
            dialog.deleteLater()
            if self.repeating and self.isVisible() and not self.isMinimized():
                self.timer.start(self.repeat.currentData() * 1000)
            self._controls()

    def _context(self, where):
        index = self.table.indexAt(where)
        if not index.isValid() or self.job.isActive():
            return
        self.table.selectRow(index.row())
        self.menu = menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.aboutToHide.connect(self._close_menu)
        for button in (self.connect_button, self.edit, self.forget, None, self.same, self.copy):
            if button:
                entry = menu.addAction(button.text(), button.click)
                entry.setEnabled(button.isEnabled())
            else:
                menu.addSeparator()
        menu.popup(self.table.viewport().mapToGlobal(where))

    def _close_menu(self):
        self.menu = None

    def _primary(self):
        if self.connect_button.isEnabled():
            self._open('Disconnect' if self._selected().path == self.radio.active_ap and self.radio.state == 100
                       else 'Connect')

    def _open(self, action):
        radio, point = self.radio, self._selected()
        if not radio or not point or self.job.isActive() or self.dialog:
            return
        self._stop()

        def ready(target, error):
            if error:
                self._status(error, True)
                return
            if action == 'Disconnect':
                proposal = Choice(action, target)
            else:
                self.dialog = editor = WifiEditor(self, target, action)
                self._controls()
                accepted = editor.exec()
                self.dialog = None
                proposal = editor.proposal if accepted else None
                editor.deleteLater()
                if not proposal or not self.isVisible():
                    self._status('Cancelled. No Wi-Fi change was requested.')
                    return
            try:
                proposal.validate(session_time())
            except WifiError as exc:
                self._status(str(exc), True)
                return
            self.dialog = review = WifiReview(self, proposal)
            self._controls()
            accepted = review.exec()
            self.dialog = None
            review.deleteLater()
            if accepted and self.isVisible():
                self._apply(proposal)
            else:
                self._status('Cancelled. No Wi-Fi change was requested.')

        self._submit(lambda client: client.target(radio, point, profiles=action != 'Disconnect'), ready,
                     'Checking the selected access point and saved profiles…')

    def _apply(self, proposal):
        self.mutating = True
        self.access_changed.emit()

        def applied(message, error):
            def checked(devices, read_error):
                radio = proposal.target.radio
                observed = next((d.current for d in devices or () if d.name == radio.name and d.path == radio.path
                                 and d.manager == radio.manager and d.state == 100), None)
                self.operation.emit(proposal, message or '', error, observed)
                self._set_devices(devices or ())
                self._status('  '.join(x for x in (error or message, read_error) if x),
                             bool(error or read_error))

            self._submit(_observations, checked, 'Checking the current Wi-Fi connection…')

        self._submit(lambda client: client.apply(proposal), applied,
                     f'Waiting for {proposal.target.radio.manager}. Check your desktop for authentication prompts.')
