"""Adaptive range reader feeding yt-dlp's ordinary single ordered file writer."""
from urllib.parse import parse_qs, urlsplit
import time

from . import http_resume, media_ranges
from .media_resume import fingerprint


class ExpiredMedia(Exception):
    """The media request has expired. Never reuse its response body."""


class ServerBusy(Exception):
    """Do not turn an explicit rate-limit response into an immediate retry."""


def should_wait(error):
    return error.status == 429 or (error.status == 503 and "Retry-After" in error.response.headers)


def replacement(old, fresh):
    if (not isinstance(fresh, dict) or fresh.get("is_live") or fresh.get("has_drm")
            or not old.get("id") or old.get("id") != fresh.get("id")
            or not old.get("extractor_key") or old["extractor_key"] != fresh.get("extractor_key")):
        return None
    for field in ("playlist_index", "episode_number", "chapter_number"):
        if old.get(field) is not None and fresh.get(field) != old[field]:
            return None
    keys = ("format_id", "ext", "acodec", "vcodec", "width", "height", "language",
            "fps", "dynamic_range", "audio_channels", "asr")
    for fmt in fresh.get("formats") or [fresh]:
        if (not isinstance(fmt, dict) or fmt.get("has_drm") or fmt.get("fragments")
                or fmt.get("id", old["id"]) != old["id"] or fmt.get("is_live")
                or fmt.get("extractor_key", old["extractor_key"]) != old["extractor_key"]
                or fmt.get("request_data") or fmt.get("protocol") != "https"
                or not str(fmt.get("url", "")).startswith("https://") or fmt["url"] == old.get("url")
                or any(old.get(k) != fmt.get(k) for k in keys)):
            continue
        result = dict(old, url=fmt["url"])
        for key in ("cookies", "http_headers", "filesize", "filesize_approx"):
            result.pop(key, None)
            if key in fmt:
                result[key] = fmt[key]
        return result


def expired(url, status):
    if status == 410:
        return True
    if status != 403:
        return False
    query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    values = [v for k in ("expires", "expire", "deadline") for v in query.get(k, [])]
    if len(values) != 1 or not values[0].isascii() or not values[0].isdigit():
        return False
    stamp = values[0]
    return (len(stamp) in (10, 13) and 1000000000 < int(stamp) / (1000 if len(stamp) == 13 else 1)
            <= time.time())


class RangeReader:
    """Bounded outstanding requests, exact validators on every contributing byte."""
    def __init__(self, response, request, opener, state, start, connections, notify, pacer):
        self.headers = response.headers
        self.status = response.status
        self.url = response.url
        self.request = request
        self.opener = opener
        self.state = state
        self.pacer = pacer
        self.notify = notify
        self.current = memoryview(b"")
        point = state.point
        response.close()
        self.blocks = media_ranges.ordered_blocks(
            start, point.size, point.tag, connections, self.fetch,
            lambda n: notify(n, "调整并行连接"))
        notify(min(2, connections), "已验证分片条件")

    def fetch(self, span):
        from yt_dlp.networking.exceptions import HTTPError, TransportError
        point = self.state.point
        for attempt in range(2):
            req = self.request.copy()
            req.headers["Range"] = f"bytes={span.offset}-{span.end}"
            req.headers["If-Range"] = span.tag
            req.headers["Accept-Encoding"] = "identity"
            try:
                response = self.opener(req)
                try:
                    h = response.headers
                    length = span.end - span.offset + 1
                    if (response.status != 206 or h.get("ETag") != span.tag
                            or h.get("Content-Range") != f"bytes {span.offset}-{span.end}/{point.size}"
                            or h.get("Content-Length") != str(length)
                            or h.get("Content-Encoding", "identity").lower() != "identity"
                            or h.get("Transfer-Encoding")
                            or fingerprint(http_resume.resource(response.url, self.state.extractor)) != point.target):
                        raise media_ranges.SingleConnection
                    buf = bytearray()
                    while len(buf) < length:
                        chunk = response.read(min(length - len(buf), 65536))
                        if not chunk:
                            raise TransportError("incomplete range")
                        if self.pacer:
                            self.pacer.consume(len(chunk))
                        buf.extend(chunk)
                    if len(buf) != length:
                        raise media_ranges.SingleConnection
                    return buf, bool(attempt)
                finally:
                    response.close()
            except HTTPError as error:
                error.close()
                if should_wait(error):
                    raise ServerBusy from None
                if error.status not in (500, 502, 503, 504) or attempt:
                    raise media_ranges.SingleConnection from None
            except (TransportError, OSError):
                if attempt:
                    raise media_ranges.SingleConnection from None
            time.sleep(.15)

    def read(self, size):
        if not self.current:
            try:
                self.current = memoryview(next(self.blocks))
            except StopIteration:
                return b""
            except media_ranges.SingleConnection:
                from yt_dlp.networking.exceptions import TransportError
                self.state.fallback = True
                self.notify(1, "分片不可用，改用单连接并重新核对断点")
                # HttpFD closes the output before retrying. FileState enforces
                # If-Range at the actual file offset, including on this retry.
                raise TransportError("range fallback") from None
        count = min(size, len(self.current), 256 * 1024)
        data, self.current = self.current[:count], self.current[count:]
        return bytes(data)

    def close(self):
        self.blocks.close()


def open_media(state, request, opener, connections, notify, pacer):
    response = state.open(request, opener)
    point = state.point
    offset = int(request.headers["Range"][6:-1]) if response.status == 206 and state.validated else 0
    if (connections > 1 and state.validated and not getattr(state, "fallback", False)
            and request.method == "GET" and request.data is None
            and response.headers.get("Accept-Ranges", "").strip().lower() == "bytes"
            and point.size - offset >= media_ranges.MINIMUM
            and not (pacer and pacer.word.read())):
        state.reader = RangeReader(response, request, opener, state, offset, connections, notify, pacer)
        return state.reader
    if connections > 1:
        reason = ("分片不可用，已切换单连接" if getattr(state, "fallback", False) else
                  "限速中，使用单连接" if pacer and pacer.word.read() else
                  "文件不足 8 MiB，使用单连接" if state.validated and point.size - offset < media_ranges.MINIMUM
                  else "未满足分片校验条件，使用单连接")
        notify(1, reason)
    if pacer:
        from .bandwidth import PacedResponse
        return PacedResponse(response, pacer)
    return response
