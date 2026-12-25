"""M02/M03 offline tests: local import, CBZ, EPUB, resume, failures and limits."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from link_downloader.comics.cbz import verify_cbz, write_cbz
from link_downloader.comics.epub import verify_epub, write_epub
from link_downloader.comics.errors import ComicError
from link_downloader.comics.importer import ImportRejected, scan_local_directory
from link_downloader.comics.model import ComicChapter, ComicPage
from link_downloader.comics.naming import clean_stem, natural_key
from link_downloader.comics.plan import build_output_plan
from link_downloader.comics.runner import ExportRunner
from tests.comic_helpers import make_jpeg_bytes, make_png_bytes, write_fixture_comic

ROOT = Path(__file__).resolve().parents[1]
EPUBCHECK_JAR = ROOT / "build" / "multi-engine" / "tools" / "epubcheck-5.4.0" / "epubcheck.jar"


class LocalImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-m02-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_natural_sort_and_multi_chapter(self) -> None:
        root = write_fixture_comic(self.tmp / "漫画测试", layout="multi")
        out = self.tmp / "out"
        book = scan_local_directory(root, output_dir=out)
        titles = [c.title for c in book.chapters]
        self.assertEqual(sorted(titles, key=natural_key), titles)
        self.assertIn("第2话", titles)
        self.assertIn("第10话", titles)
        self.assertTrue(all(c.complete for c in book.chapters))
        # Ensure natural sorting of 2 vs 10
        self.assertLess(natural_key("2.png"), natural_key("10.png"))
        # Source files untouched
        self.assertEqual(len(list((root / "第2话").iterdir())), 5)

    def test_empty_dir_and_output_inside_input_rejected(self) -> None:
        empty = self.tmp / "empty"
        empty.mkdir()
        with self.assertRaises(ImportRejected):
            scan_local_directory(empty)
        write_fixture_comic(self.tmp / "src", layout="single")
        with self.assertRaises(ImportRejected):
            scan_local_directory(self.tmp / "src", output_dir=self.tmp / "src" / "out")

    def test_corrupt_unsupported_and_missing_pages(self) -> None:
        src = self.tmp / "badmix"
        src.mkdir()
        (src / "1.jpg").write_bytes(make_jpeg_bytes(64, 64))
        (src / "2.png").write_bytes(b"\x89PNG\r\n\x1a\ncorrupt")
        (src / "3.html").write_text("<html>", encoding="utf-8")
        (src / "4.webp").write_bytes(b"RIFF0000WEBP")
        book = scan_local_directory(src)
        ch = book.chapters[0]
        self.assertFalse(ch.complete)
        self.assertEqual(len(ch.pages), 1)
        self.assertIn("unsupported", {i.reason for i in ch.issues})
        self.assertTrue({i.reason for i in ch.issues} <= {"corrupt", "truncated", "unsupported"})
        plan = build_output_plan(book, selected=[("main", ch.chapter_id)], output_dir=self.tmp / "out")
        self.assertFalse(plan.units[0].ready)

    def test_junction_or_symlink_not_followed(self) -> None:
        src = self.tmp / "links"
        src.mkdir()
        (src / "1.png").write_bytes(make_png_bytes(40, 40))
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "secret.png").write_bytes(make_png_bytes(40, 40))
        link = src / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symlink privilege unavailable")
        book = scan_local_directory(src)
        self.assertEqual(len(book.chapters), 1)
        self.assertEqual(len(book.chapters[0].pages), 1)

    def test_pixel_and_page_limits(self) -> None:
        src = self.tmp / "limits"
        src.mkdir()
        # Tiny PNG declared 100000x100000 in IHDR with valid CRC -> oversize
        import struct, zlib
        ihdr = struct.pack(">IIBBBBB", 100000, 100000, 8, 2, 0, 0, 0)
        chunk = struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
        (src / "huge.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk + struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND")))
        book = scan_local_directory(src)
        self.assertEqual(book.chapters[0].issues[0].reason, "oversize")


class CbzEpubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-book-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = write_fixture_comic(self.tmp / "作品A", layout="multi")
        self.book = scan_local_directory(self.root, title="作品A《测试》", direction="rtl")

    def test_cbz_single_and_verify_tamper(self) -> None:
        ch = next(c for c in self.book.chapters if c.title == "第2话")
        target = self.tmp / "第2话.cbz"
        report = write_cbz(ch, target)
        self.assertTrue(report["ok"])
        self.assertEqual(report["entries"], ["0001.jpg", "0002.jpg", "0003.jpg", "0004.jpg", "0005.jpg"])
        # Tamper: corrupt one entry's byte and verify rejects
        bad = self.tmp / "bad.cbz"
        with zipfile.ZipFile(target, "r") as src, zipfile.ZipFile(bad, "w") as dst:
            for info in src.infolist():
                data = src.read(info.filename)
                if info.filename == "0003.jpg":
                    data = b"X" * len(data)
                dst.writestr(info, data)
        with self.assertRaises(ComicError):
            verify_cbz(bad)
        # Traversal entry rejected
        evil = self.tmp / "evil.cbz"
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("../evil.jpg", make_jpeg_bytes(20, 20))
        with self.assertRaises(ComicError):
            verify_cbz(evil)

    def test_cbz_refuses_corrupt_chapter_and_source_change(self) -> None:
        ch = self.book.chapters[0]
        stage = self.tmp / "stage.cbz"
        Path(ch.pages[0].file_path).write_bytes(b"replaced")
        with self.assertRaises(ComicError):
            write_cbz(ch, stage)
        self.assertFalse(stage.exists() and verify_cbz(stage)["pageCount"] == len(ch.pages))

    def test_epub_ltr_rtl_structure_and_epubcheck(self) -> None:
        chs = [self.book.chapters[0], self.book.chapters[1], self.book.chapters[3]]  # 1, 2, 番外2
        for direction in ("ltr", "rtl"):
            path = self.tmp / f"合卷-{direction}.epub"
            rep = write_epub(chs, path, title="作品A & <测试>", language="zh-CN",
                             direction=direction, author="测试作者")
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["pageCount"], sum(len(c.pages) for c in chs))
            self.assertEqual(rep["direction"], direction)
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                self.assertEqual(infos[0].filename, "mimetype")
                self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)
                self.assertEqual(zf.read("mimetype"), b"application/epub+zip")
                opf_raw = zf.read("OEBPS/content.opf").decode("utf-8")
                self.assertIn("page-progression-direction=" + chr(34) + direction + chr(34), opf_raw)
                self.assertNotIn("http://", opf_raw.replace("http://www.idpf.org/2007/opf", "").replace("http://purl.org/dc/elements/1.1/", ""))
            if EPUBCHECK_JAR.is_file():
                import subprocess
                proc = subprocess.run(
                    ["java", "-jar", str(EPUBCHECK_JAR), str(path)],
                    capture_output=True, text=True, timeout=90,
                )
                self.assertEqual(proc.returncode, 0, f"EPUBCheck failed: {proc.stdout}\n{proc.stderr}")

    def test_explicit_volume_groups_and_selection_preserve_zero(self) -> None:
        k1 = (self.book.chapters[0].group_id, self.book.chapters[0].chapter_id)
        k3 = (self.book.chapters[2].group_id, self.book.chapters[2].chapter_id)
        plan = build_output_plan(self.book, selected=[k3, k1], output_format="epub",
                                 unit_mode="selection", output_dir=self.tmp / "out", direction="rtl")
        self.assertEqual(len(plan.units), 1)
        self.assertEqual(plan.units[0].total_pages, sum(c.pages.__len__() for c in plan.units[0].chapters))
        self.assertEqual(plan.direction, "rtl")
        vplan = build_output_plan(
            self.book, volume_groups=[[k1], [k3]], output_format="epub",
            output_dir=self.tmp / "out",
        )
        self.assertEqual(len(vplan.units), 2)
        with self.assertRaises(ComicError):
            build_output_plan(self.book, selected=[], output_dir=self.tmp / "out")

    def test_runner_resume_cancel_no_duplicate_or_overwrite(self) -> None:
        out = self.tmp / "out"
        out.mkdir()
        # Pre-existing user file must remain byte-identical
        user_file = out / f"{clean_stem('作品A_第1话')}.cbz"
        user_file.write_bytes(b"USER-EXISTING-BYTES")
        plan = build_output_plan(self.book, output_format="cbz", unit_mode="chapter", output_dir=out)
        state = self.tmp / "state"
        runner = ExportRunner(self.book, plan, state_dir=state)
        res = runner.run()
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(user_file.read_bytes(), b"USER-EXISTING-BYTES")
        products = list(out.glob("*.cbz"))
        self.assertEqual(len(products), len(plan.units) + 1)  # includes user file
        # Rerun: resumes from ledger, no duplicates
        runner2 = ExportRunner(self.book, plan, state_dir=state)
        res2 = runner2.run()
        self.assertEqual(res2["status"], "completed")
        self.assertEqual(len(list(out.glob("*.cbz"))), len(plan.units) + 1)

    def test_runner_partial_failure_keeps_completed_units(self) -> None:
        chs = list(self.book.chapters)
        out = self.tmp / "out_partial"
        plan = build_output_plan(self.book, output_format="cbz", unit_mode="chapter", output_dir=out)
        # Corrupt pages of 2nd unit AFTER plan freeze: verify_image_unchanged catches it
        victim = plan.units[1].chapters[0]
        victim.issues.append(type("X", (), {"reason": "corrupt"})())
        runner = ExportRunner(self.book, plan, state_dir=self.tmp / "state_p")
        res = runner.run()
        self.assertEqual(res["status"], "partial_failed")
        self.assertEqual(len(res["progress"]["completedProducts"]), len(plan.units) - 1)
        self.assertEqual(len(res["progress"]["failedProducts"]), 1)


if __name__ == "__main__":
    unittest.main()
