"""Offline reproduction and regression for review item C5.

Unknown-length direct media is delivered by the real worker transport against a
loopback HTTP fixture (only ``web_media.resolve_public_host`` is mapped to
127.0.0.1 in the child).  All media samples are generated locally with the
locked FFmpeg.  Nothing leaves this machine.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCRATCH = ROOT / ".tmp" / "review-media"
SCRATCH.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import output_verify, web_media  # noqa: E402
from link_downloader.download_job import publish_video  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.media_resume import Checkpoint  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None
FFMPEG = ROOT / ".tools" / "bin" / "ffmpeg.exe"
FFPROBE = ROOT / ".tools" / "bin" / "ffprobe.exe"
ENGINE_DIR = ROOT / ".tools" / "bin"
HOST = "review-media.test"
PAGE = f"http://{HOST}/page/index.html"


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])


def run_tool(argv, timeout=60):
    return subprocess.run(
        [str(part) for part in argv], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def generate_clip(directory):
    """A small fast-start MP4 whose moov atom precedes the media data."""
    target = Path(directory) / "clip.mp4"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=22050:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", "-movflags", "+faststart", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


def generate_nofast_clip(directory):
    target = Path(directory) / "nofast.mp4"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=22050:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


def generate_webm(directory):
    target = Path(directory) / "clip.webm"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=22050:duration=1",
        "-c:v", "libvpx-vp9", "-b:v", "50k", "-pix_fmt", "yuv420p",
        "-c:a", "libopus", "-b:a", "16k", "-shortest", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


def generate_ts(directory):
    target = Path(directory) / "clip.ts"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=22050:duration=1",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", "-f", "mpegts", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


def generate_subtitle_mkv(directory):
    subtitle = Path(directory) / "s.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
    target = Path(directory) / "subs.mkv"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=22050:duration=1",
        "-i", subtitle, "-map", "0:v", "-map", "1:a", "-map", "2:s",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-c:s", "srt", "-shortest", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


def generate_zero_packet_mp4(directory):
    target = Path(directory) / "zero-frames.mp4"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=1",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-frames:v", "0", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


def generate_mp3(directory):
    target = Path(directory) / "clip.mp3"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1",
        "-c:a", "libmp3lame", "-b:a", "64k", target,
    ])
    assert result.returncode == 0, result.stderr
    return target.read_bytes()


_RUNNER = r"""
import json
import os
import socket
from pathlib import Path

import link_downloader.web_media as wm

HOST = os.environ["REVIEW_MEDIA_HOST"]
PORT = int(os.environ["REVIEW_MEDIA_PORT"])
original = wm.resolve_public_host


def fake(host, port):
    if str(host).lower() == HOST:
        return [(socket.AF_INET, ("127.0.0.1", PORT))]
    return original(host, port)


wm.resolve_public_host = fake

from link_downloader import worker

engine = os.environ.get("REVIEW_MEDIA_ENGINE_DIR")
if engine:
    worker.ENGINE_DIR = Path(engine)

