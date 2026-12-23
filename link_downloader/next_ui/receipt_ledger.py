"""Persistent ledger for pan shares whose submission receipt is unknown.

The workbench keeps an in-memory ledger of submitted / unknown / pending
entries so a blind retry cannot duplicate a download. That memory ledger is
lost when the app exits, so an entry whose submission receipt was unknown
would look untouched (``none``) after a restart. This module persists the
unresolved receipts (``unknown`` and in-flight ``pending``) to a small JSON
file beside ``settings.json`` and restores them on the next run.

Design constraints:

* Pure standard library, no Qt import.
* The stored share identity is a SHA-256 digest of the normalized share
  address; the plain URL, passwords, extraction codes, cookies, tokens and
  MEGA decryption fragments never reach the disk. Only a redacted host label
  and opaque entry ids are kept.
* Writes are atomic: a temporary file in the same directory is flushed,
  fsynced and swapped in with ``os.replace`` (with short retries for the
  Windows sharing-violation window).
* A corrupt file is never silently overwritten: it is preserved as a
  ``.corrupt`` backup and a fresh ledger is started with a readable warning.
  An unsupported ``schemaVersion`` is left completely untouched and the ledger
  degrades to memory-only mode with a warning.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

RECEIPT_FILE_NAME = "pan-unknown-receipts.json"
SCHEMA_VERSION = 1
STATES = ("pending", "unknown")
_SHARE_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")

_PROVIDER_LABELS = {
    "baidu": "pan.baidu.com",
    "quark": "pan.quark.cn",
    "pan123": "123pan.com",
    "mega": "mega.nz",
}

_WARN_CORRUPT_BACKED_UP = (
    "未知回执记录文件损坏，已保留原文件为 {backup} 并重建空账本；"
    "上次未核对的条目需先核对下载队列。"
)
_WARN_CORRUPT_UNBACKED = (
    "未知回执记录文件损坏且无法备份，已保留原文件不改动；本次仅在内存中防护。"
)
_WARN_NEWER = (
    "未知回执记录来自不受支持的版本，已保留原文件不改动；本次仅在内存中防护，重启后可能无法恢复。"
)
_WARN_UNREADABLE = "无法读取未知回执记录文件，已保留原文件；本次仅在内存中防护。"
_WARN_WRITE = "未知回执记录写入失败（{detail}），本次仅在内存中保留，重启后可能无法恢复。"
_WARN_WRITE_PREFIX = "未知回执记录写入失败"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _split_share_key(share_key: str) -> tuple[str, str]:
    """Split the in-memory ``provider|url`` share key used by the model."""
    raw = str(share_key or "")
    if "|" not in raw:
        return "", raw.strip()
    provider, url = raw.split("|", 1)
    return provider.strip(), url.strip()


def _valid_share_key(share_key: str) -> bool:
    """A share key must carry both a provider and a non-empty address."""
    provider, url = _split_share_key(share_key)
    return bool(provider and url)


def _normalized_reference(provider: str, url: str) -> str:
    """Return a canonical share address with every secret-bearing part gone.

    MEGA fragments can carry the decryption key and pan query strings can
    carry access codes, so they are dropped. Known providers reuse the
    parser's own canonical forms when possible, which also folds
    interchangeable 123 hosts and ``mega.co.nz``/``mega.io`` into one share.
    """
    text = str(url or "").strip()
    try:
        from .. import link_input  # lazy: avoids import cycles at module load

        if provider == "mega":
            locator = link_input.mega_locator_from_url(text)
            if locator:
                return locator
        elif provider == "pan123":
            try:
                canonical = link_input.pan123_canonical(text)
            except Exception:
                canonical = None
            if canonical:
                return canonical
    except Exception:
        pass
    try:
        parts = urlsplit(text)
    except ValueError:
        return text.split("#", 1)[0].split("?", 1)[0]
    host = (parts.hostname or "").strip().lower()
    if not host:
        return text.split("#", 1)[0].split("?", 1)[0]
    if provider == "mega" and host in ("mega.nz", "mega.co.nz", "mega.io"):
        # All three public MEGA hosts name the same share.
        host = "mega.nz"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = host
    if port and port not in (80, 443):
        netloc = f"{host}:{port}"
    path = parts.path or ""
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]
    return f"https://{netloc}{path}"


def _share_label(provider: str, url: str) -> str:
    """Redacted display label: only a host name, never a path or query."""
    try:
        host = (urlsplit(str(url or "").strip()).hostname or "").strip().lower()
    except ValueError:
        host = ""
    if host and len(host) <= 64 and all(ch.isalnum() or ch in ".-" for ch in host):
        return host
    return _PROVIDER_LABELS.get(provider, provider or "share")


def share_identity(share_key: str) -> tuple[str, str, str]:
    """Return ``(digest, provider, host_label)`` for an in-memory share key."""
    provider, url = _split_share_key(share_key)
    normalized = _normalized_reference(provider, url)
    digest = hashlib.sha256(f"{provider}|{normalized}".encode("utf-8")).hexdigest()
    return digest, provider, _share_label(provider, url)


def _empty_document() -> dict[str, Any]:
    return {"schemaVersion": SCHEMA_VERSION, "updatedAt": "", "shares": {}}


def _sanitize_document(raw: Any) -> dict[str, Any] | None:
    """Validate and minimize a decoded document; ``None`` means corrupt."""
    if not isinstance(raw, dict):
        return None
    version = raw.get("schemaVersion")
    if type(version) is not int:
        return None
    shares_raw = raw.get("shares")
    if not isinstance(shares_raw, dict):
        return None
    shares: dict[str, Any] = {}
    for share_key, share in shares_raw.items():
        # share keys are always SHA-256 digests produced by share_identity().
        # A plaintext or otherwise malformed key cannot be a legitimate entry:
        # dropping it here keeps a tampered/legacy key from being written back
        # to disk unchanged on the next mutation.
        if not isinstance(share_key, str) or not _SHARE_DIGEST_RE.fullmatch(share_key):
            continue
        if not isinstance(share, dict):
            continue
        entries_raw = share.get("entries")
        if not isinstance(entries_raw, dict):
            continue
        provider = share.get("provider")
        provider = provider if isinstance(provider, str) else ""
        provider = "".join(ch for ch in provider if ch.isalnum() or ch in "_-")[:32]
        label = share.get("shareLabel")
        label = label if isinstance(label, str) else ""
        label = "".join(ch for ch in label if ch.isalnum() or ch in ".-")[:64]
        entries: dict[str, Any] = {}
        for entry_id, record in entries_raw.items():
            if not isinstance(entry_id, str) or not entry_id or len(entry_id) > 256:
                continue
            if not isinstance(record, dict):
                continue
            state = record.get("state")
            if state not in STATES:
                continue
            recorded_at = record.get("recordedAt")
            recorded_at = recorded_at if isinstance(recorded_at, str) else ""
            reason = record.get("reason")
            if not isinstance(reason, str) or not reason:
                reason = state
            entries[entry_id] = {
                "state": state,
                "recordedAt": recorded_at[:40],
                "reason": reason[:64],
            }
        if entries:
            shares[share_key] = {
                "provider": provider,
                "shareLabel": label,
                "entries": entries,
            }
    return {"schemaVersion": SCHEMA_VERSION, "updatedAt": str(raw.get("updatedAt") or "")[:40], "shares": shares}


class ReceiptLedger:
    """Small atomic JSON ledger of unresolved pan submission receipts.

    Degraded modes keep the safety guard working in memory:

    * a corrupt file is preserved as a ``.corrupt`` backup and a fresh ledger
      is started;
    * a file written by a newer schema version, an unreadable file or a file
      that cannot be replaced is left untouched and the ledger works
      memory-only for this run, with a readable warning.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.warning = ""
        self._lock = threading.Lock()
        # True while the ledger may write to disk. A degraded ledger still
        # accepts in-memory mutations, it just never touches the file.
        self._can_write = True
        # True only after an atomic replace failed (transient I/O condition);
        # a later explicit pending write may retry persistence.
        self._write_failed = False
        # True once a corrupt file was copied to its ``.corrupt`` backup: the
        # fresh in-memory ledger then wins until the next atomic write
        # replaces the main file (the backup keeps the original bytes).
        self._corrupt_settled = False
        self._data = _empty_document()
        self._load_initial()

    # ---- loading / degraded modes -------------------------------------
    def _set_warning(self, message: str) -> None:
        if message != self.warning:
            self.warning = message

    def _backup_corrupt(self) -> str | None:
        """Preserve a corrupt file under a ``.corrupt`` name; never delete it.

        The original file is copied, not moved, so it stays intact on disk at
        load time; the backup keeps its exact bytes when the next successful
        write replaces the main file with a fresh ledger. Restarting while the
        corrupt file was never rewritten reuses the identical backup instead
        of piling up copies.
        """
        if not self.path.exists():
            return None
        try:
            original = self.path.read_bytes()
        except OSError:
            return None
        candidate = self.path.with_name(self.path.name + ".corrupt")
        counter = 1
        while candidate.exists():
            try:
                if candidate.read_bytes() == original:
                    return candidate.name
            except OSError:
                pass
            counter += 1
            candidate = self.path.with_name(f"{self.path.name}.corrupt.{counter}")
        try:
            shutil.copyfile(self.path, candidate)
            return candidate.name
        except OSError:
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                pass
            return None

    def _read_document(self) -> tuple[dict[str, Any] | None, str]:
        """Return ``(document, status)`` where status is ok/missing/corrupt/newer/error."""
        try:
            raw_bytes = self.path.read_bytes()
        except FileNotFoundError:
            return _empty_document(), "missing"
        except OSError:
            return None, "error"
        try:
            decoded = json.loads(raw_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None, "corrupt"
        if not isinstance(decoded, dict):
            return None, "corrupt"
        version = decoded.get("schemaVersion")
        if type(version) is not int:
            return None, "corrupt"
        if version != SCHEMA_VERSION:
            return None, "newer"
        sanitized = _sanitize_document(decoded)
        if sanitized is None:
            return None, "corrupt"
        return sanitized, "ok"

    def _load_initial(self) -> None:
        document, status = self._read_document()
        if status in ("ok", "missing"):
            self._data = document if document is not None else _empty_document()
            return
        self._data = _empty_document()
        if status == "newer":
            # Keep the newer file byte-for-byte intact; memory-only this run.
            self._can_write = False
            self._set_warning(_WARN_NEWER)
            return
        if status == "corrupt":
            backup = self._backup_corrupt()
            if backup:
                self._corrupt_settled = True
                self._set_warning(_WARN_CORRUPT_BACKED_UP.format(backup=backup))
            else:
                self._can_write = False
                self._set_warning(_WARN_CORRUPT_UNBACKED)
            return
        # OSError while reading: do not risk overwriting the file.
        self._can_write = False
        self._set_warning(_WARN_UNREADABLE)

    def _refresh_from_disk(self) -> dict[str, Any] | None:
        """Reload the on-disk document so another writer is not clobbered.

        Returns ``None`` when the ledger is (or becomes) memory-only.
        """
        if not self._can_write:
            return self._data
        document, status = self._read_document()
        if status in ("ok", "missing"):
            return document if document is not None else _empty_document()
        if status == "newer":
            self._can_write = False
            self._set_warning(_WARN_NEWER)
            return self._data
        if status == "corrupt":
            if self._corrupt_settled:
                # Already backed up once this session; keep accumulating the
                # fresh in-memory ledger until the next atomic write.
                return self._data
            backup = self._backup_corrupt()
            if backup:
                self._corrupt_settled = True
                self._set_warning(_WARN_CORRUPT_BACKED_UP.format(backup=backup))
                return _empty_document()
            self._can_write = False
            self._set_warning(_WARN_CORRUPT_UNBACKED)
            return _empty_document()
        self._can_write = False
        self._set_warning(_WARN_UNREADABLE)
        return self._data

    # ---- lookups -------------------------------------------------------
    def unknown_records(self, share_key: str) -> dict[str, dict[str, str]]:
        """Persisted unresolved receipts for one share, keyed by entry id.

        Both ``unknown`` and pre-restart ``pending`` records are returned; a
        restored caller treats ``pending`` as unknown because its reply can no
        longer arrive in this process.
        """
        digest, _provider, _label = share_identity(share_key)
        with self._lock:
            if self._can_write:
                document, status = self._read_document()
                if status in ("ok", "missing") and document is not None:
                    self._data = document
                elif status == "newer":
                    self._can_write = False
                    self._set_warning(_WARN_NEWER)
                elif status == "corrupt" and not self._corrupt_settled:
                    backup = self._backup_corrupt()
                    if backup:
                        self._corrupt_settled = True
                        self._set_warning(_WARN_CORRUPT_BACKED_UP.format(backup=backup))
                        self._data = _empty_document()
                    else:
                        self._can_write = False
                        self._set_warning(_WARN_CORRUPT_UNBACKED)
                        self._data = _empty_document()
                elif status == "error":
                    self._can_write = False
                    self._set_warning(_WARN_UNREADABLE)
            share = self._data.get("shares", {}).get(digest)
            if not isinstance(share, dict):
                return {}
            return copy.deepcopy(share.get("entries", {}))

    def unknown_entry_ids(self, share_key: str) -> set[str]:
        return set(self.unknown_records(share_key))

    # ---- mutations -----------------------------------------------------
    def _mutate(self, mutation, *, retry_failed_write: bool = False,
                rollback_on_fail: bool = False) -> bool:
        with self._lock:
            if retry_failed_write and self._write_failed and not self._can_write:
                # A previous atomic replace failed; a new explicit write may
                # try again after the storage condition was cleared.
                self._can_write = True
            document = self._refresh_from_disk()
            previous = copy.deepcopy(document) if rollback_on_fail else None
            changed, updated = mutation(document)
            self._data = document if updated is None else updated
            if not changed:
                return True
            self._data["schemaVersion"] = SCHEMA_VERSION
            self._data["updatedAt"] = _utc_now()
            if not self._can_write:
                if rollback_on_fail:
                    self._data = previous
                return False
            ok = self._write_atomic(self._data)
            if not ok and rollback_on_fail:
                self._data = previous
            return ok

    def _share_entry(self, document: dict[str, Any], share_key: str) -> dict[str, Any]:
        digest, provider, label = share_identity(share_key)
        shares = document.setdefault("shares", {})
        share = shares.get(digest)
        if not isinstance(share, dict):
            share = {"provider": provider, "shareLabel": label, "entries": {}}
            shares[digest] = share
        share.setdefault("provider", provider)
        share.setdefault("shareLabel", label)
        if not isinstance(share.get("entries"), dict):
            share["entries"] = {}
        return share

    def mark_unknown(self, share_key: str, entry_ids, reason: str = "unknown_receipt") -> bool:
        ids = {str(e) for e in entry_ids if str(e)}
        if not ids or not _valid_share_key(share_key):
            return False

        def mutation(document: dict[str, Any]):
            share = self._share_entry(document, share_key)
            entries = share["entries"]
            now = _utc_now()
            changed = False
            for entry_id in ids:
                existing = entries.get(entry_id)
                if isinstance(existing, dict) and existing.get("state") == "unknown":
                    # Keep the first timestamp of an unresolved receipt.
                    continue
                entries[entry_id] = {
                    "state": "unknown",
                    "recordedAt": now,
                    "reason": (reason or "unknown_receipt")[:64],
                }
                changed = True
            return changed, document

        return self._mutate(mutation)

    def mark_pending(self, share_key: str, entry_ids, reason: str = "inflight_unconfirmed") -> bool:
        ids = {str(e) for e in entry_ids if str(e)}
        if not ids or not _valid_share_key(share_key):
            return False

        def mutation(document: dict[str, Any]):
            share = self._share_entry(document, share_key)
            entries = share["entries"]
            now = _utc_now()
            changed = False
            for entry_id in ids:
                existing = entries.get(entry_id)
                if isinstance(existing, dict) and existing.get("state") == "unknown":
                    # Never downgrade a confirmed unknown marker to pending.
                    continue
                entries[entry_id] = {
                    "state": "pending",
                    "recordedAt": now,
                    "reason": (reason or "inflight_unconfirmed")[:64],
                }
                changed = True
            return changed, document

        return self._mutate(mutation, retry_failed_write=True, rollback_on_fail=True)

    def clear_pending(self, share_key: str, entry_ids) -> bool:
        """Drop only still-``pending`` records (a request that was never sent)."""
        ids = {str(e) for e in entry_ids if str(e)}
        if not ids or not _valid_share_key(share_key):
            return False

        def mutation(document: dict[str, Any]):
            digest, _provider, _label = share_identity(share_key)
            shares = document.get("shares", {})
            share = shares.get(digest)
            if not isinstance(share, dict) or not isinstance(share.get("entries"), dict):
                return False, None
            entries = share["entries"]
            changed = False
            for entry_id in ids:
                rec = entries.get(entry_id)
                if isinstance(rec, dict) and rec.get("state") == "pending":
                    entries.pop(entry_id, None)
                    changed = True
            if not entries:
                shares.pop(digest, None)
            return changed, None

        return self._mutate(mutation)

    def clear_entries(self, share_key: str, entry_ids) -> bool:
        """Remove the given entries from a share (acknowledged or confirmed)."""
        ids = {str(e) for e in entry_ids if str(e)}
        if not ids or not _valid_share_key(share_key):
            return False

        def mutation(document: dict[str, Any]):
            digest, _provider, _label = share_identity(share_key)
            shares = document.get("shares", {})
            share = shares.get(digest)
            if not isinstance(share, dict) or not isinstance(share.get("entries"), dict):
                return False, None
            entries = share["entries"]
            removed = False
            for entry_id in ids:
                if entry_id in entries:
                    entries.pop(entry_id, None)
                    removed = True
            if not entries:
                shares.pop(digest, None)
            return removed, None

        return self._mutate(mutation)

    # ---- atomic write --------------------------------------------------
    def _write_atomic(self, document: dict[str, Any]) -> bool:
        payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        temp_name = ""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, temp_name = tempfile.mkstemp(
                prefix=".pan-unknown-receipts-", suffix=".tmp", dir=str(self.path.parent)
            )
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            last_error: OSError | None = None
            for attempt in range(4):
                try:
                    os.replace(temp_name, self.path)
                    temp_name = ""
                    self._write_failed = False
                    if self.warning.startswith(_WARN_WRITE_PREFIX):
                        self._set_warning("")
                    return True
                except PermissionError as error:
                    # Windows: the target can be briefly held by an indexer or
                    # another reader; retry the atomic swap a few times.
                    last_error = error
                    time.sleep(0.02 * (attempt + 1))
            raise last_error if last_error is not None else OSError("replace failed")
        except OSError as error:
            self._can_write = False
            self._write_failed = True
            self._set_warning(_WARN_WRITE.format(detail=error.strerror or error))
            return False
        finally:
            if temp_name:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
