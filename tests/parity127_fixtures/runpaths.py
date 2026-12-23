"""Per-run isolated directories for the parity127 acceptance suite.

Every run gets its own directory below
``<repo>/.tmp/parity127/独立成品验收套件/runs/`` containing separate
``logs/``, ``evidence/``, ``samples/`` (copies of the local assets and TLS
certificates) and ``work/`` (per-case user directories: profile, AppData,
TEMP, XDG, Qt cache, default Downloads and stage/output dirs).

Direct ``unittest`` runs (without the group runner) also allocate a fresh
unique run directory per process, so two concurrent runs can never share
logs, evidence, samples, user directories, manifests or child paths.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
HERE = TESTS / "parity127_fixtures"
GROUP = ROOT / ".tmp" / "parity127" / "独立成品验收套件"
RUNS_ROOT = GROUP / "runs"
ASSETS_SRC = HERE / "assets"
CERTS_SRC = HERE / "certs"

_DIRECT_RUN_ROOT: Path | None = None
_LOCK_NAME = "run.lock"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def live_owner(run_root: str | Path) -> bool:
    """True when the run's lock owner pid is still running."""
    lock = read_lock(run_root)
    try:
        return _pid_alive(int(lock.get("pid") or 0))
    except (TypeError, ValueError):
        return False


