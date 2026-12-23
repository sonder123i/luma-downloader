"""AGY-B7 standalone audio boundary & container-mux regression tests.

Covers ac-3, ec-3, AAC, FLAC, silent media, unknown audio metadata, muxed
video+audio without standalone audio streams, privacy sanitization, and real
local ffmpeg/ffprobe/native_audio.extract container legality in isolated temp
directories. Does not modify H.264/FPS preference policy or UI/QML files.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yt_dlp import YoutubeDL  # noqa: E402
from yt_dlp.extractor.bilibili import BiliBiliIE  # noqa: E402

from link_downloader import native_audio, quality_details as qd  # noqa: E402
from link_downloader.next_ui import preview_bridge  # noqa: E402

ENGINE_DIR = ROOT / ".tools" / "bin"


def _frame_audio_available(info: dict) -> bool:
    """Matches worker.py:1049-1051 audio_available derivation."""
    return any(
        not f.get("has_drm") and f.get("acodec") != "none"
        for f in (info.get("formats") or [info])
    )


class TestB7AudioBoundaries(unittest.TestCase):
    def test_real_bilibili_ie_preserves_aac_flac_ac3_and_ec3_and_drops_secrets(self):
        ie = BiliBiliIE(YoutubeDL({"quiet": True}))
        play_info = {
            "support_formats": [
                {"quality": 80, "new_description": "1080P 高清", "display_desc": "1080P"},
            ],
            "dash": {
                "video": [
                    {"id": 80, "baseUrl": "https://example.invalid/v80?token=SYNTH_SECRET",
                     "mimeType": "video/mp4", "codecs": "avc1.640028",
                     "width": 1920, "height": 1080, "frameRate": "30",
                     "bandwidth": 598000, "size": 7475000},
                ],
                "audio": [
                    {"id": 30280, "baseUrl": "https://example.invalid/a30280?token=SYNTH_SECRET",
                     "mimeType": "audio/mp4", "codecs": "mp4a.40.2",
                     "bandwidth": 100000, "size": 1250000},
                ],
                "dolby": {
                    "audio": [
                        {"id": 30250, "baseUrl": "https://example.invalid/a30250?token=SYNTH_SECRET",
                         "mimeType": "audio/mp4", "codecs": "ec-3",
                         "bandwidth": 256000, "size": 3200000},
                        {"id": 30253, "baseUrl": "https://example.invalid/a30253?token=SYNTH_SECRET",
                         "mimeType": "audio/mp4", "codecs": "ac-3",
                         "bandwidth": 192000, "size": 2400000},
                    ],
                },
                "flac": {
                    "audio": {"id": 30251, "baseUrl": "https://example.invalid/a30251?token=SYNTH_SECRET",
                              "mimeType": "audio/mp4", "codecs": "fLaC",
                              "bandwidth": 900000, "size": 11250000},
                },
            },
        }
        fmts = ie.extract_formats(play_info)
        info = YoutubeDL({"quiet": True}).process_ie_result(
            {"id": "BV1B7TEST", "title": "T", "formats": fmts, "duration": 100, "_type": "video"},
            download=False,
        )
        rows = qd.build_audio(info)
        by_id = {r["format_id"]: r for r in rows}
        self.assertEqual(by_id["30251"]["codec"], "FLAC")
        self.assertEqual(by_id["30250"]["codec"], "E-AC-3")
        self.assertEqual(by_id["30253"]["codec"], "AC-3")
        self.assertEqual(by_id["30280"]["codec"], "AAC")
        # Source container data stays intact while labels distinguish extracted output
        self.assertEqual(by_id["30251"]["container"], "M4A")
        self.assertIn("源 M4A → 预计 FLAC", by_id["30251"]["label"])
        self.assertIn("源 M4A → 预计 MKA", by_id["30250"]["label"])
        self.assertIn("源 M4A → 预计 MKA", by_id["30253"]["label"])
        self.assertIn(" · M4A · ", by_id["30280"]["label"])
        self.assertNotIn("预计", by_id["30280"]["label"])
        # Privacy: no URL or token ever crosses build_audio or preview_bridge
        pb_rows = preview_bridge._audio_streams_from_frame({
            "audio_available": _frame_audio_available(info),
            "audio_streams": rows,
        })
        self.assertNotIn("SYNTH_SECRET", repr(pb_rows))
        self.assertNotIn("example.invalid", repr(pb_rows))
        self.assertEqual(pb_rows[-1]["mode"], "audio")
        self.assertEqual({r["format_id"] for r in pb_rows if r["mode"] == "original_audio"},
                         {"30251", "30250", "30253", "30280"})

    def test_sanitize_audio_rejects_unknown_codec_and_bad_id(self):
        cleaned = qd.sanitize_audio([
            {"format_id": "30250", "codec": "E-AC-3", "container": "M4A", "kbps": 256},
            {"format_id": "30253", "codec": "AC-3", "container": "", "kbps": 192},
            {"format_id": "30259", "codec": "FLAC", "container": "MKV", "kbps": 800},
            {"format_id": "30299", "codec": "UNKNOWN_CODEC", "container": "M4A", "kbps": 128},
            {"format_id": "bad-id", "codec": "AAC", "container": "M4A", "kbps": 128},
        ])
        self.assertEqual([r["format_id"] for r in cleaned], ["30250", "30253", "30259"])
        self.assertEqual(cleaned[0]["container"], "M4A")
        self.assertIn("源 M4A → 预计 MKA", cleaned[0]["label"])
        self.assertIn("预计 MKA", cleaned[1]["label"])
        self.assertNotIn("源", cleaned[1]["label"])
        self.assertEqual(cleaned[2]["container"], "MKV")
        self.assertIn("源 MKV → 预计 FLAC", cleaned[2]["label"])

    def test_audio_available_false_hides_stale_streams_and_mp3(self):
        frame = {
            "audio_available": False,
            "audio_streams": [
                {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                 "size_kind": 1, "size_bytes": 1250000},
                {"format_id": "30250", "codec": "E-AC-3", "container": "MP4", "kbps": 256,
                 "size_kind": 1, "size_bytes": 3200000},
            ],
        }
        self.assertEqual(preview_bridge._audio_streams_from_frame(frame), [])

    def test_unknown_audio_info_keeps_mp3_without_fabricating_standalone_streams(self):
        for frame in ({}, {"audio_available": None}, {"audio_available": None, "audio_streams": []}):
            rows = preview_bridge._audio_streams_from_frame(frame)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["mode"], "audio")
            self.assertEqual(rows[0]["codec"], "MP3")

    def test_muxed_video_audio_without_standalone_stream_is_not_treated_as_silent(self):
        info = {
            "duration": 60,
            "formats": [
                {"format_id": "22", "height": 720, "width": 1280, "fps": 30,
                 "vcodec": "avc1.64001F", "acodec": "mp4a.40.2", "ext": "mp4", "tbr": 900},
            ],
        }
        self.assertEqual(qd.build_audio(info), [])
        self.assertTrue(_frame_audio_available(info))
        rows = preview_bridge._audio_streams_from_frame({
            "audio_available": _frame_audio_available(info),
            "audio_streams": qd.build_audio(info),
        })
        self.assertEqual([r["mode"] for r in rows], ["audio"])

    def test_truly_silent_video_reports_no_audio_options(self):
        info = {
            "duration": 60,
            "formats": [
                {"format_id": "137", "height": 1080, "width": 1920, "fps": 30,
                 "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 900},
            ],
        }
        self.assertEqual(qd.build_audio(info), [])
        self.assertFalse(_frame_audio_available(info))
        rows = preview_bridge._audio_streams_from_frame({
            "audio_available": _frame_audio_available(info),
            "audio_streams": qd.build_audio(info),
        })
        self.assertEqual(rows, [])

    def test_equal_height_h264_preference_contract_unchanged(self):
        info = {
            "duration": 100,
            "formats": [
                {"format_id": "30080", "format": "1080P 高清", "height": 1080, "width": 1920,
                 "fps": 30, "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 598},
                {"format_id": "30077", "format": "1080P 高清", "height": 1080, "width": 1920,
                 "fps": 30, "vcodec": "hev1.1.6", "acodec": "none", "ext": "mp4", "tbr": 500},
                {"format_id": "30280", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a", "abr": 100},
            ],
        }
        self.assertEqual(qd.build(info)["1080"]["vcodec"], "H.264")

    def test_real_ffmpeg_native_audio_extract_legal_containers(self):
        if not (ENGINE_DIR / "ffmpeg.exe").is_file() or not (ENGINE_DIR / "ffprobe.exe").is_file():
            self.skipTest("local ffmpeg/ffprobe not present")
        matrix = [
            ("aac", "aac", "src_aac.m4a", ["-ar", "44100", "-c:a", "aac", "-b:a", "96k"], ".m4a"),
            ("flac", "flac", "src_flac.mp4", ["-ar", "48000", "-c:a", "flac", "-strict", "-2"], ".flac"),
            ("ac3", "ac3", "src_ac3.mp4", ["-ar", "48000", "-c:a", "ac3", "-b:a", "192k"], ".mka"),
            ("eac3", "eac3", "src_eac3.mp4", ["-ar", "48000", "-c:a", "eac3", "-b:a", "192k"], ".mka"),
        ]
        with tempfile.TemporaryDirectory(prefix="b7_audio_") as tmp:
            base = Path(tmp)
            for label, expect_codec, fname, enc_args, expect_ext in matrix:
                with self.subTest(codec=label):
                    src = base / fname
                    proc = subprocess.run(
                        [str(ENGINE_DIR / "ffmpeg.exe"), "-y", "-nostdin",
                         "-f", "lavfi", "-i", "sine=frequency=440:duration=0.6",
                         *enc_args, str(src)],
                        capture_output=True, text=True, timeout=30,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
                    dest_name, meta = native_audio.extract(src, ENGINE_DIR)
                    self.assertTrue(dest_name.endswith(expect_ext), (dest_name, expect_ext))
                    self.assertEqual(meta["codec"], expect_codec)
                    self.assertTrue((base / dest_name).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestB7CardDownloadAlignment(unittest.TestCase):
    """Ensure quality_details.build matches video_output.h264_preferred exactly.

    Covers equal-height FPS/HDR/orientation combinations in both input orders,
    while preserving the Item 122 H.264 default preference and keeping HDR/FPS
    product policy unchanged.
    """

    def test_card_preview_matches_h264_preferred_for_all_orderings(self):
        from link_downloader import video_output
        from link_downloader.batch_quality import constraint_for

        ydl = YoutubeDL({"quiet": True})
        audio = {"format_id": "30280", "url": "https://example.invalid/a",
                 "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a", "tbr": 128}
        f30 = {"format_id": "80_avc_30", "url": "https://example.invalid/80",
               "height": 1080, "width": 1920, "fps": 30, "dynamic_range": "SDR",
               "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 600}
        f60 = {"format_id": "116_avc_60", "url": "https://example.invalid/116a",
               "height": 1080, "width": 1920, "fps": 60, "dynamic_range": "SDR",
               "vcodec": "avc1.640032", "acodec": "none", "ext": "mp4", "tbr": 1800}
        fhev60 = {"format_id": "116_hev_60", "url": "https://example.invalid/116h",
                  "height": 1080, "width": 1920, "fps": 60, "dynamic_range": "SDR",
                  "vcodec": "hev1.1.6", "acodec": "none", "ext": "mp4", "tbr": 1500}
        fhdr = {"format_id": "125_hev_hdr", "url": "https://example.invalid/125",
                "height": 1080, "width": 1920, "fps": 60, "dynamic_range": "HDR10",
                "vcodec": "hev1.1.6", "acodec": "none", "ext": "mp4", "tbr": 2400}
        fport = dict(f30, format_id="80_port", width=608)

        matrix = [
            ("avc30_then_avc60", [f30, f60, audio], "116_avc_60"),
            ("avc60_then_avc30", [f60, f30, audio], "80_avc_30"),
            ("land_then_port", [f30, fport, audio], "80_port"),
            ("port_then_land", [fport, f30, audio], "80_avc_30"),
            ("avc30_vs_hev60", [f30, fhev60, audio], "80_avc_30"),
            ("avc30_vs_hdr10_hev60", [f30, fhdr, audio], "80_avc_30"),
            ("avc60_vs_hdr10_hev60", [f60, fhdr, audio], "116_avc_60"),
        ]
        # Deterministic preference_key picks 60fps over 30fps and landscape over portrait
        matrix[1] = ("avc60_then_avc30", [f60, f30, audio], "116_avc_60")
        matrix[2] = ("land_then_port", [f30, fport, audio], "80_avc_30")
        for label, fmts, expect_id in matrix:
            with self.subTest(case=label):
                sel = list(video_output.h264_preferred(ydl, constraint_for(1080, None))({"formats": fmts}))
                self.assertTrue(sel)
                picked = sel[0]["requested_formats"][0]
                self.assertEqual(picked["format_id"], expect_id)
                card = qd.build({"duration": 60, "formats": fmts})["1080"]
                self.assertEqual(card.get("fps"), picked.get("fps"))
                self.assertEqual(card.get("width"), picked.get("width"))
                self.assertEqual(card.get("range"), picked.get("dynamic_range"))
                self.assertEqual(card.get("vcodec"), "H.264")

    def test_explicit_unavailable_codec_or_height_fails_without_silent_fallback(self):
        from link_downloader import video_output
        from link_downloader.batch_quality import constraint_for

        ydl = YoutubeDL({"quiet": True})
        fmts = [
            {"format_id": "80", "url": "https://example.invalid/80",
             "height": 1080, "width": 1920, "fps": 30, "vcodec": "avc1.640028",
             "acodec": "none", "ext": "mp4"},
            {"format_id": "30280", "url": "https://example.invalid/a",
             "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a"},
        ]
        # Explicit unavailable codec at 1080 -> empty (no silent H.264 fallback)
        choose_av1 = ydl.build_format_selector(video_output.selector("av1", constraint_for(1080, None)))
        self.assertEqual(list(choose_av1({"formats": fmts})), [])
        # Explicit unavailable height 2160 -> empty (no silent 1080 downgrade)
        choose_4k = ydl.build_format_selector(video_output.selector(None, constraint_for(2160, None)))
        self.assertEqual(list(choose_4k({"formats": fmts})), [])
        # Audio-only input yields empty video details and empty h264_preferred pick
        audio_only = [fmts[1]]
        self.assertEqual(qd.build({"formats": audio_only}), {})
        sel_audio = list(video_output.h264_preferred(ydl, constraint_for(1080, None))({"formats": audio_only}))
        self.assertEqual(sel_audio, [])

    def test_random_and_reversed_permutations_are_order_independent(self):
        import random
        from link_downloader import video_output
        from link_downloader.batch_quality import constraint_for

        ydl = YoutubeDL({"quiet": True})
        audio = {"format_id": "30280", "url": "https://example.invalid/a",
                 "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a", "tbr": 128}
        pool = [
            {"format_id": "80a", "url": "https://example.invalid/1?sig=AAA", "height": 1080, "width": 1920,
             "fps": 30, "dynamic_range": "SDR", "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 600},
            {"format_id": "80p", "url": "https://example.invalid/2?sig=BBB", "height": 1080, "width": 608,
             "fps": 30, "dynamic_range": "SDR", "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4", "tbr": 600},
            {"format_id": "116", "url": "https://example.invalid/3?sig=CCC", "height": 1080, "width": 1920,
             "fps": 60, "dynamic_range": "SDR", "vcodec": "avc1.640032", "acodec": "none", "ext": "mp4", "tbr": 1800},
            {"format_id": "125", "url": "https://example.invalid/4?sig=DDD", "height": 1080, "width": 1920,
             "fps": 60, "dynamic_range": "HDR10", "vcodec": "hev1.1.6", "acodec": "none", "ext": "mp4", "tbr": 2400},
        ]
        rng = random.Random(20261221)
        orders = [list(pool), list(reversed(pool))]
        for _ in range(8):
            copy_p = list(pool)
            rng.shuffle(copy_p)
            orders.append(copy_p)
        for perm in orders:
            fmts = perm + [audio]
            sel = list(video_output.h264_preferred(ydl, constraint_for(1080, None))({"formats": fmts}))
            picked = sel[0]["requested_formats"][0]
            card = qd.build({"duration": 60, "formats": fmts})["1080"]
            self.assertEqual(picked["format_id"], "116")
            self.assertEqual((card["fps"], card["width"], card["vcodec"]), (60.0, 1920, "H.264"))

    def test_missing_mixed_types_and_url_signature_invariance(self):
        from link_downloader import video_output

        a = {"format_id": "10", "height": 1080, "width": "1920", "fps": True,
             "tbr": float("nan"), "vcodec": "avc1.640028",
             "url": "https://example.invalid/v?token=SECRET_1", "http_headers": {"Cookie": "c1"}}
        b = {"format_id": "10", "height": 1080, "width": "1920", "fps": True,
             "tbr": float("nan"), "vcodec": "avc1.640028",
             "url": "https://other.invalid/v?token=SECRET_2", "http_headers": {"Cookie": "c2"}}
        self.assertEqual(video_output.preference_key(a), video_output.preference_key(b))
        self.assertEqual(video_output.preference_key(a), (1080.0, 0, 0.0, 0.0, 0.0, "10"))
        # Dict/None format_id, bool height, negative tbr, non-dict input never crash
        for weird in (
            None,
            {"format_id": {"nested": 1}, "height": False, "fps": float("inf"), "tbr": -5, "vcodec": "h264"},
            {"format_id": 42, "height": 720, "width": 1280, "fps": "60", "tbr": None, "vcodec": "hev1"},
        ):
            key = video_output.preference_key(weird)
            self.assertEqual(len(key), 6)
