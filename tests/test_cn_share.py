import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch
import test_telegram_dialog as tg
from link_downloader import domestic_share as d, web_media as w
from link_downloader.link_page import LinkPage
from link_downloader.link_input import InputIssue, LinkCandidate, parse_with_bt

B="https://b23.tv/AbCdEf"
X="https://xhslink.com/a/xyz"
K="https://v.kuaishou.com/abc"
D="https://v.douyin.com/XYZ/"
NOTE="https://www.xiaohongshu.com/explore/"+"a"*24
BV="https://www.bilibili.com/video/BV1N1CJzxEw"
WX="https://mp.weixin.qq.com/s/demo"
WB="https://m.weibo.cn/status/123456"

class Shares(TestCase):
    def test_mixed_share_import(self):
        path = Path(__file__).parent / "fixtures" / "share-import.json"
        sample = json.loads(path.read_text(encoding="utf-8"))
        actual = parse_with_bt("\r\n".join(sample["lines"]))
        self.assertEqual(len(actual), len(sample["expected"]))
        for item, expected in zip(actual, sample["expected"], strict=True):
            if "code" in expected:
                self.assertIsInstance(item, InputIssue)
                self.assertEqual((item.line, item.code), (expected["line"], expected["code"]))
                for marker in ("Qk34", "Qk56"):
                    self.assertNotIn(marker, item.message)
            else:
                self.assertEqual(item, LinkCandidate(**expected))

    def test_only_equivalent_short_links_merge(self):
        for url in (B, D, K, X):
            http = url.replace("https://", "http://")
            for first, second in ((url, http), (http, url)):
                with self.subTest(first=first):
                    self.assertEqual(parse_with_bt(first + " " + second),
                                     (LinkCandidate(1, "video", url),))
            self.assertEqual(len(parse_with_bt(http + "?p=1 " + url + "?p=2")), 2)
        for host in ("example.org", "b23.tv.example.org", "b23.tv:8080"):
            self.assertEqual(len(parse_with_bt(f"http://{host}/abc https://{host}/abc")), 2)

    def resolve(self,src,*targets):
        replies=[MagicMock(status=302,headers={"location":v}) for v in targets]
        with patch.object(w,"_request",side_effect=replies):
            try:
                return d.expand(src)
            finally:
                for r in replies:
                    r.close.assert_called_once()

    def test_bili(self):
        self.assertEqual(self.resolve(B,BV+"?p=3&share_source=x"),BV+"/?p=3")
        self.assertEqual(self.resolve(B,BV),BV)
        with self.assertRaises(w.WebMediaError):
            self.resolve(B,BV+"?p=2&p=1")

    def test_space(self):
        self.assertEqual(self.resolve(B,"https://space.bilibili.com/123456/video"),"https://space.bilibili.com/123456/video")

    def test_notes(self):
        self.assertEqual(self.resolve(X,"/a/next",NOTE+"?track=1&xsec_token=abc"),NOTE+"?xsec_token=abc")

    def test_douyin(self):
        for kind in ("video","note","mix","series"):
            url="https://www.douyin.com/"+kind+"/123456789"
            self.assertEqual(self.resolve(D,url+"?tracking=id"),url)

    def test_kuaishou(self):
        self.assertEqual(self.resolve(K,"https://c.kuaishou.com/fw/photo/Abc?fid=1"),
                         "https://www.kuaishou.com/short-video/Abc")

    def test_reject(self):
        for v in ["http://b23.tv/ok","https://b23.tv:444/foo","https://b23.tv.evil.test/x","https://user@b23.tv/foo"]:
            self.assertIsNone(d.platform(v))
        for v in [X,B,"https://127.0.0.1/xx",NOTE,"http://www.bilibili.com/video/BVabc",BV+"\nabc"]:
            with self.assertRaises(w.WebMediaError):
                self.resolve(B,v)

    def test_max(self):
        with self.assertRaises(w.WebMediaError):
            self.resolve(B,"/a","/b","/c","/d")

    def test_social(self):
        for page in [WX,WB]:
            target=w._parse_target(page,allow_query=True,message="bad")
            reply=MagicMock(status=200,headers={"content-type":"text/html"},content_length=None)
            reply.body_chunks.return_value=[b'<meta property="og:video" content="/one.mp4"><meta property="og:audio" content="/two.mp3"><meta property="og:video" content="https://other.test/no.mp4"><video src="/one.mp4">']
            with patch.object(w,"_follow",return_value=(target,reply)):
                self.assertEqual([x["media_kind"] for x in w.inspect_page(page)[1]],["video","audio"])
        self.assertFalse(w.social_site("https://mp.weixin.qq.com.example/s/demo"))

class Routes(TestCase):
    setUpClass=classmethod(tg.TelegramTests.setUpClass.__func__)
    def page(self,text):
        p=LinkPage(MagicMock(writable=True),MagicMock(operation=""),MagicMock(error=""),
                   job=MagicMock(active=False),download_dir=".")
        self.addCleanup(p.close)
        p.text.setPlainText(text)
        p.identify()
        return p

    def test_http_paste(self):
        p=self.page("复制打开小红书 http://xhslink.com/a/xyz ，查看笔记")
        p.job.start_share.assert_called_once_with(X)

    def test_repeated_share_does_not_start_twice(self):
        p = self.page("http://b23.tv/AbCdEf\n" + B)
        p.video_parsed(dict(kind="error", text="expired"))
        p.job.start_share.assert_called_once_with(B)
        self.assertEqual(len(p.entries), 1)

    def test_retry(self):
        p=self.page(D)
        p.video_parsed(dict(kind="result",expanded_url="https://www.douyin.com/note/1234567"))
        self.assertEqual(p.entries[0]["mode"],"gallery")
        p.video_parsed(dict(kind="error",text="expired"))
        p._retry_indexes([0])
        self.assertEqual(p.job.start_share.call_count,2)
        self.assertEqual(p.entries[0]["candidate"].url,D)

    def test_batch(self):
        p=self.page(B+"\n"+D)
        p.job.start_share.assert_called_once_with(B)
        p.video_parsed(dict(kind="result",expanded_url=BV+"?p=2"))
        p.job.start_parts.assert_called_once_with(BV+"/?p=2")
        self.assertEqual(p.entries[0]["candidate"].line,1)

    def test_xhs(self):
        p=self.page(X)
        p.video_parsed(dict(kind="result",expanded_url=NOTE+"?xsec_token=abc"))
        self.assertEqual(p.entries[0]["mode"],"xiaohongshu")
        self.assertNotIn("token",p.entries[0]["row"].text(2))
        self.assertEqual(p.job.start.call_args.kwargs["context_url"],NOTE+"?xsec_token=abc")

    def test_wrong_redirect_continues(self):
        p=self.page(D+"\n"+K)
        p.video_parsed(dict(kind="result",expanded_url=BV))
        self.assertEqual(p.entries[0]["status"],"failed")
        p.video_parsed(dict(kind="result",expanded_url="https://c.kuaishou.com/fw/photo/abc"))
        self.assertEqual(p.entries[1]["mode"],"kuaishou")

    def test_html(self):
        p=self.page(D)
        p.video_parsed(dict(kind="result",expanded_url=""))
        p.job.start_share.assert_called_once()
        p.job.start.assert_called_once_with("inspect",D)

    def test_social(self):
        p=self.page(WX)
        p.video_parsed(dict(kind="error",text="unsupported"))
        p.job.start.assert_called_with("inspect_web_media",WX)
        p.video_parsed(dict(kind="result",entries=[]))
        self.assertIn("微信公众号",p.entries[0]["message"])
