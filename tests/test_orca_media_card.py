"""Offscreen checks for the shared media card.

Every case builds its own widgets and covers from local colour blocks; no
network, account, clipboard or real window is touched.
"""

from __future__ import annotations

import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.media_presentation import MediaPresentation  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card import MediaCard  # noqa: E402
from link_downloader.ui.media_card_format import (  # noqa: E402
    ensure_cjk_fonts,
    format_duration,
    format_progress,
    format_size,
)

_APP = None
_PALETTE = None


def setUpModule():
    global _APP, _PALETTE
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    _PALETTE = theme_module.apply_theme(_APP, "light")


def make_card(mode="detail", width=900, height=None):
    card = MediaCard(mode)
    card.resize(width, height or card.minimumHeight())
    card.refresh(_PALETTE)
    card.show()
    _APP.processEvents()
    return card


def make_item(**overrides):
    values = dict(
        row_id="row-1",
        revision=1,
        title="B 站测试视频：一个足够长的中文标题用来检查两行省略和全文提示",
        state="ready",
        platform="哔哩哔哩",
        author="测试作者",
        published="2026-12-10",
        duration_ms=204000,
        quality="1080P",
        size_bytes=134217728,
        estimated=False,
        cover_state="empty",
        status_text="",
        progress=None,
    )
    values.update(overrides)
    return MediaPresentation(**values)


def color_image(width, height, color="#3366cc"):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


class FormatTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(format_duration(204000), "3:24")
        self.assertEqual(format_duration(3723000), "1:02:03")
        self.assertEqual(format_duration(0), "")
        self.assertEqual(format_duration(None), "")
        self.assertEqual(format_duration("120"), "")

    def test_size_unknown_and_estimated(self):
        self.assertEqual(format_size(None), "大小未知")
        self.assertEqual(format_size(-1), "大小未知")
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(134217728), "128 MB")
        self.assertTrue(format_size(134217728, True).startswith("约 "))

    def test_progress_never_fakes_zero(self):
        self.assertIsNone(format_progress(None))
        self.assertEqual(format_progress(0.0), "0%")
        self.assertEqual(format_progress(0.424), "42%")
        self.assertEqual(format_progress(1.0), "100%")


class CardContentTests(unittest.TestCase):
    def test_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):
            MediaCard("gallery")

    def test_all_modes_construct(self):
        for mode in ("detail", "compact", "queue", "history"):
            card = make_card(mode, width=600)
            self.assertEqual(card.mode, mode)
            self.assertEqual(card.minimumHeight(), card.sizeHint().height())
            card.deleteLater()

    def test_detail_shows_every_field(self):
        card = make_card()
        card.bind(make_item(status_text="解析完成，可加入队列"))
        self.assertEqual(card.title.text(), make_item().title)
        self.assertEqual(card.meta.text(), "哔哩哔哩 · 测试作者")
        self.assertIn("3:24", card.stats.text())
        self.assertIn("2026-12-10", card.stats.text())
        self.assertIn("128 MB", card.stats.text())
        self.assertEqual(card.quality.text(), "1080P")
        self.assertFalse(card.quality.isHidden())
        self.assertEqual(card.status.text(), "解析完成，可加入队列")
        self.assertEqual(card.actions(), ("enqueue", "preview"))

    def test_missing_quality_is_hidden(self):
        card = make_card()
        card.bind(make_item(quality=""))
        self.assertTrue(card.quality.isHidden())
        self.assertEqual(card.quality.text(), "")

    def test_unknown_size_and_estimate(self):
        card = make_card()
        card.bind(make_item(size_bytes=None, quality=""))
        self.assertIn("大小未知", card.stats.text())
        card.bind(make_item(row_id="row-2", revision=1, size_bytes=104857600, estimated=True))
        self.assertIn("约 100 MB", card.stats.text())

    def test_status_text_is_used_verbatim(self):
        card = make_card()
        raw = "HTTP 403: 需要重新登录后再试"
        card.bind(make_item(state="failed", status_text=raw))
        self.assertEqual(card.status.text(), raw)
        self.assertEqual(card.status_tone(), "error")

    def test_external_text_stays_plain(self):
        card = make_card()
        title = "<b>不是粗体</b> & <script>alert(1)</script>"
        card.bind(make_item(title=title))
        self.assertEqual(card.title.text(), title)
        self.assertEqual(card.title.toolTip(), title)
        self.assertNotIn("\n", card.title.text())

    def test_long_title_elides_but_keeps_full_text(self):
        card = make_card(width=520)
        item = make_item()
        card.bind(item)
        self.assertTrue(card.title.shown_text().endswith("…"))
        self.assertEqual(card.title.toolTip(), item.title)
        self.assertEqual(card.title.accessibleName(), item.title)

    def test_primary_button_inside_card(self):
        card = make_card(width=900)
        card.bind(make_item())
        _APP.processEvents()
        button = card.button_for("enqueue")
        self.assertIsNotNone(button)
        self.assertTrue(button.isVisible())
        rect = button.geometry()
        self.assertGreaterEqual(rect.left(), 0)
        self.assertLessEqual(rect.right(), card.width())
        self.assertLessEqual(rect.bottom(), card.height())


