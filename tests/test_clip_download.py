"""Task #81: offline acceptance for single-video clip (download_ranges) downloads.

Every byte in this module is produced on this machine.  The reference
implementation read first (never modified) is
``.tmp/dr-src/link-downloader-fb5fca2.../app/core.py:1330-1332``::

    from yt_dlp.utils import download_range_func
    opts['download_ranges'] = download_range_func(None, [tuple(task.section)])
    opts['force_keyframes_at_cuts'] = task.precise

The production worker is driven through its public stdin/stdout protocol.  The
real clipping test serves a locally synthesised, time-coded video from a
loopback HTTP server; yt-dlp's real ``download_ranges``/FFmpeg path performs the
cut and the locked ffprobe plus a decoded first frame verify the result.  No
real site, account, user data, VM, lock edit or packaging step is touched.
Child processes decode their output with an explicit UTF-8 encoding.

The clip contract under test:
  * the UI adds a "视频片段" (``clip``) output mode with two time inputs, valid
    only for a parsed, trusted-duration, non-live single video;
  * ``VideoQueue.enqueue(operation='download_clip', clip_range={...})`` stores
    the range only on clip records and ``DownloadJob.start`` carries it through
    the existing stdin only when requested;
  * the worker validates refreshed metadata (duration/live) before the cut and
    publishes exactly one completed segment file; a failure never falls back to
    a full download.
"""

from __future__ import annotations

import http.server
import io
import json
import os
import shutil
import socketserver
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QTreeWidgetItem  # noqa: E402
from yt_dlp.utils import DownloadError  # noqa: E402

from link_downloader import (  # noqa: E402
    bilibili_login,
    clip_download,
    download_job as download_job_module,
    link_page as link_page_module,
    video_queue as video_queue_module,
    worker,
)
from link_downloader.download_job import DownloadJob, publish_video  # noqa: E402
from link_downloader.link_input import LinkCandidate  # noqa: E402
from link_downloader.link_page import USER_ROLE, LinkPage  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_ENGINE_NAME = "SingleVideoDL"
ENGINE_DIR = ROOT / ".tools" / "bin"
FFMPEG = ENGINE_DIR / "ffmpeg.exe"
FFPROBE = ENGINE_DIR / "ffprobe.exe"
ACCEPT = ROOT / ".tmp" / "clip-81-acceptance"

VIDEO_URL = "https://www.bilibili.com/video/BV1Clip81/?p=1"
VIDEO_SOURCE_URL = "http://www.bilibili.com/video/BV1Clip81/?p=1"
OTHER_URL = "https://www.youtube.com/watch?v=clip81other"
START_MS = 2000
END_MS = 3500
EXPECTED_SECONDS = (END_MS - START_MS) / 1000.0
HEIGHT = 720

_APP = None
_SEGMENT_TEMPLATES = {}
LAST_SESSIONS = {}

# The whole suite is offline: nothing but the loopback fixture may be reached.
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "0.0.0.0"}
_REAL_CONNECT = socket.socket.connect
_REAL_CREATE_CONNECTION = socket.create_connection
_REAL_GETADDRINFO = socket.getaddrinfo


def _is_loopback(address):
    if isinstance(address, tuple) and address:
        return str(address[0]) in _LOOPBACK
    return str(address) in _LOOPBACK


def _guarded_connect(sock, address):
    if not _is_loopback(address):
        raise AssertionError(f"outbound network access is forbidden here: {address!r}")
    return _REAL_CONNECT(sock, address)


def _guarded_create_connection(address, *args, **kwargs):
    if not _is_loopback(address):
        raise AssertionError(f"outbound network access is forbidden here: {address!r}")
    return _REAL_CREATE_CONNECTION(address, *args, **kwargs)


def _guarded_getaddrinfo(host, *args, **kwargs):
    if str(host) not in _LOOPBACK:
        raise AssertionError(f"outbound name resolution is forbidden here: {host!r}")
    return _REAL_GETADDRINFO(host, *args, **kwargs)


def install_offline_guard():
    socket.socket.connect = _guarded_connect
    socket.create_connection = _guarded_create_connection
    socket.getaddrinfo = _guarded_getaddrinfo


def remove_offline_guard():
    socket.socket.connect = _REAL_CONNECT
    socket.create_connection = _REAL_CREATE_CONNECTION
    socket.getaddrinfo = _REAL_GETADDRINFO


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    install_offline_guard()
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadClip81Test")


def tearDownModule():
    remove_offline_guard()


def _scratch(prefix):
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(path)))


