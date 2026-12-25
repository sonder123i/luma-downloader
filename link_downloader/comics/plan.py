"""Output plan: selection, volume grouping, naming preview and conflict preview.

One frozen plan object drives confirmation, execution and recovery on both
Windows and Android, so the preview and the submitted run cannot diverge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .errors import ComicError
from .model import ComicBook, ComicChapter, sort_chapters_default
from .naming import clean_stem, unique_filename


@dataclass
class BookUnit:
    unit_id: str
    stem: str
    filename: str
    ext: str
    chapters: list[ComicChapter]
    total_pages: int
    estimated_bytes: int
    ready: bool
    problems: list[str] = field(default_factory=list)

    @property
    def target_key(self) -> str:
        return self.filename


@dataclass
class ComicOutputPlan:
    format: str            # cbz / epub / images
    unit_mode: str         # chapter / selection / groups
    direction: str         # ltr / rtl
    conflict: str          # rename / skip
    language: str
    output_dir: str
    chapters: list[ComicChapter]  # ordered for reading inside a book
    units: list[BookUnit]

    def summary(self) -> dict:
        return {
            "format": self.format,
            "unitMode": self.unit_mode,
            "direction": self.direction,
            "conflict": self.conflict,
            "outputDir": self.output_dir,
            "chapterCount": len(self.chapters),
            "productCount": len(self.units),
            "products": [
                {
                    "unitId": u.unit_id,
                    "filename": u.filename,
                    "chapters": [c.title for c in u.chapters],
                    "pages": u.total_pages,
                    "estimatedBytes": u.estimated_bytes,
                    "ready": u.ready,
                    "problems": list(u.problems),
                }
                for u in self.units
            ],
            "estimatedBytes": sum(u.estimated_bytes for u in self.units),
            "allReady": all(u.ready for u in self.units) and bool(self.units),
        }


def build_output_plan(
    book: ComicBook,
    *,
    selected: list[tuple[str, str]] | None = None,
    output_format: str = "cbz",
    unit_mode: str = "chapter",
    volume_groups: list[list[tuple[str, str]]] | None = None,
    direction: str | None = None,
    output_dir: str | Path,
    conflict: str = "rename",
    naming_template: str = "{work}_{chapter}",
) -> ComicOutputPlan:
    """Build an immutable-style output plan.

    ``selected``: explicit ordered list of (groupId, chapterId) pairs chosen by
    the user.  Order inside each output book respects canonical chapter order
    unless ``explicit`` order is requested via ``volume_groups``; chapter
    display reversal never reverses page order.
    """
    if output_format not in ("cbz", "epub", "images"):
        raise ComicError("invalid_format", "不支持的输出格式。")
    if unit_mode not in ("chapter", "selection", "groups"):
        raise ComicError("invalid_unit", "不支持的分卷方式。")
    if conflict not in ("rename", "skip"):
        raise ComicError("invalid_conflict", "不支持的重名策略。")
    direction = direction or book.direction
    if direction not in ("ltr", "rtl"):
        raise ComicError("invalid_direction", "阅读方向只支持从左到右或从右到左。")

    out_path = Path(output_dir).resolve()
    if selected is not None and not selected:
        raise ComicError("empty_selection", "尚未选择任何章节，请先勾选章节。")

    if volume_groups is not None:
        groups_of_keys = volume_groups
    elif selected is not None:
        groups_of_keys = None
        chosen = []
        seen = set()
        for gid, cid in selected:
            ch = book.find_chapter(gid, cid)
            if ch is None:
                raise ComicError("chapter_missing", "所选章节不在当前目录中，请刷新目录后重新确认。")
            if (gid, cid) not in seen:
                chosen.append(ch)
                seen.add((gid, cid))
        ordered = sort_chapters_default(book, chosen)
    else:
        groups_of_keys = None
        chosen = list(book.chapters)
        ordered = sort_chapters_default(book, chosen)

    ext = {"cbz": ".cbz", "epub": ".epub", "images": ".zip"}[output_format]
    units: list[BookUnit] = []
    reserved: set[str] = set()

    def make_unit(unit_id: str, chs: list[ComicChapter], stem_raw: str) -> BookUnit:
        stem = stem_raw
        for ch in chs:
            pass
        fname = unique_filename(out_path, stem, ext, conflict=conflict, existing_names=reserved)
        if fname is not None:
            reserved.add(fname)
        online_catalog = book.source_id != "local"
        pages = sum(len(c.pages) if c.pages else (c.declared_total or 0) for c in chs)
        size = sum(p.size for c in chs for p in c.pages)
        problems: list[str] = []
        for ch in chs:
            if ch.issues:
                problems.append(f"{ch.title}：{('不可直接下载或外部托管' if online_catalog and ch.pages == [] else f'含损坏或不可读取图片 {len(ch.issues)}')}")
            elif not ch.pages and not online_catalog:
                problems.append(f"{ch.title}：本地图片目录为空")
        ready = (bool(chs) and not problems and fname is not None and
                 (all(c.complete for c in chs) if not online_catalog else all(c.declared_total != 0 for c in chs)))
        return BookUnit(
            unit_id=unit_id,
            stem=stem,
            filename=fname or f"{clean_stem(stem)}{ext}",
            ext=ext,
            chapters=chs,
            total_pages=pages,
            estimated_bytes=size,
            ready=ready,
            problems=problems,
        )

    def chapter_stem(ch: ComicChapter) -> str:
        tpl = naming_template if "{chapter}" in naming_template else "{work}_{chapter}"
        text = tpl.replace("{work}", book.title).replace("{chapter}", ch.title).replace("{author}", book.author or "")
        return clean_stem(text)

    if volume_groups is not None:
        if unit_mode != "groups":
            unit_mode = "groups"
        chosen_all = []
        seen = set()
        for v_idx, keys in enumerate(volume_groups, start=1):
            chs = []
            for gid, cid in keys:
                ch = book.find_chapter(gid, cid)
                if ch is None:
                    raise ComicError("chapter_missing", "分卷中包含不存在的章节。")
                if (gid, cid) not in seen:
                    chs.append(ch)
                    seen.add((gid, cid))
                    chosen_all.append(ch)
            stem = clean_stem(f"{book.title}_第{v_idx}卷")
            units.append(make_unit(f"vol-{v_idx}", sort_chapters_default(book, chs), stem))
        ordered = sort_chapters_default(book, chosen_all)
    elif unit_mode == "chapter":
        for ch in ordered:
            units.append(make_unit(f"unit-{ch.group_id}-{ch.chapter_id}", [ch], chapter_stem(ch)))
    elif unit_mode == "groups":
        groups: dict[str, list[ComicChapter]] = {}
        for ch in ordered:
            groups.setdefault(ch.group_id, []).append(ch)
        for gid, chs in groups.items():
            gtitle = next((g.get("title") or gid for g in book.groups if g["groupId"] == gid), gid)
            stem = clean_stem(f"{book.title}_{gtitle}")
            units.append(make_unit(f"grp-{gid}", chs, stem))
    else:
        stem = clean_stem(book.title) if unit_mode == "selection" else clean_stem(book.title)
        units.append(make_unit("selection", ordered, stem))

    return ComicOutputPlan(
        format=output_format,
        unit_mode=unit_mode,
        direction=direction,
        conflict=conflict,
        language=book.language or "zh",
        output_dir=str(out_path),
        chapters=[c for u in units for c in u.chapters] if unit_mode != "chapter" else ordered,
        units=units,
    )
