"""Isolated native file recovery. Only synthetic bodies and fake credentials."""
import hashlib
import io
import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from link_downloader import queue_publish, stage_cleanup
from link_downloader.downloads.context import OpToken, TaskContext
from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.errors import DownloadError
from link_downloader.downloads.models import DownloadPlan, DownloadRequest, make_plan
from link_downloader.downloads.native_engine import NativeEngine
from link_downloader.downloads.persist import atomic_write_json, source_id
from link_downloader.downloads.ratelimit import DualPacer, TokenBucket
from link_downloader.downloads.transport import loopback_test_resolver
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, pattern_bytes


def reply(status, body=b"", content_range="", etag='"a"'):
    response = io.BytesIO(body)
    response.status = status
    response.headers = {"Content-Length": str(len(body)), "ETag": etag}
    if content_range:
        response.headers["Content-Range"] = content_range
    return response, "", None


class TaskStoreProtection(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".tmp"
        tmp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "tasks.json"
        self.item = {"url": "https://example.invalid/file.bin"}
        mgr = self.open_manager()
        self.tid, = mgr.create_tasks([self.item], auto_start=False)
        mgr.shutdown()
        self.original = self.path.read_bytes()

    def open_manager(self):
        return DownloadManager(self.root, save_dir=str(self.root), start_scheduler=False)

    def assert_protected(self):
        original = hashlib.sha256(self.path.read_bytes()).digest()
        mgr = self.open_manager()
        try:
            self.assertTrue(mgr.storage_error)
            self.assertFalse(mgr.list_tasks())
            mgr.start()
            self.assertIsNone(mgr._scheduler_thread)
            with self.assertRaises(DownloadError):
                mgr.create_tasks([self.item])
            mgr.update_settings({"manager_enabled": True})
            self.assertFalse(mgr.settings()["manager_enabled"])
            self.assertFalse(mgr.list_tasks())
        finally:
            mgr.shutdown()
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).digest(), original)

    def test_actual_oversize_valid_json_survives_reopen(self):
        with self.path.open("ab") as f:
            f.write(b" " * (32 * 1024 * 1024 + 1 - f.tell()))
        self.assert_protected()
        self.path.write_bytes(self.original)
        mgr = self.open_manager()
        self.addCleanup(mgr.shutdown)
        self.assertEqual(mgr.get_task(self.tid)["status"], "paused")

    def test_invalid_input_and_existing_backup_are_never_replaced(self):
        backup = self.path.with_suffix(".json.corrupt")
        backup.write_bytes(b"older")
        valid = json.loads(self.original)
        row = valid["tasks"][0]
        for malformed in [b"{", b"null", b"[]", b'{"tasks":{}}', b'{"schema":1}',
                          json.dumps(dict(valid, schema=999)).encode(),
                          json.dumps(dict(valid, tasks=[row, None])).encode(),
                          json.dumps(dict(valid, tasks=[row, row])).encode()]:
            with self.subTest(length=len(malformed)):
                self.path.write_bytes(malformed)
                self.assert_protected()
                self.assertEqual(backup.read_bytes(), b"older")

    def test_read_error_does_not_rename_store_or_overwrite_at_shutdown(self):
        real_open = Path.open
        def denied(path, mode="r", *args, **kw):
            if path == self.path and mode.startswith("r"):
                raise PermissionError("fixture")
            return real_open(path, mode, *args, **kw)
        with patch.object(Path, "open", denied):
            mgr = self.open_manager()
        mgr.shutdown()
        self.assertTrue(mgr.storage_error)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(self.path.with_suffix(".json.corrupt").exists())

    def test_write_limit_allows_exact_boundary_and_rejects_growth(self):
        with patch("link_downloader.downloads.persist.MAX_JSON_BYTES", len(self.original)):
            mgr = self.open_manager()
            self.addCleanup(mgr.shutdown)
            self.assertEqual(mgr.get_task(self.tid)["status"], "paused")
            with self.assertRaises((DownloadError, OSError)):
                mgr.create_tasks([{"url": "https://example.invalid/second.bin"}])
            self.assertEqual(len(mgr.list_tasks()), 1)
            self.assertEqual(self.path.read_bytes(), self.original)

    def test_abnormal_field_types_and_nan_are_rejected_without_modifying_store(self):
        valid = json.loads(self.original)
        row = valid["tasks"][0]
        bad_payloads = [
            json.dumps({**valid, "settings": {**valid["settings"], "max_concurrent_tasks": "3"}}).encode(),
            json.dumps({**valid, "settings": {**valid["settings"], "global_speed_bps": True}}).encode(),
            json.dumps({**valid, "settings": {**valid["settings"], "save_dir": 123}}).encode(),
            json.dumps({**valid, "settings": {**valid["settings"], "manager_enabled": "yes"}}).encode(),
            json.dumps({**valid, "tasks": [{**row, "schema": True}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "createdAt": "yesterday"}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "downloadedBytes": -1}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "size": "big"}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "connections": 0}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "segments": "bad"}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "sha256": 123}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "expectedSha256": 123}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "authRequired": "yes"}]}).encode(),
            json.dumps({**valid, "tasks": [{**row, "_binding": "bad"}]}).encode(),
            self.original.replace(b'"elapsedSec": 0.0', b'"elapsedSec": NaN'),
        ]
        for idx, payload in enumerate(bad_payloads):
            with self.subTest(case=idx):
                self.path.write_bytes(payload)
                self.assert_protected()

    def test_legacy_minimal_task_store_loads_and_preserves_compat(self):
        legacy = {
            "schema": 1,
            "tasks": [
                {
                    "taskId": "legacy-min-1",
                    "url": "https://example.invalid/old.bin",
                    "saveDir": str(self.root),
                    "filename": "old.bin",
                    "status": "paused",
                },
                {
                    "taskId": "legacy-bad-sha",
                    "url": "https://example.invalid/bad.bin",
                    "saveDir": str(self.root),
                    "filename": "bad.bin",
                    "status": "failed",
                    "errorCode": "checksum_mismatch",
                    "sha256": "0" * 64,
                },
            ],
        }
        self.path.write_text(json.dumps(legacy), encoding="utf-8")
        mgr = self.open_manager()
        self.addCleanup(mgr.shutdown)
        self.assertEqual(mgr.storage_error, "")
        t1 = mgr._tasks["legacy-min-1"]
        self.assertEqual(t1["status"], "paused")
        self.assertGreaterEqual(t1["connections"], 1)
        self.assertIn("_binding", t1)
        t2 = mgr._tasks["legacy-bad-sha"]
        self.assertIsNone(t2["expectedSha256"])
        self.assertEqual(t2["errorCode"], "checksum_mismatch")

    def test_runtime_growth_crossing_limit_protects_store_across_lifecycle(self):
        # 1) Settings save exceeding limit rolls back without raising or altering tasks.json.
        with patch("link_downloader.downloads.persist.MAX_JSON_BYTES", len(self.original)):
            mgr = self.open_manager()
            self.addCleanup(mgr.shutdown)
            old_dir = mgr.settings()["save_dir"]
            mgr.update_settings({"save_dir": str(self.root / ("long" * 40))})
            self.assertTrue(mgr.storage_error)
            self.assertEqual(mgr.settings()["save_dir"], old_dir)
            self.assertFalse(mgr.settings()["manager_enabled"])
            self.assertEqual(self.path.read_bytes(), self.original)

        # 2) Scheduler _tick() persistence failure rolls back slot and connection budgets.
        mgr2 = self.open_manager()
        self.addCleanup(mgr2.shutdown)
        mgr2.resume(self.tid)
        snap = self.path.read_bytes()
        with patch("link_downloader.downloads.persist.MAX_JSON_BYTES", len(snap) - 1):
            mgr2._tick()
            self.assertTrue(mgr2.storage_error)
            self.assertEqual(mgr2.get_task(self.tid)["status"], "queued")
            self.assertFalse(mgr2._active)
            self.assertEqual(mgr2._conn_used, 0)
            self.assertEqual(self.path.read_bytes(), snap)

        # 3) Running task completing and growing fields past limit never crashes worker or shutdown.
        self.path.write_bytes(self.original)
        mgr3 = self.open_manager()
        self.addCleanup(mgr3.shutdown)
        mgr3.resume(self.tid)
        before_run = self.path.read_bytes()
        from link_downloader.downloads.probe import ResourceInfo
        info = ResourceInfo("", "", "file.bin", size=6, etag='"a"')
        with patch("link_downloader.downloads.manager.probe_resource", return_value=info), \
             patch("link_downloader.downloads.native_engine.open_url", return_value=reply(200, b"abcdef")), \
             patch("link_downloader.downloads.persist.MAX_JSON_BYTES", len(before_run) + 32), \
             patch.object(mgr3._pool, "submit", side_effect=lambda fn, tid: fn(tid)):
            mgr3._tick()
            self.assertTrue(mgr3.storage_error)
            self.assertFalse(mgr3._active)
            self.assertEqual(mgr3._conn_used, 0)
            mgr3.shutdown()
        self.assertLessEqual(len(self.path.read_bytes()), len(before_run) + 32)

        # 4) Remove failure must keep task, stage, and published file intact, and shutdown must not crash.
        self.path.write_bytes(self.original)
        mgr4 = self.open_manager()
        self.addCleanup(mgr4.shutdown)
        published = self.root / "file.bin"
        published.write_bytes(b"abcdef")
        mgr4._tasks[self.tid].update(status="completed", size=6, sha256=hashlib.sha256(b"abcdef").hexdigest(),
                                     publishedIdentity="dummy")
        before_rm = self.path.read_bytes()
        with patch("link_downloader.downloads.manager.atomic_write_json", side_effect=PermissionError("ro")):
            mgr4.remove(self.tid, delete_file=True)
            self.assertTrue(mgr4.storage_error)
            self.assertIsNotNone(mgr4.get_task(self.tid))
            self.assertTrue(published.exists())
            mgr4.shutdown()
        self.assertEqual(self.path.read_bytes(), before_rm)

    def test_unwritable_data_dir_does_not_crash_startup(self):
        blocker = self.root / "not-a-dir"
        blocker.write_bytes(b"keep-me")
        mgr = DownloadManager(blocker, save_dir=str(self.root), start_scheduler=False)
        try:
            self.assertTrue(mgr.storage_error)
            self.assertFalse(mgr.settings()["manager_enabled"])
        finally:
            mgr.shutdown()
        self.assertEqual(blocker.read_bytes(), b"keep-me")


