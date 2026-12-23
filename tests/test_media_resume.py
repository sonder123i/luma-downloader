"""Exercise the real HTTP parser and file writer using loopback only."""
import hashlib
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from link_downloader import web_media
from link_downloader.media_resume import Checkpoint

URL = "http://media.example.com/movie.mp4"
TASK = "a" * 32
DATA = bytes(range(256)) * 1024
CUT = 2 * web_media.PIECE_SIZE


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.headers.get("Range"), self.headers.get("If-Range")))
        code, etag, size, body, span = self.server.replies.pop(0)
        self.send_response(code)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Type", "video/mp4")
        if etag:
            self.send_header("ETag", etag)
        if span:
            self.send_header("Content-Range", span)
        self.end_headers()
        self.wfile.write(body)
        if getattr(self.server, "hold", None):
            self.server.hold.wait(12)


class ResumeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        server.requests = []
        server.replies = []
        self.server = server
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        resolver = patch.object(web_media, "resolve_public_host",
                                return_value=[(socket.AF_INET, server.server_address)])
        resolver.start()
        self.addCleanup(resolver.stop)
        self.point = Checkpoint(self.root, TASK, URL)

    def run_transfer(self):
        stage = self.root / str(len(self.server.requests))
        stage.mkdir()
        name = web_media.download_media(URL, stage, resume_id=TASK)
        return (stage / name).read_bytes()

    def interrupt(self, tag='"v1"'):
        self.server.replies.append((200, tag, len(DATA), DATA[:CUT], None))
        with self.assertRaises(web_media.WebMediaError):
            self.run_transfer()
        self.assertEqual(list((self.root / "0").iterdir()), [])

    def test_interrupted_then_verified_range(self):
        self.interrupt()
        self.assertTrue(self.point.meta.exists())
        self.assertNotIn(URL, self.point.meta.read_text())
        # Simulate bytes written after the last durable checkpoint.
        with self.point.part.open("ab") as f:
            f.write(b"uncommitted")
        self.server.replies.append((206, '"v1"', len(DATA)-CUT, DATA[CUT:],
                                    f"bytes {CUT}-{len(DATA)-1}/{len(DATA)}"))
        result = self.run_transfer()
        self.assertEqual(hashlib.sha256(result).digest(), hashlib.sha256(DATA).digest())
        self.assertEqual(self.server.requests, [(None, None), (f"bytes={CUT}-", '"v1"')])
        self.assertFalse(list(self.root.glob(".link-resume-*")))

    def test_changed_resource_200_replaces_prefix(self):
        self.interrupt()
        self.server.replies.append((200, '"v2"', 3, b"new", None))
        self.assertEqual(self.run_transfer(), b"new")
        self.assertEqual(len(self.server.requests), 2)

    def test_corrupted_prefix_gets_full_request(self):
        self.interrupt()
        self.point.part.write_bytes(b"x" * CUT)
        self.server.replies.append((200, '"v1"', len(DATA), DATA, None))
        self.assertEqual(self.run_transfer(), DATA)
        self.assertEqual(self.server.requests[-1], (None, None))

    def test_416_retries_once_without_range(self):
        self.interrupt()
        self.server.replies.extend([(416, None, 0, b"", None), (200, None, 3, b"new", None)])
        self.assertEqual(self.run_transfer(), b"new")
        self.assertEqual(self.server.requests[-1], (None, None))

    def test_mismatched_range_never_spliced(self):
        self.interrupt()
        self.server.replies.extend([(206, '"v1"', 3, b"bad", "bytes 0-2/3"),
                                    (200, None, 4, b"safe", None)])
        self.assertEqual(self.run_transfer(), b"safe")
        self.assertEqual(self.server.requests[-1], (None, None))

    def test_changed_validator_never_spliced(self):
        self.interrupt()
        self.server.replies.extend([(206, '"v2"', len(DATA)-CUT, DATA[CUT:],
                                     f"bytes {CUT}-{len(DATA)-1}/{len(DATA)}"),
                                    (200, '"v2"', 4, b"safe", None)])
        self.assertEqual(self.run_transfer(), b"safe")

    def test_weak_validator_leaves_no_checkpoint(self):
        self.interrupt('W/"v1"')
        self.assertFalse(list(self.root.glob(".link-resume-*")))

    def test_qt_pause_reopen_and_publish_from_a_real_worker(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QEventLoop, QTimer
        from link_downloader.video_queue import VideoQueue

        app = QApplication.instance() or QApplication([])
        def open_queue():
            queue = VideoQueue(self.root)
            self.addCleanup(queue.shutdown)
            # Only the test worker routes this hostname to our isolated server.
            queue.web_worker.process.setArguments(["-c", (
                "from link_downloader import web_media, worker; import socket; "
                "web_media.resolve_public_host=lambda *args: "
                f"[(socket.AF_INET, {self.server.server_address!r})]; worker.main()"
            )])
            return queue

        def wait_until(condition):
            loop = QEventLoop()
            timer = QTimer()
            timer.timeout.connect(lambda: loop.quit() if condition() else None)
            timer.start(15)
            QTimer.singleShot(12000, loop, loop.quit)
            loop.exec()
            timer.stop()
            self.assertTrue(condition(), str(queue.tasks))

        queue = open_queue()
        self.server.hold = threading.Event()
        self.addCleanup(self.server.hold.set)
        self.server.replies.append((200, '"v1"', len(DATA), DATA[:CUT], None))
        task = queue.enqueue(url=URL, directory=str(self.root), name="movie.mp4",
                             operation="download_web_media", height=None)["id"]
        point = Checkpoint(self.root, task, URL)
        wait_until(lambda: point.meta.exists() or queue.tasks[task]["status"] == "failed")
        self.assertTrue(point.meta.exists(), str(queue.tasks))
        queue.pause(task)
        wait_until(lambda: queue.current is None)
        self.server.hold.set()
        self.assertEqual(queue.tasks[task]["status"], "paused")
        queue.shutdown()
        self.assertTrue(point.restore(web_media.MEDIA_LIMIT))
        n = point.offset
        self.server.replies.append((206, '"v1"', len(DATA)-n, DATA[n:],
                                    f"bytes {n}-{len(DATA)-1}/{len(DATA)}"))
        queue = open_queue()
        queue.retry(task)
        wait_until(lambda: queue.tasks[task]["status"] in ("failed", "completed"))
        self.assertEqual(queue.tasks[task]["status"], "completed", str(queue.tasks))
        self.assertEqual(self.server.requests[-1], (f"bytes={n}-", '"v1"'))
        self.assertEqual(Path(queue.tasks[task]["filePath"]).read_bytes(), DATA)
        self.assertFalse(list(self.root.glob(".link-resume-*")))
        self.assertFalse(list(self.root.glob(".link-download-*")))
        app.processEvents()
