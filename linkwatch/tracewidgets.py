"""Native iconography, compact controls and colours for the Trace interface."""
from __future__ import annotations

from functools import lru_cache
from html import escape

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import traceaxi
from .header_art import trace_skyline

# The 24-unit vector artwork from the LinkWatch Trace mockup. No desktop
# icon pack, web engine, icon font or external assets are required.
_SHAPES = {
    'lock': '<rect x="4" y="10" width="16" height="12" rx="2"/><path d="M7 10V7a5 5 0 0 1 10 0v3M12 14v4"/>',
    'unlock': '<rect x="4" y="10" width="16" height="12" rx="2"/><path d="M7 10V7a5 5 0 0 1 10 0M12 14v4"/>',
    'general': '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    'events': '<path d="M19 15V5a2 2 0 0 0-2-2H7a2 2 0 0 0-2 2v12a4 4 0 0 0 4 4h8a4 4 0 0 0 4-4v-2h-9v2a4 4 0 0 1-3 4M9 7h6M9 11h5"/>',
    'stability': '<path d="M2 12h4l3-9 5 18 3-9h5"/>',
    'hardware': '<rect x="5" y="5" width="14" height="14" rx="2.5"/><path d="M9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
    'activity': '<path d="M4 17V9m5 11V4m6 13V7m5 8v-4"/>',
    'adapters': '<rect x="8" y="3" width="8" height="6" rx="1.3"/><rect x="2" y="15" width="7" height="6" rx="1.3"/><rect x="15" y="15" width="7" height="6" rx="1.3"/><path d="M12 9v3m-7 3v-3h14v3"/>',
    'settings': '<path d="m9.4 3 .6-1h4l.8 2.5 2.4 1.4 2.5-.5 2 3.5-1.7 1.9v2.6l1.7 1.8-2 3.5-2.6-.5-2.4 1.4L14 22h-4l-.8-2.5-2.3-1.4-2.6.5-2-3.5L4 13.3v-2.6L2.3 8.8l2-3.5 2.6.5 2.3-1.4Z"/><circle cx="12" cy="12" r="3.6"/>',
    'ethernet': '<path d="M3 5h18v11h-4v3H7v-3H3zM7 5v4m3.3-4v4m3.4-4v4M17 5v4"/>',
    'router': '<rect x="2" y="11" width="20" height="9" rx="2"/><path d="M6 11 4 4m14 7 2-7M6 15.5h.1m4 0h.1m5 0h3"/>',
    'ip': '<path d="M3 5h5m5 0h8M3 12h10m5 0h3M3 19h2m5 0h11"/><circle cx="10" cy="5" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="7" cy="19" r="2"/>',
    'wifi': '<path d="M2 8.6c5.8-5.4 14.2-5.4 20 0M5.2 12c4-3.7 9.6-3.7 13.6 0M8.5 15.4a5.2 5.2 0 0 1 7 0"/><circle cx="12" cy="19" r="1" fill="currentColor"/>',
    'vpn': '<path d="m12 2 8 3v6c0 5.6-4.2 9-8 11-3.8-2-8-5.4-8-11V5z"/><path d="m8.5 11.7 2.4 2.5 4.7-5"/>',
    'tunnel': '<path d="m12 2 8 3v6c0 5.6-4.2 9-8 11-3.8-2-8-5.4-8-11V5zM9 12h6"/>',
    'right': '<path d="m9 5 7 7-7 7"/>',
    'left': '<path d="m15 5-7 7 7 7"/>',
    'down': '<path d="m5 9 7 7 7-7"/>',
    'up': '<path d="m5 15 7-7 7 7"/>',
    'expand': '<path d="M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5"/>',
    'more': '<path d="M5 12h.1M12 12h.1M19 12h.1" stroke-width="3.4"/>',
    'next': '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    'close': '<path d="m6 6 12 12M18 6 6 18"/>',
    'rx': '<path d="M18 6 6 18M6 7v11h11"/>',
    'tx': '<path d="M6 18 18 6M7 6h11v11"/>',
    'arrowDown': '<path d="M12 3v18m-7-7 7 7 7-7"/>',
    'arrowUp': '<path d="M12 21V3m-7 7 7-7 7 7"/>',
    'copy': '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5V3H5a2 2 0 0 0-2 2v10h2"/>',
    'refresh': '<path d="M20 9A8.3 8.3 0 0 0 5.5 6.7L3 10m.2-6v6H9M4 15a8.3 8.3 0 0 0 14.5 2.3L21 14m-.2 6v-6H15"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 6.5v6l4 2"/>',
    'pause': '<path d="M8 5v14m8-14v14" stroke-width="3.8"/>',
    'play': '<path d="m6 4 13 8-13 8z" fill="currentColor"/>',
    'alert': '<path d="M10.3 4.6 2.2 18A2 2 0 0 0 4 21h16a2 2 0 0 0 1.8-3L13.7 4.6a2 2 0 0 0-3.4 0Z"/><path d="M12 9v5m0 3h.01"/>',
    'info': '<circle cx="12" cy="12" r="9"/><path d="M12 16v-5m0-3h.01"/>',
    'good': '<circle cx="12" cy="12" r="9"/><path d="m8 12 2.6 2.6 5.6-5.6"/>',
    'bad': '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 3h.01"/>',
    'mini': '<rect x="2" y="4" width="20" height="16" rx="2"/><rect x="11" y="11" width="8" height="6" rx="1"/>',
    'export': '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
    'gear': '<path d="M4 7h3m4 0h9M4 17h9m4 0h3"/><circle cx="9" cy="7" r="2.4"/><circle cx="15" cy="17" r="2.4"/>',
    'eye': '<path d="M2 12q10-16 20 0-10 16-20 0Z"/><circle cx="12" cy="12" r="3"/>',
    'link': '<path d="m10 7 2-2a5 5 0 1 1 7 7l-3 3a5 5 0 0 1-7 0m5 2-2 2a5 5 0 1 1-7-7l3-3a5 5 0 0 1 7 0"/>',
    'lost': '<path d="m10 7 2-2a5 5 0 1 1 7 7l-2 2m-3 3-2 2a5 5 0 1 1-7-7l2-2M3 3l18 18"/>',
    'pin': '<path d="m15 3 6 6-4 1-4 5-1 4-7-7 4-1 5-4zM8 16l-5 5"/>',
    'keys': '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 9h.1M10 9h.1m4 0h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8"/>',
}


