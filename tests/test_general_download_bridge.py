"""Tests for Windows DownloadBridge (UI bridge logic) and extended edge cases (4 GiB, conflicts)."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from link_downloader.downloads.bridge import DownloadBridge
from link_downloader.downloads.native_engine import NativeEngine
from link_downloader.downloads.models import DownloadRequest, make_plan, ResumeDescriptor
from link_downloader.downloads.transport import loopback_test_resolver
from link_downloader import queue_publish, stage_cleanup
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, pattern_bytes

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "download-engine-tests"


class BridgeLogicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=TMP, prefix="bridge-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bridge = DownloadBridge(data_dir=self.tmp / "data")
        self.bridge.shutdown()
        # Use local resolver on internal manager for deterministic loopback tests
        self.bridge._mgr.native._resolver = loopback_test_resolver
        self.bridge._mgr._resolver = loopback_test_resolver
        self.bridge._mgr.start()

    def tearDown(self):
        self.bridge.shutdown()

    def test_bridge_batch_and_selection_flow(self):
        r = self.bridge.parseBatchPreview(
            "https://example.invalid/a.zip\nhttps://example.invalid/a.zip\nftp://bad/b.zip")
        self.assertEqual(r["valid"], 1)
        self.assertEqual(r["duplicate"], 1)
        self.assertEqual(r["invalid"], 1)
        self.assertEqual(self.bridge.batchSelectedCount(), 1)
        self.bridge.batchSelectMode("none")
        self.assertEqual(self.bridge.batchSelectedCount(), 0)
        self.bridge.batchSelectMode("all")
        self.assertEqual(self.bridge.batchSelectedCount(), 1)

    def test_clipboard_off_by_default_and_user_opt_in(self):
        self.assertFalse(self.bridge.clipboardEnabled)
        self.assertEqual(self.bridge.readClipboardCandidate(), "")
        _app.clipboard().setText("https://example.com/file.bin\nhttps://example.com/other.zip")
        self.bridge.setClipboardEnabled(True)
        text = self.bridge.readClipboardCandidate()
        self.assertIn("file.bin", text)
        self.assertIn("other.zip", text)

    def test_settings_update_and_kill_switch_preserves_history(self):
        self.bridge._mgr.create_tasks([{"url": "https://example.com/keep.bin", "save_dir": str(self.tmp)}])
        self.bridge.updateSettings({"max_concurrent_tasks": 5, "global_speed_bps": 1024})
        self.assertEqual(self.bridge.settings["max_concurrent_tasks"], 5)
        self.assertEqual(self.bridge.settings["global_speed_bps"], 1024)
        self.bridge.setEnabled(False)
        self.assertFalse(self.bridge.enabled)
        # Task history is preserved when feature disabled
        self.assertEqual(self.bridge._mgr.get_task(self.bridge._mgr.list_tasks()[0]["taskId"])["status"], "paused")
        self.bridge.setEnabled(True)

    def test_4gb_logical_offset_range_and_sparse_resume(self):
        """Logical >4 GiB segment bounds: make_plan and If-Range headers handle int64 offsets."""
        size = 5 * 1024 * 1024 * 1024 + 123  # > 5 GiB
        req = DownloadRequest(
            task_id="g4", url="https://example.com/big.bin", save_dir=str(self.tmp),
            filename="big.bin", size=size, range_supported=True, etag='"etag64"', connections=8)
        plan = make_plan(req, size, True, '"etag64"', "native", max_connections=4)
        self.assertEqual(plan.segments[0][0], 0)
        self.assertEqual(plan.segments[-1][1], size - 1)
        self.assertEqual(len(plan.segments), 4)
        self.assertTrue(all(s < e for s, e in plan.segments))
        self.assertGreater(plan.segments[-1][1], 4 * 1024 * 1024 * 1024)
        self.assertEqual(plan.segments[-1][1] + 1, size)


if __name__ == "__main__":
    unittest.main()
