"""Bounded scheduling and cancellation using isolated local files only."""
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from link_downloader import dash_resume, media_ranges, worker
from link_downloader.video_queue import VideoQueue

_APP = QApplication.instance() or QApplication([])


class TransferRecovery(unittest.TestCase):
    def test_refill_before_slow_head(self):
        third = threading.Event()

        def fetch(span):
            if not span.offset:
                self.assertTrue(third.wait(2))
            if span.offset == 2:
                third.set()
            return bytes([span.offset]), False

        with patch.object(media_ranges, "BLOCK", 1):
            self.assertEqual(b"".join(media_ranges.ordered_blocks(0, 6, "t", 2, fetch)), bytes(range(6)))

    def test_keyword_retry(self):
        self.assertEqual(worker._retry_sleep(n=2), 4)
        self.assertEqual(worker._file_access_sleep(n=1), .7)

    def test_locked_lane_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = VideoQueue(root)
            key = "a" * 32
            queue.tasks[key] = dict(id=key, url="https://example.org/test.mp4",
                                    saveDir=tmp, provider="video", operation="download",
                                    name="test", status="queued", percent=0)
            paths = [p for lane in ("audio", "video") for p in dash_resume._paths(root, key, lane)]
            sentinel = root / "keep.mp4"
            for path in paths + [sentinel]:
                path.write_bytes(b"data")
            unlink = Path.unlink

            def locked(path, **kwargs):
                if path == paths[0]:
                    raise PermissionError
                return unlink(path, **kwargs)

            try:
                with patch.object(Path, "unlink", locked):
                    queue.cancel(key)
                    self.assertTrue(queue.tasks[key]["checkpointCleanup"])
                    self.assertFalse(queue.remove_tasks([key]))
                self.assertEqual([p for p in paths if p.exists()], paths[:1])
            finally:
                queue.shutdown()
            queue = VideoQueue(root)
            try:
                self.assertEqual(queue.tasks[key]["status"], "cancelled")
                self.assertNotIn("checkpointCleanup", queue.tasks[key])
                self.assertFalse(any(p.exists() for p in paths))
                self.assertEqual(sentinel.read_bytes(), b"data")
            finally:
                queue.shutdown()

    def test_old_folder_cleanup_skips_replacements(self):
        from link_downloader import queue_publish
        with tempfile.TemporaryDirectory() as tmp:
            tid = "b" * 32
            old = Path(tmp)
            part, meta, _ = dash_resume._paths(old, tid, "audio")
            part.write_bytes(b"prefix")
            meta.write_bytes(b"meta")
            stamps = {p.name: queue_publish.file_identity(p) for p in (part, meta)}
            task = dict(id=tid, saveDir=str(old / "next"),
                        oldCheckpoints=[dict(dir=tmp, files=stamps)])
            meta.write_bytes(b"replacement")
            VideoQueue.clear_checkpoint(task)
            self.assertFalse(part.exists())
            self.assertEqual(meta.read_bytes(), b"replacement")
