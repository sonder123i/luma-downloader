"""Exercise native yt-dlp with a new stage and engine after an interruption."""
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from link_downloader import dash_resume, http_resume, worker
from public_network_fixture import LoopbackResolver

BODY = bytes(range(256)) * 20480
TASK = "d" * 32


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        start = self.headers.get("Range")
        s.requests.append((start, self.headers.get("If-Range")))
        offset = int(start[6:-1]) if start else 0
        if offset and s.mode == "416":
            self.send_error(416)
            return
        if s.mode == "ignore":
            offset = 0
        self.send_response(206 if offset else 200)
        self.send_header("Content-Length", str(len(s.data)-offset))
        self.send_header("ETag", s.tag)
        if offset:
            begin = offset + (1 if s.mode == "misaligned" else 0)
            self.send_header("Content-Range", f"bytes {begin}-{len(s.data)-1}/{len(s.data)}")
        self.end_headers()
        try:
            self.wfile.write(s.data[offset:s.stop])
        except OSError:
            pass


class Progressive(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.s = s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(s.server_close)
        self.resolver = LoopbackResolver().map("fixture.public.test", s.server_port)
        self.addCleanup(self.resolver.restore)
        t = threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(s.shutdown)
        s.tag, s.mode, s.data = '"version1"', "", BODY
        self.info = dict(id="movie", format_id="best", vcodec="avc1", ext="mp4",
                         protocol="http", url=f"http://fixture.public.test:{s.server_port}/video?token=private")

    def transfer(self, stop=None):
        self.s.stop = stop
        self.s.requests = []
        folder = Path(tempfile.mkdtemp(dir=self.root))
        name = folder / "file.mp4"
        with worker.SingleVideoDL(dict(quiet=True, noprogress=True, proxy="", retries=0,
                                       ignoreerrors=True, no_warnings=True)) as engine, patch.object(worker, "send"):
            engine.dash_task = TASK, folder
            try:
                ok, _ = engine.dl(str(name), dict(self.info))
            except Exception as e:
                if not stop or "bytes" not in str(e):
                    raise
                ok = False
        if stop:
            self.assertFalse(ok)
        else:
            self.assertTrue(ok)
            self.assertEqual(name.read_bytes(), self.s.data)
        shutil.rmtree(folder)

    def test_resume_with_verified_prefix(self):
        self.transfer(2600000)
        self.assertTrue(dash_resume.available(self.root, TASK))
        self.assertNotIn("private", next(self.root.glob("*.json")).read_text())
        self.transfer()
        self.assertEqual(len(self.s.requests), 1)
        self.assertIsNotNone(self.s.requests[0][0])
        self.assertEqual(self.s.requests[0][1], self.s.tag)
        dash_resume.clear(self.root, TASK)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_changed_server_never_splices(self):
        for mode in ("misaligned", "ignore", "416", "etag"):
            with self.subTest(mode=mode):
                dash_resume.clear(self.root, TASK)
                self.s.data, self.s.tag, self.s.mode = BODY, '"first"', ""
                self.transfer(2300000)
                self.s.mode = mode
                self.s.data = BODY[::-1]
                if mode == "etag":
                    self.s.tag = '"next"'
                self.transfer()
                self.assertIsNotNone(self.s.requests[0][0])
                self.assertEqual(self.s.requests[-1], (None, None))

    def test_local_corruption_and_weak_etag(self):
        self.transfer(2500000)
        next(self.root.glob("*.part")).write_bytes(b"bad")
        self.transfer()
        self.assertEqual(self.s.requests, [(None, None)])
        dash_resume.clear(self.root, TASK)
        self.s.tag = 'W/"weak"'
        self.transfer(2500000)
        self.assertFalse(dash_resume.available(self.root, TASK))

    def test_cdn_scope(self):
        def key(host, path="a"):
            return http_resume.resource(f"https://{host}/{path}?signed={host}", "BiliBili")
        self.assertEqual(key("a.bilivideo.com"), key("b.bilivideo.com"))
        self.assertNotEqual(key("a.bilivideo.com"), key("b.bilivideo.com", "b"))
        self.assertNotEqual(key("a.example"), key("b.example"))
        self.assertNotEqual(key("a.bilivideo.com"), key("a.bilivideo.com.example"))
