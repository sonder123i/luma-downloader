"""C2: a staging folder that could not be removed stays safely recoverable.

The cleanup failure is kept as a structured record (folder, owner token and
the save directory it must sit in), not only as error text.  Removal is
limited to that exact folder after its owner token matches again; links,
junctions, user files, active tasks and resume checkpoints are never touched.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from link_downloader import stage_cleanup
from link_downloader.download_job import DownloadJob
from link_downloader.video_queue import VideoQueue


class FakeWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0

    def start(self, operation, url, **kwargs):
        self.starts.append((operation, url, kwargs))

    def cancel(self):
        self.cancels += 1
        self.completed.emit({"kind": "cancelled"})


class StageCleanupUnitTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-c2-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.save = self.root / "downloads"
        self.save.mkdir()

    def stage(self, folder=None):
        folder = folder or self.save
        stage, token = stage_cleanup.create_stage(folder)
        (stage / "part.bin").write_bytes(b"partial")
        return stage, token

    def test_owner_token_required_and_user_file_protected(self):
        stage, token = self.stage()
        # Wrong token or a missing/garbled owner record refuses, leaving all.
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(stage, "0" * 32, parent=self.save)
        self.assertTrue((stage / "part.bin").exists())
        owner = stage.parent / (stage.name + ".owner")
        original = owner.read_bytes()
        owner.write_bytes(b"not-our-token")
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(stage, token, parent=self.save)
        self.assertTrue((stage / "part.bin").exists())
        owner.unlink()
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(stage, token, parent=self.save)
        self.assertTrue((stage / "part.bin").exists())
        # Restoring the owner record lets the verified removal succeed.
        owner.write_bytes(original)
        self.assertTrue(stage_cleanup.remove_stage(stage, token, parent=self.save))
        self.assertFalse(stage.exists())
        self.assertFalse(owner.exists())

    def test_arbitrary_directory_and_similar_names_are_refused(self):
        user = self.save / "user-folder"
        user.mkdir()
        (user / "keep.txt").write_text("keep", encoding="utf-8")
        for name in (".link-download-", ".link-download-abc", ".link-download-abc/../user-folder",
                     "user-folder", "link-download-abc123"):
            with self.subTest(name=name):
                with self.assertRaises(stage_cleanup.CleanupRefused):
                    stage_cleanup.remove_stage(str(self.save / name), "0" * 32, parent=self.save)
        # An existing folder whose name looks like a stage but has no owner
        # record is still not ours and stays untouched.
        lookalike = self.save / ".link-download-abc123extra"
        lookalike.mkdir()
        (lookalike / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(lookalike, "0" * 32, parent=self.save)
        self.assertTrue((lookalike / "keep.txt").exists())
        # A real staging folder in another directory is not ours for this task.
        other = self.root / "elsewhere"
        other.mkdir()
        foreign, token = self.stage(other)
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(foreign, token, parent=self.save)
        self.assertTrue((foreign / "part.bin").exists())
        self.assertEqual((user / "keep.txt").read_text(encoding="utf-8"), "keep")
        # No prefix batch deletion: a look-alike sibling without ownership stays.
        sibling = self.save / ".link-download-sibling"
        sibling.mkdir()
        (sibling / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(sibling, token, parent=self.save)
        self.assertTrue((sibling / "keep.txt").exists())

    def test_links_and_junctions_inside_are_never_followed(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        stage, token = self.stage()
        try:
            os.symlink(outside, stage / "linked", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is not available")
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(stage, token, parent=self.save)
        self.assertTrue((outside / "keep.txt").exists())
        self.assertTrue((stage / "part.bin").exists())

        junction_stage, junction_token = self.stage()
        try:
            import _winapi
            _winapi.CreateJunction(str(outside), str(junction_stage / "junction"))
        except (ImportError, OSError, AttributeError):
            self.skipTest("junctions are not available")
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(junction_stage, junction_token, parent=self.save)
        self.assertTrue((outside / "keep.txt").exists())
        self.assertTrue((junction_stage / "part.bin").exists())
        os.unlink(junction_stage / "junction")

    def test_stage_itself_as_link_is_refused(self):
        outside = self.root / "outside-link-target"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        link = self.save / ".link-download-linked01"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is not available")
        with self.assertRaises(stage_cleanup.CleanupRefused):
            stage_cleanup.remove_stage(link, "a" * 32, parent=self.save)
        self.assertTrue((outside / "keep.txt").exists())

    def test_missing_stage_is_already_clean(self):
        stage, token = self.stage()
        self.assertTrue(stage_cleanup.remove_stage(stage, token, parent=self.save))
        self.assertTrue(stage_cleanup.remove_stage(stage, token, parent=self.save))
        self.assertFalse(stage.exists())

    def test_resume_checkpoints_are_not_touched(self):
        checkpoint = self.save / (".link-resume-" + "b" * 32 + ".part")
        checkpoint.write_bytes(b"resume")
        dash = self.save / ".link-dash-task-seg.part"
        dash.write_bytes(b"dash")
        stage, token = self.stage()
        self.assertTrue(stage_cleanup.remove_stage(stage, token, parent=self.save))
        self.assertEqual(checkpoint.read_bytes(), b"resume")
        self.assertEqual(dash.read_bytes(), b"dash")


class QueueCleanupRecordTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-c2q-")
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
        self.url = "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"

    def close(self):
        self.queue.shutdown()
        self.queue.lock.unlock()
        self.queue.deleteLater()
        self.app.processEvents()

    def start_task(self, name="样片.mp4"):
        task = self.queue.enqueue(url=self.url, name=name, directory=str(self.save), height=720)
        self.assertIsNotNone(task, self.queue.error)
        self.queue.start_next()
        return task

    def test_cleanup_failure_keeps_record_hint_and_file(self):
        task = self.start_task()
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "leftover.bin").write_bytes(b"x")
        record = {"path": str(stage), "token": token, "dir": str(self.save)}
        published = self.save / "样片.mp4"
        published.write_bytes(b"done")
        # The folder is held during the automatic cleanup attempt: the
        # record must survive until the manual recovery below.
        with mock.patch.object(stage_cleanup, "remove_stage",
                               side_effect=OSError("synthetic occupation")):
            self.queue.finished({"kind": "result", "path": str(published),
                                 "cleanup_path": str(stage), "cleanup": record}, task["id"])
        saved = self.queue.tasks[task["id"]]
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(saved["cleanup"], record)
        self.assertIn("临时文件夹未能清理", saved["error"])
        self.assertIn(str(stage), saved["error"])
        self.assertEqual(saved["filePath"], str(published))
        persisted = json.loads(self.queue.path.read_text(encoding="utf-8"))["tasks"]
        self.assertEqual(persisted[0]["cleanup"], record)
        self.assertTrue((stage / "leftover.bin").exists())
        self.assertTrue(published.exists())

        # Recovery removes only the verified folder and clears the record.
        self.assertEqual(self.queue.recover_cleanup(task["id"]), {task["id"]})
        saved = self.queue.tasks[task["id"]]
        self.assertNotIn("cleanup", saved)
        self.assertNotIn("error", saved)
        self.assertFalse(stage.exists())
        self.assertTrue(published.exists())
        self.assertEqual(self.queue.recover_cleanup(task["id"]), set())

    def test_restart_retries_recorded_cleanup_without_touching_others(self):
        task = self.start_task()
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "leftover.bin").write_bytes(b"x")
        record = {"path": str(stage), "token": token, "dir": str(self.save)}
        with mock.patch.object(stage_cleanup, "remove_stage",
                               side_effect=OSError("synthetic occupation")):
            self.queue.finished({"kind": "error", "text": "网络失败",
                                 "cleanup_path": str(stage), "cleanup": record}, task["id"])
        saved = self.queue.tasks[task["id"]]
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(saved["error"], "网络失败 临时文件夹未能清理：" + str(stage))
        self.queue.shutdown()
        self.queue.lock.unlock()

        # A look-alike user file next to the stage stays untouched.
        user = self.save / ".link-download-userfile"
        user.mkdir()
        (user / "keep.txt").write_text("keep", encoding="utf-8")
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            self.assertFalse(stage.exists())
            self.assertNotIn("cleanup", reopened.tasks[task["id"]])
            self.assertEqual(reopened.tasks[task["id"]]["error"], "网络失败")
            self.assertEqual((user / "keep.txt").read_text(encoding="utf-8"), "keep")
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_restart_keeps_record_when_owner_no_longer_matches(self):
        task = self.start_task()
        stage, token = stage_cleanup.create_stage(self.save)
        (stage / "leftover.bin").write_bytes(b"x")
        record = {"path": str(stage), "token": token, "dir": str(self.save)}
        with mock.patch.object(stage_cleanup, "remove_stage",
                               side_effect=OSError("synthetic occupation")):
            self.queue.finished({"kind": "error", "text": "网络失败",
                                 "cleanup_path": str(stage), "cleanup": record}, task["id"])
        self.queue.shutdown()
        self.queue.lock.unlock()
        # Someone replaced the folder contents or the owner record.
        (stage.parent / (stage.name + ".owner")).write_bytes(b"tampered")
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            self.assertEqual(reopened.tasks[task["id"]]["cleanup"], record)
            self.assertTrue((stage / "leftover.bin").exists())
            self.assertEqual(reopened.recover_cleanup(task["id"]), set())
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_active_task_record_and_invalid_records_are_never_removed(self):
        task = self.start_task()
        stage, token = stage_cleanup.create_stage(self.save)
        good = {"path": str(stage), "token": token, "dir": str(self.save)}
        # A running task must not have its folder removed by recovery.
        self.queue.tasks[task["id"]]["cleanup"] = good
        self.assertEqual(self.queue.recover_cleanup(task["id"]), set())
        self.assertTrue(stage.exists())
        self.queue.tasks[task["id"]].pop("cleanup")

        # Invalid records are rejected on load and never act on a path.
        self.queue.shutdown()
        self.queue.lock.unlock()
        payload = {"tasks": [dict(task, status="failed", error="x",
                                  cleanup={"path": str(self.save / "user-folder"), "token": token,
                                           "dir": str(self.save)})]}
        self.queue.path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        user = self.save / "user-folder"
        user.mkdir()
        (user / "keep.txt").write_text("keep", encoding="utf-8")
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            self.assertTrue(reopened.writable)
            self.assertNotIn("cleanup", reopened.tasks[task["id"]])
            self.assertEqual((user / "keep.txt").read_text(encoding="utf-8"), "keep")
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_cleanup_never_blocks_completion_or_removes_published_file(self):
        task = self.start_task()
        stage, token = stage_cleanup.create_stage(self.save)
        published = self.save / "样片.mp4"
        published.write_bytes(b"published")
        record = {"path": str(stage), "token": token, "dir": str(self.save)}
        with mock.patch.object(stage_cleanup, "remove_stage",
                               side_effect=OSError("synthetic occupation")):
            self.queue.finished({"kind": "result", "path": str(published),
                                 "cleanup_path": str(stage), "cleanup": record}, task["id"])
        saved = self.queue.tasks[task["id"]]
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(saved["fileStamp"], [len(b"published"), published.stat().st_mtime_ns])
        self.assertEqual(self.queue.recover_cleanup(), {task["id"]})
        self.assertEqual(published.read_bytes(), b"published")
        self.assertNotIn("cleanup", self.queue.tasks[task["id"]])


class JobStageCleanupTest(unittest.TestCase):
    """The job creates a stamped stage and reports a record when removal fails."""

    def test_created_stage_is_owned_and_removed_after_finish(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-c2j-") as td:
            folder = Path(td)
            job = DownloadJob()
            job.stage, job.stage_token = stage_cleanup.create_stage(folder)
            job.stage_parent = folder
            (job.stage / "a.mp4").write_bytes(b"x")
            owner = folder / (job.stage.name + ".owner")
            self.assertTrue(owner.is_file())
            outcome = {"kind": "error", "text": "cut"}
            job.finish(outcome, retries=0)
            self.assertFalse(job.stage)
            self.assertFalse(list(folder.glob(".link-download-*")))
            self.assertEqual(list(folder.iterdir()), [])

    def test_failed_removal_reports_structured_record(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-c2j-") as td:
            folder = Path(td)
            job = DownloadJob()
            stage, token = stage_cleanup.create_stage(folder)
            (stage / "a.mp4").write_bytes(b"x")
            job.stage, job.stage_token, job.stage_parent = stage, token, folder
            outcome = {"kind": "result", "path": str(folder / "a.mp4")}
            with mock.patch.object(stage_cleanup, "remove_stage",
                                   side_effect=stage_cleanup.CleanupRefused("busy")):
                job.finish(outcome, retries=0)
            self.assertEqual(outcome["cleanup_path"], str(stage))
            self.assertEqual(outcome["cleanup"],
                             {"path": str(stage), "token": token, "dir": str(folder)})
            self.assertTrue(stage.exists())


if __name__ == "__main__":
    unittest.main()
