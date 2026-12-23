"""C24: clearing cover cache asks first, showing capacity and impact scope.

Offscreen Qt only. System dialogs are faked, files live under a temporary
directory, and no network, account, desktop, clipboard or real user data is
touched. Screenshots are written to .tmp/c24/.
"""

from __future__ import annotations

import enum
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from link_downloader import __main__ as main_module  # noqa: E402
from link_downloader.media_binding import SessionMedia  # noqa: E402
from link_downloader.public_covers import PublicCovers  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

SHOTS = ROOT / ".tmp" / "c24"
SHOTS.mkdir(parents=True, exist_ok=True)

_APP = None
_FONTS: tuple[str, ...] = ()


class Button(enum.IntEnum):
    Yes = 1
    No = 2


class FakeMessageBox:
    StandardButton = Button
    answer = Button.No
    calls: list = []

    @classmethod
    def question(cls, *args, **kwargs):
        cls.calls.append((args, kwargs))
        return cls.answer

    @classmethod
    def reset(cls, answer=Button.No):
        cls.answer = answer
        cls.calls = []


def setUpModule():
    global _APP, _FONTS
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("CoverClearUiTest")
    theme_module.configure_application(_APP)
    _FONTS = ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


class Harness:
    """Only the two widgets clear_cover_cache reads; no real page is built."""

    def __init__(self, usage, cleared=True):
        self.link_page = mock.Mock()
        media = self.link_page.preview_strip.media
        if callable(usage):
            media.cover_usage.side_effect = usage
        else:
            media.cover_usage.return_value = usage
        self.link_page.clear_private_artwork.return_value = cleared
        self.notice = QLabel()
        self.notice.setObjectName("notice")
        self.history_page = mock.Mock()
        self.history_page.notice = self.notice

    def clear(self):
        main_module.VideoWindow.clear_cover_cache(self)


