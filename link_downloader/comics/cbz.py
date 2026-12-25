"""CBZ writer and independent archive verifier (M02)."""

from __future__ import annotations

import hashlib
import os
import stat
import zipfile
from pathlib import Path, PurePosixPath

from .errors import ARCHIVE_CHECK_FAILED, ComicError
from .image_check import ImageInvalid, inspect_image_file
from .model import ComicChapter, ComicPage

EXT_MIME = {".jpg": "image/jpeg", ".png": "image/png"}


def page_member_name(ordinal: int, ext: str) -> str:
    return f"{ordinal:04d}{ext.lower()}"


def verify_image_unchanged(page: ComicPage, *, decode_check: bool = False) -> None:
    p = Path(page.file_path)
    try:
        st = p.lstat()
        if p.is_symlink() or not stat.S_ISREG(st.st_mode):
            raise ComicError("archive_check_failed", "图片文件已变为符号链接或不可用。")
        meta = inspect_image_file(p, expected_sha256=page.sha256, decode_check=decode_check)
    except (OSError, ImageInvalid) as exc:
        reason = getattr(exc, "reason", "missing")
        raise ComicError("archive_check_failed", f"第 {page.ordinal} 页图片已变化或损坏（{reason}），已停止成书。") from exc
    if (meta.width, meta.height, meta.size) != (page.width, page.height, page.size):
        raise ComicError("archive_check_failed", f"第 {page.ordinal} 页尺寸或大小与导入预览不一致。")


def write_cbz(chapter: ComicChapter, stage_path: str | os.PathLike[str], *,
              cancel_check=None, progress=None) -> dict:
    """Write one chapter to a staged CBZ file (streaming, uncompressed entries).

    ``stage_path`` must be an owned temporary path; publication happens only
    after ``verify_cbz`` returns OK.
    """
    if not chapter.pages:
        raise ComicError("empty_pages", f"章节「{chapter.title}」没有图片，不能导出空书。")
    stage = Path(stage_path)
    if stage.exists():
        raise ComicError("archive_check_failed", "内部暂存目标已存在，拒绝覆盖。")

    width_digits = max(4, len(str(len(chapter.pages))))
    expected = []
    total_bytes = sum(p.size for p in chapter.pages)
    try:
        with stage.open("xb") as raw:
            with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
                ordered_pages = sorted(chapter.pages, key=lambda p: p.ordinal) if isinstance(chapter, ComicChapter) else list(chapter.pages)
                for idx, page in enumerate(ordered_pages, start=1):
                    if cancel_check is not None and cancel_check():
                        raise ComicError("cancelled", "导出已取消，已保留已完成成品。")
                    verify_image_unchanged(page)
                    arcname = f"{idx:0{width_digits}d}{page.ext}"
                    info = zipfile.ZipInfo(arcname, date_time=(2024, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_STORED
                    info.external_attr = 0o600 << 16
                    with Path(page.file_path).open("rb") as src, zf.open(info, "w", force_zip64=True) as dst:
                        copied = 0
                        while True:
                            block = src.read(128 * 1024)
                            if not block:
                                break
                            dst.write(block)
                            copied += len(block)
                    if copied != page.size:
                        raise ComicError("archive_check_failed", f"第 {idx} 页读取字节数变化。")
                    expected.append((arcname, page.sha256, page.size, page.ext))
                    if progress is not None:
                        progress(idx, len(chapter.pages), total_bytes)
    except ComicError:
        stage.unlink(missing_ok=True)
        raise
    except OSError as exc:
        stage.unlink(missing_ok=True)
        raise ComicError("archive_check_failed", f"写入 CBZ 失败（空间或权限问题）：{exc.strerror or ''}".strip()) from exc

    report = verify_cbz(stage, expected_entries=expected)
    return report


def verify_cbz(cbz_path: str | os.PathLike[str], *,
               expected_entries: list[tuple[str, str, int, str]] | None = None,
               expected_pages: list[ComicPage] | None = None) -> dict:
    """Reopen a CBZ and verify ZIP structure, paths, order, count and digests."""
    if expected_entries is None and expected_pages is not None:
        width_digits = max(4, len(str(len(expected_pages))))
        ordered = sorted(expected_pages, key=lambda p: p.ordinal)
        expected_entries = [
            (f"{i:0{width_digits}d}{p.ext}", p.sha256, p.size, p.ext)
            for i, p in enumerate(ordered, start=1)
        ]
    try:
        with zipfile.ZipFile(cbz_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 压缩结构校验失败（CRC 不一致）。")
            infos = [i for i in zf.infolist() if not i.is_dir()]
            for info in zf.infolist():
                name = info.filename
                pure = PurePosixPath(name)
                if name.startswith("/") or "\\" in name or ".." in pure.parts or len(pure.parts) > 1 or ":" in name:
                    raise ComicError(ARCHIVE_CHECK_FAILED, f"CBZ 内路径不安全：{name}")
            if not infos:
                raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 为空，拒绝标记成功。")

            names: list[str] = []
            digests: list[str] = []
            previous_num = 0
            for info in infos:
                ext = Path(info.filename).suffix.lower()
                if ext not in EXT_MIME:
                    raise ComicError(ARCHIVE_CHECK_FAILED, f"CBZ 包含不支持的文件类型：{info.filename}")
                stem = Path(info.filename).stem
                if not stem.isdigit():
                    raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 页文件名未按序号命名。")
                num = int(stem)
                if num != previous_num + 1:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 页码不连续或顺序错误。")
                previous_num = num
                data_sha = hashlib.sha256()
                with zf.open(info, "r") as member:
                    head = member.read(16)
                    if not (head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n"):
                        raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 内文件并非有效 JPEG/PNG。")
                    ext_actual = ".jpg" if head[:3] == b"\xff\xd8\xff" else ".png"
                    if ext_actual != ext and not (ext == ".jpeg" and ext_actual == ".jpg"):
                        raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 文件扩展名与真实图片格式不符。")
                    data_sha.update(head)
                    count = len(head)
                    while True:
                        block = member.read(128 * 1024)
                        if not block:
                            break
                        count += len(block)
                        data_sha.update(block)
                if count != info.file_size:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 条目字节数不符。")
                names.append(info.filename)
                digests.append(data_sha.hexdigest())

            if expected_entries is not None:
                exp_names = [e[0] for e in expected_entries]
                if names != exp_names or digests != [e[1] for e in expected_entries]:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "CBZ 条目顺序或内容摘要与输入不一致。")
            return {
                "ok": True,
                "format": "cbz",
                "pageCount": len(names),
                "entries": names,
                "sha256": digests,
                "fileSha256": _file_sha256(Path(cbz_path)),
                "bytes": Path(cbz_path).stat().st_size,
            }
    except zipfile.BadZipFile as exc:
        raise ComicError(ARCHIVE_CHECK_FAILED, "文件不是有效的 CBZ（ZIP）归档。") from exc


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(256 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()
