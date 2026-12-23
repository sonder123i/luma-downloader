"""C3: the classic skip-existing hint matches the real conflict policy.

Only a verified, still matching finished file is skipped; any other file with
the same name is saved under an automatically numbered name and never
overwritten.  The policy itself and its existing tests stay unchanged.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication

from link_downloader import link_page as link_page_module
from link_downloader import video_queue as video_queue_module
from link_downloader.download_job import publish_video
from link_downloader.link_page import LinkPage

WANTED = "只跳过已验证且匹配的成品，其他同名文件自动编号另存"


class SkipHintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_classic_skip_hint_uses_exact_policy_wording(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-c3-") as td:
            page = LinkPage(mock.MagicMock(writable=True), mock.MagicMock(), mock.MagicMock(error=""),
                            job=mock.MagicMock(active=False), download_dir=td)
            try:
                self.assertEqual(page.skip_existing.toolTip(), WANTED)
                self.assertEqual(page.skip_existing.text(), "同名跳过")
                self.assertFalse(page.skip_existing.isChecked())
            finally:
                page.shutdown()
                page.deleteLater()
                self.app.processEvents()

    def test_unknown_same_name_file_is_kept_and_new_file_is_numbered(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-c3-") as td:
            root = Path(td)
            stage = root / "stage"
            stage.mkdir()
            (stage / "file.mp4").write_bytes(b"new")
            existing = root / "name.mp4"
            existing.write_bytes(b"user")
            published = publish_video(stage, "file.mp4", "name")
            self.assertEqual(published.name, "name (2).mp4")
            self.assertEqual(published.read_bytes(), b"new")
            self.assertEqual(existing.read_bytes(), b"user")

    def test_skip_flag_still_only_skips_verified_matching_record(self):
        with tempfile.TemporaryDirectory(prefix="review-queue-c3-") as td:
            root = Path(td)
            queue = video_queue_module.VideoQueue(root, worker=mock.MagicMock())
            queue.schedule = mock.MagicMock()
            try:
                args = dict(url="https://www.bilibili.com/video/BV1EHmZzcEP6?p=1",
                            name="样片", directory=str(root), height=720)
                path = root / "样片.mp4"
                path.write_bytes(b"abc")
                first = queue.enqueue(**args)
                self.assertTrue(queue.commit_task(dict(
                    first, status="completed", filePath=str(path), verified=True,
                    fileStamp=[3, path.stat().st_mtime_ns], media=dict(height=720))))
                second = queue.enqueue(**args, skip_existing=True)
                queue.start_next()
                self.assertTrue(queue.tasks[second["id"]]["skipped"])
                # An unknown same-name file (no matching verified record) never
                # gets skipped or overwritten; it is published under a new name.
                other = queue.enqueue(**dict(args, url="https://www.bilibili.com/video/BV1Other"), skip_existing=True)
                queue.start_next()
                self.assertNotIn("skipped", queue.tasks[other["id"]])
            finally:
                queue.shutdown()
                queue.lock.unlock()
                queue.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
