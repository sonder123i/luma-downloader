"""Offline validation of the prepared R01 public-file smoke helper (loopback only)."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts import r01_public_file_smoke as smoke
from link_downloader.downloads.transport import loopback_test_resolver
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, sha256_of_pattern

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "release-r01"
TMP.mkdir(parents=True, exist_ok=True)


class PublicFileSmokeToolTests(unittest.TestCase):
    def test_requires_explicit_authorization_and_urls(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = smoke.main(["--url", "https://example.invalid/public.bin"])
        self.assertEqual(code, 2)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["status"], "authorization_required")
        self.assertIsNone(smoke.run_smoke.__kwdefaults__.get("resolver"))  # real public resolver in production

    def test_loopback_download_pause_resume_sha_and_cancel_cleanup(self):
        size = 3 * 1024 * 1024
        cfg = SyntheticConfig(size=size, filename="sample.bin", per_conn_rate_bps=2 * 1024 * 1024)
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP) as td:
            report = smoke.run_smoke([srv.url], td, resolver=loopback_test_resolver,
                                     expect_sha=[sha256_of_pattern(size)], timeout=40)
            self.assertTrue(report["ok"], report)
            item = report["results"][0]
            self.assertEqual(item["status"], "completed", item)
            self.assertEqual(item["bytes"], size)
            self.assertTrue(item["sha256Match"])
            self.assertIn(item["cancelCheck"]["status"], ("cancelled", "completed"))
            if item["cancelCheck"]["status"] == "cancelled":
                self.assertFalse(item["cancelCheck"]["publishedProduct"])


if __name__ == "__main__":
    unittest.main()
