"""Offline acceptance for public Douyin image-gallery inspection and downloads.

Task #72.  No request leaves this machine: a loopback HTTPS fixture serves the
share page's ``window._ROUTER_DATA`` and the signed ``douyinpic.com`` /
``douyinvod.com`` resources, and the production worker runs in a child
process with only the DNS resolver seam replaced.  Page domains and resource
domains are mapped to the fixture; every connection still goes through the
real HTTPS client, status/MIME/body-limit checks and redirect guard.

The suite also covers unified-entry routing, the queue's new
``download_douyin_media`` operation, one canonical history record per work,
partial-failure re-enqueueing and a fresh-process UTF-8 read-back.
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
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ACCEPT = ROOT / ".tmp" / "douyin-gallery-72-acceptance"
ACCEPT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from link_downloader import douyin_gallery  # noqa: E402
from link_downloader import link_input  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.link_input import InputIssue, LinkCandidate, parse_links  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None

PAGE_HOSTS = (
    "www.douyin.com",
    "douyin.com",
    "m.douyin.com",
    "www.iesdouyin.com",
    "iesdouyin.com",
)
MEDIA_HOSTS = (
    "p3-sign.douyinpic.com",
    "v3-web.douyinvod.com",
    "sf1-cdn-tos.douyinvod.com",
    "p9.byteimg.com",
)
OTHER_HOST = "other.test"
HOSTS = PAGE_HOSTS + MEDIA_HOSTS + (OTHER_HOST,)

HTML_LIMIT = 1024 * 1024
MEDIA_LIMIT = 256 * 1024 * 1024
SMALL_HTML_LIMIT = 64
SMALL_MEDIA_LIMIT = 1024

WORK_ID = "7123456789012345678"
OTHER_WORK_ID = "7234567890123456789"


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
    """Create a self-signed certificate for the fixture host names.

    ``SSL_CERT_FILE`` in the child process points at it, so the production
    client's normal certificate verification succeeds for these fixture-only
    names.  Nothing is installed into the system trust store.
    """
    if CERT.is_file() and KEY.is_file():
        return
    openssl = shutil.which("openssl")
    if not openssl:
        raise unittest.SkipTest("openssl is required for the loopback HTTPS fixture")
    names = ["DNS:" + name for name in HOSTS]
    names += ["DNS:douyinpic.com", "DNS:*.douyinpic.com",
              "DNS:douyinvod.com", "DNS:*.douyinvod.com",
              "DNS:byteimg.com", "DNS:*.byteimg.com",
              "DNS:iesdouyin.com", "DNS:*.iesdouyin.com",
              "DNS:douyin.com", "DNS:*.douyin.com"]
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
    ):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.headers = dict(headers or {})
        self.declared_length = declared_length
        self.chunks = chunks
        self.wait_close = wait_close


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


# ---------------------------------------------------------------------------
# Synthetic _ROUTER_DATA
# ---------------------------------------------------------------------------

IMAGE_BYTES = b"\xff\xd8\xff\xe1" + bytes(range(256)) * 30
LIVE_BYTES = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40
AUDIO_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + bytes(range(256)) * 20


def signed(host, path, token):
    return f"https://{host}{path}?x-expires=1700000000&x-signature={token}&biz_tag=aweme_images"


def image_entry(index, *, live=False, formats=("webp", "jpeg"), tag="one"):
    urls = [
        signed("p3-sign.douyinpic.com", f"/img/{tag}-{index}.{ext}", f"sig-{tag}-{index}-{ext}")
        for ext in formats
    ]
    image = {"url_list": urls, "width": 1080, "height": 1440}
    if live:
        image["video"] = {
            "play_addr": {
                "url_list": [
                    signed("v3-web.douyinvod.com", f"/live/{tag}-{index}.mp4",
                           f"live-{tag}-{index}")
                ]
            }
        }
    return image


def music_entry(tag="one"):
    return {
        "title": "示例配乐",
        "duration": 16,
        "play_url": {
            "url_list": [
                signed("sf1-cdn-tos.douyinvod.com", f"/music/{tag}.mp3", f"music-{tag}")
            ]
        },
    }


def gallery_item(
    post_id=WORK_ID,
    *,
    images=None,
    music=True,
    desc="示例 图文",
):
    item = {
        "aweme_id": post_id,
        "desc": desc,
        "author": {"nickname": "公开作者", "unique_id": "public-author"},
        "create_time": 1700000000,
        "statistics": {"digg_count": 1, "comment_count": 2},
        "images": [dict(image) for image in (images if images is not None else [])],
    }
    if music:
        item["music"] = music_entry()
    return item


def router_html(item=None, *, res=None, title_suffix=""):
    """Build the share page body the extractor reads from _ROUTER_DATA."""
    if res is None:
        res = {"item_list": [item] if item is not None else [], "filter_list": []}
    data = {
        "loaderData": {
            "note_(id)/page": {"videoInfoRes": res},
            "video_(id)/page": {"videoInfoRes": res},
        }
    }
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>抖音图文"
        + title_suffix
        + "</title></head><body><script>window._ROUTER_DATA = "
        + payload
        + ";</script></body></html>"
    ).encode("utf-8")


# The fixed reference source reads every post (video or image) through this
# share page; the other shapes are registered too so a harmless variant does
# not turn an assertion into a false failure.
SHARE_PAGE_PATH = "/share/video/{id}/"
PAGE_PATHS = (
    "/share/note/{id}/", "/note/{id}", "/share/slides/{id}/", "/slides/{id}",
    SHARE_PAGE_PATH, "/video/{id}",
)


def register_page(server, body, post_id=WORK_ID):
    for template in PAGE_PATHS:
        server.routes[template.format(id=post_id)] = Route(body=body)


def register_basic_media(server, tag="one"):
    server.routes[f"/img/{tag}-1.webp"] = Route(body=IMAGE_BYTES, content_type="image/webp")
    server.routes[f"/img/{tag}-1.jpeg"] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[f"/img/{tag}-2.webp"] = Route(body=IMAGE_BYTES, content_type="image/webp")
    server.routes[f"/img/{tag}-2.jpeg"] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[f"/live/{tag}-1.mp4"] = Route(body=LIVE_BYTES, content_type="video/mp4")
    server.routes[f"/music/{tag}.mp3"] = Route(body=AUDIO_BYTES, content_type="audio/mpeg")


# ---------------------------------------------------------------------------
# Worker child
# ---------------------------------------------------------------------------

_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm
import link_downloader.douyin_gallery as dg

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("DOUYIN_TEST_MAP", "{}"))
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
    if hasattr(dg, _name):
        setattr(dg, _name, fake)

limits = json.loads(os.environ.get("DOUYIN_TEST_LIMITS", "{}"))
for _module in (wm, dg):
    for _name, _value in limits.items():
        if hasattr(_module, _name):
            setattr(_module, _name, int(_value))

from link_downloader.worker import main

main()
"""


