"""Offline acceptance suite for Bilibili multi-part (分 P) support (#57).

Scope: public BV/av video pages only.  No test in this file touches the
network: the video worker runs in a subprocess with a synthetic ``yt_dlp``
package that fixes every upstream response, and the Qt tests replace the
video worker and the pan engine with in-process fixtures.

Contract under test
-------------------
* The video worker accepts operation ``inspect_parts`` with the existing
  request/JSON-line protocol and returns ``title`` plus ``parts``.  Every
  part is ``{page: positive int, title: str, url: canonical HTTPS single-page
  address}``, sorted by page, and every URL carries an explicit ``p``,
  including P1.
* An input that already names a page (``?p=2``) still returns the whole part
  set; the UI selects the requested page by default (P1 when no page is
  named).
* The ordinary ``inspect``/``download`` protocol is unchanged for a plain
  single video.  An address that explicitly names a page must resolve that
  page; a failed or malformed selection must never silently fall back to P1
  or to the whole season.
* A multi-part video can be multi-selected in the unified entry.  Each
  selected part becomes its own queue task (auto quality per part is enough;
  a concrete height must come from inspecting that same part).  Tasks stay
  independent across failure and retry, parts with the same title remain
  distinguishable, and queue plus history survive a restart.
* The standalone video page still handles an ordinary single video and a
  direct ``?p=N`` address.

Production code is intentionally not imported for mutation; where the
implementation has not landed yet the tests are red, not lenient.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QListWidget,
    QTreeWidget,
    QTreeWidgetItem,
)

from link_downloader import __main__ as main_module  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.history_page import HistoryPage  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadBilibiliPartsTest")


def _scratch():
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return str(path)


def wait_until(predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _APP.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    _APP.processEvents()
    return predicate()


# ---------------------------------------------------------------------------
# Synthetic upstream fixture
# ---------------------------------------------------------------------------

MULTI_ID = "BV1Parts57"
MULTI_TITLE = "多 P 夹具视频"
MULTI_PARTS = (
    {"page": 1, "title": "第一集"},
    {"page": 2, "title": "第二集"},
    {"page": 3, "title": "第三集"},
)

SAME_ID = "BV1Same57"
SAME_TITLE = "同名分 P 夹具视频"
SAME_PARTS = (
    {"page": 1, "title": "开场"},
    {"page": 2, "title": "同名片段"},
    {"page": 3, "title": "同名片段"},
)

SINGLE_ID = "BV1Solo57"
SINGLE_TITLE = "单 P 夹具视频"
SINGLE_PARTS = ({"page": 1, "title": "唯一片段"},)

AV_ID = "av424242"
AV_TITLE = "AV 夹具视频"
AV_PARTS = (
    {"page": 1, "title": "上集"},
    {"page": 2, "title": "下集"},
)

ORDER_ID = "BV1Order57"
ORDER_TITLE = "乱序 API 夹具视频"
# The public view API does not promise an order; the result must still be
# sorted by page and keep each page's own title.
ORDER_PARTS = (
    {"page": 3, "title": "丙"},
    {"page": 1, "title": "甲"},
    {"page": 2, "title": "乙"},
)

LONG_ID = "BV1Long57"
LONG_TITLE = "超长总标题" + "片段内容" * 40  # 165 characters, beyond the 160 name cap
LONG_PARTS = (
    {"page": 1, "title": "引子"},
    {"page": 2, "title": "同名片段"},
    {"page": 3, "title": "同名片段"},
)

PLAIN_URL = "https://video.example.test/clip"
PLAIN_TITLE = "普通单视频夹具"

# Heights are intentionally different per part so a height borrowed from a
# different part is detectable.
PART_HEIGHTS = {
    1: [1080, 720],
    2: [720, 480],
    3: [480, 360],
}

FIXTURES = {
    MULTI_ID: {"id": MULTI_ID, "title": MULTI_TITLE, "parts": MULTI_PARTS},
    SAME_ID: {"id": SAME_ID, "title": SAME_TITLE, "parts": SAME_PARTS},
    SINGLE_ID: {"id": SINGLE_ID, "title": SINGLE_TITLE, "parts": SINGLE_PARTS},
    AV_ID: {"id": AV_ID, "title": AV_TITLE, "parts": AV_PARTS},
    ORDER_ID: {"id": ORDER_ID, "title": ORDER_TITLE, "parts": ORDER_PARTS},
    LONG_ID: {"id": LONG_ID, "title": LONG_TITLE, "parts": LONG_PARTS},
}

FAKE_UTILS_SOURCE = '''\
class DownloadError(Exception):
    """Synthetic extraction failure."""
'''

# The synthetic package mirrors the shapes BiliBiliIE produces.  It is driven
# only by the URL and yt-dlp options, never by test-side globals.
FAKE_INIT_SOURCE = '''\
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .utils import DownloadError

FIXTURES = json.loads(__FIXTURES__)
LOG_PATH = os.environ.get("FAKE_YTDLP_LOG", "")


def _log(payload):
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\\n")


def _locate(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not (host == "bilibili.com" or host.endswith(".bilibili.com")):
        return None, parts
    match = re.match(r"^/video/([^/]+)/?$", parts.path)
    if match is None:
        return None, parts
    return FIXTURES.get(match.group(1)), parts


def _requested_page(parts):
    query = parse_qs(parts.query, keep_blank_values=True)
    if "p" not in query:
        return None
    raw = query["p"][-1]
    try:
        return int(raw)
    except (TypeError, ValueError):
        return "invalid"


def _page_info(fixture, page):
    part = fixture["parts"][page - 1]
    multi = len(fixture["parts"]) > 1
    title = fixture["title"]
    if multi:
        title = f"{title} p{page:02d} {part['title']}"
    heights = [1080, 720] if page == 1 else [720, 480] if page == 2 else [480, 360]
    return {
        "id": f"{fixture['id']}_p{page}" if multi else fixture["id"],
        "title": title,
        "webpage_url": f"https://www.bilibili.com/video/{fixture['id']}?p={page}",
        "formats": [
            {"format_id": str(height), "height": height,
             "vcodec": "avc1.64001F", "ext": "mp4"}
            for height in heights
        ],
        "page": page,
        "playlist_index": page,
    }


def _entry(fixture, page, flat):
    info = _page_info(fixture, page)
    entry = {
        "url": f"https://www.bilibili.com/video/{fixture['id']}?p={page}",
        "webpage_url": info["webpage_url"],
        "id": info["id"],
        "title": info["title"],
        "page": page,
        "playlist_index": page,
    }
    if flat:
        entry["_type"] = "url"
    else:
        entry["formats"] = info["formats"]
    return entry


class YoutubeDL:
    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def _write(self, info):
        paths = self.params.get("paths") or {}
        home = paths.get("home") or paths.get("temp")
        if not home:
            raise RuntimeError("synthetic extractor has no output directory")
        home = Path(home)
        home.mkdir(parents=True, exist_ok=True)
        filename = "%s [%s].mp4" % (info["title"], info["id"])
        path = home / filename
        path.write_bytes((Path.cwd() / "tests" / "fixtures" / "worker-720p.mp4").read_bytes())
        for hook in self.params.get("post_hooks") or []:
            hook(str(path))
        for hook in self.params.get("progress_hooks") or []:
            hook({"status": "finished", "filename": str(path)})
        return info

    def extract_info(self, url, download=True, ie_key=None, extra_info=None,
                     process=True, force_generic_extractor=False):
        fixture, parts = _locate(url)
        _log({"url": url, "download": bool(download), "process": process,
              "noplaylist": bool(self.params.get("noplaylist")),
              "extract_flat": self.params.get("extract_flat")})
        if fixture is None:
            info = {
                "id": "plain-fixture",
                "title": %PLAIN_TITLE%,
                "formats": [
                    {"format_id": "80", "height": 1080,
                     "vcodec": "avc1.640032", "ext": "mp4"},
                    {"format_id": "64", "height": 720,
                     "vcodec": "avc1.64001F", "ext": "mp4"},
                ],
            }
            return self._write(info) if download else info

        requested = _requested_page(parts)
        multi = len(fixture["parts"]) > 1
        flat = process is False or bool(self.params.get("extract_flat"))
        if requested is None:
            if multi and not self.params.get("noplaylist"):
                _log({"mode": "playlist", "pages": len(fixture["parts"])})
                return {
                    "_type": "playlist",
                    "id": fixture["id"],
                    "title": fixture["title"],
                    "entries": [
                        _entry(fixture, item["page"], flat)
                        for item in fixture["parts"]
                    ],
                }
            page = 1
        elif isinstance(requested, int) and 1 <= requested <= len(fixture["parts"]):
            page = requested
        elif isinstance(requested, int) and requested > len(fixture["parts"]):
            raise DownloadError("synthetic extractor: requested page is unavailable")
        else:
            # Real BiliBiliIE turns a malformed, zero or negative p into page 1.
            page = 1
        info = _page_info(fixture, page)
        _log({"mode": "page", "page": page})
        return self._write(info) if download else info
'''


def fake_ytdlp_source():
    return (
        FAKE_INIT_SOURCE
        .replace("__FIXTURES__", repr(json.dumps(FIXTURES, ensure_ascii=False)))
        .replace("%PLAIN_TITLE%", repr(PLAIN_TITLE))
    )


class _ViewApiHandler(http.server.BaseHTTPRequestHandler):
    """Serve the same public view JSON shape the product reads in production."""

    fixtures = {}

    def do_GET(self):  # noqa: N802 - http.server API
        query = parse_qs(urlsplit(self.path).query)
        bvid = (query.get("bvid") or [""])[0]
        aid = (query.get("aid") or [""])[0]
        fixture = self.fixtures.get(bvid) or self.fixtures.get(f"av{aid}")
        if fixture is None:
            payload = {"code": -404, "message": "not found", "data": None}
        else:
            payload = {
                "code": 0,
                "message": "0",
                "data": {
                    "bvid": fixture["id"],
                    "title": fixture["title"],
                    "pages": [
                        {"page": item["page"], "cid": 1000 + item["page"],
                         "part": item["title"]}
                        for item in fixture["parts"]
                    ],
                },
            }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


class WorkerFixtures:
    """Run the real worker against synthetic yt-dlp and a loopback view API."""

    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-parts-fake-", dir=_scratch()))
        package = self.directory / "yt_dlp"
        package.mkdir()
        (package / "__init__.py").write_text(fake_ytdlp_source(), encoding="utf-8")
        (package / "utils.py").write_text(FAKE_UTILS_SOURCE, encoding="utf-8")
        self.log = self.directory / "extract.jsonl"

        _ViewApiHandler.fixtures = FIXTURES
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ViewApiHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_address[1]}/x/web-interface/view"

    def cleanup(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        shutil.rmtree(self.directory, ignore_errors=True)

    def run(self, request, *, timeout=60):
        if self.log.exists():
            self.log.unlink()
        env = dict(os.environ)
        env["PYTHONPATH"] = (
            str(self.directory)
            + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        )
        env["FAKE_YTDLP_LOG"] = str(self.log)
        env["LINK_DOWNLOADER_BILIBILI_API"] = self.endpoint
        # The fixture server is loopback; the system proxy on this machine must
        # not intercept it.
        env["NO_PROXY"] = ",".join(
            item for item in (env.get("NO_PROXY", ""), "127.0.0.1,localhost") if item
        )
        completed = subprocess.run(
            [sys.executable, "-m", "link_downloader.worker"],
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
                frames.append(json.loads(line))
        self.last_stderr = completed.stderr.decode("utf-8", "replace")
        kinds = [frame.get("kind") for frame in frames]
        assert "ready" in kinds, (frames, self.last_stderr)
        outcomes = [frame for frame in frames if frame.get("kind") in {"result", "error"}]
        assert len(outcomes) == 1, (frames, self.last_stderr)
        return outcomes[0]

    def calls(self):
        if not self.log.exists():
            return []
        return [
            json.loads(line)
            for line in self.log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def page_of(url):
    try:
        raw = parse_qs(urlsplit(url).query, keep_blank_values=True).get("p")
    except ValueError:
        return None
    if not raw:
        return None
    try:
        return int(raw[-1])
    except (TypeError, ValueError):
        return None


def query_keys(url):
    return set(parse_qs(urlsplit(url).query, keep_blank_values=True))


def canonical_part_url(video_id, page):
    return f"https://www.bilibili.com/video/{video_id}?p={page}"


def parts_by_page(result):
    return {item["page"]: item for item in result["parts"]}


# ---------------------------------------------------------------------------
# Worker protocol tests (inspect_parts / inspect / download)
# ---------------------------------------------------------------------------


class PageFallbackTest(unittest.TestCase):
    def test_api_rejects_another_videos_parts_before_selection(self):
        from link_downloader import bilibili as b
        for ref, key, wrong, correct in (
            (b.VideoRef("bv", "BV1N1CJzxEwV", 2), "bvid", "BV1234567890", "BV1N1CJzxEwV"),
            (b.VideoRef("av", "av123", 2), "aid", 456, 123),
        ):
            with self.subTest(key=key):
                data = {key: wrong, "pages": [{"page": 2}]}
                season = []
                with mock.patch.object(b, "fetch_view", return_value={"code": 0, "data": data}):
                    with self.assertRaisesRegex(b.PartLookupError, "编号不一致"):
                        b.lookup_parts(ref, season=season)
                    self.assertEqual(season, [])
                    data[key] = correct
                    self.assertEqual(b.lookup_parts(ref)[1][0].url, ref.canonical_url())

    def test_only_trusted_original_video_uses_scoped_session_for_view(self):
        from link_downloader import bilibili as b, bilibili_login as login
        url = "https://www.bilibili.com/video/BV1N1CJzxEwV/?vd_source=ignored"
        ref = b.video_ref(b.request_url(url))
        session = login.BilibiliSession((
            login.SessionCookie("SESSDATA", "fixture", ".bilibili.com"),
            login.SessionCookie("other", "no", "www.bilibili.com"),
        ), time.time())
        with mock.patch.dict(os.environ, {b.API_ENV: ""}), \
                mock.patch.object(login.SessionStore, "load", return_value=session) as load, \
                mock.patch.object(b.urllib.request, "urlopen") as get:
            get.return_value.__enter__.return_value.read.return_value = b'{}'
            b.fetch_view(ref, source_url=url)
            request = get.call_args.args[0]
            self.assertEqual(request.get_header("Cookie"), "SESSDATA=fixture")
            self.assertNotIn("Cookie", request.headers)
            self.assertNotIn("vd_source", request.full_url)
            for source in (None, url.replace("https:", "http:"), url.replace("www.", "other.")):
                b.fetch_view(ref, source_url=source)
                self.assertFalse(get.call_args.args[0].has_header("Cookie"))
            os.environ[b.API_ENV] = "http://127.0.0.1:1234/view"
            b.fetch_view(ref, source_url=url)
            self.assertFalse(get.call_args.args[0].has_header("Cookie"))
            load.assert_called_once()

    def test_season_order_identity_and_dedup(self):
        from link_downloader import bilibili as b
        first, second = "BV1N1CJzxEwV", "BV1234567890"
        rows = [{"bvid": v} for v in (second, first, first, "BVbad?redirect")]
        data = {"ugc_season": {"sections": [{"episodes": rows}, None]}}
        self.assertEqual([i["title"] for i in b.season_entries(data, first)], [second, first])
        rows.append({"bvid": second, "page": {"page": 2}})
        self.assertEqual([i["url"] for i in b.season_entries(data, first)], [
            b.canonical_part_url(second, 1), b.canonical_part_url(first, 1),
            b.canonical_part_url(second, 2)])
        self.assertFalse(b.season_entries(data, "BV0000000000"))

    def test_page_metadata_recovery_and_identity_check(self):
        from link_downloader import bilibili, worker

        ref = bilibili.video_ref("https://www.bilibili.com/video/BV1N1CJzxEwV/?vd_source=test")
        data = {"bvid": ref.vid, "title": "标题", "pages": [{"page": 1, "part": "正片"}]}
        with mock.patch.dict(os.environ, {bilibili.API_ENV: ""}), \
                mock.patch.object(bilibili, "lookup_parts", side_effect=bilibili.ViewUnavailable("offline")), \
                mock.patch.object(worker, "SingleVideoDL") as engine, \
                mock.patch.object(worker.bilibili_login, "attach_session"):
            client = engine.return_value.__enter__.return_value
            response = client.urlopen.return_value.__enter__.return_value
            def page(limit):
                return ("window.__INITIAL_STATE__ = " + json.dumps({"videoData": data}) + ";").encode()
            response.read.side_effect = page
            title, parts = worker.video_parts(ref, ref.canonical_url())
            self.assertEqual(title, "标题")
            self.assertEqual(parts[0].url, ref.canonical_url(1))
            client.urlopen.assert_called_once_with(ref.canonical_url(1))
            data["bvid"] = "BVwrong"
            with self.assertRaises(bilibili.PartLookupError):
                worker.video_parts(ref, ref.canonical_url())


class WorkerProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = WorkerFixtures()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def assert_canonical_part(self, part, *, video_id=None):
        self.assertIsInstance(part, dict)
        page = part.get("page")
        self.assertIsInstance(page, int)
        self.assertNotIsInstance(page, bool)
        self.assertGreater(page, 0)
        self.assertIsInstance(part.get("title"), str)
        url = part.get("url")
        self.assertIsInstance(url, str)
        split = urlsplit(url)
        self.assertEqual(split.scheme, "https", url)
        self.assertEqual(split.hostname, "www.bilibili.com", url)
        self.assertEqual(split.fragment, "", url)
        if video_id is not None:
            self.assertEqual(split.path.rstrip("/"), f"/video/{video_id}", url)
        self.assertTrue(split.path.startswith("/video/"), url)
        self.assertEqual(query_keys(url), {"p"}, url)
        self.assertEqual(parse_qs(split.query)["p"], [str(page)], url)

    def assert_sorted_parts(self, parts, expected_pages):
        self.assertEqual([part["page"] for part in parts], list(expected_pages))

    def test_inspect_parts_lists_every_page_using_canonical_explicit_p_urls(self):
        outcome = self.fixture.run({
            "operation": "inspect_parts",
            "url": f"https://www.bilibili.com/video/{MULTI_ID}/",
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(outcome.get("title"), MULTI_TITLE)
        parts = outcome.get("parts")
        self.assertIsInstance(parts, list)
        self.assert_sorted_parts(parts, [1, 2, 3])
        for index, part in enumerate(parts, start=1):
            self.assert_canonical_part(part, video_id=MULTI_ID)
            self.assertIn(MULTI_PARTS[index - 1]["title"], part["title"])

        # Every address is a one-page address, including P1.
        urls = [part["url"] for part in parts]
        self.assertEqual(len(set(urls)), 3)
        self.assertTrue(all("p=" in url for url in urls))
        self.assertIn("p=1", urls[0])

    def test_inspect_parts_accepts_an_existing_p_and_returns_the_same_set(self):
        plain = self.fixture.run({
            "operation": "inspect_parts",
            "url": f"https://www.bilibili.com/video/{MULTI_ID}/",
        })
        addressed = self.fixture.run({
            "operation": "inspect_parts",
            "url": f"https://www.bilibili.com/video/{MULTI_ID}/?p=2&spm_id_from=333.999",
        })
        self.assertEqual(plain["kind"], "result", plain)
        self.assertEqual(addressed["kind"], "result", (addressed, self.fixture.last_stderr))
        self.assertEqual(plain.get("title"), addressed.get("title"))
        self.assertEqual(
            [(part["page"], part["title"], part["url"]) for part in plain["parts"]],
            [(part["page"], part["title"], part["url"]) for part in addressed["parts"]],
        )
        # The canonical addresses do not keep unrelated tracking parameters.
        for part in addressed["parts"]:
            self.assertEqual(query_keys(part["url"]), {"p"})

    def test_inspect_parts_reports_a_single_part_video_as_p1(self):
        outcome = self.fixture.run({
            "operation": "inspect_parts",
            "url": f"https://www.bilibili.com/video/{SINGLE_ID}/",
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(outcome.get("title"), SINGLE_TITLE)
        self.assert_sorted_parts(outcome["parts"], [1])
        self.assert_canonical_part(outcome["parts"][0], video_id=SINGLE_ID)
        self.assertIn("p=1", outcome["parts"][0]["url"])

    def test_inspect_parts_supports_av_pages(self):
        outcome = self.fixture.run({
            "operation": "inspect_parts",
            "url": f"https://www.bilibili.com/video/{AV_ID}/?p=2",
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_sorted_parts(outcome["parts"], [1, 2])
        for part in outcome["parts"]:
            self.assert_canonical_part(part)

    def test_inspect_parts_sorts_the_api_pages_and_keeps_their_titles(self):
        outcome = self.fixture.run({
            "operation": "inspect_parts",
            "url": f"https://www.bilibili.com/video/{ORDER_ID}/",
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(outcome.get("title"), ORDER_TITLE)
        self.assertEqual(
            [(part["page"], part["title"]) for part in outcome["parts"]],
            [(1, "甲"), (2, "乙"), (3, "丙")],
        )
        for part in outcome["parts"]:
            self.assert_canonical_part(part, video_id=ORDER_ID)

    def test_inspect_parts_never_shrinks_a_bad_p_to_a_single_p1_part(self):
        for suffix in ("?p=abc", "?p=", "?p=0", "?p=-1", "?p=2.5", "?p=99"):
            with self.subTest(suffix=suffix):
                outcome = self.fixture.run({
                    "operation": "inspect_parts",
                    "url": f"https://www.bilibili.com/video/{MULTI_ID}/{suffix}",
                })
                if outcome["kind"] == "error":
                    self.assertTrue(outcome.get("text"))
                    continue
                parts = outcome.get("parts")
                self.assertIsInstance(parts, list, outcome)
                self.assertNotEqual(
                    [part["page"] for part in parts],
                    [1],
                    "a malformed or out-of-range p collapsed the season to P1: "
                    f"{outcome}",
                )
                self.assert_sorted_parts(parts, [1, 2, 3])

    def test_regular_inspect_keeps_the_existing_protocol_for_a_plain_video(self):
        outcome = self.fixture.run({"operation": "inspect", "url": PLAIN_URL})
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(outcome.get("title"), PLAIN_TITLE)
        self.assertEqual(outcome.get("heights"), [1080, 720])
        self.assertNotIn("parts", outcome)

    def test_regular_inspect_on_an_explicit_page_resolves_that_page(self):
        outcome = self.fixture.run({
            "operation": "inspect",
            "url": f"https://www.bilibili.com/video/{MULTI_ID}/?p=2",
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertIn("第二集", outcome.get("title", ""))
        self.assertEqual(outcome.get("heights"), [720, 480])

        for suffix in ("?p=abc", "?p=0", "?p=99"):
            with self.subTest(suffix=suffix):
                bad = self.fixture.run({
                    "operation": "inspect",
                    "url": f"https://www.bilibili.com/video/{MULTI_ID}/{suffix}",
                })
                self.assertEqual(
                    bad["kind"], "error",
                    f"{suffix} must not be reported as a valid page: {bad}",
                )
                self.assertNotIn("第一集", bad.get("text", ""))
                self.assertNotIn("parts", bad)

    def test_download_of_an_explicit_page_keeps_that_page(self):
        out = Path(tempfile.mkdtemp(prefix="bili-parts-stage-", dir=_scratch()))
        self.addCleanup(shutil.rmtree, out, True)
        outcome = self.fixture.run({
            "operation": "download",
            "url": f"https://www.bilibili.com/video/{MULTI_ID}/?p=2",
            "stage": str(out),
            "height": 720,
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        filename = outcome.get("filename", "")
        self.assertIn("_p2", filename)
        self.assertIn("第二集", filename)
        self.assertNotIn("第一集", filename)
        self.assertTrue((out / filename).is_file())
        pages = [call["page"] for call in self.fixture.calls() if call.get("mode") == "page"]
        self.assertEqual(pages, [2])

    def test_download_rejects_malformed_or_out_of_range_p_without_p1(self):
        for suffix in ("?p=abc", "?p=", "?p=0", "?p=-1", "?p=2.5", "?p=99"):
            with self.subTest(suffix=suffix):
                out = Path(tempfile.mkdtemp(prefix="bili-parts-stage-", dir=_scratch()))
                self.addCleanup(shutil.rmtree, out, True)
                outcome = self.fixture.run({
                    "operation": "download",
                    "url": f"https://www.bilibili.com/video/{MULTI_ID}/{suffix}",
                    "stage": str(out),
                    "height": None,
                })
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{suffix} must fail instead of downloading a different page: {outcome}",
                )
                self.assertNotIn("filename", outcome)
                self.assertFalse(
                    any(out.iterdir()),
                    "a rejected page left a published file behind",
                )


# ---------------------------------------------------------------------------
# Queue and history persistence (no UI needed)
# ---------------------------------------------------------------------------


class ControlledVideoJob(QObject):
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


class QueuePartsTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="bili-parts-queue-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.dir = Path(self._temp.name)

    def close_queue(self, queue):
        if getattr(queue, "_test_closed", False):
            return
        queue._test_closed = True
        queue.shutdown()
        queue.lock.unlock()
        queue.deleteLater()
        _APP.processEvents()

    def make_queue(self, worker=None):
        queue = VideoQueue(self.dir, worker=worker)
        self.addCleanup(self.close_queue, queue)
        return queue

    def enqueue(self, queue, video_id, page, title, height=None):
        task = queue.enqueue(
            url=canonical_part_url(video_id, page),
            name=title,
            directory=str(self.dir),
            height=height,
        )
        self.assertIsNotNone(task)
        return task

    def test_parts_are_separate_tasks_and_survive_a_restart(self):
        worker = ControlledVideoJob()
        queue = self.make_queue(worker)
        first = self.enqueue(queue, MULTI_ID, 2, "第二集")
        second = self.enqueue(queue, MULTI_ID, 3, "第三集")

        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(queue.tasks), 2)
        self.assertEqual(
            {page_of(task["url"]) for task in queue.tasks.values()}, {2, 3}
        )

        queue.shutdown()
        queue.lock.unlock()
        persisted = json.loads(
            (self.dir / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]
        self.assertEqual(
            {page_of(task["url"]) for task in persisted}, {2, 3}
        )

        reopened = self.make_queue(ControlledVideoJob())
        self.assertEqual(len(reopened.tasks), 2)
        self.assertEqual(
            {page_of(task["url"]) for task in reopened.tasks.values()}, {2, 3}
        )
        self.assertEqual(
            {task["status"] for task in reopened.tasks.values()}, {"paused"}
        )

    def test_one_part_failure_does_not_stop_the_next_and_retry_is_independent(self):
        worker = ControlledVideoJob()
        queue = self.make_queue(worker)
        first = self.enqueue(queue, MULTI_ID, 2, "第二集")
        second = self.enqueue(queue, MULTI_ID, 3, "第三集")

        queue.start_next()
        self.assertEqual(queue.current, first["id"])
        self.assertEqual(page_of(worker.starts[-1]["url"]), 2)
        worker.active = False
        worker.completed.emit({"kind": "error", "text": "P2 夹具失败"})
        self.assertEqual(queue.tasks[first["id"]]["status"], "failed")

        queue.start_next()
        self.assertEqual(queue.current, second["id"])
        self.assertEqual(page_of(worker.starts[-1]["url"]), 3)
        worker.active = False
        worker.completed.emit(
            {"kind": "result", "path": str(self.dir / "p3.mp4")}
        )
        self.assertEqual(queue.tasks[second["id"]]["status"], "completed")

        queue.retry(first["id"])
        self.assertEqual(queue.tasks[first["id"]]["status"], "queued")
        queue.start_next()
        self.assertEqual(queue.current, first["id"])
        self.assertEqual(page_of(worker.starts[-1]["url"]), 2)
        self.assertEqual(queue.tasks[second["id"]]["status"], "completed")

    def test_failed_part_survives_restart_next_to_a_completed_part(self):
        worker = ControlledVideoJob()
        queue = self.make_queue(worker)
        first = self.enqueue(queue, MULTI_ID, 2, "第二集")
        second = self.enqueue(queue, MULTI_ID, 3, "第三集")

        queue.start_next()
        worker.completed.emit({"kind": "error", "text": "P2 夹具失败"})
        queue.start_next()
        third_path = self.dir / "p3.mp4"
        worker.completed.emit({"kind": "result", "path": str(third_path)})
        self.assertEqual(queue.tasks[first["id"]]["status"], "failed")
        self.assertEqual(queue.tasks[second["id"]]["status"], "completed")

        self.close_queue(queue)
        reopened = self.make_queue(ControlledVideoJob())
        self.assertEqual(reopened.tasks[first["id"]]["status"], "failed")
        self.assertEqual(reopened.tasks[first["id"]]["error"], "P2 夹具失败")
        self.assertEqual(page_of(reopened.tasks[first["id"]]["url"]), 2)
        self.assertEqual(reopened.tasks[second["id"]]["status"], "completed")
        self.assertEqual(reopened.tasks[second["id"]]["filePath"], str(third_path))

    def test_parts_with_the_same_title_are_not_merged(self):
        queue = self.make_queue(ControlledVideoJob())
        first = self.enqueue(queue, SAME_ID, 2, "同名片段")
        second = self.enqueue(queue, SAME_ID, 3, "同名片段")
        self.assertEqual(len(queue.tasks), 2)
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotEqual(first["url"], second["url"])
        self.assertEqual(
            {page_of(first["url"]), page_of(second["url"])}, {2, 3}
        )


class HistoryPartsTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="bili-parts-history-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def test_part_reopen_addresses_survive_a_store_restart(self):
        p2 = canonical_part_url(MULTI_ID, 2)
        p3 = canonical_part_url(MULTI_ID, 3)
        bridge = HistoryBridge(self.root / "history.sqlite3")
        second = bridge.record_parsed("video", p2, "第二集")
        third = bridge.record_parsed("video", p3, "第三集")
        self.assertIsNotNone(second)
        self.assertIsNotNone(third)
        bridge.close()

        reopened = HistoryBridge(self.root / "history.sqlite3")
        self.addCleanup(reopened.close)
        entries = reopened.search(source="video")
        self.assertEqual(len(entries), 2, [entry.reopen_url for entry in entries])
        self.assertEqual(
            {entry.reopen_url for entry in entries}, {p2, p3}
        )
        self.assertEqual({entry.title for entry in entries}, {"第二集", "第三集"})

        page = HistoryPage(reopened)
        self.addCleanup(page.deleteLater)
        page.refresh()
        self.assertEqual(page.items.topLevelItemCount(), 2)
        opened = []
        page.reopen.connect(lambda source, url: opened.append((source, url)))
        target = next(
            index for index, entry in enumerate(page.entries)
            if page_of(entry.reopen_url) == 2
        )
        page.items.setCurrentItem(page.items.topLevelItem(target))
        self.assertTrue(page.reopen_button.isEnabled())
        page.reopen_button.click()
        self.assertEqual(opened, [("video", p2)])


# ---------------------------------------------------------------------------
# Qt fixtures: synthetic inspect_parts / inspect / download worker
# ---------------------------------------------------------------------------


def fixture_for_url(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.hostname or not parts.hostname.endswith("bilibili.com"):
        return None
    match = re.match(r"^/video/([^/]+)/?$", parts.path)
    if match is None:
        return None
    return FIXTURES.get(match.group(1))


def requested_page(url):
    try:
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    except ValueError:
        return None
    if "p" not in query:
        return None
    raw = query["p"][-1]
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return "invalid"
    return value


def part_heights(video_id, page):
    fixture = FIXTURES.get(video_id)
    if fixture is None or len(fixture["parts"]) == 1:
        return [1080, 720]
    return list(PART_HEIGHTS.get(page, [1080, 720]))


class SyntheticVideoJob(QObject):
    """In-process stand-in for DownloadJob with inspect_parts support."""

    progress = Signal(str, object)
    completed = Signal(dict)
    instances = []
    fail_once_pages = set()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.active = False
        SyntheticVideoJob.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []
        cls.fail_once_pages = set()

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append(
            {"operation": operation, "url": url,
             "directory": directory, "height": height}
        )
        self.active = True
        QTimer.singleShot(0, self, lambda: self._run(operation, url, directory, height))

    def start_parts(self, url):
        """Mirror DownloadJob.start_parts for the entry page's capability check."""
        self.start("inspect_parts", url)

    def cancel(self):
        self.cancels += 1
        self.active = False

    def _emit(self, payload):
        self.active = False
        self.completed.emit(payload)

    def _run(self, operation, url, directory, height):
        fixture = fixture_for_url(url)
        page = requested_page(url)
        if operation == "inspect_parts":
            if fixture is None:
                self._emit({"kind": "error", "text": "暂不支持这个链接。"})
                return
            parts = [
                {
                    "page": item["page"],
                    "title": item["title"],
                    "url": canonical_part_url(fixture["id"], item["page"]),
                }
                for item in fixture["parts"]
            ]
            self._emit({
                "kind": "result",
                "title": fixture["title"],
                "parts": parts,
            })
            return
        if operation == "inspect":
            if fixture is None:
                self._emit({"kind": "result", "title": PLAIN_TITLE,
                            "heights": [1080, 720]})
                return
            multi = len(fixture["parts"]) > 1
            if multi and (page is None or page == "invalid"
                          or page < 1 or page > len(fixture["parts"])):
                self._emit({"kind": "error", "text": "这个链接包含多个分 P，请先选择分 P。"})
                return
            resolved = page or 1
            part = fixture["parts"][resolved - 1]
            title = (f"{fixture['title']} p{resolved:02d} {part['title']}"
                     if multi else fixture["title"])
            self._emit({
                "kind": "result",
                "title": title,
                "heights": part_heights(fixture["id"], resolved),
            })
            return

        # download
        if fixture is None:
            name = Path(urlsplit(url).path).name or "video"
            if not Path(name).suffix:
                name += ".mp4"
            target = Path(directory) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"synthetic-plain-video")
            self._emit({"kind": "result", "path": str(target)})
            return
        multi = len(fixture["parts"]) > 1
        if page is None or page == "invalid":
            if multi:
                self._emit({"kind": "error",
                            "text": "下载地址没有可定位的分 P，已拒绝回退到 P1。"})
                return
            page = 1
        if page < 1 or page > len(fixture["parts"]):
            self._emit({"kind": "error", "text": "所选分 P 不存在。"})
            return
        key = (fixture["id"], page)
        if key in SyntheticVideoJob.fail_once_pages:
            SyntheticVideoJob.fail_once_pages.discard(key)
            self._emit({"kind": "error", "text": f"P{page} 模拟下载失败"})
            return
        target = Path(directory) / f"{fixture['id']}_p{page}.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"synthetic-part-video")
        self.progress.emit("正在合并…", 100)
        self._emit({"kind": "result", "path": str(target)})


class StubPanEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)
    data_root = None

    def __init__(self, download_dir, parent=None):
        super().__init__(parent)
        self.download_dir = download_dir
        self.data_dir = Path(self.data_root or _scratch()) / "pan"
        self.online = False
        self.closing = False

    @property
    def running(self):
        return False

    def start(self):
        return None

    def shutdown(self):
        self.closing = True

    def request(self, method, params=None, callback=None):
        if callback is not None:
            callback(None, "夹具引擎不处理请求。")
        return 0


# --- locating the multi-part selector --------------------------------------
#
# The contract fixes behaviour, not widget names.  The helpers below accept
# either a checkable part list or a multi-selection list/tree: a widget only
# qualifies when it exposes every expected page and is either checkable or
# allows more than one selection (the existing result tree is single-select).


def iter_tree_items(tree):
    stack = [tree.topLevelItem(index) for index in range(tree.topLevelItemCount())]
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.child(index) for index in range(item.childCount()))


def data_page(value, expected):
    if isinstance(value, dict):
        page = value.get("page")
        if isinstance(page, int) and not isinstance(page, bool) and page in expected:
            return page
    elif isinstance(value, (list, tuple)):
        for entry in value:
            page = data_page(entry, expected)
            if page is not None:
                return page
    elif isinstance(value, int) and not isinstance(value, bool):
        if value in expected:
            return value
    return None


