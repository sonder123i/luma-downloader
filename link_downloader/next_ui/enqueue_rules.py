"""UI-independent enqueue, selection, output-plan, and background-task rules (Phase 5 D01).

Extracted from ``RealStageController`` so core business decisions can be tested
and maintained without constructing a Qt QML controller, while preserving the
controller's exact public and internal method surface.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable

from .. import bilibili, clip_download, domestic_share
from . import batch_parity, media_parity

VIDEO_ACTIVE_STATUSES = frozenset({"running", "queued", "merging", "cancelling"})
PAN_ACTIVE_STATUSES = frozenset({"running", "queued", "cancelling"})
TRUSTED_PRIVATE_SOURCES = frozenset({
    "baidu", "quark", "pan123", "mega", "telegram", "pikpak", "torrent",
})


def resolve_execution_url(
    raw: str,
    entry: dict[str, Any] | None,
    *,
    is_private_url: Callable[[str], bool],
) -> tuple[str, bool]:
    """Return the enqueue URL and whether its private part is authorized."""
    entry = entry or {}
    info = domestic_share.identity(raw) if isinstance(raw, str) and raw else {}
    canonical = info.get("canonicalUrl", "") if isinstance(info, dict) else ""
    trusted = bool(
        canonical or entry.get("canonicalId") or entry.get("channelVideo")
        or entry.get("source") in TRUSTED_PRIVATE_SOURCES
    )
    if is_private_url(raw):
        return raw, trusted
    return canonical or raw, False


def validate_selected_download_items(
    subs: list[dict[str, Any]],
    sub_urls: dict[str, str],
) -> tuple[list[dict[str, Any]], str]:
    """Validate visible checked sub-items before narrowing to resolvable URLs."""
    checked = [s for s in subs if s.get("checked") and s.get("selectable", True)]
    counts = Counter(s.get("itemKey") for s in subs)
    mismatch = "分集信息与下载链接不一致，请重新解析后再试。"
    for item in checked:
        key = item.get("itemKey")
        if not isinstance(key, str) or not key or counts[key] != 1:
            return [], mismatch
        url = sub_urls.get(key)
        if not isinstance(url, str) or not url.strip():
            return [], "部分已选项目缺少下载链接，请重新解析或取消勾选后再试。"
        if key.startswith(("parts:", "season:", "expanded:")):
            try:
                ref = bilibili.video_ref(url)
            except bilibili.PartError:
                return [], mismatch
            part = item.get("part")
            if (not ref or ref.vid != item.get("workId") or (ref.page or 1) != part
                    or (key.startswith(("parts:", "expanded:")) and key.rsplit(":", 1)[1] != str(part))):
                return [], mismatch
    return checked, ""


def compute_output_args(
    entry: dict[str, Any],
    operation: str,
    *,
    params: dict[str, Any],
    selected_entry_key: str,
    private_urls: dict[str, str],
    private_sub_urls: dict[str, dict[str, str]],
    item: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute validated extra output arguments for an enqueue operation."""
    entry_key = str(entry.get("entryKey") or "")
    raw_url = private_urls.get(entry_key, "")
    focus_url = raw_url
    if item and item.get("itemKey") and not item.get("current"):
        sub_url = (private_sub_urls.get(entry_key) or {}).get(str(item["itemKey"]))
        if sub_url:
            focus_url = sub_url
    if operation == "download_danmaku":
        try:
            ref = bilibili.video_ref(focus_url)
        except bilibili.PartError:
            ref = None
        if ref is None:
            raise ValueError("弹幕 ASS 仅支持 B 站视频。")
        return {"area": media_parity.danmaku_area(params.get("danmakuArea"))}
    if operation in {"download_clip", "download_subtitle"}:
        item_key = str((item or {}).get("itemKey") or "")
        focus_key = str(entry.get("focusItemKey") or "")
        single_focus = (item is None or bool(item.get("current")) or (
            focus_key == item_key and entry.get("selectedCount") == 1
            and entry.get("mode") in {"parts", "collection"} and bool(item.get("checked"))))
        if entry_key != selected_entry_key or not single_focus:
            raise ValueError("片段和字幕需在对应视频中单独选择。")
        if operation == "download_clip":
            duration = entry.get("durationMs", -1)
            if entry.get("isLive") or not isinstance(duration, int) or duration <= 0:
                raise ValueError("请先读取点播视频时长。")
            return {"clip_range": clip_download.parse_range(
                params["clipStart"], params["clipEnd"], duration)}
        track = (entry.get("availableTracks") or {}).get(params["subtitleTrack"])
        if not track:
            raise ValueError("请先选择当前视频的可用字幕。")
        return {"subtitle_track": track}
    template = params["namingTemplate"]
    item = item or {}
    extra: dict[str, Any] = {}
    if operation == "download" and template:
        fields = {
            "title": item.get("title") or entry["title"],
            "author": entry.get("author") or None,
            "collection": entry.get("episodeTitle") or entry.get("outputCollection") or
                          (entry["title"] if item else None),
            "index": item.get("number") or entry.get("outputIndex"),
        }
        extra["output_stem"] = batch_parity.naming_preview(
            template, fields["title"] or "", fields["author"] or "",
            fields["collection"] or "", fields["index"],
            params["saveDirectory"])
    if (operation == "download" and not item and not params.get("videoCodec")
            and not params.get("policy") and not template):
        qh = params.get("qualityHeight", -1)
        if isinstance(qh, int) and qh > 0:
            q = next((q for q in entry.get("qualities") or ()
                      if isinstance(q, dict) and q.get("value") == qh), {})
            if type(q.get("sizeBytes")) is int and q["sizeBytes"] > 0:
                extra["expected_size"] = q["sizeBytes"]
    return extra


