"""Unified engine protocol data model and persistence whitelist (E02)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from typing import Protocol

SCHEMA_VERSION = 1

# Task states shared with Android GeneralDownloadState (keep names aligned).
STATUSES = (
    "queued", "probing", "running", "paused", "completed", "failed", "cancelled", "scheduled",
)
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})

# Persisted per-task fields. Never persisted: headers (may carry Authorization),
# cookies, full signed URL secrets are only redacted in UI, raw URL is needed to
# resume and is stored in app-private task store just like existing video tasks.
PERSISTENT_TASK_FIELDS = frozenset({
    "taskId", "schema", "url", "displayUrl", "filename", "saveDir", "category",
    "size", "downloadedBytes", "transferredBytes", "status", "priority",
    "engineRequested", "engineUsed", "engineExternalId", "connections",
    "etag", "lastModified", "mimeType", "rangeSupported", "resumeSupported",
    "sha256", "expectedSha256", "checksumVerified", "errorCode", "errorMessage", "errorAction",
    "retryCount", "autoRetries", "speedLimitBps", "globalEnabled",
    "scheduleStart", "scheduleEnd", "scheduleMissedPolicy", "createdAt", "updatedAt",
    "completedAt", "elapsedSec", "avgSpeedBps", "peakSpeedBps", "partName", "segments",
    "conflictPolicy", "schedulePolicyEnabled", "authRequired", "sourceId", "publishedIdentity",
    "filenameSource",
})

# Only session-memory fields on a live request.
SESSION_ONLY_FIELDS = ("headers", "cookies", "auth_token")


@dataclass(frozen=True)
class EngineCapabilities:
    engine_id: str
    protocols: tuple[str, ...] = ("http", "https")
    supports_resume: bool = True
    supports_segments: bool = True
    supports_multi_connection: bool = True
    supports_rate_limit: bool = True
    supports_proxy: bool = False
    supports_custom_headers: bool = True
    supports_temp_auth_context: bool = True  # headers kept in memory only
    supports_persistent_resume: bool = True
    supports_integrity_check: bool = True
    platforms: tuple[str, ...] = ("win32",)
    trusted_with_credentials: bool = True
    available: bool = True
    reason: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["protocols"] = list(self.protocols)
        d["platforms"] = list(self.platforms)
        return d


@dataclass
class DownloadRequest:
    task_id: str
    url: str
    save_dir: str
    filename: str
    headers: dict[str, str] = field(default_factory=dict)
    size: int | None = None
    etag: str = ""
    last_modified: str = ""
    mime_type: str = ""
    range_supported: bool = False
    resume_supported: bool = False
    expected_sha256: str = ""
    connections: int = 1
    speed_limit_bps: int = 0
    engine_preference: str = "auto"  # auto | native | aria2
    conflict_policy: str = "rename"  # rename | skip
    category: str = "other"
    part_name: str = ""
    resume_from: dict | None = None
    force_fresh: bool = False

    def redacted_summary(self) -> dict:
        from .transport import redact_url
        return {
            "taskId": self.task_id,
            "url": redact_url(self.url),
            "filename": self.filename,
            "size": self.size,
            "connections": self.connections,
            "engine": self.engine_preference,
            "category": self.category,
            "hasAuthContext": bool(self.headers.get("Authorization")),
        }


@dataclass
class DownloadPlan:
    task_id: str
    engine_id: str
    strategy: str  # single | segmented | sequential_untrusted
    connections: int
    reason: str
    segments: list[tuple[int, int]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DownloadProgress:
    task_id: str
    attempt: int
    status: str
    downloaded_bytes: int
    total_bytes: int | None
    speed_bps: float = 0.0
    connections: int = 1
    eta_seconds: float | None = None
    stage: str = ""  # download | verify | publish


@dataclass
class DownloadResult:
    task_id: str
    status: str
    path: str = ""
    size: int = 0
    transferred_bytes: int = 0
    sha256: str = ""
    checksum_verified: bool | None = None
    engine_used: str = "native"
    error_code: str = ""
    error_message: str = ""
    error_action: str = ""
    skipped: bool = False
    published_identity: str = ""


@dataclass
class ResumeDescriptor:
    """Resumable state: validated prefix bytes and optional segment map."""
    part_path: str
    part_size: int
    total_size: int | None
    etag: str
    last_modified: str
    url: str
    segment_completed: dict[str, int] = field(default_factory=dict)
    segment_expected: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class DownloadEngine(Protocol):
    engine_id: str

    def capabilities(self) -> EngineCapabilities: ...
    def probe(self, url: str, headers: dict | None = None, timeout: float = 12.0) -> object: ...
    def run(self, request: DownloadRequest, plan: DownloadPlan, ctx) -> DownloadResult: ...
    def cancel(self, task_id: str, attempt: int) -> None: ...
    def pause(self, task_id: str, attempt: int) -> None: ...
    def shutdown(self) -> None: ...


def make_plan(request: DownloadRequest, size: int | None, range_supported: bool,
              etag: str, engine_id: str = "native", max_connections: int = 4) -> DownloadPlan:
    """Choose single/segmented strategy under global and per-task budgets."""
    conns = max(1, min(int(request.connections or 1), int(max_connections or 1), 8))
    size_known = size is not None and size >= 0
    if size_known and size < 4 * 1024 * 1024:
        conns = 1
    elif size_known and size < 8 * 1024 * 1024:
        conns = min(conns, 2)
    if not range_supported or not size_known or (conns <= 1 and size is not None):
        return DownloadPlan(request.task_id, engine_id, "single", 1,
                            "小文件单连接" if size_known and size < 4 * 1024 * 1024
                            else ("服务器不支持 Range，顺序下载" if not range_supported else "单连接下载"))
    # Resumed prefix starts at part_size; remaining length drives connection count.
    existing = 0
    try:
        from pathlib import Path
        part = Path(request.part_name) if request.part_name else None
        if part and part.is_file() and not request.force_fresh:
            existing = part.stat().st_size
    except OSError:
        existing = 0
    remaining = size - min(existing, size)
    if remaining < 4 * 1024 * 1024 or (range_supported and not etag):
        # Without a strong ETag, parallel ranges cannot prove same-version identity.
        return DownloadPlan(request.task_id, engine_id, "single", 1,
                            "缺少强 ETag 身份，单连接校验下载" if range_supported and not etag
                            else "剩余数据较小，单连接下载")
    block = 4 * 1024 * 1024
    count = max(1, min(conns, int(remaining // (block * 2)) or 1))
    if count <= 1:
        return DownloadPlan(request.task_id, engine_id, "single", 1, "分段收益不足，单连接下载")
    seg_size = (size + count - 1) // count
    # Align boundaries to 1 MiB multiples (except final segment end).
    step = (seg_size // (1024 * 1024)) * (1024 * 1024) or (1024 * 1024)
    segments = []
    cursor = 0
    for _ in range(count - 1):
        end = min(size - 1, cursor + step - 1)
        if end >= size - 1:
            break
        segments.append((cursor, end))
        cursor = end + 1
    segments.append((cursor, size - 1))
    if len(segments) <= 1:
        return DownloadPlan(request.task_id, engine_id, "single", 1, "分段收益不足，单连接下载")
    return DownloadPlan(request.task_id, engine_id, "segmented", len(segments),
                        f"多连接分段下载（{len(segments)} 段）", segments)
