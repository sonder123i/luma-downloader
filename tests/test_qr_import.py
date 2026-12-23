"""Offline QR images, no real clipboard, account or network access."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qrcode
from PySide6.QtCore import QMimeData, QUrl, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from link_downloader.import_links import collect_dropped, read_qr_links
from link_downloader.link_input import parse_with_bt
from link_downloader.link_page import LinkPage

VIDEO = "https://b23.tv/AbCdEf"
SHARE = "https://pan.baidu.com/s/1Fixture?pwd=Ab12"


def qr(value):
    code = qrcode.QRCode(border=4)
    code.add_data(value)
    rows = code.get_matrix()
    n = len(rows) * 6
    image = QImage(n, n, QImage.Format_RGB32)
    image.fill(Qt.white)
    with QPainter(image) as painter:
        for y, row in enumerate(rows):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect(6*x, 6*y, 6, 6, Qt.black)
    return image


class ImportQR(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = MagicMock(active=False)
        self.page = LinkPage(MagicMock(writable=True), MagicMock(operation=""),
                             MagicMock(error=""), job=self.job, download_dir=temp.name)
        self.addCleanup(self.page.close)

    def test_paste_review_then_parse(self):
        mime = QMimeData()
        mime.setImageData(qr(VIDEO))
        self.assertTrue(self.page.text.canInsertFromMimeData(mime))
        self.page.text.insertFromMimeData(mime)
        self.assertEqual(self.page.text.toPlainText(), VIDEO)
        self.job.start_share.assert_not_called()
        self.page.identify()
        self.job.start_share.assert_called_once_with(VIDEO)

    def test_drop_local_file_does_not_append_file_url(self):
        path = self.root / "分享 图.jpg"
        self.assertTrue(qr(SHARE).save(str(path)))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        event = MagicMock()
        event.mimeData.return_value = mime
        self.page.text.dropEvent(event)
        self.assertEqual(self.page.text.toPlainText(), SHARE)
        self.assertEqual(parse_with_bt(self.page.text.toPlainText())[0].password, "Ab12")
        self.assertNotIn("Ab12", self.page.notice.text())

    def test_multiple_codes(self):
        image = QImage(800, 400, QImage.Format_ARGB32)
        image.fill(Qt.white)
        with QPainter(image) as painter:
            painter.drawImage(32, 30, qr(VIDEO))
            painter.drawImage(410, 80, qr(SHARE))
        text, error = read_qr_links(image)
        self.assertFalse(error)
        self.assertCountEqual(text.splitlines(), [VIDEO, SHARE])

    def test_paste_copied_files(self):
        for ext in ("bmp", "webp", "jpeg", "png"):
            path = self.root / ("qr." + ext)
            self.assertTrue(qr(VIDEO).save(str(path)))
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path))])
            self.page.text.clear()
            self.page.text.insertFromMimeData(mime)
            self.assertEqual(self.page.text.toPlainText(), VIDEO, ext)

    def test_unsupported_codes_do_not_change_input(self):
        self.page.text.setPlainText(VIDEO)
        for value in ("WIFI:S:example;;", "file:///C:/example", "https://", "abc"):
            self.page.accept_image(qr(value))
            self.assertEqual(self.page.text.toPlainText(), VIDEO)
            self.assertIn("二维码", self.page.notice.text())

    def test_mixed_files_and_cap(self):
        path = self.root / "code.png"
        self.assertTrue(qr(VIDEO).save(str(path)))
        bad = self.root / "bad.png"
        bad.write_bytes(b"not an image")
        text, _, errors = collect_dropped([bad] + [path]*4, SHARE)
        self.assertEqual(len(errors), 2)
        self.assertEqual(len(parse_with_bt(text)), 2)

    def test_plain_text_paste_and_busy(self):
        mime = QMimeData()
        mime.setText(SHARE)
        self.page.text.insertFromMimeData(mime)
        self.job.active = True
        self.page.accept_image(qr(VIDEO))
        self.assertEqual(self.page.text.toPlainText(), SHARE)
