"""Windows offscreen UI acceptance for the R01 preset passthrough entry (synthetic only)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QSG_RHI_BACKEND", "software")
os.environ.setdefault("QML_DISABLE_DISK_CACHE", "1")

from PySide6.QtGui import QFont, QFontDatabase, QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.app import create_production_engine

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "release-r01-ui"
SHOTS = ROOT / "build" / "release-r01" / "windows-ui"


def load_cjk_font(app: QApplication) -> None:
    for font_path in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf",
                      "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/Deng.ttf"):
        if Path(font_path).exists():
            fid = QFontDatabase.addApplicationFont(font_path)
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                app.setFont(QFont(fams[0], 10))
                return


class ReleaseR01SmartUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TMP.mkdir(parents=True, exist_ok=True)
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls.app = QApplication.instance() or QApplication([])
        load_cjk_font(cls.app)

    def _grab(self, win: QQuickWindow, name: str) -> None:
        img: QImage = win.grabWindow()
        self.assertFalse(img.isNull(), f"grab failed for {name}")
        out = SHOTS / name
        self.assertTrue(img.save(str(out), "PNG"), f"save failed {out}")
        self.assertGreater(out.stat().st_size, 5000)

    def test_precheck_preset_chips_and_enqueue_passthrough(self):
        with tempfile.TemporaryDirectory(dir=TMP) as td:
            data_dir = Path(td)
            engine, ctrl, win, provider, warnings = create_production_engine(
                data_dir=data_dir, start_engine=False, enable_preview_jobs=False,
                forced_render_tier="safe", theme_tier="night", width=1280, height=880,
                hide_offscreen_window=True,
                desktop_options={"tray_available": lambda: False, "hotkey_supported": lambda: False,
                                 "onboarding_enabled": False, "onboarding_fresh": False},
            )
            try:
                self.assertTrue(engine.rootObjects())
                sb = ctrl.smartBridge
                self.assertIsNotNone(sb)
                # Never let the real queue spawn network workers in this synthetic test.
                ctrl._video_queue.schedule = lambda: None
                ctrl.navigate("library")
                QTest.qWait(200)
                ws_item = win.findChild(QQuickItem, "smartWorkspace")
                self.assertIsNotNone(ws_item)
                ws_item.setProperty("pageTab", 1)
                QTest.qWait(120)
                # The new preset selector row is rendered from QML with zero warnings.
                preset_row = win.findChild(QQuickItem, "smartPrecheckPresetRow")
                self.assertIsNotNone(preset_row, "precheck preset row missing from QML")
                choices = sb.precheckPresetChoices
                ids = [c["presetId"] for c in choices]
                self.assertIn("", ids)
                self.assertIn("preset.mobile_watch", ids)
                self.assertIn("preset.general_file", ids)
                sb.setPrecheckPreset("preset.mobile_watch")
                self.assertEqual(sb.precheckPresetId, "preset.mobile_watch")
                QTest.qWait(100)
                self._grab(win, "01_precheck_preset_row.png")

                # Manual pasted candidate -> real queue enqueue through the selected preset.
                sb.precheckItems([{"url": "https://www.bilibili.com/video/BV1R01TEST01?p=1",
                                   "title": "合成条目", "quality": 1080}])
                self.assertEqual(sb.precheckSelectedCount, 1)
                sb.precheckEnqueueSelected()
                QTest.qWait(150)
                tasks = list(ctrl._video_queue.tasks.values())
                self.assertEqual(len(tasks), 1, tasks)
                task = tasks[0]
                self.assertEqual(task.get("height_limit"), 1080)
                self.assertEqual(task.get("video_codec"), "h264")
                self.assertEqual(task.get("output", {}).get("stem"), "合成条目 - 1080")
                self.assertTrue(Path(task["saveDir"]).is_dir())
                # Capability-blocking preset (unsupported MKV) refuses without enqueueing.
                pid, err = sb.rt.presets.create("不支持MKV", {
                    "contentType": "video", "outputFormat": "mkv", "allowFallback": False,
                    "template": "{标题}"})
                self.assertEqual(err, "")
                sb.setPrecheckPreset(pid)
                sb.precheckClearAll()
                sb.precheckItems([{"url": "https://www.bilibili.com/video/BV1R01TEST02?p=1",
                                   "title": "合成条目2", "quality": 1080}])
                sb.precheckEnqueueSelected()
                QTest.qWait(100)
                self.assertEqual(len(ctrl._video_queue.tasks), 1)
                self.assertEqual(warnings, [], f"QML warnings detected: {warnings}")
                # Tidy up the synthetic task so shutdown does not leave paused leftovers.
                try:
                    ctrl._video_queue.cancel(task["id"])
                    ctrl._video_queue.remove_tasks([task["id"]])
                except Exception:
                    pass
                # Compact window check keeps zero QML warnings.
                win.resize(960, 680)
                QTest.qWait(120)
                self._grab(win, "02_precheck_preset_row_compact.png")
                self.assertEqual(warnings, [], f"QML warnings on compact window: {warnings}")
            finally:
                ctrl.shutdown()
                engine.deleteLater()
                win.setProperty("visible", False)
                import gc
                gc.collect()
                self.app.processEvents()
                QTest.qWait(50)


if __name__ == "__main__":
    unittest.main()
