"""Persistent, schedulable general download manager (E03–E05, E08 contract peer)."""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

from .aria2_engine import Aria2Engine
from .context import OpToken, TaskContext
from .engine_select import EngineRegistry, select_engine
from .errors import DownloadError
from .models import PERSISTENT_TASK_FIELDS, DownloadRequest, make_plan
from .. import queue_publish, queue_privacy, stage_cleanup
from ..file_guard import remove_verified
from .native_engine import NativeEngine
from .persist import atomic_write_json, read_json, source_id
from .probe import probe_resource, categorize, safe_filename
from .ratelimit import TokenBucket, DualPacer

DEFAULT_SETTINGS = {
    "save_dir": "",
    "max_concurrent_tasks": 3,
    "global_connection_budget": 12,
    "task_connection_budget": 4,
    "origin_connection_budget": 8,
    "global_speed_bps": 0,
    "default_connections": 4,
    "default_engine": "auto",
    "auto_retries": 3,
    "conflict_policy": "rename",
    "notify_on_complete": True,
    "open_dir_on_complete": False,
    "completion_action": "status",  # status | notify | open_dir
    "aria2_enabled": False,  # independent kill switch; disabled until admitted & enabled
    "aria2_binary": "",
    "manager_enabled": True,
    "verify_sha256_default": "",
    "schedule_enabled": True,
}


