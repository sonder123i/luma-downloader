"""Independent offline acceptance for C15: retry a failed local task elsewhere.

The module only adds tests and temporary artifacts (``.tmp/c15-tests``); every
other file is read-only.  It reuses the fake video job and fake pan engine from
``test_queue_regression`` so nothing touches a real desktop, the network, a
cloud drive or the user's application data.  Qt is forced offscreen before
PySide6 is imported, and every queued task stays inside a temporary directory.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Force, not setdefault: a visible desktop must never be used for this module.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _entry in (str(ROOT), str(TESTS_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import download_queue as download_queue_module  # noqa: E402
from link_downloader import output_plan, video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.video_queue import VIDEO_STORAGE_ERROR, VideoQueue  # noqa: E402
from test_queue_regression import (  # noqa: E402
    FakeDownloadJob,
    FakePanEngine,
    pan_task,
)

ARTIFACTS = ROOT / ".tmp" / "c15-tests"
DIALOG_CAPTION = "选择重试目录（旧目录文件和断点保留）"
FAIL_NOTICE = "无法重新排队，请检查任务状态、目录写入权限和磁盘空间。"
MOVE_NOTICE = "任务已重新排队，原目录文件未改动。"

_APP = None


def setUpModule():
    global _APP
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    _APP = QApplication.instance() or QApplication([])


class FailingSaveFile:
    """A QSaveFile stand-in whose commit never reaches the disk."""

    def __init__(self, *_args, **_kwargs):
        pass

    def setDirectWriteFallback(self, *_args):
        pass

    def open(self, *_args):
        return False

    def write(self, *_args):
        return 0

    def cancelWriting(self):
        pass

    def commit(self):
        return False


class RetryDirectoryTest(unittest.TestCase):
    """VideoQueue.retry_in_directory plus the DownloadQueue trigger around it."""

    def setUp(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        self._temp = tempfile.TemporaryDirectory(prefix="retry-directory-", dir=str(ARTIFACTS))
        self.addCleanup(self._temp.cleanup)
        self.dir = Path(self._temp.name)
        self.old = self.dir / "old-destination"
        self.new = self.dir / "new-destination"
        self.old.mkdir()
        self.new.mkdir()

    # -- helpers (fake workers come from test_queue_regression) -----------

    def make_video_queue(self):
        patcher = mock.patch.object(video_queue_module, "DownloadJob", FakeDownloadJob)
        patcher.start()
        self.addCleanup(patcher.stop)
        queue = VideoQueue(self.dir)
        self.addCleanup(self.close_video_queue, queue)
        return queue

    @staticmethod
    def close_video_queue(queue):
        if getattr(queue, "_test_closed", False):
            return
        queue._test_closed = True
        queue.shutdown()
        # A fake job that never finishes on cancel would otherwise hold the lock.
        queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def make_pan_engine(self):
        engine = FakePanEngine()
        self.addCleanup(engine.deleteLater)
        return engine

    @staticmethod
    def select(panel, key):
        _, row = panel.rows[key]
        panel.tasks.setCurrentItem(row)
        return row

    def make_panel(self, video, engine):
        """Build the panel and close the queue before any late event processing."""
        panel = DownloadQueue(video, engine)

        def finish():
            # Closing first means a retry's pending singleShot(0) reschedule
            # cannot start the fake worker while events are pumped.
            self.close_video_queue(video)
            panel.deleteLater()
            if _APP is not None:
                _APP.processEvents()

        self.addCleanup(finish)
        return panel

    def enqueue_into(self, video, directory, name="失败样片.mp4", **extra):
        task = video.enqueue(url="https://video.example.test/retry", name=name,
                             directory=str(directory), height=720, **extra)
        self.assertIsNotNone(task)
        return task

    def mark_failed(self, video, task, *, text="模拟下载失败", percent=0, dash_ready=False):
        updated = dict(video.tasks[task["id"]], status="failed", error=text,
                       percent=percent, phase="")
        if dash_ready:
            updated["dashReady"] = True
        self.assertTrue(video.commit_task(updated))
        return updated

    def fail_like_a_real_download(self, video, task):
        """Walk the real start/progress/error path so dash state is genuine."""
        video.start_next()
        video.worker.dash_ready = True
        video.worker.progress.emit("正在下载视频", 45)
        video.finished({"kind": "error", "text": "模拟下载失败"}, task["id"])
        failed = video.tasks[task["id"]]
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed.get("dashReady"))
        return failed

    def stash_old_destination(self, task_id):
        keep = self.old / "keep.bin"
        keep.write_bytes(b"old-attempt-bytes")
        point = self.old / f".link-dash-{task_id}-video.json"
        point.write_bytes(b"{}")
        return {path.name: path.read_bytes() for path in self.old.iterdir()}, point

    def persisted(self):
        path = self.dir / "video-tasks.json"
        return {task["id"]: task for task in
                json.loads(path.read_text(encoding="utf-8"))["tasks"]}

    def selected(self, panel, task_id, provider="video"):
        self.select(panel, (provider, task_id))
        return panel.retry_directory_button

    # -- the queue method ------------------------------------------------

    def test_failed_local_retry_moves_to_new_directory_and_clears_stale_state(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old)
        self.assertTrue(video.set_priority(task["id"], 1))
        failed = self.fail_like_a_real_download(video, task)
        self.assertEqual(failed["error"], "模拟下载失败")
        # A persisted snapshot may still carry an older attempt's percentage.
        video.tasks[task["id"]]["percent"] = 37
        stamp, point = self.stash_old_destination(task["id"])

        changed = []
        video.changed.connect(changed.append)
        self.assertTrue(video.retry_in_directory(task["id"], str(self.new)))

        moved = video.tasks[task["id"]]
        expected = str(self.new.resolve())
        self.assertEqual(moved["id"], task["id"])
        self.assertEqual(moved["saveDir"], expected)
        self.assertEqual(moved["status"], "queued")
        self.assertEqual(moved["percent"], 0)
        self.assertEqual(moved["error"], "")
        self.assertEqual(moved["phase"], "")
        self.assertEqual(moved["height"], 720)
        self.assertEqual(moved["priority"], 1)
        self.assertEqual(moved["url"], task["url"])
        self.assertEqual(moved["name"], task["name"])
        for key in ("dashReady", "filePath", "transfer"):
            self.assertNotIn(key, moved)
        self.assertEqual([entry["id"] for entry in changed], [task["id"]])
        self.assertEqual(changed[-1]["saveDir"], expected)
        self.assertEqual(self.persisted()[task["id"]], moved)

        # The old destination is read-only for this feature: same names, same
        # bytes, including the DASH checkpoint that stayed behind.
        self.assertEqual({path.name: path.read_bytes() for path in self.old.iterdir()}, stamp)
        self.assertTrue(point.is_file())
        # The write probe cleaned up after itself and wrote nothing else.
        self.assertEqual(list(self.new.iterdir()), [])

    def test_retry_keeps_output_option_and_preflights_against_the_new_directory(self):
        video = self.make_video_queue()
        output = {"stem": "成片", "conflict": "rename", "required_bytes": 1048576}
        task = self.enqueue_into(video, self.old, output=output)
        self.mark_failed(video, task, percent=12)

        with mock.patch.object(output_plan, "preflight",
                               wraps=output_plan.preflight) as probe:
            self.assertTrue(video.retry_in_directory(task["id"], str(self.new)))

        probe.assert_called_once()
        folder, spec, operation = probe.call_args.args
        self.assertEqual(folder, self.new.resolve())
        self.assertEqual(spec, output)
        self.assertEqual(operation, "download")
        moved = video.tasks[task["id"]]
        self.assertEqual(moved["output"], output)
        self.assertEqual(moved["status"], "queued")
        self.assertEqual(self.persisted()[task["id"]]["output"], output)

    def test_output_preflight_failure_blocks_the_move(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old,
                                 output={"stem": "成片", "conflict": "skip",
                                         "required_bytes": None})
        before = self.mark_failed(video, task)
        snapshot = (self.dir / "video-tasks.json").read_bytes()

        with mock.patch.object(output_plan, "preflight", side_effect=OSError("空间不足")):
            self.assertFalse(video.retry_in_directory(task["id"], str(self.new)))

        self.assertEqual(video.tasks[task["id"]], before)
        self.assertEqual((self.dir / "video-tasks.json").read_bytes(), snapshot)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_retry_survives_a_restart_on_the_new_directory(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old)
        self.assertTrue(video.set_priority(task["id"], 1))
        self.mark_failed(video, task)
        self.stash_old_destination(task["id"])
        self.assertTrue(video.retry_in_directory(task["id"], str(self.new)))
        self.assertEqual(self.persisted()[task["id"]]["status"], "queued")

        self.close_video_queue(video)
        reopened = self.make_video_queue()
        moved = reopened.tasks[task["id"]]
        self.assertEqual(moved["id"], task["id"])
        self.assertEqual(moved["saveDir"], str(self.new.resolve()))
        self.assertEqual(moved["priority"], 1)
        # A queued record is intentionally turned into a paused one on load;
        # the move itself persisted, and the old checkpoint is not adopted.
        self.assertEqual(moved["status"], "paused")
        self.assertEqual(moved["phase"], "已暂停，可重新下载")
        self.assertNotIn("dashReady", moved)

    def test_only_a_failed_local_task_can_move(self):
        video = self.make_video_queue()
        created = []
        for status in ("queued", "running", "completed", "cancelled", "paused"):
            task = self.enqueue_into(video, self.old, name=f"{status}.mp4")
            video.commit_task(dict(video.tasks[task["id"]], status=status,
                                   percent=100 if status == "completed" else 10))
            created.append(task["id"])
        video.tasks["pan-1"] = {
            "id": "pan-1", "provider": "pan", "name": "remote.bin", "status": "failed",
            "url": "https://pan.example.test/remote", "saveDir": str(self.old),
        }
        before = {task_id: dict(video.tasks[task_id]) for task_id in created + ["pan-1"]}
        snapshot = (self.dir / "video-tasks.json").read_bytes()

        for task_id in created + ["pan-1", "missing-id"]:
            self.assertFalse(video.retry_in_directory(task_id, str(self.new)))

        for task_id, record in before.items():
            self.assertEqual(video.tasks[task_id], record)
        self.assertEqual((self.dir / "video-tasks.json").read_bytes(), snapshot)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_relative_missing_file_and_none_directories_are_refused(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old)
        before = self.mark_failed(video, task)
        snapshot = (self.dir / "video-tasks.json").read_bytes()
        blocker = self.dir / "not-a-directory"
        blocker.write_text("file, not a folder", encoding="utf-8")

        for directory in ("relative-destination", str(self.dir / "missing"),
                          str(blocker), None):
            self.assertFalse(video.retry_in_directory(task["id"], directory))
            self.assertEqual(video.tasks[task["id"]], before)

        self.assertEqual((self.dir / "video-tasks.json").read_bytes(), snapshot)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_unwritable_directory_probe_is_refused(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old)
        before = self.mark_failed(video, task)

        with mock.patch("tempfile.NamedTemporaryFile", side_effect=OSError("拒绝访问")):
            self.assertFalse(video.retry_in_directory(task["id"], str(self.new)))

        self.assertEqual(video.tasks[task["id"]], before)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_save_failure_rolls_back_the_record(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old)
        self.assertTrue(video.set_priority(task["id"], 1))
        self.fail_like_a_real_download(video, task)
        video.tasks[task["id"]]["percent"] = 37
        before = dict(video.tasks[task["id"]])
        snapshot = (self.dir / "video-tasks.json").read_bytes()
        errors = []
        changed = []
        video.storage_error.connect(errors.append)
        video.changed.connect(changed.append)

        with mock.patch.object(video_queue_module, "QSaveFile", FailingSaveFile):
            self.assertFalse(video.retry_in_directory(task["id"], str(self.new)))

        self.assertEqual(errors, [VIDEO_STORAGE_ERROR])
        self.assertEqual(video.error, VIDEO_STORAGE_ERROR)
        self.assertEqual(video.tasks[task["id"]], before)
        self.assertEqual(changed, [])
        self.assertEqual((self.dir / "video-tasks.json").read_bytes(), snapshot)
        self.assertEqual(list(self.new.iterdir()), [])

    def test_closing_or_read_only_queue_refuses(self):
        video = self.make_video_queue()
        task = self.enqueue_into(video, self.old)
        self.mark_failed(video, task)

        video.writable = False
        self.assertFalse(video.retry_in_directory(task["id"], str(self.new)))
        video.writable = True

        video.closing = True
        self.assertFalse(video.retry_in_directory(task["id"], str(self.new)))
        video.closing = False

        self.assertEqual(video.tasks[task["id"]]["status"], "failed")
        self.assertEqual(video.tasks[task["id"]]["saveDir"], str(self.old))

    # -- the button and dialog -------------------------------------------

    def test_button_is_only_offered_for_a_failed_local_row(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        panel = self.make_panel(video, engine)
        failed = self.enqueue_into(video, self.old)
        self.mark_failed(video, failed)

        button = self.selected(panel, failed["id"])
        self.assertFalse(button.isHidden())
        self.assertTrue(button.isEnabled())

        queued = self.enqueue_into(video, self.old, name="等待中.mp4")
        self.assertTrue(self.selected(panel, queued["id"]).isHidden())

        video.commit_task(dict(video.tasks[failed["id"]], status="completed", percent=100))
        self.assertTrue(self.selected(panel, failed["id"]).isHidden())

        engine.event.emit("tasks", {"updated": [pan_task("quark", "q1", "failed")]})
        self.assertTrue(self.selected(panel, "q1", provider="pan").isHidden())

        video.commit_task(dict(video.tasks[failed["id"]], status="failed", error="再来一次"))
        button = self.selected(panel, failed["id"])
        self.assertFalse(button.isHidden())
        video.closing = True
        panel.update_controls()
        self.assertFalse(button.isHidden())
        self.assertFalse(button.isEnabled())
        with mock.patch.object(download_queue_module, "QFileDialog") as dialog:
            button.click()
            dialog.getExistingDirectory.assert_not_called()
        self.assertEqual(video.tasks[failed["id"]]["saveDir"], str(self.old))

    def test_button_is_disabled_when_the_queue_is_not_writable(self):
        first = self.make_video_queue()
        task = self.enqueue_into(first, self.old)
        self.mark_failed(first, task)

        second = VideoQueue(self.dir)
        self.addCleanup(self.close_video_queue, second)
        self.assertFalse(second.writable)

        panel = self.make_panel(second, FakePanEngine())
        button = self.selected(panel, task["id"])
        self.assertFalse(button.isHidden())
        self.assertFalse(button.isEnabled())
        with mock.patch.object(download_queue_module, "QFileDialog") as dialog:
            button.click()
            dialog.getExistingDirectory.assert_not_called()
        self.assertFalse(second.retry_in_directory(task["id"], str(self.new)))
        self.assertEqual(second.tasks[task["id"]]["status"], "failed")

    def test_confirmed_dialog_requeues_into_the_chosen_directory(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        panel = self.make_panel(video, engine)
        task = self.enqueue_into(video, self.old)
        self.mark_failed(video, task)
        stamp, point = self.stash_old_destination(task["id"])
        button = self.selected(panel, task["id"])

        with mock.patch.object(download_queue_module, "QFileDialog") as dialog:
            dialog.getExistingDirectory.return_value = str(self.new)
            button.click()
            dialog.getExistingDirectory.assert_called_once_with(panel, DIALOG_CAPTION,
                                                                 str(self.old))

        moved = video.tasks[task["id"]]
        self.assertEqual(moved["saveDir"], str(self.new.resolve()))
        self.assertEqual(moved["status"], "queued")
        self.assertEqual(moved["error"], "")
        self.assertEqual(panel.notice.text(), MOVE_NOTICE)
        self.assertFalse(panel.notice.isHidden())
        self.assertTrue(button.isHidden())
        self.assertEqual({path.name: path.read_bytes() for path in self.old.iterdir()}, stamp)
        self.assertTrue(point.is_file())
        self.assertEqual(list(self.new.iterdir()), [])

    def test_cancelled_dialog_changes_nothing(self):
        video = self.make_video_queue()
        panel = self.make_panel(video, self.make_pan_engine())
        task = self.enqueue_into(video, self.old)
        before = self.mark_failed(video, task)
        path = self.dir / "video-tasks.json"
        snapshot = (path.read_bytes(), path.stat().st_mtime_ns)
        button = self.selected(panel, task["id"])

        with mock.patch.object(download_queue_module, "QFileDialog") as dialog:
            dialog.getExistingDirectory.return_value = ""
            button.click()
            dialog.getExistingDirectory.assert_called_once()

        self.assertEqual(video.tasks[task["id"]], before)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), snapshot)
        self.assertEqual(panel.notice.text(), "")
        self.assertTrue(panel.notice.isHidden())

    def test_selection_change_while_the_dialog_is_open_is_ignored(self):
        video = self.make_video_queue()
        panel = self.make_panel(video, self.make_pan_engine())
        task = self.enqueue_into(video, self.old)
        before = self.mark_failed(video, task)
        path = self.dir / "video-tasks.json"
        snapshot = (path.read_bytes(), path.stat().st_mtime_ns)
        button = self.selected(panel, task["id"])

        def steal_selection(_parent, _caption, _start):
            panel.tasks.setCurrentItem(None)
            return str(self.new)

        with mock.patch.object(download_queue_module, "QFileDialog") as dialog:
            dialog.getExistingDirectory.side_effect = steal_selection
            button.click()

        self.assertEqual(video.tasks[task["id"]], before)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), snapshot)
        self.assertEqual(panel.notice.text(), "")

    def test_invalid_chosen_directory_reports_an_error_and_keeps_the_task(self):
        video = self.make_video_queue()
        panel = self.make_panel(video, self.make_pan_engine())
        task = self.enqueue_into(video, self.old)
        before = self.mark_failed(video, task)
        missing = self.dir / "does-not-exist"
        button = self.selected(panel, task["id"])

        with mock.patch.object(download_queue_module, "QFileDialog") as dialog:
            dialog.getExistingDirectory.return_value = str(missing)
            button.click()

        self.assertEqual(video.tasks[task["id"]], before)
        self.assertEqual(panel.notice.text(), FAIL_NOTICE)
        self.assertFalse(panel.notice.isHidden())
        self.assertEqual(panel.notice.property("state"), "error")
        self.assertTrue(button.isEnabled())


if __name__ == "__main__":
    unittest.main()
