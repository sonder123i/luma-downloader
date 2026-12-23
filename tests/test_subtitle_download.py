"""Task #79: offline acceptance for single-video subtitle selection and download.

Every byte in this module is produced on this machine.  The production worker
is driven with a substitute yt-dlp metadata seam, the selected subtitle format
is fetched once over a real loopback HTTPS fixture through the production
public transport, and the queue / UI / IPC layers are driven with fakes.  No
account, real site request, user data, VM, lock-file or packaging step is
touched.  Child processes decode their output with an explicit UTF-8 encoding
so Chinese frames stay readable on Windows.

The locked reference ``.tmp/dr-src/.../app/core.py`` was read first: parse time
sets ``writesubtitles=True`` only to obtain the track *list* (lines 892/1560),
manual tracks live in ``subtitles`` and machine tracks in ``automatic_captions``
(``pick_subtitles`` around line 821), and subtitle-only download uses
``skip_download=True`` with ``subtitlesformat='srt/best'`` (line 1604).  This
module checks the same semantics through the public surfaces only: it never
imports an implementation-internal helper whose name is not part of the task
contract.  Inline SRT uses the locked yt-dlp shape: ``sub_info['data']`` is a
UTF-8 string written verbatim (yt_dlp ``YoutubeDL.py`` around line 4473).
"""

from __future__ import annotations

import http.server
import io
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
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QTreeWidgetItem  # noqa: E402
from yt_dlp.utils import DownloadError  # noqa: E402

from link_downloader import (  # noqa: E402
    download_job as download_job_module,
    link_page as link_page_module,
    video_queue as video_queue_module,
    web_media,
    worker,
)
from link_downloader.download_job import DownloadJob, publish_video  # noqa: E402
from link_downloader.link_input import LinkCandidate  # noqa: E402
from link_downloader.link_page import USER_ROLE, LinkPage  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_ENGINE_NAME = "SingleVideoDL"
ACCEPT = ROOT / ".tmp" / "subtitle-79-acceptance"
CERT = ACCEPT / "fixture-cert.pem"
KEY = ACCEPT / "fixture-key.pem"

SUB_VIDEO_URL = "https://www.bilibili.com/video/BV1Sub79/?p=1"
SUB_SOURCE_URL = "http://www.bilibili.com/video/BV1Sub79/?p=1"
PAGE_HOST = "subtitle.test"
OTHER_HOST = "subtitle-other.test"
SUB_HOSTS = (PAGE_HOST, OTHER_HOST)

SRT_ZH = (
    "1\n00:00:00,000 --> 00:00:02,000\n第一行字幕\n\n"
    "2\n00:00:02,000 --> 00:00:04,000\n第二行字幕\n"
)
VTT_ZH = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n第一行字幕\n"
SRT_EN = "1\n00:00:00,000 --> 00:00:02,000\nhello subtitle\n"
BOM_SRT = "\ufeff" + SRT_ZH
HTML_FAKE = "<html><body>this is not a subtitle</body></html>"
EMPTY_FAKE = ""

TRACK_ZH = {"language": "zh-Hans", "kind": "manual"}
TRACK_ZH_AUTO = {"language": "zh-Hans", "kind": "automatic"}
TRACK_EN = {"language": "en", "kind": "manual"}

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadSubtitle79Test")


def _scratch(prefix):
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=str(path)))


def sub_url(host=PAGE_HOST, path="/sub/zh.srt", query=""):
    return f"https://{host}{path}{query}"


def fmt(ext, *, url=None, data=None, name=None):
    """One yt-dlp subtitle format entry (url for remote, data for inline)."""
    entry = {"ext": ext}
    if url is not None:
        entry["url"] = url
    if data is not None:
        entry["data"] = data
    if name is not None:
        entry["name"] = name
    return entry


def info_with(*, manual=None, automatic=None, title="字幕样片", video_id="s79",
              playlist=False, **extra):
    """Build an extract_info result carrying only the metadata a worker sees."""
    info = {"id": video_id, "title": title,
            "formats": [{"format_id": "v", "height": 720, "vcodec": "h264"}]}
    if manual is not None:
        info["subtitles"] = manual
    if automatic is not None:
        info["automatic_captions"] = automatic
    if playlist:
        info.update(_type="playlist", entries=[{"id": "one"}])
    info.update(extra)
    return info


# ---------------------------------------------------------------------------
# Real loopback HTTPS fixture (signed locally, no system trust-store change)
# ---------------------------------------------------------------------------


def _ensure_certificate():
    if CERT.is_file() and KEY.is_file():
        return
    ACCEPT.mkdir(parents=True, exist_ok=True)
    openssl = shutil.which("openssl")
    if not openssl:
        raise unittest.SkipTest("openssl is required for the loopback HTTPS fixture")
    names = [f"DNS:{name}" for name in SUB_HOSTS]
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
    def __init__(self, *, body=b"", content_type="text/plain", status=200,
                 location=None, declared_length=None, omit_length=False,
                 header_override=None):
        self.body = body
        self.content_type = content_type
        self.status = status
        self.location = location
        self.declared_length = declared_length
        self.omit_length = omit_length
        self.header_override = header_override or {}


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
        })
        route = fixture.routes.get(parsed.path)
        if route is None:
            self._reply(404, b"", "text/plain", None, 0, False, {})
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


class SubtitleServer:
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
# Child-process worker: substitute metadata + real public transport
# ---------------------------------------------------------------------------


