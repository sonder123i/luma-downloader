"""Offline library projections. Never serialize a queue task or a parser result."""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from urllib.parse import unquote

from . import domestic_share, source_choice

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS library_works (
       history_id TEXT PRIMARY KEY REFERENCES histories ON DELETE CASCADE,
       site TEXT NOT NULL, canonical_id TEXT NOT NULL, part INTEGER,
       media_type TEXT NOT NULL, activity TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS work_activity ON library_works(activity DESC,history_id)",
    """CREATE TABLE IF NOT EXISTS library_versions (
       source TEXT NOT NULL, task_id TEXT NOT NULL, history_id TEXT NOT NULL REFERENCES histories,
       site TEXT NOT NULL, canonical_id TEXT NOT NULL, part INTEGER, kind TEXT NOT NULL,
       parent_id TEXT NOT NULL, spec TEXT NOT NULL, size INTEGER, modified INTEGER, file_id TEXT,
       PRIMARY KEY(source,task_id),
       FOREIGN KEY(source,task_id) REFERENCES completed_files ON DELETE CASCADE)""",
    "CREATE INDEX IF NOT EXISTS work_files ON library_versions(history_id,kind)",
    "CREATE INDEX IF NOT EXISTS work_source ON library_versions(site,canonical_id,part)",
)
TYPES = {
    "download": "video", "record_live": "video", "download_clip": "clip",
    "download_cover": "cover", "download_subtitle": "subtitle",
    "download_danmaku": "danmaku", "download_comments": "comments",
    "download_audio": "audio", "download_original_audio": "audio",
}
LABELS = {"video": "视频", "clip": "片段", "cover": "封面", "image": "图片",
          "subtitle": "字幕", "audio": "音频", "danmaku": "弹幕", "comments": "评论", "file": "文件"}
PICTURES = {".jpg", ".jpeg", ".png", ".webp"}
SENSITIVE = re.compile(r"(?i)://|(?:authorization|cookie|bearer|signature|token|sign|password|pwd|api[_-]?key)[\s:=]")


def safe_title(value):
    return "" if SENSITIVE.search(unquote(value)) else value[:512]


def public_identity(url):
    try:
        result = domestic_share.identity(url)
    except (ValueError, TypeError):
        return {}
    return result if result.get("canonicalId") else {}


def add_work(db, history_id, source, url, activity):
    work = public_identity(url) if source == "video" else {}
    db.execute("INSERT INTO library_works VALUES(?,?,?,?,?,?)",
               (history_id, work.get("site", source), work.get("canonicalId", ""),
                work.get("part"), work.get("mediaType", ""), activity))


def local_info(path):
    """Do not follow links or probe remote shares during an archive scan."""
    try:
        if not path.is_absolute() or path.drive.startswith("\\\\"):
            return "unavailable", None
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            return "present", (info.st_size, info.st_mtime_ns, f"{info.st_dev}:{info.st_ino}" if info.st_ino else "")
    except (FileNotFoundError, NotADirectoryError):
        return "missing", None
    except (OSError, ValueError):
        pass
    return "unavailable", None


def file_state(path, stamp, directories=None):
    state, current = local_info(path)
    if stamp is None:
        return state
    if current:
        return "present" if current == stamp else "replaced"
    if state != "missing" or not stamp[2]:
        return state
    # A disappeared path alone cannot establish deletion. Identify local renames
    # by file ID and stamp, never by basename or size alone.
    if directories is None:
        directories = {}
    root = path.parent
    if root not in directories:
        candidates, subdirs = {}, []
        directories[root] = candidates, subdirs
        try:
            with os.scandir(root) as entries:
                for index, item in enumerate(entries):
                    if index >= 2048:
                        break
                    if item.is_file(follow_symlinks=False):
                        candidates[item.inode()] = Path(item.path)
                    elif len(subdirs) < 16 and item.is_dir(follow_symlinks=False) and not os.path.isjunction(item.path):
                        subdirs.append(Path(item.path))
        except OSError:
            pass
    candidates, subdirs = directories[root]
    candidate = candidates.get(int(stamp[2].split(":")[-1]))
    if candidate and local_info(candidate)[1] == stamp:
        return "moved"
    return "moved" if any(local_info(folder / path.name)[1] == stamp for folder in subdirs) else "missing"


def atom(value):
    return value if isinstance(value, str) and re.fullmatch(r"[\w.-]{1,80}", value) else ""


