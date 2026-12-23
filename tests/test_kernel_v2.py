"""Kernel 2.0 exercises the actual native HTTP writer against a loopback server."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from link_downloader import bandwidth, native_ranges, worker
from link_downloader.download_job import DownloadJob
from link_downloader.next_ui.controller import RealStageController
from public_network_fixture import LoopbackResolver


class Feed(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        raw = self.headers.get("Range", "")
        s.calls.append((raw, self.headers.get("If-Range")))
        a, b = raw[6:].split("-") if raw else ("", "")
        start, stop = int(a or 0), int(b)+1 if b else len(s.data)
        if b and start == s.bad_at:
            if s.mode == "busy":
                self.send_error(429)
                return
            if s.mode == "retry" and s.calls.count(s.calls[-1]) == 1:
                self.send_error(503)
                return
            if s.mode == "ignore":
                raw, start, stop = "", 0, len(s.data)
        self.send_response(206 if raw else 200)
        self.send_header("Content-Length", str(stop-start))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", '"changed"' if b and start == s.bad_at and s.mode == "etag" else s.tag)
        if raw:
            pos = start + int(bool(b) and start == s.bad_at and s.mode == "offset")
            self.send_header("Content-Range", f"bytes {pos}-{stop-1}/{len(s.data)}")
        self.end_headers()
        try:
            if b:
                time.sleep(.01)
            self.wfile.write(s.data[start:stop])
        except OSError:
            pass


class NativeRanges(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name) / "stage"
        self.folder.mkdir()
        self.s = s = ThreadingHTTPServer(("127.0.0.1", 0), Feed)
        self.addCleanup(s.server_close)
        self.resolver = LoopbackResolver().map("fixture.public.test", s.server_port)
        self.addCleanup(self.resolver.restore)
        thread = threading.Thread(target=s.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(s.shutdown)
        s.data = b"".join(bytes([n]) * 1048576 for n in range(13)) + b"tail"
        s.calls, s.mode, s.tag, s.bad_at = [], "", '"v1"', 2097152
        self.info = dict(id="m", format_id="best", vcodec="avc1", ext="mp4",
                         protocol="http", url=f"http://fixture.public.test:{s.server_port}/video")

    def transfer(self):
        dest = self.folder / "a.mp4"
        with worker.SingleVideoDL(dict(quiet=True, noprogress=True, proxy="", retries=2,
                                       no_warnings=True)) as engine, patch.object(worker, "send") as events:
            engine.dash_task = "e"*32, self.folder
            engine.range_connections = 4
            ok, _ = engine.dl(str(dest), dict(self.info))
            self.assertTrue(ok)
        self.assertEqual(dest.read_bytes(), self.s.data)
        self.assertTrue(all(tag == self.s.tag for raw, tag in self.s.calls if raw))
        return [x.kwargs.get("transport", "") for x in events.call_args_list]

    def test_accelerate(self):
        events = self.transfer()
        self.assertEqual(len(self.s.calls), 8)
        self.assertTrue(any("3 路" in e for e in events))

    def test_retry_one_block(self):
        self.s.mode = "retry"
        self.transfer()
        self.assertEqual(self.s.calls.count(("bytes=2097152-4194303", '"v1"')), 2)
        self.assertEqual(len(self.s.calls), 9)

    def test_weak_validator(self):
        self.s.tag = 'W/"v1"'
        self.transfer()
        self.assertEqual(len(self.s.calls), 1)

    def test_changed_range(self):
        self.s.mode = "etag"
        self.assertTrue(any("分片不可用" in e for e in self.transfer()))
        self.assertEqual(self.s.calls[-1][0], "bytes=2097152-")

    def test_wrong_position(self):
        self.s.mode = "offset"
        self.assertTrue(any("分片不可用" in e for e in self.transfer()))

    def test_no_retry_when_throttled(self):
        self.s.mode = "busy"
        with self.assertRaisesRegex(worker.UserError, "请求频率"):
            self.transfer()
        self.assertEqual(self.s.calls.count(("bytes=2097152-4194303", '"v1"')), 1)
        self.assertFalse((self.folder / "a.mp4").exists())

    def test_ignored_first_range(self):
        self.s.mode, self.s.bad_at = "ignore", 0
        self.assertTrue(any("分片不可用" in e for e in self.transfer()))

    def test_refresh(self):
        self.assertTrue(native_ranges.expired("https://cdn/a?deadline=1500000000", 403))
        self.assertFalse(native_ranges.expired("https://cdn/a?token=x", 403))
        self.assertFalse(native_ranges.expired("https://cdn/a?deadline=1500000000", 401))
        old = dict(self.info, extractor_key="Demo", protocol="https", url="https://cdn/old")
        fresh = dict(old, url="https://cdn/new")
        for field in ("id", "extractor_key", "height", "acodec", "format_id", "has_drm"):
            self.assertIsNone(native_ranges.replacement(old, dict(fresh, **{field: "other"})))
        with worker.SingleVideoDL(dict(proxy="")) as engine, patch.object(worker, "send"):
            engine.dash_task = "e"*32, self.folder
            engine.refresh_page = "https://example.org/watch"
            with patch.object(engine, "_http_file", side_effect=[native_ranges.ExpiredMedia(), True]) as dl, \
                    patch.object(engine, "extract_info", return_value=fresh) as read:
                self.assertTrue(engine.dl(str(self.folder/"a.mp4"), old))
                read.assert_called_once_with(engine.refresh_page, download=False)
                self.assertEqual(dl.call_args.args[1]["url"], fresh["url"])


class KernelControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_transport_messages_preserve_speed_and_progress(self):
        job = DownloadJob()
        job.cancelled = False
        job.request = {"operation": "download"}
        job.last_sample = None
        events = []
        job.progress.connect(lambda text, pct: events.append((text, pct)))
        rows = [dict(text="transfer", percent=45, metrics={"speed": 2024}),
                dict(text="adjust", transport="3 connections"),
                dict(text="checkpoint", dash_ready=True)]
        job.buffer = b"".join(json.dumps(dict(kind="progress", **r)).encode()+b"\n" for r in rows)
        with patch.object(job.process, "readAllStandardOutput", return_value=b""):
            job.read_messages()
        self.assertEqual(events, [("transfer", 45)]*2)
        self.assertEqual(job.transport, "3 connections")
        self.assertEqual(job.transfer["speed"], 2024)
        self.assertTrue(job.dash_ready)

    def test_paced(self):
        word = bandwidth.RateWord()
        self.addCleanup(word.close)
        child = bandwidth.RateWord(word.name)
        self.addCleanup(child.close)
        word.write(1048576)
        pacer = bandwidth.Pacer(child)
        start = time.monotonic()
        pacer.consume(209716)
        self.assertGreaterEqual(time.monotonic()-start, .18)
        word.write(0)
        self.assertEqual(child.read(), 0)

    def test_first_packet_does_not_predict_hours(self):
        report = worker.progress_reporter()
        event = dict(status="downloading", filename="movie", total_bytes=40*1048576,
                     downloaded_bytes=1024, elapsed=.4, eta=16000)
        with patch.object(worker, "send") as send:
            report(event)
            send.assert_not_called()
            report(dict(event, downloaded_bytes=2097152, elapsed=.42, eta=8))
            self.assertEqual(send.call_args.kwargs["metrics"]["eta"], 8)
            report(dict(event, filename="slow", elapsed=1.1))
            self.assertEqual(send.call_count, 2)

    def test_pool_and_settings(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        c = RealStageController(data_dir=Path(td.name), start_engine=False, enable_preview_jobs=False)
        self.addCleanup(c.shutdown)
        q = c._video_queue
        for key, value in [("localConcurrency", 5), ("videoConnections", True), ("localSpeedLimitKiB", -1)]:
            self.assertFalse(c.updateParams({key: value}))
        self.assertTrue(c.updateParams(dict(localSpeedLimitKiB=4096, localConcurrency=2, videoConnections=3)))
        with patch.object(DownloadJob, "start_video"):
            ids = [q.enqueue(url="https://example.org/" + str(i), name=str(i), directory=td.name,
                             height=None)["id"] for i in range(3)]
            q.start_next()
            self.assertEqual(len(q.active), 2)
            self.assertEqual(len({v[0] for v in q.active.values()}), 2)
            self.assertEqual(q._rates[ids[0]].read(), 2048*1024)
            c.setTaskLimit("video:" + ids[0], 512)
            self.assertEqual(q._rates[ids[1]].read(), 3584*1024)
            c.updateParams({"localConcurrency": 3})
            q.start_next()
            self.assertEqual(len(q.active), 3)
            self.assertEqual(q._rates[ids[2]].read(), 1792*1024)
            for tid in ids:
                q.active[tid][0].completed.emit(dict(kind="error", text="offline"))
            self.assertEqual(q._rates, {})
        self.assertEqual(c._settings.get("local_transfer")["localSpeedLimitKiB"], 4096)
        c.resetParams()
        self.assertEqual(q.limit_kib, 0)
