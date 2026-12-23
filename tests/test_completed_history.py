"""Removing queue records must preserve the independent history database."""
from pathlib import Path
import unittest
from tests import test_queue_regression as h
from link_downloader.history_bridge import HistoryBridge

setUpModule = h.setUpModule


class CompletedHistoryTest(unittest.TestCase):
    def test_remove_keeps_history_file_after_reopen(self):
        case = h.QueueTestCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        q = case.make_video_queue()
        task = case.enqueue_video(q)
        db = case.dir / "history.db"
        path = case.dir / "sample.mp4"
        path.write_bytes(b"sample")
        history = HistoryBridge(db)
        try:
            hid = history.record_parsed("video", task["url"], task["name"])
            self.assertTrue(history.bind(hid, task["id"]))
            q.changed.connect(history.observe)
            self.assertTrue(q.commit_task(dict(task, status="completed", filePath=str(path), percent=100)))
            self.assertTrue(q.remove_completed(task["id"]))
        finally:
            history.close()
        reopened = HistoryBridge(db)
        self.addCleanup(reopened.close)
        files = reopened.search()[0].files
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].task_id, task["id"])
        self.assertEqual(Path(files[0].path).read_bytes(), b"sample")
