"""Durable checkpoints for direct web media. No URL or session is stored."""
import hashlib
import json
import os
import re
from pathlib import Path


def strong_tag(value):
    return isinstance(value, str) and re.fullmatch(r'"[!#-~]{0,512}"', value) is not None


def fingerprint(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def unlink_checkpoints(paths):
    """One locked file must not leave every other lane on disk."""
    failure = None
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            failure = exc
    if failure:
        raise failure


class Checkpoint:
    def __init__(self, folder, task_id, url):
        if not isinstance(task_id, str) or not re.fullmatch("[0-9a-f]{32}", task_id):
            raise ValueError("Invalid checkpoint id")
        base = Path(folder) / (".link-resume-" + task_id)
        self.part = base.with_suffix(".part")
        self.meta = base.with_suffix(".json")
        self.temp = base.with_suffix(".tmp")
        self.source = fingerprint(url)
        self.offset = 0
        self.digest = hashlib.sha256()

    def clear(self):
        unlink_checkpoints((self.meta, self.part, self.temp))
        self.offset = 0
        self.digest = hashlib.sha256()

    def restore(self, limit):
        if not self.meta.exists() or not self.part.exists():
            return False
        if self.meta.is_symlink() or self.part.is_symlink() or self.meta.stat().st_size > 4096:
            return False
        try:
            record = json.loads(self.meta.read_bytes())
            n, size = record["offset"], record["size"]
            stat = self.part.stat()
            if (record["source"] != self.source or not strong_tag(record["etag"])
                    or type(n) is not int or type(size) is not int
                    or not 0 < n < size <= limit or not n <= stat.st_size <= size
                    or stat.st_nlink != 1 or not self.part.is_file()):
                return False
            digest = hashlib.sha256()
            with self.part.open("rb") as f:
                remaining = n
                while remaining:
                    block = f.read(min(remaining, 1024 * 1024))
                    if not block:
                        return False
                    digest.update(block)
                    remaining -= len(block)
            if digest.hexdigest() != record["sha256"]:
                return False
            self.target = record["target"]
            self.tag, self.size = record["etag"], size
            self.offset, self.digest = n, digest
            return True
        except (ValueError, TypeError, KeyError, RecursionError):
            return False

    def create(self, url, tag, size):
        self.clear()
        self.target, self.tag, self.size = fingerprint(url), tag, size
        return self.part.open("xb")

    def append(self):
        handle = self.part.open("r+b")
        try:
            handle.seek(self.offset)
            handle.truncate()
            return handle
        except BaseException:
            handle.close()
            raise

    def matches(self, url, response):
        from .media_ranges import same_etag
        h = response.headers
        return (response.status == 206 and fingerprint(url) == self.target
                and same_etag(h.get("etag"), self.tag)
                and h.get("content-range") == f"bytes {self.offset}-{self.size - 1}/{self.size}"
                and response.content_length == self.size - self.offset
                and "transfer-encoding" not in h)

    def save(self, handle):
        n = handle.tell()
        if n <= self.offset or n >= self.size:
            return
        handle.flush()
        os.fsync(handle.fileno())
        record = dict(source=self.source, target=self.target, etag=self.tag,
                      size=self.size, offset=n, sha256=self.digest.hexdigest())
        self.temp.unlink(missing_ok=True)
        with self.temp.open("x", encoding="utf-8") as f:
            json.dump(record, f)
            f.flush()
            os.fsync(f.fileno())
        self.temp.replace(self.meta)
        self.offset = n
