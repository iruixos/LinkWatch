"""Qt 6 tray application for the LinkWatch monitoring core."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime
from html import escape
import hashlib
import json
import math
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import (QEvent, QObject, QProcess, QTimer, Qt, Signal, QUrl, QLockFile, QMetaObject, Q_ARG,
                            QPointF, QRectF, qVersion)
from PySide6.QtGui import (QColor, QDesktopServices, QIcon, QPainter, QPalette, QPen,
                           QPixmap, QPainterPath, QLinearGradient, QBrush, QKeySequence)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QComboBox, QLineEdit, QDialog,
    QFrame, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QPlainTextEdit, QSystemTrayIcon, QMenu,
    QMessageBox, QFileDialog, QScrollArea, QSizePolicy, QTabWidget)

from .appearance import appearance, stylesheet
from .activityview import ActivityPage
from .preferences import SettingsDialog
from .startup import APP_ID, save_preferences
from .traffic import TrafficClassifier
from .trafficgraph import TrafficGraph
from .brandcredit import BrandCredit, VersionButton
from .brandheader import BrandHeader
from .header_art import brand_icon
from .updates import EXIT_UPDATE, UpdateDialog, parent_channel
from .core import (APP, PROFILE, VERSION, Settings, Snapshot, Event, Store, LABELS,
    config_dir, state_dir, boot_id, snapshot, journal_event,
    changes, counter_delta, byte_rates, duration, local_time, export_csv, csv_text, sampled_uptime)
from .hardware import collect, hardware_changes, Hardware, SUMMARY, module_alarms
from .neighbors import collect_neighbors
from .discovery import (discover, inventory_signature, startup_selection, bind_adapter, choose_interface,
                        default_routes, needs_review, learn_speed, wireless_rate, adapter_identity)

LOG = logging.getLogger('linkwatch')


def fatal_error_hook(app, log_file):
    """Keep the first traceback and end the event loop, including during startup."""
    exiting = False

    def handle(exc_type, exc_value, traceback):
        nonlocal exiting
        if exiting:
            return
        exiting = True
        try:
            LOG.error('Unexpected application error', exc_info=(exc_type, exc_value, traceback))
            try:
                log_file.flush()
                os.fsync(log_file.stream.fileno())
            except OSError:
                pass  # The launching terminal still receives the original traceback.
            sys.__excepthook__(exc_type, exc_value, traceback)
        finally:
            # Queue an exit on the application thread so it also works before exec().
            QMetaObject.invokeMethod(app, 'exit', Qt.ConnectionType.QueuedConnection, Q_ARG(int, 1))

    return handle


def icon_for(color: str, colors=None) -> QIcon:
    # Keep the port and status lamp legible against the face on either desktop.
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    colors = colors or appearance('Dark', 'Pink')
    gradient = QLinearGradient(8, 8, 56, 56)
    gradient.setColorAt(0, QColor(colors.brand[0]))
    gradient.setColorAt(1, QColor(colors.brand[-1]))
    p.setPen(QPen(QBrush(gradient), 4))
    p.setBrush(QColor(colors.bg))
    p.drawRoundedRect(QRectF(5, 5, 54, 54), 13, 13)
    p.setPen(QPen(QColor(color), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    path = QPainterPath(QPointF(15, 20))
    for x, y in [(49, 20), (49, 38), (40, 38), (40, 46), (24, 46), (24, 38), (15, 38), (15, 20)]:
        path.lineTo(x, y)
    p.drawPath(path)
    for x in (23, 29, 35, 41):
        p.drawLine(QPointF(x, 21), QPointF(x, 28))
    p.setPen(QPen(QColor(colors.bg), 2))
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(43, 43, 15, 15))
    p.end()
    return QIcon(pix)


def label(text: str = '', role: str = '') -> QLabel:
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        item.setProperty('role', role)
    return item


class AdapterTitle(QLabel):
    """Keep the full device name accessible while fitting a single header line."""
    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setStyleSheet('font-size: 15px; font-weight: 600;')

    def setText(self, text):
        super().setText(text)
        self.setToolTip(f'<span>{escape(text)}</span>')
        self.setAccessibleName(text)

    def paintEvent(self, _event):
        bounds = self.contentsRect()
        display = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, bounds.width())
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(bounds, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, display)
        painter.end()


class DashboardPage(QWidget):
    def heightForWidth(self, width):
        # QScrollArea otherwise scrolls to accommodate the table's preferred
        # height even when the entries and controls already have room.
        return self.layout().minimumHeightForWidth(width)


class DashboardCard(QFrame):
    """Draw decorative edges inside existing padding so themes never move the controls."""
    def __init__(self, name='panel'):
        super().__init__()
        self.setObjectName(name)
        self.developer = False
        self.stripe = None

    def set_stripe(self, colour):
        if self.stripe != colour:
            self.stripe = colour
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.developer:
            p = QPainter(self)
            w, h = self.width(), self.height()
            ink = QColor('#111317')
            p.fillRect(0, 0, w, 2, ink)
            p.fillRect(0, 0, 2, h, ink)
            p.fillRect(w - 4, 0, 4, h, ink)
            p.fillRect(0, h - 4, w, 4, ink)
            p.end()
            return
        if not self.stripe:
            return
        right = self.width() - 1
        bottom = self.height() - 1
        end = max(label.x() + label.sizeHint().width() for label in self.findChildren(QLabel))
        span = min(right - end - 8, bottom * .94, max(10, (self.width() - 178) * .90))
        if span < 5:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = QColor(self.stripe)
        for pos, opacity in ((1., 55), (.87, 122), (.76, 255)):
            x = right - pos * span
            face = QPainterPath(QPointF(x, bottom))
            face.lineTo(x + span * .55, 1)
            face.lineTo(right, 1)
            face.lineTo(right, bottom)
            ink.setAlpha(opacity)
            p.fillPath(face, ink)
        p.end()


def speed_text(speed: int | None) -> str:
    if speed is None:
        return '—'
    return f'{speed / 1000:g} Gbps' if speed >= 1000 else f'{speed:,} Mbps'


class JournalReader(QObject):
    """Asynchronous journal probe, boot replay, and live follow; never calls sudo."""
    record = Signal(dict)
    status = Signal(str, str)  # state, detail

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process: QProcess | None = None
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.start)
        self.probe_timeout = QTimer(self)
        self.probe_timeout.setSingleShot(True)
        self.probe_timeout.timeout.connect(self._timeout)
        self.buffer = b''
        self.stderr = ''
        self.stopped = True
        self.mode = 'probe'

    def _dispose(self):
        self.probe_timeout.stop()
        if self.process is not None:
            proc, self.process = self.process, None
            proc.blockSignals(True)
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
                proc.waitForFinished(800)
            proc.deleteLater()

    def stop(self):
        self.stopped = True
        self.retry.stop()
        self._dispose()

    def start(self):
        self.retry.stop()
        self._dispose()
        self.stopped = False
        self.status.emit('checking', 'Checking access to the system kernel journal…')
        self._spawn('probe')

    def _spawn(self, mode):
        self.mode = mode
        self.buffer = b''
        self.stderr = ''
        proc = QProcess(self)
        self.process = proc
        proc.readyReadStandardOutput.connect(self._stdout)
        proc.readyReadStandardError.connect(self._stderr)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._process_error)
        proc.started.connect(self._started)
        args = ['--system', '-k', '-b', '--no-pager', '--output=json', '--output-fields=MESSAGE']
        args += ['-n', '1'] if mode == 'probe' else ['-f', '-n', 'all']
        proc.start('journalctl', args)
        if mode == 'probe':
            self.probe_timeout.start(5000)

    def _started(self):
        if self.mode == 'follow':
            self.status.emit('live', 'Kernel journal connected · replaying current boot and following live')

    def _stdout(self, final=False):
        proc = self.process
        if proc is None:
            return
        self.buffer += bytes(proc.readAllStandardOutput())
        if self.mode == 'probe':
            return
        lines = self.buffer.split(b'\n')
        self.buffer = lines.pop()
        if final and self.buffer:
            lines.append(self.buffer)
            self.buffer = b''
        for line in lines:
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    self.record.emit(value)
            except (ValueError, UnicodeError):
                LOG.debug('Ignored non-JSON journal line')
        if len(self.buffer) > 2_000_000:
            self.buffer = b''
            LOG.warning('Discarded oversized journal record')

    def _stderr(self):
        if self.process is not None:
            self.stderr = (self.stderr + bytes(self.process.readAllStandardError()).decode('utf-8', 'replace'))[-4000:]

    def _timeout(self):
        self._unavailable('Kernel journal access probe timed out.')

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._unavailable('Could not start journalctl. Check that systemd is installed.')

    def _finished(self, exit_code, _exit_status):
        if self.stopped or self.process is None:
            return
        self._stdout(final=True)
        self._stderr()
        self.probe_timeout.stop()
        if self.mode == 'probe':
            ok = False
            for line in self.buffer.splitlines():
                try:
                    record = json.loads(line)
                    if isinstance(record, dict) and '__CURSOR' in record:
                        ok = True
                except (ValueError, UnicodeError):
                    continue
            if ok and exit_code == 0:
                self._dispose()
                self._spawn('follow')
                return
            self._unavailable('No readable kernel entries. Check journal permissions; see README.')
        else:
            self._unavailable(f'Kernel journal stream stopped (exit {exit_code}); retrying.')

    def _unavailable(self, reason):
        if self.stderr.strip():
            LOG.warning('%s %s', reason, self.stderr.strip())
        else:
            LOG.warning('%s', reason)
        self._dispose()
        self.status.emit('unavailable', reason + ' Sampled monitoring remains active.')
        if not self.stopped:
            self.retry.start(30000)


class OutageChart(QWidget):
    """Rolling equal-width hourly/daily buckets of recorded link-down events."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(88)
        self.setMaximumHeight(106)
        self.counts = []
        self.days = 1
        self.colors = appearance('Dark', 'Pink')

    def set_data(self, rows, now, days):
        self.days=days
        n=24 if days==1 else 7
        start=now-days*86400
        width=days*86400/n
        self.counts=[0]*n
        for o in rows:
            if start<=o.start<=now:
                self.counts[min(n-1,int((o.start-start)/width))]+=1
        self.update()

    def paintEvent(self, event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h=self.width(),self.height()
        font = self.font()
        font.setPointSize(9)
        p.setFont(font)
        p.setPen(QColor(self.colors.muted))
        p.drawText(QRectF(4,0,w-8,17),Qt.AlignmentFlag.AlignLeft,'Recorded link losses · '+('hourly' if self.days==1 else 'daily')+' buckets')
        if self.counts:
            peak=max(1,max(self.counts)); step=(w-24)/len(self.counts)
            for i,value in enumerate(self.counts):
                x=12+i*step; barh=(h-58)*value/peak
                p.fillRect(QRectF(x+2,h-22-max(1,barh),max(1,step-4),max(1,barh)),QColor(self.colors.accent if value else self.colors.border))
                if value:
                    p.setPen(QColor(self.colors.fg)); p.drawText(QRectF(x,h-38-barh,step,16),Qt.AlignmentFlag.AlignHCenter,str(value))
            p.setPen(QColor(self.colors.muted)); p.drawText(QRectF(12,h-18,w-24,16),Qt.AlignmentFlag.AlignLeft,f'{self.days*24}h ago')
            p.drawText(QRectF(12,h-18,w-24,16),Qt.AlignmentFlag.AlignRight,'Now')
        p.end()


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, store: Store, current_boot: str, adapters=None):
        super().__init__()
        self.settings = settings
        self.adapters = adapters if adapters is not None else discover()
        self.waiting_for_adapter = settings.auto_select and not self.adapters
        self.inventory_at = 0.0
        self.review_announced = False
        self.preferences_open = False
        self.wifi_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='linkwatch-wifi')
        self.wifi_future = None
        self.wifi_generation = 0
        self.wifi_cached = None
        self.wifi_at = 0.0
        self.neighbor_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='linkwatch-lldp')
        self.neighbor_future = None
        self.store = store
        self.boot = current_boot
        self.previous: Snapshot | None = None
        self.current = Snapshot(settings.interface)
        self.journal_state = 'checking'
        self.journal_detail = ''
        self.last_alert: dict[str, float] = {}
        self.stats_revision = -1
        self.event_revision = -1
        self.displayed_rows = []
        self.stats = None
        self.allow_close = False
        self.session_start = time.monotonic()
        self.traffic_classifier = TrafficClassifier()
        self.hw_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='linkwatch-hardware')
        self.hw_future = None
        self.hw_generation = 0
        self.hw_next = 0.0
        self.hw_meta_next = 0.0
        self.hardware = Hardware(settings.interface)
        self.hw_previous = None
        self.hw_status_previous = None
        self.hw_future_generation = None
        self.outage_revision = -1
        self.outage_rows = []
        self.uptime_at = 0.0
        self.prune_at = 0.0
        self.setWindowTitle(f'{APP}  ·  {VERSION}')
        self.resize(1160, 830)
        self.setMinimumSize(850, 680)
        self.updates = UpdateDialog(self)
        self._build()
        self.apply_theme()
        self._setup_tray()
        self.pulse_timer = QTimer(self)
        self.pulse_timer.timeout.connect(self.pulse_preferences)
        self.pulse_timer.setInterval(90)
        self.journal = JournalReader(self)
        self.journal.record.connect(self.on_journal_record)
        self.journal.status.connect(self.on_journal_status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.refresh_timer = QTimer(self)
        # Drain the helper even when graph samples are a full minute apart.
        self.refresh_timer.timeout.connect(self.traffic_classifier.drain)
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.timeout.connect(self.updates.show_pending)
        self.refresh_timer.start(1000)
        self.start_monitor()

    def _build(self):
        dashboard = QScrollArea()
        dashboard.setFrameShape(QFrame.Shape.NoFrame)
        dashboard.setWidgetResizable(True)
        dashboard.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCentralWidget(dashboard)
        body = DashboardPage()
        body.setObjectName('body')
        body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        page = QVBoxLayout(body)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        self.banner = BrandHeader('LinkWatch', 'network-hardware.svg')
        page.addWidget(self.banner)
        outer = QVBoxLayout()
        outer.setContentsMargins(20, 8, 20, 8)
        outer.setSpacing(7)
        page.addLayout(outer, 1)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(12)
        toolbar.addWidget(label('MONITORED ADAPTER', 'section'))
        self.adapter_title = AdapterTitle()
        toolbar.addWidget(self.adapter_title, 1)
        self.prefs = QPushButton('Preferences')
        self.prefs.clicked.connect(self.open_preferences)
        toolbar.addWidget(self.prefs)
        outer.addLayout(toolbar)

        metrics = QGridLayout()
        metrics.setSpacing(9)
        self.metrics = {}
        for i, (key, title, sub) in enumerate([
            ('link', 'CURRENT LINK', 'Read from the interface'), ('speed', 'NEGOTIATED SPEED', 'Target speed'),
            ('outages', 'KERNEL LINK LOSSES', 'Current boot · journal only'),
            ('downtime', 'COMPLETED DOWNTIME', 'Current boot · journal only')]):
            panel = DashboardCard('metric')
            box = QVBoxLayout(panel)
            box.setContentsMargins(13, 10, 13, 10)
            box.setSpacing(3)
            box.addWidget(label(title, 'section'))
            val = label('—', 'value')
            detail = label(sub, 'muted')
            box.addWidget(val)
            box.addWidget(detail)
            self.metrics[key] = (val, detail)
            metrics.addWidget(panel, 0, i)
            metrics.setColumnStretch(i, 1)
        outer.addLayout(metrics)

        mid = QHBoxLayout()
        mid.setSpacing(10)
        info = DashboardCard()
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.setSpacing(6)
        info_layout.addWidget(label('ADAPTER TELEMETRY', 'section'))
        self.adapter_info = label('Reading adapter…')
        self.adapter_info.setWordWrap(True)
        self.adapter_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_layout.addWidget(self.adapter_info)
        self.neighbor_info = AdapterTitle()
        self.neighbor_info.setStyleSheet('')
        info_layout.addWidget(self.neighbor_info)
        self.counter_info = label('', 'muted')
        self.counter_info.setWordWrap(True)
        self.counter_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_layout.addWidget(self.counter_info)
        info_layout.addStretch()
        mid.addWidget(info, 2)
        traffic = DashboardCard()
        tv = QVBoxLayout(traffic)
        tv.setContentsMargins(12, 10, 12, 8)
        tv.setSpacing(3)
        self.graph = TrafficGraph()
        self.graph.set_mode(self.settings.traffic_view)
        tv.addWidget(self.graph, 1)
        mid.addWidget(traffic, 3)
        outer.addLayout(mid)

        status_panel = DashboardCard()
        status_layout = QVBoxLayout(status_panel)
        status_layout.setContentsMargins(12, 8, 12, 8)
        status_layout.setSpacing(3)
        self.journal_label = label('Kernel journal · checking')
        self.journal_label.setWordWrap(True)
        self.journal_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        status_layout.addWidget(self.journal_label)
        self.status_detail = label('Sampled carrier / counters are separate observations, not additional kernel outages.', 'muted')
        self.status_detail.setWordWrap(True)
        status_layout.addWidget(self.status_detail)
        outer.addWidget(status_panel)

        history = DashboardCard()
        history_box = QVBoxLayout(history)
        history_box.setContentsMargins(12, 10, 12, 10)
        history_box.setSpacing(8)
        bar = QHBoxLayout()
        bar.addWidget(label('EVENT HISTORY', 'section'))
        bar.addStretch()
        self.scope = QComboBox()
        self.scope.addItems(['This boot', 'All boots'])
        self.severity = QComboBox()
        self.severity.addItems(['All severities', 'Critical', 'Warning', 'Info'])
        self.source = QComboBox()
        self.source.addItems(['All sources', 'Kernel', 'Sampled', 'Monitor', 'Hardware', 'LLDP'])
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search events…')
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(210)
        export = QPushButton('Export CSV')
        export.clicked.connect(self.export_history)
        for widget in (self.scope, self.severity, self.source, self.search, export):
            bar.addWidget(widget)
        history_box.addLayout(bar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Local time', 'Severity', 'Source', 'Event', 'Details'])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        # Leave room for the footer at the default window height while retaining
        # at least two complete rows under the column headings.
        self.table.setMinimumHeight(110)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(False)
        self.table.itemSelectionChanged.connect(self.show_selected)
        history_box.addWidget(self.table, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(78)
        self.detail.setAccessibleName('Selected event details')
        self.detail.hide()
        history_box.addWidget(self.detail)
        bottom = QHBoxLayout()
        self.history_count = label('Newest 500 matching records shown.', 'muted')
        bottom.addWidget(self.history_count)
        bottom.addStretch()
        open_logs = QPushButton('Open data folder')
        open_logs.clicked.connect(self.open_data)
        bottom.addWidget(open_logs)
        history_box.addLayout(bottom)
        self.tabs = QTabWidget()
        self.tabs.addTab(history, 'Events')
        self.tabs.addTab(self.build_outages(), 'Outages && stability')
        self.tabs.addTab(self.build_hardware(), 'Hardware diagnostics')
        self.activity = ActivityPage(self.boot, data_path=self.store.path.with_name('activity.sqlite3'))
        self.activity.configure(self.settings)
        self.activity.usage.preferences.connect(lambda: self.open_preferences(monitoring=True))
        self.activity.clear_failed.connect(lambda: QMessageBox.warning(
            self, APP, 'Could not clear saved usage. Check access to the data folder and try again. '
            'Events and outage history are unchanged.'))
        self.tabs.addTab(self.activity, 'Network activity')
        self.fit_active_tab()
        self.tabs.currentChanged.connect(self.tab_changed)
        outer.addWidget(self.tabs, 1)
        footer = QHBoxLayout()
        footer.setSpacing(4)
        self.brand_credit = BrandCredit()
        footer.addWidget(self.brand_credit)
        self.version_label = VersionButton(VERSION)
        self.version_label.clicked.connect(self.updates.present)
        self.updates.ready_changed.connect(self.version_label.set_ready)
        self.updates.download_changed.connect(self.version_label.set_download)
        footer.addWidget(self.version_label)
        footer.addWidget(label('·  read-only monitoring', 'muted'))
        footer.addStretch()
        self.session_label = label('', 'muted')
        footer.addWidget(self.session_label)
        outer.addLayout(footer)
        dashboard.setWidget(body)
        for widget in (self.scope, self.severity, self.source):
            widget.currentIndexChanged.connect(self.invalidate_history)
        self.search.textChanged.connect(self.invalidate_history)

    def build_outages(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10,8,10,8)
        row = QHBoxLayout()
        row.addWidget(label('KERNEL OUTAGES  ·  RELATED OBSERVATIONS', 'section'))
        row.addStretch()
        self.outage_scope = QComboBox()
        self.outage_scope.addItems(['24 hours', '7 days', 'This boot', 'All retained'])
        self.outage_scope.currentIndexChanged.connect(self.invalidate_outages)
        row.addWidget(self.outage_scope)
        export = QPushButton('Export outages CSV')
        export.clicked.connect(self.export_outages)
        row.addWidget(export)
        layout.addLayout(row)
        self.stability = label('Loading retained history…', 'muted')
        self.stability.setWordWrap(True)
        layout.addWidget(self.stability)
        self.outage_chart = OutageChart()
        layout.addWidget(self.outage_chart)
        self.outage_table = QTableWidget(0,5)
        self.outage_table.setHorizontalHeaderLabels(['Link lost (local)', 'Restored (local)', 'Duration', 'Boot', 'Recovery'])
        self.outage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.outage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.outage_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.outage_table.setAlternatingRowColors(True)
        self.outage_table.verticalHeader().hide()
        self.outage_table.setWordWrap(False)
        h = self.outage_table.horizontalHeader()
        for i in range(4): h.setSectionResizeMode(i,QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
        self.outage_table.itemSelectionChanged.connect(self.show_outage)
        layout.addWidget(self.outage_table,1)
        self.outage_detail = QPlainTextEdit()
        self.outage_detail.setReadOnly(True)
        self.outage_detail.setMaximumHeight(116)
        self.outage_detail.setPlaceholderText('Select an outage for related observations and traffic context.')
        layout.addWidget(self.outage_detail)
        return panel

    def build_hardware(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10,8,10,8)
        bar = QHBoxLayout()
        bar.addWidget(label('DRIVER / FIRMWARE / TRANSCEIVER', 'section'))
        bar.addStretch()
        refresh = QPushButton('Refresh hardware')
        refresh.clicked.connect(self.force_hardware)
        bar.addWidget(refresh)
        export = QPushButton('Export diagnostic report')
        export.clicked.connect(self.export_diagnostics)
        bar.addWidget(export)
        layout.addLayout(bar)
        self.hardware_status = label('Waiting for hardware sample…','muted')
        self.hardware_status.setWordWrap(True)
        layout.addWidget(self.hardware_status)
        self.hardware_text = QPlainTextEdit()
        self.hardware_text.setReadOnly(True)
        layout.addWidget(self.hardware_text,1)
        return panel

    def force_hardware(self):
        self.hw_next = self.hw_meta_next = 0.0
        self.tick_hardware()

    def tick_hardware(self):
        if self.current.state == 'MISSING':
            return
        now = time.monotonic()
        if self.hw_future is not None:
            if not self.hw_future.done(): return
            future, self.hw_future = self.hw_future, None
            if self.hw_future_generation == self.hw_generation:
                try:
                    result = future.result()
                except Exception:
                    LOG.exception('Hardware sample failed')
                    self.hw_previous = None
                    self.hardware_status.setText('Hardware sample failed; see app.log. Retrying.')
                else:
                    # Metadata is refreshed independently; failed queries must not pretend to be zero.
                    previous = self.hardware
                    info = result.info if 'driver' in result.status else previous.info
                    module = result.module if 'module' in result.status else previous.module
                    self.hardware = Hardware(result.interface, result.timestamp, result.mono,
                                             result.stats, info, module, {**previous.status, **result.status})
                    for event in hardware_changes(self.hw_previous, result, self.boot) + module_alarms(previous, result, self.boot):
                        self.store.add(event)
                        self.notify(event)
                    self.hw_previous = result if result.stats else None
                    ok = result.status.get('stats') == 'Available'
                    if ok != self.hw_status_previous:
                        self.store.add(Event(result.interface,self.boot,result.timestamp,'monitor',
                            'info' if ok else 'warning','monitor', 'Hardware counters: '+result.status.get('stats','Unknown')))
                        self.hw_status_previous = ok
                    self.render_hardware()
        if now >= self.hw_next:
            meta = now >= self.hw_meta_next
            self.hw_future_generation = self.hw_generation
            self.hw_future = self.hw_pool.submit(collect, self.settings.interface, meta)
            self.hw_next = now + self.settings.hardware_interval
            if meta: self.hw_meta_next = now + max(60,self.settings.hardware_interval)

    def render_hardware(self):
        hw = self.hardware
        if self.current.state == 'MISSING':
            self.hardware_status.setText('Waiting for the monitored adapter…')
            self.hardware_text.clear()
            return
        self.hardware_status.setText('  ·  '.join(f'{k}: {v}' for k,v in hw.status.items()) or 'Waiting for hardware sample…')
        lines = [f'Adapter: {hw.interface}  |  Last result: {local_time(hw.timestamp) if hw.status else "—"}', '', 'DRIVER & BUS']
        lines.extend(f'{k}: {v}' for k,v in hw.info.items())
        if not hw.info:
            lines.append('Waiting for driver information…' if not hw.status else 'Driver information unavailable.')
        if not self.current.wireless or hw.module:
            lines.extend(['', 'MODULE / TRANSCEIVER'])
            lines.extend(f'{k}: {v}' for k,v in hw.module.items())
            if not hw.module:
                lines.append('Optical or cable sensor data unavailable.')
        selected = [k for k in SUMMARY if k in hw.stats]
        if selected:
            lines.extend(['', 'SELECTED HARDWARE COUNTERS', 'These readings do not count as outages.'])
            lines.extend(f'{k}: {hw.stats[k]:,}' for k in selected)
        if hw.stats:
            lines.extend(['', 'ALL DRIVER STATISTICS'])
            lines.extend(f'{k}: {v:,}' for k,v in sorted(hw.stats.items()))
        elif hw.status and self.current.interface == hw.interface and self.current.counters:
            lines.extend(['', 'LINUX INTERFACE COUNTERS', 'Driver statistics unavailable. Showing the latest Linux sample.'])
            lines.extend(f'{k}: {v:,}' for k, v in sorted(self.current.counters.items()))
        scroll = self.hardware_text.verticalScrollBar()
        pos = scroll.value()
        self.hardware_text.setPlainText('\n'.join(lines))
        scroll.setValue(pos)

    def fit_active_tab(self):
        # A hidden chart or details pane should not dictate the other tabs' height.
        for i in range(self.tabs.count()):
            vertical = QSizePolicy.Policy.Preferred if i == self.tabs.currentIndex() else QSizePolicy.Policy.Ignored
            self.tabs.widget(i).setSizePolicy(QSizePolicy.Policy.Preferred, vertical)

    def tab_changed(self, *_):
        self.fit_active_tab()
        self.sync_activity()
        self.event_revision = -1
        self.outage_revision = -1
        self.refresh()

    def invalidate_outages(self, *_):
        self.outage_revision = -1
        self.uptime_at = 0
        if self.isVisible(): self.refresh_outages()

    def selected_outages(self):
        idx = self.outage_scope.currentIndex()
        rows = self.store.outages(self.settings.interface, self.boot if idx == 2 else None)
        if idx in (0,1):
            cutoff = time.time() - (86400 if idx == 0 else 7*86400)
            rows = [o for o in rows if o.start >= cutoff]
        return rows

    def refresh_outages(self):
        now = time.time()
        if self.outage_revision != self.store.revision or now >= getattr(self,'outage_at',0):
            selected = self.outage_table.selectionModel().selectedRows()
            old = self.outage_rows[selected[0].row()] if selected else None
            rows = self.selected_outages()
            self.outage_rows = rows[:1000]
            self.outage_revision = self.store.revision
            self.outage_at = now + 60
            self.outage_table.blockSignals(True)
            self.outage_table.setRowCount(len(self.outage_rows))
            self.outage_table.setCurrentCell(-1, -1)
            for i,o in enumerate(self.outage_rows):
                cols = [local_time(o.start), local_time(o.end) if o.end is not None else 'No paired recovery',
                        duration(o.seconds), 'Current' if o.boot==self.boot else o.boot[:8], o.restored or 'Unpaired (not assumed active)']
                for j,text in enumerate(cols):
                    item = QTableWidgetItem(text)
                    item.setToolTip(f'<span>{escape(text)}</span>')
                    self.outage_table.setItem(i,j,item)
                if old is not None and (o.boot,o.start)==(old.boot,old.start): self.outage_table.selectRow(i)
            self.outage_table.blockSignals(False)
            self.show_outage()
            idx=self.outage_scope.currentIndex()
            days=7 if idx==1 else 1
            self.outage_chart.set_data(rows, now, days)
            self.boot_outages = self.store.outages(self.settings.interface, self.boot, chronological=True)
        if now >= self.uptime_at:
            self.uptime_at = now+60
            self.uptime_cache = []
            for days in (1,7):
                up,down,amb=sampled_uptime(self.store.samples(self.settings.interface,now-days*86400,now), max(3,self.settings.interval*1.5))
                known=up+down
                self.uptime_cache.append(f'{days*24}h sampled up: {up/known*100:.3f}% over {duration(known)} known ({duration(amb)} ambiguous)' if known else f'{days*24}h sampled up: insufficient data')
        ordered = self.boot_outages
        last_loss = ordered[-1] if ordered else None
        last = next((o for o in reversed(ordered) if o.seconds is not None), None)
        age = (time.monotonic()-last.end_mono if last.end_mono is not None else now-last.end) if last else None
        gaps=[]
        for a,b in zip(ordered,ordered[1:]):
            if a.end is not None:
                gap=b.start_mono-a.end_mono if a.end_mono is not None and b.start_mono is not None else b.start-a.end
                if gap>=0: gaps.append(gap)
        # A reported gap is not verified continuous uptime; retained journal may be incomplete.
        current_age = age if last_loss and last_loss.seconds is not None and self.current.state=='UP' and self.journal_state=='live' else None
        if current_age is not None and current_age>=0: gaps.append(current_age)
        gap_label=duration(max(gaps)) if gaps else '—'
        loss_age = (time.monotonic()-last_loss.start_mono if last_loss.start_mono is not None else now-last_loss.start) if last_loss else None
        self.stability.setText(f'Last recorded loss: {duration(max(0,loss_age)) + " ago" if loss_age is not None else "—"}  ·  Last recorded recovery: {duration(max(0,age)) + " ago" if age is not None else "—"}  ·  Longest reported gap this boot: {gap_label}\n'
            + '  |  '.join(self.uptime_cache) + '\nRetained journal only; sampled uptime excludes gaps, reboots and state transitions. Chart: '+('7 days' if self.outage_scope.currentIndex()==1 else '24 hours'))

    def show_outage(self):
        selected = self.outage_table.selectionModel().selectedRows()
        if not selected:
            self.outage_detail.clear(); return
        o=self.outage_rows[selected[0].row()]
        observations=self.store.related(self.settings.interface, o)
        lines=[f'Kernel outage: {local_time(o.start)} · {duration(o.seconds)} · boot {o.boot}',
               f'Related non-kernel observations (±10s; association, not additional outages): {len(observations)}']
        lines.extend(f'{local_time(r["timestamp"])} {r["source"]}: {r["message"]}' for r in reversed(observations[:50]))
        for title, wall, mono, offset in [('Before', o.start, o.start_mono, -60),
                                           ('After', o.end, o.end_mono, 60)]:
            if wall is None:
                continue
            boundary = wall if mono is None else mono
            lo, hi = sorted((boundary, boundary + offset))
            window = self.store.samples(self.settings.interface, lo, hi, o.boot, monotonic=mono is not None)
            samples = [r for r in window if r['rx'] is not None and r['tx'] is not None]
            if samples:
                lines.append(f'{title} (60s): {len(samples)} samples; RX peak {max(r["rx"] for r in samples):.1f}, TX peak {max(r["tx"] for r in samples):.1f} Mb/s')
                lines.extend(f'  {local_time(r["timestamp"])}  RX {r["rx"]:.1f}  TX {r["tx"]:.1f} Mb/s' for r in samples)
            else: lines.append(f'{title} (60s): no retained throughput samples')
        self.outage_detail.setPlainText('\n'.join(lines))

    def export_outages(self):
        import csv
        path,_=QFileDialog.getSaveFileName(self,'Export outages',str(Path.home()/f'linkwatch-outages-{self.settings.interface}.csv'),'CSV files (*.csv)')
        if not path: return
        try:
            rows=self.selected_outages()
            with open(path,'w',newline='',encoding='utf-8') as f:
                w=csv.writer(f); w.writerow(['boot','down_local','up_local','duration_seconds','recovery'])
                for o in rows:
                    w.writerow([csv_text(o.boot),local_time(o.start),local_time(o.end) if o.end is not None else '',o.seconds,csv_text(o.restored)])
            QMessageBox.information(self,APP,f'Exported {len(rows)} outages.')
        except OSError as e: QMessageBox.warning(self,APP,str(e))

    def export_diagnostics(self):
        if QMessageBox.question(self,APP,'Diagnostic export includes local hardware identifiers and raw kernel messages. Review before sharing. Continue?') != QMessageBox.StandardButton.Yes: return
        path,_=QFileDialog.getSaveFileName(self,'Export diagnostics',str(Path.home()/f'linkwatch-diagnostics-{self.settings.interface}.json'),'JSON files (*.json)')
        if not path: return
        try:
            now=time.time()
            report={'version':VERSION,'exported_at':datetime.now().astimezone().isoformat(),'settings':asdict(self.settings),
                'boot':self.boot,'journal_state':self.journal_state,'snapshot':asdict(self.current),'hardware':asdict(self.hardware),
                'outages':[asdict(o) for o in self.store.outages(self.settings.interface)],
                'recent_events_newest_first':[dict(r) for r in self.store.query(self.settings.interface,limit=2000,settings=self.settings)],
                'sampled_uptime':{str(d):dict(zip(('up_seconds','down_seconds','ambiguous_seconds'), sampled_uptime(self.store.samples(self.settings.interface,now-d*86400,now),max(3,self.settings.interval*1.5)))) for d in (1,7)}}
            Path(path).write_text(json.dumps(report,indent=2)+'\n')
            QMessageBox.information(self,APP,f'Diagnostic report exported to:\n{path}')
        except (OSError,ValueError) as e: QMessageBox.warning(self,APP,str(e))

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(icon_for(self.colors.warn, self.tray_palette), self)
        self.menu = QMenu()
        self.menu.addAction('Open LinkWatch', self.show_window)
        self.menu.addAction('Preferences', self.open_preferences)
        self.updates.attach_tray(self.menu)
        self.menu.addAction('Open data folder', self.open_data)
        self.menu.addAction('Export diagnostic report', self.export_diagnostics)
        self.menu.addSeparator()
        quit_action = self.menu.addAction('Quit monitoring', self.quit_app)
        quit_action.setShortcut(QKeySequence('Ctrl+Q'))
        self.addAction(quit_action)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.tray_clicked)
        self.tray.messageClicked.connect(self.show_window)
        self.tray.show()

    def apply_theme(self, theme=None, accent=None):
        # Preview a preference without changing the monitor's saved settings.
        theme = theme or self.settings.theme
        saved = self.settings.developer_highlight if theme == 'The Developer' else self.settings.accent
        self.colors = appearance(theme, accent or saved)
        app = QApplication.instance()
        colors = self.colors
        # Qt uses its native palette for check marks, arrows and popup selections.
        button, button_text = ('#e2eef6', '#102f44') if theme == 'Aero' else (colors.card, colors.fg)
        native = QPalette(QColor(button))
        role = QPalette.ColorRole
        for key, value in (
            (role.Window, colors.panel), (role.Base, colors.bg), (role.AlternateBase, colors.panel),
            (role.WindowText, colors.fg), (role.Text, colors.fg), (role.ButtonText, button_text),
            (role.Highlight, colors.selected), (role.HighlightedText, colors.bg),
            (role.ToolTipBase, colors.card), (role.ToolTipText, colors.fg),
            (role.Link, colors.accent), (role.PlaceholderText, colors.muted),
        ):
            native.setColor(key, QColor(value))
        app.setPalette(native)
        app.setStyleSheet(stylesheet(theme, colors))
        for card in self.findChildren(DashboardCard):
            card.developer = theme == 'The Developer'
            card.update()
        self.tray_palette = colors if theme in ('Skyline', 'The Developer') else None
        self.setWindowIcon(brand_icon(self.colors))
        self.version_label.set_appearance(self.colors)
        self.banner.set_appearance(theme, self.colors)
        self.brand_credit.set_appearance(self.colors)
        self.graph.set_appearance(self.colors)
        self.outage_chart.colors = self.colors
        self.outage_chart.update()
        self.activity.set_appearance(self.colors)
        # Severity colours are stored in table items. Reapply them at the next
        # visible history refresh, even if there are no new events.
        self.event_revision = -1
        if hasattr(self, 'tray'):
            self._tray_color = None
            self.update_status()

    def reset_hardware(self):
        # Discard outstanding results for a device that has left this slot.
        self.hw_generation += 1
        self.hw_next = self.hw_meta_next = 0.0
        self.hw_previous = None
        self.hw_status_previous = None
        self.hardware = Hardware(self.settings.interface)

    def start_monitor(self):
        self.activity.set_adapter(self.settings.interface, self.settings.adapter_id)
        self.reset_neighbor_query()
        self.last_neighbor = self.store.last_neighbors(self.settings.interface, self.settings.adapter_id)
        self.previous = None
        self.wifi_generation += 1
        self.wifi_cached = None
        self.wifi_at = 0.0
        self.reset_hardware()
        self.outage_revision = -1
        self.uptime_at = 0.0
        self.outage_rows = []
        self.outage_table.clearSelection()
        self.outage_detail.clear()
        self.current = self.read_current()
        self.learn_current_speed(self.current)
        self.last_alert.clear()
        self.graph.clear()
        self.traffic_classifier.start(self.settings.interface)
        self.graph.set_status(self.traffic_classifier.status)
        self.stats_revision = self.event_revision = -1
        self.adapter_title.setText(self.friendly_name())
        self.store.add(Event(self.settings.interface, self.boot, time.time(), 'monitor', 'info',
                             'monitor', f'Monitor started: {self.current.state}; driver {self.current.driver or "unknown"}; '
                             f'expected minimum {self.settings.expected_speed} Mbps; sample interval {self.settings.interval}s; '
                             f'device {self.friendly_name()}; startup selection {"automatic" if self.settings.auto_select else "pinned"}.'))
        if self.current.state == 'UP' and self.current.speed is not None and self.settings.expected_speed and self.current.speed < self.settings.expected_speed and not (self.current.wireless and self.settings.auto_speed):
            self.store.add(Event(self.settings.interface, self.boot, time.time(), 'sysfs', 'warning',
                                 'speed_low', f'Initial negotiated speed {self.current.speed:,} Mbps; expected at least {self.settings.expected_speed:,} Mbps.'))
        self.previous = self.current
        self.activity.adapter_baseline = self.current
        self.store.sample(self.current, self.boot, None)
        self.store.prune_samples(time.time())
        self.prune_at = time.monotonic() + 3600
        self.render_hardware()
        self.timer.start(self.settings.interval * 1000)
        self.journal.start()
        self.refresh()

    def on_journal_status(self, status, detail):
        previous = self.journal_state
        self.journal_state, self.journal_detail = status, detail
        if status == 'checking':
            # Each retry replays the whole boot. Keep outage evidence from
            # disconnected periods, but only notify for this connection.
            self.journal_live_after = time.monotonic()
        elif status == 'unavailable' and previous != 'unavailable':
            # Don't persist each identical 30s retry; only one monitor warning per state transition.
            if not getattr(self, '_journal_warned', False):
                self.store.add(Event(self.settings.interface, self.boot, time.time(), 'monitor', 'warning', 'monitor', detail))
            self._journal_warned = True
        elif status == 'live':
            self._journal_warned = False
        self.update_status()

    def on_journal_record(self, record):
        event = journal_event(record, self.settings.interface, self.current.pci, self.boot, self.settings)
        if event and self.store.add(event):
            # On boot replay, do not send desktop alerts for earlier events.
            if (event.boot == self.boot and event.monotonic is not None
                    and event.monotonic >= self.journal_live_after):
                self.notify(event)

    def friendly_name(self):
        if self.waiting_for_adapter and self.settings.auto_select:
            return 'Waiting for a network adapter…'
        item = self.adapters.get(self.settings.interface)
        return item.display(self.settings.aliases) if item else f'{self.settings.interface} (not present)'

    def persist_settings(self, new):
        if new == self.settings:
            return
        self.settings = new
        try:
            new.save()
        except OSError as exc:
            LOG.warning('Could not persist detected adapter settings: %s', exc)

    def learn_current_speed(self, current):
        self.persist_settings(learn_speed(self.settings, current))

    def read_current(self):
        current = snapshot(self.settings.interface)
        item = self.adapters.get(current.interface)
        if item and item.wireless:
            current = replace(current, wireless=True)
        # Include time asleep when deciding whether a worker result is fresh.
        now = time.clock_gettime(time.CLOCK_BOOTTIME)
        connected = current.wireless and current.state == 'UP'
        if self.wifi_future is not None and self.wifi_future.done():
            generation, future = self.wifi_future_generation, self.wifi_future
            self.wifi_future = None
            if generation == self.wifi_generation and connected:
                try:
                    value = future.result()
                except Exception:
                    LOG.exception('Wi-Fi rate query failed')
                    value = None
                self.wifi_cached = (self.wifi_started, value)
        if not connected:
            self.wifi_cached = None
            self.wifi_at = 0.0
            if self.previous and self.previous.wireless and self.previous.state == 'UP':
                self.wifi_generation += 1
            return current
        if self.wifi_future is None and now >= self.wifi_at:
            self.wifi_future_generation = self.wifi_generation
            self.wifi_started = now
            self.wifi_future = self.wifi_pool.submit(wireless_rate, current.interface)
            self.wifi_at = now + max(2, self.settings.interval)
        if self.wifi_cached and now - self.wifi_cached[0] <= max(8, self.settings.interval * 2):
            return replace(current, speed=self.wifi_cached[1] or current.speed)
        # The first bounded query gets priority over a potentially different
        # sysfs speed. A completed, unavailable query enables the sysfs fallback.
        return replace(current, speed=None)

    def check_inventory(self):
        # Physical devices only determine review status; traffic and link state
        # changes are deliberately not configuration changes.
        if time.monotonic() < self.inventory_at:
            return False
        self.inventory_at = time.monotonic() + 5
        adapters = discover()
        old_inventory = inventory_signature(self.adapters)
        self.adapters = adapters
        # Login can run before the first adapter exists. Finish that one
        # startup selection without sleeping on the UI thread. Later hotplug
        # events must never move monitoring away from an established device.
        if self.waiting_for_adapter and adapters and not self.preferences_open:
            self.waiting_for_adapter = False
            if self.settings.auto_select:
                samples = {name: snapshot(name) for name in adapters}
                name = choose_interface(adapters, {}, samples, self.settings.interface, default_routes())
                self.persist_settings(bind_adapter(self.settings, name, adapters))
                self.journal.stop()
                self._journal_warned = False
                self.start_monitor()
                return True
        identity = adapter_identity(self.settings, self.settings.interface, adapters)
        if identity != self.settings.adapter_id:
            self.persist_settings(bind_adapter(self.settings, self.settings.interface, adapters))
            self.store.add(Event(self.settings.interface, self.boot, time.time(), 'monitor', 'warning', 'monitor',
                                 'Monitored device identity changed; counter baselines reset. Review adapter and minimum speed. Historical events remain keyed by interface name.'))
            self.journal.stop()
            self.start_monitor()
            return True
        if old_inventory != inventory_signature(adapters):
            self.store.add(Event(self.settings.interface, self.boot, time.time(), 'monitor', 'info', 'monitor', 'Physical network adapter inventory changed; review Preferences. Monitoring remains on the selected interface.'))
        self.adapter_title.setText(self.friendly_name())
        return False

    def pulse_preferences(self):
        # Smooth low-intensity border pulse, with no movement or layout shift.
        accent = QColor(self.colors.accent)
        base = QColor(self.colors.border)
        mix = .35 + .65 * (.5 + .5 * math.sin(time.monotonic()*3.0))
        rgb = [round(a+(b-a)*mix) for a,b in zip((base.red(),base.green(),base.blue()),(accent.red(),accent.green(),accent.blue()))]
        self.prefs.setStyleSheet(f'QPushButton {{ border: 1px solid rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); }}')

    def update_review(self):
        pending = needs_review(self.settings, self.adapters)
        self.prefs.setText('Preferences •' if pending else 'Preferences')
        self.prefs.setToolTip('Review monitored interface and expected speed' if pending else 'Open LinkWatch preferences')
        if pending and not self.preferences_open and self.isVisible():
            if not self.pulse_timer.isActive():
                self.pulse_timer.start()
        else:
            self.pulse_timer.stop()
            self.prefs.setStyleSheet('')
        if pending and not self.review_announced:
            self.review_announced = True
            if self.settings.notifications and self.tray.isVisible():
                self.tray.showMessage(APP, 'Review the monitored interface and expected minimum speed in Preferences.', QSystemTrayIcon.MessageIcon.Information, 6000)
        elif not pending:
            self.review_announced = False

    def poll(self):
        if self.check_inventory():
            return
        new = self.read_current()
        presence_changed = False
        if self.previous is not None:
            replaced = self.previous.replaced_by(new)
            returned = self.previous.state == 'MISSING' and new.state != 'MISSING'
            if replaced or returned:
                # Refresh the identity before learning a speed or attributing
                # bytes to the previous occupant of a recycled interface name.
                self.inventory_at = 0.0
                if self.check_inventory():
                    return
                if replaced:
                    # The same adapter has been re-registered by its driver.
                    self.journal.stop()
                    self.start_monitor()
                    return
                self.traffic_classifier.start(new.interface)
            presence_changed = returned or (new.state == 'MISSING' and self.previous.state != 'MISSING')
            if presence_changed:
                self.reset_hardware()
        if not self.preferences_open:
            self.learn_current_speed(new)
        if self.previous is not None:
            if (self.previous.state != new.state or
                    self.previous.counters.get('carrier_changes') != new.counters.get('carrier_changes')):
                self.reset_neighbor_query()
            for event in changes(self.previous, new, self.settings, self.boot):
                self.store.add(event)
                self.notify(event)
        delta = counter_delta(self.previous, new, self.settings.interval)
        sample = byte_rates(delta, new.mono - self.previous.mono) if delta is not None else None
        self.activity.record_adapter(self.previous, new, delta, self.settings.adapter_id, self.boot)
        split = self.traffic_classifier.sample(self.settings.interval)
        if sample is None:
            # Link transitions, counter resets and suspend also break the split timeline.
            self.graph.push(None, status=split.status or 'Waiting for a complete traffic interval…')
        else:
            self.graph.push(sample, split.local, split.internet, split.status)
        self.store.sample(new, self.boot, sample)
        if time.monotonic() >= self.prune_at:
            self.store.prune_samples(time.time())
            self.prune_at = time.monotonic() + 3600
        self.previous = self.current = new
        if presence_changed:
            self.render_hardware()
        self.update_status()

    def reset_neighbor_query(self):
        # A result started on the old adapter or before a carrier transition
        # must never repopulate the current-neighbor display.
        if self.neighbor_future is not None:
            self.neighbor_future.cancel()
            self.neighbor_future = None
        self.neighbor_next = 0.0
        self.neighbor_status = 'Waiting for LLDP'

    def tick_neighbors(self):
        current = self.current
        adapter = self.adapters.get(current.interface)
        if current.state != 'UP' or current.wireless or not adapter or not adapter.physical:
            return
        now = time.clock_gettime(time.CLOCK_BOOTTIME)
        if self.neighbor_future is not None:
            if not self.neighbor_future.done():
                return
            future, self.neighbor_future = self.neighbor_future, None
            # Discard results delivered after a long sleep or blocked event loop.
            if now < self.neighbor_next:
                try:
                    result = future.result()
                except Exception:
                    LOG.exception('LLDP query failed')
                    self.neighbor_status = 'LLDP query failed'
                else:
                    if result.interface == current.interface:
                        self.neighbor_status = result.status
                        if result.peers:
                            self.store.observe_neighbors(result, self.settings.adapter_id, self.boot)
                            self.last_neighbor = self.store.last_neighbors(current.interface, self.settings.adapter_id)
        if now >= self.neighbor_next:
            self.neighbor_future = self.neighbor_pool.submit(collect_neighbors, current.interface)
            self.neighbor_next = now + 15

    def update_neighbor_row(self):
        adapter = self.adapters.get(self.current.interface)
        if self.current.wireless or (adapter and not adapter.physical):
            status = 'LLDP is available on physical Ethernet adapters'
        elif self.current.state != 'UP':
            status = f'Interface {self.current.state.lower()}'
        else:
            status = self.neighbor_status
        if self.last_neighbor is None:
            value = status
        elif status:
            seen = local_time(self.last_neighbor['timestamp'])
            value = f'Last seen: {self.last_neighbor["summary"]} · {seen} · {status}'
        else:
            value = self.last_neighbor['summary']
        self.neighbor_info.setText(f'Connected switch: {value}')

    def notify(self, event):
        if not self.settings.notifications or not self.tray.isVisible():
            return
        if event.kind in ('link_down', 'observed_down'):
            key, title, icon = 'down', 'Link lost', QSystemTrayIcon.MessageIcon.Critical
        elif event.kind in ('link_up', 'observed_up'):
            key, title, icon = 'up', 'Link restored', QSystemTrayIcon.MessageIcon.Information
        elif event.severity in ('critical', 'warning'):
            if event.kind == 'carrier_counter' and self.journal_state == 'live':
                return  # Avoid another toast for ordinary kernel-reported transitions.
            key, title, icon = event.kind, LABELS.get(event.kind, event.kind), QSystemTrayIcon.MessageIcon.Warning
        else:
            return
        # Suppress duplicate alerts from two sources, not the recorded events themselves.
        now = time.monotonic()
        cooldown = max(3, self.settings.interval + 1) if key in ('up', 'down') else 60
        if now - self.last_alert.get(key, -10000) < cooldown:
            return
        self.last_alert[key] = now
        self.tray.showMessage(f'{APP} · {title}', f'{event.adapter}: {event.message[:400]}', icon, 5500)

    def update_status(self):
        s = self.current
        self.update_neighbor_row()
        expected = self.settings.expected_speed
        low = s.state == 'UP' and s.speed is not None and expected > 0 and s.speed < expected and not (s.wireless and self.settings.auto_speed)
        link_color = self.colors.good if s.state == 'UP' else self.colors.bad if s.state == 'DOWN' else self.colors.warn
        tray_color = self.colors.warn if s.state == 'UP' and (low or self.journal_state != 'live') else link_color
        self.metrics['link'][0].setText(s.state)
        self.metrics['link'][0].setStyleSheet(f'color: {link_color};')
        self.metrics['link'][1].setText('Physical carrier' if s.state in ('UP', 'DOWN') else 'Interface state')
        self.metrics['speed'][0].setText(speed_text(s.speed))
        self.metrics['speed'][0].setStyleSheet(f'color: {self.colors.warn if low else self.colors.fg};')
        self.metrics['speed'][1].setText((f'Wi-Fi reference: {speed_text(expected)}' if s.wireless and self.settings.auto_speed else f'Target ≥ {speed_text(expected)}') if expected else ('Waiting to learn link speed' if self.settings.auto_speed else 'Speed threshold off'))
        stripes = {'link': {'UP': '#68d40d', 'DOWN': '#ff1701'}.get(s.state, '#ffd800'),
                   'speed': '#ffd800' if low else '#2eaef7', 'outages': '#1a1f7b', 'downtime': '#1ddcf6'}
        for key, stripe in stripes.items():
            self.metrics[key][0].parentWidget().set_stripe(stripe if self.colors.light else None)
        info = self.hardware.info if self.hardware.interface == s.interface else {}
        driver = s.driver or info.get('driver') or 'unavailable'
        version = s.driver_version or info.get('version') or 'unavailable'
        bus = f'USB ID: {info["USB ID"]}' if info.get('USB ID') else f'PCI: {s.pci or "not available"}'
        self.adapter_info.setText(f'Driver: {driver}  ·  Version: {version}\n'
                                  f'{bus}  ·  MTU: {s.mtu or "—"}  ·  {s.duplex or "—"} duplex')
        c = s.counters
        fmt = lambda k: f'{c[k]:,}' if k in c else '—'
        self.counter_info.setText(f'Carrier down count: {fmt("carrier_down_count")}  ·  CRC: {fmt("rx_crc_errors")}\n'
                                  f'RX errors: {fmt("rx_errors")}  ·  TX errors: {fmt("tx_errors")}\n'
                                  f'RX drops: {fmt("rx_dropped")}  ·  TX drops: {fmt("tx_dropped")}')
        prefix = {'live': 'JOURNAL LIVE', 'checking': 'CHECKING JOURNAL', 'unavailable': 'SAMPLED MODE'}[self.journal_state]
        self.journal_label.setText(f'{prefix}  ·  {self.journal_detail}')
        self.journal_label.setStyleSheet(f'color: {self.colors.good if self.journal_state == "live" else self.colors.warn}; font-weight: 600;')
        if getattr(self, '_tray_color', None) != tray_color:
            self.tray.setIcon(icon_for(tray_color, self.tray_palette))
            self._tray_color = tray_color
        count = self.stats.losses if self.stats is not None else '—'
        self.tray.setToolTip(f'{APP}\n{self.friendly_name()}: {s.state} · {speed_text(s.speed)}\n'
                             f'Kernel link losses this boot: {count}\n{prefix}' + ('\nPreferences review needed' if needs_review(self.settings, self.adapters) else ''))

    def refresh(self):
        self.update_review()
        self.tick_hardware()
        self.tick_neighbors()
        if self.stats_revision != self.store.revision:
            self.stats = self.store.stats(self.settings.interface, self.boot)
            self.stats_revision = self.store.revision
        stats = self.stats
        # Zero records without journal access is NOT evidence of zero outages.
        incomplete = self.journal_state != 'live'
        if stats is not None:
            self.metrics['outages'][0].setText(str(stats.losses) if not incomplete or stats.losses else '—')
            self.metrics['outages'][1].setText(('Journal unavailable · partial' if incomplete else 'Retained journal · this boot') + (' · open' if stats.open_since is not None else ''))
            self.metrics['downtime'][0].setText(duration(stats.seconds) if not incomplete or stats.completed else '—')
            self.metrics['downtime'][1].setText(f'Last {duration(stats.last_duration)} · max {duration(stats.longest) if stats.completed else "—"}')
        self.session_label.setText('App session ' + duration(time.monotonic() - self.session_start))
        self.update_status()
        if self.isVisible():
            if self.tabs.currentIndex() == 0 and self.event_revision != self.store.revision:
                self.refresh_table()
            elif self.tabs.currentIndex() == 1:
                self.refresh_outages()


    def filter_args(self):
        return (self.settings.interface, self.boot if self.scope.currentIndex() == 0 else None,
                [None, 'critical', 'warning', 'info'][self.severity.currentIndex()],
                [None, 'kernel', 'sysfs', 'monitor', 'ethtool', 'lldp'][self.source.currentIndex()], self.search.text().strip())

    def invalidate_history(self, *_):
        self.event_revision = -1
        if self.isVisible():
            self.refresh_table()

    def refresh_table(self):
        selected = self.table.selectionModel().selectedRows()
        old_id = self.displayed_rows[selected[0].row()]['id'] if selected else None
        self.displayed_rows = self.store.query(*self.filter_args(), settings=self.settings)
        self.event_revision = self.store.revision
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.displayed_rows))
        next_selection = -1
        for i, row in enumerate(self.displayed_rows):
            cols = [local_time(row['timestamp']), row['severity'].upper(),
                    {'kernel': 'Kernel', 'sysfs': 'Sampled', 'monitor': 'Monitor', 'ethtool': 'Hardware', 'lldp': 'LLDP'}.get(row['source'], row['source']),
                    LABELS.get(row['kind'], row['kind']), row['message']]
            for j, text in enumerate(cols):
                item = QTableWidgetItem(text)
                if j == 1:
                    item.setForeground(QColor({'critical': self.colors.bad, 'warning': self.colors.warn, 'info': self.colors.muted}.get(row['severity'], self.colors.fg)))
                item.setToolTip(f'<span>{escape(text)}</span>')
                self.table.setItem(i, j, item)
            if row['id'] == old_id:
                next_selection = i
        self.table.setCurrentCell(-1, -1)
        if next_selection >= 0:
            self.table.selectRow(next_selection)
        self.table.setUpdatesEnabled(True)
        self.table.blockSignals(False)
        self.show_selected()
        self.history_count.setText(f'{len(self.displayed_rows)} shown · newest 500 matching · export includes all matching records')

    def show_selected(self):
        selected = self.table.selectionModel().selectedRows()
        self.detail.setVisible(bool(selected))
        if selected:
            row = self.displayed_rows[selected[0].row()]
            self.detail.setPlainText(f'{local_time(row["timestamp"])} · {row["source"]} · boot {row["boot"]}\n{row["message"]}')
        else:
            self.detail.clear()

    def export_history(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export event history',
            str(Path.home() / f'linkwatch-{self.settings.interface}-{time.strftime("%Y%m%d")}.csv'), 'CSV files (*.csv)')
        if path:
            try:
                count = export_csv(Path(path), self.store.query(*self.filter_args(), limit=None, settings=self.settings))
                QMessageBox.information(self, APP, f'Exported {count:,} records to:\n{path}')
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, APP, f'Export failed: {exc}')

    def open_data(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(state_dir()))):
            QMessageBox.information(self, APP, f'Data directory: {state_dir()}')

    def open_preferences(self, *, monitoring=False):
        if self.preferences_open or self.updates.active_dialog.isVisible():
            return
        self.preferences_open = True
        self.show_window()
        self.inventory_at = 0.0
        self.check_inventory()
        self.update_review()
        try:
            dialog = SettingsDialog(self.settings, self, dict(self.adapters), lambda: self.current)
            if monitoring:
                dialog.sections.setCurrentRow(dialog.monitoring_index)
            dialog.theme_preview.connect(self.apply_theme)
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                new = dialog.settings()
                login_change = dialog.login_change()
                clear_usage = dialog.clear_requested
            finally:
                dialog.deleteLater()
            self._save_editor_settings(new, login_change, clear_usage)
        finally:
            self.preferences_open = False
            # Cancel, window close and failed writes all roll back the preview.
            if self.colors != appearance(self.settings.theme, self.settings.theme_accent):
                self.apply_theme()
                self.refresh()
            self.update_review()

    def _save_editor_settings(self, new, login_change, clear_usage=False):
        # Keep edits with the device the user saw. Another NIC may now
        # occupy the same name and already have its own learned threshold.
        self.inventory_at = 0.0
        self.check_inventory()
        identity = adapter_identity(new, new.interface, self.adapters)
        if identity != new.adapter_id:
            if identity == self.settings.adapter_id:
                profiles = {**new.speed_profiles, identity: (self.settings.expected_speed, self.settings.auto_speed)}
                new = replace(new, speed_profiles=profiles)
            new = bind_adapter(new, new.interface, self.adapters)
        try:
            save_preferences(self.settings, new, login_change)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, APP, f'Could not save preferences: {exc}')
            return
        self.activity.configure(new, clear_usage)
        if not new.auto_select or new.interface in self.adapters:
            self.waiting_for_adapter = False
        if new != self.settings:
            old = self.settings
            self.settings = new
            if new.traffic_view != old.traffic_view:
                self.graph.set_mode(new.traffic_view)
            self.adapter_title.setText(self.friendly_name())
            monitor_fields = ('interface', 'adapter_id', 'interval', 'expected_speed', 'auto_speed',
                              'log_drops', 'exclude_firewall', 'journal_exclusions', 'hardware_interval')
            if any(getattr(new, field) != getattr(old, field) for field in monitor_fields):
                self.journal.stop()
                self._journal_warned = False
                self.start_monitor()
            self.refresh()

    def tray_clicked(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_on_startup(self, *, login, minimized):
        mode = self.settings.startup_mode
        if not (minimized or mode == 'tray' or (login and mode == 'login-tray')):
            self.show_window()
        elif not QSystemTrayIcon.isSystemTrayAvailable():
            if login:
                # The desktop panel can start after the monitor. Qt registers
                # the already-visible tray icon when the tray becomes available.
                QTimer.singleShot(5000, self._check_login_tray)
            else:
                self.show_window()

    def _check_login_tray(self):
        if not self.isVisible() and not QSystemTrayIcon.isSystemTrayAvailable():
            self.show_window()

    def show_window(self):
        # Preferences and repeat launches also use this path. Unminimize
        # without clearing the user's maximized or full-screen state.
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        if not self.isVisible():
            self.show()
        self.raise_()
        self.activateWindow()
        self.refresh()
        self.updates.show_pending()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.banner.fit_window_height(event.size().height())

    def sync_activity(self):
        if hasattr(self, 'activity'):
            self.activity.set_active(self.tabs.currentWidget() is self.activity
                                     and self.isVisible() and not self.isMinimized())

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_activity()

    def hideEvent(self, event):
        super().hideEvent(event)
        if hasattr(self, 'activity'):
            self.activity.set_active(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.sync_activity()

    def closeEvent(self, event):
        if not self.allow_close and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
        else:
            self.quit_app()
            event.accept()

    def quit_app(self):
        if self.allow_close:
            return
        self.allow_close = True
        QApplication.instance().quit()

    def shutdown(self):
        self.activity.shutdown()
        self.updates.active_dialog.hide()
        self.updates.disconnect_parent()
        self.timer.stop()
        self.refresh_timer.stop()
        self.traffic_classifier.stop()
        self.pulse_timer.stop()
        self.wifi_pool.shutdown(wait=False, cancel_futures=True)
        self.neighbor_pool.shutdown(wait=False, cancel_futures=True)
        self.journal.stop()
        self.tray.hide()
        self.hw_pool.shutdown(wait=False, cancel_futures=True)
        self.store.close()
        self.shutdown_complete = True


def activation_server_name(directory: Path) -> str:
    name = f'{APP_ID}-{os.getuid()}'
    # Keep the existing address for upgrades in the default profile. Separate
    # XDG state directories each hold their own instance lock and socket.
    if directory.resolve() != (Path.home() / '.local/state' / PROFILE).resolve():
        name += '-' + hashlib.sha256(os.fsencode(directory.resolve())).hexdigest()[:24]
    return name


def main() -> int:
    updates_channel = parent_channel()
    parser = argparse.ArgumentParser(description=APP)
    parser.add_argument('--login', action='store_true', help='Use the desktop login startup preference.')
    parser.add_argument('--minimized', action='store_true', help='Start in the tray if available.')
    parser.add_argument('--version', action='version', version=VERSION)
    args = parser.parse_args()
    if os.geteuid() == 0:
        print('Run LinkWatch as your desktop user, not as root.', file=sys.stderr)
        return 1
    os.umask(0o077)
    state_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    handler = RotatingFileHandler(state_dir() / 'app.log', maxBytes=1_000_000, backupCount=3)
    logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(message)s')
    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP)
    app.setOrganizationName('iruixos')
    app.setDesktopFileName(APP_ID)
    app.setStyle('Fusion')
    app.setQuitOnLastWindowClosed(False)
    sys.excepthook = fatal_error_hook(app, handler)
    # Lock the state directory, so two instances cannot duplicate sampled events.
    lock = QLockFile(str(state_dir() / 'instance.lock'))
    lock.setStaleLockTime(0)
    server_name = activation_server_name(state_dir())
    if not lock.tryLock(300):
        if lock.error() != QLockFile.LockError.LockFailedError:
            QMessageBox.critical(None, APP, f'Cannot acquire the instance lock in {state_dir()}.')
            return 1
        if args.login or args.minimized:
            # A second background launch should never raise an existing window.
            return 0
        sock = QLocalSocket()
        sock.connectToServer(server_name)
        if sock.waitForConnected(1000):
            sock.write(b'show')
            sock.flush()
            sock.waitForBytesWritten(500)
            sock.disconnectFromServer()
        else:
            QMessageBox.information(None, APP, 'LinkWatch is already running (or its lock is unavailable).')
        return 0
    try:
        LOG.info('Starting LinkWatch %s with Qt %s on %s', VERSION, qVersion(), app.platformName())
        # Listen before the passive startup traffic comparison. Another launch
        # can connect during discovery and its request waits in the socket queue.
        server = QLocalServer()
        QLocalServer.removeServer(server_name)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(server_name):
            LOG.warning('Could not create local activation socket: %s', server.errorString())
        try:
            settings = Settings.load()
        except (ValueError, TypeError, RecursionError) as exc:
            QMessageBox.warning(None, APP, f'Invalid settings; using defaults for this session.\n{exc}')
            settings = Settings.initial()
            invalid_path = config_dir() / 'settings.json'
            if invalid_path.exists():
                backup = invalid_path.with_name(f'settings.invalid-{time.time_ns()}.json')
                invalid_path.replace(backup)
                LOG.warning('Invalid settings preserved at %s', backup)
        settings, adapters = startup_selection(settings)
        try:
            settings.save()
        except OSError as exc:
            LOG.warning('Could not persist startup selection: %s', exc)
        window = MainWindow(settings, Store(state_dir() / 'events.sqlite3'), boot_id(), adapters)
        if server.isListening():
            def activate_existing():
                while server.hasPendingConnections():
                    connection = server.nextPendingConnection()
                    window.show_window()
                    connection.disconnectFromServer()
                    connection.deleteLater()
            server.newConnection.connect(activate_existing)
            if server.hasPendingConnections():
                QTimer.singleShot(0, activate_existing)
        app.aboutToQuit.connect(window.shutdown)
        restore = os.environ.pop('LINKWATCH_RESTART', '') if updates_channel else ''
        if restore == 'window':
            window.show_window()
        else:
            window.show_on_startup(login=args.login, minimized=args.minimized or restore == 'tray')
        window.updates.connect_parent(updates_channel)
        exit_code = app.exec()
        LOG.info('LinkWatch event loop exited with code %d', exit_code)
        if exit_code == 0 and window.updates.restart and getattr(window, 'shutdown_complete', False):
            return EXIT_UPDATE
        return exit_code
    except Exception as exc:
        LOG.exception('Application startup failed')
        QMessageBox.critical(None, APP, f'LinkWatch could not start:\n{exc}\n\nSee {state_dir() / "app.log"}')
        return 1
    finally:
        server.close()
        lock.unlock()
