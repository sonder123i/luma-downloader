"""One private rate word per active local worker. No URLs or task data in IPC."""
import re
import secrets
import threading
import time
from multiprocessing.shared_memory import SharedMemory

MAX_KIB = 1048576


def allocate(budget, caps):
    """Fair-share in bytes/s, redistributing the unused portion of smaller caps."""
    if not budget:
        return {key: cap * 1024 for key, cap in caps.items()}
    remaining = budget * 1024
    count = len(caps)
    result = {}
    for key, cap in sorted(caps.items(), key=lambda item: item[1] or MAX_KIB):
        quota = remaining // count
        result[key] = min(quota, cap * 1024) if cap else quota
        remaining -= result[key]
        count -= 1
    return result


class RateWord:
    """Windows keeps a named mapping alive until its last handle closes."""
    def __init__(self, name=None):
        if name is not None and not re.fullmatch(r"luma_rate_[0-9a-f]{32}", name):
            raise ValueError("invalid rate mapping")
        self.owner = name is None
        self.name = name or "luma_rate_" + secrets.token_hex(16)
        self.shared = SharedMemory(name=self.name, create=self.owner, size=4)

    def write(self, rate):
        self.shared.buf.cast("I")[0] = int(rate)

    def read(self):
        return self.shared.buf.cast("I")[0]

    def close(self):
        if self.owner:
            self.shared.unlink()
        self.shared.close()


class Pacer:
    """Share a single budget across readers, including parallel HTTP ranges."""
    def __init__(self, word):
        self.word = word
        self.lock = threading.Lock()
        self.last = time.monotonic()

    def consume(self, count):
        if not count:
            return
        with self.lock:
            while count > 0:
                rate = self.word.read()
                now = time.monotonic()
                if not rate:
                    self.last = now
                    return
                count -= min(.25, max(0., now - self.last)) * rate
                self.last = now
                if count > 0:
                    time.sleep(min(.1, count / rate))


class PacedResponse:
    def __init__(self, response, pacer):
        self.response = response
        self.pacer = pacer

    def __getattr__(self, key):
        return getattr(self.response, key)

    def read(self, size=-1):
        if size and size > 0:
            rate = self.pacer.word.read()
            if rate:
                size = min(size, max(1024, rate // 4))
        data = self.response.read(size)
        self.pacer.consume(len(data))
        return data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.response.close()
