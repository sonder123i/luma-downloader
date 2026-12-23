"""Offline regression fixtures for the shared queue (ROADMAP task C, phase 1).

The tests run with an offscreen Qt platform and isolated temporary data
directories. They never sign in to a cloud drive and never download from a
real service: the video worker is replaced by a synthetic job, the pan UI is
driven by synthetic engine events, and the real ``pan-engine`` process is only
asked to load a local ``tasks.json``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.storage import PAN_STORAGE_ERROR  # noqa: E402
from link_downloader.video_queue import VIDEO_STORAGE_ERROR, VideoQueue  # noqa: E402


PAN_BINARY = ROOT / ".tools" / "bin" / "pan-engine.exe"

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])


def _scratch():
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return str(path)


class FakeDownloadJob(QObject):
    """Replace the subprocess-backed worker with explicit progress/outcome hooks."""

    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.emit_cancelled_on_cancel = False

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append(
            {"operation": operation, "url": url, "directory": directory, "height": height}
        )

    def cancel(self):
        self.cancels += 1
        if self.emit_cancelled_on_cancel:
            self.completed.emit({"kind": "cancelled"})


class FakePanEngine(QObject):
    """Minimal transport used by ``DownloadQueue``; records outgoing requests."""

    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online = False
        self.closing = False
        self.calls = []
        self.list_tasks = []
        self.fail_error = ""

    def request(self, method, params=None, callback=None):
        self.calls.append((method, params))
        if callback is not None:
            if method == "listTasks":
                callback(list(self.list_tasks), "")
            elif self.fail_error:
                callback(None, self.fail_error)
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


class QueueTestCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="queue-regression-", dir=_scratch())
        # Cleanups run last-in-first-out, so the directory removal registered
        # here runs after every queue has released its QLockFile.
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
        if getattr(queue, "_test_closed", False):
            return
        queue._test_closed = True
        queue.shutdown()
        # A synthetic job that does not finish on cancel would otherwise keep
        # the QLockFile until the temporary directory is removed.
        queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def make_pan_engine(self):
        engine = FakePanEngine()
        self.addCleanup(engine.deleteLater)
        return engine

    def make_queue(self, video, engine):
        queue = DownloadQueue(video, engine)
        self.addCleanup(_APP.processEvents)
        self.addCleanup(queue.deleteLater)
        return queue

    def enqueue_video(self, queue, name="clip.mp4"):
        task = queue.enqueue(
            url="https://video.example.test/clip",
            name=name,
            directory=str(self.dir),
            height=720,
        )
        self.assertIsNotNone(task)
        return task

    @staticmethod
    def select(queue, key):
        _, row = queue.rows[key]
        queue.tasks.setCurrentItem(row)
        return row

    def enqueue_web(self, queue):
        return queue.enqueue(url="http://media.example.com/movie.mp4", name="movie.mp4",
                             directory=str(self.dir), height=None, operation="download_web_media")

    def test_web_controls_apply_to_new_transfers(self):
        video = self.make_video_queue()
        panel = self.make_queue(video, self.make_pan_engine())
        panel.connections.setValue(2)
        panel.speed_limit.setValue(512)
        self.assertEqual(video.web_worker.web_connections, 2)
        self.assertEqual(video.web_worker.web_limit_kib, 512)
        self.assertFalse(panel.connections.isEnabled())
        panel.speed_limit.setValue(0)
        self.assertTrue(panel.connections.isEnabled())

    def test_pan_completion_only_on_live_transition(self):
        engine = self.make_pan_engine()
        panel = self.make_queue(self.make_video_queue(), engine)
        events = []
        panel.task_finished.connect(events.append)
        old = pan_task("baidu", "old", "completed")
        panel.load_pan_tasks([old], "")
        engine.event.emit("tasks", {"updated": [old]})
        self.assertEqual(events, [])
        task = pan_task("quark", "new", "running")
        engine.event.emit("tasks", {"updated": [task]})
        done = dict(task, status="completed", filePath="done.mp4", token="private")
        engine.event.emit("tasks", {"updated": [done, done]})
        self.assertEqual(events, [dict(id="new", name=task["name"], provider="quark",
                                       status="completed", filePath="done.mp4")])
        engine.event.emit("tasks", {"updated": [task, dict(task, status="failed")]})
        self.assertEqual([e["status"] for e in events], ["completed", "failed"])

    def test_pan_directory_only_changes_before_launch(self):
        from link_downloader.pan_engine import PanEngine
        engine = PanEngine(str(self.dir))
        self.addCleanup(engine.deleteLater)
        other = self.dir / "other"
        self.assertFalse(engine.set_download_dir(other))
        other.mkdir()
        self.assertTrue(engine.set_download_dir(other))
        self.assertEqual(Path(engine.download_dir), other)
        engine.online = True
        self.assertFalse(engine.set_download_dir(self.dir))
        self.assertEqual(Path(engine.download_dir), other)

    def test_dash_pause_is_enabled_only_after_a_checkpoint(self):
        video = self.make_video_queue()
        panel = self.make_queue(video, self.make_pan_engine())
        task = self.enqueue_video(video)["id"]
        video.start_next()
        self.select(panel, ("video", task))
        self.assertFalse(panel.pause_button.isEnabled())
        video.worker.dash_ready = True
        video.worker.emit_cancelled_on_cancel = True
        point = self.dir / f".link-dash-{task}-video.json"
        point.write_bytes(b"{}")
        video.worker.progress.emit("dash", 45)
        self.assertTrue(panel.pause_button.isEnabled())
        panel.pause_button.click()
        self.assertEqual(video.tasks[task]["status"], "paused")
        self.assertTrue(point.exists())
        self.assertEqual(panel.resume_button.text(), "继续 / 重试")
        panel.cancel_button.click()
        self.assertFalse(point.exists())
        self.assertEqual(video.tasks[task]["status"], "cancelled")

    def test_pause_then_remove_discards_bytes_and_drops_retired_stage(self):
        video = self.make_video_queue()
        tid = self.enqueue_video(video)["id"]
        video.start_next()
        video.worker.dash_ready = True
        video.worker.emit_cancelled_on_cancel = True
        point = self.dir / f".link-dash-{tid}-video.part"
        point.write_bytes(b"partial")
        video.worker.progress.emit("dash", 45)
        video.pause(tid)
        self.assertEqual(video.tasks[tid]["status"], "paused")
        self.assertNotIn("stage", video.tasks[tid])
        self.assertEqual(point.read_bytes(), b"partial")
        self.assertTrue(video.remove_tasks([tid]))
        self.assertFalse(point.exists())

    def test_pause_with_unpublished_product_still_blocks_removal(self):
        video = self.make_video_queue()
        tid = self.enqueue_video(video)["id"]
        video.start_next()
        video.worker.completed.emit({"kind": "error", "preserve_stage": True})
        self.assertTrue(video.tasks[tid]["stageHold"])
        self.assertFalse(video.remove_tasks([tid]))
        video.cancel(tid)
        self.assertIn("stage", video.tasks[tid])

    def test_web_and_video_run_independently_and_keep_lane_order(self):
        queue = self.make_video_queue()
        first = self.enqueue_video(queue)["id"]
        second = self.enqueue_video(queue)["id"]
        web = self.enqueue_web(queue)["id"]
        next_web = self.enqueue_web(queue)["id"]
        queue.start_next()
        self.assertEqual(set(queue.active), {first, web})
        queue.web_worker.progress.emit("web", 62)
        queue.worker.progress.emit("video", 12)
        self.assertEqual(queue.tasks[web]["percent"], 62)
        self.assertEqual(queue.tasks[first]["percent"], 12)
        queue.web_worker.completed.emit({"kind": "result", "path": "movie.mp4"})
        queue.start_next()
        self.assertEqual(set(queue.active), {first, next_web})
        self.assertEqual(queue.tasks[second]["status"], "queued")
        queue.worker.completed.emit({"kind": "error", "text": "failed"})
        queue.start_next()
        self.assertEqual(set(queue.active), {second, next_web})

    def test_pause_retry_ignores_previous_attempt_and_cancel_discards_checkpoint(self):
        video = self.make_video_queue()
        panel = self.make_queue(video, self.make_pan_engine())
        task = self.enqueue_web(video)["id"]
        video.start_next()
        self.select(panel, ("video", task))
        self.assertTrue(panel.pause_button.isEnabled())
        video.web_worker.emit_cancelled_on_cancel = True
        point = self.dir / f".link-resume-{task}.part"
        point.write_bytes(b"prefix")
        _, late_progress, late_done = video.active[task]
        panel.pause_button.click()
        self.assertEqual(video.tasks[task]["status"], "paused")
        self.assertEqual(point.read_bytes(), b"prefix")
        panel.resume_button.click()
        video.start_next()
        video.web_worker.progress.emit("new", 60)
        late_progress("old", 3)
        late_done({"kind": "result", "path": "unexpected"})
        self.assertEqual(video.tasks[task]["status"], "running")
        self.assertEqual(video.tasks[task]["percent"], 60)
        panel.cancel_button.click()
        self.assertEqual(video.tasks[task]["status"], "cancelled")
        self.assertFalse(point.exists())
        self.assertEqual(video.worker.cancels, 0)

    def test_shutdown_waits_for_both_workers_before_unlocking(self):
        video = self.make_video_queue()
        ids = [self.enqueue_video(video)["id"], self.enqueue_web(video)["id"]]
        video.start_next()
        idle = []
        video.idle.connect(lambda: idle.append(True))
        video.shutdown()
        video.worker.completed.emit({"kind": "cancelled"})
        self.assertTrue(video.lock.isLocked())
        self.assertEqual(idle, [])
        self.assertEqual(video.current, ids[1])
        video.web_worker.completed.emit({"kind": "cancelled"})
        self.assertEqual(idle, [True])
        self.assertFalse(video.lock.isLocked())
        reopened = self.make_video_queue()
        self.assertTrue(reopened.writable)
        self.assertEqual([reopened.tasks[i]["status"] for i in ids], ["paused", "paused"])

    def test_video_baidu_and_quark_share_one_queue(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        engine.online = True
        clip = self.enqueue_video(video, "本地样片.mp4")
        video.start_next()
        queue = self.make_queue(video, engine)

        engine.ready.emit()
        self.assertEqual(engine.calls[0][0], "listTasks")
        engine.event.emit("tasks", {"updated": [
            pan_task("baidu", "baidu-1", "running", speed=1024),
            pan_task("quark", "quark-1", "paused"),
        ]})

        self.assertEqual(queue.tasks.topLevelItemCount(), 3)
        rows = [queue.tasks.topLevelItem(i) for i in range(queue.tasks.topLevelItemCount())]
        self.assertEqual(
            {row.text(1) for row in rows}, {"视频", "百度网盘", "夸克网盘"}
        )
        self.assertEqual(
            {row.text(0) for row in rows},
            {"本地样片.mp4", "baidu-baidu-1.bin", "quark-quark-1.bin"},
        )
        self.assertEqual(queue.rows[("video", clip["id"])][0]["status"], "running")
        self.assertEqual(queue.rows[("pan", "baidu-1")][0]["status"], "running")
        self.assertEqual(queue.rows[("pan", "quark-1")][0]["status"], "paused")

    def test_video_queued_cancel_and_failed_retry(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        engine.online = True
        queue = self.make_queue(video, engine)
        task = self.enqueue_video(video, "retry.mp4")
        self.assertEqual(task["status"], "queued")

        self.select(queue, ("video", task["id"]))
        self.assertTrue(queue.cancel_button.isEnabled())
        self.assertFalse(queue.pause_button.isEnabled())
        queue.cancel_button.click()
        self.assertEqual(video.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(video.worker.starts, [], "a cancelled queued task must not start")

        self.select(queue, ("video", task["id"]))
        self.assertTrue(queue.resume_button.isEnabled())
        self.assertEqual(queue.resume_button.text(), "重新下载")
        queue.resume_button.click()
        self.assertEqual(video.tasks[task["id"]]["status"], "queued")
        video.start_next()
        self.assertEqual(len(video.worker.starts), 1)
        self.assertEqual(video.tasks[task["id"]]["status"], "running")

        video.finished({"kind": "error", "text": "模拟下载失败"})
        self.assertEqual(video.tasks[task["id"]]["status"], "failed")
        self.select(queue, ("video", task["id"]))
        row = queue.rows[("video", task["id"])][1]
        self.assertEqual(row.text(2), "模拟下载失败")
        self.assertTrue(queue.resume_button.isEnabled())
        queue.resume_button.click()
        video.start_next()
        self.assertEqual(len(video.worker.starts), 2)
        self.assertEqual(video.tasks[task["id"]]["status"], "running")

    def test_video_running_cancel_updates_the_row(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        engine.online = True
        queue = self.make_queue(video, engine)
        task = self.enqueue_video(video, "running.mp4")
        video.start_next()

        self.select(queue, ("video", task["id"]))
        self.assertTrue(queue.cancel_button.isEnabled())
        queue.cancel_button.click()
        self.assertEqual(video.tasks[task["id"]]["status"], "cancelling")
        self.assertEqual(video.worker.cancels, 1)

        video.finished({"kind": "cancelled"})
        self.assertEqual(video.tasks[task["id"]]["status"], "cancelled")
        self.assertIsNone(video.current)

    def test_pan_controls_route_pause_and_resume_to_the_selected_task(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        engine.online = True
        queue = self.make_queue(video, engine)
        engine.event.emit("tasks", {"updated": [
            pan_task("baidu", "b1", "queued"),
            pan_task("quark", "q1", "paused"),
        ]})

        self.select(queue, ("pan", "b1"))
        self.assertTrue(queue.pause_button.isEnabled())
        self.assertFalse(queue.resume_button.isEnabled())
        queue.pause_button.click()
        self.assertEqual(engine.calls[-1], ("pause", {"id": "b1"}))

        self.select(queue, ("pan", "q1"))
        self.assertFalse(queue.pause_button.isEnabled())
        self.assertTrue(queue.resume_button.isEnabled())
        queue.resume_button.click()
        self.assertEqual(engine.calls[-1], ("resume", {"id": "q1"}))

        engine.event.emit("tasks", {"updated": [pan_task("baidu", "b1", "failed")]})
        self.select(queue, ("pan", "b1"))
        self.assertTrue(queue.resume_button.isEnabled())
        queue.resume_button.click()
        self.assertEqual(engine.calls[-1], ("resume", {"id": "b1"}))

        engine.event.emit("tasks", {"updated": [pan_task("quark", "q1", "running")]})
        self.select(queue, ("pan", "q1"))
        self.assertTrue(queue.pause_button.isEnabled())

        engine.online = False
        queue.update_controls()
        self.assertFalse(queue.pause_button.isEnabled())
        self.assertFalse(queue.resume_button.isEnabled())

        engine.online = True
        engine.event.emit("tasks", {"updated": [
            pan_task("quark", "q1", "completed", filePath=str(self.dir / "done.bin"),
                     verified=True),
        ]})
        self.select(queue, ("pan", "q1"))
        self.assertFalse(queue.pause_button.isEnabled())
        self.assertFalse(queue.resume_button.isEnabled())
        self.assertTrue(queue.open_button.isEnabled())
        self.assertEqual(queue.rows[("pan", "q1")][1].text(3), "100% · 校验通过")

    def test_pan_storage_error_is_shown_and_action_error_keeps_rows(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        engine.online = True
        queue = self.make_queue(video, engine)
        engine.event.emit("tasks", {"updated": [pan_task("baidu", "b1", "queued")]})

        engine.event.emit("storageError", PAN_STORAGE_ERROR)
        self.assertEqual(queue.notice.text(), PAN_STORAGE_ERROR)
        self.assertFalse(queue.notice.isHidden())

        engine.fail_error = "engine refused"
        self.select(queue, ("pan", "b1"))
        queue.pause_button.click()
        self.assertIn("无法更新网盘任务", queue.notice.text())
        self.assertIn(("pan", "b1"), queue.rows)

    def test_pan_restart_reloads_tasks_into_the_same_tree(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        engine.online = True
        queue = self.make_queue(video, engine)
        engine.event.emit("tasks", {"updated": [pan_task("baidu", "b1", "paused")]})
        self.assertEqual(queue.tasks.topLevelItemCount(), 1)

        engine.stopped.emit("网盘引擎已退出，可以重新连接。")
        self.assertEqual(queue.notice.text(), "网盘引擎已退出，可以重新连接。")
        self.assertFalse(queue.notice.isHidden())

        engine.online = True
        engine.list_tasks = [pan_task("baidu", "b1", "paused"),
                             pan_task("quark", "q1", "failed")]
        engine.ready.emit()
        self.assertEqual(engine.calls[-1][0], "listTasks")
        self.assertIn(("pan", "b1"), queue.rows)
        self.assertIn(("pan", "q1"), queue.rows)
        self.assertEqual(queue.tasks.topLevelItemCount(), 2)

    def test_restart_converts_interrupted_video_records_to_paused(self):
        fixture = {
            "tasks": [
                {"id": "queued-1", "provider": "video", "name": "a.mp4", "status": "queued",
                 "url": "https://video.example.test/a", "saveDir": str(self.dir),
                 "percent": 0},
                {"id": "running-1", "provider": "video", "name": "b.mp4", "status": "running",
                 "url": "https://video.example.test/b", "saveDir": str(self.dir),
                 "percent": 42},
                {"id": "cancelling-1", "provider": "video", "name": "c.mp4",
                 "status": "cancelling", "url": "https://video.example.test/c",
                 "saveDir": str(self.dir), "percent": 12},
                {"id": "done-1", "provider": "video", "name": "d.mp4", "status": "completed",
                 "url": "https://video.example.test/d", "saveDir": str(self.dir),
                 "percent": 100, "filePath": str(self.dir / "d.mp4")},
            ]
        }
        path = self.dir / "video-tasks.json"
        path.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")

        video = self.make_video_queue()
        for task_id in ("queued-1", "running-1"):
            self.assertEqual(video.tasks[task_id]["status"], "paused")
            self.assertEqual(video.tasks[task_id]["percent"], 0)
            self.assertEqual(video.tasks[task_id]["phase"], "已暂停，可重新下载")
        self.assertEqual(video.tasks["cancelling-1"]["status"], "cancelled")
        self.assertEqual(video.tasks["done-1"]["status"], "completed")
        persisted = json.loads(path.read_text(encoding="utf-8"))["tasks"]
        self.assertEqual(
            {task["id"]: task["status"] for task in persisted},
            {"queued-1": "paused", "running-1": "paused",
             "cancelling-1": "cancelled", "done-1": "completed"},
        )

        engine = self.make_pan_engine()
        queue = self.make_queue(video, engine)
        row = queue.rows[("video", "running-1")][1]
        self.assertEqual(row.text(2), "已暂停，可重新下载")

        self.close_video_queue(video)
        reopened = VideoQueue(self.dir)
        self.addCleanup(self.close_video_queue, reopened)
        self.assertEqual(reopened.tasks["running-1"]["status"], "paused")

    def test_shutdown_while_running_persists_a_paused_record(self):
        video = self.make_video_queue()
        task = self.enqueue_video(video, "shutdown.mp4")
        video.start_next()
        video.worker.emit_cancelled_on_cancel = True

        video.shutdown()
        self.assertTrue(video.closing)
        self.assertEqual(video.tasks[task["id"]]["status"], "paused")
        self.assertEqual(video.tasks[task["id"]]["phase"], "已暂停，可重新下载")

        persisted = json.loads(
            (self.dir / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]
        self.assertEqual(persisted[0]["status"], "paused")
        self.assertIsNone(video.current)

        reopened = VideoQueue(self.dir)
        self.addCleanup(self.close_video_queue, reopened)
        self.assertEqual(reopened.tasks[task["id"]]["status"], "paused")

    def test_video_write_failure_is_reported_without_leaving_a_task(self):
        blocked = self.dir / "blocked-by-a-file"
        blocked.write_text("not a directory", encoding="utf-8")
        video = VideoQueue(blocked)
        self.addCleanup(self.close_video_queue, video)
        self.assertFalse(video.writable)
        self.assertEqual(video.error, VIDEO_STORAGE_ERROR)
        self.assertIsNone(
            video.enqueue(url="https://video.example.test/x", name="x.mp4",
                          directory=str(self.dir), height=None)
        )
        self.assertEqual(video.tasks, {})

        engine = self.make_pan_engine()
        queue = self.make_queue(video, engine)
        self.assertEqual(queue.video_notice.text(), VIDEO_STORAGE_ERROR)
        self.assertFalse(queue.video_notice.isHidden())

    def test_failed_commit_reports_storage_error_and_rolls_back(self):
        video = self.make_video_queue()
        engine = self.make_pan_engine()
        queue = self.make_queue(video, engine)
        errors = []
        video.storage_error.connect(errors.append)

        class FailingSaveFile:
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

        with mock.patch.object(video_queue_module, "QSaveFile", FailingSaveFile):
            self.assertIsNone(
                video.enqueue(url="https://video.example.test/y", name="y.mp4",
                              directory=str(self.dir), height=None)
            )
        self.assertEqual(errors, [VIDEO_STORAGE_ERROR])
        self.assertEqual(video.tasks, {})
        self.assertEqual(video.worker.starts, [])
        self.assertEqual(queue.video_notice.text(), VIDEO_STORAGE_ERROR)
        self.assertFalse(queue.video_notice.isHidden())


@unittest.skipUnless(PAN_BINARY.is_file(), "pan-engine.exe is not available")
class PanEngineRecoveryTest(unittest.TestCase):
    """Start the pinned engine locally, but only read a synthetic task file."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="queue-engine-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.dir = Path(self._temp.name)

    def _run_engine(self, data, download):
        requests = [{"id": 1, "method": "listTasks"}, {"id": 2, "method": "shutdown"}]
        completed = subprocess.run(
            [str(PAN_BINARY), "-data", str(data), "-download", str(download)],
            input="".join(json.dumps(request) + "\n" for request in requests),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        frames = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        replies = {frame.get("id"): frame.get("result") for frame in frames if "id" in frame}
        self.assertTrue(replies.get(2), "pan-engine did not acknowledge shutdown")
        return replies.get(1) or []

    def test_two_provider_tasks_survive_engine_restart(self):
        data = self.dir / "pan"
        data.mkdir()
        download = self.dir / "downloads"
        fixture = {"tasks": [
            {"id": "baidu-1", "provider": "baidu", "name": "baidu.bin",
             "status": "paused", "size": 100, "downloaded": 10, "state": {"size": -1}},
            {"id": "quark-1", "provider": "quark", "name": "quark.bin",
             "status": "failed", "size": 200, "downloaded": 20, "state": {"size": -1}},
        ]}
        (data / "tasks.json").write_text(
            json.dumps(fixture, ensure_ascii=False), encoding="utf-8"
        )

        first = self._run_engine(data, download)
        self.assertEqual(
            {(task["id"], task["provider"], task["status"]) for task in first},
            {("baidu-1", "baidu", "paused"), ("quark-1", "quark", "failed")},
        )
        self.assertFalse((data / "tasks.json.tmp").exists())
        snapshot = json.loads((data / "tasks.json").read_text(encoding="utf-8"))["tasks"]
        self.assertEqual(
            {task["id"]: task["status"] for task in snapshot},
            {"baidu-1": "paused", "quark-1": "failed"},
        )

        second = self._run_engine(data, download)
        self.assertEqual(
            {task["id"]: task["status"] for task in second},
            {"baidu-1": "paused", "quark-1": "failed"},
        )


if __name__ == "__main__":
    unittest.main()