def tint(base, ink, weight=.13):
    a, b = QColor(base).getRgb(), QColor(ink).getRgb()
    return QColor(*(round(x + weight*(y-x)) for x, y in zip(a[:3], b[:3]))).name()


@lru_cache(maxsize=256)
def icon(name, ink, size=17, selected='', *, axi=False):
    result = QIcon()
    for color, mode in ((ink, QIcon.Mode.Normal), (selected, QIcon.Mode.Selected)):
        if not color:
            continue
        shape = traceaxi.SHAPES[name] if axi else _SHAPES[name]
        stroke = ('stroke-linecap="butt" stroke-linejoin="miter" stroke-width="3"' if axi else
                  'stroke-linecap="round" stroke-linejoin="round" stroke-width="1.75"')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color}" {stroke}>' + shape.replace('currentColor', color) + '</svg>')
        # Downsample from a 2x master, including on fractional-scale displays.
        pix = QPixmap(size*2, size*2)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        QSvgRenderer(svg.encode()).render(painter)
        painter.end()
        pix.setDevicePixelRatio(2)
        result.addPixmap(pix, mode)
        if selected:
            result.addPixmap(pix, QIcon.Mode.Normal, QIcon.State.On if color == selected else QIcon.State.Off)
    return result


@lru_cache(maxsize=32)
def mark(colors, lamp):
    """Port with a state lamp and the theme's brand gradient."""
    a, _, b = colors.brand
    art = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 36 36">
    <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>
    <rect x="1" y="1" width="33" height="33" rx="5" fill="url(#g)"/>
    <path d="M7.5 10H27.5V21H22V26H13V21H7.5ZM12 10V15M15.7 10V15M19.4 10V15M23 10V15"
        stroke="{colors.ink or colors.bg}" stroke-width="2.1" stroke-linejoin="round" fill="none"/>
    <circle cx="30.5" cy="30" r="4.6" fill="{lamp}" stroke="{colors.panel}" stroke-width="2.1"/></svg>"""
    if colors.ink:
        # Keep the network jack upright inside Axi's diamond.
        art = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">
        <path d="M20 2L38 20 20 38 2 20Z" fill="{a}" stroke="{colors.ink}" stroke-width="2.5"/>
        <path d="M12.5 15.5h15v8h-4v3h-7v-3h-4zM17.5 16v4m5-4v4"
              fill="none" stroke="{colors.on_selected}" stroke-width="2.5"/>
        <path d="M32 25l6 6-6 6-6-6z" fill="{lamp}" stroke="{colors.ink}" stroke-width="2.5"/></svg>"""
    pix = QPixmap(80, 80) if colors.ink else QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(art.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def mono(px=12):
    font = QFont('monospace')
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(px)
    return font


def text(value='', name='', *, stretch=False):
    item = ElidingLabel() if stretch else QLabel()
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(name)
    item.setText(value)
    return item


class AdapterTitle(QLabel):
    """Keep the full device name accessible while fitting a single header line."""
    skyline = ''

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
        if self.skyline:
            gap = self.fontMetrics().horizontalAdvance(self.text()) + 12
            trace_skyline(painter, bounds.adjusted(gap, 0, 0, 0), self.skyline)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(bounds, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, display)
        painter.end()


class ElidingLabel(QLabel):
    """Retain the full plain text for accessibility and selection in the inspector."""
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, value):
        if value != self.text():
            super().setText(value)
            self.setToolTip('<span>' + escape(value).replace('\n', '<br>') + '</span>')
            self.setAccessibleName(value)

    def paintEvent(self, _):
        r = self.contentsRect()
        shown = self.fontMetrics().elidedText(self.text().replace('\n', '  ·  '),
                                               Qt.TextElideMode.ElideRight, r.width())
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(r, self.alignment() | Qt.AlignmentFlag.AlignVCenter, shown)
        painter.end()