class CoverTests(unittest.TestCase):
    def test_cover_routing_and_stale_revision(self):
        card = make_card()
        card.bind(make_item(cover_state="loading"))
        self.assertEqual(card.cover_state(), "loading")
        self.assertFalse(card.set_cover("row-1", 0, color_image(320, 180)))
        self.assertFalse(card.has_cover())
        self.assertTrue(card.set_cover("row-1", 1, color_image(320, 180)))
        self.assertTrue(card.has_cover())
        self.assertEqual(card.cover_state(), "ready")

    def test_empty_image_falls_back_to_placeholder(self):
        card = make_card()
        card.bind(make_item())
        self.assertTrue(card.set_cover("row-1", 1, QImage()))
        self.assertFalse(card.has_cover())
        self.assertEqual(card.cover_state(), "empty")
        self.assertEqual(card.cover.placeholder_text(), "暂无封面")
        self.assertTrue(card.actions())

    def test_rebind_same_identity_keeps_image(self):
        card = make_card()
        card.bind(make_item())
        image = color_image(320, 180)
        card.set_cover("row-1", 1, image)
        card.bind(make_item(progress=0.5, status_text="下载中"))
        self.assertTrue(card.has_cover())
        self.assertEqual(card.status.text(), "下载中")

    def test_reparse_clears_image_and_rejects_late_cover(self):
        card = make_card()
        card.bind(make_item())
        card.set_cover("row-1", 1, color_image(320, 180))
        card.bind(make_item(revision=2, title="重新解析后的标题"))
        self.assertFalse(card.has_cover())
        self.assertFalse(card.set_cover("row-1", 1, color_image(320, 180)))
        self.assertTrue(card.set_cover("row-1", 2, color_image(320, 180)))
        self.assertTrue(card.has_cover())

    def test_new_row_clears_image(self):
        card = make_card()
        card.bind(make_item())
        card.set_cover("row-1", 1, color_image(320, 180))
        card.bind(make_item(row_id="row-2", title="另一条同标题视频"))
        self.assertFalse(card.has_cover())
        self.assertFalse(card.set_cover("row-1", 1, color_image(320, 180)))
        self.assertTrue(card.set_cover("row-2", 1, color_image(320, 180)))

    def test_clear_unbinds_and_ignores_late_cover(self):
        card = make_card()
        card.bind(make_item())
        card.set_cover("row-1", 1, color_image(320, 180))
        card.clear()
        self.assertIsNone(card.item)
        self.assertEqual(card.actions(), ())
        self.assertEqual(card.title.text(), "")
        self.assertFalse(card.has_cover())
        self.assertFalse(card.set_cover("row-1", 1, color_image(320, 180)))
        self.assertEqual(card.cover.placeholder_text(), "暂无封面")

    def test_failed_cover_keeps_download_enabled(self):
        card = make_card()
        card.bind(make_item(cover_state="failed"))
        self.assertEqual(card.cover_state(), "failed")
        self.assertEqual(card.cover.placeholder_text(), "封面不可用")
        button = card.button_for("enqueue")
        self.assertIsNotNone(button)
        self.assertTrue(button.isEnabled())
        self.assertTrue(card.trigger_action("enqueue"))

    def test_portrait_cover_is_letterboxed_not_cropped(self):
        card = make_card()
        card.bind(make_item())
        card.set_cover("row-1", 1, color_image(180, 320))
        content = card.cover.content_rect()
        slot = card.cover.rect()
        self.assertAlmostEqual(content.width() / content.height(), 180 / 320, places=2)
        self.assertLess(content.width(), slot.width())
        self.assertAlmostEqual(content.height(), slot.height(), places=1)
        self.assertGreaterEqual(content.left(), slot.left())
        self.assertLessEqual(content.right(), slot.right())

    def test_landscape_cover_fills_width(self):
        card = make_card()
        card.bind(make_item())
        card.set_cover("row-1", 1, color_image(320, 180))
        content = card.cover.content_rect()
        slot = card.cover.rect()
        self.assertAlmostEqual(content.width(), slot.width(), places=1)
        self.assertAlmostEqual(content.height(), slot.width() * 180 / 320, places=1)

    def test_square_cover_keeps_ratio(self):
        card = make_card()
        card.bind(make_item())
        card.set_cover("row-1", 1, color_image(240, 240))
        content = card.cover.content_rect()
        self.assertAlmostEqual(content.width(), content.height(), places=2)

    def test_same_title_other_row_does_not_share_cover(self):
        first = make_card(mode="compact", width=700)
        second = make_card(mode="compact", width=700)
        first.bind(make_item(row_id="a", title="同名视频"))
        second.bind(make_item(row_id="b", title="同名视频"))
        image = color_image(320, 180)
        self.assertFalse(second.set_cover("a", 1, image))
        self.assertFalse(second.has_cover())
        self.assertTrue(first.set_cover("a", 1, image))
        self.assertTrue(first.has_cover())


