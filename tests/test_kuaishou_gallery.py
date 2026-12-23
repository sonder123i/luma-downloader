"""Offline acceptance for public Kuaishou image-gallery inspection and downloads.

Task #73.  Nothing leaves this machine: a loopback HTTPS fixture serves the
mobile share page's ``window.INIT_STATE`` and the declared ``yximgs.com``
resources, and the production worker runs in a child process with only the DNS
resolver seam replaced.  Every connection still goes through the real HTTPS
client, the status / MIME / body-limit checks and the same-origin redirect
guard.

The suite also covers unified-entry routing, the one allowed video fallback,
the queue's new ``download_kuaishou_media`` operation, one canonical history
record per work, partial-failure re-enqueueing, a fresh-process UTF-8 read-back
and the unchanged Douyin / web-media routes.
"""

from __future__ import annotations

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

ACCEPT = ROOT / ".tmp" / "kuaishou-gallery-73-acceptance"
ACCEPT.mkdir(parents=True, exist_ok=True)

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from link_downloader import douyin_gallery  # noqa: E402
from link_downloader import kuaishou_gallery  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.link_input import InputIssue, LinkCandidate, parse_links  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None

PAGE_HOSTS = (
    "m.gifshow.com",
    "www.kuaishou.com",
    "kuaishou.com",
    "c.kuaishou.com",
    "v.m.kuaishou.com",
    "v.m.chenzhongtech.com",
)
MEDIA_HOSTS = (
    "p2.a.yximgs.com",
    "tx2.a.yximgs.com",
    "p1.a.yximgs.com",
)
OTHER_HOST = "other.test"
HOSTS = PAGE_HOSTS + MEDIA_HOSTS + (OTHER_HOST,)

HTML_LIMIT = 1024 * 1024
MEDIA_LIMIT = 256 * 1024 * 1024

WORK_ID = "3xabcDEF123"
OTHER_WORK_ID = "3xother456"

# Accepted public routes of one work.
DIRECT_URLS = (
    f"https://kuaishou.com/short-video/{WORK_ID}",
    f"https://www.kuaishou.com/short-video/{WORK_ID}",
    f"https://www.kuaishou.com/short-video/{WORK_ID}/",
    f"https://m.gifshow.com/fw/photo/{WORK_ID}",
    f"https://c.kuaishou.com/fw/photo/{WORK_ID}",
    f"https://v.m.kuaishou.com/fw/photo/{WORK_ID}",
    f"https://v.m.chenzhongtech.com/fw/photo/{WORK_ID}",
)
CANONICAL = f"https://www.kuaishou.com/short-video/{WORK_ID}"

IMAGE_BYTES = b"\xff\xd8\xff\xe1" + bytes(range(256)) * 16
AUDIO_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00" + bytes(range(256)) * 12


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
    names += ["DNS:yximgs.com", "DNS:*.yximgs.com",
              "DNS:gifshow.com", "DNS:*.gifshow.com",
              "DNS:kuaishou.com", "DNS:*.kuaishou.com",
              "DNS:chenzhongtech.com", "DNS:*.chenzhongtech.com"]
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
# Synthetic window.INIT_STATE
# ---------------------------------------------------------------------------


def signed(host, path, token):
    return f"https://{host}{path}?x-expires=1700000000&x-signature={token}&biz_tag=atlas"


def atlas_photo(
    post_id=WORK_ID,
    *,
    list_paths=("/bs2/one-1.jpg", "/bs2/one-2.jpg"),
    cdn=("p2.a.yximgs.com",),
    cdn_list=None,
    music=None,
    sizes=None,
    key="ext_params",
    photo_type="ATLAS",
    caption="示例 图文",
    extra_photo=None,
):
    atlas = {"list": list(list_paths)}
    cdns = list(cdn or ())
    if cdns:
        atlas["cdn"] = cdns[0]
    alternates = [{"cdn": host} for host in cdns[1:]]
    alternates.extend(cdn_list or ())
    if alternates:
        atlas["cdnList"] = alternates
    if music is not None:
        atlas["music"] = music
    if sizes is not None:
        atlas["size"] = list(sizes)
    photo = {
        "photoId": post_id,
        "photoType": photo_type,
        "caption": caption,
        "userName": "公开作者",
        key: {"atlas": atlas},
    }
    if extra_photo:
        photo.update(extra_photo)
    return photo


def video_photo(post_id=WORK_ID, *, caption="示例 视频", with_atlas=False, manifest=True):
    photo = {
        "photoId": post_id,
        "photoType": "VIDEO",
        "caption": caption,
        "userName": "公开作者",
        "manifest": {
            "adaptationSet": [{
                "representation": [{
                    "url": "https://p2.a.yximgs.com/v/one.mp4?x-signature=video",
                    "videoCodec": "avc",
                    "width": 720,
                    "height": 1280,
                }]
            }]
        },
    }
    if not manifest:
        photo.pop("manifest", None)
    if with_atlas:
        photo["ext_params"] = {"atlas": {
            "list": ["/bs2/one-1.jpg", "/bs2/one-2.jpg"],
            "cdn": "p2.a.yximgs.com",
        }}
    return photo


def main_mv_photo(post_id=WORK_ID, *, url=None, atlas=None, caption="主视频"):
    """A VIDEO photo whose only ordinary-video source is ``mainMvUrls[0].url``."""
    photo = {
        "photoId": post_id,
        "photoType": "VIDEO",
        "caption": caption,
        "userName": "公开作者",
        "mainMvUrls": [{
            "url": url if url is not None else
            signed("p2.a.yximgs.com", "/v/main.mp4", "main-video"),
        }],
    }
    if atlas is not None:
        photo["ext_params"] = {"atlas": atlas}
    return photo


def raw_atlas_photo(atlas, post_id=WORK_ID, caption="示例 图文"):
    """One photo with an exact atlas block, for contract-shaped fixtures."""
    return {
        "photoId": post_id,
        "photoType": "ATLAS",
        "caption": caption,
        "userName": "公开作者",
        "ext_params": {"atlas": atlas},
    }


