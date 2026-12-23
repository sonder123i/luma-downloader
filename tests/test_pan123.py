"""Independent offline acceptance for the 123 cloud drive (pan123) source.

The suite is written against the public contracts in ``.tmp/drive-provider-
research.md`` (sections 3, 5, 6.2 and 10) and ``AB-SPEC.md``:

* input: the source value is ``pan123``; the six documented hosts, the numeric
  ``<digits>.share.123pan.cn/123pan/<key>`` form and ``.html`` links are
  recognized with strict host validation, and the share key is preserved;
  ``pwd``/``password``/``passcode`` (including percent-encoded names) are
  separated from the address; duplicate merge and conflicting-code reporting
  follow spec A and stay inside one provider.
* history: the canonical address returned by the pinned engine is used for
  reopen; no access code reaches SQLite, error text or ordinary logs.
* page: ``detect/openShare/listDir/addShareTasks`` and
  ``startQR/pollQR/accounts/refreshAccount`` keep working; a signed-out user
  may browse a share and is guided to the 123 App/WeChat QR before download;
  a sign-in can be retried and an expired sign-in asks to sign in again; a
  nickname that could be a phone number is not shown verbatim.
* queue: the existing ``("pan", taskId)`` key and binding/backfill/idempotency
  rules are unchanged; the engine owns the conditional 5113 temporary transfer
  and cleanup, the client only renders the phase; only ``completed`` with a
  final absolute ``filePath`` is recorded.

Everything runs offline: offscreen Qt, isolated temporary directories, a
synthetic engine and synthetic video worker, and synthetic links.  The one
optional probe starts the pinned ``pan-engine.exe`` for ``detect``/``accounts``
only, with disposable ``-data``/``-download`` directories; it does not sign in,
does not use a personal account or ``AppData`` and makes no network request.

The following steps still require a real, authorized 123 account and are
therefore *not* claimed by this offline run (see research section 6.2):

1. Sign in with an authorized account through the 123 App/WeChat QR; check
   ``accounts.loggedIn`` and that it survives an engine restart.
2. Download a self-owned ~200 KB file and one file in a sub-directory; verify
   ``saveDir`` follows ``Entry.path`` and the final file is the expected one.
3. Pause a >=50 MB file between 30% and 60%; check ``state.segments`` and
   ``.pandl``; resume and confirm ``downloaded`` does not reset, then verify
   the final MD5 equals the share ``Etag``.
4. A share whose access code is wrong/absent/correct: only the last opens;
   the saved history address never contains a code.
5. If the sharer's traffic is exhausted (5113), confirm the engine creates the
   temporary transfer folder, the client only shows the phase, the temporary
   file is trashed after completion (``cleaned=true``, no leftover
   ``cleanups``), and a restart does not delete another task's file.
6. Kill the process or drop the network mid-download; confirm the restarted
   task is resumable and that a failing cleanup is retried.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import __main__ as main_module  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import pan_dialogs as pan_dialogs_module  # noqa: E402
from link_downloader import pan_page as pan_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.history import SOURCES, HistoryStore  # noqa: E402
from link_downloader.history_bridge import HistoryBridge, reopen_url_for  # noqa: E402
from link_downloader.link_input import InputIssue, LinkCandidate, parse_links  # noqa: E402
from link_downloader.pan_engine import PROVIDERS, error_text  # noqa: E402

PAN_BINARY = ROOT / ".tools" / "bin" / "pan-engine.exe"

NO_CODE_KEY = "ShareNoCode"
CODED_KEY = "ShareCoded"
ACCESS_CODE = "R7k2"
NO_CODE_URL = f"https://www.123pan.com/s/{NO_CODE_KEY}"
CODED_URL = f"https://www.123pan.com/s/{CODED_KEY}"
CODES = (ACCESS_CODE, "Xx11", "Aa11", "Bb22", "Cc33", "Dd44", "Ee55", "Ff66", "4321")

# A 1x1 PNG, only used to keep the QR widget non-null in the dialog test.
QR_IMAGE = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadPan123Test")


def _scratch() -> str:
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return str(path)


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _APP.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    _APP.processEvents()
    return predicate()


# ---------------------------------------------------------------------------
# synthetic video worker (the shared entry also routes a video link)
# ---------------------------------------------------------------------------


class FakeVideoJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.starts = []

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append({"operation": operation, "url": url})
        self.active = True
        if operation == "inspect":
            QTimer.singleShot(0, self, lambda: self._done())
        else:
            QTimer.singleShot(0, self, lambda: self._done_download(url, directory))

    def _done(self):
        self.active = False
        self.completed.emit(
            {"kind": "result", "title": "123 夹具视频", "heights": [1080, 720]}
        )

    def _done_download(self, url, directory):
        self.active = False
        path = Path(directory or ".") / "pan123-fixture.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video")
        self.completed.emit({"kind": "result", "path": str(path)})

    def cancel(self):
        self.active = False


# ---------------------------------------------------------------------------
# synthetic pan engine: pan123 + the existing providers
# ---------------------------------------------------------------------------


class FakePanEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    HOSTS = (
        "www.123pan.com", "123pan.cn", "123684.com", "123865.com",
        "123912.com", "123592.com",
    )
    PHONE_NICKNAME = "13800138000"
    NEED_LOGIN = "123云盘需要登录后才能下载，请先扫码登录"
    EXPIRED = "登录已失效，请重新登录"

    def __init__(self, data_dir):
        super().__init__()
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.online = False
        self.closing = False
        self.running = False
        self.calls = []
        self.sessions = {}
        self.list_tasks = []
        self.defer_add = False
        self.pending_add = None
        self.pan_logged_in = False
        self.pan_expired = False
        self._session_number = 0

    # -- transport -------------------------------------------------------
    def start(self):
        pass

    def shutdown(self):
        self.closing = True
        self.online = False

    def cancel(self, _request_id):
        pass

    def request(self, method, params=None, callback=None):
        params = dict(params or {})
        self.calls.append((method, params))
        if not self.online or self.closing:
            if callback is not None:
                callback(None, "网盘引擎未连接。")
            return 0
        if method == "addShareTasks" and self.defer_add:
            self.pending_add = (callback, params)
            return len(self.calls)
        result, error = self.handle(method, params)
        if callback is not None:
            callback(result, error)
        return len(self.calls)

    # -- protocol --------------------------------------------------------
    def account(self, provider):
        if provider == "pan123":
            return {
                "provider": "pan123",
                "providerName": "123云盘",
                "loggedIn": self.pan_logged_in,
                "nickname": self.PHONE_NICKNAME if self.pan_logged_in else "",
                "canLogin": True,
                "note": "支持 123云盘 App 或微信扫码登录",
            }
        return {"provider": provider, "loggedIn": True, "nickname": "fixture",
                "canLogin": True}

    def handle(self, method, params):
        if method == "accounts":
            return [self.account(name) for name in ("pan123", "baidu", "quark")], ""
        if method == "pendingCaptchas":
            return [], ""
        if method == "refreshAccount":
            provider = params.get("provider")
            if provider == "pan123" and self.pan_expired:
                return None, self.EXPIRED
            return self.account(provider or "pan123"), ""
        if method == "detect":
            return {"shares": self.detected_parts(params.get("text", "")),
                    "direct": [], "unknown": []}, ""
        if method == "openShare":
            return self.open_share(params)
        if method == "listDir":
            if params.get("dirId") == "123-dir":
                return [dict(item) for item in self.FOLDER_ENTRIES], ""
            return [], ""
        if method == "addShareTasks":
            provider = self.sessions.get(params.get("sessionId"), "")
            if provider == "pan123" and not self.pan_logged_in:
                return None, self.NEED_LOGIN
            return {"added": self.tasks_for(provider, params.get("entries") or [],
                                            params.get("saveDir") or ""),
                    "errors": []}, ""
        if method == "closeShare":
            self.sessions.pop(params.get("sessionId"), None)
            return True, ""
        if method == "listTasks":
            return [dict(task) for task in self.list_tasks], ""
        if method in {"pause", "resume"}:
            return True, ""
        return None, ""

    def detected_parts(self, text):
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        key = self.share_key(host, parts.path)
        if key is not None:
            if parts.port is not None:
                # The pinned engine rejects an explicit default port and
                # reports the whole address as unknown.
                return []
            return [{
                "provider": "pan123",
                "providerName": "123云盘",
                "url": f"https://www.123pan.com/s/{key}",
                "id": key,
                "pwd": "",
            }]
        if host == "pan.baidu.com":
            return [{"provider": "baidu", "url": text, "id": "b-fixture", "pwd": ""}]
        if host == "pan.quark.cn":
            return [{"provider": "quark", "url": text, "id": "q-fixture", "pwd": ""}]
        return []

    @classmethod
    def share_key(cls, host, path):
        segments = [item for item in path.split("/") if item]
        if host in cls.HOSTS and len(segments) >= 2 and segments[0] == "s":
            key = segments[1]
        elif (len(labels := host.split(".")) == 4
              and labels[1:] == ["share", "123pan", "cn"]
              and labels[0].isdigit() and len(segments) >= 2
              and segments[0] == "123pan"):
            key = segments[1]
        else:
            return None
        key = re.sub(r"(?i)\.html$", "", key)
        # The pinned engine matches the leading id characters only; simulate
        # that truncation so the page's share-id consistency guard is tested.
        match = re.match(r"[A-Za-z0-9_-]+", key)
        return match.group(0) if match else None

    ROOT_ENTRIES = [
        {"id": "123-dir", "name": "123文件夹", "isDir": True, "size": -1,
         "path": "123文件夹"},
    ]
    FOLDER_ENTRIES = [
        {"id": "123-file-1", "name": "甲.txt", "isDir": False, "size": 12,
         "path": "123文件夹/甲.txt"},
        {"id": "123-file-2", "name": "乙.txt", "isDir": False, "size": 34,
         "path": "123文件夹/乙.txt"},
    ]

    def open_share(self, params):
        link = params.get("link") or {}
        provider = link.get("provider")
        password = params.get("pwd", "")
        if provider == "pan123":
            key = link.get("id") or self.share_key("", urlsplit(link.get("url", "")).path)
            if key == CODED_KEY and password != ACCESS_CODE:
                return {"needPassword": True, "passwordLabel": "提取码",
                        "wrongPassword": bool(password)}, ""
            self._session_number += 1
            session = f"pan123-session-{self._session_number}"
            self.sessions[session] = "pan123"
            return {
                "sessionId": session,
                "title": "123夹具分享",
                "entries": [dict(item) for item in self.ROOT_ENTRIES],
                "needPassword": False,
                "downloadNote": "" if self.pan_logged_in else self.NEED_LOGIN,
            }, ""
        if provider == "baidu":
            self._session_number += 1
            session = f"baidu-session-{self._session_number}"
            self.sessions[session] = "baidu"
            return {"sessionId": session, "title": "百度夹具分享",
                    "entries": [{"id": "b-dir", "name": "合集", "isDir": True,
                                 "size": -1}],
                    "downloadNote": ""}, ""
        if provider == "quark":
            self._session_number += 1
            session = f"quark-session-{self._session_number}"
            self.sessions[session] = "quark"
            return {"sessionId": session, "title": "夸克夹具分享",
                    "entries": [{"id": "q-file", "name": "单集.mkv",
                                 "isDir": False, "size": 13}],
                    "downloadNote": ""}, ""
        return None, "未知来源"

    def tasks_for(self, provider, entries, save_dir):
        if provider != "pan123":
            return [{
                "id": f"{provider}-{entry.get('id')}",
                "provider": provider,
                "name": entry.get("name", "fixture.bin"),
                "status": "queued",
                "size": entry.get("size", 0),
                "downloaded": 0,
                "saveDir": save_dir,
            } for entry in entries]
        return [{
            "id": f"pan123-{entry['id']}",
            "provider": "pan123",
            "name": entry.get("name", "fixture.bin"),
            "status": "queued",
            "size": entry.get("size", 0),
            "downloaded": 0,
            "saveDir": save_dir,
        } for entry in entries]

    def pending_tasks(self):
        if self.pending_add is None:
            return []
        _callback, params = self.pending_add
        provider = self.sessions.get(params.get("sessionId"), "pan123")
        return self.tasks_for(provider, params.get("entries") or [],
                              params.get("saveDir") or "")

    def reply_add(self):
        callback, params = self.pending_add
        self.pending_add = None
        provider = self.sessions.get(params.get("sessionId"), "pan123")
        tasks = self.tasks_for(provider, params.get("entries") or [],
                               params.get("saveDir") or "")
        callback({"added": tasks, "errors": []}, "")
        return tasks


class FakeLoginDialog(QObject):
    """Stand-in for the QR dialog; records which provider was guided."""

    logged_in = Signal(dict)
    finished = Signal()

    instances: list["FakeLoginDialog"] = []

    def __init__(self, engine, provider, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.provider = provider
        self.generated = 0
        FakeLoginDialog.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []

    def open(self):
        pass

    def generate(self):
        self.generated += 1

    def accept(self):
        self.finished.emit()

    def reject(self):
        self.finished.emit()


class FakeVideoQueue(QObject):
    """The pieces of ``VideoQueue`` that ``DownloadQueue`` touches."""

    changed = Signal(object)
    storage_error = Signal(str)

    def __init__(self):
        super().__init__()
        self.tasks = {}
        self.error = ""
        self.writable = True
        self.current = None

    def cancel(self, _task_id):
        pass

    def retry(self, _task_id):
        pass

    def shutdown(self):
        pass


# ---------------------------------------------------------------------------
# 1. input: hosts, share keys, access-code aliases and A rules
# ---------------------------------------------------------------------------


class Pan123InputTests(unittest.TestCase):
    def test_documented_hosts_are_pan123_and_keep_the_share_key(self):
        for host in FakePanEngine.HOSTS:
            with self.subTest(host=host):
                result = parse_links(f"https://{host}/s/AbCdEf-123456")
                self.assertEqual(len(result), 1, result)
                candidate = result[0]
                self.assertIsInstance(candidate, LinkCandidate)
                self.assertEqual(candidate.source, "pan123")
                self.assertEqual(
                    candidate.url,
                    "https://www.123pan.com/s/AbCdEf-123456",
                    "every documented host must use the engine canonical address",
                )

    def test_numeric_share_subdomain_and_html_keep_the_share_key(self):
        numeric = parse_links(
            "https://1000000001.share.123pan.cn/123pan/AbCdEf-g1H2?pwd=4321#"
        )
        self.assertEqual(len(numeric), 1, numeric)
        candidate = numeric[0]
        self.assertIsInstance(candidate, LinkCandidate)
        self.assertEqual(candidate.source, "pan123")
        self.assertIn("AbCdEf-g1H2", candidate.url)
        self.assertEqual(candidate.password, "4321")
        self.assertNotIn("pwd=", candidate.url)

        html = parse_links(
            "https://www.123pan.com/s/BYzrVv-bvCA3.html 提取码: W9x8"
        )
        self.assertEqual(len(html), 1, html)
        candidate = html[0]
        self.assertIsInstance(candidate, LinkCandidate)
        self.assertEqual(candidate.source, "pan123")
        self.assertIn("BYzrVv-bvCA3", candidate.url)
        self.assertEqual(candidate.password, "W9x8")
        self.assertNotIn("W9x8", repr(candidate))

    def test_three_code_aliases_and_percent_encoding(self):
        cases = [
            ("pwd", "Ab12"),
            ("password", "Bb22"),
            ("passcode", "Cc33"),
            ("%70wd", "Dd44"),
            ("%70assword", "Ee55"),
            ("pass%63ode", "Ff66"),
            ("pwd", "R%37k2"),
        ]
        for index, (name, value) in enumerate(cases):
            with self.subTest(name=name, value=value):
                text = (
                    f"https://www.123pan.com/s/Alias{index}?shareid=7&{name}={value}"
                )
                result = parse_links(text)
                self.assertEqual(len(result), 1, result)
                candidate = result[0]
                self.assertIsInstance(candidate, LinkCandidate)
                self.assertEqual(candidate.source, "pan123")
                expected = {"R%37k2": "R7k2"}.get(value, value)
                self.assertEqual(candidate.password, expected)
                self.assertEqual(
                    candidate.url, f"https://www.123pan.com/s/Alias{index}"
                )
                for secret in (value, expected):
                    self.assertNotIn(secret, candidate.url)
                    self.assertNotIn(secret, repr(candidate))

    def test_duplicate_merge_and_conflict_stay_inside_pan123(self):
        merged = parse_links("\n".join([
            f"https://www.123pan.com/s/{CODED_KEY}",
            f"https://www.123pan.com/s/{CODED_KEY}?password={ACCESS_CODE}",
        ]))
        self.assertEqual(len(merged), 1, merged)
        self.assertIsInstance(merged[0], LinkCandidate)
        self.assertEqual(merged[0].line, 1)
        self.assertEqual(merged[0].password, ACCESS_CODE)

        conflicted = parse_links("\n".join([
            f"https://www.123pan.com/s/{CODED_KEY}?pwd=Aa11",
            f"https://www.123pan.com/s/{CODED_KEY}?passcode=Bb22",
            "https://pan.quark.cn/s/fixture 提取码：Qk34",
        ]))
        self.assertEqual(len(conflicted), 2, conflicted)
        issue, quark = conflicted
        self.assertIsInstance(issue, InputIssue)
        self.assertEqual((issue.line, issue.code), (1, "conflicting_password"))
        self.assertIn("确认", issue.message)
        for code in ("Aa11", "Bb22"):
            self.assertNotIn(code, issue.message)
        self.assertIsInstance(quark, LinkCandidate)
        self.assertEqual(quark.password, "Qk34")

    def test_inline_and_next_line_codes_follow_spec_a(self):
        inline = parse_links(f"https://www.123pan.com/s/{NO_CODE_KEY} 提取码：Aa11")
        self.assertEqual(len(inline), 1, inline)
        self.assertEqual(inline[0].password, "Aa11")

        following = parse_links("\n".join([
            f"https://www.123pan.com/s/{NO_CODE_KEY}",
            "访问码: Bb22",
        ]))
        self.assertEqual(len(following), 1, following)
        self.assertIsInstance(following[0], LinkCandidate)
        self.assertEqual(following[0].password, "Bb22")

        two = parse_links(
            "https://www.123pan.com/s/K1-aaa 提取码: Cc33 "
            "https://www.123pan.com/s/K2-bbb 访问码: Dd44"
        )
        self.assertEqual(len(two), 2, two)
        self.assertEqual([item.password for item in two], ["Cc33", "Dd44"])

    def test_mixed_batch_keeps_each_access_code_isolated(self):
        text = "\n".join([
            "https://www.bilibili.com/video/BV1Pan123/?p=2",
            "百度网盘：https://pan.baidu.com/s/1Fixture?pwd=Ab12，提取码：Ab12",
            f"123云盘：https://1000000001.share.123pan.cn/123pan/{CODED_KEY}.html"
            f"?%70assword={ACCESS_CODE}",
            f"https://www.123865.com/s/{NO_CODE_KEY} 提取码：Xx11",
            "这一行没有链接",
            "夸克网盘：https://pan.quark.cn/s/fixture",
            "提取码: Qk34",
        ])
        result = parse_links(text)
        self.assertEqual(len(result), 6, result)
        self.assertEqual([item.line for item in result], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            [item.source if isinstance(item, LinkCandidate) else item.code
             for item in result],
            ["video", "baidu", "pan123", "pan123", "no_url", "quark"],
        )
        video, baidu, coded, plain, issue, quark = result
        self.assertIsNone(video.password)
        self.assertEqual(baidu.password, "Ab12")
        self.assertEqual(coded.password, ACCESS_CODE)
        self.assertEqual(plain.password, "Xx11")
        self.assertEqual(quark.password, "Qk34")
        self.assertEqual(issue.code, "no_url")
        for candidate in (video, baidu, coded, plain, quark):
            for code in CODES:
                self.assertNotIn(code, repr(candidate))

        # A code written after one provider must not leak onto the next one.
        forward = parse_links("\n".join([
            f"https://www.123pan.com/s/{NO_CODE_KEY} 提取码：Aa11",
            "https://pan.quark.cn/s/fixture",
            "https://www.bilibili.com/video/BV1After/",
        ]))
        self.assertEqual(len(forward), 3, forward)
        self.assertEqual(forward[0].password, "Aa11")
        self.assertIsNone(forward[1].password)
        self.assertIsNone(forward[2].password)

        backward = parse_links("\n".join([
            "https://pan.quark.cn/s/fixture 提取码：Qk34",
            f"https://www.123pan.com/s/{NO_CODE_KEY}",
        ]))
        self.assertEqual(len(backward), 2, backward)
        self.assertEqual(backward[0].password, "Qk34")
        self.assertIsNone(backward[1].password)

    def test_lookalike_hosts_are_not_pan123(self):
        lookalikes = [
            "https://www.123pan.com.example.test/s/AbCdEf-123456",
            "https://123pan.com.evil.test/s/AbCdEf-123456",
            "https://x.share.123pan.cn/123pan/AbCdEf-123456",
            "https://1000000001.share.123pan.cn.example.test/123pan/AbCdEf-123456",
        ]
        for text in lookalikes:
            with self.subTest(text=text):
                result = parse_links(text)
                self.assertEqual(len(result), 1, result)
                self.assertIsInstance(result[0], LinkCandidate)
                self.assertEqual(result[0].source, "video")

        userinfo = parse_links(
            "https://user:u5erPw@www.123pan.com/s/AbCdEf-123456"
        )
        self.assertEqual(len(userinfo), 1, userinfo)
        self.assertIsInstance(userinfo[0], InputIssue)
        self.assertEqual(userinfo[0].code, "invalid_url")


# ---------------------------------------------------------------------------
# 2. engine text, QR guidance and source labels
# ---------------------------------------------------------------------------


class Pan123EngineTextTests(unittest.TestCase):
    def test_provider_label_is_registered(self):
        self.assertEqual(PROVIDERS.get("pan123"), "123云盘")

    def test_error_text_guides_login_instead_of_calling_it_invalid(self):
        need_login = error_text(FakePanEngine.NEED_LOGIN, "回退文案")
        self.assertIn("登录", need_login)
        self.assertNotIn("无效", need_login)

        expired = error_text(FakePanEngine.EXPIRED, "回退文案")
        self.assertIn("重新", expired)
        self.assertIn("登录", expired)

        missing = error_text("分享不存在、已取消或已过期", "回退文案")
        self.assertIn("链接", missing)

        # The UI branch also handles a missing/wrong code, but a failed 123
        # task carrying the engine text must still read as an access-code
        # problem and must never echo the code value back.
        wrong = error_text("提取码不正确", "回退文案")
        self.assertIn("提取码", wrong)
        leaked = error_text("提取码不正确：R7k2", "回退文案")
        self.assertNotIn("R7k2", leaked)


class Pan123DialogTests(unittest.TestCase):
    class StubEngine:
        def __init__(self):
            self.calls = []

        def request(self, method, params=None, callback=None):
            self.calls.append((method, params or {}))
            return len(self.calls)

        def cancel(self, _request_id):
            pass

    def test_pan123_qr_instruction_names_the_app_and_wechat(self):
        engine = self.StubEngine()
        dialog = pan_dialogs_module.LoginDialog(engine, "pan123", None)
        self.addCleanup(dialog.deleteLater)
        self.assertIn("123", dialog.windowTitle())
        dialog.generate()
        self.assertEqual(engine.calls[-1], ("startQR", {"provider": "pan123"}))
        with mock.patch.object(
            pan_dialogs_module, "decode_image", lambda _data: QPixmap(4, 4)
        ):
            dialog.show_code({"id": "qr-pan123", "image": QR_IMAGE}, "")
        instruction = dialog.instruction.text()
        self.assertIn("123", instruction)
        self.assertIn("微信", instruction)
        self.assertNotIn("百度", instruction)
        self.assertEqual(dialog.status.text(), "等待扫码…")

        dialog.poll()
        self.assertEqual(engine.calls[-1],
                         ("pollQR", {"provider": "pan123", "qrId": "qr-pan123"}))
        dialog.poll_result({"state": "scanned"}, "")
        self.assertIn("确认", dialog.status.text())
        dialog.poll_result({"state": "expired"}, "")
        self.assertIn("过期", dialog.status.text())
        dialog.timer.stop()
        _APP.processEvents()

    def test_pan123_confirmed_poll_reports_the_account_and_closes(self):
        engine = self.StubEngine()
        dialog = pan_dialogs_module.LoginDialog(engine, "pan123", None)
        self.addCleanup(dialog.deleteLater)
        received = []
        dialog.logged_in.connect(received.append)
        dialog.qr_id = "qr-pan123"
        account = {"provider": "pan123", "loggedIn": True, "nickname": ""}
        dialog.poll_result({"state": "confirmed", "account": account}, "")
        self.assertEqual(received, [account])
        self.assertFalse(dialog.isVisible())
        dialog.timer.stop()
        _APP.processEvents()


# ---------------------------------------------------------------------------
# 3. history: pan123 source, canonical reopen URL, no access code anywhere
# ---------------------------------------------------------------------------


class Pan123HistoryTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="pan123-history-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.db = self.root / "history.sqlite3"

    def test_source_registered_and_three_alias_codes_rejected(self):
        self.assertIn("pan123", SOURCES)
        store = HistoryStore(self.db)
        self.addCleanup(store.close)
        rejected = [
            (f"{CODED_URL}?pwd=Aa11", "Aa11"),
            (f"{CODED_URL}?password=Bb22", "Bb22"),
            (f"{CODED_URL}?passcode=Cc33", "Cc33"),
            (f"{CODED_URL}?%70wd=Dd44", "Dd44"),
            (f"{CODED_URL}?%70assword=Ee55", "Ee55"),
            (f"{CODED_URL}?pass%63ode=Ff66", "Ff66"),
        ]
        for url, code in rejected:
            with self.subTest(url=url):
                with self.assertRaises(ValueError) as caught:
                    store.record_parsed(source="pan123", reopen_url=url, title="不应写入")
                message = str(caught.exception)
                self.assertNotIn(code, message)
                self.assertNotIn("123pan", message)
        self.assertEqual(store.search(source="pan123"), ())

        history_id = store.record_parsed(
            source="pan123",
            reopen_url=f"{CODED_URL}?shareid=42",
            title="合法分享参数",
        )
        self.assertEqual(store.search("shareid=42")[0].history_id, history_id)
        self.assertEqual(store.search(source="pan123")[0].reopen_url,
                         f"{CODED_URL}?shareid=42")

    def test_bridge_strips_all_code_aliases_and_keeps_other_parameters(self):
        for name in ("pwd", "password", "passcode", "%70wd", "%70assword",
                     "pass%63ode"):
            with self.subTest(name=name):
                url = f"{CODED_URL}?shareid=42&{name}=Zz99"
                safe = reopen_url_for("pan123", url)
                self.assertEqual(safe, f"{CODED_URL}?shareid=42")

        self.assertIsNone(reopen_url_for(
            "pan123",
            "https://user:secret@www.123pan.com/s/AbCdEf-123456",
        ))
        self.assertEqual(
            reopen_url_for("pan123", "https://www.123pan.com/s/AbCdEf-123456"),
            "https://www.123pan.com/s/AbCdEf-123456",
        )

        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        history_id = bridge.record_parsed(
            "pan123", f"{CODED_URL}?pwd=Aa11&shareid=42", "123夹具分享"
        )
        self.assertIsNotNone(history_id)
        entry = bridge.search(source="pan123")[0]
        self.assertEqual(entry.reopen_url, f"{CODED_URL}?shareid=42")
        raw = self.db.read_bytes()
        for code in ("Aa11", "Zz99"):
            self.assertNotIn(code.encode(), raw)

    def test_only_completed_absolute_paths_are_recorded_and_bind_backfills(self):
        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        history_id = bridge.record_parsed("pan123", CODED_URL, "完成门槛")
        bridge.bind(history_id, "pan123-done")

        final_path = self.root / "downloads" / "甲.txt"
        final_path.parent.mkdir()
        final_path.write_bytes(b"fixture")
        save_dir_only = {"id": "pan123-done", "provider": "pan123",
                         "status": "completed", "saveDir": str(final_path.parent)}
        self.assertIsNone(bridge.observe(save_dir_only))
        self.assertIsNone(bridge.observe({**save_dir_only,
                                          "filePath": "relative/甲.txt"}))
        self.assertIsNone(bridge.observe({**save_dir_only, "status": "failed",
                                          "filePath": str(final_path)}))
        self.assertEqual(
            bridge.observe({**save_dir_only, "filePath": str(final_path)}),
            "recorded",
        )
        self.assertEqual(
            bridge.observe({**save_dir_only, "filePath": str(final_path)}),
            "duplicate",
        )

        # A completion that arrives before the enqueue reply is kept and
        # written once the task id is bound.
        pending_id = bridge.record_parsed("pan123", NO_CODE_URL, "先完成后绑定")
        pending_path = self.root / "downloads" / "乙.txt"
        pending_path.write_bytes(b"fixture")
        self.assertEqual(
            bridge.observe({"id": "pan123-late", "provider": "pan123",
                            "status": "completed", "filePath": str(pending_path)}),
            "unbound",
        )
        self.assertTrue(bridge.bind(pending_id, "pan123-late"))
        entry = next(item for item in bridge.search(source="pan123")
                     if item.history_id == pending_id)
        self.assertEqual(len(entry.files), 1)
        self.assertEqual(entry.files[0].path, pending_path)


# ---------------------------------------------------------------------------
# 4. page: browse while signed out, sign in, retry, expired sign-in, nickname
# ---------------------------------------------------------------------------


class Pan123PageTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="pan123-page-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        FakeLoginDialog.reset()

    def make_window(self, engine=None):
        engine = engine or FakePanEngine(self.root / "pan")
        settings = SettingsStore(self.root / "settings.json")
        settings.set("default_download_dir", str(self.downloads))
        settings.set("pan_download_dir", str(self.downloads))
        settings.set("video_download_dir", str(self.downloads))
        patches = [
            mock.patch.object(main_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(link_page_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(video_queue_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(pan_page_module, "PanEngine",
                              lambda *_args, **_kwargs: engine),
        ]
        for patcher in patches:
            patcher.start()
        try:
            window = main_module.VideoWindow(settings=settings)
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        self.addCleanup(self.close_window, window)
        engine.online = True
        engine.ready.emit()
        return window, engine

    def close_window(self, window):
        try:
            window.video_queue.shutdown()
            window.close()
        finally:
            _APP.processEvents()
            try:
                window.video_queue.lock.unlock()
            except Exception:
                pass
            window.deleteLater()
            _APP.processEvents()

    def open_share(self, window, url, *, wait_session=True):
        pan = window.pan
        pan.link.setText(url)
        pan.parse_share()
        if wait_session:
            self.assertTrue(
                wait_until(lambda: not pan.operation),
                f"parse did not finish: {pan.notice.text()}",
            )
        return pan

    def test_browse_signed_out_then_guide_and_retry_after_sign_in(self):
        window, engine = self.make_window()
        pan = self.open_share(window, NO_CODE_URL)
        self.assertEqual(pan.provider, "pan123")
        self.assertTrue(pan.session)
        self.assertIn("登录", pan.notice.text(), pan.notice.text())
        self.assertEqual(pan.files.topLevelItemCount(), 1)

        pan.open_folder_button.click()
        self.assertEqual(len(pan.folders), 2)
        pan.files.topLevelItem(0).setSelected(True)
        with mock.patch.object(pan_page_module, "LoginDialog", FakeLoginDialog):
            pan.download_button.click()
        self.assertEqual(len(FakeLoginDialog.instances), 1)
        self.assertEqual(FakeLoginDialog.instances[0].provider, "pan123")
        self.assertTrue(
            any(word in pan.notice.text() for word in ("App", "微信", "扫码")),
            pan.notice.text(),
        )
        self.assertNotIn(
            "addShareTasks", [method for method, _params in engine.calls]
        )

        engine.pan_logged_in = True
        dialog = FakeLoginDialog.instances[0]
        dialog.logged_in.emit(engine.account("pan123"))
        dialog.accept()
        self.assertIsNone(pan.login_dialog)
        self.assertTrue(
            wait_until(lambda: pan.account_labels["pan123"].text().startswith("已登录")),
            pan.account_labels["pan123"].text(),
        )

        pan.files.topLevelItem(0).setSelected(True)
        pan.download_button.click()
        self.assertTrue(
            wait_until(lambda: pan.operation == ""),
            f"download did not finish: {pan.notice.text()}",
        )
        added = [params for method, params in engine.calls
                 if method == "addShareTasks"]
        self.assertEqual(len(added), 1, engine.calls)
        self.assertEqual(added[0]["entries"][0]["id"], "123-file-1")
        self.assertTrue(Path(added[0]["saveDir"]).is_absolute())
        self.assertIn(("pan", "pan123-123-file-1"), window.queue.rows)
        records = window.history.search(source="pan123")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].reopen_url, NO_CODE_URL)

    def test_malformed_share_path_is_rejected_before_detect(self):
        window, engine = self.make_window()
        pan = window.pan
        pan.link.setText("https://www.123pan.com/s/AbCdEf-123456/extra")
        pan.parse_share()
        self.assertIn("123 云盘", pan.notice.text())
        self.assertIn("重试", pan.notice.text())
        self.assertEqual(pan.session, "")
        self.assertNotIn("detect", [method for method, _params in engine.calls])
        self.assertNotIn("openShare", [method for method, _params in engine.calls])

    def test_engine_truncated_share_id_is_rejected(self):
        window, engine = self.make_window()
        pan = window.pan
        # The pinned engine detects a leading ``AbC`` here and would open a
        # different share; the page must not accept that substitution.
        pan.link.setText("https://www.123pan.com/s/AbC.dEf-123")
        pan.parse_share()
        self.assertTrue(
            wait_until(lambda: pan.operation == ""), pan.notice.text()
        )
        self.assertIn("123 云盘", pan.notice.text())
        self.assertIn("重试", pan.notice.text())
        self.assertEqual(pan.session, "")
        self.assertNotIn("openShare", [method for method, _params in engine.calls])
        self.assertEqual(window.history.search(source="pan123"), ())

    def test_independent_page_sends_canonical_address_with_separated_code(self):
        window, engine = self.make_window()
        pan = window.pan
        pan.password.clear()
        # A legal default port and an upper-case HTML suffix: the pasted text
        # is not understood by the pinned engine, so the page must hand it the
        # normalized address instead.
        pan.link.setText(
            "https://www.123pan.com:443/s/AbCd-123456.HTML?pwd=Emb1"
        )
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""), pan.notice.text())

        detects = [params for method, params in engine.calls if method == "detect"]
        self.assertEqual(len(detects), 1, engine.calls)
        self.assertEqual(detects[0]["text"],
                         "https://www.123pan.com/s/AbCd-123456")
        opens = [params for method, params in engine.calls
                 if method == "openShare"]
        self.assertEqual(len(opens), 1, engine.calls)
        self.assertEqual(opens[0]["link"]["id"], "AbCd-123456")
        self.assertEqual(opens[0]["link"]["url"],
                         "https://www.123pan.com/s/AbCd-123456")
        self.assertEqual(opens[0]["pwd"], "Emb1")
        self.assertTrue(pan.session, pan.notice.text())
        self.assertNotIn("Emb1", pan.notice.text())
        record = window.history.search(source="pan123")[0]
        self.assertEqual(record.reopen_url,
                         "https://www.123pan.com/s/AbCd-123456")

    def test_manually_entered_code_wins_over_the_pasted_code(self):
        window, engine = self.make_window()
        pan = window.pan
        pan.link.setText(
            "https://www.123pan.com:443/s/AbCd-123456.HTML?pwd=Emb1"
        )
        pan.password.setText("Man9")
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""), pan.notice.text())

        detects = [params for method, params in engine.calls if method == "detect"]
        self.assertEqual(len(detects), 1, engine.calls)
        self.assertEqual(detects[0]["text"],
                         "https://www.123pan.com/s/AbCd-123456")
        opens = [params for method, params in engine.calls
                 if method == "openShare"]
        self.assertEqual(len(opens), 1, engine.calls)
        self.assertEqual(opens[0]["pwd"], "Man9")
        self.assertNotIn("Emb1", "".join(
            str(value) for value in opens[0].values()
        ))
        self.assertTrue(pan.session, pan.notice.text())

    def test_new_share_only_receives_its_own_code_after_link_swap(self):
        window, engine = self.make_window()
        pan = window.pan
        first = "https://www.123pan.com:443/s/ShareA-aaa.HTML?pwd=Aa11"
        second = "https://www.123pan.com:443/s/ShareB-bbb.HTML?password=Bb22"

        pan.link.setText(first)
        pan.password.setText("Man9")
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""), pan.notice.text())
        opens = [params for method, params in engine.calls
                 if method == "openShare"]
        self.assertEqual(len(opens), 1, engine.calls)
        self.assertEqual(opens[0]["pwd"], "Man9")

        # Directly replace A with B, which carries its own code. A's typed
        # code must not follow the new share.
        pan.link.setText(second)
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""), pan.notice.text())
        detects = [params for method, params in engine.calls if method == "detect"]
        self.assertEqual(detects[-1]["text"],
                         "https://www.123pan.com/s/ShareB-bbb")
        opens = [params for method, params in engine.calls
                 if method == "openShare"]
        self.assertEqual(len(opens), 2, engine.calls)
        self.assertEqual(opens[1]["link"]["id"], "ShareB-bbb")
        self.assertEqual(opens[1]["pwd"], "Bb22")
        self.assertNotIn("Man9", "".join(
            str(value) for value in opens[1].values()
        ))
        self.assertTrue(pan.session, pan.notice.text())

        # A manually entered code for the current share still overrides the
        # code embedded in that share.
        pan.password.setText("ManB")
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""), pan.notice.text())
        opens = [params for method, params in engine.calls
                 if method == "openShare"]
        self.assertEqual(len(opens), 3, engine.calls)
        self.assertEqual(opens[2]["pwd"], "ManB")
        self.assertNotIn("Bb22", str(opens[2].get("pwd")))

    def test_independent_page_still_allows_only_one_share(self):
        window, engine = self.make_window()
        pan = window.pan
        texts = [
            "https://www.123pan.com:443/s/K1-aaa.HTML?pwd=Aa11 "
            "https://www.123pan.com/s/K2-bbb",
            "https://www.123pan.com:443/s/K1-aaa.HTML?pwd=Aa11 "
            "https://pan.quark.cn/s/fixture",
        ]
        for text in texts:
            with self.subTest(text=text):
                pan.link.setText(text)
                pan.parse_share()
                self.assertTrue(
                    wait_until(lambda: pan.operation == ""), pan.notice.text()
                )
                self.assertIn("一次", pan.notice.text())
                self.assertIn("一条", pan.notice.text())
                self.assertEqual(pan.session, "")
        self.assertNotIn("openShare", [method for method, _params in engine.calls])

    def test_unified_entry_yields_the_same_canonical_ascii_key(self):
        window, engine = self.make_window()
        raw = "https://www.123pan.com:443/s/AbCd-123456.HTML?pwd=Emb1"
        page = window.link_page
        page.text.setPlainText(raw)
        page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not page.parsing and not page.job.active),
            [entry["status"] for entry in page.entries],
        )
        self.assertEqual(len(page.entries), 1, page.entries)
        entry = page.entries[0]
        self.assertEqual(entry["status"], "ready", entry["message"])
        candidate = entry["candidate"]
        self.assertEqual(candidate.source, "pan123")
        self.assertEqual(candidate.url,
                         "https://www.123pan.com/s/AbCd-123456")
        self.assertEqual(candidate.password, "Emb1")
        key = candidate.url.rsplit("/s/", 1)[-1]
        self.assertEqual(key, "AbCd-123456")
        self.assertTrue(key.isascii())
        self.assertIsNotNone(re.fullmatch(r"[A-Za-z0-9_-]+", key), key)
        self.assertNotIn("Emb1", repr(candidate))
        detects = [params for method, params in engine.calls if method == "detect"]
        self.assertEqual(len(detects), 1, engine.calls)
        self.assertEqual(detects[0]["text"],
                         "https://www.123pan.com/s/AbCd-123456")
        opens = [params for method, params in engine.calls
                 if method == "openShare"]
        self.assertEqual(len(opens), 1, engine.calls)
        self.assertEqual(opens[0]["pwd"], "Emb1")
        record = window.history.search(source="pan123")[0]
        self.assertEqual(record.reopen_url,
                         "https://www.123pan.com/s/AbCd-123456")

    def test_coded_share_wrong_and_missing_code_prompts(self):
        window, engine = self.make_window()
        pan = window.pan
        pan.link.setText(CODED_URL)
        pan.password.setText("zzzz")
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""))
        self.assertIn("提取码", pan.notice.text())
        self.assertIn("不正确", pan.notice.text())
        self.assertNotIn("zzzz", pan.notice.text())
        self.assertEqual(pan.session, "")
        self.assertEqual(window.history.search(source="pan123"), ())

        pan.password.clear()
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""))
        self.assertIn("需要提取码", pan.notice.text())
        self.assertEqual(pan.session, "")

        pan.password.setText(ACCESS_CODE)
        pan.parse_share()
        self.assertTrue(wait_until(lambda: pan.operation == ""))
        self.assertTrue(pan.session, pan.notice.text())
        self.assertNotIn(ACCESS_CODE, pan.notice.text())
        records = window.history.search(source="pan123")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].reopen_url, CODED_URL)

    def test_nickname_that_could_be_a_phone_is_not_shown(self):
        engine = FakePanEngine(self.root / "pan")
        engine.pan_logged_in = True
        window, engine = self.make_window(engine=engine)
        label = window.pan.account_labels["pan123"].text()
        self.assertIn("已登录", label)
        self.assertNotIn(engine.PHONE_NICKNAME, label)
        self.assertIsNone(re.search(r"\d{11}", label), label)

    def test_expired_sign_in_asks_to_sign_in_again(self):
        engine = FakePanEngine(self.root / "pan")
        engine.pan_logged_in = True
        engine.pan_expired = True
        window, engine = self.make_window(engine=engine)
        pan = self.open_share(window, NO_CODE_URL)
        pan.open_folder_button.click()
        pan.files.topLevelItem(0).setSelected(True)
        with mock.patch.object(pan_page_module, "LoginDialog", FakeLoginDialog):
            pan.download_button.click()
        self.assertIn("重新", pan.notice.text(), pan.notice.text())
        self.assertIn("登录", pan.notice.text(), pan.notice.text())
        self.assertNotIn(
            "addShareTasks", [method for method, _params in engine.calls]
        )


# ---------------------------------------------------------------------------
# 5. queue: source column, engine-owned 5113 phase, state restore
# ---------------------------------------------------------------------------


def pan123_task(task_id, status, **extra):
    return {
        "id": task_id,
        "provider": "pan123",
        "name": f"123-{task_id}.txt",
        "status": status,
        "size": 1000,
        "downloaded": 500,
        **extra,
    }


class Pan123QueueTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="pan123-queue-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.video = FakeVideoQueue()
        self.engine = FakePanEngine(Path(self._temp.name) / "pan")
        self.engine.online = True
        self.queue = DownloadQueue(self.video, self.engine)
        self.addCleanup(self.queue.deleteLater)
        self.addCleanup(self.engine.deleteLater)
        _APP.processEvents()

    def test_source_label_5113_phase_and_error_mapping(self):
        self.engine.ready.emit()
        self.assertEqual(self.engine.calls[0][0], "listTasks")
        self.engine.event.emit("tasks", {"updated": [
            pan123_task("p1", "running",
                        phase="分享者的提取流量不够，正在临时转存…", speed=2048),
        ]})
        row = self.queue.rows[("pan", "p1")][1]
        self.assertEqual(row.text(1), "123云盘")
        self.assertIn("临时转存", row.text(2))
        self.assertNotIn("PanDL", row.text(2))

        self.engine.event.emit("tasks", {"updated": [
            pan123_task("p1", "completed", filePath="C:/fixture/123-p1.txt",
                        downloaded=1000, verified=True, phase="临时文件已清理"),
        ]})
        row = self.queue.rows[("pan", "p1")][1]
        self.assertEqual(row.text(3), "100% · 校验通过")
        self.assertNotIn("PanDL", "".join(row.text(i) for i in range(5)))

        self.engine.event.emit("tasks", {"updated": [
            pan123_task("p2", "failed", error=FakePanEngine.NEED_LOGIN),
        ]})
        row = self.queue.rows[("pan", "p2")][1]
        self.assertIn("登录", row.text(2))
        self.assertNotIn("无效", row.text(2))

        # The client never drives the 5113 transfer or the cleanup itself.
        methods = {method for method, _params in self.engine.calls}
        self.assertTrue(methods <= {"listTasks"}, methods)

    def test_restart_restores_pan123_statuses_under_the_same_queue_key(self):
        self.engine.ready.emit()
        self.engine.list_tasks = [
            pan123_task("paused-1", "paused"),
            pan123_task("failed-1", "failed"),
            pan123_task("done-1", "completed", filePath="C:/fixture/123-done-1.txt",
                        downloaded=1000, verified=True),
        ]
        self.engine.ready.emit()
        self.assertEqual(self.queue.rows[("pan", "paused-1")][1].text(2), "已暂停")
        self.assertEqual(self.queue.rows[("pan", "failed-1")][0]["status"], "failed")
        self.assertEqual(self.queue.rows[("pan", "done-1")][0]["status"], "completed")
        self.assertEqual(self.queue.tasks.topLevelItemCount(), 3)
        self.assertNotIn(("pan123", "paused-1"), self.queue.rows)


# ---------------------------------------------------------------------------
# 6. end-to-end: mixed entry, canonical history, early completion, restart
# ---------------------------------------------------------------------------

MIXED_TEXT = "\n".join([
    "https://www.bilibili.com/video/BV1Pan123/?p=2",
    "百度网盘：https://pan.baidu.com/s/1Fixture?pwd=Ab12，提取码：Ab12",
    f"123云盘：https://1000000001.share.123pan.cn/123pan/{CODED_KEY}.html"
    f"?%70assword={ACCESS_CODE}",
    f"https://www.123865.com/s/{NO_CODE_KEY} 提取码：Xx11",
    "这一行没有链接",
    "夸克网盘：https://pan.quark.cn/s/fixture",
    "提取码: Qk34",
])


class Pan123WorkflowTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="pan123-workflow-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        FakeLoginDialog.reset()

    def make_window(self, engine=None):
        engine = engine or FakePanEngine(self.root / "pan")
        settings = SettingsStore(self.root / "settings.json")
        settings.set("default_download_dir", str(self.downloads))
        settings.set("pan_download_dir", str(self.downloads))
        settings.set("video_download_dir", str(self.downloads))
        patches = [
            mock.patch.object(main_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(link_page_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(video_queue_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(pan_page_module, "PanEngine",
                              lambda *_args, **_kwargs: engine),
        ]
        for patcher in patches:
            patcher.start()
        try:
            window = main_module.VideoWindow(settings=settings)
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        self.addCleanup(self.close_window, window)
        engine.online = True
        engine.ready.emit()
        return window, engine

    def close_window(self, window):
        try:
            window.video_queue.shutdown()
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
            [entry["status"] for entry in page.entries],
        )
        return page.entries

    def hand_to_pan(self, window, index):
        entry = window.link_page.entries[index]
        window.link_page.items.setCurrentItem(entry["row"])
        window.link_page.show_detail(entry)
        window.link_page.pan_button.click()
        self.assertIs(window.tabs.currentWidget(), window.pan)
        return entry

    def sign_in(self, window, engine):
        engine.pan_logged_in = True
        dialog = FakeLoginDialog.instances[-1]
        dialog.logged_in.emit(engine.account("pan123"))
        dialog.accept()
        self.assertIsNone(window.pan.login_dialog)
        self.assertTrue(
            wait_until(lambda: window.pan.account_labels["pan123"].text().startswith("已登录"))
        )

    def test_mixed_batch_uses_canonical_address_and_no_code_in_storage(self):
        window, engine = self.make_window()
        entries = self.parse(window, MIXED_TEXT)
        self.assertEqual(
            [entry["status"] for entry in entries],
            ["ready", "ready", "ready", "ready", "issue", "ready"],
        )
        self.assertEqual(entries[4]["issue"].code, "no_url")
        self.assertEqual(
            {entry["candidate"].source for entry in entries if entry["candidate"]},
            {"video", "baidu", "pan123", "quark"},
        )
        self.assertEqual(
            {row.text(1) for row in
             (window.link_page.items.topLevelItem(i)
              for i in range(window.link_page.items.topLevelItemCount()))},
            {"视频", "百度网盘", "123云盘", "无效", "夸克网盘"},
        )

        records = window.history.search(source="pan123")
        self.assertEqual(len(records), 2, records)
        by_key = {}
        for record in records:
            for key in (CODED_KEY, NO_CODE_KEY):
                if key in (record.reopen_url or ""):
                    by_key[key] = record
        self.assertEqual(set(by_key), {CODED_KEY, NO_CODE_KEY})
        for key, record in by_key.items():
            self.assertEqual(record.reopen_url, f"https://www.123pan.com/s/{key}")
            self.assertEqual(urlsplit(record.reopen_url).hostname, "www.123pan.com")
            self.assertNotIn("?", record.reopen_url)
        raw = (self.root / "history.sqlite3").read_bytes()
        for code in (ACCESS_CODE, "Xx11", "Ab12", "Qk34"):
            self.assertNotIn(code.encode(), raw)

        # The engine canonical address, not the pasted numeric/`.html` text,
        # is what gets reopened from history.
        history_page = window.history_page
        history_page.refresh()
        self.assertIn(
            "pan123",
            [history_page.source.itemData(index)
             for index in range(history_page.source.count())],
        )
        row = next(
            history_page.items.topLevelItem(index)
            for index, record in enumerate(history_page.entries)
            if record.source == "pan123" and record.reopen_url
            and CODED_KEY in record.reopen_url
        )
        history_page.items.setCurrentItem(row)
        history_page.reopen_button.click()
        self.assertIs(window.tabs.currentWidget(), window.pan)
        self.assertEqual(window.pan.link.text(), CODED_URL)
        self.assertEqual(window.pan.provider, "pan123")
        self.assertEqual(window.pan.password.text(), "")
        self.assertTrue(
            wait_until(lambda: window.pan.operation == "" and "提取码" in window.pan.notice.text()),
            window.pan.notice.text(),
        )
        self.assertEqual(window.pan.session, "")
        # Re-entering the code reopens the same share and keeps one record.
        window.pan.password.setText(ACCESS_CODE)
        window.pan.parse_share()
        self.assertTrue(wait_until(lambda: window.pan.operation == ""))
        self.assertTrue(window.pan.session)
        self.assertEqual(len(window.history.search(source="pan123")), 2)

    def test_download_after_sign_in_completion_before_binding_and_restart(self):
        window, engine = self.make_window()
        self.parse(window, MIXED_TEXT)
        self.hand_to_pan(window, 2)
        pan = window.pan
        self.assertEqual(pan.provider, "pan123")
        self.assertEqual(pan.password.text(), ACCESS_CODE)
        self.assertTrue(pan.session)
        self.assertIn("登录", pan.notice.text())

        pan.open_folder_button.click()
        self.assertEqual(len(pan.folders), 2)
        for index in range(pan.files.topLevelItemCount()):
            pan.files.topLevelItem(index).setSelected(True)
        with mock.patch.object(pan_page_module, "LoginDialog", FakeLoginDialog):
            pan.download_button.click()
        self.assertEqual([dialog.provider for dialog in FakeLoginDialog.instances],
                         ["pan123"])
        self.sign_in(window, engine)
        self.assertTrue(pan.account_labels["pan123"].text().startswith("已登录"))

        engine.defer_add = True
        for index in range(pan.files.topLevelItemCount()):
            pan.files.topLevelItem(index).setSelected(True)
        pan.download_button.click()
        self.assertIsNotNone(engine.pending_add)
        pending = [task["id"] for task in engine.pending_tasks()]
        self.assertEqual(pending, ["pan123-123-file-1", "pan123-123-file-2"])

        first = self.downloads / "123文件夹" / "甲.txt"
        first.parent.mkdir()
        first.write_bytes("甲".encode())
        conflict = self.downloads / "甲-冲突.txt"
        conflict.write_bytes("冲突".encode())
        completed = {"id": "pan123-123-file-1", "provider": "pan123",
                     "name": "甲.txt", "status": "completed",
                     "filePath": str(first)}
        engine.event.emit("tasks", {"updated": [completed]})
        engine.event.emit("tasks", {"updated": [{**completed,
                                                 "filePath": str(conflict)}]})
        records = window.history.search(source="pan123")
        coded = next(record for record in records if CODED_KEY in record.reopen_url)
        self.assertEqual(coded.files, ())
        self.assertIn(("pan", "pan123-123-file-1"), window.queue.rows)

        engine.defer_add = False
        engine.reply_add()
        self.assertTrue(wait_until(lambda: pan.operation == ""))
        self.assertIn(("pan", "pan123-123-file-2"), window.queue.rows)
        coded = next(record for record in window.history.search(source="pan123")
                     if CODED_KEY in record.reopen_url)
        self.assertEqual([item.path for item in coded.files], [first],
                         "the first completion must win before the binding")

        second = self.downloads / "123文件夹" / "乙.txt"
        second.write_bytes("乙".encode())
        engine.event.emit("tasks", {"updated": [
            {"id": "pan123-123-file-2", "provider": "pan123", "name": "乙.txt",
             "status": "completed", "filePath": str(second)},
        ]})
        coded = next(record for record in window.history.search(source="pan123")
                     if CODED_KEY in record.reopen_url)
        self.assertEqual({item.path for item in coded.files}, {first, second})
        self.assertEqual(window.queue.rows[("pan", "pan123-123-file-2")][0]["status"],
                         "completed")

        # A completed task without a final absolute path is not registered.
        window.history.bind(coded.history_id, "pan123-123-extra")
        engine.event.emit("tasks", {"updated": [
            {"id": "pan123-123-extra", "provider": "pan123", "name": "无路径",
             "status": "completed", "saveDir": str(self.downloads)},
        ]})
        coded = next(record for record in window.history.search(source="pan123")
                     if CODED_KEY in record.reopen_url)
        self.assertEqual(len(coded.files), 2)

        # Replays and a restart snapshot must not duplicate anything.
        engine.event.emit("tasks", {"updated": [completed]})
        self.close_window(window)
        store = HistoryStore(self.root / "history.sqlite3")
        try:
            persisted = next(
                record for record in store.search(source="pan123")
                if CODED_KEY in (record.reopen_url or "")
            )
            self.assertEqual(len(persisted.files), 2)
        finally:
            store.close()

        restarted_engine = FakePanEngine(self.root / "pan")
        restarted_engine.list_tasks = [
            {"id": "pan123-123-file-1", "provider": "pan123", "name": "甲.txt",
             "status": "completed", "filePath": str(first), "verified": True},
            {"id": "pan123-123-file-2", "provider": "pan123", "name": "乙.txt",
             "status": "completed", "filePath": str(second), "verified": True},
            pan123_task("paused-after-restart", "paused"),
        ]
        restarted, restarted_engine = self.make_window(engine=restarted_engine)
        self.assertTrue(wait_until(
            lambda: ("pan", "paused-after-restart") in restarted.queue.rows
        ))
        self.assertEqual(
            restarted.queue.rows[("pan", "paused-after-restart")][1].text(2),
            "已暂停",
        )
        coded = next(record for record in restarted.history.search(source="pan123")
                     if CODED_KEY in record.reopen_url)
        self.assertEqual({item.path for item in coded.files}, {first, second})
        self.assertEqual(len(coded.files), 2)


# ---------------------------------------------------------------------------
# 7. optional local probe of the pinned engine (detect/accounts only)
# ---------------------------------------------------------------------------


@unittest.skipUnless(PAN_BINARY.is_file(), "pan-engine.exe is not available")
class Pan123EngineProbeTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="pan123-engine-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def run_engine(self, requests):
        data = self.root / "pan"
        data.mkdir()
        download = self.root / "downloads"
        download.mkdir()
        environment = dict(
            os.environ,
            NO_PROXY="127.0.0.1,localhost",
            no_proxy="127.0.0.1,localhost",
        )
        completed = subprocess.run(
            [str(PAN_BINARY), "-data", str(data), "-download", str(download)],
            input="".join(json.dumps(item, ensure_ascii=False) + "\n"
                          for item in requests),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=25,
            env=environment,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        frames = [json.loads(line) for line in completed.stdout.splitlines()
                  if line.strip()]
        replies = {frame.get("id"): frame for frame in frames if "id" in frame}
        self.assertTrue(replies.get(99, {}).get("result"),
                        "pan-engine did not acknowledge shutdown")
        self.assertFalse((data / "tasks.json.tmp").exists())
        return replies

    def test_locked_engine_recognizes_documented_forms_and_three_aliases(self):
        requests = [
            {"id": 1, "method": "detect", "params": {"text":
                "https://1000000002.share.123pan.cn/123pan/K1-abc.html?pwd=4321"}},
            {"id": 2, "method": "detect", "params": {"text":
                "https://www.123pan.com/s/K2-def?password=Wxyz"}},
            {"id": 3, "method": "detect", "params": {"text":
                "https://www.123865.com/s/K3-ghi?passcode=9k2L"}},
            {"id": 4, "method": "detect", "params": {"text":
                "https://www.123pan.com.example.test/s/K4-jkl"}},
            {"id": 5, "method": "accounts"},
            {"id": 99, "method": "shutdown"},
        ]
        replies = self.run_engine(requests)
        expected = {
            1: ("K1-abc", "4321"),
            2: ("K2-def", "Wxyz"),
            3: ("K3-ghi", "9k2L"),
        }
        for request_id, (key, code) in expected.items():
            share = (replies[request_id].get("result") or {}).get("shares", [None])[0]
            self.assertIsNotNone(share, replies[request_id])
            self.assertEqual(share.get("provider"), "pan123")
            self.assertEqual(share.get("id"), key)
            self.assertEqual(share.get("pwd"), code)
            self.assertEqual(share.get("url"), f"https://www.123pan.com/s/{key}")
            self.assertNotIn("?", share.get("url"))
            self.assertNotIn(code, share.get("url"))

        lookalike = (replies[4].get("result") or {})
        self.assertEqual(lookalike.get("shares"), [])
        self.assertEqual(lookalike.get("direct"), [
            "https://www.123pan.com.example.test/s/K4-jkl"
        ])

        accounts = replies[5].get("result") or []
        pan123 = next(item for item in accounts if item.get("provider") == "pan123")
        self.assertFalse(pan123.get("loggedIn"))
        self.assertTrue(pan123.get("canLogin"))


if __name__ == "__main__":
    unittest.main()
