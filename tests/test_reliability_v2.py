"""Stage 1 offline fixtures. No live accounts, public network or browser sessions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from link_downloader import (
    bilibili, channels, domestic_share, douyin_gallery, failure_help, link_input,
    native_ranges, product_check, site_media, web_media, worker,
)
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.network_retry import eligible
from link_downloader.video_queue import VideoQueue
from tests.test_mobile_shares import WX, LANDING, VIDEO, response, redirect
from tests.test_next_ui_contracts import _ManualJob

BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
SHORT = "https://b23.tv/AbC"
P2 = BV + "/?p=2"


def page(version, path="a"):
    body = f'<video src="https://finder.video.qq.com/videos/{path}.mp4?expires={version}"></video>'
    return [redirect(LANDING), response(), response(body=body.encode())]


class Sites(unittest.TestCase):
    def test_mixed_glued_copy(self):
        urls = ["https://v.douyin.com/Xy123/", SHORT, "https://v.kuaishou.com/Abc",
                "https://xhslink.com/a/Z9", WX]
        text = f"分享 {urls[0]}复制此链接 {SHORT},{urls[2]};{urls[3]}打开小红书 {WX}."
        self.assertEqual([e.url for e in link_input.parse_links(text)], urls)

    def test_query_and_other_hosts_preserved(self):
        for url in (SHORT + "?ref=a,b!", "https://b23.tv.invalid/ABC复制此链接",
                    "https://example.org/abc,https://example.org/def"):
            self.assertEqual(link_input.parse_links(url)[0].url, url)

    def test_explicit_part_survives_redirect(self):
        with patch.object(web_media, "_request", side_effect=[redirect(SHORT+"2"), redirect(BV)]):
            self.assertEqual(domestic_share.expand(SHORT+"?p=2"), P2)

    def test_conflicting_parts_do_not_download_p1(self):
        for target in (BV+"?p=1", SHORT+"2?p=3", BV+"?p=2&p=1"):
            r = redirect(target)
            with patch.object(web_media, "_request", return_value=r) as call, self.assertRaises(web_media.WebMediaError):
                domestic_share.expand(SHORT+"?p=2")
            call.assert_called_once()
            r.close.assert_called_once()

    def test_bili_restriction_never_probes_another_page(self):
        for code in (-352, -412, -509, -101, -404):
            with patch.object(bilibili, "fetch_view", return_value={"code": code}), \
                    patch.object(worker, "SingleVideoDL") as engine, self.assertRaises(bilibili.PartLookupError):
                worker.video_parts(bilibili.video_ref(P2), P2)
            engine.assert_not_called()

    def test_private_diagnostics(self):
        for reason, expected in (("HTTP Error 403", "访问受限"), ("HTTP Error 429", "请求受限"),
                                 ("HTTP Error 412", "安全验证"), ("HTTP Error 503", "网络连接"),
                                 ("HTTP Error 404", "资源不存在"), ("DRM-protected", "内容保护"),
                                 ("cookies have expired", "会话失效"), ("members-only", "会员权限"),
                                 ("not available in your region", "地区限制"), ("login required", "未登录"),
                                 ("Requested format is not available", "画质不可用"),
                                 ("certificate verify failed", "安全连接")):
            for op in ("inspect", "download"):
                with self.subTest(reason=reason, op=op):
                    text = worker.download_error(Exception(reason + " private-marker"), op)
                    t = dict(status="failed", error=text)
                    self.assertNotIn("private-marker", text)
                    self.assertEqual(failure_help.classify(t)[0], expected)
                    self.assertEqual(eligible(t), expected == "网络连接")

    def test_douyin_no_fallback_on_limit_or_wrong_item(self):
        with worker.SingleVideoDL(dict(proxy="", cachedir=False), auto_init=False) as engine, \
                patch.object(worker.YoutubeDL, "extract_info") as fallback:
            with patch.object(web_media, "_request", return_value=Mock(status=429)), \
                    self.assertRaises(web_media.RequestLimited):
                engine.extract_info(VIDEO, download=False)
            with patch.object(douyin_gallery, "public_video",
                              side_effect=douyin_gallery.GalleryError(douyin_gallery.ID_MISMATCH)), \
                    self.assertRaises(douyin_gallery.GalleryError):
                engine.extract_info(VIDEO)
            fallback.assert_not_called()

    def test_channels_stop_at_throttle(self):
        data = dict(code=channels.code(WX), urls=["https://finder.video.qq.com/a.mp4",
                                                "https://finder.video.qq.com/b.mp4"])
        r = Mock(status=503, headers={"retry-after": "30"})
        with patch.object(web_media, "_request", return_value=r) as call, self.assertRaises(web_media.RequestLimited):
            channels.video_info(WX, data)
        call.assert_called_once()
        r.close.assert_called_once()

    def test_public_channels_expiry_one_renewal(self):
        with patch.object(web_media, "_request", side_effect=page(1500000000)):
            ref = web_media.inspect_page(WX)[1][0]["url"]
        for status, changed, count in ((403, False, 8), (410, True, 7), (401, False, 4), (429, False, 4)):
            calls = page(1500000000) + [Mock(status=status, headers={})]
            calls += page(2000000000, "b" if changed else "a") + [response("video/mp4", b"new")]
            with tempfile.TemporaryDirectory() as folder, patch.object(web_media, "_request", side_effect=calls) as fetch:
                if status == 403:
                    name = web_media.download_media(ref, Path(folder))
                    self.assertEqual((Path(folder)/name).read_bytes(), b"new")
                else:
                    with self.assertRaises(web_media.WebMediaError):
                        web_media.download_media(ref, Path(folder))
                self.assertEqual(fetch.call_count, count)

    def test_second_expiry_stops(self):
        with patch.object(web_media, "_request", side_effect=page(1500000000)):
            ref = web_media.inspect_page(WX)[1][0]["url"]
        with tempfile.TemporaryDirectory() as folder, patch.object(web_media, "_request",
                side_effect=page(1500000000) + [Mock(status=410)] + page(1500000001) + [Mock(status=410)]) as fetch:
            with self.assertRaisesRegex(web_media.WebMediaError, "已过期"):
                web_media.download_media(ref, Path(folder))
            self.assertEqual(fetch.call_count, 8)

    def test_exact_quality_and_codec_errors_give_specific_actions(self):
        for kw, action in ((dict(video_codec="av1"), "恢复默认编码"), (dict(height_limit=720), "调整上限"),
                           (dict(height=1080), "会员权益")):
            msg = worker.download_error(Exception("Requested format is not available"), "download", dict(url=P2, **kw))
            self.assertIn(action, msg)
            self.assertFalse(eligible(dict(status="failed", error=msg)))

    def test_ambiguous_expiry_never_renews(self):
        url = "https://example.invalid/a?deadline=1500000000000"
        self.assertTrue(native_ranges.expired(url, 403))
        for suffix in ("&expires=1500000000", "&deadline=", "000", "x"):
            self.assertFalse(native_ranges.expired(url+suffix, 403))

    def test_renewal_preserves_track_and_episode(self):
        old = dict(id="a", extractor_key="Bilibili", playlist_index=2, format_id="f", height=720,
                   fps=60, dynamic_range="SDR", url="https://example.invalid/a", protocol="https")
        fresh = dict(old, url="https://example.invalid/b")
        self.assertEqual(native_ranges.replacement(old, fresh), fresh)
        for change in (dict(playlist_index=1), dict(fps=30), dict(dynamic_range="HDR"),
                       dict(formats=[dict(fresh, id="wrong")]), dict(audio_channels=6)):
            self.assertIsNone(native_ranges.replacement(old, dict(fresh, **change)))


class Batch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.jobs = []
        self.c = RealStageController(data_dir=self.root, start_engine=False, enable_preview_jobs=True,
            job_factory=lambda p: self.jobs.append(_ManualJob(p)) or self.jobs[-1])
        self.addCleanup(self.c.shutdown)
        self.c.navigate("queue")
        self.q = self.c._video_queue
        self.m = self.c.downloadQueueModel
        self.args = dict(url=P2, directory=td.name, name="same", height=720)

    def fail(self, tid, reason, **kw):
        task = dict(id=tid, name="same", url=P2, provider="video", status="failed", error=reason,
                    height=None, saveDir=str(self.root), percent=0)
        self.assertTrue(self.q.commit_task(dict(task, **kw)))

    def test_filtered_retry_and_account(self):
        self.fail("one", "连接超时")
        self.fail("two", "登录会话已失效，请重新登录。")
        self.fail("three", "HTTP 429")
        self.fail("four", "作品已移除")
        self.fail("five", "其他错误")
        self.m.statusFilter = "failed"
        self.assertEqual(self.m.manualCount, 3)
        self.m.picking = True
        self.m.toggleVisible()
        self.m.failureFilter = "网络连接"
        self.assertEqual(self.m.pickedCount, 1)
        self.c.retryFailedTasks()
        self.assertEqual(self.m.visibleCount, 0)
        self.assertEqual(self.m.failureFilter, "网络连接")
        self.m.picking = False
        self.c.retryFailedTasks()
        self.assertEqual([t["status"] for t in self.q.tasks.values()], ["queued"]+["failed"]*4)
        self.m.failureFilter = "会话失效"
        with patch.object(self.c.accounts, "open"), patch.object(self.c.accounts, "choose") as choose:
            self.c.recoverTask("video:two")
            choose.assert_called_once_with("bilibili")
        self.m.statusFilter = "all"
        self.assertEqual(self.m.failureFilter, "")

    def test_per_item_consent_and_public_channels_separate(self):
        self.fail("web", site_media.EXPIRED, site_video=True, url=VIDEO)
        self.fail("auth", channels.LOGIN, url=WX)
        self.fail("open", "连接超时", url=WX+"#link-social=video."+"0"*64, operation="download_web_media")
        self.assertEqual(self.m.batchCounts["retry"], 1)
        self.assertTrue(self.m.get_task("video:open")["canAutoRetry"])
        self.assertEqual(self.q.retry_failed(self.q.tasks), {"open"})
        with patch.object(self.c, "_open_channel_window") as window:
            self.c.recoverTask("video:auth")
            window.assert_called_once_with(WX, task_id="auth")

    def test_invalid_enqueue_cannot_freeze_previous_jobs(self):
        first = self.q.enqueue(**self.args)
        self.assertIsNone(self.q.enqueue(**self.args, video_codec="bad"))
        with patch.object(self.q.worker, "start_video") as start:
            self.q.start_next()
            start.assert_called_once()
            self.q.finished(dict(kind="error", text="超时"), first["id"])

    def test_one_start_failure_releases_pool(self):
        first = self.q.enqueue(**self.args)
        second = self.q.enqueue(**dict(self.args, url=BV))
        with patch.object(self.q.worker, "start_video", side_effect=[ValueError(), None]):
            self.q.start_next()
            self.q.start_next()
            self.assertEqual(self.q.tasks[first["id"]]["status"], "failed")
            self.assertIn(second["id"], self.q.active)
            self.q.finished(dict(kind="cancelled"), second["id"])

    def test_verified_skip_only_same_recipe(self):
        path = self.root/"same.mp4"
        path.write_bytes(b"one")
        old = self.q.enqueue(**self.args)
        self.q.commit_task(dict(old, status="completed", filePath=str(path), verified=True,
                                fileStamp=product_check.fingerprint(path)))
        self.assertIsNotNone(product_check.previous(old, self.q.tasks.values()))
        for change in (dict(height=1080), dict(url=BV), dict(clip_range=[0,1]), dict(policy="compact"),
                       dict(video_codec="av1"), dict(output_stem="other"), dict(site_video=True),
                       dict(operation="download_clip"), dict(height_limit=720), dict(output={"x":1})):
            self.assertIsNone(product_check.previous(dict(old, **change), self.q.tasks.values()))
        path.write_bytes(b"different")
        self.q.enqueue(**self.args, skip_existing=True)
        with patch.object(self.q.worker, "start_video") as start:
            self.q.start_next()
            self.assertFalse(start.call_args.kwargs.get("skip_existing"))
            self.q.finished(dict(kind="cancelled"))

    def test_numbered_collision_still_requires_matching_history(self):
        path = self.root/"same (2).mp4"
        path.write_bytes(b"fixture")
        task = dict(saveDir=str(self.root), url=P2, height=720, output_stem="same")
        old = dict(task, status="completed", verified=True, filePath=str(path),
                   fileStamp=product_check.fingerprint(path))
        self.assertIs(product_check.previous(task, [old]), old)
        self.assertIsNone(product_check.previous(task, [dict(old, skipped=True)]))
        self.assertIsNone(product_check.previous(task, [dict(old, height=1080)]))

    def test_restart_and_resume_keep_recipe(self):
        self.fail("failed", "连接超时", height_limit=1080, video_codec="av1", policy="quality")
        for state in ("running", "queued", "cancelling", "completed"):
            self.fail(state, "", status=state)
        self.q.shutdown()
        restored = VideoQueue(self.root)
        self.addCleanup(restored.shutdown)
        self.assertEqual([t["status"] for t in restored.tasks.values()],
                         ["failed", "paused", "paused", "paused", "completed"])
        self.assertEqual(json.loads(restored.path.read_text(encoding="utf8"))["tasks"], list(restored.tasks.values()))
        self.assertEqual(restored.retry_failed(restored.tasks), {"failed"})
        with patch.object(restored.worker, "start_video") as start:
            restored.start_next()
            self.assertEqual(start.call_args.args, (P2,))
            for k, v in dict(task_id="failed", height_limit=1080, video_codec="av1", policy="quality").items():
                self.assertEqual(start.call_args.kwargs[k], v)
            restored.finished(dict(kind="cancelled"))

    def test_series_bad_output_stays_selected_for_recovery(self):
        self.c.submitMixedText("https://www.douyin.com/mix/1234567890")
        self.jobs[-1].completed.emit(dict(kind="result", title="series",
                                         entries=[{"id":"12345678"}, {"id":"12345679"}]))
        self.c._params["saveDirectory"] = str(self.root)
        with patch.object(self.c, "_output_args", side_effect=[ValueError("名称无效"), {}]):
            self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        rows = self.c.parsedEntriesModel.activeEntry["subItems"]
        self.assertEqual([s["checked"] for s in rows], [True, False])
        self.assertEqual(len(self.q.tasks), 1)
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.assertEqual({t["url"] for t in self.q.tasks.values()},
                         {"https://www.douyin.com/video/12345678", "https://www.douyin.com/video/12345679"})

    def test_storage_failure_still_blocks_until_write_recovers(self):
        self.q.enqueue(**self.args)
        with patch.object(self.q, "save", side_effect=OSError("模拟磁盘故障")):
            self.assertIsNone(self.q.enqueue(**dict(self.args, url=BV)))
        with patch.object(self.q.worker, "start_video") as start:
            self.q.start_next()
            start.assert_not_called()
            self.assertEqual(len(self.q.tasks), 1)

    def test_verified_skip_precedes_network_or_auth(self):
        args = dict(self.args, url=WX, height=None)
        path = self.root/"old.mp4"
        path.write_bytes(b"fixture")
        old = self.q.enqueue(**args)
        self.q.commit_task(dict(old, status="completed", filePath=str(path), verified=True,
                                fileStamp=product_check.fingerprint(path), media={"height":720}))
        duplicate = self.q.enqueue(**args, skip_existing=True)
        self.q.start_next()
        self.assertTrue(self.q.tasks[duplicate["id"]]["skipped"])
        self.assertEqual(self.q.tasks[duplicate["id"]]["filePath"], str(path))

    def test_preview_fallback_is_visible(self):
        self.c.submitMixedText(BV)
        self.jobs[-1].completed.emit(dict(kind="result", parts=[dict(page=1, url=BV, title="P1")]))
        self.c._params["qualityHeight"] = 2160
        self.jobs[-1].metadata_ready.emit(dict(title="sample", bili_public=True, heights=[720,480]))
        self.assertEqual(self.c.params["qualityHeight"], -1)
        note = self.c.parsedEntriesModel.activeEntry["statusText"]
        self.assertIn("自动最佳", note)
        self.assertIn("公开画质", note)
