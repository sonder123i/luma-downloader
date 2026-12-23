"""D1 workbench authorization isolation and C1 history backfill idempotency.

Synthetic markers only; no real account, network, user data or packaging.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parents[1]
import sys

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.preview_bridge import PreviewBridge
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

MARK = "SYNTHETIC_MARKER_D1"
BILI = f"https://www.bilibili.com/video/BV1EHmZzcEP6?p=2&xsec_token={MARK}"
DIRECT = f"https://example.org/media/clip.mp4?token={MARK}"


class _NoopWorker(QObject):
    def start(self, task, on_progress, on_done):
        pass

    def cancel(self):
        pass


class _StubEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online = True
        self.closing = False

    def start(self):
        self.online = True
        self.ready.emit()

    def shutdown(self):
        self.online = False

    def cancel(self, request_id):
        pass

    def request(self, method, params=None, callback=None):
        if callback is not None:
            callback({}, "")
        return 1


class _StubJob(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started: list[tuple[str, str]] = []

    def start(self, op: str, url: str, *, preview: bool = False) -> None:
        self.started.append((op, url))

    def cancel(self) -> None:
        pass


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _tmp(self):
        holder = tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp" / "review-controller"))
        self.addCleanup(holder.cleanup)
        return Path(holder.name)

    def _controller(self, tmp: Path, job_factory=None):
        data_dir = tmp / "appdata"
        dl_dir = tmp / "downloads"
        data_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        worker = _NoopWorker()
        vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        ctrl = RealStageController(
            data_dir=data_dir, settings_store=store, video_queue=vq,
            history_bridge=hb, pan_engine_obj=_StubEngine(),
            job_factory=job_factory, enable_preview_jobs=job_factory is not None,
            start_engine=False,
        )
        return ctrl, vq, hb, data_dir, dl_dir


class TestD1WorkbenchMarker(_Base):
    def test_marker_stays_private_and_first_download_keeps_authorization(self) -> None:
        jobs: list[_StubJob] = []

        def make_job(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]

        tmp = self._tmp()
        ctrl, vq, hb, data_dir, dl_dir = self._controller(tmp, job_factory=make_job)
        toasts: list[str] = []
        enqueued: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append(text))
        ctrl.entryEnqueued.connect(lambda key, task_key: enqueued.append(key + task_key))
        sent: list[dict] = []
        original_enqueue = ctrl._video_queue.enqueue

        def spy_enqueue(**kwargs):
            sent.append(dict(kwargs))
            return dict(id="task-private", status="queued", already_pending=False)

        ctrl._video_queue.enqueue = spy_enqueue
        try:
            ctrl.submitMixedText(BILI)
            ek = ctrl.selectedEntryKey
            entry = ctrl.parsedEntriesModel.get_entry(ek)
            self.assertIn(MARK, ctrl._private_urls.get(ek, ""))
            self.assertNotIn(MARK, repr(entry))
            self.assertNotIn(MARK, (data_dir / "history.sqlite3").read_bytes().decode("utf-8", "ignore"))
            self.assertNotIn(MARK, repr(ctrl._preview_bridge._cache))
            # Preview jobs are enabled; finish the inspect so the entry is ready.
            jobs[-1].completed.emit({"kind": "result", "title": "样片", "heights": [720]})

            # The first download still receives the original authorized URL.
            self.assertTrue(ctrl.enqueueEntry(ek))
            self.assertEqual(len(sent), 1)
            self.assertIn(MARK, sent[0]["url"])
            self.assertNotIn(MARK, repr(enqueued))
            self.assertFalse(any(MARK in text for text in toasts))

            # A late failure echoing the raw URL must be scrubbed before it is
            # shown in the public entry row.
            ctrl.submitMixedText(BILI)
            ek2 = ctrl.selectedEntryKey
            jobs[-1].completed.emit({"kind": "result", "title": "样片", "heights": [720]})
            jobs[-1].completed.emit({"kind": "error", "text": f"failed {BILI}"})
            self.assertNotIn(MARK, ctrl.parsedEntriesModel.get_entry(ek2).get("statusText", ""))
        finally:
            ctrl.shutdown()

    def test_preview_cache_never_mixes_authorizations(self) -> None:
        app = QApplication.instance() or QApplication([])
        bridge = PreviewBridge(app)
        jobs: list[_StubJob] = []
        bridge._job_factory = lambda parent: (jobs.append(_StubJob(parent)) or jobs[-1])
        first = f"https://www.bilibili.com/video/BV1EHmZzcEP6?p=2&xsec_token={MARK}-one"
        second = f"https://www.bilibili.com/video/BV1EHmZzcEP6?p=2&xsec_token={MARK}-two"
        bridge.start_inspect("e:1", first)
        jobs[0].metadata_ready.emit({"title": "one", "heights": [720]})
        jobs[0].completed.emit({"kind": "result", "title": "one"})
        bridge.start_inspect("e:2", second)
        self.assertEqual(len(jobs), 2, "different authorizations must not reuse a preview job")
        self.assertNotIn(MARK, repr(bridge._cache))
        self.assertNotIn(first, repr(bridge._cache))
        self.assertNotIn(second, repr(bridge._cache))

    def test_unsafe_reopen_uses_secret_free_placeholder(self) -> None:
        tmp = self._tmp()
        ctrl, vq, hb, data_dir, dl_dir = self._controller(tmp)
        try:
            ctrl.submitMixedText(DIRECT)
            ek = ctrl.selectedEntryKey
            entry = ctrl.parsedEntriesModel.get_entry(ek)
            self.assertIn(MARK, ctrl._private_urls.get(ek, ""))
            self.assertNotIn(MARK, repr(entry))
            ctrl._reload_history_now()
            rows = ctrl.historyArchiveModel._all_entries
            self.assertTrue(rows)
            self.assertNotIn(MARK, repr(rows[-1]))
            self.assertIn("重新粘贴", rows[-1].get("reopenDisplay", ""))
            self.assertFalse(rows[-1].get("canReopen"))
            self.assertNotIn(MARK, (data_dir / "history.sqlite3").read_bytes().decode("utf-8", "ignore"))
        finally:
            ctrl.shutdown()


class TestC1BackfillIdempotency(_Base):
    def test_completed_replay_is_idempotent(self) -> None:
        tmp = self._tmp()
        ctrl, vq, hb, data_dir, dl_dir = self._controller(tmp)
        try:
            hid = hb.record_parsed("video", "https://www.bilibili.com/video/BV1EHmZzcEP6", "样片")
            self.assertTrue(hb.bind(hid, "video-task-1"))
            path = dl_dir / "样片.mp4"
            path.write_bytes(b"fixture")
            task = {"id": "video-task-1", "provider": "video", "status": "completed",
                    "filePath": str(path), "name": "样片"}
            self.assertEqual(hb.observe(task, "video"), "recorded")
            self.assertEqual(hb.observe(task, "video"), "duplicate")
            entry = hb.search("", source="video")[0]
            self.assertEqual(len(entry.files), 1)
        finally:
            ctrl.shutdown()

        # A fresh controller/bridge replays the same persisted task and does
        # not create a second completed-file record.
        ctrl2, vq2, hb2, _dd, _dl = self._controller(tmp)
        try:
            self.assertEqual(hb2.backfill([{
                "id": "video-task-1", "provider": "video", "status": "completed",
                "filePath": str(dl_dir / "样片.mp4"), "name": "样片",
            }], "video"), 0)
            entries = hb2.search("", source="video")
            self.assertEqual(len(entries), 1)
            self.assertEqual(len(entries[0].files), 1)
        finally:
            ctrl2.shutdown()


if __name__ == "__main__":
    unittest.main()
