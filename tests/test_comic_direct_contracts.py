"""Clean-room offline contract tests for DIRECT-SOURCES.md section 5 (v0.4 H02).

Covers all eight documented negative cases without importing, executing, or
copying any unlicensed upstream plugin code or touching real comic sites:
- C02-B: exact chapter ID lookup (no order/first-item fallback)
- C04-C: capped pagination / short page / unverified echo ID
- C04-Z: HD gap refusal (no mixed-quality patching)
- C01-Z: group-preserving ascending chapter order
- C07-B: catalog reorder identity verification
- M05-C: magic-byte image type, cancel-empty rejection, approved host allowlist
- M05-Z: API header vs image header token isolation (sentinel never leaks)
- M05-X: multi-source isolated failures without auto-switching source
"""

from __future__ import annotations

import struct
import unittest
import zlib

from link_downloader.comics.errors import (
    CATALOG_INCOMPLETE,
    CHAPTER_IDENTITY_MISMATCH,
    CHAPTER_NOT_FOUND,
    PAGE_INVALID,
    PAGE_LIST_INCOMPLETE,
    ComicError,
)
from link_downloader.comics.sources.base import ComicSource, SourceRegistry
from link_downloader.comics.sources.safety import (
    build_image_headers,
    check_catalog_completeness,
    enforce_allowed_host,
    find_exact_chapter,
    order_groups_and_chapters,
    select_page_variant,
    sniff_image_extension,
    verify_catalog_reorder_identity,
    verify_returned_chapter_id,
)


