"""S06 download preset profiles (8 built-ins + custom CRUD + precedence + import/export).

Capability truthfulness (S06 11.1):
- Options only reference real capabilities of this codebase (quality policy/height,
  native audio vs mp3 extraction via video_output/worker, attachments cover/subtitle,
  CBZ/EPUB per-chapter or selection volume with ltr/rtl, general file download with
  sha256 verify and categories).
- A preset NEVER claims unsupported output or silently changes audio/video mode or
  format when a capability cannot be met: it raises ``PresetCapabilityError`` or
  returns ``blocked=True`` with explicit reasons unless caller pre-allowed a
  specific fallback.
- Export NEVER includes cookies, tokens, private URLs or extract codes. Import
  provides a diff preview before applying.
"""
from __future__ import annotations

import copy
import json
import time
import uuid

from .identity import redact_text, scrub_mapping

PRESET_FIELDS = (
    "contentType", "qualityMode", "maxHeight", "codec", "audioMode", "audioFormat",
    "outputFormat", "unitMode", "direction", "attachments", "template", "saveDir",
    "category", "conflict", "skipDownloaded", "dedupMode", "priority", "network",
    "notify", "verifyChecksum", "concurrency", "allowFallback",
)

ALLOWED_VALUES = {
    "contentType": {"video", "audio", "image", "comic", "pan", "file", "*"},
    "qualityMode": {"best", "height_limit", "phone", "source_default"},
    "maxHeight": {2160, 1440, 1080, 720, 480, 0, None},
    "codec": {"auto", "hevc", "av1", "h264"},
    "audioMode": {"video", "original_audio", "mp3"},
    "audioFormat": {"mp3", "m4a", "opus", "flac", "original"},
    "outputFormat": {"mp4", "mkv", "webm", "mp3", "m4a", "opus", "flac", "original", "cbz", "epub", "images", "file", ""},
    "unitMode": {"chapter", "selection", "groups", ""},
    "direction": {"ltr", "rtl", ""},
    "conflict": {"rename", "skip"},
    "dedupMode": {"smart_skip", "only_missing", "ask", "redownload_all"},
    "priority": {-10, -5, 0, 5, 10},
    "network": {"any", "wifi_only"},
}

BUILTIN_PRESETS = [
    ("preset.video_favorite", "视频收藏", "video", {
        "contentType": "video", "qualityMode": "best", "maxHeight": None, "codec": "auto",
        "audioMode": "video", "outputFormat": "mp4", "attachments": ["cover", "subtitle"],
        "template": "{作者}/{合集}/{序号:03} - {标题}.{扩展名}", "category": "work",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "smart_skip",
        "priority": 0, "network": "any", "notify": True, "allowFallback": False,
    }),
    ("preset.mobile_watch", "手机观看", "video", {
        "contentType": "video", "qualityMode": "height_limit", "maxHeight": 1080, "codec": "h264",
        "audioMode": "video", "outputFormat": "mp4", "attachments": [],
        "template": "{标题} - {画质}.{扩展名}", "category": "type",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "smart_skip",
        "priority": 0, "network": "wifi_only", "notify": False, "allowFallback": False,
    }),
    ("preset.audio_extract", "音频提取", "audio", {
        "contentType": "audio", "qualityMode": "source_default", "audioMode": "original_audio",
        "audioFormat": "original", "outputFormat": "original", "attachments": [],
        "template": "{作者}/{作品名}/{标题}.{扩展名}", "category": "author",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "smart_skip",
        "priority": 0, "network": "any", "notify": False, "allowFallback": False,
    }),
    ("preset.gallery_keep", "图集收藏", "image", {
        "contentType": "image", "qualityMode": "best", "attachments": [],
        "template": "{作者}/{标题}/{序号:03}.{扩展名}", "category": "work",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "only_missing",
        "priority": 0, "network": "wifi_only", "notify": False, "allowFallback": False,
    }),
    ("preset.comic_keep", "漫画收藏", "comic", {
        "contentType": "comic", "outputFormat": "cbz", "unitMode": "chapter", "direction": "ltr",
        "attachments": [], "template": "{作品名}/第{序号:03}话 - {章节名}.{扩展名}", "category": "work",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "only_missing",
        "priority": 0, "network": "wifi_only", "notify": True, "allowFallback": False,
    }),
    ("preset.ebook_epub", "电子书", "comic", {
        "contentType": "comic", "outputFormat": "epub", "unitMode": "selection", "direction": "rtl",
        "attachments": [], "template": "{作品名}.{扩展名}", "category": "work",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "smart_skip",
        "priority": 0, "network": "wifi_only", "notify": True, "allowFallback": False,
    }),
    ("preset.general_file", "通用文件", "file", {
        "contentType": "file", "outputFormat": "file", "verifyChecksum": True,
        "template": "{来源}/{下载日期}/{标题}.{扩展名}", "category": "type",
        "conflict": "rename", "skipDownloaded": True, "dedupMode": "smart_skip",
        "priority": 0, "network": "any", "notify": False, "concurrency": 3, "allowFallback": False,
    }),
    ("preset.batch_archive", "批量归档", "*", {
        "contentType": "*", "qualityMode": "best", "template": "{作品名}/{序号:03} - {标题}.{扩展名}",
        "category": "work", "conflict": "rename", "skipDownloaded": True, "dedupMode": "only_missing",
        "priority": 0, "network": "any", "notify": True, "allowFallback": False,
    }),
]

