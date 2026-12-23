"""Regression tests for upstream v2.9.2 parity Batches A, B and C."""

import json
import unittest
from unittest import mock

from link_downloader import (
    bilibili_opus,
    douyin_gallery,
    ffprog,
    link_input,
    web_media,
    worker,
    xiaohongshu_gallery,
)


class BatchATests(unittest.TestCase):
    def test_sniff_ext_magic_bytes(self):
        self.assertEqual(web_media.sniff_ext(b"\xff\xd8\xff\xe0" + b"\x00" * 12), ".jpg")
        self.assertEqual(web_media.sniff_ext(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8), ".png")
        self.assertEqual(web_media.sniff_ext(b"RIFF\x00\x00\x00\x00WEBP\x00\x00\x00\x00"), ".webp")
        self.assertEqual(web_media.sniff_ext(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00"), ".heic")
        self.assertEqual(web_media.sniff_ext(b"\x00\x00\x00\x18ftypavif\x00\x00\x00\x00"), ".avif")
        self.assertEqual(web_media.sniff_ext(b"\x00\x00\x00\x18ftypqt  \x00\x00\x00\x00"), ".mov")
        self.assertEqual(web_media.sniff_ext(b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00"), ".mp4")
        self.assertEqual(web_media.sniff_ext(b"\x1a\x45\xdf\xa3" + b"\x00" * 12), ".webm")
        self.assertEqual(web_media.sniff_ext(b"not-media"), "")

    def test_xhs_mobile_notedata_fallback_parses_images_and_live(self):
        nid = "6b000061000000002b012b79"
        login_html = "<html><title>登录</title>window.__INITIAL_STATE__={}</html>"
        mobile_state = {
            "noteData": {
                "data": {
                    "noteData": {
                        "noteId": nid,
                        "type": "normal",
                        "title": "圣诞测试",
                        "imageList": [{
                            "fileId": "f1",
                            "url": "https://sns-img-bd.xhscdn.com/a/1.jpg",
                            "livePhoto": True,
                            "stream": {"h264": [{"masterUrl": "https://sns-video-bd.xhscdn.com/v/1.mp4"}]},
                        }],
                    }
                }
            }
        }
        mobile_html = f"<script>window.__INITIAL_STATE__={json.dumps(mobile_state)}</script>"
        ref = xiaohongshu_gallery.PostRef(nid, f"https://www.xiaohongshu.com/explore/{nid}")
        calls = []

        def fake_page(_ref, _ctx=None, *, discovery=False, mobile=False):
            calls.append((discovery, mobile))
            return mobile_html if (discovery and mobile) else login_html

        with mock.patch.object(xiaohongshu_gallery, "_note_page", side_effect=fake_page):
            title, items = xiaohongshu_gallery._read_gallery(ref, None)
        self.assertEqual(calls, [(False, False), (True, True)])
        self.assertEqual(title, "圣诞测试")
        self.assertEqual([it["kind"] for it in items], ["image", "live"])


class BatchBTests(unittest.TestCase):
    def test_bilibili_opus_ref_and_extract_images(self):
        self.assertEqual(
            bilibili_opus.opus_ref("https://t.bilibili.com/123456").canonical_url,
            "https://www.bilibili.com/opus/123456",
        )
        self.assertEqual(
            bilibili_opus.opus_ref("https://www.bilibili.com/read/cv98765").canonical_url,
            "https://www.bilibili.com/read/cv98765/",
        )
        self.assertIsNone(bilibili_opus.opus_ref("https://evil.example/opus/123"))
        state = {
            "detail": {
                "basic": {"title": "测试图文 - 哔哩哔哩"},
                "modules": [
                    {
                        "module_content": {
                            "paragraphs": [{
                                "pic": {"pics": [{"url": "//i0.hdslb.com/bfs/1.jpg@100w.webp", "live_url": "//v.hdslb.com/1.mp4"}]}
                            }]
                        }
                    },
                    {
                        "module_top": {
                            "display": {"album": {"pics": [{"url": "https://i0.hdslb.com/bfs/1.jpg"}]}}
                        }
                    },
                ],
            }
        }
        html = f"window.__INITIAL_STATE__={json.dumps(state)};"
        title, images = bilibili_opus.parse_opus_html(html, "123456")
        self.assertEqual(title, "测试图文")
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["url"], "https://i0.hdslb.com/bfs/1.jpg")
        self.assertEqual(images[0]["live_url"], "https://v.hdslb.com/1.mp4")

    def test_bilibili_pcdn_sorted_last_with_official_mirrors(self):
        pcdn = "https://xy12x34x56x78.mcdn.bilivideo.cn:8082/upgcxcode/12/34/56.m4s"
        official = "https://upos-sz-estgoss.bilivideo.com/upgcxcode/12/34/56.m4s"
        cands = worker._bili_url_candidates(pcdn, [official])
        self.assertEqual(cands[0], official)
        self.assertEqual(cands[-1], pcdn)
        self.assertIn("https://upos-sz-mirrorali.bilivideo.com/upgcxcode/12/34/56.m4s", cands)

    def test_bare_bv_and_ed2k_ftp_messages(self):
        items = link_input.parse_links("BV1xx411c7mD")
        self.assertEqual(len(items), 1)
        self.assertIsInstance(items[0], link_input.LinkCandidate)
        self.assertEqual(items[0].url, "https://www.bilibili.com/video/BV1xx411c7mD")
        dup = link_input.parse_links("https://www.bilibili.com/video/BV1xx411c7mD BV1xx411c7mD")
        self.assertEqual(len(dup), 1)
        ed2k = link_input.parse_links("ed2k://|file|a.mp4|100|abc|/")
        self.assertIn("电驴", ed2k[0].message)
        ftp = link_input.parse_links("ftp://example.com/a.mp4")
        self.assertIn("FTP", ftp[0].message)

    def test_proxy_and_x_sensitive_diagnostics(self):
        code, text = worker.download_diagnostic(
            Exception("Connection timed out"), "inspect", {"url": "https://www.youtube.com/watch?v=abc"}
        )
        self.assertEqual(code, "network")
        self.assertIn("代理/VPN", text)
        code2, text2 = worker.download_diagnostic(
            Exception("No video could be found in this tweet"), "inspect", {"url": "https://x.com/u/status/1"}
        )
        self.assertEqual(code2, "login_required")
        self.assertIn("敏感内容", text2)


class BatchCTests(unittest.TestCase):
    def test_douyin_empty_shell_retries_and_cover_avoids_300x400(self):
        ref = douyin_gallery.PostRef("7000000000000000001", "https://www.douyin.com/note/7000000000000000001")
        good = {"loaderData": {"p": {"videoInfoRes": {"item_list": [{"aweme_id": ref.post_id, "desc": "ok"}]}}}}
        with mock.patch.object(douyin_gallery, "_share_page", return_value="<html></html>"), \
             mock.patch.object(douyin_gallery, "_router_data", side_effect=[
                 douyin_gallery.GalleryError(douyin_gallery.NO_DATA), good
             ]), \
             mock.patch.object(douyin_gallery.time, "sleep"):
            item = douyin_gallery._read_item(ref)
        self.assertEqual(item["desc"], "ok")

        video = {
            "cover": {"uri": "u1", "url_list": ["https://p1.douyinpic.com/300x400.jpg"]},
            "origin_cover": {"uri": "u2", "url_list": ["https://p1.douyinpic.com/orig.jpg"]},
        }
        chosen = douyin_gallery._best_cover(video, lambda k: video.get(k, {}).get("url_list", []))
        self.assertEqual(chosen, "https://p1.douyinpic.com/orig.jpg")

    def test_ffprog_fraction_eta_and_formatting(self):
        self.assertAlmostEqual(ffprog.fraction("out_time_us=5000000\n", 10.0, None), 0.5)
        self.assertAlmostEqual(ffprog.fraction("total_size=500\n", None, 1000), 0.5)
        clock = [0.0]
        eta = ffprog.Eta(now=lambda: clock[0])
        self.assertIsNone(eta.update(0.1))
        clock[0] = 1.0
        left = eta.update(0.3)
        self.assertEqual(left, 4)
        self.assertIn("30%", ffprog.post_text(0.3, left))
        self.assertEqual(ffprog.left_text(65), "1 分 5 秒")


if __name__ == "__main__":
    unittest.main()
