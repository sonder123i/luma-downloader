"""Zero-cloud LAN collaboration protocol, validation, and HMAC signing (v0.5 L01–L04).

Hard security boundaries:
- Strictly RFC 1918 private LAN + loopback only (never public IPs, CGNAT, link-local, or 0.0.0.0/::).
- Never accept cookies, auth tokens, extraction codes, local save paths, or executable filenames.
- All authenticated requests use canonical HMAC-SHA256 with timestamp skew + nonce replay guard.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
from urllib.parse import unquote, urlsplit

PROTOCOL_VERSION = 2
MAX_HANDOFF_LINKS = 20
MAX_URL_LENGTH = 2048
MAX_FILENAME_LENGTH = 180
MAX_CONFIG_BYTES = 128 * 1024
MAX_HANDOFF_BYTES = 64 * 1024
MAX_RESOLVE_BYTES = 16 * 1024
MAX_RESOLVE_FORMATS = 40
ALLOWED_MODES = frozenset({"auto", "video", "audio", "comic", "files"})
RESOLVE_ERROR_CODES = frozenset({
    "invalid_url", "resolve_failed", "unsupported_site", "resolver_unavailable",
})


class ResolveError(Exception):
    """Structured, sanitized resolve failure (only whitelisted error codes cross the wire)."""

    def __init__(self, code: str = "resolve_failed") -> None:
        self.code = code if code in RESOLVE_ERROR_CODES else "resolve_failed"
        super().__init__(self.code)

_SECRET_QUERY_KEYS = frozenset({
    "token", "access_token", "signature", "sign", "x-amz-signature",
    "x-amz-credential", "x-goog-signature", "password", "passwd", "auth",
    "authorization", "session", "sid", "cookie", "key", "apikey", "api_key",
    "secret", "jwt", "extract_code", "extraction_code",
})

_FORBIDDEN_CONFIG_KEYS = frozenset({
    "cookie", "cookies", "token", "access_token", "refresh_token", "password",
    "passwd", "auth", "authorization", "headers", "credentials", "credential",
    "secret", "apikey", "api_key", "savedir", "save_dir", "localpath", "local_path",
    "outputdir", "output_dir", "extract_code", "extraction_code", "share_key",
    "session_key", "sessionkey", "device_key",
})

_WINDOWS_RESERVED = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})

_EXEC_SUFFIXES = frozenset({
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf",
    ".wsh", ".msi", ".msp", ".scr", ".com", ".pif", ".hta", ".reg",
})

_BAD_FS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def is_lan_ip(raw: str) -> bool:
    """Return True iff raw is a literal loopback or RFC 1918 private LAN address."""
    if not isinstance(raw, str):
        return False
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    if not text:
        return False
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_unspecified or ip.is_multicast or ip.is_link_local:
        return False
    if ip.is_loopback:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        # Strictly RFC 1918 only (excludes CGNAT 100.64.0.0/10 and link-local 169.254.0.0/16).
        return (
            ip in ipaddress.IPv4Network("10.0.0.0/8")
            or ip in ipaddress.IPv4Network("172.16.0.0/12")
            or ip in ipaddress.IPv4Network("192.168.0.0/16")
        )
    return False


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_signing_string(method: str, path: str, timestamp: str, nonce: str,
                             body_sha256: str, *, device_id: str = "",
                             meta_digest: str = "") -> str:
    return "\n".join((
        method.strip().upper(),
        path.strip(),
        str(device_id).strip(),
        str(timestamp).strip(),
        str(nonce).strip().lower(),
        str(body_sha256).strip().lower(),
        str(meta_digest).strip().lower(),
    ))


def transfer_meta_digest(offset: str, total_size: str, encoded_filename: str, sha256_str: str) -> str:
    raw = "|".join((
        str(offset).strip(),
        str(total_size).strip(),
        str(encoded_filename).strip(),
        str(sha256_str).strip().lower(),
    )).encode("utf-8")
    return sha256_hex(raw)


def compute_signature(session_key_hex: str, method: str, path: str,
                      timestamp: str, nonce: str, body_sha256: str,
                      *, device_id: str = "", meta_digest: str = "") -> str:
    key = bytes.fromhex(session_key_hex)
    msg = canonical_signing_string(
        method, path, timestamp, nonce, body_sha256,
        device_id=device_id, meta_digest=meta_digest,
    ).encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def verify_signature(session_key_hex: str, method: str, path: str,
                     timestamp: str, nonce: str, body_sha256: str, signature: str,
                     *, device_id: str = "", meta_digest: str = "") -> bool:
    if not isinstance(signature, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", signature.strip()):
        return False
    try:
        expected = compute_signature(
            session_key_hex, method, path, timestamp, nonce, body_sha256,
            device_id=device_id, meta_digest=meta_digest,
        )
    except ValueError:
        return False
    return hmac.compare_digest(expected, signature.strip().lower())


def sanitize_handoff_url(value: str) -> str | None:
    """Validate a public http/https link for LAN handoff; reject private IPs and secrets."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or len(raw) > MAX_URL_LENGTH or any(ch.isspace() for ch in raw) or "\\" in raw:
        return None
    try:
        parts = urlsplit(raw)
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    if not parts.hostname or "@" in parts.netloc or parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".local", ".internal")):
        return None
    try:
        ip = ipaddress.ip_address(host)
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None and not mapped.is_global:
            return None
        if not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            return None
    except ValueError:
        pass
    # Check query keys after percent-decoding to block %74oken obfuscation.
    if parts.query:
        for pair in parts.query.split("&"):
            if not pair:
                continue
            k = pair.split("=", 1)[0]
            try:
                dk = unquote(k).strip().lower()
            except Exception:
                return None
            if dk in _SECRET_QUERY_KEYS:
                return None
    return raw


