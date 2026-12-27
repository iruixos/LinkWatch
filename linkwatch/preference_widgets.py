"""Small, theme-aware controls for LinkWatch preferences."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFrame, QGridLayout,
                                QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QScrollArea,
                                QSizePolicy, QSpinBox, QStyle, QStyleOptionButton, QStyleOptionSpinBox,
                                QVBoxLayout, QWidget)

from .appearance import DEFAULT_HIGHLIGHT, THEME_NAMES, appearance, developer_highlights, valid_highlight
from .header_art import banner_art
from .controls import FitComboBox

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
    'Firewall': 'M12 2l8 3v6c0 5-4 9-8 11-4-2-8-6-8-11V5zM8 12l3 3 5-6',
    'Lists': 'M3 5h3M3 12h3M3 19h3M10 5h11M10 12h11M10 19h11',
    'Updates': 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    'About': 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20 M12 11v6m0-10v.3',
    'Stable': 'M12 2 3.5 5.5v6C3.5 17 8 20 12 22c4-2 8.5-5 8.5-10.5v-6Z M8 12l2.5 2.5L16 9',
    'Preview': 'M12 2 2 7l10 5 10-5Z M2 12l10 5 10-5 M2 17l10 5 10-5',
}


def section_icon(name, ink, *, selected_ink=None):
    stroke = ('stroke-width="3" stroke-linecap="butt" stroke-linejoin="miter"' if selected_ink
              else 'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path fill="none" stroke="{ink}" {stroke} d="{_SYMBOLS[name]}"/></svg>')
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


def preference_card(page):
    panel = QFrame()
    panel.setObjectName('settingsCard')
    box = QVBoxLayout(panel)
    box.setContentsMargins(17, 15, 17, 15)
    box.setSpacing(9)
    page.addWidget(panel)
    return box


class Choice(FitComboBox):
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
            ink = self.property('checkInk') or self.window().property('checkInk')
            if self.isEnabled() and ink:
                pen = p.pen()
                pen.setColor(QColor(ink))
                p.setPen(pen)
            if self.window().property('outlined'):
                p.setPen(QPen(self.palette().highlightedText().color(), 2.2, Qt.PenStyle.SolidLine,
                              Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
            p.translate(QRectF(rect).center())
            p.drawPolyline([QPointF(-4, 0), QPointF(-1, 3), QPointF(4, -3)])
            p.end()


class ElidedCheck(Check):
    """A full-width check target. Keep long labels out of the minimum width."""
    def __init__(self, name):
        super().__init__()
        self.caption = name
        self.setAccessibleName(self.caption)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(name.replace('&', '&&'))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        caption = self.fontMetrics().elidedText(
            self.caption, Qt.TextElideMode.ElideRight, max(20, self.width() - 40))
        self.setText(caption.replace('&', '&&'))

    def hitButton(self, point):
        return self.rect().contains(point)


class AdapterCheck(ElidedCheck):
    def __init__(self, name, description):
        super().__init__(name + '   ·   ' + description)
        self.setText(name.replace('&', '&&'))


class _GridTile(QRadioButton):
    """Preserve radio semantics and move by the visible number of columns."""

    def __init__(self, name):
        super().__init__(name)
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def hitButton(self, point):
        return self.rect().contains(point)

    def keyPressEvent(self, event):
        group = self.group()
        index = group.id(self)
        targets = {Qt.Key.Key_Home: 0, Qt.Key.Key_End: len(group.buttons()) - 1,
                   Qt.Key.Key_Left: index - 1, Qt.Key.Key_Right: index + 1,
                   Qt.Key.Key_Up: index - group.columns, Qt.Key.Key_Down: index + group.columns}
        if event.key() not in targets:
            super().keyPressEvent(event)
            return
        target = group.button(targets[event.key()])
        if target:
            target.setFocus(Qt.FocusReason.TabFocusReason)
            target.click()


def _trace_sample(size, ratio, colors):
    """Miniature of the split receive/send chart, in the actual theme inks."""
    pix = QPixmap(size * ratio)
    pix.setDevicePixelRatio(ratio)
    pix.fill(QColor(colors.bg))
    painter = QPainter(pix)
    mid = size.height() * .62
    peaks = (6, 11, 16, 10, 8, 12, 15, 18, 22, 20, 14, 17, 12, 7, 5, 9, 15, 13, 18, 21, 15, 11, 12, 8)
    peaks *= max(1, round(size.width()/145))
    step = max(1., (size.width() - 12) / len(peaks))
    for i, height in enumerate(peaks):
        x = 6 + i * step
        painter.fillRect(QRectF(x, mid - height, step * .68, height), QColor(colors.rx or colors.accent))
        painter.fillRect(QRectF(x, mid + 2, step * .68, peaks[-1-i] * .44), QColor(colors.tx))
    painter.end()
    return pix


class _ThemeTile(_GridTile):
    """Native radio button with a sample of the selected UI style."""

    def __init__(self, name, artwork):
        super().__init__(name)
        self.setAccessibleName('iruixos Dark' if name == 'Dark' else name)
        self.artwork = artwork
        self.sample = None
        self.setAccessibleDescription('Preview this theme. Use the arrow keys to change themes.')
        self.setFixedHeight(68)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.group().colors
        frame = QPainterPath()
        radius = {'Skyline': 2, 'The Developer': 0}.get(self.group().currentText(), 9)
        frame.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), radius, radius)
        p.setClipPath(frame)
        p.fillRect(self.rect(), QColor(self.group().selection if self.isChecked() else colors.card))
        size = QSize(self.width(), self.height() - 26)
        ratio = self.devicePixelRatioF()
        if (self.sample is None or self.sample.size() != size * ratio
                or self.sample.devicePixelRatio() != ratio):
            accent = self.group().highlight if self.text() == 'The Developer' else self.group().accent
            palette = appearance(self.text(), accent, 'Trace' if self.group().trace else 'Legacy')
            self.sample = (_trace_sample(size, ratio, palette) if self.group().trace
                           else banner_art(size, ratio, self.text(), palette, self.artwork))
        p.drawPixmap(0, 0, self.sample)
        if self.isChecked():
            p.setPen(QPen(QColor(colors.bg), 1.4))
            p.setBrush(QColor(colors.accent))
            if colors.ink:
                p.drawPolygon([QPointF(16, 3), QPointF(29, 16), QPointF(16, 29), QPointF(3, 16)])
            else:
                p.drawEllipse(QPointF(16, 16), 9, 9)
            p.setPen(QPen(QColor(colors.bg), 2, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(12, 16), QPointF(15, 19), QPointF(20, 13)])
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Medium)
        font.setUnderline(self.hasFocus())
        for px in (13, 12, 11):
            font.setPixelSize(px)
            if QFontMetrics(font).horizontalAdvance(self.accessibleName()) <= self.width() - 6:
                break
        p.setFont(font)
        p.setPen(QColor(colors.on_selected if colors.ink and self.isChecked() else colors.fg))
        p.drawText(0, self.height() - 27, self.width(), 26, Qt.AlignmentFlag.AlignCenter, self.accessibleName())
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        edge = colors.accent if self.isChecked() or self.underMouse() else colors.border
        p.setPen(QPen(QColor(colors.warn if self.hasFocus() else edge),
                      3 if colors.ink else 2 if self.hasFocus() or self.isChecked() else 1))
        p.drawPath(frame)
        p.end()


class ThemePicker(QButtonGroup):
    currentTextChanged = Signal(str)

    def __init__(self, layout, theme):
        super().__init__(layout)
        self.setObjectName('themePicker')
        self.trace = False
        self.artwork = QSvgRenderer(str(_ASSETS / 'network-hardware.svg'), self)
        self.accent = 'Pink'
        self.highlight = DEFAULT_HIGHLIGHT
        self.grid = QGridLayout()
        self.grid.setSpacing(8)
        layout.addLayout(self.grid)
        for index, name in enumerate(THEME_NAMES):
            tile = _ThemeTile(name, self.artwork)
            self.addButton(tile, index)
        self.columns = 0
        self.set_columns(3)
        self.setCurrentText(theme)
        self.buttonToggled.connect(self._toggled)

    def set_columns(self, columns):
        if self.columns != columns:
            self.columns = columns
            for index, tile in enumerate(self.buttons()):
                self.grid.removeWidget(tile)
                row, col = divmod(index, columns)
                span = columns-col if index == len(self.buttons())-1 else 1
                self.grid.addWidget(tile, row, col, 1, span)
            for column in range(4):
                self.grid.setColumnStretch(column, int(column < columns))

    def _toggled(self, button, checked):
        if checked:
            self.currentTextChanged.emit(button.text())

    def currentText(self):
        return self.checkedButton().text()

    def setCurrentText(self, name):
        self.button(THEME_NAMES.index(name)).setChecked(True)

    def set_trace(self, enabled):
        if enabled != self.trace:
            self.trace = enabled
            for tile in self.buttons():
                tile.sample = None

    def set_appearance(self, colors, selection, accent, highlight):
        if self.accent != accent:
            self.accent = accent
            self.button(THEME_NAMES.index('Dark')).sample = None
        if self.highlight != highlight:
            self.highlight = highlight
            self.button(THEME_NAMES.index('The Developer')).sample = None
        self.colors = colors
        self.selection = selection
        for tile in self.buttons():
            tile.update()


class _Swatch(_GridTile):
    def __init__(self, name, rgb):
        super().__init__(name)
        self.rgb = rgb
        self.setToolTip(rgb.upper())
        self.setAccessibleDescription(f'{rgb.upper()} · Use arrows to choose a highlight colour.')
        self.setFixedHeight(64)

    def paintEvent(self, _event):
        colors = self.group().colors
        p = QPainter(self)
        rect = self.rect().adjusted(1, 1, -2, -2)
        p.fillRect(rect.translated(3, 3), QColor(colors.ink))
        p.setBrush(QColor(colors.card if self.isChecked() or self.underMouse() else colors.panel))
        p.setPen(QPen(QColor(colors.selected if self.isChecked() else
                             colors.control if self.hasFocus() or self.underMouse() else colors.ink), 3))
        p.drawRect(rect.adjusted(0, 0, -2, -2))
        p.fillRect(10, 10, self.width() - 22, 20, QColor(self.rgb))
        font = self.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        font.setUnderline(self.hasFocus())
        p.setFont(font)
        p.setPen(QColor(colors.fg))
        p.drawText(0, 31, self.width() - 2, 25, Qt.AlignmentFlag.AlignCenter, self.text())
        if self.isChecked():
            # Two-tone check remains visible on every swatch.
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor('#ffffff'), 1.3))
            p.setBrush(QColor(colors.ink))
            p.drawPolygon([QPointF(20, 9), QPointF(31, 20), QPointF(20, 31), QPointF(9, 20)])
            p.setPen(QPen(QColor('#ffffff'), 1.8))
            p.drawPolyline([QPointF(16, 20), QPointF(19, 23), QPointF(24, 17)])
        p.end()


class HighlightDialog(QDialog):
    """Preview a Developer highlight without committing the preferences draft."""
    preview = Signal(str)

    def __init__(self, parent, original, ui_style='Trace'):
        super().__init__(parent)
        self.setWindowTitle('The Developer · Highlight colour')
        self.setObjectName('highlightDialog')
        self.trace = ui_style == 'Trace'
        # Leave room for the fourth row in Trace. Short windows can still scroll.
        self.resize(QSize(700, 520 if self.trace else 448).boundedTo(parent.size() - QSize(32, 32)))
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)
        heading = QLabel('Highlight colour')
        heading.setObjectName('settingsHeading')
        box.addWidget(heading)
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidgetResizable(True)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        box.addWidget(area, 1)
        panel = QWidget()
        content = QVBoxLayout(panel)
        content.setContentsMargins(0, 2, 0, 2)
        content.setSpacing(10)
        grid = QGridLayout()
        grid.setSpacing(7)
        content.addLayout(grid)
        self.presets = QButtonGroup(self)
        self.presets.columns = 4
        for index, (name, rgb) in enumerate(developer_highlights(ui_style).items()):
            choice = _Swatch(name, rgb)
            grid.addWidget(choice, *divmod(index, self.presets.columns))
            self.presets.addButton(choice, index)
        line = QHBoxLayout()
        title = QLabel('Custom hex' if self.trace else 'Current colour')
        line.addWidget(title)
        self.field = None
        if self.trace:
            self.field = QLineEdit()
            self.field.setObjectName('highlightHex')
            self.field.setAccessibleName('Custom highlight colour in hexadecimal')
            self.field.setPlaceholderText(DEFAULT_HIGHLIGHT.upper())
            self.field.setFixedWidth(122)
            title.setBuddy(self.field)
            line.addWidget(self.field)
        self.sample = QLabel()
        self.sample.setFixedSize(34, 29)
        line.addWidget(self.sample)
        line.addStretch()
        self.reset = QPushButton('Use default')
        self.reset.setAutoDefault(False)
        line.addWidget(self.reset)
        content.addLayout(line)
        self.note = QLabel()
        self.note.setObjectName('settingsNote')
        self.note.setWordWrap(True)
        content.addWidget(self.note)
        content.addStretch()
        area.setWidget(panel)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton('Cancel')
        cancel.setAutoDefault(False)
        actions.addWidget(cancel)
        self.apply = QPushButton('Use colour')
        self.apply.setObjectName('highlightApply')
        self.apply.setDefault(True)
        actions.addWidget(self.apply)
        box.addLayout(actions)
        if self.trace:
            self.field.textChanged.connect(self._validate)
        self.presets.buttonClicked.connect(lambda tile: self._select(tile.rgb))
        self.reset.clicked.connect(lambda: self._select(DEFAULT_HIGHLIGHT))
        cancel.clicked.connect(self.reject)
        self.apply.clicked.connect(self.accept)
        self._select(original)
        (self.presets.checkedButton() or self.field or self.presets.button(0)).setFocus()

    def _select(self, rgb):
        if self.trace:
            self.field.setText(rgb.upper())
        else:
            # Legacy can display an existing custom value, but only its twelve
            # original swatches and Use default can replace it.
            self._validate(rgb)

    def _validate(self, value):
        rgb = '#' + value.strip().removeprefix('#').lower()
        valid = valid_highlight(rgb)
        self.apply.setEnabled(valid)
        self.presets.setExclusive(False)
        for tile in self.presets.buttons():
            tile.setChecked(tile.rgb == rgb)
        self.presets.setExclusive(True)
        if not valid:
            self.note.setText('Enter six hexadecimal digits, for example #3B82F6.')
            self.sample.clear()
            return
        self.value = rgb
        self.presets.colors = appearance('The Developer', rgb, 'Trace' if self.trace else 'Legacy')
        self.preview.emit(rgb)
        for tile in self.presets.buttons():
            tile.update()
        sample = QPixmap(self.sample.size())
        sample.fill(QColor(rgb))
        self.sample.setPixmap(sample)
        if not self.trace and self.presets.checkedButton() is None:
            self.note.setText('Your saved colour stays in use until you choose a preset.')
        elif self.trace:
            self.note.setText('Trace uses this exact colour for fills. Text and chart lines may use a lighter tint.')
        else:
            self.note.setText('Legacy remembers its own highlight. Dark shades are lightened for readability.')
