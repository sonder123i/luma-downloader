"""FFmpeg post-processing progress and ETA helper.

Injects ``-progress <temp>`` into yt-dlp's ``FFmpegPostProcessor`` so long
merges and conversions report percentage and remaining time instead of an
indeterminate message.  Command arguments, output files and error handling
remain untouched.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
import time

TAIL = 0.2
_FASTSTART = (".mp4", ".m4a", ".mov", ".m4v")
_PROGRESS_RE = {
    "out_time_us": re.compile(r"(?m)^out_time_us=(\d+)\s*$"),
    "total_size": re.compile(r"(?m)^total_size=(\d+)\s*$"),
}


class Eta:
    """Estimate remaining seconds from progress updates after a short warm-up."""

    def __init__(self, now=time.monotonic):
        self._now = now
        self._t0 = None
        self._end = None
        self._f0 = 0.0
        self.fraction = 0.0

    def update(self, value: float) -> int | None:
        now = self._now()
        if value > self.fraction:
            self.fraction = min(float(value), 1.0)
            if self._t0 is None:
                self._t0, self._f0 = now, self.fraction
            elif now - self._t0 >= 0.5 and self.fraction - self._f0 >= 0.01:
                self._end = now + (now - self._t0) * (1.0 - self.fraction) / (self.fraction - self._f0)
        if self._end is None:
            return None
        return max(1, int(-(-(self._end - now) // 1)))


def fraction(steps: str, seconds: float | None, size: int | None) -> float:
    """Parse the tail of an ffmpeg ``-progress`` file into ``[0.0, 1.0]``."""
    def last(key: str) -> float | None:
        found = _PROGRESS_RE[key].findall(steps or "")
        return float(found[-1]) if found else None

    at = last("out_time_us")
    written = last("total_size")
    if at is not None and seconds and seconds > 0:
        value = at / 1e6 / seconds
    elif written is not None and size and size > 0:
        value = written / size
    else:
        value = 0.0
    return min(max(value, 0.0), 1.0)


def left_text(sec: int | float) -> str:
    sec = max(1, int(sec))
    if sec < 60:
        return f"{sec} 秒"
    if sec < 3600:
        return f"{sec // 60} 分" + (f" {sec % 60} 秒" if sec % 60 else "")
    return f"{sec // 3600} 小时" + (f" {sec // 60 % 60} 分" if sec // 60 % 60 else "")


def post_text(progress: float | None, left: int | None) -> str:
    if not progress or progress <= 0:
        return ""
    pct = min(int(progress * 100), 99)
    return f" {pct}%" + (f" · 还要约 {left_text(left)}" if left else "")


def _tail(path: str, size: int = 600) -> str:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - size))
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return ""


def install(ffmpeg_postprocessor_cls=None) -> bool:
    """Patch yt-dlp's ``FFmpegPostProcessor.real_run_ffmpeg`` once.

    Returns ``False`` when the post-processor hook is unavailable (for example
    under an older engine or a minimal test stub) so downloads proceed normally.
    """
    if ffmpeg_postprocessor_cls is None:
        try:
            from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
        except (ImportError, AttributeError):
            return False
        ffmpeg_postprocessor_cls = FFmpegPostProcessor
    if not hasattr(ffmpeg_postprocessor_cls, "real_run_ffmpeg"):
        return False
    if getattr(ffmpeg_postprocessor_cls, "_luma_ffprog", False):
        return True
    original = ffmpeg_postprocessor_cls.real_run_ffmpeg

    def real_run_ffmpeg(self, input_path_opts, output_path_opts, **kw):
        report = self.get_param("luma_post_progress")
        inputs = [p for p, _ in input_path_opts if p]
        if not report or not inputs or getattr(self, "basename", "") != "ffmpeg":
            return original(self, input_path_opts, output_path_opts, **kw)
        try:
            fd, steps = tempfile.mkstemp(prefix="luma_", suffix=".ffprog")
            os.close(fd)
        except OSError:
            return original(self, input_path_opts, output_path_opts, **kw)
        first, opts = next((i, o) for i, (p, o) in enumerate(input_path_opts) if p)
        patched = list(input_path_opts)
        patched[first] = (patched[first][0], ["-progress", self._ffmpeg_filename_argument(steps), *opts])
        size = 0
        for p in inputs:
            try:
                size += os.path.getsize(p)
            except OSError:
                pass
        tail = any(str(p).lower().endswith(_FASTSTART) for p, _ in output_path_opts if p)
        done = threading.Event()

        def watch():
            while not done.wait(0.35):
                try:
                    report({"pp": self.pp_key(), "steps": _tail(steps), "size": size, "tail": tail})
                except Exception:  # noqa: BLE001 - never interfere with ffmpeg
                    return

        threading.Thread(target=watch, daemon=True, name="luma-ffprog").start()
        try:
            return original(self, patched, output_path_opts, **kw)
        finally:
            done.set()
            try:
                os.remove(steps)
            except OSError:
                pass

    ffmpeg_postprocessor_cls.real_run_ffmpeg = real_run_ffmpeg
    ffmpeg_postprocessor_cls._luma_ffprog = True
    return True
