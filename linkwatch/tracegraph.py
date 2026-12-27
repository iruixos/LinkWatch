"""Trace's time-based traffic plot. A frozen chart never stops sampling."""
from __future__ import annotations

from dataclasses import dataclass
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QHBoxLayout, QMessageBox, QSizePolicy,
                               QToolTip, QVBoxLayout, QWidget)

from .appearance import AXI_CONTROL, AXI_RULE, appearance
from .traceaxi import TraceChoice, TracePanel, TraceTabBar
from .core import duration
from .traffic import HELPER_SETUP_STATUSES
from .trafficgraph import _helper_instructions, _readout, format_rate
from .tracewidgets import icon, mono, text, tint, tool

SCOPES = ('All traffic', 'Local', 'Internet')


def clock(stamp):
    return time.strftime('%H:%M:%S', time.localtime(stamp))


@dataclass(frozen=True)
class Frame:
    """Immutable references to one watch's bounded, timestamped samples."""
    times: tuple = ()
    samples: tuple = ()
    losses: tuple = ()
    status: str = ''
    interval: int = 2
    end: float = 0.

    @classmethod
    def read(cls, watch, interval, outages):
        samples = tuple(watch.history)
        times = tuple(watch.sample_times)
        # Keep samples from the current clock sequence. A wall-clock reset
        # would otherwise paint old readings over newer ones at the same x.
        for i in range(len(times)-1, 0, -1):
            if times[i] <= times[i-1]:
                times, samples = times[i:], samples[i:]
                break
        end = times[-1] if times else watch.current.wall
        losses = tuple(o for o in outages if end-90*interval <= o.start <= end)
        return cls(times, samples, losses, watch.graph_status, interval, end)


def scale_for(rx, tx):
    """Nice tick values on one scale, with headroom in either direction."""
    peak = max(rx, tx)
    if not peak:
        return 1, 1, 1, 'Mb/s'
    factor, unit = ((1e6, 'b/s') if 0 < peak < .001 else
                    (1e3, 'kb/s') if 0 < peak < 1 else (1, 'Mb/s'))
    peak = peak * factor * 1.05
    magnitude = 10 ** math.floor(math.log10(peak/3))
    step = next(n*magnitude for n in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) if n*magnitude >= peak/3)
    return (max(step, math.ceil(rx*factor/step)*step), max(step, math.ceil(tx*factor/step)*step),
            factor, unit)


