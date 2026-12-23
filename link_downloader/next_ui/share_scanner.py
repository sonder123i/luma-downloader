"""Headless async BFS directory scanner reusing share_index.Index for QML PanOpticalAxis."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from .. import share_index


def directory_entries(result: Any) -> list[dict[str, Any]] | None:
    """Return validated ``listDir`` entries from a real array response.

    The pinned pan-engine returns ``[]share.Entry`` directly (so an empty
    directory is ``[]``). A legacy/object envelope with an ``entries`` list is
    tolerated for callers that still provide it. ``None`` means the response
    is malformed and must be treated as a read failure, never as an empty dir.
    """
    if isinstance(result, list):
        entries = result
    elif isinstance(result, dict):
        entries = result.get("entries")
    else:
        return None
    if not isinstance(entries, list):
        return None
    return entries if share_index.directory_list(entries) else None


class ShareScanner(QObject):
    """Traverses authenticated share folders via PanEngine listDir without freezing UI."""

    updated = Signal()

    def __init__(self, engine: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine = engine
        self._token = 0
        self._request_id = 0
        self._session_id = ""
        self._active = False
        self._scanning = False
        self._stopped = False
        self._index = share_index.Index()
        self._unread: list[tuple[Any, tuple[str, ...]]] = []
        self._inflight: tuple[Any, tuple[str, ...]] | None = None

    @property
    def active(self) -> bool:
        return self._active

    @property
    def scanning(self) -> bool:
        return self._scanning

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def scanned_dirs(self) -> int:
        return self._index.visited

    @property
    def unread_dirs(self) -> int:
        return len(self._unread)

    @property
    def scan_state(self) -> str:
        if self._scanning:
            return "scanning"
        if self._stopped:
            return "stopped"
        if self._unread:
            return "partial"
        return "done" if self._active else "idle"

    def scan_text(self, match_count: int | None = None) -> str:
        if not self._active:
            return ""
        total = len(self._index.files)
        base = f"已扫 {self._index.visited} 目录 · 共 {total} 个文件"
        if match_count is not None:
            base = f"匹配 {match_count} / {total} · " + base
        if self._scanning:
            return "扫描中 · " + base
        if self._stopped:
            return "已暂停 · " + base
        if self._unread:
            return f"{base} · {len(self._unread)} 个目录未读"
        return "扫描完成 · " + base

    def invalidate(self) -> None:
        self._token += 1
        req, self._request_id = self._request_id, 0
        if req and hasattr(self._engine, "cancel"):
            self._engine.cancel(req)

    def reset(self) -> None:
        self.invalidate()
        self._session_id = ""
        self._active = False
        self._scanning = False
        self._stopped = False
        self._index = share_index.Index()
        self._unread.clear()
        self._inflight = None
        self.updated.emit()

    def start(self, session_id: str, root_entries: list[dict[str, Any]]) -> None:
        if not session_id:
            return
        self.invalidate()
        self._session_id = session_id
        self._active = True
        self._scanning = True
        self._stopped = False
        self._index = share_index.Index()
        self._unread.clear()
        self._inflight = None
        self._index.visited = 1
        for entry in root_entries:
            self._index.add(entry, ())
        self.updated.emit()
        self._next_dir(self._token)

    def stop(self) -> None:
        if not self._scanning:
            return
        # The directory currently awaiting a reply was popped from pending;
        # keep it so resume() re-issues the request instead of silently
        # skipping the in-flight subtree. A late reply is rejected by token.
        if self._inflight is not None:
            self._index.pending.appendleft(self._inflight)
            self._inflight = None
        self.invalidate()
        self._scanning = False
        self._stopped = True
        self.updated.emit()

    def resume(self) -> None:
        if not self._active or self._scanning or not self._session_id:
            return
        self._stopped = False
        self._scanning = True
        self.updated.emit()
        self._next_dir(self._token)

    def retry_unread(self) -> None:
        if not self._active or self._scanning or not self._unread or not self._session_id:
            return
        self._index.pending.extend(self._unread)
        self._unread.clear()
        self._stopped = False
        self._scanning = True
        self.updated.emit()
        self._next_dir(self._token)

    def matching_entries(self, query: str) -> list[dict[str, Any]]:
        if not self._active:
            return []
        return self._index.matches(query)

    def _next_dir(self, token: int) -> None:
        if token != self._token or not self._scanning:
            return
        if not self._index.pending:
            self._scanning = False
            self._request_id = 0
            self.updated.emit()
            return
        dir_id, parent_parts = self._index.pending.popleft()
        self._inflight = (dir_id, parent_parts)
        state = {"replied": False, "request_id": 0}

        def _received(result: Any, error: str) -> None:
            if state["replied"]:
                return
            state["replied"] = True
            if token != self._token or not self._scanning:
                if self._request_id and self._request_id == state["request_id"]:
                    self._request_id = 0
                return
            # Only clear the id owned by this request (synchronous callbacks
            # run before request() returns, so state["request_id"] is still 0).
            if self._request_id and (
                not state["request_id"] or self._request_id == state["request_id"]
            ):
                self._request_id = 0
            if self._inflight == (dir_id, parent_parts):
                self._inflight = None
            entries = directory_entries(result)
            if not error and entries is not None:
                self._index.visited += 1
                for item in entries:
                    self._index.add(item, parent_parts)
            else:
                self._unread.append((dir_id, parent_parts))
            self.updated.emit()
            self._next_dir(token)

        req = self._engine.request("listDir", {"sessionId": self._session_id, "dirId": str(dir_id)}, _received)
        state["request_id"] = req or 0
        if state["replied"]:
            # Synchronous callback: the call settled during request().  If the
            # scan is still active and no newer request claimed the slot, keep
            # the returned id so invalidate() can still cancel it.
            if token == self._token and self._scanning and not self._request_id:
                self._request_id = req or 0
            return
        if token == self._token:
            self._request_id = req or 0
            if not req:
                if self._inflight == (dir_id, parent_parts):
                    self._inflight = None
                self._unread.append((dir_id, parent_parts))
                self._scanning = False
                self.updated.emit()
