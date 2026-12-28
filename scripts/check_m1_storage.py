"""Opt-in M1 Windows checks. Use only fresh temporary directories and loopback."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from link_downloader import queue_publish, stage_cleanup
from link_downloader.downloads.aria2_engine import Aria2Engine
from link_downloader.downloads.context import OpToken, TaskContext
from link_downloader.downloads.models import DownloadRequest, make_plan
from link_downloader.downloads.ratelimit import DualPacer, TokenBucket
from link_downloader.smartlib import organizer
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer
from tests.test_smart_acceptance_matrix import MatrixBase

ROOT = Path(__file__).resolve().parents[1]


class Storage(MatrixBase):
    def test_cross_volume_acl_and_undo(self):
        for i in range(3):
            data = os.urandom(1024 * 1024 + i)
            rid, aid, src = self.ingest_file(f"in/{i}.bin", data, work_key=str(i), title="output")
            with tempfile.TemporaryDirectory(prefix="luma-m1-") as other:
                out = Path(other).resolve()
                self.assertNotEqual(out.stat().st_dev, src.stat().st_dev)
                preview = organizer.preview_organize(self.store, [rid], template="{标题}", base_dir=out)
                dst = Path(preview["items"][0]["target"])
                self.assertEqual(dst.parent, out)

                def acl(action, rule):
                    subprocess.run(["icacls", str(out), action, rule], check=True,
                                   capture_output=True, timeout=5)

                # Everyone, create-files only, no inheritance, fresh empty directory.
                acl("/deny", "*S-1-1-0:(WD)")
                try:
                    with self.assertRaises(PermissionError):
                        (out / "probe").write_bytes(b"x")
                    failed = organizer.execute_organize(self.store, preview, confirmed=True)
                    self.assertEqual(failed["failed"], 1)
                    self.assertTrue(src.read_bytes() == data)
                    self.assertEqual(list(out.iterdir()), [])
                finally:
                    acl("/remove:d", "*S-1-1-0")
                with src.open("rb"):
                    busy = organizer.execute_organize(self.store, preview, confirmed=True)
                    self.assertEqual(busy["failed"], 1)
                    self.assertTrue(src.read_bytes() == data)
                    self.assertFalse(dst.exists(), "locked source left a duplicate")
                moved = organizer.execute_organize(self.store, preview, confirmed=True)
                self.assertEqual(moved["moved"], 1, moved["results"][0].get("error"))
                self.assertFalse(src.exists())
                self.assertTrue(dst.read_bytes() == data)
                self.assertEqual(list(out.iterdir()), [dst])
                undo = organizer.undo_organize(self.store, moved["runId"], confirmed=True)
                self.assertEqual(undo["undone"], 1)
                self.assertTrue(src.read_bytes() == data)
                self.assertEqual(list(out.iterdir()), [])
                self.assertEqual(self.store.get_resource(rid).artifacts[0].locator, str(src))

    def test_external(self):
        binary = next((ROOT / "build/download-engine/e01-tools/win").glob("*/aria2c.exe"))
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(),
                         "be2099c214f63a3cb4954b09a0becd6e2e34660b886d4c898d260febfe9d70c2")
        engine = Aria2Engine(binary)
        try:
            engine.ensure_started(self.root / "rpc")
            for i in range(3):
                out = self.root / str(i)
                out.mkdir()
                size = 1048576 + i
                with SyntheticHTTPServer(SyntheticConfig(size=size, filename="sample.bin")) as srv:
                    for k, policy in enumerate(("rename", "skip", "skip")):
                        product = out / "sample.bin"
                        if k == 2:
                            product.write_bytes(b"user")
                        binding = queue_publish.new_binding()
                        stage_cleanup.reserve_stage(out, binding["name"], binding["token"])
                        req = DownloadRequest(task_id="test", url=srv.url, save_dir=str(out),
                                              filename=product.name, size=size, conflict_policy=policy,
                                              expected_sha256=srv.state.expected_sha256)
                        ctx = TaskContext(task_id="test", attempt=k+1, binding=binding,
                                          pacer=DualPacer(TokenBucket(0), TokenBucket(0)),
                                          op=OpToken(), emit_progress=lambda p: None, auto_retries=0)
                        result = engine.run(req, make_plan(req, size, True, "", "aria2", max_connections=1), ctx)
                        self.assertEqual(result.status, "failed" if k == 2 else "completed", result.error_code)
                        self.assertEqual(list(out.iterdir()), [product])
                        if k == 2:
                            self.assertEqual(result.error_code, "checksum_mismatch")
                            self.assertEqual(product.read_bytes(), b"user")
                        else:
                            self.assertEqual(result.skipped, k == 1)
                            self.assertEqual(bool(result.published_identity), k == 0)
                            self.assertEqual(hashlib.sha256(product.read_bytes()).hexdigest(), req.expected_sha256)
        finally:
            engine.shutdown()


if __name__ == "__main__":
    unittest.main()
