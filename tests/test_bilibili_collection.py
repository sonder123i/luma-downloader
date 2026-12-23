"""Offline acceptance suite for public Bilibili creator collections (#59).

Scope: public collection pages only.  No test in this file touches the real
network: the video worker runs in a subprocess whose ``urllib`` layer is
replaced by a synthetic fixture (both ``urlopen`` and the opener used by
yt-dlp), and the Qt tests replace the video worker and the pan engine with
in-process doubles.

Contract under test
-------------------
* Only ``space.bilibili.com/<mid>/lists/<sid>`` (no ``type`` or
  ``type=season``) and the legacy
  ``space.bilibili.com/<mid>/channel/collectiondetail?sid=<sid>`` are public
  creator collections.  Host and path are strict, ``mid``/``sid`` are
  positive integers, and every other Bilibili shape (``type=series``, the
  space home, favourites, bangumi, a plain BV/av page, a single part) keeps
  its original route.
* The worker accepts the standalone JSON-line operation
  ``inspect_collection`` and answers ``{title: str, entries: [{index: int,
  title: str, url: str}]}``.  ``index`` starts at 1, follows site order,
  and stays consecutive after duplicate or unusable archives are skipped.
  ``url`` is a safe canonical single-submission HTTPS address (BV first, av
  only when no valid BV exists).
* Discovery reads collection metadata only.  It never resolves or downloads
  a single submission.  Empty collections, failed requests, incomplete
  pagination and oversized collections are explicit errors instead of a
  silently truncated list.  Every page's advertised page number, total and
  page size must agree with page 1; a drift is an error.  A submission that
  appears as AV-only on one page and with a BV id on another is kept once,
  at its first position, with the BV address; a row carrying both the aid
  and the BV links the earlier AV-only and BV-only rows, keeping the
  earliest position and title.  Two different BVs claiming one aid, or one
  BV claiming two aids, is contradictory evidence and fails the list.
* The unified entry lists collection submissions unchecked; only the
  checked submissions are queued, each through the ordinary single-video
  automatic-quality flow.  A multi-part submission defaults to P1 and the
  UI says so.  Enqueue failures stay retryable without re-adding accepted
  submissions.  Long titles keep the submission number.
* Collection history keeps the canonical collection address so the list can
  be reopened, while every selected submission binds its own completed file.
  The SQLite schema is unchanged.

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
    QLabel,
    QListWidget,
    QTreeWidget,
    QTreeWidgetItem,
)

from link_downloader import __main__ as main_module  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadBilibiliCollectionTest")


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
# Season API fixtures (shapes taken from the pinned BilibiliCollectionListIE)
# ---------------------------------------------------------------------------

MODERN_MID, MODERN_SID = "1001", "2001"
MODERN_TITLE = "合集甲"
MODERN_ENTRIES = (
    {"bvid": "BV1Co11A0001", "title": "合集第一集"},
    {"bvid": "BV1Co11A0002", "title": "合集第二集"},
    {"bvid": "BV1Co11A0003", "title": "合集第三集"},
)

LEGACY_MID, LEGACY_SID = "1002", "2002"
LEGACY_TITLE = "旧版合集乙"
LEGACY_ENTRIES = (
    {"bvid": "BV1Le9a2c001", "title": "旧版第一集"},
    {"bvid": "BV1Le9a2c002", "title": "旧版第二集"},
)

PAGED_MID, PAGED_SID = "1003", "2003"
PAGED_TITLE = "分页合集丙"
PAGED_ENTRIES = (
    {"bvid": "BV1Pa9e4d001", "title": "分页一"},
    {"bvid": "BV1Pa9e4d002", "title": "分页二"},
    {"bvid": "BV1Pa9e4d003", "title": "分页三"},
    {"bvid": "BV1Pa9e4d004", "title": "分页四"},
    {"bvid": "BV1Pa9e4d005", "title": "分页五"},
)

DUPES_MID, DUPES_SID = "1004", "2004"
DUPES_TITLE = "重复合集丁"
DUPES_X = {"bvid": "BV1Du9p5e001", "aid": 111222, "title": "重复甲"}
DUPES_Y = {"bvid": "BV1Du9p5e002", "title": "重复乙"}
DUPES_AV = {"aid": 778899}  # valid aid only, no usable bvid and no title
DUPES_Z = {"bvid": "BV1Du9p5e003", "title": "重复丙"}
DUPES_INVALID = {"title": "坏条目"}

EMPTY_MID, EMPTY_SID = "1005", "2005"
FAIL_MID, FAIL_SID = "1006", "2006"
FAIL2_MID, FAIL2_SID = "1007", "2007"
HUGE_MID, HUGE_SID = "1008", "2008"
ALLBAD_MID, ALLBAD_SID = "1009", "2009"
BADCODE_MID, BADCODE_SID = "1010", "2010"
BADJSON_MID, BADJSON_SID = "1011", "2011"
SHORT_MID, SHORT_SID = "1012", "2012"
DRIFT_NUM_DUP_MID, DRIFT_NUM_DUP_SID = "1013", "2013"
DRIFT_NUM_WRONG_MID, DRIFT_NUM_WRONG_SID = "1014", "2014"
DRIFT_TOTAL_MID, DRIFT_TOTAL_SID = "1015", "2015"
DRIFT_SIZE_MID, DRIFT_SIZE_SID = "1016", "2016"
MIXED_AV_FIRST_MID, MIXED_AV_FIRST_SID = "1017", "2017"
MIXED_BV_FIRST_MID, MIXED_BV_FIRST_SID = "1018", "2018"
MERGE_A_MID, MERGE_A_SID = "1019", "2019"
MERGE_B_MID, MERGE_B_SID = "1020", "2020"
CONFLICT_AID_MID, CONFLICT_AID_SID = "1021", "2021"
CONFLICT_BV_MID, CONFLICT_BV_SID = "1022", "2022"

# The same submission appears as AV-only on one page and with a BV id on the
# other.  Only one entry may survive, at the first position, with the BV form.
MIXED_AV_FIRST_PAGES = (
    [{"aid": 555001, "title": "同一投稿"},
     {"bvid": "BV1Mx9a2b001", "title": "第二集"}],
    [{"aid": 555001, "bvid": "BV1Mx9a2b002", "title": "同一投稿"},
     {"bvid": "BV1Mx9a2b003", "title": "第四集"}],
)
MIXED_BV_FIRST_PAGES = (
    [{"aid": 555003, "bvid": "BV1Mx9a2b004", "title": "同一投稿"},
     {"bvid": "BV1Mx9a2b005", "title": "第二集"}],
    [{"aid": 555003, "title": "同一投稿"},
     {"bvid": "BV1Mx9a2b006", "title": "第四集"}],
)

# Chain A: a BV row without aid, the same BV with an aid, then an AV-only row
# for that aid.  All three are one submission; the earliest position and
# title survive and the BV address wins.
MERGE_A_ROWS = (
    {"bvid": "BV1Ch9a2b001", "title": "链甲最早"},
    {"bvid": "BV1Ch9a2b001", "aid": 666001, "title": "链甲中段"},
    {"aid": 666001, "title": "链甲 AV"},
    {"bvid": "BV1Ch9a2b002", "title": "链甲其他"},
)
# Chain B: an AV-only row and a BV-only row first, then an explicit row that
# carries both the aid and the BV and therefore links the two groups.
MERGE_B_ROWS = (
    {"aid": 666101, "title": "链乙最早"},
    {"bvid": "BV1Ch9a2b003", "title": "链乙 BV"},
    {"aid": 666101, "bvid": "BV1Ch9a2b003", "title": "链乙连接"},
    {"bvid": "BV1Ch9a2b004", "title": "链乙其他"},
)
# Contradictory identity evidence must fail the whole list instead of guessing.
CONFLICT_AID_ROWS = (
    {"aid": 666201, "bvid": "BV1Cf9a2b001", "title": "冲突甲一"},
    {"aid": 666201, "bvid": "BV1Cf9a2b002", "title": "冲突甲二"},
)
CONFLICT_BV_ROWS = (
    {"bvid": "BV1Cf9a2b003", "aid": 666301, "title": "冲突乙一"},
    {"bvid": "BV1Cf9a2b003", "aid": 666302, "title": "冲突乙二"},
)

SEASON_FIXTURES = {
    MODERN_SID: {
        "mid": MODERN_MID, "title": MODERN_TITLE, "page_size": 30, "total": 3,
        "pages": [list(MODERN_ENTRIES)],
    },
    LEGACY_SID: {
        "mid": LEGACY_MID, "title": LEGACY_TITLE, "page_size": 30, "total": 2,
        "pages": [list(LEGACY_ENTRIES)],
    },
    PAGED_SID: {
        "mid": PAGED_MID, "title": PAGED_TITLE, "page_size": 2, "total": 5,
        "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:4]),
                  list(PAGED_ENTRIES[4:5])],
    },
    DUPES_SID: {
        "mid": DUPES_MID, "title": DUPES_TITLE, "page_size": 2, "total": 6,
        "pages": [[DUPES_X, DUPES_Y], [DUPES_Y, DUPES_AV],
                  [DUPES_INVALID, DUPES_Z]],
    },
    EMPTY_SID: {
        "mid": EMPTY_MID, "title": "空合集", "page_size": 30, "total": 0,
        "pages": [[]],
    },
    FAIL_SID: {
        "mid": FAIL_MID, "title": "失败合集", "page_size": 30, "total": 3,
        "pages": [list(MODERN_ENTRIES)], "fail_pages": [1],
    },
    FAIL2_SID: {
        "mid": FAIL2_MID, "title": "半途失败合集", "page_size": 2, "total": 4,
        "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:4])],
        "fail_pages": [2],
    },
    HUGE_SID: {
        "mid": HUGE_MID, "title": "超限合集", "page_size": 30, "total": 100000,
        "pages": [[
            {"bvid": f"BV1Hu9g{number:04d}", "title": f"超限{number}"}
            for number in range(1, 31)
        ]],
        "fail_from": 2,
    },
    ALLBAD_SID: {
        "mid": ALLBAD_MID, "title": "无效合集", "page_size": 30, "total": 2,
        "pages": [[{"title": "无标识"}, {"bvid": "not-a-bv", "aid": "bad"}]],
    },
    BADCODE_SID: {
        "mid": BADCODE_MID, "title": "错误码合集", "page_size": 30, "total": 0,
        "pages": [[]], "code": -404,
    },
    BADJSON_SID: {
        "mid": BADJSON_MID, "title": "坏 JSON 合集", "page_size": 30, "total": 0,
        "pages": [[]], "bad_json": True,
    },
    SHORT_SID: {
        "mid": SHORT_MID, "title": "缺页合集", "page_size": 2, "total": 4,
        "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:3])],
    },
    # Both pages carry two archives, so a length check alone cannot notice
    # these drifts; the response page metadata contradicts the first page.
    DRIFT_NUM_DUP_SID: {
        "mid": DRIFT_NUM_DUP_MID, "title": "页码重复合集", "page_size": 2,
        "total": 4, "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:4])],
        "page_nums": [1, 1],
    },
    DRIFT_NUM_WRONG_SID: {
        "mid": DRIFT_NUM_WRONG_MID, "title": "页码错误合集", "page_size": 2,
        "total": 4, "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:4])],
        "page_nums": [1, 3],
    },
    DRIFT_TOTAL_SID: {
        "mid": DRIFT_TOTAL_MID, "title": "总数漂移合集", "page_size": 2,
        "total": 4, "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:4])],
        "totals": [4, 6],
    },
    DRIFT_SIZE_SID: {
        "mid": DRIFT_SIZE_MID, "title": "页大小漂移合集", "page_size": 2,
        "total": 4, "pages": [list(PAGED_ENTRIES[0:2]), list(PAGED_ENTRIES[2:4])],
        "page_sizes": [2, 3],
    },
    MIXED_AV_FIRST_SID: {
        "mid": MIXED_AV_FIRST_MID, "title": "AV 在前合集", "page_size": 2,
        "total": 4, "pages": list(MIXED_AV_FIRST_PAGES),
    },
    MIXED_BV_FIRST_SID: {
        "mid": MIXED_BV_FIRST_MID, "title": "BV 在前合集", "page_size": 2,
        "total": 4, "pages": list(MIXED_BV_FIRST_PAGES),
    },
    MERGE_A_SID: {
        "mid": MERGE_A_MID, "title": "BV 链合集", "page_size": 2, "total": 4,
        "pages": [list(MERGE_A_ROWS[0:2]), list(MERGE_A_ROWS[2:4])],
    },
    MERGE_B_SID: {
        "mid": MERGE_B_MID, "title": "AV-BV 链合集", "page_size": 2, "total": 4,
        "pages": [list(MERGE_B_ROWS[0:2]), list(MERGE_B_ROWS[2:4])],
    },
    CONFLICT_AID_SID: {
        "mid": CONFLICT_AID_MID, "title": "同 aid 冲突合集", "page_size": 30,
        "total": 2, "pages": [list(CONFLICT_AID_ROWS)],
    },
    CONFLICT_BV_SID: {
        "mid": CONFLICT_BV_MID, "title": "同 BV 冲突合集", "page_size": 30,
        "total": 2, "pages": [list(CONFLICT_BV_ROWS)],
    },
}

FAKE_UTILS_SOURCE = '''\
class DownloadError(Exception):
    """Synthetic extraction failure."""
'''

FAKE_YTDLP_SOURCE = '''\
import json
import os

LOG_PATH = os.environ.get("FAKE_YTDLP_LOG", "")


def _log(payload):
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\\n")


class YoutubeDL:
    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def extract_info(self, url, download=True, **kwargs):
        _log({"url": url, "download": bool(download),
              "params": sorted(self.params)})
        from .utils import DownloadError
        raise DownloadError("collection discovery must not use the video extractor")
'''

# The worker reaches the public season API through urllib.  The fixture below
# replaces the transport at process start, so the product code is exercised
# unchanged and every unexpected request is both refused and recorded.
SITECUSTOMIZE_SOURCE = '''\
import json
import os
import socket
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

FIXTURES = json.loads(__FIXTURES__)
LOG_PATH = os.environ.get("FAKE_BILI_LOG", "")


def _log(payload):
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\\n")


class _Response:
    def __init__(self, body, status=200):
        self._body = body
        self.status = status
        self.code = status
        self.headers = {"Content-Type": "application/json; charset=utf-8"}

    def read(self, amount=None):
        if amount is None:
            data, self._body = self._body, b""
            return data
        data, self._body = self._body[:amount], self._body[amount:]
        return data

    def getcode(self):
        return self.status

    def info(self):
        return self.headers

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _fail(url, code=404):
    raise urllib.error.HTTPError(url, code, "offline fixture", {}, None)


def _page_field(fixture, name, page_number, default):
    values = fixture.get(name)
    if isinstance(values, list) and 0 < page_number <= len(values):
        return values[page_number - 1]
    return default


def _season_body(fixture, page_number, mid):
    if fixture.get("bad_json"):
        return b"{this is not json"
    code = fixture.get("code", 0)
    payload = {"code": code, "message": "", "data": None}
    if code == 0:
        pages = fixture["pages"]
        archives = pages[page_number - 1] if 0 < page_number <= len(pages) else []
        payload["data"] = {
            "page": {
                "page_size": _page_field(
                    fixture, "page_sizes", page_number, fixture["page_size"]
                ),
                "page_num": _page_field(fixture, "page_nums", page_number, page_number),
                "total": _page_field(
                    fixture, "totals", page_number, fixture["total"]
                ),
            },
            "meta": {"name": fixture["title"], "mid": mid or fixture["mid"]},
            "archives": archives,
        }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _serve(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    query = parse_qs(parts.query, keep_blank_values=True)
    entry = {
        "url": url,
        "host": host,
        "path": parts.path,
        "query": {key: values[-1] for key, values in query.items()},
    }
    path = parts.path.rstrip("/")
    if host == "api.bilibili.com" and path == "/x/polymer/web-space/seasons_archives_list":
        season = (query.get("season_id") or [""])[-1]
        try:
            page_number = int((query.get("page_num") or ["1"])[-1] or 1)
        except (TypeError, ValueError):
            page_number = 1
        entry.update(kind="season", season_id=season, page_num=page_number)
        _log(entry)
        fixture = FIXTURES.get(season)
        if fixture is None:
            body = json.dumps({"code": -404, "message": "not found",
                               "data": None}).encode("utf-8")
            return _Response(body)
        if page_number in fixture.get("fail_pages", []):
            _fail(url, 500)
        if page_number >= fixture.get("fail_from", 10 ** 9):
            _fail(url, 500)
        return _Response(_season_body(
            fixture, page_number, (query.get("mid") or [""])[-1]
        ))
    if host == "api.bilibili.com" and path == "/x/web-interface/view":
        entry["kind"] = "view"
        _log(entry)
        _fail(url, 404)
    if host == "space.bilibili.com" and path.count("/") == 1:
        entry["kind"] = "space_html"
        _log(entry)
        return _Response(b"<html><title>fixture</title></html>")
    entry["kind"] = "other"
    _log(entry)
    _fail(url, 404)


_original_urlopen = urllib.request.urlopen
_original_open = urllib.request.OpenerDirector.open


def _offline_connect(self, address):
    # Any transport that slipped past the urllib patch still cannot reach the
    # real site: the suite stays offline and the attempt is recorded.
    _log({"kind": "socket", "address": repr(address)})
    raise OSError("offline collection fixture: network access is disabled")


socket.socket.connect = _offline_connect


def _urlopen(url, *args, **kwargs):
    target = url.full_url if hasattr(url, "full_url") else str(url)
    return _serve(target)


def _open(self, fullurl, data=None, timeout=None, *args, **kwargs):
    target = fullurl.full_url if hasattr(fullurl, "full_url") else str(fullurl)
    return _serve(target)


urllib.request.urlopen = _urlopen
urllib.request.OpenerDirector.open = _open
'''


def sitecustomize_source():
    return SITECUSTOMIZE_SOURCE.replace(
        "__FIXTURES__", repr(json.dumps(SEASON_FIXTURES, ensure_ascii=False))
    )


def canonical_video(vid):
    return f"https://www.bilibili.com/video/{vid}/"


def video_identity(url):
    """Return the single-video id of a canonical safe address, or ``None``."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or (parts.hostname or "").lower() != "www.bilibili.com":
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if port is not None or parts.fragment:
        return None
    match = re.fullmatch(r"/video/([0-9A-Za-z]+)/?", parts.path)
    if match is None:
        return None
    vid = match.group(1)
    if not (re.fullmatch(r"BV[0-9A-Za-z]{10}", vid)
            or re.fullmatch(r"av[1-9][0-9]*", vid)):
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    if set(query) - {"p"}:
        return None
    if "p" in query and query["p"] != ["1"]:
        return None
    return vid


