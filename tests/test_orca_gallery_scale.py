"""Offscreen scale checks for the gallery picker (1/20/100/500/2000 items).

Samples are generated locally and are simulations, never real-site evidence.
Covers virtualisation, request deduplication, late-image protection, per-kind
filters, bulk signals and repeated-import memory stability.
"""

from __future__ import annotations

import os
import sys
import time
import tracemalloc
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.gallery_picker import GalleryPicker, GalleryRow  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

_APP = None
SITES = ("douyin", "kuaishou", "x", "instagram", "xiaohongshu")
SITE_KINDS = {
    "douyin": ("image", "live", "audio"),
    "kuaishou": ("image", "audio"),
    "x": ("image", "video"),
    "instagram": ("image", "video"),
    "xiaohongshu": ("image", "live"),
}


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


def site_rows(count):
    """Mixed-media simulation for the five named sites (local data only)."""
    rows = []
    for index in range(count):
        site = SITES[index % len(SITES)]
        kinds = SITE_KINDS[site]
        kind = kinds[index % len(kinds)]
        reason = ""
        if index and index % 31 == 0:
            reason = "已入队"
        rows.append(GalleryRow(
            uid=f"{site}-{index}",
            number=index + 1,
            kind=kind,
            title=f"[{site}] 第 {index + 1} 项 · 本地模拟图文标题",
            duration_ms=None if kind == "image" else 15000 + index * 100,
            size_bytes=0 if index % 11 == 0 else (
                None if index % 7 == 0 else 64 * 1024 * (index + 1)
            ),
            reason=reason,
        ))
    return rows


def tint(width=48, height=32, color=0xff5588cc):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(color)
    return image


def build(rows, checked=(), revision=1, width=940, height=620):
    picker = GalleryPicker()
    picker.resize(width, height)
    picker.set_rows(rows, checked, revision=revision)
    picker.show()
    _APP.processEvents()
    return picker


class ScaleTests(unittest.TestCase):
    def test_five_scales_stay_virtualised(self):
        widget_counts = []
        for total in (1, 20, 100, 500, 2000):
            started = time.perf_counter()
            picker = build(site_rows(total))
            elapsed = time.perf_counter() - started
            first, last = picker.view.visible_slice()
            widget_counts.append(len(picker.view.findChildren(QWidget)))
            self.assertLess(elapsed, 5.0, f"{total} 项构建过慢：{elapsed:.2f}s")
            self.assertLess(last - first + 1, 60, f"{total} 项可见卡片过多")
            self.assertEqual(picker.view.row_count(), total)
            self.assertEqual(picker.cached_thumbnails(), (), "构建时不得预解码图片")
            self.assertFalse(picker.view.grab().isNull())
            picker.close()
            picker.deleteLater()
            _APP.processEvents()
        self.assertEqual(len(set(widget_counts)), 1, "五档控件数应一致")
        self.assertLess(widget_counts[0], 12)

    def test_2000_rows_scroll_to_end_with_batched_requests(self):
        picker = build(site_rows(2000))
        requests = []
        picker.visible_requested.connect(lambda rev, uids: requests.append((rev, uids)))
        bar = picker.view.verticalScrollBar()
        started = time.perf_counter()
        bar.setValue(bar.maximum())
        _APP.processEvents()
        elapsed = time.perf_counter() - started
        first, last = picker.view.visible_slice()
        self.assertEqual(last, 1999)
        self.assertGreater(first, 1900)
        self.assertLess(elapsed, 5.0, f"滚到底过慢：{elapsed:.2f}s")
        total = sum(len(uids) for _rev, uids in requests)
        self.assertLess(total, 2000, "滚动不应逐项索取")
        all_uids = [uid for _rev, uids in requests for uid in uids]
        self.assertEqual(len(all_uids), len(set(all_uids)), "同一 revision 请求必须去重")
        picker.close()
        picker.deleteLater()
        _APP.processEvents()

    def test_no_predecode_before_delivery(self):
        picker = build(site_rows(2000))
        states = [
            picker.thumbnail_state(row.uid) for row in picker.model().rows()
        ]
        self.assertEqual(states.count("ready"), 0)
        self.assertEqual(states.count("failed"), 0)
        self.assertLess(states.count("loading"), 60)
        self.assertEqual(len(picker.cached_thumbnails()), 0)
        picker.close()
        picker.deleteLater()
        _APP.processEvents()

    def test_late_thumbnail_after_fast_scroll_is_keyed_by_uid(self):
        rows = site_rows(500)
        picker = build(rows)
        first_image = tint(40, 40, 0xffff0000)
        last_image = tint(40, 20, 0xff00ff00)
        picker.set_thumbnail(rows[0].uid, 1, first_image)
        bar = picker.view.verticalScrollBar()
        bar.setValue(bar.maximum())
        _APP.processEvents()
        self.assertFalse(picker.set_thumbnail(rows[0].uid, 0, tint()))
        self.assertTrue(picker.set_thumbnail(rows[-1].uid, 1, last_image))
        self.assertIs(picker.view.image(rows[0].uid), first_image)
        self.assertIs(picker.view.image(rows[-1].uid), last_image)
        self.assertEqual(picker.thumbnail_state(rows[-1].uid), "ready")

    def test_revision_change_drops_all_images_on_large_batch(self):
        rows = site_rows(500)
        picker = build(rows)
        for row in rows[:8]:
            picker.set_thumbnail(row.uid, 1, tint())
        self.assertGreater(len(picker.cached_thumbnails()), 0)
        picker.set_rows(rows, revision=2)
        _APP.processEvents()
        self.assertEqual(picker.cached_thumbnails(), ())
        self.assertFalse(picker.set_thumbnail(rows[0].uid, 1, tint()))
        self.assertTrue(picker.set_thumbnail(rows[0].uid, 2, tint()))
        self.assertEqual(picker.thumbnail_state(rows[0].uid), "ready")

    def test_duplicate_uid_reports_and_keeps_old_batch(self):
        rows = site_rows(10)
        picker = build(rows, ["douyin-0"])
        with self.assertRaises(ValueError):
            picker.set_rows([
                GalleryRow("dup", 1, "image", "甲"),
                GalleryRow("dup", 2, "live", "乙"),
            ], revision=2)
        self.assertEqual(picker.revision(), 1)
        self.assertEqual(picker.view.row_count(), 10)
        self.assertEqual(picker.checked_ids(), ("douyin-0",))

    def test_all_disabled_batch_selects_nothing(self):
        rows = site_rows(100)
        rows = [
            GalleryRow(row.uid, row.number, row.kind, row.title,
                       row.duration_ms, row.size_bytes, "已入队")
            for row in rows
        ]
        picker = build(rows)
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.select_all_button.click()
        picker.invert_button.click()
        _APP.processEvents()
        self.assertEqual(seen, [])
        self.assertEqual(picker.checked_ids(), ())
        self.assertFalse(picker.clear_button.isEnabled())


