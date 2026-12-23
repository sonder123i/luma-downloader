import unittest
from unittest.mock import MagicMock,patch
from link_downloader.download_job import publish_video
from link_downloader.video_queue import VideoQueue
import test_m4_platform_ui as base

URL="https://www.youtube.com/watch?v=abcdefghijk"


class UI(unittest.TestCase):
    setUpClass=classmethod(base.Routing.setUpClass.__func__)
    setUp=base.Routing.setUp
    start=base.Routing.start

    def ready(self):
        p=self.start(URL)
        p.video_parsed(dict(kind="result",title="题/目",author="作者",heights=[720],sizes={"720":123}))
        return p

    def test_preview(self):
        p=self.ready()
        p.naming.setCurrentIndex(2)
        p.quality.setCurrentIndex(1)
        self.assertIn("作者 - 题_目",p.naming.currentText())
        p.add_entry(p.entries[0])
        args=p.video.enqueue.call_args.kwargs
        self.assertEqual(args["output_stem"],"作者 - 题_目")
        self.assertEqual(args["expected_size"],123)

    def test_comments(self):
        p=self.ready()
        p.output_mode.setCurrentIndex(p.output_mode.findData("comments"))
        self.assertTrue(p.naming.isHidden())
        p.add_entry(p.entries[0])
        args=p.video.enqueue.call_args.kwargs
        self.assertEqual(args["operation"],"download_comments")
        self.assertIsNone(args["height"])

    def test_collision(self):
        stage=self.root/"stage"
        stage.mkdir()
        (stage/"file.webm").write_bytes(b"new")
        old=self.root/"名称.webm"
        old.write_bytes(b"old")
        item=publish_video(stage,"file.webm","名称")
        self.assertEqual(item.name,"名称 (2).webm")
        self.assertEqual(item.read_bytes(),b"new")
        self.assertEqual(old.read_bytes(),b"old")

    def test_queue(self):
        with patch.object(VideoQueue,"schedule"):
            q=VideoQueue(self.root,worker=MagicMock())
            args=dict(url=URL,name="视频",directory=str(self.root),height=None)
            self.assertIsNone(q.enqueue(**args,output_stem="../escape"))
            task=q.enqueue(**args,output_stem="作者 - 标题",expected_size=12)
            q.shutdown()
            q=VideoQueue(self.root,worker=MagicMock())
            self.addCleanup(q.shutdown)
            q.retry(task["id"])
            q.start_next()
            self.assertEqual(q.worker.start_video.call_args.kwargs["output_stem"],"作者 - 标题")
            q.active.clear()
