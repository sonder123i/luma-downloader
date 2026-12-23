"""Offline media-mode and cross-episode consistency helpers for the workbench.

Pure functions only (no Qt, no IO): the controller composes them with the real
model and queue.  A later group can reuse the documented entry points for
attachment wiring, batch options and persisted configuration.
"""

from __future__ import annotations

from typing import Any, Iterable

from .. import bilibili, danmaku_ass, domestic_share

DANMAKU_AREAS = tuple(danmaku_ass.AREAS)

# Whitelisted parameters a later configuration group may persist as defaults.
CONFIG_PARAM_KEYS = (
    "outputMode",
    "qualityHeight",
    "heightLimit",
    "videoCodec",
    "policy",
    "namingTemplate",
    "conflict",
    "withCover",
    "withSubtitle",
    "withDanmaku",
    "embedSubtitle",
    "danmakuArea",
)

ATTACHMENT_KEYS = ("withCover", "withSubtitle", "withDanmaku", "embedSubtitle", "danmakuArea")

AUDIO_MODES = frozenset({"audio", "original_audio"})
PREFERENCE_MODES = frozenset({"video", "audio", "cover"})

_MEDIA_MODES = frozenset({"gallery", "web", "share", "issue"})


def preference_mode(value: Any) -> str:
    """Map the persisted ``video_default_output`` setting to a workbench mode."""
    text = str(value or "").strip()
    return text if text in PREFERENCE_MODES else "video"


def positive_heights(qualities: Any) -> list[int]:
    """Positive height values from a sanitized qualities list, largest first."""
    values: list[int] = []
    if isinstance(qualities, (list, tuple)):
        for item in qualities:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            if type(value) is int and value > 0 and value not in values:
                values.append(value)
    return sorted(values, reverse=True)


def sanitize_cid(value: Any) -> int | str:
    """Accept only a positive integer CID; anything else is unknown (``""``)."""
    if type(value) is int and 0 < value < 2**63:
        return value
    return ""


def work_identity(url: str) -> dict[str, Any]:
    """Public work identity and part number derived from a video address only."""
    try:
        ref = bilibili.video_ref(url)
    except bilibili.PartError:
        ref = None
    if ref is not None:
        return {"workId": ref.vid, "part": ref.page or 1}
    try:
        info = domestic_share.identity(url)
    except ValueError:
        info = {}
    part = info.get("part")
    return {
        "workId": str(info.get("canonicalId") or ""),
        "part": part if type(part) is int and part > 0 else None,
    }


def fallback_mode(enabled: dict[str, bool], *, prefer: str = "video") -> str:
    """Pick the explicit preference when enabled, else the first safe fallback."""
    for key in (preference_mode(prefer), "video", "original_audio", "audio", "cover"):
        if enabled.get(key):
            return key
    return "video"


def focus_item_key(items: Iterable[Any], current_key: str, preferred: str) -> str:
    """Resolve which episode the main card shows for a parts/collection entry.

    - The last episode the user explicitly checked wins while it is checked.
    - With one checked episode that episode is the focus (even when it is not
      the pasted/current one).
    - With several checked episodes the current one is used when checked,
      otherwise the first checked one.
    - With nothing checked the current episode is shown for context.
    - Lists without a current item (e.g. playlists) keep no focus unless the
      user explicitly toggled an item.
    """
    rows = [s for s in (items or ()) if isinstance(s, dict)]
    by_key = {str(s.get("itemKey") or ""): s for s in rows if s.get("itemKey")}
    def selectable(key: str) -> bool:
        row = by_key.get(key)
        return bool(row is not None and row.get("selectable", True))
    checked = [s for s in rows if s.get("checked") and s.get("selectable", True)]
    checked_keys = {str(s.get("itemKey") or "") for s in checked}
    if preferred and selectable(preferred) and preferred in checked_keys:
        return preferred
    current = current_key if (current_key and current_key in by_key) else ""
    if current:
        if len(checked) == 1:
            return str(checked[0].get("itemKey") or "")
        if current in checked_keys:
            return current
        if checked:
            return str(checked[0].get("itemKey") or "")
        return current
    if len(checked) == 1:
        return str(checked[0].get("itemKey") or "")
    return ""


