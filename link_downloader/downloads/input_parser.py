"""Batch link parsing and conservative deduplication (query strings preserved)."""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from urllib.parse import urlsplit, urlunsplit

from .. import link_input
from .errors import DownloadError

URL_RE = re.compile(r"https?://[^\s<>\"'，。、；）\])]+", re.I)
MAX_BATCH_ITEMS = 500
MAX_LINE_LEN = 8192


@dataclass
class ParsedEntry:
    raw: str
    url: str
    status: str  # valid | duplicate | existing | invalid
    reason: str = ""
    category: str = "file"  # file | specialized | webpage
    selected: bool = True

    def to_dict(self):
        return asdict(self)


def normalize_for_dedup(url: str) -> str:
    """Only normalize scheme/host case, default port and fragment.

    Query parameter order, repeated keys and encoding are kept byte-for-byte so
    distinct signed or parameterized resources are never merged by accident.
    """
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    port = p.port
    default = (p.scheme.lower() == "http" and port == 80) or (p.scheme.lower() == "https" and port == 443)
    netloc = host if port is None or default else f"{host}:{port}"
    path = p.path or "/"
    return urlunsplit((p.scheme.lower(), netloc, path, p.query, ""))


def classify_link(url: str) -> str:
    """Return 'specialized' if existing site/pan routing owns this URL."""
    try:
        candidates, _issues = link_input.extract(url)
        if candidates:
            return "specialized"
    except Exception:
        pass
    return "file"


def validate_http_url(url: str) -> str:
    """Validate syntax and userinfo without resolving DNS (pre-probe check)."""
    from .. import public_network
    try:
        public_network.parse_target(url)
    except Exception as exc:
        raise DownloadError("invalid_url") from exc
    return url


def parse_batch(text: str, *, existing_urls: list[str] | tuple[str, ...] = ()) -> list[ParsedEntry]:
    if not isinstance(text, str):
        raise DownloadError("invalid_url")
    existing = set()
    for u in existing_urls:
        try:
            existing.add(normalize_for_dedup(u))
        except Exception:
            continue
    seen: set[str] = set()
    entries: list[ParsedEntry] = []
    # Split lines so a bare filename or whitespace-only note becomes an issue
    # rather than being silently ignored, while URLs embedded in prose are found.
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for line in raw_lines[: MAX_BATCH_ITEMS * 4]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        matches = URL_RE.findall(stripped)
        if not matches:
            entries.append(ParsedEntry(stripped[:120], "", "invalid", "不是有效的 http/https 链接"))
            continue
        for raw_url in matches[:MAX_BATCH_ITEMS]:
            # Strip common trailing punctuation only.
            url = raw_url.rstrip(".,;!?)]}】》")
            if len(url) > MAX_LINE_LEN:
                entries.append(ParsedEntry(url[:80], "", "invalid", "链接过长"))
                continue
            try:
                validate_http_url(url)
                key = normalize_for_dedup(url)
            except Exception:
                entries.append(ParsedEntry(url[:80], url, "invalid", "仅支持无凭据的 http/https 链接"))
                continue
            if key in seen:
                entries.append(ParsedEntry(url, url, "duplicate", "输入内重复链接", selected=False))
                continue
            seen.add(key)
            if key in existing:
                entries.append(ParsedEntry(url, url, "existing", "已在任务列表中", selected=False))
                continue
            entries.append(ParsedEntry(url, url, "valid", category=classify_link(url)))
            if len(entries) >= MAX_BATCH_ITEMS:
                return entries
    return entries