def tool(shape, description, callback=None, *, size=30, checkable=False):
    button = QPushButton()
    button.setObjectName('traceTool')
    button.setAccessibleName(description)
    button.setToolTip(description)
    button.setFixedSize(size, size)
    button.setIconSize(QSize(17, 17))
    button.setProperty('glyph', shape)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setCheckable(checkable)
    if callback:
        button.clicked.connect(callback)
    return button


def paint_tools(widget, colors):
    for button in widget.findChildren(QPushButton):
        glyph = button.property('glyph')
        if glyph:
            button.setIcon(icon(glyph, colors.muted, 17, colors.highlight_ink or colors.accent, axi=bool(colors.ink)))


def status_color(label, ink=''):
    style = f'color: {ink};' if ink else ''
    if label.styleSheet() != style:
        label.setStyleSheet(style)


def badge(label, value, ink, colors):
    if colors.ink:
        value = value.upper()
    key = ink + colors.panel + colors.ink
    if label.text() == value and label.property('ink') == key:
        return
    label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    label.setText(value)
    label.setProperty('ink', key)
    if colors.ink:
        label.setStyleSheet(traceaxi.chip(colors, ink))
    else:
        label.setStyleSheet(f'color: {ink}; background: {tint(colors.panel, ink, .09)}; '
                            'font-size: 12px; font-weight: 600; border-radius: 3px; padding: 3px 8px;')


