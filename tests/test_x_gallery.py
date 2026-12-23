"""Offline acceptance for public X image galleries and mixed-post downloads.

Task #74.  Nothing leaves this machine: the production worker runs in a child
process with only the ``x_gallery._fetch_status`` seam and the DNS resolver
seam replaced.  Post metadata is a fixture of Twitter v1.1-shaped JSON; every
download still goes through the real bounded HTTPS client, the status / MIME /
body-limit checks and the same-origin redirect guard against a loopback
fixture.

The suite covers unified-entry routing, the single allowed ordinary-video
fallback, pure images, mixed images/videos/animated GIFs, quoted posts and
cards, wrong ids and access errors, per-item explicit links that keep the old
route, the media-domain boundary, signature rotation, selection-only
downloads, the queue's ``download_x_media`` operation, one canonical history
record per post, partial-failure re-enqueueing and a fresh-process UTF-8
read-back.  Existing Douyin, Kuaishou and web-media routes are checked to stay
unchanged.
"""

from __future__ import annotations

import copy
import http.server
import json
import os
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

ACCEPT = ROOT / ".tmp" / "x-gallery-74-acceptance"
ACCEPT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from link_downloader import douyin_gallery  # noqa: E402
from link_downloader import kuaishou_gallery  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader import x_gallery  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.link_input import InputIssue, LinkCandidate, parse_links  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None

PAGE_HOSTS = ("x.com", "www.x.com", "twitter.com", "www.twitter.com",
              "mobile.twitter.com")
MEDIA_HOSTS = ("pbs.twimg.com", "video.twimg.com")
OTHER_HOST = "other.test"
HOSTS = ("pbs.twimg.com", "video.twimg.com", OTHER_HOST)

HTML_LIMIT = 1024 * 1024
MEDIA_LIMIT = 256 * 1024 * 1024

POST_ID = "1234567890123456789"
OTHER_ID = "9876543210987654321"

DIRECT_URLS = (
    f"https://x.com/example_user/status/{POST_ID}",
    f"https://www.x.com/example_user/status/{POST_ID}",
    f"https://twitter.com/example_user/status/{POST_ID}",
    f"https://www.twitter.com/example_user/status/{POST_ID}",
    f"https://mobile.twitter.com/example_user/status/{POST_ID}",
    f"https://x.com/i/web/status/{POST_ID}",
    f"https://twitter.com/i/web/status/{POST_ID}",
)
CANONICAL = f"https://x.com/i/web/status/{POST_ID}"

IMAGE_A = "https://pbs.twimg.com/media/1111111111111111111?format=jpg&name=orig"
IMAGE_A_PATH = "/media/1111111111111111111"
IMAGE_B = "https://pbs.twimg.com/media/2222222222222222222?format=jpg&name=orig"
IMAGE_B_PATH = "/media/2222222222222222222"
THUMB = "https://pbs.twimg.com/ext_tw_video_thumb/9001/pu/img/thumb.jpg"
THUMB_PATH = "/ext_tw_video_thumb/9001/pu/img/thumb.jpg"
VIDEO_PATH = "/ext_tw_video/9001/pu/vid/1280x720/hi.mp4"
VIDEO_BEST = f"https://video.twimg.com{VIDEO_PATH}?tag=12"
VIDEO_LOW = "https://video.twimg.com/ext_tw_video/9001/pu/vid/480x270/lo.mp4?tag=12"
HLS = "https://video.twimg.com/ext_tw_video/9001/pu/pl/playlist.m3u8?tag=12"
GIF_PATH = "/tweet_video/9002/gif.mp4"
GIF_URL = f"https://video.twimg.com{GIF_PATH}?tag=12"

IMAGE_BYTES = b"\xff\xd8\xff\xe1" + bytes(range(256)) * 16
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 20
GIF_BYTES = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 8


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    _ensure_certificate()


def tearDownModule():
    # The scratch folders are removed once, so the evidence directory only
    # keeps the certificate and the run logs.
    for folder in Path(ACCEPT).glob("x-*"):
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)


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


def gallery_error_type():
    """The module's fixed public error, whichever name the module exports."""
    for name in ("XGalleryError", "GalleryError", "XError"):
        value = getattr(x_gallery, name, None)
        if isinstance(value, type) and issubclass(value, Exception):
            return value
    return Exception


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
    names += ["DNS:twimg.com", "DNS:*.twimg.com"]
    config = ACCEPT / "fixture-openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
        f"[dn]\nCN={MEDIA_HOSTS[0]}\n"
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
        content_type: str | None = "image/jpeg",
        status: int = 200,
        location: str | None = None,
        headers: dict | None = None,
        declared_length: int | None = None,
    ):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.headers = dict(headers or {})
        self.declared_length = declared_length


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
        length = (route.declared_length
                  if route.declared_length is not None else len(route.body))
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if route.body:
            try:
                self.wfile.write(route.body)
            except OSError:
                pass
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


class MediaServer:
    def __init__(self):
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

    def paths(self):
        return [item["path"] for item in self.requests]

    def request_paths_for(self, host):
        return [item["path"] for item in self.requests if item["host"] == host]


# ---------------------------------------------------------------------------
# Synthetic Twitter v1.1 status objects
# ---------------------------------------------------------------------------


def photo(media_id="1111111111111111111", *, url=None, kind="photo", width=1200, height=800):
    media_id = str(media_id)
    src = url if url is not None else f"https://pbs.twimg.com/media/{media_id}"
    return {
        "id": int(media_id) if media_id.isdigit() else 1,
        "id_str": media_id,
        "type": kind,
        "media_url": src,
        "media_url_https": src,
        "display_url": f"pic.x.com/{media_id}",
        "original_info": {"width": width, "height": height},
        "sizes": {
            "small": {"w": 680, "h": 453, "resize": "fit"},
            "orig": {"w": width, "h": height, "resize": "fit"},
        },
    }


def video_media(*, media_id="9001", variants=None, thumb=THUMB, kind="video"):
    return {
        "id": int(media_id),
        "id_str": media_id,
        "type": kind,
        "media_url": thumb,
        "media_url_https": thumb,
        "original_info": {"width": 1280, "height": 720},
        "video_info": {
            "aspect_ratio": [16, 9],
            "duration_millis": 30000,
            "variants": list(variants if variants is not None else [
                {"bitrate": 256000, "content_type": "video/mp4", "url": VIDEO_LOW},
                {"bitrate": 2176000, "content_type": "video/mp4", "url": VIDEO_BEST},
                {"content_type": "application/x-mpegURL", "url": HLS},
            ]),
        },
    }