# ---------------------------------------------------------------------------
# Routing and the shared reference object
# ---------------------------------------------------------------------------


class DouyinRoutingTest(unittest.TestCase):
    def candidate(self, text):
        result = parse_links(text)
        self.assertEqual(len(result), 1, result)
        self.assertIsInstance(result[0], LinkCandidate, result)
        self.assertEqual(result[0].line, 1)
        self.assertEqual(result[0].source, "video")
        return result[0]

    def test_every_supported_note_and_slides_shape_keeps_the_video_route(self):
        note = f"https://www.douyin.com/note/{WORK_ID}"
        shapes = [
            (f"https://douyin.com/note/{WORK_ID}", note),
            (f"https://m.douyin.com/note/{WORK_ID}/", note),
            (f"https://www.douyin.com/share/note/{WORK_ID}/", note),
            (f"https://www.iesdouyin.com/share/note/{WORK_ID}/", note),
            (f"https://iesdouyin.com/share/note/{WORK_ID}", note),
            (f"https://www.douyin.com:443/note/{WORK_ID}", note),
            (f"https://www.douyin.com/note/{WORK_ID}?previous_page=app_code_link", note),
            (f"https://www.douyin.com/slides/{OTHER_WORK_ID}",
             f"https://www.douyin.com/slides/{OTHER_WORK_ID}"),
            (f"https://m.douyin.com/share/slides/{OTHER_WORK_ID}/",
             f"https://www.douyin.com/slides/{OTHER_WORK_ID}"),
            (f"https://www.iesdouyin.com/share/slides/{OTHER_WORK_ID}/",
             f"https://www.douyin.com/slides/{OTHER_WORK_ID}"),
        ]
        for text, canonical in shapes:
            with self.subTest(text=text):
                # The shared text parser keeps the original address on the
                # ordinary video route; the gallery reference is the only
                # place that normalizes it, so no other provider changes.
                candidate = self.candidate(text)
                self.assertEqual(candidate.url, text)
                self.assertIsNone(candidate.password)
                ref = douyin_gallery.gallery_ref(candidate.url)
                self.assertIsNotNone(ref, text)
                self.assertEqual(ref.canonical_url, canonical)
                self.assertIn(ref.post_id, (WORK_ID, OTHER_WORK_ID))

    def test_the_same_work_on_several_hosts_has_one_canonical_reference(self):
        text = "\n".join([
            f"https://www.douyin.com/note/{WORK_ID}",
            f"https://m.douyin.com/share/note/{WORK_ID}/",
            f"https://www.iesdouyin.com/share/note/{WORK_ID}/?x=1",
        ])
        # Check each host independently, then the Stage 2 batch contract.
        result = tuple(self.candidate(line) for line in text.splitlines())
        self.assertEqual(len(result), 3, result)
        self.assertEqual([item.url for item in result], text.splitlines())
        self.assertEqual(parse_links(text), (result[0],))
        canonical = {
            douyin_gallery.gallery_ref(item.url).canonical_url for item in result
        }
        self.assertEqual(canonical, {f"https://www.douyin.com/note/{WORK_ID}"})

    def test_non_https_userinfo_odd_ports_and_malformed_paths_are_not_galleries(self):
        rejected = [
            f"http://www.douyin.com/note/{WORK_ID}",
            f"https://user:pw@www.douyin.com/note/{WORK_ID}",
            f"https://www.douyin.com:8443/note/{WORK_ID}",
            f"https://www.douyin.com:/note/{WORK_ID}",
            f"https://www.douyin.com/note/{WORK_ID}/extra",
            "https://www.douyin.com/note/abc",
            "https://www.douyin.com/note/",
        ]
        for text in rejected:
            with self.subTest(text=text):
                # The shared text parser either keeps them on the ordinary
                # route or already marks them invalid; the Douyin gallery
                # reader refuses them before any request either way.
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(douyin_gallery.gallery_ref(text))

    def test_ordinary_video_short_link_and_other_paths_keep_the_old_route(self):
        unchanged = [
            f"https://www.douyin.com/video/{WORK_ID}",
            f"https://www.iesdouyin.com/share/video/{WORK_ID}/",
            "https://v.douyin.com/AbCdEf/",
            "https://www.douyin.com/",
            "https://www.douyin.com/note/example",
        ]
        for text in unchanged:
            with self.subTest(text=text):
                candidate = self.candidate(text)
                self.assertEqual(candidate.url, text)
                self.assertIsNone(douyin_gallery.gallery_ref(text))

    def test_lookalike_hosts_are_not_treated_as_douyin_shares(self):
        for text in (
            f"https://www.douyin.com.example.test/note/{WORK_ID}",
            f"https://douyin.com.evil.test/note/{WORK_ID}",
            f"https://douyinpic.com/note/{WORK_ID}",
        ):
            with self.subTest(text=text):
                candidate = self.candidate(text)
                self.assertEqual(candidate.url, text)
                self.assertIsNone(douyin_gallery.gallery_ref(text))

    def test_gallery_ref_exposes_only_the_canonical_post_identity(self):
        ref = douyin_gallery.gallery_ref(f"https://m.douyin.com/share/note/{WORK_ID}/")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.post_id, WORK_ID)
        self.assertEqual(ref.canonical_url, f"https://www.douyin.com/note/{WORK_ID}")
        slides = douyin_gallery.gallery_ref(
            f"https://www.iesdouyin.com/share/slides/{OTHER_WORK_ID}/"
        )
        self.assertIsNotNone(slides)
        self.assertEqual(slides.post_id, OTHER_WORK_ID)
        self.assertEqual(slides.canonical_url,
                         f"https://www.douyin.com/slides/{OTHER_WORK_ID}")
        for bad in (
            "https://example.com/note/123",
            "http://www.douyin.com/note/123",
            "https://www.douyin.com/video/123",
            "https://www.douyin.com/note/abc",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(douyin_gallery.gallery_ref(bad))


class DouyinWorkerTest(unittest.TestCase):
    def setUp(self):
        self.server = GalleryServer()
        self.addCleanup(self.server.close)
        self.temp = Path(_scratch("douyin-worker-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.item = gallery_item(images=[image_entry(1, live=True), image_entry(2)])
        register_page(self.server, router_html(self.item))
        register_basic_media(self.server)

    def mapping(self):
        return {host: self.server.port for host in HOSTS}

    def run_worker(self, request, *, inject=True, timeout=90, extra_env=None,
                   mapping_override=None, limits=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["ALL_PROXY"] = "http://127.0.0.1:9"
        env["NO_PROXY"] = "127.0.0.1,localhost"
        # The fixture certificate is trusted only by this child, through the
        # normal OpenSSL default-path loading; no system store is touched.
        env["SSL_CERT_FILE"] = str(CERT)
        if inject:
            env["DOUYIN_TEST_MAP"] = json.dumps(mapping_override or self.mapping())
            if limits:
                env["DOUYIN_TEST_LIMITS"] = json.dumps(limits)
        else:
            env.pop("DOUYIN_TEST_MAP", None)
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

    def inspect(self, url=None, **kwargs):
        return self.run_worker(
            {"operation": "inspect_douyin_gallery",
             "url": url or f"https://www.douyin.com/note/{WORK_ID}"},
            **kwargs,
        )

    def download(self, selection, *, post=None, name="stage", **kwargs):
        post = post or f"https://www.douyin.com/note/{WORK_ID}"
        internal = douyin_gallery.selection_url(post, selection)
        stage = self.temp / name
        stage.mkdir(parents=True, exist_ok=True)
        outcome = self.run_worker(
            {"operation": "download_douyin_media", "url": internal,
             "stage": str(stage), "height": None},
            **kwargs,
        )
        return outcome, stage

    def gallery(self, outcome=None):
        outcome = outcome or self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        entries = outcome["entries"]
        self.assertTrue(entries)
        for position, entry in enumerate(entries, start=1):
            self.assertEqual(entry["index"], position)
            self.assertIn(entry["media_kind"], {"image", "live", "audio"})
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
        lowered = text.lower()
        for needle in ("douyinpic.com", "douyinvod.com", "byteimg.com",
                       "x-signature", "/img/", "/live/", "/music/", "http://", "https://"):
            self.assertNotIn(needle, lowered, text)

    # -- inspection ------------------------------------------------------
    def test_inspect_returns_ordered_identity_free_entries(self):
        outcome, entries = self.gallery()
        self.assertEqual(outcome.get("title"), "示例 图文")
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "live", "image", "audio"])
        # One image with webp+jpeg versions is still a single item; its live
        # video follows it, and the background music is last.
        self.assertEqual(len(entries), 4)
        selectors = [item["selection"] for item in entries]
        self.assertEqual(len(set(selectors)), len(selectors))
        self.assertNotIn("url", json.dumps(entries).lower())
        self.assert_no_media_leak(json.dumps(entries, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # Inspection reads the share page only and never a resource.
        self.assertEqual(self.server.paths(),
                         [SHARE_PAGE_PATH.format(id=WORK_ID)])
        request = self.server.requests[0]
        self.assertEqual(request["host"], "www.iesdouyin.com")
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_selection_url_is_canonical_plus_internal_selector_only(self):
        _outcome, entries = self.gallery()
        internal = douyin_gallery.selection_url(
            f"https://www.douyin.com/note/{WORK_ID}", entries[0]["selection"]
        )
        parts = urlsplit(internal)
        self.assertEqual((parts.scheme, parts.netloc, parts.path),
                         ("https", "www.douyin.com", f"/note/{WORK_ID}"))
        self.assertEqual(parts.query, "")
        self.assertTrue(parts.fragment.startswith("media="))
        self.assertNotIn("douyinpic", internal)
        self.assertNotIn("douyinvod", internal)
        self.assertNotIn("http", parts.fragment.lower())
        self.assertNotIn("x-signature", internal)
        self.assertNotIn("//", parts.fragment)

    def test_inspect_rejects_access_limits_non_gallery_and_wrong_ids(self):
        cases = {
            "restricted": router_html(res={
                "item_list": [],
                "filter_list": [{"detail_msg": "作品已删除"}],
            }),
            "empty": router_html(res={"item_list": [], "filter_list": []}),
            "non-gallery": router_html(gallery_item(images=[], music=False)),
            "wrong-id": router_html(gallery_item(post_id=OTHER_WORK_ID,
                                                 images=[image_entry(1)])),
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                register_page(self.server, body)
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertNotIn(WORK_ID, outcome["text"])

    def test_explicitly_silent_music_is_not_a_background_track(self):
        silent = gallery_item(images=[image_entry(1)], music=False)
        silent["music"] = {"duration": 0, "play_url": {"url_list": [
            signed("sf1-cdn-tos.douyinvod.com", "/music/silent.mp3", "silent")
        ]}}
        register_page(self.server, router_html(silent))
        outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        self.assertEqual(self.server.paths(), [SHARE_PAGE_PATH.format(id=WORK_ID)])
        # A reply without a usable duration is not evidence of silence.
        unknown = gallery_item(images=[image_entry(1)], music=False)
        unknown["music"] = {"title": "未知时长", "play_url": {"url_list": [
            signed("sf1-cdn-tos.douyinvod.com", "/music/one.mp3", "unknown")
        ]}}
        register_page(self.server, router_html(unknown))
        outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "audio"])

    def test_inspect_caps_or_rejects_more_than_fifty_items(self):
        exact = gallery_item(
            images=[image_entry(n, formats=("jpeg",)) for n in range(50)],
            music=False,
        )
        register_page(self.server, router_html(exact))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(len(outcome["entries"]), 50)
        self.assertEqual([item["index"] for item in outcome["entries"]],
                         list(range(1, 51)))
        over = gallery_item(
            images=[image_entry(n, formats=("jpeg",)) for n in range(51)],
            music=False,
        )
        register_page(self.server, router_html(over))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_rejects_an_html_page_over_the_limit(self):
        body = router_html(self.item)
        body = body + b" " * (HTML_LIMIT + 1 - len(body))
        register_page(self.server, body)
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_rejects_http_error_and_cross_origin_redirect(self):
        share = SHARE_PAGE_PATH.format(id=WORK_ID)
        register_page(self.server, b"blocked")
        self.server.routes[share] = Route(body=b"blocked", status=403)
        restricted = self.inspect()
        self.assertEqual(restricted["kind"], "error", restricted)
        self.assert_no_media_leak(restricted["text"])
        self.server.requests.clear()
        register_page(self.server, b"")
        self.server.routes[share] = Route(
            location=f"https://{OTHER_HOST}{share}"
        )
        away = self.inspect()
        self.assertEqual(away["kind"], "error", away)
        self.assertEqual(self.server.paths(), [share])
        self.assert_no_media_leak(away["text"])

    def test_inspect_rejects_non_douyin_and_non_https_addresses_before_connect(self):
        for url in (
            f"https://example.com/note/{WORK_ID}",
            f"http://www.douyin.com/note/{WORK_ID}",
            f"https://www.douyin.com:8443/note/{WORK_ID}",
            f"https://user:pw@www.douyin.com/note/{WORK_ID}",
            "https://127.0.0.1/note/123",
        ):
            with self.subTest(url=url):
                outcome = self.inspect(url, inject=False)
                self.assertEqual(outcome["kind"], "error", (url, outcome))
                self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_inspect_drops_a_resource_on_an_unlisted_host(self):
        bad = image_entry(1, formats=("jpeg",), tag="evil")
        bad["url_list"] = [
            "https://douyinpic.com.evil.test/img/evil-1.jpeg?x-signature=s"
        ]
        register_page(self.server, router_html(gallery_item(images=[bad], music=False)))
        outcome = self.inspect()
        if outcome["kind"] == "result":
            # If the bad resource was skipped, the work has no usable image.
            self.assertEqual(outcome["entries"], [])
        else:
            self.assert_no_media_leak(outcome["text"])
        self.assertNotIn("/img/evil-1.jpeg", self.server.paths())

    def test_declared_playwm_live_path_is_requested_unchanged(self):
        item = gallery_item(images=[{
            "url_list": [
                signed("p3-sign.douyinpic.com", "/img/wm-1.jpeg", "wm-image")
            ],
            "width": 1080,
            "height": 1440,
            "video": {"play_addr": {"url_list": [
                signed("v3-web.douyinvod.com", "/playwm/wm-1.mp4", "wm-live")
            ]}},
        }], music=False)
        self.server.routes["/img/wm-1.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        self.server.routes["/playwm/wm-1.mp4"] = Route(
            body=LIVE_BYTES, content_type="video/mp4"
        )
        register_page(self.server, router_html(item))
        _outcome, entries = self.gallery()
        self.assertEqual([entry["media_kind"] for entry in entries],
                         ["image", "live"])
        outcome, stage = self.download(entries[1]["selection"], name="playwm")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), LIVE_BYTES)
        self.assertIn("/playwm/wm-1.mp4", self.server.paths())
        self.assertNotIn("/play/wm-1.mp4", self.server.paths())
        self.assert_no_media_leak(self.last_stderr)

    def test_changed_cdn_host_without_declared_identity_is_a_different_item(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        self.server.requests.clear()
        # Same path and same bytes, but a different CDN authority.  Without a
        # declared resource identity this is not provably the same object.
        changed = gallery_item(images=[
            {"url_list": [
                signed("p9.byteimg.com", "/img/one-1.jpeg", "other-cdn")
            ], "width": 1080, "height": 1440},
            image_entry(2),
        ], music=False)
        register_page(self.server, router_html(changed))
        outcome, stage = self.download(selection, name="cdn-host")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(
            any(item["host"] == "p9.byteimg.com" for item in self.server.requests),
            self.server.requests,
        )
        self.assertEqual(list(stage.rglob("*")), [])

    def test_declared_identity_survives_cdn_and_signature_change(self):
        original = gallery_item(images=[{
            "uri": "stable-media-identity-1",
            "url_list": [
                signed("p3-sign.douyinpic.com", "/img/id-1.jpeg", "first-signature")
            ],
            "width": 1080,
            "height": 1440,
        }], music=False)
        register_page(self.server, router_html(original))
        _outcome, entries = self.gallery()
        self.assertEqual(len(entries), 1)
        selection = entries[0]["selection"]
        relocated = IMAGE_BYTES + b"relocated"
        self.server.routes["/img/relocated-1.jpeg"] = Route(
            body=relocated, content_type="image/jpeg"
        )
        changed = gallery_item(images=[{
            "uri": "stable-media-identity-1",
            "url_list": [
                signed("p9.byteimg.com", "/img/relocated-1.jpeg", "second-signature")
            ],
            "width": 1080,
            "height": 1440,
        }], music=False)
        register_page(self.server, router_html(changed))
        outcome, stage = self.download(selection, name="identity-cdn")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), relocated)
        media = [item for item in self.server.requests
                 if item["path"] == "/img/relocated-1.jpeg"]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertEqual(media[0]["host"], "p9.byteimg.com")
        self.assertIn("second-signature", media[0]["query"])
        self.assertNotIn("second-signature", self.frame_text())

    def test_malformed_url_list_entries_do_not_hide_a_valid_image_or_leak(self):
        item = gallery_item(images=[
            {"url_list": [
                123, None, True, {"url": "https://p3-sign.douyinpic.com/x.jpeg"},
                "", "not a url",
                signed("p3-sign.douyinpic.com", "/img/mal-1.jpeg", "good-image"),
            ], "width": 1080, "height": 1440},
            {"url_list": (
                "https://p3-sign.douyinpic.com/img/mal-2.jpeg?x-signature=secret"
            ), "width": 1080, "height": 1440},
            {"url_list": 42, "width": 1080, "height": 1440},
            image_entry(3, formats=("jpeg",), tag="one"),
        ], music=False)
        self.server.routes["/img/mal-1.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        self.server.routes["/img/one-3.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        register_page(self.server, router_html(item))
        outcome, entries = self.gallery()
        self.assertEqual([entry["media_kind"] for entry in entries],
                         ["image", "image"])
        self.assertEqual([entry["index"] for entry in entries], [1, 2])
        self.assertNotIn("not a url", json.dumps(outcome, ensure_ascii=False))
        self.assertNotIn("mal-2", json.dumps(outcome, ensure_ascii=False))
        self.assertNotIn("secret", json.dumps(outcome, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # The first valid image still downloads normally.
        download, stage = self.download(entries[0]["selection"], name="malformed")
        self.assertEqual(download["kind"], "result", download)
        self.assertEqual((stage / download["filename"]).read_bytes(), IMAGE_BYTES)
        self.assertNotIn("/img/mal-2.jpeg", self.server.paths())

    # -- selected downloads ---------------------------------------------
    def test_only_the_selected_image_is_requested_and_saved(self):
        _outcome, entries = self.gallery()
        outcome, stage = self.download(entries[0]["selection"], name="image")
        self.assertEqual(outcome["kind"], "result", outcome)
        filename = outcome["filename"]
        self.assertEqual(Path(filename).name, filename)
        saved = stage / filename
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), IMAGE_BYTES)
        requested = self.server.paths()
        self.assertEqual(requested[0], SHARE_PAGE_PATH.format(id=WORK_ID))
        media = [path for path in requested
                 if path != SHARE_PAGE_PATH.format(id=WORK_ID)]
        self.assertEqual(len(media), 1, requested)
        self.assertIn(media[0], {"/img/one-1.webp", "/img/one-1.jpeg"})
        self.assertNotIn("/live/one-1.mp4", requested)
        self.assertNotIn("/music/one.mp3", requested)
        self.assertTrue(
            any(frame.get("kind") == "progress" for frame in self.last_frames),
            self.last_frames,
        )
        self.assert_no_media_leak(self.last_stderr)
        request = next(item for item in self.server.requests if item["path"] == media[0])
        self.assertTrue(request["query"])
        self.assertEqual(request["host"], "p3-sign.douyinpic.com")
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_live_video_and_background_music_are_independently_selectable(self):
        _outcome, entries = self.gallery()
        live = entries[1]
        audio = entries[3]
        outcome, stage = self.download(live["selection"], name="live")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), LIVE_BYTES)
        self.assertIn("/live/one-1.mp4", self.server.paths())
        self.assertNotIn("/music/one.mp3", self.server.paths())
        self.server.requests.clear()
        outcome, stage = self.download(audio["selection"], name="audio")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), AUDIO_BYTES)
        self.assertIn("/music/one.mp3", self.server.paths())
        self.assertNotIn("/img/one-1.webp", self.server.paths())

    def test_download_failure_status_mime_and_size_leave_no_file(self):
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
                self.server.routes["/img/one-1.webp"] = route
                self.server.routes["/img/one-1.jpeg"] = route
                outcome, stage = self.download(selection, name=name)
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [], name)

    def test_retry_reads_the_current_signed_address(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        body_item = gallery_item(images=[
            {"url_list": [
                signed("p3-sign.douyinpic.com", f"/img/one-1.{ext}",
                       "refreshed-signature")
                for ext in ("webp", "jpeg")
            ], "width": 1080, "height": 1440,
             "video": {"play_addr": {"url_list": [
                 signed("v3-web.douyinvod.com", "/live/one-1.mp4", "refreshed-live")
             ]}}},
            image_entry(2),
        ])
        register_page(self.server, router_html(body_item))
        outcome, stage = self.download(selection, name="retry-current")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        requested = [item for item in self.server.requests
                     if item["path"] in {"/img/one-1.webp", "/img/one-1.jpeg"}]
        self.assertEqual(len(requested), 1, self.server.requests)
        self.assertIn("refreshed-signature", requested[0]["query"])
        self.assertNotIn("refreshed-signature", self.frame_text())

    def test_retry_fails_when_the_selected_resource_identity_changed(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        register_basic_media(self.server, tag="two")
        changed = gallery_item(images=[
            image_entry(1, live=True, tag="two"),
            image_entry(2, tag="two"),
        ])
        register_page(self.server, router_html(changed))
        outcome, stage = self.download(selection, name="identity")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn("/img/two-1.webp", self.server.paths())
        self.assertNotIn("/img/two-1.jpeg", self.server.paths())
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_fails_on_a_wrong_work_id_without_downloading(self):
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        other = f"https://www.douyin.com/note/{OTHER_WORK_ID}"
        register_page(self.server, router_html(self.item), post_id=OTHER_WORK_ID)
        outcome, stage = self.download(selection, post=other, name="wrong-id")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(any(path.startswith("/img/") for path in self.server.paths()))
        self.assertEqual(list(stage.rglob("*")), [])


    def test_selection_url_rejects_a_foreign_post_or_a_malformed_choice(self):
        canonical = f"https://www.douyin.com/note/{WORK_ID}"
        with self.assertRaises(douyin_gallery.GalleryError):
            douyin_gallery.selection_url("https://example.com/note/123",
                                         "image.1.0123456789abcdef")
        for bad in (
            "",
            "image.1.0123456789abcde",                 # too short
            "image.1.0123456789abcdef/../x",           # path-like
            "https://p3-sign.douyinpic.com/x.jpeg",    # an address, not a choice
            "image.1.0123456789abcdef?x-signature=s",  # signature-like
            "video.1.0123456789abcdef",                # unknown kind
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(douyin_gallery.GalleryError):
                    douyin_gallery.selection_url(canonical, bad)
        internal = douyin_gallery.selection_url(canonical, "audio.0.0123456789abcdef")
        self.assertEqual(internal, canonical + "#media=audio.0.0123456789abcdef")

    def test_media_cross_origin_redirect_and_unsolicited_partial_are_rejected(self):
        _outcome, entries = self.gallery()
        self.server.routes["/img/one-1.webp"] = Route(
            location=f"https://{OTHER_HOST}/img/one-1.jpeg"
        )
        self.server.routes["/img/one-1.jpeg"] = Route(
            location=f"https://{OTHER_HOST}/img/one-1.jpeg"
        )
        outcome, stage = self.download(entries[0]["selection"], name="redirect")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])
        self.assertNotIn("/img/one-1.jpeg", self.server.request_paths_for(OTHER_HOST))
        self.server.routes["/img/one-1.webp"] = Route(
            body=IMAGE_BYTES, content_type="image/webp", status=206
        )
        self.server.routes["/img/one-1.jpeg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg", status=206
        )
        outcome, stage = self.download(entries[0]["selection"], name="partial")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])


