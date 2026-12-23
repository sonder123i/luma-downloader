"""D1 boundary tests: real enqueue to the execution boundary for classic/workbench.

Synthetic markers only.  A signed direct media link must be refused by the
workbench; a canonical page with a private query may enqueue in memory and the
worker receives the original URL, while rows, history and task files stay clean.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from link_downloader import link_page as link_page_module
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

TOKEN = "SYNTHETIC_TOKEN_0004"
BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
PART = f"{BV}?p=2&xsec_token={TOKEN}"
DIRECT = f"https://cdn.example.org/media/clip.mp4?token={TOKEN}"


class FakeWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []

    def start(self, operation, url, **kwargs):
        self.starts.append((operation, url, kwargs))

    def start_video(self, url, **kwargs):
        self.starts.append(("download", url, kwargs))

    def start(self, operation, url, **kwargs):  # noqa: F811 - explicit record
        self.starts.append((operation, url, kwargs))

    def cancel(self):
        self.completed.emit({"kind": "cancelled"})


class FakePreviewJob(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started = []

    def start(self, operation, url, **kwargs):
        self.started.append((operation, url, kwargs))

    def cancel(self):
        pass


class FakeEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online = True
        self.closing = False

    def request(self, *args, **kwargs):
        return 0


class FakePan(QObject):
    def __init__(self):
        super().__init__()
        self.engine = FakeEngine()
        self.operation = ""


class WorkbenchBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _controller(self, tmp):
        data_dir = tmp / "appdata"
        dl_dir = tmp / "downloads"
        data_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        worker = FakeWorker()
        vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        jobs = []
        ctrl = RealStageController(
            data_dir=data_dir, settings_store=store, video_queue=vq,
            history_bridge=hb, job_factory=lambda p: jobs.append(FakePreviewJob(p)) or jobs[-1],
            enable_preview_jobs=True, start_engine=False,
        )
        return ctrl, vq, hb, worker, dl_dir, jobs, data_dir

    def test_signed_direct_media_link_is_refused_by_workbench(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-d1b-") as td:
            tmp = Path(td)
            ctrl, vq, hb, worker, dl_dir, jobs, data_dir = self._controller(tmp)
            toasts = []
            ctrl.toast.connect(lambda text, level: toasts.append(text))
            try:
                ctrl.submitMixedText(DIRECT)
                self.assertIn(TOKEN, ctrl._private_urls.get(ctrl.selectedEntryKey, ""))
                self.assertFalse(ctrl.enqueueSelected(), "signed direct media link must not enqueue")
                self.assertEqual(vq.tasks, {})
                self.assertNotIn(TOKEN, repr(ctrl.parsedEntriesModel.all_entries()))
                self.assertFalse(any(TOKEN in text for text in toasts))
                self.assertNotIn(TOKEN, (data_dir / "history.sqlite3").read_bytes().decode("utf-8", "ignore"))
            finally:
                ctrl.shutdown()

    def test_canonical_page_private_query_enqueues_and_executes_with_raw_only_in_memory(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-d1b-") as td:
            tmp = Path(td)
            ctrl, vq, hb, worker, dl_dir, jobs, data_dir = self._controller(tmp)
            try:
                ctrl.submitMixedText(PART)
                ek = ctrl.selectedEntryKey
                jobs[-1].completed.emit({"kind": "result", "title": "样片", "heights": [720]})
                self.assertTrue(ctrl.enqueueEntry(ek), vq.error)
                task, = vq.tasks.values()
                self.assertNotIn(TOKEN, task["url"])
                self.assertIn("p=2", task["url"])
                self.assertNotIn(TOKEN, vq.path.read_text(encoding="utf-8"))
                self.assertEqual(vq.private_urls[task["id"]], PART)
                # Real execution boundary: the queue hands the in-memory URL on.
                vq.start_next()
                op, url, kwargs = worker.starts[-1]
                self.assertEqual(op, "download")
                self.assertEqual(url, PART)
                self.assertNotIn(TOKEN, repr(ctrl.parsedEntriesModel.all_entries()))
            finally:
                ctrl.shutdown()


class ClassicBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_classic_add_entry_to_execution_boundary_keeps_marker_private(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-d1c-") as td:
            root = Path(td)
            save = root / "downloads"
            save.mkdir()
            data = root / "data"
            data.mkdir()
            worker = FakeWorker()
            queue = VideoQueue(data, worker=worker)
            queue.schedule = mock.MagicMock()
            history = HistoryBridge(data / "history.sqlite3")

            class FakeJob(QObject):
                progress = Signal(str, object)
                completed = Signal(dict)

                def __init__(self, parent=None):
                    super().__init__(parent)
                    self.active = False
                    self.starts = []

                def start(self, operation, url, **kwargs):
                    self.starts.append((operation, url, kwargs))
                    self.active = True

                def cancel(self):
                    self.active = False

            page = link_page_module.LinkPage(queue, FakePan(), history,
                                             job=FakeJob(), download_dir=td)
            try:
                page.text.setPlainText(PART)
                page.identify()
                entry = page.entries[0]
                row = entry["row"]
                self.assertNotIn(TOKEN, row.text(2))
                self.assertNotIn(TOKEN, row.toolTip(2))
                self.assertNotIn(TOKEN, page.notice.text())
                page.job.active = False
                page.video_parsed({"kind": "result", "title": "样片", "heights": [720]})
                self.assertNotIn(TOKEN, entry.get("enqueue_url", ""))
                self.assertIn("p=2", entry.get("enqueue_url", ""))
                page.items.setCurrentItem(row)
                page.show_detail(entry)
                page.directory.setText(str(save))
                page.update_controls()
                page.add_button.click()
                task, = queue.tasks.values()
                self.assertNotIn(TOKEN, task["url"])
                self.assertIn("p=2", task["url"])
                self.assertNotIn(TOKEN, queue.path.read_text(encoding="utf-8"))
                self.assertEqual(queue.private_urls[task["id"]], PART)
                queue.start_next()
                op, url, kwargs = worker.starts[-1]
                self.assertEqual(op, "download")
                self.assertEqual(url, PART)
                self.assertNotIn(TOKEN, page.notice.text())
                for path in root.rglob("*"):
                    if path.is_file() and path.suffix not in {".lock"}:
                        self.assertNotIn(TOKEN.encode(), path.read_bytes(), path.name)
            finally:
                page.shutdown()
                queue.shutdown()
                queue.lock.unlock()
                history.close()
                page.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
