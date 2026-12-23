"""Identity guards for re-parsing a media source after an expired link.

The helpers here are pure logic: they never touch the network, never log a
source URL or signed query and only compare whitelisted metadata fields.  A
re-parse must describe the same work (and, for Douyin share links, the same
selected stream) before an old ``.part`` prefix or output name may be reused.
"""

from __future__ import annotations

import threading

__all__ = [
    "IDENTITY_KEYS",
    "ReparseMismatchError",
    "RetireToken",
    "merge_reparse_info",
    "verify_reparse_identity",
]

MISMATCH_MESSAGE = "链接已指向其他作品，已停止续传，请重新解析。"
STREAM_MESSAGE = "所选画质或编码已变化，已停止续传，请重新解析。"

# Filename-relevant fields that stay pinned to the original parse so a
# re-parse cannot move an in-flight download to a different output name.
IDENTITY_KEYS = (
    "id",
    "title",
    "uploader",
    "uploader_id",
    "channel",
    "channel_id",
    "creator",
    "author",
    "artist",
    "series",
    "playlist_title",
    "playlist_index",
    "episode_number",
    "display_id",
)

# Stream metadata compared for strict Douyin re-parses.  Only fields present
# with a value in the old record are checked, so older records remain usable.
_STREAM_FIELDS = ("width", "height", "vcodec", "acodec", "filesize")


class ReparseMismatchError(ValueError):
    """The refreshed source no longer matches the download being resumed."""


def _format_map(info):
    formats = info.get("formats") if isinstance(info, dict) else None
    result = {}
    if not isinstance(formats, (list, tuple)):
        return result
    for fmt in formats:
        if not isinstance(fmt, dict) or fmt.get("format_id") is None:
            continue
        result.setdefault(str(fmt["format_id"]), fmt)
    return result


def _old_format(info, fid):
    found = _format_map(info).get(fid)
    if found is not None:
        return found
    if info.get("format_id") is not None and str(info.get("format_id")) == fid:
        return info
    return None


def _same_id(expected, actual):
    return actual is not None and str(actual) == str(expected)


def verify_reparse_identity(old_info, new_info, *, stream_ids=(), strict_douyin=False):
    """Raise :class:`ReparseMismatchError` when a re-parse changed the work.

    ``expected`` is ``vd_source_id`` when an earlier re-parse already updated
    the canonical id, otherwise the original ``id``.  A missing old id is
    tolerated for legacy records; a present old id must match exactly.
    """
    old = old_info if isinstance(old_info, dict) else {}
    new = new_info if isinstance(new_info, dict) else {}

    expected = old.get("vd_source_id") or old.get("id")
    if expected and not _same_id(expected, new.get("id")):
        raise ReparseMismatchError(MISMATCH_MESSAGE)

    if not (strict_douyin or old.get("extractor_key") == "DouyinShare"):
        return

    wanted = [str(fid) for fid in (stream_ids or ()) if fid is not None and fid != ""]
    if not wanted:
        return

    new_formats = _format_map(new)
    for fid in wanted:
        new_fmt = new_formats.get(fid)
        if new_fmt is None:
            raise ReparseMismatchError(STREAM_MESSAGE)
        old_fmt = _old_format(old, fid)
        if old_fmt is None:
            continue
        for field in _STREAM_FIELDS:
            value = old_fmt.get(field)
            if value is not None and new_fmt.get(field) != value:
                raise ReparseMismatchError(STREAM_MESSAGE)


def merge_reparse_info(old_info, new_info, identity_keys=IDENTITY_KEYS):
    """Keep the original filename identity while recording the new source id.

    Returns a fresh dict.  Neither input is mutated.  The new ``id`` is stored
    in ``vd_source_id`` so the next verification compares against the id the
    site just returned.
    """
    old = old_info if isinstance(old_info, dict) else {}
    new = new_info if isinstance(new_info, dict) else {}
    merged = dict(new)
    for key in identity_keys or ():
        if old.get(key) is not None:
            merged[key] = old[key]
    new_id = new.get("id")
    if new_id is not None and new_id != "":
        merged["vd_source_id"] = new_id
    else:
        fallback = old.get("vd_source_id") or old.get("id")
        if fallback is not None and fallback != "":
            merged["vd_source_id"] = fallback
    return merged


class RetireToken:
    """Thread-safe retirement flag for late asynchronous re-parse results.

    Pausing or replacing a task retires the current generation.  A stale
    worker can still finish, but ``is_retired()`` is already true for the
    event it captured.  ``renew()`` starts a fresh generation for an immediate
    continue without ever clearing the event the old worker is observing.
    """

    def __init__(self, retired=False):
        self._lock = threading.Lock()
        self._event = threading.Event()
        if retired:
            self._event.set()

    def retire(self) -> None:
        with self._lock:
            self._event.set()

    def is_retired(self) -> bool:
        with self._lock:
            return self._event.is_set()

    @property
    def retired(self) -> bool:
        return self.is_retired()

    def wait(self, timeout=None) -> bool:
        with self._lock:
            event = self._event
        return event.wait(timeout)

    def snapshot(self) -> threading.Event:
        """Capture the current generation's event for a worker to observe."""
        with self._lock:
            return self._event

    def renew(self) -> bool:
        """Start a new generation; return whether the previous one was retired."""
        with self._lock:
            was_retired = self._event.is_set()
            self._event = threading.Event()
            return was_retired

    def accept(self, value):
        """Return ``value`` only while this generation is still current."""
        return None if self.is_retired() else value
