"""Regression: gallery downloads honor the queue pacer and verify unknown lengths."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from link_downloader import douyin_gallery, web_media, worker


class GalleryPacerTest(unittest.TestCase):
    def test_run_builds_pacer_for_gallery_operations(self):
        # A gallery download with a rate_word must reach the module with a
        # Pacer object, not silently drop the limit as before.
        with tempfile.TemporaryDirectory() as td:
            calls = {}
            def fake_download(url, stage, progress=None, pacer=None):
                calls["pacer"] = pacer
                return "sample.jpg"

            with mock.patch.object(douyin_gallery, "download_media", side_effect=fake_download), \
                 mock.patch.object(worker.domestic_short_links, "short_ref", return_value=None), \
                 mock.patch.object(worker, "check_url"), \
                 mock.patch.object(worker, "send"):
                from link_downloader import bandwidth
                word = bandwidth.RateWord()
                try:
                    worker.run({
                        "operation": "download_douyin_media",
                        "url": "https://www.douyin.com/note/1",
                        "stage": td,
                        "rate_word": word.name,
                    })
                finally:
                    word.close()
            from link_downloader import bandwidth
            self.assertIsInstance(calls.get("pacer"), bandwidth.Pacer)

    def test_verify_media_integrity_demuxes_media_and_skips_images(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "clip.mp4"
            part.write_bytes(b"x")
            with mock.patch.object(web_media, "verify_demux") as demux:
                web_media.verify_media_integrity(part, "clip.mp4")
                demux.assert_called_once()
            with mock.patch.object(web_media, "verify_demux") as demux:
                web_media.verify_media_integrity(part, "photo.jpg")
                demux.assert_not_called()


if __name__ == "__main__":
    unittest.main()
