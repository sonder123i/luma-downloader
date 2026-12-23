"""Identify a public Bilibili favourites folder and list its submissions.

Only the two public favourites addresses the pinned yt-dlp extractor
``BilibiliFavoritesListIE`` accepts are handled here:

    https://space.bilibili.com/<mid>/favlist?fid=<fid>
    https://www.bilibili.com/medialist/detail/ml<fid>

The second form also works on the bare ``bilibili.com`` host; ``m.bilibili.com``
does not, because the pinned extractor's pattern accepts only ``www.`` or no
sub-domain. ``mid`` and ``fid`` must be positive integers without a leading
zero, the host and the whole path are matched exactly, and the space form must
carry exactly one ``fid`` value. Tracking parameters and ``ftype``/``ctype``
selectors do not name another folder, so they are accepted and then dropped.
The canonical address is:

    https://www.bilibili.com/medialist/detail/ml<fid>

Everything else — watch later, every other ``/medialist/...`` route, ordinary
video and part pages, collections, creator homes and series lists — keeps its
existing route.

The protocol follows the pinned ``BilibiliFavoritesListIE``: page 1 of
``/x/v3/fav/resource/list`` carries ``data.info.title`` and
``data.info.media_count`` and each page asks for ``media_id`` with the 1-based
``pn`` and the pinned ``ps=20``. The pinned extractor reads only page 1 there
and takes the complete submission list from ``/x/v3/fav/resource/ids``; this
module instead pages the listing endpoint, because that is the response that
also carries the per-submission titles the result needs. Each page is verified
before the next one is requested: a page that reports a different
``media_count``, a page with a different number of entries than the count
announces, or a ``has_more`` flag that contradicts the page position fails the
whole lookup instead of yielding a list that only looks complete. A page whose
recognizable submission identities repeat an earlier page's non-empty set is
also a pagination failure: an endpoint echoing one page must not pass for a
complete folder, while a partial overlap between two pages is still merged by
the identity rules below. An empty, private, restricted, oversized or
truncated folder is an explicit error.

``data.info.attr``'s lowest bit marks a private folder. The site can answer
with ``code == 0`` for such a folder, including an empty one, so that bit is
checked before the empty count and before any media row is read.

The advertised ``media_count`` is treated as the folder's real size: the raw
``medias`` rows of every page must add up to it. Whether the live endpoint
counts unavailable rows in that number is not verified yet; if it counts a
row it does not return, the lookup fails loudly rather than returning a short
list.

Rows that are not usable public video submissions are skipped: only a row
whose ``type`` is exactly the ordinary video value is accepted, an ``attr``
that marks the item invalid is skipped, and a row without a usable BV (or
explicit video ``av``) id is skipped. A row that omits ``type`` is skipped
instead of being guessed at. Rows that prove they are one submission are
merged across pages: a repeated address, a row that supplies the missing
``aid`` for an address already seen, or a row that links an AV-only row and a
BV-only row. The earliest position and title survive, the safe BV address wins,
the other entries keep their relative order, and the final indexes stay
continuous from 1. Contradictory identity evidence fails the whole list as a
data error instead of dropping a row.

Only this public metadata is read: the module never expands a nested
collection, never inspects a single submission and never downloads anything.
It is free of Qt and of yt-dlp. The worker uses it to build the
``inspect_favorites`` result and the entry page uses it to recognise a folder
and to keep its canonical address.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

SPACE_HOST = "space.bilibili.com"
# The pinned extractor accepts the detail route on ``www.bilibili.com`` and on
# the bare host, but not on ``m.bilibili.com``.
DETAIL_HOSTS = frozenset({"bilibili.com", "www.bilibili.com"})
# Positive integers only: a leading zero would make two addresses name the
# same numeric id with different spellings, so it is not accepted at all.
_ID = re.compile(r"[1-9][0-9]*", re.ASCII)
_SPACE_PATH = re.compile(r"/(?P<mid>[1-9][0-9]*)/favlist/?")
_DETAIL_PATH = re.compile(r"/medialist/detail/ml(?P<fid>[1-9][0-9]*)/?")
# The submission id shapes accepted from the media payload. A BV id keeps its
# case; the legacy av fallback is used only when no BV id is present.
_BV_ID = re.compile(r"BV[0-9A-Za-z]+")
_AV_ID = re.compile(r"[1-9][0-9]*", re.ASCII)
# ``data.medias[*].type`` value of an ordinary video submission.
VIDEO_TYPE = 2

DEFAULT_API = "https://api.bilibili.com/x/v3/fav/resource/list"
# An offline fixture server may stand in for the public favourites API. The
# value is the whole endpoint, so tests can point it at 127.0.0.1 without
# patching code.
API_ENV = "LINK_DOWNLOADER_BILIBILI_FAVORITES_API"
# The page size the pinned extractor sends.
PAGE_SIZE = 20
# A list this large is refused outright instead of being cut short: a
# truncated list must never look like a complete one.
MAX_ENTRIES = 3000
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
    "Accept-Language": "en,zh-CN;q=0.9,zh;q=0.8",
}
_EMPTY = "这个收藏夹还没有收藏内容。"
_NO_VIDEO = "这个收藏夹没有可用的公开视频投稿。"
_PRIVATE = "这个收藏夹是私密的，只有创建者登录后才能查看。"


class FavoritesLookupError(RuntimeError):
    """The public favourites list could not be read; text is safe to show."""


@dataclass(frozen=True)
class FavoritesRef:
    fid: str

    @property
    def canonical_url(self) -> str:
        return f"https://www.bilibili.com/medialist/detail/ml{self.fid}"


@dataclass(frozen=True)
class Entry:
    index: int
    title: str
    url: str

    def as_result(self) -> dict[str, Any]:
        return {"index": self.index, "title": self.title, "url": self.url}


def favorites_ref(url: str | None) -> FavoritesRef | None:
    """Return the public favourites folder, or ``None`` for every other URL.

    ``None`` means the address is not one of the two supported folder pages,
    so the caller keeps its ordinary path. Watch later, another
    ``/medialist/...`` route, an ordinary video or part page, a collection, a
    creator home and a series list all return ``None`` here.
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
    default_port = 443 if parts.scheme == "https" else 80
    if port is not None and port != default_port:
        return None
    host = host.casefold()
    match = _SPACE_PATH.fullmatch(parts.path)
    if match is not None:
        if host != SPACE_HOST:
            return None
        values = parse_qs(parts.query, keep_blank_values=True).get("fid")
        if not values or len(values) != 1:
            return None
        fid = values[0].strip()
        if not _ID.fullmatch(fid):
            return None
        return FavoritesRef(fid)
    match = _DETAIL_PATH.fullmatch(parts.path)
    if match is None or host not in DETAIL_HOSTS:
        return None
    return FavoritesRef(match.group("fid"))


