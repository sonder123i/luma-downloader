"""Connect parse results, task bindings and completions to the history store.

The bridge is the only place where queue/engine events become history writes.
It keeps the UI responsive when the database is unavailable and remembers
completions that arrive before a task id has been bound.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .history import (
    reopen_url_for,
    SOURCES,
    HistoryConflictError,
    HistoryEntry,
    HistoryFile,
    HistoryStorageError,
    HistoryStore,
    Source,
)

HISTORY_UNAVAILABLE = "历史记录不可用，下载队列仍会正常工作。"


class HistoryBridge(QObject):
    """Own the history database and gate every write."""

    changed = Signal()
    failed = Signal(str)

    def __init__(self, db_path: Path, parent=None):
        super().__init__(parent)
        self.db_path = Path(db_path)
        self.error = ""
        self.store: HistoryStore | None = None
        self._pending: dict[tuple[str, str], tuple[Path, dict]] = {}
        try:
            self.store = HistoryStore(self.db_path)
        except HistoryStorageError as error:
            self.error = f"{HISTORY_UNAVAILABLE}（{error}）"

    @property
    def available(self) -> bool:
        return self.store is not None

    def close(self) -> None:
        if self.store is not None:
            self.store.close()
            self.store = None

    def _fail(self, message: str) -> None:
        self.error = message
        self.failed.emit(message)

    def record_parsed(
        self, source: Source, reopen_url: str | None, title: str = ""
    ) -> str | None:
        """Record a successful parse and return its stable history id."""
        if self.store is None:
            return None
        safe_url = reopen_url_for(source, reopen_url)
        try:
            try:
                history_id = self.store.record_parsed(
                    source=source, reopen_url=safe_url, title=title or ""
                )
            except ValueError:
                # A credential or a net-disk password survived the filter:
                # keep the parse for file lookup without saving the address.
                history_id = self.store.record_parsed(
                    source=source, reopen_url=None, title=title or ""
                )
        except ValueError:
            return None
        except HistoryStorageError as error:
            self._fail(f"历史记录写入失败：{error}")
            return None
        self.changed.emit()
        return history_id

    def bind(self, history_id: str | None, task_id: str | None) -> bool:
        """Bind an accepted task id to a history record."""
        if self.store is None or not history_id or not task_id:
            return False
        try:
            self.store.bind_task(history_id=history_id, task_id=task_id)
        except HistoryConflictError as error:
            self._fail(f"任务关联失败，已保留原历史记录：{error}")
            return False
        except (HistoryStorageError, ValueError) as error:
            self._fail(f"历史记录写入失败：{error}")
            return False
        self._flush_pending(task_id)
        self.changed.emit()
        return True

    def _flush_pending(self, task_id: str) -> None:
        for key in [key for key, (_, data) in self._pending.items()
                    if key[1] == task_id or data.get("parent_id") == task_id]:
            source, completed_id = key
            path, task = self._pending[key]
            # _complete removes the entry once it is written or rejected;
            # a storage failure keeps it for a later retry.
            self._complete(source, completed_id, path, None, task)

    def _complete(
        self,
        source: Source,
        task_id: str,
        path: Path,
        completed_at: datetime | None,
        task: dict,
    ) -> str | None:
        if self.store is None:
            return None
        try:
            result = self.store.record_completed(
                source=source,
                task_id=task_id,
                file_path=path,
                completed_at=completed_at, task=task,
            )
        except HistoryStorageError as error:
            self._fail(f"历史记录写入失败：{error}")
            return None
        except ValueError:
            return None
        if result == "unbound":
            # The engine can report a completion before the enqueue reply
            # reaches the UI; keep the first reported path until bind() retries
            # the write. A later conflicting event must not replace it.
            self._pending.setdefault((source, task_id), (path, task))
        elif result == "recorded":
            self._pending.pop((source, task_id), None)
            self.changed.emit()
        else:
            self._pending.pop((source, task_id), None)
        return result

    def observe(self, task: dict, source: str | None = None) -> str | None:
        """Record a completed task that carries a final file path."""
        if self.store is None or not isinstance(task, dict):
            return None
        if task.get("status") != "completed":
            return None
        file_path = task.get("filePath")
        task_id = task.get("id")
        source = source or task.get("provider")
        if not task_id or source not in SOURCES or not file_path:
            return None
        path = Path(str(file_path))
        if not path.is_absolute():
            return None
        return self._complete(source, task_id, path, None, task)

    def backfill(self, tasks, source: str | None = None) -> int:
        """Record completions of already-bound tasks after a restart."""
        recorded = 0
        for task in tasks or ():
            if self.observe(task, source) == "recorded":
                recorded += 1
        return recorded

    def set_title(self, history_id, title):
        try:
            if self.store and self.store.set_title(history_id, title):
                self.changed.emit()
        except HistoryStorageError as error:
            self._fail(str(error))

    def remove(self, history_id):
        try:
            if self.store and self.store.remove(history_id):
                self.changed.emit()
                return True
        except HistoryStorageError as error:
            self._fail(str(error))
        return False

    def relocate(self, entry: HistoryEntry, file: HistoryFile, target: Path, *, confirmed=False,
                 expected_stamp=None) -> bool:
        if self.store is None:
            return False
        try:
            if not self.store.relocate(entry, file, Path(target), confirmed=confirmed, expected_stamp=expected_stamp):
                return False
        except (HistoryStorageError, OSError, ValueError, TypeError):
            return False
        self.changed.emit()
        return True

    def search(
        self, query: str = "", *, source: Source | None = None
    ) -> tuple[HistoryEntry, ...]:
        if self.store is None:
            return ()
        try:
            return self.store.search(query, source=source)
        except HistoryStorageError as error:
            self._fail(f"历史记录读取失败：{error}")
            return ()
