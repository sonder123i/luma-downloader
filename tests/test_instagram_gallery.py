"""Offline acceptance for public Instagram image posts and carousels.

Task #75.  Nothing leaves this machine: the production worker runs in a child
process with only the ``instagram_gallery._fetch_product`` seam and the DNS
resolver seam replaced.  The post metadata is a fixture shaped like the locked
``InstagramIE`` public ``if_not_gated_logged_out`` product; every download
still goes through the real bounded HTTPS client, the status / MIME /
body-limit checks and the same-origin redirect guard against a loopback
fixture.

The suite covers unified-entry routing (strict HTTPS, exact hosts, one
trailing slash, dropped query and fragment, rejected look-alikes and
malformed authorities), the post's own identity (its ``code``/``shortcode``
and the pk that the pinned ``_pk_to_id``/``_id_to_pk`` conversion proves),
pure image posts, mixed carousels in the original order, video covers that
are never listed as pictures, partially unavailable media, the single
ordinary-video fallback, the reels/tv/stories/profile routes that keep their
old behaviour, the media-domain boundary, signature rotation, selection-only
downloads, the queue's ``download_instagram_media`` operation, one canonical
history record per post, partial-failure re-enqueueing and a fresh-process
UTF-8 read-back.  A dedicated probe runs the *real* locked extractor's
``_extract_product`` entry point against a synthetic response to show that the
capture point is the one the locked source actually uses.

Existing Douyin, Kuaishou, X and web-media routes are checked to stay
unchanged.
"""

from __future__ import annotations

import copy
import http.server
import json
import os
import shutil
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

ACCEPT = ROOT / ".tmp" / "instagram-gallery-75-acceptance"
ACCEPT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from link_downloader import douyin_gallery  # noqa: E402
from link_downloader import instagram_gallery  # noqa: E402
from link_downloader import kuaishou_gallery  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader import x_gallery  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.link_input import InputIssue, LinkCandidate, parse_links  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None

# The two hosts the task allows, plus the look-alike and foreign hosts that
# must never be reached.
IMAGE_HOST = "scontent.cdninstagram.com"
VIDEO_HOST = "scontent.cdninstagram.com"
BARE_HOST = "cdninstagram.com"
LOOKALIKE_HOST = "scontent.cdninstagram.com.evil.test"
OTHER_HOST = "other.test"
HOSTS = (IMAGE_HOST, BARE_HOST, LOOKALIKE_HOST, OTHER_HOST)

MEDIA_LIMIT = 256 * 1024 * 1024

# A pinned, reproducible post.  The shortcodes below are not written by hand:
# they are the locked extractor's own ``_pk_to_id`` results, and the pinned
# ``_id_to_pk`` maps them back to the same pk.  The identity contract of the
# task ("the response's own code/shortcode and a pk that the pinned conversion
# proves") is therefore checked against the pinned source itself.
from yt_dlp.extractor.instagram import _id_to_pk, _pk_to_id  # noqa: E402

POST_PK = 1234567890123456789
OTHER_PK = 9876543210987654321
POST_CODE = _pk_to_id(POST_PK)
OTHER_CODE = _pk_to_id(OTHER_PK)

CANONICAL = f"https://www.instagram.com/p/{POST_CODE}/"

DIRECT_URLS = (
    f"https://www.instagram.com/p/{POST_CODE}/",
    f"https://www.instagram.com/p/{POST_CODE}",
    f"https://instagram.com/p/{POST_CODE}/",
    f"https://instagram.com/p/{POST_CODE}",
)

IMAGE_A_PATH = "/v/t51/x/photo-a.jpg"
IMAGE_B_PATH = "/v/t51/x/photo-b.jpg"
VIDEO_A_PATH = "/v/t50/x/video-a.mp4"
VIDEO_B_PATH = "/v/t50/x/video-b.mp4"
COVER_A_PATH = "/v/t51/x/cover-a.jpg"

IMAGE_A = f"https://{IMAGE_HOST}{IMAGE_A_PATH}?stp=dst-jpg&_nc_ht=sig1"
IMAGE_B = f"https://{IMAGE_HOST}{IMAGE_B_PATH}?stp=dst-jpg&_nc_ht=sig2"
COVER_A = f"https://{IMAGE_HOST}{COVER_A_PATH}?stp=dst-jpg&_nc_ht=sig3"
VIDEO_A = f"https://{VIDEO_HOST}{VIDEO_A_PATH}?oh=1&_nc_ht=sig4"
VIDEO_B = f"https://{VIDEO_HOST}{VIDEO_B_PATH}?oh=2&_nc_ht=sig5"

IMAGE_BYTES = b"\xff\xd8\xff\xe1" + bytes(range(256)) * 16
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 20


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    _ensure_certificate()


def tearDownModule():
    for folder in Path(ACCEPT).glob("ig-*"):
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
    for name in ("InstagramGalleryError", "GalleryError", "InstagramError"):
        value = getattr(instagram_gallery, name, None)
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
    names += ["DNS:cdninstagram.com", "DNS:*.cdninstagram.com"]
    config = ACCEPT / "fixture-openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
        f"[dn]\nCN={IMAGE_HOST}\n"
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
# Synthetic Instagram product objects
#
# The shape mirrors the locked extractor's ``if_not_gated_logged_out`` product:
# ``pk``/``id``/``code``/``shortcode``/``media_type`` plus ``image_versions2``
# for pictures, ``video_versions`` for videos and ``carousel_media`` for a
# mixed post.
# ---------------------------------------------------------------------------


def candidates(url, width=1080, height=1350, extra=()):
    """One ``image_versions2.candidates`` list with a smaller rival candidate."""
    items = [
        {"url": url, "width": width, "height": height},
        {"url": url.replace("photo-", "photo-small-"), "width": 320, "height": 320},
    ]
    return list(items) + [dict(item) for item in extra]


def picture(pk, *, url=IMAGE_A, width=1080, height=1350, media_type=1):
    """One carousel child (or a single post) that is a picture."""
    return {
        "pk": pk,
        "id": f"{pk}_25025320",
        "media_type": media_type,
        "image_versions2": {"candidates": candidates(url, width, height)},
        "video_versions": [],
        "user": {"pk": 25025320, "username": "example_user",
                 "full_name": "公开作者"},
    }


def video(pk, *, url=VIDEO_A, width=720, height=1280, cover=COVER_A):
    """One carousel child that is a video; its cover is not a picture."""
    return {
        "pk": pk,
        "id": f"{pk}_25025320",
        "media_type": 2,
        "image_versions2": {"candidates": candidates(cover, 640, 640)},
        "video_versions": [
            {"url": url, "id": "3010000000000000000", "width": width,
             "height": height, "type": 101},
        ],
        "user": {"pk": 25025320, "username": "example_user",
                 "full_name": "公开作者"},
    }


def product(*, pk=POST_PK, code=POST_CODE, media_type=1, carousel=None,
            image_url=IMAGE_A, title=None, caption="示例 图文"):
    """One synthetic ``if_not_gated_logged_out`` product."""
    body = {
        "pk": pk,
        "id": f"{pk}_25025320",
        "code": code,
        "shortcode": code,
        "media_type": media_type,
        "taken_at": 1765538400,
        "title": title if title is not None else "示例 图文",
        "caption": {"text": caption},
        "user": {"pk": 25025320, "username": "example_user",
                 "full_name": "公开作者"},
        "like_count": 12,
        "comment_count": 3,
    }
    if carousel is not None:
        body["carousel_media"] = list(carousel)
    else:
        body["image_versions2"] = {"candidates": candidates(image_url)}
        body["video_versions"] = []
    return body


