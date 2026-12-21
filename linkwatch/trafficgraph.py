"""A shared rolling traffic history with overlay and tabbed views."""
from __future__ import annotations

from collections import deque
import math
import os
from pathlib import Path
import shlex

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QTabBar, QToolButton, QVBoxLayout, QWidget

from .appearance import appearance
from .traffic import HELPER_SETUP_STATUSES


_GROUPS = ('All traffic', 'Local only', 'Internet only')
_LEGEND = ('All', 'Local', 'Internet')
_WAITING = 'Waiting for local and internet traffic counters…'


def _helper_instructions():
    source = Path(__file__).resolve().parent.parent
    installer = source / 'install-traffic-helper.sh'
    if installer.is_file():
        command = shlex.join(['sudo', str(installer)])
    elif os.environ.get('APPIMAGE'):
        image = shlex.quote(os.environ['APPIMAGE'])
        return ('In a terminal, choose a new directory for the helper. LinkWatch picks it up automatically.\n'
                f'{image} --appimage-extract-and-run --extract-traffic-helper ./LinkWatch-helper && '
                'sudo ./LinkWatch-helper/install-traffic-helper.sh')
    else:
        return ('From the extracted LinkWatch source directory, '
                'run sudo ./install-traffic-helper.sh in a terminal.')
    return ('Run in a terminal as your desktop user. LinkWatch picks up the helper automatically.\n'
            + command)


def format_rate(mbps):
    if mbps is None:
        return '—'
    if 0 < mbps < .001:
        return f'{mbps * 1_000_000:,.0f} b/s'
    if 0 < mbps < 1:
        return f'{mbps * 1000:,.1f} kb/s'
    return f'{mbps:,.1f} Mb/s'


def _readout(pair):
    if pair is None:
        return 'RX —   TX —'
    return f'RX {format_rate(pair[0])}   TX {format_rate(pair[1])}'


