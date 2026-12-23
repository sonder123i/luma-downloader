from unittest import TestCase

from link_downloader.link_input import LinkCandidate
from link_downloader.media_presentation import MediaPresentation
from link_downloader.result_tools import corrected_candidate, detail_text, extra_details, recovery


class Actions(TestCase):
    def test_host_matching(self):
        for host, action in (("m.bilibili.com", "bili"), ("b23.tv", "bili"),
                             ("youtu.be", "youtube"), ("youtube.com.invalid", ""),
                             ("notbilibili.com", "")):
            c = LinkCandidate(1, "video", "https://" + host + "/watch")
            self.assertEqual(recovery(c, "需要登录")[0], action)

    def test_video_errors(self):
        c = LinkCandidate(1, "video", "https://example.org/")
        for message, action in [("HTTP 404", "edit"), ("HTTP 412", "wait"),
                                ("HTTP 429", "wait"), ("网络超时", "network")]:
            self.assertEqual(recovery(c, message)[0], action)

    def test_expired_is_not_password(self):
        c = LinkCandidate(1, "quark", "https://pan.quark.cn/s/test")
        self.assertEqual(recovery(c, "此分享需要提取码。")[0], "code")
        self.assertEqual(recovery(c, "提取码不正确，请重新输入。")[0], "code")
        self.assertEqual(recovery(c, "分享已取消或过期，请换一条链接。")[0], "edit")
        self.assertEqual(recovery(c, "解析失败，请检查链接或提取码后重试。")[0], "")

    def test_correct_one(self):
        for source in ("quark", "baidu", "pan123"):
            c = LinkCandidate(4, source, "https://example.org/", "old")
            fixed = corrected_candidate(c, " Ab93 ")
            self.assertEqual(fixed.password, "Ab93")
            self.assertEqual(c.password, "old")
            self.assertEqual(fixed.url, c.url)
            self.assertNotIn("Ab93", repr(fixed))
            for invalid in ("", "a b", "提取码：1234", "x"*33):
                with self.assertRaises(ValueError):
                    corrected_candidate(c, invalid)

    def test_mega(self):
        c = LinkCandidate(2, "mega", "https://mega.nz/file/example")
        self.assertEqual(corrected_candidate(c, "#" + "q"*22).password, "q"*22)
        with self.assertRaises(ValueError):
            corrected_candidate(c, "1234")

    def test_metadata(self):
        extra = extra_details(dict(description="A\nB", tags=["tag", "https://invalid/"],
                                   vcodec="avc1", tbr=500.5))
        item = MediaPresentation(title="T", row_id="01", revision=3, state="ready", **extra)
        txt = detail_text(item, "1:03", "约 1 MB")
        for value in ("A B", "tag", "avc1", "500.5 kb/s", "1:03", "约 1 MB"):
            self.assertIn(value, txt)
        self.assertNotIn("https", txt)

    def test_unknowns(self):
        for value in ("token=1234", "http://example.org/", None, {"x":1}):
            self.assertFalse(any(extra_details(dict(description=value, tbr=float('nan'),
                                                    tags=[value], vcodec="none")).values()))
