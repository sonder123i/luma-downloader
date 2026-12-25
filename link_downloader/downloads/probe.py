"""File metadata probing, safe filename derivation and content classification."""
from __future__ import annotations

import email.utils
import re
from dataclasses import dataclass, field, asdict
from urllib.parse import unquote, urlsplit

from .. import filename_safe, output_plan
from .errors import DownloadError
from .transport import open_url, read_limited, redact_url

MAX_FILENAME_CHARS = 180
ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz", ".tgz", ".zst", ".cab", ".iso"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".epub", ".csv", ".json"}
SOFTWARE_EXTS = {".exe", ".msi", ".apk", ".dmg", ".deb", ".rpm", ".appimage"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".avif", ".tiff"}
AUDIO_EXTS = {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".ts"}
CD_FILENAME_STAR = re.compile(r"filename\*\s*=\s*([^']*)'([^']*)'([^;\r\n]+)", re.I)


@dataclass
class ResourceInfo:
    url: str
    display_url: str
    filename: str
    size: int | None = None
    mime_type: str = ""
    range_supported: bool = False
    resume_supported: bool = False
    etag: str = ""
    last_modified: str = ""
    category: str = "other"
    is_html: bool = False
    redirect_count: int = 0
    probe_method: str = "HEAD"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def strong_tag(tag: str | None) -> str:
    if isinstance(tag, str) and re.fullmatch(r'"[!#-~]{0,512}"', tag) and tag != '""':
        return tag
    return ""


def filename_from_headers(headers, url: str) -> str:
    cd = headers.get("Content-Disposition") if headers is not None else None
    candidate = ""
    if cd:
        star = CD_FILENAME_STAR.search(cd)
        if star:
            charset, _lang, value = star.groups()
            try:
                from urllib.parse import unquote_to_bytes
                raw = unquote_to_bytes(value.strip().strip('"'))
                candidate = raw.decode(charset or "utf-8", errors="replace")
            except Exception:
                candidate = ""
        if not candidate:
            m = re.search(r'filename\s*=\s*"([^"]+)"', cd, re.I)
            if not m:
                m = re.search(r"filename\s*=\s*([^;\s]+)", cd, re.I)
            if m:
                candidate = m.group(1)
    if not candidate:
        path = urlsplit(url).path
        candidate = unquote(path.rsplit("/", 1)[-1]) if path and not path.endswith("/") else ""
    return safe_filename(candidate)


def safe_filename(raw: str, default: str = "download") -> str:
    text = str(raw or "").strip().replace("..", "_")
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip().rstrip(". ")
    text = text.lstrip(".") or default
    dot = text.rfind(".")
    if dot > 0 and 0 < len(text) - dot - 1 <= 12:
        stem, ext = text[:dot], text[dot + 1:]
        clean_stem = filename_safe.sanitize_windows_name(stem, default)
        ext_part = "." + re.sub(r"[^a-zA-Z0-9]", "", ext)[:10]
    else:
        clean_stem = filename_safe.sanitize_windows_name(text, default)
        ext_part = ""
    budget = max(16, MAX_FILENAME_CHARS - len(ext_part))
    clean_stem = clean_stem[:budget].rstrip(". ") or default
    return clean_stem + ext_part


def categorize(filename: str, mime: str = "") -> str:
    ext = ("." + filename.rsplit(".", 1)[1].lower()) if "." in filename else ""
    if ext in ARCHIVE_EXTS:
        return "archive"
    if ext in SOFTWARE_EXTS or mime in ("application/x-msdownload", "application/vnd.android.package-archive"):
        return "software"
    if ext in DOC_EXTS or (mime.startswith("text/") and mime != "text/html"):
        return "document"
    if ext in IMAGE_EXTS or mime.startswith("image/"):
        return "image"
    if ext in AUDIO_EXTS or mime.startswith("audio/"):
        return "audio"
    if ext in VIDEO_EXTS or mime.startswith("video/"):
        return "video"
    return "other"


def _parse_size(raw: str | None) -> int | None:
    if raw and re.fullmatch(r"[0-9]{1,18}", raw.strip()):
        return int(raw.strip())
    return None


def _parse_cr_total(cr: str | None) -> int | None:
    if not cr:
        return None
    m = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", cr.strip(), re.I)
    if not m:
        return None
    start, end, total = int(m.group(1)), int(m.group(2)), m.group(3)
    if end < start or (total != "*" and (int(total) <= end or int(total) <= 0)):
        return None
    return int(total) if total != "*" else None


def _parse_cr_start(cr: str | None) -> int | None:
    if not cr:
        return None
    m = re.match(r"bytes\s+(\d+)-", cr.strip(), re.I)
    return int(m.group(1)) if m else None


