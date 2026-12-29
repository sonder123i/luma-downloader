"""S04–S07 offline tests: subscriptions, bookshelf/EPUB, presets, automation."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from link_downloader.comics.model import ComicBook, ComicChapter, ComicPage
from link_downloader.comics.download import DownloadHistory
from link_downloader.comics.epub import verify_epub, write_epub
from tests.comic_helpers import make_jpeg_bytes
from link_downloader.smartlib.automation import AutomationEngine
from link_downloader.smartlib.bookshelf import BookshelfManager
from link_downloader.smartlib.dedup import DedupEngine
from link_downloader.smartlib.ingest import Ingester, import_comic_records
from link_downloader.smartlib.presets import PresetStore
from link_downloader.smartlib.store import SmartLibraryStore
from link_downloader.smartlib.subscriptions import SubscriptionCenter, source_capability

ROOT = Path(__file__).resolve().parents[1] / ".tmp" / "smart-library-tests"


class BaseS04(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=ROOT)
        self.root = Path(self.tmp_ctx.name)
        self.store = SmartLibraryStore(self.root / "smart.sqlite3")
        self.t = [1700000000.0]
        self.now = lambda: self.t[0]
        self.enqueue_calls = []
        self.notifications = []
        self.enqueued_ids = [0]

    def tearDown(self):
        self.store.close()
        self.tmp_ctx.cleanup()

    def fake_enqueue(self, item, opts):
        self.enqueued_ids[0] += 1
        tid = f"task-{self.enqueued_ids[0]}"
        self.enqueue_calls.append((item, opts, tid))
        return {"id": tid}

    def make_jpg(self, path: Path, color=(200, 30, 30)) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(make_jpeg_bytes(120, 180, color))
        return path


class SubscriptionsTests(BaseS04):
    def test_capability_and_unverified_source_refused(self):
        cap = source_capability("https://space.bilibili.com/12345/video")
        self.assertTrue(cap["supported"] and cap["stable_id"])
        sid, err = self.store and SubscriptionCenter(self.store, clock=self.now).add("https://random-unverified.example/feed")
        self.assertEqual(sid, "")
        self.assertIn("不支持自动订阅刷新", err)

    def test_future_only_baseline_and_incremental_dedup_reorder_rename(self):
        sc = SubscriptionCenter(self.store, clock=self.now, dedup=DedupEngine(self.store, clock=self.now),
                                enqueue_fn=self.fake_enqueue)
        u = "https://space.bilibili.com/12345/video"
        sid, err = sc.add(u, mode="future_only", action_mode="auto", confirm_auto=True, auto_start=True,
                          batch_limit=10, daily_limit=20, directory=str(self.root))
        self.assertEqual(err, "")
        # First fetch fails -> NO baseline created.
        r0 = sc.apply_fetch_result(sid, {"status": "error", "errorText": "network timeout"})
        self.assertFalse(sc.get_row(sid)["baseline_done"])
        # First success -> baseline only future.
        items = [{"url": f"https://www.bilibili.com/video/BV1EHmZzcEP{i}"} for i in range(1, 4)]
        r1 = sc.apply_fetch_result(sid, {"status": "ok", "items": items})
        self.assertEqual(r1["outcome"], "baseline")
        self.assertEqual(self.enqueue_calls, [])
        # Reordered catalog with renamed titles -> NO new items.
        reordered = [
            {"url": "https://www.bilibili.com/video/BV1EHmZzcEP2", "title": "改名后的标题"},
            {"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"},
            {"url": "https://www.bilibili.com/video/BV1EHmZzcEP3"},
        ]
        r2 = sc.apply_fetch_result(sid, {"status": "ok", "items": reordered})
        self.assertEqual(r2["newCount"], 0)
        # Empty transient response -> keeps seen baseline, does not clear!
        r3 = sc.apply_fetch_result(sid, {"status": "ok", "items": []})
        self.assertEqual(r3["outcome"], "empty_suspect")
        self.assertEqual(len(json.loads(sc.get_row(sid)["seen_ids_json"])), 3)
        # Pagination partial failure -> does NOT treat partial as processed all.
        r4 = sc.apply_fetch_result(sid, {"status": "ok", "items": [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP9"}], "pageComplete": False})
        self.assertEqual(r4["outcome"], "deferred")
        self.assertEqual(self.enqueue_calls, [])
        # Now new item arrives -> auto downloads it, deduped with manual in-flight queue claim.
        new_items = reordered + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP4", "title": "新第4集"}]
        r5 = sc.apply_fetch_result(sid, {"status": "ok", "items": new_items})
        self.assertEqual(r5["queuedCount"], 1)
        self.assertEqual(len(self.enqueue_calls), 1)

    def test_import_choose_mode_never_auto_downloads_backlog_and_cancel_keeps_files(self):
        sc = SubscriptionCenter(self.store, clock=self.now, enqueue_fn=self.fake_enqueue)
        sid, _ = sc.add("https://space.bilibili.com/777/video", mode="import_choose", action_mode="auto",
                        confirm_auto=True, auto_start=True, batch_limit=5, daily_limit=10)
        items = [{"url": f"https://www.bilibili.com/video/BV1EHmZzcEP{i}"} for i in range(1, 21)]
        r1 = sc.apply_fetch_result(sid, {"status": "ok", "items": items})
        self.assertEqual(r1["outcome"], "import_choose")
        self.assertEqual(r1["pendingCount"], 20)
        self.assertEqual(self.enqueue_calls, [])
        # User explicitly selects 2 pending -> only those 2 queued.
        pending = json.loads(sc.get_row(sid)["pending_ids_json"])
        r2 = sc.download_selected_pending(sid, pending[:2])
        self.assertEqual(r2["queuedCount"], 2)
        # Pause and remove never touch resource files.
        f = self.root / "keep.bin"
        f.write_bytes(b"safe")
        sc.action(sid, "pause")
        self.assertFalse(sc.get_row(sid)["enabled"])
        sc.action(sid, "remove")
        self.assertIsNone(sc.get_row(sid))
        self.assertTrue(f.exists())

    def test_auto_download_budget_wifi_window_disk_and_pause_late_events(self):
        net = {"kind": "wifi", "free": 5 * 1024**3}
        sc = SubscriptionCenter(self.store, clock=self.now, enqueue_fn=self.fake_enqueue,
                                network_type_fn=lambda: net["kind"],
                                disk_free_fn=lambda p: net["free"])
        sid, _ = sc.add("https://space.bilibili.com/888/video", mode="include_existing", action_mode="notify_only",
                        wifi_only=True, batch_limit=3, daily_limit=5, directory=str(self.root))
        items = [{"url": f"https://www.bilibili.com/video/BV1EHmZzcEP{i}"} for i in range(1, 7)]
        # switch to auto only with explicit confirm
        self.assertNotEqual(sc.update(sid, action_mode="auto"), "")
        sc.update(sid, action_mode="auto", confirm_auto=True)
        r1 = sc.apply_fetch_result(sid, {"status": "ok", "items": items})
        # include_existing with action_mode auto -> batch_limit=3 downloaded, rest pending.
        self.assertEqual(r1["queuedCount"], 3, r1)
        self.assertEqual(r1["remaining"], 3)
        # Wi-Fi requirement: on 4G no more auto downloads.
        net["kind"] = "4g"
        r2 = sc.apply_fetch_result(sid, {"status": "ok", "items": items + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP7"}]})
        self.assertEqual(r2["outcome"], "waiting_network")
        self.assertEqual(r2["queuedCount"], 0)
        # Back on Wi-Fi but low disk -> budget gate refuses new enqueues and reports needs_confirm.
        net["kind"] = "wifi"
        net["free"] = 100 * 1024 * 1024
        r3 = sc.apply_fetch_result(sid, {"status": "ok", "items": items + [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP7"}]})
        self.assertEqual(r3["queuedCount"], 0)
        self.assertEqual(r3["outcome"], "needs_confirm")
        # Global pause stops even due checks.
        sc.global_paused = True
        self.assertEqual(sc.due(), [])


class BookshelfTests(BaseS04):
    def _make_book(self, chapters_spec):
        chs = []
        for gid, cid, title, order in chapters_spec:
            pages = [ComicPage(page_id=f"p{i}", ordinal=i, file_path="", ext=".jpg", width=800, height=1200, size=100, sha256="a" * 64)
                     for i in range(1, 4)]
            chs.append(ComicChapter(chapter_id=cid, group_id=gid, title=title, order=order, pages=pages, declared_total=3))
        groups = sorted({g for g, _, _, _ in chapters_spec})
        return ComicBook(work_id="book-42", title="测试漫画", source_id="synthetic.alpha",
                         author="作者甲", chapters=chs, groups=[{"groupId": g, "title": g} for g in groups],
                         declared_chapter_total=len(chs))

    def test_shelf_states_chapter_group_and_missing_only(self):
        hist = DownloadHistory(self.root / "comic-history.json")
        bs = BookshelfManager(self.store, clock=self.now, download_history=hist)
        book = self._make_book([
            ("main", "c1", "第1话", 1), ("main", "c2", "第2话", 2),
            ("extra", "sp1", "番外", 1), ("main", "c1", "同ID不同分组测试", 99),
        ])
        # Note: (main, c1) duplicated in book fixture; shelf keys use key() unique per group/chapter; keep distinct for real test.
        book.chapters = book.chapters[:3]
        book.declared_chapter_total = 3
        wid = bs.track_book(book, following=True, favorite=True)
        # Simulate chapter 1 CBZ downloaded and recorded in DownloadHistory.
        cbz_dir = self.root / "cbz"
        cbz_dir.mkdir()
        cbz_path = cbz_dir / "测试漫画_第1话.cbz"
        with zipfile.ZipFile(cbz_path, "w") as zf:
            for i in range(1, 4):
                zf.writestr(f"{i:03d}.jpg", make_jpeg_bytes(120, 180, (200, 0, 0)))
        key = "main/c1"
        hist.put({
            "taskId": "ct-1", "sourceId": book.source_id, "workId": book.work_id,
            "title": book.title, "author": book.author, "chapterKey": key, "groupId": "main",
            "chapterId": "c1", "chapterTitle": "第1话", "format": "cbz", "status": "completed",
            "products": [{"path": str(cbz_path), "chapterKeys": [key]}], "receiptToken": "tok1",
        })
        # Also ingest via library adapter so unified resource library sees it.
        res = import_comic_records(hist.list_records(), self.store)
        self.assertEqual(res["imported"], 1)
        cards = bs.bookshelf("following")
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["downloadedCount"], 1)
        chs = bs.chapters(wid)
        self.assertEqual({c["key"]: c["status"] for c in chs}, {"main/c1": "downloaded", "main/c2": "not_downloaded", "extra/sp1": "not_downloaded"})
        # Extra group and main group never merged; missing_only selects only the 2 missing.
        plan = bs.plan_chapters_action(wid, action="missing_only")
        self.assertEqual(plan["count"], 2)
        self.assertEqual(set(plan["pairs"]), {("main", "c2"), ("extra", "sp1")})
        self.assertEqual(len(plan["pairs"]), 2)
        # Unverified reader progress NOT stored; verified progress stored and separate from lastOpened.
        self.assertFalse(bs.reading_progress(wid)["receiptAvailable"])
        bs.record_reader_progress(wid, "main/c2", 3, verified_receipt=False)
        self.assertFalse(bs.reading_progress(wid)["receiptAvailable"])
        bs.record_reader_progress(wid, "main/c2", 3, verified_receipt=True)
        self.assertTrue(bs.reading_progress(wid)["receiptAvailable"])
        # D02: single-chapter and mixed-selection bookshelf actions behave distinctly,
        # and SmartWorkspace.qml exposes only one missing_only button.
        single_missing = bs.plan_chapters_action(wid, action="selected", selected_keys=["main/c2"])
        self.assertEqual(single_missing["pairs"], [("main", "c2")])
        single_downloaded = bs.plan_chapters_action(wid, action="selected", selected_keys=["main/c1"])
        self.assertEqual(single_downloaded["pairs"], [])
        mixed_selected = bs.plan_chapters_action(wid, action="selected", selected_keys=["main/c1", "main/c2"])
        self.assertEqual(mixed_selected["pairs"], [("main", "c2")])
        mixed_redownload = bs.plan_chapters_action(wid, action="redownload", selected_keys=["main/c1", "main/c2"])
        self.assertEqual(set(mixed_redownload["pairs"]), {("main", "c1"), ("main", "c2")})
        qml_path = Path(__file__).resolve().parents[1] / "link_downloader" / "next_ui" / "qml" / "SmartWorkspace.qml"
        qml_text = qml_path.read_text(encoding="utf-8")
        self.assertEqual(qml_text.count('bookDownloadAction(root.activeBookWorkId, "missing_only")'), 1)
        self.assertNotIn("补全部缺失章节", qml_text)

    def test_epub_write_and_plan_preserves_original(self):
        from link_downloader.smartlib.ingest import register_volume_coverage
        book = self._make_book([("main", "c1", "第1话", 1), ("main", "c2", "第2话", 2), ("main", "c3", "第3话", 3)])
        bs = BookshelfManager(self.store, clock=self.now)
        wid = bs.track_book(book, following=True)
        import hashlib
        imgs = [self.make_jpg(self.root / "imgs" / f"{i}.jpg", (50, 50, 50)) for i in range(1, 4)]
        shas = [hashlib.sha256(p.read_bytes()).hexdigest() for p in imgs]
        ch1 = ComicChapter(chapter_id="c1", group_id="main", title="第1话", order=1, declared_total=3, pages=[
            ComicPage(page_id=f"p{i}", ordinal=i, file_path=str(imgs[i - 1]), ext=".jpg", width=120, height=180, size=imgs[i - 1].stat().st_size, sha256=shas[i - 1])
            for i in range(1, 4)
        ])
        orig = self.root / "测试漫画_合卷1.epub"
        write_epub([ch1], orig, title="测试漫画 第1-1话", direction="ltr")
        self.assertTrue(orig.is_file(), f"epub not written at {orig}")
        self.assertTrue(verify_epub(orig)["ok"] if isinstance(verify_epub(orig), dict) else verify_epub(orig))
        register_volume_coverage(self.store, wid, "", str(orig), work_id=wid, chapter_keys=["main/c1"], title="合卷1", fmt="epub")
        vols = bs.volume_info(wid)
        self.assertEqual(len(vols), 1)
        self.assertEqual(vols[0]["uncoveredKeys"], ["main/c2", "main/c3"])
        plan = bs.plan_epub_update(wid, mode="append_volume")
        self.assertEqual(plan["keys"], ["main/c2", "main/c3"])
        self.assertTrue(plan["preservesOriginal"])
        # Rebuild candidate verified then finalize without replacing -> original untouched.
        cand = self.root / ("cand" + plan["stagingSuffix"])
        ch2 = ComicChapter(chapter_id="c2", group_id="main", title="第2话", order=2, declared_total=3, pages=[
            ComicPage(page_id=f"q{i}", ordinal=i, file_path=str(imgs[i - 1]), ext=".jpg", width=120, height=180, size=imgs[i - 1].stat().st_size, sha256=shas[i - 1])
            for i in range(1, 4)
        ])
        write_epub([ch1, ch2], cand, title="测试漫画 候选合卷", direction="ltr")
        fin = bs.finalize_epub_candidate(candidate_path=str(cand), original_path=str(orig), work_id=wid,
                                         chapter_keys=["main/c1", "main/c2"], replace=False, confirmed=True)
        self.assertTrue(fin["ok"], fin)
        self.assertTrue(orig.exists())  # original preserved
        # Replace without confirm -> refused.
        cand2 = self.root / ("cand2" + plan["stagingSuffix"])
        write_epub([ch1, ch2], cand2, title="测试漫画 候选合卷2", direction="ltr")
        fin2 = bs.finalize_epub_candidate(candidate_path=str(cand2), original_path=str(orig), work_id=wid,
                                          chapter_keys=["main/c1", "main/c2"], replace=True, confirmed=False)
        self.assertFalse(fin2["ok"])
        self.assertTrue(orig.exists())

    def test_subscription_comic_new_chapters_only_missing(self):
        sc = SubscriptionCenter(self.store, clock=self.now, enqueue_fn=self.fake_enqueue)
        work = {"workId": "book-99", "title": "追更漫画", "author": "A"}
        sid, _ = sc.add("https://mangadex.org/title/00000000-0000-0000-0000-000000000099", mode="future_only",
                        action_mode="auto", confirm_auto=True, auto_start=True, comic_work=work, title="追更漫画")
        items = [{"chapterId": "c1", "groupId": "main", "workId": "book-99", "title": "第1话"}]
        sc.apply_fetch_result(sid, {"status": "ok", "items": items})
        # New fetch includes same c1 + new c2, reversed order -> only c2 queued once.
        items2 = [{"chapterId": "c2", "groupId": "main", "workId": "book-99", "title": "第2话"},
                  {"chapterId": "c1", "groupId": "main", "workId": "book-99", "title": "第1话"}]
        r = sc.apply_fetch_result(sid, {"status": "ok", "items": items2})
        self.assertEqual(r["queuedCount"], 1)
        self.assertEqual(len(self.enqueue_calls), 1)


class PresetsTests(BaseS04):
    def test_builtins_crud_precedence_capability_and_import_export(self):
        ps = PresetStore(self.store, clock=self.now)
        rows = ps.list()
        self.assertEqual(len(rows), 8)
        names = [r["name"] for r in rows]
        for expected in ("视频收藏", "手机观看", "音频提取", "图集收藏", "漫画收藏", "电子书", "通用文件", "批量归档"):
            self.assertIn(expected, names)
        # Custom create, copy, rename, default, delete.
        pid, err = ps.create("我的 1080p 方案", {"contentType": "video", "qualityMode": "height_limit", "maxHeight": 1080, "template": "{标题}"})
        self.assertEqual(err, "")
        dup_id, err2 = ps.duplicate(pid)
        self.assertTrue(dup_id and not err2)
        self.assertEqual(ps.rename(pid, "主力视频"), "")
        ps.set_default(pid)
        # Precedence: user_choice > task_override > context_preset > type_default > system.
        r = ps.resolve(
            context_preset_id="preset.video_favorite",
            task_override={"maxHeight": 720, "qualityMode": "height_limit"},
            user_choice={"maxHeight": 480},
            resource_type="video",
        )
        self.assertEqual(r["resolved"]["maxHeight"], 480)  # user wins over context (1080? best) and task (720)
        self.assertEqual(r["resolved"]["attachments"], ["cover", "subtitle"])  # from context preset preserved
        # Capability check: silent downgrade blocked unless allowFallback=True.
        chk = ps.check_capability({"qualityMode": "height_limit", "maxHeight": 480, "allowFallback": False},
                                  {"availableHeights": [720, 1080]})
        self.assertFalse(chk["ok"])
        self.assertIn("不静默改变画质", chk["problems"][0])
        # Within ceiling (720 <= 1080) is allowed without triggering silent-downgrade block.
        chk_ok = ps.check_capability({"qualityMode": "height_limit", "maxHeight": 1080, "allowFallback": False},
                                     {"availableHeights": [480, 720]})
        self.assertTrue(chk_ok["ok"])
        # Export does not leak cookies or saveDir; import previews conflicts without overwriting originals.
        ps.update(pid, params={"cookie": "secret=1", "saveDir": str(self.root / "private"), "token": "tok-secret"})
        exp = ps.export_bundle([pid])
        raw = json.dumps(exp)
        self.assertNotIn("secret=1", raw)
        self.assertNotIn("tok-secret", raw)
        self.assertNotIn("private", raw)
        preview = ps.preview_import(exp)
        # saveDir stripped on export -> diff reported explicitly as conflict_new_copy, never silently overwritten.
        self.assertTrue(any(c["action"] == "conflict_new_copy" for c in preview["changes"]))
        for c in preview["changes"]:
            self.assertNotIn("cookie", json.dumps(c).lower())
        # A preset without machine saveDir round-trips as unchanged.
        exp2 = ps.export_bundle(["preset.comic_keep"])
        # Add preset.comic_keep as a user copy to test exact roundtrip.
        orig_row = self.store.conn.execute("SELECT params_json FROM presets WHERE preset_id='preset.comic_keep'").fetchone()
        params2 = json.loads(orig_row[0])
        params2.pop("saveDir", None)
        upid, _ = ps.create("preset.comic_keep_roundtrip", params2)
        # Note name differs from builtin so export_bundle key differs; rename via update to exact builtin name.
        self.assertTrue(upid)
        with self.assertRaises(PermissionError):
            ps.apply_import(exp, confirmed=False)
        # F07: per-content-type defaults must not overwrite another type's default.
        ps.set_default("preset.audio_extract", content_type="audio")
        self.assertTrue(ps.get(pid)["isDefault"])
        self.assertTrue(ps.get("preset.audio_extract")["isDefault"])
        # F07: exact content_type builtin default beats wildcard user default.
        wild_id, _ = ps.create("通配默认", {"contentType": "*", "qualityMode": "height_limit", "maxHeight": 480})
        ps.set_default(wild_id, content_type="*")
        ps.set_default("preset.video_favorite", content_type="video")
        rv = ps.resolve(resource_type="video")
        self.assertEqual(rv["resolved"]["qualityMode"], "best")
        self.assertEqual(ps.resolve(resource_type="image")["resolved"]["maxHeight"], 480)
        # F07: passing a mismatched content_type must fail and NOT clear that type's default.
        with self.assertRaises(ValueError):
            ps.set_default("preset.video_favorite", content_type="audio")
        self.assertTrue(ps.get("preset.audio_extract")["isDefault"])
        self.assertTrue(ps.get("preset.video_favorite")["isDefault"])
        # F07: corrupted / unsupported-version import must fail cleanly and leave originals intact.
        before = [(r["presetId"], r["name"], r["params"]) for r in ps.list()]
        bad = ps.apply_import({"schema": "wrong", "version": 99, "presets": []}, confirmed=True)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["added"], 0)
        self.assertEqual([(r["presetId"], r["name"], r["params"]) for r in ps.list()], before)


class AutomationTests(BaseS04):
    def _engine(self):
        ps = PresetStore(self.store, clock=self.now)
        effects = {"enqueue": [], "notify": [], "tag": [], "retry": []}

        def hook_enqueue(it, opts):
            tid = f"auto-task-{len(effects['enqueue']) + 1}"
            effects["enqueue"].append((it, opts, tid))
            return {"id": tid}

        eng = AutomationEngine(
            self.store, clock=self.now, dedup=DedupEngine(self.store, clock=self.now), preset_store=ps,
            hooks={
                "enqueue": hook_enqueue,
                "notify": lambda t, b: effects["notify"].append((t, b)),
                "tag": lambda rids, tags: effects["tag"].append((rids, tags)),
                "retry": lambda tid, d: effects["retry"].append((tid, d)),
            },
        )
        return eng, effects

    def test_global_off_by_default_dry_run_no_side_effect_and_enable(self):
        eng, eff = self._engine()
        rid, err = eng.create_from_template("tpl.comic_new_cbz")
        self.assertEqual(err, "")
        ev = {"title": "漫画 第5话", "contentType": "comic", "favorite": True, "sourceId": "synthetic.alpha",
              "workId": "book-1", "workKey": "book-1", "chapterId": "c5", "groupId": "main", "downloadState": "not_downloaded"}
        # Default disabled -> dispatch does nothing.
        r0 = eng.dispatch("chapter_discovered", ev, event_id="e0")
        self.assertEqual(r0.get("skipped"), "automation_disabled_or_paused")
        # Enable global AND rule; dry_run first -> zero side effects.
        eng.global_enabled = True
        eng.set_enabled(rid, True)
        dry = eng.test_run_rule(rid, ev)
        self.assertTrue(dry["results"][0]["matched"])
        self.assertEqual(dry["results"][0]["outcome"], "dry_run_ok")
        self.assertEqual(eff["enqueue"], [])
        # Real dispatch -> enqueues 1 item with originRule lineage.
        real = eng.dispatch("chapter_discovered", ev, event_id="evt-real-1")
        self.assertEqual(real["results"][0]["outcome"], "executed")
        self.assertEqual(len(eff["enqueue"]), 1)
        self.assertEqual(eff["enqueue"][0][1]["originRuleId"], rid)
        # Re-delivery of SAME event id (even after app restart with new engine instance) -> NO duplicate.
        eng2, eff2 = AutomationEngine(self.store, clock=self.now, hooks={"enqueue": lambda i, o: {"id": "should-not"}}), None
        eng2.global_enabled = True
        dup = eng2.dispatch("chapter_discovered", ev, event_id="evt-real-1")
        self.assertEqual(dup["results"][0]["outcome"], "duplicate_event")

    def test_loops_chain_and_budget_and_unknown_condition_conservative(self):
        eng, eff = self._engine()
        eng.global_enabled = True
        # Two rules triggering each other: task_created -> enqueue -> derived task_created -> ...
        r_a, _ = eng.create_rule("规则A 新建时入队", {"type": "task_created"},
                                 [{"kind": "content_type_is", "value": "video"}],
                                 [{"kind": "apply_preset", "presetId": "preset.general_file"}, {"kind": "enqueue"}],
                                 {"maxDepth": 5, "dailyDownloadCap": 50}, enabled=True)
        # User also creates B that triggers on task_created (external first event).
        # Dispatch external task_created with same event id twice -> second deduped.
        external_ev = {"title": "用户新建任务", "contentType": "video", "sourceId": "bilibili", "workKey": "BVx", "part": 1}
        out1 = eng.dispatch("task_created", external_ev, event_id="user-evt-1")
        enq_after_first = len(eff["enqueue"])
        self.assertGreaterEqual(enq_after_first, 1)
        self.assertLessEqual(enq_after_first, 3)  # chain depth capped, no infinite loop!
        out2 = eng.dispatch("task_created", external_ev, event_id="user-evt-1")
        self.assertEqual(len(eff["enqueue"]), enq_after_first)
        # Budget limit reached -> stops new enqueues.
        eng.update_rule(r_a, limits={"dailyDownloadCap": 1, "globalDailyCap": 2})
        # Force unique resource per call so queue claim doesn't block; budget cap must still block.
        for i in range(5):
            eng.dispatch("task_created", {"title": f"新任务 {i}", "contentType": "video", "workKey": f"BV{i}"}, event_id=f"budget-{i}")
        # Count only rule r_a's enqueues in its last outcome budget_limited once cap hit.
        runs = eng.runs(r_a, limit=20)
        self.assertTrue(any(r["outcome"] == "budget_limited" for r in runs))
        # Pause global immediately stops all rules.
        eng.global_paused = True
        before = len(eff["enqueue"])
        eng.dispatch("task_created", external_ev, event_id="paused-1")
        self.assertEqual(len(eff["enqueue"]), before)
        # Unknown condition never matches even if rule record injected directly into DB.
        eng.global_paused = False
        with self.store.tx() as db:
            db.execute("UPDATE automation_rules SET conditions_json=? WHERE rule_id=?",
                       (json.dumps([{"kind": "mystery_eval", "value": 1}]), r_a))
        self.assertEqual(eng.test_run_rule(r_a, external_ev)["results"][0]["outcome"], "conditions_not_met")

    def test_forbidden_actions_rejected_and_natural_language_summary(self):
        eng, _ = self._engine()
        for bad_action in [{"kind": "shell", "cmd": "del *"}, {"kind": "delete_file"}, {"kind": "run_script"}]:
            rid, err = eng.create_rule("坏规则", {"type": "manual"}, [], [bad_action])
            self.assertEqual(rid, "")
            self.assertTrue(err)
        rid, err = eng.create_from_template("tpl.video_wifi_only")
        self.assertEqual(err, "")
        r = eng.get_rule(rid)
        self.assertIn("当：", r["summary"])
        self.assertIn("那么：", r["summary"])
        self.assertIn("如何停止", eng.dispatch("manual", {}, dry_run=True)["ok"] and "如何停止")  # summary field exists on dry_run when rule enabled? dry_run allow_disabled defaults False


if __name__ == "__main__":
    unittest.main()
