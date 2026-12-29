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
from threading import Event as StopEvent
import time

from PySide6.QtCore import (QEvent, QObject, QProcess, QTimer, Qt, Signal, QUrl, QLockFile, QMetaObject, Q_ARG,
                            QPointF, QRectF, qVersion)
from PySide6.QtGui import (QColor, QDesktopServices, QIcon, QPainter, QPalette, QPen,
                           QPixmap, QPainterPath, QLinearGradient, QBrush, QKeySequence)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QLineEdit, QDialog,
    QFrame, QTableView,
    QHeaderView, QAbstractItemView, QPlainTextEdit, QSystemTrayIcon, QMenu,
    QMessageBox, QFileDialog, QScrollArea, QSizePolicy, QTabWidget)

from .appearance import AXI_CONTROL, AXI_INK, AXI_PANEL, AXI_OFFSET, AXI_RULE, appearance, compatible_style, stylesheet
from .activityview import ActivityPage
from .firewallview import FirewallPage
from .wifiview import WifiWindow
from .adapterview import AdaptersPage, GeneralPage
from .networkinfo import LinkInfo
from .tunnels import Interruptions, Timeline, collect_network, identify_tunnel
from .preferences import SettingsDialog
from .startup import APP_ID, desktop_id, save_preferences
from .monitor import DeviceWatch
from .traffic import TrafficClassifier
from .trafficgraph import TrafficGraph
from .jobs import Request
from .linktools import IPDialog, RouterDialog
from .eventinfo import Association, event_message, kernel_peer
from .systemtools import session_time
from .trace import EventModel, OutageModel, TraceDashboard
from .tracewidgets import AdapterTitle, trace_style
from .controls import FilterReset, list_status
from .traceaxi import TraceChoice, TracePanel, TraceTabBar
from .brandcredit import BrandCredit, VersionButton
from .brandheader import BrandHeader
from .header_art import brand_icon
from .updates import EXIT_UPDATE, UpdatesPage, parent_channel
from .core import (APP, PROFILE, VERSION, Settings, Event, Store, LABELS,
    config_dir, state_dir, boot_id, snapshot, journal_event,
    changes, counter_delta, byte_rates, duration, local_time, export_csv, csv_text, read_uptime, sampled_uptime, search_events)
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


class DashboardPage(QWidget):
    def heightForWidth(self, width):
        # QScrollArea otherwise scrolls to accommodate the table's preferred
        # height even when the entries and controls already have room.
        return self.layout().minimumHeightForWidth(width)


class DashboardTabs(QTabWidget):
    def __init__(self):
        super().__init__()
        self.setTabBar(TraceTabBar())

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.objectName() == 'traceTabs':
            painter = QPainter(self)
            role = QPalette.ColorRole.Base if self.tabBar().axi else QPalette.ColorRole.Window
            painter.fillRect(0, 0, self.width(), self.tabBar().height()-1, self.palette().color(role))
            painter.end()

    def heightForWidth(self, width):
        # Word-wrapped notes on General and Adapters make Qt measure the
        # tallest hidden tab. Only the active page needs extra room to wrap.
        page = self.currentWidget()
        minimum = self.minimumSizeHint().height()
        if page and page.layout() and page.layout().hasHeightForWidth():
            extra = page.layout().minimumHeightForWidth(max(width - 8, 1)) - page.minimumSizeHint().height()
            return minimum + max(0, extra)
        return minimum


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
            ink = QColor(AXI_INK)
            border, gap = AXI_PANEL, AXI_OFFSET
            edge = border + gap
            ground = self.ground
            p.fillRect(0, 0, w - gap, border, ink)
            p.fillRect(0, 0, border, h - gap, ink)
            p.fillRect(w - edge, 0, edge, h, ink)
            p.fillRect(0, h - edge, w, edge, ink)
            p.fillRect(w - gap, 0, gap, gap, ground)
            p.fillRect(0, h - gap, gap, gap, ground)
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
        args = ['--system', '-k', '-b', '--no-pager', '--output=json', '--output-fields=MESSAGE,_TRANSPORT,_BOOT_ID']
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
    outlined = False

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
        p.setRenderHint(QPainter.RenderHint.Antialiasing, not self.outlined)
        w,h=self.width(),self.height()
        font = self.font()
        font.setPointSize(9)
        p.setFont(font)
        p.setPen(QColor(self.colors.muted))
        p.drawText(QRectF(4,0,w-8,17),Qt.AlignmentFlag.AlignLeft,'Recorded link losses · '+('hourly' if self.days==1 else 'daily')+' buckets')
        if self.counts:
            if self.outlined:
                p.fillRect(0, 18, w, h-37, QColor(self.colors.ink))
                p.fillRect(AXI_CONTROL, 18+AXI_CONTROL, w-2*AXI_CONTROL, h-37-2*AXI_CONTROL, QColor(self.colors.bg))
            peak=max(1,max(self.counts)); step=(w-24)/len(self.counts)
            for i,value in enumerate(self.counts):
                x = 12+i*step
                barh = max(AXI_RULE if self.outlined else 1, (h-58)*value/peak)
                p.fillRect(QRectF(x+2, h-22-barh, max(1, step-4), barh),
                           QColor(self.colors.accent if value else self.colors.border))
                if value:
                    p.setPen(QColor(self.colors.fg)); p.drawText(QRectF(x,h-38-barh,step,16),Qt.AlignmentFlag.AlignHCenter,str(value))
            p.setPen(QColor(self.colors.muted)); p.drawText(QRectF(12,h-18,w-24,16),Qt.AlignmentFlag.AlignLeft,f'{self.days*24}h ago')
            p.drawText(QRectF(12,h-18,w-24,16),Qt.AlignmentFlag.AlignRight,'Now')
        p.end()


def _focused(field):
    """Expose the selected monitor's latest reading to the dashboard."""
    return property(lambda self: getattr(self.focus, field),
                    lambda self, value: setattr(self.focus, field, value))


