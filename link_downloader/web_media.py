"""Inspect one public HTML page and download a declared video or audio file.

This module owns the whole web-media path: the independent HTTP transport, the
public-address boundary, the tiny HTML scan and the bounded media download. It
has no Qt dependency and never reads the browser's cookies, a saved session or
an environment proxy: every request is a fresh socket to the validated
addresses returned by :func:`resolve_public_host`.

Only content the page itself declares is considered: ``<video src>``,
``<audio src>`` and the ``<source src>`` children of those two elements. No
JavaScript runs, no iframe or image is followed, no hidden endpoint is probed
and only known direct-file extensions are accepted.
"""

from __future__ import annotations

import errno
import ipaddress
import os
import posixpath
import re
import socket
import ssl
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlsplit, urlunsplit

from .media_resume import Checkpoint, strong_tag
from . import social_media
from .media_ranges import MAX_CONNECTIONS, MINIMUM, RateLimit, SingleConnection, ordered_blocks
from .output_verify import DEMUXERS, MediaCheckFailed, MediaCheckUnavailable, verify_demux

ENGINE_DIR = Path(__file__).resolve().parents[1] / ".tools" / "bin"

HTML_LIMIT = 1024 * 1024
MEDIA_LIMIT = 256 * 1024 * 1024
MAX_ENTRIES = 50
MAX_REDIRECTS = 5
HEADER_LIMIT = 64 * 1024
PIECE_SIZE = 64 * 1024
TIMEOUT = 20.0
PROGRESS_INTERVAL = 0.15

DEFAULT_PORTS = {"http": 80, "https": 443}
VIDEO_EXTENSIONS = frozenset({
    "3gp", "avi", "flv", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "ogv",
    "ts", "webm", "wmv",
})
AUDIO_EXTENSIONS = frozenset({
    "aac", "flac", "m4a", "mp3", "oga", "ogg", "opus", "wav",
})
KIND_EXTENSIONS = {"video": VIDEO_EXTENSIONS, "audio": AUDIO_EXTENSIONS}
KIND_LABELS = {"video": "视频", "audio": "音频"}
HTML_TYPES = ("text/html", "application/xhtml+xml")

INVALID_PAGE = "请输入一条有效的 HTTP 或 HTTPS 网页地址。"
INVALID_MEDIA = "这个媒体地址无效，无法下载。"
BLOCKED_PAGE = "该网页地址不允许访问。"
BLOCKED_MEDIA = "该媒体地址不允许访问。"
UNRESOLVED_PAGE = "无法解析网页地址，请检查网络后重试。"
UNRESOLVED_MEDIA = "无法解析媒体地址，请检查网络后重试。"
CONNECT_FAILED = "无法连接网页，请检查网络后重试。"
MEDIA_CONNECT_FAILED = "无法连接媒体服务器，请检查网络后重试。"
SECURE_FAILED = "无法建立安全连接，请检查网络后重试。"
PAGE_FAILED = "无法读取网页内容，请检查链接后重试。"
PAGE_ACCESS = "该网页访问受限，无法识别。"
NOT_HTML = "该地址不是网页，或网页无法读取。"
PAGE_TOO_LARGE = "网页内容过大，无法识别。"
REDIRECT_PAGE = "网页跳转异常，无法识别。"
REDIRECT_MEDIA = "媒体地址跳转异常，无法下载。"
MEDIA_TYPE = "该地址不是可下载的视频或音频。"
MEDIA_TOO_LARGE = "媒体文件超过 256 MiB，无法下载。"
MEDIA_EMPTY = "媒体文件为空，无法下载。"
MEDIA_FAILED = "媒体下载失败，请重试。"
MEDIA_CHECK_FAILED = "媒体文件校验未通过，可能不完整或已损坏，未保存。"
MEDIA_CHECK_UNAVAILABLE = "无法校验媒体文件完整性，未保存，请稍后重试。"

_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_META_CHARSET = re.compile(rb"charset\s*=\s*[\"']?([A-Za-z0-9._-]+)", re.IGNORECASE)
_WINDOWS_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{number}" for number in range(1, 10)),
    *(f"lpt{number}" for number in range(1, 10)),
})
_WINDOWS_BAD = frozenset('<>:"/\\|?*')


class WebMediaError(Exception):
    """A fixed, displayable message that never echoes the source response."""


class RequestLimited(WebMediaError):
    """The site requires a pause. Do not probe alternate addresses."""


def check_request_limit(response):
    if response.status == 412:
        raise RequestLimited("请在站点完成安全验证后再试。")
    if response.status == 429 or (response.status == 503 and "retry-after" in response.headers):
        raise RequestLimited("站点暂时限制了请求，请稍后手动重试。")


class _ExpiredShare(WebMediaError):
    pass


_MEDIA_MESSAGES = {
    BLOCKED_PAGE: BLOCKED_MEDIA,
    UNRESOLVED_PAGE: UNRESOLVED_MEDIA,
    CONNECT_FAILED: MEDIA_CONNECT_FAILED,
    PAGE_FAILED: MEDIA_FAILED,
    PAGE_TOO_LARGE: MEDIA_TOO_LARGE,
}


class _Target:
    """One validated HTTP(S) origin, path and query."""

    __slots__ = ("scheme", "host", "port", "path")

    def __init__(self, scheme, host, port, path):
        self.scheme = scheme
        self.host = host
        self.port = port
        self.path = path

    @property
    def origin(self):
        return (self.scheme, self.host, self.port)

    @property
    def authority(self):
        return f"[{self.host}]" if ":" in self.host else self.host

    @property
    def url(self):
        return f"{self.scheme}://{self.authority}{self.path}"

    @property
    def host_header(self):
        return self.authority


