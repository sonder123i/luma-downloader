"""Deterministic resource identity and privacy scrubbing (S01/S02/W).

Layered identity:
  work_id     = hash(source_id, account_scope, work_key)
  resource_id = hash(source_id, account_scope, work_key, item_key, content_type)
  variant_key = quality/audio/format/edition descriptor inside a resource

Title and filename are NEVER used as automatic identity keys. Signed query
parameters, fragments, cookies and extract codes are never persisted in identity
records.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from .. import library as legacy_library

RESOURCE_SCHEMA = 1
ACCOUNT_ANON = ""
CONTENT_TYPES = ("video", "audio", "image", "gallery", "comic", "pan", "file")

_ID_HASH_PREFIX = "luma-smartlib-v1"

# Query keys that carry credentials, extract codes, expiring signatures or CDN
# tracking and must never be persisted or treated as business identity.
_VOLATILE_QUERY_KEYS = frozenset({
    "token", "access_token", "auth_token", "refresh_token", "sign", "signature",
    "sig", "expires", "expire", "exp", "timestamp", "ts", "nonce", "session",
    "sessionid", "ssid", "authorization", "cookie", "pwd", "passcode", "password",
    "password1", "skey", "sec", "secret", "key", "api_key", "apikey", "auth",
    "spm_id_from", "vd_source", "from", "msclkid", "fbclid", "utm_source",
    "utm_medium", "utm_campaign", "utm_term", "utm_content", "_ga", "feature",
    "rand", "cachebust", "cachebuster", "t",
})
_VOLATILE_PREFIXES = ("x-amz-", "x-oss-", "aws-", "oss-", "q-sign-", "ci-sign-")

_SENSITIVE_TEXT = re.compile(
    r"(?i)(?:cookie|authorization|bearer\s+|access_token|sessionid|password|pwd|"
    r"passcode|提取码|访问码|口令|密码)\s*[:：=]\s*\S+|https?://[^\s/?#]+[^\s]*\?[^\s]*"
    r"(?:token|sign|signature|expires|auth|pwd|key)=[^\s&]+"
)
_SAFE_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
_EXT_SAFE = re.compile(r"^\.[a-z0-9]{1,10}$")

QUALITY_HEIGHTS = {
    "4320": 4320, "4k": 2160, "2160": 2160, "1440": 1440, "2k": 1440,
    "1080": 1080, "720": 720, "480": 480, "360": 360, "240": 240, "144": 144,
}
_CODEC_RANK = {"av1": 40, "av01": 40, "hev": 35, "h265": 35, "hevc": 35, "hvc1": 35,
               "h264": 30, "avc1": 30, "vp9": 20, "vp08": 20, "": 0}


def _hash(parts) -> str:
    raw = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(_ID_HASH_PREFIX.encode() + b"\0" + raw).hexdigest()


def clean_id(value, max_len: int = 160) -> str:
    """Opaque IDs must be short printable strings without control chars."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or len(value) > max_len or any(ord(ch) < 32 for ch in value):
        return ""
    return value


def normalize_account_scope(account_scope: str | None) -> str:
    """Normalize an opaque caller-supplied account scope (never a cookie)."""
    account_scope = (account_scope or "").strip()
    if not account_scope:
        return ACCOUNT_ANON
    # Never store raw cookies or tokens as scope labels; hash opaque account ids.
    if _SENSITIVE_TEXT.search(account_scope) or len(account_scope) > 64:
        return "acct:" + _hash(["scope", account_scope])[:24]
    return account_scope[:64]


def _is_volatile_key(key: str) -> bool:
    lk = key.lower()
    return lk in _VOLATILE_QUERY_KEYS or any(lk.startswith(p) for p in _VOLATILE_PREFIXES)


