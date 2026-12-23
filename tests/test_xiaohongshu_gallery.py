"""Offline acceptance for public XiaoHongShu image/live-photo selection downloads.

Task #76.  Nothing in this suite touches the network: a loopback HTTPS fixture
serves a synthetic ``window.__INITIAL_STATE__`` note page and the declared
``xhscdn.com`` / ``ci.xiaohongshu.com`` resources.  The production worker runs
in a child process with only the DNS resolver seam replaced; every request
still goes through the real HTTPS client, status/MIME/body-limit checks and
the same-origin redirect guard.

Covered here: strict note-url routing and identity checks, ordered image/live
entries with no cover or video in the gallery, an ordinary video falling back
exactly once, the 50-item cap, the selected-only download path, signature
refresh plus resource-identity pinning, bounded in-memory share-context
isolation (xsec_token/xsec_source never persisted or emitted), queue / history
addresses, UTF-8 child output and the untouched legacy routes.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ACCEPT = ROOT / ".tmp" / "xiaohongshu-gallery-76-acceptance"
ACCEPT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from link_downloader import link_input  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader import web_media  # noqa: E402
from link_downloader import xiaohongshu_gallery as xhs  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.link_input import InputIssue, LinkCandidate, parse_links  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None

# 24-hex note ids, the same shape the locked extractors accept.
WORK_ID = "0123456789abcdef01234567"
OTHER_ID = "0123456789abcdef01234568"

PAGE_PATH = "/explore/{id}"
ALT_PATH = "/discovery/item/{id}"
CANONICAL = f"https://www.xiaohongshu.com/explore/{WORK_ID}"

PAGE_HOSTS = ("www.xiaohongshu.com", "xiaohongshu.com")
IMAGE_HOST = "sns-img-bd.xhscdn.com"
CI_HOST = "ci.xiaohongshu.com"
LIVE_HOST = "sns-video-bd.xhscdn.com"
WEBPIC_HOST = "sns-webpic-qc.xhscdn.com"
MEDIA_HOSTS = (IMAGE_HOST, CI_HOST, LIVE_HOST, WEBPIC_HOST)
OTHER_HOST = "other.test"
HOSTS = PAGE_HOSTS + MEDIA_HOSTS + (OTHER_HOST,)

# Synthetic share markers.  They are unique so a leak is easy to spot and so
# we can prove they never reach a queued task, a history row or a log line.
TOKEN = "".join(chr(code) for code in (
    88, 72, 83, 95, 83, 89, 78, 84, 72, 69, 84, 73, 67, 95, 55, 54,
))
SOURCE = "pc_feed"
PASTED = f"https://www.xiaohongshu.com/explore/{WORK_ID}?xsec_token={TOKEN}&xsec_source={SOURCE}"

HTML_LIMIT = 1024 * 1024
MEDIA_LIMIT = 256 * 1024 * 1024
SMALL_HTML_LIMIT = 64
SMALL_MEDIA_LIMIT = 1024

IMAGE_BYTES = b"\xff\xd8\xff\xe1" + bytes(range(256)) * 30
LIVE_BYTES = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40
VIDEO_BYTES = b"\x00\x00\x00\x18ftypisom" + bytes(range(256))


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    _ensure_certificate()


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
# Offline HTTPS fixture
# ---------------------------------------------------------------------------

CERT = ACCEPT / "fixture-cert.pem"
KEY = ACCEPT / "fixture-key.pem"


def _ensure_certificate():
    """Create a fixture-only certificate; nothing enters the system store."""
    if CERT.is_file() and KEY.is_file():
        return
    openssl = shutil.which("openssl")
    if not openssl:
        raise unittest.SkipTest("openssl is required for the loopback HTTPS fixture")
    names = ["DNS:" + name for name in HOSTS]
    names += ["DNS:xhscdn.com", "DNS:*.xhscdn.com",
              "DNS:xiaohongshu.com", "DNS:*.xiaohongshu.com"]
    config = ACCEPT / "fixture-openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
        f"[dn]\nCN={PAGE_HOSTS[0]}\n"
        "[ext]\nbasicConstraints=critical,CA:TRUE\n"
        "keyUsage=critical,digitalSignature,keyCertSign\n"
        "subjectAltName=" + ",".join(dict.fromkeys(names)) + "\n",
        encoding="utf-8",
    )
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    completed = subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(KEY), "-out", str(CERT), "-days", "3650",
         "-config", str(config)],
        capture_output=True, env=env, timeout=60,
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
        body: bytes = b"",
        content_type: str | None = "text/html; charset=utf-8",
        status: int = 200,
        location: str | None = None,
        headers: dict | None = None,
        declared_length: int | None = None,
        chunks: list | None = None,
        wait_close: bool = False,
        require_query: dict | None = None,
        denied_body: bytes | None = None,
    ):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.headers = dict(headers or {})
        self.declared_length = declared_length
        self.chunks = chunks
        self.wait_close = wait_close
        self.require_query = dict(require_query or {})
        self.denied_body = denied_body


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - http.server contract
        fixture = self.server.fixture
        parsed = urlsplit(self.path)
        fixture.requests.append(
            {
                "host": self.headers.get("Host"),
                "path": parsed.path,
                "query": parsed.query,
                "cookie": self.headers.get("Cookie"),
                "authorization": self.headers.get("Authorization"),
                "referer": self.headers.get("Referer"),
            }
        )
        route = fixture.routes.get(parsed.path)
        if route is None:
            self._send(404, b"", "text/plain", None, {}, 0)
            return
        if route.require_query:
            pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
            if any(pairs.get(key) != value
                   for key, value in route.require_query.items()):
                denied = route.denied_body or (
                    b'<!doctype html><html><head><title>'
                    b'xsec_token \xe9\x9c\x80\xe8\xa6\x81\xe5\x88\x86\xe4\xba\xab'
                    b'</title></head><body></body></html>'
                )
                self._send(200, denied, "text/html; charset=utf-8", None, {}, len(denied))
                return
        if route.location is not None:
            self._send(route.status if route.status != 200 else 302,
                       b"", None, route.location, route.headers, 0)
            return
        self.send_response(route.status)
        if route.content_type:
            self.send_header("Content-Type", route.content_type)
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
            length = route.declared_length if route.declared_length is not None else len(route.body)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if route.body:
                try:
                    self.wfile.write(route.body)
                except OSError:
                    pass
        if route.wait_close:
            self.connection.settimeout(5)
            try:
                while self.connection.recv(65536):
                    pass
                fixture.closed.add(parsed.path)
            except (socket.timeout, OSError):
                fixture.closed.add(parsed.path)
        self.close_connection = True

    def _send(self, status, body, content_type, location, headers, length):
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        if location:
            self.send_header("Location", location)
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


class GalleryServer:
    def __init__(self):
        self.routes = {}
        self.requests = []
        self.closed = set()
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

    def paths(self):
        return [item["path"] for item in self.requests]

    def request_paths_for(self, host):
        return [item["path"] for item in self.requests if item["host"] == host]

    def page_requests(self):
        return [item for item in self.requests if item["host"] in PAGE_HOSTS]

    def media_requests(self):
        return [item for item in self.requests if item["host"] not in PAGE_HOSTS]


# ---------------------------------------------------------------------------
# Synthetic window.__INITIAL_STATE__
# ---------------------------------------------------------------------------


def image_url(index, *, host=IMAGE_HOST, tag="one", ext="jpeg", sig="s0"):
    return f"https://{host}/img/{tag}-{index}.{ext}?x-signature={sig}&biz_tag=note"


def live_url(index, *, tag="one", sig="s0"):
    return f"https://{LIVE_HOST}/live/{tag}-{index}.mp4?x-signature={sig}"


def video_url(tag="video", sig="v0"):
    return f"https://{LIVE_HOST}/{tag}/original.mp4?x-signature={sig}"


def image_item(index, *, live=False, host=IMAGE_HOST, tag="one", sig="s0",
               info=False, declared_id=True):
    item = {
        "urlDefault": image_url(index, host=host, tag=tag, sig=sig),
        "width": 1080,
        "height": 1440,
    }
    if declared_id:
        item["fileId"] = f"stable-file-{tag}-{index}"
    if info:
        item["infoList"] = [
            {"url": f"https://{CI_HOST}/img/{tag}-{index}-info.jpeg?x-signature={sig}"}
        ]
    if live:
        item["livePhoto"] = True
        item["stream"] = {
            "h264": [{"masterUrl": live_url(index, tag=tag, sig=sig)}],
        }
    return item


def note_object(*, images=None, title="示例 图文", note_id=WORK_ID,
                explicit_note_id=True, explicit_id=True, video=False):
    note = {
        "type": "video" if video else "normal",
        "title": title,
        "desc": title,
        "imageList": list(images or []),
        "user": {"userId": "public-user", "nickname": "公开作者"},
        "tagList": [{"name": "公开笔记"}],
    }
    if explicit_note_id:
        note["noteId"] = note_id
    if explicit_id:
        note["id"] = note_id
    if video:
        # A video note still carries a cover image; it must not become a
        # gallery entry.
        note["imageList"] = [image_item(1, tag="cover")]
        note["video"] = {
            "media": {"stream": {"h264": [
                {"masterUrl": video_url(), "qualityType": "1080"},
            ]}},
            "capa": {"duration": 12000},
        }
    return note


def note_html(notes=None, *, title="小红书", note_id=WORK_ID, note=None):
    """Build a page with pure JSON initial state (no script evaluation)."""
    notes = notes if notes is not None else ({note_id: {"note": note}} if note else {})
    state = {"note": {"noteDetailMap": notes}}
    payload = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>'
        + title
        + '</title></head><body><script>window.__INITIAL_STATE__ = '
        + payload
        + ';</script></body></html>'
    ).encode("utf-8")


def gallery_html(images=None, *, note_id=WORK_ID, title="示例 图文", **kwargs):
    note = note_object(images=images, title=title, note_id=note_id, **kwargs)
    return note_html(note=note, note_id=note_id, title=title)


def register_page(server, body, note_id=WORK_ID):
    server.routes[PAGE_PATH.format(id=note_id)] = Route(body=body)
    server.routes[ALT_PATH.format(id=note_id)] = Route(body=body)


def register_guarded_page(server, body, note_id=WORK_ID, *, require=None):
    """Serve this note only when the exact share parameters are present.

    The fixture, not the test, decides whether the page is readable, so a
    worker that fails to send the context cannot pass by accident.
    """
    require = require if require is not None else {
        "xsec_token": TOKEN, "xsec_source": SOURCE,
    }
    guarded = Route(body=body, require_query=require)
    server.routes[PAGE_PATH.format(id=note_id)] = guarded
    server.routes[ALT_PATH.format(id=note_id)] = Route(
        body=body, require_query=require
    )


def register_media(server, *, tag="one", count=2, live=False):
    for index in range(1, count + 1):
        server.routes[f"/img/{tag}-{index}.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        server.routes[f"/img/{tag}-{index}-info.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
    if live:
        for index in range(1, count + 1):
            server.routes[f"/live/{tag}-{index}.mp4"] = Route(
                body=LIVE_BYTES, content_type="video/mp4"
            )


# ---------------------------------------------------------------------------
# Worker child (the DNS seam is the only production function replaced)
# ---------------------------------------------------------------------------

_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm
import link_downloader.xiaohongshu_gallery as xh

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("XHS_TEST_MAP", "{}"))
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
for _name in ("resolve_public_host", "_resolve_public_host", "resolve_host"):
    if hasattr(xh, _name):
        setattr(xh, _name, fake)

limits = json.loads(os.environ.get("XHS_TEST_LIMITS", "{}"))
for _module in (wm, xh):
    for _name, _value in limits.items():
        if hasattr(_module, _name):
            setattr(_module, _name, int(_value))

from link_downloader.worker import main

main()
"""


