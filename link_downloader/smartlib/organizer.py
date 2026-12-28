"""Batch organize (rename/move/categorize) with preview, journal and safe undo.

Safety contract (S03 8.5):
- Planning is pure/dry-run and shared by preview and execution.
- Execution REQUIRES explicit ``confirmed=True`` from caller. Never overwrites.
- Journal is persisted to SQLite ``organize_runs`` before the first move so a
  process crash mid-run leaves a recoverable record of every planned item and its
  last durable state.
- Cross-volume moves copy -> verify size + sha256 -> remove source; failure keeps
  both source and verified copy path in the journal (never delete on doubt).
- Undo refuses to overwrite any pre-existing destination and refuses to revert
  files whose size/hash changed externally after the organize operation.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path

from ..file_guard import file_identity, locked_read, remove_verified
from .files import sha256_of
from .store import SmartLibraryStore, is_temporary_file
from .templates import OutputPlanItem, fields_from_resource, is_within_base, plan_output

CROSS_VOLUME_EXDEV = 18


class CrossVolumeNeeded(OSError):
    pass


def preview_organize(store: SmartLibraryStore, resource_ids: list[str], *,
                     template: str, base_dir: str | Path = "",
                     category: str = "none", custom_dir_template: str = "",
                     conflict: str = "rename", now=None, defer_checks=False) -> dict:
    """Build an explicit operation list without touching disk or DB."""
    items = []
    reserved: set[str] = set()
    if base_dir:
        base = Path(base_dir).resolve()
        if not is_within_base(base.parent, base):
            return {"ok": False, "error": "目标目录无效", "items": []}
    else:
        base = None
    errors = 0
    for rid in list(resource_ids)[:5000]:
        res = store.get_resource(rid)
        if res is None:
            items.append({"resourceId": rid, "ok": False, "error": "资源不存在"})
            errors += 1
            continue
        art = res.best_artifact()
        if art is None or art.locator_type != "path":
            items.append({"resourceId": rid, "ok": False, "title": res.title, "error": "无可用本地成品文件"})
            errors += 1
            continue
        src = Path(art.locator)
        fields = fields_from_resource(res, art)
        out_base = base or src.parent
        po: OutputPlanItem = plan_output(
            base_dir=out_base, template=template, fields=fields,
            ext=art.format_name or src.suffix.lstrip("."), conflict=conflict,
            category=category, custom_dir_template=custom_dir_template,
            reserved=reserved, now=now,
        )
        target = Path(po.path) if po.path else src
        changed = os.path.normcase(str(src)) != os.path.normcase(str(target))
        if not po.ok:
            errors += 1
        items.append({
            "resourceId": rid, "artifactId": art.artifact_id, "title": res.title,
            "src": str(src), "target": str(target), "ok": po.ok and changed,
            "unchanged": not changed, "conflictResolved": po.conflict_resolved,
            "crossVolume": bool(base) and src.anchor.lower() != out_base.anchor.lower(),
            "size": art.size or (src.stat().st_size if src.exists() else 0),
            "missingFields": po.missing_fields, "warnings": po.warnings,
            "error": "" if (po.ok and changed) else (po.error or "文件无需移动"),
        })
    preview = {"ok": True, "items": items, "actionable": sum(1 for i in items if i.get("ok")),
               "errors": errors, "baseDir": str(base) if base else ""}
    return preview if defer_checks else check_sources(preview)


def check_sources(preview: dict) -> dict:
    """Capture an execution precondition for every file shown in the preview."""
    for item in preview["items"]:
        if not item.get("ok"):
            continue
        try:
            src = Path(item["src"])
            st = src.lstat()
            identity = file_identity(st)
            if not identity or src.resolve(strict=True) != src or is_temporary_file(str(src)):
                raise ValueError
            digest = sha256_of(src)
            if file_identity(src.lstat()) != identity:
                raise ValueError
            item.update(sourceIdentity=identity, sourceSha256=digest, size=st.st_size)
        except (OSError, ValueError, RuntimeError):
            item.update(ok=False, error="无法核对源文件或文件已变化，请重新预览")
            preview["errors"] += 1
            preview["actionable"] -= 1
    return preview


def _move_verified(src: Path, dst: Path, identity: str, digest: str) -> tuple[str, str]:
    """Return the move method and the identity of the published file."""
    if not identity or not digest or src.resolve(strict=True) != src or dst.resolve() != dst:
        raise PermissionError("无法核实文件身份或目录发生变化")
    st = src.lstat()
    if (file_identity(st) != identity or sha256_of(src) != digest
            or file_identity(src.lstat()) != identity):
        raise ValueError("文件自上次确认后已变化，请重新预览")
    if os.path.lexists(str(dst)):
        raise FileExistsError(f"目标已存在，拒绝覆盖：{dst.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.resolve() != dst or file_identity(src.lstat()) != identity:
        raise PermissionError("移动前文件或目录已变化")
    try:
        os.rename(str(src), str(dst))
        if file_identity(dst.lstat()) != identity:
            raise IOError("移动后文件身份变化，请检查原位置与目标位置")
        return "rename", identity
    except OSError as exc:
        if getattr(exc, "errno", None) not in (CROSS_VOLUME_EXDEV, 18) and getattr(exc, "winerror", None) not in (17,):
            raise
    src_size = st.st_size
    tmp_dst = dst.with_name(f".smartlib-move-{uuid.uuid4().hex}.part")
    copy_id = ""
    try:
        with src.open("rb") as source, tmp_dst.open("xb") as target:
            if file_identity(os.fstat(source.fileno())) != identity:
                raise IOError("复制前源文件已变化")
            shutil.copyfileobj(source, target, 1024 * 1024)
        copy_id = file_identity(tmp_dst.lstat())
        if not copy_id or tmp_dst.stat().st_size != src_size or sha256_of(tmp_dst) != digest:
            raise IOError("跨磁盘复制校验不一致，源文件未删除")
        os.rename(str(tmp_dst), str(dst))
        # Keep the verified destination locked until the original is retired.
        # Never clean up a different file that appeared at the same path.
        try:
            with locked_read(dst) as target:
                if (file_identity(os.fstat(target.fileno())) != copy_id or dst.stat().st_size != src_size
                        or sha256_of(dst) != digest or file_identity(dst.lstat()) != copy_id):
                    raise IOError("目标落盘后校验不一致，源文件保留")
                removed = remove_verified(src, identity, src_size, digest)
        except Exception:
            if src.exists() and file_identity(src.lstat()) == identity and sha256_of(src) == digest:
                remove_verified(dst, copy_id, src_size, digest)
            raise
        if not removed:
            raise IOError("源文件变化或被占用，保留两处文件，请核对")
        return "copy_verified", copy_id
    finally:
        if copy_id and tmp_dst.exists():
            remove_verified(tmp_dst, copy_id, src_size, digest)


def _move_indexed(store, entry, src, dst, identity, digest):
    rid, aid = entry["resourceId"], entry["artifactId"]
    resource = store.get_resource(rid)
    if not resource or not any(a.artifact_id == aid and a.locator == str(src) for a in resource.artifacts):
        raise ValueError("资源库位置已经变化，请重新预览")
    method, published_id = _move_verified(src, dst, identity, digest)
    try:
        st = dst.lstat()
        if file_identity(st) != published_id:
            raise IOError("移动后的文件已变化")
        with store.tx() as db:
            updated = db.execute(
                """UPDATE artifacts SET locator=?, rel_dir=?, file_state='ok', stamp_size=?, stamp_mtime_ns=?,
                   file_id=?, last_checked=? WHERE artifact_id=? AND resource_id=? AND locator=?""",
                (str(dst), str(dst.parent), st.st_size, st.st_mtime_ns,
                 f"{st.st_dev}:{st.st_ino}", time.time(), aid, rid, str(src)))
            if updated.rowcount != 1:
                raise ValueError("整理时资源索引发生变化")
            db.execute("UPDATE resources SET updated_at=? WHERE resource_id=?", (time.time(), rid))
    except Exception:
        # Roll back the disk move only if we still own the result and the old path is free.
        try:
            _move_verified(dst, src, published_id, digest)
        except Exception as recovery:
            raise IOError("索引写入失败且无法安全恢复，请核对两处文件") from recovery
        raise
    return method, st


def execute_organize(store: SmartLibraryStore, preview: dict, *, confirmed: bool,
                     max_items: int = 500) -> dict:
    if not confirmed:
        raise PermissionError("批量移动或改名必须先经用户确认（confirmed=True）")
    if not preview.get("ok"):
        raise ValueError("预览无效，不能执行")
    chosen = [i for i in preview.get("items", []) if i.get("ok")][:max_items]
    run_id = "org_" + uuid.uuid4().hex[:16]
    # Persist initial plan BEFORE any filesystem change so crash recovery knows the set.
    with store.tx() as db:
        db.execute("INSERT INTO organize_runs(run_id,created_at,status,plan_json,result_json) VALUES(?,?,?,?,?)",
                   (run_id, time.time(), "running",
                    json.dumps({"items": chosen, "baseDir": preview.get("baseDir", "")}, ensure_ascii=False),
                    "{}"))
    results = []
    moved_ok = failed = 0
    for it in chosen:
        entry = {"resourceId": it["resourceId"], "artifactId": it["artifactId"],
                 "src": it["src"], "target": it["target"], "status": "pending"}
        src, dst = Path(it["src"]), Path(it["target"])
        try:
            if not src.is_file() or is_temporary_file(str(src)):
                raise FileNotFoundError("源文件不存在或为临时文件")
            # Re-check base containment: destination must stay strictly inside the
            # previewed baseDir when one was specified (never escape via .. or symlink).
            if preview.get("baseDir"):
                base_p = Path(preview["baseDir"]).resolve()
                resolved_dst = dst.resolve()
                if resolved_dst == base_p or not resolved_dst.is_relative_to(base_p):
                    raise PermissionError("目标超出指定保存目录，已拒绝执行")
            # Refuse if source parent chain suddenly became a symlink.
            if src.is_symlink():
                raise PermissionError("拒绝整理符号链接")
            method, st = _move_indexed(store, it, src, dst, it.get("sourceIdentity"), it.get("sourceSha256"))
            entry.update(status="moved", method=method, postSize=st.st_size,
                         postMtimeNs=st.st_mtime_ns, postIdentity=file_identity(st), postSha256=it["sourceSha256"])
            moved_ok += 1
        except Exception as exc:  # noqa: BLE001 - record per-item failure without aborting batch
            entry.update(status="failed", error=str(exc)[:200])
            failed += 1
        results.append(entry)
        # Persist progress journal after every item (durable crash recovery).
        with store.tx() as db:
            db.execute("UPDATE organize_runs SET result_json=? WHERE run_id=?",
                       (json.dumps({"results": results}, ensure_ascii=False), run_id))
    status = "completed" if failed == 0 else "partial_failed"
    with store.tx() as db:
        db.execute("UPDATE organize_runs SET status=?, result_json=? WHERE run_id=?",
                   (status, json.dumps({"results": results}, ensure_ascii=False), run_id))
    return {"runId": run_id, "status": status, "moved": moved_ok, "failed": failed, "results": results}


def undo_organize(store: SmartLibraryStore, run_id: str, *, confirmed: bool) -> dict:
    """Undo a completed/partial organize run with strict safety checks.

    Never overwrites files created by the user after the move; never moves a file
    whose content or size changed externally after the organize operation.
    """
    if not confirmed:
        raise PermissionError("撤销批量整理需要用户确认")
    with store.lock:
        row = store.conn.execute("SELECT * FROM organize_runs WHERE run_id=?", (run_id,)).fetchone()
    if not row:
        return {"ok": False, "error": "整理记录不存在"}
    if row["status"] == "running":
        return {"ok": False, "error": "整理任务正在执行，暂不能撤销"}
    if row["status"] == "undone":
        return {"ok": False, "error": "该整理记录已撤销"}
    plan = json.loads(row["plan_json"])
    saved = json.loads(row["result_json"] or "{}")
    entries = saved.get("results") or []
    undo_results = []
    undone = skipped = 0
    for e in reversed(entries):
        if e.get("status") != "moved":
            continue
        cur_target = Path(e["target"])
        orig_src = Path(e["src"])
        item_res = {"src": str(orig_src), "target": str(cur_target), "status": ""}
        try:
            if orig_src.exists() or os.path.lexists(str(orig_src)):
                raise FileExistsError("原位置已存在其他文件，禁止覆盖，已跳过")
            if not cur_target.is_file():
                raise FileNotFoundError("当前位置文件已不存在（可能被用户移动），禁止盲目撤销")
            st = cur_target.stat()
            if st.st_size != e.get("postSize"):
                raise ValueError("文件大小在整理后发生变化，拒绝盲目撤销")
            _move_indexed(store, e, cur_target, orig_src, e.get("postIdentity"), e.get("postSha256"))
            item_res["status"] = "restored"
            undone += 1
        except Exception as exc:  # noqa: BLE001
            item_res.update(status="skipped", reason=str(exc)[:200])
            skipped += 1
        undo_results.append(item_res)
    with store.tx() as db:
        status = "undone" if undone and skipped == 0 else ("partial_undone" if undone else row["status"])
        db.execute("UPDATE organize_runs SET status=?, result_json=? WHERE run_id=?",
                   (status, json.dumps({**saved, "undoResults": undo_results}, ensure_ascii=False), run_id))
    return {"ok": True, "undone": undone, "skipped": skipped, "results": undo_results}


def reconcile_incomplete_runs(store: SmartLibraryStore, *, max_runs: int = 50) -> dict:
    """Inspect organize_runs left in 'running' state after a crash.

    Strictly read-only on disk: never deletes, moves, or overwrites any file.
    Records each unfinalized item's truthful disk state so the UI can ask the
    user how to proceed.
    """
    with store.lock:
        rows = store.conn.execute(
            "SELECT * FROM organize_runs WHERE status='running' ORDER BY created_at ASC LIMIT ?",
            (max(1, int(max_runs)),),
        ).fetchall()
    reconciled = []
    for row in rows:
        run_id = row["run_id"]
        try:
            plan = json.loads(row["plan_json"] or "{}")
            saved = json.loads(row["result_json"] or "{}")
            if not isinstance(plan, dict) or not isinstance(saved, dict):
                raise ValueError("journal root must be object")
        except ValueError:
            with store.tx() as db:
                db.execute("UPDATE organize_runs SET status='corrupt_journal' WHERE run_id=? AND status='running'", (run_id,))
            reconciled.append({"runId": run_id, "status": "corrupt_journal", "items": []})
            continue
        raw_results = saved.get("results") if isinstance(saved.get("results"), list) else []
        recorded = {r.get("artifactId"): r for r in raw_results if isinstance(r, dict) and r.get("artifactId")}
        raw_items = plan.get("items") if isinstance(plan.get("items"), list) else []
        items_report = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            aid = it.get("artifactId", "")
            prev = recorded.get(aid)
            if prev and prev.get("status") in ("moved", "failed"):
                items_report.append({
                    "artifactId": aid, "resourceId": it.get("resourceId", ""),
                    "state": prev["status"], "src": it.get("src", ""), "target": it.get("target", ""),
                })
                continue
            src_raw, dst_raw = str(it.get("src") or "").strip(), str(it.get("target") or "").strip()
            src = Path(src_raw) if src_raw else None
            dst = Path(dst_raw) if dst_raw else None
            if (src is not None and not src.is_absolute()) or (dst is not None and not dst.is_absolute()):
                state = "invalid_path_review"
            else:
                src_exists = bool(src and os.path.lexists(str(src)))
                dst_exists = bool(dst and os.path.lexists(str(dst)))
                if src_exists and not dst_exists:
                    state = "source_only"
                elif dst_exists and not src_exists:
                    state = "target_only_review"
                elif src_exists and dst_exists:
                    state = "both_exist_review"
                else:
                    state = "missing_review"
            items_report.append({
                "artifactId": aid, "resourceId": it.get("resourceId", ""),
                "state": state, "src": src_raw, "target": dst_raw,
            })
        new_saved = {**saved, "reconciled": items_report, "reconciledAt": time.time()}
        with store.tx() as db:
            cur = db.execute(
                "UPDATE organize_runs SET status='interrupted_reconciled', result_json=? WHERE run_id=? AND status='running'",
                (json.dumps(new_saved, ensure_ascii=False), run_id),
            )
        if cur.rowcount > 0:
            reconciled.append({"runId": run_id, "status": "interrupted_reconciled", "items": items_report})
    return {"count": len(reconciled), "runs": reconciled}