def single_audio(item: dict[str, Any]) -> dict[str, Any]:
    """Projected audio rows for a single known episode."""
    available = item.get("audioAvailable")
    if available is None:
        available = True
    rows: list[dict[str, Any]] = []
    if item.get("audioKnown"):
        rows = [dict(r, mode="original_audio") for r in (item.get("audioStreams") or []) if isinstance(r, dict)]
    if available is not False:
        rows.append({"format_id": "", "codec": "MP3", "container": "MP3", "kbps": 0,
                     "size_kind": 0, "size_bytes": 0, "label": "仅音频 · 转为 MP3", "mode": "audio"})
    return {"available": available is not False, "streams": rows, "known": bool(item.get("audioKnown"))}


def common_audio(items: Iterable[Any]) -> dict[str, Any]:
    """Audio rows shared by every checked episode once all of them are read."""
    rows = [i for i in (items or ()) if isinstance(i, dict)]
    if not rows:
        return {"available": True, "streams": [], "known": False}
    if any(i.get("audioKnown") and i.get("audioAvailable") is False for i in rows):
        return {"available": False, "streams": [], "known": True}
    if not all(i.get("audioKnown") for i in rows):
        return {"available": True, "streams": [], "known": False}
    first = [r for r in (rows[0].get("audioStreams") or []) if isinstance(r, dict)]
    common: list[dict[str, Any]] = []
    for row in first:
        fid = str(row.get("format_id") or "")
        if not fid:
            continue
        if all(any(str(o.get("format_id") or "") == fid for o in (i.get("audioStreams") or []) if isinstance(o, dict))
               for i in rows[1:]):
            common.append(dict(row, mode="original_audio"))
    common.append({"format_id": "", "codec": "MP3", "container": "MP3", "kbps": 0,
                   "size_kind": 0, "size_bytes": 0, "label": "仅音频 · 转为 MP3", "mode": "audio"})
    return {"available": True, "streams": common, "known": True}


def bilibili_public_hint(heights: Iterable[Any], *, expired: bool = False) -> str:
    """Permission hint that reflects the tiers this video actually offers."""
    tops = sorted({h for h in (heights or ()) if type(h) is int and h > 0}, reverse=True)
    actual = f"本片实际可用最高 {tops[0]}P" if tops else "本片未返回视频档位"
    if expired:
        return (f"当前仅拿到公开画质（未登录通常最高约 480P；{actual}），"
                "B 站登录状态可能已失效，点击「B 站账号」重新扫码可解锁 720P/1080P。")
    return (f"未登录 B 站：当前为公开画质（未登录通常最高约 480P；{actual}），"
            "登录后可解锁 720P/1080P 及更高档位（以账号权益为准）")


def pure_audio_hint() -> str:
    return "当前作品仅提供音频，没有可用的视频档位；请选择原音轨或转为 MP3 下载。"


def missing_media_hint() -> str:
    return "当前作品没有可用的视频档位，也没有可用音轨，请重新读取或更换链接。"


def focus_pending_hint() -> str:
    return "当前焦点集尚未读取档位与音轨，请点击「读取所选画质」后再选择。"


def focus_failed_hint() -> str:
    return "当前焦点集的档位读取失败，可重新读取或取消勾选该集。"


def focus_summary(entry: dict[str, Any], items: Iterable[Any], focus: dict[str, Any] | None,
                  checked: list[dict[str, Any]]) -> str:
    """One-line scope summary: which episode the stage shows vs what is checked."""
    rows = [s for s in (items or ()) if isinstance(s, dict)]
    done = sum(1 for s in rows if s.get("state") == "done")
    selectable = sum(1 for s in rows if s.get("selectable", True))
    scope = f"已勾选 {len(checked)} / {selectable} 集" if selectable else f"已勾选 {len(checked)} 项"
    if done:
        scope += f"，{done} 集已入队"
    if focus is None:
        return f"未选焦点 · {scope}"
    number = focus.get("number")
    if entry.get("mode") == "parts":
        label = f"P{number}" if number else "焦点集"
    else:
        group = str(focus.get("group") or "")
        label = (f"{group} · 第 {number} 集" if group and number else (f"第 {number} 集" if number else "焦点集"))
    title = str(focus.get("title") or "")
    tail = " · 当前链接" if focus.get("current") else ""
    return f"焦点：{label} {title}{tail} · {scope}".strip()


