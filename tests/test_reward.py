import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from link_downloader import reward_dialog as r
from link_downloader.about_dialog import AboutDialog


class Reward(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        switch=patch.object(r,"FOLDER",self.root)
        switch.start()
        self.addCleanup(switch.stop)

    def picture(self,ext="png",width=400,height=640):
        img=QImage(width,height,QImage.Format.Format_RGB32)
        img.fill(0xffffff)
        path=self.root/("reward-code."+ext)
        self.assertTrue(img.save(str(path)))
        return path

    def test_empty(self):
        about=AboutDialog()
        self.addCleanup(about.deleteLater)
        self.assertFalse(hasattr(about,"reward_button"))
        self.assertIn("FFmpeg",about.body.toPlainText())

    def test_click(self):
        self.picture()
        with patch.object(r.RewardDialog,"exec",return_value=0,create=True) as popup:
            about=AboutDialog()
            self.addCleanup(about.deleteLater)
            popup.assert_not_called()
            about.reward_button.click()
            popup.assert_called_once()

    def test_formats(self):
        for ext in ("png","webp","jpg","jpeg"):
            path=self.picture(ext)
            self.assertEqual(r.load_code().height(),640)
            path.unlink()

    def test_dupe(self):
        self.picture()
        self.picture("jpg")
        self.assertIsNone(r.load_code())

    def test_bad_files(self):
        path=self.picture(width=90)
        self.assertIsNone(r.load_code())
        path.write_bytes(b"not an image")
        self.assertIsNone(r.load_code())
        path.write_bytes(b"x"*(r.MAX_BYTES+1))
        self.assertIsNone(r.load_code())

    def test_scaling(self):
        self.picture()
        d=r.RewardDialog(r.load_code())
        self.addCleanup(d.deleteLater)
        d.show()
        self.app.processEvents()
        for w,h in [(400,480),(620,680)]:
            d.resize(w,h)
            self.app.processEvents()
            p=d.picture.pixmap()
            self.assertAlmostEqual(p.width()/p.height(),400/640,delta=.01)
            self.assertLessEqual(p.height()/p.devicePixelRatioF(),d.picture.height())
        d.zoom.click()
        self.app.processEvents()
        self.assertTrue(d.isMaximized())
        d.zoom.click()
        self.app.processEvents()
        self.assertFalse(d.isMaximized())
        d.close()