def collection_identity(url):
    """Return ``(mid, sid)`` for a canonical collection address, else ``None``."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or (parts.hostname or "").lower() != "space.bilibili.com":
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if port is not None or parts.fragment:
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    match = re.fullmatch(r"/(\d+)/lists/(\d+)/?", parts.path)
    if match:
        if set(query) - {"type"} or query.get("type") not in (None, ["season"]):
            return None
        return match.group(1), match.group(2)
    match = re.fullmatch(r"/(\d+)/channel/collectiondetail/?", parts.path)
    if match:
        if set(query) != {"sid"} or len(query["sid"]) != 1:
            return None
        return match.group(1), query["sid"][0]
    return None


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


# ---------------------------------------------------------------------------
# Worker fixture: real worker, synthetic transport, synthetic video extractor
# ---------------------------------------------------------------------------


class WorkerFixtures:
    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-collection-fake-", dir=_scratch()))
        package = self.directory / "yt_dlp"
        package.mkdir()
        (package / "__init__.py").write_text(FAKE_YTDLP_SOURCE, encoding="utf-8")
        (package / "utils.py").write_text(FAKE_UTILS_SOURCE, encoding="utf-8")
        (self.directory / "sitecustomize.py").write_text(
            sitecustomize_source(), encoding="utf-8"
        )
        self.ytdlp_log = self.directory / "ytdlp.jsonl"
        self.request_log = self.directory / "requests.jsonl"

    def cleanup(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def run(self, request, *, timeout=60):
        for path in (self.ytdlp_log, self.request_log):
            if path.exists():
                path.unlink()
        env = dict(os.environ)
        env["PYTHONPATH"] = (
            str(self.directory)
            + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        )
        env["FAKE_YTDLP_LOG"] = str(self.ytdlp_log)
        env["FAKE_BILI_LOG"] = str(self.request_log)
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

    def requests(self):
        if not self.request_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.request_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def ytdlp_calls(self):
        if not self.ytdlp_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.ytdlp_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def collection_url(mid, sid, *, legacy=False, season_type=False, tracking=False):
    if legacy:
        return f"https://space.bilibili.com/{mid}/channel/collectiondetail?sid={sid}"
    query = []
    if season_type:
        query.append("type=season")
    if tracking:
        query.append("spm_id_from=333.999")
    suffix = ("?" + "&".join(query)) if query else ""
    return f"https://space.bilibili.com/{mid}/lists/{sid}{suffix}"


# ---------------------------------------------------------------------------
# Worker protocol tests (inspect_collection)
# ---------------------------------------------------------------------------


class WorkerCollectionProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = WorkerFixtures()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def inspect_collection(self, url, *, timeout=60):
        return self.fixture.run(
            {"operation": "inspect_collection", "url": url}, timeout=timeout
        )

    def assert_canonical_entry_url(self, url, expected_vid):
        self.assertEqual(video_identity(url), expected_vid, url)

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
            self.assert_canonical_entry_url(item.get("url"), vid)

    def test_modern_urls_return_the_title_and_canonical_bv_entries(self):
        for url in (
            collection_url(MODERN_MID, MODERN_SID),
            collection_url(MODERN_MID, MODERN_SID, season_type=True),
            collection_url(MODERN_MID, MODERN_SID, season_type=True, tracking=True),
        ):
            with self.subTest(url=url):
                outcome = self.inspect_collection(url)
                self.assertEqual(
                    outcome["kind"], "result", (outcome, self.fixture.last_stderr)
                )
                self.assertEqual(outcome.get("title"), MODERN_TITLE)
                self.assert_entries(
                    outcome.get("entries"),
                    [(item["bvid"], item["title"]) for item in MODERN_ENTRIES],
                )

    def test_legacy_collectiondetail_url_is_supported(self):
        for url in (
            collection_url(LEGACY_MID, LEGACY_SID, legacy=True),
            collection_url(LEGACY_MID, LEGACY_SID, legacy=True) + "&ctype=0",
        ):
            with self.subTest(url=url):
                outcome = self.inspect_collection(url)
                self.assertEqual(
                    outcome["kind"], "result", (outcome, self.fixture.last_stderr)
                )
                self.assertEqual(outcome.get("title"), LEGACY_TITLE)
                self.assert_entries(
                    outcome.get("entries"),
                    [(item["bvid"], item["title"]) for item in LEGACY_ENTRIES],
                )

    def test_other_bilibili_shapes_are_rejected_without_touching_the_api(self):
        rejected = (
            # Similar or unrelated hosts.
            f"https://space.bilibili.com.evil.test/{MODERN_MID}/lists/{MODERN_SID}",
            f"https://evilspace.bilibili.com/{MODERN_MID}/lists/{MODERN_SID}",
            f"https://space.bilibili.com@evil.test/{MODERN_MID}/lists/{MODERN_SID}",
            f"https://space.bilibili.com:{8443}/{MODERN_MID}/lists/{MODERN_SID}",
            f"https://www.bilibili.com/{MODERN_MID}/lists/{MODERN_SID}",
            # Strict path: extra segments, missing or bad ids.
            f"https://space.bilibili.com/{MODERN_MID}/lists/{MODERN_SID}/detail",
            f"https://space.bilibili.com/{MODERN_MID}/lists/0",
            f"https://space.bilibili.com/{MODERN_MID}/lists/abc",
            f"https://space.bilibili.com/0/lists/{MODERN_SID}",
            f"https://space.bilibili.com/{MODERN_MID}/lists/",
            f"https://space.bilibili.com/{MODERN_MID}/channel/collectiondetail",
            f"https://space.bilibili.com/{MODERN_MID}/channel/collectiondetail?sid=0",
            # Series, home, favourites, bangumi, plain video, one part.
            f"https://space.bilibili.com/{MODERN_MID}/lists/{MODERN_SID}?type=series",
            f"https://space.bilibili.com/{MODERN_MID}/channel/seriesdetail?sid={MODERN_SID}",
            f"https://space.bilibili.com/{MODERN_MID}",
            f"https://space.bilibili.com/{MODERN_MID}/favlist?fid=9",
            "https://www.bilibili.com/bangumi/play/ep123456",
            "https://www.bilibili.com/video/BV1Solo59/",
            "https://www.bilibili.com/video/BV1Parts59/?p=2",
            "https://www.bilibili.com/video/av424242/",
            "https://b23.tv/AbCdEf",
            f"ftp://space.bilibili.com/{MODERN_MID}/lists/{MODERN_SID}",
        )
        for url in rejected:
            with self.subTest(url=url):
                outcome = self.inspect_collection(url)
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{url} must not be treated as a collection: {outcome}",
                )
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)
                self.assertEqual(
                    self.fixture.requests(), [],
                    f"{url} was rejected but still reached the network",
                )

    def test_entries_follow_site_order_and_skip_duplicates_and_invalid_items(self):
        outcome = self.inspect_collection(
            collection_url(DUPES_MID, DUPES_SID)
        )
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        entries = outcome.get("entries")
        self.assertIsInstance(entries, list)
        self.assertEqual([item["index"] for item in entries], [1, 2, 3, 4])
        self.assertEqual(
            [video_identity(item["url"]) for item in entries],
            [DUPES_X["bvid"], DUPES_Y["bvid"], "av778899", DUPES_Z["bvid"]],
        )
        self.assertEqual(entries[0]["title"], DUPES_X["title"])
        self.assertEqual(entries[1]["title"], DUPES_Y["title"])
        # The av-only archive has no title; the result must still be a string.
        self.assertIsInstance(entries[2]["title"], str)
        self.assertEqual(entries[3]["title"], DUPES_Z["title"])
        # The duplicate BV appears exactly once and the unusable archive is gone.
        urls = [item["url"] for item in entries]
        self.assertEqual(len(urls), len(set(urls)))

    def test_pagination_reads_every_page_in_site_order(self):
        outcome = self.inspect_collection(collection_url(PAGED_MID, PAGED_SID))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(item["bvid"], item["title"]) for item in PAGED_ENTRIES],
        )
        calls = self.fixture.requests()
        self.assertTrue(calls, "no season request was made")
        self.assertEqual({call.get("kind") for call in calls}, {"season"}, calls)
        self.assertEqual(
            sorted(call.get("page_num") for call in calls), [1, 2, 3], calls
        )
        self.assertTrue(all(call.get("season_id") == PAGED_SID for call in calls), calls)

    def test_discovery_reads_metadata_only_and_never_parses_a_submission(self):
        outcome = self.inspect_collection(collection_url(PAGED_MID, PAGED_SID))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(
            self.fixture.ytdlp_calls(), [],
            "collection discovery invoked the single-video extractor",
        )
        kinds = [call.get("kind") for call in self.fixture.requests()]
        self.assertTrue(kinds)
        self.assertEqual(set(kinds), {"season"}, kinds)

    def test_empty_collection_is_an_explicit_error(self):
        outcome = self.inspect_collection(collection_url(EMPTY_MID, EMPTY_SID))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome.get("text"), outcome)
        self.assertNotIn("entries", outcome)

    def test_request_failures_and_bad_payloads_are_explicit_errors(self):
        for mid, sid in ((FAIL_MID, FAIL_SID), (BADCODE_MID, BADCODE_SID),
                         (BADJSON_MID, BADJSON_SID)):
            with self.subTest(sid=sid):
                outcome = self.inspect_collection(collection_url(mid, sid))
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)

    def test_incomplete_pagination_never_returns_a_truncated_list(self):
        outcome = self.inspect_collection(collection_url(FAIL2_MID, FAIL2_SID))
        self.assertEqual(
            outcome["kind"], "error",
            f"a half-read collection was returned as complete: {outcome}",
        )
        self.assertTrue(outcome.get("text"), outcome)
        self.assertNotIn("entries", outcome)

    def test_page_shorter_than_the_advertised_total_is_an_explicit_error(self):
        outcome = self.inspect_collection(collection_url(SHORT_MID, SHORT_SID))
        self.assertEqual(
            outcome["kind"], "error",
            f"a page that contradicts the advertised total was accepted: {outcome}",
        )
        self.assertTrue(outcome.get("text"), outcome)
        self.assertNotIn("entries", outcome)

    def test_page_metadata_drift_is_an_explicit_error(self):
        cases = (
            ("page_num repeated", DRIFT_NUM_DUP_MID, DRIFT_NUM_DUP_SID),
            ("page_num wrong", DRIFT_NUM_WRONG_MID, DRIFT_NUM_WRONG_SID),
            ("total drift", DRIFT_TOTAL_MID, DRIFT_TOTAL_SID),
            ("page_size drift", DRIFT_SIZE_MID, DRIFT_SIZE_SID),
        )
        for label, mid, sid in cases:
            with self.subTest(case=label):
                outcome = self.inspect_collection(collection_url(mid, sid))
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{label}: a page whose metadata contradicts page 1 was "
                    f"accepted as complete: {outcome}",
                )
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)
                self.assertEqual(
                    [call.get("page_num") for call in self.fixture.requests()
                     if call.get("kind") == "season"],
                    [1, 2],
                    "the second page must be read before its metadata is judged",
                )

    def test_cross_page_av_bv_duplicates_keep_the_first_position_with_the_bv_address(self):
        cases = (
            ("av first", MIXED_AV_FIRST_MID, MIXED_AV_FIRST_SID,
             ["BV1Mx9a2b002", "BV1Mx9a2b001", "BV1Mx9a2b003"]),
            ("bv first", MIXED_BV_FIRST_MID, MIXED_BV_FIRST_SID,
             ["BV1Mx9a2b004", "BV1Mx9a2b005", "BV1Mx9a2b006"]),
        )
        for label, mid, sid, expected in cases:
            with self.subTest(case=label):
                outcome = self.inspect_collection(collection_url(mid, sid))
                self.assertEqual(
                    outcome["kind"], "result", (label, outcome, self.fixture.last_stderr)
                )
                entries = outcome.get("entries")
                self.assertIsInstance(entries, list)
                self.assertEqual(len(entries), 3, entries)
                self.assertEqual([item["index"] for item in entries], [1, 2, 3])
                self.assertEqual(
                    [video_identity(item["url"]) for item in entries], expected
                )
                self.assertEqual(
                    [item["title"] for item in entries],
                    ["同一投稿", "第二集", "第四集"],
                )

    def test_bv_without_aid_then_bv_with_aid_then_av_merge_into_one(self):
        outcome = self.inspect_collection(collection_url(MERGE_A_MID, MERGE_A_SID))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        entries = outcome.get("entries")
        self.assertIsInstance(entries, list)
        self.assertEqual(len(entries), 2, entries)
        self.assertEqual([item["index"] for item in entries], [1, 2])
        self.assertEqual(
            [video_identity(item["url"]) for item in entries],
            ["BV1Ch9a2b001", "BV1Ch9a2b002"],
        )
        # The earliest row keeps its position and title; the later BV+aid row
        # and the AV-only row are the same submission.
        self.assertEqual(
            [item["title"] for item in entries], ["链甲最早", "链甲其他"]
        )

    def test_av_only_and_bv_only_merge_when_a_later_row_links_both(self):
        outcome = self.inspect_collection(collection_url(MERGE_B_MID, MERGE_B_SID))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        entries = outcome.get("entries")
        self.assertIsInstance(entries, list)
        self.assertEqual(len(entries), 2, entries)
        self.assertEqual([item["index"] for item in entries], [1, 2])
        self.assertEqual(
            [video_identity(item["url"]) for item in entries],
            ["BV1Ch9a2b003", "BV1Ch9a2b004"],
        )
        # The earliest (AV-only) position keeps its title, the linked BV row
        # supplies the address, and the BV-only duplicate is absorbed.
        self.assertEqual(
            [item["title"] for item in entries], ["链乙最早", "链乙其他"]
        )

    def test_contradictory_identity_claims_are_explicit_errors(self):
        cases = (
            ("two BVs claim one aid", CONFLICT_AID_MID, CONFLICT_AID_SID),
            ("one BV claims two aids", CONFLICT_BV_MID, CONFLICT_BV_SID),
        )
        for label, mid, sid in cases:
            with self.subTest(case=label):
                outcome = self.inspect_collection(collection_url(mid, sid))
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{label}: contradictory evidence was merged or kept: {outcome}",
                )
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)

    def test_oversized_collection_is_reported_instead_of_truncated(self):
        outcome = self.inspect_collection(collection_url(HUGE_MID, HUGE_SID))
        self.assertEqual(
            outcome["kind"], "error",
            f"an oversized collection was returned as a complete list: {outcome}",
        )
        self.assertTrue(outcome.get("text"), outcome)
        self.assertNotIn("entries", outcome)

    def test_collection_with_no_usable_entries_is_an_explicit_error(self):
        outcome = self.inspect_collection(collection_url(ALLBAD_MID, ALLBAD_SID))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertTrue(outcome.get("text"), outcome)
        self.assertNotIn("entries", outcome)


# ---------------------------------------------------------------------------
# Qt fixtures: synthetic inspect_collection / inspect_parts / download worker
# ---------------------------------------------------------------------------

UI_MID, UI_SID = "9001", "8001"
UI_TITLE = "创作者合集夹具"
UI_ENTRIES = (
    {"index": 1, "bvid": "BV1Ui4y1b7c1", "title": "第一集"},
    {"index": 2, "bvid": "BV1Ui4y1b7c2", "title": "第二集"},
    {"index": 3, "bvid": "BV1Ui4y1b7c3", "title": "第三集"},  # multi-part submission
    {"index": 4, "bvid": "BV1Ui4y1b7c4", "title": "第四集"},
)

LONG_MID, LONG_SID = "9003", "8003"
LONG_TITLE = "超长合集总标题" + "合集内容" * 40  # far beyond the 160-character cap
LONG_ENTRIES = (
    {"index": 1, "bvid": "BV1Lo4n9g001", "title": "开场"},
    {"index": 2, "bvid": "BV1Lo4n9g002", "title": "同名投稿"},
    {"index": 3, "bvid": "BV1Lo4n9g003", "title": "同名投稿"},
    {"index": 4, "bvid": "BV1Lo4n9g004", "title": "尾声"},
)

SINGLE_ID = "BV1Solo59"
SINGLE_TITLE = "单 P 夹具视频"
MULTI_ID = "BV1Parts59"
MULTI_TITLE = "多 P 夹具视频"
MULTI_PARTS = ("第一集", "第二集")
AV_ID = "av424242"
AV_TITLE = "AV 夹具视频"

PLAIN_URL = "https://video.example.test/clip"
PLAIN_TITLE = "普通单视频夹具"

UI_COLLECTIONS = {
    UI_SID: {"mid": UI_MID, "title": UI_TITLE, "entries": UI_ENTRIES},
    LONG_SID: {"mid": LONG_MID, "title": LONG_TITLE, "entries": LONG_ENTRIES},
}

# The favourites address migrated out of the old-route case this round.
MIGRATED_FID = "789"
MIGRATED_TITLE = "收藏夹迁移夹具"
MIGRATED_ENTRIES = (
    {"index": 1, "bvid": "BV1Mv4y1b7c1", "title": "迁移收藏一"},
    {"index": 2, "bvid": "BV1Mv4y1b7c2", "title": "迁移收藏二"},
)
UI_FAVORITES = {
    MIGRATED_FID: {"fid": MIGRATED_FID, "title": MIGRATED_TITLE,
                   "entries": MIGRATED_ENTRIES},
}

# Every submission a collection entry can resolve to, with its part set.
UI_VIDEO_PARTS = {
    "BV1Ui4y1b7c1": ("唯一片段",),
    "BV1Ui4y1b7c2": ("唯一片段",),
    "BV1Ui4y1b7c3": ("上集", "下集"),
    "BV1Ui4y1b7c4": ("唯一片段",),
    "BV1Lo4n9g001": ("开场",),
    "BV1Lo4n9g002": ("同名投稿",),
    "BV1Lo4n9g003": ("同名投稿",),
    "BV1Lo4n9g004": ("尾声",),
}
PART_VIDEOS = {SINGLE_ID: (SINGLE_TITLE, ("唯一片段",)),
               MULTI_ID: (MULTI_TITLE, MULTI_PARTS),
               AV_ID: (AV_TITLE, ("唯一片段",))}


def ui_favorites_for_url(url):
    """Return the favourites fixture a strict folder URL names, or None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    if parts.username is not None or parts.password is not None or port is not None:
        return None
    host = (parts.hostname or "").lower()
    if host == "space.bilibili.com":
        if re.fullmatch(r"/[1-9][0-9]*/favlist/?", parts.path) is None:
            return None
        values = parse_qs(parts.query, keep_blank_values=True).get("fid")
        if not values or len(values) != 1:
            return None
        return UI_FAVORITES.get(values[0].strip())
    if host in ("www.bilibili.com", "bilibili.com"):
        match = re.fullmatch(r"/medialist/detail/ml([1-9][0-9]*)/?", parts.path)
        return UI_FAVORITES.get(match.group(1)) if match else None
    return None