worker.main()
"""


class Route:
    def __init__(self, *, body=b"", content_type=None, length=None,
                 chunked=False, chunk_size=4096, terminal_chunk=True, status=200):
        self.body = body
        self.content_type = content_type
        self.length = length
        self.chunked = chunked
        self.chunk_size = chunk_size
        self.terminal_chunk = terminal_chunk
        self.status = status


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - http.server contract
        route = self.server.routes.get(urlsplit(self.path).path)
        if route is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        self.send_response(route.status)
        if route.content_type:
            self.send_header("Content-Type", route.content_type)
        self.send_header("Connection", "close")
        if route.chunked:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for start in range(0, len(route.body), route.chunk_size):
                    piece = route.body[start:start + route.chunk_size]
                    self.wfile.write(f"{len(piece):x}\r\n".encode("ascii"))
                    self.wfile.write(piece)
                    self.wfile.write(b"\r\n")
                if route.terminal_chunk:
                    self.wfile.write(b"0\r\n\r\n")
            except OSError:
                pass
        else:
            if route.length is not None:
                self.send_header("Content-Length", str(route.length))
            self.end_headers()
            if route.body:
                try:
                    self.wfile.write(route.body)
                except OSError:
                    pass
        self.close_connection = True

    def log_message(self, _format, *_args):
        pass


class MediaServer:
    def __init__(self):
        self.routes = {}
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.routes = self.routes
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class QueueWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []

    def start_web_media(self, url, *, directory, task_id):
        self.starts.append({"url": url, "directory": directory, "task_id": task_id})


class FakeHttpResponse:
    """Close-delimited response with no declared length for in-process tests."""

    def __init__(self, body, content_type, status=200):
        self.status = status
        self.headers = {"content-type": content_type}
        self.content_length = None
        self.chunked = False
        self._body = body

    def body_chunks(self, limit=None):
        for start in range(0, len(self._body), 65536):
            yield self._body[start:start + 65536]

    def close(self):
        pass


@unittest.skipUnless(FFMPEG.is_file() and FFPROBE.is_file(),
                     "locked FFmpeg/FFprobe are unavailable")
class UnknownLengthMediaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample_dir = Path(tempfile.mkdtemp(prefix="samples-", dir=SCRATCH))
        cls.video = generate_clip(cls.sample_dir)
        cls.nofast = generate_nofast_clip(cls.sample_dir)
        cls.webm = generate_webm(cls.sample_dir)
        cls.ts = generate_ts(cls.sample_dir)
        cls.subs_mkv = generate_subtitle_mkv(cls.sample_dir)
        cls.zero_frames = generate_zero_packet_mp4(cls.sample_dir)
        cls.mp3 = generate_mp3(cls.sample_dir)
        # Half of a fast-start MP4 keeps the moov atom readable at the front
        # while the media data is cut off.
        cls.truncated = cls.video[:len(cls.video) // 2]
        cls.truncated_nofast = cls.nofast[:len(cls.nofast) // 2]
        probe = run_tool([
            FFPROBE, "-v", "error", "-protocol_whitelist", "file",
            "-show_entries", "format=format_name,duration:stream=codec_type,codec_name",
            "-of", "json", cls.sample_dir / "clip.mp4",
        ])
        assert probe.returncode == 0, probe.stderr
        cut = cls.sample_dir / "cut.mp4"
        cut.write_bytes(cls.truncated)
        probe = run_tool([
            FFPROBE, "-v", "error", "-protocol_whitelist", "file",
            "-show_entries", "format=format_name,duration:stream=codec_type,codec_name",
            "-of", "json", cut,
        ])
        # The truncated sample is still reported as a readable video by the
        # existing probe: readability alone cannot prove every byte arrived.
        assert probe.returncode == 0, probe.stderr
        assert "video" in probe.stdout, probe.stdout

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.sample_dir, ignore_errors=True)

    def setUp(self):
        self.server = MediaServer()
        self.addCleanup(self.server.close)
        self.temp = Path(tempfile.mkdtemp(prefix="c5-", dir=SCRATCH))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        routes = self.server.routes
        routes["/page/index.html"] = Route(
            body=f'<html><head><title>本地样片</title></head><body>'
                 f'<video src="/media/full-unknown.mp4"></video></body></html>'.encode("utf-8"),
            content_type="text/html; charset=utf-8",
        )
        routes["/media/full-unknown.mp4"] = Route(body=self.video, content_type="video/mp4")
        routes["/media/trunc-unknown.mp4"] = Route(body=self.truncated, content_type="video/mp4")
        routes["/media/full-length.mp4"] = Route(
            body=self.video, content_type="video/mp4", length=len(self.video))
        routes["/media/trunc-length.mp4"] = Route(
            body=self.truncated, content_type="video/mp4", length=len(self.video))
        routes["/media/full-chunked.mp4"] = Route(
            body=self.video, content_type="video/mp4", chunked=True)
        routes["/media/trunc-chunked.mp4"] = Route(
            body=self.truncated, content_type="video/mp4", chunked=True)
        routes["/media/trunc-chunked-early.mp4"] = Route(
            body=self.truncated, content_type="video/mp4", chunked=True, terminal_chunk=False)
        routes["/media/full-nofast.mp4"] = Route(body=self.nofast, content_type="video/mp4")
        routes["/media/trunc-nofast.mp4"] = Route(body=self.truncated_nofast, content_type="video/mp4")
        routes["/media/full.webm"] = Route(body=self.webm, content_type="video/webm")
        routes["/media/full.ts"] = Route(body=self.ts, content_type="video/mp2t")
        routes["/media/full-subs.mkv"] = Route(body=self.subs_mkv, content_type="video/x-matroska")
        routes["/media/zero-frames.mp4"] = Route(body=self.zero_frames, content_type="video/mp4")
        routes["/media/empty-unknown.mp4"] = Route(body=b"", content_type="video/mp4")
        routes["/media/playlist.mp4"] = Route(
            body=("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\n"
                  "file:///tmp/clip.ts\n#EXT-X-ENDLIST\n").encode("ascii"),
            content_type="video/mp4")
        routes["/media/full-unknown.mp3"] = Route(body=self.mp3, content_type="audio/mpeg")

    def run_worker(self, request, timeout=90, engine_dir=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["ALL_PROXY"] = "http://127.0.0.1:9"
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["REVIEW_MEDIA_HOST"] = HOST
        env["REVIEW_MEDIA_PORT"] = str(self.server.port)
        if engine_dir is not None:
            env["REVIEW_MEDIA_ENGINE_DIR"] = str(engine_dir)
        else:
            env.pop("REVIEW_MEDIA_ENGINE_DIR", None)
        completed = subprocess.run(
            [sys.executable, "-c", _RUNNER], cwd=str(ROOT),
            input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
            capture_output=True, timeout=timeout, env=env,
        )
        frames = []
        for line in completed.stdout.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line:
                try:
                    frames.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        self.last_stderr = completed.stderr.decode("utf-8", "replace")
        kinds = [frame.get("kind") for frame in frames]
        self.assertIn("ready", kinds, (frames, self.last_stderr))
        outcomes = [frame for frame in frames if frame.get("kind") in {"result", "error"}]
        self.assertEqual(len(outcomes), 1, (frames, self.last_stderr))
        return outcomes[0], frames

    def download(self, url, name, *, engine_dir=None):
        save_dir = self.temp / f"{name}-save"
        save_dir.mkdir(parents=True, exist_ok=True)
        stage = save_dir / ".link-download-stage"
        stage.mkdir()
        outcome, frames = self.run_worker({
            "operation": "download_web_media", "url": url,
            "stage": str(stage), "height": None,
        }, engine_dir=engine_dir)
        return outcome, frames, stage, save_dir

    def finish_flow(self, outcome, stage, name, save_dir):
        """Mirror DownloadJob publication, queue completion and history binding."""
        worker = QueueWorker()
        queue = VideoQueue(save_dir, worker=worker)
        history = HistoryBridge(save_dir / "history.sqlite3")
        try:
            task = queue.enqueue(
                url=f"http://{HOST}/media/{name}.mp4", name=f"{name}.mp4",
                directory=str(save_dir), height=None, operation="download_web_media",
            )
            self.assertIsNotNone(task)
            queue.start_next()
            if outcome["kind"] == "result":
                try:
                    published = publish_video(stage, outcome["filename"])
                    result = dict(outcome, path=str(published))
                except OSError as error:
                    result = {"kind": "error", "text": str(error)}
                queue.finished(result)
            else:
                queue.finished(outcome)
            saved = queue.tasks[task["id"]]
            history_id = history.record_parsed("video", PAGE, "本地样片")
            history.bind(history_id, task["id"])
            observed = history.observe(saved, "video")
            entries = history.search("", source="video")
            return saved, observed, entries, save_dir
        finally:
            history.close()
            try:
                queue.shutdown()
            finally:
                queue.lock.unlock()
                queue.deleteLater()
                if _APP is not None:
                    _APP.processEvents()

    def assert_clean_error(self, text, *extra):
        lowered = text.lower()
        for needle in ("http", HOST.lower(), "review-media", ".mp4", ".mp3",
                       "link-download", "link-resume", *extra):
            self.assertNotIn(str(needle).lower(), lowered, text)

    def assert_rejected_flow(self, url, name, *, engine_dir=None,
                             expected_text=None):
        outcome, frames, stage, save_dir = self.download(url, name, engine_dir=engine_dir)
        self.assertNotIn("result", [frame.get("kind") for frame in frames], frames)
        self.assertEqual(outcome["kind"], "error", outcome)
        if expected_text is not None:
            self.assertEqual(outcome["text"], expected_text, outcome)
        self.assert_clean_error(outcome["text"], str(stage), str(save_dir))
        self.assertEqual([p.name for p in stage.iterdir()], [])
        saved, observed, entries, save_dir = self.finish_flow(outcome, stage, name, save_dir)
        self.assertEqual(saved["status"], "failed", saved)
        self.assertNotIn("filePath", saved)
        self.assertIsNone(observed)
        self.assertEqual(list(entries[0].files), [])
        self.assertEqual([p.name for p in save_dir.glob("*.mp4")], [])
        self.assertEqual([p.name for p in save_dir.glob("*.mp3")], [])

    # -- guards that already pass ----------------------------------------
    def test_complete_unknown_length_video_is_accepted(self):
        outcome, frames, stage, save_dir = self.download(
            f"http://{HOST}/media/full-unknown.mp4", "full-unknown")
        self.assertEqual(outcome["kind"], "result", (outcome, self.last_stderr))
        self.assertEqual((stage / outcome["filename"]).read_bytes(), self.video)
        saved, observed, entries, save_dir = self.finish_flow(
            outcome, stage, "full-unknown", save_dir)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(observed, "recorded")
        self.assertEqual(len(entries[0].files), 1)
        self.assertEqual((save_dir / outcome["filename"]).read_bytes(), self.video)

    def test_complete_length_bearing_and_chunked_video_still_work(self):
        for path, name in (("/media/full-length.mp4", "full-length"),
                           ("/media/full-chunked.mp4", "full-chunked")):
            with self.subTest(path=path):
                outcome, _frames, stage, _save = self.download(f"http://{HOST}{path}", name)
                self.assertEqual(outcome["kind"], "result", outcome)
                self.assertEqual((stage / outcome["filename"]).read_bytes(), self.video)

    def test_complete_unknown_length_audio_is_accepted(self):
        outcome, _frames, stage, _save = self.download(
            f"http://{HOST}/media/full-unknown.mp3", "full-unknown-mp3")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), self.mp3)

    def test_complete_normal_mp4_without_faststart_is_accepted(self):
        outcome, _frames, stage, _save = self.download(
            f"http://{HOST}/media/full-nofast.mp4", "full-nofast")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), self.nofast)

    def test_valid_streaming_containers_without_index_are_accepted(self):
        for path, name, data in (("/media/full.webm", "full-webm", self.webm),
                                 ("/media/full.ts", "full-ts", self.ts)):
            with self.subTest(path=path):
                outcome, _frames, stage, _save = self.download(f"http://{HOST}{path}", name)
                self.assertEqual(outcome["kind"], "result", outcome)
                self.assertEqual((stage / outcome["filename"]).read_bytes(), data)

    def test_valid_container_with_subtitle_stream_is_not_falsely_rejected(self):
        outcome, _frames, stage, _save = self.download(
            f"http://{HOST}/media/full-subs.mkv", "full-subs")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), self.subs_mkv)

    def test_page_inspection_does_not_require_media_validation(self):
        outcome, _frames = self.run_worker({
            "operation": "inspect_web_media", "url": PAGE,
        })
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual([entry["url"] for entry in outcome["entries"]],
                         [f"http://{HOST}/media/full-unknown.mp4"])

    def test_length_bearing_truncation_and_early_chunk_close_are_rejected(self):
        for path, name in (("/media/trunc-length.mp4", "trunc-length"),
                           ("/media/trunc-chunked-early.mp4", "trunc-chunked-early")):
            with self.subTest(path=path):
                outcome, _frames, stage, _save = self.download(f"http://{HOST}{path}", name)
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertEqual([p.name for p in stage.iterdir()], [])

    def test_missing_tool_skips_known_length_but_blocks_unknown_length(self):
        empty_engine = self.temp / "no-engine"
        empty_engine.mkdir()
        outcome, _frames, stage, _save = self.download(
            f"http://{HOST}/media/full-length.mp4", "no-engine-length",
            engine_dir=empty_engine)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), self.video)
        for path, name in (("/media/full-unknown.mp4", "no-engine-unknown"),
                           ("/media/full-chunked.mp4", "no-engine-chunked")):
            with self.subTest(path=path):
                self.assert_rejected_flow(
                    f"http://{HOST}{path}", name, engine_dir=empty_engine,
                    expected_text=web_media.MEDIA_CHECK_UNAVAILABLE)

    def test_tool_failure_keeps_a_recoverable_checkpoint(self):
        save_dir = self.temp / "resume-save"
        save_dir.mkdir()
        stage = save_dir / ".link-download-stage"
        stage.mkdir()
        url = f"http://{HOST}/media/full-unknown.mp4"
        task_id = "c" * 32
        point = Checkpoint(save_dir, task_id, url)
        prefix = self.video[:len(self.video) // 2]
        with point.create(url, '"v1"', len(self.video)) as handle:
            handle.write(prefix)
            point.digest.update(prefix)
            point.save(handle)
        self.assertTrue(point.restore(web_media.MEDIA_LIMIT))
        empty_engine = self.temp / "no-engine-resume"
        empty_engine.mkdir()
        outcome, frames = self.run_worker({
            "operation": "download_web_media", "url": url,
            "stage": str(stage), "height": None, "resume_id": task_id,
        }, engine_dir=empty_engine)
        self.assertNotIn("result", [frame.get("kind") for frame in frames], frames)
        self.assertEqual(outcome["text"], web_media.MEDIA_CHECK_UNAVAILABLE, outcome)
        self.assertEqual([p.name for p in stage.iterdir()], [])
        self.assertTrue(point.restore(web_media.MEDIA_LIMIT))
        self.assertEqual(point.offset, len(prefix))

    def test_empty_body_and_zero_packet_stream_are_rejected(self):
        self.assert_rejected_flow(f"http://{HOST}/media/empty-unknown.mp4",
                                  "empty-unknown",
                                  expected_text=web_media.MEDIA_EMPTY)
        self.assert_rejected_flow(f"http://{HOST}/media/zero-frames.mp4",
                                  "zero-frames",
                                  expected_text=web_media.MEDIA_CHECK_FAILED)

    def test_disguised_playlist_is_rejected(self):
        self.assert_rejected_flow(f"http://{HOST}/media/playlist.mp4",
                                  "playlist",
                                  expected_text=web_media.MEDIA_CHECK_FAILED)

    # -- the C5 defect ----------------------------------------------------
    def test_truncated_unknown_length_video_is_not_completed_published_or_recorded(self):
        self.assert_rejected_flow(
            f"http://{HOST}/media/trunc-unknown.mp4", "trunc-unknown",
            expected_text=web_media.MEDIA_CHECK_FAILED)

    def test_truncated_chunked_media_is_not_completed_published_or_recorded(self):
        self.assert_rejected_flow(
            f"http://{HOST}/media/trunc-chunked.mp4", "trunc-chunked",
            expected_text=web_media.MEDIA_CHECK_FAILED)

    def test_truncated_normal_mp4_is_rejected(self):
        self.assert_rejected_flow(
            f"http://{HOST}/media/trunc-nofast.mp4", "trunc-nofast",
            expected_text=web_media.MEDIA_CHECK_FAILED)

    def test_extensionless_inferred_type_is_validated(self):
        # WeChat public-page audio and Channels video references carry no file
        # extension; the final type comes from the response content type.
        cases = (
            ("https://mp.weixin.qq.com/s/abc",
             '<audio data-src="https://mp.weixin.qq.com/mp/voice?action=getvoice&mediaid=ab"></audio>',
             self.mp3, "audio/mpeg", ".mp3", False),
            ("https://channels.weixin.qq.com/platform/post/123",
             '<video data-src="https://finder.video.qq.com/long/path/1234"></video>',
             self.video, "video/mp4", ".mp4", False),
            ("https://channels.weixin.qq.com/platform/post/123",
             '<video data-src="https://finder.video.qq.com/long/path/1234"></video>',
             self.truncated, "video/mp4", ".mp4", True),
        )
        for index, (page, html, body, mime, suffix, truncated) in enumerate(cases):
            with self.subTest(index=index, suffix=suffix):
                page_response = FakeHttpResponse(html.encode("utf-8"), "text/html; charset=utf-8")
                with mock.patch.object(web_media, "_request", return_value=page_response):
                    entries = web_media.inspect_page(page)[1]
                self.assertEqual(len(entries), 1, entries)
                ref = entries[0]["url"]
                self.assertIn(web_media.social_media.MARKER, ref)
                stage = self.temp / f"infer-{index}"
                stage.mkdir()
                responses = [FakeHttpResponse(html.encode("utf-8"), "text/html; charset=utf-8"),
                             FakeHttpResponse(body, mime)]
                with mock.patch.object(web_media, "_request", side_effect=responses):
                    if truncated:
                        with self.assertRaises(web_media.WebMediaError) as caught:
                            web_media.download_media(ref, stage, engine_dir=ENGINE_DIR)
                        self.assertEqual(str(caught.exception), web_media.MEDIA_CHECK_FAILED)
                        self.assertEqual([p.name for p in stage.iterdir()], [])
                    else:
                        name = web_media.download_media(ref, stage, engine_dir=ENGINE_DIR)
                        self.assertTrue(name.endswith(suffix), name)
                        self.assertEqual((stage / name).read_bytes(), body)

    def test_in_process_timeout_and_unavailable_messages(self):
        for error, expected in (
                (output_verify.MediaCheckFailed(), web_media.MEDIA_CHECK_FAILED),
                (output_verify.MediaCheckUnavailable(), web_media.MEDIA_CHECK_UNAVAILABLE)):
            with self.subTest(expected=expected):
                stage = self.temp / f"mock-{len(expected)}"
                stage.mkdir()
                target = web_media._parse_target(
                    f"http://{HOST}/media/full-unknown.mp4", allow_query=False,
                    message=web_media.INVALID_MEDIA)
                with mock.patch.object(web_media, "resolve_public_host",
                                       return_value=[(socket.AF_INET, ("127.0.0.1", self.server.port))]), \
                        mock.patch.object(web_media, "verify_demux", side_effect=error):
                    with self.assertRaises(web_media.WebMediaError) as caught:
                        web_media.download_media(target.url, stage, engine_dir=ENGINE_DIR)
                self.assertEqual(str(caught.exception), expected)
                self.assertEqual([p.name for p in stage.iterdir()], [])


@unittest.skipUnless(FFMPEG.is_file() and FFPROBE.is_file(),
                     "locked FFmpeg/FFprobe are unavailable")
class DemuxHelperTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample_dir = Path(tempfile.mkdtemp(prefix="demux-samples-", dir=SCRATCH))
        cls.video = generate_clip(cls.sample_dir)
        cls.nofast = generate_nofast_clip(cls.sample_dir)
        cls.webm = generate_webm(cls.sample_dir)
        cls.ts = generate_ts(cls.sample_dir)
        cls.subs_mkv = generate_subtitle_mkv(cls.sample_dir)
        cls.zero_frames = generate_zero_packet_mp4(cls.sample_dir)
        cls.mp3 = generate_mp3(cls.sample_dir)
        cls.files = {}
        for name, data in (("clip.mp4", cls.video), ("nofast.mp4", cls.nofast),
                           ("clip.webm", cls.webm), ("clip.ts", cls.ts),
                           ("subs.mkv", cls.subs_mkv),
                           ("zero-frames.mp4", cls.zero_frames),
                           ("clip.mp3", cls.mp3),
                           ("trunc.mp4", cls.video[:len(cls.video) // 2]),
                           ("trunc-nofast.mp4", cls.nofast[:len(cls.nofast) // 2]),
                           ("playlist.mp4", b"#EXTM3U\n#EXTINF:10,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n")):
            path = cls.sample_dir / name
            path.write_bytes(data)
            cls.files[name] = path

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.sample_dir, ignore_errors=True)

    def test_timeout_grows_with_size_and_is_capped(self):
        small = output_verify.demux_timeout(0)
        medium = output_verify.demux_timeout(8 * 1024 * 1024)
        huge = output_verify.demux_timeout(10 ** 12)
        self.assertLess(small, medium)
        self.assertLessEqual(huge, output_verify.DEMUX_MAX_TIMEOUT)
        self.assertEqual(huge, output_verify.DEMUX_MAX_TIMEOUT)
        self.assertGreater(small, 0)

    def test_tool_missing_and_unknown_extension_are_unavailable(self):
        empty_engine = Path(tempfile.mkdtemp(prefix="empty-engine-", dir=SCRATCH))
        self.addCleanup(lambda: shutil.rmtree(empty_engine, ignore_errors=True))
        with self.assertRaises(output_verify.MediaCheckUnavailable):
            output_verify.verify_demux(self.files["clip.mp4"], empty_engine,
                                       extension=".mp4")
        with self.assertRaises(output_verify.MediaCheckUnavailable):
            output_verify.verify_demux(self.files["clip.mp4"], ENGINE_DIR,
                                       extension="")

    def test_timeout_kills_and_reaps_process(self):
        class FakeProcess:
            def __init__(self, command, **kwargs):
                self.command = command
                self.kwargs = kwargs
                self.waits = []
                self.killed = False

            def wait(self, timeout=None):
                self.waits.append(timeout)
                if len(self.waits) == 1:
                    raise subprocess.TimeoutExpired(self.command, timeout)
                return 0

            def kill(self):
                self.killed = True

        fake = FakeProcess([])
        with mock.patch.object(output_verify.subprocess, "Popen",
                               return_value=fake) as popen:
            with self.assertRaises(output_verify.MediaCheckUnavailable):
                output_verify.verify_demux(self.files["clip.mp4"], ENGINE_DIR,
                                           extension=".mp4", timeout=3)
        self.assertTrue(fake.killed)
        self.assertEqual(len(fake.waits), 2)
        self.assertIsNone(fake.waits[1])
        command = popen.call_args.args[0]
        self.assertIsInstance(command, list)
        for item in ("-nostdin", "-v", "error", "-xerror", "-abort_on",
                     "empty_output", "-protocol_whitelist", "file",
                     "-f", "mov,mp4,m4a,3gp,3g2,mj2", "-i",
                     "-map", "0:v?", "-map", "0:a?", "-c", "copy",
                     "-f", "null", "-"):
            self.assertIn(item, command)
        self.assertEqual(Path(command[command.index("-i") + 1]),
                         self.files["clip.mp4"].resolve())
        self.assertNotEqual(popen.call_args.kwargs.get("shell"), True)

    def test_demux_accepts_complete_media_and_rejects_damaged_or_empty(self):
        for name, extension in (("clip.mp4", ".mp4"), ("nofast.mp4", ".mp4"),
                                ("clip.webm", ".webm"), ("clip.ts", ".ts"),
                                ("subs.mkv", ".mkv"), ("clip.mp3", ".mp3")):
            with self.subTest(valid=name):
                output_verify.verify_demux(self.files[name], ENGINE_DIR,
                                           extension=extension)
        for name, extension in (("trunc.mp4", ".mp4"), ("trunc-nofast.mp4", ".mp4"),
                                ("zero-frames.mp4", ".mp4"),
                                ("playlist.mp4", ".mp4")):
            with self.subTest(invalid=name):
                with self.assertRaises(output_verify.MediaCheckFailed):
                    output_verify.verify_demux(self.files[name], ENGINE_DIR,
                                               extension=extension)


if __name__ == "__main__":
    unittest.main()
