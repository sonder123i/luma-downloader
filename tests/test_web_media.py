"""Offline acceptance for public web-media inspection and selected downloads.

Task #71.  The real worker transport is exercised in a subprocess against a
loopback HTTP fixture.  The only production seam replaced in that subprocess is
``link_downloader.web_media.resolve_public_host``: the fixture maps otherwise
public fixture host names to the loopback server, so every connection still
goes through the real HTTP client, TLS setup, header handling and size checks.
No request ever leaves this machine.

The suite also covers the unified entry button routing, the queue's new
``download_web_media`` operation, history bindings (several tasks under one
web-page history record) and restart read-back from a fresh process.
"""

from __future__ import annotations

import http.server
import json
import os
import socket
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ACCEPT = ROOT / ".tmp" / "web-media-71-acceptance"
ACCEPT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.history import HistoryStore  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None

PAGE_HOST = "page.test"
OTHER_HOST = "other.test"
AUDIO_HOST = "audio.test"
CDN_HOST = "cdn.other.test"
HOSTS = (PAGE_HOST, OTHER_HOST, AUDIO_HOST, CDN_HOST)

HTML_LIMIT = 1024 * 1024
MEDIA_LIMIT = 256 * 1024 * 1024
# Small values injected into the worker child so the local fixture only has to
# send a few bytes to prove the header and streaming checks fire in time.
SMALL_HTML_LIMIT = 64
SMALL_MEDIA_LIMIT = 1024


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])


def _scratch(prefix):
    return tempfile.mkdtemp(prefix=prefix, dir=str(ACCEPT))


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _APP is not None:
            _APP.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    if _APP is not None:
        _APP.processEvents()
    return bool(predicate())


# ---------------------------------------------------------------------------
# Loopback HTTP fixture
# ---------------------------------------------------------------------------


class Route:
    def __init__(
        self,
        *,
        body: bytes = b"",
        content_type: str | None = "text/html; charset=utf-8",
        status: int = 200,
        location: str | None = None,
        headers: dict | None = None,
        declared_length: int | None = None,
        chunks: list | None = None,
        content_encoding: str | None = None,
        wait_close: bool = False,
    ):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.headers = dict(headers or {})
        self.declared_length = declared_length
        self.chunks = chunks
        self.content_encoding = content_encoding
        self.wait_close = wait_close


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - http.server contract
        fixture = self.server.fixture
        fixture.requests.append(
            {
                "path": self.path,
                "host": self.headers.get("Host"),
                "cookie": self.headers.get("Cookie"),
                "authorization": self.headers.get("Authorization"),
                "referer": self.headers.get("Referer"),
                "range": self.headers.get("Range"),
            }
        )
        path = urlsplit(self.path).path
        route = fixture.routes.get(path)
        if route is None:
            self._send(404, b"", "text/plain", None, {}, None, None)
            return
        if route.location is not None:
            self._send(route.status if route.status != 200 else 302,
                       b"", None, route.location, route.headers, 0, None)
            return
        body = route.body
        self.send_response(route.status)
        if route.content_type:
            self.send_header("Content-Type", route.content_type)
        if route.content_encoding:
            self.send_header("Content-Encoding", route.content_encoding)
        for key, value in route.headers.items():
            self.send_header(key, value)
        self.send_header("Connection", "close")
        if route.chunks is not None:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for chunk in route.chunks:
                    self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii"))
                    self.wfile.write(chunk)
                    self.wfile.write(b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                pass
        else:
            length = route.declared_length if route.declared_length is not None else len(body)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if body:
                try:
                    self.wfile.write(body)
                except OSError:
                    pass
        if route.wait_close:
            self.connection.settimeout(5)
            try:
                while self.connection.recv(65536):
                    pass
                fixture.closed.add(path)
            except socket.timeout:
                pass
            except OSError:
                # A client that closes without draining the body may reset the
                # connection on Windows; that still counts as a timely close.
                fixture.closed.add(path)
        self.close_connection = True

    def _send(self, status, body, content_type, location, headers, length, encoding):
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        if location:
            self.send_header("Location", location)
        if encoding:
            self.send_header("Content-Encoding", encoding)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(body) if length is None else length))
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except OSError:
                pass
        self.close_connection = True

    def log_message(self, _format, *_args):
        pass


class MediaServer:
    def __init__(self):
        self.routes = {}
        self.requests = []
        self.closed = set()
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
        self.httpd.fixture = self
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def paths(self):
        return [item["path"] for item in self.requests]


class SniCapture:
    """Accept one TLS ClientHello and remember its SNI name."""

    def __init__(self):
        self.sni = None
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(1)
        self.port = self.socket.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        try:
            connection, _ = self.socket.accept()
        except OSError:
            return
        try:
            data = connection.recv(8192)
            self.sni = _client_hello_sni(data)
        finally:
            connection.close()

    def close(self):
        self.socket.close()
        self.thread.join(timeout=5)


def _client_hello_sni(data):
    """Extract the server_name extension from a TLS ClientHello."""
    try:
        if len(data) < 5 or data[0] != 0x16:
            return None
        offset = 5 + 4 + 2 + 32
        session = data[offset]
        offset += 1 + session
        suites = int.from_bytes(data[offset:offset + 2], "big")
        offset += 2 + suites
        compression = data[offset]
        offset += 1 + compression
        total = int.from_bytes(data[offset:offset + 2], "big")
        offset += 2
        end = min(len(data), offset + total)
        while offset + 4 <= end:
            kind = int.from_bytes(data[offset:offset + 2], "big")
            size = int.from_bytes(data[offset + 2:offset + 4], "big")
            body = data[offset + 4:offset + 4 + size]
            offset += 4 + size
            if kind != 0:
                continue
            position = 2
            while position + 3 <= len(body):
                name_type = body[position]
                name_size = int.from_bytes(body[position + 1:position + 3], "big")
                name = body[position + 3:position + 3 + name_size]
                if name_type == 0:
                    return name.decode("ascii")
                position += 3 + name_size
        return None
    except (IndexError, ValueError):
        return None


VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40
AUDIO_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + bytes(range(256)) * 20
WEBM_BYTES = b"\x1aE\xdf\xa3" + bytes(range(256)) * 10
OGG_BYTES = b"OggS" + bytes(range(256)) * 10


