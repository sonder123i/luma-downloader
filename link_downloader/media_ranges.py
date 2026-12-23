"""Bounded, ordered HTTP range transfer. Only the caller writes checkpoints."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import re
import time

BLOCK = 4 * 1024 * 1024
MINIMUM = 2 * BLOCK
MAX_CONNECTIONS = 8
_MD5_TAG_RE = re.compile(r'"[0-9A-Fa-f]{32}"')


def same_etag(a, b):
    """Compare strong ETags; treat 32-hex MD5 ETags case-insensitively.

    CDNs such as Bilibili's Alibaba/Tencent/Huawei mirrors often serve the
    exact same MD5 content tag with different letter casing. All non-MD5 tags
    still require an exact byte-for-byte match.
    """
    if not a or not b:
        return False
    return a == b or bool(_MD5_TAG_RE.fullmatch(a) and _MD5_TAG_RE.fullmatch(b) and a.lower() == b.lower())


@dataclass(frozen=True)
class Span:
    offset: int
    end: int
    tag: str

    def valid(self, response, size):
        h = response.headers
        return (response.status == 206 and same_etag(h.get("etag"), self.tag)
                and h.get("content-range") == f"bytes {self.offset}-{self.end}/{size}"
                and response.content_length == self.end - self.offset + 1
                and "transfer-encoding" not in h
                and h.get("content-encoding", "identity").lower() == "identity")


class SingleConnection(Exception):
    """A server cannot safely supply parallel ranges."""


class RateLimit:
    """Pace a single stream. Limited transfers deliberately use one socket."""
    def __init__(self, kib):
        self.rate = kib * 1024
        self.deadline = 0

    def consume(self, count):
        if self.rate:
            now = time.monotonic()
            self.deadline = max(self.deadline, now) + count / self.rate
            time.sleep(self.deadline - now)


class AdaptiveWindow:
    """Ramp quickly toward full throughput; back off only on retries or sustained slowdown."""
    def __init__(self, ceiling):
        self.ceiling = ceiling
        self.limit = min(4, ceiling)
        self.average = None
        self.clean = self.slow = 0

    def observe(self, elapsed, retried):
        if self.average is None:
            self.average = elapsed
        slow = elapsed > 2.2 * self.average and elapsed - self.average > 0.35
        self.slow = self.slow + 1 if slow else 0
        if retried or self.slow >= 3:
            self.limit = max(1, self.limit // 2)
            self.clean = self.slow = 0
            self.average = None
        elif slow:
            self.clean = 0
        else:
            self.average = 0.8 * self.average + 0.2 * elapsed
            self.clean += 1
            if self.clean >= max(2, self.limit):
                self.limit = min(self.ceiling, self.limit + 1)
                self.clean = 0


def ordered_blocks(start, size, tag, connections, fetch, on_window=None):
    """Bound in-flight bytes, and commit blocks in order even after a backoff."""
    if not 2 <= connections <= MAX_CONNECTIONS:
        raise ValueError("invalid connection count")
    window = AdaptiveWindow(connections)
    def timed(span):
        begin = time.monotonic()
        block, retried = fetch(span)
        return block, retried, time.monotonic() - begin

    pending = deque()
    pool = ThreadPoolExecutor(max_workers=connections)
    try:
        position = start
        while position < size or pending:
            while position < size and len(pending) < window.limit:
                if any(f.done() and f.exception() for f in pending):
                    break
                span = Span(position, min(position + BLOCK, size) - 1, tag)
                pending.append(pool.submit(timed, span))
                position = span.end + 1
            block, retried, elapsed = pending.popleft().result()
            old = window.limit
            if len(block) == BLOCK or retried:
                window.observe(elapsed, retried)
            if on_window and window.limit != old and position < size:
                on_window(window.limit)
            yield block
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
