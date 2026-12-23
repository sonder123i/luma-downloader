"""Validation and yt-dlp range helpers for single-video clip downloads.

The parse result never adjusts a range: invalid text, an unknown duration and
an end past the video are all rejected with a fixed Chinese message.  The
worker also re-validates inside the native ``download_ranges`` callback, so a
metadata refresh at download time cannot silently turn the request into a full
file.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

# A bound on both the user input and any metadata duration.  It keeps a
# corrupt or hostile value from being turned into an unbounded FFmpeg seek.
MAX_DURATION_MS = 24 * 60 * 60 * 1000

INVALID_TIME = "片段时间格式不对，请输入秒数或 HH:MM:SS[.mmm]。"
TIME_TOO_LARGE = "片段时间超出允许范围（最长 24 小时）。"
EMPTY_TIME = "请填写片段的开始时间和结束时间。"
END_NOT_AFTER_START = "片段结束时间必须晚于开始时间。"
END_BEYOND_DURATION = "片段结束时间超过视频时长。"
UNKNOWN_DURATION = "这条视频的时长未知，无法下载片段。"
LIVE_NOT_SUPPORTED = "直播视频不支持下载片段。"
BAD_RANGE = "片段区间无效，请重新填写起止时间。"
NO_RANGE_PROTOCOL = "该视频的格式不支持片段下载。"
FFMPEG_FAILED = "片段裁剪失败，请重试或选择其他清晰度。"
OUTPUT_MISSING = "片段下载没有生成完整的视频文件。"
OUTPUT_WRONG_DURATION = "片段文件时长与所选区间不符，请重试。"
RANGE_NOT_APPLIED = "片段区间没有真正生效，已放弃这次结果。"

# The finished container may differ from the requested interval by at most two
# frames plus AAC padding.  The window grows only very slowly with the
# interval, and a fixed ceiling keeps a long range from accepting minutes of
# surplus (a whole source file, or a half-finished one).
FRAME_TOLERANCE_S = 0.25
RELATIVE_TOLERANCE = 0.002
MAX_TOLERANCE_S = 1.5

_DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]{1,3})?")
_CLOCK = re.compile(r"([0-9]{1,3}):([0-5][0-9]):([0-5][0-9])(?:\.([0-9]{1,3}))?")


class ClipError(ValueError):
    """A fixed, user-facing Chinese message; never carries a source URL."""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def parse_time_ms(text):
    """Parse ``seconds`` (up to 3 decimals) or ``HH:MM:SS[.mmm]`` to ms.

    Nothing is rounded, clamped or guessed: text that is not one of the two
    accepted forms is refused outright.
    """
    if not isinstance(text, str):
        raise ClipError(INVALID_TIME)
    value = text.strip()
    if not value:
        raise ClipError(INVALID_TIME)
    if _DECIMAL.fullmatch(value):
        whole, dot, fraction = value.partition(".")
        ms = int(whole) * 1000
        if dot:
            ms += int(fraction.ljust(3, "0"))
    else:
        match = _CLOCK.fullmatch(value)
        if match is None:
            raise ClipError(INVALID_TIME)
        hours, minutes, seconds, fraction = match.groups()
        ms = (int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000
        if fraction:
            ms += int(fraction.ljust(3, "0"))
    if ms > MAX_DURATION_MS:
        raise ClipError(TIME_TOO_LARGE)
    return ms


def parse_range(start_text, end_text, duration_ms=None):
    """Parse the two UI fields, with no rounding, clamping or auto-correction."""
    if not isinstance(start_text, str) or not isinstance(end_text, str) \
            or not start_text.strip() or not end_text.strip():
        raise ClipError(EMPTY_TIME)
    start = parse_time_ms(start_text)
    end = parse_time_ms(end_text)
    if end <= start:
        raise ClipError(END_NOT_AFTER_START)
    if duration_ms is not None:
        validate_against_duration({"start_ms": start, "end_ms": end}, duration_ms)
    return {"start_ms": start, "end_ms": end}


def validate_clip_range(value):
    """Validate a queue/worker ``clip_range`` record without changing it."""
    if not isinstance(value, dict):
        raise ClipError(BAD_RANGE)
    start, end = value.get("start_ms"), value.get("end_ms")
    if not _is_int(start) or not _is_int(end):
        raise ClipError(BAD_RANGE)
    if start < 0 or end <= start or end > MAX_DURATION_MS:
        raise ClipError(BAD_RANGE)
    return {"start_ms": start, "end_ms": end}


def duration_from_request(value):
    """Request and restored entry durations are already integer milliseconds."""
    if _is_int(value) and 0 < value <= MAX_DURATION_MS:
        return value
    return None


def info_duration_ms(info):
    """Return an integer ms duration only when it is known, finite and positive.

    A live stream has no stable length, so it never carries a trusted
    duration even when the extractor reports one.
    """
    if not isinstance(info, dict) or info.get("is_live"):
        return None
    raw = info.get("duration")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        seconds = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(seconds) or not 0 < seconds <= MAX_DURATION_MS / 1000:
        return None
    return duration_from_request(round(seconds * 1000))


def validate_against_duration(clip_range, duration_ms):
    """Reject an end past the real duration; never clamp it down."""
    if duration_from_request(duration_ms) is None:
        raise ClipError(UNKNOWN_DURATION)
    if clip_range["end_ms"] > duration_ms:
        raise ClipError(END_BEYOND_DURATION)


def native_ranges(clip_range, on_section=None):
    """Build yt-dlp's single-section callback, re-checking the live metadata.

    yt-dlp calls this once per format when it processes the refreshed info
    dict.  Raising here stops a stale range from becoming a full-length
    download, and it needs no second extraction pass.  ``on_section`` observes
    each section that was actually handed to yt-dlp.
    """
    range_ = validate_clip_range(clip_range)
    start = range_["start_ms"] / 1000.0
    end = range_["end_ms"] / 1000.0
    from yt_dlp.utils import download_range_func

    sections = download_range_func(None, [(start, end)])

    def ranges(info_dict, ydl=None):
        if info_dict.get("is_live"):
            raise ClipError(LIVE_NOT_SUPPORTED)
        validate_against_duration(range_, info_duration_ms(info_dict))
        # yt-dlp's own helper yields exactly one section for one range.
        for section in sections(info_dict, ydl):
            if on_section is not None:
                on_section(section)
            yield section

    return ranges


def _ms_label(ms):
    hours, rest = divmod(ms, 3600 * 1000)
    minutes, rest = divmod(rest, 60 * 1000)
    seconds, milliseconds = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def file_label(clip_range, *, precise=False):
    """A Windows-safe, URL-independent marker for the completed file name.

    When ``precise`` is True, appends ``-precise`` so frame-accurate re-encodes
    never collide with or falsely match a fast stream-copy clip of the same range.
    """
    range_ = validate_clip_range(clip_range)
    suffix = "-precise" if precise else ""
    return f"clip-{range_['start_ms']:08d}-{range_['end_ms']:08d}{suffix}"


def name_label(clip_range, *, precise=False):
    """A readable marker for the task name (task names are not file paths)."""
    range_ = validate_clip_range(clip_range)
    suffix = " 精确" if precise else ""
    return f"片段 {_ms_label(range_['start_ms'])}–{_ms_label(range_['end_ms'])}{suffix}"


def clip_error(error):
    """Fixed Chinese errors for a failed section download or FFmpeg run."""
    message = str(error).lower()
    if "cannot be partially downloaded" in message:
        return NO_RANGE_PROTOCOL
    return FFMPEG_FAILED


def require_applied(clip_range, applied, required=False):
    """Confirm yt-dlp asked for exactly the requested interval.

    ``applied`` collects each section the native callback actually yielded.
    A live yt-dlp engine must yield exactly one matching section; when
    ``required`` is set an empty list is refused because the section path was
    never consulted, so the download cannot be assumed to be a clip.
    """
    range_ = validate_clip_range(clip_range)
    if not applied:
        if required:
            raise ClipError(RANGE_NOT_APPLIED)
        return
    if len(applied) != 1:
        raise ClipError(RANGE_NOT_APPLIED)
    section = applied[0]
    if not isinstance(section, dict):
        raise ClipError(RANGE_NOT_APPLIED)
    try:
        start_s, end_s = float(section["start_time"]), float(section["end_time"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ClipError(RANGE_NOT_APPLIED) from None
    if not (math.isfinite(start_s) and math.isfinite(end_s)):
        raise ClipError(RANGE_NOT_APPLIED)
    if abs(start_s - range_["start_ms"] / 1000.0) > 0.001 \
            or abs(end_s - range_["end_ms"] / 1000.0) > 0.001:
        raise ClipError(RANGE_NOT_APPLIED)


def output_tolerance_s(expected_s):
    """Allowed container deviation for a segment of ``expected_s`` seconds.

    Frames and AAC padding make a fixed window unavoidable for short clips,
    but the window must stay narrow for long intervals: one extra second on a
    20-minute segment is tolerable, five extra minutes are not.
    """
    return min(MAX_TOLERANCE_S, max(FRAME_TOLERANCE_S, expected_s * RELATIVE_TOLERANCE))


def verify_output(path, clip_range, engine_dir, source_duration_ms=None):
    """Check the finished file with the locked ffprobe before publishing it."""
    range_ = validate_clip_range(clip_range)
    ffprobe = Path(engine_dir) / "ffprobe.exe"
    command = [str(ffprobe), "-v", "error", "-show_entries",
               "format=duration:stream=codec_type", "-of", "json", str(path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=60)
        if result.returncode:
            raise ClipError(OUTPUT_MISSING)
        probe = json.loads(result.stdout)
        streams = probe.get("streams") or []
        if not any(stream.get("codec_type") == "video" for stream in streams):
            raise ClipError(OUTPUT_MISSING)
        duration = float(probe["format"]["duration"])
    except ClipError:
        raise
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        raise ClipError(OUTPUT_MISSING) from None
    if not math.isfinite(duration) or duration <= 0:
        raise ClipError(OUTPUT_MISSING)
    expected = (range_["end_ms"] - range_["start_ms"]) / 1000.0
    tolerance = output_tolerance_s(expected)
    if abs(duration - expected) > tolerance:
        raise ClipError(OUTPUT_WRONG_DURATION)
    # A whole source file is never an acceptable clip: when the requested
    # interval is clearly shorter than the video, an output that matches the
    # full source length must be refused even if it sits inside the window.
    if source_duration_ms is not None:
        source_s = source_duration_ms / 1000.0
        if source_s - expected > tolerance and abs(duration - source_s) <= tolerance:
            raise ClipError(OUTPUT_WRONG_DURATION)
