"""Tests for official Douyin/Kuaishou/Xiaohongshu short share links.

Everything here is offline: redirect transport is replaced with small fake
responses, and worker tests use in-process doubles.  The final section records
the real-network acceptance separately and never turns it into an offline pass.
"""

from __future__ import annotations

import unittest
from unittest import mock
from urllib.parse import urlsplit

from link_downloader import domestic_short_links as links
from link_downloader import web_media, worker

XHS_ID = "0123456789abcdef01234569"
XHS_TOKEN = "SYNTHETIC_TOKEN_0002"
XHS_SHORT = "https://xhslink.cn/o/Example01"
XHS_FINAL = (
    "https://www.xiaohongshu.com/discovery/item/"
    f"{XHS_ID}?app_platform=ios&xsec_source=app_share&xsec_token={XHS_TOKEN}"
)
DOUYIN_VIDEO = "https://www.iesdouyin.com/share/video/7123456789012345678/?region=CN"
DOUYIN_NOTE = "https://www.douyin.com/note/7123456789012345678?previous_page=web_code_link"
KUAISHOU_FINAL = "https://www.kuaishou.com/short-video/3xabcdefghijkl?cc=share"


class ShortRefTest(unittest.TestCase):
    def test_official_hosts_are_normalised_and_tracking_is_dropped(self):
        cases = {
            "https://v.douyin.com/AbCdEf/?x=1#frag": "douyin",
            "http://v.douyin.com/AbCdEf/": "douyin",
            "https://v.kuaishou.com/AbCdEf": "kuaishou",
            XHS_SHORT: "xiaohongshu",
            "http://xhslink.com/a/AbCdEf?share=1": "xiaohongshu",
            "https://www.xhslink.com/o/AbCdEf": "xiaohongshu",
            "https://www.xhslink.cn/m/AbCdEf": "xiaohongshu",
        }
        for url, platform in cases.items():
            with self.subTest(url=url):
                ref = links.short_ref(url)
                self.assertIsNotNone(ref)
                self.assertEqual(ref.platform, platform)
                parts = urlsplit(ref.url)
                self.assertEqual(parts.scheme, "https")
                self.assertFalse(parts.query)
                self.assertFalse(parts.fragment)

    def test_lookalikes_credentials_ports_and_odd_paths_are_not_short_links(self):
        rejected = [
            "https://v.douyin.com.example.test/AbCdEf",
            "https://douyin.com.evil.test/AbCdEf",
            "https://user:pw@v.douyin.com/AbCdEf",
            "https://v.douyin.com:8443/AbCdEf",
            "https://v.douyin.com:/AbCdEf",
            "https://v.douyin.com/",
            "https://v.douyin.com/a/b/c",
            "https://v.douyin.com/a%2Fb",
            "ftp://v.douyin.com/AbCdEf",
            "javascript://v.douyin.com/AbCdEf",
            "https://xhslink.com.evil.test/o/AbCdEf",
            "https://rednote.com/o/AbCdEf",
            None,
            123,
        ]
        for url in rejected:
            with self.subTest(url=url):
                self.assertIsNone(links.short_ref(url))


