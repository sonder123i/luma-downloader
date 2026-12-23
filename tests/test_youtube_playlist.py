"""Offline acceptance suite for public YouTube playlists (#68).

Scope: public ``/playlist?list=...`` pages on ``youtube.com``,
``www.youtube.com`` and ``m.youtube.com`` only.  No test in this file touches
the real network: the video worker runs in a subprocess whose ``yt_dlp``
package is replaced by a synthetic fixture, and the Qt tests replace the video
worker and the pan engine with in-process doubles.

Contract under test
-------------------
* Only an explicit ``/playlist?list=<id>`` address on one of the three public
  hosts triggers playlist discovery.  The host is exact, the path is complete,
  exactly one non-empty ``list`` value is accepted, and credentials, a
  non-default port or a look-alike host keep the ordinary single-video route.
  Tracking parameters are dropped; the canonical address is
  ``https://www.youtube.com/playlist?list=<id>``.
* ``watch?v=...&list=...`` and ``youtu.be/<id>`` remain single videos and are
  never expanded.  Mix playlists, account-only lists, channel pages and Watch
  Later keep their old route as well.
* The worker accepts the standalone JSON-line operation
  ``inspect_youtube_playlist`` and answers ``{title: str, entries: [{index:
  int, title: str, url: str}]}``.  ``index`` is consecutive from 1 in site
  order, ``url`` is a canonical HTTPS single-video address
  ``https://www.youtube.com/watch?v=<id>``.  Duplicate video ids collapse to
  their first position, and entries carrying an explicit private, deleted or
  unavailable signal are skipped.
* Discovery uses the pinned yt-dlp in metadata-only flat playlist mode
  (``download=False``), traverses a bounded number of entries and uses an
  over-limit probe to tell a truncated list from a complete one.  It never
  extracts a single entry, never follows a nested playlist and never
  downloads.  An empty list, an inaccessible list and an oversized list each
  produce a readable outcome; extraction errors, later-page errors and
  clearly incomplete pagination are errors rather than a shortened success.
* The unified entry lists playlist entries unchecked; only checked entries
  are queued, each as its own single-video task using the canonical watch
  address.  A partial enqueue failure stays retryable without duplicating the
  accepted entries.  History keeps the canonical playlist address and one
  completed file per queued entry, with the SQLite schema unchanged.
* The existing ``inspect``/``download`` guard (``noplaylist``) and every other
  platform route stay as they are.

Production code is intentionally not imported for mutation; where the
implementation has not landed yet the tests are red, not lenient.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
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
from link_downloader import download_job as download_job_module  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadYouTubePlaylistTest")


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
# Address helpers
# ---------------------------------------------------------------------------


def pl_id(seed):
    """Return a 34-character alphanumeric playlist id (PL + 32 characters)."""
    return "PL" + (seed + "0123456789abcdefghijklmnopqrstuvwxyz")[:32]


def vid_id(seed):
    """Return an 11-character synthetic video id."""
    return (seed + "0000000000")[:11]


def watch_url(vid):
    return f"https://www.youtube.com/watch?v={vid}"


def playlist_url(pid, *, host="www.youtube.com", scheme="https", extra=""):
    suffix = ("&" + extra) if extra else ""
    return f"{scheme}://{host}/playlist?list={pid}{suffix}"


def playlist_identity(url):
    """Return the list id of a canonical public playlist address, else None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or (parts.hostname or "").lower() != "www.youtube.com":
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if port is not None or parts.fragment:
        return None
    if parts.path not in ("/playlist", "/playlist/"):
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    if set(query) != {"list"} or len(query["list"]) != 1:
        return None
    value = query["list"][0]
    if not value or not re.fullmatch(r"[0-9A-Za-z_-]{10,64}", value):
        return None
    return value


