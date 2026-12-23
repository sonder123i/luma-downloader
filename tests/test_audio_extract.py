"""Task #77: offline acceptance for MP3 audio extraction.

Everything in this module stays on this machine: the real locked FFmpeg is
exercised only on locally generated synthetic media, the production worker is
driven in-process with a synthetic yt-dlp engine, and the queue/UI are driven with
synthetic jobs.  No account, no real site request and no network transport is
used.  Subprocesses, when started, decode their output with an explicit UTF-8
encoding so Chinese frames stay readable on Windows.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QTreeWidgetItem  # noqa: E402
from yt_dlp.postprocessor.ffmpeg import FFmpegExtractAudioPP  # noqa: E402
from yt_dlp.utils import DownloadError  # noqa: E402

from link_downloader import (  # noqa: E402
    bilibili_login,
    download_job as download_job_module,
    link_page as link_page_module,
    video_queue as video_queue_module,
    worker,
)
from link_downloader.download_job import publish_video  # noqa: E402
from link_downloader.link_input import LinkCandidate  # noqa: E402
from link_downloader.link_page import USER_ROLE, LinkPage  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_ENGINE_NAME = "SingleVideoDL"
ENGINE_DIR = ROOT / ".tools" / "bin"
FFMPEG = ENGINE_DIR / "ffmpeg.exe"
FFPROBE = ENGINE_DIR / "ffprobe.exe"
AUDIO_URL = "https://www.bilibili.com/video/BV1Audio77/?p=1"
AUDIO_SOURCE_URL = "http://www.bilibili.com/video/BV1Audio77/?p=1"


_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadAudio77Test")


def _scratch():
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return str(path)


def run_command(argv, timeout=60):
    """Run a local tool with explicit UTF-8 decoding on Windows."""
    return subprocess.run(
        [str(part) for part in argv],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def probe_streams(path):
    result = run_command([
        FFPROBE, "-v", "error", "-show_entries",
        "stream=index,codec_type,codec_name", "-of", "json", path,
    ])
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout).get("streams", [])


def generate_media(directory, *, with_audio):
    """Create a tiny real video, optionally carrying one audio stream."""
    name = "with_audio.mp4" if with_audio else "no_audio.mp4"
    source = Path(directory) / name
    argv = [
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=1",
    ]
    if with_audio:
        argv += [
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=1",
        ]
    argv += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", "1"]
    if with_audio:
        argv += ["-c:a", "aac", "-shortest"]
    argv.append(source)
    result = run_command(argv, timeout=30)
    assert result.returncode == 0, result.stderr
    assert source.is_file() and source.stat().st_size > 0
    return source


class _LockedDownloader:
    """The minimal yt-dlp downloader surface the real postprocessor needs."""

    def __init__(self):
        self.params = {"ffmpeg_location": str(ENGINE_DIR), "progress_template": {}}

    def to_screen(self, *args, **kwargs):
        pass

    def report_warning(self, *args, **kwargs):
        pass

    def report_error(self, *args, **kwargs):
        pass

    def write_debug(self, *args, **kwargs):
        pass

    def to_console_title(self, *args, **kwargs):
        pass

    def evaluate_outtmpl(self, template, _values):
        return template


def extract_mp3(source):
    """Run the locked yt-dlp FFmpegExtractAudio postprocessor on a local file."""
    postprocessor = FFmpegExtractAudioPP(
        _LockedDownloader(), preferredcodec="mp3", preferredquality="0"
    )
    removed, information = postprocessor.run({
        "filepath": str(source),
        "ext": source.suffix.lstrip(".").lower(),
    })
    # yt-dlp deletes these once the postprocessor reports them; do the same.
    for path in removed:
        Path(path).unlink(missing_ok=True)
    return Path(information["filepath"])


@unittest.skipUnless(FFMPEG.is_file() and FFPROBE.is_file(),
                     "locked FFmpeg/FFprobe are unavailable")
class LockedFfmpegAudioTest(unittest.TestCase):
    """Real conversion on synthetic media, verified by the locked ffprobe."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio77-media-", dir=_scratch())
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def test_source_with_audio_becomes_mp3_only(self):
        source = generate_media(self.directory, with_audio=True)
        before = probe_streams(source)
        self.assertEqual(len(before), 2, before)
        self.assertTrue(any(stream["codec_type"] == "audio" for stream in before), before)

        output = extract_mp3(source)
        self.assertEqual(output.suffix, ".mp3")
        self.assertEqual(output.name, f"{source.stem}.mp3")
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 0)

        after = probe_streams(output)
        self.assertEqual(len(after), 1, after)
        self.assertEqual(after[0]["codec_type"], "audio", after)
        self.assertEqual(after[0]["codec_name"], "mp3", after)
        self.assertEqual(
            sorted(path.name for path in self.directory.iterdir()), [output.name],
            "the source container must not survive beside the MP3",
        )

    def test_source_without_audio_is_refused(self):
        from yt_dlp.postprocessor.common import PostProcessingError

        source = generate_media(self.directory, with_audio=False)
        streams = probe_streams(source)
        self.assertTrue(all(stream["codec_type"] == "video" for stream in streams), streams)

        with self.assertRaises(PostProcessingError) as raised:
            extract_mp3(source)
        self.assertIn("audio", str(raised.exception).lower())
        self.assertEqual(
            [path.name for path in self.directory.glob("*.mp3")], [],
            "a rejected conversion must not leave a partial MP3",
        )


