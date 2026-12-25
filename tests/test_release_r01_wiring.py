"""R01 release wiring regression tests (offline, synthetic only).

Covers the three integration gaps closed in this round:
1. Bookshelf -> ComicBridge exact-key chapter push (no title matching / no source swap).
2. Real VideoQueue/host completion events -> AutomationEngine bus (default off,
   persistent dedup, causal loop guard, budget, pause, stale callback rejection).
3. Preset 5-level resolution + full-field passthrough to video/general/comic
   enqueue entries, subscription epoch guard, and manual/rule/subscription claim dedup.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from link_downloader.comics.model import ComicBook, ComicChapter, ComicPage, PageIssue
from link_downloader.next_ui.comic_bridge import ComicBridge
from link_downloader.next_ui.smart_bridge import SmartBridge
from link_downloader.smartlib import organizer
from link_downloader.smartlib.identity import resource_identity
from link_downloader.smartlib.runtime import SmartRuntime
from link_downloader.smartlib.store import SmartLibraryStore
from link_downloader.video_queue import VideoQueue
from tests.comic_helpers import make_jpeg_bytes
from tests.test_queue_regression import FakeDownloadJob

ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / ".tmp" / "release-r01"


def _pump(seconds: float = 0.08) -> None:
    end = time.time() + seconds
    while time.time() < end:
        _app.processEvents()
        time.sleep(0.01)


def _wait(predicate, timeout: float = 8.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        _app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


class FakeMangaDex:
    """Offline deterministic comic source with strict group/chapter identity checks."""

    source_id = "mangadex"
    version = "test-1.0.0"

    def __init__(self, book: ComicBook):
        self.book = book
        self.requests: list[tuple[str, str]] = []

    def get_catalog(self, work_id: str, *, cancel=None):
        if str(work_id) != str(self.book.work_id):
            from link_downloader.comics.errors import ComicError
            raise ComicError("not_found", "作品不存在")
        return self.book

    def get_pages(self, work_id, group_id, chapter_id, *, cancel=None):
        self.requests.append((group_id, chapter_id))
        ch = self.book.find_chapter(group_id, chapter_id)
        if ch is None:
            from link_downloader.comics.errors import ComicError
            raise ComicError("chapter_missing", "章节不在目录中")
        n = ch.declared_total or 2
        return [{
            "sourceId": self.source_id, "workId": str(work_id), "groupId": group_id,
            "chapterId": chapter_id, "ordinal": i, "pageId": f"{group_id}-{chapter_id}-p{i}",
            "url": f"https://fake.invalid/{group_id}/{chapter_id}/{i}.jpg",
            "totalDeclared": n, "manifestCount": n,
        } for i in range(1, n + 1)]

    def fetch_page(self, descriptor, *, cancel=None):
        seed = (hash((descriptor["groupId"], descriptor["chapterId"], descriptor["ordinal"])) % 200) + 20
        return make_jpeg_bytes(60, 80, (seed, 60, 120)), ".jpg"


def _make_online_book(work_id: str = "work-1") -> ComicBook:
    def ch(gid, cid, title, order, pages=2):
        return ComicChapter(chapter_id=cid, group_id=gid, title=title, order=order, pages=[], declared_total=pages)
    return ComicBook(
        work_id=work_id, title="隔离测试漫画", source_id="mangadex", author="作者甲",
        language="zh", direction="ltr",
        groups=[{"groupId": "lang:zh", "title": "语言 zh"}, {"groupId": "lang:en", "title": "语言 en"}],
        chapters=[
            ch("lang:zh", "c1", "第1话", 1),
            ch("lang:zh", "c2", "第2话", 2),
            ch("lang:zh", "extra1", "番外（同名）", 3),
            ch("lang:en", "c1", "第1话", 1),
            ch("lang:en", "extra1", "番外（同名）", 2),
        ],
    )


class _OfflineBridgeCase(unittest.TestCase):
    def setUp(self):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="cb-")
        self.root = Path(self.tmp_ctx.name)
        self.bridge = ComicBridge(self.root / "data")
        self.book = _make_online_book()
        self.source = FakeMangaDex(self.book)
        self.bridge._registry.register(self.source, enabled=True)
        self.bridge._mangadex = self.source
        self.out = self.root / "out"
        self.out.mkdir()
        self.bridge.setOutputDir(str(self.out))
        self.bridge.setFormat("cbz")
        self.bridge.setDirection("ltr")
        self.bridge._apply_book(self.book, is_local=False, notice="已加载离线合成目录")

    def tearDown(self):
        # ensure worker threads finished before temp cleanup
        for t in list(getattr(self.bridge, "_tasks", {}).values()):
            for key in ("job", "runner"):
                obj = t.get(key)
                if obj is not None:
                    try:
                        obj.cancel()
                    except Exception:
                        pass
        _pump(0.05)
        time.sleep(0.05)
        try:
            self.tmp_ctx.cleanup()
        except Exception:
            shutil.rmtree(self.tmp_ctx.name, ignore_errors=True)

    def wait_tasks_done(self, timeout=10.0):
        self.assertTrue(_wait(lambda: all(
            t["row"]["status"] in ("completed", "partial_failed", "failed", "cancelled")
            for t in self.bridge._tasks.values()), timeout), "comic task did not finish")


class ComicBookshelfPushTests(_OfflineBridgeCase):
    def test_exact_key_push_ignores_same_title_and_same_chapter_id_in_other_language(self):
        msg = self.bridge.selectChaptersByKeys("mangadex", "work-1", ["lang:zh/extra1"])
        self.assertIn("已按书架补下计划提交 1 话", msg)
        self.assertEqual(len(self.bridge._tasks), 1)
        task = next(iter(self.bridge._tasks.values()))
        self.assertEqual(task["selected"], [("lang:zh", "extra1")])
        preview_name = self.bridge.outputPreview["sampleName"]
        self.wait_tasks_done()
        self.assertEqual(task["row"]["status"], "completed")
        products = list(self.out.glob("*.cbz"))
        self.assertEqual(len(products), 1)
        self.assertEqual(products[0].name, preview_name)  # preview and submitted plan match
        # Only the exact requested group/chapter was fetched; same-title/same-id in lang:en untouched.
        self.assertEqual(self.source.requests, [("lang:zh", "extra1")])
        with zipfile.ZipFile(products[0]) as zf:
            names = sorted(n for n in zf.namelist() if not n.endswith("/"))
        self.assertEqual(len(names), 2)

    def test_missing_chapter_refuses_and_preserves_existing_selection(self):
        self.bridge.setChapterChecked("lang:zh", "c2", True)
        before = list(self.bridge._sel._selected)
        msg = self.bridge.selectChaptersByKeys("mangadex", "work-1", ["lang:zh/c1", "lang:zh/gone"])
        self.assertIn("消失", msg)
        self.assertIn("未换源", msg)
        self.assertEqual(self.bridge._tasks, {})
        self.assertEqual(self.bridge._sel._selected, before)
        self.assertEqual(self.source.requests, [])

    def test_source_disabled_work_mismatch_and_cross_source_refused(self):
        self.bridge.setChapterChecked("lang:zh", "c2", True)
        before = list(self.bridge._sel._selected)
        self.bridge.setOnlineEnabled(False)
        msg = self.bridge.selectChaptersByKeys("mangadex", "work-1", ["lang:zh/c1"])
        self.assertIn("已关闭", msg)
        self.assertEqual(self.bridge._tasks, {})
        self.bridge.setOnlineEnabled(True)
        msg2 = self.bridge.selectChaptersByKeys("mangadex", "other-work", ["lang:zh/c1"])
        self.assertIn("未加载", msg2)
        self.assertEqual(self.bridge._tasks, {})
        msg3 = self.bridge.selectChaptersByKeys("unknown-source", "work-1", ["lang:zh/c1"])
        self.assertIn("尚未加载", msg3)
        self.assertEqual(self.bridge._tasks, {})
        msg4 = self.bridge.selectChaptersByKeys("local", "work-1", ["lang:zh/c1"])
        self.assertIn("本地作品", msg4)
        self.assertEqual(self.bridge._tasks, {})
        self.assertEqual(self.bridge._sel._selected, before)

    def test_not_ready_plan_and_disabled_feature_enqueue_nothing(self):
        bad_book = _make_online_book("work-bad")
        bad_book.chapters[0].issues = [PageIssue(name="x", reason="html")]
        bad_book.chapters = [bad_book.chapters[0]]
        bad_book.groups = [bad_book.groups[0]]
        self.bridge._apply_book(bad_book, is_local=False, notice="bad")
        msg = self.bridge.selectChaptersByKeys("mangadex", "work-bad", ["lang:zh/c1"])
        self.assertIn("预览未就绪", msg)
        self.assertEqual(self.bridge._tasks, {})
        self.bridge.setComicEnabled(False)
        msg2 = self.bridge.selectChaptersByKeys("mangadex", "work-bad", ["lang:zh/c1"])
        self.assertIn("已关闭", msg2)
        self.assertEqual(self.bridge._tasks, {})

    def test_smart_item_enqueue_uses_preset_format_and_keeps_browse_state(self):
        current_book = self.bridge._book
        current_sel = list(self.bridge._sel._selected)
        res = self.bridge.enqueueSmartItem(
            {"chapterId": "c2", "groupId": "lang:zh", "workId": "work-1", "title": "追更漫画", "pageCount": 2},
            {"directory": str(self.out),
             "preset": {"outputFormat": "epub", "direction": "rtl", "unitMode": "selection",
                        "conflict": "rename", "skipDownloaded": True, "saveDir": str(self.out)}})
        self.assertIsNotNone(res)
        self.assertEqual(self.bridge._book, current_book)
        self.assertEqual(list(self.bridge._sel._selected), current_sel)
        self.wait_tasks_done()
        task = self.bridge._tasks[res["id"]]
        self.assertEqual(task["selected"], [("lang:zh", "c2")])
        self.assertEqual(task["format"], "epub")
        self.assertEqual(task["row"]["status"], "completed")
        self.assertEqual(len(list(self.out.glob("*.epub"))), 1)
        # Unsupported format is refused explicitly, never silently downgraded.
        bad = self.bridge.enqueueSmartItem(
            {"chapterId": "c1", "groupId": "lang:zh", "workId": "work-1", "title": "x"},
            {"directory": str(self.out), "preset": {"outputFormat": "mp4"}})
        self.assertIsNone(bad)
        self.assertIn("不支持输出格式", self.bridge._last_enqueue_error)

    def test_smart_bridge_book_download_action_uses_checked_keys(self):
        sb_tmp = self.root / "sbdata"
        bridge = ComicBridge(self.root / "data2")
        src = FakeMangaDex(self.book)
        bridge._registry.register(src, enabled=True)
        bridge._mangadex = src
        out2 = self.root / "out2"
        out2.mkdir()
        bridge.setOutputDir(str(out2))
        bridge._apply_book(self.book, is_local=False, notice="ok")
        sb = SmartBridge(sb_tmp, comic_bridge=bridge)
        try:
            wid = sb.rt.bookshelf.track_book(self.book, following=True)
            sb.chapterToggle("lang:zh/extra1", True)
            msg = sb.bookDownloadAction(wid, "selected")
            self.assertIn("已按书架补下计划提交 1 话", msg)
            self.assertEqual(len(bridge._tasks), 1)
            self.assertEqual(next(iter(bridge._tasks.values()))["selected"], [("lang:zh", "extra1")])
        finally:
            sb.close()


class FakeHostVideoQueue:
    def __init__(self):
        self.tasks = {}
        self.calls = []
        self.priority = []
        self.paused = []
        self.retried = []
        self.error = ""

    def enqueue(self, **kw):
        self.calls.append(kw)
        tid = f"hv-{len(self.calls)}"
        task = {"id": tid, "status": "queued", "url": kw.get("url"), "name": kw.get("name"),
                "saveDir": kw.get("directory"), "operation": kw.get("operation", "download")}
        self.tasks[tid] = task
        return dict(task)

    def set_priority(self, tid, level):
        self.priority.append((tid, level))
        return True

    def pause(self, tid):
        self.paused.append(tid)

    def retry(self, tid):
        self.retried.append(tid)
        task = self.tasks.get(tid)
        if task and task.get("status") == "failed":
            task = dict(task, status="queued", error="", percent=0)
            self.tasks[tid] = task


class FakeHostFilesManager:
    def __init__(self):
        self.created = []
        self._tasks = []

    def create_tasks(self, items, *, auto_start=True):
        self.created.extend(items)
        tid = f"hf-{len(self.created)}"
        self._tasks.append({"taskId": tid, "status": "queued"})
        return [tid]

    def list_tasks(self):
        return list(self._tasks)

    def get_task(self, tid):
        return next((t for t in self._tasks if t["taskId"] == tid), None)


class FakeHostComicBridge:
    def __init__(self):
        self._history = None
        self.calls = []
        self._smart_event_sink = None

    def set_smart_event_sink(self, sink):
        self._smart_event_sink = sink if callable(sink) else None

    def enqueueSmartItem(self, item, opts):
        self.calls.append((dict(item), dict(opts)))
        return {"id": f"hc-{len(self.calls)}", "taskId": f"hc-{len(self.calls)}"}


class RuntimeEnqueueTests(unittest.TestCase):
    def setUp(self):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="rt-")
        self.root = Path(self.tmp_ctx.name)
        self.now = [1700000000.0]
        self.rt = SmartRuntime(self.root / "smart", clock=lambda: self.now[0])
        self.rt.network_type_fn = lambda: "wifi"
        self.vq = FakeHostVideoQueue()
        self.fm = FakeHostFilesManager()
        self.cb = FakeHostComicBridge()
        self.rt.bind_existing_sources(video_queue=self.vq, files_manager=self.fm, comic_bridge=self.cb)
        self.out = self.root / "out"
        self.out.mkdir()

    def tearDown(self):
        self.rt.close()
        self.tmp_ctx.cleanup()

    def test_video_preset_full_fields_passthrough(self):
        task = self.rt.enqueue_manual(
            "video", {"url": "https://www.bilibili.com/video/BV1TEST0001", "title": "新番第2集", "author": "UP主"},
            preset_id="preset.mobile_watch", directory=str(self.out))
        self.assertTrue(task["ok"], task)
        call = self.vq.calls[0]
        self.assertEqual(call["height"], None)
        self.assertEqual(call["height_limit"], 1080)
        self.assertEqual(call["video_codec"], "h264")
        self.assertEqual(call["operation"], "download")
        self.assertEqual(call["policy"], "compatible")
        self.assertTrue(call["skip_existing"])
        self.assertEqual(call["output"]["conflict"], "rename")
        self.assertTrue(call["output"]["stem"].startswith("新番第2集 - 1080"))
        self.assertTrue(Path(call["directory"]).is_dir())
        self.assertIn("视频", call["directory"])
        resolved = task["task"]["_smartParams"]["resolved"]
        self.assertEqual(resolved["maxHeight"], 1080)
        self.assertIn("视频容器按来源可用流选择", " ".join(task["task"]["_smartParams"]["notes"]))

    def test_audio_preset_operation_and_template(self):
        task = self.rt.enqueue_manual(
            "video", {"url": "https://www.bilibili.com/video/BV1TEST0002", "title": "曲目", "author": "歌手"},
            preset_id="preset.audio_extract", directory=str(self.out))
        self.assertTrue(task["ok"], task)
        call = self.vq.calls[0]
        self.assertEqual(call["operation"], "download_original_audio")
        self.assertEqual(call["output"]["stem"], "曲目")
        self.assertTrue(call["directory"].endswith(str(Path("歌手") / "曲目")))

    def test_capability_blocks_silent_quality_and_format_downgrade(self):
        pid, err = self.rt.presets.create("480p严格", {
            "contentType": "video", "qualityMode": "height_limit", "maxHeight": 480,
            "allowFallback": False, "template": "{标题}"})
        self.assertEqual(err, "")
        res = self.rt.enqueue_manual("video", {
            "url": "https://www.bilibili.com/video/BV1TEST0003", "title": "低清",
            "availableHeights": [720, 1080]}, preset_id=pid, directory=str(self.out))
        self.assertFalse(res["ok"])
        self.assertIn("不静默改变画质", res["error"])
        self.assertEqual(self.vq.calls, [])
        # With explicit allowFallback the same preset proceeds and records the fallback.
        self.rt.presets.update(pid, params={"allowFallback": True})
        res2 = self.rt.enqueue_manual("video", {
            "url": "https://www.bilibili.com/video/BV1TEST0003", "title": "低清",
            "availableHeights": [720, 1080]}, preset_id=pid, directory=str(self.out))
        self.assertTrue(res2["ok"], res2)
        self.assertTrue(res2["task"]["_smartParams"]["fallbacks"])
        # Forced container format (MKV) is refused unless fallback is pre-allowed.
        pid2, _ = self.rt.presets.create("MKV方案", {
            "contentType": "video", "outputFormat": "mkv", "allowFallback": False, "template": "{标题}"})
        res3 = self.rt.enqueue_manual("video", {"url": "https://www.bilibili.com/video/BV1TEST0004", "title": "mkv"},
                                      preset_id=pid2, directory=str(self.out))
        self.assertFalse(res3["ok"])
        self.assertIn("MKV", res3["error"])

    def test_real_video_queue_accepts_audio_preset_arguments(self):
        qdir = self.root / "real-queue"
        qdir.mkdir()
        queue = VideoQueue(qdir, worker=FakeDownloadJob())
        queue.schedule = lambda: None
        rt2 = SmartRuntime(self.root / "smart-real", clock=lambda: self.now[0])
        try:
            rt2.bind_existing_sources(video_queue=queue)
            res = rt2.enqueue_manual(
                "video", {"url": "https://www.bilibili.com/video/BV1R01REALAUD", "title": "音频校验", "author": "UP"},
                preset_id="preset.audio_extract", directory=str(self.out))
            self.assertTrue(res["ok"], res)
            task = queue.tasks[res["task"]["id"]]
            self.assertEqual(task.get("operation"), "download_original_audio")
            self.assertNotIn("policy", task)
            self.assertEqual(task["output"]["stem"], "音频校验")
        finally:
            queue.shutdown()
            rt2.close()

    def test_general_file_preset_passthrough(self):
        res = self.rt.enqueue_manual("file", {
            "url": "https://example.com/files/report.zip", "title": "资料", "sourceId": "example",
            "size": 1024}, preset_id="preset.general_file", directory=str(self.out))
        self.assertTrue(res["ok"], res)
        created = self.fm.created[0]
        expected_prefix = str(self.out / "文件" / "资料" / "example")
        self.assertTrue(created["save_dir"].startswith(expected_prefix), created)
        self.assertTrue(created["filename"].endswith(".zip"))
        self.assertEqual(created["conflict_policy"], "rename")
        self.assertEqual(created["connections"], 3)
        self.assertEqual(created["priority"], 1)

    def test_subscription_auto_download_passes_preset_and_epoch_guard(self):
        sc = self.rt.subscriptions
        sid, err = sc.add(
            "https://space.bilibili.com/12345/video", mode="future_only", action_mode="auto",
            confirm_auto=True, auto_start=True, batch_limit=5, daily_limit=10,
            directory=str(self.out), preset_id="preset.mobile_watch")
        self.assertEqual(err, "")
        base = [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"}]
        r0 = sc.apply_fetch_result(sid, {"status": "ok", "items": base})
        self.assertEqual(r0["outcome"], "baseline")
        self.assertEqual(self.vq.calls, [])
        row = sc.get_row(sid)
        epoch_before_pause = int(row["epoch"] or 0)
        r1 = sc.apply_fetch_result(sid, {"status": "ok", "epoch": epoch_before_pause,
                                         "items": base + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP2", "title": "新第2集"}]})
        self.assertEqual(r1["queuedCount"], 1, r1)
        self.assertEqual(len(self.vq.calls), 1)
        call = self.vq.calls[0]
        self.assertEqual(call["height_limit"], 1080)
        self.assertEqual(call["video_codec"], "h264")
        self.assertEqual(call["operation"], "download")
        self.assertEqual(call["output"]["stem"], "新第2集 - 1080")
        # Pause increments epoch; a late result fetched under the old epoch must queue nothing.
        sc.action(sid, "pause")
        r2 = sc.apply_fetch_result(sid, {"status": "ok", "epoch": epoch_before_pause,
                                         "items": base + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP3"}]})
        self.assertEqual(r2["outcome"], "stale_ignored")
        self.assertEqual(r2["queuedCount"], 0)
        self.assertEqual(len(self.vq.calls), 1)
        # Resume (new epoch); the old-epoch callback is still rejected.
        sc.action(sid, "resume")
        new_epoch = int(sc.get_row(sid)["epoch"] or 0)
        self.assertGreater(new_epoch, epoch_before_pause)
        r3 = sc.apply_fetch_result(sid, {"status": "ok", "epoch": epoch_before_pause,
                                         "items": base + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP3"}]})
        self.assertEqual(r3["outcome"], "stale_ignored")
        self.assertEqual(r3["queuedCount"], 0)
        # A stale error result is discarded entirely instead of flipping state.
        state_before = sc.get_row(sid)["state"]
        r4 = sc.apply_fetch_result(sid, {"status": "error", "epoch": epoch_before_pause, "errorText": "network timeout"})
        self.assertEqual(r4["outcome"], "stale_ignored")
        self.assertEqual(sc.get_row(sid)["state"], state_before)
        # Current-epoch result queues the new item once.
        r5 = sc.apply_fetch_result(sid, {"status": "ok", "epoch": new_epoch,
                                         "items": base + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP3"}]})
        self.assertEqual(r5["queuedCount"], 1, r5)
        self.assertEqual(len(self.vq.calls), 2)

    def test_subscription_comic_auto_download_and_no_fake_task_id(self):
        sc = self.rt.subscriptions
        work = {"workId": "book-99", "title": "追更漫画", "author": "A"}
        sid, err = sc.add(
            "https://mangadex.org/title/00000000-0000-0000-0000-000000000099",
            mode="future_only", action_mode="auto", confirm_auto=True, auto_start=True,
            comic_work=work, title="追更漫画", directory=str(self.out), preset_id="preset.comic_keep")
        self.assertEqual(err, "")
        items = [{"chapterId": "c1", "groupId": "lang:zh", "workId": "book-99", "title": "第1话", "pageCount": 2}]
        sc.apply_fetch_result(sid, {"status": "ok", "items": items})
        items2 = [{"chapterId": "c2", "groupId": "lang:zh", "workId": "book-99", "title": "第2话", "pageCount": 2}] + items
        r = sc.apply_fetch_result(sid, {"status": "ok", "items": items2})
        self.assertEqual(r["queuedCount"], 1, r)
        self.assertEqual(len(self.cb.calls), 1)
        item, opts = self.cb.calls[0]
        self.assertEqual(item["chapterId"], "c2")
        self.assertEqual(opts["preset"]["outputFormat"], "cbz")
        self.assertEqual(opts["preset"]["direction"], "ltr")
        self.assertEqual(opts["preset"]["saveDir"], str(self.out))
        # Without a comic host attached, no fabricated task id is ever returned.
        rt2 = SmartRuntime(self.root / "smart2", clock=lambda: self.now[0])
        try:
            res = rt2._dispatch_subscription_item({"chapterId": "c9", "contentType": "comic"}, {})
            self.assertIsNone(res)
            self.assertIn("漫画下载器未接入", rt2.last_enqueue_error)
        finally:
            rt2.close()

    def test_manual_rule_subscription_share_queue_claims(self):
        cand = {"url": "https://www.bilibili.com/video/BV1EHmZzcEP9", "title": "并发补下",
                "contentType": "video", "sourceId": "bilibili", "workKey": "BV1EHmZzcEP9", "part": 1}
        key = self.rt.dedup.claim_key_for(cand)
        got, _ = self.rt.dedup.try_claim(key, owner="precheck_manual")
        self.assertTrue(got)
        sc = self.rt.subscriptions
        sid, _ = sc.add("https://space.bilibili.com/999/video", mode="future_only", action_mode="auto",
                        confirm_auto=True, auto_start=True, batch_limit=5, daily_limit=10,
                        directory=str(self.out))
        sc.apply_fetch_result(sid, {"status": "ok", "items": [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"}]})
        r = sc.apply_fetch_result(sid, {"status": "ok", "items": [
            {"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"}, {"url": cand["url"], "title": cand["title"]}]})
        self.assertEqual(r["queuedCount"], 0)
        self.assertEqual(self.vq.calls, [])
        self.rt.dedup.release_claim(key)
        # Automation rule enqueue into the same identity is deduped while a claim is held.
        rid, _ = self.rt.automation.create_rule("规则入队", {"type": "manual"}, [],
                                                [{"kind": "enqueue"}], enabled=True)
        self.rt.automation.global_enabled = True
        key2 = self.rt.dedup.claim_key_for(cand | {"workKey": "BV-R", "part": 2})
        self.rt.dedup.try_claim(key2, owner="other")
        out = self.rt.automation.dispatch("manual", dict(cand, workKey="BV-R", part=2), event_id="rule-claim-1")
        self.assertEqual(out["results"][0]["outcome"], "executed")
        self.assertEqual(self.vq.calls, [])
        self.assertTrue(any(e.get("skipped") == "queue_duplicate" for e in out["results"][0]["effects"]))


class HostEventBridgeTests(unittest.TestCase):
    def setUp(self):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="host-")
        self.root = Path(self.tmp_ctx.name)
        self.qdir = self.root / "queue"
        self.qdir.mkdir()
        self.data = self.root / "data"
        self.out = self.root / "out"
        self.out.mkdir()
        self.queue = VideoQueue(self.qdir, worker=FakeDownloadJob())
        self.queue.schedule = lambda: None
        self.addCleanup(self._cleanup_queue)

    def _cleanup_queue(self):
        try:
            self.queue.shutdown()
        except Exception:
            pass
        try:
            self.tmp_ctx.cleanup()
        except Exception:
            shutil.rmtree(self.tmp_ctx.name, ignore_errors=True)

    def _enqueue(self, name="测试视频", url="https://www.bilibili.com/video/BV1TEST9001"):
        return self.queue.enqueue(url=url, name=name, directory=str(self.out), height=720)

    def test_default_off_zero_events_and_enabled_queue_lifecycle_triggers_rules(self):
        sb = SmartBridge(self.data, video_queue=self.queue)
        try:
            rid, err = sb.rt.automation.create_rule(
                "完成通知", {"type": "download_succeeded"},
                [{"kind": "content_type_is", "value": "video"}],
                [{"kind": "notify", "message": "下载成功"}], enabled=True)
            self.assertEqual(err, "")
            # Automation switch defaults OFF: real queue transitions produce no events/side effects.
            task = self._enqueue()
            _pump(0.1)
            sb.rt.notify_messages.clear()
            self.queue.commit_task(dict(task, status="running", percent=20))
            f = self.out / "x.mp4"
            f.write_bytes(b"synthetic-video")
            self.queue.commit_task(dict(task, status="completed", percent=100, filePath=str(f)))
            _pump(0.15)
            self.assertEqual(sb.rt.notify_messages, [])
            self.assertEqual(sb.rt.store.conn.execute("SELECT COUNT(*) FROM processed_events").fetchone()[0], 0)

            # Enable automation: baseline primes existing completed task; new real transition triggers once.
            sb.setGlobalAutomation(True)
            task2 = self._enqueue(name="新任务")
            _pump(0.12)
            self.queue.commit_task(dict(task2, status="running", percent=30))
            f2 = self.out / "y.mp4"
            f2.write_bytes(b"synthetic-video-2")
            self.queue.commit_task(dict(task2, status="completed", percent=100, filePath=str(f2)))
            _pump(0.15)
            self.assertEqual(len(sb.rt.notify_messages), 1)
            # Duplicate/late same-status commit is ignored (no duplicate side effect).
            self.queue.commit_task(dict(self.queue.tasks[task2["id"]], status="completed"))
            _pump(0.1)
            self.assertEqual(len(sb.rt.notify_messages), 1)
            # Restart: a duplicate completion event id is rejected by persistent processed_events.
            event_id = f"host:video:download_succeeded:{task2['id']}:g0"
            sb2 = SmartBridge(self.data, video_queue=self.queue)
            try:
                sb2.rt.notify_messages.clear()
                dup = sb2.rt.dispatch_host_event("download_succeeded", {
                    "taskId": task2["id"], "title": "新任务", "contentType": "video"}, event_id=event_id)
                self.assertEqual(dup["results"][0]["outcome"], "duplicate_event")
                self.assertEqual(sb2.rt.notify_messages, [])
            finally:
                sb2.close()
        finally:
            sb.close()

    def test_retry_budget_hook_requeues_failed_task_once_and_respects_budget(self):
        sb = SmartBridge(self.data, video_queue=self.queue)
        try:
            _, err = sb.rt.automation.create_rule(
                "临时网络重试", {"type": "download_failed"},
                [{"kind": "download_state_is", "value": "transient_failure"}],
                [{"kind": "retry_budget", "maxRetries": 1, "delaySec": 0}], enabled=True)
            self.assertEqual(err, "")
            sb.setGlobalAutomation(True)
            task = self._enqueue(name="断流任务")
            _pump(0.1)
            self.queue.commit_task(dict(task, status="running", percent=10))
            self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="failed", error="network timeout"))
            _pump(0.15)
            sb.rt.pump()
            _pump(0.1)
            self.assertEqual(self.queue.tasks[task["id"]]["status"], "queued")
            # Second failure exceeds maxRetries=1 -> stays failed, no further requeue.
            self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="running", percent=10))
            self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="failed", error="network timeout"))
            _pump(0.15)
            sb.rt.pump()
            _pump(0.1)
            self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")
        finally:
            sb.close()

    def test_rule_created_task_loop_guarded_and_cross_thread_delivery_on_qt_thread(self):
        sb = SmartBridge(self.data, video_queue=self.queue)
        try:
            rid, err = sb.rt.automation.create_rule(
                "新建任务自动入队", {"type": "task_created"},
                [{"kind": "title_contains", "value": "种子"}],
                [{"kind": "apply_preset", "presetId": "preset.batch_archive"}, {"kind": "enqueue"}],
                {"maxDepth": 3, "dailyDownloadCap": 10}, enabled=True)
            self.assertEqual(err, "")
            sb.setGlobalAutomation(True)
            before = len(self.queue.tasks)
            self._enqueue(name="种子任务", url="https://www.bilibili.com/video/BV1TEST9101")
            _pump(0.25)
            # Exactly one derived task (bounded, no self-loop), created via real queue.
            self.assertEqual(len(self.queue.tasks), before + 2)
            runs = sb.rt.automation.runs(rid, limit=10)
            self.assertEqual(sum(1 for r in runs if r["outcome"] == "executed"), 1)
            # The rule-created task carries lineage so its own completion cannot re-trigger it.
            derived = [t for t in self.queue.tasks.values() if t.get("id") != next(iter(self.queue.tasks))][0]
            self.queue.commit_task(dict(derived, status="completed", percent=100, filePath=str(self.out / "z.mp4")))
            _pump(0.1)
            self.assertEqual(len(self.queue.tasks), before + 2)
            # Emergency stop: later completions produce no events at all.
            sb.globalPauseAutomation()
            n_msg = len(sb.rt.notify_messages)
            self._enqueue(name="停用后", url="https://www.bilibili.com/video/BV1TEST9102")
            _pump(0.1)
            self.assertFalse(sb.rt.automation_ready())
            self.assertEqual(len(self.queue.tasks), before + 3)
            self.assertEqual(len(sb.rt.notify_messages), n_msg)
        finally:
            sb.close()

    def test_general_and_comic_host_events_alias_mapping_and_stale_drop(self):
        cb = FakeHostComicBridge()

        class StaticComicBridge(FakeHostComicBridge):
            def __init__(self):
                super().__init__()
                self._tasks = {}

        cb = StaticComicBridge()
        sb = SmartBridge(self.data, comic_bridge=cb)
        try:
            _, err = sb.rt.automation.create_rule(
                "校验完成标记", {"type": "file_verified"},
                [{"kind": "content_type_is", "value": "comic"}],
                [{"kind": "notify", "message": "漫画校验完成"}], enabled=True)
            self.assertEqual(err, "")
            sb.setGlobalAutomation(True)
            cb._tasks["ct-1"] = {"row": {"status": "completed"}}
            # Simulate ComicBridge sink emitting a terminal snapshot on Qt thread.
            cb._smart_event_sink({
                "taskId": "ct-1", "status": "completed", "title": "漫画A", "sourceId": "mangadex",
                "workId": "w1", "format": "cbz", "verified": True, "products": [{"size": 10}],
            })
            _pump(0.15)
            self.assertEqual(len(sb.rt.notify_messages), 1)
            # Stale comic callback whose task row has changed is dropped.
            cb._smart_event_sink({
                "taskId": "ct-1", "status": "failed", "title": "漫画A", "sourceId": "mangadex",
                "workId": "w1", "format": "cbz", "verified": False,
            })
            _pump(0.1)
            self.assertEqual(len(sb.rt.notify_messages), 1)
            # General host event completion (with checksum verified) maps to success + file_verified.
            _, err = sb.rt.automation.create_rule(
                "通用文件完成", {"type": "download_succeeded"},
                [{"kind": "content_type_is", "value": "file"}],
                [{"kind": "notify", "message": "文件完成"}], enabled=True)
            self.assertEqual(err, "")
            ev = {"taskId": "g-1", "title": "a.zip", "contentType": "file", "status": "completed",
                  "verified": True, "size": 10, "directory": str(self.out)}
            # Real host observation path (used by live sync snapshot on Qt thread).
            sb.rt.observe_host_task("general", ev)
            self.assertEqual(len(sb.rt.notify_messages), 2)
            # Alias names accepted by dispatch_host_event.
            res = sb.rt.dispatch_host_event("task_failed", {
                "taskId": "gf", "title": "failed", "contentType": "file", "error": "timeout"}, event_id="alias-fail")
            self.assertIsNotNone(res)

            # Cross-thread emit is queued onto the Qt thread before touching runtime state.
            threads = []
            orig = sb.rt.observe_host_task

            def spy(kind, payload):
                threads.append(threading.get_ident())
                return orig(kind, payload)

            sb.rt.observe_host_task = spy
            cb._tasks["ct-2"] = {"row": {"status": "completed"}}

            def emit_from_worker():
                sb._hostEvent.emit("comic", {
                    "taskId": "ct-2", "status": "completed", "title": "漫画B", "sourceId": "mangadex",
                    "workId": "w2", "format": "cbz", "verified": True})

            t = threading.Thread(target=emit_from_worker)
            t.start()
            t.join(timeout=2)
            _pump(0.15)
            self.assertTrue(threads)
            self.assertEqual(threads[-1], threading.get_ident())
        finally:
            sb.close()


class OrganizerCrossVolumeTests(unittest.TestCase):
    def setUp(self):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=TMP_ROOT, prefix="org-")
        self.root = Path(self.tmp_ctx.name)
        self.store = SmartLibraryStore(self.root / "smart.sqlite3")
        self.now = [1700000000.0]

    def tearDown(self):
        self.store.close()
        self.tmp_ctx.cleanup()

    def _ingest(self, rel: str, data: bytes):
        from link_downloader.smartlib.ingest import Ingester
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        ing = Ingester(self.store)
        ident = resource_identity(source_id="local", work_key=rel, item_key="main",
                                  content_type="video", title=Path(rel).stem)
        rid, aid, st = ing.ingest_artifact_record(ident=ident, path=str(p), verified=True)
        self.assertEqual(st, "ok")
        return rid, aid, p

    def test_cross_volume_copy_verified_branch_and_undo_updates_actual_stamp(self):
        rid, aid, src = self._ingest("in/movie.mp4", b"cross-volume-synthetic-payload" * 100)
        dest = self.root / "dest"
        prev = organizer.preview_organize(self.store, [rid], template="{标题}", base_dir=str(dest))
        self.assertTrue(prev["ok"])
        real_rename = os.rename
        calls = {"n": 0}

        def fake_rename(a, b):
            # Force the first src->dst rename to raise EXDEV so _move_verified uses copy+hash path.
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError(errno.EXDEV, "cross-device link")
            return real_rename(a, b)

        with mock.patch.object(organizer.os, "rename", side_effect=fake_rename):
            res = organizer.execute_organize(self.store, prev, confirmed=True)
        self.assertEqual(res["status"], "completed", res)
        self.assertEqual(res["results"][0]["method"], "copy_verified")
        moved = Path(res["results"][0]["target"])
        self.assertTrue(moved.is_file())
        self.assertFalse(src.exists())
        # Undo also exercises the cross-volume copy branch and must stamp real post-copy stat.
        calls["n"] = 0
        with mock.patch.object(organizer.os, "rename", side_effect=fake_rename):
            undo = organizer.undo_organize(self.store, res["runId"], confirmed=True)
        self.assertTrue(undo["ok"])
        self.assertEqual(undo["undone"], 1, undo)
        self.assertTrue(src.is_file())
        self.assertFalse(moved.exists())
        art = self.store.conn.execute("SELECT * FROM artifacts WHERE artifact_id=?", (aid,)).fetchone()
        st = src.stat()
        self.assertEqual(art["locator"], str(src))
        self.assertEqual(art["file_state"], "ok")
        self.assertEqual(art["stamp_size"], st.st_size)
        self.assertEqual(art["stamp_mtime_ns"], st.st_mtime_ns)
        self.assertEqual(art["file_id"], f"{st.st_dev}:{st.st_ino}")

    def test_corrupt_cross_volume_target_removed_and_source_kept(self):
        rid, aid, src = self._ingest("in/big.mp4", b"abc" * 500)
        dest = self.root / "dest2"
        prev = organizer.preview_organize(self.store, [rid], template="{标题}", base_dir=str(dest))
        real_rename = os.rename
        calls = {"n": 0}

        def fake_rename(a, b):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError(errno.EXDEV, "cross-device link")
            return real_rename(a, b)

        orig_sha = organizer.sha256_of
        seq = {"n": 0}

        def flaky_sha(path):
            # tmp_dst verification passes (1st), final dst verification fails (2nd) by returning wrong hash.
            seq["n"] += 1
            if seq["n"] == 3:
                return "0" * 64
            return orig_sha(path)

        with mock.patch.object(organizer.os, "rename", side_effect=fake_rename), \
                mock.patch.object(organizer, "sha256_of", side_effect=flaky_sha):
            res = organizer.execute_organize(self.store, prev, confirmed=True)
        self.assertEqual(res["status"], "partial_failed", res)
        self.assertTrue(src.is_file(), "source must be preserved when final verification fails")
        target = Path(res["results"][0]["target"])
        self.assertFalse(target.exists(), "corrupt copy must be removed instead of blocking retry")


if __name__ == "__main__":
    unittest.main()
