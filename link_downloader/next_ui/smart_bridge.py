"""Qt bridge for the unified Smart Resource & Automation workspace (S01–S08).

Mounted as QML context property ``smart`` and as ``ctrl.smartBridge``.
Owns one ``SmartRuntime`` (SQLite ``smart_library.sqlite3`` in data_dir) and
subscribes to existing queue/download managers for incremental product ingest.
Never alters legacy HistoryStore schema or deletes user files.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QByteArray, QObject, Property, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog

from ..smartlib import organizer, templates
from ..smartlib.identity import clean_id, identity_from_url, redact_text, resource_identity
from ..smartlib.ingest import Ingester, import_comic_records
from ..smartlib.model import ResourceQuery
from ..smartlib.runtime import SmartRuntime
from ..smartlib.subscriptions import state_label


def _fmt_bytes(n) -> str:
    if not n or n <= 0:
        return "—"
    f = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if f < 1024 or unit == "TB":
            return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return "—"


def _fmt_time(ts) -> str:
    if not ts:
        return "—"
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


class DictListModel(QAbstractListModel):
    def __init__(self, fields: list[str], parent=None):
        super().__init__(parent)
        self._fields = list(fields)
        self._map = {f: f for f in fields}
        self._roles = {Qt.ItemDataRole.UserRole + 1 + i: f.encode() for i, f in enumerate(fields)}
        self._rows: list[dict] = []

    def roleNames(self) -> dict[int, QByteArray]:
        return self._roles

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        key = self._roles.get(role, b"").decode()
        return self._rows[index.row()].get(key)

    def set_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_at(self, i: int) -> dict:
        if 0 <= i < len(self._rows):
            return self._rows[i]
        return {}


class SmartBridge(QObject):
    # Internal cross-thread delivery signal (auto queued to this QObject's thread).
    _workerDone = Signal(object, object)
    _hostEvent = Signal(str, object)
    _managerChanged = Signal()
    changed = Signal()
    facetsChanged = Signal()
    detailChanged = Signal()
    selectionChanged = Signal()
    precheckChanged = Signal()
    organizeChanged = Signal()
    shelfChanged = Signal()
    chaptersChanged = Signal()
    subChanged = Signal()
    presetChanged = Signal()
    ruleChanged = Signal()
    settingsChanged = Signal()
    toast = Signal(str, str)

    def __init__(self, data_dir: Path, *, settings=None, video_queue=None, history_bridge=None,
                 files_manager=None, comic_bridge=None, runtime: SmartRuntime | None = None, parent=None) -> None:
        super().__init__(parent)
        self._data_dir = Path(data_dir)
        self._runtime = runtime or SmartRuntime(self._data_dir)
        self.rt = self._runtime
        self._settings = settings
        self._video_queue = video_queue
        self._history_bridge = history_bridge
        self._files_manager = files_manager
        self._comic_bridge = comic_bridge
        self._closed = False
        self._worker_busy = False
        self._precheck_preset_id = ""
        self._host_lock = threading.RLock()
        self._queue_track: dict[str, dict] = {}
        self._worker_threads: set = set()
        self._hostEvent.connect(self._on_host_event_queued, Qt.ConnectionType.QueuedConnection)
        self._managerChanged.connect(self._on_files_manager_changed_qt, Qt.ConnectionType.QueuedConnection)
        if video_queue is not None:
            for tid, t in (getattr(video_queue, "tasks", {}) or {}).items():
                if isinstance(t, dict):
                    self._queue_track[str(tid)] = {"status": str(t.get("status") or ""), "gen": 0}

        # List state
        self._category = "all"
        self._query = ""
        self._sort = "updated_desc"
        self._view_mode = "grid"
        self._group_mode = "none"
        self._page = 0
        self._page_size = 60
        self._total = 0
        self._selected_id = ""
        self._multi_selected: set[str] = set()
        self._facets = self.rt.store.facets()

        # Models
        self._model = DictListModel([
            "resourceId", "title", "workTitle", "author", "sourceId", "contentType",
            "cover", "formatText", "qualityText", "sizeText", "stateText", "summaryState",
            "favorite", "tagsText", "updatedText", "selected", "multiChecked", "itemKey", "missingAttachments",
        ], self)
        self._group_model = DictListModel([
            "groupId", "title", "author", "sourceId", "cover", "itemCount", "downloadedCount",
            "favorite", "following", "statusText", "contentType",
        ], self)
        self._precheck_model = DictListModel([
            "id", "title", "status", "statusLabel", "suggested", "checked", "position", "reason", "matchLevel",
        ], self)
        self._organize_model = DictListModel([
            "resourceId", "title", "src", "target", "ok", "error", "warningsText", "conflictResolved", "crossVolume",
        ], self)
        self._shelf_model = DictListModel([
            "workId", "title", "author", "sourceId", "cover", "downloadedCount", "knownTotal",
            "knownTotalExact", "latestChapter", "updateState", "pendingCount", "missingCount",
            "favorite", "following", "followState", "statusText",
        ], self)
        self._chapter_model = DictListModel([
            "key", "chapterId", "groupId", "title", "status", "statusText", "language", "checked", "locator",
        ], self)
        self._sub_model = DictListModel([
            "subscriptionId", "url", "title", "sourceId", "enabled", "mode", "actionMode",
            "state", "statusText", "freshCount", "pendingCount", "seenCount", "usedToday", "dailyLimit", "lastCheckedText", "detail",
        ], self)
        self._preset_model = DictListModel([
            "presetId", "name", "builtin", "contentType", "summary", "isDefault",
        ], self)
        self._rule_model = DictListModel([
            "ruleId", "name", "enabled", "summary", "lastOutcome", "lastRunText", "templateId",
        ], self)
        self._run_model = DictListModel([
            "runId", "ruleId", "outcome", "startedText", "detail",
        ], self)

        # Precheck state
        self._precheck_all: list[dict] = []
        self._precheck_selected: set[str] = set()
        self._precheck_undo: list[str] | None = None
        self._precheck_filter = ""
        self._precheck_summary = ""
        self._precheck_hidden_count = 0
        self._precheck_counts = {}

        # Organize state
        self._organize_preview: dict | None = None
        self._organize_generation = 0
        self._organize_busy = False
        self._organize_summary = "尚未生成整理预览（预览不会移动任何文件）"
        self._last_organize_run = ""

        # Bookshelf state
        self._book_category = "all"
        self._active_work_id = ""
        self._chapter_selection: list[str] = []
        self._chapter_checked: set[str] = set()

        self._detail: dict = {}
        self._template_preview_text = ""
        self._rule_preview_text = ""

        # Bind background ingest from existing managers
        self.rt.bind_existing_sources(
            history_db=getattr(history_bridge, "db_path", None) if history_bridge else None,
            video_queue=video_queue, files_manager=files_manager, comic_bridge=comic_bridge,
        )
        if video_queue is not None and hasattr(video_queue, "changed"):
            video_queue.changed.connect(self._on_video_queue_changed)
        if files_manager is not None and hasattr(files_manager, "on_changed"):
            try:
                files_manager.on_changed(self._on_files_manager_changed)
            except Exception:
                pass
        if comic_bridge is not None and hasattr(comic_bridge, "set_smart_event_sink"):
            try:
                comic_bridge.set_smart_event_sink(self._on_comic_task_event)
            except Exception:
                pass
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(1500)
        self._sync_timer.timeout.connect(self._live_sync_now)
        self._refresh_all()

        # Background periodic pump (claims reconcile + subscription due bookkeeping)
        self._pump_timer = QTimer(self)
        self._pump_timer.setInterval(30000)
        self._pump_timer.timeout.connect(self._pump)
        self._pump_timer.start()
        if self.rt.automation_ready():
            self._prime_host_baseline()

    # ------------------------------------------------------------------
    # Live ingestion from queues + host event bridge (automation)
    # ------------------------------------------------------------------
    def _schedule_live_sync(self) -> None:
        if not self._closed:
            self._sync_timer.start()

    def _prime_host_baseline(self) -> None:
        """Treat currently existing tasks as already seen when automation turns on."""
        try:
            if self._video_queue is not None:
                self.rt.prime_host_tasks("video", list(getattr(self._video_queue, "tasks", {}).values()))
            if self._files_manager is not None:
                self.rt.prime_host_tasks("general", self._files_manager.list_tasks())
        except Exception:
            pass

    def _on_video_queue_changed(self, task=None) -> None:
        if self._closed:
            return
        self._schedule_live_sync()
        if not isinstance(task, dict) or not task.get("id"):
            return
        tid = str(task.get("id") or "")
        status = str(task.get("status") or "")
        with self._host_lock:
            tr = self._queue_track.setdefault(tid, {"status": "", "gen": 0})
            prev = str(tr.get("status") or "")
            if prev in ("completed", "failed", "skipped", "cancelled") and status in (
                    "queued", "running", "paused", "cancelling", "downloading", "probing"):
                tr["gen"] = int(tr.get("gen", 0)) + 1
            tr["status"] = status
            gen = int(tr.get("gen", 0))
        # Automation defaults OFF: only hand status-of-interest events to the bridge
        # when automation is explicitly enabled and not paused.
        if status not in ("queued", "completed", "failed", "partial_failed"):
            return
        if self.rt.automation_ready():
            payload = dict(task)
            payload["_hostGen"] = gen
            self._hostEvent.emit("video", payload)

    def _on_files_manager_changed(self) -> None:
        # May be invoked from a DownloadManager worker thread: only emit a Qt
        # signal so QTimer scheduling happens on the bridge thread.
        if self._closed:
            return
        self._managerChanged.emit()

    @Slot()
    def _on_files_manager_changed_qt(self) -> None:
        if not self._closed:
            # Library auto-ingest runs regardless of the automation switch.
            self._schedule_live_sync()

    def _on_comic_task_event(self, payload) -> None:
        if self._closed or not isinstance(payload, dict):
            return
        self._schedule_live_sync()
        if self.rt.automation_ready():
            self._hostEvent.emit("comic", dict(payload))

    @Slot(str, object)
    def _on_host_event_queued(self, kind: str, payload) -> None:
        """Runs on the Qt thread (queued signal). Drops stale/late host callbacks."""
        if self._closed or not isinstance(payload, dict) or not self.rt.automation_ready():
            return
        if kind == "video":
            q = self._video_queue
            if q is None:
                return
            tid = str(payload.get("id") or "")
            cur = getattr(q, "tasks", {}).get(tid)
            if not isinstance(cur, dict):
                return
            with self._host_lock:
                cur_gen = int((self._queue_track.get(tid) or {}).get("gen", 0))
            payload_gen = payload.get("_hostGen")
            if isinstance(payload_gen, int) and not isinstance(payload_gen, bool) and payload_gen != cur_gen:
                return  # late callback from an older task generation
            cur_status = str(cur.get("status") or "")
            if payload.get("status") == "queued":
                if cur_status in ("paused", "cancelled"):
                    return  # user paused/cancelled before creation was processed
            elif cur_status != payload.get("status"):
                return
        elif kind == "general":
            mgr = self._files_manager
            if mgr is None or not hasattr(mgr, "get_task"):
                return
            tid = str(payload.get("taskId") or "")
            cur = mgr.get_task(tid)
            if not isinstance(cur, dict) or cur.get("status") != payload.get("status"):
                return
        elif kind == "comic":
            cb = self._comic_bridge
            if cb is None:
                return
            tid = str(payload.get("taskId") or "")
            t = (getattr(cb, "_tasks", {}) or {}).get(tid)
            if not isinstance(t, dict) or (t.get("row") or {}).get("status") != payload.get("status"):
                return
        try:
            res = self.rt.observe_host_task(kind, payload)
        except Exception:
            return
        if res:
            self._schedule_live_sync()

    def _live_sync_now(self) -> None:
        if self._closed:
            return
        active = self.rt.automation_ready()

        def work():
            try:
                stats = {}
                host_general = None
                if self._video_queue is not None:
                    tasks = list(getattr(self._video_queue, "tasks", {}).values())
                    n = sum(1 for t in tasks if self.rt.observe_video_task(t))
                    if n:
                        stats["video"] = n
                if self._files_manager is not None:
                    from ..smartlib.ingest import import_general_tasks
                    ts = self._files_manager.list_tasks()
                    res = import_general_tasks(ts, self.rt.store)
                    stats["general"] = res.get("imported", 0)
                    if active:
                        host_general = ts
                # Comics from DownloadHistory receipts
                if self._comic_bridge is not None and getattr(self._comic_bridge, "_history", None) is not None:
                    res = import_comic_records(self._comic_bridge._history.list_records(), self.rt.store)
                    stats["comic"] = res.get("imported", 0)
                return {"stats": stats, "hostGeneral": host_general}
            except Exception as exc:  # noqa: BLE001
                return {"stats": {}, "error": redact_text(str(exc))[:80]}

        self._run_worker(work, self._on_live_sync_done)

    def _on_live_sync_done(self, payload) -> None:
        if not isinstance(payload, dict):
            return
        result = payload.get("result")
        if not isinstance(result, dict):
            return
        stats = result.get("stats") if "stats" in result else result
        host_general = result.get("hostGeneral")
        if host_general and self.rt.automation_ready():
            for t in host_general:
                self._on_host_event_queued("general", t)
        if stats and not payload.get("error") and any(stats.values()):
            self.refresh()

    def _run_worker(self, fn, callback) -> None:
        # QTimer.singleShot(0, ...) invoked on a plain Python thread never fires
        # because that thread has no Qt event loop. Use a Qt signal bound to a
        # single persistent bridge slot so delivery is queued onto the Qt thread.
        if getattr(self, "_pending_callbacks", None) is None:
            self._pending_callbacks = {}
            self._pending_lock = threading.Lock()
            self._workerDone.connect(self._dispatch_worker_result, Qt.ConnectionType.QueuedConnection)
        bridge = self

        def runner():
            result = None
            error = ""
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                error = redact_text(str(exc))[:200]
            finally:
                try:
                    with bridge._host_lock:
                        bridge._worker_threads.discard(threading.current_thread())
                except Exception:
                    pass
            payload = {"result": result, "error": error}
            key = uuid.uuid4().hex
            with bridge._pending_lock:
                bridge._pending_callbacks[key] = callback
            bridge._workerDone.emit(key, payload)
        t = threading.Thread(target=runner, daemon=True, name="smart-bridge-work")
        with self._host_lock:
            self._worker_threads.add(t)
        t.start()

    @Slot(str, object)
    def _dispatch_worker_result(self, key: str, payload) -> None:
        if self._closed or not hasattr(self, "_pending_callbacks"):
            return
        with self._pending_lock:
            cb = self._pending_callbacks.pop(key, None)
        if cb is not None:
            cb(payload)

    # ------------------------------------------------------------------
    # Properties exposed to QML
    # ------------------------------------------------------------------
    @Property(QObject, constant=True)
    def model(self): return self._model

    @Property(QObject, constant=True)
    def groupModel(self): return self._group_model

    @Property(QObject, constant=True)
    def precheckModel(self): return self._precheck_model

    @Property(QObject, constant=True)
    def organizeModel(self): return self._organize_model

    @Property(QObject, constant=True)
    def shelfModel(self): return self._shelf_model

    @Property(QObject, constant=True)
    def chapterModel(self): return self._chapter_model

    @Property(QObject, constant=True)
    def subscriptionModel(self): return self._sub_model

    @Property(QObject, constant=True)
    def presetModel(self): return self._preset_model

    @Property(QObject, constant=True)
    def ruleModel(self): return self._rule_model

    @Property(QObject, constant=True)
    def runModel(self): return self._run_model

    @Property(str, notify=changed)
    def category(self): return self._category

    @Property(str, notify=changed)
    def queryText(self): return self._query

    @Property(str, notify=changed)
    def sortField(self): return self._sort

    @Property(str, notify=changed)
    def viewMode(self): return self._view_mode

    @Property(str, notify=changed)
    def groupMode(self): return self._group_mode

    @Property(int, notify=changed)
    def totalCount(self): return self._total

    @Property(int, notify=changed)
    def pageIndex(self): return self._page

    @Property(int, notify=changed)
    def pageCount(self): return max(1, (self._total + self._page_size - 1) // self._page_size)

    @Property(int, notify=selectionChanged)
    def multiSelectedCount(self): return len(self._multi_selected)

    @Property(str, notify=selectionChanged)
    def selectedId(self): return self._selected_id

    @Property("QVariantMap", notify=facetsChanged)
    def facets(self): return self._facets

    @Property("QVariantMap", notify=detailChanged)
    def detail(self): return self._detail

    @Property(bool, notify=changed)
    def workerBusy(self): return self._worker_busy

    # Precheck properties
    @Property(str, notify=precheckChanged)
    def precheckSummary(self): return self._precheck_summary

    @Property(str, notify=precheckChanged)
    def precheckPresetId(self): return self._precheck_preset_id

    @Property("QVariantList", notify=presetChanged)
    def precheckPresetChoices(self):
        out = [{"presetId": "", "name": "按类型默认", "summary": "类型默认方案 + 系统默认参数"}]
        for p in self.rt.presets.list():
            if str(p.get("contentType") or "*") in ("video", "audio", "image", "comic", "file", "*"):
                out.append({"presetId": p["presetId"], "name": p["name"], "summary": p["summary"]})
        return out

    @Property(int, notify=precheckChanged)
    def precheckSelectedCount(self): return len(self._precheck_selected)

    @Property(int, notify=precheckChanged)
    def precheckHiddenSelectedCount(self): return self._precheck_hidden_count

    @Property(bool, notify=precheckChanged)
    def precheckCanUndo(self): return self._precheck_undo is not None

    # Organize properties
    @Property(str, notify=organizeChanged)
    def organizeSummary(self): return self._organize_summary

    @Property(bool, notify=organizeChanged)
    def canUndoOrganize(self): return bool(self._last_organize_run) and not self._organize_busy

    @Property(bool, notify=organizeChanged)
    def canExecuteOrganize(self):
        return not self._organize_busy and bool(self._organize_preview and self._organize_preview.get("actionable"))

    # Bookshelf / subscription / preset / rule properties
    @Property(str, notify=shelfChanged)
    def bookCategory(self): return self._book_category

    @Property("QVariantList", notify=shelfChanged)
    def groups(self):
        w = self.rt.bookshelf
        # Available group filter list for current comic work from catalog.
        if not self._active_work_id:
            return []
        c, _ = self.rt.store.group_by("work", limit=1)
        cat = self.rt.store.conn.execute("SELECT extra_json FROM works WHERE work_id=?", (self._active_work_id,)).fetchone()
        import json as _j
        try:
            gs = _j.loads(cat[0] or "{}").get("groups") or []
        except Exception:
            gs = []
        out = [{"groupId": "", "title": "全部分组"}]
        for g in gs:
            if isinstance(g, dict):
                out.append({"groupId": g.get("groupId", ""), "title": g.get("title") or g.get("groupId") or ""})
        return out

    @Property(int, notify=chaptersChanged)
    def chapterCheckedCount(self): return len(self._chapter_checked)

    @Property(bool, notify=ruleChanged)
    def globalAutomationEnabled(self):
        return bool(self.rt.settings.get("automation_enabled", False))

    @Property(bool, notify=ruleChanged)
    def globalAutomationPaused(self):
        return bool(self.rt.settings.get("subscriptions_paused", False))

    @Property(str, notify=ruleChanged)
    def rulePreviewText(self): return self._rule_preview_text

    @Property("QVariantMap", notify=settingsChanged)
    def settings(self): return dict(self.rt.settings)

    @Property(str, notify=presetChanged)
    def templatePreviewText(self): return self._template_preview_text

    # ------------------------------------------------------------------
    # Core refresh and filtering
    # ------------------------------------------------------------------
    def _refresh_all(self):
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        try:
            self._facets = self.rt.store.facets()
        except Exception:
            pass
        facets_changed = True
        if self._group_mode != "none":
            total_g, rows_g = self.rt.store.group_by(self._group_mode, limit=120)
            self._group_model.set_rows(rows_g)
            self._total = total_g
            self._model.set_rows([])
        else:
            now = time.time()
            q = ResourceQuery(
                category=self._category, query=self._query, sort=self._sort,
                limit=self._page_size, offset=self._page * self._page_size,
            )
            if self._category == "recent":
                q.sort = "downloaded_desc"
            elif self._category == "opened":
                q.sort = "opened_desc"
            total, resources = self.rt.store.query(q)
            self._total = total
            max_page = max(0, (total - 1) // self._page_size)
            if self._page > max_page:
                self._page = max_page
                total, resources = self.rt.store.query(ResourceQuery(
                    category=self._category, query=self._query, sort=self._sort,
                    limit=self._page_size, offset=self._page * self._page_size))
            rows = []
            for r in resources:
                best = r.best_artifact()
                cover = r.cover_local or ""
                if not cover and best and best.format_name in ("jpg", "jpeg", "png", "webp") and best.file_state in ("ok", "moved"):
                    cover = best.locator
                quality_txt = (best.quality if best and best.quality else (best.quality and f"{best.quality}" or "") or "") if best else ""
                if best and best.quality and str(best.quality).isdigit():
                    quality_txt = f"{best.quality}p"
                st_label = {
                    "ok": "可用", "unchecked": "未检查", "missing": "原路径不存在",
                    "moved": "已移动", "volume_offline": "设备未连接", "dir_inaccessible": "目录不可访问",
                    "permission_denied": "权限失效", "uri_revoked": "URI 授权失效", "content_changed": "内容已变化",
                    "hash_mismatch": "摘要不符", "suspect_corrupt": "疑似损坏", "incomplete": "未完成下载",
                }.get(best.file_state if best else "none", "异常")
                rows.append({
                    "resourceId": r.resource_id, "title": r.title or r.chapter_title or r.work_title or "未命名",
                    "workTitle": r.work_title, "author": r.author, "sourceId": r.source_id,
                    "contentType": r.content_type, "cover": cover,
                    "formatText": (Path(best.locator).suffix.upper().lstrip(".") or best.format_name.upper()) if best and best.locator_type == "path" else (best.format_name.upper() if best else "—"),
                    "qualityText": quality_txt,
                    "sizeText": _fmt_bytes(best.size if best else None),
                    "stateText": st_label, "summaryState": r.summary_state(),
                    "favorite": r.favorite, "tagsText": " · ".join(r.tags[:4]),
                    "updatedText": _fmt_time(r.downloaded_at or r.updated_at),
                    "selected": r.resource_id == self._selected_id,
                    "multiChecked": r.resource_id in self._multi_selected,
                    "itemKey": r.item_key, "missingAttachments": r.missing_attachments,
                })
            self._model.set_rows(rows)
        self.facetsChanged.emit()
        self.changed.emit()
        self.selectionChanged.emit()
        self._refresh_shelf()
        self._refresh_subs()
        self._refresh_presets()
        self._refresh_rules()

    @Slot(str)
    def setCategory(self, cat: str) -> None:
        if cat != self._category:
            self._category = cat
            self._page = 0
            self.refresh()

    @Slot(str)
    def setQueryText(self, text: str) -> None:
        if text != self._query:
            self._query = text[:200]
            self._page = 0
            self.refresh()

    @Slot(str)
    def setSort(self, sort: str) -> None:
        if sort in ("updated_desc", "downloaded_desc", "opened_desc", "title_asc", "size_desc", "size_asc", "order_asc") and sort != self._sort:
            self._sort = sort
            self.refresh()

    @Slot(str)
    def setViewMode(self, mode: str) -> None:
        if mode in ("grid", "list") and mode != self._view_mode:
            self._view_mode = mode
            self.refresh()

    @Slot(str)
    def setGroupMode(self, mode: str) -> None:
        if mode in ("none", "work", "author", "source") and mode != self._group_mode:
            self._group_mode = mode
            self._page = 0
            self.refresh()

    @Slot(int)
    def goPage(self, page: int) -> None:
        p = max(0, min(page, self.pageCount - 1))
        if p != self._page:
            self._page = p
            self.refresh()

    @Slot()
    def nextPage(self): self.goPage(self._page + 1)

    @Slot()
    def prevPage(self): self.goPage(self._page - 1)

    @Slot(str)
    def selectResource(self, rid: str) -> None:
        self._selected_id = rid if self.rt.store.get_resource(rid) is not None else ""
        self._refresh_detail()
        self.refresh()
        self.detailChanged.emit()
        self.selectionChanged.emit()

    def _refresh_detail(self) -> None:
        r = self.rt.store.get_resource(self._selected_id) if self._selected_id else None
        if r is None:
            self._detail = {}
            return
        tasks = self.rt.store.tasks_for_resource(r.resource_id)
        arts = []
        for a in r.artifacts:
            arts.append({
                "artifactId": a.artifact_id, "format": a.format_name, "quality": a.quality,
                "sizeText": _fmt_bytes(a.size), "locator": a.locator, "fileState": a.file_state,
                "integrity": a.integrity, "variantKey": a.variant_key, "taskId": a.source_task_id,
            })
        self._detail = {
            "resourceId": r.resource_id, "title": r.title, "workTitle": r.work_title,
            "author": r.author, "sourceId": r.source_id, "contentType": r.content_type,
            "sourceUrl": r.source_url, "favorite": r.favorite, "tags": r.tags,
            "summaryState": r.summary_state(), "missingAttachments": r.missing_attachments,
            "artifacts": arts, "tasks": tasks,
            "taskSummary": (", ".join(tasks[:4]) + (" …" if len(tasks) > 4 else "")) if tasks else "无关联任务标识（旧历史或手动导入）",
        }

    @Slot(str)
    def toggleMultiSelect(self, rid: str) -> None:
        if rid in self._multi_selected:
            self._multi_selected.discard(rid)
        else:
            self._multi_selected.add(rid)
        self.refresh()

    @Slot()
    def clearMultiSelect(self) -> None:
        self._multi_selected.clear()
        self.refresh()

    @Slot()
    def selectPageAll(self) -> None:
        for row in self._model._rows:
            self._multi_selected.add(row["resourceId"])
        self.refresh()

    def _target_ids(self) -> list[str]:
        if self._multi_selected:
            return list(self._multi_selected)
        return [self._selected_id] if self._selected_id else []

    # ------------------------------------------------------------------
    # Resource actions (open / favorite / tag / remove record only / relocate)
    # ------------------------------------------------------------------
    @Slot()
    def openSelected(self) -> None:
        r = self.rt.store.get_resource(self._selected_id) if self._selected_id else None
        if r is None:
            self.toast.emit("请先选择一项资源", "info")
            return
        art = r.best_artifact() or next((a for a in r.artifacts if a.published), None)
        if art is None:
            self.toast.emit("该资源暂无可用成品文件，不会重新下载", "warn")
            return
        if art.locator_type == "path" and not Path(art.locator).is_file():
            self.toast.emit(f"文件当前不可打开（{art.file_state}），请先检查或重新定位，不会自动重下", "warn")
            return
        self.rt.store.touch_opened(r.resource_id)
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(art.locator))
            self.toast.emit("已交给系统默认程序打开", "info")
        except Exception as exc:  # noqa: BLE001
            self.toast.emit(f"打开失败：{redact_text(str(exc))[:60]}（文件未受影响）", "warn")
        self.refresh()

    @Slot()
    def revealSelected(self) -> None:
        r = self.rt.store.get_resource(self._selected_id) if self._selected_id else None
        if r is None:
            return
        art = r.best_artifact() or (r.artifacts[0] if r.artifacts else None)
        if art is None or art.locator_type != "path":
            return
        folder = art.locator
        try:
            if sys.platform.startswith("win"):
                subprocess.Popen(["explorer", f"/select,{os.path.normpath(folder)}"])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(folder).parent)))
        except OSError:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(folder).parent)))

    @Slot()
    def openSourceUrl(self) -> None:
        url = self._detail.get("sourceUrl") or ""
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))

    @Slot("QVariantList", bool)
    def setFavorite(self, ids, favorite: bool) -> None:
        targets = [str(x) for x in ids] or self._target_ids()
        if not targets:
            return
        self.rt.store.set_favorite(targets, favorite)
        self.refresh()
        self._refresh_detail()
        self.detailChanged.emit()

    @Slot("QVariantList", str)
    def addTag(self, ids, tag: str) -> None:
        t = (tag or "").strip()
        if not t:
            return
        self.rt.store.set_tags([str(x) for x in ids] or self._target_ids(), add=[t])
        self.refresh()
        self._refresh_detail()
        self.detailChanged.emit()
        self.toast.emit(f"已添加标签「{t[:20]}」", "info")

    @Slot(str, str)
    def relocateArtifact(self, artifact_id: str, path: str) -> None:
        path = (path or "").strip()
        if not artifact_id or not path:
            return
        p = Path(path)
        if not p.is_file():
            self.toast.emit("所选文件不存在，未改变关联", "warn")
            return
        try:
            self.rt.store.relocate_artifact(artifact_id, str(p.resolve()))
            self.refresh()
            self._refresh_detail()
            self.detailChanged.emit()
            self.toast.emit("已重新定位文件", "info")
        except ValueError as exc:
            self.toast.emit(str(exc), "warn")

    @Slot()
    def pickRelocateSelected(self) -> None:
        arts = self._detail.get("artifacts") or []
        if not arts:
            return
        start = arts[0].get("locator") or str(Path.home())
        chosen, _ = QFileDialog.getOpenFileName(None, "选择该资源的新文件位置", str(Path(start).parent))
        if chosen:
            self.relocateArtifact(arts[0]["artifactId"], chosen)

    @Slot("QVariantList")
    def removeFromLibrary(self, ids) -> None:
        targets = [str(x) for x in ids] or self._target_ids()
        if not targets:
            return
        n = self.rt.store.remove_from_library(targets)
        self._multi_selected.clear()
        self._selected_id = ""
        self._detail = {}
        self.refresh()
        self.detailChanged.emit()
        self.toast.emit(f"已从资源库移出 {n} 条记录，本地文件全部保留", "info")

    @Slot()
    def recheckAllAsync(self) -> None:
        self._worker_busy = True
        self.changed.emit()

        def work():
            with self.rt.lock:
                return self.rt.store.recheck_files(None, deep_hash=False)

        def done(res):
            self._worker_busy = False
            self.changed.emit()
            if res.get("error"):
                self.toast.emit(f"检查未完成：{res['error']}", "warn")
            else:
                st = res["result"] or {}
                summary = " · ".join(f"{k}:{v}" for k, v in st.items()) or "无成品需检查"
                self.toast.emit(f"文件检查完成：{summary[:120]}", "info")
            self.refresh()
        self._run_worker(work, done)

    @Slot()
    def syncAllSourcesAsync(self) -> None:
        self._worker_busy = True
        self.changed.emit()
        hist_db = Path(getattr(self._history_bridge, "db_path", self._data_dir / "history.sqlite3"))
        comic_bridge = self._comic_bridge
        comic_hist_path = Path(comic_bridge._history.path) if comic_bridge and getattr(comic_bridge, "_history", None) is not None else None
        vq = self._video_queue
        fm = self._files_manager

        def work():
            vtasks = list(getattr(vq, "tasks", {}).values()) if vq is not None else None
            gtasks = fm.list_tasks() if fm is not None else None
            with self.rt.lock:
                s = self.rt.sync_from_sources(
                    history_db=hist_db if hist_db.exists() else None,
                    video_tasks=vtasks, general_tasks=gtasks,
                    comic_history_path=comic_hist_path,
                )
            return s

        def done(res):
            self._worker_busy = False
            self.changed.emit()
            self.refresh()
            self.toast.emit("已同步旧历史、视频、通用文件和漫画入库记录", "info")
        self._run_worker(work, done)

    # ------------------------------------------------------------------
    # S02 Pre-download check (selection preserved under filtering)
    # ------------------------------------------------------------------
    @Slot(str, result=str)
    def precheckJson(self, json_text: str) -> str:
        """Accept JSON list of candidates or a single page URL (synthetic expansion for single URL only)."""
        try:
            data = json.loads(json_text) if json_text.strip() else []
        except ValueError:
            return "JSON 解析失败，请检查候选列表格式"
        if isinstance(data, str):
            data = [{"url": data, "title": data}]
        if not isinstance(data, list):
            return "候选数据必须是数组"
        return self._run_precheck_items(data)

    @Slot("QVariantList", result=str)
    def precheckItems(self, items: list) -> str:
        clean_items = []
        for it in items[:20000]:
            if isinstance(it, dict):
                clean_items.append(dict(it))
            elif isinstance(it, str):
                clean_items.append({"url": it, "title": it})
        return self._run_precheck_items(clean_items)

    def _run_precheck_items(self, items: list) -> str:
        # Hydrate URLs into stable identities so matching uses source IDs.
        hydrated = []
        for idx, raw in enumerate(items[:20000]):
            if not isinstance(raw, dict):
                continue
            it = dict(raw)
            url = str(it.get("url") or "")
            if url and (not it.get("workKey") or not it.get("sourceId")):
                auto = identity_from_url(url, content_type=it.get("contentType"))
                if auto:
                    it.setdefault("sourceId", auto["sourceId"])
                    it.setdefault("workKey", auto["workKey"])
                    if not it.get("itemKey") and not it.get("part") and auto["itemKey"] != "main":
                        it["itemKey"] = auto["itemKey"]
            it.setdefault("contentType", "video")
            it.setdefault("title", f"条目 {idx + 1}")
            it["_origIndex"] = idx
            hydrated.append(it)
        chk = self.rt.dedup.check_collection(hydrated)
        # Preserve candidate references by id
        by_id = {self.rt.dedup.check_collection([c])["rows"][0]["id"]: c for c in hydrated}
        # Faster: compute ids via dedup private helper once (same key logic).
        from ..smartlib.dedup import _candidate_key
        id_to_cand = {}
        for i, c in enumerate(hydrated):
            k = _candidate_key(c) or f"idx:{i}"
            id_to_cand[k] = c
        self._precheck_all = chk["allRows"] = []
        # Rebuild full unfiltered rows directly from match_candidate for filtering-independent modes.
        full_rows = []
        for i, c in enumerate(hydrated):
            m = self.rt.dedup.match_candidate(c)
            cid = m["key"] or f"idx:{i}"
            m["id"] = cid
            m["cand"] = c
            m["title"] = c.get("title") or cid
            m["position"] = i
            m["suggested"] = m["status"] in ("not_downloaded", "file_missing", "file_corrupt")
            full_rows.append(m)
        self._precheck_all = full_rows
        self._precheck_selected = {r["id"] for r in full_rows if r["suggested"]}
        self._precheck_undo = None
        self._precheck_filter = ""
        self._apply_precheck_filter()
        return ""

    def _apply_precheck_filter(self) -> None:
        from ..smartlib.dedup import DedupEngine, MATCH_STATUSES
        counts = {s: sum(1 for r in self._precheck_all if r["status"] == s) for s in MATCH_STATUSES}
        ft = self._precheck_filter.strip().lower()
        visible = [r for r in self._precheck_all if not ft or ft in r["title"].lower() or ft in r["status"]]
        vis_ids = {r["id"] for r in visible}
        self._precheck_hidden_count = sum(1 for s in self._precheck_selected if s not in vis_ids)
        self._precheck_counts = counts
        self._precheck_summary = DedupEngine.summary_text(len(self._precheck_all), counts)
        labels = {
            "downloaded_ok": "已下载且可用", "not_downloaded": "未下载", "downloading": "正在下载",
            "needs_check": "需要检查", "file_missing": "文件缺失", "file_corrupt": "文件损坏",
            "can_upgrade": "可升级画质", "missing_attachments": "缺附件", "unknown": "无法可靠判断",
        }
        rows = [{
            "id": r["id"], "title": r["title"], "status": r["status"],
            "statusLabel": labels.get(r["status"], r["status"]),
            "suggested": r["suggested"], "checked": r["id"] in self._precheck_selected,
            "position": r["position"] + 1, "reason": r.get("reason", ""), "matchLevel": r.get("matchLevel", ""),
        } for r in visible]
        self._precheck_model.set_rows(rows)
        self.precheckChanged.emit()

    @Slot(str)
    def setPrecheckFilter(self, text: str) -> None:
        self._precheck_filter = text[:120]
        self._apply_precheck_filter()

    @Slot(str, bool)
    def precheckToggle(self, cid: str, checked: bool) -> None:
        valid = {r["id"] for r in self._precheck_all}
        if cid not in valid:
            return
        self._precheck_undo = sorted(self._precheck_selected)
        if checked:
            self._precheck_selected.add(cid)
        else:
            self._precheck_selected.discard(cid)
        self._apply_precheck_filter()

    @Slot(str)
    def precheckBatchMode(self, mode: str) -> None:
        self._precheck_undo = sorted(self._precheck_selected)
        # Apply mode across ALL rows (not just visible filter) so hiding rows never causes surprise re-add.
        self._precheck_filter = ""
        res = self.rt.dedup.apply_batch_mode(
            {"allRows": self._precheck_all, "selectedIds": sorted(self._precheck_selected)}, mode)
        self._precheck_selected = set(res["selectedIds"])
        self._apply_precheck_filter()

    @Slot(str)
    def setPrecheckPreset(self, preset_id: str) -> None:
        pid = str(preset_id or "")
        if pid and self.rt.presets.get(pid) is None:
            self.toast.emit("所选下载方案不存在", "warn")
            return
        self._precheck_preset_id = pid
        self.precheckChanged.emit()

    def _precheck_base_dir(self) -> str:
        if self._settings is not None and hasattr(self._settings, "get"):
            try:
                dd = self._settings.get("download_dir") or ""
                if dd and Path(str(dd)).is_absolute():
                    return str(dd)
            except Exception:
                pass
        return self._preview_base_dir()

    @Slot()
    def precheckClearAll(self) -> None:
        self._precheck_undo = sorted(self._precheck_selected)
        self._precheck_selected.clear()  # zero stays zero; never auto-refills first item
        self._apply_precheck_filter()

    @Slot()
    def precheckUndoSelection(self) -> None:
        if self._precheck_undo is not None:
            self._precheck_selected = set(self._precheck_undo)
            self._precheck_undo = None
            self._apply_precheck_filter()

    @Slot()
    def precheckClearFilterAndUndo(self) -> None:
        self._precheck_undo = sorted(self._precheck_selected)
        self._precheck_selected = {r["id"] for r in self._precheck_all if r["suggested"]}
        self._apply_precheck_filter()

    @Slot()
    def precheckEnqueueSelected(self) -> None:
        """Enqueue selected items via real queues using durable queue claims (deduped)
        and the selected preset (5-level precedence + capability checks)."""
        rows = [r for r in self._precheck_all if r["id"] in self._precheck_selected]
        enqueued, deduped, failed = 0, 0, 0
        first_fail = ""
        base_dir = self._precheck_base_dir()
        for r in rows:
            cand = r.get("cand") or {}
            claim = self.rt.dedup.claim_key_for(cand)
            ok, _ = self.rt.dedup.try_claim(claim, owner="precheck_manual")
            if not ok:
                deduped += 1
                continue
            if r.get("status") in ("downloading",):
                self.rt.dedup.release_claim(claim)
                deduped += 1
                continue
            ctype = str(cand.get("contentType") or "video")
            task = None
            err = ""
            try:
                if (ctype in ("video", "audio") and self._video_queue is None) or \
                        (ctype == "file" and self._files_manager is None) or \
                        (ctype == "comic" and self._comic_bridge is None):
                    err = "对应下载队列未接入"
                else:
                    res = self.rt.enqueue_manual(ctype, cand, preset_id=self._precheck_preset_id,
                                                 default_directory=base_dir)
                    if res.get("ok"):
                        task = res.get("task")
                    else:
                        err = str(res.get("error") or "")
            except Exception as exc:  # noqa: BLE001
                task = None
                err = f"入队异常：{type(exc).__name__}"
            if isinstance(task, dict) and (task.get("id") or task.get("taskId")):
                enqueued += 1
                self.rt.dedup.commit_claim(claim, str(task.get("id") or task.get("taskId")), state="active")
            else:
                failed += 1
                if err and not first_fail:
                    first_fail = err
                self.rt.dedup.release_claim(claim)
        msg = f"已提交入队 {enqueued} 项 · 去重跳过 {deduped} 项 · 未入队 {failed} 项"
        if first_fail:
            msg += f"（{first_fail[:80]}）"
        self.toast.emit(msg, "info" if failed == 0 else "warn")
        self._schedule_live_sync()

    # ------------------------------------------------------------------
    # S03 Templates & batch organize
    # ------------------------------------------------------------------
    @Slot(str, str, result=str)
    def previewTemplate(self, template: str, category: str = "none") -> str:
        samples = [
            {"标题": "第2话 启程/新篇", "作者": "示例作者", "作品名": "示例作品", "合集": "合集A", "章节名": "启程",
             "序号": 2, "来源": "bilibili", "下载日期": "2026-12-25", "画质": "1080", "格式": "mp4", "扩展名": "mp4", "content_type": "video"},
            {"标题": "同名不同来源（不合并）", "作者": "示例UP", "作品名": "示例作品B", "合集": "", "章节名": "第5话",
             "序号": 5, "来源": "douyin", "下载日期": "2026-12-24", "画质": "720", "格式": "mp4", "扩展名": "mp4", "content_type": "video"},
        ]
        base = self._preview_base_dir()
        lines, errs = [], []
        for s in samples:
            po = templates.plan_output(base_dir=base, template=template, fields=s, ext=s["扩展名"], category=category)
            if po.ok:
                lines.append(f"{po.rel_path}" + (f"  （{'；'.join(po.warnings)}）" if po.warnings else ""))
            else:
                errs.append(po.error)
        self._template_preview_text = "\n".join(lines) if lines else ("错误：" + "; ".join(errs))
        self.presetChanged.emit()
        return self._template_preview_text

    def _preview_base_dir(self) -> str:
        d = self.rt.settings.get("default_base_dir") or ""
        if d and Path(d).is_absolute():
            return d
        # When settings_store provides an explicit download_dir, respect it; otherwise
        # use app data_dir (never silently default to the user's real ~/Downloads).
        if self._settings is not None and hasattr(self._settings, "get"):
            try:
                dd = self._settings.get("download_dir") or ""
                if dd and Path(str(dd)).is_absolute():
                    return str(dd)
            except Exception:
                pass
        return str(self._data_dir)

    @Slot(str, str, str, result=str)
    def saveTemplateSettings(self, template: str, category: str, default_dir: str) -> str:
        if template:
            err = self._check_tpl(template)
            if err:
                return err
        patch = {"template_video": template or self.rt.settings.get("template_video", "")}
        if category in templates.CATEGORIES:
            patch["classify_category"] = category
            patch["auto_classify_enabled"] = category != "none"
        if default_dir and Path(default_dir).is_absolute():
            patch["default_base_dir"] = default_dir
        self.rt.save_settings(patch)
        self.settingsChanged.emit()
        return ""

    def _check_tpl(self, tpl: str) -> str:
        try:
            templates.validate_template(tpl)
            return ""
        except ValueError as e:
            return str(e)

    @Slot()
    def invalidateOrganizePreview(self):
        self._organize_generation += 1
        self._organize_preview = None
        self._organize_model.set_rows([])
        self._organize_summary = "请重新生成整理预览"
        self.organizeChanged.emit()

    @Slot(str, str, str)
    def previewOrganizeSelected(self, template: str, base_dir: str, category: str) -> None:
        if self._organize_busy:
            self.toast.emit("正在核对或整理文件，请稍后再试", "info")
            return
        self.invalidateOrganizePreview()
        ids = self._target_ids()
        if not ids:
            self._organize_summary = "请先勾选或选中需要整理的资源"
            self._organize_preview = None
            self.organizeModel.set_rows([])
            self.organizeChanged.emit()
            return
        target_base = base_dir.strip() or (str(Path(self._detail.get("artifacts", [{}])[0].get("locator", "")).parent) if self._detail.get("artifacts") else str(self._data_dir))
        preview = organizer.preview_organize(self.rt.store, ids, template=template or "{标题}",
                                              base_dir=target_base, category=category, defer_checks=True)
        generation = self._organize_generation
        self._organize_busy = True
        self._organize_summary = "正在核对源文件，尚未移动文件"
        self._show_organize_rows(preview)
        self.organizeChanged.emit()

        def ready(payload):
            self._organize_busy = False
            if generation != self._organize_generation:
                self.organizeChanged.emit()
                return
            checked = payload.get("result") or {}
            if payload.get("error") or not checked.get("ok") or set(ids) != set(self._target_ids()):
                self.invalidateOrganizePreview()
                return
            self._organize_preview = checked
            self._show_organize_rows(checked)
            self._organize_summary = (f"预览 {len(checked['items'])} 项，核对通过 {checked['actionable']} 项，"
                                      f"本次最多执行 {min(500, checked['actionable'])} 项。尚未移动文件。")
            self.organizeChanged.emit()

        self._run_worker(lambda: organizer.check_sources(preview), ready)

    def _show_organize_rows(self, preview):
        self._organize_model.set_rows([{
            "resourceId": it.get("resourceId", ""), "title": it.get("title", ""),
            "src": it.get("src", ""), "target": it.get("target", ""), "ok": bool(it.get("ok")),
            "error": it.get("error", ""), "warningsText": "；".join(it.get("warnings", [])),
            "conflictResolved": bool(it.get("conflictResolved")), "crossVolume": bool(it.get("crossVolume")),
        } for it in preview.get("items", [])])

    @Slot()
    def executeOrganizeConfirmed(self) -> None:
        if not self.canExecuteOrganize:
            self.toast.emit("没有可执行的整理项，请先生成预览", "info")
            return
        preview = self._organize_preview
        if set(self._target_ids()) != {it["resourceId"] for it in preview["items"]}:
            self.invalidateOrganizePreview()
            return
        self._organize_busy = True
        self._organize_preview = None
        self._organize_summary = "正在按预览整理文件"
        self.organizeChanged.emit()

        def work():
            return organizer.execute_organize(self.rt.store, preview, confirmed=True)

        def done(res):
            self._organize_busy = False
            if res.get("error"):
                self._organize_summary = "整理中断，请核对文件位置后重新预览"
                self.organizeChanged.emit()
                self.toast.emit(f"整理失败：{res['error']}", "warn")
                return
            r = res["result"]
            if r["moved"]:
                self._last_organize_run = r["runId"]
            self._organize_summary = f"本次移动 {r['moved']} 项，失败 {r['failed']} 项。"
            if r["failed"]:
                self._organize_summary += "请核对文件和目标目录后重新预览。"
            self.organizeChanged.emit()
            self.refresh()
            self.toast.emit(self._organize_summary, "warn" if r["failed"] else "info")
        self._run_worker(work, done)

    @Slot()
    def undoOrganizeConfirmed(self) -> None:
        if not self.canUndoOrganize:
            return
        run_id = self._last_organize_run
        self._organize_busy = True
        self.invalidateOrganizePreview()

        def work():
            return organizer.undo_organize(self.rt.store, run_id, confirmed=True)

        def done(res):
            self._organize_busy = False
            r = res["result"] or {}
            if r.get("ok"):
                self._organize_summary = f"撤销完成：恢复 {r['undone']} 项，因安全保护跳过 {r['skipped']} 项"
                self._last_organize_run = ""
            else:
                self._organize_summary = f"撤销未执行：{r.get('error', '')}"
            self.organizeChanged.emit()
            self.refresh()
        self._run_worker(work, done)

    # ------------------------------------------------------------------
    # S04 Subscriptions (unified center; legacy Subscriptions stays untouched)
    # ------------------------------------------------------------------
    @Slot(str, str, str, str, bool, result=str)
    def addSubscription(self, url: str, mode: str, action_mode: str, directory: str, confirm_auto: bool) -> str:
        sid, err = self.rt.subscriptions.add(
            url.strip(), mode=mode or "future_only", action_mode=action_mode or "notify_only",
            directory=directory.strip() or self._preview_base_dir(), auto_start=True,
            confirm_auto=confirm_auto)
        if sid:
            # Manual check request (for real sources uses legacy DownloadJob via bridge helper below).
            self.rt.subscriptions.action(sid, "check")
            self._request_real_fetch(sid)
        self.subChanged.emit()
        self.refresh()
        return err

    @Slot(str, result="QVariantMap")
    def subscriptionCapability(self, url: str) -> dict:
        from ..smartlib.subscriptions import source_capability
        return source_capability(url.strip())

    def _request_real_fetch(self, sid: str) -> None:
        """Fetch real Bilibili/Douyin feed via DownloadJob on Qt thread (existing list jobs)."""
        row = self.rt.subscriptions.get_row(sid)
        if row is None:
            return
        epoch = int(row["epoch"] or 0)
        raw_url = str(row["url"] or "")
        if str(row["kind"] or "") == "comic" or "mangadex" in raw_url.lower():
            self._request_comic_fetch(sid, row, epoch)
            return
        try:
            from .. import subscriptions as legacy_subs
            from ..download_job import DownloadJob
            op, page = legacy_subs.source(raw_url)
        except Exception as exc:  # noqa: BLE001
            # Record the failure/backoff so the 30s pump does not loop on the same source.
            self.rt.subscriptions.apply_fetch_result(sid, {
                "status": "error", "epoch": epoch, "errorText": str(exc)})
            self.toast.emit(f"订阅地址识别失败：{redact_text(str(exc))[:50]}", "warn")
            self._refresh_subs()
            return
        job = DownloadJob(self)

        def on_done(frame):
            job.deleteLater()
            if self._closed:
                return
            # Always carry the epoch captured when the request started so a
            # pause/resume during an in-flight fetch makes this result stale.
            if frame.get("kind") != "result":
                self.rt.subscriptions.apply_fetch_result(sid, {
                    "status": "error", "epoch": epoch,
                    "errorText": str(frame.get("diagnostic") or frame.get("text") or "")})
                self._refresh_subs()
                return
            # Convert legacy rows into stable url items; pagination completeness checked by legacy job.
            rows = frame.get("parts" if op == "inspect_parts" else "entries") or []
            items = [{"url": r.get("url", ""), "title": r.get("title") or r.get("name") or ""} for r in rows if isinstance(r, dict) and r.get("url")]
            res = self.rt.subscriptions.apply_fetch_result(sid, {
                "status": "ok", "items": items, "pageComplete": True, "epoch": epoch})
            self.toast.emit(f"订阅检查完成：{res.get('outcome')}，新增 {res.get('newCount', 0)} 项，入队 {res.get('queuedCount', 0)} 项", "info")
            self._refresh_subs()
            self.shelfChanged.emit()

        job.completed.connect(on_done)
        job.start(op, page)

    def _request_comic_fetch(self, sid: str, row, epoch: int) -> None:
        """Fetch a MangaDex chapter catalog for a comic subscription (background worker)."""
        try:
            work_id = str(json.loads(row["comic_work_json"] or "{}").get("workId") or "")
        except (ValueError, TypeError):
            work_id = ""
        target = work_id or str(row["url"] or "")

        def work():
            from ..comics.sources.mangadex import MangaDexSource, default_transport
            src = MangaDexSource(transport=default_transport)
            book = src.get_catalog(target)
            items = []
            for ch in book.chapters:
                if getattr(ch, "issues", None):
                    continue
                lang = ch.group_id.split(":", 1)[1] if ch.group_id.startswith("lang:") else ""
                items.append({
                    "chapterId": ch.chapter_id, "groupId": ch.group_id, "workId": book.work_id,
                    "title": ch.title, "workTitle": book.title, "author": book.author,
                    "language": lang, "order": ch.order,
                    "pageCount": ch.declared_total if ch.declared_total else None,
                    "contentType": "comic", "sourceId": "mangadex",
                })
            return {"workId": book.work_id, "title": book.title, "author": book.author, "items": items}

        def done(payload):
            if self._closed:
                return
            result = payload.get("result")
            if payload.get("error") or not isinstance(result, dict):
                err = payload.get("error") or "漫画目录读取失败"
                self.rt.subscriptions.apply_fetch_result(sid, {
                    "status": "error", "epoch": epoch, "errorText": str(err)})
                self.toast.emit("漫画订阅检查失败：" + redact_text(str(err))[:60], "warn")
                self._refresh_subs()
                return
            try:
                r2 = self.rt.subscriptions.get_row(sid)
                if r2 is not None:
                    meta = json.loads(r2["comic_work_json"] or "{}")
                    meta.update({k: result[k] for k in ("workId", "title", "author") if k in result})
                    with self.rt.store.tx() as db:
                        db.execute("UPDATE subscriptions_v2 SET comic_work_json=? WHERE subscription_id=?",
                                   (json.dumps(meta, ensure_ascii=False), sid))
            except Exception:
                pass
            res = self.rt.subscriptions.apply_fetch_result(sid, {
                "status": "ok", "items": result.get("items") or [], "pageComplete": True, "epoch": epoch})
            self.toast.emit(f"订阅检查完成：{res.get('outcome')}，新增 {res.get('newCount', 0)} 项，入队 {res.get('queuedCount', 0)} 项", "info")
            self._refresh_subs()
            self.shelfChanged.emit()

        self._run_worker(work, done)

    @Slot(str)
    def checkSubscriptionNow(self, sid: str) -> None:
        self.rt.subscriptions.action(sid, "check")
        self._request_real_fetch(sid)

    @Slot()
    def checkAllSubscriptionsNow(self) -> None:
        for row in self.rt.subscriptions.rows():
            if row["enabled"]:
                self._request_real_fetch(row["subscriptionId"])

    @Slot(str, str)
    def subscriptionAction(self, sid: str, command: str) -> None:
        self.rt.subscriptions.action(sid, command)
        self._refresh_subs()
        self.toast.emit("订阅状态已更新（取消订阅不会删除已下载文件）" if command == "remove" else "订阅设置已保存", "info")

    def _refresh_subs(self) -> None:
        rows = []
        for r in self.rt.subscriptions.rows():
            detail = f"每轮 {r['batchLimit']} / 每日 {r['dailyLimit']} · 已用 {r['usedToday']} · 基线 {'已建' if r['baselineDone'] else '未建'} · 已见 {r['seenCount']}"
            rows.append({
                "subscriptionId": r["subscriptionId"], "url": r["url"], "title": r["title"][:60],
                "sourceId": r["sourceId"], "enabled": r["enabled"], "mode": r["mode"], "actionMode": r["actionMode"],
                "state": r["state"], "statusText": r["statusText"], "freshCount": r["freshCount"],
                "pendingCount": r["pendingCount"], "seenCount": r["seenCount"], "usedToday": r["usedToday"],
                "dailyLimit": r["dailyLimit"], "lastCheckedText": _fmt_time(r["lastChecked"]), "detail": detail,
            })
        self._sub_model.set_rows(rows)
        self.subChanged.emit()

    def _pump(self) -> None:
        if self._closed:
            return
        self.rt.pump()
        # Check due subscriptions on timer when enabled and not paused globally.
        for sid in self.rt.subscriptions.due()[:2]:
            self._request_real_fetch(sid)

    # ------------------------------------------------------------------
    # S05 Bookshelf & chapters
    # ------------------------------------------------------------------
    @Slot(str)
    def setBookCategory(self, cat: str) -> None:
        self._book_category = cat
        self._refresh_shelf()
        self.shelfChanged.emit()

    def _refresh_shelf(self) -> None:
        cards = self.rt.bookshelf.bookshelf(self._book_category)
        self._shelf_model.set_rows(cards)
        if self._active_work_id:
            self._refresh_chapters()
        self.shelfChanged.emit()

    @Slot(str)
    def openBookChapters(self, work_id: str) -> None:
        self._active_work_id = work_id
        self._chapter_checked.clear()
        self._refresh_chapters()

    def _refresh_chapters(self) -> None:
        chs = self.rt.bookshelf.chapters(self._active_work_id)
        rows = []
        for c in chs:
            rows.append(dict(c, checked=c["key"] in self._chapter_checked))
        self._chapter_model.set_rows(rows)
        self.chaptersChanged.emit()

    @Slot(str, bool)
    def chapterToggle(self, key: str, checked: bool) -> None:
        if checked:
            self._chapter_checked.add(key)
        else:
            self._chapter_checked.discard(key)
        self._refresh_chapters()

    @Slot(str, str, bool)
    def bookFlag(self, work_id: str, field: str, value: bool) -> None:
        self.rt.bookshelf.set_book_flags(work_id, **({field: value} if field in ("favorite", "following") else {}))
        self._refresh_shelf()

    @Slot(str, str, result=str)
    def bookDownloadAction(self, work_id: str, action: str) -> str:
        """Plan missing-only or selected chapter download via existing ComicBridge."""
        selected = sorted(self._chapter_checked) if self._chapter_checked else None
        if action in ("selected", "redownload") and not selected:
            return "尚未勾选章节：未提交下载（书架选择已保留）。"
        plan = self.rt.bookshelf.plan_chapters_action(work_id, action=action, selected_keys=selected)
        wrow = self.rt.store.conn.execute("SELECT * FROM works WHERE work_id=?", (work_id,)).fetchone()
        source_id = wrow["source_id"] if wrow else ""
        work_key = wrow["work_key"] if wrow else ""
        # Dispatch via ComicBridge if it exposes online book selection and start methods.
        cb = self._comic_bridge
        if cb is not None and hasattr(cb, "selectChaptersByKeys"):
            try:
                return str(cb.selectChaptersByKeys(source_id, work_key, plan["keys"]))
            except Exception as exc:  # noqa: BLE001
                return f"调用漫画下载器失败：{exc}"[:100]
        return f"{plan['reason']}。请前往「漫画」页选择作品后用同一补缺失逻辑下载（当前书架已标记 {plan['count']} 项待补）。"

    @Slot(str, str, result=str)
    def epubUpdatePlanText(self, work_id: str, mode: str) -> str:
        p = self.rt.bookshelf.plan_epub_update(work_id, mode=mode)
        return f"{p['reason']}（{p['count']} 话）"

    # ------------------------------------------------------------------
    # S06 Presets
    # ------------------------------------------------------------------
    def _refresh_presets(self) -> None:
        self._preset_model.set_rows([
            {"presetId": p["presetId"], "name": p["name"], "builtin": p["builtin"], "contentType": p["contentType"],
             "summary": p["summary"], "isDefault": p["isDefault"]} for p in self.rt.presets.list()
        ])
        self.presetChanged.emit()

    @Slot(str, str, result=str)
    def createPreset(self, name: str, params_json: str) -> str:
        try:
            params = json.loads(params_json) if params_json.strip() else {}
        except ValueError:
            return "方案参数 JSON 无效"
        pid, err = self.rt.presets.create(name, params)
        if not err:
            self._refresh_presets()
        return err

    @Slot(str, result=str)
    def duplicatePreset(self, pid: str) -> str:
        _, err = self.rt.presets.duplicate(pid)
        self._refresh_presets()
        return err

    @Slot(str)
    def setDefaultPreset(self, pid: str) -> None:
        self.rt.presets.set_default(pid)
        self._refresh_presets()

    @Slot(str)
    def deletePreset(self, pid: str) -> None:
        err = self.rt.presets.delete(pid)
        if err:
            self.toast.emit(err, "warn")
        self._refresh_presets()

    @Slot(result=str)
    def exportPresetsText(self) -> str:
        return json.dumps(self.rt.presets.export_bundle(), ensure_ascii=False, indent=2)

    @Slot(str, result=str)
    def previewImportPresetsText(self, text: str) -> str:
        try:
            bundle = json.loads(text)
        except ValueError:
            return "导入 JSON 格式错误"
        p = self.rt.presets.preview_import(bundle)
        if not p.get("ok"):
            return f"无法导入：{'; '.join(p.get('errors', []))}"
        lines = [f"{c['name']}：{c['action']}" for c in p["changes"][:30]]
        self._rule_preview_text = "导入差异预览（未应用）：\n" + "\n".join(lines)
        self.ruleChanged.emit()
        return ""

    # ------------------------------------------------------------------
    # S07 Automation rules
    # ------------------------------------------------------------------
    def _refresh_rules(self) -> None:
        self._rule_model.set_rows([
            {"ruleId": r["ruleId"], "name": r["name"], "enabled": r["enabled"], "summary": r["summary"],
             "lastOutcome": r["lastOutcome"] or "尚未运行", "lastRunText": _fmt_time(r["lastRunAt"]), "templateId": ""}
            for r in self.rt.automation.list_rules()
        ])
        self._run_model.set_rows([
            {"runId": r["run_id"], "ruleId": r["rule_id"], "outcome": r["outcome"],
             "startedText": _fmt_time(r["started_at"]), "detail": r["detail_json"][:100]}
            for r in self.rt.automation.runs(limit=30)
        ])
        self.ruleChanged.emit()

    @Slot(str, result=str)
    def createRuleFromTemplate(self, template_id: str) -> str:
        _, err = self.rt.automation.create_from_template(template_id, enabled=False)
        self._refresh_rules()
        return err

    @Slot(str, str, str, str, result=str)
    def createRule(self, name: str, trigger_json: str, cond_json: str, act_json: str) -> str:
        try:
            trig = json.loads(trigger_json) if trigger_json.strip() else {"type": "manual"}
            conds = json.loads(cond_json) if cond_json.strip() else []
            acts = json.loads(act_json) if act_json.strip() else [{"kind": "notify"}]
        except ValueError:
            return "触发/条件/动作 JSON 格式无效"
        _, err = self.rt.automation.create_rule(name, trig, conds, acts, enabled=False)
        self._refresh_rules()
        return err

    @Slot(str, bool)
    def setRuleEnabled(self, rid: str, enabled: bool) -> None:
        self.rt.automation.set_enabled(rid, enabled)
        self._refresh_rules()

    @Slot(str)
    def deleteRule(self, rid: str) -> None:
        self.rt.automation.delete_rule(rid)
        self._refresh_rules()

    @Slot(bool)
    def setGlobalAutomation(self, enabled: bool) -> None:
        # Explicitly confirmed via UI dialog before calling with true.
        if enabled:
            self.rt.save_settings({"automation_enabled": True, "subscriptions_paused": False})
            self.rt.automation.global_paused = False
            self._prime_host_baseline()
        else:
            self.rt.save_settings({"automation_enabled": False})
        self.settingsChanged.emit()
        self.ruleChanged.emit()

    @Slot()
    def globalPauseAutomation(self) -> None:
        # Emergency stop: disables global auto switch and subscription timer scheduling.
        self.rt.save_settings({"automation_enabled": False, "subscriptions_paused": True})
        self.rt.automation.global_paused = True
        self.toast.emit("已紧急停用全部自动化与订阅定时检查（手动下载不受影响）", "info")
        self.settingsChanged.emit()
        self.ruleChanged.emit()

    @Slot(str, result=str)
    def testRunRule(self, rid: str) -> str:
        res = self.rt.automation.test_run_rule(rid)
        r = res.get("results") or []
        preset_names = {p["presetId"]: p["name"] for p in self.rt.presets.list()}
        outcome_cn = {
            "dry_run_ok": "试运行通过（未产生任何真实下载或文件改动）",
            "conditions_not_met": "条件未通过（未执行动作）", "budget_limited": "已达当日预算上限（已拦截）",
            "loop_guard_self": "已被防循环机制拦截（同一规则不会自触发）",
            "max_depth_reached": "已达因果链最大深度（已拦截）",
        }
        if not r:
            self._rule_preview_text = f"试运行未执行：{res.get('error') or ('已跳过：' + str(res.get('skipped'))) or '没有匹配的规则'}"
        else:
            item = r[0]
            lines = [
                "试运行结论：" + outcome_cn.get(item["outcome"], item["outcome"]),
                item.get("explanation", ""),
                "",
            ]
            for p in item.get("plannedActions", []):
                pk = p.get("kind")
                if pk == "apply_preset":
                    pname = preset_names.get(p.get("presetId"), p.get("presetId"))
                    lines.append(f"· 应用下载方案「{pname}」")
                elif pk == "enqueue":
                    titles = [x.get("title") or "(未命名条目)" for x in (p.get("items") or [])[:5]]
                    lines.append(f"· 加入下载队列，共 {p.get('count', 0)} 个候选（已开启自动去重）：" + "、".join(titles))
                elif pk == "add_tag":
                    lines.append(f"· 添加标签：{'、'.join(p.get('tags') or [])}")
                elif pk == "notify":
                    lines.append("· 发送软件内部通知")
                else:
                    lines.append(f"· 执行动作：{pk}")
            sd = item.get("saveDir") or self._preview_base_dir()
            lines.append("")
            lines.append(f"预计保存到：{sd}")
            lines.append("如何停止：关闭该规则的「启用」开关，或点击右上角「紧急全部停用」。")
            self._rule_preview_text = "\n".join(lines)
        self.ruleChanged.emit()
        return self._rule_preview_text

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._pump_timer.stop()
        self._sync_timer.stop()
        try:
            cb = self._comic_bridge
            if cb is not None and hasattr(cb, "set_smart_event_sink"):
                cb.set_smart_event_sink(None)
        except Exception:
            pass
        # Wait briefly for our background worker threads before closing the store.
        with self._host_lock:
            threads = list(self._worker_threads)
        for t in threads:
            try:
                t.join(timeout=1.0)
            except Exception:
                pass
        try:
            if hasattr(self, "_pending_callbacks"):
                with self._pending_lock:
                    self._pending_callbacks.clear()
        except Exception:
            pass
        self.rt.close()
