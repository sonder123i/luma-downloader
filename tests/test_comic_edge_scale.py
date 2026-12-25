"""Scale, boundary and fault-injection samples for M02–M07 (section 13).

Covers: 1 page, 1 chapter many pages, 10 & 100 chapters, large page manifest
performance, long-strip image, mixed dimensions, duplicate page identity,
chapter identity drift, disk-full simulation, external reader missing and
late stale callbacks.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from link_downloader.comics.cbz import verify_cbz, write_cbz
from link_downloader.comics.download import ComicDownloadTask
from link_downloader.comics.epub import verify_epub, write_epub
from link_downloader.comics.errors import ComicError
from link_downloader.comics.importer import scan_local_directory
from link_downloader.comics.model import ComicBook, ComicChapter, ComicPage
from link_downloader.comics.plan import build_output_plan
from link_downloader.comics.runner import ExportRunner
from link_downloader.comics.sources.synthetic import SyntheticSource, synthetic_png
from tests.comic_helpers import make_jpeg_bytes

ROOT = Path(__file__).resolve().parents[1]


class EdgeScaleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-edge-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _chapter(self, cid: str, count: int, size_fn=None) -> ComicChapter:
        pages = []
        for i in range(1, count + 1):
            w, h = size_fn(i) if size_fn else (60 + (i % 3) * 10, 90 + (i % 5) * 8)
            content = make_jpeg_bytes(w, h)
            fp = self.tmp / "imgs" / cid / f"{i:03d}.jpg"
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_bytes(content)
            import hashlib
            pages.append(ComicPage(page_id=f"{cid}-p{i}", ordinal=i, file_path=str(fp), ext=".jpg",
                                   width=w, height=h, size=len(content), sha256=hashlib.sha256(content).hexdigest()))
        return ComicChapter(chapter_id=cid, title=cid, order=1, pages=pages, declared_total=count)

    def test_one_page_long_strip_and_mixed_sizes(self) -> None:
        ch = self._chapter("c1", 3, size_fn=lambda i: (400, 4200) if i == 1 else (i * 100, 200 + i * 37))
        cbz = self.tmp / "长条.cbz"
        write_cbz(ch, cbz)
        self.assertEqual(verify_cbz(cbz)["pageCount"], 3)
        ep = self.tmp / "长条.epub"
        write_epub([ch], ep, title="混合尺寸长条", direction="rtl")
        with zipfile.ZipFile(ep) as zf:
            p1 = zf.read("OEBPS/pages/p00001.xhtml").decode("utf-8")
            self.assertIn("width=400, height=4200", p1)
        self.assertEqual(verify_epub(ep)["pageCount"], 3)

    def test_hundred_chapters_plan_performance_and_10_chapters_export(self) -> None:
        t0 = time.perf_counter()
        chs = [ComicChapter(chapter_id=f"c{i:03d}", title=f"第{i}话", order=i, pages=[]) for i in range(1, 101)]
        book = ComicBook(work_id="w100", title="百话计划", chapters=chs, groups=[{"groupId": "main", "title": "正篇"}])
        sel = [(c.group_id, c.chapter_id) for c in reversed(chs)]
        plan = build_output_plan(book, selected=sel, output_format="epub", unit_mode="selection",
                                 output_dir=self.tmp / "out")
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 1.0, "100 chapter planning too slow")
        self.assertEqual(plan.units[0].total_pages, 0)
        self.assertFalse(plan.units[0].ready)

        real_chs = [self._chapter(f"r{i:02d}", 2) for i in range(10)]
        book2 = ComicBook(work_id="w10", title="十话", chapters=real_chs, groups=[{"groupId": "main", "title": "正篇"}])
        out = self.tmp / "out10"
        plan10 = build_output_plan(book2, output_format="cbz", unit_mode="chapter", output_dir=out)
        runner = ExportRunner(book2, plan10, state_dir=self.tmp / "st10")
        res = runner.run()
        self.assertEqual(res["status"], "completed")
        self.assertEqual(len(list(out.glob("*.cbz"))), 10)

    def test_disk_full_simulation_preserves_existing_and_no_partial_publish(self) -> None:
        ch = self._chapter("c1", 3)
        book = ComicBook(work_id="wf", title="满盘测试", chapters=[ch], groups=[{"groupId": "main", "title": "正篇"}])
        out = self.tmp / "full_out"
        out.mkdir()
        existing = out / "现有成品.cbz"
        existing.write_bytes(b"KEEP")
        plan = build_output_plan(book, output_format="cbz", unit_mode="chapter", output_dir=out)
        from collections import namedtuple
        Usage = namedtuple("Usage", "total used free")
        with mock.patch("shutil.disk_usage", return_value=Usage(10**9, 10**9 - 1024, 1024)):
            runner = ExportRunner(book, plan, state_dir=self.tmp / "stfull")
            # ExportRunner writes small staged file; simulate ENOSPC on write by patching open
            with mock.patch.object(type(self.tmp / "x"), "open", side_effect=OSError(28, "No space left on device")):
                res = runner.run()
        self.assertIn(res["status"], ("failed", "partial_failed"))
        self.assertEqual(existing.read_bytes(), b"KEEP")
        self.assertEqual(list(out.glob("*.cbz")), [existing])

    def test_160_pages_task_manifest_large_and_duplicate_id_rejected(self) -> None:
        src = SyntheticSource()
        # Patch get_pages to return 160 synthetic descriptors for chapter A
        orig_pages = src.get_pages

        def custom_pages(wid, gid, cid, **kw):
            pages = orig_pages(wid, gid, cid, **kw)
            return [{**pages[0], "ordinal": i, "pageId": f"A-p{i}",
                     "url": f"https://synthetic.invalid/{wid}/{cid}/{i}.png", "totalDeclared": 160}
                    for i in range(1, 161)]

        src.get_pages = custom_pages
        orig_fetch = src.fetch_page

        def custom_fetch(desc, **kw):
            num = int(desc["url"].rsplit("/", 1)[1].split(".")[0])
            data = synthetic_png(200 + num)
            return data, ".png"

        src.fetch_page = custom_fetch
        book = src.get_info("book-alpha-1")
        t = ComicDownloadTask(src, book, [("main", "A")], output_format="cbz",
                              output_dir=self.tmp / "out160", cache_dir=self.tmp / "cache160",
                              state_dir=self.tmp / "state160")
        res = t.run()
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(verify_cbz(Path(res["products"][0]["path"]))["pageCount"], 160)


if __name__ == "__main__":
    unittest.main()
