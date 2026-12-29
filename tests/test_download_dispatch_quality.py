"""D02. Real scheduler slots and isolated stages with controlled response timing."""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.models import DownloadProgress, DownloadResult
from link_downloader.downloads.probe import ResourceInfo
from link_downloader.downloads.transport import loopback_test_resolver
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer


class ShutdownRecoveryTests(unittest.TestCase):
    def test_ten_files_restart_retries_only_third(self):
        bodies = {f"/part-{n}.bin": bytes([n]) * 4096 for n in range(1, 11)}
        requests = []
        reject = True

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                requests.append(self.path)
                if self.path not in bodies or (reject and self.path == "/part-3.bin"):
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return False
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(bodies[self.path])))
                self.end_headers()
                return True

            def do_GET(self):
                if self.do_HEAD():
                    self.wfile.write(bodies[self.path])

        def wait_for_batch(manager):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if all(t["status"] in ("completed", "failed") for t in manager.list_tasks()):
                    return
                time.sleep(.03)
            self.fail("batch did not settle")

        tmp = Path(__file__).resolve().parents[1] / ".tmp"
        tmp.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tmp) as folder, HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            root = Path(folder)
            out = root / "output"
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                mgr = DownloadManager(root / "data", save_dir=str(out), resolver=loopback_test_resolver)
                try:
                    ids = mgr.create_tasks([{"url": base + path, "expected_sha256": hashlib.sha256(body).hexdigest()}
                                            for path, body in bodies.items()])
                    wait_for_batch(mgr)
                    self.assertEqual([t["taskId"] for t in mgr.list_tasks() if t["status"] == "failed"], [ids[2]])
                    self.assertEqual(len(list(out.glob("*.bin"))), 9)
                finally:
                    mgr.shutdown()
                requests.clear()
                reject = False
                reopened = DownloadManager(root / "data", resolver=loopback_test_resolver)
                try:
                    reopened.retry(ids)
                    wait_for_batch(reopened)
                    self.assertEqual(set(requests), {"/part-3.bin"})
                    self.assertTrue(all(t["status"] == "completed" for t in reopened.list_tasks()))
                    self.assertEqual({"/" + f.name: f.read_bytes() for f in out.glob("*.bin")}, bodies)
                finally:
                    reopened.shutdown()
            finally:
                server.shutdown()
                thread.join(timeout=3)

    def test_shutdown_preserves_native_partial_and_restart_resumes(self):
        tmp = Path(__file__).resolve().parents[1] / ".tmp"
        tmp.mkdir(exist_ok=True)
        cfg = SyntheticConfig(size=4 * 1024 * 1024, per_conn_rate_bps=2 * 1024 * 1024,
                              filename="shutdown.bin")
        with tempfile.TemporaryDirectory(dir=tmp) as folder, SyntheticHTTPServer(cfg) as server:
            root = Path(folder)
            data = root / "data"
            mgr = DownloadManager(data, save_dir=folder, resolver=loopback_test_resolver)
            try:
                tid, = mgr.create_tasks([{"url": server.url, "connections": 1, "engine": "native"}])
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and not mgr.get_task(tid)["downloadedBytes"]:
                    time.sleep(.02)
                self.assertGreater(mgr.get_task(tid)["downloadedBytes"], 0)
            finally:
                mgr.shutdown()
            self.assertEqual(mgr.get_task(tid)["status"], "paused")
            offset = next(root.rglob("payload.part")).stat().st_size
            self.assertTrue(0 < offset < cfg.size)
            cfg.per_conn_rate_bps = 0
            reopened = DownloadManager(data, resolver=loopback_test_resolver)
            try:
                reopened.resume(tid)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and reopened.get_task(tid)["status"] not in ("completed", "failed"):
                    time.sleep(.05)
                self.assertEqual(reopened.get_task(tid)["status"], "completed")
                self.assertTrue(any(r["range"] == f"bytes={offset}-" for r in server.state.requests))
                self.assertEqual(hashlib.sha256((root / cfg.filename).read_bytes()).hexdigest(),
                                 server.state.expected_sha256)
            finally:
                reopened.shutdown()


class DispatchTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".tmp"
        tmp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.m = DownloadManager(self.root / "data", save_dir=str(self.root), start_scheduler=False)
        self.addCleanup(self.m.shutdown)
        self.m.update_settings({"max_concurrent_tasks": 1})
        self.a, self.b = self.m.create_tasks([{"url": "https://example.invalid/" + name,
                                              "engine": "native"} for name in ("a", "b")])
        self.info = ResourceInfo("", "", "file.bin", size=10)
        probe = patch("link_downloader.downloads.manager.probe_resource", return_value=self.info)
        self.probe = probe.start()
        self.addCleanup(probe.stop)
        run = patch.object(self.m.native, "run", return_value=DownloadResult(self.a, "paused"))
        self.run = run.start()
        self.addCleanup(run.stop)

    def dispatch(self):
        futures = []
        submit = self.m._pool.submit

        def capture(*args):
            futures.append(submit(*args))

        with patch.object(self.m._pool, "submit", capture):
            self.m._tick()
        self.assertEqual(len(futures), 1)
        return futures[0]

    def released(self):
        self.assertFalse(self.m._active)
        self.assertFalse(self.m._ops)
        self.assertEqual(self.m._conn_used, 0)
        self.assertFalse(any(self.m._origin_conns.values()))

    def test_pause_during_probe_prevents_transfer(self):
        def probe(*args, **kwargs):
            self.m.pause(self.a)
            return self.info

        self.probe.side_effect = probe
        self.dispatch().result(timeout=4)
        self.run.assert_not_called()
        self.assertEqual(self.m.get_task(self.a)["status"], "paused")
        self.released()

    def test_cancel_retry_during_probe_ignores_old_failure(self):
        def probe(*args, **kwargs):
            self.m.cancel(self.a)
            # Single-writer: retry must be rejected while the cancelled probe is still active.
            self.assertEqual(self.m.retry(self.a), 0)
            self.assertEqual(self.m.get_task(self.a)["status"], "cancelled")
            raise OSError("synthetic late failure")

        self.probe.side_effect = probe
        self.dispatch().result(timeout=4)
        self.assertEqual(self.m.get_task(self.a)["status"], "cancelled")
        self.released()
        # Once the exiting attempt releases the slot, retry is accepted cleanly.
        self.assertEqual(self.m.retry(self.a), 1)
        self.assertEqual(self.m.get_task(self.a)["status"], "queued")

    def test_cancel_protects_stage_and_retry_from_old_result(self):
        def run(req, plan, ctx):
            self.m.cancel(self.a)
            self.m.remove(self.a)
            self.assertTrue((self.root / ctx.binding["name"]).is_dir())
            self.assertEqual(self.m.retry(self.a), 0)
            return DownloadResult(self.a, "cancelled")

        self.run.side_effect = run
        self.dispatch().result(timeout=4)
        self.assertEqual(self.m.get_task(self.a)["status"], "cancelled")
        self.released()
        self.assertEqual(self.m.retry(self.a), 1)
        self.assertEqual(self.m.get_task(self.a)["status"], "queued")

    def test_twenty_pause_resume_rounds_and_delayed_progress(self):
        previous = []
        for index in range(20):
            with self.subTest(index=index):
                entered = threading.Event()
                release = threading.Event()

                def run(req, plan, ctx):
                    self.assertEqual(req.task_id, self.a)
                    if previous:
                        previous[-1](DownloadProgress(self.a, 1, "running", 99, 100))
                    previous.append(ctx.emit_progress)
                    entered.set()
                    self.assertTrue(release.wait(4))
                    self.assertTrue(ctx.is_paused())
                    return DownloadResult(self.a, "paused")

                self.run.side_effect = run
                future = self.dispatch()
                try:
                    self.assertTrue(entered.wait(4))
                    self.m.cancel(self.b)
                    self.m.pause(self.a)
                    self.m.resume(self.a)
                    self.m.resume(self.a)
                    self.m._tick()
                    self.assertEqual(self.run.call_count, index + 1)
                    self.assertEqual(self.m.get_task(self.a)["downloadedBytes"], 0)
                finally:
                    release.set()
                    future.result(timeout=5)
                self.released()
                self.assertEqual(self.m.get_task(self.a)["status"], "queued")
        self.assertEqual(self.probe.call_count, 1)
        self.assertEqual(self.m.get_task(self.b)["status"], "cancelled")

    def test_engine_exception_releases_slot_for_waiting_task(self):
        self.run.side_effect = RuntimeError("fixture-private-marker")
        self.dispatch().result(timeout=4)
        self.released()
        self.assertEqual(self.m.get_task(self.a)["status"], "failed")
        self.assertNotIn("fixture-private-marker", str(self.m.get_task(self.a)))
        self.run.side_effect = None
        self.run.return_value = DownloadResult(self.b, "completed", size=10)
        self.dispatch().result(timeout=4)
        self.assertEqual(self.m.get_task(self.b)["status"], "completed")
        self.released()

    def test_cancelled_attempt_cannot_complete_or_fail_new_retry(self):
        self.m.cancel(self.b)
        for late in ("completed", "failed"):
            stale_emit = []

            def run(req, plan, ctx):
                stale_emit.append(ctx.emit_progress)
                self.m.cancel(self.a)
                self.assertEqual(self.m.retry(self.a), 0)
                ctx.emit_progress(DownloadProgress(self.a, ctx.attempt, "running", 99, 100))
                return DownloadResult(self.a, late, size=99)

            self.run.side_effect = run
            self.dispatch().result(timeout=4)
            self.assertEqual(self.m.get_task(self.a)["status"], "cancelled")
            self.assertEqual(self.m.get_task(self.a)["downloadedBytes"], 0)
            self.released()
            self.assertEqual(self.m.retry(self.a), 1)
            self.assertEqual(self.m.get_task(self.a)["status"], "queued")

            # Old progress callback firing during the new retry must not overwrite new state.
            def run_new(req, plan, ctx):
                stale_emit[-1](DownloadProgress(self.a, 1, "running", 88, 100))
                self.assertEqual(self.m.get_task(self.a)["downloadedBytes"], 0)
                return DownloadResult(self.a, "paused")

            self.run.side_effect = run_new
            self.dispatch().result(timeout=4)
            self.assertEqual(self.m.get_task(self.a)["status"], "paused")
            self.assertEqual(self.m.get_task(self.a)["downloadedBytes"], 0)
            self.released()
            self.assertEqual(self.m.retry(self.a), 1)

    def test_transient_tick_persist_and_submit_failures_release_and_recover(self):
        # 1) Transient persistence failure in _tick rolls back reservation and reports schedule_error.
        with patch.object(self.m, "_persist_locked", side_effect=OSError("transient lock")):
            self.m._tick()
        self.assertTrue(self.m.schedule_error)
        self.assertEqual(self.m.get_task(self.a)["status"], "queued")
        self.assertEqual(self.m.get_task(self.b)["status"], "queued")
        self.released()

        # 2) ThreadPoolExecutor submit failure also rolls back reservation and reports schedule_error.
        with patch.object(self.m._pool, "submit", side_effect=RuntimeError("pool unavailable")):
            self.m._tick()
        self.assertTrue(self.m.schedule_error)
        self.assertEqual(self.m.get_task(self.a)["status"], "queued")
        self.released()

        # 3) Once faults clear, next _tick schedules cleanly and clears schedule_error.
        self.run.return_value = DownloadResult(self.a, "completed", size=10)
        self.dispatch().result(timeout=4)
        self.assertEqual(self.m.schedule_error, "")
        self.assertEqual(self.m.get_task(self.a)["status"], "completed")
        self.released()

    def test_create_tasks_rolls_back_all_tables_on_partial_batch_or_persist_failure(self):
        before = len(self.m.list_tasks())
        # Second item invalid/conflict must roll back first item (including _raw_urls & _headers).
        with self.assertRaises(Exception):
            self.m.create_tasks([
                {"url": "https://example.invalid/new1.bin?token=secret1", "headers": {"Authorization": "Bearer x"}},
                {"url": "ftp://invalid.example/bad.bin"},
            ])
        self.assertEqual(len(self.m.list_tasks()), before)
        self.assertFalse(self.m._raw_urls)
        self.assertFalse(self.m._headers)

        # Persistence failure must also roll back cleanly without leaking to scheduler.
        with patch.object(self.m, "_persist_locked", side_effect=OSError("disk busy")):
            with self.assertRaises(OSError):
                self.m.create_tasks([
                    {"url": "https://example.invalid/new2.bin?token=secret2", "headers": {"Authorization": "Bearer y"}},
                ])
        self.assertEqual(len(self.m.list_tasks()), before)
        self.assertFalse(self.m._raw_urls)
        self.assertFalse(self.m._headers)
