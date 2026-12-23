"""Offline regressions for the three real-world Xiaohongshu share-link bugs (2026-12-22).

1. ``xhslink.com`` hop-0 redirects to a valid note URL; hop-1 bounces to ``/login``.
   ``domestic_short_links.resolve`` must stop at hop-0 and preserve ``xsec_token``.
2. Real app share links carry 16+ tracking params alongside ``xsec_token``/``xsec_source``.
   ``share_context`` must keep only those two within the widened safe bounds.
3. Page state publishes verified ``xhscdn.com`` URLs as ``http://``.
   ``_resource`` must upgrade verified hosts to ``https://`` while still rejecting
   unlisted hosts, credentials, and non-default ports.
"""

from __future__ import annotations

import unittest
from unittest import mock

from link_downloader import domestic_short_links as links
from link_downloader import web_media
from link_downloader import xiaohongshu_gallery as xhs

NOTE_ID = "0123456789abcdef0123456a"
TOKEN = "SYNTHETIC_TOKEN_0001"
NOTE_WITH_16_PARAMS = (
    f"https://www.xiaohongshu.com/discovery/item/{NOTE_ID}"
    "?app_platform=android&ignoreEngage=true&app_version=8.100"
    "&share_from_user_hidden=true&xsec_source=app_share&type=normal"
    f"&xsec_token={TOKEN}&author_share=1&commentAnchorType=0"
    "&commentFeaturesOpt=1&xhsshare=CopyLink&shareRedId=abc"
    "&apptime=1700000000&share_id=sid1&share_channel=copy&track_code=tc1"
)


class _FakeResp:
    def __init__(self, status: int, headers: dict[str, str] | None = None):
        self.status = status
        self.headers = dict(headers or {})
        self.closed = False

    def close(self):
        self.closed = True


class XiaohongshuRealBugsTest(unittest.TestCase):
    def test_short_link_stops_at_note_hop_before_login_bounce(self):
        calls: list[str] = []

        def fake_request(target, *, accept):
            calls.append(target.url)
            if "xhslink.com" in target.url:
                return _FakeResp(302, {"location": NOTE_WITH_16_PARAMS})
            # Must never be requested once hop-0 already yielded a valid note URL.
            raise AssertionError(f"unexpected second hop: {target.url}")

        with mock.patch.object(web_media, "_request", side_effect=fake_request):
            resolved = links.resolve("https://xhslink.com/o/Example01")

        self.assertEqual(len(calls), 1)
        self.assertEqual(resolved.platform, "xiaohongshu")
        self.assertEqual(resolved.canonical_url, f"https://www.xiaohongshu.com/explore/{NOTE_ID}")
        self.assertEqual(resolved.media_type, "gallery")
        self.assertEqual(
            resolved.context_url,
            f"https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token={TOKEN}&xsec_source=app_share",
        )
        self.assertNotIn("app_platform", resolved.context_url)
        self.assertNotIn("track_code", resolved.context_url)

    def test_login_redirect_reports_login_required_instead_of_generic_error(self):
        with self.assertRaises(web_media.WebMediaError) as ctx:
            links.resolve_url(
                "xiaohongshu",
                "https://www.xiaohongshu.com/login?redirectPath=%2Fdiscovery%2Fitem%2Fabc",
            )
        self.assertEqual(str(ctx.exception), xhs.LOGIN_REQUIRED)

    def test_16_param_share_context_keeps_only_whitelisted_keys(self):
        ctx = xhs.share_context(NOTE_WITH_16_PARAMS)
        self.assertEqual(
            ctx,
            f"https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token={TOKEN}&xsec_source=app_share",
        )

    def test_http_xhscdn_resource_is_upgraded_to_https_only_for_allowed_hosts(self):
        result = xhs._resource("http://sns-webpic-qc.xhscdn.com/2026/a.jpg?sig=1", "fid1")
        self.assertIsNotNone(result)
        url, _digest = result
        self.assertEqual(url, "https://sns-webpic-qc.xhscdn.com/2026/a.jpg?sig=1")

        # Unlisted host, credentials, and non-default HTTP port stay rejected.
        self.assertIsNone(xhs._resource("http://evil.test/a.jpg"))
        self.assertIsNone(xhs._resource("http://sns-webpic-qc.xhscdn.com:8080/a.jpg"))
        self.assertIsNone(xhs._resource("http://user:pass@sns-webpic-qc.xhscdn.com/a.jpg"))


if __name__ == "__main__":
    unittest.main()