class BehaviourTests(unittest.TestCase):
    def test_five_site_kinds_are_filterable_and_independent(self):
        rows = site_rows(200)
        picker = build(rows)
        expected = {
            kind: sum(1 for row in rows if row.kind == kind)
            for kind in ("image", "video", "live", "audio")
        }
        for kind, count in expected.items():
            picker.set_kind(kind)
            _APP.processEvents()
            self.assertEqual(picker.view.row_count(), count, f"{kind} 筛选数")
            self.assertEqual(picker.model().filtered_count(), count)
        picker.set_kind("all")
        picker.set_query("douyin")
        _APP.processEvents()
        douyin = [row for row in rows if row.uid.startswith("douyin-")]
        self.assertEqual(picker.view.row_count(), len(douyin))
        self.assertEqual(picker.checked_ids(), ())

    def test_filter_switching_preserves_selection_on_500(self):
        rows = site_rows(500)
        checks = [row.uid for row in rows if row.number % 20 == 0 and row.selectable]
        picker = build(rows, checks)
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.set_query("instagram")
        _APP.processEvents()
        self.assertIn("隐藏已选", picker.note.text())
        picker.set_query("不存在")
        _APP.processEvents()
        self.assertEqual(picker.view.row_count(), 0)
        picker.set_query("")
        _APP.processEvents()
        self.assertEqual(picker.checked_ids(), tuple(checks))
        self.assertEqual(seen, [])

    def test_bulk_signal_counts_on_500(self):
        picker = build(site_rows(500))
        seen = []
        picker.selection_changed.connect(seen.append)
        picker.select_all_button.click()
        self.assertEqual(len(seen), 1)
        picker.invert_button.click()
        self.assertEqual(len(seen), 2)
        picker.clear_button.click()
        self.assertEqual(len(seen), 2)
        picker.select_all_button.click()
        self.assertEqual(len(seen), 3)
        picker.select_all_button.click()  # no new checks: no signal
        self.assertEqual(len(seen), 3)

    def test_repeated_import_memory_is_bounded(self):
        rows = site_rows(500)
        picker = build(rows)
        tracemalloc.start()
        baseline = tracemalloc.get_traced_memory()[0]
        for revision in range(1, 6):
            picker.set_rows(rows, checked=[row.uid for row in rows[:10]],
                            revision=revision)
            picker.set_thumbnail(rows[0].uid, revision, tint())
            picker.clear()
            _APP.processEvents()
        current = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        growth = (current - baseline) / 1024
        self.assertLess(growth, 4096, f"重复导入内存增长 {growth:.0f} KB")
        self.assertEqual(picker.cached_thumbnails(), ())

    def test_both_sizes_and_themes_render_with_simulation_data(self):
        rows = site_rows(120)
        for width, height in ((940, 620), (1200, 880)):
            for mode in ("light", "dark"):
                palette = theme_module.apply_theme(_APP, mode)
                picker = build(rows, ["douyin-0", "x-3"], width=width, height=height)
                picker.refresh(palette)
                _APP.processEvents()
                self.assertFalse(picker.view.grab().isNull())
                self.assertIn("图片", picker.summary.text())
                picker.close()
                picker.deleteLater()
                _APP.processEvents()


if __name__ == "__main__":
    unittest.main()
