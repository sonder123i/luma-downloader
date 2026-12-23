"""Regression tests for bursty speed smoothing and 123pan terminal 5113 error text."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from link_downloader import pan_engine
from link_downloader.next_ui.models import DownloadQueueModel


class QueueSpeedAnd5113Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_5113_terminal_traffic_exhaustion_is_not_masked_as_temp_transfer(self) -> None:
        exhausted = (
            "123云盘：抱歉！自用下载流量不足，请购买权益套餐或自用下载流量（5113）。"
            "分享者和你自己的 123 账号能用的下载流量都用完了，这是 123 的限制，不是软件坏了"
        )
        text = pan_engine.error_text(exhausted, "fallback", provider="pan123")
        self.assertIn("流量都已用完", text)
        self.assertNotIn("会先临时转存", text)

        phase_only = "分享者的提取流量不足，正在临时转存…"
        phase_text = pan_engine.error_text(phase_only, "fallback", provider="pan123")
        self.assertIn("临时转存", phase_text)

    def test_bursty_baidu_ticks_do_not_flash_zero_but_real_stall_drops_to_zero(self) -> None:
        model = DownloadQueueModel()
        clock = [100.0]
        base = {
            "taskKey": "pan:bd1",
            "taskId": "bd1",
            "engine": "pan",
            "provider": "baidu",
            "name": "test.7z",
            "status": "running",
            "downloadedBytes": 0,
            "totalBytes": 10_000_000,
            "speedBytesPerSec": 0.0,
        }
        with patch("link_downloader.next_ui.models.time.monotonic", side_effect=lambda: clock[0]):
            # Real Baidu burst trace: 524 KiB every ~3.5s, sleeping with raw 0 in between.
            model.load_tasks([dict(base)])
            clock[0] = 103.5
            model.update_task("pan:bd1", {"downloadedBytes": 524_288, "speedBytesPerSec": 174_762.0})
            self.assertGreater(model.totalSpeedBytesPerSec, 120_000.0)

            # 1.5s gap: engine reports raw 0, bytes unchanged -> stays smoothed.
            clock[0] = 105.0
            model.update_task("pan:bd1", {"downloadedBytes": 524_288, "speedBytesPerSec": 0.0})
            self.assertGreater(model.totalSpeedBytesPerSec, 100_000.0)

            # 6.5s after last chunk (window anchor must NOT vanish!) -> still non-zero.
            clock[0] = 110.0
            model.update_task("pan:bd1", {"downloadedBytes": 524_288, "speedBytesPerSec": 0.0})
            self.assertGreater(model.totalSpeedBytesPerSec, 100_000.0)

            # Next burst at 110.5s, then 12s later past cutoff anchor still stays smooth.
            clock[0] = 110.5
            model.update_task("pan:bd1", {"downloadedBytes": 1_048_576, "speedBytesPerSec": 0.0})
            clock[0] = 116.5
            model.update_task("pan:bd1", {"downloadedBytes": 1_048_576, "speedBytesPerSec": 0.0})
            self.assertGreater(model.totalSpeedBytesPerSec, 60_000.0)

            # Real stall (> 8s with zero new bytes and raw speed 0): honestly drops to 0.
            clock[0] = 119.0
            model.update_task("pan:bd1", {"downloadedBytes": 1_048_576, "speedBytesPerSec": 0.0})
            self.assertEqual(model.totalSpeedBytesPerSec, 0.0)

            # Leaving running cleans up window.
            model.update_task("pan:bd1", {"status": "failed", "downloadedBytes": 1_048_576, "speedBytesPerSec": 0.0})
            self.assertEqual(model.totalSpeedBytesPerSec, 0.0)
            self.assertNotIn("pan:bd1", model._byte_windows)
            self.assertNotIn("pan:bd1", model._last_nonzero_speed)


if __name__ == "__main__":
    unittest.main()
