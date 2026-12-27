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
        fail("auth", "connection reset: HTTP 401")
        controller.toggleNetworkRetry("video:auth")
        self.assertFalse(controller._network_retries.plans)
        fail("net", "HTTP 503")
        self.assertTrue(model.get_task("video:net")["canAutoRetry"])
        self.assertEqual(model.batchCounts["retry"], 1)
        controller.queueBatch("retry")
        self.assertEqual(queue.tasks["net"]["status"], "queued")
        for tid in ("disk", "auth"):
            self.assertEqual(queue.tasks[tid]["status"], "failed")
            self.assertFalse(model.get_task("video:" + tid)["canAutoRetry"])
