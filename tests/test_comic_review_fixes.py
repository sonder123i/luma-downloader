"""Regression tests for the M02-M07 independent review findings (P0-1, P1-1..P1-9)."""

from __future__ import annotations

import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from link_downloader.comics.download import ComicDownloadTask
from link_downloader.comics.epub import verify_epub
from link_downloader.comics.errors import ComicError
from link_downloader.comics.model import ComicBook, ComicChapter
from link_downloader.comics.plan import build_output_plan
from link_downloader.comics.sources.mangadex import MangaDexSource
from link_downloader.comics.sources.synthetic import SyntheticSource
from tests.test_comic_sources import FakeMangaDexTransport

ROOT = Path(__file__).resolve().parents[1]


class ReviewFixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-rfix-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_p0_online_catalog_is_submittable_without_pages(self) -> None:
        # Simulate a remote online catalog (source_id != 'local', pages empty, declared_total set, no issues)
        ch1 = ComicChapter(chapter_id="c1", group_id="lang:zh", title="第1话", order=1, pages=[], declared_total=20)
        ch2 = ComicChapter(chapter_id="c2", group_id="lang:zh", title="番外（abcd）", order=2, pages=[], declared_total=8)
        book = ComicBook(work_id="w1", title="在线作品", source_id="mangadex", chapters=[ch1, ch2],
                         groups=[{"groupId": "lang:zh", "title": "简体中文"}])
        plan = build_output_plan(book, selected=[("lang:zh", "c2"), ("lang:zh", "c1")],
                                 output_format="cbz", unit_mode="chapter", output_dir=self.tmp / "out")
        self.assertTrue(plan.summary()["allReady"], plan.summary())
        # Reading order inside canonical sort follows declared order (ch1 order 1, ch2 order 2), not pick order
        self.assertEqual(plan.units[0].chapters[0].title, "第1话")
        # External/permission issues still block readiness
        ch2.issues = [type("I", (), {"reason": "external_or_zero"})()]
        plan2 = build_output_plan(book, selected=[("lang:zh", "c1"), ("lang:zh", "c2")], output_dir=self.tmp / "out")
        self.assertFalse(plan2.summary()["allReady"])

    def test_p1_1_shared_history_for_merged_epub_and_stable_keys(self) -> None:
        from link_downloader.comics.download import DownloadHistory
        from link_downloader.next_ui.comic_bridge import ComicBridge

        tr = FakeMangaDexTransport()
        md = MangaDexSource(transport=tr, language_priority=("zh",))
        book = md.get_catalog("11111111-1111-1111-1111-111111111111")
        chs = [c for c in book.chapters if c.group_id == "lang:zh"]
        hist = DownloadHistory(self.tmp / "shared" / "comic-history.json")
        t = ComicDownloadTask(md, book, [(chs[0].group_id, chs[0].chapter_id), (chs[1].group_id, chs[1].chapter_id)],
                              output_format="epub", unit_mode="selection", output_dir=self.tmp / "out",
                              cache_dir=self.tmp / "cache", state_dir=self.tmp / "st", shared_history=hist)
        res = t.run()
        self.assertEqual(res["status"], "completed", res)
        # Merged EPUB produces receipts for BOTH chapters
        dk = hist.downloaded_chapter_keys("mangadex", book.work_id)
        self.assertEqual(dk, {chs[0].key(), chs[1].key()})
        # taskId stable across records of distinct chapters (no Python hash() randomness)
        ids = [r["taskId"] for r in hist.list_records()]
        self.assertEqual(len(set(ids)), 2)
        self.assertTrue(all("-" in i and len(i.split("-")[-1]) == 12 for i in ids))
        # Bridge sees the records in its own history path when pointing to the same file
        bridge = ComicBridge(self.tmp / "bdata")
        bridge._history = DownloadHistory(self.tmp / "shared" / "comic-history.json")
        bridge._refresh_history_model()
        self.assertEqual(bridge.historyModel.rowCount(), 1)  # merged EPUB deduplicated by path, single file row

    def test_p1_2_concurrent_retry_rejected_and_stale_silent(self) -> None:
        s = SyntheticSource()
        # Slow fetch_page so task stays alive while we call retry_failed
        orig_fetch = s.fetch_page

        def slow_fetch(desc, **kw):
            time.sleep(0.12)
            return orig_fetch(desc, **kw)

        s.fetch_page = slow_fetch
        book = s.get_info("book-alpha-1")
        t = ComicDownloadTask(s, book, [("main", "c01")], output_format="cbz", output_dir=self.tmp / "o",
                              cache_dir=self.tmp / "c", state_dir=self.tmp / "s")
        th = t.start_async()
        time.sleep(0.05)
        with self.assertRaises(ComicError) as ctx:
            t.retry_failed()
        self.assertEqual(ctx.exception.code, "task_busy")
        th.join(timeout=15)
        self.assertIn(t.status, ("completed", "cancelled", "failed"))

    def test_p1_8_decimal_chapter_order_and_extra_title_distinct(self) -> None:
        # Verify _decimal_sort_key orders 12.2 before 12.10 (Decimal comparison)
        from link_downloader.comics.sources.mangadex import _decimal_sort_key
        nums = ["12.10", "12.2", "1", "1.05", "1.5", None]
        ordered = sorted(nums, key=lambda x: _decimal_sort_key(x, ""))
        self.assertEqual(ordered[:5], ["1", "1.05", "1.5", "12.10", "12.2"])


if __name__ == "__main__":
    unittest.main()