class DownloadJobDouyinEntryTest(unittest.TestCase):
    def test_the_existing_job_entry_point_carries_both_gallery_operations(self):
        from link_downloader.download_job import DownloadJob

        job = DownloadJob()
        self.addCleanup(job.deleteLater)
        with mock.patch.object(job.process, "start") as started:
            canonical = f"https://www.douyin.com/note/{WORK_ID}"
            job.start("inspect_douyin_gallery", canonical)
            self.assertEqual(job.request,
                             {"operation": "inspect_douyin_gallery", "url": canonical})
            self.assertTrue(job.active)
            self.assertTrue(started.called)
            job.active = False
            internal = douyin_gallery.selection_url(canonical, "image.1.0123456789abcdef")
            folder = Path(_scratch("douyin-job-"))
            self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
            job.start("download_douyin_media", internal, directory=str(folder),
                      height=None)
            self.assertEqual(job.request["operation"], "download_douyin_media")
            self.assertEqual(job.request["url"], internal)
            self.assertIsNone(job.request["height"])
            self.assertTrue(Path(job.request["stage"]).is_dir())
            self.assertTrue(Path(job.request["stage"]).name.startswith(".link-download-"))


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


class VideoQueueDouyinTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("douyin-queue-"))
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
        return douyin_gallery.selection_url(
            f"https://www.douyin.com/note/{WORK_ID}", selection
        )

    def test_douyin_task_persists_operation_and_dispatches_it(self):
        legacy = self.queue.enqueue(
            url=f"https://www.bilibili.com/video/BV1Legacy",
            name="旧任务.mp4", directory=str(self.temp), height=720,
        )
        douyin = self.queue.enqueue(
            url=self.internal(), name="图片 1 示例",
            directory=str(self.temp), height=None, operation="download_douyin_media",
        )
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(douyin)
        self.assertEqual(douyin["provider"], "video")
        self.assertEqual(douyin["operation"], "download_douyin_media")
        self.assertNotIn("operation", legacy)
        self.assertIn("#media=image.1.", douyin["url"])
        self.assertNotIn("x-signature", json.dumps(self.queue.tasks))
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download_douyin_media")
        self.assertEqual(self.worker.starts[-1]["url"], douyin["url"])
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertEqual(self.queue.tasks[douyin["id"]]["status"], "failed")
        self.queue.retry(douyin["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download_douyin_media")

    def test_running_douyin_task_can_be_cancelled_and_retried(self):
        task = self.queue.enqueue(
            url=self.internal(), name="实况 1",
            directory=str(self.temp), height=None, operation="download_douyin_media",
        )
        self.queue.start_next()
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "running")
        self.queue.cancel(task["id"])
        self.assertEqual(self.worker.cancels, 1)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download_douyin_media")

    def test_unknown_operation_is_not_stored(self):
        before = dict(self.queue.tasks)
        result = self.queue.enqueue(
            url=self.internal(), name="bad", directory=str(self.temp),
            height=None, operation="download_elsewhere",
        )
        self.assertIsNone(result)
        self.assertEqual(self.queue.tasks, before)
        self.assertNotIn("download_elsewhere", json.dumps(self.queue.tasks))
        self.assertEqual(self.worker.starts, [])

    def test_restart_reads_the_douyin_operation_and_completion(self):
        task = self.queue.enqueue(
            url=self.internal(), name="背景音乐",
            directory=str(self.temp), height=None, operation="download_douyin_media",
        )
        self.queue.start_next()
        target = self.temp / "背景音乐.mp3"
        target.write_bytes(AUDIO_BYTES)
        self.worker.finish({"kind": "result", "path": str(target)})
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.temp, worker=QueueWorker())
        self.addCleanup(lambda: (reopened.shutdown(), reopened.lock.unlock()))
        record = reopened.tasks[task["id"]]
        self.assertEqual(record["operation"], "download_douyin_media")
        self.assertEqual(record["url"], task["url"])
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["filePath"], str(target))


