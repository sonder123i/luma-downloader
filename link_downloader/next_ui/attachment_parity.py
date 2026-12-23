"""Per-episode attachment planning and enqueue adaptation for the workbench.

This module implements the Luma workbench side of classic L-13 / F-02
(attachments bundled with a video) and L-17 / F-06 (danmaku display area)
without re-implementing any downloader.  It only plans *which* episode is the
target, validates that episode's public identity (work id, part, CID), builds
the exact keyword arguments accepted by :meth:`VideoQueue.enqueue`, and
summarises / retries the resulting parent/child task bundle.

Key properties:

* Every episode is planned from its own row/identity.  The pasted (primary)
  entry's work id, CID, subtitle tracks or cover state are never borrowed for a
  different selected episode.
* Standalone saves (``outputMode`` = ``cover`` / ``subtitle`` / ``danmaku``)
  and bundled attachments (``outputMode`` = ``video`` plus ``with*`` flags)
  are distinct plans with distinct queue kwargs.
* Missing resources produce explicit issues and a non-enqueued plan; a parent
  video that completed while a requested attachment is missing or failed is
  summarised as ``partial`` (``allSuccess`` is false), never as all-success.
* Retry only transitions existing failed attachment tasks; it never creates a
  duplicate task and never restarts completed/queued/running children.
* Public plans/options/summaries contain only sanitised canonical identities
  and labels; private query tokens and raw execution URLs never enter them.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from .. import bilibili, danmaku_ass, queue_privacy, subtitle_download, web_media
from . import media_parity

SCHEMA = 1

ATTACHMENT_KINDS = ("cover", "subtitle", "danmaku")
KIND_OPERATIONS = {
    "cover": "download_cover",
    "subtitle": "download_subtitle",
    "danmaku": "download_danmaku",
}
OPERATION_KINDS = {value: key for key, value in KIND_OPERATIONS.items()}
ATTACHMENT_OPERATIONS = frozenset(KIND_OPERATIONS.values())
BUNDLE_OPERATIONS = frozenset({"download", *ATTACHMENT_OPERATIONS})
DANMAKU_AREAS = tuple(danmaku_ass.AREAS)
ATTACHMENT_LABELS = {"cover": "封面", "subtitle": "字幕", "danmaku": "弹幕"}
TERMINAL_OK = frozenset({"completed"})
TERMINAL_BAD = frozenset({"failed", "cancelled"})
PENDING_STATES = frozenset({"queued", "running", "paused", "cancelling"})


class AttachmentPlanError(ValueError):
    """A request that cannot be enqueued exactly as the user asked."""


# ---------------------------------------------------------------------------
# Small sanitising / naming helpers
# ---------------------------------------------------------------------------
def _text(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text:
            return text
    return default


def _safe_title(entry: Mapping[str, Any], item: Mapping[str, Any] | None) -> str:
    raw = ""
    if isinstance(item, Mapping):
        raw = _text(item.get("title"))
    if not raw:
        raw = _text(entry.get("title"))
    # Titles are display-only here; keep them one line and bounded.
    raw = re.sub(r"[\r\n\t]+", " ", raw).strip()
    return raw[:240] or "未命名视频"


def _safe_tracks(raw: Any) -> dict[str, dict[str, str]]:
    """Normalise a track table/list to ``{"kind:language": {language, kind}}``."""
    out: dict[str, dict[str, str]] = {}
    if isinstance(raw, Mapping):
        values: Iterable[Any] = raw.values()
    elif isinstance(raw, (list, tuple)):
        values = raw
    else:
        return out
    for value in values:
        if not isinstance(value, Mapping):
            continue
        track = subtitle_download.normalize_track(
            {"language": value.get("language"), "kind": value.get("kind")}
        )
        if track:
            out[f"{track['kind']}:{track['language']}"] = track
    return out


_LANG_LABELS: dict[str, str] = {
    "zh": "中文", "zh-cn": "中文", "zh-hans": "中文", "zh-sg": "中文",
    "zh-tw": "繁中", "zh-hk": "繁中", "zh-hant": "繁中",
    "en": "英文", "ja": "日文", "ko": "韩文", "es": "西语",
    "fr": "法文", "de": "德文", "ru": "俄文", "ar": "阿语",
    "pt": "葡语", "th": "泰语", "id": "印尼语", "vi": "越语",
}


def format_track_label(language: str, kind: str) -> str:
    """Format a subtitle track label cleanly without changing its raw lookup key.

    yt-dlp places Bilibili AI tracks (e.g. ``ai-zh``) under ``subtitles``, so
    their lookup ``kind`` stays ``manual`` while the UI truthfully marks them
    as ``自动`` with a friendly language name.
    """
    raw = str(language or "").strip()
    low = raw.lower()
    is_ai = low.startswith("ai-")
    code = low[3:] if is_ai else low
    friendly = _LANG_LABELS.get(code, raw)
    display_kind = "自动" if is_ai else subtitle_download.KIND_LABELS.get(kind, kind)
    return f"{friendly} · {display_kind}"


def _track_labels(tracks: Mapping[str, Mapping[str, str]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for key, track in tracks.items():
        label = format_track_label(track["language"], track["kind"])
        rows.append({"value": key, "label": label,
                     "language": track["language"], "kind": track["kind"]})
    return rows


def normalize_area(value: Any) -> int:
    """Strict danmaku display area: 0/None means classic 100%.

    QML passes numbers as JS doubles, so an integral float (e.g. ``50.0``) is
    accepted and normalised to ``int``; booleans and fractional values are
    rejected.
    """
    if isinstance(value, bool):
        raise AttachmentPlanError("弹幕显示区域无效，请选择 10/25/50/75/100。")
    if type(value) is float and value.is_integer():
        value = int(value)
    if value in (None, "", 0):
        return 100
    if type(value) is int and value in DANMAKU_AREAS:
        return int(value)
    raise AttachmentPlanError("弹幕显示区域无效，请选择 10/25/50/75/100。")


def attachment_filename(kind: str, title: str, *, track: Mapping[str, str] | None = None,
                        page: int = 1, work_id: str = "", embed: bool = False,
                        extension: str = "") -> str:
    """Preview filename matching the existing worker naming conventions.

    This is used for conflict previews only; the worker remains the single
    source of truth for the final published filename.
    """
    if kind == "cover":
        stem = web_media.safe_stem(title if isinstance(title, str) else "", "cover")
        ext = extension if extension.startswith(".") else f".{extension or 'png'}"
        return f"{stem}{ext}"
    if kind == "subtitle":
        stem = web_media.safe_stem(title if isinstance(title, str) else "", "字幕")
        track = track or {}
        language = web_media.safe_stem(str(track.get("language") or ""), "language")
        kind_label = subtitle_download.KIND_LABELS.get(str(track.get("kind") or ""), "人工")
        ext = extension if extension.startswith(".") else f".{extension or 'srt'}"
        return f"{stem} · {language}（{kind_label}）{ext}"
    if kind == "danmaku":
        stem = web_media.safe_stem(title if isinstance(title, str) else "", "弹幕")
        number = page if type(page) is int and page > 0 else 1
        return f"{stem} · P{number}（弹幕）.ass"
    if kind == "embed":
        ident = _text(work_id)
        stem_text = f"{title} [{ident}]" if ident else str(title or "")
        stem = web_media.safe_stem(stem_text, "视频")
        return f"{stem}（内嵌字幕）.mkv"
    raise ValueError(f"unknown attachment kind: {kind}")


def _free_name(filename: str, taken: set[str]) -> str:
    """First non-colliding name using the queue's `` (n)`` rename pattern."""
    if filename.casefold() not in taken:
        taken.add(filename.casefold())
        return filename
    stem, extension = os.path.splitext(filename)
    for number in range(2, 10000):
        candidate = f"{stem} ({number}){extension}"
        if candidate.casefold() not in taken:
            taken.add(candidate.casefold())
            return candidate
    raise OSError("同名文件太多，请换一个名称。")