class ActionTests(unittest.TestCase):
    def test_actions_per_mode_and_state(self):
        cases = {
            ("detail", "ready"): ("enqueue", "preview"),
            ("detail", "queued"): ("preview",),
            ("queue", "downloading"): ("pause", "preview"),
            ("queue", "paused"): ("resume", "preview"),
            ("queue", "completed"): ("preview",),
            ("history", "completed"): ("open", "locate", "preview"),
            ("history", "missing"): ("relink",),
            ("compact", "failed"): ("retry", "preview"),
            ("compact", "parsing"): (),
        }
        for (mode, state), expected in cases.items():
            card = make_card(mode, width=700)
            card.bind(make_item(state=state))
            self.assertEqual(card.actions(), expected, f"{mode}/{state}")
            self.assertEqual(card.primary_action(), expected[0] if expected else "")
            card.deleteLater()

    def test_login_required_promotes_login(self):
        card = make_card()
        card.bind(make_item(state="failed", status_text="登录已过期"))
        self.assertEqual(card.actions(), ("retry", "preview"))
        card.set_login_required(True)
        self.assertEqual(card.actions(), ("login", "retry", "preview"))
        self.assertEqual(card.status.text(), "登录已过期，请重新登录")
        card.bind(make_item(row_id="row-2", revision=1, state="failed"))
        self.assertFalse(card.login_required())
        self.assertEqual(card.actions(), ("retry", "preview"))

    def test_action_signal_payload(self):
        card = make_card()
        item = make_item()
        card.bind(item)
        seen = []
        card.action_requested.connect(lambda *args: seen.append(args))
        self.assertTrue(card.trigger_action("enqueue"))
        self.assertEqual(seen, [("row-1", 1, "enqueue")])
        self.assertFalse(card.trigger_action("pause"))
        self.assertEqual(len(seen), 1)
        button = card.button_for("enqueue")
        button.click()
        self.assertEqual(seen[-1], ("row-1", 1, "enqueue"))

    def test_cleared_card_emits_nothing(self):
        card = make_card()
        card.bind(make_item())
        seen = []
        card.action_requested.connect(lambda *args: seen.append(args))
        card.clear()
        self.assertFalse(card.trigger_action("enqueue"))
        self.assertEqual(seen, [])

    def test_progress_matrix(self):
        queue = make_card("queue", width=800)
        queue.bind(make_item(state="downloading", progress=None))
        self.assertTrue(queue.progress.isHidden())
        self.assertEqual(queue.percent.text(), "进度未知")
        queue.bind(make_item(state="downloading", progress=0.0))
        self.assertFalse(queue.progress.isHidden())
        self.assertEqual(queue.percent.text(), "0%")
        self.assertEqual(queue.progress.value(), 0)
        queue.bind(make_item(state="downloading", progress=0.42))
        self.assertEqual(queue.percent.text(), "42%")
        queue.bind(make_item(state="completed", progress=None))
        self.assertEqual(queue.percent.text(), "已完成")
        self.assertEqual(queue.progress.value(), 100)
        queue.bind(make_item(state="failed", progress=None, status_text="网络中断"))
        self.assertEqual(queue.percent.text(), "进度未知")
        self.assertTrue(queue.progress.isHidden())


if __name__ == "__main__":
    unittest.main()
