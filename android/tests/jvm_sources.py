"""Shared Android production Java source sets for standalone pure-JVM checks.

Centralizes layered javac dependency lists so adding a new helper class to
RangeFile / GeneralFileTransfer / GeneralDownloadManager updates all standalone
check_*.py scripts in one place instead of drifting across individual scripts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[2]
MOBILE_SRC = ROOT / "android" / "src" / "app" / "link" / "mobile"

RANGE_CORE: tuple[str, ...] = (
    "RetryBudget",
    "RangeFile",
    "SegmentedRangeDownloader",
)

GENERAL_TRANSFER_CORE: tuple[str, ...] = RANGE_CORE + (
    "DiskSpace",
    "GeneralFilePlan",
    "GeneralFileTransfer",
)

GENERAL_MANAGER_CORE: tuple[str, ...] = GENERAL_TRANSFER_CORE + (
    "GeneralDownloadManager",
    "TransferWakeLock",
    "NetPolicy",
    "NetHold",
    "Publication",
    "PublicationStoreSupport",
    "ComicResourceBudget",
    "TaskSnapshot",
    "TransferQueue",
    "TaskIndex",
)

GENERAL_TRANSFER_SERVICE_CORE: tuple[str, ...] = GENERAL_MANAGER_CORE + (
    "GeneralTransferService",
    "GeneralStore",
    "NetGuard",
    "ResumeLink",
)

GROUPS: dict[str, tuple[str, ...]] = {
    "range_core": RANGE_CORE,
    "general_transfer_core": GENERAL_TRANSFER_CORE,
    "general_manager_core": GENERAL_MANAGER_CORE,
    "general_transfer_service_core": GENERAL_TRANSFER_SERVICE_CORE,
}


def java_paths(*items: str | Iterable[str], src_dir: Path = MOBILE_SRC) -> list[Path]:
    """Resolve class names or iterables of names to deduplicated ``.java`` paths."""
    seen: set[str] = set()
    resolved: list[Path] = []
    for item in items:
        names = (item,) if isinstance(item, str) else item
        for raw in names:
            stem = raw[:-5] if raw.endswith(".java") else raw
            if stem in seen:
                continue
            seen.add(stem)
            path = src_dir / f"{stem}.java"
            if not path.is_file():
                raise FileNotFoundError(f"Missing Android source: {path}")
            resolved.append(path)
    return resolved