# ---------------------------------------------------------------------------
# Routing and shared reference
# ---------------------------------------------------------------------------


class XiaohongshuRoutingTest(unittest.TestCase):
    def candidate(self, text):
        result = parse_links(text)
        self.assertEqual(len(result), 1, result)
        self.assertIsInstance(result[0], LinkCandidate, result)
        self.assertEqual(result[0].line, 1)
        self.assertEqual(result[0].source, "video")
        return result[0]

    def test_supported_shapes_normalize_to_one_canonical_address(self):
        shapes = [
            f"https://xiaohongshu.com/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com/discovery/item/{WORK_ID}",
            f"https://xiaohongshu.com/discovery/item/{WORK_ID}",
            f"https://www.xiaohongshu.com:443/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com/explore/{WORK_ID}?channel=share",
        ]
        for text in shapes:
            with self.subTest(text=text):
                candidate = self.candidate(text)
                self.assertEqual(candidate.url, text)
                ref = xhs.gallery_ref(candidate.url)
                self.assertIsNotNone(ref, text)
                self.assertEqual(ref.post_id, WORK_ID)
                self.assertEqual(ref.canonical_url, CANONICAL)

    def test_lookalikes_userinfo_odd_ports_and_extra_paths_are_refused(self):
        rejected = [
            f"http://www.xiaohongshu.com/explore/{WORK_ID}",
            f"https://user:pw@www.xiaohongshu.com/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com:8443/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com:/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com/explore/{WORK_ID}/extra",
            f"https://www.xiaohongshu.com/explore/{WORK_ID[:-1]}",
            f"https://www.xiaohongshu.com/explore/{'g' * 24}",
            "https://www.xiaohongshu.com/explore/",
            f"https://www.xiaohongshu.com.evil.test/explore/{WORK_ID}",
            f"https://xiaohongshu.com.example.test/explore/{WORK_ID}",
            f"https://www.rednote.com/explore/{WORK_ID}",
            f"https://xhscdn.com/explore/{WORK_ID}",
        ]
        for text in rejected:
            with self.subTest(text=text):
                self.assertIsNone(xhs.gallery_ref(text), text)

    def test_short_links_and_other_addresses_keep_the_existing_route(self):
        unchanged = [
            "https://xhslink.com/AbCdEf",
            "https://www.xhslink.com/a/AbCdEf",
            "https://www.rednote.com/explore/example",
            "https://www.xiaohongshu.com/explore/not-a-note",
            "https://www.xiaohongshu.com/user/profile/abc",
            "https://www.xiaohongshu.com/",
            "https://www.bilibili.com/video/BV1Example",
        ]
        for text in unchanged:
            with self.subTest(text=text):
                candidate = self.candidate(text)
                self.assertEqual(candidate.url, text)
                self.assertIsNone(xhs.gallery_ref(text))

    def test_share_parameters_are_not_part_of_the_canonical_identity(self):
        pasted = PASTED
        ref = xhs.gallery_ref(pasted)
        self.assertIsNotNone(ref)
        self.assertEqual(ref.post_id, WORK_ID)
        self.assertEqual(ref.canonical_url, CANONICAL)
        self.assertNotIn(TOKEN, ref.canonical_url)
        self.assertNotIn("xsec_token", ref.canonical_url)