def _axis(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.')


class TracePlot(QWidget):
    outage_requested = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName('tracePlot')
        self.setAccessibleName('Traffic history. Receive above zero, send below zero.')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(96)
        self.colors = appearance('Dark', 'Pink')
        self.frame = Frame()
        self.count = 90
        self.groups = (0,)
        self.paused = False
        self.cursor_x = None
        self.markers = []
        self.area = QRectF()
        self.times = []

    def series(self):
        c = self.colors
        return c.rx or c.accent, c.tx, c.traffic_total or c.muted

    def _marker(self, x):
        return next((o for left, right, o in self.markers if left-4 <= x <= right+4), None)

    def _nearest(self, x):
        return min(self.times, key=lambda pair: abs(pair[0] - x)) if self.times else None

    def describe(self, x):
        loss = self._marker(x)
        if loss:
            detail = duration(loss.seconds) if loss.end is not None else 'No paired recovery'
            return f'{clock(loss.start)}   Link lost · {detail}\nOpen Outages & stability'
        near = self._nearest(x)
        if not near or abs(near[0]-x) > self.area.width() / self.count * .85:
            return 'No sample'
        i = near[1]
        sample = self.frame.samples[i]
        return '\n'.join([clock(self.frame.times[i])] + [
            f'{SCOPES[g]}   {_readout(sample[g])}' if sample[g] else f'{SCOPES[g]}   No reading'
            for g in self.groups])

    def _inspect(self, x):
        self.cursor_x = x if self.area.left() <= x <= self.area.right() else None
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._marker(x) else Qt.CursorShape.CrossCursor)
        if self.cursor_x is not None:
            point = self.mapToGlobal(QPointF(x, self.area.top()+8).toPoint())
            detail = self.describe(x)
            self.setAccessibleDescription(detail)
            QToolTip.showText(point, detail, self)
        else:
            QToolTip.hideText()
        self.update()

    def mouseMoveEvent(self, event):
        self._inspect(event.position().x())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            loss = self._marker(event.position().x())
            if loss:
                self.outage_requested.emit(loss)
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End) and self.times:
            x = self.cursor_x if self.cursor_x is not None else self.area.right()
            pos = self.times.index(self._nearest(x))
            index = {Qt.Key.Key_Left: pos-1, Qt.Key.Key_Right: pos+1, Qt.Key.Key_Home: 0,
                     Qt.Key.Key_End: len(self.times)-1}[key]
            self._inspect(self.times[max(0, min(len(self.times)-1, index))][0])
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.cursor_x is not None:
            loss = self._marker(self.cursor_x)
            if loss:
                self.outage_requested.emit(loss)
        elif key == Qt.Key.Key_Escape:
            self._inspect(-1)
        else:
            super().keyPressEvent(event)

    def leaveEvent(self, event):
        if self.cursor_x is not None:
            self._inspect(-1)
        super().leaveEvent(event)

    def focusOutEvent(self, event):
        if self.cursor_x is not None:
            self._inspect(-1)
        super().focusOutEvent(event)

    def paintEvent(self, _):
        c, frame = self.colors, self.frame
        outlined = bool(c.ink)
        painter = QPainter(self)
        axis = mono(11)
        if outlined:
            axis.setBold(True)
        painter.setFont(axis)
        span = self.count * frame.interval
        since = frame.end - span
        indices = [i for i, stamp in enumerate(frame.times) if since < stamp <= frame.end]
        pairs = [frame.samples[i][g] for i in indices for g in self.groups if frame.samples[i][g] is not None]
        rx, tx = (max((pair[j] for pair in pairs), default=0) for j in (0, 1))
        upper, lower, factor, unit = scale_for(rx, tx)
        fm = painter.fontMetrics()
        left = max(38, max(fm.horizontalAdvance(_axis(v)) for v in (upper, lower, upper/2, lower/2)) + 12)
        rect = QRectF(left, 10, max(1, self.width()-left-10), max(1, self.height()-36))
        self.area = rect
        step = rect.width() / self.count
        yscale = rect.height() / (upper+lower)
        zero = rect.top()+upper*yscale

        def x_at(stamp):
            return rect.right() - rect.width() * (frame.end-stamp) / span

        self.times = [(x_at(frame.times[i]) - step*.5, i) for i in indices]
        grid = QColor(tint(c.bg, c.border, .47 if outlined else .78))
        faint = QColor(c.control if outlined else c.muted)
        grid_pen = QPen(grid, AXI_RULE if outlined else 1)
        baseline = QPen(QColor(c.border), AXI_RULE) if outlined else QPen(faint)
        if outlined:
            # The chart is inset in a raised panel, with an opaque neutral
            # band underneath each recorded outage. Leave live samples visible.
            painter.fillRect(rect.adjusted(-AXI_CONTROL, -AXI_CONTROL, AXI_CONTROL, AXI_CONTROL), QColor(c.ink))
            painter.fillRect(rect, QColor(c.bg))
            for loss in frame.losses:
                if loss.start >= since:
                    x = x_at(loss.start)
                    end = min(rect.right(), max(x+5, x_at(loss.end or loss.start)))
                    painter.fillRect(QRectF(x, rect.top(), end-x, rect.height()), QColor(c.card))
        column_count = 6 if rect.width() > 640 else 4 if rect.width() > 360 else 2
        for j in range(column_count+1):
            x = rect.left()+rect.width()*j/column_count
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            stamp = since + span*j/column_count
            shown = 'Now' if j == column_count and not self.paused else clock(stamp)
            w = fm.horizontalAdvance(shown)
            painter.setPen(faint)
            painter.drawText(QPointF(max(left, min(x-w/2, rect.right()-w)), self.height()-5), shown)
        ticks = [upper, 0, -lower]
        if zero-rect.top() >= 46:
            ticks.append(upper/2)
        if rect.bottom()-zero > 68:
            ticks.append(-lower/2)
        for v in ticks:
            y = zero-v*yscale
            printer = _axis(abs(v))
            painter.setPen(grid_pen if v else baseline)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(faint)
            painter.drawText(QPointF(rect.left()-9-fm.horizontalAdvance(printer), y+4), printer)
        painter.drawText(QPointF(0, self.height()-5), unit)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.save()
        painter.setClipRect(rect)
        inks = self.series()
        for g in self.groups:
            for side in (0, 1):
                overlay = len(self.groups) > 1
                ink = QColor(inks[g if overlay else side])
                if not outlined:
                    ink.setAlphaF(.96 if side else .90)
                path = QPainterPath()
                last = None
                for x, i in self.times:
                    pair = frame.samples[i][g]
                    if pair is None:
                        last = None
                        continue
                    y = zero + (1 if side else -1) * pair[side] * factor * yscale
                    if overlay:
                        if last is None or not 0 < frame.times[i]-last <= frame.interval*1.6:
                            path.moveTo(x, y)
                            painter.setPen(QPen(ink, 2.2))
                            painter.drawPoint(QPointF(x, y))
                        else:
                            path.lineTo(x, y)
                        last = frame.times[i]
                    elif pair[side] > 0:
                        height = max(.7, abs(y-zero)-1.3)
                        width = max(1.1, step*.64)
                        bar = QRectF(x-width/2, zero+1 if side else zero-1-height, width, height)
                        if outlined:
                            # Outline columns only where an edge fits without
                            # swallowing a small reading or changing its length.
                            if width >= 6 and height >= 5:
                                painter.fillRect(bar.adjusted(-1, -1, 1, 1), QColor(c.ink))
                            painter.fillRect(bar, ink)
                        else:
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(ink)
                            painter.drawRoundedRect(bar, .75, .75)
                if overlay:
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(ink, (2 if g else 3) if outlined else (1.8 if g else 2.3),
                                       Qt.PenStyle.DashLine if side and not outlined else Qt.PenStyle.SolidLine))
                    painter.drawPath(path)
        painter.restore()
        self.markers = []
        label_until = 0.
        for loss in frame.losses:
            if loss.start < since:
                continue
            x = x_at(loss.start)
            # An unpaired loss is a point in time, not proof of ongoing downtime.
            end = min(rect.right(), max(x+5, x_at(loss.end or loss.start)))
            self.markers.append((x, end, loss))
            if outlined:
                painter.setPen(QPen(QColor(c.bad), AXI_RULE))
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                if label_until < x < rect.right()-84 and rect.height() > 100:
                    label = QRectF(x, rect.top(), 78, 19)
                    painter.fillRect(label, QColor(c.bad))
                    painter.setPen(QColor(c.ink))
                    painter.drawText(label, Qt.AlignmentFlag.AlignCenter, 'LINK LOST')
                    label_until = x + 83
                continue
            fill = QColor(c.bad)
            fill.setAlpha(34)
            painter.fillRect(QRectF(x, rect.top(), end-x, rect.height()), fill)
            painter.setPen(QPen(QColor(c.bad), 1.2, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c.bad))
            painter.drawPolygon(QPolygonF([QPointF(x-4, 8), QPointF(x+4, 8), QPointF(x, 15)]))
            if label_until < x < rect.right()-88 and rect.height() > 100:
                painter.setPen(QColor(c.bad))
                painter.drawText(QPointF(x+9, 18), 'LINK LOST')
                label_until = x+86
        if not pairs:
            message = frame.status if self.groups[0] and frame.status else 'Waiting for a complete traffic sample…'
            painter.setFont(self.font())
            flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
            hint = painter.boundingRect(rect.adjusted(10, 0, -10, 0), flags, message)
            painter.fillRect(hint.adjusted(-12, -6, 12, 6), QColor(c.bg))
            painter.setPen(QColor(c.muted))
            painter.drawText(rect.adjusted(10, 0, -10, 0), flags, message)
        if self.cursor_x is not None:
            painter.setPen(QPen(QColor(c.fg), AXI_RULE) if outlined else QPen(QColor(c.fg), 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(self.cursor_x, rect.top()), QPointF(self.cursor_x, rect.bottom()))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor(c.accent))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()