class FakeEngine:
    """In-process stand-in recording the exact yt-dlp options the worker builds."""

    calls = []
    scenario = {}
    mp3_bytes = b""

    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        FakeEngine.calls.append({
            "url": url, "download": bool(download), "params": dict(self.params),
        })
        scenario = FakeEngine.scenario
        mode = scenario.get("mode", "ok")
        if mode == "download_error":
            raise DownloadError("ERROR: postprocessing: audio conversion failed")
        if mode == "missing_audio":
            raise DownloadError("ERROR: unable to obtain file audio codec with ffprobe")

        stage = Path(self.params["paths"]["home"])
        title = scenario.get("title", "音频样片")
        video_id = scenario.get("id", "a77")
        container = scenario.get("ext", "mp4")
        source = stage / f"{title} [{video_id}].{container}"
        source.write_bytes(b"synthetic container carrying audio")
        for hook in self.params.get("progress_hooks") or []:
            hook({"status": "finished", "filename": str(source)})

        if mode == "source_only":
            completed = source
        else:
            completed = stage / f"{title} [{video_id}].mp3"
            completed.write_bytes(FakeEngine.mp3_bytes)
            if not scenario.get("keep_source"):
                source.unlink(missing_ok=True)
            if scenario.get("extra_mp3"):
                (stage / "stray.mp3").write_bytes(b"ID3 stray")
        for hook in self.params.get("post_hooks") or []:
            hook(str(completed))
        return {
            "id": video_id, "title": title,
            "formats": [{"format_id": "ba", "vcodec": "none", "acodec": "mp4a"}],
        }


class _Stdin:
    def __init__(self, payload):
        self.buffer = io.BytesIO(payload)


