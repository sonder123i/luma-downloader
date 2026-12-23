"""C18 / E01: queue table and selected card present only measured progress.

Reuses the offscreen fake-job / fake-engine fixtures from test_queue_regression.
No desktop window, clipboard, account, real engine or network is used.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path

# Force the headless platform before Qt is imported by the fixture module.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_fixture():
    path = Path(__file__).with_name("test_queue_regression.py")
    spec = importlib.util.spec_from_file_location("c18_queue_regression", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


h = _load_fixture()

from PySide6.QtWidgets import QApplication  # noqa: E402
from link_downloader.media_binding import queue_snapshot  # noqa: E402
from link_downloader.media_presentation import MediaPresentation  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    h.setUpModule()
    _APP = h._APP
    if _APP.platformName() != "offscreen":
        raise RuntimeError(f"expected the offscreen Qt platform, got {_APP.platformName()!r}")


class QueuePhaseTest(unittest.TestCase):
    def setUp(self):
        self.case = h.QueueTestCase()
        self.case.setUp()
        # LIFO: queues are released before the temporary directory is removed.
        self.addCleanup(self.case.doCleanups)
        self.video = self.case.make_video_queue()
        self.engine = self.case.make_pan_engine()
        self.engine.online = True
        self.panel = self.case.make_queue(self.video, self.engine)

    def row(self, key):
        return self.panel.rows[key][1]

    def select(self, key):
        self.panel.tasks.setCurrentItem(self.row(key))

    def add_pan(self, provider, task_id, status="running", **extra):
        task = h.pan_task(provider, task_id, status, **extra)
        self.engine.event.emit("tasks", {"updated": [task]})
        return task

    def test_columns_cover_the_e01_fields_without_moving_status_or_percent(self):
        self.assertEqual(
            [self.panel.tasks.headerItem().text(i) for i in range(self.panel.tasks.columnCount())],
            ["文件", "来源", "状态", "进度", "质量", "传输", "保存位置"],
        )
        clip = self.case.enqueue_video(self.video, "画质.mp4")
        self.assertEqual(self.row(("video", clip["id"])).text(4), "720p")
        self.assertEqual(self.row(("video", clip["id"])).text(6), str(self.case.dir))

        limited = self.video.enqueue(url="https://video.example.test/limited", name="limit.mp4",
                                     directory=str(self.case.dir), height=None, height_limit=480)
        self.assertEqual(self.row(("video", limited["id"])).text(4), "≤ 480p")
        audio = self.video.enqueue(url="https://video.example.test/audio", name="audio.mp3",
                                   directory=str(self.case.dir), height=None,
                                   operation="download_audio")
        self.assertEqual(self.row(("video", audio["id"])).text(4), "仅音频")
        self.add_pan("baidu", "b1")
        self.assertEqual(self.row(("pan", "b1")).text(1), "百度网盘")
        self.assertEqual(self.row(("pan", "b1")).text(4), "—")

    def test_video_phases_and_unknown_percent(self):
        task = self.case.enqueue_video(self.video, "阶段.mp4")
        key = ("video", task["id"])
        self.assertEqual(self.row(key).text(2), "等待中")
        self.assertEqual(self.row(key).text(3), "0%", "a real queued zero stays visible")
        self.video.start_next()
        self.assertEqual(self.row(key).text(2), "正在准备下载…")
        self.assertEqual(self.row(key).text(3), "—", "preparing has no measured percent")

        self.video.worker.transfer = dict(downloaded_bytes=10000000, total_bytes=20000000,
                                          speed=2250000)
        self.video.worker.progress.emit("正在下载视频…", 50)
        self.select(key)
        self.assertEqual(self.row(key).text(2), "正在下载视频…")
        self.assertIn("50%", self.row(key).text(3))
        self.assertIn("MiB/s", self.row(key).text(3))
        self.assertIn("9.5 MiB / 19.1 MiB", self.row(key).text(5))
        self.assertIn("预计剩余", self.row(key).text(5))
        self.assertNotIn("/s", self.row(key).text(5), "speed belongs to the percent column")

        self.video.worker.transfer = {}
        self.video.worker.progress.emit("正在处理文件…", None)
        self.assertEqual(self.row(key).text(2), "正在处理文件…", "use the worker's real stage")
        self.assertEqual(self.row(key).text(3), "—")
        self.assertEqual(self.row(key).text(5), "")
        self.assertEqual(self.panel.media_card.item.progress, None)
        self.assertEqual(self.panel.media_card.item.status_text, "正在处理文件…")

    def test_terminal_rows_drop_stale_progress(self):
        done = self.video.enqueue(url="https://video.example.test/done", name="done.mp4",
                                  directory=str(self.case.dir), height=720)
        self.video.commit_task(dict(done, status="completed", percent=100, phase=""))
        done_key = ("video", done["id"])
        self.assertEqual(self.row(done_key).text(3), "100%")

        failed = self.case.enqueue_video(self.video, "failed.mp4")
        self.video.commit_task(dict(failed, status="failed", percent=0, error="模拟失败"))
        failed_key = ("video", failed["id"])
        self.assertEqual(self.row(failed_key).text(2), "模拟失败")
        self.assertEqual(self.row(failed_key).text(3), "—")
        self.select(failed_key)
        self.assertIsNone(self.panel.media_card.item.progress)
        self.assertEqual(self.panel.media_card.item.state, "failed")

        cancelled = self.case.enqueue_video(self.video, "cancelled.mp4")
        self.video.commit_task(dict(cancelled, status="cancelled", percent=0))
        self.assertEqual(self.row(("video", cancelled["id"])).text(3), "—")
        skipped = self.case.enqueue_video(self.video, "skipped.mp4")
        self.video.commit_task(dict(skipped, status="skipped", percent=0, phase="同名已跳过"))
        self.assertEqual(self.row(("video", skipped["id"])).text(3), "—")

        self.add_pan("quark", "q-done", "completed", downloaded=500, verified=True)
        self.assertEqual(self.row(("pan", "q-done")).text(3), "100% · 校验通过")
        self.assertEqual(self.row(("pan", "q-done")).text(5), "")

    def test_pan_keeps_real_bytes_and_knows_when_total_is_missing(self):
        self.add_pan("baidu", "b-run", "running", downloaded=500, size=1000, speed=1024)
        key = ("pan", "b-run")
        self.assertEqual(self.row(key).text(3), "50% · 1.0 KiB/s")
        self.assertIn("500 B / 1000 B", self.row(key).text(5))
        self.assertEqual(self.row(key).text(5).count("/s"), 0)
        self.select(key)
        self.assertEqual(self.panel.media_card.item.state, "downloading")
        self.assertEqual(self.panel.media_card.item.platform, "百度网盘")
        self.assertAlmostEqual(self.panel.media_card.item.progress, 0.5)
        self.assertFalse(self.panel.media_card.isHidden())

        self.add_pan("quark", "q-unknown", "running", downloaded=500, size=-1, speed=1024)
        unknown = ("pan", "q-unknown")
        self.assertEqual(self.row(unknown).text(3), "500 B · 1.0 KiB/s")
        self.assertEqual(self.row(unknown).text(5), "已下载 500 B")
        self.select(unknown)
        self.assertIsNone(self.panel.media_card.item.progress)

        self.add_pan("baidu", "b-zero", "queued", downloaded=0, size=1000)
        self.assertEqual(self.row(("pan", "b-zero")).text(3), "0%", "real zero is kept")
        self.assertEqual(self.row(("pan", "b-zero")).text(5), "0 B / 1000 B")

    def test_card_quality_comes_from_the_task_not_the_result_page(self):
        original = MediaPresentation(row_id="t1", revision=1, title="样片", state="ready",
                                     quality="1080p", size_bytes=999999)
        task = dict(provider="video", id="t1", name="样片.mp4", status="running",
                    height=720, percent=45, phase="正在下载视频…")
        item = queue_snapshot(task, original, "正在下载视频…")
        self.assertEqual(item.quality, "720p")
        self.assertEqual(item.size_bytes, 999999)
        self.assertAlmostEqual(item.progress, 0.45)

        audio = dict(task, operation="download_audio", height=None, id="t2")
        item = queue_snapshot(audio, original, "下载中")
        self.assertEqual(item.quality, "仅音频")
        self.assertIsNone(item.size_bytes)

        default = dict(task, height=None, id="t3")
        self.assertEqual(queue_snapshot(default, original, "等待中").quality, "自动最佳")

        pan = h.pan_task("quark", "q1", "paused", downloaded=10, size=100)
        item = queue_snapshot(pan, None, "已暂停", platform="夸克网盘")
        self.assertEqual(item.title, "quark-q1.bin")
        self.assertEqual(item.platform, "夸克网盘")
        self.assertEqual(item.size_bytes, 100)
        self.assertAlmostEqual(item.progress, 0.1)

    def test_empty_selection_hides_the_card(self):
        self.panel.tasks.setCurrentItem(None)
        self.assertIsNone(self.panel.media_card.item)
        self.assertTrue(self.panel.media_card.isHidden())


if __name__ == "__main__":
    unittest.main()