def preview_output_names(plan: Mapping[str, Any], directory: str | Path, *,
                         cover_extension: str = ".png") -> dict[str, dict[str, Any]]:
    """Preview attachment filenames and their collision-free resolved names.

    Only existing directory entries are inspected (read-only); no file is
    created or overwritten.  Parent video names depend on the extractor and
    are not guessed here.
    """
    folder = Path(directory)
    taken: set[str] = set()
    try:
        for child in folder.iterdir():
            taken.add(child.name.casefold())
    except OSError:
        pass
    out: dict[str, dict[str, Any]] = {}
    episode = plan.get("episode") or {}
    title = str(plan.get("title") or episode.get("title") or "")
    work_id = str(episode.get("workId") or "")
    page = episode.get("part") if type(episode.get("part")) is int else 1
    for item in plan.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("kind") or "")
        if kind not in ATTACHMENT_KINDS or not item.get("requested"):
            continue
        if kind == "cover":
            wanted = attachment_filename("cover", title, extension=cover_extension)
            original = wanted
        elif kind == "subtitle":
            track = item.get("track") if isinstance(item.get("track"), Mapping) else {}
            wanted = attachment_filename("subtitle", title, track=track)
            original = wanted
        else:
            wanted = attachment_filename("danmaku", title, page=page)
            original = wanted
        resolved = _free_name(wanted, taken)
        entry = {"name": resolved, "originalName": original,
                 "conflict": resolved != original}
        if kind == "subtitle" and item.get("embed"):
            embed_name = attachment_filename("embed", title, work_id=work_id, embed=True)
            resolved_embed = _free_name(embed_name, taken)
            entry["embedName"] = resolved_embed
            entry["embedConflict"] = resolved_embed != embed_name
        out[kind] = entry
    return out