def _fill_from_response(info: ResourceInfo, response, size_from_head: int | None, final_url: str):
    h = response.headers
    etag = strong_tag(h.get("ETag"))
    lm = h.get("Last-Modified") or ""
    ct = (h.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    cl = _parse_size(h.get("Content-Length"))
    info.url = final_url
    info.display_url = redact_url(final_url)
    info.etag = etag
    info.last_modified = lm
    if ct:
        info.mime_type = ct
    if cl is not None and response.status == 200:
        info.size = cl
    info.is_html = ct in ("text/html", "application/xhtml+xml")


def probe_resource(url: str, *, headers: dict | None = None, timeout: float = 12.0,
                   resolver=None, allow_html: bool = False) -> ResourceInfo:
    """Probe URL metadata without ever downloading the whole body.

    Order: HEAD -> (fallback on 403/405/501 or unknown length) ranged GET 0-0
    (reads at most 4 KiB and closes immediately, never a full large transfer).
    """
    filename = safe_filename(unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or "download")
    info = ResourceInfo(url=url, display_url=redact_url(url), filename=filename)
    head_failed = False
    try:
        resp, final_url, _origin = open_url(url, method="HEAD", headers=headers,
                                           timeout=timeout, resolver=resolver)
        try:
            h = resp.headers
            if resp.status in (405, 501, 400) or (resp.status in (401, 403)):
                head_failed = True
            elif resp.status >= 400:
                from .errors import from_http
                raise from_http(resp.status)
            else:
                info.probe_method = "HEAD"
                info.filename = filename_from_headers(h, final_url)
                info.url = final_url
                info.display_url = redact_url(final_url)
                info.etag = strong_tag(h.get("ETag"))
                info.last_modified = h.get("Last-Modified") or ""
                info.mime_type = (h.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                info.size = _parse_size(h.get("Content-Length"))
                accept_ranges = (h.get("Accept-Ranges") or "").strip().lower()
                info.is_html = info.mime_type in ("text/html", "application/xhtml+xml")
                # Tentative Range support from HEAD; verified with ranged GET below.
                info.range_supported = accept_ranges == "bytes" and bool(info.etag)
        finally:
            resp.close()
    except DownloadError as exc:
        if exc.code in ("network_blocked", "invalid_url"):
            raise
        head_failed = True

    if head_failed or info.size is None or info.range_supported:
        # Verify range support or obtain size via bytes=0-0 when needed.
        need_range_check = info.range_supported or (not head_failed and info.size is None) or head_failed
        if head_failed or info.size is None or info.range_supported:
            resp, final_url, _origin = open_url(url, method="GET", headers=headers,
                                                timeout=timeout, max_redirects=5, resolver=resolver,
                                                byte_range="bytes=0-0")
            try:
                h = resp.headers
                if resp.status in (401, 403, 404, 410, 429) or resp.status >= 500:
                    from .errors import from_http
                    raise from_http(resp.status, __import__("link_downloader.downloads.transport", fromlist=["retry_after_seconds"]).retry_after_seconds(h))
                if resp.status == 206:
                    cr = h.get("Content-Range")
                    total = _parse_cr_total(cr)
                    start = _parse_cr_start(cr)
                    etag = strong_tag(h.get("ETag"))
                    # Do not trust a weak or mismatched ETag for multi-segment.
                    if start == 0 and total is not None:
                        info.size = total
                        info.range_supported = True
                    else:
                        info.range_supported = False
                    if etag:
                        info.etag = etag
                    info.mime_type = (h.get("Content-Type") or info.mime_type).split(";", 1)[0].strip().lower()
                    info.filename = filename_from_headers(h, final_url) if h.get("Content-Disposition") else info.filename
                    if head_failed or info.probe_method == "GET-0-0":
                        info.probe_method = "GET-0-0"
                    # Read at most 256 bytes to confirm body exists; never full body.
                    read_limited(resp, 256)
                elif resp.status == 200:
                    cl = _parse_size(h.get("Content-Length"))
                    if info.size is None:
                        info.size = cl
                    if info.probe_method != "HEAD" or head_failed:
                        info.filename = filename_from_headers(h, final_url)
                        info.mime_type = (h.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                        info.is_html = info.mime_type in ("text/html", "application/xhtml+xml")
                    info.range_supported = False
                    prefix = read_limited(resp, 4096)
                    if not info.mime_type and prefix.startswith((b"\x1f\x8b", b"PK\x03\x04", b"MZ", b"\x7fELF")):
                        info.mime_type = "application/octet-stream"
                elif resp.status == 416:
                    cr_total = None
                    m = re.search(r"/(\d+)", h.get("Content-Range", ""))
                    if m:
                        cr_total = int(m.group(1))
                    info.size = cr_total if cr_total is not None else info.size
                    if info.size == 0:
                        info.range_supported = False
            finally:
                resp.close()

    if info.filename == "download":
        info.filename = safe_filename(unquote(urlsplit(info.url).path.rsplit("/", 1)[-1]) or "download")
    info.category = categorize(info.filename, info.mime_type)
    info.resume_supported = info.range_supported and info.size is not None and bool(info.etag)
    if not info.range_supported:
        info.notes.append("服务器不支持或未能确认 Range，将使用单连接顺序下载。")
    if info.is_html and not allow_html:
        # HTML login/interstitial pages must not be saved as binaries (even if named .exe/.zip).
        raise DownloadError("not_a_file", "服务器返回了网页（text/html）而非文件，请确认链接是否为直链。")
    return info