def run_command(argv, timeout=60):
    """Run a local tool with explicit UTF-8 decoding on Windows."""
    return subprocess.run(
        [str(part) for part in argv], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def probe_json(path, entries):
    result = run_command([
        FFPROBE, "-v", "error", "-show_entries", entries, "-of", "json", str(path),
    ])
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def probe_streams(path):
    return probe_json(
        path, "stream=index,codec_type,codec_name,r_frame_rate,width,height"
    ).get("streams", [])


def probe_duration(path):
    info = probe_json(path, "format=duration")
    return float(info["format"]["duration"])


def first_frame_rgb(path, timestamp=0.02):
    """Decode one frame to a 1x1 RGB pixel (no image library needed)."""
    result = subprocess.run([
        str(FFMPEG), "-hide_banner", "-loglevel", "error",
        "-ss", str(timestamp), "-i", str(path), "-frames:v", "1",
        "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], capture_output=True, timeout=30)
    if result.returncode != 0 or len(result.stdout) < 3:
        return None
    return tuple(result.stdout[:3])


def color_matches(actual, expected, tolerance=24):
    """Chroma subsampling may shift a decoded pixel by a few steps."""
    if actual is None:
        return False
    return all(abs(int(a) - int(e)) <= tolerance for a, e in zip(actual, expected))


def numeric_tokens(text):
    """Every number that appears in a name, as plain digit strings."""
    import re
    return [token for token in re.findall(r"\d+", text) if token]


def carries_range_marker(name, start_ms, end_ms):
    """A clipped name must carry the start and the end of its range."""
    digits = "".join(numeric_tokens(name))
    starts = {str(start_ms), str(start_ms // 1000)}
    ends = {str(end_ms), str(end_ms // 1000)}
    return (any(variant in digits for variant in starts)
            and any(variant in digits for variant in ends))


# Seconds 0..5 carry a distinct, easily decoded colour; a sine track makes the
# media a real A/V container rather than a video-only stream.
COLOR_SECONDS = ["red", "green", "blue", "yellow", "magenta", "cyan"]
COLOR_EXPECTED = {
    0: (254, 0, 0), 1: (1, 128, 1), 2: (0, 0, 255),
    3: (255, 255, 0), 4: (255, 0, 255), 5: (0, 255, 255),
}
FPS = 10
WIDTH = 1280
HEIGHT_PX = 720


def generate_timed_media(directory, duration=6):
    """Create an offline A/V file whose picture identifies its timestamp."""
    source = Path(directory) / "clip-source.mp4"
    argv = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
    for color in COLOR_SECONDS[:duration]:
        argv += ["-f", "lavfi", "-t", "1", "-i",
                 f"color=c={color}:s={WIDTH}x{HEIGHT_PX}:r={FPS}"]
    argv += ["-f", "lavfi", "-t", str(duration), "-i",
             "sine=frequency=440:sample_rate=8000"]
    links = "".join(f"[{i}:v]" for i in range(duration))
    argv += [
        "-filter_complex", f"{links}concat=n={duration}:v=1:a=0[v]",
        "-map", "[v]", "-map", f"{duration}:a",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(source),
    ]
    result = run_command(argv, timeout=120)
    assert result.returncode == 0, result.stderr
    assert source.is_file() and source.stat().st_size > 0
    return source


def segment_template(duration=EXPECTED_SECONDS):
    """A real, finished segment of exactly the given length."""
    key = round(float(duration), 3)
    if key not in _SEGMENT_TEMPLATES:
        directory = _scratch("clip81-template-")
        source = Path(directory) / f"segment-{key}.mp4"
        result = run_command([
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-t", f"{key}", "-i",
            f"testsrc=size=64x64:r={FPS}",
            "-f", "lavfi", "-t", f"{key}", "-i",
            "sine=frequency=440:sample_rate=8000",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(source),
        ], timeout=60)
        assert result.returncode == 0, result.stderr
        _SEGMENT_TEMPLATES[key] = source
    return _SEGMENT_TEMPLATES[key]


class LoopbackMedia:
    """Serve one local media file to the real yt-dlp clip downloader."""

    def __init__(self, directory):
        handler = type("Handler", (http.server.SimpleHTTPRequestHandler,), {
            "__init__": lambda self, *a, **kw: http.server.SimpleHTTPRequestHandler.__init__(
                self, *a, directory=str(directory), **kw),
            "log_message": lambda self, *a: None,
        })
        self.server = socketserver.TCPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/clip-source.mp4"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class ClipDL(worker.SingleVideoDL):
    """Real yt-dlp downloader with the site-supplied metadata restored.

    A loopback direct-media fixture publishes neither a duration nor a format
    id through GenericIE.  A real site publishes both, and the production clip
    path needs them: the duration to validate the requested range and the
    ``bv``/height fields to honour the chosen resolution.  Only those metadata
    fields are added; option building, extraction and the FFmpeg segment
    download stay entirely inside the production worker and the locked yt-dlp.
    """

    duration_seconds = 6.0
    height = HEIGHT

    def extract_info(self, url, download=True, **kwargs):
        info = super().extract_info(url, download=download, **kwargs)
        if not isinstance(info, dict):
            return info
        updated = dict(info)
        if not updated.get("duration"):
            updated["duration"] = float(self.duration_seconds)
        formats = []
        for fmt in updated.get("formats") or []:
            fmt = dict(fmt)
            fmt["format_id"] = f"bv{self.height}"
            fmt["height"] = self.height
            fmt["vcodec"] = "h264"
            fmt["acodec"] = "aac"
            formats.append(fmt)
        if formats:
            updated["formats"] = formats
        return updated


class _Stdin:
    def __init__(self, payload):
        self.buffer = io.BytesIO(payload)


def run_worker(request, *, engine):
    """Drive the real worker main() in process and return its JSON frames."""
    payload = json.dumps(request, ensure_ascii=False).encode("utf-8")
    stdout = io.StringIO()
    bili = mock.Mock()
    youtube = mock.Mock()
    patches = [
        mock.patch.object(worker, _ENGINE_NAME, engine),
        mock.patch.object(worker.bilibili_login, "attach_session", bili),
        mock.patch.object(worker.youtube_login, "attach_session", youtube),
        mock.patch.object(sys, "stdin", _Stdin(payload)),
    ]
    for patch in patches:
        patch.start()
    try:
        with redirect_stdout(stdout):
            worker.main()
    finally:
        for patch in reversed(patches):
            patch.stop()
    LAST_SESSIONS["bilibili"] = bili
    LAST_SESSIONS["youtube"] = youtube
    return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]


class FakeClipEngine:
    """In-process stand-in recording options and the clip metadata path."""

    calls = []
    scenario = {}

    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})
        FakeClipEngine.calls.append({"params": dict(self.params)})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        FakeClipEngine.calls[-1].update(
            {"url": url, "download": bool(download), "params": dict(self.params)}
        )
        scenario = FakeClipEngine.scenario
        mode = scenario.get("mode", "ok")
        if mode == "download_error":
            raise DownloadError("ERROR: ffmpeg: cut failed")
        if mode == "partial_error":
            raise DownloadError("ERROR: This format cannot be partially downloaded. Aborting")
        if mode == "metadata_changed":
            duration = scenario.get("duration", 2.0)
        elif mode == "metadata_unknown":
            duration = None
        else:
            duration = scenario.get("duration", 100.0)
        return {
            "id": "clip81", "title": scenario.get("title", "片段样片"),
            "duration": duration,
            "is_live": scenario.get("is_live", False),
            "formats": [{"format_id": "bv", "vcodec": "h264", "height": HEIGHT}],
        }

    def process_ie_result(self, info, download=True, extra_info=None):
        scenario = FakeClipEngine.scenario
        if scenario.get("mode") == "download_error":
            raise DownloadError("ERROR: ffmpeg: cut failed")
        if scenario.get("mode") == "partial_error":
            raise DownloadError("ERROR: This format cannot be partially downloaded. Aborting")
        stage = Path(self.params["paths"]["home"])
        if scenario.get("mode") == "ignored_range":
            saved = stage / "untrimmed.mp4"
            saved.write_bytes(b"untrimmed")
            for hook in self.params.get("post_hooks") or []:
                hook(str(saved))
            return {"id": "clip81", "filepath": str(saved)}
        list(self.params["download_ranges"](info, self))
        clip_range = scenario.get("clip_range") or {}
        start = clip_range.get("start_ms", START_MS)
        end = clip_range.get("end_ms", END_MS)
        label = clip_download.file_label({"start_ms": start, "end_ms": end})
        saved = stage / f"片段样片 [clip81] {label}.mp4"
        shutil.copyfile(segment_template(scenario.get("output_duration",
                                                      EXPECTED_SECONDS)), saved)
        if scenario.get("extra_file"):
            # A second finished-looking segment must never be published as
            # this task's output.
            shutil.copyfile(segment_template(), stage / f"片段样片 [clip81] {label} (2).mp4")
        for hook in self.params.get("post_hooks") or []:
            hook(str(saved))
        return {"id": "clip81", "filepath": str(saved)}


class OfflineGuardTest(unittest.TestCase):
    """The suite itself may not reach anything but the loopback fixture."""

    def test_outbound_connections_are_refused(self):
        with self.assertRaises(AssertionError):
            socket.create_connection(("203.0.113.1", 80), timeout=1)
        with self.assertRaises(AssertionError):
            socket.getaddrinfo("www.bilibili.com", 443)

    def test_the_loopback_fixture_is_still_reachable(self):
        with self.assertRaises(OSError):
            # Nothing listens here; the guard must let the attempt through and
            # let the socket layer report the refusal.
            socket.create_connection(("127.0.0.1", 9), timeout=1)


class ClipTimeParsingTest(unittest.TestCase):
    def test_request_duration_is_already_in_milliseconds(self):
        limit = clip_download.MAX_DURATION_MS
        for ms in (1, 12346, limit):
            self.assertEqual(clip_download.duration_from_request(ms), ms)
        for bad in (None, False, True, 0, -1, limit + 1, "1000", 1.0, [], {}):
            with self.subTest(value=bad):
                self.assertIsNone(clip_download.duration_from_request(bad))

    def test_extreme_metadata_duration_is_untrusted(self):
        self.assertIsNone(clip_download.info_duration_ms({"duration": 1e308}))

    def test_native_section_must_match_finite_endpoints(self):
        interval = {"start_ms": 1000, "end_ms": 2000}
        applied = []
        list(clip_download.native_ranges(interval, applied.append)({"duration": 3}))
        clip_download.require_applied(interval, applied, required=True)
        for bad in (float("nan"), float("inf"), 10**500, 3):
            with self.assertRaises(clip_download.ClipError):
                clip_download.require_applied(
                    interval, [{"start_time": 1, "end_time": bad}], required=True)

    """The user's own time text: accepted forms, and what must be refused."""

    def test_seconds_and_clock_forms(self):
        cases = {
            "0": 0, "2": 2000, "2.5": 2500, "2.05": 2050, "2.005": 2005,
            "90": 90000, "00:00:02": 2000, "00:00:02.500": 2500,
            "00:01:03": 63000, "01:00:00": 3600000, "1:02:03.456": 3723456,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(clip_download.parse_time_ms(text), expected)

    def test_invalid_text_is_refused_without_adjustment(self):
        for text in ("", "   ", "abc", "-1", "1.2345", "NaN", "inf", "1,5",
                     "00:00:60", "00:60:00", "1:2:3:4", "2.5s", "1e3", "."):
            with self.subTest(text=text):
                with self.assertRaises(clip_download.ClipError):
                    clip_download.parse_time_ms(text)

    def test_range_requires_a_strictly_later_end(self):
        with self.assertRaises(clip_download.ClipError):
            clip_download.parse_range("3", "3")
        with self.assertRaises(clip_download.ClipError):
            clip_download.parse_range("3", "2")
        self.assertEqual(clip_download.parse_range("2", "3.5"),
                         {"start_ms": 2000, "end_ms": 3500})

    def test_range_over_the_allowed_maximum_is_refused(self):
        with self.assertRaises(clip_download.ClipError):
            clip_download.parse_range("0", str(clip_download.MAX_DURATION_MS // 1000 + 1))

    def test_queue_range_must_be_plain_positive_milliseconds(self):
        self.assertEqual(
            clip_download.validate_clip_range({"start_ms": 0, "end_ms": 1500}),
            {"start_ms": 0, "end_ms": 1500},
        )
        for bad in (
            {"start_ms": -1, "end_ms": 1500},
            {"start_ms": 1000, "end_ms": 1000},
            {"start_ms": 2000, "end_ms": 1000},
            {"start_ms": 1000.0, "end_ms": 1500},
            {"start_ms": True, "end_ms": 1500},
            {"start_ms": 1000, "end_ms": True},
            {"start_ms": "1000", "end_ms": 1500},
            {"start_ms": 1000},
            {"start_ms": 1000, "end_ms": 10 ** 15},
            "1000-1500",
            None,
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(clip_download.ClipError):
                    clip_download.validate_clip_range(bad)

    def test_duration_is_only_trusted_when_finite_and_positive(self):
        self.assertEqual(clip_download.info_duration_ms({"duration": 12.3456}), 12346)
        self.assertEqual(clip_download.info_duration_ms({"duration": 6}), 6000)
        for bad in ({"duration": 0}, {"duration": -1}, {"duration": float("nan")},
                    {"duration": float("inf")}, {"duration": None}, {},
                    {"duration": True}, {"duration": 10 ** 12},
                    {"duration": 6, "is_live": True}):
            with self.subTest(bad=bad):
                self.assertIsNone(clip_download.info_duration_ms(bad))


@unittest.skipUnless(FFMPEG.is_file() and FFPROBE.is_file(),
                     "locked FFmpeg/FFprobe are unavailable")
class RealClipDownloadTest(unittest.TestCase):
    """Real yt-dlp download_ranges on offline, time-coded media."""

    def setUp(self):
        self.temp = _scratch("clip81-real-")
        self.stage = self.temp / "stage"
        self.stage.mkdir()
        self.source = generate_timed_media(self.temp)
        self.server = LoopbackMedia(self.temp)
        self.addCleanup(self.server.close)
        from link_downloader import public_network, web_media
        # Offline fixture: only this literal loopback URL is allowed through
        # the production guard for the real yt-dlp/FFmpeg clip path.
        self.enterContext(mock.patch.object(
            public_network, "check_syntax", lambda url: None))
        self.enterContext(mock.patch.object(
            web_media, "resolve_public_host",
            lambda host, port: [(socket.AF_INET, ("127.0.0.1", port))]
            if host == "127.0.0.1" else []))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.env = dict(os.environ)
        self.env["NO_PROXY"] = "127.0.0.1,localhost"
        self.env["PYTHONIOENCODING"] = "utf-8"

    def request(self, **changes):
        body = {
            "operation": "download_clip", "url": self.server.url,
            "stage": str(self.stage), "height": HEIGHT,
            "clip_range": {"start_ms": START_MS, "end_ms": END_MS},
        }
        body.update(changes)
        return body

    def test_real_cut_keeps_av_and_starts_at_the_target_time(self):
        from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

        location = FFmpegPostProcessor._ffmpeg_location
        token = location.set(str(self.temp / "unavailable-ffmpeg"))
        try:
            with mock.patch.dict(os.environ, self.env, clear=False):
                frames = run_worker(self.request(), engine=ClipDL)
            self.assertEqual(location.get(), str(self.temp / "unavailable-ffmpeg"))
        finally:
            location.reset(token)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        filename = frames[-1]["filename"]
        output = self.stage / filename
        self.assertTrue(output.is_file(), frames)
        self.assertNotEqual(output.name, self.source.name, "a clip must not be the full source")
        self.assertTrue(carries_range_marker(filename, START_MS, END_MS), filename)

        streams = probe_streams(output)
        video_streams = [s for s in streams if s["codec_type"] == "video"]
        self.assertTrue(video_streams, streams)
        self.assertTrue(any(s["codec_type"] == "audio" for s in streams), streams)
        self.assertEqual(video_streams[0].get("width"), WIDTH)
        self.assertEqual(video_streams[0].get("height"), HEIGHT_PX)
        duration = probe_duration(output)
        self.assertGreater(duration, 0)
        self.assertLessEqual(abs(duration - EXPECTED_SECONDS), 2.0 / FPS + 0.05)

        # 2.0 s into the source is the blue second; 3.2 s is yellow.
        self.assertTrue(color_matches(first_frame_rgb(output, 0.02), COLOR_EXPECTED[2]),
                        "the first decoded frame must be the requested start time")
        self.assertTrue(color_matches(first_frame_rgb(output, 1.2), COLOR_EXPECTED[3]))

        evidence = {
            "source": str(self.source.name),
            "source_duration": probe_duration(self.source),
            "clip_range_ms": [START_MS, END_MS],
            "expected_duration": EXPECTED_SECONDS,
            "output_duration": duration,
            "measured_difference_seconds": abs(duration - EXPECTED_SECONDS),
            "container_tolerance_seconds": 2.0 / FPS + 0.05,
            "fps": video_streams[0].get("r_frame_rate"),
            "width": video_streams[0].get("width"),
            "height": video_streams[0].get("height"),
            "first_frame_rgb": list(first_frame_rgb(output, 0.02)),
            "expected_first_rgb": list(COLOR_EXPECTED[2]),
            "last_frame_rgb": list(first_frame_rgb(output, 1.2)),
            "expected_last_rgb": list(COLOR_EXPECTED[3]),
            "streams": streams,
            "output_name": filename,
        }
        ACCEPT.mkdir(parents=True, exist_ok=True)
        (ACCEPT / "real-clip-evidence.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def test_a_range_past_the_real_duration_is_refused(self):
        # The refreshed metadata knows the real length; the request does not.
        with mock.patch.dict(os.environ, self.env, clear=False):
            frames = run_worker(self.request(clip_range={"start_ms": 5000, "end_ms": 9000}),
                                engine=ClipDL)
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertTrue(any(w in frames[-1]["text"] for w in ("时长", "范围", "片段")), frames[-1])
        self.assertEqual(list(self.stage.iterdir()), [],
                         "a refused clip must not publish a file")

    def test_ffmpeg_failure_has_a_fixed_error_and_no_full_file(self):
        # A broken locked-FFmpeg directory forces the real section download to
        # fail; the worker must report a readable error and never publish the
        # untouched source.
        bad = self.temp / "no-ffmpeg-here"
        bad.mkdir()
        with mock.patch.object(worker, "ENGINE_DIR", bad), \
                mock.patch.dict(os.environ, self.env, clear=False):
            frames = run_worker(self.request(), engine=ClipDL)
        final = [f for f in frames if f["kind"] in {"result", "error"}][-1]
        self.assertEqual(final["kind"], "error", frames)
        text = final["text"]
        self.assertTrue(any(word in text for word in ("片段", "裁剪", "FFmpeg", "处理", "下载失败")), text)
        self.assertNotIn(str(self.source), text)
        self.assertEqual(
            [p.name for p in self.stage.iterdir()], [],
            "a failed clip must leave no full or half-finished segment",
        )


class WorkerClipContractTest(unittest.TestCase):
    """Options, metadata revalidation and fixed errors on the worker seam."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="clip81-worker-", dir=str(_scratch("")))
        self.addCleanup(self.temp.cleanup)
        self.stage = Path(self.temp.name) / "stage"
        self.stage.mkdir()
        FakeClipEngine.calls = []
        FakeClipEngine.scenario = {"mode": "ok"}

    def request(self, **changes):
        body = {
            "operation": "download_clip", "url": VIDEO_URL,
            "stage": str(self.stage), "height": HEIGHT,
            "clip_range": {"start_ms": START_MS, "end_ms": END_MS},
        }
        body.update(changes)
        return body

    def run_request(self, request=None, **changes):
        return run_worker(request or self.request(**changes), engine=FakeClipEngine)

    def clip_options(self):
        for call in FakeClipEngine.calls:
            if "download_ranges" in call["params"]:
                return call["params"]
        self.fail("the worker never built a clip option set")

    def test_ignored_range_discards_file_before_probe(self):
        FakeClipEngine.scenario = {"mode": "ignored_range"}
        with mock.patch.object(clip_download, "verify_output") as probe:
            frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        probe.assert_not_called()
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_download_ranges_single_interval_and_force_keyframes(self):
        frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        options = self.clip_options()
        ranges = options.get("download_ranges")
        self.assertTrue(callable(ranges), "yt-dlp needs a native range callable")
        sections = list(ranges({"duration": 100.0}, None))
        self.assertEqual(len(sections), 1, "exactly one interval may be requested")
        self.assertAlmostEqual(float(sections[0]["start_time"]), START_MS / 1000.0, places=3)
        self.assertAlmostEqual(float(sections[0]["end_time"]), END_MS / 1000.0, places=3)
        self.assertIs(options.get("force_keyframes_at_cuts"), True)
        self.assertEqual(Path(options["ffmpeg_location"]).resolve(), ENGINE_DIR.resolve())

    def test_original_single_video_format_and_session_boundary_are_reused(self):
        frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        options = self.clip_options()
        self.assertIn("[height=720]", options["format"])
        self.assertIn("bv*", options["format"])
        self.assertIn("ba", options["format"])
        self.assertEqual(options.get("noplaylist"), True)
        self.assertEqual(options["paths"]["home"], str(self.stage))
        url = FakeClipEngine.calls[0]["url"]
        self.assertEqual(url, VIDEO_URL)
        self.assertNotEqual(url, VIDEO_SOURCE_URL)

    def test_bilibili_part_identity_and_session_scope_survive_the_clip(self):
        part_url = "https://www.bilibili.com/video/BV1Clip81/?p=2"
        # The part probe is a site lookup; it is stubbed so this suite stays
        # strictly offline while the part identity itself is still carried.
        with mock.patch.object(worker.bilibili, "require_part"):
            frames = self.run_request(url=part_url)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertEqual(FakeClipEngine.calls[0]["url"], part_url)
        bili = LAST_SESSIONS["bilibili"]
        youtube = LAST_SESSIONS["youtube"]
        self.assertTrue(bili.called)
        self.assertTrue(youtube.called)
        self.assertEqual(bili.call_args.args[1], part_url)
        self.assertEqual(youtube.call_args.args[1], part_url)

    def test_an_http_source_is_still_extracted_over_https(self):
        frames = self.run_request(url=VIDEO_SOURCE_URL)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertTrue(FakeClipEngine.calls[0]["url"].startswith("https://"))
        self.assertEqual(LAST_SESSIONS["bilibili"].call_args.args[1], VIDEO_SOURCE_URL)

    def test_the_range_is_checked_inside_the_native_callback_without_a_second_read(self):
        # The refreshed metadata is read once; the interval is validated
        # inside yt-dlp's own range callback instead of extracting again.
        frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        metadata_reads = [call for call in FakeClipEngine.calls if call.get("download") is False]
        self.assertEqual(len(metadata_reads), 1,
                         "the clip path must not extract the video a second time")
        ranges = self.clip_options()["download_ranges"]
        with self.assertRaises(clip_download.ClipError):
            list(ranges({"duration": 1.0}, None))
        with self.assertRaises(clip_download.ClipError):
            list(ranges({"duration": 100.0, "is_live": True}, None))
        sections = list(ranges({"duration": 100.0}, None))
        self.assertEqual(len(sections), 1)

    def test_inspect_reports_trusted_duration_ms_only(self):
        FakeClipEngine.scenario = {"mode": "ok", "duration": 12.3456}
        result = self.run_inspect()[-1]
        self.assertEqual(result["kind"], "result", result)
        self.assertEqual(result.get("duration_ms"), 12346)
        for bad in (0, -1, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                FakeClipEngine.scenario = {"mode": "ok", "duration": bad}
                result = self.run_inspect()[-1]
                self.assertNotIn("duration_ms", result, result)
        FakeClipEngine.scenario = {"mode": "ok", "is_live": True}
        result = self.run_inspect()[-1]
        self.assertNotIn("duration_ms", result, result)

    def run_inspect(self):
        return run_worker({"operation": "inspect", "url": VIDEO_URL}, engine=FakeClipEngine)

    def test_metadata_shrunk_below_end_is_refused_before_download(self):
        FakeClipEngine.scenario = {"mode": "metadata_changed", "duration": 2.5}
        frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertTrue(any(w in frames[-1]["text"] for w in ("时长", "范围", "片段")), frames[-1])
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_unknown_or_live_metadata_is_refused_before_download(self):
        for mode, extra in (("metadata_unknown", {}), ("ok", {"is_live": True})):
            with self.subTest(mode=mode, extra=extra):
                FakeClipEngine.scenario = {"mode": mode, **extra}
                frames = self.run_request()
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertTrue(any(w in frames[-1]["text"] for w in ("时长", "直播", "片段")), frames[-1])
                self.assertEqual(list(self.stage.iterdir()), [])

    def test_ffmpeg_failure_never_falls_back_to_the_full_video(self):
        FakeClipEngine.scenario = {"mode": "download_error"}
        frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        text = frames[-1]["text"]
        self.assertTrue(any(w in text for w in ("片段", "裁剪", "FFmpeg", "处理", "下载失败")), text)
        self.assertNotIn("ffmpeg:", text)
        self.assertNotIn(VIDEO_URL, text)
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_a_format_without_a_section_protocol_is_reported_explicitly(self):
        FakeClipEngine.scenario = {"mode": "partial_error"}
        frames = self.run_request()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertTrue(any(w in frames[-1]["text"] for w in ("片段", "格式", "支持")), frames[-1])
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_a_too_long_pseudo_completion_is_never_published(self):
        # A very short clip whose "finished" file is obviously longer must not
        # be published: the length check may not be a flat one-second window,
        # because a one-second surplus dwarfs a sub-second segment.
        clip_range = {"start_ms": 200, "end_ms": 400}
        FakeClipEngine.scenario = {"mode": "ok", "clip_range": clip_range,
                                    "output_duration": 1.1}
        frames = self.run_request(clip_range=clip_range)
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertNotIn("result", [frame["kind"] for frame in frames], frames)
        self.assertTrue(any(word in frames[-1]["text"] for word in ("时长", "片段", "不符")),
                        frames[-1])

    def test_a_segment_within_a_small_tolerance_is_still_published(self):
        # The opposite guard: a finished segment that matches the requested
        # interval within the container tolerance is published normally.
        clip_range = {"start_ms": START_MS, "end_ms": END_MS}
        FakeClipEngine.scenario = {"mode": "ok", "clip_range": clip_range,
                                    "output_duration": EXPECTED_SECONDS + 0.2}
        frames = self.run_request(clip_range=clip_range)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertTrue((self.stage / frames[-1]["filename"]).is_file())

    def test_only_one_completed_segment_is_published(self):
        # A stray second segment in the stage must not be published; the task
        # either names the one unambiguous file or refuses.
        FakeClipEngine.scenario = {"mode": "ok", "extra_file": True}
        frames = self.run_request()
        final = frames[-1]
        if final["kind"] == "result":
            published = [p for p in self.stage.iterdir()
                         if p.suffix.lower() == ".mp4" and "(2)" not in p.name]
            self.assertEqual(len(published), 1, published)
        else:
            self.assertEqual(final["kind"], "error", frames)


class _SignalJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)
    active = False


class ClipDownloadJobTest(unittest.TestCase):
    """clip_range crosses the process boundary only when explicitly asked."""

    def setUp(self):
        self.temp = _scratch("clip81-ipc-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))

    def start(self, operation, **kwargs):
        job = DownloadJob()
        job.process = mock.Mock()
        self.addCleanup(lambda: shutil.rmtree(job.stage, ignore_errors=True)
                        if job.stage is not None else None)
        job.start(operation, VIDEO_URL, directory=str(self.temp), height=HEIGHT, **kwargs)
        return job

    def test_clip_range_is_carried_on_stdin_for_clip_only(self):
        clip_range = {"start_ms": START_MS, "end_ms": END_MS}
        job = self.start("download_clip", clip_range=clip_range)
        self.assertEqual(job.request["operation"], "download_clip")
        self.assertEqual(job.request["clip_range"], clip_range)
        self.assertEqual(job.request["height"], HEIGHT)
        self.assertIn("stage", job.request)
        self.assertNotIn("subtitle_track", job.request)
        self.assertNotIn("context_url", job.request)

    def test_old_calls_and_other_operations_have_no_clip_field(self):
        for operation in ("download", "download_audio", "download_cover",
                          "download_subtitle", "download_danmaku"):
            with self.subTest(operation=operation):
                job = self.start(operation)
                self.assertNotIn("clip_range", job.request)
                self.assertNotIn("clip_range", json.dumps(job.request))
        old = self.start("download")
        self.assertEqual(old.request["height"], HEIGHT)

    def test_publish_keeps_the_segment_name_and_no_stale_source(self):
        stage = self.temp / ".link-download-clip"
        stage.mkdir()
        label = clip_download.file_label({"start_ms": START_MS, "end_ms": END_MS})
        name = f"片段样片 [clip81] {label}.mp4"
        (stage / name).write_bytes(b"clipped")
        (stage / "clip-source.mp4").write_bytes(b"full source")
        published = publish_video(stage, name)
        self.assertEqual(published.name, name)
        self.assertEqual(published.read_bytes(), b"clipped")
        self.assertTrue((stage / "clip-source.mp4").is_file())

    def test_chinese_error_frame_decodes_as_utf8(self):
        payload = json.dumps({
            "operation": "download_clip", "url": "not a link",
            "stage": str(self.temp), "height": HEIGHT,
            "clip_range": {"start_ms": START_MS, "end_ms": END_MS},
        }, ensure_ascii=False)
        env = dict(os.environ)
        env["NO_PROXY"] = "*"
        env["PYTHONIOENCODING"] = "utf-8"
        completed = subprocess.run(
            [sys.executable, "-m", "link_downloader.worker"], cwd=str(ROOT),
            input=payload, capture_output=True, encoding="utf-8", errors="replace",
            timeout=60, env=env,
        )
        frames = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        self.assertIn("error", [f["kind"] for f in frames], frames)
        text = frames[-1]["text"]
        self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in text))


class FakeClipQueueJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0

    def start(self, operation, url, *, directory=None, height=None,
              context_url=None, subtitle_track=None, clip_range=None):
        self.starts.append({
            "operation": operation, "url": url, "directory": directory,
            "height": height, "context_url": context_url,
            "subtitle_track": subtitle_track, "clip_range": clip_range,
        })

    def cancel(self):
        self.cancels += 1


class ClipQueueTest(unittest.TestCase):
    """Range storage, retry / restart persistence, and legacy compatibility."""

    _ABSENT = object()

    def setUp(self):
        self.temp = _scratch("clip81-queue-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.job = FakeClipQueueJob()
        self.queue = VideoQueue(self.temp, worker=self.job)
        self.addCleanup(self.close)

    def close(self):
        queue = self.queue
        if getattr(queue, "_clip81_closed", False):
            return
        queue._clip81_closed = True
        if queue.current is not None:
            queue.shutdown()
        else:
            queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def persisted(self):
        path = self.temp / "video-tasks.json"
        if not path.is_file():
            return []
        return json.loads(path.read_text(encoding="utf-8"))["tasks"]

    def enqueue(self, clip_range=_ABSENT, **changes):
        fields = dict(url=VIDEO_URL, name="片段样片（片段）", directory=str(self.temp),
                      height=HEIGHT, operation="download_clip")
        if clip_range is not self._ABSENT:
            fields["clip_range"] = clip_range
        fields.update(changes)
        return self.queue.enqueue(**fields)

    def test_clip_range_is_persisted_only_on_clip_records(self):
        valid = {"start_ms": START_MS, "end_ms": END_MS}
        task = self.enqueue(valid)
        self.assertIsNotNone(task)
        self.assertEqual(task["operation"], "download_clip")
        self.assertEqual(task["clip_range"], valid)
        self.assertEqual(task["height"], HEIGHT)
        self.queue.start_next()
        self.assertEqual(self.job.starts[0], {
            "operation": "download_clip", "url": VIDEO_URL,
            "directory": str(self.temp), "height": HEIGHT,
            "context_url": None, "subtitle_track": None, "clip_range": valid,
        })
        self.assertEqual(self.persisted()[0]["clip_range"], valid)

        plain = self.queue.enqueue(url=OTHER_URL, name="普通", directory=str(self.temp),
                                   height=1080)
        self.assertNotIn("clip_range", plain)
        self.assertNotIn("clip_range", json.dumps(self.persisted()[1]))

    def test_invalid_clip_ranges_are_refused_without_a_record(self):
        bad_ranges = [
            {"start_ms": -1, "end_ms": 3500},
            {"start_ms": 2000, "end_ms": 2000},
            {"start_ms": 3000, "end_ms": 2000},
            {"start_ms": 2000.0, "end_ms": 3500},
            {"start_ms": True, "end_ms": 3500},
            {"start_ms": 0, "end_ms": True},
            {"start_ms": 0, "end_ms": 10 ** 15},
            {"start_ms": "2000", "end_ms": 3500},
            {"start_ms": 2000},
            None,
        ]
        for clip_range in bad_ranges:
            with self.subTest(clip_range=clip_range):
                task = self.enqueue(clip_range=clip_range)
                self.assertIsNone(task)
                self.assertTrue(self.queue.error)
                self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in self.queue.error))
        self.assertEqual(self.persisted(), [])

    def test_zero_start_is_a_valid_clip_range(self):
        valid = {"start_ms": 0, "end_ms": 1500}
        task = self.enqueue(valid)
        self.assertIsNotNone(task)
        self.assertEqual(task["clip_range"], valid)

    def test_cancel_failed_retry_and_restart_keep_the_range(self):
        valid = {"start_ms": START_MS, "end_ms": END_MS}
        task = self.enqueue(valid)
        self.queue.start_next()
        self.queue.progress("正在裁剪片段…", 40)
        self.assertEqual(self.queue.tasks[task["id"]]["percent"], 40)
        self.queue.cancel(task["id"])
        self.queue.finished({"kind": "cancelled"})
        self.assertEqual(self.queue.tasks[task["id"]]["clip_range"], valid)

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["clip_range"], valid)
        self.assertEqual(self.job.starts[1]["height"], HEIGHT)
        self.queue.finished({"kind": "error", "text": "片段裁剪失败"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")
        self.assertEqual(self.queue.tasks[task["id"]]["clip_range"], valid)

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[2]["clip_range"], valid)
        self.queue.finished({"kind": "result", "path": str(self.temp / "clip.mp4")})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "completed")
        self.assertEqual(self.persisted()[0]["clip_range"], valid)

    def test_restart_preserves_range_and_height(self):
        valid = {"start_ms": START_MS, "end_ms": END_MS}
        task = self.enqueue(valid)
        self.queue.start_next()
        self.queue.finished({"kind": "result", "path": str(self.temp / "clip.mp4")})
        self.close()
        self.queue = VideoQueue(self.temp, worker=FakeClipQueueJob())
        reopened = self.queue.tasks[task["id"]]
        self.assertEqual(reopened["clip_range"], valid)
        self.assertEqual(reopened["height"], HEIGHT)
        self.assertEqual(reopened["url"], VIDEO_URL)

    def test_legacy_records_are_left_untouched(self):
        old = [
            {"id": "old-queued", "provider": "video", "name": "a.mp4", "status": "queued",
             "url": "https://video.example.test/a", "saveDir": str(self.temp), "percent": 0},
            {"id": "old-audio", "provider": "video", "name": "b.mp3", "status": "completed",
             "url": "https://video.example.test/b", "saveDir": str(self.temp),
             "percent": 100, "operation": "download_audio"},
        ]
        (self.temp / "video-tasks.json").write_text(
            json.dumps({"tasks": old}, ensure_ascii=False), encoding="utf-8"
        )
        self.close()
        self.queue = VideoQueue(self.temp, worker=FakeClipQueueJob())
        self.assertNotIn("clip_range", json.dumps(self.queue.tasks, ensure_ascii=False))
        self.assertEqual(self.queue.tasks["old-queued"]["status"], "paused")
        self.assertEqual(self.queue.tasks["old-audio"]["operation"], "download_audio")

    def test_other_operations_still_work_without_a_range(self):
        for operation, height in (("download", 720), ("download_audio", None),
                                  ("download_cover", None)):
            with self.subTest(operation=operation):
                task = self.queue.enqueue(url=VIDEO_URL, name="x", directory=str(self.temp),
                                          height=height, operation=operation)
                self.assertIsNotNone(task)
                self.assertNotIn("clip_range", task)
                self.queue.start_next()
                self.assertIsNone(self.job.starts[-1]["clip_range"])
                self.queue.finished({"kind": "error", "text": "停止"})


class _SignalEngine(QObject):
    ready = Signal()
    stopped = Signal(str)


class _FakePan:
    def __init__(self):
        self.engine = _SignalEngine()


class _FakeVideo:
    def __init__(self):
        self.writable = True
        self.error = ""
        self.calls = []

    def enqueue(self, **fields):
        self.calls.append(fields)
        return {"id": f"task-{len(self.calls)}", **fields}


class _SignalHistory(QObject):
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.error = ""
        self.binds = []

    def bind(self, history_id, task_id):
        self.binds.append((history_id, task_id))

    def record_parsed(self, source, url, name):
        return "history-81"


def add_ready_entry(page, url, *, title="片段样片", heights=(1080, 720),
                    duration_ms=6000, is_live=False, mode="single", parts=None,
                    enqueue_url=""):
    candidate = LinkCandidate(line=1, source="video", url=url)
    entry = {
        "candidate": candidate, "issue": None, "status": "ready", "title": title,
        "heights": list(heights), "duration_ms": duration_ms, "is_live": is_live,
        "history_id": None, "canonical_url": "", "message": "", "row": None,
        "parts": list(parts or []), "checked_pages": set(), "mode": mode,
        "enqueue_url": enqueue_url, "part_states": {}, "collection": [],
        "checked_indexes": set(), "entry_states": {}, "via_web": False,
        "subtitle_tracks": [],
    }
    row = QTreeWidgetItem(["1", "视频", url, ""])
    row.setData(0, USER_ROLE, len(page.entries))
    entry["row"] = row
    page.items.addTopLevelItem(row)
    page.entries.append(entry)
    return entry


class ClipUiTest(unittest.TestCase):
    """Input formats, validation, and no stale values across entries."""

    def setUp(self):
        self.temp = _scratch("clip81-ui-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.video = _FakeVideo()
        self.history = _SignalHistory()
        self.page = LinkPage(self.video, _FakePan(), self.history, job=_SignalJob())
        self.addCleanup(self.page.deleteLater)
        self.page.directory.setText(str(self.temp))
        self.page.update_controls()
        self.combo = self.page.findChild(QComboBox, "videoOutputModeCombo")
        self.start_input = self.page.findChild(QLineEdit, "clipStartInput")
        self.end_input = self.page.findChild(QLineEdit, "clipEndInput")

    def select(self, entry):
        self.page.items.setCurrentItem(entry["row"])
        if _APP is not None:
            _APP.processEvents()

    def add(self):
        if not self.page.add_button.isEnabled():
            return False
        self.page.add_button.click()
        return True

    def choose_clip(self):
        index = self.combo.findData("clip")
        self.assertNotEqual(index, -1, "videoOutputModeCombo needs a clip value")
        self.combo.setCurrentIndex(index)
        if _APP is not None:
            _APP.processEvents()

    def ready(self, **changes):
        entry = add_ready_entry(self.page, VIDEO_URL, enqueue_url=VIDEO_URL, **changes)
        self.select(entry)
        return entry

    def test_combo_adds_clip_and_keeps_existing_modes(self):
        self.assertIsNotNone(self.combo)
        labels = [self.combo.itemText(i) for i in range(self.combo.count())]
        data = [self.combo.itemData(i) for i in range(self.combo.count())]
        # The old modes keep their order; the clip mode is appended last.
        self.assertEqual(labels[:5], ["视频", "仅音频（MP3）", "仅封面", "仅字幕", "仅弹幕"])
        self.assertEqual(data[:5], ["video", "audio", "cover", "subtitle", "danmaku"])
        self.assertIn("clip", data)
        self.assertEqual(labels[data.index("clip")], "视频片段")
        self.assertEqual(data.index("clip"), len(data) - 1, "the clip mode is appended last")
        self.assertEqual(self.combo.currentData(), "video")

    def test_clip_inputs_appear_only_for_clip_mode(self):
        self.assertIsNotNone(self.start_input)
        self.assertIsNotNone(self.end_input)
        self.ready()
        self.assertTrue(self.start_input.isHidden())
        self.choose_clip()
        self.assertFalse(self.start_input.isHidden())
        self.assertFalse(self.end_input.isHidden())
        self.combo.setCurrentIndex(self.combo.findData("video"))
        self.assertTrue(self.start_input.isHidden())

    def test_seconds_and_clock_inputs_produce_the_same_range(self):
        for start_text, end_text in (("2", "3.5"), ("2.000", "00:00:03.500"),
                                     ("00:00:02", "3.500")):
            with self.subTest(start=start_text, end=end_text):
                self.page.clear()
                self.ready()
                self.choose_clip()
                self.start_input.setText(start_text)
                self.end_input.setText(end_text)
                self.add()
                call = self.video.calls[-1]
                self.assertEqual(call["operation"], "download_clip")
                self.assertEqual(call["clip_range"], {"start_ms": 2000, "end_ms": 3500})
                self.assertEqual(call["url"], VIDEO_URL)
                self.assertTrue(carries_range_marker(call["name"], 2000, 3500),
                                call["name"])

    def test_height_and_history_are_preserved_for_clip(self):
        entry = self.ready()
        entry["history_id"] = "history-81"
        self.page.quality.setCurrentIndex(self.page.quality.findData(720))
        self.choose_clip()
        self.start_input.setText("2")
        self.end_input.setText("3.5")
        self.add()
        call = self.video.calls[0]
        self.assertEqual(call["height"], 720)
        self.assertEqual(self.history.binds, [("history-81", "task-1")])
        self.assertEqual(entry["status"], "queued")

    def test_invalid_inputs_show_chinese_errors_without_queueing(self):
        cases = [
            ("-1", "3.5"), ("NaN", "3.5"), ("inf", "3.5"),
            ("3.5", "2"), ("2", "2"), ("2", "7"), ("abc", "3.5"),
            ("", "3.5"), ("2", ""), ("1.2345", "3.5"),
        ]
        for start_text, end_text in cases:
            with self.subTest(start=start_text, end=end_text):
                self.page.clear()
                self.ready()
                self.choose_clip()
                self.start_input.setText(start_text)
                self.end_input.setText(end_text)
                before = len(self.video.calls)
                self.page.notice.setText("")
                self.add()
                self.assertEqual(len(self.video.calls), before, "invalid input must not enqueue")
                self.assertTrue(self.page.notice.text())
                self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in self.page.notice.text()))
                self.assertEqual(self.combo.currentData(), "clip", "no silent fallback to full video")
                self.assertEqual(self.start_input.text(), start_text, "no silent adjustment")

    def test_editing_a_time_field_replaces_the_old_value(self):
        self.ready()
        self.choose_clip()
        self.start_input.setText("2")
        self.start_input.setText("1")
        self.end_input.setText("3.5")
        self.add()
        call = self.video.calls[-1]
        self.assertEqual(call["clip_range"], {"start_ms": 1000, "end_ms": 3500})
        self.assertEqual(self.start_input.text(), "1")

    def test_switching_and_clearing_entries_reset_clip_values(self):
        self.ready()
        self.choose_clip()
        self.start_input.setText("2")
        self.end_input.setText("3.5")
        second = add_ready_entry(self.page, VIDEO_URL, enqueue_url=VIDEO_URL)
        self.select(second)
        self.assertEqual(self.combo.currentData(), "video")
        self.assertEqual(self.start_input.text(), "")
        self.assertEqual(self.end_input.text(), "")
        self.page.clear()
        third = add_ready_entry(self.page, VIDEO_URL, enqueue_url=VIDEO_URL)
        self.select(third)
        self.assertEqual(self.start_input.text(), "")
        self.assertEqual(self.end_input.text(), "")

    def test_clip_requires_a_trusted_duration_and_a_single_video(self):
        for duration_ms in (None, 0, -1):
            with self.subTest(duration=duration_ms):
                self.page.clear()
                self.ready(duration_ms=duration_ms)
                self.assertFalse(self.clip_is_usable(),
                                 "a clip needs a known, finite, positive duration")

        # A live video never publishes a trusted duration, so the clip mode
        # is not offered for it.
        self.page.clear()
        self.ready(is_live=True, duration_ms=None)
        self.assertFalse(self.clip_is_usable(), "a live video has no clip range")

        parts = [{"page": 1, "title": "上", "url": VIDEO_URL},
                 {"page": 2, "title": "下", "url": VIDEO_URL}]
        self.page.clear()
        entry = self.ready(parts=parts)
        entry["checked_pages"] = {1, 2}
        self.select(entry)
        self.assertFalse(self.clip_is_usable(), "a multi-part video is not a single video")

        for mode in ("collection", "space", "favorites", "playlist", "web",
                     "gallery", "kuaishou", "x", "instagram", "xiaohongshu"):
            with self.subTest(mode=mode):
                self.page.clear()
                self.ready(mode=mode)
                # Collections share the outer box with single-video controls.
                self.assertFalse(self.page.collection_tree.isHidden())
                self.assertTrue(self.combo.isHidden())
                self.assertFalse(self.clip_is_usable())
                self.assertTrue(self.start_input.isHidden())
                self.assertTrue(self.end_input.isHidden())

    def clip_is_usable(self):
        """The clip mode must refuse to produce a task without a range."""
        index = self.combo.findData("clip")
        if index == -1:
            return False
        if not self.combo.isItemEnabled(index):
            return False
        self.combo.setCurrentIndex(index)
        if _APP is not None:
            _APP.processEvents()
        self.start_input.setText("2")
        self.end_input.setText("3.5")
        before = len(self.video.calls)
        self.page.notice.setText("")
        if not self.add():
            return False
        queued = len(self.video.calls) > before
        if queued:
            return True
        # A refusal is acceptable: it must show a readable message.
        self.assertTrue(self.page.notice.text())
        return False


if __name__ == "__main__":
    unittest.main()
