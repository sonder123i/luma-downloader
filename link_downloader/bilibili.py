"""Identify a public Bilibili video page and list its parts.

Only single-video pages (``/video/BV…`` and ``/video/av…``) are handled here.
The caller keeps its existing path for everything else, including ``b23.tv``
short links, which stay single-video requests. The module is deliberately free
of Qt and of yt-dlp: the worker uses it to build the ``inspect_parts`` result,
and the entry page uses it to read the requested part and to keep canonical
addresses.

Every part address is canonical and carries an explicit ``p`` query, including
the first part, so the address alone always identifies the part:

    https://www.bilibili.com/video/BV1xx411c7mD/?p=1
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .clip_download import info_duration_ms
from urllib.parse import parse_qs, quote, urlsplit

# Public hosts whose ``/video/<id>`` page is the same public video page.
VIDEO_HOSTS = frozenset({
    "bilibili.com",
    "www.bilibili.com",
    "m.bilibili.com",
})
# Mixing the two alternatives instead of IGNORECASE keeps the BV id's case,
# which is significant, while accepting either case of the legacy av prefix.
_VIDEO_PATH = re.compile(r"/video/(?:(?P<bv>BV[0-9A-Za-z]+)|(?P<av>[Aa][Vv](?P<aid>[0-9]+)))/?")
_PAGE = re.compile(r"[1-9][0-9]*", re.ASCII)
DEFAULT_API = "https://api.bilibili.com/x/web-interface/view"
# An offline fixture server may stand in for the public view API. The value is
# the whole endpoint, so tests can point it at 127.0.0.1 without patching code.
API_ENV = "LINK_DOWNLOADER_BILIBILI_API"
_API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
}


class PartError(ValueError):
    """A Bilibili video address the client refuses to guess about."""


class PartLookupError(RuntimeError):
    """The public part list could not be read; text is safe to show."""


class ViewUnavailable(PartLookupError):
    """Transport failure, distinct from an invalid part or a missing video."""


@dataclass(frozen=True)
class VideoRef:
    kind: str  # "bv" or "av"
    vid: str  # canonical id: "BV…" or "av<digits>"
    page: int | None  # explicitly requested part, None when the URL has no p

    def canonical_url(self, page: int | None = None) -> str:
        number = self.page if page is None else page
        return canonical_part_url(self.vid, 1 if number is None else number)


@dataclass(frozen=True)
class Part:
    page: int
    title: str
    url: str
    duration_ms: int | None = None

    def as_result(self) -> dict[str, Any]:
        row = {"page": self.page, "title": self.title, "url": self.url}
        if self.duration_ms is not None:
            row["duration_ms"] = self.duration_ms
        return row


def video_ref(url: str | None) -> VideoRef | None:
    """Return the public video and requested part, or ``None`` for other URLs.

    ``None`` means the address is not a Bilibili single-video page at all, so
    the caller keeps its ordinary path. A Bilibili video page with an
    unusable ``p`` value raises :class:`PartError`: silently treating it as
    P1 would download a part the user did not ask for.
    """
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if host.casefold() not in VIDEO_HOSTS:
        return None
    default_port = 443 if parts.scheme == "https" else 80
    if port is not None and port != default_port:
        return None
    match = _VIDEO_PATH.fullmatch(parts.path)
    if match is None:
        return None
    if match.group("bv") is not None:
        kind, vid = "bv", match.group("bv")
    else:
        kind, vid = "av", f"av{match.group('aid')}"
    return VideoRef(kind, vid, requested_page(parts.query))


def requested_page(query: str) -> int | None:
    values = parse_qs(query, keep_blank_values=True).get("p")
    if not values:
        return None
    if len(values) != 1:
        raise PartError("分 P 参数重复，请重新粘贴链接。")
    value = values[0].strip()
    if len(value) > 9 or not _PAGE.fullmatch(value):
        raise PartError("分 P 编号无效，请重新选择分 P。")
    return int(value)


def canonical_part_url(vid: str, page: int) -> str:
    """Return the canonical address of one part, always with an explicit p."""
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        raise PartError("分 P 编号无效，请重新选择分 P。")
    return f"https://www.bilibili.com/video/{vid}/?p={page}"


def request_url(url: str) -> str:
    """Canonicalize a video-page request and keep its part identity.

    A Bilibili video page without ``p`` means its first part, so the request
    carries ``p=1`` from here on. Other addresses, including ``b23.tv``, are
    returned unchanged.
    """
    ref = video_ref(url)
    if ref is None:
        return url
    return ref.canonical_url()


def https_page(url: str) -> str:
    """Rewrite a plain-HTTP Bilibili video page to its canonical HTTPS address.

    Only ``http://`` video pages are rewritten; any other address is returned
    unchanged.  The session guard itself stays HTTPS-only, so this merely
    lets a pasted ``http://`` page reach the same secure origin as its
    ``https://`` form instead of staying silently anonymous.
    """
    if not isinstance(url, str):
        return url
    try:
        parts = urlsplit(url.strip())
        ref = video_ref(url)
    except (ValueError, PartError):
        return url
    if parts.scheme != "http" or ref is None:
        return url
    return ref.canonical_url()


def part_title(page: int, title: str) -> str:
    """A stable label for a part, used for queue names and history titles."""
    text = title.strip()
    return f"P{page} {text}".strip() if text else f"P{page}"


def fetch_view(ref: VideoRef, *, source_url=None) -> dict[str, Any]:
    """Read the public view JSON for ``ref`` through the configured endpoint."""
    endpoint = os.environ.get(API_ENV) or DEFAULT_API
    key, value = ("bvid", ref.vid) if ref.kind == "bv" else ("aid", ref.vid[2:])
    separator = "&" if "?" in endpoint else "?"
    request = urllib.request.Request(
        f"{endpoint}{separator}{key}={quote(value)}", headers=_API_HEADERS
    )
    # Add cookies only to this fixed API request. CookieJar adds an
    # unredirected header, so redirects do not carry the session.
    if source_url and not os.environ.get(API_ENV):
        from . import bilibili_login
        try:
            trusted = bilibili_login.trusted_url(source_url) and request_url(source_url) == ref.canonical_url()
        except PartError:
            trusted = False  # An unusable part never authorizes a session cookie.
        if trusted:
            session = bilibili_login.SessionStore().load()
            if session:
                bilibili_login.session_cookiejar(session).add_cookie_header(request)
    try:
        with urllib.request.urlopen(request, timeout=6) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (412, 429) or (error.code == 503 and error.headers and "Retry-After" in error.headers):
            raise PartLookupError("分 P 请求受限，请稍后手动重试。" if error.code != 412
                                  else "请在 B 站完成安全验证后再读取分 P。") from error
        failure = ViewUnavailable if error.code == 408 or error.code >= 500 else PartLookupError
        raise failure(
            f"获取分 P 列表失败，站点返回 HTTP {error.code}。"
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ViewUnavailable("分 P 接口连接失败。") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PartLookupError("分 P 列表返回内容无法识别，请稍后重试。") from error
    return payload if isinstance(payload, dict) else {}


def lookup_parts(ref: VideoRef, *, source_url=None, season=None) -> tuple[str, list[Part]]:
    """Return ``(video title, parts)`` sorted by part number.

    A per-part title falls back to ``P<n>`` so the result always carries a
    string. Missing, duplicated or non-positive page numbers fail the whole
    lookup instead of producing a guessed list.
    """
    payload = fetch_view(ref, source_url=source_url) if source_url else fetch_view(ref)
    code = payload.get("code")
    if code in (-412, -352):
        raise PartLookupError("请在 B 站完成安全验证后再读取分 P。")
    if code == -509:
        raise PartLookupError("分 P 请求过于频繁，请稍后重试。")
    if code == -503:
        raise ViewUnavailable("分 P 接口暂时不可用，请稍后重试。")
    if code != 0:
        message = {
            -101: "读取分 P 需要登录，请检查 B 站账号。",
            -404: "没有找到这个视频，请检查链接。",
            -403: "这个视频当前不可访问，请稍后重试。",
            62002: "这个视频当前不可访问，请稍后重试。",
        }.get(code, "无法读取这个视频的分 P 列表，请检查链接后重试。")
        raise PartLookupError(message)
    return parse_view(ref, payload.get("data"), season)


def page_view(ref, html, season=None):
    marker = re.search(r'window\.__INITIAL_STATE__\s*=\s*', html)
    if not marker:
        raise ViewUnavailable("视频页面未提供分 P 信息。")
    try:
        state, _ = json.JSONDecoder().raw_decode(html, marker.end())
    except (ValueError, RecursionError) as exc:
        raise ViewUnavailable("无法读取视频页面信息。") from exc
    data = state.get("videoData") if isinstance(state, dict) else None
    if not isinstance(data, dict):
        raise ViewUnavailable("视频页面未提供分 P 信息。")
    key, expected = ("bvid", ref.vid) if ref.kind == "bv" else ("aid", ref.vid[2:])
    if str(data.get(key)) != expected:
        raise PartLookupError("视频页面与请求的编号不一致。")
    return parse_view(ref, data, season)


def season_entries(data, current):
    """Keep the site's episode order, with only canonical BV links."""
    season = data.get("ugc_season")
    sections = season.get("sections") if isinstance(season, dict) else None
    if not isinstance(sections, list):
        return []
    entries = {}
    for section_no, section in enumerate(sections, 1):
        episodes = section.get("episodes") if isinstance(section, dict) else None
        if not isinstance(episodes, list):
            continue
        section_name = section.get("title")
        section_name = section_name.strip()[:48] if isinstance(section_name, str) else ""
        for episode in episodes:
            if not isinstance(episode, dict):
                continue
            vid = episode.get("bvid")
            if not isinstance(vid, str) or not re.fullmatch(r"BV[0-9A-Za-z]{10}", vid):
                continue
            title = episode.get("title")
            page = episode.get("page", {})
            number = page.get("page", 1) if isinstance(page, dict) else page
            if type(number) is not int or not 1 <= number <= 10000:
                continue
            arc = episode.get("arc")
            arc = arc if isinstance(arc, dict) else {}
            entries.setdefault((vid, number), {
                "title": (title.strip()[:200] if isinstance(title, str) else "") or vid,
                "url": canonical_part_url(vid, number),
                "section": section_name or f"第 {section_no} 组",
                "duration_ms": (info_duration_ms(page) if isinstance(page, dict) else None) or info_duration_ms(arc),
            })
            if len(entries) > 1000:
                return []
    if len(entries) < 2 or (current, 1) not in entries:
        return []
    rows = list(entries.values())
    if isinstance(season.get("title"), str):
        rows[0]["seasonTitle"] = season["title"].strip()[:120]
    return rows


