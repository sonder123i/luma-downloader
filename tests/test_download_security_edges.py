"""Security and special-sample edge cases for general HTTP/HTTPS download (E03/E04/Sec)."""
from __future__ import annotations

import hashlib
import http.server
import socketserver
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "download-engine-tests"
TMP.mkdir(parents=True, exist_ok=True)

from link_downloader.downloads.probe import probe_resource, safe_filename
from link_downloader.downloads.transport import open_url
from link_downloader.downloads.errors import DownloadError
from link_downloader.downloads.manager import DownloadManager
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, pattern_bytes


class _MultiHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass

    def _headers_common(self):
        self.send_header("Accept-Ranges", "bytes")

    def do_HEAD(self): self._handle(True)
    def do_GET(self): self._handle(False)

    def _handle(self, is_head):
        srv = self.server
        path = urlsplit(self.path).path
        auth_seen = self.headers.get("Authorization")
        with srv.lock:
            srv.hits.append((path, auth_seen, self.headers.get("Range", "")))
        if path == "/rate":
            self.send_response(429)
            self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/start-redir":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{srv.second_port}/target.bin")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/cd-evil":
            body = b"MZ1234567890"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", 'attachment; filename="../../Windows/System32/evil.exe"')
            self.end_headers()
            if not is_head:
                self.wfile.write(body)
            return
        # default binary 1 MiB
        body = bytes((i % 127 for i in range(256 * 1024)))
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self._headers_common()
        self.end_headers()
        if not is_head:
            self.wfile.write(body)


class TwoServer:
    def __init__(self):
        class S(http.server.ThreadingHTTPServer):
            daemon_threads = True
        self.s1 = S(("127.0.0.1", 0), _MultiHandler)
        self.s2 = S(("127.0.0.1", 0), _MultiHandler)
        self.s1.hits = []
        self.s2.hits = []
        self.s1.lock = threading.Lock()
        self.s2.lock = threading.Lock()
        self.s1.second_port = self.s2.server_address[1]
        self.s2.second_port = self.s1.server_address[1]
        self.s1.hits_shared = self.s1.hits
        self.s1.hits = self.s2.hits = []
        self.t1 = threading.Thread(target=self.s1.serve_forever, daemon=True)
        self.t2 = threading.Thread(target=self.s2.serve_forever, daemon=True)

    def __enter__(self):
        self.t1.start(); self.t2.start()
        return self

    def __exit__(self, *a):
        self.s1.shutdown(); self.s2.shutdown()
        self.s1.server_close(); self.s2.server_close()


def test_resolver(url):
    from link_downloader.downloads.transport import loopback_test_resolver
    return loopback_test_resolver(url)


class SecurityEdgeTests(unittest.TestCase):
    def test_429_rate_limited_with_retry_after(self):
        with TwoServer() as two:
            with self.assertRaises(DownloadError) as ctx:
                probe_resource(f"http://127.0.0.1:{two.s1.server_address[1]}/rate", resolver=test_resolver)
            self.assertEqual(ctx.exception.code, "rate_limited")
            self.assertTrue(ctx.exception.retryable)

    def test_cross_origin_redirect_strips_authorization(self):
        with TwoServer() as two:
            p1 = two.s1.server_address[1]
            p2 = two.s2.server_address[1]
            url = f"http://127.0.0.1:{p1}/start-redir"
            # Use a custom resolver that treats both 127.0.0.1 origins (different ports count as cross-origin) and tracks auth
            seen = []
            def res(u):
                # resolve loopback only for this test
                return (urlsplit(u).hostname, urlsplit(u).port), ((socketserver.socket.AF_INET, (urlsplit(u).hostname, urlsplit(u).port)),)
            # capture via open_url monkeypatch? Simply wrap open_url to record Authorization sent:
            orig_open = __import__("link_downloader.downloads.transport", fromlist=["open_url"]).open_url
            import link_downloader.downloads.transport as tr
            orig_putheader = __import__("http.client", fromlist=["HTTPConnection"]).HTTPConnection.putheader
            def spy_putheader(self, keyword, *args):
                if keyword.lower() == "authorization":
                    seen.append(getattr(self, "port", None))
                return orig_putheader(self, keyword, *args)
            __import__("http.client", fromlist=["HTTPConnection"]).HTTPConnection.putheader = spy_putheader
            try:
                resp, final_url, origin = tr.open_url(url, headers={"Authorization": "Bearer {{SECRET_wlrf2s6m}}"}, resolver=test_resolver)
                resp.close()
            finally:
                __import__("http.client", fromlist=["HTTPConnection"]).HTTPConnection.putheader = orig_putheader
            self.assertEqual(origin[2], p2)
            self.assertEqual(len(seen), 1, f"Authorization sent more than once on cross-origin redirect: {seen}")

    def test_malicious_disposition_filename_cannot_escape(self):
        with TwoServer() as two:
            p1 = two.s1.server_address[1]
            info = probe_resource(f"http://127.0.0.1:{p1}/cd-evil", resolver=test_resolver)
            self.assertNotIn("/", info.filename)
            self.assertNotIn("\\", info.filename)
            self.assertNotIn("..", info.filename)
            self.assertTrue(info.filename.lower().endswith(".exe"))

    def test_duplicate_active_task_and_arbitrary_local_path_rejected(self):
        with tempfile.TemporaryDirectory(dir=TMP) as td:
            td = Path(td)
            mgr = DownloadManager(td / "data", save_dir=str(td / "out"))
            try:
                mgr.create_tasks([{"url": "https://example.com/same.zip"}])
                with self.assertRaises(DownloadError):
                    mgr.create_tasks([{"url": "https://example.com/same.zip"}])
                for bad in ("file:///C:/a.zip", "ftp://example.com/a.zip", "https://user:pass@example.com/a.zip"):
                    with self.assertRaises(DownloadError):
                        mgr.create_tasks([{"url": bad}])
            finally:
                mgr.shutdown()


if __name__ == "__main__":
    unittest.main()
