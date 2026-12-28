"""Batch selection, naming, gallery backfill, details and output-preview helpers.

Pure functions (no Qt, no IO except read-only disk helpers reused from the
classic modules).  Written independently for Luma B4 after comparing upstream
v2.9.2 (commit 3347acc5, GPL-3.0): upstream's ``EpisodeDialog`` and
``GalleryPicker`` inspired the interaction model (title search across groups,
select-all / invert on the visible set, hide/disable non-selectable rows), but
no upstream code is copied because its license differs from this repository.
Upstream has no ``1-3,5,8`` sequence-range input and no batch-naming template;
those follow our classic ``ui/episode_picker_model.py`` and
``output_plan.batch_output`` semantics.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from .. import gallery_batch, output_plan, product_check, video_details

HEIGHT_LIMITS = (0, 2160, 1440, 1080, 720, 480, 360)
HEIGHT_LIMIT_LABELS = {-1: "各自最佳", 0: "不限", 2160: "不高于 2160P", 1440: "不高于 1440P",
                       1080: "不高于 1080P", 720: "不高于 720P", 480: "不高于 480P", 360: "不高于 360P"}
BATCH_QUALITY_OPTIONS = (
    {"value": 0, "label": "各自最佳"},
    {"value": 2160, "label": "≤2160P"},
    {"value": 1440, "label": "≤1440P"},
    {"value": 1080, "label": "≤1080P"},
    {"value": 720, "label": "≤720P"},
    {"value": 480, "label": "≤480P"},
    {"value": 360, "label": "≤360P"},
)
NAMING_TEMPLATES = (
    {"value": "", "label": "原始命名"},
    {"value": "{index} - {title}", "label": "{index} - {title}"},
    {"value": "{collection} - {index} - {title}", "label": "{collection} - {index} - {title}"},
    {"value": "{author} - {title}", "label": "{author} - {title}"},
)
GALLERY_CHOICES = (
    {"value": "checked", "label": "仅已勾选项"},
    {"value": "all", "label": "全部媒体"},
    {"value": "image", "label": "仅图片"},
    {"value": "live", "label": "仅实况视频"},
    {"value": "audio", "label": "仅背景音乐"},
)
LIVE_PRESETS = (60, 300, 900, 1800, 3600, 7200, 10800, 21600)
LIVE_LABELS = {60: "1 分钟", 300: "5 分钟", 900: "15 分钟", 1800: "30 分钟", 3600: "60 分钟",
               7200: "120 分钟", 10800: "180 分钟", 21600: "360 分钟"}
AGGREGATE_PRESETS = ("{index} - {title}", "{collection} - {index} - {title}", "{author} - {title}")

_RANGE_TOKEN = re.compile(r"^(\d+)(?:\s*[-–—]\s*(\d+))?$")
_SKIP_COLLECTIONS = {"collection", "space", "favorites", "playlist", "douyin_series"}


def parse_number_ranges(text: Any, limit: int, *, available: Iterable[int] | None = None) -> tuple[int, ...]:
    """Validate ``1-3,5,8`` against ``limit``; any bad token rejects all."""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("请输入序号范围，例如 1-3,5,8")
    if limit < 1:
        raise ValueError("当前没有可选择的条目")
    intervals = []
    for part in raw.replace("，", ",").split(","):
        token = part.strip()
        if not token:
            raise ValueError("范围中有空项，请检查逗号")
        match = _RANGE_TOKEN.match(token)
        if match is None:
            raise ValueError(f"无法识别“{token}”，请使用 1-3,5,8 这样的格式")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) is not None else start
        if start < 1 or end < 1:
            raise ValueError(f"序号从 1 开始，“{token}”无效")
        if start > end:
            raise ValueError(f"范围倒序：“{token}”")
        if end > limit:
            raise ValueError(f"序号超出范围：“{token}”（当前最大 {limit}）")
        intervals.append((start, end))
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    if available is None:
        return tuple(n for start, end in merged for n in range(start, end + 1))
    # Sparse episode numbers can span far more values than the visible rows.
    result = []
    index = 0
    for number in sorted(set(available)):
        while index < len(merged) and merged[index][1] < number:
            index += 1
        if index == len(merged):
            break
        if merged[index][0] <= number:
            result.append(number)
    return tuple(result)


def filter_episodes(items: Iterable[Any], query: str = "", hide_selected: bool = False) -> list[dict[str, Any]]:
    """Local-only filter: casefolded title substring; checked rows stay checked."""
    needle = " ".join(str(query or "").split()).casefold()
    out = []
    for item in items or ():
        if not isinstance(item, dict):
            continue
        if needle and needle not in str(item.get("title") or "").casefold():
            continue
        if hide_selected and item.get("checked") and item.get("selectable", True) is not False:
            continue
        out.append(item)
    return out


def stats(items: Iterable[Any], shown: Iterable[Any]) -> dict[str, int]:
    rows = [s for s in (items or ()) if isinstance(s, dict)]
    visible = {str(s.get("itemKey") or "") for s in (shown or ()) if isinstance(s, dict)}
    selectable = [s for s in rows if s.get("selectable", True) is not False]
    checked = [s for s in selectable if s.get("checked")]
    return {
        "total": len(rows),
        "selectable": len(selectable),
        "selected": len(checked),
        "filtered": len(visible),
        "hiddenSelected": sum(1 for s in checked if str(s.get("itemKey") or "") not in visible),
    }


def selection_numbers(items: Iterable[Any]) -> str:
    """Compact ``1-3,5,8`` preview of the checked rows in original order."""
    numbers = sorted(int(s.get("number") or 0) for s in (items or ())
                     if isinstance(s, dict) and s.get("checked") and s.get("selectable", True) is not False)
    parts: list[str] = []
    start = prev = None
    for n in numbers:
        if start is None:
            start = prev = n
            continue
        if n == prev + 1:
            prev = n
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        start = prev = n
    if start is not None:
        parts.append(str(start) if start == prev else f"{start}-{prev}")
    return ",".join(parts)


def batch_skip_reason(entry: dict[str, Any], heights: Iterable[Any] | None = None,
                      limit: int = 0) -> str:
    """Why the classic "batch add" would skip this entry (empty = eligible)."""
    src = str(entry.get("source") or "")
    if src in {"baidu", "quark", "pan123", "mega", "telegram", "pikpak", "torrent"} or entry.get("mode") == "share":
        return "网盘分享"
    if entry.get("status") != "ready":
        return "未解析成功"
    if entry.get("isLive"):
        return "直播须单独选择时长"
    mode = str(entry.get("mode") or "")
    if mode in _SKIP_COLLECTIONS:
        return "合集类"
    if entry.get("channelVideo"):
        return "需单独勾选的媒体"
    if mode == "parts" or entry.get("subItemCount", len(entry.get("subItems") or [])) > 1:
        return "多 P 视频"
    if mode not in {"single", "gallery", "web"}:
        return "需单独勾选的媒体"
    lim = height_value(limit)
    if lim > 0 and entry.get("mode", "single") == "single":
        vals = [h for h in (heights or ()) if type(h) is int and 0 < h]
        if vals and not any(h <= lim for h in vals):
            return f"无 {lim}p 以内画质"
    return ""


def height_value(value: Any) -> int:
    """Normalise QML integral floats; invalid values become 0 (no limit)."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if value in HEIGHT_LIMITS else 0


