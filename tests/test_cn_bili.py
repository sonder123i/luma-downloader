import unittest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QDialog, QComboBox, QCheckBox
import test_m4_platform_ui as base
from link_downloader import bili_batch as b, web_media, video_queue
from test_m5_bundle_ui import Bundle as _Bundle

URL="https://www.bilibili.com/video/BV1N1CJzxEw"
OTHER="https://www.douyin.com/video/123456789"
P2=URL+"/?p=2"
SET=dict(codec="hevc",language="zh",embed=True,cover=True,audio=True,danmaku=25,skip=True)
SRT="1\n00:00:00,100 --> 00:00:01,000\n字幕\n\n"


def table(*langs):
    return {lang:[dict(ext="srt",data=SRT)] for lang in langs}


class Bili(unittest.TestCase):
    setUpClass=classmethod(base.Routing.setUpClass.__func__)
    setUp=base.Routing.setUp
    start=base.Routing.start
    queue=_Bundle.queue

    def multi(self):
        p=self.start(URL)
        p.video_parsed(dict(kind="result",title="课程",parts=[
             dict(page=i,title=str(i),url=URL+f"/?p={i}") for i in (1,2,3)]))
        return p

    def test_parts(self):
        p=self.multi()
        self.assertFalse(p.batch_quality.isHidden())
        self.assertFalse(p.bili_button.isHidden())
        p.batch_quality.setCurrentIndex(p.batch_quality.findData(1080))
        p.batch_policy.setCurrentIndex(1)
        p.number_files.setChecked(True)
        p.bili_settings=SET
        e=p.entries[0]
        e["checked_pages"]={2,3}
        p.add_entry(e)
        calls=p.video.enqueue.call_args_list
        self.assertEqual([c.kwargs["url"] for c in calls],[P2,URL+"/?p=3"])
        opts=calls[0].kwargs
        self.assertEqual(opts["height_limit"],1080)
        self.assertEqual(opts["policy"],p.batch_policy.currentData())
        self.assertTrue(opts["output_stem"].startswith("P002"))
        self.assertEqual(opts["video_codec"],"hevc")
        self.assertEqual(opts["area"],25)
        self.assertEqual(len(opts["attachments"]),4)

    def test_dialog(self):
        p=self.multi()
        def accept(dialog):
            for key,value in [("codec","hevc"),("language","zh"),("danmaku",25)]:
                w=dialog.findChild(QComboBox,key)
                w.setCurrentIndex(w.findData(value))
            for key in ("skip","cover","audio","embed"):
                dialog.findChild(QCheckBox,key).setChecked(True)
            return QDialog.DialogCode.Accepted
        with patch.object(QDialog,"exec",accept,create=True):
            b.edit(p)
        self.assertEqual(p.bili_settings,SET)
        with patch.object(QDialog,"exec",return_value=QDialog.DialogCode.Rejected,create=True):
            b.edit(p)
        self.assertEqual(p.bili_settings,SET)
        p.clear()
        self.assertTrue(p.bili_button.isHidden())
        self.assertFalse(p.bili_settings)

    def test_bulk_single(self):
        p=self.start(URL)
        p.video_parsed(dict(kind="result",title="视频",parts=[dict(page=1,title="1")]))
        p.video_parsed(dict(kind="result",title="视频",heights=[720]))
        p.bili_settings=SET
        p.add_all_ready()
        self.assertIn("download_original_audio",p.video.enqueue.call_args.kwargs["attachments"])

    def test_collection(self):
        p=self.multi()
        p.bili_settings=SET
        e=p.entries[0]
        e.update(mode="collection",collection=[dict(index=1,title="a",url=P2)],checked_indexes={1})
        p.add_entry(e)
        self.assertEqual(p.video.enqueue.call_args.kwargs["url"],P2)
        self.assertTrue(p.video.enqueue.call_args.kwargs["embed"])

    def test_other(self):
        for url in (OTHER,"https://www.bilibili.com.bad.org/video/BV11",URL+"?p=0"):
            self.assertEqual(b.options(SET,url),{})
            self.assertIsNone(b.preference({"bili_preference":"zh"},url))

    def test_restart(self):
        q=self.queue()
        main=q.enqueue(url=P2,name="课程",directory=str(self.root),height=None,
                       height_limit=1080,**b.options(SET,P2))
        self.assertIsNotNone(main,q.error)
        q.shutdown()
        other=self.queue()
        self.assertTrue(other.writable,other.error)
        self.assertEqual(len(other.tasks),5)
        for task in other.tasks.values():
            self.assertEqual(task["url"],P2)
            self.assertEqual(task["status"],"paused")
            if task.get("parent_id"):
                self.assertEqual(task["parent_id"],main["id"])
                self.assertNotIn("height_limit",task)
        sub=next(t for t in other.tasks.values() if t.get("embed"))
        self.assertEqual(sub["subtitle_track"],{"bili_preference":"zh"})

    def test_invalid(self):
        q=self.queue()
        for url,att in [(P2,dict(download_subtitle={"bili_preference":"bad"})),
                        (OTHER,dict(download_original_audio=True)),
                        (OTHER,dict(download_subtitle={"bili_preference":"zh"}))]:
            self.assertIsNone(q.enqueue(url=url,name="课程",directory=str(self.root),height=None,attachments=att))
        self.assertFalse(q.tasks)

    def test_retry_audio(self):
        q=self.queue()
        q.enqueue(url=P2,name="课程",directory=str(self.root),height=None,
                  attachments=dict(download_original_audio=True))
        q.start_next()
        q.finished(dict(kind="result",path="ok.mp4"))
        q.start_next()
        q.finished(dict(kind="error",text="失败"))
        q.retry(list(q.tasks)[1])
        q.start_next()
        q.worker.start_video.assert_called_once()
        self.assertEqual(q.worker.start.call_count,2)
        self.assertEqual(q.worker.start.call_args.args,("download_original_audio",P2))
        q.finished(dict(kind="result",path="audio.m4a"))

    def test_xml(self):
        self.assertEqual(b.options(dict(danmaku="xml"),URL),dict(attachments=dict(download_danmaku=True)))