class MainWindow(QMainWindow):
    current = _focused('current')
    previous = _focused('previous')
    hardware = _focused('hardware')
    traffic_classifier = _focused('classifier')
    neighbor_future = _focused('neighbor_future')
    neighbor_next = _focused('neighbor_next')


    def __init__(self, settings: Settings, store: Store, current_boot: str, adapters=None):
        super().__init__()
        self.settings = settings
        self.ui_style = settings.ui_style
        self.low_speed = False
        self.adapters = adapters if adapters is not None else discover()
        self.waiting_for_adapter = settings.auto_select and not self.adapters
        self.inventory_at = 0.0
        self.review_announced = False
        self.preferences_open = False
        self.preferences_dialog = None
        self.wifi_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='linkwatch-wifi')
        self.neighbor_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='linkwatch-lldp')
        self.store = store
        self.boot = current_boot
        self.watches: dict[str, DeviceWatch] = {}
        self.tunnels = {}
        self.timeline = Timeline(current_boot)
        self.network_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='linkwatch-network')
        self.network_job = None
        self.network_next = 0.
        self.network_generation = 0
        self.network_offset = time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()
        self.journal_state = 'checking'
        self.journal_live_after = time.monotonic()
        self.journal_detail = ''
        self.last_alert: dict[tuple[str, str], float] = {}
        self._threat_until = 0.
        self.stats_revision = -1
        self.event_revision = -1
        self.displayed_rows = []
        self.event_key = None
        self.stats = None
        self.allow_close = False
        self.session_start = time.monotonic()
        self.hw_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='linkwatch-hardware')
        self.outage_revision = -1
        self.outage_rows = []
        self.uptime_job = Request(self)
        self.uptime_stop = StopEvent()
        self.uptime_key = None
        self.uptime_due = {}
        self.uptime_results = {}
        self.uptime_status = ''
        self.prune_at = 0.0
        self.setWindowTitle(f'{APP}  ·  {VERSION}')
        self.resize(1160, 830)
        self.setMinimumSize(840, 680)
        self.updates = UpdatesPage(self)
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
        self.refresh_timer.timeout.connect(self.drain_counters)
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
        self.outer = outer = QVBoxLayout()
        outer.setContentsMargins(20, 8, 20, 8)
        outer.setSpacing(7)
        page.addLayout(outer, 1)

        self.header = QFrame()
        toolbar = QHBoxLayout(self.header)
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(12)
        self.adapter_caption = label('MONITORED ADAPTER', 'section')
        toolbar.addWidget(self.adapter_caption)
        self.focus_choice = TraceChoice()
        self.focus_choice.setAccessibleName('Dashboard adapter')
        self.focus_choice.setToolTip('Switch the dashboard while all checked adapters continue monitoring.')
        self.focus_choice.setMinimumContentsLength(8)
        self.focus_choice.setMaximumWidth(220)
        self.focus_choice.currentIndexChanged.connect(self._focus_changed)
        toolbar.addWidget(self.focus_choice)
        self.adapter_title = AdapterTitle()
        toolbar.addWidget(self.adapter_title, 1)
        self.prefs = QPushButton('Preferences')
        self.prefs.clicked.connect(self.open_preferences)
        toolbar.addWidget(self.prefs)
        outer.addWidget(self.header)

        self.legacy_summary = QWidget()
        self.legacy_summary.setObjectName('legacySummary')
        summary = QVBoxLayout(self.legacy_summary)
        summary.setContentsMargins(0, 0, 0, 0)
        summary.setSpacing(7)
        outer.addWidget(self.legacy_summary)

        metrics = QGridLayout()
        metrics.setSpacing(9)
        self.metrics = {}
        self.metric_titles = {}
        for i, (key, title, sub) in enumerate([
            ('link', 'CURRENT LINK', 'Read from the interface'), ('speed', 'NEGOTIATED SPEED', 'Target speed'),
            ('outages', 'KERNEL LINK LOSSES', 'Current boot · journal only'),
            ('downtime', 'COMPLETED DOWNTIME', 'Current boot · journal only')]):
            panel = DashboardCard('metric')
            box = QVBoxLayout(panel)
            box.setContentsMargins(13, 10, 13, 10)
            box.setSpacing(3)
            self.metric_titles[key] = label(title, 'section')
            box.addWidget(self.metric_titles[key])
            val = label('—', 'value')
            # Long tunnel names and diagnostics must fit the compact window.
            detail = AdapterTitle()
            detail.setStyleSheet('')
            detail.setProperty('role', 'muted')
            detail.setText(sub)
            box.addWidget(val)
            box.addWidget(detail)
            self.metrics[key] = (val, detail)
            metrics.addWidget(panel, 0, i)
            metrics.setColumnStretch(i, 1)
        summary.addLayout(metrics)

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
        summary.addLayout(mid)

        status_panel = DashboardCard()
        status_layout = QVBoxLayout(status_panel)
        status_layout.setContentsMargins(12, 8, 12, 10)
        status_layout.setSpacing(3)
        self.journal_label = label('Kernel journal · checking')
        self.journal_label.setWordWrap(True)
        self.journal_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        status_layout.addWidget(self.journal_label)
        self.status_detail = label('Sampled carrier / counters are separate observations, not additional kernel outages.', 'muted')
        self.status_detail.setWordWrap(True)
        status_layout.addWidget(self.status_detail)
        summary.addWidget(status_panel)

        history = DashboardCard()
        history_box = QVBoxLayout(history)
        history_box.setContentsMargins(12, 10, 12, 10)
        history_box.setSpacing(8)
        self.event_bar = bar = QHBoxLayout()
        self.event_title = label('EVENT HISTORY', 'section')
        bar.addWidget(self.event_title)
        self.all_events = QPushButton('All monitored')
        self.all_events.setCheckable(True)
        self.all_events.setObjectName('allEvents')
        self.all_events.setToolTip('Combine events for the checked adapters. Leave off to follow the dashboard.')
        self.all_events.toggled.connect(self.invalidate_history)
        bar.addWidget(self.all_events)
        bar.addStretch()
        self.scope = TraceChoice()
        self.scope.addItems(['This boot', 'All boots'])
        self.severity = TraceChoice()
        self.severity.addItems(['All severities', 'Critical', 'Warning', 'Info'])
        self.source = TraceChoice()
        self.source.addItems(['All sources', 'Kernel', 'Sampled', 'Monitor', 'Hardware', 'LLDP', 'VPN', 'Wi-Fi'])
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search events…')
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(210)
        self.event_export = export = QPushButton('Export CSV')
        export.clicked.connect(self.export_history)
        for widget in (self.scope, self.severity, self.source, self.search, export):
            bar.addWidget(widget)
        history_box.addLayout(bar)
        self.table = QTableView()
        self.event_model = EventModel(self.table)
        self.table.setModel(self.event_model)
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
        # Do not format the entire history to size columns on each layout.
        h.setResizeContentsPrecision(24)
        h.moveSection(h.visualIndex(5), 1)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(False)
        self.table.selectionModel().selectionChanged.connect(self.show_selected)
        self.event_content = QHBoxLayout()
        self.event_content.addWidget(self.table, 1)
        history_box.addLayout(self.event_content, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(128)
        self.detail.setAccessibleName('Selected event details')
        self.detail.hide()
        history_box.addWidget(self.detail)
        bottom = QHBoxLayout()
        self.history_count = label('Newest 500 matching records shown.', 'muted')
        self.event_reset = FilterReset(self.invalidate_history, ('Adapters', self.all_events), ('Boot', self.scope),
                                       ('Severity', self.severity), ('Source', self.source), ('Search', self.search))
        bottom.addWidget(self.event_reset)
        bottom.addWidget(self.history_count)
        bottom.addStretch()
        open_logs = QPushButton('Open data folder')
        open_logs.clicked.connect(self.open_data)
        bottom.addWidget(open_logs)
        history_box.addLayout(bottom)
        self.tabs = DashboardTabs()
        self.link_dialog = None
        self.general = GeneralPage()
        self.general.wifi.clicked.connect(lambda: self.open_wifi())
        self.general.router.clicked.connect(lambda: self._link_tool(RouterDialog))
        self.general.edit_ip.clicked.connect(lambda: self._link_tool(IPDialog))
        self.general.refresh_requested.connect(self.refresh_network)
        self.tabs.addTab(self.general, 'General')
        self.events_page = history
        self.outages_page = self.build_outages()
        self.tabs.addTab(self.events_page, 'Events')
        self.tabs.addTab(self.outages_page, 'Outages && stability')
        self.hardware_page = self.build_hardware()
        self.tabs.addTab(self.hardware_page, 'Hardware diagnostics')
        self.activity = ActivityPage(self.boot, data_path=self.store.path.with_name('activity.sqlite3'))
        self.activity.configure(self.settings)
        self.activity.lists_requested.connect(lambda: self.open_preferences(lists=True))
        self.activity.usage.preferences.connect(lambda: self.open_preferences(monitoring=True))
        self.activity.clear_failed.connect(lambda: QMessageBox.warning(
            self, APP, 'Could not clear saved usage. Check access to the data folder and try again. '
            'Events and outage history are unchanged.'))
        self.tabs.addTab(self.activity, 'Network activity')
        self.wifi_window = None
        self.overview = AdaptersPage()
        self.overview.wifi_requested.connect(self.open_wifi)
        self.overview.manage_requested.connect(lambda: self.open_preferences(adapters=True))
        self.overview.focus_requested.connect(self._overview_focus)
        self.overview.history_requested.connect(self.show_vpn_history)
        self.tabs.addTab(self.overview, 'Adapters && VPN')
        self.firewall_page = FirewallPage(self.tabs, self.store.path.parent / 'firewall-snapshots')
        toolbar.insertWidget(toolbar.indexOf(self.prefs), self.firewall_page.admin)
        self.firewall_page.lists_requested.connect(lambda: self.open_preferences(lists=True))
        self.firewall_page.preferences.connect(lambda: self.open_preferences(firewall=True))
        self.firewall_page.notify.connect(self._threat_notice)
        self.activity.firewall_requested.connect(self._firewall_draft)
        self.activity.set_watch(self.firewall_page.watch)
        self.activity.controller.observed.connect(self.firewall_page.watch.observe)
        for resolver in (self.activity.resolver, self.activity.inspector.resolver):
            resolver.resolved.connect(self.firewall_page.watch.reverse)
        self.firewall_page.configure(self.settings)
        if self.settings.firewall_enabled:
            self.tabs.addTab(self.firewall_page, 'Firewall')
        self.fit_active_tab()
        self.tabs.currentChanged.connect(self.tab_changed)
        outer.addWidget(self.tabs, 1)
        self.footer = QFrame()
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(4)
        self.brand_credit = BrandCredit()
        footer.addWidget(self.brand_credit)
        self.version_label = VersionButton(VERSION)
        self.version_label.clicked.connect(self.updates.present)
        self.updates.ready_changed.connect(self.version_label.set_ready)
        self.updates.download_changed.connect(self.version_label.set_download)
        footer.addWidget(self.version_label)
        self.read_only = label('·  read-only monitoring', 'muted')
        footer.addWidget(self.read_only)
        footer.addStretch()
        self.session_label = label('', 'muted')
        footer.addWidget(self.session_label)
        outer.addWidget(self.footer)
        self.trace = TraceDashboard(self)
        self.firewall_page.access_changed.connect(self.trace.access_label)
        self.firewall_page.watch.changed.connect(self.trace.firewall_count)
        self.firewall_page.watch.history_changed.connect(self.trace.firewall_count)
        dashboard.setWidget(body)
        for widget in (self.scope, self.severity, self.source):
            widget.currentIndexChanged.connect(self.invalidate_history)
        self.history_job = Request(self)
        self.history_job.setInterval(25)
        self.history_pending = None
        self.history_again = False
        self.history_delay = QTimer(self)
        self.history_delay.setSingleShot(True)
        self.history_delay.setInterval(175)
        self.history_delay.timeout.connect(self.invalidate_history)
        self.search.textChanged.connect(self._history_search)
        self.search.returnPressed.connect(self.invalidate_history)

    def build_outages(self):
        panel = TracePanel()
        panel.setObjectName('tracePage')
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10,8,10,8)
        row = QHBoxLayout()
        self.outage_title = label('KERNEL OUTAGES  ·  RELATED OBSERVATIONS', 'section')
        row.addWidget(self.outage_title)
        row.addStretch()
        self.outage_scope = TraceChoice()
        self.outage_scope.addItems(['24 hours', '7 days', 'This boot', 'All retained'])
        self.outage_scope.currentIndexChanged.connect(self.invalidate_outages)
        self.outage_reset = FilterReset(self.invalidate_outages, ('Period', self.outage_scope))
        row.addWidget(self.outage_reset)
        row.addWidget(self.outage_scope)
        self.outage_export = export = QPushButton('Export outages CSV')
        export.clicked.connect(self.export_outages)
        row.addWidget(export)
        layout.addLayout(row)
        self.stability = label('Loading retained history…', 'muted')
        self.stability.setWordWrap(True)
        layout.addWidget(self.stability)
        self.outage_chart = OutageChart()
        layout.addWidget(self.outage_chart)
        self.outage_table = QTableView()
        self.outage_model = OutageModel(self.outage_table)
        self.outage_table.setModel(self.outage_model)
        self.outage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.outage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.outage_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.outage_table.setAlternatingRowColors(True)
        self.outage_table.verticalHeader().hide()
        self.outage_table.setWordWrap(False)
        h = self.outage_table.horizontalHeader()
        h.setResizeContentsPrecision(24)
        for i in range(4): h.setSectionResizeMode(i,QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
        self.outage_table.selectionModel().selectionChanged.connect(self.show_outage)
        self.outage_content = QHBoxLayout()
        self.outage_content.addWidget(self.outage_table, 1)
        layout.addLayout(self.outage_content, 1)
        self.outage_detail = QPlainTextEdit()
        self.outage_detail.setReadOnly(True)
        self.outage_detail.setMaximumHeight(116)
        self.outage_detail.setPlaceholderText('Select an outage for related observations and traffic context.')
        layout.addWidget(self.outage_detail)
        return panel

    def build_hardware(self):
        panel = TracePanel()
        panel.setObjectName('tracePage')
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10,8,10,8)
        bar = QHBoxLayout()
        self.hardware_title = label('DRIVER / FIRMWARE / TRANSCEIVER', 'section')
        bar.addWidget(self.hardware_title)
        bar.addStretch()
        self.hardware_refresh = refresh = QPushButton('Refresh hardware')
        refresh.clicked.connect(self.force_hardware)
        bar.addWidget(refresh)
        self.hardware_export = export = QPushButton('Export diagnostic report')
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
        self.focus.hw_next = self.focus.hw_meta_next = 0.0
        self.tick_hardware()

    def tick_hardware(self):
        for watch in self.watches.values():
            self._tick_hardware(watch)

    def _tick_hardware(self, watch):
        if watch.current.state == 'MISSING':
            return
        now = time.monotonic()
        if watch.hw_future is not None:
            if not watch.hw_future.done(): return
            future, watch.hw_future = watch.hw_future, None
            if watch.hw_future_generation == watch.hw_generation:
                try:
                    result = future.result()
                except Exception:
                    LOG.exception('Hardware sample failed')
                    watch.hw_previous = None
                    if watch is self.focus:
                        self.hardware_status.setText('Hardware sample failed; see app.log. Retrying.')
                else:
                    # Metadata is refreshed independently; failed queries must not pretend to be zero.
                    previous = watch.hardware
                    info = result.info if 'driver' in result.status else previous.info
                    module = result.module if 'module' in result.status else previous.module
                    watch.hardware = Hardware(result.interface, result.timestamp, result.mono,
                                             result.stats, info, module, {**previous.status, **result.status})
                    for event in hardware_changes(watch.hw_previous, result, self.boot) + module_alarms(previous, result, self.boot):
                        self.store.add(event)
                        self.notify(event)
                    watch.hw_previous = result if result.stats else None
                    ok = result.status.get('stats') == 'Available'
                    if ok != watch.hw_status_previous:
                        self.store.add(Event(result.interface,self.boot,result.timestamp,'monitor',
                            'info' if ok else 'warning','monitor', 'Hardware counters: '+result.status.get('stats','Unknown')))
                        watch.hw_status_previous = ok
                    if watch is self.focus:
                        self.render_hardware()
        if now >= watch.hw_next:
            meta = now >= watch.hw_meta_next
            watch.hw_future_generation = watch.hw_generation
            watch.hw_future = self.hw_pool.submit(collect, watch.name, meta)
            watch.hw_next = now + self.settings.hardware_interval
            if meta: watch.hw_meta_next = now + max(60,self.settings.hardware_interval)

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
        self.trace.show_page()
        self.sync_activity()
        self.general.show_link(self.settings.interface)
        if self.tabs.currentWidget() in (self.general, self.overview, self.activity):
            self.network_next = 0.
        self.refresh()

    def invalidate_outages(self, *_):
        self.outage_revision = -1
        if self.isVisible(): self.refresh_outages()

    def selected_outages(self):
        idx = self.outage_scope.currentIndex()
        rows = self.store.outages(self.settings.interface, self.boot if idx == 2 else None)
        if idx in (0,1):
            cutoff = time.time() - (86400 if idx == 0 else 7*86400)
            rows = [o for o in rows if o.start >= cutoff]
        return rows

    def uptime_for(self, days):
        """Share the most recent 24 h estimate with Trace. Only read a week on demand."""
        key = self.settings.interface, self.settings.interval
        if key != self.uptime_key:
            self.uptime_stop.set()
            self.uptime_key = key
            self.uptime_stop = StopEvent()
            self.uptime_results.clear()
            self.uptime_due.clear()
            self.uptime_status = 'Calculating sampled uptime…'
        now = time.monotonic()
        windows = tuple(d for d in ((1, 7) if days == 7 else (1,)) if now >= self.uptime_due.get(d, 0))
        if windows and not self.uptime_job.isActive() and not self.uptime_stop.is_set():
            adapter, interval = key
            stop = self.uptime_stop
            path = self.store.path
            stamp = time.time()

            def ready(results, error):
                if not stop.is_set() and key == (self.settings.interface, self.settings.interval):
                    if error:
                        self.uptime_status = 'Sampled uptime unavailable · retrying'
                    else:
                        self.uptime_results.update(results)
                    for window in windows:
                        # A newly monitored adapter may have only one sample.
                        short = window == 1 and not any(self.uptime_results.get(1, ())[:2])
                        delay = 10 if error else max(2, interval) if short else 60
                        self.uptime_due[window] = time.monotonic() + delay
                if self.isVisible() and not self.isMinimized() and not self.trace.compact:
                    if self.tabs.currentWidget() is self.outages_page:
                        self.refresh_outages()
                    elif self.trace.enabled and self.tabs.currentWidget() is self.general:
                        self.trace.metrics.present(self)

            self.uptime_job.submit(
                lambda: read_uptime(path, adapter, stamp, max(3, interval*1.5), windows, stop.is_set), ready)
        return self.uptime_results.get(days)

    def refresh_outages(self):
        now = time.time()
        if self.trace.enabled and self.trace.show_tunnel():
            self.outage_revision = -1
            return
        if self.outage_revision != self.store.revision or now >= getattr(self,'outage_at',0):
            selected = self.outage_table.selectionModel().selectedRows()
            old = self.outage_rows[selected[0].row()] if selected else None
            rows = self.selected_outages()
            self.trace.outage_summary.present(rows)
            self.outage_rows = rows[:1000]
            self.outage_revision = self.store.revision
            self.outage_at = now + 60
            selection = self.outage_table.selectionModel()
            selection.blockSignals(True)
            self.outage_model.replace(self.outage_rows, self.boot)
            if old is not None:
                for i, outage in enumerate(self.outage_rows):
                    if (outage.boot, outage.start) == (old.boot, old.start):
                        self.outage_table.selectRow(i)
                        break
            selection.blockSignals(False)
            self.show_outage()
            idx=self.outage_scope.currentIndex()
            days=7 if idx==1 else 1
            self.outage_chart.set_data(rows, now, days)
            self.boot_outages = self.store.outages(self.settings.interface, self.boot, chronological=True)
        self.uptime_for(7)
        uptime = []
        for days in (1, 7):
            if days not in self.uptime_results:
                uptime.append(f'{days*24}h · {self.uptime_status}')
                continue
            up, down, ambiguous = self.uptime_results[days]
            known = up + down
            uptime.append(f'{days*24}h sampled up: {up/known*100:.3f}% over {duration(known)} known '
                          f'({duration(ambiguous)} ambiguous)' if known else f'{days*24}h sampled up: insufficient data')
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
            + '  |  '.join(uptime) + '\nRetained journal only; sampled uptime excludes gaps, reboots and state transitions. Chart: '+('7 days' if self.outage_scope.currentIndex()==1 else '24 hours'))

    def show_outage(self):
        selected = self.outage_table.selectionModel().selectedRows()
        if not selected:
            self.outage_detail.clear()
            self.trace.outage_details(None)
            return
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
        self.trace.outage_details(o)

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
            report={'version':VERSION,'exported_at':datetime.now().astimezone().isoformat(),'settings':asdict(replace(self.settings, custom_lists=())),
                'boot':self.boot,'journal_state':self.journal_state,'snapshot':asdict(self.current),'hardware':asdict(self.hardware),
                'outages':[asdict(o) for o in self.store.outages(self.settings.interface)],
                'recent_events_newest_first':[dict(r) for r in self.store.query(self.settings.interface,limit=2000,settings=self.settings)],
                'sampled_uptime':{str(d):dict(zip(('up_seconds','down_seconds','ambiguous_seconds'), sampled_uptime(self.store.samples(self.settings.interface,now-d*86400,now),max(3,self.settings.interval*1.5)))) for d in (1,7)}}
            Path(path).write_text(json.dumps(report,indent=2)+'\n')
            QMessageBox.information(self,APP,f'Diagnostic report exported to:\n{path}')
        except (OSError,ValueError) as e: QMessageBox.warning(self,APP,str(e))

    def list_menu(self, menu):
        watch = self.firewall_page.watch
        menu.addAction('Lists…', lambda: self.open_preferences(lists=True))
        refresh = menu.addAction('Refresh lists', lambda: watch.check(True))
        menu.aboutToShow.connect(lambda: list_status(None, refresh, watch))

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(icon_for(self.colors.warn, self.tray_palette), self)
        self.menu = QMenu()
        self.menu.addAction('Open LinkWatch', self.show_window)
        self.menu.addAction('Preferences', self.open_preferences)
        self.list_menu(self.menu)
        self.updates.attach_tray(self.menu)
        self.menu.addAction('Open data folder', self.open_data)
        self.menu.addAction('Export diagnostic report', self.export_diagnostics)
        self.menu.addSeparator()
        quit_action = self.menu.addAction('Quit monitoring', self.quit_app)
        quit_action.setShortcut(QKeySequence('Ctrl+Q'))
        self.addAction(quit_action)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.tray_clicked)
        self.tray.messageClicked.connect(self._notice_clicked)
        self.tray.show()

    def apply_theme(self, theme=None, accent=None, ui_style=None):
        # Preview a preference without changing the monitor's saved settings.
        self.theme = theme = theme or self.settings.theme
        self.ui_style = ui_style or self.settings.ui_style
        saved = self.settings.highlight_for(self.ui_style) if theme == 'The Developer' else self.settings.accent
        self.colors = appearance(theme, accent or saved, self.ui_style)
        app = QApplication.instance()
        colors = self.colors
        # Qt uses its native palette for check marks, arrows and popup selections.
        button, button_text = ('#e2eef6', '#102f44') if theme == 'Aero' else (colors.card, colors.fg)
        native = QPalette(QColor(button))
        role = QPalette.ColorRole
        for key, value in (
            (role.Window, colors.panel), (role.Base, colors.bg), (role.AlternateBase, colors.panel),
            (role.WindowText, colors.fg), (role.Text, colors.fg), (role.ButtonText, button_text),
            (role.Highlight, colors.selected), (role.HighlightedText, colors.on_selected),
            (role.ToolTipBase, colors.card), (role.ToolTipText, colors.fg),
            (role.Link, colors.accent), (role.PlaceholderText, colors.muted),
        ):
            native.setColor(key, QColor(value))
        trace = self.ui_style == 'Trace'
        self.trace.prepare_style(trace, theme)
        app.setPalette(native)
        css = stylesheet(theme, colors)
        if trace:
            css += trace_style(colors, theme == 'Retro Terminal')
        app.setStyleSheet(compatible_style(css))
        for card in self.findChildren(DashboardCard):
            card.developer = theme == 'The Developer'
            card.ground = QColor(colors.bg)
            card.update()
        self.tray_palette = colors if theme in ('Skyline', 'The Developer') else None
        icon = brand_icon(self.colors)
        app.setWindowIcon(icon)
        self.setWindowIcon(icon)
        self.version_label.set_appearance(self.colors)
        self.banner.set_appearance(theme, self.colors)
        self.brand_credit.set_appearance(self.colors)
        self.graph.set_appearance(self.colors)
        self.outage_chart.colors = self.colors
        self.outage_chart.update()
        self.activity.set_appearance(self.colors)
        self.firewall_page.set_appearance(theme, self.colors)
        if self.wifi_window:
            self.wifi_window.set_appearance(theme, self.colors)
        self.trace.apply(trace)
        self.restore_display()
        # Refresh presentation and severity colours on the next visible frame.
        self.event_revision = -1
        if hasattr(self, 'tray'):
            self._tray_color = None
            self.refresh()

    def restore_display(self):
        s = self.settings
        self.preview_display(s.trace_traffic_view, s.traffic_view, s.table_density, s.reduce_motion)

    def preview_display(self, trace_mode, legacy_mode, density, reduce):
        if self.graph.mode != legacy_mode:
            self.graph.set_mode(legacy_mode)
        if self.trace.traffic.overlay != (trace_mode == 'overlay'):
            self.trace.traffic.set_mode(trace_mode, self.trace.compact)
        self.trace.set_density(density == 'Compact')
        if self.brand_credit.property('reduceMotion') != reduce:
            for button in (self.brand_credit, self.version_label):
                button.setProperty('reduceMotion', reduce)
            self.brand_credit.update_lid()
            self.version_label.update_motion()
        self.trace.update_motion()

    def drain_counters(self):
        for watch in self.watches.values():
            watch.classifier.drain()

    def _focus_changed(self, index):
        self.show_adapter(self.focus_choice.itemData(index))

    def _link_tool(self, dialog_type):
        link = self.general.link
        if not link or self.link_dialog or self.firewall_page.writing or self.wifi_window and self.wifi_window.mutating:
            return
        self.link_dialog = dialog = dialog_type(self, link)
        if isinstance(dialog, IPDialog):
            dialog.access_changed.connect(self._ip_access)
        try:
            dialog.exec()
        finally:
            self.link_dialog = None
            dialog.deleteLater()
            self.trace.access_label()

    def _ip_access(self):
        if self.link_dialog.mutating and self.firewall_page.session:
            self.firewall_page.lock()
        self.trace.access_label()

    def open_wifi(self, interface=''):
        if self.wifi_window is None:
            self.wifi_window = WifiWindow(self, self.settings.theme, self.colors)
            self.wifi_window.access_changed.connect(self._wifi_access)
            self.wifi_window.operation.connect(self._wifi_action)
            self.wifi_window.signal_changed.connect(
                lambda mode: self.persist_settings(replace(self.settings, wifi_signal=mode)))
            self.wifi_window.distance_changed.connect(
                lambda unit: self.persist_settings(replace(self.settings, wifi_distance=unit)))
        self.wifi_window.show_for(interface or self.settings.interface)

    def _wifi_access(self):
        if self.wifi_window.mutating and self.firewall_page.session:
            self.firewall_page.lock()
        self.trace.access_label()

    def _wifi_action(self, proposal, message, error, current=None):
        target = proposal.target
        name = target.radio.name
        if not self.settings.log_wifi or name not in self.watches:
            return
        # Log only submitted actions, never all scanned networks or credentials.
        info = 'Selected · ' + Association.point(target.point).describe()
        if current and proposal.action == 'Connect':
            peer = Association.point(current)
            info = (('Observed after request · ' + peer.describe()) if current.bssid == target.point.bssid
                    else info + '  ·  Observed after request · ' + peer.describe())
        if proposal.action == 'Connect' and target.radio.current:
            info += '  ·  Previous · ' + Association.point(target.radio.current).describe()
        self.store.add(Event(name, self.boot, time.time(), 'wifi', 'warning' if error else 'info',
                             'wifi_action', f'{proposal.action} · {error or message}',
                             monotonic=time.monotonic(), ap_info=info))
        self.watches[name].wifi_at = 0.

    def _recent_ap(self, watch):
        if self.settings.log_wifi and watch.association:
            seen, point = watch.association
            if 0 <= session_time() - seen <= max(8, self.settings.interval * 2):
                return point
        return None

    def _wifi_seen(self, watch, point):
        old = self._recent_ap(watch)
        previous = watch.association
        watch.association = (watch.wifi_started, point)
        if previous and previous[1].bssid == point.bssid:
            return
        info = point.describe()
        if old:
            info += '  ·  Previous · ' + old.describe()
        self.store.add(Event(watch.name, self.boot, time.time(), 'wifi', 'info',
                             'wifi_roam' if old else 'wifi_connected',
                             'Access point changed.' if old else 'Observed an active Wi-Fi connection.',
                             monotonic=time.monotonic(), ap_info=info))

    def _overview_focus(self, name):
        self.show_adapter(name)
        if self.trace.enabled:
            self.tabs.setCurrentWidget(self.general)

    def show_adapter(self, name):
        """Focus a running monitor without sampling, restarting or replaying the journal."""
        if name not in self.watches or name == self.settings.interface:
            return
        old = self.settings
        new = bind_adapter(old, name, self.adapters)
        if new.adapter_id != self.watches[name].identity:
            self.inventory_at = 0.
            self.check_inventory()
            return
        if old.reviewed_adapter == old.adapter_id:
            new = replace(new, reviewed_adapter=new.adapter_id)
        self.persist_settings(new)
        self.focus = self.watches[name]
        self._display_watch(reset=False)
        self.refresh()

    def _display_watch(self, *, reset):
        s = self.settings
        self.general.show_link(s.interface)
        self.network_next = 0.
        self.activity.set_adapter(s.interface, s.adapter_id, watches=self.watches, reset=reset)
        self._update_routes()
        self.focus_choice.blockSignals(True)
        self.focus_choice.clear()
        for name in self.watches:
            self.focus_choice.addItem(name, name)
            self.focus_choice.setItemData(self.focus_choice.count()-1, escape(self.friendly_name(name)),
                                          Qt.ItemDataRole.ToolTipRole)
        self.focus_choice.setCurrentIndex(self.focus_choice.findData(s.interface))
        self.focus_choice.blockSignals(False)
        multiple = len(self.watches) > 1
        self.focus_choice.setVisible(multiple or self.trace.enabled)
        self.adapter_caption.setText(f'MONITORING {len(self.watches)}' if multiple else 'MONITORED ADAPTER')
        self._set_adapter_title()
        self.event_title.setVisible(not multiple)
        self.all_events.setVisible(multiple)
        if not multiple:
            self.all_events.setChecked(False)
        self.graph.samples.clear()
        self.graph.samples.extend(self.focus.history)
        self.graph.set_status(self.focus.graph_status)
        self.outage_revision = self.stats_revision = self.event_revision = -1
        self.stats = None
        self.uptime_stop.set()
        self.uptime_key = None
        self.outage_table.clearSelection()
        self.outage_rows = []
        self.outage_model.replace([], self.boot)
        self.outage_detail.clear()
        self.table.clearSelection()
        self.trace.reset()
        self.render_hardware()

    def _profile(self, watch):
        if watch is self.focus:
            return self.settings
        speed, automatic = self.settings.speed_profiles.get(watch.identity, (0, True))
        return replace(self.settings, interface=watch.name, adapter_id=watch.identity,
                       expected_speed=speed, auto_speed=automatic)

    def _learn(self, watch, current):
        if watch is self.focus:
            self.learn_current_speed(current)
        elif current.state == 'UP' and current.speed:
            profile = self._profile(watch)
            learned = learn_speed(profile, current)
            if profile != learned:
                profiles = {**self.settings.speed_profiles, watch.identity: (learned.expected_speed, True)}
                self.persist_settings(replace(self.settings, speed_profiles=profiles))

    def start_monitor(self, *, preserve=False, restart=()):
        """One journal reader, a separate observation chain per checked interface."""
        old, self.watches = self.watches, {}
        fresh = []
        for name in self.settings.interfaces:
            identity = (self.settings.adapter_id if name == self.settings.interface
                        else self.settings.monitored[name])
            watch = old.get(name)
            if preserve and watch and watch.identity == identity and name not in restart:
                self.watches[name] = old.pop(name)
            else:
                device = self.adapters.get(name)
                self.watches[name] = DeviceWatch(name, identity, TrafficClassifier(),
                                                 bool(device and device.physical))
                fresh.append(self.watches[name])
        for watch in old.values():
            watch.close()
        self.last_alert = {k: v for k, v in self.last_alert.items() if k[0] in self.watches and k[0] not in old}
        self.focus = self.watches[self.settings.interface]
        self.network_generation += 1
        self.timeline.keep(set(self.watches) - set(old))
        for name in old:
            self.tunnels.pop(name, None)
        for watch in fresh:
            name = watch.name
            watch.last_neighbor = self.store.last_neighbors(name, watch.identity)
            current = self.read_current() if watch is self.focus else self.read_current(watch)
            self._learn(watch, current)
            watch.previous = watch.current = current
            if current.state != 'MISSING':
                watch.classifier.start(name)
            if current.state == 'MISSING' and not watch.physical and watch.identity.startswith('virtual:'):
                hint = identify_tunnel(LinkInfo(name, current.ifindex, state=current.state),
                                       mode=self.settings.tunnel_modes.get(watch.identity, ''))
                if hint and name not in self.tunnels:
                    self.tunnels[name] = hint
            watch.graph_status = watch.classifier.status
            profile = self._profile(watch)
            self.store.add(Event(name, self.boot, time.time(), 'monitor', 'info', 'monitor',
                f'Monitor started: {current.state}; driver {current.driver or "unknown"}; '
                f'expected minimum {profile.expected_speed} Mbps; sample interval {profile.interval}s; '
                f'device {self.friendly_name(name)}; startup selection {"automatic" if profile.auto_select else "pinned"}.'))
            if (current.state == 'UP' and current.speed is not None and profile.expected_speed
                    and current.speed < profile.expected_speed and not (current.wireless and profile.auto_speed)):
                self.store.add(Event(name, self.boot, time.time(), 'sysfs', 'warning', 'speed_low',
                    f'Initial negotiated speed {current.speed:,} Mbps; expected at least {profile.expected_speed:,} Mbps.'))
            self.store.sample(current, self.boot, None)
        for name, value in self.tunnels.items():
            if name in self.watches and name not in self.timeline.last:
                self._observe_tunnel(value)
        self._display_watch(reset=self.focus in fresh)
        for watch in fresh:
            self.activity.baselines[watch.name] = watch.current
        self.store.prune_samples(time.time())
        self.prune_at = time.monotonic() + 3600
        self.timer.start(self.settings.interval * 1000)
        self.journal.start()
        self.refresh()

    def on_journal_status(self, status, detail):
        previous = self.journal_state
        self.journal_state, self.journal_detail = status, detail
        if status != previous:
            self.outage_revision = -1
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
        if self.settings.firewall_enabled:
            self.firewall_page.watch.journal(record, self.boot, self.journal_live_after)
        for watch in self.watches.values():
            event = journal_event(record, watch.name, watch.current.pci, self.boot, self.settings)
            if event and watch.current.wireless and self.settings.log_wifi:
                live = (event.boot == self.boot and event.monotonic is not None
                        and event.monotonic >= self.journal_live_after and abs(time.time() - event.timestamp) < 10)
                ap = self._recent_ap(watch) if live else None
                info = kernel_peer(event.message, ap)
                if not info and event.kind in ('link_down', 'link_up') and ap:
                    info = ap.describe()
                if info:
                    event = replace(event, ap_info=info)
            if event and self.store.add(event):
                # On boot replay, do not send desktop alerts for earlier events.
                if (event.boot == self.boot and event.monotonic is not None
                        and event.monotonic >= self.journal_live_after):
                    if event.kind == 'link_down' and event.adapter in self.adapters and self.adapters[event.adapter].physical:
                        self.timeline.note_drop(event.adapter, event.monotonic)
                    self.notify(event)

    def friendly_name(self, name=None):
        name = name or self.settings.interface
        if self.waiting_for_adapter and self.settings.auto_select:
            return 'Waiting for a network adapter…'
        item = self.adapters.get(name)
        return item.display(self.settings.aliases) if item else f'{name} (not present)'

    def _set_adapter_title(self):
        name = self.settings.interface
        device = self.adapters.get(name)
        tunnel = self.tunnels.get(name)
        text = self.friendly_name()
        if len(self.watches) > 1 or self.trace.enabled:
            text = 'Not present' if not device else self.settings.aliases.get(device.identity) or (
                tunnel.title if tunnel else device.friendly)
        elif tunnel and device and device.identity not in self.settings.aliases:
            text = f'{name} ({tunnel.title})'
        if text != self.adapter_title.text():
            self.adapter_title.setText(text)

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

    def read_current(self, watch=None):
        watch = watch or self.focus
        current = snapshot(watch.name)
        item = self.adapters.get(current.interface)
        if item and item.wireless:
            current = replace(current, wireless=True)
        # Include time asleep when deciding whether a worker result is fresh.
        now = time.clock_gettime(time.CLOCK_BOOTTIME)
        connected = current.wireless and current.state == 'UP'
        if watch.wifi_future is not None and watch.wifi_future.done():
            generation, future = watch.wifi_future_generation, watch.wifi_future
            watch.wifi_future = None
            if generation == watch.wifi_generation and connected:
                try:
                    value = future.result()
                except Exception:
                    LOG.exception('Wi-Fi rate query failed')
                    value = None
                if isinstance(value, tuple):
                    value, point = value
                    if (point and self.settings.log_wifi and now - watch.wifi_started <= max(8, self.settings.interval * 2)
                            and watch.current.ifindex == current.ifindex):
                        self._wifi_seen(watch, point)
                watch.wifi_cached = (watch.wifi_started, value)
        if not self.settings.log_wifi:
            watch.association = None
        if not connected:
            watch.wifi_cached = None
            watch.wifi_at = 0.0
            if watch.previous and watch.previous.wireless and watch.previous.state == 'UP':
                watch.wifi_generation += 1
            return current
        if watch.wifi_future is None and now >= watch.wifi_at:
            watch.wifi_future_generation = watch.wifi_generation
            watch.wifi_started = now
            watch.wifi_future = self.wifi_pool.submit(wireless_rate, current.interface, self.settings.log_wifi)
            watch.wifi_at = now + max(2, self.settings.interval)
        if watch.wifi_cached and now - watch.wifi_cached[0] <= max(8, self.settings.interval * 2):
            return replace(current, speed=watch.wifi_cached[1] or current.speed)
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
        if adapters != self.adapters:
            self.network_generation += 1
            self.network_next = 0.
        self.adapters = adapters
        for name in tuple(self.tunnels):
            if (name not in adapters and name not in self.watches) or (
                    name in adapters and adapters[name].physical):
                del self.tunnels[name]
        self._update_routes()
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
        changed = {name: adapter_identity(self.settings, name, adapters)
                   for name, w in self.watches.items()
                   if adapter_identity(self.settings, name, adapters) != w.identity}
        if changed:
            settings = self.settings
            if settings.interface in changed:
                settings = bind_adapter(settings, settings.interface, adapters)
            if settings.monitored:
                settings = replace(settings, monitored={**settings.monitored, **changed}, reviewed_adapter='')
            self.persist_settings(settings)
            for name in changed:
                self.store.add(Event(name, self.boot, time.time(), 'monitor', 'warning', 'monitor',
                                     'Monitored device identity changed; counter baselines reset. Review adapter and minimum speed. Historical events remain keyed by interface name.'))
            self.journal.stop()
            self.start_monitor(preserve=True, restart=changed)
            return True
        if old_inventory != inventory_signature(adapters):
            self.store.add(Event(self.settings.interface, self.boot, time.time(), 'monitor', 'info', 'monitor', 'Physical network adapter inventory changed; review Preferences. Monitoring remains on the selected interface.'))
        self._set_adapter_title()
        return False

    def pulse_preferences(self):
        if self.colors.ink:
            self.prefs.setStyleSheet(f"QPushButton {{ border-color: {self.colors.accent}; }}")
            return
        # Smooth low-intensity border pulse, with no movement or layout shift.
        accent = QColor(self.colors.accent)
        base = QColor(self.colors.border)
        mix = .35 + .65 * (.5 + .5 * math.sin(time.monotonic()*3.0))
        rgb = [round(a+(b-a)*mix) for a,b in zip((base.red(),base.green(),base.blue()),(accent.red(),accent.green(),accent.blue()))]
        self.prefs.setStyleSheet(f'QPushButton {{ border: 1px solid rgb({rgb[0]}, {rgb[1]}, {rgb[2]}); }}')

    def update_review(self):
        pending = needs_review(self.settings, self.adapters)
        self.prefs.setText('' if self.trace.enabled else 'Preferences •' if pending else 'Preferences')
        self.prefs.setAccessibleName('Preferences · review needed' if pending else 'Preferences')
        self.prefs.setToolTip('Review monitored interface and expected speed' if pending else 'Open LinkWatch preferences')
        if pending and not self.preferences_open and self.isVisible() and self.brand_credit.allows_motion():
            if not self.pulse_timer.isActive():
                self.pulse_timer.start()
        else:
            self.pulse_timer.stop()
            self.prefs.setStyleSheet(f'border-color: {self.colors.accent};' if pending else '')
        if pending and not self.review_announced:
            self.review_announced = True
            if self.settings.notifications and self.tray.isVisible():
                self._threat_until = 0.
                self.tray.showMessage(APP, 'Review the monitored interface and expected minimum speed in Preferences.', QSystemTrayIcon.MessageIcon.Information, 6000)
        elif not pending:
            self.review_announced = False

    def poll(self):
        # A hotplug can recreate one watch in the middle of a tick. Only
        # sample watches that still own their original counter chain.
        before = set(self.watches.values())
        self.check_inventory()
        readings = {w: self.read_current() if w is self.focus else self.read_current(w)
                    for w in self.watches.values() if w in before}
        replacements = {w for w, new in readings.items() if w.previous and w.previous.replaced_by(new)}
        if replacements or any(w.previous and w.previous.state == 'MISSING' and new.state != 'MISSING'
                               for w, new in readings.items()):
            self.inventory_at = 0.
            self.check_inventory()
            restart = {w.name for w in replacements if self.watches.get(w.name) is w}
            if restart:
                self.journal.stop()
                self.start_monitor(preserve=True, restart=restart)
        for watch, new in readings.items():
            if self.watches.get(watch.name) is watch:
                self._sample_watch(watch, new)
        self._sample_tunnels()
        if time.monotonic() >= self.prune_at:
            self.store.prune_samples(time.time())
            self.prune_at = time.monotonic() + 3600
        self.update_status()

    def _sample_watch(self, watch, new):
        old = watch.previous
        presence_changed = old and (old.state == 'MISSING') != (new.state == 'MISSING')
        if presence_changed:
            watch.reset_hardware()
            self.network_generation += 1
            self.network_next = self.inventory_at = 0.
            if old.state == 'MISSING':
                watch.classifier.start(new.interface)
            else:
                watch.classifier.stop()
        if not self.preferences_open:
            self._learn(watch, new)
        if old is not None:
            if (old.state != new.state or
                    old.counters.get('carrier_changes') != new.counters.get('carrier_changes')):
                watch.reset_neighbor_query()
            if (old.state == 'UP' and new.state in ('MISSING', 'ADMIN DOWN', 'DOWN')
                    and watch.physical):
                self.timeline.note_drop(watch.name, new.mono)
            for event in changes(old, new, self._profile(watch), self.boot):
                if (old.wireless or new.wireless) and (point := self._recent_ap(watch)):
                    event = replace(event, ap_info=('Last observed · ' if new.state != 'UP' else '') + point.describe())
                self.store.add(event)
                self.notify(event)
            if old.wireless and new.state != 'UP' and watch.association:
                if point := self._recent_ap(watch):
                    self.store.add(Event(watch.name, self.boot, new.wall, 'wifi', 'info',
                                         'wifi_disconnected', 'The Wi-Fi link went down.',
                                         monotonic=new.mono, ap_info='Last observed · ' + point.describe()))
                watch.association = None
        delta = counter_delta(old, new, self.settings.interval)
        sample = byte_rates(delta, new.mono - old.mono) if delta is not None else None
        self.activity.record_adapter(old, new, delta, watch.identity, self.boot)
        split = watch.classifier.sample(self.settings.interval)
        # A reset, transition or suspend also breaks the split timeline.
        point = (sample, split.local, split.internet) if sample is not None else (None, None, None)
        watch.record_traffic(new.wall, point)
        watch.graph_status = split.status or ('Waiting for a complete traffic interval…' if sample is None else '')
        self.store.sample(new, self.boot, sample)
        watch.previous = watch.current = new
        if watch is self.focus:
            self.graph.push(*point, status=watch.graph_status)
            if presence_changed:
                self.render_hardware()

    def reset_neighbor_query(self):
        self.focus.reset_neighbor_query()

    def tick_neighbors(self):
        for watch in self.watches.values():
            self._tick_neighbors(watch)

    def _tick_neighbors(self, watch):
        current = watch.current
        adapter = self.adapters.get(current.interface)
        if current.state != 'UP' or current.wireless or not adapter or not adapter.physical:
            return
        now = time.clock_gettime(time.CLOCK_BOOTTIME)
        if watch.neighbor_future is not None:
            if not watch.neighbor_future.done():
                return
            future, watch.neighbor_future = watch.neighbor_future, None
            # Discard results delivered after a long sleep or blocked event loop.
            if now < watch.neighbor_next:
                try:
                    result = future.result()
                except Exception:
                    LOG.exception('LLDP query failed')
                    watch.neighbor_status = 'LLDP query failed'
                else:
                    if result.interface == current.interface:
                        watch.neighbor_status = result.status
                        if result.peers:
                            self.store.observe_neighbors(result, watch.identity, self.boot)
                            watch.last_neighbor = self.store.last_neighbors(current.interface, watch.identity)
        if now >= watch.neighbor_next:
            watch.neighbor_future = self.neighbor_pool.submit(collect_neighbors, current.interface)
            watch.neighbor_next = now + 15

    def update_neighbor_row(self):
        watch = self.focus
        adapter = self.adapters.get(self.current.interface)
        if self.current.wireless or (adapter and not adapter.physical):
            status = 'LLDP is available on physical Ethernet adapters'
        elif self.current.state != 'UP':
            status = f'Interface {self.current.state.lower()}'
        else:
            status = watch.neighbor_status
        if watch.last_neighbor is None:
            value = status
        elif status:
            seen = local_time(watch.last_neighbor['timestamp'])
            value = f'Last seen: {watch.last_neighbor["summary"]} · {seen} · {status}'
        else:
            value = watch.last_neighbor['summary']
        self.neighbor_info.setText(f'Connected switch: {value}')

    def refresh_network(self):
        self.network_next = 0.
        self.general.status.setText('Refreshing…')
        self.general.link_changed.emit()
        self.tick_network()

    def show_vpn_history(self):
        filters = (self.all_events, self.source, self.severity, self.scope, self.search)
        for control in filters:
            control.blockSignals(True)
        self.all_events.setChecked(len(self.watches) > 1)
        self.source.setCurrentText('VPN')
        self.severity.setCurrentIndex(0)
        self.scope.setCurrentIndex(1)
        self.search.clear()
        for control in filters:
            control.blockSignals(False)
        self.event_reset.sync()
        self.history_delay.stop()
        if self.tabs.currentWidget() is self.events_page:
            self.refresh_table()
        else:
            self.tabs.setCurrentWidget(self.events_page)

    def _observe_tunnel(self, tunnel):
        physical = {name: watch.current.state for name, watch in self.watches.items()
                    if watch.physical}
        tunnel, event = self.timeline.observe(tunnel, physical)
        if event and self.store.add(event):
            self.notify(event)
        return tunnel

    def _update_routes(self):
        self.activity.set_interfaces(self.adapters, {name for name, value in self.tunnels.items()
            if name in self.adapters and value.vpn and value.state not in ('Disconnected', 'Unknown')})

    def _sample_tunnels(self):
        # Handle a disappearing tunnel at the normal sample interval, even
        # if its NetworkManager connection has already been removed.
        for name, watch in self.watches.items():
            current = watch.current
            tunnel = self.tunnels.get(name)
            if tunnel and current.state in ('MISSING', 'ADMIN DOWN', 'DOWN'):
                state = 'Disconnected' if tunnel.vpn else 'Interface down'
                self.tunnels[name] = self._observe_tunnel(replace(tunnel, state=state, handshake=None,
                    reason='Interface missing' if current.state == 'MISSING' else 'Interface down'))
            if current.state == 'MISSING' and watch is self.focus:
                self.general.show_link(name, status='Waiting for this adapter…')
        self._update_routes()

    def _accept_network(self, report):
        tunnels = dict(report.tunnels)
        for name, watch in self.watches.items():
            item = self.adapters.get(name)
            if item and item.physical or self.settings.tunnel_modes.get(watch.identity) == 'ignore':
                tunnels.pop(name, None)
                continue
            current = watch.current
            prior = self.tunnels.get(name)
            value = tunnels.get(name)
            if value and current.ifindex and value.index and current.ifindex != value.index:
                # The UI and worker sampled different devices with the same name.
                self.network_next = self.inventory_at = 0.
                tunnels.pop(name, None)
                continue
            if current.state == 'MISSING' or (current.mono > report.started and current.state in ('ADMIN DOWN', 'DOWN')):
                if prior or value:
                    base = prior or value
                    value = replace(base, state='Disconnected' if base.vpn else 'Interface down',
                                    reason='Interface missing' if current.state == 'MISSING' else 'Interface down',
                                    handshake=None)
            else:
                value = self.timeline.reconcile(name, prior, value, report.plugins)
            if value:
                tunnels[name] = self._observe_tunnel(value)
        self.tunnels = tunnels
        self._update_routes()
        self._set_adapter_title()
        if (report.general and self.tabs.currentWidget() is self.general and not self.trace.compact
                and self.isVisible() and not self.isMinimized()):
            name = self.settings.interface
            link = report.links.get(name)
            if self.current.state == 'MISSING':
                self.general.show_link(name, status='Waiting for this adapter…')
            elif link and link.state != 'MISSING' and self.current.ifindex in (None, link.index):
                self.general.show_link(name, link, report.resolvers, 'Updated ' + time.strftime('%H:%M:%S'))
            else:
                self.general.show_link(name, status='Waiting for a fresh reading…')

    def _network_unavailable(self):
        # Keep the last trusted transition in the timeline. Failed reads
        # neither prove recovery nor count as missing manager sessions.
        self.timeline.absent.clear()
        for name, tunnel in self.tunnels.items():
            if tunnel.state not in ('Disconnected', 'Interface down'):
                self.tunnels[name] = replace(tunnel, state='Unknown', handshake=None,
                                             reason='Waiting for fresh tunnel information')
        self._update_routes()
        self.general.show_link(self.settings.interface, status='Reading unavailable. Retrying…')

    def tick_network(self):
        now = time.monotonic()
        visible = self.isVisible() and not self.isMinimized() and not self.trace.compact
        general = self.tabs.currentWidget() is self.general and visible
        overview = self.tabs.currentWidget() is self.overview and visible
        offset = time.clock_gettime(time.CLOCK_BOOTTIME) - now
        if abs(self.network_offset - offset) > 1:
            self.network_offset = offset
            self.network_generation += 1
            self.network_next = 0.
            self.general.show_link(self.settings.interface)
        if self.network_job is not None and self.network_job.done():
            job, self.network_job = self.network_job, None
            if self.job_generation == self.network_generation:
                try:
                    report = job.result()
                except Exception:
                    # A parser or tool failure must never expose data in app.log.
                    self._network_unavailable()
                else:
                    if now - report.started <= 8:
                        self._accept_network(report)
                    else:
                        self._network_unavailable()
                        self.network_next = 0.
        if self.network_job is None and now >= self.network_next:
            virtual = {n for n, device in self.adapters.items() if not device.physical}
            watched = virtual.intersection(self.watches)
            if general or virtual:
                self.job_generation = self.network_generation
                self.network_job = self.network_pool.submit(collect_network, dict(self.adapters),
                    self.settings.interfaces, dict(self.settings.tunnel_modes), general)
            self.network_next = now + (3 if watched else 5 if general or overview else 15)
        if overview:
            self.overview.present(self.watches, self.adapters, self.tunnels, self.settings, self.colors)

    def notify(self, event):
        if not self.settings.notifications or not self.tray.isVisible():
            return
        if event.source == 'vpn':
            if not self.settings.vpn_notifications or event.kind == 'vpn_connected':
                return
            if event.kind in ('vpn_restored', 'tunnel_up'):
                key, icon = 'up', QSystemTrayIcon.MessageIcon.Information
            elif event.severity == 'warning':
                key, icon = 'down', QSystemTrayIcon.MessageIcon.Warning
            else:
                return
            title = LABELS[event.kind]
        elif event.adapter in self.tunnels and event.kind in (
                'link_down', 'observed_down', 'link_up', 'observed_up', 'state_change', 'carrier_counter'):
            return  # One notification per observed tunnel transition.
        elif event.kind in ('link_down', 'observed_down'):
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
        key = (event.adapter, key)
        if now - self.last_alert.get(key, -10000) < cooldown:
            return
        self.last_alert[key] = now
        self._threat_until = 0.
        self.tray.showMessage(f'{APP} · {title}', f'{event.adapter}: {event.message[:400]}', icon, 5500)

    def _tunnel_metrics(self, tunnel):
        """Keep VPN samples separate from physical, journal-derived outages."""
        name = tunnel.name
        wg = tunnel.protocol == 'WireGuard'
        self.metric_titles['link'].setText('VPN STATE' if tunnel.vpn else 'TUNNEL STATE')
        self.metric_titles['speed'].setText('LAST HANDSHAKE' if wg else 'INTERFACE')
        self.metric_titles['outages'].setText('INTERRUPTIONS')
        self.metric_titles['downtime'].setText('COMPLETED DOWNTIME')
        self.metrics['link'][0].setText(tunnel.state)
        self.metrics['link'][1].setText(tunnel.protocol + ' · ' + name)
        self.metrics['link'][1].setToolTip(escape(f'{tunnel.title} · {name}. {tunnel.evidence}. {tunnel.reason}.'))
        self.metrics['speed'][0].setText(tunnel.handshake_text() if wg else self.current.state)
        self.metrics['speed'][1].setText(('Latest peer · read-only' if tunnel.handshake is not None
                                            else 'No peer data available') if wg else 'Local interface state')
        stats = self.timeline.stats.get(name, Interruptions())
        self.metrics['outages'][0].setText(str(stats.count))
        self.metrics['outages'][1].setText('Since monitoring began')
        self.metrics['downtime'][0].setText(duration(stats.seconds) if stats.completed else '—')
        detail = ('Awaiting recovery' if name in self.timeline.interrupted else
                  'Some durations unknown' if stats.unknown else 'Sampled interruptions')
        self.metrics['downtime'][1].setText(detail)
        return stats.count

    def update_status(self):
        s = self.current
        self.update_neighbor_row()
        expected = self.settings.expected_speed
        low = s.state == 'UP' and s.speed is not None and expected > 0 and s.speed < expected and not (s.wireless and self.settings.auto_speed)
        self.low_speed = low
        link_color = self.colors.state_ink(s.state)
        tray_color = self.colors.warn if s.state == 'UP' and (low or self.journal_state != 'live') else link_color
        device = self.adapters.get(s.interface)
        tunnel = self.tunnels.get(s.interface)
        if tunnel:
            link_color = self.colors.state_ink(tunnel.state)
            tray_color = link_color
        else:
            self.metric_titles['link'].setText('CURRENT LINK')
            self.metric_titles['speed'].setText('NEGOTIATED SPEED')
            self.metric_titles['outages'].setText('KERNEL LINK LOSSES')
        self.metrics['link'][0].setText(s.state)
        self.metrics['link'][0].setStyleSheet(f'color: {link_color};')
        link_detail = ('Physical carrier' if device and device.physical and s.state in ('UP', 'DOWN') else 'Interface state')
        self.metrics['link'][1].setText(tunnel.state if tunnel else link_detail)
        self.metrics['speed'][0].setText(speed_text(s.speed))
        self.metrics['speed'][0].setStyleSheet(f'color: {self.colors.warn if low else self.colors.fg};')
        self.metrics['speed'][1].setText((f'Wi-Fi reference: {speed_text(expected)}' if s.wireless and self.settings.auto_speed else f'Target ≥ {speed_text(expected)}') if expected else ('Waiting to learn link speed' if self.settings.auto_speed else 'Speed threshold off'))
        stripes = {'link': {'UP': '#68d40d', 'DOWN': '#ff1701'}.get(s.state, '#ffd800'),
                   'speed': '#ffd800' if low else '#2eaef7', 'outages': '#1a1f7b', 'downtime': '#1ddcf6'}
        if tunnel:
            count = self._tunnel_metrics(tunnel)
            stripes['link'] = {'Connected':'#68d40d', 'Disconnected':'#ff1701'}.get(tunnel.state, '#ffd800')
        for key, stripe in stripes.items():
            self.metrics[key][0].parentWidget().set_stripe(stripe if self.colors.light else None)
        info = self.hardware.info if self.hardware.interface == s.interface else {}
        driver = s.driver or info.get('driver') or 'unavailable'
        version = s.driver_version or info.get('version') or 'unavailable'
        bus = f'USB ID: {info["USB ID"]}' if info.get('USB ID') else f'PCI: {s.pci or "not available"}'
        if tunnel:
            self.adapter_info.setText(f'{tunnel.title}  ·  MTU {s.mtu or "—"}\n{tunnel.reason}')
            self.neighbor_info.setText('Detection · ' + tunnel.evidence)
        else:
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
        if tunnel:
            line = f'{tunnel.title} · {tunnel.state}\nObserved interruptions: {count}'
        else:
            count = self.stats.losses if self.stats is not None else '—'
            line = f'{s.state} · {speed_text(s.speed)}\nKernel link losses this boot: {count}'
        self.tray.setToolTip(f'{APP}\n{self.friendly_name()}: {line}\n{prefix}'
                             + ('\nPreferences review needed' if needs_review(self.settings, self.adapters) else ''))
        if self.trace.enabled and self.isVisible() and not self.isMinimized():
            self.trace.present()

    def refresh(self):
        self.update_review()
        self.tick_hardware()
        self.tick_neighbors()
        self.tick_network()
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
        if self.isVisible() and not self.trace.compact:
            if self.tabs.currentWidget() is self.events_page and not self.history_delay.isActive() and (
                    self.event_revision != self.store.revision or self._event_key() != self.event_key):
                self.refresh_table()
            elif self.tabs.currentWidget() is self.outages_page:
                self.refresh_outages()


    def filter_args(self):
        return (self.settings.interfaces if self.all_events.isChecked() else self.settings.interface,
                self.boot if self.scope.currentIndex() == 0 else None,
                [None, 'critical', 'warning', 'info'][self.severity.currentIndex()],
                [None, 'kernel', 'sysfs', 'monitor', 'ethtool', 'lldp', 'vpn', 'wifi'][self.source.currentIndex()], self.search.text().strip())

    def _history_search(self, text):
        if text and self.search.hasFocus():
            if self.history_pending:
                self.history_pending[1].set()
            self.history_delay.start()
        else:
            self.invalidate_history()

    def invalidate_history(self, *_):
        self.history_delay.stop()
        self.event_revision = -1
        if self.isVisible():
            self.refresh_table()

    def _event_key(self):
        today = time.localtime()[:3] if self.trace.enabled and self.scope.currentIndex() == 0 else None
        return (self.filter_args(), self.settings.exclude_firewall, self.settings.journal_exclusions,
                self.trace.enabled, today)

    def refresh_table(self):
        self.history_delay.stop()
        key = self._event_key()
        revision = self.store.revision
        if self.history_pending:
            pending_key, cancel = self.history_pending
            if pending_key == key and not cancel.is_set():
                return
            cancel.set()
            # One worker at a time. Discard superseded searches, then run
            # just the latest one. Clearing the field always takes effect now.
            self.history_again = bool(key[0][-1])
            if self.history_again:
                return
        if not key[0][-1]:
            self._show_history(self.store.query(*key[0], settings=self.settings), key, revision)
            return
        if self.event_key and self.event_key[0][0] != key[0][0]:
            self._show_history([], key, -1)
        self.history_count.setText('Searching… Previous results stay visible until the search finishes.'
                                   if self.displayed_rows else 'Searching…')
        cancel = StopEvent()
        self.history_pending = (key, cancel)
        self.history_again = False
        path, settings = self.store.path, self.settings

        def ready(rows, error):
            self.history_pending = None
            if self.history_again and not self.history_delay.isActive() and self.isVisible():
                self.refresh_table()
            elif not cancel.is_set() and key == self._event_key():
                if error:
                    self._show_history([], key, revision)
                    self.history_count.setText('Could not read event history. Press Enter to try again.')
                else:
                    self._show_history(rows, key, revision)

        self.history_job.submit(lambda: search_events(path, key[0], settings, cancel.is_set), ready)

    def _show_history(self, rows, key, revision):
        selected = self.table.selectionModel().selectedRows()
        old_id = self.displayed_rows[selected[0].row()]['id'] if selected else None
        self.event_key = key
        self.displayed_rows = rows
        self.event_revision = revision
        self.event_model.replace(self.displayed_rows, self.colors, self.trace.enabled,
                                 self.all_events.isChecked(), self.event_key[-1])
        if old_id is not None:
            for i, row in enumerate(self.displayed_rows):
                if row['id'] == old_id:
                    self.table.selectRow(i)
                    break
        self.show_selected()
        self.history_count.setText(f'{len(self.displayed_rows)} shown · newest 500 matching · export includes all matching records')

    def show_selected(self):
        selected = self.table.selectionModel().selectedRows()
        inline = self.trace.event_details(self.displayed_rows[selected[0].row()] if selected else None)
        self.detail.setVisible(bool(selected) and not inline)
        if selected:
            row = self.displayed_rows[selected[0].row()]
            self.detail.setPlainText(f'{local_time(row["timestamp"])} · {row["adapter"]} · {row["source"]} · boot {row["boot"]}\n{event_message(row, details=True)}')
        else:
            self.detail.clear()

    def export_history(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export event history',
            str(Path.home() / f'linkwatch-{self.settings.interface}-{time.strftime("%Y%m%d")}.csv'), 'CSV files (*.csv)')
        if path:
            try:
                count = export_csv(Path(path), self.store.export_rows(*self.filter_args(), settings=self.settings))
                QMessageBox.information(self, APP, f'Exported {count:,} records to:\n{path}')
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, APP, f'Export failed: {exc}')

    def open_data(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(state_dir()))):
            QMessageBox.information(self, APP, f'Data directory: {state_dir()}')

    def _firewall_draft(self, draft):
        if self.settings.firewall_enabled:
            choices = self.activity.rule_choices()
            self.tabs.setCurrentWidget(self.firewall_page)
            self.firewall_page.show_draft(draft, choices)

    def _notice_clicked(self):
        self.show_window()
        if time.monotonic() <= self._threat_until and self.firewall_page.watch.history:
            if self.settings.firewall_enabled:
                self.tabs.setCurrentWidget(self.firewall_page)
                self.firewall_page.show_alerts()
            else:
                self.tabs.setCurrentWidget(self.activity)
                self.activity.views.button(0).click()
        self._threat_until = 0.

    def _threat_notice(self):
        if self.settings.notifications and self.tray.isVisible():
            self._threat_until = time.monotonic() + 15
            where = 'Firewall → Alerts' if self.settings.firewall_enabled else 'Network activity'
            self.tray.showMessage(f'{APP} · List match', f'Review the observation under {where}.',
                                  QSystemTrayIcon.MessageIcon.Warning, 6000)

    def _configure_firewall(self):
        page = self.firewall_page
        page.configure(self.settings)
        index = self.tabs.indexOf(page)
        if self.settings.firewall_enabled and index < 0:
            self.tabs.addTab(page, 'Firewall')
        elif not self.settings.firewall_enabled and index >= 0:
            if self.tabs.currentIndex() == index:
                self.tabs.setCurrentWidget(self.general)
            self.tabs.removeTab(index)
        self.fit_active_tab()
        self.sync_activity()

    def open_preferences(self, *, monitoring=False, adapters=False, about=False, firewall=False,
                         lists=False, updates=False):
        if self.allow_close:
            return
        dialog = self.preferences_dialog
        if dialog is not None:
            modal = QApplication.activeModalWidget()
            if modal is not None and modal is not dialog:
                modal.raise_()
                modal.activateWindow()
                return
            if updates:
                dialog.show_updates()
            if dialog.isMinimized():
                dialog.setWindowState(dialog.windowState() & ~Qt.WindowState.WindowMinimized)
            dialog.raise_()
            dialog.activateWindow()
            return
        if self.preferences_open:
            return
        self.preferences_open = True
        # A tray update request must keep a hidden dashboard in the tray.
        if not updates:
            self.show_window()
            self.inventory_at = 0.0
            self.check_inventory()
            self.update_review()
        dialog = SettingsDialog(self.settings, self, dict(self.adapters), lambda: self.current,
                                updates=self.updates)
        self.preferences_dialog = dialog
        if updates:
            dialog.show_updates()
        elif monitoring:
            dialog.sections.setCurrentRow(dialog.monitoring_index)
        elif adapters:
            dialog.sections.setCurrentRow(dialog.adapter_index)
        elif about:
            dialog.sections.setCurrentRow(dialog.sections.count()-1)
        elif firewall:
            dialog.sections.setCurrentRow(dialog.firewall_index)
        elif lists:
            dialog.sections.setCurrentRow(dialog.lists_index)
        dialog.theme_preview.connect(lambda theme, accent: self.apply_theme(
            theme, accent, dialog.ui_style.currentText()))
        dialog.display_preview.connect(self.preview_display)
        # A launcher callback may open Preferences. Keep the main event loop
        # available for download progress and further messages from the parent.
        dialog.finished.connect(self._preferences_finished)
        dialog.setModal(True)
        dialog.show()

    def _preferences_finished(self, result):
        dialog = self.preferences_dialog
        self.preferences_dialog = None
        try:
            if result == QDialog.DialogCode.Accepted and not self.allow_close:
                if dialog.only_update_edits():
                    # Updating the schedule must not acknowledge adapter changes
                    # or restart a sampler just because a device disappeared.
                    new = replace(self.settings, **self.updates.local_choices())
                    try:
                        save_preferences(self.settings, new, None)
                    except (OSError, ValueError) as exc:
                        QMessageBox.warning(self, APP, f'Could not save preferences: {exc}')
                    else:
                        self.settings = new
                        self.updates.save_shared()
                else:
                    self._save_editor_settings(dialog.settings(), dialog.login_change(), dialog.clear_requested)
        finally:
            self.updates.detach()
            dialog.deleteLater()
            self.preferences_open = False
            # Cancel, window close and failed writes all roll back the preview.
            if (self.ui_style != self.settings.ui_style or
                    self.colors != appearance(self.settings.theme, self.settings.theme_accent, self.settings.ui_style)):
                self.apply_theme()
            self.restore_display()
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
        self.updates.save_shared()
        self.activity.configure(new, clear_usage)
        if not new.auto_select or new.interface in self.adapters:
            self.waiting_for_adapter = False
        if new != self.settings:
            old = self.settings
            self.settings = new
            if self.wifi_window and new.wifi_signal != old.wifi_signal:
                units = self.wifi_window.units
                units.setCurrentIndex(units.findData(new.wifi_signal))
            if self.wifi_window and new.wifi_distance != old.wifi_distance:
                self.wifi_window.set_distance(new.wifi_distance)
            self._configure_firewall()
            if new.tunnel_modes != old.tunnel_modes:
                self.network_generation += 1
                self.network_next = 0.
                for name in new.interfaces:
                    identity = adapter_identity(new, name, self.adapters)
                    if new.tunnel_modes.get(identity) != old.tunnel_modes.get(identity):
                        self.tunnels.pop(name, None)
                        self.timeline.keep(set(new.interfaces) - {name})
                self._update_routes()
            self.restore_display()
            self._set_adapter_title()
            monitor_fields = ('interface', 'adapter_id', 'monitored', 'interval', 'expected_speed', 'auto_speed',
                              'log_drops', 'exclude_firewall', 'journal_exclusions', 'hardware_interval')
            if any(getattr(new, field) != getattr(old, field) for field in monitor_fields):
                self.journal.stop()
                self._journal_warned = False
                self.start_monitor(preserve=old.interval == new.interval)
            if (self.ui_style != new.ui_style or self.colors != appearance(new.theme, new.theme_accent, new.ui_style)
                    or old.firewall_enabled != new.firewall_enabled):
                self.apply_theme()
            else:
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
        if self.trace.compact:
            self.trace.set_compact(False)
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
        if hasattr(self, 'banner'):
            self.banner.fit_window_height(event.size().height())
        if hasattr(self, 'trace'):
            self.trace.fit()

    def sync_activity(self):
        if hasattr(self, 'activity'):
            visible = self.isVisible() and not self.isMinimized() and not self.trace.compact
            self.activity.set_active(self.tabs.currentWidget() is self.activity and visible)
            self.firewall_page.set_active(self.tabs.currentWidget() is self.firewall_page and visible,
                                          navigating=visible)
            if hasattr(self, 'general') and self.tabs.currentWidget() is self.general:
                if visible:
                    self.network_next = 0.
                else:
                    self.general.show_link(self.settings.interface)

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_activity()

    def hideEvent(self, event):
        super().hideEvent(event)
        if hasattr(self, 'activity'):
            if self.wifi_window:
                self.wifi_window.hide()
            self.activity.set_active(False)
            self.firewall_page.set_active(False)
            self.general.show_link(self.settings.interface)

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
        if self.history_pending:
            self.history_pending[1].set()
        self.history_job.stop()
        self.history_job.done = None
        self.uptime_job.stop()
        self.uptime_job.done = None
        self.uptime_stop.set()
        self.history_delay.stop()
        if self.link_dialog:
            self.link_dialog.close()
        if self.wifi_window:
            self.wifi_window.close()
        self.firewall_page.shutdown()
        self.activity.shutdown()
        if self.preferences_dialog is not None:
            self.preferences_dialog.hide()
        self.updates.disconnect_parent()
        self.timer.stop()
        self.refresh_timer.stop()
        for watch in self.watches.values():
            watch.close()
        self.pulse_timer.stop()
        self.wifi_pool.shutdown(wait=False, cancel_futures=True)
        self.neighbor_pool.shutdown(wait=False, cancel_futures=True)
        self.journal.stop()
        self.tray.hide()
        self.hw_pool.shutdown(wait=False, cancel_futures=True)
        self.network_pool.shutdown(wait=False, cancel_futures=True)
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
    app.setDesktopFileName(desktop_id())
    app.setWindowIcon(QIcon(str(Path(__file__).with_name('icon.svg'))))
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