def ui_collection_for_url(url):
    """Return the collection fixture a strict collection URL names, or None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    if (parts.hostname or "").lower() != "space.bilibili.com":
        return None
    if parts.username is not None or parts.password is not None or port is not None:
        return None
    query = parse_qs(parts.query, keep_blank_values=True)
    match = re.fullmatch(r"/(\d+)/lists/(\d+)/?", parts.path)
    if match:
        types = query.get("type")
        if types is not None and any(value.strip() != "season" for value in types):
            return None
        return UI_COLLECTIONS.get(match.group(2))
    match = re.fullmatch(r"/(\d+)/channel/collectiondetail/?", parts.path)
    if match:
        sid = (query.get("sid") or [""])[-1]
        return UI_COLLECTIONS.get(sid)
    return None


def video_parts_for_url(url):
    vid = None
    try:
        match = re.fullmatch(r"/video/([0-9A-Za-z]+)/?", urlsplit(url).path)
    except ValueError:
        return None
    if match:
        vid = match.group(1)
    if vid in PART_VIDEOS:
        return PART_VIDEOS[vid]
    return None


class SyntheticVideoJob(QObject):
    """In-process stand-in for DownloadJob with collection discovery support."""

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
        QTimer.singleShot(0, self, lambda: self._run(operation, url, directory, height))

    def start_parts(self, url):
        self.start("inspect_parts", url)

    def start_collection(self, url):
        """Mirror DownloadJob.start_collection for the entry page's routing."""
        self.start("inspect_collection", url)

    def start_favorites(self, url):
        """Mirror DownloadJob.start_favorites for the entry page's routing."""
        self.start("inspect_favorites", url)

    def inspect_collection(self, url):
        self.start("inspect_collection", url)

    def cancel(self):
        self.cancels += 1
        self.active = False

    def _emit(self, payload):
        self.active = False
        self.completed.emit(payload)

    def _run(self, operation, url, directory, height):
        if operation == "inspect_favorites":
            fixture = ui_favorites_for_url(url)
            if fixture is None:
                self._emit({"kind": "error", "text": "收藏夹仅支持 B 站公开收藏夹页面。"})
                return
            self._emit({
                "kind": "result",
                "title": fixture["title"],
                "entries": [
                    {
                        "index": item["index"],
                        "title": item["title"],
                        "url": canonical_video(item["bvid"]),
                    }
                    for item in fixture["entries"]
                ],
            })
            return
        if operation == "inspect_collection":
            fixture = ui_collection_for_url(url)
            if fixture is None:
                self._emit({"kind": "error", "text": "这个链接不是公开合集。"})
                return
            self._emit({
                "kind": "result",
                "title": fixture["title"],
                "entries": [
                    {
                        "index": item["index"],
                        "title": item["title"],
                        "url": canonical_video(item["bvid"]),
                    }
                    for item in fixture["entries"]
                ],
            })
            return
        if operation == "inspect_parts":
            parts = video_parts_for_url(url)
            if parts is None:
                self._emit({"kind": "error", "text": "分 P 列表仅支持 B 站公开视频页面。"})
                return
            title, names = parts
            self._emit({
                "kind": "result",
                "title": title,
                "parts": [
                    {"page": number, "title": name,
                     "url": f"https://www.bilibili.com/video/{self._vid(url)}/?p={number}"}
                    for number, name in enumerate(names, start=1)
                ],
            })
            return
        if operation == "inspect":
            parts = video_parts_for_url(url)
            if parts is None:
                self._emit({"kind": "result", "title": PLAIN_TITLE,
                            "heights": [1080, 720]})
                return
            title, names = parts
            page = page_of(url)
            if len(names) > 1 and (page is None or page < 1 or page > len(names)):
                self._emit({"kind": "error", "text": "这个链接包含多个分 P，请先选择分 P。"})
                return
            resolved = page or 1
            name = title if len(names) == 1 else f"{title} p{resolved:02d} {names[resolved - 1]}"
            self._emit({"kind": "result", "title": name,
                        "heights": [1080, 720] if resolved == 1 else [720, 480]})
            return

        # download
        if directory is None:
            self._emit({"kind": "error", "text": "下载没有保存目录。"})
            return
        vid = video_identity(url) or self._vid(url)
        page = page_of(url)
        if vid in SyntheticVideoJob.fail_once_videos:
            SyntheticVideoJob.fail_once_videos.discard(vid)
            self._emit({"kind": "error", "text": f"{vid} 模拟下载失败"})
            return
        if vid in UI_VIDEO_PARTS:
            names = UI_VIDEO_PARTS[vid]
            if len(names) > 1:
                if page is None:
                    page = 1
                if page != 1:
                    self._emit({"kind": "error", "text": "所选分 P 不存在。"})
                    return
                filename = f"{vid}_p1.mp4"
            else:
                if page not in (None, 1):
                    self._emit({"kind": "error", "text": "所选分 P 不存在。"})
                    return
                filename = f"{vid}.mp4"
        elif vid in PART_VIDEOS:
            title, names = PART_VIDEOS[vid]
            if page is None:
                page = 1
            if page < 1 or page > len(names):
                self._emit({"kind": "error", "text": "所选分 P 不存在。"})
                return
            filename = f"{vid}_p{page}.mp4"
        else:
            filename = "plain-video.mp4"
        target = Path(directory) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"synthetic-collection-video")
        self.progress.emit("正在合并…", 100)
        self._emit({"kind": "result", "path": str(target)})

    @staticmethod
    def _vid(url):
        try:
            match = re.fullmatch(r"/video/([0-9A-Za-z]+)/?", urlsplit(url).path)
        except ValueError:
            return ""
        return match.group(1) if match else ""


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


