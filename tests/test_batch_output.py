import os
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import test_bilibili_parts as fixtures
from link_downloader.video_queue import VideoQueue
from test_output_pipeline import Worker

setUpModule = fixtures.setUpModule


class BatchOutput(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.BilibiliPartsWindowTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        with patch("link_downloader.__main__.TrayIcon.available", return_value=False), \
             patch("link_downloader.__main__.GlobalHotkey.register", return_value=False), \
             patch("link_downloader.__main__.ClipboardWatcher.set_enabled"):
            self.window = self.case.make_window()
        self.page = self.window.link_page
        self.page.directory.setText(str(self.case.downloads))
        freeze = patch.object(self.page.video, "schedule")
        freeze.start()
        self.addCleanup(freeze.stop)

    def configure(self, template):
        p = self.page
        p.batch_naming.enabled_box.setChecked(True)
        p.batch_naming.template.setEditText(template)
        p.batch_naming.conflict.setCurrentIndex(p.batch_naming.conflict.findData("skip"))
        p.batch_quality.setCurrentIndex(p.batch_quality.findData(720))

    def test_retry_and_limit_after_restart(self):
        p = self.page
        self.case.parse(self.window, "https://www.bilibili.com/video/"+fixtures.MULTI_ID+"/")
        entry = self.case.select_entry(self.window, 0)
        entry.update(checked_pages={1, 2}, part_states={1:"done"})
        self.configure("P{index}")
        self.assertIn("P1", p.batch_example.text())
        p.add_parts(entry)
        task, = p.video.tasks.values()
        self.assertEqual(task["output"]["stem"], "P2")
        self.assertEqual(task["output"]["conflict"], "skip")
        p.video.shutdown()
        worker = Worker()
        q = VideoQueue(p.video.path.parent, worker=worker)
        self.addCleanup(q.shutdown)
        with patch.object(q, "schedule"):
            q.retry(task["id"])
            q.start_next()
            self.assertEqual(worker.args["height_limit"], 720)
            self.assertEqual(worker.args["output"], task["output"])
            worker.completed.emit(dict(kind="cancelled"))

    def test_sparse_playlist_and_bad_template(self):
        self.case.parse(self.window, fixtures.PLAIN_URL)
        entry = self.case.select_entry(self.window, 0)
        entry.update(title="我的合集", mode="playlist", checked_indexes={7}, collection=[
            dict(index=i, title="同名", url=fixtures.PLAIN_URL) for i in (2, 7)])
        self.configure("../{title}")
        self.page.add_collection(entry)
        self.assertFalse(self.page.video.tasks)
        self.configure("{collection}-{index}-{title}")
        self.page.add_collection(entry)
        task, = self.page.video.tasks.values()
        self.assertEqual(task["output"]["stem"], "我的合集-7-同名")

    def test_bulk_original_line(self):
        self.case.parse(self.window, fixtures.PLAIN_URL)
        self.configure("{index}")
        self.page.add_all_ready()
        task, = self.page.video.tasks.values()
        self.assertEqual(task["output"]["stem"], "1")