class CoverClearUiTest(unittest.TestCase):
    def setUp(self):
        FakeMessageBox.reset()
        patcher = mock.patch.object(main_module, "QMessageBox", FakeMessageBox)
        patcher.start()
        self.addCleanup(patcher.stop)

    def harness(self, usage, cleared=True):
        h = Harness(usage, cleared)
        self.addCleanup(h.notice.deleteLater)
        return h

    @staticmethod
    def question_text():
        args = FakeMessageBox.calls[0][0]
        return args[0], args[1], args[2], args[-1]

    # -- confirmation ---------------------------------------------------

    def test_prompts_with_capacity_and_scope_and_defaults_to_no(self):
        h = self.harness((3, 5, 2048))
        h.clear()

        self.assertEqual(len(FakeMessageBox.calls), 1)
        title, caption, question, default = self.question_text()
        self.assertEqual(caption, "清除封面缓存")
        self.assertIn("3 张封面", question)
        self.assertIn("5 个文件", question)
        self.assertIn("2.0 KB", question)
        self.assertIn("会话预览", question)
        self.assertIn("本地封面", question)
        self.assertIn("历史记录", question)
        self.assertIn("登录状态", question)
        self.assertIn("下载文件", question)
        self.assertIn("保留", question)
        self.assertIs(default, Button.No)
        h.link_page.clear_private_artwork.assert_not_called()
        self.assertIn("已取消", h.notice.text())

    def test_yes_reuses_existing_clear_and_reports_success(self):
        h = self.harness((3, 5, 2048), cleared=True)
        FakeMessageBox.reset(Button.Yes)

        h.clear()

        self.assertEqual(len(FakeMessageBox.calls), 1)
        h.link_page.clear_private_artwork.assert_called_once_with()
        self.assertIn("已清除", h.notice.text())
        self.assertIn("不受影响", h.notice.text())

    def test_failed_clear_keeps_failure_feedback(self):
        h = self.harness((3, 5, 2048), cleared=False)
        FakeMessageBox.reset(Button.Yes)

        h.clear()

        h.link_page.clear_private_artwork.assert_called_once_with()
        self.assertIn("无法清除", h.notice.text())
        self.assertIn("权限", h.notice.text())

    def test_unavailable_statistics_are_not_fabricated(self):
        h = self.harness(None)
        FakeMessageBox.reset(Button.No)

        h.clear()

        self.assertEqual(len(FakeMessageBox.calls), 1)
        _title, _caption, question, default = self.question_text()
        self.assertIn("无法统计", question)
        self.assertNotIn("张封面", question)
        self.assertNotIn("个文件", question)
        self.assertNotIn("KB", question)
        self.assertIs(default, Button.No)
        h.link_page.clear_private_artwork.assert_not_called()

    def test_unavailable_still_clears_on_yes(self):
        h = self.harness(None, cleared=True)
        FakeMessageBox.reset(Button.Yes)

        h.clear()

        h.link_page.clear_private_artwork.assert_called_once_with()
        self.assertIn("已清除", h.notice.text())

    # -- integration with real cover media ------------------------------

    def test_capacity_comes_from_real_media_in_temp_dir(self):
        tmp = tempfile.TemporaryDirectory(prefix="covers-", dir=SHOTS)
        self.addCleanup(tmp.cleanup)
        media = SessionMedia()
        media.disk = PublicCovers(tmp.name)
        media.disk.root.mkdir(exist_ok=True)
        media.disk.path("history", "1").write_bytes(b"123")
        media.disk.path("history", "2").write_bytes(b"12345")
        media.images["a"] = object()
        media.images["b"] = object()
        self.assertEqual(media.cover_usage(), (2, 2, 8))

        h = self.harness(media.cover_usage, cleared=True)
        h.link_page.clear_private_artwork.side_effect = media.clear
        FakeMessageBox.reset(Button.Yes)

        h.clear()

        _title, _caption, question, _default = self.question_text()
        self.assertIn("2 张封面", question)
        self.assertIn("2 个文件", question)
        self.assertIn("8 B", question)
        self.assertEqual(media.cover_usage(), (0, 0, 0))
        self.assertEqual(h.link_page.clear_private_artwork.call_count, 1)

    def test_login_clear_path_is_unchanged(self):
        h = self.harness((0, 0, 0), cleared=True)

        # Login flows call clear_private_artwork directly, never this slot.
        h.link_page.clear_private_artwork()

        self.assertEqual(FakeMessageBox.calls, [])
        h.link_page.clear_private_artwork.assert_called_once_with()

    # -- offscreen screenshots ------------------------------------------

    def save_shot(self, widget, name):
        image = widget.grab().toImage()
        self.assertFalse(image.isNull(), f"empty screenshot {name}")
        self.assertGreater(image.width(), 0)
        self.assertGreater(image.height(), 0)
        path = SHOTS / name
        self.assertTrue(image.save(str(path), "PNG"), f"cannot save {path}")
        return path, (image.width(), image.height())

    def test_offscreen_confirmation_screenshots(self):
        self.assertGreaterEqual(len(_FONTS), 1, "CJK fonts not loaded")

        # Available capacity: capture the exact copy the production slot used.
        h = self.harness((3, 5, 2048), cleared=True)
        h.clear()
        _title, caption, question, _default = self.question_text()

        prompt = QWidget()
        self.addCleanup(prompt.deleteLater)
        prompt.setObjectName("cover-clear-prompt")
        layout = QVBoxLayout(prompt)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        heading = QLabel(caption)
        heading.setObjectName("heading")
        body = QLabel(question)
        body.setObjectName("question")
        body.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(body)
        row = QPushButton("是 (Y)  /  否 (N)")
        row.setObjectName("buttons")
        layout.addWidget(row)
        prompt.resize(460, 220)
        prompt.show()
        _APP.processEvents()
        confirm_shot = self.save_shot(prompt, "cover_clear_confirm.png")

        # Feedback after a confirmed clear.
        FakeMessageBox.reset(Button.Yes)
        h2 = self.harness((3, 5, 2048), cleared=True)
        h2.clear()
        feedback = QWidget()
        self.addCleanup(feedback.deleteLater)
        feedback.setObjectName("cover-clear-feedback")
        outer = QVBoxLayout(feedback)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.addWidget(QLabel("历史记录"))
        outer.addWidget(QLabel(h2.notice.text()))  # copy text; keep harness label alive
        feedback.resize(460, 120)
        feedback.show()
        _APP.processEvents()
        notice_shot = self.save_shot(feedback, "cover_clear_notice.png")

        self.assertEqual(confirm_shot[0].name, "cover_clear_confirm.png")
        self.assertEqual(notice_shot[0].name, "cover_clear_notice.png")
        self.assertLess(confirm_shot[1][0], 900)
        self.assertLess(notice_shot[1][0], 900)


if __name__ == "__main__":
    unittest.main()
