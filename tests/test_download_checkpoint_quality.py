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
from link_downloader.downloads.models import DownloadRequest, make_plan
from link_downloader.downloads.native_engine import NativeEngine
from link_downloader.downloads.persist import atomic_write_json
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
        result = self.transfer(reply(206, b"def", "bytes 3-5/6"))
        self.assertEqual(result.status, "completed")
        self.assertEqual(self.calls[0].kwargs["byte_range"], "bytes=3-")
        self.assertEqual(self.calls[0].kwargs["if_range"], '"a"')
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
        self.assertEqual(self.transfer().status, "completed")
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
                self.seed()
                result = self.transfer(response, reply(403))
                self.assertEqual(result.status, "failed")
                self.assertFalse(self.target.exists())
                self.assertEqual(self.part.read_bytes(), b"abc")
                self.assertEqual(json.loads(self.meta.read_text())["offset"], 3)

    def test_ignored_range_valid_full_body_replaces_partial(self):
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
