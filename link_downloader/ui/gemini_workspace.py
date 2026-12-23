"""Gemini-inspired unified command workspace widgets for the desktop client."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme as theme_module
from .icons import icon_from_tokens


class WorkspaceHeroBanner(QFrame):
    """Calm Gemini-style welcome header shown while the result stream is empty."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("heroBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root = QHBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        self.emblem = QLabel(self)
        self.emblem.setObjectName("brandEmblem")
        self.emblem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.emblem.setFixedSize(42, 42)
        root.addWidget(self.emblem, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(6)
        col.setContentsMargins(0, 0, 0, 0)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        self.title = QLabel("粘贴链接，智能分流识别")
        self.title.setObjectName("heroTitle")
        self.badge = QLabel("智能工作台")
        self.badge.setObjectName("brandBadge")
        title_row.addWidget(self.title)
        title_row.addWidget(self.badge)
        title_row.addStretch(1)
        col.addLayout(title_row)

        self.subtitle = QLabel(
            "支持多行混贴视频、YouTube 播放列表、B 站合集/收藏夹/主页、图文帖与百度/夸克/123/Mega 网盘，自动剥离提取码。"
        )
        self.subtitle.setObjectName("heroSubtitle")
        self.subtitle.setWordWrap(True)
        col.addWidget(self.subtitle)

        pills = QHBoxLayout()
        pills.setContentsMargins(0, 2, 0, 0)
        pills.setSpacing(6)
        for text in ("多链接一次解析", "图集与分 P 精细筛选", "拖入文本 / 粘贴二维码"):
            pill = QLabel(text)
            pill.setObjectName("capabilityPill")
            pills.addWidget(pill)
        pills.addStretch(1)
        col.addLayout(pills)

        root.addLayout(col, 1)
        self.refresh(theme_module.LIGHT)

    def refresh(self, palette) -> None:
        self.emblem.setPixmap(
            icon_from_tokens("sparkles", palette, active=True, size=22).pixmap(22, 22)
        )


class _FocusRelay(QObject):
    """Mirror child focus state onto the outer ComposerShell frame for QSS styling."""

    def __init__(self, shell: QFrame):
        super().__init__(shell)
        self._shell = shell

    def eventFilter(self, watched, event) -> bool:
        etype = event.type()
        if etype in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._shell.setProperty("focused", "true" if etype == QEvent.Type.FocusIn else "false")
            self._shell.style().unpolish(self._shell)
            self._shell.style().polish(self._shell)
        return super().eventFilter(watched, event)


class ComposerShell(QFrame):
    """Pill-rounded Gemini command composer wrapping the shared text edit and action rows."""

    def __init__(self, text_edit, row1_widget: QWidget, row2_widget: QWidget, parent=None):
        super().__init__(parent)
        self.setObjectName("composerShell")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("focused", "false")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        header.setSpacing(8)
        self.caption = QLabel("链接工作台")
        self.caption.setObjectName("sectionTitle")
        self.shortcut_hint = QLabel("Ctrl+Enter 解析 · Ctrl+I 导入文件/二维码 · 支持直接拖放")
        self.shortcut_hint.setObjectName("brandSubtitle")
        header.addWidget(self.caption)
        header.addStretch(1)
        header.addWidget(self.shortcut_hint)
        layout.addLayout(header)

        text_edit.setObjectName("composerInput")
        layout.addWidget(text_edit)

        divider = QFrame(self)
        divider.setObjectName("divider")
        divider.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(divider)

        layout.addWidget(row1_widget)
        layout.addWidget(row2_widget)

        self._focus_relay = _FocusRelay(self)
        text_edit.installEventFilter(self._focus_relay)


class SectionHeader(QWidget):
    """Compact Expressive card title bar with an optional pill badge and action slot."""

    def __init__(self, title: str, badge_text: str = "", parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 2)
        row.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName("sectionTitle")
        row.addWidget(self.title)
        self.badge = QLabel(badge_text)
        self.badge.setObjectName("countBadge")
        self.badge.setVisible(bool(badge_text))
        row.addWidget(self.badge)
        row.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 0, 0, 0)
        self.actions.setSpacing(8)
        row.addLayout(self.actions)

    def set_badge(self, text: str) -> None:
        self.badge.setText(text)
        self.badge.setVisible(bool(text))

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget)


def style_clipboard_banner(frame: QFrame, text_label: QLabel, dismiss: QPushButton, accept: QPushButton) -> None:
    """Apply Gemini tonal pill styling to the LinkPage clipboard confirmation bar."""
    frame.setObjectName("clipboardBanner")
    frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    text_label.setObjectName("clipboardText")
    dismiss.setObjectName("ghost")
    accept.setObjectName("primary")
