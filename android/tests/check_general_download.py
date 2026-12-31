"""Run pure-JVM general download contract & RangeFile resume checks."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main() -> int:
    from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, pattern_bytes, sha256_of_pattern
    (ROOT / ".tmp").mkdir(exist_ok=True)
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    # Source contract for the Android-specific wiring outside the pure JVM harness.
    compose = ROOT / "android/compose/app/link/mobile"
    shell = (compose / "MainActivity.kt").read_text(encoding="utf-8")
    controller = (compose / "GeneralDownloadController.kt").read_text(encoding="utf-8")
    screen = (compose / "GeneralDownloadScreen.kt").read_text(encoding="utf-8")
    batch_field = screen.partition("value = st.batchInput,")[2].partition("placeholder =")[0]
    if "singleLine = false" not in batch_field:
        raise AssertionError("Batch import must let users enter one file URL per line")
    manager = (src / "GeneralDownloadManager.java").read_text(encoding="utf-8")
    if ("generalController: GeneralDownloadController = androidx.lifecycle.viewmodel.compose.viewModel()" not in shell
            or "generalController.dispose()" in shell or "GeneralDownloadController(context)" in shell
            or "AndroidViewModel(application)" not in controller
            or controller.count("manager.shutdown()") != 1
            or "manager.shutdown()" not in controller.partition("override fun onCleared()")[2]):
        raise AssertionError("Rotation must retain the Activity ViewModel and its running manager")
    if "ST_PAUSED.equals(t.status) && !outcome.pausePersistenceFailed()" not in manager:
        raise AssertionError("A pause request must not mask checkpoint persistence errors")
    tests = ROOT / "android" / "tests"
    fixture = ROOT / "tests" / "fixtures" / "contracts" / "general-download-v1.json"

    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="general-jvm-") as work:
        work = Path(work)
        out = work / "classes"
        out.mkdir()
        sys.path.insert(0, str(tests))
        from jvm_sources import GENERAL_TRANSFER_CORE, java_paths
        files = [
            *java_paths(GENERAL_TRANSFER_CORE),
            tests / "GeneralDownloadChecks.java",
            tests / "GeneralRangeLiveChecks.java",
            tests / "GeneralTransferLiveChecks.java",
        ]
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(out), *map(str, files)], check=True, timeout=120)
        run_dir = work / "run"
        run_dir.mkdir()
        subprocess.run([
            "java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC",
            "-cp", str(out), "app.link.mobile.GeneralDownloadChecks", str(fixture), str(run_dir)
        ], check=True, timeout=60)

        # Live loopback RangeFile resume + corrupt ETag rejection + pause cancel check
        with SyntheticHTTPServer(SyntheticConfig(size=12 * 1024 * 1024, per_conn_rate_bps=16 * 1024 * 1024, filename="android.bin")) as srv:
            subprocess.run([
                "java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC",
                "-cp", str(out), "app.link.mobile.GeneralRangeLiveChecks", srv.url, srv.state.expected_sha256, str(run_dir)
            ], check=True, timeout=90)
            # Stopped connection mid-file: RangeFile must resume cleanly from checkpoint.
            srv2_cfg = SyntheticConfig(size=12 * 1024 * 1024, drop_after_bytes=4 * 1024 * 1024, filename="drop.bin")
            with SyntheticHTTPServer(srv2_cfg) as srv2:
                subprocess.run([
                    "java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC",
                    "-cp", str(out), "app.link.mobile.GeneralRangeLiveChecks", srv2.url, srv2.state.expected_sha256, str(run_dir / "drop"), "drop"
                ], check=True, timeout=90)
        import http.server, threading
        class LoopHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/new-target")
                    self.end_headers()
                    return
                if self.path == "/loop":
                    self.send_response(302)
                    self.send_header("Location", "/loop")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path.startswith("/invalid/"):
                    tag = self.path.split("/")[-1]
                    content_range = {"partial": "bytes 0-3/12", "unknown": "bytes 0-3/*",
                                     "short": "bytes 0-2/4", "huge": "bytes 0-3/" + "9" * 30}
                    self.send_response(200 if tag in ("partial", "empty") else 206)
                    if tag in content_range:
                        self.send_header("Content-Range", content_range[tag])
                    self.send_header("Content-Length", "0" if tag == "empty" else "4")
                    self.end_headers()
                    if tag != "empty":
                        self.wfile.write(b"ABCD")
                    return
                # Serve deterministic pattern of 12 MiB at ~12 MiB/s so pause hits mid-transfer
                body = pattern_bytes(0, 12 * 1024 * 1024)
                rng = self.headers.get("Range", "")
                start = 0
                end = len(body) - 1
                if rng.startswith("bytes="):
                    a = rng[6:].split("-")
                    start = int(a[0])
                    if a[1]: end = int(a[1])
                self.send_response(206 if rng else 200)
                if rng:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", '"fixture-etag-v1"')
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                import time as _t
                chunk = 65536
                pos = start
                while pos <= end:
                    n = min(chunk, end - pos + 1)
                    try:
                        self.wfile.write(pattern_bytes(pos, n))
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        break
                    pos += n
                    if self.path == "/offline" and not rng and pos >= 1048576:
                        self.close_connection = True
                        return
                    _t.sleep(n / (12 * 1024 * 1024))
            def log_message(self, *a): pass

        class LS(http.server.ThreadingHTTPServer):
            daemon_threads = True
        ls = LS(("127.0.0.1", 0), LoopHandler)
        threading.Thread(target=ls.serve_forever, daemon=True).start()
        try:
            subprocess.run([
                "java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC",
                "-cp", str(out), "app.link.mobile.GeneralTransferLiveChecks",
                f"http://127.0.0.1:{ls.server_address[1]}", srv.state.expected_sha256 if 'srv' in locals() else __import__("tests.download_helpers", fromlist=["sha256_of_pattern"]).sha256_of_pattern(12*1024*1024), str(run_dir / "transfer")
            ], check=True, timeout=60)
        finally:
            ls.shutdown(); ls.server_close()
    print("check_general_download: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
