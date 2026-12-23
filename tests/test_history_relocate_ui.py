"""C23 F01: the history page relocates only a selected missing file.

All checks are offline: offscreen Qt, a temporary SQLite history, local fixture
files, and mocked file / message dialogs and clipboard. No network, account,
real desktop or real download directory is used. Screenshots go to .tmp/c23/.
"""

from __future__ import annotations

import enum
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from link_downloader import history_page as hp  # noqa: E402
from link_downloader.history import file_status  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.history_page import HistoryPage  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

SHOTS = ROOT / ".tmp" / "c23"
SHOTS.mkdir(parents=True, exist_ok=True)
VIDEO_URL = "https://www.bilibili.com/video/BV1RelocateFixture/?p=1"
QUARK_URL = "https://pan.quark.cn/s/relocate-fixture"

_APP = None
_FONTS: tuple[str, ...] = ()


class Button(enum.IntEnum):
    Yes = 1
    No = 2


class FakeMessageBox:
    StandardButton = Button
    answer = Button.No
    calls: list = []

    @classmethod
    def question(cls, *args, **kwargs):
        cls.calls.append((args, kwargs))
        return cls.answer

    @classmethod
    def reset(cls, answer=Button.No):
        cls.answer = answer
        cls.calls = []


class FakeFileDialog:
    chosen = ""
    calls: list = []
    before = None

    @staticmethod
    def getOpenFileName(*args, **kwargs):
        if FakeFileDialog.before is not None:
            FakeFileDialog.before()
        FakeFileDialog.calls.append((args, kwargs))
        return FakeFileDialog.chosen, ""

    @classmethod
    def reset(cls, chosen=""):
        cls.chosen = chosen
        cls.calls = []
        cls.before = None


def setUpModule():
    global _APP, _FONTS
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("HistoryRelocateUiTest")
    theme_module.configure_application(_APP)
    _FONTS = ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


class RelocateUiTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="db-", dir=SHOTS)
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name).resolve()

        self.video_file = self.root / "电影 甲.mp4"
        self.video_file.write_bytes(b"original-video")
        self.quark_file = self.root / "资料 乙.pdf"
        self.quark_file.write_bytes(b"pdf-fixture")

        # Same name, different folder and different bytes: content cannot be
        # verified, and relocation must only rewrite the recorded path.
        self.found_dir = self.root / "found"
        self.found_dir.mkdir()
        self.new_file = self.found_dir / self.video_file.name
        self.new_file.write_bytes(b"different-content")

        self.history = HistoryBridge(self.root / "history.sqlite3")
        self.addCleanup(self.history.close)
        video_id = self.history.record_parsed("video", VIDEO_URL, "历史视频_甲")
        quark_id = self.history.record_parsed("quark", QUARK_URL, "夸克资料_乙")
        self.assertTrue(self.history.bind(video_id, "task-video-1"))
        self.assertTrue(self.history.bind(quark_id, "task-quark-1"))
        self.assertEqual(self.history.observe({
            "status": "completed", "id": "task-video-1",
            "provider": "video", "filePath": str(self.video_file),
        }), "recorded")
        self.assertEqual(self.history.observe({
            "status": "completed", "id": "task-quark-1",
            "provider": "quark", "filePath": str(self.quark_file),
        }), "recorded")
        self.video_file.unlink()
        self.assertEqual(file_status(self.video_file), "missing")

        self.page = HistoryPage(self.history)
        self.addCleanup(self.page.deleteLater)
        self.page.refresh()
        self.assertEqual(len(self.page.entries), 2)
        FakeFileDialog.reset()
        FakeMessageBox.reset()
        dialog_patch = mock.patch.object(hp, "QFileDialog", FakeFileDialog)
        dialog_patch.start()
        self.addCleanup(dialog_patch.stop)
        message_patch = mock.patch.object(hp, "QMessageBox", FakeMessageBox)
        message_patch.start()
        self.addCleanup(message_patch.stop)

    # -- helpers ---------------------------------------------------------

    def entry(self, source, page=None):
        page = page or self.page
        return next(entry for entry in page.entries if entry.source == source)

    def select_file(self, source, page=None):
        page = page or self.page
        index = next(
            i for i, entry in enumerate(page.entries) if entry.source == source
        )
        row = page.items.topLevelItem(index)
        self.assertIsNotNone(row, f"no history row for {source}")
        item = row.child(0)
        self.assertIsNotNone(item, f"no file row for {source}")
        page.items.setCurrentItem(item)
        _APP.processEvents()
        return item

    def select_entry(self, source):
        index = next(
            i for i, entry in enumerate(self.page.entries) if entry.source == source
        )
        row = self.page.items.topLevelItem(index)
        self.page.items.setCurrentItem(row)
        _APP.processEvents()
        return row

    def recorded_path(self, source):
        return next(e for e in self.history.search() if e.source == source).files[0].path

    def save_shot(self, widget, name):
        image = widget.grab().toImage()
        self.assertFalse(image.isNull(), f"empty screenshot {name}")
        self.assertGreater(image.width(), 0)
        self.assertGreater(image.height(), 0)
        path = SHOTS / name
        self.assertTrue(image.save(str(path), "PNG"), f"cannot save {path}")
        return path, (image.width(), image.height())

    # -- entry point -----------------------------------------------------

    def test_relocate_entry_only_for_selected_missing_file(self):
        self.assertIsNotNone(getattr(self.page, "relocate_button", None))
        self.assertIn("重新定位", self.page.relocate_button.text())
        tip = self.page.relocate_button.toolTip()
        self.assertIn("无法校验内容", tip)
        self.assertIn("不移动文件", tip)

        self.assertFalse(self.page.relocate_button.isEnabled())
        self.select_file("quark")          # present file
        self.assertFalse(self.page.relocate_button.isEnabled())
        self.select_entry("video")         # entry row, not a file
        self.assertFalse(self.page.relocate_button.isEnabled())
        self.select_file("video")          # missing file
        self.assertTrue(self.page.relocate_button.isEnabled())
        self.assertIs(self.page.media_card.targets["relink"], self.page.relocate_button)
        self.assertTrue(self.page.reopen_button.isEnabled())  # old action kept

    # -- cancel / switch / confirm --------------------------------------

    def test_cancel_dialog_keeps_history_and_never_asks(self):
        changed = []
        self.history.changed.connect(lambda: changed.append(True))
        self.select_file("video")
        FakeFileDialog.reset("")
        FakeMessageBox.reset(Button.Yes)

        self.page.relocate_button.click()

        self.assertEqual(len(FakeFileDialog.calls), 1)
        self.assertEqual(FakeMessageBox.calls, [])
        self.assertEqual(self.recorded_path("video"), self.video_file)
        self.assertEqual(changed, [])
        self.assertIn("取消", self.page.notice.text())
        self.assertEqual(self.new_file.read_bytes(), b"different-content")

    def test_wrong_name_never_offers_confirmation(self):
        self.select_file("video")
        other = self.new_file.with_name("other.mp4")
        other.touch()
        FakeFileDialog.reset(str(other))
        FakeMessageBox.reset(Button.Yes)
        self.page.relocate_button.click()
        self.assertFalse(FakeMessageBox.calls)
        self.assertEqual(self.recorded_path("video"), self.video_file)

    def test_confirmation_defaults_to_no_and_warns_about_content_and_move(self):
        self.select_file("video")
        FakeFileDialog.reset(str(self.new_file))
        FakeMessageBox.reset(Button.No)

        self.page.relocate_button.click()

        self.assertEqual(len(FakeFileDialog.calls), 1)
        dialog_args = FakeFileDialog.calls[0][0]
        self.assertEqual(dialog_args[2], str(self.video_file.parent))
        self.assertIn(self.video_file.name, dialog_args[3])

        self.assertEqual(len(FakeMessageBox.calls), 1)
        message_args = FakeMessageBox.calls[0][0]
        self.assertIs(message_args[-1], Button.No)     # default is No
        question = message_args[2]
        self.assertIn("无法校验", question)
        self.assertIn("不会移动", question)
        self.assertIn("只会修改历史记录", question)
        self.assertEqual(self.recorded_path("video"), self.video_file)
        self.assertIn("取消", self.page.notice.text())

    def test_switch_selection_after_pick_aborts_relocation(self):
        self.select_file("video")
        FakeFileDialog.reset(str(self.new_file))
        FakeMessageBox.reset(Button.Yes)
        FakeFileDialog.before = lambda: self.select_file("quark")

        self.page.relocate_button.click()

        self.assertEqual(len(FakeFileDialog.calls), 1)
        self.assertEqual(len(FakeMessageBox.calls), 1)
        self.assertEqual(self.recorded_path("video"), self.video_file)
        self.assertIn("已变化", self.page.notice.text())
        self.assertEqual(self.new_file.read_bytes(), b"different-content")

    def test_confirm_updates_only_history_and_emits_changed(self):
        changed = []
        self.history.changed.connect(lambda: changed.append(True))
        self.select_file("video")
        FakeFileDialog.reset(str(self.new_file))
        FakeMessageBox.reset(Button.Yes)
        before = self.new_file.read_bytes()

        self.page.relocate_button.click()

        self.assertEqual(len(changed), 1)
        self.assertEqual(self.recorded_path("video"), self.new_file)
        self.assertEqual(self.new_file.read_bytes(), before)   # not overwritten
        self.assertFalse(self.video_file.exists())              # not moved back
        self.assertIn("已更新", self.page.notice.text())
        self.assertIn("未被移动", self.page.notice.text())
        self.assertEqual(file_status(self.new_file), "present")
        # A stale completion event cannot rebind the old path.
        self.assertEqual(self.history.observe({
            "status": "completed", "id": "task-video-1",
            "provider": "video", "filePath": str(self.video_file),
        }), "conflict")
        self.assertEqual(self.recorded_path("video"), self.new_file)

    def test_failure_reports_and_keeps_history(self):
        self.select_file("video")
        FakeFileDialog.reset(str(self.new_file))
        FakeMessageBox.reset(Button.Yes)
        with mock.patch.object(self.history, "relocate", return_value=False) as move:
            self.page.relocate_button.click()
        move.assert_called_once()
        args = move.call_args.args
        self.assertIs(args[0], self.entry("video"))
        self.assertIs(args[1], self.entry("video").files[0])
        self.assertEqual(args[2], self.new_file)
        self.assertIsInstance(args[2], Path)
        self.assertIn("失败", self.page.notice.text())
        self.assertEqual(self.recorded_path("video"), self.video_file)

    def test_clipboard_untouched_by_relocate_and_old_copy_still_works(self):
        self.select_file("video")
        FakeFileDialog.reset(str(self.new_file))
        FakeMessageBox.reset(Button.Yes)
        with mock.patch.object(hp, "QApplication") as app:
            self.page.relocate_button.click()
            app.clipboard.assert_not_called()
            self.select_file("quark")
            self.page.copy_path_button.click()
            app.clipboard.return_value.setText.assert_called_once_with(str(self.quark_file))

    # -- restart ---------------------------------------------------------

    def test_restart_shows_new_path_and_disables_relocate_entry(self):
        self.select_file("video")
        FakeFileDialog.reset(str(self.new_file))
        FakeMessageBox.reset(Button.Yes)
        self.page.relocate_button.click()
        self.assertEqual(self.recorded_path("video"), self.new_file)

        reopened = HistoryBridge(self.root / "history.sqlite3")
        self.addCleanup(reopened.close)
        page2 = HistoryPage(reopened)
        self.addCleanup(page2.deleteLater)
        page2.refresh()
        self.assertEqual(self.entry("video", page2).files[0].path, self.new_file)
        self.select_file("video", page2)
        self.assertFalse(page2.relocate_button.isEnabled())
        self.assertEqual(page2.items.currentItem().text(3), "存在")

    # -- narrow-window screenshots --------------------------------------

    def test_narrow_window_shallow_deep_screenshots(self):
        self.assertGreaterEqual(len(_FONTS), 1, "CJK fonts not loaded")
        self.addCleanup(theme_module.apply_theme, _APP, "light")

        self.page.apply_palette(theme_module.apply_theme(_APP, "light"))
        self.page.resize(520, 620)
        self.page.show()                       # showEvent refreshes and clears selection
        _APP.processEvents()
        self.assertTrue(self.page._actions_compact)
        self.select_file("video")
        self.assertTrue(self.page.relocate_button.isEnabled())
        self.assertTrue(self.page.relocate_button.isVisible())
        in_actions = any(
            self.page.actions.itemAt(i).widget() is self.page.relocate_button
            for i in range(self.page.actions.count())
        )
        in_extra = any(
            self.page.extra_actions.itemAt(i).widget() is self.page.relocate_button
            for i in range(self.page.extra_actions.count())
        )
        self.assertTrue(in_actions or in_extra)
        shallow_light = self.save_shot(self.page, "shallow_narrow_light.png")

        self.page.apply_palette(theme_module.apply_theme(_APP, "dark"))
        _APP.processEvents()
        shallow_dark = self.save_shot(self.page, "shallow_narrow_dark.png")
        self.page.apply_palette(theme_module.apply_theme(_APP, "light"))

        # Deeper hierarchy: the page nested in a host panel beside other content.
        host = QWidget()
        host.setObjectName("host")
        outer = QVBoxLayout(host)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        outer.addWidget(QLabel("历史记录 · 重新定位（窄窗）"))
        inner = HistoryPage(self.history)
        inner.resize(520, 560)
        outer.addWidget(inner)
        outer.addWidget(QLabel("其他面板占位"))
        host.resize(560, 720)
        host.show()
        _APP.processEvents()
        inner.refresh()
        self.select_file("video", inner)
        self.assertTrue(inner.relocate_button.isEnabled())
        deep_light = self.save_shot(host, "deep_narrow_light.png")

        self.page.apply_palette(theme_module.apply_theme(_APP, "dark"))
        _APP.processEvents()
        deep_dark = self.save_shot(host, "deep_narrow_dark.png")
        self.page.apply_palette(theme_module.apply_theme(_APP, "light"))

        self.assertEqual(
            [p.name for p in (shallow_light[0], shallow_dark[0], deep_light[0], deep_dark[0])],
            ["shallow_narrow_light.png", "shallow_narrow_dark.png",
             "deep_narrow_light.png", "deep_narrow_dark.png"],
        )
        self.assertLess(shallow_light[1][0], 900)          # compact row engaged
        self.assertEqual(shallow_light[1][0], self.page.width())
        self.assertLess(deep_light[1][0], 900)
        self.assertEqual(deep_light[1][0], host.width())
        self.assertGreaterEqual(deep_light[1][0], shallow_light[1][0])


if __name__ == "__main__":
    unittest.main()
