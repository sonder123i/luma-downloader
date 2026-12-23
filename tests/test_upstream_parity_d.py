"""Regression tests for Round-2 upstream v2.9.2 parity improvements (Batch D)."""

import unittest

from link_downloader import page_sniff, video_output, worker


class BatchDTests(unittest.TestCase):
    def test_download_diagnostic_covers_upstream_error_rules(self):
        cases = [
            ("Sign in to confirm you're not a bot", "inspect", "verify", "YouTube"),
            ("Rate-limited by YouTube", "download", "rate_limit", "YouTube"),
            ("WinError 32: being used by another process", "download", "file_locked", "占用"),
            ("No space left on device", "download", "disk_full", "磁盘空间不足"),
            ("WinError 5: Permission denied", "download", "permission", "权限"),
            ("This live event is not currently live", "inspect", "offline", "未开播"),
            ("Live event will begin in 2 hours", "inspect", "upcoming", "预告"),
            ("This live event has ended", "inspect", "ended", "已经结束"),
            ("IncompleteRead(100 bytes read, 50 more expected)", "download", "partial", "断点"),
            ("Unable to extract nsig function", "inspect", "outdated", "更新"),
        ]
        for msg, op, expected_code, keyword in cases:
            code, text = worker.download_diagnostic(Exception(msg), op, {"url": "https://www.youtube.com/watch?v=1"})
            self.assertEqual(code, expected_code, (msg, code, text))
            self.assertIn(keyword, text, (msg, text))

    def test_merge_audio_prefers_non_drc_track(self):
        formats = [
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128},
            {"format_id": "140-drc", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128},
        ]
        picked = video_output.merge_audio(formats, bili_default=False)
        self.assertEqual(picked["format_id"], "140")

    def test_merge_audio_falls_back_to_drc_when_only_option(self):
        formats = [
            {"format_id": "140-drc", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128},
        ]
        picked = video_output.merge_audio(formats, bili_default=False)
        self.assertEqual(picked["format_id"], "140-drc")

    def test_page_sniff_extracts_and_orders_candidates(self):
        html = """
        <video src="/ads/preview.mp4"></video>
        <div data-config='{&quot;video&quot;:{&quot;url&quot;:&quot;https:\\/\\/cdn.example\\/live\\/main.m3u8?a=1&amp;b=2&quot;}}'></div>
        <script>var cfg = {"src":"https:\\u002f\\u002fcdn.example\\u002ffull.mp4"};</script>
        <script>var bad = "ftp://cdn.example/nope.mp4";</script>
        """
        items = page_sniff.find_in_html(html, "https://site.example/watch/1")
        urls = [it["url"] for it in items]
        self.assertEqual(urls[0], "https://cdn.example/live/main.m3u8?a=1&b=2")
        self.assertIn("https://cdn.example/full.mp4", urls)
        self.assertEqual(urls[-1], "https://site.example/ads/preview.mp4")
        self.assertTrue(items[-1]["secondary"])
        self.assertFalse(any(u.startswith("ftp://") for u in urls))


if __name__ == "__main__":
    unittest.main()