class WorkerAudioDownloadTest(unittest.TestCase):
    """Drive the production worker's download_audio route without network."""

    @classmethod
    def setUpClass(cls):
        cls._fixture = tempfile.TemporaryDirectory(prefix="audio77-mp3-", dir=_scratch())
        source = generate_media(cls._fixture.name, with_audio=True)
        cls._mp3 = extract_mp3(source)
        assert cls._mp3.is_file() and cls._mp3.stat().st_size > 0
        FakeEngine.mp3_bytes = cls._mp3.read_bytes()

    @classmethod
    def tearDownClass(cls):
        FakeEngine.mp3_bytes = b""
        cls._fixture.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio77-worker-", dir=_scratch())
        self.addCleanup(self.temp.cleanup)
        self.stage = Path(self.temp.name) / "stage"
        self.stage.mkdir()
        FakeEngine.calls = []
        FakeEngine.scenario = {}

    def run_worker(self, *, url=AUDIO_URL, height=720):
        request = {
            "operation": "download_audio", "url": url,
            "stage": str(self.stage), "height": height,
        }
        stdout = io.StringIO()
        with mock.patch.object(worker, _ENGINE_NAME, FakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session") as bili, \
                mock.patch.object(worker.youtube_login, "attach_session") as youtube, \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps(request, ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        frames = [
            json.loads(line)
            for line in stdout.getvalue().splitlines() if line.strip()
        ]
        return frames, bili, youtube

    def test_download_audio_uses_bestaudio_and_locked_mp3_postprocessor(self):
        frames, bili, youtube = self.run_worker()
        kinds = [frame["kind"] for frame in frames]
        self.assertIn("ready", kinds)
        self.assertEqual(kinds[-1], "result", frames)
        result = frames[-1]
        self.assertEqual(result["filename"], "音频样片 [a77].mp3")
        self.assertTrue((self.stage / result["filename"]).is_file())

        self.assertEqual(len(FakeEngine.calls), 1)
        options = FakeEngine.calls[0]["params"]
        self.assertIn("bestaudio", options["format"])
        self.assertIn("/", options["format"], "a single-file fallback must be present")
        self.assertNotIn("[height=", options["format"], "audio mode must ignore quality")
        self.assertTrue(any(
            post.get("key") == "FFmpegExtractAudio"
            and str(post.get("preferredcodec", "")).lower() == "mp3"
            for post in options.get("postprocessors") or []
        ), options.get("postprocessors"))
        self.assertEqual(Path(options["ffmpeg_location"]).resolve(), ENGINE_DIR.resolve())

        bili.assert_called_once()
        youtube.assert_called_once()
        self.assertEqual(bili.call_args.args[1], AUDIO_URL)
        self.assertEqual(youtube.call_args.args[1], AUDIO_URL)
        self.assertNotEqual(FakeEngine.calls[0]["url"], AUDIO_SOURCE_URL)

    def test_http_audio_link_keeps_anonymous_session_boundary(self):
        frames, bili, youtube = self.run_worker(url=AUDIO_SOURCE_URL)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertEqual(bili.call_args.args[1], AUDIO_SOURCE_URL)
        self.assertEqual(youtube.call_args.args[1], AUDIO_SOURCE_URL)
        self.assertTrue(FakeEngine.calls[0]["url"].startswith("https://"))

    def test_no_audio_track_has_a_fixed_readable_error(self):
        FakeEngine.scenario = {"mode": "missing_audio"}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        text = frames[-1]["text"]
        self.assertTrue(any(word in text for word in ("音轨", "音频", "audio")), text)
        self.assertNotIn("BV1Audio77", text)
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_conversion_failure_has_a_fixed_readable_error(self):
        FakeEngine.scenario = {"mode": "download_error"}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        text = frames[-1]["text"]
        self.assertTrue(
            any(word in text for word in ("转换", "处理", "音频", "MP3", "ffmpeg")), text
        )
        self.assertNotIn("postprocessing", text)
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_source_container_is_never_reported_as_the_result(self):
        FakeEngine.scenario = {"mode": "source_only"}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertNotIn("result", [frame["kind"] for frame in frames])
        self.assertTrue((self.stage / "音频样片 [a77].mp4").is_file())

    def test_extra_mp3_in_stage_is_rejected(self):
        # The returned file must be the one and only final MP3 in the stage;
        # an unrelated stray is never published as another task's output.
        FakeEngine.scenario = {"mode": "ok", "extra_mp3": True}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertTrue((self.stage / "stray.mp3").is_file())
        self.assertTrue((self.stage / "音频样片 [a77].mp3").is_file())


class _AudioOnlyFakeEngine:
    """Stands in for the download_original_audio path (no MP3 conversion)."""

    calls = []
    scenario = {}

    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        _AudioOnlyFakeEngine.calls.append({
            "url": url, "download": bool(download), "params": dict(self.params),
        })
        stage = Path(self.params["paths"]["home"])
        title = _AudioOnlyFakeEngine.scenario.get("title", "音频样片")
        video_id = _AudioOnlyFakeEngine.scenario.get("id", "a77")
        ext = _AudioOnlyFakeEngine.scenario.get("ext", "m4a")
        source = stage / f"{title} [{video_id}].{ext}"
        source.write_bytes(b"synthetic original audio stream")
        for hook in self.params.get("post_hooks") or []:
            hook(str(source))
        return {"id": video_id, "title": title}