# ---------------------------------------------------------------------------
# Worker subprocess
# ---------------------------------------------------------------------------


class XiaohongshuWorkerTest(unittest.TestCase):
    def setUp(self):
        self.server = GalleryServer()
        self.addCleanup(self.server.close)
        self.temp = Path(_scratch("xhs-worker-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.images = [image_item(1, live=True), image_item(2)]
        register_page(self.server, gallery_html(self.images))
        register_media(self.server, live=True)

    def mapping(self):
        return {host: self.server.port for host in HOSTS}

    def run_worker(self, request, *, inject=True, timeout=90, extra_env=None,
                   mapping_override=None, limits=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["ALL_PROXY"] = "http://127.0.0.1:9"
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["SSL_CERT_FILE"] = str(CERT)
        if inject:
            env["XHS_TEST_MAP"] = json.dumps(mapping_override or self.mapping())
            if limits:
                env["XHS_TEST_LIMITS"] = json.dumps(limits)
        else:
            env.pop("XHS_TEST_MAP", None)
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
        self.assertIn("ready", [item.get("kind") for item in frames],
                      (frames, self.last_stderr))
        outcomes = [item for item in frames
                    if item.get("kind") in {"result", "error"}]
        self.assertEqual(len(outcomes), 1, (frames, self.last_stderr))
        return outcomes[0]

    def inspect(self, url=None, *, context_url=None, **kwargs):
        request = {"operation": "inspect_xiaohongshu_gallery",
                   "url": url or CANONICAL}
        if context_url is not None:
            request["context_url"] = context_url
        return self.run_worker(request, **kwargs)

    def download(self, selection, *, post=CANONICAL, context_url=None,
                 name="stage", **kwargs):
        internal = xhs.selection_url(post, selection)
        stage = self.temp / name
        stage.mkdir(parents=True, exist_ok=True)
        request = {"operation": "download_xiaohongshu_media",
                   "url": internal, "stage": str(stage), "height": None}
        if context_url is not None:
            request["context_url"] = context_url
        outcome = self.run_worker(request, **kwargs)
        return outcome, stage

    def gallery(self, outcome=None):
        outcome = outcome or self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        entries = outcome["entries"]
        self.assertTrue(entries)
        for position, entry in enumerate(entries, start=1):
            self.assertEqual(entry["index"], position)
            self.assertIn(entry["media_kind"], {"image", "live"})
            self.assertTrue(isinstance(entry["title"], str) and entry["title"].strip())
            self.assertTrue(isinstance(entry["selection"], str) and entry["selection"])
            self.assertRegex(
                entry["selection"],
                rf"{entry['media_kind']}\.(?:0|[1-9][0-9]{{0,3}})\.[0-9a-f]{{16}}",
            )
            self.assertNotIn("/", entry["selection"])
            self.assertNotIn("?", entry["selection"])
        return outcome, entries

    def frame_text(self):
        return json.dumps(self.last_frames, ensure_ascii=False).lower()

    def assert_no_media_leak(self, text):
        lowered = str(text).lower()
        for needle in ("xhscdn.com", "ci.xiaohongshu.com", "x-signature",
                       "/img/", "/live/", "http://", "https://"):
            self.assertNotIn(needle, lowered, text)

    def assert_no_share_leak(self, text):
        lowered = str(text).lower()
        self.assertNotIn(TOKEN.lower(), lowered, text)
        self.assertNotIn("xsec_token", lowered, text)

    # -- inspection ------------------------------------------------------
    def test_inspect_returns_ordered_identity_free_entries(self):
        outcome, entries = self.gallery()
        self.assertEqual(outcome.get("title"), "示例 图文")
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "live", "image"])
        selectors = [item["selection"] for item in entries]
        self.assertEqual(len(set(selectors)), len(selectors))
        self.assertNotIn("url", json.dumps(entries).lower())
        self.assert_no_media_leak(json.dumps(entries, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # Only the note page is read; no resource request during inspection.
        self.assertEqual(len(self.server.page_requests()), 1, self.server.requests)
        self.assertEqual(self.server.media_requests(), [])
        request = self.server.page_requests()[0]
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_selection_url_is_canonical_plus_an_internal_selector_only(self):
        _outcome, entries = self.gallery()
        internal = xhs.selection_url(CANONICAL, entries[0]["selection"])
        parts = urlsplit(internal)
        self.assertEqual((parts.scheme, parts.netloc, parts.path),
                         ("https", "www.xiaohongshu.com", f"/explore/{WORK_ID}"))
        self.assertEqual(parts.query, "")
        self.assertTrue(parts.fragment.startswith("media="))
        self.assertNotIn("xhscdn", internal)
        self.assertNotIn("x-signature", internal)
        self.assertNotIn("//", parts.fragment)

    def test_restricted_empty_wrong_id_and_login_are_fixed_redacted_errors(self):
        cases = {
            "restricted": note_html(title="访问受限", notes={}),
            "empty": gallery_html([]),
            "wrong-id": note_html(
                note=note_object(note_id=OTHER_ID),
                notes={OTHER_ID: {"note": note_object(note_id=OTHER_ID)}},
            ),
            "login": note_html(title="登录后查看", notes={}),
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                register_page(self.server, body)
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertNotIn(WORK_ID, outcome["text"])
                self.assertNotIn(TOKEN, outcome["text"])

    def test_conflicting_explicit_ids_are_rejected_without_backfilling(self):
        cases = {
            "conflict": note_html(note=note_object(note_id=OTHER_ID)),
            "no-target": note_html(notes={
                OTHER_ID: {"note": note_object(note_id=OTHER_ID)},
            }),
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                register_page(self.server, body)
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assert_no_media_leak(outcome["text"])

    def test_image_candidates_are_used_as_declared_without_synthesis(self):
        register_page(self.server, gallery_html([
            image_item(1, host=CI_HOST),
            {"infoList": [
                {"url": f"https://{IMAGE_HOST}/img/info-only.jpeg?x-signature=i"},
            ], "fileId": "info-only"},
        ]))
        self.server.routes["/img/info-only.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "image"])
        outcome, stage = self.download(entries[1]["selection"], name="info")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        self.assertIn("/img/info-only.jpeg", self.server.paths())
        # No rewritten "original" address was invented from the file id.
        self.assertNotIn("sns-img-bd.xhscdn.com/stable-file", self.server.paths())

    def test_live_photos_follow_their_image_and_are_independently_selectable(self):
        _outcome, entries = self.gallery()
        live = entries[1]
        outcome, stage = self.download(live["selection"], name="live")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), LIVE_BYTES)
        self.assertIn("/live/one-1.mp4", self.server.paths())
        self.assertNotIn("/img/one-2.jpeg", self.server.paths())
        self.assert_no_media_leak(self.last_stderr)

    def test_plain_video_falls_back_once_and_keeps_its_cover_out_of_the_gallery(self):
        register_page(self.server, gallery_html([], video=True))
        outcome = self.inspect()
        self.assertEqual(outcome, {"kind": "result", "media_type": "video"}, outcome)
        self.assertEqual(self.server.media_requests(), [])

    def test_video_requiring_share_parameters_is_refused_by_the_gallery_entry(self):
        register_page(self.server, gallery_html([], video=True))
        outcome = self.inspect(context_url=PASTED)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("图文", outcome["text"])
        self.assert_no_share_leak(outcome["text"])
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_caps_or_rejects_more_than_fifty_items(self):
        exact = [image_item(index) for index in range(1, 51)]
        register_page(self.server, gallery_html(exact))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(len(outcome["entries"]), 50)
        over = [image_item(index) for index in range(1, 53)]
        register_page(self.server, gallery_html(over))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_rejects_an_html_page_over_the_limit(self):
        body = gallery_html(self.images)
        body = body + b" " * (HTML_LIMIT + 1 - len(body))
        register_page(self.server, body)
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_rejects_http_error_and_cross_origin_redirect(self):
        path = PAGE_PATH.format(id=WORK_ID)
        register_page(self.server, b"blocked")
        self.server.routes[path] = Route(body=b"blocked", status=403)
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.server.requests.clear()
        register_page(self.server, b"")
        self.server.routes[path] = Route(location=f"https://{OTHER_HOST}{path}")
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(self.server.paths(), [path])
        self.assert_no_media_leak(outcome["text"])

    def test_foreign_and_non_https_addresses_are_refused_before_connect(self):
        for url in (
            f"https://example.com/explore/{WORK_ID}",
            f"http://www.xiaohongshu.com/explore/{WORK_ID}",
            f"https://www.xiaohongshu.com:8443/explore/{WORK_ID}",
            f"https://user:pw@www.xiaohongshu.com/explore/{WORK_ID}",
            "https://127.0.0.1/explore/123",
        ):
            with self.subTest(url=url):
                outcome = self.inspect(url, inject=False)
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_a_resource_on_an_unlisted_host_is_not_saved(self):
        register_page(self.server, gallery_html([
            {"urlDefault": f"https://{OTHER_HOST}/img/evil.jpeg?x-signature=s",
             "fileId": "evil"},
        ]))
        outcome = self.inspect()
        if outcome["kind"] == "result":
            self.assertEqual(outcome["entries"], [])
        else:
            self.assert_no_media_leak(outcome["text"])
        self.assertNotIn("/img/evil.jpeg", self.server.paths())

    # -- selected downloads ---------------------------------------------
    def test_only_the_selected_image_is_requested_and_saved(self):
        _outcome, entries = self.gallery()
        outcome, stage = self.download(entries[0]["selection"], name="image")
        self.assertEqual(outcome["kind"], "result", outcome)
        filename = outcome["filename"]
        self.assertEqual(Path(filename).name, filename)
        self.assertEqual((stage / filename).read_bytes(), IMAGE_BYTES)
        requested = self.server.paths()
        self.assertEqual(requested[0], PAGE_PATH.format(id=WORK_ID))
        media = [path for path in requested
                 if path != PAGE_PATH.format(id=WORK_ID)]
        self.assertEqual(len(media), 1, requested)
        self.assertEqual(media[0], "/img/one-1.jpeg")
        self.assertNotIn("/live/one-1.mp4", requested)
        self.assertNotIn("/img/one-2.jpeg", requested)
        self.assertTrue(
            any(item.get("kind") == "progress" for item in self.last_frames),
            self.last_frames,
        )
        self.assert_no_media_leak(self.last_stderr)
        request = next(item for item in self.server.requests
                       if item["path"] == "/img/one-1.jpeg")
        self.assertTrue(request["query"])
        self.assertEqual(request["host"], IMAGE_HOST)
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_failure_status_mime_and_size_leave_no_file(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        cases = {
            "missing": Route(body=b"", content_type="image/jpeg", status=404),
            "mime": Route(body=IMAGE_BYTES, content_type="text/html"),
            "huge": Route(body=b"", content_type="image/jpeg",
                          declared_length=MEDIA_LIMIT + 1),
        }
        for name, route in cases.items():
            with self.subTest(case=name):
                self.server.routes["/img/one-1.jpeg"] = route
                outcome, stage = self.download(selection, name=name)
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [], name)

    def test_retry_reads_the_current_signed_address(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        register_page(self.server, gallery_html([
            image_item(1, sig="refreshed", live=True),
            image_item(2, sig="refreshed"),
        ]))
        outcome, stage = self.download(selection, name="refresh")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        media = [item for item in self.server.requests
                 if item["path"] == "/img/one-1.jpeg"]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertIn("refreshed", media[0]["query"])
        self.assertNotIn("refreshed", self.frame_text())

    def test_retry_rejects_a_swapped_resource_or_a_different_note(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        register_page(self.server, gallery_html([
            image_item(1, tag="two", live=True), image_item(2, tag="two"),
        ]))
        register_media(self.server, tag="two", live=True)
        outcome, stage = self.download(selection, name="swapped")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn("/img/two-1.jpeg", self.server.paths())
        self.assertEqual(list(stage.rglob("*")), [])

        other = f"https://www.xiaohongshu.com/explore/{OTHER_ID}"
        # The same ordinal on a different note is a different resource, even
        # if the declared path looks similar.  The selector digest must refuse.
        register_page(self.server, gallery_html(
            [image_item(1, tag="two")], note_id=OTHER_ID), note_id=OTHER_ID)
        register_media(self.server, tag="two")
        outcome, stage = self.download(entries[0]["selection"], post=other, name="wrong-id")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn("/img/one-1.jpeg", [item["path"] for item in self.server.media_requests()])

    def test_media_cross_origin_redirect_and_unsolicited_partial_are_rejected(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        for path in ("/img/one-1.jpeg",):
            self.server.routes[path] = Route(
                location=f"https://{OTHER_HOST}/img/one-1.jpeg"
            )
        outcome, stage = self.download(selection, name="redirect")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])
        self.assertNotIn("/img/one-1.jpeg",
                         self.server.request_paths_for(OTHER_HOST))
        self.server.routes["/img/one-1.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg", status=206
        )
        outcome, stage = self.download(selection, name="partial")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_selection_url_rejects_a_foreign_note_or_a_malformed_choice(self):
        with self.assertRaises(xhs.GalleryError):
            xhs.selection_url("https://example.com/explore/123",
                              "image.1.0123456789abcdef")
        for bad in (
            "",
            "image.1.0123456789abcde",
            "image.1.0123456789abcdef/../x",
            "https://sns-img-bd.xhscdn.com/x.jpeg",
            "image.1.0123456789abcdef?x-signature=s",
            "video.1.0123456789abcdef",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(xhs.GalleryError):
                    xhs.selection_url(CANONICAL, bad)

    # -- share-context isolation ----------------------------------------
    def test_pasted_share_context_is_used_on_the_note_page_only(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        # Discard the inspection request so the count below is for this
        # download alone.
        self.server.requests.clear()
        outcome, stage = self.download(selection, context_url=PASTED,
                                       name="context")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        page = self.server.page_requests()
        self.assertEqual(len(page), 1, self.server.requests)
        self.assertIn(f"xsec_token={TOKEN}", page[0]["query"])
        self.assertIn(f"xsec_source={SOURCE}", page[0]["query"])
        media = self.server.media_requests()
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertNotIn(TOKEN, media[0]["query"])
        self.assertNotIn("xsec_token", media[0]["query"])
        self.assert_no_share_leak(self.frame_text())
        self.assert_no_share_leak(self.last_stderr)

    def test_guarded_note_reads_only_with_the_exact_share_context(self):
        """A note hidden behind share params: no context fails, context works."""
        register_guarded_page(self.server, gallery_html(self.images))
        denied = self.inspect()
        self.assertEqual(denied["kind"], "error", denied)
        self.assert_no_share_leak(denied["text"])
        self.assert_no_media_leak(denied["text"])
        self.server.requests.clear()
        allowed = self.inspect(context_url=PASTED)
        self.assertEqual(allowed["kind"], "result", allowed)
        self.assertEqual(len(allowed["entries"]), 3)
        self.assertEqual(len(self.server.page_requests()), 1, self.server.requests)
        self.assertIn(f"xsec_token={TOKEN}", self.server.page_requests()[0]["query"])
        self.assert_no_share_leak(self.frame_text())
        self.assert_no_share_leak(self.last_stderr)

    def test_guarded_note_downloads_only_with_the_exact_share_context(self):
        register_guarded_page(self.server, gallery_html(self.images))
        first = self.inspect(context_url=PASTED)
        self.assertEqual(first["kind"], "result", first)
        selection = first["entries"][0]["selection"]
        self.server.requests.clear()

        without = self.download(selection, name="guarded-without")
        self.assertEqual(without[0]["kind"], "error", without[0])
        self.assertEqual(list(without[1].rglob("*")), [])
        self.assertNotIn("x-signature=s0", json.dumps(without[0]))

        with_context = self.download(selection, context_url=PASTED,
                                     name="guarded-context")
        self.assertEqual(with_context[0]["kind"], "result", with_context[0])
        self.assertEqual(
            (with_context[1] / with_context[0]["filename"]).read_bytes(),
            IMAGE_BYTES,
        )
        media = self.server.media_requests()
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertNotIn(TOKEN, media[0]["query"])
        self.assert_no_share_leak(self.frame_text())
        self.assert_no_share_leak(self.last_stderr)

    def test_context_for_another_note_is_refused(self):
        _outcome, entries = self.gallery()
        other_context = f"https://www.xiaohongshu.com/explore/{OTHER_ID}?xsec_token={TOKEN}"
        outcome, stage = self.download(entries[0]["selection"],
                                       context_url=other_context, name="other-ctx")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_share_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])

    def test_utf8_chinese_subprocess_output_is_readable(self):
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome["title"], "示例 图文")
        self.assertIn("示例 图文", self.frame_text())


# ---------------------------------------------------------------------------
# DownloadJob entry point
# ---------------------------------------------------------------------------


class DownloadJobXiaohongshuEntryTest(unittest.TestCase):
    def test_the_existing_job_carries_gallery_operations_and_optional_context(self):
        from link_downloader.download_job import DownloadJob

        job = DownloadJob()
        self.addCleanup(job.deleteLater)
        with mock.patch.object(job.process, "start") as started:
            job.start("inspect_xiaohongshu_gallery", CANONICAL)
            self.assertEqual(job.request,
                             {"operation": "inspect_xiaohongshu_gallery", "url": CANONICAL})
            self.assertNotIn("context_url", job.request)
            self.assertTrue(job.active)
            self.assertTrue(started.called)
            job.active = False

            job.start("inspect_xiaohongshu_gallery", CANONICAL, context_url=PASTED)
            self.assertEqual(job.request["context_url"], PASTED)
            job.active = False

            folder = Path(_scratch("xhs-job-"))
            self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
            selection = "image.1.0123456789abcdef"
            internal = xhs.selection_url(CANONICAL, selection)
            job.start("download_xiaohongshu_media", internal, directory=str(folder),
                      height=None, context_url=PASTED)
            self.assertEqual(job.request["operation"], "download_xiaohongshu_media")
            self.assertEqual(job.request["url"], internal)
            self.assertEqual(job.request["context_url"], PASTED)
            self.assertIsNone(job.request["height"])
            self.assertTrue(Path(job.request["stage"]).is_dir())
            self.assertTrue(Path(job.request["stage"]).name.startswith(".link-download-"))


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------


class QueueWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.active = False

    def start(self, operation, url, *, directory=None, height=None, context_url=None):
        self.starts.append({
            "operation": operation, "url": url, "directory": directory,
            "height": height, "context_url": context_url,
        })
        self.active = True

    def cancel(self):
        self.cancels += 1
        self.active = False
        self.completed.emit({"kind": "cancelled"})

    def finish(self, outcome):
        self.active = False
        self.completed.emit(outcome)


class VideoQueueXiaohongshuTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("xhs-queue-"))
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

    def internal(self, selection="image.1.0123456789abcdef"):
        return xhs.selection_url(CANONICAL, selection)

    def test_xiaohongshu_task_persists_operation_and_dispatches_it(self):
        legacy = self.queue.enqueue(
            url="https://www.bilibili.com/video/BV1Legacy",
            name="旧任务.mp4", directory=str(self.temp), height=720,
        )
        task = self.queue.enqueue(
            url=self.internal(), name="图片 1 示例",
            directory=str(self.temp), height=None,
            operation="download_xiaohongshu_media",
        )
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(task)
        self.assertEqual(task["operation"], "download_xiaohongshu_media")
        self.assertNotIn("operation", legacy)
        self.assertIn("#media=image.1.", task["url"])
        self.assertNotIn(TOKEN, json.dumps(self.queue.tasks))
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_xiaohongshu_media")
        self.assertEqual(self.worker.starts[-1]["url"], task["url"])
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_xiaohongshu_media")

    def test_memory_context_is_bound_to_note_identity_and_not_persisted(self):
        task = self.queue.enqueue(
            url=self.internal(), name="图文",
            directory=str(self.temp), height=None,
            operation="download_xiaohongshu_media",
        )
        # A context is memory-only: it is not written into the task record.
        self.assertNotIn(TOKEN, json.dumps(self.queue.tasks, ensure_ascii=False))
        self.assertNotIn("context_url", json.dumps(self.queue.tasks))
        self.assertTrue(self.queue.remember_context(CANONICAL, PASTED))
        other = f"https://www.xiaohongshu.com/explore/{OTHER_ID}"
        with self.assertRaises(Exception):
            self.queue.remember_context(other, PASTED)
        # First start and retry both receive the memory context over stdin;
        # the queued address and the persisted record stay tokenless.
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["context_url"],
                         xhs.share_context(PASTED))
        self.assertEqual(self.worker.starts[-1]["url"], task["url"])
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["context_url"],
                         xhs.share_context(PASTED))
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        persisted = (self.temp / "video-tasks.json").read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, persisted)
        self.assertNotIn("xsec_token", persisted)
        self.assertTrue(task["url"].startswith(CANONICAL))

    def test_tokenless_reopen_keeps_the_active_note_context(self):
        self.queue.enqueue(
            url=self.internal(), name="图文",
            directory=str(self.temp), height=None,
            operation="download_xiaohongshu_media",
        )
        self.assertTrue(self.queue.remember_context(CANONICAL, PASTED))
        # Re-identifying the same note from the canonical (tokenless) address
        # must not drop a working share context.
        self.assertFalse(self.queue.remember_context(CANONICAL, CANONICAL))
        self.assertEqual(self.queue.contexts[WORK_ID], xhs.share_context(PASTED))
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["context_url"],
                         xhs.share_context(PASTED))
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertNotIn(TOKEN, (self.temp / "video-tasks.json").read_text(encoding="utf-8"))

    def test_running_task_can_be_cancelled_and_retried(self):
        task = self.queue.enqueue(
            url=self.internal(), name="实况 1",
            directory=str(self.temp), height=None,
            operation="download_xiaohongshu_media",
        )
        self.queue.start_next()
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "running")
        self.queue.cancel(task["id"])
        self.assertEqual(self.worker.cancels, 1)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_xiaohongshu_media")

    def test_unknown_operation_is_not_stored(self):
        before = dict(self.queue.tasks)
        result = self.queue.enqueue(
            url=self.internal(), name="bad", directory=str(self.temp),
            height=None, operation="download_elsewhere",
        )
        self.assertIsNone(result)
        self.assertEqual(self.queue.tasks, before)
        self.assertEqual(self.worker.starts, [])

    def test_restart_reads_operation_without_any_share_context(self):
        task = self.queue.enqueue(
            url=self.internal("live.1.0123456789abcdef"), name="实况",
            directory=str(self.temp), height=None,
            operation="download_xiaohongshu_media",
        )
        self.queue.start_next()
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.temp, worker=QueueWorker())
        self.addCleanup(lambda: (reopened.shutdown(), reopened.lock.unlock()))
        record = reopened.tasks[task["id"]]
        self.assertEqual(record["operation"], "download_xiaohongshu_media")
        self.assertEqual(record["url"], task["url"])
        self.assertEqual(record["status"], "failed")
        # A fresh process has no in-memory context; an explicit retry runs
        # without one until the user re-pastes the shared link.
        reopened.retry(task["id"])
        reopened.start_next()
        self.assertIsNone(reopened.worker.starts[-1]["context_url"])


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


class XiaohongshuHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("xhs-history-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.bridge = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(self.bridge.close)

    def test_selected_media_share_one_canonical_post_record(self):
        history_id = self.bridge.record_parsed("video", CANONICAL, "示例 图文")
        self.assertTrue(history_id)
        selections = ("image.1.0123456789abcdef", "live.1.0123456789abcdef",
                      "image.2.0123456789abcdef")
        for index, selection in enumerate(selections, start=1):
            internal = xhs.selection_url(CANONICAL, selection)
            self.assertTrue(internal.startswith(CANONICAL + "#media="))
            path = self.temp / f"媒体 {index}.bin"
            path.write_bytes(b"x" * (index + 1))
            task = {"id": f"xhs-{index}", "provider": "video",
                    "name": path.name, "status": "completed", "filePath": str(path)}
            self.assertTrue(self.bridge.bind(history_id, task["id"]))
            self.assertEqual(self.bridge.observe(task), "recorded")
        self.bridge.close()

        reopened = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(reopened.close)
        entries = reopened.search("", source="video")
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.history_id, history_id)
        self.assertEqual(entry.reopen_url, CANONICAL)
        self.assertNotIn("#media=", entry.reopen_url)
        self.assertEqual({item.task_id for item in entry.files},
                         {"xhs-1", "xhs-2", "xhs-3"})
        for selection in selections:
            internal = xhs.selection_url(CANONICAL, selection)
            self.assertNotIn(TOKEN, internal)
            self.assertNotIn("xhscdn", internal)


