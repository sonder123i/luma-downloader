"""Persistent safe task deletion parity tests (VideoQueue + Pan RPC + QueueModel)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.controller import RealStageController
from link_downloader.video_queue import VideoQueue

_APP = QApplication.instance() or QApplication([])


class _FakePanEngine:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.on_event = None
        self.tasks_ref: dict | None = None

    def request(self, method: str, params: dict, callback=None) -> None:
        self.calls.append((method, dict(params)))
        removed: list[str] = []
        if method == "clearCompleted" and self.tasks_ref is not None:
            removed = [tid for tid, t in self.tasks_ref.items() if t.get("status") == "completed"]
        elif method == "removeMany" and self.tasks_ref is not None:
            removed = [str(tid) for tid in params.get("ids", []) if str(tid) in self.tasks_ref]
        if callback is not None:
            callback(None, None)
        if removed and self.on_event is not None:
            self.on_event("tasks", {"updated": [], "removed": removed})

    def shutdown(self) -> None:
        pass


def _make_video(queue: VideoQueue, tid: str, status: str, file_path: str = "") -> dict:
    task = {
        "id": tid,
        "provider": "video",
        "name": f"task-{tid}",
        "url": f"https://www.bilibili.com/video/BV{tid}",
        "saveDir": str(Path(file_path).parent) if file_path else "",
        "filePath": file_path,
        "status": status,
        "operation": "download",
    }
    queue.tasks[tid] = task
    queue.save()
    return task


class TaskDeleteParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="luma-del-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.data_dir = self.root / "data"
        self.data_dir.mkdir()
        self.dl_dir = self.root / "downloads"
        self.dl_dir.mkdir()

    def _new_controller(self) -> tuple[RealStageController, _FakePanEngine]:
        fake_engine = _FakePanEngine()
        ctrl = RealStageController(data_dir=self.data_dir, start_engine=False, enable_preview_jobs=False)
        fake_engine.on_event = ctrl._on_engine_event
        fake_engine.tasks_ref = ctrl._pan_tasks_raw
        ctrl._engine = fake_engine
        ctrl._engine_online = True
        self.addCleanup(ctrl.shutdown)
        return ctrl, fake_engine

    def test_clear_restart_preserves_history_and_product_location(self) -> None:
        ctrl, _ = self._new_controller()
        media = self.dl_dir / "光影.mp4"
        media.write_bytes(b"KEEP-MEDIA")
        task = _make_video(ctrl._video_queue, "film", "completed", str(media))
        key = ctrl._history_bridge.record_parsed("video", task["url"], "光影")
        self.assertTrue(ctrl._history_bridge.bind(key, task["id"]))
        self.assertEqual(ctrl._history_bridge.observe(task, "video"), "recorded")
        ctrl._reload_history_now()
        history_id = next(key for key, entry in ctrl._private_history_entries.items()
                          if any(f.task_id == "film" for f in entry.files))
        ctrl._rebuild_queue_model()
        self.assertEqual(ctrl.clearCompletedTasks(), 1)
        ctrl.shutdown()
        reopened, _ = self._new_controller()
        reopened._reload_history_now()
        self.assertNotIn("film", reopened._video_queue.tasks)
        self.assertIn(history_id, reopened._private_history_entries)
        with patch("link_downloader.next_ui.controller.QDesktopServices.openUrl") as launch:
            reopened.historyOpenFolder(history_id, "film")
            launch.assert_called_once()
            self.assertEqual(Path(launch.call_args.args[0].toLocalFile()), media.parent)
        self.assertEqual(media.read_bytes(), b"KEEP-MEDIA")

    def test_video_queue_remove_tasks_persists_keeps_files_and_guards_active(self) -> None:
        q = VideoQueue(self.data_dir)
        self.addCleanup(q.shutdown)
        media = self.dl_dir / "keep.mp4"
        media.write_bytes(b"KEEP-MEDIA")
        for tid, st in [
            ("c1", "completed"),
            ("f1", "failed"),
            ("p1", "paused"),
            ("x1", "cancelled"),
            ("s1", "skipped"),
            ("r1", "running"),
            ("q1", "queued"),
        ]:
            _make_video(q, tid, st, str(media) if tid == "c1" else "")

        # Refuse running/queued/active
        self.assertFalse(q.remove_tasks(["r1"]))
        self.assertFalse(q.remove_tasks(["q1"]))
        q.active["p1"] = (object(), object())
        self.assertFalse(q.remove_tasks(["p1"]))
        q.active.pop("p1", None)

        # Roll back atomically on OSError
        with patch.object(q, "save", side_effect=OSError("disk full")):
            self.assertFalse(q.remove_tasks(["c1", "f1"]))
        self.assertIn("c1", q.tasks)
        self.assertIn("f1", q.tasks)

        # Remove all non-running statuses persistently
        removed: list[str] = []
        q.removed.connect(removed.append)
        self.assertTrue(q.remove_tasks(["c1", "f1", "p1", "x1", "s1"]))
        self.assertEqual(removed, ["c1", "f1", "p1", "x1", "s1"])
        self.assertEqual(set(q.tasks.keys()), {"r1", "q1"})
        self.assertTrue(media.exists())
        self.assertEqual(media.read_bytes(), b"KEEP-MEDIA")

        # Survives restart
        q.shutdown()
        q2 = VideoQueue(self.data_dir)
        self.addCleanup(q2.shutdown)
        self.assertEqual(set(q2.tasks.keys()), {"r1", "q1"})

    def test_mixed_pan_removal_never_deletes_finished_files(self):
        ctrl, engine = self._new_controller()
        ctrl._pan_tasks_raw.update({"a": {"status": "completed"}, "b": {"status": "paused"},
                                    "c": {"status": "skipped"}, "d": {"status": "failed"}})
        events = []
        self.assertTrue(ctrl._remove_pan_records(["a", "b", "c", "d"], lambda *args: events.append(args)))
        self.assertEqual(engine.calls, [
            ("removeMany", {"ids": ["a", "c"], "deleteFile": False}),
            ("removeMany", {"ids": ["b", "d"], "deleteFile": True})])
        self.assertEqual(len(events), 1)

    def test_filtered_clear_preserves_hidden_local_and_cloud_records(self):
        ctrl, engine = self._new_controller()
        for name in ("keep", "match"):
            _make_video(ctrl._video_queue, name, "completed")
            ctrl._pan_tasks_raw[name] = dict(id=name, provider="quark", name=name, status="completed")
        ctrl._rebuild_queue_model()
        ctrl.downloadQueueModel.query = "match"
        self.assertEqual(ctrl.downloadQueueModel.visibleCompletedCount, 2)
        ctrl.clearVisibleCompleted()
        self.assertEqual(set(ctrl._video_queue.tasks), {"keep"})
        self.assertEqual(set(ctrl._pan_tasks_raw), {"keep"})
        self.assertEqual(engine.calls, [("removeMany", {"ids": ["match"], "deleteFile": False})])

    def test_stale_selection_and_deferred_pan_failure(self):
        ctrl, engine = self._new_controller()
        messages = []
        ctrl.toast.connect(lambda msg, level: messages.append((msg, level)))
        _make_video(ctrl._video_queue, "one", "completed")
        task = {"id": "two", "name": "two", "provider": "quark", "status": "completed"}
        ctrl._pan_tasks_raw["two"] = task
        ctrl._rebuild_queue_model()
        model = ctrl.downloadQueueModel
        model.picking = True
        model.toggleVisible()
        before = ctrl.pickedRemovableSnapshot()
        task["status"] = "paused"
        ctrl._rebuild_queue_model()
        self.assertEqual(ctrl.removePickedTasks(before), 0)
        self.assertIn("one", ctrl._video_queue.tasks)
        self.assertFalse(engine.calls)
        callbacks = []
        engine.request = lambda method, params, callback: callbacks.append(callback)
        messages.clear()
        ctrl.removePickedTasks(ctrl.pickedRemovableSnapshot())
        self.assertEqual(len(callbacks), 1)
        self.assertIn("1 项本地", messages[-1][0])
        callbacks.pop()(None, "offline")
        self.assertEqual(messages[-1][1], "warning")
        self.assertIn("two", ctrl._pan_tasks_raw)

    def test_controller_remove_task_clear_completed_and_batch(self) -> None:
        ctrl, engine = self._new_controller()
        media = self.dl_dir / "saved.mp4"
        media.write_bytes(b"SAVED")
        _make_video(ctrl._video_queue, "vc", "completed", str(media))
        _make_video(ctrl._video_queue, "vp", "paused")
        _make_video(ctrl._video_queue, "vf", "failed")
        _make_video(ctrl._video_queue, "vq", "queued")
        ctrl._pan_tasks_raw.update({
            "pc": {"id": "pc", "provider": "quark", "name": "q.7z", "status": "completed"},
            "pp": {"id": "pp", "provider": "baidu", "name": "b.7z", "status": "paused"},
            "pf": {"id": "pf", "provider": "pan123", "name": "p.exe", "status": "failed"},
            "pr": {"id": "pr", "provider": "quark", "name": "r.7z", "status": "running"},
        })
        ctrl._network_retries.plans["vf"] = (1, 999999.0)
        ctrl._rebuild_queue_model()

        # Cannot remove running/queued
        self.assertFalse(ctrl.removeTask("video:vq"))
        self.assertFalse(ctrl.removeTask("pan:pr"))
        self.assertEqual(engine.calls, [])

        # Clear completed removes video completed + calls pan clearCompleted
        n_cleared = ctrl.clearCompletedTasks()
        self.assertEqual(n_cleared, 2)
        self.assertNotIn("vc", ctrl._video_queue.tasks)
        self.assertTrue(media.exists())
        self.assertIn(("clearCompleted", {}), engine.calls)

        # Remove paused pan & failed video directly
        engine.calls.clear()
        self.assertTrue(ctrl.removeTask("pan:pp"))
        self.assertEqual(engine.calls, [("removeMany", {"ids": ["pp"], "deleteFile": True})])
        self.assertTrue(ctrl.removeTask("video:vf"))
        self.assertNotIn("vf", ctrl._video_queue.tasks)
        self.assertNotIn("vf", ctrl._network_retries.plans)

        # Offline guard for pan
        engine.calls.clear()
        ctrl._engine_online = False
        self.assertFalse(ctrl.removeTask("pan:pf"))
        self.assertEqual(engine.calls, [])

        # Multi-select batch remove (only non-running selected)
        ctrl._engine_online = True
        ctrl._rebuild_queue_model()
        qm = ctrl.downloadQueueModel
        qm.picking = True
        qm.toggleVisible()
        snap = ctrl.pickedRemovableSnapshot()
        picked = json.loads(snap)
        self.assertIn("video:vp", picked)
        self.assertIn("pan:pf", picked)
        self.assertNotIn("video:vq", picked)
        self.assertNotIn("pan:pr", picked)
        self.assertEqual(ctrl.removePickedTasks(snap), 2)
        self.assertNotIn("vp", ctrl._video_queue.tasks)
        self.assertIn(("removeMany", {"ids": ["pf"], "deleteFile": True}), engine.calls)


if __name__ == "__main__":
    unittest.main()