def pure_video_product(*, pk=POST_PK, code=POST_CODE, url=VIDEO_A):
    body = product(pk=pk, code=code, media_type=2)
    body["image_versions2"] = {"candidates": candidates(COVER_A, 640, 640)}
    body["video_versions"] = [
        {"url": url, "id": "3010000000000000000", "width": 720,
         "height": 1280, "type": 101},
    ]
    return body


def pure_video_carousel(*, pk=POST_PK, code=POST_CODE):
    body = product(pk=pk, code=code, media_type=8)
    body["carousel_media"] = [video(2100000000000000001, url=VIDEO_A),
                              video(2100000000000000002, url=VIDEO_B)]
    return body


def register_media(server):
    server.routes[IMAGE_A_PATH] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[IMAGE_B_PATH] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[COVER_A_PATH] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[VIDEO_A_PATH] = Route(body=VIDEO_BYTES, content_type="video/mp4")
    server.routes[VIDEO_B_PATH] = Route(body=VIDEO_BYTES, content_type="video/mp4")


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
import link_downloader.instagram_gallery as ig

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("IG_TEST_MAP", "{}"))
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
    if hasattr(ig, _name):
        setattr(ig, _name, fake)

product_file = Path(os.environ["IG_TEST_PRODUCT_FILE"])
calls_file = Path(os.environ["IG_TEST_CALLS"])
products = json.loads(product_file.read_text(encoding="utf-8"))


def fake_product(post_id):
    with calls_file.open("a", encoding="utf-8") as handle:
        handle.write(str(post_id) + "\n")
    if not products:
        raise RuntimeError("no product fixture")
    item = products.pop(0) if len(products) > 1 else products[0]
    if isinstance(item, dict) and "__raise__" in item:
        from yt_dlp.utils import DownloadError
        raise DownloadError(item["__raise__"])
    return copy.deepcopy(item)


ig._fetch_product = fake_product

from link_downloader.worker import main

main()
"""


# A second child runner that does NOT replace ``instagram_gallery._fetch_product``.
# It only replaces the *locked* extractor's own network layer (its
# ``_download_json`` / ``_download_webpage``), so the production
# ``_fetch_product`` runs for real: the locked extractor's real call path, the
# real capture subclass and the real identity check all execute.  This is the
# only way to see what the locked conversion does to a hostile ``pk``.
_LOCKED_RUNNER = r"""
import json
import os
import sys
from pathlib import Path

product = json.loads(Path(os.environ["IG_TEST_LOCKED_PRODUCT"]).read_text(
    encoding="utf-8"))
post_id = os.environ["IG_TEST_LOCKED_POST_ID"]

from yt_dlp.extractor import instagram as locked

base = locked.InstagramBaseIE
PAGE = '<html><script id="__eqmc">{"l": "test-lsd"}</script></html>'


def fake_json(self, url, *args, **kwargs):
    text = str(url)
    if "get_ruling_for_content" in text:
        return {"status": "ok"}
    if text.endswith("/api/graphql"):
        return {"data": {"xig_polaris_media": {
            "if_not_gated_logged_out": product}}}
    return None


def fake_webpage(self, url, *args, **kwargs):
    return PAGE


base._download_json = fake_json
base._download_webpage = fake_webpage

import link_downloader.instagram_gallery as ig

try:
    raw = ig._fetch_product(post_id)
except BaseException as error:
    print(json.dumps({"outcome": "raised", "type": type(error).__name__,
                      "text": str(error)}, ensure_ascii=False), flush=True)
    sys.exit(0)

print(json.dumps({"outcome": "returned", "product": raw}, ensure_ascii=False),
      flush=True)
