"""Identify a public YouTube playlist and list its videos without expanding them.

Only an explicit public playlist address triggers this module:

    https://www.youtube.com/playlist?list=<id>

``youtube.com``, ``www.youtube.com`` and ``m.youtube.com`` are the only
accepted hosts. The path must be exactly ``/playlist`` (one trailing slash is
allowed and dropped), one non-empty ``list`` value must be present and it must
have the shape the pinned yt-dlp extractor accepts for a public playlist.
Credentials, a non-default port and every look-alike host keep the ordinary
single-video route. Every other query parameter is tracking and is dropped.

``watch?v=<id>&list=<id>`` and ``youtu.be/<id>`` are single videos and are
never expanded here. Mix playlists (``RD…``) and lists that only exist for a
signed-in account (Watch Later, liked videos) are not expanded either, so
their addresses are refused rather than turned into a list.

The worker reads the playlist through yt-dlp's metadata-only flat mode and
passes the resulting info to :func:`read_playlist`, which checks the whole
shape before building a result:

* the info must be a playlist and its entries a list;
* the traversal is bounded by :data:`PROBE_LIMIT`; a traversal that reaches
  the bound, or an advertised count above :data:`MAX_ENTRIES`, is reported as
  oversized instead of being returned as if it were complete;
* an advertised count that does not match the extracted entry count is an
  incomplete result and fails the lookup;
* nested playlists are never followed, entries without a usable video id fail
  the lookup instead of being guessed at, duplicate video ids keep their
  first position, and entries with an explicit private, deleted or
  unavailable signal are skipped.

Every returned entry carries a canonical single-video address built from the
video id, so a later queue or history record cannot carry a tracking suffix or
a list parameter. The module is free of Qt and of yt-dlp; the worker owns the
extraction call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .clip_download import info_duration_ms
from urllib.parse import parse_qs, urlsplit

# Exact public hosts. A trailing dot, a sub-domain such as music.youtube.com or
# a look-alike such as www.youtube.com.evil.test is not a match.
PLAYLIST_HOSTS = frozenset({
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
})
PLAYLIST_PATH = "/playlist"
# Public playlist ids accepted by the pinned extractor. Generated mixes (RD…)
# and account-only lists (WL, LL…, LM) are deliberately excluded: those
# addresses keep the ordinary single-video route instead of expanding here.
_PUBLIC_LIST_ID = re.compile(
    r"(?:PL|EC|UU|FL|UL|TL|PU|OLAK5uy_)[0-9A-Za-z_-]{10,}\Z"
)
_VIDEO_ID = re.compile(r"[0-9A-Za-z_-]{11}\Z")
# yt-dlp reports these for entries that cannot be played. Only an explicit
# signal is accepted; an odd but ordinary title is never treated as private.
_UNAVAILABLE_AVAILABILITY = frozenset({
    "private",
    "needs_auth",
    "premium_only",
    "subscriber_only",
    "unavailable",
})
_UNAVAILABLE_TITLES = frozenset({
    "[private video]",
    "private video",
    "[deleted video]",
    "deleted video",
    "[unavailable video]",
    "unavailable video",
})
_NESTED_TYPES = frozenset({"playlist", "multi_video", "compat_list"})
# One bounded traversal asks for one entry beyond the limit: exactly the probe
# count proves the list is too long, while anything at or below the limit was
# traversed to its natural end.
MAX_ENTRIES = 1000
PROBE_LIMIT = MAX_ENTRIES + 1
_EMPTY = "这个播放列表是空的。"
_NO_VIDEO = "这个播放列表没有可下载的公开视频。"
_INCOMPLETE = "播放列表数据不完整，请稍后重试。"
_UNREADABLE = "无法读取这个播放列表，请检查链接后重试。"
_TOO_LARGE = f"播放列表条目过多（超过 {MAX_ENTRIES} 条），暂不支持一次列出。"


class PlaylistLookupError(RuntimeError):
    """A playlist result that cannot be shown; text is safe to display."""


@dataclass(frozen=True)
class PlaylistRef:
    list_id: str

    @property
    def canonical_url(self) -> str:
        return f"https://www.youtube.com/playlist?list={self.list_id}"


@dataclass(frozen=True)
class Entry:
    index: int
    title: str
    url: str
    duration_ms: int | None = None

    def as_result(self) -> dict[str, Any]:
        row = {"index": self.index, "title": self.title, "url": self.url}
        if self.duration_ms is not None:
            row["duration_ms"] = self.duration_ms
        return row


def playlist_ref(url: str | None) -> PlaylistRef | None:
    """Return the public playlist address, or ``None`` for every other URL.

    ``None`` means the address is not an explicit public playlist page, so the
    caller keeps its ordinary route. A watch page with a ``list`` parameter, a
    ``youtu.be`` short link, a Mix, an account-only list, a channel page and a
    look-alike host all return ``None`` here.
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
    if host.casefold() not in PLAYLIST_HOSTS:
        return None
    default_port = 443 if parts.scheme == "https" else 80
    if port is not None and port != default_port:
        return None
    if _explicit_empty_port(parts.netloc):
        return None
    if parts.path not in (PLAYLIST_PATH, PLAYLIST_PATH + "/"):
        return None
    values = parse_qs(parts.query, keep_blank_values=True).get("list")
    if not values or len(values) != 1:
        return None
    list_id = values[0]
    if not _PUBLIC_LIST_ID.fullmatch(list_id):
        return None
    return PlaylistRef(list_id)


def video_url(video_id: str) -> str:
    """Return the canonical single-video address for an 11-character id."""
    if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
        raise ValueError("Invalid YouTube video id")
    return f"https://www.youtube.com/watch?v={video_id}"