def status(
    *,
    post_id=POST_ID,
    text="示例 图文 https://t.co/abc123",
    media=None,
    quoted=None,
    card=None,
    include_id_str=True,
    include_id=True,
    id_str=None,
    numeric_id=None,
):
    body = {
        "id_str": id_str if id_str is not None else str(post_id),
        "id": numeric_id if numeric_id is not None else int(post_id),
        "full_text": text,
        "created_at": "Fri Dec 11 10:00:00 +0000 2026",
        "favorite_count": 12,
        "retweet_count": 3,
        "reply_count": 1,
        "lang": "zh",
        "user": {"name": "公开作者", "screen_name": "example_user",
                 "id_str": "4242"},
        "extended_entities": {"media": list(media or ())},
    }
    if not include_id_str:
        body.pop("id_str", None)
    if not include_id:
        body.pop("id", None)
    if quoted is not None:
        body["quoted_status"] = quoted
    if card is not None:
        body["card"] = card
    return body


def player_card():
    return {
        "name": "player",
        "binding_values": {
            "player_url": {"type": "STRING", "string_value":
                           "https://video.example.test/player/one.mp4"},
        },
    }


def syndication_status(*, original_media, quoted_media, post_id=POST_ID,
                       text="示例 引用 https://t.co/abc123"):
    """The locked extractor's syndication shape.

    The original post owns ``mediaDetails`` and the quoted post owns its own
    ``mediaDetails``; the extractor then builds one ``extended_entities.media``
    list out of *both*, so that list alone is not the original post's media.
    """
    quoted = {"id_str": "5555555555555555555",
              "id": 5555555555555555555,
              "text": "被引用的帖子",
              "user": {"name": "被引用作者", "screen_name": "quoted_user",
                       "id_str": "4343"},
              "mediaDetails": list(quoted_media)}
    body = {
        "id_str": str(post_id),
        "id": int(post_id),
        "text": text,
        "created_at": "Fri Dec 11 10:00:00 +0000 2026",
        "user": {"name": "公开作者", "screen_name": "example_user",
                 "id_str": "4242"},
        "mediaDetails": list(original_media),
        "quoted_tweet": quoted,
        "extended_entities": {"media": list(original_media) + list(quoted_media)},
    }
    return body


def register_media(server):
    server.routes[IMAGE_A_PATH] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[IMAGE_B_PATH] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[THUMB_PATH] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[VIDEO_PATH] = Route(body=VIDEO_BYTES, content_type="video/mp4")
    server.routes[GIF_PATH] = Route(body=GIF_BYTES, content_type="video/mp4")


# ---------------------------------------------------------------------------
# Worker child
# ---------------------------------------------------------------------------

_RUNNER = r"""
import copy
import ipaddress
import json
import os
import socket
from pathlib import Path

import link_downloader.web_media as wm
import link_downloader.x_gallery as xg

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("X_TEST_MAP", "{}"))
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
    if hasattr(xg, _name):
        setattr(xg, _name, fake)

status_file = Path(os.environ["X_TEST_STATUS_FILE"])
calls_file = Path(os.environ["X_TEST_CALLS"])
statuses = json.loads(status_file.read_text(encoding="utf-8"))


def fake_status(post_id):
    with calls_file.open("a", encoding="utf-8") as handle:
        handle.write(str(post_id) + "\n")
    if not statuses:
        raise RuntimeError("no status fixture")
    item = statuses.pop(0) if len(statuses) > 1 else statuses[0]
    if isinstance(item, dict) and "__raise__" in item:
        from yt_dlp.utils import DownloadError
        raise DownloadError(item["__raise__"])
    return copy.deepcopy(item)


xg._fetch_status = fake_status

from link_downloader.worker import main

main()
"""


# ---------------------------------------------------------------------------
# Routing and the shared reference object
# ---------------------------------------------------------------------------


