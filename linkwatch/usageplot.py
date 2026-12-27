"""A compact, inspectable byte history. Paint only the selected ledger series."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from .appearance import appearance
from .tracewidgets import mono, tint
from .usage import DAY, midnight


def byte_size(value):
    if value < 1024:
        return f'{value:,} B'
    for i, name in enumerate(('KiB', 'MiB', 'GiB', 'TiB', 'PiB', 'EiB'), 1):
        if value < 1024 ** (i+1) or i == 6:
            return f'{value / 1024**i:,.2f} {name}'


def coverage(item, period):
    if not item:
        return 'No observations'
    seconds = int(item.seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    text = (f'{hours} h {minutes} min' if hours else
            f'{minutes} min {seconds} s' if minutes else f'{seconds} s' if seconds else '<1 s')
    if item.estimated:
        text += ' · split'
    return text + (' · partial' if item.partial or item.seconds < period else '')


class UsagePlot(QWidget):
    """Stack receive and send on a common byte scale, with gaps for missing samples."""
    day_requested = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName('usagePlot')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(58)
        self.colors = appearance('Dark', 'Pink')
        self.query = self.history = self.index = None
        self.source = self.message = ''
        self.has_points = False
        self.hourly = False
        self.plot = QRect()

    def set_series(self, query=None, history=None, name='', message=''):
        if query != self.query:
            self.index = None
        self.query, self.history, self.source = query, history, name
        self.has_points = bool(history and any(history.buckets))
        self.hourly = bool(query and query.end == query.start + DAY)
        if not self.has_points:
            self.index = None
        if message:
            self.message = message
        elif not history or not history.total:
            self.message = 'No observations in this period.'
        elif not self.has_points:
            self.message = 'Daily total only. No hourly data was recorded for this day.'
        elif self.hourly and history.incomplete:
            self.message = 'Some earlier bytes have no hourly breakdown.'
        else:
            self.message = ''
        self._describe()
        self.update()

    def fit(self, available):
        height = min(220, max(102, round(available * .32))) if self.has_points else 58
        if self.height() != height:
            self.setFixedHeight(height)

    def _label(self, index):
        if self.hourly:
            return f'{index:02d}:00'
        day = self.query.start + DAY * index
        return day.strftime('%a %d %b' if len(self.history.buckets) <= 7 else '%d %b')

    def _point(self):
        if self.index is None:
            return self.history.total if self.history else None
        return self.history.buckets[self.index]

    def _observed(self, item):
        if self.index is None:
            period = midnight(self.query.end) - midnight(self.query.start)
        elif self.hourly:
            period = 3600
        else:
            day = self.query.start + self.index * DAY
            period = midnight(day + DAY) - midnight(day)
        return 'Observed ' + coverage(item, period)

    def _describe(self):
        name = self.source
        item = self._point()
        detail = self.message
        if self.index is not None:
            name += ' · ' + self._label(self.index)
            if not item:
                detail = 'No observations'
        if item:
            summary = (f'{item.rx:,} received · {item.tx:,} sent · {item.rx+item.tx:,} combined bytes'
                       f'\n{self._observed(item)}')
            detail = summary + (' · ' + detail if detail else '')
        if self.has_points:
            detail += '\nA dot marks a gap. A line at zero means the measured total was 0 B.'
            detail += '\nUse the arrow keys to inspect ' + ('hours.' if self.hourly else 'days. Click or press Enter for hours.')
        self.setAccessibleName(name or 'Usage history')
        self.setAccessibleDescription(detail)
        self.setToolTip('<b>' + escape(name) + '</b><br>' + escape(detail).replace('\n', '<br>') if name else '')

    def _inspect(self, index):
        if index != self.index:
            self.index = index
            self._describe()
            self.update()

    def _hit(self, point):
        if self.has_points and self.plot.contains(point):
            return (point.x() - self.plot.left()) * len(self.history.buckets) // self.plot.width()
        return None

    def mouseMoveEvent(self, event):
        self._inspect(self._hit(event.position().toPoint()))

    def leaveEvent(self, event):
        self._inspect(None)
        super().leaveEvent(event)

    def focusOutEvent(self, event):
        self._inspect(None)
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        index = self._hit(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and index is not None:
            self._inspect(index)
            if not self.hourly:
                self.day_requested.emit(self.query.start + index * DAY)
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if self.has_points:
            last = len(self.history.buckets) - 1
            i = self.index
            positions = {Qt.Key.Key_Home: 0, Qt.Key.Key_End: last,
                         Qt.Key.Key_Left: last if i is None else max(0, i-1),
                         Qt.Key.Key_Right: 0 if i is None else min(last, i+1),
                         Qt.Key.Key_Escape: None}
            if key in positions:
                self._inspect(positions[key])
                return
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return) and i is not None and not self.hourly:
                self.day_requested.emit(self.query.start + i * DAY)
                return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self._draw(p)
        finally:
            p.end()

    def _draw(self, p):
        c = self.colors
        rx, tx = c.rx or c.accent, c.tx
        p.fillRect(self.rect(), QColor(c.accent if self.hasFocus() else c.ink or c.border))
        edge = 3 if c.ink else 1
        p.fillRect(self.rect().adjusted(edge, edge, -edge, -edge), QColor(c.bg))
        right = self.width() - 13
        item = self._point()
        p.setFont(mono(12))
        if item:
            labels = self.width() >= 700
            sent = '↑ Sent ' if labels else '↑ '
            received = '↓ Received ' if labels else '↓ '
            for value, ink in ((f'Total {byte_size(item.rx+item.tx)}', c.fg),
                               (sent + byte_size(item.tx), tx), (received + byte_size(item.rx), rx)):
                width = p.fontMetrics().horizontalAdvance(value)
                if right - width < 125:
                    break
                right -= width
                p.setPen(QColor(ink))
                p.drawText(right, 21, value)
                right -= 18
        elif self.index is not None:
            right -= p.fontMetrics().horizontalAdvance('No observations')
            p.setPen(QColor(c.muted))
            p.drawText(right, 21, 'No observations')
            right -= 12
        title = QFont(self.font())
        title.setPixelSize(13)
        title.setWeight(QFont.Weight.DemiBold)
        p.setFont(title)
        p.setPen(QColor(c.fg))
        name = self.source
        detail = ''
        if self.index is not None:
            name += ' · ' + self._label(self.index)
            if item:
                detail = ' · ' + self._observed(item)
        elif self.has_points:
            name += ' · ' + ('Hourly' if self.hourly else 'Daily')
            count = sum(point is not None for point in self.history.buckets)
            unit = 'hour' if self.hourly else 'day'
            detail = f' · {count} {unit}{"s" if count != 1 else ""} observed'
        if p.fontMetrics().horizontalAdvance(name + detail) <= right-12:
            name += detail
        p.drawText(12, 21, p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, max(0, right-12)))
        p.setFont(mono(11))
        top = 33
        if self.message:
            p.setPen(QColor(c.muted if not self.has_points else c.warn))
            p.drawText(12, 42, p.fontMetrics().elidedText(self.message, Qt.TextElideMode.ElideRight,
                                                         max(0, self.width()-24)))
            top += 17
        if not self.has_points:
            return
        data = self.history.buckets
        peak = max(entry.rx + entry.tx for entry in data if entry)
        fm = p.fontMetrics()
        left = max(63, fm.horizontalAdvance(byte_size(peak))+17)
        floor = self.height()-25
        self.plot = QRect(left, top, max(1, self.width()-left-17), max(1, self.height()-top-5))
        height = max(1, floor-top)
        step = self.plot.width() / len(data)
        width = min(62, max(1, int(step*.65)))
        p.setPen(QColor(c.muted))
        for ratio in ((0., .5, 1.) if height >= 60 and peak >= 2 else (0., 1.)):
            y = floor - round(height * ratio)
            p.fillRect(left, y, self.plot.width(), 1, QColor(c.border))
            if not ratio or peak:
                label = byte_size(round(peak * ratio))
                p.drawText(left-8-fm.horizontalAdvance(label), y+4, label)
        skip = max(4 if self.hourly else 1, int((fm.horizontalAdvance(self._label(0))+12)/step) + 1)
        last_x = 0
        for i, entry in enumerate(data):
            center = left + round(step*(i+.5))
            x = center - width//2
            if i == self.index:
                p.fillRect(left+round(step*i), top, max(1, round(step)), height,
                           QColor(tint(c.bg, rx, .17)))
            if entry is None:
                p.fillRect(center-1, floor-4, 3, 3, QColor(tint(c.bg, c.muted, .65)))
            elif entry.rx+entry.tx == 0:
                p.fillRect(x, floor-2, width, 2, QColor(c.muted))
            else:
                total = max(1, round((entry.rx+entry.tx)*height / peak))
                received = round(total * entry.rx / (entry.rx + entry.tx))
                p.fillRect(x, floor-received, width, received, QColor(rx))
                p.fillRect(x, floor-total, width, total-received, QColor(tx))
            if i % skip == 0 or i == len(data)-1:
                label = self._label(i)
                tw = fm.horizontalAdvance(label)
                start = min(self.width()-tw-9, center-tw//2)
                if start >= last_x + 8:
                    p.setPen(QColor(c.fg if self.index == i else c.muted))
                    p.drawText(start, floor+16, label)
                    last_x = start+tw
