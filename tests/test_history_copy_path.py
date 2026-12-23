"""C22 F01: history page copies only the selected local file path.

Everything is offline: a temporary SQLite history, local fixture files and a
mocked clipboard / desktop service. No network, account, real desktop or real
download directory is used.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import history_page as hp  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.history_page import HistoryPage  # noqa: E402

VIDEO_URL = "https://www.bilibili.com/video/BV1CopyFixture/?p=1"
QUARK_URL = "https://pan.quark.cn/s/copy-fixture"

_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("HistoryCopyPathTest")


class FakeDesktop:
    opened: list[str] = []

    @classmethod
    def openUrl(cls, url):
        cls.opened.append(url.toString())
        return True


class CopyPathTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="c22-copy-path-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

        self.video_file = self.root / "电影 甲.mp4"
        self.quark_file = self.root / "资料 乙.pdf"
        self.video_file.write_bytes(b"video fixture")
        self.quark_file.write_bytes(b"pdf fixture")

        self.history = HistoryBridge(self.root / "history.sqlite3")
        self.addCleanup(self.history.close)
        self.video_id = self.history.record_parsed("video", VIDEO_URL, "历史视频_甲")
        self.quark_id = self.history.record_parsed("quark", QUARK_URL, "夸克资料_乙")
        self.assertTrue(self.history.bind(self.video_id, "task-video-1"))
        self.assertTrue(self.history.bind(self.quark_id, "task-quark-1"))
        self.assertEqual(self.history.observe({
            "status": "completed", "id": "task-video-1",
            "provider": "video", "filePath": str(self.video_file),
        }), "recorded")
        self.assertEqual(self.history.observe({
            "status": "completed", "id": "task-quark-1",
            "provider": "quark", "filePath": str(self.quark_file),
        }), "recorded")

        self.page = HistoryPage(self.history)
        self.addCleanup(self.page.deleteLater)
        self.page.refresh()
        assert len(self.page.entries) == 2

    def select_file(self, source):
        index = next(
            i for i, entry in enumerate(self.page.entries) if entry.source == source
        )
        row = self.page.items.topLevelItem(index)
        self.assertIsNotNone(row, f"no history row for {source}")
        item = row.child(0)
        self.assertIsNotNone(item, f"no file row for {source}")
        self.page.items.setCurrentItem(item)
        return item

    def select_entry(self, source):
        index = next(
            i for i, entry in enumerate(self.page.entries) if entry.source == source
        )
        row = self.page.items.topLevelItem(index)
        self.page.items.setCurrentItem(row)
        return row

    def entry(self, source):
        return next(e for e in self.page.entries if e.source == source)

    def test_copy_button_is_explicit_and_disabled_without_file(self):
        self.assertTrue(hasattr(self.page, "copy_path_button"))
        self.select_entry("video")
        self.assertFalse(self.page.copy_path_button.isEnabled())
        self.select_file("video")
        self.assertTrue(self.page.copy_path_button.isEnabled())

    @mock.patch("link_downloader.history_page.QApplication")
    def test_copy_writes_only_selected_local_path(self, app):
        self.select_file("video")
        self.page.copy_path_button.click()

        write = app.clipboard.return_value.setText
        write.assert_called_once_with(str(self.video_file))
        text = write.call_args.args[0]
        video = self.entry("video")
        self.assertEqual(text, str(video.files[0].path))
        for other in (VIDEO_URL, video.title, video.files[0].task_id,
                      str(self.quark_file), "资料 乙", "提取码"):
            self.assertNotIn(other, text)
        self.assertIn("已复制", self.page.notice.text())

    @mock.patch("link_downloader.history_page.QApplication")
    def test_switching_selection_copies_current_file_only(self, app):
        self.select_file("video")
        self.select_file("quark")
        self.page.copy_path_button.click()
        write = app.clipboard.return_value.setText
        write.assert_called_once_with(str(self.quark_file))
        self.assertNotIn("电影 甲", write.call_args.args[0])

    @mock.patch("link_downloader.history_page.QApplication")
    def test_missing_file_keeps_record_and_never_copies(self, app):
        self.select_file("video")
        self.video_file.unlink()
        self.page.refresh()
        self.select_file("video")
        self.page.copy_path_button.click()

        app.clipboard.assert_not_called()
        notice = self.page.notice.text()
        self.assertIn("文件已移动或删除", notice)
        self.assertIn("原路径仍保留在历史中", notice)
        self.assertEqual(
            [f.path for f in self.entry("video").files], [self.video_file]
        )
        self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in notice))

    @mock.patch("link_downloader.history_page.QApplication")
    def test_entry_row_and_filter_do_not_copy_url(self, app):
        self.select_entry("video")
        self.page.copy_path_button.click()
        app.clipboard.assert_not_called()

        # A previously selected file must not follow the user into a filter
        # that removes it from the visible records.
        self.select_file("video")
        source_index = next(
            i for i in range(self.page.source.count())
            if self.page.source.itemData(i) == "quark"
        )
        self.page.source.setCurrentIndex(source_index)
        self.assertIsNone(self.page.items.currentItem())
        self.assertFalse(self.page.copy_path_button.isEnabled())
        self.page.copy_path_button.click()
        self.page.copy_path()
        app.clipboard.assert_not_called()
        self.assertEqual(self.page.selection(), (None, None))

    @mock.patch("link_downloader.history_page.QApplication")
    def test_clipboard_failure_reports_without_changing_history(self, app):
        app.clipboard.side_effect = RuntimeError("no clipboard")
        self.select_file("video")
        self.page.copy_path()
        self.assertIn("无法访问剪贴板", self.page.notice.text())
        self.assertEqual(len(self.entry("video").files), 1)

    def test_open_actions_are_simulated_and_reuse_selection(self):
        FakeDesktop.opened.clear()
        self.select_file("video")
        with mock.patch.object(hp, "QDesktopServices", FakeDesktop):
            self.page.open_button.click()
            self.page.folder_button.click()
            self.page.reopen_button.click()
        expected = [
            QUrl.fromLocalFile(str(self.video_file)).toString(),
            QUrl.fromLocalFile(str(self.video_file.parent)).toString(),
        ]
        self.assertEqual(FakeDesktop.opened, expected)
        self.assertEqual(len(FakeDesktop.opened), 2)

    @mock.patch("link_downloader.history_page.QApplication")
    def test_narrow_window_keeps_copy_button_reachable(self, app):
        self.page.resize(520, 620)
        self.page.show()  # showEvent refreshes the tree and clears selection
        _APP.processEvents()
        self.select_file("video")
        self.assertTrue(self.page._actions_compact)
        self.assertFalse(self.page.extra_row.isHidden())
        self.assertTrue(self.page.copy_path_button.isEnabled())
        self.page.copy_path_button.click()
        app.clipboard.return_value.setText.assert_called_once_with(str(self.video_file))

        self.page.resize(1000, 620)
        _APP.processEvents()
        self.assertFalse(self.page._actions_compact)
        self.assertTrue(self.page.extra_row.isHidden())
        self.select_file("video")
        self.page.copy_path_button.click()
        self.assertEqual(app.clipboard.return_value.setText.call_count, 2)

    def test_chinese_labels_are_readable(self):
        labels = (
            self.page.copy_path_button.text(),
            self.page.copy_path_button.toolTip(),
            self.page.notice.text(),
        )
        for text in labels[:2]:
            self.assertTrue(text)
            self.assertTrue(any("\u4e00" <= c <= "\u9fff" for c in text), text)


if __name__ == "__main__":
    unittest.main()