def batch_plan(entries: Iterable[Any], heights_by_entry: dict[str, Iterable[Any]] | None = None,
               limit: int = 0, blocked: set[str] | None = None) -> dict[str, Any]:
    """Decide eligible entries and the grouped reasons for the rest."""
    heights_by_entry = heights_by_entry or {}
    blocked = blocked or set()
    eligible: list[str] = []
    skipped: dict[str, list[str]] = {}
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("entryKey") or "")
        reason = ""
        if key in blocked:
            reason = "正在添加或缺文件"
        elif entry.get("mode") == "gallery":
            reason = "需单独勾选的媒体"
        elif not entry.get("canEnqueue", True):
            reason = "未就绪或不可入队"
        else:
            reason = batch_skip_reason(entry, heights_by_entry.get(key), limit)
        if reason:
            skipped.setdefault(reason, []).append(key)
        else:
            eligible.append(key)
    return {"eligible": eligible, "skipped": skipped}


def format_batch_summary(queued: int, skipped: dict[str, list[str]]) -> str:
    if queued:
        text = f"已加入 {queued} 条到下载队列。"
        if skipped:
            text += "未处理：" + "、".join(sorted(skipped)) + "，请单独勾选后加入。"
        return text
    reason = "、".join(sorted(skipped)) or "请先解析并选择具体分 P"
    return f"没有可批量加入的条目：{reason}。"