# ---------------------------------------------------------------------------
# History: one record per post, one binding per selected task
# ---------------------------------------------------------------------------


class DouyinHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("douyin-history-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.bridge = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(self.bridge.close)

    def test_selected_media_share_the_canonical_post_record(self):
        canonical = f"https://www.douyin.com/note/{WORK_ID}"
        history_id = self.bridge.record_parsed("video", canonical, "示例 图文")
        self.assertTrue(history_id)
        selections = ("image.1.0123456789abcdef", "live.1.0123456789abcdef",
                      "audio.0.0123456789abcdef")
        for index, selection in enumerate(selections, start=1):
            internal = douyin_gallery.selection_url(canonical, selection)
            self.assertTrue(internal.startswith(canonical + "#media="))
            path = self.temp / f"媒体 {index}.bin"
            path.write_bytes(b"x" * (index + 1))
            task = {"id": f"douyin-{index}", "provider": "video",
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
        self.assertEqual(entry.reopen_url, canonical)
        self.assertNotIn("#media=", entry.reopen_url)
        self.assertEqual({item.task_id for item in entry.files},
                         {"douyin-1", "douyin-2", "douyin-3"})
        # The queue addresses carry the selection, but no CDN query or host.
        for selection in selections:
            internal = douyin_gallery.selection_url(canonical, selection)
            self.assertNotIn("x-signature", internal)
            self.assertNotIn("douyinpic", internal)
            self.assertNotIn("douyinvod", internal)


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

    def cancel(self):
        self.active = False
        self.completed.emit({"kind": "cancelled"})


DOUYIN_RESULT = {
    "kind": "result",
    "title": "示例 图文",
    "entries": [
        {"index": 1, "title": "图片 1", "media_kind": "image",
         "selection": "image.1.0123456789abcdef"},
        {"index": 2, "title": "实况 1", "media_kind": "live",
         "selection": "live.1.0123456789abcdef"},
        {"index": 3, "title": "图片 2", "media_kind": "image",
         "selection": "image.2.0123456789abcdef"},
        {"index": 4, "title": "背景音乐", "media_kind": "audio",
         "selection": "audio.0.0123456789abcdef"},
    ],
}


class LinkPageDouyinTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("douyin-ui-"))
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

    def run_parse(self, text, result=DOUYIN_RESULT):
        self.job.responses.clear()
        if result is not None:
            self.job.responses["inspect_douyin_gallery"] = [result]
        self.page.text.setPlainText(text)
        self.page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not self.page.parsing and not self.job.active),
            [entry["status"] for entry in self.page.entries],
        )
        return self.page.entries

    def detail(self, count=4):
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
        entries = self.run_parse(f"https://m.douyin.com/share/note/{WORK_ID}/")
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_douyin_gallery"])
        self.assertEqual(self.job.starts[0]["url"],
                         f"https://m.douyin.com/share/note/{WORK_ID}/")
        self.assertEqual(entries[0]["status"], "ready")
        self.assertEqual(entries[0]["title"], "示例 图文")
        self.assertEqual(len(entries[0]["collection"]), 4)
        # Ordinary video links keep the original single-video route.
        self.job.starts.clear()
        self.job.responses["inspect"] = [{"kind": "result", "title": "普通视频",
                                          "heights": [720]}]
        self.run_parse(f"https://www.douyin.com/video/{WORK_ID}", result=None)
        self.assertEqual(self.job.starts[0]["operation"], "inspect")

    def test_short_link_uses_worker_canonical_identity(self):
        result = dict(DOUYIN_RESULT, canonical_url=f"https://www.douyin.com/note/{WORK_ID}")
        entries = self.run_parse("https://v.douyin.com/AbCdEf/", result)
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_douyin_gallery"])
        self.assertEqual(self.job.starts[0]["url"], "https://v.douyin.com/AbCdEf/")
        self.assertEqual(entries[0]["status"], "ready")
        self.assertEqual(entries[0]["canonical_url"], f"https://www.douyin.com/note/{WORK_ID}")

    def test_short_link_video_falls_back_to_the_returned_canonical_address(self):
        canonical = f"https://www.douyin.com/video/{WORK_ID}"
        self.job.responses.clear()
        self.job.responses["inspect_douyin_gallery"] = [
            {"kind": "result", "media_type": "video", "inspect_url": canonical}
        ]
        self.job.responses["inspect"] = [
            {"kind": "result", "title": "普通视频", "heights": [720]}
        ]
        self.page.text.setPlainText("https://v.douyin.com/AbCdEf/")
        self.page.parse_button.click()
        self.assertTrue(wait_until(
            lambda: not self.page.parsing and not self.job.active
        ), self.job.starts)
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_douyin_gallery", "inspect"])
        self.assertEqual(self.job.starts[1]["url"], canonical)
        self.assertEqual(self.page.entries[0]["status"], "ready")

    def test_web_button_does_not_take_over_a_douyin_note(self):
        self.page.text.setPlainText(f"https://www.douyin.com/note/{WORK_ID}")
        button = self.page.findChild(QPushButton, "inspectWebMediaButton")
        self.assertIsNotNone(button)
        button.click()
        self.assertTrue(wait_until(lambda: not self.page.parsing and not self.job.active))
        self.assertEqual(self.job.starts, [])
        self.assertEqual(self.page.entries[0]["status"], "issue")
        self.assertIn("识别并解析", self.page.entries[0]["message"])

    def test_gallery_list_starts_unchecked_and_only_checked_items_enqueue(self):
        self.run_parse(f"https://www.douyin.com/note/{WORK_ID}")
        entry = self.detail()
        rows = [self.page.collection_tree.topLevelItem(i) for i in range(4)]
        self.assertTrue(all(row.checkState(0) == Qt.CheckState.Unchecked for row in rows))
        self.assertFalse(self.page.collection_tree.isHidden())
        self.assertEqual(self.page.collection_tree.accessibleName(), "抖音图文媒体列表")
        rows[1].setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(task["operation"], "download_douyin_media")
        self.assertEqual(task["provider"], "video")
        self.assertEqual(task["url"],
                         douyin_gallery.selection_url(
                             f"https://www.douyin.com/note/{WORK_ID}",
                             "live.1.0123456789abcdef"))
        self.assertNotIn("douyinpic", task["url"])
        self.assertNotIn("x-signature", task["url"])
        self.assertIn("实况 1", task["name"])
        # Re-clicking never queues the same item twice.
        self.page.add_button.click()
        self.assertEqual(len(self.queue.tasks), 1)
        self.assertEqual(entry.get("entry_states"), {2: "done"})

    def test_selected_media_bind_one_canonical_history_record(self):
        self.run_parse(f"https://www.douyin.com/note/{WORK_ID}")
        entry = self.detail()
        for index in (0, 1, 3):
            self.page.collection_tree.topLevelItem(index).setCheckState(
                0, Qt.CheckState.Checked
            )
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 3))
        from contextlib import closing
        with closing(sqlite3.connect(self.bridge.db_path)) as connection:
            rows = connection.execute(
                "SELECT task_id, history_id FROM task_bindings WHERE source = 'video'"
            ).fetchall()
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({row[1] for row in rows}), 1)
        history_id = rows[0][1]
        history = self.bridge.store.search("", source="video")
        page_history = next(item for item in history if item.history_id == history_id)
        self.assertEqual(page_history.reopen_url,
                         f"https://www.douyin.com/note/{WORK_ID}")
        self.assertNotIn("#media=", page_history.reopen_url)
        self.assertEqual({row[0] for row in rows}, set(self.queue.tasks))
        self.assertEqual(entry["status"], "queued")

    def test_partial_enqueue_failure_keeps_the_missing_item_selectable(self):
        self.run_parse(f"https://www.douyin.com/note/{WORK_ID}")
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
            self.assertTrue(wait_until(lambda: not self.job.active))
            self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 2))
            self.assertEqual(entry["status"], "ready")
            self.assertEqual(entry["entry_states"].get(2), "failed")
            self.assertIn("未加入", entry["message"])
            # Only the missing item is attempted on the next add.
            calls.clear()
            self.page.add_button.click()
            self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 3))
            self.assertEqual(len(calls), 1, calls)
            self.assertIn("live.1.", calls[0])
            self.assertEqual(entry["status"], "queued")

    def test_gallery_error_and_empty_result_are_reported_without_leaking(self):
        entries = self.run_parse(f"https://www.douyin.com/note/{WORK_ID}",
                                 result={"kind": "error",
                                         "text": "无法读取抖音分享页，请检查网络后重试。"})
        self.assertEqual(entries[0]["status"], "failed")
        self.assertTrue(self.page.notice.text())
        self.assertNotIn("douyinpic", self.page.notice.text())
        empty = {"kind": "result", "title": "空作品", "entries": []}
        entries = self.run_parse(f"https://www.douyin.com/note/{WORK_ID}", empty)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("没有", entries[0]["message"])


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
    history = connection.execute(
        "SELECT history_id, reopen_url FROM histories WHERE source = 'video'"
    ).fetchall()
