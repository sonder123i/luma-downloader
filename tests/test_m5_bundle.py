import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_m4_dispatch
from test_m4_platforms import LIVE
from link_downloader import video_output as video, live_capture as live


class Outputs(unittest.TestCase):
    def test_codecs(self):
        values=video.available([dict(height=720,vcodec="avc1.12"),dict(height=720,vcodec="avc1"),
            dict(height=1080,vcodec="hev1"),dict(height=720,vcodec="vp09",has_drm=True)])
        self.assertEqual(values,{"auto":["h264","hevc"],"720":["h264"],"1080":["hevc"]})
        self.assertEqual(video.selector(None,""),"bv*+ba/bv*")
        for key in video.CODECS:
            expr=video.selector(key,"[height=720]")
            self.assertEqual(expr.count("[height=720]"),2)
            self.assertEqual(expr.count("vcodec"),2)
        with self.assertRaises(ValueError):
            video.selector("h264]/best","")

    def test_numbered(self):
        entry=dict(title="标题/"*60)
        self.assertTrue(video.numbered(entry,dict(index=13,title="第一"),"").startswith("013 "))
        self.assertTrue(video.numbered(entry,dict(page=5,title="第二"),"").startswith("P005 "))

    def test_partial_dispatch(self):
        case=test_m4_dispatch.Dispatch()
        case.setUp()
        w=case.worker
        with patch.object(w,"SingleVideoDL"),patch.object(live,"record",side_effect=live.Partial("未完整.mp4")):
            w.run(dict(operation="record_live",url=LIVE,stage=".",live_seconds=300))
        self.assertEqual(case.events[-1],("result",dict(filename="未完整.mp4",partial=True)))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_recovery(self):
        folder=Path(shutil.which("ffmpeg")).parent
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/"sample.mp4"
            subprocess.run([shutil.which("ffmpeg"),"-v","error","-f","lavfi","-i",
                "testsrc2=size=160x90:rate=10","-f","lavfi","-i","sine=frequency=330",
                "-t","9","-c:v","libx264","-g","10","-c:a","aac",str(source)],check=True)
            args=["-i",str(source)]
            live._capture(args,root,"ok.mp4",6,folder,recover=True)
            live.validate(root/"ok.mp4",6,folder)
            with self.assertRaises(live.Partial) as caught:
                live._capture(args,root,"short.mp4",30,folder,recover=True)
            self.assertFalse((root/"short.mp4").exists())
            recovered=root/str(caught.exception)
            live.validate(recovered,9,folder)
            subprocess.run([shutil.which("ffmpeg"),"-v","error","-xerror","-i",str(recovered),
                            "-f","null","-"],check=True)
