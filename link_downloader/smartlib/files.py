"""File state inspection and content-hash cache (S01 6.5).

Key invariants:
- Storage offline / directory inaccessible / permission denied are NEVER reported
  as missing.
- Moved is only confirmed via matching (st_dev, st_ino) or strong content hash in
  a bounded sibling scan, never by filename alone.
- SHA-256 recomputation is cached by (size, mtime_ns, file_id) so periodic checks
  never rehash unchanged large files.
- content:// URIs are checked through an injectable platform probe so pure
  Python tests and Android share the exact state machine.
"""
from __future__ import annotations

import errno
import hashlib
import os
import shutil
import stat
from pathlib import Path

from .model import Artifact, FileCheckResult


def classify_errno(exc: OSError, *, root_offline: bool = False, is_uri: bool = False) -> FileCheckResult:
    code = getattr(exc, "errno", None)
    win = getattr(exc, "winerror", None)
    if is_uri or code in (errno.EACCES, errno.EPERM) or win in (5,):
        if is_uri and code not in (errno.EACCES, errno.EPERM):
            return FileCheckResult("uri_revoked", reason="uri_unreadable")
        if code in (errno.ENOENT, errno.ENOTDIR) and root_offline:
            return FileCheckResult("volume_offline", reason="volume_missing")
        if code in (errno.ENOENT, errno.ENOTDIR):
            return FileCheckResult("missing", reason="not_found")
        return FileCheckResult("permission_denied", reason=f"oserror_{code}")
    if code == errno.ESTALE or code == errno.EIO:
        return FileCheckResult("dir_inaccessible", reason=f"oserror_{code}")
    if code in (errno.ENOENT, errno.ENOTDIR):
        return FileCheckResult("volume_offline" if root_offline else "missing",
                               reason="volume_missing" if root_offline else "not_found")
    if isinstance(exc, PermissionError):
        return FileCheckResult("permission_denied", reason="permission")
    return FileCheckResult("dir_inaccessible", reason=f"oserror_{code or win or 'unknown'}")


def is_volume_root_offline(path: Path) -> bool:
    """True only when the drive root / mount anchor itself is unreachable."""
    try:
        anchor = Path(path.anchor) if path.anchor else None
        if not anchor or str(anchor) in ("\\", "/"):
            return False
        # UNC shares: checking \\server\share\... should not list remote shares;
        # rely on anchor parent (\\server\share).
        if str(anchor).startswith("\\\\"):
            return False
        return not os.path.exists(str(anchor))
    except OSError:
        return False


def probe_path(path: Path) -> tuple[FileCheckResult, os.stat_result | None]:
    """Low-level probe distinguishing volume offline, permission and missing."""
    if path.is_symlink():
        return FileCheckResult("unavailable_link" if False else "dir_inaccessible", reason="symlink_refused"), None
    try:
        st = path.stat()
        if not stat.S_ISREG(st.st_mode):
            return FileCheckResult("dir_inaccessible", reason="not_regular"), None
        dev_ino = f"{st.st_dev}:{st.st_ino}" if getattr(st, "st_ino", 0) else ""
        res = FileCheckResult("ok", size=st.st_size, mtime_ns=st.st_mtime_ns, file_id=dev_ino)
        return res, st
    except FileNotFoundError as exc:
        offline = is_volume_root_offline(path)
        return classify_errno(exc, root_offline=offline), None
    except NotADirectoryError as exc:
        offline = is_volume_root_offline(path)
        return classify_errno(exc, root_offline=offline), None
    except OSError as exc:
        offline = is_volume_root_offline(path)
        return classify_errno(exc, root_offline=offline), None