class Checkpoints(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".tmp"
        tmp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.binding = queue_publish.new_binding()
        stage, _ = stage_cleanup.reserve_stage(self.root, self.binding["name"], self.binding["token"])
        self.part = stage / "payload.part"
        self.meta = stage / "segments.json"
        self.target = self.root / "sample.bin"
        self.req = DownloadRequest("fixture", "https://example.invalid/sample", str(self.root),
                                   self.target.name, size=6, etag='"a"', range_supported=True)
        self.seed()

    def seed(self):
        self.part.write_bytes(b"abc")
        self.meta.write_text(json.dumps(dict(version=1, url=self.req.url, size=6,
                                             etag=self.req.etag, strategy="single", offset=3)))

    def transfer(self, *responses):
        ctx = TaskContext("fixture", 1, self.binding, DualPacer(TokenBucket(), TokenBucket()),
                          OpToken(), lambda progress: None, auto_retries=0)
        with patch("link_downloader.downloads.native_engine.open_url", side_effect=responses) as opened:
            result = NativeEngine().run(self.req, make_plan(self.req, 6, True, self.req.etag), ctx)
            self.calls = opened.call_args_list
            return result

    def verified_seed(self, data=b"abc"):
        self.part.write_bytes(data)
        self.meta.write_text(json.dumps(dict(
            version=3, sourceId=source_id(self.req.task_id, self.req.url),
            size=6, etag=self.req.etag, strategy="single", offset=len(data),
            sha256=hashlib.sha256(data).hexdigest())))

    def test_same_length_damage_is_rejected_even_when_complete(self):
        for original in (b"abc", b"abcdef"):
            with self.subTest(length=len(original)):
                self.verified_seed(original)
                before = self.meta.read_bytes()
                damaged = b"X" + original[1:]
                self.part.write_bytes(damaged)
                result = self.transfer(reply(206, b"def", "bytes 3-5/6"))
                self.assertEqual(result.error_code, "resume_incompatible")
                self.assertEqual(result.error_action, "restart_fresh")
                self.assertFalse(self.calls)
                self.assertFalse(self.target.exists())
                self.assertEqual(self.part.read_bytes(), damaged)
                self.assertEqual(self.meta.read_bytes(), before)
        self.req.force_fresh = True
        self.assertEqual(self.transfer(reply(200, b"abcdef")).status, "completed")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_new_download_records_received_bytes_and_can_resume(self):
        self.req.force_fresh = True
        short = reply(200, b"abc")
        short[0].headers["Content-Length"] = "6"
        self.assertEqual(self.transfer(short).status, "failed")
        saved = json.loads(self.meta.read_bytes())
        self.assertEqual(saved["version"], 3)
        self.assertEqual(saved["offset"], 3)
        self.assertEqual(saved["sha256"], hashlib.sha256(b"abc").hexdigest())
        self.req.force_fresh = False
        self.assertEqual(self.transfer(reply(206, b"def", "bytes 3-5/6")).status, "completed")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_legacy_must_validate_prefix_before_using_suffix(self):
        for version in (1, 2):
            with self.subTest(version=version):
                self.seed()
                if version == 2:
                    saved = json.loads(self.meta.read_bytes())
                    saved["sourceId"] = source_id(self.req.task_id, saved.pop("url"))
                    saved["version"] = 2
                    self.meta.write_text(json.dumps(saved))
                self.part.write_bytes(b"XYZ")
                result = self.transfer(reply(206, b"abc", "bytes 0-2/6"),
                                       reply(206, b"def", "bytes 3-5/6"))
                self.assertEqual(result.error_code, "resume_incompatible")
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.calls[0].kwargs["byte_range"], "bytes=0-2")
                self.assertFalse(self.target.exists())
                self.assertEqual(self.part.read_bytes(), b"XYZ")
                self.assertNotIn("sha256", json.loads(self.meta.read_bytes()))
        good = self.transfer(reply(206, b"XYZ", "bytes 0-2/6"), reply(206, b"def", "bytes 3-5/6"))
        self.assertEqual(good.status, "completed")
        self.assertEqual(self.target.read_bytes(), b"XYZdef")

    def test_segment_digests_cover_only_committed_bytes(self):
        plan = DownloadPlan("fixture", "native", "segmented", 2, "test", [(0, 2), (3, 5)])
        def transfer(open_range):
            ctx = TaskContext("fixture", 1, self.binding, DualPacer(TokenBucket(), TokenBucket()),
                              OpToken(), lambda p: None, auto_retries=0)
            with patch("link_downloader.downloads.native_engine.open_url", side_effect=open_range):
                return NativeEngine().run(self.req, plan, ctx)

        def partial(url, **kw):
            if kw["byte_range"] == "bytes=0-2":
                return reply(206, b"abc", "bytes 0-2/6")
            short = reply(206, b"d", "bytes 3-5/6")
            short[0].headers["Content-Length"] = "3"
            if kw["byte_range"] == "bytes=4-5":
                return reply(416)
            return short

        self.req.force_fresh = True
        self.assertEqual(transfer(partial).status, "failed")
        self.req.force_fresh = False
        saved = json.loads(self.meta.read_bytes())
        self.assertEqual([r["done"] for r in saved["segments"]], [3, 1])
        self.assertEqual([r["sha256"] for r in saved["segments"]],
                         [hashlib.sha256(b).hexdigest() for b in (b"abc", b"d")])
        for damaged in (b"Xbcd", b"abcX"):
            self.part.write_bytes(damaged)
            self.assertEqual(transfer([]).error_code, "resume_incompatible")
            self.assertFalse(self.target.exists())
            self.assertEqual(self.part.read_bytes(), damaged)
        self.part.write_bytes(b"abcd")
        self.assertEqual(transfer([reply(206, b"ef", "bytes 4-5/6")]).status, "completed")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_legacy_ignored_range_200_preserves_checkpoint_and_requires_fresh(self):
        for version in (1, 2):
            with self.subTest(version=version):
                self.seed()
                if version == 2:
                    saved = json.loads(self.meta.read_bytes())
                    saved["sourceId"] = source_id(self.req.task_id, saved.pop("url"))
                    saved["version"] = 2
                    self.meta.write_text(json.dumps(saved))
                result = self.transfer(reply(200, b"abcdef"))
                self.assertEqual(result.error_code, "resume_incompatible")
                self.assertEqual(result.error_action, "restart_fresh")
                self.assertFalse(self.target.exists())
                self.assertEqual(self.part.read_bytes(), b"abc")
                self.assertNotIn("sha256", json.loads(self.meta.read_bytes()))
        self.req.force_fresh = True
        self.assertEqual(self.transfer(reply(200, b"abcdef")).status, "completed")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_v3_missing_or_malformed_digest_is_rejected_without_network(self):
        base = dict(version=3, sourceId=source_id(self.req.task_id, self.req.url),
                    size=6, etag=self.req.etag, strategy="single", offset=3)
        variants = [
            base,
            {**base, "sha256": ""},
            {**base, "sha256": 12345},
            {**base, "version": 4, "sha256": hashlib.sha256(b"abc").hexdigest()},
            {**base, "version": True, "sha256": hashlib.sha256(b"abc").hexdigest()},
        ]
        for idx, doc in enumerate(variants):
            with self.subTest(case=idx):
                self.part.write_bytes(b"abc")
                raw = json.dumps(doc).encode()
                self.meta.write_bytes(raw)
                result = self.transfer(reply(206, b"def", "bytes 3-5/6"))
                self.assertEqual(result.error_code, "resume_incompatible")
                self.assertFalse(self.calls)
                self.assertFalse(self.target.exists())
                self.assertEqual(self.part.read_bytes(), b"abc")
                self.assertEqual(self.meta.read_bytes(), raw)

    def test_legacy_segmented_validates_committed_ranges_and_rejects_bloated_part(self):
        plan = DownloadPlan("fixture", "native", "segmented", 2, "test", [(0, 2), (3, 5)])
        def transfer(responses):
            ctx = TaskContext("fixture", 1, self.binding, DualPacer(TokenBucket(), TokenBucket()),
                              OpToken(), lambda p: None, auto_retries=0)
            with patch("link_downloader.downloads.native_engine.open_url", side_effect=responses) as opened:
                res = NativeEngine().run(self.req, plan, ctx)
                self.calls = opened.call_args_list
                return res

        # Sparse legacy v2: segment 0 done=0 (hole at 0..2), segment 1 done=2 (bytes 3..4).
        legacy_meta = dict(version=2, sourceId=source_id(self.req.task_id, self.req.url),
                           size=6, etag=self.req.etag, strategy="segmented",
                           segments=[{"start": 0, "end": 2, "done": 0}, {"start": 3, "end": 5, "done": 2}])
        self.part.write_bytes(b"\x00\x00\x00XX")
        self.meta.write_text(json.dumps(legacy_meta))
        bad = transfer([reply(206, b"de", "bytes 3-4/6")])
        self.assertEqual(bad.error_code, "resume_incompatible")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0].kwargs["byte_range"], "bytes=3-4")
        self.assertEqual(self.part.read_bytes(), b"\x00\x00\x00XX")

        # Bloated part file (> expected_total) must be rejected immediately with 0 network calls.
        self.part.write_bytes(b"\x00\x00\x00deEXTRA")
        bloated = transfer([])
        self.assertEqual(bloated.error_code, "resume_incompatible")
        self.assertFalse(self.calls)
        self.assertEqual(self.part.read_bytes(), b"\x00\x00\x00deEXTRA")

        # Valid sparse legacy v2 validates bytes 3-4, upgrades to v3, downloads 0-2 and 5-5.
        self.part.write_bytes(b"\x00\x00\x00de")
        def serve(url, **kw):
            return {
                "bytes=3-4": reply(206, b"de", "bytes 3-4/6"),
                "bytes=0-2": reply(206, b"abc", "bytes 0-2/6"),
                "bytes=5-5": reply(206, b"f", "bytes 5-5/6"),
            }[kw["byte_range"]]
        ok = transfer(serve)
        self.assertEqual(ok.status, "completed")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_legacy_verification_error_classification_and_stop_handling(self):
        def seed_v2():
            self.part.write_bytes(b"abc")
            self.meta.write_text(json.dumps(dict(
                version=2, sourceId=source_id(self.req.task_id, self.req.url),
                size=6, etag=self.req.etag, strategy="single", offset=3)))

        def no_etag_reply(status, body=b""):
            resp, url, info = reply(status, body, etag="")
            resp.headers.pop("ETag", None)
            return resp, url, info

        # HTTP status errors without ETag must NOT be misclassified as resource_changed.
        for status, code, action in [
            (403, "auth_required", "reauthorize"),
            (404, "http_status", "check_url"),
            (429, "rate_limited", "retry"),
            (503, "http_status", "retry"),
            (416, "range_untrusted", "restart_fresh"),
        ]:
            with self.subTest(http_status=status):
                seed_v2()
                res = self.transfer(no_etag_reply(status))
                self.assertEqual(res.error_code, code)
                self.assertEqual(res.error_action, action)
                self.assertEqual(self.part.read_bytes(), b"abc")

        # Remote premature EOF during legacy prefix read is retryable connect_failed, not resume_incompatible.
        seed_v2()
        short = reply(206, b"ab", "bytes 0-2/6")
        short[0].headers["Content-Length"] = "3"
        res_eof = self.transfer(short)
        self.assertEqual(res_eof.error_code, "connect_failed")
        self.assertEqual(res_eof.error_action, "retry")
        self.assertEqual(self.part.read_bytes(), b"abc")

        # Remote timeout is classified as timeout, not connect_failed.
        seed_v2()
        res_to = self.transfer(TimeoutError("read timed out"))
        self.assertEqual(res_to.error_code, "timeout")
        self.assertEqual(res_to.error_action, "retry")
        self.assertEqual(self.part.read_bytes(), b"abc")

        # Local part read error must not be misclassified as connect_failed.
        seed_v2()
        real_open = Path.open
        def deny_part(path, mode="r", *args, **kw):
            if path == self.part and "r" in mode:
                raise PermissionError("locked")
            return real_open(path, mode, *args, **kw)
        with patch.object(Path, "open", deny_part):
            res_local = self.transfer()
        self.assertEqual(res_local.error_code, "plan_missing")
        self.assertEqual(self.part.read_bytes(), b"abc")

        # Pause during rate-limited remote prefix read exits promptly and preserves stage.
        seed_v2()
        op = OpToken()
        pacer = DualPacer(TokenBucket(1), TokenBucket(1))
        ctx = TaskContext("fixture", 1, self.binding, pacer, op, lambda p: None, auto_retries=0)
        large_prefix = b"a" * 8192
        self.part.write_bytes(large_prefix)
        self.req.size = 16384
        self.meta.write_text(json.dumps(dict(
            version=2, sourceId=source_id(self.req.task_id, self.req.url),
            size=16384, etag=self.req.etag, strategy="single", offset=len(large_prefix))))
        threading.Timer(0.1, op.pause).start()
        t0 = time.monotonic()
        with patch("link_downloader.downloads.native_engine.open_url",
                   return_value=reply(206, large_prefix, f"bytes 0-{len(large_prefix) - 1}/16384")):
            res_pause = NativeEngine().run(self.req, make_plan(self.req, 16384, True, self.req.etag), ctx)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(res_pause.status, "paused")
        self.assertTrue(self.part.exists())

        # Cancel during remote prefix read discards stage.
        op2 = OpToken()
        ctx2 = TaskContext("fixture", 1, self.binding, DualPacer(TokenBucket(), TokenBucket()),
                           op2, lambda p: None, auto_retries=0)
        class CancelOnRead(io.BytesIO):
            def read(self, n=-1):
                op2.cancel()
                return b"a"
        resp = CancelOnRead(large_prefix)
        resp.status = 206
        resp.headers = {"Content-Length": str(len(large_prefix)),
                        "Content-Range": f"bytes 0-{len(large_prefix) - 1}/16384",
                        "ETag": self.req.etag}
        with patch("link_downloader.downloads.native_engine.open_url", return_value=(resp, "", None)):
            res_cancel = NativeEngine().run(self.req, make_plan(self.req, 16384, True, self.req.etag), ctx2)
        self.assertEqual(res_cancel.status, "cancelled")
        self.assertFalse(self.part.exists())

    def test_verified_200_oversized_first_chunk_preserves_checkpoint(self):
        self.verified_seed(b"abc")
        oversized = reply(200, b"abcdefg")
        oversized[0].headers["Content-Length"] = "6"
        res = self.transfer(oversized)
        self.assertEqual(res.error_code, "range_untrusted")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.part.read_bytes(), b"abc")
        self.assertEqual(json.loads(self.meta.read_bytes())["offset"], 3)

    def test_failed_owner_write_allows_retry_without_replacing_other_markers(self):
        binding = queue_publish.new_binding()
        name, token = binding["name"], binding["token"]
        marker = self.root / (name + ".owner")
        with patch("link_downloader.stage_cleanup.os.write", side_effect=OSError(28, "full")):
            with self.assertRaises(OSError):
                stage_cleanup.reserve_stage(self.root, name, token)
        self.assertFalse(marker.exists())
        self.assertFalse(list(self.root.glob(".luma-owner-*.tmp")))
        stage, _ = stage_cleanup.reserve_stage(self.root, name, token)
        self.assertTrue(stage_cleanup.stage_owned(stage, token, parent=self.root))
        stage.rmdir()
        with self.assertRaises(FileExistsError):
            stage_cleanup.reserve_stage(self.root, name, "a" * 32)
        self.assertEqual(marker.read_text(), token)

    def test_short_write_then_full_retains_snapshot(self):
        path = self.root / "tasks.json"
        atomic_write_json(path, {"before": 1})
        write = os.write

        def partial(fd, data):
            if len(data) < 10:
                raise OSError(28, "disk full")
            return write(fd, data[:len(data) - 5])

        with patch("link_downloader.downloads.persist.os.write", side_effect=partial):
            with self.assertRaises(OSError):
                atomic_write_json(path, {"after": 2})
        self.assertEqual(json.loads(path.read_bytes()), {"before": 1})
        self.assertFalse(list(self.root.glob("tasks.json.*.tmp")))
        atomic_write_json(path, {"after": 2})
        self.assertEqual(json.loads(path.read_bytes()), {"after": 2})

    def test_checkpoint_full_is_not_engine_crash(self):
        with patch("link_downloader.downloads.native_engine.atomic_write_json", side_effect=OSError(28, "full")):
            self.assertEqual(self.transfer().error_code, "disk_full")
            self.assertFalse(self.calls)
        self.test_resume_exact_range()

    def test_resume_exact_range(self):
        result = self.transfer(reply(206, b"abc", "bytes 0-2/6"),
                               reply(206, b"def", "bytes 3-5/6"))
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0].kwargs["byte_range"], "bytes=0-2")
        self.assertEqual(self.calls[0].kwargs["if_range"], '"a"')
        self.assertEqual(self.calls[1].kwargs["byte_range"], "bytes=3-")
        self.assertEqual(self.calls[1].kwargs["if_range"], '"a"')
        self.assertEqual(hashlib.sha256(self.target.read_bytes()).digest(), hashlib.sha256(b"abcdef").digest())

    def test_pause_during_verification_preserves_complete_stage(self):
        self.part.write_bytes(b"abcdef")
        self.meta.write_text(json.dumps(dict(version=1, url=self.req.url, size=6,
                                             etag=self.req.etag, strategy="single", offset=6)))
        ctx = TaskContext("fixture", 1, self.binding, DualPacer(TokenBucket(), TokenBucket()),
                          OpToken(), lambda progress: None)
        ctx.op.pause()
        result = NativeEngine().run(self.req, make_plan(self.req, 6, True, self.req.etag), ctx)
        self.assertEqual(result.status, "paused")
        self.assertEqual(self.part.read_bytes(), b"abcdef")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.transfer(reply(206, b"abcdef", "bytes 0-5/6")).status, "completed")
        self.assertEqual(self.calls[0].kwargs["byte_range"], "bytes=0-5")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_invalid_or_empty_response_keeps_partial(self):
        for label, response in [
            ("empty", reply(200)), ("denied", reply(403)), ("unsatisfied", reply(416)),
            ("changed full", reply(200, b"UVWXYZ", etag='"b"')),
            ("offset", reply(206, b"def", "bytes 2-4/6")),
            ("total", reply(206, b"def", "bytes 3-5/9")),
            ("changed", reply(206, b"XYZ", "bytes 3-5/6", '"b"')),
        ]:
            with self.subTest(label=label):
                self.verified_seed()
                result = self.transfer(response, reply(403))
                self.assertEqual(result.status, "failed")
                self.assertFalse(self.target.exists())
                self.assertEqual(self.part.read_bytes(), b"abc")
                self.assertEqual(json.loads(self.meta.read_text())["offset"], 3)

    def test_ignored_range_valid_full_body_replaces_partial(self):
        self.verified_seed()
        result = self.transfer(reply(200, b"abcdef"))
        self.assertEqual(result.status, "completed")
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_changed_probe_preserves_partial_until_explicit_restart(self):
        self.req.etag = '"b"'
        self.assertEqual(self.transfer().error_code, "resume_incompatible")
        self.assertEqual(self.part.read_bytes(), b"abc")
        self.req.force_fresh = True
        self.assertEqual(self.transfer(reply(200, b"UVWXYZ", etag='"b"')).status, "completed")
        self.assertEqual(self.target.read_bytes(), b"UVWXYZ")

    def test_no_validator_never_splices_new_suffix(self):
        self.req.etag = ""
        self.seed()
        result = self.transfer(reply(206, b"XYZ", "bytes 3-5/6", ""))
        self.assertEqual(result.status, "failed")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.part.read_bytes(), b"abc")

    def test_private_checkpoint_contains_no_raw_query(self):
        self.req.url += "?token=fixture-private-marker"
        self.seed()
        result = self.transfer(reply(206, b"", "bytes 3-5/6"))
        self.assertEqual(result.status, "failed")
        self.assertNotIn(b"fixture-private-marker", self.meta.read_bytes())

    def test_mismatched_source_preserves_old_checkpoint(self):
        before = self.meta.read_bytes()
        self.req.url += "?token=another-source"
        self.assertEqual(self.transfer().error_code, "resume_incompatible")
        self.assertEqual(self.meta.read_bytes(), before)
        self.assertEqual(self.part.read_bytes(), b"abc")

    def test_rejoin_race_only_one_acceptance(self):
        data = self.root / "race"
        manager = DownloadManager(data, save_dir=str(self.root), start_scheduler=False)
        urls = [self.req.url + f"?token=fixture-{i}" for i in range(20)]
        ids = manager.create_tasks([{"url": url} for url in urls], auto_start=False)
        manager.shutdown()
        reopened = DownloadManager(data, start_scheduler=False)
        self.addCleanup(reopened.shutdown)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for i, (tid, url) in enumerate(zip(ids, urls)):
                self.assertFalse(reopened.resume_with_original_link(tid, urls[i - 1]))
                gate = threading.Barrier(2, timeout=3)

                def submit():
                    gate.wait()
                    return reopened.resume_with_original_link(tid, url)

                futures = [pool.submit(submit) for _ in range(2)]
                self.assertCountEqual([f.result(timeout=5) for f in futures], [True, False])
        self.assertEqual(len(reopened.list_tasks()), 20)
        self.assertNotIn("fixture-", (data / "tasks.json").read_text("utf-8"))

    def test_private_rejoin_and_legacy_migration(self):
        data = self.root / "data"
        marker = "fixture-private-marker"
        url = self.req.url + "?token=" + marker
        manager = DownloadManager(data, save_dir=str(self.root), start_scheduler=False)
        tid, = manager.create_tasks([{"url": url}], auto_start=False)
        task = manager._tasks[tid]
        task.pop("sourceId")
        task["_binding"] = self.binding
        self.req.url = url
        self.seed()
        manager.shutdown()
        reopened = DownloadManager(data, start_scheduler=False)
        self.addCleanup(reopened.shutdown)
        reopened.resume([tid])
        reopened.retry([tid], fresh=True)
        reopened.schedule_task(tid)
        self.assertEqual(reopened.get_task(tid)["status"], "paused")
        self.assertEqual(reopened.get_task(tid)["errorCode"], "auth_required")
        self.assertFalse(reopened.resume_with_original_link(tid, url + "other"))
        with patch.object(reopened, "_persist_locked", side_effect=OSError):
            self.assertFalse(reopened.resume_with_original_link(tid, url))
        self.assertNotIn(tid, reopened._raw_urls)
        self.assertEqual(reopened.get_task(tid)["status"], "paused")
        self.assertTrue(reopened.resume_with_original_link(tid, url))
        self.assertFalse(reopened.resume_with_original_link(tid, url))
        self.assertEqual(reopened.get_task(tid)["status"], "queued")
        self.assertEqual(self.part.read_bytes(), b"abc")
        self.assertNotIn(marker, json.dumps(reopened.list_tasks(public=True)))
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertFalse(marker.encode() in path.read_bytes(), path.name)

    def test_signed_loopback_reopen_resume_and_completed_restart(self):
        cfg = SyntheticConfig(size=1024 * 1024, filename="local.bin")
        with SyntheticHTTPServer(cfg) as server:
            url = server.url + "?token=fixture-private-marker"
            data = self.root / "data"
            mgr = DownloadManager(data, save_dir=str(self.root), start_scheduler=False)
            tid, = mgr.create_tasks([{"url": url, "connections": 1}], auto_start=False)
            mgr._tasks[tid]["_binding"] = self.binding
            mgr.shutdown()
            prefix = 131072
            self.part.write_bytes(pattern_bytes(0, prefix))
            self.meta.write_text(json.dumps(dict(version=1, url=url, size=cfg.size, etag=cfg.etag,
                                                 strategy="single", offset=prefix)))
            mgr = DownloadManager(data, resolver=loopback_test_resolver)
            try:
                self.assertFalse(mgr.resume_with_original_link(tid, url + "wrong"))
                self.assertFalse(server.state.requests)
                self.assertTrue(mgr.resume_with_original_link(tid, url))
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline and mgr.get_task(tid)["status"] not in ("completed", "failed"):
                    time.sleep(.05)
                self.assertEqual(mgr.get_task(tid)["status"], "completed")
                self.assertTrue(any(r["range"] == f"bytes={prefix}-" and r["if_range"] == cfg.etag
                                    for r in server.state.requests))
                self.assertEqual(hashlib.sha256((self.root / cfg.filename).read_bytes()).hexdigest(),
                                 server.state.expected_sha256)
            finally:
                mgr.shutdown()
            again = DownloadManager(data, start_scheduler=False)
            self.addCleanup(again.shutdown)
            self.assertEqual(again.get_task(tid)["status"], "completed")
            self.assertFalse(b"fixture-private-marker" in (data / "tasks.json").read_bytes())
