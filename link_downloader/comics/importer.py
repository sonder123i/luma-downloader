"""Local comic image importer. Reads only the explicitly selected directory."""

from __future__ import annotations

import os
from pathlib import Path

from .image_check import ImageInvalid, inspect_image_file
from .model import ComicBook, ComicChapter, ComicPage, PageIssue
from .naming import chapter_sort_key, natural_key

SUPPORTED_EXT = {".jpg", ".jpeg", ".png"}
SKIP_DIRS = {"__MACOSX", ".git", ".svn"}
MAX_DEPTH = 4


class ImportRejected(ValueError):
    pass


def _is_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    try:
        return bool(callable(is_junction) and is_junction())
    except OSError:
        return True


def scan_local_directory(root: str | os.PathLike[str], *,
                         output_dir: str | os.PathLike[str] | None = None,
                         title: str | None = None,
                         language: str = "zh",
                         direction: str = "ltr",
                         max_pixels: int = 50_000_000,
                         max_pages_per_chapter: int = 10_000,
                         max_total_pages: int = 50_000,
                         decode_check: bool = False) -> ComicBook:
    """Build a ComicBook from an explicitly user-chosen local directory.

    - Never follows symlinks or junctions (reported in issues / skipped safely).
    - Never enters ``output_dir`` or exports into an input subtree.
    - Corrupt/unsupported images are recorded as chapter issues, never silently
      dropped as if complete.
    """
    root_path = Path(root).resolve(strict=True)
    if not root_path.is_dir() or _is_reparse(Path(root)):
        raise ImportRejected("所选路径不是可读取的本地目录。")
    if output_dir is not None:
        out_real = Path(output_dir).resolve(strict=False)
        if out_real == root_path or out_real.is_relative_to(root_path):
            raise ImportRejected("保存目录不能位于导入图片目录内部，请另选输出位置。")
        excluded = out_real
    else:
        excluded = None

    image_files: list[tuple[Path, tuple[str, ...]]] = []
    unsupported: dict[Path, list[PageIssue]] = {}
    symlink_warnings: list[str] = []
    total_seen = 0

    def walk(current: Path, rel_parts: tuple[str, ...], depth: int) -> None:
        nonlocal total_seen
        try:
            entries = sorted(os.scandir(current), key=lambda e: natural_key(e.name))
        except OSError as exc:
            raise ImportRejected(f"无法读取目录 {current.name}：没有访问权限。") from exc
        for entry in entries:
            p = Path(entry.path)
            if entry.name in SKIP_DIRS or entry.name.startswith("."):
                continue
            if _is_reparse(p):
                if entry.is_dir(follow_symlinks=False) or entry.is_symlink():
                    symlink_warnings.append(entry.name)
                continue
            if entry.is_dir(follow_symlinks=False):
                if depth >= MAX_DEPTH:
                    continue
                if excluded is not None and p.resolve(strict=False) == excluded:
                    continue
                walk(p, rel_parts + (entry.name,), depth + 1)
            elif entry.is_file(follow_symlinks=False):
                suffix = p.suffix.lower()
                if suffix in SUPPORTED_EXT:
                    total_seen += 1
                    if total_seen > max_total_pages:
                        raise ImportRejected(f"图片总数超过单次上限（{max_total_pages} 页）。")
                    image_files.append((p, rel_parts))
                elif suffix in {".webp", ".gif", ".bmp", ".avif", ".tif", ".tiff", ".jfif"}:
                    unsupported.setdefault(current, []).append(
                        PageIssue(p.name, "unsupported")
                    )

    walk(root_path, (), 0)

    # Group images by containing directory relative to root.
    by_dir: dict[tuple[str, ...], list[Path]] = {}
    for path, rel_parts in image_files:
        by_dir.setdefault(rel_parts, []).append(path)

    chapter_dirs = sorted(by_dir.keys(), key=lambda parts: chapter_sort_key(parts))
    # Include subdirectories that only had unsupported images so user sees the issue.
    for folder, issues in unsupported.items():
        try:
            rel = folder.relative_to(root_path).parts
        except ValueError:
            continue
        if rel and rel not in chapter_dirs:
            chapter_dirs.append(rel)
    chapter_dirs.sort(key=lambda parts: chapter_sort_key(parts))

    chapters: list[ComicChapter] = []
    for idx, parts in enumerate(chapter_dirs, start=1):
        files = by_dir.get(parts, [])
        files.sort(key=lambda p: natural_key(p.name))
        if len(files) > max_pages_per_chapter:
            raise ImportRejected(f"单章图片超过上限（{max_pages_per_chapter} 页）：{files[0].parent.name}")
        pages: list[ComicPage] = []
        issues: list[PageIssue] = list(unsupported.get(files[0].parent if files else root_path, []))
        for page_no, p in enumerate(files, start=1):
            try:
                meta = inspect_image_file(p, max_pixels=max_pixels, decode_check=decode_check)
                st = p.lstat()
                pages.append(ComicPage(
                    page_id=f"p{page_no:04d}",
                    ordinal=page_no,
                    file_path=str(p),
                    ext=meta.ext,
                    width=meta.width,
                    height=meta.height,
                    size=meta.size,
                    sha256=meta.sha256,
                    mtime_ns=st.st_mtime_ns,
                ))
            except ImageInvalid as exc:
                issues.append(PageIssue(p.name, exc.reason))
            except OSError:
                issues.append(PageIssue(p.name, "unreadable"))
        label = " / ".join(parts) if parts else (title or root_path.name)
        # Explicit chapter ordinal keeps natural-sorted page order stable.
        chapters.append(ComicChapter(
            chapter_id=f"c{idx:04d}",
            group_id="main",
            title=label,
            order=idx,
            pages=pages,
            issues=issues,
            declared_total=len(pages) + len(issues) if issues else None,
            source_dir=str(files[0].parent if files else root_path),
        ))

    if not chapters:
        raise ImportRejected("所选目录中没有找到可导入的 JPEG/PNG 图片章节。")

    warnings: list[str] = []
    if symlink_warnings:
        warnings.append(f"已忽略 {len(symlink_warnings)} 个符号链接/目录联接，未读取其目标。")

    book = ComicBook(
        work_id=f"local-{abs(hash(str(root_path))) & 0xffffffff:08x}",
        title=title or root_path.name,
        source_id="local",
        language=language,
        direction=direction if direction in ("ltr", "rtl") else "ltr",
        groups=[{"groupId": "main", "title": "本地目录"}],
        chapters=chapters,
    )
    book.work_id = f"local-{_stable_hash(str(root_path))}"
    setattr(book, "import_warnings", warnings)
    return book


def _stable_hash(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
