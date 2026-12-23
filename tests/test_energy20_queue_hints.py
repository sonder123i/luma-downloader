"""Energy 2.0 queue regression: honest paused-stageHold hint and time split.

Offline only. Uses the production QML workbench with a fake in-memory queue;
no network, account, desktop, clipboard or real engine is touched.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtQuick import QQuickItem  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.next_ui.app import create_production_engine  # noqa: E402
from link_downloader.video_queue import STAGE_REVIEW_ERROR  # noqa: E402

TITLE = "小伙在日本乡下，下班去超市捡大便宜…（完整版）"
PAUSED_AT = 1776834780000   # 13:13 local (+08:00)
DONE_AT = 1776835920000     # 13:32 local (+08:00)


def raw_task(tid, status, **extra):
    task = {
        "id": tid, "provider": "video", "name": TITLE, "status": status,
        "operation": "download", "percent": 100 if status == "completed" else 0,
        "transfer": {"downloaded_bytes": 91122944 if status == "completed" else 0,
                     "total_bytes": 91122944},
    }
    task.update(extra)
    return task


class Energy20QueueHintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine, self.ctrl, self.win, self.provider, self.warnings = create_production_engine(
            data_dir=Path(tmp.name), start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=1200, height=880, hide_offscreen_window=True,
        )
        self.addCleanup(self.close_engine)
        paused = self.ctrl._normalize_real_task(raw_task(
            "p1", "paused", error=STAGE_REVIEW_ERROR, stageHold=True,
            updatedAtMs=PAUSED_AT), "video")
        done = self.ctrl._normalize_real_task(raw_task(
            "c1", "completed", verified=True, height=360, completedAtMs=DONE_AT), "video")
        self.paused, self.done = paused, done
        self.ctrl.downloadQueueModel.load_tasks([paused, done], selected_key="video:p1")
        self.ctrl._sync_queue_derived()
        self.ctrl.navigate("queue")
        self.app.processEvents()

    def close_engine(self):
        self.ctrl.shutdown()
        self.win.close()
        self.engine.deleteLater()
        self.app.processEvents()
        self.assertFalse(self.warnings, self.warnings)

    def walk(self, item):
        yield item
        for child in item.childItems():
            yield from self.walk(child)

    def find(self, name):
        tasks = self.win.findChild(QQuickItem, "queueTasks")
        self.assertIsNotNone(tasks)
        return next((i for i in self.walk(tasks) if i.objectName() == name), None)

    def meta(self, key):
        item = self.find("queueMeta-" + key)
        self.assertIsNotNone(item, key)
        return str(item.property("text") or "")

    def test_stage_hold_roles_are_honest(self):
        self.assertTrue(self.paused["stageHold"])
        self.assertIn("暂存已保留", self.paused["errorHint"])
        self.assertIn("未重新下载", self.paused["recoveryText"])
        self.assertEqual(self.paused["activityAtMs"], PAUSED_AT)
        self.assertFalse(self.done["stageHold"])
        self.assertEqual(self.done["activityAtMs"], DONE_AT)

    def test_stage_hold_row_shows_label_reason_and_time(self):
        text = self.meta("video:p1")
        self.assertIn("上次中断 · 待核查", text)
        self.assertIn("暂存已保留，未重新下载", text)
        self.assertIn("13:13", text)
        self.assertNotIn("从头下载", text)

    def test_completed_row_shows_time_quality_and_check(self):
        text = self.meta("video:c1")
        self.assertIn("已完成 · 校验通过", text)
        self.assertIn("13:32", text)
        self.assertIn("360p", text)
        self.assertIn("86.9 MiB", text)

    def test_warning_tint_keeps_text_readable(self):
        item = self.find("queueMeta-video:p1")
        self.assertIsNotNone(item)
        color = item.property("color")
        self.assertIsNotNone(color)
        self.assertNotEqual(color.name().lower(), "#a5a5a5")


if __name__ == "__main__":
    unittest.main()