def text_page(texts, expected):
    for text in texts:
        match = re.search(r"(?i)(?:^|[^A-Za-z0-9])p\s*(\d+)(?:[^0-9]|$)", text)
        if match:
            value = int(match.group(1))
            if value in expected:
                return value
        stripped = text.strip()
        if stripped.isdigit() and int(stripped) in expected:
            return int(stripped)
    return None


class PartSelector:
    def __init__(self, page, expected_pages):
        self.page = page
        self.expected = list(expected_pages)
        self.kind = None
        self.view = None
        self.rows = {}
        for tree in page.findChildren(QTreeWidget):
            if tree is getattr(page, "items", None):
                candidate = self._tree_candidate(tree, skip_top_level=True)
            else:
                candidate = self._tree_candidate(tree)
            if candidate:
                self.kind, self.view, self.rows = "tree", tree, candidate
                return
        for view in page.findChildren(QListWidget):
            candidate = self._list_candidate(view)
            if candidate:
                self.kind, self.view, self.rows = "list", view, candidate
                return

    def _tree_candidate(self, tree, skip_top_level=False):
        checkable = False
        rows = {}
        for item in iter_tree_items(tree):
            page = self._item_page(item)
            if page is None:
                continue
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                checkable = True
            rows.setdefault(page, item)
        if set(rows) != set(self.expected):
            return None
        if not checkable and tree.selectionMode() == QTreeWidget.SelectionMode.SingleSelection:
            return None
        return rows

    def _list_candidate(self, view):
        checkable = False
        rows = {}
        for index in range(view.count()):
            item = view.item(index)
            page = self._item_page(item)
            if page is None:
                continue
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                checkable = True
            rows.setdefault(page, item)
        if set(rows) != set(self.expected):
            return None
        if not checkable and view.selectionMode() == QListWidget.SelectionMode.SingleSelection:
            return None
        return rows

    def _item_page(self, item):
        if isinstance(item, QTreeWidgetItem):
            for role in (Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1,
                         Qt.ItemDataRole.UserRole + 2):
                page = data_page(item.data(0, role), set(self.expected))
                if page is not None:
                    return page
            return text_page(
                [item.text(column) for column in range(item.columnCount())],
                set(self.expected),
            )
        for role in (Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1,
                     Qt.ItemDataRole.UserRole + 2):
            page = data_page(item.data(role), set(self.expected))
            if page is not None:
                return page
        return text_page([item.text()], set(self.expected))

    def available(self):
        return bool(self.rows)

    def selected_pages(self):
        if not self.rows:
            return []
        pages = []
        for page, item in self.rows.items():
            if isinstance(item, QTreeWidgetItem):
                checked = item.checkState(0) == Qt.CheckState.Checked
            else:
                checked = item.checkState() == Qt.CheckState.Checked
            if checked:
                pages.append(page)
                continue
            if item.isSelected():
                pages.append(page)
        return sorted(pages)

    def select(self, pages):
        wanted = set(pages)
        for page, item in self.rows.items():
            state = Qt.CheckState.Checked if page in wanted else Qt.CheckState.Unchecked
            if isinstance(item, QTreeWidgetItem):
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(0, state)
                item.setSelected(page in wanted)
            else:
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(state)
                item.setSelected(page in wanted)
        if self.view is not None:
            self.view.clearSelection()
            for page in wanted:
                item = self.rows.get(page)
                if item is not None:
                    item.setSelected(True)
        _APP.processEvents()