class Tracks(unittest.TestCase):
    def test_rank(self):
        info=dict(subtitles=table("ai-zh","zh-Hant","zh-Hans","en-US"))
        for code,lang in [("zh","zh-Hans"),("zh-Hant","zh-Hant"),("en","en-US")]:
            self.assertEqual(b.resolve(info,dict(bili_preference=code),P2)["language"],lang)

    def test_auto(self):
        info=dict(subtitles=table("en"),automatic_captions=table("zh-CN"))
        self.assertEqual(b.resolve(info,dict(bili_preference="zh"),P2),dict(kind="automatic",language="zh-CN"))
        self.assertEqual(b.resolve(info,dict(bili_preference="any"),P2)["language"],"en")

    def test_missing(self):
        with self.assertRaises(web_media.WebMediaError):
            b.resolve(dict(subtitles=table("en","danmaku")),dict(bili_preference="zh"),P2)

    def test_explicit(self):
        track=dict(kind="manual",language="en")
        self.assertEqual(b.resolve({},track,P2),track)

    def test_worker(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import test_m4_dispatch
        case=test_m4_dispatch.Dispatch()
        case.setUp()
        w=case.worker
        w.video_parts=MagicMock(return_value=("课程",[w.bilibili.Part(2,"分 P",P2)]))
        with TemporaryDirectory() as root, patch.object(w,"SingleVideoDL") as engine, patch.object(
             w.bilibili_login,"attach_session"), patch.object(w.youtube_login,"attach_session"):
            engine.return_value.__enter__.return_value.extract_info.return_value=dict(
                 title="test",subtitles=table("ai-zh","zh-Hans"))
            w.run(dict(operation="download_subtitle",url=P2,stage=root,subtitle_track=dict(bili_preference="zh")))
            result=case.events[-1][1]
            self.assertIn("zh-Hans",result["filename"])
            self.assertIn("字幕",(Path(root)/result["filename"]).read_text(encoding="utf-8"))

del _Bundle

class Mux(unittest.TestCase):
    def test_chinese(self):
        import shutil, subprocess, tempfile
        from pathlib import Path
        from link_downloader import product_check, subtitle_download
        binary=shutil.which("ffmpeg")
        if not binary or not shutil.which("ffprobe"):
            self.skipTest("requires ffmpeg and ffprobe")
        with tempfile.TemporaryDirectory() as root:
            stage=Path(root)/"work"
            stage.mkdir()
            src=Path(root)/"P002 课程.mp4"
            subprocess.run([binary,"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=24",
                            "-f","lavfi","-i","sine=frequency=440","-t","2","-c:v","libx264","-c:a","aac",str(src)],check=True)
            original=src.read_bytes()
            info=dict(subtitles=table("ai-zh","zh-Hans"))
            track=b.resolve(info,dict(bili_preference="zh"),P2)
            sub=subtitle_download.download_subtitle(info,track,stage,title="课程")
            name,report=product_check.mux(stage,src.name,sub,track["language"],Path(binary).parent)
            self.assertEqual(report["subtitles"],["zh-Hans"])
            self.assertEqual(report["audio"],["aac"])
            self.assertEqual(src.read_bytes(),original)
            decoded=subprocess.check_output([binary,"-v","error","-i",str(stage/name),"-map","0:s:0","-f","srt","-"])
            self.assertIn("字幕",decoded.decode())