def watch_identity(url):
    """Return the video id of a canonical single-video address, else None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or (parts.hostname or "").lower() != "www.youtube.com":
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if port is not None or parts.fragment:
        return None
    if parts.path not in ("/watch", "/watch/"):
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    if set(query) != {"v"} or len(query["v"]) != 1:
        return None
    value = query["v"][0]
    if not re.fullmatch(r"[0-9A-Za-z_-]{11}", value):
        return None
    return value


# ---------------------------------------------------------------------------
# Worker fixtures: real worker, synthetic yt-dlp, no network
# ---------------------------------------------------------------------------

W_MAIN = pl_id("workermain")
W_MAIN_TITLE = "公开播放列表甲"
W_MAIN_VIDS = (vid_id("vmain1"), vid_id("vmain2"), vid_id("vmain3"))

W_DUP = pl_id("workerdup")
W_DUP_TITLE = "去重播放列表乙"
W_DUP_KEEP_A = vid_id("vdupa")
W_DUP_KEEP_B = vid_id("vdupb")
W_DUP_PRIVATE = vid_id("vpriv")
W_DUP_DELETED = vid_id("vdele")
W_DUP_UNAVAILABLE = vid_id("vunav")

W_NEST = pl_id("workernest")
W_NEST_TITLE = "嵌套隔离丙"
W_NEST_INNER = pl_id("inner")
W_NEST_VIDS = (vid_id("vnest1"), vid_id("vnest2"))

W_EMPTY = pl_id("workerempty")
W_EMPTY_TITLE = "空播放列表丁"

W_SHORT = pl_id("workershort")
W_SHORT_TITLE = "缺页播放列表戊"

W_FAIL = pl_id("workerfail")
W_FAIL_TITLE = "失败播放列表己"

W_HUGE = pl_id("workerhuge")
W_HUGE_TITLE = "超限播放列表庚"

W_NOCOUNT = pl_id("workernocount")
W_NOCOUNT_TITLE = "无计数播放列表辛"
W_NOID = pl_id("workernoid")
W_NOID_TITLE = "无标识播放列表壬"
W_LOOP = pl_id("workerloop")
W_LOOP_TITLE = "分页循环播放列表癸"
W_OTHERID = pl_id("workerotherid")
W_OTHERID_TITLE = "错配播放列表子"
W_RETURNED = pl_id("returnedother")

WORKER_PLAYLISTS = {
    W_MAIN: {
        "title": W_MAIN_TITLE,
        "count": 3,
        "entries": [
            {"id": W_MAIN_VIDS[0], "title": "第一集"},
            {"id": W_MAIN_VIDS[1], "title": "第二集"},
            {"id": W_MAIN_VIDS[2], "title": "第三集"},
        ],
    },
    W_DUP: {
        "title": W_DUP_TITLE,
        "count": 6,
        "entries": [
            {"id": W_DUP_KEEP_A, "title": "保留甲"},
            # Same id again, with a tracking suffix: must collapse.
            {"id": W_DUP_KEEP_A, "title": "重复甲", "url_suffix": "&t=42"},
            {"id": W_DUP_PRIVATE, "title": "[Private video]",
             "availability": "private"},
            {"id": W_DUP_DELETED, "title": "[Deleted video]",
             "availability": "unavailable"},
            {"id": W_DUP_UNAVAILABLE, "title": "[Unavailable video]",
             "availability": "unavailable"},
            {"id": W_DUP_KEEP_B, "title": "保留乙"},
        ],
    },
    W_NEST: {
        "title": W_NEST_TITLE,
        "count": 3,
        "entries": [
            {"id": W_NEST_VIDS[0], "title": "外层一"},
            {"nested_playlist": W_NEST_INNER, "title": "嵌套列表"},
            {"id": W_NEST_VIDS[1], "title": "外层二"},
        ],
    },
    W_EMPTY: {"title": W_EMPTY_TITLE, "count": 0, "entries": []},
    # Two entries were returned but the list advertises five: an incomplete
    # page set must not be presented as a complete list.
    W_SHORT: {
        "title": W_SHORT_TITLE,
        "count": 5,
        "entries": [
            {"id": vid_id("vshort1"), "title": "缺页一"},
            {"id": vid_id("vshort2"), "title": "缺页二"},
        ],
    },
    W_FAIL: {
        "title": W_FAIL_TITLE,
        "count": 3,
        "entries": [],
        "error": "Unable to download playlist page: HTTP Error 500",
    },
    W_HUGE: {
        "title": W_HUGE_TITLE,
        "count": 20000,
        "generated": {"count": 20000, "prefix": "vhuge", "title": "超限"},
    },
    # The pinned extractor does not always advertise a total count; that alone
    # is not evidence of a shortened list.
    W_NOCOUNT: {
        "title": W_NOCOUNT_TITLE,
        "omit_count": True,
        "entries": [
            {"id": vid_id("vnocount1"), "title": "无计数一"},
            {"id": vid_id("vnocount2"), "title": "无计数二"},
        ],
    },
    # An info dict without an id is accepted; only a *different* id is a
    # contradiction.
    W_NOID: {
        "title": W_NOID_TITLE,
        "count": 2,
        "omit_id": True,
        "entries": [
            {"id": vid_id("vnoid1"), "title": "无标识一"},
            {"id": vid_id("vnoid2"), "title": "无标识二"},
        ],
    },
    # The advertised count matches the rows, so only the extractor's feed-loop
    # report can tell that the list stopped early.
    W_LOOP: {
        "title": W_LOOP_TITLE,
        "count": 2,
        "pagination_loop": True,
        "entries": [
            {"id": vid_id("vloop1"), "title": "循环一"},
            {"id": vid_id("vloop2"), "title": "循环二"},
        ],
    },
    # The extractor names another playlist than the requested one.
    W_OTHERID: {
        "title": W_OTHERID_TITLE,
        "count": 1,
        "returned_id": W_RETURNED,
        "entries": [{"id": vid_id("vother1"), "title": "错配一"}],
    },
}


FAKE_YTDLP_INIT = '''\
import json
import os
from urllib.parse import parse_qs, urlsplit

from .utils import DownloadError

FIXTURES_PATH = os.environ.get("FAKE_YT_FIXTURES", "")
LOG_PATH = os.environ.get("FAKE_YT_LOG", "")
_FIXTURES = None


def _fixtures():
    global _FIXTURES
    if _FIXTURES is None:
        with open(FIXTURES_PATH, encoding="utf-8") as handle:
            _FIXTURES = json.load(handle)
    return _FIXTURES


def _log(payload):
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + chr(10))


def _positive(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            return int(text)
    return None


def _bound(params):
    limit = _positive(params.get("playlistend"))
    if limit is not None:
        return limit
    items = params.get("playlist_items")
    if isinstance(items, str):
        text = items.strip()
        if ":" in text:
            return _positive(text.rsplit(":", 1)[1])
        if "-" in text:
            return _positive(text.rsplit("-", 1)[1])
        return _positive(text)
    return None


def _entry_url(entry):
    url = "https://www.youtube.com/watch?v=" + entry["id"]
    if entry.get("url_suffix"):
        url += entry["url_suffix"]
    return url


def _playlist_entry(entry):
    if entry.get("nested_playlist"):
        inner = entry["nested_playlist"]
        return {
            "_type": "playlist",
            "id": inner,
            "title": entry.get("title", ""),
            "url": "https://www.youtube.com/playlist?list=" + inner,
            "ie_key": "YoutubeTab",
        }
    return {
        "_type": "url",
        "id": entry["id"],
        "title": entry.get("title", ""),
        "url": _entry_url(entry),
        "webpage_url": _entry_url(entry),
        "ie_key": "Youtube",
        "duration": 60,
        "availability": entry.get("availability"),
    }


def _single(url):
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True)
    vid = (query.get("v") or [""])[-1] or parts.path.strip("/") or "singlevid01"
    return {
        "_type": "video",
        "id": vid,
        "title": "单视频 " + vid,
        "webpage_url": url,
        "formats": [
            {"format_id": "137", "height": 1080, "vcodec": "avc1", "ext": "mp4"},
            {"format_id": "136", "height": 720, "vcodec": "avc1", "ext": "mp4"},
        ],
    }


def _extract(url, params):
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    query = parse_qs(parts.query, keep_blank_values=True)
    list_id = (query.get("list") or [""])[-1]
    if path != "/playlist" or not list_id:
        return _single(url)
    fixture = _fixtures()["playlists"].get(list_id)
    if fixture is None:
        raise DownloadError("Unsupported URL: " + url)
    if fixture.get("error"):
        raise DownloadError(fixture["error"])
    limit = _bound(params)
    generated = fixture.get("generated")
    if generated is not None:
        total = int(generated["count"])
        keep = min(total, limit) if limit is not None else total
        raw = [
            {"id": generated["prefix"] + str(number),
             "title": generated["title"] + str(number)}
            for number in range(1, keep + 1)
        ]
        count = int(fixture.get("count", total))
    else:
        source = fixture.get("entries") or []
        keep = min(len(source), limit) if limit is not None else len(source)
        raw = source[:keep]
        count = int(fixture.get("count", len(source)))
    entries = [_playlist_entry(entry) for entry in raw]
    result = {
        "_type": "playlist",
        "id": list_id,
        "title": fixture.get("title", ""),
        "webpage_url": url,
        "original_url": url,
        "entries": entries,
        "__last_playlist_index": len(entries),
    }
    if fixture.get("omit_count"):
        result.pop("playlist_count", None)
    else:
        result["playlist_count"] = count
    if fixture.get("omit_id"):
        result.pop("id", None)
    elif fixture.get("returned_id"):
        result["id"] = fixture["returned_id"]
    if fixture.get("pagination_loop"):
        # The pinned extractor reports this through its debug channel
        # (yt-dlp's write_debug), which is only enabled with ``verbose``; it
        # then returns what it managed to read.
        logger = params.get("logger")
        if logger is not None and params.get("verbose"):
            logger.debug("Detected YouTube feed looping - assuming end of feed.")
    return result


class YoutubeDL:
    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def sanitize_info(self, info, *args, **kwargs):
        return info

    def process_ie_result(self, ie_result, download=True, extra_info=None):
        return ie_result

    def extract_info(self, url, download=True, **kwargs):
        _log({
            "url": url,
            "download": bool(download),
            "params": {
                key: self.params.get(key)
                for key in (
                    "extract_flat", "playlistend", "playlist_items",
                    "noplaylist", "skip_download", "ignoreerrors", "quiet",
                    "verbose",
                )
                if key in self.params
            },
            "param_keys": sorted(self.params),
            "kwargs": sorted(kwargs),
        })
        result = _extract(url, self.params)
        return self.process_ie_result(result, download=download)
'''

FAKE_YTDLP_UTILS = '''\
class DownloadError(Exception):
    pass


class ExtractorError(Exception):
    pass


class UnsupportedError(ExtractorError):
    pass


def sanitize_info(info, *args, **kwargs):
    return info
'''


class WorkerFixtures:
    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="yt-playlist-fake-", dir=_scratch()))
        package = self.directory / "yt_dlp"
        package.mkdir()
        (package / "__init__.py").write_text(FAKE_YTDLP_INIT, encoding="utf-8")
        (package / "utils.py").write_text(FAKE_YTDLP_UTILS, encoding="utf-8")
        (package / "version.py").write_text('__version__ = "2026.11.23"\n', encoding="utf-8")
        self.fixtures = self.directory / "fixtures.json"
        self.fixtures.write_text(
            json.dumps({"playlists": WORKER_PLAYLISTS}, ensure_ascii=False),
            encoding="utf-8",
        )
        self.ytdlp_log = self.directory / "ytdlp.jsonl"

    def cleanup(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def run(self, request, *, timeout=60):
        if self.ytdlp_log.exists():
            self.ytdlp_log.unlink()
        env = dict(os.environ)
        env["PYTHONPATH"] = (
            str(self.directory)
            + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        )
        env["FAKE_YT_FIXTURES"] = str(self.fixtures)
        env["FAKE_YT_LOG"] = str(self.ytdlp_log)
        # The fixture transport is in-process; the system proxy must never see
        # any of it even if a path escapes to a real socket.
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
        if not self.ytdlp_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.ytdlp_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def requested_bound(call):
    """Return the finite entry bound of one extraction call, or None."""
    params = call.get("params") or {}
    for key in ("playlistend", "playlist_items"):
        value = params.get(key)
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, int):
            return value if value > 0 else None
        if isinstance(value, str):
            match = re.search(r"(\d+)\s*$", value)
            if match:
                return int(match.group(1))
    return None


# ---------------------------------------------------------------------------
# Worker protocol tests (inspect_youtube_playlist)
# ---------------------------------------------------------------------------


class WorkerPlaylistProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = WorkerFixtures()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def inspect(self, url, *, timeout=60):
        return self.fixture.run(
            {"operation": "inspect_youtube_playlist", "url": url}, timeout=timeout
        )

    def assert_entries(self, entries, expected):
        self.assertIsInstance(entries, list)
        self.assertEqual(len(entries), len(expected))
        self.assertEqual([item.get("index") for item in entries],
                         list(range(1, len(expected) + 1)))
        for item, (vid, title) in zip(entries, expected):
            self.assertIsInstance(item, dict)
            self.assertIsInstance(item.get("index"), int)
            self.assertNotIsInstance(item.get("index"), bool)
            self.assertIsInstance(item.get("title"), str)
            if title is not None:
                self.assertEqual(item.get("title"), title)
            self.assertEqual(watch_identity(item.get("url")), vid, item.get("url"))

    def test_public_hosts_with_tracking_params_return_canonical_entries(self):
        cases = (
            playlist_url(W_MAIN),
            playlist_url(W_MAIN, host="youtube.com"),
            playlist_url(W_MAIN, host="m.youtube.com"),
            playlist_url(W_MAIN, extra="si=trackingvalue&pp=ygUKdGVzdA%3D%3D"),
        )
        for url in cases:
            with self.subTest(url=url):
                outcome = self.inspect(url)
                self.assertEqual(
                    outcome["kind"], "result", (outcome, self.fixture.last_stderr)
                )
                self.assertEqual(outcome.get("title"), W_MAIN_TITLE)
                self.assert_entries(
                    outcome.get("entries"),
                    [(vid, title) for vid, title in zip(
                        W_MAIN_VIDS, ("第一集", "第二集", "第三集")
                    )],
                )
                calls = self.fixture.calls()
                self.assertTrue(calls, "the playlist was never read")
                self.assertFalse(any(call["download"] for call in calls), calls)
                flat = [call for call in calls if (call.get("params") or {}).get("extract_flat")]
                self.assertTrue(flat, "playlist discovery must use flat extraction")
                for call in calls:
                    self.assertIsNotNone(
                        requested_bound(call),
                        f"playlist traversal is unbounded: {call}",
                    )

    def test_non_playlist_shapes_are_rejected_without_any_extraction(self):
        cases = (
            watch_url(W_MAIN_VIDS[0]) + "&list=" + W_MAIN,
            "https://youtu.be/" + W_MAIN_VIDS[0],
            playlist_url(W_MAIN) + "&list=" + pl_id("second"),
            "https://www.youtube.com/playlist",
            "https://www.youtube.com/playlist?list=",
            "https://www.youtube.com/playlist?list=" + W_MAIN + "&list=",
            "https://www.youtube.com/playlist/extra?list=" + W_MAIN,
            "https://www.youtube.com/playlistx?list=" + W_MAIN,
            "https://www.youtube.com/results?search_query=playlist",
            "https://www.youtube.com/channel/UC1234567890",
            "https://www.youtube.com/",
            "https://music.youtube.com/playlist?list=" + W_MAIN,
            "https://www.youtube.com.evil.test/playlist?list=" + W_MAIN,
            "https://m.youtube.com.evil.test/playlist?list=" + W_MAIN,
            "https://evil.test/www.youtube.com/playlist?list=" + W_MAIN,
            "https://www.youtube.com:8443/playlist?list=" + W_MAIN,
            "https://user:pass@www.youtube.com/playlist?list=" + W_MAIN,
            # A generated Mix and an account-only list are never expanded.
            playlist_url("RD" + "m" * 32),
            playlist_url("WL" + "w" * 32),
            # A list value the pinned extractor would not accept.
            "https://www.youtube.com/playlist?list=PL%21%21%21",
        )
        for url in cases:
            with self.subTest(url=url):
                outcome = self.inspect(url)
                self.assertEqual(outcome["kind"], "error", (url, outcome))
                self.assertTrue(outcome.get("text"), outcome)
                self.assertEqual(
                    self.fixture.calls(), [],
                    f"an unsupported address reached the extractor: {url}",
                )

    def test_entries_follow_site_order_collapse_duplicates_and_skip_unavailable(self):
        outcome = self.inspect(playlist_url(W_DUP))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(outcome.get("title"), W_DUP_TITLE)
        self.assert_entries(
            outcome.get("entries"),
            [(W_DUP_KEEP_A, "保留甲"), (W_DUP_KEEP_B, "保留乙")],
        )

    def test_nested_playlist_is_not_followed_and_no_entry_is_extracted(self):
        url = playlist_url(W_NEST)
        outcome = self.inspect(url)
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(W_NEST_VIDS[0], "外层一"), (W_NEST_VIDS[1], "外层二")],
        )
        calls = self.fixture.calls()
        self.assertTrue(calls)
        for call in calls:
            self.assertEqual(call["url"], url, "a nested entry or single video was extracted")
            self.assertFalse(call["download"], call)

    def test_empty_playlist_is_reported_without_a_crash(self):
        outcome = self.inspect(playlist_url(W_EMPTY))
        if outcome["kind"] == "result":
            self.assertEqual(outcome.get("entries"), [])
        else:
            self.assertEqual(outcome["kind"], "error", outcome)
            self.assertTrue(outcome.get("text"))
            self.assertNotIn("下载引擎发生错误", outcome.get("text", ""))
            self.assertNotIn("Traceback", outcome.get("text", ""))

    def test_incomplete_pagination_is_an_error_not_a_short_list(self):
        outcome = self.inspect(playlist_url(W_SHORT))
        self.assertEqual(outcome["kind"], "error", (outcome, self.fixture.last_stderr))
        self.assertTrue(outcome.get("text"))
        self.assertNotIn("下载引擎发生错误", outcome.get("text", ""))

    def test_absent_playlist_count_is_not_treated_as_incomplete(self):
        outcome = self.inspect(playlist_url(W_NOCOUNT))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(outcome.get("title"), W_NOCOUNT_TITLE)
        self.assert_entries(
            outcome.get("entries"),
            [(vid_id("vnocount1"), "无计数一"), (vid_id("vnocount2"), "无计数二")],
        )
        for call in self.fixture.calls():
            self.assertIsNotNone(requested_bound(call), call)

    def test_absent_info_id_is_allowed_while_a_different_id_is_rejected(self):
        outcome = self.inspect(playlist_url(W_NOID))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(vid_id("vnoid1"), "无标识一"), (vid_id("vnoid2"), "无标识二")],
        )

        outcome = self.inspect(playlist_url(W_OTHERID))
        self.assertEqual(outcome["kind"], "error", (outcome, self.fixture.last_stderr))
        text = outcome.get("text") or ""
        self.assertTrue(text)
        self.assertNotIn("下载引擎发生错误", text)
        self.assertRegex(text, r"不同|不一致|另一个|检查链接")

    def test_feed_loop_report_fails_even_when_the_count_matches(self):
        # The advertised count equals the returned rows, so a success here
        # would mean the extractor's end-of-feed report was ignored.
        outcome = self.inspect(playlist_url(W_LOOP))
        calls = self.fixture.calls()
        self.assertTrue(calls)
        self.assertIs(
            calls[0]["params"].get("verbose"), True,
            "the pinned extractor only emits its end-of-feed report on the "
            f"debug channel: {calls[0]}",
        )
        self.assertEqual(outcome["kind"], "error", (outcome, self.fixture.last_stderr))
        text = outcome.get("text") or ""
        self.assertTrue(text)
        self.assertNotIn("下载引擎发生错误", text)
        self.assertNotIn("Traceback", text)
        self.assertRegex(text, r"不完整|重试|截断|提前结束")

    def test_extraction_failure_is_a_readable_error(self):
        outcome = self.inspect(playlist_url(W_FAIL))
        self.assertEqual(outcome["kind"], "error", (outcome, self.fixture.last_stderr))
        text = outcome.get("text") or ""
        self.assertTrue(text)
        self.assertNotIn("下载引擎发生错误", text)
        self.assertNotIn("Traceback", text)

    def test_oversized_playlist_is_rejected_with_a_bounded_request(self):
        outcome = self.inspect(playlist_url(W_HUGE))
        self.assertEqual(outcome["kind"], "error", (outcome, self.fixture.last_stderr))
        text = outcome.get("text") or ""
        self.assertTrue(text)
        self.assertNotIn("下载引擎发生错误", text)
        self.assertRegex(text, r"超|上限|限制|过多|过大|太长|过长|最大")
        calls = self.fixture.calls()
        self.assertTrue(calls, "the oversized list was never read")
        for call in calls:
            bound = requested_bound(call)
            self.assertIsNotNone(bound, f"unbounded traversal: {call}")
            self.assertLess(bound, 20000, call)
            self.assertFalse(call["download"], call)

    def test_single_video_inspect_keeps_noplaylist_and_does_not_expand(self):
        cases = (
            watch_url(W_MAIN_VIDS[0]) + "&list=" + W_MAIN,
            "https://youtu.be/" + W_MAIN_VIDS[1],
        )
        for url in cases:
            with self.subTest(url=url):
                outcome = self.fixture.run({"operation": "inspect", "url": url})
                self.assertEqual(
                    outcome["kind"], "result", (outcome, self.fixture.last_stderr)
                )
                self.assertEqual(outcome.get("heights"), [1080, 720])
                calls = self.fixture.calls()
                self.assertEqual(len(calls), 1, calls)
                call = calls[0]
                self.assertFalse(call["download"], call)
                self.assertIs(call["params"].get("noplaylist"), True, call)
                self.assertFalse(call["params"].get("extract_flat"), call)

    def test_inspect_on_a_playlist_page_refuses_multiple_videos(self):
        outcome = self.fixture.run(
            {"operation": "inspect", "url": playlist_url(W_MAIN)}
        )
        self.assertEqual(outcome["kind"], "error", (outcome, self.fixture.last_stderr))
        self.assertIn("多个视频", outcome.get("text", ""))
        calls = self.fixture.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertFalse(calls[0]["download"], calls[0])


class DownloadJobPlaylistEntryPointTest(unittest.TestCase):
    def test_start_youtube_playlist_uses_the_standalone_operation(self):
        self.assertTrue(
            hasattr(download_job_module.DownloadJob, "start_youtube_playlist"),
            "DownloadJob has no start_youtube_playlist entry point",
        )

        class RecordingJob(download_job_module.DownloadJob):
            def __init__(self):
                super().__init__()
                self.recorded = []

            def start(self, operation, url, **kwargs):
                self.recorded.append((operation, url, kwargs))

        job = RecordingJob()
        url = playlist_url(W_MAIN)
        job.start_youtube_playlist(url)
        self.assertEqual(job.recorded, [("inspect_youtube_playlist", url, {})])


# ---------------------------------------------------------------------------
# Qt fixtures: synthetic playlist worker and pan engine
# ---------------------------------------------------------------------------

UI_PL = pl_id("uiplaylist")
UI_PL_TITLE = "公开播放列表夹具"
UI_PL_VIDS = (vid_id("vuione"), vid_id("vuitwo"), vid_id("vuithree"))
UI_PL_ENTRIES = (
    {"index": 1, "title": "第一集", "url": watch_url(UI_PL_VIDS[0])},
    {"index": 2, "title": "第二集", "url": watch_url(UI_PL_VIDS[1])},
    {"index": 3, "title": "第三集", "url": watch_url(UI_PL_VIDS[2])},
)

CLEAN_PL = pl_id("uiclean")
CLEAN_PL_TITLE = "清洗播放列表夹具"
CLEAN_PL_ENTRIES = (
    {"index": 1, "title": "保留甲", "url": watch_url(vid_id("vclean1"))},
    {"index": 2, "title": "重复甲", "url": watch_url(vid_id("vclean1"))},
    {"index": 3, "title": "嵌套列表", "url": playlist_url(pl_id("uicleaninner"))},
    {"index": 4, "title": "坏地址", "url": "https://example.test/not-a-video"},
    {"index": 5, "title": "保留乙", "url": watch_url(vid_id("vclean2"))},
)

EMPTY_PL = pl_id("uiempty")
EMPTY_PL_TITLE = "空播放列表夹具"

UI_PLAYLISTS = {
    UI_PL: {"title": UI_PL_TITLE, "entries": UI_PL_ENTRIES},
    CLEAN_PL: {"title": CLEAN_PL_TITLE, "entries": CLEAN_PL_ENTRIES},
    EMPTY_PL: {"title": EMPTY_PL_TITLE, "entries": ()},
}

PLAIN_URL = "https://video.example.test/clip"
PLAIN_TITLE = "普通单视频夹具"
YOUTUBE_SINGLE_TITLE = "YouTube 单视频夹具"
BILIBILI_SINGLE = "BV1Yt4y1b7c1"


def ui_playlist_for_url(url):
    """Return the playlist fixture a strict public playlist URL names."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https":
        return None
    if (parts.hostname or "").lower() not in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        return None
    if parts.username is not None or parts.password is not None or port is not None:
        return None
    if parts.fragment or parts.path not in ("/playlist", "/playlist/"):
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    values = query.get("list")
    if not values or len(values) != 1 or not values[0]:
        return None
    return UI_PLAYLISTS.get(values[0])


