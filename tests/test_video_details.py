"""B03 focused checks: sanitised single-video details on both result entries.

Offscreen only. Uses the existing in-process Bilibili fixture for the two
pages; no network, account, clipboard, notification, packaging or persistence
of details is involved.
"""
from __future__ import annotations

import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from link_downloader import preview_worker as worker  # noqa: E402
from link_downloader.media_binding import BoundCard  # noqa: E402
from link_downloader.media_presentation import MediaPresentation  # noqa: E402
from link_downloader.preview_service import presentation  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402
from link_downloader.ui.video_details import VideoDetailsDialog  # noqa: E402
from link_downloader.video_details import (  # noqa: E402
    MAX_DESCRIPTION,
    build,
    clean_description,
    has_details,
    plain_text,
    sanitize,
)

import test_bilibili_parts as fixtures  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    fixtures.setUpModule()
    theme_module.apply_theme(_APP, "light")
    ensure_cjk_fonts()


class DetailsDataTests(unittest.TestCase):
    def test_build_fields_and_real_zero(self):
        details = build(dict(description="  一段简介\n第二行  ", view_count=0,
                             uploader="作者", http_headers={"Cookie": "private"},
                             thumbnail="https://x.test/c?secret=1"))
        self.assertEqual(details, {"description": "一段简介 第二行", "view_count": 0})
        for bad in (-1, True, 1.5, "12", 10**13):
            self.assertNotIn("view_count", build(dict(view_count=bad)))

    def test_live_and_replay_only(self):
        self.assertEqual(build(dict(is_live=True))["live"], "live")
        self.assertEqual(build(dict(live_status="is_live"))["live"], "live")
        self.assertEqual(build(dict(was_live=True))["live"], "replay")
        self.assertEqual(build(dict(live_status="post_live"))["live"], "replay")
        self.assertNotIn("live", build(dict(is_live=False, was_live=False, live_status="")))
        self.assertNotIn("live", build(dict(live_status="未分类")))

    def test_episode_uses_only_explicit_fields(self):
        details = build(dict(episode_number=3, episode_count=12,
                             playlist_index=99, n_entries=500, formats=[{}] * 40))
        self.assertEqual(details, {"episode_number": 3, "episode_count": 12})
        self.assertEqual(build(dict(part_number=2, part_count=5)),
                         {"episode_number": 2, "episode_count": 5})
        self.assertNotIn("episode_count", build(dict(episode_number=13, episode_count=12)))
        self.assertEqual(build(dict(playlist_index=2, n_entries=50)), {})

    def test_description_removes_markup_and_secrets(self):
        raw = ("<a href='https://x.test/a?token=abc'>简介</a> &lt;b&gt;正文&lt;/b&gt; "
               "https://evil.test/p www.bad.cn/x a@b.cn?y=1\nCookie: private "
               "token=abcdef sign=123 \x00\x01")
        text = clean_description(raw)
        for token in ("<", ">", "http", "www", "token", "sign", "Cookie", "private", "a@b.cn"):
            self.assertNotIn(token, text)
        self.assertIn("简介", text)
        self.assertIn("正文", text)
        self.assertEqual(clean_description("https://only.test/?token=x"), "")
        self.assertEqual(plain_text(None), "")

    def test_multivalue_headers_and_email_leave_no_fragments(self):
        for secret in ("Authorization: Bearer TEST_VALUE", "Cookie: sid=ONE; uid=TWO",
                       "private@example.cn", "Bearer TEST_VALUE", "api_key=secret",
                       "Auth\x00orization: Bearer TEST_VALUE"):
            with self.subTest(secret=secret):
                raw = "简介 " + secret + "\n正文"
                self.assertEqual(build(dict(description=raw))["description"], "简介 正文")
                self.assertEqual(sanitize(dict(description=raw))["description"], "简介 正文")

    def test_description_is_bounded(self):
        text = clean_description("长" * 2000)
        self.assertLessEqual(len(text), MAX_DESCRIPTION)
        self.assertTrue(text.endswith("…"))
        self.assertEqual(clean_description("   "), "")
        self.assertEqual(clean_description(["x"]), "")

    def test_sanitize_and_has_details(self):
        self.assertFalse(has_details(None))
        self.assertFalse(has_details({}))
        self.assertFalse(has_details(dict(description="  ", view_count=-1,
                                          episode_number=0, live="unknown")))
        self.assertTrue(has_details(dict(view_count=0)))
        self.assertEqual(sanitize(dict(view_count=True, episode_number=True,
                                       episode_count="3", live="<b>x</b>",
                                       description=["x"], private="secret")), {})
        cleaned = sanitize(dict(description="<i>你好</i>", view_count=7, live="live",
                                episode_number=2, episode_count=9))
        self.assertEqual(sanitize(cleaned), cleaned)

    def test_presentation_carries_only_sanitised_details(self):
        frame = dict(title="标题", video_details=dict(description="<b>简介</b>", view_count=0,
                                                      live="live", episode_number=2,
                                                      episode_count=8, private="secret"))
        item = presentation(frame, 4)
        self.assertEqual(item.video_details, dict(description="简介", view_count=0,
                                                  live="live", episode_number=2, episode_count=8))
        self.assertEqual(presentation(dict(title="旧数据"), 5).video_details, {})
        self.assertEqual(replace(item, quality="720p").video_details, item.video_details)

    def test_deliver_keeps_details_and_drops_private_info(self):
        info = dict(title="测试", thumbnail="https://x.test/c?sig=secret",
                    uploader="频道", view_count=0, is_live=True,
                    description="<a href='https://x.test/?token=abc'>简单介绍</a>",
                    episode_number=3, episode_count=12,
                    http_headers={"Cookie": "private"}, webpage_url="https://x.test/p?t=private")
        frames = []

        def send(kind, **data):
            frames.append((kind, data))

        with patch.object(worker, "fetch_image", side_effect=TimeoutError):
            worker.deliver(info, {"title": "测试"}, {}, send)
        self.assertEqual([kind for kind, _ in frames], ["metadata", "result"])
        metadata = frames[0][1]
        self.assertEqual(metadata["video_details"], dict(
            description="简单介绍", view_count=0, live="live",
            episode_number=3, episode_count=12))
        self.assertEqual(metadata["author"], "频道")
        self.assertNotIn("secret", repr(frames))
        self.assertNotIn("private", repr(frames))
        self.assertNotIn("http", repr(metadata["video_details"]))