def describe(task, path, work):
    """Separate measured media from requested settings and allowlist metadata."""
    url = task.get("url") or ""
    child = public_identity(url.partition("#")[0]) if isinstance(url, str) else {}
    identity = child or work
    operation = atom(task.get("operation", "download" if task else ""))
    kind = TYPES.get(operation, "file")
    suffix = path.suffix.lower()
    if suffix in PICTURES and kind != "cover":
        kind = "image"
    elif kind == "file":
        if suffix in {".mp4", ".webm", ".mkv", ".mov", ".avi"}:
            kind = "video"
        elif suffix in {".mp3", ".m4a", ".flac", ".wav", ".opus"}:
            kind = "audio"
        elif suffix in {".srt", ".vtt", ".ass"}:
            kind = "subtitle"
    if task.get("embed"):
        kind = "video"
    media = task.get("media") or task.get("original_audio") or {}
    media = media if isinstance(media, dict) else {}
    policy = atom(task.get("policy"))
    spec = dict(identity, kind=kind, operation=operation, extension=atom(suffix),
                policy=policy if policy in source_choice.POLICIES else "",
                verified=task.get("verified") is True, codec=atom(media.get("codec")),
                parentId=atom(task.get("parent_id")), embedded=bool(task.get("embed")))
    for key in ("width", "height", "duration", "fps", "rate", "channels"):
        if type(media.get(key)) in (int, float) and 0 < media[key] < 10**10:
            spec[key] = media[key]
    for key in ("audio", "subtitles"):
        if isinstance(media.get(key), list):
            spec[key] = [atom(v) for v in media[key][:64] if atom(v)]
    clip = task.get("clip_range")
    if isinstance(clip, dict):
        a, b = clip.get("start_ms"), clip.get("end_ms")
        if type(a) is int and type(b) is int and 0 <= a < b:
            spec["clip"] = [a, b]
    track = task.get("subtitle_track")
    if isinstance(track, dict):
        spec["track"] = {k: atom(track.get(k)) for k in ("language", "kind", "bili_preference") if atom(track.get(k))}
    if isinstance(url, str) and re.fullmatch(
            r"media=(?:image|live|video)\.\d{1,4}\.[a-f0-9]{16}|link-social=(?:image|video)\.[a-f0-9]{64}",
            url.partition("#")[2]):
        spec["selection"] = url.partition("#")[2]
    return spec


def add_version(db, source, task_id, hid, path, timestamp, task=None):
    row = db.execute("SELECT w.*,h.reopen_url FROM library_works w JOIN histories h USING(history_id)"
                     " WHERE history_id=?", (hid,)).fetchone()
    work = dict(site=row["site"], canonicalId=row["canonical_id"], mediaType=row["media_type"], part=row["part"])
    if row["canonical_id"]:
        work["canonicalUrl"] = public_identity(row["reopen_url"]).get("canonicalUrl")
    spec = describe(task if source == "video" and task else {}, path, work)
    stamp = local_info(path)[1]
    if not stamp or not stamp[0]:
        spec["verified"] = False
    if task and task.get("fileStamp") and (not stamp or list(stamp[:2]) != task["fileStamp"]):
        spec["verified"] = False
        saved = task["fileStamp"]
        if isinstance(saved, list) and len(saved) == 2 and all(type(v) is int and 0 <= v < 2**63 for v in saved):
            stamp = (*saved, "")
    db.execute("INSERT INTO library_versions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (source, task_id, hid, spec["site"], spec["canonicalId"], spec.get("part"), spec["kind"],
                spec["parentId"], json.dumps(spec, ensure_ascii=False), *(stamp or (None, None, None))))
    db.execute("UPDATE library_works SET activity=max(activity,?) WHERE history_id=?", (timestamp, hid))


def caption(spec):
    parts = [LABELS.get(spec.get("kind"), "文件")]
    if spec.get("part"):
        parts.append(f"P{spec['part']}")
    if spec.get("height"):
        parts.append(f"{spec['height']}p")
    if spec.get("clip"):
        a, b = spec["clip"]
        parts.append(f"{a/1000:g}–{b/1000:g} 秒")
    parts.extend((spec.get("codec"), source_choice.POLICIES.get(spec.get("policy"))))
    parts.extend(spec.get("track", {}).values())
    if spec.get("parentId"):
        parts.append("附件")
    return " · ".join(filter(None, parts))
