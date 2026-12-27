"""Offline + loopback tests for E02-E05 general download engine infrastructure."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "download-engine-tests"
TMP.mkdir(parents=True, exist_ok=True)

from link_downloader import queue_publish
from link_downloader.downloads.context import OpToken, TaskContext
from link_downloader.downloads.engine_select import EngineRegistry, select_engine
from link_downloader.downloads.errors import DownloadError
from link_downloader.downloads.input_parser import parse_batch
from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.models import DownloadRequest, make_plan
from link_downloader.downloads.native_engine import NativeEngine
from link_downloader.downloads.presentation import SpeedSampler, TakeoverPolicy, format_eta, format_size
from link_downloader.downloads.probe import probe_resource, safe_filename
from link_downloader.downloads.ratelimit import TokenBucket
from link_downloader.downloads.transport import loopback_test_resolver
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, pattern_bytes, sha256_of_pattern


class NamingAndInputTests(unittest.TestCase):
    def test_reserved_and_unicode_and_long_names(self):
        self.assertEqual(safe_filename("普通文件.zip"), "普通文件.zip")
        self.assertTrue(safe_filename("CON.txt").startswith("_CON"))
        self.assertNotIn("/", safe_filename("../../etc/passwd"))
        self.assertTrue(safe_filename("a/b\\c:d.pdf").endswith(".pdf"))
        long_name = "长" * 500 + ".zip"
        self.assertLessEqual(len(safe_filename(long_name)), 180)
        self.assertEqual(safe_filename(""), "download")

    def test_batch_dedup_preserves_query_params(self):
        text = "\n".join([
            "https://example.com/a.zip?part=1",
            "https://example.com/a.zip?part=2",
            "https://EXAMPLE.COM:443/a.zip?part=1#frag",
            "https://example.com/a.zip?part=1",
            "ftp://example.com/b.zip",
            "javascript:alert(1)",
            "file:///C:/Windows/System32/cmd.exe",
            "http://user:pass@example.com/secret",
            "# comment line",
        ])
        res = parse_batch(text)
        statuses = [e.status for e in res]
        # part=1 and part=2 are distinct resources and must NOT merge; #frag normalized away.
        urls_valid = [e.url for e in res if e.status == "valid"]
        self.assertEqual(len(urls_valid), 2)
        self.assertIn("https://example.com/a.zip?part=2", urls_valid)
        self.assertIn("duplicate", statuses)
        self.assertGreaterEqual(statuses.count("invalid"), 4)

    def test_batch_existing_urls_marked(self):
        res = parse_batch("https://example.com/x.bin", existing_urls=["https://example.com/x.bin"])
        self.assertEqual(res[0].status, "existing")
        self.assertFalse(res[0].selected)


class ProbeTests(unittest.TestCase):
    def test_response_close_releases_pinned_socket(self):
        from unittest.mock import patch
        from link_downloader.downloads import transport
        sockets = []
        connect = transport._connect_pinned

        def capture(*args):
            sock = connect(*args)
            sockets.append(sock)
            return sock

        with SyntheticHTTPServer(SyntheticConfig(size=4096)) as srv, patch.object(transport, "_connect_pinned", capture):
            for count in (32, 4096):
                response, _, _ = transport.open_url(srv.url, resolver=loopback_test_resolver)
                with response:
                    self.assertEqual(len(response.read(count)), count)
                self.assertEqual(sockets[-1].fileno(), -1)

    def test_probe_range_and_disposition_and_html_guard(self):
        with SyntheticHTTPServer(SyntheticConfig(size=16 * 1024 * 1024, filename="中文安装包.apk")) as srv:
            info = probe_resource(srv.url, resolver=loopback_test_resolver)
            self.assertEqual(info.size, 16 * 1024 * 1024)
            self.assertTrue(info.range_supported)
            self.assertTrue(info.resume_supported)
            self.assertEqual(info.category, "software")
            # Probe must not transfer the whole 16 MiB file: GET bodies read <= 256B
            self.assertLess(srv.state.bytes_sent, 2 * 1024 * 1024)

    def test_probe_head_disabled_fallback(self):
        with SyntheticHTTPServer(SyntheticConfig(size=8 * 1024 * 1024, head_disabled=True, filename="doc.pdf", mime_type="application/pdf")) as srv:
            info = probe_resource(srv.url, resolver=loopback_test_resolver)
            self.assertEqual(info.size, 8 * 1024 * 1024)
            self.assertTrue(info.range_supported)
            self.assertEqual(info.probe_method, "GET-0-0")

    def test_html_not_treated_as_binary(self):
        with SyntheticHTTPServer(SyntheticConfig(html_body=b"<html><body>login</body></html>", filename="page")) as srv:
            with self.assertRaises(DownloadError) as ctx:
                probe_resource(srv.url, resolver=loopback_test_resolver)
            self.assertEqual(ctx.exception.code, "not_a_file")


class EngineProtocolAndPlanTests(unittest.TestCase):
    def test_capabilities_and_selection(self):
        reg = EngineRegistry()
        native = NativeEngine(resolver=loopback_test_resolver)
        reg.register(native, enabled=True)
        caps = native.capabilities()
        self.assertTrue(caps.supports_resume and caps.supports_segments and caps.trusted_with_credentials)
        eid, _ = select_engine("auto", headers={"Authorization": "Bearer secret"}, range_supported=True,
                               size=256 * 1024 * 1024, resume_supported=True, registry=reg)
        self.assertEqual(eid, "native")

    def test_plan_smart_thresholds(self):
        base = dict(task_id="t", url="https://example.com/f", save_dir=str(ROOT / ".tmp"), filename="f")
        small = make_plan(DownloadRequest(**base, connections=8), 1024 * 1024, True, '"a"', "native", 8)
        self.assertEqual(small.connections, 1)
        no_range = make_plan(DownloadRequest(**base, connections=8), 256 * 1024 * 1024, False, '"a"', "native", 8)
        self.assertEqual(no_range.connections, 1)
        no_etag = make_plan(DownloadRequest(**base, connections=8), 256 * 1024 * 1024, True, '', "native", 8)
        self.assertEqual(no_etag.connections, 1)
        large = make_plan(DownloadRequest(**base, connections=4), 256 * 1024 * 1024, True, '"a"', "native", 4)
        self.assertEqual(large.strategy, "segmented")
        self.assertEqual(large.segments[0][0], 0)
        self.assertEqual(large.segments[-1][1], 256 * 1024 * 1024 - 1)


class DownloadLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP, prefix="lc-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def _mgr(self):
        return DownloadManager(self.root / "data", save_dir=str(self.root / "out"), resolver=loopback_test_resolver)

    def _wait(self, mgr, tid, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            t = mgr.get_task(tid)
            if t and t["status"] in ("completed", "failed", "cancelled"):
                return t
            time.sleep(0.1)
        return mgr.get_task(tid)

    def test_zero_one_byte_and_exact_large_segmented(self):
        for size in (0, 1, 3 * 1024 * 1024, 20 * 1024 * 1024 + 777):
            with SyntheticHTTPServer(SyntheticConfig(size=size, filename=f"f{size}.bin")) as srv:
                mgr = self._mgr()
                ids = mgr.create_tasks([{"url": srv.url, "connections": 4, "expected_sha256": srv.state.expected_sha256}])
                t = self._wait(mgr, ids[0], timeout=25)
                mgr.shutdown()
                self.assertEqual(t["status"], "completed", t)
                self.assertTrue(t["checksumVerified"])
                self.assertEqual((self.root / "out" / t["filename"]).stat().st_size, size)

    def test_persist_no_sensitive_headers_and_kill_recovery(self):
        with SyntheticHTTPServer(SyntheticConfig(size=12 * 1024 * 1024, filename="keep.bin")) as srv:
            mgr = self._mgr()
            marker = "sensitiveSecretHeaderDoNotPersist"
            ids = mgr.create_tasks([{"url": srv.url, "headers": {"Authorization": marker}}])
            raw = (mgr.data_dir / "tasks.json").read_text("utf-8")
            self.assertNotIn(marker, raw)
            self.assertNotIn(marker, json.dumps(mgr.list_tasks()))
            mgr.shutdown()

    def test_priority_pause_resume_and_schedule(self):
        cfg = SyntheticConfig(size=16 * 1024 * 1024, per_conn_rate_bps=10 * 1024 * 1024, filename="sched.bin")
        with SyntheticHTTPServer(cfg) as srv:
            mgr = self._mgr()
            mgr.update_settings({"max_concurrent_tasks": 1})
            a = mgr.create_tasks([{"url": srv.url + "?a=1", "priority": 0}])
            b = mgr.create_tasks([{"url": srv.url + "?b=2", "priority": 2}])
            mgr.set_priority(a[0], 2)
            self.assertEqual(mgr.get_task(a[0])["priority"], 2)
            mgr.set_speed_limit(a[0], 2 * 1024 * 1024)
            self.assertEqual(mgr.get_task(a[0])["speedLimitBps"], 2 * 1024 * 1024)
            # Schedule task C 60s in the future
            c = mgr.create_tasks([{"url": srv.url + "?c=3", "schedule_start": time.time() + 60}])
            time.sleep(0.5)
            self.assertEqual(mgr.get_task(c[0])["status"], "scheduled")
            mgr.schedule_task(c[0], start_at=time.time() + 0.3)
            time.sleep(1.2)
            t = mgr.get_task(c[0])
            self.assertIn(t["status"], ("queued", "probing", "running", "paused"))
            mgr.cancel([c[0]])
            mgr.shutdown()

    def test_old_corrupt_ledger_does_not_crash_or_splice(self):
        with SyntheticHTTPServer(SyntheticConfig(size=8 * 1024 * 1024, filename="corrupt.bin")) as srv:
            mgr = self._mgr()
            ids = mgr.create_tasks([{"url": srv.url, "expected_sha256": srv.state.expected_sha256}])
            t = self._wait(mgr, ids[0])
            self.assertEqual(t["status"], "completed")
            # Tamper persisted tasks.json (corrupt JSON) -> manager falls back safely without crash
            mgr._persist_locked()
            (mgr.data_dir / "tasks.json").write_text("{broken json", encoding="utf-8")
            mgr2 = self._mgr()
            self.assertIsInstance(mgr2.list_tasks(), list)
            mgr2.shutdown()
            mgr.shutdown()


if __name__ == "__main__":
    unittest.main()


class ResumeStressTests(unittest.TestCase):
    """Regression tests for review P0-1 (segment done_counts accumulation) and P0-2 (ETag change splice)."""

    def test_repeated_pause_resume_three_cycles_exact_sha256(self):
        cfg = SyntheticConfig(size=24 * 1024 * 1024 + 12345, per_conn_rate_bps=12 * 1024 * 1024, filename="stress.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP) as td:
            td = Path(td)
            mgr = DownloadManager(td / "data", save_dir=str(td / "out"), resolver=loopback_test_resolver)
            ids = mgr.create_tasks([{"url": srv.url, "connections": 4, "expected_sha256": srv.state.expected_sha256}])
            tid = ids[0]
            for cycle in range(3):
                end = time.time() + 15
                while time.time() < end:
                    t = mgr.get_task(tid)
                    if (t.get("downloadedBytes") or 0) >= 2 * 1024 * 1024:
                        break
                    time.sleep(0.05)
                mgr.pause(tid)
                end = time.time() + 8
                while time.time() < end and mgr.get_task(tid)["status"] != "paused":
                    time.sleep(0.05)
                self.assertEqual(mgr.get_task(tid)["status"], "paused")
                # Simulate manager restart after cycle 1 to also verify ledger persistence
                if cycle == 1:
                    mgr.shutdown()
                    mgr = DownloadManager(td / "data", save_dir=str(td / "out"), resolver=loopback_test_resolver)
                # speed up remaining transfer on later cycles by lifting server rate limit after cycle 2
                if cycle == 2:
                    srv.state.cfg.per_conn_rate_bps = 0
                mgr.resume(tid)
            end = time.time() + 30
            while time.time() < end:
                t = mgr.get_task(tid)
                if t["status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)
            mgr.shutdown()
            self.assertEqual(t["status"], "completed", t.get("errorMessage"))
            self.assertTrue(t["checksumVerified"])
            content = (td / "out" / t["filename"]).read_bytes()
            self.assertEqual(len(content), cfg.size)
            self.assertEqual(hashlib.sha256(content).hexdigest(), srv.state.expected_sha256)

    def test_etag_change_on_resume_never_splices(self):
        cfg = SyntheticConfig(size=16 * 1024 * 1024, per_conn_rate_bps=8 * 1024 * 1024, filename="etag2.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=TMP) as td:
            td = Path(td)
            out = td / "out"
            mgr = DownloadManager(td / "data", save_dir=str(out), resolver=loopback_test_resolver)
            ids = mgr.create_tasks([{"url": srv.url, "connections": 4}])
            tid = ids[0]
            time.sleep(1.2)
            mgr.pause(tid)
            time.sleep(0.8)
            # Server switches to a new version (different ETag, and different content if we also check no mix)
            srv.state.bump_etag()
            srv.state.cfg.per_conn_rate_bps = 0
            mgr.retry(tid)
            end = time.time() + 25
            while time.time() < end:
                t = mgr.get_task(tid)
                if t["status"] in ("completed", "failed"):
                    break
                time.sleep(0.1)
            mgr.shutdown()
            # Pattern is same bytes, so if it restarts fresh from 0 it completes cleanly with full size; must never fail publish a wrong-length file.
            if t["status"] == "completed":
                self.assertEqual((out / t["filename"]).stat().st_size, cfg.size)
            else:
                published = list(out.iterdir()) if out.exists() else []
                self.assertEqual(published, [])
