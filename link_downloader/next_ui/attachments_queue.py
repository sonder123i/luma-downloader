"""Queue-row adapter for attachment bundles (F-02 / L-13 follow-up).

The adapter turns the persisted parent/child task association (``parent_id``
written by :meth:`VideoQueue.enqueue` for attachments) into a small,
side-effect-free row state for the queue UI, and exposes a single safe retry
entry for failed attachment children.

Design boundaries:

* It reuses :func:`attachment_parity.summarize_bundle` and
  :func:`attachment_parity.retry_failed_attachments`; no download, publish or
  queue policy is reimplemented.
* State is derived only from the queue's persisted tasks plus a small,
  privacy-free manifest (parent id -> child operations/embed/area) written by
  this module into the data directory.  It never depends on the mutable workbench
  selection, on file names or on filesystem scanning.
* Retry never touches completed/queued/running children, never revives an
  explicitly cancelled child, and is single-flight per parent so rapid repeated
  clicks cannot enqueue duplicates.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping

from PySide6.QtCore import Property, QObject, Signal, Slot

from . import attachment_parity as AP

MANIFEST_FILE = "attachment-bundles.json"
MANIFEST_VERSION = 1
_OP_ORDER = ("download_cover", "download_subtitle", "download_danmaku")
_AREA_CHOICES = tuple(AP.DANMAKU_AREAS)


def _task_table(tasks: Any) -> dict[str, dict[str, Any]]:
    if isinstance(tasks, Mapping):
        return {str(key): dict(value) for key, value in tasks.items() if isinstance(value, Mapping)}
    out: dict[str, dict[str, Any]] = {}
    if isinstance(tasks, (list, tuple)):
        for task in tasks:
            if isinstance(task, Mapping) and task.get("id"):
                out[str(task["id"])] = dict(task)
    return out


def _parent_id_from_key(task_key: str) -> str:
    text = str(task_key or "").strip()
    if text.startswith("video:"):
        text = text.split(":", 1)[1]
    return text if isinstance(text, str) else ""


def _parent_task_key(parent_id: str) -> str:
    return f"video:{parent_id}" if parent_id else ""


# ---------------------------------------------------------------------------
# Privacy-free manifest (operations only: no URLs, names or paths)
# ---------------------------------------------------------------------------
def manifest_rows_from_children(children: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Minimal expected-attachment rows derived from actual child tasks."""
    best: dict[str, dict[str, Any]] = {}
    for child in children:
        if not isinstance(child, Mapping):
            continue
        op = str(child.get("operation") or "")
        if op not in AP.ATTACHMENT_OPERATIONS:
            continue
        row: dict[str, Any] = {"operation": op}
        if op == "download_subtitle" and child.get("embed") is True:
            row["embed"] = True
        if op == "download_danmaku" and type(child.get("area")) is int and child.get("area") in _AREA_CHOICES:
            row["area"] = child["area"]
        best.setdefault(op, row)
    return [best[op] for op in _OP_ORDER if op in best]


