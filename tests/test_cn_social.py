import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from link_downloader import web_media as web, social_media as social
from link_downloader.link_page import page_reopen_url
import test_m4_platform_ui as base
from test_m4_platforms import response

WX="https://mp.weixin.qq.com/s/abc"
CH="https://channels.weixin.qq.com/platform/post/123"
WB="https://m.weibo.cn/status/123"
CDN="https://f.video.weibocdn.com/v/abc.mp4"
V="https://mpvideo.qpic.cn/x/sample.mp4"
F="https://finder.video.qq.com/long/path/1234"


def inspect(page,html):
    with patch.object(web,"_request",return_value=response(html)) as req:
        items=web.inspect_page(page)[1]
        req.assert_called_once()
        return items


def data(mime="video/mp4",status=200):
    r=Mock(status=status,headers={"content-type":mime},content_length=4)
    r.body_chunks.return_value=iter([b"data"])
    return r


class Social(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def one(self,page,url):
        return inspect(page,f'<video src="{url}"></video>')[0]["url"]

    def test_signed(self):
        ref=self.one(WB,CDN+"?token=private1&vid=123")
        self.assertNotIn("private1",ref)
        self.assertNotIn("weibocdn",ref)
        new=CDN+"?token=private2&vid=123"
        with patch.object(web,"_request",side_effect=[response('<video src="'+new+'"></video>'),data()]) as req:
            name=web.download_media(ref,self.root)
            self.assertEqual(req.call_args.args[0].url,new)
        self.assertEqual(name,"abc.mp4")
        self.assertEqual((self.root/name).read_bytes(),b"data")

    def test_changed(self):
        ref=self.one(WB,CDN+"?vid=1")
        with patch.object(web,"_request",return_value=response('<video src="'+CDN+'?vid=2"></video>')) as req:
            with self.assertRaisesRegex(web.WebMediaError,"重新解析"):
                web.download_media(ref,self.root)
            req.assert_called_once()

    def test_extensionless(self):
        for page,tag,url,mime,suffix in [(CH,"video",F+"?token=new","video/mp4",".mp4"),
                (WX,"mpvoice","/mp/voice?action=getvoice&amp;mediaid=ab","audio/mpeg",".mp3")]:
            html=f'<{tag} data-src="{url}"></{tag}>'
            ref=inspect(page,html)[0]["url"]
            with patch.object(web,"_request",side_effect=[response(html),data(mime)]):
                name=web.download_media(ref,self.root)
            self.assertTrue(name.endswith(suffix))
            self.assertNotIn("token",name)

    def test_mime(self):
        ref=self.one(CH,F)
        for mime in ("text/html","audio/mpeg","video/unknown"):
            with patch.object(web,"_request",side_effect=[response(f'<video src="{F}">'),data(mime)]):
                with self.assertRaises(web.WebMediaError):
                    web.download_media(ref,self.root)
        self.assertFalse(list(self.root.iterdir()))

    def test_expired(self):
        # Stage 1: a plain 403 with no explicit expiry timestamp is an access
        # denial, not an expired address, so the public page is not re-read.
        ref=self.one(WX,V)
        with patch.object(web,"_request",side_effect=[response(f'<video src="{V}">'),data(status=403)]) as req:
            with self.assertRaisesRegex(web.WebMediaError,"拒绝访问") as caught:
                web.download_media(ref,self.root)
            self.assertNotIn("过期",str(caught.exception))
            self.assertEqual(req.call_count,2)
        self.assertFalse(list(self.root.iterdir()))

    def test_explicit_expiry_403_and_410(self):
        # 403 is treated as expired only with one explicit, already-past expiry
        # timestamp in the media address; 410 is always expired. Both re-read
        # the public page once and then use the refreshed address.
        old=V+"?expires=1500000000"
        new=V+"?expires=2000000000"
        for index, (status, first, second) in enumerate(((403,old,new),(410,old,old),(410,V,V))):
            with self.subTest(status=status, index=index):
                root=self.root/f"case-{index}"
                root.mkdir(parents=True)
                ref=self.one(WX,first)
                with patch.object(web,"_request",side_effect=[
                        response(f'<video src="{first}">'),data(status=status),
                        response(f'<video src="{second}">'),data()]) as req:
                    name=web.download_media(ref,root)
                self.assertEqual(name,"sample.mp4")
                self.assertEqual((root/name).read_bytes(),b"data")
                self.assertEqual(req.call_count,4)
                self.assertEqual(req.call_args.args[0].url,second)

    def test_second_expiry_stops_and_future_or_ambiguous_403_is_denied(self):
        old=V+"?expires=1500000000"
        ref=self.one(WX,old)
        with patch.object(web,"_request",side_effect=[
                response(f'<video src="{old}">'),data(status=403),
                response(f'<video src="{old}">'),data(status=403)]) as req:
            with self.assertRaisesRegex(web.WebMediaError,"过期"):
                web.download_media(ref,self.root)
            self.assertEqual(req.call_count,4)
        for address in (V+"?expires=2000000000", V+"?expires=1500000000&expire=1500000000"):
            with self.subTest(address=address):
                ref=self.one(WX,address)
                with patch.object(web,"_request",side_effect=[
                        response(f'<video src="{address}">'),data(status=403)]) as req:
                    with self.assertRaisesRegex(web.WebMediaError,"拒绝访问"):
                        web.download_media(ref,self.root)
                    self.assertEqual(req.call_count,2)

    def test_ordinary(self):
        raw=f'<video data-src="{V}"></video><video src="/v.mp4?token=t"></video>'
        self.assertEqual(inspect("https://example.org/plain",raw),[])
        self.assertEqual(len(inspect(WX,raw)),2)

    def test_structured(self):
        block=json.dumps({"@graph":[{"@type":"VideoObject","name":"演示","contentUrl":V},
                                      {"@type":"AudioObject","contentUrl":"/a.mp3"}]},ensure_ascii=True)
        html=f'<script type="application/ld+json">{block}</script><script type="application/ld+json">bad</script>'
        result=inspect(WX,html)
        self.assertEqual([x["media_kind"] for x in result],["video","audio"])
        self.assertEqual(result[0]["title"],"演示")
        self.assertFalse(inspect(WX,html.replace("application/ld+json","text/javascript")))

    def test_dedup(self):
        items=inspect(WB,f'<video src="{CDN}?sign=a"></video><meta property="og:video" content="{CDN}?sign=b">')
        self.assertEqual(len(items),1)

    def test_block(self):
        for url in [CDN,V.replace("qpic.cn","qpic.cn.bad.test"),V.replace("https:","http:"),
                    V.replace("https://","https://x@"),V.replace(".cn/",".cn:8443/"),
                    V.replace(".mp4",".m3u8"),V+"?decryptkey=x","https://127.0.0.1/movie.mp4"]:
            self.assertEqual(inspect(WX,f'<video src="{url}">'),[],url)

    def test_query(self):
        p="https://mp.weixin.qq.com/s?__biz=abc&mid=123&idx=1&sn=xyz&session=private"
        ref=self.one(p,V)
        self.assertNotIn("private",ref)
        self.assertIn("mid=123",ref)
        self.assertNotIn("private",page_reopen_url(p))
        self.assertEqual(web.normalize_media_url(ref,"video",p),ref)

    def test_wrong_page(self):
        ref=self.one(WB,CDN)
        self.assertIsNone(web.normalize_media_url(ref,"video",WB+"4"))
        self.assertIsNone(web.normalize_media_url(ref,"audio",WB))
        self.assertIsNone(web.normalize_media_url(ref+"x","video",WB))
        with patch.object(web,"_request") as req:
            with self.assertRaises(web.WebMediaError):
                web.download_media(ref.replace(WB,"https://example.org/path"),self.root)
            req.assert_not_called()

    def test_redirect(self):
        redirect=Mock(status=302,headers={"location":"https://bad.test/other.mp4"})
        ref=self.one(WX,V)
        with patch.object(web,"_request",side_effect=[response(f'<video src="{V}">'),redirect]) as req:
            with self.assertRaises(web.WebMediaError):
                web.download_media(ref,self.root)
            self.assertEqual(req.call_count,2)


class UI(unittest.TestCase):
    setUpClass=classmethod(base.Routing.setUpClass.__func__)
    setUp=base.Routing.setUp
    start=base.Routing.start

    def test_queue(self):
        p=self.start(WB+"?track=private")
        p.video_parsed(dict(kind="error",text="unsupported"))
        rows=inspect(WB,f'<video src="{CDN}?token=secret">')
        p.video_parsed(dict(kind="result",entries=rows,title="示例"))
        e=p.entries[0]
        self.assertEqual(e["status"],"ready")
        self.assertFalse(e["checked_indexes"])
        self.assertNotIn("private",e["row"].text(2))
        e["checked_indexes"]={1}
        p.add_entry(e)
        args=p.video.enqueue.call_args.kwargs
        self.assertIn(social.MARKER,args["url"])
        self.assertNotIn("secret",repr(args))
        self.assertNotIn("private",repr(p.history.record_parsed.call_args))

class Transfer(unittest.TestCase):
    def test_real_http_and_retry(self):
        import socket, threading, wave, io, math, struct
        from http.server import BaseHTTPRequestHandler,HTTPServer
        buf=io.BytesIO()
        with wave.open(buf,"wb") as f:
            f.setparams((1,2,8000,0,"NONE",""))
            f.writeframes(b"".join(struct.pack("<h",int(12000*math.sin(i*0.34))) for i in range(8000)))
        payload=buf.getvalue()
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                requests.append((self.headers["Host"],self.path))
                status=200
                if self.path=="/s/abc":
                    sig="new" if len(requests)>3 else "old"
                    body=f'<audio src="https://mpaudio.qpic.cn/public/record.wav?sign={sig}"></audio>'.encode()
                    mime="text/html"
                else:
                    if self.path.endswith("=old"):
                        status=403
                    body=payload if status==200 else b"expired"
                    mime="audio/wav"
                self.send_response(status)
                self.send_header("Content-Type",mime)
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        with HTTPServer(("127.0.0.1",0),Handler) as srv, tempfile.TemporaryDirectory() as root:
            thread=threading.Thread(target=srv.serve_forever,args=(0.02,),daemon=True)
            thread.start()
            try:
                with patch.object(web,"_connect",side_effect=lambda *a,**kw:socket.create_connection(srv.server_address,3)):
                    task=web.run(dict(operation="inspect_web_media",url=WX))["entries"][0]["url"]
                    req=dict(operation="download_web_media",url=task,stage=root,resume_id="b"*32)
                    # Stage 1: a plain 403 without an explicit expiry timestamp is an
                    # access denial; nothing is written and the refreshed address on
                    # the next run is used without reusing unverified bytes.
                    with self.assertRaisesRegex(web.WebMediaError,"拒绝访问"):
                        web.run(req)
                    self.assertFalse(list(Path(root).iterdir()))
                    self.assertEqual(requests,[("mp.weixin.qq.com","/s/abc"),
                                                ("mp.weixin.qq.com","/s/abc"),
                                                ("mpaudio.qpic.cn","/public/record.wav?sign=old")])
                    result=web.run(req)
                    output=Path(root)/result["filename"]
                    self.assertEqual(output.read_bytes(),payload)
                    with wave.open(str(output)) as f:
                        self.assertEqual(f.getnframes(),8000)
                    self.assertEqual(requests[3],("mp.weixin.qq.com","/s/abc"))
                    self.assertEqual(requests[-1],("mpaudio.qpic.cn","/public/record.wav?sign=new"))
                    self.assertNotIn("sign=",repr((req,result)))
            finally:
                srv.shutdown()
                thread.join(2)
