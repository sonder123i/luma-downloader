"""Offline B04 checks for single-video quality details.

Everything is synthetic and local: no network, account, clipboard, notification
or packaging. Screenshots are grabbed from real Qt widgets on the offscreen
platform with local CJK faces loaded so the text is readable.
"""
from __future__ import annotations

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TMP = ROOT / ".tmp" / "c30"
TMP.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from link_downloader.media_binding import BoundCard, with_quality  # noqa: E402
from link_downloader.media_presentation import MediaPresentation  # noqa: E402
from link_downloader.preview_service import presentation  # noqa: E402
from link_downloader.preview_worker import size_estimates  # noqa: E402
from link_downloader.quality_details import (  # noqa: E402
    SIZE_EXACT,
    SIZE_ESTIMATED,
    SIZE_UNKNOWN,
    build,
    build_audio,
    sanitize,
    sanitize_audio,
    sanitize_locked,
)
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card import MediaCard  # noqa: E402
from link_downloader.ui.media_card_format import (  # noqa: E402
    ensure_cjk_fonts,
    quality_detail_text,
)

_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    theme_module.configure_application(_APP)
    ensure_cjk_fonts()
    import test_bilibili_parts as fixtures

    fixtures.setUpModule()  # the shared window fixture needs its own _APP bound


def sample_info(*, live=False, drm=False):
    """Two video qualities plus a standalone audio track, with hostile fields."""
    formats = [
        {"vcodec": "none", "acodec": "aac", "filesize": 2048, "ext": "m4a"},
        {"height": 360, "width": 640, "fps": 30, "vcodec": "h264", "acodec": "aac",
         "filesize": 100000, "ext": "mp4"},
        {"height": 1080, "width": 1920, "fps": 60, "vcodec": "vp9", "acodec": "none",
         "filesize_approx": 900000, "ext": "webm",
         "url": "https://example.com/token?sig=abc", "format": "1080 - signed",
         "http_headers": {"Cookie": "secret"}},
    ]
    if drm:
        formats.append({"height": 2160, "vcodec": "h264", "acodec": "aac",
                        "filesize": 999, "has_drm": True})
    return {"title": "离线样片", "is_live": live, "formats": formats}


def hostile_raw():
    return {
        "auto": {
            "width": 10**9, "height": 1080, "fps": 10**6,
            "vcodec": "https://evil.example/sig=abc", "acodec": "aac",
            "container": "mp4", "audio": "javascript:alert(1)", "merged": 1,
            "size_kind": "estimated", "url": "https://evil.example/key",
            "format": "raw signed format",
        },
        "https://evil.example": {"height": 720},
        "bad-height": {"height": 480},
    }


def bili_formats():
    """A Bilibili-like DASH list: three codecs per tier plus two audio tracks."""
    def video(fid, height, width, vcodec, kbps, tier):
        return {"format_id": fid, "format": tier, "height": height, "width": width,
                "fps": 30, "vcodec": vcodec, "acodec": "none", "ext": "mp4",
                "tbr": kbps, "protocol": "https", "url": "https://example.invalid/" + fid}
    return [
        video("30080", 1080, 1920, "avc1.640028", 598, "1080P 高清"),
        video("30077", 1080, 1920, "hev1.1.6", 500, "1080P 高清"),
        video("30078", 1080, 1920, "av01.0.08M", 450, "1080P 高清"),
        video("30064", 720, 1280, "avc1.64001F", 354, "720P 准高清"),
        video("30032", 480, 640, "avc1.64001F", 242, "480P 标清"),
        video("30016", 360, 640, "avc1.64001F", 194, "360P 流畅"),
        {"format_id": "30280", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a",
         "tbr": 100, "filesize": 1258291, "protocol": "https",
         "url": "https://example.invalid/30280"},
        {"format_id": "30216", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a",
         "tbr": 56, "filesize": 693248, "protocol": "https",
         "url": "https://example.invalid/30216"},
    ]


