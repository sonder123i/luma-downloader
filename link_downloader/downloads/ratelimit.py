"""Live-adjustable token-bucket rate limiter shared globally and per task.

Rate 0 means unlimited. Changing rate takes effect immediately without dropping
connections. Low rates still allow 2 KiB bursts so a 4 KiB read cannot deadlock
against itself.
"""
from __future__ import annotations

import threading
import time


class TokenBucket:
    def __init__(self, rate_bps: int = 0):
        self._rate = max(0, int(rate_bps or 0))
        self._tokens = 0.0
        self._last = time.monotonic()
        self._lock = threading.Lock()

    @property
    def rate(self) -> int:
        with self._lock:
            return self._rate

    def set_rate(self, rate_bps: int) -> None:
        with self._lock:
            self._rate = max(0, int(rate_bps or 0))
            self._tokens = 0.0
            self._last = time.monotonic()

    def acquire(self, count: int, cancel_check=None) -> None:
        if count <= 0:
            return
        with self._lock:
            rate = self._rate
            if rate <= 0:
                self._last = time.monotonic()
                return
            now = time.monotonic()
            burst = max(float(rate) * 0.25, 4096.0)
            self._tokens = min(burst, self._tokens + (now - self._last) * rate)
            self._last = now
            needed = max(0.0, count - self._tokens)
            self._tokens -= count
        deadline = time.monotonic() + needed / rate
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if cancel_check and cancel_check():
                raise InterruptedError("cancelled")
            time.sleep(min(remaining, 0.05))


class DualPacer:
    """Combines a task-local bucket and a shared global bucket."""

    def __init__(self, global_bucket: TokenBucket, task_bucket: TokenBucket):
        self.global_bucket = global_bucket
        self.task_bucket = task_bucket

    def acquire(self, count: int, cancel_check=None) -> None:
        self.global_bucket.acquire(count, cancel_check)
        self.task_bucket.acquire(count, cancel_check)
