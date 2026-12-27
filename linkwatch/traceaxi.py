"""Axi's outlined components for Trace. See docs/axi-design.txt for attribution."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPolygonF
from PySide6.QtWidgets import QDateEdit, QFrame, QStyle, QStyledItemDelegate, QTabBar, QWidget

from .controls import FitComboBox

from .appearance import (AXI_CONTROL, AXI_CONTROL_HOVER, AXI_CONTROL_OFFSET,
                         AXI_OFFSET, AXI_PANEL, AXI_RULE)

# Inline 24-unit paths so the same offline renderer works in all three editions.
# Standard symbols are from axi-design 1.50.0. LinkWatch-specific symbols follow
# the same square ends, mitered joins, 3-unit stroke and 45-degree diagonals.
SHAPES = {
    'lock': '<path d="M4.5 11.5 L19.5 11.5 L19.5 21.5 L4.5 21.5 Z"/><path d="M8.5 11.5 L8.5 6.5 L15.5 6.5 L15.5 11.5"/>',
    'unlock': '<path d="M4.5 11.5 L19.5 11.5 L19.5 21.5 L4.5 21.5 Z"/><path d="M8.5 11.5 L8.5 6.5 L15.5 6.5"/>',
    'events': '<path d="M5.5 2.5 L14.5 2.5 L19.5 7.5 L19.5 21.5 L5.5 21.5 Z M14.5 2.5 L14.5 7.5 L19.5 7.5 M8.5 12.5 L15.5 12.5 M8.5 16.5 L15.5 16.5"/>',
    'stability': '<path d="M2.5 12 L6 12 L9.5 15.5 L15.5 9.5 L18 12 L21.5 12"/>',
    'settings': '<path d="M5.5 5.5 L10.5 5.5 L10.5 2.5 L13.5 2.5 L13.5 5.5 L18.5 5.5 L18.5 10.5 L21.5 10.5 L21.5 13.5 L18.5 13.5 L18.5 18.5 L13.5 18.5 L13.5 21.5 L10.5 21.5 L10.5 18.5 L5.5 18.5 L5.5 13.5 L2.5 13.5 L2.5 10.5 L5.5 10.5 Z"/><path d="M12 10 L14 12 L12 14 L10 12 Z" fill="currentColor" stroke="none"/>',
    'right': '<path d="M9 5.5 L15.5 12 L9 18.5"/>',
    'left': '<path d="M15 5.5 L8.5 12 L15 18.5"/>',
    'down': '<path d="M5.5 9 L12 15.5 L18.5 9"/>',
    'up': '<path d="M5.5 15 L12 8.5 L18.5 15"/>',
    'expand': '<path d="M14.5 3.5 L20.5 3.5 L20.5 9.5 M9.5 20.5 L3.5 20.5 L3.5 14.5 M20.5 3.5 L3.5 20.5"/>',
    'next': '<path d="M3.5 12 L19.5 12 M13.5 6 L19.5 12 L13.5 18"/>',
    'close': '<path d="M5.5 5.5 L18.5 18.5 M18.5 5.5 L5.5 18.5"/>',
    'arrowDown': '<path d="M12 3.5 L12 19.5 M6 13.5 L12 19.5 L18 13.5"/>',
    'arrowUp': '<path d="M12 20.5 L12 4.5 M6 10.5 L12 4.5 L18 10.5"/>',
    'copy': '<path d="M8.5 8.5 L20.5 8.5 L20.5 20.5 L8.5 20.5 Z M15.5 5.5 L15.5 3.5 L3.5 3.5 L3.5 15.5 L5.5 15.5"/>',
    'refresh': '<path d="M8.5 4.5 L19.5 4.5 L19.5 15.5 M16.5 12.5 L19.5 15.5 L22.5 12.5 M15.5 19.5 L4.5 19.5 L4.5 8.5 M1.5 11.5 L4.5 8.5 L7.5 11.5"/>',
    'clock': '<path d="M3.5 3.5 L20.5 3.5 L20.5 20.5 L3.5 20.5 Z M12 7.5 L12 12 L16.5 12"/>',
    'pause': '<path d="M8.5 5.5 L8.5 18.5 M15.5 5.5 L15.5 18.5"/>',
    'play': '<path d="M8.5 5.5 L15 12 L8.5 18.5 Z"/>',
    'alert': '<path d="M8.5 1.5 L15.5 1.5 L22.5 8.5 L22.5 15.5 L15.5 22.5 L8.5 22.5 L1.5 15.5 L1.5 8.5 Z M12 6.5 L12 13.5 M12 16.5 L12 18"/>',
    'info': '<path d="M3.5 3.5 L20.5 3.5 L20.5 20.5 L3.5 20.5 Z M12 7 L12 8.5 M12 11.5 L12 17"/>',
    'good': '<path d="M8.5 1.5 L15.5 1.5 L22.5 8.5 L22.5 15.5 L15.5 22.5 L8.5 22.5 L1.5 15.5 L1.5 8.5 Z M7 12 L10.5 15.5 L17 9"/>',
    'bad': '<path d="M8.5 1.5 L15.5 1.5 L22.5 8.5 L22.5 15.5 L15.5 22.5 L8.5 22.5 L1.5 15.5 L1.5 8.5 Z M8 8 L16 16 M16 8 L8 16"/>',
    'export': '<path d="M12 2.5 L12 14.5 M6.5 9 L12 14.5 L17.5 9 M3.5 18.5 L3.5 21.5 L20.5 21.5 L20.5 18.5"/>',
    'gear': '<path d="M3.5 8.5 L20.5 8.5 M3.5 15.5 L20.5 15.5 M9.5 5.5 L12.5 8.5 L9.5 11.5 L6.5 8.5 Z M15.5 12.5 L18.5 15.5 L15.5 18.5 L12.5 15.5 Z"/>',
    'eye': '<path d="M2.5 12 L8 6.5 L16 6.5 L21.5 12 L16 17.5 L8 17.5 Z M12 9 L15 12 L12 15 L9 12 Z"/>',
    'link': '<path d="M9.5 14.5 L14.5 9.5 M13.5 6.5 L16.5 3.5 L20.5 7.5 L17.5 10.5 M10.5 17.5 L7.5 20.5 L3.5 16.5 L6.5 13.5"/>',
    'tunnel': '<path d="M5.5 3.5 L18.5 3.5 L18.5 14.5 L12 21 L5.5 14.5 Z"/>',
    'general': '<path d="M3.5 3.5h6v6h-6zM14.5 3.5h6v6h-6zM3.5 14.5h6v6h-6zM14.5 14.5h6v6h-6z"/>',
    'hardware': '<path d="M5.5 5.5h13v13h-13zM9.5 2v4M14.5 2v4M9.5 18v4M14.5 18v4M2 9.5h4M2 14.5h4M18 9.5h4M18 14.5h4M10 12h4"/>',
    'activity': '<path d="M4.5 18V9M9.5 21V3M14.5 18V6M19.5 16V10"/>',
    'adapters': '<path d="M8.5 3.5h7v5h-7zM3.5 15.5h6v5h-6zM14.5 15.5h6v5h-6zM12 9v3M5.5 16v-4h13v4"/>',
    'ethernet': '<path d="M3.5 5.5h17v10h-4v3h-9v-3h-4zM8.5 6v4M15.5 6v4"/>',
    'router': '<path d="M2.5 11.5h19v9h-19zM6 11.5 4 3m14 8.5L20 3M5.5 16h2m2 0h2m3 0h4"/>',
    'ip': '<path d="M2 5h5m5 0h10M2 12h10m5 0h5M2 19h3m5 0h12M7 3h4v4H7zM13 10h4v4h-4zM6 17h4v4H6z"/>',
    'wifi': '<path d="M2 10l5.5-5.5h9L22 10M5.5 13.5l4-4h5l4 4M9 17l3-3 3 3-3 3z"/>',
    'vpn': '<path d="M4.5 3.5h15v11L12 22l-7.5-7.5zM8.5 10l2.5 2.5 5-5"/>',
    'more': '<path d="M2 12h4M10 12h4M18 12h4"/>',
    'rx': '<path d="M19 5L5.5 18.5M5.5 8v10.5H16"/>',
    'tx': '<path d="M5 19L18.5 5.5M8 5.5h10.5V16"/>',
    'mini': '<path d="M3.5 4.5h17v15h-17zM11.5 19V11.5H20"/>',
    'lost': '<path d="M13.5 6.5l3-3 4 4-3 3M10.5 17.5l-3 3-4-4 3-3M4 4l16 16"/>',
    'pin': '<path d="M12 3l9 9M14 5l-5 5H5l9 9v-4l5-5M9.5 14.5L3 21"/>',
    'keys': '<path d="M2.5 5.5h19v13h-19zM6 10h2M11 10h2M16 10h2M8 14h8"/>',
}


def block(painter, rect, surface, edge, border=AXI_CONTROL, offset=0):
    """Paint the solid offset separately. The two outside corners stay clear."""
    if offset:
        painter.fillRect(rect.translated(offset, offset), QColor(edge))
    painter.fillRect(rect, QColor(edge))
    inner = rect.adjusted(border, border, -border, -border)
    painter.fillRect(inner, QColor(surface))
    return inner


class TracePanel(QFrame):
    """QSS reserves the panel border and offset, including around child views."""
    ground = ''

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.ground:
            painter = QPainter(self)
            edge = AXI_OFFSET
            painter.fillRect(self.width()-edge, 0, edge, edge, QColor(self.ground))
            painter.fillRect(0, self.height()-edge, edge, edge, QColor(self.ground))
            painter.end()


class Readout(QWidget):
    """Draw continuous rules across the labels and the values of an inspector."""
    line = ''

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.line:
            painter = QPainter(self)
            grid = self.layout()
            for i in range(grid.rowCount()-2):  # final row is a stretch
                rect = grid.cellRect(i, 0)
                painter.fillRect(0, rect.bottom()+1, self.width()-grid.contentsMargins().right(),
                                 AXI_RULE, QColor(self.line))
            painter.end()


class RowMarker(QStyledItemDelegate):
    """Paint the selected row's leading edge even on Qt versions without ::item:first."""
    edge = ''

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if option.state & QStyle.StateFlag.State_Selected:
            rect = option.rect
            x = rect.right()+1-AXI_CONTROL if option.direction == Qt.LayoutDirection.RightToLeft else rect.x()
            painter.fillRect(x, rect.y(), AXI_CONTROL, max(0, rect.height()-AXI_RULE), QColor(self.edge))


