"""SSRF-guarded HTTP transport with DNS pinning and per-hop redirect validation.

Production callers never pass a custom resolver; tests and local benchmark
fixtures may inject ``resolver`` explicitly so loopback servers can be reached
without weakening production network boundaries.
"""
from __future__ import annotations

import http.client
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

from .. import public_network, web_media
from .errors import DownloadError

DEFAULT_TIMEOUT = 25.0
MAX_REDIRECTS = 5
MAX_HEADER_BYTES = 65536

# Headers safe to forward. Authorization is treated as sensitive and is never
# forwarded across origins.
SAFE_REQUEST_HEADERS = frozenset({
    "user-agent", "accept", "accept-language", "referer", "authorization",
    "cache-control", "pragma",
})
FORBIDDEN_REQUEST_HEADERS = frozenset({
    "host", "connection", "content-length", "transfer-encoding", "range",
    "if-range", "proxy-authorization", "proxy-connection", "upgrade",
    "te", "trailer", "keep-alive", "cookie", "cookie2",
})


def sanitize_headers(headers: dict | None) -> dict[str, str]:
    if not headers:
        return {}
    result = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise DownloadError("invalid_url", "请求头格式无效。")
        low = key.strip().lower()
        if not low or low in FORBIDDEN_REQUEST_HEADERS:
            continue
        if low not in SAFE_REQUEST_HEADERS:
            # Ignore unapproved custom headers instead of leaking them.
            continue
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise DownloadError("invalid_url", "请求头包含非法字符。")
        result[key.strip() if low != "authorization" else "Authorization"] = value
    return result


def has_sensitive_context(headers: dict | None) -> bool:
    return any(k.lower() in ("authorization", "referer") for k in (headers or {}))


def redact_url(url: str) -> str:
    """Display-safe URL: origin + path only, never query/fragment credentials."""
    try:
        p = urlsplit(url)
        return urlunsplit((p.scheme, p.netloc.rsplit("@", 1)[-1], p.path, "", ""))
    except Exception:
        return "<redacted>"


def origin_of(url: str) -> tuple[str, str, int]:
    scheme, host, port, _ = public_network.parse_target(url)
    return scheme, host, port


def default_resolver(url: str):
    _url, origin, addresses = public_network.validate_url(url)
    return origin, addresses


def loopback_test_resolver(url: str):
    """Explicit test-only resolver for 127.0.0.1 synthetic fixtures."""
    scheme, host, port, _ = public_network.parse_target(url)
    if host != "127.0.0.1":
        raise DownloadError("network_blocked")
    family = socket.AF_INET
    return (host, port), ((family, (host, port)),)


def _connect_pinned(host: str, port: int, scheme: str, addresses, timeout: float):
    err = None
    for family, sockaddr in addresses:
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(sockaddr)
            if scheme == "https":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(sock, server_hostname=host)
            return sock
        except OSError as exc:
            sock.close()
            err = exc
    if isinstance(err, socket.gaierror):
        raise DownloadError("dns_failed", retryable=True) from err
    raise DownloadError("connect_failed", retryable=True) from err


def retry_after_seconds(headers) -> float | None:
    raw = headers.get("Retry-After") if headers is not None else None
    if not raw:
        return None
    try:
        return max(0.0, min(3600.0, float(raw.strip())))
    except ValueError:
        return None


def open_url(url: str, *, method: str = "GET", headers: dict | None = None,
             timeout: float = DEFAULT_TIMEOUT, max_redirects: int = MAX_REDIRECTS,
             resolver=None, byte_range: str | None = None, if_range: str | None = None):
    """Open a guarded connection and return ``(response, final_url, origin)``.

    Every redirect hop re-validates syntax and resolves to pinned public IPs.
    Sensitive Authorization headers are dropped when origin changes.
    """
    resolver = resolver or default_resolver
    clean = sanitize_headers(headers)
    current = url
    redirects = 0
    while True:
        try:
            from urllib.parse import urlsplit as _us, urlunsplit as _uu, quote as _q
            _p = _us(current)
            # Percent-encode non-ASCII in path/query while preserving existing %XX escapes.
            _safe = "!$&'()*+,;=@:/?%[]"
            current = _uu((_p.scheme, _p.netloc, _q(_p.path, safe=_safe), _q(_p.query, safe=_safe), ""))
            scheme, host, port, target = public_network.parse_target(current)
        except Exception as exc:
            raise DownloadError("invalid_url") from exc
        try:
            pinned_origin, addresses = resolver(current)
        except DownloadError:
            raise
        except Exception as exc:
            raise DownloadError("network_blocked", retryable=False) from exc
        sock = None
        conn = None
        try:
            sock = _connect_pinned(host, port, scheme, addresses, timeout)
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            # Attach pre-connected (and optionally TLS-wrapped) socket so
            # http.client never re-resolves the hostname.
            conn.sock = sock
            send_headers = {
                "Accept-Encoding": "identity",
                "User-Agent": clean.get("User-Agent", "LumaDownloader/1.0"),
            }
            for k, v in clean.items():
                if k.lower() == "user-agent":
                    continue
                send_headers[k] = v
            if method == "GET":
                send_headers.setdefault("Accept", "*/*")
            # Range/If-Range come ONLY from validated engine internals, never user headers.
            if byte_range is not None:
                import re as _re
                if not _re.fullmatch(r"bytes=\d+-\d*", byte_range):
                    raise DownloadError("invalid_url", "内部 Range 参数无效。")
                send_headers["Range"] = byte_range
            if if_range is not None:
                if any(ord(c) < 33 or ord(c) > 126 for c in if_range) or len(if_range) > 512:
                    raise DownloadError("invalid_url", "内部 If-Range 参数无效。")
                send_headers["If-Range"] = if_range
            conn.putrequest(method, target, skip_host=False, skip_accept_encoding=True)
            for k, v in send_headers.items():
                conn.putheader(k, v)
            conn.endheaders()
            response = conn.getresponse()
        except socket.timeout as exc:
            raise DownloadError("timeout", retryable=True) from exc
        except OSError as exc:
            raise DownloadError("connect_failed", retryable=True) from exc
        finally:
            # Each hop is single-use. HTTPResponse owns a makefile reference
            # until EOF/close, so release our socket reference even on keep-alive.
            if sock is not None:
                sock.close()

        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()
            conn.close()
            if not location or redirects >= max_redirects:
                raise DownloadError("http_status", "重定向次数过多或目标缺失。", http_status=response.status)
            next_url = urljoin(current, location)
            try:
                next_parts = urlsplit(next_url)
                if scheme == "https" and next_parts.scheme.lower() == "http":
                    raise DownloadError("network_blocked", "拒绝从 HTTPS 降级到 HTTP 的重定向。")
                next_origin = origin_of(next_url)
            except DownloadError:
                raise
            except Exception as exc:
                raise DownloadError("network_blocked") from exc
            if next_origin != (scheme, host, port):
                clean.pop("Authorization", None)
                clean.pop("Referer", None)
            current = next_url
            redirects += 1
            if response.status == 303:
                method = "GET"
            continue

        return response, current, (scheme, host, port)


def read_limited(response, limit: int) -> bytes:
    chunks = []
    remaining = limit
    while remaining > 0:
        data = response.read(min(remaining, 65536))
        if not data:
            break
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)
