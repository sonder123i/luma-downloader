"""C1: completion/history are visible only after the final atomic commit.

The staged product is published only after a pending-publish record is saved;
a failed final write keeps a blocking pending state, never re-downloads, and
reconciles on load or user retry only when the recorded file identity matches.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QObject, QProcess, Signal
from PySide6.QtWidgets import QApplication

from link_downloader import queue_publish, stage_cleanup
from link_downloader.download_job import DownloadJob
from link_downloader.history_bridge import HistoryBridge
from link_downloader.video_queue import VideoQueue

BV = "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"


class FakeWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.before_publish = None

    def start(self, operation, url, **kwargs):
        self.starts.append((operation, url, kwargs))

    def start_video(self, url, **kwargs):
        self.starts.append(("download", url, kwargs))

    def cancel(self):
        pass


class CompletionCommitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-c1-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.save = self.root / "downloads"
        self.save.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.worker = FakeWorker()
        self.queue = VideoQueue(self.data, worker=self.worker)
        self.queue.schedule = mock.MagicMock()
        self.addCleanup(self.close)
        self.history = HistoryBridge(self.data / "history.sqlite3")
        self.addCleanup(self.history.close)
        self.changed = []
        self.queue.changed.connect(self.changed.append)
        self.queue.changed.connect(lambda task: self.history.observe(task, "video"))

    def close(self):
        self.queue.shutdown()
        self.queue.lock.unlock()
        self.queue.deleteLater()
        self.app.processEvents()

    def start(self, url=BV):
        task = self.queue.enqueue(url=url, name="样片", directory=str(self.save), height=720)
        self.assertIsNotNone(task, self.queue.error)
        hid = self.history.record_parsed("video", url, "样片")
        self.assertTrue(self.history.bind(hid, task["id"]))
        self.queue.start_next()
        self.worker.starts.clear()
        return task

    def completed_history(self):
        return [entry for entry in self.history.search() if entry.files]

    def test_publish_record_is_written_before_publication(self):
        task = self.start()
        binding = self.queue.tasks[task["id"]]["stage"]
        stage, token = stage_cleanup.reserve_stage(self.save, binding["name"], binding["token"])
        (stage / "a.mp4").write_bytes(b"video")
        candidate = {
            "name": "样片.mp4", "stage": str(stage), "stageToken": token,
            "source": "a.mp4", "identity": queue_publish.file_identity(stage / "a.mp4"),
            "media": {"height": 720, "codec": "h264", "fps": 24},
        }
        hook = self.queue._publish_hook(task["id"])
        self.assertTrue(hook(candidate))
        saved = self.queue.tasks[task["id"]]
        self.assertEqual(saved["pendingPublish"], queue_publish.build_record(task["id"], candidate))
        self.assertNotIn("already_pending", json.dumps(self.queue.tasks))

    def test_pre_write_failure_keeps_stage_and_blocks_completion(self):
        task = self.start()
        published = self.save / "样片.mp4"
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "a.mp4").write_bytes(b"video")
        # Simulate the job's deferred publish: nothing is moved, error emitted.
        self.queue.finished({"kind": "error", "text": "无法写入待发布记录，已保留暂存成品，请重试。",
                             "preserve_stage": True}, task["id"])
        saved = self.queue.tasks[task["id"]]
        self.assertEqual(saved["status"], "paused")
        self.assertNotIn("completed", [t["status"] for t in self.changed])
        self.assertEqual(self.completed_history(), [])
        self.assertEqual(self.worker.starts, [])
        self.assertTrue((stage / "a.mp4").exists())
        self.assertFalse(published.exists())

    def test_final_write_failure_blocks_completion_and_retries_commit_only(self):
        task = self.start()
        published = self.save / "样片.mp4"
        published.write_bytes(b"video")
        with mock.patch.object(self.queue, "save", side_effect=OSError("disk full")):
            self.queue.finished({"kind": "result", "path": str(published)}, task["id"])
        saved = self.queue.tasks[task["id"]]
        self.assertEqual(saved["status"], "paused")
        self.assertIn("未能写入", saved["error"])
        self.assertNotIn("completed", [t["status"] for t in self.changed])
        self.assertEqual(self.completed_history(), [])
        self.assertEqual(self.worker.starts, [])
        self.assertIn(task["id"], self.queue.pending_completion)
        # Recovery only commits the record; no worker is started.
        self.queue._retry_publish_commit(task["id"])
        done = self.queue.tasks[task["id"]]
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["filePath"], str(published))
        self.assertEqual(len(self.completed_history()), 1)
        self.assertEqual(self.worker.starts, [])
        self.assertEqual([t["status"] for t in self.changed].count("completed"), 1)

    def test_restart_reconciles_recorded_publish_without_redownload(self):
        task = self.start()
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "a.mp4").write_bytes(b"video")
        record = queue_publish.build_record(task["id"], {
            "name": "样片.mp4", "stage": str(stage), "stageToken": token,
            "source": "a.mp4", "identity": queue_publish.file_identity(stage / "a.mp4"),
            "media": {"height": 720, "codec": "h264", "fps": 24},
        })
        self.assertTrue(self.queue.commit_task(dict(self.queue.tasks[task["id"]], pendingPublish=record)))
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        reopened.changed.connect(lambda t: self.history.observe(t, "video"))
        for t in reopened.tasks.values():
            self.history.observe(t, "video")
        try:
            done = reopened.tasks[task["id"]]
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["filePath"], str(self.save / "样片.mp4"))
            self.assertNotIn("pendingPublish", done)
            self.assertEqual(len(self.completed_history()), 1)
            self.assertEqual(reopened.worker.starts, [])
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_restart_conflict_uses_next_candidate_and_keeps_user_file(self):
        task = self.start()
        user = self.save / "样片.mp4"
        user.write_bytes(b"user-file")
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "a.mp4").write_bytes(b"video")
        record = queue_publish.build_record(task["id"], {
            "name": "样片.mp4", "stage": str(stage), "stageToken": token,
            "source": "a.mp4", "identity": queue_publish.file_identity(stage / "a.mp4"),
        })
        self.assertTrue(self.queue.commit_task(dict(self.queue.tasks[task["id"]], pendingPublish=record)))
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            done = reopened.tasks[task["id"]]
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["filePath"], str(self.save / "样片 (2).mp4"))
            self.assertEqual(user.read_bytes(), b"user-file")
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_replaced_file_is_never_claimed(self):
        task = self.start()
        replaced = self.save / "样片.mp4"
        replaced.write_bytes(b"someone-else")
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "a.mp4").write_bytes(b"video")
        record = queue_publish.build_record(task["id"], {
            "name": "样片.mp4", "stage": str(stage), "stageToken": token,
            "source": "a.mp4", "identity": queue_publish.file_identity(stage / "a.mp4"),
        })
        self.assertTrue(self.queue.commit_task(dict(self.queue.tasks[task["id"]], pendingPublish=record)))
        # Remove the staged source so there is no way to publish our product.
        (stage / "a.mp4").unlink()
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            stuck = reopened.tasks[task["id"]]
            self.assertIn("pendingPublish", stuck)
            self.assertNotIn(stuck["status"], {"completed", "queued"})
            self.assertEqual(replaced.read_bytes(), b"someone-else")
            self.assertEqual(self.completed_history(), [])
        finally:
            reopened.shutdown()
            reopened.lock.unlock()


class LargeIdentityTest(unittest.TestCase):
    """Windows NTFS st_ino can exceed a signed 64-bit value."""

    INO = 12858023430504577109  # > 2**63 - 1

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-c1big-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.save = self.root / "downloads"
        self.save.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.queue = VideoQueue(self.data, worker=FakeWorker())
        self.queue.schedule = mock.MagicMock()
        self.addCleanup(self.close)
        self.changed = []
        self.queue.changed.connect(self.changed.append)
        self.task = self.queue.enqueue(url=BV, name="样片", directory=str(self.save), height=720)
        self.assertIsNotNone(self.task)

    def close(self):
        self.queue.shutdown()
        self.queue.lock.unlock()
        self.queue.deleteLater()
        self.app.processEvents()

    def record(self, ino):
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "a.mp4").write_bytes(b"video")
        return queue_publish.build_record(self.task["id"], {
            "name": "样片.mp4", "stage": str(stage), "stageToken": token,
            "source": "a.mp4",
            "identity": {"dev": 1, "ino": ino, "size": 5, "mtimeNs": 123456789012345678},
        })

    def test_large_identity_survives_emit_and_restart(self):
        record = self.record(self.INO)
        self.assertEqual(record["ino"], str(self.INO), "no truncation or float conversion")
        # commit emits through Qt; a raw int would raise OverflowError here.
        self.assertTrue(self.queue.commit_task(dict(self.queue.tasks[self.task["id"]], pendingPublish=record)))
        self.assertEqual(self.changed[-1]["status"], "queued")
        self.assertNotIn("pendingPublish", self.changed[-1], "internal recovery data stays off the Qt boundary")
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            self.assertEqual(reopened.tasks[self.task["id"]]["pendingPublish"]["ino"], str(self.INO))
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_near_identity_is_not_claimed(self):
        record = self.record(self.INO)
        # The real staged file has a small ino; the recorded huge value cannot match.
        self.assertFalse(queue_publish.matches_identity(self.save / record["stage"] / "a.mp4", record))
        record2 = dict(record, ino=self.INO - 1)
        self.assertTrue(queue_publish.valid_record(record2))

    def test_legacy_integer_identity_is_still_accepted(self):
        record = self.record(42)
        self.assertEqual(record["ino"], 42)
        self.assertTrue(queue_publish.valid_record(dict(record, ino=42)))
        self.assertFalse(queue_publish.valid_record(dict(record, ino=-1)))



class PrePublishFailureRecoveryTest(unittest.TestCase):
    """Pre-publish write failure keeps a persistent, relocatable stage binding."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-c1r-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.save = self.root / "downloads"
        self.save.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.worker = FakeWorker()
        self.queue = VideoQueue(self.data, worker=self.worker)
        self.queue.schedule = mock.MagicMock()
        self.addCleanup(self.close)
        self.history = HistoryBridge(self.data / "history.sqlite3")
        self.addCleanup(self.history.close)
        self.changed = []
        self.queue.changed.connect(self.changed.append)
        self.queue.changed.connect(lambda task: self.history.observe(task, "video"))
        self.task = self.queue.enqueue(url=BV, name="样片", directory=str(self.save), height=720)
        self.assertIsNotNone(self.task, self.queue.error)
        hid = self.history.record_parsed("video", BV, "样片")
        self.assertTrue(self.history.bind(hid, self.task["id"]))
        self.queue.start_next()
        self.worker.starts.clear()

    def close(self):
        self.queue.shutdown()
        self.queue.lock.unlock()
        self.queue.deleteLater()
        self.app.processEvents()

    def completed_history(self):
        return [entry for entry in self.history.search() if entry.files]

    def fail_before_publish(self, with_ready=True, content=b"video"):
        binding = self.queue.tasks[self.task["id"]]["stage"]
        stage, token = stage_cleanup.reserve_stage(self.save, binding["name"], binding["token"])
        (stage / "a.mp4").write_bytes(content)
        if with_ready:
            ready = {"taskId": self.task["id"], "stageToken": token,
                     "filename": "a.mp4", "candidate": "样片.mp4",
                     "identity": queue_publish.file_identity(stage / "a.mp4")}
            stage_cleanup.write_ready(stage, ready)
        self.queue.finished({"kind": "error", "text": "无法写入待发布记录，已保留暂存成品，请重试。",
                             "preserve_stage": True}, self.task["id"])
        return stage, token

    def test_prewrite_failure_keeps_binding_and_retry_publishes_without_network(self):
        stage, token = self.fail_before_publish()
        saved = self.queue.tasks[self.task["id"]]
        self.assertEqual(saved["status"], "paused")
        self.assertEqual(saved["stage"], {"name": stage.name, "token": token})
        self.assertTrue(saved.get("stageHold"))
        # Restart: no worker request, the binding is recovered from the task.
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        reopened.changed.connect(lambda t: self.history.observe(t, "video"))
        for item in reopened.tasks.values():
            self.history.observe(item, "video")
        try:
            done = reopened.tasks[self.task["id"]]
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["filePath"], str(self.save / "样片.mp4"))
            self.assertEqual((self.save / "样片.mp4").read_bytes(), b"video")
            self.assertEqual(reopened.worker.starts, [])
            self.assertFalse(stage.exists())
            self.assertEqual(len(self.completed_history()), 1)
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_user_retry_after_restart_publishes_once(self):
        self.fail_before_publish()
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        reopened.changed.connect(lambda t: self.history.observe(t, "video"))
        for item in reopened.tasks.values():
            self.history.observe(item, "video")
        try:
            reopened.retry(self.task["id"])
            reopened.start_next()
            self.assertEqual(sorted(p.name for p in self.save.iterdir()), ["样片.mp4"])
            self.assertEqual(reopened.worker.starts, [])
            self.assertEqual(len(self.completed_history()), 1)
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_conflict_gets_next_numbered_name_once(self):
        user = self.save / "样片.mp4"
        user.write_bytes(b"user-file")
        self.fail_before_publish(with_ready=True)
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        reopened.changed.connect(lambda t: self.history.observe(t, "video"))
        for item in reopened.tasks.values():
            self.history.observe(item, "video")
        try:
            done = reopened.tasks[self.task["id"]]
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["filePath"], str(self.save / "样片 (2).mp4"))
            self.assertEqual(user.read_bytes(), b"user-file")
            self.assertEqual((self.save / "样片 (2).mp4").read_bytes(), b"video")
            self.assertEqual(sorted(p.name for p in self.save.iterdir()),
                             ["样片 (2).mp4", "样片.mp4"])
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_process_loss_during_merge_preserves_streams_without_completion(self):
        tid = self.task["id"]
        binding = self.queue.tasks[tid]["stage"]
        stage, _ = stage_cleanup.reserve_stage(self.save, binding["name"], binding["token"])
        streams = {"clip.f80.mp4": b"video", "clip.f30280.m4a": b"audio",
                   "clip.temp.mp4": b"ftyp...mdat"}
        for name, data in streams.items():
            (stage / name).write_bytes(data)
        # Snapshot before shutdown can persist a graceful pause.
        path = self.data / "video-tasks.json"
        snapshot = path.read_bytes()
        self.assertEqual(json.loads(snapshot)["tasks"][0]["status"], "running")
        self.queue.shutdown()
        self.queue.lock.unlock()
        path.write_bytes(snapshot)
        reopened = VideoQueue(self.data, worker=FakeWorker())
        try:
            task = reopened.tasks[tid]
            self.assertEqual(task["status"], "paused")
            self.assertEqual(task["stage"], binding)
            self.assertNotIn("pendingPublish", task)
            reopened.start_next()
            self.assertEqual(reopened.worker.starts, [])
            self.assertEqual(self.completed_history(), [])
            for name, data in streams.items():
                self.assertEqual((stage / name).read_bytes(), data)
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_missing_ready_record_keeps_pointer_for_review(self):
        stage, token = self.fail_before_publish(with_ready=False)
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            stuck = reopened.tasks[self.task["id"]]
            self.assertEqual(stuck["status"], "paused")
            self.assertIn("人工核查", stuck["error"])
            self.assertEqual(stuck["stage"], {"name": stage.name, "token": token})
            self.assertTrue((stage / "a.mp4").exists())
            self.assertFalse((self.save / "样片.mp4").exists())
            reopened.retry(self.task["id"])
            reopened.start_next()
            self.assertEqual(reopened.worker.starts, [])
            self.assertTrue((stage / "a.mp4").exists())
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_hook_save_failure_leaves_ready_record_and_recovers(self):
        binding = self.queue.tasks[self.task["id"]]["stage"]
        stage, token = stage_cleanup.reserve_stage(self.save, binding["name"], binding["token"])
        (stage / "a.mp4").write_bytes(b"video")
        candidate = {
            "name": "样片.mp4", "stage": str(stage), "stageToken": token,
            "source": "a.mp4", "identity": queue_publish.file_identity(stage / "a.mp4"),
        }
        hook = self.queue._publish_hook(self.task["id"])
        with mock.patch.object(self.queue, "save", side_effect=OSError("disk full")):
            self.assertFalse(hook(candidate))
        self.assertNotIn("pendingPublish", self.queue.tasks[self.task["id"]])
        ready = stage_cleanup.read_ready(stage, self.task["id"], token)
        self.assertIsNotNone(ready, "ready record is written before the queue intent")
        self.assertEqual(ready["candidate"], "样片.mp4")
        self.queue.finished({"kind": "error", "text": "cannot save", "preserve_stage": True},
                            self.task["id"])
        self.assertEqual(self.queue.tasks[self.task["id"]]["status"], "paused")
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        reopened.changed.connect(lambda t: self.history.observe(t, "video"))
        for item in reopened.tasks.values():
            self.history.observe(item, "video")
        try:
            done = reopened.tasks[self.task["id"]]
            self.assertEqual(done["status"], "completed")
            self.assertEqual((self.save / "样片.mp4").read_bytes(), b"video")
            self.assertEqual(reopened.worker.starts, [])
            self.assertEqual(len(self.completed_history()), 1)
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_ordinary_cancel_clears_binding(self):
        self.queue.finished({"kind": "cancelled"}, self.task["id"])
        saved = self.queue.tasks[self.task["id"]]
        self.assertEqual(saved["status"], "cancelled")
        self.assertNotIn("stage", saved)

    def test_cleanup_never_removes_bound_stage(self):
        stage, token = self.fail_before_publish()
        self.assertTrue(stage.exists())
        record = {"path": str(stage), "token": token, "dir": str(self.save)}
        self.queue.tasks[self.task["id"]]["cleanup"] = record
        self.assertEqual(self.queue.recover_cleanup(self.task["id"]), set())
        self.assertTrue((stage / "a.mp4").exists())

class JobPublishDeferredTest(unittest.TestCase):
    def test_hook_failure_defers_publish_and_keeps_stage(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-c1j-") as td:
            folder = Path(td)
            stage, token = stage_cleanup.create_stage(folder)
            (stage / "a.mp4").write_bytes(b"video")
            job = DownloadJob()
            job.stage, job.stage_token, job.stage_parent = stage, token, folder
            job.outcome = {"kind": "result", "filename": "a.mp4"}
            job.before_publish = lambda candidate: False
            job.buffer = b""
            job.cancelled = False
            captured = []
            job.completed.connect(captured.append)
            with mock.patch.object(job.process, "readAllStandardOutput", return_value=b""):
                job.process_finished(0, QProcess.ExitStatus.NormalExit)
            outcome = captured[0]
            self.assertTrue(outcome.get("preserve_stage"))
            self.assertEqual(outcome["kind"], "error")
            self.assertTrue((stage / "a.mp4").exists())
            self.assertFalse((folder / "a.mp4").exists())


if __name__ == "__main__":
    unittest.main()
