import re
import tempfile
import subprocess
import shutil
from pathlib import Path
import unittest
from link_downloader import product_check as check, danmaku_ass as ass


class Product(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.stage=self.root/"stage"
        self.stage.mkdir()

    def test_ass(self):
        for percent in ass.AREAS:
            path=self.stage/f"{percent}.xml"
            path.write_text("<i>"+''.join(
                f'<d p="{n/5},{1+n%6},25,16711680,0,0,0,0">演示{{\\p1}}</d>' for n in range(40))+"</i>",encoding="utf8")
            result=(self.stage/ass.convert(path,percent)).read_text("utf-8-sig")
            self.assertNotIn("\\p1",result)
            self.assertIn("\\c&H0000FF&",result)
            self.assertEqual(result.count("Dialogue:"),40)
            coords=re.findall(r"\\(?:move|pos)\(-?\d+,(\d+)",result)
            self.assertEqual(len(coords),40)
            self.assertTrue(all(int(y)+40<=1080*percent/100 for y in coords))

    def test_empty(self):
        path=self.stage/"empty.xml"
        path.write_text('<i><d p="nan,1,1,1">BAD</d></i>')
        for percent in (11,10,False):
            with self.assertRaises(check.OutputError):
                ass.convert(path,percent)

    def test_fingerprint(self):
        path=self.root/"demo.mp4"
        path.write_bytes(b"abc")
        task=dict(saveDir=str(self.root),url="demo",height=720)
        other=dict(task,verified=True,status="completed",filePath=str(path),fileStamp=check.fingerprint(path))
        self.assertIs(check.previous(task,[other]),other)
        self.assertIsNone(check.previous(dict(task,height=1080),[other]))
        path.write_bytes(b"changed")
        self.assertIsNone(check.previous(task,[other]))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg")
    def test_actual_mkv(self):
        binary=shutil.which("ffmpeg")
        folder=Path(binary).parent
        src=self.root/"测试.mp4"
        subprocess.run([binary,"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=24",
            "-f","lavfi","-i","sine=frequency=440","-t","4","-c:v","libx264","-c:a","aac",str(src)],check=True)
        original=src.read_bytes()
        for constraints in (dict(height=720),dict(height_limit=144),dict(video_codec="av1")):
            with self.assertRaises(check.OutputError):
                check.inspect(src,folder,constraints)
        frame=check.inspect(src,folder,dict(height=180,video_codec="h264"),audio=True)
        self.assertEqual(frame["fps"],24)
        with self.assertRaises(check.OutputError):
            check.inspect(src,folder,expected_duration=40)
        for lang,ext,contents in [("zh","srt","1\n00:00:00,100 --> 00:00:01,900\n你好\n\n"),
                                  ("en","vtt","WEBVTT\n\n00:00.100 --> 00:01.900\nHello\n\n")]:
            sub=self.stage/("track."+ext)
            sub.write_text(contents,encoding="utf8")
            name,report=check.mux(self.stage,src.name,sub.name,lang,folder)
            self.assertEqual(report["subtitles"],[lang])
            self.assertEqual(report["audio"],["aac"])
            output=self.stage/name
            decoded=subprocess.check_output([binary,"-v","error","-i",str(output),"-map","0:s:0","-f","srt","-"])
            self.assertIn("你好" if lang=="zh" else "Hello",decoded.decode())
            output.unlink()
        self.assertEqual(src.read_bytes(),original)
        with self.assertRaises(check.OutputError):
            check.mux(self.stage,"../测试.mp4",sub.name,"zh",folder)

    @unittest.skipUnless(shutil.which("ffprobe"),"requires ffprobe")
    def test_invalid(self):
        bad=self.stage/"bad.mp4"
        bad.write_bytes(b"damaged")
        with self.assertRaises(check.OutputError):
            check.inspect(bad,Path(shutil.which("ffprobe")).parent)

    @unittest.skipUnless(shutil.which("ffmpeg"),"requires FFmpeg with libass")
    def test_render_limits(self):
        binary=shutil.which("ffmpeg")
        if "Render ASS subtitles" not in subprocess.check_output([binary,"-hide_banner","-filters"]).decode():
            self.skipTest("libass unavailable")
        path=self.stage/"text.xml"
        path.write_text('<i><d p="0,4,25,16777215">Range</d></i>')
        for area in ass.AREAS:
            name=ass.convert(path,area)
            frame=subprocess.check_output([binary,"-v","error","-f","lavfi","-i","color=black:s=960x540",
                "-vf","ass="+name,"-frames:v","1","-pix_fmt","gray","-f","rawvideo","-"],cwd=self.stage)
            rows=[y for y in range(540) if max(frame[960*y:960*(y+1)])>70]
            self.assertTrue(rows)
            self.assertLess(max(rows),540*area//100)
            self.assertGreater(max(rows),540*area//100-54)
            (self.stage/name).unlink()
