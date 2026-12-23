"""Identify a public Bilibili creator space and list its uploads flat.

Only the three public creator-home addresses the pinned yt-dlp extractor
``BilibiliSpaceVideoIE`` accepts are handled here:

    https://space.bilibili.com/<mid>
    https://space.bilibili.com/<mid>/video
    https://space.bilibili.com/<mid>/upload/video

The canonical address is ``https://space.bilibili.com/<mid>/video``. The host
must be exactly ``space.bilibili.com``, ``mid`` must be a positive integer,
and no extra path segment is accepted. Everything else — including
``/upload/audio``, favourites, series, collections, bangumi and ordinary
video pages — keeps its existing route.

The protocol follows the pinned ``BilibiliSpaceVideoIE``: page 1 of
``/x/space/wbi/arc/search`` carries ``page.count`` and ``page.ps``, the page
count is ``ceil(count / ps)``, every following page is requested with the
1-based ``pn`` and the same page size, and ``list.vlist[*]`` gives the uploads
in newest-first (``pubdate``) order. Every listing request is signed by the
pinned extractor's own ``_sign_wbi`` on one reused instance, so its standard
nav key is read once per lookup; a key or signing failure is an explicit
error, never a silent unsigned request. A ``meta.attribute`` of 156 marks a
nested collection card, which is skipped: this module never expands or
follows a nested collection, never inspects a single submission, and never
downloads anything.

Every page is verified before the next one is requested: a page that reports
a different count or page size, a page number that does not name the requested
page, or a ``vlist`` length that contradicts the advertised count fails the
whole lookup instead of yielding a list that only looks complete. A page that
omits ``pn`` altogether is accepted, since that field is not part of the
pinned extractor's contract.

Rows that prove they are one submission are merged across pages: a repeated
address, a row that supplies the missing ``aid`` for an address already seen,
or a row that links an AV-only row and a BV-only row. The earliest position
and title survive, the safe BV address wins over an ``av`` fallback, the other
entries keep their relative order, and the final indexes stay continuous from
1. Contradictory identity evidence fails the whole list as a data error
instead of dropping a row.

The module is free of Qt and of yt-dlp. The worker uses it to build the
``inspect_space`` result and the entry page uses it to recognise a creator
home and to keep its canonical address.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

SPACE_HOST = "space.bilibili.com"
# Positive integers only: a leading zero would make two addresses name the
# same numeric id with different spellings, so it is not accepted at all.
_ID = re.compile(r"[1-9][0-9]*", re.ASCII)
_SPACE_PATH = re.compile(
    r"/(?P<mid>[1-9][0-9]*)(?:/(?:upload/)?video)?/?"
)
# The submission id shapes accepted from the vlist payload. A BV id keeps its
# case; the legacy av fallback is used only when the BV id is unusable.
_BV_ID = re.compile(r"BV[0-9A-Za-z]+")
_AV_ID = re.compile(r"[1-9][0-9]*", re.ASCII)

DEFAULT_API = "https://api.bilibili.com/x/space/wbi/arc/search"
# An offline fixture server may stand in for the public space API. The value
# is the whole endpoint, so tests can point it at 127.0.0.1 without patching
# code.
API_ENV = "LINK_DOWNLOADER_BILIBILI_SPACE_API"
# The page size the pinned extractor sends. The size reported by page 1 is
# used for the remaining pages so page boundaries always match the site.
PAGE_SIZE = 30
# A list this large is refused outright instead of being cut short: a
# truncated list must never look like a complete one.
MAX_ENTRIES = 3000
# ``meta.attribute`` value of a hidden-mode collection card in ``vlist``.
NESTED_COLLECTION = 156
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": f"https://{SPACE_HOST}/",
    "Origin": f"https://{SPACE_HOST}",
    "Accept-Language": "en,zh-CN;q=0.9,zh;q=0.8",
}
_EMPTY = "这个 UP 主没有可下载的投稿。"
# Fixed browser-fingerprint fields the listing endpoint expects. They carry no
# user data; the pinned extractor randomizes them, a stable value works too.
_DM_PARAMS = {
    "dm_img_list": "[]",
    "dm_img_str": "V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ",
    "dm_cover_img_str": "QU5HTEUgKEludGVsKQ",
}
_space_ie = None


class SpaceLookupError(RuntimeError):
    """The public upload list could not be read; text is safe to show."""


@dataclass(frozen=True)
class SpaceRef:
    mid: str

    @property
    def canonical_url(self) -> str:
        return f"https://{SPACE_HOST}/{self.mid}/video"


@dataclass(frozen=True)
class Entry:
    index: int
    title: str
    url: str

    def as_result(self) -> dict[str, Any]:
        return {"index": self.index, "title": self.title, "url": self.url}


def space_ref(url: str | None) -> SpaceRef | None:
    """Return the public creator home, or ``None`` for every other URL.

    ``None`` means the address is not one of the three supported creator-home
    pages, so the caller keeps its ordinary path. A collection, a series
    list, an audio upload page, a favourites list and an ordinary video page
    all return ``None`` here.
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
    if host.casefold() != SPACE_HOST:
        return None
    default_port = 443 if parts.scheme == "https" else 80
    if port is not None and port != default_port:
        return None
    match = _SPACE_PATH.fullmatch(parts.path)
    if match is None:
        return None
    return SpaceRef(match.group("mid"))