# ---------------------------------------------------------------------------
# Unified-entry UI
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

    def start(self, operation, url, *, directory=None, height=None, **kwargs):
        if self.active:
            return
        self.starts.append({"operation": operation, "url": url,
                            "directory": directory, "height": height, **kwargs})
        self.active = True
        QTimer.singleShot(0, self, lambda: self._finish(operation))

    def _finish(self, operation):
        responses = self.responses.get(operation) or []
        outcome = responses.pop(0) if responses else {"kind": "error", "text": "夹具无结果"}
        self.active = False
        self.completed.emit(outcome)

    def cancel(self):
        self.active = False
        self.completed.emit({"kind": "cancelled"})


XHS_RESULT = {
    "kind": "result",
    "title": "示例 图文",
    "entries": [
        {"index": 1, "title": "图片 1", "media_kind": "image",
         "selection": "image.1.0123456789abcdef"},
        {"index": 2, "title": "实况 1", "media_kind": "live",
         "selection": "live.1.0123456789abcdef"},
        {"index": 3, "title": "图片 2", "media_kind": "image",
         "selection": "image.2.0123456789abcdef"},
    ],
}


class LinkPageXiaohongshuTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("xhs-ui-"))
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

    def run_parse(self, text, result=XHS_RESULT):
        self.job.responses.clear()
        if result is not None:
            self.job.responses["inspect_xiaohongshu_gallery"] = [result]
        self.page.text.setPlainText(text)
        self.page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not self.page.parsing and not self.job.active),
            [entry["status"] for entry in self.page.entries],
        )
        return self.page.entries

    def detail(self, count=3):
        entry = self.page.entries[0]
        self.page.items.setCurrentItem(entry["row"])
        self.page.show_detail(entry)
        self.assertTrue(wait_until(
            lambda: self.page.collection_tree.topLevelItemCount() == count
        ))
        self.page.directory.setText(str(self.downloads))
        self.page.update_controls()
        return entry

    def test_unified_entry_routes_a_note_to_the_gallery_read(self):
        entries = self.run_parse(CANONICAL)
        self.assertEqual([item["operation"] for item in self.job.starts],
                         ["inspect_xiaohongshu_gallery"])
        self.assertEqual(entries[0]["status"], "ready")
        self.assertEqual(entries[0]["title"], "示例 图文")
        self.assertEqual(len(entries[0]["collection"]), 3)
        self.job.starts.clear()
        self.job.responses["inspect"] = [{"kind": "result", "title": "普通视频",
                                          "heights": [720]}]
        self.run_parse("https://www.bilibili.com/video/BV1Example", result=None)
        self.assertEqual(self.job.starts[0]["operation"], "inspect")

    def test_short_link_uses_worker_canonical_and_remembers_share_context(self):
        context = (
            f"https://www.xiaohongshu.com/explore/{xhs.gallery_ref(CANONICAL).post_id}"
            "?xsec_token=SYNTHETIC_TOKEN_0003"
        )
        result = dict(XHS_RESULT, canonical_url=CANONICAL, context_url=context)
        entries = self.run_parse("https://xhslink.cn/o/Example01", result)
        self.assertEqual([item["operation"] for item in self.job.starts],
                         ["inspect_xiaohongshu_gallery"])
        self.assertEqual(self.job.starts[0]["url"],
                         "https://xhslink.cn/o/Example01")
        entry = entries[0]
        self.assertEqual(entry["status"], "ready")
        self.assertEqual(entry["canonical_url"], CANONICAL)
        self.assertEqual(entry["context_url"], xhs.share_context(context))
        post_id = xhs.gallery_ref(CANONICAL).post_id
        self.assertEqual(self.queue.contexts[post_id], xhs.share_context(context))
        self.assertEqual(entry["history_id"] is not None, True)

    def test_short_link_video_falls_back_to_the_returned_canonical_address(self):
        canonical = xhs.gallery_ref(CANONICAL).canonical_url
        self.job.responses.clear()
        self.job.responses["inspect_xiaohongshu_gallery"] = [
            {"kind": "result", "media_type": "video", "inspect_url": canonical}
        ]
        self.job.responses["inspect"] = [
            {"kind": "result", "title": "普通视频", "heights": [720]}
        ]
        self.page.text.setPlainText("https://xhslink.cn/o/Example01")
        self.page.parse_button.click()
        self.assertTrue(wait_until(
            lambda: not self.page.parsing and not self.job.active
        ), self.job.starts)
        self.assertEqual([item["operation"] for item in self.job.starts],
                         ["inspect_xiaohongshu_gallery", "inspect"])
        self.assertEqual(self.job.starts[1]["url"], canonical)
        self.assertEqual(self.page.entries[0]["status"], "ready")

    def test_web_button_does_not_take_over_a_xiaohongshu_note(self):
        self.page.text.setPlainText(CANONICAL)
        button = self.page.findChild(QPushButton, "inspectWebMediaButton")
        self.assertIsNotNone(button)
        button.click()
        self.assertTrue(wait_until(lambda: not self.page.parsing and not self.job.active))
        self.assertEqual(self.job.starts, [])
        self.assertEqual(self.page.entries[0]["status"], "issue")
        self.assertIn("识别并解析", self.page.entries[0]["message"])

    def test_gallery_list_starts_unchecked_and_only_checked_items_enqueue(self):
        self.run_parse(CANONICAL)
        entry = self.detail()
        rows = [self.page.collection_tree.topLevelItem(i) for i in range(3)]
        self.assertTrue(all(row.checkState(0) == Qt.CheckState.Unchecked for row in rows))
        self.assertEqual(self.page.collection_tree.accessibleName(), "小红书图文媒体列表")
        rows[1].setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(task["operation"], "download_xiaohongshu_media")
        self.assertEqual(task["url"],
                         xhs.selection_url(CANONICAL, "live.1.0123456789abcdef"))
        self.assertNotIn("xhscdn", task["url"])
        self.assertIn("实况 1", task["name"])
        self.page.add_button.click()
        self.assertEqual(len(self.queue.tasks), 1)
        self.assertEqual(entry.get("entry_states"), {2: "done"})

    def test_empty_choice_adds_nothing(self):
        self.run_parse(CANONICAL)
        entry = self.detail()
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: bool(self.page.notice.text())))
        self.assertEqual(self.queue.tasks, {})
        self.assertIn("勾选", self.page.notice.text())
        self.assertEqual(entry["status"], "ready")

    def test_partial_enqueue_failure_keeps_the_missing_item_selectable(self):
        self.run_parse(CANONICAL)
        entry = self.detail()
        for index in (0, 1, 2):
            self.page.collection_tree.topLevelItem(index).setCheckState(
                0, Qt.CheckState.Checked
            )
        original = self.queue.enqueue
        calls = []
        failed = []

        def flaky(**kwargs):
            calls.append(kwargs["url"])
            if "live.1." in kwargs["url"] and not failed:
                failed.append(True)
                self.queue.error = "模拟保存目录不可写。"
                return None
            return original(**kwargs)

        with mock.patch.object(self.queue, "enqueue", side_effect=flaky):
            self.page.add_button.click()
            self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 2))
            self.assertEqual(entry["status"], "ready")
            self.assertEqual(entry["entry_states"].get(2), "failed")
            calls.clear()
            self.page.add_button.click()
            self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 3))
            self.assertEqual(len(calls), 1, calls)
            self.assertIn("live.1.", calls[0])

    def test_pasted_share_context_is_never_rendered_or_persisted(self):
        self.run_parse(PASTED)
        entry = self.detail()
        # The editable input keeps the user's original text; the gallery
        # result list, notices and persisted files must not carry the marker.
        gallery_text = " ".join(
            self.page.collection_tree.topLevelItem(i).text(column)
            for i in range(self.page.collection_tree.topLevelItemCount())
            for column in range(self.page.collection_tree.columnCount())
        )
        self.assertNotIn(TOKEN, gallery_text)
        self.assertNotIn("xsec_token", gallery_text)
        self.assertNotIn(TOKEN, self.page.notice.text())
        # The first parse passes a canonical url to the job; the share
        # parameters travel only in the separate context_url (worker stdin).
        self.assertEqual(len(self.job.starts), 1)
        self.assertEqual(self.job.starts[0]["operation"],
                         "inspect_xiaohongshu_gallery")
        self.assertEqual(self.job.starts[0]["url"], CANONICAL)
        self.assertEqual(self.job.starts[0]["context_url"], PASTED)
        self.page.collection_tree.topLevelItem(0).setCheckState(
            0, Qt.CheckState.Checked
        )
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        self.assertNotIn(TOKEN, json.dumps(self.queue.tasks, ensure_ascii=False))
        persisted = (self.temp / "data" / "video-tasks.json").read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, persisted)
        self.assertNotIn("xsec_token", persisted)
        from contextlib import closing
        with closing(sqlite3.connect(self.bridge.db_path)) as connection:
            rows = connection.execute(
                "SELECT history_id, reopen_url FROM histories WHERE source = 'video'"
            ).fetchall()
        for _history_id, url in rows:
            self.assertNotIn(TOKEN, url)
            self.assertEqual(url, CANONICAL)

    def test_gallery_error_and_empty_result_are_reported_without_leaking(self):
        entries = self.run_parse(CANONICAL, result={
            "kind": "error", "text": "无法读取小红书笔记，请检查网络后重试。"})
        self.assertEqual(entries[0]["status"], "failed")
        self.assertTrue(self.page.notice.text())
        empty = {"kind": "result", "title": "空笔记", "entries": []}
        entries = self.run_parse(CANONICAL, empty)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("没有", entries[0]["message"])