class _Plot(QWidget):
    def __init__(self, samples):
        super().__init__()
        self.samples = samples
        self.groups = (0, 1, 2)
        self.colors = appearance('Dark', 'Pink')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(54)
        self.setAccessibleName('Traffic over time')

    def series_color(self, group):
        return (self.colors.traffic_total or self.colors.muted, self.colors.rx or self.colors.accent, self.colors.tx)[group]

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPointSize(9)
        painter.setFont(font)
        metrics = painter.fontMetrics()

        values = (v for sample in self.samples for group in self.groups
                  if sample[group] is not None for v in sample[group])
        peak = max(values, default=0)
        step = 10 ** math.floor(math.log10(peak)) if peak > 0 else 1
        scale = next(n * step for n in (1, 2, 5, 10) if n * step >= peak)
        if scale >= 1:
            factor, unit = 1, 'Mb/s'
        elif scale >= .001:
            factor, unit = 1000, 'kb/s'
        else:
            factor, unit = 1_000_000, 'b/s'
        ticks = [(frac, f'{scale * frac * factor:g} {unit}') for frac in (0, .5, 1)]
        label_width = max(metrics.horizontalAdvance(label) for _, label in ticks)
        pad = metrics.height() / 2 + 1
        rect = QRectF(4, pad, max(1, self.width() - label_width - 16),
                      max(1, self.height() - 2 * pad))
        for fraction, label in ticks:
            y = rect.bottom() - fraction * rect.height()
            painter.setPen(QPen(QColor(self.colors.border), 2) if self.colors.ink else
                           QPen(QColor(self.colors.border), 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QColor(self.colors.muted))
            painter.drawText(QRectF(rect.right() + 6, y - pad, label_width + 2, 2 * pad),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

        dx = rect.width() / (self.samples.maxlen - 1)
        for group in self.groups:
            for direction in (0, 1):
                path = QPainterPath()
                points = []
                last = None
                for i, sample in enumerate(self.samples):
                    if sample[group] is None:
                        last = None
                        continue
                    x = rect.right() - (len(self.samples) - i - 1) * dx
                    y = rect.bottom() - sample[group][direction] / scale * rect.height()
                    point = QPointF(x, y)
                    if last is None:
                        path.moveTo(point)
                        points.append(point)
                    else:
                        path.lineTo(point)
                    last = point
                style = Qt.PenStyle.DashLine if direction else Qt.PenStyle.SolidLine
                overlay = len(self.groups) > 1
                direction_ink = self.colors.tx if direction else (self.colors.rx or self.colors.accent)
                color = QColor(self.series_color(group) if overlay else direction_ink)
                # A wider total remains visible when a component exactly matches it.
                width = 3.6 if group == 0 and overlay else 2.0
                if direction:
                    if overlay and not self.colors.ink:
                        color = color.darker(125) if self.colors.light else color.lighter(130)
                    width = max(1.4, width - .5)
                pen = QPen(color, width, style)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                painter.setPen(pen)
                painter.drawPath(path)
                # A single reading on either side of a gap must also be visible.
                painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for point in points:
                    painter.drawPoint(point)
        painter.end()


class TrafficGraph(QWidget):
    """Rates are (received, transmitted) pairs in Mb/s; None records a gap."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.samples = deque(maxlen=90)
        self.mode = 'overlay'
        self.status = _WAITING
        self.plot = _Plot(self.samples)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QHBoxLayout()
        title = QLabel('LIVE TRAFFIC')
        title.setProperty('role', 'section')
        header.addWidget(title)
        header.addStretch(1)
        self.readout = QLabel()
        self.readout.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.readout)
        layout.addLayout(header)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.tabs = QTabBar()
        self.tabs.setAccessibleName('Traffic scope')
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setStyleSheet('QTabBar::tab { padding: 3px 6px; }')
        for name in _GROUPS:
            self.tabs.addTab(name)
        controls.addWidget(self.tabs)
        self.keys = []
        for name in _LEGEND:
            key = QLabel('● ' + name)
            key.setProperty('role', 'muted')
            controls.addWidget(key)
            self.keys.append(key)
        controls.addStretch(1)
        self.directions = []
        for key_text, meaning in (('━ RX', 'Solid lines show received traffic.'),
                                  ('┄ TX', 'Dashed lines show transmitted traffic.')):
            key = QLabel(key_text)
            key.setProperty('role', 'muted')
            key.setAccessibleName(meaning)
            key.setToolTip(meaning)
            controls.addWidget(key)
            self.directions.append(key)
        layout.addLayout(controls)
        layout.addWidget(self.plot, 1)

        foot = QHBoxLayout()
        self.notice = QLabel()
        self.notice.setProperty('role', 'muted')
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        foot.addWidget(self.notice, 1)
        self.setup_button = QToolButton()
        self.setup_button.setText('Helper setup')
        self.setup_button.setCheckable(True)
        foot.addWidget(self.setup_button)
        now = QLabel('Now')
        now.setProperty('role', 'muted')
        foot.addWidget(now, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(foot)
        self.setup_help = QLabel()
        self.setup_help.setTextFormat(Qt.TextFormat.PlainText)
        self.setup_help.setWordWrap(True)
        self.setup_help.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                               | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setup_help.hide()
        layout.addWidget(self.setup_help)
        self.setup_button.toggled.connect(self._show_setup)

        self.tabs.currentChanged.connect(self._refresh)
        self.set_mode(self.mode)

    def _show_setup(self, expanded):
        if expanded:
            self.setup_help.setText(_helper_instructions())
        self.setup_help.setVisible(expanded)

    def set_mode(self, mode):
        if mode not in ('overlay', 'tabs'):
            raise ValueError(f'Unknown traffic view: {mode}')
        self.mode = mode
        self.tabs.setVisible(mode == 'tabs')
        for key in self.keys:
            key.setVisible(mode == 'overlay')
        self.set_appearance(self.plot.colors)
        self._refresh()

    def set_appearance(self, colors):
        self.plot.colors = colors
        for group, key in enumerate(self.keys):
            key.setStyleSheet(f'color: {self.plot.series_color(group)};')
        for key, color in zip(self.directions, (colors.rx or colors.accent, colors.tx)):
            key.setStyleSheet(f'color: {color if self.mode == "tabs" else colors.muted};')
        self.plot.update()

    def push(self, total, local=None, internet=None, status=''):
        self.samples.append((total, local, internet))
        self.status = status or (_WAITING if local is None or internet is None else '')
        self._refresh()

    def clear(self):
        self.samples.clear()
        self.status = _WAITING
        self._refresh()

    def set_status(self, text):
        self.status = text
        self._refresh()

    def _refresh(self):
        group = self.tabs.currentIndex() if self.mode == 'tabs' else 0
        sample = self.samples[-1] if self.samples else (None, None, None)
        self.plot.groups = (group,) if self.mode == 'tabs' else (0, 1, 2)
        values = _readout(sample[group])
        self.readout.setText(('All   ' if self.mode == 'overlay' else '') + values)
        self.readout.setAccessibleName(f'{_GROUPS[group]}. {values}')
        summary = []
        for i, key in enumerate(self.keys):
            line = f'{_GROUPS[i]} · {_readout(sample[i])}'
            key.setToolTip(line)
            key.setAccessibleName(line)
            self.tabs.setTabToolTip(i, line)
            summary.append(line)
        if self.status:
            summary.append(self.status)
        self.plot.setAccessibleDescription('. '.join(summary))
        self.plot.setToolTip('\n'.join(summary))
        self.notice.setText(self.status)
        needs_setup = self.status in HELPER_SETUP_STATUSES
        self.setup_button.setVisible(needs_setup)
        if not needs_setup:
            self.setup_button.setChecked(False)
        self.plot.update()