def validate_handoff_payload(payload: object) -> tuple[bool, dict | str]:
    """Validate a task handoff payload (1–20 public links + whitelisted mode)."""
    if not isinstance(payload, dict):
        return False, "invalid_payload"
    allowed_top = {"links", "mode", "note"}
    if not set(payload.keys()).issubset(allowed_top):
        return False, "unexpected_fields"
    links = payload.get("links")
    if not isinstance(links, list) or not (1 <= len(links) <= MAX_HANDOFF_LINKS):
        return False, "invalid_links_count"
    clean_links = []
    seen = set()
    for item in links:
        clean = sanitize_handoff_url(item)
        if clean is None:
            return False, "rejected_url"
        if clean not in seen:
            seen.add(clean)
            clean_links.append(clean)
    mode = str(payload.get("mode", "auto") or "auto").strip().lower()
    if mode not in ALLOWED_MODES:
        return False, "invalid_mode"
    note = str(payload.get("note", "") or "")[:120]
    note = re.sub(r"[\x00-\x1f]", "", note)
    return True, {"links": clean_links, "mode": mode, "note": note}


def validate_resolve_payload(payload: object) -> tuple[bool, dict | str]:
    """Validate a POST /v1/resolve request body (single public link only)."""
    if not isinstance(payload, dict):
        return False, "invalid_payload"
    if not set(payload.keys()).issubset({"url"}):
        return False, "unexpected_fields"
    clean = sanitize_handoff_url(payload.get("url"))
    if clean is None:
        return False, "invalid_url"
    return True, {"url": clean}


def _clean_metadata_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    return " ".join(text.split())[:limit]


def _sanitize_public_https_url(value: object) -> str:
    clean = sanitize_handoff_url(value)
    if clean is None:
        return ""
    try:
        if urlsplit(clean).scheme.lower() != "https":
            return ""
    except ValueError:
        return ""
    return clean


