"""Shared redaction helpers for logs, startup errors and diagnostics."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_URL_RE = re.compile(r"(?:https?://|magnet:\?|thunder://)[^\s<>\"']+", re.I)
# Match prefixed secret keys too (auth_token, csrf_token, tv_refresh_token,
# client_secret, session_id, x_api_key, etc.) — a leading \b misses "_token".
_SECRET_RE = re.compile(
    r"(?i)([A-Za-z0-9_]*?(?:token|password|passwd|pwd|secret|cookie|sessdata|"
    r"bili_jct|authorization|api_?key|access_?key|sig|session_?id))"
    r"\s*([=:])\s*[^\s&;,\"']+"
)


def redact_url_preview(url: str) -> str:
    """Keep scheme/host/path for diagnostics while stripping query and fragment."""
    if not isinstance(url, str) or not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "[REDACTED_URL]"
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return "[REDACTED_URL]"
    suffix = ""
    if parts.query:
        suffix += "?[REDACTED]"
    if parts.fragment:
        suffix += "#[REDACTED]"
    return f"{parts.scheme.lower()}://{parts.hostname}{parts.path}{suffix}"


def redact(text: str) -> str:
    """Replace URLs and secret key/value pairs while keeping error context readable."""
    if not isinstance(text, str) or not text:
        return "" if text is None else str(text)
    cleaned = _URL_RE.sub("[REDACTED_URL]", text)
    return _SECRET_RE.sub(r"\1\2***", cleaned)
