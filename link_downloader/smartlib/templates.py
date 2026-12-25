"""Finite, safe naming template engine and output path planning (S03).

Grammar (finite, non-evaluating):
- ``{字段}``                 -> field value (missing -> "" unless non-empty fallback)
- ``{字段:03}``              -> integer zero padding, width 1..4 only
- ``{字段:YYYY-MM}``         -> date format; only Y, M, D, -, /, _ chars allowed
- ``{字段|回退文本}``         -> fallback literal if field is empty/missing

Only the documented finite field set is accepted. No attribute access, indexing,
conversion flags (!r), nested replacement fields, or code execution. Template
paths may contain relative directory segments (``/``), but ``..``, leading
slashes, drive letters, backslashes and absolute paths are forbidden.
Preview and execution call the exact same ``plan_output`` function.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ..filename_safe import sanitize_windows_name

# Chinese canonical names plus English aliases so both UI and integrations work.
FIELD_ALIASES = {
    "标题": "title", "title": "title",
    "作者": "author", "author": "author",
    "作品名": "work_title", "作品": "work_title", "work": "work_title", "work_title": "work_title",
    "合集": "collection", "collection": "collection",
    "分集": "episode", "episode": "episode",
    "章节名": "chapter", "chapter": "chapter",
    "序号": "index", "index": "index", "num": "index",
    "来源": "source", "source": "source",
    "发布日期": "publish_date", "publish_date": "publish_date",
    "下载日期": "download_date", "download_date": "download_date",
    "画质": "quality", "quality": "quality",
    "分辨率": "resolution", "resolution": "resolution",
    "音质": "audio_quality", "audio_quality": "audio_quality", "bitrate": "audio_quality",
    "语言": "language", "language": "language",
    "格式": "format", "format": "format",
    "资源ID": "resource_id", "resource_id": "resource_id",
    "扩展名": "ext_name", "ext_name": "ext_name",
}
INT_FIELDS = {"episode", "index"}
DATE_FIELDS = {"publish_date", "download_date"}

# A valid replacement token: field[:spec][|fallback]
TOKEN_RE = re.compile(r"\{([^{}:|/\\]+)(?::([^{}|]+))?(?:\|([^{}]*))?\}")
ILLEGAL_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff\u202a-\u202e\u2066-\u2069]')
MAX_PATH_COMPONENT_UNITS = 110
MAX_TOTAL_PATH_UNITS = 230

PRESETS = {
    "video": ("视频默认", "{作者}/{合集}/{序号:03} - {标题}.{扩展名}"),
    "video_flat": ("视频单目录", "{标题} - {画质}.{扩展名}"),
    "music": ("音乐", "{作者}/{作品名}/{标题}.{扩展名}"),
    "comic": ("漫画", "{作品名}/第{序号:03}话 - {章节名}.{扩展名}"),
    "gallery": ("图集", "{作者}/{发布日期|未知日期} - {标题}/{序号:03}.{扩展名}"),
    "file": ("普通文件", "{来源}/{下载日期}/{标题}.{扩展名}"),
}

CATEGORIES = ("none", "type", "source", "author", "work", "month", "custom")

CLASSIFY_MAP = {
    "type": "{分类}/{作品名|散件}/{标题}",
    "source": "{来源}/{作品名|散件}/{标题}",
    "author": "{作者|未知作者}/{标题}",
    "work": "{作品名|{标题}}",
    "month": "{下载日期:YYYY-MM}/{标题}",
}


@dataclass
class FieldReport:
    missing: list[str] = field(default_factory=list)
    sanitized: bool = False
    notes: list[str] = field(default_factory=list)


def _units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def clean_segment(value: str, *, max_units: int = MAX_PATH_COMPONENT_UNITS) -> str:
    """Clean one filename/directory segment (strips all path separators)."""
    text = ILLEGAL_FILENAME.sub("_", str(value or "")).strip().rstrip(" .")
    text = re.sub(r"\s+", " ", text)
    while _units(text) > max_units and text:
        text = text[:-1]
    text = text.rstrip(" .")
    if not text:
        return ""
    # Reserved device names handled by filename_safe (incl. COM¹ / CONIN$).
    cleaned = sanitize_windows_name(text)
    if cleaned.startswith("_") and ILLEGAL_FILENAME.sub("_", str(value)).strip().lstrip(". ") != text and not text.startswith("_"):
        return cleaned
    return cleaned


def validate_template(template: str, *, allow_dirs: bool = True) -> dict:
    """Validate template syntax and field names; return parsed field info."""
    if not isinstance(template, str) or not template.strip() or len(template) > 512:
        raise ValueError("模板为空或超过长度限制")
    if "\\" in template:
        raise ValueError("模板目录分隔符请使用 /，不要包含反斜杠")
    if template.startswith("/") or re.match(r"^[A-Za-z]:", template):
        raise ValueError("模板禁止以绝对路径开头")
    # Remove valid tokens and check for leftover braces.
    rest = TOKEN_RE.sub("", template)
    if "{" in rest or "}" in rest or "\x00" in template or any(ord(c) < 32 for c in template):
        raise ValueError("模板包含未闭合或不支持的花括号/控制字符")
    if not allow_dirs and ("/" in template or "\\" in template):
        raise ValueError("文件名模板不能包含目录分隔符")
    # Parent traversal segments are never allowed. Replace tokens with 'X' so
    # '{标题}.{扩展名}' becomes 'X.X' (a filename stem), never a bare '.' segment.
    parts = template.split("/")
    for seg in parts:
        substituted = TOKEN_RE.sub("X", seg).strip()
        if substituted in (".", "..") or re.fullmatch(r"\.{1,}", substituted):
            raise ValueError("模板禁止 . 或 .. 目录跳转")
    used_fields, zero_pad_fields, date_specs, has_ext = set(), [], {}, False
    for m in TOKEN_RE.finditer(template):
        raw_field = m.group(1).strip()
        spec = (m.group(2) or "").strip()
        key = FIELD_ALIASES.get(raw_field) or FIELD_ALIASES.get(raw_field.lower())
        if not key:
            raise ValueError(f"不支持的模板字段：{{{raw_field}}}")
        used_fields.add(key)
        if key == "ext_name":
            has_ext = True
        if spec:
            if re.fullmatch(r"0[1-4]?", spec):
                if key not in INT_FIELDS and key not in DATE_FIELDS:
                    raise ValueError(f"字段 {raw_field} 不支持数字补零格式")
                zero_pad_fields.append(spec)
            elif re.fullmatch(r"[YMDy/_\-]{4,12}", spec) and key in DATE_FIELDS:
                date_specs[spec] = True
            else:
                raise ValueError(f"字段 {raw_field} 不支持的格式说明 :{spec}")
    return {
        "fields": sorted(used_fields), "zeroPad": zero_pad_fields, "dateFormats": list(date_specs),
        "hasExtPlaceholder": has_ext, "allowDirs": allow_dirs,
    }


def _format_date(val, spec: str, fallback_date: datetime) -> str:
    dt = None
    if isinstance(val, datetime):
        dt = val
    elif isinstance(val, (int, float)) and val > 0:
        try:
            dt = datetime.fromtimestamp(val)
        except (OSError, ValueError):
            dt = None
    elif isinstance(val, str) and val.strip():
        s = val.strip()[:19].replace("T", " ")
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
        if dt is None and re.fullmatch(r"\d{8}", s):
            try:
                dt = datetime.strptime(s, "%Y%m%d")
            except ValueError:
                dt = None
    if dt is None:
        dt = fallback_date
    # Map literal tokens to strftime directives via placeholder replacement so
    # e.g. "YYYY-MM" never leaks as a literal directory name.
    s = spec
    out = []
    i = 0
    while i < len(s):
        if s.startswith("YYYY", i):
            out.append(f"{dt.year:04d}")
            i += 4
        elif s.startswith("MM", i):
            out.append(f"{dt.month:02d}")
            i += 2
        elif s.startswith("DD", i):
            out.append(f"{dt.day:02d}")
            i += 2
        elif s[i] == "/":
            out.append("-")
            i += 1
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def render_template(template: str, fields: dict, *, now: datetime | None = None) -> tuple[str, FieldReport]:
    """Render template without applying final filesystem conflict rules."""
    validate_template(template)
    now = now or datetime.now()
    report = FieldReport()
    # Normalize caller dict so both Chinese labels and canonical keys work.
    norm_fields = {}
    for k, v in (fields or {}).items():
        ck = FIELD_ALIASES.get(str(k)) or FIELD_ALIASES.get(str(k).lower()) or str(k)
        norm_fields[ck] = v
    fields = norm_fields

    # Resolve Chinese labels for user-facing missing field hints.
    label_by_key = {}
    for label, key in FIELD_ALIASES.items():
        if label in used_labels():
            label_by_key.setdefault(key, label)

    def repl(match):
        raw_field = match.group(1).strip()
        spec = (match.group(2) or "").strip()
        fallback = match.group(3) if match.group(3) is not None else ""
        key = FIELD_ALIASES[raw_field if raw_field in FIELD_ALIASES else raw_field.lower()]
        val = fields.get(key)
        if key in DATE_FIELDS:
            rendered = _format_date(val, spec or "YYYY-MM-DD", now)
            # Treat defaulted date (no source publish date) as fallback-notice only if missing.
            if val in (None, ""):
                report.notes.append(f"{label_by_key.get(key, raw_field)}缺少值，使用日期回退")
            return rendered
        if val is None or str(val).strip() == "":
            if fallback:
                val = fallback
            else:
                report.missing.append(label_by_key.get(key, raw_field))
                val = "未命名" if key != "language" else ""
        if spec and spec.startswith("0") and key in INT_FIELDS:
            try:
                num = int(str(val).strip())
                val = f"{num:0{int(spec)}d}"
            except ValueError:
                val = clean_segment(str(val)) or "未命名"
        # CRITICAL: field values come from sites/users and must NEVER introduce
        # directory separators (ASCII slash, backslash or fullwidth variants).
        # Only literal '/' in the template itself separates directories.
        return str(val).replace("/", "_").replace("\\", "_").replace("／", "_").replace("＼", "_")

    rendered = TOKEN_RE.sub(repl, template)
    # Clean each relative directory segment independently; separators preserved by /.
    segments = rendered.split("/")
    cleaned_segments = []
    for idx, seg in enumerate(segments):
        seg_clean = clean_segment(seg)
        if not seg_clean:
            if seg != segments[-1]:
                report.sanitized = True
                continue
            seg_clean = "未命名"
        # Strip embedded '.' '..' tricks: clean_segment leaves internal dots fine, only whole-seg '.'/'..' matter.
        if seg_clean in (".", ".."):
            seg_clean = "_"
        cleaned_segments.append(seg_clean)
    final = "/".join(cleaned_segments) or "未命名"
    # Check whether sanitization changed anything meaningful.
    raw_non_sep = re.sub(r"\s+", " ", ILLEGAL_FILENAME.sub("_", rendered)).strip(" /.")
    report.sanitized = report.sanitized or (raw_non_sep != final)
    return final, report


def used_labels() -> set[str]:
    return {
        "标题", "作者", "作品名", "合集", "分集", "章节名", "序号", "来源", "发布日期",
        "下载日期", "画质", "分辨率", "音质", "语言", "格式", "资源ID", "扩展名",
    }


def _category_prefix(fields: dict, category: str) -> str:
    if category == "none" or not category:
        return ""
    ctype = fields.get("content_type", "")
    labels = {"video": "视频", "audio": "音乐", "image": "图片", "comic": "漫画", "pan": "网盘", "file": "文件"}
    cat_label = labels.get(ctype, "其他")
    enriched = dict(fields)
    if category == "type":
        text, _ = render_template("{作品名|散件}", enriched)
        return f"{cat_label}/{clean_segment(text) or '散件'}"
    if category == "source":
        text, _ = render_template("{来源}", enriched)
        work_t, _ = render_template("{作品名|散件}", enriched)
        return f"{clean_segment(text)}/{clean_segment(work_t) or '散件'}"
    if category == "author":
        text, _ = render_template("{作者|未知作者}", enriched)
        return clean_segment(text)
    if category == "work":
        wt = fields.get("work_title") or fields.get("title") or "未命名作品"
        return clean_segment(str(wt))
    if category == "month":
        text, _ = render_template("{下载日期:YYYY-MM}", enriched)
        return clean_segment(text)
    return ""


def is_within_base(base: Path, target: Path) -> bool:
    try:
        b = os.path.normcase(str(base.resolve()))
        t = os.path.normcase(str(target.resolve()))
    except OSError:
        b = os.path.normcase(os.path.abspath(str(base)))
        t = os.path.normcase(os.path.abspath(str(target)))
    try:
        return os.path.commonpath([b, t]) == b and t != b
    except ValueError:
        return False


def has_symlink_in_chain(base: Path, target_parent: Path) -> bool:
    """True if any existing segment below base (or base itself) is symlink/junction."""
    try:
        rel = target_parent.relative_to(base)
    except ValueError:
        return True
    cur = Path(base)
    if _is_link(cur):
        return True
    for part in rel.parts:
        cur = cur / part
        if _is_link(cur):
            return True
    return False


def _is_link(p: Path) -> bool:
    try:
        if p.is_symlink() or os.path.isjunction(str(p)):
            return True
    except OSError:
        return True
    return False


def extension_name(format_or_ext: str) -> str:
    s = str(format_or_ext or "").strip().lstrip(".").lower()
    if not re.fullmatch(r"[a-z0-9]{1,10}", s):
        return "bin"
    return s


@dataclass
class OutputPlanItem:
    ok: bool
    path: str = ""
    rel_path: str = ""
    filename: str = ""
    stem: str = ""
    ext: str = ""
    error: str = ""
    missing_fields: list[str] = field(default_factory=list)
    sanitized: bool = False
    conflict_resolved: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok, "path": self.path, "relPath": self.rel_path, "filename": self.filename,
            "stem": self.stem, "ext": self.ext, "error": self.error,
            "missingFields": list(self.missing_fields), "sanitized": self.sanitized,
            "conflictResolved": self.conflict_resolved, "warnings": list(self.warnings),
        }


def plan_relative(*, template: str, fields: dict, ext: str = '',
                  category: str = 'none', custom_dir_template: str = '',
                  now: datetime | None = None) -> dict:
    """Pure, platform-independent relative output path planner.

    Used by plan_output (disk/conflict wrapper) and by the cross-platform
    smart-library-v1 contract verifier. Returns POSIX-style relative path.
    """
    try:
        validate_template(template)
        if category == 'custom' and custom_dir_template:
            validate_template(custom_dir_template)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "relPath": "", "filename": "", "stem": "", "ext": ""}
    title_suffix = Path(str(fields.get("title") or "")).suffix.lstrip(".")
    clean_ext = extension_name(ext or fields.get("ext_name") or fields.get("扩展名") or title_suffix or fields.get("format"))
    now = now or datetime.now()
    enriched = dict(fields)
    enriched["ext_name"] = clean_ext
    enriched["format"] = enriched.get("format") or clean_ext
    body, report = render_template(template, enriched, now=now)
    parts = [p for p in body.split("/") if p]
    last = parts[-1] if parts else "未命名"
    if last.lower().endswith("." + clean_ext):
        stem_part = last[: -(len(clean_ext) + 1)]
        parts[-1] = stem_part if stem_part else "未命名"
    stem_clean = clean_segment(parts[-1] if parts else "未命名") or "未命名"
    rel_parts = parts[:-1]
    exe_tail = re.compile(r"\.(?:exe|bat|cmd|ps1|scr|msi|vbs|js|sh|com|pif)$", re.I)
    while exe_tail.search(stem_clean):
        stem_clean = exe_tail.sub("_", stem_clean).rstrip(" .") or "未命名"
    while stem_clean.lower().endswith("." + clean_ext):
        stem_clean = stem_clean[: -(len(clean_ext) + 1)].rstrip(" .") or "未命名"

    if category and category != "none":
        if category == "custom" and custom_dir_template:
            cp, _ = render_template(custom_dir_template, enriched, now=now)
            c_parts = [clean_segment(x) for x in cp.split("/") if clean_segment(x) and clean_segment(x) not in (".", "..")]
            rel_parts = c_parts + rel_parts
        else:
            cp = _category_prefix(enriched, category)
            if cp:
                c_parts = [clean_segment(x) for x in cp.split("/") if clean_segment(x)]
                if not (rel_parts and c_parts and rel_parts[0].lower() == c_parts[0].lower()):
                    rel_parts = c_parts + rel_parts
    rel_parts = [x for x in rel_parts if x]
    final_rel = str(Path(*rel_parts) / (stem_clean + "." + clean_ext)) if rel_parts else (stem_clean + "." + clean_ext)
    final_rel = final_rel.replace("\\", "/")
    return {
        "ok": True, "relPath": final_rel, "filename": final_rel.rsplit("/", 1)[-1],
        "stem": stem_clean, "ext": clean_ext, "missingFields": list(dict.fromkeys(report.missing)), "error": "",
    }


def plan_output(*, base_dir: str | Path, template: str, fields: dict, ext: str = "",
                conflict: str = "rename", category: str = "none", custom_dir_template: str = "",
                reserved: set[str] | None = None, now: datetime | None = None) -> OutputPlanItem:
    """Single source of truth for preview AND execution path generation.

    Never overwrites by default: conflict is rename or skip; overwrite
    is rejected outright for automated/template paths.
    """
    if conflict not in ("rename", "skip"):
        return OutputPlanItem(False, error="不支持的重名策略（仅支持重命名或跳过，禁止静默覆盖）")
    base = Path(base_dir)
    if not base.is_absolute():
        return OutputPlanItem(False, error="保存目录必须为绝对路径")
    rel = plan_relative(template=template, fields=fields, ext=ext, category=category,
                        custom_dir_template=custom_dir_template, now=now)
    if not rel["ok"]:
        return OutputPlanItem(False, error=rel["error"])
    clean_ext = rel["ext"]
    stem_clean = rel["stem"]
    rel_path_posix = rel["relPath"]
    rel_parts = rel_path_posix.split("/")[:-1]
    last_part = rel_path_posix.split("/")[-1]
    base_resolved = base.resolve()
    target = base_resolved / Path(*rel_path_posix.split("/"))
    resolved_parent = target.parent.resolve()
    try:
        resolved_parent.relative_to(base_resolved)
    except ValueError:
        return OutputPlanItem(False, error="目标路径越出保存目录，已拒绝")
    if has_symlink_in_chain(base_resolved, resolved_parent):
        return OutputPlanItem(False, error="保存路径包含符号链接或目录联接点，已拒绝写入")
    report_missing = rel["missingFields"]
    warnings = []
    if report_missing:
        warnings.append("以下字段为空已回退：" + "、".join(dict.fromkeys(report_missing)))
    target_rel = rel_path_posix
    total_units = _units(str(base_resolved / target_rel))
    if total_units > MAX_TOTAL_PATH_UNITS:
        budget = MAX_TOTAL_PATH_UNITS - _units(str(base_resolved)) - _units(str(Path(*rel_parts))) - _units(clean_ext) - 6
        if budget >= 8:
            while _units(stem_clean) > budget and stem_clean:
                stem_clean = stem_clean[:-1]
            stem_clean = stem_clean.rstrip(" .") or "未命名"
            target_rel = str(Path(*rel_parts) / (stem_clean + "." + clean_ext)) if rel_parts else (stem_clean + "." + clean_ext)
            target_rel = target_rel.replace("\\", "/")
            total_units = _units(str(base_resolved / target_rel))
        if total_units > MAX_TOTAL_PATH_UNITS:
            return OutputPlanItem(False, error="保存路径过长，请缩短模板或目录层级")
    if not os.path.isdir(str(base_resolved)):
        warnings.append("保存目录尚不存在，下载时将自动创建")
    reserved = reserved if reserved is not None else set()

    def key_for(pname: str) -> str:
        return os.path.normcase(pname) if os.name == "nt" else pname

    resolved_conflict = False
    for n in range(10000):
        test_name = stem_clean + (f" ({n})" if n else "") + "." + clean_ext
        rel_cand = str(Path(*rel_parts) / test_name).replace("\\", "/") if rel_parts else test_name
        full_cand = str(base_resolved / Path(*rel_cand.split("/")))
        if not (key_for(rel_cand) in reserved or os.path.lexists(full_cand)):
            target_rel = rel_cand
            break
        resolved_conflict = True
        if conflict == "skip":
            return OutputPlanItem(
                False, path=full_cand, rel_path=target_rel, filename=test_name,
                stem=stem_clean, ext=clean_ext, error="同名文件已存在，按策略跳过",
                missing_fields=report_missing, sanitized=True, warnings=warnings,
            )
    else:
        return OutputPlanItem(False, error="同名文件过多，无法分配安全文件名")
    reserved.add(key_for(target_rel))
    return OutputPlanItem(
        True, path=str(base_resolved / Path(*target_rel.split("/"))), rel_path=target_rel,
        filename=target_rel.rsplit("/", 1)[-1], stem=stem_clean, ext=clean_ext,
        missing_fields=report_missing, sanitized=True,
        conflict_resolved=resolved_conflict, warnings=warnings,
    )


def fields_from_resource(resource, artifact=None) -> dict:
    """Build template fields from a Resource (and chosen Artifact)."""
    dt_pub = ""
    dl_ts = resource.downloaded_at or resource.updated_at
    if dl_ts:
        dl_val = dl_ts
    else:
        dl_val = None
    title = resource.chapter_title or resource.title or Path(artifact.locator).stem if artifact else resource.title
    idx = resource.ordinal or resource.episode_no or (int(resource.chapter_no) if str(resource.chapter_no).isdigit() else None)
    return {
        "title": title,
        "author": resource.author or "",
        "work_title": resource.work_title or resource.title or title,
        "collection": resource.collection_title or "",
        "episode": idx,
        "chapter": resource.chapter_title or resource.title or "",
        "index": idx or 1,
        "source": resource.source_id,
        "publish_date": None,
        "download_date": dl_val,
        "quality": (artifact.quality if artifact else "") or "",
        "resolution": (f"{artifact.quality}p" if artifact and str(artifact.quality).isdigit() else (artifact.quality if artifact else "")),
        "audio_quality": (artifact.audio_mode if artifact else "") or "",
        "language": resource.language or (artifact.language if artifact else "") or "",
        "format": (artifact.format_name if artifact else "") or "",
        "resource_id": resource.resource_id[:12],
        "content_type": resource.content_type,
    }
