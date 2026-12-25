"""Unified, strictly redacted source health tracking and recovery hints (v0.4 H01/H04).

Tracks per-source availability, sliding-window latency, consecutive failures,
and retry-after/exponential backoff cooldowns across comics, video, gallery,
and cloud-drive adapters.  Never accepts, stores, or emits URLs, cookies,
tokens, headers, or raw exception strings.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field

# Canonical health states shared with Android SourceHealth.java.
HEALTH_UNKNOWN = "unknown"
HEALTH_HEALTHY = "healthy"
HEALTH_DEGRADED = "degraded"
HEALTH_RATE_LIMITED = "rate_limited"
HEALTH_AUTH_REQUIRED = "auth_required"
HEALTH_UNREACHABLE = "unreachable"
HEALTH_SCHEMA_CHANGED = "schema_changed"
HEALTH_DISABLED = "disabled"

HEALTH_LABELS = {
    HEALTH_UNKNOWN: "未检测",
    HEALTH_HEALTHY: "正常",
    HEALTH_DEGRADED: "不稳定",
    HEALTH_RATE_LIMITED: "限流冷却",
    HEALTH_AUTH_REQUIRED: "需登录或授权",
    HEALTH_UNREACHABLE: "暂时不可达",
    HEALTH_SCHEMA_CHANGED: "解析待更新",
    HEALTH_DISABLED: "已停用",
}

# Known non-comic site error aliases mapped to canonical codes.
SITE_ERROR_ALIASES = {
    "rate_limit": "http_429",
    "rate_limited": "http_429",
    "too_many_requests": "http_429",
    "429": "http_429",
    "forbidden": "http_403",
    "403": "http_403",
    "login": "login_required",
    "auth": "login_required",
    "auth_expired": "login_required",
    "session_expired": "login_required",
    "401": "login_required",
    "timeout": "search_timeout",
    "timed_out": "search_timeout",
    "network": "network_failed",
    "connection_error": "network_failed",
    "dns_error": "network_failed",
    "unavailable": "source_unavailable",
    "server_error": "source_unavailable",
    "parse_error": "schema_changed",
    "layout_changed": "schema_changed",
    "empty_catalog": "schema_changed",
    "disabled": "source_disabled",
    "quota_exceeded": "download_forbidden",
    "vip_required": "download_forbidden",
}

# Canonical recovery guidance table (static text only, zero dynamic secrets).
_RECOVERY_TABLE: dict[str, tuple[str, str, str, bool]] = {
    # code -> (health_state, action_id, hint_text, retryable)
    "http_429": (HEALTH_RATE_LIMITED, "wait_cooldown", "来源触发限流，已进入冷却期，请等待倒计时结束后再重试。", True),
    "http_403": (HEALTH_AUTH_REQUIRED, "check_access", "来源拒绝访问（HTTP 403），请确认网络与访问权限，或稍后手动重试。", False),
    "login_required": (HEALTH_AUTH_REQUIRED, "relogin", "登录状态已失效或需要登录，请重新登录后再试。", False),
    "download_forbidden": (HEALTH_AUTH_REQUIRED, "check_permission", "当前账号无权下载或配额不足，请确认权限后手动处理。", False),
    "search_timeout": (HEALTH_UNREACHABLE, "retry_later", "请求超时，请检查网络连接或稍后重试。", True),
    "network_failed": (HEALTH_UNREACHABLE, "check_network", "网络连接失败，请检查网络、代理设置后重试。", True),
    "source_unavailable": (HEALTH_UNREACHABLE, "retry_later", "来源服务暂时不可用，已保留当前任务，可稍后重试。", True),
    "schema_changed": (HEALTH_SCHEMA_CHANGED, "refresh_or_report", "来源返回结构可能已变更，请刷新目录或反馈排查。", False),
    "catalog_incomplete": (HEALTH_DEGRADED, "recheck_catalog", "目录不完整，禁止全选全书；请仅选择已核实的单话或稍后刷新。", True),
    "catalog_unavailable": (HEALTH_UNREACHABLE, "retry_later", "暂时无法获取目录，请稍后重新刷新。", True),
    "missing_pages": (HEALTH_DEGRADED, "retry_chapter", "页面清单不完整，已拒绝成书以防缺页；请重试该章节。", True),
    "chapter_identity_mismatch": (HEALTH_SCHEMA_CHANGED, "reselect_chapter", "章节身份与目录不一致，已停止下载；请刷新目录后重新选择。", False),
    "chapter_missing": (HEALTH_DEGRADED, "reselect_chapter", "未找到指定章节，可能已被移除或移动；请刷新目录。", False),
    "page_invalid": (HEALTH_DEGRADED, "retry_chapter", "返回内容不是有效图片，已拒绝保存；请重试或检查来源。", True),
    "page_stale": (HEALTH_DEGRADED, "refresh_catalog", "图片地址已过期，请刷新目录后重试。", True),
    "no_results": (HEALTH_HEALTHY, "adjust_query", "未找到匹配结果，请尝试更换关键词。", False),
    "source_disabled": (HEALTH_DISABLED, "enable_source", "该来源已停用，可在来源设置中重新开启。", False),
    "unsupported_source": (HEALTH_UNKNOWN, "check_url", "暂不支持该来源或链接格式。", False),
    "cancelled": (HEALTH_UNKNOWN, "none", "操作已取消。", False),
    "paused": (HEALTH_UNKNOWN, "resume", "已暂停，可随时恢复。", True),
}

_KNOWN_SITE_FAMILIES = frozenset({
    "mangadex", "synthetic", "bilibili", "douyin", "kuaishou",
    "xiaohongshu", "youtube", "pan123", "baidu", "quark", "mega", "generic_http",
})

# Errors that represent user cancellation, disabled state, or empty valid search rather than source fault.
_NEUTRAL_CODES = frozenset({"cancelled", "paused", "no_results", "empty_selection", "source_disabled"})


def _sanitize_source_id(source_id: str) -> str:
    sid = str(source_id or "").strip().lower()
    if not sid:
        return "unknown"
    if sid in _KNOWN_SITE_FAMILIES:
        return sid
    if len(sid) <= 40 and all(ch.isalnum() or ch in ("_", "-") for ch in sid):
        return sid
    return "unknown"


def normalize_error_code(code: str) -> str:
    raw = str(code or "").strip().lower()
    if raw in _RECOVERY_TABLE:
        return raw
    return SITE_ERROR_ALIASES.get(raw, "source_unavailable" if raw else "unknown")


def recovery_for_error(code: str) -> dict:
    """Return strictly static, redacted health classification and recovery hint."""
    norm = normalize_error_code(code)
    entry = _RECOVERY_TABLE.get(norm)
    if entry is None:
        return {
            "code": norm,
            "healthState": HEALTH_DEGRADED,
            "action": "retry_later",
            "hint": "来源出现异常，请稍后重试。",
            "retryable": True,
        }
    state, action, hint, retryable = entry
    return {
        "code": norm,
        "healthState": state,
        "action": action,
        "hint": hint,
        "retryable": retryable,
    }


def classify_site_error(source_id: str, code: str) -> dict:
    """Classify an error from any known video, gallery, pan, or comic source."""
    sid = str(source_id or "").strip().lower()
    rec = recovery_for_error(code)
    rec["sourceId"] = sid if sid in _KNOWN_SITE_FAMILIES or (sid and sid.replace("_", "").replace("-", "").isalnum() and len(sid) <= 40) else "unknown"
    rec["stateLabel"] = HEALTH_LABELS.get(rec["healthState"], "未知")
    return rec


def _compute_cooldown(code: str, consecutive_failures: int, retry_after: float | None) -> float:
    """Compute bounded cooldown duration in seconds."""
    if code in _NEUTRAL_CODES or code in ("source_disabled", "unsupported_source", "login_required", "download_forbidden"):
        return 0.0
    if code == "http_429":
        if retry_after is not None:
            try:
                val = float(retry_after)
                if math.isfinite(val) and val > 0.0:
                    return max(1.0, min(300.0, val))
            except (TypeError, ValueError):
                pass
        return min(300.0, float(10.0 * (2 ** max(0, consecutive_failures - 1))))
    if code == "http_403":
        return min(300.0, float(30.0 * (2 ** max(0, consecutive_failures - 1))))
    if code == "schema_changed" or code == "chapter_identity_mismatch":
        return 0.0
    if consecutive_failures >= 2:
        return min(180.0, float(2.0 * (2 ** min(consecutive_failures - 2, 6))))
    return 0.0


@dataclass
class _SourceRecord:
    source_id: str
    disabled: bool = False
    state: str = HEALTH_UNKNOWN
    ok_count: int = 0
    fail_count: int = 0
    consecutive_failures: int = 0
    last_error_code: str = ""
    last_http_status: int | None = None
    last_checked_at: float = 0.0
    cooldown_until_mono: float = 0.0
    latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=20))


class SourceHealthTracker:
    """Thread-safe, in-memory health state machine with strictly redacted export."""

    def __init__(self, *, clock=time.monotonic, wall_clock=time.time, window_size: int = 20) -> None:
        self._clock = clock
        self._wall_clock = wall_clock
        self._window_size = max(1, int(window_size))
        self._lock = threading.Lock()
        self._records: dict[str, _SourceRecord] = {}

    def _ensure(self, source_id: str) -> _SourceRecord:
        sid = _sanitize_source_id(source_id)
        rec = self._records.get(sid)
        if rec is None:
            rec = _SourceRecord(source_id=sid, latencies_ms=deque(maxlen=self._window_size))
            self._records[sid] = rec
        return rec

    def set_disabled(self, source_id: str, disabled: bool) -> None:
        with self._lock:
            rec = self._ensure(source_id)
            rec.disabled = bool(disabled)
            # Keep underlying rec.state intact so re-enabling preserves prior fault/cooldown.

    def record_success(self, source_id: str, *, latency_ms: float | None = None) -> dict:
        with self._lock:
            rec = self._ensure(source_id)
            rec.ok_count += 1
            rec.consecutive_failures = 0
            rec.last_error_code = ""
            rec.last_http_status = None
            rec.cooldown_until_mono = 0.0
            rec.last_checked_at = float(self._wall_clock())
            if latency_ms is not None and latency_ms >= 0:
                rec.latencies_ms.append(min(600_000.0, float(latency_ms)))
            rec.state = HEALTH_HEALTHY
            return self._snapshot_locked(rec)

    def record_failure(self, source_id: str, code: str, *, http_status: int | None = None,
                       retry_after: float | None = None, latency_ms: float | None = None) -> dict:
        norm = normalize_error_code(code)
        info = recovery_for_error(norm)
        with self._lock:
            rec = self._ensure(source_id)
            rec.last_checked_at = float(self._wall_clock())
            if latency_ms is not None and latency_ms >= 0:
                rec.latencies_ms.append(min(600_000.0, float(latency_ms)))
            if norm in _NEUTRAL_CODES:
                return self._snapshot_locked(rec)
            rec.fail_count += 1
            rec.consecutive_failures += 1
            rec.last_error_code = norm
            rec.last_http_status = http_status if (isinstance(http_status, int) and 100 <= http_status <= 599) else None
            cd = _compute_cooldown(norm, rec.consecutive_failures, retry_after)
            if cd > 0:
                rec.cooldown_until_mono = max(rec.cooldown_until_mono, float(self._clock()) + cd)
            rec.state = info["healthState"]
            return self._snapshot_locked(rec)

    def is_cooling_down(self, source_id: str) -> tuple[bool, float]:
        with self._lock:
            rec = self._records.get(_sanitize_source_id(source_id))
            if rec is None:
                return False, 0.0
            rem = max(0.0, rec.cooldown_until_mono - float(self._clock()))
            return (rem > 0.0), round(rem, 2)

    def reset_cooldown(self, source_id: str) -> None:
        with self._lock:
            rec = self._records.get(_sanitize_source_id(source_id))
            if rec is not None:
                rec.cooldown_until_mono = 0.0

    def _snapshot_locked(self, rec: _SourceRecord) -> dict:
        rem = max(0.0, rec.cooldown_until_mono - float(self._clock()))
        avg_lat = round(sum(rec.latencies_ms) / len(rec.latencies_ms), 1) if rec.latencies_ms else None
        # Display disabled when switched off without erasing underlying health state.
        if rec.disabled:
            state = HEALTH_DISABLED
        else:
            state = rec.state
            if state == HEALTH_RATE_LIMITED and rem <= 0.0:
                state = HEALTH_DEGRADED
        rec_info = recovery_for_error(rec.last_error_code) if rec.last_error_code else None
        return {
            "sourceId": rec.source_id,
            "state": state,
            "stateLabel": HEALTH_LABELS.get(state, "未知"),
            "disabled": rec.disabled,
            "okCount": rec.ok_count,
            "failCount": rec.fail_count,
            "consecutiveFailures": rec.consecutive_failures,
            "avgLatencyMs": avg_lat,
            "lastErrorCode": rec.last_error_code,
            "lastHttpStatus": rec.last_http_status,
            "cooldownRemainingSec": round(rem, 2),
            "lastCheckedAt": rec.last_checked_at,
            "recoveryAction": rec_info["action"] if rec_info else "none",
            "recoveryHint": rec_info["hint"] if rec_info else ("运行正常" if state == HEALTH_HEALTHY else ""),
        }

    def snapshot(self, source_id: str) -> dict:
        sid = _sanitize_source_id(source_id)
        with self._lock:
            rec = self._records.get(sid)
            if rec is None:
                return {
                    "sourceId": sid,
                    "state": HEALTH_UNKNOWN,
                    "stateLabel": HEALTH_LABELS[HEALTH_UNKNOWN],
                    "disabled": False,
                    "okCount": 0,
                    "failCount": 0,
                    "consecutiveFailures": 0,
                    "avgLatencyMs": None,
                    "lastErrorCode": "",
                    "lastHttpStatus": None,
                    "cooldownRemainingSec": 0.0,
                    "lastCheckedAt": 0.0,
                    "recoveryAction": "none",
                    "recoveryHint": "",
                }
            return self._snapshot_locked(rec)

    def export_summary(self) -> list[dict]:
        with self._lock:
            return [self._snapshot_locked(self._records[k]) for k in sorted(self._records)]
