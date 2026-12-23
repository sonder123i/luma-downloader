"""End-to-end offline workflow for the unified entry, queue and history.

ROADMAP task C, phase 2.  These tests start from the real main window and its
page callbacks rather than calling ``HistoryStore`` directly: pasted text goes
through ``LinkPage``, shares are handed to the real ``PanPage``, video tasks are
queued in the real ``VideoQueue``/``DownloadQueue``, and history writes go
through ``HistoryBridge`` and the window's bind/observe/reopen slots.

Everything is isolated: an offscreen Qt platform, a temporary data directory,
a synthetic video worker and a synthetic pan engine.  No cloud account is used,
no network request is made, and the real ``pan-engine.exe`` is never started.
"""

from __future__ import annotations

import json
import os
import shutil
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
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import __main__ as main_module  # noqa: E402
from link_downloader import history_page as history_page_module  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import pan_page as pan_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader.history import HistoryStorageError  # noqa: E402
from link_downloader.history_bridge import reopen_url_for  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadIntegratedTest")


def _scratch():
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


# The canonical mixed fixture from AB-SPEC, extended with one share that has a
# wrong access code and one unsupported video line.  Only the three valid
# sources must be recorded; the invalid line, the wrong code and the
# unsupported video must not stop the later quark line.
MIXED_TEXT = "\n".join([
    "https://www.bilibili.com/video/BV1Fixture/?p=2",
    "百度网盘：https://pan.baidu.com/s/1Fixture?pwd=Ab12，提取码：Ab12",
    "https://pan.baidu.com/s/1Fixture",
    "这一行没有链接",
    "百度网盘：https://pan.baidu.com/s/1Wrong 提取码：Zz99",
    "https://video.example.test/unsupported",
    "夸克网盘：https://pan.quark.cn/s/fixture",
    "提取码: Qk34",
])

BAIDU_SHARE_ENTRIES = [{"id": "folder-1", "name": "合集", "isDir": True, "size": -1}]
BAIDU_FOLDER_ENTRIES = [
    {"id": "b-1", "name": "第一集.mp4", "isDir": False, "size": 11},
    {"id": "b-2", "name": "第二集.mp4", "isDir": False, "size": 12},
]
QUARK_SHARE_ENTRIES = [{"id": "q-1", "name": "单集.mkv", "isDir": False, "size": 13}]


class FakeVideoJob(QObject):
    """Synthetic inspect/download process with explicit progress and outcome."""

    progress = Signal(str, object)
    completed = Signal(dict)

    title = "Fixture Video"
    heights = [1080, 720]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.starts = []
        self.cancels = 0
        self.emit_cancelled_on_cancel = False
        FakeVideoJob.instances.append(self)

    @classmethod
    def reset(cls):
        cls.instances = []
        cls.title = "Fixture Video"
        cls.heights = [1080, 720]

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append(
            {"operation": operation, "url": url, "directory": directory, "height": height}
        )
        self.active = True
        if operation == "inspect":
            QTimer.singleShot(0, self, lambda: self._inspected(url))
        else:
            QTimer.singleShot(0, self, lambda: self._downloaded(url, directory))

    def _inspected(self, url):
        self.active = False
        if "unsupported" in url:
            self.completed.emit({"kind": "error", "text": "暂不支持这个链接。"})
            return
        self.completed.emit(
            {"kind": "result", "title": self.title, "heights": list(self.heights)}
        )

    def _downloaded(self, url, directory):
        self.active = False
        name = Path(urlsplit(url).path).name or "video"
        if not Path(name).suffix:
            name += ".mp4"
        path = Path(directory) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video-fixture")
        self.progress.emit("正在合并…", 100)
        self.completed.emit({"kind": "result", "path": str(path)})

    def cancel(self):
        self.cancels += 1
        self.active = False
        if self.emit_cancelled_on_cancel:
            self.completed.emit({"kind": "cancelled"})


