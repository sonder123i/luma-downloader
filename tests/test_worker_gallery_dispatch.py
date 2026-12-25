"""Offline contracts for six gallery operations through the real worker dispatcher."""
from contextlib import ExitStack
from pathlib import Path
import unittest
from unittest.mock import ANY, call, patch

from link_downloader import (domestic_short_links as links, douyin_gallery,
                             instagram_gallery, kuaishou_gallery, worker)
from tests.test_worker_dispatch_behavior import _attached, _sandbox


PLATFORMS = {"douyin": douyin_gallery, "kuaishou": kuaishou_gallery,
             "instagram": instagram_gallery}
URL = "https://example.invalid/short"
CANON = "https://example.invalid/post/321"
ROWS = [{"id": "b"}, {"id": "a"}]


class GalleryDispatch(unittest.TestCase):
    def inspect(self, site, expected, *, short=False, kind="gallery", response=None,
                error=None, resolve_error=None):
        with _sandbox() as (trace, _), ExitStack() as stack:
            calls = []
            if site != "instagram":
                ref = links.ShortRef(site, URL) if short else None
                resolved = links.Resolved(site, URL + "/landing", CANON, kind)
                stack.enter_context(patch.object(links, "short_ref",
                                               _attached(trace, "parse", return_value=ref)))
                stack.enter_context(patch.object(links, "resolve", _attached(
                    trace, "resolve", return_value=resolved, side_effect=resolve_error)))
                calls.append(call.parse(URL))
                if short:
                    calls.append(call.resolve(ref))
            inspect = _attached(trace, "inspect", side_effect=error,
                                return_value=response or ("title", ROWS))
            if not resolve_error and not (site == "douyin" and kind in ("video", "series")):
                calls.append(call.inspect(CANON if short else URL))
            with patch.object(PLATFORMS[site], "inspect_gallery", inspect):
                req = dict(operation=f"inspect_{site}_gallery", url=URL)
                if expected is None:
                    failure = resolve_error or error
                    with self.assertRaises(type(failure)) as caught:
                        worker._run(req)
                    self.assertIs(caught.exception, failure)
                else:
                    worker._run(req)
                    calls.append(call.send("result", **expected))
            self.assertEqual(trace.mock_calls, calls)

    def test_direct_gallery_frames(self):
        for site in PLATFORMS:
            with self.subTest(site=site):
                result = dict(title="title", entries=ROWS)
                if site in ("kuaishou", "instagram"):
                    result["media_type"] = "gallery"
                self.inspect(site, result)

    def test_short_links_use_canonical_not_landing_page(self):
        for site in ("douyin", "kuaishou"):
            with self.subTest(site=site):
                result = dict(title="title", entries=ROWS, canonical_url=CANON)
                if site == "kuaishou":
                    result["media_type"] = "gallery"
                self.inspect(site, result, short=True)

    def test_douyin_short_video_and_series_bypass_gallery(self):
        for kind in ("video", "series"):
            with self.subTest(kind=kind):
                self.inspect("douyin", dict(media_type=kind, inspect_url=CANON),
                             short=True, kind=kind)

    def test_trusted_video_fallback_preserves_redirect_only_when_known(self):
        for site, short in (("instagram", False), ("kuaishou", False), ("kuaishou", True)):
            with self.subTest(site=site, short=short):
                expected = dict(media_type="video")
                if short:
                    expected["inspect_url"] = CANON
                self.inspect(site, expected, short=short, error=PLATFORMS[site].NotGalleryVideo())

    def test_instagram_unavailable_count_and_list_conversion(self):
        for count in (0, 2):
            with self.subTest(count=count):
                expected = dict(media_type="gallery", title="title", entries=ROWS)
                if count:
                    expected["unavailable_count"] = count
                self.inspect("instagram", expected,
                             response=instagram_gallery.Inspection("title", tuple(ROWS), count))

    def test_resolution_failure_never_inspects(self):
        for site in ("douyin", "kuaishou"):
            with self.subTest(site=site):
                self.inspect(site, None, short=True, resolve_error=ValueError("synthetic"))

    def test_generic_error_is_not_video_fallback(self):
        for site in PLATFORMS:
            with self.subTest(site=site):
                self.inspect(site, None, error=RuntimeError("synthetic"))

    def download(self, site, *, fail=False, paced=True):
        stage = Path("synthetic-stage")
        req = dict(operation=f"download_{site}_media", url=URL, stage=str(stage))
        if paced:
            req["pacer"] = {"delay": 3}
        error = RuntimeError("synthetic")

        def transfer(url, path, *, progress, pacer):
            self.assertIs(pacer, req.get("pacer"))
            progress("first", 0)
            progress("second", 63)
            if fail:
                raise error
            return "selected.jpg"

        with _sandbox() as (trace, _):
            handler = _attached(trace, "transfer", side_effect=transfer)
            with patch.object(PLATFORMS[site], "download_media", handler):
                expected = [call.transfer(URL, stage, progress=ANY, pacer=req.get("pacer")),
                            call.send("progress", text="first", percent=0),
                            call.send("progress", text="second", percent=63)]
                if fail:
                    with self.assertRaises(RuntimeError) as caught:
                        worker._run(req)
                    self.assertIs(caught.exception, error)
                else:
                    worker._run(req)
                    expected.append(call.send("result", filename="selected.jpg"))
                self.assertEqual(trace.mock_calls, expected)

    def test_download_progress_and_selected_file(self):
        for site in PLATFORMS:
            for paced in (False, True):
                with self.subTest(site=site, paced=paced):
                    self.download(site, paced=paced)

    def test_download_error_after_progress_has_no_result(self):
        for site in PLATFORMS:
            with self.subTest(site=site):
                self.download(site, fail=True)
