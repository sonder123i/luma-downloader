"""Ingest adapters for the six businesses (S01 6.2 / 6.3).

Adapters accept explicit records (so tests and Android can feed synthetic or
MediaStore metadata) plus read-only import from the legacy Windows stores.
Only files that actually exist, are readable, are non-temporary and match task
ownership become ``published=True`` artifacts.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit

from .files import sha256_of
from .identity import (
    clean_id,
    comic_chapter_identity,
    file_identity,
    identity_from_url,
    make_item_key,
    redact_text,
    resource_identity,
    scrub_mapping,
)
from .model import Artifact, Resource
from .store import SmartLibraryStore, guess_mime, infer_format, is_temporary_file

COMIC_EXTS = {".cbz", ".epub", ".cbr"}


def _resolve_local(path_str: str, task: dict | None = None) -> Path | None:
    """Verify path ownership: task.filePath (or saveDir/filename) must agree."""
    p = Path(str(path_str or ""))
    if not p.is_absolute():
        return None
    if task:
        save_dir = str(task.get("saveDir") or task.get("directory") or "")
        if save_dir and str(p.parent.resolve() if p.exists() else p.parent) not in (
            str(Path(save_dir).resolve()), os.path.normpath(str(Path(save_dir).resolve()).parent)
        ) and not str(p).startswith(str(Path(save_dir))):
            # Renamed on publish inside saveDir: allow same parent as saveDir.
            try:
                if os.path.normcase(str(p.parent.resolve())) != os.path.normcase(str(Path(save_dir).resolve())):
                    return None
            except OSError:
                pass
    try:
        st = p.lstat()
    except OSError:
        return None
    if is_temporary_file(str(p)) or not p.is_file() or p.is_symlink() or st.st_size <= 0:
        return None
    return p


def _work_identity_from_history(source: str, reopen_url: str | None, title: str, spec: dict, task: dict | None) -> dict:
    url = (task or {}).get("url") or reopen_url or ""
    # Strip gallery/media selection fragment for work-level grouping but keep item key.
    base_url = str(url).split("#", 1)[0]
    ident = identity_from_url(base_url, title=title or (task or {}).get("name", ""), author=(task or {}).get("author", "") or "") if base_url else None
    site = (spec or {}).get("site") or (ident or {}).get("sourceId") or source or "local"
    canonical_id = (spec or {}).get("canonicalId") or (ident or {}).get("workKey") or ""
    part = (spec or {}).get("part")
    if not canonical_id:
        canonical_id = (ident or {}).get("workKey") or f"legacy:{source}"
    content_type = {
        "video": "video", "clip": "video", "audio": "audio", "image": "image",
        "cover": "image", "subtitle": "file", "file": "file",
    }.get((spec or {}).get("kind") or "", "file")
    if not (spec or {}).get("canonicalId") and ident:
        content_type = ident["contentType"] if content_type == "file" else content_type
    item_key = make_item_key(part=part or (ident or {}).get("episodeNo"))
    selection = (spec or {}).get("selection") or (str(url).split("#")[1] if "#" in str(url) else "")
    if selection and re_valid_selection(selection):
        item_key = make_item_key(item_id=selection)
    item_key_final = item_key
    return resource_identity(
        source_id=site, work_key=str(canonical_id), item_key=item_key_final,
        content_type=content_type, title=title or (ident or {}).get("title") or "",
        work_title=title or (ident or {}).get("workTitle") or "",
        author=(task or {}).get("author", "") or "",
        episode_no=part if isinstance(part, int) else (ident or {}).get("episodeNo"),
        ordinal=part if isinstance(part, int) else 0,
        source_url=reopen_url or base_url,
        extra={"specKind": (spec or {}).get("kind", ""), "parentId": (spec or {}).get("parentId", "")},
    )


def re_valid_selection(sel: str) -> bool:
    import re
    return bool(re.fullmatch(r"(?:media=(?:image|live|video)\.\d{1,4}\.[a-f0-9]{16}|link-social=(?:image|video)\.[a-f0-9]{64})", sel or ""))


class Ingester:
    """Stateless per-record ingest helper bound to a store."""

    def __init__(self, store: SmartLibraryStore, *, compute_sha256: bool = False, max_hash_bytes: int = 256 * 1024 * 1024) -> None:
        self.store = store
        self.compute_sha256 = compute_sha256
        self.max_hash_bytes = max_hash_bytes

    def ingest_artifact_record(self, *, ident: dict, path: str, size: int | None = None, sha256: str = "",
                               quality: str | int | None = "", codec: str = "", format_name: str = "",
                               language: str = "", audio_mode: str = "", task_id: str = "",
                               source_kind: str = "", integrity: str = "", verified: bool = True,
                               receipt_detail: dict | None = None, tags: list[str] | None = None,
                               favorite: bool | None = None, subscription_id: str = "",
                               check_ownership: bool = True, connection=None) -> tuple[str, str, str]:
        """Ingest one verified product file -> (resource_id, artifact_id, file_state).

        Returns ("", "", reason) if the file is missing, temporary or unreadable.
        """
        p = _resolve_local(path, None)
        if p is None:
            return "", "", "missing_or_temp"
        if subscription_id:
            ident = dict(ident, subscriptionId=subscription_id)
        st = p.stat()
        size_ok = True
        if size and int(size) != st.st_size:
            size_ok = False
        size = st.st_size
        if self.compute_sha256 and not sha256 and st.st_size <= self.max_hash_bytes:
            sha256 = sha256_of(p)
            integrity = "checksum_ok" if integrity in ("", "unknown", "verified") else integrity
        fmt = (format_name or infer_format(str(p))).lower()
        file_state = "" if size_ok else "content_changed"
        if not size_ok:
            integrity = "unverified"

        def _run(db):
            rid = self.store.upsert_resource(ident, connection=db, downloaded_at=time.time(), update_title=True)
            if tags:
                for t in tags[:20]:
                    if t and isinstance(t, str):
                        db.execute("INSERT OR IGNORE INTO tags VALUES(?,?)", (rid, t.strip()[:40]))
            if favorite is not None:
                db.execute("UPDATE resources SET favorite=? WHERE resource_id=?", (1 if favorite else 0, rid))
            aid, state = self._write_artifact_in_tx(
                db, rid, locator=str(p), locator_type="path", fmt=fmt, quality=quality, codec=codec,
                language=language, audio_mode=audio_mode, sha256=sha256, size=size,
                verified=verified and size_ok, integrity=integrity, file_state=file_state,
                task_id=task_id, source_kind=source_kind,
            )
            if task_id:
                db.execute("INSERT OR IGNORE INTO task_links(task_id,resource_id,source_kind,role,created_at) VALUES(?,?,?,?,?)",
                           (task_id, rid, source_kind, "download", time.time()))
            if state in ("ok", "moved") and task_id:
                existing_rcpt = db.execute(
                    "SELECT receipt_id FROM receipts WHERE task_id=? AND resource_id=? AND status='completed' LIMIT 1",
                    (task_id, rid)).fetchone()
                if not existing_rcpt:
                    import hashlib
                    rcid = "rcpt_" + hashlib.sha256(f"{task_id}:{rid}:{aid}".encode()).hexdigest()[:24]
                    db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?,?,?,?,?,?,?,?)",
                               (rcid, rid, aid, task_id, ident["sourceId"], "", "download", "completed",
                                time.time(), json.dumps(scrub_mapping(receipt_detail or {}), ensure_ascii=False)))
            self.store._emit(db, "resource.ingested", rid, {"sourceKind": source_kind, "fileState": state})
            return rid, aid, state

        if connection is not None:
            return _run(connection)
        with self.store.tx() as db:
            return _run(db)

    def ingest_uri_record(self, *, ident: dict, uri: str, size: int | None, display_name: str = "",
                          sha256: str = "", mime_type: str = "", task_id: str = "",
                          source_kind: str = "", quality: str | int | None = "") -> tuple[str, str]:
        """Ingest Android content:// MediaStore publication (verified by caller)."""
        fmt = infer_format(display_name or uri)
        with self.store.tx() as db:
            rid = self.store.upsert_resource(ident, connection=db, downloaded_at=time.time())
            aid, _ = self._write_artifact_in_tx(
                db, rid, locator=uri, locator_type="uri", fmt=fmt, quality=quality, codec="",
                language="", audio_mode="", sha256=sha256, size=size, verified=True,
                integrity="verified", file_state="ok", task_id=task_id, source_kind=source_kind,
            )
            if mime_type:
                db.execute("UPDATE artifacts SET mime_type=? WHERE artifact_id=?", (mime_type, aid))
            if task_id:
                db.execute("INSERT OR IGNORE INTO task_links(task_id,resource_id,source_kind,role,created_at) VALUES(?,?,?,?,?)",
                           (task_id, rid, source_kind, "download", time.time()))
        return rid, aid

    def _write_artifact_in_tx(self, db, rid: str, *, locator: str, locator_type: str = "path",
                              fmt: str, quality, codec: str, language: str, audio_mode: str,
                              sha256: str, size: int | None, verified: bool, integrity: str,
                              file_state: str, task_id: str, source_kind: str) -> tuple[str, str]:
        from .identity import make_variant_key, quality_rank
        now = time.time()
        vkey = make_variant_key(quality=quality, codec=codec, format_name=fmt, audio_mode=audio_mode, language=language)
        qr = quality_rank(quality, codec, fmt)
        row = db.execute("SELECT * FROM artifacts WHERE locator=?", (locator,)).fetchone()
        if row is None and task_id and source_kind:
            row = db.execute("SELECT * FROM artifacts WHERE source_kind=? AND source_task_id=? AND resource_id=? LIMIT 1",
                             (source_kind, task_id, rid)).fetchone()
        # Idempotent re-observation of the same completed task must never reset
        # file_state/integrity/stamps that a later recheck corrected (missing/corrupt).
        if (row is not None and task_id and row["source_kind"] == source_kind
                and row["source_task_id"] == task_id and row["locator"] == locator):
            return row["artifact_id"], row["file_state"]
        aid = row["artifact_id"] if row else __import__("hashlib").sha256(f"art:{rid}:{locator}:{vkey}".encode()).hexdigest()[:32]
        st = None
        stamp_mtime = row["stamp_mtime_ns"] if row else None
        file_id = row["file_id"] if row else ""
        if locator_type == "path":
            try:
                st = Path(locator).stat()
                stamp_size = st.st_size
                stamp_mtime = st.st_mtime_ns
                file_id = f"{st.st_dev}:{st.st_ino}" if st.st_ino else ""
            except OSError:
                stamp_size = size
        else:
            stamp_size = size
        if not file_state:
            file_state = "ok" if st or locator_type == "uri" else "missing"
        if not integrity or integrity == "unknown":
            integrity = ("checksum_ok" if sha256 and file_state == "ok" else ("verified" if verified and file_state == "ok" else "unverified"))
        params = (aid, rid, vkey, locator, locator_type, fmt, guess_mime(fmt), str(quality or ""), qr,
                  codec, audio_mode, language, size if size is not None else stamp_size, sha256.lower() if sha256 else "",
                  stamp_size, stamp_mtime, file_id, file_state, integrity,
                  1 if (verified and file_state in ("ok", "moved")) else 0, 1, 1, now,
                  (row["completed_at"] if row and row["completed_at"] else now), task_id, source_kind, "", "", 1)
        if row is None:
            db.execute(f"INSERT INTO artifacts({', '.join(Artifact.__dataclass_fields__.keys())}) VALUES({','.join('?'*len(params))})", params)
        else:
            cols = [k for k in Artifact.__dataclass_fields__.keys() if k != "artifact_id"]
            db.execute(f"UPDATE artifacts SET {', '.join(c+'=?' for c in cols)} WHERE artifact_id=?", params[1:] + (aid,))
        db.execute("UPDATE resources SET updated_at=?, downloaded_at=MAX(downloaded_at,?) WHERE resource_id=?", (now, now, rid))
        return aid, file_state


