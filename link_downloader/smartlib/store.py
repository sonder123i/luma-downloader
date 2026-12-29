"""SQLite storage for the unified resource library (S01).

Uses its own database file (default ``smart_library.sqlite3``) with WAL and
explicit BEGIN IMMEDIATE transactions. Never writes to ``history.sqlite3``.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from . import files as fs
from .identity import (
    clean_id,
    guess_content_type,
    make_variant_key,
    quality_rank,
    redact_text,
    resource_identity,
    scrub_mapping,
)
from .model import Artifact, Resource, ResourceQuery

SCHEMA_VERSION = 4

SCHEMA_SQL = (
    """CREATE TABLE IF NOT EXISTS works (
        work_id TEXT PRIMARY KEY,
        source_id TEXT NOT NULL,
        work_key TEXT NOT NULL,
        account_scope TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL DEFAULT '',
        author TEXT NOT NULL DEFAULT '',
        collection_id TEXT NOT NULL DEFAULT '',
        collection_title TEXT NOT NULL DEFAULT '',
        cover_ref TEXT NOT NULL DEFAULT '',
        cover_local TEXT NOT NULL DEFAULT '',
        content_type TEXT NOT NULL DEFAULT 'file',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        known_total INTEGER,
        favorite INTEGER NOT NULL DEFAULT 0,
        following INTEGER NOT NULL DEFAULT 0,
        archived INTEGER NOT NULL DEFAULT 0,
        subscription_id TEXT NOT NULL DEFAULT '',
        max_dl REAL NOT NULL DEFAULT 0,
        item_count INTEGER NOT NULL DEFAULT 0,
        ok_count INTEGER NOT NULL DEFAULT 0,
        status_text TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT '',
        direction TEXT NOT NULL DEFAULT '',
        extra_json TEXT NOT NULL DEFAULT '{}',
        UNIQUE(source_id, account_scope, work_key)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_works_source ON works(source_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_works_author ON works(author)",
    """CREATE TABLE IF NOT EXISTS resources (
        resource_id TEXT PRIMARY KEY,
        work_id TEXT NOT NULL REFERENCES works(work_id) ON DELETE CASCADE,
        source_id TEXT NOT NULL,
        source_resource_id TEXT NOT NULL DEFAULT '',
        item_key TEXT NOT NULL DEFAULT 'main',
        account_scope TEXT NOT NULL DEFAULT '',
        content_type TEXT NOT NULL DEFAULT 'file',
        title TEXT NOT NULL DEFAULT '',
        work_title TEXT NOT NULL DEFAULT '',
        author TEXT NOT NULL DEFAULT '',
        collection_id TEXT NOT NULL DEFAULT '',
        collection_title TEXT NOT NULL DEFAULT '',
        chapter_title TEXT NOT NULL DEFAULT '',
        chapter_no TEXT NOT NULL DEFAULT '',
        episode_no INTEGER,
        ordinal INTEGER NOT NULL DEFAULT 0,
        language TEXT NOT NULL DEFAULT '',
        cover_ref TEXT NOT NULL DEFAULT '',
        source_url TEXT NOT NULL DEFAULT '',
        cover_local TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        downloaded_at REAL NOT NULL DEFAULT 0,
        last_opened_at REAL NOT NULL DEFAULT 0,
        pub_count INTEGER NOT NULL DEFAULT 0,
        total_size INTEGER NOT NULL DEFAULT 0,
        issue_count INTEGER NOT NULL DEFAULT 0,
        favorite INTEGER NOT NULL DEFAULT 0,
        following INTEGER NOT NULL DEFAULT 0,
        archived INTEGER NOT NULL DEFAULT 0,
        subscription_id TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        missing_attachments INTEGER NOT NULL DEFAULT 0,
        extra_json TEXT NOT NULL DEFAULT '{}',
        UNIQUE(work_id, item_key, content_type)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_res_work ON resources(work_id, ordinal, item_key)",
    "CREATE INDEX IF NOT EXISTS idx_res_updated ON resources(updated_at DESC, resource_id)",
    "CREATE INDEX IF NOT EXISTS idx_res_dl ON resources(downloaded_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_res_opened ON resources(last_opened_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_res_type ON resources(content_type, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_res_source ON resources(source_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_res_author ON resources(author)",
    "CREATE INDEX IF NOT EXISTS idx_res_sub ON resources(subscription_id)",
    """CREATE TABLE IF NOT EXISTS artifacts (
        artifact_id TEXT PRIMARY KEY,
        resource_id TEXT NOT NULL REFERENCES resources(resource_id) ON DELETE CASCADE,
        variant_key TEXT NOT NULL,
        locator TEXT NOT NULL UNIQUE,
        locator_type TEXT NOT NULL DEFAULT 'path',
        format_name TEXT NOT NULL DEFAULT '',
        mime_type TEXT NOT NULL DEFAULT '',
        quality TEXT NOT NULL DEFAULT '',
        quality_rank INTEGER NOT NULL DEFAULT 0,
        codec TEXT NOT NULL DEFAULT '',
        audio_mode TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT '',
        size INTEGER,
        sha256 TEXT NOT NULL DEFAULT '',
        stamp_size INTEGER,
        stamp_mtime_ns INTEGER,
        file_id TEXT NOT NULL DEFAULT '',
        file_state TEXT NOT NULL DEFAULT 'unchecked',
        integrity TEXT NOT NULL DEFAULT 'unknown',
        verified INTEGER NOT NULL DEFAULT 0,
        published INTEGER NOT NULL DEFAULT 1,
        ownership_ok INTEGER NOT NULL DEFAULT 1,
        last_checked REAL NOT NULL DEFAULT 0,
        completed_at REAL NOT NULL DEFAULT 0,
        source_task_id TEXT NOT NULL DEFAULT '',
        source_kind TEXT NOT NULL DEFAULT '',
        receipt_id TEXT NOT NULL DEFAULT '',
        rel_dir TEXT NOT NULL DEFAULT '',
        is_primary INTEGER NOT NULL DEFAULT 1
    )""",
    "CREATE INDEX IF NOT EXISTS idx_art_res ON artifacts(resource_id, file_state, quality_rank DESC)",
    "CREATE INDEX IF NOT EXISTS idx_art_task ON artifacts(source_kind, source_task_id)",
    "CREATE INDEX IF NOT EXISTS idx_art_sha ON artifacts(sha256) WHERE sha256 != ''",
    "CREATE INDEX IF NOT EXISTS idx_art_state ON artifacts(file_state)",
    """CREATE TABLE IF NOT EXISTS attachments (
        attachment_id TEXT PRIMARY KEY,
        resource_id TEXT NOT NULL REFERENCES resources(resource_id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        label TEXT NOT NULL DEFAULT '',
        locator TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT '',
        size INTEGER,
        sha256 TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'unchecked',
        verified INTEGER NOT NULL DEFAULT 0,
        UNIQUE(resource_id, kind, label, locator)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_att_res ON attachments(resource_id)",
    """CREATE TABLE IF NOT EXISTS tags (
        resource_id TEXT NOT NULL REFERENCES resources(resource_id) ON DELETE CASCADE,
        tag TEXT NOT NULL,
        PRIMARY KEY(resource_id, tag)
    ) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS idx_tags_tag ON tags(tag, resource_id)",
    """CREATE TABLE IF NOT EXISTS task_links (
        task_id TEXT NOT NULL,
        resource_id TEXT NOT NULL REFERENCES resources(resource_id) ON DELETE CASCADE,
        source_kind TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL DEFAULT 'download',
        created_at REAL NOT NULL,
        PRIMARY KEY(task_id, resource_id)
    ) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS idx_tasklinks_res ON task_links(resource_id)",
    """CREATE TABLE IF NOT EXISTS receipts (
        receipt_id TEXT PRIMARY KEY,
        resource_id TEXT NOT NULL REFERENCES resources(resource_id) ON DELETE CASCADE,
        artifact_id TEXT NOT NULL DEFAULT '',
        task_id TEXT NOT NULL DEFAULT '',
        source_id TEXT NOT NULL DEFAULT '',
        variant_key TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'download',
        status TEXT NOT NULL DEFAULT 'completed',
        created_at REAL NOT NULL,
        detail_json TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_receipts_res ON receipts(resource_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_receipts_task ON receipts(task_id)",
    """CREATE TABLE IF NOT EXISTS migrations (
        name TEXT PRIMARY KEY,
        cursor TEXT NOT NULL DEFAULT '',
        done INTEGER NOT NULL DEFAULT 0,
        runs INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL,
        stats_json TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS organize_runs (
        run_id TEXT PRIMARY KEY,
        created_at REAL NOT NULL,
        status TEXT NOT NULL,
        plan_json TEXT NOT NULL,
        result_json TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS event_log (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        event_type TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        payload_json TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_events_type ON event_log(event_type, seq DESC)",
    """CREATE TABLE IF NOT EXISTS processed_events (
        event_id TEXT PRIMARY KEY,
        processed_at REAL NOT NULL
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS queue_claims (
        claim_key TEXT PRIMARY KEY,
        task_id TEXT NOT NULL DEFAULT '',
        owner TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'reserved',
        resource_id TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_claims_resource ON queue_claims(resource_id)",
    """CREATE TABLE IF NOT EXISTS subscriptions_v2 (
        subscription_id TEXT PRIMARY KEY,
        url TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL DEFAULT 'video_feed',
        source_id TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL DEFAULT '',
        cover_ref TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 0,
        mode TEXT NOT NULL DEFAULT 'future_only',
        action_mode TEXT NOT NULL DEFAULT 'notify_only',
        interval_sec INTEGER NOT NULL DEFAULT 3600,
        wifi_only INTEGER NOT NULL DEFAULT 0,
        start_hour INTEGER NOT NULL DEFAULT 0,
        end_hour INTEGER NOT NULL DEFAULT 0,
        batch_limit INTEGER NOT NULL DEFAULT 3,
        daily_limit INTEGER NOT NULL DEFAULT 10,
        disk_min_bytes INTEGER NOT NULL DEFAULT 1073741824,
        preset_id TEXT NOT NULL DEFAULT '',
        directory TEXT NOT NULL DEFAULT '',
        template TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT 'ready',
        baseline_done INTEGER NOT NULL DEFAULT 0,
        seen_ids_json TEXT NOT NULL DEFAULT '[]',
        pending_ids_json TEXT NOT NULL DEFAULT '[]',
        pending_items_json TEXT NOT NULL DEFAULT '{}',
        last_checked REAL NOT NULL DEFAULT 0,
        next_due REAL NOT NULL DEFAULT 0,
        retry_at REAL NOT NULL DEFAULT 0,
        failures INTEGER NOT NULL DEFAULT 0,
        epoch INTEGER NOT NULL DEFAULT 0,
        fresh_count INTEGER NOT NULL DEFAULT 0,
        day INTEGER NOT NULL DEFAULT 0,
        used INTEGER NOT NULL DEFAULT 0,
        last_error TEXT NOT NULL DEFAULT '',
        comic_work_json TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS subscription_runs (
        run_id TEXT PRIMARY KEY,
        subscription_id TEXT NOT NULL,
        started_at REAL NOT NULL,
        finished_at REAL NOT NULL DEFAULT 0,
        outcome TEXT NOT NULL DEFAULT '',
        added_count INTEGER NOT NULL DEFAULT 0,
        queued_count INTEGER NOT NULL DEFAULT 0,
        detail_json TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_subruns_sub ON subscription_runs(subscription_id, started_at DESC)",
    """CREATE TABLE IF NOT EXISTS presets (
        preset_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        is_builtin INTEGER NOT NULL DEFAULT 0,
        content_type TEXT NOT NULL DEFAULT '*',
        source_id TEXT NOT NULL DEFAULT '',
        is_default INTEGER NOT NULL DEFAULT 0,
        params_json TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS automation_rules (
        rule_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0,
        position INTEGER NOT NULL DEFAULT 0,
        trigger_json TEXT NOT NULL DEFAULT '{}',
        conditions_json TEXT NOT NULL DEFAULT '[]',
        actions_json TEXT NOT NULL DEFAULT '[]',
        limits_json TEXT NOT NULL DEFAULT '{}',
        last_run_at REAL NOT NULL DEFAULT 0,
        last_outcome TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS rule_runs (
        run_id TEXT PRIMARY KEY,
        rule_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        started_at REAL NOT NULL,
        matched INTEGER NOT NULL DEFAULT 0,
        outcome TEXT NOT NULL DEFAULT '',
        detail_json TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_ruleruns_rule ON rule_runs(rule_id, started_at DESC)",
    """CREATE TABLE IF NOT EXISTS comic_catalogs (
        work_id TEXT PRIMARY KEY REFERENCES works(work_id) ON DELETE CASCADE,
        chapters_json TEXT NOT NULL DEFAULT '[]',
        fetched_at REAL NOT NULL DEFAULT 0,
        complete INTEGER NOT NULL DEFAULT 0,
        total_declared INTEGER,
        reading_progress_json TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS user_links (
        pair_key TEXT PRIMARY KEY,
        resource_id TEXT NOT NULL,
        confirmed_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS epub_volumes (
        volume_id TEXT PRIMARY KEY,
        work_id TEXT NOT NULL REFERENCES works(work_id) ON DELETE CASCADE,
        path TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL DEFAULT '',
        chapter_keys_json TEXT NOT NULL DEFAULT '[]',
        created_at REAL NOT NULL,
        verified INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'active',
        replaced_from TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE VIRTUAL TABLE IF NOT EXISTS resources_fts USING fts5(
        title, work_title, author, tokenize='trigram')""",
    """CREATE TRIGGER IF NOT EXISTS trg_res_fts_ai AFTER INSERT ON resources BEGIN
        INSERT INTO resources_fts(rowid,title,work_title,author) VALUES(NEW.rowid,NEW.title,NEW.work_title,NEW.author);
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_res_fts_ad AFTER DELETE ON resources BEGIN
        DELETE FROM resources_fts WHERE rowid=OLD.rowid;
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_res_fts_au AFTER UPDATE OF title,work_title,author ON resources BEGIN
        DELETE FROM resources_fts WHERE rowid=OLD.rowid;
        INSERT INTO resources_fts(rowid,title,work_title,author) VALUES(NEW.rowid,NEW.title,NEW.work_title,NEW.author);
    END""",
    "CREATE INDEX IF NOT EXISTS idx_res_pub_updated ON resources(updated_at DESC, resource_id) WHERE pub_count > 0",
    "CREATE INDEX IF NOT EXISTS idx_res_issues ON resources(updated_at DESC) WHERE issue_count > 0",
    """CREATE TRIGGER IF NOT EXISTS trg_art_issue_ai AFTER INSERT ON artifacts BEGIN
        UPDATE resources AS rs SET issue_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=NEW.resource_id AND (a.file_state NOT IN ('ok','moved','unchecked') OR a.integrity IN ('checksum_mismatch','corrupt') OR a.ownership_ok=0)) WHERE rs.resource_id=NEW.resource_id;
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_art_issue_au AFTER UPDATE OF file_state, integrity, ownership_ok, published ON artifacts BEGIN
        UPDATE resources AS rs SET issue_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=NEW.resource_id AND (a.file_state NOT IN ('ok','moved','unchecked') OR a.integrity IN ('checksum_mismatch','corrupt') OR a.ownership_ok=0)) WHERE rs.resource_id=NEW.resource_id;
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_art_issue_ad AFTER DELETE ON artifacts BEGIN
        UPDATE resources AS rs SET issue_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=OLD.resource_id AND (a.file_state NOT IN ('ok','moved','unchecked') OR a.integrity IN ('checksum_mismatch','corrupt') OR a.ownership_ok=0)) WHERE rs.resource_id=OLD.resource_id;
    END""",
    "CREATE INDEX IF NOT EXISTS idx_res_pub_size_desc ON resources(total_size DESC, resource_id) WHERE pub_count > 0",
    "CREATE INDEX IF NOT EXISTS idx_res_pub_size_asc ON resources(total_size ASC, resource_id) WHERE pub_count > 0",
    "CREATE INDEX IF NOT EXISTS idx_res_pub_dl ON resources(downloaded_at DESC) WHERE pub_count > 0",
    "CREATE INDEX IF NOT EXISTS idx_res_pub_opened ON resources(last_opened_at DESC) WHERE pub_count > 0 AND last_opened_at > 0",
    "CREATE INDEX IF NOT EXISTS idx_works_maxdl ON works(max_dl DESC, work_id)",
    """CREATE TRIGGER IF NOT EXISTS trg_works_okcount_ai AFTER INSERT ON artifacts BEGIN
        UPDATE works AS w SET ok_count=(SELECT COUNT(DISTINCT a.resource_id) FROM resources r CROSS JOIN artifacts a ON a.resource_id=r.resource_id WHERE r.work_id=w.work_id AND a.file_state IN ('ok','moved') AND a.published=1) WHERE w.work_id=(SELECT r0.work_id FROM resources r0 WHERE r0.resource_id=NEW.resource_id);
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_works_okcount_au AFTER UPDATE OF file_state, published ON artifacts BEGIN
        UPDATE works AS w SET ok_count=(SELECT COUNT(DISTINCT a.resource_id) FROM resources r CROSS JOIN artifacts a ON a.resource_id=r.resource_id WHERE r.work_id=w.work_id AND a.file_state IN ('ok','moved') AND a.published=1) WHERE w.work_id=(SELECT r0.work_id FROM resources r0 WHERE r0.resource_id=NEW.resource_id);
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_works_okcount_ad AFTER DELETE ON artifacts BEGIN
        UPDATE works AS w SET ok_count=(SELECT COUNT(DISTINCT a.resource_id) FROM artifacts a JOIN resources r ON r.resource_id=a.resource_id WHERE r.resource_id=OLD.resource_id AND a.file_state IN ('ok','moved') AND a.published=1) WHERE w.work_id=(SELECT r0.work_id FROM resources r0 WHERE r0.resource_id=OLD.resource_id);
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_art_pub_ai AFTER INSERT ON artifacts BEGIN
        UPDATE resources AS rs SET pub_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=NEW.resource_id AND a.published=1),
            total_size=(SELECT COALESCE(SUM(a.size),0) FROM artifacts a WHERE a.resource_id=NEW.resource_id AND a.published=1)
        WHERE rs.resource_id=NEW.resource_id;
        UPDATE works AS w SET item_count=(SELECT COUNT(*) FROM resources r1 WHERE r1.work_id=w.work_id),
            max_dl=MAX(max_dl, NEW.completed_at) WHERE w.work_id=(SELECT r0.work_id FROM resources r0 WHERE r0.resource_id=NEW.resource_id);
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_art_pub_au AFTER UPDATE OF published, size, file_state, locator ON artifacts BEGIN
        UPDATE resources AS rs SET pub_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=NEW.resource_id AND a.published=1),
            total_size=(SELECT COALESCE(SUM(a.size),0) FROM artifacts a WHERE a.resource_id=NEW.resource_id AND a.published=1)
        WHERE rs.resource_id=NEW.resource_id;
        UPDATE works AS w SET max_dl=MAX(max_dl, NEW.completed_at) WHERE w.work_id=(SELECT r0.work_id FROM resources r0 WHERE r0.resource_id=NEW.resource_id);
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_art_pub_ad AFTER DELETE ON artifacts BEGIN
        UPDATE resources AS rs SET pub_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=OLD.resource_id AND a.published=1),
            total_size=(SELECT COALESCE(SUM(a.size),0) FROM artifacts a WHERE a.resource_id=OLD.resource_id AND a.published=1)
        WHERE rs.resource_id=OLD.resource_id;
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_res_work_ai AFTER INSERT ON resources BEGIN
        UPDATE works AS w SET item_count=item_count+1, max_dl=MAX(max_dl, NEW.downloaded_at) WHERE w.work_id=NEW.work_id;
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_res_work_ad AFTER DELETE ON resources BEGIN
        UPDATE works AS w SET item_count=MAX(0, item_count-1) WHERE w.work_id=OLD.work_id;
    END""",
)

_TEMP_SUFFIXES = {".part", ".tmp", ".download", ".crdownload", ".!ut", ".partial", ".link-resume", ".link-dash"}


def is_temporary_file(path: str) -> bool:
    name = Path(path).name.lower()
    suffix = Path(name).suffix.lower()
    if suffix in _TEMP_SUFFIXES or name.endswith((".part", ".tmp", ".partial")):
        return True
    return name.startswith((".link-resume-", ".link-dash-", "link-")) and name.endswith(".part")


class SmartLibraryStore:
    """Thread-safe-by-connection owner store (open one per thread/process)."""

    def __init__(self, db_path: str | Path, *, clock=time.time) -> None:
        self.db_path = Path(db_path)
        self.clock = clock
        self._conn: sqlite3.Connection | None = None
        self.lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._open()

    def _open(self) -> None:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=15, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            conn.close()
            raise RuntimeError(f"smart library schema {version} newer than {SCHEMA_VERSION}")
        if version < SCHEMA_VERSION:
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Step 1: create base tables (non-trigger/index/virtual statements).
                for sql in SCHEMA_SQL:
                    head = sql.lstrip().upper()
                    if head.startswith("CREATE TABLE") and "VIRTUAL TABLE" not in head:
                        conn.execute(sql)
                # Step 2: ensure every derived/added column exists BEFORE any trigger references it.
                self._ensure_added_columns(conn)
                # Step 3: drop stale triggers and recreate all indexes/triggers/FTS from current schema.
                for (trig_name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
                    conn.execute(f'DROP TRIGGER IF EXISTS "{trig_name}"')
                fts_row = conn.execute("SELECT sql FROM sqlite_master WHERE name='resources_fts'").fetchone()
                if fts_row and "content=" in (fts_row[0] or "").lower().replace(" ", ""):
                    conn.execute("DROP TABLE IF EXISTS resources_fts")
                for sql in SCHEMA_SQL:
                    conn.execute(sql)
                # Step 4: backfill derived counters and rebuild standalone FTS from scratch.
                self._backfill_derived(conn)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    with contextlib.suppress(sqlite3.Error):
                        conn.execute("ROLLBACK")
                conn.close()
                raise
        else:
            for sql in SCHEMA_SQL:
                conn.execute(sql)
            self._ensure_added_columns(conn)
            for sql in SCHEMA_SQL:
                conn.execute(sql)
        self._conn = conn

    @staticmethod
    def _ensure_added_columns(conn) -> None:
        rcols = {r[1] for r in conn.execute("PRAGMA table_info(resources)")}
        wcols = {r[1] for r in conn.execute("PRAGMA table_info(works)")}
        for col in ("pub_count", "total_size", "issue_count"):
            if col not in rcols:
                conn.execute(f"ALTER TABLE resources ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
        for col in ("max_dl", "item_count", "ok_count"):
            if col not in wcols:
                ctype = "REAL NOT NULL DEFAULT 0" if col == "max_dl" else "INTEGER NOT NULL DEFAULT 0"
                conn.execute(f"ALTER TABLE works ADD COLUMN {col} {ctype}")
        subcols = {r[1] for r in conn.execute("PRAGMA table_info(subscriptions_v2)")}
        if subcols and "epoch" not in subcols:
            conn.execute("ALTER TABLE subscriptions_v2 ADD COLUMN epoch INTEGER NOT NULL DEFAULT 0")

    @staticmethod
    def _backfill_derived(conn) -> None:
        conn.execute("""UPDATE resources AS rs SET
            pub_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=rs.resource_id AND a.published=1),
            total_size=(SELECT COALESCE(SUM(a.size),0) FROM artifacts a WHERE a.resource_id=rs.resource_id AND a.published=1),
            issue_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=rs.resource_id AND (a.file_state NOT IN ('ok','moved','unchecked') OR a.integrity IN ('checksum_mismatch','corrupt') OR a.ownership_ok=0))""")
        conn.execute("""UPDATE works AS w SET
            item_count=(SELECT COUNT(*) FROM resources r WHERE r.work_id=w.work_id),
            max_dl=COALESCE((SELECT MAX(r.downloaded_at) FROM resources r WHERE r.work_id=w.work_id), w.updated_at),
            ok_count=(SELECT COUNT(DISTINCT a.resource_id) FROM resources r CROSS JOIN artifacts a ON a.resource_id=r.resource_id WHERE r.work_id=w.work_id AND a.file_state IN ('ok','moved') AND a.published=1)""")
        # Standalone FTS table: rebuild contents directly (rowids match resources).
        conn.execute("DELETE FROM resources_fts")
        conn.execute("INSERT INTO resources_fts(rowid,title,work_title,author) SELECT rowid,title,work_title,author FROM resources")

    @staticmethod
    def _migrate_v2_to_v3(conn) -> None:
        rcols = {r[1] for r in conn.execute("PRAGMA table_info(resources)")}
        if "issue_count" not in rcols:
            conn.execute("ALTER TABLE resources ADD COLUMN issue_count INTEGER NOT NULL DEFAULT 0")
            conn.execute("""UPDATE resources SET issue_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=resources.resource_id AND (a.file_state NOT IN ('ok','moved','unchecked') OR a.integrity IN ('checksum_mismatch','corrupt') OR a.ownership_ok=0))""")

    @staticmethod
    def _migrate_v1_to_v2(conn) -> None:
        res_cols = {r[1] for r in conn.execute("PRAGMA table_info(resources)")}
        w_cols = {r[1] for r in conn.execute("PRAGMA table_info(works)")}
        if "pub_count" not in res_cols:
            conn.execute("ALTER TABLE resources ADD COLUMN pub_count INTEGER NOT NULL DEFAULT 0")
        if "total_size" not in res_cols:
            conn.execute("ALTER TABLE resources ADD COLUMN total_size INTEGER NOT NULL DEFAULT 0")
        if "max_dl" not in w_cols:
            conn.execute("ALTER TABLE works ADD COLUMN max_dl REAL NOT NULL DEFAULT 0")
        if "item_count" not in w_cols:
            conn.execute("ALTER TABLE works ADD COLUMN item_count INTEGER NOT NULL DEFAULT 0")
        if "ok_count" not in w_cols:
            conn.execute("ALTER TABLE works ADD COLUMN ok_count INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE works AS w SET ok_count=(SELECT COUNT(DISTINCT a.resource_id) FROM resources r CROSS JOIN artifacts a ON a.resource_id=r.resource_id WHERE r.work_id=w.work_id AND a.file_state IN ('ok','moved') AND a.published=1)")
        conn.execute("""UPDATE resources SET
            pub_count=(SELECT COUNT(*) FROM artifacts WHERE resource_id=resources.resource_id AND published=1),
            total_size=(SELECT COALESCE(SUM(size),0) FROM artifacts WHERE resource_id=resources.resource_id AND published=1)""")
        conn.execute("""UPDATE works AS w SET item_count=(SELECT COUNT(*) FROM resources r WHERE r.work_id=w.work_id), max_dl=COALESCE((SELECT MAX(downloaded_at) FROM resources r WHERE r.work_id=w.work_id), w.updated_at)""")
        conn.execute("INSERT INTO resources_fts(resources_fts) VALUES('rebuild')")

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("store closed")
        return self._conn

    def close(self) -> None:
        with self.lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def backup_to(self, target: Path) -> Path:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            dst = sqlite3.connect(str(target))
            try:
                self.conn.backup(dst)
            finally:
                dst.close()
        return target

    def _isolate_broken_connection(self) -> None:
        conn = self._conn
        self._conn = None
        if conn is not None:
            with contextlib.suppress(sqlite3.Error):
                conn.close()

    @contextlib.contextmanager
    def tx(self):
        # Re-entrant lock serializes concurrent UI + worker access to the shared
        # SQLite connection and prevents interleaved BEGIN IMMEDIATE statements.
        with self.lock:
            conn = self.conn
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        self._isolate_broken_connection()
                    else:
                        if conn.in_transaction:
                            self._isolate_broken_connection()
                raise

    # ------------------------------------------------------------------
    # Writes: works, resources, artifacts, receipts
    # ------------------------------------------------------------------
    def upsert_resource(self, ident: dict, *, connection: sqlite3.Connection | None = None,
                        downloaded_at: float = 0.0, update_title: bool = True) -> str:
        now = self.clock()
        work_id = ident["workId"]
        rid = ident["resourceId"]

        def _write(db):
            wrow = db.execute("SELECT title,author,created_at,favorite,following,archived,cover_ref FROM works WHERE work_id=?",
                              (work_id,)).fetchone()
            if wrow is None:
                db.execute(
                    """INSERT INTO works(work_id,source_id,work_key,account_scope,title,author,collection_id,
                       collection_title,cover_ref,cover_local,content_type,created_at,updated_at,subscription_id,
                       language,extra_json)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (work_id, ident["sourceId"], ident["workKey"], ident["accountScope"],
                     ident["workTitle"] or ident["title"], ident["author"], ident["collectionId"],
                     ident["collectionTitle"], ident["coverRef"], ident.get("coverLocal", ""), ident["contentType"],
                     now, now, ident.get("subscriptionId", ""), ident["language"],
                     json.dumps(ident.get("extra", {}), ensure_ascii=False)),
                )
            else:
                title = (ident["workTitle"] or ident["title"]) if update_title else wrow["title"]
                db.execute(
                    """UPDATE works AS w SET title=COALESCE(NULLIF(?,''),title),
                       author=COALESCE(NULLIF(?,''),author),
                       collection_title=COALESCE(NULLIF(?,''),collection_title),
                       cover_ref=COALESCE(NULLIF(?,''),cover_ref),
                       updated_at=MAX(updated_at,?) WHERE work_id=?""",
                    (title if update_title else "", ident["author"], ident["collectionTitle"],
                     ident["coverRef"], now, work_id),
                )
            extra = ident.get("extra") or {}
            source_res_id = str(extra.get("comicChapterId") or ident["workKey"])[:200]
            old = db.execute("SELECT resource_id,created_at,extra_json,downloaded_at FROM resources WHERE work_id=? AND item_key=? AND content_type=?",
                             (work_id, ident["itemKey"], ident["contentType"])).fetchone()
            merged_extra = dict(extra)
            if old is not None:
                # Deterministic resource_id may differ only if legacy identity lacked account scope;
                # key by (work_id, item_key, content_type) uniqueness and keep original resource_id.
                try:
                    prev_extra = json.loads(old["extra_json"] or "{}")
                    prev_extra.update(merged_extra)
                    merged_extra = prev_extra
                except (ValueError, TypeError):
                    pass
                rid_actual = old["resource_id"]
                created_at = old["created_at"]
                db.execute(
                    """UPDATE resources SET title=CASE WHEN ? THEN COALESCE(NULLIF(?,''),title) ELSE title END,
                       work_title=COALESCE(NULLIF(?,''),work_title), author=COALESCE(NULLIF(?,''),author),
                       chapter_title=COALESCE(NULLIF(?,''),chapter_title), chapter_no=COALESCE(NULLIF(?,''),chapter_no),
                       episode_no=COALESCE(?,episode_no), ordinal=CASE WHEN ?>0 THEN ? ELSE ordinal END,
                       language=COALESCE(NULLIF(?,''),language), cover_ref=COALESCE(NULLIF(?,''),cover_ref),
                       source_url=COALESCE(NULLIF(?,''),source_url), subscription_id=COALESCE(NULLIF(?,''),subscription_id),
                       downloaded_at=MAX(downloaded_at,?), updated_at=?, extra_json=? WHERE resource_id=?""",
                    (1 if update_title else 0, ident["title"], ident["workTitle"], ident["author"],
                     ident["chapterTitle"], ident["chapterNo"], ident["episodeNo"],
                     ident["ordinal"] or 0, ident["ordinal"] or 0, ident["language"], ident["coverRef"],
                     ident["sourceUrl"], ident.get("subscriptionId", ""), downloaded_at, now,
                     json.dumps(merged_extra, ensure_ascii=False)[:4000], rid_actual),
                )
            else:
                rid_actual = rid
                created_at = now
                db.execute(
                    """INSERT INTO resources(resource_id,work_id,source_id,source_resource_id,item_key,account_scope,
                       content_type,title,work_title,author,collection_id,collection_title,chapter_title,chapter_no,
                       episode_no,ordinal,language,cover_ref,source_url,created_at,updated_at,downloaded_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (rid_actual, work_id, ident["sourceId"], source_res_id, ident["itemKey"], ident["accountScope"],
                     ident["contentType"], ident["title"], ident["workTitle"], ident["author"], ident["collectionId"],
                     ident["collectionTitle"], ident["chapterTitle"], ident["chapterNo"], ident["episodeNo"],
                     ident["ordinal"] or 0, ident["language"], ident["coverRef"], ident["sourceUrl"],
                     created_at, now, downloaded_at),
                )
            return rid_actual

        if connection is not None:
            return _write(connection)
        with self.tx() as db:
            return _write(db)

    def upsert_artifact(self, resource_id: str, *, locator: str, artifact_id: str = "",
                        variant_key: str = "", format_name: str = "", quality: str | int | None = "",
                        quality_rk: int | None = None, codec: str = "", audio_mode: str = "",
                        language: str = "", sha256: str = "", verified: bool = True,
                        published: bool = True, ownership_ok: bool = True, integrity: str = "",
                        file_state: str = "", locator_type: str = "path", source_task_id: str = "",
                        source_kind: str = "", receipt_id: str = "", rel_dir: str = "",
                        is_primary: bool = True, check_file: bool = True, size: int | None = None,
                        connection: sqlite3.Connection | None = None) -> tuple[str, str]:
        """Insert or update a concrete artifact; returns (artifact_id, file_state)."""
        now = self.clock()
        fmt = (format_name or Path(locator.split("?")[0]).suffix.lstrip(".") or "").lower().lstrip(".")
        vkey = variant_key or make_variant_key(quality=quality, codec=codec, format_name=fmt,
                                               audio_mode=audio_mode, language=language)
        qr = quality_rank if quality_rk is not None else quality_rank(quality, codec, fmt)
        if locator_type == "path" and (not published or is_temporary_file(locator)):
            published = False
            file_state = "incomplete"
            integrity = "unverified"
            verified = False

        def _write(db):
            # Prefer existing artifact at same locator (file identity by location), else matching task.
            row = db.execute("SELECT * FROM artifacts WHERE locator=?", (locator,)).fetchone()
            if row is None and source_task_id:
                row = db.execute("SELECT * FROM artifacts WHERE source_kind=? AND source_task_id=? AND resource_id=? LIMIT 1",
                                 (source_kind, source_task_id, resource_id)).fetchone()
            if row is not None:
                aid = row["artifact_id"]
            else:
                aid = artifact_id or uuid.uuid5(uuid.NAMESPACE_OID, f"art:{resource_id}:{locator}:{vkey}").hex

            chk = None
            stamp_size = size
            stamp_mtime = None
            file_id = row["file_id"] if row else ""
            sha = sha256.lower() if sha256 else (row["sha256"] if row else "")
            if check_file and locator_type == "path" and published:
                chk = fs.inspect_artifact(Artifact(
                    artifact_id=aid, resource_id=resource_id, variant_key=vkey, locator=locator,
                    locator_type=locator_type, size=row["size"] if row else size,
                    sha256=sha, stamp_size=row["stamp_size"] if row else None,
                    stamp_mtime_ns=row["stamp_mtime_ns"] if row else None,
                    file_id=file_id, integrity=integrity or (row["integrity"] if row else "unknown"),
                    verified=verified or (bool(row["verified"]) if row else False),
                ))
                if not file_state:
                    file_state = chk.file_state
                if chk.file_id:
                    file_id = chk.file_id
                if chk.mtime_ns is not None:
                    stamp_mtime = chk.mtime_ns
                    stamp_size = chk.size
                elif chk.file_state in ("missing", "volume_offline", "dir_inaccessible", "permission_denied"):
                    # Never reset stored baseline stamp on transient unavailability.
                    stamp_mtime = row["stamp_mtime_ns"] if row else None
                    stamp_size = row["stamp_size"] if row else size
            elif not file_state:
                file_state = "ok" if (published and verified) else ("incomplete" if not published else "unchecked")

            if chk is not None and file_state in ("ok", "moved"):
                # Refresh baseline stamp after a healthy check or newly verified download.
                if chk.mtime_ns is not None:
                    stamp_mtime, stamp_size = chk.mtime_ns, chk.size
                if integrity:
                    pass
                elif verified:
                    integrity = "checksum_ok" if sha and chk.file_state != "hash_mismatch" else "verified"
                elif not integrity:
                    integrity = row["integrity"] if row and row["integrity"] != "unknown" else "unknown"
            if not integrity:
                integrity = (row["integrity"] if row and row["integrity"] != "unknown" else "unknown")
            if file_state in ("hash_mismatch", "suspect_corrupt"):
                integrity = "checksum_mismatch" if file_state == "hash_mismatch" else "corrupt"

            # Verify locator path consistency when not on disk: record honest state, never fake ok.
            dl_time = (row["completed_at"] if row and row["completed_at"] else now) if published else 0.0
            params = (aid, resource_id, vkey, locator, locator_type, fmt, guess_mime(fmt), str(quality or ""),
                      qr, codec, audio_mode, language, size if size is not None else (row["size"] if row else stamp_size),
                      sha, stamp_size, stamp_mtime, file_id, file_state, integrity,
                      1 if (verified or file_state == "ok") and file_state in ("ok", "moved", "content_changed") else 0,
                      1 if published else 0, 1 if ownership_ok else 0, now, dl_time,
                      source_task_id or (row["source_task_id"] if row else ""),
                      source_kind or (row["source_kind"] if row else ""),
                      receipt_id or (row["receipt_id"] if row else ""),
                      rel_dir, 1 if is_primary else 0)
            if row is None:
                db.execute(
                    f"""INSERT INTO artifacts({', '.join(Artifact.__dataclass_fields__.keys())})
                        VALUES({','.join('?' * len(Artifact.__dataclass_fields__))})""", params)
            else:
                db.execute(
                    f"""UPDATE artifacts SET {', '.join(k + '=?' for k in Artifact.__dataclass_fields__.keys() if k != 'artifact_id')}
                        WHERE artifact_id=?""", params[1:] + (aid,))
            # Update owning resource timestamps and aggregate attachment issues.
            db.execute("UPDATE resources SET updated_at=?, downloaded_at=MAX(downloaded_at, ?) WHERE resource_id=?",
                       (now, dl_time, resource_id))
            db.execute("UPDATE works AS w SET updated_at=MAX(updated_at,?) WHERE work_id=(SELECT work_id FROM resources WHERE resource_id=?)",
                       (now, resource_id))
            self._refresh_missing_attachments(db, resource_id)
            return aid, file_state

        if connection is not None:
            return _write(connection)
        with self.tx() as db:
            result = _write(db)
            self._emit(db, "resource.updated", resource_id, {"fileState": result[1]})
            return result

    def _refresh_missing_attachments(self, db, resource_id: str) -> None:
        row = db.execute("SELECT extra_json, missing_attachments FROM resources WHERE resource_id=?", (resource_id,)).fetchone()
        if row is not None and (row["missing_attachments"] or "expectedAttachments" in (row["extra_json"] or "")):
            # Recompute from attachments state and requested extra expected list.
            exp = db.execute("SELECT extra_json FROM resources WHERE resource_id=?", (resource_id,)).fetchone()
            expected = []
            try:
                expected = (json.loads(exp["extra_json"] or "{}").get("expectedAttachments") or []) if exp else []
            except (ValueError, TypeError):
                expected = []
            present = {r[0] for r in db.execute("SELECT kind FROM attachments WHERE resource_id=? AND state IN ('ok','moved')", (resource_id,))}
            missing = sum(1 for kind in expected if kind not in present)
            db.execute("UPDATE resources SET missing_attachments=? WHERE resource_id=?", (missing, resource_id))

    def set_expected_attachments(self, resource_id: str, kinds: list[str]) -> None:
        with self.tx() as db:
            row = db.execute("SELECT extra_json FROM resources WHERE resource_id=?", (resource_id,)).fetchone()
            extra = json.loads(row["extra_json"] or "{}") if row else {}
            extra["expectedAttachments"] = [k for k in kinds if k in ("cover", "subtitle", "danmaku", "nfo", "poster")]
            db.execute("UPDATE resources SET extra_json=? WHERE resource_id=?",
                       (json.dumps(extra, ensure_ascii=False), resource_id))
            self._refresh_missing_attachments(db, resource_id)

    def upsert_attachment(self, resource_id: str, *, kind: str, locator: str, label: str = "",
                          language: str = "", size: int | None = None, sha256: str = "") -> None:
        state = "ok"
        try:
            if locator_type_is_uri(locator):
                state = "ok"
            elif not Path(locator).is_file():
                state = "missing"
            else:
                st = Path(locator).stat()
                size = st.st_size if size is None else size
        except OSError:
            state = "dir_inaccessible"
        with self.tx() as db:
            aid = uuid.uuid5(uuid.NAMESPACE_OID, f"att:{resource_id}:{kind}:{label}:{locator}").hex
            db.execute(
                """INSERT INTO attachments(attachment_id,resource_id,kind,label,locator,language,size,sha256,state,verified)
                   VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(resource_id,kind,label,locator)
                   DO UPDATE SET size=excluded.size,state=excluded.state,verified=excluded.verified""",
                (aid, resource_id, kind, label, locator, language, size, sha256, state, 1 if state == "ok" else 0),
            )
            self._refresh_missing_attachments(db, resource_id)

    def link_task(self, task_id: str, resource_id: str, source_kind: str = "", role: str = "download") -> None:
        if not task_id:
            return
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO task_links(task_id,resource_id,source_kind,role,created_at) VALUES(?,?,?,?,?)",
                       (task_id, resource_id, source_kind, role, self.clock()))

    def add_receipt(self, *, resource_id: str, artifact_id: str = "", task_id: str = "",
                    source_id: str = "", variant_key: str = "", kind: str = "download",
                    status: str = "completed", receipt_id: str = "", detail: dict | None = None) -> str:
        rid = receipt_id or uuid.uuid5(uuid.NAMESPACE_OID, f"rcpt:{kind}:{task_id}:{resource_id}:{artifact_id}").hex
        with self.tx() as db:
            db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (rid, resource_id, artifact_id, task_id, source_id, variant_key, kind, status,
                        self.clock(), json.dumps(scrub_mapping(detail or {}), ensure_ascii=False)))
        return rid

    def _emit(self, db, event_type: str, entity_id: str, payload: dict) -> int:
        cur = db.execute("INSERT INTO event_log(event_type,entity_id,created_at,payload_json) VALUES(?,?,?,?)",
                         (event_type, entity_id, self.clock(), json.dumps(scrub_mapping(payload), ensure_ascii=False)))
        return int(cur.lastrowid)

    def emit_event(self, event_type: str, entity_id: str, payload: dict | None = None) -> int:
        with self.tx() as db:
            seq = self._emit(db, event_type, entity_id, payload or {})
        return seq

    def events_since(self, seq: int, *, limit: int = 200) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM event_log WHERE seq>? ORDER BY seq LIMIT ?", (seq, limit)).fetchall()
            return [{"seq": r["seq"], "type": r["event_type"], "entityId": r["entity_id"],
                     "createdAt": r["created_at"], "payload": json.loads(r["payload_json"] or "{}")} for r in rows]

    def prune_event_log(self, *, keep_days: int = 30, keep_max: int = 10000) -> int:
        """Bound event_log growth by age and row cap. Never touches resources or history."""
        cutoff = self.clock() - max(1, int(keep_days)) * 86400
        cap = max(100, int(keep_max))
        with self.tx() as db:
            removed = db.execute("DELETE FROM event_log WHERE created_at < ?", (cutoff,)).rowcount
            total = int(db.execute("SELECT COUNT(*) FROM event_log").fetchone()[0])
            if total > cap:
                overflow = total - cap
                removed += db.execute(
                    "DELETE FROM event_log WHERE seq IN (SELECT seq FROM event_log ORDER BY seq ASC LIMIT ?)",
                    (overflow,),
                ).rowcount
            return int(removed)

    def claim_event_id(self, event_id: str) -> bool:
        """Persistent dedup of automation/trigger event ids across restarts."""
        with self.tx() as db:
            cur = db.execute("INSERT OR IGNORE INTO processed_events VALUES(?,?)", (event_id, self.clock()))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Metadata edits: favorite, tags, remove from library (never disk delete)
    # ------------------------------------------------------------------
    def set_favorite(self, resource_ids: list[str], favorite: bool) -> int:
        with self.tx() as db:
            n = 0
            for rid in resource_ids[:5000]:
                cur = db.execute("UPDATE resources SET favorite=? WHERE resource_id=?", (1 if favorite else 0, rid))
                n += cur.rowcount
            return n

    def set_tags(self, resource_ids: list[str], add: list[str] = (), remove: list[str] = ()) -> int:
        clean_add = {t.strip()[:40] for t in add if isinstance(t, str) and t.strip() and len(t.strip()) <= 40}
        clean_rem = {t.strip()[:40] for t in remove if isinstance(t, str) and t.strip()}
        with self.tx() as db:
            for rid in resource_ids[:5000]:
                for t in clean_add:
                    db.execute("INSERT OR IGNORE INTO tags VALUES(?,?)", (rid, t))
                for t in clean_rem:
                    db.execute("DELETE FROM tags WHERE resource_id=? AND tag=?", (rid, t))
            return len(resource_ids)

    def touch_opened(self, resource_id: str) -> None:
        with self.tx() as db:
            db.execute("UPDATE resources SET last_opened_at=? WHERE resource_id=?", (self.clock(), resource_id))

    def remove_from_library(self, resource_ids: list[str], *, work_ids: list[str] | None = None) -> int:
        """Removes library records ONLY. Never touches files on disk or queue history."""
        removed = 0
        with self.tx() as db:
            for rid in list(resource_ids)[:5000]:
                row = db.execute("SELECT work_id FROM resources WHERE resource_id=?", (rid,)).fetchone()
                if not row:
                    continue
                db.execute("DELETE FROM resources WHERE resource_id=?", (rid,))
                db.execute("DELETE FROM works WHERE work_id=? AND NOT EXISTS(SELECT 1 FROM resources WHERE work_id=?)",
                           (row["work_id"], row["work_id"]))
                removed += 1
            for wid in list(work_ids or [])[:2000]:
                db.execute("DELETE FROM works WHERE work_id=? AND NOT EXISTS(SELECT 1 FROM resources WHERE work_id=?)",
                           (wid, wid))
        return removed

    def relocate_artifact(self, artifact_id: str, new_locator: str, *, verified: bool = True) -> dict:
        """Re-bind an artifact to a user-selected file after verification.

        The old path row is NOT deleted; we update in place so receipts stay valid,
        but only after checking the new file exists and is a regular file.
        """
        if not new_locator or not Path(new_locator).is_absolute():
            raise ValueError("new_locator must be absolute")
        with self.tx() as db:
            row = db.execute("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
            if row is None:
                raise ValueError("artifact not found")
            other = db.execute("SELECT artifact_id FROM artifacts WHERE locator=? AND artifact_id!=?", (new_locator, artifact_id)).fetchone()
            if other is not None:
                raise ValueError("目标路径已绑定到其他资源版本，未覆盖")
            # Verify size/hash when available (never blindly accept wrong file).
            old_size = row["size"]
            st = Path(new_locator).stat()
            if old_size and st.st_size != old_size and row["verified"]:
                raise ValueError(f"目标文件大小 ({st.st_size}) 与原成品 ({old_size}) 不符，未重新关联")
            file_id = f"{st.st_dev}:{st.st_ino}" if st.st_ino else ""
            db.execute(
                """UPDATE artifacts SET locator=?, file_state='ok', integrity=?, verified=?, stamp_size=?, stamp_mtime_ns=?,
                   file_id=?, last_checked=? WHERE artifact_id=?""",
                (new_locator, "verified" if verified else "unverified", 1 if verified else 0,
                 st.st_size, st.st_mtime_ns, file_id, self.clock(), artifact_id),
            )
        return self.get_artifact(artifact_id)

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def _row_to_artifact(self, r) -> Artifact:
        return Artifact(
            artifact_id=r["artifact_id"], resource_id=r["resource_id"], variant_key=r["variant_key"],
            locator=r["locator"], locator_type=r["locator_type"], format_name=r["format_name"],
            mime_type=r["mime_type"], quality=r["quality"], quality_rank=r["quality_rank"], codec=r["codec"],
            audio_mode=r["audio_mode"], language=r["language"], size=r["size"], sha256=r["sha256"],
            stamp_size=r["stamp_size"], stamp_mtime_ns=r["stamp_mtime_ns"], file_id=r["file_id"],
            file_state=r["file_state"], integrity=r["integrity"], verified=bool(r["verified"]),
            published=bool(r["published"]), ownership_ok=bool(r["ownership_ok"]), last_checked=r["last_checked"],
            completed_at=r["completed_at"], source_task_id=r["source_task_id"], source_kind=r["source_kind"],
            receipt_id=r["receipt_id"], rel_dir=r["rel_dir"], is_primary=bool(r["is_primary"]),
        )

    def get_artifact(self, artifact_id: str) -> dict:
        with self.lock:
            r = self.conn.execute("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
            if not r:
                raise KeyError(artifact_id)
            return self._row_to_artifact(r).to_dict()

    def get_artifacts(self, resource_ids: list[str]) -> dict[str, list[Artifact]]:
        with self.lock:
            if not resource_ids:
                return {}
            out: dict[str, list[Artifact]] = {}
            # Chunk to stay below SQLite variable limits.
            for i in range(0, len(resource_ids), 400):
                chunk = resource_ids[i:i + 400]
                ph = ",".join("?" * len(chunk))
                for r in self.conn.execute(f"SELECT * FROM artifacts WHERE resource_id IN ({ph}) ORDER BY quality_rank DESC, completed_at DESC", chunk):
                    out.setdefault(r["resource_id"], []).append(self._row_to_artifact(r))
            return out

    def _tags_map(self, resource_ids: list[str]) -> dict[str, list[str]]:
        with self.lock:
            out: dict[str, list[str]] = {}
            for i in range(0, len(resource_ids), 400):
                chunk = resource_ids[i:i + 400]
                ph = ",".join("?" * len(chunk))
                for r in self.conn.execute(f"SELECT resource_id,tag FROM tags WHERE resource_id IN ({ph}) ORDER BY tag", chunk):
                    out.setdefault(r["resource_id"], []).append(r["tag"])
            return out

    def _row_to_resource(self, r, artifacts: list[Artifact], tags: list[str]) -> Resource:
        return Resource(
            resource_id=r["resource_id"], work_id=r["work_id"], source_id=r["source_id"],
            source_resource_id=r["source_resource_id"], item_key=r["item_key"], account_scope=r["account_scope"],
            content_type=r["content_type"], title=r["title"], work_title=r["work_title"], author=r["author"],
            collection_id=r["collection_id"], collection_title=r["collection_title"], chapter_title=r["chapter_title"],
            chapter_no=r["chapter_no"], episode_no=r["episode_no"], ordinal=r["ordinal"], language=r["language"],
            cover_ref=r["cover_ref"], source_url=r["source_url"], cover_local=r["cover_local"],
            created_at=r["created_at"], updated_at=r["updated_at"], downloaded_at=r["downloaded_at"],
            last_opened_at=r["last_opened_at"], favorite=bool(r["favorite"]), following=bool(r["following"]),
            archived=bool(r["archived"]), subscription_id=r["subscription_id"], note=r["note"],
            extra=json.loads(r["extra_json"] or "{}"), tags=list(tags), artifacts=artifacts,
            missing_attachments=r["missing_attachments"],
        )

    def _build_where(self, q: ResourceQuery) -> tuple[str, list]:
        q.validate()
        # Indexable condition on derived trigger-maintained pub_count.
        where = ["r.pub_count > 0"]
        args: list = []
        cat = q.category
        if cat == "recent":
            where.append("r.downloaded_at > 0")
        elif cat == "opened":
            where.append("r.last_opened_at > 0")
        elif cat == "favorite":
            where.append("r.favorite = 1")
        elif cat in ("video", "audio", "image", "comic", "pan", "file"):
            where.append("r.content_type = ?")
            args.append(cat)
        elif cat == "gallery":
            where.append("r.content_type IN ('image','gallery')")
        elif cat == "issues":
            where.append("r.issue_count > 0")
        elif cat == "tag" and q.tag:
            where.append("EXISTS (SELECT 1 FROM tags t WHERE t.resource_id=r.resource_id AND t.tag=?)")
            args.append(q.tag)
        elif cat == "subscription" and q.subscription_id:
            where.append("r.subscription_id=?")
            args.append(q.subscription_id)
        elif cat == "author" and q.author:
            where.append("r.author=?")
            args.append(q.author)
        elif cat == "source" and q.source_id:
            where.append("r.source_id=?")
            args.append(q.source_id)

        if q.source_id and q.category != "source":
            where.append("r.source_id=?")
            args.append(q.source_id)
        if q.work_id:
            where.append("r.work_id=?")
            args.append(q.work_id)
        if q.author and q.category != "author":
            where.append("r.author=?")
            args.append(q.author)
        if q.subscription_id and q.category != "subscription":
            where.append("r.subscription_id=?")
            args.append(q.subscription_id)
        if q.format_name:
            where.append("EXISTS (SELECT 1 FROM artifacts a WHERE a.resource_id=r.resource_id AND a.format_name=? AND a.published=1)")
            args.append(q.format_name.lower().lstrip("."))
        if q.integrity:
            where.append("EXISTS (SELECT 1 FROM artifacts a WHERE a.resource_id=r.resource_id AND a.integrity=?)")
            args.append(q.integrity)
        if q.file_state:
            where.append("EXISTS (SELECT 1 FROM artifacts a WHERE a.resource_id=r.resource_id AND a.file_state=?)")
            args.append(q.file_state)
        if q.since is not None:
            where.append("r.updated_at >= ?")
            args.append(q.since)
        if q.before is not None:
            where.append("r.updated_at < ?")
            args.append(q.before)
        if q.tag and q.category != "tag":
            where.append("EXISTS (SELECT 1 FROM tags t WHERE t.resource_id=r.resource_id AND t.tag=?)")
            args.append(q.tag)
        if q.query and q.query.strip():
            term = q.query.strip()[:80]
            esc_fts = '"' + term.replace('"', '""') + '"'
            like = f"%{term.replace('!', '!!').replace('%', '!%').replace('_', '!_')}%"
            if len(term) >= 3:
                where.append("(r.rowid IN (SELECT rowid FROM resources_fts WHERE resources_fts MATCH ?) OR EXISTS (SELECT 1 FROM tags t WHERE t.resource_id=r.resource_id AND t.tag LIKE ? ESCAPE '!'))")
                args.extend([esc_fts, like])
            else:
                where.append("(r.title LIKE ? ESCAPE '!' OR r.work_title LIKE ? ESCAPE '!' OR r.author LIKE ? ESCAPE '!')")
                args.extend([like] * 3)
        return " AND ".join(where), args

    def _order_sql(self, sort: str) -> str:
        return {
            "updated_desc": "r.updated_at DESC, r.resource_id",
            "downloaded_desc": "r.downloaded_at DESC, r.updated_at DESC",
            "opened_desc": "r.last_opened_at DESC, r.updated_at DESC",
            "title_asc": "r.work_title COLLATE NOCASE, r.ordinal, r.resource_id",
            "size_desc": "r.total_size DESC, r.resource_id",
            "size_asc": "r.total_size ASC, r.resource_id",
            "order_asc": "r.ordinal ASC, r.item_key, r.resource_id",
        }[sort]

    def query(self, q: ResourceQuery, *, with_artifacts: bool = True) -> tuple[int, list[Resource]]:
        with self.lock:
            return self._query_locked(q, with_artifacts=with_artifacts)

    def _query_locked(self, q: ResourceQuery, *, with_artifacts: bool = True) -> tuple[int, list[Resource]]:
        q.validate()
        where_sql, args = self._build_where(q)
        total = int(self.conn.execute(f"SELECT COUNT(*) FROM resources r WHERE {where_sql}", args).fetchone()[0])
        rows = self.conn.execute(
            f"SELECT r.* FROM resources r WHERE {where_sql} ORDER BY {self._order_sql(q.sort)} LIMIT ? OFFSET ?",
            (*args, q.limit, q.offset),
        ).fetchall()
        ids = [r["resource_id"] for r in rows]
        amap = self.get_artifacts(ids) if with_artifacts else {i: [] for i in ids}
        tmap = self._tags_map(ids)
        return total, [self._row_to_resource(r, amap.get(r["resource_id"], []), tmap.get(r["resource_id"], [])) for r in rows]

    def get_resource(self, resource_id: str) -> Resource | None:
        with self.lock:
            r = self.conn.execute("SELECT * FROM resources WHERE resource_id=?", (resource_id,)).fetchone()
            if r is None:
                return None
            amap = self.get_artifacts([resource_id])
            tmap = self._tags_map([resource_id])
            return self._row_to_resource(r, amap.get(resource_id, []), tmap.get(resource_id, []))

    def find_resource(self, *, source_id: str, account_scope: str = "", work_key: str,
                      item_key: str = "main", content_type: str = "file") -> Resource | None:
        wid = resource_identity(source_id=source_id, work_key=work_key, item_key=item_key,
                                content_type=content_type, account_scope=account_scope)["workId"]
        with self.lock:
            r = self.conn.execute("SELECT resource_id FROM resources WHERE work_id=? AND item_key=? AND content_type=?",
                                  (wid, item_key, content_type)).fetchone()
            return self.get_resource(r["resource_id"]) if r else None

    def tasks_for_resource(self, resource_id: str) -> list[str]:
        with self.lock:
            rows = self.conn.execute("SELECT task_id FROM task_links WHERE resource_id=? ORDER BY created_at DESC", (resource_id,)).fetchall()
            direct = [r[0] for r in self.conn.execute("SELECT source_task_id FROM artifacts WHERE resource_id=? AND source_task_id!=''", (resource_id,))]
        seen, out = set(), []
        for tid in [r[0] for r in rows] + direct:
            clean = tid.split(":", 1)[-1] if tid.startswith(("hist:", "gen:", "comic:")) else tid
            if clean and clean not in seen:
                seen.add(clean)
                out.append(clean)
        return out

    def facets(self) -> dict:
        with self.lock:
            db = self.conn
            published_clause = "pub_count > 0"
            counts = {}
            for key, cond in (
                ("all", published_clause), ("recent", f"{published_clause} AND downloaded_at>0"),
                ("opened", f"{published_clause} AND last_opened_at>0"), ("favorite", f"{published_clause} AND favorite=1"),
                ("video", f"{published_clause} AND content_type='video'"),
                ("audio", f"{published_clause} AND content_type='audio'"),
                ("image", f"{published_clause} AND content_type IN ('image','gallery')"),
                ("comic", f"{published_clause} AND content_type='comic'"),
                ("pan", f"{published_clause} AND content_type='pan'"),
                ("file", f"{published_clause} AND content_type='file'"),
                ("issues", "issue_count > 0"),
            ):
                counts[key] = int(db.execute(f"SELECT COUNT(*) FROM resources WHERE {cond}").fetchone()[0])
            tags = [{"tag": r[0], "count": r[1]} for r in db.execute("SELECT tag,COUNT(*) FROM tags GROUP BY tag ORDER BY COUNT(*) DESC,tag LIMIT 100")]
            authors = [{"author": r[0], "count": r[1]} for r in db.execute("SELECT author,COUNT(*) FROM resources WHERE author!='' GROUP BY author ORDER BY COUNT(*) DESC LIMIT 50")]
            sources = [{"source": r[0], "count": r[1]} for r in db.execute("SELECT source_id,COUNT(*) FROM resources GROUP BY source_id ORDER BY COUNT(*) DESC")]
            total_bytes = int(db.execute("SELECT COALESCE(SUM(size),0) FROM artifacts WHERE published=1 AND file_state IN ('ok','moved')").fetchone()[0])
            return {"counts": counts, "tags": tags, "authors": authors, "sources": sources, "bytes": total_bytes}

    def group_by(self, mode: str, *, limit: int = 200, offset: int = 0) -> tuple[int, list[dict]]:
        """Aggregate works by work / author / source using indexed works counters."""
        with self.lock:
            if mode == "work":
                total = int(self.conn.execute("SELECT COUNT(*) FROM works WHERE item_count > 0").fetchone()[0])
                rows = self.conn.execute(
                    "SELECT * FROM works WHERE item_count > 0 ORDER BY max_dl DESC, work_id LIMIT ? OFFSET ?",
                    (limit, offset)).fetchall()
                wids = [w["work_id"] for w in rows]
                cover_map: dict[str, str] = {}
                if wids:
                    ph = ",".join("?" * len(wids))
                    for cr in self.conn.execute(
                        f"""SELECT r.work_id, a.locator FROM resources r JOIN artifacts a ON a.resource_id=r.resource_id
                            WHERE r.work_id IN ({ph}) AND a.file_state IN ('ok','moved') AND a.format_name IN ('jpg','jpeg','png','webp')
                            ORDER BY a.completed_at DESC""", wids):
                        if cr["work_id"] not in cover_map:
                            cover_map[cr["work_id"]] = cr["locator"]
                out = []
                for w in rows:
                    cover = w["cover_local"] or w["cover_ref"] or cover_map.get(w["work_id"], "")
                    fav_count = int(self.conn.execute("SELECT 1 FROM resources WHERE work_id=? AND favorite=1 LIMIT 1", (w["work_id"],)).fetchone() is not None) if w["favorite"] == 0 else 0
                    out.append({
                        "groupId": w["work_id"], "title": w["title"] or w["work_key"], "author": w["author"],
                        "sourceId": w["source_id"], "cover": cover, "itemCount": w["item_count"],
                        "downloadedCount": w["ok_count"], "favorite": bool(w["favorite"] or fav_count),
                        "following": bool(w["following"]), "statusText": w["status_text"],
                        "subscriptionId": w["subscription_id"], "contentType": w["content_type"],
                        "lastDownloadAt": w["max_dl"] or 0,
                    })
                return total, out
            col = {"author": "author", "source": "source_id"}.get(mode)
            if col is None:
                raise ValueError("unsupported group mode")
            total = int(self.conn.execute(f"SELECT COUNT(DISTINCT {col}) FROM resources WHERE {col}!=''").fetchone()[0])
            rows = self.conn.execute(
                f"""SELECT {col} AS k, COUNT(*) AS n, COUNT(DISTINCT work_id) AS works,
                    MAX(updated_at) AS mx FROM resources WHERE {col}!='' GROUP BY {col}
                    ORDER BY mx DESC LIMIT ? OFFSET ?""", (limit, offset)).fetchall()
            return total, [{"groupId": r["k"], "title": r["k"], "itemCount": r["n"], "workCount": r["works"],
                            "lastDownloadAt": r["mx"]} for r in rows]

    def recheck_files(self, resource_ids: list[str] | None = None, *, deep_hash: bool = False,
                      sibling_scan: bool = True, uri_probe=None, cancel=None) -> dict:
        """Re-check artifact file states without holding SQLite lock during disk I/O.
        Never deletes or mutates files."""
        with self.lock:
            if resource_ids is None:
                rows = self.conn.execute("SELECT * FROM artifacts WHERE published=1 LIMIT 5000").fetchall()
            else:
                rows = []
                for i in range(0, len(resource_ids), 400):
                    chunk = resource_ids[i:i + 400]
                    rows.extend(self.conn.execute(
                        f"SELECT * FROM artifacts WHERE published=1 AND resource_id IN ({','.join('?'*len(chunk))})",
                        chunk,
                    ))
            artifacts = [(self._row_to_artifact(r), r["locator"], -1 if r["stamp_mtime_ns"] is None else int(r["stamp_mtime_ns"])) for r in rows]

        # Inspect filesystem / hash outside the DB lock so UI reads stay responsive.
        inspected = []
        stats: dict[str, int] = {}
        for art, snap_locator, snap_mtime_ns in artifacts:
            if cancel is not None and cancel():
                break
            res = fs.inspect_artifact(art, deep_hash=deep_hash, sibling_scan=sibling_scan,
                                      uri_probe=uri_probe, cancel=cancel)
            state = res.file_state if res.file_state in ("unchecked", "ok", "moved", "missing", "volume_offline",
                                                         "dir_inaccessible", "permission_denied", "uri_revoked",
                                                         "content_changed", "hash_mismatch", "suspect_corrupt") else "unchecked"
            inspected.append((art, snap_locator, snap_mtime_ns, res, state))

        checked: set[str] = set()
        now = self.clock()
        with self.tx() as db:
            for art, snap_locator, snap_mtime_ns, res, state in inspected:
                new_loc = res.new_locator if state == "moved" and res.new_locator else art.locator
                if state == "moved" and res.new_locator:
                    conflict = db.execute("SELECT artifact_id FROM artifacts WHERE locator=? AND artifact_id!=?",
                                          (new_loc, art.artifact_id)).fetchone()
                    if conflict:
                        state = "missing"
                        new_loc = art.locator
                integrity = res.integrity if res.integrity != "unknown" else art.integrity
                ok_or_moved = state in ("ok", "moved")
                # Optimistic concurrency guard: skip if relocated/organized/updated/deleted while unlocked.
                cur = db.execute(
                    """UPDATE artifacts SET file_state=?, integrity=?, locator=?, size=COALESCE(?,size),
                       stamp_size=COALESCE(?,stamp_size), stamp_mtime_ns=COALESCE(?,stamp_mtime_ns),
                       file_id=COALESCE(NULLIF(?,''),file_id), last_checked=?
                       WHERE artifact_id=? AND locator=? AND COALESCE(stamp_mtime_ns,-1)=? AND published=1""",
                    (state, integrity, new_loc, res.size,
                     res.size if ok_or_moved else None,
                     res.mtime_ns if ok_or_moved else None,
                     res.file_id, now, art.artifact_id, snap_locator, snap_mtime_ns),
                )
                if cur.rowcount == 0:
                    continue
                stats[state] = stats.get(state, 0) + 1
                checked.add(art.resource_id)
            for rid in checked:
                self._refresh_missing_attachments(db, rid)
            if checked:
                self._emit(db, "file.checked", "", {**stats, "resources": len(checked)})
        return stats

    # ------------------------------------------------------------------
    # Migration bookkeeping
    # ------------------------------------------------------------------
    def get_migration(self, name: str) -> dict:
        with self.lock:
            r = self.conn.execute("SELECT * FROM migrations WHERE name=?", (name,)).fetchone()
            return dict(r) if r else {"name": name, "cursor": "", "done": 0, "runs": 0, "stats_json": "{}"}

    def save_migration(self, name: str, *, cursor: str, done: bool, stats: dict, conn=None) -> None:
        def _w(db):
            db.execute(
                """INSERT INTO migrations(name,cursor,done,runs,updated_at,stats_json) VALUES(?,?,?,1,?,?)
                   ON CONFLICT(name) DO UPDATE SET cursor=excluded.cursor,done=excluded.done,
                   runs=migrations.runs+1,updated_at=excluded.updated_at,stats_json=excluded.stats_json""",
                (name, cursor, 1 if done else 0, self.clock(), json.dumps(stats, ensure_ascii=False)),
            )
        if conn is not None:
            _w(conn)
        else:
            with self.tx() as db:
                _w(db)


def locator_type_is_uri(locator: str) -> bool:
    return locator.startswith(("content:", "android.resource:"))


def infer_format(path: str) -> str:
    return Path(path.split("?")[0]).suffix.lower().lstrip(".")


def guess_mime(ext: str) -> str:
    return {
        "mp4": "video/mp4", "webm": "video/webm", "mkv": "video/x-matroska",
        "mp3": "audio/mpeg", "flac": "audio/flac", "m4a": "audio/mp4", "opus": "audio/opus",
        "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
        "cbz": "application/vnd.comicbook+zip", "epub": "application/epub+zip", "zip": "application/zip",
        "pdf": "application/pdf", "srt": "text/srt", "ass": "text/x-ssa",
    }.get(ext.lower().lstrip("."), "application/octet-stream")
