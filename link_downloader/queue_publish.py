"""Durable publish intent and reconciliation for queue-driven downloads.

Before a finished staged product is published under a candidate name, the
queue persists a small pending-publish record on the task (same atomic
``video-tasks.json`` snapshot, so old task files stay readable).  The record
holds only the task id, the actual candidate relative name, the staged file
name, the stage ownership token and the staged product's stable file identity
(device/inode), size and mtime; it never stores the source URL.

A later reconciliation only trusts a file whose path stays directly inside the
task's save directory, whose path has no link or junction, and whose identity
matches the recorded staged product.  Same-name or same-size files alone are
never claimed and user files are never removed.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from . import product_check, stage_cleanup

REQUIRED_KEYS = frozenset({
    "taskId", "name", "stage", "stageToken", "source",
    "dev", "ino", "size", "mtimeNs",
})
OPTIONAL_KEYS = frozenset({"media", "originalAudio", "skipped"})
_TOKEN = re.compile(r"[0-9a-f]{32}\Z")
_STAGE_NAME = re.compile(r"\.link-download-[A-Za-z0-9_]{6,16}\Z")
_NUMBERED = re.compile(r"(.*) \(([1-9][0-9]*)\)\Z")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_INT64_MAX = 2**63 - 1
_INT64_MIN = -(2**63)
_DECIMAL = re.compile(r"[0-9]+\Z")
_BINDING_KEYS = frozenset({"name", "token"})


def valid_binding(binding):
    """Minimal preallocated stage pointer persisted on a running task."""
    return (isinstance(binding, dict) and set(binding) == _BINDING_KEYS
            and isinstance(binding.get("name"), str)
            and bool(_STAGE_NAME.fullmatch(binding["name"]))
            and isinstance(binding.get("token"), str)
            and bool(_TOKEN.fullmatch(binding["token"])))


def new_binding():
    """Random stage name and ownership token for one upcoming attempt."""
    import secrets
    return {"name": ".link-download-" + secrets.token_hex(8), "token": secrets.token_hex(16)}


def _signal_number(value):
    """Lossless representation for a stat number crossing Qt's int64 boundary."""
    number = int(value)
    return number if _INT64_MIN <= number <= _INT64_MAX else str(number)


def _identity_number(value):
    """Read an identity field written by this module or by an older build."""
    if isinstance(value, bool):
        raise ValueError("invalid identity")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and _DECIMAL.fullmatch(value):
        return int(value)
    raise ValueError("invalid identity")


class PublishDeferred(OSError):
    """The pre-publish record could not be persisted; nothing was published."""


def _is_link(path):
    path = Path(path)
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    try:
        return bool(callable(is_junction) and is_junction())
    except OSError:
        return True


def valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 255 and name not in {".", ".."}
            and not _BAD_NAME.search(name) and not name.endswith((" ", "."))
            and Path(name).name == name)


def file_identity(path):
    """Stable identity of one regular non-empty file, or None."""
    try:
        path = Path(path)
        if _is_link(path):
            return None
        info = os.lstat(path)
    except (OSError, ValueError, TypeError):
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        return None
    return {"dev": _signal_number(info.st_dev), "ino": _signal_number(info.st_ino),
            "size": _signal_number(info.st_size), "mtimeNs": _signal_number(info.st_mtime_ns)}


def matches_identity(path, record):
    """True only when ``path`` is a regular file with the recorded identity."""
    try:
        path = Path(path)
        if _is_link(path):
            return False
        info = os.lstat(path)
    except (OSError, ValueError, TypeError):
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        return False
    try:
        return (_identity_number(record["dev"]) == int(info.st_dev)
                and _identity_number(record["ino"]) == int(info.st_ino)
                and _identity_number(record["size"]) == int(info.st_size)
                and _identity_number(record["mtimeNs"]) == int(info.st_mtime_ns))
    except (ValueError, TypeError):
        return False


def build_record(task_id, candidate):
    """Build the minimal pending-publish record from a job candidate."""
    stage = Path(candidate["stage"])
    source = candidate["source"]
    identity = candidate.get("identity") or file_identity(stage / source)
    if not isinstance(task_id, str) or not task_id or identity is None:
        raise PublishDeferred("invalid publish candidate")
    record = {
        "taskId": task_id,
        "name": candidate["name"],
        "stage": stage.name,
        "stageToken": candidate.get("stageToken") or "",
        "source": source,
        "dev": _signal_number(identity["dev"]), "ino": _signal_number(identity["ino"]),
        "size": _signal_number(identity["size"]), "mtimeNs": _signal_number(identity["mtimeNs"]),
    }
    media = candidate.get("media")
    if isinstance(media, dict):
        record["media"] = media
    audio = candidate.get("originalAudio")
    if isinstance(audio, dict):
        record["originalAudio"] = audio
    if candidate.get("skipped") is True:
        record["skipped"] = True
    if not valid_record(record, task_id=task_id):
        raise PublishDeferred("invalid publish record")
    return record