class XRoutingTest(unittest.TestCase):
    def candidate(self, text):
        result = parse_links(text)
        self.assertEqual(len(result), 1, result)
        self.assertIsInstance(result[0], LinkCandidate, result)
        self.assertEqual(result[0].line, 1)
        return result[0]

    def test_every_supported_direct_route_has_one_canonical_reference(self):
        for text in DIRECT_URLS:
            with self.subTest(text=text):
                candidate = self.candidate(text)
                # The shared text parser keeps the original address; only the
                # gallery reference normalizes it.
                self.assertEqual(candidate.url, text)
                ref = x_gallery.gallery_ref(candidate.url)
                self.assertIsNotNone(ref, text)
                self.assertEqual(ref.canonical_url, CANONICAL)
                self.assertEqual(ref.post_id, POST_ID)

    def test_tracking_query_fragment_and_one_trailing_slash_are_dropped(self):
        shapes = [
            f"https://x.com/example_user/status/{POST_ID}/",
            f"https://www.x.com/example_user/status/{POST_ID}?s=20&t=abc",
            f"https://twitter.com/example_user/status/{POST_ID}/#fragment",
            f"https://mobile.twitter.com/i/web/status/{POST_ID}/?s=1#x",
        ]
        canonical = {x_gallery.gallery_ref(text).canonical_url for text in shapes}
        self.assertEqual(canonical, {CANONICAL})

    def test_explicit_443_is_accepted_and_default_https_is_required(self):
        for text in (
            f"https://x.com:443/example_user/status/{POST_ID}",
            f"https://mobile.twitter.com:443/i/web/status/{POST_ID}",
        ):
            with self.subTest(text=text):
                ref = x_gallery.gallery_ref(text)
                self.assertIsNotNone(ref)
                self.assertEqual(ref.canonical_url, CANONICAL)

    def test_non_https_userinfo_odd_ports_and_malformed_paths_are_not_galleries(self):
        rejected = [
            f"http://x.com/example_user/status/{POST_ID}",
            f"https://user:pw@x.com/example_user/status/{POST_ID}",
            f"https://user@x.com/example_user/status/{POST_ID}",
            f"https://x.com:8443/example_user/status/{POST_ID}",
            f"https://x.com:/example_user/status/{POST_ID}",
            f"https://x.com/example_user/status/{POST_ID}/extra",
            f"https://x.com/example_user/status/{POST_ID}//",
            "https://x.com/example_user/status/",
            "https://x.com/example_user/status/abc",
            f"https://x.com/example_user/status/{POST_ID}abc",
            f"https://x.com/example_user/statuses/{POST_ID}",
            f"https://x.com/statuses/{POST_ID}",
            f"https://x.com/example_user/status/{POST_ID}/..",
        ]
        for text in rejected:
            with self.subTest(text=text):
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(x_gallery.gallery_ref(text))

    def test_non_ascii_identifiers_are_rejected(self):
        for text in (
            f"https://x.com/用户/status/{POST_ID}",
            f"https://x.com/example_user/status/١٢٣٤٥",
            f"https://x.com/example%5Fuser/status/{POST_ID}",
            f"https://x.com/example user/status/{POST_ID}",
            f"https://x.com/example_user/status/{POST_ID}%20",
            "https://x.com/example\u200buser/status/" + POST_ID,
        ):
            with self.subTest(text=text):
                self.assertIsNone(x_gallery.gallery_ref(text))

    def test_per_item_links_short_links_and_profiles_keep_the_old_route(self):
        unchanged = [
            f"https://x.com/example_user/status/{POST_ID}/photo/1",
            f"https://x.com/example_user/status/{POST_ID}/video/1",
            f"https://mobile.twitter.com/example_user/status/{POST_ID}/photo/2",
            f"https://x.com/example_user/status/{POST_ID}/video/1/",
            "https://t.co/AbCdEf",
            "https://x.com/example_user",
            "https://x.com/example_user/",
            "https://x.com/",
            f"https://x.com/i/status/{POST_ID}",
            f"https://x.com/example_user/status/{POST_ID}/likes",
        ]
        for text in unchanged:
            with self.subTest(text=text):
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(x_gallery.gallery_ref(text))

    def test_lookalike_hosts_and_other_sites_are_not_treated_as_x_posts(self):
        for text in (
            f"https://x.com.example.test/example_user/status/{POST_ID}",
            f"https://x.com.evil.test/example_user/status/{POST_ID}",
            f"https://twitter.com.evil.test/example_user/status/{POST_ID}",
            f"https://evil-x.com/example_user/status/{POST_ID}",
            f"https://m.twitter.com/example_user/status/{POST_ID}",
            f"https://x.com@evil.test/example_user/status/{POST_ID}",
        ):
            with self.subTest(text=text):
                self.assertIsNone(x_gallery.gallery_ref(text))

    def test_gallery_ref_exposes_only_the_canonical_post_identity(self):
        ref = x_gallery.gallery_ref(
            f"https://mobile.twitter.com/i/web/status/{OTHER_ID}/?s=9"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.post_id, OTHER_ID)
        self.assertEqual(ref.canonical_url,
                         f"https://x.com/i/web/status/{OTHER_ID}")
        for bad in (
            "https://example.com/status/123",
            f"http://x.com/i/web/status/{POST_ID}",
            "https://t.co/AbCdEf",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(x_gallery.gallery_ref(bad))


# ---------------------------------------------------------------------------
# Inspection
# ---------------------------------------------------------------------------


class XWorkerTest(unittest.TestCase):
    def setUp(self):
        self.server = MediaServer()
        self.addCleanup(self.server.close)
        self.temp = Path(_scratch("x-worker-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        register_media(self.server)
        self.last_frames = []
        self.last_stderr = ""
        self.last_fetches = []

    def mapping(self):
        return {host: self.server.port for host in HOSTS}

    def run_worker(self, request, *, statuses=None, timeout=90,
                   extra_env=None, mapping_override=None):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"
        env["ALL_PROXY"] = "http://127.0.0.1:9"
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["SSL_CERT_FILE"] = str(CERT)
        # Every text stream in the child is UTF-8 regardless of the parent
        # console code page.
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["X_TEST_MAP"] = json.dumps(mapping_override or self.mapping())
        fixture = Path(_scratch("x-status-"))
        status_file = fixture / "status.json"
        calls_file = fixture / "calls.txt"
        status_file.write_text(
            json.dumps(statuses or [status()], ensure_ascii=False),
            encoding="utf-8",
        )
        env["X_TEST_STATUS_FILE"] = str(status_file)
        env["X_TEST_CALLS"] = str(calls_file)
        env.update(extra_env or {})
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", _RUNNER],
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
        self.last_fetches = (calls_file.read_text(encoding="utf-8").splitlines()
                             if calls_file.exists() else [])
        kinds = [frame.get("kind") for frame in frames]
        self.assertIn("ready", kinds, (frames, self.last_stderr))
        outcomes = [frame for frame in frames if frame.get("kind") in {"result", "error"}]
        self.assertEqual(len(outcomes), 1, (frames, self.last_stderr))
        return outcomes[0]

    def inspect(self, url=None, **kwargs):
        return self.run_worker(
            {"operation": "inspect_x_gallery", "url": url or CANONICAL},
            **kwargs,
        )

    def download(self, selection, *, post=None, name="stage", statuses=None, **kwargs):
        post = post or CANONICAL
        internal = x_gallery.selection_url(post, selection)
        stage = self.temp / name
        stage.mkdir(parents=True, exist_ok=True)
        outcome = self.run_worker(
            {"operation": "download_x_media", "url": internal,
             "stage": str(stage), "height": None},
            statuses=statuses,
            **kwargs,
        )
        return outcome, stage

    def gallery(self, outcome=None):
        outcome = outcome or self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("media_type"), "gallery", outcome)
        entries = outcome["entries"]
        self.assertTrue(entries)
        for position, entry in enumerate(entries, start=1):
            self.assertEqual(entry["index"], position)
            self.assertIn(entry["media_kind"], {"image", "video"})
            self.assertTrue(isinstance(entry["title"], str) and entry["title"].strip())
            self.assertTrue(isinstance(entry["selection"], str) and entry["selection"])
            self.assertTrue(entry["selection"].startswith(
                entry["media_kind"] + "."), entry)
            self.assertNotIn("/", entry["selection"])
            self.assertNotIn("?", entry["selection"])
            self.assertNotIn("#", entry["selection"])
        self.assertNotIn("url", json.dumps(entries, ensure_ascii=False).lower())
        return outcome, entries

    def frame_text(self):
        return json.dumps(self.last_frames, ensure_ascii=False).lower()

    def assert_no_media_leak(self, text):
        lowered = text.lower()
        for needle in ("pbs.twimg", "video.twimg", "twimg.com", "tag=",
                       "/media/111", "/media/222", "/ext_tw_video/",
                       "player/one.mp4", "x-signature"):
            self.assertNotIn(needle, lowered, text)

    def test_pure_image_post_lists_photos_in_original_order(self):
        outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), photo("2222222222222222222"),
        ])]))
        self.assertIn("示例 图文", outcome.get("title") or "")
        self.assertNotIn("t.co", outcome.get("title") or "")
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "image"])
        self.assertEqual(len({item["selection"] for item in entries}), 2)
        self.assert_no_media_leak(json.dumps(entries, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # Inspection reads the status once and never a CDN resource.
        self.assertEqual(self.server.requests, [])
        self.assertEqual(self.last_fetches, [POST_ID])

    def test_mixed_post_keeps_original_order_with_animation_and_video(self):
        animation = video_media(
            media_id="9002", kind="animated_gif", thumb=THUMB,
            variants=[{"content_type": "video/mp4", "url": GIF_URL}],
        )
        outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), video_media(), animation, photo("2222222222222222222"),
        ])]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "video", "video", "image"])
        self.assertEqual(len({item["selection"] for item in entries}), 4)
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))

    def test_only_the_original_extended_media_is_listed(self):
        quoted = status(post_id="5555555555555555555", text="引用", media=[
            photo("555444333222111000"), video_media(media_id="9101"),
        ])
        outcome, entries = self.gallery(self.inspect(statuses=[status(
            media=[photo("1111111111111111111")], quoted=quoted,
        )]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        text = json.dumps(outcome, ensure_ascii=False)
        self.assertNotIn("555444333222111000", text)
        self.assertNotIn("9101", text)

    def test_syndication_shape_lists_only_the_original_post_media(self):
        # The syndication fallback mixes the quoted post's media into
        # ``extended_entities.media``; only the original post's own
        # ``mediaDetails`` may be listed.
        quoted_media = [photo("555444333222111000"),
                        video_media(media_id="9101")]
        case = syndication_status(
            original_media=[photo("1111111111111111111")],
            quoted_media=quoted_media,
        )
        outcome, entries = self.gallery(self.inspect(statuses=[case]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        text = json.dumps(outcome, ensure_ascii=False)
        self.assertNotIn("555444333222111000", text)
        self.assertNotIn("9101", text)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(self.last_fetches, [POST_ID])

    def test_syndication_shape_with_mixed_original_media_keeps_order(self):
        case = syndication_status(
            original_media=[photo("1111111111111111111"), video_media()],
            quoted_media=[photo("555444333222111000")],
        )
        outcome, entries = self.gallery(self.inspect(statuses=[case]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "video"])
        text = json.dumps(outcome, ensure_ascii=False)
        self.assertNotIn("555444333222111000", text)

    def test_original_video_card_or_hls_only_posts_are_ordinary_videos(self):
        for case in (
            status(media=[video_media()]),
            status(media=[], card=player_card()),
            status(media=[video_media(variants=[
                {"content_type": "application/x-mpegURL", "url": HLS},
            ])]),
        ):
            with self.subTest(case=json.dumps(case)[:80]):
                outcome = self.inspect(statuses=[case])
                self.assertEqual(outcome["kind"], "result", outcome)
                self.assertEqual(outcome.get("media_type"), "video", outcome)
                self.assertNotIn("entries", outcome)
                self.assertEqual(self.server.requests, [])

    def test_only_animated_gif_offers_format_choice_without_fetching_mp4(self):
        case = status(media=[video_media(
            media_id="9002", kind="animated_gif",
            variants=[{"content_type": "video/mp4", "url": GIF_URL}],
        )])
        outcome, entries = self.gallery(self.inspect(statuses=[case]))
        self.assertEqual(len(entries), 1)
        self.assertIs(entries[0]["animated"], True)
        self.assertEqual(entries[0]["media_kind"], "video")
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
        self.assertEqual(self.server.requests, [])

    def test_quoted_only_media_is_never_listed_or_probed(self):
        quoted_photos = status(post_id="5555555555555555555", text="引用", media=[
            photo("555444333222111000"), photo("666555444333222111"),
        ])
        outcome = self.inspect(statuses=[status(media=[], quoted=quoted_photos)])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_post_without_any_media_is_a_fixed_error(self):
        outcome = self.inspect(statuses=[status(media=[])])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])
        self.assertEqual(self.last_fetches, [POST_ID])

    def test_id_str_and_id_must_not_contradict_the_requested_post(self):
        cases = [
            status(id_str=OTHER_ID, numeric_id=int(POST_ID)),
            status(id_str=POST_ID, numeric_id=int(OTHER_ID)),
            status(id_str=OTHER_ID, numeric_id=int(OTHER_ID)),
            status(post_id=OTHER_ID, media=[photo("1111111111111111111")]),
            status(id_str=None, numeric_id=int(OTHER_ID),
                   media=[photo("1111111111111111111")]),
        ]
        for case in cases:
            with self.subTest(case=case.get("id_str"), numeric=case.get("id")):
                outcome = self.inspect(statuses=[case])
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(self.server.requests, [])

    def test_a_matching_numeric_id_alone_is_accepted(self):
        case = status(include_id_str=False, media=[photo("1111111111111111111")])
        outcome, entries = self.gallery(self.inspect(statuses=[case]))
        self.assertEqual(len(entries), 1)

    def test_access_deleted_rate_limit_and_login_errors_are_fixed_and_single(self):
        messages = (
            "HTTP Error 401: Unauthorized",
            "HTTP Error 403: Forbidden",
            "HTTP Error 404: Not Found",
            "HTTP Error 429: Too Many Requests",
            "Sign in to confirm you are not a bot",
        )
        for message in messages:
            with self.subTest(message=message):
                outcome = self.inspect(statuses=[{"__raise__": message}])
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertNotIn("HTTP", outcome["text"])
                self.assertNotIn("429", outcome["text"])
                self.assertEqual(len(self.last_fetches), 1, self.last_fetches)
                self.assertEqual(self.server.requests, [])

    def test_mixed_hls_only_media_is_counted_as_unavailable(self):
        hls_only = video_media(media_id="9003", variants=[
            {"content_type": "application/x-mpegURL", "url": HLS},
        ])
        outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), hls_only, photo("2222222222222222222"),
        ])]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "image"])
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 1,
                                outcome)
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))

    def test_untrusted_media_hosts_are_not_offered(self):
        evil_photo = photo("4444444444444444444", url="https://pbs.twimg.com.evil.test/media/4444444444444444444")
        evil_video = video_media(media_id="9004", variants=[
            {"bitrate": 1, "content_type": "video/mp4",
             "url": f"https://cdn.video.twimg.com.evil.test{VIDEO_PATH}"},
        ])
        outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), evil_photo, evil_video,
        ])]))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["media_kind"], "image")
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 2,
                                outcome)
        self.assertEqual(self.server.requests, [])

    def test_a_foreign_media_host_is_never_requested_on_download(self):
        # The post's second photo points at a foreign host: it is not offered
        # and its address is never requested, not even for the offered item.
        evil = photo("4444444444444444444",
                     url="https://pbs.twimg.com.evil.test/media/4444444444444444444")
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), evil,
        ])]))
        self.assertEqual(len(entries), 1)
        self.server.requests.clear()
        outcome, stage = self.download(
            entries[0]["selection"], name="evil-host",
            statuses=[status(media=[photo("1111111111111111111"), evil])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        self.assertEqual([item["path"] for item in self.server.requests],
                         [IMAGE_A_PATH])
        self.assertEqual(
            self.server.request_paths_for("pbs.twimg.com.evil.test"), [])

    def test_a_video_on_the_image_host_is_not_offered(self):
        # The exact host rule is per kind: a video may not be served from the
        # picture host and a picture may not be served from the video host.
        wrong = video_media(media_id="9005", variants=[
            {"bitrate": 1, "content_type": "video/mp4",
             "url": f"https://pbs.twimg.com{VIDEO_PATH}"},
        ])
        outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), wrong,
        ])]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 1,
                                outcome)
        self.assertEqual(self.server.requests, [])

    def test_a_query_only_address_without_stable_evidence_is_refused(self):
        # No media id and no file extension in the path: the query alone names
        # no stable resource, so the item is not offered.
        unstable = {
            "type": "photo",
            "media_url": "https://pbs.twimg.com/media?sig=abc",
            "media_url_https": "https://pbs.twimg.com/media?sig=abc",
        }
        outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), unstable,
        ])]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 1,
                                outcome)
        self.assertEqual(self.server.requests, [])

    def test_inspection_never_requests_media_and_hides_addresses(self):
        outcome = self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), video_media(),
        ])])
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(self.server.requests, [])
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # The internal selection carries no CDN query and no signature.
        for entry in outcome["entries"]:
            self.assertNotIn("format=", entry["selection"])
            self.assertNotIn("name=", entry["selection"])

    def test_query_refresh_keeps_the_selection_identity(self):
        first = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111", url=IMAGE_A),
            video_media(),
        ])]))[1]
        refreshed_photo = photo("1111111111111111111", url=(
            "https://pbs.twimg.com/media/1111111111111111111?format=jpg&name=large"
        ))
        refreshed_video = video_media(variants=[
            {"bitrate": 256000, "content_type": "video/mp4",
             "url": VIDEO_LOW.replace("tag=12", "tag=34")},
            {"bitrate": 2176000, "content_type": "video/mp4",
             "url": VIDEO_BEST.replace("tag=12", "tag=34")},
        ])
        second = self.gallery(self.inspect(statuses=[status(media=[
            refreshed_photo, refreshed_video,
        ])]))[1]
        self.assertEqual([item["selection"] for item in first],
                         [item["selection"] for item in second])

    # -- selected downloads ---------------------------------------------

    def test_only_the_selected_image_is_requested_and_saved(self):
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), photo("2222222222222222222"),
        ])]))
        self.server.requests.clear()
        outcome, stage = self.download(entries[1]["selection"], name="image",
                                       statuses=[status(media=[
                                           photo("1111111111111111111"), photo("2222222222222222222"),
                                       ])])
        self.assertEqual(outcome["kind"], "result", outcome)
        filename = outcome["filename"]
        self.assertEqual(Path(filename).name, filename)
        saved = stage / filename
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), IMAGE_BYTES)
        requested = self.server.paths()
        self.assertEqual(requested, [IMAGE_B_PATH], requested)
        request = self.server.requests[0]
        self.assertEqual(request["host"], "pbs.twimg.com")
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])
        self.assertTrue(
            any(frame.get("kind") == "progress" for frame in self.last_frames),
            self.last_frames,
        )
        self.assert_no_media_leak(self.last_stderr)
        self.assertEqual(self.last_fetches, [POST_ID])

    def test_selected_video_uses_the_highest_documented_mp4(self):
        # A mixed post: the same image and the same video position are listed
        # in the original media order, so the video entry is picked by its
        # media kind rather than by index.
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), video_media(),
        ])]))
        videos = [item for item in entries if item["media_kind"] == "video"]
        self.assertEqual(len(videos), 1, entries)
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "video"])
        self.server.requests.clear()
        outcome, stage = self.download(
            videos[0]["selection"], name="video",
            statuses=[status(media=[photo("1111111111111111111"), video_media()])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), VIDEO_BYTES)
        media = [item for item in self.server.requests]
        self.assertEqual(len(media), 1, media)
        self.assertEqual(media[0]["host"], "video.twimg.com")
        self.assertEqual(media[0]["path"], VIDEO_PATH)
        self.assertNotIn("480x270", media[0]["path"])
        self.assertFalse(any(path == THUMB_PATH for path in self.server.paths()))
        self.assertFalse(any(path.endswith(".m3u8") for path in self.server.paths()))
        # The unselected image is never requested.
        self.assertFalse(any(path == IMAGE_A_PATH for path in self.server.paths()))

    def test_animated_gif_is_independently_selectable(self):
        animation = video_media(
            media_id="9002", kind="animated_gif",
            variants=[{"content_type": "video/mp4", "url": GIF_URL}],
        )
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), animation,
        ])]))
        self.assertEqual(entries[1]["media_kind"], "video")
        self.server.requests.clear()
        outcome, stage = self.download(entries[1]["selection"], name="gif",
                                       statuses=[status(media=[
                                           photo("1111111111111111111"), animation,
                                       ])])
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), GIF_BYTES)
        self.assertEqual([item["path"] for item in self.server.requests], [GIF_PATH])

    def test_download_failure_status_mime_and_size_leave_no_file(self):
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"),
        ])]))
        selection = entries[0]["selection"]
        cases = {
            "missing": Route(body=b"", content_type="image/jpeg", status=404),
            "mime": Route(body=IMAGE_BYTES, content_type="text/html"),
            "huge": Route(body=b"", content_type="image/jpeg",
                          declared_length=MEDIA_LIMIT + 1),
            "empty": Route(body=b"", content_type="image/jpeg"),
        }
        for name, route in cases.items():
            with self.subTest(case=name):
                self.server.routes[IMAGE_A_PATH] = route
                outcome, stage = self.download(
                    selection, name=name,
                    statuses=[status(media=[photo("1111111111111111111", url=IMAGE_A)])],
                )
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [], name)

    def test_retry_reads_the_current_query_and_never_stores_it(self):
        # The same mixed post is read again on retry: the image keeps its
        # position and the video keeps its own position, only the temporary
        # query is refreshed.
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), video_media(),
        ])]))
        videos = [item for item in entries if item["media_kind"] == "video"]
        self.assertEqual(len(videos), 1, entries)
        selection = videos[0]["selection"]
        self.assertNotIn("tag", selection)
        refreshed = video_media(variants=[
            {"bitrate": 256000, "content_type": "video/mp4",
             "url": VIDEO_LOW.replace("tag=12", "tag=refreshed")},
            {"bitrate": 2176000, "content_type": "video/mp4",
             "url": VIDEO_BEST.replace("tag=12", "tag=refreshed")},
        ])
        outcome, stage = self.download(
            selection, name="retry-current",
            statuses=[status(media=[photo("1111111111111111111"), refreshed])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), VIDEO_BYTES)
        media = [item for item in self.server.requests if item["path"] == VIDEO_PATH]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertIn("refreshed", media[0]["query"])
        self.assertNotIn("refreshed", self.frame_text())
        self.assertNotIn("refreshed", self.last_stderr.lower())
        # The unselected image is still never requested.
        self.assertFalse(any(path == IMAGE_A_PATH for path in self.server.paths()))

    def test_retry_fails_when_the_selected_media_id_or_kind_changed(self):
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"), photo("2222222222222222222"),
        ])]))
        photo_selection = entries[0]["selection"]
        # Same position and kind, different stable media id.
        changed_id = status(media=[photo("3333333333333333333"), photo("2222222222222222222")])
        outcome, stage = self.download(photo_selection, name="changed-id",
                                       statuses=[changed_id])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(any(path == IMAGE_A_PATH for path in self.server.paths()))
        self.assertEqual(list(stage.rglob("*")), [])

        # Same id and position but a different media kind.
        swapped = status(media=[video_media(media_id="1111111111111111111"), photo("2222222222222222222")])
        outcome, stage = self.download(photo_selection, name="changed-kind",
                                       statuses=[swapped])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_without_media_id_uses_the_stable_authority_and_path(self):
        first_path = "/media/plain-one.jpg"
        first = {
            "type": "photo",
            "media_url": f"https://pbs.twimg.com{first_path}?format=jpg&name=orig",
            "media_url_https": f"https://pbs.twimg.com{first_path}?format=jpg&name=orig",
            "original_info": {"width": 800, "height": 600},
        }
        self.server.routes[first_path] = Route(body=IMAGE_BYTES,
                                               content_type="image/jpeg")
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[first])]))
        selection = entries[0]["selection"]

        refreshed = copy.deepcopy(first)
        refreshed["media_url_https"] = refreshed["media_url"] = (
            f"https://pbs.twimg.com{first_path}?format=jpg&name=small"
        )
        outcome, stage = self.download(
            selection, name="plain-refresh",
            statuses=[status(media=[refreshed])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)

        moved = copy.deepcopy(first)
        moved["media_url_https"] = moved["media_url"] = (
            "https://pbs.twimg.com/media/plain-two.jpg?format=jpg&name=orig"
        )
        outcome, stage = self.download(
            selection, name="plain-moved",
            statuses=[status(media=[moved])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertFalse(any(path == "/media/plain-two.jpg"
                             for path in self.server.paths()))
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_fails_on_a_wrong_post_id_without_downloading(self):
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"),
        ])]))
        selection = entries[0]["selection"]
        other = f"https://x.com/i/web/status/{OTHER_ID}"
        # The address names the other post, but the fake status returns this
        # post's id, so the re-read must refuse instead of downloading.
        outcome, stage = self.download(
            selection, post=other, name="wrong-id",
            statuses=[status(media=[photo("1111111111111111111")])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(any(path == IMAGE_A_PATH for path in self.server.paths()))
        self.assertEqual(list(stage.rglob("*")), [])

    def test_selection_url_rejects_a_foreign_post_or_malformed_choice(self):
        with self.assertRaises(gallery_error_type()):
            x_gallery.selection_url("https://example.com/i/web/status/123",
                                    "image.1.0123456789abcdef")
        for bad in (
            "",
            "image.1",
            "image.1.0123456789abcde",
            "image.1.0123456789abcdef/../x",
            "https://pbs.twimg.com/media/1111111111111111111",
            "image.1.0123456789abcdef?tag=12",
            "audio.1.0123456789abcdef",
            "gallery.1.0123456789abcdef",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(gallery_error_type()):
                    x_gallery.selection_url(CANONICAL, bad)
        selection = "video.2.0123456789abcdef"
        internal = x_gallery.selection_url(CANONICAL, selection)
        self.assertEqual(internal, CANONICAL + "#media=" + selection)
        self.assertNotIn("twimg", internal)

    def test_media_cross_origin_redirect_and_unsolicited_partial_are_rejected(self):
        _outcome, entries = self.gallery(self.inspect(statuses=[status(media=[
            photo("1111111111111111111"),
        ])]))
        self.server.routes[IMAGE_A_PATH] = Route(
            location=f"https://{OTHER_HOST}{IMAGE_A_PATH}"
        )
        outcome, stage = self.download(
            entries[0]["selection"], name="redirect",
            statuses=[status(media=[photo("1111111111111111111")])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])
        self.assertNotIn(IMAGE_A_PATH,
                         self.server.request_paths_for(OTHER_HOST))
        self.server.routes[IMAGE_A_PATH] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg", status=206
        )
        outcome, stage = self.download(
            entries[0]["selection"], name="partial",
            statuses=[status(media=[photo("1111111111111111111")])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_download_rejects_a_foreign_or_malformed_internal_address(self):
        for internal in (
            f"https://example.com/i/web/status/{POST_ID}#media=image.1.0123456789abcdef",
            f"{CANONICAL}#media=image.1.bad",
            CANONICAL,
            f"{CANONICAL}#media=https://pbs.twimg.com/media/1111111111111111111",
        ):
            with self.subTest(internal=internal):
                stage = self.temp / "invalid"
                stage.mkdir(parents=True, exist_ok=True)
                outcome = self.run_worker(
                    {"operation": "download_x_media", "url": internal,
                     "stage": str(stage), "height": None},
                )
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [])


class DownloadJobXEntryTest(unittest.TestCase):
    def test_the_existing_job_entry_point_carries_both_gallery_operations(self):
        from link_downloader.download_job import DownloadJob

        job = DownloadJob()
        self.addCleanup(job.deleteLater)
        with mock.patch.object(job.process, "start") as started:
            job.start("inspect_x_gallery", CANONICAL)
            self.assertEqual(job.request,
                             {"operation": "inspect_x_gallery", "url": CANONICAL})
            self.assertTrue(job.active)
            self.assertTrue(started.called)
            job.active = False
            internal = x_gallery.selection_url(CANONICAL,
                                               "image.1.0123456789abcdef")
            folder = Path(_scratch("x-job-"))
            self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
            job.start("download_x_media", internal, directory=str(folder),
                      height=None)
            self.assertEqual(job.request["operation"], "download_x_media")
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


class VideoQueueXTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("x-queue-"))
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
        return x_gallery.selection_url(CANONICAL, selection)

    def test_x_task_persists_operation_and_dispatches_it(self):
        legacy = self.queue.enqueue(
            url="https://www.bilibili.com/video/BV1Legacy",
            name="旧任务.mp4", directory=str(self.temp), height=720,
        )
        gallery = self.queue.enqueue(
            url=self.internal(), name="图片 1 示例",
            directory=str(self.temp), height=None,
            operation="download_x_media",
        )
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(gallery)
        self.assertEqual(gallery["provider"], "video")
        self.assertEqual(gallery["operation"], "download_x_media")
        self.assertNotIn("operation", legacy)
        self.assertIn("#media=image.1.", gallery["url"])
        self.assertNotIn("twimg", json.dumps(self.queue.tasks))
        self.assertNotIn("tag=", json.dumps(self.queue.tasks))
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_x_media")
        self.assertEqual(self.worker.starts[-1]["url"], gallery["url"])
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertEqual(self.queue.tasks[gallery["id"]]["status"], "failed")
        self.queue.retry(gallery["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_x_media")

    def test_running_x_task_can_be_cancelled_and_retried(self):
        task = self.queue.enqueue(
            url=self.internal("video.2.0123456789abcdef"), name="视频",
            directory=str(self.temp), height=None,
            operation="download_x_media",
        )
        self.queue.start_next()
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "running")
        self.queue.cancel(task["id"])
        self.assertEqual(self.worker.cancels, 1)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_x_media")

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

    def test_restart_reads_the_x_operation_and_completion(self):
        task = self.queue.enqueue(
            url=self.internal("video.2.0123456789abcdef"), name="视频",
            directory=str(self.temp), height=None,
            operation="download_x_media",
        )
        self.queue.start_next()
        target = self.temp / "视频.mp4"
        target.write_bytes(VIDEO_BYTES)
        self.worker.finish({"kind": "result", "path": str(target)})
        self.queue.shutdown()
        self.queue.lock.unlock()
        reopened = VideoQueue(self.temp, worker=QueueWorker())
        self.addCleanup(lambda: (reopened.shutdown(), reopened.lock.unlock()))
        record = reopened.tasks[task["id"]]
        self.assertEqual(record["operation"], "download_x_media")
        self.assertEqual(record["url"], task["url"])
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["filePath"], str(target))


# ---------------------------------------------------------------------------
# History: one record per post, one binding per selected task
# ---------------------------------------------------------------------------


class XHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("x-history-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.bridge = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(self.bridge.close)

    def test_selected_media_share_the_canonical_post_record(self):
        history_id = self.bridge.record_parsed("video", CANONICAL, "示例 图文")
        self.assertTrue(history_id)
        selections = ("image.1.0123456789abcdef", "video.2.fedcba9876543210",
                      "image.3.0011223344556677")
        for index, selection in enumerate(selections, start=1):
            internal = x_gallery.selection_url(CANONICAL, selection)
            self.assertTrue(internal.startswith(CANONICAL + "#media="))
            self.assertNotIn("twimg", internal)
            path = self.temp / f"媒体 {index}.bin"
            path.write_bytes(b"x" * (index + 1))
            task = {"id": f"x-{index}", "provider": "video",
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
                         {"x-1", "x-2", "x-3"})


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


X_RESULT = {
    "kind": "result",
    "media_type": "gallery",
    "title": "示例 图文",
    "entries": [
        {"index": 1, "title": "图片 1", "media_kind": "image",
         "selection": "image.1.0123456789abcdef"},
        {"index": 2, "title": "视频 2", "media_kind": "video",
         "selection": "video.2.fedcba9876543210"},
        {"index": 3, "title": "图片 3", "media_kind": "image",
         "selection": "image.3.0011223344556677"},
    ],
}

DOUYIN_NOTE = "https://www.douyin.com/note/7123456789012345678"
KUAISHOU_WORK = "https://www.kuaishou.com/short-video/3xabcDEF123"


class LinkPageXTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("x-ui-"))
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

    def run_parse(self, text, result=X_RESULT, operation="inspect_x_gallery"):
        self.job.responses.clear()
        if result is not None:
            self.job.responses[operation] = [result]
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

    def test_unified_entry_routes_a_direct_post_to_the_gallery_read(self):
        raw = f"https://mobile.twitter.com/example_user/status/{POST_ID}/?s=1"
        entries = self.run_parse(raw)
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_x_gallery"])
        self.assertEqual(self.job.starts[0]["url"], raw)
        self.assertEqual(entries[0]["status"], "ready")
        self.assertEqual(entries[0]["title"], "示例 图文")
        self.assertEqual(len(entries[0]["collection"]), 3)

    def test_per_item_photo_and_video_links_keep_the_old_route(self):
        for raw in (
            f"https://x.com/example_user/status/{POST_ID}/photo/1",
            f"https://x.com/example_user/status/{POST_ID}/video/1",
        ):
            with self.subTest(raw=raw):
                self.job.starts.clear()
                self.job.responses.clear()
                self.job.responses["inspect"] = [{"kind": "result", "title": "普通视频",
                                                  "heights": [720]}]
                self.page.text.setPlainText(raw)
                self.page.parse_button.click()
                self.assertTrue(wait_until(
                    lambda: not self.page.parsing and not self.job.active
                ), self.job.starts)
                self.assertEqual([start["operation"] for start in self.job.starts],
                                 ["inspect"])
                self.assertEqual(self.job.starts[0]["url"], raw)
                self.assertEqual(self.page.entries[0]["status"], "ready")

    def test_a_recognised_video_post_falls_back_to_inspect_exactly_once(self):
        raw = f"https://x.com/example_user/status/{POST_ID}/"
        self.job.responses["inspect_x_gallery"] = [
            {"kind": "result", "media_type": "video"}
        ]
        self.job.responses["inspect"] = [
            {"kind": "error", "text": "没有可用的视频格式。"}
        ]
        self.page.text.setPlainText(raw)
        self.page.parse_button.click()
        self.assertTrue(wait_until(
            lambda: len(self.job.starts) == 2 and not self.page.parsing
            and not self.job.active,
        ), self.job.starts)
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_x_gallery", "inspect"])
        # The ordinary inspect gets the original address, exactly once.
        self.assertEqual(self.job.starts[1]["url"], raw)
        self.assertEqual(self.page.entries[0]["status"], "failed")
        # A failed fallback never loops.
        self.page.advance()
        self.assertTrue(wait_until(lambda: not self.job.active))
        self.assertEqual(len(self.job.starts), 2, self.job.starts)

    def test_web_button_does_not_take_over_an_x_post(self):
        url = CANONICAL
        self.assertFalse(link_page_module.LinkPage.web_page(url))
        self.page.text.setPlainText(url)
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
        self.assertFalse(self.page.collection_tree.isHidden())
        rows[1].setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(task["operation"], "download_x_media")
        self.assertEqual(task["provider"], "video")
        self.assertEqual(task["url"],
                         x_gallery.selection_url(
                             CANONICAL, "video.2.fedcba9876543210"))
        self.assertNotIn("twimg", task["url"])
        self.assertNotIn("tag=", task["url"])
        self.assertIn("视频 2", task["name"])
        # Re-clicking never queues the same item twice.
        self.page.add_button.click()
        self.assertEqual(len(self.queue.tasks), 1)
        self.assertEqual(entry.get("entry_states"), {2: "done"})

    def test_selected_media_bind_one_canonical_history_record(self):
        self.run_parse(CANONICAL)
        entry = self.detail()
        for index in (0, 1, 2):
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
        self.assertEqual(page_history.reopen_url, CANONICAL)
        self.assertNotIn("#media=", page_history.reopen_url)
        self.assertEqual({row[0] for row in rows}, set(self.queue.tasks))
        self.assertEqual(entry["status"], "queued")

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
            if "video.2." in kwargs["url"] and not failed:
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
            self.assertIn("video.2.", calls[0])
            self.assertEqual(entry["status"], "queued")

    def test_gallery_error_and_empty_result_are_reported_without_leaking(self):
        entries = self.run_parse(
            CANONICAL,
            result={"kind": "error", "text": "该 X 帖子需要登录或访问受限，无法识别。"},
        )
        self.assertEqual(entries[0]["status"], "failed")
        self.assertTrue(self.page.notice.text())
        self.assertNotIn("twimg", self.page.notice.text())
        empty = {"kind": "result", "media_type": "gallery", "title": "空帖子",
                 "entries": []}
        entries = self.run_parse(CANONICAL, empty)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("没有", entries[0]["message"])

    def test_unavailable_media_are_never_presented_as_a_complete_list(self):
        result = dict(X_RESULT)
        result["unavailable_count"] = 2
        entries = self.run_parse(CANONICAL, result=result)
        self.assertEqual(entries[0]["status"], "ready")
        row_text = entries[0]["row"].text(3)
        self.assertIn("暂不支持", row_text)
        entry = self.detail()
        self.assertEqual(entry.get("unavailable_count"), 2)
        self.assertIn("暂不支持", self.page.collection_note.text())

    def test_existing_douyin_kuaishou_and_web_media_routes_are_unchanged(self):
        self.assertIsNotNone(douyin_gallery.gallery_ref(DOUYIN_NOTE))
        self.assertIsNotNone(kuaishou_gallery.gallery_ref(KUAISHOU_WORK))
        self.assertIsNone(x_gallery.gallery_ref(DOUYIN_NOTE))
        self.assertIsNone(x_gallery.gallery_ref(KUAISHOU_WORK))
        self.assertTrue(link_page_module.LinkPage.web_page("https://example.com/page"))
        self.assertFalse(link_page_module.LinkPage.web_page(CANONICAL))
        self.assertFalse(link_page_module.LinkPage.web_page(DOUYIN_NOTE))
        self.assertFalse(link_page_module.LinkPage.web_page(KUAISHOU_WORK))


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


class XRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("x-restart-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        (self.temp / "data").mkdir()

    def test_chinese_names_and_canonical_history_survive_a_fresh_process(self):
        worker = QueueWorker()
        queue = VideoQueue(self.temp / "data", worker=worker)
        bridge = HistoryBridge(self.temp / "data" / "history.sqlite3")
        history_id = bridge.record_parsed("video", CANONICAL, "示例 图文")
        tasks = []
        for kind, selection in (
            ("图片", "image.1.0123456789abcdef"),
            ("视频", "video.2.fedcba9876543210"),
            ("图片", "image.3.0011223344556677"),
        ):
            task = queue.enqueue(
                url=x_gallery.selection_url(CANONICAL, selection),
                name=f"{kind} 示例 图文",
                directory=str(self.temp), height=None,
                operation="download_x_media",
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
        child_env["PYTHONUTF8"] = "1"
        completed = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", READBACK, str(self.temp)],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
            env=child_env,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        snapshot = json.loads(completed.stdout)
        by_id = {task["id"]: task for task in snapshot["tasks"]}
        expected_names = {task["id"]: f"{kind} 示例 图文" for kind, task in tasks}
        for kind, task in tasks:
            self.assertEqual(by_id[task["id"]]["operation"],
                             "download_x_media")
            self.assertIn("#media=", by_id[task["id"]]["url"])
            self.assertEqual(by_id[task["id"]]["name"],
                             expected_names[task["id"]])
            self.assertNotIn("twimg", by_id[task["id"]]["url"])
        self.assertEqual({row[1] for row in snapshot["bindings"]}, {history_id})
        self.assertEqual({row[0] for row in snapshot["files"]},
                         {tasks[0][1]["id"]})
        self.assertEqual([(row[0], row[1]) for row in snapshot["history"]],
                         [(history_id, CANONICAL)])


if __name__ == "__main__":
    unittest.main()
