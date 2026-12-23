import unittest
from unittest.mock import MagicMock
import test_m5_bundle_ui as base
from link_downloader.download_job import publish_video,ExistingFile

URL=base.URL
MEDIA=dict(height=720,codec="hevc",fps=24)


class Finish(unittest.TestCase):
    setUpClass=classmethod(base.Bundle.setUpClass.__func__)
    setUp=base.Bundle.setUp
    start=base.Bundle.start
    queue=base.Bundle.queue

    def test_controls(self):
        p=self.start(URL)
        p.video_parsed(dict(kind="result",title="演示",heights=[720],
                            subtitle_tracks=[dict(kind="manual",language="zh")]))
        self.assertTrue(p.embed.isHidden())
        p.with_subs.click()
        self.assertFalse(p.embed.isHidden())
        p.embed.click()
        p.skip_existing.click()
        p.add_entry(p.entries[0])
        args=p.video.enqueue.call_args.kwargs
        self.assertTrue(args["embed"] and args["skip_existing"])

    def test_skip(self):
        q=self.queue()
        args=dict(url=URL,name="样例",directory=str(self.root),height=720)
        path=self.root/"file.mp4"
        path.write_bytes(b"abc")
        q.enqueue(**args)
        q.start_next()
        q.finished(dict(kind="result",path=str(path),media=MEDIA))
        second=q.enqueue(**args,skip_existing=True)
        q.start_next()
        q.worker.start_video.assert_called_once()
        self.assertTrue(q.tasks[second["id"]]["skipped"])
        stage=self.root/"stage"
        stage.mkdir()
        (stage/path.name).write_bytes(b"new")
        with self.assertRaises(ExistingFile):
            publish_video(stage,path.name,skip_existing=True)
        self.assertEqual(path.read_bytes(),b"abc")

    def test_restart(self):
        q=self.queue()
        path=self.root/"file.mp4"
        path.write_bytes(b"abc")
        args=dict(url=URL,name="视频",directory=str(self.root),height=720)
        self.assertIsNone(q.enqueue(**args,embed=True))
        self.assertIsNone(q.enqueue(**args,area=60))
        q.enqueue(**args,embed=True,area=25,attachments=dict(
            download_danmaku=True,download_subtitle=dict(kind="manual",language="zh")))
        q.start_next()
        q.finished(dict(kind="result",path=str(path),media=MEDIA))
        q.shutdown()
        other=self.queue()
        parent,dm,sub=other.tasks.values()
        other.retry(dm["id"])
        other.start_next()
        self.assertEqual(other.worker.start.call_args.kwargs["area"],25)
        other.finished(dict(kind="result",path="a.ass"))
        other.retry(sub["id"])
        other.start_next()
        self.assertEqual(other.worker.start.call_args.kwargs["embed_source"],path.name)
        other.finished(dict(kind="error",text="封装失败"))
        path.write_bytes(b"changed")
        other.retry(sub["id"])
        other.start_next()
        self.assertEqual(other.tasks[sub["id"]]["status"],"failed")
        other.worker.start_video.assert_not_called()
