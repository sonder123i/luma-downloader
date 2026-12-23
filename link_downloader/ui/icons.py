"""Vector icons drawn with QPainter so the app ships without image assets.

Every glyph is described on a 24x24 grid and scaled to the requested size with
the current device pixel ratio, which keeps the icons crisp on high-DPI
screens and lets the theme decide the stroke colour.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QTransform
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

GRID = 24.0


def _line(path: QPainterPath, *points) -> None:
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)


def _draw(name: str, path: QPainterPath) -> None:
    if name == "link":
        chain = QPainterPath()
        chain.addRoundedRect(QRectF(2.0, 9.2, 9.4, 5.6), 2.8, 2.8)
        chain.addRoundedRect(QRectF(12.6, 9.2, 9.4, 5.6), 2.8, 2.8)
        rotate = QTransform()
        rotate.translate(12.0, 12.0)
        rotate.rotate(-42.0)
        rotate.translate(-12.0, -12.0)
        path.addPath(rotate.map(chain))
    elif name == "video":
        path.addRoundedRect(QRectF(3, 4.6, 18, 14.8), 3.4, 3.4)
        path.moveTo(10.2, 8.4)
        path.lineTo(16.2, 12.0)
        path.lineTo(10.2, 15.6)
        path.closeSubpath()
    elif name == "cloud":
        path.moveTo(7.0, 18.0)
        path.cubicTo(3.4, 18.0, 3.0, 12.6, 6.6, 11.8)
        path.cubicTo(6.9, 7.6, 12.6, 6.2, 15.2, 9.6)
        path.cubicTo(19.6, 9.2, 21.4, 15.4, 18.0, 18.0)
        path.closeSubpath()
    elif name == "queue":
        for y in (7.0, 12.0, 17.0):
            _line(path, (4.0, y), (20.0, y))
    elif name == "history":
        path.addEllipse(QRectF(3.6, 3.6, 16.8, 16.8))
        _line(path, (12.0, 7.4), (12.0, 12.2), (16.2, 14.4))
    elif name == "settings":
        path.addEllipse(QRectF(9.2, 9.2, 5.6, 5.6))
        path.addEllipse(QRectF(5.4, 5.4, 13.2, 13.2))
        for angle in range(0, 360, 45):
            rad = math.radians(angle)
            inner, outer = 8.0, 10.8
            path.moveTo(12 + inner * math.cos(rad), 12 + inner * math.sin(rad))
            path.lineTo(12 + outer * math.cos(rad), 12 + outer * math.sin(rad))
    elif name == "sun":
        path.addEllipse(QRectF(8.0, 8.0, 8.0, 8.0))
        for start, end in (((12.0, 2.4), (12.0, 4.4)), ((12.0, 19.6), (12.0, 21.6)),
                           ((2.4, 12.0), (4.4, 12.0)), ((19.6, 12.0), (21.6, 12.0)),
                           ((4.9, 4.9), (6.3, 6.3)), ((17.7, 17.7), (19.1, 19.1)),
                           ((17.7, 6.3), (19.1, 4.9)), ((4.9, 19.1), (6.3, 17.7))):
            _line(path, start, end)
    elif name == "moon":
        path.moveTo(20.0, 14.4)
        path.arcTo(QRectF(5.2, 3.2, 16.8, 16.8), 40, 200)
        path.cubicTo(10.6, 17.4, 12.4, 9.2, 20.0, 14.4)
    elif name == "folder":
        path.moveTo(3.4, 7.4)
        path.lineTo(9.0, 7.4)
        path.lineTo(10.8, 9.4)
        path.lineTo(20.6, 9.4)
        path.lineTo(20.6, 18.0)
        path.lineTo(3.4, 18.0)
        path.closeSubpath()
    elif name == "search":
        path.addEllipse(QRectF(4.4, 4.4, 10.4, 10.4))
        _line(path, (14.2, 14.2), (19.6, 19.6))
    elif name == "download":
        _line(path, (12.0, 4.0), (12.0, 14.6))
        _line(path, (7.8, 10.6), (12.0, 14.8), (16.2, 10.6))
        _line(path, (4.6, 19.2), (19.4, 19.2))
    elif name == "check":
        _line(path, (5.2, 12.6), (10.0, 17.2), (18.8, 6.8))
    elif name == "warning":
        _line(path, (12.0, 4.0), (21.0, 19.4), (3.0, 19.4), (12.0, 4.0))
        _line(path, (12.0, 9.4), (12.0, 13.8))
        path.addEllipse(QRectF(11.2, 15.8, 1.6, 1.6))
    elif name == "info":
        path.addEllipse(QRectF(4.0, 4.0, 16.0, 16.0))
        _line(path, (12.0, 11.0), (12.0, 16.2))
        path.addEllipse(QRectF(11.2, 7.6, 1.6, 1.6))
    elif name == "close":
        _line(path, (6.4, 6.4), (17.6, 17.6))
        _line(path, (17.6, 6.4), (6.4, 17.6))
    elif name == "tray":
        _line(path, (3.4, 14.4), (8.2, 14.4), (9.6, 16.8), (14.4, 16.8), (15.8, 14.4), (20.6, 14.4))
        path.addRoundedRect(QRectF(3.4, 5.0, 17.2, 14.0), 3.0, 3.0)
    elif name == "keyboard":
        path.addRoundedRect(QRectF(2.6, 6.4, 18.8, 11.2), 2.6, 2.6)
        for x in (6.0, 9.4, 12.8, 16.2):
            _line(path, (x, 10.0), (x + 1.2, 10.0))
        _line(path, (7.6, 14.2), (16.4, 14.2))
    elif name == "clipboard":
        path.addRoundedRect(QRectF(5.0, 4.8, 14.0, 15.6), 2.6, 2.6)
        path.addRoundedRect(QRectF(8.6, 2.8, 6.8, 3.6), 1.6, 1.6)
        _line(path, (8.6, 12.0), (15.4, 12.0))
        _line(path, (8.6, 15.6), (13.4, 15.6))
    elif name == "file":
        path.moveTo(6.0, 3.6)
        path.lineTo(13.6, 3.6)
        path.lineTo(18.0, 8.0)
        path.lineTo(18.0, 20.4)
        path.lineTo(6.0, 20.4)
        path.closeSubpath()
        _line(path, (13.4, 3.8), (13.4, 8.2), (17.8, 8.2))
    elif name == "refresh":
        path.arcMoveTo(QRectF(4.4, 4.4, 15.2, 15.2), 40)
        path.arcTo(QRectF(4.4, 4.4, 15.2, 15.2), 40, 280)
        _line(path, (16.6, 3.4), (18.2, 7.4), (14.2, 8.4))
    elif name == "play":
        _line(path, (8.4, 5.6), (18.0, 12.0), (8.4, 18.4), (8.4, 5.6))
    elif name == "chevron-right":
        _line(path, (9.6, 5.6), (16.0, 12.0), (9.6, 18.4))
    elif name == "plus":
        _line(path, (12.0, 5.4), (12.0, 18.6))
        _line(path, (5.4, 12.0), (18.6, 12.0))
    elif name == "open":
        path.addRoundedRect(QRectF(3.6, 8.4, 12.0, 11.0), 2.4, 2.4)
        _line(path, (9.6, 3.6), (20.4, 3.6), (20.4, 14.4))
        _line(path, (20.0, 4.0), (12.4, 11.6))
    elif name == "globe":
        path.addEllipse(QRectF(3.8, 3.8, 16.4, 16.4))
        _line(path, (4.0, 12.0), (20.0, 12.0))
        path.arcMoveTo(QRectF(8.4, 3.8, 7.2, 16.4), 90)
        path.arcTo(QRectF(8.4, 3.8, 7.2, 16.4), 90, 180)
    elif name == "contrast":
        path.addEllipse(QRectF(3.8, 3.8, 16.4, 16.4))
        half = QPainterPath()
        half.moveTo(12.0, 3.8)
        half.arcTo(QRectF(3.8, 3.8, 16.4, 16.4), 90, -180)
        half.closeSubpath()
        path.addPath(half)
    elif name == "pause":
        _line(path, (9.0, 5.6), (9.0, 18.4))
        _line(path, (15.0, 5.6), (15.0, 18.4))
    elif name == "filter":
        _line(path, (4.0, 6.4), (20.0, 6.4), (13.4, 13.2), (13.4, 19.0), (10.6, 17.0), (10.6, 13.2), (4.0, 6.4))
    elif name == "sparkle":
        path.moveTo(12.0, 2.4)
        path.quadTo(12.8, 11.2, 21.6, 12.0)
        path.quadTo(12.8, 12.8, 12.0, 21.6)
        path.quadTo(11.2, 12.8, 2.4, 12.0)
        path.quadTo(11.2, 11.2, 12.0, 2.4)
        path.closeSubpath()
    elif name == "sparkles":
        path.moveTo(10.0, 4.2)
        path.quadTo(10.6, 11.4, 17.8, 12.0)
        path.quadTo(10.6, 12.6, 10.0, 19.8)
        path.quadTo(9.4, 12.6, 2.2, 12.0)
        path.quadTo(9.4, 11.4, 10.0, 4.2)
        path.closeSubpath()
        path.moveTo(18.6, 3.0)
        path.quadTo(19.0, 6.0, 22.0, 6.4)
        path.quadTo(19.0, 6.8, 18.6, 9.8)
        path.quadTo(18.2, 6.8, 15.2, 6.4)
        path.quadTo(18.2, 6.0, 18.6, 3.0)
        path.closeSubpath()
    elif name == "sidebar-toggle":
        path.addRoundedRect(QRectF(3.2, 4.6, 17.6, 14.8), 3.2, 3.2)
        _line(path, (8.8, 5.0), (8.8, 19.0))
    else:
        path.addEllipse(QRectF(6.0, 6.0, 12.0, 12.0))


def pixmap(name: str, color: str, size: int = 20, ratio: float = 1.0) -> QPixmap:
    """Render one glyph at the given logical size and device pixel ratio."""
    real = max(1, int(round(size * ratio)))
    canvas = QPixmap(real, real)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(real / GRID, real / GRID)
    pen = QPen(QColor(color))
    pen.setWidthF(1.9)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    _draw(name, path)
    painter.drawPath(path)
    painter.end()
    canvas.setDevicePixelRatio(ratio)
    return canvas


def icon(name: str, color: str, size: int = 20, *, checked: str | None = None,
         disabled: str | None = None) -> QIcon:
    """Return an icon using `color`, optionally another colour when checked."""
    result = QIcon()
    for ratio in (1.0, 1.5, 2.0, 3.0):
        result.addPixmap(
            pixmap(name, color, size, ratio), QIcon.Mode.Normal, QIcon.State.Off
        )
        if checked:
            result.addPixmap(
                pixmap(name, checked, size, ratio), QIcon.Mode.Normal, QIcon.State.On
            )
        if disabled:
            result.addPixmap(
                pixmap(name, disabled, size, ratio), QIcon.Mode.Disabled, QIcon.State.Off
            )
    return result


def icon_from_tokens(name: str, palette, *, active: bool = False, size: int = 20) -> QIcon:
    """Icon tinted from a theme palette, highlighting the checked state."""
    color = palette.accent if active else palette.text_muted
    return icon(name, color, size, checked=palette.accent, disabled=palette.text_faint)