_RUNNER = r"""
import ipaddress
import json
import os
import socket

import link_downloader.web_media as wm
import link_downloader.worker as wk

SEED_IP = "93.184.216.34"
mapping = json.loads(os.environ.get("SUB_TEST_MAP", "{}"))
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
info = json.loads(os.environ.get("SUB_TEST_INFO", "{}"))
calls_path = os.environ.get("SUB_TEST_CALLS", "")
limits = json.loads(os.environ.get("SUB_TEST_LIMITS", "{}"))
try:
    import link_downloader.subtitle_download as sd
except ImportError:
    sd = None
for _name, _value in limits.items():
    if sd is not None and hasattr(sd, _name):
        setattr(sd, _name, int(_value))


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
        error = os.environ.get("SUB_TEST_EXTRACT_ERROR")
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


class SubtitleHttpsWorkerTest(unittest.TestCase):
    """Real TLS bytes through the production worker and public transport."""

    def setUp(self):
        self.server = SubtitleServer()
        self.addCleanup(self.server.close)
        self.temp = _scratch("sub79-worker-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.run_count = 0

    def route(self, path, **fields):
        self.server.routes[path] = Route(**fields)

    def run_worker(self, info, *, track=TRACK_ZH, url=SUB_VIDEO_URL,
                   limits=None, extract_error=None, mapping=None, timeout=90):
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
        env["SUB_TEST_MAP"] = json.dumps(mapping or {h: self.server.port for h in SUB_HOSTS})
        env["SUB_TEST_INFO"] = json.dumps(info, ensure_ascii=False)
        env["SUB_TEST_CALLS"] = str(calls_path)
        if limits:
            env["SUB_TEST_LIMITS"] = json.dumps(limits)
        if extract_error:
            env["SUB_TEST_EXTRACT_ERROR"] = extract_error
        request = {
            "operation": "download_subtitle", "url": url,
            "stage": str(stage), "height": None, "subtitle_track": track,
        }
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
        self.assertIn("ready", kinds, (frames, completed.stderr.decode("utf-8", "replace")))
        self.assertEqual(len(outcomes), 1, (frames, completed.stderr.decode("utf-8", "replace")))
        return outcomes[0], stage, frames, calls, completed

    def assert_no_signature_leak(self, frames):
        text = json.dumps(frames, ensure_ascii=False).lower()
        for needle in ("x-signature", "sig-primary", "sig-secret", "subtitle.test",
                       "subtitle-other.test", "第一行字幕", "hello subtitle"):
            self.assertNotIn(needle, text, text)

    # -- selected format: one request, same origin, no cookies -----------

    def test_selected_srt_is_requested_once_without_cookie_or_auth(self):
        self.route("/sub/good.srt", body=SRT_ZH.encode("utf-8"),
                   content_type="application/x-subrip")
        info = info_with(manual={"zh-Hans": [
            fmt("vtt", url=sub_url(path="/sub/alt.vtt", query="?x-signature=sig-primary")),
            fmt("srt", url=sub_url(path="/sub/good.srt", query="?x-signature=sig-primary")),
        ]})
        outcome, stage, frames, calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertIn("字幕", outcome["filename"])
        self.assertIn("zh", outcome["filename"].lower())
        saved = stage / outcome["filename"]
        self.assertEqual(saved.read_bytes(), SRT_ZH.encode("utf-8"))
        self.assertIn("人工", outcome["filename"])

        extracts = [c for c in calls if c["kind"] == "extract"]
        self.assertEqual(len(extracts), 1, calls)
        self.assertFalse(extracts[0]["download"])
        self.assertEqual(extracts[0]["url"], SUB_VIDEO_URL)
        self.assertEqual([i["path"] for i in self.server.requests], ["/sub/good.srt"],
                         self.server.requests)
        self.assertEqual(self.server.requests[0]["query"], "x-signature=sig-primary")
        self.assertIsNone(self.server.requests[0]["cookie"])
        self.assertIsNone(self.server.requests[0]["authorization"])
        self.assertEqual(len(list(stage.iterdir())), 1, list(stage.iterdir()))
        self.assert_no_signature_leak(frames)

    def test_automatic_track_is_selected_without_falling_back_to_manual(self):
        self.route("/sub/auto.srt", body=SRT_ZH.encode("utf-8"),
                   content_type="application/x-subrip")
        info = info_with(
            manual={"zh-Hans": [fmt("srt", url=sub_url(path="/sub/manual.srt"))]},
            automatic={"zh-Hans": [fmt("srt", url=sub_url(path="/sub/auto.srt"))]},
        )
        outcome, stage, frames, calls, _completed = self.run_worker(
            info, track=TRACK_ZH_AUTO
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertIn("自动", outcome["filename"])
        self.assertEqual([i["path"] for i in self.server.requests], ["/sub/auto.srt"],
                         self.server.requests)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), SRT_ZH.encode("utf-8"))
        self.assert_no_signature_leak(frames)

    def test_vtt_only_track_keeps_vtt_extension(self):
        self.route("/sub/only.vtt", body=VTT_ZH.encode("utf-8"), content_type="text/vtt")
        info = info_with(manual={"en": [fmt("vtt", url=sub_url(path="/sub/only.vtt"))]})
        outcome, stage, _frames, _calls, _completed = self.run_worker(info, track=TRACK_EN)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertTrue(outcome["filename"].endswith(".vtt"), outcome["filename"])
        self.assertEqual((stage / outcome["filename"]).read_bytes(), VTT_ZH.encode("utf-8"))

    def test_http_source_keeps_the_anonymous_session_boundary(self):
        self.route("/sub/boundary.srt", body=SRT_ZH.encode("utf-8"))
        info = info_with(manual={"zh-Hans": [
            fmt("srt", url=sub_url(path="/sub/boundary.srt"))
        ]})
        outcome, _stage, _frames, calls, _completed = self.run_worker(
            info, url=SUB_SOURCE_URL
        )
        self.assertEqual(outcome["kind"], "result", outcome)
        extracts = [c for c in calls if c["kind"] == "extract"]
        self.assertEqual(len(extracts), 1, calls)
        self.assertTrue(extracts[0]["url"].startswith("https://"))
        for kind in ("bili_session", "youtube_session"):
            session = [c for c in calls if c["kind"] == kind]
            self.assertEqual(len(session), 1, calls)
            self.assertEqual(session[0]["url"], SUB_SOURCE_URL)

    # -- redirect / status / size / encoding -----------------------------

    def test_same_origin_redirect_is_followed_once(self):
        self.route("/sub/start.srt", status=302,
                   location=sub_url(path="/sub/end.srt", query="?x-signature=sig-secret"))
        self.route("/sub/end.srt", body=SRT_ZH.encode("utf-8"))
        info = info_with(manual={"zh-Hans": [fmt("srt", url=sub_url(path="/sub/start.srt"))]})
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "result", outcome)
        self.assertEqual([i["path"] for i in self.server.requests],
                         ["/sub/start.srt", "/sub/end.srt"], self.server.requests)
        self.assertEqual((stage / outcome["filename"]).read_bytes(), SRT_ZH.encode("utf-8"))
        self.assert_no_signature_leak(frames)

    def test_pseudo_subtitle_from_first_candidate_never_requests_the_second(self):
        # Two remote candidates of the same track: the chosen one has a valid
        # HTTPS address but serves pseudo-subtitle text.  The task fails; it
        # must not try the other URL or leave a published file behind.
        self.route("/sub/first.srt", body=HTML_FAKE.encode("utf-8"),
                   content_type="text/plain")
        self.route("/sub/second.srt", body=SRT_ZH.encode("utf-8"),
                   content_type="application/x-subrip")
        info = info_with(manual={"zh-Hans": [
            fmt("srt", url=sub_url(path="/sub/first.srt", query="?x-signature=sig-primary")),
            fmt("srt", url=sub_url(path="/sub/second.srt")),
        ]})
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(any(word in outcome["text"]
                            for word in ("格式", "结构", "无效")), outcome)
        self.assertEqual([i["path"] for i in self.server.requests], ["/sub/first.srt"],
                         self.server.requests)
        self.assertEqual(list(stage.iterdir()), [], stage)
        self.assert_no_signature_leak(frames)

    def test_cross_origin_redirect_is_rejected_without_a_second_request(self):
        self.route("/sub/start.srt", status=302,
                   location=f"https://{OTHER_HOST}/sub/end.srt")
        self.route("/sub/end.srt", body=SRT_ZH.encode("utf-8"))
        info = info_with(manual={"zh-Hans": [fmt("srt", url=sub_url(path="/sub/start.srt"))]})
        outcome, stage, frames, _calls, _completed = self.run_worker(info)
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("跳转", outcome["text"])
        self.assertEqual(len(self.server.requests), 1, self.server.requests)
        self.assertEqual(list(stage.iterdir()), [])
        self.assert_no_signature_leak(frames)

    def test_non_public_and_http_addresses_are_refused_before_a_request(self):
        for bad in ("https://127.0.0.1/sub/local.srt",
                    "http://subtitle.test/sub/plain.srt",
                    "https://subtitle.test:8443/sub/port.srt"):
            with self.subTest(bad=bad):
                self.server.requests.clear()
                info = info_with(manual={"zh-Hans": [fmt("srt", url=bad)]})
                outcome, stage, frames, _calls, _completed = self.run_worker(info)
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertEqual(self.server.requests, [], self.server.requests)
                self.assertEqual(list(stage.iterdir()), [])
                self.assert_no_signature_leak(frames)

    def test_bad_status_empty_oversize_and_invalid_utf8_have_fixed_errors(self):
        cases = [
            ("/sub/500.srt", {"status": 500, "body": b"x"}, ("异常", "状态")),
            ("/sub/empty.srt", {"body": b"", "declared_length": 0}, ("为空", "空")),
            ("/sub/huge.srt", {"body": SRT_ZH.encode("utf-8"),
                               "declared_length": 4 * 1024 * 1024 + 1}, ("4 MiB", "4MiB", "过大")),
            ("/sub/badutf.srt", {"body": b"\xff\xfe\x80not utf8"}, ("编码", "UTF", "格式")),
            ("/sub/html.srt", {"body": HTML_FAKE.encode("utf-8")}, ("格式", "结构", "无效")),
        ]
        for path, fields, needle in cases:
            with self.subTest(path=path):
                self.server.requests.clear()
                self.route(path, **fields)
                info = info_with(manual={"zh-Hans": [fmt("srt", url=sub_url(path=path))]})
                outcome, stage, frames, _calls, _completed = self.run_worker(info)
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(any(word in outcome["text"] for word in needle), outcome)
                self.assertEqual(list(stage.iterdir()), [], stage)
                self.assert_no_signature_leak(frames)


# ---------------------------------------------------------------------------
# In-process worker seam: track matching, inline data, structure, sessions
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
        scenario = FakeEngine.scenario
        if scenario.get("mode") == "extract_error":
            raise DownloadError(scenario.get("error", "ERROR: unsupported url"))
        return scenario.get("info", info_with())


class WorkerSubtitleSeamTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("sub79-seam-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.stage = self.temp / "stage"
        self.stage.mkdir()
        FakeEngine.calls = []
        FakeEngine.scenario = {}

    def run_worker(self, *, track=TRACK_ZH, url=SUB_VIDEO_URL, operation="download_subtitle"):
        request = {
            "operation": operation, "url": url,
            "stage": str(self.stage), "height": None, "subtitle_track": track,
        }
        stdout = io.StringIO()
        with mock.patch.object(worker, _ENGINE_NAME, FakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session") as bili, \
                mock.patch.object(worker.youtube_login, "attach_session") as youtube, \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps(request, ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        frames = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        return frames, bili, youtube

    def test_refreshes_metadata_with_download_false_and_keeps_sessions(self):
        FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [
            fmt("srt", data=SRT_ZH)
        ]})}
        frames, bili, youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertIn("字幕", frames[-1]["filename"])
        self.assertEqual(len(FakeEngine.calls), 1, FakeEngine.calls)
        self.assertFalse(FakeEngine.calls[0]["download"])
        bili.assert_called_once()
        youtube.assert_called_once()
        self.assertEqual(bili.call_args.args[1], SUB_VIDEO_URL)
        self.assertEqual(youtube.call_args.args[1], SUB_VIDEO_URL)
        options = FakeEngine.calls[0]["params"]
        self.assertNotIn("format", options)
        self.assertNotIn("paths", options)
        self.assertNotIn("postprocessors", options, "no burn-in or embedding")
        self.assertTrue(options["noplaylist"])

    def test_inline_srt_data_is_saved_without_any_network_fetch(self):
        inline = fmt("srt", data=SRT_ZH, name="中文")
        FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [inline]})}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        saved = self.stage / frames[-1]["filename"]
        self.assertEqual(saved.read_bytes(), SRT_ZH.encode("utf-8"))
        self.assertEqual(len(list(self.stage.iterdir())), 1)
        options = FakeEngine.calls[0]["params"]
        self.assertNotIn("format", options)

    def test_inline_bom_is_accepted_and_srt_beats_vtt_for_the_same_track(self):
        entries = [
            fmt("vtt", data=VTT_ZH),
            fmt("srt", data=BOM_SRT),
        ]
        FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": entries})}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        filename = frames[-1]["filename"]
        self.assertTrue(filename.endswith(".srt"), filename)
        saved = self.stage / filename
        self.assertEqual(saved.read_bytes(), SRT_ZH.encode("utf-8"),
                         "the BOM must be stripped before saving plain UTF-8")

    def test_same_language_manual_is_never_replaced_by_automatic(self):
        # Requesting manual picks the manual list even when an automatic list
        # for the same language also exists; the two kinds are distinct.
        FakeEngine.scenario = {"info": info_with(
            manual={"zh-Hans": [fmt("srt", data=SRT_ZH)]},
            automatic={"zh-Hans": [fmt("srt", data=VTT_ZH)]},
        )}
        frames, _bili, _youtube = self.run_worker(track=TRACK_ZH)
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertEqual((self.stage / frames[-1]["filename"]).read_text(encoding="utf-8"),
                         SRT_ZH)

    def test_bad_srt_format_falls_back_to_valid_webvtt_on_the_same_track(self):
        # SRT is preferred for one track, but an SRT entry with neither inline
        # data nor a requestable HTTPS address is unusable; the valid WebVTT
        # entry of the same language and source must be selected instead.
        bad_srt_variants = [
            fmt("srt", url="http://subtitle.test/sub/insecure.srt"),
            fmt("srt"),
        ]
        for bad in bad_srt_variants:
            with self.subTest(bad=bad):
                for path in list(self.stage.iterdir()):
                    path.unlink()
                FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [
                    bad, fmt("vtt", data=VTT_ZH),
                ]})}
                frames, _bili, _youtube = self.run_worker()
                self.assertEqual(frames[-1]["kind"], "result", frames)
                filename = frames[-1]["filename"]
                self.assertTrue(filename.endswith(".vtt"), filename)
                self.assertEqual((self.stage / filename).read_text(encoding="utf-8"), VTT_ZH)

    def test_missing_track_fails_explicitly_without_cross_kind_fallback(self):
        cases = [
            (TRACK_ZH, info_with(automatic={"zh-Hans": [fmt("srt", data=SRT_ZH)]})),
            (TRACK_ZH_AUTO, info_with(manual={"zh-Hans": [fmt("srt", data=SRT_ZH)]})),
            (TRACK_ZH, info_with(manual={"en": [fmt("srt", data=SRT_EN)]})),
            (TRACK_ZH, info_with()),
        ]
        for track, info in cases:
            with self.subTest(track=track, info=info):
                for path in list(self.stage.iterdir()):
                    path.unlink()
                FakeEngine.scenario = {"info": info}
                frames, _bili, _youtube = self.run_worker(track=track)
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertTrue(any(word in frames[-1]["text"] for word in ("字幕", "轨道", "语言")),
                                frames[-1]["text"])
                self.assertEqual(list(self.stage.iterdir()), [])

    def test_empty_fake_and_oversize_inline_text_are_rejected(self):
        cases = [
            (fmt("srt", data=EMPTY_FAKE), ("为空", "空")),
            (fmt("srt", data=HTML_FAKE), ("格式", "结构", "无效")),
            (fmt("srt", data="not a subtitle at all"), ("格式", "结构", "无效")),
            (fmt("srt", data="1\n00:00:00,000 --> 00:00:01,000\n"), ("格式", "结构", "无效")),
        ]
        for entry, needles in cases:
            with self.subTest(entry=entry):
                for path in list(self.stage.iterdir()):
                    path.unlink()
                FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [entry]})}
                frames, _bili, _youtube = self.run_worker()
                self.assertEqual(frames[-1]["kind"], "error", frames)
                self.assertTrue(any(word in frames[-1]["text"] for word in needles),
                                frames[-1]["text"])
                self.assertEqual(list(self.stage.iterdir()), [])

    def test_inline_limit_is_enforced(self):
        huge = fmt("srt", data="1\n00:00:00,000 --> 00:00:01,000\n" + "字" * (4 * 1024 * 1024))
        FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [huge]})}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertTrue(any(word in frames[-1]["text"]
                            for word in ("4 MiB", "4MiB", "过大")), frames[-1]["text"])
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_unique_track_and_vtt_inline_are_accepted(self):
        FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [fmt("vtt", data=VTT_ZH)]})}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "result", frames)
        self.assertTrue(frames[-1]["filename"].endswith(".vtt"))
        self.assertEqual((self.stage / frames[-1]["filename"]).read_text(encoding="utf-8"),
                         VTT_ZH)

    def test_playlist_and_extract_failure_have_fixed_messages(self):
        FakeEngine.scenario = {"info": info_with(playlist=True)}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertIn("多个视频", frames[-1]["text"])
        self.assertEqual(list(self.stage.iterdir()), [])

        for path in list(self.stage.iterdir()):
            path.unlink()
        FakeEngine.scenario = {"mode": "extract_error", "error": "ERROR: unsupported url"}
        frames, _bili, _youtube = self.run_worker()
        self.assertEqual(frames[-1]["kind"], "error", frames)
        self.assertIn("字幕", frames[-1]["text"])
        self.assertNotIn("unsupported url", frames[-1]["text"])

    def test_progress_frames_and_no_url_leak(self):
        FakeEngine.scenario = {"info": info_with(manual={"zh-Hans": [
            fmt("srt", data=SRT_ZH)
        ]})}
        frames, _bili, _youtube = self.run_worker()
        kinds = [frame["kind"] for frame in frames]
        self.assertIn("progress", kinds, frames)
        self.assertEqual(kinds[-1], "result", frames)
        text = json.dumps(frames, ensure_ascii=False).lower()
        self.assertNotIn("sv/中文", text)


# ---------------------------------------------------------------------------
# inspect result: safe metadata only
# ---------------------------------------------------------------------------


class InspectSubtitleTest(unittest.TestCase):
    def run_inspect(self, info):
        stdout = io.StringIO()
        with mock.patch.object(worker, _ENGINE_NAME, FakeEngine), \
                mock.patch.object(worker.bilibili_login, "attach_session"), \
                mock.patch.object(worker.youtube_login, "attach_session"), \
                mock.patch.object(sys, "stdin", _Stdin(
                    json.dumps({"operation": "inspect", "url": SUB_VIDEO_URL},
                               ensure_ascii=False).encode("utf-8")
                )):
            with redirect_stdout(stdout):
                worker.main()
        return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]

    def test_inspect_keeps_title_heights_and_safe_track_metadata(self):
        secret_url = sub_url(path="/sub/private.srt", query="?x-signature=very-secret")
        info = info_with(
            title="字幕标题",
            manual={"zh-Hans": [fmt("srt", url=secret_url, name="中文")],
                    "en": [fmt("srt", url=secret_url, name="English")]},
            automatic={"zh-Hans": [fmt("srt", url=secret_url, name="中文自动")]},
        )
        FakeEngine.scenario = {"info": info}
        frames = self.run_inspect(info)
        result = frames[-1]
        self.assertEqual(result["kind"], "result", frames)
        self.assertEqual(result["title"], "字幕标题")
        self.assertEqual(result["heights"], [720])
        tracks = result.get("subtitle_tracks")
        self.assertIsInstance(tracks, list)
        self.assertEqual(len(tracks), 3, tracks)
        for track in tracks:
            self.assertEqual(set(track), {"language", "kind", "title"}, track)
            self.assertIn(track["kind"], {"manual", "automatic"})
        # same language: manual before automatic
        self.assertEqual(
            [(t["language"], t["kind"]) for t in tracks],
            [("zh-Hans", "manual"), ("zh-Hans", "automatic"), ("en", "manual")],
            tracks,
        )
        text = json.dumps(frames, ensure_ascii=False).lower()
        for needle in ("very-secret", "private.srt", "x-signature", "https://"):
            self.assertNotIn(needle, text, text)

    def test_inspect_excludes_languages_without_usable_srt_or_vtt(self):
        # A language whose formats are only TTML / an empty list cannot be
        # saved as UTF-8 SRT or WebVTT, so it must not be offered at all.
        info = info_with(
            manual={
                "ttml-only": [fmt("ttml", url=sub_url(path="/sub/a.ttml"))],
                "empty-list": [],
                "zh-Hans": [fmt("srt", data=SRT_ZH)],
            },
            automatic={
                "ass-only": [fmt("ass", data="Dialogue: 0")],
                "vtt-only": [fmt("vtt", data=VTT_ZH)],
            },
        )
        FakeEngine.scenario = {"info": info}
        frames = self.run_inspect(info)
        result = frames[-1]
        self.assertEqual(result["kind"], "result", frames)
        self.assertEqual(
            [(track["language"], track["kind"])
             for track in result["subtitle_tracks"]],
            [("zh-Hans", "manual"), ("vtt-only", "automatic")],
            result["subtitle_tracks"],
        )

    def test_inspect_without_subtitles_keeps_original_shape(self):
        FakeEngine.scenario = {"info": info_with(title="无字幕")}
        frames = self.run_inspect({})
        result = frames[-1]
        self.assertEqual(result["kind"], "result")
        self.assertEqual(result["title"], "无字幕")
        self.assertEqual(result["heights"], [720])
        self.assertEqual(result.get("subtitle_tracks"), [])

    def test_inspect_never_offers_danmaku_or_live_chat_as_subtitles(self):
        info = info_with(
            manual={"danmaku": [fmt("srt", data=SRT_ZH)],
                    "zh-Hans": [fmt("srt", data=SRT_ZH)]},
            automatic={"live_chat": [fmt("vtt", data=VTT_ZH)],
                       "en": [fmt("vtt", data=VTT_ZH)]},
        )
        FakeEngine.scenario = {"info": info}
        frames = self.run_inspect(info)
        result = frames[-1]
        self.assertEqual(result["kind"], "result")
        self.assertEqual(
            [(track["language"], track["kind"])
             for track in result["subtitle_tracks"]],
            [("zh-Hans", "manual"), ("en", "automatic")],
            result["subtitle_tracks"],
        )


# ---------------------------------------------------------------------------
# IPC: subtitle_track travels only for the subtitle operation
# ---------------------------------------------------------------------------


class DownloadJobSubtitleTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("sub79-ipc-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))

    def start(self, operation, track=None):
        job = DownloadJob()
        job.process = mock.Mock()
        self.addCleanup(lambda: shutil.rmtree(job.stage, ignore_errors=True)
                        if job.stage is not None else None)
        kwargs = {"directory": str(self.temp), "height": None}
        if track is not None:
            kwargs["subtitle_track"] = track
        job.start(operation, SUB_VIDEO_URL, **kwargs)
        return job

    def test_subtitle_track_is_written_into_stdin_payload(self):
        job = self.start("download_subtitle", TRACK_ZH)
        self.assertEqual(job.request["operation"], "download_subtitle")
        self.assertEqual(job.request["subtitle_track"], TRACK_ZH)
        self.assertIsNone(job.request["height"])
        self.assertIn("stage", job.request)

    def test_other_operations_never_carry_a_subtitle_track(self):
        for operation in ("download", "download_audio", "download_cover", "inspect"):
            with self.subTest(operation=operation):
                job = self.start(operation, TRACK_ZH)
                self.assertNotIn("subtitle_track", job.request)

    def test_stage_publish_preserves_language_and_kind_in_the_name(self):
        stage = self.temp / ".link-download-subtitle"
        stage.mkdir()
        name = "字幕样片.zh-Hans.人工.srt"
        (stage / name).write_bytes(SRT_ZH.encode("utf-8"))
        (stage / "source.mp4").write_bytes(b"no media download")
        published = publish_video(stage, name)
        self.assertEqual(published.name, name)
        self.assertEqual(published.read_bytes(), SRT_ZH.encode("utf-8"))
        self.assertFalse(list(stage.glob("*.srt")))
        self.assertTrue((stage / "source.mp4").is_file())

    def test_missing_stage_file_is_not_published(self):
        stage = self.temp / ".link-download-subtitle"
        stage.mkdir()
        with self.assertRaises(OSError):
            publish_video(stage, "missing.zh-Hans.人工.srt")
        self.assertEqual(list(stage.iterdir()), [])

    def test_child_process_decodes_chinese_frames_as_utf8(self):
        payload = json.dumps({
            "operation": "download_subtitle", "url": "not a link",
            "stage": str(self.temp), "height": None, "subtitle_track": TRACK_ZH,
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
# Queue: strict validation, retry / cancel / restart, legacy records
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


class SubtitleQueueTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("sub79-queue-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.job = FakeQueueJob()
        self.queue = VideoQueue(self.temp, worker=self.job)
        self.addCleanup(self.close)

    def close(self):
        queue = self.queue
        if getattr(queue, "_sub_test_closed", False):
            return
        queue._sub_test_closed = True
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

    def enqueue(self, name="字幕样片（字幕）", track=TRACK_ZH):
        return self.queue.enqueue(
            url=SUB_VIDEO_URL, name=name, directory=str(self.temp),
            height=None, operation="download_subtitle", subtitle_track=track,
        )

    def test_subtitle_task_persists_track_and_dispatches_it(self):
        task = self.enqueue()
        self.assertIsNotNone(task)
        self.assertEqual(task["operation"], "download_subtitle")
        self.assertEqual(task["subtitle_track"], TRACK_ZH)
        self.assertIsNone(task["height"])
        self.queue.start_next()
        self.assertEqual(self.job.starts, [{
            "operation": "download_subtitle", "url": SUB_VIDEO_URL,
            "directory": str(self.temp), "height": None, "context_url": None,
            "subtitle_track": TRACK_ZH,
        }])
        saved = self.temp / "字幕样片.zh-Hans.人工.srt"
        saved.write_bytes(SRT_ZH.encode("utf-8"))
        self.queue.finished({"kind": "result", "path": str(saved)})
        current = self.queue.tasks[task["id"]]
        self.assertEqual(current["status"], "completed")
        self.assertEqual(current["filePath"], str(saved))
        self.assertEqual(self.persisted()[0]["subtitle_track"], TRACK_ZH)

    def test_invalid_track_and_missing_track_are_refused(self):
        for bad in (None, {}, {"language": "zh-Hans"},
                    {"language": "zh-Hans", "kind": "machine"},
                    {"language": 42, "kind": "manual"},
                    {"language": "zh-Hans", "kind": "manual", "url": "https://secret"}):
            with self.subTest(bad=bad):
                task = self.queue.enqueue(
                    url=SUB_VIDEO_URL, name="bad", directory=str(self.temp),
                    height=None, operation="download_subtitle", subtitle_track=bad,
                )
                self.assertIsNone(task)
                self.assertIn("字幕", self.queue.error)

    def test_unknown_operation_is_never_written(self):
        task = self.queue.enqueue(
            url=SUB_VIDEO_URL, name="x", directory=str(self.temp),
            height=None, operation="download_subtitle_v2", subtitle_track=TRACK_ZH,
        )
        self.assertIsNone(task)
        self.assertEqual(self.persisted(), [])

    def test_progress_cancel_failed_retry_and_completion_keep_the_track(self):
        task = self.enqueue()
        self.queue.start_next()
        self.queue.progress("正在下载字幕…", 40)
        self.assertEqual(self.queue.tasks[task["id"]]["percent"], 40)
        self.queue.cancel(task["id"])
        self.assertEqual(self.job.cancels, 1)
        self.queue.finished({"kind": "cancelled"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(self.queue.tasks[task["id"]]["subtitle_track"], TRACK_ZH)

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["subtitle_track"], TRACK_ZH)
        self.queue.finished({"kind": "error", "text": "字幕下载失败"})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "failed")

        self.queue.retry(task["id"])
        self.queue.start_next()
        self.assertEqual(self.job.starts[2]["subtitle_track"], TRACK_ZH)
        saved = self.temp / "字幕样片.zh-Hans.人工.srt"
        saved.write_bytes(SRT_ZH.encode("utf-8"))
        self.queue.finished({"kind": "result", "path": str(saved)})
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "completed")
        self.assertEqual(self.persisted()[0]["subtitle_track"], TRACK_ZH)

    def test_restart_preserves_track_and_bound_file(self):
        task = self.enqueue()
        self.queue.start_next()
        saved = self.temp / "字幕样片.zh-Hans.人工.srt"
        saved.write_bytes(SRT_ZH.encode("utf-8"))
        self.queue.finished({"kind": "result", "path": str(saved)})
        self.close()

        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        reopened = self.queue.tasks[task["id"]]
        self.assertEqual(reopened["operation"], "download_subtitle")
        self.assertEqual(reopened["subtitle_track"], TRACK_ZH)
        self.assertEqual(reopened["status"], "completed")
        self.assertEqual(reopened["filePath"], str(saved))
        self.assertEqual(reopened["url"], SUB_VIDEO_URL)

    def test_interrupted_task_restarts_as_paused_with_its_track(self):
        task = self.enqueue()
        self.queue.start_next()
        self.close()
        persisted = self.persisted()[0]
        self.assertEqual(persisted["status"], "paused")
        self.assertEqual(persisted["subtitle_track"], TRACK_ZH)
        self.queue = VideoQueue(self.temp, worker=FakeQueueJob())
        self.assertEqual(self.queue.tasks[task["id"]]["subtitle_track"], TRACK_ZH)
        self.assertEqual(self.queue.tasks[task["id"]]["status"], "paused")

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
        self.assertNotIn("subtitle_track", self.queue.tasks["old-queued"])
        self.assertNotIn("subtitle_track", self.queue.tasks["old-audio"])
        self.assertEqual(self.queue.tasks["old-audio"]["operation"], "download_audio")
        self.assertEqual(self.queue.tasks["old-queued"]["status"], "paused")

    def test_ordinary_video_audio_cover_keep_original_records(self):
        video = self.queue.enqueue(
            url=SUB_VIDEO_URL, name="视频", directory=str(self.temp), height=720,
        )
        self.assertIsNone(video.get("operation"))
        self.assertNotIn("subtitle_track", video)
        self.queue.start_next()
        self.assertEqual(self.job.starts[0]["operation"], "download")
        self.assertEqual(self.job.starts[0]["height"], 720)
        self.queue.finished({"kind": "error", "text": "停止"})
        audio = self.queue.enqueue(
            url=SUB_VIDEO_URL, name="音频", directory=str(self.temp),
            height=None, operation="download_audio",
        )
        self.queue.start_next()
        self.assertEqual(self.job.starts[1]["operation"], "download_audio")
        self.assertNotIn("subtitle_track", audio)
        self.queue.finished({"kind": "error", "text": "停止"})
        cover = self.queue.enqueue(
            url=SUB_VIDEO_URL, name="封面", directory=str(self.temp),
            height=None, operation="download_cover",
        )
        self.queue.start_next()
        self.assertEqual(self.job.starts[2]["operation"], "download_cover")
        self.assertNotIn("subtitle_track", cover)


# ---------------------------------------------------------------------------
# UI: single-video entry only, track chooser, no leak into other flows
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


def add_ready_entry(page, url, *, title="字幕样片", heights=(1080, 720), mode="single",
                    parts=None, subtitle_tracks=None):
    candidate = LinkCandidate(line=1, source="video", url=url)
    # Entry tracks are the safe {language, kind} pair the chooser consumes;
    # the human-readable "title" from inspect is display-only metadata.
    entry = {
        "candidate": candidate, "issue": None, "status": "ready", "title": title,
        "heights": list(heights), "history_id": None, "canonical_url": "", "message": "",
        "row": None, "parts": list(parts or []), "checked_pages": set(), "mode": mode,
        "enqueue_url": "", "part_states": {}, "collection": [], "checked_indexes": set(),
        "entry_states": {}, "via_web": False,
        "subtitle_tracks": [
            {"language": t["language"], "kind": t["kind"]}
            for t in (subtitle_tracks or [])
        ],
    }
    row = QTreeWidgetItem(["1", "视频", url, ""])
    row.setData(0, USER_ROLE, len(page.entries))
    entry["row"] = row
    page.items.addTopLevelItem(row)
    page.entries.append(entry)
    return entry


class SubtitleUiTest(unittest.TestCase):
    def setUp(self):
        self.temp = _scratch("sub79-ui-")
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.video = _FakeVideo()
        self.history = _SignalHistory()
        self.page = LinkPage(self.video, _FakePan(), self.history, job=_SignalJob())
        self.addCleanup(self.page.deleteLater)
        self.page.directory.setText(str(self.temp))
        self.page.update_controls()
        self.combo = self.page.findChild(QComboBox, "videoOutputModeCombo")
        self.tracks = self.page.findChild(QComboBox, "subtitleTrackCombo")

    def select(self, entry):
        self.page.items.setCurrentItem(entry["row"])
        if _APP is not None:
            _APP.processEvents()

    def add(self):
        self.page.update_controls()
        self.assertTrue(self.page.add_button.isEnabled())
        self.page.add_button.click()

    def test_combo_labels_data_and_default_keep_old_order(self):
        self.assertIsNotNone(self.combo, "videoOutputModeCombo must exist beside quality")
        self.assertEqual(
            [self.combo.itemText(i) for i in range(self.combo.count())],
            ["视频", "仅音频（MP3）", "仅封面", "仅字幕", "仅弹幕", "视频片段"],
        )
        self.assertEqual(
            [self.combo.itemData(i) for i in range(self.combo.count())],
            ["video", "audio", "cover", "subtitle", "danmaku", "clip"],
        )
        self.assertEqual(self.combo.currentData(), "video")
        entry = add_ready_entry(self.page, SUB_VIDEO_URL)
        self.select(entry)
        self.assertEqual(self.combo.currentData(), "video")
        self.assertFalse(self.combo.isHidden())

    def test_track_labels_language_and_source_with_manual_first(self):
        tracks = [
            {"language": "zh-Hans", "kind": "automatic", "title": "中文（自动）"},
            {"language": "zh-Hans", "kind": "manual", "title": "中文"},
            {"language": "en", "kind": "manual", "title": "英文"},
        ]
        entry = add_ready_entry(self.page, SUB_VIDEO_URL, subtitle_tracks=tracks)
        self.select(entry)
        self.combo.setCurrentIndex(self.combo.findData("subtitle"))
        if _APP is not None:
            _APP.processEvents()
        self.assertIsNotNone(self.tracks, "subtitleTrackCombo must exist")
        labels = [self.tracks.itemText(i) for i in range(self.tracks.count())]
        self.assertEqual(len(labels), 3, labels)
        self.assertTrue(all("人工" in text or "自动" in text for text in labels), labels)
        self.assertIn("zh-Hans", labels[0])
        self.assertIn("人工", labels[0], "manual must precede automatic for one language")
        self.assertIn("zh-Hans", labels[1])
        self.assertIn("自动", labels[1])
        self.assertIn("en", labels[2])
        self.assertEqual(
            self.tracks.itemData(1), {"language": "zh-Hans", "kind": "automatic"}
        )
        self.assertEqual(self.tracks.itemData(2), {"language": "en", "kind": "manual"})

    def test_no_available_tracks_gives_clear_feedback(self):
        entry = add_ready_entry(self.page, SUB_VIDEO_URL, subtitle_tracks=[])
        self.select(entry)
        self.combo.setCurrentIndex(self.combo.findData("subtitle"))
        if _APP is not None:
            _APP.processEvents()
        notice = self.page.findChild(QLabel, "status")
        texts = [label.text() for label in self.page.findChildren(QLabel)]
        self.assertTrue(any("字幕" in text for text in texts),
                        (notice.text() if notice is not None else "no status label", texts))

    def test_subtitle_option_enqueues_through_the_existing_button(self):
        tracks = [{"language": "zh-Hans", "kind": "manual", "title": "中文"}]
        entry = add_ready_entry(self.page, SUB_VIDEO_URL, subtitle_tracks=tracks)
        entry["history_id"] = "history-79"
        entry["canonical_url"] = SUB_VIDEO_URL
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(1080))
        self.combo.setCurrentIndex(self.combo.findData("subtitle"))
        if _APP is not None:
            _APP.processEvents()
        self.tracks.setCurrentIndex(0)
        self.add()
        self.assertEqual(len(self.video.calls), 1)
        call = self.video.calls[0]
        self.assertEqual(call["operation"], "download_subtitle")
        self.assertEqual(call["subtitle_track"], TRACK_ZH)
        self.assertIsNone(call["height"], "subtitle mode must ignore the chosen quality")
        self.assertEqual(call["url"], SUB_VIDEO_URL)
        self.assertIn("字幕", call["name"])
        self.assertEqual(self.history.binds, [("history-79", "task-1")])
        self.assertEqual(entry["status"], "queued")

    def test_switching_entries_resets_output_and_track(self):
        tracks = [{"language": "zh-Hans", "kind": "manual", "title": "中文"}]
        first = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1First/",
                                subtitle_tracks=tracks)
        second = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1Second/",
                                 subtitle_tracks=tracks)
        self.select(first)
        self.combo.setCurrentIndex(self.combo.findData("subtitle"))
        if _APP is not None:
            _APP.processEvents()
        self.tracks.setCurrentIndex(0)
        self.select(second)
        self.assertEqual(self.combo.currentData(), "video")
        self.combo.setCurrentIndex(self.combo.findData("subtitle"))
        if _APP is not None:
            _APP.processEvents()
        self.assertEqual(self.tracks.currentIndex(), 0)
        self.page.clear()
        third = add_ready_entry(self.page, "https://www.bilibili.com/video/BV1Third/",
                                subtitle_tracks=tracks)
        self.select(third)
        self.assertEqual(self.combo.currentData(), "video")

    def test_default_video_audio_and_cover_routes_are_unchanged(self):
        entry = add_ready_entry(self.page, SUB_VIDEO_URL)
        self.select(entry)
        self.page.quality.setCurrentIndex(self.page.quality.findData(720))
        self.add()
        first = self.video.calls[0]
        self.assertNotEqual(first.get("operation"), "download_subtitle")
        self.assertEqual(first["height"], 720)
        self.assertNotIn("subtitle_track", first)

        second_entry = add_ready_entry(self.page, SUB_VIDEO_URL)
        self.select(second_entry)
        self.combo.setCurrentIndex(self.combo.findData("audio"))
        self.add()
        second = self.video.calls[1]
        self.assertEqual(second["operation"], "download_audio")
        self.assertIsNone(second["height"])
        self.assertIn("MP3", second["name"])
        self.assertNotIn("subtitle_track", second)

        third_entry = add_ready_entry(self.page, SUB_VIDEO_URL)
        self.select(third_entry)
        self.combo.setCurrentIndex(self.combo.findData("cover"))
        self.add()
        third = self.video.calls[2]
        self.assertEqual(third["operation"], "download_cover")
        self.assertIn("封面", third["name"])
        self.assertNotIn("subtitle_track", third)

    def test_multi_part_collection_gallery_and_pan_hide_subtitle_option(self):
        parts = [
            {"page": 1, "title": "上", "url": "https://www.bilibili.com/video/BV1Parts/?p=1"},
            {"page": 2, "title": "下", "url": "https://www.bilibili.com/video/BV1Parts/?p=2"},
        ]
        entry = add_ready_entry(self.page, SUB_VIDEO_URL, parts=parts,
                                subtitle_tracks=[{"language": "zh-Hans", "kind": "manual",
                                                  "title": "中文"}])
        entry["checked_pages"] = {1, 2}
        self.select(entry)
        self.assertTrue(self.combo.isHidden())
        self.combo.setCurrentIndex(self.combo.findData("subtitle"))
        self.add()
        self.assertEqual(len(self.video.calls), 2, self.video.calls)
        for call in self.video.calls:
            self.assertNotEqual(call.get("operation"), "download_subtitle")
            self.assertIsNone(call["height"])
            self.assertNotIn("subtitle_track", call)

        for mode in ("collection", "space", "favorites", "playlist", "web",
                     "gallery", "kuaishou", "x", "instagram", "xiaohongshu"):
            with self.subTest(mode=mode):
                self.page.clear()
                special = add_ready_entry(self.page, SUB_VIDEO_URL, mode=mode)
                self.select(special)
                self.assertTrue(self.combo.isHidden())


if __name__ == "__main__":
    unittest.main()
