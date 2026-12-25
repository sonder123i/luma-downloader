"""Boundary tests for the isolated Windows suites. Never launch real tools here."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import fetch_engines, gate, windows_test_inventory as inventory


class WindowsGates(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_media_archive_includes_required_tools_and_excludes_pan(self):
        names = {Path(m).name for _, members in fetch_engines.media_archives() for m in members}
        self.assertEqual({n for n in names if n.endswith(".exe")},
                         {"ffmpeg.exe", "ffprobe.exe", "deno.exe"})
        self.assertTrue(any(n.endswith(".dll") for n in names))

    def test_missing_and_corrupt_archives_cannot_launch_worker(self):
        with patch.object(fetch_engines, "TOOLS_DIR", self.root), \
                patch.object(gate, "run_strict") as run, \
                patch.object(fetch_engines, "extract") as extract, \
                patch.object(fetch_engines, "download") as download:
            self.assertEqual(gate.main(["--suite", "media"]), 3)
            downloads = self.root / "downloads"
            downloads.mkdir()
            (downloads / fetch_engines.media_archives()[0][0]["name"]).write_bytes(b"bad")
            self.assertEqual(gate.main(["--suite", "media"]), 1)
            run.assert_not_called()
            extract.assert_not_called()
            download.assert_not_called()

    def test_media_extract_is_private_and_cleaned_even_on_failure(self):
        downloads = self.root / "downloads"
        downloads.mkdir()
        archive = downloads / "sample.zip"
        with zipfile.ZipFile(archive, "w") as out:
            out.writestr("pkg/ffmpeg/ffmpeg.exe", b"marker")
            out.writestr("pkg/pan-engine.exe", b"excluded")
        entry = dict(name=archive.name, sha256=fetch_engines.sha256(archive))
        seen = []

        def check(suite, runner):
            self.assertEqual(suite, "media")
            with patch.object(gate.subprocess, "run") as child:
                runner([], env={})
                path = Path(child.call_args.kwargs["env"]["LUMA_TEST_MEDIA_BIN"])
                self.assertEqual([p.name for p in path.iterdir()], ["ffmpeg.exe"])
                seen.append(path)
                return 1

        with patch.object(fetch_engines, "TOOLS_DIR", self.root), \
                patch.object(fetch_engines, "media_archives", return_value=[(entry, ["ffmpeg/ffmpeg.exe"])]), \
                patch.object(gate, "run_strict", side_effect=check):
            self.assertEqual(gate.run_media(), 1)
        self.assertFalse(seen[0].exists())

    def test_inventory_detects_drift_without_importing_tests(self):
        tests = self.root / "tests"
        tests.mkdir()
        for path in (gate.ROOT / "tests").glob("test_*.py"):
            (tests / path.name).write_text("raise RuntimeError('never import')", encoding="utf8")
        workflow = self.root / ".github/workflows/ci.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_bytes((gate.ROOT / ".github/workflows/ci.yml").read_bytes())
        report = self.root / "report.json"
        original = inventory.inventory
        with patch.object(inventory, "REPORT", report), \
                patch.object(inventory, "inventory", side_effect=lambda: original(self.root)):
            self.assertEqual(inventory.main([]), 0)
            self.assertFalse(report.exists())
            self.assertEqual(inventory.main(["--check"]), 1)
            self.assertEqual(inventory.main(["--write"]), 0)
            self.assertEqual(inventory.main(["--check"]), 0)
            nested = tests / "extra"
            nested.mkdir()
            (nested / "test_new.py").touch()
            self.assertEqual(inventory.main(["--check"]), 1)
            self.assertIn("tests/extra/test_new.py", inventory.inventory()["neither"])
            self.assertNotIn("tests/test_fault_injection.py", json.loads(report.read_bytes())["neither"])
            workflow.write_text("", encoding="utf8")
            self.assertEqual(inventory.main(["--write"]), 1)