def resource_hash(uri: str) -> str:
    import hashlib
    return hashlib.sha256(uri.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Legacy history.sqlite3 read-only import
# ---------------------------------------------------------------------------
def import_history_store(history_db_path: str | Path, target: SmartLibraryStore, *,
                         batch_size: int = 500, max_batches: int | None = None,
                         migration_name: str = "legacy_history_v2", fail_after: int | None = None,
                         clock=time.time) -> dict:
    """Incrementally and idempotently import legacy history into target.

    - Opens the legacy DB strictly read-only (``mode=ro`` + ``query_only=ON``).
    - Never writes or alters ``history.sqlite3`` (works on v1 or v2 schemas).
    - Uses ``completed_files.first_seen_at`` (rowid tiebreak) as a durable cursor,
      so an interrupted batch resumes without re-importing or duplicating rows.
    - Does NOT assume two-phase atomicity across two SQLite files: each batch
      commits target rows + cursor together in ONE target transaction. Re-running
      after an external kill is safe because cursor and rows commit atomically.
    - Unfinished/failed legacy tasks (absent from completed_files) never enter.
    """
    history_db_path = Path(history_db_path)
    if not history_db_path.exists():
        return {"imported": 0, "skipped": 0, "batches": 0, "done": True, "reason": "no_legacy_db"}
    uri = history_db_path.resolve().as_uri() + "?mode=ro"
    src = sqlite3.connect(uri, uri=True, timeout=10)
    src.row_factory = sqlite3.Row
    try:
        src.execute("PRAGMA query_only = ON")
        cols = {r[1] for r in src.execute("PRAGMA table_info(completed_files)")}
        if not {"source", "task_id", "history_id", "path", "completed_at"} <= cols:
            return {"imported": 0, "skipped": 0, "batches": 0, "done": False, "reason": "unexpected_legacy_schema"}
        mig = target.get_migration(migration_name)
        cursor = str(mig.get("cursor") or "")
        total_imported = total_skipped = batches = 0
        ing = Ingester(target)
        done = False
        while True:
            if max_batches is not None and batches >= max_batches:
                break
            # Pagination key: (completed_at, rowid) in legacy table, checkpointed in cursor.
            if cursor:
                try:
                    last_at, last_rowid = json.loads(cursor)
                except (ValueError, TypeError):
                    last_at, last_rowid = cursor, -1
            else:
                last_at, last_rowid = "", -1
            rows = src.execute(
                """SELECT cf.rowid AS _rid, cf.*, h.title, h.reopen_url,
                   (SELECT site FROM library_works w WHERE w.history_id=cf.history_id) AS w_site,
                   (SELECT canonical_id FROM library_works w WHERE w.history_id=cf.history_id) AS w_canon,
                   (SELECT part FROM library_works w WHERE w.history_id=cf.history_id) AS w_part
                   FROM completed_files cf LEFT JOIN histories h ON h.history_id=cf.history_id
                   WHERE (cf.completed_at > ? OR (cf.completed_at = ? AND cf.rowid > ?))
                   ORDER BY cf.completed_at ASC, cf.rowid ASC LIMIT ?""",
                (last_at, last_at, last_rowid, batch_size),
            ).fetchall()
            if not rows:
                done = True
                target.save_migration(migration_name, cursor=cursor, done=True,
                                      stats={"imported": total_imported, "skipped": total_skipped})
                break
            # Optionally verify task binding consistency in legacy DB.
            batch_imported = batch_skipped = 0
            last_key = cursor
            with target.tx() as tdb:
                for r in rows:
                    last_key = json.dumps([r["completed_at"], r["_rid"]])
                    p = _resolve_local(r["path"])
                    if p is None:
                        batch_skipped += 1
                        continue
                    # Read library_versions spec if available (never fail on v1 schema).
                    spec = {}
                    try:
                        vr = src.execute("SELECT spec FROM library_versions WHERE source=? AND task_id=?",
                                         (r["source"], r["task_id"])).fetchone()
                        if vr and vr["spec"]:
                            spec = json.loads(vr["spec"])
                    except (sqlite3.Error, ValueError, TypeError):
                        spec = {}
                    if not spec and (r["w_canon"] or r["w_site"]):
                        spec = {"site": r["w_site"] or "", "canonicalId": r["w_canon"] or "", "part": r["w_part"]}
                    ident = _work_identity_from_history(
                        r["source"], r["reopen_url"] if "reopen_url" in r.keys() else "",
                        r["title"] if "title" in r.keys() else "", spec, {"url": r["reopen_url"] or ""})
                    dl_ts = _parse_iso_ts(r["completed_at"])
                    # Honor clock and ingest inside the shared target transaction.
                    rid, aid, state = ing.ingest_artifact_record(
                        ident=ident, path=str(p), verified=True, source_kind="history",
                        task_id=r["task_id"], integrity="verified",
                        receipt_detail={"historyId": r["history_id"], "legacySource": r["source"]},
                        connection=tdb,
                    )
                    if rid and tdb.execute("SELECT downloaded_at FROM resources WHERE resource_id=?", (rid,)).fetchone():
                        tdb.execute("UPDATE resources SET downloaded_at=MAX(downloaded_at,?), updated_at=MAX(updated_at,?) WHERE resource_id=?",
                                    (dl_ts, dl_ts, rid))
                        batch_imported += 1
                    else:
                        batch_skipped += 1
                target.save_migration(migration_name, cursor=last_key, done=False,
                                      stats={"imported": total_imported + batch_imported,
                                             "skipped": total_skipped + batch_skipped}, conn=tdb)
            cursor = last_key
            total_imported += batch_imported
            total_skipped += batch_skipped
            batches += 1
            if fail_after is not None and total_imported >= fail_after and not done:
                raise InterruptedError("synthetic migration interruption after committed batch")
        mig_now = target.get_migration(migration_name)
        if done:
            target.save_migration(migration_name, cursor=cursor, done=True,
                                  stats={"imported": total_imported, "skipped": total_skipped})
        return {"imported": total_imported, "skipped": total_skipped, "batches": batches,
                "done": done or bool(mig_now.get("done")), "cursor": cursor}
    finally:
        src.close()


def _parse_iso_ts(value) -> float:
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(value)).timestamp()
    except (ValueError, TypeError, OSError):
        return time.time()


