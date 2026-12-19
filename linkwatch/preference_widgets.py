"""Small, theme-aware controls for LinkWatch preferences."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QGridLayout, QRadioButton,
                                QSizePolicy, QSpinBox, QStyle, QStyleOptionButton, QStyleOptionSpinBox)

from .appearance import THEME_NAMES, appearance
from .header_art import banner_art

_ASSETS = Path(__file__).parent
# Use the same line weight and accent for every section, independent of the
# desktop's icon pack. The symbols remain sharp on fractional-scale desktops.
_SYMBOLS = {
    'Appearance': 'M12 2a10 10 0 0 0 0 20c4 0-1-6 4-6h2c7 0 5-14-6-14Z '
                  'M7 13h.6M8 8h.6M13 6h.6M17 9h.6',
    'Adapter': 'M3 4h18v12h-5v4H8v-4H3Z M7 4v5m3-5v5m4-5v5m3-5v5',
    'Monitoring': 'M2 12h5l3-9 4 18 3-9h5',
    'Events': 'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z '
              'M8 8h8m-8 4h8m-8 4h5',
    'Startup': 'M12 2v10 M6 5a9 9 0 1 0 12 0',
    'About': 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20 M12 11v6m0-10v.3',
    'Stable': 'M12 2 3.5 5.5v6C3.5 17 8 20 12 22c4-2 8.5-5 8.5-10.5v-6Z M8 12l2.5 2.5L16 9',
    'Preview': 'M12 2 2 7l10 5 10-5Z M2 12l10 5 10-5 M2 17l10 5 10-5',
}


def section_icon(name, ink, *, selected_ink=None):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="none" stroke="{ink}" stroke-width="1.9" stroke-linecap="round" '
           f'stroke-linejoin="round" d="{_SYMBOLS[name]}"/></svg>')
    art = QSvgRenderer(svg.encode())
    icon = QIcon()
    for scale in (1, 2):
        pix = QPixmap(19 * scale, 19 * scale)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        art.render(painter)
        painter.end()
        pix.setDevicePixelRatio(scale)
        icon.addPixmap(pix, QIcon.Mode.Normal)
        if selected_ink:
            painter = QPainter(pix)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(pix.rect(), QColor(selected_ink))
            painter.end()
        icon.addPixmap(pix, QIcon.Mode.Selected)
    return icon


def _chevron(p, x, y, direction=1):
    arrow = QPainterPath(QPointF(x - 4, y - direction * 2))
    arrow.lineTo(x, y + direction * 2)
    arrow.lineTo(x + 4, y - direction * 2)
    p.drawPath(arrow)


def _control_painter(widget):
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(widget.palette().windowText().color(), 1.6, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    return p


class Choice(QComboBox):
    """Use a simple chevron on all desktop styles."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = _control_painter(self)
        _chevron(p, 15 if self.isRightToLeft() else self.width() - 15, self.height() / 2)
        p.end()


class NumberField(QSpinBox):
    """Paint at the actual Qt stepper positions. Leave input to the spin box."""

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        p = _control_painter(self)
        for part, sign in ((QStyle.SubControl.SC_SpinBoxUp, -1), (QStyle.SubControl.SC_SpinBoxDown, 1)):
            rect = self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, part, self)
            _chevron(p, rect.center().x(), rect.center().y(), sign)
        p.end()


class Check(QCheckBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
            p = _control_painter(self)
            p.translate(QRectF(rect).center())
            p.drawPolyline([QPointF(-4, 0), QPointF(-1, 3), QPointF(4, -3)])
            p.end()


class _ThemeTile(QRadioButton):
    """A native radio button with a miniature of LinkWatch's network banner."""

    def __init__(self, name, artwork):
        super().__init__(name)
        self.artwork = artwork
        self.sample = None
        self.setAccessibleName(name)
        self.setAccessibleDescription('Preview this theme. Use the arrow keys to change themes.')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(68)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def hitButton(self, point):
        return self.rect().contains(point)

    def keyPressEvent(self, event):
        group = self.group()
        index = group.id(self)
        targets = {Qt.Key.Key_Home: 0, Qt.Key.Key_End: len(group.buttons()) - 1,
                   Qt.Key.Key_Left: index - 1, Qt.Key.Key_Right: index + 1,
                   Qt.Key.Key_Up: index - 2, Qt.Key.Key_Down: index + 2}
        if event.key() not in targets:
            super().keyPressEvent(event)
            return
        target = group.button(targets[event.key()])
        if target:
            target.setFocus(Qt.FocusReason.TabFocusReason)
            target.click()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.group().colors
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
        p.setClipPath(frame)
        p.fillRect(self.rect(), QColor(self.group().selection if self.isChecked() else colors.card))
        size = QSize(self.width(), self.height() - 26)
        ratio = self.devicePixelRatioF()
        if (self.sample is None or self.sample.size() != size * ratio
                or self.sample.devicePixelRatio() != ratio):
            palette = appearance(self.text(), self.group().accent)
            self.sample = banner_art(size, ratio, self.text(), palette, self.artwork)
        p.drawPixmap(0, 0, self.sample)
        if self.isChecked():
            p.setPen(QPen(QColor(colors.bg), 1.4))
            p.setBrush(QColor(colors.accent))
            p.drawEllipse(QPointF(16, 16), 9, 9)
            p.setPen(QPen(QColor(colors.bg), 2, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(12, 16), QPointF(15, 19), QPointF(20, 13)])
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Medium)
        font.setUnderline(self.hasFocus())
        for px in (13, 12, 11):
            font.setPixelSize(px)
            if QFontMetrics(font).horizontalAdvance(self.text()) <= self.width() - 6:
                break
        p.setFont(font)
        p.setPen(QColor(colors.fg))
        p.drawText(0, self.height() - 27, self.width(), 26, Qt.AlignmentFlag.AlignCenter, self.text())
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        edge = colors.accent if self.isChecked() or self.underMouse() else colors.border
        p.setPen(QPen(QColor(colors.warn if self.hasFocus() else edge),
                      2 if self.hasFocus() or self.isChecked() else 1))
        p.drawPath(frame)
        p.end()


class ThemePicker(QButtonGroup):
    currentTextChanged = Signal(str)

    def __init__(self, layout, theme):
        super().__init__(layout)
        self.setObjectName('themePicker')
        self.artwork = QSvgRenderer(str(_ASSETS / 'network-hardware.svg'), self)
        self.accent = 'Pink'
        grid = QGridLayout()
        grid.setSpacing(8)
        layout.addLayout(grid)
        for index, name in enumerate(THEME_NAMES):
            tile = _ThemeTile(name, self.artwork)
            self.addButton(tile, index)
            grid.addWidget(tile, index // 2, index % 2)
        self.setCurrentText(theme)
        self.buttonToggled.connect(self._toggled)

    def _toggled(self, button, checked):
        if checked:
            self.currentTextChanged.emit(button.text())

    def currentText(self):
        return self.checkedButton().text()

    def setCurrentText(self, name):
        self.button(THEME_NAMES.index(name)).setChecked(True)

    def set_appearance(self, colors, selection, accent):
        if self.accent != accent:
            self.accent = accent
            self.button(THEME_NAMES.index('Dark')).sample = None
        self.colors = colors
        self.selection = selection
        for tile in self.buttons():
            tile.update()
