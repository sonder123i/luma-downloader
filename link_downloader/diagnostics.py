"""Local, opt-in JSON diagnostics and per-entry exit markers. No raw log ingestion."""

import json
import os
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtCore import QLockFile

from .brand import CHANNEL, RELEASE_LABEL, VERSION

_MODULES = ("queue", "library", "subscriptions", "extension")
_STATES = ("ready", "disabled", "error")
_CODES = ("network", "timeout", "login_required", "rate_limit", "storage", "invalid", "cancelled")
_FRAMES = ("__main__", "next_ui.app", "next_ui.controller", "video_queue", "download_queue",
           "library", "subscriptions", "extension_bridge", "toolbox", "diagnostics")
_EXCEPTIONS = (ValueError, TypeError, RuntimeError, OSError, MemoryError, AssertionError)


def _choice(value, allowed):
    return value if type(value) is str and value in allowed else "unknown"


def _count(value):
    return value if type(value) is int and 0 <= value <= 2**31 - 1 else None


def _exception(error):
    # Never stringify the exception or use traceback formatting (source, locals, paths).
    frames = []
    tb = error.__traceback__
    while tb:
        name = tb.tb_frame.f_globals.get("__name__")
        module = name.removeprefix("link_downloader.") if type(name) is str else ""
        frames.append([_choice(module, _FRAMES), tb.tb_lineno])
        tb = tb.tb_next
    kind = next((cls.__name__ for cls in _EXCEPTIONS if isinstance(error, cls)), "unknown")
    return {"type": kind, "frames": frames[-16:]}


def _save(path: Path, data: dict):
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as output:
        output.write(payload)
        output.flush()
        os.fsync(output.fileno())
        output.close()
        os.replace(output.name, path)


def export_diagnostics(directory: Path, modules: dict, error: BaseException | None = None) -> Path:
    """Export caller-provided aggregates only. Unknown modules and extra fields are dropped."""
    summary = {}
    for name in _MODULES:
        item = modules.get(name)
        item = item if type(item) is dict else {}
        codes = item.get("errors")
        codes = codes if type(codes) is dict else {}
        summary[name] = {
            "status": _choice(item.get("status"), _STATES),
            "count": _count(item.get("count")),
            "errors": {k: _count(codes[k]) for k in _CODES if k in codes},
        }
    path = directory / "diagnostics.json"
    _save(path, dict(version=VERSION, channel=CHANNEL, label=RELEASE_LABEL,
                     platform=_choice(sys.platform, ("win32", "linux", "darwin")),
                     python=list(sys.version_info[:3]), modules=summary,
                     exception=_exception(error) if error is not None else None))
    return path


def _previous(path):
    # The old marker is untrusted. Reconstruct, never copy it verbatim.
    if path.is_symlink() or not path.is_file():
        return {"reason": "invalid_marker"}
    try:
        with path.open("rb") as f:
            raw = f.read(8193)
        data = json.loads(raw) if len(raw) <= 8192 else None
    except (ValueError, RecursionError):
        data = None
    if type(data) is not dict:
        return {"reason": "invalid_marker"}
    result = {"reason": "unclean_exit", "started": _count(data.get("started"))}
    error = data.get("exception")
    if type(error) is dict:
        frames = error.get("frames")
        result["exception"] = {
            "type": _choice(error.get("type"), tuple(cls.__name__ for cls in _EXCEPTIONS)),
            "frames": [[_choice(f[0], _FRAMES), _count(f[1])]
                       for f in (frames[-16:] if type(frames) is list else [])
                       if type(f) is list and len(f) == 2],
        }
    return result


def run_with_recovery(root: Path | None, entry: str, run) -> int:
    """Record one active session per entry without blocking another instance or changing tasks."""
    if entry not in ("classic", "workbench"):
        raise ValueError("entry")
    if root is None:
        return run()
    folder = root / "diagnostics"
    marker = folder / f"{entry}.running.json"
    lock = QLockFile(str(folder / f"{entry}.lock"))
    lock.setStaleLockTime(0)  # A long-running download is not a stale process.
    record = {"entry": entry, "version": VERSION, "started": int(time.time())}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if lock.tryLock(0):
            if marker.exists():
                _save(folder / f"{entry}.previous.json", {"entry": entry, **_previous(marker)})
            _save(marker, record)
    except OSError:
        if lock.isLocked():
            lock.unlock()
    if not lock.isLocked():
        return run()
    try:
        try:
            code = run()
        except BaseException as error:
            try:
                _save(marker, {**record, "exception": _exception(error)})
            except OSError:
                pass  # Keep the original marker and propagate the original failure.
            raise
        if code == 0:
            try:
                marker.unlink(missing_ok=True)
            except OSError:
                pass
        return code
    finally:
        lock.unlock()
