"""PikPak routing and anonymous submissions using an isolated fake engine."""
import os
import tempfile
from unittest import TestCase
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from link_downloader.link_page import LinkPage
from link_downloader.pan_page import PanPage
from link_downloader.pan_engine import error_text
from link_downloader.download_queue import PROVIDERS

URL = "https://mypikpak.com/s/AbCd_123-x"


class PikPak(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine = MagicMock(online=True, closing=False)
        self.pan = PanPage(temp.name, engine=self.engine)
        self.addCleanup(self.pan.close)
        self.calls = []
        self.link = dict(provider="pikpak", id="AbCd_123-x", url=URL, pwd="")
        self.accounts = [dict(provider="pikpak", loggedIn=False)]
        self.engine.request.side_effect = self.request

    def request(self, method, params=None, callback=None):
        self.calls.append(method)
        if method == "detect":
            callback(dict(shares=[self.link]), "")
        elif method == "openShare":
            self.assertEqual(params["pwd"], "")
            callback(dict(sessionId="abc", entries=[dict(id="f", name="pic.jpg", size=120, isDir=False)]), "")
        elif method == "accounts":
            self.checked = callback
            if self.accounts is not None:
                callback(self.accounts, "")
        elif method == "addShareTasks":
            self.assertEqual(params["sessionId"], "abc")
            self.assertEqual([e["id"] for e in params["entries"]], ["f"])
            callback(dict(added=[dict(id="task",provider="pikpak")]), "")

    def test_unified_entry_to_queue(self):
        page = LinkPage(MagicMock(writable=True), self.pan, MagicMock(error=""),
                        job=MagicMock(active=False), download_dir=".")
        self.addCleanup(page.close)
        page.pan_requested.connect(self.pan.load_candidate)
        page.text.setPlainText("https://www.mypikpak.com/s/AbCd_123-x/")
        page.identify()
        page.items.setCurrentItem(page.items.topLevelItem(0))
        self.assertFalse(page.pikpak_preview.isHidden())
        self.assertNotIn("AbCd", page.items.topLevelItem(0).text(2))
        page.pan_button.click()
        self.assertEqual(self.pan.provider, "pikpak")
        self.assertEqual(self.calls, ["detect", "openShare"])
        added = []
        self.pan.added.connect(added.extend)
        self.pan.download_button.click()
        self.assertEqual(self.calls[-2:], ["accounts", "addShareTasks"])
        self.assertEqual(PROVIDERS[added[0]["provider"]], "PikPak")

    def test_block_logged_in_and_unknown_state(self):
        self.pan.load_candidate("pikpak", URL)
        for rows in ([], [dict(provider="pikpak", loggedIn=True)], [dict(provider="pikpak")]):
            self.accounts = rows
            self.pan.download_button.click()
            self.assertIn("未提交", self.pan.notice.text())
        self.assertNotIn("addShareTasks", self.calls)

    def test_no_stale_or_duplicate_submission(self):
        self.pan.load_candidate("pikpak", URL)
        self.accounts = None
        self.pan.download_button.click()
        self.checked([dict(provider="pikpak", loggedIn=False)], "")
        self.checked([dict(provider="pikpak", loggedIn=False)], "")
        self.assertEqual(self.calls.count("addShareTasks"), 1)
        self.pan.download_button.click()
        self.pan.engine_stopped("offline")
        self.checked([dict(provider="pikpak", loggedIn=False)], "")
        self.assertEqual(self.calls.count("addShareTasks"), 1)

    def test_wrong_identity(self):
        for key, value in (("id","other"), ("url",URL+"x"), ("pwd","unexpected"), ("provider","baidu")):
            old = self.link[key]
            self.link[key] = value
            self.pan.load_candidate("pikpak", URL)
            self.link[key] = old
        self.assertNotIn("openShare", self.calls)

    def test_fail_closed(self):
        self.pan.load_candidate("pikpak", URL+"?pwd=secret")
        self.assertEqual(self.calls, [])
        message = error_text("需要登录后才能下载 secret", "失败", provider="pikpak")
        self.assertIn("匿名", message)
        self.assertNotIn("secret", message)
