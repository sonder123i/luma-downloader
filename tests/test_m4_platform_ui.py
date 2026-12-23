import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from link_downloader.link_page import LinkPage
from link_downloader.video_queue import VideoQueue
from test_m4_platforms import SHORT,LIVE,WX


class Routing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.page=LinkPage(MagicMock(writable=True),MagicMock(),MagicMock(error=""),
                           job=MagicMock(active=False),download_dir=folder.name)
        self.addCleanup(self.page.close)
        self.page.video.enqueue.return_value={"id":"task1"}

    def start(self,url):
        p=self.page
        p.text.setPlainText(url)
        p.identify()
        p.items.setCurrentItem(p.items.topLevelItem(0))
        return p

    def test_episodes(self):
        p=self.start(SHORT)
        p.job.start.assert_called_once_with("inspect_douyin_series",SHORT)
        p.video_parsed(dict(kind="result",title="短剧",entries=[
            dict(id=str(10000000+i),title=str(i)) for i in range(1,9)]))
        e=p.entries[0]
        self.assertEqual(e["checked_indexes"],set())
        self.assertFalse(p.collection_picker.isHidden())
        p.add_all_ready()
        p.video.enqueue.assert_not_called()
        e["checked_indexes"]={1,3,7}
        p.add_entry(e)
        self.assertEqual([c.kwargs["url"] for c in p.video.enqueue.call_args_list],
                         [f"https://www.douyin.com/video/1000000{i}" for i in (1,3,7)])

    def test_channels(self):
        p=self.start(WX)
        p.video_parsed(dict(kind="error",text="无"))
        p.job.start.assert_called_with("inspect_web_media",WX)
        p.video_parsed(dict(kind="result",entries=[]))
        self.assertEqual(p.entries[0]["status"],"failed")
        self.assertEqual(p.job.start.call_count,2)

    def test_record(self):
        p=self.start(LIVE)
        p.video_parsed(dict(kind="result",title="演示",is_live=True,heights=[720]))
        self.assertTrue(p.output_field.isHidden())
        self.assertFalse(p.record_time.isHidden())
        p.add_all_ready()
        p.video.enqueue.assert_not_called()
        p.record_time.setCurrentIndex(0)
        p.add_entry(p.entries[0])
        params=p.video.enqueue.call_args.kwargs
        self.assertEqual(params["operation"],"record_live")
        self.assertEqual(params["live_seconds"],60)

    def test_resume_queue(self):
        with patch.object(VideoQueue,"schedule"):
            queue=VideoQueue(self.root,worker=MagicMock())
            params=dict(url=LIVE,name="测试",directory=str(self.root),height=720,operation="record_live")
            self.assertIsNone(queue.enqueue(**params,live_seconds=1))
            task=queue.enqueue(**params,live_seconds=300)
            queue.shutdown()
            other=VideoQueue(self.root,worker=MagicMock())
            self.addCleanup(other.shutdown)
            loaded=other.tasks[task["id"]]
            self.assertEqual(loaded["status"],"paused")
            self.assertEqual(loaded["live_seconds"],300)
            other.retry(task["id"])
            other.start_next()
            self.assertEqual(other.worker.start.call_args.kwargs["live_seconds"],300)
            other.active.clear()