SECRET_KEYS = {"cookie", "cookies", "token", "access_token", "authorization", "headers", "password", "pwd", "extract_code", "passcode", "session"}


def sanitize_params(params: dict) -> dict:
    out = {}
    for k, v in (params or {}).items():
        lk = str(k).lower()
        if lk in SECRET_KEYS or "token" in lk or "cookie" in lk or "password" in lk or "secret" in lk:
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            if isinstance(v, str):
                if lk in ("savedir", "save_dir") or k in ("template", "category", "directory"):
                    # Paths/templates are safe strings (no URLs with secrets).
                    out[k] = redact_text(v)[:512]
                else:
                    out[k] = redact_text(v)[:120]
            else:
                out[k] = v
        elif isinstance(v, list) and len(v) <= 20:
            out[k] = [str(x)[:30] for x in v if isinstance(x, str) and x in ("cover", "subtitle", "danmaku", "nfo")][:10]
        elif isinstance(v, dict) and k == "overrides":
            out[k] = sanitize_params(v)
    return out


def validate_params(params: dict, *, partial: bool = True) -> str:
    for k, v in params.items():
        if k in ALLOWED_VALUES and v is not None and v not in ALLOWED_VALUES[k] and not (k == "maxHeight" and type(v) is int and 0 <= v <= 2160):
            return f"方案参数 {k} 的值不受支持：{v}"
        if k == "template" and isinstance(v, str):
            if v:
                from .templates import validate_template
                try:
                    validate_template(v)
                except ValueError as e:
                    return f"命名模板无效：{e}"
    return ""