def focus_work_id(entry_key: str, raw_url: str, focus: dict[str, Any] | None, primary: dict[str, Any]) -> dict[str, Any]:
    """Public work id / part / cid for the focused episode (or the primary entry)."""
    if focus is not None and not focus.get("current"):
        ident = work_identity(str(raw_url or "")) if not focus.get("workId") else {}
        work_id = str(focus.get("workId") or ident.get("workId") or "")
        part = focus.get("part") if focus.get("part") not in (None, "") else ident.get("part")
        return {"workId": work_id, "canonicalId": work_id,
                "part": part if type(part) is int and part > 0 else primary.get("part"),
                "cid": sanitize_cid(focus.get("cid"))}
    return {"workId": str(primary.get("workId") or ""),
            "canonicalId": str(primary.get("canonicalId") or ""),
            "part": primary.get("part"),
            "cid": sanitize_cid(primary.get("cid"))}


def _area_int(value: Any) -> int | None:
    """Normalise QML's integral JS numbers (50.0) without accepting bools."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if type(value) is int else None


def valid_area(value: Any) -> bool:
    number = _area_int(value)
    return number is not None and (number == 0 or number in DANMAKU_AREAS)


def danmaku_area(value: Any) -> int:
    """Selected danmaku area, defaulting to the classic full-screen value."""
    number = _area_int(value)
    return number if number is not None and number in DANMAKU_AREAS else 100


def attachment_capabilities(*, single: bool, tracks: dict[str, Any], bili_video: bool,
                            cover_ready: bool, audio_ready: bool) -> dict[str, dict[str, Any]]:
    """Availability table for the attachment switches (wiring deferred).

    The controller can return this as ``paramOptions.attachments`` so the
    Inspector shows the same enabled/reason truth as the queue boundary.
    """
    reasons = {
        "cover": (single and cover_ready, "请只勾选一集后再附封面" if not single else "当前集封面尚未就绪"),
        "subtitle": (bool(single and tracks), "请只勾选一集后再附字幕" if not single else "当前视频没有可用字幕"),
        "danmaku": (bool(single and bili_video), "请只勾选一集后再附弹幕" if not single else "仅限 B 站视频"),
    }
    return {
        "cover": {"enabled": reasons["cover"][0], "reason": "" if reasons["cover"][0] else reasons["cover"][1]},
        "subtitle": {"enabled": reasons["subtitle"][0],
                     "reason": "" if reasons["subtitle"][0] else reasons["subtitle"][1]},
        "danmaku": {"enabled": reasons["danmaku"][0],
                    "reason": "" if reasons["danmaku"][0] else reasons["danmaku"][1]},
        "embed": {"enabled": bool(single and tracks),
                  "reason": "" if (single and tracks) else
                  ("请只勾选一集后再内嵌字幕" if not single else "请先选择附带字幕")},
        "area": {"enabled": bool(single and bili_video),
                 "reason": "" if (single and bili_video) else
                 ("请只勾选一集后再设置弹幕区域" if not single else "仅限 B 站视频")},
    }


def build_attachment_request(params: dict[str, Any], *, single: bool, tracks: dict[str, Any],
                             bili_video: bool, audio_ready: bool = False) -> dict[str, Any]:
    """Reserved interface for the later attachment-wiring group.

    Returns kwargs for ``VideoQueue.enqueue`` (``attachments``/``embed``/``area``)
    or raises ``ValueError`` with the same user-facing reason the UI shows.
    Not called by the first media batch; validated by tests so the next group
    can wire it without re-deriving rules.
    """
    attachments: dict[str, Any] = {}
    if params.get("withCover"):
        if not (single and audio_ready or single):
            raise ValueError("请只勾选一集后再附封面")
        attachments["download_cover"] = True
    if params.get("withDanmaku"):
        if not (single and bili_video):
            raise ValueError("请只勾选一集后再附弹幕" if not single else "仅限 B 站视频")
        attachments["download_danmaku"] = True
    embed = bool(params.get("embedSubtitle"))
    if params.get("withSubtitle"):
        if not single or not tracks:
            raise ValueError("请只勾选一集后再附字幕" if not single else "当前视频没有可用字幕")
        key = str(params.get("subtitleTrack") or "")
        track = tracks.get(key) if isinstance(tracks, dict) else None
        if not track:
            raise ValueError("请先选择当前视频的可用字幕")
        attachments["download_subtitle"] = dict(track)
    elif embed:
        raise ValueError("内嵌字幕需要同时附带字幕")
    area = danmaku_area(params.get("danmakuArea"))
    out: dict[str, Any] = {}
    if attachments:
        out["attachments"] = attachments
    if embed and "download_subtitle" in attachments:
        out["embed"] = True
    if "download_danmaku" in attachments and area:
        out["area"] = int(area)
    return out