BASE_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>示例 页面</title>
<base href="http://{base}/"></head>
<body>
<video src="/media/clip.mp4" title="演示视频"></video>
<video><source src="/media/alt.webm" type="video/webm"></video>
<audio src="/media/song.mp3" title="演示音频"></audio>
<audio><source src="/media/voice.ogg"></audio>
<video src="/media/clip.mp4#t=10"></video>
<video src="/media/clip.mp4?token=secret"></video>
<video src="https://{other}/media/cross.mp4"></video>
<a href="/media/link.mp4">下载</a>
<img src="/media/pic.mp4">
<iframe src="/media/frame.mp4"></iframe>
<script type="text/javascript">var media = "/media/script.mp4";</script>
<video src="/media/noext"></video>
<video src="/media/stream.m3u8"></video>
<video src="//{cdn}/media/proto.mp4"></video>
<video src="http://{page}:8080/media/port.mp4"></video>
<video src="https://user:pw@{page}/media/auth.mp4"></video>
<video src="media/relative.mp4"></video>
</body></html>
"""

BASIC_ENTRIES = [
    (1, f"http://{PAGE_HOST}/media/clip.mp4", "video"),
    (2, f"http://{PAGE_HOST}/media/alt.webm", "video"),
    (3, f"http://{PAGE_HOST}/media/song.mp3", "audio"),
    (4, f"http://{PAGE_HOST}/media/voice.ogg", "audio"),
    (5, f"http://{PAGE_HOST}/page/media/relative.mp4", "video"),
]

_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("WEB_MEDIA_TEST_MAP", "{}"))
original = wm.resolve_public_host


def _seed():
    try:
        return original(SEED_IP, 80)
    except Exception:
        pass
    real = socket.getaddrinfo

    def seeded(host, port, *args, **kwargs):
        return real(SEED_IP if host == "seed.public.test" else host, port, *args, **kwargs)

    socket.getaddrinfo = seeded
    try:
        return original("seed.public.test", 80)
    finally:
        socket.getaddrinfo = real


def _clone(value, ip, port):
    if isinstance(value, str):
        return value.replace(SEED_IP, ip)
    if isinstance(value, bytes):
        return value.replace(SEED_IP.encode(), ip.encode())
    if isinstance(value, tuple):
        return tuple(_clone(item, ip, port) for item in value)
    if isinstance(value, list):
        return [_clone(item, ip, port) for item in value]
    if isinstance(value, dict):
        return {key: _clone(item, ip, port) for key, item in value.items()}
    if isinstance(value, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return ipaddress.ip_address(ip)
    if isinstance(value, int) and not isinstance(value, bool) and value == 80:
        return port
    return value


_seed_value = [None]


def fake(host, port):
    key = str(host).lower()
    if key in mapping:
        if _seed_value[0] is None:
            _seed_value[0] = _seed()
        return _clone(_seed_value[0], "127.0.0.1", int(mapping[key]))
    return original(host, port)


wm.resolve_public_host = fake

limits = json.loads(os.environ.get("WEB_MEDIA_TEST_LIMITS", "{}"))
for _name, _value in limits.items():
    setattr(wm, _name, int(_value))

from link_downloader.worker import main

main()
"""


# ---------------------------------------------------------------------------
# Worker transport tests
# ---------------------------------------------------------------------------


