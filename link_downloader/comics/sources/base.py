"""Unified comic source interface, capability model and registry (M05 9.1).

Sources describe work identity, catalog, page manifests and image bytes.
They never touch arbitrary local paths, never pick another source on failure,
and never store credentials or temporary image URLs into durable records.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

from ..errors import ComicError, HTTP_RATE_LIMITED, SOURCE_UNAVAILABLE
from ...source_health import HEALTH_RATE_LIMITED, SourceHealthTracker, recovery_for_error


@dataclass(frozen=True)
class SourceCapabilities:
    search: bool = True
    detail: bool = True
    catalog: bool = True
    page_list: bool = True
    page_fetch: bool = True
    max_in_flight: int = 1
    requires_login: bool = False
    download_allowed: bool = True


@dataclass
class SourceStatus:
    source_id: str
    name: str
    version: str
    enabled: bool
    online_enabled: bool
    capabilities: SourceCapabilities
    note: str = ""
    health: dict | None = None


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise ComicError("cancelled", "操作已取消。")


class SourceHttp(Protocol):
    """Controlled HTTP transport injected by the host."""

    def get(self, url: str, *, timeout: float = 20.0, binary: bool = False,
            headers: dict[str, str] | None = None, allowed_hosts: tuple[str, ...] = ()) -> object: ...


class RateLimiter:
    """Per-source serialized request pacing with 429 backoff."""

    def __init__(self, min_interval: float = 0.25, max_in_flight: int = 1) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self.max_in_flight = max(1, int(max_in_flight))
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def acquire(self, cancel: CancelToken | None = None) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                if now >= self._next_allowed:
                    self._next_allowed = now + self.min_interval
                    return
                wait = self._next_allowed - now
            if wait > 0:
                if cancel is not None and cancel.cancelled:
                    raise ComicError("cancelled", "操作已取消。")
                time.sleep(min(wait, 0.2))

    def penalize(self, retry_after: float = 5.0) -> None:
        with self._lock:
            self._next_allowed = max(self._next_allowed, time.monotonic() + max(0.5, min(retry_after, 120.0)))


class ComicSource:
    """Base class for native comic sources."""

    source_id = ""
    name = ""
    version = "1.0.0"
    contract = 1
    capabilities = SourceCapabilities()

    def can_handle(self, url_or_id: str) -> bool:
        raise NotImplementedError

    def search(self, query: str, *, limit: int = 20, cancel: CancelToken | None = None) -> list[dict]:
        raise NotImplementedError

    def get_info(self, work_id: str, *, cancel: CancelToken | None = None) -> object:
        raise NotImplementedError

    def get_catalog(self, work_id: str, *, cancel: CancelToken | None = None) -> object:
        raise NotImplementedError

    def get_pages(self, work_id: str, group_id: str, chapter_id: str, *,
                  cancel: CancelToken | None = None) -> list[dict]:
        """Return page descriptors: [{ordinal, pageId, url, referer?}]. URL lives in memory only."""
        raise NotImplementedError

    def fetch_page(self, descriptor: dict, *, cancel: CancelToken | None = None) -> tuple[bytes, str]:
        """Return (image_bytes, ext) validated by host image_check."""
        raise NotImplementedError


class SourceRegistry:
    """Tracks built-in sources and independent per-source enable/disable switches.

    Disabling a source stops new catalog/page work for that source only;
    existing tasks, history and already-produced books remain readable.
    """

    def __init__(self, *, health: SourceHealthTracker | None = None) -> None:
        self._sources: dict[str, ComicSource] = {}
        self._enabled: dict[str, bool] = {}
        self._lock = threading.Lock()
        self.health = health if health is not None else SourceHealthTracker()

    def register(self, source: ComicSource, *, enabled: bool = True) -> None:
        with self._lock:
            self._sources[source.source_id] = source
            self._enabled[source.source_id] = bool(enabled)
        self.health.set_disabled(source.source_id, not bool(enabled))

    def set_enabled(self, source_id: str, enabled: bool) -> None:
        with self._lock:
            if source_id not in self._sources:
                raise KeyError(source_id)
            self._enabled[source_id] = bool(enabled)
        self.health.set_disabled(source_id, not bool(enabled))

    def is_enabled(self, source_id: str) -> bool:
        with self._lock:
            return bool(self._enabled.get(source_id, False))

    def get(self, source_id: str, *, require_enabled: bool = True) -> ComicSource:
        with self._lock:
            source = self._sources.get(source_id)
            enabled = self._enabled.get(source_id, False)
        if source is None:
            raise ComicError("unsupported_source", "未知的漫画来源。")
        if require_enabled and not enabled:
            raise ComicError("source_disabled", f"来源「{source.name}」已停用，可在漫画设置中重新开启。")
        return source

    def detect(self, url_or_id: str) -> ComicSource | None:
        with self._lock:
            items = list(self._sources.items())
        for sid, source in items:
            if self.is_enabled(sid) and source.can_handle(url_or_id):
                return source
        return None

    def list_status(self) -> list[SourceStatus]:
        with self._lock:
            items = [(sid, s, self._enabled.get(sid, False)) for sid, s in sorted(self._sources.items())]
        return [
            SourceStatus(
                source_id=s.source_id, name=s.name, version=s.version,
                enabled=enabled, online_enabled=s.capabilities.page_fetch and s.source_id != "synthetic",
                capabilities=s.capabilities,
                health=self.health.snapshot(sid),
            )
            for sid, s, enabled in items
        ]

    def search_all(self, query: str, *, source_ids: list[str] | None = None,
                   limit_per_source: int = 10, cancel: CancelToken | None = None) -> dict:
        """Search enabled sources independently without auto-switching on failure (H03 / M05-X)."""
        with self._lock:
            candidates = list(source_ids) if source_ids is not None else sorted(self._sources.keys())
        items: list[dict] = []
        source_reports: list[dict] = []
        was_cancelled = False
        for sid in candidates:
            if cancel is not None and cancel.cancelled:
                was_cancelled = True
                break
            with self._lock:
                source = self._sources.get(sid)
                enabled = self._enabled.get(sid, False)
            if source is None:
                source_reports.append({
                    "sourceId": sid, "name": sid, "ok": False, "count": 0,
                    "errorCode": "unsupported_source", "errorMessage": "未知来源",
                    "healthState": "unknown", "cooldownRemainingSec": 0.0,
                })
                continue
            if not enabled:
                snap = self.health.snapshot(sid)
                source_reports.append({
                    "sourceId": sid, "name": source.name, "ok": False, "count": 0,
                    "errorCode": "source_disabled", "errorMessage": f"来源「{source.name}」已停用",
                    "healthState": snap["state"], "cooldownRemainingSec": 0.0,
                })
                continue
            cooling, rem = self.health.is_cooling_down(sid)
            if cooling:
                snap = self.health.snapshot(sid)
                cool_code = snap["lastErrorCode"] or HTTP_RATE_LIMITED
                source_reports.append({
                    "sourceId": sid, "name": source.name, "ok": False, "count": 0,
                    "errorCode": cool_code,
                    "errorMessage": f"来源「{source.name}」冷却中，剩余 {rem:.0f} 秒",
                    "healthState": snap["state"], "cooldownRemainingSec": rem,
                })
                continue
            t0 = time.monotonic()
            try:
                found = source.search(query, limit=limit_per_source, cancel=cancel)
                lat_ms = (time.monotonic() - t0) * 1000.0
                snap = self.health.record_success(sid, latency_ms=lat_ms)
                tagged = []
                for row in (found or []):
                    entry = dict(row)
                    entry["sourceId"] = sid
                    entry.setdefault("sourceName", source.name)
                    tagged.append(entry)
                items.extend(tagged)
                source_reports.append({
                    "sourceId": sid, "name": source.name, "ok": True, "count": len(tagged),
                    "errorCode": "", "errorMessage": "",
                    "healthState": snap["state"], "cooldownRemainingSec": 0.0,
                })
            except ComicError as exc:
                lat_ms = (time.monotonic() - t0) * 1000.0
                snap = self.health.record_failure(sid, exc.code, http_status=exc.http_status, latency_ms=lat_ms)
                hint = recovery_for_error(exc.code)["hint"]
                source_reports.append({
                    "sourceId": sid, "name": source.name, "ok": False, "count": 0,
                    "errorCode": exc.code, "errorMessage": exc.message or hint,
                    "healthState": snap["state"], "cooldownRemainingSec": snap["cooldownRemainingSec"],
                })
            except Exception as exc:
                lat_ms = (time.monotonic() - t0) * 1000.0
                snap = self.health.record_failure(sid, "source_unavailable", latency_ms=lat_ms)
                source_reports.append({
                    "sourceId": sid, "name": source.name, "ok": False, "count": 0,
                    "errorCode": "source_unavailable",
                    "errorMessage": f"来源异常：{type(exc).__name__}",
                    "healthState": snap["state"], "cooldownRemainingSec": snap["cooldownRemainingSec"],
                })
        return {"items": items, "sources": source_reports, "cancelled": was_cancelled}

    @staticmethod
    def validate_manual_source_switch(old_source_id: str, old_work_id: str,
                                      new_source_id: str, new_work_id: str) -> dict:
        """Enforce explicit re-verification whenever the user manually switches source (H03).

        Never carries over old confirmation plans or cross-source download receipts.
        """
        same_source = str(old_source_id) == str(new_source_id)
        same_work = same_source and str(old_work_id) == str(new_work_id)
        return {
            "changed": not same_work,
            "sameSource": same_source,
            "confirmInvalidated": not same_work,
            "receiptsReusable": same_work,
            "requireCatalogRecheck": not same_work,
            "notice": "" if same_work else "已切换来源或作品，原确认与已选章节已清空，请重新核对目录与分组。",
        }
