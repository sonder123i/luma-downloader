"""Red evidence for F1: pan share history binding is missing.

These tests describe the expected end-to-end contract from REVIEW-FIXES.md F1.
They are intentionally left failing: F1 key logic belongs to the coordinator.
"""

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
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

MEGA_A = "https://mega.nz/folder/f1aaaaaa"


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


def _files(count: int):
    return [{"id": f"f{i}", "name": f"f{i}.bin", "isDir": False, "size": 10} for i in range(count)]


class TestF1Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _tmp(self):
        holder = tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp" / "review-controller"))
        self.addCleanup(holder.cleanup)
        return Path(holder.name)

    def _open_share(self, ctrl, eng, files, session="sid-f1"):
        ctrl.panLoadShare("mega", MEGA_A, "", False)
        method, params, cb = eng.calls[-1]
        self.assertEqual(method, "openShare")
        cb({"sessionId": session, "title": "F1", "entries": files}, "")
        ctrl.panSelectAllVisible(True)

    def test_receipt_then_completion_binds_history_file(self) -> None:
        adds: list = []
        files = _files(2)
        outcome = {"count": len(files)}

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-f1", "title": "F1", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                adds.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        path = wb.dl_dir / "f0.bin"
        path.write_bytes(b"fixture")
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(adds), 1)
            tasks = [{"id": f"mega:task-{i}", "name": e["name"], "provider": "mega"}
                     for i, e in enumerate(files)]
            adds[0]({"added": tasks, "errors": []}, "")
            eng.engine_event.emit("tasks", {"updated": [{
                "id": "mega:task-0", "provider": "mega", "status": "completed",
                "filePath": str(path), "name": "f0.bin",
            }]})
            entries = hb.search("", source="mega")
            self.assertEqual(len(entries), 1, "share parse should be in history")
            self.assertEqual(len(entries[0].files), 1,
                             "a valid receipt task id must be bound to the share history")
        finally:
            ctrl.shutdown()

    def test_completion_before_receipt_then_replay(self) -> None:
        adds: list = []
        files = _files(1)

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-f1", "title": "F1", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                adds.append(cb)
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        path = wb.dl_dir / "f0.bin"
        path.write_bytes(b"fixture")
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            eng.engine_event.emit("tasks", {"updated": [{
                "id": "mega:task-0", "provider": "mega", "status": "completed",
                "filePath": str(path), "name": "f0.bin",
            }]})
            adds[0]({"added": [{"id": "mega:task-0", "name": "f0.bin", "provider": "mega"}],
                     "errors": []}, "")
            entries = hb.search("", source="mega")
            self.assertEqual(len(entries), 1)
            self.assertEqual(len(entries[0].files), 1,
                             "completion arriving before the receipt must be backfilled once bound")
        finally:
            ctrl.shutdown()

    def test_restart_replay_after_receipt_is_idempotent(self) -> None:
        files = _files(1)

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-f1", "title": "F1", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                cb({"added": [{"id": "mega:task-0", "name": "f0.bin", "provider": "mega"}],
                    "errors": []}, "")
                return 2
            cb({}, "")
            return 3

        wb = _Workbench(self._tmp())
        ctrl, eng, vq, hb = wb.controller(rpc)
        path = wb.dl_dir / "f0.bin"
        path.write_bytes(b"fixture")
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
        finally:
            ctrl.shutdown()

        ctrl2, eng2, vq2, hb2 = wb.controller(rpc)
        try:
            eng2.online = True
            ctrl2._engine_online = True
            eng2.engine_event.emit("tasks", {"updated": [{
                "id": "mega:task-0", "provider": "mega", "status": "completed",
                "filePath": str(path), "name": "f0.bin",
            }]})
            entries = hb2.search("", source="mega")
            self.assertEqual(len(entries), 1)
            self.assertEqual(len(entries[0].files), 1,
                             "restart replay must recover the bound file exactly once")
        finally:
            ctrl2.shutdown()


if __name__ == "__main__":
    unittest.main()
