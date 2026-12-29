"""Qt bridge for the Windows General Download workspace (route: files).

All network probes and batch imports run on background Python threads and post
results back via Qt signals (queued connections), so the UI thread never blocks.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, Property, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from .input_parser import parse_batch
from .manager import DownloadManager
from .presentation import SpeedSampler, TakeoverPolicy, category_folder, format_eta, format_size, format_speed
from .transport import redact_url


class FileTaskModel(QAbstractListModel):
    ROLES = {
        Qt.ItemDataRole.UserRole + 1: "taskId",
        Qt.ItemDataRole.UserRole + 2: "filename",
        Qt.ItemDataRole.UserRole + 3: "category",
        Qt.ItemDataRole.UserRole + 4: "status",
        Qt.ItemDataRole.UserRole + 5: "statusText",
        Qt.ItemDataRole.UserRole + 6: "progress",  # -1 means unknown
        Qt.ItemDataRole.UserRole + 7: "sizeText",
        Qt.ItemDataRole.UserRole + 8: "downloadedText",
        Qt.ItemDataRole.UserRole + 9: "speedText",
        Qt.ItemDataRole.UserRole + 10: "etaText",
        Qt.ItemDataRole.UserRole + 11: "engineUsed",
        Qt.ItemDataRole.UserRole + 12: "errorText",
        Qt.ItemDataRole.UserRole + 13: "canPause",
        Qt.ItemDataRole.UserRole + 14: "canResume",
        Qt.ItemDataRole.UserRole + 15: "canCancel",
        Qt.ItemDataRole.UserRole + 16: "canOpen",
        Qt.ItemDataRole.UserRole + 17: "canRetry",
        Qt.ItemDataRole.UserRole + 18: "priority",
        Qt.ItemDataRole.UserRole + 19: "checked",
        Qt.ItemDataRole.UserRole + 20: "rangeSupported",
        Qt.ItemDataRole.UserRole + 21: "saveDir",
        Qt.ItemDataRole.UserRole + 22: "needsLink",
    }
    _map = {k: v for k, v in ROLES.items()}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []
        self._checked: set[str] = set()

    def roleNames(self) -> dict[int, QByteArray]:
        return {k: QByteArray(v.encode("utf-8")) for k, v in self._map.items()}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()].get(self._map.get(role, ""))

    def get(self, row: int) -> dict:
        if 0 <= row < len(self._rows):
            return dict(self._rows[row])
        return {}

    def replace_rows(self, rows: list[dict]) -> None:
        # Preserve scroll position & avoid jumping rows by matching taskIds in place
        # when the ordered id sequence is unchanged (pure speed/byte refresh).
        old_ids = [r["taskId"] for r in self._rows]
        new_ids = [r["taskId"] for r in rows]
        if old_ids and old_ids == new_ids:
            for i, row in enumerate(rows):
                self._rows[i] = row
                self.dataChanged.emit(self.index(i, 0), self.index(i, 0), [Qt.ItemDataRole.DisplayRole])
        elif old_ids and set(old_ids) == set(new_ids):
            # Same set, order changed: emit full reset only on explicit reorder.
            self.beginResetModel()
            self._rows = list(rows)
            self.endResetModel()
        else:
            self.beginResetModel()
            self._rows = list(rows)
            self.endResetModel()

    def toggle(self, task_id: str) -> bool:
        if task_id in self._checked:
            self._checked.discard(task_id)
            checked = False
        else:
            self._checked.add(task_id)
            checked = True
        for i, r in enumerate(self._rows):
            if r["taskId"] == task_id:
                r["checked"] = checked
                self.dataChanged.emit(self.index(i, 0), self.index(i, 0))
                break
        return checked

    def set_all_checked(self, checked: bool) -> None:
        self._checked = {r["taskId"] for r in self._rows} if checked else set()
        self.beginResetModel()
        for r in self._rows:
            r["checked"] = r["taskId"] in self._checked
        self.endResetModel()

    def invert_checked(self) -> None:
        for r in self._rows:
            tid = r["taskId"]
            if tid in self._checked:
                self._checked.discard(tid)
            else:
                self._checked.add(tid)
            r["checked"] = tid in self._checked
        self.beginResetModel()
        self.endResetModel()

    def checked_ids(self) -> list[str]:
        return [row["taskId"] for row in self._rows if row["taskId"] in self._checked]


def _redact_batch_text(text: str) -> str:
    """Redact credentials, queries and fragments from any batch preview row."""
    if not text:
        return ""
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", text):
        return redact_url(text)
    cleaned = re.sub(r"[A-Za-z][A-Za-z0-9+.-]*://\S+", lambda m: redact_url(m.group(0)), text)
    return cleaned.split("?", 1)[0].split("#", 1)[0]


class BatchItemModel(QAbstractListModel):
    ROLES = {
        Qt.ItemDataRole.UserRole + 1: "rowKey",
        Qt.ItemDataRole.UserRole + 2: "url",
        Qt.ItemDataRole.UserRole + 3: "status",
        Qt.ItemDataRole.UserRole + 4: "reason",
        Qt.ItemDataRole.UserRole + 5: "category",
        Qt.ItemDataRole.UserRole + 6: "checked",
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []
        self._exec_urls: dict[int, str] = {}

    def roleNames(self):
        return {k: QByteArray(v.encode("utf-8")) for k, v in self.ROLES.items()}

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        return self._rows[index.row()].get(self.ROLES.get(role, ""))

    def set_items(self, items: list[dict]) -> None:
        self.beginResetModel()
        self._rows = []
        self._exec_urls = {}
        for i, item in enumerate(items):
            exec_url = item.get("url") or ""
            raw_display = exec_url or item.get("raw", "")
            status = item.get("status", "")
            if status == "valid" and exec_url:
                self._exec_urls[i] = exec_url
            self._rows.append({
                "rowKey": i, "url": _redact_batch_text(raw_display),
                "status": status, "reason": item.get("reason", ""),
                "category": item.get("category", "file"),
                "checked": bool(item.get("selected") and status == "valid"),
            })
        self.endResetModel()

    def toggle(self, index: int) -> None:
        if 0 <= index < len(self._rows):
            if self._rows[index]["status"] != "valid":
                return
            self._rows[index]["checked"] = not self._rows[index]["checked"]
            self.dataChanged.emit(self.index(index, 0), self.index(index, 0))

    def check_all(self, mode: str) -> None:
        for r in self._rows:
            if r["status"] != "valid":
                r["checked"] = False
            elif mode == "all":
                r["checked"] = True
            elif mode == "none":
                r["checked"] = False
            elif mode == "invert":
                r["checked"] = not r["checked"]
        self.beginResetModel()
        self.endResetModel()

    def selected_entries(self) -> list[tuple[int, str]]:
        out = []
        for r in self._rows:
            if r["checked"] and r["status"] == "valid":
                raw = self._exec_urls.get(r["rowKey"])
                if raw:
                    out.append((r["rowKey"], raw))
        return out

    def selected_urls(self) -> list[str]:
        return [u for _, u in self.selected_entries()]

    def mark_submitted(self, succeeded_keys: set[int]) -> None:
        if not succeeded_keys:
            return
        self.beginResetModel()
        for r in self._rows:
            if r["rowKey"] in succeeded_keys:
                r["checked"] = False
                r["status"] = "existing"
                r["reason"] = "已创建任务"
                self._exec_urls.pop(r["rowKey"], None)
        self.endResetModel()


class DownloadBridge(QObject):
    """Mounted as QML context property `files`."""

    tasksChanged = Signal()
    modelChanged = Signal()
    statusChanged = Signal()
    previewChanged = Signal()
    batchChanged = Signal()
    detailsChanged = Signal()
    batchPageRequested = Signal()
    speedSamplesChanged = Signal()
    toast = Signal(str, str)

    _ui_signal = Signal(str, object)

    def __init__(self, data_dir: str | Path | None = None, settings: Any = None, parent=None) -> None:
        super().__init__(parent)
        self._settings_store = settings
        base_dir = Path(data_dir) if data_dir else (Path.home() / "LumaData")
        self._mgr = DownloadManager(base_dir / "general_downloads")
        self._model = FileTaskModel(self)
        self._batch_model = BatchItemModel(self)
        self._batch_preview_dirty = False
        self._filter_status = "all"
        self._filter_category = "all"
        self._search = ""
        self._sort_key = "created"
        self._page_tab = 0
        self._busy = False
        self._notice = ""
        self._error_text = ""
        self._preview_info: dict[str, Any] = {}
        self._preview_snapshot: dict[str, Any] = {}
        self._preview_url = ""
        self._probe_seq = 0
        self._preview_open = False
        self._preview_advanced = False
        self._selected_task_id = ""
        self._detail: dict[str, Any] = {}
        self._sampler = SpeedSampler(120)
        self._page_visible = True
        self._reduce_motion = False
        self._tick_count = 0
        self._seen_completed: set[str] = set()
        self._pending_open_dirs: list[str] = []
        self._notified_keys: set[str] = set()
        self._max_concurrent_cfg = self._mgr.settings().get("max_concurrent_tasks", 3)

        self._enabled = self._read_pref("filesDownloadEnabled", True)
        self._clipboard_enabled = self._read_pref("filesClipboardEnabled", False)
        self._category_rules = self._read_pref("filesCategoryRules", {}) or {}

        self._mgr.on_changed(self._on_mgr_changed)
        self._ui_signal.connect(self._on_ui_signal)
        self._mgr.start()

        self._last_storage_error = self._mgr.storage_error
        self._last_schedule_error = self._mgr.schedule_error
        self._dirty = True
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(400)
        self._poll_timer.timeout.connect(self._tick)
        self._poll_timer.start()

        # Browser inbox hook: attached by RealStageController via attach_inbox()
        self._inbox = None

    # ------------------------------------------------------------------ helpers
    def _read_pref(self, key: str, default):
        store = self._settings_store
        if store is None:
            return default
        try:
            return store.get(key, default) if hasattr(store, "get") else getattr(store, "_values", {}).get(key, default)
        except Exception:
            return default

    def _write_pref(self, key: str, value) -> None:
        store = self._settings_store
        if store is None:
            return
        try:
            store.set(key, value)
        except Exception:
            try:
                store._values[key] = value
            except Exception:
                pass

    def _post_ui(self, kind: str, payload: Any) -> None:
        self._ui_signal.emit(kind, payload)

    @Slot(str, object)
    def _on_ui_signal(self, kind: str, payload: Any) -> None:
        if kind == "probe_ok":
            req_id, public_info, snapshot = payload
            if req_id != self._probe_seq or not self._preview_open:
                return
            self._busy = False
            self._preview_info = dict(public_info)
            self._preview_snapshot = dict(snapshot)
            self._preview_open = True
            self._error_text = ""
            self.previewChanged.emit()
            self.statusChanged.emit()
        elif kind == "probe_err":
            req_id, msg = payload
            if req_id != self._probe_seq:
                return
            self._busy = False
            self._error_text = str(msg)
            self._preview_open = False
            self._preview_info = {}
            self._preview_snapshot = {}
            self.previewChanged.emit()
            self.statusChanged.emit()
        elif kind == "completed_batch":
            self._handle_completion_action(payload)
        elif kind == "created":
            count, errs = payload
            self._preview_open = False
            self._preview_info = {}
            self._preview_snapshot = {}
            self.previewChanged.emit()
            if errs:
                self._notice = f"已创建 {count} 个任务，{errs} 项未创建（{self._last_create_err[:60]}）"
            else:
                self._notice = f"已创建 {count} 个下载任务"
            self._error_text = ""
            self.statusChanged.emit()
        self._refresh_model()

    def _handle_completion_action(self, tasks: list) -> None:
        action = self._mgr.settings().get("completion_action", "status")
        if action == "open_dir":
            dirs = sorted({t.get("saveDir") for t in tasks if t.get("saveDir")})
            for d in dirs[:2]:  # Cap popups to at most 2 folders per batch
                QDesktopServices.openUrl(QUrl.fromLocalFile(d))
        elif action == "notify":
            self.toast.emit(f"{len(tasks)} 个文件下载完成", "info")

    def _on_mgr_changed(self) -> None:
        # Coalesce rapid worker progress callbacks into the next UI timer tick.
        self._dirty = True

    # ------------------------------------------------------------------ timers
    def _tick(self) -> None:
        if self._dirty or self._page_visible:
            self._refresh_model()
            self._dirty = False
        if self._page_visible:
            completed_now = []
            for t in self._mgr.list_tasks():
                if t.get("status") == "completed" and t["taskId"] not in self._seen_completed:
                    self._seen_completed.add(t["taskId"])
                    completed_now.append(t)
            if completed_now and self._mgr.settings().get("completion_action") != "status":
                self._handle_completion_action(completed_now)
        # Speed curve sampling; lower frequency when page hidden (every 3s vs 300ms)
        self._tick_count += 1
        hidden_div = 10 if not self._page_visible else 1
        if self._reduce_motion:
            hidden_div = max(hidden_div, 10)
        if self._tick_count % hidden_div == 0:
            active_speed = sum(float(t.get("speedBps") or 0) for t in self._mgr.list_tasks()
                               if t.get("status") == "running")
            paused = self._mgr.get_task(self._selected_task_id) if self._selected_task_id else None
            if paused and paused.get("status") == "paused" and not active_speed:
                self._sampler.record(0.0, paused=True, visible=self._page_visible)
            else:
                task_speed = float(paused.get("speedBps") or 0) if paused else 0.0
                val = task_speed if (self._selected_task_id and paused and paused["status"] in ("running", "paused")) else active_speed
                self._sampler.record(val, paused=False, visible=self._page_visible)
            self.speedSamplesChanged.emit()

    def _format_rows(self) -> list[dict]:
        rows = []
        for t in self._mgr.list_tasks(public=True):
            if self._filter_status != "all":
                st = self._filter_status
                if st == "downloading" and t["status"] not in ("running", "probing"):
                    continue
                if st == "waiting" and t["status"] not in ("queued",):
                    continue
                if st == "paused" and t["status"] not in ("paused",):
                    continue
                if st == "completed" and t["status"] != "completed":
                    continue
                if st == "failed" and t["status"] not in ("failed", "cancelled"):
                    continue
                if st == "scheduled" and t["status"] != "scheduled":
                    continue
            if self._filter_category != "all" and t.get("category") != self._filter_category:
                continue
            if self._search and self._search.lower() not in (t.get("filename") or "").lower():
                continue
            size = t.get("size")
            dl = int(t.get("downloadedBytes") or 0)
            prog = (min(1.0, dl / size) if size else -1.0) if t["status"] == "running" else (
                1.0 if t["status"] == "completed" and size else -1.0)
            speed = float(t.get("speedBps") or 0) if t["status"] in ("running", "probing") else 0.0
            eta = None
            if size and speed > 1024 and t["status"] == "running":
                eta = max(0.0, (size - dl) / speed)
            rows.append({
                "taskId": t["taskId"], "filename": t.get("filename") or "download",
                "category": t.get("category") or "other", "status": t["status"],
                "statusText": t.get("statusText") or t["status"],
                "progress": -1.0 if prog is None else prog,
                "sizeText": format_size(size), "downloadedText": format_size(dl),
                "speedText": format_speed(speed) if t["status"] in ("running", "probing") else ("—" if t["status"] == "paused" else format_speed(0)),
                "etaText": format_eta(eta), "engineUsed": t.get("engineUsed") or t.get("engineRequested") or "auto",
                "errorText": t.get("errorMessage") or "",
                "canPause": t["status"] in ("running", "probing", "queued", "scheduled"),
                "canResume": t["status"] in ("paused", "failed", "cancelled"),
                "needsLink": t["status"] == "paused" and t.get("errorCode") == "auth_required",
                "canCancel": t["status"] not in ("completed", "cancelled"),
                "canOpen": t["status"] == "completed",
                "canRetry": t["status"] in ("failed", "cancelled"),
                "priority": int(t.get("priority", 1)),
                "checked": t["taskId"] in self._model._checked,
                "rangeSupported": bool(t.get("rangeSupported")),
                "saveDir": t.get("saveDir") or "",
                "_speedBps": speed,
            })
        key = self._sort_key
        if key == "name":
            rows.sort(key=lambda r: r["filename"].lower())
        elif key == "size":
            rows.sort(key=lambda r: self._raw_size(r), reverse=True)
        elif key == "speed":
            rows.sort(key=lambda r: r["_speedBps"], reverse=True)
        return rows

    @staticmethod
    def _raw_size(r):
        import re
        m = re.match(r"([\d.]+)\s*(B|KB|MB|GB|TB)", r["sizeText"])
        if not m:
            return 0
        return float(m.group(1)) * (1024 ** ("B", "KB", "MB", "GB", "TB").index(m.group(2)))

    def _refresh_model(self) -> None:
        self._model.replace_rows(self._format_rows())
        self.tasksChanged.emit()
        self.modelChanged.emit()
        storage_err = self._mgr.storage_error
        schedule_err = self._mgr.schedule_error
        if storage_err != self._last_storage_error or schedule_err != self._last_schedule_error:
            self._last_storage_error = storage_err
            self._last_schedule_error = schedule_err
            self.statusChanged.emit()
        if self._selected_task_id:
            self._detail = self._build_detail(self._selected_task_id)
            self.detailsChanged.emit()

    # ------------------------------------------------------------------ props
    @Property(QObject, constant=True)
    def model(self):
        return self._model

    @Property(QObject, constant=True)
    def batchModel(self):
        return self._batch_model

    @Property(bool, notify=statusChanged)
    def enabled(self):
        return self._enabled and not self._mgr.storage_error

    @Property(bool, notify=statusChanged)
    def clipboardEnabled(self):
        return self._clipboard_enabled

    @Property(bool, notify=statusChanged)
    def busy(self):
        return self._busy

    @Property(str, notify=statusChanged)
    def noticeText(self):
        return self._notice

    @Property(str, notify=statusChanged)
    def errorText(self):
        return self._mgr.storage_error or self._mgr.schedule_error or self._error_text

    @Property("QVariantMap", notify=previewChanged)
    def previewInfo(self):
        return self._preview_info

    @Property(bool, notify=previewChanged)
    def previewOpen(self):
        return self._preview_open

    @Property(str, constant=True)
    def defaultInputUrl(self):
        return ""

    @Property(str, notify=speedSamplesChanged)
    def speedCurveLabel(self):
        return "曲线支持暂停断点显示，窗口隐藏时自动降频采样"

    @Slot(float, result=str)
    def speedTextFormat(self, bps: float) -> str:
        return format_speed(bps)

    @Slot()
    def closePreview(self) -> None:
        self._probe_seq += 1
        self._busy = False
        self._preview_open = False
        self._preview_info = {}
        self._preview_snapshot = {}
        self._preview_url = ""
        self.previewChanged.emit()
        self.statusChanged.emit()

    @Slot()
    def shutdown(self) -> None:
        self._poll_timer.stop()
        self._mgr.shutdown()

    @Slot(str)
    def setPageTab(self, tab: str) -> None:
        self._requested_tab = tab

    @Property("QVariantMap", notify=detailsChanged)
    def detail(self):
        return self._detail

    @Property(str, notify=detailsChanged)
    def selectedTaskId(self):
        return self._selected_task_id

    @Property("QVariantList", notify=speedSamplesChanged)
    def speedSamples(self):
        return self._sampler.series()

    @Property(float, notify=tasksChanged)
    def totalSpeedBps(self):
        return sum(float(t.get("speedBps") or 0) for t in self._mgr.list_tasks() if t.get("status") == "running")

    @Property(int, notify=tasksChanged)
    def activeCount(self):
        return sum(1 for t in self._mgr.list_tasks() if t.get("status") in ("running", "probing"))

    @Property(int, notify=tasksChanged)
    def queuedCount(self):
        return sum(1 for t in self._mgr.list_tasks() if t.get("status") == "queued")

    def active_task_count(self) -> int:
        """Count active/queued/exiting file tasks for safe update/exit checks.

        Returns -1 when task storage is unreadable/in error so callers take the
        conservative confirmation path instead of assuming 0 active tasks.
        """
        if self._mgr.storage_error:
            return -1
        tasks = self._mgr.list_tasks()
        seen: set[str] = set()
        for t in tasks:
            if t.get("status") in ("running", "probing", "queued", "cancelling"):
                seen.add(str(t.get("id") or ""))
        active_map = getattr(self._mgr, "_active", None)
        if isinstance(active_map, dict):
            for tid in list(active_map.keys()):
                seen.add(str(tid))
        return len(seen)

    @Property("QVariantMap", notify=statusChanged)
    def settings(self):
        return self._mgr.settings()

    @Property("QVariantList", notify=statusChanged)
    def engineCapabilities(self):
        return self._mgr.engine_capabilities()

    # ------------------------------------------------------------------ slots
    @Slot(bool)
    def setEnabled(self, enabled: bool) -> None:
        if self._mgr.storage_error:
            self.statusChanged.emit()
            return
        self._enabled = bool(enabled)
        self._write_pref("filesDownloadEnabled", self._enabled)
        self._mgr.update_settings({"manager_enabled": self._enabled})
        self.statusChanged.emit()

    @Slot(bool)
    def setClipboardEnabled(self, enabled: bool) -> None:
        self._clipboard_enabled = bool(enabled)
        self._write_pref("filesClipboardEnabled", self._clipboard_enabled)
        self.statusChanged.emit()

    @Slot(result=str)
    def readClipboardCandidate(self) -> str:
        """Only reads clipboard on explicit user click AND when clipboardEnabled is True."""
        if not self._clipboard_enabled:
            self._notice = "剪贴板识别未开启。"
            self.statusChanged.emit()
            return ""
        cb = QGuiApplication.clipboard()
        text = cb.text() if cb is not None else ""
        entries = parse_batch(text or "")
        valid = [e.url for e in entries if e.status == "valid"]
        return "\n".join(valid[:50])

    @Property(bool, notify=batchChanged)
    def batchPreviewDirty(self) -> bool:
        return self._batch_preview_dirty

    @Slot()
    def invalidateBatchPreview(self) -> None:
        changed = (not self._batch_preview_dirty) or (self._batch_model.rowCount() > 0)
        self._batch_preview_dirty = True
        if self._batch_model.rowCount() > 0:
            self._batch_model.set_items([])
        if changed:
            self.batchChanged.emit()

    @Slot(str, result="QVariantMap")
    def parseBatchPreview(self, text: str) -> dict:
        existing = [t["url"] for t in self._mgr.list_tasks()]
        entries = [e.to_dict() for e in parse_batch(text or "", existing_urls=existing)]
        self._batch_preview_dirty = False
        self._batch_model.set_items(entries)
        valid = sum(1 for e in entries if e["status"] == "valid")
        dup = sum(1 for e in entries if e["status"] in ("duplicate", "existing"))
        invalid = sum(1 for e in entries if e["status"] == "invalid")
        self.batchChanged.emit()
        return {"valid": valid, "duplicate": dup, "invalid": invalid, "total": len(entries)}

    @Slot(int)
    def toggleBatchRow(self, row: int) -> None:
        self._batch_model.toggle(row)
        self.batchChanged.emit()

    @Slot(str)
    def batchSelectMode(self, mode: str) -> None:
        self._batch_model.check_all(mode)
        self.batchChanged.emit()

    @Slot(result=int)
    def batchSelectedCount(self) -> int:
        return len(self._batch_model.selected_urls())

    @Slot(str, str, str, int, result=int)
    def createFromBatch(self, save_dir: str = "", engine: str = "auto", sha256: str = "", connections: int = 0) -> int:
        if self._mgr.storage_error:
            self.statusChanged.emit()
            return 0
        if self._batch_preview_dirty:
            self._error_text = "批量输入已修改，请先点击「解析预览」后再创建任务。"
            self.statusChanged.emit()
            return 0
        entries = self._batch_model.selected_entries()
        if not entries:
            self._error_text = "请至少勾选一个有效链接。"
            self.statusChanged.emit()
            return 0
        target_dir = save_dir or self._mgr.settings().get("save_dir") or str(Path.home() / "Downloads")
        self._last_create_err = ""
        items = [
            {
                "url": url, "save_dir": target_dir,
                "engine": engine or "auto", "expected_sha256": sha256 or "",
                "connections": connections or 0, "category": "file",
                "filename_source": "auto",
            }
            for _row_key, url in entries
        ]
        res = self._mgr.create_tasks_batch(items, auto_start=True)
        ok_ids = res["created_ids"]
        ok_keys = {entries[i][0] for i in res["created_indices"]}
        if res["failed"]:
            first_err = next(iter(res["failed"].values()))
            self._last_create_err = first_err
        if ok_keys:
            self._batch_model.mark_submitted(ok_keys)
            self.batchChanged.emit()
        self._ui_signal.emit("created", (len(ok_ids), max(0, len(entries) - len(ok_ids))))
        return len(ok_ids)

    @Slot(str, str, result="QVariantMap")
    def previewTxtImport(self, path: str = "", save_dir: str = "") -> dict:
        if not path:
            p, _ = QFileDialog.getOpenFileName(None, "选择链接列表 TXT", "", "文本文件 (*.txt);;所有文件 (*)")
            path = p or ""
        if not path:
            return {}
        try:
            raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            self._error_text = "无法读取 TXT 文件。"
            self.statusChanged.emit()
            return {}
        res = self.parseBatchPreview(raw)
        self._notice = f"已从 TXT 导入 {res['total']} 行（有效 {res['valid']}）"
        self.statusChanged.emit()
        return res

    @Slot(str)
    def setFilterStatus(self, status: str) -> None:
        self._filter_status = status or "all"
        self._refresh_model()

    @Slot(str)
    def setFilterCategory(self, category: str) -> None:
        self._filter_category = category or "all"
        self._refresh_model()

    @Slot(str)
    def setSearch(self, text: str) -> None:
        self._search = text or ""
        self._refresh_model()

    @Slot(str)
    def setSortKey(self, key: str) -> None:
        self._sort_key = key or "created"
        self._refresh_model()

    @Slot(bool)
    def setPageVisible(self, visible: bool) -> None:
        self._page_visible = bool(visible)

    @Slot(bool)
    def setReduceMotion(self, reduce: bool) -> None:
        self._reduce_motion = bool(reduce)

    @Slot(str)
    def selectTask(self, task_id: str) -> None:
        self._selected_task_id = task_id or ""
        self._detail = self._build_detail(self._selected_task_id)
        self.detailsChanged.emit()

    def _build_detail(self, task_id: str) -> dict:
        t = self._mgr.get_task(task_id)
        if not t:
            return {}
        full = next((x for x in self._mgr.list_tasks() if x["taskId"] == task_id), {})
        dl = int(t.get("downloadedBytes") or 0)
        elapsed = float(t.get("elapsedSec") or 0)
        avg = dl / elapsed if elapsed > 0 and t["status"] == "completed" else 0.0
        return {
            **t,
            "displayUrl": redact_url(t.get("url") or t.get("displayUrl") or ""),
            "sizeText": format_size(t.get("size")),
            "downloadedText": format_size(dl),
            "speedText": format_speed(t.get("speedBps") or 0) if t["status"] == "running" else "—",
            "avgSpeedText": format_speed(avg) if avg else "待定",
            "peakSpeedText": format_speed(t.get("peakSpeedBps") or 0) if t.get("peakSpeedBps") else "待定",
            "checksumText": ("已验证通过" if t.get("checksumVerified") is True else
                             ("校验失败" if t.get("checksumVerified") is False else
                              ("未提供预期摘要" if t.get("status") == "completed" else "待下载完成后校验"))),
            "completedAtText": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t["completedAt"])) if t.get("completedAt") else "—",
            "etaText": format_eta((t["size"] - dl) / max(1024, t.get("speedBps") or 0)) if t.get("size") and t["status"] == "running" else "待定",
            "segmentInfo": (f"{len(full.get('segments') or [])} 段 · {t.get('connections', 1)} 连接" if full.get("segments") else f"单连接"),
            "errorActionHint": {
                "restart_fresh": "服务器文件或校验值已变化，建议点击「重新下载（全新）」。",
                "change_location": "请更换保存目录或释放磁盘空间后重试。",
                "reauthorize": "链接需要登录或已过期，请重新获取下载地址。",
                "retry": "可点击「重试」从已验证断点继续。",
            }.get(t.get("errorAction"), ""),
        }

    @Slot(str)
    def toggleTaskChecked(self, task_id: str) -> None:
        self._model.toggle(task_id)
        self.tasksChanged.emit()

    @Slot(str)
    def batchSelectTasks(self, mode: str) -> None:
        if mode == "all":
            self._model.set_all_checked(True)
        elif mode == "none":
            self._model.set_all_checked(False)
        elif mode == "invert":
            self._model.invert_checked()
        self.tasksChanged.emit()

    def _targets(self, task_id: str) -> list[str]:
        return [task_id] if task_id else self._model.checked_ids()

    @Slot(str)
    def pauseTask(self, task_id: str = "") -> None:
        self._mgr.pause(self._targets(task_id))

    @Slot(str)
    def resumeTask(self, task_id: str = "") -> None:
        self._mgr.resume(self._targets(task_id))

    @Slot(str, str, result=bool)
    def resumeWithOriginalLink(self, task_id: str, url: str) -> bool:
        return self._mgr.resume_with_original_link(task_id, url)

    @Slot(str)
    def cancelTask(self, task_id: str = "") -> None:
        self._mgr.cancel(self._targets(task_id))

    @Slot(str)
    def retryTask(self, task_id: str = "") -> None:
        self._retry_targets(task_id, fresh=False)

    @Slot(str)
    def restartFresh(self, task_id: str = "") -> None:
        self._retry_targets(task_id, fresh=True)

    def _retry_targets(self, task_id: str, *, fresh: bool) -> None:
        ids = self._targets(task_id)
        accepted = self._mgr.retry(ids, fresh=fresh)
        self._notice = "" if accepted == len(ids) else "部分任务未重新排队，请核对任务状态、原始链接或校验值。"
        self.statusChanged.emit()

    @Slot(str)
    def removeTask(self, task_id: str = "") -> None:
        ids = self._targets(task_id)
        self._mgr.remove(ids, delete_file=False)
        remaining = sum(self._mgr.get_task(tid) is not None for tid in ids)
        self._notice = f"{remaining} 项未移除，请等待写入结束后重试。" if remaining else ""
        self._refresh_model()
        self.statusChanged.emit()

    @Slot(int, str)
    def setPriority(self, priority: int, task_id: str = "") -> None:
        if isinstance(priority, bool):
            return
        try:
            prio = int(priority)
        except (TypeError, ValueError):
            return
        if task_id is not None and not isinstance(task_id, str):
            return
        self._mgr.set_priority(self._targets(task_id or ""), prio)

    @Slot(int, str)
    def setTaskPriority(self, priority: int, task_id: str = "") -> None:
        self.setPriority(priority, task_id)

    @Slot(int, str)
    def setTaskSpeedLimit(self, bps: int, task_id: str = "") -> None:
        if isinstance(bps, bool):
            return
        try:
            limit = int(bps)
        except (TypeError, ValueError):
            return
        if task_id is not None and not isinstance(task_id, str):
            return
        targets = self._targets(task_id) if task_id else None
        self._mgr.set_speed_limit(targets, limit)
        self.statusChanged.emit()

    @Slot("QVariantMap")
    def updateSettings(self, patch: dict) -> None:
        patch = dict(patch or {})
        if "category_rules" in patch:
            self._category_rules = patch.pop("category_rules") or {}
            self._write_pref("filesCategoryRules", self._category_rules)
        self._mgr.update_settings(patch)
        self.statusChanged.emit()
        self._refresh_model()

    @Slot(str, result=str)
    def chooseSaveDir(self, current: str = "") -> str:
        d = QFileDialog.getExistingDirectory(None, "选择保存目录", current or "")
        return d or current

    @Slot(str, str, result="QVariantMap")
    def previewDownload(self, url: str, engine: str = "auto") -> None:
        self._start_probe(url, engine)
        return {}

    def _start_probe(self, url: str, engine: str = "auto") -> None:
        if self._mgr.storage_error:
            self.statusChanged.emit()
            return {}
        urls = [u.strip() for u in (url or "").splitlines() if u.strip()]
        if not urls:
            self._error_text = "请输入下载链接。"
            self.statusChanged.emit()
            return {}
        if len(urls) > 1:
            self._probe_seq += 1
            self._busy = False
            self._preview_open = False
            self._preview_info = {}
            self._preview_snapshot = {}
            self.previewChanged.emit()
            self.statusChanged.emit()
            self.parseBatchPreview("\n".join(urls))
            return {}
        single = urls[0]
        self._probe_seq += 1
        req_id = self._probe_seq
        self._preview_url = single
        self._preview_snapshot = {}
        self._preview_info = {
            "probeId": req_id, "displayUrl": redact_url(single),
            "filename": Path(single.split("?")[0].rstrip("/")).name or "探测中…",
            "sizeText": "探测中…", "loading": True, "engine": engine, "engineLabel": "自动选择",
        }
        self._preview_open = True
        self._error_text = ""
        self._busy = True
        self.previewChanged.emit()
        self.statusChanged.emit()

        def worker():
            try:
                info = self._mgr.probe_url(single)
                plan_text = ("智能分段（支持 Range）" if info.get("range_supported") and (info.get("size") or 0) >= 8 * 1024 * 1024
                             else "单连接（小文件）" if (info.get("size") or 0) < 4 * 1024 * 1024 and info.get("size") is not None
                             else "单连接顺序下载")
                engine_label = {"auto": "自动", "native": "原生引擎", "aria2": "aria2（可选）"}.get(engine, engine)
                snapshot = {
                    "probeId": req_id, "url": single, "filename": info.get("filename") or "download",
                    "size": info.get("size"), "etag": info.get("etag") or "",
                    "mime_type": info.get("mime_type") or "", "category": info.get("category") or "other",
                    "range_supported": bool(info.get("range_supported")),
                    "resume_supported": bool(info.get("resume_supported")),
                    "engine": engine,
                }
                public_info = {
                    k: v for k, v in info.items() if k != "url"
                }
                public_info.update({
                    "probeId": req_id,
                    "displayUrl": redact_url(single),
                    "sizeText": format_size(info.get("size")),
                    "engine": engine, "engineLabel": engine_label,
                    "strategyText": plan_text,
                    "resumeText": "支持断点续传" if info.get("resume_supported") else "仅支持单连接完整下载",
                    "domain": redact_url(single).split("://")[-1].split("/")[0],
                    "loading": False,
                })
                self._post_ui("probe_ok", (req_id, public_info, snapshot))
            except Exception as exc:
                msg = getattr(exc, "message", None) or "无法获取文件信息，请检查链接或网络。"
                self._post_ui("probe_err", (req_id, msg))

        threading.Thread(target=worker, daemon=True, name="luma-file-probe").start()
        return {}

    @Slot(str, str, str, str, str, int, float, result=str)
    @Slot(str, str, str, str, str, int, float, int, result=str)
    def confirmPreview(self, filename: str = "", save_dir: str = "", engine: str = "auto",
                       conflict: str = "rename", sha256: str = "", connections: int = 0,
                       schedule_at: float = 0, probe_id: int = 0) -> str:
        if self._mgr.storage_error:
            self.statusChanged.emit()
            return ""
        if not self._preview_open or not self._preview_info or self._preview_info.get("loading"):
            return ""
        snap = dict(self._preview_snapshot or self._preview_info)
        current_id = int(snap.get("probeId") or 0)
        if current_id and current_id != self._probe_seq:
            return ""
        if probe_id and current_id and int(probe_id) != current_id:
            return ""
        url = snap.get("url") or self._preview_url
        if not url:
            return ""
        self._probe_seq += 1
        self._preview_open = False
        self._preview_info = {}
        self._preview_snapshot = {}
        self.previewChanged.emit()
        folder = save_dir.strip() or self._mgr.settings().get("save_dir") or str(Path.home() / "Downloads")
        folder_path = Path(folder)
        rules_cat = category_folder(str(folder_path), snap.get("category") or "other", self._category_rules)
        manual_name = filename.strip()
        items = [{
            "url": url, "filename": manual_name or snap.get("filename") or "download",
            "filename_source": "manual" if manual_name else "auto",
            "save_dir": rules_cat, "size": snap.get("size"), "etag": snap.get("etag") or "",
            "mimeType": snap.get("mime_type") or "", "category": snap.get("category") or "other",
            "range_supported": bool(snap.get("range_supported")),
            "resume_supported": bool(snap.get("resume_supported")),
            "engine": engine or snap.get("engine") or "auto",
            "conflict_policy": conflict or "rename", "expected_sha256": sha256.strip(),
            "connections": connections or self._mgr.settings().get("default_connections", 4),
            "schedule_start": float(schedule_at) if schedule_at else 0.0,
        }]
        ids = self.createTasks(items)
        return ids[0] if ids else ""

    def createTasks(self, items: list[dict]) -> list[str]:
        self._last_create_err = ""
        res = self._mgr.create_tasks_batch(items, auto_start=True)
        ok = res["created_ids"]
        if res["failed"]:
            self._last_create_err = next(iter(res["failed"].values()))
        self._ui_signal.emit("created", (len(ok), max(0, len(items) - len(ok))))
        return ok

    @Slot(list, result=list)
    def createBatchTasks(self, items: list) -> list:
        return self.createTasks([dict(i) for i in items if isinstance(i, dict)])

    @Slot(str)
    def openTaskFile(self, task_id: str) -> None:
        t = self._mgr.get_task(task_id)
        if not t or t.get("status") != "completed":
            return
        self._open_task_target(t, folder=False)

    @Slot(str)
    def openTaskFolder(self, task_id: str) -> None:
        t = self._mgr.get_task(task_id)
        if t:
            self._open_task_target(t, folder=True)

    def _open_task_target(self, task: dict, *, folder: bool) -> None:
        unavailable = "目录不可用，请检查路径和访问权限。" if folder else "文件已被移动或删除，无法直接打开。"
        refused = "系统无法打开目录。" if folder else "系统无法打开文件，请检查默认应用。"
        directory = task.get("saveDir")
        name = task.get("filename")
        target = Path(directory) if directory else None
        if not folder:
            target = target / name if target and name else None
        try:
            available = target and (target.is_dir() if folder else target.is_file())
        except OSError:
            available = False
        if not available:
            message = unavailable
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            message = refused
        elif self._notice == getattr(self, "_last_open_error", None):
            message = ""
        else:
            return
        self._last_open_error = message
        self._notice = message
        self.statusChanged.emit()

    # ------------------------------------------------------------------ browser inbox integration
    def attach_inbox(self, inbox) -> None:
        self._inbox = inbox
        inbox.changed.connect(self._on_inbox_changed)

    def _on_inbox_changed(self) -> None:
        # Read-only notification: consumption happens only when user confirms
        # via RealStageController.resolveExtensionOffer (preserves Inbox idempotency).
        if not self._inbox or not getattr(self._inbox, "file_urls", None):
            return
        n = len(self._inbox.file_urls)
        self._notice = f"浏览器投递了 {n} 个文件链接，请确认投递后创建下载。"
        self.statusChanged.emit()

