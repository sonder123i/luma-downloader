"""Regression tests for independent-review P1 findings (R01 closure)."""
from __future__ import annotations

import os
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from link_downloader.comics.download import ComicDownloadTask
from link_downloader.comics.model import ComicBook, ComicChapter
from link_downloader.downloads.input_parser import normalize_for_dedup  # noqa: F401
from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.transport import loopback_test_resolver
from link_downloader.next_ui.comic_bridge import ComicBridge
from link_downloader.next_ui.smart_bridge import SmartBridge
from link_downloader.smartlib.bookshelf import BookshelfManager
from link_downloader.smartlib.ingest import import_comic_records, import_general_tasks, ingest_general_task
from link_downloader.smartlib.subscriptions import SubscriptionCenter, source_capability
from link_downloader.smartlib.store import SmartLibraryStore
from link_downloader.smartlib.runtime import SmartRuntime
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, sha256_of_pattern
from tests.test_release_r01_wiring import (
    FakeHostComicBridge, FakeHostFilesManager, FakeHostVideoQueue, FakeMangaDex,
    _make_online_book, _pump, _wait,
)

ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / ".tmp" / "release-r01-p1"


class BaseCase(unittest.TestCase):
    def setUp(self):
        TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=TMP_ROOT)
        self.root = Path(self.tmp_ctx.name)
        self.now = [1700000000.0]

    def tearDown(self):
        try:
            self.tmp_ctx.cleanup()
        except Exception:
            shutil.rmtree(self.tmp_ctx.name, ignore_errors=True)


