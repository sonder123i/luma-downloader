"""Tests for v0.4 H01/H03/H04 source health tracker, shared contract, and multi-source search."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from link_downloader.comics.errors import ComicError
from link_downloader.comics.sources.base import ComicSource, SourceCapabilities, SourceRegistry
from link_downloader.source_health import (
    HEALTH_AUTH_REQUIRED,
    HEALTH_DEGRADED,
    HEALTH_DISABLED,
    HEALTH_HEALTHY,
    HEALTH_RATE_LIMITED,
    HEALTH_SCHEMA_CHANGED,
    HEALTH_UNKNOWN,
    HEALTH_UNREACHABLE,
    SourceHealthTracker,
    classify_site_error,
    recovery_for_error,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "contracts" / "source-health-v1.json"


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class _StubSource(ComicSource):
    def __init__(self, sid: str, name: str, *, items=None, fail: Exception | None = None) -> None:
        self.source_id = sid
        self.name = name
        self.version = "1.0.0"
        self.capabilities = SourceCapabilities()
        self._items = items if items is not None else []
        self._fail = fail
        self.calls = 0

    def can_handle(self, url_or_id: str) -> bool:
        return url_or_id.startswith(f"{self.source_id}://")

    def search(self, query: str, *, limit: int = 20, cancel=None) -> list[dict]:
        self.calls += 1
        if self._fail is not None:
            raise self._fail
        return list(self._items)[:limit]


class SourceHealthTests(unittest.TestCase):
    def test_shared_contract_fixture_parity(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data["cases"]), 20)
        for case in data["cases"]:
            rec = recovery_for_error(case["inputCode"])
            self.assertEqual(rec["code"], case["expectedNormalized"], case)
            self.assertEqual(rec["healthState"], case["expectedState"], case)
            self.assertEqual(rec["retryable"], case["expectedRetryable"], case)

    def test_cooldown_backoff_expiry_neutral_and_disabled(self):
        mono = _FakeClock(100.0)
        wall = _FakeClock(1_700_000_000.0)
        tr = SourceHealthTracker(clock=mono, wall_clock=wall)

        self.assertEqual(tr.snapshot("mangadex")["state"], HEALTH_UNKNOWN)
        s1 = tr.record_failure("mangadex", "http_429", http_status=429, retry_after=15.0, latency_ms=120.0)
        self.assertEqual(s1["state"], HEALTH_RATE_LIMITED)
        self.assertEqual(s1["cooldownRemainingSec"], 15.0)
        self.assertTrue(tr.is_cooling_down("mangadex")[0])

        # Neutral errors must not increase failure counters.
        s_cancel = tr.record_failure("mangadex", "cancelled")
        self.assertEqual(s_cancel["failCount"], 1)

        # After cooldown expires without new success -> degraded.
        mono.now = 116.0
        self.assertFalse(tr.is_cooling_down("mangadex")[0])
        self.assertEqual(tr.snapshot("mangadex")["state"], HEALTH_DEGRADED)

        # Disabled overrides state without wiping counters.
        tr.set_disabled("mangadex", True)
        snap_dis = tr.snapshot("mangadex")
        self.assertEqual(snap_dis["state"], HEALTH_DISABLED)
        self.assertEqual(snap_dis["failCount"], 1)
        tr.set_disabled("mangadex", False)

        # Success recovers and resets streak + cooldown.
        s_ok = tr.record_success("mangadex", latency_ms=80.0)
        self.assertEqual(s_ok["state"], HEALTH_HEALTHY)
        self.assertEqual(s_ok["consecutiveFailures"], 0)
        self.assertEqual(s_ok["cooldownRemainingSec"], 0.0)
        self.assertEqual(s_ok["avgLatencyMs"], 100.0)

        # Exponential backoff capped safely.
        for _ in range(10):
            tr.record_failure("s2", "http_429", http_status=429)
        self.assertLessEqual(tr.snapshot("s2")["cooldownRemainingSec"], 300.0)

    def test_redacted_summary_has_no_secret_fields(self):
        tr = SourceHealthTracker()
        tr.record_failure("bilibili", "login_required", http_status=401)
        summary = tr.export_summary()
        self.assertEqual(len(summary), 1)
        allowed = {
            "sourceId", "state", "stateLabel", "disabled", "okCount", "failCount",
            "consecutiveFailures", "avgLatencyMs", "lastErrorCode", "lastHttpStatus",
            "cooldownRemainingSec", "lastCheckedAt", "recoveryAction", "recoveryHint",
        }
        self.assertEqual(set(summary[0].keys()), allowed)

    def test_classify_site_error_covers_major_families(self):
        for sid, raw, exp in [
            ("bilibili", "rate_limit", HEALTH_RATE_LIMITED),
            ("douyin", "timeout", HEALTH_UNREACHABLE),
            ("kuaishou", "parse_error", HEALTH_SCHEMA_CHANGED),
            ("xiaohongshu", "session_expired", HEALTH_AUTH_REQUIRED),
            ("youtube", "403", HEALTH_AUTH_REQUIRED),
            ("pan123", "quota_exceeded", HEALTH_AUTH_REQUIRED),
            ("baidu", "network", HEALTH_UNREACHABLE),
            ("quark", "disabled", HEALTH_DISABLED),
            ("mega", "server_error", HEALTH_UNREACHABLE),
            ("generic_http", "connection_error", HEALTH_UNREACHABLE),
        ]:
            info = classify_site_error(sid, raw)
            self.assertEqual(info["sourceId"], sid)
            self.assertEqual(info["healthState"], exp)
            self.assertTrue(info["hint"])

    def test_search_all_isolates_failures_and_respects_cooldown_and_disabled(self):
        mono = _FakeClock(50.0)
        health = SourceHealthTracker(clock=mono)
        reg = SourceRegistry(health=health)
        s_ok = _StubSource("src_ok", "OK源", items=[{"workId": "w1", "title": "甲"}])
        s_403 = _StubSource("src_403", "禁访源", fail=ComicError("http_403", "禁止访问", http_status=403))
        s_to = _StubSource("src_to", "超时源", fail=ComicError("search_timeout", "超时", retryable=True))
        s_off = _StubSource("src_off", "停用源", items=[{"workId": "w9", "title": "不应出现"}])
        reg.register(s_ok, enabled=True)
        reg.register(s_403, enabled=True)
        reg.register(s_to, enabled=True)
        reg.register(s_off, enabled=False)

        res = reg.search_all("测试")
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["sourceId"], "src_ok")
        by_id = {r["sourceId"]: r for r in res["sources"]}
        self.assertTrue(by_id["src_ok"]["ok"])
        self.assertEqual(by_id["src_403"]["errorCode"], "http_403")
        self.assertEqual(by_id["src_to"]["errorCode"], "search_timeout")
        self.assertEqual(by_id["src_off"]["errorCode"], "source_disabled")
        self.assertEqual(s_off.calls, 0)

        # Second search while src_403 is cooling down must NOT invoke src_403 network again.
        res2 = reg.search_all("测试")
        self.assertEqual(s_403.calls, 1)
        by_id2 = {r["sourceId"]: r for r in res2["sources"]}
        self.assertEqual(by_id2["src_403"]["errorCode"], "http_403")
        self.assertEqual(by_id2["src_403"]["healthState"], HEALTH_AUTH_REQUIRED)
        self.assertGreater(by_id2["src_403"]["cooldownRemainingSec"], 0.0)

        # Negative / NaN retry_after must match Java exponential backoff (10s), and disable/re-enable preserves fault state.
        s_neg = health.record_failure("neg_src", "http_429", retry_after=-5.0)
        self.assertEqual(s_neg["cooldownRemainingSec"], 10.0)
        s_nan = health.record_failure("nan_src", "http_429", retry_after=float("nan"))
        self.assertEqual(s_nan["cooldownRemainingSec"], 10.0)
        health.set_disabled("nan_src", True)
        self.assertEqual(health.snapshot("nan_src")["state"], HEALTH_DISABLED)
        health.set_disabled("nan_src", False)
        self.assertEqual(health.snapshot("nan_src")["state"], HEALTH_RATE_LIMITED)
        # Unsafe source_id must be redacted to unknown.
        self.assertEqual(health.snapshot("https://example.com?token=abc")["sourceId"], "unknown")
        # source_disabled is neutral (must not bump failCount).
        prev_fails = health.snapshot("nan_src")["failCount"]
        self.assertEqual(health.record_failure("nan_src", "source_disabled")["failCount"], prev_fails)

        # list_status surfaces enriched health dict.
        statuses = {s.source_id: s for s in reg.list_status()}
        self.assertEqual(statuses["src_ok"].health["state"], HEALTH_HEALTHY)
        self.assertEqual(statuses["src_off"].health["state"], HEALTH_DISABLED)

    def test_validate_manual_source_switch_invalidates_confirmation(self):
        same = SourceRegistry.validate_manual_source_switch("mangadex", "w1", "mangadex", "w1")
        self.assertFalse(same["changed"])
        self.assertFalse(same["confirmInvalidated"])
        self.assertTrue(same["receiptsReusable"])

        diff_src = SourceRegistry.validate_manual_source_switch("mangadex", "w1", "other", "w1")
        self.assertTrue(diff_src["changed"])
        self.assertTrue(diff_src["confirmInvalidated"])
        self.assertFalse(diff_src["receiptsReusable"])
        self.assertTrue(diff_src["requireCatalogRecheck"])

    def test_comic_bridge_switch_source_safely_clears_state_without_crash(self):
        import os
        import tempfile
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from pathlib import Path as _P
        from link_downloader.comics.model import ComicBook, ComicChapter
        from link_downloader.next_ui.comic_bridge import ComicBridge

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            cb = ComicBridge(data_dir=_P(td), enable_offline_jobs=False)
            book = ComicBook(
                source_id="mangadex", work_id="w1", title="旧作", author="A",
                groups=[{"groupId": "zh", "label": "zh"}],
                chapters=[ComicChapter(group_id="zh", chapter_id="c1", title="第1话", order=1)],
            )
            cb._apply_book(book, is_local=False, notice="loaded")
            cb.setChapterChecked("zh", "c1", True)
            cb.setSearchFilter("1")
            cb.switchSourceSafely("mangadex", "w2")
            self.assertIsNone(cb._book)
            self.assertEqual(cb.workTitle, "")
            self.assertEqual(cb.chapterTotal, 0)
            self.assertEqual(cb.selectionSummary.get("selectedCount", 0), 0)
            self.assertEqual(cb._search_filter, "")
            self.assertIn("已切换", cb.noticeText)
            # Unknown source must be rejected cleanly.
            cb.switchSourceSafely("does_not_exist", "w3")
            self.assertTrue(cb.errorText)
            cb.deleteLater()


if __name__ == "__main__":
    unittest.main()