class _Caret:
    """Keep keyboard and popup handling native for choices and calendar fields."""
    caret = ''

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.caret:
            return
        x = 15 if self.isRightToLeft() else self.width()-15
        y = self.height()//2 - 2
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.caret) if self.isEnabled() else self.palette().text())
        p.drawPolygon(QPolygonF([QPointF(x-5, y), QPointF(x+5, y), QPointF(x, y+5)]))
        p.end()


class TraceChoice(_Caret, FitComboBox):
    pass


class TraceDate(_Caret, QDateEdit):
    pass


class TraceTabBar(QTabBar):
    """Keep native tab rectangles, shortcuts and accessibility in every style."""
    axi = None
    reduce_motion = False

    def _label_font(self):
        font = self.font()
        font.setPixelSize(11 if self.objectName() == 'traceScope' else 13)
        font.setWeight(QFont.Weight.ExtraBold)
        return font

    def full_width(self, captions):
        """Include the platform's icon and tab padding even while labels are short."""
        metrics = QFontMetrics(self._label_font())
        width = self.sizeHint().width()
        for i, caption in enumerate(captions):
            if self.tabText(i) != caption:
                width += metrics.horizontalAdvance(caption.replace('&&', '&'))
                width -= metrics.horizontalAdvance(self.tabText(i).replace('&&', '&'))
        return width

    def paintEvent(self, event):
        c = self.axi
        if not c:
            return super().paintEvent(event)
        p = QPainter(self)
        scope = self.objectName() == 'traceScope'
        hovered = self.tabAt(self.mapFromGlobal(QCursor.pos())) if self.underMouse() else -1
        p.setFont(self._label_font())
        for i in range(self.count()):
            bounds = self.tabRect(i)
            if not bounds.intersects(event.rect()):
                continue
            current = self.currentIndex() == i
            lift = hovered == i and not self.reduce_motion
            r = bounds.adjusted(2, 2 if scope else 4, -5, -5 if scope else -7)
            if lift:
                r.translate(-2, -2)
            if current:
                block(p, r, c.selected, c.ink, offset=AXI_CONTROL_HOVER if lift else AXI_CONTROL_OFFSET)
                if self.hasFocus():
                    p.setPen(QColor(c.fg))
                    p.drawRect(r.adjusted(0, 0, -1, -1))
            elif scope or hovered == i:
                block(p, r, c.card if hovered == i else c.bg, c.ink,
                      offset=AXI_CONTROL_OFFSET if lift else 0)
            p.setPen(QColor(c.on_selected if current else c.fg if hovered == i else c.muted))
            caption = self.tabText(i).replace('&&', '&')
            if scope:
                caption = caption.upper()
            elif self.iconSize().width():
                size = self.iconSize().width()
                x = max(r.x()+4, r.center().x() - (size+7+p.fontMetrics().horizontalAdvance(caption))//2)
                symbol = QRect(x, r.y()+(r.height()-size)//2, size, size)
                self.tabIcon(i).paint(p, symbol, Qt.AlignmentFlag.AlignCenter,
                                      QIcon.Mode.Selected if current else QIcon.Mode.Normal)
                r.setLeft(symbol.right()+8)
            align = Qt.AlignmentFlag.AlignCenter if scope or self.iconSize().isEmpty() else Qt.AlignmentFlag.AlignVCenter
            p.drawText(r, align, p.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight, r.width()-5))
        p.end()


def chip(c, color):
    fill, ink = (c.card, c.muted) if color == c.muted else (color, c.ink)
    return (f'color: {ink}; background: {fill}; border: {AXI_CONTROL}px solid {c.ink}; '
            'padding: 3px 8px; font-size: 11px; font-weight: 800;')


def style(c):
    """The dashboard has its own geometry. Preferences and Legacy keep their rules."""
    return f"""
    QFrame#traceHeader, QFrame#traceFooter {{ background: {c.bg}; border: none; }}
    QFrame#traceHeader QLabel, QFrame#traceFooter QLabel {{ background: transparent; }}
    QFrame#traceFooter {{ border-top: {AXI_PANEL}px solid {c.ink}; }}
    QFrame#traceFooter QLabel {{ font-size: 11px; color: {c.muted}; font-weight: 600; }}
    QFrame#traceFooter QLabel#traceReadOnly {{
        border: {AXI_CONTROL}px solid {c.meta}; color: {c.meta}; padding: 2px 7px;
        max-height: 17px;
        font-size: 11px; font-weight: 800; }}
    QWidget#generalHost, QWidget#traceGeneral, QWidget#traceRail,
    QWidget#tracePin, QWidget#traceMini, QTabWidget#traceTabs, QTabBar#traceNav,
    QTabWidget#traceTabs > QStackedWidget {{ background: {c.bg}; border: 0; }}
    QTabWidget#traceTabs::pane {{ border: 0; border-top: {AXI_PANEL}px solid {c.ink};
        background: {c.bg}; padding: 10px 15px; }}
    QTabWidget#traceTabs::tab-bar {{ left: 14px; }}
    QTabBar#traceNav::tab, QTabBar#traceNav::tab:selected {{
        border: 0; padding: 14px 17px; font-size: 13px; font-weight: 800; }}
    QTabBar#traceNav[extended="true"]::tab, QTabBar#traceNav[extended="true"]::tab:selected {{
        padding-left: 8px; padding-right: 8px; }}
    QTabBar#traceScope::tab, QTabBar#traceScope::tab:selected {{
        border: 0; padding: 10px 22px; font-size: 11px; font-weight: 800; }}
    QFrame#traceCard, QFrame#activityPane, QFrame#traceGraph, QFrame#tracePage {{
        background: {c.panel}; border: {AXI_PANEL}px solid {c.ink};
        border-right-width: {AXI_PANEL+AXI_OFFSET}px; border-bottom-width: {AXI_PANEL+AXI_OFFSET}px; }}
    QFrame#traceCard QLabel, QFrame#traceGraph QLabel, QFrame#traceGraph QTabBar,
    QFrame#traceGraph QWidget#tracePlot {{ background: transparent; }}
    QFrame#traceCard QScrollArea {{ border: none; }}
    QFrame#traceRule {{ background: {c.border}; border: 0; }}
    QLabel#traceTitle, QLabel#traceHeading {{ color: {c.fg}; font-size: 16px; font-weight: 800; }}
    QLabel#traceSub {{ color: {c.muted}; font-size: 12px; font-weight: 600; }}
    QLabel#traceData, QLabel#traceTime {{ font-family: monospace; font-size: 12px; font-weight: 600; }}
    QLabel#traceTime {{ color: {c.muted}; }}
    QLabel#traceTag {{ color: {c.muted}; font-size: 11px; font-weight: 800; letter-spacing: 1px; }}
    QLabel#traceMetric {{ font-size: 17px; font-weight: 800; color: {c.fg}; }}
    QWidget#body QPushButton, QWidget#body QLineEdit, QWidget#body QComboBox, QWidget#body QDateEdit {{
        font-size: 12px; background: {c.bg}; color: {c.fg}; border: {AXI_CONTROL}px solid {c.ink};
        padding: 4px 7px; font-weight: 600; }}
    QWidget#body QPushButton {{ font-weight: 750; }}
    QWidget#body QComboBox {{ padding-right: 24px; }}
    QWidget#body QComboBox::drop-down {{ width: 0; border: 0; }}
    QWidget#body QDateEdit {{ padding-right: 22px; }}
    QWidget#body QDateEdit::drop-down {{ width: 22px; border: 0; background: transparent; }}
    QWidget#body QDateEdit::down-arrow {{ width: 0; height: 0; image: none; }}
    QWidget#body QComboBox QAbstractItemView {{ background: {c.panel}; color: {c.fg};
        border: {AXI_PANEL}px solid {c.ink}; selection-background-color: {c.selected};
        selection-color: {c.on_selected}; }}
    QWidget#body QPushButton:enabled:hover:!pressed {{
        border-right-width: {AXI_CONTROL+AXI_CONTROL_OFFSET}px;
        border-bottom-width: {AXI_CONTROL+AXI_CONTROL_OFFSET}px; padding: 2px 6px 3px 5px; }}
    QWidget#body QPushButton:pressed {{ background: {c.card}; }}
    QWidget#body QPushButton:checked, QWidget#body QPushButton#tracePrimary,
    QWidget#body QPushButton#traceTool:checked {{
        color: {c.on_selected}; background: {c.selected}; border-color: {c.ink}; }}
    QWidget#body QPushButton:disabled {{ background: {c.panel}; color: {c.control}; }}
    QWidget#body QPushButton#traceTool, QWidget#body QPushButton#traceTool:enabled:hover:!pressed {{
        padding: 0; background: {c.bg}; border: {AXI_CONTROL}px solid {c.ink}; }}
    QWidget#body QPushButton#traceTool:enabled:hover:!pressed {{
        border-right-width: {AXI_CONTROL+AXI_CONTROL_OFFSET}px;
        border-bottom-width: {AXI_CONTROL+AXI_CONTROL_OFFSET}px; }}
    QWidget#body QPushButton#traceTool:checked:enabled:hover:!pressed {{ background: {c.selected}; }}
    QWidget#body[reduceMotion="true"] QPushButton:enabled:hover:!pressed {{
        border-width: {AXI_CONTROL}px; padding: 4px 7px; }}
    QWidget#body[reduceMotion="true"] QPushButton#traceTool:enabled:hover:!pressed {{
        border-width: {AXI_CONTROL}px; padding: 0; }}
    QWidget#body QComboBox#traceFocus {{ font-size: 13px; font-weight: 700; }}
    QWidget#body QPushButton#traceBrand, QWidget#body QPushButton#traceBrand:enabled:hover:!pressed,
    QWidget#body QPushButton#traceLink, QWidget#body QPushButton#traceLink:enabled:hover:!pressed {{
        background: transparent; border: {AXI_RULE}px solid transparent; padding: 1px 3px; }}
    QWidget#body QPushButton#traceBrand {{ font-size: 20px; font-weight: 850; }}
    QWidget#body QPushButton#traceLink {{ color: {c.accent}; font-size: 12px; font-weight: 800; }}
    QWidget#body QPushButton#traceLink:enabled:hover:!pressed {{ color: {c.fg}; }}
    QWidget#body QPushButton#traceStat, QWidget#body QPushButton#traceStat:enabled:hover:!pressed {{
        padding: 0; border: {AXI_CONTROL}px solid {c.ink}; }}
    QWidget#body QPushButton#traceStat:enabled:hover:!pressed {{ background: {c.card}; }}
    QPushButton#traceStat QLabel#traceSub {{ font-size: 11px; font-weight: 800; letter-spacing: 0.4px; }}
    QWidget#body QPushButton:focus, QWidget#body QPushButton#traceTool:focus,
    QWidget#body QPushButton#traceLink:focus, QWidget#body QPushButton#traceBrand:focus,
    QWidget#body QPushButton#traceStat:focus, QWidget#body QLineEdit:focus,
    QWidget#body QDateEdit:focus, QWidget#body QDateEdit:hover,
    QWidget#body QComboBox:focus, QWidget#body QComboBox:hover {{ border-color: {c.accent}; }}
    QWidget#body QPushButton:checked:focus, QWidget#body QPushButton#tracePrimary:focus {{
        border-color: {c.fg}; }}
    QWidget#body QTableView, QWidget#body QTreeView {{
        background: {c.panel}; alternate-background-color: {c.panel}; color: {c.fg};
        border: none; selection-color: {c.fg}; selection-background-color: {c.card}; }}
    QWidget#body QTableView::item, QWidget#body QTreeView::item {{
        padding: 0px 5px; border: 0; border-bottom: {AXI_RULE}px solid {c.border}; }}
    QWidget#body QTableView::item:hover, QWidget#body QTreeView::item:hover,
    QWidget#body QTableView::item:selected, QWidget#body QTreeView::item:selected {{
        background: {c.card}; color: {c.fg}; }}
    QWidget#body QHeaderView::section {{
        background: {c.card}; color: {c.muted}; font-size: 11px; font-weight: 800;
        border: 0; border-bottom: {AXI_CONTROL}px solid {c.border}; padding: 7px 5px; }}
    QWidget#body QTableView#traceRecent {{ border-top: {AXI_RULE}px solid {c.border}; }}
    QWidget#body QScrollBar:vertical {{ background: {c.panel}; width: 9px; }}
    QWidget#body QScrollBar::handle:vertical {{ background: {c.border}; }}
    QWidget#body QScrollBar::handle:vertical:hover {{ background: {c.control}; }}
    """