def aggregate_background_task_count(
    *,
    video_live: Any,
    video_queue: Any,
    pan_raw: Any,
    files_bridge: Any = None,
    comic_bridge: Any = None,
    toolbox: Any = None,
    smart_bridge: Any = None,
) -> int:
    """Aggregate active/queued background tasks across all queues (fail-closed -> -1)."""
    total = 0
    try:
        video_ids: set[str] = set()
        if isinstance(video_live, dict):
            for tid, task in video_live.items():
                if isinstance(task, dict) and task.get("status") in VIDEO_ACTIVE_STATUSES:
                    video_ids.add(str(tid))
        if video_queue is not None and not getattr(video_queue, "closing", False):
            tasks = getattr(video_queue, "tasks", None)
            if isinstance(tasks, dict):
                for tid, task in list(tasks.items()):
                    if isinstance(task, dict) and task.get("status") in VIDEO_ACTIVE_STATUSES:
                        video_ids.add(str(tid))
            active = getattr(video_queue, "active", None)
            if isinstance(active, dict):
                for tid in list(active.keys()):
                    video_ids.add(str(tid))
        total += len(video_ids)
    except Exception:
        return -1

    try:
        if isinstance(pan_raw, dict):
            total += sum(
                1 for task in pan_raw.values()
                if isinstance(task, dict) and task.get("status") in PAN_ACTIVE_STATUSES
            )
    except Exception:
        return -1

    if files_bridge is not None:
        try:
            if hasattr(files_bridge, "active_task_count"):
                n = int(files_bridge.active_task_count())
            else:
                n = int(getattr(files_bridge, "activeCount", 0) or 0) + int(getattr(files_bridge, "queuedCount", 0) or 0)
            if n < 0:
                return -1
            total += n
        except Exception:
            return -1

    if comic_bridge is not None:
        try:
            n = int(comic_bridge.active_task_count())
            if n < 0:
                return -1
            total += n
        except Exception:
            return -1

    try:
        if toolbox is not None and getattr(toolbox, "_job", None) is not None:
            total += 1
    except Exception:
        return -1

    if smart_bridge is not None:
        try:
            if bool(getattr(smart_bridge, "_organize_busy", False)) or bool(getattr(smart_bridge, "_worker_busy", False)):
                total += 1
        except Exception:
            return -1

    return total


def auth_generation_changed(expected_gen: int, current_gen: int) -> bool:
    """Return True when the controller's auth generation moved past a captured snapshot."""
    return int(current_gen) != int(expected_gen)


def pan_login_state_changed(
    previous: dict[str, Any] | None,
    *,
    logged_in: bool,
    expired: bool,
) -> bool:
    """Detect meaningful login/expiry transitions while ignoring initial snapshot seeding."""
    if not isinstance(previous, dict):
        return False
    prev_active = bool(previous.get("loggedIn")) and not bool(previous.get("expired"))
    prev_expired = bool(previous.get("expired"))
    next_active = bool(logged_in) and not bool(expired)
    next_expired = bool(expired)
    return (prev_active, prev_expired) != (next_active, next_expired)
