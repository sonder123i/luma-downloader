"""Gallery picker: a virtualised, checkable grid for mixed-media posts.

Rows are painted instead of turned into widgets, so 1 and 2000 items cost the
same handful of Qt objects. Everything the widget reports is keyed by the
controller's stable ``GalleryRow.uid``; thumbnails and selection never travel
by row index, which keeps late or reordered results from landing on the wrong
card. The widget only emits intents: it never requests a URL, downloads an
original image, opens a file or touches the clipboard.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme as theme_module
from .gallery_picker_model import (
    KINDS,
    KIND_LABELS,
    GalleryRow,
    GallerySelection,
    normalize_rows,
)
from .media_card_format import format_duration, format_size

CELL_MIN_W = 158
CELL_H = 152
GAP = 10
PADDING = 8
THUMB_H = 88
ZOOM_W = 36
ZOOM_H = 18
BUFFER_ROWS = 1

KIND_COLORS = {
    "image": ("#2f6fed", "#e6eeff"),
    "live": ("#a855c7", "#f3e6fa"),
    "video": ("#0e8a78", "#dff4ef"),
    "audio": ("#a4701c", "#f9edd6"),
}

THUMB_TEXT = {
    "empty": "待载入缩略图",
    "loading": "缩略图加载中…",
    "failed": "缩略图失败",
}


def letterbox_rect(image: QImage | None, area: QRectF) -> QRectF:
    """Contain the image inside ``area`` without stretching or cropping."""
    if image is None or image.isNull() or area.width() <= 0 or area.height() <= 0:
        return area
    iw, ih = image.width(), image.height()
    if iw <= 0 or ih <= 0:
        return area
    scale = min(area.width() / iw, area.height() / ih)
    width, height = iw * scale, ih * scale
    return QRectF(
        area.x() + (area.width() - width) / 2.0,
        area.y() + (area.height() - height) / 2.0,
        width,
        height,
    )


class _GalleryView(QAbstractScrollArea):
    """Painted adaptive grid with hit-tested select and zoom targets."""

    toggle_requested = Signal(str)
    preview_requested = Signal(str, int)

    def __init__(self, model: GallerySelection, parent=None):
        super().__init__(parent)
        self._model = model
        self._rows: tuple[GalleryRow, ...] = ()
        self._palette = theme_module.LIGHT
        self._revision = 0
        self._current = -1
        self._hover = -1
        self._columns = 1
        self._cell_width = CELL_MIN_W
        self._content_rows = 0
        self._images: dict[str, QImage] = {}
        self._states: dict[str, str] = {}
        self._requested: set[str] = set()
        self._font_kind = QFont(self.font())
        self._font_title = QFont(self.font())
        self._font_meta = QFont(self.font())

        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("图文媒体网格")
        self.setAccessibleDescription(
            "方向键移动，空格勾选，回车预览；点方框勾选，点放大或使用双击预览"
        )
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self._sync_fonts()

    # -- data ----------------------------------------------------------
    def sync(self, reset: bool = False) -> None:
        self._rows = self._model.filtered_rows()
        if reset:
            self.verticalScrollBar().setValue(0)
            self._current = 0 if self._rows else -1
        elif self._rows:
            self._current = max(0, min(self._current, len(self._rows) - 1))
        else:
            self._current = -1
        self._hover = -1
        self._update_metrics()
        self.viewport().update()

    def set_revision(self, revision: int) -> None:
        self._revision = revision

    def refresh(self, palette) -> None:
        self._palette = palette
        self._sync_fonts()
        self.viewport().update()

    def _sync_fonts(self) -> None:
        self._font_kind = QFont(self.font())
        self._font_kind.setPixelSize(11)
        self._font_kind.setWeight(QFont.Weight.DemiBold)
        self._font_title = QFont(self.font())
        self._font_title.setPixelSize(12)
        self._font_meta = QFont(self.font())
        self._font_meta.setPixelSize(11)

    # -- thumbnails ----------------------------------------------------
    def reset_thumbnails(self) -> None:
        """Drop every image and pending request when the batch changes."""
        self._images.clear()
        self._states.clear()
        self._requested.clear()

    def prune_thumbnails(self, uids: set[str]) -> None:
        for uid in list(self._images):
            if uid not in uids:
                self._images.pop(uid, None)
                self._states.pop(uid, None)
                self._requested.discard(uid)
        for uid in list(self._states):
            if uid not in uids:
                self._states.pop(uid, None)
                self._requested.discard(uid)

    def set_thumbnail(self, uid: str, image: QImage) -> None:
        if image is None or image.isNull():
            self._images.pop(uid, None)
            self._states[uid] = "failed"
        else:
            self._images[uid] = image
            self._states[uid] = "ready"
        self.viewport().update()

    def thumbnail_state(self, uid: str) -> str:
        return self._states.get(uid, "empty")

    def image(self, uid: str) -> QImage | None:
        return self._images.get(uid)

    def cached_uids(self) -> tuple[str, ...]:
        return tuple(self._images)

    def request_visible(self) -> None:
        """Request visible plus one buffered row, deduplicated per revision.

        Audio never asks for a picture. A uid is requested at most once in a
        revision, and a failed thumbnail is never retried automatically.
        """
        if not self._rows:
            return
        first, last = self.visible_slice()
        if first < 0 or last < first:
            return
        start = max(0, first - self._columns * BUFFER_ROWS)
        end = min(len(self._rows) - 1, last + self._columns * BUFFER_ROWS)
        wanted: list[str] = []
        for index in range(start, end + 1):
            row = self._rows[index]
            if row.kind == "audio" or row.uid in self._requested:
                continue
            if self._states.get(row.uid) in ("ready", "failed"):
                continue
            self._requested.add(row.uid)
            self._states[row.uid] = "loading"
            wanted.append(row.uid)
        if wanted:
            self.preview_thumbnails_requested.emit(self._revision, tuple(wanted))

    # Kept as a separate name so the public widget signal can stay concise.
    preview_thumbnails_requested = Signal(int, object)

    # -- geometry ------------------------------------------------------
    def _update_metrics(self) -> None:
        width = max(120, self.viewport().width())
        self._columns = max(
            1, (width - PADDING * 2 + GAP) // (CELL_MIN_W + GAP)
        )
        self._cell_width = max(
            96, (width - PADDING * 2 - GAP * (self._columns - 1)) // self._columns
        )
        self._content_rows = (len(self._rows) + self._columns - 1) // self._columns
        content = PADDING * 2 + self._content_rows * CELL_H
        if self._content_rows > 1:
            content += (self._content_rows - 1) * GAP
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, content - self.viewport().height()))
        bar.setPageStep(max(1, self.viewport().height()))
        bar.setSingleStep(CELL_H)

    def visible_slice(self) -> tuple[int, int]:
        if not self._rows:
            return (0, -1)
        scroll = self.verticalScrollBar().value()
        height = self.viewport().height()
        stride = CELL_H + GAP
        first_row = max(0, (scroll - PADDING) // stride)
        last_row = min(
            self._content_rows - 1, (scroll + height - PADDING) // stride
        )
        if last_row < first_row:
            return (0, -1)
        first = first_row * self._columns
        last = min(len(self._rows) - 1, (last_row + 1) * self._columns - 1)
        return (first, last)

    def row_rect(self, index: int) -> QRect:
        if not 0 <= index < len(self._rows):
            return QRect()
        row, column = divmod(index, self._columns)
        stride = CELL_H + GAP
        x = PADDING + column * (self._cell_width + GAP)
        y = PADDING + row * stride - self.verticalScrollBar().value()
        return QRect(x, y, self._cell_width, CELL_H)

    def index_at(self, point) -> int:
        if not self._rows:
            return -1
        x = point.x() - PADDING
        y = point.y() + self.verticalScrollBar().value() - PADDING
        if x < 0 or y < 0:
            return -1
        stride = CELL_H + GAP
        row = y // stride
        if y - row * stride > CELL_H or row >= self._content_rows:
            return -1
        column = x // (self._cell_width + GAP)
        if column >= self._columns:
            return -1
        index = row * self._columns + column
        return index if 0 <= index < len(self._rows) else -1

    @staticmethod
    def _select_rect(cell: QRect) -> QRect:
        return QRect(cell.left() + 8, cell.bottom() - 25, 16, 16)

    @staticmethod
    def _thumb_rect(cell: QRect) -> QRect:
        return QRect(cell.left() + 8, cell.top() + 8, cell.width() - 16, THUMB_H)

    @staticmethod
    def _zoom_rect(thumb: QRect) -> QRect:
        return QRect(thumb.right() - ZOOM_W - 6, thumb.bottom() - ZOOM_H - 4,
                     ZOOM_W, ZOOM_H)

    def _ensure_visible(self, index: int) -> None:
        if not self._rows:
            return
        cell = self.row_rect(index)
        bar = self.verticalScrollBar()
        if cell.top() < 0:
            bar.setValue(max(0, bar.value() + cell.top() - PADDING))
        elif cell.bottom() > self.viewport().height():
            bar.setValue(min(bar.maximum(), bar.value() + cell.bottom()
                             - self.viewport().height() + PADDING))
        self._request_after_scroll()

    def _request_after_scroll(self) -> None:
        self.request_visible()

    def _on_scroll(self, _value: int) -> None:
        self._hover = -1
        self.viewport().update()
        self.request_visible()

    # -- inspection ----------------------------------------------------
    def row_count(self) -> int:
        return len(self._rows)

    def current_index(self) -> int:
        return self._current

    def set_current(self, index: int) -> None:
        if not self._rows:
            self._current = -1
            return
        self._current = max(0, min(len(self._rows) - 1, int(index)))
        self._ensure_visible(self._current)
        self.viewport().update()

    def current_row(self) -> GalleryRow | None:
        if 0 <= self._current < len(self._rows):
            return self._rows[self._current]
        return None

    # -- painting ------------------------------------------------------
    def paintEvent(self, event):  # noqa: N802 - Qt naming
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        palette = self._palette
        area = self.viewport().rect()
        painter.fillRect(area, QColor(palette.surface))
        if not self._rows:
            painter.setPen(QColor(palette.text_muted))
            painter.setFont(self._font_title)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "没有符合条件的媒体")
            self._draw_border(painter, area)
            return
        first, last = self.visible_slice()
        for index in range(first, last + 1):
            self._paint_card(painter, index, self._rows[index])
        self._draw_border(painter, area)

    def _draw_border(self, painter: QPainter, area: QRect) -> None:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(self._palette.border), 1))
        painter.drawRoundedRect(QRectF(area).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)

    def _paint_card(self, painter: QPainter, index: int, row: GalleryRow) -> None:
        palette = self._palette
        cell = self.row_rect(index)
        checked = self._model.is_checked(row.uid)
        disabled = not row.selectable

        fill = None
        if checked:
            fill = palette.accent_soft
        elif index == self._hover:
            fill = palette.surface_hover
        if fill is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(QRectF(cell), 8, 8)
        border_color = palette.accent if checked else palette.border
        painter.setPen(QPen(QColor(border_color), 1.5 if checked else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(cell).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

        thumb = self._thumb_rect(cell)
        self._paint_thumbnail(painter, thumb, row)
        self._paint_zoom(painter, thumb, row)
        self._paint_checkbox(painter, cell, row, checked)
        self._paint_text(painter, cell, thumb, row, disabled)

        if self.hasFocus() and index == self._current:
            painter.setPen(QPen(QColor(palette.accent), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(cell).adjusted(0.75, 0.75, -0.75, -0.75), 8, 8)

    def _paint_thumbnail(self, painter: QPainter, thumb: QRect, row: GalleryRow) -> None:
        palette = self._palette
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.bg_alt))
        painter.drawRoundedRect(QRectF(thumb), 6, 6)

        state = self._states.get(row.uid, "empty")
        image = self._images.get(row.uid)
        if row.kind == "audio":
            self._paint_audio_placeholder(painter, thumb, palette)
        elif image is not None and not image.isNull():
            painter.drawImage(letterbox_rect(image, QRectF(thumb)), image)
        else:
            self._paint_thumb_placeholder(painter, thumb, state, palette)

        ink, soft = KIND_COLORS[row.kind]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ink))
        badge = QRect(thumb.left() + 4, thumb.top() + 4, 30, 16)
        painter.drawRoundedRect(QRectF(badge), 5, 5)
        painter.setFont(self._font_kind)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(QRectF(badge), Qt.AlignmentFlag.AlignCenter, KIND_LABELS[row.kind])

        painter.setFont(self._font_meta)
        painter.setPen(QColor(palette.text_muted))
        painter.drawText(
            QRectF(thumb.right() - 38, thumb.top() + 4, 34, 16),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"#{row.number}",
        )
        if row.kind == "video":
            duration = format_duration(row.duration_ms) or "时长未知"
            label_rect = QRect(thumb.left() + 4, thumb.bottom() - 20,
                               min(64, thumb.width() - 8), 16)
            painter.setBrush(QColor(palette.surface))
            painter.drawRoundedRect(QRectF(label_rect), 5, 5)
            painter.setPen(QColor(palette.text))
            painter.drawText(QRectF(label_rect), Qt.AlignmentFlag.AlignCenter, duration)

    def _paint_thumb_placeholder(self, painter, thumb: QRect, state: str, palette) -> None:
        text = THUMB_TEXT.get(state, THUMB_TEXT["empty"])
        painter.setFont(self._font_meta)
        painter.setPen(QColor(palette.text_faint))
        painter.drawText(QRectF(thumb), Qt.AlignmentFlag.AlignCenter, text)

    def _paint_audio_placeholder(self, painter, thumb: QRect, palette) -> None:
        center = thumb.center()
        painter.setBrush(QColor(KIND_COLORS["audio"][1]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(center.x(), center.y()), 20, 20)
        painter.setFont(self._font_title)
        painter.setPen(QColor(KIND_COLORS["audio"][0]))
        painter.drawText(QRectF(thumb), Qt.AlignmentFlag.AlignCenter, "音频")
        painter.setFont(self._font_meta)
        painter.setPen(QColor(palette.text_faint))
        painter.drawText(
            QRectF(thumb.left(), thumb.bottom() - 18, thumb.width(), 14),
            Qt.AlignmentFlag.AlignCenter, "不索取缩略图",
        )

    def _paint_zoom(self, painter: QPainter, thumb: QRect, row: GalleryRow) -> None:
        rect = self._zoom_rect(thumb)
        palette = self._palette
        painter.setBrush(QColor(palette.surface))
        painter.setPen(QPen(QColor(palette.border_strong), 1))
        painter.drawRoundedRect(QRectF(rect), 5, 5)
        painter.setFont(self._font_meta)
        painter.setPen(QColor(palette.accent if row.kind != "audio" else palette.text_faint))
        painter.drawText(QRectF(rect), Qt.AlignmentFlag.AlignCenter, "放大")

    def _paint_checkbox(self, painter: QPainter, cell: QRect,
                        row: GalleryRow, checked: bool) -> None:
        palette = self._palette
        box = QRectF(self._select_rect(cell))
        painter.setBrush(QColor(palette.accent) if checked else Qt.BrushStyle.NoBrush)
        border = palette.border if not row.selectable else (
            palette.accent if checked else palette.border_strong
        )
        painter.setPen(QPen(QColor(border), 1))
        painter.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        if checked:
            tick = QPen(QColor(palette.accent_text), 2.0)
            tick.setCapStyle(Qt.PenCapStyle.RoundCap)
            tick.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(tick)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline([
                box.topLeft() + QPointF(3.5, 8.0),
                box.topLeft() + QPointF(6.5, 11.0),
                box.topLeft() + QPointF(12.0, 4.5),
            ])

    def _paint_text(self, painter: QPainter, cell: QRect, thumb: QRect,
                    row: GalleryRow, disabled: bool) -> None:
        palette = self._palette
        text_top = thumb.bottom() + 6
        painter.setFont(self._font_title)
        metrics = painter.fontMetrics()
        left = cell.left() + 30
        available = max(20, cell.right() - 8 - left)
        shown = metrics.elidedText(row.title or "未命名", Qt.TextElideMode.ElideRight,
                                   available)
        painter.setPen(QColor(palette.text_faint if disabled else palette.text))
        painter.drawText(QRect(left, text_top, available, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         shown)
        if disabled:
            painter.setFont(self._font_meta)
            reason = f"禁选：{row.reason.strip() or '原因未说明'}"
            shown_reason = painter.fontMetrics().elidedText(
                reason, Qt.TextElideMode.ElideRight, available
            )
            painter.setPen(QColor(palette.danger))
            painter.drawText(QRect(left, text_top + 18, available, 16),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             shown_reason)

    # -- input ---------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent):  # noqa: N802 - Qt naming
        if not self._rows:
            super().keyPressEvent(event)
            return
        key = event.key()
        columns = self._columns
        page = max(columns, columns * (self.viewport().height() // CELL_H))
        if key == Qt.Key.Key_Space:
            row = self.current_row()
            if row is not None and row.selectable:
                self.toggle_requested.emit(row.uid)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            row = self.current_row()
            if row is not None:
                self.preview_requested.emit(row.uid, self._revision)
            event.accept()  # never let a QDialog default button submit
            return
        if key == Qt.Key.Key_Left:
            self.set_current(self._current - 1)
        elif key == Qt.Key.Key_Right:
            self.set_current(self._current + 1)
        elif key == Qt.Key.Key_Up:
            self.set_current(self._current - columns)
        elif key == Qt.Key.Key_Down:
            self.set_current(self._current + columns)
        elif key == Qt.Key.Key_PageDown:
            self.set_current(self._current + page)
        elif key == Qt.Key.Key_PageUp:
            self.set_current(self._current - page)
        elif key == Qt.Key.Key_Home:
            self.set_current(0)
        elif key == Qt.Key.Key_End:
            self.set_current(len(self._rows) - 1)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def mousePressEvent(self, event):  # noqa: N802 - Qt naming
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        point = event.position().toPoint()
        index = self.index_at(point)
        if index < 0:
            super().mousePressEvent(event)
            return
        self.set_current(index)
        row = self._rows[index]
        cell = self.row_rect(index)
        thumb = self._thumb_rect(cell)
        if self._select_rect(cell).contains(point):
            self.toggle_requested.emit(row.uid)
        elif self._zoom_rect(thumb).contains(point):
            self.preview_requested.emit(row.uid, self._revision)
        event.accept()

    def mouseDoubleClickEvent(self, event):  # noqa: N802 - Qt naming
        point = event.position().toPoint()
        index = self.index_at(point)
        if index >= 0:
            cell = self.row_rect(index)
            if not self._select_rect(cell).contains(point):
                row = self._rows[index]
                self.preview_requested.emit(row.uid, self._revision)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt naming
        point = event.position().toPoint()
        index = self.index_at(point)
        if index != self._hover:
            self._hover = index
            self.viewport().update()
        if 0 <= index < len(self._rows):
            row = self._rows[index]
            text = f"{row.number}. {row.title}"
            if row.reason.strip():
                text += f"\n禁选原因：{row.reason.strip()}"
            state = self._states.get(row.uid, "empty")
            if state in THUMB_TEXT:
                text += f"\n{THUMB_TEXT[state]}"
            self.viewport().setToolTip(text)
        else:
            self.viewport().setToolTip("")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt naming
        if self._hover != -1:
            self._hover = -1
            self.viewport().update()
        super().leaveEvent(event)

    def resizeEvent(self, event):  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._update_metrics()
        self.viewport().update()
        self.request_visible()


class GalleryPicker(QWidget):
    """Checkable mixed-media grid with filters, totals and thumbnail intents."""

    selection_changed = Signal(object)
    visible_requested = Signal(int, object)
    preview_requested = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("galleryPicker")
        self._model = GallerySelection()
        self._palette = theme_module.LIGHT
        self._revision = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        toolbar = QWidget(self)
        toolbar.setObjectName("cardFlat")
        toolbar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(10, 8, 10, 8)
        bar.setSpacing(8)

        self.search = QLineEdit(toolbar)
        self.search.setPlaceholderText("搜索标题")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("标题搜索")
        self.search.setMinimumWidth(120)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.kind_filter = QComboBox(toolbar)
        self.kind_filter.setAccessibleName("媒体类型筛选")
        self.kind_filter.addItem("全部类型", "all")
        for kind in KINDS:
            self.kind_filter.addItem(KIND_LABELS[kind], kind)
        self.kind_filter.setFixedWidth(110)

        self.hide_selected = QCheckBox("隐藏已选", toolbar)
        self.hide_selected.setAccessibleName("隐藏已选条目")
        self.select_all_button = QPushButton("全选筛选结果", toolbar)
        self.select_all_button.setObjectName("ghost")
        self.invert_button = QPushButton("反选", toolbar)
        self.invert_button.setObjectName("ghost")
        self.clear_button = QPushButton("清空已选", toolbar)
        self.clear_button.setObjectName("ghost")

        bar.addWidget(self.search, 1)
        bar.addWidget(self.kind_filter)
        bar.addWidget(self.hide_selected)
        bar.addWidget(self.select_all_button)
        bar.addWidget(self.invert_button)
        bar.addWidget(self.clear_button)

        status_row = QWidget(self)
        status_bar = QHBoxLayout(status_row)
        status_bar.setContentsMargins(2, 0, 2, 0)
        status_bar.setSpacing(10)
        self.summary = QLabel("", status_row)
        self.summary.setObjectName("status")
        self.summary.setAccessibleName("已选统计")
        self.note = QLabel("", status_row)
        self.note.setObjectName("status")
        self.note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        status_bar.addWidget(self.summary, 0)
        status_bar.addStretch(1)
        status_bar.addWidget(self.note, 0)

        self.view = _GalleryView(self._model, self)
        self.view.toggle_requested.connect(self._on_toggle)
        self.view.preview_requested.connect(self.preview_requested)
        self.view.preview_thumbnails_requested.connect(self.visible_requested)

        outer.addWidget(toolbar)
        outer.addWidget(status_row)
        outer.addWidget(self.view, 1)

        self.search.textChanged.connect(self._on_query_changed)
        self.kind_filter.currentIndexChanged.connect(self._on_kind_changed)
        self.hide_selected.toggled.connect(self._on_hide_changed)
        self.select_all_button.clicked.connect(self._on_select_all)
        self.invert_button.clicked.connect(self._on_invert)
        self.clear_button.clicked.connect(self._on_clear)
        self.refresh(self._palette)

    # -- interface -----------------------------------------------------
    def set_rows(self, rows, checked=(), *, revision: int) -> None:
        """Load a full batch under ``revision`` without emitting selection.

        Within one revision rows are matched by uid and surviving images are
        kept. A revision change drops all images and pending requests so a late
        thumbnail from the previous batch can never be applied.
        """
        if isinstance(revision, bool) or not isinstance(revision, int):
            raise TypeError("revision 必须是整数")
        new_revision = revision != self._revision
        self._model.set_rows(rows, checked)
        self._revision = revision
        self.view.set_revision(revision)
        if new_revision:
            self.view.reset_thumbnails()
        else:
            self.view.prune_thumbnails(set(self._model.by_uid()))
        self.view.sync(reset=new_revision)
        self.view.request_visible()
        self._update_labels()

    def checked_ids(self) -> tuple[str, ...]:
        return self._model.checked_ids()

    def clear(self) -> None:
        """Programmatic full reset: no rows, no checks, no images, no signals."""
        self._model.set_rows(())
        self.view.reset_thumbnails()
        self.view.sync(reset=True)
        self._update_labels()

    def refresh(self, palette) -> None:
        self._palette = palette
        self.view.refresh(palette)
        self._update_labels()

    def set_thumbnail(self, uid: str, revision: int, image: QImage) -> bool:
        """Deliver a decoded thumbnail on the GUI thread.

        Returns False for an unknown uid or a stale revision; an empty QImage
        is accepted but shows the failure placeholder and is never retried.
        """
        if revision != self._revision or uid not in self._model.by_uid():
            return False
        if image is not None and not isinstance(image, QImage):
            return False
        self.view.set_thumbnail(uid, image)
        return True

    def model(self) -> GallerySelection:
        """Read-only view for page code and tests."""
        return self._model

    def stats(self):
        return self._model.stats()

    def revision(self) -> int:
        return self._revision

    def thumbnail_state(self, uid: str) -> str:
        return self.view.thumbnail_state(uid)

    def cached_thumbnails(self) -> tuple[str, ...]:
        return self.view.cached_uids()

    def set_query(self, text) -> None:
        self.search.setText(str(text or ""))

    def set_kind(self, kind) -> None:
        index = self.kind_filter.findData(kind if kind in KINDS else "all")
        self.kind_filter.setCurrentIndex(max(0, index))

    def set_hide_selected(self, value) -> None:
        self.hide_selected.setChecked(bool(value))

    # -- actions -------------------------------------------------------
    def _on_toggle(self, uid: str) -> None:
        if not self._model.toggle(uid):
            return
        self._after_selection_change()

    def _on_select_all(self) -> None:
        self._after_selection_change(self._model.select_all_filtered())

    def _on_invert(self) -> None:
        self._after_selection_change(self._model.invert_filtered())

    def _on_clear(self) -> None:
        self._after_selection_change(self._model.clear())

    def _after_selection_change(self, changed: bool = True) -> None:
        # The model may have hidden the just-selected row.
        self.view.sync(reset=False)
        self.view.request_visible()
        self._update_labels()
        if changed:
            self.selection_changed.emit(self._model.checked_ids())

    def _on_query_changed(self, _text: str) -> None:
        if self._model.set_query(self.search.text()):
            self.view.sync(reset=True)
            self.view.request_visible()
            self._update_labels()

    def _on_kind_changed(self, _index: int) -> None:
        if self._model.set_kind(self.kind_filter.currentData()):
            self.view.sync(reset=True)
            self.view.request_visible()
            self._update_labels()

    def _on_hide_changed(self, value: bool) -> None:
        if self._model.set_hide_selected(value):
            self.view.sync(reset=True)
            self.view.request_visible()
            self._update_labels()

    # -- labels --------------------------------------------------------
    def _update_labels(self) -> None:
        stats = self._model.stats()
        self.summary.setText(
            f"图片 {stats.selected_image} · 视频 {stats.selected_video} · "
            f"实况 {stats.selected_live} · 音频 {stats.selected_audio} · "
            f"已知大小 {format_size(stats.known_size_bytes)} · "
            f"未知大小 {stats.unknown_size} 项"
        )
        parts = [f"筛选结果 {stats.filtered} / {stats.total} 项"]
        if stats.hidden_selected:
            parts.append(f"隐藏已选 {stats.hidden_selected} 项")
        self.note.setText(" · ".join(parts))
        self.note.setProperty("state", "warning" if stats.hidden_selected else "")
        self.select_all_button.setEnabled(stats.filtered > 0)
        self.invert_button.setEnabled(stats.filtered > 0)
        self.clear_button.setEnabled(stats.selected > 0)


__all__ = [
    "GalleryPicker",
    "GalleryRow",
    "GallerySelection",
    "GalleryStats",
    "KIND_LABELS",
    "KINDS",
    "letterbox_rect",
]
