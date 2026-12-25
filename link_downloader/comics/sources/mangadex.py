"""MangaDex native adapter (official public REST API, first real source for M06).

Rules respected:
- Official public API endpoints only; no bypass of login, paid, DRM or captcha.
- Identifiable User-Agent; serial requests paced at <= 3 req/s (limiter 0.35s).
- Chapter identity is the MangaDex chapter UUID; group is translated language.
  Never falls back to chapter 1 when a chapter is missing.
- Page URLs are fetched via controlled host HTTP with strict host allowlist,
  response size caps and magic-byte verification; URLs never written to disk.
- Content downloaded for personal offline reading only; MangaDex terms apply.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from typing import Callable

from ..errors import (
    CHAPTER_IDENTITY_MISMATCH, CHAPTER_NOT_FOUND, ComicError, HTTP_FORBIDDEN,
    HTTP_RATE_LIMITED, LOGIN_REQUIRED, NETWORK_FAILED, NO_RESULTS,
    PAGE_INVALID, SEARCH_TIMEOUT, SOURCE_UNAVAILABLE, classify_http_error,
)
from ..image_check import ImageInvalid, inspect_image_bytes
from ..model import ComicBook, ComicChapter, ComicPage
from .base import CancelToken, ComicSource, RateLimiter, SourceCapabilities

MD_BASE = "https://api.mangadex.org"
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
ALLOWED_API_HOSTS = ("api.mangadex.org",)
ALLOWED_IMAGE_SUFFIXES = (".mangadex.org", ".mangadex.network")



def _decimal_sort_key(raw: str | None, fallback_title: str):
    import re as _re
    from decimal import Decimal
    if raw is not None and _re.fullmatch(r"\d+(\.\d+)?", str(raw).strip()):
        return (0, Decimal(str(raw).strip()), "", "")
    return (1, Decimal(0), fallback_title, fallback_title)


def _host_matches(host: str, allowed: tuple[str, ...]) -> bool:
    h = host.lower().rstrip(".")
    for item in allowed:
        rule = item.lower().rstrip(".")
        if rule.startswith("*."):
            if h.endswith(rule[1:]) and h != rule[2:]:
                return True
        elif h == rule:
            return True
    return False


def default_transport(url: str, *, timeout: float = 20.0, binary: bool = False,
                      allowed_hosts: tuple[str, ...] = (), extra_headers: dict[str, str] | None = None) -> tuple[int, bytes, str]:
    """Controlled HTTP GET using existing host SSRF/redirect-safe transport (web_media).

    Cross-origin redirects are rejected unless host is in ``allowed_hosts``
    (checked at every hop). Returns (status, body_bytes, content_type).
    Never logs URL, query or response body on failure.
    """
    import http.client
    import ssl
    from link_downloader import web_media

    current_url = url
    hops = 0
    while hops <= 4:
        hops += 1
        target = web_media._parse_target(current_url, allow_query=True, message="来源请求地址不被允许。")
        if allowed_hosts and not _host_matches(target.host, allowed_hosts):
            raise ComicError("network_failed", "来源请求被限制在已授权域名之外，已拒绝。")
        try:
            conn_target, resp = web_media._follow(
                target,
                accept="image/*" if binary else "application/json,text/plain;q=0.9,*/*;q=0.1",
                allow_query=True,
                page=False,
                target_allowed=lambda t: (not allowed_hosts or _host_matches(t.host, allowed_hosts)),
                message="来源请求重定向超出允许范围。",
                user_agent="LumaComic/1.0 (https://github.com/sonder123i/LumaDownloader)",
            )
        except ComicError:
            raise
        except Exception as exc:
            msg = str(exc)
            if "timed out" in msg.lower() or isinstance(exc, TimeoutError):
                raise ComicError(NETWORK_FAILED, "连接来源超时。", retryable=True) from None
            raise ComicError(NETWORK_FAILED, "无法连接漫画来源，请检查网络。", retryable=True) from None
        try:
            if resp.status in (301, 302, 303, 307, 308):
                # _follow already handled same-origin redirects; cross-origin comes here
                loc = resp.headers.get("location", "")
                current_url = urllib.parse.urljoin(current_url, loc)
                resp.close()
                continue
            status = resp.status
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            limit = 40 * 1024 * 1024 if binary else 8 * 1024 * 1024
            body = web_media.read_body(resp, limit)
            return status, body, ctype
        except web_media.WebMediaError as exc:
            raise ComicError(PAGE_INVALID if binary else NETWORK_FAILED,
                             "读取来源响应失败或超出大小限制。", retryable=not binary) from exc
        finally:
            try:
                resp.close()
            except Exception:
                pass
    raise ComicError("network_failed", "来源重定向次数过多，已停止。", retryable=False)


class MangaDexSource(ComicSource):
    source_id = "mangadex"
    name = "MangaDex（公开 API）"
    version = "1.0.0"
    capabilities = SourceCapabilities(max_in_flight=1, download_allowed=True)

    def __init__(self, transport: Callable[..., tuple[int, bytes, str]] | None = None,
                 language_priority: tuple[str, ...] = ("zh", "zh-hk", "en")) -> None:
        self._transport = transport or default_transport
        self.limiter = RateLimiter(min_interval=0.35, max_in_flight=1)
        self.language_priority = language_priority

    def can_handle(self, url_or_id: str) -> bool:
        text = (url_or_id or "").strip()
        if UUID_RE.fullmatch(text):
            return True
        try:
            u = urllib.parse.urlparse(text)
            return u.scheme in ("https", "http") and u.hostname in ("mangadex.org", "www.mangadex.org") and \
                (u.path.startswith("/title/") or u.path.startswith("/chapter/"))
        except ValueError:
            return False

    @staticmethod
    def _work_id_from(text: str) -> str:
        text = text.strip()
        if UUID_RE.fullmatch(text):
            return text.lower()
        m = re.search(r"/(?:title|chapter)/(" + UUID_RE.pattern + ")", text)
        if m:
            return m.group(1).lower()
        raise ComicError(NO_RESULTS, "无法从链接识别 MangaDex 作品或章节 ID。")

    def _request_json(self, path_and_query: str, *, stage: str = "request",
                      cancel: CancelToken | None = None) -> dict:
        if cancel:
            cancel.check()
        self.limiter.acquire(cancel)
        url = MD_BASE + path_and_query
        try:
            status, body, _ctype = self._transport(url, timeout=25.0, binary=False, allowed_hosts=ALLOWED_API_HOSTS)
        except ComicError as exc:
            if stage == "search" and exc.code == NETWORK_FAILED:
                raise ComicError("search_timeout" if "超时" in exc.message else NETWORK_FAILED, exc.message, retryable=True)
            raise
        if status == 429:
            self.limiter.penalize(5.0)
            raise classify_http_error(429, stage=stage)
        if status == 403:
            raise classify_http_error(403, stage=stage)
        if status == 401:
            raise ComicError(LOGIN_REQUIRED, "该内容需要登录后才能访问。")
        if status != 200:
            raise classify_http_error(status, stage=stage)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ComicError(SOURCE_UNAVAILABLE, "来源返回了无法解析的响应。", retryable=True) from exc
        if payload.get("result") != "ok":
            errs = payload.get("errors") or []
            detail = (errs[0].get("detail") if errs and isinstance(errs[0], dict) else "") or ""
            raise ComicError(SOURCE_UNAVAILABLE, f"来源返回错误：{str(detail)[:80] or '请求未成功'}")
        return payload

    def _request_image(self, url: str, *, cancel: CancelToken | None = None) -> tuple[bytes, str]:
        if cancel:
            cancel.check()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ComicError(PAGE_INVALID, "图片地址不安全，已拒绝下载。")
        host = parsed.hostname.lower()
        if not (host.endswith(".mangadex.org") or host.endswith(".mangadex.network")) or host == "api.mangadex.org":
            raise ComicError(PAGE_INVALID, "图片域名不在来源白名单内。")
        self.limiter.acquire(cancel)
        status, body, ctype = self._transport(
            url, timeout=30.0, binary=True,
            allowed_hosts=("uploads.mangadex.org", "*.mangadex.network"),
        )
        if status == 429:
            self.limiter.penalize(5.0)
            raise classify_http_error(429, stage="image")
        if status == 404:
            raise ComicError("page_stale", "图片地址已过期或失效，正在重新获取章节清单。", retryable=True, http_status=404)
        if status != 200:
            raise classify_http_error(status, stage="image")
        if len(body) == 0:
            raise ComicError("empty", "图片内容为空。", retryable=True)
        try:
            meta = inspect_image_bytes(body, max_pixels=50_000_000, max_bytes=40 * 1024 * 1024, decode_check=True)
        except ImageInvalid as exc:
            raise ComicError("page_invalid", f"图片校验未通过（{exc.reason}），未写入成品。", retryable=exc.reason in ("truncated", "html", "empty")) from None
        return body, meta.ext

    def search(self, query: str, *, limit: int = 20, cancel: CancelToken | None = None) -> list[dict]:
        query = (query or "").strip()
        if not query:
            raise ComicError(NO_RESULTS, "请输入搜索关键词或粘贴作品链接。")
        limit = max(1, min(int(limit), 32))
        qs = urllib.parse.urlencode([
            ("title", query), ("limit", str(limit)),
            ("contentRating[]", "safe"), ("contentRating[]", "suggestive"),
            ("includes[]", "cover_art"),
        ])
        payload = self._request_json(f"/manga?{qs}", stage="search", cancel=cancel)
        results = []
        for item in payload.get("data", []):
            if item.get("type") != "manga":
                continue
            attrs = item.get("attributes") or {}
            title = self._pick_localized(attrs.get("title"), prefer_zh=True)
            rels = item.get("relationships") or []
            cover_file = next((r.get("attributes", {}).get("fileName") for r in rels if r.get("type") == "cover_art"), None)
            results.append({
                "workId": item["id"],
                "title": title or item["id"][:8],
                "author": "",
                "statusText": self._status_zh(attrs.get("status")),
                "description": (self._pick_localized(attrs.get("description"), prefer_zh=True) or "")[:300],
                "coverUrl": f"https://uploads.mangadex.org/covers/{item['id']}/{cover_file}" if cover_file else None,
                "sourceId": self.source_id,
                "availableLanguages": attrs.get("availableTranslatedLanguages") or [],
            })
        if not results:
            raise ComicError(NO_RESULTS, "没有找到相关漫画，可尝试其他关键词或直接粘贴链接。")
        return results

    def get_info(self, work_id: str, *, cancel: CancelToken | None = None) -> ComicBook:
        wid = self._work_id_from(work_id)
        payload = self._request_json(f"/manga/{wid}?includes[]=cover_art&includes[]=author", stage="detail", cancel=cancel)
        data = payload.get("data") or {}
        if data.get("id") != wid or data.get("type") != "manga":
            raise ComicError("chapter_identity_mismatch", "作品详情身份与请求不一致，已停止。")
        attrs = data.get("attributes") or {}
        rels = data.get("relationships") or []
        cover_file = next((r.get("attributes", {}).get("fileName") for r in rels if r.get("type") == "cover_art"), None)
        author = next((r.get("attributes", {}).get("name") for r in rels if r.get("type") == "author" and r.get("attributes")), "") or ""
        orig_lang = (attrs.get("originalLanguage") or "en").lower()
        direction = "rtl" if orig_lang == "ja" else "ltr"
        lang = self._preferred_language(attrs.get("availableTranslatedLanguages") or [])
        return ComicBook(
            work_id=wid,
            title=self._pick_localized(attrs.get("title"), prefer_zh=True) or wid[:8],
            source_id=self.source_id,
            source_version=self.version,
            author=str(author or ""),
            description=(self._pick_localized(attrs.get("description"), prefer_zh=True) or "")[:2000],
            status_text=self._status_zh(attrs.get("status")),
            cover_url=f"https://uploads.mangadex.org/covers/{wid}/{cover_file}" if cover_file else None,
            language=lang.replace("-", "_"),
            direction=direction,
        )

    def _preferred_language(self, available: list) -> str:
        for pref in self.language_priority:
            for a in available:
                if a and (a == pref or a.startswith(pref + "-")):
                    return a
        return available[0] if available else "en"

    def get_catalog(self, work_id: str, *, cancel: CancelToken | None = None) -> ComicBook:
        info = self.get_info(work_id, cancel=cancel)
        wid = info.work_id
        chapters_by_group: dict[str, list[ComicChapter]] = {}
        offset = 0
        limit = 500
        total_in_feed = None
        while offset <= 9500:
            qs = urllib.parse.urlencode([
                ("limit", str(limit)), ("offset", str(offset)),
                ("contentRating[]", "safe"), ("contentRating[]", "suggestive"),
                ("order[chapter]", "asc"),
            ])
            payload = self._request_json(f"/manga/{wid}/feed?{qs}", stage="catalog", cancel=cancel)
            items = payload.get("data") or []
            if total_in_feed is None:
                total_in_feed = int(payload.get("total", len(items)))
            for item in items:
                if item.get("type") != "chapter":
                    continue
                cid = item.get("id", "").lower()
                attrs = item.get("attributes") or {}
                if not UUID_RE.fullmatch(cid):
                    continue
                lang = (attrs.get("translatedLanguage") or "unknown").lower()
                ext_url = attrs.get("externalUrl")
                pages_count = int(attrs.get("pages") or 0)
                ch_num = attrs.get("chapter")
                ch_title = (attrs.get("title") or "").strip()
                group_id = f"lang:{lang}"
                label_num = f"第{ch_num}话" if ch_num is not None else f"番外（{cid[:4]}）"
                title = f"{label_num}{(' · ' + ch_title) if ch_title else ''}"
                raw_num = str(ch_num).strip() if ch_num is not None else None
                group_list = chapters_by_group.setdefault(group_id, [])
                if any(c.chapter_id == cid for c in group_list):
                    continue
                chapter = ComicChapter(
                    chapter_id=cid,
                    group_id=group_id,
                    title=title,
                    order=len(group_list) + 1,
                    pages=[],
                    declared_total=pages_count if pages_count > 0 else None,
                )
                setattr(chapter, "chapter_number", raw_num)
                if ext_url or pages_count <= 0:
                    chapter.issues = [type("I", (), {"reason": "external_or_zero"})()]
                group_list.append(chapter)
            offset += len(items)
            if len(items) < limit or offset >= total_in_feed:
                break
        clean_groups: dict[str, list[ComicChapter]] = {}
        for gid, clist in chapters_by_group.items():
            ordered = sorted(clist, key=lambda c: _decimal_sort_key(getattr(c, "chapter_number", None), c.title))
            for idx, c in enumerate(ordered, start=1):
                c.order = idx
            clean_groups[gid] = ordered

        # Order groups by language priority then name
        lang_keys = sorted(clean_groups.keys(), key=self._group_sort_key)
        info.groups = [{"groupId": g, "title": f"语言 {g.split(':', 1)[1]}"} for g in lang_keys]
        for g in lang_keys:
            info.chapters.extend(clean_groups[g])
        # Flattened order follows group order; chapters inside group are ascending chapter number
        info.chapters = [c for g in lang_keys for c in clean_groups[g]]
        if total_in_feed is not None and len(info.chapters) > 0:
            info.declared_chapter_total = None  # feed total includes external chapters; per-group count is authoritative
        info.catalog_truncated = offset < (total_in_feed or 0)
        return info


    def _group_sort_key(self, group_id: str):
        lang = group_id.split(":", 1)[1]
        for i, pref in enumerate(self.language_priority):
            if lang == pref or lang.startswith(pref + "-"):
                return (0, i, lang)
        return (1, 99, lang)



    def get_pages(self, work_id: str, group_id: str, chapter_id: str, *,
                  cancel: CancelToken | None = None) -> list[dict]:
        cid = (chapter_id or "").strip().lower()
        if not UUID_RE.fullmatch(cid):
            raise ComicError(CHAPTER_NOT_FOUND, "章节 ID 无效。")
        # Verify chapter exists in current feed catalog (prevents pseudo-match / stale ID)
        wid = self._work_id_from(work_id)
        found_in_feed = False
        offset = 0
        while offset <= 9500:
            qs = urllib.parse.urlencode([
                ("limit", "500"), ("offset", str(offset)),
                ("contentRating[]", "safe"), ("contentRating[]", "suggestive"),
                ("order[chapter]", "asc"),
            ])
            payload = self._request_json(f"/manga/{wid}/feed?{qs}", stage="catalog", cancel=cancel)
            items = payload.get("data") or []
            for item in items:
                if item.get("id", "").lower() == cid and item.get("type") == "chapter":
                    attrs = item.get("attributes") or {}
                    if attrs.get("externalUrl") or int(attrs.get("pages") or 0) <= 0:
                        raise ComicError("download_forbidden", "该章节为外部托管或无可用页图，来源不支持直接下载。")
                    found_in_feed = True
                    expected_pages = int(attrs.get("pages") or 0)
                    break
            if found_in_feed or len(items) < 500:
                break
            offset += len(items)
        if not found_in_feed:
            raise ComicError(CHAPTER_NOT_FOUND, "指定章节不在当前作品目录中，可能已下架或换源，请刷新目录后重选。")

        at_home = self._request_json(f"/at-home/server/{cid}", stage="chapter", cancel=cancel)
        ch_block = at_home.get("chapter") or {}
        hash_val = ch_block.get("hash") or ""
        files = ch_block.get("data") or []
        base_url = at_home.get("baseUrl") or ""
        if not hash_val or not files or not base_url.startswith("https://"):
            raise ComicError(PAGE_INVALID, "来源未返回有效页面清单。")
        base_host = (urllib.parse.urlparse(base_url).hostname or "").lower()
        if not (base_host.endswith(".mangadex.org") or base_host.endswith(".mangadex.network")) or base_host == "api.mangadex.org":
            raise ComicError(PAGE_INVALID, "图片服务器地址不在可信域名内。")

        pages = []
        for i, fname in enumerate(files, start=1):
            pages.append({
                "ordinal": i,
                "pageId": f"{cid[:8]}-{i:04d}",
                "url": f"{base_url.rstrip('/')}/data/{hash_val}/{fname}",
                "sourceId": self.source_id,
                "workId": wid,
                "groupId": group_id,
                "chapterId": cid,
                "totalDeclared": expected_pages,
                "manifestCount": len(files),
            })
        return pages

    def fetch_page(self, descriptor: dict, *, cancel: CancelToken | None = None) -> tuple[bytes, str]:
        if descriptor.get("sourceId") != self.source_id:
            raise ComicError(CHAPTER_IDENTITY_MISMATCH, "页面资源不属于当前来源，拒绝跨源取图。")
        return self._request_image(descriptor["url"], cancel=cancel)

    def fetch_cover(self, cover_url: str, *, cancel: CancelToken | None = None) -> bytes | None:
        if not cover_url:
            return None
        try:
            data, _ = self._request_image(cover_url, cancel=cancel)
            return data
        except ComicError:
            return None

    @staticmethod
    def _pick_localized(mapping: dict | None, *, prefer_zh: bool = True) -> str | None:
        if not isinstance(mapping, dict) or not mapping:
            return None
        if prefer_zh:
            for k in ("zh", "zh-hk", "zh-tw", "zh-ro"):
                if mapping.get(k):
                    return str(mapping[k])
        for k in ("en", "ja-ro", "ja"):
            if mapping.get(k):
                return str(mapping[k])
        return str(next(iter(mapping.values())))

    @staticmethod
    def _status_zh(status: str | None) -> str:
        return {"ongoing": "连载中", "completed": "已完结", "hiatus": "暂停连载", "cancelled": "已停更"}.get(status or "", "未知")