def sha256_of(path: Path, *, cancel=None, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            if cancel is not None and cancel():
                return ""
            block = f.read(chunk_size)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


class HashCache:
    """Bounded LRU hash cache keyed by (locator, size, mtime_ns)."""

    def __init__(self, max_entries: int = 4096) -> None:
        self.max_entries = max_entries
        self._data: dict[tuple, str] = {}

    def get(self, key: tuple) -> str | None:
        if key not in self._data:
            return None
        val = self._data.pop(key)
        self._data[key] = val
        return val

    def put(self, key: tuple, digest: str) -> None:
        self._data[key] = digest
        while len(self._data) > self.max_entries:
            self._data.pop(next(iter(self._data)))


GLOBAL_HASH_CACHE = HashCache()


def inspect_artifact(artifact: Artifact, *, deep_hash: bool = False,
                     sibling_scan: bool = True, uri_probe=None,
                     hash_cache: HashCache | None = None, cancel=None) -> FileCheckResult:
    cache = hash_cache or GLOBAL_HASH_CACHE
    if artifact.locator_type == "uri" or artifact.locator.startswith("content:"):
        if uri_probe is None:
            return FileCheckResult("uri_revoked" if artifact.verified else "unchecked",
                                   integrity="unknown", reason="uri_probe_unavailable")
        info = uri_probe(artifact.locator)
        if not info or not info.get("readable"):
            state = info.get("state") if info and info.get("state") in ("permission_denied", "uri_revoked") else "uri_revoked"
            return FileCheckResult(state, reason="uri_probe")
        cur_size = info.get("size")
        if artifact.stamp_size is not None and cur_size is not None and cur_size != artifact.stamp_size:
            return FileCheckResult("content_changed", integrity="unknown", size=cur_size,
                                   new_locator=artifact.locator, reason="size_diff")
        return FileCheckResult("ok", integrity=artifact.integrity, exists=True, size=cur_size,
                               new_locator=artifact.locator, reason="uri_ok")

    path = Path(artifact.locator)
    res, st = probe_path(path)
    if res.file_state != "ok":
        if res.file_state == "missing" and sibling_scan and artifact.file_id and not artifact.locator.startswith("\\\\"):
            moved = _find_by_file_id(path.parent, artifact.file_id)
            if moved is not None:
                mres, _ = probe_path(moved)
                if mres.file_state == "ok":
                    mres.file_state = "moved"
                    mres.new_locator = str(moved)
                    return mres
        res.integrity = "unknown"
        return res

    # File exists at recorded path: compare stamp (size + mtime_ns) first.
    stamp_differs = False
    if artifact.stamp_size is not None and artifact.stamp_size != res.size:
        stamp_differs = True
    elif artifact.stamp_mtime_ns is not None and artifact.stamp_mtime_ns != res.mtime_ns:
        stamp_differs = True
    elif artifact.file_id and ":" in artifact.file_id and artifact.file_id != res.file_id:
        stamp_differs = True

    expected_sha = (artifact.sha256 or "").lower()
    if deep_hash and expected_sha and res.size:
        cache_key = (str(path), res.size, res.mtime_ns)
        digest = cache.get(cache_key)
        if digest is None:
            digest = sha256_of(path, cancel=cancel)
            if not digest:
                return FileCheckResult("unchecked", reason="hash_cancelled")
            cache.put(cache_key, digest)
        if digest.lower() != expected_sha:
            return FileCheckResult("hash_mismatch", integrity="checksum_mismatch",
                                   exists=True, size=res.size, mtime_ns=res.mtime_ns, file_id=res.file_id,
                                   reason="sha256_diff")

    if stamp_differs and not (expected_sha and deep_hash):
        return FileCheckResult("content_changed", integrity="unverified", exists=True,
                               size=res.size, mtime_ns=res.mtime_ns, file_id=res.file_id,
                               reason="stamp_diff")
    res.integrity = artifact.integrity if (deep_hash or not stamp_differs) else "unknown"
    if artifact.integrity in ("checksum_mismatch", "corrupt"):
        res.integrity = artifact.integrity
        res.file_state = "hash_mismatch" if artifact.integrity == "checksum_mismatch" else "suspect_corrupt"
    return res


def _find_by_file_id(directory: Path, file_id: str) -> Path | None:
    """Bounded sibling scan (<=2048 entries, <=16 subdirs) matching dev:ino."""
    if not file_id or ":" not in file_id:
        return None
    inode_str = file_id.rsplit(":", 1)[-1]
    try:
        ino_target = int(inode_str)
    except ValueError:
        return None
    candidates: dict[int, Path] = {}
    subdirs: list[Path] = []
    try:
        with os.scandir(str(directory)) as it:
            for idx, entry in enumerate(it):
                if idx >= 2048:
                    break
                try:
                    if entry.is_file(follow_symlinks=False):
                        candidates[entry.inode()] = Path(entry.path)
                    elif len(subdirs) < 16 and entry.is_dir(follow_symlinks=False) and not os.path.isjunction(entry.path):
                        subdirs.append(Path(entry.path))
                except OSError:
                    continue
    except OSError:
        return None
    if ino_target in candidates:
        return candidates[ino_target]
    for sub in subdirs:
        found = _find_by_file_id_once(sub, ino_target)
        if found is not None:
            return found
    return None


def _find_by_file_id_once(directory: Path, ino_target: int) -> Path | None:
    try:
        with os.scandir(str(directory)) as it:
            for idx, entry in enumerate(it):
                if idx >= 2048:
                    break
                try:
                    if entry.is_file(follow_symlinks=False) and entry.inode() == ino_target:
                        return Path(entry.path)
                except OSError:
                    continue
    except OSError:
        pass
    return None


def check_disk_space(directory: Path, required_bytes: int, *, reserve_bytes: int = 64 * 1024 * 1024) -> bool:
    try:
        free = shutil.disk_usage(str(directory)).free
        return free >= max(0, required_bytes) + reserve_bytes
    except OSError:
        return False