class WorkerOriginalAudioTest(unittest.TestCase):
    """download_original_audio: optional numeric audio_format_id selects one stream."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio77-orig-", dir=_scratch())
        self.addCleanup(self.temp.cleanup)
        self.stage = Path(self.temp.name) / "stage"
        self.stage.mkdir()
        _AudioOnlyFakeEngine.calls = []
        _AudioOnlyFakeEngine.scenario = {}

    def run_worker(self, **extra):
        request = {
            "operation": "download_original_audio", "url": AUDIO_URL,
            "stage": str(self.stage), "height": None, **extra,
        }
        stdout = io.StringIO()
        with mock.patch.object(worker, _ENGINE_NAME, _AudioOnlyFakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session"), \
                mock.patch.object(worker.youtube_login, "attach_session"), \
                mock.patch.object(worker.native_audio, "extract",
                                  return_value=("音频样片 [a77]（原音轨）.m4a",
                                                dict(codec="aac", rate=44100, channels=2, duration=1.0))) \
                        as extract, \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps(request, ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        frames = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        return frames, extract

    def test_without_format_id_keeps_bestaudio(self):
        frames, extract = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        options = _AudioOnlyFakeEngine.calls[0]["params"]
        self.assertEqual(options["format"], "bestaudio/best")
        self.assertNotIn("postprocessors", options)
        extract.assert_called_once()

    def test_numeric_format_id_selects_exact_stream(self):
        frames, extract = self.run_worker(audio_format_id="30280")
        self.assertEqual(frames[-1]["kind"], "result", frames)
        options = _AudioOnlyFakeEngine.calls[0]["params"]
        self.assertEqual(options["format"], 'ba[format_id="30280"]/bestaudio/best')
        self.assertNotIn("postprocessors", options)
        self.assertEqual(frames[-1]["filename"], "音频样片 [a77]（原音轨）.m4a")
        extract.assert_called_once()

    def test_illegal_format_id_is_rejected_before_any_request(self):
        for value in ("ba", "30280; rm -rf", "30280]/best", "../x", " 30280", 30280, "1234567890123"):
            with self.subTest(value=value):
                frames, extract = self.run_worker(audio_format_id=value)
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertIn("音轨", frames[-1]["text"])
                self.assertEqual(_AudioOnlyFakeEngine.calls, [])
                extract.assert_not_called()

    def test_selector_helper_contract(self):
        self.assertIsNone(worker._audio_format_selector(None))
        self.assertEqual(worker._audio_format_selector("30216"),
                         'ba[format_id="30216"]/bestaudio/best')
        for bad in ("", "abc", "30 216", "30216,30280", '30216"'):
            with self.assertRaises(ValueError):
                worker._audio_format_selector(bad)


class AudioPublishTest(unittest.TestCase):
    """DownloadJob's stage publish must never invent a completed file."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio77-publish-", dir=_scratch())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.stage = self.root / ".link-download-audio"
        self.stage.mkdir()

    def test_missing_mp3_is_refused_without_a_fake_completion(self):
        with self.assertRaises(OSError):
            publish_video(self.stage, "missing.mp3")
        self.assertEqual(list(self.root.iterdir()), [self.stage])
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_final_mp3_is_published_from_stage(self):
        (self.stage / "song.mp3").write_bytes(b"ID3 only audio")
        (self.stage / "source.mp4").write_bytes(b"source container")
        published = publish_video(self.stage, "song.mp3")
        self.assertEqual(published, self.root / "song.mp3")
        self.assertTrue(published.is_file())
        self.assertEqual(published.read_bytes(), b"ID3 only audio")
        self.assertFalse(list(self.stage.glob("*.mp3")))
        self.assertEqual((self.stage / "source.mp4").read_bytes(), b"source container")

    def test_child_process_output_decodes_as_utf8(self):
        # No network request is made: the invalid address is rejected locally.
        payload = json.dumps({
            "operation": "download_audio", "url": "not a link",
            "stage": str(self.stage), "height": None,
        }, ensure_ascii=False)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["NO_PROXY"] = "*"
        completed = subprocess.run(
            [sys.executable, "-m", "link_downloader.worker"],
            cwd=str(ROOT), input=payload, capture_output=True,
            encoding="utf-8", errors="replace", timeout=60, env=env,
        )
        frames = [
            json.loads(line) for line in completed.stdout.splitlines() if line.strip()
        ]
        kinds = [frame["kind"] for frame in frames]
        self.assertIn("ready", kinds, completed.stderr)
        self.assertIn("error", kinds, frames)
        self.assertTrue(any("\u4e00" <= char <= "\u9fff" for char in frames[-1]["text"]))


class FakeQueueJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.emit_cancelled_on_cancel = False

    def start(self, operation, url, *, directory=None, height=None, context_url=None):
        self.starts.append({
            "operation": operation, "url": url, "directory": directory,
            "height": height, "context_url": context_url,
        })

    def cancel(self):
        self.cancels += 1
        if self.emit_cancelled_on_cancel:
            self.completed.emit({"kind": "cancelled"})


class AudioQueueRegressionTest(unittest.TestCase):
    """Only new audio tasks carry the operation; old records keep their shape."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio77-queue-", dir=_scratch())
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def make_queue(self):
        job = FakeQueueJob()
        queue = VideoQueue(self.directory, worker=job)
        self.addCleanup(self.close_queue, queue)
        return queue, job

    @staticmethod
    def close_queue(queue):
        if getattr(queue, "_audio_test_closed", False):
            return
        queue._audio_test_closed = True
        if queue.current is not None:
            queue.worker.emit_cancelled_on_cancel = True
            queue.shutdown()
        else:
            queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def persisted(self):
        return json.loads(
            (self.directory / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]

    def test_audio_task_persists_operation_and_completes_on_mp3(self):
        queue, job = self.make_queue()
        task = queue.enqueue(
            url=AUDIO_URL, name="音频 MP3 样片", directory=str(self.directory),
            height=None, operation="download_audio",
        )
        self.assertIsNotNone(task)
        self.assertEqual(task["operation"], "download_audio")
        self.assertIsNone(task["height"])

        queue.start_next()
        self.assertEqual(job.starts, [{
            "operation": "download_audio", "url": AUDIO_URL,
            "directory": str(self.directory), "height": None, "context_url": None,
        }])
        mp3 = self.directory / "音频 MP3 样片.mp3"
        mp3.write_bytes(b"ID3 fixture")
        queue.finished({"kind": "result", "path": str(mp3)})
        self.assertEqual(queue.tasks[task["id"]]["status"], "completed")
        self.assertEqual(queue.tasks[task["id"]]["filePath"], str(mp3))
        self.assertEqual(queue.tasks[task["id"]]["operation"], "download_audio")
        self.assertEqual(self.persisted()[0]["operation"], "download_audio")

    def test_ordinary_video_keeps_its_original_record(self):
        queue, job = self.make_queue()
        task = queue.enqueue(
            url=AUDIO_URL, name="普通视频", directory=str(self.directory), height=720,
        )
        self.assertNotIn("operation", task)
        queue.start_next()
        self.assertEqual(job.starts[0]["operation"], "download")
        self.assertEqual(job.starts[0]["height"], 720)
        self.assertNotIn("operation", self.persisted()[0])

    def test_cancel_and_retry_keep_the_audio_operation(self):
        queue, job = self.make_queue()
        task = queue.enqueue(
            url=AUDIO_URL, name="重试 MP3", directory=str(self.directory),
            height=None, operation="download_audio",
        )
        queue.start_next()
        queue.cancel(task["id"])
        self.assertEqual(job.cancels, 1)
        queue.finished({"kind": "cancelled"})
        self.assertEqual(queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(queue.tasks[task["id"]]["operation"], "download_audio")

        queue.retry(task["id"])
        queue.start_next()
        self.assertEqual(job.starts[1]["operation"], "download_audio")
        queue.finished({"kind": "error", "text": "模拟转换失败"})
        self.assertEqual(queue.tasks[task["id"]]["status"], "failed")
        self.assertEqual(queue.tasks[task["id"]]["operation"], "download_audio")

        queue.retry(task["id"])
        queue.start_next()
        self.assertEqual(job.starts[2]["operation"], "download_audio")
        queue.finished({"kind": "result", "path": str(self.directory / "重试 MP3.mp3")})
        self.assertEqual(queue.tasks[task["id"]]["status"], "completed")
        self.assertEqual(self.persisted()[0]["operation"], "download_audio")

    def test_old_pending_and_completed_records_are_not_rewritten(self):
        old = [
            {"id": "old-queued", "provider": "video", "name": "a.mp4", "status": "queued",
             "url": "https://video.example.test/a", "saveDir": str(self.directory),
             "percent": 0},
            {"id": "old-running", "provider": "video", "name": "b.mp4", "status": "running",
             "url": "https://video.example.test/b", "saveDir": str(self.directory),
             "percent": 42},
            {"id": "old-done", "provider": "video", "name": "c.mp4", "status": "completed",
             "url": "https://video.example.test/c", "saveDir": str(self.directory),
             "percent": 100, "filePath": str(self.directory / "c.mp4")},
        ]
        (self.directory / "video-tasks.json").write_text(
            json.dumps({"tasks": old}, ensure_ascii=False), encoding="utf-8"
        )
        queue, _job = self.make_queue()
        for task in queue.tasks.values():
            self.assertNotIn("operation", task)
        self.assertEqual(queue.tasks["old-queued"]["status"], "paused")
        self.assertEqual(queue.tasks["old-running"]["status"], "paused")
        self.assertEqual(queue.tasks["old-done"]["status"], "completed")
        self.assertEqual(queue.tasks["old-done"]["filePath"], str(self.directory / "c.mp4"))
        for task in self.persisted():
            self.assertNotIn("operation", task)

    def test_restart_keeps_audio_operation_and_bound_file(self):
        queue, _job = self.make_queue()
        task = queue.enqueue(
            url=AUDIO_URL, name="重启 MP3", directory=str(self.directory),
            height=None, operation="download_audio",
        )
        queue.start_next()
        mp3 = self.directory / "重启 MP3.mp3"
        mp3.write_bytes(b"ID3 restart")
        queue.finished({"kind": "result", "path": str(mp3)})
        self.close_queue(queue)

        reopened, job = self.make_queue()
        self.assertEqual(reopened.tasks[task["id"]]["operation"], "download_audio")
        self.assertEqual(reopened.tasks[task["id"]]["filePath"], str(mp3))
        self.assertEqual(reopened.tasks[task["id"]]["status"], "completed")
        self.assertEqual(job.starts, [])

    def test_interrupted_audio_task_restarts_as_paused_with_operation(self):
        queue, job = self.make_queue()
        task = queue.enqueue(
            url=AUDIO_URL, name="暂停 MP3", directory=str(self.directory),
            height=None, operation="download_audio",
        )
        queue.start_next()
        self.close_queue(queue)

        persisted = self.persisted()[0]
        self.assertEqual(persisted["status"], "paused")
        self.assertEqual(persisted["operation"], "download_audio")
        reopened, job = self.make_queue()
        self.assertEqual(reopened.tasks[task["id"]]["operation"], "download_audio")
        self.assertEqual(reopened.tasks[task["id"]]["status"], "paused")


class _SignalEngine(QObject):
    ready = Signal()
    stopped = Signal(str)


class _SignalHistory(QObject):
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.error = ""
        self.binds = []
        self.parsed = []

    def bind(self, history_id, task_id):
        self.binds.append((history_id, task_id))

    def record_parsed(self, source, url, name):
        self.parsed.append((source, url, name))
        return None


class _SignalJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    active = False


class _FakeVideo:
    def __init__(self):
        self.writable = True
        self.error = ""
        self.calls = []

    def enqueue(self, **fields):
        self.calls.append(fields)
        return {"id": f"task-{len(self.calls)}", **fields}


class _FakePan:
    def __init__(self):
        self.engine = _SignalEngine()


def add_ready_entry(page, url, *, title="样片", heights=(1080, 720), mode="single", parts=None):
    candidate = LinkCandidate(line=1, source="video", url=url)
    entry = {
        "candidate": candidate, "issue": None, "status": "ready", "title": title,
        "heights": list(heights), "history_id": None, "canonical_url": "", "message": "",
        "row": None, "parts": list(parts or []), "checked_pages": set(), "mode": mode,
        "enqueue_url": "", "part_states": {}, "collection": [], "checked_indexes": set(),
        "entry_states": {}, "via_web": False,
    }
    row = QTreeWidgetItem(["1", "视频", url, ""])
    row.setData(0, USER_ROLE, len(page.entries))
    entry["row"] = row
    page.items.addTopLevelItem(row)
    page.entries.append(entry)
    return entry


class AudioUiOptionTest(unittest.TestCase):
    """The output combo lives beside quality and never leaks across entries."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="audio77-ui-", dir=_scratch())
        self.addCleanup(self.temp.cleanup)
        self.video = _FakeVideo()
        self.history = _SignalHistory()
        self.page = LinkPage(self.video, _FakePan(), self.history, job=_SignalJob())
        self.addCleanup(self.page.deleteLater)
        self.page.directory.setText(self.temp.name)
        self.page.update_controls()
        self.combo = self.page.findChild(QComboBox, "videoOutputModeCombo")

    def select(self, entry):
        self.page.items.setCurrentItem(entry["row"])
        if _APP is not None:
            _APP.processEvents()

    def add(self):
        self.page.update_controls()
        self.assertTrue(self.page.add_button.isEnabled())
        self.page.add_button.click()

    def test_combo_labels_data_and_default(self):
        self.assertIsNotNone(self.combo, "videoOutputModeCombo must exist beside quality")
        self.assertEqual(
            [self.combo.itemText(index) for index in range(self.combo.count())],
            ["视频", "仅音频（MP3）", "仅封面", "仅字幕", "仅弹幕", "视频片段"],
        )
        self.assertEqual(
            [self.combo.itemData(index) for index in range(self.combo.count())],
            ["video", "audio", "cover", "subtitle", "danmaku", "clip"],
        )
        self.assertEqual(self.combo.currentData(), "video")
        entry = add_ready_entry(self.page, AUDIO_URL)
        self.select(entry)
        self.assertEqual(self.combo.currentData(), "video")
        self.assertFalse(self.combo.isHidden())

    def test_audio_option_enqueues_through_the_existing_button(self):
        entry = add_ready_entry(self.page, AUDIO_URL)
        self.select(entry)
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.page.quality.setCurrentIndex(self.page.quality.findData(720))
        self.add()
        self.assertEqual(len(self.video.calls), 1)
        call = self.video.calls[0]
        self.assertEqual(call["operation"], "download_audio")
        self.assertIsNone(call["height"], "audio mode must ignore the chosen quality")
        self.assertEqual(call["url"], AUDIO_URL)
        self.assertTrue("MP3" in call["name"] or "音频" in call["name"], call["name"])
        self.assertEqual(entry["status"], "queued")

    def test_switching_or_clearing_entries_resets_to_video(self):
        first = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1First/")
        second = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1Second/")
        self.select(first)
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.select(second)
        self.assertEqual(self.combo.currentData(), "video")
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.page.clear()
        third = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1Third/")
        self.select(third)
        self.assertEqual(self.combo.currentData(), "video")

    def test_default_video_option_keeps_quality_and_binds_history(self):
        entry = add_ready_entry(self.page, AUDIO_URL)
        entry["history_id"] = "history-77"
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(1080))
        self.add()
        call = self.video.calls[0]
        self.assertNotEqual(call.get("operation"), "download_audio")
        self.assertEqual(call["height"], 1080)
        self.assertEqual(self.history.binds, [("history-77", "task-1")])

    def test_multi_part_entry_stays_on_the_original_flow(self):
        parts = [
            {"page": 1, "title": "上", "url": "https://www.bilibili.com/video/BV1Parts/?p=1"},
            {"page": 2, "title": "下", "url": "https://www.bilibili.com/video/BV1Parts/?p=2"},
        ]
        entry = add_ready_entry(self.page, AUDIO_URL, parts=parts)
        entry["checked_pages"] = {1, 2}
        self.select(entry)
        self.assertTrue(self.combo.isHidden())
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.add()
        self.assertEqual(len(self.video.calls), 2, self.video.calls)
        for call in self.video.calls:
            self.assertNotEqual(call.get("operation"), "download_audio")
            self.assertIsNone(call["height"])

    def test_list_mode_hides_the_single_video_output_option(self):
        entry = add_ready_entry(self.page, AUDIO_URL, mode="collection")
        self.select(entry)
        self.assertTrue(self.combo.isHidden())


if __name__ == "__main__":
    unittest.main()
