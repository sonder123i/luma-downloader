"""Stage 6 real media, isolated under the workspace. No remote sources."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader import toolbox as tb
from link_downloader.next_ui.app import create_production_engine

TEMP = Path(__file__).resolve().parents[1] / ".tmp" / "stage6-toolbox-20261220"
FF = tb.ENGINE / "ffmpeg.exe"
PROBE = tb.ENGINE / "ffprobe.exe"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe(path):
    data = json.loads(subprocess.check_output([str(PROBE), "-v", "error", "-show_streams",
        "-show_format", "-of", "json", str(path)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
    return data["streams"], float(data["format"]["duration"])


def make(*args):
    subprocess.run([str(FF), "-v", "error", "-nostdin", "-n", *map(str, args)], check=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class LocalFiles(unittest.TestCase):
    def setUp(self):
        TEMP.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=TEMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "本地 样片.mp4"

    def test_path_and_missing_probe(self):
        self.src.write_bytes(b"test")
        for invalid in ("file.mp4", "https://example.org/movie.mp4", self.root / "gone.mp4"):
            with self.assertRaises(tb.OutputError):
                tb.Job().process(invalid, "audio")
        with self.assertRaisesRegex(tb.OutputError, "ffprobe"):
            tb.Job(self.root).process(self.src, "remux")
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_invalid_parameters(self):
        self.src.write_bytes(b"test")
        for mode, container in [("other", "mp4"), ("clip", "../invalid")]:
            with self.assertRaisesRegex(tb.OutputError, "操作"):
                tb.Job().process(self.src, mode, container=container)

    def test_replaced_same_size_and_time(self):
        self.src.write_bytes(b"old")
        selected = tb.Selection.select(self.src)
        self.src.rename(self.root / "moved.mp4")
        self.src.write_bytes(b"new")
        os.utime(self.src, ns=(selected.stamp[1], selected.stamp[1]))
        with self.assertRaisesRegex(tb.OutputError, "替换"):
            tb.Job().process(selected, "remux")


class Media(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not FF.is_file() or not PROBE.is_file():
            raise unittest.SkipTest("需要项目 FFmpeg 和 FFprobe")
        codecs = subprocess.check_output([str(FF), "-hide_banner", "-encoders"])
        if b"libx264 " not in codecs or b" aac " not in codecs:
            raise unittest.SkipTest("需要 libx264、AAC 编码器")
        TEMP.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=TEMP)
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        cls.sample = cls.folder / "sample.mp4"
        plain = cls.folder / "plain.mp4"
        make("-f", "lavfi", "-i", "color=red:size=96x160:rate=20:d=3",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=880:duration=3:sample_rate=48000",
             "-map", "0", "-map", "1", "-map", "2", "-c:v", "libx264", "-g", "10", "-bf", "0",
             "-x264-params", "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
             "-c:a", "aac", "-metadata:s:a:0", "language=zho", "-metadata:s:a:1", "language=eng", plain)
        make("-display_rotation", "90", "-i", plain, "-map", "0", "-c", "copy", cls.sample)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.folder)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "本地 样片.mp4"
        shutil.copyfile(self.sample, self.src)
        self.before = sha(self.src)
        self.check_video(self.sample)

    def tearDown(self):
        self.assertEqual(sha(self.src), self.before)
        self.assertFalse(list(self.root.rglob("*.part")))
        self.assertFalse(list(self.root.glob(".luma-*")))

    def check_video(self, path, duration=3, languages=()):
        self.assertNotEqual(path, self.src)
        streams, seconds = probe(path)
        self.assertAlmostEqual(seconds, duration, delta=.1)
        video, first, second, *subs = streams
        self.assertEqual((video["codec_name"], video["width"], video["height"]), ("h264", 96, 160))
        self.assertEqual(video["side_data_list"][0]["rotation"], 90)
        self.assertEqual((video["color_primaries"], video["color_transfer"], video["color_space"]),
                         ("bt2020", "smpte2084", "bt2020nc"))
        self.assertEqual([(s["codec_name"], s["sample_rate"], s["tags"]["language"]) for s in (first, second)],
                         [("aac", "44100", "zho"), ("aac", "48000", "eng")])
        self.assertEqual([(s["codec_type"], s["tags"]["language"]) for s in subs],
                         [("subtitle", lang) for lang in languages])

    def test_clip_and_bounds(self):
        for a, b in [("", "1"), ("2", "1"), ("0", "3.001"), ("x", "3")]:
            with self.assertRaises(tb.OutputError):
                tb.Job().process(self.src, "clip", start=a, end=b)
        self.assertEqual(list(self.root.iterdir()), [self.src])
        self.check_video(tb.Job().process(self.src, "clip", start="0.5", end="00:00:01.500", container="mp4"), 1)

    def test_remux_roundtrip(self):
        mkv = tb.Job().process(self.src, "remux")
        self.check_video(mkv)
        digest = sha(mkv)
        self.check_video(tb.Job().process(mkv, "remux", container="mp4"))
        self.assertEqual(sha(mkv), digest)

    def test_audio_and_silent(self):
        silent = self.root / "silent.mp4"
        make("-i", self.src, "-an", "-c", "copy", silent)
        digest = sha(silent)
        with self.assertRaisesRegex(tb.OutputError, "没有音轨"):
            tb.Job().process(silent, "audio")
        self.assertEqual(sha(silent), digest)
        for number in (0, 3, True):
            with self.assertRaisesRegex(tb.OutputError, "音轨编号"):
                tb.Job().process(self.src, "audio", track=number)
        self.assertEqual(set(self.root.iterdir()), {silent, self.src})
        streams, duration = probe(tb.Job().process(self.src, "audio", track=2))
        self.assertAlmostEqual(duration, 3, delta=.1)
        self.assertEqual([(s["codec_name"], s["sample_rate"], s["tags"]["language"]) for s in streams],
                         [("aac", "48000", "eng")])

    def test_subtitles_and_unsupported_container(self):
        zh, en = self.root / "字幕.srt", self.root / "subtitle.vtt"
        zh.write_text("1\n00:00:00,200 --> 00:00:01,100\n微光\n", encoding="utf8")
        en.write_text("WEBVTT\n\n00:00:00.200 --> 00:00:01.100\nLight\n", encoding="utf8")
        before = sha(zh), sha(en)
        out = tb.Job().process(self.src, "subtitle", subtitles=[("zho", zh), ("eng", en)])
        self.check_video(out, languages=["zho", "eng"])
        self.assertEqual((sha(zh), sha(en)), before)
        with self.assertRaisesRegex(tb.OutputError, "subrip"):
            tb.Job().process(out, "remux", container="mp4")

    def test_invalid_subtitle(self):
        sub = self.root / "bad.srt"
        sub.write_bytes(b"broken")
        with self.assertRaisesRegex(tb.OutputError, "UTF-8"):
            tb.Job().process(self.src, "subtitle", subtitles=[("eng", sub)])
        self.assertEqual(set(self.root.iterdir()), {self.src, sub})

    def test_missing_ffmpeg_and_no_space(self):
        popen = subprocess.Popen
        def missing(args, **kwargs):
            if args[0] == str(FF):
                raise FileNotFoundError
            return popen(args, **kwargs)
        with patch("subprocess.Popen", missing), self.assertRaisesRegex(tb.OutputError, "ffmpeg"):
            tb.Job().process(self.src, "remux")
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=0)), self.assertRaisesRegex(tb.OutputError, "空间不足"):
            tb.Job().process(self.src, "remux")
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_collision_before_and_during_publish(self):
        target = self.root / "本地 样片（换封装）.mkv"
        def race(percent, message):
            if percent == 90:
                target.write_bytes(b"other")
        for job in (tb.Job(progress=race), tb.Job()):
            with self.assertRaisesRegex(tb.OutputError, "同名"):
                job.process(self.src, "remux")
            self.assertEqual(target.read_bytes(), b"other")

    def test_cancel_running_ffmpeg(self):
        job, children = tb.Job(), []
        popen = subprocess.Popen
        def slow(args, **kwargs):
            if args[0] != str(FF):
                return popen(args, **kwargs)
            args.insert(args.index("-i"), "-re")
            child = popen(args, **kwargs)
            children.append(child)
            for _ in range(100):
                if Path(args[-1]).exists():
                    break
                time.sleep(.01)
            job.cancel()
            if not Path(args[-1]).exists() or child.poll() is not None:
                child.kill()
                child.communicate()
                self.fail("FFmpeg did not start a live partial output")
            return child
        with patch("subprocess.Popen", slow), self.assertRaises(tb.Cancelled):
            job.process(self.src, "remux")
        self.assertIsNotNone(children[0].poll())
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_digest_failure_blocks_publish(self):
        job = tb.Job()
        with patch.object(job, "_digest", side_effect=[b"a", b"b"]), self.assertRaisesRegex(tb.OutputError, "摘要"):
            job.process(self.src, "remux")
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_library_qml(self):
        app = QApplication.instance() or QApplication([])
        engine, ctrl, win, provider, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=940, height=620, hide_offscreen_window=True)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def click(name):
            QTest.qWait(40)
            item = next(i for i in walk(win.contentItem()) if i.objectName() == name and i.isVisible())
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2))
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
            QTest.qWait(40)

        try:
            bridge = ctrl._history_bridge
            url = "https://www.bilibili.com/video/BV1EHmZzcEP6"
            bridge.bind(bridge.record_parsed("video", url), "one")
            bridge.observe(dict(id="one", provider="video", status="completed", url=url,
                                filePath=str(self.src), verified=True))
            ctrl.navigate("history")
            QTest.qWait(250)
            click("fileTools")
            self.assertEqual(ctrl.toolbox.state["source"], str(self.src))
            for name in ("tool_audio", "tool_subtitle", "tool_remux", "toolRun"):
                click(name)
            for _ in range(300):
                if not ctrl.toolbox.state["busy"]:
                    break
                QTest.qWait(20)
            self.assertEqual(ctrl.toolbox.state["percent"], 100, ctrl.toolbox.state)
            self.check_video(Path(ctrl.toolbox.state["result"]))
            self.assertEqual(ctrl.historyArchiveModel.totalCount, 1)
            self.assertEqual(warnings, [])
        finally:
            ctrl.shutdown()
            win.close()
            engine.deleteLater()
            QTest.qWait(40)