def _space_extractor():
    """Return the lazily built pinned ``BilibiliSpaceVideoIE`` instance.

    The instance is reused across pages, like the pinned extractor's own WBI
    key cache, so one nav request signs every page of a lookup. Only its
    standard ``_sign_wbi`` helper is used; the extractor never reads or
    downloads a submission.
    """
    global _space_ie
    if _space_ie is None:
        try:
            from yt_dlp import YoutubeDL
            from yt_dlp.extractor.bilibili import BilibiliSpaceVideoIE

            downloader = YoutubeDL({
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
                "cachedir": False,
                "socket_timeout": 12,
                # Keep the signer on the same stdlib HTTP transport as the
                # listing request, so both honour the same proxy settings and
                # the offline transport seam covers the nav key as well.
                "compat_opts": {"prefer-legacy-http-handler"},
            })
            _space_ie = BilibiliSpaceVideoIE(downloader)
        except Exception as error:
            raise SpaceLookupError(
                "无法使用下载引擎读取投稿列表，请重新启动应用后重试。"
            ) from error
    return _space_ie


def _sign(ref: SpaceRef, params: dict[str, Any]) -> dict[str, Any]:
    """Sign one listing request with the pinned extractor's ``_sign_wbi``."""
    signer = _space_extractor()
    try:
        return signer._sign_wbi(dict(params), ref.mid)
    except Exception as error:
        # The extractor's message can carry a URL or a signed address, so it
        # never reaches the UI.
        raise SpaceLookupError("获取投稿列表失败，请检查网络后重试。") from error


