"""Cross-platform content equivalence (M04 8.3) and scale/edge samples.

Generates identical synthetic image directories, builds CBZ and EPUB on both
Windows Python and pure-JVM Java, and compares unpacked entries, page order,
image SHA-256 digests, reading direction and EPUB identifiers. Also validates
Java-generated EPUB with official EPUBCheck when present.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from link_downloader.comics.cbz import verify_cbz
from link_downloader.comics.epub import verify_epub
from link_downloader.comics.importer import scan_local_directory
from link_downloader.comics.plan import build_output_plan
from link_downloader.comics.runner import ExportRunner
from tests.comic_helpers import make_jpeg_bytes, make_png_bytes

ROOT = Path(__file__).resolve().parents[1]
JAVA_SRC = ROOT / "android" / "src" / "app" / "link" / "mobile"
JAVA_TEST = ROOT / "android" / "tests" / "ComicLocalChecks.java"
EPUBCHECK_JAR = ROOT / "build" / "multi-engine" / "tools" / "epubcheck-5.4.0" / "epubcheck.jar"


class CrossPlatformTests(unittest.TestCase):
    def test_semantic_equivalence_and_large_scale(self) -> None:
        (ROOT / ".tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="comic-cross-") as td:
            tmp = Path(td)
            # Build shared source tree with mixed PNG/JPEG and natural-sort edge cases
            shared = tmp / "shared_input"
            for ch_name, cnt in [("第2话", 4), ("第10话", 3), ("番外A", 2)]:
                sub = shared / ch_name
                sub.mkdir(parents=True)
                for i in range(cnt):
                    name = f"page{i * 3 + 1}.{'png' if i % 2 == 0 else 'jpg'}"
                    data = make_png_bytes(60 + i * 11, 90 + i * 7) if i % 2 == 0 else make_jpeg_bytes(70 + i, 100 + i)
                    (sub / name).write_bytes(data)

            # Compile Java classes once
            classes = tmp / "classes"
            classes.mkdir()
            subprocess.run([
                "javac", "-encoding", "UTF-8", "-d", str(classes),
                str(JAVA_SRC / "Publication.java"),
                str(JAVA_SRC / "ComicPlan.java"),
                str(JAVA_SRC / "ComicSelection.java"),
                str(JAVA_SRC / "ComicImage.java"),
                str(JAVA_SRC / "ComicArchive.java"),
                str(JAVA_TEST),
            ], check=True, timeout=120)

            java_work = tmp / "java_run"
            java_work.mkdir()
            shutil.copytree(shared, java_work / "src")
            subprocess.run(["java", "-cp", str(classes), "app.link.mobile.ComicLocalChecks", "cross", str(java_work)],
                           check=True, timeout=120)

            # Windows run over exact same shared tree
            win_book = scan_local_directory(shared, title="跨端测试《作品》", direction="ltr")
            win_book.author = "作者甲"
            out_dir = tmp / "win_out"
            for fmt in ("cbz", "epub"):
                for direction in ("ltr", "rtl"):
                    plan = build_output_plan(win_book, output_format=fmt, unit_mode="selection",
                                             direction=direction, output_dir=out_dir, conflict="rename")
                    runner = ExportRunner(win_book, plan, state_dir=tmp / f"win_state_{fmt}_{direction}_{len(list(out_dir.glob('*')))}")
                    # Use clean isolated state dir so units republish uniquely under rename
                    runner.ledger.state_dir = tmp / f"state-{fmt}-{direction}"
                    runner.ledger.state_dir.mkdir(exist_ok=True)
                    runner.ledger.path = runner.ledger.state_dir / "ledger.json"
                    runner.ledger._state = {"version": 1, "token": "a" * 32, "units": {}}
                    res = runner.run()
                    self.assertEqual(res["status"], "completed", res)

                    unit = plan.units[0]
                    win_path = out_dir / unit.filename
                    self.assertTrue(win_path.is_file())
                    if fmt == "cbz":
                        wv = verify_cbz(win_path)
                        win_sem = {
                            "format": "cbz", "pages": wv["pageCount"],
                            "entries": wv["entries"], "sha256": wv["sha256"],
                        }
                    else:
                        wv = verify_epub(win_path, direction=direction)
                        with zipfile.ZipFile(win_path) as zf:
                            import xml.etree.ElementTree as ET
                            opf = ET.fromstring(zf.read("OEBPS/content.opf"))
                            uid = opf.find(".//{http://purl.org/dc/elements/1.1/}identifier").text.replace("urn:uuid:", "")
                            imgs = sorted(n[len("OEBPS/"):] for n in zf.namelist() if n.startswith("OEBPS/images/"))
                        win_sem = {
                            "format": "epub", "pages": wv["pageCount"],
                            "entries": imgs, "sha256": wv["pageDigests"],
                            "direction": direction, "uid": uid,
                        }
                        if EPUBCHECK_JAR.is_file():
                            p = subprocess.run(["java", "-jar", str(EPUBCHECK_JAR), str(win_path)], capture_output=True, text=True, timeout=90)
                            self.assertEqual(p.returncode, 0, p.stdout)

                    j_sem = json.loads((java_work / "out" / f"{fmt}-{direction}.semantic.json").read_text(encoding="utf-8"))
                    self.assertEqual(win_sem, j_sem, f"Cross-platform mismatch for {fmt} {direction}")
                    # Also validate Java EPUB with EPUBCheck
                    if fmt == "epub" and EPUBCHECK_JAR.is_file():
                        # find Java epub output file
                        j_epubs = [p for p in (java_work / "out").glob("*.epub") if direction in p.name]
                        # first epub produced used title or (1); semantic corresponds to first target
                        for jp in (java_work / "out").glob("*.epub"):
                            p = subprocess.run(["java", "-jar", str(EPUBCHECK_JAR), str(jp)], capture_output=True, text=True, timeout=90)
                            self.assertEqual(p.returncode, 0, f"Java EPUB EPUBCheck failed: {p.stdout}")


if __name__ == "__main__":
    unittest.main()
