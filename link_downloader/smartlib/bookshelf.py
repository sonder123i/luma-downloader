"""S05 comic bookshelf, chapter state, following and EPUB volume management.

Reuses M01–M07:
- Stable chapter identity ``(sourceId, workId, groupId, chapterId)`` — groupId and
  language are part of the key so extras, languages and versions never merge.
- ``DownloadHistory`` receipts for downloaded recognition (never filename).
- ``comics.cbz.verify_cbz`` / ``comics.epub.verify_epub`` and ExportRunner / CBZ
  writer for packaging. Never modifies an existing EPUB in place.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from .identity import comic_chapter_identity, redact_text, resource_identity

BOOK_FILTERS = (
    "all", "favorite", "following", "has_updates", "completed",
    "local", "issues", "recent_opened",
)


class BookshelfManager:
    def __init__(self, store, *, clock=time.time, download_history=None, dedup=None) -> None:
        self.store = store
        self.clock = clock
        self.download_history = download_history  # comics.download.DownloadHistory or None
        self.dedup = dedup

    # ------------------------------------------------------------------
    # Track a comic work on the bookshelf (from online book or local import)
    # ------------------------------------------------------------------
    def track_book(self, book, *, following: bool = False, favorite: bool = False,
                   subscription_id: str = "") -> str:
        work_id_src = str(book.work_id)
        chapters_meta = []
        order_map = {}
        for i, g in enumerate(book.groups or []):
            order_map[g["groupId"]] = i
        # Canonical order uses book.sort_chapters_default semantics.
        from ..comics.model import sort_chapters_default
        ordered = sort_chapters_default(book, list(book.chapters or []))
        for idx, ch in enumerate(ordered):
            chapters_meta.append({
                "key": ch.key(), "chapterId": ch.chapter_id, "groupId": ch.group_id,
                "title": ch.title or ch.chapter_id, "order": ch.order, "sortIndex": idx,
                "declaredTotal": ch.declared_total,
                "language": getattr(book, "language", "") or "zh",
                "statusText": ch.completeness if ch.pages else "",
            })
        now = self.clock()
        cover_local = ""
        if book.cover_url and not book.cover_url.startswith("http"):
            cover_local = book.cover_url
            cover_ref = ""
        else:
            cover_local = ""
            cover_ref = book.cover_url or ""
        from .identity import resource_identity
        ident = resource_identity(
            source_id=book.source_id or "local", work_key=work_id_src, item_key="main",
            content_type="comic", title=book.title, work_title=book.title, author=book.author or "",
            cover_ref=cover_ref if cover_ref.startswith("http") else "",
        )
        with self.store.tx() as db:
            wrow = db.execute("SELECT work_id, following, favorite FROM works WHERE source_id=? AND work_key=? AND account_scope=''",
                              (ident["sourceId"], ident["workKey"])).fetchone()
            wid = ident["workId"]
            if wrow is None:
                db.execute(
                    """INSERT INTO works(work_id,source_id,work_key,title,author,cover_ref,cover_local,content_type,
                       created_at,updated_at,favorite,following,status_text,language,direction,subscription_id,extra_json)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (wid, ident["sourceId"], ident["workKey"], book.title, book.author or "", cover_ref, cover_local,
                     "comic", now, now, 1 if favorite else 0, 1 if following else 0, book.status_text or "未知",
                     book.language or "zh", book.direction or "ltr", subscription_id,
                     json.dumps({"isLocal": book.source_id == "local", "declaredChapterTotal": book.declared_chapter_total,
                                 "groups": book.groups or []}, ensure_ascii=False)),
                )
            else:
                wid = wrow["work_id"]
                db.execute(
                    """UPDATE works SET title=COALESCE(NULLIF(?,''),title), author=COALESCE(NULLIF(?,''),author),
                       status_text=?, language=COALESCE(NULLIF(?,''),language), direction=COALESCE(NULLIF(?,''),direction),
                       favorite=CASE WHEN ? THEN 1 ELSE favorite END, following=CASE WHEN ? THEN 1 ELSE following END,
                       subscription_id=COALESCE(NULLIF(?,''),subscription_id), updated_at=? WHERE work_id=?""",
                    (book.title, book.author or "", book.status_text or "未知", book.language or "",
                     book.direction or "", 1 if favorite else 0, 1 if following else 0, subscription_id, now, wid),
                )
            # Merge catalog keys so partial/truncated refreshes or renamed display titles never
            # drop previously known chapters (S04/S05: renamed chapters are not new chapters).
            old_crow = db.execute("SELECT chapters_json,total_declared FROM comic_catalogs WHERE work_id=?", (wid,)).fetchone()
            old_meta_list = []
            if old_crow and old_crow["chapters_json"]:
                try:
                    old_meta_list = json.loads(old_crow["chapters_json"] or "[]")
                except ValueError:
                    old_meta_list = []
            merged_map = {c["key"]: dict(c) for c in old_meta_list if isinstance(c, dict) and c.get("key")}
            for c in chapters_meta:
                # Update display metadata but keep original stable sortIndex where applicable.
                if c["key"] in merged_map:
                    merged_map[c["key"]].update({k: v for k, v in c.items() if v is not None})
                else:
                    merged_map[c["key"]] = c
            merged_list = sorted(merged_map.values(), key=lambda x: (x.get("sortIndex", 0), x["key"]))
            eff_total = book.declared_chapter_total
            if eff_total is None and old_crow:
                eff_total = old_crow["total_declared"]
            db.execute(
                """INSERT INTO comic_catalogs(work_id,chapters_json,fetched_at,complete,total_declared) VALUES(?,?,?,?,?)
                   ON CONFLICT(work_id) DO UPDATE SET chapters_json=excluded.chapters_json, fetched_at=excluded.fetched_at,
                   complete=excluded.complete, total_declared=excluded.total_declared""",
                (wid, json.dumps(merged_list, ensure_ascii=False), now,
                 1 if book.catalog_status() == "complete" and len(merged_list) >= len(chapters_meta) else 0, eff_total),
            )
        return wid

    def ensure_placeholder_work(self, source_id: str, work_key: str, *, title: str = "", author: str = "",
                                following: bool = True, subscription_id: str = "") -> str:
        ident = resource_identity(source_id=source_id, work_key=work_key, item_key="main",
                                  content_type="comic", title=title, work_title=title, author=author)
        with self.store.tx() as db:
            db.execute(
                """INSERT INTO works(work_id,source_id,work_key,title,author,content_type,created_at,updated_at,following,subscription_id)
                   VALUES(?,?,?,?,?,'comic',?,?,?,?)
                   ON CONFLICT(work_id) DO UPDATE SET following=CASE WHEN ? THEN 1 ELSE works.following END,
                   subscription_id=COALESCE(NULLIF(?,''),works.subscription_id), title=COALESCE(NULLIF(?,''),works.title)""",
                (ident["workId"], source_id, work_key, title, author, self.clock(), self.clock(), 1 if following else 0,
                 subscription_id, 1 if following else 0, subscription_id, title),
            )
        return ident["workId"]

    # ------------------------------------------------------------------
    # Compute per-chapter shelf states from library + receipts
    # ------------------------------------------------------------------
    def _chapter_map(self, work_id: str) -> tuple[list[dict], dict]:
        crow = self.store.conn.execute("SELECT * FROM comic_catalogs WHERE work_id=?", (work_id,)).fetchone()
        wrow = self.store.conn.execute("SELECT * FROM works WHERE work_id=?", (work_id,)).fetchone()
        chapters = json.loads(crow["chapters_json"] or "[]") if crow else []
        meta = {}
        if crow:
            meta = {"fetchedAt": crow["fetched_at"], "complete": bool(crow["complete"]),
                    "totalDeclared": crow["total_declared"]}
        if wrow and not chapters:
            try:
                chapters = json.loads(wrow["extra_json"] or "{}").get("chapters") or []
            except ValueError:
                chapters = []
        # Local receipts from DownloadHistory (if supplied) supplement library DB.
        receipt_keys = set()
        receipt_products: dict[str, list[str]] = {}
        if self.download_history is not None and wrow is not None:
            src_id = wrow["source_id"]
            try:
                receipt_keys = self.download_history.downloaded_chapter_keys(src_id, wrow["work_key"])
            except Exception:  # noqa: BLE001
                receipt_keys = set()
            for rec in self.download_history.list_records()[:5000]:
                if rec.get("sourceId") == src_id and rec.get("workId") == wrow["work_key"] and rec.get("status") == "completed" and rec.get("receiptToken"):
                    for p in rec.get("products") or []:
                        if p.get("path"):
                            receipt_products.setdefault(str(p["path"]), []).append(f"{rec.get('groupId', 'main')}/{rec.get('chapterId')}")
        return chapters, {"meta": meta, "work": wrow, "receiptKeys": receipt_keys, "receiptProducts": receipt_products}

    def chapters(self, work_id: str, *, filter_text: str = "", group_id: str = "",
                 status_filter: str = "", sort_desc: bool = False) -> list[dict]:
        catalog, info = self._chapter_map(work_id)
        wrow = info["work"]
        source_id = wrow["source_id"] if wrow else ""
        work_key = wrow["work_key"] if wrow else ""
        # Gather comic resources for this work (all item_keys under work_id in resources).
        rrows = self.store.conn.execute("SELECT * FROM resources WHERE work_id=? AND content_type='comic'", (work_id,)).fetchall()
        by_item: dict[str, list] = {}
        art_by_res: dict[str, list] = {}
        if rrows:
            rids = [r["resource_id"] for r in rrows]
            for i in range(0, len(rids), 400):
                chunk = rids[i:i + 400]
                for a in self.store.conn.execute(f"SELECT * FROM artifacts WHERE resource_id IN ({','.join('?'*len(chunk))}) AND published=1", chunk):
                    art_by_res.setdefault(a["resource_id"], []).append(a)
            for r in rrows:
                by_item.setdefault(r["item_key"], []).append(r)

        out = []
        receipt_paths = info["receiptProducts"]
        for idx, c in enumerate(catalog):
            key = c["key"]
            item_key = f"ch:{key}"
            matching_rs = by_item.get(item_key) or []
            # Fallback matching by comicChapterId for legacy rows only. Never let a
            # different group/language chapter with the same chapterId match:
            # rows keyed by another ch: key or a different groupId are skipped, and
            # ambiguous legacy rows (no group metadata) only match unique chapter ids.
            if not matching_rs:
                legacy_rows = self.store.conn.execute(
                    "SELECT * FROM resources WHERE work_id=? AND content_type='comic' AND source_resource_id=?",
                    (work_id, str(c.get("chapterId")))).fetchall()
                same_cid_count = sum(1 for x in catalog
                                     if str(x.get("chapterId")) == str(c.get("chapterId")))
                for r in legacy_rows:
                    r_item = str(r["item_key"] or "")
                    if r_item.startswith("ch:"):
                        continue  # already belongs to a specific group/chapter key
                    try:
                        r_extra = json.loads(r["extra_json"] or "{}")
                    except (ValueError, TypeError):
                        r_extra = {}
                    r_group = str(r_extra.get("groupId") or "")
                    if r_group and r_group != str(c.get("groupId", "main")):
                        continue
                    if not r_group and same_cid_count > 1:
                        continue
                    matching_rs.append(r)
            best_state = "not_downloaded"
            product_path = ""
            downloaded_loc = ""
            # Check verified library artifacts first.
            for r in matching_rs:
                arts = art_by_res.get(r["resource_id"], [])
                ok_arts = [a for a in arts if a["file_state"] in ("ok", "moved", "unchecked") and a["integrity"] not in ("checksum_mismatch", "corrupt")]
                bad_arts = [a for a in arts if a["integrity"] in ("checksum_mismatch", "corrupt") or a["file_state"] in ("hash_mismatch", "content_changed")]
                if ok_arts:
                    best_state = "downloaded"
                    downloaded_loc = ok_arts[0]["locator"]
                    break
                if bad_arts:
                    best_state = "corrupt"
            if best_state == "not_downloaded" and key in info["receiptKeys"]:
                best_state = "downloaded"
                # Find a receipt product path for opening.
                for pth, ckeys in receipt_paths.items():
                    if key in ckeys and Path(pth).is_file():
                        downloaded_loc = pth
                        break
            out.append({
                "key": key, "chapterId": c.get("chapterId"), "groupId": c.get("groupId", "main"),
                "title": c.get("title", key), "order": c.get("order", idx + 1),
                "sortIndex": c.get("sortIndex", idx), "language": c.get("language", ""),
                "status": best_state, "statusText": {"downloaded": "已下载", "not_downloaded": "未下载", "corrupt": "已损坏"}[best_state],
                "locator": downloaded_loc, "declaredTotal": c.get("declaredTotal"),
            })
        # Optionally merge orphan receipt chapters not in current online catalog (e.g. special extras removed from site).
        catalog_keys = {c["key"] for c in catalog}
        for ck in sorted(info["receiptKeys"] - catalog_keys):
            gid, _, cid = ck.partition("/")
            out.append({
                "key": ck, "chapterId": cid, "groupId": gid, "title": ck + "（目录外已存章节）",
                "order": 10**9, "sortIndex": 10**9, "language": "", "status": "downloaded",
                "statusText": "已下载（不在当前在线目录）", "locator": "", "declaredTotal": None,
            })
        # Filter & sort while keeping stable key for selection.
        ft = (filter_text or "").strip().lower()
        filtered = [c for c in out
                    if (not group_id or c["groupId"] == group_id)
                    and (not status_filter or c["status"] == status_filter)
                    and (not ft or ft in c["title"].lower())]
        filtered.sort(key=lambda c: (c["sortIndex"], c["key"]), reverse=bool(sort_desc))
        return filtered

    def sync_catalog_for_subscription(self, sub_row) -> int:
        """Ensure comic catalog from subscription fetch is reflected on bookshelf."""
        import json as _json
        meta = _json.loads(sub_row["comic_work_json"] or "{}")
        work_key = str(meta.get("workId") or sub_row["url"])
        wid = self.ensure_placeholder_work(sub_row["source_id"] or "mangadex", work_key,
                                           title=meta.get("title", sub_row["title"]), author=meta.get("author", ""),
                                           following=True, subscription_id=sub_row["subscription_id"])
        cat = meta.get("chapters") or []
        now = self.clock()
        with self.store.tx() as db:
            db.execute(
                """INSERT INTO comic_catalogs(work_id,chapters_json,fetched_at,complete) VALUES(?,?,?,?)
                   ON CONFLICT(work_id) DO UPDATE SET chapters_json=excluded.chapters_json, fetched_at=excluded.fetched_at""",
                (wid, _json.dumps([{
                    "key": c["key"], "chapterId": c.get("chapterId", ""), "groupId": c.get("groupId", "main"),
                    "title": c.get("title", ""), "order": c.get("order", i), "sortIndex": i, "language": c.get("language", ""),
                } for i, c in enumerate(cat)], ensure_ascii=False), now, 1),
            )
        return wid

    # ------------------------------------------------------------------
    # Bookshelf cards
    # ------------------------------------------------------------------
    def bookshelf(self, category: str = "all", *, query: str = "") -> list[dict]:
        if category not in BOOK_FILTERS:
            category = "all"
        rows = self.store.conn.execute("SELECT * FROM works WHERE content_type='comic' ORDER BY updated_at DESC").fetchall()
        # Library ingest may have created works without comic_catalogs for downloaded CBZ only; ensure they show.
        if not rows:
            rows = self.store.conn.execute("SELECT DISTINCT w.* FROM works w JOIN resources r ON r.work_id=w.work_id WHERE r.content_type='comic' ORDER BY w.updated_at DESC").fetchall()
        out = []
        for w in rows:
            chapters = self.chapters(w["work_id"])
            dl_count = sum(1 for c in chapters if c["status"] == "downloaded")
            corrupt_count = sum(1 for c in chapters if c["status"] == "corrupt")
            total_known = len(chapters)
            # When online catalog not fetched yet, known total comes from downloaded receipts (marked known=False).
            crow = self.store.conn.execute("SELECT complete,total_declared FROM comic_catalogs WHERE work_id=?", (w["work_id"],)).fetchone()
            declared_total = crow["total_declared"] if crow else None
            catalog_complete = bool(crow["complete"]) if crow else False
            pending_count = sum(1 for c in chapters if c["status"] != "downloaded")
            missing_count = corrupt_count  # chapters confirmed missing/corrupt from catalog diff
            latest = max((c["title"] for c in chapters if c["status"] == "downloaded"), default="")
            latest_ch_title = chapters[-1]["title"] if chapters and catalog_complete else latest
            has_updates = bool(w["subscription_id"] and self.store.conn.execute(
                "SELECT fresh_count FROM subscriptions_v2 WHERE subscription_id=?", (w["subscription_id"],)
            ).fetchone() and self.store.conn.execute("SELECT fresh_count FROM subscriptions_v2 WHERE subscription_id=?", (w["subscription_id"],)).fetchone()[0] > 0)
            sub_state = None
            if w["subscription_id"]:
                sr = self.store.conn.execute("SELECT state FROM subscriptions_v2 WHERE subscription_id=?", (w["subscription_id"],)).fetchone()
                sub_state = sr[0] if sr else None
            follow_state = "暂停追更" if sub_state == "paused" and w["following"] else ("追更中" if w["following"] else "未追更")
            open_row = self.store.conn.execute("SELECT MAX(last_opened_at) AS mx FROM resources WHERE work_id=?", (w["work_id"],)).fetchone()
            last_opened = open_row["mx"] or 0 if open_row else 0
            card = {
                "workId": w["work_id"], "title": w["title"], "author": w["author"],
                "sourceId": w["source_id"], "workKey": w["work_key"], "cover": w["cover_local"] or w["cover_ref"],
                "downloadedCount": dl_count, "knownTotal": declared_total if declared_total is not None else total_known,
                "knownTotalExact": catalog_complete, "latestChapter": latest_ch_title,
                "statusText": w["status_text"] or "未知", "updateState": "有更新" if has_updates else ("已完结" if "完结" in (w["status_text"] or "") else "—"),
                "hasUpdates": has_updates, "pendingCount": pending_count if catalog_complete else 0,
                "missingCount": missing_count, "corruptCount": corrupt_count,
                "lastUpdated": w["updated_at"], "lastOpened": last_opened,
                "favorite": bool(w["favorite"]), "following": bool(w["following"]), "followState": follow_state,
                "isLocal": w["source_id"] == "local", "subscriptionId": w["subscription_id"],
                "issues": bool(corrupt_count),
            }
            ok = False
            if category == "all":
                ok = True
            elif category == "favorite":
                ok = card["favorite"]
            elif category == "following":
                ok = card["following"]
            elif category == "has_updates":
                ok = card["hasUpdates"]
            elif category == "completed":
                ok = "完结" in card["statusText"]
            elif category == "local":
                ok = card["isLocal"]
            elif category == "issues":
                ok = card["issues"]
            elif category == "recent_opened":
                ok = card["lastOpened"] > 0
            q = (query or "").strip().lower()
            if q and q not in card["title"].lower() and q not in card["author"].lower():
                ok = False
            if ok:
                out.append(card)
        if category == "recent_opened":
            out.sort(key=lambda c: c["lastOpened"], reverse=True)
        return out

    def set_book_flags(self, work_id: str, *, favorite: bool | None = None, following: bool | None = None) -> None:
        with self.store.tx() as db:
            if favorite is not None:
                db.execute("UPDATE works SET favorite=?, updated_at=? WHERE work_id=?", (1 if favorite else 0, self.clock(), work_id))
            if following is not None:
                db.execute("UPDATE works SET following=?, updated_at=? WHERE work_id=?", (1 if following else 0, self.clock(), work_id))

    def record_reader_progress(self, work_id: str, chapter_key: str, page_number: int, *, verified_receipt: bool) -> None:
        """Store reading progress ONLY from a real reader receipt; never fabricate it."""
        if not verified_receipt:
            return
        row = self.store.conn.execute("SELECT reading_progress_json FROM comic_catalogs WHERE work_id=?", (work_id,)).fetchone()
        data = json.loads(row[0] or "{}") if row else {}
        data[chapter_key] = {"page": max(1, int(page_number)), "at": self.clock()}
        with self.store.tx() as db:
            db.execute("UPDATE comic_catalogs SET reading_progress_json=? WHERE work_id=?",
                       (json.dumps(data, ensure_ascii=False), work_id))

    def reading_progress(self, work_id: str) -> dict:
        """Return stored reader receipts; UI must show '暂无阅读器进度回执' when empty."""
        row = self.store.conn.execute("SELECT reading_progress_json FROM comic_catalogs WHERE work_id=?", (work_id,)).fetchone()
        data = json.loads(row[0] or "{}") if row else {}
        return {"receiptAvailable": bool(data), "chapters": data}

    # ------------------------------------------------------------------
    # Selection, missing-only plan, range selection (S05 10.2)
    # ------------------------------------------------------------------
    def plan_chapters_action(self, work_id: str, *, action: str = "missing_only",
                             group_id: str = "", language: str = "",
                             selected_keys: list[str] | None = None,
                             range_keys: list[str] | None = None) -> dict:
        """Compute chapters to download. Only missing/corrupt unless explicit redownload."""
        chapters = self.chapters(work_id, group_id=group_id)
        if language:
            chapters = [c for c in chapters if not c["language"] or c["language"] == language]
        by_key = {c["key"]: c for c in chapters}
        chosen: list[str] = []
        reason = ""
        if action == "missing_only":
            chosen = [c["key"] for c in chapters if c["status"] != "downloaded"]
            reason = f"仅补 {len(chosen)} 个缺失/损坏章节，已下载章节不重复下载"
        elif action == "selected" and selected_keys is not None:
            seen = set()
            for k in selected_keys:
                if k in by_key and k not in seen:
                    chosen.append(k)
                    seen.add(k)
            # Within explicit selection, default still skips already-complete unless redownload requested.
            skipped_ok = sum(1 for k in chosen if by_key[k]["status"] == "downloaded")
            if skipped_ok and not (range_keys and "redownload" in action):
                chosen = [k for k in chosen if by_key[k]["status"] != "downloaded"]
            reason = f"按勾选补下 {len(chosen)} 个未完成章节"
        elif action in ("selected", "redownload") and selected_keys is None:
            chosen = []
            reason = "尚未勾选章节，未生成补下计划"
        elif action == "redownload" and selected_keys is not None:
            chosen = [k for k in selected_keys if k in by_key]
            reason = f"手动重新下载 {len(chosen)} 个指定章节（不覆盖已有成品）"
        elif action == "range" and range_keys:
            idx_map = {c["key"]: i for i, c in enumerate(chapters)}
            positions = sorted(idx_map[k] for k in range_keys if k in idx_map)
            if positions:
                rng = chapters[positions[0]: positions[-1] + 1]
                chosen = [c["key"] for c in rng if c["status"] != "downloaded"]
                reason = f"范围选择内补 {len(chosen)} 个未下载章节"
        else:
            chosen = [c["key"] for c in chapters if c["status"] != "downloaded"]
            reason = "默认补缺失章节"

        # Build (groupId, chapterId) pairs aligned with comics.plan.build_output_plan selected param.
        pairs = []
        for k in chosen:
            gid, _, cid = k.partition("/")
            pairs.append((gid, cid))
        return {"keys": chosen, "pairs": pairs, "count": len(chosen), "reason": reason}

    # ------------------------------------------------------------------
    # EPUB volume coverage and safe updates (S05 10.4)
    # ------------------------------------------------------------------
    def volume_info(self, work_id: str) -> list[dict]:
        rows = self.store.conn.execute("SELECT * FROM epub_volumes WHERE work_id=? ORDER BY created_at DESC", (work_id,)).fetchall()
        all_ch = [c["key"] for c in self.chapters(work_id)]
        out = []
        for r in rows:
            covered = json.loads(r["chapter_keys_json"] or "[]")
            uncovered = [k for k in all_ch if k not in set(covered)]
            out.append({
                "volumeId": r["volume_id"], "path": r["path"], "title": r["title"],
                "exists": Path(r["path"]).is_file(), "verified": bool(r["verified"]),
                "coveredKeys": covered, "coveredCount": len(covered), "uncoveredKeys": uncovered,
                "uncoveredCount": len(uncovered), "status": r["status"],
            })
        return out

    def plan_epub_update(self, work_id: str, *, mode: str = "append_volume", volume_id: str = "") -> dict:
        """Plan EPUB update without mutating any existing book file.

        - ``append_volume``: includes only chapters NOT in existing EPUB volumes.
        - ``rebuild_volume``: builds a NEW candidate EPUB to a staging path; after
          verification passes, user may explicitly choose to replace (old file
          renamed to .bak-<ts> or kept alongside, never overwritten blindly).
        """
        chapters = self.chapters(work_id)
        all_keys = [c["key"] for c in chapters]
        vols = self.volume_info(work_id)
        if mode == "append_volume":
            covered_all = set()
            for v in vols:
                covered_all.update(v["coveredKeys"])
            todo = [k for k in all_keys if k not in covered_all]
            reason = f"新卷仅收录尚未进入任何 EPUB 合卷的 {len(todo)} 话，原合卷保持不变"
        elif mode == "rebuild_volume":
            target_vol = next((v for v in vols if v["volumeId"] == volume_id), vols[0] if vols else None)
            todo = list(target_vol["coveredKeys"]) if target_vol else all_keys
            # Include any uncovered chapters if user wants full rebuild.
            reason = "重新合卷将输出到全新临时文件，校验通过后才提供替换选项；原有合卷默认保留"
        else:
            raise ValueError("不支持的合卷更新方式")
        pairs = [(k.partition("/")[0], k.partition("/")[2]) for k in todo]
        return {
            "mode": mode, "keys": todo, "pairs": pairs, "count": len(todo), "reason": reason,
            "stagingSuffix": f".new-{uuid.uuid4().hex[:8]}.epub",
            "preservesOriginal": True,
        }

    def finalize_epub_candidate(self, *, candidate_path: str, original_path: str | None,
                                work_id: str, chapter_keys: list[str], replace: bool = False,
                                confirmed: bool = False) -> dict:
        """Verify a newly built EPUB; only replace original after explicit confirmation."""
        from ..comics.epub import verify_epub
        cp = Path(candidate_path)
        if not cp.is_file() or cp.suffix.lower() != ".epub":
            return {"ok": False, "error": "候选 EPUB 不存在或格式不对"}
        try:
            rep = verify_epub(cp)
        except Exception as exc:  # noqa: BLE001 - ComicError and zip errors mean verification failed
            return {"ok": False, "error": f"候选 EPUB 校验未通过，原合卷保持不变：{exc}"[:200]}
        valid = bool(rep.get("ok") if isinstance(rep, dict) else rep)
        if not valid:
            return {"ok": False, "error": "候选 EPUB 校验未通过，原合卷保持不变", "report": rep}
        # Register candidate as new volume (original stays active).
        from .ingest import register_volume_coverage
        art = self.store.conn.execute("SELECT resource_id FROM resources WHERE work_id=? AND content_type='comic' LIMIT 1", (work_id,)).fetchone()
        if art is not None:
            rid = art[0]
        else:
            # Create a work-level container resource for the EPUB volume.
            cident = comic_chapter_identity("local", work_id, "volume", f"vol-{uuid.uuid4().hex[:8]}", title=cp.stem, work_title=cp.stem)
            rid = self.store.upsert_resource(cident, downloaded_at=self.clock())
        import hashlib
        aid = hashlib.sha256(f"art:{candidate_path}".encode()).hexdigest()[:32]
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO epub_volumes(volume_id,work_id,path,title,chapter_keys_json,created_at,verified,status,replaced_from) VALUES(?,?,?,?,?,?,?, 'active', '')",
                       (uuid.uuid4().hex[:32], work_id, str(cp), cp.stem, json.dumps(list(chapter_keys), ensure_ascii=False),
                        self.clock(), 1))
        if replace:
            if not confirmed or not original_path:
                return {"ok": False, "error": "替换原合卷需要明确确认；新卷已验证并单独保留"}
            orig = Path(original_path)
            if orig.resolve() == cp.resolve():
                return {"ok": False, "error": "禁止原地覆盖同一路径"}
            # Rename original to backup, then move candidate to original name (atomic on same volume).
            # Candidate is verified beforehand so original is never corrupted by partial write.
            backup = orig.with_name(orig.name + f".bak-{int(self.clock())}")
            if orig.is_file():
                orig.rename(backup)
            try:
                import shutil
                shutil.move(str(cp), str(orig))
            except Exception:
                if backup.exists() and not orig.exists():
                    backup.rename(orig)
                raise
            with self.store.tx() as db:
                db.execute("UPDATE epub_volumes SET path=?, title=? WHERE path=?", (str(orig), orig.stem, str(cp)))
                db.execute("UPDATE artifacts SET locator=? WHERE locator=?", (str(orig), str(cp)))
            return {"ok": True, "path": str(orig), "backup": str(backup) if backup.exists() else ""}
        return {"ok": True, "path": str(cp), "originalKept": True}
