"""Offline regression cases for workbench dispatch, previews and exact selection."""
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from link_downloader import domestic_short_links, quality_details, worker, x_gallery
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.preview_bridge import _qualities_from_frame, pick_inspect_operation
from tests.test_next_ui_contracts import _ManualJob
from tests.test_x_gallery import POST_ID, photo, status, video_media


X = f"https://mobile.twitter.com/example/status/{POST_ID}"
BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
SERIES = "https://www.douyin.com/mix/1234567890"


class IndexedPost(unittest.TestCase):
    def test_only_requested_item_even_when_earlier_item_unavailable(self):
        url = X + "/video/2?s=21"
        self.assertEqual(pick_inspect_operation(url), "inspect_x_gallery")
        with patch.object(x_gallery, "_status", return_value=status(media=[
                photo(url="https://untrusted.example/image"), video_media(), photo()])):
            _, entries = x_gallery.inspect_gallery(url)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["index"], 2)
            self.assertTrue(entries[0]["selection"].startswith("video.2."))
            self.assertNotIn("https:", str(entries))
            for suffix in ("/photo/2", "/photo/1", "/video/4", "/photo/0"):
                with self.assertRaises(x_gallery.GalleryError):
                    x_gallery.inspect_gallery(X + suffix)

    def test_animation_and_pure_video_revalidated_after_order_change(self):
        for kind in ("animated_gif", "video"):
            media = [video_media(media_id="123"), video_media(media_id="456", kind=kind)]
            with patch.object(x_gallery, "_status", return_value=status(media=media)):
                _, entries = x_gallery.inspect_gallery(X + "/video/2/")
            self.assertEqual(bool(entries[0].get("animated")), kind == "animated_gif")
            internal = x_gallery.selection_url(X, entries[0]["selection"])
            with patch.object(x_gallery, "_status", return_value=status(media=media[::-1])), \
                    patch.object(x_gallery, "_download") as save:
                with self.assertRaises(x_gallery.GalleryError):
                    x_gallery.download_media(internal, ".")
                save.assert_not_called()

    def test_preserve_positions_in_syndication_and_reject_lookalikes(self):
        raw = status()
        raw["mediaDetails"] = [None, photo()]
        with patch.object(x_gallery, "_status", return_value=raw):
            _, rows = x_gallery.inspect_gallery(X + "/photo/2")
            self.assertEqual(rows[0]["index"], 2)
        for url in (X.replace(".com/", ".com.invalid/"), X.replace("https:", "http:"),
                    X.replace("https://", "https://bad@"), X + "/extra"):
            self.assertIsNone(x_gallery.indexed_ref(url + "/photo/2"))

    def test_quality_data_only_contains_bounded_fields(self):
        formats = [dict(height=720, width=1280, vcodec="avc1.4d401f", acodec="mp4a.40.2",
                        dynamic_range="HDR10", fps=29.97, tbr=4200, ext="mp4")]
        details = quality_details.build({"formats": formats})
        details["auto"]["label"] = details["auto"]["range"] = "https://bad.example/secret"
        payload = dict(heights=[720,720], quality_details=details, sizes={"auto": 1234,"720":1234},
                       source_choices={"720":{"compatible":"unsafe secret"}})
        auto, choice = _qualities_from_frame(payload)
        for label in ("1280 × 720", "29.97 fps", "HDR10", "4200 kb/s", "H.264", "AAC"):
            self.assertIn(label, choice["description"])
        self.assertTrue(choice["estimated"])
        self.assertNotIn("secret", repr([auto,choice]))

    def test_vertical_tier_label_and_full_description(self):
        formats = [
            dict(format_id="30032", format="480P 标清", height=480, width=640, fps=30,
                 vcodec="avc1.64001F", acodec="none", ext="mp4", tbr=242, protocol="https"),
            dict(format_id="30280", vcodec="none", acodec="mp4a.40.2", ext="m4a", tbr=100,
                 protocol="https"),
        ]
        info = {"duration": 99, "formats": formats}
        details = quality_details.build(info)
        sizes = {"auto": 2900000, "480": 2900000}
        items = _qualities_from_frame(dict(heights=[480], quality_details=details, sizes=sizes))
        auto, choice = items
        self.assertEqual(choice["label"], "480P 标清")
        self.assertNotEqual(choice["label"], "640p")
        self.assertEqual(auto["label"], "自动最佳")
        self.assertEqual(auto["description"], choice["description"])
        self.assertEqual(choice["description"],
                         "480P 标清 · 640 × 480 · 30 fps · H.264 · 242 kb/s · AAC · 约 2.9 MB")
        self.assertEqual(choice["value"], 480)

    def test_tier_falls_back_to_height_without_site_name(self):
        formats = [dict(height=1080, width=1920, vcodec="avc1.640028", acodec="none",
                        ext="mp4", format="1080 - signed")]
        details = quality_details.build({"formats": formats})
        items = _qualities_from_frame(dict(heights=[1080], quality_details=details, sizes={}))
        self.assertEqual(items[1]["label"], "1080p")

    def test_audio_streams_and_locked_qualities_from_frame(self):
        frame = dict(
            heights=[1080], quality_details={}, sizes={},
            audio_streams=[
                {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                 "size_kind": 2, "size_bytes": 1258291, "label": "仅音频 · AAC · 100 kbps · M4A · 1.3 MB"},
                {"format_id": "30216", "codec": "AAC", "container": "M4A", "kbps": 56,
                 "size_kind": 2, "size_bytes": 693248, "label": "仅音频 · AAC · 56 kbps · M4A · 693 KB"},
            ],
            locked_qualities=[
                {"label": "4K 超高清", "reason": "需要大会员账号"},
                {"label": "1080P 60帧", "reason": "需要大会员账号"},
            ],
        )
        from link_downloader.next_ui.preview_bridge import (
            _audio_streams_from_frame, _locked_qualities_from_frame)
        audio = _audio_streams_from_frame(frame)
        self.assertEqual([r["format_id"] for r in audio], ["30280", "30216", ""])
        self.assertEqual(audio[-1]["label"], "仅音频 · 转为 MP3")
        self.assertEqual(audio[-1]["mode"], "audio")
        self.assertEqual(audio[0]["mode"], "original_audio")
        locked = _locked_qualities_from_frame(frame)
        self.assertEqual([r["label"] for r in locked], ["4K 超高清", "1080P 60帧"])
        # Hostile input is dropped, not rendered.
        bad = _audio_streams_from_frame({"audio_streams": [{"format_id": "x", "codec": "AAC"}]})
        self.assertEqual([r["format_id"] for r in bad], [""])
        self.assertEqual(_locked_qualities_from_frame(
            {"locked_qualities": [{"label": "https://evil", "reason": "需要大会员账号"}]}), [])

    def test_known_errors_keep_private_text_out(self):
        for reason, text in (("HTTP Error 429", "稍后"), ("HTTP Error 403", "拒绝"),
                             ("HTTP Error 410", "移除"), ("Sign in to confirm", "登录"),
                             ("DRM-protected", "DRM")):
            msg = worker.download_error(Exception(reason + " https://test/secret"), "inspect")
            self.assertIn(text, msg)
            self.assertNotIn("secret", msg)


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.jobs = []
        self.c = RealStageController(data_dir=Path(temp.name), start_engine=False,
            enable_preview_jobs=True, job_factory=lambda p: self.jobs.append(_ManualJob(p)) or self.jobs[-1])
        self.addCleanup(self.c.shutdown)
        self.c._params["saveDirectory"] = temp.name

    @property
    def row(self):
        return self.c.parsedEntriesModel.activeEntry

    def finish(self, **kw):
        self.jobs[-1].completed.emit(dict(kind="result", **kw))

    def test_short_bili_to_collection_and_detail(self):
        self.c.submitMixedText("https://b23.tv/abc123")
        self.assertEqual(self.jobs[0].request["operation"], "expand_share")
        self.finish(expanded_url=BV + "?p=2&share_source=copy")
        self.assertEqual(self.jobs[1].request["operation"], "inspect_parts")
        self.assertIn("p=2", self.jobs[1].request["url"])
        self.assertNotIn("share_source", self.jobs[1].request["url"])
        self.finish(parts=[dict(page=i, url=BV+f"?p={i}", title=f"P{i}") for i in [1,2]])
        self.assertEqual(self.jobs[-1].request["operation"], "inspect")
        self.assertEqual(self.row["partCount"], 2)
        self.assertEqual(self.row["selectedCount"], 1)

    def test_unsafe_or_empty_expansion(self):
        self.c.submitMixedText("https://b23.tv/xyz")
        self.finish(expanded_url="https://other.example/video/BV1EHmZzcEP6")
        self.assertEqual(self.row["status"], "failed")
        self.c.submitMixedText("https://b23.tv/xyz")
        self.finish(expanded_url="")
        self.assertEqual(self.jobs[-1].request["operation"], "inspect")
        self.assertEqual(len(self.jobs), 3)

    def test_douyin_series_only_uses_public_ids(self):
        ref = domestic_short_links.resolve_url("douyin", SERIES + "?tracking=private")
        self.assertEqual(ref.media_type, "series")
        self.c.submitMixedText("https://v.douyin.com/abc123/")
        self.finish(media_type="series", inspect_url=SERIES)
        self.assertEqual(self.jobs[-1].request["operation"], "inspect_douyin_series")
        self.finish(title="合集", entries=[{"id":"12345678", "url":"https://bad.example"},
                     {"id":"12345678"}, {"id":"12345679"}, {"id":"bad"}])
        self.assertEqual(self.row["collectionCount"], 2)
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.assertEqual([t["url"] for t in self.c._video_queue.tasks.values()],
                         ["https://www.douyin.com/video/12345678","https://www.douyin.com/video/12345679"])

    def test_empty_series_cannot_be_queued(self):
        self.c.submitMixedText(SERIES)
        self.finish(entries=[{"url":"https://invalid.example"}])
        self.assertFalse(self.row["canEnqueue"])
        self.assertEqual(self.row["status"], "failed")

    def test_exact_media_queue(self):
        url = X + "/photo/2"
        self.c.submitMixedText(url)
        with patch.object(x_gallery, "_status", return_value=status(media=[video_media(),photo()])):
            title, entries = x_gallery.inspect_gallery(url)
        self.finish(media_type="gallery", title=title, entries=entries)
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        task, = self.c._video_queue.tasks.values()
        self.assertEqual(task["operation"], "download_x_media")
        self.assertIn("#media=image.2.", task["url"])

    def test_shared_cover_and_independent_save(self):
        self.c.submitMixedText("https://example.org/a\nhttps://example.org/b")
        for job in self.jobs:
            job.metadata_ready.emit(dict(cover_key="same", title="共享封面"))
        self.finish(width=1,height=1,rgba=base64.b64encode(bytes(4)).decode())
        self.assertEqual([row["coverState"] for row in self.c.parsedEntriesModel.all_entries()], ["ready"]*2)
        self.assertFalse(self.c._preview_bridge.is_busy)
        self.c.saveCurrentCover(self.c.selectedEntryKey)
        self.c.saveCurrentCover(self.c.selectedEntryKey)
        task, = self.c._video_queue.tasks.values()
        self.assertEqual(task["operation"], "download_cover")
        self.assertEqual(self.row["status"], "ready")
        self.assertTrue(self.row["canEnqueue"])

    def test_recover_quality_reselect_and_enqueue_only_failed_video(self):
        queue = self.c._video_queue
        queue.schedule = lambda: None
        url = "https://example.org/video"
        self.c.submitMixedText(url)
        self.jobs[-1].metadata_ready.emit(dict(title="单集", heights=[1080]))
        self.c.updateParams(dict(qualityHeight=1080))
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        old, = queue.tasks.values()
        self.assertTrue(queue.commit_task(dict(old, status="failed", error="所选清晰度不可用")))
        self.assertTrue(queue.commit_task(dict(old, id="done", url="https://example.org/other", status="completed")))
        self.c.navigate("queue")
        self.c.recoverTask("video:" + old["id"])
        self.assertEqual(len(self.jobs), 2)
        self.jobs[-1].metadata_ready.emit(dict(title="单集", heights=[480, 720]))
        self.assertEqual(len(queue.tasks), 2)
        self.c.updateParams(dict(qualityHeight=720))
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.assertEqual(queue.tasks["done"]["status"], "completed")
        self.assertEqual(queue.tasks[old["id"]]["status"], "failed")
        self.assertEqual([(t["url"], t["height"]) for t in queue.tasks.values() if t["status"] == "queued"],
                         [(url, 720)])

    def test_late_preview_cannot_reset_other_cards_quality(self):
        self.c.submitMixedText("https://example.org/a\nhttps://example.org/b")
        first, second = self.c.parsedEntriesModel.all_entries()
        self.c.activateEntry(second["entryKey"])
        self.jobs[1].metadata_ready.emit(dict(title="当前作品", heights=[720, 1080]))
        self.c.updateParams(dict(qualityHeight=1080))
        self.jobs[0].metadata_ready.emit(dict(title="另一作品", heights=[480]))
        self.assertEqual(self.row["title"], "当前作品")
        self.assertEqual(self.c.params["qualityHeight"], 1080)
        other = self.c.parsedEntriesModel.get_entry(first["entryKey"])
        self.assertEqual(other["title"], "另一作品")
        self.assertFalse(other.get("qualityReset"))

    def test_conflicting_codec_and_refresh(self):
        self.c.submitMixedText("https://example.org/video")
        self.jobs[-1].metadata_ready.emit(dict(heights=[720],video_codecs={"720":["h264"]}))
        self.c.updateParams(dict(qualityHeight=720,videoCodec="av1"))
        self.assertFalse(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.jobs[-1].metadata_ready.emit(dict(heights=[480]))
        self.assertEqual(self.c.params["qualityHeight"],-1)