class PresetStore:
    def __init__(self, store, *, clock=time.time) -> None:
        self.store = store
        self.clock = clock
        self._ensure_builtins()

    def _ensure_builtins(self) -> None:
        now = self.clock()
        with self.store.tx() as db:
            for pid, name, ctype, params in BUILTIN_PRESETS:
                exists = db.execute("SELECT preset_id FROM presets WHERE preset_id=?", (pid,)).fetchone()
                if not exists:
                    db.execute("INSERT INTO presets(preset_id,name,is_builtin,content_type,params_json,created_at,updated_at) VALUES(?,?,1,?,?,?,?)",
                               (pid, name, ctype, json.dumps(params, ensure_ascii=False), now, now))

    def list(self) -> list[dict]:
        rows = self.store.conn.execute("SELECT * FROM presets ORDER BY is_default DESC, is_builtin DESC, created_at ASC").fetchall()
        out = []
        for r in rows:
            params = json.loads(r["params_json"] or "{}")
            if params.get("contentType", "video") == "audio":
                params = params
            out.append({
                "presetId": r["preset_id"], "name": r["name"], "builtin": bool(r["is_builtin"]),
                "contentType": params.get("contentType", r["content_type"]),
                "sourceId": r["source_id"], "isDefault": bool(r["is_default"]),
                "summary": summarize_preset(params), "params": params,
            })
        return out

    def get(self, preset_id: str) -> dict | None:
        r = self.store.conn.execute("SELECT * FROM presets WHERE preset_id=?", (preset_id,)).fetchone()
        if not r:
            return None
        params = json.loads(r["params_json"] or "{}")
        return {
            "presetId": r["preset_id"], "name": r["name"], "builtin": bool(r["is_builtin"]),
            "contentType": params.get("contentType", r["content_type"]), "sourceId": r["source_id"],
            "isDefault": bool(r["is_default"]), "summary": summarize_preset(params), "params": params,
        }

    def create(self, name: str, params: dict, *, source_id: str = "") -> tuple[str, str]:
        name = redact_text(name or "").strip()[:60]
        if not name:
            return "", "方案名称不能为空"
        clean = sanitize_params(params)
        err = validate_params(clean)
        if err:
            return "", err
        pid = "user." + uuid.uuid4().hex[:12]
        now = self.clock()
        with self.store.tx() as db:
            db.execute("INSERT INTO presets(preset_id,name,is_builtin,content_type,source_id,params_json,created_at,updated_at) VALUES(?,?,0,?,?,?,?,?)",
                       (pid, name, clean.get("contentType", "*"), source_id[:80], json.dumps(clean, ensure_ascii=False), now, now))
        return pid, ""

    def update(self, preset_id: str, *, name: str | None = None, params: dict | None = None) -> str:
        row = self.store.conn.execute("SELECT * FROM presets WHERE preset_id=?", (preset_id,)).fetchone()
        if row is None:
            return "方案不存在"
        cur_params = json.loads(row["params_json"] or "{}")
        new_name = row["name"]
        if name is not None:
            new_name = redact_text(name).strip()[:60] or row["name"]
        if params is not None:
            merged = dict(cur_params)
            for k, v in sanitize_params(params).items():
                merged[k] = v
            err = validate_params(merged)
            if err:
                return err
            cur_params = merged
        with self.store.tx() as db:
            db.execute("UPDATE presets SET name=?, content_type=?, params_json=?, updated_at=? WHERE preset_id=?",
                       (new_name, cur_params.get("contentType", "*"), json.dumps(cur_params, ensure_ascii=False), self.clock(), preset_id))
        return ""

    def duplicate(self, preset_id: str) -> tuple[str, str]:
        p = self.get(preset_id)
        if not p:
            return "", "原方案不存在"
        return self.create(f"{p['name']} 副本", copy.deepcopy(p["params"]), source_id=p["sourceId"])

    def rename(self, preset_id: str, name: str) -> str:
        return self.update(preset_id, name=name)

    def delete(self, preset_id: str) -> str:
        row = self.store.conn.execute("SELECT is_builtin FROM presets WHERE preset_id=?", (preset_id,)).fetchone()
        if row is None:
            return "方案不存在"
        with self.store.tx() as db:
            db.execute("DELETE FROM presets WHERE preset_id=?", (preset_id,))
            db.execute("UPDATE presets SET is_default=0 WHERE preset_id=?", (preset_id,))
        return ""

    def set_default(self, preset_id: str, content_type: str = "") -> None:
        with self.store.tx() as db:
            row = db.execute("SELECT content_type FROM presets WHERE preset_id=?", (preset_id,)).fetchone()
            if row is None:
                return
            actual_type = row["content_type"] or ""
            # Never clear another content_type's default when caller passes a mismatched scope.
            if content_type and actual_type and content_type != actual_type:
                raise ValueError(f"方案类型（{actual_type}）与指定默认作用域（{content_type}）不一致")
            scope = actual_type or content_type
            if scope:
                db.execute("UPDATE presets SET is_default=0 WHERE content_type=?", (scope,))
            else:
                db.execute("UPDATE presets SET is_default=0")
            db.execute("UPDATE presets SET is_default=1 WHERE preset_id=?", (preset_id,))

    def resolve(self, *, user_choice: dict | None = None, task_override: dict | None = None,
                context_preset_id: str = "", resource_type: str = "video", source_id: str = "") -> dict:
        """5-level precedence:
          user_choice (本次明确选择) > task_override (当前任务覆盖项)
          > context_preset_id (指定订阅/规则的方案) > resource_type default > system default
        Every critical parameter change is visible in ``resolved``.
        """
        layers: list[dict] = []
        # 5. System default
        layers.append({"source": "system", "params": {
            "qualityMode": "best", "audioMode": "video", "conflict": "rename", "skipDownloaded": True,
            "priority": 0, "network": "any", "notify": False, "allowFallback": False, "dedupMode": "smart_skip",
        }})
        # 4. Resource type default preset (explicit default marked by user, or matching builtin).
        default_row = self.store.conn.execute(
            "SELECT preset_id FROM presets WHERE is_default=1 AND (content_type IN (?, '*') OR content_type='') "
            "ORDER BY CASE WHEN content_type = ? THEN 0 ELSE 1 END, is_builtin ASC LIMIT 1",
            (resource_type, resource_type)).fetchone()
        if default_row:
            d = self.get(default_row["preset_id"])
            layers.append({"source": "type_default", "presetId": d["presetId"], "params": d["params"]})
        elif context_preset_id:
            pass
        # 3. Subscription/rule assigned preset
        if context_preset_id:
            cp = self.get(context_preset_id)
            if cp:
                layers.append({"source": "context_preset", "presetId": cp["presetId"], "params": cp["params"]})
        # 2. Task override
        if task_override:
            layers.append({"source": "task_override", "params": sanitize_params(task_override)})
        # 1. User explicit choice this run
        if user_choice:
            layers.append({"source": "user_choice", "params": sanitize_params(user_choice)})

        merged: dict = {}
        for layer in layers:
            for k, v in (layer["params"] or {}).items():
                if v is not None:
                    merged[k] = v
        # Source-aware overrides stored per source on a preset (optional).
        return {"resolved": merged, "layers": [l["source"] for l in layers], "priorityOrder": [
            "user_choice", "task_override", "context_preset", "type_default", "system"]}

    def check_capability(self, resolved: dict, source_caps: dict | None = None) -> dict:
        """Check whether resolved options can actually be fulfilled.

        source_caps can declare e.g. maxHeight available, supportedFormats, audioExtractSupported.
        Without allowFallback, unsupported demands block with explicit reason (never silently downgrade).
        """
        problems = []
        caps = source_caps or {}
        allow_fb = bool(resolved.get("allowFallback", False))
        fallbacks = []
        ct = resolved.get("contentType")
        if resolved.get("audioMode") == "mp3" or resolved.get("audioMode") == "original_audio":
            if caps.get("audioExtractSupported") is False:
                problems.append("该来源不支持原音轨/音频提取模式")
        max_h = resolved.get("maxHeight")
        avail_h = caps.get("availableHeights") or []
        # height_limit means "at most maxHeight" (e.g. phone storage budget): picking
        # an available height <= maxHeight satisfies the contract and is NOT silent downgrade.
        # Only when NO stream meets the ceiling (all streams exceed maxHeight) is a fallback required.
        if resolved.get("qualityMode") == "height_limit" and max_h and avail_h and not any(h <= max_h for h in avail_h):
            if allow_fb:
                chosen = min(avail_h)
                fallbacks.append(f"无 ≤{max_h}p 的流，用户已预先允许改用最低可用 {chosen}p")
            else:
                problems.append(f"当前可用画质（{sorted(avail_h)}p）全部高于上限 {max_h}p，未获允许不静默改变画质")
        fmt = resolved.get("outputFormat")
        if fmt and fmt not in ("file", "original", ""):
            supported_fmt = caps.get("supportedFormats")
            if supported_fmt is not None and fmt not in supported_fmt:
                problems.append(f"当前来源或方案不支持输出格式 {fmt}")
        return {"ok": not problems, "problems": problems, "fallbacksApplied": fallbacks,
                "allowFallback": allow_fb}

    # ------------------------------------------------------------------
    # Export / import with version, secret scrub, diff preview and path remap
    # ------------------------------------------------------------------
    def export_bundle(self, preset_ids: list[str] | None = None) -> dict:
        items = []
        for p in self.list():
            if p["builtin"] and preset_ids is None:
                continue
            if preset_ids is not None and p["presetId"] not in preset_ids:
                continue
            params = dict(p["params"])
            # Portable export omits machine-specific absolute saveDir (remapped on import).
            params.pop("saveDir", None)
            params = sanitize_params(params)
            items.append({"key": f"{p['name']}@{p['contentType']}", "name": p["name"],
                          "contentType": p["contentType"], "params": params})
        return {"schema": "luma-smartlib-presets", "version": 1, "presets": items}

    def preview_import(self, bundle: dict, *, remap_dirs: dict[str, str] | None = None) -> dict:
        if not isinstance(bundle, dict) or bundle.get("schema") != "luma-smartlib-presets" or bundle.get("version") != 1:
            return {"ok": False, "error": "导入文件版本或格式不受支持", "changes": []}
        incoming = bundle.get("presets") or []
        if not isinstance(incoming, list) or len(incoming) > 500:
            return {"ok": False, "error": "方案数量超限", "changes": []}
        existing = {(p["name"], p["contentType"]): p for p in self.list()}
        changes, errors = [], []
        for entry in incoming[:500]:
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                errors.append("忽略非法方案条目")
                continue
            name = redact_text(entry["name"]).strip()[:60]
            params = sanitize_params(entry.get("params") or {})
            if isinstance(remap_dirs, dict) and remap_dirs.get("baseDir"):
                # Remap relative marker or omitted saveDir to user-chosen destination.
                params["saveDir"] = str(remap_dirs["baseDir"])
            err = validate_params(params)
            key = (name, params.get("contentType") or entry.get("contentType") or "*")
            existing_p = existing.get(key)
            if err:
                changes.append({"name": name, "action": "invalid", "error": err})
                continue
            if existing_p is None:
                changes.append({"name": name, "contentType": key[1], "action": "add", "params": params})
            elif existing_p["params"] == params:
                changes.append({"name": name, "contentType": key[1], "action": "unchanged"})
            else:
                diffs = {k: {"from": existing_p["params"].get(k), "to": params.get(k)}
                         for k in set(params) | set(existing_p["params"]) if params.get(k) != existing_p["params"].get(k)}
                changes.append({"name": name, "contentType": key[1], "action": "conflict_new_copy",
                                "diff": diffs, "params": params,
                                "note": "默认保留原方案并新建副本（除非用户确认覆盖）"})
        return {"ok": not errors, "changes": changes, "errors": errors}

    def apply_import(self, bundle: dict, *, confirmed: bool, remap_dirs: dict | None = None,
                     overwrite_conflicts: bool = False) -> dict:
        if not confirmed:
            raise PermissionError("导入下载方案前必须先查看差异预览并确认")
        preview = self.preview_import(bundle, remap_dirs=remap_dirs)
        if not preview.get("ok") and not preview.get("changes"):
            return {"ok": False, "error": preview.get("error", "导入文件无效"), "added": 0, "skipped": 0}
        added = skipped = 0
        for c in preview.get("changes", []):
            if c["action"] == "add":
                _, err = self.create(c["name"], c.get("params") or {})
                if not err:
                    added += 1
            elif c["action"] == "conflict_new_copy":
                if overwrite_conflicts:
                    existing = next((p for p in self.list()
                                     if (p["name"], p["contentType"]) == (c["name"], c.get("contentType") or "*")), None)
                    if existing is not None and self.update(existing["presetId"], params=c.get("params") or {}) == "":
                        added += 1
                    else:
                        skipped += 1
                else:
                    self.create(f"{c['name']} (导入)", c.get("params") or {})
                    added += 1
            else:
                skipped += 1
        return {"ok": True, "added": added, "skipped": skipped}


def summarize_preset(params: dict) -> str:
    parts = []
    qm = params.get("qualityMode")
    if params.get("audioMode") == "original_audio":
        parts.append("原音轨")
    elif params.get("audioMode") == "mp3":
        parts.append("MP3")
    if qm == "best":
        parts.append("最高画质")
    elif qm == "height_limit" and params.get("maxHeight"):
        parts.append(f"≤{params['maxHeight']}p")
    if params.get("outputFormat") in ("cbz", "epub"):
        parts.append("CBZ 单话" if params.get("outputFormat") == "cbz" else "EPUB 合卷")
        parts.append("从左到右" if params.get("direction") == "ltr" else "从右到左")
    elif params.get("outputFormat") and params.get("outputFormat") not in ("file", "original"):
        parts.append(str(params["outputFormat"]).upper())
    atts = params.get("attachments") or []
    if "cover" in atts:
        parts.append("含封面")
    if "subtitle" in atts:
        parts.append("含字幕")
    if params.get("skipDownloaded", True):
        parts.append("跳过已下载")
    return " · ".join(parts) or "默认参数"