def naming_preview(template: str, title: str = "", author: str = "", collection: str = "",
                   index: Any = None, directory: str = ".") -> str:
    """Rendered stem from the shared output_plan rules (raises ValueError)."""
    if not template:
        return str(title or "未命名")
    fields = {"title": title or "", "author": author or None,
              "collection": collection or None, "index": index}
    used = template
    if not fields["collection"] and "{collection}" in used:
        used = "{title}"
    if not fields["index"] and "{index}" in used:
        used = used.replace("{index} - ", "")
    if not fields["author"] and "{author}" in used:
        used = "{title}"
    return output_plan.render_stem(used, fields, directory)


def output_preview(directory: str, stem: str, operation: str = "download", conflict: str = "rename",
                   required_bytes: int | None = None) -> dict[str, Any]:
    """Preview the first output name and space need without creating a file."""
    spec = {"stem": stem, "conflict": conflict, "required_bytes": required_bytes}
    output_plan.validate_output(spec, operation)
    ext = output_plan.EXTENSIONS[operation][0]
    path = output_plan.plan_path(directory, stem, ext, conflict)
    import shutil
    free = shutil.disk_usage(directory).free if Path(directory).is_dir() else 0
    return {"name": path.name if path is not None else stem + ext + "（跳过）",
            "path": str(path) if path is not None else "", "required": required_bytes or 0,
            "unknown": required_bytes is None, "free": free,
            "short": bool(required_bytes and required_bytes > free)}


def primary_heights(entry: dict[str, Any]) -> list[int]:
    """Known video heights of one entry (qualities list, largest first)."""
    vals: list[int] = []
    for q in entry.get("qualities") or ():
        if isinstance(q, dict):
            value = q.get("value")
            if type(value) is int and value > 0 and value not in vals:
                vals.append(value)
    return sorted(vals, reverse=True)


