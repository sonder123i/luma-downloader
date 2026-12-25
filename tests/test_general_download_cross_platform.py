"""Cross-platform verification: same fixture content downloaded on Windows native and Android RangeFile produces identical SHA-256."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer

ROOT = Path(__file__).resolve().parents[1]


class CrossPlatformContentTests(unittest.TestCase):
    def test_windows_and_android_range_file_identical_content(self):
        cfg = SyntheticConfig(size=10 * 1024 * 1024 + 321, filename="cross.bin")
        with SyntheticHTTPServer(cfg) as srv, tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="cross-dl-") as td:
            td = Path(td)
            # Windows native engine download
            from link_downloader.downloads.native_engine import NativeEngine
            from link_downloader.downloads.models import DownloadRequest, make_plan
            from link_downloader.downloads.context import OpToken, TaskContext
            from link_downloader.downloads.ratelimit import TokenBucket, DualPacer
            from link_downloader.downloads.transport import loopback_test_resolver
            from link_downloader import queue_publish, stage_cleanup
            b = queue_publish.new_binding()
            stage_cleanup.reserve_stage(td, b["name"], b["token"])
            eng = NativeEngine(resolver=loopback_test_resolver)
            req = DownloadRequest(task_id="x", url=srv.url, save_dir=str(td), filename="win.bin",
                                  part_name="p.part", size=cfg.size, range_supported=True,
                                  expected_sha256=srv.state.expected_sha256)
            plan = make_plan(req, cfg.size, True, '"fixture-etag-v1"', "native", max_connections=1)
            ctx = TaskContext(task_id="x", attempt=1, binding=b, pacer=DualPacer(TokenBucket(0), TokenBucket(0)),
                              op=OpToken(), emit_progress=lambda p: None, auto_retries=1)
            res = eng.run(req, plan, ctx)
            self.assertEqual(res.status, "completed")
            self.assertEqual(res.sha256, srv.state.expected_sha256)

            # Android RangeFile download via javac/java on the same URL
            src = ROOT / "android" / "src" / "app" / "link" / "mobile"
            java_src = td / "app" / "link" / "mobile" / "CrossCheck.java"
            java_src.parent.mkdir(parents=True)
            java_src.write_text('''
package app.link.mobile;
import java.io.*; import java.net.*;
public class CrossCheck {
  public static void main(String[] a) throws Exception {
    File f = new File(a[1]);
    app.link.mobile.RangeFile.download(f, a[0], () -> { HttpURLConnection c=(HttpURLConnection)new URL(a[0]).openConnection(); c.setConnectTimeout(5000); c.setReadTimeout(15000); return c; }, (x,y)->{});
    System.out.println("android-bytes=" + f.length());
  }
}
''', encoding='utf-8')
            classes = td / "classes"
            classes.mkdir()
            subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(classes), str(src / "RangeFile.java"),
                            str(src / "SegmentedRangeDownloader.java"), str(java_src)],
                           check=True, timeout=60)
            out = subprocess.run(["java", "-cp", str(classes), "app.link.mobile.CrossCheck", srv.url, str(td / "android.bin")],
                                 capture_output=True, text=True, check=True, timeout=60)
            from link_downloader.downloads.native_engine import hashlib
            android_sha = hashlib.sha256((td / "android.bin").read_bytes()).hexdigest()
            self.assertEqual(android_sha, res.sha256)
            self.assertIn(f"android-bytes={cfg.size}", out.stdout)


if __name__ == "__main__":
    unittest.main()