class ReviewFixesRuntimeTests(BaseCase):
    def test_lineage_survives_over_500_tasks_and_restart(self):
        rt = SmartRuntime(self.root / "smart", clock=lambda: self.now[0])
        for i in range(620):
            rt.remember_task_lineage(f"t{i}", {"originRuleId": "rule.A", "depth": 1,
                                               "causalChain": ["rule.A"], "causationEventId": f"ctx{i}"})
        self.assertIn("t0", rt._task_lineage)
        rt.close()
        rt2 = SmartRuntime(self.root / "smart", clock=lambda: self.now[0])
        try:
            self.assertIn("t0", rt2._task_lineage)
            self.assertIn("t619", rt2._task_lineage)
        finally:
            rt2.close()

    def test_reconcile_claims_keeps_general_and_comic_running_claims(self):
        rt = SmartRuntime(self.root / "smart")
        vq = FakeHostVideoQueue()
        fm = FakeHostFilesManager()
        cb = FakeHostComicBridge()
        cb._tasks = {}
        rt.bind_existing_sources(video_queue=vq, files_manager=fm, comic_bridge=cb)
        try:
            key = rt.dedup.claim_key_for({"sourceId": "web", "workKey": "f1", "contentType": "file"})
            self.assertTrue(rt.dedup.try_claim(key, owner="t")[0])
            rt.dedup.commit_claim(key, "hf-1", state="active")
            fm._tasks.append({"taskId": "hf-1", "status": "running"})
            rt.pump()
            self.assertEqual(rt.store.conn.execute("SELECT state FROM queue_claims WHERE claim_key=?", (key,)).fetchone()[0], "active")
            fm._tasks[0]["status"] = "completed"
            rt.pump()
            self.assertEqual(rt.store.conn.execute("SELECT state FROM queue_claims WHERE claim_key=?", (key,)).fetchone()[0], "completed")
            key2 = rt.dedup.claim_key_for({"sourceId": "mangadex", "workKey": "w1", "chapterId": "c1",
                                           "groupId": "lang:zh", "contentType": "comic"})
            self.assertTrue(rt.dedup.try_claim(key2, owner="t")[0])
            rt.dedup.commit_claim(key2, "hc-9", state="active")
            cb._tasks["hc-9"] = {"row": {"status": "packaging"}}
            rt.pump()
            self.assertEqual(rt.store.conn.execute("SELECT state FROM queue_claims WHERE claim_key=?", (key2,)).fetchone()[0], "active")
            cb._tasks["hc-9"]["row"]["status"] = "completed"
            rt.pump()
            self.assertEqual(rt.store.conn.execute("SELECT state FROM queue_claims WHERE claim_key=?", (key2,)).fetchone()[0], "completed")
        finally:
            rt.close()

    def test_emergency_stop_can_be_reenabled_without_restart(self):
        sb = SmartBridge(self.root / "smart")
        try:
            rid, _ = sb.rt.automation.create_rule("手动通知", {"type": "manual"}, [],
                                                  [{"kind": "notify", "message": "ok"}], enabled=True)
            sb.globalPauseAutomation()
            self.assertFalse(sb.rt.automation_ready())
            sb.rt.notify_messages.clear()
            sb.rt.dispatch_host_event("manual", {"title": "paused"}, event_id="paused-evt")
            self.assertEqual(sb.rt.notify_messages, [])
            sb.setGlobalAutomation(True)
            self.assertTrue(sb.rt.automation_ready())
            self.assertFalse(sb.rt.subscriptions.global_paused)
            self.assertFalse(sb.rt.settings.get("subscriptions_paused", False))
            sb.rt.dispatch_host_event("manual", {"title": "re-enabled"}, event_id="re-enabled-evt")
            self.assertEqual(len(sb.rt.notify_messages), 1)
        finally:
            sb.close()

    def test_builtin_subscription_and_comic_rules_enqueue_real_items(self):
        rt = SmartRuntime(self.root / "smart", clock=lambda: self.now[0])
        vq = FakeHostVideoQueue()
        fm = FakeHostFilesManager()
        cb = FakeHostComicBridge()
        cb._tasks = {}
        rt.bind_existing_sources(video_queue=vq, files_manager=fm, comic_bridge=cb)
        out = self.root / "out"
        out.mkdir()
        try:
            rid1, err = rt.automation.create_from_template("tpl.video_wifi_only")
            self.assertEqual(err, "")
            rt.automation.set_enabled(rid1, True)
            rid2, err2 = rt.automation.create_from_template("tpl.comic_new_cbz")
            self.assertEqual(err2, "")
            rt.automation.set_enabled(rid2, True)
            rt.automation.global_enabled = True
            # Video subscription update -> built-in Wi-Fi rule enqueues the new item.
            sid, e = rt.subscriptions.add("https://space.bilibili.com/123/video", mode="future_only",
                                          action_mode="notify_only", auto_start=True,
                                          directory=str(out), title="UP主")
            self.assertEqual(e, "")
            base = [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"}]
            rt.subscriptions.apply_fetch_result(sid, {"status": "ok", "items": base})
            rt.subscriptions.apply_fetch_result(sid, {"status": "ok", "items": base + [
                {"url": "https://www.bilibili.com/video/BV1EHmZzcEP2", "title": "新视频"}]})
            rt.pump()
            self.assertEqual(len(vq.calls), 1, vq.calls)
            self.assertIn("BV1EHmZzcEP2", vq.calls[0]["url"])
            self.assertTrue(str(vq.calls[0]["directory"]).startswith(str(out)))
            # Favorite comic chapter discovery -> built-in comic rule enqueues chapter.
            book = _make_online_book("work-rule")
            book.chapters = [book.chapters[0], book.chapters[1]]
            book.groups = [book.groups[0]]
            wid = rt.bookshelf.track_book(book, favorite=True)
            self.assertTrue(wid)
            csid, e2 = rt.subscriptions.add(
                "https://mangadex.org/title/00000000-0000-0000-0000-000000000077",
                mode="future_only", action_mode="notify_only", auto_start=True,
                comic_work={"workId": "work-rule", "title": "追更漫画"}, title="追更漫画",
                directory=str(out))
            self.assertEqual(e2, "")
            c1 = {"chapterId": "c1", "groupId": "lang:zh", "workId": "work-rule", "title": "第1话", "pageCount": 2}
            c2 = {"chapterId": "c2", "groupId": "lang:zh", "workId": "work-rule", "title": "第2话", "pageCount": 2}
            rt.subscriptions.apply_fetch_result(csid, {"status": "ok", "items": [c1]})
            rt.subscriptions.apply_fetch_result(csid, {"status": "ok", "items": [c1, c2]})
            rt.pump()
            self.assertEqual(len(cb.calls), 1, cb.calls)
            item, opts = cb.calls[0]
            self.assertEqual(item["chapterId"], "c2")
            self.assertEqual(opts["preset"]["outputFormat"], "cbz")
        finally:
            rt.close()

    def test_subscription_pending_keeps_identity_params_and_comic_work_id(self):
        store = SmartLibraryStore(self.root / "smart.sqlite3")
        try:
            calls = []
            sc = SubscriptionCenter(store, clock=lambda: self.now[0],
                                    enqueue_fn=lambda it, o: calls.append((it, o)) or {"id": f"t{len(calls)}"})
            sid, _ = sc.add("https://space.bilibili.com/123/video", mode="import_choose",
                            action_mode="manual_pick", auto_start=True, directory=str(self.root))
            res = sc.apply_fetch_result(sid, {"status": "ok", "items": [
                {"url": "https://www.bilibili.com/video/BV1EHmZzcEP1?p=2", "title": "第2P"}]})
            self.assertEqual(res["outcome"], "import_choose")
            row = sc.get_row(sid)
            pmap = json.loads(row["pending_items_json"])
            self.assertNotIn("token=", json.dumps(pmap))
            self.assertTrue(all("p=2" in v["url"] for v in pmap.values()), pmap)
            pending = json.loads(row["pending_ids_json"])
            r2 = sc.download_selected_pending(sid, pending)
            self.assertEqual(r2["queuedCount"], 1)
            self.assertIn("p=2", calls[0][0]["url"])
            # MangaDex subscription without comic work is rejected honestly.
            cap = source_capability("https://mangadex.org/title/00000000-0000-0000-0000-000000000099")
            self.assertFalse(cap["supported"])
            sid2, err2 = sc.add("https://mangadex.org/title/00000000-0000-0000-0000-000000000099",
                                mode="future_only", action_mode="notify_only")
            self.assertEqual(sid2, "")
            self.assertIn("comic_work", err2)
            # Comic pending metadata keeps workId/groupId for later enqueue identity.
            csid, e = sc.add("https://mangadex.org/title/00000000-0000-0000-0000-000000000078",
                             mode="import_choose", action_mode="manual_pick", auto_start=True,
                             comic_work={"workId": "w-99", "title": "漫画"}, directory=str(self.root))
            self.assertEqual(e, "")
            sc.apply_fetch_result(csid, {"status": "ok", "items": [
                {"chapterId": "c9", "groupId": "lang:en", "workId": "w-99", "title": "Ch 9"}]})
            row2 = sc.get_row(csid)
            pm2 = json.loads(row2["pending_items_json"])
            self.assertTrue(all(v.get("workId") == "w-99" and v.get("groupId") == "lang:en"
                                for v in pm2.values()), pm2)
        finally:
            store.close()

    def test_stale_epoch_result_does_not_mutate_state_or_seen(self):
        store = SmartLibraryStore(self.root / "smart.sqlite3")
        try:
            sc = SubscriptionCenter(store, clock=lambda: self.now[0], enqueue_fn=lambda i, o: {"id": "x"})
            sid, _ = sc.add("https://space.bilibili.com/123/video", mode="future_only",
                            action_mode="auto", confirm_auto=True, auto_start=True, directory=str(self.root))
            base = [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"}]
            sc.apply_fetch_result(sid, {"status": "ok", "items": base})
            row = sc.get_row(sid)
            old_epoch = int(row["epoch"] or 0)
            sc.action(sid, "pause")
            sc.action(sid, "resume")
            seen_before = row["seen_ids_json"]
            state_before = sc.get_row(sid)["state"]
            stale = sc.apply_fetch_result(sid, {"status": "ok", "epoch": old_epoch, "items": base + [
                {"url": "https://www.bilibili.com/video/BV1EHmZzcEP2"}]})
            self.assertEqual(stale["outcome"], "stale_ignored")
            cur = sc.get_row(sid)
            self.assertEqual(cur["seen_ids_json"], seen_before)
            self.assertEqual(cur["state"], state_before)
        finally:
            store.close()


class ReviewFixesIngestTests(BaseCase):
    def test_bookshelf_fallback_never_cross_matches_language_group(self):
        store = SmartLibraryStore(self.root / "smart.sqlite3")
        try:
            bs = BookshelfManager(store, clock=lambda: self.now[0])
            chs = [
                ComicChapter(chapter_id="c1", group_id="lang:zh", title="第1话", order=1, pages=[], declared_total=2),
                ComicChapter(chapter_id="c1", group_id="lang:en", title="Ch 1", order=1, pages=[], declared_total=2),
            ]
            book = ComicBook(work_id="w-cross", title="跨语言", source_id="mangadex", chapters=chs,
                             groups=[{"groupId": "lang:zh", "title": "zh"}, {"groupId": "lang:en", "title": "en"}],
                             declared_chapter_total=2)
            wid = bs.track_book(book)
            cbz = self.root / "zh-c1.cbz"
            cbz.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
            rec = {
                "taskId": "ct-x", "sourceId": "mangadex", "workId": "w-cross", "title": "跨语言",
                "chapterKey": "lang:zh/c1", "groupId": "lang:zh", "chapterId": "c1",
                "chapterTitle": "第1话", "format": "cbz", "status": "completed",
                "products": [{"path": str(cbz), "chapterKeys": ["lang:zh/c1"]}], "receiptToken": "tok",
            }
            import_comic_records([rec], store)
            statuses = {c["key"]: c["status"] for c in bs.chapters(wid)}
            self.assertEqual(statuses["lang:zh/c1"], "downloaded")
            self.assertEqual(statuses["lang:en/c1"], "not_downloaded",
                             "same chapterId in another language must never inherit downloaded state")
            plan = bs.plan_chapters_action(wid, action="missing_only")
            self.assertIn("lang:en/c1", plan["keys"])
            empty = bs.plan_chapters_action(wid, action="redownload", selected_keys=None)
            self.assertEqual(empty["count"], 0)
            self.assertIn("尚未勾选", empty["reason"])
        finally:
            store.close()

    def test_skip_existing_verifies_target_and_ingest_does_not_reset_state(self):
        size = 512 * 1024
        cfg = SyntheticConfig(size=size, filename="target.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP_ROOT) as td:
            td = Path(td)
            out = td / "out"
            out.mkdir()
            (out / "target.bin").write_bytes(b"corrupt-existing-user-file")
            mgr = DownloadManager(td / "data", save_dir=str(out), resolver=loopback_test_resolver)
            ids = mgr.create_tasks([{"url": srv.url, "filename": "target.bin", "conflict_policy": "skip",
                                     "expected_sha256": sha256_of_pattern(size)}])
            end = time.time() + 20
            task = {}
            while time.time() < end:
                task = mgr.get_task(ids[0]) or {}
                if task.get("status") in ("completed", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            mgr.shutdown()
            self.assertEqual(task.get("status"), "failed", task)
            self.assertEqual(task.get("errorCode"), "checksum_mismatch")
            self.assertEqual((out / "target.bin").read_bytes(), b"corrupt-existing-user-file")
        # Ingest integrity + idempotency after recheck anomaly.
        store = SmartLibraryStore(self.root / "ing.sqlite3")
        try:
            f = self.root / "gen.bin"
            f.write_bytes(b"abc")
            task = {"taskId": "g-1", "status": "completed", "saveDir": str(self.root),
                    "filename": "gen.bin", "url": "https://example.com/gen.bin", "size": 3,
                    "sha256": "a" * 64, "checksumVerified": False}
            first = import_general_tasks([task], store)
            self.assertEqual(first["imported"], 1)
            row = store.conn.execute(
                "SELECT a.artifact_id,a.file_state,a.integrity FROM task_links l "
                "JOIN artifacts a ON a.resource_id=l.resource_id WHERE l.task_id='g-1' LIMIT 1").fetchone()
            self.assertNotEqual(row["integrity"], "checksum_ok")
            f.write_bytes(b"abcd")
            store.recheck_files([store.conn.execute(
                "SELECT resource_id FROM task_links WHERE task_id='g-1' LIMIT 1").fetchone()[0]])
            st1 = store.conn.execute("SELECT file_state FROM artifacts WHERE artifact_id=?", (row["artifact_id"],)).fetchone()[0]
            self.assertIn(st1, ("content_changed", "missing"))
            import_general_tasks([task], store)
            st2 = store.conn.execute("SELECT file_state FROM artifacts WHERE artifact_id=?", (row["artifact_id"],)).fetchone()[0]
            self.assertEqual(st2, st1, "re-observing the same completed task must not wash anomaly state")
            rid, aid, state = ingest_general_task(task, store)
            self.assertEqual(state, "ok")
            self.assertTrue(rid)
        finally:
            store.close()

    def test_signed_url_never_persisted_and_restart_requires_repaste(self):
        out = self.root / "out"
        out.mkdir()
        data = self.root / "dl"
        mgr = DownloadManager(data, save_dir=str(out), start_scheduler=False)
        secret = "synthetic-signed-value-123"
        ids = mgr.create_tasks([{"url": f"https://example.com/a.zip?token={secret}&expires=99",
                                 "filename": "a.zip"}], auto_start=True)
        tid = ids[0]
        raw = (data / "tasks.json").read_text(encoding="utf-8")
        self.assertNotIn(secret, raw)
        self.assertNotIn("expires=99", raw)
        self.assertTrue((mgr.get_task(tid) or {}).get("status") == "queued")
        # Duplicate raw URL is still detected via the memory-only raw map.
        from link_downloader.downloads.errors import DownloadError
        with self.assertRaises(DownloadError):
            mgr.create_tasks([{"url": f"https://example.com/a.zip?token={secret}&expires=99",
                               "filename": "b.zip"}], auto_start=False)
        mgr.shutdown()
        mgr2 = DownloadManager(data, save_dir=str(out), start_scheduler=False)
        t2 = mgr2.list_tasks(public=False)[0]
        self.assertEqual(t2["status"], "paused")
        self.assertEqual(t2.get("errorCode"), "auth_required")
        self.assertIn("重新粘贴", t2.get("errorMessage") or "")
        mgr2.shutdown()
        self.assertNotIn(secret, (data / "tasks.json").read_text(encoding="utf-8"))


class ReviewFixesHostBridgeTests(BaseCase):
    def _setup(self, with_queue=False):
        self.qdir = self.root / "queue"
        self.qdir.mkdir(exist_ok=True)
        from link_downloader.video_queue import VideoQueue
        from tests.test_queue_regression import FakeDownloadJob
        self.queue = VideoQueue(self.qdir, worker=FakeDownloadJob())
        self.queue.schedule = lambda: None
        self.out = self.root / "out"
        self.out.mkdir(exist_ok=True)
        self.sb = SmartBridge(self.root / "data", video_queue=self.queue)
        return self.sb

    def tearDown(self):
        sb = getattr(self, "sb", None)
        if sb is not None:
            try:
                sb.close()
            except Exception:
                pass
        q = getattr(self, "queue", None)
        if q is not None:
            try:
                q.shutdown()
            except Exception:
                pass
        super().tearDown()

    def test_fast_retry_emits_each_failure_generation_without_late_task_created(self):
        sb = self._setup()
        _, err = sb.rt.automation.create_rule("失败通知", {"type": "download_failed"}, [],
                                              [{"kind": "notify", "message": "failed"}], enabled=True)
        self.assertEqual(err, "")
        _, err2 = sb.rt.automation.create_rule("创建通知", {"type": "task_created"}, [],
                                               [{"kind": "notify", "message": "created"}], enabled=True)
        # Fresh terminal observation must not emit a late task_created event.
        sb.setGlobalAutomation(True)
        sb.rt.notify_messages.clear()
        sb.rt.observe_host_task("general", {"taskId": "g-new", "status": "completed", "title": "x",
                                            "contentType": "file", "updatedAt": 1})
        self.assertTrue(any(t == "失败通知" for t, _ in sb.rt.notify_messages) is False)
        task = self.queue.enqueue(url="https://www.bilibili.com/video/BV1P1FAST01", name="快任务",
                                  directory=str(self.out), height=720)
        _pump(0.1)
        # Fast failure #1: queued payload may be superseded by running/failed before delivery.
        self.queue.commit_task(dict(task, status="running", percent=10))
        self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="failed", error="network timeout"))
        _pump(0.15)
        n1 = sum(1 for t, _ in sb.rt.notify_messages if t == "失败通知")
        self.assertEqual(n1, 1)
        # Retry the same task id: failed -> queued -> running -> failed without pumping in between.
        self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="queued", error=""))
        self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="running", percent=5))
        self.queue.commit_task(dict(self.queue.tasks[task["id"]], status="failed", error="network timeout"))
        _pump(0.2)
        n2 = sum(1 for t, _ in sb.rt.notify_messages if t == "失败通知")
        self.assertEqual(n2, 2, f"second generation failure must trigger again: {sb.rt.notify_messages}")
        # Task-created rule fired once for the initial creation, not again for the retry generation.
        self.assertEqual(sum(1 for t, _ in sb.rt.notify_messages if t == "创建通知"), 1)

    def test_comic_subscription_fetch_uses_mangadex_catalog(self):
        sb = SmartBridge(self.root / "data")
        out = self.root / "out"
        out.mkdir(exist_ok=True)
        from link_downloader.comics.sources import mangadex as md
        book = _make_online_book("w-sub")
        class FakeSrc:
            def __init__(self, *a, **k):
                pass
            def get_catalog(self, target):
                self.seen = target
                return book
        old_src = md.MangaDexSource
        md.MangaDexSource = FakeSrc
        try:
            sid, err = sb.rt.subscriptions.add(
                "https://mangadex.org/title/00000000-0000-0000-0000-000000000055",
                mode="future_only", action_mode="notify_only", auto_start=True,
                comic_work={"workId": "w-sub", "title": "订阅漫画"}, directory=str(out))
            self.assertEqual(err, "")
            sb._request_real_fetch(sid)
            self.assertTrue(_wait(lambda: bool((sb.rt.subscriptions.get_row(sid) or {})["baseline_done"]), 6))
            row = sb.rt.subscriptions.get_row(sid)
            self.assertEqual(row["state"] in ("ready", "paused"), True)
            self.assertGreaterEqual(len(json.loads(row["seen_ids_json"])), 5)
        finally:
            md.MangaDexSource = old_src
            sb.close()

    def test_real_download_manager_completion_auto_ingests_across_threads(self):
        self.out = self.root / "out"
        self.out.mkdir()
        mgr = DownloadManager(self.root / "dl", save_dir=str(self.out), resolver=loopback_test_resolver)
        sb = SmartBridge(self.root / "data", files_manager=mgr)
        try:
            cfg = SyntheticConfig(size=64 * 1024, filename="auto.bin")
            with SyntheticHTTPServer(cfg) as srv:
                ids = mgr.create_tasks([{"url": srv.url}])
                self.assertTrue(ids)
                # Wait for manager worker thread completion + queued Qt signal + 1.5s debounce sync.
                end = time.time() + 10
                found = 0
                while time.time() < end:
                    _app.processEvents()
                    try:
                        found = sb.rt.store.conn.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
                    except Exception:
                        found = 0
                    if found:
                        break
                    time.sleep(0.05)
            self.assertGreaterEqual(found, 1, "general download completion must auto-ingest even with automation off")
            self.assertFalse(sb.rt.automation_ready())
            self.assertEqual(sb.rt.store.conn.execute("SELECT COUNT(*) FROM processed_events").fetchone()[0], 0)
        finally:
            sb.close()
            mgr.shutdown()


