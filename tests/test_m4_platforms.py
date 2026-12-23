import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import quote
from link_downloader import douyin_series as ds, live_capture as live, web_media as web

SHORT="https://www.iesdouyin.com/share/playlet/detail/1234567890123456789"
MIX="https://www.douyin.com/collection/1234567890123456789"
WX="https://channels.weixin.qq.com/platform/post/123"
LIVE="https://www.twitch.tv/fixture"
STREAM="https://video-edge.ttvnw.net/fixture.m3u8"


def response(html):
    r=Mock(status=200,content_length=len(html.encode()),headers={"content-type":"text/html"})
    r.body_chunks.return_value=[html.encode()]
    return r


class PublicList(unittest.TestCase):
    def test_routes(self):
        for url in (MIX+"?a=1",SHORT,SHORT+"/","https://www.iesdouyin.com/share/mix/123456789"):
            self.assertNotIn("?",ds.reference(url)[2])
        for url in (MIX.replace("douyin.com","douyin.com.fake"), MIX+"/more",MIX.replace("https","http"),
                    "https://www.douyin.com/video/123456","https://v.douyin.com/123456/"):
            self.assertIsNone(ds.reference(url))

    def test_public_router(self):
        rows=[dict(aweme_id="123456789",desc="首集"),dict(aweme_id="123456789"),
              dict(aweme_id="123456780",need_pay=True),dict(aweme_id="123456782",series_id="other"),
              dict(aweme_id="123456781",episode_no=7,title="末集"),dict(url="https://example.org")]
        page=dict(series_info=dict(series_id=ds.reference(SHORT)[1],series_name="短剧"),
                  episode_list=rows)
        resp=response("window._ROUTER_DATA = "+json.dumps(dict(loaderData=page))+";")
        with patch.object(web,"open_public",return_value=(None,resp)):
            title,rows=ds.inspect(SHORT)
        self.assertEqual(title,"短剧")
        self.assertEqual([r["id"] for r in rows],["123456789","123456781"])
        self.assertEqual(rows[-1]["title"],"第 7 集 末集")
        resp.close.assert_called_once()

    def test_render_data(self):
        data=dict(mixId=ds.reference(MIX)[1],awemeList=[dict(awemeId="123456789")])
        html='<script id="RENDER_DATA">'+quote(json.dumps(data))+'</script>'
        self.assertEqual(len(ds.parse(html,ds.reference(MIX))[1]),1)
        with self.assertRaises(ds.gallery.GalleryError):
            ds.parse(html,ds.reference(SHORT))

    def test_untrusted_rows(self):
        self.assertEqual(ds.clean_rows([dict(id="https://example.org")]),[])
        self.assertEqual(ds.clean_rows([dict(id="123456789",url="bad")])[0]["url"],
                         "https://www.douyin.com/video/123456789")
        self.assertEqual(ds.clean_rows([{}]*1001),[])

    def test_channels(self):
        body='<meta property="og:video" content="/a.mp4"><meta property="og:video" content="https://example.org/b.mp4">'
        for url,n in ((WX,1),(WX.replace("qq.com","qq.com.example.org"),0)):
            with patch.object(web,"_follow",side_effect=lambda t,**kw:(t,response(body))):
                _,entries=web.inspect_page(url)
                self.assertEqual(len(entries),n)
                if entries:
                    self.assertEqual(entries[0]["url"],"https://channels.weixin.qq.com/a.mp4")


class LiveTests(unittest.TestCase):
    def test_sources(self):
        for page,stream in ((LIVE,STREAM),("https://www.youtube.com/watch?v=1","https://test.googlevideo.com/live"),
                            ("https://live.bilibili.com/123","https://cdn.bilivideo.com/a.flv")):
            info=dict(is_live=True,formats=[dict(url=stream,height=h) for h in (720,1080)])
            self.assertEqual(live.choices(page,info)[0],(1080,stream))
            self.assertFalse(live.choices(page,dict(info,is_live=False)))

    def test_rejections(self):
        for url in ("https://ttvnw.net.example.org/x","https://127.0.0.1/live","file:///x",
                    "https://u@ttvnw.net/x","http://edge.ttvnw.net/x"):
            self.assertFalse(live.choices(LIVE,dict(is_live=True,url=url,height=720)))
        for k,v in (("has_drm",True),("acodec","none"),("vcodec","none"),("fragments",[{}])):
            self.assertFalse(live.choices(LIVE,dict(is_live=True,url=STREAM,height=720,**{k:v})))

    def test_limits(self):
        for n in (None,True,0,61,360*60+60,"60"):
            self.assertFalse(live.valid(n))
        self.assertTrue(live.valid(60))
        self.assertTrue(live.valid(21600))

    def test_changed_quality(self):
        with self.assertRaises(live.LiveError):
            live.record(dict(url=LIVE,live_seconds=60,height=1080),
                        dict(is_live=True,url=STREAM,height=720),Path("."))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg")
    def test_mp4_roundtrip(self):
        folder=Path(shutil.which("ffmpeg")).parent
        with tempfile.TemporaryDirectory() as d:
            stage=Path(d)
            src=stage/"live.mp4"
            subprocess.run([shutil.which("ffmpeg"),"-v","error","-f","lavfi","-i",
                "testsrc2=size=160x90:rate=8","-f","lavfi","-i","sine=frequency=440",
                "-t","64","-c:v","mpeg4","-c:a","aac",str(src)],check=True)
            name=live._capture(["-i",str(src)],stage,"定时.mp4",60,folder)
            live.validate(stage/name,60,folder)
            with self.assertRaises(live.LiveError):
                live._capture(["-i",str(src)],stage,"short.mp4",120,folder)
            self.assertEqual(set(stage.iterdir()),{src,stage/name})

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg")
    def test_hls_over_loopback(self):
        import functools
        import http.server
        import threading
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):
                pass
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=Path(shutil.which("ffmpeg")).parent
            subprocess.run([shutil.which("ffmpeg"),"-v","error","-f","lavfi","-i",
                            "testsrc2=size=160x90:rate=10","-f","lavfi","-i","sine=frequency=300",
                            "-t","9","-c:v","libx264","-preset","ultrafast","-g","10","-c:a","aac",
                            "-f","hls","-hls_time","1","-hls_list_size","0",str(root/"demo.m3u8")],check=True)
            server=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Quiet,directory=tmp))
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                name=live._capture(["-protocol_whitelist","http,tcp",*live.RECONNECT,"-i",
                                    f"http://127.0.0.1:{server.server_port}/demo.m3u8"],
                                   root,"hls.mp4",6,folder)
                live.validate(root/name,6,folder)
            finally:
                server.shutdown()
                thread.join()
                server.server_close()
