"""Offline checks for the Qt Telegram client. No sessions or network access."""
import base64
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal, QBuffer, QIODevice
from PySide6.QtWidgets import QApplication, QMessageBox

from link_downloader.telegram_dialog import TelegramDialog, CHECKED
from link_downloader.download_queue import DownloadQueue
from link_downloader.bilibili_login_page import qr_pixmap


def item(key):
    return dict(id=str(key), name=f"样例-{key}.mp4", kind="video", size=2048)


class Engine(QObject):
    ready = Signal()
    event = Signal(str, object)
    stopped = Signal(str)

    def __init__(self):
        super().__init__()
        self.online, self.closing = True, False
        self.calls = []
        self.cancelled = []
        self.delay = None
        self.responses = {
            "tgStatus": dict(hasApi=True, loggedIn=True),
            "tgDialogs": [dict(title="测试频道", url="https://t.me/example")],
            "tgOpen": dict(sessionId="test", title="测试频道", postItems=[item(1)]),
            "tgScan": dict(kind="video", items=[item(1), item(2)], done=True),
            "tgDownload": dict(added=[dict(provider="telegram", id="task1",
                                           status="queued", name="样例-2.mp4")]),
            "tgSendCode": dict(stage="code"),
            "tgSignIn": dict(stage="password"),
            "tgPassword": dict(stage="done"),
            "tgSetApi": dict(hasApi=True),
            "tgLoginState": dict(stage="done"),
        }

    def request(self, method, params=None, callback=None):
        self.calls.append((method, params))
        rid = len(self.calls)
        if method == self.delay:
            self.reply = callback
        elif callback:
            callback(self.responses.get(method), "")
        return rid

    def cancel(self, rid):
        self.cancelled.append(rid)


class Video(QObject):
    changed = Signal(dict)
    storage_error = Signal(str)
    writable = True
    error = ""
    tasks = {}


class TelegramTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.engine = Engine()
        self.d = TelegramDialog(self.engine)
        self.addCleanup(self.d.deleteLater)
        self.addCleanup(self.d.reject)

    def open(self):
        self.d.start()
        self.d.address.setText("https://t.me/example/1")
        self.d.open_button.click()

    def test_lazy_status_and_channel_selection(self):
        self.d.start()
        self.assertEqual(self.engine.calls, [("tgStatus", {})])
        self.d.list_button.click()
        self.d.select_channel(1)
        self.assertEqual(self.engine.calls[-1], ("tgOpen", {"url": "https://t.me/example"}))
        self.assertEqual(self.d.session, "test")
        self.assertEqual(len(self.d.rows()), 1)

    def test_password_code_and_api_are_cleared(self):
        self.engine.responses["tgStatus"] = dict(hasApi=False)
        self.d.start()
        self.d.api_id.setText("23")
        self.d.api_hash.setText("bad")
        self.d.save_api.click()
        self.assertEqual(len(self.engine.calls), 1)
        self.d.api_hash.setText("a"*32)
        self.d.save_api.click()
        self.assertFalse(self.d.api_hash.text())
        self.d.phone.setText("+12025550123")
        self.d.send_code.click()
        self.assertEqual(self.d.stage, "code")
        self.assertFalse(self.d.phone.text())
        self.d.secret.setText("12345")
        self.d.submit.click()
        self.assertEqual(self.d.stage, "password")
        self.assertFalse(self.d.secret.text())
        self.d.secret.setText("local-test")
        self.d.submit.click()
        self.assertFalse(self.d.secret.text())
        self.assertEqual(self.d.pages.currentWidget(), self.d.browser)
        self.assertEqual([m for m, _ in self.engine.calls],
                         ["tgStatus", "tgSetApi", "tgSendCode", "tgSignIn", "tgPassword"])

    def test_qr_polling_stops_at_success(self):
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(qr_pixmap("offline").save(buf, "PNG"))
        self.engine.responses.update(tgStatus=dict(hasApi=True), tgLoginQR={
            "stage":"qr", "qrImage":"data:image/png;base64," + base64.b64encode(buf.data()).decode()})
        self.d.start()
        self.d.start_qr.click()
        self.assertTrue(self.d.poll.isActive())
        self.assertFalse(self.d.qr.pixmap().isNull())
        self.d.poll_login()
        self.assertFalse(self.d.poll.isActive())
        # A cleared label returns None on Qt 5 and a null pixmap on Qt 6.
        pixmap = self.d.qr.pixmap()
        self.assertTrue(pixmap is None or pixmap.isNull())
        self.assertEqual(self.d.stage, "done")

    def test_qr_without_image_uses_local_renderer(self):
        self.engine.responses.update(tgStatus=dict(hasApi=True),
                                     tgLoginQR=dict(stage="qr", qr="tg://login?token=offline"))
        self.d.start()
        self.d.start_qr.click()
        self.assertTrue(self.d.poll.isActive())
        self.assertFalse(self.d.qr.pixmap().isNull())
        self.d.reset.click()
        self.assertFalse(self.d.poll.isActive())

    def test_resend_obeys_engine_delay(self):
        self.engine.responses.update(tgStatus=dict(hasApi=True),
                                     tgSendCode=dict(stage="code", nextVia="sms", timeout=30),
                                     tgResendCode=dict(stage="code"))
        self.d.start()
        self.d.phone.setText("+12025550123")
        self.d.send_code.click()
        self.d.resend_code()
        self.assertEqual(self.engine.calls[-1][0], "tgSendCode")
        self.d.cooldown.stop()
        self.d.cooldown.timeout.emit()
        self.d.resend.click()
        self.assertEqual(self.engine.calls[-1][0], "tgResendCode")
        self.assertTrue(self.d.resend.isHidden())

    def test_cancel_login_ignores_late_callback(self):
        self.engine.responses["tgStatus"] = dict(hasApi=True)
        self.engine.delay = "tgLoginQR"
        self.d.start()
        self.d.start_qr.click()
        self.d.reject()
        self.engine.reply(dict(stage="done"), "")
        self.assertEqual(self.engine.cancelled, [2])
        self.assertEqual(self.engine.calls[-1][0], "tgCancelLogin")
        self.assertNotEqual(self.d.stage, "done")

    def test_scan_dedup_selection_and_enqueue(self):
        self.open()
        self.d.more.click()
        self.assertEqual(self.engine.calls[-1], ("tgScan", dict(sessionId="test", kind="video", limit=100)))
        self.assertEqual(len(self.d.rows()), 2)
        self.assertFalse(self.d.more.isEnabled())
        self.assertFalse(self.d.add_button.isEnabled())
        self.d.rows()[1].setCheckState(0, CHECKED)
        self.d.kind.setCurrentIndex(1)
        self.assertTrue(self.d.more.isEnabled())
        self.d.add_button.click()
        self.assertEqual(self.engine.calls[-1], ("tgDownload", dict(ids=["2"], saveDir="", sessionId="test")))
        self.assertTrue(self.d.rows()[1].isDisabled())
        self.d.check_all.click()
        self.assertEqual(len(self.d.checked()), 1)

    def test_partial_batch_requires_manual_reselection(self):
        self.open()
        self.d.more.click()
        self.d.check_all.click()
        self.engine.responses["tgDownload"]["errors"] = ["private-error"]
        self.d.add_button.click()
        self.assertFalse(self.d.checked())
        self.assertFalse(self.d.add_button.isEnabled())
        self.assertNotIn("private-error", self.d.notice.text())
        self.assertIn("1 / 2", self.d.notice.text())

    def test_wrong_category_closes_session(self):
        self.open()
        self.engine.responses["tgScan"]["kind"] = "audio"
        self.d.more.click()
        self.assertFalse(self.d.session)
        self.assertFalse(self.d.rows())

    def test_late_scan_never_applies_to_new_channel(self):
        self.open()
        self.engine.delay = "tgScan"
        self.d.more.click()
        self.d.stop.click()
        self.assertEqual(self.engine.calls[-1], ("tgClose", {"sessionId":"test"}))
        self.engine.responses["tgOpen"] = dict(sessionId="next")
        self.d.address.setText("https://t.me/second")
        self.d.open_button.click()
        self.engine.reply(dict(kind="video", items=[item(3)]), "")
        self.assertEqual(self.d.session, "next")
        self.assertFalse(self.d.rows())

    def test_restricted_channel_is_closed(self):
        self.engine.responses["tgOpen"]["noforwards"] = True
        self.open()
        self.assertEqual(self.engine.calls[-1][0], "tgClose")
        self.assertFalse(self.d.session)
        self.assertFalse(self.d.rows())
        self.assertFalse(self.d.more.isEnabled())

    def test_errors_do_not_echo_credentials(self):
        self.engine.delay = "tgStatus"
        self.d.start()
        self.engine.reply(None, "internal-secret")
        self.assertNotIn("internal-secret", self.d.notice.text())
        self.assertEqual(self.d.stage, "retry")

    def test_logout_and_close_release_state(self):
        self.open()
        self.engine.responses["tgStatus"] = dict(hasApi=True)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.d.logout.click()
        self.assertFalse(self.d.address.text())
        self.assertEqual(self.d.stage, "ready")
        self.assertEqual([x[0] for x in self.engine.calls[-3:]], ["tgClose","tgLogout","tgStatus"])

    def test_shared_queue_and_disconnect(self):
        video = Video()
        video.web_worker = None
        panel = DownloadQueue(video, self.engine)
        self.addCleanup(panel.deleteLater)
        panel.open_telegram()
        dialog = panel.telegram_dialog
        dialog.address.setText("https://t.me/example")
        dialog.open_button.click()
        dialog.toggle_all()
        dialog.add_button.click()
        record, row = panel.rows[("pan","task1")]
        self.assertEqual(row.text(1), "Telegram")
        panel.tasks.setCurrentItem(row)
        panel.pause_button.click()
        self.assertEqual(self.engine.calls[-1], ("pause", {"id":"task1"}))
        self.engine.online = False
        self.engine.stopped.emit("offline")
        self.assertIsNone(panel.telegram_dialog)
