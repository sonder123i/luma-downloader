"""Offscreen widget checks: signals, keyboard, filtering and theming.

Everything runs on the offscreen platform; no window, account, network,
clipboard or notification is touched.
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.episode_picker import EpisodePicker, EpisodeRow  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


def make_rows(count=8, disabled=(), long_title_index=None):
    result = []
    for index in range(count):
        title = f"第 {index + 1} 集 中文标题"
        if long_title_index == index:
            title = "这是一个刻意写得很长的中文标题，用来检查纯文本省略与全文提示是否正常工作，" * 2
        result.append(EpisodeRow(
            uid=f"u{index}",
            number=index + 1,
            title=title,
            duration_ms=None if index % 4 == 1 else 60000 * (index + 1),
            size_bytes=None if index % 3 == 0 else 1024 * 1024 * (index + 1),
            reason="需要大会员" if index in disabled else "",
        ))
    return result


def make_picker(rows, checked=(), width=900, height=560):
    picker = EpisodePicker()
    picker.resize(width, height)
    picker.set_rows(rows, checked)
    picker.show()
    _APP.processEvents()
    return picker


class SignalTests(unittest.TestCase):
    def test_set_rows_emits_nothing(self):
        picker = make_picker(make_rows(5))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.set_rows(make_rows(6), ["u0"])
        picker.set_rows(make_rows(6), ["u0", "u1"])
        _APP.processEvents()
        self.assertEqual(seen, [])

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
        self.assertEqual(picker.checked_ids(), ())

    def test_keyboard_moves_then_toggles(self):
        picker = make_picker(make_rows(6))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Down)
        QTest.keyClick(picker.view, Qt.Key.Key_Down)
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(seen, [("u2",)])
        self.assertEqual(picker.view.current_index(), 2)

    def test_disabled_row_cannot_be_toggled(self):
        picker = make_picker(make_rows(5, disabled={1}))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.view.set_current(1)
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(seen, [])
        self.assertEqual(picker.checked_ids(), ())

    def test_mouse_click_toggles_clicked_row(self):
        picker = make_picker(make_rows(5))
        seen = []
        picker.selection_changed.connect(seen.append)
        rect = picker.view.row_rect(2)
        QTest.mouseClick(
            picker.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        _APP.processEvents()
        self.assertEqual(seen, [("u2",)])
        self.assertEqual(picker.view.current_index(), 2)

    def test_bulk_actions_emit_at_most_once(self):
        picker = make_picker(make_rows(6))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.select_all_button.click()
        picker.invert_button.click()
        picker.clear_button.click()
        picker.clear_button.click()  # already empty: no-op, no signal
        _APP.processEvents()
        self.assertEqual(len(seen), 2)
        self.assertEqual(picker.checked_ids(), ())

    def test_range_apply_emits_once_and_reports_invalid(self):
        picker = make_picker(make_rows(8))
        seen = []
        picker.selection_changed.connect(seen.append)
        self.assertTrue(picker.apply_range("1-3,5"))
        _APP.processEvents()
        self.assertEqual(seen, [("u0", "u1", "u2", "u4")])
        self.assertTrue(picker.apply_range("1-3,5"))  # nothing new: valid no-op
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertFalse(picker.apply_range("5-2"))
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertTrue(picker.message.isVisible())
        self.assertEqual(picker.message.property("state"), "error")
        self.assertIn("倒序", picker.message.text())
        self.assertEqual(picker.checked_ids(), ("u0", "u1", "u2", "u4"))


class FilterTests(unittest.TestCase):
    def test_filtered_select_all_keeps_hidden_checks(self):
        picker = make_picker(make_rows(6), ["u0", "u1"])
        picker.set_query("第 5 集")
        _APP.processEvents()
        self.assertEqual(picker.model().filtered_count(), 1)
        self.assertIn("隐藏已选 2 项", picker.note.text())
        picker.select_all_button.click()
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ("u0", "u1", "u4"))
        self.assertIn("隐藏已选 2 项", picker.note.text())

    def test_clearing_filter_restores_all_rows(self):
        picker = make_picker(make_rows(10))
        picker.set_query("第 1 集")
        _APP.processEvents()
        self.assertLess(picker.model().filtered_count(), 10)
        picker.set_query("")
        _APP.processEvents()
        self.assertEqual(picker.model().filtered_count(), 10)
        self.assertEqual(picker.view.row_count(), 10)

    def test_range_respects_filter(self):
        picker = make_picker(make_rows(6))
        picker.set_query("第 3 集")
        _APP.processEvents()
        picker.apply_range("1-6")
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ("u2",))


class DisplayTests(unittest.TestCase):
    def test_status_counts_and_sizes(self):
        rows = [
            EpisodeRow("a", 1, "零字节", duration_ms=1000, size_bytes=0),
            EpisodeRow("b", 2, "未知", duration_ms=None, size_bytes=None),
            EpisodeRow("c", 3, "正常", duration_ms=61000, size_bytes=1024 * 1024),
        ]
        picker = make_picker(rows, ["a", "b", "c"])
        self.assertEqual(picker.checked_ids(), ("a", "b", "c"))
        self.assertIn("已选 3 / 共 3 项", picker.summary.text())
        self.assertIn("已知大小 1.0 MB", picker.summary.text())
        self.assertIn("未知大小 1 项", picker.summary.text())
        self.assertIn("可下载 3 项", picker.summary.text())

    def test_empty_batch_shows_zero_and_disables_actions(self):
        picker = make_picker([])
        self.assertEqual(picker.summary.text(), "已选 0 / 共 0 项 · 可下载 0 项 · 已知大小 0 B · 未知大小 0 项")
        self.assertFalse(picker.apply_range_button.isEnabled())
        self.assertFalse(picker.clear_button.isEnabled())
        self.assertEqual(picker.view.visible_slice(), (0, -1))
        self.assertFalse(picker.view.grab().isNull())

    def test_long_title_does_not_widen_rows(self):
        picker = make_picker(make_rows(4, long_title_index=1), width=940, height=620)
        viewport = picker.view.viewport().rect()
        for index in range(picker.view.row_count()):
            rect = picker.view.row_rect(index)
            self.assertLessEqual(rect.right(), viewport.width())
        self.assertFalse(picker.view.grab().isNull())

    def test_disabled_reason_stays_in_model_and_row_is_skipped(self):
        picker = make_picker(make_rows(4, disabled={2}))
        row = picker.model().rows()[2]
        self.assertEqual(row.reason, "需要大会员")
        picker.view.set_current(2)
        picker.view.setFocus()
        QTest.keyClick(picker.view, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ())

    def test_theme_switch_repaints(self):
        picker = make_picker(make_rows(6), ["u0"], width=940, height=620)
        light = picker.view.grab().toImage()
        dark_palette = theme_module.palette_for("dark")
        picker.refresh(dark_palette)
        _APP.processEvents()
        dark = picker.view.grab().toImage()
        self.assertEqual(light.size(), dark.size())
        self.assertNotEqual(light.pixelColor(2, 2).name(), dark.pixelColor(2, 2).name())


class RefreshTests(unittest.TestCase):
    def test_recross_batch_with_old_checks(self):
        picker = make_picker(make_rows(3), ["u0", "u2"])
        seen = []
        picker.selection_changed.connect(seen.append)
        batch = [
            EpisodeRow("u2", 1, "新批次保留"),
            EpisodeRow("u5", 2, "新批次新增"),
        ]
        picker.set_rows(batch, picker.checked_ids())
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ("u2",))
        self.assertEqual(seen, [])
        self.assertEqual(picker.view.row_count(), 2)

    def test_duplicate_uid_reports_and_keeps_old_state(self):
        picker = make_picker(make_rows(3), ["u1"])
        with self.assertRaises(ValueError):
            picker.set_rows([
                EpisodeRow("dup", 1, "甲"),
                EpisodeRow("dup", 2, "乙"),
            ])
        self.assertEqual(picker.checked_ids(), ("u1",))
        self.assertEqual(picker.view.row_count(), 3)

    def test_rebinding_same_rows_clears_without_signal(self):
        picker = make_picker(make_rows(3), ["u0"])
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.set_rows(make_rows(3))
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ())
        self.assertEqual(seen, [])

    def test_row_widget_count_is_constant(self):
        counts = []
        for total in (1, 20, 100, 500, 2000):
            picker = make_picker(make_rows(total), width=880, height=560)
            counts.append(len(picker.view.findChildren(QWidget)))
            self.assertLess(picker.view.visible_slice()[1] - picker.view.visible_slice()[0], 40)
            picker.close()
            picker.deleteLater()
            _APP.processEvents()
        self.assertEqual(len(set(counts)), 1)
        self.assertLess(counts[0], 12)


if __name__ == "__main__":
    unittest.main()
