"""Offline Qt acceptance with an isolated fake engine."""
import gc
import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from link_downloader.result_dialog import ResultDialog, save_png
from link_downloader.media_binding import BoundCard
from link_downloader.media_presentation import MediaPresentation
from link_downloader.link_page import LinkPage
from link_downloader.history_page import HistoryPage


class ResultUI(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        # Release cycles between mocked callbacks and Qt widgets on the GUI
        # thread before subsequent tests start background HTTP servers.
        gc.collect()

    def setUp(self):
        self.history = MagicMock()
        self.history.error = ""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.image = QImage(256, 144, QImage.Format.Format_RGB32)
        self.image.fill(0xff998866)

    def test_card_and_png(self):
        card = BoundCard("detail")
        self.addCleanup(card.close)
        item = MediaPresentation(title="测试", row_id="1", revision=1, state="ready")
        card.display(item, self.image)
        card.trigger_action("preview")
        dialog = card.findChild(ResultDialog)
        self.assertIn("测试", dialog.details)
        path = str(Path(self.temp.name) / "preview.png")
        self.assertTrue(save_png(self.image, path))
        self.assertEqual(QImage(path).size(), self.image.size())
        card.display(None)
        self.assertFalse(dialog.isVisible())

    def test_no_artwork_details(self):
        item = MediaPresentation(title="标题", row_id="x", revision=2, state="ready",
                                 description="说明", tags="旅行", bitrate="1500 kb/s")
        dialog = ResultDialog(None, item, None)
        self.addCleanup(dialog.close)
        self.assertIn("说明", dialog.details)
        self.assertIn("1500 kb/s", dialog.details)
        with patch("link_downloader.result_dialog.QApplication") as app:
            dialog.copy_details()
            app.clipboard.return_value.setText.assert_called_once_with(dialog.details)

    def test_history_toggle(self):
        h = HistoryPage(self.history)
        self.addCleanup(h.close)
        for size in (160, 64):
            h.large_covers.click()
            self.assertEqual(h.items.iconSize().width(), size)

    def test_code_retry_and_batch(self):
        pan, job = MagicMock(), MagicMock()
        pan.engine.online, pan.engine.closing, job.active = True, False, False
        page = LinkPage(MagicMock(), pan, self.history, job=job, download_dir=self.temp.name)
        self.addCleanup(page.close)
        calls = []

        def request(op, data, cb=None):
            if op == "detect":
                calls.append(data["text"])
                cb(dict(shares=[dict(provider="quark", url=data["text"])]), None)
            elif op == "openShare":
                if data["pwd"] == "a1b2":
                    cb(dict(sessionId="x", title="ok", entries=[]), None)
                else:
                    cb(dict(needPassword=True, wrongPassword=bool(data["pwd"])), None)

        pan.engine.request.side_effect = request
        page.text.setPlainText("https://pan.quark.cn/s/abcdef123456")
        page.identify()
        page.items.setCurrentItem(page.items.topLevelItem(0))
        self.assertFalse(page.recovery_button.isHidden())
        with patch("link_downloader.link_page.QInputDialog.getText", return_value=("a1b2", True)):
            page.recovery_button.click()
        self.assertEqual(page.entries[0]["status"], "ready")
        self.assertNotIn("a1b2", str(calls) + page.text.toPlainText())
        page.text.setPlainText("\n".join("https://pan.quark.cn/s/abcdef12345" + str(i)
                                        + (" 提取码：a1b2" if i not in (0, 5, 9) else "")
                                        for i in range(10)))
        page.identify()
        self.assertEqual(page.failed_indexes(), [0, 5, 9])
        calls.clear()
        page.retry_failed_button.click()
        self.assertEqual(len(calls), 3)
