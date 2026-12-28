"""Safe removal of download staging folders owned by this client.

A stage folder is created with ``tempfile.mkdtemp`` inside the save directory
and a sibling ownership file (``<stage name>.owner``) records a random token
for that single attempt.  The worker only ever sees the stage folder itself,
so its own discard logic cannot remove the ownership record.  Cleanup only
ever removes that one directory: the token in the sibling file must match,
the folder must sit directly inside the task's save directory, and links,
junctions or other reparse points are never followed.  A structured record of
an unremoved folder is kept on the task so a later attempt can verify it again
instead of trusting a path alone.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import tempfile
from pathlib import Path

STAGE_PREFIX = ".link-download-"
OWNER_SUFFIX = ".owner"
READY_NAME = ".luma-ready.json"
_TOKEN = re.compile(r"[0-9a-f]{32}\Z")
_NAME = re.compile(r"\.link-download-[A-Za-z0-9_]{6,16}\Z")
_MAX_OWNER_BYTES = 64


class CleanupRefused(OSError):
    """The folder could not be proven to be our own staging directory."""


def _owner_path(stage):
    stage = Path(stage)
    return stage.parent / (stage.name + OWNER_SUFFIX)


def _write_owner(folder, stage, token):
    owner = _owner_path(stage)
    # A partial owner marker would permanently block reuse of this binding.
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(dir=folder, prefix=".luma-owner-", suffix=".tmp")
        try:
            payload = token.encode("ascii")
            if os.write(fd, payload) != len(payload):
                raise OSError("incomplete stage owner record")
            os.fsync(fd)
        finally:
            os.close(fd)
        if os.name == "nt":
            os.rename(temporary, owner)  # Windows refuses an existing destination.
            temporary = None
        else:
            os.link(temporary, owner)
            os.unlink(temporary)
            temporary = None
            directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    except OSError:
        # Without an ownership record the folder must not be left behind.
        try:
            os.rmdir(stage)
        except OSError:
            pass
        raise
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


def create_stage(folder):
    """Create one staging folder inside ``folder`` and return ``(path, token)``."""
    folder = Path(folder)
    stage = Path(tempfile.mkdtemp(dir=folder, prefix=STAGE_PREFIX))
    token = secrets.token_hex(16)
    _write_owner(folder, stage, token)
    return stage, token


def reserve_stage(folder, name, token):
    """Recreate the exact staging folder named by a persisted task binding.

    The folder name and owner token are preallocated in the task's running
    record before the worker starts, so a restarted queue can find the one
    folder it owns without scanning.  An existing folder or a non-matching
    owner record is refused rather than reused.
    """
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise CleanupRefused("invalid stage name")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise CleanupRefused("invalid stage token")
    folder = Path(folder)
    if not folder.is_absolute() or not folder.is_dir():
        raise CleanupRefused("invalid save directory")
    stage = folder / name
    if _is_link(stage):
        raise CleanupRefused("stage is a link")
    try:
        os.mkdir(stage)
    except FileExistsError:
        if not stage_owned(stage, token, parent=folder):
            raise CleanupRefused("stage already exists") from None
        return stage, token
    try:
        _write_owner(folder, stage, token)
    except OSError:
        try:
            os.rmdir(stage)
        except OSError:
            pass
        raise
    return stage, token


_PARTIAL_SUFFIXES = (".part", ".tmp", ".temp", ".ytdl")


def stage_has_product(stage):
    """True when a bound stage holds a non-partial regular file.

    Used only for our own verified stage after a crash before the ready
    record: such a file may be an already finished product, so the queue keeps
    the pointer and pauses for review instead of deleting or redownloading.
    """
    try:
        stage = Path(stage)
        if not stage.is_dir() or _is_link(stage):
            return False
    except (OSError, TypeError, ValueError):
        return False
    for entry in list(os.scandir(stage)):
        if entry.is_symlink() or _is_link(entry.path):
            return True
        if entry.is_dir(follow_symlinks=False):
            if stage_has_product(entry.path):
                return True
            continue
        lowered = entry.name.lower()
        if lowered.startswith(".") or lowered.endswith(_PARTIAL_SUFFIXES):
            continue
        if entry.is_file(follow_symlinks=False):
            return True
    return False


def valid_ready(record, task_id, token):
    """Minimal ready record written atomically only after output verification."""
    required = {"taskId", "stageToken", "filename", "candidate", "identity"}
    optional = {"media", "originalAudio", "skipped"}
    if not isinstance(record, dict) or not required <= set(record) or set(record) - required - optional:
        return False
    filename, candidate = record.get("filename"), record.get("candidate")
    identity = record.get("identity")
    if not (record.get("taskId") == task_id and record.get("stageToken") == token):
        return False
    if not all(isinstance(name, str) and 0 < len(name) <= 255
               and Path(name).name == name and name not in {".", ".."}
               and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
               for name in (filename, candidate)):
        return False
    if not isinstance(identity, dict) or set(identity) != {"dev", "ino", "size", "mtimeNs"}:
        return False
    for key in identity:
        value = identity[key]
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            return False
        if isinstance(value, str) and not re.fullmatch(r"[0-9]+", value):
            return False
    for key in ("media", "originalAudio"):
        if key in record and not isinstance(record[key], dict):
            return False
    if "skipped" in record and record["skipped"] is not True:
        return False
    return True


def write_ready(stage, record):
    """Atomically write the minimal ready record inside a verified stage."""
    stage = Path(stage)
    target = stage / READY_NAME
    if _is_link(target):
        raise CleanupRefused("ready record is a link")
    temp = stage / (READY_NAME + f".{secrets.token_hex(6)}.tmp")
    data = json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8")
    try:
        fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temp, target)
    finally:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
    return target


def read_ready(stage, task_id, token):
    """Return the verified ready record inside ``stage``, or None."""
    stage = Path(stage)
    path = stage / READY_NAME
    if not _regular_file(path):
        return None
    try:
        if os.lstat(path).st_size > 4096:
            return None
        record = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    return record if valid_ready(record, task_id, token) else None


def valid_record(record):
    """True for the minimal structured record stored on a task."""
    if not isinstance(record, dict) or set(record) != {"path", "token", "dir"}:
        return False
    path, token, folder = record.get("path"), record.get("token"), record.get("dir")
    if not all(isinstance(value, str) and value and "\x00" not in value
               for value in (path, token, folder)):
        return False
    if not _TOKEN.fullmatch(token):
        return False
    try:
        stage, parent = Path(path), Path(folder)
    except (TypeError, ValueError):
        return False
    return (stage.is_absolute() and parent.is_absolute() and bool(_NAME.fullmatch(stage.name))
            and stage.parent == parent)


def cleanup_hint(path):
    """The recoverable hint kept next to a pending cleanup record."""
    return f"临时文件夹未能清理：{path}"


def stage_owned(stage, token, parent=None):
    """True only for a directory carrying our owner record for ``token``."""
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return False
    try:
        stage = Path(stage)
    except TypeError:
        return False
    if not stage.is_absolute() or not _NAME.fullmatch(stage.name) or _is_link(stage):
        return False
    try:
        info = os.lstat(stage)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    if parent is not None:
        try:
            if stage.parent.resolve(strict=True) != Path(parent).resolve(strict=True):
                return False
        except (OSError, ValueError, RuntimeError):
            return False
    owner = stage.parent / (stage.name + OWNER_SUFFIX)
    try:
        return (_regular_file(owner) and os.lstat(owner).st_size <= _MAX_OWNER_BYTES
                and owner.read_bytes().decode("ascii") == token)
    except (OSError, UnicodeDecodeError):
        return False


def _is_link(path):
    path = Path(path)
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    try:
        if callable(is_junction) and is_junction():
            return True
    except OSError:
        return True
    return False


def _regular_file(path):
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and not _is_link(path)


def _check_owner(owner, token):
    if not _regular_file(owner):
        raise CleanupRefused("stage owner record is missing")
    try:
        if os.lstat(owner).st_size > _MAX_OWNER_BYTES:
            raise CleanupRefused("stage owner record is invalid")
        if owner.read_bytes().decode("ascii") != token:
            raise CleanupRefused("stage owner record does not match")
    except (OSError, UnicodeDecodeError):
        raise CleanupRefused("stage owner record is unreadable") from None


def _check_tree(path):
    """Refuse any link or junction anywhere in the tree before deleting."""
    for entry in list(os.scandir(path)):
        child = Path(entry.path)
        if entry.is_symlink() or _is_link(child):
            raise CleanupRefused(str(child))
        if entry.is_dir(follow_symlinks=False):
            _check_tree(child)


def _remove_children(path):
    for entry in list(os.scandir(path)):
        child = Path(entry.path)
        if entry.is_symlink() or _is_link(child):
            raise CleanupRefused(str(child))
        if entry.is_dir(follow_symlinks=False):
            _remove_children(child)
            os.rmdir(child)
        else:
            os.unlink(child)


def remove_stage(stage, token, *, parent=None):
    """Remove one verified staging folder.

    Returns True when the folder is gone.  Raises :class:`CleanupRefused` when
    ownership, location or the tree shape cannot be verified; the folder and
    its owner record are then left untouched.  Missing folders are already
    clean.
    """
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise CleanupRefused("invalid stage token")
    try:
        stage = Path(stage)
    except TypeError:
        raise CleanupRefused("invalid stage path") from None
    if not stage.is_absolute() or not _NAME.fullmatch(stage.name):
        raise CleanupRefused("unexpected stage path")
    if _is_link(stage):
        raise CleanupRefused("stage is a link")
    try:
        info = os.lstat(stage)
    except FileNotFoundError:
        # The folder is already gone.  Only a matching owner record of ours
        # is dropped; anything else is left untouched.
        owner = _owner_path(stage)
        if _regular_file(owner):
            try:
                if os.lstat(owner).st_size <= _MAX_OWNER_BYTES and \
                        owner.read_bytes().decode("ascii") == token:
                    os.unlink(owner)
            except (OSError, UnicodeDecodeError):
                pass
        return True
    except OSError:
        raise CleanupRefused("stage is unavailable") from None
    if not stat.S_ISDIR(info.st_mode):
        raise CleanupRefused("stage is not a directory")
    if parent is not None:
        try:
            if stage.parent.resolve(strict=True) != Path(parent).resolve(strict=True):
                raise CleanupRefused("stage is outside the save directory")
        except (OSError, ValueError, RuntimeError):
            raise CleanupRefused("save directory is unavailable") from None
    owner = _owner_path(stage)
    _check_owner(owner, token)
    _check_tree(stage)
    _remove_children(stage)
    os.rmdir(stage)
    # The owner record goes last so an interrupted removal stays verifiable.
    os.unlink(owner)
    return True
