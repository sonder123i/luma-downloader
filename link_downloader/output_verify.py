"""Bounded checks run in the existing cancellable worker before publication."""
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess


class MediaCheckFailed(Exception):
    """The local media did not pass the full demux integrity check."""


class MediaCheckUnavailable(Exception):
    """The trusted demux tool could not complete the check."""


DEMUXERS = {
    ".3gp": "mov,mp4,m4a,3gp,3g2,mj2",
    ".m4a": "mov,mp4,m4a,3gp,3g2,mj2",
    ".m4v": "mov,mp4,m4a,3gp,3g2,mj2",
    ".mov": "mov,mp4,m4a,3gp,3g2,mj2",
    ".mp4": "mov,mp4,m4a,3gp,3g2,mj2",
    ".mkv": "matroska,webm",
    ".webm": "matroska,webm",
    ".avi": "avi",
    ".flv": "flv",
    ".ts": "mpegts",
    ".wmv": "asf",
    ".ogv": "ogg",
    ".oga": "ogg",
    ".ogg": "ogg",
    ".opus": "ogg",
    ".mpeg": "mpeg",
    ".mpg": "mpeg",
    ".aac": "aac",
    ".flac": "flac",
    ".mp3": "mp3",
    ".wav": "wav",
}
DEMUX_BASE_TIMEOUT = 20.0
DEMUX_BYTES_PER_SECOND = 2 * 1024 * 1024
DEMUX_MAX_TIMEOUT = 600.0


def demux_timeout(size):
    """A bounded timeout that grows with the file size."""
    return min(DEMUX_MAX_TIMEOUT,
               DEMUX_BASE_TIMEOUT + max(0, int(size)) / DEMUX_BYTES_PER_SECOND)


def verify_demux(path, engine_dir, *, extension=None, timeout=None):
    """Fully demux one local media file before it is published.

    Only the fixed, local demuxers for supported media containers are allowed,
    with the file protocol whitelist and no network or playlist demuxer.  This
    proves the container and its audio/video packets can be read end to end;
    it does not prove a structurally complete short stream has every byte.
    """
    path = Path(path)
    suffix = (extension if extension is not None else path.suffix)
    suffix = str(suffix).lower()
    if suffix and not suffix.startswith("."):
        suffix = "." + suffix
    demuxer = DEMUXERS.get(suffix)
    if demuxer is None:
        raise MediaCheckUnavailable
    binary = Path(engine_dir) / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if not binary.is_file():
        raise MediaCheckUnavailable
    try:
        absolute = str(path.resolve(strict=True))
        size = path.stat().st_size
    except OSError:
        raise MediaCheckUnavailable from None
    limit = demux_timeout(size) if timeout is None else timeout
    command = [
        str(binary), "-nostdin", "-v", "error", "-xerror",
        "-abort_on", "empty_output", "-protocol_whitelist", "file",
        "-f", demuxer, "-i", absolute,
        "-map", "0:v?", "-map", "0:a?", "-c", "copy", "-f", "null", "-",
    ]
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise MediaCheckUnavailable from None
    try:
        code = process.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise MediaCheckUnavailable from None
    except BaseException:
        process.kill()
        process.wait()
        raise
    if code != 0:
        raise MediaCheckFailed


def check_duration(expected, duration, streams):
    """Check each measurable track against the source, not just the longest track."""
    if expected in (None, "", 0):
        return
    expected = float(expected)
    if not math.isfinite(expected) or expected <= 0 or abs(duration - expected) > 1:
        raise ValueError
    for stream in streams:
        if stream and stream.get("duration") not in (None, "N/A"):
            seconds = float(stream["duration"])
            if not math.isfinite(seconds) or seconds <= 0 or abs(seconds - expected) > 1:
                raise ValueError


def verify(path, engine_dir, *, audio=False, height=None, metadata=None):
    command = [str(engine_dir / "ffprobe.exe"), "-v", "error", "-protocol_whitelist", "file",
               "-show_entries", "format=format_name,duration:stream=codec_type,codec_name,width,height,avg_frame_rate,start_time,duration:stream_disposition=attached_pic",
               "-of", "json", str(path)]
    result = subprocess.run(command, capture_output=True, timeout=60, check=True)
    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError
    streams = data["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    sound = next((s for s in streams if s["codec_type"] == "audio"), None)
    if audio:
        if (not sound or video or sound.get("codec_name") != "mp3"
                or data["format"]["format_name"] != "mp3"):
            raise ValueError
        return
    if not video or min(video["width"], video["height"]) <= 0:
        raise ValueError
    container = set(data["format"]["format_name"].split(","))
    expected_formats = {
        ".mp4": "mp4", ".mov": "mov", ".m4v": "mp4", ".3gp": "3gp",
        ".mkv": "matroska", ".webm": "webm", ".avi": "avi", ".ts": "mpegts",
        ".flv": "flv", ".wmv": "asf", ".ogv": "ogg", ".mpeg": "mpeg", ".mpg": "mpeg",
    }
    if expected_formats.get(path.suffix.lower()) not in container:
        raise ValueError
    fps = video.get("avg_frame_rate")
    if fps and fps != "0/0" and Fraction(fps) <= 0:
        raise ValueError
    if height and video["height"] != height:
        raise ValueError
    info = metadata or {}
    if not sound and (info.get("acodec") not in (None, "none") or any(
            f.get("acodec") not in (None, "none") for f in info.get("requested_formats") or [])):
        raise ValueError
    expected = info.get("duration")
    if not info.get("is_live"):
        check_duration(expected, duration, (video, sound))
    if sound:
        for key in ("start_time", "duration"):
            if all(s.get(key) not in (None, "N/A") for s in (video, sound)):
                if abs(float(video[key])-float(sound[key])) > 2:
                    raise ValueError
