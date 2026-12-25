"""Tests for E05 scheduling/limits and E07 browser extension file handoff + safety."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "download-engine-tests"
TMP.mkdir(parents=True, exist_ok=True)

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from link_downloader import extension_bridge as bridge
from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.presentation import TakeoverPolicy, SpeedSampler
from link_downloader.downloads.transport import loopback_test_resolver
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer

ID = "abcdefghijklmnop" * 2
ORIGIN = bridge.origin_for(ID)


class RateAndScheduleTests(unittest.TestCase):
    def test_global_speed_limit_caps_total_throughput(self):
        cfg = SyntheticConfig(size=8 * 1024 * 1024, filename="pace.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP) as td:
            td = Path(td)
            mgr = DownloadManager(td / "d", save_dir=str(td / "o"), resolver=loopback_test_resolver)
            # Global cap 2 MiB/s -> 8 MiB takes >= ~3s
            mgr.update_settings({"global_speed_bps": 2 * 1024 * 1024})
            ids = mgr.create_tasks([{"url": srv.url}])
            t0 = time.time()
            end = time.time() + 30
            while time.time() < end:
                t = mgr.get_task(ids[0])
                if t["status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)
            elapsed = time.time() - t0
            mgr.shutdown()
            self.assertEqual(t["status"], "completed")
            self.assertGreater(elapsed, 2.5, f"8 MiB under 2 MiB/s limit finished too fast: {elapsed}s")

    def test_priority_order_and_origin_connection_budget(self):
        cfg = SyntheticConfig(size=4 * 1024 * 1024, per_conn_rate_bps=4 * 1024 * 1024, filename="q.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP) as td:
            td = Path(td)
            mgr = DownloadManager(td / "d", save_dir=str(td / "o"), resolver=loopback_test_resolver)
            mgr.update_settings({"max_concurrent_tasks": 1, "origin_connection_budget": 4})
            a = mgr.create_tasks([{"url": srv.url + "?1", "priority": 0}], auto_start=False)
            b = mgr.create_tasks([{"url": srv.url + "?2", "priority": 2}], auto_start=False)
            with mgr._lock:
                mgr._tasks[a[0]]["status"] = "queued"
                mgr._tasks[b[0]]["status"] = "queued"
                mgr._persist_locked()
            mgr._wakeup()
            time.sleep(0.6)
            ta, tb = mgr.get_task(a[0]), mgr.get_task(b[0])
            # b has higher priority so it must start first
            self.assertIn(tb["status"], ("running", "completed"), f"b status={tb['status']}")
            mgr.cancel([a[0], b[0]])
            mgr.shutdown()


class TakeoverAndSamplerTests(unittest.TestCase):
    def test_takeover_policy_defaults_off_and_rules(self):
        tp = TakeoverPolicy()
        self.assertFalse(tp.enabled)
        self.assertEqual(tp.should_takeover("https://example.com/a.zip", 10 * 1024 * 1024)[0], False)
        tp2 = TakeoverPolicy({"enabled": True, "extensions": ["zip"], "min_bytes": 1024, "block_hosts": ["bad.example.com"]})
        self.assertTrue(tp2.should_takeover("https://files.example.org/a.zip", 5 * 1024 * 1024)[0])
        self.assertFalse(tp2.should_takeover("https://bad.example.com/a.zip", 5 * 1024 * 1024)[0])
        self.assertFalse(tp2.should_takeover("https://files.example.org/a.zip", 10)[0])
        self.assertFalse(tp2.should_takeover("https://files.example.org/a.exe", 5 * 1024 * 1024)[0])

    def test_sampler_bounded_and_pause_gap(self):
        s = SpeedSampler(20)
        for i in range(100):
            s.record(i * 100, paused=False)
        self.assertEqual(len(s.series()), 20)
        s.record(0, paused=True)
        series = s.series()
        self.assertTrue(series[-1]["paused"])


class ExtensionFileBridgeTests(unittest.TestCase):
    def test_files_kind_validation_and_dedup(self):
        m = {"deliveryId": "a" * 32, "kind": "files", "links": ["https://cdn.example.com/pkg.zip", "https://cdn.example.com/doc.pdf"]}
        key, payload = bridge.validate(m)
        self.assertEqual(key, "a" * 32)
        self.assertEqual(len(payload["__files__"]), 2)

        for bad in (
            "http://127.0.0.1/x.zip", "http://localhost/x.zip", "http://192.168.1.5/a.zip",
            "https://user:pass@example.com/a.zip", "file:///C:/a.zip",
            "https://example.com/a.zip?token=secret123", "https://example.com/a.zip?%74oken=secret",
            "https://example.com/a.zip\nhttps://example.com/b.zip",
        ):
            with self.subTest(bad=bad):
                bad_m = dict(m, links=[bad])
                with self.assertRaises(ValueError):
                    bridge.validate(bad_m)

    def test_inbox_handoff_to_files_bridge(self):
        from link_downloader.next_ui.controller import RealStageController
        with tempfile.TemporaryDirectory(dir=TMP) as td:
            root = Path(td)
            ctrl = RealStageController(data_dir=root, start_engine=False)
            try:
                ctrl._video_queue.schedule = lambda: None
                from link_downloader.downloads.bridge import DownloadBridge
                ctrl._files_bridge = DownloadBridge(data_dir=root / "gen", settings=ctrl._settings, parent=ctrl)
                ctrl.enable_extension(ID)
                self.assertIsNotNone(ctrl._extension)
                ctrl.filesBridge.attach_inbox(ctrl._extension)
                msg = {"deliveryId": "b" * 32, "kind": "files", "links": ["https://cdn.example.com/tool.msi"]}
                self.assertEqual(ctrl._extension.receive(ORIGIN, msg), "pending")
                self.assertEqual(ctrl._extension.receive(ORIGIN, msg), "pending")  # idempotent
                self.assertEqual(ctrl.extensionOffer["kind"], "files")
                ctrl.resolveExtensionOffer(msg["deliveryId"], True)
                self.assertEqual(ctrl.activeRoute, "files")
                self.assertEqual(ctrl.filesBridge.batchModel.rowCount(), 1)
                self.assertFalse(ctrl._video_queue.tasks)  # never touches video queue
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()


class DynamicRateTests(unittest.TestCase):
    def test_change_limit_while_running(self):
        cfg = SyntheticConfig(size=16 * 1024 * 1024, per_conn_rate_bps=0, filename="dyn.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP) as td:
            td = Path(td)
            mgr = DownloadManager(td / "d", save_dir=str(td / "o"), resolver=loopback_test_resolver)
            ids = mgr.create_tasks([{"url": srv.url, "speed_limit_bps": 8 * 1024 * 1024}])
            # Set single-task limit very low at start (1 MiB/s) then raise to unlimited after 2 MiB downloaded
            mgr.set_speed_limit(ids[0], 1 * 1024 * 1024)
            t0 = time.monotonic()
            end = time.time() + 15
            while time.time() < end:
                t = mgr.get_task(ids[0])
                if (t.get("downloadedBytes") or 0) >= 2 * 1024 * 1024:
                    break
                time.sleep(0.05)
            before = time.monotonic()
            mgr.set_speed_limit(ids[0], 0)  # unlimited immediately
            end = time.time() + 20
            while time.time() < end:
                t = mgr.get_task(ids[0])
                if t["status"] == "completed":
                    break
                time.sleep(0.05)
            total_elapsed = time.monotonic() - t0
            mgr.shutdown()
            self.assertEqual(t["status"], "completed")
            # If low speed had stayed for all 16 MiB, total would be >= 16s; raising limit brings it down well under 10s.
            self.assertLess(total_elapsed, 11.0, f"dynamic limit raise did not take effect (elapsed={total_elapsed:.2f}s)")