def detail_item(**overrides):
    values = dict(row_id="row-1", revision=1, title="中文详情标题", state="ready",
                  platform="哔哩哔哩", author="测试作者", published="2026-12-10",
                  video_details=dict(description="这是一个简短的简介。", view_count=0,
                                     live="live", episode_number=3, episode_count=12))
    values.update(overrides)
    return MediaPresentation(**values)


class CardDetailTests(unittest.TestCase):
    def setUp(self):
        self.card = BoundCard("detail")
        self.card.resize(760, 132)
        self.card.refresh(theme_module.palette_for("light"))
        self.card.show()
        self.addCleanup(self.card.deleteLater)
        self.addCleanup(self.card.close_details)
        _APP.processEvents()

    def labels(self, dialog):
        return [label.text() for label in dialog.findChildren(QLabel)]

    def test_entry_only_when_details_exist(self):
        self.card.bind(detail_item())
        self.assertEqual(self.card.actions(), ("enqueue", "preview", "details"))
        button = self.card.button_for("details")
        self.assertIsNotNone(button)
        self.assertEqual(button.text(), "详情")
        self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.StrongFocus)
        self.assertTrue(button.isEnabled())
        self.card.bind(replace(detail_item(), video_details={}))
        self.assertEqual(self.card.actions(), ("enqueue", "preview"))
        self.assertIsNone(self.card.button_for("details"))

    def test_click_space_and_enter_all_emit_details(self):
        self.card.bind(detail_item())
        seen = []
        self.card.action_requested.connect(lambda *args: seen.append(args))
        button = self.card.button_for("details")
        QTest.keyClick(button, Qt.Key.Key_Space)
        QTest.keyClick(button, Qt.Key.Key_Return)
        button.click()
        self.assertEqual(seen, [("row-1", 1, "details")] * 3)

    def test_details_open_without_page_target(self):
        self.card.bind(detail_item())
        self.assertTrue(self.card.trigger_action("details"))
        dialog = self.card._details_dialog
        self.assertIsInstance(dialog, VideoDetailsDialog)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.windowTitle(), "视频详情")

    def test_dialog_rows_keep_real_values(self):
        self.card.bind(detail_item())
        self.card.trigger_action("details")
        texts = self.labels(self.card._details_dialog)
        for expected in ("测试作者", "2026-12-10", "0 次播放", "直播中",
                         "第 3 集 / 共 12 集", "这是一个简短的简介。"):
            self.assertIn(expected, texts)
        self.assertTrue(all(label.textFormat() == Qt.TextFormat.PlainText
                            for label in self.card._details_dialog.findChildren(QLabel)))

    def test_replay_and_partial_episodes(self):
        self.card.bind(detail_item(video_details=dict(live="replay", episode_number=5,
                                                      view_count=0)))
        self.card.trigger_action("details")
        texts = self.labels(self.card._details_dialog)
        self.assertIn("回放", texts)
        self.assertIn("第 5 集", texts)
        self.assertFalse(any("共 " in text for text in texts))
        self.card.close_details()
        self.card.bind(detail_item(video_details=dict(episode_count=9)))
        self.card.trigger_action("details")
        texts = self.labels(self.card._details_dialog)
        self.assertIn("共 9 集", texts)
        self.assertFalse(any(text == "状态" for text in texts))

    def test_long_chinese_is_bounded_and_wrapped(self):
        details = build(dict(description="很长的内容" * 500, view_count=12345678))
        self.card.bind(detail_item(video_details=details))
        self.card.trigger_action("details")
        dialog = self.card._details_dialog
        body = dialog.findChild(QLabel, "videoDescription")
        self.assertIsNotNone(body)
        self.assertLessEqual(len(body.text()), MAX_DESCRIPTION)
        self.assertTrue(body.wordWrap())
        self.assertIn("12,345,678 次播放", self.labels(dialog))
        self.assertLessEqual(dialog.width(), 520)
        self.assertLess(dialog.height(), 640)

    def test_leaking_source_never_reaches_the_dialog(self):
        details = build(dict(description=("<script>alert(1)</script> https://x.test/?token=abc "
                                          "Cookie: private 令牌: xyz 你好"),
                             view_count=0, playlist_index=4))
        self.card.bind(detail_item(title="<b>标题</b> https://x.test/?token=s",
                                   author="https://evil.test", video_details=details))
        self.card.trigger_action("details")
        dialog = self.card._details_dialog
        for label in dialog.findChildren(QLabel):
            for text in (label.text(), label.toolTip(), label.accessibleName()):
                for token in ("<", ">", "http", "token", "Cookie", "private", "alert"):
                    self.assertNotIn(token, text)

    def test_switch_clear_and_close_release_details(self):
        self.card.bind(detail_item())
        self.card.trigger_action("details")
        first = self.card._details_dialog
        self.card.bind_result(detail_item(row_id="row-2", video_details=dict(view_count=5)))
        self.assertFalse(first.isVisible())
        self.assertIsNone(self.card._details_dialog)
        self.card.trigger_action("details")
        QTest.keyClick(self.card._details_dialog, Qt.Key.Key_Escape)
        _APP.processEvents()
        self.assertIsNone(self.card._details_dialog)
        self.card.bind_result(detail_item())
        self.card.trigger_action("details")
        last = self.card._details_dialog
        self.card.bind_result()
        self.assertFalse(last.isVisible())
        self.assertIsNone(self.card._details_dialog)


class EntryTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.BilibiliPartsWindowTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.window = self.case.make_window()

    def test_video_page_single_result(self):
        window = self.window
        window.tabs.setCurrentIndex(1)
        window.show_outcome(dict(kind="result", title="视频页样片", heights=[720], sizes={},
                                 video_details=dict(description="视频页简介", view_count=0,
                                                    live="live", episode_number=1,
                                                    episode_count=6)))
        card = window.preview_strip
        self.assertEqual(card.actions(), ("enqueue", "preview", "details"))
        button = next(b for b in card.findChildren(QPushButton)
                      if b.property("action") == "details")
        self.assertTrue(button.isEnabled())
        self.assertEqual(button.text(), "详情")
        self.assertTrue(card.trigger_action("details"))
        dialog = card._details_dialog
        self.assertIn("0 次播放", [label.text() for label in dialog.findChildren(QLabel)])
        self.assertIn("视频页简介", [label.text() for label in dialog.findChildren(QLabel)])

    def test_unified_entry_single_result(self):
        window = self.window
        page = window.link_page
        entries = self.case.parse(window, fixtures.PLAIN_URL)
        entry = entries[0]
        page.video_ready(entry, dict(title=fixtures.PLAIN_TITLE, heights=[], sizes={},
                                     video_details=dict(description="统一入口简介", view_count=8,
                                                        live="replay", episode_number=2,
                                                        episode_count=4)))
        self.case.select_entry(window, 0)
        card = page.preview_strip
        self.assertEqual(card.actions(), ("enqueue", "preview", "details"))
        self.assertTrue(card.trigger_action("details"))
        texts = [label.text() for label in card._details_dialog.findChildren(QLabel)]
        self.assertIn("统一入口简介", texts)
        self.assertIn("8 次播放", texts)
        self.assertIn("回放", texts)

    def test_unified_entry_old_metadata_has_no_entry(self):
        window = self.window
        page = window.link_page
        entries = self.case.parse(window, fixtures.PLAIN_URL)
        page.video_ready(entries[0], dict(title=fixtures.PLAIN_TITLE, heights=[], sizes={},
                                          video_details={"view_count": -1}))
        self.case.select_entry(window, 0)
        card = page.preview_strip
        self.assertEqual(card.actions(), ("enqueue", "preview"))
        self.assertIsNone(card.button_for("details"))
        self.assertFalse(card.trigger_action("details"))


if __name__ == "__main__":
    unittest.main()
