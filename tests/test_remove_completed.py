"""Offline tests for removing a completed local queue row (task C17-T).

Uses the same temporary-fixture shape as ``test_queue_regression``: forced
offscreen Qt, isolated scratch directories, a fake download job and a fake pan
engine. No real account, clipboard, dialog or network is touched.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402


SCRATCH = ROOT / ".tmp" / "c17-tests"
_APP = None


def setUpModule():
    global _APP
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    _APP = QApplication.instance() or QApplication([])


class FakeDownloadJob(QObject):
    """Stand-in for the subprocess worker; never launches a real download."""

    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancels = 0

    def start(self, operation, url, *, directory=None, height=None):
        pass

    def cancel(self):
        self.cancels += 1


class FakePanEngine(QObject):
    """Minimal transport that records requests and never connects anywhere."""

    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online = False
        self.closing = False
        self.calls = []
        self.list_tasks = []

    def request(self, method, params=None, callback=None):
        self.calls.append((method, params))
        if callback is not None:
            if method == "listTasks":
                callback(list(self.list_tasks), "")
            else:
                callback({"ok": True}, "")
        return len(self.calls)

    def shutdown(self):
        self.closing = True


def pan_task(provider, task_id, status, **extra):
    return {
        "id": task_id,
        "provider": provider,
        "name": f"{provider}-{task_id}.bin",
        "status": status,
        "size": 1000,
        "downloaded": 500,
        **extra,
    }


class RemoveCompletedTest(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self._temp = tempfile.TemporaryDirectory(prefix="c17-", dir=SCRATCH)
        self.addCleanup(self._temp.cleanup)
        self.dir = Path(self._temp.name)

    def make_video_queue(self):
        patcher = mock.patch.object(video_queue_module, "DownloadJob", FakeDownloadJob)
        patcher.start()
        self.addCleanup(patcher.stop)
        queue = VideoQueue(self.dir)
        self.addCleanup(self.close_video_queue, queue)
        return queue

    @staticmethod
    def close_video_queue(queue):
        if getattr(queue, "_c17_closed", False):
            return
        queue._c17_closed = True
        queue.shutdown()
        # A fake job that never finishes must not hold the QLockFile at cleanup.
        queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def make_pan_engine(self):
        engine = FakePanEngine()
        self.addCleanup(engine.deleteLater)
        return engine

    def make_panel(self, video=None, engine=None):
        if video is None:
            video = self.make_video_queue()
        if engine is None:
            engine = self.make_pan_engine()
        panel = DownloadQueue(video, engine)
        self.addCleanup(_APP.processEvents)
        self.addCleanup(panel.deleteLater)
        return panel

    def enqueue(self, video, name="clip.mp4"):
        task = video.enqueue(
            url="https://video.example.test/clip",
            name=name,
            directory=str(self.dir),
            height=720,
        )
        self.assertIsNotNone(task)
        return task

    def complete(self, video, task, **extra):
        updated = dict(task, status="completed", percent=100, **extra)
        self.assertTrue(video.commit_task(updated))
        return updated

    @staticmethod
    def select(panel, key):
        _, row = panel.rows[key]
        panel.tasks.setCurrentItem(row)
        return row

    @contextlib.contextmanager
    def dialogs(self, answer=None, side_effect=None):
        """Mock every modal helper; any unexpected popup fails the test."""
        def forbidden(*_args, **_kwargs):
            raise AssertionError("unexpected modal dialog")

        kwargs = ({"side_effect": side_effect} if side_effect is not None
                  else {"return_value": answer})
        with mock.patch.object(QMessageBox, "question", **kwargs) as question, \
             mock.patch.object(QMessageBox, "information", side_effect=forbidden), \
             mock.patch.object(QMessageBox, "warning", side_effect=forbidden), \
             mock.patch.object(QMessageBox, "critical", side_effect=forbidden):
            yield question

    def test_remove_completed_removes_only_target_and_emits_signal(self):
        video = self.make_video_queue()
        first = self.enqueue(video, "first.mp4")
        target = self.enqueue(video, "target.mp4")
        last = self.enqueue(video, "last.mp4")
        self.complete(video, target)
        ids = [first["id"], target["id"], last["id"]]
        self.assertEqual(list(video.tasks), ids)

        removed, changed = [], []
        video.removed.connect(removed.append)
        video.changed.connect(changed.append)

        self.assertTrue(video.remove_completed(target["id"]))

        self.assertEqual(removed, [target["id"]])
        self.assertEqual(changed, [])
        self.assertNotIn(target["id"], video.tasks)
        self.assertEqual(list(video.tasks), [first["id"], last["id"]])

    def test_remove_completed_rejects_ineligible_rows(self):
        video = self.make_video_queue()
        queued = self.enqueue(video, "queued.mp4")
        done = self.complete(video, self.enqueue(video, "done.mp4"))
        removed = []
        video.removed.connect(removed.append)

        for bad in (queued["id"], "missing", None, 123, ("video", done["id"])):
            self.assertFalse(video.remove_completed(bad))

        self.assertEqual(removed, [])
        self.assertEqual(list(video.tasks), [queued["id"], done["id"]])

    def test_remove_completed_refuses_active_task(self):
        video = self.make_video_queue()
        task = self.enqueue(video, "active.mp4")
        video.start_next()
        self.assertIn(task["id"], video.active)
        self.complete(video, task)
        removed = []
        video.removed.connect(removed.append)

        self.assertFalse(video.remove_completed(task["id"]))

        self.assertEqual(removed, [])
        self.assertIn(task["id"], video.tasks)

    def test_remove_completed_refuses_closing_and_readonly_queue(self):
        video = self.make_video_queue()
        task = self.complete(video, self.enqueue(video))
        removed = []
        video.removed.connect(removed.append)

        video.closing = True
        self.assertFalse(video.remove_completed(task["id"]))
        video.closing = False
        video.writable = False
        self.assertFalse(video.remove_completed(task["id"]))

        self.assertEqual(removed, [])
        self.assertIn(task["id"], video.tasks)

    def test_remove_completed_disappears_after_restart(self):
        video = self.make_video_queue()
        keep = self.complete(video, self.enqueue(video, "keep.mp4"))
        target = self.complete(video, self.enqueue(video, "gone.mp4"))
        self.assertTrue(video.remove_completed(target["id"]))

        persisted = json.loads(
            (self.dir / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]
        self.assertEqual([task["id"] for task in persisted], [keep["id"]])

        self.close_video_queue(video)
        reopened = VideoQueue(self.dir)
        self.addCleanup(self.close_video_queue, reopened)
        self.assertNotIn(target["id"], reopened.tasks)
        self.assertEqual(list(reopened.tasks), [keep["id"]])
        self.assertEqual(reopened.tasks[keep["id"]]["status"], "completed")

    def test_remove_completed_keeps_downloaded_file_in_place(self):
        video = self.make_video_queue()
        media = self.dir / "kept.mp4"
        media.write_bytes(b"original bytes")
        task = self.complete(video, self.enqueue(video, "kept.mp4"),
                             filePath=str(media))

        self.assertTrue(video.remove_completed(task["id"]))

        self.assertTrue(media.exists())
        self.assertEqual(media.read_bytes(), b"original bytes")

    def test_remove_completed_failure_keeps_order_and_emits_no_signal(self):
        video = self.make_video_queue()
        first = self.complete(video, self.enqueue(video, "a.mp4"))
        target = self.complete(video, self.enqueue(video, "b.mp4"))
        last = self.complete(video, self.enqueue(video, "c.mp4"))
        ids = [first["id"], target["id"], last["id"]]
        removed, storage_errors = [], []
        video.removed.connect(removed.append)
        video.storage_error.connect(storage_errors.append)

        with mock.patch.object(video, "save", side_effect=OSError("disk full")):
            self.assertFalse(video.remove_completed(target["id"]))

        self.assertEqual(removed, [])
        self.assertEqual(storage_errors, ["disk full"])
        self.assertEqual(video.error, "disk full")
        self.assertEqual(list(video.tasks), ids)
        persisted = json.loads(
            (self.dir / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]
        self.assertEqual([task["id"] for task in persisted], ids)

    def test_remove_button_only_visible_for_selected_local_completed(self):
        video = self.make_video_queue()
        panel = self.make_panel(video)
        queued = self.enqueue(video, "queued.mp4")
        done = self.complete(video, self.enqueue(video, "done.mp4"))
        panel.load_pan_tasks([pan_task("baidu", "pan-1", "completed")], "")

        self.assertTrue(panel.remove_completed_button.isHidden())

        self.select(panel, ("video", queued["id"]))
        self.assertTrue(panel.remove_completed_button.isHidden())

        self.select(panel, ("video", done["id"]))
        self.assertFalse(panel.remove_completed_button.isHidden())
        self.assertTrue(panel.remove_completed_button.isEnabled())

        self.select(panel, ("pan", "pan-1"))
        self.assertTrue(panel.remove_completed_button.isHidden())
        self.assertFalse(panel.remove_completed_button.isEnabled())

    def test_remove_button_yes_confirmation_removes_selected_task(self):
        video = self.make_video_queue()
        panel = self.make_panel(video)
        done = self.complete(video, self.enqueue(video, "done.mp4"),
                             filePath=str(self.dir / "done.mp4"))
        self.select(panel, ("video", done["id"]))

        with self.dialogs(QMessageBox.StandardButton.Yes) as question:
            panel.remove_completed_button.click()

        self.assertEqual(question.call_count, 1)
        self.assertNotIn(done["id"], video.tasks)
        self.assertNotIn(("video", done["id"]), panel.rows)
        self.assertIn("已从队列移除", panel.notice.text())

    def test_remove_button_no_answer_or_row_change_cancels_removal(self):
        video = self.make_video_queue()
        panel = self.make_panel(video)
        done = self.complete(video, self.enqueue(video, "done.mp4"))
        other = self.enqueue(video, "other.mp4")

        self.select(panel, ("video", done["id"]))
        with self.dialogs(QMessageBox.StandardButton.No) as question:
            panel.remove_completed_button.click()
        self.assertEqual(question.call_count, 1)
        self.assertIn(done["id"], video.tasks)

        def switch_row(*_args, **_kwargs):
            self.select(panel, ("video", other["id"]))
            return QMessageBox.StandardButton.Yes

        self.select(panel, ("video", done["id"]))
        with self.dialogs(side_effect=switch_row) as question:
            panel.remove_completed_button.click()
        self.assertEqual(question.call_count, 1)
        self.assertIn(done["id"], video.tasks)
        self.assertIn(("video", done["id"]), panel.rows)

    def test_remove_button_never_touches_pan_tasks(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        panel = self.make_panel(video, engine)
        engine.online = True
        panel.load_pan_tasks([
            pan_task("baidu", "pan-1", "completed", filePath=str(self.dir / "pan.bin"))
        ], "")
        self.select(panel, ("pan", "pan-1"))
        before = list(engine.calls)

        with self.dialogs(QMessageBox.StandardButton.Yes) as question:
            panel.remove_completed_button.click()

        self.assertEqual(question.call_count, 0)
        self.assertEqual(engine.calls, before)
        self.assertIn(("pan", "pan-1"), panel.rows)
        self.assertEqual(video.tasks, {})
        self.assertNotIn("已从队列移除", panel.notice.text())


if __name__ == "__main__":
    unittest.main()
