"""Theme artwork shared by the dashboard banner and the Preferences tiles."""
from functools import lru_cache
from math import cos, sin
from pathlib import Path
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtSvg import QSvgRenderer

from .appearance import appearance


@lru_cache(maxsize=4)
def _asset(filename):
    return Path(__file__).with_name(filename).read_bytes()


def branded_svg(filename, colors):
    """Use the original vector shapes, including the cut-out in the cube."""
    svg = _asset(filename)
    original = appearance('Dark', 'Pink')
    # Some accent stops are also colours in the source. Substitute once so
    # a new stop cannot be mistaken for a second input colour.
    mapping = {old.encode(): new.encode() for old, new in zip(
        (*original.brand, original.bg, original.accent, original.good),
        (*colors.brand, colors.bg, colors.accent, colors.good))}
    if colors.light and filename == 'icon.svg':
        # Bright signal lamp, dark keyline, white face and a solid red bezel.
        svg = svg.replace(b'stroke="#141116"', b'stroke="#060c1c"')
        mapping.update({original.bg.encode(): b'#ffffff', original.accent.encode(): b'#060c1c',
                        original.good.encode(): b'#68d40d'})
    return re.sub(rb'#[0-9a-f]{6}', lambda match: mapping.get(match[0], match[0]), svg)


def brand_icon(colors):
    icon = QIcon()
    glyph = QSvgRenderer(branded_svg('icon.svg', colors))
    for side in (28, 56, 128):
        pix = QPixmap(side, side)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        glyph.render(p)
        p.end()
        icon.addPixmap(pix)
    return icon


def _ink(color, opacity=255):
    ink = QColor(color)
    ink.setAlpha(opacity)
    return ink


def spectrum(colors, width):
    gradient = QLinearGradient(0, 0, width, 0)
    for stop, ink in zip((0, .5, 1), colors.brand):
        gradient.setColorAt(stop, QColor(ink))
    return gradient


def _glow(p, x, y, radius, color, opacity):
    light = QRadialGradient(x, y, radius)
    light.setColorAt(0, _ink(color, opacity))
    light.setColorAt(1, _ink(color, 0))
    p.fillRect(QRectF(x - radius, y - radius, 2 * radius, 2 * radius), light)


