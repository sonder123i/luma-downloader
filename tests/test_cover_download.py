"""Task #78: offline acceptance for cover-only download.

Every byte in this module is produced on this machine.  The production worker
is driven with a synthetic yt-dlp metadata seam, the declared cover is fetched
once over a real loopback HTTPS fixture through the production public transport,
and the queue/UI are driven with fake jobs.  No site, account, real AppData, VM,
lock file change or packaging step is touched.  Child processes decode their
output with an explicit UTF-8 encoding so Chinese frames stay readable on
Windows.
"""

from __future__ import annotations

import http.server
import io
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QTreeWidgetItem  # noqa: E402
from yt_dlp.utils import DownloadError  # noqa: E402

from link_downloader import cover_download, web_media, worker  # noqa: E402
from link_downloader.link_input import LinkCandidate  # noqa: E402
from link_downloader.link_page import USER_ROLE, LinkPage  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_ENGINE_NAME = "SingleVideoDL"
ACCEPT = ROOT / ".tmp" / "cover-78-acceptance"
CERT = ACCEPT / "fixture-cert.pem"
KEY = ACCEPT / "fixture-key.pem"

COVER_VIDEO_URL = "https://www.bilibili.com/video/BV1Cover78/?p=1"
COVER_HTTP_URL = "http://www.bilibili.com/video/BV1Cover78/?p=1"
PAGE_HOST = "cover.test"
OTHER_HOST = "other.test"
COVER_HOSTS = (PAGE_HOST, OTHER_HOST)

JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"JFIF fixture cover" + bytes(range(64))
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"PNG fixture cover" + bytes(range(64))
_WEBP_TAIL = b"WEBPVP8 " + b"fixture cover" + bytes(range(32))
WEBP_BYTES = b"RIFF" + struct.pack("<I", len(_WEBP_TAIL) + 4) + _WEBP_TAIL
GIF_BYTES = b"GIF89a" + b"not an accepted cover"

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadCover78Test")


def _scratch(prefix):
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(path)))


def cover_url(host=PAGE_HOST, path="/cover/main.jpg", query=""):
    return f"https://{host}{path}{query}"


def metadata(title="封面样片", *, thumbnail=None, thumbnails=None, **extra):
    info = {"id": "c78", "title": title}
    if thumbnail is not None:
        info["thumbnail"] = thumbnail
    if thumbnails is not None:
        info["thumbnails"] = thumbnails
    info.update(extra)
    return info


# ---------------------------------------------------------------------------
# Real loopback HTTPS fixture
# ---------------------------------------------------------------------------


def _ensure_certificate():
    """Create a self-signed certificate for the fixture names only.

    ``SSL_CERT_FILE`` in the child process points at it, so the production
    client's normal certificate verification succeeds for these fixture-only
    names.  Nothing is installed into any system trust store.
    """
    if CERT.is_file() and KEY.is_file():
        return
    ACCEPT.mkdir(parents=True, exist_ok=True)
    openssl = shutil.which("openssl")
    if not openssl:
        raise unittest.SkipTest("openssl is required for the loopback HTTPS fixture")
    names = [f"DNS:{name}" for name in COVER_HOSTS]
    config = ACCEPT / "fixture-openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
        f"[dn]\nCN={PAGE_HOST}\n"
        "[ext]\nbasicConstraints=critical,CA:TRUE\n"
        "keyUsage=critical,digitalSignature,keyCertSign\n"
        "subjectAltName=" + ",".join(dict.fromkeys(names)) + "\n",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(KEY), "-out", str(CERT), "-days", "3650",
         "-config", str(config)],
        capture_output=True,
        env=dict(os.environ, MSYS_NO_PATHCONV="1"),
        timeout=60,
    )
    if completed.returncode:
        raise unittest.SkipTest(
            "openssl certificate generation failed: "
            + completed.stderr.decode("utf-8", "replace")
        )


class Route:
    def __init__(
        self,
        *,
        body=b"",
        content_type="image/jpeg",
        status=200,
        location=None,
        declared_length=None,
        omit_length=False,
    ):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.declared_length = declared_length
        self.omit_length = omit_length


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - http.server contract
        fixture = self.server.fixture
        parsed = urlsplit(self.path)
        fixture.requests.append({
            "host": self.headers.get("Host"),
            "path": parsed.path,
            "query": parsed.query,
            "accept": self.headers.get("Accept"),
            "cookie": self.headers.get("Cookie"),
            "authorization": self.headers.get("Authorization"),
            "referer": self.headers.get("Referer"),
            "user_agent": self.headers.get("User-Agent"),
        })
        route = fixture.routes.get(parsed.path)
        if route is None:
            self._reply(404, b"", "text/plain", None, {}, 0, False)
            return
        if route.location is not None:
            self._reply(route.status, b"", None, route.location, {}, 0, False)
            return
        length = route.declared_length
        if length is None and not route.omit_length:
            length = len(route.body)
        self._reply(
            route.status, route.body, route.content_type, None, {}, length,
            route.omit_length,
        )

    def _reply(self, status, body, content_type, location, headers, length, omit):
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        if location:
            self.send_header("Location", location)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Connection", "close")
        if not omit:
            self.send_header("Content-Length", str(length))
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except OSError:
                pass
        self.close_connection = True

    def log_message(self, _format, *_args):
        pass