def _malformed_authority(netloc):
    """True for an explicit empty port, which ``urlsplit`` reports as None."""
    return netloc.rsplit("@", 1)[-1].endswith(":")


def _valid_host(host):
    """Accept a public IP literal or a plain ASCII DNS name, nothing else."""
    if not host or not host.isascii():
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if len(host) > 253 or host.endswith("."):
        return False
    return all(_HOST_LABEL.fullmatch(label) for label in host.split("."))


def _safe_request_target(path):
    """Only visible ASCII may enter an HTTP request target."""
    return all(0x20 < ord(char) < 0x7F for char in path)


def _parse_target(url, *, allow_query, message):
    """Split and strictly validate one page or media URL."""
    if not isinstance(url, str):
        raise WebMediaError(message)
    url = url.strip()
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError as error:
        raise WebMediaError(message) from error
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS or not host:
        raise WebMediaError(message)
    if parts.username is not None or parts.password is not None:
        raise WebMediaError(message)
    if _malformed_authority(parts.netloc):
        raise WebMediaError(message)
    default_port = DEFAULT_PORTS[scheme]
    if port is not None and port != default_port:
        raise WebMediaError(message)
    host = host.lower()
    if not _valid_host(host):
        raise WebMediaError(message)
    if not allow_query and parts.query:
        raise WebMediaError(message)
    path = parts.path or "/"
    if allow_query and parts.query:
        path = f"{path}?{parts.query}"
    if not _safe_request_target(path):
        raise WebMediaError(message)
    return _Target(scheme, host, default_port, path)


def _is_public_address(value):
    address = ipaddress.ip_address(value)
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
        or getattr(address, "is_site_local", False)
    ) and address.is_global


def resolve_public_host(host, port):
    """Resolve one host and return the validated public socket addresses.

    This is the single resolver/validation boundary for the web-media path:
    the caller connects only to the addresses returned here, so the name is
    never resolved again by the socket layer. Every answer must be a public
    address; a mixed answer is rejected as a whole. Offline tests replace this
    function in their own process to aim at a local fixture; production code
    has no localhost switch.
    """
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return None
    addresses = []
    seen = set()
    for family, _type, _proto, _canon, sockaddr in answers:
        try:
            if not _is_public_address(sockaddr[0]):
                return None
        except ValueError:
            return None
        key = (family, sockaddr)
        if key not in seen:
            seen.add(key)
            addresses.append(key)
    return addresses or None


def _connect(target, *, blocked_message, unresolved_message):
    addresses = resolve_public_host(target.host, target.port)
    if not addresses:
        raise WebMediaError(blocked_message or unresolved_message)
    last_error = None
    for family, sockaddr in addresses:
        sock = socket.socket(family, socket.SOCK_STREAM)
        sock.settimeout(TIMEOUT)
        try:
            sock.connect(sockaddr)
        except OSError as error:
            last_error = error
            sock.close()
            continue
        if target.scheme == "https":
            try:
                context = ssl.create_default_context()
                return context.wrap_socket(sock, server_hostname=target.host)
            except (ssl.SSLError, OSError) as error:
                last_error = error
                sock.close()
                continue
        return sock
    if isinstance(last_error, ssl.SSLError):
        raise WebMediaError(SECURE_FAILED)
    raise WebMediaError(CONNECT_FAILED)


class _Reader:
    """Buffered socket reader with fixed-size limits."""

    def __init__(self, sock):
        self.sock = sock
        self.buffer = b""
        self.eof = False

    def _fill(self, size):
        while len(self.buffer) < size and not self.eof:
            try:
                block = self.sock.recv(max(size - len(self.buffer), 4096))
            except OSError as error:
                raise WebMediaError(PAGE_FAILED) from error
            if not block:
                self.eof = True
                break
            self.buffer += block

    def readline(self, limit=8192):
        while True:
            index = self.buffer.find(b"\r\n")
            if index >= 0:
                line, self.buffer = self.buffer[:index], self.buffer[index + 2:]
                return line
            if len(self.buffer) >= limit:
                raise WebMediaError(PAGE_FAILED)
            previous = len(self.buffer)
            self._fill(previous + 1)
            if len(self.buffer) == previous and self.eof:
                raise WebMediaError(PAGE_FAILED)

    def read_exact(self, size):
        self._fill(size)
        if len(self.buffer) < size:
            raise WebMediaError(PAGE_FAILED)
        block, self.buffer = self.buffer[:size], self.buffer[size:]
        return block

    def chunks(self, size=65536):
        while True:
            if self.buffer:
                block, self.buffer = self.buffer[:size], self.buffer[size:]
                yield block
                continue
            if self.eof:
                return
            try:
                block = self.sock.recv(size)
            except OSError as error:
                raise WebMediaError(PAGE_FAILED) from error
            if not block:
                self.eof = True
                return
            yield block