class WebMediaWorkerTest(unittest.TestCase):
    def setUp(self):
        self.server = MediaServer()
        self.addCleanup(self.server.close)
        self.temp = Path(_scratch("web-media-worker-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self._routes()

    def _routes(self):
        page = self.server.routes
        page["/page/basic"] = Route(
            body=BASE_HTML.format(
                base="base.ignored.test", other=OTHER_HOST, cdn=CDN_HOST, page=PAGE_HOST
            ).encode("utf-8")
        )
        page["/media/clip.mp4"] = Route(body=VIDEO_BYTES, content_type="video/mp4")
        page["/media/alt.webm"] = Route(body=WEBM_BYTES, content_type="video/webm")
        page["/media/song.mp3"] = Route(body=AUDIO_BYTES, content_type="audio/mpeg")
        page["/media/voice.ogg"] = Route(body=OGG_BYTES, content_type="audio/ogg")
        page["/page/media/relative.mp4"] = Route(body=VIDEO_BYTES, content_type="video/mp4")
        page["/media/mismatch.mp4"] = Route(body=VIDEO_BYTES, content_type="text/html")
        page["/media/huge.mp4"] = Route(
            body=b"", content_type="video/mp4", declared_length=MEDIA_LIMIT + 1
        )
        page["/page/moved"] = Route(location="/page/basic")
        page["/page/away"] = Route(location=f"http://{OTHER_HOST}/page/basic")
        page["/page/to-loopback"] = Route(location="http://127.0.0.1/page/basic")
        page["/page/nomedia"] = Route(
            body="<html><head><title>空白页</title></head><body><p>no media</p></body></html>".encode("utf-8")
        )
        page["/page/plain"] = Route(
            body=b'<html><video src="/media/clip.mp4"></video></html>',
            content_type="text/plain",
        )
        page["/page/video-type"] = Route(
            body=b'<html><video src="/media/clip.mp4"></video></html>',
            content_type="video/mp4",
        )
        page["/page/big"] = Route(
            body=(
                b"<html><body>"
                + b"x" * HTML_LIMIT
                + b'<video src="/media/clip.mp4"></video></body></html>'
            ),
            content_type="text/html; charset=utf-8",
        )
        exact = b'<html><body><video src="/media/clip.mp4"></video>'
        exact += b" " * (HTML_LIMIT - len(exact))
        self.assertEqual(len(exact), HTML_LIMIT)
        page["/page/exact"] = Route(body=exact)
        video_tags = "".join(f'<video src="/media/{n}.mp4"></video>' for n in range(60))
        page["/page/many"] = Route(body=f"<html><body>{video_tags}</body></html>".encode())
        page["/page/charset-gbk"] = Route(
            body=(
                '<html><head><title>中文标题</title></head><body>'
                '<video src="/media/clip.mp4"></video></body></html>'
            ).encode("gbk"),
            content_type="text/html; charset=gbk",
        )
        page["/page/meta-charset"] = Route(
            body=(
                '<html><head><meta charset="utf-8"><title>元字符集</title></head>'
                '<body><video src="/media/clip.mp4"></video></body></html>'
            ).encode("utf-8"),
            content_type="text/html",
        )
        declared = b'<html><body><video src="/media/clip.mp4"></video></body></html>'
        for status in (401, 403, 404):
            page[f"/page/status-{status}"] = Route(body=declared, status=status)
        page["/page/pseudo-html"] = Route(
            body=declared, content_type="text/html-fake"
        )
        small_page = b'<video src="/media/x.mp4"></video>'
        small_page += b" " * (SMALL_HTML_LIMIT + 1 - len(small_page))
        self.assertEqual(len(small_page), SMALL_HTML_LIMIT + 1)
        page["/page/small-over-header"] = Route(body=small_page, wait_close=True)
        page["/page/small-over-stream"] = Route(chunks=[small_page], wait_close=True)
        page["/media/absent.mp4"] = Route(
            body=VIDEO_BYTES, content_type="video/mp4", status=404
        )
        page["/media/partial.mp4"] = Route(
            body=VIDEO_BYTES, content_type="video/mp4", status=206
        )
        page["/media/compressed.mp4"] = Route(
            body=VIDEO_BYTES, content_type="video/mp4", content_encoding="gzip"
        )
        small_media = b"m" * (SMALL_MEDIA_LIMIT + 1)
        page["/media/small-over-header.mp4"] = Route(
            body=small_media, content_type="video/mp4", wait_close=True
        )
        page["/media/small-over-stream.mp4"] = Route(
            chunks=[small_media], content_type="video/mp4", wait_close=True
        )

    # -- helpers ---------------------------------------------------------
    def mapping(self):
        return {host: self.server.port for host in HOSTS}

    def run_worker(self, request, *, inject=True, timeout=90, extra_env=None,
                   mapping_override=None, limits=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        # The transport must ignore the environment's proxy for its own
        # connections; these values would break a proxy-honouring client.
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["ALL_PROXY"] = "http://127.0.0.1:9"
        env["NO_PROXY"] = "127.0.0.1,localhost"
        if inject:
            env["WEB_MEDIA_TEST_MAP"] = json.dumps(mapping_override or self.mapping())
            if limits:
                env["WEB_MEDIA_TEST_LIMITS"] = json.dumps(limits)
        else:
            env.pop("WEB_MEDIA_TEST_MAP", None)
        env.update(extra_env or {})
        completed = subprocess.run(
            [sys.executable, "-c", _RUNNER],
            cwd=str(ROOT),
            input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=env,
        )
        frames = []
        for line in completed.stdout.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line:
                try:
                    frames.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        self.last_stderr = completed.stderr.decode("utf-8", "replace")
        self.last_frames = frames
        kinds = [frame.get("kind") for frame in frames]
        self.assertIn("ready", kinds, (frames, self.last_stderr))
        outcomes = [frame for frame in frames if frame.get("kind") in {"result", "error"}]
        self.assertEqual(len(outcomes), 1, (frames, self.last_stderr))
        return outcomes[0]

    def inspect(self, url, **kwargs):
        return self.run_worker({"operation": "inspect_web_media", "url": url}, **kwargs)

    def download(self, url, *, name="stage", **kwargs):
        stage = self.temp / name
        stage.mkdir(parents=True, exist_ok=True)
        outcome = self.run_worker(
            {"operation": "download_web_media", "url": url, "stage": str(stage),
             "height": None},
            **kwargs,
        )
        return outcome, stage

    def assert_no_leak(self, text):
        lowered = text.lower()
        for needle in ("page.test", "other.test", "token=", "secret", "http://", "https://"):
            self.assertNotIn(needle, lowered, text)

    # -- inspection ------------------------------------------------------
    def test_inspect_returns_tagged_ordered_deduplicated_entries(self):
        outcome = self.inspect(f"http://{PAGE_HOST}/page/basic")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("title"), "示例 页面")
        entries = outcome["entries"]
        self.assertEqual(
            [(item["index"], item["url"], item["media_kind"]) for item in entries],
            BASIC_ENTRIES,
        )
        for item in entries:
            self.assertEqual(item["index"], entries.index(item) + 1)
            parsed = urlsplit(item["url"])
            self.assertEqual(parsed.scheme, "http")
            self.assertEqual(parsed.hostname, PAGE_HOST)
            self.assertIsNone(parsed.port)
            self.assertEqual(parsed.query, "")
            self.assertEqual(parsed.fragment, "")
            self.assertTrue(isinstance(item["title"], str) and item["title"].strip())
            self.assertNotIn("<", item["title"])
        # Only the page itself may be read while nothing is selected.
        self.assertEqual(self.server.paths(), ["/page/basic"])
        request = self.server.requests[0]
        self.assertEqual(request["host"], PAGE_HOST)
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_inspect_keeps_ordinary_page_query_but_never_media_query(self):
        outcome = self.inspect(f"http://{PAGE_HOST}/page/basic?id=7&ok=1")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(
            [item["url"] for item in outcome["entries"]],
            [url for _index, url, _kind in BASIC_ENTRIES],
        )
        self.assertEqual(self.server.paths(), ["/page/basic?id=7&ok=1"])

    def test_inspect_decodes_declared_and_meta_charsets(self):
        gbk = self.inspect(f"http://{PAGE_HOST}/page/charset-gbk")
        self.assertEqual(gbk["kind"], "result", gbk)
        self.assertEqual(gbk["title"], "中文标题")
        meta = self.inspect(f"http://{PAGE_HOST}/page/meta-charset")
        self.assertEqual(meta["kind"], "result", meta)
        self.assertEqual(meta["title"], "元字符集")

    def test_inspect_reports_no_media_and_non_html_with_fixed_text(self):
        empty = self.inspect(f"http://{PAGE_HOST}/page/nomedia")
        if empty["kind"] == "error":
            self.assertTrue(empty["text"].strip())
            self.assert_no_leak(empty["text"])
        else:
            # An empty page is still a successful scan; the entry page turns it
            # into a clear "nothing found" message.
            self.assertEqual(empty["kind"], "result", empty)
            self.assertEqual(empty["entries"], [])
        plain = self.inspect(f"http://{PAGE_HOST}/page/plain")
        self.assertEqual(plain["kind"], "error")
        self.assert_no_leak(plain["text"])
        video_type = self.inspect(f"http://{PAGE_HOST}/page/video-type")
        self.assertEqual(video_type["kind"], "error")
        self.assert_no_leak(video_type["text"])
        # Same failure, same text: no source response is echoed.
        again = self.inspect(f"http://{PAGE_HOST}/page/plain")
        self.assertEqual(again["text"], plain["text"])

    def test_inspect_enforces_html_size_limit(self):
        big = self.inspect(f"http://{PAGE_HOST}/page/big")
        self.assertEqual(big["kind"], "error", big)
        self.assert_no_leak(big["text"])
        exact = self.inspect(f"http://{PAGE_HOST}/page/exact")
        self.assertEqual(exact["kind"], "result", exact)

    def test_http_error_status_is_not_treated_as_a_page(self):
        for status in (401, 403):
            outcome = self.inspect(f"http://{PAGE_HOST}/page/status-{status}")
            self.assertEqual(outcome["kind"], "error", (status, outcome))
            self.assertIn("受限", outcome["text"])
            self.assert_no_leak(outcome["text"])
        not_found = self.inspect(f"http://{PAGE_HOST}/page/status-404")
        self.assertEqual(not_found["kind"], "error", not_found)
        self.assert_no_leak(not_found["text"])
        self.assertEqual(
            self.server.paths(),
            ["/page/status-401", "/page/status-403", "/page/status-404"],
        )

    def test_pseudo_html_media_type_is_rejected(self):
        outcome = self.inspect(f"http://{PAGE_HOST}/page/pseudo-html")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_leak(outcome["text"])

    def test_small_html_limit_fails_from_header_and_stream(self):
        for path, route in (
            ("/page/small-over-header", "/page/small-over-header"),
            ("/page/small-over-stream", "/page/small-over-stream"),
        ):
            started = time.monotonic()
            outcome = self.inspect(
                f"http://{PAGE_HOST}{path}", limits={"HTML_LIMIT": SMALL_HTML_LIMIT}
            )
            self.assertEqual(outcome["kind"], "error", (path, outcome))
            self.assertLess(time.monotonic() - started, 10)
            self.assertTrue(
                wait_until(lambda: route in self.server.closed, 6),
                f"client did not close {path}",
            )

    def test_media_http_error_and_unsolicited_partial_are_rejected(self):
        for path in ("/media/absent.mp4", "/media/partial.mp4"):
            outcome, stage = self.download(f"http://{PAGE_HOST}{path}", name=path[7:-4])
            self.assertEqual(outcome["kind"], "error", (path, outcome))
            self.assert_no_leak(outcome["text"])
            self.assertEqual(list(stage.rglob("*")), [], path)
        for request in self.server.requests:
            self.assertIsNone(request["range"], request["path"])

    def test_compressed_media_response_is_rejected(self):
        outcome, stage = self.download(
            f"http://{PAGE_HOST}/media/compressed.mp4", name="compressed-stage"
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])

    def test_small_media_limit_fails_from_header_and_single_chunk(self):
        for path in ("/media/small-over-header.mp4", "/media/small-over-stream.mp4"):
            started = time.monotonic()
            outcome, stage = self.download(
                f"http://{PAGE_HOST}{path}",
                name=path.strip("/").replace("/", "-").replace(".", "-"),
                limits={"MEDIA_LIMIT": SMALL_MEDIA_LIMIT},
            )
            self.assertEqual(outcome["kind"], "error", (path, outcome))
            self.assertLess(time.monotonic() - started, 10)
            self.assertEqual(list(stage.rglob("*")), [], path)
            self.assertTrue(
                wait_until(lambda: path in self.server.closed, 6),
                f"client did not close {path}",
            )

    def test_inspect_caps_entries_at_fifty(self):
        outcome = self.inspect(f"http://{PAGE_HOST}/page/many")
        self.assertEqual(outcome["kind"], "result", outcome)
        entries = outcome["entries"]
        self.assertEqual(len(entries), 50)
        self.assertEqual([item["index"] for item in entries], list(range(1, 51)))
        self.assertEqual(entries[0]["url"], f"http://{PAGE_HOST}/media/0.mp4")
        self.assertEqual(entries[-1]["url"], f"http://{PAGE_HOST}/media/49.mp4")

    def test_same_origin_redirect_resolves_against_final_url(self):
        outcome = self.inspect(f"http://{PAGE_HOST}/page/moved")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(
            [item["url"] for item in outcome["entries"]],
            [url for _index, url, _kind in BASIC_ENTRIES],
        )
        self.assertEqual(self.server.paths(), ["/page/moved", "/page/basic"])

    def test_cross_origin_and_downgrade_redirects_are_rejected(self):
        away = self.inspect(f"http://{PAGE_HOST}/page/away")
        self.assertEqual(away["kind"], "error", away)
        self.assert_no_leak(away["text"])
        self.assertEqual(self.server.paths(), ["/page/away"])
        loop = self.inspect(f"http://{PAGE_HOST}/page/to-loopback")
        self.assertEqual(loop["kind"], "error", loop)
        self.assertEqual(self.server.paths(), ["/page/away", "/page/to-loopback"])

    def test_non_public_and_malformed_addresses_are_rejected_before_connect(self):
        addresses = [
            "http://127.0.0.1/page/basic",
            "http://10.0.0.1/page/basic",
            "http://192.168.1.1/page/basic",
            "http://169.254.1.1/page/basic",
            "http://0.0.0.0/page/basic",
            "http://[::1]/page/basic",
            "http://[fe80::1]/page/basic",
            f"http://user:pw@{PAGE_HOST}/page/basic",
            f"http://{PAGE_HOST}:/page/basic",
            f"http://{PAGE_HOST}:8080/page/basic",
            "http://页面.test/page/basic",
        ]
        for address in addresses:
            outcome = self.inspect(address, inject=False)
            self.assertEqual(outcome["kind"], "error", (address, outcome))
            self.assert_no_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_https_verifies_the_original_host(self):
        # The fixture speaks plain HTTP; a TLS client must fail the handshake
        # for page.test instead of silently downgrading to HTTP.
        outcome = self.inspect(f"https://{PAGE_HOST}/page/basic")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_https_sni_names_the_original_host_not_the_validated_address(self):
        capture = SniCapture()
        self.addCleanup(capture.close)
        mapping = dict(self.mapping())
        mapping[PAGE_HOST] = capture.port
        outcome = self.run_worker(
            {"operation": "inspect_web_media", "url": f"https://{PAGE_HOST}/page/basic"},
            mapping_override=mapping,
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_leak(outcome["text"])
        self.assertEqual(capture.sni, PAGE_HOST)

    # -- downloads -------------------------------------------------------
    def test_selected_video_download_matches_bytes_and_uses_host_header(self):
        outcome, stage = self.download(
            f"http://{PAGE_HOST}/media/clip.mp4", name="video-stage"
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        filename = outcome["filename"]
        self.assertEqual(Path(filename).name, filename)
        saved = stage / filename
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), VIDEO_BYTES)
        self.assertEqual(self.server.paths(), ["/media/clip.mp4"])
        self.assertTrue(
            any(frame.get("kind") == "progress" for frame in self.last_frames),
            self.last_frames,
        )
        request = self.server.requests[0]
        self.assertEqual(request["host"], PAGE_HOST)
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_selected_audio_download_is_supported(self):
        outcome, stage = self.download(f"http://{PAGE_HOST}/media/song.mp3", name="audio-stage")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertTrue((stage / outcome["filename"]).is_file())
        self.assertEqual((stage / outcome["filename"]).read_bytes(), AUDIO_BYTES)

    def test_media_content_type_mismatch_and_http_error_fail_cleanly(self):
        mismatch, stage = self.download(
            f"http://{PAGE_HOST}/media/mismatch.mp4", name="mismatch-stage"
        )
        self.assertEqual(mismatch["kind"], "error", mismatch)
        self.assert_no_leak(mismatch["text"])
        self.assertFalse(any(p.is_file() for p in stage.rglob("*")))
        missing, _stage = self.download(
            f"http://{PAGE_HOST}/media/missing.mp4", name="missing-stage"
        )
        self.assertEqual(missing["kind"], "error", missing)
        self.assert_no_leak(missing["text"])

    def test_media_size_header_limit_is_enforced(self):
        started = time.monotonic()
        outcome, _stage = self.download(
            f"http://{PAGE_HOST}/media/huge.mp4", name="huge-stage"
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_leak(outcome["text"])
        self.assertLess(time.monotonic() - started, 20)

    def test_media_download_rejects_non_public_address(self):
        outcome, _stage = self.download(
            "http://127.0.0.1/media/clip.mp4", name="loopback-stage", inject=False
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(self.server.requests, [])

    def test_media_download_rejects_a_query_string(self):
        outcome, _stage = self.download(
            f"http://{PAGE_HOST}/media/clip.mp4?token=secret", name="query-stage"
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    # -- resolver seam ---------------------------------------------------
    def test_resolve_public_host_rejects_non_public_literals(self):
        from link_downloader import web_media

        for host in (
            "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.1.1",
            "0.0.0.0", "224.0.0.1", "255.255.255.255", "::1", "fc00::1", "fe80::1",
        ):
            self.assertIsNone(web_media.resolve_public_host(host, 80), host)
        self.assertTrue(web_media.resolve_public_host("93.184.216.34", 80))

    def test_resolve_public_host_rejects_mixed_public_and_private_answers(self):
        from link_downloader import web_media

        def addrinfos(host, port, *args, **kwargs):
            family = socket.AF_INET
            return [
                (family, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
                (family, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
            ]

        with mock.patch("socket.getaddrinfo", addrinfos):
            self.assertIsNone(web_media.resolve_public_host("mixed.test", 80))

    def test_https_to_http_redirect_is_rejected_without_a_request(self):
        # No trusted TLS fixture is available offline; exercise the redirect
        # guard directly. The same check runs on every hop in the worker.
        from link_downloader import web_media

        current = web_media._parse_target(
            f"https://{PAGE_HOST}/page/start",
            allow_query=True,
            message=web_media.INVALID_PAGE,
        )
        response = type("Response", (), {"headers": {"location": f"http://{PAGE_HOST}/page/next"}})()
        with self.assertRaises(web_media.WebMediaError):
            web_media._redirect_target(current, response, allow_query=True, page=True)
        response.headers["location"] = f"https://{PAGE_HOST}/page/next"
        following = web_media._redirect_target(
            current, response, allow_query=True, page=True
        )
        self.assertEqual(following.scheme, "https")

    def test_heavy_streaming_media_limit(self):
        if os.environ.get("WEB_MEDIA_HEAVY_TESTS") != "1":
            self.skipTest("set WEB_MEDIA_HEAVY_TESTS=1 to transfer 256 MiB")
        chunk = b"z" * (1024 * 1024)
        self.server.routes["/media/stream.mp4"] = Route(
            content_type="video/mp4", chunks=[chunk] * 257
        )
        outcome, _stage = self.download(
            f"http://{PAGE_HOST}/media/stream.mp4", name="stream-stage", timeout=300
        )
        self.assertEqual(outcome["kind"], "error", outcome)


# ---------------------------------------------------------------------------
# Queue operation
# ---------------------------------------------------------------------------


class QueueWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.active = False

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append(
            {"operation": operation, "url": url, "directory": directory, "height": height}
        )
        self.active = True

    def cancel(self):
        self.cancels += 1
        self.active = False
        self.completed.emit({"kind": "cancelled"})

    def finish(self, outcome):
        self.active = False
        self.completed.emit(outcome)


class VideoQueueWebMediaTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("web-media-queue-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.worker = QueueWorker()
        self.queue = VideoQueue(self.temp, worker=self.worker)
        self.addCleanup(self.close)

    def close(self):
        try:
            self.queue.shutdown()
        finally:
            self.queue.lock.unlock()
            self.queue.deleteLater()
            if _APP is not None:
                _APP.processEvents()

    def test_web_media_task_persists_only_its_operation_and_dispatches_it(self):
        legacy = self.queue.enqueue(
            url="https://video.example.test/clip", name="legacy.mp4",
            directory=str(self.temp), height=720,
        )
        web = self.queue.enqueue(
            url=f"http://{PAGE_HOST}/media/clip.mp4", name="web.mp4",
            directory=str(self.temp), height=None, operation="download_web_media",
        )
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(web)
        self.assertEqual(web["provider"], "video")
        self.assertEqual(web["operation"], "download_web_media")
        self.assertNotIn("operation", legacy)
        self.queue.start_next()
        # The legacy task was queued first and keeps the original operation.
        self.assertEqual(self.worker.starts[-1]["operation"], "download")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download_web_media")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertEqual(self.queue.tasks[web["id"]]["status"], "failed")
        # Existing retry keeps using the persisted web-media operation.
        self.queue.retry(web["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download_web_media")
        self.assertEqual(self.worker.starts[-1]["url"], web["url"])

    def test_running_web_media_task_can_be_cancelled_and_retried(self):
        task = self.queue.enqueue(
            url=f"http://{PAGE_HOST}/media/clip.mp4", name="cancel.mp4",
            directory=str(self.temp), height=None, operation="download_web_media",
        )
        self.queue.start_next()
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "running")
        self.queue.cancel(task["id"])
        self.assertEqual(self.worker.cancels, 1)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download_web_media")

    def test_unknown_operation_fails_safely(self):
        before = dict(self.queue.tasks)
        try:
            result = self.queue.enqueue(
                url=f"http://{PAGE_HOST}/media/clip.mp4", name="bad.mp4",
                directory=str(self.temp), height=None, operation="download_elsewhere",
            )
        except (ValueError, TypeError):
            result = None
        self.assertIsNone(result)
        self.assertEqual(self.queue.tasks, before)
        self.assertNotIn("download_elsewhere", json.dumps(self.queue.tasks))
        self.assertEqual(self.worker.starts, [])

    def test_restart_reads_operation_and_completion(self):
        task = self.queue.enqueue(
            url=f"http://{PAGE_HOST}/media/clip.mp4", name="web.mp4",
            directory=str(self.temp), height=None, operation="download_web_media",
        )
        self.queue.start_next()
        target = self.temp / "web.mp4"
        target.write_bytes(VIDEO_BYTES)
        self.worker.finish({"kind": "result", "path": str(target)})
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.temp, worker=QueueWorker())
        self.addCleanup(lambda: (reopened.shutdown(), reopened.lock.unlock()))
        record = reopened.tasks[task["id"]]
        self.assertEqual(record["operation"], "download_web_media")
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["filePath"], str(target))

    def test_legacy_records_without_operation_still_download(self):
        folder = self.temp / "legacy"
        folder.mkdir()
        (folder / "video-tasks.json").write_text(
            json.dumps({"tasks": [{
                "id": "legacy-1", "provider": "video", "name": "old.mp4",
                "status": "paused", "url": "https://video.example.test/old",
                "saveDir": str(folder), "percent": 0,
            }]}),
            encoding="utf-8",
        )
        queue = VideoQueue(folder, worker=QueueWorker())
        self.addCleanup(lambda: (queue.shutdown(), queue.lock.unlock()))
        queue.retry("legacy-1")
        queue.start_next()
        self.assertEqual(queue.worker.starts[-1]["operation"], "download")


# ---------------------------------------------------------------------------
# History: several tasks under one web-page record
# ---------------------------------------------------------------------------


class WebHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("web-media-history-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.bridge = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(self.bridge.close)

    def test_many_tasks_bind_to_one_page_history_and_survive_restart(self):
        page = f"http://{PAGE_HOST}/page/basic?id=7"
        history_id = self.bridge.record_parsed("video", page, "示例 页面")
        self.assertTrue(history_id)
        tasks = []
        for index in (1, 2):
            path = self.temp / f"clip-{index}.mp4"
            path.write_bytes(VIDEO_BYTES + bytes([index]))
            task = {"id": f"web-{index}", "provider": "video", "name": path.name,
                    "status": "completed", "filePath": str(path)}
            self.assertTrue(self.bridge.bind(history_id, task["id"]))
            self.assertEqual(self.bridge.observe(task), "recorded")
            tasks.append(task)
        # A second parse of the same page reuses the record.
        self.assertEqual(self.bridge.record_parsed("video", page, "示例 页面"), history_id)
        self.bridge.close()

        reopened = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(reopened.close)
        entries = reopened.search("", source="video")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].history_id, history_id)
        self.assertEqual(entries[0].reopen_url, page)
        self.assertEqual(
            {item.task_id for item in entries[0].files}, {"web-1", "web-2"}
        )

    def test_media_suffix_page_is_not_kept_as_reopen_address(self):
        history_id = self.bridge.record_parsed(
            "video", f"http://{PAGE_HOST}/media/clip.mp4", "直接媒体"
        )
        entries = self.bridge.search("", source="video")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].history_id, history_id)
        self.assertIsNone(entries[0].reopen_url)


# ---------------------------------------------------------------------------
# Unified entry UI
# ---------------------------------------------------------------------------


class FakeEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online = True
        self.closing = False
        self.running = False
        self.calls = []

    def request(self, method, params=None, callback=None):
        self.calls.append((method, dict(params or {})))
        if callback is not None:
            if method == "detect":
                callback({"shares": [{"provider": "baidu", "url": "https://pan.baidu.com/s/1x"}]}, "")
            elif method == "openShare":
                callback({"needPassword": True}, "")
            else:
                callback({"ok": True}, "")
        return len(self.calls)


class FakePan(QObject):
    def __init__(self):
        super().__init__()
        self.engine = FakeEngine()
        self.started = False
        self.operation = ""

    def ensure_started(self):
        self.started = True


class FakeJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.starts = []
        self.responses = {}

    def _queue(self, operation, response):
        self.responses.setdefault(operation, []).append(response)

    def start(self, operation, url, *, directory=None, height=None):
        if self.active:
            return
        self.starts.append({"operation": operation, "url": url,
                            "directory": directory, "height": height})
        self.active = True
        QTimer.singleShot(0, self, lambda: self._finish(operation))

    def _finish(self, operation):
        responses = self.responses.get(operation) or []
        outcome = responses.pop(0) if responses else {"kind": "error", "text": "夹具无结果"}
        self.active = False
        self.completed.emit(outcome)

    def start_parts(self, url):
        self.start("inspect_parts", url)

    def start_collection(self, url):
        self.start("inspect_collection", url)

    def start_space(self, url):
        self.start("inspect_space", url)

    def start_favorites(self, url):
        self.start("inspect_favorites", url)

    def start_youtube_playlist(self, url):
        self.start("inspect_youtube_playlist", url)

    def cancel(self):
        self.active = False
        self.completed.emit({"kind": "cancelled"})


WEB_RESULT = {
    "kind": "result",
    "title": "公开示例页",
    "entries": [
        {"index": 1, "title": "视频一", "url": f"http://{PAGE_HOST}/media/one.mp4",
         "media_kind": "video"},
        {"index": 2, "title": "音频二", "url": f"http://{PAGE_HOST}/media/two.mp3",
         "media_kind": "audio"},
    ],
}


class LinkPageWebMediaTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("web-media-ui-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.downloads = self.temp / "downloads"
        self.downloads.mkdir()
        patcher = mock.patch.object(video_queue_module, "DownloadJob", QueueWorker)
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.temp / "data").mkdir(exist_ok=True)
        self.worker = QueueWorker()
        self.queue = VideoQueue(self.temp / "data", worker=self.worker)
        self.bridge = HistoryBridge(self.temp / "data" / "history.sqlite3")
        self.job = FakeJob()
        self.pan = FakePan()
        self.page = link_page_module.LinkPage(
            self.queue, self.pan, self.bridge, job=self.job
        )
        self.addCleanup(self.close)

    def close(self):
        self.page.shutdown()
        try:
            self.queue.shutdown()
        finally:
            self.queue.lock.unlock()
            self.queue.deleteLater()
        self.bridge.close()
        if _APP is not None:
            _APP.processEvents()
        shutil.rmtree(self.temp, ignore_errors=True)

    def web_button(self):
        button = self.page.findChild(QPushButton, "inspectWebMediaButton")
        self.assertIsNotNone(button, "missing inspectWebMediaButton")
        return button

    def run_web(self, text, result=WEB_RESULT):
        self.job.responses.clear()
        if result is not None:
            self.job.responses["inspect_web_media"] = [result]
        self.page.text.setPlainText(text)
        self.web_button().click()
        self.assertTrue(
            wait_until(lambda: not self.page.parsing and not self.job.active),
            [entry["status"] for entry in self.page.entries],
        )
        return self.page.entries

    def test_retry_only_failed_rows_once(self):
        urls = [f"http://{PAGE_HOST}/page/{i}" for i in range(10)]
        bad = (0, 5, 9)
        self.job.responses["inspect_web_media"] = [
            {"kind": "error", "text": "测试失败"} if i in bad else WEB_RESULT
            for i in range(10)]
        self.page.text.setPlainText("\n".join(urls))
        self.web_button().click()
        self.assertTrue(wait_until(lambda: not self.page.parsing))
        self.page.entries[1]["checked_indexes"] = {2}
        button = self.page.retry_failed_button
        self.assertIn("3", button.text())
        self.job.starts.clear()
        self.job.responses["inspect_web_media"] = [WEB_RESULT] * len(bad)
        button.click()
        button.click()
        self.assertTrue(wait_until(lambda: not self.page.parsing))
        self.assertEqual([job["url"] for job in self.job.starts], [urls[i] for i in bad])
        self.assertEqual(self.page.entries[1]["checked_indexes"], {2})
        self.assertTrue(button.isHidden())

    def test_button_exists_and_routes_plain_url_only_to_web_mode(self):
        button = self.web_button()
        self.assertIn("网页媒体", button.text())
        entries = self.run_web(f"http://{PAGE_HOST}/page/basic")
        self.assertEqual([start["operation"] for start in self.job.starts], ["inspect_web_media"])
        self.assertEqual(entries[0]["status"], "ready")
        # The ordinary parse button must not route this URL to the web mode.
        self.job.starts.clear()
        self.job.responses["inspect"] = [{"kind": "result", "title": "普通解析",
                                          "heights": [720]}]
        self.page.text.setPlainText(f"http://{PAGE_HOST}/page/basic")
        self.page.parse_button.click()
        self.assertTrue(wait_until(lambda: not self.page.parsing and not self.job.active))
        self.assertNotIn("inspect_web_media", [s["operation"] for s in self.job.starts])
        self.assertIn(self.job.starts[0]["operation"], {"inspect", "inspect_parts"})

    def test_known_collections_and_cloud_links_never_use_web_mode(self):
        collection = "https://space.bilibili.com/123/lists/456"
        playlist = "https://www.youtube.com/playlist?list=PL1234567890"
        pan = "https://pan.baidu.com/s/1abcdef"
        for link in (collection, playlist, pan):
            entries = self.run_web(link)
            self.assertEqual(entries[0]["status"], "issue", entries[0]["message"])
            self.assertIn("识别并解析", entries[0]["message"])
        self.assertEqual(self.job.starts, [])
        self.assertEqual(self.pan.engine.calls, [])

    def test_existing_parse_button_still_routes_collections_and_cloud_links(self):
        bili = "https://www.bilibili.com/video/BV1Parts57"
        playlist = "https://www.youtube.com/playlist?list=PL1234567890"
        pan = "https://pan.baidu.com/s/1abcdef"
        self.job.responses["inspect_parts"] = [{
            "kind": "result", "title": "分P",
            "parts": [{"page": 1, "title": "P1", "url": bili},
                      {"page": 2, "title": "P2", "url": bili + "?p=2"}],
        }]
        self.job.responses["inspect_youtube_playlist"] = [{
            "kind": "result", "title": "播放列表",
            "entries": [{"url": "https://www.youtube.com/watch?v=abcdefghijk",
                         "title": "视频"}],
        }]
        self.page.text.setPlainText(f"{bili}\n{playlist}\n{pan}")
        self.page.parse_button.click()
        self.assertTrue(wait_until(lambda: not self.page.parsing and not self.job.active))
        operations = [start["operation"] for start in self.job.starts]
        self.assertIn("inspect_parts", operations)
        self.assertIn("inspect_youtube_playlist", operations)
        self.assertNotIn("inspect_web_media", operations)
        self.assertEqual(self.pan.engine.calls[0][0], "detect")

    def test_empty_and_invalid_web_results_are_reported(self):
        self.run_web("这不是链接")
        self.assertTrue(self.page.notice.text())
        self.assertTrue(self.page.notice.property("state") == "error")
        self.assertEqual(self.job.starts, [])

        empty = {"kind": "result", "title": "空页面", "entries": []}
        entries = self.run_web(f"http://{PAGE_HOST}/page/nomedia", empty)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("没有", entries[0]["message"])
        self.assertTrue(self.page.notice.text())

        self.run_web(f"http://{PAGE_HOST}/page/basic",
                     {"kind": "error", "text": "无法读取网页媒体。"})
        self.assertTrue(self.page.notice.text())
        self.assertNotIn("page.test", self.page.notice.text())

    def test_web_detail_starts_unchecked_and_only_one_manual_choice_enqueues(self):
        entries = self.run_web(f"http://{PAGE_HOST}/page/basic")
        entry = entries[0]
        self.page.items.setCurrentItem(entry["row"])
        self.page.show_detail(entry)
        self.assertTrue(wait_until(lambda: self.page.collection_tree.topLevelItemCount() == 2))
        items = [self.page.collection_tree.topLevelItem(i) for i in range(2)]
        self.assertTrue(all(item.checkState(0) == Qt.CheckState.Unchecked for item in items))
        self.assertEqual(self.page.collection_tree.isHidden(), False)
        self.page.directory.setText(str(self.downloads))
        self.page.update_controls()

        items[1].setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(task["url"], WEB_RESULT["entries"][1]["url"])
        self.assertEqual(task["operation"], "download_web_media")
        self.assertEqual(task["provider"], "video")
        self.assertIn("音频二", task["name"])
        # The already queued item cannot be added twice.
        self.page.add_button.click()
        self.assertEqual(len(self.queue.tasks), 1)
        self.assertEqual(entry.get("entry_states"), {2: "done"})

    def test_selected_tasks_share_the_page_history_record(self):
        self.run_web(f"http://{PAGE_HOST}/page/basic?id=7")
        entry = self.page.entries[0]
        self.page.items.setCurrentItem(entry["row"])
        self.page.show_detail(entry)
        self.assertTrue(wait_until(lambda: self.page.collection_tree.topLevelItemCount() == 2))
        self.page.directory.setText(str(self.downloads))
        self.page.update_controls()
        for index in (0, 1):
            self.page.collection_tree.topLevelItem(index).setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 2))

        from contextlib import closing
        with closing(sqlite3.connect(self.bridge.db_path)) as connection:
            rows = connection.execute(
                "SELECT task_id, history_id FROM task_bindings WHERE source = 'video'"
            ).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({row[1] for row in rows}), 1)
        history_id = rows[0][1]
        history = self.bridge.store.search("", source="video")
        page_history = next(item for item in history if item.history_id == history_id)
        self.assertIn("id=7", page_history.reopen_url)
        self.assertEqual({row[0] for row in rows}, set(self.queue.tasks))

    def test_queue_failure_can_be_retried_after_a_web_result(self):
        self.run_web(f"http://{PAGE_HOST}/page/basic")
        entry = self.page.entries[0]
        self.page.items.setCurrentItem(entry["row"])
        self.page.show_detail(entry)
        self.assertTrue(wait_until(lambda: self.page.collection_tree.topLevelItemCount() == 2))
        self.page.directory.setText(str(self.downloads))
        self.page.update_controls()
        self.page.collection_tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.queue.start_next()
        self.worker.finish({"kind": "error", "text": "模拟下载失败"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(len(self.worker.starts), 2)
        self.assertEqual(self.worker.starts[-1]["operation"], "download_web_media")


# ---------------------------------------------------------------------------
# Fresh process read-back
# ---------------------------------------------------------------------------

READBACK = r"""
import json, sqlite3, sys
from pathlib import Path

base = Path(sys.argv[1])
tasks = json.loads((base / "data" / "video-tasks.json").read_text(encoding="utf-8"))["tasks"]
with sqlite3.connect(base / "data" / "history.sqlite3") as connection:
    bindings = connection.execute(
        "SELECT task_id, history_id FROM task_bindings WHERE source = 'video'"
    ).fetchall()
    files = connection.execute(
        "SELECT task_id, path FROM completed_files WHERE source = 'video'"
    ).fetchall()
print(json.dumps({"tasks": tasks, "bindings": bindings, "files": files}, ensure_ascii=False))
"""


class WebMediaRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("web-media-restart-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        (self.temp / "data").mkdir()

    def test_history_and_queue_are_visible_to_a_fresh_process(self):
        worker = QueueWorker()
        queue = VideoQueue(self.temp / "data", worker=worker)
        bridge = HistoryBridge(self.temp / "data" / "history.sqlite3")
        history_id = bridge.record_parsed(
            "video", f"http://{PAGE_HOST}/page/basic?id=7", "示例 页面"
        )
        web = queue.enqueue(
            url=f"http://{PAGE_HOST}/media/one.mp4", name="视频一",
            directory=str(self.temp), height=None, operation="download_web_media",
        )
        legacy = queue.enqueue(
            url="https://video.example.test/old", name="旧任务",
            directory=str(self.temp), height=720,
        )
        self.assertTrue(bridge.bind(history_id, web["id"]))
        self.assertTrue(bridge.bind(history_id, legacy["id"]))
        queue.start_next()
        target = self.temp / "视频一.mp4"
        target.write_bytes(VIDEO_BYTES)
        worker.finish({"kind": "result", "path": str(target)})
        bridge.observe(queue.tasks[web["id"]])
        bridge.close()
        queue.shutdown()
        queue.lock.unlock()

        # The read-back child prints non-ASCII file names. Fix its output to
        # UTF-8 explicitly so a default Windows code page (and a cleared
        # PYTHONUTF8/PYTHONIOENCODING environment) cannot corrupt the pipe.
        child_env = dict(os.environ)
        child_env.pop("PYTHONUTF8", None)
        child_env.pop("PYTHONIOENCODING", None)
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", READBACK, str(self.temp)],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
            env=child_env,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        snapshot = json.loads(completed.stdout)
        by_id = {task["id"]: task for task in snapshot["tasks"]}
        self.assertEqual(by_id[web["id"]]["operation"], "download_web_media")
        self.assertNotIn("operation", by_id[legacy["id"]])
        self.assertEqual(
            {row[1] for row in snapshot["bindings"]}, {history_id}
        )
        self.assertEqual(
            {row[0] for row in snapshot["files"]}, {web["id"]}
        )


if __name__ == "__main__":
    unittest.main()
