import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from link_downloader.output_plan import publish
from link_downloader.output_verify import verify
from link_downloader.video_queue import VideoQueue

APP = QApplication.instance() or QApplication([])
BIN = Path(os.environ.get("LUMA_TEST_MEDIA_BIN", Path(__file__).resolve().parents[1] / ".tools/bin"))


class Worker(QObject):
    completed = Signal(dict)
    progress = Signal(str, object)

    def start(self, operation, url, **kwargs):
        self.args = kwargs


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = dict(stem="样片", conflict="skip", required_bytes=None)
        self.request = dict(name="样片", directory=tmp.name, url="https://example.invalid/video",
                            height=None, output=self.spec)
        self.worker = Worker()
        self.queue = VideoQueue(self.root, worker=self.worker)
        self.queue.schedule = lambda: None
        self.addCleanup(self.queue.shutdown)

    def test_restart_skip_and_retry(self):
        tasks = self.queue.enqueue_outputs([self.request, dict(self.request, operation="download_audio")])
        self.assertEqual(len(tasks), 2)
        self.queue.shutdown()
        q = VideoQueue(self.root, worker=self.worker)
        self.addCleanup(q.shutdown)
        q.schedule = lambda: None
        for t in tasks:
            self.assertEqual(q.tasks[t["id"]]["status"], "paused")
            q.retry(t["id"])
        (self.root / "样片.mp3").write_bytes(b"old")
        q.start_next()
        self.assertEqual(self.worker.args["output"], self.spec)
        self.worker.completed.emit(dict(kind="error", text="failed"))
        q.start_next()
        self.assertEqual(q.tasks[tasks[1]["id"]]["status"], "skipped")
        self.assertNotIn("filePath", q.tasks[tasks[1]["id"]])
        q.retry(tasks[0]["id"])
        q.start_next()
        self.worker.completed.emit(dict(kind="cancelled"))

    def test_rollback(self):
        with patch.object(self.queue, "save", side_effect=OSError):
            self.assertFalse(self.queue.enqueue_outputs([self.request]*2))
        self.assertFalse(self.queue.tasks)

    def test_failed_cover_retry_does_not_republish_video(self):
        main, cover = self.queue.enqueue_outputs([self.request, dict(self.request, operation="download_cover")])
        self.queue.start_next()
        self.assertEqual(self.queue.current, main["id"])
        product = self.root / "样片.mp4"
        product.write_bytes(b"verified-main-fixture")
        self.worker.completed.emit(dict(kind="result", path=str(product)))
        self.queue.start_next()
        self.assertEqual(self.queue.current, cover["id"])
        self.worker.completed.emit(dict(kind="error", text="fixture cover unavailable"))
        self.assertEqual(self.queue.tasks[cover["id"]]["status"], "failed")
        self.queue.retry(cover["id"])
        self.queue.start_next()
        self.assertEqual(self.queue.current, cover["id"])
        image = self.root / "样片.png"
        image.write_bytes(b"fixture-cover")
        self.worker.completed.emit(dict(kind="result", path=str(image)))
        self.assertEqual(self.queue.tasks[main["id"]]["filePath"], str(product))
        self.assertEqual(self.queue.tasks[cover["id"]]["filePath"], str(image))
        self.assertEqual(product.read_bytes(), b"verified-main-fixture")
        self.assertEqual(list(self.root.glob("*.mp4")), [product])

    def test_publish_conflict(self):
        stage = self.root / "stage"
        stage.mkdir()
        (stage / "a.mp4").write_bytes(b"new")
        (self.root / "样片.mp4").write_bytes(b"old")
        self.assertIsNone(publish(stage, "a.mp4", self.spec, "download"))
        new = publish(stage, "a.mp4", dict(self.spec, conflict="rename"), "download")
        self.assertEqual(new.name, "样片 (1).mp4")
        self.assertEqual((self.root / "样片.mp4").read_bytes(), b"old")
        with self.assertRaises(ValueError):
            publish(stage, "../样片.mp4", self.spec, "download")

    def test_real_streams(self):
        path = self.root / "test.mp4"
        subprocess.run([str(BIN/"ffmpeg.exe"), "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=s=128x96:d=1", "-f", "lavfi", "-i", "sine=d=1", "-c:v", "mpeg4",
                        "-c:a", "aac", str(path)], check=True, timeout=20)
        verify(path, BIN, height=96, metadata=dict(acodec="aac", duration=1))
        with self.assertRaises(ValueError):
            verify(path, BIN, height=1080)
        with self.assertRaises(ValueError):
            verify(path, BIN, metadata=dict(duration=100))
        audio = self.root / "test.mp3"
        subprocess.run([str(BIN/"ffmpeg.exe"), "-loglevel", "error", "-i", str(path),
                        "-vn", str(audio)], check=True, timeout=20)
        verify(audio, BIN, audio=True)

    def test_local_worker_end_to_end(self):
        from functools import partial
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        from PySide6.QtCore import QEventLoop, QTimer
        path = self.root / "fixture.mp4"
        subprocess.run([str(BIN/"ffmpeg.exe"), "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=s=128x96:d=1", "-f", "lavfi", "-i", "sine=d=1", "-c:v", "mpeg4",
                        "-c:a", "aac", str(path)], check=True, timeout=20)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(self.root)))
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        out = self.root / "local"
        out.mkdir()
        q = VideoQueue(out)
        self.addCleanup(q.shutdown)
        # Only the test worker routes the fixture hostname to its loopback server.
        script = (
            "from link_downloader import web_media, worker; import socket; "
            "web_media.resolve_public_host=lambda host, port: "
            "[(socket.AF_INET, ('127.0.0.1', %d))] if host == 'fixture.public.test' else []; "
            "from pathlib import Path; worker.ENGINE_DIR=Path(%r); worker.main()"
        ) % (server.server_port, str(BIN))
        q.worker.process.setArguments(["-c", script])
        loop = QEventLoop()
        timer = QTimer(loop, singleShot=True)
        timer.timeout.connect(loop.quit)
        q.changed.connect(lambda task: loop.quit() if task["status"] in ("completed", "failed") else None)
        req = dict(self.request, directory=str(out), url=f"http://fixture.public.test:{server.server_port}/fixture.mp4")
        task, = q.enqueue_outputs([req])
        timer.start(25000)
        loop.exec()
        saved = q.tasks[task["id"]]
        self.assertEqual(saved["status"], "completed", saved.get("error"))
        self.assertEqual(Path(saved["filePath"]), out/"样片.mp4")
        self.assertEqual(path.read_bytes(), Path(saved["filePath"]).read_bytes())

    def test_four_output_confirmation(self):
        from tests.test_clip_download import _FakePan, _SignalHistory, _SignalJob, add_ready_entry
        from link_downloader.link_page import LinkPage
        from link_downloader.output_confirmation import Confirmation
        from link_downloader.ui.output_options import OutputChoice
        page = LinkPage(self.queue, _FakePan(), _SignalHistory(), job=_SignalJob())
        self.addCleanup(page.deleteLater)
        page.directory.setText(str(self.root))
        entry = add_ready_entry(page, "https://www.bilibili.com/video/BV1xx411c7mD")
        entry.update(cover_key="test", subtitle_tracks=[dict(language="zh", kind="manual")])
        page.items.setCurrentItem(entry["row"])
        dialog = Confirmation(page, entry)
        self.addCleanup(dialog.deleteLater)
        choice = OutputChoice("video", ("cover", "subtitle", "danmaku"), "{title}", "rename")
        dialog.options.set_options(dialog.resources, choice, 1)
        dialog.update_preview()
        self.assertTrue(dialog.confirm.isEnabled())
        self.assertEqual(len(dialog.requests), 4)
        if os.getenv("C10_RENDER"):
            from PySide6.QtGui import QFontDatabase, QFont
            from link_downloader.ui.theme import apply_theme
            QFontDatabase.addApplicationFont("C:/Windows/Fonts/msyh.ttc")
            APP.setFont(QFont("Microsoft YaHei", 10))
            apply_theme(APP, "light")
            dialog.resize(900, 560)
            dialog.show()
            APP.processEvents()
            self.assertTrue(dialog.grab().save(str(self.root / "c10-confirm.png")))
        dialog.submit()
        self.assertEqual(len(self.queue.tasks), 4)
        self.assertEqual(list(self.queue.tasks.values())[2]["subtitle_track"]["language"], "zh")

    def test_sidecars_with_video_reopen_history(self):
        from unittest.mock import Mock
        from link_downloader import cover_download, subtitle_download, danmaku_download as dm
        from link_downloader.history_bridge import HistoryBridge
        from PySide6.QtGui import QImage
        from PySide6.QtCore import QBuffer, QIODevice
        stage = self.root / "stage"
        stage.mkdir()
        db = self.root / "history.db"
        history = HistoryBridge(db)
        self.addCleanup(history.close)
        self.queue.changed.connect(history.observe)
        hid = history.record_parsed("video", self.request["url"], "样片")
        track = dict(language="zh", kind="manual")
        tasks = self.queue.enqueue_outputs([
            self.request, dict(self.request, operation="download_cover"),
            dict(self.request, operation="download_subtitle", subtitle_track=track),
            dict(self.request, operation="download_danmaku")])
        for task in tasks:
            self.assertTrue(history.bind(hid, task["id"]))
        image = QImage(64, 32, QImage.Format.Format_RGB32)
        image.fill(0xff0088)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(image.save(buf, "PNG"))
        png = bytes(buf.data())
        srt = "1\n00:00:00,100 --> 00:00:00,900\n测试字幕\n"
        xml = b'<i><chatid>77</chatid><d p="0.3,1,25,16777215,1,0,abc,1">ok</d></i>'
        subprocess.run([str(BIN/"ffmpeg.exe"), "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=s=128x96:d=1", "-c:v", "mpeg4", str(stage/"test.mp4")],
                       check=True, timeout=20)
        verify(stage/"test.mp4", BIN, height=96)
        names = ["test.mp4"]
        with patch.object(cover_download, "fetch_image", return_value=(png, "png")):
            names.append(cover_download.download_cover("https://example.invalid/a.png", stage, title="样片"))
        names.append(subtitle_download.download_subtitle(
            {"subtitles": {"zh": [dict(ext="srt", data=srt)]}}, track, stage))
        target = Mock(host=dm.HOST, scheme="https", port=443, path="/77.xml")
        response = Mock(status=200, headers={"content-type": "text/xml"}, content_length=len(xml))
        with patch.object(dm.web_media, "open_public", return_value=(target, response)), patch.object(
                dm.web_media, "read_body", return_value=xml):
            names.append(dm.download_danmaku(77, 1, stage))
        for task, name in zip(tasks, names, strict=True):
            self.queue.start_next()
            self.assertEqual(self.queue.current, task["id"])
            path = publish(stage, name, task["output"], task.get("operation", "download"))
            self.worker.completed.emit(dict(kind="result", path=str(path)))
        history.close()
        reopened = HistoryBridge(db)
        self.addCleanup(reopened.close)
        files = {Path(f.path).suffix:Path(f.path) for f in reopened.search()[0].files}
        self.assertEqual(set(files), {".xml", ".mp4", ".png", ".srt"})
        self.assertEqual(files[".xml"].read_bytes(), xml)
        self.assertEqual(files[".png"].read_bytes(), png)
        self.assertIn("测试字幕", files[".srt"].read_text("utf8"))