# ---------------------------------------------------------------------------
# Comic DownloadHistory receipts import
# ---------------------------------------------------------------------------
def import_comic_records(records: list[dict], target: SmartLibraryStore, *,
                         archive_chapter_keys: dict[str, list[str]] | None = None) -> dict:
    """Ingest comic DownloadHistory records.

    Coverage rules (S01/S05):
    - A chapter-key CBZ covers only that chapter.
    - A merged CBZ/EPUB with explicit ``chapterKeys`` coverage lists covers every
      listed chapter, recorded in ``extra.coveredBy`` with full chapter list so
      coverage is never guessed from filename.
    """
    ing = Ingester(target)
    imported = skipped = 0
    seen_rid = set()
    for rec in records:
        if rec.get("status") != "completed" or not rec.get("receiptToken"):
            skipped += 1
            continue
        source_id = clean_id(rec.get("sourceId")) or "comic"
        work_id = str(rec.get("workId") or "")
        group_id = str(rec.get("groupId") or "main")
        chapter_id = str(rec.get("chapterId") or "")
        if not work_id or not chapter_id:
            skipped += 1
            continue
        products = [p for p in (rec.get("products") or []) if p.get("path")]
        if not products:
            skipped += 1
            continue
        fmt = str(rec.get("format") or "cbz").lower()
        # One product per chapter is recorded by ComicDownloadTask; dedup identical files.
        recorded_paths = set()
        for p in products:
            fp = str(p.get("path") or "")
            if fp in recorded_paths:
                continue
            recorded_paths.add(fp)
            if not Path(fp).is_file():
                skipped += 1
                continue
            ckeys = p.get("chapterKeys") or [f"{group_id}/{chapter_id}"]
            # Coverage key of the product for work-level tracking:
            cident = comic_chapter_identity(
                source_id, work_id, group_id, chapter_id,
                title=rec.get("chapterTitle") or chapter_id,
                work_title=rec.get("title") or work_id, author=rec.get("author") or "",
                order=0, chapter_no=str(chapter_id),
            )
            cident = dict(cident)
            cident["extra"] = dict(cident.get("extra") or {}, coverageKeys=list(ckeys), unitMode=rec.get("unitMode", "chapter"))
            ext_fmt = infer_format(fp) or fmt
            rid, aid, state = ing.ingest_artifact_record(
                ident=cident, path=fp, format_name=ext_fmt, quality=None,
                task_id=rec.get("taskId", ""), source_kind="comic",
                integrity="verified", verified=True,
                receipt_detail={"receiptToken": rec.get("receiptToken"), "format": ext_fmt,
                                "direction": rec.get("direction", ""), "language": rec.get("language", "")},
            )
            if rid:
                imported += 1
                seen_rid.add(rid)
                if ext_fmt in ("epub",) or len(ckeys) > 1:
                    target.set_expected_attachments(rid, [])
                    # Persist volume coverage for EPUB 合卷 / 合订本 tracking.
                    register_volume_coverage(target, rid, aid, fp, work_id=cident["workId"],
                                             chapter_keys=ckeys, title=rec.get("title") or "", fmt=ext_fmt)
    return {"imported": imported, "skipped": skipped}


