"""Cover thumbnail that letterboxes instead of cropping the subject.

Painting is deliberately local: the widget never touches the network, never
keeps a URL, and never resizes the source image. A vertical clip stays fully
visible inside a horizontal slot, and a failed cover only changes the
placeholder, not the surrounding card.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import theme as theme_module
from .icons import pixmap as icon_pixmap

PLACEHOLDER_TEXT = {
    "loading": "封面加载中…",
    "empty": "暂无封面",
    "failed": "封面不可用",
}

PLACEHOLDER_GLYPH = {
    "loading": "refresh",
    "empty": "video",
    "failed": "warning",
}


class CoverView(QWidget):
    """Rounded cover slot with explicit loading, empty and failed states."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._image = QImage()
        self._state = "empty"
        self._palette = theme_module.LIGHT
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("封面")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    # -- state ---------------------------------------------------------
    def set_palette(self, palette) -> None:
        self._palette = palette
        self.update()

    def set_state(self, state: str) -> None:
        if state not in ("empty", "loading", "ready", "failed"):
            state = "empty"
        self._state = state
        if state != "ready":
            self._image = QImage()
        self.setAccessibleName(PLACEHOLDER_TEXT.get(state, "封面"))
        self.update()

    def set_image(self, image: QImage | None) -> None:
        if image is None or image.isNull():
            self._image = QImage()
            self._state = "empty"
        else:
            self._image = image
            self._state = "ready"
        self.setAccessibleName("视频封面" if self._state == "ready" else PLACEHOLDER_TEXT.get(self._state, "封面"))
        self.update()

    def image(self) -> QImage:
        return self._image

    def state(self) -> str:
        return self._state

    def placeholder_text(self) -> str:
        return "" if self._state == "ready" else PLACEHOLDER_TEXT.get(self._state, "")

    # -- geometry ------------------------------------------------------
    def content_rect(self) -> QRectF:
        """Where the image is drawn: full width/height minus letterboxing."""
        area = QRectF(self.rect())
        if self._image.isNull():
            return area
        iw, ih = self._image.width(), self._image.height()
        if iw <= 0 or ih <= 0 or area.width() <= 0 or area.height() <= 0:
            return area
        scale = min(area.width() / iw, area.height() / ih)
        width, height = iw * scale, ih * scale
        return QRectF(
            area.x() + (area.width() - width) / 2.0,
            area.y() + (area.height() - height) / 2.0,
            width,
            height,
        )

    # -- painting ------------------------------------------------------
    def paintEvent(self, event):  # noqa: N802 - Qt naming
        palette = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(frame, 8.0, 8.0)
        painter.setClipPath(path)
        painter.fillRect(self.rect(), QColor(palette.bg_alt))
        if not self._image.isNull():
            painter.drawImage(self.content_rect(), self._image)
        else:
            self._paint_placeholder(painter, palette)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(palette.border), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def _paint_placeholder(self, painter: QPainter, palette) -> None:
        glyph = PLACEHOLDER_GLYPH.get(self._state, "video")
        size = 22 if self.width() >= 120 else 16
        canvas = icon_pixmap(glyph, palette.text_faint, size)
        text = self.placeholder_text()
        show_text = bool(text) and self.width() >= 120 and self.height() >= 64
        offset = 8 if show_text else 0
        x = (self.width() - canvas.width()) // 2
        y = (self.height() - canvas.height()) // 2 - offset
        painter.drawPixmap(x, y, canvas)
        if show_text:
            painter.setPen(QColor(palette.text_faint))
            font = painter.font()
            font.setPixelSize(11)
            painter.setFont(font)
            painter.drawText(
                QRectF(4, self.height() / 2 + 6, self.width() - 8, 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
