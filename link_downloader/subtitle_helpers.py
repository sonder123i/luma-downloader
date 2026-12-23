"""Subtitle selection helpers and HLS discontinuity VTT-to-SRT alignment.

Provides:
- :data:`SUB_ZH` priority list preferring Simplified Chinese variants before
  AI Chinese and Traditional Chinese;
- :func:`orig_lang` falling back to unambiguous audio format language tags when
  top-level ``info["language"]`` is absent;
- :func:`pick_subtitles` for ``zh_orig`` / ``zh`` / ``all`` policies;
- :func:`parse_hls_discontinuity_vtt` to align timestamps across
  ``#EXT-X-DISCONTINUITY`` boundaries (such as TED intro + main feature VTT
  segments) and deduplicate overlapping cues.
"""

from __future__ import annotations

import html
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterable

SUB_ZH = (
    "zh-hans",
    "zh-cn",
    "zh-hans-cn",
    "cmn-hans",
    "chs",
    "zh",
    "zh-sg",
    "zho",
    "chi",
    "cmn",
    "ai-zh",
    "zh-hant",
    "zh-tw",
    "zh-hk",
    "zh-hant-tw",
    "zh-hant-hk",
    "cmn-hant",
    "cht",
)

SUB_NAMES = {
    "zh-hans": "简中",
    "zh-cn": "简中",
    "zh-hans-cn": "简中",
    "cmn-hans": "简中",
    "chs": "简中",
    "zh": "中文",
    "zh-sg": "简中",
    "zho": "中文",
    "chi": "中文",
    "cmn": "中文",
    "ai-zh": "AI中文",
    "zh-hant": "繁中",
    "zh-tw": "繁中",
    "zh-hk": "繁中",
    "zh-hant-tw": "繁中",
    "zh-hant-hk": "繁中",
    "cmn-hant": "繁中",
    "cht": "繁中",
    "en": "英文",
    "ja": "日文",
    "ko": "韩文",
    "fr": "法文",
    "de": "德文",
    "es": "西文",
    "ru": "俄文",
    "pt": "葡文",
    "it": "意文",
    "ar": "阿拉伯文",
    "th": "泰文",
    "vi": "越南文",
    "id": "印尼文",
    "ms": "马来文",
    "tr": "土耳其文",
    "hi": "印地文",
    "pl": "波兰文",
    "nl": "荷兰文",
    "uk": "乌克兰文",
}

MAX_ALL_SUBS = 20

_CUE_RE = re.compile(
    r"((?:\d+:)?\d{2}:\d{2}[.,]\d{3})[ \t]+-->[ \t]+((?:\d+:)?\d{2}:\d{2}[.,]\d{3})[^\n]*\n(.*?)(?=\n\s*\n|\Z)",
    re.S,
)
_EXTINF_RE = re.compile(r"#EXTINF:\s*([\d.]+)")


def _lang_key(lang: str) -> str:
    return (lang or "").strip().lower().replace("_", "-")


def best_zh_sub(langs: Iterable[str]) -> str | None:
    """Return the highest-priority Chinese subtitle key from ``langs``."""
    by_key = {_lang_key(lang): lang for lang in langs if isinstance(lang, str)}
    return next((by_key[code] for code in SUB_ZH if code in by_key), None)


def sub_name(lang: str, *, auto: bool = False) -> str:
    base = _lang_key(lang[:-5] if lang.endswith("-orig") else lang)
    label = SUB_NAMES.get(base) or SUB_NAMES.get(base.split("-")[0]) or lang
    return label + ("(自动)" if auto else "")


def orig_lang(info: dict[str, Any]) -> str:
    """Return the video's primary spoken language code, or ``""`` if ambiguous."""
    lang = info.get("language")
    if not lang:
        marked = [
            fmt
            for fmt in (info.get("formats") or [])
            if isinstance(fmt, dict) and fmt.get("language")
        ]
        top_pref = max((fmt.get("language_preference") or -1 for fmt in marked), default=-1)
        candidates = {
            _lang_key(str(fmt["language"])).split("-")[0]
            for fmt in marked
            if (fmt.get("language_preference") or -1) == top_pref
        }
        lang = candidates.pop() if len(candidates) == 1 else ""
    return _lang_key(str(lang or "")).split("-")[0]


