"""The dashboard footer buttons share keyboard navigation and motion preferences."""
from PySide6.QtCore import (QEasingCurve, QEvent, QPointF, QRectF, QSettings, QSize,
                            QStandardPaths, Qt, QUrl, QVariantAnimation)
from PySide6.QtGui import (QColor, QDesktopServices, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QMessageBox, QPushButton, QSizePolicy,
                               QStyle)

from .appearance import appearance


def polygon(*points):
    return QPolygonF([QPointF(x, y) for x, y in points])


class _Motion:
    def allows_motion(self):
        if self.property('reduceMotion'):
            return False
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


class FooterButton(_Motion, QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_appearance(self, palette):
        self.colors = palette
        self.accent = QColor(palette.accent)
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
        else:
            super().keyPressEvent(event)


class VersionButton(FooterButton):
    """Use available footer space for transfers. Reserve a constant width for percentages."""

    def __init__(self, version):
        super().__init__()
        self.setObjectName('versionLink')
        self.installed = f'LinkWatch {version}'
        self.target = ''
        self.percent = 0
        self.setText(self.installed)
        self.setAccessibleName(f'{self.installed}, open updates')
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.pulse = QVariantAnimation(self)
        self.pulse.setDuration(2400)
        self.pulse.setLoopCount(-1)
        self.pulse.setStartValue(0.)
        self.pulse.setEndValue(1.)
        self.pulse.setEasingCurve(QEasingCurve.Type.SineCurve)
        self.pulse.valueChanged.connect(lambda _value: self.update())
        self.set_ready('')
        hints = QApplication.styleHints()
        if hasattr(hints, 'accessibility'):
            hints.accessibility().motionPreferenceChanged.connect(self.update_motion)

    def sizeHint(self):
        metrics = self.fontMetrics()
        width = metrics.horizontalAdvance(self.installed)
        if self.target:
            width = max(width, metrics.horizontalAdvance(f'LinkWatch {self.target} downloading… (100%)'))
        return QSize(width + 27, metrics.height() + 9)

    def minimumSizeHint(self):
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(self.installed) + 27, metrics.height() + 9)

    def set_download(self, target, percent):
        if self.target == target and self.percent == percent:
            return
        action = 'verifying' if percent == 100 else 'downloading'
        self.target = target
        self.percent = percent
        text = f'LinkWatch {target} {action}… ({percent}%)' if target else self.installed
        self.setText(text)
        self.setAccessibleName(f'{text}, open updates')
        detail = f'{text}. Open LinkWatch updates' if target else 'Open LinkWatch updates'
        self.setAccessibleDescription(detail)
        self.setToolTip(detail)
        self.updateGeometry()
        self.update()

    def set_ready(self, notice):
        self.ready = bool(notice)
        detail = f'{notice}. Open updates to restart and install.' if notice else 'Open LinkWatch updates'
        self.setToolTip(detail)
        self.setAccessibleDescription(detail)
        self.update_motion()

    def update_motion(self, *_):
        if self.ready and self.isVisible() and not self.window().isMinimized() and self.allows_motion():
            self.pulse.start()
        else:
            self.pulse.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.update_motion()

    def hideEvent(self, event):
        self.pulse.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        color = self.accent
        if self.ready:
            moving = self.pulse.state() == QVariantAnimation.State.Running
            strength = self.pulse.currentValue() if moving else .65
            fill, edge = QColor(color), QColor(color)
            fill.setAlphaF(.06 + .15 * strength)
            edge.setAlphaF(.38 + .55 * strength)
            p.setPen(QPen(edge, 1))
            p.setBrush(fill)
            p.drawRoundedRect(bounds, 7, 7)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.colors.good))
            radius = 2.5 + strength
            p.drawEllipse(QPointF(9, bounds.center().y()), radius, radius)
            factor = 100 + round(38 * strength)
            color = color.darker(factor) if self.colors.light else color.lighter(factor)
        font = self.font()
        font.setUnderline(True)
        p.setFont(font)
        p.setPen(color)
        area = self.rect().adjusted(18, 0, -9, 0)
        text = self.text()
        if self.target and self.fontMetrics().horizontalAdvance(text) > area.width():
            # Keep progress visible even with a very long version or a narrow window.
            suffix = f' ({self.percent}%)'
            space = max(0, area.width() - self.fontMetrics().horizontalAdvance(suffix))
            text = self.fontMetrics().elidedText(self.target, Qt.TextElideMode.ElideMiddle, space) + suffix
        p.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        if self.hasFocus():
            p.setPen(QPen(QColor(self.colors.fg), 1, Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(bounds, 7, 7)
        p.end()


class _AnimatedBox:
    """Use the same lid motion and vector art in the footer and About."""

    def _init_box(self):
        self.hovered = False
        self.lid = QVariantAnimation(self)
        self.lid.setStartValue(0.)
        self.lid.setEndValue(0.)
        curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
        curve.addCubicBezierSegment(QPointF(.22, .74), QPointF(.28, 1.), QPointF(1., 1.))
        self.lid.setEasingCurve(curve)
        self.lid.valueChanged.connect(self._box_frame)
        hints = QApplication.styleHints()
        if hasattr(hints, 'accessibility'):
            hints.accessibility().motionPreferenceChanged.connect(self.update_lid)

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


class BrandCredit(_AnimatedBox, FooterButton):
    box_size = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setText('by iruixos')
        self.setAccessibleName(self.text())
        self.setAccessibleDescription('Open iruixos.com in your default browser')
        self.setToolTip('Visit iruixos.com')
        self.clicked.connect(self.open_website)
        self.set_appearance(appearance('Dark', 'Pink'))
        self._init_box()

    def _box_frame(self, _value):
        self.update()

    def sizeHint(self):
        metrics = self.fontMetrics()
        return QSize(8 + self.box_size + 6 + metrics.horizontalAdvance(self.text()),
                     4 + max(self.box_size, metrics.height()))

    def open_website(self):
        if not QDesktopServices.openUrl(QUrl('https://iruixos.com')):
            QMessageBox.warning(self, 'Open website', 'Could not open iruixos.com in your default browser.')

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


class WebsiteButton(_AnimatedBox, _Motion, QPushButton):
    """Keep the native Preferences push button and render its icon at display scale."""

    def __init__(self, title):
        super().__init__(title)
        self.setAccessibleDescription('Open iruixos.com in your default browser')
        self.setIconSize(QSize(24, 24))
        self._init_box()
        self.set_appearance(appearance('Dark', 'Pink'))

    def set_appearance(self, colors):
        self.colors = colors
        self._box_frame(self.lid.currentValue())

    def _box_frame(self, lid):
        scale = self.devicePixelRatioF()
        image = QPixmap(self.iconSize() * scale)
        image.setDevicePixelRatio(scale)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.iconSize().width() / 64, self.iconSize().height() / 64)
        self.draw_box(painter, lid)
        painter.end()
        self.setIcon(QIcon(image))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == getattr(QEvent.Type, 'DevicePixelRatioChange', None) and hasattr(self, 'colors'):
            self._box_frame(self.lid.currentValue())