"""


# ---------------------------------------------------------------------------
# Routing and the shared reference object
# ---------------------------------------------------------------------------


class InstagramRoutingTest(unittest.TestCase):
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
                ref = instagram_gallery.gallery_ref(candidate.url)
                self.assertIsNotNone(ref, text)
                self.assertEqual(ref.canonical_url, CANONICAL)
                self.assertEqual(ref.post_id, POST_CODE)

    def test_tracking_query_fragment_and_one_trailing_slash_are_dropped(self):
        shapes = [
            f"https://www.instagram.com/p/{POST_CODE}/",
            f"https://www.instagram.com/p/{POST_CODE}?igsh=abc",
            f"https://instagram.com/p/{POST_CODE}/#fragment",
            f"https://www.instagram.com/p/{POST_CODE}/?utm_source=x#y",
        ]
        canonical = {instagram_gallery.gallery_ref(text).canonical_url
                     for text in shapes}
        self.assertEqual(canonical, {CANONICAL})

    def test_explicit_443_is_accepted_and_default_https_is_required(self):
        for text in (
            f"https://www.instagram.com:443/p/{POST_CODE}",
            f"https://instagram.com:443/p/{POST_CODE}/",
        ):
            with self.subTest(text=text):
                ref = instagram_gallery.gallery_ref(text)
                self.assertIsNotNone(ref)
                self.assertEqual(ref.canonical_url, CANONICAL)

    def test_non_https_userinfo_odd_ports_and_malformed_paths_are_not_galleries(self):
        rejected = [
            f"http://www.instagram.com/p/{POST_CODE}",
            f"https://user:pw@www.instagram.com/p/{POST_CODE}",
            f"https://user@www.instagram.com/p/{POST_CODE}",
            f"https://www.instagram.com:8443/p/{POST_CODE}",
            f"https://www.instagram.com:/p/{POST_CODE}",
            f"https://www.instagram.com/p/{POST_CODE}/extra",
            f"https://www.instagram.com/p/{POST_CODE}//",
            f"https://www.instagram.com/p/{POST_CODE}/embed",
            "https://www.instagram.com/p/",
            "https://www.instagram.com/p/abc%2Fdef",
            f"https://www.instagram.com/p/{POST_CODE}%20",
            f"https://www.instagram.com/p/%2F{POST_CODE}",
        ]
        for text in rejected:
            with self.subTest(text=text):
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(instagram_gallery.gallery_ref(text))

    def test_non_ascii_identifiers_are_rejected(self):
        for text in (
            f"https://www.instagram.com/p/图文{POST_CODE}",
            f"https://www.instagram.com/p/{POST_CODE}−",
            "https://www.instagram.com/p/ＡＢＣ",
            "https://www.instagram.com/p/abc def",
        ):
            with self.subTest(text=text):
                self.assertIsNone(instagram_gallery.gallery_ref(text))

    def test_lookalike_hosts_and_other_sites_are_not_treated_as_instagram_posts(self):
        for text in (
            f"https://www.instagram.com.evil.test/p/{POST_CODE}",
            f"https://instagram.com.evil.test/p/{POST_CODE}",
            f"https://evil-instagram.com/p/{POST_CODE}",
            f"https://m.instagram.com/p/{POST_CODE}",
            f"https://instagr.am/p/{POST_CODE}",
            f"https://www.instagram.com@evil.test/p/{POST_CODE}",
            f"https://example.com/p/{POST_CODE}",
        ):
            with self.subTest(text=text):
                self.assertIsNone(instagram_gallery.gallery_ref(text))

    def test_reels_tv_stories_and_profiles_keep_the_old_route(self):
        unchanged = [
            f"https://www.instagram.com/reel/{POST_CODE}/",
            f"https://www.instagram.com/reels/{POST_CODE}/",
            f"https://www.instagram.com/tv/{POST_CODE}/",
            f"https://www.instagram.com/stories/example_user/{POST_PK}/",
            "https://www.instagram.com/example_user/",
            "https://www.instagram.com/example_user",
            "https://www.instagram.com/",
            f"https://www.instagram.com/p/{POST_CODE}/embed",
            f"https://www.instagram.com/p/{POST_CODE}/comments",
        ]
        for text in unchanged:
            with self.subTest(text=text):
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(instagram_gallery.gallery_ref(text))

    def test_gallery_ref_exposes_only_the_canonical_post_identity(self):
        ref = instagram_gallery.gallery_ref(
            f"https://instagram.com/p/{OTHER_CODE}/?igsh=1"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.post_id, OTHER_CODE)
        self.assertEqual(ref.canonical_url,
                         f"https://www.instagram.com/p/{OTHER_CODE}/")
        for bad in (
            "https://example.com/p/123",
            f"http://www.instagram.com/p/{POST_CODE}",
            "https://example.com/p/ABC",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(instagram_gallery.gallery_ref(bad))


# ---------------------------------------------------------------------------
# The real locked extractor entry point
# ---------------------------------------------------------------------------


class LockedExtractorProbeTest(unittest.TestCase):
    """Runs the *locked* extractor's own ``_extract_product`` on a fixture.

    This proves the capture point is the one the pinned source really uses:
    the locked ``InstagramBaseIE._extract_product`` receives the product dict
    and returns the structured media without any network access.
    """

    def setUp(self):
        from yt_dlp import YoutubeDL

        from yt_dlp.extractor.instagram import InstagramIE

        self.InstagramIE = InstagramIE
        options = {"quiet": True, "noprogress": True, "cachedir": False}
        self.dl = YoutubeDL(options)
        self.ie = InstagramIE(self.dl)

    def test_the_locked_extract_product_accepts_a_synthetic_picture_post(self):
        payload = product(image_url=IMAGE_A)
        info = self.ie._extract_product(payload, video_id=POST_CODE,
                                        get_comments=False)
        self.assertEqual(info["id"], POST_CODE)
        self.assertEqual(info["title"], "示例 图文")
        self.assertEqual(info["channel"], "example_user")
        # The picture is only a thumbnail here: the locked source itself
        # reports "no video" for a pure picture post afterwards.
        self.assertFalse(info.get("formats"))
        self.assertIn(IMAGE_A, [item["url"] for item in info["thumbnails"]])

    def test_the_locked_extract_product_expands_a_carousel_in_order(self):
        payload = product(media_type=8, carousel=[
            picture(2100000000000000001, url=IMAGE_A),
            video(2100000000000000002, url=VIDEO_A),
            picture(2100000000000000003, url=IMAGE_B),
        ])
        info = self.ie._extract_product(payload, video_id=POST_CODE,
                                        get_comments=False)
        self.assertEqual(info["_type"], "playlist")
        self.assertEqual(len(info["entries"]), 3)
        self.assertIn(IMAGE_A,
                      [item["url"] for item in info["entries"][0]["thumbnails"]])
        self.assertEqual(info["entries"][1]["formats"][0]["url"], VIDEO_A)
        self.assertIn(IMAGE_B,
                      [item["url"] for item in info["entries"][2]["thumbnails"]])

    def test_the_locked_source_is_not_patched_globally(self):
        from yt_dlp.extractor import instagram as locked

        self.assertFalse(
            getattr(locked.InstagramBaseIE._extract_product, "_vd_patched", False)
        )
        self.assertFalse(
            getattr(locked.InstagramIE._extract_product, "_vd_patched", False)
        )
        self.assertEqual(
            locked.InstagramBaseIE._extract_product.__module__,
            locked.__name__,
        )

    def test_the_capture_subclass_records_the_locked_source_argument(self):
        # The production reader subclasses the locked extractor in one
        # process and records the argument the locked source itself passes to
        # ``_extract_product``.  The capture must happen on the way *in*, so
        # that a hostile ``pk`` can never reach the locked conversion: the
        # subclass records the raw structured data and then answers through
        # its own internal signal instead of letting the locked conversion
        # run on it.
        from yt_dlp.extractor import instagram as locked

        captured = {}
        original = locked.InstagramBaseIE._extract_product

        class _Recording(locked.InstagramIE):
            def _extract_product(self, product_info, video_id=None, get_comments=True):
                captured["product"] = product_info
                return original(self, product_info, video_id, get_comments)

        payload = product(image_url=IMAGE_A)
        _Recording(self.dl)._extract_product(payload, video_id=POST_CODE,
                                              get_comments=False)
        self.assertIs(captured["product"], payload)
        # The locked class itself was not replaced.
        self.assertIs(locked.InstagramBaseIE._extract_product, original)

    def test_the_production_capture_subclass_never_runs_the_locked_conversion_on_a_hostile_pk(self):
        # The production subclass must capture the structured data and hand it
        # back through its own internal signal.  The locked ``_extract_product``
        # must not be reached with a hostile ``pk``, because the locked
        # conversion of a negative id never terminates.
        cls = instagram_gallery._gallery_ie_class()
        from yt_dlp.extractor.instagram import InstagramBaseIE, InstagramIE

        self.assertTrue(issubclass(cls, InstagramIE))

        seen = {}

        def fake_locked(self, product_info, video_id=None, get_comments=True):
            seen["locked_reached"] = product_info
            return {}

        original = InstagramBaseIE._extract_product
        try:
            InstagramBaseIE._extract_product = fake_locked
            extractor = cls(self.dl)
            hostile = product(image_url=IMAGE_A)
            hostile["pk"] = -5
            result = extractor._extract_product(hostile, video_id=POST_CODE,
                                                get_comments=False)
        finally:
            InstagramBaseIE._extract_product = original

        # The locked conversion never saw the hostile product...
        self.assertNotIn("locked_reached", seen)
        # ...and the captured data came back unchanged.
        self.assertIsNotNone(result)
        self.assertEqual(result.get("pk"), -5)


# ---------------------------------------------------------------------------
# The real ``_fetch_product`` path with only the locked network stubbed
# ---------------------------------------------------------------------------


class LockedFetchPathTest(unittest.TestCase):
    """Drives the production ``_fetch_product`` for real.

    Only the *locked* extractor's own network layer is replaced; the
    production capture subclass, the locked call path and the production
    identity check all run.  A hostile ``pk`` therefore reaches the real code
    that would otherwise hang on the locked conversion.
    """

    def setUp(self):
        self.temp = Path(_scratch("ig-locked-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))

    def run_locked(self, payload, *, post_id=POST_CODE, timeout=45):
        """Run the real ``_fetch_product`` in a child process."""
        product_file = self.temp / "locked-product.json"
        product_file.write_text(json.dumps(payload, ensure_ascii=False),
                                encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["IG_TEST_LOCKED_PRODUCT"] = str(product_file)
        env["IG_TEST_LOCKED_POST_ID"] = post_id
        timed_out = False
        completed = None
        try:
            completed = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", _LOCKED_RUNNER],
                cwd=str(ROOT),
                capture_output=True,
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            timed_out = True
        if timed_out:
            # The locked conversion of a hostile id never terminates: a hang
            # is a defect, not a pass.  Report it readably.
            self.fail(
                f"the real _fetch_product did not answer within {timeout}s "
                f"(post_id={post_id}); the locked conversion must never see "
                "a hostile pk"
            )
        frames = []
        for line in completed.stdout.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line:
                try:
                    frames.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        self.assertEqual(len(frames), 1,
                         (frames, completed.stderr.decode("utf-8", "replace")))
        return frames[0]

    def test_the_real_fetch_path_returns_a_normal_picture_post(self):
        # The happy path of the real path: the locked GraphQL answer is
        # consumed, the capture subclass records the structured post and the
        # production reader gets that same post back.
        frame = self.run_locked(product(image_url=IMAGE_A))
        self.assertEqual(frame["outcome"], "returned", frame)
        self.assertEqual(frame["product"]["pk"], POST_PK)
        self.assertEqual(frame["product"]["code"], POST_CODE)

    def test_the_real_fetch_path_does_not_hang_on_a_negative_root_pk(self):
        # A negative root ``pk`` must never reach the locked conversion: the
        # locked ``encode_base_n`` floors toward minus infinity for a
        # negative number, so its loop never terminates.  The child is
        # bounded, so a hang is a visible failure instead of a stuck suite.
        hostile = product(code=POST_CODE)
        hostile["pk"] = -5
        frame = self.run_locked(hostile, timeout=30)
        self.assertEqual(frame["outcome"], "raised", frame)
        self.assertTrue(frame["text"].strip(), frame)

    def test_the_real_fetch_path_does_not_hang_on_a_negative_carousel_child_pk(self):
        # The same rule applies to a carousel child: its own ``pk`` must not
        # reach the locked conversion either.
        child = picture(2100000000000000001, url=IMAGE_A)
        child["pk"] = -5
        hostile = product(media_type=8, carousel=[child])
        frame = self.run_locked(hostile, timeout=30)
        self.assertEqual(frame["outcome"], "raised", frame)
        self.assertTrue(frame["text"].strip(), frame)

    def test_the_production_reader_refuses_a_negative_root_pk_with_the_fixed_error(self):
        # End to end through the production reader: a negative root ``pk``
        # gives the fixed identity error, never a hang and never a success.
        hostile = product(code=POST_CODE)
        hostile["pk"] = -5
        error = instagram_gallery.GalleryError
        with self.assertRaises(error) as caught:
            instagram_gallery._check_identity(hostile, POST_CODE)
        self.assertEqual(str(caught.exception), instagram_gallery.ID_MISMATCH)

    def test_a_negative_carousel_child_pk_never_reaches_the_locked_conversion(self):
        # A carousel child with a negative ``pk`` must be refused before the
        # locked conversion sees it.  The check runs inside a bounded child
        # so a non-terminating conversion is a failure, not a stuck suite.
        child = picture(2100000000000000001, url=IMAGE_A)
        child["pk"] = -5
        hostile = product(media_type=8, carousel=[child])
        frame = self.run_locked(hostile, timeout=30)
        self.assertEqual(frame["outcome"], "raised", frame)
        # The fixed identity error, not a raw conversion failure.
        self.assertIn("帖子信息与链接不一致", frame["text"], frame)


# ---------------------------------------------------------------------------
# Inspection
# ---------------------------------------------------------------------------


class InstagramWorkerTest(unittest.TestCase):
    def setUp(self):
        self.server = MediaServer()
        self.addCleanup(self.server.close)
        self.temp = Path(_scratch("ig-worker-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        register_media(self.server)
        self.last_frames = []
        self.last_stderr = ""
        self.last_fetches = []

    def mapping(self):
        return {host: self.server.port for host in HOSTS}

    def run_worker(self, request, *, products=None, timeout=90,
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
        env["IG_TEST_MAP"] = json.dumps(mapping_override or self.mapping())
        fixture = Path(_scratch("ig-product-"))
        product_file = fixture / "product.json"
        calls_file = fixture / "calls.txt"
        product_file.write_text(
            json.dumps(products if products is not None else [product()],
                       ensure_ascii=False),
            encoding="utf-8",
        )
        env["IG_TEST_PRODUCT_FILE"] = str(product_file)
        env["IG_TEST_CALLS"] = str(calls_file)
        env.update(extra_env or {})
        timed_out = False
        completed = None
        try:
            completed = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", _RUNNER],
                cwd=str(ROOT),
                input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            timed_out = True
        if timed_out:
            # A worker that never answers is a defect, not a pass: report it
            # as a readable failure instead of a bare timeout traceback.
            self.fail(
                f"the worker did not answer within {timeout}s "
                f"(operation={request.get('operation')})"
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
            {"operation": "inspect_instagram_gallery", "url": url or CANONICAL},
            **kwargs,
        )

    def download(self, selection, *, post=None, name="stage", products=None,
                 **kwargs):
        post = post or CANONICAL
        internal = instagram_gallery.selection_url(post, selection)
        stage = self.temp / name
        stage.mkdir(parents=True, exist_ok=True)
        outcome = self.run_worker(
            {"operation": "download_instagram_media", "url": internal,
             "stage": str(stage), "height": None},
            products=products,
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
            self.assertNotIn(":", entry["selection"])
        self.assertNotIn("cdninstagram", json.dumps(entries, ensure_ascii=False).lower())
        self.assertNotIn("fbcdn", json.dumps(entries, ensure_ascii=False).lower())
        return outcome, entries

    def frame_text(self):
        return json.dumps(self.last_frames, ensure_ascii=False).lower()

    def assert_no_media_leak(self, text):
        lowered = text.lower()
        for needle in ("cdninstagram", "fbcdn", "_nc_ht", "stp=", "oh=",
                       "photo-a", "photo-b", "video-a", "video-b", "cover-a"):
            self.assertNotIn(needle, lowered, text)

    def test_a_pure_picture_post_lists_one_image(self):
        outcome, entries = self.gallery(self.inspect(products=[product()]))
        self.assertIn("示例 图文", outcome.get("title") or "")
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        self.assert_no_media_leak(json.dumps(entries, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # Inspection reads the post once and never a CDN resource.
        self.assertEqual(self.server.requests, [])
        self.assertEqual(self.last_fetches, [POST_CODE])

    def test_a_carousel_keeps_the_original_order_of_pictures_and_videos(self):
        outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002, url=VIDEO_A),
                picture(2100000000000000003, url=IMAGE_B),
                video(2100000000000000004, url=VIDEO_B),
            ],
        )]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "video", "image", "video"])
        self.assertEqual(len({item["selection"] for item in entries}), 4)
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
        self.assertEqual(self.server.requests, [])

    def test_a_video_cover_is_never_listed_as_a_picture(self):
        # The video child declares an ``image_versions2`` cover; it must not
        # become an extra image entry.
        outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                video(2100000000000000002, url=VIDEO_A),
                picture(2100000000000000001, url=IMAGE_A),
            ],
        )]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["video", "image"])
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))

    def test_a_declared_but_empty_or_malformed_carousel_never_lists_the_parent_picture(self):
        # The post declares itself a carousel (``media_type=8``) but its
        # ``carousel_media`` is empty or malformed.  The parent post's own
        # ``image_versions2`` is then not a carousel child: falling back to
        # it would offer the post's cover picture as if it were one of the
        # carousel's own items.
        shapes = {
            "empty_list": [],
            "none": None,
            "not_a_list": {"oops": True},
            "list_of_non_dicts": [1, "x", None],
        }
        for name, carousel in shapes.items():
            with self.subTest(shape=name):
                case = product(media_type=8)
                case["carousel_media"] = carousel
                outcome = self.inspect(products=[case])
                # The parent picture must never be offered as a carousel item.
                self.assertNotEqual(
                    outcome.get("media_type"), "gallery", (name, outcome))
                if outcome.get("media_type") == "gallery":
                    entries = outcome.get("entries") or []
                    self.assertEqual(entries, [], (name, outcome))
                else:
                    self.assertEqual(outcome["kind"], "error", (name, outcome))
                    self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
                self.assertEqual(self.server.requests, [])

    def test_a_child_with_video_versions_never_lists_its_cover_as_a_picture(self):
        # The child declares a conflicting image type but a non-empty
        # ``video_versions``: it is a video, so its ``image_versions2`` cover
        # must not be offered as a picture.
        child = {
            "pk": 2100000000000000001,
            "id": "2100000000000000001_25025320",
            "media_type": 1,
            "image_versions2": {"candidates": candidates(COVER_A, 640, 640)},
            "video_versions": [
                {"url": VIDEO_A, "id": "3010000000000000000", "width": 720,
                 "height": 1280, "type": 101},
            ],
            "user": {"pk": 25025320, "username": "example_user",
                     "full_name": "公开作者"},
        }
        outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[child, picture(2100000000000000002,
                                                   url=IMAGE_A)],
        )]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["video", "image"])
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
        # The cover is never a downloadable item of its own.
        self.assertEqual(self.server.requests, [])
        self.assertEqual(len(entries), 2)

    def test_only_the_best_pixel_candidate_of_a_picture_is_chosen(self):
        outcome, entries = self.gallery(self.inspect(products=[product(
            image_url=IMAGE_A,
        )]))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["media_kind"], "image")
        # The smaller rival candidate is not a second entry.
        self.assertEqual(len({item["selection"] for item in entries}), 1)

    def test_partially_unavailable_media_is_counted(self):
        broken = picture(2100000000000000003, url=IMAGE_B)
        broken["image_versions2"] = {"candidates": []}
        outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                broken,
                video(2100000000000000002, url=VIDEO_A),
            ],
        )]))
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "video"])
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 1,
                                outcome)
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))

    def test_a_query_only_address_keeps_its_selection_identity(self):
        # The path names no file on its own, but the media still declares its
        # own stable id, so the item is offered and a refreshed signature
        # keeps the same selection.
        unstable = picture(2100000000000000003)
        unstable["image_versions2"] = {"candidates": [
            {"url": f"https://{IMAGE_HOST}/v/t51/x?stp=dst-jpg&_nc_ht=sig",
             "width": 1080, "height": 1350},
        ]}
        first = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                unstable,
            ],
        )]))[1]
        refreshed = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                unstable,
            ],
        )]))[1]
        self.assertEqual([item["selection"] for item in first],
                         [item["selection"] for item in refreshed])
        self.assertEqual(self.server.requests, [])

    def test_a_foreign_media_host_is_counted_and_never_offered(self):
        evil = picture(2100000000000000003,
                       url=f"https://{LOOKALIKE_HOST}/v/t51/x/photo-b.jpg")
        outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                evil,
            ],
        )]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 1,
                                outcome)
        self.assertEqual(self.server.requests, [])

    def test_only_cdninstagram_and_its_real_subdomains_are_media_hosts(self):
        # The media boundary is strict: the exact host and its real
        # sub-domains pass, a look-alike suffix does not, and no other
        # domain (including the fbcdn.net family that the locked Instagram
        # fixtures and the pinned reference never declare) is reached.
        accepted = ("cdninstagram.com", "scontent.cdninstagram.com",
                    "a.b.cdninstagram.com")
        refused = ("cdninstagram.com.evil.test",
                   "scontent.cdninstagram.com.evil.test",
                   "evilcdninstagram.com",
                   "scontent.cdxig1.fbcdn.net", "scontent.fbcdn.net",
                   "fbcdn.net", "example.com")
        for host in accepted:
            with self.subTest(host=host):
                self.assertTrue(instagram_gallery._allowed_host(host), host)
        for host in refused:
            with self.subTest(host=host):
                self.assertFalse(instagram_gallery._allowed_host(host), host)
        # A picture on a refused host is never offered and never requested.
        evil = picture(2100000000000000003,
                       url="https://scontent.cdxig1.fbcdn.net/v/t51/x/photo-b.jpg")
        outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                evil,
            ],
        )]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])
        self.assertGreaterEqual(int(outcome.get("unavailable_count") or 0), 1,
                                outcome)
        self.assertEqual(self.server.requests, [])
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))

    def test_a_pure_video_post_falls_back_to_the_video_result(self):
        outcome = self.inspect(products=[pure_video_product()])
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("media_type"), "video", outcome)
        self.assertNotIn("entries", outcome)
        self.assertEqual(self.server.requests, [])

    def test_a_pure_video_carousel_falls_back_to_the_video_result(self):
        outcome = self.inspect(products=[pure_video_carousel()])
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("media_type"), "video", outcome)
        self.assertNotIn("entries", outcome)
        self.assertEqual(self.server.requests, [])

    def test_a_contradicting_post_identity_is_refused(self):
        # The response's own code/shortcode must match the requested post, and
        # its pk must be provable by the pinned conversion.  A response that
        # carries both a matching code and a contradicting pk is refused.
        cases = [
            product(code=OTHER_CODE),
            product(pk=OTHER_PK),
            product(pk=OTHER_PK, code=OTHER_CODE),
        ]
        for case in cases:
            with self.subTest(case=sorted(case)):
                outcome = self.inspect(products=[case])
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(self.server.requests, [])

    def test_a_response_without_any_own_identity_is_refused(self):
        # The call argument is never proof: a response that carries no code,
        # no shortcode and no pk cannot be shown to be the requested post.
        nameless = product()
        nameless.pop("code")
        nameless.pop("shortcode")
        nameless.pop("pk")
        nameless.pop("id")
        outcome = self.inspect(products=[nameless])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_a_pk_that_the_pinned_conversion_proves_is_accepted(self):
        # The response carries no code at all; its own pk alone still proves
        # the identity through the pinned ``_pk_to_id`` conversion.
        pk_only = product()
        pk_only.pop("code")
        pk_only.pop("shortcode")
        outcome, entries = self.gallery(self.inspect(products=[pk_only]))
        self.assertEqual([item["media_kind"] for item in entries], ["image"])

    def test_a_contradicting_code_and_pk_pair_is_refused(self):
        # The response claims the requested shortcode but a pk that maps to a
        # different shortcode: both cannot be true.
        mixed = product(code=POST_CODE)
        mixed["pk"] = OTHER_PK
        mixed["id"] = f"{OTHER_PK}_25025320"
        outcome = self.inspect(products=[mixed])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_a_valid_code_with_a_broken_pk_is_refused(self):
        # The code is valid, but the pk next to it is not a usable media id:
        # a negative number, non-ASCII digits, an over-long string or a
        # non-numeric string.  A valid code never excuses a broken pk, and
        # the reply must be the fixed identity error, never a hang.
        broken = {
            "negative": -5,
            "non_ascii_digits": str(POST_PK).translate(
                {ord(c): ord(c) + 0xFEE0 for c in "0123456789"}),
            "over_long": "9" * 80,
            "not_a_number": "abc",
            "float": 1.5,
        }
        for name, pk in broken.items():
            with self.subTest(pk=name):
                case = product(code=POST_CODE)
                case["pk"] = pk
                # The bound keeps a non-terminating conversion from stalling
                # the suite: a hang is a failure, not a pass.
                outcome = self.inspect(products=[case], timeout=30)
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                # The fixed identity error, exactly: not a generic failure and
                # never the source text.
                self.assertEqual(outcome["text"], instagram_gallery.ID_MISMATCH,
                                 (name, outcome))
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(self.server.requests, [])

    def test_a_post_without_usable_media_is_a_fixed_error(self):
        empty = product()
        empty["image_versions2"] = {"candidates": []}
        outcome = self.inspect(products=[empty])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])
        self.assertEqual(self.last_fetches, [POST_CODE])

    def test_more_than_fifty_media_are_refused(self):
        carousel = [
            picture(2100000000000000000 + index,
                    url=f"https://{IMAGE_HOST}/v/t51/x/photo-{index}.jpg")
            for index in range(51)
        ]
        outcome = self.inspect(products=[product(media_type=8, carousel=carousel)])
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_login_private_deleted_and_rate_limit_errors_are_fixed_and_single(self):
        messages = (
            "HTTP Error 401: Unauthorized",
            "HTTP Error 403: Forbidden",
            "HTTP Error 404: Not Found",
            "HTTP Error 429: Too Many Requests",
            "Sign in to confirm you're not a bot",
            "Instagram sent an empty media response.",
        )
        for message in messages:
            with self.subTest(message=message):
                outcome = self.inspect(products=[{"__raise__": message}])
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertNotIn("HTTP", outcome["text"])
                self.assertNotIn("429", outcome["text"])
                self.assertEqual(len(self.last_fetches), 1, self.last_fetches)
                self.assertEqual(self.server.requests, [])

    def test_inspection_never_requests_media_and_hides_addresses(self):
        outcome = self.inspect(products=[product(media_type=8, carousel=[
            picture(2100000000000000001, url=IMAGE_A),
            video(2100000000000000002, url=VIDEO_A),
        ])])
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(self.server.requests, [])
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        for entry in outcome["entries"]:
            self.assertNotIn("_nc_ht", entry["selection"])
            self.assertNotIn("oh=", entry["selection"])

    def test_a_refreshed_signature_keeps_the_selection_identity(self):
        first = self.gallery(self.inspect(products=[product(media_type=8, carousel=[
            picture(2100000000000000001, url=IMAGE_A),
            video(2100000000000000002, url=VIDEO_A),
        ])]))[1]
        refreshed = self.gallery(self.inspect(products=[product(media_type=8, carousel=[
            picture(2100000000000000001,
                    url=IMAGE_A.replace("_nc_ht=sig1", "_nc_ht=sig9")),
            video(2100000000000000002,
                  url=VIDEO_A.replace("_nc_ht=sig4", "_nc_ht=sig8")),
        ])]))[1]
        self.assertEqual([item["selection"] for item in first],
                         [item["selection"] for item in refreshed])

    # -- selected downloads ---------------------------------------------

    def test_only_the_selected_picture_is_requested_and_saved(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                picture(2100000000000000003, url=IMAGE_B),
            ],
        )]))
        self.server.requests.clear()
        outcome, stage = self.download(
            entries[1]["selection"], name="picture",
            products=[product(media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                picture(2100000000000000003, url=IMAGE_B),
            ])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        filename = outcome["filename"]
        self.assertEqual(Path(filename).name, filename)
        saved = stage / filename
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), IMAGE_BYTES)
        requested = self.server.paths()
        self.assertEqual(requested, [IMAGE_B_PATH], requested)
        request = self.server.requests[0]
        self.assertEqual(request["host"], IMAGE_HOST)
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])
        self.assertTrue(
            any(frame.get("kind") == "progress" for frame in self.last_frames),
            self.last_frames,
        )
        self.assert_no_media_leak(self.last_stderr)
        self.assertEqual(self.last_fetches, [POST_CODE])

    def test_the_selected_video_is_downloaded_from_its_own_address(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002, url=VIDEO_A),
            ],
        )]))
        videos = [item for item in entries if item["media_kind"] == "video"]
        self.assertEqual(len(videos), 1, entries)
        self.server.requests.clear()
        outcome, stage = self.download(
            videos[0]["selection"], name="video",
            products=[product(media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002, url=VIDEO_A),
            ])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), VIDEO_BYTES)
        media = list(self.server.requests)
        self.assertEqual(len(media), 1, media)
        self.assertEqual(media[0]["path"], VIDEO_A_PATH)
        # The picture is never requested and the video cover is not either.
        self.assertNotIn(IMAGE_A_PATH, self.server.paths())
        self.assertNotIn(COVER_A_PATH, self.server.paths())

    def test_download_failure_status_mime_and_size_leave_no_file(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            image_url=IMAGE_A)]))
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
                    products=[product(image_url=IMAGE_A)],
                )
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [], name)

    def test_retry_reads_the_current_signature_and_never_stores_it(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002, url=VIDEO_A),
            ],
        )]))
        videos = [item for item in entries if item["media_kind"] == "video"]
        selection = videos[0]["selection"]
        self.assertNotIn("sig", selection)
        outcome, stage = self.download(
            selection, name="retry-current",
            products=[product(media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002,
                      url=VIDEO_A.replace("_nc_ht=sig4", "_nc_ht=refreshed")),
            ])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), VIDEO_BYTES)
        media = [item for item in self.server.requests
                 if item["path"] == VIDEO_A_PATH]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertIn("refreshed", media[0]["query"])
        self.assertNotIn("refreshed", self.frame_text())
        self.assertNotIn("refreshed", self.last_stderr.lower())
        self.assertNotIn(IMAGE_A_PATH, self.server.paths())

    def test_retry_fails_when_the_selected_media_changed(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                picture(2100000000000000003, url=IMAGE_B),
            ],
        )]))
        selection = entries[0]["selection"]
        # A different stable media id at the same position.
        outcome, stage = self.download(
            selection, name="changed-id",
            products=[product(media_type=8, carousel=[
                picture(2100000000000000099, url=IMAGE_A),
                picture(2100000000000000003, url=IMAGE_B),
            ])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn(IMAGE_A_PATH, self.server.paths())
        self.assertEqual(list(stage.rglob("*")), [])

        # Same id and position but a different media kind.
        outcome, stage = self.download(
            selection, name="changed-kind",
            products=[product(media_type=8, carousel=[
                video(2100000000000000001, url=VIDEO_A),
                picture(2100000000000000003, url=IMAGE_B),
            ])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_fails_when_the_selected_resource_moved(self):
        # The same stable id at the same position, but the resource itself
        # (its authority and path) changed: a moved resource must fail.
        _outcome, entries = self.gallery(self.inspect(products=[product(
            image_url=IMAGE_A)]))
        selection = entries[0]["selection"]
        moved = f"https://{IMAGE_HOST}/v/t51/x/photo-moved.jpg"
        outcome, stage = self.download(
            selection, name="moved-resource",
            products=[product(image_url=moved)],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertNotIn("/v/t51/x/photo-moved.jpg", self.server.paths())
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_fails_when_the_media_order_changed(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                picture(2100000000000000003, url=IMAGE_B),
            ],
        )]))
        selection = entries[0]["selection"]
        outcome, stage = self.download(
            selection, name="changed-order",
            products=[product(media_type=8, carousel=[
                picture(2100000000000000003, url=IMAGE_B),
                picture(2100000000000000001, url=IMAGE_A),
            ])],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_fails_on_a_wrong_post_id_without_downloading(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            image_url=IMAGE_A)]))
        selection = entries[0]["selection"]
        other = f"https://www.instagram.com/p/{OTHER_CODE}/"
        # The address names the other post, but the fixture returns this
        # post's product, so the re-read must refuse instead of downloading.
        outcome, stage = self.download(
            selection, post=other, name="wrong-id",
            products=[product(image_url=IMAGE_A)],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn(IMAGE_A_PATH, self.server.paths())
        self.assertEqual(list(stage.rglob("*")), [])

    def test_selection_url_rejects_a_foreign_post_or_malformed_choice(self):
        with self.assertRaises(gallery_error_type()):
            instagram_gallery.selection_url(
                "https://example.com/p/ABC", "image.1.0123456789abcdef")
        for bad in (
            "",
            "image.1",
            "image.1.0123456789abcde",
            "image.1.0123456789abcdef/../x",
            f"https://{IMAGE_HOST}/v/t51/x/photo-a.jpg",
            "image.1.0123456789abcdef?_nc_ht=sig",
            "audio.1.0123456789abcdef",
            "gallery.1.0123456789abcdef",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(gallery_error_type()):
                    instagram_gallery.selection_url(CANONICAL, bad)
        selection = "video.2.0123456789abcdef"
        internal = instagram_gallery.selection_url(CANONICAL, selection)
        self.assertEqual(internal, CANONICAL + "#media=" + selection)
        self.assertNotIn("cdninstagram", internal)

    def test_media_cross_origin_redirect_and_unsolicited_partial_are_rejected(self):
        _outcome, entries = self.gallery(self.inspect(products=[product(
            image_url=IMAGE_A)]))
        self.server.routes[IMAGE_A_PATH] = Route(
            location=f"https://{OTHER_HOST}{IMAGE_A_PATH}"
        )
        outcome, stage = self.download(
            entries[0]["selection"], name="redirect",
            products=[product(image_url=IMAGE_A)],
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
            products=[product(image_url=IMAGE_A)],
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_download_rejects_a_foreign_or_malformed_internal_address(self):
        for internal in (
            f"https://example.com/p/{POST_CODE}#media=image.1.0123456789abcdef",
            f"{CANONICAL}#media=image.1.bad",
            CANONICAL,
            f"{CANONICAL}#media=https://{IMAGE_HOST}/v/t51/x/photo-a.jpg",
        ):
            with self.subTest(internal=internal):
                stage = self.temp / "invalid"
                stage.mkdir(parents=True, exist_ok=True)
                outcome = self.run_worker(
                    {"operation": "download_instagram_media", "url": internal,
                     "stage": str(stage), "height": None},
                )
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [])

    def test_an_unchecked_item_is_never_requested(self):
        # Only the picture is picked; the video's address is never opened.
        _outcome, entries = self.gallery(self.inspect(products=[product(
            media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002, url=VIDEO_A),
            ],
        )]))
        self.server.requests.clear()
        outcome, stage = self.download(
            entries[0]["selection"], name="only-picture",
            products=[product(media_type=8, carousel=[
                picture(2100000000000000001, url=IMAGE_A),
                video(2100000000000000002, url=VIDEO_A),
            ])],
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(self.server.paths(), [IMAGE_A_PATH])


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


class VideoQueueInstagramTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("ig-queue-"))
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
        return instagram_gallery.selection_url(CANONICAL, selection)

    def test_the_instagram_task_persists_its_operation_and_dispatches_it(self):
        legacy = self.queue.enqueue(
            url="https://www.bilibili.com/video/BV1Legacy",
            name="旧任务.mp4", directory=str(self.temp), height=720,
        )
        gallery = self.queue.enqueue(
            url=self.internal(), name="图片 1 示例",
            directory=str(self.temp), height=None,
            operation="download_instagram_media",
        )
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(gallery)
        self.assertEqual(gallery["provider"], "video")
        self.assertEqual(gallery["operation"], "download_instagram_media")
        self.assertNotIn("operation", legacy)
        self.assertIn("#media=image.1.", gallery["url"])
        self.assertNotIn("cdninstagram", json.dumps(self.queue.tasks))
        self.assertNotIn("_nc_ht", json.dumps(self.queue.tasks))
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_instagram_media")
        self.assertEqual(self.worker.starts[-1]["url"], gallery["url"])
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertEqual(self.queue.tasks[gallery["id"]]["status"], "failed")
        self.queue.retry(gallery["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_instagram_media")

    def test_a_running_instagram_task_can_be_cancelled_and_retried(self):
        task = self.queue.enqueue(
            url=self.internal("video.2.0123456789abcdef"), name="视频",
            directory=str(self.temp), height=None,
            operation="download_instagram_media",
        )
        self.queue.start_next()
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "running")
        self.queue.cancel(task["id"])
        self.assertEqual(self.worker.cancels, 1)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_instagram_media")

    def test_an_unknown_operation_is_not_stored(self):
        before = dict(self.queue.tasks)
        result = self.queue.enqueue(
            url=self.internal(), name="bad", directory=str(self.temp),
            height=None, operation="download_elsewhere",
        )
        self.assertIsNone(result)
        self.assertEqual(self.queue.tasks, before)
        self.assertNotIn("download_elsewhere", json.dumps(self.queue.tasks))
        self.assertEqual(self.worker.starts, [])

    def test_a_restart_reads_the_instagram_operation_and_completion(self):
        task = self.queue.enqueue(
            url=self.internal("video.2.0123456789abcdef"), name="视频",
            directory=str(self.temp), height=None,
            operation="download_instagram_media",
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
        self.assertEqual(record["operation"], "download_instagram_media")
        self.assertEqual(record["url"], task["url"])
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["filePath"], str(target))


# ---------------------------------------------------------------------------
# History: one record per post, one binding per selected task
# ---------------------------------------------------------------------------


class InstagramHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("ig-history-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.bridge = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(self.bridge.close)

    def test_selected_media_share_the_canonical_post_record(self):
        history_id = self.bridge.record_parsed("video", CANONICAL, "示例 图文")
        self.assertTrue(history_id)
        selections = ("image.1.0123456789abcdef", "video.2.fedcba9876543210",
                      "image.3.0011223344556677")
        for index, selection in enumerate(selections, start=1):
            internal = instagram_gallery.selection_url(CANONICAL, selection)
            self.assertTrue(internal.startswith(CANONICAL + "#media="))
            self.assertNotIn("cdninstagram", internal)
            path = self.temp / f"媒体 {index}.bin"
            path.write_bytes(b"x" * (index + 1))
            task = {"id": f"ig-{index}", "provider": "video",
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
        self.assertNotIn("#media=", entry.reopen_url)
        reopened_ref = instagram_gallery.gallery_ref(entry.reopen_url)
        self.assertIsNotNone(reopened_ref, entry.reopen_url)
        self.assertEqual(reopened_ref.post_id, POST_CODE)
        self.assertEqual({item.task_id for item in entry.files},
                         {"ig-1", "ig-2", "ig-3"})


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


INSTAGRAM_RESULT = {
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
X_POST = "https://x.com/example_user/status/1234567890123456789"


class LinkPageInstagramTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("ig-ui-"))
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

    def run_parse(self, text, result=INSTAGRAM_RESULT,
                  operation="inspect_instagram_gallery"):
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

    def test_the_unified_entry_routes_a_direct_post_to_the_gallery_read(self):
        raw = f"https://www.instagram.com/p/{POST_CODE}/?igsh=1"
        entries = self.run_parse(raw)
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_instagram_gallery"])
        # The address the worker receives must name the same post, whether it
        # is the pasted address or its canonical form.
        started = instagram_gallery.gallery_ref(self.job.starts[0]["url"])
        self.assertIsNotNone(started, self.job.starts[0]["url"])
        self.assertEqual(started.post_id, POST_CODE)
        self.assertEqual(entries[0]["status"], "ready")
        self.assertEqual(entries[0]["title"], "示例 图文")
        self.assertEqual(len(entries[0]["collection"]), 3)

    def test_reels_and_tv_keep_the_old_route(self):
        for raw in (f"https://www.instagram.com/reel/{POST_CODE}/",
                    f"https://www.instagram.com/tv/{POST_CODE}/"):
            with self.subTest(raw=raw):
                self.job.starts.clear()
                self.job.responses.clear()
                self.job.responses["inspect"] = [{"kind": "result",
                                                  "title": "普通视频",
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
        raw = f"https://www.instagram.com/p/{POST_CODE}/"
        self.job.responses["inspect_instagram_gallery"] = [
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
                         ["inspect_instagram_gallery", "inspect"])
        # The ordinary inspect gets the original address, exactly once.
        self.assertEqual(self.job.starts[1]["url"], raw)
        self.assertEqual(self.page.entries[0]["status"], "failed")
        # A failed fallback never loops.
        self.page.advance()
        self.assertTrue(wait_until(lambda: not self.job.active))
        self.assertEqual(len(self.job.starts), 2, self.job.starts)

    def test_the_web_button_does_not_take_over_an_instagram_post(self):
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

    def test_the_gallery_list_starts_unchecked_and_only_checked_items_enqueue(self):
        self.run_parse(CANONICAL)
        entry = self.detail()
        rows = [self.page.collection_tree.topLevelItem(i) for i in range(3)]
        self.assertTrue(all(row.checkState(0) == Qt.CheckState.Unchecked for row in rows))
        self.assertFalse(self.page.collection_tree.isHidden())
        rows[1].setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(task["operation"], "download_instagram_media")
        self.assertEqual(task["provider"], "video")
        self.assertNotIn("cdninstagram", task["url"])
        self.assertNotIn("_nc_ht", task["url"])
        # The queued address names the post and the chosen media only.
        queued = instagram_gallery.gallery_ref(task["url"])
        self.assertIsNotNone(queued, task["url"])
        self.assertEqual(queued.post_id, POST_CODE)
        self.assertIn("#media=video.2.", task["url"])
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
        self.assertNotIn("#media=", page_history.reopen_url)
        reopened = instagram_gallery.gallery_ref(page_history.reopen_url)
        self.assertIsNotNone(reopened, page_history.reopen_url)
        self.assertEqual(reopened.post_id, POST_CODE)
        self.assertEqual({row[0] for row in rows}, set(self.queue.tasks))
        self.assertEqual(entry["status"], "queued")

    def test_a_partial_enqueue_failure_keeps_the_missing_item_selectable(self):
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

    def test_a_gallery_error_and_an_empty_result_are_reported_without_leaking(self):
        entries = self.run_parse(
            CANONICAL,
            result={"kind": "error", "text": "该 Instagram 帖子需要登录或访问受限，无法识别。"},
        )
        self.assertEqual(entries[0]["status"], "failed")
        self.assertTrue(self.page.notice.text())
        self.assertNotIn("cdninstagram", self.page.notice.text())
        empty = {"kind": "result", "media_type": "gallery", "title": "空帖子",
                 "entries": []}
        entries = self.run_parse(CANONICAL, empty)
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("没有", entries[0]["message"])

    def test_unavailable_media_are_never_presented_as_a_complete_list(self):
        result = dict(INSTAGRAM_RESULT)
        result["unavailable_count"] = 2
        entries = self.run_parse(CANONICAL, result=result)
        self.assertEqual(entries[0]["status"], "ready")
        row_text = entries[0]["row"].text(3)
        # The visible list is never presented as the whole post: the count of
        # the media that could not be offered is stated in the UI.
        self.assertTrue("暂不支持" in row_text or "2" in row_text, row_text)
        entry = self.detail()
        self.assertEqual(entry.get("unavailable_count"), 2)
        note = self.page.collection_note.text()
        self.assertTrue("暂不支持" in note or "2" in note, note)

    def test_the_existing_douyin_kuaishou_x_and_web_routes_are_unchanged(self):
        self.assertIsNotNone(douyin_gallery.gallery_ref(DOUYIN_NOTE))
        self.assertIsNotNone(kuaishou_gallery.gallery_ref(KUAISHOU_WORK))
        self.assertIsNotNone(x_gallery.gallery_ref(X_POST))
        self.assertIsNone(instagram_gallery.gallery_ref(DOUYIN_NOTE))
        self.assertIsNone(instagram_gallery.gallery_ref(KUAISHOU_WORK))
        self.assertIsNone(instagram_gallery.gallery_ref(X_POST))
        self.assertIsNone(x_gallery.gallery_ref(CANONICAL))
        self.assertIsNone(douyin_gallery.gallery_ref(CANONICAL))
        self.assertIsNone(kuaishou_gallery.gallery_ref(CANONICAL))
        self.assertTrue(link_page_module.LinkPage.web_page("https://example.com/page"))
        self.assertFalse(link_page_module.LinkPage.web_page(CANONICAL))
        self.assertFalse(link_page_module.LinkPage.web_page(DOUYIN_NOTE))
        self.assertFalse(link_page_module.LinkPage.web_page(KUAISHOU_WORK))
        self.assertFalse(link_page_module.LinkPage.web_page(X_POST))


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


class InstagramRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("ig-restart-"))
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
                url=instagram_gallery.selection_url(CANONICAL, selection),
                name=f"{kind} 示例 图文",
                directory=str(self.temp), height=None,
                operation="download_instagram_media",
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
                             "download_instagram_media")
            self.assertIn("#media=", by_id[task["id"]]["url"])
            self.assertEqual(by_id[task["id"]]["name"],
                             expected_names[task["id"]])
            self.assertNotIn("cdninstagram", by_id[task["id"]]["url"])
        self.assertEqual({row[1] for row in snapshot["bindings"]}, {history_id})
        self.assertEqual({row[0] for row in snapshot["files"]},
                         {tasks[0][1]["id"]})
        self.assertEqual(len(snapshot["history"]), 1)
        history_id_stored, reopen_url = snapshot["history"][0]
        self.assertEqual(history_id_stored, history_id)
        self.assertNotIn("#media=", reopen_url)
        reopened_ref = instagram_gallery.gallery_ref(reopen_url)
        self.assertIsNotNone(reopened_ref, reopen_url)
        self.assertEqual(reopened_ref.post_id, POST_CODE)


if __name__ == "__main__":
    unittest.main()
