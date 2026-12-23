"""Qt-free checks for the episode picker selection rules.

Identity, filtering, range parsing and cross-batch refresh are covered here so
the widget tests can stay focused on painting and signals.
"""

from __future__ import annotations

import sys
import unittest
from dataclasses import FrozenInstanceError, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader.ui.episode_picker import EpisodeRow as ExportedRow  # noqa: E402
from link_downloader.ui.episode_picker_model import (  # noqa: E402
    EpisodeRow,
    EpisodeSelection,
    normalize_rows,
    parse_number_ranges,
)


def rows(count=8, **values):
    return [
        EpisodeRow(uid=f"u{index}", number=index + 1, title=f"第 {index + 1} 集", **values)
        for index in range(count)
    ]


class EpisodeRowTests(unittest.TestCase):
    def test_interface_export_matches(self):
        self.assertIs(ExportedRow, EpisodeRow)
        self.assertEqual(
            [field.name for field in fields(EpisodeRow)],
            ["uid", "number", "title", "duration_ms", "size_bytes", "reason"],
        )

    def test_defaults_and_immutability(self):
        row = EpisodeRow("uid", 1, "标题")
        self.assertIsNone(row.duration_ms)
        self.assertIsNone(row.size_bytes)
        self.assertEqual(row.reason, "")
        self.assertTrue(row.selectable)
        with self.assertRaises(FrozenInstanceError):
            row.title = "改不了"

    def test_reason_disables_row(self):
        self.assertFalse(EpisodeRow("u", 1, "t", reason="需要大会员").selectable)
        self.assertFalse(EpisodeRow("u", 1, "t", reason="   ").selectable)
        self.assertTrue(EpisodeRow("u", 1, "t", reason="").selectable)


class ValidationTests(unittest.TestCase):
    def test_duplicate_uid_rejected(self):
        with self.assertRaises(ValueError) as caught:
            normalize_rows([EpisodeRow("same", 1, "甲"), EpisodeRow("same", 2, "乙")])
        self.assertIn("uid 重复", str(caught.exception))
        self.assertIn("same", str(caught.exception))

    def test_empty_uid_rejected(self):
        with self.assertRaises(ValueError):
            normalize_rows([EpisodeRow("", 1, "t")])

    def test_non_row_rejected(self):
        with self.assertRaises(TypeError):
            normalize_rows([{"uid": "u", "number": 1, "title": "t"}])

    def test_checked_must_not_be_a_string(self):
        with self.assertRaises(TypeError):
            EpisodeSelection(rows(1), "u0")

    def test_failed_set_rows_keeps_previous_state(self):
        selection = EpisodeSelection(rows(3), ["u1"])
        with self.assertRaises(ValueError):
            selection.set_rows([EpisodeRow("dup", 1, "a"), EpisodeRow("dup", 2, "b")])
        self.assertEqual(selection.checked_ids(), ("u1",))
        self.assertEqual(len(selection.rows()), 3)


class SelectionTests(unittest.TestCase):
    def test_initial_checked_filters_unknown_and_disabled(self):
        batch = [
            EpisodeRow("a", 1, "甲"),
            EpisodeRow("b", 2, "乙", reason="地区限制"),
            EpisodeRow("c", 3, "丙"),
        ]
        selection = EpisodeSelection(batch, ["c", "b", "missing", "a"])
        self.assertEqual(selection.checked_ids(), ("a", "c"))
        self.assertEqual(selection.stats().selected, 2)

    def test_checked_order_follows_batch_not_click_order(self):
        selection = EpisodeSelection(rows(4))
        selection.toggle("u3")
        selection.toggle("u1")
        self.assertEqual(selection.checked_ids(), ("u1", "u3"))

    def test_duplicate_titles_are_independent(self):
        batch = [EpisodeRow("a", 1, "同名"), EpisodeRow("b", 2, "同名")]
        selection = EpisodeSelection(batch)
        self.assertTrue(selection.toggle("b"))
        self.assertEqual(selection.checked_ids(), ("b",))
        self.assertFalse(selection.is_checked("a"))

    def test_disabled_toggle_is_ignored(self):
        selection = EpisodeSelection([EpisodeRow("a", 1, "t", reason="禁止下载")])
        self.assertFalse(selection.toggle("a"))
        self.assertEqual(selection.checked_ids(), ())

    def test_clear_removes_hidden_selection_too(self):
        selection = EpisodeSelection(rows(4), ["u0", "u1"])
        selection.set_query("第 4 集")
        self.assertEqual(selection.stats().hidden_selected, 2)
        self.assertTrue(selection.clear())
        self.assertEqual(selection.checked_ids(), ())
        self.assertFalse(selection.clear())

    def test_set_rows_without_checked_clears(self):
        selection = EpisodeSelection(rows(3), ["u0", "u2"])
        selection.set_rows(rows(3))
        self.assertEqual(selection.checked_ids(), ())


