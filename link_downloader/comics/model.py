"""Shared comic data structures aligned with comic-plan-v1 (M01)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = 1


@dataclass
class ComicPage:
    page_id: str
    ordinal: int
    file_path: str  # local absolute path, or cache path owned by task
    ext: str
    width: int
    height: int
    size: int
    sha256: str
    mtime_ns: int = 0
    origin_url: str | None = field(default=None, repr=False)  # never persisted to book/journal

    def identity(self) -> str:
        return f"{self.ordinal}:{self.page_id}"


@dataclass
class PageIssue:
    name: str
    reason: str  # unsupported / corrupt / truncated / oversize / html / empty


@dataclass
class ComicChapter:
    chapter_id: str
    group_id: str = "main"
    title: str = ""
    order: int = 1
    pages: list[ComicPage] = field(default_factory=list)
    issues: list[PageIssue] = field(default_factory=list)
    declared_total: int | None = None
    source_dir: str | None = None

    def key(self) -> str:
        return f"{self.group_id}/{self.chapter_id}"

    @property
    def complete(self) -> bool:
        if self.issues or not self.pages:
            return False
        if self.declared_total is not None and self.declared_total != len(self.pages):
            return False
        ordinals = [p.ordinal for p in self.pages]
        return ordinals == list(range(1, len(self.pages) + 1))

    @property
    def completeness(self) -> str:
        if not self.pages and not self.issues:
            return "empty"
        if self.issues or (self.declared_total is not None and self.declared_total != len(self.pages)):
            return "missing_pages"
        return "complete" if self.declared_total is not None else "manifest_only"


@dataclass
class ComicBook:
    work_id: str
    title: str
    source_id: str = "local"
    source_version: str = "1.0.0"
    author: str = ""
    description: str = ""
    status_text: str = "未知"
    cover_url: str | None = field(default=None, repr=False)
    language: str = "zh"
    direction: str = "ltr"
    groups: list[dict] = field(default_factory=list)  # [{"groupId","title"}]
    chapters: list[ComicChapter] = field(default_factory=list)
    declared_chapter_total: int | None = None
    catalog_truncated: bool = False

    @property
    def chapter_count(self) -> int:
        return len(self.chapters)

    def find_chapter(self, group_id: str, chapter_id: str) -> ComicChapter | None:
        matches = [c for c in self.chapters if c.group_id == group_id and c.chapter_id == chapter_id]
        return matches[0] if len(matches) == 1 else None

    def catalog_status(self) -> str:
        if self.catalog_truncated:
            return "incomplete"
        if self.declared_chapter_total is not None and self.declared_chapter_total > len(self.chapters):
            return "incomplete"
        return "complete"


def sort_chapters_default(book: ComicBook, chapters: list[ComicChapter]) -> list[ComicChapter]:
    group_order = [g["groupId"] for g in book.groups]
    fallback = sorted({c.group_id for c in chapters if c.group_id not in group_order})
    order_map = {g: i for i, g in enumerate(group_order + fallback)}
    return sorted(chapters, key=lambda c: (order_map.get(c.group_id, len(order_map)), c.order, c.chapter_id))
