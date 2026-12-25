"""Resumable chunked LAN file reception with SHA-256 check and non-overwriting publish (v0.5 L03)."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .protocol import sanitize_filename

_TRANSFER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
DEFAULT_MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB safety cap
DEFAULT_MAX_CHUNK_BYTES = 4 * 1024 * 1024  # 4 MiB per request


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(65536)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _publish_no_overwrite(part_path: Path, base_dir: Path, safe_name: str) -> Path:
    """Atomically publish part_path into base_dir without ever overwriting an existing file."""
    base_resolved = base_dir.resolve()
    dot = safe_name.rfind(".")
    stem, ext = (safe_name[:dot], safe_name[dot:]) if 0 < dot else (safe_name, "")
    for n in range(0, 10000):
        name = safe_name if n == 0 else f"{stem} ({n}){ext}"
        cand = base_resolved / name
        if os.path.lexists(str(cand)):
            continue
        try:
            if os.name == "nt":
                # On Windows, os.rename raises FileExistsError when destination exists.
                os.rename(str(part_path), str(cand))
            else:
                # On POSIX, hard-link atomically fails with FileExistsError if cand exists.
                os.link(str(part_path), str(cand))
                part_path.unlink()
            return cand
        except FileExistsError:
            continue
    raise FileExistsError("目录中同名文件过多，无法安全分配文件名。")


@dataclass
class TransferState:
    transfer_id: str
    peer_id: str
    safe_name: str
    total_size: int
    expected_sha256: str
    part_path: Path
    received_bytes: int = 0
    status: str = "receiving"  # receiving | completed | failed | cancelled
    final_path: str = ""
    error: str = ""
    updated_at: float = 0.0

    def public_dict(self) -> dict:
        return {
            "transferId": self.transfer_id,
            "peerId": self.peer_id,
            "filename": self.safe_name,
            "totalSize": self.total_size,
            "receivedBytes": self.received_bytes,
            "status": self.status,
            "finalPath": self.final_path,
            "error": self.error,
            "updatedAt": self.updated_at,
        }


class TransferManager:
    """Manages bounded, resumable, non-overwriting incoming LAN file transfers."""

    def __init__(self, receive_dir: str | Path, *,
                 max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
                 clock=time.time) -> None:
        self.receive_dir = Path(receive_dir).resolve()
        self.receive_dir.mkdir(parents=True, exist_ok=True)
        self.max_file_bytes = max(1, int(max_file_bytes))
        self._clock = clock
        self._lock = threading.Lock()
        self._items: dict[str, TransferState] = {}
        self._item_locks: dict[str, threading.Lock] = {}

    def _lock_for(self, transfer_id: str) -> threading.Lock:
        with self._lock:
            lk = self._item_locks.get(transfer_id)
            if lk is None:
                lk = threading.Lock()
                self._item_locks[transfer_id] = lk
            return lk

    def prune_stale(self, *, max_age_sec: float = 86400.0, max_items: int = 200) -> int:
        """Drop old completed/failed/cancelled records, unused locks, and orphan temp .part files."""
        now = float(self._clock())
        removed = 0
        with self._lock:
            candidates = [
                tid for tid, st in self._items.items()
                if st.status != "receiving" and (now - st.updated_at) > max_age_sec
            ]
            if len(self._items) - len(candidates) > max_items:
                cand_set = set(candidates)
                inactive = sorted(
                    ((st.updated_at, tid) for tid, st in self._items.items()
                     if st.status != "receiving" and tid not in cand_set),
                )
                extra_needed = (len(self._items) - len(candidates)) - max_items
                candidates.extend(tid for _ts, tid in inactive[:extra_needed])
            for tid in candidates:
                lk = self._item_locks.get(tid)
                # Never evict a lock while another thread holds it (prevents double-lock race).
                if lk is not None and not lk.acquire(blocking=False):
                    continue
                try:
                    self._items.pop(tid, None)
                    self._item_locks.pop(tid, None)
                    removed += 1
                finally:
                    if lk is not None:
                        lk.release()
            # Also clean orphaned locks created for unknown transfer IDs.
            orphan_locks = [tid for tid in list(self._item_locks.keys()) if tid not in self._items]
            for tid in orphan_locks:
                lk = self._item_locks.get(tid)
                if lk is not None and lk.acquire(blocking=False):
                    try:
                        if tid not in self._items:
                            self._item_locks.pop(tid, None)
                    finally:
                        lk.release()
            active_parts = {st.part_path.name for st in self._items.values() if st.status == "receiving"}
        # Clean orphaned .luma-lan-*.part files older than max_age_sec (never touches user files).
        try:
            for p in self.receive_dir.glob(".luma-lan-*.part"):
                if p.name in active_parts or p.is_symlink():
                    continue
                try:
                    if (now - p.stat().st_mtime) > max_age_sec:
                        p.unlink()
                        removed += 1
                except OSError:
                    pass
        except OSError:
            pass
        return removed

    def _safe_part_path(self, transfer_id: str) -> Path:
        part = (self.receive_dir / f".luma-lan-{transfer_id}.part").resolve()
        if not part.is_relative_to(self.receive_dir):
            raise PermissionError("临时文件路径越界。")
        return part

    def status(self, transfer_id: str, *, peer_id: str) -> dict | None:
        if not _TRANSFER_ID_RE.fullmatch(transfer_id or ""):
            return None
        with self._lock:
            st = self._items.get(transfer_id)
            if st is None or st.peer_id != peer_id:
                return None
            return st.public_dict()

    def list_transfers(self) -> list[dict]:
        with self._lock:
            return [s.public_dict() for s in sorted(self._items.values(), key=lambda x: x.updated_at, reverse=True)]

    def put_chunk(self, *, transfer_id: str, peer_id: str, filename: str,
                  offset: int, total_size: int, expected_sha256: str,
                  data: bytes) -> tuple[bool, dict | str]:
        if not _TRANSFER_ID_RE.fullmatch(transfer_id or ""):
            return False, "invalid_transfer_id"
        if not _SHA256_RE.fullmatch(expected_sha256 or ""):
            return False, "invalid_sha256"
        if not isinstance(total_size, int) or total_size < 0 or total_size > self.max_file_bytes:
            return False, "invalid_total_size"
        if not isinstance(offset, int) or offset < 0:
            return False, "invalid_offset"
        if len(data) > DEFAULT_MAX_CHUNK_BYTES:
            return False, "chunk_too_large"
        safe_name = sanitize_filename(filename)
        exp_sha = expected_sha256.lower()

        # Per-transfer lock keeps slow disk I/O & SHA-256 hashing OFF the global lock
        # so UI reads and other transfers never stall.
        item_lock = self._lock_for(transfer_id)
        with item_lock:
            with self._lock:
                st = self._items.get(transfer_id)
                if st is None:
                    if offset != 0:
                        return False, "offset_mismatch"
                    part_path = self._safe_part_path(transfer_id)
                    if part_path.is_symlink():
                        return False, "symlink_refused"
                    st = TransferState(
                        transfer_id=transfer_id,
                        peer_id=peer_id,
                        safe_name=safe_name,
                        total_size=total_size,
                        expected_sha256=exp_sha,
                        part_path=part_path,
                        received_bytes=0,
                        status="receiving",
                        updated_at=float(self._clock()),
                    )
                    self._items[transfer_id] = st
                else:
                    if st.peer_id != peer_id:
                        return False, "owner_mismatch"
                    if st.status == "completed":
                        return True, st.public_dict()
                    if st.status != "receiving":
                        return False, f"transfer_{st.status}"
                    if st.total_size != total_size or st.expected_sha256 != exp_sha or st.safe_name != safe_name:
                        return False, "metadata_changed"
                    if offset != st.received_bytes:
                        return False, "offset_mismatch"

                if offset + len(data) > st.total_size:
                    return False, "size_overflow"
                part_path = st.part_path
                total_sz = st.total_size
                exp_hash = st.expected_sha256
                fname = st.safe_name

            if part_path.is_symlink():
                return False, "symlink_refused"

            mode = "r+b" if part_path.exists() else "wb"
            try:
                with part_path.open(mode) as f:
                    f.seek(offset)
                    f.write(data)
                    f.flush()
            except OSError:
                self._unlink_part(part_path)
                with self._lock:
                    st.status = "failed"
                    st.error = "写入临时文件失败（磁盘空间不足或权限受限），已清理暂存。"
                    st.updated_at = float(self._clock())
                return False, "write_failed"

            new_received = offset + len(data)
            with self._lock:
                st.received_bytes = new_received
                st.updated_at = float(self._clock())

            if new_received == total_sz:
                try:
                    actual_size = part_path.stat().st_size
                    actual_sha = _sha256_file(part_path)
                    if actual_size != total_sz or actual_sha != exp_hash:
                        self._unlink_part(part_path)
                        with self._lock:
                            st.status = "failed"
                            st.error = "完整性校验失败（大小或 SHA-256 不一致），已清理临时文件。"
                            st.updated_at = float(self._clock())
                        return False, "checksum_mismatch"
                    final_dst = _publish_no_overwrite(part_path, self.receive_dir, fname)
                    with self._lock:
                        st.status = "completed"
                        st.final_path = str(final_dst)
                        st.error = ""
                        st.updated_at = float(self._clock())
                        return True, st.public_dict()
                except Exception:
                    self._unlink_part(part_path)
                    with self._lock:
                        st.status = "failed"
                        st.error = "发布失败，未覆盖任何已有文件。"
                        st.updated_at = float(self._clock())
                    return False, "publish_failed"
            with self._lock:
                return True, st.public_dict()

    def cancel(self, transfer_id: str, *, peer_id: str) -> tuple[bool, str]:
        if not _TRANSFER_ID_RE.fullmatch(transfer_id or ""):
            return False, "invalid_transfer_id"
        # Same lock order as put_chunk (item_lock -> _lock) prevents races with disk I/O.
        with self._lock_for(transfer_id):
            with self._lock:
                st = self._items.get(transfer_id)
                if st is None:
                    return False, "not_found"
                if st.peer_id != peer_id:
                    return False, "owner_mismatch"
                if st.status == "completed":
                    return False, "already_completed"
                part_path = st.part_path
                # Remove temp .part while still holding item_lock AND before releasing final state.
                self._unlink_part(part_path)
                st.status = "cancelled"
                st.updated_at = float(self._clock())
            return True, "cancelled"

    @staticmethod
    def _unlink_part(part_path: Path) -> None:
        try:
            if part_path.exists() or os.path.lexists(str(part_path)):
                part_path.unlink()
        except OSError:
            pass