def register_volume_coverage(store: SmartLibraryStore, resource_id: str, artifact_id: str, path: str,
                             *, work_id: str, chapter_keys: list[str], title: str = "", fmt: str = "") -> None:
    import hashlib
    vid = hashlib.sha256(f"vol:{path}".encode()).hexdigest()[:32]
    art = None
    if artifact_id:
        try:
            art = store.get_artifact(artifact_id)
        except KeyError:
            art = None
    verified = 1 if (art and art.get("file_state") == "ok") or (not art and Path(path).is_file()) else 0
    with store.tx() as db:
        db.execute(
            """INSERT INTO epub_volumes(volume_id,work_id,path,title,chapter_keys_json,created_at,verified,status)
               VALUES(?,?,?,?,?,?,?, 'active') ON CONFLICT(path) DO UPDATE SET
               chapter_keys_json=excluded.chapter_keys_json, verified=excluded.verified""",
            (vid, work_id, path, title or Path(path).stem, json.dumps(list(chapter_keys), ensure_ascii=False),
             time.time(), verified),
        )


# ---------------------------------------------------------------------------
# General DownloadManager tasks import
# ---------------------------------------------------------------------------
def import_general_tasks(tasks: list[dict], target: SmartLibraryStore, *, user: bool = False) -> dict:
    ing = Ingester(target)
    imported = skipped = 0
    for t in tasks:
        if t.get("status") != "completed":
            skipped += 1
            continue
        tid = str(t.get("taskId") or "")
        save_dir = str(t.get("saveDir") or "")
        filename = str(t.get("filename") or "")
        cand = str(Path(save_dir) / filename) if save_dir and filename else filename
        if not cand or is_temporary_file(cand):
            skipped += 1
            continue
        p = Path(cand)
        # Accept already-verified rename on completion where saveDir/filename differs from original.
        if not p.is_file():
            candidates = sorted(Path(save_dir).glob(p.stem + " (*)" + p.suffix)) if save_dir and Path(save_dir).is_dir() else []
            if not candidates:
                skipped += 1
                continue
            p = candidates[0]
        url = str(t.get("url") or "")
        ident = identity_from_url(url, title=p.stem, content_type=None) if url else None
        if ident is None:
            ident = file_identity(str(p), size=t.get("size"), sha256=t.get("sha256") or "", title=p.stem)
        sha = str(t.get("sha256") or "")
        # Only claim checksum_ok when the engine actually verified the expected hash.
        checksum_ok = bool(t.get("checksumVerified") is True and re_full_sha(sha))
        csha = sha.lower() if checksum_ok else ""
        if csha:
            ident["extra"] = dict(ident.get("extra") or {}, sha256=csha)
        if checksum_ok:
            integrity = "checksum_ok"
        elif t.get("checksumVerified") is False:
            integrity = "unverified"
        else:
            integrity = "verified"
        rid, aid, state = ing.ingest_artifact_record(
            ident=ident, path=str(p), size=t.get("size"), sha256=csha,
            task_id=tid, source_kind="general", verified=True,
            integrity=integrity,
            receipt_detail={"etag": t.get("etag", ""), "engine": t.get("engineUsed", "native"),
                            "conflictPolicy": t.get("conflictPolicy", "rename")},
        )
        if rid:
            imported += 1
        else:
            skipped += 1
    return {"imported": imported, "skipped": skipped}