class CoverServer:
    def __init__(self):
        _ensure_certificate()
        self.routes = {}
        self.requests = []
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
        self.httpd.fixture = self
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(CERT), str(KEY))
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


# ---------------------------------------------------------------------------
# Child-process worker: synthetic metadata + real public transport
# ---------------------------------------------------------------------------

_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm
import link_downloader.cover_download as cd
import link_downloader.worker as wk

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("COVER_TEST_MAP", "{}"))
original = wm.resolve_public_host


def _seed():
    try:
        return original(SEED_IP, 443)
    except Exception:
        pass
    real = socket.getaddrinfo

    def seeded(host, port, *args, **kwargs):
        return real(SEED_IP if host == "seed.public.test" else host, port, *args, **kwargs)

    socket.getaddrinfo = seeded
    try:
        return original("seed.public.test", 443)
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
    if isinstance(value, int) and not isinstance(value, bool) and value in (443, 80):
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
limits = json.loads(os.environ.get("COVER_TEST_LIMITS", "{}"))
for _name, _value in limits.items():
    if hasattr(cd, _name):
        setattr(cd, _name, int(_value))

info = json.loads(os.environ.get("COVER_TEST_INFO", "{}"))
calls_path = os.environ.get("COVER_TEST_CALLS", "")


def record(kind, **fields):
    if not calls_path:
        return
    with open(calls_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"kind": kind, **fields}, ensure_ascii=False) + "\n")


def fake_bili(engine, url):
    record("bili_session", url=url)
    return False


def fake_youtube(engine, url):
    record("youtube_session", url=url)
    return False


wk.bilibili_login.attach_session = fake_bili
wk.youtube_login.attach_session = fake_youtube


class FakeEngine:
    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        record("extract", url=url, download=bool(download))
        error = os.environ.get("COVER_TEST_EXTRACT_ERROR")
        if error:
            from yt_dlp.utils import DownloadError
            raise DownloadError(error)
        return info


wk.SingleVideoDL = FakeEngine

from link_downloader.worker import main