def init_html(photos, *, extra=None, captcha=False, raw=None, title_suffix=""):
    """Build the mobile share page body the reader parses from window.INIT_STATE."""
    if raw is not None:
        payload = raw
    else:
        state = {}
        for index, photo in enumerate(photos):
            state[f"photoPage{index}"] = {"photo": photo}
        if extra:
            state.update(extra)
        payload = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    body = (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>快手图文"
        + title_suffix
        + "</title></head><body>"
        + ("captcha " if captcha else "")
        + "<script>window.INIT_STATE = "
        + payload
        + ";</script></body></html>"
    )
    return body.encode("utf-8")


PAGE_PATH = "/fw/photo/{id}"
SHORT_PATH = "/short-video/{id}"
PAGE_PATHS = (PAGE_PATH, SHORT_PATH, "/fw/photo/{id}/", "/short-video/{id}/")


def register_page(server, body, post_id=WORK_ID):
    for template in PAGE_PATHS:
        server.routes[template.format(id=post_id)] = Route(body=body)


def set_page_route(server, route, post_id=WORK_ID):
    """Override the share-page response on every accepted direct path."""
    for template in PAGE_PATHS:
        server.routes[template.format(id=post_id)] = route


def register_basic_media(server, tag="one"):
    server.routes[f"/bs2/{tag}-1.jpg"] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[f"/bs2/{tag}-2.jpg"] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
    server.routes[f"/bs2/{tag}.mp3"] = Route(body=AUDIO_BYTES, content_type="audio/mpeg")


# ---------------------------------------------------------------------------
# Worker child
# ---------------------------------------------------------------------------

_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm
import link_downloader.kuaishou_gallery as kg

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("KUAISHOU_TEST_MAP", "{}"))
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
    if hasattr(kg, _name):
        setattr(kg, _name, fake)

limits = json.loads(os.environ.get("KUAISHOU_TEST_LIMITS", "{}"))
for _module in (wm, kg):
    for _name, _value in limits.items():
        if hasattr(_module, _name):
            setattr(_module, _name, int(_value))

from link_downloader.worker import main

