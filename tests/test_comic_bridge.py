"""Offline tests for the Windows ComicBridge (M07) without starting network."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from link_downloader.next_ui.comic_bridge import ComicBridge
from tests.comic_helpers import write_fixture_comic


class _FakeSettings:
    def __init__(self) -> None:
        self._data = {}

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value):
        self._data[key] = value


class ComicBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(dir=ROOT / ".tmp", prefix="comic-bridge-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.settings = _FakeSettings()
        self.bridge = ComicBridge(self.tmp / "data", settings=self.settings)

    def pump(self, seconds: float = 0.05) -> None:
        end = time.time() + seconds
        while time.time() < end:
            _app.processEvents()
            time.sleep(0.02)

    def wait_not_busy(self, timeout: float = 10.0) -> None:
        end = time.time() + timeout
        while time.time() < end and self.bridge.busy:
            self.pump(0.05)
        self.pump(0.1)

    def test_local_import_preview_selection_and_export(self) -> None:
        src = write_fixture_comic(self.tmp / "本地书", layout="multi")
        self.bridge.importLocalPath(str(src))
        self.wait_not_busy()
        self.assertTrue(self.bridge.workTitle)
        self.assertEqual(self.bridge.chapterTotal, 4)

        # Preview click must not change selection
        self.bridge.clearSelection()
        self.assertEqual(self.bridge.selectionSummary["selectedCount"], 0)
        ch = self.bridge._book.chapters[0]
        self.bridge.previewChapter(ch.group_id, ch.chapter_id)
        self.assertEqual(self.bridge.selectionSummary["selectedCount"], 0)

        # Filter retains selection and reports hidden count
        self.bridge.selectAllVisible()
        total = self.bridge.selectionSummary["selectedCount"]
        self.bridge.setSearchFilter("第1话")
        self.assertEqual(self.bridge.selectionSummary["hiddenSelectedCount"], total - 1)
        self.bridge.setSearchFilter("")

        # Output plan preview matches actual products
        out = self.tmp / "out"
        self.bridge.setOutputDir(str(out))
        self.bridge.setFormat("epub")
        self.bridge.setUnitMode("selection")
        self.assertTrue(self.bridge.outputPreview["ready"])
        expected_count = self.bridge.outputPreview["productCount"]
        self.bridge.startSelected()
        for _ in range(200):
            self.pump(0.05)
            if self.bridge._tasks:
                row = next(iter(self.bridge._tasks.values()))["row"]
                if row["status"] in ("completed", "partial_failed", "failed", "cancelled"):
                    break
        self.assertEqual(row["status"], "completed")
        products = list(out.glob("*.epub"))
        self.assertEqual(len(products), expected_count)

        # Disable feature keeps history and products readable
        self.bridge.setComicEnabled(False)
        self.assertGreaterEqual(self.bridge.historyModel.rowCount(), 1)
        self.bridge.setComicEnabled(True)

    def test_online_switch_and_source_disable(self) -> None:
        self.bridge.setOnlineEnabled(False)
        self.bridge.searchOrOpen("测试")
        self.assertIn("停用", self.bridge.errorText)
        self.bridge.setOnlineEnabled(True)
        statuses = self.bridge.sourceStatuses
        self.assertTrue(any(s["id"] == "mangadex" and s["enabled"] for s in statuses))

    def test_refresh_catalog_records_health_and_respects_cooldown(self) -> None:
        from link_downloader.comics.errors import ComicError
        from link_downloader.comics.model import ComicBook, ComicChapter

        sample = ComicBook(
            work_id="w1",
            title="示例",
            source_id="mangadex",
            groups=[{"groupId": "g1", "title": "默认"}],
            chapters=[ComicChapter(chapter_id="c1", group_id="g1", title="第1话")],
        )
        self.bridge._book = sample
        self.bridge._is_local = False

        # 1. Cooldown blocks refresh without calling network
        calls = {"n": 0}
        def fake_ok(wid):
            calls["n"] += 1
            return sample
        self.bridge._mangadex.get_catalog = fake_ok
        self.bridge._registry.health.record_failure("mangadex", "http_429", retry_after=30.0)
        self.bridge.refreshCatalog()
        self.wait_not_busy()
        self.assertEqual(calls["n"], 0)
        self.assertIn("冷却", self.bridge.errorText)

        # 2. Reset cooldown + failure records fail_count
        self.bridge.resetSourceCooldown("mangadex")
        def fake_fail(wid):
            raise ComicError("network_failed", "网络失败")
        self.bridge._mangadex.get_catalog = fake_fail
        self.bridge.refreshCatalog()
        self.wait_not_busy()
        snap = self.bridge._registry.health.snapshot("mangadex")
        self.assertEqual(snap["failCount"], 2)
        self.assertEqual(snap["lastErrorCode"], "network_failed")

        # 3. Neutral source_disabled does not increment failCount
        self.bridge.setOnlineEnabled(False)
        self.bridge.refreshCatalog()
        self.wait_not_busy()
        snap = self.bridge._registry.health.snapshot("mangadex")
        self.assertEqual(snap["failCount"], 2)

        # 4. Re-enable + reset cooldown + success recovers health
        self.bridge.setOnlineEnabled(True)
        self.bridge.resetSourceCooldown("mangadex")
        self.bridge._mangadex.get_catalog = fake_ok
        self.bridge.refreshCatalog()
        self.wait_not_busy()
        self.assertEqual(calls["n"], 1)
        snap = self.bridge._registry.health.snapshot("mangadex")
        self.assertEqual(snap["state"], "healthy")
        self.assertGreaterEqual(snap["okCount"], 1)


if __name__ == "__main__":
    import tempfile
    unittest.main()