def _valid_manifest_rows(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        op = item.get("operation")
        if op not in AP.ATTACHMENT_OPERATIONS or op in seen:
            continue
        row: dict[str, Any] = {"operation": op}
        if op == "download_subtitle" and item.get("embed") is True:
            row["embed"] = True
        if op == "download_danmaku" and type(item.get("area")) is int and item.get("area") in _AREA_CHOICES:
            row["area"] = item["area"]
        rows.append(row)
        seen.add(op)
    return sorted(rows, key=lambda r: _OP_ORDER.index(r["operation"]))


def manifest_plan(rows: Iterable[Mapping[str, Any]] | None) -> dict[str, Any] | None:
    """Turn manifest rows into the plan document ``summarize_bundle`` expects."""
    if not rows:
        return None
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        op = str(row.get("operation") or "")
        if op not in AP.ATTACHMENT_OPERATIONS:
            continue
        items.append({
            "kind": AP.OPERATION_KINDS.get(op, ""),
            "operation": op,
            "bundled": True,
            "standalone": False,
            "requested": True,
            "available": True,
            "reason": "",
            "embed": bool(row.get("embed")) if op == "download_subtitle" else False,
            "area": row.get("area") if op == "download_danmaku" else None,
        })
    if not items:
        return None
    return {"ok": True, "complete": True, "mode": "bundled", "outputMode": "video",
            "items": items, "issues": []}


def _label(item: Mapping[str, Any]) -> str:
    op = str(item.get("operation") or "")
    kind = str(item.get("kind") or AP.OPERATION_KINDS.get(op, ""))
    if op == "download_subtitle" and item.get("embed"):
        return "内嵌字幕"
    return str(AP.ATTACHMENT_LABELS.get(kind) or kind or op or "附件")


def _embed_parent_ok(parent: Mapping[str, Any] | None) -> bool:
    if not isinstance(parent, Mapping):
        return False
    if not parent.get("verified") or not parent.get("filePath") or not parent.get("fileStamp"):
        return False
    try:
        from .. import product_check
        return product_check.fingerprint(parent["filePath"]) == parent.get("fileStamp")
    except Exception:
        return False


def row_action_state(tasks: Any, parent_id: str, *,
                     manifest_rows: Iterable[Mapping[str, Any]] | None = None,
                     in_flight: bool = False) -> dict[str, Any]:
    """Queue-row descriptor for one parent task (pure function, no I/O)."""
    pid = str(parent_id or "")
    table = _task_table(tasks)
    parent = table.get(pid)
    base = {"parentId": pid, "parentTaskKey": _parent_task_key(pid),
            "hasAttachments": False, "display": False, "state": "none", "allSuccess": False,
            "videoCompleted": False, "failedCount": 0, "failedOperations": [],
            "failedLabels": [], "cancelledCount": 0, "pendingCount": 0,
            "missingCount": 0, "retryable": False, "showRetry": False,
            "inFlight": bool(in_flight), "retryLabel": "", "detail": "",
            "total": 0, "completedCount": 0}
    if parent is None:
        base["detail"] = ""
        return base
    children = [t for t in table.values() if str(t.get("parent_id") or "") == pid]
    rows = _valid_manifest_rows(manifest_rows) if manifest_rows else []
    plan = manifest_plan(rows) if rows else None
    summary = AP.summarize_bundle(table, pid, plan=plan)
    has_attachments = bool(children) or bool(summary.get("missing") or [])
    if not has_attachments:
        base["state"] = str(summary.get("state") or "none")
        base["videoCompleted"] = bool(summary.get("videoCompleted"))
        return base

    cancelled = [c for c in summary.get("cancelled") or [] if isinstance(c, Mapping)]
    failed = [f for f in summary.get("failed") or [] if isinstance(f, Mapping)]
    pending = [p for p in summary.get("pending") or [] if isinstance(p, Mapping)]
    missing = [m for m in summary.get("missing") or [] if isinstance(m, Mapping)]
    state = str(summary.get("state") or "partial")
    video_completed = bool(summary.get("videoCompleted"))
    child_rows = [c for c in summary.get("children") or [] if isinstance(c, Mapping)]
    total = len(child_rows) + len(missing)
    done = sum(1 for c in child_rows if c.get("status") == "completed")

    deferred: list[dict[str, Any]] = []
    retry_failed: list[dict[str, Any]] = []
    if failed:
        parent_ok = _embed_parent_ok(parent)
        for item in failed:
            if item.get("operation") == "download_subtitle" and item.get("embed") and not parent_ok:
                deferred.append(item)
            else:
                retry_failed.append(item)

    failed_labels = [_label(item) for item in failed]
    cancelled_labels = [_label(item) for item in cancelled]
    missing_labels = [_label(item) for item in missing]
    retryable = False
    retry_label = ""
    detail = ""
    if state == "complete":
        detail = "附件已全部完成。"
    elif cancelled:
        names = "、".join(cancelled_labels) or "附件"
        detail = f"附件「{names}」已取消，不会自动重试；如需下载请重新入队。"
    elif missing:
        names = "、".join(missing_labels) or "部分附件"
        detail = f"缺少{names}附件任务记录，无法仅重试，请重新入队。"
    elif not video_completed:
        if state in {"pending", "running"}:
            detail = "主视频尚未完成；完成后可在此重试失败的附件。"
        else:
            detail = "主视频未完成，请先重试主视频后再重试附件。"
    elif retry_failed:
        retryable = True
        retry_label = "正在重试…" if in_flight else "重试失败附件"
        names = "、".join(_label(item) for item in retry_failed)
        detail = (f"附件 {done}/{total} 已完成，{len(failed)} 项失败（{names}）。"
                  "仅重试失败附件，不会重新下载视频和其他附件。")
    elif deferred:
        detail = "内嵌字幕重试需主视频已完成校验且文件未变动，请先确认原视频。"
    elif pending:
        detail = "附件任务仍在队列中，完成后会自动更新。"
    else:
        detail = str(summary.get("error") or "当前没有可重试的失败附件。")

    display = bool(failed or cancelled or missing or deferred)
    base.update({
        "hasAttachments": True,
        "display": bool(display),
        "state": state,
        "allSuccess": bool(summary.get("allSuccess")),
        "videoCompleted": video_completed,
        "failedCount": len(failed),
        "failedOperations": [str(item.get("operation") or "") for item in failed],
        "failedLabels": failed_labels,
        "cancelledCount": len(cancelled),
        "pendingCount": len(pending),
        "missingCount": len(missing),
        "retryable": bool(retryable),
        "showRetry": bool(retryable),
        "inFlight": bool(in_flight),
        "retryLabel": retry_label,
        "detail": detail,
        "total": total,
        "completedCount": done,
        "deferred": [str(item.get("operation") or "") for item in deferred],
        "error": str(summary.get("error") or ""),
    })
    return base


def bundle_states(tasks: Any, manifests: Mapping[str, Any] | None = None, *,
                  in_flight: Iterable[str] = ()) -> dict[str, dict[str, Any]]:
    """Row states keyed by ``video:<parent id>`` for every parent with attachments."""
    table = _task_table(tasks)
    manifests = manifests if isinstance(manifests, Mapping) else {}
    busy = {str(x) for x in in_flight}
    parents: set[str] = set()
    for task in table.values():
        pid = str(task.get("parent_id") or "")
        if pid:
            parents.add(pid)
        else:
            pid2 = str(task.get("id") or "")
            if isinstance(manifests.get(pid2), list) and manifests.get(pid2):
                parents.add(pid2)
    out: dict[str, dict[str, Any]] = {}
    for pid in sorted(parents):
        if pid not in table:
            continue
        state = row_action_state(table, pid, manifest_rows=manifests.get(pid),
                                 in_flight=pid in busy)
        if state.get("hasAttachments"):
            out[str(state["parentTaskKey"])] = state
    return out


class AttachmentQueueBridge(QObject):
    """QML-facing bridge: per-row attachment state + single-flight safe retry."""

    changed = Signal()
    revisionChanged = Signal()
    retried = Signal(str, "QVariantList")

    def __init__(self, queue: Any, directory: str | Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._queue = queue
        self._directory = Path(directory)
        self._manifest_path = self._directory / MANIFEST_FILE
        self._manifests: dict[str, list[dict[str, Any]]] = {}
        self._inflight: set[str] = set()
        self._revision = 0
        self._cached_states: dict[str, dict[str, Any]] | None = None
        self._closed = False
        self._connections: list[tuple[Any, Any]] = []
        self._load_manifests()
        self._observe(initial=True)
        self._connect()

    def _emit_changed(self) -> None:
        self._revision += 1
        self._cached_states = None
        self.revisionChanged.emit()
        self.changed.emit()

    @Property(int, notify=revisionChanged)
    def revision(self) -> int:
        return self._revision

    # -- signal wiring -------------------------------------------------------
    def _connect(self) -> None:
        queue = self._queue
        for name, handler in (("changed", self._on_queue_changed),
                              ("removed", self._on_queue_removed),
                              ("idle", self._on_queue_idle)):
            signal = getattr(queue, name, None)
            if signal is None:
                continue
            try:
                signal.connect(handler)
                self._connections.append((signal, handler))
            except Exception:
                pass

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        for signal, handler in list(self._connections):
            try:
                signal.disconnect(handler)
            except Exception:
                pass
        self._connections.clear()

    # -- manifest persistence (operations only) -------------------------------
    def _load_manifests(self) -> None:
        try:
            raw = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return
        if not isinstance(raw, dict) or raw.get("version") != MANIFEST_VERSION:
            return
        bundles = raw.get("bundles")
        if not isinstance(bundles, dict):
            return
        for pid, rows in bundles.items():
            if not isinstance(pid, str) or not pid or len(pid) > 80:
                continue
            clean = _valid_manifest_rows(rows)
            if clean:
                self._manifests[pid] = clean

    def _save_manifests(self) -> None:
        if not self._manifests:
            try:
                if self._manifest_path.exists():
                    self._manifest_path.unlink()
            except OSError:
                pass
            return
        payload = json.dumps({"version": MANIFEST_VERSION, "bundles": self._manifests},
                             ensure_ascii=False, sort_keys=True)
        temp_name = ""
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            handle, temp_name = tempfile.mkstemp(prefix=".attachment-bundles-",
                                                 suffix=".tmp", dir=str(self._directory))
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, self._manifest_path)
            temp_name = ""
        except OSError:
            pass
        finally:
            if temp_name:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass

    def _observe(self, *, initial: bool = False) -> None:
        table = _task_table(getattr(self._queue, "tasks", {}))
        changed = False
        parents_with_children: dict[str, list[dict[str, Any]]] = {}
        for task in table.values():
            pid = str(task.get("parent_id") or "")
            if pid and pid in table:
                parents_with_children.setdefault(pid, []).append(task)
        for pid, children in parents_with_children.items():
            if pid not in self._manifests:
                rows = manifest_rows_from_children(children)
                if rows:
                    self._manifests[pid] = rows
                    changed = True
        # Drop manifests for parents that no longer exist in the queue.  On the
        # initial load, keep an entry only when its parent task was restored.
        for pid in list(self._manifests):
            if pid not in table:
                self._manifests.pop(pid, None)
                changed = True
        if changed:
            self._save_manifests()

    # -- queue signals --------------------------------------------------------
    def _on_queue_changed(self, _task: Any = None) -> None:
        if self._closed:
            return
        self._observe()
        self._emit_changed()

    def _on_queue_removed(self, _task_id: Any = None) -> None:
        if self._closed:
            return
        self._observe()
        self._emit_changed()

    def _on_queue_idle(self) -> None:
        if self._closed:
            return
        self._observe()
        self._emit_changed()

    # -- QML API --------------------------------------------------------------
    @Property("QVariantMap", notify=revisionChanged)
    def states(self) -> dict[str, Any]:
        if self._cached_states is None:
            self._cached_states = bundle_states(getattr(self._queue, "tasks", {}),
                                                self._manifests, in_flight=self._inflight)
        return copy.deepcopy(self._cached_states)

    @Slot(str, result="QVariantMap")
    def actionsFor(self, taskKey: str) -> dict[str, Any]:
        pid = _parent_id_from_key(taskKey)
        if not pid:
            return row_action_state({}, "", in_flight=False)
        return row_action_state(getattr(self._queue, "tasks", {}), pid,
                                manifest_rows=self._manifests.get(pid),
                                in_flight=pid in self._inflight)

    @Slot(str, result="QVariantMap")
    def retryTask(self, taskKey: str) -> dict[str, Any]:
        """Retry only failed attachment children of one parent (single-flight)."""
        pid = _parent_id_from_key(taskKey)
        if not pid:
            return {"accepted": False, "parentId": "", "retried": [], "reason": "任务关联无效。"}
        if self._closed or self._queue is None:
            return {"accepted": False, "parentId": pid, "retried": [],
                    "reason": "队列已关闭，无法重试附件。"}
        if pid in self._inflight:
            return {"accepted": False, "parentId": pid, "retried": [],
                    "reason": "正在重试失败附件，请稍候。"}
        state = self.actionsFor(taskKey)
        if not state.get("hasAttachments"):
            return {"accepted": False, "parentId": pid, "retried": [],
                    "reason": "当前任务没有附件子任务。"}
        if not state.get("retryable"):
            return {"accepted": False, "parentId": pid, "retried": [],
                    "reason": str(state.get("detail") or "当前没有可重试的失败附件。")}
        plan = manifest_plan(self._manifests.get(pid))
        self._inflight.add(pid)
        self._emit_changed()
        try:
            result = AP.retry_failed_attachments(self._queue, pid, plan=plan)
            retried = [str(x) for x in (result.get("retried") or [])]
            if retried:
                self.retried.emit(_parent_task_key(pid), retried)
            self._observe()
            return {
                "accepted": bool(retried),
                "parentId": pid,
                "retried": retried,
                "retriedOps": result.get("retriedOps") or [],
                "skipped": result.get("skipped") or [],
                "deferred": result.get("deferred") or [],
                "reason": str(result.get("reason") or result.get("error") or ""),
            }
        finally:
            self._inflight.discard(pid)
            self._emit_changed()


__all__ = [
    "MANIFEST_FILE", "MANIFEST_VERSION", "AttachmentQueueBridge",
    "manifest_rows_from_children", "manifest_plan", "row_action_state",
    "bundle_states",
]
