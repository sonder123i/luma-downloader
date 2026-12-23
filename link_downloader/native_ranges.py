"""Adaptive range reader feeding yt-dlp's ordinary single ordered file writer."""
from urllib.parse import parse_qs, urlsplit
import time
from threading import Lock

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


_RANGE_RETRY_DELAYS = (0.15, 0.35, 0.7, 1.2)
_READ_CHUNK = 256 * 1024
_MAX_TRANSIENT_FALLBACKS = 2


def _hget(headers, name, default=""):
    """Case-insensitive HTTP header lookup across dict/HTTPMessage implementations."""
    if headers is None:
        return default
    val = headers.get(name)
    if val is not None:
        return val
    low = name.lower()
    if hasattr(headers, "items"):
        for k, v in headers.items():
            if str(k).lower() == low:
                return v
    return default


def rank_candidate_urls(urls, request, opener, *, probe_bytes=1024 * 1024, timeout=3.5, strict=False):
    """Probe backup CDN URLs in parallel and return fastest-first order.

    Any URL that fails probing is ranked last; never drops candidates or raises.
    """
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    unique = list(dict.fromkeys(u for u in (urls or ()) if isinstance(u, str) and u.startswith("https://")))
    if len(unique) <= 1:
        return unique

    def _probe(url):
        req = request.copy()
        req.url = url
        req.headers["Range"] = f"bytes=0-{probe_bytes - 1}"
        req.headers["Accept-Encoding"] = "identity"
        t0 = time.monotonic()
        got = 0
        try:
            resp = opener(req)
            try:
                if strict:
                    h = resp.headers
                    cr = _hget(h, "Content-Range", "")
                    if (resp.status != 206 or not cr.startswith(f"bytes 0-{probe_bytes - 1}/")
                            or not cr.split("/")[-1].isdigit()
                            or str(_hget(h, "Content-Length")) != str(probe_bytes)
                            or not http_resume.strong_tag(_hget(h, "ETag"))
                            or http_resume.resource(resp.url, "bilibili") != http_resume.resource(url, "bilibili")):
                        return -1.0
                while got < probe_bytes and time.monotonic() - t0 < timeout:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    got += len(chunk)
            finally:
                resp.close()
        except Exception:
            return -1.0
        return got / max(time.monotonic() - t0, 1e-3) if got == probe_bytes else -1.0

    pool = ThreadPoolExecutor(max_workers=min(6, len(unique)))
    try:
        futures = [pool.submit(_probe, u) for u in unique]
        t0 = time.monotonic()
        end, left = t0 + timeout + 1.0, set(futures)
        while left and time.monotonic() < end:
            done, left = wait(left, timeout=max(0.0, end - time.monotonic()), return_when=FIRST_COMPLETED)
            if any(f.done() and not f.exception() and f.result() > 0 for f in done):
                now = time.monotonic()
                end = min(end, now + max(0.5, now - t0))
        speeds = [f.result() if f.done() and not f.cancelled() and not f.exception() else -1.0 for f in futures]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return [unique[i] for i in sorted(range(len(unique)), key=lambda i: -speeds[i]) if not strict or speeds[i] > 0]


