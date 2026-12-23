"""Acceptance scenarios for O16: combined states, late results and signal counts.

All data is local and simulated. QT_QPA_PLATFORM=offscreen is forced; no
network, account, clipboard, real download directory or visible window.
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
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402
from link_downloader.ui.output_options import (  # noqa: E402
    OutputChoice,
    OutputOptions,
    OutputPreview,
    Resource,
)

_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


def full():
    return [Resource(k, k) for k in ("video", "audio", "cover", "subtitle", "danmaku", "clip")]


def choice(template="{title}", conflict="rename", extras=(), primary="video"):
    return OutputChoice(primary, tuple(extras), template, conflict)


def widget_for(resources, choice_value, revision=1):
    widget = OutputOptions()
    widget.set_options(resources, choice_value, revision)
    widget.resize(760, 640)
    widget.show()
    _APP.processEvents()
    return widget


def click(widget):
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


class RapidRenameTests(unittest.TestCase):
    def test_out_of_order_preview_after_rename(self):
        widget = widget_for(full(), choice(), revision=1)
        first_choice = widget.choice()
        widget.template_edit.setText("第二版 {author} - {title}")
        _APP.processEvents()
        current_choice = widget.choice()
        self.assertNotEqual(first_choice, current_choice)

        old_preview = OutputPreview("旧目录", ("旧.mp4",), 1, None, None)
        new_preview = OutputPreview("新目录", ("新.mp4",), 1, None, None)
        self.assertFalse(widget.set_preview(1, first_choice, old_preview))
        self.assertEqual(widget.directory_edit.text(), "")
        self.assertTrue(widget.set_preview(1, current_choice, new_preview))
        self.assertEqual(widget.directory_edit.text(), "新目录")

    def test_rename_reverse_order(self):
        widget = widget_for(full(), choice(), revision=1)
        c0 = widget.choice()
        widget.template_edit.setText("A {title}")
        c1 = widget.choice()
        widget.template_edit.setText("B {title}")
        c2 = widget.choice()
        p0 = OutputPreview("d0", (), 0, None, None)
        p1 = OutputPreview("d1", (), 0, None, None)
        p2 = OutputPreview("d2", (), 0, None, None)
        self.assertFalse(widget.set_preview(1, c0, p0))
        self.assertFalse(widget.set_preview(1, c1, p1))
        self.assertTrue(widget.set_preview(1, c2, p2))
        self.assertEqual(widget.directory_edit.text(), "d2")

    def test_batch_switch_rejects_old_revision(self):
        widget = widget_for(full(), choice(), revision=1)
        old_choice = widget.choice()
        widget.set_options(full(), choice("{collection} - {index} - {title}"), revision=2)
        late = OutputPreview("新批次", (), 0, None, None)
        self.assertFalse(widget.set_preview(1, old_choice, late))
        self.assertFalse(widget.set_preview(2, old_choice, late))
        self.assertTrue(widget.set_preview(2, widget.choice(), late))
        self.assertEqual(widget.directory_edit.text(), "新批次")

    def test_directory_change_resets_via_revision(self):
        widget = widget_for(full(), choice(), revision=1)
        widget.set_preview(1, widget.choice(), OutputPreview("旧", (), 0, None, None))
        widget.set_options(full(), widget.choice(), revision=2)
        self.assertEqual(widget.directory_edit.text(), "")


class SignalCountTests(unittest.TestCase):
    def test_exactly_once_per_valid_modification(self):
        widget = widget_for(full(), choice(), revision=5)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        click(widget.primary_buttons["audio"])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], 5)

    def test_multiple_distinct_edits_each_emit_once(self):
        widget = widget_for(full(), choice(), revision=1)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.template_edit.setText("第一版")
        widget.template_edit.setText("第二版")
        widget.conflict_combo.setCurrentIndex(widget.conflict_combo.findData("skip"))
        click(widget.extra_buttons["cover"])
        _APP.processEvents()
        self.assertEqual(len(seen), 4)
        self.assertEqual([s[1].template for s in seen[:2]], ["第一版", "第二版"])
        self.assertEqual(seen[2][1].conflict, "skip")
        self.assertEqual(seen[3][1].extras, ("cover",))

    def test_no_signal_when_value_unchanged(self):
        widget = widget_for(full(), choice("{title}", "rename"), revision=1)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.conflict_combo.setCurrentIndex(widget.conflict_combo.findData("rename"))
        widget.template_edit.setText("{title}")
        click(widget.primary_buttons["video"])
        _APP.processEvents()
        self.assertEqual(seen, [])

    def test_set_preview_does_not_emit_changed(self):
        widget = widget_for(full(), choice(), revision=1)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        self.assertTrue(widget.set_preview(1, widget.choice(), OutputPreview("d", (), 0, None, None)))
        self.assertEqual(seen, [])

    def test_refresh_does_not_emit(self):
        widget = widget_for(full(), choice(), revision=1)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.refresh(theme_module.DARK)
        self.assertEqual(seen, [])

    def test_sequence_of_modifications_counts(self):
        widget = widget_for(full(), choice(), revision=5)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        click(widget.primary_buttons["audio"])
        self.assertEqual(len(seen), 1)
        click(widget.primary_buttons["video"])
        self.assertEqual(len(seen), 2)
        click(widget.extra_buttons["subtitle"])
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[-1][1].extras, ("subtitle",))
        widget.conflict_combo.setCurrentIndex(widget.conflict_combo.findData("skip"))
        _APP.processEvents()
        self.assertEqual(len(seen), 4)
        widget.template_edit.setText("{author} - {title}")
        _APP.processEvents()
        self.assertEqual(len(seen), 5)
        self.assertEqual(seen[-1][1].template, "{author} - {title}")

    def test_browse_does_not_emit_changed(self):
        widget = widget_for(full(), choice(), revision=2)
        changed = []
        browsed = []
        widget.changed.connect(lambda r, c: changed.append(c))
        widget.browse_requested.connect(browsed.append)
        click(widget.browse_button)
        self.assertEqual(changed, [])
        self.assertEqual(browsed, [2])


class LongTextAndStateTests(unittest.TestCase):
    def test_long_cjk_and_english_template_forwarded_verbatim(self):
        long_cn = "中文" * 80
        long_en = "VeryLongCustomNamePrefix_" * 10
        template = "【" + long_cn + "】 - " + long_en + " - {author} - {title}"
        widget = widget_for(full(), choice(template))
        preview = OutputPreview("D:/下载", (long_cn + ".mp4", long_en + ".mp4"), 2, None, None)
        self.assertTrue(widget.set_preview(1, widget.choice(), preview))
        self.assertEqual(widget.choice().template, template)
        self.assertEqual(widget.directory_edit.text(), "D:/下载")
        self.assertEqual(widget.directory_edit.toolTip(), "D:/下载")

    def test_long_names_truncated_to_three_but_full_in_detail(self):
        widget = widget_for(full(), choice())
        names = tuple(f"第{i}集_超长中文文件名_{'词' * 20}_{i}.mp4" for i in range(1, 8))
        widget.set_preview(1, widget.choice(), OutputPreview("d", names, 7, None, None))
        self.assertEqual(len(widget.names_view.toPlainText().splitlines()), 3)
        widget._toggle_detail()
        for name in names:
            self.assertIn(name, widget.detail.toPlainText())

    def test_all_disabled_shows_reason_for_every_item(self):
        resources = [Resource(k, k, "资源已下架") for k in ("video", "audio", "cover")]
        widget = widget_for(resources, choice())
        text = widget.reason_label.text()
        self.assertIn("资源已下架", text)
        self.assertGreaterEqual(text.count("资源已下架"), 3)
        self.assertEqual(widget.choice().primary, "")

    def test_skip_conflict_roundtrip(self):
        widget = widget_for(full(), choice(conflict="skip"))
        self.assertEqual(widget.choice().conflict, "skip")
        self.assertEqual(widget.conflict_combo.currentData(), "skip")

    def test_unknown_size_all_unknown(self):
        widget = widget_for(full(), choice())
        widget.set_preview(1, widget.choice(), OutputPreview("d", (), 3, None, None))
        self.assertEqual(widget.bytes_label.text(), "预计大小 未知 · 可用空间 未知")

    def test_insufficient_space_message(self):
        widget = widget_for(full(), choice())
        widget.set_preview(1, widget.choice(), OutputPreview("d", (), 3, 10 * 1024**3, 1024))
        self.assertIn("可用空间不足", widget.warning_label.text())


if __name__ == "__main__":
    unittest.main()