class SyntheticVideoJob(QObject):
    """In-process stand-in for DownloadJob with playlist discovery support."""

    progress = Signal(str, object)
    completed = Signal(dict)
    instances = []
    fail_once_videos = set()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []
        self.cancels = 0
        self.active = False
        SyntheticVideoJob.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []
        cls.fail_once_videos = set()

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append(
            {"operation": operation, "url": url,
             "directory": directory, "height": height}
        )
        self.active = True
        QTimer.singleShot(0, self, lambda: self._run(operation, url, directory))

    def start_parts(self, url):
        self.start("inspect_parts", url)

    def start_youtube_playlist(self, url):
        """Mirror DownloadJob.start_youtube_playlist for the entry page."""
        self.start("inspect_youtube_playlist", url)

    def cancel(self):
        self.cancels += 1
        self.active = False

    def _emit(self, payload):
        self.active = False
        self.completed.emit(payload)

    def _run(self, operation, url, directory):
        if operation == "inspect_youtube_playlist":
            fixture = ui_playlist_for_url(url)
            if fixture is None:
                self._emit({"kind": "error", "text": "公开播放列表仅支持 youtube.com 的 /playlist 链接。"})
                return
            self._emit({
                "kind": "result",
                "title": fixture["title"],
                "entries": [
                    {"index": item["index"], "title": item["title"], "url": item["url"]}
                    for item in fixture["entries"]
                ],
            })
            return
        if operation == "inspect_parts":
            if BILIBILI_SINGLE not in url:
                self._emit({"kind": "error", "text": "分 P 列表仅支持 B 站公开视频页面。"})
                return
            self._emit({
                "kind": "result",
                "title": "B 站单视频夹具",
                "parts": [{"page": 1, "title": "唯一片段",
                           "url": f"https://www.bilibili.com/video/{BILIBILI_SINGLE}/?p=1"}],
            })
            return
        if operation == "inspect":
            if "youtube.com" in url or "youtu.be" in url:
                self._emit({"kind": "result", "title": YOUTUBE_SINGLE_TITLE,
                            "heights": [1080, 720]})
                return
            self._emit({"kind": "result", "title": PLAIN_TITLE, "heights": [1080, 720]})
            return

        # download
        if directory is None:
            self._emit({"kind": "error", "text": "下载没有保存目录。"})
            return
        vid = watch_identity(url) or "plain"
        if vid in SyntheticVideoJob.fail_once_videos:
            SyntheticVideoJob.fail_once_videos.discard(vid)
            self._emit({"kind": "error", "text": f"{vid} 模拟下载失败"})
            return
        target = Path(directory) / f"{vid}.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"synthetic-playlist-video")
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


