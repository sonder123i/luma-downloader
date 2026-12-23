import unittest
from unittest.mock import MagicMock,patch
import test_m4_platform_ui as base
from test_m4_platforms import LIVE,SHORT
from test_m5_ui import URL
from link_downloader.video_queue import VideoQueue


class Bundle(unittest.TestCase):
    setUpClass=classmethod(base.Routing.setUpClass.__func__)
    setUp=base.Routing.setUp
    start=base.Routing.start

    def test_controls(self):
        p=self.start(URL)
        p.video_parsed(dict(kind="result",title="演示",heights=[1080,720],
            video_codecs={"auto":["h264","av1"],"720":["h264"],"1080":["av1"]},
            subtitle_tracks=[dict(kind="manual",language="zh")]))
        p.quality.setCurrentIndex(2)
        self.assertEqual(p.video_codec.count(),2)
        p.video_codec.setCurrentIndex(1)
        self.assertTrue(p.with_danmaku.isHidden())
        p.with_cover.click()
        p.with_subs.click()
        self.assertFalse(p.subtitle_track.isHidden())
        p.add_entry(p.entries[0])
        args=p.video.enqueue.call_args.kwargs
        self.assertEqual(args["video_codec"],"h264")
        self.assertEqual(args["attachments"],dict(download_cover=True,
            download_subtitle=dict(kind="manual",language="zh")))

    def test_series(self):
        p=self.start(SHORT)
        p.video_parsed(dict(kind="result",title="合集",entries=[
            dict(id=str(10000000+i),title=str(i)) for i in range(5)]))
        p.number_files.setChecked(True)
        p.entries[0]["checked_indexes"]={2,4}
        p.add_entry(p.entries[0])
        self.assertEqual([c.kwargs["output_stem"][:3] for c in p.video.enqueue.call_args_list],["002","004"])

    def queue(self):
        q=VideoQueue(self.root,worker=MagicMock())
        q.schedule=MagicMock()
        self.addCleanup(q.shutdown)
        return q

    def test_rollback(self):
        q=self.queue()
        args=dict(url=URL,name="视频",directory=str(self.root),height=None)
        self.assertIsNone(q.enqueue(**args,video_codec="bogus"))
        self.assertIsNone(q.enqueue(**args,attachments=dict(download_subtitle={})))
        with patch.object(q,"save",side_effect=OSError("full")):
            self.assertIsNone(q.enqueue(**args,attachments=dict(download_cover=True)))
        self.assertFalse(q.tasks)
        q.schedule.assert_not_called()

    def test_child_retry(self):
        q=self.queue()
        parent=q.enqueue(url=URL,name="示例",directory=str(self.root),height=720,
                         video_codec="av1",attachments=dict(download_cover=True))
        child=list(q.tasks)[1]
        q.start_next()
        self.assertEqual(q.worker.start_video.call_args.kwargs["video_codec"],"av1")
        q.finished(dict(kind="result",path="main.mp4"))
        q.start_next()
        q.finished(dict(kind="error",text="网络错误"))
        q.retry(child)
        q.start_next()
        self.assertEqual(q.worker.start.call_args.args[0],"download_cover")
        q.worker.start_video.assert_called_once()
        q.finished(dict(kind="result",path="cover.jpg"))
        self.assertEqual(q.tasks[parent["id"]]["status"],"completed")
        self.assertEqual(q.tasks[child]["parent_id"],parent["id"])

    def test_partial_record(self):
        q=self.queue()
        task=q.enqueue(url=LIVE,name="录制",directory=str(self.root),height=None,
                       operation="record_live",live_seconds=60)
        q.start_next()
        q.finished(dict(kind="result",partial=True,path="未完整.mp4"))
        result=q.tasks[task["id"]]
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["partialPath"],"未完整.mp4")
        self.assertNotIn("filePath",result)

    def test_engine_events(self):
        from link_downloader.pan_engine import PanEngine,engine_events
        from PySide6.QtCore import QEvent
        engine=PanEngine(str(self.root))
        self.addCleanup(engine.deleteLater)
        receive=MagicMock()
        engine_events(engine).connect(receive)
        engine.engine_event.emit("tasks",{})
        receive.assert_called_once_with("tasks",{})
        self.assertIsInstance(engine.event(QEvent(QEvent.Type.User)),bool)

    def test_restart_bundle(self):
        q=self.queue()
        task=q.enqueue(url=URL,name="视频",directory=str(self.root),height=720,video_codec="vp9",
                       attachments=dict(download_subtitle=dict(language="zh",kind="manual")))
        q.shutdown()
        other=self.queue()
        parent,sub=other.tasks.values()
        self.assertEqual(parent["video_codec"],"vp9")
        self.assertEqual(sub["parent_id"],task["id"])
        self.assertEqual(sub["subtitle_track"]["language"],"zh")
        self.assertNotIn("video_codec",sub)
