"""Offscreen scale checks for the episode picker.

Covers 1/20/100/500/2000 rows, all-disabled batches, duplicate titles, Chinese
text, missing duration, 0 bytes, filter switching, cross-batch refresh and
signal counts. Also grabs both target sizes in both themes.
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


def batch(count, disabled=(), title=None):
    rows = []
    for index in range(count):
        rows.append(EpisodeRow(
            uid=f"b{count}-{index}",
            number=index + 1,
            title=title or f"第 {index + 1} 集：中文标题与时长大小样例",
            duration_ms=None if index % 7 == 0 else 30000 + index * 1000,
            size_bytes=0 if index % 11 == 0 else (
                None if index % 5 == 0 else 1024 * 1024 * (index + 1)
            ),
            reason="不可下载" if index in disabled else "",
        ))
    return rows


def build(rows, checked=(), width=880, height=560):
    picker = EpisodePicker()
    picker.resize(width, height)
    picker.set_rows(rows, checked)
    picker.show()
    _APP.processEvents()
    return picker


class ScaleTests(unittest.TestCase):
    def test_five_scales_stay_virtualised(self):
        counts = []
        for total in (1, 20, 100, 500, 2000):
            started = time.perf_counter()
            picker = build(batch(total))
            elapsed = time.perf_counter() - started
            first, last = picker.view.visible_slice()
            counts.append(len(picker.view.findChildren(QWidget)))
            self.assertLess(elapsed, 5.0, f"{total} 行构建过慢：{elapsed:.2f}s")
            self.assertLess(last - first + 1, 40)
            self.assertEqual(picker.view.row_count(), total)
            self.assertFalse(picker.view.grab().isNull())
            picker.close()
            picker.deleteLater()
            _APP.processEvents()
        self.assertEqual(len(set(counts)), 1)
        self.assertLess(counts[0], 12)

    def test_2000_rows_scroll_to_end(self):
        picker = build(batch(2000), width=880, height=560)
        bar = picker.view.verticalScrollBar()
        bar.setValue(bar.maximum())
        _APP.processEvents()
        first, last = picker.view.visible_slice()
        self.assertEqual(last, 1999)
        self.assertGreater(first, 1900)
        picker.view.set_current(1999)
        self.assertEqual(picker.view.current_row().uid, "b2000-1999")
        self.assertFalse(picker.view.grab().isNull())

    def test_all_disabled_batch_selects_nothing(self):
        rows = batch(100, disabled=set(range(100)))
        picker = build(rows)
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.select_all_button.click()
        picker.invert_button.click()
        _APP.processEvents()
        self.assertEqual(seen, [])
        self.assertFalse(picker.clear_button.isEnabled())
        self.assertEqual(picker.checked_ids(), ())

    def test_duplicate_titles_resolve_by_number(self):
        rows = batch(100, title="完全相同的标题")
        picker = build(rows)
        picker.apply_range("57")
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), ("b100-56",))
        picker.view.set_current(56)
        self.assertEqual(picker.view.current_row().number, 57)

    def test_chinese_missing_duration_and_zero_bytes(self):
        rows = batch(100)
        picker = build(rows, [rows[0].uid, rows[5].uid])
        stats = picker.stats()
        self.assertEqual(stats.known_size_bytes, 0)
        self.assertEqual(stats.unknown_size, 1)
        self.assertIn("已知大小 0 B", picker.summary.text())
        self.assertIn("未知大小 1 项", picker.summary.text())
        self.assertFalse(picker.view.grab().isNull())

    def test_filter_switching_preserves_selection(self):
        rows = batch(500)
        checks = [row.uid for row in rows if row.number % 10 == 0]
        picker = build(rows, checks)
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.set_query("第 1 集")
        _APP.processEvents()
        filtered = picker.model().filtered_count()
        self.assertGreater(filtered, 0)
        self.assertLess(filtered, 500)
        self.assertIn("隐藏已选", picker.note.text())
        picker.set_query("不存在的内容")
        _APP.processEvents()
        self.assertEqual(picker.model().filtered_count(), 0)
        picker.set_query("")
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), tuple(checks))
        self.assertEqual(seen, [])

    def test_cross_batch_refresh_on_large_list(self):
        first = batch(500, disabled={3, 9})
        picker = build(first, [row.uid for row in first[100:150]])
        seen = []
        picker.selection_changed.connect(seen.append)
        second = first[100:] + batch(50)
        picker.set_rows(second, picker.checked_ids())
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), tuple(row.uid for row in first[100:150]))
        self.assertEqual(picker.view.row_count(), 450)
        self.assertEqual(seen, [])

    def test_bulk_signal_counts_on_500_rows(self):
        picker = build(batch(500))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.select_all_button.click()
        self.assertEqual(len(seen), 1)
        picker.invert_button.click()
        self.assertEqual(len(seen), 2)
        picker.clear_button.click()
        self.assertEqual(len(seen), 2)
        picker.apply_range("1-50")
        self.assertEqual(len(seen), 3)
        picker.apply_range("1-50")
        self.assertEqual(len(seen), 3)

    def test_both_sizes_and_themes_render(self):
        rows = batch(100, disabled={4, 8})
        for width, height in ((940, 620), (1200, 880)):
            for mode in ("light", "dark"):
                palette = theme_module.apply_theme(_APP, mode)
                picker = build(rows, [row.uid for row in rows[:6]], width, height)
                picker.refresh(palette)
                _APP.processEvents()
                image = picker.grab().toImage()
                self.assertFalse(image.isNull())
                self.assertEqual((image.width(), image.height()), (width, height))
                for index in range(min(10, picker.view.row_count())):
                    rect = picker.view.row_rect(index)
                    self.assertLessEqual(rect.right(), picker.view.viewport().width())
                picker.close()
                picker.deleteLater()
                _APP.processEvents()


if __name__ == "__main__":
    unittest.main()