class _Response:
    def __init__(self, reader, status, headers):
        self.reader = reader
        self.status = status
        self.headers = headers

    def close(self):
        try:
            self.reader.sock.close()
        except OSError:
            pass

    @property
    def content_length(self):
        value = self.headers.get("content-length")
        if value is None:
            return None
        try:
            length = int(value.strip())
        except ValueError:
            return None
        return length if length >= 0 else None

    @property
    def chunked(self):
        return "chunked" in self.headers.get("transfer-encoding", "").lower()

    def body_chunks(self, limit=None):
        """Yield body pieces of at most 64 KiB.

        With ``limit`` set, at most ``limit + 1`` body bytes are read from the
        connection and yielded before a fixed "too large" error stops reading.
        """
        if self.chunked:
            yield from self._chunked(limit)
            return
        length = self.content_length
        if length is None:
            yield from self._close_delimited(limit)
            return
        emitted = 0
        while emitted < length:
            size = PIECE_SIZE
            if limit is not None:
                size = min(size, limit + 1 - emitted)
                if size <= 0:
                    raise WebMediaError(PAGE_TOO_LARGE)
            block = self.reader.read_exact(min(length - emitted, size))
            emitted += len(block)
            yield block
            if limit is not None and emitted > limit:
                raise WebMediaError(PAGE_TOO_LARGE)

    def _close_delimited(self, limit):
        emitted = 0
        for piece in self.reader.chunks(PIECE_SIZE):
            if limit is not None and emitted + len(piece) > limit:
                allowed = limit + 1 - emitted
                if allowed > 0:
                    yield piece[:allowed]
                raise WebMediaError(PAGE_TOO_LARGE)
            emitted += len(piece)
            yield piece

    def _chunked(self, limit=None):
        emitted = 0
        while True:
            # A chunk-size line with its optional extension stays tiny; a
            # longer line is framing abuse and is refused.
            line = self.reader.readline(1024).split(b";", 1)[0].strip()
            try:
                size = int(line, 16)
            except ValueError as error:
                raise WebMediaError(PAGE_FAILED) from error
            if size < 0:
                raise WebMediaError(PAGE_FAILED)
            if size == 0:
                trailer = 0
                while True:
                    line = self.reader.readline(HEADER_LIMIT)
                    trailer += len(line) + 2
                    if trailer > HEADER_LIMIT:
                        raise WebMediaError(PAGE_FAILED)
                    if not line:
                        return
            # A declared chunk may be arbitrarily large; stream it in bounded
            # pieces so the caller's limit stops the read before the whole
            # chunk is ever held in memory.
            remaining = size
            while remaining > 0:
                piece = PIECE_SIZE
                if limit is not None:
                    piece = min(piece, limit + 1 - emitted)
                    if piece <= 0:
                        raise WebMediaError(PAGE_TOO_LARGE)
                block = self.reader.read_exact(min(remaining, piece))
                remaining -= len(block)
                emitted += len(block)
                yield block
                if limit is not None and emitted > limit:
                    raise WebMediaError(PAGE_TOO_LARGE)
            if self.reader.read_exact(2) != b"\r\n":
                raise WebMediaError(PAGE_FAILED)


def _read_response(sock):
    reader = _Reader(sock)
    try:
        status_line = reader.readline(HEADER_LIMIT).decode("iso-8859-1")
        pieces = status_line.split(" ", 2)
        if len(pieces) < 2:
            raise ValueError("bad status line")
        status = int(pieces[1])
        headers = {}
        consumed = len(status_line)
        while True:
            line = reader.readline(HEADER_LIMIT)
            consumed += len(line) + 2
            if consumed > HEADER_LIMIT:
                raise WebMediaError(PAGE_FAILED)
            if not line:
                break
            name, separator, value = line.partition(b":")
            if not separator:
                continue
            headers[name.decode("iso-8859-1").strip().lower()] = value.decode(
                "iso-8859-1"
            ).strip()
    except (UnicodeDecodeError, ValueError, IndexError) as error:
        sock.close()
        raise WebMediaError(PAGE_FAILED) from error
    except WebMediaError:
        sock.close()
        raise
    return _Response(reader, status, headers)


def _request(target, *, accept, resume=None, user_agent=None):
    extra = ""
    if resume is not None:
        end = getattr(resume, "end", "")
        extra = f"Range: bytes={resume.offset}-{end}\r\nIf-Range: {resume.tag}\r\n"
    sock = _connect(
        target,
        blocked_message=BLOCKED_PAGE,
        unresolved_message=UNRESOLVED_PAGE,
    )
    # The desktop variant redirects away from the public Douyin share document.
    mobile = target.host == "www.iesdouyin.com" and target.path.startswith("/share/video/")
    agent = user_agent or ("Luma/1.0 (Linux; Android 14; Mobile)" if mobile else "LinkDownloader/1.0")
    request = (
        f"GET {target.path} HTTP/1.1\r\n"
        f"Host: {target.host_header}\r\n"
        f"User-Agent: {agent}\r\n"
        f"Accept: {accept}\r\n"
        f"{extra}"
        "Accept-Encoding: identity\r\n"
        "Connection: close\r\n\r\n"
    )
    try:
        sock.sendall(request.encode("ascii"))
    except (OSError, UnicodeEncodeError) as error:
        sock.close()
        raise WebMediaError(PAGE_FAILED) from error
    try:
        return _read_response(sock)
    except WebMediaError:
        sock.close()
        raise


def _redirect_target(current, response, *, allow_query, page):
    location = response.headers.get("location")
    if not location:
        raise WebMediaError(REDIRECT_PAGE if page else REDIRECT_MEDIA)
    try:
        joined = urljoin(current.url, location.strip())
    except ValueError as error:
        raise WebMediaError(REDIRECT_PAGE if page else REDIRECT_MEDIA) from error
    message = REDIRECT_PAGE if page else REDIRECT_MEDIA
    try:
        target = _parse_target(joined, allow_query=allow_query, message=message)
    except WebMediaError as error:
        raise WebMediaError(message) from error
    if target.origin != current.origin:
        raise WebMediaError(message)
    if current.scheme == "https" and target.scheme != "https":
        raise WebMediaError(message)
    return target


