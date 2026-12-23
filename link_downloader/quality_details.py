"""Sanitised, bounded per-quality details for the B04 result card.

Only small numbers and labels from fixed whitelists leave this module. URLs,
signatures, raw format ids/strings and arbitrary codec text never cross this
boundary, so a metadata frame is safe to cache, log and display. Everything
here is derived from an already parsed info dict: no network, no IO.
"""
from __future__ import annotations

import re

from . import source_choice, video_output

from .preview_worker import size_estimates

# Avoid a circular import: preview_worker emits these details lazily in
# deliver(), while this module only reuses its existing size estimates.

# Raw yt-dlp tokens -> stable display labels. Anything unlisted is unknown.
_CODEC_LABELS = {
    "h264": "H.264", "avc1": "H.264", "avc": "H.264", "x264": "H.264",
    "vp9": "VP9", "vp8": "VP8", "av1": "AV1", "av01": "AV1",
    "hevc": "H.265", "h265": "H.265",
    "aac": "AAC", "mp4a": "AAC", "opus": "Opus", "vorbis": "Vorbis",
    "mp3": "MP3", "flac": "FLAC", "alac": "ALAC",
    "ac3": "AC-3", "ac-3": "AC-3", "eac3": "E-AC-3", "ec-3": "E-AC-3", "dts": "DTS",
}
_CONTAINER_LABELS = {
    "mp4": "MP4", "m4v": "MP4", "webm": "WebM", "mkv": "MKV",
    "mov": "MOV", "flv": "FLV", "ts": "TS", "m4a": "M4A",
    "ogg": "OGG", "wav": "WAV",
}

SIZE_UNKNOWN = 0
SIZE_ESTIMATED = 1
SIZE_EXACT = 2

_MAX_DIMENSION = 8192
_MAX_FPS = 240
_RANGES = ("SDR", "HDR", "HDR10", "HDR10+", "HDR12", "HDR (PQ)", "HLG", "杜比视界")
_MAX_SIZE = 2**60  # matches preview_worker.size_estimates

# Bilibili tier names ("display_desc"/"new_description") are the only strings
# accepted as a tier label; anything else (URLs, HTML, raw format strings or
# other sites' format notes) is dropped.
_TIER_PATTERN = re.compile(
    r"(?:[0-9]{1,4}P(?:\+(?: ?(?:超高清|高清|准高清|标清|流畅|高码率|60帧|高帧率|蓝光))*|(?: ?(?:超高清|高清|准高清|标清|流畅|高码率|60帧|高帧率|蓝光))+)"
    r"|[48]K ?(?:超高清|高清|高码率|60帧|高帧率|蓝光))"
    r"|HDR ?真彩"
    r"|杜比视界"
)
_TIER_MAX = 24
LOCKED_REASONS = ("需要大会员账号", "登录后可用", "需要大会员或登录后可用")
_AUDIO_LIMIT = 8
_AUDIO_ID = re.compile(r"[0-9]{1,12}")