def gallery_plan(entries: Iterable[dict[str, Any]], tasks: Iterable[dict[str, Any]], directory: str,
                 choice: str = "all", *, limit: int = 100) -> dict[str, Any]:
    """Gallery backfill decision mirroring classic ``gallery_batch.plan``.

    ``entries`` rows carry ``entryKey``, ``title``, ``historyId`` and ``subs``
    (next-ui subItems with ``itemKey``/``number``/``title``/``mediaKind``/
    ``checked``/``selectable``) plus a private ``urls`` mapping (itemKey→media
    URL) that never leaves memory.  Statuses follow gallery_batch.classify:
    active queue states, completed task with matching ``fileStamp`` fingerprint
    in the same directory (saved), anything else is missing and re-queued.
    """
    from collections import defaultdict
    records: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for task in tasks or ():
        if not isinstance(task, dict):
            continue
        op = task.get("operation")
        if op and str(op).startswith("download_") and str(op).endswith("_media") and task.get("saveDir"):
            try:
                same = Path(task["saveDir"]).resolve() == Path(directory).resolve()
            except OSError:
                same = False
            if same:
                records[(str(op), str(task.get("url") or ""))].append(task)
    counts = {"missing": 0, "saved": 0, "active": 0, "duplicate": 0, "invalid": 0}
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        urls = entry.get("urls") or {}
        for sub in entry.get("subs") or ():
            if not isinstance(sub, dict):
                continue
            kind = str(sub.get("mediaKind") or sub.get("media_kind") or "image")
            if choice == "checked":
                if not sub.get("checked") or sub.get("selectable", True) is False:
                    continue
            elif choice != "all" and kind != choice:
                continue
            item_key = str(sub.get("itemKey") or "")
            parts = item_key.split(":")
            site = parts[1] if len(parts) >= 3 and parts[0] == "gallery" else ""
            url = str(urls.get(item_key) or "")
            if not url or not site:
                counts["invalid"] += 1
                continue
            op = f"download_{site}_media"
            key = (op, url)
            if key in seen:
                counts["duplicate"] += 1
                continue
            seen.add(key)
            recs = records.get(key, ())
            state = ""
            for task in recs:
                if task.get("status") in {"queued", "running", "paused", "cancelling"}:
                    state = "active"
                    break
            if not state:
                for task in recs:
                    path, stamp = task.get("filePath"), task.get("fileStamp")
                    if (task.get("status") == "completed" and isinstance(path, str) and stamp
                            and Path(path).parent == Path(directory)
                            and product_check.fingerprint(path) == stamp):
                        state = "saved"
                        break
            if not state:
                state = "missing"
            counts[state] += 1
            if state == "missing" and len(items) < limit:
                items.append({"entryKey": str(entry.get("entryKey") or ""),
                              "historyId": str(entry.get("historyId") or ""),
                              "itemKey": item_key, "number": sub.get("number"),
                              "title": str(sub.get("title") or ""), "kind": kind,
                              "operation": op, "url": url})
    total_missing_before = counts["missing"]
    return {"items": items, "counts": counts, "remaining": total_missing_before - len(items),
            "limit": limit}


def details_text(fields: dict[str, Any]) -> str:
    """Plain-text details for copy/save; unknown values are omitted, never zero."""
    clean = video_details.sanitize(fields)
    rows: list[tuple[str, str]] = []
    title = video_details.plain_text(fields.get("title"), 200)
    if title:
        rows.append(("标题", title))
    for key, label in (("author", "作者"), ("published", "发布日期")):
        value = video_details.plain_text(fields.get(key), 100)
        if value:
            rows.append((label, value))
    views = clean.get("view_count")
    if views is not None:
        rows.append(("播放量", f"{views:,} 次播放"))
    live = {"live": "直播中", "replay": "回放"}.get(clean.get("live") or "")
    if live:
        rows.append(("状态", live))
    ep, total = clean.get("episode_number"), clean.get("episode_count")
    if ep and total:
        rows.append(("分集", f"第 {ep} 集 / 共 {total} 集"))
    elif ep:
        rows.append(("分集", f"第 {ep} 集"))
    elif total:
        rows.append(("分集", f"共 {total} 集"))
    desc = clean.get("description")
    if desc:
        rows.append(("简介", desc))
    return "\n".join(f"{label}　{value}" for label, value in rows)


def batch_preview_names(entries: Iterable[dict[str, Any]], template: str, directory: str,
                        limit: int = 3) -> dict[str, Any]:
    """Preview stems for the first eligible batch entries (no 0 or fake sizes)."""
    names: list[str] = []
    errors: list[str] = []
    count = 0
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "")
        author = str(entry.get("author") or "")
        coll = str(entry.get("episodeTitle") or entry.get("outputCollection") or "")
        index = entry.get("outputIndex")
        if entry.get("episodeGroups") or entry.get("mode") in {"parts", "collection"}:
            first = next((s for s in entry.get("subItems") or () if s.get("checked")), None)
            if first:
                title = str(first.get("title") or title)
                index = first.get("number") if first.get("number") is not None else index
                coll = coll or str(entry.get("title") or "")
        count += 1
        if len(names) >= limit:
            continue
        try:
            names.append(naming_preview(template, title, author, coll, index, directory))
        except ValueError as error:
            errors.append(str(error))
    return {"names": names, "count": count, "errors": errors}