def spark(painter, bounds, values, ink, *, axi=False):
    """Never connect a gap to its neighbours or draw it as zero traffic."""
    if bounds.width() < 14:
        return
    peak = max((v for v in values if v is not None), default=0)
    painter.save()
    painter.setClipRect(bounds.adjusted(0, -1, 0, 1))
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if not any(v is not None for v in values):
        painter.setPen(QPen(QColor(ink), 2 if axi else 1, Qt.PenStyle.SolidLine if axi else Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(bounds.left(), bounds.center().y()), QPointF(bounds.right(), bounds.center().y()))
    else:
        step = bounds.width() / max(1, len(values)-1)
        fill = QColor(ink)
        fill.setAlpha(25)
        painter.setPen(QPen(QColor(ink), 2.5 if axi else 1.45))
        path = None
        for i, v in enumerate([*values, None]):
            if v is not None:
                x = bounds.left() + step * i
                y = bounds.bottom() - bounds.height() * v / (peak or 1)
                if path is None:
                    path = QPainterPath(QPointF(x, y))
                    start = x
                else:
                    path.lineTo(x, y)
            elif path is not None:
                if path.elementCount() == 1:
                    painter.drawPoint(path.currentPosition())
                painter.drawPath(path)
                if not axi:
                    path.lineTo(path.currentPosition().x(), bounds.bottom())
                    path.lineTo(start, bounds.bottom())
                    painter.fillPath(path, fill)
                path = None
    painter.restore()


class Inspector(traceaxi.TracePanel):
    """A bounded, keyboard-accessible detail pane shared by the live lists."""
    def __init__(self, title, table):
        super().__init__()
        self.table = table
        self.setObjectName('traceCard')
        self.setFixedWidth(342)
        self.hide()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(13, 6, 13, 12)
        outer.setSpacing(8)
        header = QHBoxLayout()
        header.setSpacing(2)
        self.heading = text(title, 'traceTitle')
        header.addWidget(self.heading, 1)
        self.prev = tool('arrowUp', 'Previous row', lambda: self.move_row(-1), size=27)
        self.next = tool('arrowDown', 'Next row', lambda: self.move_row(1), size=27)
        self.close_button = tool('close', 'Close inspector', self.dismiss, size=27)
        for button in (self.prev, self.next, self.close_button):
            header.addWidget(button)
        outer.addLayout(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.box = QVBoxLayout(self.content)
        self.box.setContentsMargins(0, 2, 3, 2)
        self.box.setSpacing(10)
        scroll.setWidget(self.content)
        outer.addWidget(scroll, 1)
        self.title = text('', 'traceHeading', stretch=True)
        self.title.setFixedHeight(25)
        self.box.addWidget(self.title)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        self.box.addLayout(self.grid)
        self.fields = []
        self.note = text('', 'traceSub')
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.box.addWidget(self.note)
        self.box.addStretch()
        self.actions = QHBoxLayout()
        outer.addLayout(self.actions)
        # Some Qt styles replace the scroll bar when the inspector is polished.
        self.scroll_area = scroll

    def dismiss(self):
        self.table.clearSelection()
        self.table.setFocus()

    def move_row(self, delta):
        indexes = self.table.selectionModel().selectedRows()
        if indexes:
            row = indexes[0].row() + delta
            if 0 <= row < self.table.model().rowCount():
                self.table.selectRow(row)
                self.table.scrollTo(self.table.model().index(row, 0))

    def present(self, title, fields, note, *, changed=False, colors=None):
        self.title.setText(title)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        for i, (name, value) in enumerate(fields):
            if i == len(self.fields):
                caption = text('', 'traceSub')
                field = text('', 'traceData', stretch=True)
                field.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                field.setMinimumHeight(24)
                self.grid.addWidget(caption, i, 0)
                self.grid.addWidget(field, i, 1)
                self.fields.append((caption, field))
            caption, field = self.fields[i]
            caption.setText(name)
            field.setText(str(value))
            status_color(field, colors.state_ink(value) if colors and name == 'State' else '')
            field.setAccessibleName(f'{name} · {value}')
            caption.show()
            field.show()
        for caption, field in self.fields[len(fields):]:
            caption.hide()
            field.setText('')
            field.hide()
        indexes = self.table.selectionModel().selectedRows()
        row = indexes[0].row() if indexes else -1
        self.prev.setEnabled(row > 0)
        self.next.setEnabled(0 <= row < self.table.model().rowCount()-1)
        if changed:
            self.scroll_area.verticalScrollBar().setValue(0)
        self.show()

    def clear(self):
        self.hide()
        self.title.setText('')
        self.note.clear()
        for _, field in self.fields:
            field.setText('')
            field.setAccessibleName('')

def trace_style(p, squared=False):
    """Scope tighter spacing to the dashboard, leaving native dialogs unchanged."""
    if p.ink:
        return traceaxi.style(p)
    active = tint(p.panel, p.accent, .12)
    hover = tint(p.panel, p.fg, .055)
    rule = tint(p.panel, p.border, .61)
    corner = 0 if squared else 5
    control = p.control or p.border
    return f"""
    QFrame#traceHeader, QFrame#traceFooter {{
        background: {p.panel}; border: 0; border-bottom: 1px solid {p.border}; }}
    QFrame#traceFooter {{ border-bottom: 0; border-top: 1px solid {p.border}; }}
    QFrame#traceFooter QLabel, QFrame#traceFooter QPushButton {{ font-size: 11px; color: {p.muted}; }}
    QWidget#generalHost, QWidget#traceGeneral, QWidget#traceRail,
    QWidget#traceGap, QWidget#tracePin {{ background: transparent; border: none; }}
    QTabWidget#traceTabs::pane {{ border: 0; border-top: 1px solid {p.border};
        background: {p.bg}; padding: 10px 16px; }}
    QTabWidget#traceTabs::tab-bar {{ left: 10px; }}
    QTabBar#traceNav {{ background: {p.panel}; }}
    QTabBar#traceNav::tab {{ font-size: 13px; font-weight: 500; background: {p.panel};
        color: {p.muted}; border: 0; border-bottom: 2px solid transparent; padding: 10px 14px; }}
    QTabBar#traceNav[extended="true"]::tab {{ padding-left: 8px; padding-right: 8px; }}
    QTabBar#traceNav::tab:hover {{ color: {p.fg}; background: {hover}; }}
    QTabBar#traceNav::tab:selected {{ background: {active}; color: {p.accent};
        border-bottom: 2px solid {p.accent}; font-weight: 600; }}
    QFrame#traceCard, QFrame#panel, QFrame#activityPane, QFrame#traceGraph {{
        background: {p.panel}; border: 1px solid {p.border}; border-radius: {corner}px; }}
    QFrame#traceGraph {{ background: {p.bg}; }}
    QFrame#traceGraph QWidget {{ background: transparent; }}
    QFrame#traceCard QLabel, QFrame#traceGraph QLabel {{ background: transparent; }}
    QFrame#traceCard QScrollArea {{ border: 0; }}
    QFrame#traceRule {{ border: none; background: {rule}; }}
    QLabel#traceTitle {{ color: {p.fg}; font-size: 14px; font-weight: 600; }}
    QLabel#traceHeading {{ color: {p.fg}; font-size: 15px; font-weight: 600; }}
    QLabel#traceSub {{ color: {p.muted}; font-size: 12px; }}
    QLabel#traceData, QLabel#traceTime {{ font-family: monospace; font-size: 12px; color: {p.fg}; }}
    QLabel#traceTime {{ color: {p.muted}; }}
    QLabel#traceTag {{ color: {p.fg}; font-size: 12px; font-weight: 600; }}
    QLabel#traceMetric {{ color: {p.fg}; font-size: 16px; font-family: monospace; }}
    QWidget#body QPushButton, QWidget#body QLineEdit, QWidget#body QComboBox, QWidget#body QDateEdit {{
        font-size: 12px; background: {p.panel}; color: {p.fg}; border: 1px solid {control};
        padding: 5px 9px; border-radius: {min(4,corner)}px; }}
    QWidget#body QLineEdit, QWidget#body QComboBox, QWidget#body QDateEdit {{ background: {p.bg}; }}
    QWidget#body QLineEdit {{ placeholder-text-color: {p.muted}; }}
    QWidget#body QComboBox QAbstractItemView {{ background: {p.panel}; color: {p.fg}; }}
    QWidget#body QPushButton:checked {{ background: {active}; color: {p.accent}; border-color: {p.accent}; }}
    QWidget#body QPushButton:disabled {{ color: {p.muted}; border-color: {rule}; }}
    QWidget#body QPushButton:focus, QWidget#body QPushButton:hover, QWidget#body QLineEdit:focus,
    QWidget#body QDateEdit:focus, QWidget#body QDateEdit:hover,
    QWidget#body QComboBox:focus, QWidget#body QComboBox:hover {{ border-color: {p.accent}; }}
    QWidget#body QPushButton#traceTool, QWidget#body QPushButton#traceBrand, QWidget#body QPushButton#traceLink,
    QWidget#body QComboBox#traceFocus {{
        background: transparent; border: 1px solid transparent; padding: 0px 2px; }}
    QWidget#body QComboBox#traceFocus {{ font-family: monospace; font-size: 14px; padding: 4px 6px; }}
    QWidget#body QPushButton#traceBrand {{ font-size: 20px; font-weight: 700; color: {p.fg}; }}
    QWidget#body QPushButton#traceLink {{ color: {p.accent}; font-weight: 600; padding: 5px; }}
    QWidget#body QPushButton#traceTool:hover, QWidget#body QPushButton#traceBrand:hover,
    QWidget#body QPushButton#traceLink:hover, QWidget#body QComboBox#traceFocus:hover {{
        background: {hover}; }}
    QWidget#body QPushButton#traceTool:checked {{ background: {active}; }}
    QWidget#body QPushButton#traceTool:focus, QWidget#body QPushButton#traceBrand:focus,
    QWidget#body QComboBox#traceFocus:focus, QWidget#body QPushButton#traceLink:focus {{
        border-color: {p.accent}; }}
    QTabBar#traceScope::tab {{ font-size: 12px; background: {p.panel}; color: {p.muted};
        border: 1px solid {p.border}; padding: 5px 9px; }}
    QTabBar#traceScope::tab:selected {{ background: {p.card}; color: {p.fg}; border: 1px solid {control}; }}
    QTabBar#traceScope::tab:hover {{ color: {p.accent}; }}
    QWidget#body QTableView, QWidget#body QTreeView {{
        background: {p.panel}; alternate-background-color: {p.panel}; color: {p.fg};
        border: 1px solid {p.border}; border-radius: {corner}px;
        selection-color: {p.fg}; selection-background-color: {active}; }}
    QWidget#body QTableView::item, QWidget#body QTreeView::item {{ padding: 0px 5px;
        border-bottom: 1px solid {rule}; }}
    QWidget#body QTableView::item:hover, QWidget#body QTreeView::item:hover {{ background: {hover}; }}
    QWidget#body QTableView::item:selected, QWidget#body QTreeView::item:selected {{
        color: {p.fg}; background: {active}; }}
    QWidget#body QHeaderView::section {{ background: {p.bg}; color: {p.muted}; font-family: monospace;
        font-size: 11px; border: 0; border-bottom: 1px solid {p.border}; padding: 8px 5px; }}
    QWidget#body QTableView#traceRecent {{ border: none; border-top: 1px solid {rule}; border-radius: 0; }}
    QWidget#body QTableView#traceFacts {{ border: 0; }}
    QWidget#body QPushButton#tracePrimary {{ background: {p.accent}; color: {p.bg}; font-weight: 600; }}
    QWidget#body QTableView#traceRecent::item {{ padding: 1px 5px; }}
    QWidget#body QScrollBar:vertical {{ width: 8px; background: {p.panel}; }}
    QWidget#body QScrollBar::handle:vertical {{ background: {p.control or tint(p.border,p.muted,.36)}; }}
    """
