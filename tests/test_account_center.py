"""Offline account transitions with isolated stores and in-memory engine replies."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from link_downloader import bilibili_login
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.image_provider import StageImageProvider
from tests.test_next_ui_integration import _StubPanEngine


class AccountCenterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {bilibili_login.SESSION_ENV: tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.engine = _StubPanEngine()
        self.engine.online = True
        self.images = StageImageProvider()
        self.c = RealStageController(data_dir=Path(tmp.name), pan_engine_obj=self.engine,
                                     start_engine=False, image_provider=self.images)
        self.addCleanup(self.c.shutdown)
        self.hub = self.c.accounts
        self.responses = {
            "accounts": [dict(provider="quark", loggedIn=True, nickname="private-name"),
                         dict(provider="pan123", loggedIn=True, expired=True)],
            "tgStatus": dict(loggedIn=False, hasApi=True, apiId=123456),
        }
        self.deferred = {}

        def reply(method, params, cb):
            if method in self.responses:
                cb(self.responses[method], "")
            elif cb:
                self.deferred.setdefault(method, []).append(cb)
            return len(self.engine.calls)

        self.engine.handler = reply

    def test_status_only_and_expired(self):
        self.hub.open()
        self.assertTrue(self.c.modalOpen)
        self.assertEqual(self.c.panSignedInProviders, ["quark"])
        self.assertEqual(self.c.panLoginStates["pan123"], "expired")
        self.assertNotIn("private-name", repr(self.c._accounts_map))
        self.assertEqual(self.hub.states["telegram"], "missing")
        self.assertNotIn("123456", repr(self.hub.states))
        self.assertEqual([k for k, _ in self.engine.calls], ["tgStatus", "accounts"])
        self.c.handleKey("Escape", "")
        self.assertFalse(self.c.modalOpen)

    def test_confirm_logout_and_reject_old_status(self):
        self.hub.open()
        self.responses.pop("accounts")
        self.c.panRefreshAccounts()
        self.hub.choose("quark")
        self.hub.removeLocal()
        self.assertNotIn("logout", self.deferred)
        self.hub.confirmRemoval()
        self.hub.removeLocal()
        self.assertEqual(self.engine.calls[-1], ("logout", {"provider": "quark"}))
        self.deferred["logout"][0](None, "failed")
        self.assertIn("quark", self.c.panSignedInProviders)
        self.hub.removeLocal()
        self.deferred["logout"][1](None, "")
        self.deferred["accounts"][0]([dict(provider="quark", loggedIn=True)], "")
        self.assertFalse(self.c.panSignedInProviders)
        self.assertEqual(self.hub.page, "")

    def test_qr_replacement_and_escape(self):
        self.hub.open()
        self.hub.choose("baidu")
        self.c.handleKey("Escape", "")
        self.assertTrue(self.c.modalOpen)
        self.assertFalse(self.c.panAuthOpen)
        self.hub.choose("baidu")
        self.deferred["startQR"][0](None, "old")
        self.assertFalse(self.c.panAuthError)
        self.deferred["startQR"][1](None, "new")
        self.assertTrue(self.c.panAuthError)
        self.c.handleKey("Escape", "")
        self.c.handleKey("Escape", "")
        self.assertFalse(self.c.modalOpen)

    def test_bili_refresh_and_cleanup(self):
        url = "https://www.bilibili.com/video/BV1EHmZzcEP6?p=2"
        self.c.submitMixedText(url)
        key = self.c.selectedEntryKey
        with patch("link_downloader.next_ui.accounts.QrLoginController.start"), \
                patch.object(self.c._preview_bridge, "start_inspect") as start:
            self.hub.forEntry(key)
            self.hub._qr.qr_ready.emit("private-fake-url")
            token = self.hub.imageKey
            self.assertTrue(token)
            self.assertNotIn("private", token)
            self.assertIn(token, self.images._cache)
            self.hub._qr.state_changed.emit("success", "ok")
            self.assertFalse(self.hub.visible)
            self.assertNotIn(token, self.images._cache)
            start.assert_called_once_with(key, url)

    def test_cancel_scan_and_ignore_late_success(self):
        self.c.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6")
        with patch("link_downloader.next_ui.accounts.QrLoginController.start"), \
                patch.object(self.c._preview_bridge, "start_inspect") as start:
            self.hub.forEntry(self.c.selectedEntryKey)
            old = self.hub._qr
            self.hub.scan()
            old.state_changed.emit("success", "ok")
            self.assertTrue(self.hub.visible)
            self.c.handleKey("Escape", "")
            self.assertTrue(self.hub.visible)
            self.assertFalse(self.hub.page)
            self.assertIsNone(self.hub._qr)
            start.assert_not_called()

    def test_import_and_confirm_clear(self):
        self.hub.youtube = Mock(load=Mock(return_value=()))
        self.hub.youtube.path.is_file.return_value = False
        self.c.submitMixedText("https://www.youtube.com/watch?v=abcdefghijk")
        key = self.c.selectedEntryKey
        self.hub.forEntry(key)
        with patch("link_downloader.next_ui.accounts.QFileDialog.getOpenFileName",
                   return_value=("example.txt","")), patch.object(self.c, "triggerParse") as trigger:
            self.hub.youtube.load.return_value = ("test-only",)
            self.hub.importSession()
            trigger.assert_called_once_with(key)
        self.assertEqual(self.hub.states["youtube"], "imported")
        self.hub.open()
        self.hub.choose("youtube")
        self.hub.removeLocal()
        self.hub.youtube.clear.assert_not_called()
        self.hub.confirmRemoval()
        self.hub.removeLocal()
        self.hub.youtube.clear.assert_called_once()

    def test_grant_does_not_follow_entry_replacement(self):
        self.c.submitMixedText("https://www.youtube.com/watch?v=abcdefghijk")
        self.hub.forEntry(self.c.selectedEntryKey)
        self.c.submitMixedText("https://www.youtube.com/watch?v=12345678901")
        with patch.object(self.c, "triggerParse") as trigger:
            self.hub._completed("youtube", "ok")
            trigger.assert_not_called()
        self.assertTrue(self.hub.visible)

    def test_channel_requires_specific_share(self):
        self.hub.open()
        self.hub.choose("channels")
        with patch.object(self.c, "_open_channel_window") as launch:
            self.hub.channels()
            launch.assert_not_called()
            self.c.submitMixedText("https://weixin.qq.com/sph/example")
            key = self.c.selectedEntryKey
            self.c._on_preview_list(key, "web", {"entries":[]})
            self.hub.open()
            self.hub.choose("channels")
            launch.assert_not_called()
            self.hub.channels()
            launch.assert_called_once_with("https://weixin.qq.com/sph/example", key)

    def test_lookalikes_have_no_account_action(self):
        for url in ("https://bilibili.com.test/v", "https://fake-youtube.com/watch?v=1"):
            self.c.submitMixedText(url)
            self.hub.forEntry(self.c.selectedEntryKey)
            self.assertFalse(self.hub.visible)
