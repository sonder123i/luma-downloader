"""Independent offline acceptance tests for C14 local priority scheduling.

The suite reuses the fake download job, fake pan engine and temporary-directory
fixture from ``test_queue_regression``.  It forces the offscreen Qt platform,
never signs in to a cloud drive, never starts the real pan engine, never opens
a desktop window and never touches the user's application data.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Force the headless platform before Qt is imported by any fixture module.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_regression_fixture():
    """Load ``test_queue_regression`` by path so the module can run alone."""
    path = Path(__file__).with_name("test_queue_regression.py")
    spec = importlib.util.spec_from_file_location("c14_queue_regression", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


h = _load_regression_fixture()

from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.video_queue import VIDEO_STORAGE_ERROR, VideoQueue  # noqa: E402


SCRATCH = ROOT / ".tmp" / "c14-tests"
_UNSET = object()
_APP = None


def setUpModule():
    global _APP
    SCRATCH.mkdir(parents=True, exist_ok=True)
    h.setUpModule()
    _APP = h._APP
    if _APP.platformName() != "offscreen":
        raise RuntimeError(f"expected the offscreen Qt platform, got {_APP.platformName()!r}")


class FailingSaveFile:
    """A QSaveFile stand-in whose final commit fails."""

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


class QueuePriorityTest(unittest.TestCase):
    def setUp(self):
        # Cleanups run last-in-first-out, so every queue releases its
        # QLockFile before the temporary directory is removed.
        self.dir = Path(tempfile.mkdtemp(prefix="queue-priority-", dir=str(SCRATCH)))
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))

    # ---------------------------------------------------------------- fixtures

    def write_tasks(self, tasks):
        (self.dir / "video-tasks.json").write_text(
            json.dumps({"tasks": tasks}, ensure_ascii=False), encoding="utf-8"
        )

    def video_task(self, task_id, name, status, *, percent=0, error="", priority=_UNSET):
        task = {
            "id": task_id,
            "provider": "video",
            "name": name,
            "status": status,
            "url": f"https://video.example.test/{task_id}",
            "saveDir": str(self.dir),
            "percent": percent,
        }
        if error:
            task["error"] = error
        if priority is not _UNSET:
            task["priority"] = priority
        return task

    def make_video_queue(self, tasks=None):
        if tasks is not None:
            self.write_tasks(tasks)
        patcher = mock.patch.object(video_queue_module, "DownloadJob", h.FakeDownloadJob)
        patcher.start()
        self.addCleanup(patcher.stop)
        queue = VideoQueue(self.dir)
        self.addCleanup(h.QueueTestCase.close_video_queue, queue)
        return queue

    def make_pan_engine(self):
        engine = h.FakePanEngine()
        self.addCleanup(engine.deleteLater)
        return engine

    def make_queue(self, video, engine):
        queue = DownloadQueue(video, engine)
        self.addCleanup(_APP.processEvents)
        self.addCleanup(queue.deleteLater)
        return queue

    def add_pan(self, engine, provider, task_id, status="paused", *, name=None):
        extra = {"name": name} if name else {}
        task = h.pan_task(provider, task_id, status, **extra)
        engine.event.emit("tasks", {"updated": [task]})
        return task

    def enqueue_video(self, video, task_id="clip", *, priority=None):
        task = video.enqueue(
            url=f"https://video.example.test/{task_id}", name=f"{task_id}.mp4",
            directory=str(self.dir), height=None,
        )
        self.assertIsNotNone(task)
        if priority is not None:
            self.assertIs(video.set_priority(task["id"], priority), True)
        return task

    def enqueue_web(self, video, task_id="web", *, priority=None):
        task = video.enqueue(
            url=f"http://media.example.test/{task_id}.mp4", name=f"{task_id}.mp4",
            directory=str(self.dir), height=None, operation="download_web_media",
        )
        self.assertIsNotNone(task)
        if priority is not None:
            self.assertIs(video.set_priority(task["id"], priority), True)
        return task

    @staticmethod
    def select(panel, key):
        panel.tasks.setCurrentItem(panel.rows[key][1])
        return panel.rows[key][1]

    def persisted(self):
        return json.loads((self.dir / "video-tasks.json").read_text(encoding="utf-8"))["tasks"]

    # ---------------------------------------------------------- set_priority()

    def test_set_priority_returns_bool_and_accepts_only_strict_levels(self):
        video = self.make_video_queue([
            self.video_task("paused", "paused.mp4", "paused"),
            self.video_task("failed", "failed.mp4", "failed"),
            self.video_task("done", "done.mp4", "completed", percent=100),
            self.video_task("cancelled", "cancelled.mp4", "cancelled"),
            self.video_task("skipped", "skipped.mp4", "skipped"),
        ])
        waiting = self.enqueue_video(video, "waiting")

        for level in (2, -1, 1.0, 0.0, "1", None, True, False):
            self.assertIs(video.set_priority(waiting["id"], level), False, level)
            self.assertNotIn("priority", video.tasks[waiting["id"]], level)
        self.assertIs(video.set_priority("missing-task", 1), False)

        for task_id in ("paused", "failed"):
            self.assertIs(video.set_priority(task_id, 1), True)
            self.assertEqual(video.tasks[task_id]["priority"], 1)
        for task_id in ("done", "cancelled", "skipped"):
            self.assertIs(video.set_priority(task_id, 1), False, task_id)
            self.assertNotIn("priority", video.tasks[task_id], task_id)

        persisted = {task["id"]: task for task in self.persisted()}
        self.assertEqual(persisted["paused"]["priority"], 1)
        self.assertEqual(persisted["failed"]["priority"], 1)
        for task_id in (waiting["id"], "done", "cancelled", "skipped"):
            self.assertNotIn("priority", persisted[task_id], task_id)
        self.assertEqual(video.tasks["done"].get("priority", 0), 0)

    def test_set_priority_rejects_active_readonly_and_closing_queues(self):
        video = self.make_video_queue()
        running = self.enqueue_video(video, "running")
        waiting = self.enqueue_video(video, "waiting")
        video.start_next()
        self.assertEqual(video.tasks[running["id"]]["status"], "running")

        self.assertIs(video.set_priority(running["id"], 1), False)
        self.assertNotIn("priority", video.tasks[running["id"]])
        self.assertEqual(video.worker.cancels, 0)
        self.assertEqual(len(video.worker.starts), 1)

        video.writable = False
        self.assertIs(video.set_priority(waiting["id"], 1), False)
        self.assertNotIn("priority", video.tasks[waiting["id"]])

        video.writable = True
        video.shutdown()
        self.assertIs(video.set_priority(waiting["id"], 1), False)
        self.assertNotIn("priority", video.tasks[waiting["id"]])

    def test_set_priority_toggles_and_only_rewrites_real_changes(self):
        video = self.make_video_queue()
        task = self.enqueue_video(video, "toggle")
        changed = []
        video.changed.connect(changed.append)

        self.assertIs(video.set_priority(task["id"], 1), True)
        self.assertEqual(video.tasks[task["id"]]["priority"], 1)
        self.assertEqual(len(changed), 1)
        self.assertIs(video.set_priority(task["id"], 1), True)
        self.assertEqual(len(changed), 1, "same priority must not rewrite the task")

        self.assertIs(video.set_priority(task["id"], 0), True)
        self.assertNotIn("priority", video.tasks[task["id"]])
        self.assertEqual(len(changed), 2)
        self.assertIs(video.set_priority(task["id"], 0), True)
        self.assertEqual(len(changed), 2)
        self.assertEqual(video.tasks[task["id"]]["status"], "queued")
        self.assertEqual(video.worker.starts, [])
        self.assertEqual(len(self.persisted()), 1)
        self.assertNotIn("priority", self.persisted()[0])

    # ------------------------------------------------------------- scheduling

    def test_invalid_runtime_priority_is_ordinary(self):
        video = self.make_video_queue()
        for i, bad in enumerate((99, -1, True, "1", [])):
            task = self.enqueue_video(video, str(i))
            video.tasks[task["id"]]["priority"] = bad
        high = self.enqueue_video(video, "high", priority=1)
        video.start_next()
        self.assertEqual(video.current, high["id"])

    def test_high_priority_starts_first_and_same_level_keeps_fifo(self):
        video = self.make_video_queue()
        first = self.enqueue_video(video, "first")
        second = self.enqueue_video(video, "second")
        third = self.enqueue_video(video, "third")
        self.assertIs(video.set_priority(third["id"], 1), True)

        video.start_next()
        self.assertEqual([c["url"] for c in video.worker.starts], [third["url"]])
        self.assertEqual(video.tasks[first["id"]]["status"], "queued")
        self.assertEqual(video.tasks[second["id"]]["status"], "queued")
        video.finished({"kind": "result", "path": "third.mp4"}, third["id"])

        video.start_next()
        self.assertEqual([c["url"] for c in video.worker.starts],
                         [third["url"], first["url"]])
        video.finished({"kind": "result", "path": "first.mp4"}, first["id"])

        video.start_next()
        self.assertEqual([c["url"] for c in video.worker.starts],
                         [third["url"], first["url"], second["url"]])
        self.assertEqual(video.tasks[second["id"]]["status"], "running")

    def test_single_slot_across_lanes_prefers_the_priority_task(self):
        video = self.make_video_queue()
        video.max_active = 1
        web = self.enqueue_web(video, "web")
        clip = self.enqueue_video(video, "clip", priority=1)

        video.start_next()
        self.assertEqual([c["url"] for c in video.worker.starts], [clip["url"]])
        self.assertEqual(video.web_worker.starts, [])
        self.assertEqual(video.tasks[web["id"]]["status"], "queued")
        self.assertEqual(video.tasks[clip["id"]]["status"], "running")

        video.finished({"kind": "result", "path": "clip.mp4"}, clip["id"])
        video.start_next()
        self.assertEqual([c["url"] for c in video.web_worker.starts], [web["url"]])
        self.assertEqual(len(video.worker.starts), 1)

    def test_dual_slots_fill_priority_lanes_then_normal_lanes(self):
        video = self.make_video_queue()
        normal_video = self.enqueue_video(video, "normal-video")
        normal_web = self.enqueue_web(video, "normal-web")
        high_video = self.enqueue_video(video, "high-video", priority=1)
        high_web = self.enqueue_web(video, "high-web", priority=1)

        video.start_next()
        self.assertEqual([c["url"] for c in video.worker.starts], [high_video["url"]])
        self.assertEqual([c["url"] for c in video.web_worker.starts], [high_web["url"]])
        self.assertEqual(video.tasks[normal_video["id"]]["status"], "queued")
        self.assertEqual(video.tasks[normal_web["id"]]["status"], "queued")
        self.assertEqual(len(video.active), 2)

        video.finished({"kind": "result", "path": "high-video.mp4"}, high_video["id"])
        video.start_next()
        self.assertEqual([c["url"] for c in video.worker.starts],
                         [high_video["url"], normal_video["url"]])
        self.assertEqual(video.web_worker.starts, [{"operation": "download_web_media",
                                                    "url": high_web["url"],
                                                    "directory": str(self.dir),
                                                    "height": None}])

        video.finished({"kind": "result", "path": "high-web.mp4"}, high_web["id"])
        video.start_next()
        self.assertEqual([c["url"] for c in video.web_worker.starts],
                         [high_web["url"], normal_web["url"]])

    def test_priority_never_starts_paused_or_failed_and_never_preempts_running(self):
        video = self.make_video_queue([
            self.video_task("paused", "paused.mp4", "paused"),
            self.video_task("failed", "failed.mp4", "failed"),
        ])
        running = self.enqueue_video(video, "running")

        video.start_next()
        self.assertEqual(video.tasks[running["id"]]["status"], "running")
        self.assertIs(video.set_priority("paused", 1), True)
        self.assertIs(video.set_priority("failed", 1), True)
        self.assertEqual(video.tasks["paused"]["status"], "paused")
        self.assertEqual(video.tasks["failed"]["status"], "failed")
        self.assertEqual(video.tasks[running["id"]]["status"], "running")
        self.assertEqual(len(video.worker.starts), 1)
        self.assertEqual(video.worker.cancels, 0)

        video.start_next()
        self.assertEqual(len(video.worker.starts), 1,
                         "a paused/failed task must not start because it became priority")

    # ------------------------------------------------------------ persistence

    def test_restart_keeps_priority_and_legacy_tasks_default_to_normal(self):
        video = self.make_video_queue([
            self.video_task("legacy", "legacy.mp4", "paused"),
            self.video_task("high", "high.mp4", "paused", priority=1),
        ])
        queued = self.enqueue_video(video, "queued", priority=1)

        self.assertNotIn("priority", video.tasks["legacy"])
        self.assertEqual(video.tasks["legacy"].get("priority", 0), 0)
        self.assertEqual(video.tasks["high"]["priority"], 1)

        persisted = {task["id"]: task for task in self.persisted()}
        self.assertNotIn("priority", persisted["legacy"])
        self.assertEqual(persisted["high"]["priority"], 1)
        self.assertEqual(persisted[queued["id"]]["priority"], 1)

        h.QueueTestCase.close_video_queue(video)
        reopened = VideoQueue(self.dir)
        self.addCleanup(h.QueueTestCase.close_video_queue, reopened)
        self.assertNotIn("priority", reopened.tasks["legacy"])
        self.assertEqual(reopened.tasks["high"]["priority"], 1)
        self.assertEqual(reopened.tasks[queued["id"]]["priority"], 1)
        self.assertEqual(reopened.tasks[queued["id"]]["status"], "paused",
                         "an interrupted high-priority task is paused on restart")

        waiting = self.enqueue_video(reopened, "legacy-waiting")
        self.assertIs(reopened.set_priority(waiting["id"], 1), True)
        reopened.start_next()
        self.assertEqual([c["url"] for c in reopened.worker.starts], [waiting["url"]],
                         "the restored high task is paused, so the new priority task starts")

    def test_invalid_stored_priority_falls_back_to_normal(self):
        video = self.make_video_queue([
            self.video_task("bool", "bool.mp4", "paused", priority=True),
            self.video_task("text", "text.mp4", "paused", priority="1"),
            self.video_task("float", "float.mp4", "paused", priority=1.0),
            self.video_task("two", "two.mp4", "paused", priority=2),
            self.video_task("negative", "negative.mp4", "paused", priority=-1),
            self.video_task("null", "null.mp4", "paused", priority=None),
            self.video_task("zero", "zero.mp4", "paused", priority=0),
        ])
        for task_id in ("bool", "text", "float", "two", "negative", "null"):
            self.assertNotIn("priority", video.tasks[task_id], task_id)
            self.assertEqual(video.tasks[task_id].get("priority", 0), 0)
        self.assertEqual(video.tasks["zero"]["priority"], 0)

        for task_id in ("bool", "text", "float", "two", "negative", "null"):
            self.assertIs(video.set_priority(task_id, 1), True)
            self.assertEqual(video.tasks[task_id]["priority"], 1)

    def test_set_priority_save_failure_reports_and_rolls_back(self):
        video = self.make_video_queue()
        task = self.enqueue_video(video, "rollback")
        original = dict(video.tasks[task["id"]])
        errors = []
        video.storage_error.connect(errors.append)

        with mock.patch.object(video_queue_module, "QSaveFile", FailingSaveFile):
            self.assertIs(video.set_priority(task["id"], 1), False)

        self.assertEqual(errors, [VIDEO_STORAGE_ERROR])
        self.assertEqual(video.error, VIDEO_STORAGE_ERROR)
        self.assertEqual(video.tasks[task["id"]], original)
        self.assertNotIn("priority", video.tasks[task["id"]])
        self.assertNotIn("priority", self.persisted()[0])
        self.assertEqual(video.worker.starts, [])

        self.assertIs(video.set_priority(task["id"], 1), True)
        self.assertEqual(video.error, "")
        self.assertEqual(video.tasks[task["id"]]["priority"], 1)

    # ------------------------------------------------------------ UI controls

    def test_priority_button_enables_only_for_modifiable_local_tasks(self):
        video = self.make_video_queue([
            self.video_task("paused", "paused.mp4", "paused"),
            self.video_task("high", "high.mp4", "paused", priority=1),
            self.video_task("failed", "failed.mp4", "failed"),
            self.video_task("done", "done.mp4", "completed", percent=100),
            self.video_task("cancelled", "cancelled.mp4", "cancelled"),
        ])
        running = self.enqueue_video(video, "running")
        video.start_next()
        self.assertEqual(video.tasks[running["id"]]["status"], "running")
        waiting = self.enqueue_video(video, "waiting")
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "queued")

        for task_id in (waiting["id"], "paused", "failed"):
            self.select(panel, ("video", task_id))
            self.assertTrue(panel.priority_button.isEnabled(), task_id)
            self.assertEqual(panel.priority_button.text(), "设为优先")
        self.select(panel, ("video", "high"))
        self.assertTrue(panel.priority_button.isEnabled())
        self.assertEqual(panel.priority_button.text(), "取消优先")
        for task_id in ("done", "cancelled", running["id"]):
            self.select(panel, ("video", task_id))
            self.assertFalse(panel.priority_button.isEnabled(), task_id)
        self.select(panel, ("pan", "b1"))
        self.assertFalse(panel.priority_button.isEnabled(),
                         "priority is local-only, a pan task must stay inert")
        self.assertEqual(engine.calls, [])

    def test_priority_button_toggles_and_updates_the_row_without_starting(self):
        video = self.make_video_queue([
            self.video_task("paused", "paused.mp4", "paused"),
            self.video_task("failed", "failed.mp4", "failed", error="模拟失败"),
        ])
        waiting = self.enqueue_video(video, "waiting")
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "paused")

        self.select(panel, ("video", waiting["id"]))
        panel.priority_button.click()
        self.assertEqual(video.tasks[waiting["id"]]["priority"], 1)
        self.assertEqual(video.tasks[waiting["id"]]["status"], "queued")
        self.assertEqual(panel.priority_button.text(), "取消优先")
        self.assertEqual(panel.rows[("video", waiting["id"])][1].text(2), "优先 · 等待中")
        self.assertEqual(video.worker.starts, [])

        panel.priority_button.click()
        self.assertNotIn("priority", video.tasks[waiting["id"]])
        self.assertEqual(panel.priority_button.text(), "设为优先")
        self.assertEqual(panel.rows[("video", waiting["id"])][1].text(2), "等待中")

        for task_id, status, label in (("paused", "paused", "优先 · 已暂停"),
                                       ("failed", "failed", "优先 · 模拟失败")):
            self.select(panel, ("video", task_id))
            panel.priority_button.click()
            self.assertEqual(video.tasks[task_id]["priority"], 1)
            self.assertEqual(video.tasks[task_id]["status"], status)
            self.assertEqual(panel.rows[("video", task_id)][1].text(2), label)
            self.assertEqual(video.worker.starts, [], task_id)

        self.assertEqual(engine.calls, [], "local priority must never reach the pan engine")
        persisted = {task["id"]: task for task in self.persisted()}
        self.assertEqual(persisted[waiting["id"]].get("priority", 0), 0)
        self.assertEqual(persisted["paused"]["priority"], 1)
        self.assertEqual(persisted["failed"]["priority"], 1)
        self.assertNotIn("priority", panel.rows[("pan", "b1")][0])

    def test_priority_button_is_inert_for_pan_and_readonly_and_local_ignores_pan_offline(self):
        video = self.make_video_queue()
        waiting = self.enqueue_video(video, "waiting")
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        pan = self.add_pan(engine, "quark", "q1", "queued")

        self.select(panel, ("pan", "q1"))
        panel.priority_button.click()
        self.assertFalse(panel.priority_button.isEnabled())
        self.assertNotIn("priority", pan)
        self.assertEqual(engine.calls, [])

        video.writable = False
        panel.update_controls()
        self.select(panel, ("video", waiting["id"]))
        self.assertFalse(panel.priority_button.isEnabled())
        panel.priority_button.click()
        self.assertNotIn("priority", video.tasks[waiting["id"]])

        engine.online = False
        video.writable = True
        panel.update_controls()
        self.assertTrue(panel.priority_button.isEnabled(),
                        "a disconnected pan engine must not disable local priority")
        panel.priority_button.click()
        self.assertEqual(video.tasks[waiting["id"]]["priority"], 1)
        self.assertEqual(engine.calls, [])


if __name__ == "__main__":
    unittest.main()
