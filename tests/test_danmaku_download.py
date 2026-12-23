"""Task #80: offline acceptance for single-part Bilibili danmaku XML download.

Every byte in this module is produced on this machine.  The production worker
is driven through its public stdin/stdout protocol with a synthetic public view
JSON (loopback HTTP) and a real loopback HTTPS fixture for the one XML resource,
through the production public transport.  The queue, IPC and UI layers are
driven with fakes.  No real site, account, user data, VM, dependency lock or
packaging step is touched.  Child processes decode their output with an explicit
UTF-8 encoding so Chinese frames stay readable on Windows.

Locked references read first (no modification):
  - ``.tmp/dr-src/.../app/core.py``: ``has_danmaku`` (line 849), subtitle/danmaku
    metadata read with ``writesubtitles=True`` (lines 892/1560), the raw
    ``base + '.danmaku.xml'`` kept beside video data (lines 1619-1627).
  - local yt-dlp ``extractor/bilibili.py:255-260``: ``_get_subtitles`` builds
    ``https://comment.bilibili.com/{cid}.xml`` for the 'danmaku' pseudo-track.

Only the native XML is saved here.  No ASS conversion, burn-in, history
segmentation, root-cid fallback, video stream, login session or other site is
part of this contract.
"""

from __future__ import annotations

import http.server
import io
import ipaddress
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QTreeWidgetItem  # noqa: E402

from link_downloader import (  # noqa: E402
    bilibili,
    download_job as download_job_module,
    link_page as link_page_module,
    web_media,
    worker,
)
from link_downloader.download_job import DownloadJob, publish_video  # noqa: E402
from link_downloader.link_input import LinkCandidate  # noqa: E402
from link_downloader.link_page import USER_ROLE, LinkPage  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_ENGINE_NAME = "SingleVideoDL"
ACCEPT = ROOT / ".tmp" / "danmaku-80-acceptance"
CERT = ACCEPT / "fixture-cert.pem"
KEY = ACCEPT / "fixture-key.pem"

# The XML host is exactly the one the locked yt-dlp builds.  The fixture names
# are SAN entries on a locally signed certificate; no system trust store is
# changed.
PAGE_HOST = "comment.bilibili.com"
OTHER_HOST = "danmaku-other.test"
XML_HOSTS = (PAGE_HOST, OTHER_HOST)

BV_ID = "BV1Dm80x80"
AV_ID = "av12345678"
AID = "12345678"
BV_URL_P1 = f"https://www.bilibili.com/video/{BV_ID}/?p=1"
BV_URL_P2 = f"https://www.bilibili.com/video/{BV_ID}/?p=2"
BV_URL_NO_P = f"https://www.bilibili.com/video/{BV_ID}/"
BV_HTTP_URL_P2 = f"http://www.bilibili.com/video/{BV_ID}/?p=2"
AV_URL_P2 = f"https://www.bilibili.com/video/{AV_ID}/?p=2"
WRONG_BV_URL = "https://www.bilibili.com/video/BV1Wrong80/?p=2"
OTHER_SITE_URL = "https://www.youtube.com/watch?v=dm80other"

P1_CID = 30001
P2_CID = 30002
ROOT_CID = 99999  # a trap: the root cid must never stand in for a page cid

XML_ONE = (
    '<?xml version="1.0" encoding="UTF-8"?><i>'
    '<d p="1.500,1,25,16777215,1700000000,0,abcdef,0">第一行弹幕</d>'
    "</i>"
).encode("utf-8")
XML_TWO = (
    '<?xml version="1.0" encoding="UTF-8"?><i>'
    '<d p="1.500,1,25,16777215,1700000000,0,abcdef,0">第一行弹幕</d>'
    '<d p="3.000,5,25,16777215,1700000002,0,123456,8">second line</d>'
    "</i>"
).encode("utf-8")
XML_BOM = b"\xef\xbb\xbf" + XML_ONE
XML_EMPTY = b'<i version="1"></i>'
XML_DTD = (
    b'<?xml version="1.0"?><!DOCTYPE i [<!ENTITY boom "bad">]><i>'
    b'<d p="1,1,25,16777215,0,0,abc,0">&boom;</d></i>'
)
XML_FAKE = b"<html><body>this is not danmaku</body></html>"
XML_BAD_UTF8 = b"\xff\xfe\x80<i><d>bad</d></i>"
XML_BAD_ROOT = b"<chat><d>pseudo</d></chat>"
XML_BAD_ENTRY = b"<i><d>p=no-attributes</d><span>noise</span></i>"
# The real B站 shape keeps a few empty/header elements before the <d> list.
# Header fields are legal companions; a chatid, when present, must name this
# exact part's CID, never another part's.
def real_shape_xml(cid, *, content="第一行弹幕"):
    return (
        '<?xml version="1.0" encoding="UTF-8"?><i>'
        "<chatserver>chat.bilibili.com</chatserver>"
        f"<chatid>{cid}</chatid>"
        "<mission>0</mission><maxlimit>1000</maxlimit><state>0</state>"
        "<real_name>0</real_name><source>k-v</source>"
        f'<d p="1.500,1,25,16777215,1700000000,0,abcdef,0">{content}</d>'
        "</i>"
    ).encode("utf-8")

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadDanmaku80Test")


def _scratch(prefix):
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(path)))


def xml_url(host=PAGE_HOST, cid=P2_CID):
    return f"https://{host}/{cid}.xml"


def view_payload(*, bvid=BV_ID, aid=12345678, pages=None, title="弹幕样片"):
    if pages is None:
        pages = [
            {"page": 1, "cid": P1_CID, "part": "上"},
            {"page": 2, "cid": P2_CID, "part": "下"},
        ]
    return {"code": 0, "message": "0",
            "data": {"bvid": bvid, "aid": aid, "title": title, "pages": pages}}


