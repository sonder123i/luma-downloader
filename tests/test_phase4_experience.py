"""Phase 4 experience upgrades: presets, attention filter, throttle hint, smart backfill."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.app import create_production_engine
from link_downloader.next_ui.models import DownloadQueueModel


class Phase4ExperienceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_attention_filter_and_pan_throttle_hint(self) -> None:
        model = DownloadQueueModel()
        clock = [50.0]
        pan_run = {
            "taskKey": "pan:bd", "taskId": "bd", "engine": "pan", "provider": "baidu",
            "name": "data.7z", "status": "running", "downloadedBytes": 0,
            "totalBytes": 50_000_000, "speedBytesPerSec": 0.0, "recoveryAction": "",
        }
        failed = {
            "taskKey": "pan:p123", "taskId": "p123", "engine": "pan", "provider": "pan123",
            "name": "7zip.exe", "status": "failed", "downloadedBytes": 0,
            "totalBytes": 1_000_000, "speedBytesPerSec": 0.0, "recoveryAction": "",
        }
        done = {
            "taskKey": "video:v1", "taskId": "v1", "engine": "video", "provider": "bilibili",
            "name": "done.mp4", "status": "completed", "downloadedBytes": 1000,
            "totalBytes": 1000, "speedBytesPerSec": 0.0, "recoveryAction": "",
        }
        with patch("link_downloader.next_ui.models.time.monotonic", side_effect=lambda: clock[0]):
            model.load_tasks([pan_run, failed, done])
            # After 7 seconds at ~174 KiB/s on pan, throttle hint activates.
            clock[0] = 57.0
            model.update_task("pan:bd", {"downloadedBytes": 1_220_000, "speedBytesPerSec": 174_000.0})
            bd_row = model.get_task("pan:bd")
            self.assertEqual(bd_row["throttledHint"], "平台限速 · 可后台运行")

            # Attention filter surfaces only failed/paused/recovery tasks.
            self.assertEqual(model.overview["attention"], 1)
            model.statusFilter = "attention"
            self.assertEqual(model.visibleCount, 1)
            self.assertEqual(model.data(model.index(0, 0), model._key_to_role["taskKey"]), "pan:p123")

    def test_download_presets_and_qml_loads_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine, ctrl, win, _provider, warnings = create_production_engine(
                data_dir=Path(tmp) / "data",
                enable_preview_jobs=False,
                start_engine=False,
                forced_render_tier="minimal",
            )
            try:
                keys = [p["key"] for p in ctrl.downloadPresets]
                self.assertEqual(keys, ["daily", "commute", "course", "archive"])

                self.assertTrue(ctrl.applyDownloadPreset("course"))
                self.assertEqual(ctrl.activeDownloadPreset, "course")
                self.assertEqual(ctrl.params["qualityHeight"], 1080)
                self.assertTrue(ctrl.params["withCover"])
                self.assertTrue(ctrl.params["withSubtitle"])
                self.assertTrue(ctrl.params["numberFiles"])

                self.assertTrue(ctrl.applyDownloadPreset("commute"))
                self.assertEqual(ctrl.activeDownloadPreset, "commute")
                self.assertEqual(ctrl.params["outputMode"], "audio")

                self.assertFalse(ctrl.applyDownloadPreset("unknown_preset"))
                self.assertEqual(ctrl.activeBackfillHint["hasSaved"], False)
                self.assertEqual(warnings, [])
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