class TierTests(unittest.TestCase):
    def test_tier_is_whitelisted_and_urls_are_dropped(self):
        details = build({"formats": bili_formats()})
        self.assertEqual(details["1080"]["tier"], "1080P 高清")
        self.assertEqual(details["720"]["tier"], "720P 准高清")
        self.assertEqual(details["480"]["tier"], "480P 标清")
        self.assertEqual(details["360"]["tier"], "360P 流畅")
        text = repr(details)
        for leak in ("example.invalid", "sig=", "http"):
            self.assertNotIn(leak, text)

    def test_tier_whitelist_rejects_foreign_text(self):
        hostile = [
            "https://evil.example/1080P 高清",
            "<b>1080P 高清</b>",
            "1080P 高清<script>",
            "1080P",
            "高清",
            "1080P 高清 · 大会员",
            "1080P " + "高" * 40,
            "",
            None,
            123,
        ]
        for value in hostile:
            with self.subTest(value=value):
                details = build({"formats": [dict(height=1080, vcodec="avc1", acodec="none",
                                                  ext="mp4", format=value)]})
                self.assertNotIn("tier", details["1080"])

    def test_same_height_prefers_h264_over_hevc_and_av1(self):
        details = build({"formats": bili_formats()})
        self.assertEqual(details["1080"]["vcodec"], "H.264")
        self.assertEqual(details["auto"]["vcodec"], "H.264")
        self.assertEqual(details["auto"]["height"], 1080)

    def test_vertical_clip_keeps_its_own_tier(self):
        formats = [dict(format_id="30032", format="480P 标清", height=480, width=640,
                        fps=30, vcodec="avc1.64001F", acodec="none", ext="mp4",
                        tbr=242, protocol="https")]
        details = build({"formats": formats})
        self.assertEqual(details["480"]["tier"], "480P 标清")
        self.assertEqual((details["480"]["width"], details["480"]["height"]), (640, 480))


