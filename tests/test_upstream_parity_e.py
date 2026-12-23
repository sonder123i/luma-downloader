"""Regression tests for Round 4–5 upstream v2.9.2 parity (Batch E)."""

import json
import unittest
from unittest import mock

from link_downloader import bilibili_opus, logsafe, page_sniff, pan_engine, worker
from scripts import scan_leaks


class BatchETests(unittest.TestCase):
    def test_logsafe_redact_masks_urls_and_secrets(self):
        raw = "err https://example.com/p?x=1 magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567 refresh_token=tok999 SESSDATA=sess888"
        cleaned = logsafe.redact(raw)
        self.assertIn("[REDACTED_URL]", cleaned)
        self.assertNotIn("example.com", cleaned)
        self.assertNotIn("tok999", cleaned)
        self.assertNotIn("sess888", cleaned)
        self.assertIn("refresh_token=***", cleaned)

    def test_pan_friendly_errors_and_telegram_hints(self):
        self.assertIn("重新扫码", pan_engine.friendly_transfer_error("expired", code="login_expired"))
        self.assertIn("重新解析", pan_engine.friendly_transfer_error("x", code="session_expired"))
        self.assertIn("分流规则", pan_engine.friendly_transfer_error("TLS handshake timeout", provider="quark"))
        self.assertIn("限速", pan_engine.friendly_transfer_error("FLOOD_WAIT_42", provider="telegram"))
        self.assertIn("点击「开始」", pan_engine.telegram_start_hint("https://t.me/my_bot?start=abc123"))
        self.assertEqual(pan_engine.telegram_start_hint("https://t.me/channel_demo"), "")
        self.assertIn("1 个临时转存副本待清理", pan_engine.cleanup_notice(pending=1, retained=0))
        self.assertEqual(pan_engine.cleanup_notice(0, 0), "")

    def test_worker_dispatches_bilibili_opus_and_sniff_static(self):
        frames = []
        with mock.patch.object(worker, "send", side_effect=lambda k, **kw: frames.append((k, kw))), \
             mock.patch.object(bilibili_opus, "inspect_opus", return_value=("图文", [{"url": "https://i0.hdslb.com/1.jpg"}])):
            worker.run({"operation": "inspect_bilibili_opus", "url": "https://www.bilibili.com/opus/123"})
        self.assertEqual(frames[-1], ("result", {"media_type": "gallery", "title": "图文", "entries": [{"url": "https://i0.hdslb.com/1.jpg"}]}))

        frames.clear()
        with mock.patch.object(worker, "send", side_effect=lambda k, **kw: frames.append((k, kw))), \
             mock.patch.object(page_sniff, "sniff_static", return_value=[{"url": "https://cdn.example/a.m3u8", "ext": ".m3u8", "secondary": False}]):
            worker.run({"operation": "sniff_static", "url": "https://site.example/watch/1"})
        self.assertEqual(frames[-1][0], "result")
        self.assertEqual(frames[-1][1]["media_type"], "sniff")
        self.assertEqual(len(frames[-1][1]["candidates"]), 1)

    def test_scan_leaks_clean_on_package(self):
        self.assertEqual(scan_leaks.scan(), [])


if __name__ == "__main__":
    unittest.main()
