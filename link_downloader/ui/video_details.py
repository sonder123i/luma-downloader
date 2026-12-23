"""Keyboard-friendly, plain-text video details for one result row.

The dialog is fed only a sanitised details mapping and the existing title,
author and publish date. Every label is plain text: no rich text, no links,
no files and no network. Unknown values are left out instead of filled with
zero or an empty row.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..video_details import MAX_DESCRIPTION, plain_text, sanitize

MAX_TITLE = 200


def episode_label(details: dict) -> str:
    index = details.get("episode_number")
    total = details.get("episode_count")
    if index and total:
        return f"第 {index} 集 / 共 {total} 集"
    if index:
        return f"第 {index} 集"
    if total:
        return f"共 {total} 集"
    return ""


def detail_rows(item, details: dict) -> list[tuple[str, str]]:
    """Ordered (label, value) rows; only fields that are actually known."""
    rows: list[tuple[str, str]] = []
    author = plain_text(getattr(item, "author", ""), 100)
    if author:
        rows.append(("作者", author))
    published = plain_text(getattr(item, "published", ""), 32)
    if published:
        rows.append(("发布日期", published))
    if "view_count" in details:
        rows.append(("播放量", f"{details['view_count']:,} 次播放"))
    live = details.get("live")
    if live == "live":
        rows.append(("状态", "直播中"))
    elif live == "replay":
        rows.append(("状态", "回放"))
    episode = episode_label(details)
    if episode:
        rows.append(("分集", episode))
    return rows


class VideoDetailsDialog(QDialog):
    """One non-blocking details window; Esc or 关闭 closes it."""

    def __init__(self, item, details, parent=None):
        super().__init__(parent)
        details = sanitize(details)
        title = plain_text(getattr(item, "title", ""), MAX_TITLE) or "未命名视频"
        self._details = details
        self.setObjectName("videoDetails")
        self.setWindowTitle("视频详情")
        self.setAccessibleName(f"视频详情：{title}")
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        heading = QLabel(title)
        heading.setObjectName("videoTitle")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setWordWrap(True)
        heading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        heading.setAccessibleName(f"视频标题：{title}")
        layout.addWidget(heading)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        rows = detail_rows(item, details)
        for row, (name, value) in enumerate(rows):
            caption = QLabel(name)
            caption.setObjectName("fieldLabel")
            caption.setTextFormat(Qt.TextFormat.PlainText)
            caption.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            field = QLabel(value)
            field.setTextFormat(Qt.TextFormat.PlainText)
            field.setWordWrap(True)
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field.setAccessibleName(f"{name}：{value}")
            grid.addWidget(caption, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(field, row, 1)
        grid.setColumnStretch(1, 1)
        if rows:
            layout.addLayout(grid)

        description = details.get("description")
        if description:
            caption = QLabel("简介")
            caption.setObjectName("fieldLabel")
            caption.setTextFormat(Qt.TextFormat.PlainText)
            body = QLabel(description)
            body.setObjectName("videoDescription")
            body.setTextFormat(Qt.TextFormat.PlainText)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setAccessibleName("视频简介")
            layout.addWidget(caption)
            layout.addWidget(body)

        self.close_button = QPushButton("关闭")
        self.close_button.setObjectName("ghost")
        self.close_button.setAutoDefault(True)
        self.close_button.setDefault(True)
        self.close_button.setAccessibleName("关闭视频详情")
        self.close_button.clicked.connect(self.accept)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addStretch()
        actions.addWidget(self.close_button)
        layout.addLayout(actions)

        self.setMinimumWidth(340)
        self.setMaximumWidth(520)
        self.resize(440, self.sizeHint().height())
        self.close_button.setFocus()
