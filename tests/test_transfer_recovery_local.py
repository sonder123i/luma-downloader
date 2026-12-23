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

    def test_window_recovers_previous_ceiling_in_four_blocks(self):
        window = media_ranges.AdaptiveWindow(8)
        for _ in range(8):
            window.observe(.1, False)
        self.assertEqual(window.limit, 8)
        for _ in range(6):
            window.observe(.8, False)
        self.assertGreaterEqual(window.limit, 2)
        for _ in range(4):
            window.observe(.1, False)
        self.assertEqual(window.limit, 8)

    def test_sustained_slowdown_trials_and_cooldown(self):
        from link_downloader.native_ranges import _Routes
        routes = _Routes(("main", "slow", "fast"))
        for i, duration in enumerate([.1, .6, .6, .6]):
            generation, sample, urls = routes.choose(i, True)
            self.assertIsNone(sample)
            routes.observe(generation, sample, urls[0], duration, i, True)
        self.assertIsNone(routes.choose(4, False)[1])
        gen, sample, urls = routes.choose(4, True)
        self.assertEqual(urls[:2], ("slow", "main"))
        self.assertIsNone(routes.choose(4.1, True)[1])
        routes.observe(gen, sample, sample, .55, 4.6, True)
        self.assertEqual(routes.primary, "main")
        gen, sample, urls = routes.choose(8, True)
        self.assertEqual(sample, "fast")
        routes.observe(gen, sample, sample, .13, 8.2, True)
        self.assertEqual(routes.primary, "fast")
        routes.observe(gen, None, "main", .1, 8.4, True)
        self.assertEqual(routes.primary, "fast")

    def test_remove_locked_partial_recovers_on_restart_without_losing_other_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = VideoQueue(root)
            tid = "a" * 32
            queue.tasks[tid] = dict(id=tid, provider="video", url="https://example.org/x",
                                    name="x", status="failed", saveDir=tmp, operation="download_web_media")
            part = root / f".link-resume-{tid}.part"
            part.write_bytes(b"unpublished")
            product = root / "movie.mp4"
            product.write_bytes(b"finished")
            queue.save()
            unlink = Path.unlink

            def locked(path, **kwargs):
                if path == part:
                    raise PermissionError
                return unlink(path, **kwargs)

            try:
                with patch.object(queue, "save", side_effect=OSError("disk full")):
                    self.assertFalse(queue.remove_tasks([tid]))
                self.assertTrue(part.exists())
                self.assertIn(tid, queue.tasks)
                with patch.object(Path, "unlink", locked):
                    self.assertTrue(queue.remove_tasks([tid]))
                self.assertTrue(part.exists())
            finally:
                queue.shutdown()
            queue = VideoQueue(root)
            try:
                self.assertNotIn(tid, queue.tasks)
                self.assertFalse(part.exists())
                self.assertEqual(product.read_bytes(), b"finished")
            finally:
                queue.shutdown()

    def test_removal_cleans_completed_skipped_and_zero_byte_checkpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = VideoQueue(root)
            tids = ["c" * 32, "d" * 32]
            product = root / "finished.mp4"
            product.write_bytes(b"keep product")
            parts = []
            for i, (tid, status) in enumerate(zip(tids, ("completed", "skipped"))):
                lane = "video" if i == 0 else "audio"
                part, meta, _ = dash_resume._paths(root, tid, lane)
                part.write_bytes(b"leftover prefix")
                meta.write_bytes(b"")  # 0-byte metadata written before a crash
                parts.extend([part, meta])
                queue.tasks[tid] = dict(id=tid, provider="video", url="https://example.org/x",
                                        name="x", status=status, saveDir=str(root),
                                        operation="download", filePath=str(product))
            queue.save()
            try:
                self.assertTrue(queue.remove_completed(tids[0]))
                self.assertTrue(queue.remove_tasks([tids[1]]))
                self.assertFalse(any(p.exists() for p in parts))
                self.assertEqual(product.read_bytes(), b"keep product")
            finally:
                queue.shutdown()

    def test_failed_task_checkpoint_cleanup_flag_does_not_block_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = VideoQueue(root)
            tid = "e" * 32
            queue.tasks[tid] = dict(id=tid, provider="video", url="https://example.org/x",
                                    name="x", status="failed", saveDir=str(root),
                                    operation="download_web_media", checkpointCleanup=True)
            part = root / f".link-resume-{tid}.part"
            part.write_bytes(b"prefix")
            queue.save()
            unlink = Path.unlink
            locked_once = []

            def locked(path, **kwargs):
                if path == part and not locked_once:
                    locked_once.append(True)
                    raise PermissionError
                return unlink(path, **kwargs)

            try:
                with patch.object(Path, "unlink", locked):
                    self.assertFalse(queue.remove_tasks([tid]))
                    self.assertIn(tid, queue.tasks)
                # File is no longer locked: removal must retry cleanup despite failed status.
                self.assertTrue(queue.remove_tasks([tid]))
                self.assertNotIn(tid, queue.tasks)
                self.assertFalse(part.exists())
            finally:
                queue.shutdown()

    def test_incompatible_trial_is_never_written(self):
        from types import SimpleNamespace
        from link_downloader import native_ranges, http_resume, media_resume
        from yt_dlp.networking import Request
        urls = ("https://a.bilivideo.com/a", "https://b.bilivideo.com/a")
        point = SimpleNamespace(size=64, tag='"valid"',
                                target=media_resume.fingerprint(http_resume.resource(urls[0], "BiliBili")))
        calls = []

        def opener(req):
            calls.append(req.url)
            headers = {"Content-Length": "4", "Content-Range": "bytes 0-3/64",
                       "ETag": '"valid"' if req.url == urls[0] else '"foreign"'}
            return SimpleNamespace(status=206, url=req.url, headers=headers, close=lambda: None,
                                   read=lambda n: b"good" if req.url == urls[0] else b"evil")

        state = SimpleNamespace(point=point, extractor="BiliBili", candidates=urls, _candidates_ranked=True)
        req = Request(urls[0])
        with patch.object(media_ranges, "BLOCK", 4):
            reader = native_ranges.RangeReader(opener(req), req, opener, state, 0, 4,
                                               lambda *_: None, None)
            calls.clear()
            for seconds in [.1, .5, .5, .5]:
                reader.routes.observe(0, None, urls[0], seconds, 0, True)
            data, retry = reader.fetch(media_ranges.Span(0, 3, point.tag))
            self.assertEqual(calls, [urls[1], urls[0]])
            self.assertEqual(data, b"good")
            self.assertFalse(retry)
            self.assertEqual(reader.routes.primary, urls[0])
            reader.close()