main()
"""


class _Stdin:
    def __init__(self, payload):
        self.buffer = io.BytesIO(payload)


class CoverHttpsWorkerTest(unittest.TestCase):
    """Real TLS bytes through the production worker and transport."""

    def setUp(self):
        self.server = CoverServer()
        self.addCleanup(self.server.close)
        self.temp = _scratch("cover78-worker-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.run_count = 0

    def route(self, path, **fields):
        self.server.routes[path] = Route(**fields)

    def run_worker(self, info, *, url=COVER_VIDEO_URL, limits=None, extract_error=None,
                   mapping=None, timeout=90):
        self.run_count += 1
        stage = self.temp / f"stage-{self.run_count}"
        stage.mkdir()
        calls_path = self.temp / f"calls-{self.run_count}.jsonl"
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["PYTHONIOENCODING"] = "utf-8"
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["ALL_PROXY"] = "http://127.0.0.1:9"
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["SSL_CERT_FILE"] = str(CERT)
        env["COVER_TEST_MAP"] = json.dumps(mapping or {h: self.server.port for h in COVER_HOSTS})
        env["COVER_TEST_INFO"] = json.dumps(info, ensure_ascii=False)
        env["COVER_TEST_CALLS"] = str(calls_path)
        if limits:
            env["COVER_TEST_LIMITS"] = json.dumps(limits)
        if extract_error:
            env["COVER_TEST_EXTRACT_ERROR"] = extract_error
        request = {"operation": "download_cover", "url": url,
                   "stage": str(stage), "height": None}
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
        calls = []
        if calls_path.is_file():
            calls = [
                json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        outcomes = [f for f in frames if f.get("kind") in {"result", "error"}]
        self.assertIn("ready", [f.get("kind") for f in frames],
                      (frames, completed.stderr.decode("utf-8", "replace")))
        self.assertEqual(len(outcomes), 1, (frames, completed.stderr.decode("utf-8", "replace")))
        return outcomes[0], stage, frames, calls, completed

    def requests_for(self, request):
        return [item for item in self.server.requests
                if item["host"] == f"{PAGE_HOST}"]

    def frame_text(self, frames):
        return json.dumps(frames, ensure_ascii=False).lower()

    def assert_no_cover_leak(self, frames):
        text = self.frame_text(frames)
        for needle in ("cover.test", "other.test", "x-signature", "sig-primary",
                       "sig-alt", "x-expires", "http://", "https://"):
            self.assertNotIn(needle, text, text)

    # -- one resolve, one selected request ---------------------------------

    def test_primary_thumbnail_wins_and_is_requested_once(self):
        self.route("/cover/primary.jpg", body=JPEG_BYTES, content_type="image/jpeg")
        self.route("/cover/alternate.jpg", body=JPEG_BYTES, content_type="image/jpeg")
        primary = cover_url(path="/cover/primary.jpg", query="?x-signature=sig-primary")
        alternate = cover_url(path="/cover/alternate.jpg", query="?x-signature=sig-alt")
        info = metadata(
            thumbnail=primary,
            thumbnails=[{"url": alternate, "width": 3840, "height": 2160}],
        )
        outcome, stage, frames, calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome["filename"], "封面样片.jpg")
        self.assertEqual((stage / outcome["filename"]).read_bytes(), JPEG_BYTES)
        self.assertEqual([call for call in calls if call["kind"] == "extract"], [
            {"kind": "extract", "url": COVER_VIDEO_URL, "download": False},
        ], calls)
        paths = [item["path"] for item in self.server.requests]
        self.assertEqual(paths, ["/cover/primary.jpg"], self.server.requests)
        self.assertEqual(self.server.requests[0]["query"], "x-signature=sig-primary")
        self.assertEqual(self.server.requests[0]["host"], PAGE_HOST)
        self.assertEqual(self.server.requests[0]["accept"], "image/jpeg,image/png,image/webp")
        self.assertIsNone(self.server.requests[0]["cookie"])
        self.assertIsNone(self.server.requests[0]["authorization"])
        self.assert_no_cover_leak(frames)

    def test_alternative_order_prefers_valid_dimensions_then_area(self):
        self.route("/cover/small.jpg", body=JPEG_BYTES)
        self.route("/cover/nosize.jpg", body=JPEG_BYTES)
        self.route("/cover/big.jpg", body=JPEG_BYTES)
        self.route("/cover/medium.jpg", body=JPEG_BYTES)
        self.route("/cover/badsize.jpg", body=JPEG_BYTES)
        thumbnails = [
            {"url": cover_url(path="/cover/small.jpg"), "width": 100, "height": 100},
            {"url": cover_url(path="/cover/nosize.jpg")},
            {"url": cover_url(path="/cover/big.jpg"), "width": 1280, "height": 720},
            {"url": cover_url(path="/cover/medium.jpg"), "width": 640, "height": 480},
            {"url": cover_url(path="/cover/badsize.jpg"), "width": 0, "height": 9999},
        ]
        outcome, stage, frames, calls, _completed = self.run_worker(
            metadata("备选封面", thumbnails=thumbnails)
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome["filename"], "备选封面.jpg")
        self.assertEqual([item["path"] for item in self.server.requests], ["/cover/big.jpg"])
        self.assertEqual(len([c for c in calls if c["kind"] == "extract"]), 1)
        self.assert_no_cover_leak(frames)

    def test_http_source_keeps_sessions_anonymous_and_extracts_https(self):
        self.route("/cover/main.jpg", body=JPEG_BYTES)
        info = metadata(thumbnail=cover_url(path="/cover/main.jpg"))
        outcome, _stage, frames, calls, _completed = self.run_worker(info, url=COVER_HTTP_URL)
        self.assertEqual(outcome["kind"], "result", outcome)
        extracts = [c for c in calls if c["kind"] == "extract"]
        self.assertEqual(len(extracts), 1, calls)
        self.assertTrue(extracts[0]["url"].startswith("https://"))
        self.assertFalse(extracts[0]["download"])
        for kind in ("bili_session", "youtube_session"):
            session = [c for c in calls if c["kind"] == kind]
            self.assertEqual(len(session), 1, calls)
            self.assertEqual(session[0]["url"], COVER_HTTP_URL)

    # -- bytes and extension from MIME -------------------------------------

    def test_jpeg_png_webp_bytes_and_mime_extension_over_path(self):
        cases = [
            ("/cover/odd.bin", JPEG_BYTES, "image/jpeg", "封面样片.jpg"),
            ("/cover/odd.jpg", PNG_BYTES, "image/png", "封面样片.png"),
            ("/cover/odd.png", WEBP_BYTES, "image/webp", "封面样片.webp"),
        ]
        for path, body, content_type, expected in cases:
            with self.subTest(path=path):
                self.server.requests.clear()
                self.route(path, body=body, content_type=content_type)
                info = metadata(thumbnail=cover_url(path=path, query="?x-signature=keep"))
                outcome, stage, frames, calls, _completed = self.run_worker(info)
                self.assertEqual(outcome["kind"], "result", outcome)
                self.assertEqual(outcome["filename"], expected)
                self.assertEqual((stage / expected).read_bytes(), body)
                self.assertEqual([i["path"] for i in self.server.requests], [path])
                self.assertEqual(self.server.requests[0]["query"], "x-signature=keep")
                self.assertEqual(len([c for c in calls if c["kind"] == "extract"]), 1)
                self.assert_no_cover_leak(frames)

    # -- rejection paths ---------------------------------------------------

    def test_unsupported_mime_is_rejected_without_a_file(self):
        self.route("/cover/gif.jpg", body=GIF_BYTES, content_type="image/gif")
        info = metadata(thumbnail=cover_url(path="/cover/gif.jpg"))
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("格式", outcome["text"])
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_cover_leak(frames)

    def test_signature_mismatch_is_rejected_without_a_file(self):
        self.route("/cover/mismatch.jpg", body=PNG_BYTES, content_type="image/jpeg")
        info = metadata(thumbnail=cover_url(path="/cover/mismatch.jpg"))
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("格式", outcome["text"])
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_cover_leak(frames)

    def test_declared_over_16mib_is_rejected_before_the_body(self):
        self.route("/cover/huge.jpg", body=JPEG_BYTES, content_type="image/jpeg",
                   declared_length=16 * 1024 * 1024 + 1)
        info = metadata(thumbnail=cover_url(path="/cover/huge.jpg"))
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("16 MiB", outcome["text"])
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_cover_leak(frames)

    def test_cross_origin_redirect_is_rejected_without_a_second_request(self):
        self.route("/cover/start.jpg", status=302,
                   location=f"https://{OTHER_HOST}/cover/end.jpg")
        self.route("/cover/end.jpg", body=JPEG_BYTES)
        info = metadata(thumbnail=cover_url(path="/cover/start.jpg"))
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("跳转", outcome["text"])
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_cover_leak(frames)

    def test_non_public_resource_literal_is_rejected_without_any_request(self):
        self.server.requests.clear()
        info = metadata(thumbnail="https://127.0.0.1/cover/local.jpg")
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_cover_leak(frames)

    def test_http_cover_address_is_rejected_by_the_worker(self):
        self.server.requests.clear()
        info = metadata(thumbnail="http://cover.test/cover/plain.jpg")
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_cover_leak(frames)

    def test_bad_status_empty_and_truncated_have_fixed_errors_and_no_part(self):
        cases = [
            ("/cover/500.jpg", {"status": 500, "body": b""}, "异常"),
            ("/cover/empty.jpg", {"body": b"", "declared_length": 0}, "为空"),
            ("/cover/short.jpg", {"body": JPEG_BYTES, "declared_length": len(JPEG_BYTES) + 20},
             "不完整"),
        ]
        for path, fields, needle in cases:
            with self.subTest(path=path):
                self.server.requests.clear()
                self.route(path, **fields)
                info = metadata(thumbnail=cover_url(path=path))
                outcome, stage, frames, _calls, _completed = self.run_worker(info)
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertIn(needle, outcome["text"])
                self.assertEqual(list(stage.iterdir()), [], stage)
                self.assert_no_cover_leak(frames)

    def test_missing_visible_cover_has_a_fixed_message_and_no_request(self):
        self.server.requests.clear()
        outcome, stage, frames, calls, _completed = self.run_worker(metadata("无封面"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(outcome["text"], cover_download.NO_COVER)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(list(stage.iterdir()), [])
        self.assertEqual(len([c for c in calls if c["kind"] == "extract"]), 1)
        self.assert_no_cover_leak(frames)


# ---------------------------------------------------------------------------
# Thumbnail selection (in-process, no network)
# ---------------------------------------------------------------------------


class ThumbnailSelectionTest(unittest.TestCase):
    def test_top_level_thumbnail_wins_over_larger_alternatives(self):
        primary = cover_url(path="/cover/primary.jpg")
        info = metadata(
            thumbnail=primary,
            thumbnails=[{"url": cover_url(path="/cover/big.jpg"),
                         "width": 4000, "height": 3000}],
        )
        self.assertEqual(cover_download.pick_thumbnail(info), primary)

    def test_alternatives_prefer_valid_size_and_then_area(self):
        urls = [cover_url(path=f"/cover/{name}.jpg")
                for name in ("small", "nosize", "big", "medium", "bad")]
        info = metadata(thumbnails=[
            {"url": urls[0], "width": 200, "height": 200},
            {"url": urls[1]},
            {"url": urls[2], "width": 1280, "height": 720},
            {"url": urls[3], "width": 640, "height": 480},
            {"url": urls[4], "width": 0, "height": 9999},
        ])
        self.assertEqual(cover_download.pick_thumbnail(info), urls[2])

    def test_equal_area_breaks_ties_deterministically_by_url(self):
        later = cover_url(path="/cover/z.jpg")
        earlier = cover_url(path="/cover/a.jpg")
        info = metadata(thumbnails=[
            {"url": later, "width": 100, "height": 100},
            {"url": earlier, "width": 100, "height": 100},
        ])
        self.assertEqual(cover_download.pick_thumbnail(info), earlier)

    def test_bool_and_string_dimensions_do_not_count_as_valid(self):
        chosen = cover_url(path="/cover/valid.jpg")
        info = metadata(thumbnails=[
            {"url": cover_url(path="/cover/bool.jpg"), "width": True, "height": 100},
            {"url": cover_url(path="/cover/text.jpg"), "width": "800", "height": "600"},
            {"url": chosen, "width": 320, "height": 180},
        ])
        self.assertEqual(cover_download.pick_thumbnail(info), chosen)

    def test_illegal_primary_falls_back_to_legal_alternative(self):
        legal = cover_url(path="/cover/legal.jpg")
        for bad in (
            "http://cover.test/cover/plain.jpg",
            "https://user:pw@cover.test/cover/auth.jpg",
            "https://cover.test:8443/cover/port.jpg",
            "https://cover.test/cover/space name.jpg",
            None,
            42,
        ):
            with self.subTest(bad=bad):
                info = metadata(
                    thumbnail=bad,
                    thumbnails=[{"url": legal, "width": 640, "height": 480}],
                )
                self.assertEqual(cover_download.pick_thumbnail(info), legal)

    def test_no_usable_cover_returns_none(self):
        for info in (
            {},
            {"title": "x"},
            metadata(thumbnail="ftp://cover.test/cover.jpg"),
            metadata(thumbnails=[{"url": "http://cover.test/cover/no-dims.jpg"}]),
            metadata(thumbnails=["not a dict", {}]),
            None,
        ):
            with self.subTest(info=info):
                self.assertIsNone(cover_download.pick_thumbnail(info))


# ---------------------------------------------------------------------------
# Cover transport validation (in-process response seam)
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, *, status=200, headers=None, body=b"", declared=None, chunks=None):
        self.status = status
        self.headers = headers or {}
        self._declared = declared
        self._body = body
        self._chunks = chunks
        self.closed = False

    @property
    def content_length(self):
        return self._declared

    def body_chunks(self, limit=None):
        if self._chunks is not None:
            emitted = 0
            for chunk in self._chunks:
                emitted += len(chunk)
                if limit is not None and emitted > limit:
                    raise web_media.WebMediaError(web_media.PAGE_TOO_LARGE)
                yield chunk
            return
        if self._declared is not None:
            emitted = 0
            while emitted < len(self._body):
                piece = self._body[emitted:emitted + 64 * 1024]
                emitted += len(piece)
                if limit is not None and emitted > limit:
                    raise web_media.WebMediaError(web_media.PAGE_TOO_LARGE)
                yield piece
            if emitted < self._declared:
                raise web_media.WebMediaError(web_media.PAGE_FAILED)
            return
        if limit is not None and len(self._body) > limit:
            raise web_media.WebMediaError(web_media.PAGE_TOO_LARGE)
        yield self._body

    def close(self):
        self.closed = True


class CoverValidationTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("cover78-validate-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))

    def download(self, *, body, content_type, status=200, declared=None, chunks=None,
                 title="样片封面", url=None):
        response = FakeResponse(
            status=status,
            headers={"content-type": content_type} if content_type is not None else {},
            body=body, declared=declared, chunks=chunks,
        )
        url = url or cover_url(path="/cover/x.jpg", query="?x-signature=keep-me")
        with mock.patch.object(web_media, "open_public", return_value=(None, response)) as opened:
            try:
                filename = cover_download.download_cover(url, self.temp, title=title)
                return filename, opened, response
            except web_media.WebMediaError as error:
                return error, opened, response

    def test_base_signatures_and_mime_driven_extensions(self):
        for body, content_type, extension in (
            (JPEG_BYTES, "image/jpeg; charset=binary", ".jpg"),
            (PNG_BYTES, "IMAGE/PNG", ".png"),
            (WEBP_BYTES, "image/webp", ".webp"),
        ):
            with self.subTest(content_type=content_type):
                result, opened, response = self.download(
                    body=body, content_type=content_type
                )
                self.assertNotIsInstance(result, Exception, result)
                self.assertEqual(Path(result).suffix, extension)
                self.assertEqual((self.temp / result).read_bytes(), body)
                self.assertEqual(opened.call_args.args[0],
                                 "https://cover.test/cover/x.jpg?x-signature=keep-me")
                self.assertTrue(opened.call_args.kwargs["allow_query"])
                self.assertFalse(opened.call_args.kwargs["page"])
                self.assertTrue(response.closed)

    def test_unsupported_and_mismatched_formats_are_refused(self):
        for body, content_type in (
            (GIF_BYTES, "image/gif"),
            (JPEG_BYTES, "application/octet-stream"),
            (PNG_BYTES, "image/jpeg"),
            (b"RIFFxxxxNOPE-but-no-real-payload", "image/webp"),
            (b"\xff\xd8only-two", "image/jpeg"),
        ):
            with self.subTest(content_type=content_type):
                result, _opened, response = self.download(
                    body=body, content_type=content_type
                )
                self.assertIsInstance(result, web_media.WebMediaError, result)
                self.assertIn("格式", str(result))
                self.assertTrue(response.closed)

    def test_declared_and_actual_size_limits_are_enforced(self):
        result, _opened, response = self.download(
            body=JPEG_BYTES, content_type="image/jpeg",
            declared=cover_download.COVER_LIMIT + 1,
        )
        self.assertIsInstance(result, web_media.WebMediaError, result)
        self.assertIn("16 MiB", str(result))
        self.assertTrue(response.closed)

        oversized = [JPEG_BYTES[:16], b"x" * 64]
        with mock.patch.object(cover_download, "COVER_LIMIT", 48):
            result, _opened, response = self.download(
                body=b"", content_type="image/jpeg", declared=None, chunks=oversized
            )
        self.assertIsInstance(result, web_media.WebMediaError, result)
        self.assertIn("16 MiB", str(result))
        self.assertTrue(response.closed)

    def test_empty_truncated_and_bad_status_are_fixed_errors(self):
        cases = [
            ({"body": b"", "declared": 0}, "为空"),
            ({"body": JPEG_BYTES, "declared": len(JPEG_BYTES) + 8}, "不完整"),
            ({"body": b"", "status": 503}, "异常"),
        ]
        for fields, needle in cases:
            with self.subTest(fields=fields):
                result, _opened, response = self.download(
                    content_type="image/jpeg", **fields
                )
                self.assertIsInstance(result, web_media.WebMediaError, result)
                self.assertIn(needle, str(result))
                self.assertTrue(response.closed)

    def test_failure_never_leaves_a_part_file_or_published_name(self):
        result, _opened, _response = self.download(
            body=PNG_BYTES, content_type="image/jpeg"
        )
        self.assertIsInstance(result, web_media.WebMediaError, result)
        self.assertEqual(list(self.temp.iterdir()), [], list(self.temp.iterdir()))

    def test_safe_stem_sanitizes_the_title(self):
        filename, _opened, _response = self.download(
            body=JPEG_BYTES, content_type="image/jpeg", title='a/b\\c:*?"<>| 中文 '
        )
        self.assertNotIsInstance(filename, Exception, filename)
        self.assertEqual(filename, "a_b_c_______ 中文.jpg")
        self.assertTrue((self.temp / filename).is_file())

    def test_illegal_cover_address_is_refused_before_a_request(self):
        for url in ("http://cover.test/cover/x.jpg", "https://cover.test:8443/x.jpg"):
            with self.subTest(url=url):
                result, opened, _response = self.download(
                    body=JPEG_BYTES, content_type="image/jpeg", url=url
                )
                self.assertIsInstance(result, web_media.WebMediaError, result)
                self.assertIn("封面地址无效", str(result))
                opened.assert_not_called()


# ---------------------------------------------------------------------------
# Worker metadata seam (in-process)
# ---------------------------------------------------------------------------


class FakeEngine:
    calls = []
    scenario = {}

    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        FakeEngine.calls.append({
            "url": url, "download": bool(download), "params": dict(self.params),
        })
        mode = FakeEngine.scenario.get("mode", "ok")
        if mode == "extract_error":
            raise DownloadError(FakeEngine.scenario.get("error", "ERROR: unsupported url"))
        return FakeEngine.scenario.get("info", metadata())


class WorkerCoverSeamTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("cover78-seam-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.stage = self.temp / "stage"
        self.stage.mkdir()
        FakeEngine.calls = []
        FakeEngine.scenario = {}

    def run_worker(self, *, url=COVER_VIDEO_URL):
        request = {"operation": "download_cover", "url": url,
                   "stage": str(self.stage), "height": None}
        stdout = io.StringIO()
        published = []

        def fake_fetch(url, stage, *, title, progress=None):
            published.append(url)
            (stage / "封面.jpg").write_bytes(JPEG_BYTES)
            return "封面.jpg"

        with mock.patch.object(worker, _ENGINE_NAME, FakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session") as bili, \
                mock.patch.object(worker.youtube_login, "attach_session") as youtube, \
                mock.patch.object(
                    cover_download, "download_cover", side_effect=fake_fetch,
                ), \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps(request, ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        frames = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        return frames, bili, youtube, published

    def test_extracts_metadata_once_without_downloading_any_format(self):
        info = metadata(thumbnail=cover_url(path="/cover/primary.jpg"))
        FakeEngine.scenario = {"info": info}
        frames, bili, youtube, published = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertEqual(frames[-1]["filename"], "封面.jpg")
        self.assertEqual(published, [cover_url(path="/cover/primary.jpg")])
        self.assertEqual(len(FakeEngine.calls), 1, FakeEngine.calls)
        self.assertFalse(FakeEngine.calls[0]["download"])
        options = FakeEngine.calls[0]["params"]
        self.assertNotIn("format", options)
        self.assertNotIn("paths", options)
        self.assertTrue(options["noplaylist"])
        bili.assert_called_once()
        youtube.assert_called_once()
        self.assertEqual(bili.call_args.args[1], COVER_VIDEO_URL)
        self.assertEqual(youtube.call_args.args[1], COVER_VIDEO_URL)

    def test_no_cover_gives_a_fixed_message_without_a_fetch(self):
        FakeEngine.scenario = {"info": metadata()}
        frames, _bili, _youtube, published = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertEqual(frames[-1]["text"], cover_download.NO_COVER)
        self.assertEqual(published, [])

    def test_playlist_metadata_is_rejected_without_a_fetch(self):
        FakeEngine.scenario = {"info": {
            "_type": "playlist", "title": "合集",
            "entries": [{"id": "one"}],
            "thumbnail": cover_url(path="/cover/primary.jpg"),
        }}
        frames, _bili, _youtube, published = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertIn("多个视频", frames[-1]["text"])
        self.assertEqual(published, [])

    def test_extract_failure_uses_a_fixed_readable_message(self):
        FakeEngine.scenario = {
            "mode": "extract_error", "error": "ERROR: Unsupported URL",
        }
        frames, _bili, _youtube, published = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertIn("封面", frames[-1]["text"])
        self.assertNotIn("Unsupported URL", frames[-1]["text"])
        self.assertEqual(published, [])

    def test_cover_address_never_reaches_a_frame(self):
        secret = cover_url(path="/cover/private.jpg", query="?x-signature=very-secret")
        FakeEngine.scenario = {"info": metadata(thumbnail=secret)}
        frames, _bili, _youtube, _published = self.run_worker()
        text = json.dumps(frames, ensure_ascii=False).lower()
        self.assertNotIn("very-secret", text)
        self.assertNotIn("private.jpg", text)


# ---------------------------------------------------------------------------
# Queue regression
# ---------------------------------------------------------------------------


class FakeQueueJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.emit_cancelled_on_cancel = False

    def start(self, operation, url, *, directory=None, height=None, context_url=None):
        self.starts.append({
            "operation": operation, "url": url, "directory": directory,
            "height": height, "context_url": context_url,
        })

    def cancel(self):
        self.cancels += 1
        if self.emit_cancelled_on_cancel:
            self.completed.emit({"kind": "cancelled"})


class CoverQueueTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("cover78-queue-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.job = FakeQueueJob()
        self.queue = VideoQueue(self.temp, worker=self.job)
        self.addCleanup(self.close)

    def close(self):
        queue = self.queue
        if getattr(queue, "_cover_test_closed", False):
            return
        queue._cover_test_closed = True
        if queue.current is not None:
            queue.worker.emit_cancelled_on_cancel = True
            queue.shutdown()
        else:
            queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def persisted(self):
        return json.loads(
            (self.temp / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]

    def test_cover_task_persists_operation_and_dispatches_it(self):
        cover = self.queue.enqueue(
            url=COVER_VIDEO_URL, name="视频（封面）", directory=str(self.temp),
            height=None, operation="download_cover",
        )
        self.assertIsNotNone(cover)
        self.assertEqual(cover["operation"], "download_cover")
        self.assertIsNone(cover["height"])
        self.assertEqual(cover["url"], COVER_VIDEO_URL)
        self.queue.start_next()
        self.assertEqual(self.job.starts, [{
            "operation": "download_cover", "url": COVER_VIDEO_URL,
            "directory": str(self.temp), "height": None, "context_url": None,
        }])
        cover_file = self.temp / "封面.jpg"
        cover_file.write_bytes(JPEG_BYTES)
        self.queue.finished({"kind": "result", "path": str(cover_file)})
        task = self.queue.tasks[cover["id"]]
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["filePath"], str(cover_file))
        self.assertEqual(self.persisted()[0]["operation"], "download_cover")
        self.assertEqual(self.persisted()[0]["url"], COVER_VIDEO_URL)

    def test_video_and_mp3_records_keep_their_original_shape(self):
        video = self.queue.enqueue(
            url=COVER_VIDEO_URL, name="普通视频", directory=str(self.temp), height=720,
        )
        audio = self.queue.enqueue(
            url=COVER_VIDEO_URL, name="音频（MP3）", directory=str(self.temp),
            height=None, operation="download_audio",
        )
        self.assertNotIn("operation", video)
        self.assertEqual(audio["operation"], "download_audio")
        self.queue.start_next()
        self.assertEqual(self.job.starts[0]["operation"], "download")
        self.assertEqual(self.job.starts[0]["height"], 720)
        self.queue.finished({"kind": "error", "text": "停止"})
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["operation"], "download_audio")
        self.assertNotIn("operation", self.persisted()[0])
        self.assertEqual(self.persisted()[1]["operation"], "download_audio")

    def test_cancel_failed_retry_and_completion_keep_the_operation(self):
        task = self.queue.enqueue(
            url=COVER_VIDEO_URL, name="取消重试封面", directory=str(self.temp),
            height=None, operation="download_cover",
        )
        self.queue.start_next()
        self.queue.cancel(task["id"])
        self.assertEqual(self.job.cancels, 1)
        self.queue.finished({"kind": "cancelled"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(self.queue.tasks[task["id"]]["operation"], "download_cover")

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["operation"], "download_cover")
        self.queue.finished({"kind": "error", "text": "失败"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")
        self.assertEqual(self.queue.tasks[task["id"]]["operation"], "download_cover")

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[2]["operation"], "download_cover")
        path = self.temp / "封面.jpg"
        path.write_bytes(JPEG_BYTES)
        self.queue.finished({"kind": "result", "path": str(path)})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "completed")
        self.assertEqual(self.persisted()[0]["operation"], "download_cover")

    def test_restart_preserves_operation_file_and_original_link(self):
        task = self.queue.enqueue(
            url=COVER_VIDEO_URL, name="重启封面", directory=str(self.temp),
            height=None, operation="download_cover",
        )
        self.queue.start_next()
        path = self.temp / "重启封面.jpg"
        path.write_bytes(JPEG_BYTES)
        self.queue.finished({"kind": "result", "path": str(path)})
        self.close()

        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        reopened = self.queue.tasks[task["id"]]
        self.assertEqual(reopened["operation"], "download_cover")
        self.assertEqual(reopened["status"], "completed")
        self.assertEqual(reopened["filePath"], str(path))
        self.assertEqual(reopened["url"], COVER_VIDEO_URL)

    def test_legacy_records_are_not_rewritten(self):
        old = [
            {"id": "old-queued", "provider": "video", "name": "a.mp4", "status": "queued",
             "url": "https://video.example.test/a", "saveDir": str(self.temp), "percent": 0},
            {"id": "old-done", "provider": "video", "name": "b.mp4", "status": "completed",
             "url": "https://video.example.test/b", "saveDir": str(self.temp), "percent": 100,
             "filePath": str(self.temp / "b.mp4")},
        ]
        (self.temp / "video-tasks.json").write_text(
            json.dumps({"tasks": old}, ensure_ascii=False), encoding="utf-8"
        )
        self.close()
        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        for task in self.queue.tasks.values():
            self.assertNotIn("operation", task)
        self.assertEqual(self.queue.tasks["old-queued"]["status"], "paused")
        self.assertEqual(self.queue.tasks["old-done"]["filePath"], str(self.temp / "b.mp4"))


# ---------------------------------------------------------------------------
# UI option regression
# ---------------------------------------------------------------------------


class _SignalEngine(QObject):
    ready = Signal()
    stopped = Signal(str)


class _SignalHistory(QObject):
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.error = ""
        self.binds = []
        self.parsed = []

    def bind(self, history_id, task_id):
        self.binds.append((history_id, task_id))

    def record_parsed(self, source, url, name):
        self.parsed.append((source, url, name))
        return None


class _SignalJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)
    active = False


class _FakeVideo:
    def __init__(self):
        self.writable = True
        self.error = ""
        self.calls = []

    def enqueue(self, **fields):
        self.calls.append(fields)
        return {"id": f"task-{len(self.calls)}", **fields}


class _FakePan:
    def __init__(self):
        self.engine = _SignalEngine()


def add_ready_entry(page, url, *, title="封面样片", heights=(1080, 720), mode="single",
                    parts=None):
    candidate = LinkCandidate(line=1, source="video", url=url)
    entry = {
        "candidate": candidate, "issue": None, "status": "ready", "title": title,
        "heights": list(heights), "history_id": None, "canonical_url": "", "message": "",
        "row": None, "parts": list(parts or []), "checked_pages": set(), "mode": mode,
        "enqueue_url": "", "part_states": {}, "collection": [], "checked_indexes": set(),
        "entry_states": {}, "via_web": False,
    }
    row = QTreeWidgetItem(["1", "视频", url, ""])
    row.setData(0, USER_ROLE, len(page.entries))
    entry["row"] = row
    page.items.addTopLevelItem(row)
    page.entries.append(entry)
    return entry


class CoverUiTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("cover78-ui-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.video = _FakeVideo()
        self.history = _SignalHistory()
        self.page = LinkPage(self.video, _FakePan(), self.history, job=_SignalJob())
        self.addCleanup(self.page.deleteLater)
        self.page.directory.setText(str(self.temp))
        self.page.update_controls()
        self.combo = self.page.findChild(QComboBox, "videoOutputModeCombo")

    def select(self, entry):
        self.page.items.setCurrentItem(entry["row"])
        if _APP is not None:
            _APP.processEvents()

    def add(self):
        self.page.update_controls()
        self.assertTrue(self.page.add_button.isEnabled())
        self.page.add_button.click()

    def test_combo_has_three_items_with_cover_default_video(self):
        self.assertIsNotNone(self.combo)
        self.assertEqual(
            [self.combo.itemText(i) for i in range(self.combo.count())],
            ["视频", "仅音频（MP3）", "仅封面", "仅字幕", "仅弹幕", "视频片段"],
        )
        self.assertEqual(
            [self.combo.itemData(i) for i in range(self.combo.count())],
            ["video", "audio", "cover", "subtitle", "danmaku", "clip"],
        )
        self.assertEqual(self.combo.currentData(), "video")
        entry = add_ready_entry(self.page, COVER_VIDEO_URL)
        self.select(entry)
        self.assertEqual(self.combo.currentData(), "video")
        self.assertFalse(self.combo.isHidden())

    def test_cover_option_enqueues_through_the_existing_button(self):
        entry = add_ready_entry(self.page, COVER_VIDEO_URL)
        entry["history_id"] = "history-78"
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(1080))
        self.combo.setCurrentIndex(self.combo.findData("cover"))
        self.add()
        self.assertEqual(len(self.video.calls), 1)
        call = self.video.calls[0]
        self.assertEqual(call["operation"], "download_cover")
        self.assertIsNone(call["height"], "cover mode must ignore the chosen quality")
        self.assertEqual(call["url"], COVER_VIDEO_URL)
        self.assertIn("封面", call["name"])
        self.assertEqual(self.history.binds, [("history-78", "task-1")])
        self.assertEqual(entry["status"], "queued")

    def test_switching_and_clearing_entries_resets_to_video(self):
        first = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1First/")
        second = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1Second/")
        self.select(first)
        self.combo.setCurrentIndex(self.combo.findData("cover"))
        self.select(second)
        self.assertEqual(self.combo.currentData(), "video")
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.page.clear()
        third = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1Third/")
        self.select(third)
        self.assertEqual(self.combo.currentData(), "video")

    def test_default_video_and_audio_routes_are_unchanged(self):
        entry = add_ready_entry(self.page, COVER_VIDEO_URL)
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(720))
        self.add()
        first = self.video.calls[0]
        self.assertNotEqual(first.get("operation"), "download_cover")
        self.assertEqual(first["height"], 720)

        second_entry = add_ready_entry(self.page, COVER_VIDEO_URL)
        self.select(second_entry)
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.add()
        second = self.video.calls[1]
        self.assertEqual(second["operation"], "download_audio")
        self.assertIsNone(second["height"])
        self.assertIn("MP3", second["name"])

    def test_multi_part_and_collection_entries_stay_on_original_flow(self):
        parts = [
            {"page": 1, "title": "上", "url": "https://www.bilibili.com/video/BV1Parts/?p=1"},
            {"page": 2, "title": "下", "url": "https://www.bilibili.com/video/BV1Parts/?p=2"},
        ]
        entry = add_ready_entry(self.page, COVER_VIDEO_URL, parts=parts)
        entry["checked_pages"] = {1, 2}
        self.select(entry)
        self.assertTrue(self.combo.isHidden())
        self.combo.setCurrentIndex(self.combo.findData("cover"))
        self.add()
        self.assertEqual(len(self.video.calls), 2)
        for call in self.video.calls:
            self.assertNotEqual(call.get("operation"), "download_cover")

        collection = add_ready_entry(self.page, COVER_VIDEO_URL, mode="collection")
        self.select(collection)
        self.assertTrue(self.combo.isHidden())


if __name__ == "__main__":
    unittest.main()
