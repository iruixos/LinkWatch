"""On-demand Wi-Fi window. One row per AP, history only while this window is open."""
from __future__ import annotations

from collections import OrderedDict, deque
from html import escape
from threading import Event

from PySide6.QtCore import (QAbstractTableModel, QEvent, QModelIndex, QPointF, QSize,
                           QSortFilterProxyModel, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFrame, QHeaderView, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QStackedLayout, QStyledItemDelegate, QTableView,
    QVBoxLayout, QWidget)

from .jobs import Request
from .systemtools import session_time
from .traceaxi import TraceChoice, TracePanel
from .tracewidgets import icon, mono, tint
from .wifi import BANDS, WifiError, channel
from .wifi_access import Choice, Network
from .wifi_editor import WifiEditor, WifiReview

HEADERS = ('Network · SSID', 'Access point · BSSID', 'Signal', 'Band', 'Ch', 'Security', 'Last seen')
ROLE = Qt.ItemDataRole
SORT = ROLE.UserRole + 1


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

    def replace(self, radio, query, band, ssid):
        rows = []
        for p in radio.points if radio else ():
            if ssid is not None and p.ssid != ssid or band and p.band != band:
                continue
            fields = (p.name, p.bssid, f'{p.signal}%', p.band, str(channel(p.freq)[1] or '—'), p.security)
            if query and query not in ' '.join((*fields, p.bssid.replace(':', ''), p.ssid.hex())).casefold():
                continue
            rows.append((p, fields))
        self.beginResetModel()
        self.current = radio.active_ap if radio and radio.state == 100 else ''
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=ROLE.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == ROLE.DisplayRole:
            return HEADERS[section]

    def data(self, index, role=ROLE.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        point, values = self.rows[index.row()]
        active, column = self.current == point.path, index.column()
        if role == ROLE.UserRole:
            return point
        if role == SORT:
            return (point.name.casefold(), point.bssid, point.signal, point.freq, channel(point.freq)[1],
                    point.security, point.seen)[column]
        if role == ROLE.DisplayRole:
            if column == 6:
                return _age(session_time() - point.seen) if point.seen >= 0 else '—'
            return '●  ' + point.name if active and not column else values[column]
        if role == ROLE.AccessibleTextRole and not column:
            return ('Connected to ' if active else '') + point.name
        if role == ROLE.ToolTipRole:
            return ('<span>' + ('Active access point<br>' if active else '') + escape(point.name) +
                    f'<br>{point.bssid}  ·  {point.freq} MHz<br>{point.signal}%  ·  {point.security}</span>')
        if role == ROLE.TextAlignmentRole and column == 2:
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role == ROLE.ForegroundRole:
            if active and not column:
                return QColor(self.colors.good)
            if column == 5 and point.security in ('Open', 'Legacy privacy', 'WPA'):
                return QColor(self.colors.warn)
            if column == 6 or not point.recent(session_time()) and not active:
                return QColor(self.colors.muted)
        if role == ROLE.FontRole and column in (1, 2):
            return mono()


class SignalDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        p = index.data(ROLE.UserRole)
        if not p or option.rect.width() < 87:
            return
        model = index.model().sourceModel()
        c = model.colors
        fill = c.good if p.path == model.current else c.rx or c.accent
        painter.save()
        for i in range(5):
            h = 4 + 3 * i
            colour = fill if p.signal > 20 * i else tint(c.panel, c.muted, .31)
            painter.fillRect(option.rect.x() + 9 + i * 7, option.rect.center().y() + 8 - h, 5, h, QColor(colour))
        painter.restore()


class SignalPlot(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.values = ()
        self.setMinimumSize(212, 70)
        self.setMaximumHeight(88)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setToolTip('Most recent 24 observations for this BSSID. Each sample has equal width. Scale 0–100%.')

    def present(self, points):
        self.values = tuple(points)
        self.setAccessibleName('Signal history in percent  ' + ', '.join(str(s) for s in points))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        c = self.owner.colors
        r = self.rect().adjusted(8, 25, -10, -6)
        painter.setFont(mono(11))
        painter.setPen(QColor(c.muted))
        painter.drawText(8, 15, 'SIGNAL  ·  0–100%')
        for y in (r.top(), r.center().y(), r.bottom()):
            painter.setPen(QColor(c.border))
            painter.drawLine(r.left(), y, r.right(), y)
        if self.values:
            ink = QColor(c.rx or c.accent)
            painter.setPen(ink)
            delta = self.values[-1] - self.values[0]
            caption = (f'{delta:+} pts' if len(self.values) > 1 else 'First sample')
            painter.drawText(r.right()-painter.fontMetrics().horizontalAdvance(caption), 15, caption)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            path = QPolygonF([QPointF(r.right() - (len(self.values)-1-i)*r.width()/max(5, len(self.values)-1),
                                      r.bottom()-s*(r.height()-1)/100) for i, s in enumerate(self.values)])
            painter.setPen(QPen(ink, 2))
            painter.drawPolyline(path)
            painter.setBrush(ink)
            for p in path:
                painter.drawEllipse(p, 2, 2)
            if len(path) == 1:
                painter.setPen(QColor(c.muted))
                painter.drawText(r, Qt.AlignmentFlag.AlignCenter, 'Scan again to compare')
        painter.end()


class WifiWindow(QDialog):
    access_changed = Signal()

    def __init__(self, parent, theme, colors):
        super().__init__(parent)
        self.setWindowTitle('Wi-Fi networks · LinkWatch')
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.theme, self.colors = theme, colors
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
        self.timer.timeout.connect(self._repeat)
        self.ticker = QTimer(self)
        self.ticker.setInterval(5000)
        self.ticker.timeout.connect(self._ages)
        self.repeating = False
        self.setMinimumSize(700, 455)
        self.resize(QSize(985, 615).boundedTo(self.screen().availableGeometry().size() - QSize(30, 66)))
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
        self.repeat.setAccessibleName('Interval after starting a scan')
        for sec in (0, 15, 30, 60):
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
        self.search.setPlaceholderText('Search SSID, BSSID, band or security…')
        self.search.setAccessibleName('Filter Wi-Fi results')
        self.search.textChanged.connect(self._filter)
        filters.addWidget(self.search, 1)
        self.same = _button('Same SSID', self._same)
        self.same.setToolTip('Compare access points with exactly the selected network name')
        self.same.setCheckable(True)
        filters.addWidget(self.same)
        self.band = TraceChoice()
        self.band.setAccessibleName('Filter frequency band')
        self.band.addItem('All bands', '')
        for band in BANDS:
            self.band.addItem(band, band)
        self.band.currentIndexChanged.connect(self._filter)
        filters.addWidget(self.band)
        self.count = _text('', 'muted')
        filters.addWidget(self.count)
        self.stack = QStackedLayout()
        body.addLayout(self.stack, 1)
        self.table = QTableView()
        self.model = PointTable(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSortRole(SORT)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(2, SignalDelegate(self.table))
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
        header.setMinimumSectionSize(55)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i, width in enumerate((177, 108, 96, 60, 134, 111), 1):
            self.table.setColumnWidth(i, width)
        self.table.selectionModel().selectionChanged.connect(self._controls)
        self.table.doubleClicked.connect(self._primary)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context)
        self.stack.addWidget(self.table)
        self.empty = _text('Reading Wi-Fi interfaces…', 'muted')
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty)
        info = QFrame()
        info.setObjectName('metric')
        detail = QHBoxLayout(info)
        detail.setContentsMargins(12, 5, 12, 5)
        self.info = _text()
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        detail.addWidget(self.info, 3)
        self.plot = SignalPlot(self)
        detail.addWidget(self.plot, 2)
        body.addWidget(info)
        actions = QHBoxLayout()
        body.addLayout(actions)
        self.copy = _button('Copy BSSID', self._copy)
        self.forget = _button('Forget…', lambda: self._open('Forget'))
        self.edit = _button('Edit configuration…', lambda: self._open('Edit'))
        self.connect_button = _button('Connect…', self._primary)
        self.connect_button.setObjectName('tracePrimary')
        actions.addWidget(self.copy)
        actions.addStretch()
        for button in (self.forget, self.edit, self.connect_button):
            actions.addWidget(button)
        self.status = _text('', 'muted')
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(23)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.status)
        for key, callback in (('Ctrl+F', self._focus_search), ('F5', self.refresh), ('Ctrl+C', self._copy)):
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
        self.table.viewport().update()
        self.plot.update()
        self._link()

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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'table'):
            self.table.setColumnHidden(6, self.width() < 900)
            self.table.setColumnHidden(4, self.width() < 804)
            self.table.setColumnHidden(3, self.width() < 755)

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
        self.history.clear()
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
            self.model.dataChanged.emit(self.model.index(0, 6), self.model.index(len(self.model.rows)-1, 6))
        self._controls()

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _submit(self, work, done, message):
        if self.job.isActive() or not self.isVisible():
            return
        token = self.cancel = Event()
        client = Network(token)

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
        self._submit(lambda client: client.read(), self._read, 'Reading Wi-Fi interfaces and cached results…')

    def _read(self, devices, error):
        self._set_devices(devices or ())
        if error:
            self.empty.setText(error)
        self._status(error or self._note(), bool(error))

    def _note(self):
        radio = self.radio
        if not radio:
            return 'Wi-Fi needs a wireless interface managed by NetworkManager.'
        if radio.unavailable:
            return radio.unavailable
        note = 'Cached results. Choose Scan now for a fresh reading.'
        if radio.scanned >= 0:
            note = 'Last scan  ·  ' + _age(max(0, session_time() - radio.scanned/1000)) + '  ·  ' + note
        return note + (f'   {radio.skipped} incomplete entries skipped.' if radio.skipped else '')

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
                    samples.append((point.seen, point.signal))
                    self.history.move_to_end(key)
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

        self._submit(lambda client: client.scan(radio), scanned, f'Scanning on {radio.name}…')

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
            self.link.setText(f'●  {current.name}   ·   {current.signal}%')
            self.link.setStyleSheet(f'color: {self.colors.good}; font-weight: 600;')
            self.link.setToolTip(escape(current.name + '  ·  ' + current.bssid))
        else:
            self.link.setText('Disconnected' if self.radio and self.radio.state == 30 else '')
            self.link.setToolTip('')
            self.link.setStyleSheet('')

    def _controls(self):
        self._link()
        p, radio = self._selected(), self.radio
        busy = self.job.isActive() or self.dialog is not None
        available = bool(radio and not radio.unavailable)
        self.interfaces.setEnabled(not busy and bool(self.devices))
        self.reload.setEnabled(not busy)
        self.scan.setEnabled(available and (not busy or self.repeating))
        self.scan.setText('Stop scans' if self.repeating else 'Start scans' if self.repeat.currentData() else 'Scan now')
        self.repeat.setEnabled(available and not busy)
        self.same.setEnabled(self.same.isChecked() or bool(p and any(p.ssid)))
        self.copy.setEnabled(bool(p))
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
        note = ('Connected  ·  ' if connected else '') + p.name
        title = self.info.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, max(210, self.info.width()-10))
        self.info.setText(f'{title}\n{p.bssid}   ·   {p.signal}%  ·  {p.security}\n'
                          f'{p.freq} MHz  ·  Ch {channel(p.freq)[1] or "—"}{rate}')
        self.info.setToolTip(escape(note + '  ·  ' + p.bssid))
        self.plot.present(tuple(value for _, value in self.history.get((radio.path, p.key), ())))

    def _copy(self):
        point = self._selected()
        if point:
            QApplication.clipboard().setText(point.bssid)
            self._status('Copied the selected access point’s BSSID.')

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
                self._set_devices(devices or ())
                self._status('  '.join(x for x in (error or message, read_error) if x),
                             bool(error or read_error))

            self._submit(lambda client: client.read(), checked, 'Checking the current Wi-Fi connection…')

        self._submit(lambda client: client.apply(proposal), applied,
                     'Waiting for NetworkManager. Check your desktop for authentication prompts.')