class FakePanEngine(QObject):
    """In-process stand-in for pan-engine, driven by the same request/event API."""

    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    EXPECTED_PASSWORD = {"baidu": "Ab12", "quark": "Qk34"}
    ACCOUNTS = [
        {"provider": "baidu", "loggedIn": True, "nickname": "fixture"},
        {"provider": "quark", "loggedIn": True, "nickname": "fixture"},
    ]

    def __init__(self, data_dir, *, unavailable=False):
        super().__init__()
        self.data_dir = Path(data_dir)
        self.online = False
        self.closing = False
        self.running = False
        self.unavailable = unavailable
        self.start_attempts = 0
        self.calls = []
        self.list_tasks = []
        self.sessions = {}
        self.defer_add = False
        self.pending_add = None
        self._session_number = 0

    def start(self):
        self.start_attempts += 1
        if self.unavailable or self.closing:
            return

    def shutdown(self):
        self.closing = True
        self.online = False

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

    def handle(self, method, params):
        if method == "accounts":
            return [dict(account) for account in self.ACCOUNTS], ""
        if method == "pendingCaptchas":
            return [], ""
        if method == "refreshAccount":
            provider = params.get("provider")
            return {"provider": provider, "loggedIn": True, "nickname": "fixture"}, ""
        if method == "detect":
            host = urlsplit(params.get("text", "")).hostname or ""
            if host == "pan.baidu.com":
                return {"shares": [{"provider": "baidu"}]}, ""
            if host == "pan.quark.cn":
                return {"shares": [{"provider": "quark"}]}, ""
            return {"shares": []}, ""
        if method == "openShare":
            provider = (params.get("link") or {}).get("provider")
            expected = self.EXPECTED_PASSWORD.get(provider)
            password = params.get("pwd", "")
            if expected is not None and password != expected:
                return {"needPassword": True, "wrongPassword": bool(password)}, ""
            self._session_number += 1
            session = f"session-{provider}-{self._session_number}"
            self.sessions[session] = provider
            if provider == "baidu":
                entries = [dict(item) for item in BAIDU_SHARE_ENTRIES]
                title = "百度夹具分享"
            else:
                entries = [dict(item) for item in QUARK_SHARE_ENTRIES]
                title = "夸克夹具分享"
            return {"sessionId": session, "title": title, "entries": entries}, ""
        if method == "closeShare":
            self.sessions.pop(params.get("sessionId"), None)
            return True, ""
        if method == "listDir":
            if params.get("dirId") == "folder-1":
                return [dict(item) for item in BAIDU_FOLDER_ENTRIES], ""
            return [], ""
        if method == "addShareTasks":
            provider = self.sessions.get(params.get("sessionId"), "baidu")
            return {"added": self.tasks_for(provider, params.get("entries") or []),
                    "errors": []}, ""
        if method == "listTasks":
            return [dict(task) for task in self.list_tasks], ""
        if method in {"pause", "resume"}:
            return True, ""
        return None, ""

    @staticmethod
    def task_id(provider, entry):
        return f"{provider}-{entry['id']}"

    def tasks_for(self, provider, entries):
        return [
            {
                "id": self.task_id(provider, entry),
                "provider": provider,
                "name": entry.get("name", "fixture.bin"),
                "status": "queued",
                "size": entry.get("size", 0),
                "downloaded": 0,
            }
            for entry in entries
        ]

    def pending_tasks(self):
        if self.pending_add is None:
            return []
        _callback, params = self.pending_add
        provider = self.sessions.get(params.get("sessionId"), "baidu")
        return self.tasks_for(provider, params.get("entries") or [])

    def reply_add(self):
        callback, params = self.pending_add
        self.pending_add = None
        provider = self.sessions.get(params.get("sessionId"), "baidu")
        tasks = self.tasks_for(provider, params.get("entries") or [])
        callback({"added": tasks, "errors": []}, "")
        return tasks