# --- locating the playlist entry list --------------------------------------
#
# The contract fixes behaviour, not widget names.  The helper accepts any
# checkable (or multi-select) list/tree whose rows cover entry numbers 1..N,
# so a reused collection selector or a dedicated playlist list both work.


def iter_tree_items(tree, *, skip_top_level=False):
    roots = [tree.topLevelItem(index) for index in range(tree.topLevelItemCount())]
    if skip_top_level:
        stack = [root.child(index) for root in roots
                 for index in range(root.childCount())]
    else:
        stack = list(roots)
    while stack:
        item = stack.pop()
        yield item
        stack.extend(item.child(index) for index in range(item.childCount()))


def data_index(value, expected):
    if isinstance(value, dict):
        index = value.get("index")
        if isinstance(index, int) and not isinstance(index, bool) and index in expected:
            return index
    elif isinstance(value, (list, tuple)):
        for entry in value:
            index = data_index(entry, expected)
            if index is not None:
                return index
    elif isinstance(value, int) and not isinstance(value, bool) and value in expected:
        return value
    return None


def text_index(texts, expected):
    for text in texts:
        if not isinstance(text, str):
            continue
        match = re.match(r"(?i)^\s*(?:#|第)?\s*(?:p)?\s*0*([1-9][0-9]*)", text)
        if match and int(match.group(1)) in expected:
            return int(match.group(1))
        stripped = text.strip()
        if stripped.isdigit() and int(stripped) in expected:
            return int(stripped)
    return None