# ---------------------------------------------------------------------------
# Episode resolution and identity validation
# ---------------------------------------------------------------------------
def _episode_rows(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = entry.get("subItems")
    if not isinstance(rows, (list, tuple)):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _is_episode_entry(entry: Mapping[str, Any]) -> bool:
    rows = _episode_rows(entry)
    if not rows:
        return False
    return bool(entry.get("episodeGroups")) or entry.get("mode") in {"parts", "collection"}


def focus_item(entry: Mapping[str, Any], preferred_key: str = "") -> dict[str, Any] | None:
    """Return the episode row the UI currently focuses (never the primary card)."""
    rows = _episode_rows(entry)
    if not rows:
        return None
    by_key = {str(row.get("itemKey") or ""): row for row in rows if row.get("itemKey")}
    if preferred_key and preferred_key in by_key:
        return by_key[preferred_key]
    explicit = str(entry.get("focusItemKey") or "")
    if explicit and explicit in by_key:
        return by_key[explicit]
    checked = [row for row in rows if row.get("checked") and row.get("selectable", True)]
    if len(checked) == 1:
        return checked[0]
    current_key = next((str(row.get("itemKey") or "") for row in rows if row.get("current")), "")
    key = media_parity.focus_item_key(rows, current_key, "")
    if key and key in by_key:
        return by_key[key]
    if current_key in by_key:
        return by_key[current_key]
    return checked[0] if checked else None


def selected_items(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Checked, selectable episode rows in display order."""
    return [row for row in _episode_rows(entry)
            if row.get("checked") and row.get("selectable", True)]


def scope_state(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Whether attachments are allowed for this entry and why not.

    Classic L-13/L-17 only bundles attachments with a single focused video:
    a plain single entry, or a parts/collection entry with exactly one checked
    episode (which may be a non-current episode).  Multi-episode selections
    download each episode without bundled attachments.
    """
    rows = _episode_rows(entry)
    if not rows:
        return {"episodes": False, "single": True, "checkedCount": 0,
                "focusKey": "", "reason": ""}
    checked = selected_items(entry)
    focus = focus_item(entry)
    focus_key = str((focus or {}).get("itemKey") or "")
    if len(checked) == 1:
        return {"episodes": True, "single": True, "checkedCount": 1,
                "focusKey": str(checked[0].get("itemKey") or ""), "reason": ""}
    reason = "请只勾选一集后再附带附件"
    if len(checked) == 0:
        reason = "请先勾选一集后再附带附件"
    return {"episodes": True, "single": False, "checkedCount": len(checked),
            "focusKey": focus_key, "reason": reason}


def scope_reason(kind: str, checked_count: int) -> str:
    """User-facing reason mirroring the classic single-episode boundary."""
    labels = {"cover": "附封面", "subtitle": "附字幕", "danmaku": "附弹幕",
              "embed": "内嵌字幕", "area": "设置弹幕区域"}
    label = labels.get(kind, "附带附件")
    if checked_count == 0:
        return f"请先勾选一集后再{label}"
    return f"请只勾选一集后再{label}"


def _canonical_public_url(url: str, ref: Any = None, part: int | None = None) -> str:
    if ref is not None:
        try:
            return ref.canonical_url(part or ref.page or 1)
        except Exception:
            pass
    if not url:
        return ""
    try:
        return queue_privacy.display_url(url)
    except Exception:
        return ""


def _resolve_identity(entry: Mapping[str, Any], item: Mapping[str, Any] | None, *,
                      url: str = "", item_key: str = "") -> tuple[dict[str, Any], list[dict[str, str]]]:
    issues: list[dict[str, str]] = []
    rows = _episode_rows(entry)
    episodes = bool(rows)
    if item is None and episodes:
        item = focus_item(entry, item_key)
        if item is None:
            issues.append({"key": "episode", "reason": "请先选择一集。"})
    if item is not None:
        item_key = item_key or str(item.get("itemKey") or "")
        title = _safe_title(entry, item)
        work_id = _text(item.get("workId")) or _text(item.get("canonicalId"))
        part_raw = item.get("part")
        part = part_raw if type(part_raw) is int and part_raw > 0 else None
        is_current = bool(item.get("current"))
        item_cid = media_parity.sanitize_cid(item.get("cid"))
        cid = item_cid
        if not cid and is_current:
            entry_work = _text(entry.get("workId")) or _text(entry.get("canonicalId"))
            entry_part = entry.get("part")
            if ((not entry_work or entry_work == work_id)
                    and (entry_part in (None, "") or part in (None, "") or entry_part == part)):
                cid = media_parity.sanitize_cid(entry.get("cid"))
        cid_source = "episode" if item_cid else ("entry" if cid else "view")
    else:
        title = _safe_title(entry, None)
        work_id = _text(entry.get("workId")) or _text(entry.get("canonicalId"))
        part_raw = entry.get("part")
        part = part_raw if type(part_raw) is int and part_raw > 0 else None
        is_current = True
        cid = media_parity.sanitize_cid(entry.get("cid"))
        cid_source = "entry" if cid else "view"
        item_key = ""

    ref = None
    if isinstance(url, str) and url.strip():
        try:
            ref = bilibili.video_ref(url)
        except bilibili.PartError:
            issues.append({"key": "part", "reason": "分 P 参数无效，请重新粘贴链接。"})
            ref = None
    if ref is not None:
        if work_id and work_id != ref.vid:
            issues.append({"key": "workId", "reason": "所选分集与链接的作品身份不一致，已拒绝入队。"})
        if ref.page is not None:
            if part is not None and part != ref.page:
                issues.append({"key": "part", "reason": "所选分集与链接的分 P 不一致，已拒绝入队。"})
            page = ref.page
        else:
            page = part if part is not None else 1
            if part is not None and part > 1:
                issues.append({"key": "part", "reason": "所选分集与链接的分 P 不一致，已拒绝入队。"})
        work_id = work_id or ref.vid
        part = page
        is_bili = True
        canonical = ref.canonical_url(page)
    else:
        is_bili = False
        canonical = ""
        if not work_id and isinstance(url, str) and url.strip():
            ident = media_parity.work_identity(url)
            work_id = str(ident.get("workId") or "")
            if part is None and type(ident.get("part")) is int and ident["part"] > 0:
                part = ident["part"]
        if not url and work_id and (re.fullmatch(r"BV[0-9A-Za-z]+", work_id)
                                    or re.fullmatch(r"av[0-9]+", work_id, re.I)):
            page = part if part is not None else 1
            canonical = f"https://www.bilibili.com/video/{work_id}/?p={page}"
            part = page
            is_bili = True
        else:
            canonical = _canonical_public_url(url, None, part)
        if not is_bili:
            cid = ""
            cid_source = ""

    if not is_bili:
        cid = ""
        cid_source = ""
    elif not cid:
        cid_source = "view"

    identity = {
        "itemKey": item_key,
        "title": title,
        "workId": work_id,
        "part": part,
        "cid": cid if is_bili else "",
        "cidKnown": bool(is_bili and cid),
        "cidSource": cid_source if is_bili else "",
        "canonicalUrl": canonical,
        "isBilibili": bool(is_bili),
        "current": bool(is_current),
        "episode": bool(item is not None),
    }
    return identity, issues


def episode_identity(entry: Mapping[str, Any], *, item: Mapping[str, Any] | None = None,
                     item_key: str = "", url: str = "") -> dict[str, Any]:
    """Public identity (work id, part, CID, canonical URL) for one episode."""
    identity, _issues = _resolve_identity(entry, item, url=url, item_key=item_key)
    return identity


def validate_execution_url(plan: Mapping[str, Any], url: str) -> str:
    """Reject a URL that would download a different work/part than planned."""
    if not isinstance(url, str) or not url.strip():
        raise AttachmentPlanError("缺少作品链接。")
    episode = plan.get("episode") or {}
    work_id = str(episode.get("workId") or "")
    part = episode.get("part")
    if episode.get("isBilibili"):
        try:
            ref = bilibili.video_ref(url)
        except bilibili.PartError as error:
            raise AttachmentPlanError(str(error)) from error
        if ref is None:
            raise AttachmentPlanError("所选分集链接不是可识别的 B 站视频页。")
        if work_id and ref.vid != work_id:
            raise AttachmentPlanError("所选分集与链接的作品身份不一致，已拒绝入队。")
        actual_page = ref.page if ref.page is not None else 1
        if type(part) is int and part > 0 and actual_page != part:
            raise AttachmentPlanError("所选分集与链接的分 P 不一致，已拒绝入队。")
        return url
    if work_id:
        ident = media_parity.work_identity(url)
        other = str(ident.get("workId") or "")
        if other and other != work_id:
            raise AttachmentPlanError("所选作品与链接身份不一致，已拒绝入队。")
    return url


def _episode_tracks(entry: Mapping[str, Any], item: Mapping[str, Any] | None,
                    identity: Mapping[str, Any], explicit: Any) -> dict[str, dict[str, str]]:
    if explicit is not None:
        return _safe_tracks(explicit)
    if item is not None:
        own = _safe_tracks(item.get("availableTracks"))
        if own:
            return own
        # Only the current episode may inherit the primary metadata's tracks,
        # and only when its public identity matches the primary entry.
        if item.get("current"):
            entry_work = _text(entry.get("workId")) or _text(entry.get("canonicalId"))
            entry_part = entry.get("part")
            if ((not entry_work or entry_work == identity.get("workId"))
                    and (entry_part in (None, "") or entry_part == identity.get("part"))):
                return _safe_tracks(entry.get("availableTracks"))
        return {}
    return _safe_tracks(entry.get("availableTracks"))


def _cover_ready(entry: Mapping[str, Any], item: Mapping[str, Any] | None,
                 explicit: bool | None) -> tuple[bool, str]:
    if explicit is not None:
        return bool(explicit), "" if explicit else "当前集封面尚未就绪"
    if item is not None:
        state = str(item.get("coverState") or "")
        if state == "ready":
            return True, ""
        if str(item.get("qualityState") or "") == "ready":
            return True, ""
        if item.get("current") and str(entry.get("coverState") or "") == "ready":
            return True, ""
        if state == "loading":
            return False, "当前集封面仍在读取"
        if item.get("current"):
            return False, "当前集封面尚未就绪"
        return False, "请先读取所选分集的画质"
    ready = str(entry.get("coverState") or "") == "ready"
    return ready, "" if ready else "当前集封面尚未就绪"


def _resolve_subtitle_track(params: Mapping[str, Any], tracks: Mapping[str, Mapping[str, str]]) -> tuple[dict[str, str] | None, str, str]:
    key = _text(params.get("subtitleTrack"))
    track = tracks.get(key) if key else None
    if track is None and len(tracks) == 1:
        key, track = next(iter(tracks.items()))
        track = dict(track)
    if not tracks:
        return None, key, "当前视频没有可用字幕"
    if track is None:
        return None, key, "请先选择当前视频的可用字幕"
    return dict(track), key, ""


def _analyze(entry: Mapping[str, Any], params: Mapping[str, Any], *, item: Mapping[str, Any] | None = None,
             item_key: str = "", url: str = "", sub_urls: Mapping[str, str] | None = None,
             tracks: Any = None, cover_ready: bool | None = None,
             preferred_item_key: str = "") -> dict[str, Any]:
    if not isinstance(entry, Mapping):
        entry = {}
    if not isinstance(params, Mapping):
        params = {}
    rows = _episode_rows(entry)
    episodes = bool(rows)
    scope = scope_state(entry)
    explicit_item = item is not None
    if item is None and episodes:
        # Single-episode scope follows the one checked episode; a bare options
        # or preview call falls back to the focus episode for display only.
        item = focus_item(entry, (preferred_item_key or item_key
                                  or (scope["focusKey"] if scope["single"] else "")))
    if item_key == "" and item is not None:
        item_key = str(item.get("itemKey") or "")
    if item is not None and item_key and sub_urls:
        # An episode row is always located by its own sub URL; the primary
        # pasted URL only belongs to the current/primary episode.
        url = str(sub_urls.get(item_key) or "")
    elif not url and sub_urls and item_key:
        url = str(sub_urls.get(item_key) or "")
    identity, identity_issues = _resolve_identity(entry, item, url=url, item_key=item_key)
    # Attachment scope: an implicit (no item) plan on a multi-episode entry is
    # refused.  Per-episode plans are allowed (callers gate bundled batches).
    if episodes and not scope["single"] and not explicit_item:
        identity_issues.append({"key": "episode", "reason": scope["reason"]})
    item_tracks = _episode_tracks(entry, item, identity, tracks)
    cover_ok, cover_reason = _cover_ready(entry, item, cover_ready)
    track, track_key, track_reason = _resolve_subtitle_track(params, item_tracks)
    if not identity.get("isBilibili"):
        bili_ok = False
        bili_reason = "仅限 B 站视频"
    elif not identity.get("workId") or not identity.get("part"):
        bili_ok = False
        bili_reason = "无法确认所选分集的作品身份"
    else:
        bili_ok = True
        bili_reason = ""
    area_error = ""
    try:
        area = normalize_area(params.get("danmakuArea"))
    except AttachmentPlanError as error:
        area = 100
        area_error = str(error)
    return {
        "entry": entry,
        "params": params,
        "episodes": episodes,
        "scope": scope,
        "item": item,
        "itemKey": item_key,
        "url": url,
        "identity": identity,
        "identityIssues": identity_issues,
        "tracks": item_tracks,
        "coverOk": cover_ok,
        "coverReason": cover_reason,
        "subtitleTrack": track,
        "subtitleKey": track_key,
        "subtitleOk": bool(track),
        "subtitleReason": track_reason,
        "biliOk": bili_ok,
        "biliReason": bili_reason,
        "area": area,
        "areaError": area_error,
    }


def _issue(key: str, reason: str) -> dict[str, str]:
    return {"key": key, "reason": reason}


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------
def plan_attachments(entry: Mapping[str, Any], params: Mapping[str, Any], *,
                     item: Mapping[str, Any] | None = None, item_key: str = "",
                     url: str = "", sub_urls: Mapping[str, str] | None = None,
                     tracks: Any = None, cover_ready: bool | None = None,
                     preferred_item_key: str = "", directory: str = "",
                     cover_extension: str = ".png") -> dict[str, Any]:
    """Plan the outputs for one episode (bundled or standalone).

    Returns a plain dict.  ``ok`` is true only when every requested output is
    available and identity checks pass.  ``enqueue`` holds the exact extra
    keyword arguments for :meth:`VideoQueue.enqueue`; it is empty when blocked.
    """
    analysis = _analyze(entry, params, item=item, item_key=item_key, url=url,
                        sub_urls=sub_urls, tracks=tracks, cover_ready=cover_ready,
                        preferred_item_key=preferred_item_key)
    identity = analysis["identity"]
    output_mode = str(analysis["params"].get("outputMode") or "video")
    issues: list[dict[str, str]] = list(analysis["identityIssues"])
    items: list[dict[str, Any]] = []
    attachments: dict[str, Any] = {}
    enqueue_extra: dict[str, Any] = {}
    embed_flag = False
    area_value: int | None = None
    mode = "blocked"
    expected_ops: list[dict[str, Any]] = []

    if output_mode not in {"video", "cover", "subtitle", "danmaku"}:
        return {
            "schema": SCHEMA, "ok": True, "complete": True, "mode": "other",
            "outputMode": output_mode, "episode": identity, "title": identity["title"],
            "items": [], "issues": [], "error": "", "attachments": {},
            "embed": False, "area": None, "enqueue": {}, "requestedOps": [],
            "previewNames": {},
        }

    if output_mode == "video":
        with_cover = bool(analysis["params"].get("withCover"))
        with_subtitle = bool(analysis["params"].get("withSubtitle"))
        with_danmaku = bool(analysis["params"].get("withDanmaku"))
        embed_requested = bool(analysis["params"].get("embedSubtitle"))
        any_requested = with_cover or with_subtitle or with_danmaku or embed_requested
        mode = "bundled" if any_requested else "video"

        items.append({"kind": "video", "operation": "download", "bundled": False,
                      "standalone": False, "requested": True, "available": True,
                      "reason": "", "label": "视频成品"})

        cover_ok = bool(analysis["coverOk"])
        cover_reason = str(analysis["coverReason"])
        if with_cover and not cover_ok:
            issues.append(_issue("cover", cover_reason))
        if with_cover and cover_ok:
            attachments["download_cover"] = True
            expected_ops.append({"kind": "cover", "operation": "download_cover",
                                 "embed": False, "area": None})
        items.append({"kind": "cover", "operation": "download_cover", "bundled": True,
                      "standalone": False, "requested": with_cover, "available": cover_ok,
                      "reason": cover_reason, "label": "附封面", "checked": with_cover})

        sub_ok = bool(analysis["subtitleOk"])
        sub_reason = str(analysis["subtitleReason"])
        track = analysis["subtitleTrack"]
        if with_subtitle and not sub_ok:
            issues.append(_issue("subtitle", sub_reason))
        if with_subtitle and sub_ok:
            attachments["download_subtitle"] = dict(track)
        if embed_requested and not with_subtitle:
            issues.append(_issue("embedSubtitle", "内嵌字幕需要同时附带字幕"))
        embed_effective = bool(embed_requested and with_subtitle and sub_ok)
        if embed_effective:
            embed_flag = True
        items.append({"kind": "subtitle", "operation": "download_subtitle", "bundled": True,
                      "standalone": False, "requested": with_subtitle, "available": sub_ok,
                      "reason": sub_reason, "label": "附字幕", "checked": with_subtitle,
                      "track": track, "trackKey": analysis["subtitleKey"],
                      "embedRequested": embed_requested, "embed": embed_effective})
        if with_subtitle and sub_ok:
            expected_ops.append({"kind": "subtitle", "operation": "download_subtitle",
                                 "embed": embed_effective, "area": None})

        danmaku_ok = bool(analysis["biliOk"])
        danmaku_reason = str(analysis["biliReason"])
        if with_danmaku and not danmaku_ok:
            issues.append(_issue("danmaku", danmaku_reason))
        if with_danmaku and analysis["areaError"]:
            issues.append(_issue("danmakuArea", analysis["areaError"]))
        danmaku_effective = bool(with_danmaku and danmaku_ok and not analysis["areaError"])
        if danmaku_effective:
            attachments["download_danmaku"] = True
            area_value = int(analysis["area"])
            expected_ops.append({"kind": "danmaku", "operation": "download_danmaku",
                                 "embed": False, "area": area_value})
        items.append({"kind": "danmaku", "operation": "download_danmaku", "bundled": True,
                      "standalone": False, "requested": with_danmaku, "available": danmaku_ok,
                      "reason": danmaku_reason if not danmaku_ok else str(analysis["areaError"]),
                      "label": "附弹幕", "checked": with_danmaku,
                      "area": area_value if danmaku_effective else analysis["area"]})

        if attachments:
            enqueue_extra["attachments"] = dict(attachments)
            if embed_flag:
                enqueue_extra["embed"] = True
            if area_value is not None and "download_danmaku" in attachments:
                enqueue_extra["area"] = area_value
        elif embed_requested and not with_subtitle:
            # Still keep issues so a caller cannot treat this as all-success.
            pass
        # If an attachment was requested but unavailable, do not include a
        # partial attachments dict that would silently downgrade the request.
        if issues:
            attachments = {}
            enqueue_extra = {}
            embed_flag = False
            area_value = None
            expected_ops = []
        enqueue_extra = {"operation": "download", **enqueue_extra}

    elif output_mode == "cover":
        mode = "standalone"
        # A standalone cover save (classic "save current cover", and the
        # existing standalone cover acceptance case) also works for a checked
        # episode whose artwork is identified by its own ready cover key;
        # other resources keep requiring a single checked episode.
        cover_ok = bool(analysis["coverOk"])
        cover_reason = str(analysis["coverReason"])
        if not analysis["scope"]["single"] and analysis["item"] is not None:
            own_cover = str(analysis["item"].get("coverKey") or "")
            if own_cover:
                cover_ok, cover_reason = True, ""
        if not cover_ok:
            issues.append(_issue("cover", cover_reason))
        items.append({"kind": "cover", "operation": "download_cover", "bundled": False,
                      "standalone": True, "requested": True, "available": cover_ok,
                      "reason": cover_reason, "label": "仅保存封面", "checked": True})
        if cover_ok and not issues:
            enqueue_extra = {"operation": "download_cover"}

    elif output_mode == "subtitle":
        mode = "standalone"
        sub_ok = bool(analysis["subtitleOk"])
        sub_reason = str(analysis["subtitleReason"])
        track = analysis["subtitleTrack"]
        if not sub_ok:
            issues.append(_issue("subtitle", sub_reason))
        items.append({"kind": "subtitle", "operation": "download_subtitle", "bundled": False,
                      "standalone": True, "requested": True, "available": sub_ok,
                      "reason": sub_reason, "label": "仅保存字幕", "checked": True,
                      "track": track, "trackKey": analysis["subtitleKey"],
                      "embedRequested": False, "embed": False})
        if sub_ok and not issues:
            enqueue_extra = {"operation": "download_subtitle",
                             "subtitle_track": dict(track)}

    else:  # danmaku
        mode = "standalone"
        danmaku_ok = bool(analysis["biliOk"])
        danmaku_reason = str(analysis["biliReason"])
        if not danmaku_ok:
            issues.append(_issue("danmaku", danmaku_reason))
        if analysis["areaError"]:
            issues.append(_issue("danmakuArea", analysis["areaError"]))
        effective = bool(danmaku_ok and not analysis["areaError"])
        items.append({"kind": "danmaku", "operation": "download_danmaku", "bundled": False,
                      "standalone": True, "requested": True, "available": effective,
                      "reason": danmaku_reason if not danmaku_ok else str(analysis["areaError"]),
                      "label": "仅保存弹幕", "checked": True,
                      "area": int(analysis["area"]) if effective else analysis["area"]})
        if effective:
            enqueue_extra = {"operation": "download_danmaku", "area": int(analysis["area"])}

    if issues:
        mode = "blocked" if mode != "bundled" else "bundled"
        attachments = {}
        embed_flag = False
        area_value = None
        enqueue_extra = {}
        expected_ops = []

    plan: dict[str, Any] = {
        "schema": SCHEMA,
        "ok": not issues,
        "complete": not issues,
        "mode": mode,
        "outputMode": output_mode,
        "episode": identity,
        "title": identity["title"],
        "items": items,
        "issues": issues,
        "error": issues[0]["reason"] if issues else "",
        "attachments": dict(attachments),
        "embed": bool(embed_flag),
        "area": area_value,
        "enqueue": dict(enqueue_extra),
        "requestedOps": expected_ops,
        "previewNames": {},
    }
    if directory and not issues:
        try:
            plan["previewNames"] = preview_output_names(plan, directory,
                                                         cover_extension=cover_extension)
        except OSError:
            plan["previewNames"] = {}
    return plan


def plan_entry_episodes(entry: Mapping[str, Any], params: Mapping[str, Any], *,
                        sub_urls: Mapping[str, str] | None = None,
                        items: Iterable[Mapping[str, Any]] | None = None,
                        url: str = "", directory: str = "",
                        tracks_by_item: Mapping[str, Any] | None = None,
                        preferred_item_key: str = "") -> dict[str, Any]:
    """Plan every checked episode independently (each with its own identity)."""
    rows = _episode_rows(entry)
    if not rows:
        plan = plan_attachments(entry, params, url=url, directory=directory)
        return {"ok": plan["ok"], "plans": [plan], "errors": [plan["error"]] if plan["error"] else [],
                "error": plan["error"], "mode": plan["mode"]}
    targets = list(items) if items is not None else selected_items(entry)
    if not targets:
        error = "请至少勾选一项后再加入队列。"
        return {"ok": False, "plans": [], "errors": [error], "error": error, "mode": "blocked"}
    plans: list[dict[str, Any]] = []
    errors: list[str] = []
    for row in targets:
        if not isinstance(row, Mapping):
            continue
        key = str(row.get("itemKey") or "")
        item_url = str((sub_urls or {}).get(key) or "")
        item_tracks = (tracks_by_item or {}).get(key) if isinstance(tracks_by_item, Mapping) else None
        plan = plan_attachments(entry, params, item=row, item_key=key, url=item_url,
                                directory=directory, tracks=item_tracks,
                                preferred_item_key=preferred_item_key)
        plans.append(plan)
        if not plan["ok"]:
            errors.append(plan["error"] or "分集附件设置无效。")
    ok = bool(plans) and all(plan["ok"] for plan in plans)
    return {"ok": ok, "plans": plans, "errors": errors,
            "error": errors[0] if errors else "",
            "mode": plans[0]["mode"] if plans else "blocked"}


def attachment_options(entry: Mapping[str, Any], params: Mapping[str, Any], *,
                       item: Mapping[str, Any] | None = None, item_key: str = "",
                       url: str = "", sub_urls: Mapping[str, str] | None = None,
                       tracks: Any = None, cover_ready: bool | None = None,
                       preferred_item_key: str = "", directory: str = "") -> dict[str, Any]:
    """Safe QML-facing availability/selection table for the attachment control."""
    analysis = _analyze(entry, params, item=item, item_key=item_key, url=url,
                        sub_urls=sub_urls, tracks=tracks, cover_ready=cover_ready,
                        preferred_item_key=preferred_item_key)
    p = analysis["params"]
    identity = analysis["identity"]
    output_mode = str(p.get("outputMode") or "video")
    visible = output_mode in {"video", "cover", "subtitle", "danmaku"}
    is_video = output_mode == "video"
    is_standalone = output_mode in {"cover", "subtitle", "danmaku"}
    if output_mode == "video":
        mode = "bundled" if any(bool(p.get(k)) for k in
                                ("withCover", "withSubtitle", "withDanmaku", "embedSubtitle")) else "video"
        title = "随视频附带附件"
        note = "附件随主视频一起入队，各自生成独立子任务；缺失或失败会标记为部分完成。"
    elif is_standalone:
        mode = "standalone"
        kind_label = {"cover": "封面", "subtitle": "字幕", "danmaku": "弹幕"}[output_mode]
        title = f"独立保存 · {kind_label}"
        note = f"仅单独保存{kind_label}，不随视频附带，也不生成视频任务。"
    else:
        mode = "other"
        title = "附件"
        note = "当前输出模式不提供附件设置。"

    tracks = analysis["tracks"]
    sub_reason = analysis["subtitleReason"]
    if output_mode == "subtitle" and not sub_reason and not analysis["subtitleOk"]:
        sub_reason = "当前视频没有可用字幕"
    issues = list(analysis["identityIssues"])
    if analysis["areaError"]:
        issues.append(_issue("danmakuArea", analysis["areaError"]))
    scope = analysis["scope"]
    scoped = bool(scope["single"]) if scope["episodes"] else True
    cover_enabled = bool(is_video and analysis["coverOk"] and scoped)
    subtitle_enabled = bool(is_video and analysis["subtitleOk"] and scoped)
    danmaku_enabled = bool(is_video and analysis["biliOk"] and scoped)
    embed_enabled = bool(is_video and analysis["subtitleOk"] and scoped)
    area_enabled = bool(analysis["biliOk"] and output_mode in {"video", "danmaku"} and scoped)

    def _scope_reason(kind: str) -> str:
        return "" if scoped else scope_reason(kind, scope["checkedCount"])

    if output_mode == "other":
        general_reason = "当前输出模式不提供附件设置。"
    elif not visible:
        general_reason = ""
    else:
        general_reason = ""
    cover_visible = is_video
    subtitle_visible = is_video or output_mode == "subtitle"
    area_visible = output_mode in {"video", "danmaku"}
    cover_ok_en = bool(cover_visible and cover_enabled)
    subtitle_ok_en = bool(subtitle_visible and analysis["subtitleOk"] and scoped)
    danmaku_ok_en = danmaku_enabled
    embed_ok_en = embed_enabled
    area_ok_en = area_enabled and output_mode in {"video", "danmaku"}
    options = {
        "schema": SCHEMA,
        "mode": mode,
        "outputMode": output_mode,
        "visible": visible,
        "standalone": is_standalone,
        "single": bool(scoped),
        "checkedCount": int(scope["checkedCount"]),
        "scopeReason": "" if scoped else scope["reason"],
        "title": title,
        "note": note,
        "identity": identity,
        "cover": {
            "visible": cover_visible,
            "enabled": cover_ok_en,
            "reason": "" if cover_ok_en else (_scope_reason("cover") or (
                analysis["coverReason"] if is_video else "仅随视频附带")),
            "checked": bool(p.get("withCover")),
            "label": "附封面",
        },
        "subtitle": {
            "visible": subtitle_visible,
            "enabled": subtitle_ok_en,
            "reason": "" if subtitle_ok_en else (_scope_reason("subtitle") or sub_reason),
            "checked": bool(p.get("withSubtitle")),
            "label": "附字幕",
            "track": analysis["subtitleKey"],
            "tracks": _track_labels(tracks),
            "tracksVisible": bool(subtitle_visible and tracks),
        },
        "danmaku": {
            "visible": is_video,
            "enabled": danmaku_ok_en,
            "reason": "" if danmaku_ok_en else (_scope_reason("danmaku") or analysis["biliReason"]),
            "checked": bool(p.get("withDanmaku")),
            "label": "附弹幕",
        },
        "embed": {
            "visible": is_video,
            "enabled": embed_ok_en,
            "reason": "" if embed_ok_en else (_scope_reason("embed") or sub_reason),
            "checked": bool(p.get("embedSubtitle")),
            "label": "内嵌字幕 MKV",
        },
        "area": {
            "visible": area_visible,
            "enabled": area_ok_en,
            "reason": "" if area_ok_en else (_scope_reason("area") or analysis["biliReason"]),
            "value": int(analysis["area"]),
            "choices": [{"value": area, "label": f"{area}%"} for area in DANMAKU_AREAS],
            "label": "弹幕显示区域",
        },
        "issues": issues,
        "generalReason": general_reason,
    }
    if directory:
        try:
            plan = plan_attachments(entry, p, item=item, item_key=item_key, url=url,
                                    sub_urls=sub_urls, tracks=tracks,
                                    cover_ready=cover_ready,
                                    preferred_item_key=preferred_item_key,
                                    directory=directory)
            options["previewNames"] = plan.get("previewNames") or {}
        except Exception:
            options["previewNames"] = {}
    return options


# ---------------------------------------------------------------------------
# Enqueue adaptation
# ---------------------------------------------------------------------------
def build_queue_kwargs(plan: Mapping[str, Any], *, url: str, name: str | None = None,
                       directory: str | Path | None = None, height: int | None = None,
                       extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Build keyword arguments for ``VideoQueue.enqueue`` from an ok plan."""
    if not isinstance(plan, Mapping) or not plan.get("ok"):
        reason = (plan or {}).get("error") if isinstance(plan, Mapping) else ""
        raise AttachmentPlanError(str(reason or "附件设置无效，无法加入队列。"))
    if directory is None:
        raise AttachmentPlanError("缺少保存目录。")
    exec_url = validate_execution_url(plan, url)
    enqueue = dict(plan.get("enqueue") or {})
    operation = str(enqueue.pop("operation", "download") or "download")
    kwargs: dict[str, Any] = dict(extra or {})
    kwargs.update({
        "url": exec_url,
        "name": str(name or plan.get("title") or "视频任务"),
        "directory": str(directory),
        "height": height if operation == "download" else None,
        "operation": operation,
    })
    kwargs.update(enqueue)
    return kwargs


def enqueue_episode(queue: Any, entry: Mapping[str, Any], params: Mapping[str, Any], *,
                    item: Mapping[str, Any] | None = None, item_key: str = "",
                    url: str = "", sub_urls: Mapping[str, str] | None = None,
                    directory: str | Path | None = None, name: str | None = None,
                    height: int | None = None, extra: Mapping[str, Any] | None = None,
                    tracks: Any = None, cover_ready: bool | None = None,
                    preferred_item_key: str = "") -> dict[str, Any]:
    """Plan one episode and enqueue it through the existing VideoQueue."""
    if directory is None:
        directory = params.get("saveDirectory") if isinstance(params, Mapping) else None
    if item is None and item_key and isinstance(sub_urls, Mapping):
        url = url or str(sub_urls.get(item_key) or "")
    plan = plan_attachments(entry, params, item=item, item_key=item_key, url=url,
                            sub_urls=sub_urls, tracks=tracks, cover_ready=cover_ready,
                            preferred_item_key=preferred_item_key,
                            directory=str(directory or ""))
    if not plan.get("ok"):
        return {"ok": False, "error": plan.get("error") or "附件设置无效。",
                "plan": plan, "task": None, "parent": None, "children": []}
    if not url and isinstance(sub_urls, Mapping) and plan["episode"].get("itemKey"):
        url = str(sub_urls.get(plan["episode"]["itemKey"]) or "")
    try:
        kwargs = build_queue_kwargs(plan, url=url, name=name, directory=directory,
                                    height=height, extra=extra)
    except AttachmentPlanError as error:
        return {"ok": False, "error": str(error), "plan": plan,
                "task": None, "parent": None, "children": []}
    task = queue.enqueue(**kwargs)
    if not task:
        return {"ok": False, "error": str(getattr(queue, "error", "") or "入队失败，请检查参数或保存目录。"),
                "plan": plan, "task": None, "parent": None, "children": []}
    tasks = getattr(queue, "tasks", {}) or {}
    parent = tasks.get(task.get("id"), task) if isinstance(tasks, Mapping) else task
    children = [dict(child) for child in tasks.values()
                if isinstance(child, Mapping) and child.get("parent_id") == task.get("id")]
    return {"ok": True, "error": "", "plan": plan, "task": task,
            "parent": parent, "children": children,
            "reused": bool(task.get("already_pending"))}


def enqueue_selected(queue: Any, entry: Mapping[str, Any], params: Mapping[str, Any], *,
                     sub_urls: Mapping[str, str] | None = None,
                     items: Iterable[Mapping[str, Any]] | None = None,
                     url: str = "", directory: str | Path | None = None,
                     extra: Mapping[str, Any] | None = None,
                     extra_for_item: Any = None,
                     preferred_item_key: str = "") -> dict[str, Any]:
    """Enqueue every checked episode (or one single entry) with its own plan."""
    rows = _episode_rows(entry)
    if not rows:
        result = enqueue_episode(queue, entry, params, url=url, directory=directory,
                                 extra=extra, preferred_item_key=preferred_item_key)
        return {"ok": result["ok"], "results": [result],
                "errors": [] if result["ok"] else [result["error"]],
                "error": result["error"] if not result["ok"] else ""}
    targets = list(items) if items is not None else selected_items(entry)
    if not targets:
        return {"ok": False, "results": [], "errors": ["请至少勾选一项后再加入队列。"],
                "error": "请至少勾选一项后再加入队列。"}
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    for row in targets:
        if not isinstance(row, Mapping):
            continue
        key = str(row.get("itemKey") or "")
        item_url = str((sub_urls or {}).get(key) or "")
        item_extra = extra
        if callable(extra_for_item):
            try:
                item_extra = extra_for_item(row)
            except Exception:
                item_extra = extra
        result = enqueue_episode(queue, entry, params, item=row, item_key=key,
                                 url=item_url, directory=directory, extra=item_extra)
        results.append(result)
        if not result["ok"]:
            errors.append(result["error"])
    ok = bool(results) and all(result["ok"] for result in results)
    return {"ok": ok, "results": results, "errors": errors,
            "error": errors[0] if errors else ""}


# ---------------------------------------------------------------------------
# Bundle summary and attachment-only retry
# ---------------------------------------------------------------------------
def _task_map(tasks: Any) -> dict[str, dict[str, Any]]:
    if isinstance(tasks, Mapping):
        return {str(key): dict(value) for key, value in tasks.items() if isinstance(value, Mapping)}
    out: dict[str, dict[str, Any]] = {}
    if isinstance(tasks, (list, tuple)):
        for task in tasks:
            if isinstance(task, Mapping) and task.get("id"):
                out[str(task["id"])] = dict(task)
    return out


def _expected_children(plan: Mapping[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    if not isinstance(plan, Mapping):
        return [], []
    expected: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    for item in plan.get("items") or []:
        if not isinstance(item, Mapping) or not item.get("bundled") or not item.get("requested"):
            continue
        kind = str(item.get("kind") or "")
        op = str(item.get("operation") or KIND_OPERATIONS.get(kind, ""))
        if not item.get("available"):
            missing.append({"kind": kind, "operation": op,
                            "reason": str(item.get("reason") or "附件资源不可用")})
            continue
        expected.append({"kind": kind, "operation": op,
                         "embed": bool(item.get("embed")) if kind == "subtitle" else False,
                         "area": item.get("area") if kind == "danmaku" else None})
    return expected, missing


def _matches_child(child: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    if str(child.get("operation") or "download") != expected["operation"]:
        return False
    if expected["operation"] == "download_subtitle":
        if bool(child.get("embed")) != bool(expected.get("embed")):
            return False
    if expected.get("area") is not None and child.get("area") != expected.get("area"):
        return False
    return True


def summarize_bundle(tasks: Any, parent_id: str | None = None, *,
                     plan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Aggregate one parent video and its attachment children.

    ``allSuccess`` is true only when the parent and every requested
    attachment completed.  A completed parent with a failed or missing
    attachment is ``partial``.
    """
    table = _task_map(tasks)
    parent: dict[str, Any] | None = None
    if parent_id is not None:
        parent = table.get(str(parent_id))
    else:
        roots = [task for task in table.values()
                 if not task.get("parent_id") and str(task.get("operation") or "download") == "download"]
        if len(roots) == 1:
            parent = roots[0]
        elif len(roots) > 1:
            parent = roots[0]
        elif len(table) == 1:
            parent = next(iter(table.values()))
    if parent is None:
        return {"parentId": str(parent_id or ""), "state": "missing", "allSuccess": False,
                "videoCompleted": False, "attachmentsOk": False,
                "parent": None, "children": [], "failed": [], "pending": [],
                "missing": [], "issues": [_issue("parent", "未找到主视频任务。")],
                "error": "未找到主视频任务。"}
    pid = str(parent.get("id") or "")
    children = [task for task in table.values() if str(task.get("parent_id") or "") == pid]
    expected, missing = _expected_children(plan)
    issues: list[dict[str, str]] = []
    if isinstance(plan, Mapping) and not plan.get("ok"):
        issues.extend(plan.get("issues") or [_issue("plan", str(plan.get("error") or "附件设置无效"))])
    elif isinstance(plan, Mapping) and plan.get("mode") not in {"bundled", "video", None} and plan.get("outputMode") == "video":
        pass
    if not expected and not missing and not isinstance(plan, Mapping):
        expected = [{"kind": OPERATION_KINDS.get(str(child.get("operation") or ""), ""),
                     "operation": str(child.get("operation") or ""),
                     "embed": bool(child.get("embed")) if child.get("operation") == "download_subtitle" else False,
                     "area": child.get("area") if child.get("operation") == "download_danmaku" else None}
                    for child in children]
    matched_ids: set[str] = set()
    missing_entries = [dict(entry) for entry in missing]
    failed: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    completed_children: list[dict[str, Any]] = []
    for want in expected:
        candidates = [child for child in children
                      if str(child.get("id") or "") not in matched_ids and _matches_child(child, want)]
        if not candidates:
            missing_entries.append({"kind": want["kind"], "operation": want["operation"],
                                    "reason": "缺少对应附件任务"})
            continue
        child = candidates[0]
        matched_ids.add(str(child.get("id") or ""))
        status = str(child.get("status") or "")
        brief = {"id": str(child.get("id") or ""), "operation": want["operation"],
                 "kind": want["kind"], "status": status,
                 "error": str(child.get("error") or ""),
                 "filePath": str(child.get("filePath") or ""),
                 "embed": bool(child.get("embed")), "area": child.get("area")}
        if status in TERMINAL_OK:
            completed_children.append(brief)
        elif status in TERMINAL_BAD or status == "skipped":
            failed.append(brief)
        else:
            pending.append(brief)
    extra_children = [child for child in children if str(child.get("id") or "") not in matched_ids]
    parent_status = str(parent.get("status") or "")
    video_completed = parent_status == "completed"
    parent_brief = {"id": pid, "status": parent_status,
                    "operation": str(parent.get("operation") or "download"),
                    "verified": bool(parent.get("verified")),
                    "filePath": str(parent.get("filePath") or ""),
                    "error": str(parent.get("error") or "")}
    if not video_completed:
        if parent_status in PENDING_STATES:
            state = "running" if parent_status in {"running", "cancelling"} else "pending"
        elif parent_status == "completed":
            state = "complete"
        else:
            state = "failed"
        all_success = False
        attachments_ok = False
    else:
        if pending:
            state = "running"
        elif failed or missing_entries or issues:
            state = "partial"
        else:
            state = "complete"
        all_success = bool(state == "complete" and not failed and not pending
                           and not missing_entries and not issues)
        attachments_ok = all_success if (expected or missing_entries or issues) else True
    # Cancellation is sticky: a bundle with cancelled children is reported as
    # cancelled (blocking any "all success" reading) even if the parent video
    # had already completed before the attachment was cancelled.
    cancelled_children = [c for c in children if str(c.get("status") or "") == "cancelled"]
    if cancelled_children:
        if parent_status == "cancelled" or state in {"partial", "complete", "failed", "running", "pending", "missing"}:
            if state in {"complete", "partial"} or parent_status == "cancelled":
                state = "cancelled"
                all_success = False
                attachments_ok = False
    result = {
        "parentId": pid,
        "state": state,
        "allSuccess": bool(all_success),
        "videoCompleted": bool(video_completed),
        "attachmentsOk": bool(attachments_ok),
        "cancelled": [{"id": str(c.get("id") or ""),
                       "operation": str(c.get("operation") or ""),
                       "kind": OPERATION_KINDS.get(str(c.get("operation") or ""), "")}
                      for c in cancelled_children],
        "parent": parent_brief,
        "children": [{"id": str(child.get("id") or ""),
                      "operation": str(child.get("operation") or "download"),
                      "kind": OPERATION_KINDS.get(str(child.get("operation") or ""), ""),
                      "status": str(child.get("status") or ""),
                      "error": str(child.get("error") or ""),
                      "filePath": str(child.get("filePath") or ""),
                      "embed": bool(child.get("embed")), "area": child.get("area")}
                     for child in children],
        "failed": failed,
        "pending": pending,
        "missing": missing_entries,
        "issues": issues,
    }
    if extra_children:
        result["extraChildren"] = [str(child.get("id") or "") for child in extra_children]
    if not all_success:
        if cancelled_children:
            result["error"] = "有附件任务已取消，不会自动重试；如需下载请重新入队。"
        elif missing_entries:
            result["error"] = "主视频已完成，但附件缺失或未入队，不能标记为全部成功。"
        elif failed:
            result["error"] = "主视频已完成，但附件任务失败，不能标记为全部成功。"
        elif pending:
            result["error"] = "附件任务仍在队列中。"
        elif issues:
            result["error"] = issues[0].get("reason") or "附件设置不完整。"
        elif not video_completed:
            result["error"] = parent_brief.get("error") or "主视频任务尚未完成。"
    else:
        result["error"] = ""
    return result


def retry_failed_attachments(queue: Any, parent_id: str, *,
                             plan: Mapping[str, Any] | None = None,
                             retry_parent: bool = False) -> dict[str, Any]:
    """Retry only failed attachment children, never duplicating any task.

    Existing completed/queued/running/paused children are skipped.  An embed
    subtitle waits until its parent video is completed and still verified.
    """
    table = _task_map(getattr(queue, "tasks", {}))
    parent = table.get(str(parent_id))
    if parent is None:
        return {"ok": False, "error": "主视频任务不存在。", "retried": [],
                "retriedOps": [], "skipped": [], "deferred": [], "missing": [],
                "parentRetried": False}
    children = [task for task in table.values() if str(task.get("parent_id") or "") == str(parent_id)]
    expected, missing = _expected_children(plan)
    missing_entries = [dict(entry) for entry in missing]
    if expected:
        for want in expected:
            if not any(_matches_child(child, want) for child in children):
                missing_entries.append({"kind": want["kind"], "operation": want["operation"],
                                        "reason": "缺少对应附件任务"})
    if missing_entries:
        return {"ok": False, "error": "缺少附件任务，无法仅重试，请重新入队。",
                "retried": [], "retriedOps": [], "skipped": [], "deferred": [],
                "missing": missing_entries, "parentRetried": False,
                "state": summarize_bundle(table, str(parent_id), plan=plan)}

    parent_status = str(parent.get("status") or "")
    if parent_status != "completed":
        parent_retried = False
        if retry_parent and parent_status in {"failed", "cancelled", "paused"}:
            queue.retry(str(parent_id))
            after = _task_map(getattr(queue, "tasks", {})).get(str(parent_id), parent)
            parent_retried = str(after.get("status") or "") in {"queued", "running"}
        deferred = [{"id": str(child.get("id") or ""),
                     "operation": str(child.get("operation") or ""),
                     "reason": "等待主视频完成并校验后再重试附件。"} for child in children]
        return {"ok": True, "error": "", "retried": [], "retriedOps": [],
                "skipped": [], "deferred": deferred, "missing": [],
                "parentRetried": parent_retried,
                "reason": "主视频尚未完成，请先确认主视频后再重试附件。",
                "state": summarize_bundle(getattr(queue, "tasks", {}), str(parent_id), plan=plan)}

    parent_verified = bool(parent.get("verified"))
    parent_file = str(parent.get("filePath") or "")
    parent_stamp = parent.get("fileStamp")
    embed_parent_ok = bool(parent_verified and parent_file and parent_stamp)
    if embed_parent_ok:
        try:
            from .. import product_check
            embed_parent_ok = product_check.fingerprint(parent_file) == parent_stamp
        except Exception:
            embed_parent_ok = False

    retried: list[str] = []
    retried_ops: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    deferred: list[dict[str, str]] = []
    for child in children:
        cid = str(child.get("id") or "")
        op = str(child.get("operation") or "")
        status = str(child.get("status") or "")
        if status in {"queued", "running"}:
            skipped.append({"id": cid, "operation": op, "reason": "任务已在队列中"})
            continue
        if status == "completed":
            skipped.append({"id": cid, "operation": op, "reason": "任务已完成"})
            continue
        if status == "paused":
            skipped.append({"id": cid, "operation": op, "reason": "任务已暂停，请先手动继续"})
            continue
        if status == "cancelled":
            # Explicit user cancellation is never resurrected by an attachment
            # retry; the bundle must be enqueued again deliberately.
            skipped.append({"id": cid, "operation": op, "reason": "任务已被取消，不会自动重试，请重新入队"})
            continue
        if status != "failed":
            skipped.append({"id": cid, "operation": op, "reason": f"当前状态不可重试：{status}"})
            continue
        if child.get("embed") and not embed_parent_ok:
            deferred.append({"id": cid, "operation": op,
                             "reason": "原视频未完成校验或文件已变动，请先确认原视频再重试字幕。"})
            continue
        queue.retry(cid)
        after = _task_map(getattr(queue, "tasks", {})).get(cid, child)
        after_status = str(after.get("status") or "")
        if after_status in {"queued", "running"}:
            retried.append(cid)
            retried_ops.append({"id": cid, "operation": op, "embed": bool(child.get("embed")),
                                "area": child.get("area")})
        else:
            skipped.append({"id": cid, "operation": op,
                            "reason": str(after.get("error") or "任务未能重新排队")})
    return {
        "ok": True,
        "error": "",
        "retried": retried,
        "retriedOps": retried_ops,
        "skipped": skipped,
        "deferred": deferred,
        "missing": [],
        "parentRetried": False,
        "state": summarize_bundle(getattr(queue, "tasks", {}), str(parent_id), plan=plan),
    }


# ---------------------------------------------------------------------------
# Controller integration helpers (symbols for the main wiring patch)
# ---------------------------------------------------------------------------
def has_attachment_request(params: Mapping[str, Any]) -> bool:
    """True when params ask for any bundled attachment or standalone save."""
    if not isinstance(params, Mapping):
        return False
    mode = str(params.get("outputMode") or "video")
    if mode in {"cover", "subtitle", "danmaku"}:
        return True
    if mode != "video":
        return False
    return any(bool(params.get(key)) for key in
               ("withCover", "withSubtitle", "withDanmaku", "embedSubtitle"))


def enqueue_extra(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Only the extra kwargs (attachments/embed/area/subtitle_track) for a controller."""
    if not isinstance(plan, Mapping) or not plan.get("ok"):
        raise AttachmentPlanError(str((plan or {}).get("error") or "附件设置无效。"))
    return {key: value for key, value in dict(plan.get("enqueue") or {}).items()
            if key != "operation"}


__all__ = [
    "SCHEMA", "ATTACHMENT_KINDS", "KIND_OPERATIONS", "OPERATION_KINDS",
    "ATTACHMENT_OPERATIONS", "BUNDLE_OPERATIONS", "DANMAKU_AREAS",
    "AttachmentPlanError", "normalize_area", "attachment_filename",
    "preview_output_names", "focus_item", "selected_items", "episode_identity",
    "validate_execution_url", "plan_attachments", "plan_entry_episodes",
    "attachment_options", "build_queue_kwargs", "enqueue_episode",
    "enqueue_selected", "summarize_bundle", "retry_failed_attachments",
    "has_attachment_request", "enqueue_extra",
]