class AudioTests(unittest.TestCase):
    def test_build_audio_is_sorted_deduplicated_and_sanitised(self):
        rows = build_audio({"duration": 99, "formats": bili_formats()})
        self.assertEqual([r["format_id"] for r in rows], ["30280", "30216"])
        self.assertEqual(rows[0]["label"], "仅音频 · AAC · 100 kbps · M4A · 1.3 MB")
        self.assertEqual(rows[1]["label"], "仅音频 · AAC · 56 kbps · M4A · 693 KB")
        self.assertEqual(rows[0]["size_kind"], SIZE_EXACT)
        text = repr(rows)
        for leak in ("example.invalid", "http", "url"):
            self.assertNotIn(leak, text)

    def test_build_audio_rejects_foreign_ids_and_leaks(self):
        formats = [
            {"format_id": "ba", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a"},
            {"format_id": "30280; rm -rf", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a"},
            {"format_id": "30281", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a",
             "url": "https://evil.example/x?sig=1"},
            {"format_id": "30282", "vcodec": "h264", "acodec": "mp4a.40.2", "ext": "mp4"},
        ]
        rows = build_audio({"formats": formats})
        self.assertEqual([r["format_id"] for r in rows], ["30281"])
        self.assertNotIn("evil", repr(rows))

    def test_sanitize_audio_rebuilds_the_label_and_drops_unknowns(self):
        rows = sanitize_audio([
            {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
             "size_kind": SIZE_EXACT, "size_bytes": 1258291},
            {"format_id": "bad", "codec": "AAC", "container": "M4A", "kbps": 10,
             "size_kind": SIZE_EXACT, "size_bytes": 10},
            {"format_id": "30216", "codec": "https://evil", "container": "M4A", "kbps": 56,
             "size_kind": SIZE_EXACT, "size_bytes": 693248},
        ])
        self.assertEqual([r["format_id"] for r in rows], ["30280"])
        self.assertEqual(rows[0]["label"], "仅音频 · AAC · 100 kbps · M4A · 1.3 MB")
        self.assertNotIn("evil", repr(rows))
        self.assertEqual(sanitize_audio(None), [])


class LockedQualityTests(unittest.TestCase):
    def test_locked_rows_keep_only_whitelisted_fields(self):
        rows = sanitize_locked([
            {"label": "4K 超高清", "reason": "需要大会员账号",
             "url": "https://evil.example/sig=1", "cookies": "SESSDATA"},
            {"label": "1080P 60帧", "reason": "需要大会员账号"},
            {"label": "720P 准高清", "reason": "登录后可用"},
            {"label": "480P 标清", "reason": "需要大会员账号"},
            {"label": "https://evil.example", "reason": "需要大会员账号"},
            {"label": "360P 流畅", "reason": "随便写的原因"},
            "not-a-row",
        ])
        self.assertEqual([r["label"] for r in rows],
                         ["4K 超高清", "1080P 60帧", "720P 准高清", "480P 标清"])
        self.assertEqual(rows[0]["reason"], "需要大会员账号")
        self.assertEqual(rows[2]["reason"], "登录后可用")
        self.assertNotIn("evil", repr(rows))
        self.assertNotIn("SESSDATA", repr(rows))

    def test_locked_rows_are_deduplicated(self):
        rows = sanitize_locked([
            {"label": "4K 超高清", "reason": "需要大会员账号"},
            {"label": "4K 超高清", "reason": "登录后可用"},
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(sanitize_locked(None), [])

    def test_extended_bilibili_tier_names_accepted(self):
        rows = sanitize_locked([
            {"label": "8K 超高清", "reason": "需要大会员账号"},
            {"label": "1080P+", "reason": "需要大会员账号"},
            {"label": "1080P 高清60帧", "reason": "需要大会员账号"},
            {"label": "1080P 高码率", "reason": "需要大会员或登录后可用"},
        ])
        self.assertEqual([r["label"] for r in rows],
                         ["8K 超高清", "1080P+", "1080P 高清60帧", "1080P 高码率"])


class BuildTests(unittest.TestCase):
    def test_preference_split_and_source_size(self):
        info = sample_info()
        details = build(info)
        sizes = size_estimates(info)
        self.assertEqual(set(details), {"auto", "360", "1080"})
        merged = details["auto"]
        self.assertEqual((merged["width"], merged["height"], merged["fps"]), (1920, 1080, 60.0))
        self.assertEqual((merged["vcodec"], merged["acodec"], merged["container"]),
                         ("VP9", "AAC", "WebM"))
        self.assertEqual(merged["merged"], 1)
        self.assertEqual(merged["size_kind"], SIZE_ESTIMATED)
        self.assertEqual(sizes["auto"], 900000 + 2048)  # a merged audio track is counted
        direct = details["360"]
        self.assertEqual((direct["vcodec"], direct["acodec"]), ("H.264", "AAC"))
        self.assertEqual(direct["merged"], 0)
        self.assertEqual(direct["size_kind"], SIZE_EXACT)
        self.assertEqual(sizes["360"], 100000)
        text = repr(details)
        for leak in ("example.com", "sig=", "signed", "secret", "Cookie", "javascript"):
            self.assertNotIn(leak, text)

    def test_drm_live_and_bad_input_excluded(self):
        self.assertNotIn("2160", build(sample_info(drm=True)))
        self.assertEqual(build(sample_info(live=True)), {})
        self.assertEqual(build({"is_live": True}), {})
        self.assertEqual(build({"formats": "not-a-list"}), {})
        self.assertEqual(build(None), {})

    def test_unknown_fields_are_not_fabricated(self):
        info = {"formats": [{"height": 720, "ext": "unlisted-container"}]}
        details = build(info)
        self.assertEqual(details["720"]["audio"], 0)
        self.assertEqual(details["720"]["size_kind"], SIZE_UNKNOWN)
        for key in ("width", "fps", "vcodec", "acodec", "container"):
            self.assertNotIn(key, details["720"])
        item = presentation({"title": "未知样例", "quality_details": details}, 1)
        item = replace(item, quality_key="720")
        self.assertEqual(quality_detail_text(item), "720p · 音轨未知 · 大小未知")
        self.assertEqual(quality_detail_text(replace(item, quality_key="9999")), "")

    def test_explicit_silence_and_profile_labels(self):
        fmt = dict(height=720, vcodec="avc1.64001F", acodec="none")
        item = presentation({"title": "sample", "quality_details": build(fmt)}, 1)
        self.assertIn("无音轨", quality_detail_text(item))
        fmt.update(acodec="mp4a.40.2", filesize=512, protocol="https")
        fields = build(fmt)
        self.assertEqual(fields["auto"]["vcodec"], "H.264")
        self.assertEqual(fields["auto"]["acodec"], "AAC")
        self.assertFalse(with_quality(item, None, {"auto": 512}, fields).estimated)
        fmt["protocol"] = "m3u8_native"
        self.assertEqual(build(fmt)["auto"]["size_kind"], SIZE_ESTIMATED)

    def test_malformed_numeric_fields(self):
        result = sanitize({"²": {}, "9"*5000: {}, "auto": {"fps": 10**400}})
        self.assertEqual(list(result), ["auto"])
        self.assertNotIn("fps", result["auto"])

    def test_sanitize_drops_everything_outside_the_whitelist(self):
        clean = sanitize(hostile_raw())
        self.assertEqual(list(clean), ["auto"])
        fields = clean["auto"]
        self.assertNotIn("width", fields)  # 10**9 is out of bounds
        self.assertNotIn("fps", fields)
        self.assertNotIn("vcodec", fields)  # a URL is never a codec label
        self.assertEqual(fields["acodec"], "AAC")
        self.assertEqual(fields["size_kind"], SIZE_UNKNOWN)  # string kind rejected
        text = repr(clean)
        for leak in ("evil", "javascript", "http", "signed"):
            self.assertNotIn(leak, text)
        self.assertEqual(sanitize(None), {})

    def test_presentation_sanitizes_metadata(self):
        item = presentation({"title": "脱敏", "quality_details": hostile_raw()}, 7)
        self.assertEqual(list(item.quality_details), ["auto"])
        self.assertNotIn("evil", repr(item.quality_details))


class CardTests(unittest.TestCase):
    def item(self):
        info = sample_info()
        details = build(info)
        return presentation({"title": "样片", "quality_details": details},
                            1), details, size_estimates(info)

    def test_selection_change_and_non_video_residue(self):
        item, details, sizes = self.item()
        card = BoundCard("detail")
        card.bind_result(item, "", sizes)
        self.assertIn("1920×1080", card.detail_line.text())
        self.assertIn("预估，非成品保证", card.detail_line.text())
        card.quality_changed(360, "video")
        self.assertEqual(card.item.quality_key, "360")
        self.assertEqual(card.item.quality, "360p")
        self.assertIn("640×360", card.detail_line.text())
        self.assertIn("H.264/AAC", card.detail_line.text())
        self.assertIn("来源大小", card.detail_line.text())
        card.quality_changed(None, "video")
        self.assertEqual(card.item.quality, "自动最佳")
        self.assertIn("1920×1080", card.detail_line.text())
        card.quality_changed(360, "audio")
        self.assertFalse(card.detail_line.isVisible())
        self.assertEqual(card.detail_line.text(), "")
        self.assertEqual(card.item.quality, "")
        self.assertIsNone(card.item.size_bytes)
        card.bind_result(None)
        self.assertIsNone(card.item)
        self.assertEqual(card.detail_line.text(), "")

    def test_old_data_has_no_details(self):
        old = MediaPresentation(row_id="old", revision=1, title="旧数据", state="ready")
        self.assertEqual(old.quality_details, {})
        self.assertEqual(old.quality_key, "")
        card = MediaCard("detail")
        card.bind(old)
        self.assertFalse(card.detail_line.isVisible())
        self.assertEqual(quality_detail_text(old), "")
        updated = with_quality(old, 720, {"720": 123})
        self.assertEqual(updated.size_bytes, 123)
        self.assertEqual(updated.quality_details, {})

    def test_non_detail_modes_never_show_details(self):
        item, details, sizes = self.item()
        item = replace(item, quality_key="auto")
        for mode in ("compact", "queue", "history"):
            card = MediaCard(mode)
            card.bind(item)
            self.assertFalse(card.detail_line.isVisible())
            card.deleteLater()


class EntrySyncTests(unittest.TestCase):
    """Both the unified entry and the video page use the same visible details."""

    def test_both_entries_follow_the_quality_combo(self):
        import test_bilibili_parts as fixtures

        case = fixtures.BilibiliPartsWindowTest()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        window = case.make_window()
        window.show()  # the fixture builds a hidden window by default
        _APP.processEvents()
        info = sample_info()
        details = build(info)
        sizes = size_estimates(info)

        page = window.link_page
        case.parse(window, fixtures.PLAIN_URL)
        entry = case.select_entry(window, 0)
        page.video_ready(entry, dict(title=fixtures.PLAIN_TITLE, heights=[360, 1080],
                                     sizes=sizes, quality_details=details,
                                     cover_key="", duration_ms=91000))
        page.show_detail(entry)
        page.quality.setCurrentIndex(page.quality.findData(360))
        self.assertEqual(page.preview_strip.item.quality_key, "360")
        self.assertIn("640×360", page.preview_strip.detail_line.text())
        self.assertTrue(page.preview_strip.detail_line.isVisible())

        window.tabs.setCurrentIndex(1)  # the video-download tab owns this card
        window.url.setText(fixtures.PLAIN_URL)
        window.show_outcome(dict(kind="result", title="样片", heights=[360, 1080],
                                 sizes=sizes, quality_details=details))
        window.quality.setCurrentIndex(window.quality.findData(360))
        self.assertEqual(window.preview_strip.item.quality_key, "360")
        self.assertIn("640×360", window.preview_strip.detail_line.text())
        self.assertTrue(window.preview_strip.detail_line.isVisible())

        theme_module.apply_theme(_APP, "light")
        _APP.processEvents()
        for widget, name in ((page.detail, "c30_unified_entry.png"),
                             (window.preview_strip, "c30_video_page.png")):
            path = TMP / name
            self.assertTrue(widget.grab().toImage().save(str(path)), path)


class ScreenshotTests(unittest.TestCase):
    def test_light_dark_and_narrow_windows(self):
        info = sample_info()
        details = build(info)
        item = replace(presentation({"title": "画质详情 · 离线样片", "quality_details": details}, 1),
                       quality="自动最佳", quality_key="auto", size_bytes=size_estimates(info)["auto"],
                       estimated=True, platform="哔哩哔哩", author="测试作者")
        host = QWidget()
        host.setWindowTitle("C30 quality details")
        layout = QVBoxLayout(host)
        card = MediaCard("detail")
        layout.addWidget(card)
        host.show()
        for mode, width in (("light", 520), ("dark", 520), ("light", 900), ("dark", 900)):
            with self.subTest(mode=mode, width=width):
                palette = theme_module.apply_theme(_APP, mode)
                card.refresh(palette)
                card.bind(item)
                card.resize(width, card.minimumHeight())
                host.resize(width, card.minimumHeight() + 20)
                _APP.processEvents()
                line = card.detail_line
                self.assertTrue(line.isVisible())
                rect = line.geometry()
                self.assertGreater(rect.width(), 24)
                self.assertLessEqual(rect.right(), card.width())
                self.assertLessEqual(rect.bottom(), card.height())
                stats = card.stats.geometry()
                status = card.status.geometry()
                self.assertGreaterEqual(rect.top(), stats.bottom())
                self.assertGreaterEqual(status.top(), rect.bottom())
                image = card.grab().toImage()
                self.assertFalse(image.isNull())
                path = TMP / f"c30_{mode}_{'narrow' if width == 520 else 'wide'}.png"
                self.assertTrue(image.save(str(path)), path)
                self.assertGreater(path.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