class CanonicalIdentityTest(unittest.TestCase):
    def test_xiaohongshu_keeps_only_the_accepted_share_context(self):
        resolved = links.resolve_url("xiaohongshu", XHS_FINAL)
        self.assertEqual(resolved.media_type, "gallery")
        self.assertEqual(
            resolved.canonical_url,
            f"https://www.xiaohongshu.com/explore/{XHS_ID}",
        )
        self.assertEqual(
            resolved.context_url,
            f"{resolved.canonical_url}?xsec_token={XHS_TOKEN}&xsec_source=app_share",
        )
        self.assertNotIn("app_platform", resolved.context_url)

    def test_douyin_video_and_gallery_have_distinct_canonical_forms(self):
        video = links.resolve_url("douyin", DOUYIN_VIDEO)
        self.assertEqual(video.media_type, "video")
        self.assertEqual(video.canonical_url,
                         "https://www.douyin.com/video/7123456789012345678")
        gallery = links.resolve_url("douyin", DOUYIN_NOTE)
        self.assertEqual(gallery.media_type, "gallery")
        self.assertEqual(gallery.canonical_url,
                         "https://www.douyin.com/note/7123456789012345678")

    def test_douyin_discovery_modal_link_is_a_video(self):
        resolved = links.resolve_url(
            "douyin",
            "https://www.douyin.com/discover?modal_id=7123456789012345678&x=1",
        )
        self.assertEqual(resolved.media_type, "video")
        self.assertEqual(resolved.canonical_url,
                         "https://www.douyin.com/video/7123456789012345678")

    def test_kuaishou_and_xiaohongshu_reject_non_platform_hosts(self):
        for platform, url in (
            ("kuaishou", "https://www.kuaishou.com.example.test/short-video/x"),
            ("xiaohongshu", "https://www.xiaohongshu.com.example.test/explore/" + XHS_ID),
        ):
            with self.subTest(platform=platform):
                with self.assertRaises(web_media.WebMediaError):
                    links.resolve_url(platform, url)

    def test_resolution_uses_the_per_platform_allowlist(self):
        seen = {}
        real = links.resolve_url
        def fake_redirect(url, *, allowed, message, max_hops):
            seen["url"] = url
            seen["allowed_start"] = allowed("v.douyin.com")
            seen["allowed_final"] = allowed("www.iesdouyin.com")
            seen["allowed_evil"] = allowed("evil.test")
            seen["max_hops"] = max_hops
            return DOUYIN_NOTE

        with mock.patch.object(web_media, "resolve_public_redirect",
                               side_effect=fake_redirect):
            with mock.patch.object(links, "resolve_url", side_effect=real):
                resolved = links.resolve("https://v.douyin.com/AbCdEf/")
        self.assertEqual(seen["url"], "https://v.douyin.com/AbCdEf/")
        self.assertTrue(seen["allowed_start"])
        self.assertTrue(seen["allowed_final"])
        self.assertFalse(seen["allowed_evil"])
        self.assertEqual(seen["max_hops"], links.MAX_REDIRECTS)
        self.assertEqual(resolved.canonical_url,
                         "https://www.douyin.com/note/7123456789012345678")


class RedirectTransportTest(unittest.TestCase):
    class Response:
        def __init__(self, status, headers=None):
            self.status = status
            self.headers = headers or {}
            self.closed = False

        def close(self):
            self.closed = True

    def resolve(self, responses, allowed=("a.test", "b.test"), max_hops=3):
        calls = []

        def fake_request(target, *, accept):
            calls.append(target.url)
            if not responses:
                raise AssertionError("unexpected request")
            return responses.pop(0)

        with mock.patch.object(web_media, "_request", side_effect=fake_request):
            try:
                result = web_media.resolve_public_redirect(
                    "https://a.test/start",
                    allowed=lambda host: host in allowed,
                    message="short link failed",
                    max_hops=max_hops,
                )
            except web_media.WebMediaError as error:
                result = str(error)
        return result, calls

    def test_allowed_cross_host_redirect_is_followed_without_reading_a_body(self):
        final = self.Response(200)
        result, calls = self.resolve([
            self.Response(302, {"location": "https://b.test/item?id=1"}),
            final,
        ])
        self.assertEqual(result, "https://b.test/item?id=1")
        self.assertEqual(calls, ["https://a.test/start", "https://b.test/item?id=1"])
        self.assertTrue(final.closed)

    def test_unlisted_redirect_host_is_refused_before_a_second_request(self):
        result, calls = self.resolve([
            self.Response(302, {"location": "https://evil.test/item"}),
        ])
        self.assertEqual(result, "short link failed")
        self.assertEqual(calls, ["https://a.test/start"])

    def test_https_downgrade_and_self_loop_are_refused(self):
        for location in ("http://b.test/item", "https://a.test/start"):
            with self.subTest(location=location):
                result, calls = self.resolve([
                    self.Response(301, {"location": location}),
                ])
                self.assertEqual(result, "short link failed")
                self.assertEqual(calls, ["https://a.test/start"])

    def test_redirect_loop_between_hosts_stops_at_the_limit(self):
        result, calls = self.resolve([
            self.Response(302, {"location": "https://b.test/one"}),
            self.Response(302, {"location": "https://a.test/two"}),
            self.Response(302, {"location": "https://b.test/three"}),
            self.Response(302, {"location": "https://a.test/four"}),
        ], max_hops=2)
        self.assertEqual(result, "short link failed")
        self.assertEqual(len(calls), 3)

    def test_http_start_and_error_status_are_refused(self):
        with mock.patch.object(web_media, "_request") as request:
            with self.assertRaises(web_media.WebMediaError):
                web_media.resolve_public_redirect(
                    "http://a.test/start", allowed=lambda host: True,
                    message="short link failed",
                )
            request.assert_not_called()
        result, calls = self.resolve([self.Response(404)])
        self.assertEqual(result, "short link failed")
        self.assertEqual(calls, ["https://a.test/start"])