def fetch_page(ref: FavoritesRef, pn: int, ps: int) -> dict[str, Any]:
    """Read one page of the public favourites listing through the endpoint."""
    endpoint = os.environ.get(API_ENV) or DEFAULT_API
    separator = "&" if "?" in endpoint else "?"
    query = urlencode({"media_id": ref.fid, "pn": pn, "ps": ps})
    request = urllib.request.Request(
        f"{endpoint}{separator}{query}",
        headers={**_HEADERS, "Referer": ref.canonical_url},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise FavoritesLookupError(
                "这个收藏夹当前不可访问，可能需要登录或它已设为私密。"
            ) from error
        if error.code == 412:
            raise FavoritesLookupError(
                "站点暂时限制了访问（HTTP 412），请稍后重试。"
            ) from error
        raise FavoritesLookupError(
            f"获取收藏夹列表失败，站点返回 HTTP {error.code}。"
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise FavoritesLookupError("获取收藏夹列表失败，请检查网络后重试。") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FavoritesLookupError("收藏夹列表返回内容无法识别，请稍后重试。") from error
    return payload if isinstance(payload, dict) else {}


def lookup_favorites(ref: FavoritesRef) -> tuple[str, list[Entry]]:
    """Return ``(folder title, submissions)`` in site order.

    Every page is read and verified before the next request: an empty folder,
    a private or restricted folder, a failed page, a page that contradicts the
    advertised ``media_count``, a page whose entry count contradicts that
    count, a ``has_more`` flag that contradicts the page position, or a folder
    above :data:`MAX_ENTRIES` raises instead of returning a shortened or
    shifted list.

    Rows without a usable public video id, non-video rows and rows marked
    invalid are skipped. Rows that prove they are one submission are merged:
    a repeated address, a row that supplies the missing ``aid`` for an
    address already seen, or a row that links an AV-only row and a BV-only
    row. The earliest position and title survive, the safe BV address wins,
    the other entries keep their relative order, and the final indexes stay
    continuous from 1.

    Contradictory identity evidence — two different BV ids claiming one
    ``aid``, or one BV id claiming two ``aid`` values — fails the whole list
    as a data error instead of dropping a row. No id is ever inferred from
    another field.
    """
    data = _data_or_raise(fetch_page(ref, 1, PAGE_SIZE))
    _require_public(data)
    title = _folder_title(data, ref.fid)
    total = _media_count(data)
    if total == 0:
        raise FavoritesLookupError(_EMPTY)
    if total > MAX_ENTRIES:
        raise FavoritesLookupError(
            f"这个收藏夹的收藏过多（共 {total} 条），暂不支持一次列出。"
        )
    page_count = (total + PAGE_SIZE - 1) // PAGE_SIZE

    entries: list[_Entry] = []
    by_url: dict[str, _Entry] = {}
    by_aid: dict[int, _Entry] = {}
    page_identities: dict[frozenset[tuple[str, int | str]], int] = {}
    for number in range(1, page_count + 1):
        if number > 1:
            data = _data_or_raise(fetch_page(ref, number, PAGE_SIZE))
            _require_public(data)
            if _media_count(data) != total:
                raise FavoritesLookupError("收藏夹分页信息发生变化，请稍后重试。")
        medias = _medias(data)
        expected = PAGE_SIZE if number < page_count else total - PAGE_SIZE * (page_count - 1)
        if len(medias) != expected:
            raise FavoritesLookupError("收藏夹分页数据不完整，请稍后重试。")
        _check_has_more(data, number < page_count)
        _check_page_identity(page_identities, medias, number)
        for raw in medias:
            item = _clean_media(raw)
            if item is not None:
                _absorb(entries, by_url, by_aid, item)
    live = [state for state in entries if state.alive]
    if not live:
        raise FavoritesLookupError(_NO_VIDEO)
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
    """Fold one media row into the known submissions.

    A known address is never dropped without reading its ``aid``: a repeated
    BV row may be the only place that names the aid of a row seen earlier.
    """
    same = by_url.get(item.url)
    if same is not None:
        _learn_aid(by_url, by_aid, same, item)
        return
    other = by_aid.get(item.aid) if item.aid is not None else None
    if other is not None:
        if not item.bv:
            # The aid already belongs to a BV address; this AV row is the
            # same submission and the BV address stays.
            return
        if other.bv:
            # A second BV id for one aid: contradictory evidence.
            raise _identity_conflict()
        # The AV-only entry gains its BV address at its existing position.
        by_url[item.url] = other
        other.aliases.append(item.url)
        other.url = item.url
        other.bv = True
        return
    state = _Entry(item.title, item.url, item.aid, item.bv, len(entries), [item.url])
    entries.append(state)
    by_url[item.url] = state
    if item.aid is not None:
        by_aid[item.aid] = state


def _learn_aid(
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


def _identity_conflict() -> FavoritesLookupError:
    return FavoritesLookupError(
        "收藏夹数据异常：投稿标识对应关系冲突，请稍后重试。"
    )


def _data_or_raise(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("code")
    if code != 0:
        message = {
            -400: "收藏夹链接无效，请检查后重试。",
            -403: _PRIVATE,
            -404: "没有找到这个收藏夹，请检查链接。",
            -101: "这个收藏夹需要登录后才能查看。",
            -352: "站点暂时拒绝了访问，请稍后重试。",
            -412: "站点暂时限制了访问，请稍后重试。",
            62002: "这个收藏夹当前不可访问，请稍后重试。",
        }.get(code, "无法读取这个收藏夹的投稿列表，请检查链接后重试。")
        raise FavoritesLookupError(message)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise FavoritesLookupError("无法读取这个收藏夹的投稿列表，请检查链接后重试。")
    return data


def _folder_title(data: dict[str, Any], fid: str) -> str:
    info = data.get("info")
    name = info.get("title") if isinstance(info, dict) else None
    text = name.strip() if isinstance(name, str) else ""
    return text or f"收藏夹 {fid}"


def _media_count(data: dict[str, Any]) -> int:
    """Return the advertised total and reject a payload without one."""
    info = data.get("info")
    if not isinstance(info, dict):
        raise FavoritesLookupError("收藏夹列表格式异常，请稍后重试。")
    total = info.get("media_count")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise FavoritesLookupError("收藏夹列表格式异常，请稍后重试。")
    return total


def _require_public(data: dict[str, Any]) -> None:
    """Fail when ``info.attr``'s lowest bit marks a private folder.

    The live endpoint can answer a private folder with ``code == 0`` and an
    empty ``medias`` list, so this bit has to be read before the empty count
    is trusted. A payload without ``info`` is left for :func:`_media_count`
    to reject with its own format error.
    """
    info = data.get("info")
    if not isinstance(info, dict):
        return
    if _private_attr(info.get("attr")):
        raise FavoritesLookupError(_PRIVATE)


def _private_attr(value: Any) -> bool:
    """True when an ``info.attr`` value has the private bit set."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bool(value & 1)
    if isinstance(value, str):
        text = value.strip()
        return text.isdigit() and bool(int(text) & 1)
    return False


def _check_page_identity(
    seen: dict[frozenset[tuple[str, int | str]], int],
    medias: list[Any],
    number: int,
) -> None:
    """Fail when a whole page repeats an earlier page's submission set.

    Only a page that carries at least one recognizable identity can prove a
    repeat; a page of id-less rows is left to the row-level skips. A partial
    overlap (some rows repeat) is legal and is folded later by ``_absorb``.
    """
    identity = _page_identity(medias)
    if not identity:
        return
    previous = seen.get(identity)
    if previous is not None:
        raise FavoritesLookupError(
            f"收藏夹分页返回了重复内容（第 {previous} 页与第 {number} 页相同），"
            "请稍后重试。"
        )
    seen[identity] = number


def _page_identity(medias: list[Any]) -> frozenset[tuple[str, int | str]]:
    """Return the recognizable submission identities on one page.

    A row carries an identity when it names a usable BV id or a positive aid;
    invalid and non-video rows still count, because an echoed page must be
    recognized even when every row will be skipped later. The first usable
    address is the identity, matching the BV-first rule used for merging.
    """
    identities: set[tuple[str, int | str]] = set()
    for raw in medias:
        if not isinstance(raw, dict):
            continue
        bvid = raw.get("bvid")
        if isinstance(bvid, str) and _BV_ID.fullmatch(bvid):
            identities.add(("bv", bvid))
            continue
        aid = _media_aid(raw.get("id"))
        if aid is not None:
            identities.add(("aid", aid))
    return frozenset(identities)


def _medias(data: dict[str, Any]) -> list[Any]:
    medias = data.get("medias")
    if not isinstance(medias, list):
        raise FavoritesLookupError("收藏夹列表格式异常，请稍后重试。")
    return medias


def _check_has_more(data: dict[str, Any], expected: bool) -> None:
    """Fail when an included ``has_more`` flag contradicts the page position.

    The pinned extractor never reads this field, so a response that omits it
    is accepted; when it is present it must agree with ``media_count``.
    """
    if "has_more" not in data:
        return
    value = data.get("has_more")
    if isinstance(value, bool):
        if value != expected:
            raise FavoritesLookupError("收藏夹分页信息不一致，请稍后重试。")
        return
    if isinstance(value, int) and not isinstance(value, bool) and value in (0, 1):
        if bool(value) != expected:
            raise FavoritesLookupError("收藏夹分页信息不一致，请稍后重试。")
        return
    raise FavoritesLookupError("收藏夹分页信息异常，请稍后重试。")


@dataclass(frozen=True)
class _Candidate:
    title: str
    url: str
    aid: int | None
    bv: bool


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


def _clean_media(raw: Any) -> _Candidate | None:
    """Return one usable public video submission, or ``None``.

    Only a row whose ``type`` names an ordinary video is accepted; a row that
    omits the marker, names another kind or is marked invalid is skipped
    instead of being guessed at. A usable BV id wins; the legacy av id is
    used only for a row that is explicitly a video.
    """
    if not isinstance(raw, dict):
        return None
    if raw.get("type") != VIDEO_TYPE:
        return None
    if not _available(raw.get("attr")):
        return None
    title = raw.get("title")
    title = title.strip() if isinstance(title, str) else ""
    aid = _media_aid(raw.get("id"))
    bvid = raw.get("bvid")
    if isinstance(bvid, str) and _BV_ID.fullmatch(bvid):
        return _Candidate(title or "未命名投稿",
                          f"https://www.bilibili.com/video/{bvid}", aid, True)
    if aid is not None:
        return _Candidate(title or "未命名投稿",
                          f"https://www.bilibili.com/video/av{aid}", aid, False)
    return None


def _available(attr: Any) -> bool:
    """True when the media's ``attr`` says it is a normal, usable item."""
    if attr is None:
        return True
    if isinstance(attr, bool):
        return not attr
    if isinstance(attr, int):
        return attr == 0
    if isinstance(attr, str):
        return attr.strip() == "0"
    return False


def _media_aid(value: Any) -> int | None:
    """Return a positive numeric aid, or ``None`` when it cannot be used."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and _AV_ID.fullmatch(value.strip()):
        return int(value.strip())
    return None
