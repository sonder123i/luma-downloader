import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from unittest.mock import patch
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from link_downloader import preview_worker as worker
from link_downloader.download_job import DownloadJob
from link_downloader.preview_service import PreviewService, PreviewStrip, decode_pixels, presentation


def sample(ext="png", width=800, height=450):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0xff0088ff)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, ext)
    return bytes(buffer.data()), ext


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_image_formats(self):
        for ext in ("jpg", "png", "webp"):
            with self.subTest(ext=ext):
                pic = decode_pixels(worker.thumbnail(*sample(ext)))
                self.assertEqual((pic.width(), pic.height()), (384, 216))

    def test_bili_archive_thumbnails_are_upgraded_before_transport(self):
        image = "i1.hdslb.com/bfs/archive/a.jpg"
        for prefix in ("http://", "//", "https://"):
            self.assertEqual(worker.pick_thumbnail({"thumbnail": prefix + image}), "https://" + image)
        self.assertEqual(worker.pick_thumbnail({"thumbnails": [{"url": "http://" + image}]}),
                         "https://" + image)
        for url in ("http://example.org/bfs/archive/a.jpg", "http://i1.hdslb.com.evil.org/bfs/archive/a.jpg",
                    "http://i1.hdslb.com:8080/bfs/archive/a.jpg", "http://i1.hdslb.com/other"):
            self.assertIsNone(worker.pick_thumbnail({"thumbnail": url}))

    def test_portrait(self):
        pic = decode_pixels(worker.thumbnail(*sample("png", 450, 800)))
        self.assertEqual((pic.width(), pic.height()), (216, 384))

    def test_bad_images(self):
        self.assertFalse(worker.thumbnail(b"broken", "jpg"))
        self.assertFalse(worker.thumbnail(*sample("png", 8193, 10)))
        for value in (dict(width=1,height=2,rgba="abcd"),dict(width=500,height=10,rgba="xx"),
                      dict(width=1,height=1,rgba="@@@")):
            self.assertTrue(decode_pixels(value).isNull())

    def test_private_fields(self):
        frames = []
        info = dict(thumbnail="https://example.com/p?secret=123", uploader="https://secret",
                    channel="频道", upload_date="20230229", http_headers={"Cookie":"private"})
        def send(kind, **data):
            frames.append((kind,data))
        with patch.object(worker, "fetch_image", side_effect=TimeoutError) as fetch:
            worker.deliver(info, {"title":"测试"}, {}, send)
            self.assertEqual([a for a,b in frames], ["metadata","result"])
            self.assertNotIn("secret", repr(frames))
            self.assertNotIn("private", repr(frames))
            self.assertEqual(frames[0][1]["author"], "频道")
            self.assertEqual(frames[0][1]["published"], "")
            worker.deliver(info, {}, {"cached":[frames[0][1]["cover_key"]]}, send)
            fetch.assert_called_once()

    def setUp(self):
        self.job = DownloadJob()
        self.service = PreviewService(self.job)
        self.strip = PreviewStrip(self.service)
        self.results = []
        self.job.completed.connect(self.results.append)
        mock = patch("PySide6.QtCore.QProcess.start")
        mock.start()
        self.addCleanup(mock.stop)

    def inspect(self, key):
        self.job.start("inspect","https://example.com/")
        child = self.service.current
        frame = dict(title="测试", cover_key=key, author="作者", duration_ms=61000)
        child.metadata_ready.emit(frame)
        self.strip.bind(presentation(frame, 1), key)
        return child

    def test_results_first_and_out_of_order(self):
        a = self.inspect("a")
        self.assertFalse(self.job.active)
        self.assertEqual(self.results[0]["kind"],"result")
        b = self.inspect("b")
        a.completed.emit(worker.thumbnail(*sample()))
        self.assertEqual(self.strip.image.text(),"封面加载中…")
        b.completed.emit(dict(kind="error"))
        self.assertEqual(self.strip.image.text(),"暂无封面")
        self.assertEqual(len(self.results),2)
        self.assertIn("1:01", self.strip.text.text())

    def test_clear_and_late_frame(self):
        child = self.inspect("c")
        self.service.clear()
        child.completed.emit(worker.thumbnail(*sample()))
        self.assertFalse(self.service.images)

    def test_cache(self):
        self.inspect("a").completed.emit(worker.thumbnail(*sample()))
        self.assertFalse(self.strip.image.pixmap().isNull())
        child = self.inspect("a")
        self.assertIn("a", child.request["cached"])
        child.completed.emit(dict(kind="result"))
        self.assertFalse(self.strip.image.pixmap().isNull())

    def test_cancel_before_metadata(self):
        self.job.start("inspect","https://example.com/")
        self.service.current.completed.emit(dict(kind="cancelled"))
        self.assertFalse(self.job.active)
        self.assertEqual(self.results,[dict(kind="cancelled")])

class ProcessPreviewTest(unittest.TestCase):
    def test_real_worker_pipe(self):
        from PySide6.QtCore import QEventLoop, QProcess, QTimer
        app = QApplication.instance() or QApplication([])
        job = DownloadJob()
        service = PreviewService(job)
        loop = QEventLoop()
        events = []
        job.completed.connect(lambda frame: events.append(frame))
        service.changed.connect(lambda key: loop.quit())
        start = QProcess.start
        script = """
from link_downloader import worker, preview_worker
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from unittest.mock import MagicMock
worker.check_engines=lambda: None
engine=MagicMock()
worker.SingleVideoDL=engine
engine.return_value.__enter__.return_value.extract_info.return_value={
    'title':'Sample','thumbnail':'https://example.com/cover?private',
    'formats':[{'height':720}], 'duration':61, 'uploader':'Demo'}
def fetch(url):
    image=QImage(640,360,QImage.Format.Format_RGB32)
    image.fill(0xff0088ff)
    buffer=QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer,'png')
    return bytes(buffer.data()),'png'
preview_worker.fetch_image=fetch
worker.main()
"""
        def launch(process):
            process.setArguments(["-c",script])
            return start(process)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        with patch.object(QProcess,"start",launch):
            job.start("inspect","https://example.com/sample")
            timeout.start(12000)
            loop.exec()
        self.assertEqual(len(events),1)
        self.assertEqual(events[0].get("author"),"Demo",events)
        self.assertNotIn("private",repr(events))
        self.assertEqual(service.images[events[0]["cover_key"]].width(),384)
        self.assertFalse(job.active)
