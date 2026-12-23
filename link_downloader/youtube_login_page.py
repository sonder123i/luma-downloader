"""The local YouTube session dialog: import a cookies.txt or clear the copy.

The dialog only manages the file the user picked.  It never signs in, never
opens a Google page, never reads a browser profile and never shows a cookie,
a cookie name or the chosen path.  Its words stay fixed Chinese text, and it
says "imported", not "verified": the site can still ask for a challenge on a
later request.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .youtube_login import SessionError, SessionStore

_MISSING = "未导入本地 YouTube 会话。"
_PRESENT = "已导入本地 YouTube 会话。"
_IMPORT_FAILED = "导入失败："
_CLEAR_FAILED = "清除失败："
_NOTE = (
    "请先在自己的浏览器中按站点正常流程登录，再导出 Netscape 格式的 cookies.txt "
    "并在本机选择该文件。导入只保存本地 Cookie，不会验证账号；站点仍可能要求额外验证。"
)
_CLEAR_HINT = "清除只影响本机后续任务，不会退出浏览器或站点上的登录，也不会撤销已经开始的任务。"
_FILTER = "Cookies 文件 (*.txt);;所有文件 (*)"


def _message(error: Exception, fallback: str) -> str:
    """Fixed text only: an error never contributes a path or a value."""
    text = str(error) if isinstance(error, SessionError) else ""
    return fallback + (text or "请重试。")


class YouTubeLoginDialog(QDialog):
    """Import / clear one local YouTube session, with a plain status line."""

    def __init__(self, parent: QWidget | None = None, *, store: SessionStore | None = None):
        super().__init__(parent)
        self.setWindowTitle("YouTube 会话")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.store = store if store is not None else SessionStore()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        self.note = QLabel(_NOTE)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        self.status = QLabel()
        self.status.setObjectName("youtubeSessionStatus")
        self.status.setAccessibleName("YouTube 会话状态")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.import_button = QPushButton("导入 YouTube 会话")
        self.import_button.setObjectName("youtubeImportButton")
        self.import_button.setAccessibleName("导入 YouTube 会话")
        self.clear_button = QPushButton("清除本地 YouTube 会话")
        self.clear_button.setObjectName("youtubeClearButton")
        self.clear_button.setAccessibleName("清除本地 YouTube 会话")
        self.close_button = QPushButton("关闭")

        buttons = QHBoxLayout()
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch()
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.clear_hint = QLabel(_CLEAR_HINT)
        self.clear_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.clear_hint.setWordWrap(True)
        layout.addWidget(self.clear_hint)

        self.import_button.clicked.connect(self.import_session)
        self.clear_button.clicked.connect(self.clear_session)
        self.close_button.clicked.connect(self.close)
        self.refresh()

    # -- state -----------------------------------------------------------

    def refresh(self) -> None:
        # One read: the status and its colour must not each decrypt the file.
        imported = self._imported()
        self.status.setText(_PRESENT if imported else _MISSING)
        self._paint(imported)
        self.clear_button.setEnabled(self._has_file())

    def _imported(self) -> bool:
        try:
            return bool(self.store.load())
        except SessionError:
            return False

    def _has_file(self) -> bool:
        """A corrupt or expired local copy is still the user's to delete."""
        path = getattr(self.store, "path", None)
        if path is None:
            return False
        try:
            return Path(path).is_file()
        except OSError:
            return False

    def _paint(self, imported: bool) -> None:
        self.status.setProperty("state", "success" if imported else "")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    # -- actions ---------------------------------------------------------

    def import_session(self) -> None:
        """Read only a file the user picks; cancelling changes nothing."""
        chosen, _filter = QFileDialog.getOpenFileName(
            self, "选择 cookies.txt", "", _FILTER
        )
        if not chosen:
            return
        try:
            self.store.import_file(Path(chosen))
        except SessionError as error:
            self.status.setText(_message(error, _IMPORT_FAILED))
            self.status.setProperty("state", "error")
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
            return
        self.refresh()

    def clear_session(self) -> None:
        answer = QMessageBox.question(
            self,
            "清除本地 YouTube 会话",
            "确定清除本机保存的 YouTube 会话吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.clear()
        except SessionError as error:
            self.status.setText(_message(error, _CLEAR_FAILED))
            self.status.setProperty("state", "error")
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
            return
        self.refresh()

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)