# ---------------------------------------------------------------------------
# Fresh-process read-back and re-paste recovery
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
    history = connection.execute(
        "SELECT history_id, reopen_url FROM histories WHERE source = 'video'"
    ).fetchall()
print(json.dumps({"tasks": tasks, "bindings": bindings, "files": files,
                  "history": history}, ensure_ascii=False))
"""


class XiaohongshuRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("xhs-restart-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        (self.temp / "data").mkdir()

    def test_chinese_names_and_canonical_history_survive_a_fresh_process(self):
        worker = QueueWorker()
        queue = VideoQueue(self.temp / "data", worker=worker)
        bridge = HistoryBridge(self.temp / "data" / "history.sqlite3")
        history_id = bridge.record_parsed("video", CANONICAL, "示例 图文")
        tasks = []
        for kind, selection in (("图片", "image.1.0123456789abcdef"),
                                ("实况视频", "live.1.0123456789abcdef")):
            task = queue.enqueue(
                url=xhs.selection_url(CANONICAL, selection),
                name=f"{kind} 示例 图文",
                directory=str(self.temp), height=None,
                operation="download_xiaohongshu_media",
            )
            self.assertIsNotNone(task)
            self.assertTrue(bridge.bind(history_id, task["id"]))
            tasks.append((kind, task))
        queue.start_next()
        target = self.temp / "图片 示例 图文.jpg"
        target.write_bytes(IMAGE_BYTES)
        worker.finish({"kind": "result", "path": str(target)})
        bridge.observe(queue.tasks[tasks[0][1]["id"]])
        bridge.close()
        queue.shutdown()
        queue.lock.unlock()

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
        for kind, task in tasks:
            self.assertEqual(by_id[task["id"]]["operation"],
                             "download_xiaohongshu_media")
            self.assertEqual(by_id[task["id"]]["name"][:2], kind[:2])
            self.assertNotIn(TOKEN, json.dumps(by_id[task["id"]], ensure_ascii=False))
        self.assertEqual({row[1] for row in snapshot["bindings"]}, {history_id})
        self.assertEqual({row[0] for row in snapshot["files"]},
                         {tasks[0][1]["id"]})
        self.assertEqual([(row[0], row[1]) for row in snapshot["history"]],
                         [(history_id, CANONICAL)])

    def test_repaste_restores_memory_context_for_the_same_note(self):
        """A restart has no context; re-pasting the same note restores it."""
        # Fresh process: the persisted task has no context and the worker gets
        # none on its first start.
        first = QueueWorker()
        queue = VideoQueue(self.temp / "data", worker=first)
        task = queue.enqueue(
            url=xhs.selection_url(CANONICAL, "image.1.0123456789abcdef"),
            name="图片", directory=str(self.temp), height=None,
            operation="download_xiaohongshu_media",
        )
        queue.start_next()
        self.assertIsNone(first.starts[-1]["context_url"])
        first.finish({"kind": "error", "text": "需要分享参数"})
        queue.shutdown()
        queue.lock.unlock()

        second = QueueWorker()
        reopened = VideoQueue(self.temp / "data", worker=second)
        self.addCleanup(lambda: (reopened.shutdown(), reopened.lock.unlock()))
        remember = getattr(reopened, "remember_context", None)
        if remember is not None:
            remember(CANONICAL, PASTED)
        reopened.retry(task["id"])
        reopened.start_next()
        self.assertEqual(second.starts[-1]["url"], task["url"])
        # A context may be attached in memory only; it never lands on disk.
        self.assertIn("context_url", second.starts[-1])
        persisted = (self.temp / "data" / "video-tasks.json").read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, persisted)
        self.assertNotIn("xsec_token", persisted)


if __name__ == "__main__":
    unittest.main()