def sanitize_resolve_result(raw: object) -> dict:
    """Strict whitelist scrub of resolver output before it crosses the LAN boundary.

    Never passes through cookies, tokens, headers, local paths, or unvalidated URLs.
    """
    empty = {
        "title": "", "author": "", "duration_sec": 0,
        "cover_url": "", "site": "", "formats": [],
    }
    if not isinstance(raw, dict):
        return empty
    duration = raw.get("duration_sec")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)):
        duration = 0
    duration_sec = int(duration) if 0 < duration < 10_000_000 else 0
    formats_out: list[dict] = []
    raw_formats = raw.get("formats")
    if isinstance(raw_formats, list):
        for item in raw_formats[:MAX_RESOLVE_FORMATS]:
            if not isinstance(item, dict):
                continue
            fid = _clean_metadata_text(item.get("id"), 40)
            label = _clean_metadata_text(item.get("label"), 120)
            if not fid and not label:
                continue
            size = item.get("size_bytes")
            if isinstance(size, bool) or not isinstance(size, (int, float)):
                size_bytes = -1
            else:
                size_bytes = int(size)
                if size_bytes < -1 or size_bytes > 2**60:
                    size_bytes = -1
            entry = {
                "id": fid or label,
                "label": label or fid,
                "size_bytes": size_bytes,
            }
            fmt_url = _sanitize_public_https_url(item.get("url"))
            if fmt_url:
                entry["url"] = fmt_url
            formats_out.append(entry)
    return {
        "title": _clean_metadata_text(raw.get("title"), 300),
        "author": _clean_metadata_text(raw.get("author"), 120),
        "duration_sec": duration_sec,
        "cover_url": _sanitize_public_https_url(raw.get("cover_url")),
        "site": _clean_metadata_text(raw.get("site"), 60),
        "formats": formats_out,
    }


def _strip_trailing_dots_and_space(name: str) -> str:
    prev = None
    cur = name
    while cur != prev:
        prev = cur
        cur = cur.strip().strip(".")
    return cur


def _apply_name_guards(base: str) -> str:
    base = _strip_trailing_dots_and_space(base)
    if not base:
        return "lan_file.bin"
    # Guard Windows reserved device stems (CON, PRN, AUX, NUL, COM1-9, LPT1-9).
    stem_part = base.split(".", 1)[0].strip().upper()
    if stem_part in _WINDOWS_RESERVED:
        base = "_" + base
    # Defang executable suffixes so received files cannot masquerade as double-click apps.
    lower = base.lower()
    for suf in _EXEC_SUFFIXES:
        if lower.endswith(suf):
            base = base + ".bin"
            break
    return base


def sanitize_filename(raw: str) -> str:
    """Turn an untrusted remote filename into a safe single-segment basename."""
    text = str(raw or "").replace("\\", "/")
    # Always strip any directory prefixes (including traversal like ../../evil.cbz).
    base = text.rsplit("/", 1)[-1]
    base = _BAD_FS_CHARS.sub("_", base)
    base = _apply_name_guards(base)
    if len(base) > MAX_FILENAME_LENGTH:
        dot = base.rfind(".")
        if 0 < dot and len(base) - dot <= 12:
            ext = base[dot:]
            base = _strip_trailing_dots_and_space(base[:MAX_FILENAME_LENGTH - len(ext)]) + ext
        else:
            base = base[:MAX_FILENAME_LENGTH]
        # Re-apply guards after truncation so truncated names cannot expose .exe or CON.
        base = _apply_name_guards(base)
    return base


def scrub_config_bundle(obj: object, *, _depth: int = 0) -> object:
    """Recursively strip credentials, local paths, and headers from shared config bundles."""
    if _depth > 8:
        return None
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in _FORBIDDEN_CONFIG_KEYS:
                continue
            out[str(k)] = scrub_config_bundle(v, _depth=_depth + 1)
        return out
    if isinstance(obj, list):
        return [scrub_config_bundle(x, _depth=_depth + 1) for x in obj[:500]]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj[:2048] if isinstance(obj, str) else obj
    return str(obj)[:256]
