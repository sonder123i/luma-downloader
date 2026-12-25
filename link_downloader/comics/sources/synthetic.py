"""Synthetic comic source for M05 offline verification (two works, fault injection)."""

from __future__ import annotations

import hashlib
import io
import struct
import time
import zlib

from ..errors import (
    CHAPTER_IDENTITY_MISMATCH, CHAPTER_NOT_FOUND, ComicError, HTTP_FORBIDDEN,
    HTTP_RATE_LIMITED, NETWORK_FAILED, NO_RESULTS, NO_DOWNLOAD_PERMISSION, SOURCE_UNAVAILABLE,
)
from ..model import ComicBook, ComicChapter, ComicPage
from .base import CancelToken, ComicSource, SourceCapabilities, RateLimiter


def synthetic_png(tag: int, width: int = 60, height: int = 80) -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    row = b"\x00" + bytes((tag % 250, (tag * 7) % 250, 120)) * width
    raw = row * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class SyntheticSource(ComicSource):
    source_id = "synthetic.alpha"
    name = "合成实验源 Alpha"
    version = "1.0.0"
    capabilities = SourceCapabilities(max_in_flight=1, download_allowed=True)

    def __init__(self, *, source_id: str = "synthetic.alpha", fault_mode: str = "") -> None:
        self.source_id = source_id
        self.fault_mode = fault_mode
        self.limiter = RateLimiter(min_interval=0.0, max_in_flight=1)
        self.catalog_calls = 0
        self.page_requests: list[tuple[str, str]] = []
        self.receipts: dict[str, str] = {}  # chapter key -> receipt token bound to THIS source

    def can_handle(self, url_or_id: str) -> bool:
        return url_or_id.startswith(f"syn://{self.source_id.split('.')[-1]}/")

    def search(self, query: str, *, limit: int = 20, cancel: CancelToken | None = None) -> list[dict]:
        if cancel:
            cancel.check()
        self.limiter.acquire(cancel)
        if self.fault_mode == "timeout":
            raise ComicError("search_timeout", "合成搜索超时。", retryable=True)
        if self.fault_mode == "http_403":
            raise ComicError(HTTP_FORBIDDEN, "合成源拒绝访问（HTTP 403）。", http_status=403)
        if self.fault_mode == "rate_limit":
            self.limiter.penalize(5)
            raise ComicError(HTTP_RATE_LIMITED, "合成源限流（HTTP 429）。", retryable=True, http_status=429)
        if self.fault_mode == "offline":
            raise ComicError(NETWORK_FAILED, "合成网络连接失败。", retryable=True)
        if self.fault_mode == "unavailable":
            raise ComicError(SOURCE_UNAVAILABLE, "合成源不可用。", retryable=True, http_status=503)
        all_items = [
            {"workId": "book-alpha-1", "title": "合成测试漫画 A", "author": "合成作者", "sourceId": self.source_id},
            {"workId": "book-alpha-2", "title": "合成测试漫画 B", "author": "合成作者", "sourceId": self.source_id},
        ]
        found = [w for w in all_items if query.strip() in w["title"] or query.strip() in w["workId"]]
        if not found:
            raise ComicError(NO_RESULTS, "没有找到匹配的漫画。")
        return found[:limit]

    def _catalog_chapters(self) -> list[dict]:
        return [
            {"groupId": "main", "chapterId": "c01", "title": "第1话", "order": 1},
            {"groupId": "main", "chapterId": "2", "title": "第2话", "order": 2},  # string id "2"
            {"groupId": "main", "chapterId": "A", "title": "番外A", "order": 3},
            {"groupId": "extra", "chapterId": "e02", "title": "番外2", "order": 4},  # same title as another
            {"groupId": "extra", "chapterId": "s2", "title": "同名番外2", "order": 5},
        ]

    def get_info(self, work_id: str, *, cancel: CancelToken | None = None) -> ComicBook:
        if work_id not in ("book-alpha-1", "book-alpha-2"):
            raise ComicError(NO_RESULTS, "作品不存在。")
        book = ComicBook(work_id=work_id, title=f"合成测试漫画 {'A' if work_id.endswith('1') else 'B'}",
                         source_id=self.source_id, source_version=self.version, author="合成作者",
                         description="仅用于离线与合成测试的虚构漫画。")
        book.groups = [{"groupId": "main", "title": "正篇"}, {"groupId": "extra", "title": "番外"}]
        chs = self._catalog_chapters()
        for idx, c in enumerate(chs, start=1):
            pages = []
            for p in range(1, 5):
                content = synthetic_png(idx * 10 + p)
                pages.append(ComicPage(
                    page_id=f"{c['chapterId']}-p{p}", ordinal=p,
                    file_path=f"synthetic://{self.source_id}/{c['chapterId']}/{p}.png",
                    ext=".png", width=60, height=80, size=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ))
            book.chapters.append(ComicChapter(
                chapter_id=c["chapterId"], group_id=c["groupId"], title=c["title"],
                order=c["order"], pages=pages, declared_total=4,
            ))
        return book

    def get_catalog(self, work_id: str, *, cancel: CancelToken | None = None) -> ComicBook:
        self.catalog_calls += 1
        if self.fault_mode == "catalog_unavailable":
            raise ComicError("catalog_unavailable", "目录暂不可用。", retryable=True)
        book = self.get_info(work_id, cancel=cancel)
        if self.fault_mode == "reorder_catalog":
            book.chapters.reverse()
        return book

    def get_pages(self, work_id: str, group_id: str, chapter_id: str, *,
                  cancel: CancelToken | None = None) -> list[dict]:
        if cancel:
            cancel.check()
        self.page_requests.append((group_id, chapter_id))
        cat = self.get_catalog(work_id, cancel=cancel)
        matches = [c for c in cat.chapters if c.group_id == group_id and c.chapter_id == chapter_id]
        if not matches:
            raise ComicError(CHAPTER_NOT_FOUND, "所选章节不在目录中，拒绝自动回退到第 1 话。")
        if len(matches) > 1:
            raise ComicError(CHAPTER_IDENTITY_MISMATCH, "章节身份冲突。")
        ch = matches[0]
        if self.fault_mode == "wrong_chapter":
            # Return page manifest belonging to a different chapter to test host rejection
            return [
                {"ordinal": i, "pageId": f"WRONG-{i}", "url": f"https://synthetic.invalid/{work_id}/A/{i}.png",
                 "expectedWork": work_id, "expectedGroup": group_id, "expectedChapter": "A",
                 "actualGroup": group_id, "actualChapter": "A"}
                for i in range(1, 5)
            ]
        urls = []
        count = 3 if (self.fault_mode == "missing_page" and chapter_id == "c01") else 4
        for i in range(1, count + 1):
            urls.append({
                "ordinal": i, "pageId": f"{ch.chapter_id}-p{i}",
                "url": f"https://synthetic.invalid/{work_id}/{ch.chapter_id}/{i}.png",
                "sourceId": self.source_id, "workId": work_id, "groupId": group_id, "chapterId": ch.chapter_id,
            })
        return urls

    def fetch_page(self, descriptor: dict, *, cancel: CancelToken | None = None) -> tuple[bytes, str]:
        if cancel:
            cancel.check()
        if self.fault_mode == "page_403":
            raise ComicError(NO_DOWNLOAD_PERMISSION, "没有权限下载该页（HTTP 403）。")
        if descriptor.get("sourceId") != self.source_id:
            raise ComicError("chapter_identity_mismatch", "页面描述不属于当前来源，拒绝跨源取图。")
        url = descriptor["url"]
        parts = url.rstrip("/").split("/")
        cid, pnum = parts[-2], int(parts[-1].split(".")[0])
        ch_index = {"c01": 1, "2": 2, "A": 3, "e02": 4, "s2": 5}.get(cid, 1)
        return synthetic_png(ch_index * 10 + pnum), ".png"
