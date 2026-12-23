"""HLS/DASH fragment failure tracking and safe ID3 tag stripping.

Solves two multi-threaded fragment download bugs observed in real HLS/DASH
streams:
1. A few missing/broken middle segments cause tasks to stall at 98%-99% or
   silently drop segments on resume.  :class:`FragState` tracks per-stream
   failures across rounds, skips only verified-bad middle segments up to
   ``max(3, ceil(1%))``, never skips the first or last segment, and pauses as
   ``offline`` if a previously good segment cannot be reached.
2. Packed-audio HLS AAC streams (e.g., YouTube HLS) embed ID3v2 headers inside
   every segment.  :func:`strip_id3` removes valid ID3v2 tags followed by ADTS,
   AC-3, another ID3 header, or EOF using an atomic replacement.
"""

from __future__ import annotations

import math
import mmap
import os
import re
import threading
from pathlib import Path
from typing import Any, Callable

GONE_STATUS = (404, 410)
GONE_TRIES = 3
STALL_RETRIES = 4
KNOWN_RETRIES = 2
KNOWN_DROPS = 4
DENIED_TRIES = 4
_STALL_RE = re.compile(r"Read timed out|read operation timed out|Operation timed out", re.I)


class FragState:
    """Thread-safe fragment state across retry rounds for one download task."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.total: dict[str, int] = {}
        self.missing: dict[tuple[str, int], str] = {}
        self.known: dict[tuple[str, int], str] = {}
        self.dead: dict[tuple[str, int], str] = {}
        self.over = False
        self.reconnect: tuple[str, Any] | None = None
        self.offline = False
        self._tries: dict[tuple[str, int], int] = {}
        self._denied: set[tuple[str, int]] = set()
        self._alive: set[str] = set()
        self._fresh: set[str] = set()
        self._good: dict[str, tuple[str, Any]] = {}

    def next_round(self) -> None:
        """Reset per-round flags before starting or retrying a download."""
        with self._lock:
            if self.offline:
                self.known = {}
            else:
                self.known.update(self.dead)
            self.dead = {}
            self._tries = {}
            self._denied = set()
            self._alive = set()
            self._fresh = set()
            self.over = False
            self.offline = False
            self.reconnect = None

    def can_skip(self) -> bool:
        """True if retrying could safely skip newly failed middle segments."""
        with self._lock:
            return (
                not self.over
                and not self.offline
                and any(k not in self.known for k in self.dead)
                and all(n > 1 for _stream, n in self.dead)
            )

    def dump(self) -> dict[str, Any] | None:
        with self._lock:
            if not self.missing:
                return None
            return {
                "missing": [[stream, n, why] for (stream, n), why in self.missing.items()],
                "total": dict(self.total),
            }

    def load(self, saved: dict[str, Any] | None) -> None:
        if not saved:
            return
        with self._lock:
            self.missing = {
                (str(stream), int(n)): str(why)
                for stream, n, why in (saved.get("missing") or [])
            }
            self.total = {str(s): int(n) for s, n in (saved.get("total") or {}).items()}

    def dead_text(self) -> str:
        with self._lock:
            return "、".join(str(n) for _stream, n in sorted(self.dead))

    def note(self, duration: float = 0.0) -> str:
        """Human-readable Chinese note summarizing skipped segments, or ``""``."""
        with self._lock:
            missing = dict(self.missing)
            total = dict(self.total)
        if not missing:
            return ""
        per_stream: dict[str, int] = {}
        for stream, _n in missing:
            per_stream[stream] = per_stream.get(stream, 0) + 1
        count = max(per_stream.values())
        sec = max(
            ((duration or 0.0) * k / total[s]) if total.get(s) else 0.0
            for s, k in per_stream.items()
        )
        if 0 < sec < 90:
            span = f"（约 {max(1, round(sec))} 秒）"
        elif sec >= 90:
            span = f"（约 {sec / 60:.0f} 分钟）"
        else:
            span = ""
        if all(why == "gone" for why in missing.values()):
            return f"服务器上缺了 {count} 小段视频{span}，已跳过"
        return f"有 {count} 小段视频{span}一直下不下来，已跳过；想要完整的可以过会儿重新下载"

    def seen(self, stream: str, total: int) -> None:
        with self._lock:
            self.total[stream] = max(self.total.get(stream, 0), int(total or 0))

    def alive(self, stream: str) -> None:
        with self._lock:
            self._alive.add(stream)

    def sample(self, stream: str, url: str, headers: Any = None) -> None:
        with self._lock:
            self._good.setdefault(stream, (url, headers))

    def done(self, key: tuple[str, int], url: str = "", headers: Any = None) -> None:
        with self._lock:
            self.missing.pop(key, None)
            if url:
                self._denied.clear()
                self._fresh.add(key[0])
                self._good[key[0]] = (url, headers)

    def stopping(self, key: tuple[str, int]) -> bool:
        with self._lock:
            return bool(self.dead or self.over or self.offline) and key not in self._tries

    def retries(self, key: tuple[str, int], err: Any, default: int) -> int:
        if self.offline:
            return 0
        stall = bool(_STALL_RE.search(str(err)))
        with self._lock:
            known = key in self.known
        if known:
            return min(default, KNOWN_RETRIES if stall else KNOWN_DROPS)
        return min(default, STALL_RETRIES) if stall else default

    def net(self, stream: str, ask: Callable[[str, Any], str], status: int = 0) -> str:
        """Probe whether the stream/network is healthy ('ok' / 'refused' / 'down')."""
        with self._lock:
            if self.offline:
                return "down"
            if status and stream in self._fresh:
                return "ok"
            good = self._good.get(stream)
            again = stream in self._alive
        reply = ask(*good) if good else "down"
        if reply == "disconnected":
            if not status:
                with self._lock:
                    self.reconnect = good
            return "down"
        if reply == "refused" and status in GONE_STATUS and again:
            return "ok"
        return reply

    def refused(self, key: tuple[str, int], status: int, retries: int) -> str | None:
        """Handle an HTTP 4xx response for ``key``."""
        with self._lock:
            count = self._tries[key] = self._tries.get(key, 0) + 1
            if status == 429:
                return "stop" if count > retries else None
            gone = status in GONE_STATUS
            if key in self.known:
                return "check" if count >= KNOWN_RETRIES else None
            self._denied.add(key)
            expired = count >= DENIED_TRIES and (len(self._denied) >= 2 or bool(self.dead))
            if not expired and ((count < GONE_TRIES) if gone else (count <= retries)):
                return None
            self.dead[key] = "gone" if gone else "bad"
            return "stop"

    def failed(self, key: tuple[str, int], net_state: str, why: str = "bad") -> str:
        """Decide whether to stop, skip, or abort after exhausting retries."""
        with self._lock:
            if net_state == "down":
                self.offline = True
                return "stop"
            if net_state == "ok" and key in self.known:
                return self._skip(key, why)
            self.dead[key] = why
            return "stop"

    def _skip(self, key: tuple[str, int], why: str) -> str:
        stream, index = key
        total = self.total.get(stream, 0)
        if index <= 1 or (total and index >= total):
            self.dead[key] = why
            return "stop"
        self.missing[key] = why
        stream_missing = sum(1 for s, _n in self.missing if s == stream)
        limit = max(3, math.ceil(total * 0.01)) if total else 3
        if stream_missing > limit:
            self.over = True
            return "many"
        return "skip"


def _id3_end(data: bytes | mmap.mmap, start: int) -> int:
    header = data[start : start + 10]
    if (
        len(header) < 10
        or header[:3] != b"ID3"
        or header[3] not in (2, 3, 4)
        or any(byte & 0x80 for byte in header[6:10])
    ):
        return 0
    size = (
        (header[6] << 21)
        | (header[7] << 14)
        | (header[8] << 7)
        | header[9]
    )
    footer = 10 if (header[5] & 0x10) else 0
    end = start + 10 + size + footer
    if end > len(data):
        return 0
    nxt = data[end : end + 3]
    valid_next = (
        not nxt
        or nxt == b"ID3"
        or (len(nxt) > 1 and nxt[0] == 0xFF and (nxt[1] & 0xE0) == 0xE0)
        or nxt[:2] == b"\x0b\x77"
    )
    return end if valid_next else 0


def strip_id3(path: Path | str) -> int:
    """Strip valid leading/embedded ID3v2 tags from an HLS packed audio file.

    Returns the number of tags removed.  Writes to a sibling temp file and
    replaces atomically so an interrupted run never corrupts the input file.
    """
    target = Path(path)
    if not target.is_file() or target.stat().st_size < 10:
        return 0
    with open(target, "rb") as handle:
        if handle.read(3) != b"ID3":
            return 0

    tmp = target.with_name(f"{target.name}.noid3")
    removed = 0
    try:
        with open(target, "rb") as src, mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_READ) as data:
            with open(tmp, "wb") as out:
                written_upto = 0
                pos = 0
                while True:
                    pos = data.find(b"ID3", pos)
                    if pos < 0:
                        break
                    end = _id3_end(data, pos)
                    if not end:
                        pos += 3
                        continue
                    out.write(data[written_upto:pos])
                    written_upto = end
                    pos = end
                    removed += 1
                if removed:
                    out.write(data[written_upto:])
        if removed:
            os.replace(tmp, target)
        else:
            tmp.unlink(missing_ok=True)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return removed