# ---------------------------------------------------------------------------
# Loopback HTTPS fixture for the XML resource
# ---------------------------------------------------------------------------


def _ensure_certificate():
    if CERT.is_file() and KEY.is_file():
        return
    ACCEPT.mkdir(parents=True, exist_ok=True)
    openssl = shutil.which("openssl")
    if not openssl:
        raise unittest.SkipTest("openssl is required for the loopback HTTPS fixture")
    names = [f"DNS:{name}" for name in XML_HOSTS]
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
    def __init__(self, *, body=b"", content_type="application/xml", status=200,
                 location=None, declared_length=None, omit_length=False,
                 header_override=None, redirect_once=False):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.declared_length = declared_length
        self.omit_length = omit_length
        self.header_override = header_override or {}
        # A same-origin redirect that lands on the *same* resource path is
        # legal; the first hit answers 302 and the next one answers normally.
        self.redirect_once = redirect_once
        self.hits = 0


class _XmlHandler(http.server.BaseHTTPRequestHandler):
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
        })
        route = fixture.routes.get(parsed.path)
        if route is None:
            self._reply(404, b"", "text/plain", None, 0, False, {})
            return
        route.hits += 1
        if route.redirect_once and route.hits == 1:
            self._reply(302, b"", None, f"https://{PAGE_HOST}{parsed.path}", 0, False, {})
            return
        if route.location is not None:
            self._reply(route.status, b"", None, route.location, 0, False, {})
            return
        length = route.declared_length
        if length is None and not route.omit_length:
            length = len(route.body)
        self._reply(route.status, route.body, route.content_type, None, length,
                    route.omit_length, route.header_override)

    def _reply(self, status, body, content_type, location, length, omit, headers):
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


class XmlServer:
    def __init__(self):
        _ensure_certificate()
        self.routes = {}
        self.requests = []
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _XmlHandler)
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
# Loopback view API fixture (the same trusted response fetch_view reads)
# ---------------------------------------------------------------------------


class _ViewHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802 - http.server contract
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        bvid = (query.get("bvid") or [""])[0]
        aid = (query.get("aid") or [""])[0]
        key = bvid or (f"av{aid}" if aid else "")
        self.server.view_requests.append({
            "path": parsed.path, "query": parsed.query,
            "cookie": self.headers.get("Cookie"),
            "authorization": self.headers.get("Authorization"),
        })
        payload = self.server.fixtures.get(key)
        if payload is None:
            payload = {"code": -404, "message": "not found", "data": None}
        if isinstance(payload, dict) and payload.get("_status"):
            self.send_response(int(payload["_status"]))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


class ViewServer:
    def __init__(self, fixtures):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ViewHandler)
        self.httpd.fixtures = fixtures
        self.httpd.view_requests = []
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.httpd.server_address[1]}/x/web-interface/view"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    @property
    def requests(self):
        return self.httpd.view_requests


# ---------------------------------------------------------------------------
# Child-process worker: real public transport, synthetic view, no sessions
# ---------------------------------------------------------------------------


_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm
import link_downloader.worker as wk

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("DM_TEST_MAP", "{}"))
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
calls_path = os.environ.get("DM_TEST_CALLS", "")
limits = json.loads(os.environ.get("DM_TEST_LIMITS", "{}"))
try:
    import link_downloader.danmaku_download as dm
except ImportError:
    dm = None
for _name, _value in limits.items():
    if dm is not None and hasattr(dm, _name):
        setattr(dm, _name, int(_value))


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
        return {"id": "dm80", "title": "弹幕样片",
                "formats": [{"format_id": "v", "height": 720, "vcodec": "h264"}]}


wk.SingleVideoDL = FakeEngine

from link_downloader.worker import main