def _follow(target, *, accept, allow_query, page, target_allowed=None, message=None, resume=None, user_agent=None):
    """Open one target, following only same-origin redirects.

    ``target_allowed``, when supplied, is checked before *every* request,
    including redirect hops, so a caller can refuse a destination from the
    redirect header alone without issuing another request.
    """
    current = target
    response = None
    for _hop in range(MAX_REDIRECTS + 1):
        if target_allowed is not None and not target_allowed(current):
            raise WebMediaError(message or (REDIRECT_PAGE if page else REDIRECT_MEDIA))
        response = (_request(current, accept=accept, user_agent=user_agent) if resume is None
                    else _request(current, accept=accept, resume=resume, user_agent=user_agent))
        if response.status in {301, 302, 303, 307, 308}:
            try:
                current = _redirect_target(
                    current, response, allow_query=allow_query, page=page
                )
            finally:
                response.close()
                response = None
            continue
        return current, response
    raise WebMediaError(REDIRECT_PAGE if page else REDIRECT_MEDIA)


def _charset(header_value):
    if not header_value:
        return None
    for piece in header_value.split(";")[1:]:
        name, separator, value = piece.partition("=")
        if separator and name.strip().lower() == "charset":
            return value.strip().strip('"\'')
    return None


def _declared_meta_charset(body):
    match = _META_CHARSET.search(body[:4096])
    if match is None:
        return None
    try:
        return match.group(1).decode("ascii")
    except UnicodeDecodeError:
        return None


def _decode_html(body, header_value):
    charset = _charset(header_value) or _declared_meta_charset(body) or "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _clean_text(text, limit=120):
    """Fold a display title to one safe plain-text line."""
    if not isinstance(text, str):
        return ""
    kept = []
    for char in text:
        category = unicodedata.category(char)
        if category in {"Cc", "Cf", "Cs", "Co", "Cn"} and char not in "\t\n\r":
            continue
        kept.append(char if char not in "\t\n\r" else " ")
    folded = re.sub(r"\s+", " ", "".join(kept)).strip()
    return folded[:limit].rstrip()


def clean_title(text, limit=120):
    """Public display-title filter shared with the entry page."""
    return _clean_text(text, limit)


def channels_share_id(url):
    try:
        p = urlsplit(url)
        if p.scheme == "https" and p.netloc.lower() in {"weixin.qq.com", "weixin.qq.com:443"}:
            match = re.fullmatch(r"/sph/([a-zA-Z0-9_-]{1,128})/?", p.path)
            if match:
                return match[1]
    except (TypeError, ValueError, AttributeError):
        pass
    return None


def channels_page(url):
    if channels_share_id(url):
        return True
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.netloc.lower() in {"channels.weixin.qq.com", "channels.weixin.qq.com:443"}
                and p.path not in ("", "/"))
    except (TypeError, ValueError):
        return False


def social_site(url):
    if channels_page(url):
        return "视频号"
    try:
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.netloc.lower() not in (p.hostname, p.hostname+":443"):
            return None
        if p.hostname == "mp.weixin.qq.com" and (p.path.startswith("/s/") or (p.path == "/s" and p.query)):
            return "微信公众号"
        if p.hostname in {"weibo.com","www.weibo.com","m.weibo.cn","weibo.cn"} and p.path.count("/") >= 2:
            return "微博"
    except (TypeError, ValueError, AttributeError):
        pass
    return None


