"""Episode picker: a virtualised, checkable list for one loaded batch.

Rows are painted, never turned into widgets, so 1 and 2000 episodes cost the
same handful of Qt objects. Everything the widget reports is keyed by
`EpisodeRow.uid`; the original number is display and range shorthand only.
The widget emits intents (`selection_changed`) and never downloads, opens
files or talks to the network.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractScrollArea,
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
from .episode_picker_model import (
    EpisodeRow,
    EpisodeSelection,
    SelectionStats,
)
from .media_card_format import format_duration, format_size

ROW_HEIGHT = 34
PADDING = 6


class _EpisodeView(QAbstractScrollArea):
    """Painted rows plus the keyboard and mouse navigation around them."""

    toggle_requested = Signal(str)

    def __init__(self, model: EpisodeSelection, parent=None):
        super().__init__(parent)
        self._model = model
        self._rows: tuple[EpisodeRow, ...] = ()
        self._palette = theme_module.LIGHT
        self._current = -1
        self._hover = -1
        self._font_title = QFont(self.font())
        self._font_meta = QFont(self.font())
        self._font_number = QFont(self.font())

        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("剧集列表")
        self.setAccessibleDescription("空格切换勾选，方向键移动，可点击整行切换")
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
        self._update_metrics()
        self.viewport().update()

    def refresh(self, palette) -> None:
        self._palette = palette
        self._sync_fonts()
        self.viewport().update()

    def _sync_fonts(self) -> None:
        self._font_title = QFont(self.font())
        self._font_title.setPixelSize(13)
        self._font_meta = QFont(self.font())
        self._font_meta.setPixelSize(12)
        self._font_number = QFont(self.font())
        self._font_number.setPixelSize(12)

    def _update_metrics(self) -> None:
        bar = self.verticalScrollBar()
        content = PADDING * 2 + len(self._rows) * ROW_HEIGHT
        bar.setRange(0, max(0, content - self.viewport().height()))
        bar.setPageStep(max(1, self.viewport().height()))
        bar.setSingleStep(ROW_HEIGHT)

    def _on_scroll(self, _value: int) -> None:
        self._hover = -1
        self.viewport().update()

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

    def current_row(self) -> EpisodeRow | None:
        if 0 <= self._current < len(self._rows):
            return self._rows[self._current]
        return None

    def visible_slice(self) -> tuple[int, int]:
        if not self._rows:
            return (0, -1)
        scroll = self.verticalScrollBar().value()
        height = self.viewport().height()
        first = max(0, (scroll - PADDING) // ROW_HEIGHT)
        last = min(len(self._rows) - 1, (scroll + height - PADDING) // ROW_HEIGHT)
        return (first, last)

    def row_rect(self, index: int) -> QRect:
        if not 0 <= index < len(self._rows):
            return QRect()
        scroll = self.verticalScrollBar().value()
        width = max(40, self.viewport().width() - PADDING * 2)
        return QRect(PADDING, PADDING + index * ROW_HEIGHT - scroll, width, ROW_HEIGHT)

    def row_at(self, y: int) -> int:
        if not self._rows:
            return -1
        index = (y + self.verticalScrollBar().value() - PADDING) // ROW_HEIGHT
        return index if 0 <= index < len(self._rows) else -1

    def _ensure_visible(self, index: int) -> None:
        bar = self.verticalScrollBar()
        top = PADDING + index * ROW_HEIGHT
        viewport = self.viewport().height()
        if top < bar.value():
            bar.setValue(max(0, top - PADDING))
        elif top + ROW_HEIGHT > bar.value() + viewport:
            bar.setValue(min(bar.maximum(), top + ROW_HEIGHT - viewport + PADDING))

    # -- painting ------------------------------------------------------
    def paintEvent(self, event):  # noqa: N802 - Qt naming
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        palette = self._palette
        area = self.viewport().rect()
        painter.fillRect(area, QColor(palette.surface))
        if not self._rows:
            painter.setPen(QColor(palette.text_muted))
            painter.setFont(self._font_title)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "没有符合条件的剧集")
            self._draw_border(painter, area)
            return

        first, last = self.visible_slice()
        for index in range(first, last + 1):
            self._paint_row(painter, index, self._rows[index])
        self._draw_border(painter, area)

    def _draw_border(self, painter: QPainter, area: QRect) -> None:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(self._palette.border), 1))
        painter.drawRoundedRect(QRectF(area).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)

    def _paint_row(self, painter: QPainter, index: int, row: EpisodeRow) -> None:
        palette = self._palette
        rect = self.row_rect(index)
        checked = self._model.is_checked(row.uid)
        disabled = not row.selectable

        fill = None
        if checked:
            fill = palette.accent_soft
        elif index == self._hover:
            fill = palette.surface_hover
        elif index % 2:
            fill = palette.surface_alt
        if fill is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 8, 8)

        center_y = rect.center().y() + 1
        box = QRectF(rect.left() + 10, center_y - 8, 16, 16)
        if checked:
            painter.setBrush(QColor(palette.accent))
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
        border = palette.accent if checked else (
            palette.border if disabled else palette.border_strong
        )
        painter.setPen(QPen(QColor(border), 1))
        painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        if checked:
            tick = QPen(QColor(palette.accent_text), 2.0)
            tick.setCapStyle(Qt.PenCapStyle.RoundCap)
            tick.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(tick)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline([
                box.topLeft() + QPointF(4.5, 8.5),
                box.topLeft() + QPointF(7.0, 11.0),
                box.topLeft() + QPointF(11.5, 5.0),
            ])

        painter.setFont(self._font_number)
        painter.setPen(QColor(palette.text_faint if disabled else palette.text_muted))
        painter.drawText(
            QRect(rect.left() + 34, rect.top(), 42, rect.height()),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            str(row.number),
        )

        meta = self._meta_text(row)
        self._set_font(painter, self._font_meta)
        meta_metrics = painter.fontMetrics()
        right = rect.right() - 10
        title_right = right
        if meta:
            meta_width = meta_metrics.horizontalAdvance(meta)
            painter.setPen(QColor(palette.text_faint if disabled else palette.text_muted))
            painter.drawText(
                QRect(right - meta_width - 2, rect.top(), meta_width + 2, rect.height()),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                meta,
            )
            title_right = right - meta_width - 12

        reason_text = ""
        if disabled:
            reason_text = f"禁选：{row.reason.strip() or '原因未说明'}"
        if reason_text:
            limit = max(90, int(rect.width() * 0.34))
            reason_width = min(meta_metrics.horizontalAdvance(reason_text), limit)
            shown_reason = meta_metrics.elidedText(
                reason_text, Qt.TextElideMode.ElideRight, reason_width
            )
            painter.setPen(QColor(palette.danger))
            painter.drawText(
                QRect(title_right - reason_width, rect.top(), reason_width, rect.height()),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                shown_reason,
            )
            title_right -= reason_width + 10

        title_left = rect.left() + 86
        available = max(24, title_right - title_left)
        self._set_font(painter, self._font_title)
        shown = painter.fontMetrics().elidedText(
            row.title or "未命名", Qt.TextElideMode.ElideRight, available
        )
        painter.setPen(QColor(palette.text_faint if disabled else palette.text))
        painter.drawText(
            QRect(title_left, rect.top(), available, rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            shown,
        )

        if self.hasFocus() and index == self._current:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(palette.accent), 1.5))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.75, 0.75, -0.75, -0.75), 8, 8)

    @staticmethod
    def _set_font(painter: QPainter, font: QFont) -> None:
        if painter.font() != font:
            painter.setFont(font)

    def _meta_text(self, row: EpisodeRow) -> str:
        duration = format_duration(row.duration_ms) or "时长未知"
        return f"{duration} · {format_size(row.size_bytes)}"

    # -- input ---------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent):  # noqa: N802 - Qt naming
        if not self._rows:
            super().keyPressEvent(event)
            return
        key = event.key()
        page = max(1, self.viewport().height() // ROW_HEIGHT)
        if key == Qt.Key.Key_Space:
            row = self.current_row()
            if row is not None and row.selectable:
                self.toggle_requested.emit(row.uid)
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            self.set_current(self._current + 1)
        elif key == Qt.Key.Key_Up:
            self.set_current(self._current - 1)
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
        index = self.row_at(event.position().toPoint().y())
        if index < 0:
            super().mousePressEvent(event)
            return
        self.set_current(index)
        row = self._rows[index]
        if row.selectable:
            self.toggle_requested.emit(row.uid)
        event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt naming
        index = self.row_at(event.position().toPoint().y())
        if index != self._hover:
            self._hover = index
            self.viewport().update()
        if 0 <= index < len(self._rows):
            row = self._rows[index]
            text = f"{row.number}. {row.title}"
            if row.reason.strip():
                text += f"\n禁选原因：{row.reason.strip()}"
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


class EpisodePicker(QWidget):
    """Checkable episode list with search, totals and batch selection."""

    selection_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("episodePicker")
        self._model = EpisodeSelection()
        self._palette = theme_module.LIGHT
        self._message = ""
        self._message_state = ""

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
        self.search.setMinimumWidth(150)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.range_input = QLineEdit(toolbar)
        self.range_input.setPlaceholderText("序号范围，如 1-3,5,8")
        self.range_input.setAccessibleName("序号范围")
        self.range_input.setFixedWidth(170)

        self.apply_range_button = QPushButton("选中范围", toolbar)
        self.apply_range_button.setAccessibleName("按序号范围选中")
        self.select_all_button = QPushButton("全选筛选结果", toolbar)
        self.select_all_button.setObjectName("ghost")
        self.invert_button = QPushButton("反选", toolbar)
        self.invert_button.setObjectName("ghost")
        self.clear_button = QPushButton("清空", toolbar)
        self.clear_button.setObjectName("ghost")

        bar.addWidget(self.search, 1)
        bar.addWidget(self.range_input)
        bar.addWidget(self.apply_range_button)
        bar.addWidget(self.select_all_button)
        bar.addWidget(self.invert_button)
        bar.addWidget(self.clear_button)

        status_row = QWidget(self)
        status_bar = QHBoxLayout(status_row)
        status_bar.setContentsMargins(2, 0, 2, 0)
        status_bar.setSpacing(10)
        self.summary = QLabel("已选 0 / 共 0 项", status_row)
        self.summary.setObjectName("status")
        self.summary.setAccessibleName("已选统计")
        self.note = QLabel("", status_row)
        self.note.setObjectName("status")
        self.note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        status_bar.addWidget(self.summary, 0)
        status_bar.addStretch(1)
        status_bar.addWidget(self.note, 0)

        self.message = QLabel("", self)
        self.message.setObjectName("status")
        self.message.setWordWrap(True)
        self.message.hide()

        self.view = _EpisodeView(self._model, self)
        self.view.toggle_requested.connect(self._on_toggle)

        outer.addWidget(toolbar)
        outer.addWidget(status_row)
        outer.addWidget(self.message)
        outer.addWidget(self.view, 1)

        self.search.textChanged.connect(self._on_query_changed)
        self.range_input.returnPressed.connect(self._on_apply_range)
        self.apply_range_button.clicked.connect(self._on_apply_range)
        self.select_all_button.clicked.connect(self._on_select_all)
        self.invert_button.clicked.connect(self._on_invert)
        self.clear_button.clicked.connect(self._on_clear)
        self.refresh(self._palette)

    # -- interface -----------------------------------------------------
    def set_rows(self, rows, checked=()) -> None:
        """Load the full batch; selection is replaced, no signal is emitted."""
        self._model.set_rows(rows, checked)
        self.view.sync(reset=True)
        self._set_message("", "")
        self._update_labels()

    def checked_ids(self) -> tuple[str, ...]:
        return self._model.checked_ids()

    def checked_count(self) -> int:
        return len(self._model.checked_ids())

    def stats(self) -> SelectionStats:
        return self._model.stats()

    def model(self) -> EpisodeSelection:
        """Read-only view for page code and tests."""
        return self._model

    def set_query(self, text) -> None:
        self.search.setText(str(text or ""))

    def apply_range(self, text=None) -> bool:
        """Apply a number range; returns False when the input was rejected."""
        if text is not None:
            self.range_input.setText(str(text))
        return self._apply_range_text()

    def refresh(self, palette) -> None:
        self._palette = palette
        self.view.refresh(palette)
        self._update_labels()

    # -- actions -------------------------------------------------------
    def _on_query_changed(self, _text: str) -> None:
        if self._model.set_query(self.search.text()):
            self.view.sync(reset=True)
            self._set_message("", "")
            self._update_labels()

    def _on_toggle(self, uid: str) -> None:
        if not self._model.toggle(uid):
            return
        self.view.viewport().update()
        self._update_labels()
        self._emit_selection()

    def _on_select_all(self) -> None:
        self._after_bulk(self._model.select_all_filtered())

    def _on_invert(self) -> None:
        self._after_bulk(self._model.invert_filtered())

    def _on_clear(self) -> None:
        self._after_bulk(self._model.clear())

    def _after_bulk(self, changed: bool) -> None:
        self.view.viewport().update()
        self._update_labels()
        if changed:
            self._emit_selection()

    def _on_apply_range(self) -> None:
        self._apply_range_text()

    def _apply_range_text(self) -> bool:
        try:
            added = self._model.select_numbers(self.range_input.text())
        except ValueError as error:
            self._set_message(str(error), "error")
            self._update_labels()
            return False
        if added:
            self._set_message(f"按范围新增 {added} 项", "")
        else:
            self._set_message("该范围与当前筛选没有新增可选条目", "")
        self.view.viewport().update()
        self._update_labels()
        if added:
            self._emit_selection()
        return True

    def _emit_selection(self) -> None:
        self.selection_changed.emit(self._model.checked_ids())

    # -- labels --------------------------------------------------------
    def _update_labels(self) -> None:
        stats = self._model.stats()
        self.summary.setText(
            f"已选 {stats.selected} / 共 {stats.total} 项 · "
            f"可下载 {stats.selectable} 项 · "
            f"已知大小 {format_size(stats.known_size_bytes)} · "
            f"未知大小 {stats.unknown_size} 项"
        )
        parts = [f"筛选结果 {stats.filtered} / {stats.total} 项"]
        if stats.hidden_selected:
            parts.append(f"隐藏已选 {stats.hidden_selected} 项")
        self.note.setText(" · ".join(parts))
        self._apply_state(self.note, "warning" if stats.hidden_selected else "")
        self.select_all_button.setEnabled(stats.filtered > 0)
        self.invert_button.setEnabled(stats.filtered > 0)
        self.clear_button.setEnabled(stats.selected > 0)
        self.apply_range_button.setEnabled(stats.total > 0)

    def _set_message(self, text: str, state: str) -> None:
        self._message = text
        self._message_state = state
        self.message.setText(text)
        self._apply_state(self.message, state)
        self.message.setVisible(bool(text))

    @staticmethod
    def _apply_state(widget: QWidget, state: str) -> None:
        if widget.property("state") == state:
            return
        widget.setProperty("state", state)
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