def pick_subtitles(info: dict[str, Any], mode: str = "zh_orig") -> tuple[list[str], list[str]]:
    """Select ``(manual_langs, auto_langs)`` according to ``mode``."""
    subs = {
        k: v
        for k, v in (info.get("subtitles") or {}).items()
        if k not in ("danmaku", "live_chat")
    }
    auto = info.get("automatic_captions") or {}
    zh = best_zh_sub(subs)
    orig = orig_lang(info)

    if mode == "all":
        first = [
            zh,
            next((x for x in subs if _lang_key(x).split("-")[0] == orig), None) if orig else None,
            next((x for x in subs if _lang_key(x).split("-")[0] == "en"), None),
        ]
        ordered = list(dict.fromkeys([x for x in first if x] + list(subs)))
        return ordered[:MAX_ALL_SUBS], []

    human: list[str] = []
    autos: list[str] = []
    if zh:
        human.append(zh)
    else:
        auto_zh = best_zh_sub(auto)
        if auto_zh:
            autos.append(auto_zh)

    if (mode == "zh_orig" or not (human or autos)) and orig and orig != "zh":
        orig_exact = next((lang for lang in subs if _lang_key(lang) == orig), None)
        orig_match = orig_exact or next(
            (lang for lang in subs if _lang_key(lang).split("-")[0] == orig), None
        )
        if orig_match:
            human.append(orig_match)
        else:
            auto_orig = next(
                (lang for lang in (f"{orig}-orig", orig) if lang in auto), None
            )
            if auto_orig:
                autos.append(auto_orig)

    if not (human or autos) and subs:
        human.append(next(iter(subs)))
    return human, autos


def _to_seconds(stamp: str) -> float:
    norm = ("0:" + stamp if stamp.count(":") == 1 else stamp).replace(",", ".")
    hours, minutes, seconds = norm.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _format_srt_stamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def parse_hls_discontinuity_vtt(
    playlist: str,
    fetch: Callable[[str], str],
    *,
    offset: bool = True,
    max_workers: int = 6,
) -> str | None:
    """Assemble a segmented HLS VTT subtitle playlist with discontinuities into SRT.

    Returns ``None`` when the playlist is a master playlist, encrypted, lacks
    ``#EXT-X-DISCONTINUITY``, carries explicit ``X-TIMESTAMP-MAP`` headers, or
    yields no valid cues — letting callers fall back to yt-dlp's native flow.
    """
    if not playlist or "#EXT-X-STREAM-INF" in playlist:
        return None
    stripped = playlist.replace("#EXT-X-DISCONTINUITY-SEQUENCE", "")
    if "#EXT-X-DISCONTINUITY" not in stripped:
        return None

    elapsed = 0.0
    base = 0.0
    duration = 0.0
    segments: list[tuple[str, float]] = []
    for raw_line in playlist.splitlines():
        line = raw_line.strip()
        if line.startswith("#EXTINF:"):
            match = _EXTINF_RE.match(line)
            if not match:
                return None
            duration = float(match.group(1))
        elif line == "#EXT-X-DISCONTINUITY":
            base = elapsed
        elif line.startswith("#EXT-X-KEY") and "METHOD=NONE" not in line:
            return None
        elif line and not line.startswith("#"):
            segments.append((line, base))
            elapsed += duration

    if not segments:
        return None

    workers = max(1, min(int(max_workers), len(segments)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        texts = list(pool.map(lambda seg: fetch(seg[0]), segments))

    if any("X-TIMESTAMP-MAP" in text for text in texts):
        return None

    cues: dict[tuple[float, float, str], None] = {}
    for text, (_uri, seg_base) in zip(texts, segments):
        norm = text.replace("\r\n", "\n").replace("\r", "\n")
        for start_raw, end_raw, raw_body in _CUE_RE.findall(norm):
            body = re.sub(r"</?(?!/?[ibu]>)[^>\n]*>", "", raw_body)
            body = html.unescape(body).replace("\xa0", " ").strip()
            start = _to_seconds(start_raw)
            end = _to_seconds(end_raw)
            if body and (end - start) > 0.01:
                shift = seg_base if offset else 0.0
                cues[(start + shift, end + shift, body)] = None

    if not cues:
        return None

    lines = [
        f"{idx}\n{_format_srt_stamp(start)} --> {_format_srt_stamp(end)}\n{body}\n\n"
        for idx, (start, end, body) in enumerate(sorted(cues), 1)
    ]
    return "".join(lines)
