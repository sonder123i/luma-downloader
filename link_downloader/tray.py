"""System tray presence: show the window, open settings, quit, notify."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .brand import DISPLAY_NAME, app_icon

NOTIFY_TITLE = "下载完成"
BATCH_NOTIFY_TITLE = "批量下载完成"


def _notification_text(value: Any, limit: int = 120) -> str:
    """Single-line, printable, bounded text for a system notification."""
    raw = str(value or "")
    cleaned = "".join(ch if ch.isprintable() else " " for ch in raw)
    return " ".join(cleaned.split())[:limit].strip()


class NotificationCoalescer(QObject):
    """Merge bursts of completion notifications into one summary.

    A single isolated completion is delivered immediately with the classic
    ``下载完成`` title and the task name, so single-task behaviour and latency
    stay unchanged.  While a batch still has pending items (``more_pending``),
    completions are buffered and flushed either when the last item settles or
    after ``window_ms`` of quiet.  Failures only count while a buffered batch is
    open; a stand-alone failure never creates a success notification.

    ``deliver(title, body, meta)`` is the sole output.  ``meta`` carries
    ``kind`` (``"single"``/``"batch"``), the buffered items and failure count.
    """

    def __init__(
        self,
        deliver: Callable[[str, str, dict[str, Any]], None],
        *,
        window_ms: int = 2000,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._deliver = deliver
        self._window_ms = max(0, int(window_ms))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.flush)
        self._successes: list[dict[str, str]] = []
        self._failures = 0
        self._closed = False

    def timer_active(self) -> bool:
        return self._timer.isActive()

    def is_pending(self) -> bool:
        return bool(self._successes or self._failures)

    def pending_count(self) -> int:
        return len(self._successes) + self._failures

    def submit(self, item: dict[str, Any], *, ok: bool = True, more_pending: bool = False) -> None:
        if self._closed or not isinstance(item, dict):
            return
        entry = {
            "name": _notification_text(item.get("name")),
            "kind": _notification_text(item.get("kind"), 32) or "video",
            "id": _notification_text(item.get("id"), 80),
        }
        if not ok:
            if not self._successes:
                # Never turn a lone failure into a completion notification.
                return
            self._failures += 1
            if more_pending:
                self._arm()
            else:
                self.flush()
            return
        if not self.is_pending() and not more_pending:
            self._emit_single(entry)
            return
        self._successes.append(entry)
        if more_pending:
            self._arm()
        else:
            self.flush()

    def _arm(self) -> None:
        if self._window_ms <= 0:
            self.flush()
            return
        self._timer.start(self._window_ms)

    @staticmethod
    def _shared_name(items: list[dict[str, str]]) -> str:
        if len(items) < 2:
            return ""
        name = items[0].get("name") or ""
        if name and all((item.get("name") or "") == name for item in items):
            return name
        return ""

    def _emit_single(self, entry: dict[str, str]) -> None:
        body = entry.get("name") or "下载任务"
        meta = {
            "kind": "single",
            "title": NOTIFY_TITLE,
            "body": body,
            "items": [dict(entry, name=body)],
            "count": 1,
            "failed": 0,
        }
        self._deliver(NOTIFY_TITLE, body, meta)

    def flush(self) -> None:
        self._timer.stop()
        successes = self._successes
        failures = self._failures
        self._successes = []
        self._failures = 0
        if self._closed or not successes:
            return
        if len(successes) == 1 and not failures:
            self._emit_single(successes[0])
            return
        body = f"已完成 {len(successes)} 项"
        if failures:
            body += f"，{failures} 项失败"
        shared = self._shared_name(successes)
        if shared:
            body += f" · {shared}"
        meta = {
            "kind": "batch",
            "title": BATCH_NOTIFY_TITLE,
            "body": body,
            "items": [dict(item) for item in successes],
            "count": len(successes),
            "failed": failures,
        }
        self._deliver(BATCH_NOTIFY_TITLE, body, meta)

    def close(self) -> None:
        """Cancel a pending timer and drop buffered items without delivering."""
        self._closed = True
        self._timer.stop()
        self._successes = []
        self._failures = 0


class TrayIcon(QObject):
    showRequested = Signal()
    settingsRequested = Signal()
    quitRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(DISPLAY_NAME)
        self.menu = QMenu()
        self.open_action = self.menu.addAction("打开主窗口")
        self.settings_action = self.menu.addAction("设置中心")
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("退出")
        self.open_action.triggered.connect(self.showRequested.emit)
        self.settings_action.triggered.connect(self.settingsRequested.emit)
        self.quit_action.triggered.connect(self.quitRequested.emit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)

    @staticmethod
    def available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def show(self) -> None:
        self.tray.show()

    def hide(self) -> None:
        self.tray.hide()

    def visible(self) -> bool:
        return self.tray.isVisible()

    def set_tooltip(self, text: str) -> None:
        self.tray.setToolTip(text or DISPLAY_NAME)

    def notify(self, title: str, body: str, *, timeout: int = 6000) -> bool:
        if not self.tray.isVisible():
            return False
        self.tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, timeout)
        return True

    def _activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.showRequested.emit()
