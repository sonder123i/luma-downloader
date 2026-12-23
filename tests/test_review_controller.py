"""Isolated offline regressions for review items B2, B1, D2, A5, A2, D3.

Every case uses a temporary data directory and a synthetic engine; no real
account, network, user data or packaging is touched.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parents[1]
import sys

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tests import pan_detect_sim  # test-only: real engine detect echo shape
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.receipt_ledger import RECEIPT_FILE_NAME
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

MEGA_A = "https://mega.nz/folder/reviewaa"
MEGA_B = "https://mega.nz/folder/reviewbb"
MEGA_C = "https://mega.nz/folder/reviewcc"
MARK = "SYNTHETIC_MARKER_7f3a"


class _NoopWorker(QObject):
    def start(self, task, on_progress, on_done):
        pass

    def cancel(self):
        pass


class _StubEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self, rpc=None):
        super().__init__()
        self.online = True
        self.closing = False
        self.calls: list[tuple[str, dict]] = []
        self._rpc = rpc

    def start(self):
        self.online = True
        self.ready.emit()

    def shutdown(self):
        self.online = False

    def cancel(self, request_id):
        pass

    def request(self, method, params=None, callback=None):
        p = dict(params or {})
        self.calls.append((method, p))
        if self._rpc is not None:
            if callback is not None:
                return self._rpc(method, p, callback)
            return len(self.calls)
        if callback is not None:
            callback({}, "")
        return len(self.calls)


class _Workbench:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.data_dir = root / "appdata"
        self.dl_dir = root / "downloads"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dl_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.data_dir / RECEIPT_FILE_NAME

    def controller(self, rpc=None):
        store = SettingsStore(self.data_dir / "settings.json")
        store.set("default_download_dir", str(self.dl_dir))
        store.set("video_download_dir", str(self.dl_dir))
        worker = _NoopWorker()
        vq = VideoQueue(self.data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(self.data_dir / "history.sqlite3")
        eng = _StubEngine(rpc)
        ctrl = RealStageController(
            data_dir=self.data_dir,
            settings_store=store,
            video_queue=vq,
            history_bridge=hb,
            pan_engine_obj=eng,
            start_engine=False,
        )
        return ctrl, eng, vq, hb


def _files(prefix: str, count: int):
    return [{"id": f"{prefix}{i}", "name": f"{prefix}{i}.bin", "isDir": False, "size": 10} for i in range(count)]


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _tmp(self):
        holder = tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp" / "review-controller"))
        self.addCleanup(holder.cleanup)
        return Path(holder.name)


class TestB2ClosePendingOpen(_Base):
    def test_close_while_opening_clears_busy_and_ignores_late_reply(self) -> None:
        opened: list[tuple[str, object]] = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                opened.append((str(params["link"]["url"]), cb))
                return len(opened)
            cb({}, "")
            return 0

        wb = _Workbench(self._tmp())
        ctrl, eng, _vq, _hb = wb.controller(rpc)
        busy_events: list[str] = []
        ctrl.busyOperationChanged.connect(lambda: busy_events.append(ctrl.busyOperation))
        try:
            self.assertTrue(ctrl.panLoadShare("mega", MEGA_A, "", False))
            self.assertEqual(ctrl.busyOperation, "opening")
            self.assertTrue(ctrl._pan_open_in_progress)
            # Closing while the open is still pending must leave no busy state.
            ctrl.panCloseShare()
            self.assertEqual(ctrl.busyOperation, "")
            self.assertFalse(ctrl._pan_open_in_progress)
            self.assertIn("", busy_events)
            # The late reply of the closed open must not reopen the share.
            opened[0][1]({"sessionId": "sid-A", "title": "A",
                          "entries": _files("A", 1)}, "")
            self.assertEqual(ctrl._private_pan_session, "")
            self.assertEqual(ctrl.panBrowserModel._all_rows, [])
            self.assertEqual(ctrl.busyOperation, "")

            # A new open after the close works and owns the busy state.
            self.assertTrue(ctrl.panLoadShare("mega", MEGA_B, "", False))
            self.assertEqual(ctrl.busyOperation, "opening")
            opened[1][1]({"sessionId": "sid-B", "title": "B",
                          "entries": _files("B", 1)}, "")
            self.assertEqual(ctrl.busyOperation, "")
            self.assertEqual(ctrl._private_pan_session, "sid-B")
            rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
            self.assertEqual(rows, ["B0"])
        finally:
            ctrl.shutdown()

    def test_stale_open_reply_cannot_end_a_newer_open_or_reopen(self) -> None:
        opened: list[tuple[str, object]] = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                opened.append((str(params["link"]["url"]), cb))
                return len(opened)
            cb({}, "")
            return 0

        wb = _Workbench(self._tmp())
        ctrl, eng, _vq, _hb = wb.controller(rpc)
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panCloseShare()
            ctrl.panLoadShare("mega", MEGA_B, "", False)
            self.assertEqual(ctrl.busyOperation, "opening")
            # Late A reply must not clear the busy state of B or bind rows.
            opened[0][1]({"sessionId": "sid-A", "title": "A", "entries": _files("A", 1)}, "")
            self.assertEqual(ctrl.busyOperation, "opening")
            self.assertEqual(ctrl._private_pan_session, "")
            opened[1][1]({"sessionId": "sid-B", "title": "B", "entries": _files("B", 1)}, "")
            self.assertEqual(ctrl.busyOperation, "")
            self.assertEqual(ctrl._private_pan_session, "sid-B")
            self.assertEqual(
                [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"],
                ["B0"],
            )
        finally:
            ctrl.shutdown()


class TestB1OfflineSubmitGuard(_Base):
    def _rpc_confirm(self, pending: list):
        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                url = str(params["link"]["url"])
                files = _files("A" if url == MEGA_A else "B", 2)
                cb({"sessionId": f"sid-{url[-1]}", "title": "S", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append((dict(params), cb))
                return 2
            cb({}, "")
            return 3
        return rpc

    def test_entry_guard_offline_and_closing_keeps_rows_retryable_without_receipt(self) -> None:
        pending: list = []
        wb = _Workbench(self._tmp())
        ctrl, eng, _vq, _hb = wb.controller(self._rpc_confirm(pending))
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            self.assertEqual(ctrl.panBrowserModel.selectedCount, 2)

            # Engine reported stopped/offline: nothing may be sent or marked unknown.
            ctrl._engine_online = False
            ctrl.panDownloadSelected()
            self.assertEqual(pending, [])
            self.assertFalse(wb.ledger_path.exists())
            rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertTrue(all(r["checked"] and r["selectable"] and r["lockState"] == "none" for r in rows.values()))
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)

            # Engine is closing (app shutdown): also refused before sending.
            ctrl._engine_online = True
            eng.closing = True
            ctrl.panDownloadSelected()
            self.assertEqual(pending, [])
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
            self.assertTrue(all(r["checked"] for r in rows.values()))

            # Back online: the same selection can be submitted and confirmed.
            eng.closing = False
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            entries, cb = pending.pop(0)
            cb({"added": [{"id": f"task-{i}", "name": e["name"]} for i, e in enumerate(entries["entries"])],
                "errors": []}, "")
            rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertTrue(all(r["locked"] for r in rows.values()))
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
        finally:
            ctrl.shutdown()

    def test_chunk_guard_after_disconnect_keeps_unsent_rows_retryable(self) -> None:
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-chunk", "title": "S", "entries": _files("C", 55)}, "")
                return 1
            if method == "addShareTasks":
                pending.append((dict(params), cb))
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, _vq, _hb = wb.controller(rpc)
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            self.assertEqual(len(pending[0][0]["entries"]), 50)
            first, first_cb = pending.pop(0)
            # The connection drops before the next batch is dispatched.
            ctrl._engine_online = False
            first_cb({"added": [{"id": f"task-{i}", "name": e["name"]} for i, e in enumerate(first["entries"])],
                      "errors": []}, "")
            # The first 50 were confirmed; the 5 never-sent rows stay retryable.
            self.assertEqual(len(pending), 0)
            self.assertEqual(ctrl._pan_submit_done, 50)
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
            ledger = json.loads(wb.ledger_path.read_text(encoding="utf-8")) if wb.ledger_path.exists() else {"shares": {}}
            self.assertEqual(ledger["shares"], {})
            rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            locked = [e for e, r in rows.items() if r["locked"]]
            retryable = [e for e, r in rows.items() if r["checked"] and r["selectable"]]
            self.assertEqual(len(locked), 50)
            self.assertEqual(len(retryable), 5)
            self.assertTrue(any("剩余 5 项未提交可重试" in text for text, _l in toasts), toasts)

            # Reconnect and retry only the 5 never-sent rows.
            ctrl._engine_online = True
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            second, second_cb = pending.pop(0)
            self.assertEqual(len(second["entries"]), 5)
            second_cb({"added": [{"id": f"task-b-{i}", "name": e["name"]} for i, e in enumerate(second["entries"])],
                       "errors": []}, "")
            self.assertEqual(ctrl._pan_submit_done, 5)
            rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertTrue(all(r["locked"] for r in rows.values()))
        finally:
            ctrl.shutdown()

    def test_sent_batch_disconnect_stays_locked_and_survives_restart(self) -> None:
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-D", "title": "S", "entries": _files("D", 2)}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, _vq, _hb = wb.controller(rpc)
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            # Disconnect after the batch was sent: the reply is lost.
            eng.online = False
            eng.closing = True
            ctrl._on_engine_stopped("网盘引擎已退出，可以重新连接。")
            pending[0](None, "网盘引擎已退出，可以重新连接。")
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 2)
            rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertTrue(all(r["lockState"] == "unknown" and not r["selectable"] for r in rows.values()))
        finally:
            ctrl.shutdown()

        # A new controller (restart) restores the unknown guard from disk.
        ctrl2, eng2, _vq2, _hb2 = wb.controller(rpc)
        try:
            eng2.online = True
            ctrl2._engine_online = True
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            rows = {r["entryId"]: r for r in ctrl2.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertTrue(all(r["lockState"] == "unknown" and not r["selectable"] for r in rows.values()))
            self.assertEqual(ctrl2.panBrowserModel.unknownRowCount, 2)
        finally:
            ctrl2.shutdown()


class TestD2ErrorSanitization(_Base):
    def test_controller_directory_errors_never_echo_engine_detail(self) -> None:
        listed: list[object] = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-nav", "title": "S", "entries": [
                    {"id": "d1", "name": "一", "isDir": True},
                    {"id": "d2", "name": "二", "isDir": True},
                ]}, "")
                return 1
            if method == "listDir":
                listed.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, _vq, _hb = wb.controller(rpc)
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            # Entering a directory: raw engine detail must not reach the toast.
            ctrl.panActivateRow("entry:d1")
            listed.pop(0)(None, f"open /tmp/{MARK}?token=abc failed")
            self.assertFalse(any(MARK in text or "token=abc" in text for text, _l in toasts), toasts)
            self.assertTrue(any("无法读取此文件夹" in text for text, _l in toasts), toasts)

            # Returning to an uncached directory uses the same safe fallback.
            ctrl._pan_crumb_entries.pop("", None)
            ctrl.panJumpBreadcrumb(0)
            listed.pop(0)(None, f"open /tmp/{MARK}?token=def failed")
            self.assertFalse(any(MARK in text or "token=def" in text for text, _l in toasts), toasts)

            # Known errors keep their actionable wording.
            toasts.clear()
            ctrl.panActivateRow("entry:d1")
            listed.pop(0)(None, "登录已失效，请重新登录")
            self.assertTrue(any("登录已过期" in text for text, _l in toasts), toasts)
            self.assertFalse(any(MARK in text for text, _l in toasts))

            # Storage errors are shown as the fixed storage message.
            toasts.clear()
            ctrl._on_engine_event("storageError", f"rename tasks.json.tmp tasks.json: {MARK}")
            self.assertTrue(toasts)
            self.assertFalse(any(MARK in text for text, _l in toasts), toasts)
            self.assertTrue(any("网盘数据目录无法保存" in text for text, _l in toasts), toasts)
            toasts.clear()
            ctrl._on_engine_event("storageError", f"{MARK} unknown storage detail")
            self.assertFalse(any(MARK in text for text, _l in toasts), toasts)
            self.assertTrue(any("网盘数据目录无法保存" in text or "写入失败" in text for text, _l in toasts), toasts)
        finally:
            ctrl.shutdown()

    def test_classic_pan_page_123_note_and_storage_error_are_sanitized(self) -> None:
        from link_downloader.pan_page import PanPage

        class PageEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False
                self.calls = []

            def request(self, method, params=None, callback=None):
                self.calls.append((method, dict(params or {})))
                if callback is not None:
                    callback({}, "")
                return len(self.calls)

            def cancel(self, request_id):
                pass

            def start(self):
                pass

            def shutdown(self):
                pass

        holder = self._tmp()
        engine = PageEngine()
        page = PanPage(str(holder), engine=engine)
        self.addCleanup(page.close)
        try:
            page.provider = "pan123"
            page.operation = "open"
            page.share_opened({
                "sessionId": "sid-123", "title": "分享", "needPassword": False,
                "entries": [{"id": "f1", "name": "a.bin", "isDir": False, "size": 1}],
                "downloadNote": f"{MARK} https://example.invalid/share?token=abc",
            }, "", page.generation)
            notice = page.notice.text()
            self.assertNotIn(MARK, notice)
            self.assertNotIn("token=abc", notice)
            self.assertIn("123 云盘提示", notice)
            self.assertTrue(page.session)

            # The known 123 login note keeps its actionable wording.
            page2_engine = PageEngine()
            page2 = PanPage(str(holder), engine=page2_engine)
            self.addCleanup(page2.close)
            page2.provider = "pan123"
            page2.operation = "open"
            page2.share_opened({
                "sessionId": "sid-123b", "title": "分享", "needPassword": False,
                "entries": [{"id": "f1", "name": "a.bin", "isDir": False, "size": 1}],
                "downloadNote": "123云盘需要登录后才能下载，请先扫码登录",
            }, "", page2.generation)
            self.assertIn("123云盘需要登录后才能下载", page2.notice.text())
            self.assertIn("扫码登录", page2.notice.text())

            # Storage errors keep the fixed storage message, not engine detail.
            page2.engine_event("storageError", f"rename tasks.json.tmp tasks.json: {MARK}")
            self.assertNotIn(MARK, page2.notice.text())
            self.assertIn("网盘数据目录无法保存", page2.notice.text())
            page2.engine_event("storageError", f"{MARK} raw detail")
            self.assertNotIn(MARK, page2.notice.text())
        finally:
            page.close()


if __name__ == "__main__":
    unittest.main()
