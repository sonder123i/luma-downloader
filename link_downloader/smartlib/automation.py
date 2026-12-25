"""S07 visual, bounded, explainable automation rules.

NOT a script engine. Only whitelisted trigger types, condition operators and
actions exist. Unknown condition kinds always evaluate to False (conservative).

Runaway protection:
- Persistent ``processed_events`` key ``{rule_id}:{event_id}`` dedups re-delivery,
  across restarts.
- Every side effect carries causal metadata (``originRuleId``, ``depth``, ``chain``).
  A rule's own enqueue never re-triggers that same rule on task_created/download
  events; cross-rule chains (A->B->A) are cut by the seen-rule chain and max depth.
- Per-rule and global daily download budgets, batch size cap, retry budget with
  backoff, per-resource queue claims and global pause (user preference priority).
- All rules default to enabled=False; global automation switch defaults OFF.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime

from .identity import redact_text

TRIGGER_TYPES = (
    "manual", "subscription_updated", "chapter_discovered", "task_created",
    "download_succeeded", "download_failed", "file_verified", "scheduled_time",
    "network_restored", "resource_check",
)
# Event types that can be produced by rule side effects (loop-sensitive).
ACTION_DERIVED_TRIGGERS = ("task_created", "download_succeeded", "file_verified")

CONDITION_KINDS = (
    "source_is", "author_is", "work_matches", "content_type_is", "file_ext_is",
    "title_contains", "title_excludes", "size_min", "size_max", "quality_min",
    "quality_max", "download_state_is", "favorite_is", "network_is",
    "time_between", "disk_free_min", "daily_budget_below",
)

ACTION_KINDS = (
    "apply_preset", "enqueue", "set_priority", "add_tag", "add_favorite",
    "use_category_dir", "mark_pending", "notify", "retry_budget", "pause_task",
)

FORBIDDEN_ACTION_NAMES = (
    "shell", "exec", "run_command", "script", "powershell", "cmd", "bash", "python",
    "delete_file", "delete_resource", "overwrite", "upload", "send_email", "send_webhook",
    "run_downloaded", "buy", "pay",
)

RULE_TEMPLATES = [
    {
        "templateId": "tpl.comic_new_cbz", "name": "收藏漫画更新自动成 CBZ",
        "summary": "当收藏漫画出现新章节时，若该章节尚未下载，则应用漫画收藏方案加入队列",
        "trigger": {"type": "chapter_discovered", "favoriteOnly": True},
        "conditions": [{"kind": "content_type_is", "value": "comic"}, {"kind": "download_state_is", "value": "not_downloaded"}],
        "actions": [{"kind": "apply_preset", "presetId": "preset.comic_keep"}, {"kind": "enqueue"}],
    },
    {
        "templateId": "tpl.video_wifi_only", "name": "Wi-Fi 下自动下载订阅新视频",
        "summary": "当指定订阅出现新视频时，若当前为 Wi-Fi 且磁盘充足，则应用视频收藏方案入队",
        "trigger": {"type": "subscription_updated"},
        "conditions": [{"kind": "content_type_is", "value": "video"},
                       {"kind": "network_is", "value": "wifi"}, {"kind": "disk_free_min", "mb": 1024}],
        "actions": [{"kind": "apply_preset", "presetId": "preset.video_favorite"}, {"kind": "enqueue"}],
    },
    {
        "templateId": "tpl.tag_image_on_success", "name": "图片下载完成后打标签",
        "summary": "当图片下载成功时，为资源添加标签「自动收集」",
        "trigger": {"type": "download_succeeded"},
        "conditions": [{"kind": "content_type_is", "value": "image"}],
        "actions": [{"kind": "add_tag", "tags": ["自动收集"]}],
    },
    {
        "templateId": "tpl.retry_network", "name": "网络临时失败有限重试",
        "summary": "当任务因临时网络故障失败时，在当日预算内延迟重试最多 2 次",
        "trigger": {"type": "download_failed"},
        "conditions": [{"kind": "error_transient", "value": True}],
        "actions": [{"kind": "retry_budget", "maxRetries": 2, "delaySec": 120}],
    },
]

DEFAULT_LIMITS = {
    "maxDepth": 3,            # causal depth cap (hard cap 5)
    "maxItemsPerRun": 30,     # batch size cap per rule invocation
    "dailyDownloadCap": 10,   # per-rule daily enqueued tasks
    "globalDailyCap": 50,     # across all rules
    "maxRetries": 2,          # retry budget cap
}


class AutomationEngine:
    def __init__(self, store, *, clock=time.time, dedup=None, preset_store=None,
                 network_type_fn=None, disk_free_fn=None, hooks=None) -> None:
        self.store = store
        self.clock = clock
        self.dedup = dedup
        self.preset_store = preset_store
        self.network_type_fn = network_type_fn or (lambda: "wifi")
        self.disk_free_fn = disk_free_fn or (lambda path: 10**12)
        # side-effect hooks supplied by host (bridge / Android service):
        # hooks = {"enqueue": fn(item, params)->dict|None, "tag": fn(rid, tags)->None,
        #          "favorite": fn(rid, fav)->None, "notify": fn(title, body)->None,
        #          "retry": fn(task_id, delay)->bool, "pause": fn(task_ids)->None, "priority": fn(task_ids, p)->None}
        self.hooks = hooks or {}
        self.global_enabled = False   # default OFF until user explicitly enables
        self.global_paused = False    # emergency stop switch

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    def create_rule(self, name: str, trigger: dict, conditions: list[dict], actions: list[dict],
                    limits: dict | None = None, *, enabled: bool = False, position: int = 0) -> tuple[str, str]:
        err = self.validate_rule(trigger, conditions, actions)
        if err:
            return "", err
        lim = dict(DEFAULT_LIMITS)
        if isinstance(limits, dict):
            for k in DEFAULT_LIMITS:
                if k in limits and type(limits[k]) is int:
                    lim[k] = max(0, limits[k])
        lim["maxDepth"] = min(5, max(1, lim["maxDepth"]))
        rid = "rule." + uuid.uuid4().hex[:12]
        now = self.clock()
        with self.store.tx() as db:
            db.execute(
                """INSERT INTO automation_rules(rule_id,name,enabled,position,trigger_json,conditions_json,actions_json,
                   limits_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (rid, redact_text(name or "未命名规则").strip()[:60] or "未命名规则",
                 1 if enabled else 0, int(position), json.dumps(trigger, ensure_ascii=False),
                 json.dumps(conditions, ensure_ascii=False), json.dumps(actions, ensure_ascii=False),
                 json.dumps(lim, ensure_ascii=False), now, now),
            )
        return rid, ""

    def validate_rule(self, trigger: dict, conditions: list[dict], actions: list[dict]) -> str:
        if not isinstance(trigger, dict) or trigger.get("type") not in TRIGGER_TYPES:
            return "触发器类型不受支持（不支持任意脚本触发）"
        if not isinstance(conditions, list) or len(conditions) > 30:
            return "条件数量超限"
        for c in conditions:
            if not isinstance(c, dict) or c.get("kind") not in CONDITION_KINDS:
                # Unknown condition kinds are rejected at save-time (fail closed); engine also treats them False.
                return f"不支持的条件类型：{c.get('kind') if isinstance(c, dict) else c}"
        if not isinstance(actions, list) or not actions or len(actions) > 10:
            return "规则至少需要一个有效动作，且不超过 10 个"
        for a in actions:
            if not isinstance(a, dict):
                return "动作格式无效"
            kind = str(a.get("kind", "")).lower()
            if kind in FORBIDDEN_ACTION_NAMES:
                return f"禁止的高风险动作：{kind}"
            if a.get("kind") not in ACTION_KINDS:
                return f"不支持的动作类型：{a.get('kind')}"
        return ""

    def get_rule(self, rule_id: str) -> dict | None:
        r = self.store.conn.execute("SELECT * FROM automation_rules WHERE rule_id=?", (rule_id,)).fetchone()
        return self._row_rule(r) if r else None

    def _row_rule(self, r) -> dict:
        trig = json.loads(r["trigger_json"] or "{}")
        conds = json.loads(r["conditions_json"] or "[]")
        acts = json.loads(r["actions_json"] or "[]")
        lim = json.loads(r["limits_json"] or "{}")
        return {
            "ruleId": r["rule_id"], "name": r["name"], "enabled": bool(r["enabled"]),
            "position": r["position"], "trigger": trig, "conditions": conds,
            "actions": acts, "limits": lim, "lastRunAt": r["last_run_at"],
            "lastOutcome": r["last_outcome"], "summary": self.describe(trig, conds, acts, lim),
        }

    def list_rules(self) -> list[dict]:
        rows = self.store.conn.execute("SELECT * FROM automation_rules ORDER BY position ASC, created_at ASC").fetchall()
        return [self._row_rule(r) for r in rows]

    def update_rule(self, rule_id: str, *, name=None, trigger=None, conditions=None, actions=None,
                    limits=None, position=None) -> str:
        r = self.get_rule(rule_id)
        if not r:
            return "规则不存在"
        trig = trigger if trigger is not None else r["trigger"]
        conds = conditions if conditions is not None else r["conditions"]
        acts = actions if actions is not None else r["actions"]
        err = self.validate_rule(trig, conds, acts)
        if err:
            return err
        lim = dict(r["limits"])
        if limits:
            for k in DEFAULT_LIMITS:
                if k in limits and type(limits[k]) is int:
                    lim[k] = max(0, limits[k])
        lim["maxDepth"] = min(5, max(1, lim.get("maxDepth", 3)))
        with self.store.tx() as db:
            db.execute(
                """UPDATE automation_rules SET name=?, position=?, trigger_json=?, conditions_json=?, actions_json=?,
                   limits_json=?, updated_at=? WHERE rule_id=?""",
                (redact_text(name).strip()[:60] if isinstance(name, str) and name.strip() else r["name"],
                 int(position) if position is not None else r["position"],
                 json.dumps(trig, ensure_ascii=False), json.dumps(conds, ensure_ascii=False),
                 json.dumps(acts, ensure_ascii=False), json.dumps(lim, ensure_ascii=False), self.clock(), rule_id),
            )
        return ""

    def set_enabled(self, rule_id: str, enabled: bool) -> None:
        with self.store.tx() as db:
            db.execute("UPDATE automation_rules SET enabled=?, updated_at=? WHERE rule_id=?",
                       (1 if enabled else 0, self.clock(), rule_id))

    def set_order(self, ordered_ids: list[str]) -> None:
        with self.store.tx() as db:
            for pos, rid in enumerate(ordered_ids[:200]):
                db.execute("UPDATE automation_rules SET position=? WHERE rule_id=?", (pos, rid))

    def delete_rule(self, rule_id: str) -> None:
        with self.store.tx() as db:
            db.execute("DELETE FROM automation_rules WHERE rule_id=?", (rule_id,))

    def templates(self) -> list[dict]:
        return RULE_TEMPLATES

    def create_from_template(self, template_id: str, *, enabled: bool = False) -> tuple[str, str]:
        t = next((x for x in RULE_TEMPLATES if x["templateId"] == template_id), None)
        if not t:
            return "", "内置规则模板不存在"
        trig = dict(t["trigger"])
        conds = list(t["conditions"])
        # tpl.retry_network uses error_transient: map to whitelisted check via action retry budget + trigger filter.
        if trig["type"] == "download_failed" and conds and conds[0].get("kind") == "error_transient":
            # Keep condition as whitelisted marker handled in _eval_condition via 'download_state_is' value 'transient'.
            conds[0] = {"kind": "download_state_is", "value": "transient_failure"}
        return self.create_rule(t["name"], trig, conds, t["actions"], enabled=enabled)

    # ------------------------------------------------------------------
    # Explainability
    # ------------------------------------------------------------------
    def describe(self, trigger: dict, conditions: list[dict], actions: list[dict], limits: dict | None = None) -> str:
        lim = limits or DEFAULT_LIMITS
        tname = {
            "manual": "手动执行此规则",
            "subscription_updated": "某个订阅出现新内容",
            "chapter_discovered": "发现新漫画章节",
            "task_created": "新建下载任务时",
            "download_succeeded": "有下载任务成功完成",
            "download_failed": "有下载任务失败",
            "file_verified": "文件完整性校验完成",
            "scheduled_time": f"每天 {trigger.get('hour', 3):02d}:{trigger.get('minute', 0):02d} 定时检查",
            "network_restored": "网络恢复可用时",
            "resource_check": "用户主动执行资源检查时",
        }.get(trigger.get("type"), "未知触发")
        cond_parts = []
        for c in conditions:
            k = c.get("kind")
            v = c.get("value", "")
            cond_parts.append({
                "source_is": f"来源是「{v}」", "author_is": f"作者是「{v}」",
                "work_matches": f"作品包含「{v}」", "content_type_is": f"资源类型为「{self._type_cn(v)}」",
                "file_ext_is": f"文件格式为 .{str(v).lstrip('.')}", "title_contains": f"标题包含「{v}」",
                "title_excludes": f"标题不包含「{v}」", "size_min": f"大小不少于 {c.get('mb', v)} MB",
                "size_max": f"大小不超过 {c.get('mb', v)} MB", "quality_min": f"画质不低于 {v}p",
                "quality_max": f"画质不超过 {v}p", "download_state_is": "尚未拥有有效成品" if v == "not_downloaded" else f"已下载状态为「{v}」",
                "favorite_is": "已加入收藏" if v else "未加入收藏", "network_is": f"当前网络为「{'Wi-Fi' if v == 'wifi' else v}」",
                "time_between": f"时间在 {c.get('startHour', 0):02d}:00–{c.get('endHour', 24):02d}:00 之间",
                "disk_free_min": f"剩余磁盘空间不少于 {c.get('mb', 1024)} MB",
                "daily_budget_below": "今日任务预算尚未用完",
            }.get(k, f"未知条件（不触发）"))
        act_parts = []
        for a in actions:
            k = a.get("kind")
            act_parts.append({
                "apply_preset": f"应用下载方案「{a.get('presetId', '')}」", "enqueue": "加入下载队列（自动去重）",
                "set_priority": f"调整优先级为 {a.get('priority', 0)}",
                "add_tag": f"添加标签「{'、'.join(a.get('tags', []))}」",
                "add_favorite": "加入收藏", "use_category_dir": f"保存到分类目录「{a.get('category', a.get('dir', ''))}」",
                "mark_pending": "标记为待处理", "notify": "发送软件内部通知",
                "retry_budget": f"在预算内延迟重试（最多 {a.get('maxRetries', 2)} 次）",
                "pause_task": "暂停对应任务",
            }.get(k, f"不支持的动作 {k}"))
        cond_text = "，且".join(cond_parts) if cond_parts else "满足基础条件"
        act_text = "，并".join(act_parts) if act_parts else "不做任何操作"
        return f"当：{tname}\n如果：{cond_text}\n那么：{act_text}\n安全限制：最多处理 {lim.get('maxItemsPerRun', 30)} 项/次，每日最多自动下载 {lim.get('dailyDownloadCap', 10)} 项，因果链深度上限 {lim.get('maxDepth', 3)}。"

    @staticmethod
    def _type_cn(v: str) -> str:
        return {"video": "视频", "audio": "音频", "image": "图片/图集", "comic": "漫画", "pan": "网盘", "file": "普通文件"}.get(v, str(v))

    # ------------------------------------------------------------------
    # Condition evaluation with per-condition trace
    # ------------------------------------------------------------------
    def eval_conditions(self, conditions: list[dict], event: dict) -> tuple[bool, list[dict]]:
        now = self.clock()
        trace = []
        all_ok = True
        net = self.network_type_fn()
        for c in conditions:
            kind = c.get("kind")
            ok = False
            detail = ""
            try:
                if kind == "source_is":
                    ok = event.get("sourceId") == c.get("value") and bool(c.get("value"))
                elif kind == "author_is":
                    ok = event.get("author") == c.get("value") and bool(c.get("value"))
                elif kind == "work_matches":
                    v = str(c.get("value") or "")
                    ok = bool(v) and (v in str(event.get("workTitle") or event.get("title") or ""))
                elif kind == "content_type_is":
                    ok = (event.get("contentType") or event.get("kind")) == c.get("value")
                elif kind == "file_ext_is":
                    fmt = str(event.get("format") or "").lower().lstrip(".")
                    ok = bool(fmt) and fmt == str(c.get("value", "")).lower().lstrip(".")
                elif kind == "title_contains":
                    kw = str(c.get("value") or "")
                    ok = bool(kw) and kw.lower() in str(event.get("title") or "").lower()
                elif kind == "title_excludes":
                    kw = str(c.get("value") or "")
                    ok = not kw or kw.lower() not in str(event.get("title") or "").lower()
                elif kind == "size_min":
                    size = event.get("size")
                    threshold = int(c.get("mb", c.get("value", 0))) * (1024 * 1024)
                    ok = size is not None and size >= threshold
                elif kind == "size_max":
                    size = event.get("size")
                    threshold = int(c.get("mb", c.get("value", 0))) * (1024 * 1024)
                    ok = size is not None and size <= threshold
                elif kind in ("quality_min", "quality_max"):
                    from .identity import quality_rank
                    rq = quality_rank(event.get("quality"), event.get("codec", ""))
                    cq = quality_rank(c.get("value"))
                    ok = rq > 0 and (rq >= cq if kind == "quality_min" else rq <= cq)
                elif kind == "download_state_is":
                    if c.get("value") == "transient_failure":
                        err = str(event.get("errorCode") or event.get("error") or "").lower()
                        ok = event.get("transient") is True or any(x in err for x in ("timeout", "network", "reset", "503", "502", "断流", "网络"))
                    elif c.get("value") in ("not_downloaded", "missing", "undownloaded"):
                        if self.dedup is not None and event.get("resourceId"):
                            r = self.store.get_resource(event["resourceId"])
                            ok = r is None or r.summary_state() != "ok"
                        else:
                            ok = not event.get("downloaded") and event.get("downloadState") in (None, "not_downloaded", "missing")
                    else:
                        ok = (event.get("downloadState") == c.get("value")) or (event.get("downloaded") == c.get("value"))
                elif kind == "favorite_is":
                    want = bool(c.get("value"))
                    if event.get("favorite") is not None:
                        ok = bool(event.get("favorite")) == want
                    elif event.get("resourceId"):
                        r = self.store.get_resource(event["resourceId"])
                        ok = (bool(r.favorite) if r else False) == want
                    else:
                        ok = False  # unknown -> conservative
                elif kind == "network_is":
                    want = c.get("value")
                    ok = net == want or (want == "wifi" and net in ("wifi", "unmetered"))
                elif kind == "time_between":
                    sh = int(c.get("startHour", 0))
                    eh = int(c.get("endHour", 24))
                    h = datetime.fromtimestamp(now).hour
                    ok = ((h - sh) % 24) < ((eh - sh) % 24) if sh != eh else True
                elif kind == "disk_free_min":
                    mb = int(c.get("mb", c.get("value", 1024)))
                    path = event.get("directory") or event.get("saveDir") or ""
                    free = self.disk_free_fn(path)
                    ok = free is not None and free >= mb * 1024 * 1024
                elif kind == "daily_budget_below":
                    lim = int(c.get("limit", c.get("value", DEFAULT_LIMITS["dailyDownloadCap"])))
                    used = self._today_rule_enqueued(event.get("_ruleId", ""))
                    ok = used < lim
                else:
                    # Unknown condition -> conservative False (never accidentally triggers).
                    ok = False
                    detail = "未知条件保守判定为不通过"
            except Exception as exc:  # noqa: BLE001
                ok = False
                detail = f"条件计算异常保守拒绝: {exc}"[:80]
            trace.append({"kind": kind, "pass": bool(ok), "note": detail})
            if not ok:
                all_ok = False
        return all_ok, trace

    # ------------------------------------------------------------------
    # Event handling (dry_run for test runs / previews)
    # ------------------------------------------------------------------
    def dispatch(self, event_type: str, event: dict, *, event_id: str = "", dry_run: bool = False,
                 rule_ids: list[str] | None = None, allow_disabled: bool = False) -> dict:
        if event_type not in TRIGGER_TYPES:
            return {"ok": False, "error": f"不支持的触发类型 {event_type}", "results": []}
        if not dry_run and (not self.global_enabled or self.global_paused):
            return {"ok": True, "skipped": "automation_disabled_or_paused", "results": []}
        now = self.clock()
        eid = event_id or str(event.get("eventId") or uuid.uuid4().hex)
        depth = int(event.get("depth") or 0)
        origin_rule = str(event.get("originRuleId") or "")
        chain = list(event.get("causalChain") or [])
        if depth > 5:
            return {"ok": True, "skipped": "max_causal_depth", "results": []}

        rules = self.list_rules()
        results = []
        for r in rules:
            if rule_ids is not None and r["ruleId"] not in rule_ids:
                continue
            if not allow_disabled and not r["enabled"]:
                continue
            trig = r["trigger"]
            if trig.get("type") != event_type:
                continue
            # Subscription-specific trigger filter.
            if trig.get("subscriptionId") and event.get("subscriptionId") != trig["subscriptionId"]:
                continue
            if trig.get("favoriteOnly") and not event.get("favorite"):
                # Also check work favorite for comic catalog events.
                if not self._is_work_favorite(event.get("workId")):
                    continue

            # Loop guard 1: never let a rule re-trigger itself from its own side effects.
            if event_type in ACTION_DERIVED_TRIGGERS and (origin_rule == r["ruleId"] or r["ruleId"] in chain):
                results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": False,
                                "outcome": "loop_guard_self", "reason": "该事件由本规则（或其因果链中的规则）产生，已阻止自动循环"})
                continue
            # Loop guard 2: cross-rule cycle via causal chain set (A->B->A).
            if r["ruleId"] in chain:
                results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": False,
                                "outcome": "loop_guard_chain", "reason": "规则间循环触发链已拦截"})
                continue
            max_depth = min(5, int(r["limits"].get("maxDepth", 3)))
            if depth >= max_depth:
                results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": False,
                                "outcome": "max_depth_reached", "reason": f"已达到因果链深度上限 {max_depth}"})
                continue

            # Event uniqueness dedup persisted across restarts (skipped for dry_run).
            dedup_key = f"{r['ruleId']}:{eid}"
            if not dry_run:
                if not self.store.claim_event_id(dedup_key):
                    results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": False,
                                    "outcome": "duplicate_event", "reason": "同一事件已处理过（含应用重启后），不再重复执行"})
                    continue

            passed, trace = self.eval_conditions(r["conditions"], event)
            if not passed:
                if not dry_run:
                    self._record_run(r["ruleId"], eid, now, 0, "not_matched", {"trace": trace})
                    self._touch_last_run(r["ruleId"], now, "not_matched")
                results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": False,
                                "outcome": "conditions_not_met", "trace": trace,
                                "explanation": self._explain_fail(trace)})
                continue

            # Budgets before executing actions.
            cap = int(r["limits"].get("dailyDownloadCap", DEFAULT_LIMITS["dailyDownloadCap"]))
            gcap = int(r["limits"].get("globalDailyCap", DEFAULT_LIMITS["globalDailyCap"]))
            today_used = self._today_rule_enqueued(r["ruleId"])
            global_used = self._today_global_enqueued()
            wants_enqueue = any(a.get("kind") == "enqueue" for a in r["actions"])
            if wants_enqueue and (today_used >= cap or global_used >= gcap):
                msg = f"已达当日下载预算（本规则 {today_used}/{cap}，全局 {global_used}/{gcap}）"
                if not dry_run:
                    self._record_run(r["ruleId"], eid, now, 1, "budget_limited", {"reason": msg})
                    self._touch_last_run(r["ruleId"], now, "budget_limited")
                results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": True,
                                "outcome": "budget_limited", "reason": msg})
                continue

            items = event.get("items")
            if isinstance(items, list):
                items = items[: min(int(r["limits"].get("maxItemsPerRun", 30)), 100)]
            else:
                items = [event]
            out = self._execute_actions(r, event, items, dry_run=dry_run, eid=eid, depth=depth, chain=chain)
            outcome = "dry_run_ok" if dry_run else out["outcome"]
            if not dry_run:
                self._record_run(r["ruleId"], eid, now, 1, outcome, {**out, "trace": trace})
                self._touch_last_run(r["ruleId"], now, outcome)
            results.append({"ruleId": r["ruleId"], "name": r["name"], "matched": True, "outcome": outcome,
                            "trace": trace, "explanation": self._explain_pass(trace),
                            "plannedActions": out.get("planned", []), "effects": out.get("effects", []),
                            "saveDir": out.get("saveDir", ""), "howToStop": "在自动化页将该规则开关关闭，或点击「全局暂停自动化」"})
        return {"ok": True, "eventId": eid, "dryRun": dry_run, "results": results}

    def test_run_rule(self, rule_id: str, sample_event: dict | None = None) -> dict:
        """Dry-run using a synthetic sample; NEVER produces real side effects."""
        r = self.get_rule(rule_id)
        if not r:
            return {"ok": False, "error": "规则不存在"}
        sample = sample_event or default_sample_for_trigger(r["trigger"]["type"])
        return self.dispatch(r["trigger"]["type"], dict(sample), event_id="dryrun-" + uuid.uuid4().hex,
                             dry_run=True, rule_ids=[rule_id], allow_disabled=True)

    def _execute_actions(self, rule: dict, event: dict, items: list[dict], *, dry_run: bool,
                         eid: str, depth: int, chain: list[str]) -> dict:
        rid = rule["ruleId"]
        params = dict(event.get("preset") or {})
        planned, effects = [], []
        save_dir = event.get("directory") or event.get("saveDir") or ""
        outcome = "executed"
        enqueued = 0
        ctx_event_id = f"{rid}:{eid}"
        new_chain = list(chain) + [rid]
        next_depth = depth + 1

        for a in rule["actions"]:
            kind = a["kind"]
            if kind == "apply_preset":
                pid = a.get("presetId", "")
                preset_params = {}
                if self.preset_store is not None and pid:
                    p = self.preset_store.get(pid)
                    if p:
                        preset_params = p["params"]
                params.update(preset_params)
                if pid:
                    params["presetId"] = pid
                planned.append({"kind": kind, "presetId": pid, "params": params})
            elif kind == "use_category_dir":
                cat = a.get("category") or a.get("dir") or ""
                save_dir = f"{save_dir}/{cat}".strip("/") if save_dir and not cat.startswith(("/", "\\")) else (cat or save_dir)
                planned.append({"kind": kind, "saveDir": save_dir})
            elif kind == "enqueue":
                target_items = []
                for it in items[: int(rule["limits"].get("maxItemsPerRun", 30))]:
                    merged_it = dict(event, **it) if isinstance(it, dict) else event
                    target_items.append(merged_it)
                planned.append({"kind": "enqueue", "count": len(target_items),
                                "items": [{"title": x.get("title", ""), "url": x.get("url", "")} for x in target_items[:10]],
                                "saveDir": save_dir, "params": params})
                if not dry_run and self.hooks.get("enqueue"):
                    for x in target_items:
                        # Per-resource dedup via DedupEngine.claims when available.
                        claim = None
                        if self.dedup is not None:
                            cand = {
                                "sourceId": x.get("sourceId", ""), "workKey": x.get("workKey") or "",
                                "part": x.get("part"), "chapterId": x.get("chapterId"), "groupId": x.get("groupId"),
                                "quality": params.get("maxHeight") or x.get("quality") or "",
                                "contentType": x.get("contentType") or rule["trigger"].get("contentType") or "video",
                            }
                            if not cand["workKey"] and cand["chapterId"]:
                                cand["workKey"] = str(event.get("workId") or "")
                            claim = self.dedup.claim_key_for(cand)
                            ok_c, _ = self.dedup.try_claim(claim, owner=f"rule:{rid}")
                            if not ok_c:
                                effects.append({"kind": "enqueue", "skipped": "queue_duplicate"})
                                continue
                        # Stamp causal origin so future task_created/download events can identify this rule.
                        opts = dict(params, saveDir=save_dir, originRuleId=rid, depth=next_depth,
                                    causalChain=new_chain, causationEventId=ctx_event_id)
                        try:
                            res = self.hooks["enqueue"](x, opts)
                        except Exception as exc:  # noqa: BLE001
                            res = None
                            effects.append({"kind": "enqueue", "error": str(exc)[:100]})
                            if claim and self.dedup:
                                self.dedup.release_claim(claim)
                            continue
                        tid = (res.get("id") or res.get("taskId")) if isinstance(res, dict) else (str(res) if res else "")
                        if tid:
                            enqueued += 1
                            if claim and self.dedup:
                                self.dedup.commit_claim(claim, tid, state="active")
                            effects.append({"kind": "enqueue", "taskId": tid})
                            # Feed derived task_created event with causal lineage for loop accounting.
                            self._emit_internal_causal_event("task_created", {
                                **x, "taskId": tid, "originRuleId": rid, "depth": next_depth,
                                "causalChain": new_chain, "causationEventId": ctx_event_id,
                            })
                        else:
                            if claim and self.dedup:
                                self.dedup.release_claim(claim)
                elif dry_run:
                    enqueued = len(target_items)  # simulated count only in preview label
            elif kind in ("add_tag", "add_favorite", "set_priority", "mark_pending", "pause_task", "retry_budget", "notify"):
                desc = dict(a)
                desc["targetCount"] = len(items)
                planned.append(desc)
                if dry_run:
                    continue
                if kind == "add_tag" and self.hooks.get("tag"):
                    rids = [it.get("resourceId") or event.get("resourceId")] if len(items) <= 1 else [x.get("resourceId") for x in items]
                    rids = [x for x in rids if x]
                    if rids:
                        try:
                            self.hooks["tag"](rids, a.get("tags") or [])
                            effects.append({"kind": kind, "count": len(rids)})
                        except Exception as exc:  # noqa: BLE001
                            effects.append({"kind": kind, "error": str(exc)[:100]})
                elif kind == "add_favorite" and self.hooks.get("favorite"):
                    rids = [x.get("resourceId") for x in items if x.get("resourceId")] or ([event["resourceId"]] if event.get("resourceId") else [])
                    if rids:
                        self.hooks["favorite"](rids, True)
                        effects.append({"kind": kind, "count": len(rids)})
                elif kind == "notify" and self.hooks.get("notify"):
                    msg = redact_text(a.get("message") or event.get("title") or "自动化规则触发")[:200]
                    self.hooks["notify"](rule["name"], msg)
                    effects.append({"kind": kind})
                elif kind == "retry_budget" and self.hooks.get("retry"):
                    tid = event.get("taskId") or event.get("id")
                    max_r = min(int(a.get("maxRetries", 2)), int(rule["limits"].get("maxRetries", 2)), 5)
                    retry_key = f"retries:{tid}:{a.get('windowDay', datetime.fromtimestamp(self.clock()).date().toordinal())}"
                    # Persistent retry budget tracked via processed_events-like counter table or event_log count.
                    used_retries = self._retry_count(tid)
                    if tid and used_retries < max_r:
                        delay = int(a.get("delaySec", 120)) * (2 ** used_retries)
                        accepted = False
                        try:
                            accepted = bool(self.hooks["retry"](tid, delay))
                        except Exception:
                            accepted = False
                        if accepted:
                            self._bump_retry_count(tid)
                            effects.append({"kind": kind, "taskId": tid, "attempt": used_retries + 1, "delaySec": delay})
                        else:
                            effects.append({"kind": kind, "skipped": "retry_hook_rejected"})
                    else:
                        effects.append({"kind": kind, "skipped": "retry_budget_exhausted"})
                elif kind in ("set_priority", "pause_task") and self.hooks.get("priority" if kind == "set_priority" else "pause"):
                    tids = [x.get("taskId") or x.get("id") for x in items if (x.get("taskId") or x.get("id"))]
                    if not tids and event.get("taskId"):
                        tids = [event["taskId"]]
                    if tids:
                        if kind == "set_priority":
                            self.hooks["priority"](tids, int(a.get("priority", 0)))
                        else:
                            # User pause preference has priority over automation resume; pause is always safe.
                            self.hooks["pause"](tids)
                        effects.append({"kind": kind, "count": len(tids)})
        # For dry_run, label simulated enqueues clearly in effects.
        if dry_run and any(p["kind"] == "enqueue" for p in planned):
            effects.append({"kind": "simulated", "note": "试运行未产生任何真实下载或文件改动"})
        return {"outcome": "dry_run_ok" if dry_run else "executed", "planned": planned,
                "effects": effects, "enqueued": enqueued if not dry_run else 0, "saveDir": save_dir}

    def _emit_internal_causal_event(self, event_type: str, ev: dict) -> None:
        """Emit a side-effect-derived event into subscribed rule handlers.

        Uses a deterministic event id derived from causation so the same enqueue
        replay cannot re-trigger rules twice.
        """
        if not self.global_enabled or self.global_paused:
            return
        causal_id = f"derived:{ev.get('causationEventId')}:{ev.get('taskId')}:{event_type}"
        self.dispatch(event_type, ev, event_id=causal_id, dry_run=False, allow_disabled=False)

    # ------------------------------------------------------------------
    # Helpers: budgets, runs history, work favorite
    # ------------------------------------------------------------------
    def _today_rule_enqueued(self, rule_id: str) -> int:
        day_start = datetime.fromtimestamp(self.clock()).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        row = self.store.conn.execute(
            "SELECT COUNT(*) FROM rule_runs WHERE rule_id=? AND started_at>=? AND outcome='executed'",
            (rule_id, day_start)).fetchone()
        # Count actual enqueued tasks via resource_links? Use detail json sum of enqueued.
        runs = self.store.conn.execute(
            "SELECT detail_json FROM rule_runs WHERE rule_id=? AND started_at>=? AND outcome='executed'",
            (rule_id, day_start)).fetchall()
        return sum(int(json.loads(r[0] or "{}").get("enqueued", 0)) for r in runs)

    def _today_global_enqueued(self) -> int:
        day_start = datetime.fromtimestamp(self.clock()).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        runs = self.store.conn.execute("SELECT detail_json FROM rule_runs WHERE started_at>=? AND outcome='executed'", (day_start,)).fetchall()
        return sum(int(json.loads(r[0] or "{}").get("enqueued", 0)) for r in runs)

    def _retry_count(self, task_id: str) -> int:
        if not task_id:
            return 99
        day = datetime.fromtimestamp(self.clock()).date().toordinal()
        # Store retry counters in migration bookkeeping table keyed by name.
        m = self.store.get_migration(f"retry:{day}:{task_id}")
        try:
            return int(json.loads(m.get("stats_json") or "{}").get("n", 0))
        except (ValueError, TypeError):
            return 0

    def _bump_retry_count(self, task_id: str) -> None:
        day = datetime.fromtimestamp(self.clock()).date().toordinal()
        n = self._retry_count(task_id) + 1
        self.store.save_migration(f"retry:{day}:{task_id}", cursor=str(n), done=False, stats={"n": n})

    def _is_work_favorite(self, work_id: str) -> bool:
        if not work_id:
            return False
        r = self.store.conn.execute(
            "SELECT favorite FROM works WHERE work_id=? OR work_key=? LIMIT 1", (work_id, work_id)).fetchone()
        return bool(r and r[0])

    def _record_run(self, rule_id: str, event_id: str, started: float, matched: int, outcome: str, detail: dict) -> None:
        with self.store.tx() as db:
            db.execute("INSERT INTO rule_runs(run_id,rule_id,event_id,started_at,matched,outcome,detail_json) VALUES(?,?,?,?,?,?,?)",
                       (uuid.uuid4().hex[:16], rule_id, event_id, started, matched, outcome,
                        json.dumps({"originRule": detail.get("originRule"), "plannedCount": len(detail.get("planned") or []),
                                    "enqueued": detail.get("enqueued", 0), "reason": detail.get("reason", "")}, ensure_ascii=False)))

    def _touch_last_run(self, rule_id: str, ts: float, outcome: str) -> None:
        with self.store.tx() as db:
            db.execute("UPDATE automation_rules SET last_run_at=?, last_outcome=? WHERE rule_id=?", (ts, outcome, rule_id))

    def runs(self, rule_id: str = "", *, limit: int = 50) -> list[dict]:
        if rule_id:
            rows = self.store.conn.execute("SELECT * FROM rule_runs WHERE rule_id=? ORDER BY started_at DESC LIMIT ?", (rule_id, limit)).fetchall()
        else:
            rows = self.store.conn.execute("SELECT * FROM rule_runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def _explain_pass(self, trace: list[dict]) -> str:
        if not trace:
            return "命中原因：触发器匹配且规则未设置额外过滤条件"
        return "命中原因：" + "、".join(f"{t['kind']}（通过）" for t in trace)

    def _explain_fail(self, trace: list[dict]) -> str:
        failed = [t["kind"] for t in trace if not t["pass"]]
        return f"未命中原因：条件未通过 -> {', '.join(failed)}"


def default_sample_for_trigger(trigger_type: str) -> dict:
    samples = {
        "manual": {"title": "合成样本 第12话", "contentType": "video", "sourceId": "bilibili", "workKey": "BV-sample",
                   "part": 12, "size": 80 * 1024 * 1024, "quality": 1080, "favorite": True},
        "subscription_updated": {"title": "合成订阅新视频", "contentType": "video", "sourceId": "bilibili",
                                 "workKey": "BV-sample", "part": 1, "size": 120 * 1024 * 1024, "quality": 1080},
        "chapter_discovered": {"title": "合成漫画 第42话", "contentType": "comic", "sourceId": "synthetic.alpha",
                               "workId": "book-42", "workKey": "book-42", "chapterId": "c42", "groupId": "main",
                               "favorite": True, "downloadState": "not_downloaded"},
        "task_created": {"taskId": "sample-task-1", "title": "合成新任务", "contentType": "video", "sourceId": "bilibili"},
        "download_succeeded": {"taskId": "sample-task-2", "title": "合成完成图片", "contentType": "image",
                               "format": "jpg", "size": 2 * 1024 * 1024},
        "download_failed": {"taskId": "sample-task-3", "title": "合成失败任务", "contentType": "video",
                            "error": "network timeout", "transient": True},
        "file_verified": {"taskId": "sample-task-4", "title": "合成校验完成", "contentType": "comic", "format": "cbz"},
        "scheduled_time": {"title": "定时检查触发", "contentType": "video"},
        "network_restored": {"title": "网络恢复触发", "contentType": "video"},
        "resource_check": {"title": "资源检查触发", "contentType": "video"},
    }
    return dict(samples.get(trigger_type, samples["manual"]))
