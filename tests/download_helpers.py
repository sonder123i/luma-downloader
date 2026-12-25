"""Deterministic synthetic HTTP fixture server for download engine tests and E01 benchmarks.

Binds 127.0.0.1 only. Patterns are deterministic (no RNG per byte), so SHA-256 is
precomputed independently and every run transfers identical bytes.
"""
from __future__ import annotations

import hashlib
import http.server
import re
import socketserver
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

PATTERN = bytes(((i * 131 + i // 251 + 17) & 0xFF) for i in range(65536))


def pattern_bytes(offset: int, length: int) -> bytes:
    p = PATTERN
    plen = len(p)
    start = offset % plen
    if start + length <= plen:
        return p[start:start + length]
    out = bytearray()
    remaining = length
    pos = start
    while remaining > 0:
        take = min(remaining, plen - pos)
        out.extend(p[pos:pos + take])
        pos = 0
        remaining -= take
    return bytes(out)


def sha256_of_pattern(size: int) -> str:
    h = hashlib.sha256()
    offset = 0
    while offset < size:
        chunk = min(4 * 1024 * 1024, size - offset)
        h.update(pattern_bytes(offset, chunk))
        offset += chunk
    return h.hexdigest()


@dataclass
class SyntheticConfig:
    size: int = 8 * 1024 * 1024
    etag: str = '"fixture-etag-v1"'
    last_modified: str = "Wed, 25 Dec 2026 00:00:00 GMT"
    support_range: bool = True
    ignore_range: bool = False
    bad_content_range: bool = False
    force_status: int | None = None
    per_conn_rate_bps: int = 0
    total_rate_bps: int = 0
    latency_ms: int = 0
    drop_after_bytes: int = 0
    filename: str = "sample.bin"
    mime_type: str = "application/octet-stream"
    html_body: bytes | None = None
    head_disabled: bool = False
    vary_etag_after_requests: int = 0


class SyntheticState:
    def __init__(self, cfg: SyntheticConfig, expected_sha256: str | None = None):
        self.cfg = cfg
        self.expected_sha256 = expected_sha256 or sha256_of_pattern(cfg.size)
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.bytes_sent = 0
        self.active_conns = 0
        self.max_active_conns = 0
        self._total_window_tokens = 0.0
        self._total_last = time.monotonic()
        self.etag_version = 0

    def current_etag(self) -> str:
        with self.lock:
            return self.cfg.etag if not self.etag_version else f'"etag-v{self.etag_version}"'

    def bump_etag(self) -> None:
        with self.lock:
            self.etag_version += 1


class _Handler(http.server.BaseHTTPRequestHandler):
    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionResetError, BrokenPipeError, OSError):
            self.close_connection = True
    protocol_version = "HTTP/1.1"
    server_version = "LumaSynthetic/1.0"

    def log_message(self, *args):  # silence stderr
        pass

    @property
    def state(self) -> SyntheticState:
        return self.server.state  # type: ignore[attr-defined]

    def do_HEAD(self):
        self._serve(True)

    def do_GET(self):
        self._serve(False)

    def _serve(self, is_head: bool):
        cfg = self.state.cfg
        st = self.state
        with st.lock:
            st.requests.append({
                "method": "HEAD" if is_head else "GET",
                "path": self.path,
                "range": self.headers.get("Range") or "",
                "if_range": self.headers.get("If-Range") or "",
            })

        if self.path.startswith("/redirect/"):
            target = self.path[len("/redirect"):]
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if cfg.html_body is not None:
            body = cfg.html_body
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not is_head:
                self.wfile.write(body)
            return

        if cfg.head_disabled and is_head:
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if cfg.force_status is not None:
            self.send_response(cfg.force_status)
            if cfg.force_status == 429:
                self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        size = cfg.size
        range_header = self.headers.get("Range", "")
        status = 200
        start, end = 0, size - 1

        etag = st.current_etag()
        if range_header and not cfg.ignore_range:
            m = re.fullmatch(r"bytes=(\d+)-(\d*)", range_header.strip())
            if m and cfg.support_range:
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
                if start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, size - 1)
                status = 206

        length = end - start + 1
        self.send_response(status)
        ct = cfg.mime_type
        if cfg.bad_content_range and status == 206:
            self.send_header("Content-Range", f"bytes {max(0, start + 1024)}-{end}/{size}")
        elif status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length))
        self.send_header("Content-Type", ct)
        self.send_header("Accept-Ranges", "bytes" if (cfg.support_range and not cfg.ignore_range) else "none")
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", cfg.last_modified)
        from urllib.parse import quote as _quote
        try:
            cfg.filename.encode("ascii")
            cd = f'attachment; filename="{cfg.filename}"'
        except UnicodeEncodeError:
            cd = "attachment; filename*=UTF-8''" + _quote(cfg.filename)
        self.send_header("Content-Disposition", cd)
        self.end_headers()

        self.close_connection = True
        if is_head:
            return

        if cfg.latency_ms:
            time.sleep(cfg.latency_ms / 1000.0)

        with st.lock:
            st.active_conns += 1
            st.max_active_conns = max(st.max_active_conns, st.active_conns)
        sent = 0
        try:
            chunk_size = 64 * 1024
            while sent < length:
                n = min(chunk_size, length - sent)
                data = pattern_bytes(start + sent, n)
                self.wfile.write(data)
                self.wfile.flush()
                sent += n
                with st.lock:
                    st.bytes_sent += n
                if cfg.drop_after_bytes and sent >= cfg.drop_after_bytes:
                    self.close_connection = True
                    try:
                        self.connection.shutdown(2)
                    except OSError:
                        pass
                    return
                if cfg.per_conn_rate_bps:
                    time.sleep(n / cfg.per_conn_rate_bps)
                if cfg.total_rate_bps:
                    # Coarse global pacing via shared lock token bucket.
                    with st.lock:
                        now = time.monotonic()
                        burst = cfg.total_rate_bps * 0.2
                        st._total_window_tokens = min(burst, st._total_window_tokens + (now - st._total_last) * cfg.total_rate_bps)
                        st._total_last = now
                        st._total_window_tokens -= n
                        wait = -st._total_window_tokens / cfg.total_rate_bps if st._total_window_tokens < 0 else 0
                    if wait > 0:
                        time.sleep(min(wait, 0.5))
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with st.lock:
                st.active_conns = max(0, st.active_conns - 1)


class SyntheticHTTPServer:
    def __init__(self, cfg: SyntheticConfig | None = None, expected_sha256: str | None = None):
        self.state = SyntheticState(cfg or SyntheticConfig(), expected_sha256)

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.httpd = Server(("127.0.0.1", 0), _Handler)
        self.httpd.state = self.state
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/files/{self.state.cfg.filename}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()
