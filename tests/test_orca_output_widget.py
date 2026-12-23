"""Offscreen widget checks for output options: signals, inputs, keyboard, theming.

Every test runs with QT_QPA_PLATFORM=offscreen. No network, account, clipboard,
real download directory or visible window is touched.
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


def make(key, reason=""):
    return Resource(key, key, reason)


ALL = tuple(make(k) for k in ("video", "audio", "cover", "subtitle", "danmaku", "clip"))


def build(resources=ALL, choice=None, revision=1):
    widget = OutputOptions()
    widget.resize(720, 620)
    if choice is None:
        choice = OutputChoice("video", (), "{title}", "rename")
    widget.set_options(resources, choice, revision)
    widget.show()
    _APP.processEvents()
    return widget


class SignalTests(unittest.TestCase):
    def test_set_options_does_not_emit(self):
        widget = OutputOptions()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.set_options(ALL, OutputChoice("video", ("cover",), "{title}", "rename"), 3)
        self.assertEqual(seen, [])
        self.assertEqual(widget.choice().extras, ("cover",))

    def test_bad_initial_choice_normalised_without_signal(self):
        widget = OutputOptions()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        resources = [make("audio"), make("video", "不可用")]
        widget.set_options(resources, OutputChoice("video", ("cover",), "", "bad"), 1)
        self.assertEqual(seen, [])
        self.assertEqual(widget.choice().primary, "audio")
        self.assertEqual(widget.choice().conflict, "rename")

    def test_primary_change_emits_once_with_revision_and_choice(self):
        widget = build()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        QTest.mouseClick(widget.primary_buttons["audio"], Qt.MouseButton.LeftButton)
        self.assertEqual(len(seen), 1)
        revision, payload = seen[0]
        self.assertEqual(revision, 1)
        self.assertIsInstance(payload, OutputChoice)
        self.assertEqual(payload.primary, "audio")

    def test_no_signal_when_clicking_disabled_primary(self):
        resources = [make("video"), make("audio", "需要会员")]
        widget = build(resources)
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        QTest.mouseClick(widget.primary_buttons["audio"], Qt.MouseButton.LeftButton)
        self.assertEqual(seen, [])

    def test_extra_toggle_emits_once(self):
        widget = build()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        QTest.mouseClick(widget.extra_buttons["cover"], Qt.MouseButton.LeftButton)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1].extras, ("cover",))

    def test_extra_toggle_off_emits_once(self):
        widget = build(choice=OutputChoice("video", ("cover",), "{title}", "rename"))
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        QTest.mouseClick(widget.extra_buttons["cover"], Qt.MouseButton.LeftButton)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1].extras, ())

    def test_preset_change_emits_once(self):
        widget = build()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        index = widget.preset_combo.findData("{author} - {title}")
        widget.preset_combo.setCurrentIndex(index)
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1].template, "{author} - {title}")

    def test_template_text_change_emits_once(self):
        widget = build()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.template_edit.setText("自定义 {title}")
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1].template, "自定义 {title}")

    def test_insert_field_emits_once_and_updates_template(self):
        widget = build()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.template_edit.setText("前缀")
        seen.clear()
        widget._insert_field("author")
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(widget.choice().template, "前缀{author}")

    def test_conflict_change_emits_once(self):
        widget = build()
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        widget.conflict_combo.setCurrentIndex(widget.conflict_combo.findData("skip"))
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1].conflict, "skip")

    def test_browse_request_emits_revision(self):
        widget = build(revision=9)
        seen = []
        widget.browse_requested.connect(seen.append)
        QTest.mouseClick(widget.browse_button, Qt.MouseButton.LeftButton)
        self.assertEqual(seen, [9])

    def test_switching_primary_to_audio_clears_extras(self):
        widget = build(choice=OutputChoice("video", ("cover", "danmaku"), "{title}", "rename"))
        seen = []
        widget.changed.connect(lambda r, c: seen.append((r, c)))
        QTest.mouseClick(widget.primary_buttons["audio"], Qt.MouseButton.LeftButton)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1].extras, ())
        self.assertEqual(widget.choice().extras, ())

    def test_switching_back_to_video_extras_stay_cleared(self):
        widget = build(choice=OutputChoice("video", ("cover",), "{title}", "rename"))
        QTest.mouseClick(widget.primary_buttons["audio"], Qt.MouseButton.LeftButton)
        QTest.mouseClick(widget.primary_buttons["video"], Qt.MouseButton.LeftButton)
        self.assertEqual(widget.choice().extras, ())

    def test_switching_to_video_reenables_available_extras(self):
        widget = build()
        QTest.mouseClick(widget.primary_buttons["audio"], Qt.MouseButton.LeftButton)
        self.assertFalse(widget.extra_buttons["cover"].isEnabled())
        QTest.mouseClick(widget.primary_buttons["video"], Qt.MouseButton.LeftButton)
        self.assertTrue(widget.extra_buttons["cover"].isEnabled())

    def test_all_disabled_no_primary_checked(self):
        resources = tuple(make(k, "无此资源") for k in ("video", "audio", "cover"))
        widget = build(resources)
        self.assertEqual(widget.choice().primary, "")
        self.assertFalse(any(rb.isChecked() for rb in widget.primary_buttons.values()))
        self.assertIn("不可用", widget.reason_label.text())


class PreviewTests(unittest.TestCase):
    def test_set_preview_accepts_matching_revision_and_choice(self):
        widget = build(revision=4)
        preview = OutputPreview("D:/下载", ("a.mp4", "b.mp4", "c.mp4", "d.mp4"), 9, 2048, 4096)
        self.assertTrue(widget.set_preview(4, widget.choice(), preview))
        self.assertEqual(widget.directory_edit.text(), "D:/下载")
        self.assertEqual(widget.names_view.toPlainText(), "a.mp4\nb.mp4\nc.mp4")
        self.assertEqual(widget.count_label.text(), "共 9 个文件")

    def test_set_preview_rejects_old_revision(self):
        widget = build(revision=4)
        preview = OutputPreview("d", (), 0, None, None)
        self.assertFalse(widget.set_preview(3, widget.choice(), preview))

    def test_set_preview_rejects_old_choice(self):
        widget = build(revision=4)
        old_choice = widget.choice()
        QTest.mouseClick(widget.primary_buttons["audio"], Qt.MouseButton.LeftButton)
        preview = OutputPreview("d", (), 0, None, None)
        self.assertFalse(widget.set_preview(4, old_choice, preview))

    def test_set_preview_rejects_mismatched_choice_same_revision(self):
        widget = build(revision=4)
        wrong = OutputChoice("audio", (), "{title}", "rename")
        preview = OutputPreview("d", (), 0, None, None)
        self.assertFalse(widget.set_preview(4, wrong, preview))

    def test_set_options_clears_preview(self):
        widget = build(revision=1)
        widget.set_preview(1, widget.choice(), OutputPreview("d", ("a",), 1, 1, 1))
        self.assertEqual(widget.directory_edit.text(), "d")
        widget.set_options(ALL, widget.choice(), 2)
        self.assertEqual(widget.directory_edit.text(), "")
        self.assertEqual(widget.names_view.toPlainText(), "")
        self.assertEqual(widget.count_label.text(), "共 0 个文件")

    def test_unknown_and_zero_sizes_distinct(self):
        widget = build()
        widget.set_preview(1, widget.choice(), OutputPreview("d", (), 1, None, 0))
        self.assertIn("预计大小 未知", widget.bytes_label.text())
        self.assertIn("可用空间 0 B", widget.bytes_label.text())

    def test_core_warning_and_error_shown(self):
        widget = build()
        widget.set_preview(
            1, widget.choice(),
            OutputPreview("d", (), 1, 0, 0, warning="核心警告", error="核心错误"),
        )
        self.assertEqual(widget.warning_label.text(), "核心警告")
        self.assertEqual(widget.error_label.text(), "核心错误")

    def test_derived_space_warning(self):
        widget = build()
        widget.set_preview(1, widget.choice(), OutputPreview("d", (), 1, 1000, 500))
        self.assertIn("可用空间不足", widget.warning_label.text())

    def test_empty_template_preview_accepted(self):
        widget = build(choice=OutputChoice("video", (), "", "rename"))
        preview = OutputPreview("d", ("x.mp4",), 1, None, None)
        self.assertTrue(widget.set_preview(1, widget.choice(), preview))

    def test_long_path_full_text_via_tooltip_and_detail(self):
        widget = build()
        long_dir = "D:/中文目录/" + ("很长的子目录名称" * 12)
        preview = OutputPreview(long_dir, ("长" * 60 + ".mp4",), 1, None, None)
        widget.set_preview(1, widget.choice(), preview)
        self.assertEqual(widget.directory_edit.toolTip(), long_dir)
        widget._toggle_detail()
        self.assertTrue(widget.detail.isVisible())
        self.assertIn(long_dir, widget.detail.toPlainText())


class InteractionAndThemeTests(unittest.TestCase):
    def test_keyboard_arrow_selects_next_primary(self):
        widget = build()
        widget.primary_buttons["video"].setFocus()
        QTest.keyClick(widget.primary_buttons["video"], Qt.Key.Key_Down)
        _APP.processEvents()
        self.assertEqual(widget.choice().primary, "audio")

    def test_space_toggles_extra(self):
        widget = build()
        widget.extra_buttons["cover"].setFocus()
        QTest.keyClick(widget.extra_buttons["cover"], Qt.Key.Key_Space)
        self.assertIn("cover", widget.choice().extras)

    def test_accessible_names(self):
        widget = build()
        self.assertEqual(widget.accessibleName(), "下载输出选项")
        self.assertEqual(widget.directory_edit.accessibleName(), "保存目录")
        self.assertEqual(widget.browse_button.accessibleName(), "选择保存目录")
        self.assertEqual(widget.preset_combo.accessibleName(), "命名模板预设")
        self.assertEqual(widget.conflict_combo.accessibleName(), "重名处理")

    def test_refresh_theme_keeps_state(self):
        widget = build()
        widget.set_preview(1, widget.choice(), OutputPreview("d", ("a",), 1, None, None))
        widget.refresh(theme_module.LIGHT)
        widget.refresh(theme_module.DARK)
        self.assertEqual(widget.directory_edit.text(), "d")
        self.assertEqual(widget.names_view.toPlainText(), "a")

    def test_all_available_extras_enabled_only_for_video(self):
        widget = build()
        for key in ("cover", "subtitle", "danmaku"):
            self.assertTrue(widget.extra_buttons[key].isEnabled())
        QTest.mouseClick(widget.primary_buttons["clip"], Qt.MouseButton.LeftButton)
        for key in ("cover", "subtitle", "danmaku"):
            self.assertFalse(widget.extra_buttons[key].isEnabled())

    def test_single_resource_widget(self):
        widget = build([make("audio")])
        self.assertEqual(widget.choice().primary, "audio")
        self.assertTrue(widget.primary_buttons["audio"].isEnabled())
        self.assertFalse(widget.primary_buttons["video"].isEnabled())

    def test_read_only_directory_and_names(self):
        widget = build()
        self.assertTrue(widget.directory_edit.isReadOnly())
        self.assertTrue(widget.names_view.isReadOnly())


if __name__ == "__main__":
    unittest.main()
