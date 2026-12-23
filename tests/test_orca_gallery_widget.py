"""Offscreen widget checks: signals, thumbnail safety, input and theming.

Every test runs with QT_QPA_PLATFORM=offscreen. No network, account, tray,
notification, clipboard, real media directory or visible window is touched.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QImage, QMouseEvent, QPainter, QPixmap,
)
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.gallery_picker import (  # noqa: E402
    GalleryPicker,
    GalleryRow,
    letterbox_rect,
)
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

_APP = None
KINDS = ("image", "live", "video", "audio")


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


def make_rows(count=8, disabled=(), long_title_index=None):
    rows = []
    for index in range(count):
        title = f"第 {index + 1} 项 · 中文标题"
        if long_title_index == index:
            title = "这是一个刻意写得很长的中文标题，用来检查纯文本省略与全文提示是否正常工作，" * 2
        rows.append(GalleryRow(
            uid=f"u{index}",
            number=index + 1,
            kind=KINDS[index % len(KINDS)],
            title=title,
            duration_ms=None if index % 4 == 1 else 60000 + index * 1000,
            size_bytes=None if index % 3 == 0 else 1024 * 1024 * (index + 1),
            reason="已入队" if index in disabled else "",
        ))
    return rows


def make_picker(rows, checked=(), revision=1, width=900, height=620):
    picker = GalleryPicker()
    picker.resize(width, height)
    picker.set_rows(rows, checked, revision=revision)
    picker.show()
    _APP.processEvents()
    return picker


def tint(width=48, height=32, color=0xff336699):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


class SignalTests(unittest.TestCase):
    def test_set_rows_emits_no_selection(self):
        picker = make_picker(make_rows(5))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.set_rows(make_rows(6), ["u0"], revision=1)
        picker.set_rows(make_rows(6), ["u0", "u1"], revision=2)
        _APP.processEvents()
        self.assertEqual(seen, [])

    def test_programmatic_clear_emits_no_signals_and_drops_images(self):
        picker = make_picker(make_rows(5), ["u0"])
        selection_seen = []
        requests = []
        picker.selection_changed.connect(selection_seen.append)
        picker.visible_requested.connect(lambda rev, uids: requests.append((rev, uids)))
        picker.set_thumbnail("u0", 1, tint())
        picker.clear()
        _APP.processEvents()
        self.assertEqual(selection_seen, [])
        self.assertEqual(picker.checked_ids(), ())
        self.assertEqual(picker.cached_thumbnails(), ())
        self.assertEqual(picker.view.row_count(), 0)

    def test_space_toggles_once_per_press(self):
        picker = make_picker(make_rows(5))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(seen, [("u0",)])
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(seen, [("u0",), ()])

    def test_bulk_actions_emit_at_most_once(self):
        picker = make_picker(make_rows(6))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.select_all_button.click()
        picker.invert_button.click()
        picker.clear_button.click()
        picker.clear_button.click()  # no-op
        _APP.processEvents()
        self.assertEqual(len(seen), 2)
        self.assertEqual(picker.checked_ids(), ())

    def test_filter_changes_do_not_emit_selection(self):
        picker = make_picker(make_rows(8), ["u0", "u1"])
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.set_query("第 5 项")
        picker.set_kind("video")
        picker.set_hide_selected(True)
        picker.set_hide_selected(False)
        _APP.processEvents()
        self.assertEqual(seen, [])
        self.assertEqual(picker.checked_ids(), ("u0", "u1"))


class InputTests(unittest.TestCase):
    def test_arrows_move_and_space_toggles_current(self):
        picker = make_picker(make_rows(12))
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Right)
        QTest.keyClick(picker.view, Qt.Key.Key_Down)
        target = picker.view.current_index()
        self.assertEqual(target, picker.view._columns + 1)
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), (f"u{target}",))

    def test_enter_previews_but_does_not_submit_dialog(self):
        dialog = QDialog()
        layout = QVBoxLayout(dialog)
        button = QPushButton("确定")
        button.setDefault(True)
        layout.addWidget(button)
        picker = GalleryPicker(dialog)
        picker.resize(880, 560)
        layout.addWidget(picker)
        picker.set_rows(make_rows(4), revision=3)
        dialog.show()
        _APP.processEvents()
        seen = []
        picker.preview_requested.connect(lambda uid, rev: seen.append((uid, rev)))
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Return)
        _APP.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(seen, [("u0", 3)])
        dialog.close()
        dialog.deleteLater()
        _APP.processEvents()

    def test_zoom_click_previews_without_selecting(self):
        picker = make_picker(make_rows(4))
        seen_sel = []
        seen_preview = []
        picker.selection_changed.connect(seen_sel.append)
        picker.preview_requested.connect(lambda uid, rev: seen_preview.append((uid, rev)))
        thumb = picker.view._thumb_rect(picker.view.row_rect(1))
        point = picker.view._zoom_rect(thumb).center()
        QTest.mouseClick(picker.view.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)
        _APP.processEvents()
        self.assertEqual(seen_preview, [("u1", 1)])
        self.assertEqual(seen_sel, [])
        self.assertEqual(picker.checked_ids(), ())

    def test_checkbox_click_toggles_once(self):
        picker = make_picker(make_rows(4))
        seen_sel = []
        seen_preview = []
        picker.selection_changed.connect(seen_sel.append)
        picker.preview_requested.connect(lambda uid, rev: seen_preview.append((uid, rev)))
        point = picker.view._select_rect(picker.view.row_rect(2)).center()
        QTest.mouseClick(picker.view.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)
        _APP.processEvents()
        self.assertEqual(seen_sel, [("u2",)])
        self.assertEqual(seen_preview, [])
        self.assertEqual(picker.checked_ids(), ("u2",))

    def test_double_click_previews_without_selecting(self):
        picker = make_picker(make_rows(4))
        seen_sel = []
        seen_preview = []
        picker.selection_changed.connect(seen_sel.append)
        picker.preview_requested.connect(lambda uid, rev: seen_preview.append((uid, rev)))
        cell = picker.view.row_rect(1)
        point = cell.center()
        # Body click must not change the check state; only double click previews.
        QTest.mouseClick(picker.view.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, point)
        QTest.mouseDClick(picker.view.viewport(), Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier, point)
        _APP.processEvents()
        self.assertEqual(seen_preview, [("u1", 1)])
        self.assertEqual(seen_sel, [])
        self.assertEqual(picker.checked_ids(), ())

    def test_enqueued_row_cannot_be_selected_but_can_preview(self):
        picker = make_picker(make_rows(4, disabled={1}))
        seen_sel = []
        seen_preview = []
        picker.selection_changed.connect(seen_sel.append)
        picker.preview_requested.connect(lambda uid, rev: seen_preview.append((uid, rev)))
        picker.view.set_current(1)
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        QTest.keyClick(picker.view, Qt.Key.Key_Return)
        _APP.processEvents()
        self.assertEqual(seen_sel, [])
        self.assertEqual(seen_preview, [("u1", 1)])
        point = picker.view.row_rect(1).center()
        event = QMouseEvent(
            QEvent.Type.MouseMove, QPointF(point), Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        )
        picker.view.mouseMoveEvent(event)
        self.assertIn("禁选原因：已入队", picker.view.viewport().toolTip())

    def test_preview_failure_still_selectable(self):
        picker = make_picker(make_rows(3))
        picker.preview_requested.emit("u2", 1)  # controller reports failure later
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.view.set_current(2)
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(seen, [("u2",)])
        self.assertEqual(picker.checked_ids(), ("u2",))


class ThumbnailTests(unittest.TestCase):
    def test_visible_request_deduplicates_and_skips_audio(self):
        rows = make_rows(12)
        picker = make_picker(rows)
        requests = []
        picker.visible_requested.connect(lambda rev, uids: requests.append((rev, uids)))
        before = list(requests)
        _APP.processEvents()
        _APP.processEvents()
        self.assertEqual(requests, before)
        requested = set()
        for _rev, uids in requests + before:
            requested.update(uids)
        audio_uids = {row.uid for row in rows if row.kind == "audio"}
        self.assertFalse(requested & audio_uids)
        all_uids = [uid for _rev, uids in requests + before for uid in uids]
        self.assertEqual(len(all_uids), len(set(all_uids)))

    def test_set_thumbnail_guards_revision_and_unknown_uid(self):
        picker = make_picker(make_rows(4))
        image = tint()
        self.assertFalse(picker.set_thumbnail("u0", 0, image))
        self.assertFalse(picker.set_thumbnail("missing", 1, image))
        self.assertFalse(picker.set_thumbnail("u0", 1, "not an image"))
        self.assertTrue(picker.set_thumbnail("u0", 1, image))
        self.assertEqual(picker.thumbnail_state("u0"), "ready")
        self.assertIs(picker.view.image("u0"), image)

    def test_empty_image_shows_failed_and_is_not_retried(self):
        picker = make_picker(make_rows(400))
        requests = []
        picker.visible_requested.connect(lambda rev, uids: requests.append((rev, uids)))
        self.assertTrue(picker.set_thumbnail("u0", 1, QImage()))
        self.assertEqual(picker.thumbnail_state("u0"), "failed")
        after_fail = len(requests)
        bar = picker.view.verticalScrollBar()
        bar.setValue(bar.maximum())
        _APP.processEvents()
        bar.setValue(0)
        _APP.processEvents()
        later = {uid for _rev, uids in requests[after_fail:] for uid in uids}
        self.assertNotIn("u0", later)
        self.assertEqual(picker.thumbnail_state("u0"), "failed")

    def test_late_image_after_reorder_stays_on_its_uid(self):
        rows = make_rows(6)
        picker = make_picker(rows)
        red = tint(40, 40, 0xffff0000)
        blue = tint(40, 20, 0xff0000ff)
        picker.set_thumbnail("u0", 1, red)
        picker.set_thumbnail("u1", 1, blue)
        reordered = [rows[1], rows[0]] + rows[2:]
        picker.set_rows(reordered, revision=1)
        _APP.processEvents()
        self.assertIs(picker.view.image("u0"), red)
        self.assertIs(picker.view.image("u1"), blue)
        self.assertEqual(picker.view.row_count(), 6)
        self.assertEqual(picker.view.current_row().uid, "u1")

    def test_revision_change_clears_images_pending_and_rerequests(self):
        picker = make_picker(make_rows(5))
        requests = []
        picker.visible_requested.connect(lambda rev, uids: requests.append((rev, uids)))
        picker.set_thumbnail("u0", 1, tint())
        self.assertEqual(picker.cached_thumbnails(), ("u0",))
        picker.set_rows(make_rows(5), revision=2)
        _APP.processEvents()
        self.assertEqual(picker.cached_thumbnails(), ())
        self.assertIsNone(picker.view.image("u0"))
        self.assertEqual(picker.thumbnail_state("u0"), "loading")  # new batch request
        self.assertFalse(picker.set_thumbnail("u0", 1, tint()))
        self.assertTrue(any(rev == 2 for rev, _uids in requests))
        before_change = next(index for index, (rev, _uids) in enumerate(requests)
                             if rev == 2)
        self.assertTrue(all(rev != 1 for rev, _uids in requests[before_change:]))

    def test_letterbox_preserves_aspect_ratio(self):
        image = tint(160, 40)
        area = letterbox_rect(image, QRectF(0, 0, 100, 100))
        self.assertAlmostEqual(area.width() / area.height(), 4.0, places=5)
        self.assertLessEqual(area.width(), 100)
        self.assertLessEqual(area.height(), 100)


class DisplayTests(unittest.TestCase):
    def test_summary_counts_each_kind_and_sizes(self):
        rows = [
            GalleryRow("a", 1, "image", "零字节", size_bytes=0),
            GalleryRow("b", 2, "live", "未知", size_bytes=None),
            GalleryRow("c", 3, "video", "正常", size_bytes=1024 * 1024,
                       duration_ms=61000),
            GalleryRow("d", 4, "audio", "音频", size_bytes=4096),
        ]
        picker = make_picker(rows, ["a", "b", "c", "d"])
        self.assertEqual(
            picker.summary.text(),
            "图片 1 · 视频 1 · 实况 1 · 音频 1 · 已知大小 1.0 MB · 未知大小 1 项",
        )
        zero_picker = make_picker(rows[:1], ["a"])
        self.assertIn("已知大小 0 B", zero_picker.summary.text())

    def test_hide_selected_updates_note_without_losing_checks(self):
        picker = make_picker(make_rows(8), ["u0", "u1"])
        picker.set_hide_selected(True)
        _APP.processEvents()
        self.assertIn("隐藏已选 2 项", picker.note.text())
        self.assertEqual(picker.view.row_count(), 6)
        picker.set_hide_selected(False)
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ("u0", "u1"))

    def test_long_title_tooltip_keeps_full_text(self):
        picker = make_picker(make_rows(4, long_title_index=1), width=940, height=620)
        row = picker.model().rows()[1]
        picker.view._hover = 1
        point = picker.view.row_rect(1).center()
        event = QMouseEvent(
            QEvent.Type.MouseMove, QPointF(point), Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        )
        picker.view.mouseMoveEvent(event)
        self.assertIn(row.title[:12], picker.view.viewport().toolTip())

    def test_theme_switch_and_both_sizes_render(self):
        rows = make_rows(60, disabled={4, 8})
        for width, height in ((940, 620), (1200, 880)):
            for mode in ("light", "dark"):
                palette = theme_module.apply_theme(_APP, mode)
                picker = make_picker(rows, ["u0", "u1"], width=width, height=height)
                picker.refresh(palette)
                _APP.processEvents()
                image = picker.grab().toImage()
                self.assertFalse(image.isNull())
                self.assertEqual((image.width(), image.height()), (width, height))
                picker.close()
                picker.deleteLater()
                _APP.processEvents()

    def test_theme_change_repaints_view(self):
        picker = make_picker(make_rows(4), ["u0"], width=940, height=620)
        light = picker.view.grab().toImage()
        picker.refresh(theme_module.palette_for("dark"))
        _APP.processEvents()
        dark = picker.view.grab().toImage()
        self.assertEqual(light.size(), dark.size())
        self.assertNotEqual(light.pixelColor(2, 2).name(), dark.pixelColor(2, 2).name())

    def test_150_percent_render_uses_scaled_pixmap(self):
        picker = make_picker(make_rows(4), width=940, height=620)
        pixmap = QPixmap(940 * 3 // 2, 620 * 3 // 2)
        pixmap.fill(Qt.GlobalColor.white)
        painter = QPainter(pixmap)
        painter.scale(1.5, 1.5)
        picker.render(painter, QPoint(0, 0))
        painter.end()
        self.assertEqual((pixmap.width(), pixmap.height()), (1410, 930))
        self.assertFalse(pixmap.isNull())

    def test_no_per_row_widgets_on_small_batches(self):
        counts = []
        for total in (1, 20, 100):
            picker = make_picker(make_rows(total), width=880, height=560)
            counts.append(len(picker.view.findChildren(QWidget)))
            picker.close()
            picker.deleteLater()
            _APP.processEvents()
        self.assertEqual(len(set(counts)), 1)
        self.assertLess(counts[0], 12)


if __name__ == "__main__":
    unittest.main()