class FilterTests(unittest.TestCase):
    def test_search_is_casefolded_and_plain(self):
        batch = [
            EpisodeRow("a", 1, "Demo Episode"),
            EpisodeRow("b", 2, "第二集"),
        ]
        selection = EpisodeSelection(batch)
        self.assertTrue(selection.set_query("  demo   EPISODE "))
        self.assertEqual([row.uid for row in selection.filtered_rows()], ["a"])
        self.assertFalse(selection.set_query("demo episode"))
        self.assertEqual(selection.filtered_count(), 1)

    def test_select_all_only_affects_filter_and_skips_disabled(self):
        batch = [
            EpisodeRow("a", 1, "花絮 一"),
            EpisodeRow("b", 2, "花絮 二", reason="需要登录"),
            EpisodeRow("c", 3, "正片"),
        ]
        selection = EpisodeSelection(batch, ["c"])
        selection.set_query("花絮")
        self.assertTrue(selection.select_all_filtered())
        self.assertEqual(selection.checked_ids(), ("a", "c"))
        self.assertFalse(selection.select_all_filtered())

    def test_invert_stays_inside_filter(self):
        batch = rows(4)
        selection = EpisodeSelection(batch, ["u0", "u3"])
        selection.set_query("第 1 集")
        self.assertTrue(selection.invert_filtered())
        self.assertEqual(selection.checked_ids(), ("u3",))
        self.assertEqual(selection.stats().filtered, 1)

    def test_hidden_selected_is_counted(self):
        selection = EpisodeSelection(rows(5), ["u0", "u1", "u2"])
        selection.set_query("第 4 集")
        stats = selection.stats()
        self.assertEqual(stats.selected, 3)
        self.assertEqual(stats.filtered, 1)
        self.assertEqual(stats.hidden_selected, 3)


class RangeTests(unittest.TestCase):
    def test_valid_ranges_expand(self):
        self.assertEqual(parse_number_ranges("1-3,5,8", 10), (1, 2, 3, 5, 8))
        self.assertEqual(parse_number_ranges(" 2 – 4 ，6 ", 10), (2, 3, 4, 6))
        self.assertEqual(parse_number_ranges("7,7", 7), (7,))

    def test_invalid_ranges_reject_wholesale(self):
        for text in ("", "0", "5-3", "1-", "-2", "a", "1,,2", "1-3,9"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_number_ranges(text, 8)

    def test_invalid_range_keeps_selection(self):
        selection = EpisodeSelection(rows(5), ["u0"])
        with self.assertRaises(ValueError):
            selection.select_numbers("4-2")
        self.assertEqual(selection.checked_ids(), ("u0",))

    def test_range_intersects_filter(self):
        batch = [
            EpisodeRow("a", 1, "正片 一"),
            EpisodeRow("b", 2, "花絮"),
            EpisodeRow("c", 3, "正片 三"),
        ]
        selection = EpisodeSelection(batch)
        selection.set_query("正片")
        self.assertEqual(selection.select_numbers("1-3"), 2)
        self.assertEqual(selection.checked_ids(), ("a", "c"))

    def test_range_skips_disabled_and_reports_added(self):
        batch = [
            EpisodeRow("a", 1, "甲"),
            EpisodeRow("b", 2, "乙", reason="付费"),
            EpisodeRow("c", 3, "丙"),
        ]
        selection = EpisodeSelection(batch)
        self.assertEqual(selection.select_numbers("1-3"), 2)
        self.assertEqual(selection.select_numbers("1-3"), 0)
        self.assertEqual(selection.checked_ids(), ("a", "c"))


class StatsTests(unittest.TestCase):
    def test_known_zero_and_unknown_sizes(self):
        batch = [
            EpisodeRow("a", 1, "零字节", size_bytes=0),
            EpisodeRow("b", 2, "未知", size_bytes=None),
            EpisodeRow("c", 3, "正常", size_bytes=1024 * 1024),
            EpisodeRow("d", 4, "禁选", size_bytes=4096, reason="nope"),
        ]
        selection = EpisodeSelection(batch, ["a", "b", "c", "d"])
        stats = selection.stats()
        self.assertEqual(stats.selected, 3)
        self.assertEqual(stats.known_size_bytes, 1024 * 1024)
        self.assertEqual(stats.unknown_size, 1)
        self.assertEqual(stats.selectable, 3)
        self.assertEqual(stats.total, 4)


class RefreshTests(unittest.TestCase):
    def test_refresh_keeps_surviving_uids_only(self):
        first = EpisodeSelection(rows(3), ["u0", "u1", "u2"])
        second = [
            EpisodeRow("u1", 4, "第二批次 一"),
            EpisodeRow("u2", 5, "第二批次 二", reason="已下架"),
            EpisodeRow("u9", 6, "第二批次 三"),
        ]
        first.set_rows(second, first.checked_ids())
        self.assertEqual(first.checked_ids(), ("u1",))

    def test_append_preserves_old_checks(self):
        selection = EpisodeSelection(rows(2), ["u0"])
        extended = rows(2) + [EpisodeRow("u5", 5, "追加的一集")]
        selection.set_rows(extended, selection.checked_ids())
        self.assertEqual(selection.checked_ids(), ("u0",))
        self.assertEqual(selection.stats().total, 3)

    def test_filter_survives_rebatch(self):
        selection = EpisodeSelection(rows(3))
        selection.set_query("第 2 集")
        selection.set_rows(rows(4), ["u1"])
        self.assertEqual(selection.filtered_count(), 1)
        self.assertEqual(selection.checked_ids(), ("u1",))


if __name__ == "__main__":
    unittest.main()
