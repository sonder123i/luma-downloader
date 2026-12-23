"""Self-contained regression for order-shifted candidate download parity.

Runs strictly against a loopback ThreadingHTTPServer (127.0.0.1, ephemeral port)
serving synthetic local FFmpeg samples created inside a TemporaryDirectory.
Only worker._video_source and session attachment are stubbed at the extractor
boundary; worker.run(), SingleVideoDL, video_output.h264_preferred, the yt-dlp
HTTP downloader, FFmpeg merge and output_verify execute for real.
"""
from __future__ import annotations

import contextlib
import http.server
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader import bilibili_login, quality_details as qd, web_media, worker, youtube_login  # noqa: E402

ENGINE_DIR = ROOT / ".tools" / "bin"


def _ffmpeg_ready() -> bool:
    return (ENGINE_DIR / "ffmpeg.exe").is_file() and (ENGINE_DIR / "ffprobe.exe").is_file()


def _make_sample(path: Path, args: list[str]) -> Path:
    proc = subprocess.run(
        [str(ENGINE_DIR / "ffmpeg.exe"), "-y", "-nostdin", *args, str(path)],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed for {path.name}: {proc.stderr[-300:]}")
    return path


def _start_loopback_server(files: dict[str, Path]):
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            fp = files.get(self.path)
            if fp is None or not fp.is_file():
                self.send_response(404)
                self.end_headers()
                return
            data = fp.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4" if fp.suffix == ".mp4" else "audio/mp4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, thread, hits


def _ffprobe_streams(path: Path) -> list[dict]:
    proc = subprocess.run(
        [str(ENGINE_DIR / "ffprobe.exe"), "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height,r_frame_rate,duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-300:])
    return json.loads(proc.stdout)["streams"]


class TestB7OrderDownload(unittest.TestCase):
    def setUp(self):
        if not _ffmpeg_ready():
            self.skipTest("local .tools/bin/ffmpeg.exe or ffprobe.exe not present")
        self._tmp = tempfile.TemporaryDirectory(prefix="b7_order_dl_")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.media = self.base / "media"
        self.stage = self.base / "stage"
        self.media.mkdir()
        self.stage.mkdir()

        self.land30 = _make_sample(
            self.media / "land_30.mp4",
            ["-f", "lavfi", "-i", "color=c=red:s=640x360:r=30:d=0.4", "-c:v", "libx264", "-pix_fmt", "yuv420p"],
        )
        self.land60 = _make_sample(
            self.media / "land_60.mp4",
            ["-f", "lavfi", "-i", "color=c=blue:s=640x360:r=60:d=0.4", "-c:v", "libx264", "-pix_fmt", "yuv420p"],
        )
        self.port30 = _make_sample(
            self.media / "port_30.mp4",
            ["-f", "lavfi", "-i", "color=c=green:s=360x640:r=30:d=0.4", "-c:v", "libx264", "-pix_fmt", "yuv420p"],
        )
        self.audio = _make_sample(
            self.media / "audio.m4a",
            ["-f", "lavfi", "-i", "sine=frequency=440:duration=0.4", "-ar", "44100", "-c:a", "aac", "-b:a", "96k"],
        )

    def _run_with_server(self, candidates_exec: list[dict], height: int, *, vid: str):
        files = {
            "/land_30.mp4": self.land30,
            "/land_60.mp4": self.land60,
            "/port_30.mp4": self.port30,
            "/audio.m4a": self.audio,
        }
        srv, thread, hits = _start_loopback_server(files)
        try:
            url_base = f"http://fixture.public.test:{srv.server_address[1]}"
            bound = [dict(c, url=url_base + c["url"]) for c in candidates_exec]
            resolver = lambda host, port: (
                [(socket.AF_INET, ("127.0.0.1", srv.server_address[1]))]
                if host == "fixture.public.test" else []
            )

            def fake_video_source(engine, request, url, download):
                return engine.process_ie_result({
                    "id": vid, "title": "B7 order regression", "duration": 0.4,
                    "extractor": "BiliBili", "extractor_key": "BiliBili",
                    "formats": bound,
                }, download=download)

            buf = io.StringIO()
            error = None
            with mock.patch.object(worker, "_video_source", side_effect=fake_video_source), \
                 mock.patch.object(web_media, "resolve_public_host", side_effect=resolver), \
                 mock.patch.object(bilibili_login, "attach_session", return_value=False), \
                 mock.patch.object(youtube_login, "attach_session", return_value=False), \
                 mock.patch.dict("os.environ", {"NO_PROXY": "127.0.0.1,localhost,::1"}):
                with contextlib.redirect_stdout(buf):
                    try:
                        worker.run({
                            "operation": "download",
                            "url": f"https://www.bilibili.com/video/{vid}/?p=1",
                            "stage": str(self.stage),
                            "height": height,
                            "verify_output": True,
                        })
                    except Exception as exc:  # noqa: BLE001 - asserted by caller
                        error = exc
            events = [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip().startswith("{")]
            return hits, events, error
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join(timeout=5)

    def test_order_shifted_candidates_download_expected_fps_orientation_and_audio(self):
        audio = {"format_id": "30280", "url": "/audio.m4a", "vcodec": "none",
                 "acodec": "mp4a.40.2", "ext": "m4a", "tbr": 96, "protocol": "http"}
        c80 = {"format_id": "80", "url": "/land_30.mp4", "height": 360, "width": 640,
               "fps": 30, "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 600, "protocol": "http"}
        c116 = {"format_id": "116", "url": "/land_60.mp4", "height": 360, "width": 640,
                "fps": 60, "vcodec": "avc1.640032", "acodec": "none", "ext": "mp4", "tbr": 1800, "protocol": "http"}
        c80p = {"format_id": "80p", "url": "/port_30.mp4", "height": 640, "width": 360,
                "fps": 30, "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 600, "protocol": "http"}

        preview_card = qd.build({"duration": 0.4, "formats": [c80, c116, c80p, audio]})["360"]
        hits, events, error = self._run_with_server([c116, c80p, c80, audio], height=360, vid="BV1R10ORDER")
        self.assertIsNone(error)
        self.assertEqual(hits, ["/land_60.mp4", "/audio.m4a"])

        res = next(e for e in events if e.get("kind") == "result")
        saved = self.stage / res["filename"]
        self.assertTrue(saved.is_file())
        streams = _ffprobe_streams(saved)
        v = next(s for s in streams if s["codec_type"] == "video")
        a = next(s for s in streams if s["codec_type"] == "audio")
        num, den = v["r_frame_rate"].split("/")
        v_fps = float(num) / float(den)
        self.assertEqual((v["codec_name"], v["width"], v["height"], v_fps),
                         ("h264", preview_card["width"], preview_card["height"], preview_card["fps"]))
        self.assertEqual(a["codec_name"], "aac")

    def test_disappeared_explicit_height_fails_without_silent_fallback(self):
        audio = {"format_id": "30280", "url": "/audio.m4a", "vcodec": "none",
                 "acodec": "mp4a.40.2", "ext": "m4a", "tbr": 96, "protocol": "http"}
        only_360 = {"format_id": "80", "url": "/land_30.mp4", "height": 360, "width": 640,
                    "fps": 30, "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 600, "protocol": "http"}

        hits, events, error = self._run_with_server([only_360, audio], height=720, vid="BV1R10GONE")
        self.assertIsNotNone(error)
        self.assertEqual(hits, [])
        self.assertFalse(any(e.get("kind") == "result" for e in events))
        self.assertEqual(list(self.stage.glob("*.mp4")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