def video_id(url: str | None) -> str | None:
    """Return the id of a canonical single-video address, or ``None``.

    Only an HTTPS
    ``www.youtube.com/watch?v=<id>`` address with exactly one ``v`` value is
    accepted, so a list parameter or a tracking suffix can never leak into a
    queue or history entry.
    """
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not host or host.casefold() not in PLAYLIST_HOSTS:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if port is not None or _explicit_empty_port(parts.netloc):
        return None
    if parts.fragment or parts.path not in ("/watch", "/watch/"):
        return None
    values = parse_qs(parts.query, keep_blank_values=True)
    if set(values) != {"v"} or len(values["v"]) != 1:
        return None
    value = values["v"][0]
    return value if _VIDEO_ID.fullmatch(value) else None


def read_playlist(
    info: Any, *, expected_id: str | None = None, pagination_loop: bool = False
) -> tuple[str, list[Entry]]:
    """Validate flat playlist metadata and return ``(title, entries)``.

    A result is returned only for a complete playlist within
    :data:`MAX_ENTRIES`. Reaching the probe bound, an advertised count above
    the limit, a count that contradicts the extracted rows, a missing entry
    list and every unusable row fail the whole lookup instead of yielding a
    shortened list. Nested playlists are skipped without being followed.
    """
    if not isinstance(info, dict) or info.get("_type") != "playlist":
        raise PlaylistLookupError(_UNREADABLE)
    if pagination_loop:
        raise PlaylistLookupError(_INCOMPLETE)
    actual_id = info.get("id")
    if expected_id is not None and actual_id is not None and actual_id != expected_id:
        raise PlaylistLookupError("站点返回了不同的播放列表，请检查链接后重试。")
    raw = info.get("entries")
    if not isinstance(raw, list):
        raise PlaylistLookupError(_INCOMPLETE)
    total = _advertised_count(info.get("playlist_count"))
    if len(raw) > MAX_ENTRIES or (total is not None and total > MAX_ENTRIES):
        raise PlaylistLookupError(_TOO_LARGE)
    if total is not None and total != len(raw):
        raise PlaylistLookupError(_INCOMPLETE)
    if not raw:
        raise PlaylistLookupError(_EMPTY)

    entries: list[Entry] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise PlaylistLookupError(_INCOMPLETE)
        if _is_nested(item):
            # A nested list is never followed and never becomes an entry.
            continue
        title = _entry_title(item)
        if _is_unavailable(item, title):
            continue
        vid = _entry_video_id(item)
        if vid is None:
            raise PlaylistLookupError(_INCOMPLETE)
        if vid in seen:
            continue
        seen.add(vid)
        entries.append(Entry(len(entries) + 1, title or "未命名视频", video_url(vid),
                             info_duration_ms(item)))
    if not entries:
        raise PlaylistLookupError(_NO_VIDEO)
    return _playlist_title(info), entries


def lookup_error(error: Any) -> str:
    """Turn a yt-dlp extraction error into a readable, URL-free message."""
    message = str(error).lower()
    status = re.search(r"http error (\d{3})", message)
    if status is not None:
        return f"读取播放列表失败，站点返回 HTTP {status.group(1)}。"
    if any(hint in message for hint in (
        "private", "sign in", "login", "members-only", "confirm you",
    )):
        return "这个播放列表需要登录或没有公开访问权限。"
    if any(hint in message for hint in ("does not exist", "not found", "404")):
        return "没有找到这个播放列表，请检查链接。"
    if any(hint in message for hint in (
        "incomplete", "unable to recognize", "no entries",
    )):
        return _INCOMPLETE
    if any(hint in message for hint in (
        "timed out", "timeout", "connection", "network", "ssl",
    )):
        return "读取播放列表失败，请检查网络后重试。"
    if any(hint in message for hint in ("unavailable", "removed")):
        return "这个播放列表当前不可访问，请稍后重试。"
    return _UNREADABLE


def _advertised_count(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PlaylistLookupError(_INCOMPLETE)
    return value


def _entry_video_id(item: dict[str, Any]) -> str | None:
    """Return an explicitly named video id, falling back to the entry URL."""
    value = item.get("id")
    if isinstance(value, str) and _VIDEO_ID.fullmatch(value):
        return value
    for key in ("url", "webpage_url"):
        candidate = video_id(item.get(key))
        if candidate is not None:
            return candidate
    return None


def _entry_title(item: dict[str, Any]) -> str:
    value = item.get("title")
    return value.strip() if isinstance(value, str) else ""


def _is_nested(item: dict[str, Any]) -> bool:
    """True for a nested playlist entry, identified by type or playlist URL."""
    if item.get("_type") in _NESTED_TYPES:
        return True
    for key in ("url", "webpage_url"):
        value = item.get(key)
        if not isinstance(value, str):
            continue
        try:
            parts = urlsplit(value.strip())
        except ValueError:
            continue
        if (
            parts.hostname is not None
            and parts.hostname.casefold() in PLAYLIST_HOSTS
            and parts.path in (PLAYLIST_PATH, PLAYLIST_PATH + "/")
        ):
            return True
    return False


def _is_unavailable(item: dict[str, Any], title: str) -> bool:
    availability = item.get("availability")
    if isinstance(availability, str) and availability.casefold() in _UNAVAILABLE_AVAILABILITY:
        return True
    return title.casefold() in _UNAVAILABLE_TITLES


def _playlist_title(info: dict[str, Any]) -> str:
    value = info.get("title")
    text = value.strip() if isinstance(value, str) else ""
    return text or "未命名播放列表"


def _explicit_empty_port(netloc: str) -> bool:
    """True for a malformed explicit empty port such as ``youtube.com:``."""
    return netloc.rsplit("@", 1)[-1].endswith(":")
