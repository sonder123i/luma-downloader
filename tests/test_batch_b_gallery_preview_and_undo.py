"""Offline regression tests for GalleryPreviewBridge, EpisodeListModel undo, and Esc layering."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QByteArray, QObject, QProcess, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.gallery_preview import GalleryPreviewBridge
from link_downloader.next_ui.image_provider import StageImageProvider
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

APP = QApplication.instance() or QApplication([])


def _pixel_frame(r: int, g: int, b: int) -> dict:
    img = QImage(4, 4, QImage.Format.Format_RGBA8888)
    img.fill(QColor(r, g, b, 255))
    raw = bytes(img.constBits())[: img.width() * img.height() * 4]
    return {
        "kind": "pixels",
        "width": 4,
        "height": 4,
        "rgba": base64.b64encode(raw).decode("ascii"),
    }


class _FakeProc(QObject):
    readyReadStandardOutput = Signal()
    readyReadStandardError = Signal()
    finished = Signal(int, int)
    errorOccurred = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.writes: list[dict] = []
        self._out = bytearray()
        self._state = QProcess.ProcessState.NotRunning
        self.killed = False

    def start(self):
        self._state = QProcess.ProcessState.Running
        self.emit_json({"kind": "ready", "pid": 12345})

    def write(self, data: bytes):
        self.writes.append(json.loads(data.decode("utf-8")))

    def readAllStandardOutput(self) -> QByteArray:
        out = QByteArray(bytes(self._out))
        self._out.clear()
        return out

    def readAllStandardError(self) -> QByteArray:
        return QByteArray()

    def closeWriteChannel(self):
        pass

    def state(self):
        return self._state

    def kill(self):
        self.killed = True
        self._state = QProcess.ProcessState.NotRunning

    def waitForFinished(self, _ms=0):
        return True

    def emit_json(self, payload: dict):
        self._out.extend(json.dumps(payload).encode("utf-8") + b"\n")
        self.readyReadStandardOutput.emit()


class GalleryPreviewBridgeTest(unittest.TestCase):
    def setUp(self):
        self.procs: list[_FakeProc] = []
        self.provider = StageImageProvider(max_covers=16)

        def factory(parent):
            p = _FakeProc(parent)
            self.procs.append(p)
            return p

        self.bridge = GalleryPreviewBridge(self.provider, process_factory=factory)
        self.updates: list[tuple[str, str, str, str]] = []
        self.previews: list[dict] = []
        self.bridge.thumbUpdated.connect(lambda *args: self.updates.append(args))
        self.bridge.previewUpdated.connect(lambda payload: self.previews.append(payload))
        self.items = [
            {"itemKey": "gallery:x:1", "selection": "image.1", "title": "图1", "mediaKind": "image"},
            {"itemKey": "gallery:x:2", "selection": "image.2", "title": "图2", "mediaKind": "image"},
            {"itemKey": "gallery:x:3", "selection": "audio.3", "title": "音3", "mediaKind": "audio"},
            {"itemKey": "gallery:x:4", "selection": "image.4", "title": "图4", "mediaKind": "image"},
        ]

    def test_lazy_visible_request_skips_audio_and_caches(self):
        self.assertTrue(self.bridge.bind_post("gx1", "x", "https://x.com/u/status/1", self.items))
        queued = self.bridge.request_thumbs("gx1", ["gallery:x:1", "gallery:x:3"])
        self.assertEqual(queued, 1)  # audio skipped
        proc = self.procs[0]
        # writes[0] is session header, writes[1] is thumb request for image.1 only
        self.assertEqual(proc.writes[1], {"selection": "image.1", "large": False})
        proc.emit_json(_pixel_frame(255, 0, 0))
        self.assertEqual(self.bridge.thumb_map("gx1")["gallery:x:1"]["state"], "ready")
        # Already ready -> never re-requested
        self.assertEqual(self.bridge.request_thumbs("gx1", ["gallery:x:1"]), 0)

    def test_retry_after_corrupt_image_and_large_preview(self):
        self.bridge.bind_post("gx1", "x", "https://x.com/u/status/1", self.items)
        self.bridge.request_thumbs("gx1", ["gallery:x:2"])
        proc = self.procs[0]
        proc.emit_json({"kind": "pixels"})  # empty/corrupt
        self.assertEqual(self.bridge.thumb_map("gx1")["gallery:x:2"]["state"], "failed")
        self.assertTrue(self.bridge.retry_thumb("gx1", "gallery:x:2"))
        proc.emit_json(_pixel_frame(0, 255, 0))
        self.assertEqual(self.bridge.thumb_map("gx1")["gallery:x:2"]["state"], "ready")

        # Request large preview
        self.assertTrue(self.bridge.request_preview("gx1", "gallery:x:1"))
        self.assertEqual(self.bridge.preview_state["state"], "loading")
        proc.emit_json(_pixel_frame(0, 0, 255))
        self.assertEqual(self.bridge.preview_state["state"], "ready")
        self.assertTrue(self.bridge.preview_state["imageUrl"].startswith("image://stage/gallery/"))

    def test_post_switch_drops_late_response(self):
        self.bridge.bind_post("gx1", "x", "https://x.com/u/status/1", self.items)
        self.bridge.request_thumbs("gx1", ["gallery:x:1"])
        old_proc = self.procs[0]
        # Switch post before old response arrives
        self.bridge.bind_post("gx2", "x", "https://x.com/u/status/2", self.items)
        self.assertTrue(old_proc.killed)
        old_proc.emit_json(_pixel_frame(123, 123, 123))
        self.assertEqual(self.bridge.thumb_map("gx1"), {})
        self.assertEqual(self.bridge.thumb_map("gx2"), {})
        self.assertEqual(self.provider.count(), 0)


class EpisodeUndoAndEscLayerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        data = self.root / "data"
        data.mkdir()
        self.store = SettingsStore(data / "settings.json")
        self.queue = VideoQueue(data)
        self.queue.schedule = lambda: None
        self.hb = HistoryBridge(data)
        self.provider = StageImageProvider()
        self.ctrl = RealStageController(
            data_dir=data,
            settings_store=self.store,
            video_queue=self.queue,
            history_bridge=self.hb,
            image_provider=self.provider,
            enable_preview_jobs=False,
            start_engine=False,
        )
        self.addCleanup(self._cleanup)
        subs = [
            {"itemKey": f"season:{i}", "number": i, "group": "组1", "title": f"第 {i} 集",
             "durationMs": 60000, "mediaKind": "video", "current": i == 1, "checked": i in (1, 2),
             "selectable": True, "state": "idle", "qualityState": "unknown"}
            for i in range(1, 7)
        ]
        self.ctrl._parsed_model.append_entries([
            {
                "entryKey": "ep1", "line": 1, "source": "video", "sourceLabel": "B站",
                "displayHost": "www.bilibili.com", "mode": "collection", "status": "ready",
                "statusText": "已就绪", "title": "合集", "canEnqueue": True,
                "episodeGroups": ["组1"], "episodeGroup": "组1", "episodeTitle": "合集",
                "subItems": subs,
            },
            {
                "entryKey": "ep2", "line": 2, "source": "video", "sourceLabel": "B站",
                "displayHost": "www.bilibili.com", "mode": "single", "status": "ready",
                "statusText": "已就绪", "title": "其他", "canEnqueue": True,
            },
        ])
        self.ctrl.activateEntry("ep1")

    def _cleanup(self):
        self.ctrl.shutdown()
        self.queue.shutdown()

    def test_clear_and_batch_undo_restore_only_selectable_items(self):
        self.ctrl.setAllSubItemsChecked("ep1", False)
        self.assertEqual(self.ctrl.episodeListModel.selectedCount, 0)
        self.assertEqual(self.ctrl.episodeUndoEntryKey, "ep1")
        self.assertIn("已取消 2 集", self.ctrl.episodeUndoText)

        # Mark season:2 as already queued (non-selectable) before undo
        raw = self.ctrl._parsed_model.raw_entry("ep1")
        raw["subItems"][1]["selectable"] = False
        raw["subItems"][1]["state"] = "done"

        restored = self.ctrl.undoEpisodeSelection("ep1")
        self.assertEqual(restored, 1)  # only season:1 restored
        self.assertEqual(self.ctrl.episodeListModel.selectedCount, 1)
        self.assertEqual(self.ctrl.episodeUndoText, "")

    def test_set_sub_items_batch_records_undo_and_entry_switch_clears_it(self):
        changed = self.ctrl.setSubItemsBatch("ep1", ["season:3", "season:4", "season:5"], [])
        self.assertEqual(changed, 3)
        self.assertEqual(self.ctrl.episodeListModel.selectedCount, 5)
        self.assertIn("已勾选 3 集", self.ctrl.episodeUndoText)
        self.ctrl.activateEntry("ep2")
        self.assertEqual(self.ctrl.episodeUndoText, "")

    def test_gallery_preview_escape_closes_lightbox_first(self):
        self.ctrl.setInspectorOpen(True)
        self.ctrl._gallery_preview_state = {"open": True, "entryKey": "gx", "itemKey": "gallery:x:1",
                                            "title": "图1", "state": "loading", "imageUrl": "", "error": ""}
        self.assertTrue(self.ctrl.handleKey("Escape", ""))
        self.assertFalse(self.ctrl.galleryPreview.get("open"))
        self.assertTrue(self.ctrl.inspectorOpen)


if __name__ == "__main__":
    unittest.main()