def valid_record(record, task_id=None):
    """Strict shape check for the record stored on a task (no URL keys)."""
    if not isinstance(record, dict):
        return False
    keys = set(record)
    if not REQUIRED_KEYS <= keys or keys - REQUIRED_KEYS - OPTIONAL_KEYS:
        return False
    if not isinstance(record["taskId"], str) or not record["taskId"]:
        return False
    if task_id is not None and record["taskId"] != task_id:
        return False
    if not valid_name(record["name"]) or not valid_name(record["source"]):
        return False
    if not isinstance(record["stage"], str) or not _STAGE_NAME.fullmatch(record["stage"]):
        return False
    token = record["stageToken"]
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return False
    for key, minimum in (("dev", 0), ("ino", 0), ("size", 1), ("mtimeNs", 1)):
        try:
            value = _identity_number(record[key])
        except (ValueError, TypeError, KeyError):
            return False
        if value < minimum:
            return False
    if "media" in record and not isinstance(record["media"], dict):
        return False
    if "originalAudio" in record and not isinstance(record["originalAudio"], dict):
        return False
    if "skipped" in record and record["skipped"] is not True:
        return False
    return True


def save_directory(task):
    """Return the resolved original save directory, or None when unusable."""
    try:
        folder = Path(task["saveDir"])
        if not folder.is_absolute():
            return None
        folder = folder.resolve(strict=True)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return folder if folder.is_dir() else None


def candidate_path(save_dir, name):
    """Return the candidate path directly inside ``save_dir``, or None."""
    folder = Path(save_dir)
    if not valid_name(name):
        return None
    candidate = folder / name
    if candidate.parent != folder or _is_link(candidate):
        return None
    try:
        if candidate.parent.resolve(strict=True) != folder.resolve(strict=True):
            return None
    except (OSError, ValueError, RuntimeError):
        return None
    return candidate


def staged_source(record, save_dir):
    """Return the verified staged file for ``record``, or None."""
    folder = Path(save_dir)
    stage = folder / record["stage"]
    if not stage_cleanup.stage_owned(stage, record["stageToken"], parent=folder):
        return None
    if not valid_name(record["source"]):
        return None
    source = stage / record["source"]
    if source.parent != stage or _is_link(source):
        return None
    try:
        if source.parent.resolve(strict=True) != stage.resolve(strict=True):
            return None
    except (OSError, ValueError, RuntimeError):
        return None
    return source if matches_identity(source, record) else None


def next_candidate_name(name):
    path = Path(name)
    match = _NUMBERED.fullmatch(path.stem)
    if match:
        return f"{match.group(1)} ({int(match.group(2)) + 1}){path.suffix}"
    return f"{path.stem} (2){path.suffix}"


def publish_no_overwrite(source, target):
    """Same-volume no-overwrite move (Windows) or hard link (POSIX)."""
    if os.name == "nt":
        source.rename(target)
    else:
        os.link(source, target)


def publish_staged(staged, folder, preferred, *, allow_numbering=True):
    """Publish a verified staged product without overwriting any existing file.

    ``preferred`` is tried first, then the same automatic-numbering sequence
    used by a direct publish.  Returns the actual target or None.
    """
    # General downloads can legitimately be empty. Media reconciliation
    # separately requires a non-empty product.
    try:
        origin = os.lstat(staged)
    except OSError:
        return None
    if not stat.S_ISREG(origin.st_mode) or _is_link(staged):
        return None
    candidate = candidate_path(folder, preferred)
    if candidate is None:
        return None
    current = preferred
    for _ in range(10000):
        if not candidate.exists():
            try:
                publish_no_overwrite(staged, candidate)
            except FileExistsError:
                pass
            except OSError:
                return None
            else:
                try:
                    result = os.lstat(candidate)
                except OSError:
                    return None
                if (os.path.samestat(origin, result) and origin.st_size == result.st_size
                        and origin.st_mtime_ns == result.st_mtime_ns and not _is_link(candidate)):
                    return candidate
                return None
        if not allow_numbering:
            return None
        next_name = next_candidate_name(current)
        if next_name == current:
            return None
        current = next_name
        candidate = candidate_path(folder, current)
        if candidate is None:
            return None
    return None


def remove_published_stage(record, save_dir):
    """Best-effort verified cleanup of the staging folder after reconcile."""
    try:
        stage_cleanup.remove_stage(Path(save_dir) / record["stage"], record["stageToken"],
                                   parent=save_dir)
        return True
    except (stage_cleanup.CleanupRefused, OSError):
        return False
