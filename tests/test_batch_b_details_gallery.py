"""Offline regression tests for Batch B (DetailsPanel identity & gallery plan refresh)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtWidgets import QApplication

from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

APP = QApplication.instance() or QApplication([])


class _DummyJob(QObject):
    completed = Signal(dict)
    progress = Signal(str, object)

    def start(self, *args, **kwargs):
        pass

    def cancel(self):
        pass


class BatchBDetailsAndGalleryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.dir_a = self.root / "dir_a"
        self.dir_b = self.root / "dir_b"
        for d in (self.data, self.dir_a, self.dir_b):
            d.mkdir()
        self.store = SettingsStore(self.data / "settings.json")
        self.queue = VideoQueue(self.data, worker=_DummyJob())
        self.queue.schedule = lambda: None
        self.history = HistoryBridge(self.data)
        self.ctrl = RealStageController(
            data_dir=self.data,
            settings_store=self.store,
            video_queue=self.queue,
            history_bridge=self.history,
            job_factory=_DummyJob,
            enable_preview_jobs=False,
            start_engine=False,
        )
        self.addCleanup(self._cleanup)
        self.ctrl.updateParams({"saveDirectory": str(self.dir_a)})

        self.img_a = QImage(8, 8, QImage.Format.Format_ARGB32)
        self.img_a.fill(QColor("#ff0000"))
        self.img_b = QImage(8, 8, QImage.Format.Format_ARGB32)
        self.img_b.fill(QColor("#0000ff"))
        self.ctrl._preview_bridge._images["cover_a"] = self.img_a
        self.ctrl._preview_bridge._images["cover_b"] = self.img_b

        self.ctrl._parsed_model.append_entries([
            {
                "entryKey": "ea", "line": 1, "source": "video", "sourceLabel": "B站",
                "displayHost": "www.bilibili.com", "mode": "single", "status": "ready",
                "statusText": "已就绪", "title": "作品A", "author": "作者A",
                "coverKey": "cover_a", "canEnqueue": True,
            },
            {
                "entryKey": "eb", "line": 2, "source": "video", "sourceLabel": "B站",
                "displayHost": "www.bilibili.com", "mode": "single", "status": "ready",
                "statusText": "已就绪", "title": "作品B", "author": "作者B",
                "coverKey": "cover_b", "canEnqueue": True,
            },
            {
                "entryKey": "ec", "line": 3, "source": "video", "sourceLabel": "B站",
                "displayHost": "www.bilibili.com", "mode": "single", "status": "ready",
                "statusText": "已就绪", "title": "作品C无图", "author": "作者C",
                "coverKey": "", "canEnqueue": True,
            },
        ])

    def _cleanup(self):
        self.ctrl.shutdown()
        self.queue.shutdown()

    def test_switch_entry_never_copies_or_saves_stale_entry_details(self):
        self.ctrl.activateEntry("ea")
        d_a = self.ctrl.mediaDetails("ea")
        self.assertIn("作品A", d_a["text"])
        self.assertTrue(self.ctrl.copyMediaDetails(0))
        self.assertIn("作品A", QGuiApplication.clipboard().text())

        # Switch to B WITHOUT explicitly calling mediaDetails("eb") first.
        self.ctrl.activateEntry("eb")
        self.assertTrue(self.ctrl.copyMediaDetails(0))
        self.assertIn("作品B", QGuiApplication.clipboard().text())
        self.assertNotIn("作品A", QGuiApplication.clipboard().text())

        out_png = self.dir_a / "cover_b.png"
        self.assertTrue(self.ctrl.saveMediaPreview(str(out_png)))
        saved = QImage(str(out_png))
        self.assertEqual(saved.pixelColor(0, 0).blue(), 255)
        self.assertEqual(saved.pixelColor(0, 0).red(), 0)

        # Switch to C (no image): copy/save return False without overwriting existing file.
        self.ctrl.activateEntry("ec")
        self.assertFalse(self.ctrl.copyMediaPreview())
        before = out_png.read_bytes()
        self.assertFalse(self.ctrl.saveMediaPreview(str(out_png)))
        self.assertEqual(out_png.read_bytes(), before)

    def test_save_directory_change_recomputes_gallery_plan_and_x_gif_split(self):
        from link_downloader import product_check

        saved_file = self.dir_a / "img1.jpg"
        saved_file.write_bytes(b"img-bytes")
        stamp = product_check.fingerprint(str(saved_file))

        gallery_entry = {
            "entryKey": "gx", "line": 4, "source": "video", "sourceLabel": "X",
            "displayHost": "x.com", "mode": "gallery", "status": "ready",
            "statusText": "已就绪", "title": "X 图集", "animationFormat": "mp4",
            "canEnqueue": True,
            "subItems": [
                {"itemKey": "gallery:x:1", "number": 1, "title": "图1", "mediaKind": "image",
                 "checked": True, "selectable": True, "state": "idle"},
                {"itemKey": "gallery:x:2", "number": 2, "title": "动图2", "mediaKind": "video",
                 "animated": True, "checked": True, "selectable": True, "state": "idle"},
            ],
        }
        self.ctrl._parsed_model.append_entries([gallery_entry])
        self.ctrl._gallery_sites["gx"] = "x"
        self.ctrl._private_sub_urls["gx"] = {
            "gallery:x:1": "https://x.com/u/status/1/photo/1",
            "gallery:x:2": "https://x.com/u/status/1/video/2",
        }
        self.queue.tasks["t1"] = {
            "id": "t1", "provider": "video", "operation": "download_x_media",
            "url": "https://x.com/u/status/1/photo/1", "saveDir": str(self.dir_a),
            "status": "completed", "filePath": str(saved_file), "fileStamp": stamp,
        }
        p1 = self.ctrl.galleryPlan("all")
        self.assertEqual(p1["counts"]["saved"], 1)
        self.assertEqual(p1["counts"]["missing"], 1)

        # Changing saveDirectory recomputes galleryPlan automatically.
        self.ctrl.updateParams({"saveDirectory": str(self.dir_b)})
        p2 = self.ctrl._param_options["gallery"]
        self.assertEqual(p2["counts"]["saved"], 0)
        self.assertEqual(p2["counts"]["missing"], 2)

        # X animation toggle keeps distinct URLs for gif vs mp4.
        self.assertTrue(self.ctrl.setAnimationFormat("gx", "gif"))
        urls = self.ctrl._gallery_urls(self.ctrl._parsed_model.get_entry("gx"))
        self.assertTrue(urls["gallery:x:2"].endswith(".gif"))
        self.assertTrue(self.ctrl.setAnimationFormat("gx", "mp4"))
        urls2 = self.ctrl._gallery_urls(self.ctrl._parsed_model.get_entry("gx"))
        self.assertFalse(urls2["gallery:x:2"].endswith(".gif"))


if __name__ == "__main__":
    unittest.main()