main()
"""


# ---------------------------------------------------------------------------
# Routing and the shared reference object
# ---------------------------------------------------------------------------


class KuaishouRoutingTest(unittest.TestCase):
    def candidate(self, text):
        result = parse_links(text)
        self.assertEqual(len(result), 1, result)
        self.assertIsInstance(result[0], LinkCandidate, result)
        self.assertEqual(result[0].line, 1)
        self.assertEqual(result[0].source, "video")
        return result[0]

    def test_every_supported_direct_route_has_one_canonical_reference(self):
        for text in DIRECT_URLS:
            with self.subTest(text=text):
                candidate = self.candidate(text)
                # The shared text parser keeps the original address; only the
                # gallery reference normalizes it, so no other provider changes.
                self.assertEqual(candidate.url, text)
                self.assertIsNone(candidate.password)
                ref = kuaishou_gallery.gallery_ref(candidate.url)
                self.assertIsNotNone(ref, text)
                self.assertEqual(ref.canonical_url, CANONICAL)
                self.assertEqual(ref.post_id, WORK_ID)

    def test_tracking_query_fragment_and_one_trailing_slash_are_dropped(self):
        shapes = [
            f"https://www.kuaishou.com/short-video/{WORK_ID}/",
            f"https://www.kuaishou.com/short-video/{WORK_ID}?fid=1&cc=share_copylink",
            f"https://www.kuaishou.com/short-video/{WORK_ID}/?fid=1#fragment",
            f"https://m.gifshow.com/fw/photo/{WORK_ID}/?cc=share#x",
        ]
        canonical = {kuaishou_gallery.gallery_ref(text).canonical_url for text in shapes}
        self.assertEqual(canonical, {CANONICAL})

    def test_explicit_443_is_accepted_and_default_https_is_required(self):
        for text in (
            f"https://www.kuaishou.com:443/short-video/{WORK_ID}",
            f"https://m.gifshow.com:443/fw/photo/{WORK_ID}",
        ):
            with self.subTest(text=text):
                ref = kuaishou_gallery.gallery_ref(text)
                self.assertIsNotNone(ref)
                self.assertEqual(ref.canonical_url, CANONICAL)

    def test_non_https_userinfo_odd_ports_and_malformed_paths_are_not_galleries(self):
        rejected = [
            f"http://www.kuaishou.com/short-video/{WORK_ID}",
            f"https://user:pw@www.kuaishou.com/short-video/{WORK_ID}",
            f"https://www.kuaishou.com:8443/short-video/{WORK_ID}",
            f"https://www.kuaishou.com:/short-video/{WORK_ID}",
            f"https://www.kuaishou.com/short-video/{WORK_ID}/extra",
            "https://www.kuaishou.com/short-video/",
            "https://www.kuaishou.com/short-video/abc def",
            "https://www.kuaishou.com/short-video/abc/../def",
        ]
        for text in rejected:
            with self.subTest(text=text):
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(kuaishou_gallery.gallery_ref(text))

    def test_non_ascii_identifiers_are_rejected(self):
        for ident in ("作品123", "abc%20def", "abc\u200bdef", "abc.def"):
            with self.subTest(ident=ident):
                text = f"https://www.kuaishou.com/short-video/{ident}"
                self.assertIsNone(kuaishou_gallery.gallery_ref(text))

    def test_short_links_and_other_paths_keep_the_old_route(self):
        unchanged = [
            "https://v.kuaishou.com/AbCdEf",
            "https://v.kuaishou.com/AbCdEf/",
            f"https://www.kuaishou.com/f/AbCdEf",
            "https://www.kuaishou.com/",
            "https://www.kuaishou.com/profile/3xauthor",
            f"https://m.gifshow.com/short-video/{WORK_ID}",
            f"https://www.kuaishou.com/fw/photo/{WORK_ID}",
        ]
        for text in unchanged:
            with self.subTest(text=text):
                parsed = parse_links(text)
                self.assertIsInstance(parsed[0], (LinkCandidate, InputIssue), parsed)
                self.assertIsNone(kuaishou_gallery.gallery_ref(text))

    def test_lookalike_hosts_are_not_treated_as_kuaishou_shares(self):
        for text in (
            f"https://www.kuaishou.com.example.test/short-video/{WORK_ID}",
            f"https://kuaishou.com.evil.test/short-video/{WORK_ID}",
            f"https://gifshow.com/fw/photo/{WORK_ID}",
            f"https://evil-gifshow.com/fw/photo/{WORK_ID}",
        ):
            with self.subTest(text=text):
                self.assertIsNone(kuaishou_gallery.gallery_ref(text))

    def test_gallery_ref_exposes_only_the_canonical_post_identity(self):
        ref = kuaishou_gallery.gallery_ref(
            f"https://v.m.chenzhongtech.com/fw/photo/{OTHER_WORK_ID}/?x=1"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.post_id, OTHER_WORK_ID)
        self.assertEqual(ref.canonical_url,
                         f"https://www.kuaishou.com/short-video/{OTHER_WORK_ID}")
        for bad in (
            "https://example.com/short-video/123",
            f"http://www.kuaishou.com/short-video/{WORK_ID}",
            "https://v.kuaishou.com/AbCdEf",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(kuaishou_gallery.gallery_ref(bad))


class KuaishouWorkerTest(unittest.TestCase):
    def setUp(self):
        self.server = GalleryServer()
        self.addCleanup(self.server.close)
        self.temp = Path(_scratch("kuaishou-worker-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        register_page(self.server, init_html([atlas_photo()]))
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
            env["KUAISHOU_TEST_MAP"] = json.dumps(mapping_override or self.mapping())
            if limits:
                env["KUAISHOU_TEST_LIMITS"] = json.dumps(limits)
        else:
            env.pop("KUAISHOU_TEST_MAP", None)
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
            {"operation": "inspect_kuaishou_gallery",
             "url": url or CANONICAL},
            **kwargs,
        )

    def download(self, selection, *, post=None, name="stage", **kwargs):
        post = post or CANONICAL
        internal = kuaishou_gallery.selection_url(post, selection)
        stage = self.temp / name
        stage.mkdir(parents=True, exist_ok=True)
        outcome = self.run_worker(
            {"operation": "download_kuaishou_media", "url": internal,
             "stage": str(stage), "height": None},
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
            self.assertIn(entry["media_kind"], {"image", "audio"})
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
        for needle in ("yximgs.com", "x-signature", "/bs2/", "/v/one.mp4",
                       "http://", "https://"):
            self.assertNotIn(needle, lowered, text)

    # -- inspection ------------------------------------------------------
    def test_inspect_returns_ordered_identity_free_entries(self):
        register_page(self.server, init_html([atlas_photo(
            music="/bs2/one.mp3",
            sizes=[{"w": 1080, "h": 1440}, {"w": 720, "h": 960}],
        )]))
        outcome, entries = self.gallery()
        self.assertEqual(outcome.get("title"), "示例 图文")
        self.assertEqual([item["media_kind"] for item in entries],
                         ["image", "image", "audio"])
        self.assertEqual([item["title"] for item in entries],
                         ["图片 1", "图片 2", "背景音乐"])
        selectors = [item["selection"] for item in entries]
        self.assertEqual(len(set(selectors)), len(selectors))
        self.assertNotIn("url", json.dumps(entries).lower())
        self.assert_no_media_leak(json.dumps(entries, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)
        # Inspection reads one share page and never a resource.
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        request = self.server.requests[0]
        self.assertIn(request["host"], PAGE_HOSTS)
        self.assertIn(request["path"], (PAGE_PATH.format(id=WORK_ID),
                                        SHORT_PATH.format(id=WORK_ID)))
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])

    def test_cdn_list_and_camel_case_atlas_are_read(self):
        photo = atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
            cdn=("p2.a.yximgs.com",),
            cdn_list=[{"cdn": "tx2.a.yximgs.com"}],
            key="extParams",
            music="/bs2/one.mp3",
        )
        register_page(self.server, init_html([photo]))
        _outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries], ["image", "audio"])

    def test_top_level_atlas_key_is_read(self):
        photo = atlas_photo(list_paths=("/bs2/one-1.jpg",), music=None)
        photo.pop("ext_params")
        photo["atlas"] = {"list": ["/bs2/one-1.jpg"], "cdn": ["p2.a.yximgs.com"]}
        register_page(self.server, init_html([photo]))
        _outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries], ["image"])

    def test_music_is_only_listed_when_explicitly_declared(self):
        register_page(self.server, init_html([atlas_photo(music=None)]))
        _outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries], ["image", "image"])

    def test_repeated_candidates_for_the_same_id_use_the_first(self):
        register_page(self.server, init_html([
            atlas_photo(caption="第一份"),
            atlas_photo(caption="第二份"),
        ]))
        outcome, entries = self.gallery()
        # The same id twice is not a conflict; the first candidate is used.
        self.assertEqual(outcome["title"], "第一份")
        self.assertEqual(len(entries), 2)

    def test_several_different_candidate_ids_are_refused(self):
        register_page(self.server, init_html([
            atlas_photo(post_id=OTHER_WORK_ID, caption="别的作品"),
            atlas_photo(caption="本作品"),
        ]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn(WORK_ID, outcome["text"])

    def test_same_id_duplicates_with_different_atlas_resources_conflict(self):
        register_page(self.server, init_html([
            atlas_photo(list_paths=("/bs2/a-1.jpg",), caption="A"),
            atlas_photo(list_paths=("/bs2/b-1.jpg",), caption="B"),
        ]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome["text"].strip())
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(any(path.startswith("/bs2/") for path in self.server.paths()))

    def test_same_id_atlas_and_ordinary_video_conflict(self):
        for photos in (
            (atlas_photo(caption="图集"), video_photo(caption="视频")),
            (video_photo(caption="视频"), atlas_photo(caption="图集")),
        ):
            with self.subTest(order=[photo["photoType"] for photo in photos]):
                register_page(self.server, init_html(list(photos)))
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertNotEqual(outcome.get("media_type"), "video")
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertFalse(any(path.startswith("/bs2/")
                                     for path in self.server.paths()))

    def test_video_work_is_signalled_once_and_not_read_as_a_gallery(self):
        register_page(self.server, init_html([video_photo()]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("media_type"), "video")
        self.assertFalse(outcome.get("entries"))
        # The probe reads the page only; it must not fetch the manifest.
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        self.assertEqual(self.server.requests[0]["path"],
                         PAGE_PATH.format(id=WORK_ID))
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))

    def test_main_mv_url_is_video_evidence_and_is_not_requested(self):
        register_page(self.server, init_html([main_mv_photo()]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("media_type"), "video")
        self.assertFalse(outcome.get("entries"))
        # The probe reads the page only; the declared video address is never
        # fetched while recognising the work.
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        self.assertEqual(self.server.requests[0]["path"],
                         PAGE_PATH.format(id=WORK_ID))
        self.assertFalse(any("/v/" in path for path in self.server.paths()))
        self.assert_no_media_leak(json.dumps(outcome, ensure_ascii=False))
        self.assert_no_media_leak(self.last_stderr)

    def test_a_bare_or_hostless_url_is_not_video_evidence(self):
        cases = {
            "main-mv-bare": main_mv_photo(url="https://"),
            "main-mv-empty": main_mv_photo(url=""),
            "photo-url-bare": {
                "photoId": WORK_ID, "photoType": "VIDEO",
                "caption": "裸地址", "photoUrl": "https://",
            },
            "photo-h265-hostless": {
                "photoId": WORK_ID, "photoType": "VIDEO",
                "caption": "无主机", "photoH265Url": "https:///v/x.mp4",
            },
        }
        for name, photo in cases.items():
            with self.subTest(case=name):
                register_page(self.server, init_html([photo]))
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assertNotEqual(outcome.get("media_type"), "video")
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertFalse(any("/v/" in path for path in self.server.paths()))

    def test_explicit_empty_or_malformed_atlas_with_video_sources_is_not_a_video(self):
        atlases = {
            "empty-dict": {},
            "empty-list": {"list": []},
            "malformed-list": {"list": "not-a-list"},
            "invalid-entries": {"list": [123, None, ""]},
        }
        for name, atlas in atlases.items():
            photo = video_photo(caption="带空图集的视频")
            photo["ext_params"] = {"atlas": atlas}
            with self.subTest(case=name, source="manifest"):
                register_page(self.server, init_html([photo]))
                outcome = self.inspect()
                # An explicitly declared atlas must fail as a gallery with no
                # usable images, never fall through to an ordinary video.
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assertNotEqual(outcome.get("media_type"), "video")
                self.assertTrue(outcome["text"].strip())
                self.assertFalse(any(path.startswith("/bs2/")
                                     for path in self.server.paths()))
        for name, atlas in atlases.items():
            photo = main_mv_photo(atlas=atlas, caption="带空图集的主视频")
            with self.subTest(case=name, source="mainMvUrls"):
                register_page(self.server, init_html([photo]))
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assertNotEqual(outcome.get("media_type"), "video")
                self.assertFalse(any("/v/" in path for path in self.server.paths()))

    def test_a_video_work_with_an_atlas_is_treated_as_a_gallery(self):
        register_page(self.server, init_html([
            video_photo(with_atlas=True, caption="带图集"),
        ]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(outcome.get("media_type"), "gallery")
        self.assertEqual([item["media_kind"] for item in outcome["entries"]],
                         ["image", "image"])

    def test_video_without_manifest_or_of_another_type_is_not_video(self):
        # A VIDEO photo has no manifest evidence, so it is not a trusted video.
        register_page(self.server, init_html([video_photo(manifest=False)]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertNotEqual(outcome.get("media_type"), "video")
        self.assert_no_media_leak(outcome["text"])
        # A non-VIDEO photo without an atlas is not a gallery either.
        plain = {
            "photoId": WORK_ID,
            "photoType": "IMAGE",
            "caption": "没有图集",
        }
        register_page(self.server, init_html([plain]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertNotEqual(outcome.get("media_type"), "video")
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_reports_access_captcha_private_and_missing_data(self):
        cases = {
            "captcha": init_html([], captcha=True),
            "private": init_html([], extra={"result": 2}),
            "empty-state": init_html([]),
            "wrong-id": init_html([atlas_photo(post_id=OTHER_WORK_ID)]),
            "bad-json": init_html(None, raw="{not json"),
            "no-state": b"<html><body>nothing here</body></html>",
        }
        for name, body in cases.items():
            with self.subTest(case=name):
                register_page(self.server, body)
                outcome = self.inspect()
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assertTrue(outcome["text"].strip())
                self.assert_no_media_leak(outcome["text"])
                self.assertNotIn(WORK_ID, outcome["text"])

    def test_explicit_login_verification_is_named(self):
        register_page(self.server, init_html([], captcha=True))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("验证", outcome["text"])

    def test_gallery_without_images_or_over_fifty_resources_fails(self):
        register_page(self.server, init_html([atlas_photo(list_paths=())]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

        fifty = [f"/bs2/item-{n}.jpg" for n in range(50)]
        for path in fifty:
            self.server.routes[path] = Route(body=IMAGE_BYTES, content_type="image/jpeg")
        register_page(self.server, init_html([atlas_photo(list_paths=fifty)]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(len(outcome["entries"]), 50)
        self.assertEqual([item["index"] for item in outcome["entries"]],
                         list(range(1, 51)))

        over = [f"/bs2/item-{n}.jpg" for n in range(51)]
        register_page(self.server, init_html([atlas_photo(list_paths=over)]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

        # The last declared resource (music) counts towards the same cap.
        register_page(self.server, init_html([atlas_photo(
            list_paths=fifty, music="/bs2/one.mp3",
        )]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)

    def test_offset_and_missing_list_entries_are_skipped_and_renumbered(self):
        photo = atlas_photo(
            list_paths=("/bs2/one-1.jpg", "", None, 42, "/bs2/one-2.jpg"),
            sizes=[{"w": 1080, "h": 1440}],
        )
        register_page(self.server, init_html([photo]))
        _outcome, entries = self.gallery()
        self.assertEqual([item["media_kind"] for item in entries], ["image", "image"])
        self.assertEqual([item["index"] for item in entries], [1, 2])

    def test_inspect_rejects_an_html_page_over_the_limit(self):
        register_page(self.server, init_html([atlas_photo()]))
        outcome = self.inspect(limits={"HTML_LIMIT": 64})
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

    def test_inspect_rejects_http_error_and_cross_origin_redirect(self):
        page = PAGE_PATH.format(id=WORK_ID)
        set_page_route(self.server, Route(body=b"blocked", status=403))
        restricted = self.inspect()
        self.assertEqual(restricted["kind"], "error", restricted)
        self.assert_no_media_leak(restricted["text"])
        self.server.requests.clear()
        set_page_route(self.server, Route(location=f"https://{OTHER_HOST}{page}"))
        away = self.inspect()
        self.assertEqual(away["kind"], "error", away)
        self.assertIn(page, self.server.paths())
        self.assertNotIn(page, self.server.request_paths_for(OTHER_HOST))
        self.assert_no_media_leak(away["text"])

    def test_inspect_rejects_non_kuaishou_and_non_https_addresses_before_connect(self):
        for url in (
            "https://example.com/short-video/123",
            f"http://www.kuaishou.com/short-video/{WORK_ID}",
            f"https://www.kuaishou.com:8443/short-video/{WORK_ID}",
            f"https://user:pw@www.kuaishou.com/short-video/{WORK_ID}",
            "https://127.0.0.1/short-video/123",
            "https://v.kuaishou.com/AbCdEf",
        ):
            with self.subTest(url=url):
                outcome = self.inspect(url, inject=False)
                self.assertEqual(outcome["kind"], "error", (url, outcome))
                self.assert_no_media_leak(outcome["text"])
        self.assertEqual(self.server.requests, [])

    def test_resources_on_other_hosts_and_traversal_are_not_offered(self):
        evil = atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
            cdn=("yximgs.com.evil.test",),
        )
        register_page(self.server, init_html([evil]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])

        self.server.requests.clear()
        traversal = atlas_photo(list_paths=("../secret.jpg",))
        register_page(self.server, init_html([traversal]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertFalse(any(path.startswith("/bs2/") for path in self.server.paths()))

        self.server.requests.clear()
        absolute_evil = atlas_photo(
            list_paths=(signed(OTHER_HOST, "/bs2/one-1.jpg", "evil"),),
        )
        register_page(self.server, init_html([absolute_evil]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertFalse(any(item["host"] == OTHER_HOST
                             for item in self.server.requests))

    # -- selected downloads ---------------------------------------------
    def test_only_the_selected_image_is_requested_and_saved(self):
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg", "/bs2/one-2.jpg"),
            music="/bs2/one.mp3",
        )]))
        _outcome, entries = self.gallery()
        self.server.requests.clear()
        outcome, stage = self.download(entries[0]["selection"], name="image")
        self.assertEqual(outcome["kind"], "result", outcome)
        filename = outcome["filename"]
        self.assertEqual(Path(filename).name, filename)
        saved = stage / filename
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.read_bytes(), IMAGE_BYTES)
        requested = self.server.paths()
        page_requests = [path for path in requested
                         if path in (PAGE_PATH.format(id=WORK_ID),
                                     SHORT_PATH.format(id=WORK_ID))]
        media = [path for path in requested if path not in page_requests]
        self.assertEqual(len(page_requests), 1, requested)
        self.assertEqual(media, ["/bs2/one-1.jpg"], requested)
        request = next(item for item in self.server.requests
                       if item["path"] == "/bs2/one-1.jpg")
        self.assertEqual(request["host"], "p2.a.yximgs.com")
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])
        self.assertTrue(
            any(frame.get("kind") == "progress" for frame in self.last_frames),
            self.last_frames,
        )
        self.assert_no_media_leak(self.last_stderr)

    def test_background_music_is_independently_selectable(self):
        register_page(self.server, init_html([atlas_photo(music="/bs2/one.mp3")]))
        _outcome, entries = self.gallery()
        audio = entries[-1]
        self.assertEqual(audio["media_kind"], "audio")
        self.server.requests.clear()
        outcome, stage = self.download(audio["selection"], name="audio")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), AUDIO_BYTES)
        media = [path for path in self.server.paths()
                 if not path.startswith(("/fw/photo", "/short-video"))]
        self.assertEqual(media, ["/bs2/one.mp3"])

    def test_download_failure_status_mime_and_size_leave_no_file(self):
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
        )]))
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
                self.server.routes["/bs2/one-1.jpg"] = route
                outcome, stage = self.download(selection, name=name)
                self.assertEqual(outcome["kind"], "error", (name, outcome))
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [], name)

    def test_retry_reads_the_current_signed_address(self):
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
        )]))
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        refreshed = atlas_photo(list_paths=("/bs2/one-1.jpg?x-signature=refreshed",))
        self.server.routes["/bs2/one-1.jpg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        register_page(self.server, init_html([refreshed]))
        outcome, stage = self.download(selection, name="retry-current")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        media = [item for item in self.server.requests
                 if item["path"] == "/bs2/one-1.jpg"]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertIn("refreshed", media[0]["query"])
        self.assertNotIn("refreshed", self.frame_text())

    def test_declared_cdn_list_is_used_in_declared_order(self):
        """The locked reference reads ``atlas.cdn`` as a list of trusted hosts."""
        photo = raw_atlas_photo({
            "list": ["/bs2/one-1.jpg"],
            "cdn": ["tx2.a.yximgs.com", "p2.a.yximgs.com"],
        })
        register_page(self.server, init_html([photo]))
        _outcome, entries = self.gallery()
        self.server.requests.clear()
        outcome, stage = self.download(entries[0]["selection"], name="cdn-order")
        self.assertEqual(outcome["kind"], "result", outcome)
        media = [item for item in self.server.requests
                 if item["path"] == "/bs2/one-1.jpg"]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertEqual(media[0]["host"], "tx2.a.yximgs.com",
                         "declared atlas.cdn order must decide the first host")

    def test_foreign_cdn_list_is_not_replaced_by_the_default(self):
        """A declared list of only foreign hosts must not fall back to p2."""
        photo = raw_atlas_photo({
            "list": ["/bs2/one-1.jpg"],
            "cdn": ["yximgs.com.evil.test"],
        })
        register_page(self.server, init_html([photo]))
        outcome = self.inspect()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertFalse(any(path == "/bs2/one-1.jpg"
                             for path in self.server.paths()))

    def test_relative_path_identity_survives_a_cdn_refresh(self):
        first = atlas_photo(list_paths=("/bs2/one-1.jpg",),
                           cdn=("p2.a.yximgs.com",))
        register_page(self.server, init_html([first]))
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        second = atlas_photo(list_paths=("/bs2/one-1.jpg",),
                            cdn=("tx2.a.yximgs.com", "p2.a.yximgs.com"))
        register_page(self.server, init_html([second]))
        refreshed = self.inspect()
        self.assertEqual(refreshed["kind"], "result", refreshed)
        self.assertEqual(refreshed["entries"][0]["selection"], selection)
        self.server.requests.clear()
        outcome, stage = self.download(selection, name="cdn-refresh")
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), IMAGE_BYTES)
        media = [item for item in self.server.requests
                 if item["path"] == "/bs2/one-1.jpg"]
        self.assertEqual(len(media), 1, self.server.requests)
        self.assertEqual(media[0]["host"], "tx2.a.yximgs.com")

    def test_absolute_path_identity_changes_with_host_or_path(self):
        absolute = atlas_photo(
            list_paths=(signed("p2.a.yximgs.com", "/bs2/abs-1.jpg", "sig-one"),),
        )
        self.server.routes["/bs2/abs-1.jpg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        register_page(self.server, init_html([absolute]))
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]

        moved_host = atlas_photo(
            list_paths=(signed("tx2.a.yximgs.com", "/bs2/abs-1.jpg", "sig-two"),),
        )
        register_page(self.server, init_html([moved_host]))
        outcome, stage = self.download(selection, name="abs-host")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(any(item["host"] == "tx2.a.yximgs.com"
                             for item in self.server.requests))
        self.assertEqual(list(stage.rglob("*")), [])

        moved_path = atlas_photo(
            list_paths=(signed("p2.a.yximgs.com", "/bs2/abs-2.jpg", "sig-three"),),
        )
        register_page(self.server, init_html([moved_path]))
        outcome, stage = self.download(selection, name="abs-path")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])

    def test_signature_is_not_stored_and_absolute_url_is_not_requested(self):
        absolute = atlas_photo(
            list_paths=(signed("p2.a.yximgs.com", "/bs2/abs-1.jpg", "secret-signature"),),
        )
        self.server.routes["/bs2/abs-1.jpg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg"
        )
        register_page(self.server, init_html([absolute]))
        outcome, entries = self.gallery()
        text = json.dumps(outcome, ensure_ascii=False).lower()
        self.assertNotIn("secret-signature", text)
        self.assertNotIn("x-signature", text)
        self.assertNotIn("yximgs", text)
        self.assertNotIn("secret-signature", self.frame_text())
        internal = kuaishou_gallery.selection_url(CANONICAL, entries[0]["selection"])
        self.assertNotIn("signature", internal.lower())
        self.assertNotIn("yximgs", internal.lower())
        self.assertNotIn("http", urlsplit(internal).fragment.lower())

    def test_retry_fails_when_the_selected_resource_path_changed(self):
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg", "/bs2/one-2.jpg"),
        )]))
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        changed = atlas_photo(list_paths=("/bs2/two-1.jpg", "/bs2/one-2.jpg"))
        register_basic_media(self.server, tag="two")
        register_page(self.server, init_html([changed]))
        outcome, stage = self.download(selection, name="identity")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertNotIn("/bs2/two-1.jpg", self.server.paths())
        self.assertEqual(list(stage.rglob("*")), [])

    def test_retry_fails_on_a_wrong_work_id_without_downloading(self):
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
        )]))
        _outcome, entries = self.gallery()
        selection = entries[0]["selection"]
        other = f"https://www.kuaishou.com/short-video/{OTHER_WORK_ID}"
        # The address names the other work, but the page returns this work's
        # id, so the re-read must refuse instead of downloading anything.
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
        )]), post_id=OTHER_WORK_ID)
        self.server.requests.clear()
        outcome, stage = self.download(selection, post=other, name="wrong-id")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertFalse(any(path == "/bs2/one-1.jpg" for path in self.server.paths()))
        self.assertEqual(list(stage.rglob("*")), [])

    def test_selection_url_rejects_a_foreign_post_or_a_malformed_choice(self):
        with self.assertRaises(kuaishou_gallery.KuaishouError):
            kuaishou_gallery.selection_url("https://example.com/short-video/123",
                                           "image.1.0123456789abcdef")
        for bad in (
            "",
            "image.1.0123456789abcde",                 # too short
            "image.1.0123456789abcdef/../x",           # path-like
            "https://p2.a.yximgs.com/x.jpg",           # an address, not a choice
            "image.1.0123456789abcdef?x-signature=s",  # signature-like
            "video.1.0123456789abcdef",                # unknown kind
            "live.1.0123456789abcdef",                 # no live photos here
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(kuaishou_gallery.KuaishouError):
                    kuaishou_gallery.selection_url(CANONICAL, bad)
        internal = kuaishou_gallery.selection_url(CANONICAL, "audio.0.0123456789abcdef")
        self.assertEqual(internal, CANONICAL + "#media=audio.0.0123456789abcdef")

    def test_media_cross_origin_redirect_and_unsolicited_partial_are_rejected(self):
        register_page(self.server, init_html([atlas_photo(
            list_paths=("/bs2/one-1.jpg",),
        )]))
        _outcome, entries = self.gallery()
        self.server.routes["/bs2/one-1.jpg"] = Route(
            location=f"https://{OTHER_HOST}/bs2/one-1.jpg"
        )
        outcome, stage = self.download(entries[0]["selection"], name="redirect")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assert_no_media_leak(outcome["text"])
        self.assertEqual(list(stage.rglob("*")), [])
        self.assertNotIn("/bs2/one-1.jpg",
                         self.server.request_paths_for(OTHER_HOST))
        self.server.routes["/bs2/one-1.jpg"] = Route(
            body=IMAGE_BYTES, content_type="image/jpeg", status=206
        )
        outcome, stage = self.download(entries[0]["selection"], name="partial")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(list(stage.rglob("*")), [])

    def test_download_rejects_a_foreign_or_malformed_internal_address(self):
        for internal in (
            f"https://example.com/short-video/{WORK_ID}#media=image.1.0123456789abcdef",
            f"{CANONICAL}#media=image.1.bad",
            CANONICAL,
        ):
            with self.subTest(internal=internal):
                stage = self.temp / "invalid"
                stage.mkdir(parents=True, exist_ok=True)
                outcome = self.run_worker(
                    {"operation": "download_kuaishou_media", "url": internal,
                     "stage": str(stage), "height": None},
                )
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assert_no_media_leak(outcome["text"])
                self.assertEqual(list(stage.rglob("*")), [])


class DownloadJobKuaishouEntryTest(unittest.TestCase):
    def test_the_existing_job_entry_point_carries_both_gallery_operations(self):
        from link_downloader.download_job import DownloadJob

        job = DownloadJob()
        self.addCleanup(job.deleteLater)
        with mock.patch.object(job.process, "start") as started:
            job.start("inspect_kuaishou_gallery", CANONICAL)
            self.assertEqual(job.request,
                             {"operation": "inspect_kuaishou_gallery", "url": CANONICAL})
            self.assertTrue(job.active)
            self.assertTrue(started.called)
            job.active = False
            internal = kuaishou_gallery.selection_url(CANONICAL,
                                                      "image.1.0123456789abcdef")
            folder = Path(_scratch("kuaishou-job-"))
            self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
            job.start("download_kuaishou_media", internal, directory=str(folder),
                      height=None)
            self.assertEqual(job.request["operation"], "download_kuaishou_media")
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


class VideoQueueKuaishouTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("kuaishou-queue-"))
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
        return kuaishou_gallery.selection_url(CANONICAL, selection)

    def test_kuaishou_task_persists_operation_and_dispatches_it(self):
        legacy = self.queue.enqueue(
            url="https://www.bilibili.com/video/BV1Legacy",
            name="旧任务.mp4", directory=str(self.temp), height=720,
        )
        gallery = self.queue.enqueue(
            url=self.internal(), name="图片 1 示例",
            directory=str(self.temp), height=None,
            operation="download_kuaishou_media",
        )
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(gallery)
        self.assertEqual(gallery["provider"], "video")
        self.assertEqual(gallery["operation"], "download_kuaishou_media")
        self.assertNotIn("operation", legacy)
        self.assertIn("#media=image.1.", gallery["url"])
        self.assertNotIn("x-signature", json.dumps(self.queue.tasks))
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"], "download")
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_kuaishou_media")
        self.assertEqual(self.worker.starts[-1]["url"], gallery["url"])
        self.worker.finish({"kind": "error", "text": "夹具失败"})
        self.assertEqual(self.queue.tasks[gallery["id"]]["status"], "failed")
        self.queue.retry(gallery["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_kuaishou_media")

    def test_running_kuaishou_task_can_be_cancelled_and_retried(self):
        task = self.queue.enqueue(
            url=self.internal("audio.0.0123456789abcdef"), name="背景音乐",
            directory=str(self.temp), height=None,
            operation="download_kuaishou_media",
        )
        self.queue.start_next()
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "running")
        self.queue.cancel(task["id"])
        self.assertEqual(self.worker.cancels, 1)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.worker.starts[-1]["operation"],
                         "download_kuaishou_media")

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

    def test_restart_reads_the_kuaishou_operation_and_completion(self):
        task = self.queue.enqueue(
            url=self.internal("audio.0.0123456789abcdef"), name="背景音乐",
            directory=str(self.temp), height=None,
            operation="download_kuaishou_media",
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
        self.assertEqual(record["operation"], "download_kuaishou_media")
        self.assertEqual(record["url"], task["url"])
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["filePath"], str(target))


# ---------------------------------------------------------------------------
# History: one record per work, one binding per selected task
# ---------------------------------------------------------------------------


class KuaishouHistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("kuaishou-history-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.bridge = HistoryBridge(self.temp / "history.sqlite3")
        self.addCleanup(self.bridge.close)

    def test_selected_media_share_the_canonical_work_record(self):
        history_id = self.bridge.record_parsed("video", CANONICAL, "示例 图文")
        self.assertTrue(history_id)
        selections = ("image.1.0123456789abcdef", "image.2.fedcba9876543210",
                      "audio.0.0123456789abcdef")
        for index, selection in enumerate(selections, start=1):
            internal = kuaishou_gallery.selection_url(CANONICAL, selection)
            self.assertTrue(internal.startswith(CANONICAL + "#media="))
            path = self.temp / f"媒体 {index}.bin"
            path.write_bytes(b"x" * (index + 1))
            task = {"id": f"kuaishou-{index}", "provider": "video",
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
                         {"kuaishou-1", "kuaishou-2", "kuaishou-3"})
        for selection in selections:
            internal = kuaishou_gallery.selection_url(CANONICAL, selection)
            self.assertNotIn("x-signature", internal)
            self.assertNotIn("yximgs", internal)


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


KUAISHOU_RESULT = {
    "kind": "result",
    "media_type": "gallery",
    "title": "示例 图文",
    "entries": [
        {"index": 1, "title": "图片 1", "media_kind": "image",
         "selection": "image.1.0123456789abcdef"},
        {"index": 2, "title": "图片 2", "media_kind": "image",
         "selection": "image.2.fedcba9876543210"},
        {"index": 3, "title": "背景音乐", "media_kind": "audio",
         "selection": "audio.0.0123456789abcdef"},
    ],
}

DOUYIN_NOTE = "https://www.douyin.com/note/7123456789012345678"


class LinkPageKuaishouTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("kuaishou-ui-"))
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

    def run_parse(self, text, result=KUAISHOU_RESULT, operation="inspect_kuaishou_gallery"):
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

    def test_unified_entry_routes_a_direct_work_to_the_gallery_read(self):
        entries = self.run_parse(f"https://m.gifshow.com/fw/photo/{WORK_ID}")
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_kuaishou_gallery"])
        self.assertEqual(self.job.starts[0]["url"],
                         f"https://m.gifshow.com/fw/photo/{WORK_ID}")
        self.assertEqual(entries[0]["status"], "ready")
        self.assertEqual(entries[0]["title"], "示例 图文")
        self.assertEqual(len(entries[0]["collection"]), 3)

    def test_an_official_kuaishou_short_link_is_expanded_by_the_gallery_route(self):
        self.job.responses.clear()
        self.job.responses["inspect_kuaishou_gallery"] = [KUAISHOU_RESULT]
        self.page.text.setPlainText("https://v.kuaishou.com/AbCdEf")
        self.page.parse_button.click()
        self.assertTrue(wait_until(
            lambda: not self.page.parsing and not self.job.active
        ), self.job.starts)
        self.assertEqual([start["operation"] for start in self.job.starts],
                         ["inspect_kuaishou_gallery"])
        self.assertEqual(self.job.starts[0]["url"], "https://v.kuaishou.com/AbCdEf")
        self.assertEqual(self.page.entries[0]["status"], "ready")

    def test_a_recognised_video_work_falls_back_to_inspect_exactly_once(self):
        raw = f"https://www.kuaishou.com/short-video/{WORK_ID}/?cc=share"
        self.job.responses["inspect_kuaishou_gallery"] = [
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
                         ["inspect_kuaishou_gallery", "inspect"])
        # The ordinary inspect gets the original address, exactly once.
        self.assertEqual(self.job.starts[1]["url"], raw)
        self.assertEqual(self.page.entries[0]["status"], "failed")
        # A failed fallback never loops.
        self.page.advance()
        self.assertTrue(wait_until(lambda: not self.job.active))
        self.assertEqual(len(self.job.starts), 2, self.job.starts)

    def test_web_button_does_not_take_over_a_kuaishou_work(self):
        url = f"https://www.kuaishou.com/short-video/{WORK_ID}"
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
        self.run_parse(f"https://www.kuaishou.com/short-video/{WORK_ID}")
        entry = self.detail()
        rows = [self.page.collection_tree.topLevelItem(i) for i in range(3)]
        self.assertTrue(all(row.checkState(0) == Qt.CheckState.Unchecked for row in rows))
        self.assertFalse(self.page.collection_tree.isHidden())
        rows[1].setCheckState(0, Qt.CheckState.Checked)
        self.page.add_button.click()
        self.assertTrue(wait_until(lambda: len(self.queue.tasks) == 1))
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(task["operation"], "download_kuaishou_media")
        self.assertEqual(task["provider"], "video")
        self.assertEqual(task["url"],
                         kuaishou_gallery.selection_url(
                             CANONICAL, "image.2.fedcba9876543210"))
        self.assertNotIn("yximgs", task["url"])
        self.assertNotIn("x-signature", task["url"])
        self.assertIn("图片 2", task["name"])
        # Re-clicking never queues the same item twice.
        self.page.add_button.click()
        self.assertEqual(len(self.queue.tasks), 1)
        self.assertEqual(entry.get("entry_states"), {2: "done"})

    def test_selected_media_bind_one_canonical_history_record(self):
        self.run_parse(f"https://www.kuaishou.com/short-video/{WORK_ID}")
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
        self.run_parse(f"https://www.kuaishou.com/short-video/{WORK_ID}")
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
            if "image.2." in kwargs["url"] and not failed:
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
            self.assertIn("image.2.", calls[0])
            self.assertEqual(entry["status"], "queued")

    def test_gallery_error_and_empty_result_are_reported_without_leaking(self):
        entries = self.run_parse(
            f"https://www.kuaishou.com/short-video/{WORK_ID}",
            result={"kind": "error", "text": "无法读取快手分享页，请检查网络后重试。"},
        )
        self.assertEqual(entries[0]["status"], "failed")
        self.assertTrue(self.page.notice.text())
        self.assertNotIn("yximgs", self.page.notice.text())
        empty = {"kind": "result", "media_type": "gallery", "title": "空作品",
                 "entries": []}
        entries = self.run_parse(
            f"https://www.kuaishou.com/short-video/{WORK_ID}", empty
        )
        self.assertEqual(entries[0]["status"], "failed")
        self.assertIn("没有", entries[0]["message"])

    def test_existing_douyin_and_web_media_routes_are_unchanged(self):
        # A Douyin note still belongs to its own gallery read.
        self.assertIsNotNone(douyin_gallery.gallery_ref(DOUYIN_NOTE))
        self.assertIsNone(kuaishou_gallery.gallery_ref(DOUYIN_NOTE))
        self.assertTrue(link_page_module.LinkPage.web_page("https://example.com/page"))
        self.assertFalse(link_page_module.LinkPage.web_page(
            f"https://www.kuaishou.com/short-video/{WORK_ID}"))
        self.assertFalse(link_page_module.LinkPage.web_page(DOUYIN_NOTE))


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


class KuaishouRestartTest(unittest.TestCase):
    def setUp(self):
        self.temp = Path(_scratch("kuaishou-restart-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        (self.temp / "data").mkdir()

    def test_chinese_names_and_canonical_history_survive_a_fresh_process(self):
        worker = QueueWorker()
        queue = VideoQueue(self.temp / "data", worker=worker)
        bridge = HistoryBridge(self.temp / "data" / "history.sqlite3")
        history_id = bridge.record_parsed("video", CANONICAL, "示例 图文")
        tasks = []
        for index, (kind, selection) in enumerate((
            ("图片", "image.1.0123456789abcdef"),
            ("图片", "image.2.fedcba9876543210"),
            ("背景音乐", "audio.0.0123456789abcdef"),
        ), start=1):
            task = queue.enqueue(
                url=kuaishou_gallery.selection_url(CANONICAL, selection),
                name=f"{kind} 示例 图文",
                directory=str(self.temp), height=None,
                operation="download_kuaishou_media",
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
        expected_names = {task["id"]: f"{kind} 示例 图文" for kind, task in tasks}
        for kind, task in tasks:
            self.assertEqual(by_id[task["id"]]["operation"],
                             "download_kuaishou_media")
            self.assertIn("#media=", by_id[task["id"]]["url"])
            self.assertEqual(by_id[task["id"]]["name"],
                             expected_names[task["id"]])
        self.assertEqual({row[1] for row in snapshot["bindings"]}, {history_id})
        self.assertEqual({row[0] for row in snapshot["files"]},
                         {tasks[0][1]["id"]})
        self.assertEqual([(row[0], row[1]) for row in snapshot["history"]],
                         [(history_id, CANONICAL)])


if __name__ == "__main__":
    unittest.main()