def parse_view(ref, data, season=None):
    if not isinstance(data, dict):
        raise PartLookupError("无法读取这个视频的分 P 列表，请检查链接后重试。")
    # Some compatible endpoints omit the identifier. Never attach another
    # video's part list to the requested URL if an identifier is supplied.
    key, expected = ("bvid", ref.vid) if ref.kind == "bv" else ("aid", ref.vid[2:])
    if key in data and str(data[key]) != expected:
        raise PartLookupError("分 P 列表与请求的视频编号不一致，请重新解析。")
    pages = data.get("pages")
    if not isinstance(pages, list) or not pages:
        raise PartLookupError("这个视频没有可下载的分 P。")
    parts: list[Part] = []
    seen: set[int] = set()
    for raw in pages:
        if not isinstance(raw, dict):
            raise PartLookupError("分 P 列表格式异常，请稍后重试。")
        number = raw.get("page")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise PartLookupError("分 P 列表格式异常，请稍后重试。")
        if number in seen:
            raise PartLookupError("分 P 列表格式异常，请稍后重试。")
        seen.add(number)
        name = raw.get("part")
        title = name.strip() if isinstance(name, str) else ""
        parts.append(Part(number, title or f"P{number}",
                          canonical_part_url(ref.vid, number), info_duration_ms(raw)))
    parts.sort(key=lambda part: part.page)
    if season is not None and ref.kind == "bv" and data.get("bvid") == ref.vid:
        season.extend(season_entries(data, ref.vid))
    title = data.get("title")
    return (title.strip() if isinstance(title, str) and title.strip() else "未命名视频",
            parts)


def require_part(ref: VideoRef, lookup=lookup_parts) -> None:
    """Fail when an explicit ``p`` is not in the live part list.

    yt-dlp reads the part list itself but falls back to the video's default
    cid when the requested number is past the end, which would silently
    download another part. Checking before an inspect or download keeps a
    bad explicit address an error instead.
    """
    if ref.page is None:
        return
    _title, parts = lookup(ref)
    if all(part.page != ref.page for part in parts):
        raise PartLookupError(f"请求的分 P 不存在，共 {len(parts)} 个分 P。")

