"""Offline acceptance suite for public Bilibili favourites folders (#61).

Scope: the two public folder shapes only —

    https://space.bilibili.com/<mid>/favlist?fid=<fid>
    https://www.bilibili.com/medialist/detail/ml<fid>

plus the same detail route on the bare ``bilibili.com`` host.  No test touches
the real network: the video worker runs in a subprocess whose ``urllib``
transport is replaced by a synthetic fixture modelled on the pinned
``BilibiliFavoritesListIE`` payload, and the Qt tests replace the video worker
and the pan engine with in-process doubles.

Contract under test
-------------------
* Hosts and whole paths are strict, ``mid``/``fid`` are positive integers
  without a leading zero, and the space form carries exactly one ``fid``
  value.  Credentials, non-default ports, ``m.bilibili.com``, every other
  ``/medialist/...`` route, watch later, series, collections, creator homes
  and ordinary video/part pages keep their existing route.  The canonical
  address is ``https://www.bilibili.com/medialist/detail/ml<fid>``, so tracking
  parameters never enter history.
* The worker accepts the standalone JSON-line operation ``inspect_favorites``
  and answers ``{title: str, entries: [{index: int, title: str, url: str}]}``.
  ``index`` starts at 1 and stays consecutive; ``url`` is a safe canonical
  single-submission HTTPS address (BV first, av only when no usable BV exists).
* Discovery reads the public listing only, through the pinned extractor's
  ``/x/v3/fav/resource/list`` protocol in ``media_id``/``pn``/``ps=20`` shape.
  No per-submission extraction, no ``/x/web-interface/view``, no ids endpoint
  and no download happens here.  Pages are verified against
  ``info.media_count`` and ``has_more``; empty, private, restricted, oversized,
  incomplete and failed listings are explicit errors instead of a silently
  shortened list.
* Non-video rows (``type`` other than 2), invalid rows (``attr`` other than 0)
  and rows without a usable video id are skipped.  Rows that prove they are
  one submission are merged across pages with the existing AV/BV rules;
  contradictory evidence fails the whole listing rather than guessing.
* The unified entry lists the submissions unchecked; only the checked ones are
  queued, each through the ordinary single-video automatic-quality flow.  A
  multi-part submission defaults to P1 and the UI says so.  Enqueue failures
  stay retryable without re-adding accepted submissions, and long titles keep
  their sequence number.
* Folder history keeps the canonical address so the folder can be reopened,
  while each selected submission binds its own completed file.  The SQLite
  schema is unchanged.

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
from link_downloader import bilibili_favorites  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadBilibiliFavoritesTest")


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
# Favourites API fixtures (shape taken from the pinned BilibiliFavoritesListIE)
# ---------------------------------------------------------------------------


def video(bvid, aid, title, *, attr=0):
    return {"id": aid, "type": 2, "bvid": bvid, "title": title, "attr": attr}


def other_media(kind, aid, title, *, bvid=None, attr=0):
    row = {"id": aid, "type": kind, "title": title, "attr": attr}
    if bvid is not None:
        row["bvid"] = bvid
    return row


MAIN_FID = "6001"
MAIN_TITLE = "公开收藏夹夹具"
MAIN_MEDIAS = (
    video("BV1Fa5v0m001", 510001, "收藏一"),
    video("BV1Fa5v0m002", 510002, "收藏二"),
    video("BV1Fa5v0m003", 510003, "收藏三"),
    video("BV1Fa5v0m004", 510004, "收藏四"),
)

# 45 submissions: three pages of 20/20/5 in site order.
PAGED_FID = "6002"
PAGED_MEDIAS = tuple(
    video(f"BV1Pa9g{number:05d}", 520000 + number, f"分页投稿{number}")
    for number in range(1, 46)
)

EMPTY_FID = "6003"
PRIVATE_FID = "6004"
MISSING_FID = "6005"
BADJSON_FID = "6006"
NOINFO_FID = "6007"
NOMEDIAS_FID = "6008"
HUGE_FID = "6009"
ALLBAD_FID = "6010"
SHORT_FID = "6011"
FAIL_FID = "6012"
COUNT_CHANGE_FID = "6013"
HASMORE_FID = "6014"
HTTP412_FID = "6015"

PUBLIC_ATTR_FID = "6021"
PRIVATE_ATTR_FID = "6022"
ECHO_FID = "6023"
PARTIAL_DUP_FID = "6024"
MISSING_TYPE_FID = "6025"

DUPES_FID = "6016"
DUPES_A = video("BV1Du5p0m001", 530001, "重复甲")
DUPES_B = video("BV1Du5p0m002", 530002, "重复乙")
DUPES_B2 = video("BV1Du5p0m002", 530002, "重复乙（再次出现）")
DUPES_AV = {"id": 530002, "type": 2, "title": "重复乙 AV"}
DUPES_AUDIO = other_media(12, 530900, "音频投稿")
DUPES_INVALID = video("BV1Du5p0m901", 530901, "失效投稿", attr=1)
DUPES_BAD = {"type": 2, "title": "无标识投稿"}
DUPES_C = video("BV1Du5p0m003", 530003, "重复丙")

MERGE_A_FID = "6017"
MERGE_A_ROWS = (
    video("BV1Me5r0m001", 540001, "链甲最早"),
    video("BV1Me5r0m001", 540001, "链甲中段"),
    {"id": 540001, "type": 2, "title": "链甲 AV"},
    video("BV1Me5r0m002", 540002, "链甲其他"),
)

MERGE_B_FID = "6018"
MERGE_B_ROWS = (
    {"id": 550001, "type": 2, "title": "链乙最早"},
    video("BV1Me5r0m003", 550002, "链乙 BV"),
    {"id": 550001, "type": 2, "bvid": "BV1Me5r0m004", "title": "链乙连接"},
    video("BV1Me5r0m005", 550003, "链乙其他"),
)

CONFLICT_AID_FID = "6019"
CONFLICT_AID_ROWS = (
    video("BV1Cf5r0m001", 560001, "冲突甲一"),
    video("BV1Cf5r0m002", 560001, "冲突甲二"),
)
CONFLICT_BV_FID = "6020"
CONFLICT_BV_ROWS = (
    video("BV1Cf5r0m003", 560101, "冲突乙一"),
    video("BV1Cf5r0m003", 560102, "冲突乙二"),
)

# A row without ``type`` is not a known video row, even when it carries a
# bvid; the valid rows around it keep the fixture a legitimate video folder.
MISSING_TYPE_VALID = video("BV1No5t0m001", 570001, "有 type 的投稿")
MISSING_TYPE_BV = {"id": 570002, "bvid": "BV1No5t0m002", "title": "缺 type 的 BV"}
MISSING_TYPE_AV = {"id": 570003, "title": "缺 type 的 AV"}

PARTIAL_DUP_PAGES = (
    list(PAGED_MEDIAS[0:20]),
    list(PAGED_MEDIAS[0:2]) + list(PAGED_MEDIAS[20:38]),
    list(PAGED_MEDIAS[38:43]),
)
PARTIAL_DUP_UNIQUE = PAGED_MEDIAS[0:43]

FAVORITES_FIXTURES = {
    MAIN_FID: {"title": MAIN_TITLE, "count": 4, "pages": [list(MAIN_MEDIAS)]},
    PAGED_FID: {
        "title": "分页收藏夹", "count": 45,
        "pages": [list(PAGED_MEDIAS[0:20]), list(PAGED_MEDIAS[20:40]),
                  list(PAGED_MEDIAS[40:45])],
    },
    EMPTY_FID: {"title": "空收藏夹", "count": 0, "pages": [[]]},
    PRIVATE_FID: {"title": "私密收藏夹", "count": 0, "pages": [[]], "code": -403},
    MISSING_FID: {"title": "不存在", "count": 0, "pages": [[]], "code": -404},
    BADJSON_FID: {"title": "坏 JSON", "count": 0, "pages": [[]], "bad_json": True},
    NOINFO_FID: {"title": "缺信息", "count": 4, "pages": [list(MAIN_MEDIAS)],
                 "no_info": True},
    NOMEDIAS_FID: {"title": "缺 media", "count": 4, "pages": [],
                   "no_medias": True},
    HUGE_FID: {"title": "超限收藏夹", "count": 5000,
               "pages": [list(PAGED_MEDIAS[0:20])]},
    ALLBAD_FID: {
        "title": "无可用投稿", "count": 3,
        "pages": [[DUPES_AUDIO, DUPES_INVALID, DUPES_BAD]],
    },
    SHORT_FID: {
        "title": "缺页收藏夹", "count": 45,
        "pages": [list(PAGED_MEDIAS[0:20]), list(PAGED_MEDIAS[20:39])],
    },
    FAIL_FID: {
        "title": "半途失败收藏夹", "count": 45,
        "pages": [list(PAGED_MEDIAS[0:20]), list(PAGED_MEDIAS[20:40]),
                  list(PAGED_MEDIAS[40:45])],
        "fail_pages": [2],
    },
    COUNT_CHANGE_FID: {
        "title": "总数量变化", "count": 45, "counts": [45, 44, 45],
        "pages": [list(PAGED_MEDIAS[0:20]), list(PAGED_MEDIAS[20:40]),
                  list(PAGED_MEDIAS[40:45])],
    },
    HASMORE_FID: {
        "title": "分页标志错误", "count": 45,
        "pages": [list(PAGED_MEDIAS[0:20]), list(PAGED_MEDIAS[20:40]),
                  list(PAGED_MEDIAS[40:45])],
        "has_more": [True, True, True],
    },
    HTTP412_FID: {"title": "站点限制", "count": 4, "pages": [], "http_code": 412},
    # ``info.attr``: lowest bit means private, other bits alone do not.
    PUBLIC_ATTR_FID: {
        "title": "非私密标志", "count": 4, "pages": [list(MAIN_MEDIAS)],
        "info_attr": 2,
    },
    PRIVATE_ATTR_FID: {
        "title": "私密标志", "count": 0, "pages": [[]], "info_attr": 3,
    },
    # The endpoint ignores ``pn`` and echoes the first page for page 2.
    ECHO_FID: {
        "title": "整页重复夹具", "count": 40,
        "pages": [list(PAGED_MEDIAS[0:20]), list(PAGED_MEDIAS[0:20])],
    },
    # Two rows repeat across pages: legal partial overlap, still deduped.
    PARTIAL_DUP_FID: {
        "title": "局部重复夹具", "count": 45,
        "pages": [list(page) for page in PARTIAL_DUP_PAGES],
    },
    MISSING_TYPE_FID: {
        "title": "缺 type 夹具", "count": 3,
        "pages": [[MISSING_TYPE_VALID, MISSING_TYPE_BV, MISSING_TYPE_AV]],
    },
    DUPES_FID: {
        "title": "重复与跳过", "count": 8,
        "pages": [[DUPES_A, DUPES_B, DUPES_B2, DUPES_AV, DUPES_AUDIO,
                   DUPES_INVALID, DUPES_BAD, DUPES_C]],
    },
    MERGE_A_FID: {
        "title": "链接甲", "count": 4,
        "pages": [list(MERGE_A_ROWS)],
    },
    MERGE_B_FID: {
        "title": "链接乙", "count": 4,
        "pages": [list(MERGE_B_ROWS)],
    },
    CONFLICT_AID_FID: {
        "title": "冲突甲", "count": 2, "pages": [list(CONFLICT_AID_ROWS)],
    },
    CONFLICT_BV_FID: {
        "title": "冲突乙", "count": 2, "pages": [list(CONFLICT_BV_ROWS)],
    },
}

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
    def __init__(self, body, url="", status=200):
        self._body = body
        self.url = url
        self.status = status
        self.code = status
        self.headers = {"Content-Type": "application/json; charset=utf-8"}

    def read(self, amount=None):
        if amount is None:
            data, self._body = self._body, b""
            return data
        data, self._body = self._body[:amount], self._body[amount:]
        return data

    def geturl(self):
        return self.url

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


def _fav_body(fixture, page_number):
    if fixture.get("bad_json"):
        return b"{this is not json"
    code = fixture.get("code", 0)
    payload = {"code": code, "message": "", "data": None}
    if code == 0:
        pages = fixture.get("pages") or []
        medias = pages[page_number - 1] if 0 < page_number <= len(pages) else []
        data = {
            "info": {
                "title": fixture.get("title", ""),
                "media_count": _page_field(
                    fixture, "counts", page_number, fixture["count"]),
                "attr": fixture.get("info_attr", 0),
            },
            "medias": [dict(row) for row in medias],
            "has_more": _page_field(
                fixture, "has_more", page_number, page_number < len(pages)),
        }
        if fixture.get("no_info"):
            data.pop("info", None)
        if fixture.get("no_medias"):
            data.pop("medias", None)
        payload["data"] = data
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
    if host == "api.bilibili.com" and parts.path == "/x/v3/fav/resource/list":
        media_id = (query.get("media_id") or [""])[-1]
        try:
            page_number = int((query.get("pn") or ["1"])[-1] or 1)
        except (TypeError, ValueError):
            page_number = 1
        entry.update(kind="fav", media_id=media_id, pn=page_number,
                     ps=(query.get("ps") or [""])[-1])
        _log(entry)
        fixture = FIXTURES.get(media_id)
        if fixture is None:
            return _Response(json.dumps(
                {"code": -404, "message": "not found", "data": None}
            ).encode("utf-8"), url=url)
        if page_number in fixture.get("fail_pages", []):
            _fail(url, 500)
        if "http_code" in fixture:
            _fail(url, fixture["http_code"])
        return _Response(_fav_body(fixture, page_number), url=url)
    if host == "api.bilibili.com" and parts.path == "/x/v3/fav/resource/ids":
        entry["kind"] = "ids"
        _log(entry)
        _fail(url, 404)
    if host == "api.bilibili.com" and parts.path == "/x/web-interface/view":
        entry["kind"] = "view"
        _log(entry)
        _fail(url, 404)
    entry["kind"] = "other"
    _log(entry)
    _fail(url, 404)


def _offline_connect(self, address):
    _log({"kind": "socket", "address": repr(address)})
    raise OSError("offline favourites fixture: network access is disabled")


socket.socket.connect = _offline_connect


def _urlopen(url, *args, **kwargs):
    target = url.full_url if hasattr(url, "full_url") else str(url)
    return _serve(target)


def _open(self, fullurl, data=None, timeout=None, *args, **kwargs):
    target = fullurl.full_url if hasattr(fullurl, "full_url") else str(fullurl)
    return _serve(target)


urllib.request.urlopen = _urlopen
urllib.request.OpenerDirector.open = _open

try:
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError
except Exception:
    pass
else:
    def _guard_extract_info(self, url, download=True, **kwargs):
        path = os.environ.get("FAKE_YTDLP_LOG", "")
        if path:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"url": url, "download": bool(download)},
                                        ensure_ascii=False) + "\\n")
        raise DownloadError(
            "favourites discovery must not use the video extractor")

    YoutubeDL.extract_info = _guard_extract_info
'''


def sitecustomize_source():
    return SITECUSTOMIZE_SOURCE.replace(
        "__FIXTURES__", repr(json.dumps(FAVORITES_FIXTURES, ensure_ascii=False))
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


def favorites_identity(url):
    """Return ``fid`` for the exact canonical folder address, else ``None``."""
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
    if port is not None or parts.query or parts.fragment:
        return None
    match = re.fullmatch(r"/medialist/detail/ml([1-9][0-9]*)", parts.path)
    return match.group(1) if match else None


def folder_url(fid, style="space", *, tracking=False, trailing=False):
    if style == "space":
        url = f"https://space.bilibili.com/84912/favlist"
        if trailing:
            url += "/"
        url += f"?fid={fid}"
        if tracking:
            url += "&ftype=create&spm_id_from=333.999"
        return url
    host = "bilibili.com" if style == "bare" else "www.bilibili.com"
    url = f"https://{host}/medialist/detail/ml{fid}"
    if trailing:
        url += "/"
    if tracking:
        url += "?spm_id_from=333.999"
    return url


# ---------------------------------------------------------------------------
# Strict address recognition
# ---------------------------------------------------------------------------


class FavoritesRefTest(unittest.TestCase):
    def test_both_public_addresses_share_one_canonical_folder(self):
        cases = (
            folder_url(MAIN_FID, "space"),
            folder_url(MAIN_FID, "space", tracking=True),
            folder_url(MAIN_FID, "space", trailing=True),
            folder_url(MAIN_FID, "www"),
            folder_url(MAIN_FID, "bare"),
            folder_url(MAIN_FID, "www", tracking=True),
            folder_url(MAIN_FID, "www", trailing=True),
            folder_url(MAIN_FID, "space").replace("https://", "http://"),
        )
        for url in cases:
            with self.subTest(url=url):
                ref = bilibili_favorites.favorites_ref(url)
                self.assertIsNotNone(ref, url)
                self.assertEqual(ref.fid, MAIN_FID)
                self.assertEqual(
                    ref.canonical_url,
                    f"https://www.bilibili.com/medialist/detail/ml{MAIN_FID}",
                )

    def test_ambiguous_or_malformed_ids_are_not_recognised(self):
        cases = (
            # Non-unique, zero, leading-zero, missing and malformed fids.
            "https://space.bilibili.com/84912/favlist?fid=1&fid=2",
            "https://space.bilibili.com/84912/favlist?fid=0",
            "https://space.bilibili.com/84912/favlist?fid=007",
            "https://space.bilibili.com/84912/favlist?fid=abc",
            "https://space.bilibili.com/84912/favlist?fid=",
            "https://space.bilibili.com/84912/favlist",
            "https://space.bilibili.com/84912/favlist?ftype=create",
            "https://space.bilibili.com/0/favlist?fid=1",
            "https://space.bilibili.com/007/favlist?fid=1",
            "https://space.bilibili.com/84912/favlist/extra?fid=1",
            # Other folder routes and unrelated pages.
            "https://www.bilibili.com/medialist/detail/ml0",
            "https://www.bilibili.com/medialist/detail/ml007",
            "https://www.bilibili.com/medialist/detail/ml1/extra",
            "https://www.bilibili.com/medialist/play/ml1",
            "https://www.bilibili.com/list/ml1",
            "https://www.bilibili.com/watchlater/#/list",
            "https://space.bilibili.com/84912/video",
            "https://space.bilibili.com/84912/lists/1",
            "https://space.bilibili.com/84912/channel/collectiondetail?sid=1",
            "https://www.bilibili.com/video/BV1xx411c7mD/",
            "https://b23.tv/AbCdEf",
            # Host, port and credential boundaries.
            "https://m.bilibili.com/medialist/detail/ml1",
            "https://space.bilibili.com.evil.test/84912/favlist?fid=1",
            "https://evil.bilibili.com/medialist/detail/ml1",
            "https://space.bilibili.com@evil.test/84912/favlist?fid=1",
            "https://space.bilibili.com:8443/84912/favlist?fid=1",
            "https://user:pw@www.bilibili.com/medialist/detail/ml1",
            "ftp://space.bilibili.com/84912/favlist?fid=1",
            "",
            None,
        )
        for url in cases:
            with self.subTest(url=url):
                self.assertIsNone(bilibili_favorites.favorites_ref(url), url)


# ---------------------------------------------------------------------------
# Worker fixture: real worker, real extractor, synthetic transport
# ---------------------------------------------------------------------------


class WorkerFixtures:
    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-fav-fake-", dir=_scratch()))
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

    def fav_calls(self):
        return [call for call in self.requests() if call.get("kind") == "fav"]


# ---------------------------------------------------------------------------
# Worker protocol tests (inspect_favorites)
# ---------------------------------------------------------------------------


class WorkerFavoritesProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = WorkerFixtures()

    @classmethod
    def tearDownClass(cls):
        cls.fixture.cleanup()

    def inspect_favorites(self, url, *, timeout=60):
        return self.fixture.run(
            {"operation": "inspect_favorites", "url": url}, timeout=timeout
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

    # -- both public routes ------------------------------------------------
    def test_both_public_addresses_return_the_same_folder(self):
        urls = (
            folder_url(MAIN_FID, "space"),
            folder_url(MAIN_FID, "space", tracking=True),
            folder_url(MAIN_FID, "space", trailing=True),
            folder_url(MAIN_FID, "www"),
            folder_url(MAIN_FID, "bare"),
            folder_url(MAIN_FID, "www", tracking=True),
        )
        for url in urls:
            with self.subTest(url=url):
                outcome = self.inspect_favorites(url)
                self.assertEqual(
                    outcome["kind"], "result", (outcome, self.fixture.last_stderr)
                )
                self.assertEqual(outcome.get("title"), MAIN_TITLE)
                self.assert_entries(
                    outcome.get("entries"),
                    [(item["bvid"], item["title"]) for item in MAIN_MEDIAS],
                )
                self.assertEqual(self.fixture.ytdlp_calls(), [])

    def test_production_request_follows_the_pinned_extractor_protocol(self):
        outcome = self.inspect_favorites(folder_url(MAIN_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        calls = self.fixture.requests()
        self.assertEqual(
            [call.get("kind") for call in calls], ["fav"],
            f"only the public folder listing may be read: {calls}",
        )
        listing = calls[0]
        self.assertEqual(listing.get("host"), "api.bilibili.com")
        self.assertEqual(listing.get("path"), "/x/v3/fav/resource/list")
        query = listing.get("query") or {}
        self.assertEqual(query.get("media_id"), MAIN_FID)
        self.assertEqual(query.get("pn"), "1")
        self.assertEqual(query.get("ps"), "20")
        self.assertEqual(self.fixture.ytdlp_calls(), [])

    def test_listing_order_is_the_site_order(self):
        outcome = self.inspect_favorites(folder_url(MAIN_FID, "www"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(
            [item["title"] for item in outcome["entries"]],
            [item["title"] for item in MAIN_MEDIAS],
        )

    def test_pagination_reads_every_page_in_site_order(self):
        outcome = self.inspect_favorites(folder_url(PAGED_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(item["bvid"], item["title"]) for item in PAGED_MEDIAS],
        )
        calls = self.fixture.fav_calls()
        self.assertEqual([call.get("pn") for call in calls], [1, 2, 3], calls)
        self.assertTrue(all(call.get("media_id") == PAGED_FID for call in calls), calls)
        self.assertTrue(all(call.get("ps") == "20" for call in calls), calls)
        self.assertEqual(self.fixture.ytdlp_calls(), [])

    def test_page_that_echoes_an_earlier_page_is_an_explicit_error(self):
        outcome = self.inspect_favorites(folder_url(ECHO_FID, "space"))
        self.assertEqual(
            outcome["kind"], "error",
            f"an endpoint that ignored pn returned a truncated page as complete: {outcome}",
        )
        self.assertIn("重复", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)
        self.assertEqual(
            [call.get("pn") for call in self.fixture.fav_calls()], [1, 2],
            "the echoed page must be rejected when it is read",
        )

    def test_legitimate_partial_overlap_across_pages_is_still_deduped(self):
        outcome = self.inspect_favorites(folder_url(PARTIAL_DUP_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(item["bvid"], item["title"]) for item in PARTIAL_DUP_UNIQUE],
        )
        self.assertEqual(
            [call.get("pn") for call in self.fixture.fav_calls()], [1, 2, 3],
            "a partial overlap must not stop paging",
        )

    # -- skipped and merged rows ------------------------------------------
    def test_non_video_invalid_and_unusable_rows_are_skipped(self):
        outcome = self.inspect_favorites(folder_url(DUPES_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(DUPES_A["bvid"], DUPES_A["title"]),
             (DUPES_B["bvid"], DUPES_B["title"]),
             (DUPES_C["bvid"], DUPES_C["title"])],
        )
        identities = [video_identity(item["url"]) for item in outcome["entries"]]
        for skipped in (DUPES_AUDIO["id"], DUPES_BAD.get("bvid"),
                        DUPES_INVALID["bvid"]):
            self.assertNotIn(skipped, identities)
        self.assertEqual(len(identities), len(set(identities)))

    def test_rows_without_type_are_skipped_even_when_they_carry_a_bvid(self):
        outcome = self.inspect_favorites(folder_url(MISSING_TYPE_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(MISSING_TYPE_VALID["bvid"], MISSING_TYPE_VALID["title"])],
        )
        identities = [video_identity(item["url"]) for item in outcome["entries"]]
        self.assertNotIn(MISSING_TYPE_BV["bvid"], identities)
        self.assertNotIn(f"av{MISSING_TYPE_AV['id']}", identities)

    def test_repeated_bv_learns_aid_and_the_av_row_merges_at_the_first_position(self):
        outcome = self.inspect_favorites(folder_url(MERGE_A_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [("BV1Me5r0m001", "链甲最早"), ("BV1Me5r0m002", "链甲其他")],
        )

    def test_av_only_and_bv_only_merge_when_a_later_row_bridges_both(self):
        outcome = self.inspect_favorites(folder_url(MERGE_B_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [("BV1Me5r0m004", "链乙最早"), ("BV1Me5r0m003", "链乙 BV"),
             ("BV1Me5r0m005", "链乙其他")],
        )

    def test_contradictory_identity_claims_are_explicit_errors(self):
        for label, fid in (("two BVs claim one aid", CONFLICT_AID_FID),
                           ("one BV claims two aids", CONFLICT_BV_FID)):
            with self.subTest(case=label):
                outcome = self.inspect_favorites(folder_url(fid, "space"))
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{label}: contradictory evidence was merged or kept: {outcome}",
                )
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)

    # -- explicit errors ---------------------------------------------------
    def test_empty_folder_is_an_explicit_error(self):
        outcome = self.inspect_favorites(folder_url(EMPTY_FID, "space"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("没有", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)

    def test_private_folder_is_an_explicit_error(self):
        outcome = self.inspect_favorites(folder_url(PRIVATE_FID, "space"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("私密", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)

    def test_info_attr_lowest_bit_marks_a_private_folder_even_with_code_zero(self):
        outcome = self.inspect_favorites(folder_url(PRIVATE_ATTR_FID, "space"))
        self.assertEqual(
            outcome["kind"], "error",
            f"a private attr bit on a code=0 response was treated as a list: {outcome}",
        )
        self.assertIn("私密", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)
        self.assertEqual(
            [call.get("pn") for call in self.fixture.fav_calls()], [1],
            "a private folder must be refused after the first page",
        )

    def test_other_info_attr_bits_do_not_hide_a_public_folder(self):
        outcome = self.inspect_favorites(folder_url(PUBLIC_ATTR_FID, "space"))
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assert_entries(
            outcome.get("entries"),
            [(item["bvid"], item["title"]) for item in MAIN_MEDIAS],
        )

    def test_site_restriction_is_an_explicit_error(self):
        outcome = self.inspect_favorites(folder_url(HTTP412_FID, "space"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("限制", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)

    def test_missing_folder_and_bad_payloads_are_explicit_errors(self):
        for fid in (MISSING_FID, BADJSON_FID, NOINFO_FID, NOMEDIAS_FID):
            with self.subTest(fid=fid):
                outcome = self.inspect_favorites(folder_url(fid, "space"))
                self.assertEqual(outcome["kind"], "error", outcome)
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)

    def test_all_unusable_rows_are_an_explicit_error(self):
        outcome = self.inspect_favorites(folder_url(ALLBAD_FID, "space"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("没有可用", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)

    def test_oversized_folder_is_reported_instead_of_truncated(self):
        outcome = self.inspect_favorites(folder_url(HUGE_FID, "space"))
        self.assertEqual(
            outcome["kind"], "error",
            f"an oversized folder was returned as a complete list: {outcome}",
        )
        self.assertIn("过多", outcome.get("text", ""), outcome)
        self.assertNotIn("entries", outcome)
        self.assertEqual(
            [call.get("pn") for call in self.fixture.fav_calls()], [1],
            "an oversized folder must be refused before reading more pages",
        )

    def test_incomplete_pagination_never_returns_a_truncated_list(self):
        for label, fid in (("missing tail", SHORT_FID),
                           ("mid-lookup failure", FAIL_FID)):
            with self.subTest(case=label):
                outcome = self.inspect_favorites(folder_url(fid, "space"))
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{label}: a half-read folder was returned as complete: {outcome}",
                )
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)

    def test_page_that_contradicts_the_advertised_count_is_an_error(self):
        outcome = self.inspect_favorites(folder_url(COUNT_CHANGE_FID, "space"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertNotIn("entries", outcome)

    def test_has_more_flag_that_contradicts_the_position_is_an_error(self):
        outcome = self.inspect_favorites(folder_url(HASMORE_FID, "space"))
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertNotIn("entries", outcome)

    # -- every other address keeps its route ------------------------------
    def test_other_addresses_are_rejected_without_touching_the_api(self):
        rejected = (
            "https://space.bilibili.com/84912/video",
            "https://space.bilibili.com/84912/lists/456",
            "https://space.bilibili.com/84912/channel/collectiondetail?sid=9",
            "https://space.bilibili.com/84912/favlist?fid=1&fid=2",
            "https://space.bilibili.com/84912/favlist?fid=0",
            "https://space.bilibili.com/84912/favlist",
            "https://www.bilibili.com/medialist/play/ml1",
            "https://www.bilibili.com/medialist/detail/ml1/extra",
            "https://www.bilibili.com/list/ml1",
            "https://www.bilibili.com/watchlater/#/list",
            "https://www.bilibili.com/bangumi/play/ep123456",
            "https://www.bilibili.com/video/BV1Solo61/",
            "https://www.bilibili.com/video/BV1Parts61/?p=2",
            "https://b23.tv/AbCdEf",
            "https://m.bilibili.com/medialist/detail/ml1",
            "https://space.bilibili.com.evil.test/84912/favlist?fid=1",
            "https://space.bilibili.com:8443/84912/favlist?fid=1",
            "https://user:pw@space.bilibili.com/84912/favlist?fid=1",
            "ftp://space.bilibili.com/84912/favlist?fid=1",
        )
        for url in rejected:
            with self.subTest(url=url):
                outcome = self.inspect_favorites(url)
                self.assertEqual(
                    outcome["kind"], "error",
                    f"{url} must not be treated as a favourites folder: {outcome}",
                )
                self.assertTrue(outcome.get("text"), outcome)
                self.assertNotIn("entries", outcome)
                self.assertEqual(
                    self.fixture.requests(), [],
                    f"{url} was rejected but still reached the network",
                )


class DownloadJobFavoritesEntryTest(unittest.TestCase):
    def test_start_favorites_requests_the_dedicated_operation(self):
        from link_downloader.download_job import DownloadJob

        job = DownloadJob()
        try:
            with mock.patch.object(job, "start") as start:
                start_favorites = getattr(job, "start_favorites", None)
                self.assertTrue(
                    callable(start_favorites),
                    "DownloadJob.start_favorites is missing",
                )
                url = folder_url(MAIN_FID, "space")
                start_favorites(url)
                start.assert_called_once()
                args = start.call_args.args
                self.assertEqual(args[0], "inspect_favorites", args)
                self.assertEqual(args[1], url, args)
        finally:
            job.deleteLater()
            _APP.processEvents()


# ---------------------------------------------------------------------------
# Qt fixtures: synthetic inspect_favorites / inspect_collection / inspect_space /
# inspect_parts / download worker
# ---------------------------------------------------------------------------

UI_FID = "9501"
UI_TITLE = "收藏夹夹具"
UI_ENTRIES = (
    {"index": 1, "bvid": "BV1Ui5f0m001", "title": "第一集"},
    {"index": 2, "bvid": "BV1Ui5f0m002", "title": "第二集"},
    {"index": 3, "bvid": "BV1Ui5f0m003", "title": "第三集"},  # multi-part
    {"index": 4, "bvid": "BV1Ui5f0m004", "title": "第四集"},
)

LONG_FID = "9503"
LONG_TITLE = "超长收藏夹总标题" + "收藏内容" * 40  # far beyond the 160-character cap
LONG_ENTRIES = (
    {"index": 1, "bvid": "BV1Lo5f0m001", "title": "开场"},
    {"index": 2, "bvid": "BV1Lo5f0m002", "title": "同名投稿"},
    {"index": 3, "bvid": "BV1Lo5f0m003", "title": "同名投稿"},
    {"index": 4, "bvid": "BV1Lo5f0m004", "title": "尾声"},
)

SPACE_MID, SPACE_TITLE = "9101", "UP 主空间夹具"
SPACE_ENTRIES = (
    {"index": 1, "bvid": "BV1Sp5f0m001", "title": "空间一"},
)
COLLECTION_MID, COLLECTION_SID = "9201", "8201"
COLLECTION_TITLE = "创作者合集回归夹具"
COLLECTION_ENTRIES = (
    {"index": 1, "bvid": "BV1Co5f0m001", "title": "合集一"},
)

SINGLE_ID = "BV1Solo61"
SINGLE_TITLE = "单 P 夹具视频"
MULTI_ID = "BV1Parts61"
MULTI_TITLE = "多 P 夹具视频"
MULTI_PARTS = ("上集", "下集")
AV_ID = "av424244"
AV_TITLE = "AV 夹具视频"
PLAIN_TITLE = "普通单视频夹具"

UI_FAVORITES = {
    UI_FID: {"fid": UI_FID, "title": UI_TITLE, "entries": UI_ENTRIES},
    LONG_FID: {"fid": LONG_FID, "title": LONG_TITLE, "entries": LONG_ENTRIES},
}

# The exact address migrated out of the collection/space old-route cases.
MIGRATED_FID = "789"
MIGRATED_TITLE = "迁移收藏夹夹具"
MIGRATED_ENTRIES = (
    {"index": 1, "bvid": "BV1Mi5f0m001", "title": "迁移收藏一"},
    {"index": 2, "bvid": "BV1Mi5f0m002", "title": "迁移收藏二"},
)
UI_FAVORITES[MIGRATED_FID] = {
    "fid": MIGRATED_FID, "title": MIGRATED_TITLE, "entries": MIGRATED_ENTRIES,
}
UI_SPACES = {
    SPACE_MID: {"mid": SPACE_MID, "title": SPACE_TITLE, "entries": SPACE_ENTRIES},
}
UI_COLLECTIONS = {
    COLLECTION_SID: {"mid": COLLECTION_MID, "title": COLLECTION_TITLE,
                     "entries": COLLECTION_ENTRIES},
}

# Every submission a favourites entry can resolve to, with its part set.
UI_VIDEO_PARTS = {
    "BV1Ui5f0m001": ("唯一片段",),
    "BV1Ui5f0m002": ("唯一片段",),
    "BV1Ui5f0m003": ("上集", "下集"),
    "BV1Ui5f0m004": ("唯一片段",),
    "BV1Lo5f0m001": ("开场",),
    "BV1Lo5f0m002": ("同名投稿",),
    "BV1Lo5f0m003": ("同名投稿",),
    "BV1Lo5f0m004": ("尾声",),
    "BV1Sp5f0m001": ("唯一片段",),
    "BV1Co5f0m001": ("唯一片段",),
    "BV1Mi5f0m001": ("唯一片段",),
    "BV1Mi5f0m002": ("唯一片段",),
}
PART_VIDEOS = {SINGLE_ID: (SINGLE_TITLE, ("唯一片段",)),
               MULTI_ID: (MULTI_TITLE, MULTI_PARTS),
               AV_ID: (AV_TITLE, ("唯一片段",))}


def _strict_folder_parts(url):
    """Return ``(style, fid)`` for a strict public folder address, else None."""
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
        match = re.fullmatch(r"/[1-9][0-9]*/favlist/?", parts.path)
        if match is None:
            return None
        values = parse_qs(parts.query, keep_blank_values=True).get("fid")
        if not values or len(values) != 1:
            return None
        fid = values[0].strip()
        return ("space", fid) if re.fullmatch(r"[1-9][0-9]*", fid) else None
    if host in ("www.bilibili.com", "bilibili.com"):
        match = re.fullmatch(r"/medialist/detail/ml([1-9][0-9]*)/?", parts.path)
        return ("detail", match.group(1)) if match else None
    return None


def ui_favorites_for_url(url):
    parsed = _strict_folder_parts(url)
    return UI_FAVORITES.get(parsed[1]) if parsed else None


def ui_space_for_url(url):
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
    match = re.fullmatch(
        r"/([1-9][0-9]*)(?:/(?:video|upload/video))?/?", parts.path
    )
    return UI_SPACES.get(match.group(1)) if match else None


def ui_collection_for_url(url):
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
        return UI_COLLECTIONS.get((query.get("sid") or [""])[-1])
    return None


def video_parts_for_url(url):
    try:
        match = re.fullmatch(r"/video/([0-9A-Za-z]+)/?", urlsplit(url).path)
    except ValueError:
        return None
    vid = match.group(1) if match else None
    return PART_VIDEOS.get(vid)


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


class SyntheticVideoJob(QObject):
    """In-process stand-in for DownloadJob with favourites discovery support."""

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
        self.start("inspect_collection", url)

    def start_space(self, url):
        self.start("inspect_space", url)

    def start_favorites(self, url):
        """Mirror DownloadJob.start_favorites for the entry page's routing."""
        self.start("inspect_favorites", url)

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
        if operation == "inspect_space":
            fixture = ui_space_for_url(url)
            if fixture is None:
                self._emit({"kind": "error", "text": "UP 主空间仅支持 B 站公开主页。"})
                return
            self._emit({
                "kind": "result", "title": fixture["title"],
                "entries": [
                    {"index": item["index"], "title": item["title"],
                     "url": canonical_video(item["bvid"])}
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
                "kind": "result", "title": fixture["title"],
                "entries": [
                    {"index": item["index"], "title": item["title"],
                     "url": canonical_video(item["bvid"])}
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
                "kind": "result", "title": title,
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
        target.write_bytes(b"synthetic-favorites-video")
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


# --- locating the submission list -----------------------------------------
#
# The contract fixes behaviour, not widget names.  The helper accepts any
# checkable (or multi-select) list/tree whose rows cover submission numbers
# 1..N, so a reused collection selector or a dedicated favourites list both work.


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


class BilibiliFavoritesWindowTest(unittest.TestCase):
    def setUp(self):
        self.windows = []
        self.reset_storage()

    def reset_storage(self):
        """Start each independent scenario with an empty queue and history."""
        self._temp = tempfile.TemporaryDirectory(prefix="bili-fav-ui-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        SyntheticVideoJob.reset()
        StubPanEngine.data_root = self.root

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

    def download_starts(self, window):
        starts = []
        for job in SyntheticVideoJob.instances:
            starts.extend(job.starts)
        return [start for start in starts if start["operation"] == "download"]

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
        self.assertTrue(selector.available(), "no favourites submission list was exposed")
        if check_defaults:
            self.assertEqual(
                selector.selected_indices(), [],
                "favourites submissions must start unchecked",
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

    def folder_record(self, window, fid):
        records = [
            record for record in window.history.search(source="video")
            if favorites_identity(record.reopen_url) == fid
        ]
        self.assertEqual(len(records), 1,
                         [record.reopen_url for record in records])
        return records[0]

    # -- both public routes ------------------------------------------------
    def test_both_folder_addresses_list_submissions_unchecked_and_queue_only_selected(self):
        styles = ("space", "www", "bare")
        for style in styles:
            with self.subTest(style=style):
                self.reset_storage()
                window = self.make_window()
                page = window.link_page
                url = folder_url(UI_FID, style, tracking=True)
                entries = self.parse(window, url)
                self.assertEqual(len(entries), 1)
                entry = self.select_entry(window, 0)
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                self.assertEqual(entry["title"], UI_TITLE)
                self.assertEqual(
                    [start["operation"] for start in page.job.starts],
                    ["inspect_favorites"],
                    "favourites discovery must not resolve each submission",
                )
                selector = self.selector(page, len(UI_ENTRIES))
                self.assertTrue(selector.available(),
                                "no favourites submission list was exposed")
                self.assertEqual(selector.selected_indices(), [])

                record = self.folder_record(window, UI_FID)
                self.assertEqual(record.title, UI_TITLE)
                self.assertEqual(
                    record.reopen_url,
                    f"https://www.bilibili.com/medialist/detail/ml{UI_FID}",
                    "tracking parameters leaked into the history address",
                )

                # With nothing checked, the add action queues nothing.
                page.directory.setText(str(self.downloads))
                page.add_button.click()
                _APP.processEvents()
                self.assertEqual(window.video_queue.tasks, {})

                # Only the checked submissions are queued, each with
                # automatic quality.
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
                self.assertEqual(
                    [start["operation"] for start in page.job.starts],
                    ["inspect_favorites"],
                )
                self.assertEqual(
                    len(self.download_starts(window)), 2,
                    "a submission that was not checked was downloaded",
                )
                self._close(window)
                self.windows.remove(window)

    def test_existing_routes_are_not_taken_over_by_the_favorites_flow(self):
        cases = (
            (f"https://space.bilibili.com/{SPACE_MID}/video", ["inspect_space"]),
            (f"https://space.bilibili.com/{COLLECTION_MID}/lists/{COLLECTION_SID}",
             ["inspect_collection"]),
            ("https://space.bilibili.com/123/lists/456?type=series", ["inspect"]),
            ("https://www.bilibili.com/watchlater/#/list", ["inspect"]),
            (f"https://www.bilibili.com/medialist/play/ml{UI_FID}", ["inspect"]),
            (f"https://www.bilibili.com/video/{SINGLE_ID}/", ["inspect_parts", "inspect"]),
            (f"https://www.bilibili.com/video/{AV_ID}/", ["inspect_parts", "inspect"]),
            (f"https://www.bilibili.com/video/{MULTI_ID}/?p=2", ["inspect_parts"]),
            ("https://b23.tv/AbCdEf", ["inspect"]),
        )
        for url, expected in cases:
            with self.subTest(url=url):
                window = self.make_window()
                entries = self.parse(window, url)
                self.assertEqual(len(entries), 1)
                entry = self.select_entry(window, 0)
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                operations = [start["operation"] for start in window.link_page.job.starts]
                self.assertNotIn("inspect_favorites", operations, url)
                self.assertEqual(operations, expected, url)

    def test_migrated_old_route_addresses_explicitly_use_the_favorites_operation(self):
        urls = (
            "https://space.bilibili.com/12345/favlist?fid=789",
            "https://space.bilibili.com/9101/favlist?fid=789",
            "https://www.bilibili.com/medialist/detail/ml789",
        )
        for url in urls:
            with self.subTest(url=url):
                window = self.make_window()
                entries = self.parse(window, url)
                self.assertEqual(len(entries), 1)
                entry = self.select_entry(window, 0)
                self.assertEqual(entry["status"], "ready", entry.get("message"))
                self.assertEqual(entry["title"], MIGRATED_TITLE)
                self.assertEqual(
                    [start["operation"] for start in window.link_page.job.starts],
                    ["inspect_favorites"],
                    "the migrated address must use the dedicated favourites operation",
                )
                selector = self.selector(window.link_page, len(MIGRATED_ENTRIES))
                self.assertTrue(selector.available())
                self.assertEqual(selector.selected_indices(), [])
                record = self.folder_record(window, MIGRATED_FID)
                self.assertEqual(
                    record.reopen_url,
                    f"https://www.bilibili.com/medialist/detail/ml{MIGRATED_FID}",
                )
                self._close(window)
                self.windows.remove(window)

    # -- multi-part submission defaults to P1 ------------------------------
    def test_multi_part_submission_downloads_p1_and_the_ui_says_so(self):
        window = self.make_window()
        page = window.link_page
        entries = self.parse(window, folder_url(UI_FID, "space"))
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
        entries = self.parse(window, folder_url(UI_FID, "space"))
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
        self.assertEqual(entries[0]["status"], "queued")

    # -- long titles keep the submission number ----------------------------
    def test_long_folder_and_entry_titles_keep_the_sequence_number(self):
        self.assertGreater(len(LONG_TITLE), 160)
        window = self.make_window()
        entry, _selector = self.enqueue_selected(
            window, folder_url(LONG_FID, "www"), [2, 3],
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

    # -- history: canonical folder and per-submission files ----------------
    def test_folder_history_keeps_canonical_address_and_binds_each_file(self):
        window = self.make_window()
        url = folder_url(UI_FID, "space", tracking=True)
        entry, _selector = self.enqueue_selected(
            window, url, [1, 2], entry_count=len(UI_ENTRIES)
        )
        records = list(window.history.search(source="video"))
        folders = [
            record for record in records
            if favorites_identity(record.reopen_url) == UI_FID
        ]
        self.assertEqual(len(folders), 1, [record.reopen_url for record in records])
        self.assertEqual(folders[0].title, UI_TITLE)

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

        # The stored canonical address reopens the whole folder, unchecked,
        # from the history page itself.
        window.history_page.refresh()
        target = next(
            number for number, record in enumerate(window.history_page.entries)
            if favorites_identity(record.reopen_url) == UI_FID
        )
        window.history_page.items.setCurrentItem(
            window.history_page.items.topLevelItem(target)
        )
        self.assertTrue(window.history_page.reopen_button.isEnabled())
        starts_before = len(window.link_page.job.starts)
        window.history_page.reopen_button.click()
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active),
            "history reopen did not finish",
        )
        reopened = self.select_entry(window, 0)
        self.assertEqual(reopened["status"], "ready", reopened.get("message"))
        self.assertEqual(
            [start["operation"] for start in window.link_page.job.starts[starts_before:]],
            ["inspect_favorites"],
            "history reopen must use the dedicated favourites operation",
        )
        selector = self.selector(window.link_page, len(UI_ENTRIES))
        self.assertTrue(selector.available())
        self.assertEqual(selector.selected_indices(), [])

    # -- restart -----------------------------------------------------------
    def test_restart_keeps_folder_history_and_completed_submission_files(self):
        window = self.make_window()
        entry, _selector = self.enqueue_selected(
            window, folder_url(UI_FID, "www"), [1, 2],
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
        folders = [
            record for record in records
            if favorites_identity(record.reopen_url) == UI_FID
        ]
        self.assertEqual(len(folders), 1, [record.reopen_url for record in records])
        recorded = {}
        for record in records:
            vid = video_identity(record.reopen_url)
            if vid in tasks:
                self.assertEqual(len(record.files), 1, record)
                recorded[vid] = str(record.files[0].path)
        self.assertEqual(recorded, {vid: task["filePath"] for vid, task in tasks.items()})

        window.reopen_history("video", folders[0].reopen_url)
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active),
            "favourites reopen after restart did not finish",
        )
        reopened = self.select_entry(window, 0)
        self.assertEqual(reopened["status"], "ready", reopened.get("message"))
        self.assertEqual(
            self.selector(window.link_page, len(UI_ENTRIES)).selected_indices(), []
        )

    # -- schema stays untouched --------------------------------------------
    def test_favorites_flow_does_not_change_the_sqlite_schema(self):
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
            window, folder_url(UI_FID, "space"), [1],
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
