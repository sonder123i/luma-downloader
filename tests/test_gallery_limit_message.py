"""Regression: gallery page reads surface rate limits instead of 'network error'."""
import unittest
from unittest import mock

from link_downloader import (douyin_gallery, douyin_series, kuaishou_gallery,
                             web_media, xiaohongshu_gallery)


class _Response:
    def __init__(self, status, headers=None):
        self.status = status
        self.headers = headers or {}
        self.closed = False

    def close(self):
        self.closed = True


class GalleryLimitMessageTest(unittest.TestCase):
    def _limited(self, call, ref):
        limited = web_media.RequestLimited("站点暂时限制了请求，请稍后手动重试。")
        with mock.patch.object(web_media, "open_public", return_value=("url", _Response(429))), \
             mock.patch.object(web_media, "check_request_limit", side_effect=limited):
            with self.assertRaises(web_media.RequestLimited) as caught:
                call(ref)
        self.assertEqual(str(caught.exception), str(limited))
        self.assertIn("限制", str(caught.exception))

    def test_kuaishou_keeps_request_limited_text(self):
        self._limited(kuaishou_gallery._share_page, kuaishou_gallery.gallery_ref(
            "https://www.kuaishou.com/short-video/3xabcdefghijkl"))

    def test_xiaohongshu_keeps_request_limited_text(self):
        ref = xiaohongshu_gallery.gallery_ref(
            "https://www.xiaohongshu.com/explore/0123456789abcdef01234569")
        self._limited(xiaohongshu_gallery._note_page, ref)

    def test_douyin_gallery_keeps_request_limited_text(self):
        self._limited(douyin_gallery._share_page, douyin_gallery.gallery_ref(
            "https://www.douyin.com/note/7123456789012345678"))

    def test_douyin_series_checks_request_limit(self):
        with mock.patch.object(web_media, "open_public", return_value=("url", _Response(429))), \
             mock.patch.object(web_media, "check_request_limit", side_effect=web_media.RequestLimited("限流")):
            with self.assertRaises(web_media.RequestLimited):
                douyin_series.inspect("https://www.douyin.com/collection/7123456789012345678")


if __name__ == "__main__":
    unittest.main()
