"""Cross-platform contract test: Windows real functions consume cn-media-v1.json and cn-media-pages-v1.json."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from link_downloader import (
    domestic_short_links,
    douyin_gallery,
    kuaishou_gallery,
    site_media,
    web_media,
    xiaohongshu_gallery,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "contracts" / "cn-media-v1.json"
PAGES_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "contracts" / "cn-media-pages-v1.json"


class CnMediaContractTests(unittest.TestCase):
    def test_recognition_cases_match_windows_rules(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        for case in data["recognition_cases"]:
            with self.subTest(case=case["id"]):
                url = case["url"]
                expect_site = case["expect_site"]
                expect_short = case["expect_short"]
                expect_id = case["expect_post_id"]

                short = domestic_short_links.short_ref(url)
                if expect_site is None:
                    self.assertIsNone(short)
                    for site in ("douyin", "xiaohongshu", "kuaishou"):
                        with self.assertRaises(web_media.WebMediaError):
                            domestic_short_links.resolve_url(site, url)
                    continue

                if expect_short:
                    self.assertIsNotNone(short)
                    self.assertEqual(short.platform, expect_site)
                else:
                    self.assertIsNone(short)
                    resolved = domestic_short_links.resolve_url(expect_site, url)
                    self.assertEqual(resolved.platform, expect_site)
                    self.assertEqual(resolved.identity()["canonicalId"], expect_id)
                    if case.get("expect_has_context"):
                        self.assertIsNotNone(resolved.context_url)

    def test_synthetic_page_cases_match_windows_real_parsers(self):
        data = json.loads(PAGES_FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        for case in data["page_cases"]:
            with self.subTest(case=case["id"]):
                site = case["site"]
                post_id = case["post_id"]
                html = case["html"]
                expect_error = case.get("expect_error")

                if site == "douyin":
                    if expect_error:
                        with self.assertRaises(douyin_gallery.GalleryError):
                            douyin_gallery._post_item(douyin_gallery._router_data(html), post_id)
                    else:
                        item = douyin_gallery._post_item(douyin_gallery._router_data(html), post_id)
                        media = douyin_gallery._media_items(item)
                        self.assertEqual([m["kind"] for m in media], case["expect_kinds"])
                elif site == "xiaohongshu":
                    if expect_error:
                        with self.assertRaises(xiaohongshu_gallery.GalleryError):
                            xiaohongshu_gallery._post_note(html, post_id)
                    elif case["expect_type"] == "video":
                        note = xiaohongshu_gallery._post_note(html, post_id)
                        src = site_media.note_source(case["url"], note)
                        self.assertIsNotNone(src)
                        self.assertTrue(src["url"].startswith("https://"))
                    else:
                        note = xiaohongshu_gallery._post_note(html, post_id)
                        media = xiaohongshu_gallery._media_items(note)
                        self.assertEqual([m["kind"] for m in media], case["expect_kinds"])
                elif site == "kuaishou":
                    if expect_error:
                        with self.assertRaises(kuaishou_gallery.KuaishouError):
                            kuaishou_gallery._post_photo(html, post_id)
                    else:
                        photo = kuaishou_gallery._post_photo(html, post_id)
                        media = kuaishou_gallery._media_items(photo)
                        self.assertEqual([m["kind"] for m in media], case["expect_kinds"])


if __name__ == "__main__":
    unittest.main()
