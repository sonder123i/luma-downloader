"""D1: private URLs stay in process memory; persisted tasks are safe to reopen.

Fictional markers are used throughout.  The queue stores only a canonical
(re-)openable URL or a secret-free placeholder with an authRequired marker;
the original URL is bound to one task id in memory and injected at execution.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from link_downloader import link_page as link_page_module
from link_downloader import queue_privacy
from link_downloader.history_bridge import HistoryBridge
from link_downloader.link_input import parse_with_bt
from link_downloader.video_queue import VideoQueue

TOKEN = "SYNTH_PRIVATE_TOKEN_0001"
BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
PART = f"{BV}?p=2&xsec_token={TOKEN}"
DIRECT = f"https://cdn.example.org/media/clip.mp4?token={TOKEN}"
XHS = "https://www.xiaohongshu.com/explore/0123456789abcdef01234567"


class FakeWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.before_publish = None

    def start(self, operation, url, **kwargs):
        self.starts.append((operation, url, kwargs))

    def start_video(self, url, **kwargs):
        self.starts.append(("download", url, kwargs))

    def cancel(self):
        pass


class QueuePrivacyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-d1-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.save = self.root / "downloads"
        self.save.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.worker = FakeWorker()
        self.queue = VideoQueue(self.data, worker=self.worker)
        self.queue.schedule = mock.MagicMock()
        self.addCleanup(self.close)

    def close(self):
        self.queue.shutdown()
        self.queue.lock.unlock()
        self.queue.deleteLater()
        self.app.processEvents()

    def file(self):
        return self.queue.path.read_text(encoding="utf-8")

    def test_private_query_is_removed_from_task_and_history(self):
        history = HistoryBridge(self.data / "history.sqlite3")
        self.addCleanup(history.close)
        task = self.queue.enqueue(url=PART, name="样片", directory=str(self.save), height=720)
        self.assertIsNotNone(task, self.queue.error)
        self.assertNotIn(TOKEN, task["url"])
        self.assertIn("p=2", task["url"])
        self.assertNotIn(TOKEN, self.file())
        self.assertEqual(self.queue.private_urls[task["id"]], PART)
        hid = history.record_parsed("video", task["url"], "样片")
        history.bind(hid, task["id"])
        self.queue.start_next()
        op, url, kwargs = self.worker.starts[-1]
        self.assertEqual(url, PART, "first download uses the memory-only original")
        self.assertNotIn(TOKEN, self.file())

    def test_signed_direct_link_uses_placeholder_and_needs_repaste(self):
        task = self.queue.enqueue(url=DIRECT, name="clip", directory=str(self.save), height=None)
        self.assertIsNotNone(task, self.queue.error)
        self.assertTrue(task.get("authRequired"))
        self.assertEqual(task["url"], "https://cdn.example.org/media/clip.mp4")
        self.assertNotIn(TOKEN, self.file())
        self.assertEqual(self.queue.private_urls[task["id"]], DIRECT)
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1][1], DIRECT)
        # A restart has no memory-only URL and must not send a degraded request.
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            saved = reopened.tasks[task["id"]]
            self.assertTrue(saved.get("authRequired"))
            self.assertNotIn(TOKEN, reopened.path.read_text(encoding="utf-8"))
            before = len(reopened.worker.starts)
            reopened.retry(task["id"])
            reopened.start_next()
            self.assertEqual(len(reopened.worker.starts), before)
            self.assertIn("重新粘贴", reopened.tasks[task["id"]]["error"])
        finally:
            reopened.shutdown()
            reopened.lock.unlock()

    def test_different_credentials_do_not_reuse_pending_task(self):
        first = self.queue.enqueue(url=PART, name="样片", directory=str(self.save), height=720,
                                   reuse_pending=True)
        other = PART.replace(TOKEN, "SYNTH_PRIVATE_TOKEN_0002")
        second = self.queue.enqueue(url=other, name="样片", directory=str(self.save), height=720,
                                    reuse_pending=True)
        self.assertNotEqual(second["id"], first["id"])
        self.assertNotIn("already_pending", second)
        self.assertEqual(self.queue.private_urls[second["id"]], other)
        same = self.queue.enqueue(url=PART, name="样片", directory=str(self.save), height=720,
                                  reuse_pending=True)
        self.assertEqual(same["id"], first["id"])
        self.assertTrue(same["already_pending"])

    def test_legal_part_and_selector_survive(self):
        task = self.queue.enqueue(url=f"{BV}?p=2", name="样片", directory=str(self.save), height=720)
        self.assertEqual(task["url"], f"{BV}?p=2")
        selector = f"{XHS}#media=image.1.0123456789abcdef"
        task2 = self.queue.enqueue(url=selector, name="图片", directory=str(self.save), height=None,
                                   operation="download_xiaohongshu_media")
        self.assertIn("#media=", task2["url"])
        self.assertFalse(task2.get("authRequired"))

    def test_old_private_task_is_migrated_atomically(self):
        old = {"id": "legacy" + "0" * 26, "provider": "video", "url": PART, "name": "样片",
               "saveDir": str(self.save), "status": "paused", "percent": 0, "height": 720,
               "filePath": str(self.save / "样片.mp4"), "fileStamp": [5, 123]}
        (self.save / "样片.mp4").write_bytes(b"video")
        self.queue.path.write_text(json.dumps({"tasks": [old]}, ensure_ascii=False), encoding="utf-8")
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.data, worker=FakeWorker())
        reopened.schedule = mock.MagicMock()
        try:
            saved = reopened.tasks[old["id"]]
            self.assertEqual(saved["id"], old["id"])
            self.assertEqual(saved["status"], "paused")
            self.assertEqual(saved["filePath"], old["filePath"])
            self.assertEqual(saved["fileStamp"], old["fileStamp"])
            self.assertNotIn(TOKEN, saved["url"])
            self.assertIn("p=2", saved["url"])
            self.assertNotIn(TOKEN, reopened.path.read_text(encoding="utf-8"))
        finally:
            reopened.shutdown()
            reopened.lock.unlock()


class FakeEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online = True
        self.closing = False
        self.running = False

    def request(self, *args, **kwargs):
        return 0


class FakePan(QObject):
    def __init__(self):
        super().__init__()
        self.engine = FakeEngine()
        self.operation = ""


class FakeJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.starts = []

    def start(self, operation, url, **kwargs):
        self.starts.append((operation, url, kwargs))

    def cancel(self):
        self.active = False


class ClassicEntryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_result_rows_and_tooltips_hide_private_params(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-d1ui-") as td:
            page = link_page_module.LinkPage(mock.MagicMock(writable=True), FakePan(),
                                             mock.MagicMock(error=""), job=FakeJob(),
                                             download_dir=td)
            try:
                for text in (PART, DIRECT, XHS + f"?xsec_token={TOKEN}&xsec_source=pc_feed"):
                    page.text.setPlainText(text)
                    page.identify()
                    row = page.entries[0]["row"]
                    self.assertNotIn(TOKEN, row.text(2))
                    self.assertNotIn(TOKEN, row.toolTip(2))
                # The editable input keeps the user's own pasted text.
                self.assertIn(TOKEN, page.text.toPlainText())
            finally:
                page.shutdown()
                page.deleteLater()
                self.app.processEvents()

    def test_parse_candidate_keeps_original_in_memory_only(self):
        result = parse_with_bt(PART)[0]
        self.assertIn(TOKEN, result.url)
        self.assertNotIn(TOKEN, queue_privacy.stored_url(result.url))


if __name__ == "__main__":
    unittest.main()