class EntrySelector:
    def __init__(self, page, expected_count):
        self.page = page
        self.expected = set(range(1, expected_count + 1))
        self.kind = None
        self.view = None
        self.rows = {}
        candidates = []
        for tree in page.findChildren(QTreeWidget):
            skip_top_level = tree is getattr(page, "items", None)
            rows = self._tree_rows(tree, skip_top_level=skip_top_level)
            if rows:
                candidates.append(("tree", tree, rows))
        for view in page.findChildren(QListWidget):
            rows = self._list_rows(view)
            if rows:
                candidates.append(("list", view, rows))
        candidates.sort(key=lambda item: item[1].isHidden())
        if candidates:
            self.kind, self.view, self.rows = candidates[0]

    def _rows_for(self, items):
        rows = {}
        checkable = False
        for item, texts, roles in items:
            index = None
            for role in roles:
                index = data_index(role, self.expected)
                if index is not None:
                    break
            if index is None:
                index = text_index(texts, self.expected)
            if index is None:
                continue
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                checkable = True
            rows.setdefault(index, item)
        if set(rows) != self.expected or len(rows) != len(self.expected):
            return None
        if not checkable and not self._multi_select(items):
            return None
        return rows

    @staticmethod
    def _multi_select(items):
        for item, _texts, _roles in items:
            if isinstance(item, QTreeWidgetItem):
                view = item.treeWidget()
                single = QTreeWidget.SelectionMode.SingleSelection
            else:
                view = item.listWidget()
                single = QListWidget.SelectionMode.SingleSelection
            if view is not None and view.selectionMode() != single:
                return True
        return False

    def _tree_rows(self, tree, *, skip_top_level=False):
        items = []
        for item in iter_tree_items(tree, skip_top_level=skip_top_level):
            items.append((
                item,
                [item.text(column) for column in range(item.columnCount())],
                [item.data(0, role) for role in (
                    Qt.ItemDataRole.UserRole,
                    Qt.ItemDataRole.UserRole + 1,
                    Qt.ItemDataRole.UserRole + 2,
                )],
            ))
        return self._rows_for(items)

    def _list_rows(self, view):
        items = []
        for number in range(view.count()):
            item = view.item(number)
            items.append((
                item,
                [item.text()],
                [item.data(role) for role in (
                    Qt.ItemDataRole.UserRole,
                    Qt.ItemDataRole.UserRole + 1,
                    Qt.ItemDataRole.UserRole + 2,
                )],
            ))
        return self._rows_for(items)

    def available(self):
        return bool(self.rows)

    def selected_indices(self):
        selected = []
        for index, item in self.rows.items():
            checkable = bool(item.flags() & Qt.ItemFlag.ItemIsUserCheckable)
            if isinstance(item, QTreeWidgetItem):
                checked = item.checkState(0) == Qt.CheckState.Checked
            else:
                checked = item.checkState() == Qt.CheckState.Checked
            if checkable:
                if checked:
                    selected.append(index)
            elif item.isSelected():
                selected.append(index)
        return sorted(selected)

    def title_of(self, index):
        item = self.rows[index]
        if isinstance(item, QTreeWidgetItem):
            for column in range(1, item.columnCount()):
                text = item.text(column).strip()
                if text:
                    return text
            return item.text(0)
        return item.text()

    def select(self, indices):
        wanted = set(indices)
        for index, item in self.rows.items():
            state = Qt.CheckState.Checked if index in wanted else Qt.CheckState.Unchecked
            if isinstance(item, QTreeWidgetItem):
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(0, state)
                item.setSelected(index in wanted)
            else:
                if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    item.setCheckState(state)
                item.setSelected(index in wanted)
        if self.view is not None:
            self.view.clearSelection()
            for index in wanted:
                item = self.rows.get(index)
                if item is not None:
                    item.setSelected(True)
        _APP.processEvents()


