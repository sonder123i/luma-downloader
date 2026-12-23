"""Bilibili default video audio must match the preview, including size."""
import unittest

from yt_dlp import YoutubeDL

from link_downloader import quality_details, video_output
from link_downloader.preview_worker import size_estimates
from link_downloader.next_ui.preview_bridge import _qualities_from_frame


def track(key, codec, size, **fields):
    return dict(format_id=key, vcodec="none", acodec=codec, filesize=size,
                ext="m4a", url="https://media.invalid/" + key, **fields)


VIDEO = dict(track("80", "none", 1000), height=720, ext="mp4", vcodec="avc1")
AAC = track("30280", "mp4a.40.2", 160, abr=160)
DOLBY = track("30250", "ec-3", 320, abr=320)


class MergeAudio(unittest.TestCase):
    def check_selection(self, audios, expected, label):
        formats = audios + [VIDEO]
        info = {"extractor_key": "BiliBili", "formats": formats}
        with YoutubeDL({"quiet": True, "cachedir": False}, auto_init=False) as engine:
            select = video_output.h264_preferred(engine, "")
            result, = select({"formats": formats})
        self.assertEqual(result["requested_formats"][1]["format_id"], expected["format_id"])
        self.assertEqual(quality_details.build(info)["auto"]["acodec"], label)
        self.assertEqual(size_estimates(info)["720"], 1000 + expected["filesize"])

    def test_compatible_track_preserves_best_aac_and_card(self):
        low = track("30216", "aac", 64, abr=64)
        for codec in ("ec-3", "ac-3", "ac3", "eac3"):
            with self.subTest(codec=codec):
                self.check_selection([low, AAC, dict(DOLBY, acodec=codec)], AAC, "AAC")

    def test_never_substitute_an_unrelated_track(self):
        for extra in ({"language": "en"}, {"format_note": "commentary"},
                      {"role": "dub"}, {"has_drm": True}, {"language_preference": -10}):
            with self.subTest(extra=extra):
                self.check_selection([dict(AAC, **extra), DOLBY], DOLBY, "E-AC-3")

    def test_lossless_and_non_bili_defaults_unchanged(self):
        flac = track("30251", "flac", 800)
        self.check_selection([AAC, DOLBY, flac], flac, "FLAC")
        other = {"extractor": "Generic", "formats": [AAC, DOLBY, VIDEO]}
        self.assertEqual(quality_details.build(other)["auto"]["acodec"], "E-AC-3")
        self.assertEqual(size_estimates(other)["720"], 1320)

    def test_dolby_only_retained_with_warning(self):
        self.check_selection([DOLBY], DOLBY, "E-AC-3")
        data = quality_details.build({"extractor": "BiliBili", "formats": [DOLBY, VIDEO]})
        for item in _qualities_from_frame({"heights": [720], "quality_details": data}):
            self.assertIn("部分播放器可能无声", item["description"])

    def test_lower_mux_does_not_supply_audio_or_size_to_silent_best(self):
        low = dict(VIDEO, height=360, acodec="aac")
        info = {"extractor_key": "BiliBili", "formats": [low, VIDEO]}
        self.assertEqual(quality_details.build(info)["auto"]["silent"], 1)
        self.assertEqual(size_estimates(info), {"360": 1000})
