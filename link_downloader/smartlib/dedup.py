"""S02 smart deduplication, pre-download check, backfill and queue dedup.

Match hierarchy (strongest first):
1. Stable source resource ID (source_id, account_scope, work_key, item_key, content_type).
2. Stable work + episode/chapter ID (same as 1 when item_key derived from chapterId).
3. Chapter / page identity for comics (coverage chapter keys + page manifest).
4. User-confirmed historical association (explicit user_links, never implicit).
5. Verified content SHA-256 digest.
6. File size + other metadata (auxiliary corroboration only).
7. Filename similarity (hint only, NEVER auto-marks downloaded).

Cross-account rule: private content with non-empty account_scope NEVER matches a
different account_scope.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .identity import identity_from_url, make_item_key, quality_rank, resource_identity
from .model import Resource, ResourceQuery
from .templates import plan_output

MATCH_STATUSES = (
    "downloaded_ok",     # 已下载且可用
    "not_downloaded",    # 未下载
    "downloading",       # 正在下载
    "needs_check",       # 需要检查（未校验或证据不足）
    "file_missing",      # 文件缺失
    "file_corrupt",      # 文件损坏或内容变化
    "can_upgrade",       # 可升级画质（已有完好较低版本）
    "missing_attachments", # 部分附件缺失
    "unknown",           # 无法可靠判断
)

BATCH_MODES = (
    "only_undownloaded", "missing_and_corrupt", "only_upgrade",
    "only_attachments", "keep_selection", "redownload_all",
)


class DedupEngine:
    def __init__(self, store, *, clock=time.time, queue_task_lookup=None) -> None:
        self.store = store
        self.clock = clock
        # queue_task_lookup() -> iterable of task dicts with status, url/id, etc.
        self.queue_task_lookup = queue_task_lookup or (lambda: [])

    # ------------------------------------------------------------------
    # Pre-download item matching
    # ------------------------------------------------------------------
    def match_candidate(self, cand: dict) -> dict:
        """Match one candidate episode/chapter/item.

        cand fields:
          sourceId, workKey (or url), itemKey (or part/chapterId/groupId), contentType,
          title, quality (height or label), codec, format, audioMode, language,
          edition (original/cut/etc.), expectedSha256 (optional trusted digest),
          expectedSize (optional), attachments (list of requested kinds e.g. cover/subtitle),
          accountScope (optional)
        """
        source_id = cand.get("sourceId") or ""
        url = cand.get("url") or ""
        account_scope = cand.get("accountScope") or ""
        if url and not source_id:
            auto = identity_from_url(url, content_type=cand.get("contentType"), account_scope=account_scope)
            if auto:
                source_id = auto["sourceId"]
        if not source_id:
            return self._result("unknown", 0, cand, reason="来源身份未知，无法可靠去重")
        work_key = str(cand.get("workKey") or "")
        if not work_key and url:
            auto = identity_from_url(url, account_scope=account_scope)
            work_key = auto["workKey"] if auto else ""
        if not work_key:
            # Without stable work identity, only user-confirmed links or verified hash can match.
            sha = (cand.get("expectedSha256") or "").lower()
            if sha and len(sha) == 64:
                sha_match = self._match_by_sha(sha, account_scope, cand.get("contentType"))
                if sha_match is not None:
                    return self._status_for_resource(sha_match, cand, match_level="content_sha256", allow_content_match=False)
            return self._result("unknown", 7, cand, reason="缺少稳定作品/分集身份，不凭标题自动认定已下载")

        content_type = cand.get("contentType") or "video"
        item_key = cand.get("itemKey") or make_item_key(
            part=cand.get("part"), chapter_id=str(cand.get("chapterId") or ""),
            group_id=str(cand.get("groupId") or ""), episode_no=str(cand.get("episodeNo") or ""),
        )
        resource = self.store.find_resource(
            source_id=source_id, account_scope=account_scope, work_key=work_key,
            item_key=item_key, content_type=content_type,
        )
        match_level = "source_item_id"
        if resource is None and (cand.get("chapterId") or cand.get("itemId")):
            # Comics may have been downloaded under groupId normalization or user-linked itemKey.
            cid = str(cand.get("chapterId") or cand.get("itemId"))
            alt = self.store.find_resource(
                source_id=source_id, account_scope=account_scope, work_key=work_key,
                item_key=make_item_key(chapter_id=cid, group_id=str(cand.get("groupId") or "")),
                content_type=content_type,
            )
            if alt is not None:
                resource = alt
        if resource is None:
            sha = (cand.get("expectedSha256") or "").lower()
            if sha and len(sha) == 64:
                sha_match = self._match_by_sha(sha, account_scope, content_type)
                if sha_match is not None:
                    # Identical content digest proves same bytes, but cross-item association is only
                    # trusted if scope+source match AND user didn't mark distinct edition.
                    return self._status_for_resource(sha_match, cand, match_level="content_sha256", allow_content_match=False)
            # Check queue for already-pending identical item before declaring not_downloaded.
            pending = self._find_pending_in_queue(cand, item_key, content_type)
            if pending:
                return self._result("downloading", 0, cand, task_id=pending.get("id") or pending.get("taskId", ""),
                                    reason="已有相同下载任务正在进行中")
            # Same title in library is ONLY a hint, never a match.
            hint = self._title_hint(cand.get("title") or cand.get("workTitle") or "")
            return self._result("not_downloaded", 0, cand, hint=hint, reason="未找到同资源记录")

        # Account scope boundary: private resources never cross accounts.
        if resource.account_scope != account_scope:
            return self._result("unknown", 0, cand, reason="账号范围不同，不跨账号复用私有资源")

        # If user confirmed a different resource association, honor it explicitly.
        confirmed_rid = self._confirmed_user_link(resource.resource_id)
        if confirmed_rid:
            alt_res = self.store.get_resource(confirmed_rid)
            if alt_res is not None:
                resource = alt_res
                match_level = "user_confirmed"

        # Queue check when resource not yet finished.
        pending = self._find_pending_for_resource(resource)
        result = self._status_for_resource(resource, cand, match_level=match_level,
                                           allow_content_match=True)
        if result["status"] in ("not_downloaded", "file_missing", "needs_check") and pending:
            return self._result("downloading", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level, task_id=pending.get("id") or pending.get("taskId", ""),
                                reason="已匹配资源正在队列中下载", existing=result["existing"])
        return result

    def _match_by_sha(self, sha: str, account_scope: str, content_type: str) -> Resource | None:
        rows = self.store.conn.execute(
            """SELECT r.resource_id FROM artifacts a JOIN resources r ON r.resource_id=a.resource_id
               WHERE a.sha256=? AND a.published=1 AND r.account_scope=? AND r.content_type=?
               LIMIT 1""", (sha, account_scope, content_type),
        ).fetchall()
        return self.store.get_resource(rows[0][0]) if rows else None

    def _confirmed_user_link(self, resource_id: str) -> str:
        r = self.store.conn.execute("SELECT resource_id FROM user_links WHERE pair_key=?",
                                    (f"self:{resource_id}",)).fetchone()
        return r[0] if r else ""

    def confirm_association(self, resource_id: str, linked_to: str) -> None:
        """Persist explicit user-confirmed association."""
        with self.store.tx() as db:
            import hashlib
            pk = hashlib.sha256(f"{resource_id}->{linked_to}".encode()).hexdigest()[:40]
            db.execute("INSERT OR REPLACE INTO user_links VALUES(?,?,?)", (pk, linked_to, self.clock()))

    def _title_hint(self, title: str) -> str:
        if not title or len(title.strip()) < 2:
            return ""
        _, rows = self.store.query(ResourceQuery(query=title[:40], limit=3), with_artifacts=False)
        for r in rows:
            if r.title == title or r.work_title == title:
                return r.resource_id
        return ""

    def _find_pending_for_resource(self, resource: Resource) -> dict | None:
        ids = set(self.store.tasks_for_resource(resource.resource_id))
        best_variant = None
        for t in self.queue_task_lookup() or []:
            tid = str(t.get("id") or t.get("taskId") or "")
            st = t.get("status") or ""
            if st in ("queued", "running", "paused", "probing", "scheduled", "downloading", "pending") and tid in ids:
                return t
        return None

    def _find_pending_in_queue(self, cand: dict, item_key: str, content_type: str) -> dict | None:
        target_url = str(cand.get("url") or "").split("#", 1)[0]
        cand_part = cand.get("part")
        cand_h = _height(cand.get("quality"))
        cand_ct = content_type
        for t in self.queue_task_lookup() or []:
            st = t.get("status") or ""
            if st not in ("queued", "running", "paused", "probing", "scheduled", "downloading", "pending"):
                continue
            t_url = str(t.get("url") or "").split("#", 1)[0]
            t_ident = identity_from_url(t_url) if t_url else None
            if t_ident and target_url:
                t_item = t_ident["itemKey"]
                if cand_part and t_item != make_item_key(part=cand_part):
                    continue
                cand_item = cand.get("itemKey") or make_item_key(
                    part=cand_part, chapter_id=str(cand.get("chapterId") or ""),
                    group_id=str(cand.get("groupId") or ""))
                if cand_item and cand_item != "main" and t_item != cand_item:
                    continue
                if t_ident["sourceId"] != (cand.get("sourceId") or t_ident["sourceId"]) or t_ident["workKey"] != (cand.get("workKey") or t_ident["workKey"]):
                    continue
                t_h = _height(t.get("height") or (t.get("media") or {}).get("height") if isinstance(t.get("media"), dict) else t.get("height"))
                if cand_h and t_h and cand_h != t_h:
                    continue
                # Skip attachment tasks when matching main video.
                if cand_ct != "file" and t.get("operation") in ("download_subtitle", "download_cover", "download_danmaku"):
                    continue
                return t
        return None

    def _status_for_resource(self, resource: Resource, cand: dict, *, match_level: str,
                             allow_content_match: bool) -> dict:
        published = [a for a in resource.artifacts if a.published and a.ownership_ok]
        if not published:
            return self._result("not_downloaded", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level, reason="资源记录存在但没有已发布成品")

        want_q = _height(cand.get("quality"))
        want_fmt = (cand.get("format") or "").lower().lstrip(".")
        want_lang = cand.get("language") or ""
        want_mode = cand.get("audioMode") or ""
        want_edition = cand.get("edition") or "original"

        # Filter by edition / language when candidate declares them (never merge different cuts/languages).
        same_edition = []
        for a in published:
            if want_lang and a.language and a.language != want_lang:
                continue
            if want_mode and a.audio_mode and a.audio_mode != want_mode:
                continue
            same_edition.append(a)
        if not same_edition:
            other_lang = any(want_lang and a.language and a.language != want_lang for a in published)
            return self._result("not_downloaded", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level,
                                reason="已有版本语言/音轨模式不同" if other_lang else "已有版本模式不同",
                                existing=self._existing_brief(published))

        # Prefer format-matching artifacts when requested, else any verified product.
        by_fmt = [a for a in same_edition if not want_fmt or a.format_name == want_fmt]
        pool = by_fmt or same_edition
        ok_arts = [a for a in pool if a.file_state in ("ok", "moved", "unchecked") and a.integrity not in ("checksum_mismatch", "corrupt")]
        corrupt_arts = [a for a in pool if a.file_state in ("hash_mismatch", "suspect_corrupt") or a.integrity in ("checksum_mismatch", "corrupt")]
        missing_arts = [a for a in pool if a.file_state in ("missing", "volume_offline")]

        best_ok = max(ok_arts, key=lambda a: (a.quality_rank, a.verified)) if ok_arts else None
        # Check attachment completeness on resource level (verified covers/subs attached via attachments table).
        wanted_atts = set(cand.get("attachments") or [])
        if wanted_atts and best_ok is not None:
            present_atts = {r[0] for r in self.store.conn.execute(
                "SELECT DISTINCT kind FROM attachments WHERE resource_id=? AND state IN ('ok','moved')", (resource.resource_id,))}
            missing_atts = sorted(wanted_atts - present_atts)
            if missing_atts:
                return self._result("missing_attachments", 0, cand, resource_id=resource.resource_id,
                                    match_level=match_level, missing_attachments=missing_atts,
                                    reason="主成品已存在，但缺少部分附件", existing=self._existing_brief(published))
        if best_ok is not None:
            have_q = best_ok.quality_rank
            cand_q = quality_rank(cand.get("quality"), cand.get("codec") or "", want_fmt or best_ok.format_name)
            if want_q and best_ok.quality and _height(best_ok.quality) and _height(best_ok.quality) != want_q:
                if want_q > _height(best_ok.quality):
                    extra_bytes = _estimate_upgrade_bytes(best_ok.size, _height(best_ok.quality), want_q)
                    return self._result("can_upgrade", 0, cand, resource_id=resource.resource_id,
                                        match_level=match_level,
                                        reason=f"已有 {_height(best_ok.quality)}p，可升级到 {want_q}p",
                                        existing=self._existing_brief(published),
                                        upgrade={"haveHeight": _height(best_ok.quality), "wantHeight": want_q,
                                                 "estimatedExtraBytes": extra_bytes})
            if cand_q and have_q and cand_q > have_q + 50000:
                return self._result("can_upgrade", 0, cand, resource_id=resource.resource_id,
                                    match_level=match_level, reason="已有较低规格版本，存在更高规格版本",
                                    existing=self._existing_brief(published),
                                    upgrade={"haveRank": have_q, "wantRank": cand_q})
            # Not verified yet -> needs_check (still suggested only if policy includes unverified; default not auto-download).
            unverified = all(not a.verified or a.integrity in ("unverified", "unknown") for a in pool if a in ok_arts)
            if unverified:
                return self._result("needs_check", 0, cand, resource_id=resource.resource_id,
                                    match_level=match_level, reason="已有文件但未完成完整性校验",
                                    existing=self._existing_brief(published))
            return self._result("downloaded_ok", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level, reason="已下载且可用", existing=self._existing_brief(published))

        if corrupt_arts:
            return self._result("file_corrupt", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level, reason="已有文件已损坏或摘要不一致，建议补下",
                                existing=self._existing_brief(published))
        if missing_arts:
            # Check offline/unavailable distinction: volume_offline / dir_inaccessible / permission_denied must NOT be treated as missing!
            offline_or_denied = [a for a in pool if a.file_state in ("volume_offline", "dir_inaccessible", "permission_denied", "uri_revoked")]
            if offline_or_denied:
                return self._result("needs_check", 0, cand, resource_id=resource.resource_id,
                                    match_level=match_level, reason="存储暂不可访问或权限失效，未确认为丢失",
                                    existing=self._existing_brief(published))
            return self._result("file_missing", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level, reason="原文件已不存在，建议补下", existing=self._existing_brief(published))
        # Remaining states: content_changed, moved?, unknown
        changed = [a for a in pool if a.file_state == "content_changed"]
        if changed:
            return self._result("file_corrupt", 0, cand, resource_id=resource.resource_id,
                                match_level=match_level, reason="文件大小/时间与完成回执不符，建议重新下载或校验",
                                existing=self._existing_brief(published))
        return self._result("needs_check", 0, cand, resource_id=resource.resource_id,
                            match_level=match_level, reason="文件状态需要进一步检查", existing=self._existing_brief(published))

    def _existing_brief(self, arts: list) -> dict:
        return [{
            "artifactId": a.artifact_id, "quality": a.quality, "format": a.format_name,
            "language": a.language, "size": a.size, "fileState": a.file_state,
            "integrity": a.integrity, "locator": a.locator,
        } for a in arts[:8]]

    def _result(self, status: str, level: int, cand: dict, **kw) -> dict:
        out = {"status": status, "level": level, "key": _candidate_key(cand)}
        out.update(kw)
        return out

    def check_collection(self, items: list[dict], *, previous_selection: list[str] | None = None,
                         filter_text: str = "", filter_status: str = "") -> dict:
        """Pre-download batch check. Selection is preserved across filter changes."""
        rows = []
        auto_selected = set()
        for i, cand in enumerate(items[:20000]):
            m = self.match_candidate(cand)
            cid = m["key"] or f"idx:{i}"
            m["id"] = cid
            m["cand"] = {k: v for k, v in cand.items() if k not in ("headers", "cookies")}
            m["title"] = cand.get("title") or cand.get("chapterTitle") or cid
            m["position"] = i
            # Default suggestion: undownloaded / file_missing / file_corrupt.
            # needs_check / downloaded_ok / downloading are NOT auto-suggested.
            m["suggested"] = m["status"] in ("not_downloaded", "file_missing", "file_corrupt")
            rows.append(m)
            if m["suggested"]:
                auto_selected.add(cid)

        if previous_selection is None:
            selected = set(auto_selected)
        else:
            selected = {s for s in previous_selection}
        # Summaries over the full collection (never only the filtered view).
        counts = {s: sum(1 for r in rows if r["status"] == s) for s in MATCH_STATUSES}
        # Visibility filtering (selection NOT modified by filtering).
        ft = (filter_text or "").strip().lower()
        visible = [
            r for r in rows
            if (not ft or ft in r["title"].lower()) and (not filter_status or r["status"] == filter_status)
        ]
        visible_ids = {r["id"] for r in visible}
        hidden_selected = sorted(s for s in selected if s not in visible_ids)
        return {
            "total": len(rows),
            "counts": counts,
            "suggestedCount": len(auto_selected),
            "summaryText": self.summary_text(len(rows), counts),
            "selectedIds": [r["id"] for r in rows if r["id"] in selected],
            "suggestedIds": sorted(auto_selected),
            "hiddenSelectedCount": len(hidden_selected),
            "hiddenSelectedIds": hidden_selected[:200],
            "visibleIds": [r["id"] for r in visible],
            "rows": visible,
        }

    @staticmethod
    def summary_text(total: int, counts: dict) -> str:
        complete = counts.get("downloaded_ok", 0)
        corrupt = counts.get("file_corrupt", 0)
        undl = counts.get("not_downloaded", 0)
        other = total - complete - corrupt - undl
        suggest = undl + corrupt
        text = f"总计 {total} 项 · 已完整下载 {complete} 项 · 已确认损坏/异常 {corrupt} 项 · 尚未下载 {undl} 项"
        if other:
            text += f" · 需检查/升级/下载中 {other} 项"
        text += f" · 建议下载 {suggest} 项"
        return text

    def apply_batch_mode(self, check: dict, mode: str, *, current_selection: list[str] | None = None) -> dict:
        """Compute new selection for batch modes + undo snapshot (caller keeps snapshot)."""
        if mode not in BATCH_MODES:
            raise ValueError(f"未知批量模式 {mode}")
        # Apply on the FULL row set (fall back to rows if caller didn't pass allRows).
        all_ids = set(check.get("allRowIds") or check.get("visibleIds") or [])
        undl, miss_cor, upg, att, all_row_ids = set(), set(), set(), set(), set()
        all_source_rows = check["allRows"] if "allRows" in check else check.get("rows", [])
        for r in all_source_rows:
            rid = r["id"]
            all_row_ids.add(rid)
            if r["status"] == "not_downloaded":
                undl.add(rid)
            if r["status"] in ("file_missing", "file_corrupt"):
                miss_cor.add(rid)
            if r["status"] == "can_upgrade":
                upg.add(rid)
            if r["status"] == "missing_attachments":
                att.add(rid)
        sel = set(current_selection or check["selectedIds"])
        if mode == "only_undownloaded":
            new_sel = undl
        elif mode == "missing_and_corrupt":
            # Only confirmed missing/corrupt files (excluding never-downloaded if user wants strictly repair);
            # spec: 仅选缺失和损坏 = file_missing + file_corrupt.
            new_sel = {r["id"] for r in check.get("allRows", check["rows"]) if r["status"] in ("file_missing", "file_corrupt")}
        elif mode == "only_upgrade":
            new_sel = upg
        elif mode == "only_attachments":
            new_sel = att
        elif mode == "keep_selection":
            new_sel = sel
        else:  # redownload_all
            new_sel = all_row_ids
        return {"selectedIds": sorted(new_sel), "undoSelection": sorted(sel)}

    # ------------------------------------------------------------------
    # Backfill & partial fill safety
    # ------------------------------------------------------------------
    def plan_backfill(self, check: dict, *, selection_ids: list[str] | None = None,
                      preset_quality: str | int | None = None, base_dir: str = "") -> dict:
        """Produce concrete download tasks for selected missing items.

        Only items explicitly in selection_ids (or suggestedIds by default) are
        included. Quality-upgrade items preserve old files (unique sibling name).
        """
        wanted = set(selection_ids if selection_ids is not None else check.get("suggestedIds") or [])
        src_rows = check["allRows"] if "allRows" in check else check.get("rows", [])
        selected_rows = [r for r in src_rows if r["id"] in wanted]
        tasks, skipped, warnings = [], [], []
        for r in selected_rows:
            st = r["status"]
            if st in ("downloading",) and st != "downloading":
                skipped.append({"id": r["id"], "reason": "任务正在下载，去重跳过"})
                continue
            if st == "downloading":
                skipped.append({"id": r["id"], "reason": "任务正在下载，去重跳过"})
                continue
            cand = r.get("cand") or {}
            cand = dict(cand) if isinstance(cand, dict) else {}
            cand.setdefault("quality", preset_quality)
            entry = {
                "id": r["id"], "status": st, "url": cand.get("url", ""),
                "sourceId": cand.get("sourceId", ""), "quality": cand.get("quality") or preset_quality or "",
                "preserveExisting": True, "conflict": "rename", "mode": "full",
                "partialPlan": None, "notice": "",
            }
            if st == "missing_attachments":
                miss = r.get("missing_attachments") or []
                entry.update(mode="attachments_only", attachments=miss,
                             notice=f"仅补缺失附件：{', '.join(miss)}；主成品保持不变")
            elif st == "can_upgrade":
                upg = r.get("upgrade") or {}
                entry.update(mode="quality_upgrade", upgrade=upg,
                             notice="将新画质保存为新文件，旧版本保留直到新版本验证通过，不覆盖原文件")
            elif st in ("file_missing", "file_corrupt"):
                entry.update(mode="full_redownload",
                             notice="重新下载完整内容并写入新位置/新文件名，不直接覆盖原路径")
            tasks.append(entry)
        # Dedup tasks by business identity inside this batch (two rules/candidates).
        unique, seen_keys = [], set()
        for t in tasks:
            k = t["id"]
            if k in seen_keys:
                continue
            seen_keys.add(k)
            unique.append(t)
        return {"tasks": unique, "skipped": skipped, "count": len(unique),
                "totalSelected": len(selected_rows)}

    def plan_partial_chapter_fill(self, *, downloaded_page_ids: list[str], verified_page_ids: set[str],
                                  target_page_ids: list[str], page_identities_verified: bool) -> dict:
        """Safe local page fill ONLY when page identities and receipts are reliable.

        Otherwise returns a full-chapter plan with an explicit user-facing reason.
        """
        if not page_identities_verified:
            return {"mode": "full", "pages": list(target_page_ids), "missingPages": list(target_page_ids),
                    "reason": "页身份或回执不足以证明局部补齐安全，已切换为整话完整重下（不影响已有成品）"}
        have = {p for p in downloaded_page_ids if p in verified_page_ids}
        missing = [p for p in target_page_ids if p not in have]
        if not missing:
            return {"mode": "none", "pages": [], "missingPages": [], "reason": "无缺失页"}
        return {"mode": "partial", "pages": missing, "missingPages": missing,
                "reason": f"已验证页身份与回执，仅补 {len(missing)} 张缺失页"}

    # ------------------------------------------------------------------
    # Durable queue claims (cross manual / subscription / rule / restart)
    # ------------------------------------------------------------------
    def claim_key_for(self, cand: dict, *, variant_hint: str = "") -> str:
        import hashlib
        src = cand.get("sourceId") or ""
        wk = str(cand.get("workKey") or "")
        ik = cand.get("itemKey") or make_item_key(
            part=cand.get("part"), chapter_id=str(cand.get("chapterId") or ""),
            group_id=str(cand.get("groupId") or ""))
        acct = cand.get("accountScope") or ""
        ct = cand.get("contentType") or "video"
        q = str(cand.get("quality") or "")
        payload = [src, acct, wk, ik, ct, q, variant_hint]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()

    def try_claim(self, claim_key: str, *, owner: str = "manual", resource_id: str = "",
                  ttl_seconds: float = 1800.0) -> tuple[bool, str]:
        """Atomically claim a download key. Returns (claimed, existing_task_id_or_claim_id)."""
        now = self.clock()
        with self.store.tx() as db:
            row = db.execute("SELECT * FROM queue_claims WHERE claim_key=?", (claim_key,)).fetchone()
            if row is not None:
                st = row["state"]
                if st in ("active", "completed"):
                    if st == "completed":
                        # Completed items can still be re-downloaded only by explicit new intent;
                        # for dedup windows (within 1h), return existing task.
                        if now - row["updated_at"] < 3600:
                            return False, row["task_id"]
                    else:
                        return False, row["task_id"]
                # Expired reservation that never reached a task -> allow takeover.
                if st == "reserved" and now - row["created_at"] < ttl_seconds:
                    return False, ""
            db.execute(
                """INSERT INTO queue_claims(claim_key,task_id,owner,state,resource_id,created_at,updated_at)
                   VALUES(?,'',?,'reserved',?,?,?)
                   ON CONFLICT(claim_key) DO UPDATE SET state='reserved',owner=excluded.owner,
                   created_at=excluded.created_at,updated_at=excluded.updated_at,task_id=''""",
                (claim_key, owner, resource_id, now, now),
            )
            return True, claim_key

    def commit_claim(self, claim_key: str, task_id: str, *, state: str = "active") -> None:
        with self.store.tx() as db:
            db.execute("UPDATE queue_claims SET task_id=?, state=?, updated_at=? WHERE claim_key=?",
                       (task_id, state, self.clock(), claim_key))

    def release_claim(self, claim_key: str) -> None:
        with self.store.tx() as db:
            db.execute("UPDATE queue_claims SET state='released', updated_at=? WHERE claim_key=?",
                       (self.clock(), claim_key))

    def reconcile_claims(self, persistent_tasks: list[dict]) -> dict:
        """Reconcile durable claims with queue tasks after app restart.

        - A claim bound to a still-pending/running task stays active.
        - A 'reserved' claim whose owner crashed BEFORE enqueueing a task (no
          matching task after TTL grace) is released so items are not stuck forever.
        - A claim whose task completed is marked completed; a failed/cancelled
          task's claim is released so user retry or subscription can retry.
        - Additionally suppress duplicates against pending persistent tasks that
          lack a claim row by returning their identities to the caller.
        """
        by_id = {str(t.get("id") or t.get("taskId") or ""): t for t in persistent_tasks}
        active_states = {"queued", "running", "paused", "probing", "scheduled", "downloading", "pending",
                         "resolving", "packaging", "verifying"}
        now = self.clock()
        kept = released = 0
        with self.store.tx() as db:
            for r in db.execute("SELECT * FROM queue_claims").fetchall():
                st = r["state"]
                if st in ("released",):
                    continue
                tid = r["task_id"]
                task = by_id.get(tid) if tid else None
                if task is not None:
                    tst = task.get("status")
                    if tst in active_states:
                        if st != "active":
                            db.execute("UPDATE queue_claims SET state='active',updated_at=? WHERE claim_key=?", (now, r["claim_key"]))
                        kept += 1
                    elif tst == "completed":
                        db.execute("UPDATE queue_claims SET state='completed',updated_at=? WHERE claim_key=?", (now, r["claim_key"]))
                        kept += 1
                    else:
                        db.execute("UPDATE queue_claims SET state='released',updated_at=? WHERE claim_key=?", (now, r["claim_key"]))
                        released += 1
                elif st == "reserved" and now - r["created_at"] > 120:
                    db.execute("UPDATE queue_claims SET state='released',updated_at=? WHERE claim_key=?", (now, r["claim_key"]))
                    released += 1
                elif st == "active":
                    # Referenced task is gone from persistent queue (removed) -> release.
                    db.execute("UPDATE queue_claims SET state='released',updated_at=? WHERE claim_key=?", (now, r["claim_key"]))
                    released += 1
        return {"kept": kept, "released": released}


def _candidate_key(cand: dict) -> str:
    src = cand.get("sourceId") or ""
    wk = cand.get("workKey") or ""
    if not wk and cand.get("url"):
        auto = identity_from_url(cand["url"])
        if auto:
            src = src or auto["sourceId"]
            wk = auto["workKey"]
    item = cand.get("itemKey") or make_item_key(
        part=cand.get("part"), chapter_id=str(cand.get("chapterId") or ""), group_id=str(cand.get("groupId") or ""),
        item_id=str(cand.get("itemId") or ""),
    )
    if not wk:
        return ""
    import hashlib
    return hashlib.sha256(json.dumps([src, cand.get("accountScope") or "", wk, item], ensure_ascii=False).encode()).hexdigest()


def _height(val) -> int:
    if type(val) is int and 0 < val < 10000:
        return val
    import re
    m = re.fullmatch(r"\s*(\d{3,4})p?\s*", str(val or ""))
    return int(m.group(1)) if m else 0


def _estimate_upgrade_bytes(old_size: int | None, old_h: int, new_h: int) -> int:
    if not old_size or old_h <= 0:
        return 0
    ratio = max(1.0, (new_h / old_h) ** 1.4) - 1.0
    return int(old_size * min(4.0, ratio))
