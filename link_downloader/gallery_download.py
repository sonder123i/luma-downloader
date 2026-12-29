"""Shared atomic staging downloader for public gallery modules (Phase 5 D01).

Unifies identical HTTP open, status/encoding/MIME/length checks, paced streaming
write to exclusive ``.part`` file, chunked integrity verification, optional
extension sniffing, and atomic promotion across douyin, x, instagram, kuaishou,
and xiaohongshu gallery modules while preserving every platform's own error
class, allowed-host predicate, filename builder, and user-facing error text.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from . import web_media


def discard_part(path: Path | None) -> None:
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass


def download_gallery_resource(
    *,
    url: str,
    family: str,
    label: str,
    stage: Path,
    allowed_host: Callable[[str], bool],
    filename_fn: Callable[[str], str],
    error_cls: type[Exception],
    resource_blocked: str,
    media_failed: str,
    media_type: str,
    media_too_large: str,
    media_empty: str,
    progress=None,
    pacer=None,
    sniff_extension: bool = False,
    media_mod=None,
) -> str:
    """Download one public gallery media resource atomically into ``stage``."""
    wm = web_media if media_mod is None else media_mod
    try:
        _final, response = wm.open_public(
            url,
            allow_query=True,
            accept=f"{family}*",
            page=False,
            allowed=allowed_host,
            message=resource_blocked,
        )
    except wm.WebMediaError as error:
        raise error_cls(media_failed) from error

    last = [0.0]

    def report(percent: int) -> None:
        if progress is None:
            return
        now = time.monotonic()
        if now - last[0] < wm.PROGRESS_INTERVAL:
            return
        last[0] = now
        progress(label, percent)

    total = 0
    part: Path | None = None
    try:
        try:
            if response.status != 200:
                raise error_cls(media_failed)
            encoding = response.headers.get("content-encoding", "identity")
            if encoding.strip().lower() not in {"", "identity"}:
                raise error_cls(media_failed)
            content_type = response.headers.get("content-type", "")
            if not wm.declared_type(content_type).startswith(family):
                raise error_cls(media_type)
            length = response.content_length
            needs_check = length is None or response.chunked
            if length is not None and length > wm.MEDIA_LIMIT:
                raise error_cls(media_too_large)
            filename = filename_fn(content_type)
            part = stage / f".{filename}.part"
            if progress is not None:
                progress(label, 0)
            with open(part, "xb") as handle:
                for chunk in response.body_chunks(wm.MEDIA_LIMIT):
                    if pacer is not None:
                        pacer.consume(len(chunk))
                    total += len(chunk)
                    handle.write(chunk)
                    if length:
                        report(min(99, int(total * 100 / length)))
        finally:
            response.close()
        if total <= 0:
            raise error_cls(media_empty)
        if length is not None and total != length:
            raise error_cls(media_failed)
        if needs_check:
            try:
                wm.verify_media_integrity(part, filename)
            except wm.WebMediaError as error:
                raise error_cls(str(error)) from error
        if sniff_extension:
            with open(part, "rb") as handle:
                real_ext = wm.sniff_ext(handle.read(16))
            if real_ext:
                cur_ext = Path(filename).suffix.lower()
                if cur_ext == ".jpeg":
                    cur_ext = ".jpg"
                if real_ext != cur_ext:
                    filename = f"{Path(filename).stem}{real_ext}"
        part.replace(stage / filename)
    except wm.WebMediaError as error:
        discard_part(part)
        if str(error) == wm.PAGE_TOO_LARGE:
            raise error_cls(media_too_large) from error
        raise error_cls(media_failed) from error
    except OSError as error:
        discard_part(part)
        raise error_cls(media_failed) from error
    except BaseException:
        discard_part(part)
        raise
    return filename