def _write_lock(run_root: Path, *, role: str) -> Path:
    lock = run_root / _LOCK_NAME
    payload = {"pid": os.getpid(), "role": role, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise FileExistsError(f"run directory is already occupied: {run_root}") from error
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    return lock


def read_lock(run_root: str | Path) -> dict:
    lock = Path(run_root) / _LOCK_NAME
    try:
        return json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_occupied(run_root: str | Path) -> bool:
    run_root = Path(run_root)
    if not run_root.exists():
        return False
    if not run_root.is_dir():
        return True
    if any(run_root.iterdir()):
        return True
    return False


def _verify_owned(run_root: Path) -> Path:
    """A child must only use a run tree whose lock is held by a live owner."""
    lock = read_lock(run_root)
    owner = os.environ.get("PARITY127_RUN_OWNER_PID", "").strip()
    pid = int(lock.get("pid") or 0)
    if not lock or "pid" not in lock:
        raise SystemExit(f"refusing to use run directory without an owner lock: {run_root}")
    if owner and str(pid) != owner:
        raise SystemExit(f"run lock owner mismatch for {run_root}: {pid} != {owner}")
    if not _pid_alive(pid):
        raise SystemExit(f"run lock owner is not running for {run_root}: pid={pid}")
    return run_root


def current_run_root(prefix: str = "direct") -> Path:
    """Run root for this process: runner-provided (must be locked), or a fresh unique one."""
    env_root = os.environ.get("PARITY127_RUN_ROOT", "").strip()
    if env_root:
        root = Path(env_root)
        if not is_under_group(root):
            raise ValueError(f"PARITY127_RUN_ROOT is outside group temp: {root}")
        _verify_owned(root.resolve())
        ensure_layout(root.resolve())
        return root.resolve()
    global _DIRECT_RUN_ROOT
    if _DIRECT_RUN_ROOT is None:
        root = create_run_dir(prefix=prefix, role="direct-unittest")
        ensure_layout(root)
        _DIRECT_RUN_ROOT = root
    return _DIRECT_RUN_ROOT


def is_under_group(path: str | Path) -> bool:
    try:
        Path(path).resolve().relative_to(GROUP.resolve())
        return True
    except (ValueError, OSError):
        return False


def is_under_group_work(path: str | Path) -> bool:
    """Legacy helper: base must live below the group work/ or runs/ tree."""
    if not is_under_group(path):
        return False
    rel = Path(path).resolve().relative_to(GROUP.resolve())
    return bool(rel.parts) and rel.parts[0] in {"work", "runs"}


def new_run_id(prefix: str = "run") -> str:
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def create_run_dir(explicit: str | Path | None = None, *, prefix: str = "run",
                   runs_root: str | Path | None = None, role: str = "run") -> Path:
    """Allocate a fresh run directory; an existing explicit path is refused."""
    if explicit is not None:
        path = Path(explicit)
        if not is_under_group(path):
            raise ValueError(f"refusing run directory outside group temp: {path}")
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"refusing to overwrite occupied output: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.mkdir(exist_ok=False)
        _write_lock(path, role=role)
        return path.resolve()
    root = Path(runs_root) if runs_root is not None else RUNS_ROOT
    if not is_under_group(root):
        raise ValueError(f"refusing runs root outside group temp: {root}")
    root.mkdir(parents=True, exist_ok=True)
    for _ in range(50):
        candidate = root / new_run_id(prefix)
        try:
            candidate.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        _write_lock(candidate, role=role)
        return candidate.resolve()
    raise RuntimeError(f"could not allocate a unique run directory under {root}")


def ensure_samples(run_root: str | Path) -> tuple[Path, Path]:
    """Copy the fixture assets and certificates into this run's own tree."""
    run_root = Path(run_root)
    dst_root = run_root / "samples"
    assets = dst_root / "assets"
    certs = dst_root / "certs"
    if not assets.is_dir() or not any(assets.iterdir()):
        assets.mkdir(parents=True, exist_ok=True)
        for src in sorted(ASSETS_SRC.iterdir()):
            if src.is_file():
                shutil.copy2(src, assets / src.name)
    if not certs.is_dir() or not any(certs.iterdir()):
        certs.mkdir(parents=True, exist_ok=True)
        for src in sorted(CERTS_SRC.iterdir()):
            if src.is_file():
                shutil.copy2(src, certs / src.name)
    return assets, certs


def ensure_layout(run_root: str | Path) -> dict[str, Path]:
    run_root = Path(run_root)
    layout = {
        "run": run_root,
        "logs": run_root / "logs",
        "case_logs": run_root / "logs" / "cases",
        "evidence": run_root / "evidence",
        "work": run_root / "work",
    }
    for key in ("logs", "case_logs", "evidence", "work"):
        layout[key].mkdir(parents=True, exist_ok=True)
    assets, certs = ensure_samples(run_root)
    layout["samples_assets"] = assets
    layout["samples_certs"] = certs
    return layout


def check_owner(run_root: str | Path) -> None:
    """Refuse to use a run tree whose lock belongs to a dead or foreign owner."""
    root = Path(run_root)
    owner = os.environ.get("PARITY127_RUN_OWNER_PID", "").strip()
    if not owner:
        return
    lock = read_lock(root)
    if str(lock.get("pid") or "") != owner:
        raise SystemExit(f"run lock owner mismatch for {root}: {lock.get('pid')} != {owner}")
    if not _pid_alive(int(owner)):
        raise SystemExit(f"run lock owner is not running for {root}: pid={owner}")


def child_env(run_root: str | Path) -> dict[str, str]:
    """Environment entries that bind every child to this run's own paths."""
    layout = ensure_layout(run_root)
    lock = read_lock(run_root)
    return {
        "PARITY127_RUN_ROOT": str(layout["run"]),
        "PARITY127_RUN_OWNER_PID": str(lock.get("pid") or ""),
        "PARITY127_SAMPLES_DIR": str(layout["samples_assets"]),
        "PARITY127_CERTS_DIR": str(layout["samples_certs"]),
    }


def write_manifest(run_root: str | Path, stage: str, payload: dict) -> Path:
    """Merge one stage into the run's manifest (written atomically)."""
    run_root = Path(run_root)
    manifest = run_root / "manifest.json"
    data = {}
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data.setdefault("run", str(run_root))
    data.setdefault("lock", read_lock(run_root))
    data[stage] = payload
    data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    tmp = manifest.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, manifest)
    return manifest


def record_case(run_root: str | Path, case: str, payload: dict) -> Path:
    """Merge one isolated case outcome into the run manifest's ``cases`` map."""
    run_root = Path(run_root)
    manifest = run_root / "manifest.json"
    data = {}
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data.setdefault("run", str(run_root))
    data.setdefault("lock", read_lock(run_root))
    data.setdefault("cases", {})[case] = payload
    data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    tmp = manifest.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, manifest)
    return manifest


def sha256_file(path: str | Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint_tree(root: str | Path) -> dict:
    """sha256/size/mtime for every non-bytecode file below ``root``."""
    root = Path(root)
    out: dict[str, dict] = {}
    if not root.is_dir():
        return out
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        info = path.stat()
        out[path.relative_to(root).as_posix()] = {
            "sha256": sha256_file(path), "size": info.st_size, "mtime_ns": info.st_mtime_ns,
        }
    return out


def diff_trees(before: dict, after: dict) -> dict:
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after)
                     if before[k].get("sha256") != after[k].get("sha256"))
    return {"added": added, "removed": removed, "changed": changed}
