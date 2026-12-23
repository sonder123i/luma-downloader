import json
import http.server
import threading
import tempfile
import subprocess
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
import test_m4_dispatch
from link_downloader import comment_export as comments, output_plan as plan, live_capture as live

URL = "https://www.youtube.com/watch?v=abcdefghijk"


class Output(unittest.TestCase):
    def test_paths(self):
        for title in ("CON","nul.mp4","a/../b","LPT¹","com1 .txt",".."," : ","😀"*150,"x\0a"):
            name = plan.stem(title)
            self.assertTrue(plan.valid(name, None, ""))
            self.assertNotEqual(title, name)
            self.assertLessEqual(plan.units(name),120)
        self.assertFalse(plan.valid("../bad", None, ""))
        self.assertFalse(plan.valid(None, True, ""))
        with self.assertRaises(ValueError):
            plan.stem("x",directory="a"*240)

    def test_space(self):
        with patch.object(plan.shutil,"disk_usage") as disk:
            disk.return_value.free=100
            plan.check_space(".",100)
            with self.assertRaises(OSError):
                plan.check_space(".",101)

    def test_sources(self):
        self.assertTrue(comments.supported("https://www.bilibili.com/video/BV1N1CJzxEwV"))
        self.assertTrue(comments.supported(URL))
        self.assertTrue(comments.supported("https://youtu.be/abcdefghijk?si=example"))
        self.assertTrue(comments.supported("https://youtube.com/shorts/abcdefghijk"))
        self.assertFalse(comments.supported(URL+"&v=abcdefghijk"))
        self.assertFalse(comments.supported(URL.replace("youtube.com","youtube.com.invalid")))

    def test_invalid(self):
        with tempfile.TemporaryDirectory() as folder:
            for info in (None,dict(is_live=True),dict(comments=[{},None]),dict(_type="playlist")):
                with self.assertRaises(comments.CommentError):
                    comments.export(info,folder)
            self.assertFalse(list(Path(folder).iterdir()))

    def test_partial(self):
        def rows():
            yield {"text":"第一条"}
            raise TimeoutError()
        with tempfile.TemporaryDirectory() as folder:
            name=comments.export({"comments":rows()},folder)
            self.assertIn("加载异常",name)
            self.assertEqual(json.loads((Path(folder)/name).read_text("utf8"))["count"],1)

    def test_dispatch(self):
        case=test_m4_dispatch.Dispatch()
        case.setUp()
        w=case.worker
        with tempfile.TemporaryDirectory() as folder,patch.object(w,"SingleVideoDL") as engine:
            extract=engine.return_value.__enter__.return_value.extract_info
            extract.return_value=dict(title="a/b",__post_extractor=lambda:dict(
                comments=[dict(author="我",text="文字",cookie="SECRET",url="SECRET")]*120))
            w.run(dict(operation="download_comments",url=URL,stage=folder))
            self.assertFalse(extract.call_args.kwargs["download"])
            self.assertTrue(engine.call_args.args[0]["getcomments"])
            result=(Path(folder)/case.events[-1][1]["filename"]).read_text("utf8")
            self.assertNotIn("SECRET",result)
            self.assertEqual(len(json.loads(result)["comments"]),100)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg")
    def test_interrupted_stream(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            binary=Path(shutil.which("ffmpeg"))
            content=subprocess.check_output([str(binary),"-v","error","-f","lavfi","-i",
                "testsrc2=size=160x90:rate=10","-f","lavfi","-i","sine=frequency=300","-t","9",
                "-c:v","libx264","-preset","ultrafast","-g","10","-c:a","aac","-f","mpegts","pipe:1"])
            calls=[]
            class Stream(http.server.BaseHTTPRequestHandler):
                def log_message(self,*args):
                    pass
                def do_GET(self):
                    start=int(self.headers.get("Range","bytes=0-").split("=")[1].split("-")[0])
                    calls.append(start)
                    if len(calls)==1:
                        self.send_error(503)
                        return
                    self.send_response(206)
                    self.send_header("Content-Range",f"bytes {start}-{len(content)-1}/{len(content)}")
                    self.send_header("Content-Length",str(len(content)-start))
                    self.send_header("Accept-Ranges","bytes")
                    self.end_headers()
                    self.wfile.write(content[start:len(content)//3 if len(calls)==2 else None])
            with http.server.ThreadingHTTPServer(("127.0.0.1",0),Stream) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    live._capture(["-protocol_whitelist","http,tcp",*live.RECONNECT,"-i",
                        f"http://127.0.0.1:{server.server_port}/live.ts"],root,"test.mp4",6,binary.parent)
                    self.assertIn(len(content)//3,calls)
                finally:
                    server.shutdown()
                    thread.join()
