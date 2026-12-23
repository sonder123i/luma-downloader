"""Regression tests for the two business-audit defects.

1. Batch resume must run the same stage reconciliation as single retry and
   must never delete a preserved staged product.
2. A pan batch is only sent after its pending receipt marker is durable.

All fixtures stay in isolated temporary directories; no real account,
network engine, clipboard or real download directory is touched.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QProcess, Signal
from PySide6.QtWidgets import QApplication

from link_downloader import queue_publish, stage_cleanup, video_queue
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.receipt_ledger import RECEIPT_FILE_NAME, share_identity
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue
from tests.test_next_ui_receipt_ledger import (
    MEGA_A,
    MEGA_B,
    _files,
    _rpc_factory,
    _Workbench,
)

BV = "https://www.bilibili.com/video/BV1xx411c7mD"


class _NoopWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []

    def start(self, operation, url, **kwargs):
        self.starts.append((operation, url, kwargs))

    def start_video(self, url, **kwargs):
        self.starts.append(("download", url, kwargs))

    def cancel(self):
        pass


class StageHoldBatchRecoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _queue(self, root: Path, *, with_controller: bool = False):
        data, out = root / "data", root / "downloads"
        data.mkdir(parents=True, exist_ok=True)
        out.mkdir(parents=True, exist_ok=True)
        queue = VideoQueue(data)
        queue.schedule = lambda: None
        self.addCleanup(self._close_queue, queue)
        ctrl = None
        if with_controller:
            store = SettingsStore(data / "settings.json")
            store.set("default_download_dir", str(out))
            store.set("video_download_dir", str(out))
            ctrl = RealStageController(
                data_dir=data, settings_store=store, video_queue=queue,
                start_engine=False, enable_preview_jobs=False,
            )
            self.addCleanup(ctrl.shutdown)
        return queue, out, ctrl

    @staticmethod
    def _close_queue(queue: VideoQueue) -> None:
        try:
            queue.shutdown()
        finally:
            try:
                queue.lock.unlock()
            except Exception:
                pass

    def _start_and_hold(self, queue: VideoQueue, out: Path, filename: str = "product.mp4"):
        task = queue.enqueue(url=BV, name="synthetic", directory=str(out), height=720)
        self.assertIsNotNone(task)
        tid = task["id"]
        with mock.patch.object(queue.worker.process, "start"):
            queue.start_next()
        stage, token = queue.worker.stage, queue.worker.stage_token
        product = stage / filename
        product.write_bytes(b"SYNTHETIC-VERIFIED-PRODUCT")
        queue.worker.finish(
            {"kind": "error", "text": video_queue.PUBLISH_RECORD_ERROR, "preserve_stage": True},
            tid,
        )
        saved = queue.tasks[tid]
        self.assertEqual(saved["status"], "paused")
        self.assertTrue(saved.get("stageHold"))
        self.assertEqual(saved["stage"], {"name": stage.name, "token": token})
        return tid, stage, token, product

    def _write_ready(self, tid: str, stage: Path, token: str, product: Path) -> None:
        ready = {
            "taskId": tid,
            "stageToken": token,
            "filename": product.name,
            "candidate": "published.mp4",
            "identity": queue_publish.file_identity(product),
        }
        stage_cleanup.write_ready(stage, ready)

    def test_batch_resume_keeps_held_stage_and_never_starts_download(self) -> None:
        root = Path(self._tempdir())
        queue, out, ctrl = self._queue(root, with_controller=True)
        user_file = out / "existing-user-file.mp4"
        user_file.write_bytes(b"EXISTING-USER-FILE")
        tid, stage, _token, product = self._start_and_hold(queue, out)
        ctrl._rebuild_queue_model()
        self.assertNotIn(tid, [row["taskId"] for row in ctrl._queue_model.batch_rows("resume")])

        with mock.patch.object(queue.worker.process, "start") as start:
            ctrl.queueBatch("resume")
            self.assertEqual(start.call_count, 0)
            self.assertEqual(queue.tasks[tid]["status"], "paused")
            self.assertTrue(product.exists())
            self.assertEqual(product.read_bytes(), b"SYNTHETIC-VERIFIED-PRODUCT")
            self.assertEqual(user_file.read_bytes(), b"EXISTING-USER-FILE")

        # Direct execution-layer batch call must obey the same decision.
        with mock.patch.object(queue.worker.process, "start") as start:
            queue.batch_waiting([tid], resume=True)
            queue.start_next()
            self.assertEqual(start.call_count, 0)
        self.assertEqual(queue.tasks[tid]["status"], "paused")
        self.assertTrue(stage.is_dir())
        self.assertEqual(product.read_bytes(), b"SYNTHETIC-VERIFIED-PRODUCT")
        self.assertNotIn("cleanup", queue.tasks[tid])
        self.assertIn("stage", queue.tasks[tid])
        self.assertEqual(user_file.read_bytes(), b"EXISTING-USER-FILE")

    def test_forced_queued_hold_cannot_start_a_new_attempt(self) -> None:
        root = Path(self._tempdir())
        queue, out, _ctrl = self._queue(root)
        tid, _stage, _token, product = self._start_and_hold(queue, out)
        # Defense in depth: even a queued record carrying a hold must not reuse
        # the protected stage for a new worker.
        self.assertTrue(queue.commit_task(dict(queue.tasks[tid], status="queued", phase="")))
        with mock.patch.object(queue.worker.process, "start") as start:
            queue.start_next()
            self.assertEqual(start.call_count, 0)
        self.assertEqual(queue.tasks[tid]["status"], "paused")
        self.assertTrue(product.exists())
        self.assertEqual(product.read_bytes(), b"SYNTHETIC-VERIFIED-PRODUCT")

    def test_batch_resume_with_ready_record_publishes_without_redownload(self) -> None:
        root = Path(self._tempdir())
        queue, out, _ctrl = self._queue(root)
        tid, stage, token, product = self._start_and_hold(queue, out)
        self._write_ready(tid, stage, token, product)
        with mock.patch.object(queue.worker.process, "start") as start:
            queue.batch_waiting([tid], resume=True)
            queue.start_next()
            self.assertEqual(start.call_count, 0)
        done = queue.tasks[tid]
        self.assertEqual(done["status"], "completed")
        self.assertEqual((out / "published.mp4").read_bytes(), b"SYNTHETIC-VERIFIED-PRODUCT")
        self.assertFalse(stage.exists())

    def test_batch_resume_with_pending_publish_record_finishes_only(self) -> None:
        root = Path(self._tempdir())
        queue, out, _ctrl = self._queue(root)
        tid, stage, _token, product = self._start_and_hold(queue, out)
        record = queue_publish.build_record(tid, {
            "name": "published.mp4",
            "stage": str(stage),
            "stageToken": queue.tasks[tid]["stage"]["token"],
            "source": product.name,
            "identity": queue_publish.file_identity(product),
        })
        self.assertTrue(queue.commit_task(dict(queue.tasks[tid], pendingPublish=record)))
        with mock.patch.object(queue.worker.process, "start") as start:
            queue.batch_waiting([tid], resume=True)
            queue.start_next()
            self.assertEqual(start.call_count, 0)
        done = queue.tasks[tid]
        self.assertEqual(done["status"], "completed")
        self.assertEqual((out / "published.mp4").read_bytes(), b"SYNTHETIC-VERIFIED-PRODUCT")
        self.assertNotIn("pendingPublish", done)
        self.assertFalse(stage.exists())

    def test_batch_resume_with_pending_completion_commits_without_redownload(self) -> None:
        root = Path(self._tempdir())
        queue, out, _ctrl = self._queue(root)
        tid, _stage, _token, _product = self._start_and_hold(queue, out)
        published = out / "published.mp4"
        published.write_bytes(b"SYNTHETIC-PUBLISHED-PRODUCT")
        saved = queue.tasks[tid]
        completed = dict(saved, status="completed", percent=100, phase="", filePath=str(published))
        completed.pop("pendingPublish", None)
        completed.pop("stage", None)
        completed.pop("stageHold", None)
        completed.pop("error", None)
        queue.pending_completion[tid] = completed
        with mock.patch.object(queue.worker.process, "start") as start:
            queue.batch_waiting([tid], resume=True)
            queue.start_next()
            self.assertEqual(start.call_count, 0)
        self.assertEqual(queue.tasks[tid]["status"], "completed")
        self.assertEqual(queue.tasks[tid]["filePath"], str(published))
        self.assertEqual(published.read_bytes(), b"SYNTHETIC-PUBLISHED-PRODUCT")

    def test_ordinary_paused_task_still_resumes_in_batch(self) -> None:
        root = Path(self._tempdir())
        data, out = root / "data", root / "downloads"
        data.mkdir(parents=True, exist_ok=True)
        out.mkdir(parents=True, exist_ok=True)
        worker = _NoopWorker()
        queue = VideoQueue(data, worker=worker)
        queue.schedule = lambda: None
        self.addCleanup(self._close_queue, queue)
        task = queue.enqueue(url=BV, name="ordinary", directory=str(out), height=720)
        self.assertIsNotNone(task)
        tid = task["id"]
        queue.pause(tid)
        self.assertEqual(queue.tasks[tid]["status"], "paused")
        self.assertNotIn("stage", queue.tasks[tid])
        self.assertEqual(queue.batch_waiting([tid], resume=True), {tid})
        self.assertEqual(queue.tasks[tid]["status"], "queued")
        queue.start_next()
        self.assertEqual(queue.tasks[tid]["status"], "running")
        self.assertEqual(len(worker.starts), 1)
        self.assertEqual(worker.starts[0][0], "download")

    def _tempdir(self) -> str:
        holder = tempfile.TemporaryDirectory(prefix="business-audit-")
        self.addCleanup(holder.cleanup)
        return holder.name


class ReceiptLedgerDurablePendingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _tmp(self) -> Path:
        holder = tempfile.TemporaryDirectory(prefix="business-ledger-")
        self.addCleanup(holder.cleanup)
        return Path(holder.name)

    def test_atomic_write_failure_blocks_send_and_preserves_selection(self) -> None:
        wb = _Workbench(self._tmp())
        files = {MEGA_A: _files("A", 1)}
        pending: list = []
        ctrl, _eng = wb.controller(_rpc_factory(files, pending))
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            with mock.patch("link_downloader.next_ui.receipt_ledger.os.replace",
                            side_effect=PermissionError("synthetic ledger write denial")):
                ctrl.panDownloadSelected()
            model = ctrl.panBrowserModel
            self.assertEqual(pending, [])
            self.assertFalse(wb.ledger_path.exists())
            self.assertEqual(model.pending_entries(), set())
            self.assertEqual(model.unknown_entries(), set())
            self.assertEqual(model.selectedCount, 1)
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertTrue(rows["A0"]["checked"])
            self.assertTrue(rows["A0"]["selectable"])
            self.assertEqual(rows["A0"]["lockState"], "none")
            self.assertEqual(model.operation, "idle")
            self.assertTrue(model.receiptWarning)
            self.assertTrue(any("账本写入失败" in text and level == "warning"
                                for text, level in toasts), toasts)
        finally:
            ctrl.shutdown()

        # Restart: the never-sent entry is not locked as an unknown receipt.
        pending2: list = []
        ctrl2, _eng2 = wb.controller(_rpc_factory(files, pending2))
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            model2 = ctrl2.panBrowserModel
            self.assertEqual(model2.restored_unknown(), {})
            self.assertEqual(model2.pending_entries(), set())
            rows = {r["entryId"]: r for r in model2._all_rows if r.get("rowType") == "file"}
            self.assertEqual(rows["A0"]["lockState"], "none")
            self.assertTrue(rows["A0"]["selectable"])
        finally:
            ctrl2.shutdown()

    def test_write_recovery_allows_one_manual_submit_and_ledger_has_pending(self) -> None:
        wb = _Workbench(self._tmp())
        files = {MEGA_A: _files("A", 1)}
        pending: list = []
        ctrl, _eng = wb.controller(_rpc_factory(files, pending))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            with mock.patch("link_downloader.next_ui.receipt_ledger.os.replace",
                            side_effect=PermissionError("synthetic ledger write denial")):
                ctrl.panDownloadSelected()
            self.assertEqual(pending, [])
            self.assertEqual(ctrl.panBrowserModel.selectedCount, 1)

            # The storage condition clears; the same selection can be retried
            # manually and is persisted as pending before the request leaves.
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            digest = share_identity(f"mega|{MEGA_A}")[0]
            persisted = wb.read_ledger()["shares"][digest]["entries"]
            self.assertEqual({k: v["state"] for k, v in persisted.items()}, {"A0": "pending"})
            self.assertEqual(ctrl.panBrowserModel.pending_entries(), {"A0"})
            self.assertEqual(ctrl.panBrowserModel.unknown_entries(), set())
            self.assertFalse(ctrl.panBrowserModel.receiptWarning)
        finally:
            ctrl.shutdown()

    def test_normal_path_persists_pending_before_request_and_restores_unknown(self) -> None:
        wb = _Workbench(self._tmp())
        files = {MEGA_A: _files("A", 1)}
        pending: list = []
        observed: list[dict] = []
        base_rpc = _rpc_factory(files, pending)

        def rpc(method, params, cb):
            if method == "addShareTasks":
                # At the instant the engine receives the request the pending
                # marker must already be durable on disk.
                raw = wb.ledger_path.read_text(encoding="utf-8")
                digest = share_identity(f"mega|{MEGA_A}")[0]
                observed.append(json.loads(raw)["shares"][digest]["entries"])
            return base_rpc(method, params, cb)

        ctrl, _eng = wb.controller(rpc)
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            self.assertEqual({k: v["state"] for k, v in observed[0].items()}, {"A0": "pending"})
        finally:
            ctrl.shutdown()

        pending2: list = []
        ctrl2, _eng2 = wb.controller(_rpc_factory(files, pending2))
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            model = ctrl2.panBrowserModel
            self.assertEqual(model.restored_unknown(), {"A0": "pending"})
            self.assertEqual(model.unknown_entries(), {"A0"})
            ctrl2.panSelectAllVisible(True)
            ctrl2.panDownloadSelected()
            self.assertEqual(pending2, [])
        finally:
            ctrl2.shutdown()

    def test_midbatch_ledger_failure_stops_only_unsent_chunks(self) -> None:
        wb = _Workbench(self._tmp())
        files = {MEGA_A: _files("A", 55)}
        requests: list[dict] = []
        real_replace = os.replace

        def rpc(method, params, cb):
            if method == "detect":
                from tests import pan_detect_sim
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-A", "title": "S", "entries": files[MEGA_A]}, "")
                return 1
            if method == "addShareTasks":
                requests.append(dict(params))
                first = requests[0]
                cb({"added": [{"id": f"task-{i}", "name": e["name"]}
                              for i, e in enumerate(first["entries"])], "errors": []}, "")
                return 2
            cb({}, "")
            return 3

        def fail_second_chunk_write(src, dst):
            payload = Path(src).read_text(encoding="utf-8")
            if '"A50"' in payload:
                raise PermissionError("synthetic ledger write denial")
            return real_replace(src, dst)

        ctrl, _eng = wb.controller(rpc)
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            with mock.patch("link_downloader.next_ui.receipt_ledger.os.replace",
                            side_effect=fail_second_chunk_write):
                ctrl.panDownloadSelected()
            model = ctrl.panBrowserModel
            self.assertEqual(len(requests), 1)
            self.assertIsNotNone(requests[0].get("saveDir"))
            self.assertEqual(len(requests[0]["entries"]), 50)
            self.assertEqual(ctrl._pan_submit_done, 50)
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            confirmed = [e for e, r in rows.items() if r["locked"]]
            unsent = [e for e, r in rows.items() if r["checked"] and r["selectable"]]
            self.assertEqual(len(confirmed), 50)
            self.assertEqual(sorted(unsent), [f"A{i}" for i in range(50, 55)])
            self.assertEqual(model.pending_entries(), set())
            self.assertEqual(model.unknown_entries(), set())
            self.assertEqual(model.operation, "idle")
            digest = share_identity(f"mega|{MEGA_A}")[0]
            ledger = json.loads(wb.ledger_path.read_text(encoding="utf-8"))
            # Confirmed entries were cleared; the failed pending write left no
            # record for the never-sent chunk.
            self.assertEqual(ledger["shares"].get(digest), None)
        finally:
            ctrl.shutdown()

        # After restart only the confirmed 50 are locked submitted; the 5
        # never-sent rows are clean and selectable.
        pending2: list = []
        ctrl2, _eng2 = wb.controller(_rpc_factory(files, pending2))
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            model2 = ctrl2.panBrowserModel
            self.assertEqual(model2.restored_unknown(), {})
            rows = {r["entryId"]: r for r in model2._all_rows if r.get("rowType") == "file"}
            for i in range(50, 55):
                self.assertEqual(rows[f"A{i}"]["lockState"], "none")
                self.assertTrue(rows[f"A{i}"]["selectable"])
        finally:
            ctrl2.shutdown()

    def test_ledger_failure_keeps_other_share_unknown_protection(self) -> None:
        wb = _Workbench(self._tmp())
        files = {MEGA_A: _files("A", 1), MEGA_B: _files("B", 1)}
        pending_b: list = []
        ctrl_b, eng_b = wb.controller(_rpc_factory(files, pending_b))
        try:
            ctrl_b.panLoadShare("mega", MEGA_B, "", False)
            ctrl_b.panSelectAllVisible(True)
            ctrl_b.panDownloadSelected()
            self.assertEqual(len(pending_b), 1)
            eng_b.online = False
            pending_b[0][1](None, "网盘引擎已退出，可以重新连接。")
            eng_b.online = True
        finally:
            ctrl_b.shutdown()
        digest_b = share_identity(f"mega|{MEGA_B}")[0]
        before_b = wb.read_ledger()["shares"][digest_b]

        pending_a: list = []
        ctrl_a, _eng_a = wb.controller(_rpc_factory(files, pending_a))
        try:
            ctrl_a.panLoadShare("mega", MEGA_A, "", False)
            ctrl_a.panSelectAllVisible(True)
            with mock.patch("link_downloader.next_ui.receipt_ledger.os.replace",
                            side_effect=PermissionError("synthetic ledger write denial")):
                ctrl_a.panDownloadSelected()
            self.assertEqual(pending_a, [])
            after = wb.read_ledger()["shares"]
            self.assertEqual(after[digest_b], before_b)
            self.assertNotIn(share_identity(f"mega|{MEGA_A}")[0], after)
        finally:
            ctrl_a.shutdown()


if __name__ == "__main__":
    unittest.main()
