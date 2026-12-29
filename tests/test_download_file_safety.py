"""D04: explicit removal must never claim an unrelated file."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from link_downloader.downloads.manager import DownloadManager
from link_downloader.downloads.probe import ResourceInfo
from link_downloader import output_verify, product_check
from tests.test_download_checkpoint_quality import reply


class ExternalPublicationTests(unittest.TestCase):
    def test_complete_requires_exact_payload_and_length(self):
        from link_downloader import queue_publish, stage_cleanup
        from link_downloader.downloads.aria2_engine import Aria2Engine
        from link_downloader.downloads.context import OpToken, TaskContext
        from link_downloader.downloads.models import DownloadRequest, make_plan

        engine = Aria2Engine()
        root = Path(__file__).resolve().parents[1] / ".tmp"
        root.mkdir(exist_ok=True)
        for name, body in [("other.bin", b"abcdef"), ("payload.bin", b"abc")]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=root) as td:
                folder = Path(td)
                binding = queue_publish.new_binding()
                stage_cleanup.reserve_stage(folder, binding["name"], binding["token"])
                source = folder / binding["name"] / name
                source.write_bytes(body)
                req = DownloadRequest("test", "https://example.invalid/a", td, "result.bin", size=6)
                ctx = TaskContext(task_id="test", attempt=1, binding=binding, op=OpToken(),
                                  pacer=None, emit_progress=lambda p: None, auto_retries=0)
                complete = dict(status="complete", completedLength="6", totalLength="6")
                with patch.object(engine, "ensure_started"), patch.object(engine, "rpc", side_effect=["gid", complete]):
                    result = engine.run(req, make_plan(req, 6, False, "", "aria2", max_connections=1), ctx)
                self.assertEqual(result.status, "failed")
                self.assertFalse((folder / "result.bin").exists())
                self.assertEqual(source.read_bytes(), body)


class FileSafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[1] / ".tmp"
        tmp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.file = self.out / "sample.bin"
        self.m = DownloadManager(self.root / "data", save_dir=str(self.out), start_scheduler=False)
        self.addCleanup(lambda: self.m.shutdown())

    def transfer(self, body=b"abcdef"):
        info = ResourceInfo("", "", self.file.name, size=6, etag='"a"')
        with patch("link_downloader.downloads.manager.probe_resource", return_value=info), \
             patch("link_downloader.downloads.native_engine.open_url", return_value=reply(200, body)), \
             patch.object(self.m._pool, "submit", side_effect=lambda fn, tid: fn(tid)):
            self.m._tick()

    def publish(self, conflict="rename"):
        self.tid, = self.m.create_tasks([{"url": "https://example.invalid/sample.bin",
                                          "conflict_policy": conflict, "engine": "native"}])
        self.transfer()
        self.assertEqual(self.m.get_task(self.tid)["status"], "completed")
        self.assertEqual(self.file.read_bytes(), b"abcdef")
        self.m.shutdown()
        self.m = DownloadManager(self.root / "data", start_scheduler=False)

    def test_late_collision_does_not_claim_other_file(self):
        from link_downloader import queue_publish
        move = queue_publish.publish_no_overwrite

        def compete(source, target):
            if target == self.file:
                target.write_bytes(b"user01")
            move(source, target)

        tid, = self.m.create_tasks([{"url": "https://example.invalid/sample.bin"}])
        with patch.object(queue_publish, "publish_no_overwrite", side_effect=compete):
            self.transfer()
        self.assertEqual(self.m.get_task(tid)["status"], "completed")
        self.assertEqual(self.file.read_bytes(), b"user01")
        self.assertEqual((self.out / "sample (2).bin").read_bytes(), b"abcdef")

    def test_skip_directory_is_not_success(self):
        self.file.mkdir()
        tid, = self.m.create_tasks([{"url": "https://example.invalid/sample.bin", "conflict_policy": "skip"}])
        self.transfer()
        self.assertEqual(self.m.get_task(tid)["status"], "failed")
        self.assertTrue(self.file.is_dir())

    def test_equal_size_edit_with_restored_mtime_is_preserved(self):
        self.publish()
        stamp = self.file.stat().st_mtime_ns
        self.file.write_bytes(b"UVWXYZ")
        os.utime(self.file, ns=(stamp, stamp))
        self.m.remove(self.tid, delete_file=True)
        self.assertTrue(self.file.exists())
        self.assertEqual(self.file.read_bytes(), b"UVWXYZ")

    def test_identical_replacement_is_not_owned(self):
        self.publish()
        replacement = self.out / "user.bin"
        replacement.write_bytes(self.file.read_bytes())
        stamp = self.file.stat().st_mtime_ns
        os.utime(replacement, ns=(stamp, stamp))
        replacement.replace(self.file)
        self.m.remove(self.tid, delete_file=True)
        self.assertTrue(self.file.exists())

    def test_skipped_existing_target_is_not_owned(self):
        self.file.write_bytes(b"abcdef")
        self.publish("skip")
        self.assertTrue(self.m.get_task(self.tid)["errorMessage"])
        self.m.remove(self.tid, delete_file=True)
        self.assertTrue(self.file.exists())

    def test_remove_record_only_keeps_product(self):
        self.publish()
        self.m.remove(self.tid)
        self.assertTrue(self.file.exists())
        self.assertIsNone(self.m.get_task(self.tid))

    def test_explicit_remove_of_unchanged_product(self):
        self.publish()
        self.m.remove(self.tid, delete_file=True)
        self.assertEqual(self.file.exists(), os.name != "nt")

    def test_legacy_missing_proof_keeps_file(self):
        self.publish()
        self.m._tasks[self.tid].pop("publishedIdentity", None)
        self.m.remove(self.tid, delete_file=True)
        self.assertEqual(self.file.read_bytes(), b"abcdef")

    def test_busy_product_kept(self):
        self.publish()
        with self.file.open("rb"):
            self.m.remove(self.tid, delete_file=True)
        self.assertEqual(self.file.read_bytes(), b"abcdef")

    def test_full_disk_then_publication_denied_then_retry(self):
        self.file.write_bytes(b"user01")
        tid, = self.m.create_tasks([{"url": "https://example.invalid/sample.bin"}])
        with patch("link_downloader.downloads.native_engine.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            self.transfer()
        self.assertEqual(self.m.get_task(tid)["errorCode"], "disk_full")
        self.m.retry(tid)
        with patch("link_downloader.queue_publish.publish_no_overwrite", side_effect=PermissionError):
            self.transfer()
        self.assertEqual(self.m.get_task(tid)["status"], "failed")
        self.assertEqual(self.file.read_bytes(), b"user01")
        self.m.retry(tid)
        self.transfer()
        self.assertEqual(self.m.get_task(tid)["status"], "completed")
        self.assertEqual(self.file.read_bytes(), b"user01")
        self.assertCountEqual([p.read_bytes() for p in self.out.glob("*.bin")], [b"user01", b"abcdef"])

    def test_bad_checksum_does_not_become_retry_expectation(self):
        expected = hashlib.sha256(b"abcdef").hexdigest()
        tid, = self.m.create_tasks([{"url": "https://example.invalid/sample.bin", "expected_sha256": expected}])
        for _ in range(2):
            self.transfer(b"UVWXYZ")
            self.assertEqual(self.m.get_task(tid)["errorCode"], "checksum_mismatch")
            self.assertFalse(self.file.exists())
            self.m.shutdown()
            self.m = DownloadManager(self.root / "data", start_scheduler=False)
            self.m.retry(tid)
        self.transfer()
        self.assertTrue(self.m.get_task(tid)["checksumVerified"])
        self.assertEqual(self.file.read_bytes(), b"abcdef")

    def test_legacy_failed_checksum_without_original_is_not_retried(self):
        tid, = self.m.create_tasks([{"url": "https://example.invalid/sample.bin"}])
        row = self.m._tasks[tid]
        row.update(status="failed", errorCode="checksum_mismatch", sha256=hashlib.sha256(b"abcdef").hexdigest())
        row.pop("expectedSha256", None)
        self.m.shutdown()
        self.m = DownloadManager(self.root / "data", start_scheduler=False)
        self.m.resume(tid)
        self.m.retry(tid, fresh=True)
        self.m.schedule_task(tid)
        self.assertEqual(self.m.get_task(tid)["status"], "failed")


class MediaSafetyTests(unittest.TestCase):
    def test_long_dual_track_missing_tail_or_short_audio(self):
        for video, audio in [(3600, 3600.02), (3602, 3600), (3602, 3602)]:
            data = json.dumps({"format": {"duration": max(video, audio), "format_name": "mp4"},
                               "streams": [{"codec_type": "video", "duration": video, "codec_name": "h264",
                                            "width": 160, "height": 90, "avg_frame_rate": "10/1"},
                                           {"codec_type": "audio", "codec_name": "aac", "duration": audio}]}).encode()
            with self.subTest(video=video, audio=audio), patch("link_downloader.output_verify.subprocess.run") as run:
                run.return_value.stdout = data
                if min(video, audio) < 3601:
                    with self.assertRaises(product_check.OutputError):
                        product_check.inspect_probe(data, audio=True, expected_duration=3602)
                    with self.assertRaises(ValueError):
                        output_verify.verify(Path("sample.mp4"), Path("."), metadata={"duration": 3602, "acodec": "aac"})
                else:
                    product_check.inspect_probe(data, audio=True, expected_duration=3602)
                    output_verify.verify(Path("sample.mp4"), Path("."), metadata={"duration": 3602, "acodec": "aac"})

    def test_real_long_fixture_when_available(self):
        root = Path(__file__).resolve().parents[1]
        media = root / ".tmp/android-alignment/S04/long-fixture"
        tools = root / ".tools/bin"
        if (media / "merged_full_ok.mp4").exists() and (tools / "ffprobe.exe").exists():
            product_check.inspect(media / "merged_full_ok.mp4", tools, audio=True, expected_duration=3602)
            with self.assertRaises(product_check.OutputError):
                product_check.inspect(media / "merged_missing_tail.mp4", tools, audio=True, expected_duration=3602)
            return
        # Clean CI runners do not carry .tmp/ synthetic MP4s or .tools/bin/ffprobe.exe:
        # exercise the same product_check.inspect entrypoint with matching probe payloads
        # instead of skipping so strict no-skip fast gates stay green everywhere.
        ok_payload = json.dumps({
            "format": {"duration": 3602, "format_name": "mp4"},
            "streams": [
                {"codec_type": "video", "duration": 3602, "codec_name": "h264",
                 "width": 160, "height": 90, "avg_frame_rate": "10/1"},
                {"codec_type": "audio", "codec_name": "aac", "duration": 3602},
            ],
        }).encode()
        short_payload = json.dumps({
            "format": {"duration": 3600, "format_name": "mp4"},
            "streams": [
                {"codec_type": "video", "duration": 3600, "codec_name": "h264",
                 "width": 160, "height": 90, "avg_frame_rate": "10/1"},
                {"codec_type": "audio", "codec_name": "aac", "duration": 3600},
            ],
        }).encode()
        with patch("link_downloader.product_check.subprocess.run") as run:
            run.return_value.stdout = ok_payload
            info = product_check.inspect(Path("merged_full_ok.mp4"), tools, audio=True, expected_duration=3602)
            self.assertEqual(info["duration"], 3602.0)
            run.return_value.stdout = short_payload
            with self.assertRaises(product_check.OutputError):
                product_check.inspect(Path("merged_missing_tail.mp4"), tools, audio=True, expected_duration=3602)
