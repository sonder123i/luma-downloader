"""Public codec choices shared by metadata, the task store and the worker."""
import math
import re
from .output_plan import stem

CODECS = {
    "h264": ("H.264", r"^(?:avc[13]?|h264)"),
    "hevc": ("H.265", r"^(?:hev1|hvc1|hevc|h265|dvhe|dvh1)"),
    "av1": ("AV1", r"^(?:av01|av1)"),
    "vp9": ("VP9", r"^(?:vp09|vp9)"),
}


def available(formats):
    result = {}
    for fmt in formats:
        if fmt.get("has_drm"):
            continue
        for key, (_, pattern) in CODECS.items():
            if re.match(pattern, str(fmt.get("vcodec")), re.I):
                for height in ("auto", str(fmt.get("height"))):
                    choices = result.setdefault(height, [])
                    if key not in choices:
                        choices.append(key)
                break
    return result


def selector(key, constraint):
    if key is not None:
        if not isinstance(key, str) or key not in CODECS:
            raise ValueError("编码选择无效。")
        constraint += f"[vcodec~='(?i){CODECS[key][1]}']"
    return f"bv*{constraint}+ba/bv*{constraint}"


def codec_rank(fmt):
    """Lower is more compatible: H.264 first, then H.265/VP9, then AV1."""
    value = str(fmt.get("vcodec") or "")
    for index, key in enumerate(("h264", "hevc", "vp9", "av1")):
        if re.match(CODECS[key][1], value, re.I):
            return index
    return len(CODECS)


def _pos_num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value) if math.isfinite(value) and value > 0 else 0.0


def preference_key(fmt):
    """Total ascending key (last/max wins) keeping H.264 default preference.

    Uses only structural media fields (height, codec rank, fps, area, tbr,
    scalar format_id); never reads URLs, headers or signed parameters.
    """
    if not isinstance(fmt, dict):
        return (0.0, -len(CODECS), 0.0, 0.0, 0.0, "")
    height = _pos_num(fmt.get("height"))
    fps = _pos_num(fmt.get("fps"))
    width = _pos_num(fmt.get("width"))
    tbr = _pos_num(fmt.get("tbr"))
    raw_id = fmt.get("format_id")
    fid = str(raw_id) if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) else ""
    return (height, -codec_rank(fmt), fps, width * height, tbr, fid)


def bili_preview(info):
    return str(info.get("extractor_key") or info.get("extractor")).lower() == "bilibili"


def merge_audio(formats, *, bili_default):
    """Use yt-dlp's sorted best audio, avoiding DRC and preferring AAC over Dolby on Bili."""
    sounds = [f for f in formats if isinstance(f, dict) and not f.get("has_drm")
              and f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    if not sounds:
        return None
    non_drc = [f for f in sounds if "drc" not in str(f.get("format_id") or "").lower()]
    if non_drc:
        sounds = non_drc
    best = sounds[-1]
    if not bili_default or str(best["acodec"]).lower() not in ("ac3", "ac-3", "ec-3", "eac3", "e-ac-3"):
        return best

    # Never replace a dub, commentary or accessibility track with a different mix.
    group = ("language", "language_preference", "role", "format_note", "audio_description",
             "is_dubbed", "is_commentary", "accessibility", "preference")
    for candidate in reversed(sounds[:-1]):
        if (re.fullmatch(r"(?:aac|mp4a\.40)(?:\.\d+)?", str(candidate["acodec"]), re.I)
                and all(candidate.get(k) == best.get(k) for k in group)):
            return candidate
    return best


def h264_preferred(engine, constraint):
    """Callable selector: keep the highest height, prefer H.264 within it.

    yt-dlp orders formats by codec preference (AV1 > VP9 > H.265 > H.264), so
    the plain selector would silently pick AV1/H.265 for a site that offers
    several codecs at the same tier.  This selector ranks by height first and
    then puts H.264 last within that height (yt-dlp picks the last match), so
    the resolution is never lowered to find H.264 and other codecs still win
    when they are the only ones at that height.
    """
    choose = engine.build_format_selector(f"bv*{constraint}+ba/bv*{constraint}")

    def select(ctx):
        formats = list(ctx.get("formats") or [])
        videos = [f for f in formats if f.get("vcodec") != "none" and not f.get("has_drm")]
        sounds = [f for f in formats if f.get("vcodec") == "none" and not f.get("has_drm")]

        videos.sort(key=preference_key)
        if not videos:
            return
        preferred = merge_audio(sounds, bili_default=True)
        if preferred is not None and preferred is not sounds[-1]:
            sounds = [s for s in sounds if s is not preferred] + [preferred]
        yield from choose(dict(ctx, formats=videos + sounds))

    return select


def numbered(entry, row, directory):
    part = "page" in row and "index" not in row
    number = row["page" if part else "index"]
    prefix = ("P" if part else "") + str(number).zfill(3)
    return stem(f"{prefix} {entry['title'][:32]} - {row['title']}", directory=directory)
