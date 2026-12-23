"""Offscreen checks for the virtualised media list.

The list must realise only the visible slice, route covers by row identity and
survive clear, stale covers and 500 row batches without decoding every image.
"""

from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.media_presentation import MediaPresentation  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_list import VirtualMediaList  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

_APP = None
_PALETTE = None


def setUpModule():
    global _APP, _PALETTE
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    _PALETTE = theme_module.apply_theme(_APP, "light")


def make_list(mode="compact", count=40, width=820, height=420, state="ready"):
    widget = VirtualMediaList(mode)
    widget.resize(width, height)
    widget.refresh(_PALETTE)
    items = [
        MediaPresentation(
            row_id=f"row-{index}",
            revision=1,
            title=f"第 {index} 条测试视频标题，用于检查虚拟列表的复用行为",
            state=state,
            platform="哔哩哔哩",
            author="作者",
            quality="1080P",
            size_bytes=1048576 * (index + 1),
        )
        for index in range(count)
    ]
    widget.set_items(items)
    widget.show()
    _APP.processEvents()
    return widget, items


def color_image(width=320, height=180, color="#4488cc"):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


class VirtualisationTests(unittest.TestCase):
    def test_only_visible_rows_are_realised(self):
        widget, items = make_list(count=500)
        visible = len(widget.visible_rows())
        self.assertLess(visible, 20)
        self.assertLessEqual(widget.created_cards(), visible + 6)
        self.assertLess(widget.created_cards(), 20)
        self.assertLessEqual(len(widget.cards()), widget.created_cards())

    def test_scrolling_reuses_the_pool(self):
        widget, items = make_list(count=500)
        before = widget.created_cards()
        widget.verticalScrollBar().setValue(widget.verticalScrollBar().maximum())
        _APP.processEvents()
        self.assertGreater(widget.rendered_range()[0], 300)
        self.assertLessEqual(widget.created_cards(), before + 2)
        self.assertLess(widget.created_cards(), 20)

    def test_500_rows_build_quickly(self):
        started = time.perf_counter()
        widget, items = make_list(count=500)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 5.0, f"500 rows took {elapsed:.2f}s")
        self.assertLess(widget.created_cards(), 20)
        widget.clear()

    def test_covers_only_for_rendered_rows(self):
        widget, items = make_list(count=100)
        image = color_image()
        covered = 0
        for index in widget.visible_rows():
            item = items[index]
            self.assertTrue(widget.set_cover(item.row_id, item.revision, image))
            covered += 1
        self.assertEqual(covered, len(widget.visible_rows()))
        self.assertFalse(widget.set_cover("row-9999", 1, image))
        self.assertTrue(all(card.has_cover() for card in widget.cards()))

    def test_stale_cover_is_rejected(self):
        widget, items = make_list(count=10)
        item = items[0]
        self.assertTrue(widget.set_cover(item.row_id, item.revision, color_image()))
        card = widget.card_for_row(0)
        self.assertTrue(card.has_cover())
        self.assertFalse(widget.set_cover(item.row_id, 99, color_image(color="#ff0000")))
        self.assertTrue(card.has_cover())
        self.assertEqual(card.cover.image().pixelColor(0, 0), QColor("#4488cc"))

    def test_same_title_rows_do_not_share_covers(self):
        widget = VirtualMediaList("compact")
        widget.resize(800, 400)
        widget.refresh(_PALETTE)
        items = [
            MediaPresentation(row_id="a", revision=1, title="同名视频", state="ready"),
            MediaPresentation(row_id="b", revision=1, title="同名视频", state="ready"),
        ]
        widget.set_items(items)
        widget.show()
        _APP.processEvents()
        image = color_image()
        self.assertTrue(widget.set_cover("a", 1, image))
        card_a = widget.card_for_row(0)
        card_b = widget.card_for_row(1)
        self.assertTrue(card_a.has_cover())
        self.assertFalse(card_b.has_cover())
        self.assertTrue(widget.set_cover("b", 1, color_image(color="#cc4444")))
        self.assertNotEqual(card_a.cover.image().pixelColor(0, 0),
                            card_b.cover.image().pixelColor(0, 0))

    def test_cover_survives_scroll_back(self):
        widget, items = make_list(count=60)
        self.assertTrue(widget.set_cover("row-0", 1, color_image()))
        bar = widget.verticalScrollBar()
        bar.setValue(bar.maximum())
        _APP.processEvents()
        bar.setValue(0)
        _APP.processEvents()
        card = widget.card_for_row(0)
        self.assertIsNotNone(card)
        self.assertTrue(card.has_cover())

    def test_clear_stops_late_covers(self):
        widget, items = make_list(count=20)
        widget.set_cover(items[0].row_id, 1, color_image())
        widget.clear()
        self.assertEqual(widget.items(), ())
        self.assertEqual(widget.visible_rows(), [])
        self.assertFalse(widget.set_cover(items[0].row_id, 1, color_image()))
        self.assertTrue(all(not card.has_cover() for card in widget.cards()))

    def test_replace_item_keeps_cover_on_progress_tick(self):
        widget, items = make_list(mode="queue", count=5, state="downloading")
        item = items[0]
        widget.set_cover(item.row_id, 1, color_image())
        card = widget.card_for_row(0)
        self.assertTrue(card.has_cover())
        widget.replace_item(0, MediaPresentation(
            row_id=item.row_id, revision=1, title=item.title, state="downloading",
            progress=0.5, quality="1080P",
        ))
        self.assertTrue(card.has_cover())
        self.assertEqual(card.percent.text(), "50%")

    def test_keyboard_moves_and_triggers_primary(self):
        widget, items = make_list(count=30)
        widget.setFocus()
        _APP.processEvents()
        widget.set_current(0)
        QTest.keyClick(widget, Qt.Key.Key_Down)
        self.assertEqual(widget.current_row(), 1)
        QTest.keyClick(widget, Qt.Key.Key_End)
        self.assertEqual(widget.current_row(), 29)
        QTest.keyClick(widget, Qt.Key.Key_Home)
        self.assertEqual(widget.current_row(), 0)
        seen = []
        widget.action_requested.connect(lambda *args: seen.append(args))
        QTest.keyClick(widget, Qt.Key.Key_Return)
        self.assertEqual(seen, [("row-0", 1, "enqueue")])

    def test_action_signal_reemitted_with_identity(self):
        widget, items = make_list(count=5)
        seen = []
        widget.action_requested.connect(lambda *args: seen.append(args))
        card = widget.card_for_row(2)
        card.trigger_action("preview")
        self.assertEqual(seen, [("row-2", 1, "preview")])

    def test_resize_keeps_cards_inside_viewport(self):
        widget, items = make_list(count=50, width=1200, height=880)
        for card in widget.cards():
            self.assertGreaterEqual(card.geometry().left(), 0)
            self.assertLessEqual(card.geometry().right(), widget.viewport().width())
            self.assertEqual(card.width(), widget.viewport().width() - 16)


if __name__ == "__main__":
    unittest.main()