class _FakeDesktop:
    opened = []

    @classmethod
    def openUrl(cls, url):
        cls.opened.append(url.toLocalFile())
        return True


class IntegratedWorkflowTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="integrated-workflow-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        FakeVideoJob.reset()
        _FakeDesktop.opened.clear()

    # -- harness ---------------------------------------------------------
    def make_window(self, *, engine=None, online=True):
        engine = engine or FakePanEngine(self.root / "pan")
        patches = [
            mock.patch.object(main_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(link_page_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(video_queue_module, "DownloadJob", FakeVideoJob),
            mock.patch.object(pan_page_module, "PanEngine", lambda *_args, **_kwargs: engine),
        ]
        for patcher in patches:
            patcher.start()
        try:
            window = main_module.VideoWindow()
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        self.addCleanup(self.close_window, window)
        if online:
            engine.online = True
            engine.ready.emit()
        return window, engine

    def close_window(self, window):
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

    # -- UI helpers ------------------------------------------------------
    def parse(self, window, text):
        page = window.link_page
        page.text.setPlainText(text)
        page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not page.parsing and not page.job.active),
            f"parse did not finish: {self.statuses(window)}",
        )
        return page.entries

    @staticmethod
    def statuses(window):
        return [entry["status"] for entry in window.link_page.entries]

    def select_entry(self, window, index):
        page = window.link_page
        entry = page.entries[index]
        page.items.setCurrentItem(entry["row"])
        page.show_detail(entry)
        return entry

    def add_video(self, window, index):
        page = window.link_page
        entry = self.select_entry(window, index)
        self.assertEqual(entry["status"], "ready", entry["message"])
        page.directory.setText(str(self.downloads))
        page.quality.setCurrentIndex(2)  # 720p is the second listed height
        self.assertTrue(page.add_button.isEnabled())
        page.add_button.click()
        self.assertEqual(entry["status"], "queued")
        task = next(task for task in window.video_queue.tasks.values()
                    if task["url"] == entry["candidate"].url)
        self.assertTrue(
            wait_until(lambda: window.video_queue.tasks[task["id"]]["status"] == "completed"),
            window.video_queue.tasks[task["id"]],
        )
        return window.video_queue.tasks[task["id"]]

    def hand_to_pan(self, window, index):
        entry = self.select_entry(window, index)
        self.assertTrue(entry["candidate"].source != "video")
        window.link_page.pan_button.click()
        self.assertIs(window.tabs.currentWidget(), window.pan)
        return entry

    def open_folder(self, window):
        pan = window.pan
        self.assertEqual(len(pan.folders), 1)
        self.assertTrue(pan.open_folder_button.isEnabled())
        pan.open_folder_button.click()
        self.assertEqual(len(pan.folders), 2, pan.notice.text())
        return pan.files.topLevelItemCount()

    def select_all_files(self, window):
        pan = window.pan
        for index in range(pan.files.topLevelItemCount()):
            pan.files.topLevelItem(index).setSelected(True)
        self.assertTrue(pan.download_button.isEnabled())

    def download_pan_selection(self, window):
        pan = window.pan
        pan.directory.setText(str(self.downloads))
        self.assertTrue(pan.download_button.isEnabled())
        pan.download_button.click()

    def pan_record(self, window, source):
        entries = [entry for entry in window.history.search(source=source)]
        self.assertEqual(len(entries), 1, [entry.source for entry in entries])
        return entries[0]

    def write_download(self, name, data=b"fixture"):
        path = self.downloads / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    # -- 1. mixed entry -> selection -> unified queue -> files -----------
    def test_mixed_entry_routes_three_sources_and_keeps_later_items(self):
        window, engine = self.make_window()
        entries = self.parse(window, MIXED_TEXT)

        self.assertEqual(
            self.statuses(window),
            ["ready", "ready", "issue", "failed", "failed", "ready"],
        )
        self.assertEqual(entries[2]["issue"].code, "no_url")
        self.assertIn("提取码不正确", entries[3]["message"])
        self.assertEqual(entries[4]["message"], "暂不支持这个链接。")
        self.assertIn("提取码", entries[3]["row"].text(3))
        self.assertTrue(entries[5]["title"])

        # Only successful parses reach history; neither passwords nor the
        # signed/password query appears in the database bytes.
        records = window.history.search()
        self.assertEqual({record.source for record in records}, {"video", "baidu", "quark"})
        self.assertEqual(
            next(r for r in records if r.source == "baidu").reopen_url,
            "https://pan.baidu.com/s/1Fixture",
        )
        raw = (self.root / "history.sqlite3").read_bytes()
        for secret in (b"Ab12", b"Qk34", b"Zz99"):
            self.assertNotIn(secret, raw)

        # Video: choose quality + directory through the entry page, complete
        # at the path reported by the synthetic worker.
        video_task = self.add_video(window, 0)
        video_path = Path(video_task["filePath"])
        self.assertEqual(video_path.parent, self.downloads)
        self.assertTrue(video_path.is_file())
        self.assertEqual(video_task["height"], 720)
        video_record = self.pan_record(window, "video")
        self.assertEqual([file.path for file in video_record.files], [video_path])
        self.assertIn(("video", video_task["id"]), window.queue.rows)

        # Baidu folder: hand off from the entry, expand the folder, select the
        # two files, and hold the addShareTasks reply to exercise an early
        # completion event plus a conflicting path before binding.
        self.hand_to_pan(window, 1)
        self.assertEqual(window.pan.provider, "baidu")
        self.assertEqual(window.pan.password.text(), "Ab12")
        self.assertEqual(self.open_folder(window), 2)
        self.select_all_files(window)
        engine.defer_add = True
        self.download_pan_selection(window)
        self.assertIsNotNone(engine.pending_add)
        pending = engine.pending_tasks()
        self.assertEqual([task["id"] for task in pending], ["baidu-b-1", "baidu-b-2"])

        first_path = self.write_download("第一集.mp4")
        conflict_path = self.write_download("第一集-冲突.mp4")
        completed_first = {
            "id": "baidu-b-1", "provider": "baidu", "name": "第一集.mp4",
            "status": "completed", "filePath": str(first_path),
        }
        completed_conflict = dict(completed_first, filePath=str(conflict_path))
        engine.event.emit("tasks", {"updated": [completed_first]})
        engine.event.emit("tasks", {"updated": [completed_conflict]})
        self.assertEqual(self.pan_record(window, "baidu").files, ())
        self.assertIn(("pan", "baidu-b-1"), window.queue.rows)

        engine.defer_add = False
        engine.reply_add()
        self.assertEqual(window.pan.operation, "")
        self.assertIn(("pan", "baidu-b-2"), window.queue.rows)
        files = self.pan_record(window, "baidu").files
        self.assertEqual([file.path for file in files], [first_path],
                         "the first reported completion must win before binding")

        # Second folder file completes in the normal order; the record keeps
        # both files of the one share.
        second_path = self.write_download("第二集.mp4")
        engine.event.emit("tasks", {"updated": [{
            "id": "baidu-b-2", "provider": "baidu", "name": "第二集.mp4",
            "status": "completed", "filePath": str(second_path),
        }]})
        files = [file.path for file in self.pan_record(window, "baidu").files]
        self.assertEqual(set(files), {first_path, second_path})
        self.assertEqual(window.queue.rows[("pan", "baidu-b-2")][0]["status"], "completed")

        # Quark: same unified entry, its own single-file selection.
        self.hand_to_pan(window, 5)
        self.assertEqual(window.pan.provider, "quark")
        self.assertEqual(window.pan.password.text(), "Qk34")
        self.assertEqual(window.pan.files.topLevelItemCount(), 1)
        self.download_pan_selection(window)
        self.assertEqual(window.pan.operation, "")
        quark_path = self.write_download("单集.mkv")
        engine.event.emit("tasks", {"updated": [{
            "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
            "status": "completed", "filePath": str(quark_path),
        }]})
        quark_record = self.pan_record(window, "quark")
        self.assertEqual([file.path for file in quark_record.files], [quark_path])
        self.assertEqual(quark_record.reopen_url, "https://pan.quark.cn/s/fixture")

        # One row per task across the three sources.
        self.assertEqual(
            {row.text(1) for row in
             (window.queue.tasks.topLevelItem(i)
              for i in range(window.queue.tasks.topLevelItemCount()))},
            {"视频", "百度网盘", "夸克网盘"},
        )
        self.assertEqual(window.queue.tasks.topLevelItemCount(), 4)

        # Pushed replay and a listTasks snapshot must not duplicate records.
        engine.event.emit("tasks", {"updated": [completed_first, completed_conflict]})
        engine.list_tasks = [
            {"id": "baidu-b-1", "provider": "baidu", "name": "第一集.mp4",
             "status": "completed", "filePath": str(first_path)},
            {"id": "baidu-b-2", "provider": "baidu", "name": "第二集.mp4",
             "status": "completed", "filePath": str(second_path)},
            {"id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
             "status": "completed", "filePath": str(quark_path)},
        ]
        engine.ready.emit()
        self.assertEqual(len(self.pan_record(window, "baidu").files), 2)
        self.assertEqual(len(self.pan_record(window, "quark").files), 1)
        self.assertEqual(window.queue.tasks.topLevelItemCount(), 4)

    # -- 2. restart: persisted bindings backfill video and listTasks -----
    def test_restart_backfills_bound_completions_once(self):
        window, engine = self.make_window()
        self.parse(window, "\n".join([
            "https://www.bilibili.com/video/BV1Restart/?p=1",
            "夸克网盘：https://pan.quark.cn/s/restart",
            "提取码: Qk34",
        ]))
        with mock.patch.object(
            window.history.store, "record_completed",
            side_effect=HistoryStorageError("模拟历史写失败"),
        ):
            video_task = self.add_video(window, 0)
            self.hand_to_pan(window, 1)
            self.download_pan_selection(window)
            self.assertEqual(window.pan.operation, "")
            quark_path = self.write_download("单集.mkv")
            engine.event.emit("tasks", {"updated": [{
                "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
                "status": "completed", "filePath": str(quark_path),
            }]})
        video_path = Path(video_task["filePath"])
        self.assertTrue(video_path.is_file())

        # Binding and parse records persisted, completions deliberately not.
        self.assertEqual(self.pan_record(window, "video").files, ())
        self.assertEqual(self.pan_record(window, "quark").files, ())
        engine.list_tasks = [{
            "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
            "status": "completed", "filePath": str(quark_path),
        }]
        self.close_window(window)

        persisted = json.loads(
            (self.root / "video-tasks.json").read_text(encoding="utf-8")
        )["tasks"]
        self.assertEqual(
            {task["id"]: task["status"] for task in persisted},
            {video_task["id"]: "completed"},
        )

        # New process: VideoQueue reloads the completed video task and the
        # pan engine's listTasks snapshot; both bound completions backfill.
        restart_engine = FakePanEngine(self.root / "pan")
        restart_engine.list_tasks = [{
            "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
            "status": "completed", "filePath": str(quark_path),
        }]
        restarted, restart_engine = self.make_window(engine=restart_engine)
        self.assertEqual(
            [file.path for file in self.pan_record(restarted, "video").files],
            [video_path],
        )
        self.assertEqual(
            [file.path for file in self.pan_record(restarted, "quark").files],
            [quark_path],
        )
        self.assertIn(("pan", "quark-q-1"), restarted.queue.rows)

        # Replaying the same push and snapshot must not add files or rows.
        restarted.video_queue.changed.emit(restarted.video_queue.tasks[video_task["id"]])
        restart_engine.event.emit("tasks", {"updated": [{
            "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
            "status": "completed", "filePath": str(quark_path),
        }]})
        restart_engine.ready.emit()
        self.assertEqual(len(self.pan_record(restarted, "video").files), 1)
        self.assertEqual(len(self.pan_record(restarted, "quark").files), 1)
        self.assertEqual(restarted.queue.tasks.topLevelItemCount(), 2)

    # -- 3. history page: reopen a share, reopen a video, locate a file --
    def test_history_page_reopens_and_reports_moved_file(self):
        window, engine = self.make_window()
        self.parse(window, "\n".join([
            "https://www.bilibili.com/video/BV1History/?p=3",
            "夸克网盘：https://pan.quark.cn/s/history",
            "提取码: Qk34",
        ]))
        self.hand_to_pan(window, 1)
        self.download_pan_selection(window)
        path = self.write_download("单集.mkv")
        engine.event.emit("tasks", {"updated": [{
            "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
            "status": "completed", "filePath": str(path),
        }]})
        page = window.history_page
        page.refresh()
        self.assertEqual(len(page.entries), 2)

        # Reopen the share record through the history page callback.
        quark_row = self.history_row(page, "quark")
        page.items.setCurrentItem(quark_row)
        self.assertTrue(page.reopen_button.isEnabled())
        page.reopen_button.click()
        self.assertIs(window.tabs.currentWidget(), window.pan)
        self.assertEqual(window.pan.link.text(), "https://pan.quark.cn/s/history")
        self.assertEqual(window.pan.provider, "quark")
        # No access code is stored in history; reopening asks for it again
        # instead of silently opening the share.
        self.assertEqual(window.pan.session, "")
        self.assertIn("提取码", window.pan.notice.text())

        # Reopen the video record through the same callback path.
        page.refresh()
        video_row = self.history_row(page, "video")
        page.items.setCurrentItem(video_row)
        page.reopen_button.click()
        self.assertIs(window.tabs.currentWidget(), window.link_page)
        self.assertTrue(
            wait_until(lambda: not window.link_page.parsing
                       and not window.link_page.job.active)
        )
        self.assertEqual(
            window.link_page.text.toPlainText().strip(),
            "https://www.bilibili.com/video/BV1History/?p=3",
        )
        self.assertEqual(window.link_page.entries[0]["status"], "ready")

        # Locate the completed file, then move it and check the retained hint.
        page.refresh()
        quark_row = self.history_row(page, "quark")
        file_item = quark_row.child(0)
        self.assertEqual(file_item.text(3), "存在")
        page.items.setCurrentItem(file_item)
        with mock.patch.object(history_page_module, "QDesktopServices", _FakeDesktop):
            page.open_button.click()
        self.assertEqual([Path(item) for item in _FakeDesktop.opened], [path])

        moved = self.root / "moved" / path.name
        moved.parent.mkdir()
        shutil.move(str(path), str(moved))
        page.refresh()
        quark_row = self.history_row(page, "quark")
        file_item = quark_row.child(0)
        self.assertEqual(file_item.text(3), "文件已移动或删除")
        page.items.setCurrentItem(file_item)
        with mock.patch.object(history_page_module, "QDesktopServices", _FakeDesktop):
            page.open_button.click()
        self.assertIn("文件已移动或删除", page.notice.text())
        self.assertEqual([Path(item) for item in _FakeDesktop.opened], [path])
        retained = self.pan_record(window, "quark")
        self.assertEqual([file.path for file in retained.files], [path])

    @staticmethod
    def history_row(page, source):
        for index, entry in enumerate(page.entries):
            if entry.source == source:
                return page.items.topLevelItem(index)
        raise AssertionError(f"no history row for {source}")

    # -- 4. a stopped pan engine must not block a later video -----------
    def test_stopped_engine_marks_share_failed_and_parses_later_video(self):
        engine = FakePanEngine(self.root / "pan", unavailable=True)
        window, engine = self.make_window(engine=engine, online=False)
        self.parse(window, "\n".join([
            "https://pan.baidu.com/s/1Offline 提取码：Ab12",
            "https://www.bilibili.com/video/BV1After/",
        ]))
        self.assertEqual(self.statuses(window), ["failed", "ready"])
        self.assertIn("网盘引擎", window.link_page.entries[0]["message"])
        self.assertEqual(engine.start_attempts, 1)

        # The deferred video still goes through quality selection and queueing.
        task = self.add_video(window, 1)
        self.assertEqual(task["status"], "completed")
        self.assertEqual(len(self.pan_record(window, "video").files), 1)

    # -- 5. a signed share address must not be stored for reopen ---------
    def test_signed_pan_address_is_not_saved_but_parse_is_recorded(self):
        signed = "https://pan.baidu.com/s/1Signed?sign=abc123&expires=99"
        self.assertIsNone(reopen_url_for("baidu", signed))
        window, engine = self.make_window()
        self.parse(window, "\n".join([
            f"百度网盘：{signed} 提取码：Ab12",
            "夸克网盘：https://pan.quark.cn/s/plain",
            "提取码: Qk34",
        ]))
        self.assertEqual(self.statuses(window), ["ready", "ready"])
        baidu = self.pan_record(window, "baidu")
        self.assertIsNone(baidu.reopen_url)
        self.assertEqual(baidu.title, "百度夹具分享")
        self.assertEqual(self.pan_record(window, "quark").reopen_url,
                         "https://pan.quark.cn/s/plain")
        raw = (self.root / "history.sqlite3").read_bytes()
        self.assertNotIn(b"sign=abc123", raw)
        self.assertNotIn(b"Ab12", raw)

    # -- 6. history write failures leave the queue working ---------------
    def test_history_failure_is_reported_while_queue_continues(self):
        window, engine = self.make_window()
        with mock.patch.object(
            window.history.store, "record_parsed",
            side_effect=HistoryStorageError("模拟历史写失败"),
        ):
            self.parse(window, "\n".join([
                "https://www.bilibili.com/video/BV1Fail/",
                "夸克网盘：https://pan.quark.cn/s/fail",
                "提取码: Qk34",
            ]))
        self.assertIn("历史记录写入失败", window.queue.notice.text())
        self.assertTrue(window.queue.notice.isVisibleTo(window.queue))
        self.assertEqual(window.history.search(), ())

        # The video still queues and completes even though its parse was not
        # recorded (no binding, so no completion write is attempted).
        task = self.add_video(window, 0)
        self.assertEqual(task["status"], "completed")
        self.assertIn(("video", task["id"]), window.queue.rows)
        self.assertEqual(window.history.search(source="video"), ())

        # A failing bind on an accepted pan task keeps the row; the completion
        # then stays unbound instead of breaking the queue.
        self.hand_to_pan(window, 1)
        with mock.patch.object(
            window.history.store, "bind_task",
            side_effect=HistoryStorageError("模拟绑定失败"),
        ):
            self.download_pan_selection(window)
        self.assertIn("历史记录写入失败", window.queue.notice.text())
        self.assertIn(("pan", "quark-q-1"), window.queue.rows)
        path = self.write_download("单集.mkv")
        engine.event.emit("tasks", {"updated": [{
            "id": "quark-q-1", "provider": "quark", "name": "单集.mkv",
            "status": "completed", "filePath": str(path),
        }]})
        row = window.queue.rows[("pan", "quark-q-1")][1]
        self.assertEqual(window.queue.rows[("pan", "quark-q-1")][0]["status"], "completed")
        header = window.queue.tasks.headerItem()
        locations = [i for i in range(header.columnCount()) if header.text(i) == "保存位置"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(row.text(locations[0]), str(path))
        self.assertEqual(self.pan_record(window, "quark").files, ())


if __name__ == "__main__":
    unittest.main()