def _patched_pan_page():
    import link_downloader.pan_page as pan_page_module

    def build(download_dir, parent=None):
        return pan_page_module.PanPage(
            download_dir, parent, engine=StubPanEngine(download_dir, parent)
        )

    return build


# ---------------------------------------------------------------------------
# Qt end-to-end tests
# ---------------------------------------------------------------------------


class YouTubePlaylistWindowTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="yt-playlist-ui-", dir=_scratch())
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

    def selector(self, page, count):
        return EntrySelector(page, count)

    def all_starts(self, window):
        starts = []
        for job in SyntheticVideoJob.instances:
            starts.extend(job.starts)
        return starts

    def download_starts(self, window):
        return [start for start in self.all_starts(window)
                if start["operation"] == "download"]

    def wait_terminal(self, window, tasks=None):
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

    def playlist_records(self, window):
        return [
            record for record in window.history.search(source="video")
            if playlist_identity(record.reopen_url) is not None
        ]

    # -- explicit playlist URLs --------------------------------------------
    def test_playlist_url_lists_entries_unchecked_and_queues_only_checked(self):
        window = self.make_window()
        page = window.link_page
        url = playlist_url(UI_PL, extra="si=trackingvalue&pp=ygUKdGVzdA%3D%3D")
        entries = self.parse(window, url)
        self.assertEqual(len(entries), 1)
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        self.assertEqual(
            [start["operation"] for start in page.job.starts],
            ["inspect_youtube_playlist"],
            "playlist discovery must not resolve each entry",
        )

        selector = self.selector(page, len(UI_PL_ENTRIES))
        self.assertTrue(selector.available(), "no playlist entry list was exposed")
        self.assertEqual(selector.selected_indices(), [])

        records = self.playlist_records(window)
        self.assertEqual(len(records), 1, [r.reopen_url for r in records])
        self.assertEqual(playlist_identity(records[0].reopen_url), UI_PL)
        self.assertEqual(records[0].title, UI_PL_TITLE)

        # With nothing checked, the add action queues nothing.
        page.directory.setText(str(self.downloads))
        page.add_button.click()
        _APP.processEvents()
        self.assertEqual(window.video_queue.tasks, {})

        selector.select([1, 3])
        page.add_button.click()
        self.wait_terminal(window)
        tasks = list(window.video_queue.tasks.values())
        self.assertEqual(len(tasks), 2, [task["url"] for task in tasks])
        self.assertEqual(
            sorted(watch_identity(task["url"]) for task in tasks),
            sorted([UI_PL_VIDS[0], UI_PL_VIDS[2]]),
        )
        for task in tasks:
            self.assertIsNone(task.get("height"), task)
            self.assertEqual(task["status"], "completed", task)
            self.assertTrue(Path(task["filePath"]).is_file())
        self.assertEqual(entry["status"], "queued", entry.get("message"))
        self.assertEqual(
            [start["operation"] for start in page.job.starts],
            ["inspect_youtube_playlist"],
        )
        self.assertEqual(len(self.download_starts(window)), 2)

    def test_watch_short_link_lookalike_and_ambiguous_list_keep_the_old_route(self):
        cases = (
            watch_url(UI_PL_VIDS[0]) + "&list=" + UI_PL,
            "https://youtu.be/" + UI_PL_VIDS[0],
            "https://www.youtube.com.evil.test/playlist?list=" + UI_PL,
            "https://m.youtube.com.evil.test/playlist?list=" + UI_PL,
            playlist_url(UI_PL) + "&list=" + pl_id("ambiguous"),
            "https://www.youtube.com/playlist",
            "https://www.youtube.com/playlist?list=",
            "https://www.youtube.com/playlist/extra?list=" + UI_PL,
            "https://music.youtube.com/playlist?list=" + UI_PL,
            "https://www.youtube.com:8443/playlist?list=" + UI_PL,
            # Mix and Watch Later addresses keep the single-video route.
            playlist_url("RD" + "m" * 32),
            playlist_url("WL" + "w" * 32),
        )
        for url in cases:
            with self.subTest(url=url):
                window = self.make_window()
                entries = self.parse(window, url)
                self.assertEqual(len(entries), 1)
                entry = self.select_entry(window, 0)
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                operations = [start["operation"] for start in window.link_page.job.starts]
                self.assertNotIn("inspect_youtube_playlist", operations, url)
                self.assertEqual(operations, ["inspect"], url)

    def test_existing_bilibili_and_plain_routes_are_unchanged(self):
        window = self.make_window()
        self.parse(window, f"https://www.bilibili.com/video/{BILIBILI_SINGLE}/")
        operations = [start["operation"] for start in window.link_page.job.starts]
        self.assertEqual(operations, ["inspect_parts", "inspect"])
        self.assertNotIn("inspect_youtube_playlist", operations)

        window = self.make_window()
        self.parse(window, PLAIN_URL)
        operations = [start["operation"] for start in window.link_page.job.starts]
        self.assertEqual(operations, ["inspect"])
        self.assertNotIn("inspect_youtube_playlist", operations)

    def test_nested_and_invalid_entries_are_dropped_and_renumbered(self):
        window = self.make_window()
        page = window.link_page
        self.parse(window, playlist_url(CLEAN_PL))
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        selector = self.selector(page, 2)
        self.assertTrue(selector.available(), "the cleaned list is not 1..2")
        self.assertEqual(selector.title_of(1), "保留甲")
        self.assertEqual(selector.title_of(2), "保留乙")
        # Only the two surviving entries may be queued, each at its canonical
        # single-video address; the nested list and the bad address are gone.
        selector.select([1, 2])
        page.directory.setText(str(self.downloads))
        page.add_button.click()
        self.wait_terminal(window)
        self.assertEqual(
            sorted(watch_identity(task["url"])
                   for task in window.video_queue.tasks.values()),
            sorted([vid_id("vclean1"), vid_id("vclean2")]),
        )

    def test_empty_playlist_shows_a_friendly_state(self):
        window = self.make_window()
        page = window.link_page
        self.parse(window, playlist_url(EMPTY_PL))
        entry = self.select_entry(window, 0)
        self.assertIn(entry["status"], {"failed", "ready"}, entry)
        texts = " ".join(filter(None, (
            entry.get("message") or "",
            page.notice.text(),
            page.detail_message.text(),
        )))
        self.assertTrue(texts.strip(), entry)
        self.assertNotIn("Traceback", texts)
        self.assertNotIn("下载引擎发生错误", texts)
        if entry["status"] == "failed":
            self.assertTrue((entry.get("message") or "").strip(), entry)
        else:
            self.assertRegex(texts, r"没有|空|不可用")
        self.assertFalse(self.selector(page, 1).available())

    def test_partial_enqueue_failure_only_retries_the_missing_entries(self):
        window = self.make_window()
        page = window.link_page
        self.parse(window, playlist_url(UI_PL))
        self.select_entry(window, 0)
        selector = self.selector(page, len(UI_PL_ENTRIES))
        self.assertTrue(selector.available())
        selector.select([1, 2, 3])
        page.directory.setText(str(self.downloads))

        error_text = "模拟写入失败：任务记录不可写。"
        queue = window.video_queue
        original_commit = queue.commit_task
        state = {"fail": True}

        def flaky_commit(task):
            if watch_identity(task.get("url", "")) == UI_PL_VIDS[1] and state["fail"]:
                state["fail"] = False
                queue.report_error(error_text)
                return False
            return original_commit(task)

        queue.commit_task = flaky_commit
        page.add_button.click()
        self.wait_terminal(window)
        self.assertEqual(
            sorted(watch_identity(task["url"])
                   for task in window.video_queue.tasks.values()),
            sorted([UI_PL_VIDS[0], UI_PL_VIDS[2]]),
            "the failed entry should not be in the queue",
        )
        self.assertIn(error_text, page.notice.text())

        # Only the failed entry is still pending; accepted ones are not queued twice.
        page.add_button.click()
        self.wait_terminal(window)
        tasks = list(window.video_queue.tasks.values())
        self.assertEqual(len(tasks), 3, [task["url"] for task in tasks])
        self.assertEqual(
            sorted(watch_identity(task["url"]) for task in tasks),
            sorted(UI_PL_VIDS),
        )
        self.assertEqual({task["status"] for task in tasks}, {"completed"})
        for task in tasks:
            self.assertTrue(Path(task["filePath"]).is_file())

    def test_playlist_history_keeps_canonical_address_and_binds_each_file(self):
        window = self.make_window()
        url = playlist_url(UI_PL, extra="si=trackingvalue")
        self.parse(window, url)
        self.select_entry(window, 0)
        selector = self.selector(window.link_page, len(UI_PL_ENTRIES))
        self.assertTrue(selector.available())
        selector.select([1, 2])
        window.link_page.directory.setText(str(self.downloads))
        window.link_page.add_button.click()
        self.wait_terminal(window)

        records = list(window.history.search(source="video"))
        playlists = [
            record for record in records
            if playlist_identity(record.reopen_url) is not None
        ]
        self.assertEqual(len(playlists), 1, [r.reopen_url for r in records])
        self.assertEqual(playlist_identity(playlists[0].reopen_url), UI_PL)
        self.assertEqual(playlists[0].title, UI_PL_TITLE)

        for vid in UI_PL_VIDS[:2]:
            matches = [
                record for record in records
                if watch_identity(record.reopen_url) == vid
            ]
            self.assertEqual(len(matches), 1, (vid, [(r.reopen_url, r.title) for r in records]))
            self.assertEqual(len(matches[0].files), 1, matches[0])
            task = next(
                task for task in window.video_queue.tasks.values()
                if watch_identity(task["url"]) == vid
            )
            self.assertEqual(str(matches[0].files[0].path), task["filePath"])
            self.assertTrue(Path(matches[0].files[0].path).is_file())

        window.history_page.refresh()
        target = next(
            number for number, record in enumerate(window.history_page.entries)
            if playlist_identity(record.reopen_url) == UI_PL
        )
        window.history_page.items.setCurrentItem(
            window.history_page.items.topLevelItem(target)
        )
        self.assertTrue(window.history_page.reopen_button.isEnabled())
        window.history_page.reopen_button.click()
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active),
            "history reopen did not finish",
        )
        reopened = self.select_entry(window, 0)
        self.assertEqual(reopened["status"], "ready", reopened.get("message"))
        selector = self.selector(window.link_page, len(UI_PL_ENTRIES))
        self.assertTrue(selector.available())
        self.assertEqual(selector.selected_indices(), [])

    def test_restart_keeps_playlist_history_and_completed_entry_files(self):
        window = self.make_window()
        self.parse(window, playlist_url(UI_PL))
        self.select_entry(window, 0)
        selector = self.selector(window.link_page, len(UI_PL_ENTRIES))
        selector.select([1, 2])
        window.link_page.directory.setText(str(self.downloads))
        window.link_page.add_button.click()
        self.wait_terminal(window)
        tasks = {watch_identity(task["url"]): dict(task)
                 for task in window.video_queue.tasks.values()}
        self.assertEqual(set(tasks), {UI_PL_VIDS[0], UI_PL_VIDS[1]})
        self._close(window)
        self.windows.remove(window)

        window = self.make_window()
        for vid, task in tasks.items():
            self.assertTrue(Path(task["filePath"]).is_file())
            self.assertEqual(window.video_queue.tasks[task["id"]]["status"], "completed")
            self.assertEqual(window.video_queue.tasks[task["id"]]["filePath"],
                             task["filePath"])

        records = list(window.history.search(source="video"))
        playlists = [
            record for record in records
            if playlist_identity(record.reopen_url) is not None
        ]
        self.assertEqual(len(playlists), 1, [r.reopen_url for r in records])
        self.assertEqual(playlist_identity(playlists[0].reopen_url), UI_PL)
        recorded = {}
        for record in records:
            vid = watch_identity(record.reopen_url)
            if vid in tasks:
                self.assertEqual(len(record.files), 1, record)
                recorded[vid] = str(record.files[0].path)
        self.assertEqual(recorded, {vid: task["filePath"] for vid, task in tasks.items()})

        window.reopen_history("video", playlists[0].reopen_url)
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active),
            "playlist reopen after restart did not finish",
        )
        reopened = self.select_entry(window, 0)
        self.assertEqual(reopened["status"], "ready", reopened.get("message"))
        self.assertEqual(
            self.selector(window.link_page, len(UI_PL_ENTRIES)).selected_indices(), []
        )

    def test_playlist_flow_does_not_change_the_sqlite_schema(self):
        window = self.make_window()
        database = self.root / "history.sqlite3"
        self.assertTrue(database.is_file(), database)
        schema = "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
        connection = sqlite3.connect(str(database))
        try:
            before = connection.execute(schema).fetchall()
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
        finally:
            connection.close()
        self.parse(window, playlist_url(UI_PL))
        self.select_entry(window, 0)
        self.selector(window.link_page, len(UI_PL_ENTRIES)).select([1])
        window.link_page.directory.setText(str(self.downloads))
        window.link_page.add_button.click()
        self.wait_terminal(window)
        connection = sqlite3.connect(str(database))
        try:
            self.assertEqual(connection.execute(schema).fetchall(), before)
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
                if not row[0].startswith("sqlite_")
            }
        finally:
            connection.close()
        self.assertEqual(version, 2)
        self.assertEqual(tables, {"histories", "task_bindings", "completed_files",
                                  "library_works", "library_versions"})


if __name__ == "__main__":
    unittest.main()