# ---------------------------------------------------------------------------
# Qt end-to-end tests
# ---------------------------------------------------------------------------


class BilibiliPartsWindowTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="bili-parts-ui-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        SyntheticVideoJob.reset()
        StubPanEngine.data_root = self.root
        self.windows = []

    def tearDown(self):
        for window in reversed(self.windows):
            self._close(window)
        SyntheticVideoJob.reset()

    def make_window(self):
        patches = [
            mock.patch.object(main_module, "DownloadJob", SyntheticVideoJob),
            mock.patch.object(link_page_module, "DownloadJob", SyntheticVideoJob),
            mock.patch.object(video_queue_module, "DownloadJob", SyntheticVideoJob),
            mock.patch.object(main_module, "PanPage", _patched_pan_page()),
        ]
        for patcher in patches:
            patcher.start()
        try:
            window = main_module.VideoWindow()
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        self.windows.append(window)
        return window

    def _close(self, window):
        try:
            if window.video_queue.current is not None:
                window.video_queue.shutdown()
                wait_until(lambda: window.video_queue.current is None, 1.0)
            window.close()
        finally:
            _APP.processEvents()
            try:
                window.video_queue.lock.unlock()
            except Exception:
                pass
            window.deleteLater()
            _APP.processEvents()

    def parse(self, window, text):
        page = window.link_page
        page.text.setPlainText(text)
        page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not page.parsing and not page.job.active),
            f"parse did not finish: {[entry['status'] for entry in page.entries]}",
        )
        return page.entries

    def select_entry(self, window, index):
        page = window.link_page
        entry = page.entries[index]
        page.items.setCurrentItem(entry["row"])
        page.show_detail(entry)
        return entry

    def entry_parts(self, page, entry):
        parts = entry.get("parts")
        if isinstance(parts, list) and parts:
            return parts
        selector = PartSelector(page, [item["page"] for item in MULTI_PARTS])
        if selector.available():
            return [
                {"page": item, "title": "", "url": ""}
                for item in sorted(selector.rows)
            ]
        return []

    @staticmethod
    def selector(page, pages):
        return PartSelector(page, pages)

    @staticmethod
    def all_starts(window):
        starts = []
        for job in SyntheticVideoJob.instances:
            starts.extend(job.starts)
        return starts

    def download_starts(self, window):
        return [start for start in self.all_starts(window)
                if start["operation"] == "download"]

    def wait_terminal(self, window, tasks=None):
        # VideoQueue replaces a task dict on every transition, so the wait
        # must re-read the live table instead of holding snapshots.
        ids = [
            task["id"]
            for task in (tasks or window.video_queue.tasks).values()
        ]

        def done():
            if any(job.active for job in SyntheticVideoJob.instances):
                return False
            if window.video_queue.current is not None:
                return False
            live = [window.video_queue.tasks.get(task_id, {}) for task_id in ids]
            return bool(live) and all(
                task.get("status") in {"completed", "failed", "cancelled", "paused"}
                for task in live
            )

        self.assertTrue(
            wait_until(done),
            [(window.video_queue.tasks.get(task_id, {}).get("name"),
              window.video_queue.tasks.get(task_id, {}).get("status"))
             for task_id in ids],
        )

    def task_pages(self, window):
        return sorted(
            page_of(task["url"])
            for task in window.video_queue.tasks.values()
            if task.get("url")
        )

    def enqueue_parts(self, window, url, pages, *, entry_index=0):
        page = window.link_page
        entries = self.parse(window, url)
        self.assertLess(entry_index, len(entries))
        entry = self.select_entry(window, entry_index)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        expected = sorted(item["page"] for item in fixture_for_url(url)["parts"])
        selector = self.selector(page, expected)
        self.assertTrue(selector.available(), "no multi-part selector was exposed")
        self.assertEqual(
            selector.selected_pages(), [1],
            "a URL without p must default to P1",
        )
        selector.select(pages)
        self.assertEqual(selector.selected_pages(), sorted(pages))
        page.directory.setText(str(self.downloads))
        self.assertTrue(page.add_button.isEnabled(), page.detail_message.text())
        page.add_button.click()
        self.assertFalse(
            any(page_of(start["url"]) == 1 and 1 not in pages
                for start in self.download_starts(window)
                if start["url"].startswith("https://www.bilibili.com")),
            "a part that was not selected was downloaded",
        )
        self.wait_terminal(window)
        return entry

    # -- plain single video keeps the old protocol -------------------------
    def test_unified_entry_still_parses_a_plain_single_video_with_inspect(self):
        window = self.make_window()
        entries = self.parse(window, PLAIN_URL)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        self.assertEqual(entry["title"], PLAIN_TITLE)
        operations = [start["operation"] for start in window.link_page.job.starts]
        self.assertEqual(operations, ["inspect"])
        self.assertEqual(entry.get("parts"), [])

        self.select_entry(window, 0)
        window.link_page.directory.setText(str(self.downloads))
        window.link_page.quality.setCurrentIndex(
            window.link_page.quality.findData(720)
        )
        window.link_page.add_button.click()
        self.wait_terminal(window)
        task = next(iter(window.video_queue.tasks.values()))
        self.assertEqual(task["url"], PLAIN_URL)
        self.assertEqual(task["height"], 720)
        self.assertEqual(task["status"], "completed")

    def test_optional_season_keeps_single_video_and_queue_separate(self):
        original = SyntheticVideoJob._emit
        def emit(job, payload):
            if "parts" in payload:
                payload["season"] = [{"url": f"https://www.bilibili.com/video/{vid}", "title": vid}
                                     for vid in (SINGLE_ID, MULTI_ID)]
            original(job, payload)
        with mock.patch.object(SyntheticVideoJob, "_emit", emit):
            window = self.make_window()
            page = window.link_page
            self.parse(window, f"https://www.bilibili.com/video/{SINGLE_ID}/")
            entry = self.select_entry(window, 0)
            self.assertFalse(page.season_button.isHidden())
            page.quality.setCurrentIndex(page.quality.findData(720))
            page.season_button.click()
            self.assertEqual(page.collection_tree.topLevelItemCount(), 2)
            self.assertFalse(entry["checked_indexes"])
            page.season_button.click()
            self.assertEqual(entry["mode"], "single")
            self.assertEqual(page.quality.currentData(), 720)
            self.assertFalse(window.video_queue.tasks)
            page.directory.setText(str(self.downloads))
            page.season_button.click()
            page.collection_tree.topLevelItem(1).setCheckState(0, Qt.CheckState.Checked)
            page.add_button.click()
            self.wait_terminal(window)
            tasks = list(window.video_queue.tasks.values())
            self.assertEqual(len(tasks), 1)
            self.assertIn(MULTI_ID, tasks[0]["url"])
            self.assertEqual(tasks[0]["status"], "completed")

    def test_list_transport_failure_only_falls_back_for_first_part(self):
        original = SyntheticVideoJob._run
        def offline(job, operation, url, directory, height):
            if operation == "inspect_parts":
                return job._emit({"kind": "error", "text": "offline", "try_single": True})
            return original(job, operation, url, directory, height)
        with mock.patch.object(SyntheticVideoJob, "_run", offline):
            window = self.make_window()
            base = f"https://www.bilibili.com/video/{MULTI_ID}/"
            entry = self.parse(window, base + "?vd_source=abc")[0]
            self.assertEqual(entry["status"], "ready")
            self.assertEqual(entry["enqueue_url"], base + "?p=1")
            self.assertTrue(entry["heights"])
            entry = self.parse(window, base + "?p=2")[0]
            self.assertEqual(entry["status"], "failed")
            self.assertEqual(window.link_page.job.starts[-1]["operation"], "inspect_parts")

    def test_single_part_bilibili_video_keeps_the_quality_flow(self):
        window = self.make_window()
        page = window.link_page
        entries = self.parse(window, f"https://www.bilibili.com/video/{SINGLE_ID}/")
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        operations = [start["operation"] for start in page.job.starts]
        self.assertEqual(operations, ["inspect_parts", "inspect"])
        self.assertIn("p=1", page.job.starts[1]["url"])
        self.assertFalse(page.quality.isHidden())
        self.assertGreater(page.quality.count(), 1)

        page.directory.setText(str(self.downloads))
        page.quality.setCurrentIndex(page.quality.findData(720))
        page.add_button.click()
        self.wait_terminal(window)
        task = next(iter(window.video_queue.tasks.values()))
        self.assertEqual(page_of(task["url"]), 1)
        self.assertEqual(task["height"], 720)
        self.assertEqual(task["status"], "completed")

    def test_b23_and_non_video_pages_keep_the_single_video_route(self):
        for url in (
            "https://b23.tv/AbCdEf",
        ):
            with self.subTest(url=url):
                window = self.make_window()
                entries = self.parse(window, url)
                self.assertEqual(len(entries), 1)
                entry = entries[0]
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                operations = [start["operation"] for start in window.link_page.job.starts]
                self.assertEqual(operations, ["inspect"], url)
                self.assertEqual(entry.get("parts"), [])

    # -- direct p=2 --------------------------------------------------------
    def test_p2_input_returns_all_parts_and_preselects_p2(self):
        window = self.make_window()
        page = window.link_page
        url = canonical_part_url(MULTI_ID, 2)
        entries = self.parse(window, url)
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        self.assertTrue(
            any(start["operation"] == "inspect_parts" for start in page.job.starts),
            [start["operation"] for start in page.job.starts],
        )
        parts = self.entry_parts(page, entry)
        self.assertEqual([part["page"] for part in parts], [1, 2, 3])
        selector = self.selector(page, [1, 2, 3])
        self.assertTrue(selector.available(), "no multi-part selector was exposed")
        self.assertEqual(
            selector.selected_pages(), [2],
            "the requested page must be the only default selection",
        )

        page.directory.setText(str(self.downloads))
        page.add_button.click()
        self.wait_terminal(window)
        self.assertEqual(self.task_pages(window), [2])
        for task in window.video_queue.tasks.values():
            if task.get("height") is not None:
                self.assertIn(task["height"], PART_HEIGHTS[2])
                self.assertTrue(
                    any(start["operation"] == "inspect"
                        and page_of(start["url"]) == 2
                        for start in page.job.starts),
                    "a concrete height for P2 must come from inspecting P2",
                )

    # -- multi-select P2 + P3 only ----------------------------------------
    def test_only_p2_and_p3_are_enqueued_and_p1_is_never_fetched(self):
        window = self.make_window()
        entry = self.enqueue_parts(window, f"https://www.bilibili.com/video/{MULTI_ID}/", [2, 3])
        self.assertEqual(entry["status"], "queued")
        self.assertEqual(self.task_pages(window), [2, 3])
        tasks = sorted(window.video_queue.tasks.values(), key=lambda task: page_of(task["url"]))
        self.assertEqual([task["status"] for task in tasks], ["completed", "completed"])
        for task in tasks:
            self.assertTrue(Path(task["filePath"]).is_file())
            if task.get("height") is not None:
                page_no = page_of(task["url"])
                self.assertIn(task["height"], PART_HEIGHTS[page_no])
                self.assertTrue(
                    any(start["operation"] == "inspect"
                        and page_of(start["url"]) == page_no
                        for start in window.link_page.job.starts),
                    f"P{page_no} height was not inspected on P{page_no}",
                )

    # -- same titles -------------------------------------------------------
    def test_parts_with_the_same_title_stay_distinguishable(self):
        window = self.make_window()
        self.enqueue_parts(window, f"https://www.bilibili.com/video/{SAME_ID}/", [2, 3])
        tasks = sorted(window.video_queue.tasks.values(), key=lambda task: page_of(task["url"]))
        self.assertEqual([page_of(task["url"]) for task in tasks], [2, 3])
        names = [task["name"] for task in tasks]
        self.assertNotEqual(names[0], names[1], names)
        for task in tasks:
            page_no = page_of(task["url"])
            self.assertRegex(
                task["name"],
                rf"(?i)(?:^|[^0-9])p?\s*{page_no}(?:[^0-9]|$)",
                f"task name does not identify P{page_no}: {task['name']!r}",
            )
        paths = [task["filePath"] for task in tasks]
        self.assertEqual(len(set(paths)), 2)
        for path in paths:
            self.assertTrue(Path(path).is_file())

    def test_long_overall_title_keeps_part_numbers_in_queue_and_history(self):
        self.assertGreater(len(LONG_TITLE), 160)
        window = self.make_window()
        self.enqueue_parts(window, f"https://www.bilibili.com/video/{LONG_ID}/", [2, 3])
        tasks = sorted(
            window.video_queue.tasks.values(), key=lambda task: page_of(task["url"])
        )
        self.assertEqual([page_of(task["url"]) for task in tasks], [2, 3])
        names = [task["name"] for task in tasks]
        self.assertNotEqual(names[0], names[1], names)
        for task in tasks:
            page_no = page_of(task["url"])
            self.assertRegex(
                task["name"],
                rf"(?i)(?:^|[^0-9])p?\s*{page_no}(?:[^0-9]|$)",
                f"truncated task name lost P{page_no}: {task['name']!r}",
            )
            row = window.queue.rows[("video", task["id"])][1]
            self.assertRegex(
                row.text(0),
                rf"(?i)(?:^|[^0-9])p?\s*{page_no}(?:[^0-9]|$)",
                f"queue row lost P{page_no}: {row.text(0)!r}",
            )

        records = window.history.search(source="video")
        self.assertEqual(len(records), 2, [record.title for record in records])
        titles = [record.title for record in records]
        self.assertNotEqual(titles[0], titles[1], titles)
        for record in records:
            page_no = page_of(record.reopen_url)
            self.assertRegex(
                record.title,
                rf"(?i)(?:^|[^0-9])p?\s*{page_no}(?:[^0-9]|$)",
                f"history title lost P{page_no}: {record.title!r}",
            )

        window.history_page.refresh()
        self.assertEqual(window.history_page.items.topLevelItemCount(), 2)
        shown = [
            window.history_page.items.topLevelItem(index).text(0)
            for index in range(window.history_page.items.topLevelItemCount())
        ]
        for page_no in (2, 3):
            self.assertTrue(
                any(
                    re.search(rf"(?i)(?:^|[^0-9])p?\s*{page_no}(?:[^0-9]|$)", text)
                    for text in shown
                ),
                f"history page lost P{page_no}: {shown}",
            )

    # -- malformed / out-of-range p ---------------------------------------
    def test_bad_p_is_never_silently_treated_as_p1(self):
        for suffix in ("?p=abc", "?p=0", "?p=99", "?p=-1"):
            with self.subTest(suffix=suffix):
                window = self.make_window()
                page = window.link_page
                url = f"https://www.bilibili.com/video/{MULTI_ID}/{suffix}"
                entries = self.parse(window, url)
                entry = self.select_entry(window, 0)
                if entry["status"] == "failed":
                    self.assertFalse(
                        any(start["operation"] == "download" and page_of(start["url"]) == 1
                            for start in self.all_starts(window)),
                        "a failed parse still attempted to download P1",
                    )
                    continue
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                selector = self.selector(page, [1, 2, 3])
                self.assertTrue(selector.available())
                self.assertNotEqual(
                    selector.selected_pages(), [1],
                    f"{suffix} silently selected P1",
                )
                # The user can still choose a real page explicitly.
                selector.select([2])
                page.directory.setText(str(self.downloads))
                page.add_button.click()
                self.wait_terminal(window)
                self.assertEqual(self.task_pages(window), [2])

    # -- independent failure and retry ------------------------------------
    def test_one_part_failure_leaves_the_other_part_and_can_be_retried(self):
        window = self.make_window()
        SyntheticVideoJob.fail_once_pages.add((MULTI_ID, 2))
        self.enqueue_parts(window, f"https://www.bilibili.com/video/{MULTI_ID}/", [2, 3])
        tasks = sorted(window.video_queue.tasks.values(), key=lambda task: page_of(task["url"]))
        statuses = {page_of(task["url"]): task["status"] for task in tasks}
        self.assertEqual(statuses, {2: "failed", 3: "completed"})
        failed = next(task for task in tasks if page_of(task["url"]) == 2)
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed.get("error"))

        window.video_queue.retry(failed["id"])
        self.assertTrue(
            wait_until(lambda: window.video_queue.tasks[failed["id"]]["status"] == "completed"),
            window.video_queue.tasks[failed["id"]],
        )
        self.assertEqual(
            window.video_queue.tasks[failed["id"]]["filePath"],
            str(self.downloads / f"{MULTI_ID}_p2.mp4"),
        )
        other = next(task for task in window.video_queue.tasks.values()
                     if page_of(task["url"]) == 3)
        self.assertEqual(other["status"], "completed")

    def test_partial_enqueue_failure_keeps_only_the_failed_part_retryable(self):
        window = self.make_window()
        page = window.link_page
        self.parse(window, f"https://www.bilibili.com/video/{MULTI_ID}/")
        self.select_entry(window, 0)
        selector = self.selector(page, [1, 2, 3])
        self.assertTrue(selector.available())
        selector.select([2, 3])
        page.directory.setText(str(self.downloads))

        error_text = "模拟写入失败：任务记录不可写。"
        queue = window.video_queue
        original_commit = queue.commit_task
        state = {"fail_p2": True}

        def flaky_commit(task):
            if page_of(task.get("url")) == 2 and state["fail_p2"]:
                state["fail_p2"] = False
                queue.report_error(error_text)
                return False
            return original_commit(task)

        queue.commit_task = flaky_commit
        page.add_button.click()
        self.wait_terminal(window)
        self.assertEqual(self.task_pages(window), [3], "P2 should not be in the queue")
        self.assertIn(
            error_text, page.notice.text(),
            "the real enqueue error was cleared by the later P3 success: "
            f"{page.notice.text()!r}",
        )

        # Only the failed part is still pending; retrying must not duplicate P3.
        page.add_button.click()
        self.wait_terminal(window)
        tasks = sorted(
            window.video_queue.tasks.values(), key=lambda task: page_of(task["url"])
        )
        self.assertEqual([page_of(task["url"]) for task in tasks], [2, 3])
        self.assertEqual(
            len([task for task in tasks if page_of(task["url"]) == 3]), 1,
            "the already accepted P3 was enqueued again",
        )
        self.assertEqual(
            {task["status"] for task in tasks}, {"completed"},
            [(task["name"], task["status"]) for task in tasks],
        )
        for task in tasks:
            self.assertTrue(Path(task["filePath"]).is_file())

        records = window.history.search(source="video")
        self.assertEqual(len(records), 2, [record.title for record in records])
        self.assertEqual(
            {page_of(record.reopen_url) for record in records}, {2, 3}
        )
        self.assertEqual([len(record.files) for record in records], [1, 1])

    # -- restart: queue + history readable, p-aware reopen -----------------
    def test_queue_and_history_survive_a_restart_and_p2_can_be_reopened(self):
        window = self.make_window()
        self.enqueue_parts(window, f"https://www.bilibili.com/video/{MULTI_ID}/", [2, 3])
        first_ids = {page_of(task["url"]): task["id"]
                     for task in window.video_queue.tasks.values()}
        first_paths = {page_of(task["url"]): task["filePath"]
                       for task in window.video_queue.tasks.values()}
        self._close(window)
        self.windows.remove(window)

        window = self.make_window()
        self.assertEqual(
            {page_of(task["url"]) for task in window.video_queue.tasks.values()},
            {2, 3},
        )
        self.assertEqual(
            {page_of(task["url"]): task["status"]
             for task in window.video_queue.tasks.values()},
            {2: "completed", 3: "completed"},
        )
        for page_no, path in first_paths.items():
            self.assertTrue(Path(path).is_file())
            self.assertEqual(
                window.video_queue.tasks[first_ids[page_no]]["filePath"], path
            )

        records = window.history.search(source="video")
        recorded_paths = {
            str(file.path)
            for entry in records
            for file in entry.files
        }
        self.assertEqual(recorded_paths, set(first_paths.values()),
                         "completed part files were not readable from history")
        reopen_pages = {
            page_of(entry.reopen_url)
            for entry in records
            if entry.reopen_url
            and entry.reopen_url.startswith("https://www.bilibili.com/video/")
        }
        self.assertEqual(reopen_pages, {2, 3},
                         [entry.reopen_url for entry in records])

        # A stored part address reopens the same set with that page selected.
        p2 = canonical_part_url(MULTI_ID, 2)
        window.reopen_history("video", p2)
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active),
            "history reopen did not finish",
        )
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        selector = self.selector(window.link_page, [1, 2, 3])
        self.assertTrue(selector.available())
        self.assertEqual(selector.selected_pages(), [2])

    # -- standalone video page --------------------------------------------
    def test_video_page_still_downloads_a_plain_single_video(self):
        window = self.make_window()
        window.url.setText(PLAIN_URL)
        window.inspect_button.click()
        self.assertTrue(wait_until(lambda: not window.job.active))
        self.assertEqual(window.title.text(), PLAIN_TITLE)
        window.directory.setText(str(self.downloads))
        window.quality.setCurrentIndex(window.quality.findData(720))
        window.download_button.click()
        self.wait_terminal(window)
        task = next(iter(window.video_queue.tasks.values()))
        self.assertEqual(task["url"], PLAIN_URL)
        self.assertEqual(task["status"], "completed")

    def test_video_page_still_accepts_a_direct_part_address(self):
        window = self.make_window()
        url = canonical_part_url(MULTI_ID, 2)
        window.url.setText(url)
        window.inspect_button.click()
        self.assertTrue(wait_until(lambda: not window.job.active))
        self.assertIn("第二集", window.title.text())
        window.directory.setText(str(self.downloads))
        window.quality.setCurrentIndex(window.quality.findData(720))
        window.download_button.click()
        self.wait_terminal(window)
        task = next(iter(window.video_queue.tasks.values()))
        self.assertEqual(task["url"], url)
        self.assertEqual(page_of(task["url"]), 2)
        self.assertEqual(task["status"], "completed")
        self.assertIn("_p2", Path(task["filePath"]).name)


def _patched_pan_page():
    """Build a PanPage factory that uses the stub engine (no pan-engine.exe)."""
    import link_downloader.pan_page as pan_page_module

    def build(download_dir, parent=None):
        return pan_page_module.PanPage(
            download_dir, parent, engine=StubPanEngine(download_dir, parent)
        )

    return build


if __name__ == "__main__":
    unittest.main()
