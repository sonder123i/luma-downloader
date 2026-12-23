"""Public mobile sharing pages, without requests to real platforms."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from link_downloader import douyin_gallery as douyin, link_input, web_media as web

WX = "https://weixin.qq.com/sph/Example123"
LANDING = "https://channels.weixin.qq.com/finder-preview/pages/sph?id=Example123"
VIDEO = "https://www.douyin.com/video/1234"
PLAY = "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=abc"


def response(mime="text/html", body=b""):
    res = Mock(status=200, headers={"content-type": mime}, content_length=len(body))
    res.body_chunks.return_value = iter([body])
    return res


def redirect(url):
    return Mock(status=302, headers={"location": url})


def share(video_id="1234", playback=PLAY):
    item = {"aweme_id": video_id, "desc": "游艇", "author": {"nickname": "作者"},
            "video": {"duration": 912575, "height": 2160, "play_addr": {"url_list": [playback]},
                      "cover": {"url_list": ["https://pic.douyinpic.com/cover.jpeg"]}}}
    return "window._ROUTER_DATA = " + json.dumps({
        "loaderData": {"post": {"videoInfoRes": {"item_list": [item]}}}
    })


class MobileShares(unittest.TestCase):
    def test_markdown_and_escaped_input(self):
        items = link_input.parse_links(
            r"复制 https\://v.douyin.com/Abc123/ 打开" + f"\n[{WX}]({WX})\n[看视频]({VIDEO})"
        )
        self.assertEqual([(r.line, r.url) for r in items],
                         [(1, "https://v.douyin.com/Abc123/"), (2, WX), (3, VIDEO)])
        self.assertEqual(link_input.parse_links(f"[{WX}](https://other.example/a)")[0].url, WX)

    def test_douyin_preserves_declared_share_and_skips_original_dimensions(self):
        cdn = "https://a.douyinvod.com/video.mp4?token=temporary"
        with patch.object(douyin, "_share_page", return_value=share()), patch.object(
                web, "_request", side_effect=[redirect(cdn), response("video/mp4")]) as req:
            info = douyin.public_video(VIDEO)
        self.assertEqual([call.args[0].url for call in req.call_args_list], [PLAY, cdn])
        self.assertEqual(info["duration"], 912.575)
        self.assertEqual(info["uploader"], "作者")
        self.assertEqual(info["formats"][0]["url"], cdn)
        self.assertNotIn("height", info["formats"][0])

    def test_douyin_refuses_mismatched_identity_or_unrelated_redirects(self):
        with patch.object(douyin, "_share_page", return_value=share("9999")), self.assertRaises(douyin.GalleryError):
            douyin.public_video(VIDEO)
        for res in [redirect("https://douyinvod.com.invalid/test"), redirect("http://a.douyinvod.com/x"),
                    response("text/html")]:
            with patch.object(douyin, "_share_page", return_value=share()), patch.object(
                    web, "_request", return_value=res) as req, self.assertRaises(web.WebMediaError):
                douyin.public_video(VIDEO)
            req.assert_called_once()
            res.close.assert_called_once()

    def test_channels_preserves_share_identity_and_refreshes_signed_resource(self):
        def flow(token):
            html = f'<video src="https://finder.video.qq.com/videos/123.mp4?token={token}"></video>'
            return [redirect(LANDING), response(), response(body=html.encode())]

        with patch.object(web, "_request", side_effect=flow("first")):
            entry, = web.inspect_page(WX)[1]
        ref = entry["url"]
        self.assertTrue(ref.startswith(WX + "#link-social=video."))
        self.assertNotIn("first", ref)
        self.assertEqual(web.normalize_media_url(ref, "video", WX), ref)
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                web, "_request", side_effect=flow("next") + [response("video/mp4", b"test")]) as req:
            name = web.download_media(ref, Path(tmp))
            self.assertEqual((Path(tmp) / name).read_bytes(), b"test")
            self.assertTrue(req.call_args.args[0].url.endswith("?token=next"))

    def test_channels_rejects_lookalikes_and_changed_id(self):
        for page in [WX.replace("https:", "http:"), WX.replace(".com", ".com.invalid"),
                     WX + "/other", WX.replace(".com", ".com:8080")]:
            self.assertFalse(web.channels_page(page))
        with patch.object(web, "_request", side_effect=[redirect(LANDING + "2"), response()]), \
                self.assertRaises(web.WebMediaError):
            web.inspect_page(WX)