def tier_label(value):
    """Return a whitelisted Bilibili tier name, or ``""`` for anything else."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if not text or len(text) > _TIER_MAX or _TIER_PATTERN.fullmatch(text) is None:
        return ""
    return text


def size_text(size):
    """Decimal size text used by the audio list (e.g. ``7.1 MB`` / ``677 KB``)."""
    if type(size) is not int or not 0 < size < _MAX_SIZE:
        return ""
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    if size >= 1000:
        return f"{round(size / 1000)} KB"
    return f"{size} B"


def mp3_stream():
    """The fixed "convert to MP3" row shown beside the standalone audio rows."""
    return {"format_id": "", "codec": "MP3", "container": "MP3", "kbps": 0,
            "size_kind": SIZE_UNKNOWN, "size_bytes": 0,
            "label": "仅音频 · 转为 MP3"}


def sanitize_locked(rows):
    """Keep only whitelisted locked-tier rows (label + fixed reason)."""
    if not isinstance(rows, (list, tuple)):
        return []
    cleaned, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = tier_label(row.get("label"))
        reason = row.get("reason")
        if not label or reason not in LOCKED_REASONS or label in seen:
            continue
        seen.add(label)
        cleaned.append({"label": label, "reason": reason})
        if len(cleaned) >= _AUDIO_LIMIT:
            break
    return cleaned


# Matches native_audio.extract()'s output-extension mapping without promising
# an extension before the downloaded stream is probed by ffprobe.
_EXTRACTED_AUDIO_EXT = {
    "AAC": "M4A",
    "ALAC": "M4A",
    "Opus": "OPUS",
    "MP3": "MP3",
    "FLAC": "FLAC",
    "Vorbis": "OGG",
}


def _audio_label(codec, kbps, container, size, kind):
    parts = ["仅音频", codec]
    if kbps:
        parts.append(f"{kbps} kbps")
    expected = _EXTRACTED_AUDIO_EXT.get(codec, "MKA")
    if not container:
        parts.append(f"预计 {expected}")
    elif container.upper() == expected:
        parts.append(container)
    else:
        parts.append(f"源 {container} → 预计 {expected}")
    if size:
        parts.append(("约 " if kind == SIZE_ESTIMATED else "") + size_text(size))
    return " · ".join(parts)


def sanitize_audio(rows):
    """Keep only whitelisted standalone-audio rows; the label is rebuilt here."""
    if not isinstance(rows, (list, tuple)):
        return []
    cleaned, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        format_id = row.get("format_id")
        if not isinstance(format_id, str) or _AUDIO_ID.fullmatch(format_id) is None:
            continue
        codec = row.get("codec") if row.get("codec") in _CODEC_LABELS.values() else ""
        if not codec:
            continue
        container = row.get("container") if row.get("container") in _CONTAINER_LABELS.values() else ""
        kbps = _bounded_int(row.get("kbps"), 10_000_000)
        size = row.get("size_bytes")
        size = size if type(size) is int and 0 < size < _MAX_SIZE else 0
        kind = row.get("size_kind")
        if type(kind) is not int or kind not in (SIZE_UNKNOWN, SIZE_ESTIMATED, SIZE_EXACT) or not size:
            kind = SIZE_ESTIMATED if size else SIZE_UNKNOWN
        key = (format_id, codec, kbps)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"format_id": format_id, "codec": codec, "container": container,
                        "kbps": kbps, "size_kind": kind, "size_bytes": size,
                        "label": _audio_label(codec, kbps, container, size, kind)})
        if len(cleaned) >= _AUDIO_LIMIT:
            break
    return cleaned


def _display_kbps(fmt, duration, *, audio=False):
    """Displayed bitrate: the declared stream bandwidth first, then size/duration.

    Bilibili publishes the stream bandwidth (``tbr``/``abr``) separately from
    the file size; showing that declared figure matches the site and avoids a
    size/duration rounding drift.
    """
    if audio:
        for key in ("abr", "tbr"):
            value = source_choice.number(fmt.get(key))
            if value and _bounded_float(value, 10_000_000):
                return round(value)
    else:
        value = source_choice.number(fmt.get("tbr"))
        if value and _bounded_float(value, 10_000_000):
            return round(value)
    rate = source_choice.bitrate(fmt, duration)
    return round(rate) if _bounded_float(rate, 10_000_000) else 0


def build_audio(info):
    """Whitelisted standalone audio streams, highest bitrate first, deduplicated.

    Only numeric yt-dlp format ids, fixed codec/container labels, bounded
    bitrate/size numbers and a label rebuilt from them leave this module.
    URLs, headers, signatures and arbitrary format strings never do.
    """
    if not isinstance(info, dict) or info.get("is_live"):
        return []
    formats = info.get("formats") or [info]
    if not isinstance(formats, (list, tuple)):
        return []
    duration = source_choice.number(info.get("duration"))
    rows = []
    for fmt in formats:
        if not isinstance(fmt, dict) or fmt.get("has_drm") or fmt.get("vcodec") != "none":
            continue
        if fmt.get("acodec") in (None, "none"):
            continue
        format_id = fmt.get("format_id")
        if not isinstance(format_id, str) or _AUDIO_ID.fullmatch(format_id) is None:
            continue
        codec = _label(fmt.get("acodec"), _CODEC_LABELS)
        if not codec:
            continue
        container = _label(fmt.get("ext"), _CONTAINER_LABELS)
        kbps = _display_kbps(fmt, duration, audio=True)
        exact = _exact_source(fmt)
        size = fmt.get("filesize")
        if type(size) is not int or not 0 < size < _MAX_SIZE:
            size = fmt.get("filesize_approx")
        if type(size) is not int or not 0 < size < _MAX_SIZE:
            size = 0
        kind = SIZE_EXACT if exact and size else SIZE_ESTIMATED if size else SIZE_UNKNOWN
        rows.append({"format_id": format_id, "codec": codec, "container": container,
                     "kbps": kbps, "size_kind": kind, "size_bytes": size,
                     "label": _audio_label(codec, kbps, container, size, kind)})
    rows.sort(key=lambda r: (-r["kbps"], r["codec"], r["container"], r["format_id"]))
    cleaned, seen = [], set()
    for row in rows:
        key = (row["codec"], row["container"], row["kbps"])
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(row)
        if len(cleaned) >= _AUDIO_LIMIT:
            break
    return cleaned


def _label(value, labels):
    if not isinstance(value, str):
        return ""
    if len(value) > 64:
        return ""
    token = value.strip().lower()
    if labels is _CODEC_LABELS:
        if re.fullmatch(r"avc[13][.][0-9a-f]{6}", token):
            return "H.264"
        if re.fullmatch(r"mp4a[.]40[.](2|5|29)", token):
            return "AAC"
        if re.fullmatch(r"(vp09|av01|hvc1|hev1)(?:[.][a-z0-9]{1,8}){2,10}", token):
            return {"vp09": "VP9", "av01": "AV1"}.get(token.split(".")[0], "H.265")
    if token in labels:
        return labels[token]
    return value if value in labels.values() else ""


def _bounded_int(value, high, low=1):
    return value if type(value) is int and low <= value <= high else 0


def _bounded_float(value, high, low=1.0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    if not low <= value <= high:
        return 0.0
    number = round(float(value), 2)
    return number if low <= number <= high else 0.0


def _quality_key(value):
    if value == "auto":
        return "auto"
    if type(value) is int and 1 <= value <= _MAX_DIMENSION:
        return str(value)
    if isinstance(value, str) and len(value) <= 4 and value.isascii() and value.isdigit():
        number = int(value)
        if 1 <= number <= _MAX_DIMENSION:
            return str(number)
    return ""


def _exact_source(fmt):
    """A direct, complete single file with a known integer source byte count."""
    size = fmt.get("filesize")
    return (type(size) is int and 0 < size < _MAX_SIZE and not fmt.get("fragments")
            and fmt.get("protocol") in (None, "http", "https"))


def sanitize(details):
    """Keep only bounded numbers and whitelist labels; drop everything else.

    Cached or hand-built metadata must never be able to smuggle a URL, a raw
    format string or a signature onto the card. Unknown fields are omitted.
    """
    if not isinstance(details, dict):
        return {}
    cleaned = {}
    for raw_key, raw in details.items():
        key = _quality_key(raw_key)
        if not key or not isinstance(raw, dict):
            continue
        fields = {}
        width = _bounded_int(raw.get("width"), _MAX_DIMENSION)
        if width:
            fields["width"] = width
        height = _bounded_int(raw.get("height"), _MAX_DIMENSION)
        if height:
            fields["height"] = height
        fps = _bounded_float(raw.get("fps"), _MAX_FPS)
        if fps:
            fields["fps"] = fps
        rate = _bounded_int(raw.get("kbps"), 10_000_000)
        if rate:
            fields["kbps"] = rate
        if raw.get("range") in _RANGES:
            fields["range"] = raw["range"]
        video = _label(raw.get("vcodec"), _CODEC_LABELS)
        if video:
            fields["vcodec"] = video
        audio_codec = _label(raw.get("acodec"), _CODEC_LABELS)
        if audio_codec:
            fields["acodec"] = audio_codec
        container = _label(raw.get("container"), _CONTAINER_LABELS)
        if container:
            fields["container"] = container
        tier = tier_label(raw.get("tier"))
        if tier:
            fields["tier"] = tier
        fields["audio"] = int(raw.get("audio") == 1)
        fields["silent"] = int(raw.get("silent") == 1 and not fields["audio"])
        fields["merged"] = 1 if raw.get("merged") else 0
        kind = raw.get("size_kind")
        fields["size_kind"] = kind if type(kind) is int and kind in (SIZE_UNKNOWN, SIZE_ESTIMATED, SIZE_EXACT) else SIZE_UNKNOWN
        cleaned[key] = fields
    return cleaned


def _codec_rank(fmt):
    """Lower is better: H.264 first, then H.265/VP9, then AV1.

    yt-dlp orders formats by codec preference, so without this rule the last
    (AV1/HEVC) entry of a height silently replaces the H.264 one and the
    card would advertise a codec the user never asked for.
    """
    codec = str(fmt.get("vcodec") or "").lower()
    if re.match(r"^(?:avc[13]?|h264)", codec):
        return 0
    if re.match(r"^(?:hev1|hvc1|hevc|h265|dvhe|dvh1)", codec):
        return 1
    if re.match(r"^(?:vp09|vp9)", codec):
        return 2
    if re.match(r"^(?:av01|av1)", codec):
        return 3
    return 4


def build(info):
    """Derive sanitised details for every offered quality of an info dict.

    One entry per height is kept.  When several codecs offer the same height
    the H.264 one wins (see :func:`_codec_rank`), so the advertised codec and
    the default download candidate stay the widely compatible one; the other
    codecs remain reachable through the explicit codec list.

    DRM and live candidates are excluded.
    """
    if not isinstance(info, dict) or info.get("is_live"):
        return {}
    formats = info.get("formats") or [info]
    if not isinstance(formats, (list, tuple)):
        return {}
    sizes = size_estimates(info)

    audio = video_output.merge_audio(formats, bili_default=video_output.bili_preview(info))

    chosen = {}
    for fmt in formats:
        if not isinstance(fmt, dict) or fmt.get("has_drm"):
            continue
        if fmt.get("vcodec") == "none":
            continue
        height = fmt.get("height")
        if type(height) is not int or not 0 < height <= _MAX_DIMENSION:
            continue
        key = str(height)
        current = chosen.get(key)
        # Reuse video_output.preference_key so preview and h264_preferred share
        # one deterministic order independent of input list ordering.
        if current is None or video_output.preference_key(fmt) > video_output.preference_key(current[0]):
            chosen[key] = (fmt, height, audio)

    details = {}
    for key, (fmt, height, separate_audio) in chosen.items():
        own_audio = fmt.get("acodec") not in (None, "none")
        merged = fmt.get("acodec") == "none" and separate_audio is not None
        has_audio = own_audio or merged
        codec = fmt.get("acodec") if own_audio else (separate_audio["acodec"] if merged else None)
        exact = _exact_source(fmt) and not merged
        has_size = sizes.get(key) is not None
        kind = SIZE_EXACT if exact and has_size else SIZE_ESTIMATED if has_size else SIZE_UNKNOWN

        fields = {}
        width = _bounded_int(fmt.get("width"), _MAX_DIMENSION)
        if width:
            fields["width"] = width
        fields["height"] = _bounded_int(height, _MAX_DIMENSION)
        fps = _bounded_float(fmt.get("fps"), _MAX_FPS)
        if fps:
            fields["fps"] = fps
        rate = _display_kbps(fmt, source_choice.number(info.get("duration")))
        if rate:
            fields["kbps"] = rate
        dynamic = source_choice.dynamic(fmt)
        if dynamic in _RANGES:
            fields["range"] = dynamic
        video = _label(fmt.get("vcodec"), _CODEC_LABELS)
        if video:
            fields["vcodec"] = video
        codec_label = _label(codec, _CODEC_LABELS)
        if codec_label:
            fields["acodec"] = codec_label
        container = _label(fmt.get("ext"), _CONTAINER_LABELS)
        if container:
            fields["container"] = container
        tier = tier_label(fmt.get("format") or fmt.get("format_note"))
        if tier:
            fields["tier"] = tier
        fields["audio"] = int(has_audio)
        fields["silent"] = int(fmt.get("acodec") == "none" and not merged)
        fields["merged"] = 1 if merged else 0
        fields["size_kind"] = kind
        details[key] = fields
    if details:
        best = max(details, key=lambda k: int(k))
        details["auto"] = dict(details[best])
    return details


def common_choices(rows):
    """Only advertise options verified for every selected episode."""
    selections = [row["qualities"] for row in rows if row.get("qualityState") == "ready"]
    if not selections or len(selections) != len(rows):
        return [{"value": -1, "label": "逐集自动最佳"}]
    if len(selections) == 1:
        return selections[0]
    by_height = [{q["value"]: q for q in opts} for opts in selections]
    choices = []
    for value, first in by_height[0].items():
        if all(value in opts for opts in by_height):
            codecs = [c for c in first.get("codecs", [])
                      if all(c in opts[value].get("codecs", []) for opts in by_height)]
            choices.append(dict(value=value, codecs=codecs, label=first["label"]))
    return choices