class _PageParser(HTMLParser):
    """Collect declared video/audio sources and the page title."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.media_stack = []
        self.sources = []
        self.social_video = []
        self.structured = False
        self.title = ""
        self._in_title = False
        self._title_done = False

    def handle_starttag(self, tag, attrs):
        values = {}
        for name, value in attrs:
            values[name.lower()] = value if value is not None else ""
        if tag in ("mpvoice", "mpvideo"):
            kind = "audio" if tag=="mpvoice" else "video"
            for attr in ("src","data-src"):
                if values.get(attr):
                    self.social_video.append((kind,values[attr].strip(),values.get("name","")))
        if tag == "script":
            self.structured = values.get("type","").lower().strip() == "application/ld+json"
        if tag in {"video", "audio"}:
            self.media_stack.append(tag)
            self._collect(tag, values)
        elif tag == "meta" and values.get("property", "").lower() in {"og:video", "og:video:url", "og:video:secure_url"}:
            self.social_video.append(("video", values.get("content", ""), ""))
        elif tag == "meta" and values.get("property", "").lower() in {"og:audio", "og:audio:url", "og:audio:secure_url"}:
            self.social_video.append(("audio", values.get("content", ""), ""))
        elif tag == "source" and self.media_stack:
            self._collect(self.media_stack[-1], values)
        elif tag == "title" and not self._title_done:
            self._in_title = True
            self.title = ""

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in {"video", "audio"}:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "script":
            self.structured = False
        if tag in {"video", "audio"}:
            if self.media_stack:
                if self.media_stack[-1] == tag:
                    self.media_stack.pop()
                elif tag in self.media_stack:
                    while self.media_stack and self.media_stack.pop() != tag:
                        pass
        elif tag == "title" and self._in_title:
            self._in_title = False
            self._title_done = True

    def handle_data(self, data):
        if self.structured and len(data) <= 262144:
            self.social_video.extend(social_media.structured(data))
        if self._in_title:
            self.title += data
            if len(self.title) > 512:
                self._title_done = True
                self._in_title = False

    def _collect(self, kind, values):
        for attr in ("data-src","data-video-src","data-audio-src"):
            if values.get(attr):
                self.social_video.append((kind,values[attr].strip(),values.get("title","")))
        src = values.get("src", "").strip()
        if not src:
            return
        self.sources.append((kind, src, values.get("title", "")))


def _media_url(raw, base, kind):
    """Return the canonical same-origin direct media URL, or ``None``."""
    if not raw or any(char in raw for char in "\r\n\t"):
        return None
    try:
        joined = urljoin(base.url, raw)
        parts = urlsplit(joined)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.query or _malformed_authority(parts.netloc):
        return None
    default_port = DEFAULT_PORTS[scheme]
    if port is not None and port != default_port:
        return None
    host = host.lower()
    if not _valid_host(host):
        return None
    if (scheme, host, default_port) != base.origin:
        return None
    extension = posixpath.splitext(unquote(parts.path))[1].lower().lstrip(".")
    if extension not in KIND_EXTENSIONS[kind]:
        return None
    authority = f"[{host}]" if ":" in host else host
    return urlunsplit((scheme, authority, parts.path, "", ""))


def normalize_media_url(url, media_kind, page_url):
    """Validate one result entry at the UI boundary.

    Same-origin direct files or validated page-bound selections only.
    CDN addresses are resolved again in the worker, never accepted from the UI.
    """
    if not isinstance(media_kind,str) or media_kind not in KIND_EXTENSIONS or not isinstance(url,str):
        return None
    if social_media.MARKER in url:
        return url if social_media.valid(url,page_url,media_kind,social_site(page_url)) else None
    base = _parse_target(page_url, allow_query=True, message=INVALID_PAGE)
    return _media_url(url, base, media_kind)


def _entry_title(attribute, page_title, kind, index):
    explicit = _clean_text(attribute)
    if explicit:
        return explicit
    label = KIND_LABELS[kind]
    heading = _clean_text(page_title, limit=100)
    return f"{heading} {label}{index}" if heading else f"{label} {index}"


def declared_type(value):
    """Return the bare media type without parameters, or an empty string."""
    return value.split(";", 1)[0].strip().lower()


def resolve_public_redirect(url, *, allowed, message, max_hops=MAX_REDIRECTS, media_type=None, stop_when=None):
    """Resolve an official short-link address without reading any response body.

    This is a deliberately narrow exception to the same-origin redirect rule
    used by :func:`open_public`: a share short link normally redirects from its
    own host to the platform's canonical host.  Every hop must stay on HTTPS,
    use the default port and satisfy ``allowed``; only a fixed number of
    redirects is followed.  Callers pass an explicit host predicate and must
    validate the resulting URL again before using it.  No cookie, proxy,
    request body or response body is involved.
    """
    current = _parse_target(url, allow_query=bool(media_type), message=message)
    if current.scheme != "https":
        raise WebMediaError(message)
    for _hop in range(max_hops + 1):
        if not allowed(current.host):
            raise WebMediaError(message)
        response = _request(
            current, accept=media_type or "text/html,application/xhtml+xml"
        )
        try:
            check_request_limit(response)
            if response.status in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location:
                    raise WebMediaError(message)
                try:
                    joined = urljoin(current.url, location.strip())
                    target = _parse_target(joined, allow_query=True, message=message)
                except (ValueError, WebMediaError) as error:
                    raise WebMediaError(message) from error
                if (target.scheme != "https" or not allowed(target.host)
                        or target.origin == current.origin and target.path == current.path):
                    raise WebMediaError(message)
                if stop_when is not None and stop_when(target.url):
                    return target.url
                current = target
                continue
            if media_type and (response.status != 200 or
                               declared_type(response.headers.get("content-type", "")) != media_type):
                raise WebMediaError(message)
            if 200 <= response.status < 400:
                return current.url
            raise WebMediaError(message)
        finally:
            response.close()
    raise WebMediaError(message)


def open_public(url, *, allow_query, accept, page, allowed, message, target_allowed=None, user_agent=None):
    """Open one address through the shared public transport.

    This is the same connection, resolver, TLS and redirect code the page and
    media paths use: only the default port of the URL scheme, no user
    information and no malformed authority may appear, the host must satisfy
    ``allowed`` and every redirect must stay on the same origin.  The caller
    owns the returned response and must close it.  ``target_allowed``, when
    given, is also checked before each redirect request.
    """
    target = _parse_target(url, allow_query=allow_query, message=message)
    if not allowed(target.host):
        raise WebMediaError(message)
    return _follow(
        target, accept=accept, allow_query=allow_query, page=page,
        target_allowed=target_allowed, message=message, user_agent=user_agent,
    )


def sniff_ext(head: bytes) -> str:
    """Detect the real image/video extension from magic bytes, or return ''."""
    if head[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if head[:4] == b"GIF8":
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"):
            return ".heic"
        if brand in (b"avif", b"avis"):
            return ".avif"
        if brand == b"qt  ":
            return ".mov"
        return ".mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    return ""


def read_body(response, limit):
    """Read one response body up to ``limit`` bytes with the shared size rule."""
    length = response.content_length
    if length is not None and length > limit:
        raise WebMediaError(PAGE_TOO_LARGE)
    body = bytearray()
    for chunk in response.body_chunks(limit):
        body.extend(chunk)
    return bytes(body)


def decode_body(body, content_type):
    """Decode a text body with the declared charset (shared page rule)."""
    return _decode_html(body, content_type)


def inspect_page(page_url):
    return _scan_page(page_url)


def _scan_page(page_url, refreshed=None):
    """Fetch one public HTML page and return ``(title, entries)``.

    ``entries`` follows page order, contains at most 50 unique direct addresses
    and is numbered continuously from 1. Nothing is downloaded and no media
    address is requested.
    """
    share_id = channels_share_id(page_url)
    if share_id:
        redirect_error = "无法打开视频号分享页，请检查链接是否仍有效。"
        resolved = resolve_public_redirect(
            f"https://weixin.qq.com/sph/{share_id}",
            allowed=lambda host: host in {"weixin.qq.com", "channels.weixin.qq.com"},
            message=redirect_error,
        )
        p = urlsplit(resolved)
        if (p.hostname != "channels.weixin.qq.com" or p.path != "/finder-preview/pages/sph"
                or parse_qs(p.query, keep_blank_values=True).get("id") != [share_id]):
            raise WebMediaError(redirect_error)
        resolved = f"https://channels.weixin.qq.com/finder-preview/pages/sph?id={share_id}"
    else:
        resolved = page_url
    target = _parse_target(resolved, allow_query=True, message=INVALID_PAGE)
    final, response = _follow(
        target, accept="text/html,application/xhtml+xml", allow_query=True, page=True
    )
    try:
        check_request_limit(response)
        if response.status in {401, 403}:
            raise WebMediaError(PAGE_ACCESS)
        if response.status != 200:
            raise WebMediaError(PAGE_FAILED)
        content_type = response.headers.get("content-type", "")
        if declared_type(content_type) not in HTML_TYPES:
            raise WebMediaError(NOT_HTML)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in {"", "identity"}:
            raise WebMediaError(NOT_HTML)
        body = read_body(response, HTML_LIMIT)
    finally:
        response.close()

    parser = _PageParser()
    try:
        parser.feed(_decode_html(body, content_type))
        parser.close()
    except Exception as error:  # HTMLParser is lenient; never leak its detail.
        raise WebMediaError(PAGE_FAILED) from error

    entries = []
    seen = set()
    site = social_site(page_url)
    key = social_media.page_key(page_url, site)
    if site:
        parser.sources.extend(parser.social_video)
    for kind, source, attribute in parser.sources:
        if len(entries) >= MAX_ENTRIES:
            break
        try:
            url = _media_url(source, final, kind)
        except ValueError:
            continue
        if url is None and key:
            pair = social_media.candidate(source, final.url, kind, site, key, KIND_EXTENSIONS)
            if pair:
                url, address = pair
                if refreshed is not None:
                    refreshed.setdefault(url, address)
        if url is None or url in seen:
            continue
        seen.add(url)
        index = len(entries) + 1
        entries.append({
            "index": index,
            "title": _entry_title(attribute, parser.title, kind, index),
            "url": url,
            "media_kind": kind,
        })
    return _clean_text(parser.title, limit=120), entries


def safe_stem(value, fallback):
    """Fold a title into one Windows-safe file-name stem."""
    stem = []
    for char in value:
        if char in _WINDOWS_BAD or unicodedata.category(char) in {"Cc", "Cf", "Cs"}:
            stem.append("_")
        else:
            stem.append(char)
    text = "".join(stem).strip(" .")
    text = re.sub(r"\s+", " ", text)
    if not text:
        return fallback
    if text.casefold() in _WINDOWS_RESERVED:
        text = f"_{text}"
    return text[:100].rstrip(" .") or fallback


def _media_filename(target, kind):
    name = unquote(posixpath.basename(target.path.split("?",1)[0]))
    stem, extension = posixpath.splitext(name)
    extension = extension.lower()
    stem = safe_stem(stem, KIND_LABELS[kind])
    return f"{stem}{extension}"


def _free_name(stage, filename):
    candidate = stage / filename
    if not candidate.exists():
        return filename
    stem, extension = os.path.splitext(filename)
    for number in range(2, 1000):
        alternative = f"{stem} ({number}){extension}"
        if not (stage / alternative).exists():
            return alternative
    raise WebMediaError(MEDIA_FAILED)


def _fetch_block(target, family, size, span, pacer=None):
    # Reuse the validated final target and public-address checks on every GET.
    # Redirects or a different representation require a fresh serial request.
    for attempt in range(3):
        try:
            response = _request(target, accept=f"{family}*", resume=span)
            try:
                check_request_limit(response)
                if response.status in (500, 502, 503, 504):
                    raise WebMediaError(PAGE_FAILED)
                if (not span.valid(response, size) or not declared_type(
                        response.headers.get("content-type", "")).startswith(family)):
                    raise SingleConnection()
                block = bytearray()
                for chunk in response.body_chunks(span.end - span.offset + 1):
                    if pacer:
                        pacer.consume(len(chunk))
                    block.extend(chunk)
                if len(block) != span.end - span.offset + 1:
                    raise SingleConnection()
                return block, bool(attempt)
            finally:
                response.close()
        except WebMediaError as error:
            if str(error) != PAGE_FAILED:
                raise
            if attempt >= 2:
                raise SingleConnection() from None
            time.sleep((0.15, 0.4)[attempt])


def _resilient_chunks(target, response, point, handle, family, progress):
    """Resume productive serial streams only, without ever splicing an unverified range."""
    current = response
    start = point.offset
    try:
        while True:
            try:
                yield from current.body_chunks(point.size - start)
                return
            except WebMediaError as error:
                # Bound request amplification on tiny responses. Smaller prefixes
                # remain available for a manual retry via the normal checkpoint.
                if str(error) != PAGE_FAILED or handle.tell() - start < 1024 * 1024:
                    raise
            current.close()
            point.save(handle)
            start = point.offset
            if progress:
                progress("连接中断，正在从断点继续…", min(99, start * 100 // point.size))
            current = _request(target, accept=f"{family}*", resume=point)
            check_request_limit(current)
            if (not point.matches(target.url, current)
                    or current.headers.get("content-encoding", "identity").strip().lower()
                    not in ("", "identity")
                    or not declared_type(current.headers.get("content-type", "")).startswith(family)):
                raise WebMediaError(MEDIA_FAILED)
    finally:
        if current is not response:
            current.close()


def verify_media_integrity(part, filename, engine_dir=None):
    """Demux a downloaded part whose byte length could not be verified.

    Only for media containers the local demuxer supports; image kinds have no
    demuxer and are left to their byte/size checks.
    """
    suffix = Path(filename).suffix.lower()
    from .output_verify import DEMUXERS
    if suffix not in DEMUXERS:
        return
    try:
        verify_demux(part, engine_dir or ENGINE_DIR, extension=suffix)
    except MediaCheckFailed:
        raise WebMediaError(MEDIA_CHECK_FAILED) from None
    except MediaCheckUnavailable:
        raise WebMediaError(MEDIA_CHECK_UNAVAILABLE) from None


def download_media(media_url, stage, progress=None, *, resume_id=None,
                   connections=MAX_CONNECTIONS, limit_kib=0, measured=None, pacer=None,
                   engine_dir=None):
    """Download one direct media address into ``stage`` and return its name.

    Only a matching ``video/*`` or ``audio/*`` response is accepted. Both the
    declared length and the streamed total are checked against the 256 MiB
    limit. Only queue tasks with a strong validator retain checked prefixes.
    """
    try:
        if type(connections) is not int or not 1 <= connections <= MAX_CONNECTIONS:
            connections = 1
        if type(limit_kib) is not int or not 0 <= limit_kib <= 1048576:
            limit_kib = 0
        try:
            return _download_media(media_url, stage, progress, resume_id,
                                   1 if limit_kib or (pacer and pacer.word.read()) else connections, limit_kib, measured, pacer, engine_dir)
        except _ExpiredShare:
            # Re-scan once via the same public page and stable media key.
            # No new request may reuse bytes without Checkpoint.matches().
            if progress:
                progress("播放地址已过期，正在重新读取公开分享…", None)
            return _download_media(media_url, stage, progress, resume_id,
                                   1 if limit_kib or (pacer and pacer.word.read()) else connections,
                                   limit_kib, measured, pacer, engine_dir)
        except SingleConnection:
            # A new request verifies any prefix committed before fallback.
            if progress:
                progress("分段不可用，切换单连接…", None)
            return _download_media(media_url, stage, progress, resume_id, 1, limit_kib, measured, pacer, engine_dir)
    except WebMediaError as error:
        raise WebMediaError(_MEDIA_MESSAGES.get(str(error), str(error))) from None


def _download_media(media_url, stage, progress, resume_id=None, connections=1, limit_kib=0, measured=None, pacer=None, engine_dir=None):
    address = media_url
    refresh = isinstance(media_url, str) and social_media.MARKER in media_url
    if refresh:
        page, token = media_url.split(social_media.MARKER, 1)
        kind = token.partition(".")[0]
        if not social_media.valid(media_url, page, kind, social_site(page)):
            raise WebMediaError(INVALID_MEDIA)
        if progress:
            progress("正在重新读取公开页面的媒体地址…", None)
        mapping = {}
        _scan_page(page, mapping)
        address = mapping.get(media_url)
        if not address:
            raise WebMediaError("原页面已变化或媒体不可用，请重新解析后选择。")
    target = _parse_target(address, allow_query=refresh, message=INVALID_MEDIA)
    extension = posixpath.splitext(unquote(target.path.split("?", 1)[0]))[1].lower().lstrip(".")
    kind = next(
        (name for name, values in KIND_EXTENSIONS.items() if extension in values),
        None,
    )
    infer = refresh and kind is None
    if infer:
        kind = token.partition(".")[0]
    if kind is None:
        raise WebMediaError(INVALID_MEDIA)
    family = f"{kind}/"
    stage = Path(stage)
    filename = _free_name(stage, _media_filename(target, kind) if not infer else KIND_LABELS[kind]+"-"+token[-12:])
    part = stage / f".{filename}.part"
    label = f"正在下载{KIND_LABELS[kind]}…"
    last = 0.0

    samples = []

    def report(percent):
        nonlocal last
        if progress is None:
            return
        now = time.monotonic()
        if now - last < PROGRESS_INTERVAL:
            return
        last = now
        if measured is not None:
            if not samples:
                samples.append((started, initial))
            samples.append((now, total))
            while len(samples) > 2 and samples[1][0] <= now - 4:
                samples.pop(0)
            elapsed = now - samples[0][0]
            measured(label, percent, total, length, (total - samples[0][1]) / elapsed if elapsed >= .15 else None)
        else:
            progress(label, percent)

    checkpoint = Checkpoint(stage.parent, resume_id, media_url) if resume_id else None
    total = 0
    try:
        options = dict(accept=f"{family}*", allow_query=refresh, page=False)
        if checkpoint and checkpoint.restore(MEDIA_LIMIT):
            final, response = _follow(target, **options, resume=checkpoint)
            if checkpoint.matches(final.url, response):
                total = checkpoint.offset
            elif response.status in (206, 416):
                # Never splice an unverified range into the old prefix.
                response.close()
                final, response = _follow(target, **options)
        else:
            final, response = _follow(target, **options)
        try:
            check_request_limit(response)
            if refresh and response.status in (401, 403, 410):
                from .native_ranges import expired
                if expired(address, response.status):
                    raise _ExpiredShare("播放地址已过期，请重新解析公开分享。")
                raise WebMediaError("站点拒绝访问，请检查原页面的访问权限。")
            if response.status != (206 if total else 200):
                raise WebMediaError(MEDIA_FAILED)
            encoding = response.headers.get(
                "content-encoding", "identity"
            ).strip().lower()
            if encoding not in {"", "identity"}:
                raise WebMediaError(MEDIA_FAILED)
            content_type = response.headers.get("content-type", "")
            if not declared_type(content_type).startswith(family):
                raise WebMediaError(MEDIA_TYPE)
            if infer:
                suffix = {"audio/mpeg":"mp3", "audio/mp4":"m4a", "audio/aac":"aac",
                          "audio/ogg":"ogg", "audio/wav":"wav", "audio/flac":"flac",
                          "video/mp4":"mp4", "video/webm":"webm", "video/quicktime":"mov"}.get(declared_type(content_type))
                if not suffix:
                    raise WebMediaError(MEDIA_TYPE)
                filename = _free_name(stage, filename+"."+suffix)
            length = checkpoint.size if total else response.content_length
            if length is not None and length > MEDIA_LIMIT:
                raise WebMediaError(MEDIA_TOO_LARGE)
            if not total and "content-range" in response.headers:
                raise WebMediaError(MEDIA_FAILED)
            tag = response.headers.get("etag")
            durable = (checkpoint and length and strong_tag(tag)
                       and "transfer-encoding" not in response.headers)
            parallel = (durable and connections > 1 and length - total >= MINIMUM
                        and response.headers.get("accept-ranges", "").lower() == "bytes")
            limiter = pacer or RateLimit(limit_kib)
            def update_window(limit):
                nonlocal label
                label = f"并发上限 {limit} · {base_label}"

            if total:
                label = f"正在续传{KIND_LABELS[kind]}…"
            base_label = label
            if parallel:
                update_window(min(4, connections))
            initial = total
            started = last = time.monotonic()
            if progress is not None:
                percent = min(99, int(total * 100 / length)) if length else None
                if measured is not None:
                    measured(label, percent, total, length, None)
                else:
                    progress(label, percent)
            needs_check = length is None or response.chunked is True
            if durable:
                stream = checkpoint.append() if total else checkpoint.create(final.url, tag, length)
            else:
                if checkpoint and not needs_check:
                    checkpoint.clear()
                stream = part.open("xb")
            with stream as handle:
                if parallel:
                    response.close()
                    chunks = ordered_blocks(total, length, tag, connections,
                                            lambda span: _fetch_block(final, family, length, span, pacer),
                                            update_window)
                elif durable:
                    chunks = _resilient_chunks(final, response, checkpoint, handle, family, progress)
                else:
                    chunks = response.body_chunks(MEDIA_LIMIT - total)
                try:
                    for chunk in chunks:
                        if not parallel:
                            limiter.consume(len(chunk))
                        if length is not None and total + len(chunk) > length:
                            raise WebMediaError(MEDIA_FAILED)
                        # Never commit a digest or progress for an incomplete write.
                        pending = memoryview(chunk)
                        while pending:
                            written = handle.write(pending)
                            if not written or written < 0 or written > len(pending):
                                raise OSError(errno.EIO, "incomplete media write")
                            pending = pending[written:]
                        total += len(chunk)
                        if durable:
                            checkpoint.digest.update(chunk)
                            if not checkpoint.offset or total - checkpoint.offset >= (8 if length >= 64 * 1024**2 else 2) * 1024**2:
                                checkpoint.save(handle)
                        report(min(99, int(total * 100 / length)) if length else None)
                except (WebMediaError, SingleConnection):
                    if durable:
                        checkpoint.save(handle)
                    raise
                finally:
                    if durable:
                        chunks.close()
                handle.flush()
                if durable:
                    os.fsync(handle.fileno())
                if os.fstat(handle.fileno()).st_size != total:
                    raise WebMediaError(MEDIA_FAILED)
        finally:
            response.close()
        if total <= 0:
            raise WebMediaError(MEDIA_EMPTY)
        if length is not None and total < length:
            raise WebMediaError(MEDIA_FAILED)
        if needs_check:
            # No reliable whole-file byte count (close-delimited or chunked
            # without a total): demux the closed private part end to end
            # before it can be published.  Reliable-length, resumable and
            # parallel paths keep their existing byte-count checks.
            try:
                verify_demux(part, engine_dir or ENGINE_DIR,
                             extension=Path(filename).suffix)
            except MediaCheckFailed:
                raise WebMediaError(MEDIA_CHECK_FAILED) from None
            except MediaCheckUnavailable:
                raise WebMediaError(MEDIA_CHECK_UNAVAILABLE) from None
        if not durable and checkpoint:
            checkpoint.clear()
        if durable:
            checkpoint.part.replace(stage / filename)
            _discard(checkpoint.meta)
        else:
            part.replace(stage / filename)
    except OSError as error:
        _discard(part)
        if error.errno == errno.ENOSPC or getattr(error, "winerror", None) in (39, 112):
            raise WebMediaError("磁盘空间不足，请清理保存目录所在磁盘后重试。") from error
        raise WebMediaError(MEDIA_FAILED) from error
    except BaseException:
        _discard(part)
        raise
    return filename


def _discard(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def run(request, send=None, engine_dir=None):
    """Worker entry point for the two web-media operations."""
    operation = request["operation"]
    if operation == "inspect_web_media":
        title, entries = inspect_page(request["url"])
        return {"kind": "result", "title": title, "entries": entries}
    if operation == "download_web_media":
        stage = Path(request["stage"])
        progress = None
        if send is not None:
            progress = lambda text, percent: send(  # noqa: E731
                "progress", text=text, percent=percent
            )
        def measured(text, percent, done, length, speed):
            from .transfer_metrics import metrics
            send("progress", text=text, percent=percent, metrics=metrics(
                dict(downloaded_bytes=done, total_bytes=length, speed=speed)))

        filename = download_media(request["url"], stage, progress=progress, measured=measured if send else None,
                                  resume_id=request.get("resume_id"),
                                  connections=request.get("connections", MAX_CONNECTIONS),
                                  limit_kib=request.get("limit_kib", 0),
                                  engine_dir=engine_dir,
                                  **({"pacer": request["pacer"]} if request.get("pacer") else {}))
        return {"kind": "result", "filename": filename}
    raise WebMediaError("不支持的网页媒体操作。")
