"""Runtime orchestrator binding store, dedup, subscriptions, bookshelf, presets,
automation and business completion signals together (S01–S08).

No Qt dependencies: can run in background threads or plain Python. Qt Bridge wraps
calls and moves disk/file checks off the UI thread where needed.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from .automation import AutomationEngine, TRIGGER_TYPES
from .bookshelf import BookshelfManager
from .dedup import DedupEngine
from .identity import identity_from_url, redact_text, resource_identity
from .ingest import (
    Ingester,
    import_comic_records,
    import_general_tasks,
    import_history_store,
    ingest_general_task,
    ingest_video_task,
)
from .presets import PRESET_FIELDS, PresetStore
from .store import SmartLibraryStore
from .subscriptions import SubscriptionCenter, source_capability

# Host event names (queue/comic/general) mapped onto whitelisted automation triggers.
HOST_EVENT_ALIASES = {
    "task_failed": "download_failed",
    "verification_completed": "file_verified",
}
HOST_TERMINAL_STATUSES = ("completed", "failed", "partial_failed")
TRANSIENT_ERROR_HINTS = ("timeout", "timed out", "network", "reset", "503", "502", "断流", "网络", "超时")


class SmartRuntime:
    def __init__(self, data_dir: str | Path, *, clock=time.time, background_ingest: bool = True) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "smart_library.sqlite3"
        self.clock = clock
        self.lock = threading.RLock()
        self.store = SmartLibraryStore(self.db_path, clock=clock)
        self.presets = PresetStore(self.store, clock=clock)
        self.dedup = DedupEngine(self.store, clock=clock)
        self.ingester = Ingester(self.store)
        self._settings_path = self.data_dir / "smart_library_settings.json"
        self._lineage_path = self.data_dir / "automation_lineage.json"
        self.settings = self._load_settings()

        # Real download dispatchers (set by bridge/controller integration).
        self.video_enqueue_fn = None
        self.general_enqueue_fn = None
        self.comic_enqueue_fn = None
        self.download_history = None
        self.queue_lookup = lambda: []
        self.network_type_fn = lambda: "wifi"
        self.notify_messages: list[tuple[str, str]] = []
        self.last_enqueue_error = ""

        self._video_queue = None
        self._files_manager = None
        self._comic_bridge = None
        self._task_lineage: dict[str, dict] = self._load_lineage()
        self._host_task_state: dict[str, dict] = {}
        self._pending_retries: list[tuple[float, str, str]] = []

        self.bookshelf = BookshelfManager(
            self.store, clock=clock, download_history=None, dedup=self.dedup,
        )
        self.subscriptions = SubscriptionCenter(
            self.store, clock=clock, dedup=self.dedup,
            enqueue_fn=self._dispatch_subscription_item,
            preset_resolver=self._resolve_preset_for_sub,
            queue_lookup=lambda: self.queue_lookup(),
            network_type_fn=lambda: self.network_type_fn(),
            notify_fn=lambda sub, items: self._notify(
                f"订阅「{sub.get('title', '')[:30]}」新增 {len(items)} 项",
                "；".join(str(i.get("title", ""))[:30] for i in items[:3]),
            ),
        )
        self.automation = AutomationEngine(
            self.store, clock=clock, dedup=self.dedup, preset_store=self.presets,
            network_type_fn=lambda: self.network_type_fn(), hooks=self._automation_hooks(),
        )
        self.automation.global_enabled = bool(self.settings.get("automation_enabled", False))
        self.subscriptions.global_paused = bool(self.settings.get("subscriptions_paused", False))
        self.background_ingest = background_ingest
        self._known_video_tasks: set[str] = set()
        self._known_general_tasks: set[str] = set()
        self._started = False
        self._timer_stop = threading.Event()
        self._timer_thread: threading.Thread | None = None
        self._seen_event_seq = int(self.store.conn.execute("SELECT COALESCE(MAX(seq),0) FROM event_log").fetchone()[0] or 0)

    # ------------------------------------------------------------------
    # Settings persistence (small JSON, separate from resource DB)
    # ------------------------------------------------------------------
    def _load_settings(self) -> dict:
        defaults = {
            "schema": 1, "auto_classify_enabled": False, "classify_category": "none",
            "template_video": "{作者}/{合集}/{序号:03} - {标题}.{扩展名}",
            "template_comic": "{作品名}/第{序号:03}话 - {章节名}.{扩展名}",
            "automation_enabled": False, "subscriptions_paused": False,
            "in_library_enabled": True, "default_base_dir": "",
        }
        if self._settings_path.is_file():
            try:
                data = json.loads(self._settings_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for k in defaults:
                        if k in data and isinstance(data[k], type(defaults[k])):
                            defaults[k] = data[k]
            except (OSError, ValueError):
                pass
        return defaults

    def save_settings(self, patch: dict) -> dict:
        for k, v in patch.items():
            if k in self.settings and isinstance(v, type(self.settings[k])):
                self.settings[k] = v
        if "automation_enabled" in patch:
            self.automation.global_enabled = bool(patch["automation_enabled"])
            if patch["automation_enabled"]:
                # Re-enabling the global switch also clears the emergency-stop flag.
                self.automation.global_paused = False
        if "subscriptions_paused" in patch:
            self.subscriptions.global_paused = bool(patch["subscriptions_paused"])
        try:
            tmp = self._settings_path.with_name(f".smart_settings-{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._settings_path)
        except OSError:
            pass
        return dict(self.settings)

    # ------------------------------------------------------------------
    # Automation lineage persistence (bounded; prevents loops across restarts)
    # ------------------------------------------------------------------
    def _load_lineage(self) -> dict[str, dict]:
        try:
            data = json.loads(self._lineage_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                out = {}
                cutoff = float(self.clock()) - 14 * 86400
                for tid, ent in data.items():
                    if not (isinstance(tid, str) and isinstance(ent, dict) and ent.get("originRuleId")):
                        continue
                    at = float(ent.get("at") or 0)
                    if at and at < cutoff:
                        continue
                    out[tid] = {
                        "originRuleId": str(ent.get("originRuleId") or ""),
                        "depth": int(ent.get("depth") or 0),
                        "causalChain": [str(x) for x in (ent.get("causalChain") or [])][:10],
                        "causationEventId": str(ent.get("causationEventId") or ""),
                        "at": at,
                    }
                return out
        except (OSError, ValueError, TypeError):
            pass
        return {}

    def _save_lineage(self) -> None:
        try:
            tmp = self._lineage_path.with_name(f".automation_lineage-{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_text(json.dumps(self._task_lineage, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._lineage_path)
        except OSError:
            pass

    def remember_task_lineage(self, task_id: str, opts: dict | None) -> None:
        """Persist causal metadata for a task enqueued by an automation rule."""
        if not task_id or not isinstance(opts, dict):
            return
        origin = str(opts.get("originRuleId") or "")
        if not origin:
            return
        entry = {
            "originRuleId": origin,
            "depth": int(opts.get("depth") or 0),
            "causalChain": [str(x) for x in (opts.get("causalChain") or [])][:10],
            "causationEventId": str(opts.get("causationEventId") or ""),
            "at": float(self.clock()),
        }
        with self.lock:
            self._task_lineage[str(task_id)] = entry
            # Time/scale based retention: never evict active rule tasks merely
            # because >500 tasks were enqueued in a batch (loop-guard safety).
            cutoff = float(self.clock()) - 14 * 86400
            expired = [k for k, v in self._task_lineage.items()
                       if isinstance(v, dict) and float(v.get("at") or 0) and float(v["at"]) < cutoff]
            for k in expired[:1000]:
                self._task_lineage.pop(k, None)
            while len(self._task_lineage) > 20000:
                self._task_lineage.pop(next(iter(self._task_lineage)))
            self._save_lineage()

    # ------------------------------------------------------------------
    # Automation state & host event bridge
    # ------------------------------------------------------------------
    def automation_ready(self) -> bool:
        """Cheap guard: automation defaults OFF; disabled means zero event work."""
        try:
            return bool(self.automation.global_enabled and not self.automation.global_paused)
        except Exception:
            return False

    def prime_host_tasks(self, kind: str, tasks) -> None:
        """Mark currently existing tasks as already seen (no events emitted).

        Called when automation is enabled so historical/finished tasks are not
        replayed as fresh events.
        """
        if not tasks:
            return
        with self.lock:
            for task in tasks:
                if not isinstance(task, dict):
                    continue
                tid = str(task.get("id") or task.get("taskId") or "")
                if not tid:
                    continue
                key = f"{kind}:{tid}"
                if key in self._host_task_state:
                    continue
                status = str(task.get("status") or "")
                self._host_task_state[key] = {
                    "status": status, "gen": 0,
                    "terminal": status if status in ("completed", "failed", "partial_failed") else "",
                }

    def _all_queue_tasks(self) -> list[dict]:
        """Unified task snapshot for queue-claim reconciliation/dedup across all lanes."""
        out: list[dict] = []
        q = getattr(self, "_video_queue", None)
        if q is not None:
            try:
                out.extend(v for v in getattr(q, "tasks", {}).values() if isinstance(v, dict))
            except Exception:
                pass
        fm = getattr(self, "_files_manager", None)
        if fm is not None:
            try:
                for t in fm.list_tasks():
                    if isinstance(t, dict):
                        tid = str(t.get("taskId") or t.get("id") or "")
                        if tid:
                            out.append({"id": tid, "taskId": tid, "status": t.get("status") or "",
                                        "operation": "file", "kind": "general"})
            except Exception:
                pass
        cb = getattr(self, "_comic_bridge", None)
        if cb is not None:
            try:
                for tid, ent in (getattr(cb, "_tasks", {}) or {}).items():
                    if isinstance(ent, dict):
                        row = ent.get("row") or {}
                        out.append({"id": str(tid), "taskId": str(tid), "status": row.get("status") or "",
                                    "operation": ent.get("kind") or "comic", "kind": "comic"})
            except Exception:
                pass
        return out

    @staticmethod
    def _looks_transient(text) -> bool:
        low = str(text or "").lower()
        return any(h in low for h in TRANSIENT_ERROR_HINTS)

    @staticmethod
    def _safe_size(path) -> int | None:
        if not path:
            return None
        try:
            return Path(str(path)).stat().st_size
        except OSError:
            return None

    def _resource_for_task(self, task_id: str) -> str:
        if not task_id:
            return ""
        try:
            row = self.store.conn.execute(
                "SELECT resource_id FROM task_links WHERE task_id=? LIMIT 1", (task_id,)).fetchone()
            return str(row["resource_id"]) if row else ""
        except Exception:
            return ""

    def _host_event_payload(self, kind: str, task: dict) -> dict:
        tid = str(task.get("id") or task.get("taskId") or "")
        status = str(task.get("status") or "")
        directory = str(task.get("saveDir") or task.get("save_directory") or "")[:512]
        ev: dict = {"taskId": tid, "id": tid, "hostKind": kind,
                    "directory": directory, "saveDir": directory}
        if kind == "general":
            filename = str(task.get("filename") or "")
            err = task.get("errorMessage") or task.get("errorCode") or ""
            url = str(task.get("url") or "")
            auto = identity_from_url(url) if url else None
            ev.update({
                "title": redact_text(filename or "通用下载")[:200],
                "url": url,
                "contentType": "file",
                "sourceId": (auto or {}).get("sourceId") or (urlsplit(url).hostname or "http"),
                "workKey": (auto or {}).get("workKey") or "",
                "itemKey": (auto or {}).get("itemKey") or "main",
                "format": Path(filename).suffix.lstrip(".").lower(),
                "size": task.get("size") if isinstance(task.get("size"), int) else None,
                "error": redact_text(str(err))[:200],
                "errorCode": str(task.get("errorCode") or ""),
                "transient": self._looks_transient(err) or bool(task.get("transient")),
                "downloaded": status == "completed",
                "downloadState": "downloaded" if status == "completed" else ("missing" if status == "failed" else ""),
                "verified": bool(task.get("checksumVerified")),
            })
        elif kind == "comic":
            products = task.get("products")
            total = 0
            if isinstance(products, list):
                for p in products:
                    if isinstance(p, dict):
                        total += int(p.get("size") or 0) if isinstance(p.get("size"), int) else (self._safe_size(p.get("path")) or 0)
            elif status == "completed":
                total = int(task.get("size") or 0) if isinstance(task.get("size"), int) else 0
            ev.update({
                "title": redact_text(str(task.get("title") or "漫画任务"))[:200],
                "contentType": "comic",
                "sourceId": str(task.get("sourceId") or "mangadex"),
                "workId": str(task.get("workId") or ""),
                "workKey": str(task.get("workId") or ""),
                "chapterId": str(task.get("chapterId") or ""),
                "groupId": str(task.get("groupId") or ""),
                "format": str(task.get("format") or "").lower().lstrip("."),
                "size": total or None,
                "error": redact_text(str(task.get("error") or ""))[:200],
                "partial": status == "partial_failed",
                "downloaded": status == "completed",
                "downloadState": "downloaded" if status == "completed" else ("missing" if status in ("failed", "partial_failed") else ""),
                "verified": bool(task.get("verified")) and status in ("completed", "partial_failed"),
            })
        else:
            op = str(task.get("operation") or "download")
            ct = "video"
            if op in ("download_audio", "download_original_audio"):
                ct = "audio"
            elif op == "download_cover":
                ct = "image"
            fp = str(task.get("filePath") or "")
            err = task.get("error") or ""
            url = str(task.get("url") or "")
            auto = identity_from_url(url) if url else None
            ev.update({
                "title": redact_text(str(task.get("name") or task.get("title") or "视频任务"))[:200],
                "url": url,
                "contentType": ct,
                "sourceId": (auto or {}).get("sourceId") or str(task.get("provider") or "video"),
                "workKey": (auto or {}).get("workKey") or str(task.get("workKey") or ""),
                "itemKey": (auto or {}).get("itemKey") or "main",
                "format": Path(fp).suffix.lstrip(".").lower() if fp else "",
                "quality": task.get("height") or task.get("height_limit") or "",
                "size": self._safe_size(fp) or (task.get("size") if isinstance(task.get("size"), int) else None),
                "part": (auto or {}).get("episodeNo") or task.get("part"),
                "error": redact_text(str(err))[:200],
                "errorCode": str(task.get("errorCode") or ""),
                "transient": bool(task.get("transient")) or self._looks_transient(err),
                "downloaded": status == "completed",
                "downloadState": "downloaded" if status == "completed" else ("missing" if status == "failed" else ""),
                "verified": bool(task.get("verified") or task.get("fileStamp")) and status == "completed",
            })
        rid = str(task.get("resourceId") or "") or self._resource_for_task(tid)
        if rid:
            ev["resourceId"] = rid
        lineage = self._task_lineage.get(tid)
        if lineage:
            ev.update(lineage)
        return ev

    def observe_host_task(self, kind: str, task: dict) -> list[dict]:
        """Observe one host task snapshot and dispatch whitelisted automation events.

        Default OFF: returns immediately with zero DB/state work. Generation handling
        accepts an explicit ``_hostGen`` from the queue bridge, or uses terminal
        tokens (completedAt/updatedAt) so fast retries never lose their new terminal
        event and a late old generation is ignored.
        """
        if not isinstance(task, dict) or not self.automation_ready():
            return []
        kind = str(kind or "video")
        tid = str(task.get("id") or task.get("taskId") or "")
        if not tid:
            return []
        status = str(task.get("status") or "")
        if not status:
            return []
        dispatched: list[dict] = []
        terminal_statuses = ("completed", "failed", "partial_failed")
        with self.lock:
            key = f"{kind}:{tid}"
            st = self._host_task_state.get(key)
            is_new = st is None
            if is_new:
                st = {"status": "", "gen": 0, "terminal": "", "terminalToken": ""}
                self._host_task_state[key] = st
                while len(self._host_task_state) > 4000:
                    self._host_task_state.pop(next(iter(self._host_task_state)))
            raw_gen = task.get("_hostGen")
            has_gen = isinstance(raw_gen, int) and not isinstance(raw_gen, bool)
            if has_gen:
                cur_gen = int(st.get("gen", 0))
                if raw_gen < cur_gen:
                    return []  # late callback from an older generation
                if raw_gen > cur_gen:
                    st["gen"] = raw_gen
                    st["terminal"] = ""
                    st["terminalToken"] = ""
            term_token = str(task.get("completedAt") or task.get("updatedAt") or task.get("updated_at") or "")
            events: list[str] = []
            # task_created only on first live (non-terminal, non-paused) observation.
            if is_new and status in ("queued", "running", "downloading", "probing", "scheduled", "pending"):
                events.append("task_created")
            prev_status = st["status"]
            if (not has_gen and prev_status in terminal_statuses and status not in terminal_statuses):
                st["gen"] = int(st.get("gen", 0)) + 1
                st["terminal"] = ""
                st["terminalToken"] = ""
            if status == "completed":
                same_terminal = (st.get("terminal") == "completed" and
                                 (not term_token or not st.get("terminalToken")
                                  or term_token == st.get("terminalToken")))
                if not same_terminal:
                    events.append("download_succeeded")
                    payload_check = self._host_event_payload(kind, task)
                    if payload_check.get("verified"):
                        events.append("file_verified")
                    st["terminal"] = "completed"
                    st["terminalToken"] = term_token
            elif status in ("failed", "partial_failed"):
                same_terminal = (st.get("terminal") == status and
                                 (not term_token or not st.get("terminalToken")
                                  or term_token == st.get("terminalToken")))
                if not same_terminal:
                    events.append("download_failed")
                    st["terminal"] = status
                    st["terminalToken"] = term_token
            st["status"] = status
            ev_payload = None
            for ev_type in events:
                if ev_payload is None:
                    ev_payload = self._host_event_payload(kind, task)
                gen = int(st.get("gen", 0))
                if ev_type == "task_created" and ev_payload.get("causationEventId"):
                    event_id = f"derived:{ev_payload['causationEventId']}:{tid}:task_created"
                else:
                    event_id = f"host:{kind}:{ev_type}:{tid}:g{gen}"
                res = self._dispatch_host_payload(ev_type, ev_payload, event_id)
                if res is not None:
                    dispatched.append({"type": ev_type, "eventId": event_id, "result": res})
        return dispatched

    def _dispatch_host_payload(self, event_type: str, payload: dict, event_id: str) -> dict | None:
        if not self.automation_ready():
            return None
        mapped = HOST_EVENT_ALIASES.get(event_type, event_type)
        if mapped not in TRIGGER_TYPES:
            return None
        try:
            return self.automation.dispatch(mapped, dict(payload), event_id=event_id)
        except Exception:
            return None

    def dispatch_host_event(self, event_type: str, event: dict, *, event_id: str = "") -> dict | None:
        """Dispatch a whitelisted host event (no-op when automation is off)."""
        if not self.automation_ready() or not isinstance(event, dict):
            return None
        mapped = HOST_EVENT_ALIASES.get(event_type, event_type)
        if mapped not in TRIGGER_TYPES:
            return None
        eid = event_id or str(event.get("eventId") or uuid.uuid4().hex)
        return self._dispatch_host_payload(mapped, event, eid)

    # ------------------------------------------------------------------
    # Hooks
    # ------------------------------------------------------------------
    def _automation_hooks(self) -> dict:
        return {
            "enqueue": self._automation_enqueue,
            "tag": lambda rids, tags: self.store.set_tags(rids, add=tags),
            "favorite": lambda rids, fav: self.store.set_favorite(rids, fav),
            "notify": self._notify,
            "retry": self._hook_retry,
            "pause": self._hook_pause,
            "priority": self._hook_priority,
        }

    def _hook_pause(self, task_ids) -> None:
        if not task_ids:
            return
        queue = self._video_queue
        tasks = getattr(queue, "tasks", {}) if queue is not None else {}
        fm = self._files_manager
        cb = self._comic_bridge
        for tid in list(task_ids)[:50]:
            tid = str(tid)
            if tid in tasks:
                try:
                    queue.pause(tid)
                except Exception:
                    pass
                continue
            if fm is not None and hasattr(fm, "pause"):
                try:
                    t = fm.get_task(tid) if hasattr(fm, "get_task") else None
                    if isinstance(t, dict) and t.get("status") in ("queued", "running", "probing", "scheduled"):
                        fm.pause([tid])
                        continue
                except Exception:
                    pass
            if cb is not None and hasattr(cb, "pauseTask"):
                try:
                    ent = (getattr(cb, "_tasks", {}) or {}).get(tid)
                    if isinstance(ent, dict) and (ent.get("row") or {}).get("status") in ("queued", "running", "downloading", "packaging", "verifying"):
                        cb.pauseTask(tid)
                except Exception:
                    pass

    def _hook_priority(self, task_ids, priority) -> None:
        if not task_ids:
            return
        queue = self._video_queue
        tasks = getattr(queue, "tasks", {}) if queue is not None else {}
        level_video = 1 if int(priority or 0) > 0 else 0
        p = int(priority or 0)
        level_general = 2 if p > 0 else (0 if p < 0 else 1)
        fm = self._files_manager
        for tid in list(task_ids)[:50]:
            tid = str(tid)
            if tid in tasks:
                try:
                    queue.set_priority(tid, level_video)
                except Exception:
                    pass
                continue
            if fm is not None and hasattr(fm, "set_priority") and hasattr(fm, "get_task"):
                try:
                    if isinstance(fm.get_task(tid), dict):
                        fm.set_priority([tid], level_general)
                except Exception:
                    pass

    def _hook_retry(self, task_id: str, delay: int) -> bool:
        if not task_id:
            return False
        tid = str(task_id)
        queue = self._video_queue
        qtask = getattr(queue, "tasks", {}).get(tid) if queue is not None else None
        fm = self._files_manager
        ftask = None
        if qtask is None and fm is not None and hasattr(fm, "get_task"):
            try:
                t = fm.get_task(tid)
                ftask = t if isinstance(t, dict) else None
            except Exception:
                ftask = None
        kind = ""
        if isinstance(qtask, dict):
            kind = "video"
            if qtask.get("status") != "failed":
                return False
        elif isinstance(ftask, dict):
            kind = "general"
            if ftask.get("status") != "failed":
                return False
        else:
            return False
        delay = max(0, min(int(delay or 0), 86400))
        with self.lock:
            if len(self._pending_retries) >= 50:
                return False
            self._pending_retries.append((float(self.clock()) + delay, kind, tid))
        return True

    def _process_due_retries(self) -> int:
        now = float(self.clock())
        due: list[tuple[str, str]] = []
        with self.lock:
            if not self._pending_retries:
                return 0
            keep = []
            for due_at, kind, tid in self._pending_retries:
                if due_at <= now:
                    due.append((kind, tid))
                else:
                    keep.append((due_at, kind, tid))
            self._pending_retries = keep
        ran = 0
        for kind, tid in due:
            if kind == "video":
                queue = self._video_queue
                task = getattr(queue, "tasks", {}).get(tid) if queue is not None else None
                if not isinstance(task, dict) or task.get("status") != "failed":
                    continue
                try:
                    queue.retry(tid)
                    ran += 1
                except Exception:
                    pass
            elif kind == "general":
                fm = self._files_manager
                try:
                    task = fm.get_task(tid) if fm is not None else None
                    if isinstance(task, dict) and task.get("status") == "failed":
                        if hasattr(fm, "retry"):
                            fm.retry([tid])
                            ran += 1
                        elif hasattr(fm, "resume"):
                            fm.resume([tid])
                            ran += 1
                except Exception:
                    pass
        return ran

    def _notify(self, title: str, body: str) -> None:
        self.notify_messages.append((redact_text(title), redact_text(body)))
        self.notify_messages[:] = self.notify_messages[-50:]

    def _automation_enqueue(self, item: dict, opts: dict) -> dict | None:
        if item.get("contentType") == "comic" or item.get("chapterId"):
            return self._comic_enqueue_resolved(item, opts) if self.comic_enqueue_fn else None
        if item.get("contentType") == "file" and item.get("url"):
            return self._general_enqueue_resolved(item, opts) if self.general_enqueue_fn else None
        if item.get("url"):
            return self._video_enqueue_resolved(item, opts) if self.video_enqueue_fn else None
        return None

    def _dispatch_subscription_item(self, item: dict, opts: dict) -> dict | None:
        """Enqueue one subscription item via the real business queue (when attached).

        Never fabricates a task id: if the matching host queue is not attached the
        item stays pending and an explicit error is recorded.
        """
        opts = dict(opts or {})
        kind = item.get("contentType") or ("comic" if item.get("chapterId") else "video")
        if kind == "comic" or item.get("chapterId"):
            if self.comic_enqueue_fn is None:
                self.last_enqueue_error = "漫画下载器未接入，无法自动下载该漫画订阅条目"
                return None
            return self.comic_enqueue_fn(item, opts)
        if kind == "file":
            if self.general_enqueue_fn is None or not item.get("url"):
                self.last_enqueue_error = "通用文件下载管理器未接入，无法自动下载该订阅条目"
                return None
            return self._general_enqueue_resolved(item, dict(opts, directory=opts.get("directory") or opts.get("saveDir") or ""))
        if self.video_enqueue_fn is None or not item.get("url"):
            self.last_enqueue_error = "视频队列未接入，无法自动下载该订阅条目"
            return None
        return self.video_enqueue_fn(item, opts)

    def _resolve_preset_for_sub(self, preset_id: str, content_type: str, item: dict) -> dict:
        return self.presets.resolve(
            context_preset_id=preset_id or "", resource_type=content_type or "video",
            source_id=str(item.get("sourceId") or ""),
        )["resolved"]

    # ------------------------------------------------------------------
    # Preset resolution + capability protection (shared by all enqueue entries)
    # ------------------------------------------------------------------
    def _template_fields(self, item: dict, params: dict) -> dict:
        title = str(item.get("title") or item.get("name") or item.get("filename") or "")
        work_title = str(item.get("workTitle") or item.get("work_title") or title)
        return {
            "title": title,
            "author": str(item.get("author") or ""),
            "work_title": work_title,
            "collection": str(item.get("collection") or item.get("collectionTitle") or ""),
            "chapter": str(item.get("chapterTitle") or item.get("chapter") or ""),
            "episode": item.get("episode") or item.get("part") or 1,
            "index": item.get("index") or item.get("part") or 1,
            "source": str(item.get("sourceId") or item.get("source") or ""),
            "publish_date": item.get("publishedAt") or item.get("publish_date") or "",
            "quality": str(item.get("quality") or params.get("maxHeight") or ""),
            "format": str(params.get("outputFormat") or ""),
            "language": str(item.get("language") or ""),
            "resource_id": str(item.get("resourceId") or ""),
            "content_type": str(params.get("contentType") or item.get("contentType") or ""),
        }

    def _template_target(self, base_dir: str, template: str, fields: dict, category: str,
                         ext_hint: str) -> dict:
        """Resolve a preset naming template to (directory, stem/filename) without touching disk."""
        try:
            from ..smartlib import templates as tpl
            rel = tpl.plan_relative(
                template=template, fields=fields, ext=ext_hint or "bin",
                category=category if category in tpl.CATEGORIES and category != "none" else "none",
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"命名模板无效：{exc}"[:120]}
        if not rel.get("ok"):
            return {"ok": False, "error": f"命名模板无效：{rel.get('error', '')}"[:120]}
        rel_path = rel["relPath"]
        rel_dir = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
        base = Path(base_dir).resolve()
        target_dir = (base / Path(*rel_dir.split("/"))) if rel_dir else base
        try:
            target_dir.resolve().relative_to(base)
        except ValueError:
            return {"ok": False, "error": "模板目标路径超出保存目录，已拒绝"}
        if tpl.has_symlink_in_chain(base, target_dir):
            return {"ok": False, "error": "保存路径包含符号链接或目录联接点，已拒绝"}
        return {"ok": True, "directory": str(target_dir), "relDir": rel_dir,
                "stem": rel.get("stem") or "未命名", "filename": rel.get("filename") or ""}

    def prepare_enqueue(self, content_type: str, item: dict, opts: dict | None = None,
                        source_caps: dict | None = None) -> dict:
        """Resolve 5-level preset precedence and check capability truthfully.

        Returns {ok, params, problems, fallbacks, notes, error, layers}. When
        capability cannot be met and allowFallback is false, ok is False and the
        caller must not enqueue (never silently change quality/audio/format).
        """
        opts = dict(opts or {})
        item = dict(item or {})
        ctype = str(content_type or item.get("contentType") or "video")
        if ctype not in ("video", "audio", "image", "comic", "pan", "file"):
            ctype = "video"
        user_choice = opts.get("userChoice") if isinstance(opts.get("userChoice"), dict) else None
        task_override = dict(opts.get("taskOverride") or {})
        preset_inline = opts.get("preset") if isinstance(opts.get("preset"), dict) else {}
        if not opts.get("presetId") and preset_inline:
            task_override = {**preset_inline, **task_override}
        for k, v in opts.items():
            if k in PRESET_FIELDS and k not in ("saveDir", "contentType"):
                if v is None or (isinstance(v, str) and not v.strip()):
                    continue
                task_override.setdefault(k, v)
        if item.get("audioMode") and "audioMode" not in task_override:
            task_override["audioMode"] = item["audioMode"]
        explicit_dir = str(opts.get("directory") or opts.get("saveDir") or "").strip()
        if explicit_dir:
            task_override["saveDir"] = explicit_dir
        try:
            res = self.presets.resolve(
                user_choice=user_choice, task_override=task_override or None,
                context_preset_id=str(opts.get("presetId") or ""),
                resource_type=ctype, source_id=str(item.get("sourceId") or ""),
            )
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "params": {}, "problems": [f"下载方案解析失败：{exc}"[:120]],
                    "fallbacks": [], "notes": [], "error": "方案解析失败", "layers": []}
        params = dict(res["resolved"])
        if not params.get("saveDir"):
            params["saveDir"] = str(opts.get("defaultDirectory") or self.settings.get("default_base_dir") or "")
        problems: list[str] = []
        fallbacks: list[str] = []
        notes: list[str] = []
        allow_fb = bool(params.get("allowFallback", False))

        if params.get("network") == "wifi_only" and self.network_type_fn() not in ("wifi", "unmetered"):
            problems.append("方案要求仅在 Wi-Fi 网络下载，当前网络不满足，未入队")

        out_fmt = str(params.get("outputFormat") or "").lower()
        audio_mode = str(params.get("audioMode") or "video")
        audio_fmt = str(params.get("audioFormat") or "").lower()
        atts = params.get("attachments") or []
        if not isinstance(atts, list):
            atts = []

        if ctype == "comic":
            caps = {"supportedFormats": {"cbz", "epub", ""}}
            if params.get("template"):
                notes.append("漫画成书使用内置命名规则，方案自定义命名模板本次未应用")
        elif ctype == "file":
            caps = {"supportedFormats": {"file", "original", ""}}
            if atts:
                if allow_fb:
                    fallbacks.append("通用文件下载不支持附件偏好，已忽略")
                else:
                    problems.append("通用文件下载不支持附件偏好（未获允许不静默忽略）")
        else:
            if audio_mode == "mp3":
                supported = {"mp3", "original", ""}
                if audio_fmt and audio_fmt not in ("mp3", "original"):
                    problems.append(f"MP3 模式不支持指定音频格式 {audio_fmt}，未入队")
                if out_fmt and out_fmt not in ("mp3", "original"):
                    problems.append(f"MP3 模式与输出格式 {out_fmt} 不兼容，未入队")
            elif audio_mode == "original_audio":
                supported = {"original", ""}
                if audio_fmt and audio_fmt != "original":
                    msg = f"原音轨模式未选择具体音轨，无法强制音频格式 {audio_fmt}"
                    (fallbacks if allow_fb else problems).append(msg + ("" if allow_fb else "（未获允许不静默改格式）"))
                if out_fmt and out_fmt not in ("original", "m4a", "opus", "flac", "mp3"):
                    problems.append(f"音频模式不支持输出格式 {out_fmt}，未入队")
            else:
                supported = {"mp4", "original", ""}
                if out_fmt in ("mkv", "webm"):
                    if allow_fb:
                        fallbacks.append(f"视频队列无法强制 {out_fmt.upper()} 容器，已按来源可用流继续")
                    else:
                        problems.append(f"视频队列无法强制指定 {out_fmt.upper()} 容器（未获允许不静默改变输出格式）")
                elif out_fmt in ("mp3", "m4a", "opus", "flac", "cbz", "epub", "images", "file"):
                    problems.append(f"视频模式不支持输出格式 {out_fmt}，未入队")
            caps = {"supportedFormats": supported}
            if item.get("availableHeights"):
                caps["availableHeights"] = list(item["availableHeights"])
            codec = str(params.get("codec") or "auto")
            if codec != "auto" and audio_mode != "video":
                problems.append("音频模式下不支持视频编码限制，未入队")
            pri = params.get("priority", 0)
            if isinstance(pri, int) and pri < 0:
                if allow_fb:
                    fallbacks.append("视频队列不支持降低优先级，已按普通优先级处理")
                else:
                    problems.append("视频队列不支持负优先级（仅支持普通/置顶），未入队")
            if params.get("concurrency") is not None:
                if allow_fb:
                    fallbacks.append("视频队列不支持单任务并发偏好，已使用全局并发设置")
                else:
                    problems.append("视频队列不支持单任务并发偏好，未入队")
            if atts:
                if audio_mode != "video":
                    if allow_fb:
                        fallbacks.append("音频模式忽略附件偏好")
                    else:
                        problems.append("音频提取模式不支持附件偏好，未入队")
                else:
                    bad = [a for a in atts if a not in ("cover", "subtitle", "danmaku")]
                    if bad:
                        if allow_fb:
                            fallbacks.append(f"已忽略不支持的附件类型：{'、'.join(bad)}")
                        else:
                            problems.append(f"不支持的附件类型：{'、'.join(bad)}，未入队")
                    if "subtitle" in atts:
                        track = item.get("subtitleTrack") or opts.get("subtitleTrack") or opts.get("subtitle_track")
                        has_bili = False
                        url = str(item.get("url") or "")
                        if not track and url:
                            try:
                                from .. import bili_batch
                                has_bili = bool(bili_batch.supported(url))
                            except Exception:
                                has_bili = False
                        if not track and not has_bili:
                            msg = "方案要求附加字幕，但当前任务未提供字幕轨道且来源不支持自动选择"
                            if allow_fb:
                                fallbacks.append(msg + "，已跳过字幕附件")
                            else:
                                problems.append(msg + "（未获允许不静默忽略）")
                    if "danmaku" in atts:
                        area = item.get("danmakuArea") or opts.get("danmakuArea")
                        if area is None:
                            msg = "方案要求附加弹幕，但未指定弹幕区域"
                            if allow_fb:
                                fallbacks.append(msg + "，已跳过弹幕附件")
                            else:
                                problems.append(msg + "（未获允许不静默忽略）")
        chk = self.presets.check_capability(params, caps)
        for p in chk.get("problems", []):
            if p not in problems:
                problems.append(p)
        for f in chk.get("fallbacksApplied", []):
            if f not in fallbacks:
                fallbacks.append(f)
        if out_fmt == "mp4" and audio_mode == "video" and ctype not in ("comic", "file"):
            notes.append("视频容器按来源可用流选择，已使用兼容优先策略倾向 MP4")
        return {"ok": not problems, "params": params, "problems": problems,
                "fallbacks": fallbacks, "notes": notes, "error": "", "layers": res.get("layers", [])}

    # ------------------------------------------------------------------
    # Real enqueue builders
    # ------------------------------------------------------------------
    @staticmethod
    def _as_int_height(value):
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
        if isinstance(value, str):
            m = re.search(r"\d+", value)
            if m:
                return int(m.group())
        return None

    def _video_enqueue_resolved(self, item: dict, opts: dict) -> dict | None:
        video_queue = getattr(self, "_video_queue", None)
        if video_queue is None:
            self.last_enqueue_error = "视频队列未接入"
            return None
        ctype = str(item.get("contentType") or "video")
        prep = self.prepare_enqueue(ctype, item, opts)
        if not prep["ok"]:
            self.last_enqueue_error = "；".join(prep["problems"]) or "下载方案无法满足"
            return None
        params = prep["params"]
        url = str(item.get("url") or item.get("sourceUrl") or "").strip()
        if not url:
            self.last_enqueue_error = "缺少下载地址"
            return None
        directory = str(params.get("saveDir") or opts.get("directory") or self.settings.get("default_base_dir") or "").strip()
        if not directory:
            self.last_enqueue_error = "未配置保存目录"
            return None
        audio_mode = str(params.get("audioMode") or "video")
        operation = "download_audio" if audio_mode == "mp3" else ("download_original_audio" if audio_mode == "original_audio" else "download")
        max_h = params.get("maxHeight")
        quality_mode = str(params.get("qualityMode") or "best")
        height = None
        height_limit = None
        if operation == "download":
            if quality_mode == "height_limit" and self._as_int_height(max_h):
                height_limit = self._as_int_height(max_h)
            elif quality_mode == "phone":
                height_limit = 720
            else:
                height = self._as_int_height(max_h) or self._as_int_height(item.get("quality"))
        video_codec = None
        codec = str(params.get("codec") or "auto")
        if codec != "auto" and operation == "download":
            video_codec = codec if codec in ("h264", "hevc", "av1") else None
            if video_codec is None:
                self.last_enqueue_error = f"不支持的视频编码：{codec}"
                return None
        attachments = None
        embed = False
        area_val = None
        if operation == "download" and isinstance(params.get("attachments"), list):
            att: dict = {}
            for a in params["attachments"]:
                if a == "cover":
                    att["download_cover"] = True
                elif a == "subtitle":
                    track = item.get("subtitleTrack") or opts.get("subtitleTrack") or opts.get("subtitle_track")
                    if not track:
                        try:
                            from .. import bili_batch
                            if bili_batch.supported(url):
                                track = {"bili_preference": "any"}
                        except Exception:
                            track = None
                    if track:
                        att["download_subtitle"] = track
                        embed = bool(opts.get("embed"))
                elif a == "danmaku":
                    area = item.get("danmakuArea") or opts.get("danmakuArea")
                    if area is not None:
                        att["download_danmaku"] = True
                        area_val = int(area)
            if att:
                attachments = att
        conflict = str(params.get("conflict") or "rename")
        if conflict not in ("rename", "skip"):
            self.last_enqueue_error = f"不支持的重名策略：{conflict}"
            return None
        target_dir = directory
        output_spec = None
        template = params.get("template") or ""
        if template:
            category = str(params.get("category") or "none")
            tgt = self._template_target(directory, template, self._template_fields(item, params), category, "mp4")
            if not tgt.get("ok"):
                self.last_enqueue_error = tgt.get("error") or "命名模板无效"
                return None
            target_dir = tgt["directory"]
            from .. import output_plan
            try:
                stem_clean = output_plan.stem(tgt["stem"], directory=target_dir)
            except Exception as exc:  # noqa: BLE001
                self.last_enqueue_error = f"输出文件名无效：{exc}"[:120]
                return None
            output_spec = {"stem": stem_clean, "conflict": "skip" if conflict == "skip" else "rename",
                           "required_bytes": None}
        elif conflict == "skip" and operation != "download":
            self.last_enqueue_error = "该音频模式不支持重名跳过策略（请为方案设置命名模板）"
            return None
        if not params.get("saveDir"):
            params["saveDir"] = target_dir
        try:
            Path(target_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.last_enqueue_error = f"无法创建保存目录：{exc}"[:120]
            return None
        policy = ("compatible" if (params.get("outputFormat") == "mp4" or quality_mode == "phone") else "quality")             if operation == "download" else None
        skip_existing = bool(params.get("skipDownloaded", True)) and operation == "download"
        try:
            task = video_queue.enqueue(
                url=url, name=str(item.get("title") or item.get("name") or "订阅下载"),
                directory=str(target_dir), height=height, height_limit=height_limit,
                operation=operation, video_codec=video_codec,
                attachments=attachments, embed=embed, area=area_val,
                output=output_spec, skip_existing=skip_existing,
                policy=policy, reuse_pending=True,
            )
        except Exception as exc:  # noqa: BLE001
            self.last_enqueue_error = f"视频队列入队异常：{redact_text(str(exc))[:100]}"
            return None
        if not task or not isinstance(task, dict) or not task.get("id"):
            err = getattr(video_queue, "error", "") or "视频队列拒绝入队"
            self.last_enqueue_error = redact_text(str(err))[:160]
            return None
        tid = str(task["id"])
        if isinstance(params.get("priority"), int) and params["priority"] > 0:
            try:
                video_queue.set_priority(tid, 1)
            except Exception:
                pass
        self.remember_task_lineage(tid, opts)
        task = dict(task)
        task["_smartParams"] = {"resolved": params, "notes": prep["notes"], "fallbacks": prep["fallbacks"],
                                 "layers": prep["layers"]}
        return task

    def _general_enqueue_resolved(self, item: dict, opts: dict) -> dict | None:
        manager = getattr(self, "_files_manager", None)
        if manager is None:
            self.last_enqueue_error = "通用下载管理器未接入"
            return None
        prep = self.prepare_enqueue("file", item, opts)
        if not prep["ok"]:
            self.last_enqueue_error = "；".join(prep["problems"]) or "下载方案无法满足"
            return None
        params = prep["params"]
        url = str(item.get("url") or "").strip()
        if not url:
            self.last_enqueue_error = "缺少下载地址"
            return None
        directory = str(params.get("saveDir") or opts.get("directory") or self.settings.get("default_base_dir") or "").strip()
        if not directory:
            self.last_enqueue_error = "未配置保存目录"
            return None
        target_dir = directory
        filename = str(item.get("filename") or "")
        template = params.get("template") or ""
        path_ext = Path(urlsplit(url).path).suffix.lstrip(".").lower()
        if template:
            ext_hint = path_ext or Path(filename).suffix.lstrip(".").lower() or "bin"
            tgt = self._template_target(directory, template, self._template_fields(item, params),
                                        str(params.get("category") or "none"), ext_hint)
            if not tgt.get("ok"):
                self.last_enqueue_error = tgt.get("error") or "命名模板无效"
                return None
            target_dir = tgt["directory"]
            filename = tgt["filename"] or filename
        try:
            Path(target_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.last_enqueue_error = f"无法创建保存目录：{exc}"[:120]
            return None
        pri = params.get("priority", 0)
        mapped_pri = 2 if isinstance(pri, int) and pri > 0 else (0 if isinstance(pri, int) and pri < 0 else 1)
        item_out = {"url": url, "save_dir": target_dir, "priority": mapped_pri,
                    "conflict_policy": params.get("conflict") or "rename"}
        if filename:
            item_out["filename"] = filename
        if params.get("concurrency") is not None:
            try:
                item_out["connections"] = max(1, min(8, int(params["concurrency"])))
            except (TypeError, ValueError):
                pass
        if isinstance(item.get("size"), int) and item["size"] >= 0:
            item_out["size"] = int(item["size"])
        expected_sha = item.get("expected_sha256") or item.get("sha256") or ""
        if expected_sha and params.get("verifyChecksum", True):
            item_out["expected_sha256"] = str(expected_sha)
        try:
            ids = manager.create_tasks([item_out], auto_start=True)
        except Exception as exc:  # noqa: BLE001
            self.last_enqueue_error = redact_text(str(exc))[:160] or "通用下载任务创建失败"
            return None
        if not ids:
            self.last_enqueue_error = "通用下载管理器未返回任务 ID"
            return None
        tid = str(ids[0])
        self.remember_task_lineage(tid, opts)
        return {"id": tid, "taskId": tid, "_smartParams": {"resolved": params, "notes": prep["notes"],
                                                           "fallbacks": prep["fallbacks"], "layers": prep["layers"]}}

    def _comic_enqueue_resolved(self, item: dict, opts: dict) -> dict | None:
        comic_bridge = getattr(self, "_comic_bridge", None)
        if comic_bridge is None:
            self.last_enqueue_error = "漫画下载器未接入"
            return None
        prep = self.prepare_enqueue("comic", item, opts)
        if not prep["ok"]:
            self.last_enqueue_error = "；".join(prep["problems"]) or "下载方案无法满足"
            return None
        params = prep["params"]
        out_opts = dict(opts or {})
        out_opts["preset"] = params
        out_opts["directory"] = str(params.get("saveDir") or opts.get("directory") or "")
        fn = getattr(comic_bridge, "enqueueSmartItem", None)
        if not callable(fn):
            fn = getattr(comic_bridge, "startSmartItem", None)
        if not callable(fn):
            self.last_enqueue_error = "漫画下载器不支持方案化条目入队"
            return None
        try:
            task = fn(item, out_opts)
        except Exception as exc:  # noqa: BLE001
            self.last_enqueue_error = f"漫画入队异常：{redact_text(str(exc))[:100]}"
            return None
        if isinstance(task, dict) and (task.get("id") or task.get("taskId")):
            tid = str(task.get("id") or task.get("taskId"))
            self.remember_task_lineage(tid, opts)
            return dict(task, id=tid, taskId=tid,
                        _smartParams={"resolved": params, "notes": prep["notes"],
                                      "fallbacks": prep["fallbacks"], "layers": prep["layers"]})
        self.last_enqueue_error = getattr(comic_bridge, "_last_enqueue_error", "") or "漫画下载器未接受任务"
        return None

    def _make_video_enqueue(self, video_queue):
        def _enqueue(item: dict, opts: dict):
            return self._video_enqueue_resolved(item, opts or {})
        return _enqueue

    def _make_general_enqueue(self, files_manager):
        def _enqueue(url: str, title: str, save_dir: str, opts: dict):
            item = {"url": url, "title": title or "", "contentType": "file"}
            o = dict(opts or {})
            if save_dir:
                o.setdefault("directory", save_dir)
            return self._general_enqueue_resolved(item, o)
        return _enqueue

    def _make_comic_enqueue(self, comic_bridge):
        def _enqueue(item: dict, opts: dict):
            return self._comic_enqueue_resolved(item, opts or {})
        return _enqueue

    # Unified public entry used by manual precheck/batch backfill and tests.
    def enqueue_item(self, content_type: str, item: dict, opts: dict | None = None) -> dict | None:
        opts = dict(opts or {})
        item = dict(item or {})
        self.last_enqueue_error = ""
        ct = str(content_type or item.get("contentType") or "video")
        if ct == "comic" or item.get("chapterId"):
            return self._comic_enqueue_resolved(item, opts)
        if ct == "file":
            if self._files_manager is None:
                self.last_enqueue_error = "通用下载管理器未接入"
                return None
            return self._general_enqueue_resolved(item, opts)
        if self.video_enqueue_fn is None:
            self.last_enqueue_error = "视频队列未接入"
            return None
        return self.video_enqueue_fn(item, opts)

    def enqueue_manual(self, content_type: str, item: dict, *, preset_id: str = "", directory: str = "",
                       user_choice: dict | None = None, task_override: dict | None = None,
                       default_directory: str = "") -> dict:
        """Manual download entry with explicit 5-level preset resolution."""
        opts = {"presetId": preset_id or "", "directory": directory or "",
                "defaultDirectory": default_directory or "",
                "userChoice": user_choice or {}, "taskOverride": task_override or {}}
        task = self.enqueue_item(content_type, item, opts)
        return {"ok": bool(task), "task": task, "error": self.last_enqueue_error}

    # ------------------------------------------------------------------
    # Incremental ingestion hooks (idempotent by task id / path)
    # ------------------------------------------------------------------
    def observe_video_task(self, task: dict) -> bool:
        if not isinstance(task, dict) or task.get("status") != "completed":
            return False
        with self.lock:
            rid, aid, st = ingest_video_task(task, self.store, ingester=self.ingester)
            if rid and aid:
                self.dedup.store.link_task(str(task.get("id") or ""), rid, "video")
                return True
            if rid and st == "attachment":
                return True
            return False

    def observe_general_task(self, task: dict) -> bool:
        with self.lock:
            rid, aid, st = ingest_general_task(task, self.store, ingester=self.ingester)
            if rid:
                self.store.link_task(str(task.get("taskId") or ""), rid, "general")
                return True
            return False

    def sync_from_sources(self, *, history_db: str | Path | None = None,
                          video_tasks: list[dict] | None = None,
                          general_tasks: list[dict] | None = None,
                          comic_records: list[dict] | None = None,
                          comic_history_path: str | Path | None = None) -> dict:
        stats = {}
        with self.lock:
            if history_db and Path(history_db).is_file():
                stats["history"] = import_history_store(history_db, self.store)
            if video_tasks is not None:
                n = sum(1 for t in video_tasks if self.observe_video_task(t))
                stats["videoNew"] = n
            if general_tasks is not None:
                stats["general"] = import_general_tasks(general_tasks, self.store)
            if comic_history_path and Path(comic_history_path).is_file():
                from ..comics.download import DownloadHistory
                dh = DownloadHistory(Path(comic_history_path))
                self.download_history = dh
                self.bookshelf.download_history = dh
                stats["comic"] = import_comic_records(dh.list_records(), self.store)
            elif comic_records is not None:
                stats["comic"] = import_comic_records(comic_records, self.store)
        return stats

    def bind_existing_sources(self, *, history_db=None, video_queue=None, files_manager=None,
                              comic_history_path=None, comic_bridge=None) -> None:
        """Attach host managers for live incremental completion tracking."""
        if history_db:
            self._history_db_path = str(history_db)
        if video_queue is not None:
            self._video_queue = video_queue
        if files_manager is not None:
            self._files_manager = files_manager
        if comic_bridge is not None:
            self._comic_bridge = comic_bridge
        if video_queue is not None or files_manager is not None or comic_bridge is not None:
            self.queue_lookup = self._all_queue_tasks
            self.automation.hooks["pause"] = self._hook_pause
            self.automation.hooks["priority"] = self._hook_priority
            self.automation.hooks["retry"] = self._hook_retry
        if video_queue is not None:
            self.video_enqueue_fn = self._make_video_enqueue(video_queue)
        if files_manager is not None:
            self.general_enqueue_fn = self._make_general_enqueue(files_manager)
        if comic_bridge is not None:
            self.comic_enqueue_fn = self._make_comic_enqueue(comic_bridge)
            self._import_comic_bridge_history(comic_bridge)

    def _import_comic_bridge_history(self, comic_bridge) -> None:
        try:
            dh = getattr(comic_bridge, "_history", None)
            if dh is not None:
                self.download_history = dh
                self.bookshelf.download_history = dh
                import_comic_records(dh.list_records(), self.store)
        except Exception:
            pass

    def pump(self) -> dict:
        """Periodic maintenance (call every 20-30s from UI timer or background):
        - reconcile queue claims with persistent queue
        - process due subscriptions (max 1 fetch queued per tick, external driver supplies results)
        - drain unobserved event_log rows into automation engine
        - process scheduled automation retries (only failed tasks, never overrides pause)
        """
        if self._closed:
            return {}
        stats = {}
        with self.lock:
            try:
                self.dedup.reconcile_claims(self.queue_lookup() or [])
            except Exception:
                pass
            # Drive automation from internal event_log (subscription.updated etc.)
            seq = self._seen_event_seq
            events = self.store.events_since(seq, limit=100)
            sub_cache: dict[str, object] = {}
            for e in events:
                self._seen_event_seq = max(self._seen_event_seq, int(e["seq"]))
                if e["type"] not in ("subscription.updated", "chapter_discovered"):
                    continue
                entity = str(e["entityId"] or "")
                if entity not in sub_cache:
                    try:
                        sub_cache[entity] = self.subscriptions.get_row(entity)
                    except Exception:
                        sub_cache[entity] = None
                row = sub_cache.get(entity)
                directory = str(row["directory"] or "") if row is not None else ""
                payload = e["payload"] if isinstance(e["payload"], dict) else {}
                if e["type"] == "subscription.updated":
                    ev = {
                        "subscriptionId": entity,
                        "title": payload.get("title") or (str(row["title"] or "") if row is not None else ""),
                        "sourceId": payload.get("sourceId") or (str(row["source_id"] or "") if row is not None else ""),
                        "contentType": "comic" if (row is not None and str(row["kind"]) == "comic") else "video",
                        "items": list(payload.get("items") or []),
                        "directory": directory, "saveDir": directory,
                    }
                    self._dispatch_host_payload("subscription_updated", ev, f"store-seq-{e['seq']}")
                else:
                    ev = dict(payload)
                    ev.update({
                        "subscriptionId": entity,
                        "contentType": "comic",
                        "downloadState": "not_downloaded",
                        "directory": directory, "saveDir": directory,
                    })
                    work_id = str(ev.get("workId") or ev.get("workKey") or "")
                    ev["workId"] = work_id
                    ev["workKey"] = str(ev.get("workKey") or work_id)
                    if work_id:
                        try:
                            wrow = self.store.conn.execute(
                                "SELECT favorite FROM works WHERE work_key=? OR work_id=? LIMIT 1",
                                (work_id, work_id)).fetchone()
                            ev["favorite"] = bool(wrow and wrow[0])
                        except Exception:
                            pass
                    self._dispatch_host_payload("chapter_discovered", ev, f"store-seq-{e['seq']}")
        stats["retries"] = self._process_due_retries()
        return stats

    def start_background_timer(self, interval_sec: float = 25.0) -> None:
        if self._started:
            return
        self._started = True
        self._timer_stop.clear()

        def _loop():
            while not self._timer_stop.wait(interval_sec):
                try:
                    self.pump()
                except Exception:
                    pass
        self._timer_thread = threading.Thread(target=_loop, name="smartlib-pump", daemon=True)
        self._timer_thread.start()

    _closed = False

    def close(self) -> None:
        self._closed = True
        self._timer_stop.set()
        if self._timer_thread and self._timer_thread.is_alive() and threading.current_thread() != self._timer_thread:
            self._timer_thread.join(timeout=1.0)
        self.store.close()
