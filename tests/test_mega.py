"""Independent offline acceptance for the MEGA source (MEGA-SPEC.md, M1-M15).

This file is the only change made by this acceptance task.  It targets the
public contracts fixed in ``MEGA-SPEC.md`` (rev 2) and drives the normal
application entry points (real ``VideoWindow``/``PanPage``/``DownloadQueue``
with a synthetic engine).  The suite never edits the implementation to make an
assertion pass.

Coverage map (spec section 9):

* M1  hosts/ports/lookalike routing; empty port, trailing dot and subdomain
  rejection; no engine call for non-MEGA or rejected hosts
* M2  path and key shapes, double-hash fragment, old-style rejection, locator helper
* M3  six spellings of one locator, batch merge and in-batch conflict
* M4  fragment/marker/next-line keys, query and short-code ambiguity
* M5  page: missing/short/kind-length keys stay before openShare, no history
* M6  unique-detect guard for every field plus an unknown-provider extra share
* M7  history accepts only canonical locators or None; no key in SQLite bytes;
  bridge keeps a modern sub-node, collapses a legacy root link, rejects two
  different sub-nodes
* M8  memory hand-off, history reopen without key, no key reuse on switch
* M9  anonymous accounts, listDir, addShareTasks saveDir, empty/subfile share
* M10 queue IPC payloads, resume on paused/failed, filePath is not a completion
* M11 UnixMilli retryAt: future vs expired vs 0 vs paused, non-MEGA text unchanged
* M12 MAC failure wording, no "temporary file deleted" promise, completion
* M13 key redaction across Qt text, tooltips, repr, error_text and logs
* M14 completed/replay/conflict/restart, listTasks array vs tasks event object
* M15 compatibility invariants and the pinned pan-engine 1.1.0 offline probe

Boundaries (must stay untouched): no real account, no real MEGA handle, no
``AppData`` access, no real cloud service and no network download.  Every
window uses ``QT_QPA_PLATFORM=offscreen``, temporary directories under
``.tmp`` and a synthetic pan engine.  The only real process is the pinned
``.tools/bin/pan-engine.exe`` run with disposable ``-data/-download`` dirs for
``detect``/local ``openShare`` rejections/``retryFailed``/``closeShare``/
``removeMany``/``pause``/``resume``/``accounts``/``shutdown``.  It is never
given a key that could reach a real share and never opens a share with a valid
key, so it cannot touch the network.

Expected state at delivery (also recorded in ``.tmp/mega-m7-tests.log``):
all 42 tests pass.  The M7 bridge test asserts the input sub-node rules end to
end: a modern ``folder/<root>#<key>/folder/<sub>`` keeps the sub-node, a legacy
``#F!<root>!<key>`` becomes the root locator, and a path sub-node that differs
from the fragment sub-node returns ``None``.  Direct
``HistoryStore.record_parsed`` rejects every non-canonical address, including a
fragment-bearing sub-node.  R1-R6 are external real-sample cases documented at
the file end; they are not implemented as tests and are not claimed by this
offline run.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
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

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLineEdit,
    QPlainTextEdit,
    QTreeWidget,
    QWidget,
)

from link_downloader import __main__ as main_module  # noqa: E402
from link_downloader import history as history_module  # noqa: E402
from link_downloader import history_bridge as history_bridge_module  # noqa: E402
from link_downloader import history_page as history_page_module  # noqa: E402
from link_downloader import link_input  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import pan_engine as pan_engine_module  # noqa: E402
from link_downloader import pan_page as pan_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.download_queue import DownloadQueue  # noqa: E402
from link_downloader.history import HistoryStore  # noqa: E402
from link_downloader.history_bridge import HistoryBridge, reopen_url_for  # noqa: E402
from link_downloader.pan_engine import PROVIDERS, error_text  # noqa: E402

PAN_BINARY = ROOT / ".tools" / "bin" / "pan-engine.exe"

# ---------------------------------------------------------------------------
# synthetic constants (MEGA-SPEC section 2)
# ---------------------------------------------------------------------------


def _key(seed: int, count: int) -> str:
    """Canonical base64url without padding, from a byte range (not hand-typed)."""
    return base64.urlsafe_b64encode(bytes(range(seed, seed + count))).decode().rstrip("=")


H_FILE = "AAAAAAA1"
H_FOLDER = "IjKlMnOp"
H_SUB = "BBBBBBB1"
H_SUB2 = "BBBBBBB2"
H_SUBFILE = "Sub12345"
H_FILE2 = "CCCCCCC1"
H_EMPTY = "EmptyR01"

K_FILE = _key(0, 32)
K_FILE2 = _key(32, 32)
K_FOLDER = _key(0, 16)
K_FOLDER2 = _key(16, 16)
K_SHORT = "Q2x1Z"

FILE_URL = f"https://mega.nz/file/{H_FILE}"
FILE2_URL = f"https://mega.nz/file/{H_FILE2}"
ROOT_FOLDER_URL = f"https://mega.nz/folder/{H_FOLDER}"
SUB_FOLDER_URL = f"https://mega.nz/folder/{H_FOLDER}/folder/{H_SUB}"
SUB_FILE_URL = f"https://mega.nz/folder/{H_FOLDER}/file/{H_SUBFILE}"
EMPTY_FOLDER_URL = f"https://mega.nz/folder/{H_EMPTY}"

SECRETS = (K_FILE, K_FILE2, K_FOLDER, K_FOLDER2)
FRAGMENTS = tuple(
    fragment
    for secret in (K_FILE, K_FOLDER)
    for fragment in (secret[:8], secret[-8:])
)

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadMegaTest")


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
# small helpers
# ---------------------------------------------------------------------------


def locator_parts(url: str):
    """Return (kind, root handle, sub, sub kind) encoded by a canonical URL."""
    parts = urlsplit(url or "")
    segments = [item for item in parts.path.split("/") if item]
    if len(segments) >= 2 and segments[0] in ("file", "folder"):
        kind, root = segments[0], segments[1]
        if len(segments) == 4 and segments[2] in ("folder", "file"):
            return kind, root, segments[3], segments[2]
        return kind, root, "", ""
    return "", "", "", ""


def mega_candidates(results):
    return [
        item
        for item in results
        if isinstance(item, link_input.LinkCandidate) and item.source == "mega"
    ]


def mega_issues(results):
    return [item for item in results if isinstance(item, link_input.InputIssue)]


class _LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def assert_no_secret(testcase, value, secrets=SECRETS, fragments=FRAGMENTS):
    text = str(value)
    for secret in secrets:
        testcase.assertNotIn(secret, text, f"secret leaked: {text!r}")
    for fragment in fragments:
        testcase.assertNotIn(fragment, text, f"secret fragment leaked: {text!r}")


def require_mega_locator(testcase):
    function = getattr(link_input, "mega_locator", None)
    if function is None:
        testcase.fail(
            "mega_locator() 尚未实现（MEGA-SPEC §3.4 要求 link_input 提供唯一归一化函数）"
        )
    return function


def require_provider(testcase, provider="mega"):
    if provider not in PROVIDERS:
        testcase.fail(
            f"PROVIDERS 尚未注册 {provider!r}（MEGA-SPEC §0/§11）"
        )
    return PROVIDERS[provider]


def task_for(provider, task_id, status, **extra):
    return {
        "id": task_id,
        "provider": provider,
        "name": f"{provider}-{task_id}.bin",
        "status": status,
        "size": 1000,
        "downloaded": 500,
        **extra,
    }


# ---------------------------------------------------------------------------
# synthetic video worker / queue, used by the real window and DownloadQueue
# ---------------------------------------------------------------------------


class FakeVideoJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    instances = []

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.starts = []
        self.cancels = 0
        FakeVideoJob.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append({"operation": operation, "url": url})
        self.active = True
        if operation == "inspect":
            QTimer.singleShot(0, self, self._inspected)
        else:
            QTimer.singleShot(0, self, lambda: self._downloaded(directory))

    def _inspected(self):
        self.active = False
        self.completed.emit(
            {"kind": "result", "title": "MEGA 夹具视频", "heights": [1080, 720]}
        )

    def _downloaded(self, directory):
        self.active = False
        path = Path(directory or ".") / "mega-fixture.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video")
        self.completed.emit({"kind": "result", "path": str(path)})

    def cancel(self):
        self.cancels += 1
        self.active = False


class FakeVideoQueue(QObject):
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


class FakeLoginDialog(QObject):
    """Records any attempt to open a QR dialog for a provider."""

    logged_in = Signal(dict)
    finished = Signal()

    instances = []

    def __init__(self, engine, provider, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.provider = provider
        FakeLoginDialog.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []

    def open(self):
        pass

    def generate(self):
        pass

    def accept(self):
        self.finished.emit()

    def reject(self):
        self.finished.emit()


# ---------------------------------------------------------------------------
# synthetic pan engine with MEGA support
# ---------------------------------------------------------------------------


class FakeMegaPanEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    NOTE = "Mega 分享链接不需要登录即可下载"
    EXPIRED = "解析结果已过期，请重新解析链接"
    NEED_LOGIN = "暂不支持登录：Mega"

    ROOT_ENTRIES = [
        {"id": "BBBBBBB1", "name": "Season 1", "isDir": True, "size": -1,
         "path": "Movies/Season 1", "modTime": 0},
        {"id": "E01File01", "name": "E01.mkv", "isDir": False, "size": 2048,
         "path": "Movies/E01.mkv", "modTime": 0},
    ]
    SUB_ENTRIES = [
        {"id": "E02File01", "name": "E02.mkv", "isDir": False, "size": 4096,
         "path": "Movies/Season 1/E02.mkv", "modTime": 0},
    ]
    SUB_FILE_ENTRIES = [
        {"id": "E02File01", "name": "E02.mkv", "isDir": False, "size": 4096,
         "path": "E02.mkv", "modTime": 0},
    ]
    FILE_ENTRIES = [
        {"id": "A1Single", "name": "Single.mkv", "isDir": False, "size": 1024,
         "path": "Single.mkv", "modTime": 0},
    ]
    FILE2_ENTRIES = [
        {"id": "C1Single", "name": "Second.mkv", "isDir": False, "size": 512,
         "path": "Second.mkv", "modTime": 0},
    ]

    def __init__(self, data_dir):
        super().__init__()
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.online = False
        self.closing = False
        self.running = False
        self.calls = []
        self.sessions = {}
        self.list_tasks = []
        self.detect_mode = "good"
        self.open_mode = "normal"
        self.add_errors = []
        self.defer_add = False
        self.pending_add = None
        self._session_number = 0
        self.accounts_state = {
            "pan123": {"loggedIn": False, "canLogin": True, "note": "支持 123云盘 App 或微信扫码登录"},
            "baidu": {"loggedIn": True, "canLogin": True, "note": ""},
            "quark": {"loggedIn": True, "canLogin": True, "note": ""},
            "mega": {"loggedIn": False, "canLogin": False, "note": self.NOTE},
        }
        self.entries = {
            ROOT_FOLDER_URL: self.ROOT_ENTRIES,
            SUB_FOLDER_URL: self.SUB_ENTRIES,
            SUB_FILE_URL: self.SUB_FILE_ENTRIES,
            FILE_URL: self.FILE_ENTRIES,
            FILE2_URL: self.FILE2_ENTRIES,
            EMPTY_FOLDER_URL: [],
        }
        self.titles = {
            ROOT_FOLDER_URL: "Movies",
            SUB_FOLDER_URL: "Season 1",
            SUB_FILE_URL: "E02.mkv",
            FILE_URL: "Single.mkv",
            FILE2_URL: "Second.mkv",
            EMPTY_FOLDER_URL: "Empty",
        }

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

    # -- helpers ---------------------------------------------------------
    def methods(self):
        return [method for method, _params in self.calls]

    def params(self, method):
        return [params for name, params in self.calls if name == method]

    def account(self, provider):
        state = dict(self.accounts_state.get(provider, {"loggedIn": True, "canLogin": True, "note": ""}))
        display = {"pan123": "123云盘", "baidu": "百度网盘", "quark": "夸克网盘", "mega": "Mega"}
        return {
            "provider": provider,
            "providerName": display.get(provider, provider),
            "uid": "",
            "nickname": "",
            "vip": False,
            "isVip": False,
            "expiresAt": 0,
            **state,
        }

    def _share(self, text):
        try:
            parts = urlsplit(text)
            port = parts.port
        except ValueError:
            return None
        if (parts.scheme != "https" or parts.hostname != "mega.nz" or port is not None
                or parts.query or parts.fragment or "@" in parts.netloc):
            return None
        segments = [item for item in parts.path.split("/") if item]
        if len(segments) == 2 and segments[0] in ("file", "folder"):
            kind, root, sub, sub_kind = segments[0], segments[1], "", ""
        elif (len(segments) == 4 and segments[0] in ("folder", "file")
              and segments[2] in ("folder", "file")):
            kind, root, sub, sub_kind = segments[0], segments[1], segments[3], segments[2]
        else:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]{8}", root):
            return None
        if sub and not re.fullmatch(r"[A-Za-z0-9_-]{8}", sub):
            return None
        return {
            "provider": "mega",
            "providerName": "Mega",
            "url": text,
            "id": root,
            "pwd": "",
            "extra": {"kind": kind, "key": "", "sub": sub},
            "_sub_kind": sub_kind,
        }

    def _detected(self, text):
        base = self._share(text)
        if base is None:
            return []
        mode = self.detect_mode
        if mode == "none":
            return []
        if mode == "shares_two":
            return [copy.deepcopy(base), copy.deepcopy(base)]
        if mode == "extra_unknown":
            # A correct MEGA share plus a share from an unknown provider: both
            # entries must refuse to open the MEGA share rather than filter the
            # unknown one away.
            other = copy.deepcopy(base)
            other["provider"] = "other"
            other["providerName"] = "Other"
            return [copy.deepcopy(base), other]
        share = copy.deepcopy(base)
        if mode == "baidu":
            share["provider"] = "baidu"
        elif mode == "url_key":
            share["url"] = share["url"] + "#" + K_FILE
        elif mode == "id_changed":
            share["id"] = share["id"][:-1] + ("2" if share["id"][-1] != "2" else "3")
        elif mode == "kind_changed":
            share["extra"]["kind"] = "folder" if share["extra"]["kind"] == "file" else "file"
        elif mode == "sub_changed":
            share["extra"]["sub"] = "ZZZZZZZ1"
        elif mode == "extra_key":
            share["extra"]["key"] = K_FILE
        elif mode == "pwd_nonempty":
            share["pwd"] = K_FILE
        return [share]

    def _open_share(self, params):
        link = params.get("link") or {}
        password = params.get("pwd", "")
        url = link.get("url") or ""
        kind = (link.get("extra") or {}).get("kind") or locator_parts(url)[0]
        if self.open_mode == "error":
            return None, "分享不存在、已取消或已过期（夹具）"
        if self.open_mode == "no_session":
            return {
                "sessionId": "", "provider": "mega", "providerName": "Mega",
                "title": "", "entries": [], "needPassword": False,
                "passwordLabel": "", "wrongPassword": False, "downloadNote": "",
            }, ""
        need = 43 if kind == "file" else 22
        if not password:
            return {
                "sessionId": "", "provider": "mega", "providerName": "Mega",
                "title": "", "entries": [], "needPassword": True,
                "passwordLabel": "解密密钥", "wrongPassword": False, "downloadNote": "",
            }, ""
        if len(password) != need:
            return {
                "sessionId": "", "provider": "mega", "providerName": "Mega",
                "title": "", "entries": [], "needPassword": True,
                "passwordLabel": "解密密钥", "wrongPassword": True, "downloadNote": "",
            }, ""
        self._session_number += 1
        session = f"mega-session-{self._session_number}"
        self.sessions[session] = "mega"
        return {
            "sessionId": session,
            "provider": "mega",
            "providerName": "Mega",
            "title": self.titles.get(url, "Mega 夹具分享"),
            "entries": [dict(item) for item in self.entries.get(url, [])],
            "needPassword": False,
            "passwordLabel": "",
            "wrongPassword": False,
            "downloadNote": "",
        }, ""

    def _tasks_for(self, entries, save_dir):
        added = []
        for entry in entries or []:
            relative = [item for item in (entry.get("path") or entry.get("name") or "").split("/") if item]
            parent = Path(save_dir)
            if len(relative) > 1:
                parent = parent.joinpath(*relative[:-1])
            added.append({
                "id": f"mega-{entry['id']}",
                "provider": "mega",
                "name": entry.get("name", "fixture.bin"),
                "size": entry.get("size", -1),
                "saveDir": str(parent),
                "status": "queued",
            })
        return added

    # -- protocol --------------------------------------------------------
    def handle(self, method, params):
        if method == "accounts":
            return [self.account(name) for name in ("pan123", "baidu", "quark", "mega")], ""
        if method == "pendingCaptchas":
            return [], ""
        if method == "refreshAccount":
            provider = params.get("provider")
            account = self.account(provider or "baidu")
            if provider == "mega":
                return None, self.NEED_LOGIN
            return account, ""
        if method == "detect":
            return {"shares": self._detected(params.get("text", "")),
                    "direct": [], "unknown": []}, ""
        if method == "openShare":
            return self._open_share(params)
        if method == "listDir":
            if params.get("dirId") == H_SUB:
                return [dict(item) for item in self.SUB_ENTRIES], ""
            return [], ""
        if method == "addShareTasks":
            session = params.get("sessionId")
            if session not in self.sessions:
                return None, self.EXPIRED
            save_dir = params.get("saveDir") or ""
            if not Path(save_dir).is_absolute() or not Path(save_dir).is_dir():
                return None, "保存目录不存在"
            if self.add_errors:
                return {"added": [], "errors": list(self.add_errors)}, ""
            return {"added": self._tasks_for(params.get("entries") or [], save_dir),
                    "errors": []}, ""
        if method == "closeShare":
            self.sessions.pop(params.get("sessionId"), None)
            return None, ""
        if method == "listTasks":
            return [dict(task) for task in self.list_tasks], ""
        if method in {"pause", "resume", "removeMany"}:
            return None, ""
        if method == "retryFailed":
            return 0, ""
        if method in {"startQR", "loginToken"}:
            return None, self.NEED_LOGIN
        return None, ""

    def pending_tasks(self):
        if self.pending_add is None:
            return []
        _callback, params = self.pending_add
        return self._tasks_for(params.get("entries") or [], params.get("saveDir") or "")

    def reply_add(self, added=None, errors=None):
        callback, params = self.pending_add
        self.pending_add = None
        tasks = self.pending_tasks() if added is None else added
        callback({"added": tasks, "errors": errors or []}, "")
        return tasks


# ---------------------------------------------------------------------------
# real-window harness
# ---------------------------------------------------------------------------


class WindowHarness(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-test-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        FakeVideoJob.reset()
        FakeLoginDialog.reset()

    def make_window(self, engine=None, *, online=True):
        engine = engine or FakeMegaPanEngine(self.root / "pan")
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
            window = main_module.VideoWindow()
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        self.addCleanup(self.close_window, window)
        self.assertIn(self.root, engine.data_dir.parents,
                      "synthetic engine must stay inside the temporary directory")
        if online:
            engine.online = True
            engine.ready.emit()
        return window, engine

    @staticmethod
    def close_window(window):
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

    def parse_text(self, window, text):
        page = window.link_page
        page.text.setPlainText(text)
        page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not page.parsing and not page.job.active),
            [entry["status"] for entry in page.entries],
        )
        return page.entries

    @staticmethod
    def select_entry(window, index):
        page = window.link_page
        entry = page.entries[index]
        page.items.setCurrentItem(entry["row"])
        page.show_detail(entry)
        return entry

    def open_pan(self, window, url, key=""):
        pan = window.pan
        pan.link.setText(url)
        if key:
            pan.password.setText(key)
        pan.parse_share()
        self.assertTrue(
            wait_until(lambda: not pan.operation),
            f"page parse did not finish: {pan.notice.text()}",
        )
        return pan


# ===========================================================================
# M1 - hosts, ports and lookalikes
# ===========================================================================


class MegaM01HostPortTests(WindowHarness):
    def test_default_ports_and_case_become_canonical_mega_candidates(self):
        cases = [
            (f"https://mega.nz/file/{H_FILE}#{K_FILE}", FILE_URL, K_FILE),
            (f"http://mega.nz:80/folder/{H_FOLDER}#{K_FOLDER}", ROOT_FOLDER_URL, K_FOLDER),
            (f"https://MEGA.NZ/folder/{H_FOLDER}#{K_FOLDER}", ROOT_FOLDER_URL, K_FOLDER),
        ]
        for text, locator, key in cases:
            with self.subTest(text=text):
                results = link_input.parse_links(text)
                candidates = mega_candidates(results)
                self.assertEqual(len(candidates), 1, results)
                self.assertEqual(candidates[0].url, locator)
                self.assertEqual(candidates[0].password, key)
                self.assertNotIn("#", candidates[0].url)
                self.assertNotIn("?", candidates[0].url)
                self.assertEqual(urlsplit(candidates[0].url).hostname, "mega.nz")
                self.assertEqual(urlsplit(candidates[0].url).scheme, "https")
                self.assertIsNone(urlsplit(candidates[0].url).port)
                assert_no_secret(self, repr(candidates[0]))

    def test_known_host_variants_are_rejected_without_echo(self):
        variants = [
            f"https://mega.nz:8443/file/{H_FILE}#{K_FILE}",
            f"https://mega.nz./file/{H_FILE}#{K_FILE}",
            f"https://www.mega.nz/file/{H_FILE}#{K_FILE}",
            f"https://drive.mega.nz/file/{H_FILE}#{K_FILE}",
            f"https://u:p@mega.nz/file/{H_FILE}#{K_FILE}",
            f"https://mega.nz:/file/{H_FILE}#{K_FILE}",
            f"https://www.mega.nz./file/{H_FILE}#{K_FILE}",
        ]
        # Each variant is fed on its own, so every message carries line 1.
        for text in variants:
            with self.subTest(text=text):
                results = link_input.parse_links(text)
                self.assertEqual(len(results), 1, results)
                issue = results[0]
                self.assertIsInstance(issue, link_input.InputIssue)
                self.assertEqual(issue.code, "invalid_url")
                self.assertIn("第 1 行", issue.message)
                for forbidden in ("mega.nz", H_FILE, "8443", "www.", "drive.", K_FILE):
                    self.assertNotIn(forbidden, issue.message, issue.message)
                self.assertFalse(mega_candidates(results))

        # The same ten inputs pasted as one block keep the documented
        # positions: three MEGA candidates, invalid rows 4-8, video rows 9-10.
        block = "\n".join([
            f"https://mega.nz/file/{H_FILE}#{K_FILE}",
            f"http://mega.nz:80/folder/{H_FOLDER}#{K_FOLDER}",
            f"https://MEGA.NZ/folder/{H_FILE2}#{K_FOLDER}",
            *variants,
            f"https://mega.nz.example.test/file/{H_FILE}#{K_FILE}",
            f"https://example.com/file/{H_FILE}#{K_FILE}",
        ])
        results = link_input.parse_links(block)
        self.assertEqual(len(results), 12, results)
        self.assertEqual([item.line for item in mega_candidates(results)], [1, 2, 3])
        issues = mega_issues(results)
        self.assertEqual([item.line for item in issues], list(range(4, 11)))
        self.assertEqual({item.code for item in issues}, {"invalid_url"})
        lookalikes = [item for item in results
                      if isinstance(item, link_input.LinkCandidate)
                      and item.source == "video"]
        self.assertEqual([item.line for item in lookalikes], [11, 12])

    def test_rejected_host_shapes_never_reach_video_or_pan(self):
        text = "\n".join([
            f"https://mega.nz:/file/{H_FILE}#{K_FILE}",
            f"https://www.mega.nz./file/{H_FILE}#{K_FILE}",
            f"https://mega.nz:8443/file/{H_FILE}#{K_FILE}",
            f"https://mega.nz:0/file/{H_FILE}#{K_FILE}",
        ])
        window, engine = self.make_window()
        entries = self.parse_text(window, text)
        self.assertEqual(len(entries), 4, entries)
        for entry in entries:
            self.assertEqual(entry["status"], "issue", entry["message"])
            assert_no_secret(self, entry["message"])
        self.assertNotIn("detect", engine.methods())
        self.assertNotIn("openShare", engine.methods())
        self.assertFalse(any(K_FILE in str(job.starts)
                             for job in FakeVideoJob.instances))

    def test_lookalike_hosts_keep_the_video_route_and_skip_the_engine(self):
        text = "\n".join([
            f"https://mega.nz.example.test/file/{H_FILE}#{K_FILE}",
            f"https://example.com/file/{H_FILE}#{K_FILE}",
        ])
        results = link_input.parse_links(text)
        self.assertEqual(len(results), 2, results)
        for index, result in enumerate(results, start=1):
            self.assertIsInstance(result, link_input.LinkCandidate)
            self.assertEqual(result.source, "video", result)
            self.assertEqual(result.line, index)
        self.assertFalse(mega_candidates(results))

        window, engine = self.make_window()
        entries = self.parse_text(window, text)
        self.assertEqual([entry["status"] for entry in entries], ["ready", "ready"])
        self.assertEqual(
            [entry["candidate"].source for entry in entries], ["video", "video"]
        )
        self.assertNotIn("detect", engine.methods())
        self.assertNotIn("openShare", engine.methods())


# ===========================================================================
# M2 - path and key shapes, old style, locator helper
# ===========================================================================


class MegaM02PathShapeTests(unittest.TestCase):
    def test_malformed_paths_and_key_shapes_are_invalid(self):
        cases = [
            f"https://mega.nz/file/{H_FILE}/extra",
            f"https://mega.nz/folder/{H_FOLDER}/folder/{H_SUB}/extra",
            f"https://mega.nz/folder/{H_FOLDER}/folder/Bad",
            f"https://mega.nz/file/{H_FILE}#dummy",
            f"https://mega.nz/file/{H_FILE}#中文",
            f"https://mega.nz/file/{H_FILE}##{K_FILE}",
            f"https://mega.nz/folder/{H_FOLDER}##{K_FOLDER}",
        ]
        for text in cases:
            with self.subTest(text=text):
                results = link_input.parse_links(text)
                self.assertEqual(len(results), 1, results)
                issue = results[0]
                self.assertIsInstance(issue, link_input.InputIssue)
                self.assertEqual(issue.code, "invalid_url")
                self.assertIn("第 1 行", issue.message)
                for forbidden in ("mega.nz", H_FILE, "#dummy", "中文", "extra"):
                    self.assertNotIn(forbidden, issue.message, issue.message)
                assert_no_secret(self, issue.message)
                self.assertFalse(mega_candidates(results))

    def test_empty_fragment_means_no_key(self):
        results = link_input.parse_links(f"https://mega.nz/folder/{H_FOLDER}#")
        candidates = mega_candidates(results)
        self.assertEqual(len(candidates), 1, results)
        self.assertIsNone(candidates[0].password)
        self.assertEqual(candidates[0].url, ROOT_FOLDER_URL)

    def test_old_style_links(self):
        results = link_input.parse_links(f"https://mega.nz/#F!AbC!{K_FOLDER}")
        self.assertEqual(len(results), 1, results)
        self.assertIsInstance(results[0], link_input.InputIssue)
        self.assertEqual(results[0].code, "invalid_url")

        results = link_input.parse_links(f"https://mega.nz/#F!{H_FOLDER}!{K_FOLDER}!{H_SUB}")
        self.assertEqual(len(results), 1, results)
        issue = results[0]
        self.assertIsInstance(issue, link_input.InputIssue)
        self.assertEqual(issue.code, "invalid_url")
        self.assertIn("根目录", issue.message)
        self.assertIn("子目录", issue.message)
        assert_no_secret(self, issue.message)

        results = link_input.parse_links(
            f"https://mega.nz/#F!{H_FOLDER}!{K_FOLDER}/folder/{H_SUB}"
        )
        self.assertEqual(len(results), 1, results)
        issue = results[0]
        self.assertIsInstance(issue, link_input.InputIssue)
        self.assertEqual(issue.code, "invalid_url")
        self.assertIn("根目录", issue.message)
        self.assertIn("子目录", issue.message)
        assert_no_secret(self, issue.message)

    def test_locator_helper_is_the_single_normalizer(self):
        locator = require_mega_locator(self)
        self.assertEqual(locator("mega.nz", "file", H_FILE), FILE_URL)
        self.assertEqual(locator("mega.co.nz", "folder", H_FOLDER), ROOT_FOLDER_URL)
        self.assertEqual(locator("mega.io", "file", H_FILE), FILE_URL)
        self.assertEqual(
            locator("mega.nz", "folder", H_FOLDER, "folder", H_SUB), SUB_FOLDER_URL
        )
        self.assertEqual(
            locator("mega.nz", "folder", H_FOLDER, "file", H_SUBFILE), SUB_FILE_URL
        )
        # Handles keep their case; a caller must not receive a truncated URL.
        self.assertEqual(locator("mega.nz", "file", "AbCdEf12"),
                         "https://mega.nz/file/AbCdEf12")
        for args in (
            ("example.com", "file", H_FILE),
            ("mega.nz.example.test", "file", H_FILE),
            ("mega.nz", "video", H_FILE),
            ("mega.nz", "file", "Bad"),
            ("mega.nz", "folder", H_FOLDER, "folder", "Bad"),
            ("mega.nz", "folder", H_FOLDER, "folder", None),
            ("mega.nz", "folder", H_FOLDER, None, H_SUB),
            ("mega.nz", "folder", H_FOLDER, "folder", H_SUB + "/extra"),
        ):
            with self.subTest(args=args):
                self.assertIsNone(locator(*args))


# ===========================================================================
# M3 - same locator, six spellings, batch merge and conflict
# ===========================================================================


class MegaM03NormalizationTests(unittest.TestCase):
    FORMS = [
        f"https://mega.nz/file/{H_FILE}#{K_FILE}",
        f"https://mega.nz/#!{H_FILE}!{K_FILE}",
        f"https://mega.co.nz/file/{H_FILE}#{K_FILE}",
        f"https://mega.io/file/{H_FILE}#{K_FILE}",
        f"https://mega.nz/folder/{H_FOLDER}#{K_FOLDER}/folder/{H_SUB}",
        f"https://mega.nz/folder/{H_FOLDER}/folder/{H_SUB} 密钥: {K_FOLDER}",
    ]

    def test_six_spellings_share_two_locators(self):
        expected = [
            (FILE_URL, "file", "", K_FILE),
            (FILE_URL, "file", "", K_FILE),
            (FILE_URL, "file", "", K_FILE),
            (FILE_URL, "file", "", K_FILE),
            (SUB_FOLDER_URL, "folder", H_SUB, K_FOLDER),
            (SUB_FOLDER_URL, "folder", H_SUB, K_FOLDER),
        ]
        for text, (locator, kind, sub, key) in zip(self.FORMS, expected):
            with self.subTest(text=text):
                candidates = mega_candidates(link_input.parse_links(text))
                self.assertEqual(len(candidates), 1, candidates)
                candidate = candidates[0]
                self.assertEqual(candidate.url, locator)
                self.assertEqual(candidate.password, key)
                got_kind, _root, got_sub, _sub_kind = locator_parts(candidate.url)
                self.assertEqual(got_kind, kind)
                self.assertEqual(got_sub, sub)

    def test_batch_merge_keeps_the_keyed_copy_and_one_entry_each(self):
        batch = "\n".join(self.FORMS + [self.FORMS[0], self.FORMS[0], FILE_URL])
        results = link_input.parse_links(batch)
        candidates = mega_candidates(results)
        self.assertEqual(len(candidates), 2, results)
        self.assertEqual(candidates[0].line, 1)
        self.assertEqual(candidates[0].url, FILE_URL)
        self.assertEqual(candidates[0].password, K_FILE)
        self.assertEqual(candidates[1].line, 5)
        self.assertEqual(candidates[1].url, SUB_FOLDER_URL)
        self.assertEqual(candidates[1].password, K_FOLDER)
        self.assertEqual(mega_issues(results), [])

    def test_in_batch_conflict_drops_only_the_root_entry(self):
        batch = "\n".join([
            self.FORMS[4],
            f"https://mega.nz/file/{H_FILE}#{K_FILE}",
            f"https://mega.nz/file/{H_FILE}#{K_FILE2}",
        ])
        results = link_input.parse_links(batch)
        candidates = mega_candidates(results)
        issues = mega_issues(results)
        self.assertEqual(len(candidates), 1, results)
        self.assertEqual(candidates[0].url, SUB_FOLDER_URL)
        self.assertEqual(len(issues), 1, issues)
        self.assertEqual(issues[0].code, "conflicting_password")
        self.assertEqual(issues[0].line, 2)
        self.assertIn("解密密钥", issues[0].message)
        self.assertIn("确认", issues[0].message)
        assert_no_secret(self, issues[0].message)

    def test_fragment_sub_and_path_sub_merge_or_conflict(self):
        same = (f"https://mega.nz/folder/{H_FOLDER}/folder/{H_SUB}"
                f"#{K_FOLDER}/folder/{H_SUB}")
        candidates = mega_candidates(link_input.parse_links(same))
        self.assertEqual(len(candidates), 1, candidates)
        self.assertEqual(candidates[0].url, SUB_FOLDER_URL)
        self.assertEqual(candidates[0].password, K_FOLDER)

        # A different handle or a different kind is an ambiguity, not a guess.
        for text in (
            f"https://mega.nz/folder/{H_FOLDER}/folder/{H_SUB}"
            f"#{K_FOLDER}/folder/BBBBBBB2",
            f"https://mega.nz/folder/{H_FOLDER}/folder/{H_SUB}"
            f"#{K_FOLDER}/file/{H_SUB}",
        ):
            with self.subTest(text=text):
                results = link_input.parse_links(text)
                self.assertEqual(len(results), 1, results)
                issue = results[0]
                self.assertIsInstance(issue, link_input.InputIssue)
                self.assertEqual(issue.code, "invalid_url")
                self.assertFalse(mega_candidates(results))
                assert_no_secret(self, issue.message)

    def test_same_handle_file_and_folder_are_two_candidates(self):
        batch = "\n".join([
            f"https://mega.nz/file/{H_FOLDER}#{K_FILE}",
            f"https://mega.nz/folder/{H_FOLDER}#{K_FOLDER}",
        ])
        candidates = mega_candidates(link_input.parse_links(batch))
        self.assertEqual(
            [candidate.url for candidate in candidates],
            [f"https://mega.nz/file/{H_FOLDER}",
             f"https://mega.nz/folder/{H_FOLDER}"],
        )


# ===========================================================================
# M4 - key sources, ownership and ambiguity
# ===========================================================================


class MegaM04PasswordSourceTests(unittest.TestCase):
    def test_equal_fragment_and_inline_marker_collapse_to_one_candidate(self):
        text = f"https://mega.nz/file/{H_FILE}#{K_FILE} 密钥: {K_FILE}"
        candidates = mega_candidates(link_input.parse_links(text))
        self.assertEqual(len(candidates), 1, candidates)
        self.assertEqual(candidates[0].password, K_FILE)
        self.assertEqual(candidates[0].url, FILE_URL)

    def test_different_fragment_and_inline_marker_conflict(self):
        text = f"https://mega.nz/file/{H_FILE}#{K_FILE} 密钥: {K_FILE2}"
        results = link_input.parse_links(text)
        self.assertEqual(len(results), 1, results)
        issue = results[0]
        self.assertIsInstance(issue, link_input.InputIssue)
        self.assertEqual(issue.code, "conflicting_password")
        self.assertIn("解密密钥", issue.message)
        self.assertIn("确认", issue.message)
        assert_no_secret(self, issue.message)
        self.assertFalse(mega_candidates(results))

    def test_different_next_line_marker_conflicts(self):
        results = link_input.parse_links("\n".join([
            f"https://mega.nz/file/{H_FILE}#{K_FILE}",
            f"密钥: {K_FILE2}",
        ]))
        self.assertEqual(len(results), 1, results)
        issue = results[0]
        self.assertIsInstance(issue, link_input.InputIssue)
        self.assertEqual(issue.code, "conflicting_password")
        self.assertEqual(issue.line, 1)
        assert_no_secret(self, issue.message)

    def test_marker_after_two_links_belongs_to_neither(self):
        results = link_input.parse_links(
            f"https://mega.nz/file/{H_FILE} https://mega.nz/file/{H_FILE2} 密钥: {K_FILE}"
        )
        candidates = mega_candidates(results)
        self.assertEqual(len(candidates), 2, results)
        self.assertEqual([candidate.password for candidate in candidates], [None, None])
        self.assertEqual(mega_issues(results), [])

    def test_next_line_marker_after_two_links_is_no_url(self):
        results = link_input.parse_links("\n".join([
            f"https://mega.nz/file/{H_FILE} https://mega.nz/file/{H_FILE2}",
            f"密钥: {K_FILE}",
        ]))
        self.assertEqual(len(results), 3, results)
        candidates = mega_candidates(results)
        self.assertEqual(len(candidates), 2, results)
        self.assertEqual([candidate.password for candidate in candidates], [None, None])
        issues = mega_issues(results)
        self.assertEqual(len(issues), 1, results)
        self.assertEqual(issues[0].code, "no_url")
        self.assertEqual(issues[0].line, 2)

    def test_next_line_marker_after_one_link_is_attached(self):
        results = link_input.parse_links("\n".join([
            f"https://mega.nz/file/{H_FILE}",
            f"解密密钥: {K_FILE}",
        ]))
        candidates = mega_candidates(results)
        self.assertEqual(len(candidates), 1, results)
        self.assertEqual(candidates[0].password, K_FILE)

    def test_query_parameters_are_never_keys(self):
        for name in ("pwd", "password", "passcode"):
            with self.subTest(name=name):
                results = link_input.parse_links(
                    f"https://mega.nz/folder/{H_FOLDER}?{name}={K_FOLDER}"
                )
                candidates = mega_candidates(results)
                self.assertEqual(len(candidates), 1, results)
                self.assertIsNone(candidates[0].password)
                self.assertEqual(candidates[0].url, ROOT_FOLDER_URL)
                self.assertNotIn("?", candidates[0].url)

    def test_short_access_code_is_not_a_mega_key(self):
        results = link_input.parse_links(
            f"https://mega.nz/file/{H_FILE} 提取码: Ab12"
        )
        candidates = mega_candidates(results)
        self.assertEqual(len(candidates), 1, results)
        self.assertIsNone(candidates[0].password)
        self.assertEqual(mega_issues(results), [])
        self.assertNotIn("Ab12", repr(candidates[0]))


# ===========================================================================
# M5 - page: missing, short and kind-length keys
# ===========================================================================


class MegaM05KeyLengthTests(WindowHarness):
    def _assert_still_asking(self, pan, window):
        self.assertEqual(pan.session, "")
        self.assertEqual(window.history.search(source="mega"), ())
        self.assertNotIn("addShareTasks", pan.engine.methods())
        self.assertNotIn("提取码", pan.notice.text(), pan.notice.text())

    def test_empty_short_and_kind_length_keys_stay_before_openshare(self):
        window, engine = self.make_window()
        pan = window.pan

        cases = [
            (FILE_URL, "", "需要解密密钥"),
            (FILE_URL, K_SHORT, "解密密钥不正确"),
            (ROOT_FOLDER_URL, K_FILE, "解密密钥不正确"),
            (FILE_URL, K_FOLDER, "解密密钥不正确"),
        ]
        for url, key, expected in cases:
            with self.subTest(url=url, key_length=len(key)):
                pan = self.open_pan(window, url, key)
                self._assert_still_asking(pan, window)
                self.assertIn(expected, pan.notice.text(), pan.notice.text())
                assert_no_secret(self, pan.notice.text(), secrets=(key,) if key else ())
                self.assertFalse(pan.files.topLevelItemCount())

        self.assertIn("解密密钥", pan.password.placeholderText())
        self.assertNotIn("提取码", pan.password.placeholderText())
        opens = engine.params("openShare")
        self.assertEqual([params["pwd"] for params in opens],
                         ["", K_SHORT, K_FILE, K_FOLDER])

    def test_raw_pasted_key_is_normalized_into_openShare_but_not_detect(self):
        window, engine = self.make_window()
        pan = window.pan
        pan.link.setText(f"https://mega.nz/file/{H_FILE}#{K_FILE}")
        pan.parse_share()
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertTrue(pan.session, pan.notice.text())

        detects = engine.params("detect")
        self.assertEqual([params["text"] for params in detects], [FILE_URL])
        self.assertNotIn(K_FILE, "".join(str(params) for params in detects))
        opens = engine.params("openShare")
        self.assertEqual(len(opens), 1, engine.calls)
        self.assertEqual(opens[0]["pwd"], K_FILE)
        self.assertEqual(opens[0]["link"]["url"], FILE_URL)
        self.assertEqual(opens[0]["link"]["pwd"], "")
        self.assertEqual(opens[0]["link"]["extra"]["key"], "")
        self.assertEqual(len(window.history.search(source="mega")), 1)


# ===========================================================================
# M6 - the unique-detect guard on both entries
# ===========================================================================


class MegaM06DetectGuardTests(WindowHarness):
    MODES = (
        "baidu", "url_key", "id_changed", "kind_changed", "sub_changed",
        "shares_two", "extra_unknown", "extra_key", "pwd_nonempty", "none",
    )

    def test_unified_entry_rejects_every_bad_detect_shape(self):
        require_provider(self)
        window, engine = self.make_window()
        for mode in self.MODES:
            with self.subTest(mode=mode):
                engine.detect_mode = mode
                entries = self.parse_text(window, FILE_URL)
                self.assertEqual(len(entries), 1, entries)
                entry = entries[0]
                self.assertEqual(entry["status"], "failed", (mode, entry["message"]))
                self.assertIn("不一致", entry["message"], entry["message"])
                assert_no_secret(self, entry["message"])
        engine.detect_mode = "good"
        self.assertNotIn("openShare", engine.methods())
        self.assertEqual(window.history.search(source="mega"), ())

    def test_page_rejects_every_bad_detect_shape_and_keeps_the_typed_key(self):
        require_provider(self)
        window, engine = self.make_window()
        pan = window.pan
        for mode in self.MODES:
            with self.subTest(mode=mode):
                engine.detect_mode = mode
                pan = self.open_pan(window, FILE_URL, K_FILE)
                self.assertEqual(pan.session, "", (mode, pan.notice.text()))
                self.assertIn("不一致", pan.notice.text(), pan.notice.text())
                self.assertEqual(pan.password.text(), K_FILE)
                assert_no_secret(self, pan.notice.text())
        engine.detect_mode = "good"
        self.assertNotIn("openShare", engine.methods())
        self.assertEqual(window.history.search(source="mega"), ())


# ===========================================================================
# M7 - history only accepts canonical locators or None
# ===========================================================================


class MegaM07HistoryTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-history-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.db = self.root / "history.sqlite3"

    def test_direct_record_parsed_accepts_only_canonical_locator_or_none(self):
        self.assertIn("mega", history_module.SOURCES)
        store = HistoryStore(self.db)
        self.addCleanup(store.close)

        accepted = [FILE_URL, ROOT_FOLDER_URL, SUB_FOLDER_URL, None]
        for url in accepted:
            with self.subTest(url=url):
                store.record_parsed(source="mega", reopen_url=url, title="MEGA 夹具")
        self.assertEqual(len(store.search(source="mega")), 4)

        rejected = [
            "http://mega.nz/file/AAAAAAA1",
            f"https://mega.co.nz/file/{H_FILE}",
            f"https://mega.io/file/{H_FILE}",
            f"https://MEGA.NZ/file/{H_FILE}",
            f"https://mega.nz:443/file/{H_FILE}",
            f"{FILE_URL}/",
            f"{FILE_URL}?x=1",
            f"{FILE_URL}#{K_FILE}",
            f"{ROOT_FOLDER_URL}#{K_FOLDER}/folder/{H_SUB}",
            f"https://u:p@mega.nz/file/{H_FILE}",
            f"{FILE_URL}/extra",
            "https://example.com/x",
        ]
        for url in rejected:
            with self.subTest(url=url):
                with self.assertRaises(ValueError) as caught:
                    store.record_parsed(source="mega", reopen_url=url, title="不应写入")
                assert_no_secret(self, str(caught.exception))
                self.assertNotIn("example.com", str(caught.exception))
        self.assertEqual(len(store.search(source="mega")), 4)

        raw = self.db.read_bytes()
        for secret in SECRETS:
            self.assertNotIn(secret.encode(), raw)
        self.assertEqual(store.search(K_FOLDER), ())
        self.assertEqual(store.search(K_FILE), ())

    def test_bridge_drops_fragment_and_query_or_keeps_none(self):
        self.assertIn("mega", history_module.SOURCES)
        safe = reopen_url_for("mega", f"{FILE_URL}#{K_FILE}")
        self.assertEqual(safe, FILE_URL)
        self.assertEqual(reopen_url_for("mega", f"{SUB_FOLDER_URL}?x=1"), SUB_FOLDER_URL)
        self.assertIsNone(reopen_url_for("mega", "https://example.com/x"))
        self.assertIsNone(reopen_url_for("mega", f"{FILE_URL}/extra"))
        self.assertIsNone(reopen_url_for("mega", f"https://u:p@mega.nz/file/{H_FILE}"))

        # The bridge must apply the same sub-node rules as input parsing:
        # keep a modern folder sub-node, collapse a legacy root link, and treat
        # two different sub-nodes as ambiguous.
        for text, expected in (
            (f"{ROOT_FOLDER_URL}#{K_FOLDER}/folder/{H_SUB}", SUB_FOLDER_URL),
            (f"https://mega.nz/#F!{H_FOLDER}!{K_FOLDER}", ROOT_FOLDER_URL),
            (f"{SUB_FOLDER_URL}#{K_FOLDER}/folder/{H_SUB2}", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(reopen_url_for("mega", text), expected)

        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        first = bridge.record_parsed("mega", f"{FILE_URL}#{K_FILE}", "带密钥")
        self.assertIsNotNone(first)
        entry = next(item for item in bridge.search(source="mega")
                     if item.history_id == first)
        self.assertEqual(entry.reopen_url, FILE_URL)

        unrelated = bridge.record_parsed("mega", "https://example.com/x", "无关地址")
        self.assertIsNotNone(unrelated)
        entry = next(item for item in bridge.search(source="mega")
                     if item.history_id == unrelated)
        self.assertIsNone(entry.reopen_url)
        raw = self.db.read_bytes()
        for secret in SECRETS:
            self.assertNotIn(secret.encode(), raw)
        self.assertNotIn(b"example.com/x", raw)

        # The same share as root and as a sub-node are two records.
        root_id = bridge.record_parsed("mega", ROOT_FOLDER_URL, "根")
        sub_id = bridge.record_parsed("mega", SUB_FOLDER_URL, "子节点")
        self.assertNotEqual(root_id, sub_id)
        self.assertEqual(
            {item.reopen_url for item in bridge.search(source="mega")
             if item.history_id in (root_id, sub_id)},
            {ROOT_FOLDER_URL, SUB_FOLDER_URL},
        )


# ===========================================================================
# M8 - memory hand-off, history reopen without key, no key reuse
# ===========================================================================


class MegaM08HandoffTests(WindowHarness):
    def test_unified_entry_hands_off_the_memory_key_and_history_reopens_empty(self):
        require_provider(self)
        window, engine = self.make_window()
        page = window.link_page
        entries = self.parse_text(window, f"https://mega.nz/file/{H_FILE}#{K_FILE}")
        self.assertEqual(len(entries), 1, entries)
        entry = entries[0]
        self.assertEqual(entry["status"], "ready", entry["message"])
        self.assertEqual(entry["candidate"].source, "mega")
        self.assertEqual(entry["candidate"].url, FILE_URL)
        self.assertEqual(entry["candidate"].password, K_FILE)
        self.assertNotIn(K_FILE, entry["row"].text(2))
        self.assertNotIn(K_FILE, entry["row"].toolTip(2))

        records = window.history.search(source="mega")
        self.assertEqual(len(records), 1, records)
        self.assertEqual(records[0].reopen_url, FILE_URL)

        # Click "在网盘页选择文件": the current candidate's memory key moves
        # into the masked box and the page parses once, with no retyping.
        self.select_entry(window, 0)
        page.pan_button.click()
        self.assertIs(window.tabs.currentWidget(), window.pan)
        pan = window.pan
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertEqual(pan.link.text(), FILE_URL)
        self.assertEqual(pan.password.text(), K_FILE)
        self.assertTrue(pan.session, pan.notice.text())

        detects = [params["text"] for params in engine.params("detect")]
        self.assertEqual(detects, [FILE_URL, FILE_URL])
        opens = engine.params("openShare")
        self.assertEqual([params["pwd"] for params in opens], [K_FILE, K_FILE])
        self.assertNotIn(K_FILE, pan.link.text())
        self.assertEqual(len(window.history.search(source="mega")), 1)

        # Reopen from history: only the locator is passed; the key box is
        # empty, the page asks for the key and does not write history early.
        history_page = window.history_page
        history_page.refresh()
        row = next(
            history_page.items.topLevelItem(index)
            for index, record in enumerate(history_page.entries)
            if record.source == "mega"
        )
        history_page.items.setCurrentItem(row)
        history_page.reopen_button.click()
        self.assertIs(window.tabs.currentWidget(), window.pan)
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertEqual(pan.link.text(), FILE_URL)
        self.assertEqual(pan.password.text(), "")
        self.assertEqual(pan.session, "")
        self.assertIn("不含解密密钥", pan.notice.text(), pan.notice.text())
        self.assertEqual(len(window.history.search(source="mega")), 1)

        pan.password.setText(K_FILE)
        pan.parse_share()
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertTrue(pan.session, pan.notice.text())
        self.assertEqual(len(window.history.search(source="mega")), 1)

        # Switch to another MEGA share with no key: the first share's key must
        # not be reused, neither by the unified entry nor by the page.
        page.text.setPlainText(FILE2_URL)
        page.parse_button.click()
        self.assertTrue(wait_until(lambda: not page.parsing and not page.job.active))
        second = page.entries[0]
        self.assertEqual(second["status"], "failed", second["message"])
        self.assertIn("解密密钥", second["message"])
        engine.calls.clear()
        window.open_pan_candidate("mega", FILE2_URL, "")
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertEqual(pan.link.text(), FILE2_URL)
        self.assertEqual(pan.password.text(), "")
        self.assertEqual(pan.session, "")
        self.assertEqual([params["pwd"] for params in engine.params("openShare")], [""])

        # Only the two input boxes may hold a key; ordinary text must not.
        for text in (pan.notice.text(), pan.folder_label.text(),
                     window.link_page.notice.text(), second.get("message") or ""):
            assert_no_secret(self, text)


# ===========================================================================
# M9 - anonymous accounts, listDir, addShareTasks and empty/subfile shares
# ===========================================================================


class MegaM09AnonymousTests(WindowHarness):
    def test_anonymous_browse_download_and_path_based_save_directory(self):
        require_provider(self)
        window, engine = self.make_window()
        window.show()
        _APP.processEvents()
        pan = window.pan

        self.assertIn("mega", pan.account_labels)
        self.assertIn("无需登录", pan.account_labels["mega"].text())
        self.assertIn("匿名", pan.account_labels["mega"].text())
        # The cloud page is not the current tab, so isVisibleTo(pan) is the
        # stable check: MEGA's QR button is hidden, the others are not.
        self.assertTrue(pan.login_buttons["mega"].isHidden())
        self.assertFalse(pan.login_buttons["mega"].isVisibleTo(pan))
        self.assertTrue(pan.login_buttons["baidu"].isVisibleTo(pan))

        pan = self.open_pan(window, ROOT_FOLDER_URL, K_FOLDER)
        self.assertEqual(pan.provider, "mega")
        self.assertTrue(pan.session, pan.notice.text())
        self.assertEqual(len(pan.folders), 1)
        self.assertEqual(pan.folders[0][0], "Movies")
        self.assertEqual(pan.files.topLevelItemCount(), 2)
        self.assertIn("无需登录", pan.selection_hint())

        # Downloading a root file must skip login and refreshAccount.
        pan.files.topLevelItem(1).setSelected(True)
        pan.directory.setText(str(self.downloads))
        pan.download_button.click()
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertNotIn("refreshAccount", engine.methods())
        add_calls = engine.params("addShareTasks")
        self.assertEqual(len(add_calls), 1, engine.calls)
        self.assertEqual(Path(add_calls[0]["saveDir"]).resolve(),
                         self.downloads.resolve())
        self.assertEqual([item["id"] for item in add_calls[0]["entries"]], ["E01File01"])
        self.assertIn(("pan", "mega-E01File01"), window.queue.rows)
        row = window.queue.rows[("pan", "mega-E01File01")][1]
        self.assertEqual(row.text(1), "Mega")

        # The engine-derived saveDir includes the share root name.
        completed_path = self.downloads / "Movies" / "E01.mkv"
        completed_path.parent.mkdir(parents=True, exist_ok=True)
        completed_path.write_bytes(b"mega")
        engine.event.emit("tasks", {"updated": [{
            "id": "mega-E01File01", "provider": "mega", "name": "E01.mkv",
            "status": "completed", "filePath": str(completed_path),
            "verified": "Mega MAC", "size": 2048, "downloaded": 2048,
        }]})
        record = next(item for item in window.history.search(source="mega")
                      if item.reopen_url == ROOT_FOLDER_URL)
        self.assertEqual([file.path for file in record.files], [completed_path])

        # A folder is listed by dirId and its file downloads into the deeper path.
        pan.files.clearSelection()
        pan.files.topLevelItem(0).setSelected(True)
        pan.open_folder_button.click()
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertEqual(len(pan.folders), 2)
        self.assertEqual(pan.files.topLevelItemCount(), 1)
        pan.files.topLevelItem(0).setSelected(True)
        pan.download_button.click()
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        add_calls = engine.params("addShareTasks")
        self.assertEqual(len(add_calls), 2, engine.calls)
        self.assertEqual(Path(add_calls[1]["saveDir"]).resolve(),
                         self.downloads.resolve())
        added = [task for task in window.queue.rows if task[0] == "pan"]
        self.assertIn(("pan", "mega-E02File01"), added)

        # Empty directory: a non-empty sessionId with entries=[] is success and
        # is recorded; a missing key with sessionId="" is not a success.
        pan = self.open_pan(window, EMPTY_FOLDER_URL, K_FOLDER)
        self.assertTrue(pan.session, pan.notice.text())
        self.assertEqual(pan.files.topLevelItemCount(), 0)
        self.assertIn("此目录为空", pan.notice.text())
        self.assertIn(
            EMPTY_FOLDER_URL,
            [item.reopen_url for item in window.history.search(source="mega")],
        )

        before = len(window.history.search(source="mega"))
        pan = self.open_pan(window, FILE2_URL)
        self.assertEqual(pan.session, "")
        self.assertIn("需要解密密钥", pan.notice.text())
        self.assertEqual(len(window.history.search(source="mega")), before)

        # A sub-file locator opens one file path; listDir is not called and the
        # returned saveDir is the selected directory itself.
        list_calls = len(engine.params("listDir"))
        pan = self.open_pan(window, SUB_FILE_URL, K_FOLDER)
        self.assertTrue(pan.session, pan.notice.text())
        opens = engine.params("openShare")
        self.assertEqual(opens[-1]["link"]["extra"]["sub"], H_SUBFILE)
        self.assertEqual(len(engine.params("listDir")), list_calls)
        self.assertEqual(pan.files.topLevelItemCount(), 1)
        pan.files.topLevelItem(0).setSelected(True)
        pan.download_button.click()
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        add_calls = engine.params("addShareTasks")
        self.assertEqual(Path(add_calls[-1]["saveDir"]).resolve(),
                         self.downloads.resolve())
        self.assertEqual(
            Path(add_calls[-1]["entries"][0]["path"]), Path("E02.mkv")
        )

        # No QR dialog is ever created for MEGA.
        with mock.patch.object(pan_page_module, "LoginDialog", FakeLoginDialog):
            pan.open_login("mega")
        self.assertEqual(FakeLoginDialog.instances, [])

    def test_engine_returning_an_empty_session_is_not_a_success(self):
        require_provider(self)
        window, engine = self.make_window()
        pan = window.pan

        # An entry list without a session id is a failed open, not an empty
        # share, and must not be recorded. The empty-but-valid share is covered
        # once in the browsing test above.
        engine.open_mode = "no_session"
        before = len(window.history.search(source="mega"))
        pan = self.open_pan(window, FILE2_URL, K_FILE2)
        self.assertEqual(pan.session, "")
        self.assertEqual(len(window.history.search(source="mega")), before)


# ===========================================================================
# M10 - IPC payloads and the filePath completion rule
# ===========================================================================


class MegaM10IpcTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-ipc-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        self.video = FakeVideoQueue()
        self.engine = FakeMegaPanEngine(self.root / "pan")
        self.engine.online = True
        self.queue = DownloadQueue(self.video, self.engine)
        self.addCleanup(self.queue.deleteLater)
        self.addCleanup(self.engine.deleteLater)
        _APP.processEvents()

    def test_pause_and_resume_payloads_for_running_paused_and_failed(self):
        self.engine.event.emit("tasks", {"updated": [
            task_for("mega", "m-running", "running"),
            task_for("mega", "m-paused", "paused"),
            task_for("mega", "m-failed", "failed"),
        ]})
        queue = self.queue

        running_row = queue.rows[("pan", "m-running")][1]
        queue.tasks.setCurrentItem(running_row)
        self.assertTrue(queue.pause_button.isEnabled())
        queue.pause_button.click()
        self.assertEqual(self.engine.calls[-1], ("pause", {"id": "m-running"}))

        paused_row = queue.rows[("pan", "m-paused")][1]
        queue.tasks.setCurrentItem(paused_row)
        self.assertTrue(queue.resume_button.isEnabled())
        queue.resume_button.click()
        self.assertEqual(self.engine.calls[-1], ("resume", {"id": "m-paused"}))

        failed_row = queue.rows[("pan", "m-failed")][1]
        queue.tasks.setCurrentItem(failed_row)
        self.assertTrue(queue.resume_button.isEnabled())
        queue.resume_button.click()
        self.assertEqual(self.engine.calls[-1], ("resume", {"id": "m-failed"}))

        # The queue never invents retryFailed/removeMany; no such call is made.
        self.assertNotIn("retryFailed", self.engine.methods())
        self.assertNotIn("removeMany", self.engine.methods())

    def test_file_path_is_not_a_completion_predicate(self):
        self.assertIn("mega", history_module.SOURCES)
        db = self.root / "history.sqlite3"
        bridge = HistoryBridge(db)
        self.addCleanup(bridge.close)
        history_id = bridge.record_parsed("mega", FILE_URL, "MEGA 路径判据")
        bridge.bind(history_id, "mega-run")
        final = self.root / "downloads" / "Single.mkv"
        final.parent.mkdir(parents=True, exist_ok=True)
        final.write_bytes(b"mega")

        running = {"id": "mega-run", "provider": "mega", "status": "running",
                   "filePath": str(final)}
        self.assertIsNone(bridge.observe(running))
        for status in ("cancelled", "failed", "paused"):
            with self.subTest(status=status):
                self.assertIsNone(bridge.observe({**running, "status": status}))
        self.assertIsNone(bridge.observe({
            "id": "mega-run", "provider": "mega", "status": "completed",
            "filePath": "relative/Single.mkv",
        }))
        self.assertIsNone(bridge.observe({
            "id": "mega-run", "provider": "mega", "status": "completed",
            "saveDir": str(final.parent),
        }))
        self.assertEqual(bridge.observe({
            "id": "mega-run", "provider": "mega", "status": "completed",
            "filePath": str(final),
        }), "recorded")
        entry = next(item for item in bridge.search(source="mega")
                     if item.history_id == history_id)
        self.assertEqual([file.path for file in entry.files], [final])

    def test_page_closes_its_session_when_the_link_changes(self):
        engine = FakeMegaPanEngine(self.root / "page-pan")
        engine.online = True
        page = pan_page_module.PanPage(str(self.downloads), engine=engine)
        self.addCleanup(page.deleteLater)
        self.downloads.mkdir(exist_ok=True)
        page.link.setText(ROOT_FOLDER_URL)
        page.password.setText(K_FOLDER)
        page.parse_share()
        self.assertTrue(wait_until(lambda: not page.operation), page.notice.text())
        self.assertTrue(page.session)
        page.link.setText(FILE_URL)
        self.assertTrue(wait_until(
            lambda: any(name == "closeShare" for name, _p in engine.calls)
        ), engine.calls)
        close = [params for name, params in engine.calls if name == "closeShare"]
        self.assertTrue(close)
        self.assertTrue(close[-1].get("sessionId"))


# ===========================================================================
# M11 - 509 quota wording for retryAt future vs zero; old source unchanged
# ===========================================================================


class MegaM11QuotaTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-quota-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.video = FakeVideoQueue()
        self.engine = FakeMegaPanEngine(Path(self._temp.name) / "pan")
        self.engine.online = True
        self.queue = DownloadQueue(self.video, self.engine)
        self.addCleanup(self.queue.deleteLater)
        self.addCleanup(self.engine.deleteLater)
        _APP.processEvents()

    def test_retry_at_milliseconds_future_expired_and_paused_wording(self):
        require_provider(self)
        # The engine reports retryAt as UnixMilli, not seconds.
        now_ms = int(time.time() * 1000)
        future_ms = now_ms + 3_600_000
        expired_ms = now_ms - 3_600_000
        api_text = "流量配额已用完（-17）"
        http_text = "连续重试 8 次仍失败：流量配额已用完（509），稍后会自动重试"
        self.engine.event.emit("tasks", {"updated": [
            task_for("mega", "m-a", "failed", error=api_text, retryAt=future_ms),
            task_for("mega", "m-b", "failed", error=http_text, retryAt=0),
            task_for("mega", "m-c", "failed", error=http_text, retryAt=expired_ms),
            task_for("mega", "m-d", "paused", error=api_text, retryAt=future_ms),
            task_for("baidu", "b-a", "failed", error=http_text, retryAt=future_ms),
        ]})

        a_text = self.queue.rows[("pan", "m-a")][1].text(2)
        b_text = self.queue.rows[("pan", "m-b")][1].text(2)
        c_text = self.queue.rows[("pan", "m-c")][1].text(2)
        d_text = self.queue.rows[("pan", "m-d")][1].text(2)
        # A scheduled retry promises automatic retry; the fixed wording says
        # "稍后手动重试", so only the "稍后" prefix is common to both branches.
        self.assertIn("自动重试", a_text, a_text)
        self.assertIn("稍后", a_text, a_text)
        self.assertIn("稍后重试", b_text, b_text)
        self.assertNotIn("自动", b_text, b_text)
        # An already-expired non-zero retryAt has no scheduled retry left.
        self.assertIn("稍后重试", c_text, c_text)
        self.assertNotIn("自动", c_text, c_text)
        # A paused task is not a failed queue entry, so a future retryAt must
        # not be described as an automatic retry.
        self.assertNotIn("自动", d_text, d_text)
        for text in (a_text, b_text, c_text, d_text):
            for forbidden in ("登录", "损坏", "换账号", "509", "-17", K_FILE):
                self.assertNotIn(forbidden, text, text)

        baidu_text = self.queue.rows[("pan", "b-a")][1].text(2)
        self.assertEqual(baidu_text, error_text(http_text, "网盘下载失败，可重试。"))
        self.assertNotIn("配额", baidu_text, baidu_text)

        direct = error_text(http_text, "回退", provider="mega")
        self.assertIn("配额", direct)
        self.assertIn("稍后重试", direct)
        self.assertNotIn("自动", direct)
        assert_no_secret(self, direct)


# ===========================================================================
# M12 - MAC failure wording, no temp-file promise, later completion
# ===========================================================================


class MegaM12MacTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-mac-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.video = FakeVideoQueue()
        self.engine = FakeMegaPanEngine(self.root / "pan")
        self.engine.online = True
        self.bridge = HistoryBridge(self.root / "history.sqlite3")
        self.addCleanup(self.bridge.close)
        self.queue = DownloadQueue(self.video, self.engine, history=self.bridge)
        self.addCleanup(self.queue.deleteLater)
        self.addCleanup(self.engine.deleteLater)
        _APP.processEvents()

    def test_mac_failure_wording_and_retry_completion(self):
        require_provider(self)
        mac_text = "文件校验失败（内容已损坏），请重试，会重新下载"
        self.engine.event.emit("tasks", {"updated": [
            task_for("mega", "m-mac", "failed", error=mac_text,
                     retryAt=0, downloaded=0),
            task_for("baidu", "b-mac", "failed", error=mac_text, retryAt=0),
        ]})

        mega_text = self.queue.rows[("pan", "m-mac")][1].text(2)
        self.assertIn("内容已损坏", mega_text, mega_text)
        self.assertIn("从头重新下载", mega_text, mega_text)
        self.assertIn("重试", mega_text, mega_text)
        for forbidden in ("已删除临时文件", "配额", "登录", "509"):
            self.assertNotIn(forbidden, mega_text, mega_text)

        baidu_text = self.queue.rows[("pan", "b-mac")][1].text(2)
        self.assertEqual(baidu_text, error_text(mac_text, "网盘下载失败，可重试。"))

        history_id = self.bridge.record_parsed("mega", FILE_URL, "MEGA MAC 重试")
        self.bridge.bind(history_id, "m-mac")
        final = self.root / "downloads" / "Single.mkv"
        final.parent.mkdir()
        final.write_bytes(b"mega")
        self.engine.event.emit("tasks", {"updated": [{
            "id": "m-mac", "provider": "mega", "name": "Single.mkv",
            "status": "completed", "filePath": str(final),
            "verified": "Mega MAC", "size": 1024, "downloaded": 1024,
        }]})
        row = self.queue.rows[("pan", "m-mac")][1]
        self.assertEqual(row.text(3), "100% · 校验通过")
        entry = next(item for item in self.bridge.search(source="mega")
                     if item.history_id == history_id)
        self.assertEqual([file.path for file in entry.files], [final])


# ===========================================================================
# M13 - key redaction across the observable surface
# ===========================================================================


class MegaM13RedactionTests(WindowHarness):
    def _widget_texts(self, window):
        values = [window.windowTitle()]
        for widget in window.findChildren(QWidget):
            if widget is window.link_page.text:
                continue  # the raw paste box is an explicit allowed exception
            if isinstance(widget, QLineEdit) and (
                widget.echoMode() == QLineEdit.EchoMode.Password
            ):
                continue  # the masked key box is the other allowed exception
            if isinstance(widget, QPlainTextEdit):
                values.append(widget.toPlainText())
            if hasattr(widget, "text") and callable(widget.text):
                values.append(widget.text())
            values.append(widget.toolTip())
            values.append(widget.accessibleName())
            if isinstance(widget, QTreeWidget):
                stack = [widget.topLevelItem(index)
                         for index in range(widget.topLevelItemCount())]
                while stack:
                    item = stack.pop()
                    for column in range(item.columnCount()):
                        values.append(item.text(column))
                        values.append(item.toolTip(column))
                    stack.extend(item.child(index) for index in range(item.childCount()))
        return [value for value in values if value]

    def test_keys_stay_out_of_qt_text_tooltips_repr_and_error_text(self):
        require_provider(self)
        window, engine = self.make_window()
        pan = pan = window.pan

        entries = self.parse_text(window, f"https://mega.nz/file/{H_FILE}#{K_FILE}")
        candidate = entries[0]["candidate"]
        self.assertNotEqual(candidate.source, "video")
        assert_no_secret(self, repr(candidate))
        for entry in entries:
            assert_no_secret(self, repr(entry))

        window.open_pan_candidate("mega", FILE_URL, K_FILE)
        self.assertTrue(wait_until(lambda: not pan.operation), pan.notice.text())
        self.assertTrue(pan.session)

        # Inject keys and CDN-like details into a queue error row.
        engine.event.emit("tasks", {"updated": [{
            "id": "mega-leak", "provider": "mega", "name": "Single.mkv",
            "status": "failed", "size": 1024, "downloaded": 0,
            "error": f"密钥 {K_FILE} 无效 https://cdn.example.test/{K_FOLDER}",
        }]})

        # Every MEGA branch must ignore the detail and never echo a key.
        details = [
            "流量配额已用完（-17）",
            "流量配额已用完（509）",
            "文件校验失败（内容已损坏）",
            "暂不支持登录：Mega",
            "Mega 密钥损坏 key=" + K_FILE,
            "分享不存在、已取消或已过期（-9）",
            f"未知错误 {K_FILE} https://cdn.example.test/file?token={K_FOLDER}",
        ]
        for detail in details:
            with self.subTest(detail=detail):
                for kwargs in ({}, {"provider": "mega"}, {"provider": "baidu"}):
                    value = error_text(detail, "固定回退", **kwargs)
                    assert_no_secret(self, value)
                    self.assertNotIn("cdn.example.test", value)

        unknown = error_text(
            f"未知错误 {K_FILE} https://cdn.example.test/x?token={K_FOLDER}",
            "MEGA 下载失败，请稍后重试；若持续失败请重新解析分享。",
            provider="mega",
        )
        self.assertNotIn("cdn", unknown)
        self.assertNotIn("http", unknown)
        self.assertNotIn("未知错误", unknown)

        collector = _LogCapture()
        logging.getLogger().addHandler(collector)
        logging.getLogger().setLevel(logging.DEBUG)
        try:
            window.history_page.refresh()
            for text in self._widget_texts(window):
                assert_no_secret(self, text)
        finally:
            logging.getLogger().removeHandler(collector)
        for message in collector.messages:
            assert_no_secret(self, message)


# ===========================================================================
# M14 - completion, replay, conflict, restart and listTasks shapes
# ===========================================================================


class MegaM14RestartTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-restart-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.db = self.root / "history.sqlite3"
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()

    def test_bind_complete_replay_conflict_restart_and_early_completion(self):
        self.assertIn("mega", history_module.SOURCES)
        bridge = HistoryBridge(self.db)
        history_id = bridge.record_parsed("mega", ROOT_FOLDER_URL, "Movies")
        bridge.bind(history_id, "mega-t1")
        bridge.bind(history_id, "mega-t2")
        first = self.downloads / "Movies" / "E01.mkv"
        second = self.downloads / "Movies" / "Season 1" / "E02.mkv"
        first.parent.mkdir(parents=True)
        second.parent.mkdir(parents=True)
        first.write_bytes(b"a")
        second.write_bytes(b"b")

        self.assertEqual(bridge.observe({
            "id": "mega-t1", "provider": "mega", "status": "completed",
            "filePath": str(first),
        }), "recorded")
        self.assertEqual(bridge.observe({
            "id": "mega-t2", "provider": "mega", "status": "completed",
            "filePath": str(second),
        }), "recorded")
        entry = next(item for item in bridge.search(source="mega")
                     if item.history_id == history_id)
        self.assertEqual({file.path for file in entry.files}, {first, second})
        parsed_at = entry.last_parsed_at

        # Replaying the same write adds nothing and does not move the parse time.
        self.assertEqual(bridge.observe({
            "id": "mega-t1", "provider": "mega", "status": "completed",
            "filePath": str(first),
        }), "duplicate")
        conflict = self.downloads / "conflict.mkv"
        conflict.write_bytes(b"c")
        self.assertEqual(bridge.observe({
            "id": "mega-t1", "provider": "mega", "status": "completed",
            "filePath": str(conflict),
        }), "conflict")
        entry = next(item for item in bridge.search(source="mega")
                     if item.history_id == history_id)
        self.assertEqual({file.path for file in entry.files}, {first, second})
        self.assertEqual(entry.last_parsed_at, parsed_at)

        # Completion before binding is held, then written once the id is bound.
        early = self.downloads / "early.mkv"
        early.write_bytes(b"d")
        self.assertEqual(bridge.observe({
            "id": "mega-early", "provider": "mega", "status": "completed",
            "filePath": str(early),
        }), "unbound")
        self.assertTrue(bridge.bind(history_id, "mega-early"))
        entry = next(item for item in bridge.search(source="mega")
                     if item.history_id == history_id)
        self.assertEqual({file.path for file in entry.files}, {first, second, early})

        # A bound completion not yet recorded is backfilled once on restart.
        late = self.downloads / "late.mkv"
        late.write_bytes(b"e")
        bridge.bind(history_id, "mega-late")
        bridge.close()
        restarted = HistoryBridge(self.db)
        self.addCleanup(restarted.close)
        tasks = [
            {"id": "mega-t1", "provider": "mega", "status": "completed",
             "filePath": str(first)},
            {"id": "mega-late", "provider": "mega", "status": "completed",
             "filePath": str(late)},
            {"id": "mega-paused", "provider": "mega", "status": "paused",
             "filePath": str(late)},
        ]
        self.assertEqual(restarted.backfill(tasks), 1)
        self.assertEqual(restarted.backfill(tasks), 0)
        entry = next(item for item in restarted.search(source="mega")
                     if item.history_id == history_id)
        self.assertEqual({file.path for file in entry.files},
                         {first, second, early, late})

    def test_list_tasks_array_and_tasks_event_object_are_not_mixed(self):
        video = FakeVideoQueue()
        engine = FakeMegaPanEngine(self.root / "pan")
        engine.online = True
        queue = DownloadQueue(video, engine)
        self.addCleanup(queue.deleteLater)
        self.addCleanup(engine.deleteLater)
        _APP.processEvents()

        snapshot = [
            task_for("mega", "m-1", "running", filePath=str(self.downloads / "a.bin")),
            task_for("mega", "m-2", "paused"),
        ]
        self.assertIsInstance(snapshot, list)
        queue.load_pan_tasks(snapshot, "")
        self.assertIn(("pan", "m-1"), queue.rows)
        self.assertIn(("pan", "m-2"), queue.rows)

        # A running task that already carries the final filePath is not a
        # completion; only status completed plus an absolute path is.
        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        history_id = bridge.record_parsed("mega", ROOT_FOLDER_URL, "Movies")
        self.assertIsNone(bridge.observe(queue.rows[("pan", "m-1")][0]))
        bridge.bind(history_id, "m-3")

        event = {
            "event": "tasks",
            "data": {
                "updated": [
                    task_for("mega", "m-1", "completed",
                             filePath=str(self.downloads / "a.bin"),
                             verified="Mega MAC"),
                    task_for("mega", "m-3", "completed",
                             filePath=str(self.downloads / "b.bin")),
                ],
                "removed": ["m-2"],
            },
        }
        queue.engine_event("tasks", event["data"])
        self.assertEqual(queue.rows[("pan", "m-1")][0]["status"], "completed")
        self.assertEqual(queue.rows[("pan", "m-1")][1].text(3), "100% · 校验通过")
        self.assertIn(("pan", "m-3"), queue.rows)
        self.assertNotIn(("pan", "m-2"), queue.rows)
        self.assertNotIn(("pan", "m-2"), queue.rows)

        # Removing a queue row must not remove the history record.
        self.assertTrue(any(item.history_id == history_id
                            for item in bridge.search(source="mega")))


# ===========================================================================
# M15 - compatibility invariants (app-facing)
# ===========================================================================


class MegaM15CompatibilityTests(unittest.TestCase):
    def test_source_labels_and_provider_names_stay_consistent(self):
        self.assertEqual(require_provider(self), "Mega")
        self.assertEqual(PROVIDERS.get("baidu"), "百度网盘")
        self.assertEqual(PROVIDERS.get("quark"), "夸克网盘")
        self.assertEqual(PROVIDERS.get("pan123"), "123云盘")
        self.assertEqual(link_input.PROVIDER_LABELS.get("mega"), "Mega")
        self.assertEqual(link_page_module.SOURCE_LABELS.get("mega"), "Mega")
        self.assertEqual(history_page_module.SOURCE_LABELS.get("mega"), "Mega")
        self.assertIn("mega", history_module.SOURCES)

    def test_error_text_keeps_old_sources_byte_for_byte(self):
        samples = [
            ("分享不存在、已取消或已过期（-9）", "回退"),
            ("提取码不正确", "回退"),
            ("登录已失效", "回退"),
            ("解析结果已过期，请重新解析链接", "回退"),
            ("流量配额已用完（509）", "回退"),
        ]
        for detail, fallback in samples:
            with self.subTest(detail=detail):
                self.assertEqual(error_text(detail, fallback),
                                 error_text(detail, fallback, provider="baidu"))
                self.assertEqual(error_text(detail, fallback),
                                 error_text(detail, fallback, provider="quark"))
        self.assertEqual(error_text("完全未知的文本", "固定回退", provider="baidu"),
                         "固定回退")


# ===========================================================================
# Locked pan-engine 1.1.0 offline probes (M10/M15)
# ===========================================================================


class _PinnedEngineProbe:
    """Shared disposable ``pan-engine.exe`` runner for the offline probes.

    The engine is started once per test with throw-away ``-data``/``-download``
    directories and a fixed request stream; it never receives a real handle or
    key and never opens a share.
    """

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="mega-probe-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def run_engine(self, requests):
        data = self.root / "data"
        data.mkdir(exist_ok=True)
        downloads = self.root / "downloads"
        downloads.mkdir(exist_ok=True)
        environment = dict(
            os.environ,
            NO_PROXY="127.0.0.1,localhost",
            no_proxy="127.0.0.1,localhost",
        )
        completed = subprocess.run(
            [str(PAN_BINARY), "-data", str(data), "-download", str(downloads)],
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


@unittest.skipUnless(PAN_BINARY.is_file(), "pan-engine.exe is not available")
class MegaLockedEngineIpcProbeTests(_PinnedEngineProbe, unittest.TestCase):
    """M10 IPC shapes against the shipped engine; empty queue only, no network."""

    def test_pause_resume_remove_many_close_share_and_retry_failed_shapes(self):
        replies = self.run_engine([
            {"id": 1, "method": "retryFailed", "params": {}},
            {"id": 2, "method": "closeShare", "params": {"sessionId": "probe-session"}},
            {"id": 3, "method": "removeMany", "params": {"ids": [], "deleteFile": False}},
            {"id": 4, "method": "removeMany", "params": {"ids": [], "deleteFile": True}},
            {"id": 5, "method": "pause", "params": {"id": "probe-missing"}},
            {"id": 6, "method": "resume", "params": {"id": "probe-missing"}},
            {"id": 99, "method": "shutdown"},
        ])
        self.assertEqual(replies[1]["result"], 0)
        for request_id in (2, 3, 4, 5, 6):
            with self.subTest(request_id=request_id):
                self.assertIsNone(replies[request_id]["result"])


@unittest.skipUnless(PAN_BINARY.is_file(), "pan-engine.exe is not available")
class MegaM15LockedEngineProbeTests(_PinnedEngineProbe, unittest.TestCase):
    """M15: shipped engine shapes for canonical locators and local rejections."""

    def _open_params(self, url, kind, key):
        return {"link": {
            "provider": "mega", "providerName": "Mega", "url": url,
            "id": locator_parts(url)[1], "pwd": "",
            "extra": {"kind": kind, "key": "",
                      "sub": locator_parts(url)[2]},
        }, "pwd": key}

    def test_detect_and_local_openshare_shapes_match_the_spec(self):
        requests = [
            {"id": 1, "method": "detect", "params": {"text": FILE_URL}},
            {"id": 2, "method": "detect", "params": {"text": ROOT_FOLDER_URL}},
            {"id": 3, "method": "detect", "params": {"text": SUB_FILE_URL}},
            {"id": 4, "method": "openShare",
             "params": self._open_params(FILE_URL, "file", "")},
            {"id": 5, "method": "openShare",
             "params": self._open_params(FILE_URL, "file", K_SHORT)},
            {"id": 6, "method": "openShare",
             "params": self._open_params(ROOT_FOLDER_URL, "folder", K_FILE)},
            {"id": 7, "method": "openShare",
             "params": self._open_params(FILE_URL, "file", K_FOLDER)},
            {"id": 8, "method": "accounts", "params": {}},
            {"id": 9, "method": "detect", "params": {
                "text": "https://pan.baidu.com/s/1Fixture https://pan.quark.cn/s/fixture"}},
            {"id": 10, "method": "retryFailed", "params": {}},
            {"id": 11, "method": "closeShare", "params": {"sessionId": "probe-session"}},
            {"id": 99, "method": "shutdown"},
        ]
        replies = self.run_engine(requests)

        expected = {
            1: (FILE_URL, "file", ""),
            2: (ROOT_FOLDER_URL, "folder", ""),
            3: (SUB_FILE_URL, "folder", H_SUBFILE),
        }
        for request_id, (url, kind, sub) in expected.items():
            with self.subTest(request_id=request_id):
                result = replies[request_id].get("result") or {}
                shares = result.get("shares") or []
                self.assertEqual(len(shares), 1, result)
                share = shares[0]
                self.assertEqual(share.get("provider"), "mega")
                self.assertEqual(share.get("providerName"), "Mega")
                self.assertEqual(share.get("url"), url)
                self.assertEqual(share.get("pwd"), "")
                self.assertEqual(share["extra"].get("key"), "")
                self.assertEqual(share["extra"].get("kind"), kind)
                self.assertEqual(share["extra"].get("sub"), sub)

        empty = replies[4].get("result") or {}
        self.assertTrue(empty.get("needPassword"))
        self.assertFalse(empty.get("wrongPassword"))
        self.assertEqual(empty.get("passwordLabel"), "解密密钥")
        self.assertEqual(empty.get("sessionId"), "")
        self.assertEqual(empty.get("entries"), [])
        for request_id in (5, 6, 7):
            with self.subTest(request_id=request_id):
                result = replies[request_id].get("result") or {}
                self.assertTrue(result.get("needPassword"))
                self.assertTrue(result.get("wrongPassword"))
                self.assertEqual(result.get("passwordLabel"), "解密密钥")
                self.assertEqual(result.get("sessionId"), "")
                self.assertEqual(result.get("entries"), [])

        accounts = replies[8].get("result")
        self.assertIsInstance(accounts, list)
        by_provider = {item.get("provider"): item for item in accounts}
        self.assertTrue({"pan123", "baidu", "quark", "mega"}.issubset(set(by_provider)))
        self.assertLessEqual(set(by_provider), {"pan123", "baidu", "quark", "mega", "pikpak"})
        mega = by_provider["mega"]
        self.assertEqual(mega.get("providerName"), "Mega")
        self.assertFalse(mega.get("loggedIn"))
        self.assertFalse(mega.get("canLogin"))
        self.assertEqual(mega.get("note"), "Mega 分享链接不需要登录即可下载")

        legacy = replies[9].get("result") or {}
        self.assertEqual(
            {share.get("provider") for share in legacy.get("shares") or []},
            {"baidu", "quark"},
            "the existing {baidu, quark} equality assertion must stay intact",
        )

        self.assertEqual(replies[10].get("result"), 0)
        self.assertIsNone(replies[11].get("result"))


# ===========================================================================
# R1-R6 are external acceptance cases, documented here but deliberately not
# implemented as tests: each needs an authorised real MEGA share or account,
# which this offline suite must never touch.  They stay as a hand-off note and
# are not "passing" skips.
#
#   R1  a small real file: open, download, Mega MAC verified
#   R2  a real two-layer folder: the actual opened level's title and entries
#   R3  a large real file: pause/resume with observable Range segments
#   R4  a real legacy (`#F!<handle>!<key>`) share and its key
#   R5  a real share with a missing/wrong key (server-side wrongPassword)
#   R6  the two real restart paths (resume without re-sending addShareTasks)


if __name__ == "__main__":
    unittest.main()
