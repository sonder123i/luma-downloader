"""S04 unified subscription center (extends semantics, never breaks legacy).

Pure deterministic state machine over ``subscriptions_v2`` so Windows Python and
Android JVM tests share identical behavior via shared fixtures. Network fetching
is delegated to a caller-provided callable so tests use synthetic/local sources.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from .identity import canonical_url_locator, clean_id, identity_from_url, make_item_key, redact_text
from .model import ResourceQuery

FIRST_MODES = ("future_only", "import_choose", "include_existing")
ACTION_MODES = ("notify_only", "manual_pick", "auto")

CAPABILITY_DEFAULTS = {
    "supported": True, "incremental": True, "stable_id": True, "needs_auth": False,
    "safe_background": True, "reliable_publish_time": False, "allow_auto_download": True,
    "limits": "",
}


def source_capability(url: str, *, comic: bool = False) -> dict:
    """Declare capabilities honestly for a given subscription target URL."""
    host = (urlsplit(url).hostname or "").lower()
    cap = dict(CAPABILITY_DEFAULTS)
    if comic or url.startswith("syn://"):
        cap.update(incremental=False, reliable_publish_time=True, limits="漫画目录按全量稳定 chapterId 差集更新")
        return cap
    if "mangadex.org" in host or "mangadex" in url.lower():
        # Without a bound comic work the UI cannot fetch a chapter catalog; fail
        # closed here instead of claiming support and failing every 30s.
        return {
            "supported": False, "incremental": False, "stable_id": False, "needs_auth": False,
            "safe_background": False, "reliable_publish_time": False, "allow_auto_download": False,
            "limits": "漫画订阅需先绑定作品目录（comic_work）；请从漫画书架/追更入口创建",
        }
    if "bilibili.com" in host:
        path = urlsplit(url).path
        if "/space.bilibili.com/" in url or host.startswith("space.bilibili.com"):
            cap["reliable_publish_time"] = True
        elif "/favlist" in path or "favlist" in url or "medialist" in url:
            cap.update(needs_auth=True, limits="公开收藏夹可见性变化或登录失效时需重新授权")
        elif "/video/BV" in path:
            cap.update(reliable_publish_time=False, limits="分P列表无独立发布时间，按稳定 BV+分P 去重")
        return cap
    if "douyin.com" in host:
        cap.update(reliable_publish_time=False, limits="抖音公开合集仅支持稳定视频 ID 差集，分享流无高度/编码时转手动确认")
        return cap
    # Arbitrary URL is NOT assumed subscribable without verified list capability.
    return {
        "supported": False, "incremental": False, "stable_id": False, "needs_auth": False,
        "safe_background": False, "reliable_publish_time": False, "allow_auto_download": False,
        "limits": "该来源尚未验证稳定列表能力，不支持自动订阅刷新",
    }


def classify_fetch_error(text: str, status_code: int | None = None) -> str:
    t = (text or "").lower()
    if status_code == 429 or "429" in t or "rate" in t or "限流" in t or "频繁" in t:
        return "rate_limited"
    if status_code in (401, 403) or any(k in t for k in ("401", "403", "登录", "授权", "权限", "cookie", "login", "forbidden", "auth")):
        return "auth_required"
    if any(k in t for k in ("磁盘", "空间不足", "disk")):
        return "disk"
    return "waiting_network"


class SubscriptionCenter:
    """Deterministic subscription manager; caller drives clock & fetch results."""

    def __init__(self, store, *, clock=time.time, dedup=None, enqueue_fn=None,
                 preset_resolver=None, queue_lookup=None, disk_free_fn=None,
                 network_type_fn=None, notify_fn=None) -> None:
        self.store = store
        self.clock = clock
        self.dedup = dedup
        self.enqueue_fn = enqueue_fn          # fn(item: dict, opts: dict) -> dict|str taskId
        self.preset_resolver = preset_resolver  # fn(preset_id, content_type, overrides) -> params
        self.queue_lookup = queue_lookup or (lambda: [])
        self.disk_free_fn = disk_free_fn
        self.network_type_fn = network_type_fn or (lambda: "wifi")
        self.notify_fn = notify_fn or (lambda sub, items: None)
        self.global_paused = False            # global emergency switch

    # ------------------------------------------------------------------
    # CRUD & capabilities
    # ------------------------------------------------------------------
    def add(self, url: str, *, mode: str = "future_only", action_mode: str = "notify_only",
            interval_sec: int = 3600, wifi_only: bool = True, start_hour: int = 0, end_hour: int = 0,
            batch_limit: int = 3, daily_limit: int = 10, directory: str = "", preset_id: str = "",
            template: str = "", comic_work: dict | None = None, title: str = "",
            auto_start: bool = False, confirm_auto: bool = False) -> tuple[str, str]:
        """Create a subscription. Returns (subscription_id, error_message)."""
        try:
            locator = canonical_url_locator(url)
        except (ValueError, TypeError):
            return "", "订阅地址无效"
        is_comic = bool(comic_work)
        cap = source_capability(locator, comic=is_comic)
        if not cap["supported"]:
            return "", cap["limits"]
        if mode not in FIRST_MODES:
            return "", "首次订阅策略无效"
        if action_mode not in ACTION_MODES:
            return "", "自动下载策略无效"
        # Auto-download requires explicit user enable (confirm_auto or manual action after add).
        enabled = bool(auto_start)
        if enabled and action_mode == "auto" and not confirm_auto:
            return "", "开启自动下载前必须由用户明确确认"
        if not (1 <= int(batch_limit) <= int(daily_limit) <= 200) or not 0 <= start_hour <= 23 or not 0 <= end_hour <= 23:
            return "", "配额或时段范围无效"
        sub_id = uuid.uuid5(uuid.NAMESPACE_OID, f"sub2:{locator}").hex
        now = self.clock()
        with self.store.tx() as db:
            existing = db.execute("SELECT subscription_id FROM subscriptions_v2 WHERE url=?", (locator,)).fetchone()
            if existing:
                return "", "该来源已在订阅列表中"
            db.execute(
                """INSERT INTO subscriptions_v2(subscription_id,url,kind,source_id,title,cover_ref,enabled,mode,
                   action_mode,interval_sec,wifi_only,start_hour,end_hour,batch_limit,daily_limit,preset_id,
                   directory,template,state,next_due,comic_work_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sub_id, locator, "comic" if is_comic else "video_feed",
                 (urlsplit(locator).hostname or "").lower(), redact_text(title or locator)[:200],
                 (comic_work or {}).get("cover", "") if isinstance((comic_work or {}).get("cover"), str) and not str((comic_work or {}).get("cover")).startswith("http") else "",
                 1 if enabled else 0, mode, action_mode, int(interval_sec), 1 if wifi_only else 0,
                 start_hour, end_hour, batch_limit, daily_limit, preset_id, directory, template,
                 "paused" if not enabled else "ready", now if enabled else 0,
                 json.dumps(comic_work or {}, ensure_ascii=False), now, now),
            )
        return sub_id, ""

    def update(self, sub_id: str, **patch) -> str:
        allowed = {
            "action_mode": (str, lambda v: v in ACTION_MODES, "自动下载模式无效"),
            "interval_sec": (int, lambda v: 60 <= v <= 30 * 86400, "检查间隔需在 60 秒至 30 天之间"),
            "wifi_only": (bool, lambda v: True, ""),
            "start_hour": (int, lambda v: 0 <= v <= 23, "时段需在 0–23"),
            "end_hour": (int, lambda v: 0 <= v <= 23, "时段需在 0–23"),
            "batch_limit": (int, lambda v: 1 <= v <= 200, "每轮数量无效"),
            "daily_limit": (int, lambda v: 1 <= v <= 500, "每日配额无效"),
            "preset_id": (str, lambda v: len(v) <= 64, ""),
            "directory": (str, lambda v: len(v) <= 512, ""),
            "template": (str, lambda v: len(v) <= 512, ""),
        }
        row = self.get_row(sub_id)
        if row is None:
            return "订阅不存在"
        new_vals = {}
        for k, v in patch.items():
            if k not in allowed:
                continue
            typ, check, err = allowed[k]
            if not isinstance(v, typ) or not check(v):
                return err
            new_vals[k] = v
        eff_batch = new_vals.get("batch_limit", row["batch_limit"])
        eff_daily = new_vals.get("daily_limit", row["daily_limit"])
        if eff_batch > eff_daily:
            return "每轮最大条目数不能超过每日上限"
        # Turning auto on requires confirm_auto passed separately by UI.
        if new_vals.get("action_mode") == "auto" and row["action_mode"] != "auto" and not patch.get("confirm_auto", False):
            return "开启自动下载必须由用户明确确认"
        if "action_mode" in new_vals:
            new_vals.pop("confirm_auto", None)
        if new_vals.get("action_mode") == "auto" and row["action_mode"] != "auto" and patch.get("confirm_auto", False):
            # Turning auto-download ON with explicit user confirmation also enables the subscription.
            new_vals["enabled"] = 1
            if row["state"] == "paused":
                new_vals["state"] = "ready"
                new_vals["next_due"] = self.clock()
        if new_vals:
            new_vals["updated_at"] = self.clock()
            with self.store.tx() as db:
                db.execute(
                    f"UPDATE subscriptions_v2 SET {', '.join(f'{k}=?' for k in new_vals)} WHERE subscription_id=?",
                    (*new_vals.values(), sub_id),
                )
        return ""

    def action(self, sub_id: str, command: str) -> None:
        row = self.get_row(sub_id)
        if row is None:
            return
        now = self.clock()
        with self.store.tx() as db:
            if command in ("pause", "resume", "enable_auto"):
                enabled = 0 if command == "pause" else 1
                state = "paused" if command == "pause" else "ready"
                # Increment epoch on every pause/resume so in-flight fetch results from an older
                # generation are marked stale and NEVER trigger automatic downloads.
                db.execute("UPDATE subscriptions_v2 SET enabled=?, state=?, next_due=?, epoch=epoch+1, updated_at=? WHERE subscription_id=?",
                           (enabled, state, now if enabled else 0, now, sub_id))
            elif command == "check":
                db.execute("UPDATE subscriptions_v2 SET next_due=?, updated_at=? WHERE subscription_id=?", (now, now, sub_id))
            elif command == "remove":
                # Cancel subscription NEVER deletes completed files or resources.
                db.execute("DELETE FROM subscriptions_v2 WHERE subscription_id=?", (sub_id,))
                db.execute("UPDATE resources SET subscription_id='' WHERE subscription_id=?", (sub_id,))

    def import_legacy_feeds(self, legacy_path: str | Path) -> int:
        """Read-only bridge of existing subscriptions.json into unified view (opt-in call)."""
        p = Path(legacy_path)
        if not p.is_file():
            return 0
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        count = 0
        for f in data.get("feeds", [])[:500]:
            if not isinstance(f, dict) or not f.get("url"):
                continue
            # Preserve legacy semantics: baseline=True in legacy means 'future only'.
            mode = "future_only" if f.get("baseline", True) else "include_existing"
            sid, err = self.add(f["url"], mode=mode, action_mode="auto" if f.get("enabled") else "notify_only",
                                directory=f.get("directory", ""), start_hour=f.get("start", 0), end_hour=f.get("end", 0),
                                batch_limit=f.get("batch", 3), daily_limit=f.get("daily", 10),
                                auto_start=False, confirm_auto=True)
            if sid:
                count += 1
        return count

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def get_row(self, sub_id: str):
        return self.store.conn.execute("SELECT * FROM subscriptions_v2 WHERE subscription_id=?", (sub_id,)).fetchone()

    def _save_pending_items(self, sub_id: str, keys: list[str], pmap: dict) -> None:
        keep = {k: pmap[k] for k in keys if k in pmap}
        with self.store.tx() as db:
            db.execute("UPDATE subscriptions_v2 SET pending_items_json=? WHERE subscription_id=?",
                       (json.dumps(keep, ensure_ascii=False), sub_id))

    def rows(self) -> list[dict]:
        now = self.clock()
        out = []
        for r in self.store.conn.execute("SELECT * FROM subscriptions_v2 ORDER BY created_at DESC"):
            today = datetime.fromtimestamp(now).date().toordinal()
            used = r["used"] if r["day"] >= today else 0
            out.append({
                "subscriptionId": r["subscription_id"], "url": r["url"], "title": r["title"],
                "sourceId": r["source_id"], "enabled": bool(r["enabled"]), "mode": r["mode"],
                "actionMode": r["action_mode"], "intervalSec": r["interval_sec"], "wifiOnly": bool(r["wifi_only"]),
                "startHour": r["start_hour"], "endHour": r["end_hour"], "batchLimit": r["batch_limit"],
                "dailyLimit": r["daily_limit"], "usedToday": used, "presetId": r["preset_id"],
                "directory": r["directory"], "template": r["template"], "state": r["state"],
                "statusText": state_label(r["state"], r["last_error"]), "baselineDone": bool(r["baseline_done"]),
                "freshCount": r["fresh_count"], "pendingCount": len(json.loads(r["pending_ids_json"] or "[]")),
                "seenCount": len(json.loads(r["seen_ids_json"] or "[]")),
                "lastChecked": r["last_checked"], "nextDue": r["next_due"], "failures": r["failures"],
                "lastError": r["last_error"],
            })
        return out

    # ------------------------------------------------------------------
    # Fetch results & update detection
    # ------------------------------------------------------------------
    def apply_fetch_result(self, sub_id: str, result: dict, *, now: float | None = None) -> dict:
        """Apply one (possibly paginated) list fetch result.

        result keys:
          status: 'ok' | 'error' | 'empty'
          items: [{key/stableKey/url, title, publishedAt, ...}]
          pageComplete: bool (False when pagination broke partway)
          errorText: str
          confirmEmpty: bool (explicit second consecutive confirmation of empty feed)
        """
        now = self.clock() if now is None else now
        row = self.get_row(sub_id)
        if row is None:
            return {"outcome": "not_found"}
        # Epoch guard: result submitted by an in-flight check started before a pause/resume toggle.
        result_epoch = result.get("epoch")
        epoch_stale = result_epoch is not None and int(result_epoch) != int(row["epoch"] or 0)
        status = result.get("status", "ok")
        page_complete = bool(result.get("pageComplete", True))
        today = datetime.fromtimestamp(now).date().toordinal()
        used = row["used"] if row["day"] >= today else 0

        # 0) Any late result from a pre-pause/resume generation is discarded entirely:
        # never modifies seen/pending/state, never emits events, never enqueues.
        if epoch_stale:
            self._record_run(sub_id, now, "stale_ignored", 0, 0,
                             {"reason": "用户暂停/恢复前的旧轮次回调，已丢弃且未改动状态"})
            return {"outcome": "stale_ignored", "newCount": 0, "queuedCount": 0,
                    "reason": "迟到旧轮次回调已丢弃"}

        # 1) Network/auth/rate error or incomplete pagination -> NEVER commit baseline or wipe history.
        if status == "error" or not page_complete:
            err_state = classify_fetch_error(result.get("errorText", "")) if status == "error" else "waiting_network"
            failures = int(row["failures"]) + 1
            base_backoff = 1800 if err_state == "rate_limited" else 300
            retry_delay = base_backoff * (2 ** min(5, failures - 1))
            new_state = err_state if row["baseline_done"] else "needs_confirm"
            detail = "分页未完整读取，本轮不提交新基线，避免漏判" if not page_complete and status != "error" else (result.get("errorText") or err_state)
            self._record_run(sub_id, now, new_state, 0, 0, {"reason": redact_text(detail), "failures": failures})
            with self.store.tx() as db:
                db.execute(
                    """UPDATE subscriptions_v2 SET state=?, last_checked=?, next_due=?, retry_at=?, failures=?, used=?,
                       day=?, last_error=?, updated_at=? WHERE subscription_id=?""",
                    (new_state, now, now + retry_delay, now + retry_delay, failures, used, today,
                     redact_text(detail)[:200], now, sub_id),
                )
            return {"outcome": "deferred", "state": new_state, "retryAt": now + retry_delay,
                    "seenPreserved": True, "reason": detail}

        raw_items = result.get("items") or []
        # Canonicalize keys using stable business identity (never list position or title).
        items, seen_in_page = [], set()
        for it in raw_items[:50000]:
            if not isinstance(it, dict):
                continue
            stable = self._stable_key_for_item(it, row["url"], row["kind"])
            if not stable or stable in seen_in_page:
                continue
            seen_in_page.add(stable)
            items.append(dict(it, _stable=stable))

        def _safe_json(raw, default):
            try:
                val = json.loads(raw or "")
                return val if isinstance(val, type(default)) else default
            except (ValueError, TypeError):
                return default
        old_seen = set(_safe_json(row["seen_ids_json"], []))
        # Persist pending item public metadata so cross-restart picks and retries never lose URL/chapter identity.
        prev_pmeta = _safe_json(row["pending_items_json"], {})
        for it in items:
            prev_pmeta[it["_stable"]] = self._public_item_meta(it)
        # Keep bounded to last 5000 pending entries.
        if len(prev_pmeta) > 5000:
            prev_pmeta = dict(list(prev_pmeta.items())[-5000:])

        # 2) Empty response protection: a single empty list never clears subscription history.
        if not items:
            confirm_empty = bool(result.get("confirmEmpty", False))
            if old_seen and not confirm_empty:
                self._record_run(sub_id, now, "empty_suspect", 0, 0, {"previousSeen": len(old_seen)})
                with self.store.tx() as db:
                    db.execute("UPDATE subscriptions_v2 SET state='needs_confirm', last_checked=?, next_due=?, last_error=?, updated_at=? WHERE subscription_id=?",
                               (now, now + row["interval_sec"], "来源返回空列表，已保留历史基线并等待复核", now, sub_id))
                return {"outcome": "empty_suspect", "seenCount": len(old_seen), "newCount": 0}
            # Explicit confirmed empty (or genuinely empty initial source): valid empty baseline only if initial succeeded.
            if not old_seen and not row["baseline_done"]:
                self._record_run(sub_id, now, "baseline", 0, 0, {"emptyBaseline": True})
                with self.store.tx() as db:
                    db.execute(
                        """UPDATE subscriptions_v2 SET baseline_done=1, state=?, seen_ids_json='[]', fresh_count=0,
                           last_checked=?, next_due=?, retry_at=0, failures=0, last_error='', updated_at=? WHERE subscription_id=?""",
                        ("ready" if row["enabled"] else "paused", now, now + row["interval_sec"], now, sub_id),
                    )
                return {"outcome": "baseline", "seenCount": 0, "newCount": 0}
            # Confirmed empty after previously non-empty: still do NOT delete old seen (prevent mass redownload later).
            with self.store.tx() as db:
                db.execute("UPDATE subscriptions_v2 SET last_checked=?, next_due=?, state='ready', updated_at=? WHERE subscription_id=?",
                           (now, now + row["interval_sec"], now, sub_id))
            return {"outcome": "done", "newCount": 0, "seenCount": len(old_seen)}

        current_keys = {it["_stable"] for it in items}
        new_items = [it for it in items if it["_stable"] not in old_seen]

        # 3) First-run baseline policy.
        if not row["baseline_done"]:
            mode = row["mode"]
            if mode == "future_only":
                with self.store.tx() as db:
                    db.execute(
                        """UPDATE subscriptions_v2 SET baseline_done=1, seen_ids_json=?, state=?, fresh_count=0,
                           last_checked=?, next_due=?, retry_at=0, failures=0, last_error='', updated_at=? WHERE subscription_id=?""",
                        (json.dumps(sorted(current_keys), ensure_ascii=False),
                         "ready" if row["enabled"] else "paused", now, now + row["interval_sec"], now, sub_id),
                    )
                self._record_run(sub_id, now, "baseline", 0, 0, {"baselineSize": len(current_keys), "mode": mode})
                return {"outcome": "baseline", "seenCount": len(current_keys), "newCount": 0}
            elif mode == "import_choose":
                # Import catalog into pending list for user selection; NEVER auto-download them.
                all_keys = sorted(current_keys)
                with self.store.tx() as db:
                    db.execute(
                        """UPDATE subscriptions_v2 SET baseline_done=1, seen_ids_json=?, pending_ids_json=?, fresh_count=?,
                           state='needs_confirm', last_checked=?, next_due=?, updated_at=? WHERE subscription_id=?""",
                        (json.dumps(all_keys, ensure_ascii=False), json.dumps(all_keys, ensure_ascii=False),
                         len(all_keys), now, now + row["interval_sec"], now, sub_id),
                    )
                self._save_pending_items(sub_id, all_keys, prev_pmeta)
                self._store_catalog_metadata(row, items)
                self._record_run(sub_id, now, "import_choose", len(all_keys), 0, {"awaitingUserPick": True})
                return {"outcome": "import_choose", "pendingCount": len(all_keys), "newCount": 0, "queuedCount": 0}
            else:  # include_existing -> explicitly set up batch download of existing items
                if row["action_mode"] != "auto":
                    self._save_pending_items(sub_id, sorted(current_keys), prev_pmeta)
                    self._store_catalog_metadata(row, items)
                    self._record_run(sub_id, now, "needs_pick", len(current_keys), 0, {"mode": mode})
                    return {"outcome": "needs_pick", "pendingCount": len(current_keys), "newCount": 0, "queuedCount": 0}
                with self.store.tx() as db:
                    db.execute(
                        """UPDATE subscriptions_v2 SET baseline_done=1, seen_ids_json=?, pending_ids_json=?, fresh_count=?,
                           state='has_updates', last_checked=?, next_due=?, updated_at=? WHERE subscription_id=?""",
                        (json.dumps(sorted(current_keys), ensure_ascii=False), json.dumps(sorted(current_keys), ensure_ascii=False),
                         len(current_keys), now, now, now, sub_id),
                    )
                self._store_catalog_metadata(row, items)
                self._save_pending_items(sub_id, sorted(current_keys), prev_pmeta)
                return self._process_pending(dict(self.get_row(sub_id)), items, current_keys, now, day=today, used=used, explicit_import=True)

        # 4) Incremental update (by stable ID set, order-independent).
        fresh = new_items
        pending_old = [k for k in json.loads(row["pending_ids_json"] or "[]") if k in current_keys]
        pending_keys = list(dict.fromkeys(pending_old + [it["_stable"] for it in fresh]))
        new_seen = sorted(old_seen | current_keys)
        # Handle disappeared items in feed (removed from author page): never delete seen history.
        # Handle title rename: update resource/catalog display title without marking new.
        self._store_catalog_metadata(row, items)

        state = "has_updates" if (fresh or pending_keys) else ("ready" if row["enabled"] else "paused")
        action_mode = row["action_mode"]
        with self.store.tx() as db:
            db.execute(
                """UPDATE subscriptions_v2 SET seen_ids_json=?, pending_ids_json=?, fresh_count=?, state=?, last_checked=?,
                   next_due=?, retry_at=0, failures=0, last_error='', updated_at=? WHERE subscription_id=?""",
                (json.dumps(new_seen, ensure_ascii=False), json.dumps(pending_keys, ensure_ascii=False),
                 len(fresh), state, now, now + row["interval_sec"], now, sub_id),
            )
        if fresh:
            public_items = []
            for it in fresh[:50]:
                pm = self._public_item_meta(it)
                pm["stableKey"] = it["_stable"]
                public_items.append(pm)
            self.store.emit_event("subscription.updated", sub_id, {
                "count": len(fresh), "kind": row["kind"], "sourceId": row["source_id"],
                "title": row["title"],
                "keys": [it["_stable"] for it in fresh[:200]],
                "items": public_items,
            })
            if row["kind"] == "comic":
                for it in fresh[:50]:
                    meta = self._public_item_meta(it)
                    meta.update({"workId": it.get("workId") or self._comic_work_id(row),
                                 "contentType": "comic", "downloadState": "not_downloaded",
                                 "sourceId": "mangadex"})
                    self.store.emit_event("chapter_discovered", sub_id, meta)

        if action_mode == "notify_only":
            if fresh:
                self.notify_fn(dict(self.get_row(sub_id)), fresh)
            self._record_run(sub_id, now, "done_notify", len(fresh), 0, {"freshTitles": [i.get("title", "") for i in fresh[:10]]})
            return {"outcome": "notified", "newCount": len(fresh), "queuedCount": 0}

        if action_mode == "manual_pick":
            self._record_run(sub_id, now, "needs_pick", len(fresh), 0, {"pendingCount": len(pending_keys)})
            return {"outcome": "needs_pick", "newCount": len(fresh), "queuedCount": 0, "pendingCount": len(pending_keys)}

        self._save_pending_items(sub_id, pending_keys, prev_pmeta)
        # action_mode == 'auto' -> gate on budgets/window/network/disk/global pause.
        res = self._process_pending(dict(self.get_row(sub_id)), items, set(pending_keys), now, day=today, used=used)
        res["newCount"] = len(fresh)
        return res

    def _stable_key_for_item(self, it: dict, feed_url: str, kind: str) -> str:
        if it.get("chapterId"):
            work = str(it.get("workId") or kind)
            group = str(it.get("groupId") or "main")
            # Language/group separation: different language or group never merged.
            return f"ch:{group}/{it['chapterId']}" + (f":{it['language']}" if it.get("language") and it.get("language") != "zh" else "")
        if it.get("stableKey"):
            return str(it["stableKey"])[:200]
        u = str(it.get("url") or "")
        auto = identity_from_url(u) if u else None
        if auto:
            return f"{auto['sourceId']}:{auto['workKey']}:{auto['itemKey']}"
        return ""

    @staticmethod
    def _comic_work_id(row) -> str:
        try:
            return str(json.loads(row["comic_work_json"] or "{}").get("workId") or "")
        except (ValueError, TypeError):
            return ""

    @staticmethod
    def _public_item_meta(it: dict) -> dict:
        keep = {}
        for k in ("url", "title", "chapterId", "groupId", "workId", "workKey", "itemKey", "part",
                  "quality", "sourceId", "language", "order", "pageCount", "cover"):
            if k in it and it[k] is not None:
                v = it[k]
                if isinstance(v, str):
                    if k == "url":
                        # Persist a secret-free canonical locator (keeps stable identity params like ?p=2).
                        try:
                            v = canonical_url_locator(v)[:500]
                        except (ValueError, TypeError):
                            from .identity import redact_text
                            v = redact_text(v)[:500]
                    else:
                        from .identity import redact_text
                        v = redact_text(v)[:500]
                keep[k] = v
        return keep

    def _store_catalog_metadata(self, row, items: list[dict]) -> None:
        if row["kind"] != "comic" or not row["comic_work_json"]:
            return
        try:
            meta = json.loads(row["comic_work_json"] or "{}")
        except ValueError:
            meta = {}
        cat = [{"key": it["_stable"], "title": it.get("title", ""), "chapterId": it.get("chapterId", ""),
                "groupId": it.get("groupId", "main"), "language": it.get("language", ""),
                "order": it.get("order", i), "pageCount": it.get("pageCount")} for i, it in enumerate(items)]
        meta["chapters"] = cat
        meta["fetchedAt"] = self.clock()
        with self.store.tx() as db:
            db.execute("UPDATE subscriptions_v2 SET comic_work_json=?, updated_at=? WHERE subscription_id=?",
                       (json.dumps(meta, ensure_ascii=False), self.clock(), row["subscription_id"]))

    def download_selected_pending(self, sub_id: str, stable_keys: list[str], *, now: float | None = None) -> dict:
        """User explicitly checked specific pending items and clicked download."""
        now = self.clock() if now is None else now
        row = self.get_row(sub_id)
        if row is None:
            return {"queuedCount": 0}
        try:
            pending_ids = json.loads(row["pending_ids_json"] or "[]")
            if not isinstance(pending_ids, list):
                pending_ids = []
        except (ValueError, TypeError):
            pending_ids = []
        try:
            pmap = json.loads(row["pending_items_json"] or "{}")
            if not isinstance(pmap, dict):
                pmap = {}
        except (ValueError, TypeError):
            pmap = {}
        wanted = set(stable_keys) & set(pending_ids)
        items = [dict(pmap[k], _stable=k) for k in wanted if k in pmap]
        return self._process_pending(dict(row), items, wanted, now,
                                     day=datetime.fromtimestamp(now).date().toordinal(),
                                     used=row["used"], explicit_user=True)

    def _process_pending(self, row, items: list[dict], wanted_keys: set[str], now: float, *,
                         day: int, used: int, explicit_import: bool = False, explicit_user: bool = False) -> dict:
        sub_id = row["subscription_id"]
        # Global pause has priority over every trigger; subscription paused by user never auto-enqueues
        # unless the user explicitly clicked download on chosen pending items (explicit_user=True).
        if self.global_paused:
            return {"outcome": "paused_global", "queuedCount": 0}
        if not row["enabled"] and not explicit_user:
            pending_keys = list(dict.fromkeys(list(wanted_keys) + json.loads(row["pending_ids_json"] or "[]")))
            by_key = json.loads(row["pending_items_json"] or "{}")
            for it in (items or []):
                by_key[it["_stable"]] = it
            keep = {k: by_key[k] for k in pending_keys if k in by_key}
            with self.store.tx() as db:
                db.execute("UPDATE subscriptions_v2 SET pending_ids_json=?, pending_items_json=?, state='paused', updated_at=? WHERE subscription_id=?",
                           (json.dumps(pending_keys, ensure_ascii=False), json.dumps(keep, ensure_ascii=False), now, sub_id))
            return {"outcome": "paused", "queuedCount": 0, "reason": "订阅已暂停，迟到或手动检查结果只更新列表，不自动入队"}
        # Auto download when subscription enabled also requires explicit user consent at creation/update (actionMode auto already gated).
        today = datetime.fromtimestamp(now).date().toordinal()
        used = row["used"] if row["day"] >= today else 0
        # Time window.
        if row["start_hour"] != row["end_hour"] and (datetime.fromtimestamp(now).hour - row["start_hour"]) % 24 >= (row["end_hour"] - row["start_hour"]) % 24:
            return self._defer_pending(row, "window", now, "不在允许的下载时段内", day, used)
        # Wi-Fi only gate (explicit user downloads can still respect preference unless overridden; conservative: respect wifi_only).
        if row["wifi_only"] and self.network_type_fn() != "wifi":
            return self._defer_pending(row, "waiting_network", now, "当前非 Wi-Fi 网络，按设置等待", day, used)
        # Disk budget.
        target_dir = row["directory"] or (row["comic_work_json"] and "") or ""
        if target_dir:
            free = None
            if self.disk_free_fn is not None:
                free = self.disk_free_fn(target_dir)
            else:
                try:
                    import shutil
                    free = shutil.disk_usage(target_dir).free if Path(target_dir).exists() else None
                except OSError:
                    free = None
            if free is not None and free < row["disk_min_bytes"]:
                return self._defer_pending(row, "needs_confirm", now, "可用磁盘空间不足，已暂停自动入队", day, used)
        if row["state"] == "auth_required":
            return self._defer_pending(row, "auth_required", now, "需要重新授权", day, used)

        # Build item index for pending keys. If caller passed explicit wanted_keys from user pick on
        # items not in the latest page payload, retain only valid known keys.
        # Recompute `todo` only AFTER item index so fallback item entries work when cached.
        try:
            by_key = json.loads(row["pending_items_json"] or "{}")
            if not isinstance(by_key, dict):
                by_key = {}
        except (ValueError, TypeError):
            by_key = {}
        for it in (items or []):
            by_key[it["_stable"]] = it
        if not by_key and row["kind"] == "comic":
            try:
                cat = json.loads(row["comic_work_json"] or "{}").get("chapters") or []
                for c in cat:
                    by_key[c["key"]] = {**c, "_stable": c["key"]}
            except (ValueError, TypeError):
                pass
        try:
            pending_ids = json.loads(row["pending_ids_json"] or "[]")
            if not isinstance(pending_ids, list):
                pending_ids = []
        except (ValueError, TypeError):
            pending_ids = []
        pending_old = list(dict.fromkeys(pending_ids + list(wanted_keys)))
        todo = [k for k in pending_old if k in wanted_keys]
        queued, batch_done = 0, 0
        leftover = []

        for k in todo:
            # Budget check BEFORE each enqueue; items beyond budget stay pending for next round.
            if batch_done >= row["batch_limit"] or used >= row["daily_limit"]:
                leftover.append(k)
                continue
            it = by_key.get(k) or {"title": k, "_stable": k}
            ok, info = self._enqueue_one(row, it)
            if ok:
                queued += 1
                batch_done += 1
                used += 1
            elif info == "duplicate":
                # Already downloaded/queued: not pending work anymore; does not consume budget.
                continue
            else:
                leftover.append(k)
        leftover = list(dict.fromkeys(leftover))
        new_state = "has_updates" if leftover else ("ready" if row["enabled"] else "paused")
        self._save_pending_items(sub_id, leftover, by_key)
        with self.store.tx() as db:
            db.execute(
                "UPDATE subscriptions_v2 SET pending_ids_json=?, fresh_count=? , state=?, used=?, day=?, updated_at=? WHERE subscription_id=?",
                (json.dumps(leftover, ensure_ascii=False), 0 if not leftover else row["fresh_count"], new_state, used, today, self.clock(), sub_id),
            )
        self._record_run(sub_id, now, "done_auto" if not leftover else "quota", queued, queued,
                         {"leftover": len(leftover)})
        return {"outcome": new_state, "queuedCount": queued, "remaining": len(leftover), "usedToday": used}

    def _defer_pending(self, row, state, now, reason, day, used) -> dict:
        with self.store.tx() as db:
            db.execute("UPDATE subscriptions_v2 SET state=?, last_error=?, next_due=?, used=?, day=?, updated_at=? WHERE subscription_id=?",
                       (state, reason, now + min(1800, row["interval_sec"]), used, day, now, row["subscription_id"]))
        self._record_run(row["subscription_id"], now, state, 0, 0, {"reason": reason})
        return {"outcome": state, "queuedCount": 0, "reason": reason}

    def _enqueue_one(self, row, it: dict) -> tuple[bool, str]:
        # Hydrate stable business identity from the public URL so subscription
        # claims share keys with manual precheck / automation entries (no duplicate enqueue).
        raw_url = str(it.get("url") or "")
        auto = identity_from_url(raw_url) if raw_url else None
        auto_part = (auto or {}).get("episodeNo")
        part = it.get("part") if it.get("part") is not None else auto_part
        item_key = str(it.get("itemKey") or (auto or {}).get("itemKey") or "")
        work_id = str(it.get("workId") or self._comic_work_id(row) or "")
        cand = {
            "sourceId": it.get("sourceId") or (auto or {}).get("sourceId")
                or ("mangadex" if row["kind"] == "comic" else row["source_id"]),
            "workKey": it.get("workKey") or (auto or {}).get("workKey") or work_id or row["url"],
            "workId": work_id, "part": part, "itemKey": item_key,
            "chapterId": it.get("chapterId"), "groupId": it.get("groupId"),
            "language": it.get("language") or "",
            "contentType": "comic" if row["kind"] == "comic" else "video",
            "quality": it.get("quality") or "",
            "accountScope": it.get("accountScope") or "",
        }
        claim_key = None
        if self.dedup is not None:
            # Pre-check dedup (downloaded ok skips).
            m = self.dedup.match_candidate(cand)
            if m["status"] == "downloaded_ok":
                return False, "duplicate"
            claim_key = self.dedup.claim_key_for(cand)
            got, _ = self.dedup.try_claim(claim_key, owner=f"subscription:{row['subscription_id']}", ttl_seconds=3600)
            if not got:
                return False, "duplicate"
        if self.enqueue_fn is None:
            return False, "no_enqueuer"
        preset_params = self.preset_resolver(row["preset_id"], cand["contentType"], it) if self.preset_resolver else {}
        opts = {
            "directory": row["directory"], "presetId": row["preset_id"], "preset": preset_params,
            "template": row["template"], "subscriptionId": row["subscription_id"],
        }
        try:
            task = self.enqueue_fn(it, opts)
        except Exception as exc:  # noqa: BLE001
            task = None
        tid = task.get("id") or task.get("taskId") if isinstance(task, dict) else (str(task) if task else "")
        if task and tid:
            if self.dedup is not None and claim_key:
                self.dedup.commit_claim(claim_key, tid, state="active")
            return True, str(tid)
        if self.dedup is not None and claim_key:
            self.dedup.release_claim(claim_key)
        return False, "enqueue_failed"

    def due(self) -> list[str]:
        """Subscription ids eligible for a refresh check right now."""
        now = self.clock()
        rows = self.store.conn.execute("SELECT * FROM subscriptions_v2 WHERE enabled=1 AND baseline_done>=0").fetchall()
        out = []
        if self.global_paused:
            return out
        for r in rows:
            if max(r["next_due"], r["retry_at"]) > now:
                continue
            if self.network_type_fn() != "wifi" and r["wifi_only"]:
                continue
            out.append(r["subscription_id"])
        return out

    def run_history(self, sub_id: str, *, limit: int = 20) -> list[dict]:
        rows = self.store.conn.execute(
            "SELECT * FROM subscription_runs WHERE subscription_id=? ORDER BY started_at DESC LIMIT ?",
            (sub_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def _record_run(self, sub_id: str, now: float, outcome: str, added: int, queued: int, detail: dict) -> None:
        with self.store.tx() as db:
            db.execute("INSERT INTO subscription_runs(run_id,subscription_id,started_at,finished_at,outcome,added_count,queued_count,detail_json) VALUES(?,?,?,?,?,?,?,?)",
                       (uuid.uuid4().hex[:16], sub_id, now, now, outcome, added, queued, json.dumps(detail, ensure_ascii=False)))


def state_label(state: str, last_error: str = "") -> str:
    labels = {
        "ready": "正常", "has_updates": "有更新", "checking": "正在检查",
        "waiting_network": "等待网络", "auth_required": "需要授权", "rate_limited": "被限流",
        "paused": "已暂停", "source_unavailable": "来源不可用", "failing": "连续失败",
        "needs_confirm": "等待用户确认", "baseline_imported": "已建立基线",
        "quota": "已达配额", "window": "等待下载时段",
    }
    text = labels.get(state, state)
    if last_error and state in ("needs_confirm", "waiting_network", "auth_required", "rate_limited"):
        return f"{text} · {last_error[:40]}"
    return text