class TraceTraffic(TracePanel):
    """One chart shared by General, the pinned view and compact monitor."""
    def __init__(self):
        super().__init__()
        self.setObjectName('traceGraph')
        self.plot = TracePlot()
        self.overlay = False
        self.compact = False
        self.watch = None
        self.live = Frame()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 9, 14, 10)
        layout.setSpacing(6)
        self.header = QHBoxLayout()
        self.header.setSpacing(8)
        self.title = text('LIVE TRAFFIC', 'traceTag')
        self.header.addWidget(self.title)
        self.header.addSpacing(5)
        # Use QLabel's rich text renderer for the generated numbers only.
        self.rates = text()
        self.rates.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.rates.setTextFormat(Qt.TextFormat.RichText)
        self.rates.setMinimumHeight(30)
        self.header.addWidget(self.rates, 1)
        self.scopes = TraceTabBar()
        self.scopes.setObjectName('traceScope')
        self.scopes.setAccessibleName('Traffic scope')
        self.scopes.setDrawBase(False)
        self.scopes.setExpanding(False)
        for scope in SCOPES:
            self.scopes.addTab(scope)
        self.header.addWidget(self.scopes)
        self.legend = text('')
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setToolTip('Solid lines show receive rates. Dashed lines show send rates.')
        self.header.addWidget(self.legend)
        self.period = TraceChoice()
        self.period.setAccessibleName('Traffic time window')
        self._set_period(2)
        self.header.addWidget(self.period)
        self.setup = tool('info', 'Traffic helper setup', self.show_help)
        self.header.addWidget(self.setup)
        self.pause = tool('pause', 'Freeze chart', checkable=True)
        self.header.addWidget(self.pause)
        self.period.currentIndexChanged.connect(self._refresh)
        self.scopes.currentChanged.connect(self._refresh)
        self.pause.toggled.connect(self._refresh)
        layout.addLayout(self.header)
        layout.addWidget(self.plot, 1)
        self._refresh()

    def _set_period(self, interval):
        self.period.blockSignals(True)
        previous = self.period.currentIndex()
        self.period.clear()
        for count in (30, 60, 90):
            seconds = count * interval
            label = f'{seconds//60} min' if seconds % 60 == 0 else f'{seconds} s'
            self.period.addItem(label, count)
        self.period.setCurrentIndex(previous if previous >= 0 else 2)
        self.period.blockSignals(False)

    def set_appearance(self, colors):
        self.plot.colors = colors
        self.scopes.axi = colors if colors.ink else None
        self.scopes.update()
        self.legend.setToolTip('Receive above zero, send below. Each scope has its own line colour.'
                               if colors.ink else 'Solid lines show receive rates. Dashed lines show send rates.')
        if colors.ink:
            self.layout().setContentsMargins(10, 4, 10, 6)
            self.layout().setSpacing(3)
        else:
            self.layout().setContentsMargins(14, 9, 14, 10)
            self.layout().setSpacing(6)
        self._refresh()

    def set_mode(self, mode, compact=False):
        self.overlay = mode == 'overlay'
        self.compact = compact
        self.title.setVisible(not compact)
        self.period.setVisible(not compact)
        self.pause.setVisible(not compact)
        self.scopes.setVisible(not compact and not self.overlay)
        self.legend.setVisible(not compact and self.overlay)
        if compact:
            self.pause.setChecked(False)
        self._refresh()

    def present(self, watch, interval, outages):
        changed = watch is not self.watch
        if interval != self.live.interval:
            self._set_period(interval)
        self.live = Frame.read(watch, interval, outages)
        self.watch = watch
        if changed:
            self.pause.setChecked(False)
            self.plot.cursor_x = None
        if not self.pause.isChecked() and (changed or self.plot.frame != self.live):
            self._refresh()

    def _refresh(self, *_):
        plot = self.plot
        c = plot.colors
        paused = self.pause.isChecked()
        if not paused:
            plot.frame = self.live
        frame = plot.frame
        plot.paused = paused
        plot.count = 90 if self.compact else self.period.currentData()
        plot.groups = (0,) if self.compact else (0,1,2) if self.overlay else (self.scopes.currentIndex(),)
        self.title.setText('Ⅱ  PAUSED' if paused else '◆  LIVE TRAFFIC' if c.ink else '▪  LIVE TRAFFIC')
        self.title.setToolTip('Only this chart is frozen. All monitors are still running.' if paused
                              else 'Receive above zero, send below. Use the arrow keys to explore samples.')
        tip = 'Resume chart' if paused else 'Freeze chart · monitoring continues'
        self.pause.setToolTip(tip)
        self.pause.setAccessibleName(tip)
        self.pause.setIcon(icon('play' if paused else 'pause', (c.highlight_ink or c.accent) if paused else c.muted,
                                axi=bool(c.ink)))
        self.setup.setVisible(not self.compact and frame.status in HELPER_SETUP_STATUSES)
        self.setup.setToolTip(frame.status + ' Open helper setup.')
        self.setup.setIcon(icon('info', c.warn, axi=bool(c.ink)))
        key = '◆' if c.ink else '●'
        self.legend.setText('&nbsp;&nbsp; '.join(f'<span style="color:{ink}">{key} {name}</span>'
                                                   for name, ink in zip(('All', 'Local', 'Internet'), plot.series())))
        sample = frame.samples[-1] if frame.samples else (None, None, None)
        for i, scope in enumerate(SCOPES):
            self.scopes.setTabToolTip(i, f'{scope} · {_readout(sample[i])}' +
                                      (f'\n{frame.status}' if i and frame.status else ''))
        pair = sample[plot.groups[0]]
        self.rates.setAccessibleName(f'{SCOPES[plot.groups[0]]} · {_readout(pair)}')
        self.rates.setToolTip(self.rates.accessibleName())
        plot.setAccessibleDescription(self.rates.accessibleName() + '. ' + frame.status)
        self._rates(pair)
        plot.update()

    def _rates(self, pair):
        c = self.plot.colors
        width = self.rates.width()
        show_names = width >= 404 or self.compact and width >= 362
        size = 19 if self.compact or width >= 430 else 16 if width >= 280 else 13
        emphasis = 'font-weight:800;' if c.ink else ''
        parts = []
        for i, (name, arrow, ink) in enumerate((('Receive', '↙', c.rx or c.accent), ('Send', '↗', c.tx))):
            value = pair[i] if pair else None
            rate = format_rate(value) if value is None or value < 1000 else f'{value/1000:,.2f} Gb/s'
            number, _, unit = rate.partition(' ')
            parts.append(f'<span style="font-size:{size}px; color:{ink}">{arrow}</span> '
                         f'<span style="font-size:12px; color:{c.muted}">{name if show_names else ""}</span> '
                         f'<span style="{emphasis}font-family:monospace; font-size:{size}px; color:{ink}">{number}</span>'
                         f'<span style="font-size:11px; color:{c.muted}"> {unit}</span>')
        self.rates.setText((' &nbsp; &nbsp; ' if width >= 280 else ' &nbsp; ').join(parts))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'pause'):
            self._refresh()

    def show_help(self):
        box = QMessageBox(self)
        box.setWindowTitle('LinkWatch · Local and Internet traffic')
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(self.plot.frame.status)
        box.setInformativeText(_helper_instructions())
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                    Qt.TextInteractionFlag.TextSelectableByKeyboard)
        box.exec()
