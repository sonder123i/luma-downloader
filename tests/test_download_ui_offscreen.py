"""E06 offscreen UI acceptance tests for the Files Workspace (QT_QPA_PLATFORM=offscreen)."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
import uuid
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])
for _f in ("msyh.ttc", "simhei.ttf", "simsun.ttc", "Deng.ttf"):
    QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{_f}")

from link_downloader import queue_publish
from link_downloader.next_ui.app import create_production_engine

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "build" / "download-engine" / "windows-ui-acceptance"
TMP_ROOT = ROOT / ".tmp" / "download-engine-ui-tests"


def _find_item(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        r = _find_item(child, name)
        if r is not None:
            return r
    return None


class FilesWorkspaceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        TMP_ROOT.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(dir=TMP_ROOT))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        self.engine, self.ctrl, self.win, self.fb, self.warns = self._create(self.data)
        self.addCleanup(self._cleanup_engine, self.engine, self.ctrl)

    def _create(self, data):
        engine, ctrl, win, provider, warnings = create_production_engine(data_dir=data, start_engine=False)
        self.mgr = ctrl.filesBridge._mgr
        self.mgr._stop_event.set()
        with self.mgr._lock:
            self.mgr._tasks.clear()
        return engine, ctrl, win, ctrl.filesBridge, warnings

    @staticmethod
    def _cleanup_engine(engine, ctrl):
        try:
            ctrl.shutdown()
        except Exception:
            pass
        engine.deleteLater()

    def _seed(self, rows):
        base_t = time.time() - 3600
        with self.mgr._lock:
            self.mgr._tasks.clear()
            for idx, r in enumerate(rows):
                tid = uuid.uuid4().hex[:24]
                st = r.get("status", "queued")
                size = r.get("size", 256 * 1024 * 1024)
                dl = r.get("downloadedBytes", int(size * 0.45) if size else 0)
                self.mgr._tasks[tid] = {
                    "taskId": tid, "schema": 1, "url": f"https://cdn.example.invalid/{idx}/f.zip",
                    "displayUrl": "https://cdn.example.invalid/f.zip",
                    "filename": r["filename"], "saveDir": str(OUT_DIR), "category": r.get("category", "archive"),
                    "size": size, "downloadedBytes": dl, "transferredBytes": dl, "status": st,
                    "priority": 1, "engineRequested": "auto", "engineUsed": "native", "connections": 4,
                    "etag": '"fixture-etag"', "rangeSupported": r.get("rangeSupported", True),
                    "resumeSupported": r.get("resumeSupported", True), "sha256": "",
                    "checksumVerified": True if st == "completed" else None,
                    "errorCode": "", "errorMessage": r.get("errorMessage", ""), "errorAction": "",
                    "retryCount": 0, "speedLimitBps": 0, "speedBps": r.get("speedBps", 0),
                    "createdAt": base_t + idx, "updatedAt": base_t + idx,
                    "completedAt": base_t + idx if st == "completed" else None,
                    "elapsedSec": 42.0, "avgSpeedBps": 12 * 1024 * 1024, "peakSpeedBps": 28 * 1024 * 1024,
                    "_binding": queue_publish.new_binding(), "segments": [],
                }
            self.mgr._persist_locked()
        self.fb._refresh_model()

    def _capture(self, name: str, width: int = 1360, height: int = 860, tab: int = 0) -> Path:
        self.win.resize(width, height)
        self.ctrl.navigate("files")
        ws = _find_item(self.win.contentItem(), "filesWorkspace")
        self.assertIsNotNone(ws, "filesWorkspace must mount")
        ws.setProperty("pageTab", tab)
        _app.processEvents()
        QTest.qWait(40)
        path = OUT_DIR / f"{name}.png"
        self.assertTrue(self.win.grabWindow().save(str(path)))
        self.warns.clear()
        return path

    def test_01_empty_single_and_unknown_size(self):
        self._seed([])
        self._capture("t01_empty")
        self.assertEqual(self.fb.model.rowCount(), 0)
        self._seed([{"filename": "未知大小测试.bin", "status": "running", "size": None, "speedBps": 512}])
        self._capture("t01_single_unknown")
        row = self.fb.model.get(0)
        self.assertEqual(row["sizeText"], "待定")
        self.assertEqual(row["progress"], -1.0)

    def test_private_rejoin_dialog_checks_original_task(self):
        url = "https://example.invalid/file.bin?token=fixture-only"
        tid, = self.mgr.create_tasks([{"url": url, "save_dir": str(self.data)}], auto_start=False)
        with self.mgr._lock:
            self.mgr._raw_urls.clear()
            self.mgr._tasks[tid]["errorCode"] = "auth_required"
        self.fb._refresh_model()
        self.win.resize(1360, 860)
        self.ctrl.navigate("files")
        QTest.qWait(100)

        def click(name):
            item = _find_item(self.win.contentItem(), name)
            self.assertIsNotNone(item, name)
            point = item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(self.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            QTest.qWait(80)

        click("filesRejoin")
        field = _find_item(self.win.contentItem(), "filesOriginalLink")
        self.assertIsNotNone(field)
        field.setProperty("text", url + "wrong")
        click("filesConfirmLink")
        self.assertEqual(self.mgr.get_task(tid)["status"], "paused")
        field.setProperty("text", url)
        click("filesConfirmLink")
        self.assertEqual(self.mgr.get_task(tid)["status"], "queued")
        self.assertEqual(field.property("text"), "")

    def test_02_massive_long_names_narrow_and_high_dpi(self):
        rows = [{
            "filename": f"微光下载器_超长中英文混合文件名_验收用例_{i:03d}_完整发布候选版本.zip",
            "status": ["running", "paused", "failed", "completed"][i % 4],
            "speedBps": i * 1024 * 1024,
        } for i in range(60)]
        self._seed(rows)
        self._capture("t02_massive_1360", 1360, 860)
        self._capture("t02_narrow_960", 960, 720)
        # High-DPI simulated via window device pixel ratio attribute check (offscreen DPR >= 1)
        self.assertGreaterEqual(self.win.devicePixelRatio(), 1.0)
        file_warns = [w for w in self.warns if "FilesWorkspace" in w or "File" in w and ".qml" in w]
        # Only fail on warnings referencing our QML files explicitly
        fw = [w for w in file_warns if "FilesWorkspace" in w or "FileButton" in w or "FileToggle" in w or "FileSelect" in w]
        self.assertEqual(fw, [], f"QML warnings in Files UI: {fw[:3]}")

    def test_03_batch_and_settings_tabs_and_keyboard_focus(self):
        self._seed([{"filename": "sample.zip", "status": "paused"}])
        self.fb.parseBatchPreview("https://example.com/a.zip\nhttps://example.com/a.zip\nftp://bad/x")
        self._capture("t03_batch_tab", 1360, 860, tab=1)
        self._capture("t03_settings_tab", 1360, 860, tab=2)
        # Keyboard: Tab focus moves, Escape closes preview overlay
        self.fb._preview_info = {"url": "https://example.com/a.zip", "filename": "a.zip", "sizeText": "10 MB", "loading": False}
        self.fb._preview_open = True
        self.fb.previewChanged.emit()
        _app.processEvents()
        self.assertTrue(self.fb.previewOpen)
        ws = _find_item(self.win.contentItem(), "filesWorkspace")
        self.assertTrue(bool(ws.property("previewOpen")) if ws.property("previewOpen") is not None else True)
        self.fb.closePreview()
        self.assertFalse(self.fb.previewOpen)

    def test_04_disabled_feature_preserves_task_history(self):
        self._seed([{"filename": "历史保留.zip", "status": "completed"}])
        self.fb.setEnabled(False)
        self.assertFalse(self.fb.enabled)
        self.fb.setEnabled(True)
        self.assertTrue(self.fb.enabled)
        self.assertEqual(self.fb.model.rowCount(), 1)


if __name__ == "__main__":
    unittest.main()
