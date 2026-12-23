"""Identify a public Bilibili creator collection and list its submissions.

Only the two public collection addresses the pinned yt-dlp extractor
``BilibiliCollectionListIE`` accepts are handled here:

    https://space.bilibili.com/<mid>/lists/<sid>            (no type or type=season)
    https://space.bilibili.com/<mid>/channel/collectiondetail?sid=<sid>

Everything else — the creator homepage, uploads, favourites, series lists
(``type=series``), bangumi and ordinary video pages — is not a collection and
keeps its existing route. Identifiers must be positive integers and the host
and path are matched exactly; the pinned extractor's patterns are unanchored
prefix matches, which would also accept ``lists/0`` or extra path segments,
so they are tightened here instead of reused verbatim.

The protocol mirrors the pinned extractor: page 1 of
``/x/polymer/web-space/seasons_archives_list`` carries ``page.total`` and
``page.page_size``, the page count is ``ceil(total / page_size)``, every
following page is requested with ``page_num`` (1-based) and the same page
size, and ``archives[*].bvid`` gives the submission in site order. Only this
metadata endpoint is read: no per-submission view request and no download is
made here.

Every page is verified before the next one is requested: a page that reports a
different total or page size, a page number that does not name the requested
page, or an entry count that contradicts the advertised total fails the whole
lookup instead of yielding a list that only looks complete. A page that omits
``page_num`` altogether is accepted, since that field is not part of the
pinned extractor's contract.

Rows that prove they are one submission are merged across pages: a repeated
address, a row that supplies the missing ``aid`` for an address already seen,
or a row that links an AV-only row and a BV-only row. The earliest position
and title are kept, the safe BV address wins over an ``av`` fallback, the
other entries keep their relative order, and the final indexes stay
continuous. Merging never guesses: only an explicit shared ``aid`` is
evidence, and contradictory evidence (two BV ids for one aid, or one BV id
for two aids) fails the whole list as a data error instead of dropping a row.

The module is free of Qt and of yt-dlp. The worker uses it to build the
``inspect_collection`` result and the entry page uses it to recognise a
collection and to keep its canonical address.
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

COLLECTION_HOST = "space.bilibili.com"
# Positive integers only: a leading zero would make two addresses name the
# same numeric id with different spellings, so it is not accepted at all.
_ID = re.compile(r"[1-9][0-9]*", re.ASCII)
_LISTS_PATH = re.compile(r"/(?P<mid>[1-9][0-9]*)/lists/(?P<sid>[1-9][0-9]*)/?")
_LEGACY_PATH = re.compile(r"/(?P<mid>[1-9][0-9]*)/channel/collectiondetail/?")
# The submission id shapes accepted from the archives payload. A BV id keeps
# its case; the legacy av fallback is used only when the BV id is unusable.
_BV_ID = re.compile(r"BV[0-9A-Za-z]+")
_AV_ID = re.compile(r"[1-9][0-9]*", re.ASCII)

DEFAULT_API = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list"
# An offline fixture server may stand in for the public list API. The value is
# the whole endpoint, so tests can point it at 127.0.0.1 without patching code.
API_ENV = "LINK_DOWNLOADER_BILIBILI_COLLECTION_API"
# The page size the pinned extractor sends. The size reported by page 1 is
# used for the remaining pages so page boundaries always match the site.
PAGE_SIZE = 30
# A list this large is refused outright instead of being cut short: a
# truncated list must never look like a complete one.
MAX_ENTRIES = 3000
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": "https://space.bilibili.com/",
}
_EMPTY = "这个合集没有可下载的投稿。"


class CollectionLookupError(RuntimeError):
    """The public collection list could not be read; text is safe to show."""


@dataclass(frozen=True)
class CollectionRef:
    mid: str
    sid: str

    @property
    def canonical_url(self) -> str:
        return f"https://{COLLECTION_HOST}/{self.mid}/lists/{self.sid}"


@dataclass(frozen=True)
class Entry:
    index: int
    title: str
    url: str

    def as_result(self) -> dict[str, Any]:
        return {"index": self.index, "title": self.title, "url": self.url}


def collection_ref(url: str | None) -> CollectionRef | None:
    """Return the public collection address, or ``None`` for every other URL.

    ``None`` means the address is not one of the two supported collection
    pages, so the caller keeps its ordinary path. A series list, a creator
    homepage, a favourites list and an ordinary video page all return
    ``None`` here.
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
    if host.casefold() != COLLECTION_HOST:
        return None
    default_port = 443 if parts.scheme == "https" else 80
    if port is not None and port != default_port:
        return None
    match = _LISTS_PATH.fullmatch(parts.path)
    if match is not None:
        # ``type`` selects between a collection and a series list on the
        # modern path; the old path is always a collection page.
        if not _collection_type(parts.query):
            return None
        return CollectionRef(match.group("mid"), match.group("sid"))
    match = _LEGACY_PATH.fullmatch(parts.path)
    if match is None:
        return None
    values = parse_qs(parts.query, keep_blank_values=True).get("sid")
    if not values or len(values) != 1:
        return None
    sid = values[0].strip()
    if not _ID.fullmatch(sid):
        return None
    return CollectionRef(match.group("mid"), sid)