main()
"""


class _Stdin:
    def __init__(self, payload):
        self.buffer = io.BytesIO(payload)


class DanmakuHttpsWorkerTest(unittest.TestCase):
    """Real TLS bytes through the production worker and public transport."""

    def setUp(self):
        self.fixtures = {BV_ID: view_payload()}
        self.view = ViewServer(self.fixtures)
        self.addCleanup(self.view.close)
        self.server = XmlServer()
        self.addCleanup(self.server.close)
        self.temp = _scratch("dm80-worker-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.run_count = 0

    def route(self, path, **fields):
        self.server.routes[path] = Route(**fields)

    def run_worker(self, *, url=BV_URL_P2, limits=None, mapping=None, timeout=90):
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
        env["LINK_DOWNLOADER_BILIBILI_API"] = self.view.endpoint
        env["DM_TEST_MAP"] = json.dumps(mapping or {h: self.server.port for h in XML_HOSTS})
        env["DM_TEST_CALLS"] = str(calls_path)
        if limits:
            env["DM_TEST_LIMITS"] = json.dumps(limits)
        request = {"operation": "download_danmaku", "url": url,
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
        kinds = [f.get("kind") for f in frames]
        self.last_stderr = completed.stderr.decode("utf-8", "replace")
        self.assertIn("ready", kinds, (frames, self.last_stderr))
        self.assertEqual(len(outcomes), 1, (frames, self.last_stderr))
        return outcomes[0], stage, frames, calls, completed

    def assert_no_leak(self, frames):
        # Never echo the resource bytes, the fixture names, signed values or
        # any login material into the IPC frames shown in the UI.
        text = json.dumps(frames, ensure_ascii=False).lower()
        for needle in ("comment.bilibili.com", "danmaku-other.test",
                       "第一行弹幕", "second line", "<d ", "<!doctype",
                       "x-signature", "cookie", "authorization"):
            self.assertNotIn(needle, text, text)

    def assert_anonymous_single_request(self, calls):
        # B站 login sessions must not be attached and yt-dlp must not be
        # asked to download a media format for this operation.
        for kind in ("bili_session", "youtube_session"):
            self.assertEqual([c for c in calls if c["kind"] == kind], [], calls)
        extracts = [c for c in calls if c["kind"] == "extract"]
        self.assertFalse(any(c["download"] for c in extracts), calls)

    # -- the happy path: one page, one XML -------------------------------

    def test_bv_p1_saves_raw_xml_bytes_from_fixed_host_and_path(self):
        self.route(f"/{P1_CID}.xml", body=XML_ONE,
                   content_type="application/xml; charset=utf-8")
        outcome, stage, frames, calls, _completed = self.run_worker(url=BV_URL_P1)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertIn("弹幕", outcome["filename"])
        self.assertIn("P1", outcome["filename"])
        saved = stage / outcome["filename"]
        self.assertEqual(saved.read_bytes(), XML_ONE, "the original XML bytes are kept")
        self.assertEqual(
            [item["path"] for item in self.server.requests], [f"/{P1_CID}.xml"],
            self.server.requests,
        )
        request = self.server.requests[0]
        self.assertEqual(request["host"], PAGE_HOST)
        self.assertIsNone(request["cookie"])
        self.assertIsNone(request["authorization"])
        self.assertEqual(len(self.view.requests), 1, self.view.requests)
        self.assertIn("bvid=", self.view.requests[0]["query"])
        self.assert_anonymous_single_request(calls)
        self.assert_no_leak(frames)
        self.assertEqual(len(list(stage.iterdir())), 1, list(stage.iterdir()))

    def test_bv_p2_uses_the_page_cid_not_root_or_p1(self):
        self.route(f"/{P2_CID}.xml", body=XML_TWO)
        self.route(f"/{P1_CID}.xml", body=XML_ONE)
        self.route(f"/{ROOT_CID}.xml", body=XML_ONE)
        outcome, stage, _frames, _calls, _completed = self.run_worker(url=BV_URL_P2)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertIn("P2", outcome["filename"])
        self.assertEqual(
            [item["path"] for item in self.server.requests], [f"/{P2_CID}.xml"],
            self.server.requests,
        )
        self.assertEqual((stage / outcome["filename"]).read_bytes(), XML_TWO)

    def test_av_p2_is_read_from_the_same_aid_response(self):
        self.fixtures[AV_ID] = view_payload(bvid=BV_ID, aid=int(AID))
        self.route(f"/{P2_CID}.xml", body=XML_ONE)
        outcome, stage, _frames, _calls, _completed = self.run_worker(url=AV_URL_P2)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertIn("P2", outcome["filename"])
        self.assertEqual([item["path"] for item in self.server.requests],
                         [f"/{P2_CID}.xml"], self.server.requests)
        self.assertEqual(len(self.view.requests), 1, self.view.requests)
        self.assertIn("aid=", self.view.requests[0]["query"])

    def test_url_without_p_defaults_to_p1(self):
        self.route(f"/{P1_CID}.xml", body=XML_ONE)
        outcome, stage, _frames, _calls, _completed = self.run_worker(url=BV_URL_NO_P)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertIn("P1", outcome["filename"])
        self.assertEqual([item["path"] for item in self.server.requests],
                         [f"/{P1_CID}.xml"], self.server.requests)

    def test_http_source_stays_anonymous_and_extracts_over_https(self):
        self.route(f"/{P2_CID}.xml", body=XML_ONE)
        outcome, _stage, frames, calls, _completed = self.run_worker(url=BV_HTTP_URL_P2)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assert_anonymous_single_request(calls)
        self.assert_no_leak(frames)
        self.assertEqual(self.server.requests[0]["host"], PAGE_HOST)

    # -- metadata is the only other request ------------------------------

    def test_only_view_metadata_and_the_one_xml_are_requested(self):
        self.route(f"/{P2_CID}.xml", body=XML_ONE)
        outcome, _stage, _frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual(len(self.view.requests), 1, self.view.requests)
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        self.assertIsNone(self.view.requests[0]["cookie"])
        self.assertIsNone(self.view.requests[0]["authorization"])

    # -- ID / page / CID validation, no XML request ----------------------

    def test_mismatched_bv_id_is_refused_without_any_xml_request(self):
        outcome, stage, frames, _calls, _completed = self.run_worker(url=WRONG_BV_URL)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in outcome["text"]), outcome)
        self.assertEqual(self.server.requests, [], self.server.requests)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    def test_wrong_page_is_refused_without_any_xml_request(self):
        outcome, stage, frames, _calls, _completed = self.run_worker(
            url="https://www.bilibili.com/video/" + BV_ID + "/?p=3"
        )
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue("分 P" in outcome["text"] or "分P" in outcome["text"], outcome)
        self.assertEqual(self.server.requests, [], self.server.requests)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    def test_missing_or_nonpositive_cid_is_refused_without_xml_request(self):
        pages = [{"page": 1, "cid": P1_CID, "part": "上"},
                 {"page": 2, "cid": P2_CID, "part": "下"}]
        del pages[1]["cid"]
        self.fixtures[BV_ID] = view_payload(pages=pages)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in outcome["text"]), outcome)
        self.assertEqual(self.server.requests, [], self.server.requests)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    def test_view_access_error_has_a_fixed_message_without_xml_request(self):
        for payload in ({"code": -404, "message": "not found", "data": None},
                        {"_status": 500, "code": 0, "data": {}}):
            with self.subTest(payload=payload):
                self.server.requests.clear()
                self.view.requests.clear()
                self.fixtures[BV_ID] = payload
                outcome, stage, frames, _calls, _completed = self.run_worker()
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in outcome["text"]),
                                outcome)
                self.assertEqual(self.server.requests, [], self.server.requests)
                self.assertEqual(list(stage.iterdir()), [], stage)
                self.assert_no_leak(frames)

    # -- redirects, status, size, MIME, encoding, structure -------------

    def test_same_origin_redirect_to_the_same_resource_is_followed_once(self):
        self.route(f"/{P2_CID}.xml", body=XML_ONE, redirect_once=True)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual([item["path"] for item in self.server.requests],
                         [f"/{P2_CID}.xml", f"/{P2_CID}.xml"], self.server.requests)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), XML_ONE)
        self.assert_no_leak(frames)

    def test_same_origin_redirect_to_another_cid_is_blocked_before_a_request(self):
        # A same-origin Location that changes the CID must be refused from the
        # redirect header alone: the other CID's XML path is never requested.
        self.route(f"/{P2_CID}.xml", status=302,
                   location=f"https://{PAGE_HOST}/{P1_CID}.xml")
        self.route(f"/{P1_CID}.xml", body=XML_ONE)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual([item["path"] for item in self.server.requests],
                         [f"/{P2_CID}.xml"], self.server.requests)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    def test_cross_origin_redirect_is_rejected_without_a_second_request(self):
        self.route(f"/{P2_CID}.xml", status=302,
                   location=f"https://{OTHER_HOST}/steal.xml")
        self.route("/steal.xml", body=XML_ONE)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue("跳转" in outcome["text"] or "地址" in outcome["text"], outcome)
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    def test_bad_status_empty_and_wrong_mime_have_fixed_errors(self):
        cases = [
            ({"status": 500, "body": b"x"}, ("状态", "异常")),
            ({"body": b"", "declared_length": 0}, ("为空", "空")),
            ({"body": XML_ONE, "content_type": "text/html"}, ("格式", "类型", "MIME")),
        ]
        for fields, needles in cases:
            with self.subTest(fields=fields):
                self.server.requests.clear()
                self.route(f"/{P2_CID}.xml", **fields)
                outcome, stage, frames, _calls, _completed = self.run_worker()
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(any(word in outcome["text"] for word in needles), outcome)
                self.assertEqual(list(stage.iterdir()), [], stage)
                self.assert_no_leak(frames)

    def test_declared_oversize_body_is_refused_before_a_file(self):
        self.route(f"/{P2_CID}.xml", body=XML_ONE,
                   declared_length=8 * 1024 * 1024 + 1)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue("过大" in outcome["text"] or "8" in outcome["text"], outcome)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    def test_invalid_utf8_dtd_and_pseudo_xml_are_rejected(self):
        for body in (XML_BAD_UTF8, XML_DTD, XML_FAKE, XML_BAD_ROOT, XML_BAD_ENTRY):
            with self.subTest(body=body[:24]):
                self.server.requests.clear()
                self.route(f"/{P2_CID}.xml", body=body)
                outcome, stage, frames, _calls, _completed = self.run_worker()
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in outcome["text"]),
                                outcome)
                self.assertEqual(list(stage.iterdir()), [], stage)
                self.assert_no_leak(frames)

    def test_real_bili_header_fields_coexist_with_danmaku(self):
        body = real_shape_xml(P2_CID)
        self.route(f"/{P2_CID}.xml", body=body)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), body)
        self.assertEqual([i["path"] for i in self.server.requests], [f"/{P2_CID}.xml"])
        self.assert_no_leak(frames)

    def test_chatid_must_name_the_requested_part_cid(self):
        for chatid in (P1_CID, ROOT_CID, 0, "not-a-number"):
            with self.subTest(chatid=chatid):
                self.server.requests.clear()
                self.route(f"/{P2_CID}.xml", body=real_shape_xml(chatid))
                outcome, stage, frames, _calls, _completed = self.run_worker()
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertEqual([i["path"] for i in self.server.requests],
                                 [f"/{P2_CID}.xml"], self.server.requests)
                self.assertEqual(list(stage.iterdir()), [], stage)
                self.assert_no_leak(frames)

    def test_bom_xml_is_accepted_and_saved_verbatim(self):
        self.route(f"/{P2_CID}.xml", body=XML_BOM)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), XML_BOM)
        self.assert_no_leak(frames)

    def test_zero_danmaku_gives_an_explicit_message_without_a_file(self):
        self.route(f"/{P2_CID}.xml", body=XML_EMPTY)
        outcome, stage, frames, _calls, _completed = self.run_worker()
        self.assertEqual(outcome["kind"], "error", outcome)
        text = outcome["text"]
        self.assertIn("弹幕", text)
        self.assertTrue(any(word in text for word in ("没有", "无", "暂无")), text)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_leak(frames)

    # -- retry re-checks the same part ----------------------------------

    def test_retry_revalidates_the_same_page_cid(self):
        self.route(f"/{P2_CID}.xml", body=XML_ONE)
        first, stage1, _frames1, _calls1, _completed1 = self.run_worker(url=BV_URL_P2)
        self.assertEqual(first["kind"], "result", first)
        self.assertEqual([i["path"] for i in self.server.requests], [f"/{P2_CID}.xml"])

        new_cid = 40002
        self.fixtures[BV_ID] = view_payload(pages=[
            {"page": 1, "cid": P1_CID, "part": "上"},
            {"page": 2, "cid": new_cid, "part": "下"},
        ])
        self.route(f"/{new_cid}.xml", body=XML_TWO)
        second, stage2, _frames2, _calls2, _completed2 = self.run_worker(url=BV_URL_P2)
        self.assertEqual(second["kind"], "result", second)
        self.assertEqual([i["path"] for i in self.server.requests],
                         [f"/{P2_CID}.xml", f"/{new_cid}.xml"], self.server.requests)
        self.assertEqual((stage2 / second["filename"]).read_bytes(), XML_TWO)
        self.assertEqual(len(list(stage1.iterdir())), 1)


# ---------------------------------------------------------------------------
# In-process seam: what the worker reads and never reads
# ---------------------------------------------------------------------------


class FakeView:
    calls = []
    payload = {}

    def __call__(self, ref):
        FakeView.calls.append({"kind": "bv", "vid": ref.vid, "page": ref.page}
                              if ref.kind == "bv" else
                              {"kind": "av", "vid": ref.vid, "page": ref.page})
        result = FakeView.payload
        if isinstance(result, Exception):
            raise result
        return result


class FakeDanmaku:
    calls = []

    def __call__(self, cid, page, stage, *, title="", progress=None):
        FakeDanmaku.calls.append({"cid": cid, "stage": str(stage), "page": page,
                                  "title": title})
        if progress is not None:
            progress("正在下载弹幕…", 50)
        name = f"{title}.P{page}.弹幕.xml"
        (stage / name).write_bytes(XML_ONE)
        return name


class FakeEngine:
    calls = []

    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        FakeEngine.calls.append({"url": url, "download": bool(download),
                                 "params": dict(self.params)})
        return {"id": "dm80", "title": "弹幕样片"}


class WorkerDanmakuSeamTest(unittest.TestCase):
    """The worker reads one trusted view response and never a video stream."""

    def setUp(self):
        self.temp = _scratch("dm80-seam-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.stage = self.temp / "stage"
        self.stage.mkdir()
        FakeView.calls = []
        FakeView.payload = view_payload()
        FakeDanmaku.calls = []
        FakeEngine.calls = []

    def run_worker(self, *, url=BV_URL_P2, operation="download_danmaku"):
        request = {"operation": operation, "url": url,
                   "stage": str(self.stage), "height": None}
        stdout = io.StringIO()
        with mock.patch.object(bilibili, "fetch_view", FakeView()), \
                mock.patch.object(worker, _ENGINE_NAME, FakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session") as bili, \
                mock.patch.object(worker.youtube_login, "attach_session") as youtube, \
                mock.patch("link_downloader.danmaku_download.download_danmaku",
                           FakeDanmaku()), \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps(request, ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        frames = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        return frames, bili, youtube

    def test_one_limited_view_read_and_no_video_or_session(self):
        frames, bili, youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertEqual(len(FakeView.calls), 1, FakeView.calls)
        self.assertEqual(FakeView.calls[0], {"kind": "bv", "vid": BV_ID, "page": 2})
        self.assertEqual(FakeDanmaku.calls[0]["page"], 2)
        self.assertFalse(any(call["download"] for call in FakeEngine.calls),
                         FakeEngine.calls)
        bili.assert_not_called()
        youtube.assert_not_called()

    def test_page_exactly_one_and_positive_cid_are_required(self):
        bad_pages = [
            [],  # no page at all
            [{"page": 1, "cid": P1_CID}],  # wrong page
            [{"page": 2, "cid": P2_CID}, {"page": 2, "cid": 22222}],  # duplicate
            [{"page": 2, "cid": 0}],  # nonpositive cid
            [{"page": 2, "cid": "30002"}],  # string cid
            [{"page": 2}],  # missing cid
        ]
        for pages in bad_pages:
            with self.subTest(pages=pages):
                FakeView.payload = view_payload(pages=pages)
                FakeDanmaku.calls = []
                frames, _bili, _youtube = self.run_worker()
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertEqual(FakeDanmaku.calls, [], FakeDanmaku.calls)
                self.assertEqual(list(self.stage.iterdir()), [], self.stage)

    def test_bv_and_av_ids_must_match_the_view_response(self):
        cases = [(BV_URL_P2, view_payload(bvid="BV1Other80")),
                 (AV_URL_P2, view_payload(bvid=BV_ID, aid=999))]
        for url, payload in cases:
            with self.subTest(url=url):
                FakeView.payload = payload
                FakeDanmaku.calls = []
                frames, _bili, _youtube = self.run_worker(url=url)
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertEqual(FakeDanmaku.calls, [], FakeDanmaku.calls)

    def test_view_lookup_failure_has_a_fixed_chinese_error(self):
        FakeView.payload = bilibili.PartLookupError("获取分 P 列表失败")
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in frames[-1]["text"]))
        self.assertEqual(FakeDanmaku.calls, [], FakeDanmaku.calls)

    def test_non_bilibili_url_is_refused_before_a_view_read(self):
        frames, _bili, _youtube = self.run_worker(url=OTHER_SITE_URL)
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertEqual(FakeView.calls, [], FakeView.calls)
        self.assertEqual(FakeDanmaku.calls, [], FakeDanmaku.calls)

    def test_progress_and_result_never_leak_xml_content(self):
        frames, _bili, _youtube = self.run_worker()
        text = json.dumps(frames, ensure_ascii=False)
        self.assertIn("弹幕", text)
        self.assertNotIn("第一行弹幕", text)
        self.assertNotIn("<d ", text)


# ---------------------------------------------------------------------------
# IPC: the original child-process channel and stage publish
# ---------------------------------------------------------------------------


class DownloadJobDanmakuTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("dm80-ipc-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))

    def start(self, operation):
        job = DownloadJob()
        job.process = mock.Mock()
        self.addCleanup(lambda: shutil.rmtree(job.stage, ignore_errors=True)
                        if job.stage is not None else None)
        job.start(operation, BV_URL_P2, directory=str(self.temp), height=None)
        return job

    def test_danmaku_uses_the_original_stdin_shape(self):
        job = self.start("download_danmaku")
        self.assertEqual(job.request["operation"], "download_danmaku")
        self.assertEqual(job.request["url"], BV_URL_P2)
        self.assertIsNone(job.request["height"])
        self.assertIn("stage", job.request)
        self.assertNotIn("subtitle_track", job.request)
        self.assertNotIn("context_url", job.request)

    def test_other_operations_never_carry_a_danmaku_marker(self):
        for operation in ("download", "download_audio", "download_cover", "download_subtitle"):
            with self.subTest(operation=operation):
                job = self.start(operation)
                self.assertNotIn("danmaku", json.dumps(job.request))

    def test_stage_publish_keeps_the_danmaku_filename(self):
        stage = self.temp / ".link-download-danmaku"
        stage.mkdir()
        name = "弹幕样片.P2.弹幕.xml"
        (stage / name).write_bytes(XML_ONE)
        (stage / "source.mp4").write_bytes(b"no media download")
        published = publish_video(stage, name)
        self.assertEqual(published.name, name)
        self.assertEqual(published.read_bytes(), XML_ONE)
        self.assertFalse(list(stage.glob("*.xml")))
        self.assertTrue((stage / "source.mp4").is_file())

    def test_missing_stage_file_is_not_published(self):
        stage = self.temp / ".link-download-danmaku"
        stage.mkdir()
        with self.assertRaises(OSError):
            publish_video(stage, "missing.P2.弹幕.xml")
        self.assertEqual(list(stage.iterdir()), [])

    def test_child_process_decodes_chinese_frames_as_utf8(self):
        payload = json.dumps({
            "operation": "download_danmaku", "url": "not a link",
            "stage": str(self.temp), "height": None,
        }, ensure_ascii=False)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["NO_PROXY"] = "*"
        completed = subprocess.run(
            [sys.executable, "-m", "link_downloader.worker"],
            cwd=str(ROOT), input=payload, capture_output=True,
            encoding="utf-8", errors="replace", timeout=60, env=env,
        )
        frames = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        self.assertIn("ready", [frame["kind"] for frame in frames])
        self.assertIn("error", [frame["kind"] for frame in frames], frames)
        self.assertTrue(any("\u4e00" <= char <= "\u9fff"
                            for char in frames[-1]["text"]))


# ---------------------------------------------------------------------------
# Queue: persistence, retry / restart, unchanged legacy routes
# ---------------------------------------------------------------------------


class FakeQueueJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.emit_cancelled_on_cancel = False

    def start(self, operation, url, *, directory=None, height=None,
              context_url=None, subtitle_track=None):
        self.starts.append({
            "operation": operation, "url": url, "directory": directory,
            "height": height, "context_url": context_url,
            "subtitle_track": subtitle_track,
        })

    def cancel(self):
        self.cancels += 1
        if self.emit_cancelled_on_cancel:
            self.completed.emit({"kind": "cancelled"})


class DanmakuQueueTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("dm80-queue-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.job = FakeQueueJob()
        self.queue = VideoQueue(self.temp, worker=self.job)
        self.addCleanup(self.close)

    def close(self):
        queue = self.queue
        if getattr(queue, "_dm80_closed", False):
            return
        queue._dm80_closed = True
        if queue.current is not None:
            queue.worker.emit_cancelled_on_cancel = True
            queue.shutdown()
        else:
            queue.lock.unlock()
        queue.deleteLater()
        if _APP is not None:
            _APP.processEvents()

    def persisted(self):
        path = self.temp / "video-tasks.json"
        if not path.is_file():
            return []
        return json.loads(path.read_text(encoding="utf-8"))["tasks"]

    def enqueue(self, url=BV_URL_P2, name="弹幕样片（弹幕）"):
        return self.queue.enqueue(
            url=url, name=name, directory=str(self.temp),
            height=None, operation="download_danmaku",
        )

    def test_danmaku_task_persists_operation_and_canonical_part_url(self):
        task = self.enqueue()
        self.assertIsNotNone(task)
        self.assertEqual(task["operation"], "download_danmaku")
        self.assertIsNone(task["height"])
        self.assertEqual(task["url"], BV_URL_P2)
        self.assertIn("弹幕", task["name"])
        self.queue.start_next()
        self.assertEqual(self.job.starts, [{
            "operation": "download_danmaku", "url": BV_URL_P2,
            "directory": str(self.temp), "height": None, "context_url": None,
            "subtitle_track": None,
        }])
        saved = self.temp / "弹幕样片.P2.弹幕.xml"
        saved.write_bytes(XML_ONE)
        self.queue.finished({"kind": "result", "path": str(saved)})
        current = self.queue.tasks[task["id"]]
        self.assertEqual(current["status"], "completed")
        self.assertEqual(current["filePath"], str(saved))
        self.assertEqual(self.persisted()[0]["url"], BV_URL_P2)
        self.assertEqual(self.persisted()[0]["operation"], "download_danmaku")

    def test_unknown_danmaku_operation_is_never_written(self):
        task = self.queue.enqueue(
            url=BV_URL_P2, name="x", directory=str(self.temp),
            height=None, operation="download_danmaku_v2",
        )
        self.assertIsNone(task)
        self.assertEqual(self.persisted(), [])

    def test_progress_cancel_failed_retry_and_completion_keep_the_operation(self):
        task = self.enqueue()
        self.queue.start_next()
        self.queue.progress("正在下载弹幕…", 40)
        self.assertEqual(self.queue.tasks[task["id"]]["percent"], 40)
        self.queue.cancel(task["id"])
        self.assertEqual(self.job.cancels, 1)
        self.queue.finished({"kind": "cancelled"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(self.queue.tasks[task["id"]]["operation"], "download_danmaku")

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["operation"], "download_danmaku")
        self.assertEqual(self.job.starts[1]["url"], BV_URL_P2)
        self.queue.finished({"kind": "error", "text": "弹幕下载失败"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[2]["url"], BV_URL_P2)
        saved = self.temp / "弹幕样片.P2.弹幕.xml"
        saved.write_bytes(XML_ONE)
        self.queue.finished({"kind": "result", "path": str(saved)})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "completed")
        self.assertEqual(self.persisted()[0]["operation"], "download_danmaku")

    def test_restart_preserves_operation_file_and_original_part_link(self):
        task = self.enqueue()
        self.queue.start_next()
        saved = self.temp / "弹幕样片.P2.弹幕.xml"
        saved.write_bytes(XML_ONE)
        self.queue.finished({"kind": "result", "path": str(saved)})
        self.close()

        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        reopened = self.queue.tasks[task["id"]]
        self.assertEqual(reopened["operation"], "download_danmaku")
        self.assertEqual(reopened["status"], "completed")
        self.assertEqual(reopened["filePath"], str(saved))
        self.assertEqual(reopened["url"], BV_URL_P2)

    def test_interrupted_task_restarts_paused_with_its_part_link(self):
        task = self.enqueue()
        self.queue.start_next()
        self.close()
        persisted = self.persisted()[0]
        self.assertEqual(persisted["status"], "paused")
        self.assertEqual(persisted["operation"], "download_danmaku")
        self.assertEqual(persisted["url"], BV_URL_P2)
        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(self.queue.tasks[task["id"]]["url"], BV_URL_P2)

    def test_legacy_records_are_not_rewritten(self):
        old = [
            {"id": "old-queued", "provider": "video", "name": "a.mp4", "status": "queued",
             "url": "https://video.example.test/a", "saveDir": str(self.temp), "percent": 0},
            {"id": "old-audio", "provider": "video", "name": "b.mp3", "status": "completed",
             "url": "https://video.example.test/b", "saveDir": str(self.temp),
             "percent": 100, "operation": "download_audio"},
        ]
        (self.temp / "video-tasks.json").write_text(
            json.dumps({"tasks": old}, ensure_ascii=False), encoding="utf-8"
        )
        self.close()
        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        self.assertNotIn("download_danmaku", json.dumps(self.queue.tasks, ensure_ascii=False))
        self.assertEqual(self.queue.tasks["old-audio"]["operation"], "download_audio")
        self.assertEqual(self.queue.tasks["old-queued"]["status"], "paused")

    def test_video_audio_cover_and_subtitle_records_keep_original_shape(self):
        video = self.queue.enqueue(url=BV_URL_P2, name="视频", directory=str(self.temp), height=720)
        self.assertIsNone(video.get("operation"))
        self.queue.start_next()
        self.assertEqual(self.job.starts[0]["operation"], "download")
        self.queue.finished({"kind": "error", "text": "停止"})

        audio = self.queue.enqueue(url=BV_URL_P2, name="音频", directory=str(self.temp),
                                   height=None, operation="download_audio")
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["operation"], "download_audio")
        self.assertNotIn("download_danmaku", json.dumps(audio))
        self.queue.finished({"kind": "error", "text": "停止"})

        cover = self.queue.enqueue(url=BV_URL_P2, name="封面", directory=str(self.temp),
                                   height=None, operation="download_cover")
        self.queue.start_next()
        self.assertEqual(self.job.starts[2]["operation"], "download_cover")
        self.queue.finished({"kind": "error", "text": "停止"})

        subtitle = self.queue.enqueue(url=BV_URL_P2, name="字幕", directory=str(self.temp),
                                      height=None, operation="download_subtitle",
                                      subtitle_track={"language": "zh-Hans", "kind": "manual"})
        self.assertIsNotNone(subtitle)
        self.queue.start_next()
        self.assertEqual(self.job.starts[3]["operation"], "download_subtitle")
        self.queue.finished({"kind": "error", "text": "停止"})


# ---------------------------------------------------------------------------
# UI: B站 single-video only, canonical part, no leak into other flows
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


def add_ready_entry(page, url, *, title="弹幕样片", heights=(1080, 720), mode="single",
                    parts=None, enqueue_url=""):
    candidate = LinkCandidate(line=1, source="video", url=url)
    entry = {
        "candidate": candidate, "issue": None, "status": "ready", "title": title,
        "heights": list(heights), "history_id": None, "canonical_url": "", "message": "",
        "row": None, "parts": list(parts or []), "checked_pages": set(), "mode": mode,
        "enqueue_url": enqueue_url, "part_states": {}, "collection": [], "checked_indexes": set(),
        "entry_states": {}, "via_web": False, "subtitle_tracks": [],
    }
    row = QTreeWidgetItem(["1", "视频", url, ""])
    row.setData(0, USER_ROLE, len(page.entries))
    entry["row"] = row
    page.items.addTopLevelItem(row)
    page.entries.append(entry)
    return entry


class DanmakuUiTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("dm80-ui-")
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

    def danmaku_index(self):
        index = self.combo.findData("danmaku")
        self.assertNotEqual(index, -1, "videoOutputModeCombo needs a danmaku value")
        return index

    def test_combo_keeps_old_four_items_and_adds_bilibili_only_danmaku(self):
        self.assertIsNotNone(self.combo)
        labels = [self.combo.itemText(i) for i in range(self.combo.count())]
        data = [self.combo.itemData(i) for i in range(self.combo.count())]
        self.assertEqual(labels[:4], ["视频", "仅音频（MP3）", "仅封面", "仅字幕"])
        self.assertEqual(data[:4], ["video", "audio", "cover", "subtitle"])
        self.assertIn("danmaku", data)
        self.assertEqual(labels[data.index("danmaku")], "仅弹幕")
        self.assertEqual(self.combo.currentData(), "video")

        entry = add_ready_entry(self.page, BV_URL_P2, enqueue_url=BV_URL_P2)
        self.select(entry)
        self.assertEqual(self.combo.currentData(), "video")
        index = self.danmaku_index()
        self.assertTrue(self.combo.itemData(index) == "danmaku")
        self.assertFalse(self.combo.isHidden())

    def test_danmaku_option_enqueues_the_canonical_part_url(self):
        entry = add_ready_entry(self.page, BV_URL_P2, enqueue_url=BV_URL_P2)
        entry["history_id"] = "history-80"
        entry["canonical_url"] = BV_URL_P2
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(1080))
        self.combo.setCurrentIndex(self.danmaku_index())
        if _APP is not None:
            _APP.processEvents()
        self.add()
        self.assertEqual(len(self.video.calls), 1)
        call = self.video.calls[0]
        self.assertEqual(call["operation"], "download_danmaku")
        self.assertIsNone(call["height"], "danmaku mode ignores the chosen quality")
        self.assertEqual(call["url"], BV_URL_P2)
        self.assertIn("弹幕", call["name"])
        self.assertEqual(self.history.binds, [("history-80", "task-1")])
        self.assertEqual(entry["status"], "queued")

    def test_switching_and_clearing_entries_reset_to_video(self):
        first = add_ready_entry(self.page, BV_URL_P1, enqueue_url=BV_URL_P1)
        second = add_ready_entry(self.page, BV_URL_P2, enqueue_url=BV_URL_P2)
        self.select(first)
        self.combo.setCurrentIndex(self.danmaku_index())
        if _APP is not None:
            _APP.processEvents()
        self.select(second)
        self.assertEqual(self.combo.currentData(), "video")
        self.page.clear()
        third = add_ready_entry(self.page, BV_URL_P2, enqueue_url=BV_URL_P2)
        self.select(third)
        self.assertEqual(self.combo.currentData(), "video")

    def test_default_video_audio_cover_and_subtitle_routes_are_unchanged(self):
        entry = add_ready_entry(self.page, BV_URL_P2, enqueue_url=BV_URL_P2,
                                title="普通样片")
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(720))
        self.add()
        first = self.video.calls[0]
        self.assertNotEqual(first.get("operation"), "download_danmaku")
        self.assertEqual(first["height"], 720)
        self.assertNotIn("弹幕", first["name"])

        for data, operation, marker in (("audio", "download_audio", "MP3"),
                                        ("cover", "download_cover", "封面")):
            new_entry = add_ready_entry(self.page, BV_URL_P2, enqueue_url=BV_URL_P2)
            self.select(new_entry)
            self.combo.setCurrentIndex(self.combo.findData(data))
            self.add()
            call = self.video.calls[-1]
            self.assertEqual(call["operation"], operation)
            self.assertIsNone(call["height"])
            self.assertIn(marker, call["name"])

    def test_multi_part_collection_gallery_and_other_sites_hide_danmaku(self):
        parts = [
            {"page": 1, "title": "上", "url": f"https://www.bilibili.com/video/{BV_ID}/?p=1"},
            {"page": 2, "title": "下", "url": f"https://www.bilibili.com/video/{BV_ID}/?p=2"},
        ]
        entry = add_ready_entry(self.page, BV_URL_P2, parts=parts)
        entry["checked_pages"] = {1, 2}
        self.select(entry)
        index = self.combo.findData("danmaku")
        self.assertTrue(index == -1 or not self.combo.isItemEnabled(index))
        self.combo.setCurrentIndex(index if index >= 0 else self.combo.currentIndex())
        self.add()
        self.assertEqual(len(self.video.calls), 2, self.video.calls)
        for call in self.video.calls:
            self.assertNotEqual(call.get("operation"), "download_danmaku")

        for mode in ("collection", "space", "favorites", "playlist", "web",
                     "gallery", "kuaishou", "x", "instagram", "xiaohongshu"):
            with self.subTest(mode=mode):
                self.page.clear()
                special = add_ready_entry(self.page, BV_URL_P2, mode=mode)
                self.select(special)
                self.assertTrue(self.combo.isHidden())

    def test_non_bilibili_single_video_cannot_enqueue_danmaku(self):
        entry = add_ready_entry(
            self.page, "https://www.youtube.com/watch?v=dm80yt",
            enqueue_url="https://www.youtube.com/watch?v=dm80yt",
        )
        self.select(entry)
        index = self.combo.findData("danmaku")
        self.assertTrue(index == -1 or not self.combo.isItemEnabled(index),
                        "danmaku must be unavailable for non-B站 entries")
        self.add()
        self.assertEqual(len(self.video.calls), 1)
        self.assertNotEqual(self.video.calls[0].get("operation"), "download_danmaku")


class TestDanmakuAssDtdGuard(unittest.TestCase):
    def test_danmaku_ass_rejects_doctype_and_entity(self):
        from link_downloader import danmaku_ass
        from link_downloader.product_check import OutputError

        samples = (
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><i><d p="1,1,25,16777215">&xxe;</d></i>',
            '<!doctype i><i><d p="1,1,25,16777215">hi</d></i>',
            '<i><!ENTITY a "b"><d p="1,1,25,16777215">hi</d></i>',
        )
        with tempfile.TemporaryDirectory(prefix="luma-dm-dtd-") as td:
            for idx, body in enumerate(samples):
                xml_path = Path(td) / f"bad-{idx}.xml"
                xml_path.write_text(body, encoding="utf-8")
                with self.assertRaises(OutputError):
                    danmaku_ass.convert(xml_path, 100)

    def test_danmaku_ass_accepts_normal_xml(self):
        from link_downloader import danmaku_ass

        xml = '<?xml version="1.0" encoding="UTF-8"?><i><d p="1.5,1,25,16777215">你好世界</d></i>'
        with tempfile.TemporaryDirectory(prefix="luma-dm-ok-") as td:
            xml_path = Path(td) / "ok.xml"
            xml_path.write_text(xml, encoding="utf-8")
            out = danmaku_ass.convert(xml_path, 100)
            self.assertEqual(out, "ok.ass")
            self.assertIn("你好世界", (Path(td) / out).read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
