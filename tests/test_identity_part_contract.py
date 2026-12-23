"""Regression: domestic_share.identity must never raise for bad Bilibili parts."""
import unittest

from link_downloader import domestic_share


class IdentityPartContractTest(unittest.TestCase):
    def test_invalid_or_duplicate_p_degrades_to_invalid_media_type(self):
        for url in (
            "https://www.bilibili.com/video/BV1N1CJzxEwV/?p=1&p=2",
            "https://www.bilibili.com/video/BV1N1CJzxEwV/?p=abc",
            "https://www.bilibili.com/video/BV1N1CJzxEwV/?p=0",
        ):
            with self.subTest(url=url):
                info = domestic_share.identity(url)
                self.assertIsInstance(info, dict)
                self.assertEqual(info.get("mediaType"), "invalid")

    def test_valid_part_identity_is_unchanged(self):
        info = domestic_share.identity(
            "https://www.bilibili.com/video/BV1N1CJzxEwV/?p=2")
        self.assertEqual(info.get("site"), "bilibili")
        self.assertEqual(info.get("canonicalId"), "BV1N1CJzxEwV")
        self.assertEqual(info.get("part"), 2)
        self.assertEqual(info.get("mediaType"), "video")
        self.assertEqual(
            info.get("canonicalUrl"),
            "https://www.bilibili.com/video/BV1N1CJzxEwV/?p=2",
        )


if __name__ == "__main__":
    unittest.main()