# --- locating the collection submission list -------------------------------
#
# The contract fixes behaviour, not widget names.  The helper accepts any
# checkable (or multi-select) list/tree whose rows cover submission numbers
# 1..N, so a reused parts selector or a dedicated collection list both work.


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
            # The main result tree holds one row per pasted line; a collection
            # list nested under it is still eligible.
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


def explicitly_shown(widget, page):
    node = widget
    while node is not None and node is not page:
        if node.isHidden():
            return False
        node = node.parentWidget()
    return True


def shown_label_texts(page):
    texts = []
    for label in page.findChildren(QLabel):
        if explicitly_shown(label, page) and label.text().strip():
            texts.append(label.text())
    return texts


def mentions_p1_default(texts):
    for text in texts:
        if re.search(r"(?i)p\s*=?\s*1", text):
            return True
        if "默认" in text and "分" in text:
            return True
    return False


# ---------------------------------------------------------------------------
# Qt end-to-end tests
# ---------------------------------------------------------------------------


class BilibiliCollectionWindowTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="bili-collection-ui-", dir=_scratch())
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

    def enqueue_selected(self, window, url, indices, *, entry_count,
                         check_defaults=True):
        page = window.link_page
        entries = self.parse(window, url)
        self.assertEqual(len(entries), 1)
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        selector = self.selector(page, entry_count)
        self.assertTrue(selector.available(), "no collection submission list was exposed")
        if check_defaults:
            self.assertEqual(
                selector.selected_indices(), [],
                "collection submissions must start unchecked",
            )
        selector.select(indices)
        self.assertEqual(selector.selected_indices(), sorted(indices))
        page.directory.setText(str(self.downloads))
        self.assertTrue(page.add_button.isEnabled(), page.detail_message.text())
        page.add_button.click()
        self.wait_terminal(window)
        return entry, selector

    def task_by_vid(self, window, vid):
        matches = [
            task for task in window.video_queue.tasks.values()
            if video_identity(task.get("url", "")) == vid
        ]
        self.assertEqual(len(matches), 1, matches)
        return matches[0]

    # -- modern and legacy collection URLs ---------------------------------
    def test_modern_collection_lists_every_submission_unchecked(self):
        window = self.make_window()
        page = window.link_page
        url = collection_url(UI_MID, UI_SID, season_type=True, tracking=True)
        entries = self.parse(window, url)
        self.assertEqual(len(entries), 1)
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        self.assertEqual(
            [start["operation"] for start in page.job.starts],
            ["inspect_collection"],
            "collection discovery must not resolve each submission",
        )
        selector = self.selector(page, len(UI_ENTRIES))
        self.assertTrue(selector.available(), "no collection submission list was exposed")
        self.assertEqual(selector.selected_indices(), [])

        # A successful discovery alone keeps the canonical collection address
        # so the list can be reopened before anything is queued.
        parsed_records = [
            record for record in window.history.search(source="video")
            if collection_identity(record.reopen_url) is not None
        ]
        self.assertEqual(len(parsed_records), 1, [record.reopen_url for record in parsed_records])
        self.assertEqual(collection_identity(parsed_records[0].reopen_url),
                         (UI_MID, UI_SID))
        self.assertEqual(parsed_records[0].title, UI_TITLE)

        # With nothing checked, the add action queues nothing.
        page.directory.setText(str(self.downloads))
        page.add_button.click()
        _APP.processEvents()
        self.assertEqual(window.video_queue.tasks, {})

        # Only the checked submissions are queued, each with automatic quality.
        selector.select([2, 4])
        page.add_button.click()
        self.wait_terminal(window)
        tasks = sorted(
            window.video_queue.tasks.values(),
            key=lambda task: video_identity(task["url"]),
        )
        self.assertEqual(len(tasks), 2, [task["url"] for task in tasks])
        self.assertEqual(
            [video_identity(task["url"]) for task in tasks],
            [UI_ENTRIES[1]["bvid"], UI_ENTRIES[3]["bvid"]],
        )
        for task in tasks:
            self.assertIsNone(task.get("height"), task)
            self.assertEqual(task["status"], "completed", task)
            self.assertTrue(Path(task["filePath"]).is_file())
        self.assertEqual(entry["status"], "queued", entry.get("message"))
        # No per-submission inspect or download beyond the selected two.
        self.assertEqual(
            [start["operation"] for start in page.job.starts],
            ["inspect_collection"],
        )
        self.assertEqual(
            len(self.download_starts(window)), 2,
            "a submission that was not checked was downloaded",
        )

    def test_legacy_collectiondetail_url_opens_the_same_list(self):
        window = self.make_window()
        page = window.link_page
        url = collection_url(UI_MID, UI_SID, legacy=True)
        entries = self.parse(window, url)
        entry = self.select_entry(window, 0)
        self.assertEqual(entry["status"], "ready", entry.get("message"))
        self.assertEqual(
            [start["operation"] for start in page.job.starts],
            ["inspect_collection"],
        )
        selector = self.selector(page, len(UI_ENTRIES))
        self.assertTrue(selector.available())
        self.assertEqual(selector.selected_indices(), [])
        selector.select([1])
        page.directory.setText(str(self.downloads))
        page.add_button.click()
        self.wait_terminal(window)
        self.assertEqual(
            [video_identity(task["url"]) for task in window.video_queue.tasks.values()],
            [UI_ENTRIES[0]["bvid"]],
        )

    def test_series_home_favourites_bangumi_and_video_keep_their_routes(self):
        cases = (
            ("https://space.bilibili.com/123/lists/456?type=series", ["inspect"]),
            # Migrated this round: favourites no longer belongs to the old
            # single-video route, only this address's expectation changed.
            (f"https://space.bilibili.com/12345/favlist?fid={MIGRATED_FID}",
             ["inspect_favorites"]),
            ("https://www.bilibili.com/bangumi/play/ep123456", ["inspect"]),
            (f"https://www.bilibili.com/video/{SINGLE_ID}/", ["inspect_parts", "inspect"]),
            (f"https://www.bilibili.com/video/{AV_ID}/", ["inspect_parts", "inspect"]),
            (f"https://www.bilibili.com/video/{MULTI_ID}/?p=2", ["inspect_parts"]),
            (f"https://space.bilibili.com.evil.test/{UI_MID}/lists/{UI_SID}", ["inspect"]),
        )
        for url, expected in cases:
            with self.subTest(url=url):
                window = self.make_window()
                entries = self.parse(window, url)
                self.assertEqual(len(entries), 1)
                entry = self.select_entry(window, 0)
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                operations = [start["operation"] for start in window.link_page.job.starts]
                self.assertNotIn("inspect_collection", operations, url)
                self.assertEqual(operations, expected, url)

    # -- multi-part submission defaults to P1 ------------------------------
    def test_multi_part_submission_downloads_p1_and_the_ui_says_so(self):
        window = self.make_window()
        page = window.link_page
        url = collection_url(UI_MID, UI_SID)
        entries = self.parse(window, url)
        self.select_entry(window, 0)
        selector = self.selector(page, len(UI_ENTRIES))
        self.assertTrue(selector.available())
        self.assertTrue(
            mentions_p1_default(shown_label_texts(page)),
            "the UI does not explain that a multi-part submission defaults to P1: "
            f"{shown_label_texts(page)}",
        )
        selector.select([3])
        page.directory.setText(str(self.downloads))
        page.add_button.click()
        self.wait_terminal(window)
        task = self.task_by_vid(window, UI_ENTRIES[2]["bvid"])
        self.assertIn(page_of(task["url"]), (None, 1), task["url"])
        self.assertEqual(task["status"], "completed")
        self.assertIn("p1", Path(task["filePath"]).name.lower(), task["filePath"])
        self.assertEqual(entries[0]["status"], "queued")

    # -- partial enqueue failure -------------------------------------------
    def test_partial_enqueue_failure_keeps_only_the_failed_submission_retryable(self):
        window = self.make_window()
        page = window.link_page
        entries = self.parse(window, collection_url(UI_MID, UI_SID))
        self.select_entry(window, 0)
        selector = self.selector(page, len(UI_ENTRIES))
        self.assertTrue(selector.available())
        selector.select([2, 3, 4])
        page.directory.setText(str(self.downloads))

        error_text = "模拟写入失败：任务记录不可写。"
        queue = window.video_queue
        original_commit = queue.commit_task
        state = {"fail": True}

        def flaky_commit(task):
            if video_identity(task.get("url", "")) == UI_ENTRIES[1]["bvid"] and state["fail"]:
                state["fail"] = False
                queue.report_error(error_text)
                return False
            return original_commit(task)

        queue.commit_task = flaky_commit
        page.add_button.click()
        self.wait_terminal(window)
        self.assertEqual(
            sorted(video_identity(task["url"])
                   for task in window.video_queue.tasks.values()),
            sorted([UI_ENTRIES[2]["bvid"], UI_ENTRIES[3]["bvid"]]),
            "the failed submission should not be in the queue",
        )
        self.assertIn(
            error_text, page.notice.text(),
            "the real enqueue error was cleared by the later successes: "
            f"{page.notice.text()!r}",
        )

        # Only the failed submission is still pending; accepted ones are not
        # queued twice.
        page.add_button.click()
        self.wait_terminal(window)
        tasks = list(window.video_queue.tasks.values())
        self.assertEqual(len(tasks), 3, [task["url"] for task in tasks])
        self.assertEqual(
            sorted(video_identity(task["url"]) for task in tasks),
            sorted(item["bvid"] for item in UI_ENTRIES[1:]),
        )
        self.assertEqual({task["status"] for task in tasks}, {"completed"})
        for task in tasks:
            self.assertTrue(Path(task["filePath"]).is_file())

    # -- long titles keep the submission number ----------------------------
    def test_long_collection_and_entry_titles_keep_the_sequence_number(self):
        self.assertGreater(len(LONG_TITLE), 160)
        window = self.make_window()
        entry, _selector = self.enqueue_selected(
            window, collection_url(LONG_MID, LONG_SID), [2, 3],
            entry_count=len(LONG_ENTRIES),
        )
        tasks = sorted(
            window.video_queue.tasks.values(),
            key=lambda task: video_identity(task["url"]),
        )
        self.assertEqual(len(tasks), 2)
        names = [task["name"] for task in tasks]
        self.assertNotEqual(names[0], names[1], names)
        for task, index in zip(tasks, (2, 3)):
            self.assertIn(
                index, [int(number) for number in re.findall(r"\d+", task["name"][:24])],
                f"truncated task name lost submission {index}: {task['name']!r}",
            )
            row = window.queue.rows[("video", task["id"])][1]
            self.assertIn(
                index, [int(number) for number in re.findall(r"\d+", row.text(0)[:24])],
                f"queue row lost submission {index}: {row.text(0)!r}",
            )

        records = window.history.search(source="video")
        per_entry = {
            video_identity(record.reopen_url): record
            for record in records
            if video_identity(record.reopen_url) in
            (LONG_ENTRIES[1]["bvid"], LONG_ENTRIES[2]["bvid"])
        }
        self.assertEqual(set(per_entry), {LONG_ENTRIES[1]["bvid"],
                                          LONG_ENTRIES[2]["bvid"]}, records)
        titles = [record.title for record in per_entry.values()]
        self.assertNotEqual(titles[0], titles[1], titles)
        for vid, record in per_entry.items():
            index = 2 if vid == LONG_ENTRIES[1]["bvid"] else 3
            self.assertIn(
                index, [int(number) for number in re.findall(r"\d+", record.title[:24])],
                f"history title lost submission {index}: {record.title!r}",
            )
        window.history_page.refresh()
        shown = [
            window.history_page.items.topLevelItem(index).text(0)
            for index in range(window.history_page.items.topLevelItemCount())
        ]
        for index in (2, 3):
            self.assertTrue(
                any(index in [int(number) for number in re.findall(r"\d+", text[:24])]
                    for text in shown),
                f"history page lost submission {index}: {shown}",
            )
        self.assertEqual(entry["status"], "queued")

    # -- history: collection address and per-submission files --------------
    def test_collection_history_keeps_canonical_address_and_binds_each_file(self):
        window = self.make_window()
        url = collection_url(UI_MID, UI_SID, season_type=True, tracking=True)
        entry, _selector = self.enqueue_selected(
            window, url, [1, 2], entry_count=len(UI_ENTRIES)
        )
        records = list(window.history.search(source="video"))
        collections = [
            record for record in records
            if collection_identity(record.reopen_url) is not None
        ]
        self.assertEqual(len(collections), 1, [record.reopen_url for record in records])
        collection_record = collections[0]
        self.assertEqual(
            collection_identity(collection_record.reopen_url),
            (UI_MID, UI_SID),
            collection_record.reopen_url,
        )
        self.assertEqual(collection_record.title, UI_TITLE)

        for item in UI_ENTRIES[:2]:
            matches = [
                record for record in records
                if video_identity(record.reopen_url) == item["bvid"]
            ]
            self.assertEqual(
                len(matches), 1,
                f"submission {item['bvid']} has no separate history record: "
                f"{[(record.reopen_url, record.title) for record in records]}",
            )
            record = matches[0]
            self.assertEqual(len(record.files), 1, record)
            task = self.task_by_vid(window, item["bvid"])
            self.assertEqual(str(record.files[0].path), task["filePath"])
            self.assertTrue(Path(record.files[0].path).is_file())
        self.assertEqual(entry["status"], "queued")

        # The stored canonical address reopens the whole list, unchecked, from
        # the history page itself.
        window.history_page.refresh()
        target = next(
            number for number, record in enumerate(window.history_page.entries)
            if collection_identity(record.reopen_url) == (UI_MID, UI_SID)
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
        selector = self.selector(window.link_page, len(UI_ENTRIES))
        self.assertTrue(selector.available())
        self.assertEqual(selector.selected_indices(), [])

    # -- restart -----------------------------------------------------------
    def test_restart_keeps_collection_history_and_completed_submission_files(self):
        window = self.make_window()
        entry, _selector = self.enqueue_selected(
            window, collection_url(UI_MID, UI_SID), [1, 2],
            entry_count=len(UI_ENTRIES),
        )
        tasks = {video_identity(task["url"]): dict(task)
                 for task in window.video_queue.tasks.values()}
        self.assertEqual(set(tasks), {UI_ENTRIES[0]["bvid"], UI_ENTRIES[1]["bvid"]})
        self._close(window)
        self.windows.remove(window)

        window = self.make_window()
        for vid, task in tasks.items():
            self.assertTrue(Path(task["filePath"]).is_file())
            self.assertEqual(window.video_queue.tasks[task["id"]]["status"], "completed")
            self.assertEqual(window.video_queue.tasks[task["id"]]["filePath"],
                             task["filePath"])

        records = list(window.history.search(source="video"))
        collections = [
            record for record in records
            if collection_identity(record.reopen_url) is not None
        ]
        self.assertEqual(len(collections), 1, [record.reopen_url for record in records])
        self.assertEqual(collection_identity(collections[0].reopen_url), (UI_MID, UI_SID))
        recorded = {}
        for record in records:
            vid = video_identity(record.reopen_url)
            if vid in tasks:
                self.assertEqual(len(record.files), 1, record)
                recorded[vid] = str(record.files[0].path)
        self.assertEqual(recorded, {vid: task["filePath"] for vid, task in tasks.items()})

        window.reopen_history("video", collections[0].reopen_url)
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active),
            "collection reopen after restart did not finish",
        )
        reopened = self.select_entry(window, 0)
        self.assertEqual(reopened["status"], "ready", reopened.get("message"))
        self.assertEqual(
            self.selector(window.link_page, len(UI_ENTRIES)).selected_indices(), []
        )

    # -- schema stays untouched --------------------------------------------
    def test_collection_flow_does_not_change_the_sqlite_schema(self):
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
        self.enqueue_selected(
            window, collection_url(UI_MID, UI_SID), [1],
            entry_count=len(UI_ENTRIES),
        )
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
