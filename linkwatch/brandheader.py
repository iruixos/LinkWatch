"""Responsive iruixos lockup with themed network artwork."""
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontInfo, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from .appearance import appearance
from .header_art import banner_art, branded_svg, spectrum


class BrandHeader(QWidget):
    def __init__(self, title, illustration, parent=None):
        super().__init__(parent)
        self.title = title
        self.mark = QSvgRenderer(self)
        self.wordmark = QSvgRenderer(self)
        self.illustration = QSvgRenderer(str(Path(__file__).with_name(illustration)), self)
        self.title_family = QFontInfo(self.font()).family()
        self.set_appearance('Dark', appearance('Dark', 'Pink'))
        self.setAccessibleName(f'iruixos {title}')
        self.setFixedHeight(140)

    def fit_window_height(self, height):
        self.setFixedHeight(max(88, min(162, round(88 + (height - 660) * .28))))

    def set_appearance(self, theme, palette):
        self.theme = theme
        self.colors = palette
        self.accent = QColor(palette.selected)
        self.mark.load(branded_svg('brand-cube.svg', palette))
        self.wordmark.load(branded_svg('brand-wordmark.svg', palette))
        self.scene = None
        self.update()

    def paintEvent(self, _event):
        w, h = self.width(), self.height() - 3
        ratio = self.devicePixelRatioF()
        size = QSize(w, h)
        scale = min(1., h / 128.)
        left = 25
        terminal = self.theme == 'Retro Terminal'
        font = QFont('monospace' if terminal else self.title_family)
        font.setWeight(QFont.Weight.Medium if terminal else QFont.Weight.Light)
        if self.theme == 'The Developer':
            font.setWeight(QFont.Weight.Bold)
        font.setPixelSize(round(40 * scale))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(font)
        metrics = p.fontMetrics()
        title_width = metrics.horizontalAdvance(self.title)
        reserved = left + max(144 * scale, title_width) + (32 if terminal else 10)
        if (self.scene is None or self.scene.size() != size * ratio
                or self.scene.devicePixelRatio() != ratio):
            self.scene = banner_art(size, ratio, self.theme, self.colors, self.illustration, reserved)
        p.drawPixmap(0, 0, self.scene)

        top = (h - 38 * scale - metrics.height()) / 2
        self.mark.render(p, QRectF(left, top, 38 * scale, 38 * scale))
        self.wordmark.render(p, QRectF(left + 44 * scale, top + 3 * scale, 100 * scale, 29 * scale))
        box = QRectF(left, top + 38 * scale, w - left, metrics.height())
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if self.theme == 'Vapourwave':
            for offset, color in ((-.85, self.colors.tx), (.85, self.colors.accent)):
                p.setPen(QColor(color))
                p.drawText(box.translated(offset, 0), flags, self.title)
        elif self.theme == 'Aero':
            p.setPen(QColor(self.colors.bg))
            p.drawText(box.translated(0, 2), flags, self.title)
        elif terminal:
            p.fillRect(QRectF(left + title_width + 4, box.center().y() + 12 * scale,
                              19 * scale, 3 * scale), self.accent)
        p.setPen(QColor(self.colors.fg))
        p.drawText(box, flags, self.title)
        rule = QColor('#ff1701') if self.theme == 'Skyline' else spectrum(self.colors, w)
        p.fillRect(QRectF(0, h, w, 3), rule)
        p.end()
