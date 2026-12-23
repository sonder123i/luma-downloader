"""A3: pending reuse must compare the selected original-audio stream id.

The queue may reuse an already pending (queued/running/paused) task only when
the whole recipe matches.  ``audio_format_id`` selects one published stream,
so a different id, or an automatic request against an explicit id (and vice
versa), is a different task.  Legacy records without the key mean automatic.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication

from link_downloader.video_queue import VideoQueue

BV = "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"


class AudioFormatReuseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="review-queue-a3-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.queue = VideoQueue(self.root, worker=mock.MagicMock())
        self.queue.schedule = mock.MagicMock()
        self.addCleanup(self.close)
        self.base = dict(url=BV, name="样片", directory=str(self.root), height=None,
                         operation="download_original_audio", reuse_pending=True)

    def close(self):
        self.queue.shutdown()
        self.queue.lock.unlock()
        self.queue.deleteLater()
        self.app.processEvents()

    def test_same_stream_id_reuses_queued_running_and_paused(self):
        first = self.queue.enqueue(**self.base, audio_format_id="30216")
        self.assertIsNotNone(first, self.queue.error)
        for status in ("queued", "running", "paused"):
            with self.subTest(status=status):
                first["status"] = status
                again = self.queue.enqueue(**self.base, audio_format_id="30216")
                self.assertEqual(again["id"], first["id"])
                self.assertTrue(again["already_pending"])
                self.assertEqual(again["audio_format_id"], "30216")
        self.assertEqual(len(self.queue.tasks), 1)
        persisted = json.loads(self.queue.path.read_text(encoding="utf-8"))["tasks"]
        self.assertNotIn("already_pending", json.dumps(persisted))
        self.assertEqual(persisted[0]["audio_format_id"], "30216")

    def test_different_stream_id_is_a_new_task(self):
        first = self.queue.enqueue(**self.base, audio_format_id="30216")
        for status in ("queued", "running", "paused"):
            with self.subTest(status=status):
                first["status"] = status
                other = self.queue.enqueue(**self.base, audio_format_id="30280")
                self.assertNotEqual(other["id"], first["id"])
                self.assertNotIn("already_pending", other)
                self.assertEqual(other["audio_format_id"], "30280")
                self.assertEqual(other["status"], "queued")
                self.queue.tasks.pop(other["id"])
        self.assertEqual(self.queue.tasks[first["id"]]["audio_format_id"], "30216")

    def test_explicit_and_automatic_never_mix(self):
        explicit = self.queue.enqueue(**self.base, audio_format_id="30280")
        auto = self.queue.enqueue(**self.base)
        self.assertNotEqual(auto["id"], explicit["id"])
        self.assertNotIn("already_pending", auto)
        self.assertNotIn("audio_format_id", auto)
        self.assertEqual(auto["status"], "queued")
        # The automatic task now exists: another automatic request reuses it,
        # an explicit one still does not match either pending task.
        again = self.queue.enqueue(**self.base)
        self.assertEqual(again["id"], auto["id"])
        self.assertTrue(again["already_pending"])
        third = self.queue.enqueue(**self.base, audio_format_id="30216")
        self.assertNotIn(third["id"], {auto["id"], explicit["id"]})
        self.assertNotIn("already_pending", third)

    def test_legacy_record_without_stream_id_matches_only_automatic(self):
        legacy = {"id": "legacy" + "0" * 26, "provider": "video", "url": BV, "name": "旧记录",
                  "saveDir": str(self.root), "height": None, "status": "paused", "percent": 0,
                  "operation": "download_original_audio"}
        self.assertTrue(self.queue.commit_task(dict(legacy)))
        same = self.queue.enqueue(**self.base)
        self.assertEqual(same["id"], legacy["id"])
        self.assertTrue(same["already_pending"])
        self.assertNotIn("audio_format_id", same)
        explicit = self.queue.enqueue(**self.base, audio_format_id="30280")
        self.assertNotEqual(explicit["id"], legacy["id"])
        self.assertNotIn("already_pending", explicit)
        self.assertEqual(explicit["audio_format_id"], "30280")

    def test_explicit_record_does_not_match_automatic_request(self):
        explicit = self.queue.enqueue(**self.base, audio_format_id="30280")
        auto = self.queue.enqueue(**self.base)
        self.assertNotEqual(auto["id"], explicit["id"])
        self.assertEqual(self.queue.tasks[explicit["id"]]["audio_format_id"], "30280")
        self.assertNotIn("audio_format_id", self.queue.tasks[auto["id"]])

    def test_restart_keeps_stream_identity(self):
        explicit = self.queue.enqueue(**self.base, audio_format_id="30280")
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.root, worker=mock.MagicMock())
        reopened.schedule = mock.MagicMock()
        try:
            self.assertEqual(reopened.tasks[explicit["id"]]["audio_format_id"], "30280")
            self.assertEqual(reopened.tasks[explicit["id"]]["status"], "paused")
            other = reopened.enqueue(**self.base, audio_format_id="30216")
            self.assertNotEqual(other["id"], explicit["id"])
            self.assertNotIn("already_pending", other)
            same = reopened.enqueue(**self.base, audio_format_id="30280")
            self.assertEqual(same["id"], explicit["id"])
            self.assertTrue(same["already_pending"])
            auto = reopened.enqueue(**self.base)
            self.assertNotIn(auto["id"], {explicit["id"], other["id"]})
        finally:
            reopened.shutdown()
            reopened.lock.unlock()


if __name__ == "__main__":
    unittest.main()
