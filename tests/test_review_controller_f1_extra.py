"""F1 additional regressions: partial receipts, chunks, stale replies and failure isolation."""

from __future__ import annotations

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
from link_downloader.history import HistoryStorageError
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

MEGA_A = "https://mega.nz/folder/f1extraa"
MEGA_B = "https://mega.nz/folder/f1extrab"


class _NoopWorker(QObject):
    def start(self, task, on_progress, on_done):
        pass

    def cancel(self):
        pass


class _StubEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self, rpc):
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
        if callback is not None:
            return self._rpc(method, p, callback)
        return len(self.calls)


class _Workbench:
    def __init__(self, root: Path) -> None:
        self.data_dir = root / "appdata"
        self.dl_dir = root / "downloads"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dl_dir.mkdir(parents=True, exist_ok=True)

    def controller(self, rpc):
        store = SettingsStore(self.data_dir / "settings.json")
        store.set("default_download_dir", str(self.dl_dir))
        store.set("video_download_dir", str(self.dl_dir))
        worker = _NoopWorker()
        vq = VideoQueue(self.data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(self.data_dir / "history.sqlite3")
        eng = _StubEngine(rpc)
        ctrl = RealStageController(
            data_dir=self.data_dir, settings_store=store, video_queue=vq,
            history_bridge=hb, pan_engine_obj=eng, start_engine=False,
        )
        return ctrl, eng, vq, hb


def _files(count: int, prefix: str = "f"):
    return [{"id": f"{prefix}{i}", "name": f"{prefix}{i}.bin", "isDir": False, "size": 10} for i in range(count)]


class TestF1Extra(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _tmp(self):
        holder = tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp" / "review-controller"))
        self.addCleanup(holder.cleanup)
        return Path(holder.name)

    def _open(self, ctrl, url, files, session):
        opened: list = []
        original_request = ctrl._engine.request

        def capture(method, params=None, callback=None):
            if method == "detect":
                callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare" and callback is not None:
                opened.append(callback)
            return original_request(method, params, callback)

        ctrl._engine.request = capture
        try:
            ctrl.panLoadShare("mega", url, "", False)
        finally:
            ctrl._engine.request = original_request
        self.assertTrue(opened)
        opened[0]({"sessionId": session, "title": "F1", "entries": files}, "")
        ctrl.panSelectAllVisible(True)

    def test_partial_receipt_binds_confirmed_task_but_keeps_unknown_guard(self) -> None:
        files = _files(3)
        callbacks: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-partial", "title": "F1", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                callbacks.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        path = wb.dl_dir / "f0.bin"
        path.write_bytes(b"fixture")
        try:
            self._open(ctrl, MEGA_A, files, "sid-partial")
            ctrl.panDownloadSelected()
            self.assertEqual(len(callbacks), 1)
            # One accepted task, two errors: only the accepted task id is bound.
            callbacks[0]({"added": [{"id": "mega:task-ok", "name": "f0.bin"}],
                          "errors": ["f1.bin：空间不足", "f2.bin：网络错误"]}, "")
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 3)
            self.assertTrue(all(not row["selectable"]
                                for row in ctrl.panBrowserModel._all_rows if row.get("rowType") == "file"))
            eng.engine_event.emit("tasks", {"updated": [{
                "id": "mega:task-ok", "provider": "mega", "status": "completed",
                "filePath": str(path), "name": "f0.bin",
            }]})
            entries = hb.search("", source="mega")
            self.assertEqual(len(entries), 1)
            self.assertEqual(len(entries[0].files), 1)
            self.assertTrue(all(task_id != "mega:task-ok" for task_id in ("f0", "f1", "f2")))
        finally:
            ctrl.shutdown()

    def test_chunked_submit_and_duplicate_callback_bind_once(self) -> None:
        files = _files(55)
        callbacks: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-chunk", "title": "F1", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                callbacks.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        bound: list[tuple[str, str]] = []
        original_bind = hb.bind

        def spy_bind(hid, tid):
            bound.append((hid, tid))
            return original_bind(hid, tid)

        hb.bind = spy_bind
        try:
            self._open(ctrl, MEGA_A, files, "sid-chunk")
            ctrl.panDownloadSelected()
            self.assertEqual(len(callbacks), 1)
            first_entries = next(p for m, p in reversed(ctrl._engine.calls) if m == "addShareTasks")["entries"]
            first_tasks = [{"id": f"mega:task-{i}", "name": e["name"]} for i, e in enumerate(first_entries)]
            callbacks[0]({"added": first_tasks, "errors": []}, "")
            callbacks[0]({"added": first_tasks, "errors": []}, "")
            self.assertEqual(len(callbacks), 2)
            second_entries = next(p for m, p in reversed(ctrl._engine.calls) if m == "addShareTasks")["entries"]
            second_tasks = [{"id": f"mega:task-2-{i}", "name": e["name"]} for i, e in enumerate(second_entries)]
            callbacks[1]({"added": second_tasks, "errors": []}, "")
            callbacks[1]({"added": second_tasks, "errors": []}, "")
            self.assertEqual(len(bound), 55)
            self.assertEqual(len({tid for _hid, tid in bound}), 55)
            self.assertEqual(ctrl._pan_submit_done, 55)
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
        finally:
            ctrl.shutdown()

    def test_late_reply_after_switch_binds_only_original_history(self) -> None:
        callbacks: list = []
        opened: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                url = str(params["link"]["url"])
                opened.append(cb)
                session = "sid-a" if url == MEGA_A else "sid-b"
                files = _files(1, "a") if url == MEGA_A else _files(1, "b")
                cb({"sessionId": session, "title": "F1", "entries": files}, "")
                return len(opened)
            if method == "addShareTasks":
                callbacks.append(cb)
                return 100 + len(callbacks)
            cb({}, "")
            return 1

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        bound: list[tuple[str, str]] = []
        original_bind = hb.bind

        def spy_bind(hid, tid):
            bound.append((hid, tid))
            return original_bind(hid, tid)

        hb.bind = spy_bind
        path = wb.dl_dir / "a0.bin"
        path.write_bytes(b"fixture")
        try:
            opened_a: list = []
            original_request = ctrl._engine.request

            def capture_open(method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare" and callback is not None:
                    opened_a.append(callback)
                return original_request(method, params, callback)

            ctrl._engine.request = capture_open
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl._engine.request = original_request
            opened_a[0]({"sessionId": "sid-a", "title": "F1", "entries": _files(1, "a")}, "")
            ctrl.panSelectAllVisible(True)
            history_a = ctrl._pan_history_id
            ctrl.panDownloadSelected()
            self.assertEqual(len(callbacks), 1)
            ctrl.panCloseShare()
            ctrl.panLoadShare("mega", MEGA_B, "", False)
            history_b = ctrl._pan_history_id
            self.assertNotEqual(history_a, history_b)
            callbacks[0]({"added": [{"id": "mega:task-late", "name": "a0.bin"}], "errors": []}, "")
            # Late verified receipt is bound to the original history only.
            self.assertEqual(bound, [(history_a, "mega:task-late")])
            self.assertEqual(ctrl._pan_submit_done, 0)
            rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertEqual(set(rows), {"b0"})
            self.assertFalse(rows["b0"]["locked"])
            eng.engine_event.emit("tasks", {"updated": [{
                "id": "mega:task-late", "provider": "mega", "status": "completed",
                "filePath": str(path), "name": "a0.bin",
            }]})
            entries = hb.search("", source="mega")
            self.assertEqual(len(entries), 2)
            owner = next(e for e in entries if e.history_id == history_a)
            self.assertEqual(len(owner.files), 1)
        finally:
            ctrl.shutdown()

    def test_invalid_conflicted_and_failed_binding_never_fakes_history(self) -> None:
        files = _files(2)
        callbacks: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-invalid", "title": "F1", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                callbacks.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        bound: list[tuple[str, str]] = []
        original_bind = hb.bind

        def spy_bind(hid, tid):
            bound.append((hid, tid))
            return original_bind(hid, tid)

        hb.bind = spy_bind
        other_history = hb.record_parsed("mega", MEGA_B, "别的历史")
        try:
            self._open(ctrl, MEGA_A, files, "sid-invalid")
            history_id = ctrl._pan_history_id
            self.assertTrue(hb.bind(other_history, "mega:task-conflict"))
            ctrl.panDownloadSelected()
            callbacks[0]({
                "added": [
                    {"id": ""}, {"id": None}, {"name": "f0.bin"}, {"id": " "},
                    {"id": "mega:task-conflict"}, {"id": "mega:task-valid"},
                ],
                "errors": [],
            }, "")
            self.assertEqual(bound[-2:], [(history_id, "mega:task-conflict"),
                                          (history_id, "mega:task-valid")])
            # Invalid/duplicate ids cannot form a fully valid receipt for the
            # 2-entry chunk: rows stay protected, no guessed lock is applied.
            self.assertEqual(ctrl._pan_submit_done, 0)
            self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 2)
            self.assertTrue(all(not r["selectable"] for r in ctrl.panBrowserModel._all_rows
                                if r.get("rowType") == "file"))
            owner = hb.search("别的历史", source="mega")[0]
            self.assertEqual(owner.history_id, other_history)
            self.assertEqual(len(hb.search("", source="mega")), 2)

            # A storage failure in bind() must not convert engine success into
            # a failure or a resend.
            def fail_bind(hid, tid):
                bound.append((hid, tid))
                hb._fail(f"历史记录写入失败：history locked")
                return False

            hb.bind = fail_bind
            ctrl.panAcknowledgeUnknown()
            ctrl.panClearChecked()
            ctrl.panSelectAllVisible(True)
            callbacks.clear()
            # Re-open and re-submit with a fresh batch.
            reopened: list = []
            original_request = ctrl._engine.request

            def capture_reopen(method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare" and callback is not None:
                    reopened.append(callback)
                return original_request(method, params, callback)

            ctrl._engine.request = capture_reopen
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl._engine.request = original_request
            reopened[0]({"sessionId": "sid-invalid-2", "title": "F1", "entries": files}, "")
            ctrl.panAcknowledgeUnknown()
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(callbacks), 1)
            entries = next(p for m, p in reversed(ctrl._engine.calls) if m == "addShareTasks")["entries"]
            callbacks[0]({"added": [{"id": f"mega:task-writefail-{i}", "name": e["name"]}
                                    for i, e in enumerate(entries)], "errors": []}, "")
            self.assertEqual(ctrl._pan_submit_done, len(entries))
            self.assertEqual(len([p for m, p in ctrl._engine.calls if m == "addShareTasks"]), 2)
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
