import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from link_downloader import douyin_gallery, kuaishou_gallery as ks, site_media as sites, web_media, worker
from link_downloader.next_ui.controller import RealStageController
from tests.test_kuaishou_gallery import main_mv_photo, WORK_ID, init_html
from tests.test_mobile_shares import share, PLAY, VIDEO
from tests.test_next_ui_contracts import _ManualJob

NOTE = "https://www.xiaohongshu.com/explore/" + "a" * 24
CONTEXT = NOTE + "?xsec_token=private"
SHORT = "https://xhslink.com/a/Example"
FILE = "https://v.xhscdn.com/movie.mp4?token=transient"
SOURCE = dict(page=NOTE, url=FILE, title="作品", seconds=9.5)
KS = "https://www.kuaishou.com/short-video/" + WORK_ID
DY = dict(SOURCE, page=VIDEO, url="https://v.douyinvod.com/movie.mp4?token=transient")


def reply(url, content=b"\0\0\0\x18ftypisom"):
    response = Mock(status=200, content_length=999)
    response.body_chunks.return_value = iter([content[:3], content[3:]])
    return Mock(url=url), response


class SiteMedia(unittest.TestCase):
    def test_bound_source(self):
        self.assertEqual(sites.clean(CONTEXT, dict(SOURCE, page=CONTEXT, headers="ignored")), SOURCE)
        self.assertEqual(sites.clean(SHORT, SOURCE), SOURCE)
        for other in (NOTE[:-1]+"b", VIDEO, KS, "https://xiaohongshu.com.bad/explore/"+ "a"*24):
            self.assertIsNone(sites.clean(other, SOURCE))
        for url in ("blob:a", "https://foo.xhscdn.com.bad/v", "https://127.0.0.1/x",
                    "https://user@v.xhscdn.com/a", "https://v.xhscdn.com:444/a", DY["url"]):
            self.assertIsNone(sites.clean(NOTE, dict(SOURCE, url=url)))
        self.assertIsNone(sites.clean(NOTE, dict(SOURCE, seconds=float("nan"))))

    def test_worker_checks_header_before_processing(self):
        for result in [reply(FILE,b"<html>bad"),reply("https://example.org/v")]:
            with patch.object(web_media,"open_public",return_value=result), self.assertRaises(web_media.WebMediaError):
                sites.video_info(NOTE, SOURCE)
            result[1].close.assert_called_once()
        with patch.object(web_media,"open_public",return_value=reply(FILE)):
            engine = Mock()
            worker._video_source(engine, dict(channel_source=SOURCE), NOTE, True)
            engine.extract_info.assert_not_called()
            info = engine.process_ie_result.call_args.args[0]
            self.assertEqual(info["webpage_url"], NOTE)
            self.assertEqual(info["formats"][0]["url"], FILE)

    def test_ks_declared_video_only(self):
        ref = ks.gallery_ref(KS)
        url = "https://p2.a.yximgs.com/main.mp4"
        for photo in [main_mv_photo(url=url, atlas={}), main_mv_photo(url="https://bad.example/v"),
                      dict(main_mv_photo(url=url),has_drm=True)]:
            with patch.object(ks,"_share_page",return_value=init_html([photo]).decode()), patch.object(web_media,"open_public") as open_:
                self.assertIsNone(sites.kuaishou_video(ref))
                open_.assert_not_called()
        with patch.object(ks,"_share_page",return_value=init_html([main_mv_photo(url=url)]).decode()), patch.object(web_media,"open_public",return_value=reply(url)):
            self.assertEqual(sites.kuaishou_video(ref)["formats"][0]["url"], url)

    def test_douyin_backup(self):
        html = share().replace(PLAY, PLAY + '","' + PLAY + "2")
        with patch.object(douyin_gallery,"_share_page",return_value=html), patch.object(
                web_media, "resolve_public_redirect", side_effect=[web_media.WebMediaError("gone"), DY["url"]]):
            self.assertEqual(douyin_gallery.public_video(VIDEO)["formats"][0]["url"], DY["url"])

    def test_xhs_public_video_only_exposes_scoped_data(self):
        note = dict(type="video", title="作品", video=dict(media=dict(stream={
            "h264":[dict(masterUrl=FILE,duration=9500)]})))
        body = "window.__INITIAL_STATE__=" + json.dumps({"note":{"noteDetailMap":{"a"*24:{"note":note}}}})
        with patch.object(worker.xiaohongshu_gallery, "_note_page", return_value=body) as read, patch.object(worker, "send") as send:
            worker.run(dict(operation="inspect_xiaohongshu_gallery",preview=True,url=CONTEXT))
            self.assertEqual(read.call_args.args[1], CONTEXT)
            self.assertEqual(send.call_args.kwargs["site_source"], SOURCE)
            self.assertNotIn("private", repr(send.call_args))


