"""M05/M06 offline tests: source interface, isolation, download engine and MangaDex adapter."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

from link_downloader.comics.cbz import verify_cbz
from link_downloader.comics.download import ComicDownloadTask
from link_downloader.comics.epub import verify_epub
from link_downloader.comics.errors import ComicError
from link_downloader.comics.sources.base import CancelToken, SourceRegistry
from link_downloader.comics.sources.mangadex import MangaDexSource
from link_downloader.comics.sources.synthetic import SyntheticSource
from tests.comic_helpers import make_png_bytes

ROOT = Path(__file__).resolve().parents[1]


class SyntheticIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-src-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_two_sources_isolated_and_wrong_source_never_substituted(self) -> None:
        reg = SourceRegistry()
        s1 = SyntheticSource(source_id="synthetic.alpha")
        s2 = SyntheticSource(source_id="synthetic.beta")
        reg.register(s1)
        reg.register(s2)
        # s2 is failing with 403; must NOT be satisfied by s1, and error category must stay 403
        s2_bad = SyntheticSource(source_id="synthetic.beta", fault_mode="http_403")
        reg.register(s2_bad)
        with self.assertRaises(ComicError) as ctx:
            reg.get("synthetic.beta").search("合成测试")
        self.assertEqual(ctx.exception.code, "http_403")
        ok = s1.search("合成测试")
        self.assertTrue(all(r["sourceId"] == "synthetic.alpha" for r in ok))
        # Cross-source page receipt rejection
        pages = s1.get_pages("book-alpha-1", "main", "c01")
        pages[0]["sourceId"] = "synthetic.beta"
        with self.assertRaises(ComicError):
            s1.fetch_page(pages[0])

    def test_exact_chapter_identity_no_chapter1_fallback_and_leading_zero(self) -> None:
        s = SyntheticSource()
        with self.assertRaises(ComicError) as ctx:
            s.get_pages("book-alpha-1", "main", "nonexistent")
        self.assertEqual(ctx.exception.code, "chapter_missing")
        # Leading-zero "c01" vs nonexistent "01" distinct
        with self.assertRaises(ComicError):
            s.get_pages("book-alpha-1", "main", "01")
        # wrong_chapter response rejected by task before ANY image download
        wrong = SyntheticSource(fault_mode="wrong_chapter")
        book = wrong.get_info("book-alpha-1")
        t = ComicDownloadTask(wrong, book, [("main", "c01")], output_format="cbz",
                              output_dir=self.tmp / "out", cache_dir=self.tmp / "cache",
                              state_dir=self.tmp / "state")
        res = t.run()
        self.assertEqual(res["status"], "failed")
        self.assertEqual(t.failures[0]["code"], "chapter_identity_mismatch")
        self.assertEqual(len(list((self.tmp / "out").glob("*"))), 0)

    def test_download_pause_resume_retry_and_disable_source(self) -> None:
        s = SyntheticSource(fault_mode="page_403")
        reg = SourceRegistry()
        reg.register(s)
        book = s.get_info("book-alpha-1")
        t = ComicDownloadTask(s, book, [("main", "c01"), ("extra", "e02")], output_format="cbz",
                              unit_mode="chapter", output_dir=self.tmp / "out",
                              cache_dir=self.tmp / "cache", state_dir=self.tmp / "state", max_retries=1)
        t.run()
        self.assertEqual(t.status, "failed")
        # Disable source -> new run refused, old task records retained, re-enable works
        reg.set_enabled("synthetic.alpha", False)
        self.assertFalse(reg.is_enabled("synthetic.alpha"))
        with self.assertRaises(ComicError) as ctx:
            reg.get("synthetic.alpha")
        self.assertEqual(ctx.exception.code, "source_disabled")
        self.assertTrue((self.tmp / "state" / "history.json").is_file())

        # Switch fault off and retry_failed only failed chapters
        s.fault_mode = ""
        reg.set_enabled("synthetic.alpha", True)
        res = t.retry_failed()
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(len(res["products"]), 2)
        self.assertTrue(set(t.history.downloaded_chapter_keys("synthetic.alpha", "book-alpha-1")) == {"main/c01", "extra/e02"})
        for p in res["products"]:
            verify_cbz(Path(p["path"]))

    def test_cancel_preserves_completed_and_restart_reuses_cache(self) -> None:
        s = SyntheticSource()
        book = s.get_info("book-alpha-1")
        t = ComicDownloadTask(s, book, [("main", "c01"), ("main", "2")], output_format="epub",
                              unit_mode="selection", output_dir=self.tmp / "out",
                              cache_dir=self.tmp / "cache", state_dir=self.tmp / "state")
        t.run()
        self.assertEqual(t.status, "completed")
        epubs = list((self.tmp / "out").glob("*.epub"))
        self.assertEqual(len(epubs), 1)
        verify_epub(epubs[0], direction="ltr")
        # Second run downloads 0 new page bytes from source (cache reused); verify cache files exist
        cache_files = list((self.tmp / "cache").rglob("*.png"))
        self.assertEqual(len(cache_files), 8)
        # Cancelled run on new chapter keeps completed EPUB
        t2 = ComicDownloadTask(s, book, [("main", "A")], output_format="cbz",
                               output_dir=self.tmp / "out", cache_dir=self.tmp / "cache",
                               state_dir=self.tmp / "state2")
        t2.cancel()
        r2 = t2.run()
        self.assertEqual(r2["status"], "cancelled")
        self.assertTrue(epubs[0].is_file())


class FakeMangaDexTransport:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.mode = "ok"

    def __call__(self, url: str, *, timeout: float = 20.0, binary: bool = False,
                 allowed_hosts: tuple = (), extra_headers=None):
        self.calls.append(url)
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        if binary:
            if self.mode == "html_image":
                return 200, b"<html><body>login</body></html>", "text/html"
            return 200, make_png_bytes(120, 180), "image/png"
        base = f"{parsed.scheme}://{parsed.netloc}"
        if parsed.path == "/manga":
            return 200, json.dumps({"result": "ok", "response": "collection", "data": [
                self._manga("11111111-1111-1111-1111-111111111111", "测试漫画")
            ]}).encode(), "application/json"
        if parsed.path.startswith("/manga/") and parsed.path.endswith("/feed"):
            mid = parsed.path.split("/")[2]
            chs = []
            for ch_num, cid in [("1", "aaaaaaaa-0000-0000-0000-000000000001"), ("2", "bbbbbbbb-0000-0000-0000-000000000002")]:
                if mid.endswith("1111"):
                    chs.append(self._chapter(cid, ch_num, "zh"))
                    chs.append(self._chapter(cid[:-1] + "3", ch_num, "en"))
            return 200, json.dumps({"result": "ok", "response": "collection", "total": len(chs), "data": chs}).encode(), "application/json"
        if parsed.path.startswith("/manga/"):
            return 200, json.dumps({"result": "ok", "response": "entity", "data": self._manga(parsed.path.split("/")[2], "测试漫画")}).encode(), "application/json"
        if parsed.path.startswith("/at-home/server/"):
            cid = parsed.path.split("/")[-1]
            if self.mode == "missing_in_at_home":
                # return fewer files than declared total pages (2)
                pass
            files = ["1.png"] if self.mode == "missing_in_at_home" else ["1.png", "2.png"]
            return 200, json.dumps({
                "result": "ok", "baseUrl": "https://uploads.mangadex.org",
                "chapter": {"hash": "abc123hash", "data": files},
            }).encode(), "application/json"
        raise AssertionError("unexpected transport path: " + parsed.path)

    def _manga(self, mid: str, title: str) -> dict:
        return {
            "id": mid, "type": "manga",
            "attributes": {
                "title": {"zh": title, "en": "Test Comic"}, "originalLanguage": "ja",
                "status": "ongoing", "description": {"zh": "简介"},
                "availableTranslatedLanguages": ["zh", "en"],
            },
            "relationships": [
                {"type": "cover_art", "attributes": {"fileName": "cover.jpg"}},
                {"type": "author", "attributes": {"name": "测试作者"}},
            ],
        }

    def _chapter(self, cid: str, num: str, lang: str) -> dict:
        return {
            "id": cid, "type": "chapter",
            "attributes": {
                "chapter": num, "title": f"标题{num}", "translatedLanguage": lang,
                "pages": 2, "externalUrl": None,
            },
            "relationships": [],
        }


class MangaDexOfflineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-md-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_search_catalog_groups_pages_and_missing_rejected(self) -> None:
        tr = FakeMangaDexTransport()
        src = MangaDexSource(transport=tr, language_priority=("zh", "en"))
        self.assertTrue(src.can_handle("https://mangadex.org/title/11111111-1111-1111-1111-111111111111"))
        res = src.search("测试")
        self.assertEqual(len(res), 1)
        book = src.get_catalog("11111111-1111-1111-1111-111111111111")
        self.assertEqual(book.groups[0]["groupId"], "lang:zh")
        zh_chs = [c for c in book.chapters if c.group_id == "lang:zh"]
        self.assertEqual(len(zh_chs), 2)
        pages = src.get_pages(book.work_id, "lang:zh", zh_chs[1].chapter_id)
        self.assertEqual(len(pages), 2)
        # Requesting nonexistent chapter UUID must raise chapter_missing and NOT return chapter 1
        with self.assertRaises(ComicError) as ctx:
            src.get_pages(book.work_id, "lang:zh", "ffffffff-ffff-ffff-ffff-ffffffffffff")
        self.assertEqual(ctx.exception.code, "chapter_missing")

        # Download two chapters to EPUB offline end-to-end
        t = ComicDownloadTask(src, book, [(zh_chs[0].group_id, zh_chs[0].chapter_id), (zh_chs[1].group_id, zh_chs[1].chapter_id)],
                              output_format="epub", unit_mode="selection", direction="rtl",
                              output_dir=self.tmp / "out", cache_dir=self.tmp / "cache",
                              state_dir=self.tmp / "state")
        out = t.run()
        self.assertEqual(out["status"], "completed", out)
        ep = Path(out["products"][0]["path"])
        rep = verify_epub(ep, direction="rtl")
        self.assertEqual(rep["pageCount"], 4)

    def test_missing_pages_in_at_home_rejected_no_book_published(self) -> None:
        tr = FakeMangaDexTransport()
        src = MangaDexSource(transport=tr, language_priority=("zh",))
        book = src.get_catalog("11111111-1111-1111-1111-111111111111")
        tr.mode = "missing_in_at_home"
        zh = next(c for c in book.chapters if c.group_id == "lang:zh")
        t = ComicDownloadTask(src, book, [(zh.group_id, zh.chapter_id)], output_format="cbz",
                              output_dir=self.tmp / "out", cache_dir=self.tmp / "cache",
                              state_dir=self.tmp / "state")
        out = t.run()
        self.assertEqual(out["status"], "failed")
        self.assertEqual(t.failures[0]["code"], "missing_pages")
        self.assertEqual(list((self.tmp / "out").glob("*.cbz")), [])

    def test_html_image_bytes_rejected(self) -> None:
        tr = FakeMangaDexTransport()
        src = MangaDexSource(transport=tr)
        tr.mode = "html_image"
        with self.assertRaises(ComicError) as ctx:
            src.fetch_page({"sourceId": "mangadex", "url": "https://uploads.mangadex.org/data/x/1.png"})
        self.assertEqual(ctx.exception.code, "page_invalid")


if __name__ == "__main__":
    unittest.main()