def output_confirmation_plan(entry: dict[str, Any], params: dict[str, Any], directory: str,
                             height: int | None = None) -> dict[str, Any]:
    """Preview + atomic request build for the single-output confirmation (L-26).

    Mirrors classic ``output_confirmation.Confirmation.build``: only the chosen
    primary plus bundling-compatible extras are accepted; unavailable resources
    are refused with a reason instead of being dropped silently.  Each request
    carries only its own known byte estimate (attachments keep ``None`` so the
    video size is never multiplied), unknown standalone totals stay ``None``
    (never 0), and warnings/errors flag missing template fields, undetermined
    extensions and insufficient space.
    """
    import shutil
    from .. import clip_download, subtitle_download, video_queue  # noqa: F401
    from . import media_parity
    output_mode = str(params.get("outputMode") or "video")
    extras_req = [k for k in ("withCover", "withSubtitle", "withDanmaku") if params.get(k)]
    if extras_req and output_mode != "video":
        raise ValueError("随片附件仅适用于视频成品输出。")
    primary = {"video": "video", "audio": "audio", "original_audio": "original_audio",
               "cover": "cover", "subtitle": "subtitle", "danmaku": "danmaku", "clip": "clip"}.get(output_mode)
    if primary is None:
        raise ValueError("请选择可确认的单一输出模式。")
    if primary in ("audio", "original_audio") and entry.get("audioAvailable") is False:
        raise ValueError("当前视频没有可用音轨。")
    audio_id: str | None = None
    if primary == "original_audio":
        raw_audio_id = str(params.get("audioFormatId") or "").strip()
        if raw_audio_id:
            if not re.fullmatch(r"[0-9]{1,12}", raw_audio_id):
                raise ValueError("所选音轨无效，请重新选择。")
            streams = entry.get("audioStreams")
            if isinstance(streams, list):
                offered = {str(r.get("format_id") or "") for r in streams if isinstance(r, dict)}
                if raw_audio_id not in offered:
                    raise ValueError("所选音轨不在当前视频的可用音轨中，请重新选择。")
            audio_id = raw_audio_id
    keys = [primary]
    if primary == "video":
        keys = ["video"] + [k for k in ("cover", "subtitle", "danmaku") if params.get(f"with{k.capitalize()}")]
    fields = {
        "title": str(entry.get("title") or ""),
        "author": str(entry.get("author") or ""),
        "collection": str(entry.get("episodeTitle") or entry.get("outputCollection") or ""),
        "index": entry.get("outputIndex") if entry.get("outputIndex") is not None else entry.get("line"),
    }
    template = str(params.get("namingTemplate") or "{title}")
    stem = naming_preview(template, fields["title"], fields["author"], fields["collection"],
                          fields["index"], directory)
    conflict = str(params.get("conflict") or "rename")
    warnings: list[str] = []
    for key in ("collection", "author"):
        if "{" + key + "}" in template and not fields[key] and not (key == "collection" and "{title}" in template):
            warnings.append("缺少的命名字段将使用“未命名”")
    tracks = entry.get("availableTracks") or {}
    subtitle_track: dict[str, str] | None = None
    if primary == "subtitle" or "subtitle" in keys:
        track_key = str(params.get("subtitleTrack") or "")
        if track_key not in tracks:
            raise ValueError("请先选择当前视频的可用字幕。")
        raw_track = tracks.get(track_key)
        if not isinstance(raw_track, dict):
            raise ValueError("字幕轨道信息无效，请重新选择。")
        subtitle_track = subtitle_download.normalize_track(
            {"language": raw_track.get("language"), "kind": raw_track.get("kind")}
        )
        if subtitle_track is None:
            raise ValueError("字幕轨道信息无效，请重新选择。")
    clip_range: dict[str, int] | None = None
    if primary == "clip":
        clip_range = clip_download.parse_range(
            str(params.get("clipStart") or ""),
            str(params.get("clipEnd") or ""),
            entry.get("durationMs", -1),
        )
    danmaku_area: int | None = None
    if "danmaku" in keys:
        if not entry.get("biliVideo", True):
            raise ValueError("弹幕 ASS 仅支持 B 站视频。")
        raw_area = params.get("danmakuArea")
        if raw_area not in (None, "", 0):
            danmaku_area = media_parity.danmaku_area(raw_area)
    names: list[str] = []
    display_names: list[str] = []
    items: list[dict[str, Any]] = []
    requests: list[dict[str, Any]] = []
    total = 0
    unknown = False
    unknown_count = 0
    labels = {"video": "视频成品", "audio": "音频", "original_audio": "原音轨", "cover": "封面",
              "subtitle": "字幕", "danmaku": "弹幕", "clip": "视频片段"}
    ops = {"video": "download", "audio": "download_audio", "original_audio": "download_original_audio",
           "cover": "download_cover", "subtitle": "download_subtitle", "danmaku": "download_danmaku",
           "clip": "download_clip"}
    size = entry.get("selectedSizeBytes")
    video_size = size if (primary == "video" and type(size) is int and size > 0) else None
    codec = str(params.get("videoCodec") or "") or None
    policy = str(params.get("policy") or "") or None
    for key in keys:
        op = ops[key]
        extensions = output_plan.EXTENSIONS[op]
        ext = extensions[0]
        ext_uncertain = len(extensions) > 1
        item_size = video_size if key == "video" else None
        path = output_plan.plan_path(directory, stem, ext, conflict)
        skipped = (not ext_uncertain) and (path is None)
        if ext_uncertain:
            name = path.name if path else stem + ext
            display_name = f"{stem}（{labels[key]}，格式待定）"
            warnings.append("实际扩展名及重名处理在保存时确定")
        elif skipped:
            name = f"{stem}{ext}（跳过）"
            display_name = name
        else:
            name = path.name
            display_name = name
        names.append(name)
        display_names.append(display_name)
        items.append({
            "key": key,
            "label": labels[key],
            "operation": op,
            "name": name,
            "displayName": display_name,
            "extUncertain": ext_uncertain,
            "skipped": skipped,
            "sizeBytes": None if skipped else item_size,
        })
        if not skipped:
            if item_size is not None:
                total += item_size
            else:
                unknown_count += 1
                if key == primary:
                    unknown = True
        spec = {"stem": stem, "conflict": conflict, "required_bytes": item_size}
        request: dict[str, Any] = {
            "url": str(entry.get("executionUrl") or ""),
            "name": f"{stem}（{labels[key]}）" if len(keys) > 1 else stem,
            "directory": directory,
            "operation": op,
            "height": height if key in ("video", "clip") else None,
            "output": spec,
            "reuse_pending": False,
        }
        if key == "video":
            if codec:
                request["video_codec"] = codec
            if policy:
                request["policy"] = policy
        elif key == "original_audio" and audio_id is not None:
            request["audio_format_id"] = audio_id
        elif key == "subtitle" and subtitle_track is not None:
            request["subtitle_track"] = dict(subtitle_track)
        elif key == "clip" and clip_range is not None:
            request["clip_range"] = dict(clip_range)
        elif key == "danmaku" and danmaku_area is not None:
            request["area"] = danmaku_area
        requests.append(request)
    free = shutil.disk_usage(directory).free if Path(directory).is_dir() else 0
    error = ""
    if total > free:
        error = "保存目录可用空间不足"
        warnings.append(error)
    dedup_warnings = list(dict.fromkeys(warnings))
    return {
        "names": names[:3],
        "displayNames": display_names[:3],
        "items": items,
        "count": len(keys),
        "total": None if unknown else total,
        "knownBytes": total,
        "unknown": unknown,
        "unknownCount": unknown_count,
        "free": free,
        "directory": str(directory),
        "warnings": dedup_warnings,
        "error": error,
        "canSubmit": not error,
        "preview": {"stem": stem, "conflict": conflict, "warning": bool(dedup_warnings)},
        "labels": [labels[k] for k in keys],
        "entries": keys,
        "requests": requests,
    }


def live_preset_allowed(seconds: Any) -> bool:
    return type(seconds) is int and seconds in LIVE_PRESETS
