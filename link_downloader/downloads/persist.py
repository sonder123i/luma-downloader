"""Atomic JSON file persistence with backup on corruption."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path


def source_id(task_id: str, url: str) -> str:
    """Bind checkpoints to the exact source without storing its query."""
    return hashlib.sha256(f"{task_id}\0{url}".encode("utf-8")).hexdigest()


def atomic_write_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{secrets.token_hex(6)}.tmp")
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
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
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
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