def fetch_page(ref: SpaceRef, pn: int, ps: int) -> dict[str, Any]:
    """Read one page of the public upload list through the endpoint."""
    endpoint = os.environ.get(API_ENV) or DEFAULT_API
    separator = "&" if "?" in endpoint else "?"
    # The default order is the newest publication. The pinned extractor also
    # sends the browser-fingerprint fields; only the fields that define the
    # page are sent here, so an offline fixture can serve the same shape.
    params = {
        "keyword": "",
        "mid": ref.mid,
        "order": "pubdate",
        "order_avoided": "true",
        "platform": "web",
        "pn": pn,
        "ps": ps,
        "tid": "0",
        "web_location": "333.1387",
        "special_type": "",
        "index": "0",
        **_DM_PARAMS,
    }
    params = _sign(ref, params)
    query = urlencode(params)
    request = urllib.request.Request(
        f"{endpoint}{separator}{query}",
        headers={**_HEADERS, "Referer": ref.canonical_url},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise SpaceLookupError(
            f"获取投稿列表失败，站点返回 HTTP {error.code}。"
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise SpaceLookupError("获取投稿列表失败，请检查网络后重试。") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise SpaceLookupError("投稿列表返回内容无法识别，请稍后重试。") from error
    return payload if isinstance(payload, dict) else {}


def lookup_space(ref: SpaceRef) -> tuple[str, list[Entry]]:
    """Return ``(creator title, uploads)`` in newest-first site order.

    Every page is read and verified before the next request: an empty list, a
    failed page, a page that contradicts the advertised count or page size, a
    page number that names another page, a page whose ``vlist`` length does
    not match the advertised count, or a list above :data:`MAX_ENTRIES`
    raises instead of returning a shortened or shifted list.

    Nested collection cards (``meta.attribute == 156``) are skipped and never
    expanded. Rows without a usable BV (or legacy av) id are skipped. Rows
    that prove they are one submission are merged: a repeated address, a row
    that supplies the missing ``aid`` for an address already seen, or a row
    that links an AV-only row and a BV-only row. The earliest position and
    title survive, the safe BV address wins, the other entries keep their
    relative order, and the final indexes stay continuous from 1.
    Contradictory evidence — two BV ids claiming one ``aid``, or one BV id
    claiming two ``aid`` values — fails the whole list instead of dropping or
    guessing a row.
    """
    data = _data_or_raise(fetch_page(ref, 1, PAGE_SIZE))
    title = _space_title(data, ref.mid)
    total, page_size = _page_metadata(data, 1)
    if total == 0:
        raise SpaceLookupError(_EMPTY)
    if total > MAX_ENTRIES:
        raise SpaceLookupError(
            f"这个 UP 主的投稿过多（共 {total} 条），暂不支持一次列出。"
        )
    page_count = (total + page_size - 1) // page_size

    entries: list[_Entry] = []
    by_url: dict[str, _Entry] = {}
    by_aid: dict[int, _Entry] = {}
    for number in range(1, page_count + 1):
        if number > 1:
            data = _data_or_raise(fetch_page(ref, number, page_size))
            page_total, page_size_now = _page_metadata(data, number)
            if page_total != total or page_size_now != page_size:
                raise SpaceLookupError("投稿分页信息发生变化，请稍后重试。")
        vlist = _vlist(data)
        expected = page_size if number < page_count else total - page_size * (page_count - 1)
        if len(vlist) != expected:
            raise SpaceLookupError("投稿分页数据不完整，请稍后重试。")
        for raw in vlist:
            item = _clean_row(raw)
            if item is not None:
                _absorb(entries, by_url, by_aid, item)
    live = [state for state in entries if state.alive]
    if not live:
        raise SpaceLookupError(_EMPTY)
    numbered = [
        Entry(index, state.title, state.url)
        for index, state in enumerate(live, start=1)
    ]
    return title, numbered


def _absorb(
    entries: list["_Entry"],
    by_url: dict[str, "_Entry"],
    by_aid: dict[int, "_Entry"],
    item: "_Candidate",
) -> None:
    """Fold one upload row into the known submissions.

    A known address is never dropped without reading its ``aid``: a repeated
    BV row may be the only place that names the aid of a row seen earlier.
    """
    url = _candidate_url(item)
    same = by_url.get(url)
    if same is not None:
        _learn_aid(entries, by_url, by_aid, same, item)
        return
    other = by_aid.get(item.aid) if item.aid is not None else None
    if other is not None:
        if item.bvid is None:
            # The aid already belongs to a BV address; this AV row is the
            # same submission and the BV address stays.
            return
        if other.bv:
            # A second BV id for one aid: contradictory evidence.
            raise _identity_conflict()
        # The AV-only entry gains its BV address at its existing position.
        by_url[url] = other
        other.aliases.append(url)
        other.url = url
        other.bv = True
        return
    state = _Entry(item.title, url, item.aid, item.bvid is not None, len(entries), [url])
    entries.append(state)
    by_url[url] = state
    if item.aid is not None:
        by_aid[item.aid] = state


def _candidate_url(item: "_Candidate") -> str:
    if item.bvid is None:
        return f"https://www.bilibili.com/video/av{item.aid}"
    return f"https://www.bilibili.com/video/{item.bvid}"


def _learn_aid(
    entries: list["_Entry"],
    by_url: dict[str, "_Entry"],
    by_aid: dict[int, "_Entry"],
    same: "_Entry",
    item: "_Candidate",
) -> None:
    """Read the aid a repeated address carries and link both groups."""
    if item.aid is None:
        return
    if same.aid is not None:
        if same.aid != item.aid:
            # One address cannot name two aids.
            raise _identity_conflict()
        return
    same.aid = item.aid
    other = by_aid.get(item.aid)
    if other is None or other is same:
        by_aid[item.aid] = same
        return
    _merge_groups(by_url, by_aid, same, other, item.aid)


def _merge_groups(
    by_url: dict[str, "_Entry"],
    by_aid: dict[int, "_Entry"],
    first: "_Entry",
    second: "_Entry",
    aid: int,
) -> None:
    """Merge two entries that one explicit aid proves identical.

    The earliest entry keeps its position and title; the BV address wins when
    only one side has it. The other entry is retired in place, so the
    surviving entries keep their relative order.
    """
    keeper, dropped = (first, second) if first.order <= second.order else (second, first)
    if keeper.bv and dropped.bv and keeper.url != dropped.url:
        raise _identity_conflict()
    if dropped.bv and not keeper.bv:
        keeper.url = dropped.url
        keeper.bv = True
    for url in dropped.aliases:
        by_url[url] = keeper
    keeper.aliases.extend(dropped.aliases)
    keeper.aid = aid
    dropped.alive = False
    by_aid[aid] = keeper


def _identity_conflict() -> SpaceLookupError:
    return SpaceLookupError(
        "投稿数据异常：投稿标识对应关系冲突，请稍后重试。"
    )


def _data_or_raise(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("code")
    if code != 0:
        message = {
            -404: "没有找到这个 UP 主，请检查链接。",
            -403: "这个 UP 主空间当前不可访问，请稍后重试。",
            -101: "这个 UP 主空间需要登录后才能访问。",
            -352: "站点暂时拒绝了访问，请稍后重试。",
            -412: "站点暂时限制了访问，请稍后重试。",
            62002: "这个 UP 主空间当前不可访问，请稍后重试。",
        }.get(code, "无法读取这个 UP 主的投稿列表，请检查链接后重试。")
        raise SpaceLookupError(message)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise SpaceLookupError("无法读取这个 UP 主的投稿列表，请检查链接后重试。")
    return data


def _page_metadata(data: dict[str, Any], requested: int) -> tuple[int, int]:
    """Return ``(count, page_size)`` and check the page names itself.

    ``pn`` is optional: the pinned extractor never reads it, so a response
    that omits it is accepted. When it is present it must name the page that
    was requested, otherwise the payload belongs to another page.
    """
    page = data.get("page")
    if not isinstance(page, dict):
        raise SpaceLookupError("投稿列表格式异常，请稍后重试。")
    total = page.get("count")
    page_size = page.get("ps")
    if (
        isinstance(total, bool) or not isinstance(total, int) or total < 0
        or isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1
    ):
        raise SpaceLookupError("投稿列表格式异常，请稍后重试。")
    _require_page_number(page.get("pn"), requested)
    return total, page_size


def _require_page_number(value: Any, requested: int) -> None:
    """Fail unless an included ``pn`` names the requested page."""
    if value is None:
        return
    number = value
    if isinstance(number, str):
        text = number.strip()
        number = int(text) if _ID.fullmatch(text) else None
    if isinstance(number, bool) or not isinstance(number, int) or number != requested:
        raise SpaceLookupError("投稿分页信息不一致，请稍后重试。")


def _vlist(data: dict[str, Any]) -> list[Any]:
    listing = data.get("list")
    vlist = listing.get("vlist") if isinstance(listing, dict) else None
    if not isinstance(vlist, list):
        raise SpaceLookupError("投稿列表格式异常，请稍后重试。")
    return vlist


def _space_title(data: dict[str, Any], mid: str) -> str:
    """Return the creator name reported by the listing, or a safe fallback.

    The pinned extractor keeps the creator name out of the playlist title, but
    every ``vlist`` row carries it as ``author``. A missing name falls back to
    the address's own id so the result always has a stable, non-empty title.
    """
    rows = _safe_vlist(data)
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        name = raw.get("author")
        text = name.strip() if isinstance(name, str) else ""
        if text:
            return text
    return f"UP 主 {mid}"


def _safe_vlist(data: dict[str, Any]) -> list[Any]:
    """Return the raw vlist for the title, or an empty list on a bad shape."""
    listing = data.get("list")
    vlist = listing.get("vlist") if isinstance(listing, dict) else None
    return vlist if isinstance(vlist, list) else []


@dataclass(frozen=True)
class _Candidate:
    title: str
    bvid: str | None
    aid: int | None


@dataclass
class _Entry:
    """One live submission while rows are folded in.

    ``order`` is the position the submission first appeared at; a merge keeps
    the earliest one and retires the other in place, so survivors keep their
    relative order without renumbering the maps. ``aliases`` lists every
    address that resolves to this entry (an AV entry that gains its BV address
    keeps both), so a merge can re-point all of them at the survivor.
    """

    title: str
    url: str
    aid: int | None
    bv: bool
    order: int
    aliases: list[str]
    alive: bool = True


def _clean_row(raw: Any) -> _Candidate | None:
    """Return one upload with a safe canonical id, or ``None``.

    A nested collection card (``meta.attribute == 156``) is skipped outright:
    it names a collection, not an upload, and this module never expands one.
    A usable BV id wins; the legacy av id is used only when no BV id is
    present. Anything else is skipped instead of guessed at.
    """
    if not isinstance(raw, dict):
        return None
    meta = raw.get("meta")
    if isinstance(meta, dict) and meta.get("attribute") == NESTED_COLLECTION:
        return None
    title = raw.get("title")
    title = title.strip() if isinstance(title, str) else ""
    aid = _row_aid(raw.get("aid"))
    bvid = raw.get("bvid")
    if isinstance(bvid, str) and _BV_ID.fullmatch(bvid):
        return _Candidate(title or "未命名投稿", bvid, aid)
    if aid is not None:
        return _Candidate(title or "未命名投稿", None, aid)
    return None


def _row_aid(value: Any) -> int | None:
    """Return a positive numeric aid, or ``None`` when it cannot be used."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and _AV_ID.fullmatch(value.strip()):
        return int(value.strip())
    return None
