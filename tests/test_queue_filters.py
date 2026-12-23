"""Offline acceptance tests for the C13 queue search and filter controls.

The suite reuses the fake download job, fake pan engine and temporary-directory
fixture from ``test_queue_regression``.  It runs against the offscreen Qt
platform, never signs in to a cloud drive, never starts the real pan engine and
never touches the user's application data.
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
    spec = importlib.util.spec_from_file_location("c13_queue_regression", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


h = _load_regression_fixture()

from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.video_queue import VIDEO_STORAGE_ERROR, VideoQueue  # noqa: E402


SCRATCH = ROOT / ".tmp" / "c13-tests"
_APP = None


def setUpModule():
    global _APP
    SCRATCH.mkdir(parents=True, exist_ok=True)
    h.setUpModule()
    _APP = h._APP
    if _APP.platformName() != "offscreen":
        raise RuntimeError(f"expected the offscreen Qt platform, got {_APP.platformName()!r}")


class FailingSaveFile:
    """A QSaveFile stand-in whose final commit fails once."""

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


class QueueFiltersTest(unittest.TestCase):
    def setUp(self):
        # The regression fixture removes its temporary directory after every
        # queue has released its QLockFile; the same cleanup order applies here.
        self.dir = Path(tempfile.mkdtemp(prefix="queue-filters-", dir=str(SCRATCH)))
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))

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

    def write_tasks(self, tasks):
        (self.dir / "video-tasks.json").write_text(
            json.dumps({"tasks": tasks}, ensure_ascii=False), encoding="utf-8"
        )

    def video_task(self, task_id, name, status, *, percent=0, error=""):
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
        return task

    def add_pan(self, engine, provider, task_id, status="failed", *, name=None):
        extra = {"name": name} if name else {}
        task = h.pan_task(provider, task_id, status, **extra)
        engine.event.emit("tasks", {"updated": [task]})
        return task

    @staticmethod
    def select(panel, key):
        panel.tasks.setCurrentItem(panel.rows[key][1])
        return panel.rows[key][1]

    @staticmethod
    def visible(panel):
        return {key for key, (_, row) in panel.rows.items() if not row.isHidden()}

    @staticmethod
    def set_filter(combo, data):
        if data is None:
            combo.setCurrentIndex(0)
            return
        index = combo.findData(data)
        if index < 0:
            raise AssertionError(f"filter option {data!r} is missing")
        combo.setCurrentIndex(index)

    def persisted(self):
        return json.loads((self.dir / "video-tasks.json").read_text(encoding="utf-8"))["tasks"]

    def test_filter_widgets_expose_internal_values(self):
        panel = self.make_queue(self.make_video_queue(), self.make_pan_engine())
        self.assertEqual(panel.query.placeholderText(), "搜索文件名")
        self.assertIsNone(panel.source_filter.itemData(0))
        self.assertIsNone(panel.status_filter.itemData(0))
        for provider in ("video", "baidu", "quark"):
            self.assertGreaterEqual(panel.source_filter.findData(provider), 0)
        for status in ("failed", "queued", "running", "completed", "skipped"):
            self.assertGreaterEqual(panel.status_filter.findData(status), 0)
        self.assertEqual(panel.counter.text(), "0 / 0")
        self.assertFalse(panel.retry_failed_button.isEnabled())

    def test_query_matches_names_ignoring_case(self):
        video = self.make_video_queue([
            self.video_task("v1", "春节档.MP4", "failed", error="模拟失败"),
            self.video_task("v2", "Movie-Clip.mp4", "completed", percent=100),
            self.video_task("v3", "holiday.mkv", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "failed", name="Movie-网盘.bin")

        self.assertEqual(self.visible(panel), {
            ("video", "v1"), ("video", "v2"), ("video", "v3"), ("pan", "b1"),
        })
        self.assertEqual(panel.counter.text(), "4 / 4")

        panel.query.setText("MoViE")
        self.assertEqual(self.visible(panel), {("video", "v2"), ("pan", "b1")})
        self.assertEqual(panel.counter.text(), "2 / 4")

        panel.query.setText("春节")
        self.assertEqual(self.visible(panel), {("video", "v1")})
        self.assertEqual(panel.counter.text(), "1 / 4")

        panel.query.setText("missing-name")
        self.assertEqual(self.visible(panel), set())
        self.assertEqual(panel.counter.text(), "0 / 4")
        self.assertFalse(panel.retry_failed_button.isEnabled())
        self.assertEqual(video.tasks["v1"]["status"], "failed")
        self.assertEqual(engine.calls, [])

        panel.query.clear()
        self.assertEqual(len(self.visible(panel)), 4)

    def test_status_and_source_filters_intersect_immediately(self):
        video = self.make_video_queue([
            self.video_task("v-failed", "local-failed.mp4", "failed", error="模拟失败"),
            self.video_task("v-paused", "local-paused.mp4", "paused"),
            self.video_task("v-done", "local-done.mp4", "completed", percent=100),
        ])
        engine = self.make_pan_engine()
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b-failed", "failed")
        self.add_pan(engine, "baidu", "b-running", "running")
        self.add_pan(engine, "quark", "q-failed", "failed")

        self.set_filter(panel.status_filter, "failed")
        self.assertEqual(self.visible(panel), {
            ("video", "v-failed"), ("pan", "b-failed"), ("pan", "q-failed"),
        })

        self.set_filter(panel.source_filter, "baidu")
        self.assertEqual(self.visible(panel), {("pan", "b-failed")})

        self.set_filter(panel.status_filter, None)
        self.assertEqual(self.visible(panel), {("pan", "b-failed"), ("pan", "b-running")})

        self.set_filter(panel.status_filter, "failed")
        self.assertEqual(self.visible(panel), {("pan", "b-failed")})
        self.assertEqual(panel.counter.text(), "1 / 6")

        self.set_filter(panel.source_filter, "video")
        self.set_filter(panel.status_filter, "failed")
        self.assertEqual(self.visible(panel), {("video", "v-failed")})

        panel.query.setText("quark")
        self.assertEqual(self.visible(panel), set(), "the three filters must intersect")

        panel.query.clear()
        self.set_filter(panel.source_filter, None)
        self.set_filter(panel.status_filter, None)
        self.assertEqual(self.visible(panel), {
            ("video", "v-failed"), ("video", "v-paused"), ("video", "v-done"),
            ("pan", "b-failed"), ("pan", "b-running"), ("pan", "q-failed"),
        })

    def test_hidden_selection_is_cleared_and_controls_stop(self):
        video = self.make_video_queue([
            self.video_task("v1", "本地失败.mp4", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "queued")

        self.select(panel, ("pan", "b1"))
        self.assertTrue(panel.pause_button.isEnabled())
        self.assertFalse(panel.pause_button.isHidden())

        self.set_filter(panel.source_filter, "video")
        self.assertTrue(panel.rows[("pan", "b1")][1].isHidden())
        self.assertIsNone(panel.tasks.currentItem())
        self.assertEqual(panel.selected(), {})
        self.assertFalse(panel.pause_button.isEnabled())
        self.assertFalse(panel.resume_button.isEnabled())
        self.assertFalse(panel.cancel_button.isEnabled())
        self.assertFalse(panel.open_button.isEnabled())
        panel.pause_button.click()
        self.assertEqual(engine.calls, [], "a hidden pan row must not be operable")

        self.set_filter(panel.source_filter, None)
        self.assertFalse(panel.rows[("pan", "b1")][1].isHidden())
        self.assertIsNone(panel.tasks.currentItem(), "clearing a filter must not reselect")

        self.select(panel, ("video", "v1"))
        self.assertTrue(panel.resume_button.isEnabled())
        self.set_filter(panel.status_filter, "queued")
        self.assertIsNone(panel.tasks.currentItem())
        self.assertFalse(panel.resume_button.isEnabled())
        panel.resume_button.click()
        self.assertEqual(video.tasks["v1"]["status"], "failed")

    def test_updates_are_refiltered_without_rebuilding_rows(self):
        video = self.make_video_queue()
        panel = self.make_queue(video, self.make_pan_engine())
        self.set_filter(panel.status_filter, "failed")

        task = video.enqueue(url="https://video.example.test/dynamic", name="动态失败.mp4",
                             directory=str(self.dir), height=720)
        self.assertIsNotNone(task)
        row = panel.rows[("video", task["id"])][1]
        self.assertTrue(row.isHidden())
        self.assertEqual(panel.counter.text(), "0 / 1")

        video.start_next()
        self.assertTrue(row.isHidden())
        video.finished({"kind": "error", "text": "模拟失败"})
        self.assertFalse(row.isHidden())
        self.assertEqual(panel.counter.text(), "1 / 1")
        self.assertIn("(1)", panel.retry_failed_button.text())
        self.assertTrue(panel.retry_failed_button.isEnabled())

        panel.query.setText("never-matches")
        self.assertTrue(row.isHidden())
        self.assertFalse(panel.retry_failed_button.isEnabled())
        panel.query.clear()
        self.assertFalse(row.isHidden())

        # A pan row is filtered by the same rules when the engine reports a
        # status change for an already visible key.
        self.set_filter(panel.source_filter, "baidu")
        self.assertEqual(self.visible(panel), set())
        self.add_pan(panel.engine, "baidu", "b-dyn", "queued")
        self.assertTrue(panel.rows[("pan", "b-dyn")][1].isHidden())
        self.add_pan(panel.engine, "baidu", "b-dyn", "failed")
        self.assertFalse(panel.rows[("pan", "b-dyn")][1].isHidden())
        self.assertEqual(self.visible(panel), {("pan", "b-dyn")})

    def test_retry_button_only_retries_the_filtered_failures(self):
        video = self.make_video_queue([
            self.video_task("a", "Alpha.MP4", "failed", percent=45, error="旧错误"),
            self.video_task("b", "beta.mp4", "failed", error="旧错误"),
        ])
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "pan-alpha", "failed", name="alpha-net.bin")
        self.add_pan(engine, "quark", "gamma", "failed", name="gamma.bin")

        self.set_filter(panel.status_filter, "failed")
        panel.query.setText("alpha")
        self.assertEqual(self.visible(panel), {("video", "a"), ("pan", "pan-alpha")})
        self.assertIn("(2)", panel.retry_failed_button.text())
        self.assertTrue(panel.retry_failed_button.isEnabled())

        panel.retry_failed_button.click()

        self.assertEqual(video.tasks["a"]["status"], "queued")
        self.assertEqual(video.tasks["a"]["percent"], 0)
        self.assertEqual(video.tasks["a"]["error"], "")
        self.assertEqual(video.tasks["b"]["status"], "failed")
        self.assertEqual([call for call in engine.calls if call[0] == "resumeMany"],
                         [("resumeMany", {"ids": ["pan-alpha"]})])
        self.assertEqual(panel.rows[("pan", "pan-alpha")][0]["status"], "failed")
        self.assertEqual(panel.rows[("pan", "gamma")][0]["status"], "failed")
        self.assertIn("本地已重新排队 1 项。", panel.notice.text())
        self.assertIn("已提交 1 项网盘重试请求。", panel.notice.text())
        self.assertEqual(panel.notice.property("state"), "")
        # The retried local row no longer matches the failed filter and the
        # hidden failures stay out of the count.
        self.assertEqual(self.visible(panel), {("pan", "pan-alpha")})
        self.assertIn("(1)", panel.retry_failed_button.text())
        persisted = {task["id"]: task["status"] for task in self.persisted()}
        self.assertEqual(persisted, {"a": "queued", "b": "failed"})

    def test_retry_respects_the_source_filter_for_local_failures(self):
        video = self.make_video_queue([
            self.video_task("l1", "local-one.mp4", "failed", error="模拟失败"),
            self.video_task("l2", "local-two.mp4", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "failed")

        self.set_filter(panel.source_filter, "baidu")
        self.assertEqual(self.visible(panel), {("pan", "b1")})
        panel.retry_failed_button.click()

        self.assertEqual(video.tasks["l1"]["status"], "failed")
        self.assertEqual(video.tasks["l2"]["status"], "failed")
        self.assertEqual([call for call in engine.calls if call[0] == "resumeMany"],
                         [("resumeMany", {"ids": ["b1"]})])
        self.assertIn("本地已重新排队 0 项。", panel.notice.text())

    def test_cross_source_same_id_is_retried_separately(self):
        video = self.make_video_queue([
            self.video_task("shared", "same-name.mp4", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "shared", "failed", name="same-name.bin")
        self.assertIn(("video", "shared"), panel.rows)
        self.assertIn(("pan", "shared"), panel.rows)

        self.set_filter(panel.status_filter, "failed")
        panel.query.setText("same")
        self.assertEqual(self.visible(panel), {("video", "shared"), ("pan", "shared")})

        panel.retry_failed_button.click()
        self.assertEqual(video.tasks["shared"]["status"], "queued")
        self.assertEqual([call for call in engine.calls if call[0] == "resumeMany"],
                         [("resumeMany", {"ids": ["shared"]})])

        self.add_pan(engine, "baidu", "shared", "running")
        self.assertEqual(panel.rows[("pan", "shared")][0]["status"], "running")
        self.assertEqual(panel.rows[("video", "shared")][0]["status"], "queued")

    def test_offline_pan_failures_are_left_alone(self):
        video = self.make_video_queue([
            self.video_task("local", "local.mp4", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "remote", "failed")
        self.assertFalse(engine.online)

        panel.retry_failed_button.click()

        self.assertEqual(video.tasks["local"]["status"], "queued")
        self.assertEqual(engine.calls, [], "an offline engine must not receive requests")
        self.assertEqual(panel.rows[("pan", "remote")][0]["status"], "failed")
        self.assertIn("网盘引擎未连接，网盘任务未重试。", panel.notice.text())
        self.assertEqual(panel.notice.property("state"), "error")

    def test_empty_result_never_calls_the_engine(self):
        video = self.make_video_queue([
            self.video_task("v1", "only.mp4", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "failed")

        panel.query.setText("no-such-file")
        self.assertEqual(self.visible(panel), set())
        self.assertEqual(panel.counter.text(), "0 / 2")
        self.assertIn("(0)", panel.retry_failed_button.text())
        self.assertFalse(panel.retry_failed_button.isEnabled())
        self.assertTrue(panel.notice.isHidden())

        panel.retry_failed_button.click()
        self.assertEqual(engine.calls, [])
        self.assertEqual(video.tasks["v1"]["status"], "failed")
        self.assertEqual(panel.rows[("pan", "b1")][0]["status"], "failed")
        self.assertTrue(panel.notice.isHidden())

    def test_local_retry_failed_changes_only_failed_tasks(self):
        video = self.make_video_queue([
            self.video_task("f1", "f1.mp4", "failed", percent=45, error="旧错误"),
            self.video_task("f2", "f2.mp4", "failed", percent=70, error="旧错误"),
            self.video_task("p1", "p1.mp4", "paused"),
            self.video_task("c1", "c1.mp4", "completed", percent=100),
            self.video_task("s1", "s1.mp4", "skipped"),
        ])
        changed = []
        video.changed.connect(changed.append)

        self.assertEqual(video.retry_failed({"f1", "f2", "p1", "c1", "s1", "missing"}),
                         {"f1", "f2"})
        self.assertEqual(video.tasks["f1"]["status"], "queued")
        self.assertEqual(video.tasks["f1"]["percent"], 0)
        self.assertEqual(video.tasks["f1"]["error"], "")
        self.assertEqual(video.tasks["f2"]["status"], "queued")
        self.assertEqual(video.tasks["p1"]["status"], "paused")
        self.assertEqual(video.tasks["c1"]["status"], "completed")
        self.assertEqual(video.tasks["s1"]["status"], "skipped")
        self.assertEqual([task["id"] for task in changed], ["f1", "f2"])

        persisted = {task["id"]: task["status"] for task in self.persisted()}
        self.assertEqual(persisted, {
            "f1": "queued", "f2": "queued", "p1": "paused",
            "c1": "completed", "s1": "skipped",
        })

        changed.clear()
        self.assertEqual(video.retry_failed({"p1", "c1", "s1", "missing"}), set())
        self.assertEqual(changed, [])
        self.assertEqual(video.tasks["p1"]["status"], "paused")

    def test_retry_failed_save_failure_rolls_the_batch_back(self):
        video = self.make_video_queue([
            self.video_task("f1", "f1.mp4", "failed", percent=33, error="原错误"),
            self.video_task("f2", "f2.mp4", "failed", percent=66, error="原错误"),
        ])
        errors = []
        video.storage_error.connect(errors.append)

        with mock.patch.object(video_queue_module, "QSaveFile", FailingSaveFile):
            self.assertEqual(video.retry_failed({"f1", "f2"}), set())

        self.assertEqual(errors, [VIDEO_STORAGE_ERROR])
        self.assertEqual(video.error, VIDEO_STORAGE_ERROR)
        self.assertEqual(video.tasks["f1"]["status"], "failed")
        self.assertEqual(video.tasks["f1"]["percent"], 33)
        self.assertEqual(video.tasks["f1"]["error"], "原错误")
        self.assertEqual(video.tasks["f2"]["status"], "failed")
        persisted = {task["id"]: task["status"] for task in self.persisted()}
        self.assertEqual(persisted, {"f1": "failed", "f2": "failed"})

        # The rollback leaves the queue usable; a later save can still commit.
        self.assertEqual(video.retry_failed({"f1"}), {"f1"})
        self.assertEqual(video.error, "")
        self.assertEqual(video.tasks["f1"]["status"], "queued")

    def test_unfiltered_queue_keeps_its_old_behaviour(self):
        video = self.make_video_queue([
            self.video_task("v1", "local.mp4", "failed", error="模拟失败"),
        ])
        engine = self.make_pan_engine()
        engine.online = True
        panel = self.make_queue(video, engine)
        self.add_pan(engine, "baidu", "b1", "queued")

        self.assertEqual(panel.counter.text(), "2 / 2")
        self.assertEqual(self.visible(panel), {("video", "v1"), ("pan", "b1")})
        self.assertTrue(panel.query.text() == "")
        self.assertIsNone(panel.source_filter.currentData())
        self.assertIsNone(panel.status_filter.currentData())

        self.select(panel, ("pan", "b1"))
        self.assertTrue(panel.pause_button.isEnabled())
        panel.pause_button.click()
        self.assertEqual(engine.calls[-1], ("pause", {"id": "b1"}))
        self.assertEqual(self.visible(panel), {("video", "v1"), ("pan", "b1")})

        self.select(panel, ("video", "v1"))
        self.assertTrue(panel.resume_button.isEnabled())
        panel.resume_button.click()
        self.assertEqual(video.tasks["v1"]["status"], "queued")

        engine.event.emit("tasks", {"removed": ["b1"]})
        self.assertNotIn(("pan", "b1"), panel.rows)
        self.assertEqual(panel.counter.text(), "1 / 1")


if __name__ == "__main__":
    unittest.main()