class DownloadManager:
    def __init__(self, data_dir: str | Path, *, save_dir: str = "",
                 aria2_binary: str | None = None, resolver=None,
                 start_scheduler: bool = True):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._file = self.data_dir / "tasks.json"
        self._lock = threading.RLock()
        self._changed_callbacks = []
        self._settings = dict(DEFAULT_SETTINGS)
        if save_dir:
            self._settings["save_dir"] = save_dir

        loaded = read_json(self._file)
        self._tasks: dict[str, dict] = {}
        self._headers: dict[str, dict] = {}  # session-only, never persisted
        self._raw_urls: dict[str, str] = {}  # session-only raw/private URLs (never persisted)
        if isinstance(loaded, dict) and isinstance(loaded.get("tasks"), list):
            saved_settings = loaded.get("settings") if isinstance(loaded.get("settings"), dict) else {}
            for k in self._settings:
                if k in saved_settings:
                    self._settings[k] = saved_settings[k]
            for item in loaded["tasks"]:
                if not isinstance(item, dict) or not isinstance(item.get("taskId"), str):
                    continue
                clean = {k: v for k, v in item.items() if k in PERSISTENT_TASK_FIELDS}
                if "expectedSha256" not in clean:
                    # Old failed jobs could have overwritten the supplied digest with bad bytes.
                    clean["expectedSha256"] = (None if clean.get("errorCode") == "checksum_mismatch"
                                               else clean.get("sha256") or "")
                clean.setdefault("createdAt", time.time())
                clean.setdefault("updatedAt", clean["createdAt"])
                binding = item.get("_binding")
                if queue_publish.valid_binding(binding):
                    clean["_binding"] = binding
                clean.setdefault("speedBps", 0.0)
                # App restart / crash: running/probing jobs are recovered to paused
                # so user decides or auto-resume policy resumes them safely.
                if clean.get("status") in ("running", "probing"):
                    clean["status"] = "paused"
                    clean["errorMessage"] = "应用重启后已恢复断点，可继续下载。"
                elif clean.get("status") == "scheduled":
                    clean["status"] = "scheduled"
                # Private/signed URLs are never persisted; after restart the task
                # requires the user to paste the full link again.
                if clean.get("authRequired") and not clean.get("sourceId"):
                    self._migrate_source(clean)
                if clean["expectedSha256"] is None:
                    clean.update(status="failed", errorCode="checksum_mismatch",
                                 errorMessage="旧任务缺少原始校验值，请用原校验值新建下载。", errorAction="check_url")
                elif clean.get("authRequired") and clean.get("status") != "completed":
                    clean["status"] = "paused"
                    clean["errorCode"] = "auth_required"
                    clean["errorMessage"] = queue_privacy.REPASTE_ERROR
                    clean["errorAction"] = "reauthorize"
                self._tasks[clean["taskId"]] = clean

        self.registry = EngineRegistry()
        self.native = NativeEngine(resolver=resolver)
        self.registry.register(self.native, enabled=True)
        self._resolver = resolver
        if aria2_binary:
            self._settings["aria2_binary"] = str(aria2_binary)
        self._aria2_path = self._settings.get("aria2_binary") or ""
        self.aria2 = Aria2Engine(self._aria2_path or None) if self._aria2_path else None
        if self.aria2 is not None:
            self.registry.register(self.aria2, enabled=bool(self._settings.get("aria2_enabled")))

        self.global_bucket = TokenBucket(int(self._settings.get("global_speed_bps") or 0))
        self._task_buckets: dict[str, TokenBucket] = {}
        self._ops: dict[str, TaskContext] = {}
        self._active: set[str] = set()
        self._origin_conns: dict[str, int] = {}
        self._conn_used = 0
        self._active_conns: dict[str, int] = {}
        self._active_origin: dict[str, str] = {}
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="luma-dl")
        self._seq = 0
        self._stop_event = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        self._persist_locked()

        if start_scheduler:
            self.start()

    # ------------------------------------------------------------------ config
    def settings(self) -> dict:
        with self._lock:
            return dict(self._settings)

    def update_settings(self, patch: dict) -> dict:
        allowed = set(DEFAULT_SETTINGS)
        clean = {}
        for k, v in (patch or {}).items():
            if k not in allowed:
                continue
            if k in ("max_concurrent_tasks", "global_connection_budget", "task_connection_budget",
                     "origin_connection_budget", "default_connections", "auto_retries"):
                v = max(0 if k == "auto_retries" else 1, min(int(v), 1024))
                if k == "default_connections":
                    v = min(v, 8)
                if k == "max_concurrent_tasks":
                    v = min(v, 20)
            elif k in ("global_speed_bps",):
                v = max(0, int(v))
            elif k in ("default_engine",):
                if v not in ("auto", "native", "aria2"):
                    continue
            elif k in ("conflict_policy",):
                if v not in ("rename", "skip"):
                    continue
            elif k in ("completion_action",):
                if v not in ("status", "notify", "open_dir"):
                    continue
            clean[k] = v
        with self._lock:
            self._settings.update(clean)
            self.global_bucket.set_rate(int(self._settings["global_speed_bps"]))
            for b in self._task_buckets.values():
                pass
            if "aria2_enabled" in clean and self.aria2 is not None:
                self.registry.set_enabled("aria2", bool(clean["aria2_enabled"]))
            self._persist_locked()
        if patch.get("manager_enabled") is False:
            # Pause active/queued work while preserving stage breakpoints and history.
            with self._lock:
                for t in self._tasks.values():
                    if t.get("status") in ("running", "probing", "queued", "scheduled"):
                        ctx = self._ops.get(t["taskId"])
                        if ctx is not None:
                            ctx.resume_after_pause = False
                            ctx.op.pause()
                        else:
                            t["status"] = "paused"
                            t["updatedAt"] = time.time()
                self._persist_locked()
        self._notify_changed()
        self._wake_event.set()
        return self.settings()

    def set_aria2_binary(self, path: str | None) -> None:
        if self.aria2 is not None:
            try:
                self.aria2.shutdown()
            except Exception:
                pass
        with self._lock:
            self._settings["aria2_binary"] = str(path or "")
            self._aria2_path = str(path or "")
            self.aria2 = Aria2Engine(self._aria2_path or None) if self._aria2_path else None
            self.registry.unregister("aria2")
            if self.aria2 is not None:
                self.registry.register(self.aria2, enabled=bool(self._settings.get("aria2_enabled")))
            self._persist_locked()
        self._notify_changed()

    def engine_capabilities(self) -> list[dict]:
        return self.registry.list_capabilities()

    # ------------------------------------------------------------------ tasks
    def _persist_locked(self) -> None:
        items = sorted(self._tasks.values(), key=lambda t: t.get("createdAt", 0))
        serialized = [
            {k: v for k, v in t.items() if k in PERSISTENT_TASK_FIELDS or k in ("_binding", "speedBps")}
            for t in items
        ]
        atomic_write_json(self._file, {
            "schema": 1,
            "settings": {k: self._settings[k] for k in self._settings},
            "tasks": serialized,
        })

    def _save(self) -> None:
        with self._lock:
            self._persist_locked()

    def _notify_changed(self) -> None:
        for cb in list(self._changed_callbacks):
            try:
                cb()
            except Exception:
                pass

    def on_changed(self, callback) -> None:
        self._changed_callbacks.append(callback)

    def _wakeup(self) -> None:
        self._wake_event.set()

    @property
    def _wake_event(self):
        if not hasattr(self, "_we"):
            self._we = threading.Event()
        return self._we

    def start(self) -> None:
        if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
            return
        self._stop_event.clear()
        self._scheduler_thread = threading.Thread(target=self._schedule_loop, name="luma-dl-sched", daemon=True)
        self._scheduler_thread.start()

    def shutdown(self, timeout: float = 8.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            running = list(self._active)
            for tid in running:
                ctx = self._ops.get(tid)
                if ctx is not None:
                    # Closing the application must not discard a resumable native stage.
                    ctx.resume_after_pause = False
                    ctx.op.pause()
                elif self._tasks[tid]["status"] == "probing":
                    self._tasks[tid]["status"] = "paused"
        if self.aria2 is not None:
            self.aria2.shutdown()
        if self._scheduler_thread is not None:
            self._scheduler_thread.join(timeout=timeout)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if not self._active:
                    break
            time.sleep(0.05)
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._raw_urls.clear()
        self._save()

    # ------------------------------------------------------------------ CRUD
    def create_tasks(self, items: list[dict], *, auto_start: bool = True) -> list[str]:
        """Create tasks from confirmed download items. Never auto-executes files."""
        ids = []
        with self._lock:
            if not self._settings.get("manager_enabled", True):
                raise DownloadError("engine_unavailable", "通用下载功能已关闭。")
            now = time.time()
            from .input_parser import validate_http_url, normalize_for_dedup
            existing_norm = set()
            for t in self._tasks.values():
                if t.get("status") in ("queued", "scheduled", "probing", "running"):
                    raw_existing = self._raw_urls.get(t.get("taskId")) or t.get("url")
                    if raw_existing:
                        existing_norm.add(normalize_for_dedup(raw_existing))
            for item in items:
                url = str(item.get("url") or "").strip()
                validate_http_url(url)
                if normalize_for_dedup(url) in existing_norm:
                    raise DownloadError("conflict", "相同下载地址的任务已在队列中。")
                privacy = queue_privacy.classify(url)
                stored_url = privacy.stored
                folder = Path(str(item.get("save_dir") or self._settings.get("save_dir") or "").strip())
                if not str(folder) or str(folder) == ".":
                    raise DownloadError("plan_missing", "请先设置默认保存目录。")
                folder.mkdir(parents=True, exist_ok=True)
                from .. import stage_cleanup as sc
                name = safe_filename(item.get("filename") or Path(urlsplit(url).path).name or "download")
                size = item.get("size")
                size = int(size) if isinstance(size, int) and size >= 0 else None
                conn = int(item.get("connections") or self._settings["default_connections"])
                task_id = uuid.uuid4().hex[:24]
                binding = queue_publish.new_binding()
                now_ts = time.time()
                sched_start = float(item.get("schedule_start") or 0)
                status = "queued" if (auto_start and not sched_start) else ("scheduled" if sched_start else "paused")
                if sched_start and sched_start <= now_ts:
                    sched_start = 0.0
                    status = "queued" if auto_start else "paused"
                task = {
                    "taskId": task_id, "schema": 1, "url": stored_url,
                    "displayUrl": __import__("link_downloader.downloads.transport", fromlist=["redact_url"]).redact_url(url),
                    "filename": name, "saveDir": str(folder.resolve()),
                    "category": item.get("category") or categorize(name, item.get("mime_type") or ""),
                    "size": size, "downloadedBytes": 0, "transferredBytes": 0,
                    "status": status, "priority": int(item.get("priority", 1)),
                    "engineRequested": item.get("engine") or self._settings["default_engine"],
                    "engineUsed": "", "engineExternalId": "",
                    "connections": max(1, min(8, conn)),
                    "etag": item.get("etag") or "", "lastModified": item.get("lastModified") or "",
                    "mimeType": item.get("mimeType") or "",
                    "rangeSupported": bool(item.get("range_supported")),
                    "resumeSupported": bool(item.get("resume_supported")),
                    "sha256": item.get("expected_sha256") or item.get("sha256") or "",
                    "checksumVerified": None, "errorCode": "", "errorMessage": "", "errorAction": "",
                    "retryCount": 0, "autoRetries": int(self._settings["auto_retries"]),
                    "speedLimitBps": int(item.get("speed_limit_bps") or 0),
                    "scheduleStart": sched_start, "scheduleEnd": float(item.get("schedule_end") or 0),
                    "scheduleMissedPolicy": item.get("schedule_missed_policy") or "run_now",
                    "createdAt": now_ts, "updatedAt": now_ts, "completedAt": None,
                    "elapsedSec": 0.0, "avgSpeedBps": 0.0, "peakSpeedBps": 0.0,
                    "partName": "payload.part", "segments": [],
                    "conflictPolicy": item.get("conflict_policy") or self._settings["conflict_policy"],
                    "_binding": binding, "_topSeq": 0,
                }
                # _binding is runtime + persisted separately in allowed fields? Persist stage binding safely:
                task["_binding"] = binding
                task["expectedSha256"] = task["sha256"]
                self._tasks[task_id] = task
                self._task_buckets[task_id] = TokenBucket(task["speedLimitBps"])
                if item.get("headers"):
                    self._headers[task_id] = dict(item["headers"])
                if privacy.raw is not None:
                    task["authRequired"] = True
                    task["sourceId"] = source_id(task_id, url)
                    self._raw_urls[task_id] = privacy.raw
                existing_norm.add(normalize_for_dedup(url))
                ids.append(task_id)
            # Persist _binding via separate private binding map so public whitelist stays clean.
            self._persist_locked()
        self._notify_changed()
        if auto_start:
            self._wake_event.set()
        return ids

    def list_tasks(self, *, public: bool = False) -> list[dict]:
        with self._lock:
            rows = sorted(self._tasks.values(), key=lambda t: t.get("createdAt", 0))
            return [self._public_task(t) if public else dict(t) for t in rows]

    @staticmethod
    def _public_task(t: dict) -> dict:
        row = {k: t.get(k) for k in (
            "taskId", "displayUrl", "filename", "saveDir", "category", "size", "downloadedBytes",
            "transferredBytes", "status", "priority", "engineRequested", "engineUsed", "connections",
            "etag", "rangeSupported", "resumeSupported", "sha256", "checksumVerified", "errorCode",
            "errorMessage", "errorAction", "retryCount", "speedLimitBps", "scheduleStart", "scheduleEnd",
            "createdAt", "updatedAt", "completedAt", "elapsedSec", "avgSpeedBps", "peakSpeedBps", "segments", "speedBps",
        )}
        row["statusText"] = {
            "queued": "等待中", "probing": "探测中", "running": "下载中", "paused": "已暂停",
            "completed": "已完成", "failed": "失败", "cancelled": "已取消", "scheduled": "已计划",
        }.get(row["status"], str(row["status"]))
        row["progress"] = (row["downloadedBytes"] / row["size"]) if row["size"] else None
        row["hasFile"] = row["status"] == "completed" and bool(row.get("saveDir")) and bool(row.get("filename")) and (
            Path(row["saveDir"]) / row["filename"]
        ).is_file()
        return row

    def get_task(self, task_id: str) -> dict | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return self._public_task(t) if t else None

    # ------------------------------------------------------------------ controls
    def pause(self, task_ids: list[str] | str) -> None:
        for tid in self._as_list(task_ids):
            with self._lock:
                t = self._tasks.get(tid)
                if not t:
                    continue
                ctx = self._ops.get(tid)
                if ctx is not None:
                    ctx.resume_after_pause = False
                    ctx.op.pause()
                if t["status"] in ("queued", "scheduled", "probing", "failed"):
                    t["status"] = "paused"
                    t["updatedAt"] = time.time()
                    self._persist_locked()
            self._wake_event.set()
        self._notify_changed()

    @staticmethod
    def _migrate_source(task: dict) -> None:
        binding = task.get("_binding")
        if not binding or not task.get("saveDir"):
            return
        parent = Path(task["saveDir"])
        stage = parent / binding["name"]
        if not stage_cleanup.stage_owned(stage, binding["token"], parent=parent):
            return
        path = stage / "segments.json"
        meta = read_json(path)
        if not isinstance(meta, dict):
            return
        raw = meta.get("url")
        if isinstance(raw, str):
            try:
                if queue_privacy.stored_url(raw) != task.get("url"):
                    return
            except ValueError:
                return
            meta.pop("url")
            meta.update(version=2, sourceId=source_id(task["taskId"], raw))
            try:
                atomic_write_json(path, meta)
            except OSError:
                return
        if meta.get("version") == 2 and isinstance(meta.get("sourceId"), str):
            task["sourceId"] = meta["sourceId"]

    def resume_with_original_link(self, tid: str, url: str) -> bool:
        url = url.strip()
        with self._lock:
            task = self._tasks.get(tid)
            if (not task or task.get("status") != "paused" or not task.get("authRequired")
                    or tid in self._active or tid in self._raw_urls or not url
                    or task.get("sourceId") != source_id(tid, url)):
                return False
            old = task.copy()
            task.update(status="queued", errorCode="", errorMessage="", errorAction="",
                        scheduleStart=0, updatedAt=time.time())
            try:
                self._persist_locked()
            except OSError:
                task.clear()
                task.update(old)
                return False
            self._raw_urls[tid] = url
        self._wake_event.set()
        self._notify_changed()
        return True

    def resume(self, task_ids: list[str] | str, *, fresh: bool = False) -> None:
        for tid in self._as_list(task_ids):
            with self._lock:
                t = self._tasks.get(tid)
                if not t:
                    continue
                ctx = self._ops.get(tid)
                if t["status"] == "running" and ctx and ctx.is_paused() and not fresh:
                    # Let the writer commit its checkpoint before scheduling a new attempt.
                    ctx.resume_after_pause = True
                    continue
                if t["status"] not in ("paused", "failed", "cancelled", "scheduled"):
                    continue
                if t.get("expectedSha256", "") is None or (t.get("authRequired") and tid not in self._raw_urls):
                    continue
                t["status"] = "queued"
                t["errorCode"] = t["errorMessage"] = t["errorAction"] = ""
                t["scheduleStart"] = 0
                if fresh:
                    t["_force_fresh"] = True
                t["updatedAt"] = time.time()
                self._persist_locked()
            self._wake_event.set()
        self._notify_changed()

    def cancel(self, task_ids: list[str] | str) -> None:
        for tid in self._as_list(task_ids):
            with self._lock:
                t = self._tasks.get(tid)
                if not t or t["status"] in ("completed", "cancelled"):
                    continue
                t["status"] = "cancelled"
                t["updatedAt"] = time.time()
                ctx = self._ops.get(tid)
                if ctx is not None:
                    ctx.op.cancel()
                self._persist_locked()
            self._wake_event.set()
        self._notify_changed()

    def retry(self, task_ids: list[str] | str, *, fresh: bool = False) -> int:
        accepted = 0
        for tid in self._as_list(task_ids):
            with self._lock:
                t = self._tasks.get(tid)
                if not t or tid in self._active:
                    continue
                if t["status"] not in ("failed", "cancelled", "paused"):
                    continue
                if t.get("expectedSha256", "") is None or (t.get("authRequired") and tid not in self._raw_urls):
                    continue
                t["status"] = "queued"
                t["retryCount"] = int(t.get("retryCount") or 0) + 1
                t["errorCode"] = t["errorMessage"] = t["errorAction"] = ""
                if fresh:
                    t["_force_fresh"] = True
                t["updatedAt"] = time.time()
                self._persist_locked()
                accepted += 1
            self._wake_event.set()
        self._notify_changed()
        return accepted

    def remove(self, task_ids: list[str] | str, *, delete_file: bool = False) -> None:
        """Remove task records. delete_file only ever deletes verified published files when explicitly requested."""
        products = []
        for tid in self._as_list(task_ids):
            with self._lock:
                t = self._tasks.get(tid)
                if not t or tid in self._active or t["status"] in ("running", "probing"):
                    continue
                if delete_file and t.get("status") == "completed" and t.get("publishedIdentity"):
                    name = t["filename"]
                    if Path(name).name == name and ":" not in name:
                        products.append((Path(t["saveDir"]) / name, t["publishedIdentity"],
                                         t.get("size"), t.get("sha256")))
                binding = t.get("_binding")
                if isinstance(binding, dict) and binding.get("name") and binding.get("token"):
                    try:
                        from .. import stage_cleanup as _sc
                        _sc.remove_stage(Path(t["saveDir"]) / binding["name"], binding["token"], parent=Path(t["saveDir"]))
                    except Exception:
                        pass
                self._tasks.pop(tid, None)
                self._task_buckets.pop(tid, None)
                self._headers.pop(tid, None)
                self._raw_urls.pop(tid, None)
                self._persist_locked()
        for product in products:
            remove_verified(*product)
        self._notify_changed()
        self._wake_event.set()

    def set_priority(self, task_ids: list[str] | str, priority: int) -> None:
        priority = max(0, min(2, int(priority)))
        for tid in self._as_list(task_ids):
            with self._lock:
                t = self._tasks.get(tid)
                if t:
                    t["priority"] = priority
                    self._persist_locked()
        self._notify_changed()
        self._wake_event.set()

    def move_up(self, task_id: str) -> None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return
            self._seq += 1
            t["_topSeq"] = self._seq
            t["priority"] = 2
            self._persist_locked()
        self._notify_changed()
        self._wake_event.set()

    def set_speed_limit(self, task_ids: list[str] | str | None, bps: int) -> None:
        bps = max(0, int(bps))
        with self._lock:
            targets = self._as_list(task_ids) if task_ids else list(self._tasks.keys())
            for tid in targets:
                t = self._tasks.get(tid)
                if t is not None:
                    t["speedLimitBps"] = bps
                    self._task_buckets.setdefault(tid, TokenBucket(bps)).set_rate(bps)
            self._persist_locked()
        self._notify_changed()

    def schedule_task(self, task_id: str, *, start_at: float = 0, end_at: float = 0,
                      missed_policy: str = "run_now") -> None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t or t.get("expectedSha256", "") is None or (t.get("authRequired") and task_id not in self._raw_urls):
                return
            t["scheduleStart"] = float(start_at or 0)
            t["scheduleEnd"] = float(end_at or 0)
            t["scheduleMissedPolicy"] = missed_policy if missed_policy in ("run_now", "skip") else "run_now"
            t["status"] = "scheduled" if start_at else "queued"
            self._persist_locked()
        self._notify_changed()
        self._wake_event.set()

    @staticmethod
    def _as_list(value):
        return [value] if isinstance(value, str) else list(value or [])

    # ------------------------------------------------------------------ probing
    def probe(self, url: str, headers: dict | None = None) -> dict:
        return self.probe_url(url, headers=headers)

    def probe_url(self, url: str, headers: dict | None = None) -> dict:
        return self.native.probe(url, headers=headers).to_dict()

    # ------------------------------------------------------------------ scheduler
    def _schedule_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception:
                pass
            self._wake_event.wait(0.25)
            self._wake_event.clear()

    def _tick(self) -> None:
        now = time.time()
        to_start = []
        with self._lock:
            if self._stop_event.is_set():
                return
            for tid, t in list(self._tasks.items()):
                # Schedule end window
                if t["status"] == "running" and t.get("scheduleEnd") and now >= t["scheduleEnd"]:
                    ctx = self._ops.get(tid)
                    if ctx is not None:
                        ctx.resume_after_pause = False
                        ctx.op.pause()
                    continue
                if t["status"] != "scheduled":
                    continue
                start = t.get("scheduleStart") or 0
                if start and now >= start:
                    end = t.get("scheduleEnd") or 0
                    if end and now > end and t.get("scheduleMissedPolicy") == "skip":
                        t["status"] = "paused"
                        t["errorMessage"] = "错过了计划下载时段，已跳过。"
                    else:
                        t["status"] = "queued"
                    t["updatedAt"] = now
                    self._persist_locked()

            if not self._settings.get("manager_enabled", True):
                return
            max_tasks = int(self._settings["max_concurrent_tasks"])
            avail_slots = max(0, max_tasks - len(self._active))
            if avail_slots <= 0:
                return
            candidates = sorted(
                [t for t in self._tasks.values() if t["status"] == "queued" and t["taskId"] not in self._active],
                key=lambda t: (-int(t.get("priority", 1)), -int(t.get("_topSeq", 0)), t.get("createdAt", 0)),
            )
            for t in candidates[:avail_slots]:
                tid = t["taskId"]
                origin = urlsplit(t["url"]).netloc.lower()
                per_task = min(int(t["connections"]), int(self._settings["task_connection_budget"]))
                origin_used = self._origin_conns.get(origin, 0)
                origin_budget = int(self._settings["origin_connection_budget"])
                if origin_used >= origin_budget:
                    continue
                conn_budget = min(per_task, origin_budget - origin_used,
                                  int(self._settings["global_connection_budget"]) - self._conn_used)
                if conn_budget < 1:
                    continue
                t["status"] = "probing"
                t["_planned_conns"] = conn_budget
                self._active.add(tid)
                self._active_conns[tid] = conn_budget
                self._active_origin[tid] = origin
                self._origin_conns[origin] = origin_used + conn_budget
                self._conn_used += conn_budget
                to_start.append(tid)
            if to_start:
                self._persist_locked()

        for tid in to_start:
            self._pool.submit(self._execute, tid)

    def _execute(self, tid: str) -> None:
        started = time.monotonic()
        origin = ""
        try:
            with self._lock:
                t = self._tasks.get(tid)
                if not t or t["status"] != "probing":
                    return
                t["updatedAt"] = time.time()
                raw_url = self._raw_urls.get(tid)
                if t.get("authRequired") and not raw_url:
                    # Persisted placeholder cannot authorize a request; fail honestly.
                    self._finish(tid, status="failed", error_code="auth_required",
                                 error_message=queue_privacy.REPASTE_ERROR,
                                 error_action="reauthorize", started=started)
                    return
                url = raw_url or t["url"]
                origin = urlsplit(url).netloc.lower()
                headers = dict(self._headers.get(tid) or {})
                pref = t["engineRequested"]
                conn_want = t.get("_planned_conns", int(t["connections"]))
                t_size = t.get("size")
                range_sup = bool(t.get("rangeSupported"))
                # Size only known after probe: if unknown, probe first unless explicit known.
            if t_size is None or not t.get("_probed") or t.get("_force_fresh"):
                try:
                    info = probe_resource(url, headers=headers, timeout=12.0, resolver=self._resolver)
                    with self._lock:
                        t = self._tasks.get(tid)
                        if not t or t["status"] != "probing":
                            return
                        t["size"] = info.size if info.size is not None else t.get("size")
                        t["etag"] = info.etag
                        t["rangeSupported"] = bool(info.range_supported and info.size is not None)
                        range_sup = t["rangeSupported"]
                        t["resumeSupported"] = info.resume_supported
                        t["mimeType"] = info.mime_type
                        if info.filename and info.filename != "download":
                            t["filename"] = info.filename
                        if info.is_html and info.category in ("other",) and not Path(t["filename"]).suffix:
                            raise DownloadError("not_a_file")
                        t["_probed"] = True
                        self._persist_locked()
                except DownloadError as exc:
                    self._finish(tid, status="failed", error_code=exc.code,
                                 error_message=exc.message, error_action=exc.action, started=started)
                    return
                except Exception:
                    self._finish(tid, status="failed", error_code="connect_failed",
                                 error_message="探测文件信息失败，请检查链接。", error_action="retry", started=started)
                    return

            engine_id, reason = select_engine(
                pref, headers=headers, range_supported=range_sup, size=t_size,
                resume_supported=bool(t.get("resumeSupported")), registry=self.registry)
            # Fallback if explicit aria2 binary missing/disabled.
            engine = self.registry.get(engine_id) or self.native
            engine_id = engine.engine_id

            with self._lock:
                t = self._tasks.get(tid)
                if not t or t["status"] != "probing":
                    return
                t["engineUsed"] = engine_id
                plan = make_plan(
                    DownloadRequest(
                        task_id=tid, url=url, save_dir=t["saveDir"], filename=t["filename"],
                        size=t.get("size"), range_supported=range_sup, etag=t.get("etag") or "",
                        connections=conn_want, part_name=t["partName"],
                    ),
                    t.get("size"), range_sup, t.get("etag") or "", engine_id,
                    max_connections=conn_want)
                t["connections"] = plan.connections
                # Adjust origin/global connection accounting to actual plan size.
                old_planned = int(t.get("_planned_conns", plan.connections))
                delta = plan.connections - old_planned
                self._conn_used = max(0, self._conn_used + delta)
                self._active_conns[tid] = plan.connections
                if origin:
                    self._origin_conns[origin] = max(0, self._origin_conns.get(origin, 0) + delta)
                t["_planned_conns"] = plan.connections
                t["segments"] = [[s, e] for s, e in plan.segments]
                self._persist_locked()

            if not t.get("partName"):
                t["partName"] = "payload.part"
            request = DownloadRequest(
                task_id=tid, url=url, save_dir=t["saveDir"], filename=t["filename"],
                headers=headers, size=t.get("size"), etag=t.get("etag") or "",
                last_modified=t.get("lastModified") or "", mime_type=t.get("mimeType") or "",
                range_supported=range_sup, resume_supported=bool(t.get("resumeSupported")),
                expected_sha256=t.get("expectedSha256") or "",
                connections=plan.connections,
                speed_limit_bps=int(t.get("speedLimitBps") or 0),
                engine_preference=pref, conflict_policy=t.get("conflictPolicy") or "rename",
                category=t.get("category") or "other", part_name=t.get("partName") or "payload.part",
                force_fresh=bool(t.get("_force_fresh", False)),
            )
            op = OpToken()
            with self._lock:
                if t["status"] != "probing" or tid not in self._active:
                    return
                t.pop("_force_fresh", None)
                t["status"] = "running"
                ctx = TaskContext(
                    task_id=tid, attempt=int(t.get("retryCount", 0)) + 1,
                    binding=t["_binding"],
                    pacer=DualPacer(self.global_bucket, self._task_buckets.setdefault(tid, TokenBucket(t["speedLimitBps"]))),
                    op=op, emit_progress=lambda p: self._on_progress(tid, op, p),
                    auto_retries=int(t.get("autoRetries", 3)), total_ref=[t.get("size")],
                )
                self._ops[tid] = ctx

            # Ensure binding stage dir exists for external engines too.
            from .. import stage_cleanup as sc
            folder = Path(request.save_dir)
            try:
                sc.reserve_stage(folder, request.binding_name if hasattr(request, "binding_name") else ctx.binding["name"], ctx.binding["token"])
            except Exception:
                pass

            try:
                result = engine.run(request, plan, ctx)
            except DownloadError as exc:
                self._finish(tid, status="failed", started=started, engine_used=engine_id,
                             error_code=exc.code, error_message=exc.message, error_action=exc.action)
                return
            except Exception:
                # The executor does not surface worker exceptions to the UI.
                # Never include engine exception text (it can contain a signed URL).
                self._finish(tid, status="failed", started=started, engine_used=engine_id,
                             error_code="engine_crashed", error_message="下载引擎异常停止，请核对文件后重试。",
                             error_action="retry")
                return
            with self._lock:
                current = self._tasks.get(tid)
                if current is None or current["status"] != "running":
                    return

            if result.status == "completed":
                self._finish(tid, status="completed", path=result.path, size=result.size,
                             published_identity="" if result.skipped else result.published_identity,
                             sha256=result.sha256, checksum_verified=result.checksum_verified,
                             engine_used=engine_id, started=started, error_message="同名文件已存在，已跳过。" if result.skipped else "")
            elif result.status == "paused":
                self._finish(tid, status="paused", size=result.size or None,
                             engine_used=engine_id, started=started, error_message=result.error_message or "已暂停。")
            elif result.status == "cancelled":
                self._finish(tid, status="cancelled", started=started, error_message="已取消。")
            else:
                # If aria2 failed before producing output and user chose auto, retry on native.
                if engine_id == "aria2" and pref == "auto" and result.error_code in ("engine_unavailable", "engine_crashed", "rpc_lost"):
                    with self._lock:
                        cur = self._tasks.get(tid)
                        if cur and cur["status"] == "running":
                            cur["engineRequested"] = "native"
                            cur["status"] = "queued"
                            cur["errorMessage"] = "aria2 不可用，已自动回退原生引擎。"
                            self._persist_locked()
                    return
                self._finish(tid, status="failed", error_code=result.error_code or "connect_failed",
                             error_message=result.error_message or "下载失败。",
                             error_action=result.error_action or "retry",
                             size=result.size if result.size else None,
                             checksum_verified=False if result.error_code == "checksum_mismatch" else None,
                             engine_used=engine_id, started=started)
        finally:
            with self._lock:
                t = self._tasks.get(tid)
                planned = int(t.get("_planned_conns", 1)) if t else 1
                self._release_slot(tid, origin, planned)
            self._wake_event.set()

    def _release_slot(self, tid: str, origin: str, conns: int) -> None:
        with self._lock:
            if tid not in self._active:
                self._ops.pop(tid, None)
                return
            self._active.discard(tid)
            self._ops.pop(tid, None)
            held_conns = self._active_conns.pop(tid, conns)
            held_origin = self._active_origin.pop(tid, origin)
            if held_origin:
                self._origin_conns[held_origin] = max(0, self._origin_conns.get(held_origin, 0) - held_conns)
            self._conn_used = max(0, self._conn_used - held_conns)
        self._wake_event.set()

    def _on_progress(self, tid: str, op: OpToken, p) -> None:
        with self._lock:
            t = self._tasks.get(tid)
            ctx = self._ops.get(tid)
            if not t or t["status"] != "running" or ctx is None or ctx.op is not op:
                return
            if p.status in ("paused", "cancelled"):
                return
            now = time.time()
            t["downloadedBytes"] = int(p.downloaded_bytes)
            if p.total_bytes:
                t["size"] = int(p.total_bytes)
            t["speedBps"] = float(p.speed_bps)
            t["elapsedSec"] = max(0.1, now - t["createdAt"]) if p.stage == "download" else t.get("elapsedSec", 0)
            t["peakSpeedBps"] = max(float(t.get("peakSpeedBps") or 0), float(p.speed_bps))
            t["updatedAt"] = now
        # Persist lightweight snapshot at most periodically via caller throttling in progress calls.
        self._notify_changed()

    def _finish(self, tid: str, *, status: str, started: float, path: str = "", size: int | None = None,
                published_identity: str = "",
                sha256: str = "", checksum_verified=None, engine_used: str = "",
                error_code: str = "", error_message: str = "", error_action: str = "") -> None:
        with self._lock:
            t = self._tasks.get(tid)
            if not t:
                return
            # A pause, cancellation or requeue while probing supersedes that attempt.
            if t["status"] not in ("probing", "running"):
                return
            ctx = self._ops.get(tid)
            if status == "paused" and ctx and ctx.resume_after_pause:
                status = "queued"
                error_message = ""
            t["status"] = status
            if path:
                t["filename"] = Path(path).name
                t["downloadedBytes"] = int(size or t.get("size") or 0)
                t["size"] = int(size or t.get("size") or 0)
            elif size:
                t["downloadedBytes"] = max(int(t.get("downloadedBytes") or 0), int(size))
            if sha256:
                t["sha256"] = sha256
            if checksum_verified is not None:
                t["checksumVerified"] = bool(checksum_verified)
            if engine_used:
                t["engineUsed"] = engine_used
            t["errorCode"] = error_code
            t["errorMessage"] = error_message
            t["errorAction"] = error_action
            now = time.time()
            t["elapsedSec"] = round(max(0.01, time.monotonic() - started), 3) if status in ("completed", "failed") else t.get("elapsedSec", 0)
            t["updatedAt"] = now
            if status == "completed":
                t["publishedIdentity"] = published_identity
                t["completedAt"] = now
            self._persist_locked()
        self._notify_changed()