def _collection_type(query: str) -> bool:
    """True when the query selects a collection: no type or ``type=season``.

    ``type=series`` names a series list, which the pinned extractor serves
    through a different extractor, so it must keep the original path.
    """
    values = parse_qs(query, keep_blank_values=True).get("type")
    return not values or all(value.strip() == "season" for value in values)


def fetch_page(ref: CollectionRef, page_num: int, page_size: int) -> dict[str, Any]:
    """Read one page of the public collection list through the endpoint."""
    endpoint = os.environ.get(API_ENV) or DEFAULT_API
    separator = "&" if "?" in endpoint else "?"
    query = urlencode({
        "mid": ref.mid,
        "season_id": ref.sid,
        "page_num": page_num,
        "page_size": page_size,
    })
    request = urllib.request.Request(
        f"{endpoint}{separator}{query}",
        headers={**_HEADERS, "Referer": ref.canonical_url},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise CollectionLookupError(
            f"获取合集列表失败，站点返回 HTTP {error.code}。"
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CollectionLookupError("获取合集列表失败，请检查网络后重试。") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CollectionLookupError("合集列表返回内容无法识别，请稍后重试。") from error
    return payload if isinstance(payload, dict) else {}


def lookup_collection(ref: CollectionRef) -> tuple[str, list[Entry]]:
    """Return ``(collection title, submissions)`` in site order.

    Every page is read and verified before the next request: an empty list, a
    failed page, a page that contradicts the advertised total or page size, a
    page number that names another page, a page whose entry count does not
    match the advertised total, or a list above :data:`MAX_ENTRIES` raises
    instead of returning a shortened or shifted list.

    Submissions without a usable BV (or legacy av) id are skipped. Rows that
    prove they are one submission are merged: a repeated address, or a row
    that supplies the missing ``aid`` for an address already seen, or a row
    that links an AV-only row and a BV-only row. The earliest position and
    its title survive, the safe BV address wins, the other entries keep their
    relative order, and the final indexes stay continuous from 1.

    Contradictory identity evidence — two different BV ids claiming one
    ``aid``, or one BV id claiming two ``aid`` values — fails the whole list
    as a data error instead of dropping a row. No id is ever inferred from
    another field.
    """
    data = _data_or_raise(fetch_page(ref, 1, PAGE_SIZE))
    title = _collection_title(data)
    total, page_size = _page_metadata(data, 1)
    if total == 0:
        raise CollectionLookupError(_EMPTY)
    if total > MAX_ENTRIES:
        raise CollectionLookupError(
            f"合集投稿过多（共 {total} 条），暂不支持一次列出。"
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
                raise CollectionLookupError("合集分页信息发生变化，请稍后重试。")
        archives = data.get("archives")
        if not isinstance(archives, list):
            raise CollectionLookupError("合集列表格式异常，请稍后重试。")
        expected = page_size if number < page_count else total - page_size * (page_count - 1)
        if len(archives) != expected:
            raise CollectionLookupError("合集分页数据不完整，请稍后重试。")
        _absorb_rows(entries, by_url, by_aid, archives)
    live = [state for state in entries if state.alive]
    if not live:
        raise CollectionLookupError(_EMPTY)
    numbered = [
        Entry(index, state.title, state.url)
        for index, state in enumerate(live, start=1)
    ]
    return title, numbered


def _absorb_rows(
    entries: list["_Entry"],
    by_url: dict[str, "_Entry"],
    by_aid: dict[int, "_Entry"],
    archives: list[Any],
) -> None:
    for raw in archives:
        item = _clean_entry(raw)
        if item is not None:
            _absorb(entries, by_url, by_aid, item)


def _absorb(
    entries: list["_Entry"],
    by_url: dict[str, "_Entry"],
    by_aid: dict[int, "_Entry"],
    item: "_Candidate",
) -> None:
    """Fold one row into the known submissions.

    A known address is never dropped without reading its ``aid``: a repeated
    BV row may be the only place that names the aid of a row seen earlier.
    """
    same = by_url.get(item.url)
    if same is not None:
        _learn_aid(entries, by_url, by_aid, same, item)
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
            # One BV id cannot name two aids.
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


def _identity_conflict() -> CollectionLookupError:
    return CollectionLookupError(
        "合集数据异常：投稿标识对应关系冲突，请稍后重试。"
    )


def _data_or_raise(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("code")
    if code != 0:
        message = {
            -404: "没有找到这个合集，请检查链接。",
            -403: "这个合集当前不可访问，请稍后重试。",
            62002: "这个合集当前不可访问，请稍后重试。",
        }.get(code, "无法读取这个合集的投稿列表，请检查链接后重试。")
        raise CollectionLookupError(message)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise CollectionLookupError("无法读取这个合集的投稿列表，请检查链接后重试。")
    return data


def _page_metadata(data: dict[str, Any], requested: int) -> tuple[int, int]:
    """Return ``(total, page_size)`` and check the page names itself.

    ``page_num`` is optional: the pinned extractor never reads it, so a
    response that omits it is accepted. When it is present it must name the
    page that was requested, otherwise the payload belongs to another page.
    """
    page = data.get("page")
    if not isinstance(page, dict):
        raise CollectionLookupError("合集列表格式异常，请稍后重试。")
    total = page.get("total")
    page_size = page.get("page_size")
    if (
        isinstance(total, bool) or not isinstance(total, int) or total < 0
        or isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1
    ):
        raise CollectionLookupError("合集列表格式异常，请稍后重试。")
    _require_page_number(page.get("page_num"), requested)
    return total, page_size


def _require_page_number(value: Any, requested: int) -> None:
    """Fail unless an included ``page_num`` names the requested page."""
    if value is None:
        return
    number = value
    if isinstance(number, str):
        text = number.strip()
        number = int(text) if _ID.fullmatch(text) else None
    if isinstance(number, bool) or not isinstance(number, int) or number != requested:
        raise CollectionLookupError("合集分页信息不一致，请稍后重试。")


def _collection_title(data: dict[str, Any]) -> str:
    meta = data.get("meta")
    name = meta.get("name") if isinstance(meta, dict) else None
    text = name.strip() if isinstance(name, str) else ""
    return text or "未命名合集"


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


def _clean_entry(raw: Any) -> _Candidate | None:
    """Return one submission with a safe canonical address, or ``None``.

    A usable BV id wins; the legacy av id is used only when no BV id is
    present. The aid is kept whenever it is explicit, so a later row for the
    same submission can be recognised. Anything else is skipped instead of
    guessed at.
    """
    if not isinstance(raw, dict):
        return None
    title = raw.get("title")
    title = title.strip() if isinstance(title, str) else ""
    aid = _entry_aid(raw.get("aid"))
    bvid = raw.get("bvid")
    if isinstance(bvid, str) and _BV_ID.fullmatch(bvid):
        return _Candidate(title or "未命名投稿",
                          f"https://www.bilibili.com/video/{bvid}", aid, True)
    if aid is not None:
        return _Candidate(title or "未命名投稿",
                          f"https://www.bilibili.com/video/av{aid}", aid, False)
    return None


def _entry_aid(value: Any) -> int | None:
    """Return a positive numeric aid, or ``None`` when it cannot be used."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and _AV_ID.fullmatch(value.strip()):
        return int(value.strip())
    return None

