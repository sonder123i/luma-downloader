"""State, rebind and theme checks for the media card across all four modes."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.media_presentation import MediaPresentation  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card import MediaCard  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

_APP = None
_PALETTE = None


def setUpModule():
    global _APP, _PALETTE
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    _PALETTE = theme_module.apply_theme(_APP, "light")


def card(mode="detail", width=880):
    widget = MediaCard(mode)
    widget.resize(width, widget.minimumHeight())
    widget.refresh(_PALETTE)
    widget.show()
    _APP.processEvents()
    return widget


def item(**values):
    base = dict(row_id="r1", revision=1, title="状态测试条目", state="ready",
                platform="哔哩哔哩", quality="1080P", size_bytes=1048576)
    base.update(values)
    return MediaPresentation(**base)


class LegacyRecordTests(unittest.TestCase):
    def test_minimal_old_record_renders(self):
        card_widget = card()
        card_widget.bind(MediaPresentation(row_id="old", revision=1, title="旧记录", state="completed"))
        self.assertEqual(card_widget.title.text(), "旧记录")
        self.assertIn("大小未知", card_widget.stats.text())
        self.assertTrue(card_widget.quality.isHidden())
        self.assertEqual(card_widget.actions(), ("open", "locate", "preview"))
        self.assertEqual(card_widget.cover_state(), "empty")

    def test_blank_title_falls_back(self):
        card_widget = card()
        card_widget.bind(item(title=""))
        self.assertEqual(card_widget.title.text(), "未命名视频")

    def test_history_missing_keeps_title_and_relink(self):
        card_widget = card("history")
        card_widget.bind(item(state="missing", title="已移动的文件", status_text="原文件不在原位置"))
        self.assertEqual(card_widget.title.text(), "已移动的文件")
        self.assertEqual(card_widget.actions(), ("relink",))
        self.assertEqual(card_widget.status.text(), "原文件不在原位置")
        self.assertEqual(card_widget.status_tone(), "error")
        self.assertIsNotNone(card_widget.button_for("relink"))


class StateMatrixTests(unittest.TestCase):
    def test_processing_unknown_progress_is_text_only(self):
        card_widget = card("queue")
        card_widget.bind(item(state="processing", progress=None))
        self.assertTrue(card_widget.progress.isHidden())
        self.assertFalse(card_widget.percent.isHidden())
        self.assertEqual(card_widget.percent.text(), "进度未知")
        card_widget.bind(item(state="processing", progress=0.3))
        self.assertFalse(card_widget.progress.isHidden())
        self.assertEqual(card_widget.percent.text(), "30%")

    def test_detail_hides_progress_when_idle(self):
        card_widget = card()
        card_widget.bind(item(state="ready"))
        self.assertTrue(card_widget.progress.isHidden())

    def test_failed_retry_is_enabled(self):
        card_widget = card()
        card_widget.bind(item(state="failed", status_text="下载失败"))
        button = card_widget.button_for("retry")
        self.assertIsNotNone(button)
        self.assertTrue(button.isEnabled())
        self.assertEqual(card_widget.status_tone(), "error")

    def test_completed_tones_and_actions(self):
        card_widget = card("history")
        card_widget.bind(item(state="completed", progress=1.0))
        self.assertEqual(card_widget.status_tone(), "success")
        self.assertEqual(card_widget.actions(), ("open", "locate", "preview"))

    def test_paused_uses_warning_tone(self):
        card_widget = card("queue")
        card_widget.bind(item(state="paused", progress=0.3, status_text="已暂停"))
        self.assertEqual(card_widget.status_tone(), "warning")
        self.assertEqual(card_widget.actions(), ("resume", "preview"))

    def test_parsing_has_no_actions(self):
        card_widget = card()
        card_widget.bind(item(state="parsing", status_text="正在解析"))
        self.assertEqual(card_widget.actions(), ())
        self.assertEqual(card_widget.status.text(), "正在解析")


class RebindTests(unittest.TestCase):
    def test_many_progress_ticks_keep_one_image(self):
        card_widget = card("queue")
        base = item(state="downloading", progress=0.0)
        card_widget.bind(base)
        image = QImage(320, 180, QImage.Format.Format_RGB32)
        image.fill(QColor("#2266aa"))
        card_widget.set_cover("r1", 1, image)
        for step in range(1, 21):
            card_widget.bind(item(state="downloading", progress=step / 20))
            self.assertTrue(card_widget.has_cover())
        self.assertEqual(card_widget.percent.text(), "100%")

    def test_reparse_then_new_cover(self):
        card_widget = card()
        card_widget.bind(item())
        card_widget.set_cover("r1", 1, QImage(320, 180, QImage.Format.Format_RGB32))
        card_widget.bind(item(revision=2, title="重新解析"))
        self.assertFalse(card_widget.has_cover())
        self.assertEqual(card_widget.title.text(), "重新解析")
        new_image = QImage(320, 180, QImage.Format.Format_RGB32)
        new_image.fill(QColor("#aa6622"))
        self.assertTrue(card_widget.set_cover("r1", 2, new_image))
        self.assertEqual(card_widget.cover.image().pixelColor(0, 0), QColor("#aa6622"))

    def test_clear_then_rebind_same_row(self):
        card_widget = card()
        card_widget.bind(item())
        card_widget.set_cover("r1", 1, QImage(320, 180, QImage.Format.Format_RGB32))
        card_widget.clear()
        card_widget.bind(item())
        self.assertFalse(card_widget.has_cover())
        self.assertEqual(card_widget.actions(), ("enqueue", "preview"))
        self.assertTrue(card_widget.set_cover("r1", 1, QImage(320, 180, QImage.Format.Format_RGB32)))

    def test_login_flag_does_not_leak_between_rows(self):
        card_widget = card("queue")
        card_widget.bind(item(state="failed"))
        card_widget.set_login_required(True)
        self.assertIn("login", card_widget.actions())
        card_widget.bind(item(row_id="r2", state="failed"))
        self.assertNotIn("login", card_widget.actions())


class ThemeTests(unittest.TestCase):
    def test_both_themes_keep_content_and_colors(self):
        for mode_name in ("light", "dark"):
            palette = theme_module.apply_theme(_APP, mode_name)
            card_widget = card()
            card_widget.bind(item(status_text="就绪"))
            card_widget.set_cover("r1", 1, QImage(320, 180, QImage.Format.Format_RGB32))
            card_widget.refresh(palette)
            _APP.processEvents()
            self.assertEqual(card_widget.title.text(), item().title)
            self.assertEqual(card_widget.actions(), ("enqueue", "preview"))
            self.assertTrue(card_widget.grab().size().isValid())
            card_widget.deleteLater()
        theme_module.apply_theme(_APP, "light")

    def test_theme_switch_keeps_cover_image(self):
        card_widget = card()
        card_widget.bind(item())
        image = QImage(320, 180, QImage.Format.Format_RGB32)
        image.fill(QColor("#33aa66"))
        card_widget.set_cover("r1", 1, image)
        card_widget.refresh(theme_module.DARK)
        self.assertTrue(card_widget.has_cover())
        self.assertEqual(card_widget.cover.image().pixelColor(0, 0), QColor("#33aa66"))


if __name__ == "__main__":
    unittest.main()
