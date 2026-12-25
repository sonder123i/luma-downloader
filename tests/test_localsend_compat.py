"""Offline unit tests for L09 LocalSend v2 compatible sender."""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from link_downloader.lan_sync.localsend_compat import (
    LocalSendClient,
    LocalSendError,
    parse_localsend_peer,
)
from link_downloader.lan_sync.tls import (
    cleanup_temp_dir,
    create_server_ssl_context,
    generate_self_signed_cert,
)


class _MockLocalSendServer:
    def __init__(self, *, mode: str = "ok", use_tls: bool = True) -> None:
        self.mode = mode
        self.use_tls = use_tls
        self.received_bytes: dict[str, bytes] = {}
        self.cancelled: list[str] = []
        self.fingerprint = ""
        self._tls_dir: Path | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> int:
        owner = self

        class _H(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def _reply_json(self, code: int, obj: dict | None = None) -> None:
                raw = json.dumps(obj).encode("utf-8") if obj is not None else b""
                self.send_response(code)
                if raw:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                if raw:
                    self.wfile.write(raw)

            def do_POST(self):  # noqa: N802
                parsed = urlsplit(self.path)
                qs = parse_qs(parsed.query)
                cl = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(cl) if cl > 0 else b""
                if parsed.path == "/api/localsend/v2/register":
                    self._reply_json(200, {
                        "alias": "Mock Phone",
                        "version": "2.0",
                        "deviceType": "mobile",
                        "fingerprint": owner.fingerprint or "c" * 64,
                        "port": owner.port,
                        "protocol": "https" if owner.use_tls else "http",
                    })
                    return
                if parsed.path == "/api/localsend/v2/prepare-upload":
                    if owner.mode == "pin":
                        if (qs.get("pin") or [""])[0] != "1234":
                            self._reply_json(401, {"message": "pin"})
                            return
                    elif owner.mode == "reject":
                        self._reply_json(403, {"message": "rejected"})
                        return
                    elif owner.mode == "busy":
                        self._reply_json(409, {"message": "busy"})
                        return
                    data = json.loads(body.decode("utf-8"))
                    tokens = {fid: f"tok_{fid}" for fid in data["files"]}
                    self._reply_json(200, {"sessionId": "sess_1", "files": tokens})
                    return
                if parsed.path == "/api/localsend/v2/upload":
                    fid = (qs.get("fileId") or [""])[0]
                    tok = (qs.get("token") or [""])[0]
                    if tok != f"tok_{fid}":
                        self._reply_json(403, {})
                        return
                    owner.received_bytes[fid] = body
                    self._reply_json(200, {})
                    return
                if parsed.path == "/api/localsend/v2/cancel":
                    owner.cancelled.append((qs.get("sessionId") or [""])[0])
                    self._reply_json(200, {})
                    return
                self._reply_json(404, {})

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        if self.use_tls:
            cert = generate_self_signed_cert("127.0.0.1")
            self.fingerprint = cert.fingerprint_sha256
            ctx, tls_dir = create_server_ssl_context(cert)
            self._tls_dir = tls_dir
            httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        self._httpd = httpd
        self.port = int(httpd.server_address[1])
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        cleanup_temp_dir(self._tls_dir)
        self._tls_dir = None


class TestLocalSendCompat(unittest.TestCase):
    def test_parse_peer_and_security_guards(self) -> None:
        raw = json.dumps({
            "alias": "Pixel",
            "version": "2.0",
            "deviceType": "mobile",
            "fingerprint": "d" * 64,
            "port": 53317,
            "protocol": "https",
        }).encode("utf-8")
        peer = parse_localsend_peer(raw, "192.168.1.50")
        self.assertIsNotNone(peer)
        assert peer is not None
        self.assertEqual(peer["alias"], "Pixel")
        self.assertIsNone(parse_localsend_peer(raw, "1.1.1.1"))
        self.assertIsNone(parse_localsend_peer(raw, "192.168.1.50", self_fp="d" * 64))

        with self.assertRaises(ValueError):
            LocalSendClient("8.8.8.8", 53317)
        with self.assertRaises(ValueError):
            LocalSendClient("127.0.0.1", 53317, use_https=False)

    def test_https_register_prepare_upload_and_pin_mismatch(self) -> None:
        srv = _MockLocalSendServer(mode="ok", use_tls=True)
        port = srv.start()
        try:
            with TemporaryDirectory() as tmp:
                sample = Path(tmp) / "video.mp4"
                sample.write_bytes(b"hello-localsend-" * 1024)

                # Wrong pinned fingerprint must fail before sending HTTP bytes.
                bad = LocalSendClient("127.0.0.1", port, expected_fingerprint="0" * 64)
                with self.assertRaises(Exception):
                    bad.register()

                client = LocalSendClient("127.0.0.1", port, expected_fingerprint=srv.fingerprint)
                info = client.register()
                self.assertEqual(info["alias"], "Mock Phone")
                prep = client.prepare_upload([sample])
                fid = next(iter(prep["files"]))
                progress = []
                client.upload_file(
                    prep["sessionId"],
                    fid,
                    prep["files"][fid],
                    prep["paths"][fid],
                    on_progress=lambda s, t: progress.append((s, t)),
                )
                self.assertEqual(srv.received_bytes[fid], sample.read_bytes())
                self.assertTrue(progress and progress[-1][0] == progress[-1][1])
                client.cancel(prep["sessionId"])
                self.assertEqual(srv.cancelled, ["sess_1"])
        finally:
            srv.stop()

    def test_pin_reject_and_busy_error_mapping(self) -> None:
        for mode, expected_code in (("pin", "pin_required"), ("reject", "rejected"), ("busy", "busy")):
            srv = _MockLocalSendServer(mode=mode, use_tls=True)
            port = srv.start()
            try:
                with TemporaryDirectory() as tmp:
                    f = Path(tmp) / "a.txt"
                    f.write_text("hi", encoding="utf-8")
                    c = LocalSendClient("127.0.0.1", port, expected_fingerprint=srv.fingerprint)
                    with self.assertRaises(LocalSendError) as ctx:
                        c.prepare_upload([f])
                    self.assertEqual(ctx.exception.code, expected_code)
                    if mode == "pin":
                        ok = c.prepare_upload([f], pin="1234")
                        self.assertEqual(ok["sessionId"], "sess_1")
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main()