class Job(_ManualJob):
    def start(self, *args, channel_source=None, **kwargs):
        super().start(*args, **kwargs)
        self.source = channel_source


class SiteFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.jobs = []
        self.c = RealStageController(data_dir=Path(tmp.name), start_engine=False,enable_preview_jobs=True,
                                     job_factory=lambda p: self.jobs.append(Job(p)) or self.jobs[-1])
        self.addCleanup(self.c.shutdown)
        self.c._params["saveDirectory"] = tmp.name
        self.q = self.c._video_queue

    def test_queue_expiry_and_retry(self):
        c,q = self.c,self.q
        c.submitMixedText(VIDEO)
        key = c.selectedEntryKey
        self.jobs[-1].completed.emit(dict(kind="error",text="无法读取"))
        c.accounts.sites.consume(VIDEO, json.dumps(DY), key)
        self.assertEqual(self.jobs[-1].source,DY)
        self.jobs[-1].metadata_ready.emit(dict(title="作品"))
        self.assertNotIn("transient",repr(c.parsedEntriesModel.activeEntry))
        self.assertTrue(c.enqueueEntry(key))
        task, = q.tasks.values()
        self.assertTrue(task["site_video"])
        self.assertNotIn("transient",q.path.read_text(encoding="utf8"))
        tid = task["id"]
        with patch.object(q.worker,"start_video") as start:
            q.start_next()
            self.assertEqual(start.call_args.kwargs["channel_source"], DY)
            q.worker.completed.emit(dict(kind="error",text="gone"))
        self.assertNotIn(tid,q.site_sources)
        with patch.object(c.accounts.sites,"launch") as window:
            c.retryTask("video:"+tid)
            window.assert_called_once_with("douyin","pick",task=tid)
        c.accounts.sites.consume(VIDEO,json.dumps(DY),task=tid)
        self.assertEqual(q.tasks[tid]["status"],"queued")
        self.assertEqual(list(q.tasks),[tid])

    def test_gallery_context_bound_to_note(self):
        self.c.submitMixedText(SHORT)
        self.jobs[-1].completed.emit(dict(kind="result", canonical_url=NOTE, context_url=CONTEXT,
            entries=[dict(index=1,selection="image.1."+"a"*16,media_kind="image")]))
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.assertEqual(self.q.contexts["a"*24],CONTEXT)
        self.assertNotIn("private", self.q.path.read_text(encoding="utf8"))

    def test_video_context_not_saved(self):
        self.c.submitMixedText(CONTEXT)
        self.jobs[-1].completed.emit(dict(kind="result",media_type="video",inspect_url=NOTE,site_source=SOURCE))
        self.assertEqual(self.jobs[-1].source,SOURCE)
        self.assertEqual(self.jobs[-1].request["url"],NOTE)
        self.jobs[-1].metadata_ready.emit(dict(title="作品"))
        self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.assertEqual(next(iter(self.q.tasks.values()))["url"], NOTE)
        for token in ("private","transient"):
            self.assertNotIn(token,self.q.path.read_text(encoding="utf8"))

    def test_late_reply_and_clear(self):
        c = self.c
        c.submitMixedText(VIDEO)
        key = c.selectedEntryKey
        c.clearEntries()
        c.accounts.sites.consume(VIDEO,json.dumps(DY),key)
        self.assertFalse(c.accounts.sites.entries)
        self.assertFalse(self.q.tasks)
        c.accounts.open()
        c.accounts.choose("kuaishou")
        with patch.object(c.accounts.sites,"launch") as launch:
            c.accounts.webLogin()
            launch.assert_called_once_with("kuaishou","login")
            c.accounts.confirmRemoval()
            c.accounts.removeLocal()
            launch.assert_called_with("kuaishou","clear")