class WorkerResolutionTest(unittest.TestCase):
    def run_worker(self, request):
        frames = []
        with mock.patch.object(worker, "send", side_effect=lambda kind, **fields: frames.append(
                {"kind": kind, **fields})):
            worker.run(request)
        return frames

    def test_short_xiaohongshu_note_passes_context_to_reader_and_returns_it(self):
        resolved = links.Resolved(
            "xiaohongshu", XHS_FINAL,
            f"https://www.xiaohongshu.com/explore/{XHS_ID}", "gallery",
            f"https://www.xiaohongshu.com/explore/{XHS_ID}?xsec_token={XHS_TOKEN}",
        )
        seen = {}

        def inspect(url, context_url=None):
            seen["url"], seen["context"] = url, context_url
            return "测试笔记", [{"index": 1, "title": "图片 1",
                                "media_kind": "image", "selection": "image.0.0123456789abcdef"}]

        with mock.patch.object(worker.domestic_short_links, "resolve", return_value=resolved), \
                mock.patch.object(worker.xiaohongshu_gallery, "inspect_gallery",
                                  side_effect=inspect):
            frames = self.run_worker({
                "operation": "inspect_xiaohongshu_gallery",
                "url": XHS_SHORT,
            })
        self.assertEqual(seen["url"], resolved.canonical_url)
        self.assertEqual(seen["context"], resolved.context_url)
        result = frames[-1]
        self.assertEqual(result["canonical_url"], resolved.canonical_url)
        self.assertEqual(result["context_url"], resolved.context_url)

    def test_short_douyin_gallery_reports_canonical_url(self):
        resolved = links.Resolved(
            "douyin", DOUYIN_NOTE,
            "https://www.douyin.com/note/7123456789012345678", "gallery",
        )
        with mock.patch.object(worker.domestic_short_links, "resolve", return_value=resolved), \
                mock.patch.object(worker.douyin_gallery, "inspect_gallery",
                                  return_value=("抖音图文", [])):
            frames = self.run_worker({
                "operation": "inspect_douyin_gallery",
                "url": "https://v.douyin.com/AbCdEf/",
            })
        self.assertEqual(frames[-1]["canonical_url"], resolved.canonical_url)

    def test_short_douyin_video_falls_back_with_its_canonical_url(self):
        resolved = links.Resolved(
            "douyin", DOUYIN_VIDEO,
            "https://www.douyin.com/video/7123456789012345678", "video",
        )
        with mock.patch.object(worker.domestic_short_links, "resolve", return_value=resolved):
            frames = self.run_worker({
                "operation": "inspect_douyin_gallery",
                "url": "https://v.douyin.com/AbCdEf/",
            })
        self.assertEqual(frames[-1],
                         {"kind": "result", "media_type": "video",
                          "inspect_url": resolved.canonical_url})

    def test_short_xiaohongshu_video_uses_token_free_canonical_for_video_reader(self):
        canonical = f"https://www.xiaohongshu.com/explore/{XHS_ID}"
        resolved = links.Resolved(
            "xiaohongshu", XHS_FINAL, canonical, "gallery",
            f"{canonical}?xsec_token={XHS_TOKEN}",
        )
        with mock.patch.object(worker.domestic_short_links, "resolve", return_value=resolved), \
                mock.patch.object(
                    worker.xiaohongshu_gallery, "inspect_gallery",
                    side_effect=worker.xiaohongshu_gallery.GalleryError(
                        worker.xiaohongshu_gallery.VIDEO_WITH_CONTEXT),
                ):
            frames = self.run_worker({
                "operation": "inspect_xiaohongshu_gallery",
                "url": XHS_SHORT,
            })
        self.assertEqual(frames[-1],
                         {"kind": "result", "media_type": "video",
                          "inspect_url": canonical})

    def test_short_kuaishou_video_falls_back_with_its_canonical_url(self):
        resolved = links.Resolved(
            "kuaishou", KUAISHOU_FINAL,
            "https://www.kuaishou.com/short-video/3xabcdefghijkl", "gallery",
        )
        with mock.patch.object(worker.domestic_short_links, "resolve", return_value=resolved), \
                mock.patch.object(worker.kuaishou_gallery, "inspect_gallery",
                                  side_effect=worker.kuaishou_gallery.NotGalleryVideo):
            frames = self.run_worker({
                "operation": "inspect_kuaishou_gallery",
                "url": "https://v.kuaishou.com/AbCdEf",
            })
        self.assertEqual(frames[-1],
                         {"kind": "result", "media_type": "video",
                          "inspect_url": resolved.canonical_url})


if __name__ == "__main__":
    unittest.main()
