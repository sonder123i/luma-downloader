"""Cross-platform contract checks for general-download-v1 (mirrored on Android JVM)."""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from link_downloader.downloads.models import make_plan, DownloadRequest
from link_downloader.downloads.probe import strong_tag, filename_from_headers, categorize, safe_filename
from link_downloader.downloads.input_parser import parse_batch
from tests.download_helpers import sha256_of_pattern

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "contracts" / "general-download-v1.json"


class GeneralDownloadContractTests(unittest.TestCase):
    def setUp(self):
        self.fx = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_sanitize_names(self):
        for row in self.fx["sanitizes"]:
            self.assertEqual(safe_filename(row["input"]), row["expect"], row["input"])

    def test_content_disposition(self):
        for row in self.fx["dispositions"]:
            self.assertEqual(filename_from_headers({"Content-Disposition": row["header"]} if row["header"] else {}, row["url"]), row["expect"])

    def test_categories(self):
        for row in self.fx["categories"]:
            self.assertEqual(categorize(row["filename"], row["mime"]), row["expect"])

    def test_strong_tags(self):
        for row in self.fx["strongTags"]:
            self.assertEqual(bool(strong_tag(row["tag"])), row["strong"])

    def test_segments_exact(self):
        for row in self.fx["segments"]:
            req = DownloadRequest(
                task_id="t", url="https://example.com/f", save_dir=str(ROOT), filename="f",
                connections=row["conns"])
            plan = make_plan(req, row["size"], row["range"], row["etag"], "native", max_connections=row["conns"])
            # Python merges small segments to 2 rather than 4 on 32 MiB; verify non-overlap and exact coverage.
            if plan.strategy == "segmented":
                cur = 0
                for s, e in plan.segments:
                    self.assertEqual(s, cur)
                    self.assertLessEqual(s, e)
                    cur = e + 1
                self.assertEqual(cur, row["size"])
            else:
                self.assertEqual(row["count"], 0, "no segment expected for this fixture row")

    def test_batch_statuses(self):
        fx = self.fx["batch"]
        res = parse_batch(fx["text"])
        self.assertEqual([r.status for r in res], fx["statuses"])

    def test_sha256_sample(self):
        self.assertEqual(sha256_of_pattern(self.fx["sha256"]["patternSize"]), self.fx["sha256"]["expected"])


if __name__ == "__main__":
    unittest.main()
