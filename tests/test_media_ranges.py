"""Loopback integration and optional timing comparison for ranged web downloads."""
import hashlib
import re
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from link_downloader import web_media
from link_downloader.media_ranges import AdaptiveWindow, BLOCK, RateLimit
from link_downloader.media_resume import Checkpoint

URL = "http://media.example.com/sample.mp4"
ID = "b" * 32
DATA = b"".join(bytes([i]) * BLOCK for i in range(5)) + b"tail"
HASH = hashlib.sha256(DATA).hexdigest()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        state = self.server
        value = self.headers.get("Range")
        start, end = 0, len(DATA) - 1
        bounded = False
        if value:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", value)
            start = int(match[1])
            bounded = bool(match[2])
            if bounded:
                end = int(match[2])
        with state.lock:
            state.calls.append((value, self.headers.get("If-Range")))
            fault = state.fault if bounded and start == BLOCK else ""
            if fault == "transient":
                state.fault = ""
            if bounded:
                state.running += 1
                state.peak = max(state.peak, state.running)
        try:
            if fault in ("transient", "busy"):
                self.send_error(502 if fault == "transient" else 429)
                return
            if fault == "ignored":
                value, start, end = None, 0, len(DATA)-1
            self.send_response(206 if value else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(end-start+1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", '"changed"' if fault == "changed" else '"v1"')
            if value:
                left = 0 if fault == "bad" else start
                self.send_header("Content-Range", f"bytes {left}-{end}/{len(DATA)}")
            self.end_headers()
            if bounded and not start:
                time.sleep(0.03)  # later blocks finish first
            for i in range(start, end+1, 65536):
                if state.delay:
                    time.sleep(state.delay)
                self.wfile.write(DATA[i:min(end+1, i+65536)])
        except OSError:
            pass  # the client closes its initial discovery request
        finally:
            if bounded:
                with state.lock:
                    state.running -= 1


class AdaptiveTest(unittest.TestCase):
    def test_increase_backoff_and_recover(self):
        w = AdaptiveWindow(4)
        self.assertEqual(w.limit, 4)
        for _ in range(5):
            w.observe(0.1, False)
        self.assertEqual(w.limit, 4)
        w.observe(0.5, False)
        self.assertEqual(w.limit, 4)
        w.observe(0.6, False)
        self.assertEqual(w.limit, 4)
        w.observe(0.7, False)
        self.assertEqual(w.limit, 2)
        w.observe(0.1, True)
        self.assertEqual(w.limit, 1)
        for _ in range(20):
            w.observe(0.1, False)
        self.assertEqual(w.limit, 4)

    def test_same_etag_and_cdn_helpers(self):
        from link_downloader import http_resume, media_ranges, native_ranges
        # 32-hex MD5 ETag ignores case (Bilibili Ali/Tencent/Huawei CDN mirrors).
        self.assertTrue(media_ranges.same_etag('"ABCDEF0123456789abcdef0123456789"', '"abcdef0123456789abcdef0123456789"'))
        # Non-MD5 ETag remains strictly case-sensitive.
        self.assertFalse(media_ranges.same_etag('"V1-AbC"', '"V1-abc"'))
        self.assertFalse(media_ranges.same_etag('', '"abc"'))
        # Bilibili .bilivideo.com and .bilivideo.cn share the same resource identity; arbitrary hosts do not.
        a = http_resume.resource("https://upos-sz-mirrorali.bilivideo.com/upgcxcode/1/2/video.m4s?sig=a", "BiliBili")
        b = http_resume.resource("https://upos-sz-mirrorhw.bilivideo.cn/upgcxcode/1/2/video.m4s?sig=b", "BiliBili")
        c = http_resume.resource("https://evil.example/upgcxcode/1/2/video.m4s", "BiliBili")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        # Case-insensitive header lookup.
        self.assertEqual(native_ranges._hget({"etag": '"x"'}, "ETag"), '"x"')
        self.assertEqual(native_ranges._hget({"content-range": "bytes 0-1/2"}, "Content-Range"), "bytes 0-1/2")

        # rank_candidate_urls puts fastest URL first and ignores failing URLs.
        class _FakeReq:
            def __init__(self): self.url = ""; self.headers = {}
            def copy(self):
                r = _FakeReq(); r.url = self.url; r.headers = dict(self.headers); return r
        class _FakeResp:
            def __init__(self, delay, size): self._delay = delay; self._left = size
            def read(self, n):
                if self._left <= 0: return b""
                time.sleep(self._delay)
                take = min(n, self._left); self._left -= take; return b"x" * take
            def close(self): pass
        def fake_opener(req):
            if "fail." in req.url: raise OSError("boom")
            if "slow." in req.url: return _FakeResp(0.02, 128 * 1024)
            return _FakeResp(0.0, 128 * 1024)
        ranked = native_ranges.rank_candidate_urls(
            ["https://fail.example/a", "https://slow.example/a", "https://fast.example/a"],
            _FakeReq(),
            fake_opener,
            probe_bytes=128 * 1024,
            timeout=1.0,
        )
        self.assertEqual(ranked[0], "https://fast.example/a")
        self.assertEqual(ranked[-1], "https://fail.example/a")

    def test_respects_lower_user_cap(self):
        w = AdaptiveWindow(2)
        for _ in range(10):
            w.observe(0.05, False)
        self.assertEqual(w.limit, 2)


class ParallelTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        server = self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.calls, server.lock = [], threading.Lock()
        server.running = server.peak = 0
        server.fault = ""
        server.delay = 0.001
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        dns = patch.object(web_media, "resolve_public_host",
                           return_value=[(socket.AF_INET, server.server_address)])
        dns.start()
        self.addCleanup(dns.stop)

    def transfer(self, connections=4, limit=0):
        stage = self.root / str(len(self.server.calls))
        stage.mkdir()
        started = time.perf_counter()
        result = web_media.run(dict(operation="download_web_media", stage=str(stage),
                                    url=URL, resume_id=ID, connections=connections,
                                    limit_kib=limit))
        elapsed = time.perf_counter() - started
        self.assertEqual(hashlib.sha256((stage / result["filename"]).read_bytes()).hexdigest(), HASH)
        self.assertFalse(list(self.root.glob(".link-resume-*")))
        return elapsed

    def test_out_of_order_and_short_tail(self):
        self.transfer(3)
        self.assertTrue(2 <= self.server.peak <= 3)
        self.assertEqual(len(self.server.calls), 7)
        self.assertTrue(all(tag == '"v1"' for _, tag in self.server.calls[1:]))

    def test_resume_unaligned_prefix(self):
        point = Checkpoint(self.root, ID, URL)
        with point.create(URL, '"v1"', len(DATA)) as f:
            part = DATA[:65536]
            f.write(part)
            point.digest.update(part)
            point.save(f)
        self.transfer()
        self.assertIn(("bytes=65536-", '"v1"'), self.server.calls)
        self.assertIn((f"bytes=65536-{BLOCK+65535}", '"v1"'), self.server.calls)

    def test_rejected_or_changed_block_falls_back_from_committed_prefix(self):
        for fault in ("bad", "changed", "ignored"):
            with self.subTest(fault=fault):
                self.server.fault = fault
                self.transfer()
                self.assertEqual(self.server.calls[-1], (f"bytes={BLOCK}-", '"v1"'))

    def test_transient_block_retries_only_that_block(self):
        self.server.fault = "transient"
        self.transfer()
        self.assertEqual(self.server.calls.count((f"bytes={BLOCK}-{2*BLOCK-1}", '"v1"')), 2)
        self.assertEqual(len(self.server.calls), 8)

    def test_server_busy_stops_and_preserves_prefix(self):
        self.server.fault = "busy"
        with self.assertRaises(web_media.WebMediaError):
            self.transfer()
        point = Checkpoint(self.root, ID, URL)
        self.assertTrue(point.restore(len(DATA)))
        self.assertEqual(point.offset, BLOCK)
        self.assertEqual(self.server.calls.count((f"bytes={BLOCK}-{2*BLOCK-1}", '"v1"')), 1)

    def test_single_connection_and_rate_limit(self):
        self.transfer(1)
        self.transfer(4, 1048576)
        self.assertEqual(self.server.calls, [(None, None), (None, None)])
        with patch("link_downloader.media_ranges.time.sleep") as sleep, \
                patch("link_downloader.media_ranges.time.monotonic", return_value=5):
            RateLimit(128).consume(65536)
            sleep.assert_called_once_with(0.5)


if __name__ == "__main__":
    import statistics
    case = ParallelTest()
    try:
        case.setUp()
        case.server.delay = 0.005
        runs = {1: [], 4: []}
        for n in (1, 4, 4, 1, 1, 4):
            runs[n].append(round(case.transfer(n), 3))
        print(len(DATA), HASH, runs)
        print("median speedup", round(statistics.median(runs[1])/statistics.median(runs[4]), 2))
    finally:
        case.doCleanups()
