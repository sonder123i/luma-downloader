"""Durable, validated prefixes for yt-dlp's native HTTP file downloader."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from . import dash_resume
from .media_resume import Checkpoint, fingerprint, strong_tag

STEP = 1024 * 1024


class ChangedSource(Exception):
    """The resumed response cannot be joined to the verified prefix."""


def eligible(info, params):
    if (info.get("protocol") not in ("http", "https") or not info.get("id")
            or not info.get("format_id") or params.get("test") or params.get("nopart")
            or not params.get("continuedl", True) or params.get("http_chunk_size")
            or (info.get("downloader_options") or {}).get("http_chunk_size")
            or any(info.get(k) for k in ("is_live", "has_drm", "requested_formats",
                                         "fragments", "request_data", "is_from_start"))
            or any(k.lower() in ("range", "if-range") for k in (info.get("http_headers") or {}))):
        return False
    from yt_dlp.downloader import get_suitable_downloader
    from yt_dlp.downloader.http import HttpFD
    return get_suitable_downloader(info, params) is HttpFD


def resource(url, extractor):
    # A strong ETag is only meaningful within the same resource. Allow Bilibili
    # to switch CDN nodes (.bilivideo.com/.bilivideo.cn) for the same path,
    # never arbitrary host changes.
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    if (p.scheme == "https"
            and (host.endswith(".bilivideo.com") or host.endswith(".bilivideo.cn"))
            and extractor.lower() == "bilibili" and p.port in (None, 443)
            and p.username is None and p.path not in ("", "/")):
        return "https://bilivideo.com" + p.path
    return url


class FileState:
    def __init__(self, task_id, name, info):
        self.part = Path(str(name) + ".part")
        lane = "audio" if info.get("vcodec") == "none" else "video"
        self.extractor = str(info.get("extractor_key") or "")
        identity = [info.get(k) for k in ("id", "format_id", "extractor_key", "ext",
                                           "acodec", "vcodec", "height", "width", "language")]
        identity.append(resource(info["url"], self.extractor))
        self.point = Checkpoint(self.part.parent.parent, task_id, json.dumps(identity))
        self.point.part, self.point.meta, self.point.temp = dash_resume._paths(
            self.part.parent.parent, task_id, lane)
        self.enabled = True
        self.validated = False

    def restore(self):
        pt = self.point
        try:
            if pt.restore(2**63 - 1):
                with pt.part.open("r+b") as f:
                    f.truncate(pt.offset)
                # A stale part in this task-owned stage can block the hard link.
                # It is not a finished product: remove it and reuse the verified
                # checkpoint rather than falling back to an unverified append.
                if self.part.is_file() and not self.part.is_symlink():
                    self.part.unlink(missing_ok=True)
                os.link(pt.part, self.part)
        except OSError:
            self.enabled = False
            pt.offset = 0

    def open(self, request, opener):
        pt = self.point
        start = None
        # A local checkpoint write failure must not disable If-Range on an
        # in-process retry that still appends to the current part.
        if pt.offset or self.validated:
            match = re.fullmatch(r"bytes=(\d+)-", request.headers.get("Range", ""))
            if not match or int(match[1]) < pt.offset:
                raise ChangedSource
            start = int(match[1])
            request.headers["If-Range"] = pt.tag
        from yt_dlp.networking.exceptions import HTTPError
        try:
            response = opener(request)
        except HTTPError as exc:
            if start is not None and exc.status == 416:
                exc.close()
                raise ChangedSource from None
            raise
        h = response.headers
        length = h.get("Content-Length", "")
        tag = h.get("ETag")
        supported = (strong_tag(tag) and tag != '""' and re.fullmatch(r"[1-9][0-9]{0,17}", length)
                     and h.get("Content-Encoding", "identity").lower() == "identity"
                     and not h.get("Transfer-Encoding"))
        target = fingerprint(resource(response.url, self.extractor))
        if start is not None:
            from .media_ranges import same_etag
            if not (supported and response.status == 206 and pt.target == target
                    and same_etag(pt.tag, tag) and start < pt.size and int(length) == pt.size - start
                    and h.get("Content-Range") == f"bytes {start}-{pt.size-1}/{pt.size}"):
                response.close()
                raise ChangedSource
            self.validated = True
        elif (self.enabled and supported and response.status == 200 and not h.get("Content-Range")
              and int(length) > STEP and h.get("Accept-Ranges", "").lower() != "none"):
            pt.size, pt.tag, pt.target = int(length), tag, target
            self.validated = True
        else:
            self.enabled = False
        return response

    def observe(self, event):
        """Track only bytes readable from the actual part, never the callback counter."""
        pt = self.point
        if (not self.enabled or not self.validated or event.get("status") != "downloading"
                or event.get("tmpfilename") != str(self.part)
                or (event.get("downloaded_bytes") or 0) < pt.offset + STEP):
            return False
        # Save the first prefix promptly, then amortize flushes on large files.
        if pt.offset and pt.size >= 64 * STEP and event["downloaded_bytes"] - pt.offset < 8 * STEP:
            return False
        try:
            size = self.part.stat().st_size
            if size <= pt.offset or size >= pt.size or self.part.is_symlink():
                return False
            first = pt.offset == 0
            if first:
                pt.clear()
                os.link(self.part, pt.part)
            with self.part.open("r+b") as f:
                f.seek(pt.offset)
                for chunk in iter(lambda: f.read(STEP), b""):
                    pt.digest.update(chunk)
                pt.save(f)
            return first and pt.offset > 0
        except OSError:
            self.enabled = False
            return False