print(json.dumps({"tasks": tasks, "bindings": bindings, "files": files,
                  "history": history}, ensure_ascii=False))
"""


class DouyinRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("douyin-restart-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        (self.temp / "data").mkdir()

    def test_chinese_names_and_canonical_history_survive_a_fresh_process(self):
        worker = QueueWorker()
        queue = VideoQueue(self.temp / "data", worker=worker)
        bridge = HistoryBridge(self.temp / "data" / "history.sqlite3")
        canonical = f"https://www.douyin.com/note/{WORK_ID}"
        history_id = bridge.record_parsed("video", canonical, "示例 图文")
        tasks = []
        for index, kind in enumerate(("图片", "实况视频", "背景音乐"), start=1):
            selection = ("image.1.0123456789abcdef" if kind == "图片" else
                         "live.1.0123456789abcdef" if kind == "实况视频" else
                         "audio.0.0123456789abcdef")
            task = queue.enqueue(
                url=douyin_gallery.selection_url(canonical, selection),
                name=f"{kind} 示例 图文",
                directory=str(self.temp), height=None,
                operation="download_douyin_media",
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
        for _kind, task in tasks:
            self.assertEqual(by_id[task["id"]]["operation"], "download_douyin_media")
            self.assertIn("#media=", by_id[task["id"]]["url"])
            self.assertEqual(by_id[task["id"]]["name"][:2], _kind[:2])
        self.assertEqual({row[1] for row in snapshot["bindings"]}, {history_id})
        self.assertEqual({row[0] for row in snapshot["files"]},
                         {tasks[0][1]["id"]})
        self.assertEqual([(row[0], row[1]) for row in snapshot["history"]],
                         [(history_id, canonical)])


if __name__ == "__main__":
    unittest.main()
