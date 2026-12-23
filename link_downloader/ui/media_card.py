"""Media card shared by the result, queue and history lists.

The card only renders a `MediaPresentation` snapshot and emits intents. It
never opens files, retries jobs or edits a queue: the controller owns those
actions and revalidates them when the signal arrives.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFont, QImage
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..media_presentation import MediaPresentation
from . import theme as theme_module
from .icons import icon_from_tokens
from .media_card_cover import CoverView
from .media_card_format import (
    ACTION_LABELS,
    MODES,
    ROW_HEIGHT,
    ElidedText,
    actions_for,
    format_progress,
    meta_text,
    progress_visible,
    quality_detail_text,
    quality_text,
    state_label,
    stats_text,
    status_tone as state_tone,
)

COVER_SIZE = {
    "detail": (168, 96),
    "compact": (72, 40),
    "queue": (64, 36),
    "history": (64, 36),
}

ACTION_ICONS = {
    "preview": "search",
    "enqueue": "download",
    "retry": "refresh",
    "login": "globe",
    "pause": "pause",
    "resume": "play",
    "open": "open",
    "locate": "folder",
    "relink": "file",
    "details": "info",
}

MAX_BUTTONS = 3


class MediaCard(QWidget):
    """One media row; `mode` decides density, never behaviour ownership."""

    action_requested = Signal(str, int, str)

    def __init__(self, mode: str = "detail", parent=None):
        super().__init__(parent)
        if mode not in MODES:
            raise ValueError(f"unknown media card mode: {mode!r}")
        self._mode = mode
        self._item: MediaPresentation | None = None
        self._palette = theme_module.LIGHT
        self._login_required = False
        self._cover_image = QImage()
        self._cover_state = "empty"
        self._buttons: list[QPushButton] = []
        self._actions: tuple[str, ...] = ()

        self.setObjectName("card")
        self.setProperty("mediaMode", mode)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumHeight(ROW_HEIGHT[mode])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._build()
        self.clear()
        self.refresh(self._palette)

    # -- construction --------------------------------------------------
    def _build(self) -> None:
        detail = self._mode == "detail"
        margins = (14, 10, 12, 10) if detail else (10, 7, 10, 7)
        root = QHBoxLayout(self)
        root.setContentsMargins(*margins)
        root.setSpacing(12 if detail else 10)

        self.cover = CoverView(self)
        width, height = COVER_SIZE[self._mode]
        self.cover.setFixedSize(width, height)
        root.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignVCenter)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.title = ElidedText(max_lines=2 if detail else 1, parent=self)
        self.title.set_pixel_size(14 if detail else 13, QFont.Weight.DemiBold)
        column.addWidget(self.title)

        second = QHBoxLayout()
        second.setContentsMargins(0, 0, 0, 0)
        second.setSpacing(8)
        self.meta = ElidedText(max_lines=1, parent=self)
        self.meta.set_pixel_size(12)
        self.quality = QLabel(self)
        self.quality.setObjectName("badge")
        self.quality.setTextFormat(Qt.TextFormat.PlainText)
        self.quality.setAccessibleName("画质")
        self.quality.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        second.addWidget(self.meta, 1)
        second.addWidget(self.quality, 0, Qt.AlignmentFlag.AlignVCenter)
        column.addLayout(second)

        self.stats = ElidedText(max_lines=1, parent=self)
        self.stats.set_pixel_size(12)
        column.addWidget(self.stats)

        # Detail mode only: the real properties of the selected candidate.
        # One elided line keeps narrow windows from covering other fields.
        self.detail_line = ElidedText(max_lines=1, parent=self)
        self.detail_line.set_pixel_size(11)
        self.detail_line.hide()
        if detail:
            column.addWidget(self.detail_line)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(8)
        self.status = ElidedText(max_lines=1, parent=self)
        self.status.set_pixel_size(12)
        self.status.setProperty("state", "normal")
        self.progress = QProgressBar(self)
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(110, 8)
        self.progress.setAccessibleName("下载进度")
        self.percent = ElidedText(max_lines=1, parent=self)
        self.percent.set_pixel_size(12)
        self.percent.setFixedWidth(64)
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.progress, 0)
        status_row.addWidget(self.percent, 0)
        column.addLayout(status_row)
        root.addLayout(column, 1)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        for index in range(MAX_BUTTONS):
            button = QPushButton(self)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setObjectName("primary" if index == 0 else "ghost")
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setAutoDefault(False)
            button.setIconSize(QSize(14, 14))
            button.clicked.connect(self._on_button_clicked)
            button.installEventFilter(self)
            button.hide()
            actions.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
            self._buttons.append(button)
        root.addLayout(actions)

        self._compact_buttons = self._mode == "compact"
        if self._compact_buttons:
            for button in self._buttons:
                button.setFixedSize(32, 28)

    # -- public API ----------------------------------------------------
    @property
    def mode(self) -> str:
        return self._mode

    @property
    def item(self) -> MediaPresentation | None:
        return self._item

    def actions(self) -> tuple[str, ...]:
        return self._actions

    def primary_action(self) -> str:
        return self._actions[0] if self._actions else ""

    def button_for(self, action: str) -> QPushButton | None:
        for button in self._buttons:
            if button.isVisible() and button.property("action") == action:
                return button
        return None

    def has_cover(self) -> bool:
        return not self._cover_image.isNull()

    def cover_state(self) -> str:
        return self._cover_state

    def login_required(self) -> bool:
        return self._login_required

    def bind(self, item: MediaPresentation | None) -> None:
        """Refresh from a snapshot; a new identity drops the old image."""
        if item is None:
            self.clear()
            return
        if not isinstance(item, MediaPresentation):
            raise TypeError("bind() expects a MediaPresentation or None")
        previous = self._item
        same = previous is not None and (
            (previous.row_id, previous.revision) == (item.row_id, item.revision)
        )
        if not same:
            self._cover_image = QImage()
            self._cover_state = self._cover_state_from_item(item)
            self._login_required = False
        self._item = item

        self.title.setText(item.title or "未命名视频")
        self.meta.setText(meta_text(item))
        self.meta.setVisible(bool(meta_text(item)))
        self.stats.setText(stats_text(item))
        quality = quality_text(item)
        self.quality.setText(quality)
        self.quality.setVisible(bool(quality))
        detail = quality_detail_text(item) if self._mode == "detail" else ""
        self.detail_line.setText(detail)
        self.detail_line.setVisible(bool(detail))

        if same and self._cover_image.isNull():
            self._cover_state = self._cover_state_from_item(item)
        self._sync_cover()
        self._refresh_status()
        self._refresh_actions()
        self.setAccessibleName(f"{item.title or '未命名视频'}，{state_label(item, self._login_required)}")

    def set_cover(self, row_id: str, revision: int, image: QImage | None) -> bool:
        """Accept a decoded cover only when it belongs to the current row."""
        item = self._item
        if item is None or not item.accepts_cover(row_id, revision):
            return False
        if image is None or image.isNull():
            self._cover_image = QImage()
            self._cover_state = "empty"
        else:
            self._cover_image = image
            self._cover_state = "ready"
        self._sync_cover()
        return True

    def clear(self) -> None:
        """Unbind the row; covers delivered afterwards are ignored."""
        self._item = None
        self._login_required = False
        self._cover_image = QImage()
        self._cover_state = "empty"
        self._actions = ()
        self.title.setText("")
        self.meta.setText("")
        self.meta.hide()
        self.stats.setText("")
        self.quality.setText("")
        self.quality.hide()
        self.detail_line.setText("")
        self.detail_line.hide()
        self.status.setText("")
        self.percent.setText("")
        self.progress.hide()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        for button in self._buttons:
            button.hide()
            button.setProperty("action", "")
        self._sync_cover()
        self.setAccessibleName("")

    def set_login_required(self, required: bool) -> None:
        """The controller marks expired logins; a new row resets the flag."""
        self._login_required = bool(required)
        if self._item is not None:
            self._refresh_status()
            self._refresh_actions()
            self.setAccessibleName(
                f"{self._item.title or '未命名视频'}，{state_label(self._item, self._login_required)}"
            )

    def trigger_action(self, action: str) -> bool:
        """Emit an intent for the current row, exactly as a click would."""
        if self._item is None or action not in self._actions:
            return False
        self.action_requested.emit(self._item.row_id, self._item.revision, action)
        return True

    def status_tone(self) -> str:
        """'normal', 'success', 'warning' or 'error' for the current row."""
        return self.status.property("state") or "normal"

    def refresh(self, palette) -> None:
        """Re-colour custom painting after a theme switch."""
        self._palette = palette
        self.cover.set_palette(palette)
        self.title.set_text_color(palette.text)
        self.meta.set_text_color(palette.text_muted)
        self.stats.set_text_color(palette.text_muted)
        self.detail_line.set_text_color(palette.text_muted)
        self.status.set_text_color(
            palette.danger if state_tone(self._item) == "error"
            else palette.warning if state_tone(self._item) == "warning"
            else palette.success if state_tone(self._item) == "success"
            else palette.text_muted
        )
        self.percent.set_text_color(palette.text_muted)
        for button in self._buttons:
            action = button.property("action") or ""
            if action:
                active = button.objectName() == "primary"
                button.setIcon(icon_from_tokens(
                    ACTION_ICONS.get(action, "info"), palette, active=active, size=14
                ))
        self._repolish()

    # -- internals -----------------------------------------------------
    @staticmethod
    def _cover_state_from_item(item: MediaPresentation) -> str:
        state = item.cover_state if item.cover_state in ("empty", "loading", "ready", "failed") else "empty"
        # "ready" without a delivered image still has to show a placeholder.
        return "loading" if state == "ready" else state

    def _sync_cover(self) -> None:
        if not self._cover_image.isNull():
            self.cover.set_image(self._cover_image)
        else:
            self.cover.set_state(self._cover_state)

    def _refresh_status(self) -> None:
        item = self._item
        self.status.setText(state_label(item, self._login_required))
        tone = state_tone(item)
        if tone == "normal" and self._login_required:
            tone = "warning"
        self.status.setProperty("state", tone)
        self.status.set_text_color(
            self._palette.danger if tone == "error"
            else self._palette.warning if tone == "warning"
            else self._palette.success if tone == "success"
            else self._palette.text_muted
        )
        self.status.setVisible(bool(self.status.text()))

        show = progress_visible(self._mode, item)
        if not show:
            self.progress.hide()
            self.percent.hide()
            return
        self.progress.show()
        self.percent.show()
        if item is not None and item.state == "completed":
            self.progress.setRange(0, 100)
            self.progress.setValue(100)
            self.percent.setText("已完成")
            return
        text = format_progress(item.progress if item is not None else None)
        if text is None:
            # An indeterminate bar reads as a fake percentage in a still
            # frame, so unknown progress is text only.
            self.progress.hide()
            self.percent.setText("进度未知")
        else:
            value = int(round((item.progress or 0.0) * 100))
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, max(0, value)))
            self.percent.setText(text)

    def _refresh_actions(self) -> None:
        names = actions_for(self._mode, self._item, self._login_required)
        self._actions = names
        for index, button in enumerate(self._buttons):
            if index >= len(names):
                button.hide()
                button.setProperty("action", "")
                continue
            action = names[index]
            button.setProperty("action", action)
            label = ACTION_LABELS.get(action, action)
            button.setAccessibleName(label)
            button.setToolTip(label)
            if self._compact_buttons and index > 0:
                button.setText("")
                button.setFixedSize(32, 28)
            else:
                button.setText(label)
                button.setMinimumWidth(0)
                button.setMaximumWidth(16777215)
                if self._compact_buttons:
                    button.setFixedHeight(28)
            button.setIcon(icon_from_tokens(
                ACTION_ICONS.get(action, "info"), self._palette,
                active=index == 0, size=14,
            ))
            button.show()
        self._repolish()

    def _on_button_clicked(self) -> None:
        sender = self.sender()
        if sender is not None:
            self._activate_button(sender)

    def _activate_button(self, button: QPushButton) -> None:
        action = button.property("action") or ""
        if action:
            self.trigger_action(action)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt naming
        # QPushButton handles Space itself, but Enter is only a default-button
        # shortcut in a dialog. Make every card action reachable by both keys.
        if (event.type() == QEvent.Type.KeyPress
                and watched in self._buttons
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self._activate_button(watched)
            return True
        return super().eventFilter(watched, event)

    def _repolish(self) -> None:
        for widget in (self, self.quality, self.status):
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        return QSize(560, ROW_HEIGHT[self._mode])
