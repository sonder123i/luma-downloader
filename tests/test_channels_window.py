import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from link_downloader import channels, web_media
from link_downloader.next_ui.controller import RealStageController
from link_downloader.video_queue import VideoQueue

CODE = "Example001"
URL = channels.locator(CODE)
FILE = "https://finder.video.qq.com/video/file?token=transient"
SOURCE = dict(code=CODE, urls=[FILE], author="作者", title="旅行", cover="")


class ChannelsSource(unittest.TestCase):
    def test_authorization_is_bound_to_one_share_and_official_domains(self):
        self.assertEqual(channels.code(URL + "?tracking=abc"), CODE)
        self.assertEqual(channels.code("https://channels.weixin.qq.com/finder-preview/pages/sph?id=" + CODE), CODE)
        self.assertIsNone(channels.code("https://weixin.qq.com.example.org/sph/" + CODE))
        self.assertIsNone(channels.clean(URL + "1", SOURCE))
        for u in ("http://finder.video.qq.com/v", "https://finder.video.qq.com.bad.com/v",
                  "https://user@finder.video.qq.com/v", "https://finder.video.qq.com:432/v",
                  "https://127.0.0.1/v", FILE + "#foo"):
            self.assertIsNone(channels.clean(URL, dict(SOURCE, urls=[u])))
        self.assertEqual(channels.clean(URL, dict(SOURCE, cookie="not allowed")), SOURCE)
        with patch.object(web_media, "open_public") as opened:
            with self.assertRaises(web_media.WebMediaError):
                channels.video_info(URL, {})
            opened.assert_not_called()

    def test_mp4_check_and_fallback(self):
        def reply(url, content):
            res = Mock(status=200, content_length=2000)
            res.body_chunks.return_value = iter([content[:3], content[3:]])
            return Mock(url=url), res
        a, b = reply(FILE, b"invalid html"), reply(FILE + "2", b"\0\0\0\x20ftypisom")
        with patch.object(web_media, "open_public", side_effect=[a, b]):
            info = channels.video_info(URL, dict(SOURCE, urls=[FILE, FILE + "2"]))
        self.assertEqual(info["webpage_url"], URL)
        self.assertEqual(info["formats"][0]["url"], FILE + "2")
        a[1].close.assert_called_once()
        b[1].close.assert_called_once()


class ChannelsFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        c = self.c = RealStageController(data_dir=self.root, start_engine=False, enable_preview_jobs=False)
        self.addCleanup(c.shutdown)
        c.submitMixedText(URL)
        self.key = c.selectedEntryKey
        c._on_preview_list(self.key, "web", {"entries":[]})
        self.q = c._video_queue
        c._params["saveDirectory"] = str(self.root)

    def test_cancel_or_stale_reply_does_not_create_download(self):
        c = self.c
        self.assertTrue(c.parsedEntriesModel.activeEntry["canAuthorize"])
        self.assertFalse(c.enqueueEntry(self.key))
        c._channel_result(CODE, self.key, "", 1, b"")
        self.assertTrue(c.parsedEntriesModel.activeEntry["canAuthorize"])
        c.submitMixedText("https://example.org/test")
        c._channel_result(CODE, self.key, "", 0, json.dumps(SOURCE).encode())
        self.assertFalse(self.q.channel_sources)

    def test_preview_queue_and_reauthorization_without_persisting_url(self):
        c, q = self.c, self.q
        with patch.object(c._preview_bridge, "start_inspect") as job:
            c._channel_result(CODE, self.key, "", 0, json.dumps(SOURCE).encode())
            self.assertEqual(job.call_args.kwargs["channel_source"], SOURCE)
        c._on_preview_metadata(self.key, {"title":"旅行"})
        self.assertNotIn("transient", repr(c.parsedEntriesModel.activeEntry))
        self.assertTrue(c.enqueueEntry(self.key))
        task, = q.tasks.values()
        tid = task["id"]
        self.assertEqual(task["url"], URL)
        self.assertNotIn("transient", q.path.read_text(encoding="utf-8"))
        self.assertNotIn("transient", repr(q.tasks))
        with patch.object(q.worker, "start_video") as start:
            q.start_next()
            self.assertEqual(start.call_args.kwargs["channel_source"], SOURCE)
            q.worker.completed.emit(dict(kind="error", text="过期"))
            q.channel_sources.clear()
            with patch.object(c, "_open_channel_window") as window:
                c.retryTask("video:" + tid)
                window.assert_called_once_with(URL, task_id=tid)
            c._channel_result(CODE, "", tid, 0, json.dumps(SOURCE).encode())
            self.assertEqual(q.tasks[tid]["status"], "queued")
            self.assertEqual(list(q.tasks), [tid])
            self.assertNotIn("transient", q.path.read_text(encoding="utf-8"))

    def test_missing_grant_fails_closed(self):
        q = self.q
        task = q.enqueue(url=URL, name="测试", directory=str(self.root), height=None)
        with patch.object(q.worker, "start_video") as start:
            q.start_next()
            start.assert_not_called()
            self.assertEqual(q.tasks[task["id"]]["error"], channels.LOGIN)