def canonical_url_locator(url: str, *, keep_fragment: bool = False) -> str:
    """Return a sanitized canonical locator with no credentials or temp tokens."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower() or "https"
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError("url missing host")
    port = parts.port
    if port and port not in (443 if scheme == "https" else 80,):
        host = f"{host}:{port}"
    # Never persist URL userinfo (user:password@).
    path = parts.path or "/"
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
              if not _is_volatile_key(k) and not re.fullmatch(r"(?i).*(?:password|secret|token).*", k)]
    params.sort()
    query = urlencode(params, doseq=True)
    fragment = ""
    if keep_fragment and parts.fragment and len(parts.fragment) <= 64 and not _SENSITIVE_TEXT.search(parts.fragment):
        fragment = parts.fragment
    return urlunsplit((scheme, host, path, query, fragment))


def safe_display_url(url: str) -> str:
    """Display URL reduced to scheme+host+path (no query/fragment secrets)."""
    try:
        parts = urlsplit(url.strip())
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            return ""
        host = parts.hostname.lower()
        path = quote(unquote(parts.path or "")[:300], safe="/%:@-._~!$&'()*+,;=")
        return f"{parts.scheme.lower()}://{host}{path}"[:400]
    except (ValueError, TypeError):
        return ""


def redact_text(text: str) -> str:
    """Strip credentials/tokens/signed URLs from arbitrary text for logs/exports."""
    if not isinstance(text, str):
        return ""
    text = _SENSITIVE_TEXT.sub("[已脱敏]", text)
    return _SAFE_URL_RE.sub(lambda m: safe_display_url(m.group(0)) or "[链接]", text)[:1000]


def scrub_mapping(data, depth: int = 0):
    """Recursively keep JSON-safe data and drop secret-bearing keys/values."""
    if depth > 6:
        return None
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            ks = str(k)
            lk = ks.lower()
            if _is_volatile_key(ks) or any(w in lk for w in ("cookie", "password", "secret", "credential", "header", "passcode")):
                continue
            out[ks[:64]] = scrub_mapping(v, depth + 1)
        return out
    if isinstance(data, (list, tuple)):
        return [scrub_mapping(v, depth + 1) for v in list(data)[:200]]
    if isinstance(data, str):
        if "://" in data and (data.startswith("http://") or data.startswith("https://")):
            return safe_display_url(data)
        return redact_text(data)[:512]
    if isinstance(data, bool) or data is None or isinstance(data, (int, float)):
        return data
    return str(data)[:120]


def make_item_key(*, part: int | None = None, episode_no: str = "", item_id: str = "",
                  chapter_id: str = "", group_id: str = "") -> str:
    if chapter_id:
        gid = group_id or "main"
        return f"ch:{gid}/{chapter_id}"[:200]
    if item_id:
        return f"item:{item_id}"[:200]
    if part and int(part) > 0:
        return f"p:{int(part)}"
    if episode_no:
        return f"ep:{str(episode_no).strip()}"[:200]
    return "main"


def _parse_height(value) -> int:
    if type(value) is int and 0 < value < 10000:
        return value
    s = str(value or "").strip().lower()
    if s.endswith("p"):
        s = s[:-1]
    if s in QUALITY_HEIGHTS:
        return QUALITY_HEIGHTS[s]
    m = re.fullmatch(r"(\d{3,4})(?:p)?", s)
    return int(m.group(1)) if m and 0 < int(m.group(1)) < 10000 else 0


def quality_rank(quality=None, codec: str = "", format_name: str = "", *, bitrate: int = 0) -> int:
    """Comparable quality rank used by upgrade suggestions (never auto-overwrites)."""
    h = _parse_height(quality)
    ck = (codec or "").lower().strip()
    cscore = next((v for k, v in _CODEC_RANK.items() if k and ck.startswith(k)), 0)
    base = h * 1000 + cscore
    if not h and format_name:
        base = {"cbz": 30000, "epub": 25000, "png": 80000, "jpg": 60000, "jpeg": 60000,
                "webp": 55000, "flac": 90000, "wav": 88000, "m4a": 70000, "mp3": 60000}.get(format_name.lower().lstrip("."), 10000)
    return base + min(99, max(0, int(bitrate or 0) // 100000))


def make_variant_key(*, quality=None, codec: str = "", format_name: str = "",
                     audio_mode: str = "", language: str = "", edition: str = "") -> str:
    h = _parse_height(quality)
    fmt = (format_name or "").lower().lstrip(".")
    if edition or language or audio_mode:
        parts = ["v", h, (codec or "").lower(), fmt, audio_mode, language or "", edition or "original"]
        return json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    if h:
        return f"q{h}:{(codec or '').lower()}:{fmt or 'mp4'}"
    return f"fmt:{fmt or 'bin'}:{audio_mode or 'default'}"


def resource_identity(*, source_id: str, work_key: str, item_key: str = "main",
                      content_type: str = "file", title: str = "", work_title: str = "",
                      author: str = "", collection_id: str = "", collection_title: str = "",
                      chapter_title: str = "", chapter_no: str = "", episode_no: int | None = None,
                      ordinal: int | None = None, language: str = "", cover_ref: str = "",
                      account_scope: str = "", source_url: str = "", extra: dict | None = None) -> dict:
    """Build the canonical logical resource identity envelope."""
    source_id = clean_id(source_id) or "unknown"
    content_type = content_type if content_type in CONTENT_TYPES else "file"
    account_scope = normalize_account_scope(account_scope)
    work_key = clean_id(work_key, 512) or ("url:" + _hash([canonical_url_locator(source_url)])[:32] if source_url else "")
    if not work_key:
        work_key = "unkeyed:" + _hash([source_id, title, item_key])[:24]
    item_key = clean_id(item_key, 200) or "main"
    work_id = _hash(["work", source_id, account_scope, work_key])
    resource_id = _hash(["res", source_id, account_scope, work_key, item_key, content_type])
    clean_extra = scrub_mapping(extra or {})
    # Work/author/collection are display fields; identity stays independent of renames.
    return {
        "schema": RESOURCE_SCHEMA,
        "resourceId": resource_id,
        "workId": work_id,
        "sourceId": source_id,
        "workKey": work_key[:512],
        "itemKey": item_key,
        "accountScope": account_scope,
        "contentType": content_type,
        "title": redact_text(title or chapter_title or work_title)[:512],
        "workTitle": redact_text(work_title or title)[:512],
        "chapterTitle": redact_text(chapter_title)[:512],
        "chapterNo": str(chapter_no or "")[:64],
        "episodeNo": int(episode_no) if type(episode_no) is int else None,
        "ordinal": int(ordinal) if type(ordinal) is int else None,
        "author": redact_text(author)[:256],
        "collectionId": clean_id(collection_id, 256) or "",
        "collectionTitle": redact_text(collection_title)[:512],
        "language": clean_id(language, 32) or "",
        "coverRef": safe_display_url(cover_ref) if cover_ref.startswith("http") else (cover_ref[:512] if cover_ref else ""),
        "sourceUrl": safe_display_url(source_url) if source_url else "",
        "extra": clean_extra,
    }


def _site_from_host(host: str) -> str:
    known = {
        "www.bilibili.com": "bilibili", "bilibili.com": "bilibili",
        "www.douyin.com": "douyin", "douyin.com": "douyin",
        "www.youtube.com": "youtube", "youtube.com": "youtube",
        "youtu.be": "youtube", "www.mangadex.org": "mangadex",
        "www.123pan.com": "pan123", "123pan.com": "pan123",
    }
    return known.get(host, host)


def identity_from_url(url: str, *, content_type: str | None = None, account_scope: str = "",
                      title: str = "", author: str = "") -> dict | None:
    """Map a public business URL to a stable resource identity, if recognized."""
    if not isinstance(url, str) or not url.strip():
        return None
    raw = url.strip().split("#", 1)[0]
    # Strip explicit #?p= style fragment from legacy episode_bridge when present.
    if "#" in url and "media=" in url or "link-social=" in url:
        base, _, frag = url.partition("#")
        if re.fullmatch(r"(?:media=(?:image|live|video)\.\d{1,4}\.[a-f0-9]{16}|link-social=(?:image|video)\.[a-f0-9]{64})", frag):
            item_id = frag
            ident = legacy_library.public_identity(base) or {}
            host = (urlsplit(base).hostname or "web").lower()
            source_id = ident.get("site") or _site_from_host(host)
            work_key = ident.get("canonicalId") or source_id
            ct = content_type or ("image" if "image" in frag else ("video" if "video" in frag else "file"))
            return resource_identity(source_id=source_id, work_key=work_key,
                                     item_key=make_item_key(item_id=item_id),
                                     content_type=ct, title=title, author=author,
                                     account_scope=account_scope, source_url=base)
    ident = legacy_library.public_identity(raw)
    if ident.get("canonicalId"):
        site = ident.get("site") or "web"
        mt = ident.get("mediaType")
        ct = content_type or ("image" if mt == "image" else "video")
        ident_out = resource_identity(
            source_id=site, work_key=ident["canonicalId"],
            item_key=make_item_key(part=ident.get("part")),
            content_type=ct, title=title, work_title=title, author=author,
            episode_no=ident.get("part"), account_scope=account_scope,
            source_url=ident.get("canonicalUrl") or raw,
        )
        ident_out["canonicalUrl"] = ident.get("canonicalUrl") or raw
        return ident_out
    parts = urlsplit(raw)
    if parts.scheme.lower() in ("http", "https") and parts.hostname:
        host = parts.hostname.lower()
        source_id = _site_from_host(host)
        # MEGA links: key is in the fragment, which must never be persisted.
        if "mega." in host and parts.fragment and "!" in parts.fragment:
            work_key = "mega:" + _hash(["mega", parts.path, parts.fragment.split("!")[-1]])[:32]
            return resource_identity(source_id="mega", work_key=work_key, item_key="main",
                                     content_type=content_type or "pan", title=title, author=author,
                                     account_scope=account_scope, source_url=raw)
        locator = canonical_url_locator(raw)
        ext = PurePosixPath(parts.path).suffix.lower()
        is_pan = "pan" in host or "share" in parts.path.lower()
        ct = content_type or ("pan" if is_pan else "file")
        if not content_type and ext in (".mp4", ".mkv", ".webm", ".mov", ".m4v"):
            ct = "video"
        elif not content_type and ext in (".mp3", ".flac", ".m4a", ".wav", ".opus"):
            ct = "audio"
        elif not content_type and ext in (".jpg", ".jpeg", ".png", ".webp"):
            ct = "image"
        return resource_identity(
            source_id=source_id, work_key="url:" + _hash(["loc", locator])[:40],
            item_key="main", content_type=ct, title=title or PurePosixPath(parts.path).name,
            author=author, account_scope=account_scope, source_url=raw,
        )
    return None


def comic_chapter_identity(source_id: str, work_id: str, group_id: str, chapter_id: str,
                           *, title: str = "", work_title: str = "", author: str = "",
                           language: str = "", order: int = 0, chapter_no: str = "",
                           source_url: str = "") -> dict:
    group_id = group_id or "main"
    return resource_identity(
        source_id=source_id, work_key=str(work_id),
        item_key=make_item_key(chapter_id=str(chapter_id), group_id=group_id),
        content_type="comic", title=title or chapter_id, work_title=work_title or title,
        chapter_title=title or chapter_id, chapter_no=str(chapter_no or order or ""),
        ordinal=order, author=author, language=language or "", account_scope="",
        source_url=source_url, extra={"groupId": group_id, "comicChapterId": str(chapter_id)},
    )


def file_identity(path: str, *, size: int | None = None, sha256: str = "", file_id: str = "",
                  title: str = "") -> dict:
    """Stable local-file fingerprint for imported/adopted files."""
    p = str(path or "")
    norm = p.replace("\\", "/").lower() if p else ""
    if sha256 and re.fullmatch(r"[0-9a-fA-F]{64}", sha256):
        key = "sha256:" + sha256.lower()
    elif file_id:
        key = "fid:" + str(file_id)
    else:
        key = "path:" + norm
    work_key = "file:" + _hash(["file", key])[:40]
    ext = PurePosixPath(norm).suffix.lower()
    return resource_identity(
        source_id="local", work_key=work_key, item_key="main",
        content_type=guess_content_type(ext), title=title or (PurePosixPath(norm).name if p else ""),
        extra={"sha256": sha256.lower() if sha256 else "", "size": size} if sha256 or size is not None else None,
    )


def guess_content_type(ext: str) -> str:
    e = (ext or "").lower()
    if e in (".cbz", ".epub", ".cbr"):
        return "comic"
    if e in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"):
        return "image"
    if e in (".mp3", ".flac", ".m4a", ".wav", ".opus", ".ogg"):
        return "audio"
    if e in (".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv"):
        return "video"
    return "file"
