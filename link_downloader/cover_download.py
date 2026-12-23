"""Download one cover image declared by a single video's metadata.

The cover address is supplied by the locked yt-dlp extractor and lives only in
the worker process.  This module performs exactly one resource request through
the shared public transport in :mod:`link_downloader.web_media`: validated
public DNS/TLS, default HTTPS port, same-origin redirects, no cookie and no
global authorization header.  Only the three base image formats are accepted,
checked by their format signature and saved with the extension declared by the
response MIME type.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from . import web_media

COVER_LIMIT = 16 * 1024 * 1024

NO_COVER = "这个视频没有可用的封面图片。"
COVER_INVALID = "封面地址无效，无法下载。"
COVER_STATUS = "封面服务器返回异常，无法下载。"
COVER_TYPE = "封面格式不支持或内容不匹配，无法下载。"
COVER_TOO_LARGE = "封面图片超过 16 MiB，无法下载。"
COVER_EMPTY = "封面图片为空，无法下载。"
COVER_TRUNCATED = "封面图片不完整，无法下载。"
COVER_FAILED = "封面下载失败，请重试。"

COVER_ACCEPT = "image/jpeg,image/png,image/webp"

# MIME -> (file extension, base format signature).  WebP needs two disjoint
# anchors in the RIFF header.
_FORMATS = {
    "image/jpeg": ("jpg", b"\xff\xd8\xff"),
    "image/png": ("png", b"\x89PNG\r\n\x1a\n"),
    "image/webp": ("webp", None),
}


def _https_url(url):
    """True for a site-declared address the cover transport may request."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parts = urlsplit(url.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        return False
    return (
        parts.scheme.lower() == "https"
        and bool(host)
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and all(0x20 < ord(char) < 0x7F for char in (parts.path + parts.query))
    )


def _host_allowed(host):
    """The shared resolver/TLS boundary already enforces a public host."""
    return bool(host)


def _valid_size(width, height):
    return (
        isinstance(width, int) and not isinstance(width, bool)
        and isinstance(height, int) and not isinstance(height, bool)
        and width > 0 and height > 0
    )


def _cover_candidate(value):
    # Bilibili returns http://iN.hdslb.com/bfs/archive/... in videoData.pic.
    # Upgrade just these CDN paths before validation. Never request plaintext.
    if isinstance(value, str):
        value = value.strip()
        for host in ("i0.hdslb.com", "i1.hdslb.com", "i2.hdslb.com", "i3.hdslb.com"):
            if value.startswith((f"http://{host}/bfs/archive/", f"//{host}/bfs/archive/")):
                return "https:" + value.removeprefix("http:")
    return value


def pick_thumbnail(info):
    """Return one deterministic, requestable cover URL from ``info`` or None.

    The extractor's top-level ``thumbnail`` wins when it is usable.  Otherwise
    every legal ``thumbnails`` entry is ranked by valid width/height first,
    then pixel area, then URL text so the choice never depends on site order.
    """
    if not isinstance(info, dict):
        return None
    preferred = _cover_candidate(info.get("thumbnail"))
    if _https_url(preferred):
        return preferred.strip()
    entries = info.get("thumbnails")
    if not isinstance(entries, (list, tuple)):
        return None
    candidates = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        url = _cover_candidate(entry.get("url"))
        if not _https_url(url):
            continue
        width, height = entry.get("width"), entry.get("height")
        valid = _valid_size(width, height)
        area = width * height if valid else 0
        candidates.append((url.strip(), valid, area))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (not item[1], -item[2], item[0]))
    return candidates[0][0]


def _matches(body, signature):
    if signature is not None:
        return body.startswith(signature)
    return (
        len(body) >= 12
        and body[:4] == b"RIFF"
        and body[8:12] == b"WEBP"
    )


def _read_body(response):
    if response.content_length == 0:
        raise web_media.WebMediaError(COVER_EMPTY)
    try:
        return web_media.read_body(response, COVER_LIMIT)
    except web_media.WebMediaError as error:
        if str(error) == web_media.PAGE_TOO_LARGE:
            raise web_media.WebMediaError(COVER_TOO_LARGE) from error
        if str(error) == web_media.PAGE_FAILED:
            raise web_media.WebMediaError(COVER_TRUNCATED) from error
        raise web_media.WebMediaError(COVER_FAILED) from error


def _discard(path):
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass


def download_cover(url, stage, *, title, progress=None):
    """Fetch one declared cover into ``stage`` and return its final filename.

    The bytes are first written to a private part file and then atomically
    published under a safe stem inside ``stage``; every failure removes the
    part file.  The worker reports only the resulting filename.
    """
    if not _https_url(url):
        raise web_media.WebMediaError(COVER_INVALID)
    if progress is not None:
        progress("正在下载封面…", None)
    body, extension = fetch_image(url)
    part = None
    try:
        stem = web_media.safe_stem(title if isinstance(title, str) else "", "cover")
        filename = f"{stem}.{extension}"
        part = Path(stage) / f".cover-{uuid4().hex}.part"
        part.write_bytes(body)
        part.replace(Path(stage) / filename)
        return filename
    except OSError:
        _discard(part)
        raise web_media.WebMediaError(COVER_FAILED) from None
    except BaseException:
        _discard(part)
        raise



def fetch_image(url, *, allowed=_host_allowed):
    """Validate and read in memory, without persisting an original preview."""
    if not _https_url(url):
        raise web_media.WebMediaError(COVER_INVALID)
    _final, response = web_media.open_public(
        url.strip(),
        allow_query=True,
        accept=COVER_ACCEPT,
        page=False,
        allowed=allowed,
        message=COVER_INVALID,
    )
    try:
        if response.status != 200:
            raise web_media.WebMediaError(COVER_STATUS)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in {"", "identity"}:
            raise web_media.WebMediaError(COVER_TYPE)
        declared = web_media.declared_type(response.headers.get("content-type", ""))
        expected = _FORMATS.get(declared)
        if expected is None:
            raise web_media.WebMediaError(COVER_TYPE)
        length = response.content_length
        if length is not None and length > COVER_LIMIT:
            raise web_media.WebMediaError(COVER_TOO_LARGE)
        body = _read_body(response)
        if not body:
            raise web_media.WebMediaError(COVER_EMPTY)
        extension, signature = expected
        if not _matches(body, signature):
            raise web_media.WebMediaError(COVER_TYPE)
        return body, extension
    finally:
        response.close()
