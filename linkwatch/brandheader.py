"""Theme Control's brand lockup with application-specific artwork."""
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontInfo, QLinearGradient, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from .appearance import appearance


class BrandHeader(QWidget):
    def __init__(self, title, illustration, parent=None):
        super().__init__(parent)
        assets = Path(__file__).parent
        self.title = title
        self.mark = QSvgRenderer(str(assets / 'brand-cube.svg'), self)
        self.wordmark = QSvgRenderer(str(assets / 'brand-wordmark.svg'), self)
        self.illustration = QSvgRenderer(str(assets / illustration), self)
        self.title_family = QFontInfo(self.font()).family()
        self.set_appearance('Dark', appearance('Dark', 'Pink'))
        self.setAccessibleName(f'iruixos {title}')
        self.setFixedHeight(140)

    def fit_window_height(self, height):
        # Keep the full composition on short displays while giving the dashboard room.
        self.setFixedHeight(max(88, min(162, round(88 + (height - 660) * .28))))

    def set_appearance(self, theme, palette):
        self.accent = QColor(palette.selected)
        self.left_background = QColor(palette.bg)
        self.mid_background = QColor('#171219' if theme == 'Dark' else palette.panel)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height() - 3
        background = QLinearGradient(0, h, w, 0)
        background.setColorAt(0, self.left_background)
        background.setColorAt(.28, self.mid_background)
        background.setColorAt(.76, QColor('#33202e'))
        background.setColorAt(1, QColor('#432433'))
        p.fillRect(self.rect(), background)

        glow = QLinearGradient(w * .48, h, w, 0)
        light = QColor(self.accent)
        light.setAlpha(0)
        glow.setColorAt(0, light)
        light.setAlpha(35)
        glow.setColorAt(1, light)
        p.fillRect(self.rect(), glow)

        if self.illustration.isValid():
            art = self.illustration.viewBoxF()
            scale = min((w - 220) / art.width(), h / art.height())
            art_width, art_height = art.width() * scale, art.height() * scale
            self.illustration.render(p, QRectF(w - art_width, (h - art_height) / 2,
                                              art_width, art_height))

        # Match the proportions and optical alignment of Theme Control's cube and lettering.
        scale = min(1., h / 128.)
        left = 25
        title_font = QFont(self.title_family)
        title_font.setWeight(QFont.Weight.Light)
        title_font.setPixelSize(round(40 * scale))
        p.setFont(title_font)
        text_height = p.fontMetrics().height()
        top = (h - 38 * scale - text_height) / 2
        self.mark.render(p, QRectF(left, top, 38 * scale, 38 * scale))
        self.wordmark.render(p, QRectF(left + 44 * scale, top + 3 * scale, 100 * scale, 29 * scale))
        p.setPen(QColor('#f9f6fa'))
        p.drawText(QRectF(left, top + 38 * scale, w - left, text_height),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)

        rule = QLinearGradient(0, 0, w, 0)
        rule.setColorAt(0, QColor('#f527a5'))
        rule.setColorAt(.5, QColor('#fb4a79'))
        rule.setColorAt(1, QColor('#ff923e'))
        p.fillRect(QRectF(0, h, w, 3), rule)
        p.end()
