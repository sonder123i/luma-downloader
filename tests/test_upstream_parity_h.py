"""Offline tests for Batch H desktop UI wiring."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from link_downloader.next_ui.preview_bridge import pick_inspect_operation  # noqa: E402


class PreviewBridgeOpusRoutingTests(unittest.TestCase):
    def test_routes_bilibili_opus_dynamic_and_cv(self) -> None:
        self.assertEqual(
            pick_inspect_operation("https://www.bilibili.com/opus/1234567890"),
            "inspect_bilibili_opus",
        )
        self.assertEqual(
            pick_inspect_operation("https://t.bilibili.com/987654321"),
            "inspect_bilibili_opus",
        )
        self.assertEqual(
            pick_inspect_operation("https://www.bilibili.com/read/cv1234567"),
            "inspect_bilibili_opus",
        )
        # Ordinary video stays on inspect_parts
        self.assertEqual(
            pick_inspect_operation("https://www.bilibili.com/video/BV1xx411c7mD/"),
            "inspect_parts",
        )


class ControllerRuntimeDiagnosticsTests(unittest.TestCase):
    def test_refresh_runtime_diagnostics_reports_local_state_safely(self) -> None:
        from PySide6.QtWidgets import QApplication
        from link_downloader.next_ui.controller import RealStageController

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            ctrl = RealStageController(data_dir=Path(tmp), start_engine=False)
            try:
                ctrl.refreshRuntimeDiagnostics()
                self.assertIn("内置解析内核", ctrl.coreUpdateStatusText)
                self.assertTrue(ctrl.biliTvStatusText)
                self.assertTrue(ctrl.loginHealthStatusText)
                self.assertNotIn("SESSDATA", ctrl.loginHealthStatusText)
                self.assertNotIn("refresh_token", ctrl.biliTvStatusText)

                # Invalid/tampered core_update dir surfaces warning cleanly
                bad_dir = Path(tmp) / "core_update" / "yt_dlp"
                bad_dir.mkdir(parents=True)
                (bad_dir / "__init__.py").write_text("", encoding="utf-8")
                ctrl.refreshRuntimeDiagnostics()
                self.assertIn("校验异常", ctrl.coreUpdateStatusText)
            finally:
                ctrl.shutdown()
        self.assertIsNotNone(app)


if __name__ == "__main__":
    unittest.main()
