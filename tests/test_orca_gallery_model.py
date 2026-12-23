"""Qt-free checks for gallery selection rules, filters and per-kind totals."""

from __future__ import annotations

import sys
import unittest
from dataclasses import FrozenInstanceError, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader.ui.gallery_picker import GalleryRow as ExportedRow  # noqa: E402
from link_downloader.ui.gallery_picker_model import (  # noqa: E402
    GalleryRow,
    GallerySelection,
    normalize_rows,
)


def rows(count=8, **values):
    kinds = ("image", "live", "video", "audio")
    return [
        GalleryRow(
            uid=f"u{index}",
            number=index + 1,
            kind=kinds[index % len(kinds)],
            title=f"第 {index + 1} 项",
            **values,
        )
        for index in range(count)
    ]


class GalleryRowTests(unittest.TestCase):
    def test_interface_export_matches_and_field_order(self):
        self.assertIs(ExportedRow, GalleryRow)
        self.assertEqual(
            [field.name for field in fields(GalleryRow)],
            ["uid", "number", "kind", "title", "duration_ms", "size_bytes", "reason"],
        )

    def test_defaults_and_immutability(self):
        row = GalleryRow("uid", 1, "image", "标题")
        self.assertIsNone(row.duration_ms)
        self.assertIsNone(row.size_bytes)
        self.assertEqual(row.reason, "")
        self.assertTrue(row.selectable)
        with self.assertRaises(FrozenInstanceError):
            row.kind = "video"

    def test_reason_disables_row(self):
        self.assertFalse(GalleryRow("a", 1, "image", "t", reason="已入队").selectable)
        self.assertFalse(GalleryRow("a", 1, "image", "t", reason="   ").selectable)
        self.assertTrue(GalleryRow("a", 1, "image", "t", reason="").selectable)


class ValidationTests(unittest.TestCase):
    def test_duplicate_uid_rejected(self):
        with self.assertRaises(ValueError) as caught:
            normalize_rows([
                GalleryRow("same", 1, "image", "甲"),
                GalleryRow("same", 2, "live", "乙"),
            ])
        self.assertIn("uid 重复", str(caught.exception))
        self.assertIn("same", str(caught.exception))

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            normalize_rows([GalleryRow("a", 1, "gif", "t")])

    def test_empty_uid_and_non_row_rejected(self):
        with self.assertRaises(ValueError):
            normalize_rows([GalleryRow("", 1, "image", "t")])
        with self.assertRaises(TypeError):
            normalize_rows([{"uid": "a", "number": 1, "kind": "image", "title": "t"}])

    def test_invalid_number_rejected(self):
        with self.assertRaises(ValueError):
            normalize_rows([GalleryRow("a", True, "image", "t")])

    def test_none_rows_is_empty(self):
        self.assertEqual(normalize_rows(None), ())

    def test_failed_set_rows_keeps_previous_state(self):
        selection = GallerySelection(rows(3), ["u1"])
        with self.assertRaises(ValueError):
            selection.set_rows([GalleryRow("dup", 1, "image", "a"),
                                GalleryRow("dup", 2, "video", "b")])
        self.assertEqual(selection.checked_ids(), ("u1",))
        self.assertEqual(len(selection.rows()), 3)

    def test_checked_must_not_be_string(self):
        with self.assertRaises(TypeError):
            GallerySelection(rows(1), "u0")


class SelectionTests(unittest.TestCase):
    def test_initial_checked_filters_unknown_and_disabled(self):
        batch = [
            GalleryRow("a", 1, "image", "甲"),
            GalleryRow("b", 2, "live", "乙", reason="地区限制"),
            GalleryRow("c", 3, "video", "丙"),
        ]
        selection = GallerySelection(batch, ["c", "b", "missing", "a"])
        self.assertEqual(selection.checked_ids(), ("a", "c"))

    def test_checked_order_follows_batch_not_click_order(self):
        selection = GallerySelection(rows(4))
        selection.toggle("u3")
        selection.toggle("u1")
        self.assertEqual(selection.checked_ids(), ("u1", "u3"))

    def test_image_and_live_same_title_number_are_independent(self):
        batch = [
            GalleryRow("img", 1, "image", "同名同序号"),
            GalleryRow("live", 1, "live", "同名同序号"),
        ]
        selection = GallerySelection(batch)
        self.assertTrue(selection.toggle("live"))
        self.assertEqual(selection.checked_ids(), ("live",))
        self.assertFalse(selection.is_checked("img"))

    def test_disabled_toggle_is_ignored(self):
        selection = GallerySelection(
            [GalleryRow("a", 1, "video", "t", reason="已入队")]
        )
        self.assertFalse(selection.toggle("a"))
        self.assertEqual(selection.checked_ids(), ())

    def test_clear_removes_hidden_selection_too(self):
        selection = GallerySelection(rows(4), ["u0", "u1"])
        selection.set_query("第 4 项")
        self.assertEqual(selection.stats().hidden_selected, 2)
        self.assertTrue(selection.clear())
        self.assertEqual(selection.checked_ids(), ())
        self.assertFalse(selection.clear())

    def test_set_rows_without_checked_clears(self):
        selection = GallerySelection(rows(3), ["u0", "u2"])
        selection.set_rows(rows(3))
        self.assertEqual(selection.checked_ids(), ())


