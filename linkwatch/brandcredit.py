"""The iruixos footer credit, using the same hinged box artwork as Vocum."""
from PySide6.QtCore import (QEasingCurve, QEvent, QPointF, QRectF, QSettings, QSize,
                            QStandardPaths, Qt, QUrl, QVariantAnimation)
from PySide6.QtGui import (QColor, QDesktopServices, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QMessageBox, QSizePolicy,
                               QStyle)

from .appearance import appearance


def polygon(*points):
    return QPolygonF([QPointF(x, y) for x, y in points])


class BrandCredit(QAbstractButton):
    box_size = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setText('by iruixos')
        self.setAccessibleName(self.text())
        self.setAccessibleDescription('Open iruixos.com in your default browser')
        self.setToolTip('Visit iruixos.com')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.clicked.connect(self.open_website)
        self.hovered = False
        self.set_appearance(appearance('Dark', 'Pink'))
        self.lid = QVariantAnimation(self)
        self.lid.setStartValue(0.)
        self.lid.setEndValue(0.)
        curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
        curve.addCubicBezierSegment(QPointF(.22, .74), QPointF(.28, 1.), QPointF(1., 1.))
        self.lid.setEasingCurve(curve)
        self.lid.valueChanged.connect(lambda _value: self.update())
        hints = QApplication.styleHints()
        if hasattr(hints, 'accessibility'):
            hints.accessibility().motionPreferenceChanged.connect(self.update_lid)

    def set_appearance(self, palette):
        self.colors = palette
        self.accent = QColor(palette.accent)
        self.update()

    def sizeHint(self):
        metrics = self.fontMetrics()
        return QSize(8 + self.box_size + 6 + metrics.horizontalAdvance(self.text()),
                     4 + max(self.box_size, metrics.height()))

    def open_website(self):
        if not QDesktopServices.openUrl(QUrl('https://iruixos.com')):
            QMessageBox.warning(self, 'Open website', 'Could not open iruixos.com in your default browser.')

    def allows_motion(self):
        hints = QApplication.styleHints()
        if (hasattr(hints, 'accessibility') and
                hints.accessibility().motionPreference() == Qt.MotionPreference.ReducedMotion):
            return False
        if not self.style().styleHint(QStyle.StyleHint.SH_Widget_Animate, None, self):
            return False
        config = QStandardPaths.locate(QStandardPaths.StandardLocation.GenericConfigLocation, 'kdeglobals')
        if config:
            try:
                return float(QSettings(config, QSettings.Format.IniFormat).value('KDE/AnimationDurationFactor', 1)) > 0
            except (TypeError, ValueError):
                pass
        return True

    def update_lid(self, *_):
        motion = self.isVisible() and self.allows_motion()
        target = float(motion and (self.hovered or self.hasFocus()))
        if target != self.lid.endValue() or (not motion and self.lid.currentValue() != target):
            current = self.lid.currentValue()
            self.lid.stop()
            self.lid.setStartValue(current)
            self.lid.setEndValue(target)
            self.lid.setDuration(round(320 * abs(target - current)) if motion else 0)
            self.lid.start()
        self.update()

    def event(self, event):
        handled = super().event(event)
        kind = event.type()
        if kind == QEvent.Type.Enter:
            self.hovered = True
        elif kind in (QEvent.Type.Leave, QEvent.Type.Hide):
            self.hovered = False
        elif kind not in (QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.Show):
            return handled
        self.update_lid()
        return handled

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.save()
        p.translate(4, (self.height() - self.box_size) / 2)
        p.scale(self.box_size / 64, self.box_size / 64)
        self.draw_box(p, self.lid.currentValue())
        p.restore()
        active = self.hovered or self.hasFocus()
        font = self.font()
        font.setUnderline(active)
        p.setFont(font)
        p.setPen(self.accent if active else QColor(self.colors.muted))
        p.drawText(self.rect().adjusted(4 + self.box_size + 6, 0, -4, 0),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.hasFocus():
            p.setPen(QPen(self.accent, 1, Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 4, 4)
        p.end()

    def draw_box(self, p, lid):
        top = polygon((4, 16), (32, 2), (60, 16), (32, 30))
        face = QPainterPath()
        face.addPolygon(polygon((32, 30), (60, 16), (60, 48), (32, 62)))
        face.closeSubpath()
        face.addPolygon(polygon((36, 34), (42, 31), (46, 35), (50, 27), (56, 24), (49, 37.5),
                                (56, 44), (50, 47), (46, 43), (42, 51), (36, 54), (43, 40.5)))
        face.closeSubpath()
        ink = QLinearGradient(4, 18, 60, 41)
        for stop, color in zip((0, .5, 1), self.colors.brand):
            ink.setColorAt(stop, QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.colors.cube_inside))
        p.setOpacity(.82 * lid)
        p.drawPolygon(top)
        p.setBrush(ink)
        p.setOpacity(.22)
        p.drawPolygon(polygon((4, 25), (32, 39), (32, 62), (4, 48)))
        p.setOpacity(1)
        p.drawPolygon(polygon((4, 25), (12, 29), (12, 52), (4, 48)))
        p.setOpacity(.55)
        p.drawPolygon(polygon((12, 49.5), (32, 59.5), (32, 62), (12, 52)))
        p.setOpacity(1)
        p.drawPath(face)
        # Hinge the lid along its back-right edge.
        p.setTransform(QTransform(1 - .1*lid, .35*lid, .2*lid, 1 - .7*lid, 2.8*lid, -9.8*lid), True)
        p.setOpacity(.34)
        p.drawPolygon(top)
        p.setOpacity(1)
        p.drawPolygon(polygon((4, 16), (32, 2), (40, 6), (12, 20), (12, 23.5), (4, 19.5)))