class ReviewFixesComicTests(BaseCase):
    def _bridge(self):
        bridge = ComicBridge(self.root / "data")
        book = _make_online_book()
        source = FakeMangaDex(book)
        bridge._registry.register(source, enabled=True)
        bridge._mangadex = source
        out = self.root / "out"
        out.mkdir()
        bridge.setOutputDir(str(out))
        bridge.setFormat("cbz")
        bridge.setDirection("ltr")
        bridge._apply_book(book, is_local=False, notice="ok")
        return bridge, book, source, out

    def _wait_tasks(self, bridge, timeout=10):
        self.assertTrue(_wait(lambda: all(
            t["row"]["status"] in ("completed", "partial_failed", "failed", "cancelled")
            for t in bridge._tasks.values()), timeout))

    def tearDown(self):
        b = getattr(self, "bridge", None)
        if b is not None:
            for t in list(getattr(b, "_tasks", {}).values()):
                for k in ("job", "runner"):
                    obj = t.get(k)
                    if obj is not None:
                        try:
                            obj.cancel()
                        except Exception:
                            pass
            _pump(0.05)
        super().tearDown()

    def test_volume2_retry_preserves_split_and_cancels_paused_old_task(self):
        self.bridge, book, source, out = self._bridge()
        self.bridge.setUnitMode("volume2")
        self.bridge.setChapterChecked("lang:zh", "c1", True)
        self.bridge.setChapterChecked("lang:zh", "c2", True)
        self.bridge.startSelected()
        self.assertEqual(len(self.bridge._tasks), 1)
        first_id = next(iter(self.bridge._tasks))
        t = self.bridge._tasks[first_id]
        self.assertIn(t["row"]["status"], ("queued", "running", "downloading"))
        self.assertEqual(len(t["plan"].units), 2, "volume2 should produce two parts")
        self._wait_tasks(self.bridge)
        class DummyJob:
            cancelled = False
            def cancel(self):
                self.cancelled = True
        dummy = DummyJob()
        t["job"] = dummy
        t["row"]["status"] = "paused"
        t["row"]["statusText"] = "暂停"
        self.bridge.retryTask(first_id)
        self.assertTrue(dummy.cancelled, "paused old task must be cancelled before retry")
        self.assertEqual(t["row"]["status"], "cancelled")
        new_ids = [k for k in self.bridge._tasks if k != first_id]
        self.assertEqual(len(new_ids), 1)
        new_t = self.bridge._tasks[new_ids[0]]
        self.assertEqual(len(new_t["plan"].units), 2, "retry must keep explicit two-volume split")
        self.assertEqual([u.chapters[0].chapter_id for u in new_t["plan"].units], ["c1", "c2"])
        self._wait_tasks(self.bridge)

    def test_empty_selection_actions_refuse_instead_of_downloading_all_missing(self):
        self.bridge, book, source, out = self._bridge()
        sb = SmartBridge(self.root / "sbdata", comic_bridge=self.bridge)
        try:
            wid = sb.rt.bookshelf.track_book(book, following=True)
            msg = sb.bookDownloadAction(wid, "selected")
            self.assertIn("尚未勾选", msg)
            msg2 = sb.bookDownloadAction(wid, "redownload")
            self.assertIn("尚未勾选", msg2)
            self.assertEqual(self.bridge._tasks, {})
        finally:
            sb.close()

    def test_malicious_work_id_rejected_and_cache_dir_hashed_inside_root(self):
        self.bridge, book, source, out = self._bridge()
        res = self.bridge.enqueueSmartItem(
            {"chapterId": "c1", "groupId": "main", "workId": "../../escape", "title": "bad"},
            {"directory": str(out), "preset": {"outputFormat": "cbz"}})
        self.assertIsNone(res)
        self.assertIn("非法路径", self.bridge._last_enqueue_error)
        self.assertEqual(self.bridge._tasks, {})
        class Src:
            source_id = "mangadex"
            version = "1"
        bad_book = ComicBook(work_id="../../escape", title="x", source_id="mangadex",
                             chapters=[ComicChapter(chapter_id="c1", group_id="main", title="c", order=1)])
        cache = self.root / "cache"
        task = ComicDownloadTask(Src(), bad_book, [("main", "c1")], output_dir=out,
                                 cache_dir=cache, state_dir=self.root / "state")
        p = task._chapter_cache_dir("main", "c1", "a" * 24)
        self.assertTrue(p.resolve().is_relative_to(cache.resolve()), p)
        self.assertNotIn("escape", str(p))

    def test_comic_select_source_disabled_and_smart_item_respects_source(self):
        self.bridge, book, source, out = self._bridge()
        res = self.bridge.enqueueSmartItem(
            {"chapterId": "c1", "groupId": "lang:zh", "workId": "work-1", "sourceId": "other.example"},
            {"directory": str(out), "preset": {"outputFormat": "cbz"}})
        self.assertIsNone(res)
        self.assertIn("来源", self.bridge._last_enqueue_error)


if __name__ == "__main__":
    unittest.main()
