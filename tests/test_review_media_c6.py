"""Offline acceptance for review item C6: invalid MP3 outputs are rejected.

The production worker's ``download_audio`` route is driven in-process with a
synthetic yt-dlp engine.  Real short MP3 samples are generated locally with the
locked FFmpeg; nothing leaves this machine.
"""

from __future__ import annotations

import io
import json
import os
import shutil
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
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import worker  # noqa: E402
from link_downloader.download_job import publish_video  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

SCRATCH = ROOT / ".tmp" / "review-media"
SCRATCH.mkdir(parents=True, exist_ok=True)
ENGINE_DIR = ROOT / ".tools" / "bin"
FFMPEG = ENGINE_DIR / "ffmpeg.exe"
FFPROBE = ENGINE_DIR / "ffprobe.exe"
AUDIO_URL = "https://www.bilibili.com/video/BV1Review6/?p=1"
_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])


def run_tool(argv, timeout=60):
    return subprocess.run(
        [str(part) for part in argv], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def generate_short_mp3(directory, *, seconds="0.4"):
    target = Path(directory) / f"short-{seconds}.mp3"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={seconds}",
        "-c:a", "libmp3lame", "-b:a", "64k", target,
    ])
    assert result.returncode == 0, result.stderr
    assert target.stat().st_size > 0
    return target


def generate_video_only(directory):
    target = Path(directory) / "video-only.mp4"
    result = run_tool([
        FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=0.4",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", target,
    ])
    assert result.returncode == 0, result.stderr
    return target


class FakeEngine:
    """Writes the configured post-processed output into the stage."""

    calls = []
    scenario = {}

    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        FakeEngine.calls.append({"url": url, "download": bool(download),
                                 "params": dict(self.params)})
        scenario = FakeEngine.scenario
        stage = Path(self.params["paths"]["home"])
        title = scenario.get("title", "短音频样片")
        video_id = scenario.get("id", "c6")
        source = stage / f"{title} [{video_id}].mp4"
        source.write_bytes(b"synthetic source container")
        for hook in self.params.get("progress_hooks") or []:
            hook({"status": "finished", "filename": str(source)})
        completed = stage / f"{title} [{video_id}].mp3"
        kind = scenario.get("kind", "copy")
        if kind == "empty":
            completed.write_bytes(b"")
        elif kind == "junk":
            completed.write_bytes(scenario.get("bytes", b"ID3 synthetic mp3"))
        elif kind == "copy":
            completed.write_bytes(Path(scenario["source"]).read_bytes())
        elif kind == "video":
            completed.write_bytes(Path(scenario["source"]).read_bytes())
        else:
            raise AssertionError(kind)
        if not scenario.get("keep_source"):
            source.unlink(missing_ok=True)
        for hook in self.params.get("post_hooks") or []:
            hook(str(completed))
        return {"id": video_id, "title": title}


class _Stdin:
    def __init__(self, payload):
        self.buffer = io.BytesIO(payload)


class QueueWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append({"operation": operation, "url": url,
                            "directory": directory, "height": height})


@unittest.skipUnless(FFMPEG.is_file() and FFPROBE.is_file(),
                     "locked FFmpeg/FFprobe are unavailable")
class AudioOutputValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample_dir = Path(tempfile.mkdtemp(prefix="c6-samples-", dir=SCRATCH))
        cls.short_mp3 = generate_short_mp3(cls.sample_dir)
        cls.very_short_mp3 = generate_short_mp3(cls.sample_dir, seconds="0.15")
        cls.video_only = generate_video_only(cls.sample_dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.sample_dir, ignore_errors=True)

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="c6-", dir=SCRATCH))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.stage = self.temp / "stage"
        self.stage.mkdir()
        FakeEngine.calls = []
        FakeEngine.scenario = {}

    def run_worker(self, *, output=False, url=AUDIO_URL):
        request = {
            "operation": "download_audio", "url": url,
            "stage": str(self.stage), "height": None,
        }
        if output:
            # DownloadJob.start sets this when a custom output spec is chosen.
            request["verify_output"] = True
        stdout = io.StringIO()
        with mock.patch.object(worker, "SingleVideoDL", FakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session"), \
                mock.patch.object(worker.youtube_login, "attach_session"), \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps(request, ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        frames = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        return frames

    def assert_rejected(self, frames, stage):
        kinds = [frame["kind"] for frame in frames]
        self.assertNotIn("result", kinds, frames)
        self.assertEqual(kinds[-1], "error", frames)
        self.assertTrue(any("\u4e00" <= char <= "\u9fff" for char in frames[-1]["text"]))
        self.assertNotIn("BV1Review6", frames[-1]["text"])

    def test_default_path_rejects_zero_byte_mp3(self):
        FakeEngine.scenario = {"kind": "empty"}
        frames = self.run_worker()
        self.assert_rejected(frames, self.stage)
        self.assertEqual((self.stage / "短音频样片 [c6].mp3").stat().st_size, 0)

    def test_custom_output_rejects_zero_byte_mp3(self):
        FakeEngine.scenario = {"kind": "empty"}
        frames = self.run_worker(output=True)
        self.assert_rejected(frames, self.stage)

    def test_default_path_rejects_mp3_without_valid_audio_track_or_duration(self):
        for scenario in ({"kind": "junk", "bytes": b"ID3 synthetic mp3"},
                         {"kind": "junk", "bytes": b"ID3\x04\x00\x00\x00\x00\x00\x00"},
                         {"kind": "video", "source": self.video_only}):
            with self.subTest(scenario=scenario):
                self.stage = self.temp / f"stage-{len(scenario['bytes']) if 'bytes' in scenario else 'video'}"
                self.stage.mkdir()
                FakeEngine.scenario = scenario
                frames = self.run_worker()
                self.assert_rejected(frames, self.stage)

    def test_custom_output_rejects_mp3_without_valid_audio_track_or_duration(self):
        for scenario in ({"kind": "junk", "bytes": b"ID3 synthetic mp3"},
                         {"kind": "video", "source": self.video_only}):
            with self.subTest(scenario=scenario):
                self.stage = self.temp / f"stage-out-{len(scenario.get('bytes', b'v'))}"
                self.stage.mkdir()
                FakeEngine.scenario = scenario
                frames = self.run_worker(output=True)
                self.assert_rejected(frames, self.stage)

    def test_default_path_accepts_normal_short_audio(self):
        for source in (self.short_mp3, self.very_short_mp3):
            with self.subTest(source=source.name):
                self.stage = self.temp / f"stage-{source.stem}"
                self.stage.mkdir()
                FakeEngine.scenario = {"kind": "copy", "source": source}
                frames = self.run_worker()
                self.assertEqual(frames[-1]["kind"], "result", frames)
                self.assertEqual(frames[-1]["filename"], "短音频样片 [c6].mp3")
                saved = self.stage / frames[-1]["filename"]
                self.assertTrue(saved.is_file())
                self.assertEqual(saved.read_bytes(), source.read_bytes())

    def test_custom_output_accepts_normal_short_audio(self):
        FakeEngine.scenario = {"kind": "copy", "source": self.short_mp3}
        frames = self.run_worker(output=True)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertTrue((self.stage / frames[-1]["filename"]).is_file())

    def _flow(self, *, output, scenario):
        save_dir = self.temp / f"flow-{'custom' if output else 'default'}-{scenario['kind']}"
        save_dir.mkdir(parents=True, exist_ok=True)
        self.stage = save_dir / ".link-download-stage"
        self.stage.mkdir()
        FakeEngine.scenario = scenario
        frames = self.run_worker(output=output)
        outcome = frames[-1]
        queue = VideoQueue(save_dir, worker=QueueWorker())
        history = HistoryBridge(save_dir / "history.sqlite3")
        try:
            task = queue.enqueue(
                url=AUDIO_URL, name="短音频样片", directory=str(save_dir),
                height=None, operation="download_audio",
            )
            self.assertIsNotNone(task)
            queue.start_next()
            if outcome["kind"] == "result":
                try:
                    published = publish_video(self.stage, outcome["filename"])
                    result = dict(outcome, path=str(published))
                except OSError as error:
                    result = {"kind": "error", "text": str(error)}
                queue.finished(result)
            else:
                queue.finished(outcome)
            saved = queue.tasks[task["id"]]
            history_id = history.record_parsed("video", AUDIO_URL, "短音频样片")
            history.bind(history_id, task["id"])
            observed = history.observe(saved, "video")
            entries = history.search("", source="video")
            return frames, saved, observed, entries, save_dir
        finally:
            history.close()
            try:
                queue.shutdown()
            finally:
                queue.lock.unlock()
                queue.deleteLater()
                if _APP is not None:
                    _APP.processEvents()

    def test_bad_mp3_is_not_completed_published_or_recorded(self):
        for output in (False, True):
            with self.subTest(output=output):
                frames, saved, observed, entries, save_dir = self._flow(
                    output=output, scenario={"kind": "empty"})
                self.assertNotIn("result", [frame["kind"] for frame in frames], frames)
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertEqual(saved["status"], "failed", saved)
                self.assertNotIn("filePath", saved)
                self.assertIsNone(observed)
                self.assertEqual(list(entries[0].files), [])
                self.assertEqual(list(save_dir.glob("*.mp3")), [])

    def test_normal_short_audio_is_completed_published_and_recorded(self):
        for output in (False, True):
            with self.subTest(output=output):
                frames, saved, observed, entries, save_dir = self._flow(
                    output=output, scenario={"kind": "copy", "source": self.short_mp3})
                self.assertEqual(frames[-1]["kind"], "result", frames)
                self.assertEqual(saved["status"], "completed", saved)
                self.assertEqual(observed, "recorded")
                self.assertEqual(len(entries[0].files), 1)
                self.assertEqual((save_dir / "短音频样片 [c6].mp3").read_bytes(),
                                 self.short_mp3.read_bytes())


if __name__ == "__main__":
    unittest.main()
