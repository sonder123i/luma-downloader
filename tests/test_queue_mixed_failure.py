"""Offline queue recovery with mixed transient and actionable errors."""
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from link_downloader.failure_help import classify
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.network_retry import eligible


class MixedFailureTests(unittest.TestCase):
    def test_manual_failures_take_priority(self):
        for error, category in (
            ("HTTP 503: no space left on device", "存储空间"),
            ("permission denied after timeout", "写入受限"),
            ("connection reset: HTTP 401", "登录或权限"),
            ("HTTP 503: unauthorized", "登录或权限"),
        ):
            with self.subTest(error=error):
                task = dict(status="failed", provider="video", error=error)
                self.assertEqual(classify(task)[0], category)
                self.assertFalse(eligible(task))

    def test_native_errors_and_http_error_form(self):
        for error, expected in (
            ("[WinError 112] 磁盘空间不足。", "存储空间"),
            ("[WinError 39] timeout", "存储空间"),
            ("[Errno 28] timeout", "存储空间"),
            ("[WinError 5] 拒绝访问。", "写入受限"),
            ("[WinError 32] connection reset", "文件占用"),
            ("[WinError 33] timeout", "文件占用"),
            ("HTTP Error 401: timeout", "登录或权限"),
            ("HTTP Error 404: connection reset", "资源不存在"),
            ("HTTP Error 410: timeout", "资源失效"),
            ("HTTP Error 429: timeout", "请求受限"),
            ("HTTP Error 503: service unavailable", "网络连接"),
            ("[WinError 10054] connection reset", "网络连接"),
            ("[WinError 50] timeout", "网络连接"),
        ):
            with self.subTest(error=error):
                task = dict(status="failed", provider="video", error=error)
                self.assertEqual(classify(task)[0], expected)
                self.assertEqual(eligible(task), expected == "网络连接")

    def test_pan_write_failure_beats_timeout(self):
        task = dict(status="failed", provider="quark", error={"message": "permission denied: timeout"})
        self.assertEqual(classify(task)[0], "写入受限")

    def test_recovery_actions_and_batch_selection(self):
        self.app = QApplication.instance() or QApplication([])
        td = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / ".tmp")
        self.addCleanup(td.cleanup)
        controller = RealStageController(data_dir=Path(td.name), start_engine=False, enable_preview_jobs=False)
        self.addCleanup(controller.shutdown)
        controller.navigate("queue")
        model = controller.downloadQueueModel
        queue = controller._video_queue

        def fail(tid, error):
            self.assertTrue(queue.commit_task(dict(
                id=tid, status="failed", provider="video", name=tid + ".mp4",
                url="https://example.invalid/" + tid, percent=0, saveDir=td.name,
                error=error, height=None)))

        fail("disk", "HTTP 503")
        controller.toggleNetworkRetry("video:disk")
        self.assertTrue(controller._network_retries.timer.isActive())
        fail("disk", "HTTP 503: no space left on device")
        self.assertFalse(controller._network_retries.timer.isActive())
        self.assertEqual(model.get_task("video:disk")["recoveryAction"], "directory")
        fail("locked", "HTTP 503")
        controller.toggleNetworkRetry("video:locked")
        self.assertTrue(controller._network_retries.timer.isActive())
        fail("locked", "[WinError 32] timeout: private-fixture.mp4")
        self.assertFalse(controller._network_retries.timer.isActive())
        locked = model.get_task("video:locked")
        self.assertEqual(locked["recoveryAction"], "manual")
        self.assertNotIn("private-fixture", locked["diagnosticText"] + locked["errorHint"])
        fail("full", "[WinError 112] timeout")
        self.assertEqual(model.get_task("video:full")["recoveryAction"], "directory")
        fail("gone", "HTTP Error 410: timeout")
        fail("auth", "connection reset: HTTP 401")
        controller.toggleNetworkRetry("video:auth")
        self.assertFalse(controller._network_retries.plans)
        fail("net", "HTTP 503")
        self.assertTrue(model.get_task("video:net")["canAutoRetry"])
        self.assertEqual(model.batchCounts["retry"], 1)
        controller.queueBatch("retry")
        self.assertEqual(queue.tasks["net"]["status"], "queued")
        for tid in ("disk", "auth", "locked", "full", "gone"):
            self.assertEqual(queue.tasks[tid]["status"], "failed")
            self.assertFalse(model.get_task("video:" + tid)["canAutoRetry"])