class _Routes:
    """A single real, validated block samples a different route during a slowdown."""
    def __init__(self, urls):
        self.lock = Lock()
        self.primary = urls[0]
        self.urls = urls
        self.baseline = self.recent = None
        self.slow = self.index = 0
        self.next_trial = 0.
        self.trial = None
        self.generation = 0

    def choose(self, now, eligible):
        with self.lock:
            primary = self.primary
            others = [u for u in self.urls if u != primary]
            sample = None
            if (eligible and others and self.trial is None and now >= self.next_trial
                    and self.slow >= 3):
                sample = self.trial = others[self.index % len(others)]
                self.index += 1
                self.next_trial = now + 3
            first = sample or primary
            order = (first,) + tuple(u for u in (primary, *others) if u != first)
            return self.generation, sample, order

    def observe(self, generation, sample, url, seconds, now, eligible):
        with self.lock:
            if generation != self.generation:
                return
            if sample and self.trial == sample:
                self.trial = None
            if not url or not eligible:
                return
            if url != self.primary:
                if sample == url and (not self.recent or seconds >= self.recent * .8):
                    return
                self.primary = url
                self.generation += 1
                self.trial = None
                self.slow = 0
                self.next_trial = now + 6
                self.baseline = self.recent = seconds
                return
            if self.baseline is None:
                self.baseline = self.recent = seconds
            self.recent = .6 * self.recent + .4 * seconds
            if seconds > max(self.baseline * 1.6, self.baseline + .10):
                self.slow += 1
            else:
                self.slow = 0
                self.baseline = .8 * self.baseline + .2 * seconds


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
        raw_cands = [request.url, *(getattr(state, "candidates", ()) or ())]
        same_res = [
            u for u in dict.fromkeys(raw_cands)
            if isinstance(u, str) and u.startswith("https://")
            and fingerprint(http_resume.resource(u, self.state.extractor)) == point.target
        ]
        if len(same_res) > 1 and not start and not getattr(state, "_candidates_ranked", False):
            try:
                same_res = rank_candidate_urls(same_res, request, opener, probe_bytes=512 * 1024, timeout=2.5, strict=True)[:4]
            except Exception:
                same_res = same_res[:4]
            state.candidates = tuple(same_res)
            state._candidates_ranked = True
        self.candidates = tuple(same_res) if same_res else (request.url,)
        self.routes = _Routes(self.candidates)
        self.blocks = media_ranges.ordered_blocks(
            start, point.size, point.tag, connections, self.fetch,
            lambda n: notify(n, "调整并行连接"))
        notify(min(4, connections), f"已验证分片条件（{len(self.candidates)} 条线路）" if len(self.candidates) > 1 else "已验证分片条件")

    def fetch(self, span):
        eligible = (span.end - span.offset + 1 == media_ranges.BLOCK
                    and not (self.pacer and self.pacer.word.read()))
        generation, sample, cands = self.routes.choose(time.monotonic(), eligible)
        try:
            return self._fetch_from(span, cands, generation, sample, eligible)
        except Exception:
            if sample:
                self.routes.observe(generation, sample, None, 0, time.monotonic(), False)
            raise

    def _fetch_from(self, span, cands, generation, sample, eligible):
        from yt_dlp.networking.exceptions import HTTPError, TransportError
        point = self.state.point
        for attempt in range(len(_RANGE_RETRY_DELAYS) + 1):
            req = self.request.copy()
            req.url = cands[attempt % len(cands)]
            req.headers["Range"] = f"bytes={span.offset}-{span.end}"
            req.headers["If-Range"] = span.tag
            req.headers["Accept-Encoding"] = "identity"
            started = time.monotonic()
            try:
                response = self.opener(req)
                try:
                    h = response.headers
                    length = span.end - span.offset + 1
                    etag = _hget(h, "ETag", None)
                    content_range = _hget(h, "Content-Range", "")
                    content_length = _hget(h, "Content-Length", "")
                    content_enc = str(_hget(h, "Content-Encoding", "identity") or "identity").lower()
                    transfer_enc = _hget(h, "Transfer-Encoding", "")
                    if (response.status != 206
                            or not media_ranges.same_etag(etag, span.tag)
                            or content_range != f"bytes {span.offset}-{span.end}/{point.size}"
                            or str(content_length) != str(length)
                            or content_enc != "identity"
                            or transfer_enc
                            or fingerprint(http_resume.resource(response.url, self.state.extractor)) != point.target):
                        if attempt + 1 < len(cands):
                            continue
                        raise media_ranges.SingleConnection
                    buf = bytearray()
                    while len(buf) < length:
                        chunk = response.read(min(length - len(buf), _READ_CHUNK))
                        if not chunk:
                            raise TransportError("incomplete range")
                        if self.pacer:
                            self.pacer.consume(len(chunk))
                        buf.extend(chunk)
                    if len(buf) != length:
                        raise media_ranges.SingleConnection
                    now = time.monotonic()
                    self.routes.observe(generation, sample, req.url, now - started, now,
                                        eligible and not (self.pacer and self.pacer.word.read()))
                    # An optional probe rejected by the server is not congestion
                    # on the working route.
                    return buf, bool(attempt and not sample)
                finally:
                    response.close()
            except HTTPError as error:
                error.close()
                if should_wait(error):
                    raise ServerBusy from None
                if sample and not attempt:
                    continue
                if error.status not in (500, 502, 503, 504) or attempt >= len(_RANGE_RETRY_DELAYS):
                    raise media_ranges.SingleConnection from None
            except (TransportError, OSError):
                if sample and not attempt:
                    continue
                if attempt >= len(_RANGE_RETRY_DELAYS):
                    raise media_ranges.SingleConnection from None
            time.sleep(_RANGE_RETRY_DELAYS[attempt])

    def read(self, size):
        if not self.current:
            try:
                self.current = memoryview(next(self.blocks))
                self.state._range_failures = 0
            except StopIteration:
                return b""
            except media_ranges.SingleConnection:
                from yt_dlp.networking.exceptions import TransportError
                # Only lock into permanent single-connection fallback after repeated
                # failures; a single transient CDN hiccup retries cleanly with range.
                fails = int(getattr(self.state, "_range_failures", 0)) + 1
                self.state._range_failures = fails
                if fails >= _MAX_TRANSIENT_FALLBACKS:
                    self.state.fallback = True
                    self.notify(1, "分片不可用，改用单连接并重新核对断点")
                else:
                    self.notify(2, "分片瞬时波动，正在重试多连接")
                # HttpFD closes the output before retrying. FileState enforces
                # If-Range at the actual file offset, including on this retry.
                raise TransportError("range fallback") from None
        count = min(size, len(self.current), _READ_CHUNK)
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