def _tiny_png(width: int = 1, height: int = 1) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class DirectSourcesContractTests(unittest.TestCase):
    def test_c02_b_exact_chapter_id_never_falls_back_to_order_or_first(self):
        catalog = [
            {"group_id": "main", "chapter_id": "A", "ordinal": 2, "title": "Ch A"},
            {"group_id": "main", "chapter_id": "2", "ordinal": 3, "title": "Ch 2"},
        ]
        # Must select chapter_id == "2", NEVER "A" whose ordinal happens to be 2.
        hit = find_exact_chapter(catalog, group_id="main", chapter_id="2")
        self.assertEqual(hit["title"], "Ch 2")

        # Missing chapter must raise CHAPTER_NOT_FOUND, never fall back to first entry.
        with self.assertRaises(ComicError) as ctx:
            find_exact_chapter(catalog, group_id="main", chapter_id="999")
        self.assertEqual(ctx.exception.code, CHAPTER_NOT_FOUND)

        # Duplicate identity must raise CHAPTER_IDENTITY_MISMATCH.
        dup = catalog + [{"group_id": "main", "chapter_id": "2", "ordinal": 4, "title": "Dup"}]
        with self.assertRaises(ComicError) as ctx2:
            find_exact_chapter(dup, group_id="main", chapter_id="2")
        self.assertEqual(ctx2.exception.code, CHAPTER_IDENTITY_MISMATCH)

        # Returned wrong ID must fail even when catalog member exists.
        with self.assertRaises(ComicError) as ctx3:
            verify_returned_chapter_id("2", "A", catalog_member=True)
        self.assertEqual(ctx3.exception.code, CHAPTER_IDENTITY_MISMATCH)

    def test_c04_c_catalog_completeness_and_unverified_echo(self):
        # 8 pages * 500 = 4000 valid, declared_total = 4001 -> incomplete.
        chapters = [{"group_id": "default", "chapter_id": f"id-{i}"} for i in range(4000)]
        res = check_catalog_completeness(chapters, declared_total=4001, pages_fetched=8, max_pages=8)
        self.assertFalse(res.complete)
        self.assertEqual(res.code, CATALOG_INCOMPLETE)

        # Short page with remaining items -> incomplete.
        res_short = check_catalog_completeness(chapters[:10], declared_total=10, short_page_with_remaining=True)
        self.assertFalse(res_short.complete)

        # Missing chapter ID dropped by adapter -> incomplete.
        res_missing_id = check_catalog_completeness([{"group_id": "g", "chapter_id": ""}])
        self.assertFalse(res_missing_id.complete)

        # Echoed chapter ID that is NOT a catalog member -> rejected.
        with self.assertRaises(ComicError) as ctx:
            verify_returned_chapter_id("ghost-id", "ghost-id", catalog_member=False)
        self.assertEqual(ctx.exception.code, CHAPTER_NOT_FOUND)

    def test_c04_z_hd_gap_never_mixes_normal_quality(self):
        # Raw HD array contains empty slot while normal array is complete -> MUST reject.
        with self.assertRaises(ComicError) as ctx:
            select_page_variant(
                hd_urls=["https://img.example.com/hd1.jpg", "", "https://img.example.com/hd3.jpg"],
                normal_urls=["https://img.example.com/n1.jpg", "https://img.example.com/n2.jpg", "https://img.example.com/n3.jpg"],
                prefer_hd=True,
            )
        self.assertEqual(ctx.exception.code, PAGE_LIST_INCOMPLETE)

        # Pre-filtered 2-item list can only claim manifest_only coverage.
        ok = select_page_variant(hd_urls=["https://img.example.com/hd1.jpg", "https://img.example.com/hd3.jpg"], normal_urls=[])
        self.assertEqual(ok["coverage"], "manifest_only")
        self.assertEqual(ok["quality"], "hd")

    def test_c01_z_group_preserving_ascending_order(self):
        ordered = order_groups_and_chapters([
            ("正篇", [{"chapter_id": "m3"}, {"chapter_id": "m2"}, {"chapter_id": "m1"}]),
            ("番外", [{"chapter_id": "e2"}, {"chapter_id": "e1"}]),
        ])
        self.assertEqual([c["chapter_id"] for c in ordered], ["m1", "m2", "m3", "e1", "e2"])
        self.assertEqual([c["group_id"] for c in ordered], ["正篇", "正篇", "正篇", "番外", "番外"])

    def test_c07_b_reordered_catalog_rejects_old_pages_when_id_changed(self):
        old_ch = {"group_id": "main", "chapter_id": "id-old", "ordinal": 1, "page_count": 12}
        reordered = [
            {"group_id": "main", "chapter_id": "id-new", "ordinal": 1, "page_count": 12},
            {"group_id": "main", "chapter_id": "id-other", "ordinal": 2, "page_count": 12},
        ]
        self.assertFalse(verify_catalog_reorder_identity(old_ch, reordered)["reusable"])

        same_id_moved = [{"group_id": "main", "chapter_id": "id-old", "ordinal": 5, "page_count": 12}]
        self.assertTrue(verify_catalog_reorder_identity(old_ch, same_id_moved)["reusable"])

    def test_m05_c_magic_bytes_empty_cancel_and_host_allowlist(self):
        png_bytes = _tiny_png()
        # File claims .jpg, bytes are PNG -> extension MUST be png.
        self.assertEqual(sniff_image_extension(png_bytes, declared_ext="jpg"), "png")
        # Empty response from cancelled request -> MUST raise cancelled, never succeed.
        with self.assertRaises(ComicError) as ctx:
            sniff_image_extension(b"", declared_ext="jpg")
        self.assertEqual(ctx.exception.code, "cancelled")
        # Invalid HTML payload -> rejected.
        with self.assertRaises(ComicError) as ctx2:
            sniff_image_extension(b"<html>error</html>", declared_ext="jpg")
        self.assertEqual(ctx2.exception.code, PAGE_INVALID)

        # Allowlist & SSRF enforcement (including empty userinfo, CGNAT, wildcard dots, ports, backslash, empty allowlist).
        self.assertTrue(enforce_allowed_host("https://cdn.mangadex.network/a.png", ("*.mangadex.network",)))
        for bad in (
            "http://cdn.mangadex.network/a.png",
            "https://evil.example.com/a.png",
            "https://127.0.0.1/a.png",
            "https://u:p@cdn.mangadex.network/a.png",
            "https://@cdn.mangadex.network/a.png",
            "https://169.254.169.254/meta",
            "https://100.64.0.1/a.png",
            "https://0.0.0.0/a.png",
            "https://[::]/a.png",
            "https://.mangadex.network/a.png",
            "https://a..mangadex.network/a.png",
            "https://cdn.mangadex.network:8443/a.png",
            "https://cdn.mangadex.network\\evil.com/a.png",
        ):
            with self.assertRaises(ComicError, msg=bad):
                enforce_allowed_host(bad, ("*.mangadex.network",))
        with self.assertRaises(ComicError):
            enforce_allowed_host("https://cdn.mangadex.network/a.png", ())

    def test_m05_z_image_headers_strip_all_sentinels_and_tokens(self):
        sentinel = "SENTINEL_SECRET_TOKEN_XYZ"
        api_headers = {
            "Authorization": f"Bearer {sentinel}",
            "Cookie": f"sid={sentinel}",
            "X-Auth-Token": sentinel,
            "X-Device-Id": sentinel,
            "Accept-Language": "zh-CN",
            "User-Agent": "LumaTest/1.0",
        }
        img_headers = build_image_headers(
            api_headers=api_headers,
            referer=f"https://example.com/work/1?token={sentinel}#frag",
        )
        serialized = str(img_headers)
        self.assertNotIn(sentinel, serialized)
        self.assertEqual(img_headers["Referer"], "https://example.com/work/1")
        self.assertEqual(img_headers["Accept-Language"], "zh-CN")
        self.assertEqual(img_headers["User-Agent"], "LumaTest/1.0")

    def test_m05_x_multi_source_failure_never_auto_switches(self):
        class _S(ComicSource):
            def __init__(self, sid: str, mode: str) -> None:
                self.source_id = sid
                self.name = sid
                self.mode = mode

            def can_handle(self, url_or_id: str) -> bool:
                return False

            def search(self, query: str, *, limit: int = 20, cancel=None) -> list[dict]:
                if self.mode == "ok":
                    return [{"workId": "w1", "title": "书1"}]
                if self.mode == "403":
                    raise ComicError("http_403", "403", http_status=403)
                raise ComicError("search_timeout", "timeout", retryable=True)

            def get_catalog(self, work_id: str, *, cancel=None):
                raise ComicError("catalog_unavailable", "目录不可用", retryable=True)

        reg = SourceRegistry()
        reg.register(_S("s_ok", "ok"))
        reg.register(_S("s_403", "403"))
        reg.register(_S("s_to", "timeout"))
        res = reg.search_all("书")
        self.assertEqual([i["sourceId"] for i in res["items"]], ["s_ok"])
        by_id = {r["sourceId"]: r for r in res["sources"]}
        self.assertEqual(by_id["s_403"]["errorCode"], "http_403")
        self.assertEqual(by_id["s_to"]["errorCode"], "search_timeout")
        # Even if user's chosen source fails catalog fetch, registry never hands back another source.
        with self.assertRaises(ComicError) as ctx:
            reg.get("s_ok").get_catalog("w1")
        self.assertEqual(ctx.exception.code, "catalog_unavailable")


if __name__ == "__main__":
    unittest.main()
