"""Reusable safety guards for multi-source comic adapters (v0.4 H02).

Clean-room helpers covering the eight failure modes documented in
docs/plans/multi-engine/DIRECT-SOURCES.md section 5:
- C02-B: Exact chapter ID matching (never fall back to ordinal/slug/first item)
- C04-C: Explicit catalog completeness checks (capped pagination / short page)
- C04-Z: Strict page quality isolation (never patch missing HD slots with normal)
- C01-Z: Group-preserving chapter ordering (never re-sort across groups by title)
- C07-B: Reorder identity check (never reuse old pages by matching ordinal/count)
- M05-C: Magic-byte image extension detection & approved host enforcement
- M05-Z: Strict image request header isolation (strip API tokens/cookies/device ids)
- M05-X: Source-scoped failure isolation (never auto-switch sources)
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from ..errors import (
    CATALOG_INCOMPLETE,
    CHAPTER_IDENTITY_MISMATCH,
    CHAPTER_NOT_FOUND,
    PAGE_INVALID,
    PAGE_LIST_INCOMPLETE,
    ComicError,
)
from ..image_check import inspect_image_bytes

# Headers strictly forbidden on outgoing image requests (case-insensitive).
_SENSITIVE_HEADER_KEYS = frozenset({
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-auth-token",
    "x-access-token",
    "x-api-key",
    "api-key",
    "x-device-id",
    "x-session-id",
    "x-csrf-token",
})


def _clean_id(val) -> str:
    if val is None or isinstance(val, bool):
        return ""
    return str(val).strip()


def find_exact_chapter(chapters: list, *, group_id: str, chapter_id: str):
    """Look up a single chapter by exact (group_id, chapter_id).

    Rejects missing/blank/None IDs, ambiguous duplicates, and never falls back to
    ordinal, slug, title, or the first chapter in the catalog (C02-B).
    """
    gid = _clean_id(group_id)
    cid = _clean_id(chapter_id)
    if not cid:
        raise ComicError(CHAPTER_NOT_FOUND, "未指定有效的章节 ID。")
    matches = []
    for ch in chapters:
        ch_gid = _clean_id(ch["group_id"] if isinstance(ch, dict) else getattr(ch, "group_id", ""))
        ch_cid = _clean_id(ch["chapter_id"] if isinstance(ch, dict) else getattr(ch, "chapter_id", ""))
        if ch_gid == gid and ch_cid == cid:
            matches.append(ch)
    if not matches:
        raise ComicError(CHAPTER_NOT_FOUND, "目录中不存在指定章节，已停止下载。")
    if len(matches) > 1:
        raise ComicError(CHAPTER_IDENTITY_MISMATCH, "目录中存在重复的章节身份，无法安全定位。")
    return matches[0]


def verify_returned_chapter_id(requested_chapter_id: str, returned_chapter_id: str, *,
                               catalog_member: bool = True) -> None:
    """Confirm returned chapter identity matches the request and exists in catalog (C02-B, C04-C)."""
    req = _clean_id(requested_chapter_id)
    ret = _clean_id(returned_chapter_id)
    if not req or not ret:
        raise ComicError(CHAPTER_IDENTITY_MISMATCH, "章节 ID 缺失或无效，已停止下载。")
    if not catalog_member:
        raise ComicError(CHAPTER_NOT_FOUND, "指定章节不在当前目录中，禁止凭回显 ID 取图。")
    if ret != req:
        raise ComicError(CHAPTER_IDENTITY_MISMATCH, "返回章节 ID 与用户选择不一致，已停止下载。")


@dataclass(frozen=True)
class CatalogCompleteness:
    complete: bool
    unique_count: int
    declared_total: int | None
    code: str = ""
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "complete": self.complete,
            "uniqueCount": self.unique_count,
            "declaredTotal": self.declared_total,
            "code": self.code,
            "reason": self.reason,
        }


def check_catalog_completeness(chapters: list, *, declared_total: int | None = None,
                               pages_fetched: int = 0, max_pages: int | None = None,
                               short_page_with_remaining: bool = False) -> CatalogCompleteness:
    """Verify whether a paginated chapter catalog is complete (C04-C).

    When incomplete, callers must block 'select all / full book complete' claims
    while still allowing individually verified single-chapter downloads.
    """
    unique_keys: set[tuple[str, str]] = set()
    missing_id_count = 0
    duplicate_count = 0
    for ch in chapters:
        gid = _clean_id(ch["group_id"] if isinstance(ch, dict) else getattr(ch, "group_id", ""))
        cid = _clean_id(ch["chapter_id"] if isinstance(ch, dict) else getattr(ch, "chapter_id", ""))
        if not cid:
            missing_id_count += 1
            continue
        key = (gid, cid)
        if key in unique_keys:
            duplicate_count += 1
            continue
        unique_keys.add(key)
    n = len(unique_keys)
    valid_declared = declared_total if (isinstance(declared_total, int) and not isinstance(declared_total, bool) and declared_total > 0) else None
    if missing_id_count > 0:
        return CatalogCompleteness(False, n, valid_declared, CATALOG_INCOMPLETE,
                                   f"目录含 {missing_id_count} 条缺 ID 记录，已标记为不完整。")
    if duplicate_count > 0:
        return CatalogCompleteness(False, n, valid_declared, CATALOG_INCOMPLETE,
                                   f"目录含 {duplicate_count} 条重复章节身份，已标记为不完整。")
    if valid_declared is not None and valid_declared > n:
        return CatalogCompleteness(False, n, valid_declared, CATALOG_INCOMPLETE,
                                   f"来源声明 {valid_declared} 话，实际有效 {n} 话，目录不完整。")
    if short_page_with_remaining:
        return CatalogCompleteness(False, n, valid_declared, CATALOG_INCOMPLETE,
                                   "分页返回短页但仍有剩余章节，目录不完整。")
    if max_pages is not None and pages_fetched >= max_pages and (valid_declared is None or valid_declared > n):
        return CatalogCompleteness(False, n, valid_declared, CATALOG_INCOMPLETE,
                                   f"达到分页上限（{max_pages} 页），目录可能不完整。")
    return CatalogCompleteness(True, n, valid_declared)


def select_page_variant(hd_urls: list[str] | None, normal_urls: list[str] | None, *,
                        prefer_hd: bool = True) -> dict:
    """Select one coherent page quality list without ever mixing qualities (C04-Z).

    Raises PAGE_LIST_INCOMPLETE if the chosen variant contains empty/blank slots.
    Reports ``coverage='manifest_only'`` because upstream post-filtered arrays
    cannot independently prove no pages were dropped before reaching the client.
    """
    if isinstance(hd_urls, (str, bytes)) or isinstance(normal_urls, (str, bytes)):
        raise ComicError(PAGE_LIST_INCOMPLETE, "页面清单格式无效。")
    hd = list(hd_urls) if hd_urls is not None else []
    normal = list(normal_urls) if normal_urls is not None else []

    if prefer_hd and hd:
        chosen, quality = hd, "hd"
    elif normal:
        chosen, quality = normal, "normal"
    elif hd:
        chosen, quality = hd, "hd"
    else:
        raise ComicError(PAGE_LIST_INCOMPLETE, "页面清单为空，无法下载。")

    missing_slots = [idx + 1 for idx, u in enumerate(chosen) if not isinstance(u, str) or not u.strip()]
    if missing_slots:
        raise ComicError(
            PAGE_LIST_INCOMPLETE,
            f"{quality} 页面清单存在空缺（第 {missing_slots[:5]} 页），禁止混合其他画质补页。",
        )
    return {
        "quality": quality,
        "urls": [u.strip() for u in chosen],
        "count": len(chosen),
        "coverage": "manifest_only",
    }


def order_groups_and_chapters(groups: list[tuple[str, list[dict]]]) -> list[dict]:
    """Keep original group order while ordering each group's chapters oldest-first (C01-Z).

    Never sorts across groups by title. Explicit user selection order always wins later.
    """
    out: list[dict] = []
    seen_order = 0
    for group_name, raw_items in groups:
        for ch in reversed(list(raw_items)):
            item = dict(ch)
            item["group_id"] = item.get("group_id") or group_name
            item["display_order"] = seen_order
            seen_order += 1
            out.append(item)
    return out


def verify_catalog_reorder_identity(old_chapter: dict, new_chapters: list[dict]) -> dict:
    """Confirm cached pages still belong to the same stable chapter after catalog reorder (C07-B).

    Matching ordinal and page_count is NOT accepted as proof of identity.
    """
    old_gid = _clean_id(old_chapter.get("group_id", ""))
    old_cid = _clean_id(old_chapter.get("chapter_id", ""))
    if not old_cid:
        return {"reusable": False, "reason": "chapter_id_missing"}
    try:
        match = find_exact_chapter(new_chapters, group_id=old_gid, chapter_id=old_cid)
    except ComicError:
        return {"reusable": False, "reason": "chapter_id_changed_or_missing"}
    old_pages = old_chapter.get("page_count")
    new_pages = match.get("page_count")
    if old_pages is not None and new_pages is not None and int(old_pages) != int(new_pages):
        return {"reusable": False, "reason": "page_count_changed"}
    return {"reusable": True, "reason": "exact_id_match"}


def build_image_headers(*, api_headers: dict[str, str] | None = None, referer: str = "") -> dict[str, str]:
    """Construct minimal headers for image fetches, stripping all auth/token/cookie keys (M05-Z)."""
    out = {"Accept": "image/jpeg,image/png,image/webp;q=0.9,*/*;q=0.1"}
    if api_headers:
        for k, v in api_headers.items():
            kl = str(k).strip().lower()
            if kl in _SENSITIVE_HEADER_KEYS:
                continue
            if kl in ("accept-language", "user-agent"):
                val = str(v or "").strip()
                if val and "\r" not in val and "\n" not in val:
                    out[str(k).strip()] = val
    if referer and "\r" not in referer and "\n" not in referer:
        try:
            parts = urlsplit(referer.strip())
            if parts.scheme == "https" and parts.netloc and "@" not in parts.netloc:
                clean_path = (parts.path or "/").split(";", 1)[0]
                out["Referer"] = urlunsplit((parts.scheme, parts.netloc, clean_path, "", ""))
        except ValueError:
            pass
    return out


def sniff_image_extension(data: bytes, *, declared_ext: str = "") -> str:
    """Validate image bytes and choose extension purely from magic bytes (M05-C)."""
    del declared_ext  # Never trust declared extension over validated magic bytes.
    if not data:
        raise ComicError("cancelled", "收到空响应，已停止且不视为成功。")
    try:
        meta = inspect_image_bytes(data)
    except Exception as exc:
        raise ComicError(PAGE_INVALID, "返回字节不是受支持的有效图片。") from exc
    if not meta.ext:
        raise ComicError(PAGE_INVALID, "返回字节未通过图片格式校验。")
    return str(meta.ext).lower().lstrip(".")


def enforce_allowed_host(url: str, allowed_hosts: tuple[str, ...]) -> str:
    """Reject non-HTTPS, credentialed, private/non-global IP, or off-allowlist URLs (M05-C)."""
    if not isinstance(url, str):
        raise ComicError(PAGE_INVALID, "图片地址无效。")
    raw = url.strip()
    if not raw or "\\" in raw or "\r" in raw or "\n" in raw:
        raise ComicError(PAGE_INVALID, "图片地址包含非法字符。")
    if not allowed_hosts:
        raise ComicError(PAGE_INVALID, "来源未声明允许的图片主机白名单。")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise ComicError(PAGE_INVALID, "图片地址或端口格式无效。") from exc
    if parts.scheme != "https" or "@" in parts.netloc or parts.username is not None or parts.password is not None or not parts.hostname:
        raise ComicError(PAGE_INVALID, "拒绝非 HTTPS 或含凭据的图片地址。")
    if port is not None and port != 443:
        raise ComicError(PAGE_INVALID, "拒绝非标准 HTTPS 端口的图片地址。")
    host = parts.hostname.lower().rstrip(".")
    if not host or host.startswith(".") or ".." in host or host == "localhost" or host.endswith((".local", ".internal")):
        raise ComicError(PAGE_INVALID, "拒绝访问内网或非法主机地址。")
    try:
        ip = ipaddress.ip_address(host)
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None and not mapped.is_global:
            raise ComicError(PAGE_INVALID, "拒绝访问非公网 IP 地址。")
        if not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_reserved or ip.is_multicast:
            raise ComicError(PAGE_INVALID, "拒绝访问非公网 IP 地址。")
    except ValueError:
        pass
    allowed = [h.lower().rstrip(".") for h in allowed_hosts if h]
    if not allowed:
        raise ComicError(PAGE_INVALID, "来源未声明有效的图片主机白名单。")
    ok = False
    for rule in allowed:
        if rule.startswith("*."):
            base = rule[2:]
            if base and host.endswith("." + base) and host != base:
                ok = True
                break
        elif host == rule:
            ok = True
            break
    if not ok:
        raise ComicError(PAGE_INVALID, "目标主机不在该来源允许的白名单内。")
    return urlunsplit((parts.scheme, host, parts.path or "/", parts.query, ""))
