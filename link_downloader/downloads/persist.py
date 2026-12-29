"""Atomic JSON file persistence with backup on corruption."""
from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import stat
from pathlib import Path

from .models import SCHEMA_VERSION, STATUSES

MAX_JSON_BYTES = 32 * 1024 * 1024

_SETTINGS_POS_INT_KEYS = frozenset({
    "max_concurrent_tasks", "global_connection_budget", "task_connection_budget",
    "origin_connection_budget", "default_connections",
})
_SETTINGS_NONNEG_INT_KEYS = frozenset({"global_speed_bps", "auto_retries"})
_SETTINGS_BOOL_KEYS = frozenset({
    "notify_on_complete", "open_dir_on_complete", "aria2_enabled", "manager_enabled", "schedule_enabled",
})
_SETTINGS_STR_KEYS = frozenset({
    "save_dir", "default_engine", "conflict_policy", "completion_action",
    "aria2_binary", "verify_sha256_default",
})
_TASK_NONNEG_INT_KEYS = frozenset({
    "downloadedBytes", "transferredBytes", "priority", "connections",
    "retryCount", "autoRetries", "speedLimitBps",
})
_TASK_NONNEG_NUM_KEYS = frozenset({
    "createdAt", "updatedAt", "elapsedSec", "avgSpeedBps", "peakSpeedBps",
    "speedBps", "scheduleStart", "scheduleEnd",
})
_TASK_BOOL_KEYS = frozenset({
    "rangeSupported", "resumeSupported", "globalEnabled", "schedulePolicyEnabled", "authRequired",
})
_TASK_STR_KEYS = frozenset({
    "displayUrl", "category", "engineRequested", "engineUsed", "engineExternalId",
    "etag", "lastModified", "mimeType", "sha256", "errorCode", "errorMessage", "errorAction",
    "scheduleMissedPolicy", "partName", "conflictPolicy", "sourceId", "publishedIdentity",
    "filenameSource",
})


class StoreTooLarge(OSError):
    """The next snapshot would not be readable by this application."""


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"invalid JSON constant: {token}")


def _is_nonneg_int(value) -> bool:
    return type(value) is int and value >= 0


def _is_nonneg_num(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _validate_settings(settings: dict) -> None:
    for key, value in settings.items():
        if key in _SETTINGS_POS_INT_KEYS:
            if type(value) is not int or value < 1:
                raise ValueError(f"invalid setting: {key}")
        elif key in _SETTINGS_NONNEG_INT_KEYS:
            if not _is_nonneg_int(value):
                raise ValueError(f"invalid setting: {key}")
        elif key in _SETTINGS_BOOL_KEYS:
            if type(value) is not bool:
                raise ValueError(f"invalid setting: {key}")
        elif key in _SETTINGS_STR_KEYS:
            if not isinstance(value, str):
                raise ValueError(f"invalid setting: {key}")


def _validate_task_row(row: dict, seen: set[str]) -> None:
    if (not isinstance(row, dict) or not isinstance(row.get("taskId"), str)
            or not row["taskId"] or row["taskId"] in seen
            or row.get("status") not in STATUSES
            or not all(isinstance(row.get(k), str) and row[k] for k in ("url", "saveDir", "filename"))):
        raise ValueError("invalid or duplicate task")
    if "schema" in row and (type(row["schema"]) is not int or row["schema"] != SCHEMA_VERSION):
        raise ValueError("invalid task schema")
    if "size" in row and row["size"] is not None and not _is_nonneg_int(row["size"]):
        raise ValueError("invalid task size")
    for key in _TASK_NONNEG_INT_KEYS:
        if key in row and not _is_nonneg_int(row[key]):
            raise ValueError(f"invalid task field: {key}")
    if "connections" in row and row["connections"] < 1:
        raise ValueError("invalid task connections")
    for key in _TASK_NONNEG_NUM_KEYS:
        if key in row and not _is_nonneg_num(row[key]):
            raise ValueError(f"invalid task field: {key}")
    if "completedAt" in row and row["completedAt"] is not None and not _is_nonneg_num(row["completedAt"]):
        raise ValueError("invalid task completedAt")
    for key in _TASK_BOOL_KEYS:
        if key in row and type(row[key]) is not bool:
            raise ValueError(f"invalid task field: {key}")
    if "checksumVerified" in row and row["checksumVerified"] is not None and type(row["checksumVerified"]) is not bool:
        raise ValueError("invalid task checksumVerified")
    for key in _TASK_STR_KEYS:
        if key in row and not isinstance(row[key], str):
            raise ValueError(f"invalid task field: {key}")
    if "expectedSha256" in row and row["expectedSha256"] is not None and not isinstance(row["expectedSha256"], str):
        raise ValueError("invalid task expectedSha256")
    if "segments" in row:
        segs = row["segments"]
        if not isinstance(segs, list) or not all(
                isinstance(seg, list) and len(seg) == 2
                and _is_nonneg_int(seg[0]) and _is_nonneg_int(seg[1]) and seg[0] <= seg[1]
                for seg in segs):
            raise ValueError("invalid task segments")
    if "_binding" in row and row["_binding"] is not None and not isinstance(row["_binding"], dict):
        raise ValueError("invalid task binding")


def load_task_store(path: Path) -> dict | None:
    """Only a genuinely absent store means a new queue. Never move a failed input."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular task store")
    if info.st_size > MAX_JSON_BYTES:
        raise StoreTooLarge()
    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise StoreTooLarge()
    data = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    if (not isinstance(data, dict) or type(data.get("schema")) is not int
            or data["schema"] != SCHEMA_VERSION or not isinstance(data.get("tasks"), list)
            or ("settings" in data and not isinstance(data["settings"], dict))):
        raise ValueError("invalid task store")
    _validate_settings(data.get("settings", {}))
    seen: set[str] = set()
    for row in data["tasks"]:
        _validate_task_row(row, seen)
        seen.add(row["taskId"])
    return data


def source_id(task_id: str, url: str) -> str:
    """Bind checkpoints to the exact source without storing its query."""
    return hashlib.sha256(f"{task_id}\0{url}".encode("utf-8")).hexdigest()


def atomic_write_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{secrets.token_hex(6)}.tmp")
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    if len(payload) > MAX_JSON_BYTES:
        raise StoreTooLarge("队列文件将超过大小上限，未写入。请先备份并整理历史任务。")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        try:
            pending = memoryview(payload)
            while pending:
                written = os.write(fd, pending)
                if written <= 0:
                    raise OSError("checkpoint write made no progress")
                pending = pending[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def read_json(path: Path, default=None):
    try:
        path = Path(path)
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_JSON_BYTES:
            return default
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        try:
            corrupt = path.with_name(path.name + ".corrupt")
            if path.exists() and not corrupt.exists():
                os.replace(path, corrupt)
        except OSError:
            pass
        return default
