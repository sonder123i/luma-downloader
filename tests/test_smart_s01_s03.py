"""S01–S03 smart library core offline tests (synthetic files & isolated DBs only)."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from link_downloader import history
from link_downloader.smartlib import dedup, ingest, organizer, store, templates
from link_downloader.smartlib.identity import (
    canonical_url_locator,
    identity_from_url,
    quality_rank,
    redact_text,
    resource_identity,
    scrub_mapping,
)
from link_downloader.smartlib.model import ResourceQuery

ROOT = Path(__file__).resolve().parents[1] / ".tmp" / "smart-library-tests"


def make_file(path: Path, data: bytes = b"hello-video") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _read_sql(db_path: Path, sql: str) -> list:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


class SmartBase(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.tmp_ctx = tempfile.TemporaryDirectory(dir=ROOT)
        self.root = Path(self.tmp_ctx.name)
        self.stores = []

    def tearDown(self):
        for s in self.stores:
            s.close()
        self.tmp_ctx.cleanup()

    def open_store(self, name="smart.sqlite3"):
        s = store.SmartLibraryStore(self.root / name)
        self.stores.append(s)
        return s


class IdentityTests(SmartBase):
    def test_temp_urls_and_query_tokens_share_identity(self):
        a = identity_from_url("https://www.bilibili.com/video/BV1EHmZzcEP6?p=2&spm_id_from=333.999&vd_source=abcdef")
        b = identity_from_url("https://www.bilibili.com/video/BV1EHmZzcEP6/?p=2")
        self.assertEqual(a["resourceId"], b["resourceId"])
        self.assertEqual(a["workId"], b["workId"])
        c = identity_from_url("https://cdn.example.com/file.bin?token=secret1&expires=123")
        d = identity_from_url("https://cdn.example.com/file.bin?token=secret2&expires=999")
        self.assertEqual(c["resourceId"], d["resourceId"])
        self.assertNotIn("secret", json.dumps(c))
        self.assertEqual(c["sourceUrl"], "https://cdn.example.com/file.bin")

    def test_same_title_different_source_or_account_not_merged(self):
        a = resource_identity(source_id="siteA", work_key="w1", item_key="p:1", title="同名标题", account_scope="acct1")
        b = resource_identity(source_id="siteB", work_key="w1", item_key="p:1", title="同名标题", account_scope="acct1")
        c = resource_identity(source_id="siteA", work_key="w1", item_key="p:1", title="同名标题", account_scope="acct2")
        self.assertNotEqual(a["resourceId"], b["resourceId"])
        self.assertNotEqual(a["resourceId"], c["resourceId"])

    def test_quality_and_redact(self):
        self.assertGreater(quality_rank(1080, "hevc"), quality_rank(1080, "h264"))
        self.assertGreater(quality_rank("4K"), quality_rank(1080))
        self.assertNotIn("abc.def", redact_text("下载失败 Cookie: abc.def"))
        clean = scrub_mapping({"url": "https://x.test/a?token=TOPSECRET", "cookie": "k=v", "title": "正常标题"})
        self.assertNotIn("cookie", clean)
        self.assertNotIn("TOPSECRET", json.dumps(clean))


class StoreAndMigrationTests(SmartBase):
    def test_legacy_migration_readonly_idempotent_and_resumable(self):
        ldb = self.root / "history.sqlite3"
        s = history.HistoryStore(ldb)
        for i in range(1, 6):
            url = f"https://www.bilibili.com/video/BV1EHmZzcEP6?p={i}"
            hid = s.record_parsed(source="video", reopen_url=url, title=f"节目 第{i}集")
            s.bind_task(history_id=hid, task_id=f"task-{i}")
            path = make_file(self.root / f"ep{i}.mp4", b"content-" + bytes([i]) * 100) if i != 4 else self.root / "missing4.mp4"
            s.record_completed(source="video", task_id=f"task-{i}", file_path=path)
        # Unfinished task (parsed only) must not appear in library.
        s.record_parsed(source="video", reopen_url="https://www.bilibili.com/video/BV1EHmZzcEP6?p=6", title="未完成")
        s.close()
        before_tables = _read_sql(ldb, "SELECT type,name,sql FROM sqlite_master ORDER BY name")
        before_rows = _read_sql(ldb, "SELECT * FROM completed_files ORDER BY task_id")

        target = self.open_store("smart.sqlite3")
        # Simulate interruption during batch 2 (3 items committed first).
        with self.assertRaises(InterruptedError):
            ingest.import_history_store(ldb, target, batch_size=3, fail_after=3)
        mig = target.get_migration("legacy_history_v2")
        self.assertEqual(mig["done"], 0)
        self.assertNotEqual(mig["cursor"], "")
        # Reopen store fresh (simulates app restart) and finish migration.
        target.close()
        target = self.open_store("smart.sqlite3")
        r1 = ingest.import_history_store(ldb, target, batch_size=2)
        self.assertTrue(r1["done"])
        # Re-running does not duplicate.
        r2 = ingest.import_history_store(ldb, target, batch_size=2)
        self.assertEqual(r2["imported"], 0)
        total, rows = target.query(ResourceQuery(limit=50))
        self.assertEqual(total, 4)  # p=4 file missing on disk -> excluded from finished resources
        self.assertEqual(len({r.resource_id for r in rows}), 4)
        self.assertEqual(len({r.item_key for r in rows}), 4)
        # Legacy DB schema and rows untouched.
        self.assertEqual(_read_sql(ldb, "SELECT type,name,sql FROM sqlite_master ORDER BY name"), before_tables)
        self.assertEqual(_read_sql(ldb, "SELECT * FROM completed_files ORDER BY task_id"), before_rows)

    def test_temp_and_partial_files_never_enter_library(self):
        s = self.open_store()
        ing = ingest.Ingester(s)
        ident = resource_identity(source_id="bilibili", work_key="BV1", item_key="p:1", content_type="video", title="A")
        for ext in (".part", ".tmp", ".crdownload"):
            p = make_file(self.root / ("a" + ext), b"12345")
            rid, aid, state = ing.ingest_artifact_record(ident=ident, path=str(p))
            self.assertEqual((rid, aid), ("", ""))
        ok = make_file(self.root / "a.mp4", b"12345")
        rid, aid, state = ing.ingest_artifact_record(ident=ident, path=str(ok), task_id="t1")
        self.assertEqual(state, "ok")
        # Re-ingesting with a new path (re-download / moved) creates a SECOND artifact on same resource, old kept.
        ok2 = make_file(self.root / "a-1080.mp4", b"1234567890")
        ing.ingest_artifact_record(ident=ident, path=str(ok2), quality=1080, task_id="t2")
        r = s.get_resource(rid)
        self.assertEqual(len(r.artifacts), 2)

    def test_file_states_distinguish_missing_moved_changed(self):
        s = self.open_store()
        ing = ingest.Ingester(s)
        f = make_file(self.root / "media" / "ep.mp4", b"abcdefghij")
        ident = resource_identity(source_id="local", work_key="w-m", content_type="video", title="M")
        rid, aid, _ = ing.ingest_artifact_record(ident=ident, path=str(f))
        # Same-size rewrite with newer mtime -> content_changed (not ok).
        f.write_bytes(b"XXXXXXXXXX")
        os.utime(str(f), (time.time() + 10, time.time() + 10))
        st = s.recheck_files([rid])
        r = s.get_resource(rid)
        self.assertEqual(r.artifacts[0].file_state, "content_changed")

        # Missing file (not offline drive) -> missing, NOT deleted/disconnected.
        f.unlink()
        s.recheck_files([rid])
        self.assertEqual(s.get_resource(rid).artifacts[0].file_state, "missing")

        # Rename in same dir -> moved via inode/file_id (for fresh file_id after change stamp check)
        f2 = make_file(self.root / "media" / "ep2.mp4", b"fresh-content")
        _, aid2, _ = ing.ingest_artifact_record(ident=ident, path=str(f2), task_id="t-fresh")
        moved_to = f2.with_name("ep2-renamed.mp4")
        f2.rename(moved_to)
        s.recheck_files([rid], sibling_scan=True)
        r = s.get_resource(rid)
        states = {a.artifact_id: (a.file_state, a.locator) for a in r.artifacts}
        self.assertEqual(states[aid2][0], "moved")
        self.assertEqual(states[aid2][1], str(moved_to))

    def test_offline_volume_and_permission_not_missing(self):
        from link_downloader.smartlib.model import Artifact
        from link_downloader.smartlib.files import inspect_artifact, classify_errno
        import errno
        # Non-existent drive root E.g. Q:\nonexistent\...
        drive_letter = "Q" if not Path("Q:\\").exists() else "R"
        if not Path(f"{drive_letter}:\\").exists():
            a = Artifact(artifact_id="a1", resource_id="r1", variant_key="v", locator=f"{drive_letter}:\\movies\\a.mp4",
                         file_id="1:2", stamp_size=10)
            res = inspect_artifact(a)
            self.assertEqual(res.file_state, "volume_offline")
        # Permission denied mapping.
        e = PermissionError(errno.EACCES, "denied")
        self.assertEqual(classify_errno(e).file_state, "permission_denied")
        # URI revocation via probe.
        a = Artifact(artifact_id="a2", resource_id="r2", variant_key="v", locator="content://media/1",
                     locator_type="uri", verified=True)
        res = inspect_artifact(a, uri_probe=lambda uri: {"readable": False})
        self.assertEqual(res.file_state, "uri_revoked")

    def test_relocate_refuses_size_mismatch_and_cross_binding(self):
        s = self.open_store()
        f1 = make_file(self.root / "orig.mp4", b"1234567890")
        ident = resource_identity(source_id="bilibili", work_key="BV9", content_type="video", title="X")
        rid, aid, _ = ingest.Ingester(s).ingest_artifact_record(ident=ident, path=str(f1))
        wrong = make_file(self.root / "wrong.mp4", b"short")
        with self.assertRaises(ValueError):
            s.relocate_artifact(aid, str(wrong))
        right = make_file(self.root / "relocated.mp4", b"1234567890")
        s.relocate_artifact(aid, str(right))
        self.assertEqual(s.get_artifact(aid)["locator"], str(right))

    def test_favorite_tags_search_group_and_remove_keeps_disk_file(self):
        s = self.open_store()
        f = make_file(self.root / "keep.mp4", b"123456")
        ident = resource_identity(source_id="siteA", work_key="w1", item_key="p:1", content_type="video", title="标题A", work_title="作品A", author="作者A")
        rid, _, _ = ingest.Ingester(s).ingest_artifact_record(ident=ident, path=str(f))
        s.set_favorite([rid], True)
        s.set_tags([rid], add=["收藏", "4K"], remove=[])
        n, rows = s.query(ResourceQuery(category="favorite", query="作者A"))
        self.assertEqual(n, 1)
        self.assertIn("4K", rows[0].tags)
        self.assertEqual(rows[0].missing_attachments, 0)
        s.set_expected_attachments(rid, ["subtitle"])
        self.assertEqual(s.get_resource(rid).missing_attachments, 1)
        total_w, groups = s.group_by("work")
        self.assertEqual(total_w, 1)
        self.assertEqual(groups[0]["title"], "作品A")
        s.remove_from_library([rid])
        self.assertIsNone(s.get_resource(rid))
        self.assertTrue(f.exists())  # disk file preserved


class DedupTests(SmartBase):
    def _seed_downloaded(self, s, *, work_key="BV1", part=1, height=720, fmt="mp4", content=b"data-720", lang=""):
        ident = resource_identity(source_id="bilibili", work_key=work_key, item_key=f"p:{part}",
                                  content_type="video", title=f"第{part}话", language=lang)
        f = make_file(self.root / f"{work_key}-{part}-{height}.{fmt}", content)
        from link_downloader.smartlib.identity import quality_rank
        ing = ingest.Ingester(s)
        # Manual verification mark so verified=True is set on clean file.
        rid, aid, st = ing.ingest_artifact_record(
            ident=ident, path=str(f), quality=height, format_name=fmt, verified=True, integrity="verified", language=lang,
        )
        # Set stamp from actual file.
        art_path = s.get_artifact(aid)
        with s.tx() as db:
            db.execute("UPDATE artifacts SET file_state='ok', verified=1, integrity='verified', quality_rank=? WHERE artifact_id=?",
                       (quality_rank(height, "", fmt), aid))
        return rid, f

    def test_pre_download_check_statuses_and_selection_preserved_on_filter(self):
        s = self.open_store()
        r1, _ = self._seed_downloaded(s, part=1, height=720)
        r2, _ = self._seed_downloaded(s, part=2, height=720)
        # Make r2 corrupt.
        with s.tx() as db:
            db.execute("UPDATE resources SET downloaded_at=1 WHERE resource_id=?", (r2,))
            aid2 = s.conn.execute("SELECT artifact_id FROM artifacts WHERE resource_id=?", (r2,)).fetchone()[0]
            db.execute("UPDATE artifacts SET integrity='checksum_mismatch', file_state='hash_mismatch' WHERE artifact_id=?", (aid2,))
        r3, f3 = self._seed_downloaded(s, part=3, height=480)
        de = dedup.DedupEngine(s)
        items = [
            {"sourceId": "bilibili", "workKey": "BV1", "part": 1, "quality": 720, "url": "https://www.bilibili.com/video/BV1?p=1", "title": "第1话"},
            {"sourceId": "bilibili", "workKey": "BV1", "part": 2, "quality": 720, "title": "第2话"},
            {"sourceId": "bilibili", "workKey": "BV1", "part": 3, "quality": 1080, "title": "第3话"},
            {"sourceId": "bilibili", "workKey": "BV1", "part": 4, "quality": 1080, "title": "新第4话"},
            # Same title as 第1话 but DIFFERENT source -> NOT treated as downloaded!
            {"sourceId": "otherSite", "workKey": "OTHER99", "part": 1, "title": "第1话"},
        ]
        check = de.check_collection(items)
        statuses = [r["status"] for r in check["rows"]]
        self.assertEqual(statuses, ["downloaded_ok", "file_corrupt", "can_upgrade", "not_downloaded", "not_downloaded"])
        self.assertEqual(check["suggestedIds"], sorted([check["rows"][1]["id"], check["rows"][3]["id"], check["rows"][4]["id"]]))
        # Filter to hide one selected item -> selection preserved + hiddenSelectedCount reported.
        filtered = de.check_collection(items, previous_selection=check["selectedIds"], filter_text="第4话")
        self.assertEqual(sorted(filtered["selectedIds"]), sorted(check["selectedIds"]))
        self.assertEqual(filtered["hiddenSelectedCount"], len(check["selectedIds"]) - len(filtered["visibleIds"]))
        # Batch mode + undo snapshot
        mode_res = de.apply_batch_mode({"allRows": check["rows"], "selectedIds": check["selectedIds"]}, "only_undownloaded")
        self.assertEqual(len(mode_res["selectedIds"]), 2)
        self.assertIn("undoSelection", mode_res)
        plan = de.plan_backfill(check, selection_ids=mode_res["selectedIds"])
        self.assertEqual(plan["count"], 2)

    def test_partial_fill_requires_verified_page_identity(self):
        s = self.open_store()
        de = dedup.DedupEngine(s)
        unsafe = de.plan_partial_chapter_fill(
            downloaded_page_ids=["p1", "p3"], verified_page_ids={"p1", "p3"},
            target_page_ids=["p1", "p2", "p3"], page_identities_verified=False,
        )
        self.assertEqual(unsafe["mode"], "full")
        self.assertEqual(len(unsafe["pages"]), 3)
        safe = de.plan_partial_chapter_fill(
            downloaded_page_ids=["p1", "p3"], verified_page_ids={"p1", "p3"},
            target_page_ids=["p1", "p2", "p3"], page_identities_verified=True,
        )
        self.assertEqual(safe["mode"], "partial")
        self.assertEqual(safe["pages"], ["p2"])

    def test_queue_claims_dedup_across_manual_sub_rule_and_restart(self):
        s = self.open_store()
        de = dedup.DedupEngine(s, clock=lambda: 1000.0)
        cand = {"sourceId": "bilibili", "workKey": "BV1", "part": 1, "quality": 1080}
        key = de.claim_key_for(cand)
        ok1, _ = de.try_claim(key, owner="manual")
        ok2, _ = de.try_claim(key, owner="subscription")
        ok3, _ = de.try_claim(key, owner="rule")
        self.assertTrue(ok1)
        self.assertFalse(ok2)
        self.assertFalse(ok3)
        de.commit_claim(key, "task-xyz", state="active")
        # Simulate restart: new store connection on same file, reconcile with persistent queue.
        db_path = s.db_path
        s.close()
        self.stores.remove(s)
        s2 = self.open_store("smart.sqlite3")
        de2 = dedup.DedupEngine(s2, clock=lambda: 2000.0)
        de2.reconcile_claims([{"id": "task-xyz", "status": "running"}])
        ok_after, tid = de2.try_claim(key, owner="manual")
        self.assertFalse(ok_after)
        self.assertEqual(tid, "task-xyz")
        # After failure, claim released -> retry allowed.
        de2.reconcile_claims([{"id": "task-xyz", "status": "failed"}])
        ok_retry, _ = de2.try_claim(key, owner="manual")
        self.assertTrue(ok_retry)

    def test_quality_upgrade_does_not_overwrite_original(self):
        s = self.open_store()
        r1, old_file = self._seed_downloaded(s, part=1, height=720, content=b"720p-content-123")
        old_hash = old_file.read_bytes()
        de = dedup.DedupEngine(s)
        m = de.match_candidate({"sourceId": "bilibili", "workKey": "BV1", "part": 1, "quality": 1080})
        self.assertEqual(m["status"], "can_upgrade")
        self.assertGreater(m["upgrade"]["estimatedExtraBytes"], 0)
        self.assertEqual(old_file.read_bytes(), old_hash)


class TemplateAndOrganizerTests(SmartBase):
    def test_preview_matches_execution_path(self):
        s = self.open_store()
        src_dir = self.root / "downloads"
        dest_dir = self.root / "organized"
        f = make_file(src_dir / "raw-name.mp4", b"0123456789abcdef")
        ident = resource_identity(source_id="bilibili", work_key="BV88", item_key="p:3", content_type="video",
                                  title="第一集/测试:标题?", work_title="合集A", author="UP主X")
        rid, _, _ = ingest.Ingester(s).ingest_artifact_record(ident=ident, path=str(f))
        with s.tx() as db:
            db.execute("UPDATE resources SET ordinal=3, episode_no=3 WHERE resource_id=?", (rid,))
        tpl = "{作者}/{合集}/{序号:03} - {标题}.{扩展名}"
        prev = organizer.preview_organize(s, [rid], template=tpl, base_dir=str(dest_dir))
        self.assertTrue(prev["items"][0]["ok"], prev)
        expected_target = prev["items"][0]["target"]
        # Must not create extra subdirs from title's slash.
        self.assertTrue(expected_target.endswith("003 - 第一集_测试_标题_.mp4"), expected_target)
        self.assertEqual(Path(expected_target).parent.name, "未命名")
        self.assertEqual(Path(expected_target).parent.parent.name, "UP主X")
        self.assertTrue(f.exists())  # preview does not touch disk
        with self.assertRaises(PermissionError):
            organizer.execute_organize(s, prev, confirmed=False)
        res = organizer.execute_organize(s, prev, confirmed=True)
        self.assertEqual(res["status"], "completed", res)
        self.assertFalse(f.exists())
        self.assertTrue(Path(expected_target).is_file())
        self.assertEqual(s.get_resource(rid).artifacts[0].locator, expected_target)
        # Undo restores original path and DB index.
        u = organizer.undo_organize(s, res["runId"], confirmed=True)
        self.assertEqual(u["undone"], 1)
        self.assertTrue(f.exists())
        self.assertEqual(s.get_resource(rid).artifacts[0].locator, str(f))

    def test_undo_refuses_external_modification_and_user_new_file(self):
        s = self.open_store()
        src = make_file(self.root / "in" / "a.mp4", b"content-a")
        ident = resource_identity(source_id="local", work_key="w-a", content_type="video", title="A")
        rid, _, _ = ingest.Ingester(s).ingest_artifact_record(ident=ident, path=str(src))
        prev = organizer.preview_organize(s, [rid], template="{标题}", base_dir=str(self.root / "out"))
        res = organizer.execute_organize(s, prev, confirmed=True)
        self.assertEqual(res["moved"], 1)
        # External modification after move -> undo skipped, file not overwritten.
        Path(res["results"][0]["target"]).write_bytes(b"user-edited-after-organize!!")
        u = organizer.undo_organize(s, res["runId"], confirmed=True)
        self.assertEqual(u["undone"], 0)
        self.assertEqual(u["skipped"], 1)
        self.assertTrue(Path(res["results"][0]["target"]).exists())

        # Second run: recreate at old src, new organize -> user creates new file at old src -> undo must not overwrite.
        make_file(self.root / "in" / "a.mp4", b"content-a")
        prev2 = organizer.preview_organize(s, [rid], template="{标题}", base_dir=str(self.root / "out2"))
        # Clean target from previous test
        (self.root / "out2" / "A.mp4").unlink(missing_ok=True)
        res2 = organizer.execute_organize(s, prev2, confirmed=True)
        self.assertEqual(res2["moved"], 1, res2)
        orig_src_2 = Path(res2["results"][0]["src"])
        make_file(orig_src_2, b"brand-new-user-file")
        u2 = organizer.undo_organize(s, res2["runId"], confirmed=True)
        self.assertEqual(u2["undone"], 0)
        self.assertEqual(orig_src_2.read_bytes(), b"brand-new-user-file")

    def test_template_security_cases(self):
        base = self.root.resolve()
        # Reserved names, unicode, long paths, absolute injection, empty fields.
        p = templates.plan_output(base_dir=base, template="{标题}", fields={"标题": "CON"}, ext="mp4")
        self.assertTrue(p.ok)
        self.assertTrue(p.stem.startswith("_"), p.stem)
        p2 = templates.plan_output(base_dir=base, template="{标题}.{扩展名}", fields={"标题": "A.mp4.exe"}, ext="mp4")
        self.assertTrue(p2.ok)
        self.assertNotIn(".exe", p2.filename.lower())  # executable suffix stripped
        self.assertTrue(p2.filename.endswith(".mp4"))
        p2b = templates.plan_output(base_dir=base, template="{标题}", fields={"标题": "视频.mp4"}, ext="mp4")
        self.assertEqual(p2b.filename, "视频.mp4")  # duplicate extension collapsed
        p3 = templates.plan_output(base_dir=base, template="{标题}", fields={"标题": "..\\..\\evil"}, ext="mp4")
        self.assertTrue(p3.ok)
        self.assertTrue(Path(p3.path).is_relative_to(base), p3.path)
        # Symlinked subdir traversal refused when destination resolves outside base.
        outside = self.root.parent / (self.root.name + "_outside")
        outside.mkdir(parents=True, exist_ok=True)
        link_dir = base / "linked"
        try:
            os.symlink(str(outside), str(link_dir), target_is_directory=True)
            p4 = templates.plan_output(base_dir=base, template="linked/{标题}", fields={"标题": "x"}, ext="mp4")
            self.assertFalse(p4.ok)
        except OSError:
            pass  # symlink privilege unavailable in some Windows accounts


if __name__ == "__main__":
    unittest.main()


class SchemaUpgradeTests(SmartBase):
    def test_v1_to_current_schema_migration_preserves_rows_and_adds_indexes(self):
        db_file = self.root / "v1_smart.sqlite3"
        # Create a minimal v1 schema database with data and user_version=1, then open via SmartLibraryStore.
        c = sqlite3.connect(str(db_file))
        c.execute("""CREATE TABLE works (
            work_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, work_key TEXT NOT NULL,
            account_scope TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT '', collection_id TEXT NOT NULL DEFAULT '',
            collection_title TEXT NOT NULL DEFAULT '', cover_ref TEXT NOT NULL DEFAULT '',
            cover_local TEXT NOT NULL DEFAULT '', content_type TEXT NOT NULL DEFAULT 'file',
            created_at REAL NOT NULL, updated_at REAL NOT NULL, known_total INTEGER,
            favorite INTEGER NOT NULL DEFAULT 0, following INTEGER NOT NULL DEFAULT 0,
            archived INTEGER NOT NULL DEFAULT 0, subscription_id TEXT NOT NULL DEFAULT '',
            status_text TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
            direction TEXT NOT NULL DEFAULT '', extra_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE(source_id, account_scope, work_key))""")
        # Use current SCHEMA_SQL for remaining tables but set user_version=1 to exercise ALTER branches.
        c.close()
        from link_downloader.smartlib.store import SCHEMA_SQL, SmartLibraryStore
        c = sqlite3.connect(str(db_file))
        try:
            for sql in SCHEMA_SQL:
                head = sql.lstrip().upper()
                if head.startswith("CREATE TRIGGER") or "VIRTUAL TABLE" in head:
                    continue  # a real v1 database did not contain v2-v4 triggers or FTS tables
                try:
                    c.execute(sql)
                except sqlite3.OperationalError:
                    pass
            f = make_file(self.root / "v1.mp4", b"v1data")
            c.execute("INSERT OR REPLACE INTO works(work_id,source_id,work_key,title,created_at,updated_at) VALUES('w1','bilibili','BK1','旧作',1,1)")
            cols = [r[1] for r in c.execute("PRAGMA table_info(resources)")]
            base_vals = {"resource_id": "r-v1", "work_id": "w1", "source_id": "bilibili", "item_key": "main",
                         "content_type": "video", "title": "v1资源", "created_at": 1, "updated_at": 1}
            use_cols = [k for k in base_vals if k in cols]
            c.execute(f"INSERT OR REPLACE INTO resources({','.join(use_cols)}) VALUES({','.join('?'*len(use_cols))})", tuple(base_vals[k] for k in use_cols))
            c.execute("INSERT INTO artifacts(artifact_id,resource_id,variant_key,locator,file_state,integrity,published,verified) VALUES('a-v1','r-v1','v',?,'ok','verified',1,1)", (str(f),))
            c.execute("PRAGMA user_version = 1")
            c.commit()
        finally:
            c.close()
        st = SmartLibraryStore(db_file)
        try:
            ver = st.conn.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, 4)
            r = st.get_resource("r-v1")
            self.assertIsNotNone(r)
            self.assertEqual(r.title, "v1资源")
            self.assertEqual(r.summary_state(), "ok")
            # Trigger counters populated by migration
            self.assertEqual(st.group_by("work")[0], 1)
            # Search FTS works after rebuild
            n, found = st.query(ResourceQuery(query="v1资源", limit=10))
            self.assertEqual(n, 1)
            # Deleting does NOT raise SQL logic error with standalone FTS
            st.remove_from_library(["r-v1"])
            self.assertIsNone(st.get_resource("r-v1"))
            self.assertTrue(f.exists())
        finally:
            st.close()


class R02StoreAndOrganizerTests(SmartBase):
    def test_recheck_files_stores_size_not_mtime_in_stamp_size(self):
        s = self.open_store()
        payload = b"hello-recheck-size-check!"
        f = make_file(self.root / "recheck.mp4", payload)
        ident = resource_identity(source_id="local", work_key="rc-1", content_type="video", title="RC1")
        rid, aid, _ = ingest.Ingester(s).ingest_artifact_record(ident=ident, path=str(f))
        stats = s.recheck_files([rid])
        self.assertEqual(stats.get("ok"), 1)
        row = s.conn.execute("SELECT size, stamp_size, stamp_mtime_ns FROM artifacts WHERE artifact_id=?", (aid,)).fetchone()
        self.assertEqual(row["size"], len(payload))
        self.assertEqual(row["stamp_size"], len(payload))
        self.assertEqual(row["stamp_mtime_ns"], f.stat().st_mtime_ns)

    def test_prune_event_log_bounds_age_and_count(self):
        from link_downloader.smartlib.store import SmartLibraryStore
        now = 1_000_000.0
        s = SmartLibraryStore(self.root / "prune.sqlite3", clock=lambda: now)
        self.stores.append(s)
        with s.tx() as db:
            # 3 old events + 120 recent events
            for i in range(3):
                db.execute("INSERT INTO event_log(event_type,entity_id,created_at,payload_json) VALUES('t','e',?,'{}')",
                           (now - 40 * 86400,))
            for i in range(120):
                db.execute("INSERT INTO event_log(event_type,entity_id,created_at,payload_json) VALUES('t',?,?,'{}')",
                           (f"e{i}", now - i))
        removed = s.prune_event_log(keep_days=30, keep_max=100)
        self.assertEqual(removed, 23)
        remaining = s.conn.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        self.assertEqual(remaining, 100)

    def test_recheck_files_optimistic_lock_skips_concurrent_relocate(self):
        from unittest import mock
        from link_downloader.smartlib import store as store_mod
        s = self.open_store()
        f1 = make_file(self.root / "old.mp4", b"old-bytes-123")
        f2 = make_file(self.root / "relocated.mp4", b"old-bytes-123")
        ident = resource_identity(source_id="local", work_key="rc-lock", content_type="video", title="RCLock")
        rid, aid, _ = ingest.Ingester(s).ingest_artifact_record(ident=ident, path=str(f1))
        orig_inspect = store_mod.fs.inspect_artifact

        def racing_inspect(art, **kw):
            # Simulate concurrent relocate while disk I/O runs outside lock.
            s.relocate_artifact(aid, str(f2), verified=True)
            return orig_inspect(art, **kw)

        with mock.patch.object(store_mod.fs, "inspect_artifact", side_effect=racing_inspect):
            stats = s.recheck_files([rid])
        # Stale check result must be skipped, preserving relocated locator.
        self.assertEqual(stats, {})
        self.assertEqual(s.get_artifact(aid)["locator"], str(f2))

    def test_reconcile_incomplete_runs_handles_bad_shape_and_relative_paths(self):
        s = self.open_store()
        plan = {"items": ["not-a-dict", {"artifactId": "arel", "resourceId": "r", "src": "rel/a.mp4", "target": "rel/b.mp4"}]}
        with s.tx() as db:
            db.execute("INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('org_list',1,'running','[]','{}')")
            db.execute("INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('org_rel',2,'running',?,'{}')",
                       (json.dumps(plan),))
        report = organizer.reconcile_incomplete_runs(s)
        by_run = {r["runId"]: r for r in report["runs"]}
        self.assertEqual(by_run["org_list"]["status"], "corrupt_journal")
        self.assertEqual(by_run["org_rel"]["items"][0]["state"], "invalid_path_review")
        # Already-undone or running runs must be refused by undo_organize.
        with s.tx() as db:
            db.execute("INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('org_run',3,'running','{}','{}')")
        self.assertFalse(organizer.undo_organize(s, "org_run", confirmed=True)["ok"])

    def test_reconcile_incomplete_runs_is_truthful_and_non_destructive(self):
        s = self.open_store()
        src_only = make_file(self.root / "s1.mp4", b"aaa")
        dst_only = make_file(self.root / "d2.mp4", b"bbb")
        both_src = make_file(self.root / "s3.mp4", b"ccc")
        both_dst = make_file(self.root / "d3.mp4", b"ddd")
        plan = {"items": [
            {"artifactId": "a1", "resourceId": "r1", "src": str(src_only), "target": str(self.root / "missing1.mp4")},
            {"artifactId": "a2", "resourceId": "r2", "src": str(self.root / "missing2.mp4"), "target": str(dst_only)},
            {"artifactId": "a3", "resourceId": "r3", "src": str(both_src), "target": str(both_dst)},
            {"artifactId": "a4", "resourceId": "r4", "src": str(self.root / "none1.mp4"), "target": str(self.root / "none2.mp4")},
        ]}
        with s.tx() as db:
            db.execute("INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('org_crash',1,'running',?,'{}')",
                       (json.dumps(plan),))
            db.execute("INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('org_bad',2,'running','{bad','{}')")
        report = organizer.reconcile_incomplete_runs(s)
        self.assertEqual(report["count"], 2)
        by_run = {r["runId"]: r for r in report["runs"]}
        self.assertEqual(by_run["org_bad"]["status"], "corrupt_journal")
        states = {i["artifactId"]: i["state"] for i in by_run["org_crash"]["items"]}
        self.assertEqual(states, {
            "a1": "source_only",
            "a2": "target_only_review",
            "a3": "both_exist_review",
            "a4": "missing_review",
        })
        # Never deletes or overwrites any file.
        self.assertEqual(src_only.read_bytes(), b"aaa")
        self.assertEqual(dst_only.read_bytes(), b"bbb")
        self.assertEqual(both_src.read_bytes(), b"ccc")
        self.assertEqual(both_dst.read_bytes(), b"ddd")

    def test_w10_tx_commit_failure_rolls_back_and_subsequent_tx_succeeds(self):
        import sqlite3
        s = self.open_store("w10_tx_fault.sqlite3")
        deny_commit = [True]

        def authorizer(action, arg1, arg2, dbname, source):
            if deny_commit[0] and action == sqlite3.SQLITE_TRANSACTION and str(arg1).upper() == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        s.conn.set_authorizer(authorizer)
        with self.assertRaises(sqlite3.DatabaseError):
            with s.tx() as db:
                db.execute(
                    "INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('w10_fail',1,'running','{}','{}')"
                )
        # Transaction must be cleanly rolled back: no lingering open transaction, no partial row.
        self.assertFalse(s.conn.in_transaction)
        row = s.conn.execute("SELECT COUNT(*) FROM organize_runs WHERE run_id='w10_fail'").fetchone()[0]
        self.assertEqual(row, 0)

        # Revoke fault -> subsequent transaction succeeds without nested-transaction error!
        deny_commit[0] = False
        s.conn.set_authorizer(None)
        with s.tx() as db:
            db.execute(
                "INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('w10_ok',2,'done','{}','{}')"
            )
        self.assertFalse(s.conn.in_transaction)
        ok_row = s.conn.execute("SELECT COUNT(*) FROM organize_runs WHERE run_id='w10_ok'").fetchone()[0]
        self.assertEqual(ok_row, 1)

        # If BOTH COMMIT and ROLLBACK are denied, connection is safely isolated (closed & cleared)
        def deny_commit_and_rollback(action, arg1, arg2, dbname, source):
            if action == sqlite3.SQLITE_TRANSACTION and str(arg1).upper() in ("COMMIT", "ROLLBACK"):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        s.conn.set_authorizer(deny_commit_and_rollback)
        with self.assertRaises(sqlite3.DatabaseError):
            with s.tx() as db:
                db.execute(
                    "INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES('w10_iso',3,'running','{}','{}')"
                )
        self.assertIsNone(s._conn)
