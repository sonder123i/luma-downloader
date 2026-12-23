"""Progress reading and graceful stop control for FFmpeg ffdl downloads.

FFmpeg is driven with ``-progress pipe:1`` for fragment downloads and live
recordings.  This module only interprets that text stream and decides whether
the process should keep running, receive ``q`` on stdin, be killed or be
discarded as a cancelled task.  It never spawns processes or touches files.
"""

from __future__ import annotations

import re

__all__ = [
    "LiveStopController",
    "extract_http_error",
    "parse_progress_fields",
]

_PROGRESS_KEYS = ("total_size", "out_time_us")
_HTTP_ERROR_RE = re.compile(r"(?i)\bhttp(?:\s+error)?\s*[:=]?\s*(?:error\s+)?(\d{3})\b")
_HTTP_STATUS_RE = re.compile(r"(?i)\bhttp/\d(?:\.\d)?\s+(\d{3})\b")
_SERVER_RETURNED_RE = re.compile(r"(?i)\bserver\s+returned\s+(\d{3})\b")


def _iter_lines(lines):
    if isinstance(lines, str):
        return lines.splitlines()
    if lines is None:
        return ()
    return lines


def _non_negative_int(raw):
    text = raw.strip()
    if not text or text.upper() == "N/A":
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def parse_progress_fields(lines):
    """Parse ``-progress`` key/value lines into ``total_size``/``out_time_us``.

    Both keys are always present in the returned dict and are ``None`` when
    no valid value was seen.  ``N/A``, negative values and malformed numbers
    are ignored; the last valid value for a key wins.
    """
    result = {"total_size": None, "out_time_us": None}
    for line in _iter_lines(lines):
        if not isinstance(line, str):
            continue
        text = line.strip()
        if not text or "=" not in text:
            continue
        key, _, raw = text.partition("=")
        key = key.strip()
        if key not in result:
            continue
        value = _non_negative_int(raw)
        if value is not None:
            result[key] = value
    return result


def extract_http_error(stderr_lines):
    """Return the final FFmpeg HTTP status worth re-parsing, or ``None``.

    Only 403, 404 and 5xx responses are reported; the raw status code is
    preserved so callers can tell an expired link from a removed 404.
    """
    found = None
    for line in _iter_lines(stderr_lines):
        if not isinstance(line, str):
            continue
        for pattern in (_HTTP_ERROR_RE, _SERVER_RETURNED_RE, _HTTP_STATUS_RE):
            for match in pattern.finditer(line):
                code = int(match.group(1))
                if code in (403, 404) or 500 <= code <= 599:
                    found = code
    return found


class LiveStopController:
    """Decide how an ffdl fragment/live process should stop.

    Live recordings finish gracefully: a stalled stream (no new bytes for
    ``stall_seconds``) or an explicit ``request_finish()`` sends ``q`` first
    and only kills after ``end_wait`` seconds.  A recording with at least one
    byte keeps its output; a zero-byte recording is cancelled outright.
    Ordinary fragment downloads cancel immediately on ``should_stop``.
    """

    def __init__(self, live=False, stall_seconds=60.0, end_wait=10.0):
        self.live = bool(live)
        self.stall_seconds = float(stall_seconds)
        self.end_wait = float(end_wait)
        self._bytes = 0
        self._last_change = None
        self._finish_requested = False
        self._grace_since = None
        self._cancelled = False
        self._killed = False

    @property
    def recorded_bytes(self) -> int:
        return self._bytes

    def record_bytes(self, size, now) -> None:
        try:
            value = int(size)
        except (TypeError, ValueError):
            return
        value = max(0, value)
        if self._last_change is None or value != self._bytes:
            self._bytes = value
            self._last_change = float(now)

    def request_finish(self) -> None:
        self._finish_requested = True

    @staticmethod
    def _stop_requested(should_stop):
        if callable(should_stop):
            return bool(should_stop())
        return bool(should_stop)

    def poll(self, now, should_stop):
        now = float(now)
        if not self.live:
            return "cancel" if self._stop_requested(should_stop) else "continue"

        if self._killed:
            return "kill"
        if self._cancelled:
            return "cancel"

        requested = self._finish_requested or self._stop_requested(should_stop)
        if self._grace_since is not None:
            if now - self._grace_since >= self.end_wait:
                self._killed = True
                return "kill"
            return "continue"

        if not requested:
            if self._last_change is None:
                self._last_change = now
            if now - self._last_change < self.stall_seconds:
                return "continue"

        if self._bytes <= 0:
            self._cancelled = True
            return "cancel"
        self._grace_since = now
        return "send_q"