def _terminal(p, left, c):
    """Phosphor grid, square routing traces and a stepped signal."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for x in range(int(left // 20) * 20, 228, 20):
        p.fillRect(x, 0, 1, 160, _ink(c.selected, 30))
    for y in range(0, 160, 4):
        p.fillRect(int(left), y, int(229 - left), 1, _ink(c.selected, 28 if y % 20 == 0 else 10))
    for i in range(46):
        x = 215 - (i * 119 + i * i * 13) % (200 - left)
        y = 7 + (i * 23) % 145
        for k in range(5):
            if (i + k * k) % 3:
                p.fillRect(int(x + k * 6), y, 4, 3, _ink(c.brand[i % 3], 50 + i % 5 * 20))
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for side, end in ((-1, left), (1, 228)):
        p.save()
        p.scale(side, 1)
        for i in range(7):
            y = 26 + i * 18
            x = 85 + abs(3 - i) * 24 + (i % 2) * 17
            step = 32 if i < 3 else -32
            path = QPainterPath(QPointF(54, y))
            path.lineTo(x, y)
            path.lineTo(x + 32, y + step)
            path.lineTo(abs(end), y + step)
            p.setPen(QPen(_ink(c.accent, 105 if i % 3 else 185), 1.2))
            p.drawPath(path)
            p.fillRect(QRectF(x - 3, y - 3, 6, 6), QColor(c.brand[i % 3]))
            if i % 3 == 0:
                _glow(p, x, y, 14, c.selected, 178)
        p.restore()

    wave = QPainterPath(QPointF(-61, 80))
    x = -61
    for i in range(1, int((70 - left) / 192) + 2):
        for length, y in ((47, 80), (8, 98), (13, 26), (16, 130), (14, 61), (16, 80), (78, 80)):
            wave.lineTo(x, y)
            x -= length
            wave.lineTo(x, y)
    for width, opacity in ((10, 20), (6, 37), (2, 250)):
        p.setPen(QPen(_ink(c.brand[-1], opacity), width))
        p.drawPath(wave)


def _aero(p, left, c):
    """Layered translucent ribbons and glass network nodes."""
    for i, color in enumerate((c.brand[0], c.brand[1], c.brand[2], c.fg)):
        y = 83 + i * 17
        curve = QPainterPath(QPointF(left, y))
        curve.cubicTo(left * .68, -85 + 46 * i, left * .41, 245 - 26 * i, -44, 82 - 13 * i)
        curve.cubicTo(85, 13 - 17 * i, 145, 44 + 24 * i, 228, 78 + 15 * i)
        glass = QLinearGradient(0, 10, 0, 160)
        glass.setColorAt(0, _ink(color, 135))
        glass.setColorAt(.62, _ink(color, 35))
        glass.setColorAt(1, _ink(color, 0))
        sheet = QPainterPath(curve)
        sheet.lineTo(228, 161)
        sheet.lineTo(left, 161)
        p.fillPath(sheet, glass)
        p.setPen(QPen(_ink(color, 126), 1.6))
        p.drawPath(curve)
    # A second strand links the lens-like nodes in front of the glass.
    points = [QPointF(233 - i * 63, 77 + 42 * sin(i * 1.4) + 12 * sin(i * 2.5))
              for i in range(int((233 - left) / 63) + 2)]
    p.setPen(QPen(_ink(c.fg, 124), 1.2))
    p.drawPolyline(QPolygonF(points))
    for i, point in enumerate(points):
        x, y = point.x(), point.y()
        r = (5, 11, 7, 4, 14, 6, 8)[i % 7]
        main = c.brand[i % 3]
        _glow(p, x, y, r * 2.9, main, 125)
        glass = QRadialGradient(x, y - r * .35, r * 1.4)
        glass.setColorAt(0, QColor(c.fg))
        glass.setColorAt(.38, _ink(main, 135))
        glass.setColorAt(.72, _ink(c.bg, 205))
        glass.setColorAt(1, QColor(main))
        p.setPen(QPen(_ink(c.fg, 209), 1.2))
        p.setBrush(glass)
        p.drawEllipse(point, r, r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_ink(c.fg, 183))
        p.drawEllipse(QPointF(x - r * .14, y - r * .55), r * .6, r * .25)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _vapourwave(p, left, c):
    """A striped sunset over a wireframe horizon and connected peaks."""
    horizon = 106
    x = max(left * .48, -350)
    _glow(p, x, 79, 195, c.brand[0], 134)
    for i in range(85):
        position = QPointF(226 - (i * 233 + i * i * 7.3) % (227 - left), (i * 43) % 95)
        p.setPen(QPen(_ink(c.fg, 85 + (i * 59) % 163), 1.2 + i % 3 * .55,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPoint(position)
    sun = QPainterPath()
    sun.addEllipse(QPointF(x, 70), 53, 53)
    p.save()
    p.setClipPath(sun, Qt.ClipOperation.IntersectClip)
    sunset = QLinearGradient(0, 17, 0, horizon)
    sunset.setColorAt(0, QColor(c.accent))
    sunset.setColorAt(.65, QColor(c.brand[0]))
    sunset.setColorAt(1, QColor(c.brand[1]))
    for y, h in ((17, 34), (53, 7), (62, 6), (71, 6), (81, 5), (91, 4), (101, 3)):
        p.fillRect(QRectF(x - 54, y, 108, h), sunset)
    p.restore()
    for row, color in enumerate((c.brand[1], c.tx)):
        points = []
        for i in range(int((228 - left) / 42) + 2):
            px = 228 - 42 * i
            py = 64 + row * 25 + 19 * sin(i * 2.3 + row) + 12 * cos(i * 1.2 + row)
            # Leave a valley for the sunset at every aspect ratio.
            py = max(py, horizon - 8 - abs(px - x) * .55)
            points.append(QPointF(px, min(horizon, py)))
        path = QPainterPath(points[0])
        for point in points[1:]:
            path.lineTo(point)
        p.setPen(QPen(_ink(color, 202), 1.4))
        p.drawPath(path)
        path.lineTo(points[-1].x(), horizon)
        path.lineTo(228, horizon)
        p.fillPath(path, _ink(c.panel if row == 0 else c.bg, 225))
        for i, point in enumerate(points):
            p.setPen(QPen(_ink(color, 100), 1))
            p.drawLine(point, QPointF(point.x() - 30, horizon))
            if not row and i % 2 == 0:
                _glow(p, point.x(), point.y(), 8, color, 210)
                p.setPen(QPen(_ink(c.fg), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPoint(point)
    p.fillRect(QRectF(left, horizon, 228 - left, 54), QColor(c.bg))
    p.setPen(QPen(_ink(c.brand[0], 150), 1.1))
    for offset in (0, 3, 7, 13, 22, 36, 53):
        p.drawLine(QPointF(left, horizon + offset), QPointF(228, horizon + offset))
    p.setPen(QPen(_ink(c.brand[1], 162), 1))
    for i in range(-int((x - left) / 25) - 1, int((228 - x) / 25) + 2):
        p.drawLine(QPointF(x + i * 25, horizon), QPointF(x + i * 58, 160))


@lru_cache(maxsize=1)
def _city():
    return QImage(str(Path(__file__).with_name('skyline.png')))


def trace_skyline(painter, available, ground):
    """Let the existing waterfront recede into the spare space after the title."""
    h = available.height() - 1  # keep the header rule continuous
    if h < 12 or available.width() < 86:
        return
    city = _city()
    if city.isNull():
        return
    width = min(available.width(), h * 10)
    dest = QRectF(available.right()+1-width, available.top(), width, h)
    # Hold the central spire in view when a long device name or the pinned
    # chart leaves room for only a slice of the skyline.
    span = min(city.width(), width/h*370)
    source = QRectF((city.width()-span)*.59, 278, span, 384)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setOpacity(.52)
    painter.drawImage(dest, city, source)
    painter.setOpacity(1)
    sky = QLinearGradient(dest.topLeft(), dest.bottomLeft())
    for position, opacity in ((0, 255), (.45, 120), (.83, 0), (1, 46)):
        sky.setColorAt(position, _ink(ground, opacity))
    painter.fillRect(dest, sky)
    mist = QLinearGradient(dest.topLeft(), dest.topRight())
    for position, opacity in ((0, 255), (.23, 0), (.84, 0), (1, 255)):
        mist.setColorAt(position, _ink(ground, opacity))
    painter.fillRect(dest, mist)
    painter.restore()


def _skyline(p, w, h, reserved, colors):
    """Keep the skyline between the two white faces, clear of both lockups."""
    p.fillRect(0, 0, w, h, Qt.GlobalColor.white)
    city = _city()
    angle = .58 * h
    a, b = reserved + .035 * h, w - 1.41 * h
    left = max(0., a - 1) if reserved else 0.
    span = max(1., b + angle + 2 - left)
    dest = QRectF(left, 0, span, h)
    if not city.isNull():
        # A wide window reveals more of the waterfront. On a narrow tile,
        # keep the glass spire in view and preserve the horizon.
        source_width = min(city.width(), max(360., span / h * 354.))
        wide = min(1., max(0., (span / h - 6.6) / 4))
        source = QRectF((city.width() - source_width) * .61, 258 + 32 * wide,
                        source_width, 419 - 58 * wide)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(dest, city, source)
    sky = QLinearGradient(0, 0, 0, h * .58)
    sky.setColorAt(0, QColor(0, 44, 189, 156))
    sky.setColorAt(1, QColor(0, 73, 216, 0))
    p.fillRect(dest, sky)
    p.setPen(Qt.PenStyle.NoPen)

    def face(x, limit, color):
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(x, h), QPointF(x + angle, 0),
                                  QPointF(limit + angle, 0), QPointF(limit, h)]))

    if reserved:
        face(-2 * h, a + .24 * h, QColor(209, 239, 255, 104))
        face(-2 * h, a + .115 * h, QColor(215, 239, 255, 205))
        face(-2 * h, a + .04 * h, QColor('#ffffff'))
        face(a + .04 * h, a + .086 * h, QColor('#ff1701'))
    face(b - .16 * h, w + 1, QColor(226, 243, 255, 116))
    face(b - .065 * h, w + 1, QColor(232, 245, 255, 203))
    face(b, w + 1, QColor('#ffffff'))
    QSvgRenderer(branded_svg('icon.svg', colors)).render(p, QRectF(w - .86*h, .16*h, .68*h, .68*h))


def _developer(p, w, h, reserved, c):
    """Charcoal block grid, a tiny editor and a terminal prompt, drawn at any DPI."""
    p.fillRect(0, 0, w, h, QColor(c.bg))
    unit = h / 160
    centre = w - (1.39 if reserved else .64) * h
    left = (reserved - centre) / unit
    outline, panel = QColor(c.ink), QColor(c.panel)
    accent, control = QColor(c.selected), QColor(c.control)
    p.save()
    p.setClipRect(QRectF(reserved, 0, w - reserved, h))
    p.translate(centre, h / 2)
    p.scale(unit, unit)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for row in range(-4, 5):
        for col in range(int(left / 20) - 1, 13):
            k = abs((row + 29) * 97 + col * 7 + row * col * 13)
            # Thin out the grid at the wordmark in discrete steps. Axi
            # uses solid ink and neutral surfaces throughout.
            distance = col * 20 - left
            if abs(col) <= 4 or k % 17 < 3 or distance < 12 or (
                    reserved and distance < 190 and k % 10 > distance / 22):
                continue
            block = QRectF(col * 20 - 8, row * 20 - 8, 16, 16)
            p.fillRect(block.translated(2, 2), outline)
            face = (panel, QColor(c.card), QColor(c.border))[k % 3]
            if k % 29 == 0:
                p.save()
                p.translate(block.center())
                p.rotate(45)
                p.setPen(QPen(accent, 2))
                p.setBrush(panel)
                p.drawRect(QRectF(-5, -5, 10, 10))
                p.restore()
            else:
                p.fillRect(block, face)

    # Scale the editor independently so it fits even on the thumbnail.
    p.save()
    p.translate(-219, 0)
    p.scale(max(.32, min(1., (-left - 236) / 353)), 1)
    editor = QRectF(-353, -57, 353, 112)
    p.fillRect(editor.translated(6, 6), outline)
    p.setPen(QPen(outline, 4))
    p.setBrush(panel)
    p.drawRect(editor)
    p.fillRect(QRectF(-300, -39, 2, 76), QColor(c.border))
    for i, indent in enumerate((0, 22, 44, 22, 0)):
        y = -37 + i * 17
        p.fillRect(QRectF(-329, y, 10, 6), control)
        x = -278 + indent
        for j in range(1 if i == 4 else 3):
            length = 18 + (i * 13 + j * 38) % 75
            ink = accent if j == i % 3 else QColor(c.accent) if j == 1 else control
            p.fillRect(QRectF(x, y, length, 6), ink)
            x += length + 9
    p.restore()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(accent, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
    p.drawPolyline([QPointF(-180, -18), QPointF(-160, 2), QPointF(-180, 22)])
    p.drawLine(-149, 22, -120, 22)
    p.fillRect(QRectF(-66, -66, 142, 142), outline)
    p.setPen(QPen(accent, 3))
    p.setBrush(panel)
    p.drawRect(QRectF(-71, -71, 142, 142))
    QSvgRenderer(branded_svg('icon.svg', c)).render(p, QRectF(-57, -57, 114, 114))
    p.restore()


def banner_art(size, ratio, theme, colors, network, reserved=0):
    """Paint at the target pixel density. Keep the badge round as the window widens."""
    pix = QPixmap(size * ratio)
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    if pix.isNull():
        return pix
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    width, height = size.width(), size.height()
    if theme in ('Skyline', 'The Developer'):
        draw = _skyline if theme == 'Skyline' else _developer
        draw(p, width, height, reserved, colors)
        p.end()
        return pix
    scale = height / 160
    centre = width - 228 * scale
    left = min(-80., (reserved - centre) / scale)
    p.save()
    p.translate(centre, 0)
    p.scale(scale, scale)
    if theme in ('Dark', 'Graphite'):
        span = min(228 - left, 1180)
        network.render(p, QRectF(228 - span, 0, span, 160))
        if colors.selected != appearance('Dark', 'Pink').selected:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            tint = spectrum(colors, 228)
            tint.setStart(left, 0)
            p.fillRect(QRectF(left, 0, 228 - left, 160), tint)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    p.restore()
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOver)
    bg = QLinearGradient(0, height, width, 0)
    bg.setColorAt(0, QColor(colors.bg))
    bg.setColorAt(.22, QColor(colors.bg))
    bg.setColorAt(1, QColor(colors.card))
    p.fillRect(QRectF(0, 0, width, height), bg)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    p.save()
    p.setClipRect(QRectF(reserved, 0, width - reserved, height))
    p.translate(centre, 0)
    p.scale(scale, scale)
    _glow(p, 0, 80, 230, colors.brand[1], 65)
    if theme == 'Retro Terminal':
        _terminal(p, left, colors)
    elif theme == 'Aero':
        _aero(p, left, colors)
    elif theme == 'Vapourwave':
        _vapourwave(p, left, colors)
    _glow(p, 0, 80, 92, colors.bg, 230)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for radius, opacity in ((68, 165), (75, 80), (101, 58)):
        p.setPen(QPen(_ink(colors.brand[-1], opacity), 1.2))
        p.drawEllipse(QPointF(0, 80), radius, radius)
    p.setPen(QPen(QColor(colors.brand[-1]), 2.4))
    for angle in (-20, 160):
        p.drawArc(QRectF(-68, 12, 136, 136), angle * 16, 47 * 16)
    QSvgRenderer(branded_svg('icon.svg', colors)).render(p, QRectF(-57, 23, 114, 114))
    p.restore()
    if reserved:
        fade = QLinearGradient(reserved, 0, reserved + min(270, (width - reserved) * .4), 0)
        fade.setColorAt(0, QColor(colors.bg))
        fade.setColorAt(1, _ink(colors.bg, 0))
        p.fillRect(QRectF(0, 0, width, height), fade)
    p.end()
    return pix