class FilterTests(unittest.TestCase):
    def test_kind_filter(self):
        selection = GallerySelection(rows(8))
        self.assertTrue(selection.set_kind("audio"))
        self.assertEqual(
            [row.uid for row in selection.filtered_rows()], ["u3", "u7"]
        )
        self.assertFalse(selection.set_kind("audio"))
        selection.set_kind("all")
        self.assertEqual(selection.filtered_count(), 8)

    def test_search_is_casefolded_plain(self):
        batch = rows(2)
        batch[1] = GalleryRow("b", 2, "video", "DEMO CLIP")
        selection = GallerySelection(batch)
        self.assertTrue(selection.set_query("  demo   clip "))
        self.assertEqual([row.uid for row in selection.filtered_rows()], ["b"])
        self.assertFalse(selection.set_query("demo clip"))

    def test_select_all_only_affects_filter_and_skips_disabled(self):
        batch = [
            GalleryRow("a", 1, "image", "花絮 一"),
            GalleryRow("b", 2, "live", "花絮 二", reason="需要登录"),
            GalleryRow("c", 3, "video", "正片"),
        ]
        selection = GallerySelection(batch, ["c"])
        selection.set_query("花絮")
        self.assertTrue(selection.select_all_filtered())
        self.assertEqual(selection.checked_ids(), ("a", "c"))
        self.assertFalse(selection.select_all_filtered())

    def test_invert_stays_inside_filter(self):
        selection = GallerySelection(rows(4), ["u0", "u3"])
        selection.set_query("第 1 项")
        self.assertTrue(selection.invert_filtered())
        self.assertEqual(selection.checked_ids(), ("u3",))

    def test_hide_selected_keeps_selection_and_counts_it(self):
        selection = GallerySelection(rows(6), ["u0", "u1"])
        self.assertTrue(selection.set_hide_selected(True))
        self.assertEqual(selection.filtered_count(), 4)
        stats = selection.stats()
        self.assertEqual(stats.selected, 2)
        self.assertEqual(stats.hidden_selected, 2)
        selection.set_hide_selected(False)
        self.assertEqual(selection.filtered_count(), 6)
        self.assertEqual(selection.checked_ids(), ("u0", "u1"))

    def test_hidden_selected_can_be_inverted_back(self):
        selection = GallerySelection(rows(4), ["u0"])
        selection.set_hide_selected(True)
        self.assertEqual(selection.filtered_count(), 3)
        selection.invert_filtered()
        self.assertEqual(selection.checked_ids(), ("u0", "u1", "u2", "u3"))


class StatsTests(unittest.TestCase):
    def test_per_kind_counts_known_zero_and_unknown_sizes(self):
        batch = [
            GalleryRow("a", 1, "image", "零字节", size_bytes=0),
            GalleryRow("b", 2, "live", "未知", size_bytes=None),
            GalleryRow("c", 3, "video", "正常", size_bytes=1024 * 1024),
            GalleryRow("d", 4, "audio", "音频", size_bytes=4096),
            GalleryRow("e", 5, "image", "禁选", size_bytes=99, reason="nope"),
        ]
        selection = GallerySelection(batch, ["a", "b", "c", "d", "e"])
        stats = selection.stats()
        self.assertEqual(stats.selected, 4)
        self.assertEqual(stats.selected_image, 1)
        self.assertEqual(stats.selected_live, 1)
        self.assertEqual(stats.selected_video, 1)
        self.assertEqual(stats.selected_audio, 1)
        self.assertEqual(stats.known_size_bytes, 1024 * 1024 + 4096)
        self.assertEqual(stats.unknown_size, 1)
        self.assertEqual(stats.selectable, 4)
        self.assertEqual(stats.total, 5)

    def test_zero_byte_is_known_not_unknown(self):
        selection = GallerySelection([GalleryRow("a", 1, "image", "t", size_bytes=0)], ["a"])
        stats = selection.stats()
        self.assertEqual(stats.known_size_bytes, 0)
        self.assertEqual(stats.unknown_size, 0)


class RefreshTests(unittest.TestCase):
    def test_refresh_keeps_surviving_uids_only(self):
        first = GallerySelection(rows(3), ["u0", "u1", "u2"])
        second = [
            GalleryRow("u1", 4, "image", "保留"),
            GalleryRow("u2", 5, "live", "禁选", reason="已下架"),
            GalleryRow("u9", 6, "video", "新增"),
        ]
        first.set_rows(second, first.checked_ids())
        self.assertEqual(first.checked_ids(), ("u1",))

    def test_kind_filter_survives_rebatch(self):
        selection = GallerySelection(rows(3))
        selection.set_kind("video")
        selection.set_rows(rows(4), ["u2"])
        self.assertEqual(selection.filtered_count(), 1)
        self.assertEqual(selection.checked_ids(), ("u2",))


if __name__ == "__main__":
    unittest.main()
