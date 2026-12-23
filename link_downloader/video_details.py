"""Bounded, plain-text details for the single-video result views.

Only a whitelist of already parsed info fields leaves this module: a short
description, an exact play count, an explicit live/replay state and explicit
episode numbers. URLs, signatures, tokens, cookies, raw HTML and any other
extractor key never cross the boundary, so a metadata frame is safe to keep
in memory and display. Nothing here performs IO or requests anything.
"""
from __future__ import annotations

import html
import re

MAX_DESCRIPTION = 280
MAX_VIEW_COUNT = 10**12
MAX_EPISODE = 9999

_TAG = re.compile(r"<[a-zA-Z/!][^>]*>")
_SCRIPT = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>")
_SCHEME = re.compile(r"(?i)\b(?:https?|ftp|file|javascript|data|vbscript)\s*:\s*[^\s<>\"']+")
_WWW = re.compile(r"(?i)\bwww\.[^\s<>\"']+")
_HOST = re.compile(
    r"(?i)\b(?:[a-z0-9-]+\.)+(?:com|cn|net|org|io|tv|me|co|cc|info|edu|gov)"
    r"(?:/[^\s<>\"']*)?")
_EMAIL = re.compile(r"(?i)\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SECRET = re.compile(
    r"(?i)[?&](?:token|sign|signature|sig|expires?|key|auth|ticket|session|"
    r"cookie|access_token)=[^\s&#]*")
_ASSIGNMENT = re.compile(
    r"(?i)(?:cookie|token|sign|signature|authorization|secret|password|"
    r"签名|令牌|密钥)\s*[:：=]\s*\S+")
_PRIVATE_LINE = re.compile(
    r"(?i)(?:(?:cookie|authorization|access_token|refresh_token|api_key|sessionid)"
    r"[ \t]*[:：=]|\bbearer[ \t]+)[^\r\n]*")
_LIVE_VALUES = ("live", "replay")


def plain_text(value, limit: int = MAX_DESCRIPTION) -> str:
    """Strip markup, addresses and control characters, then cap the length.

    Escaped markup is decoded first so ``&lt;b&gt;`` cannot survive as text,
    then all tags, URLs, e-mail addresses and signed query fragments are
    removed. Whitespace is collapsed because the widgets render plain text.
    """
    if not isinstance(value, str) or not value:
        return ""
    text = html.unescape(value[:8192])
    text = "".join(ch for ch in text if ch.isprintable() or ch in " \t\r\n")
    text = _PRIVATE_LINE.sub(" ", text)
    text = _SCRIPT.sub(" ", text)
    text = _TAG.sub(" ", text)
    text = _PRIVATE_LINE.sub(" ", text)
    text = _EMAIL.sub(" ", text)
    text = _SCHEME.sub(" ", text)
    text = _WWW.sub(" ", text)
    text = _HOST.sub(" ", text)
    text = _SECRET.sub(" ", text)
    text = _ASSIGNMENT.sub(" ", text)
    text = "".join(ch for ch in text if ch.isprintable() or ch in " \t\r\n")
    text = " ".join(text.split())
    if not any(ch.isalnum() for ch in text):
        return ""
    if len(text) > limit:
        text = text[: max(1, limit - 1)].rstrip() + "…"
    return text


def clean_description(value) -> str:
    return plain_text(value, MAX_DESCRIPTION)


def _bounded_episode(value) -> int:
    return value if type(value) is int and 1 <= value <= MAX_EPISODE else 0


def _live(info: dict) -> str:
    status = info.get("live_status")
    if info.get("is_live") is True or status == "is_live":
        return "live"
    if status in ("was_live", "post_live") or info.get("was_live") is True:
        return "replay"
    return ""


def _episode_number(info: dict) -> int:
    for key in ("episode_number", "part_number"):
        number = _bounded_episode(info.get(key))
        if number:
            return number
    return 0


def _episode_count(info: dict) -> int:
    # Explicit totals only. ``playlist_index`` and ``n_entries`` describe an
    # unrelated listing and must never be shown as this video's episode count.
    for key in ("episode_count", "part_count"):
        number = _bounded_episode(info.get(key))
        if number:
            return number
    return 0


def sanitize(source) -> dict:
    """Validate a details mapping before it is framed, displayed or replaced."""
    if not isinstance(source, dict):
        return {}
    result = {}
    description = clean_description(source.get("description"))
    if description:
        result["description"] = description
    views = source.get("view_count")
    if type(views) is int and 0 <= views <= MAX_VIEW_COUNT:
        result["view_count"] = views
    live = source.get("live")
    if live in _LIVE_VALUES:
        result["live"] = live
    index = _bounded_episode(source.get("episode_number"))
    total = _bounded_episode(source.get("episode_count"))
    if index and total and index > total:
        # An index past its own total is inconsistent; keep the reliable part.
        total = 0
    if index:
        result["episode_number"] = index
    if total:
        result["episode_count"] = total
    return result


def build(info) -> dict:
    """Create sanitised details from the existing parsed info dict."""
    if not isinstance(info, dict):
        return {}
    return sanitize(dict(
        description=info.get("description"),
        view_count=info.get("view_count"),
        live=_live(info),
        episode_number=_episode_number(info),
        episode_count=_episode_count(info),
    ))


def has_details(details) -> bool:
    """True only when at least one displayable detail survived sanitising."""
    return bool(sanitize(details))
