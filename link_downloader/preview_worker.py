"""Optional second phase of an inspect worker. Never emit a source image URL."""
import base64
import hashlib
import re
from datetime import datetime

from .cover_download import pick_thumbnail, fetch_image
from .result_tools import extra_details
from . import video_output


def label(value):
    if not isinstance(value, str) or re.search(r"(?i)://|www\.|[?&]([a-z_]+)=", value):
        return ""
    return " ".join(value.split())[:100]


def details(info):
    date = info.get("upload_date")
    published = ""
    if isinstance(date, str) and re.fullmatch(r"[0-9]{8}", date):
        try:
            published = datetime.strptime(date, "%Y%m%d").date().isoformat()
        except ValueError:
            pass
    return dict(platform=label(info.get("extractor_key")) or label(info.get("extractor")),
                author=label(info.get("uploader")) or label(info.get("channel")),
                published=published)


def thumbnail(body, extension, *, edge=384):
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
    from PySide6.QtGui import QImageReader, QImage
    buffer = QBuffer()
    buffer.setData(QByteArray(body))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, b"jpeg" if extension == "jpg" else extension.encode())
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    if (size.isEmpty() or max(size.width(), size.height()) > 8192
            or size.width() * size.height() > 16_000_000):
        return {}
    if max(size.width(), size.height()) > edge:
        reader.setScaledSize(size.scaled(edge, edge, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull() or max(image.width(), image.height()) > edge:
        return {}
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return dict(width=image.width(), height=image.height(),
                rgba=base64.b64encode(image.constBits()).decode("ascii"))


def _estimate_hls_audio(fmt, info):
    """Estimate standalone HLS audio size at 128 kbps when bitrate/size are absent."""
    protocol = str(fmt.get("protocol") or "").lower()
    if "m3u8" not in protocol:
        return None
    acodec = str(fmt.get("acodec") or "").lower()
    if acodec in ("", "none") or acodec.startswith(("flac", "alac", "ec-3", "ac-3", "eac3")):
        return None
    raw_duration = info.get("duration")
    if isinstance(raw_duration, bool) or not isinstance(raw_duration, (int, float)) or raw_duration <= 0:
        return None
    tbr = fmt.get("tbr") or fmt.get("abr")
    if not isinstance(tbr, bool) and isinstance(tbr, (int, float)) and tbr > 0:
        est = int(tbr * 1000 / 8 * raw_duration)
        return est if 0 < est < 2**60 else None
    est = int(16000 * raw_duration)
    return est if 0 < est < 2**60 else None


def size_estimates(info):
    """Per-height size of the candidate shown for that height.

    The same H.264-first rule as :func:`quality_details.build` picks the
    candidate, so the advertised size matches the advertised codec instead of
    the last (AV1/HEVC) format yt-dlp happened to order last.  Never count
    video alone as a merged file.
    """
    formats = info.get("formats") or [info]
    if not isinstance(formats, (list, tuple)) or info.get("is_live"):
        return {}
    audio = None
    selected = video_output.merge_audio(formats, bili_default=video_output.bili_preview(info))
    chosen = {}
    for fmt in formats:
        if not isinstance(fmt, dict) or fmt.get("has_drm"):
            continue
        size = fmt.get("filesize") or fmt.get("filesize_approx")
        size = size if type(size) is int and 0 < size < 2**60 else None
        if fmt.get("vcodec") == "none":
            if fmt is selected:
                audio = size if size is not None else _estimate_hls_audio(fmt, info)
            continue
        height = fmt.get("height")
        if type(height) is int and height > 0:
            key = str(height)
            current = chosen.get(key)
            if current is None or video_output.preference_key(fmt) > video_output.preference_key(current[2]):
                chosen[key] = (size, fmt.get("acodec"), fmt)
    sizes = {}
    for key, (size, codec, _fmt) in chosen.items():
        if size and codec and (codec != "none" or audio):
            sizes[key] = size + (audio if codec == "none" else 0)
    if chosen:
        best = max(chosen, key=int)
        if best in sizes:
            sizes["auto"] = sizes[best]
    return sizes


def _lan_default_headers_only(headers):
    if headers is None:
        return True
    if not isinstance(headers, dict):
        return False
    if not headers:
        return True
    # yt-dlp chooses its default User-Agent in this worker process at import time.
    from yt_dlp.utils.networking import std_headers

    allowed = {"user-agent", "accept", "accept-language", "sec-fetch-mode"}
    return all(isinstance(name, str) and name.lower() in allowed
               and isinstance(value, str) and value == std_headers.get(name)
               for name, value in headers.items())


def _lan_direct_files(info, result):
    """Expose only public progressive MP4s without site-specific headers or cookies."""
    from .lan_sync.protocol import sanitize_handoff_url
    from .public_network import check_syntax, BlockedAddress

    if (result.get("permission") != "public" or info.get("is_live") or info.get("is_private")
            or info.get("availability") not in (None, "public") or info.get("has_drm")
            or info.get("cookies") or info.get("cookiejar")
            or not _lan_default_headers_only(info.get("http_headers"))):
        return {}
    files = {}
    heights = result.get("heights") or []
    for fmt in info.get("formats") or [info]:
        if not isinstance(fmt, dict):
            continue
        height = fmt.get("height")
        if (type(height) is not int or height not in heights
                or fmt.get("ext") != "mp4" or fmt.get("protocol") not in (None, "https")
                or fmt.get("has_drm") or fmt.get("fragments") or fmt.get("manifest_url")
                or any(fmt.get(k) in (None, "", "none", "unknown") for k in ("acodec", "vcodec"))
                or fmt.get("cookies") or fmt.get("cookiejar")
                or not _lan_default_headers_only(fmt.get("http_headers"))):
            continue
        raw_url = fmt.get("url")
        url = sanitize_handoff_url(raw_url)
        # Query strings and fragments may carry short-lived grants or provider-specific signatures.
        if not url or not url.startswith("https://") or "?" in url or "#" in url:
            continue
        try:
            check_syntax(url)
        except BlockedAddress:
            continue
        size = fmt.get("filesize")
        entry = {"url": url, "size": size if type(size) is int and size > 0 else -1}
        # Prefer the highest bitrate / most complete progressive candidate at the same height.
        if str(height) not in files or (fmt.get("tbr") or 0) > (files[str(height)].get("_tbr") or 0):
            entry["_tbr"] = fmt.get("tbr") or 0
            files[str(height)] = entry
    for v in files.values():
        v.pop("_tbr", None)
    return files


def deliver(info, result, request, send):
    from .quality_details import build
    from .video_details import build as build_video_details

    if request.get("lan_direct_files") is True:
        result = dict(result, lan_files=_lan_direct_files(info, result))
    url = pick_thumbnail(info)
    key = hashlib.sha256(url.encode("utf8")).hexdigest() if url else ""
    send("metadata", **result, **details(info), **extra_details(info),
         cover_key=key, sizes=size_estimates(info),
         quality_details=build(info), video_details=build_video_details(info))
    pixels = {}
    if request.get("lan_direct_files") is not True and url and key not in request.get("cached", []):
        try:
            pixels = thumbnail(*fetch_image(url))
        except Exception:
            # Loading artwork must never change an already successful parse.
            pass
    send("result", **pixels)
