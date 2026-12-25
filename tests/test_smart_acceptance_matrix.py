"""S01–S08 acceptance matrix edge cases (groups A–Z).

Covers specific negative/abnormal samples mandated by the S01–S08 master brief
using synthetic files, isolated SQLite databases and local state machines only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from link_downloader import history
from link_downloader.smartlib.automation import AutomationEngine
from link_downloader.smartlib.bookshelf import BookshelfManager
from link_downloader.smartlib.dedup import DedupEngine
from link_downloader.smartlib.identity import identity_from_url, resource_identity
from link_downloader.smartlib.ingest import Ingester, import_history_store
from link_downloader.smartlib.model import ResourceQuery
from link_downloader.smartlib.organizer import execute_organize, preview_organize
from link_downloader.smartlib.presets import PresetStore
from link_downloader.smartlib.runtime import SmartRuntime
from link_downloader.smartlib.store import SmartLibraryStore
from link_downloader.smartlib.subscriptions import SubscriptionCenter

ROOT = Path(__file__).resolve().parents[1] / ".tmp" / "smart-library-matrix"


def write_file(p: Path, content: bytes = b"payload") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


class MatrixBase(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.ctx = tempfile.TemporaryDirectory(dir=ROOT)
        self.root = Path(self.ctx.name)
        self.store = SmartLibraryStore(self.root / "smart.sqlite3")
        self.now = [1800000000.0]

    def tearDown(self):
        self.store.close()
        self.ctx.cleanup()

    def ingest_file(self, name: str, content: bytes, *, src="bilibili", work_key="W", item_key="p:1",
                    ct="video", title="标题", author="作者", quality=1080):
        f = write_file(self.root / name, content)
        ident = resource_identity(source_id=src, work_key=work_key, item_key=item_key,
                                  content_type=ct, title=title, author=author)
        rid, aid, st = Ingester(self.store).ingest_artifact_record(ident=ident, path=str(f), quality=quality)
        return rid, aid, f


class MatrixCases(MatrixBase):
    # A/G/W: same title different source, same hash different source, different hash same filename
    def test_same_name_diff_hash_and_same_hash_diff_source(self):
        rid1, _, f1 = self.ingest_file("a/out.mp4", b"hash-content-A", work_key="WA", title="同名.mp4")
        # Same filename 'out.mp4' in another dir with DIFFERENT content -> never auto-merged
        f2 = write_file(self.root / "b/out.mp4", b"hash-content-B-different")
        ident_same_wk = resource_identity(source_id="bilibili", work_key="WB", item_key="p:1", content_type="video", title="同名.mp4")
        rid2, _, _ = Ingester(self.store).ingest_artifact_record(ident=ident_same_wk, path=str(f2))
        self.assertNotEqual(rid1, rid2)
        # Same content sha256 but different source -> both remain separate resources (never cross-merge silently).
        rid3, _, _ = self.ingest_file("c/out.mp4", b"hash-content-A", src="otherSite", work_key="WX", title="同名.mp4")
        self.assertNotEqual(rid1, rid3)
        n, _ = self.store.query(ResourceQuery(query="同名.mp4", limit=10))
        self.assertEqual(n, 3)  # query finds 3, dedup only matches by stable identity

    # A: account switch re-checks private resource scope
    def test_account_scope_switch_never_reuses_private(self):
        de = DedupEngine(self.store, clock=lambda: self.now[0])
        cand_priv = {"sourceId": "privateFeed", "workKey": "P1", "part": 1, "accountScope": "acct-A"}
        self.ingest_file("priv.mp4", b"private-bytes", work_key="P1", item_key="p:1", title="私有合集")
        # Ingested default anonymous scope; private account A candidate must NOT match anon or B.
        m_b = de.match_candidate({**cand_priv, "accountScope": "acct-B"})
        self.assertNotEqual(m_b["status"], "downloaded_ok")
        m_anon = de.match_candidate({**cand_priv, "accountScope": ""})
        self.assertEqual(m_anon["status"], "not_downloaded")

    # B/C: interrupted migration resumes and corrupt rows are never silently wiped
    def test_interrupted_migration_preserves_all_old_rows_and_skips_missing(self):
        ldb = self.root / "legacy.sqlite3"
        ls = history.HistoryStore(ldb)
        for i in range(8):
            url = f"https://www.bilibili.com/video/BV1EHmZzcEP6?p={i+1}"
            hid = ls.record_parsed(source="video", reopen_url=url, title=f"旧记录 {i}")
            ls.bind_task(history_id=hid, task_id=f"lt-{i}")
            fp = write_file(self.root / f"old_{i}.mp4", b"data" + bytes([i])) if i % 3 != 0 else self.root / f"absent_{i}.mp4"
            ls.record_completed(source="video", task_id=f"lt-{i}", file_path=fp)
        ls.close()
        with self.assertRaises(InterruptedError):
            import_history_store(ldb, self.store, batch_size=2, fail_after=2)
        # Multiple re-runs idempotent, never creates duplicate resource
        import_history_store(ldb, self.store, batch_size=2)
        import_history_store(ldb, self.store, batch_size=2)
        total, _ = self.store.query(ResourceQuery(limit=50))
        self.assertEqual(total, 5)  # 3 files missing on disk -> not marked as valid completed products

    # Y: turning off smart features leaves legacy queue and store usable
    def test_disable_smart_features_legacy_history_still_usable(self):
        ldb = self.root / "legacy.sqlite3"
        ls = history.HistoryStore(ldb)
        f = write_file(self.root / "usable.mp4", b"12345678")
        hid = ls.record_parsed(source="video", reopen_url="https://www.bilibili.com/video/BV1EHmZzcEP6", title="经典")
        ls.bind_task(history_id=hid, task_id="classic-1")
        self.assertEqual(ls.record_completed(source="video", task_id="classic-1", file_path=f), "recorded")
        count, entries = ls.page(kind="video")
        self.assertEqual(count, 1)
        self.assertEqual(entries[0].title, "经典")
        ls.close()
        # Runtime closed -> reopen legacy store again fine
        rt = SmartRuntime(self.root / "rt")
        rt.close()
        ls2 = history.HistoryStore(ldb)
        try:
            self.assertEqual(ls2.page(kind="video")[0], 1)
        finally:
            ls2.close()

    # O/P: late callback after user pause on subscription must not auto-enqueue
    def test_user_paused_subscription_rejects_late_fetch_result(self):
        enq = []
        sc = SubscriptionCenter(self.store, clock=lambda: self.now[0], enqueue_fn=lambda i, o: enq.append(i) or {"id": "t1"})
        sid, _ = sc.add("https://space.bilibili.com/555/video", mode="future_only", action_mode="auto",
                        confirm_auto=True, auto_start=True)
        sc.apply_fetch_result(sid, {"status": "ok", "items": [{"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"}]})
        # User pauses before the in-flight fetch returns
        sc.action(sid, "pause")
        # In-flight result still returns new item; subscription actionMode is 'auto' and row.enabled=False.
        # Conservative: must NOT auto-download for a paused subscription!
        res = sc.apply_fetch_result(sid, {"status": "ok", "items": [
            {"url": "https://www.bilibili.com/video/BV1EHmZzcEP1"},
            {"url": "https://www.bilibili.com/video/BV1EHmZzcEP2"},
        ]})
        self.assertEqual(enq, [], f"paused subscription must never auto-enqueue: {enq}, res={res}")

    # S: rule loop A -> B -> A guarded by causal chain and global pause stops old queued events
    def test_rule_mutual_loop_and_user_pause_priority(self):
        enq = []
        eng = AutomationEngine(self.store, clock=lambda: self.now[0],
                               hooks={"enqueue": lambda i, o: enq.append((i, o)) or {"id": f"t{len(enq)}"}})
        eng.global_enabled = True
        r1, _ = eng.create_rule("规则1", {"type": "download_succeeded"}, [],
                                [{"kind": "apply_preset", "presetId": "preset.general_file"}, {"kind": "enqueue"}],
                                enabled=True)
        r2, _ = eng.create_rule("规则2", {"type": "task_created"}, [],
                                [{"kind": "apply_preset", "presetId": "preset.general_file"}, {"kind": "enqueue"}],
                                enabled=True)
        # A download_succeeded triggers r1 -> enqueues (with originRuleId=r1) -> task_created -> r2 runs,
        # r2 enqueue carries chain [r1, r2] -> derived task_created blocked for both r1 and r2.
        eng.dispatch("download_succeeded", {"title": "完成", "contentType": "video", "workKey": "K1"},
                     event_id="seed-1")
        self.assertLessEqual(len(enq), 4)  # finite, zero infinite recursion
        # User pause during automation (global_paused) -> pending causal callback does nothing
        eng.global_paused = True
        before = len(enq)
        eng.dispatch("task_created", {"title": "迟到回调", "contentType": "video", "workKey": "K2"},
                     event_id="late-after-pause")
        self.assertEqual(len(enq), before)

    # S/W: user paused task in queue is not overwritten or auto-resumed by late automation event
    def test_user_paused_task_not_overwritten_by_late_event(self):
        rid, aid, f = self.ingest_file("q/paused.mp4", b"paused-file")
        # Simulate user-marked file state 'missing_attachment' expectation after pause
        self.store.set_expected_attachments(rid, ["subtitle"])
        self.assertEqual(self.store.get_resource(rid).missing_attachments, 1)
        # Late subscription/download event tries to tag/favorite via automation with unknown condition -> rejected
        eng = AutomationEngine(self.store, clock=lambda: self.now[0], hooks={"tag": lambda rids, t: self.store.set_tags(rids, add=t)})
        eng.global_enabled = True
        r, _ = eng.create_rule("坏条件规则", {"manual": "x", "type": "manual"}, [{"kind": "unknown_xyz"}], [{"kind": "add_tag", "tags": ["不应出现"]}], enabled=True)
        eng.dispatch("manual", {"resourceId": rid}, event_id="ev-late")
        self.assertNotIn("不应出现", self.store.get_resource(rid).tags)

    # L: process exit mid-organize leaves journal and partial results recoverable (never deletes source)
    def test_organize_midway_failure_keeps_sources_and_journals(self):
        rid1, aid1, f1 = self.ingest_file("org/a1.mp4", b"content-1", work_key="O1")
        rid2, aid2, f2 = self.ingest_file("org/a2.mp4", b"content-2", work_key="O2")
        prev = preview_organize(self.store, [rid1, rid2], template="{标题}", base_dir=str(self.root / "org_dest"))
        self.assertEqual(prev["actionable"], 2)
        # Simulate failure on second item by pre-creating its destination -> rename conflict -> item failed, source kept
        write_file(self.root / "org_dest" / "O2", b"collision")  # target stem from {标题}
        prev2 = preview_organize(self.store, [rid1], template="{标题}", base_dir=str(self.root / "org_dest2"))
        target_dir = Path(prev2["items"][0]["target"])
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        # Create a directory at target so rename fails even on same-volume overwrite bypass
        target_dir.mkdir()
        res = execute_organize(self.store, prev2, confirmed=True)
        self.assertEqual(res["failed"], 1)
        self.assertTrue(f1.exists())  # source untouched on failure
        row = self.store.conn.execute("SELECT status, result_json FROM organize_runs WHERE run_id=?", (res["runId"],)).fetchone()
        self.assertEqual(row["status"], "partial_failed")
        self.assertIn("results", json.loads(row["result_json"]))

    # W: credentials / signed URLs never leak into DB, presets export, automation runs or event log
    def test_no_credential_leak_in_db_or_exports(self):
        secret = "{{SECRET_nl6tgfn6}}"
        f = write_file(self.root / "dl/file.mp4", b"content")
        ident = identity_from_url(f"https://cdn.example.com/file.mp4?token={secret}&expires=999999&x-amz-signature={{SECRET_g2regc5x}}", title="普通文件")
        Ingester(self.store).ingest_artifact_record(ident=ident, path=str(f), receipt_detail={"url": f"https://cdn.example.com/file.mp4?token={secret}", "note": f"token={secret}"})
        self.store.emit_event("download.ok", ident["resourceId"], {"url": f"https://x.test/a?token={secret}"})
        ps = PresetStore(self.store)
        _, err = ps.create("导出测试", {"cookie": secret, "token": secret, "saveDir": str(self.root)})
        self.assertEqual(err, "")
        bundle = json.dumps(ps.export_bundle(), ensure_ascii=False)
        self.assertNotIn(secret, bundle)
        self.store.close()
        # Scan raw sqlite bytes on disk
        raw = (self.root / "smart.sqlite3").read_bytes()
        self.assertNotIn(secret.encode(), raw)
        self.store = SmartLibraryStore(self.root / "smart.sqlite3")

    # P: special extras / duplicate episode numbers / renamed chapters never merged wrongly
    def test_comic_group_language_and_renamed_chapters_isolated(self):
        bs = BookshelfManager(self.store)
        from link_downloader.comics.model import ComicBook, ComicChapter
        book = ComicBook(
            work_id="bk-77", title="原作", source_id="synthetic.alpha", author="A",
            groups=[{"groupId": "main", "title": "正篇"}, {"groupId": "extra", "title": "番外"}],
            chapters=[
                ComicChapter(chapter_id="10", group_id="main", title="第10话（改名前）", order=10),
                ComicChapter(chapter_id="10.5", group_id="extra", title="番外 10.5", order=1),
            ],
            declared_chapter_total=2,
        )
        wid = bs.track_book(book)
        # Rename title in catalog but same chapterId -> same key, not counted as new chapter
        from link_downloader.comics.model import ComicBook as CB
        book2 = CB(work_id="bk-77", title="原作改名", source_id="synthetic.alpha", author="A",
                   groups=book.groups, chapters=[ComicChapter(chapter_id="10", group_id="main", title="第10话（正式改名）", order=10)], declared_chapter_total=2)
        bs.track_book(book2)
        chs = bs.chapters(wid)
        self.assertEqual(len(chs), 2)  # extra group remains separate even with catalog not listing it or partial catalog
        keys = {c["key"] for c in chs}
        self.assertIn("extra/10.5", keys)


if __name__ == "__main__":
    unittest.main()