def re_full_sha(s: str) -> bool:
    import re
    return bool(re.fullmatch(r"[0-9a-fA-F]{64}", s or ""))


# ---------------------------------------------------------------------------
# Video queue completed task incremental ingestion
# ---------------------------------------------------------------------------
def ingest_video_task(task: dict, store: SmartLibraryStore, *, ingester: Ingester | None = None) -> tuple[str, str, str]:
    if not isinstance(task, dict) or task.get("status") != "completed":
        return "", "", "not_completed"
    path = str(task.get("filePath") or "")
    if not path:
        return "", "", "no_file_path"
    ing = ingester or Ingester(store)
    parent_url = str(task.get("url") or "")
    ident = identity_from_url(parent_url, title=str(task.get("name") or ""))
    operation = str(task.get("operation") or "download")
    if ident is None:
        ident = file_identity(path, size=task.get("size"), title=str(task.get("name") or Path(path).stem))
    elif operation in ("download_subtitle", "download_cover", "download_danmaku"):
        # Attachments attach to the parent resource rather than polluting the main library grid.
        base_url = parent_url.split("#", 1)[0]
        base_ident = identity_from_url(base_url, title=str(task.get("name") or "")) or ident
        kind = {"download_subtitle": "subtitle", "download_cover": "cover", "download_danmaku": "danmaku"}[operation]
        parent_rid = store.find_resource(
            source_id=base_ident["sourceId"], account_scope=base_ident["accountScope"],
            work_key=base_ident["workKey"], item_key=base_ident["itemKey"], content_type=base_ident["contentType"],
        )
        if parent_rid is None:
            base_rid = ing.ingest_artifact_record(ident=base_ident, path=path, task_id=task.get("parent_id") or task.get("id", ""),
                                                  source_kind="video")[0]
        else:
            base_rid = parent_rid.resource_id
        store.upsert_attachment(base_rid, kind=kind, locator=path, label=str(task.get("name") or ""),
                                language=str((task.get("subtitle_track") or {}).get("language", "")) if isinstance(task.get("subtitle_track"), dict) else "")
        return base_rid, "", "attachment"
    spec_kind = {"download_audio": "audio", "download_original_audio": "audio"}.get(operation)
    if spec_kind == "audio" and ident["contentType"] != "audio":
        ident = dict(ident, contentType="audio",
                     resourceId=resource_identity(source_id=ident["sourceId"], work_key=ident["workKey"],
                                                  item_key=ident["itemKey"], content_type="audio",
                                                  account_scope=ident["accountScope"])["resourceId"])
    media = task.get("media") if isinstance(task.get("media"), dict) else {}
    height = task.get("height") or media.get("height") or ""
    codec = task.get("video_codec") or task.get("codec") or media.get("codec") or ""
    audio_mode = "original" if operation == "download_original_audio" else ("mp3" if operation == "download_audio" else "")
    fmt = infer_format(path)
    return ing.ingest_artifact_record(
        ident=ident, path=path, quality=height or "", codec=codec, format_name=fmt,
        audio_mode=audio_mode, task_id=str(task.get("id") or ""), source_kind="video",
        verified=bool(task.get("verified") or task.get("fileStamp")), integrity="verified",
        receipt_detail={"operation": operation, "policy": task.get("policy", ""), "height": height},
    )


def ingest_general_task(task: dict, store: SmartLibraryStore, *, ingester: Ingester | None = None) -> tuple[str, str, str]:
    if not isinstance(task, dict) or task.get("status") != "completed":
        return "", "", "not_completed"
    res = import_general_tasks([task], store)
    if not res.get("imported"):
        return "", "", "skipped"
    tid = str(task.get("taskId") or "")
    rid = aid = ""
    if tid:
        row = store.conn.execute(
            "SELECT resource_id FROM task_links WHERE task_id=? ORDER BY created_at DESC LIMIT 1", (tid,)).fetchone()
        if row:
            rid = str(row[0])
        arow = store.conn.execute(
            "SELECT artifact_id FROM artifacts WHERE source_kind='general' AND source_task_id=? LIMIT 1", (tid,)).fetchone()
        if arow:
            aid = str(arow[0])
    return rid, aid, "ok" if rid else "imported"
