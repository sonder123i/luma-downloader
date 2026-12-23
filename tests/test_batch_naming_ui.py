"""Offscreen checks for the batch-naming row (C11-U).

Every test runs with QT_QPA_PLATFORM=offscreen. No real window, system tray,
clipboard, network or download is touched. Screenshots are written only under
.tmp/c11-ui/ so a human can inspect the actual rendered row at several widths
and in both themes, including a widget embedded deeper in a host layout.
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
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget  # noqa: E402

from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.batch_naming import (  # noqa: E402
    CONFLICT_RENAME,
    CONFLICT_SKIP,
    DEFAULT_TEMPLATE,
    TEMPLATE_PRESETS,
    BatchNaming,
)
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

SHOTS = ROOT / ".tmp" / "c11-ui"
_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


def build(enabled=False, width=740):
    widget = BatchNaming()
    widget.resize(width, 52)
    if enabled:
        widget.enabled_box.setChecked(True)
    widget.show()
    _APP.processEvents()
    return widget


def assert_children_inside(test, widget):
    """Every visible child must lie inside the row; nothing may spill out."""
    rect = widget.rect()
    for child in widget.findChildren(QWidget):
        if not child.isVisible():
            continue
        geo = child.geometry()
        test.assertTrue(
            rect.contains(geo),
            f"{child.objectName()} {geo} escapes row {rect} at width {widget.width()}",
        )


def save_shot(widget, name, expected_size):
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / name
    image = widget.grab().toImage()
    assert not image.isNull(), f"empty screenshot: {name}"
    assert (image.width(), image.height()) == expected_size, (
        f"{name}: got {image.width()}x{image.height()}, expected {expected_size}"
    )
    assert image.save(str(path), "PNG"), f"failed to save {path}"
    return path


class InterfaceTests(unittest.TestCase):
    def test_parent_argument(self):
        host = QWidget()
        widget = BatchNaming(host)
        self.assertIs(widget.parent(), host)

    def test_defaults_are_off_and_untouched(self):
        widget = BatchNaming()
        self.assertFalse(widget.enabled_box.isChecked())
        self.assertTrue(widget.template.isEditable())
        self.assertEqual(widget.template.currentText(), DEFAULT_TEMPLATE)
        self.assertEqual(widget.conflict.currentData(), CONFLICT_RENAME)
        self.assertIsNone(widget.selection())

    def test_template_is_editable_with_collection_and_author_presets(self):
        widget = BatchNaming()
        self.assertTrue(widget.template.isEditable())
        for template in TEMPLATE_PRESETS:
            self.assertGreaterEqual(widget.template.findData(template), 0)
        self.assertGreaterEqual(
            widget.template.findData("{collection} - {index} - {title}"), 0
        )
        self.assertGreaterEqual(widget.template.findData("{author} - {title}"), 0)

    def test_conflict_items_carry_rename_and_skip(self):
        widget = BatchNaming()
        self.assertEqual(widget.conflict.count(), 2)
        self.assertEqual(widget.conflict.itemData(0), CONFLICT_RENAME)
        self.assertEqual(widget.conflict.itemData(1), CONFLICT_SKIP)

    def test_dependent_controls_follow_checkbox(self):
        widget = BatchNaming()
        self.assertFalse(widget.template.isEnabled())
        self.assertFalse(widget.conflict.isEnabled())
        widget.enabled_box.setChecked(True)
        self.assertTrue(widget.template.isEnabled())
        self.assertTrue(widget.conflict.isEnabled())
        widget.enabled_box.setChecked(False)
        self.assertFalse(widget.template.isEnabled())
        self.assertFalse(widget.conflict.isEnabled())

    def test_selection_is_verbatim_when_enabled(self):
        widget = BatchNaming()
        widget.enabled_box.setChecked(True)
        custom = "  第{index}集｜{title}｜{author}  "
        widget.template.setEditText(custom)
        widget.conflict.setCurrentIndex(widget.conflict.findData(CONFLICT_SKIP))
        self.assertEqual(widget.selection(), (custom, CONFLICT_SKIP))

    def test_selection_none_when_disabled_even_after_edits(self):
        widget = BatchNaming()
        widget.enabled_box.setChecked(True)
        widget.template.setEditText("不会生效")
        widget.conflict.setCurrentIndex(widget.conflict.findData(CONFLICT_SKIP))
        widget.enabled_box.setChecked(False)
        self.assertIsNone(widget.selection())

    def test_no_validation_or_fallback(self):
        widget = BatchNaming()
        widget.enabled_box.setChecked(True)
        widget.template.setEditText("")
        self.assertEqual(widget.selection(), ("", CONFLICT_RENAME))
        widget.template.setEditText("任意文本-{not-a-field}")
        self.assertEqual(widget.selection(), ("任意文本-{not-a-field}", CONFLICT_RENAME))

    def test_reset_restores_initial_values(self):
        widget = BatchNaming()
        widget.enabled_box.setChecked(True)
        widget.template.setEditText("自定义 {title}")
        widget.conflict.setCurrentIndex(widget.conflict.findData(CONFLICT_SKIP))
        widget.reset()
        self.assertFalse(widget.enabled_box.isChecked())
        self.assertEqual(widget.template.currentText(), DEFAULT_TEMPLATE)
        self.assertEqual(widget.template.currentIndex(), 0)
        self.assertEqual(widget.conflict.currentData(), CONFLICT_RENAME)
        self.assertIsNone(widget.selection())


class SignalTests(unittest.TestCase):
    def test_construction_and_reset_do_not_emit(self):
        widget = BatchNaming()
        seen = []
        widget.changed.connect(lambda: seen.append(True))
        widget.reset()
        _APP.processEvents()
        self.assertEqual(seen, [])

    def test_enable_and_disable_emit_once_each(self):
        widget = BatchNaming()
        seen = []
        widget.changed.connect(lambda: seen.append(widget.selection()))
        widget.enabled_box.setChecked(True)
        widget.enabled_box.setChecked(False)
        _APP.processEvents()
        self.assertEqual(len(seen), 2)
        self.assertIsNotNone(seen[0])
        self.assertIsNone(seen[1])

    def test_template_edit_emits_once(self):
        widget = build(enabled=True)
        seen = []
        widget.changed.connect(lambda: seen.append(widget.selection()))
        widget.template.setEditText("新的 {index} 模板")
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "新的 {index} 模板")

    def test_preset_pick_emits_once(self):
        widget = build(enabled=True)
        seen = []
        widget.changed.connect(lambda: seen.append(widget.selection()))
        index = widget.template.findData("{author} - {title}")
        widget.template.setCurrentIndex(index)
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0], ("{author} - {title}", CONFLICT_RENAME))

    def test_conflict_change_emits_once(self):
        widget = build(enabled=True)
        seen = []
        widget.changed.connect(lambda: seen.append(widget.selection()))
        widget.conflict.setCurrentIndex(widget.conflict.findData(CONFLICT_SKIP))
        _APP.processEvents()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], CONFLICT_SKIP)

    def test_keyboard_edits_emit_and_update_selection(self):
        widget = build(enabled=True)
        seen = []
        widget.changed.connect(lambda: seen.append(widget.selection()))
        widget.template.setFocus()
        QTest.keyClick(widget.template, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(widget.template, "kbd-{title}")
        _APP.processEvents()
        self.assertGreaterEqual(len(seen), 1)
        self.assertEqual(widget.selection()[0], "kbd-{title}")

    def test_space_toggles_enable(self):
        widget = BatchNaming()
        seen = []
        widget.changed.connect(lambda: seen.append(True))
        widget.enabled_box.setFocus()
        QTest.keyClick(widget.enabled_box, Qt.Key.Key_Space)
        _APP.processEvents()
        self.assertTrue(widget.enabled_box.isChecked())
        self.assertEqual(len(seen), 1)


class AccessibilityTests(unittest.TestCase):
    def test_chinese_accessible_names_and_buddies(self):
        widget = BatchNaming()
        self.assertEqual(widget.accessibleName(), "批量命名")
        self.assertTrue(widget.enabled_box.accessibleName())
        self.assertTrue(widget.template.accessibleName())
        self.assertTrue(widget.conflict.accessibleName())
        self.assertIs(widget.template_label.buddy(), widget.template)
        self.assertIs(widget.conflict_label.buddy(), widget.conflict)

    def test_controls_are_keyboard_focusable(self):
        widget = BatchNaming()
        for control in (widget.enabled_box, widget.template, widget.conflict):
            self.assertNotEqual(control.focusPolicy(), Qt.FocusPolicy.NoFocus)


class LayoutTests(unittest.TestCase):
    def test_children_stay_inside_at_several_widths(self):
        for width in (300, 360, 480, 740, 960):
            widget = build(enabled=True, width=width)
            self.assertLessEqual(widget.minimumSizeHint().width(), width)
            assert_children_inside(self, widget)
            widget.close()
            widget.deleteLater()
            _APP.processEvents()

    def test_template_takes_extra_room_and_conflict_stays_compact(self):
        widget = build(enabled=True, width=740)
        self.assertGreater(widget.template.width(), widget.conflict.width())
        self.assertLessEqual(widget.conflict.geometry().right(), widget.width())
        self.assertLessEqual(widget.template.geometry().right(), widget.width())


class ScreenshotTests(unittest.TestCase):
    def test_shallow_and_deep_screenshots(self):
        """Real offscreen grabs: standalone/embedded, light/dark, wide/narrow."""
        theme_module.apply_theme(_APP, "light")
        shallow = build(enabled=True, width=740)
        assert_children_inside(self, shallow)
        save_shot(shallow, "shallow_light_740.png", (740, shallow.height()))
        shallow.close()
        shallow.deleteLater()
        _APP.processEvents()

        shallow_off = build(enabled=False, width=740)
        save_shot(shallow_off, "shallow_light_740_off.png", (740, shallow_off.height()))
        shallow_off.close()
        shallow_off.deleteLater()
        _APP.processEvents()

        narrow = build(enabled=True, width=360)
        assert_children_inside(self, narrow)
        save_shot(narrow, "shallow_light_360.png", (360, narrow.height()))
        narrow.close()
        narrow.deleteLater()
        _APP.processEvents()

        theme_module.apply_theme(_APP, "dark")
        dark_row = build(enabled=True, width=740)
        _APP.processEvents()
        save_shot(dark_row, "shallow_dark_740.png", (740, dark_row.height()))
        dark_row.close()
        dark_row.deleteLater()
        _APP.processEvents()
        theme_module.apply_theme(_APP, "light")

        # Deep hierarchy: the row nested in a host panel beside other content.
        host = QWidget()
        host.setObjectName("host")
        outer = QVBoxLayout(host)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        title = QLabel("下载设置 · 批量命名")
        outer.addWidget(title)
        row = BatchNaming()
        row.enabled_box.setChecked(True)
        row.template.setEditText("{collection} - {index} - {title}")
        row.conflict.setCurrentIndex(row.conflict.findData(CONFLICT_SKIP))
        outer.addWidget(row)
        note = QLabel("其他设置占位")
        outer.addWidget(note)
        host.resize(740, 140)
        host.show()
        _APP.processEvents()
        assert_children_inside(self, row)
        save_shot(host, "deep_light_740.png", (740, 140))
        host.close()
        host.deleteLater()
        _APP.processEvents()


if __name__ == "__main__":
    unittest.main()
