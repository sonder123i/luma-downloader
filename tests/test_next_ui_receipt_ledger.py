"""Receipt-ledger persistence regression tests for the next_ui pan workbench.

The unknown-receipt guard used to live only in memory, so closing the app made
an unresolved submission look untouched after a restart. These tests cover the
persistent ledger: restart restore, share isolation, partial acknowledgement,
close/reopen, corrupt/newer files, secret hygiene and pre-restart pending
records. Every test uses an isolated temporary data directory.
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
TMP_ROOT = ROOT_DIR / ".tmp"
import sys

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tests import pan_detect_sim  # test-only: real engine detect echo shape
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.receipt_ledger import (
    RECEIPT_FILE_NAME,
    SCHEMA_VERSION,
    ReceiptLedger,
    share_identity,
)
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

MEGA_A = "https://mega.nz/folder/aaaaaaaa"
MEGA_B = "https://mega.nz/folder/bbbbbbbb"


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
        return 0


class _Workbench:
    """Create controllers against one isolated temporary directory."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.data_dir = root / "appdata"
        self.dl_dir = root / "downloads"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dl_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.data_dir / RECEIPT_FILE_NAME

    def controller(self, rpc):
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
        return ctrl, eng

    def read_ledger(self) -> dict:
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))


def _rpc_factory(files_by_url, pending_adds=None, shares_state=None):
    """Build a stub RPC: openShare replies immediately, addShareTasks queues."""

    def rpc(method, params, cb):
        if method == "detect":
            cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
            return 1
        if method == "openShare":
            url = str(params.get("link", {}).get("url", ""))
            # detect/openShare carry the keyless locator; fixtures may key by
            # an address with a fragment key, so match on the keyless part.
            entries = files_by_url.get(url)
            if entries is None:
                keyless = url.split("#", 1)[0]
                entries = next((v for k, v in files_by_url.items()
                                if k.split("#", 1)[0] == keyless), [])
            if entries is None:
                entries = []
            if shares_state is not None:
                shares_state["opened"] = url
            cb({"sessionId": f"sid-{url[-1]}", "title": "分享", "entries": entries}, "")
            return 1
        if method == "addShareTasks":
            if pending_adds is not None:
                pending_adds.append((dict(params), cb))
            return 2
        cb({}, "")
        return 3

    return rpc


def _files(prefix: str, count: int):
    return [{"id": f"{prefix}{i}", "name": f"{prefix}{i}.bin", "isDir": False, "size": 10} for i in range(count)]


class TestNextUiReceiptLedger(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _tmp(self):
        TMP_ROOT.mkdir(exist_ok=True)
        holder = tempfile.TemporaryDirectory(dir=str(TMP_ROOT))
        self.addCleanup(holder.cleanup)
        return Path(holder.name)

    def _submit_without_receipt(self, ctrl, eng, pending, files, url):
        """Open a share, select all and make the batch die without a reply."""
        ctrl.panLoadShare("mega", url, "", False)
        ctrl.panSelectAllVisible(True)
        ctrl.panDownloadSelected()
        self.assertEqual(len(pending), 1)
        before = len([1 for m, _p in eng.calls if m == "addShareTasks"])
        eng.online = False
        pending[0][1](None, "网盘引擎已退出，可以重新连接。")
        eng.online = True
        return before

    # ---- restart restores the unknown guard ---------------------------
    def test_restart_restores_unknown_guard_and_blocks_submit(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        files = _files("A", 2)
        files_by_url = {MEGA_A: files}
        pending: list = []

        ctrl, eng = wb.controller(_rpc_factory(files_by_url, pending))
        try:
            self._submit_without_receipt(ctrl, eng, pending, files, MEGA_A)
            model = ctrl.panBrowserModel
            self.assertEqual(model.unknown_entries(), {"A0", "A1"})
            # Persisted immediately when the unknown state is entered.
            self.assertTrue(wb.ledger_path.is_file())
            digest = share_identity(f"mega|{MEGA_A}")[0]
            persisted = wb.read_ledger()["shares"][digest]["entries"]
            self.assertEqual(
                {e: r["state"] for e, r in persisted.items()},
                {"A0": "unknown", "A1": "unknown"},
            )
        finally:
            ctrl.shutdown()
        del ctrl, model, eng

        # New process-equivalent instance on the same data directory.
        reopens: list = []
        rpc2 = _rpc_factory(files_by_url, reopens)
        ctrl2, eng2 = wb.controller(rpc2)
        toasts: list[tuple[str, str]] = []
        ctrl2.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            model2 = ctrl2.panBrowserModel
            rows = {r["entryId"]: r for r in model2._all_rows if r.get("rowType") == "file"}
            self.assertEqual(set(rows), {"A0", "A1"})
            for row in rows.values():
                self.assertEqual(row["lockState"], "unknown")
                self.assertFalse(row["checked"])
                self.assertFalse(row["locked"])
                self.assertFalse(row["selectable"])
                self.assertIn("上次提交回执不明", row["statusText"])
                self.assertIn("重启后仍锁定", row["statusText"])
            self.assertEqual(model2.unknownRowCount, 2)
            self.assertEqual(model2.restoredUnknownRowCount, 2)
            self.assertEqual(model2.restored_unknown(), {"A0": "unknown", "A1": "unknown"})
            self.assertEqual(model2.selectedCount, 0)

            # Bulk select must skip restored unknowns; a single click is blocked.
            ctrl2.panSelectAllVisible(True)
            self.assertEqual(model2.selectedCount, 0)
            self.assertTrue(all(not r["checked"] for r in rows.values()))
            self.assertFalse(model2.set_row_checked("entry:A0", True))
            self.assertFalse(rows["A0"]["checked"])

            # A submit must not send anything for the locked entries.
            ctrl2.panDownloadSelected()
            self.assertEqual(reopens, [])
            self.assertEqual(len([1 for m, _p in eng2.calls if m == "addShareTasks"]), 0)

            # Explicit acknowledgement clears the persisted record and unlocks.
            ctrl2.panAcknowledgeUnknown()
            self.assertEqual(model2.unknownRowCount, 0)
            self.assertEqual(model2.restoredUnknownRowCount, 0)
            self.assertEqual(wb.read_ledger()["shares"], {})
            rows = {r["entryId"]: r for r in model2._all_rows if r.get("rowType") == "file"}
            self.assertTrue(all(r["selectable"] and r["lockState"] == "none" for r in rows.values()))
            # After acknowledgement a deliberate retry is possible again.
            ctrl2.panSetChecked("entry:A0", True)
            ctrl2.panDownloadSelected()
            self.assertEqual(len(reopens), 1)
        finally:
            ctrl2.shutdown()

    # ---- share isolation ------------------------------------------------
    def test_share_isolation_and_ack_does_not_touch_other_share(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        files_a = _files("A", 1)
        files_b = _files("B", 1)
        files_by_url = {MEGA_A: files_a, MEGA_B: files_b}
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory(files_by_url, pending))
        try:
            self._submit_without_receipt(ctrl, eng, pending, files_a, MEGA_A)
            pending.clear()
            # B: send, then keep its own unknown marker (never acknowledged).
            self._submit_without_receipt(ctrl, eng, pending, files_b, MEGA_B)
            disk = wb.read_ledger()
            self.assertEqual(len(disk["shares"]), 2)
            self.assertEqual(
                share_identity(f"mega|{MEGA_A}")[0] in disk["shares"], True
            )
            self.assertEqual(
                share_identity(f"mega|{MEGA_B}")[0] in disk["shares"], True
            )
        finally:
            ctrl.shutdown()

        # Restart: open B first, it must not inherit A's unknown marker.
        reopens: list = []
        ctrl2, eng2 = wb.controller(_rpc_factory(files_by_url, reopens))
        try:
            ctrl2.panLoadShare("mega", MEGA_B, "", False)
            model = ctrl2.panBrowserModel
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertEqual(set(rows), {"B0"})
            self.assertEqual(rows["B0"]["lockState"], "unknown")
            self.assertEqual(model.unknown_entries(), {"B0"})
            # A's unknown entry is not part of B's share state.
            self.assertNotIn("A0", model.unknown_entries())
            self.assertEqual(model.restored_unknown(), {"B0": "unknown"})

            # Open A too (same instance, different share).
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            self.assertEqual(model.unknown_entries(), {"A0"})

            # Acknowledge only A's loaded unknown: B must stay persisted.
            ctrl2.panAcknowledgeUnknown()
            self.assertEqual(model.unknown_entries(), set())
            disk = wb.read_ledger()
            b_digest = share_identity(f"mega|{MEGA_B}")[0]
            a_digest = share_identity(f"mega|{MEGA_A}")[0]
            self.assertNotIn(a_digest, disk["shares"])
            self.assertIn(b_digest, disk["shares"])
            self.assertIn("B0", disk["shares"][b_digest]["entries"])

            # Reopen B: its guard is still restored and locked.
            ctrl2.panLoadShare("mega", MEGA_B, "", False)
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertEqual(rows["B0"]["lockState"], "unknown")
            self.assertFalse(rows["B0"]["selectable"])
        finally:
            ctrl2.shutdown()

    # ---- partial acknowledgement --------------------------------------
    def test_partial_ack_keeps_unloaded_unknown_on_disk_and_locks_on_entry(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        root_files = [
            {"id": "d0", "name": "subdir", "isDir": True},
            {"id": "root0", "name": "root0.bin", "isDir": False, "size": 10},
        ]
        sub_files = [{"id": "sub0", "name": "sub0.bin", "isDir": False, "size": 20}]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-part", "title": "分部", "entries": root_files}, "")
                return 1
            if method == "listDir":
                cb(sub_files, "")
                return 4
            if method == "addShareTasks":
                pending.append((dict(params), cb))
                return 2
            cb({}, "")
            return 3

        ctrl, eng = wb.controller(rpc)
        try:
            # Unknown in the root directory (loaded).
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSetChecked("entry:root0", True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            self.assertEqual([e["id"] for e in pending[0][0]["entries"]], ["root0"])
            eng.online = False
            pending[0][1](None, "网盘引擎已退出，可以重新连接。")
            eng.online = True

            # Unknown in the subdirectory (not loaded after leaving it).
            ctrl.panActivateRow("entry:d0")
            self.assertEqual(
                {r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"},
                {"sub0"},
            )
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 2)
            self.assertEqual([e["id"] for e in pending[1][0]["entries"]], ["sub0"])
            eng.online = False
            pending[1][1](None, "网盘引擎已退出，可以重新连接。")
            eng.online = True
            self.assertEqual(ctrl.panBrowserModel.unknown_entries(), {"root0", "sub0"})

            # Leave the subdirectory; root shows only root0 loaded unknown.
            ctrl.panJumpBreadcrumb(0)
            loaded = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertEqual(set(loaded), {"root0"})
            self.assertEqual(loaded["root0"]["lockState"], "unknown")

            # Acknowledge: only the loaded root0 is released; sub0 stays on disk.
            ctrl.panAcknowledgeUnknown()
            disk = wb.read_ledger()
            digest = share_identity(f"mega|{MEGA_A}")[0]
            entries = disk["shares"][digest]["entries"]
            self.assertNotIn("root0", entries)
            self.assertIn("sub0", entries)
            self.assertEqual(entries["sub0"]["state"], "unknown")
            self.assertEqual(ctrl.panBrowserModel.unknown_entries(), {"sub0"})

            # Entering the subdirectory again restores the lock from the ledger.
            ctrl.panActivateRow("entry:d0")
            sub = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertEqual(sub["sub0"]["lockState"], "unknown")
            self.assertFalse(sub["sub0"]["selectable"])
            self.assertFalse(sub["sub0"]["checked"])
            self.assertIn("结果未知", sub["sub0"]["statusText"])
            before = len(pending)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), before)
        finally:
            ctrl.shutdown()

        # Restart: sub0 is still locked until acknowledged.
        reopens: list = []

        def rpc2(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-part2", "title": "分部", "entries": root_files}, "")
                return 1
            if method == "listDir":
                cb(sub_files, "")
                return 4
            if method == "addShareTasks":
                reopens.append(params)
                return 2
            cb({}, "")
            return 3

        ctrl2, _eng2 = wb.controller(rpc2)
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            ctrl2.panActivateRow("entry:d0")
            sub = {r["entryId"]: r for r in ctrl2.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertEqual(sub["sub0"]["lockState"], "unknown")
            self.assertFalse(sub["sub0"]["selectable"])
            self.assertIn("上次提交回执不明", sub["sub0"]["statusText"])
            self.assertEqual(ctrl2.panBrowserModel.restored_unknown(), {"sub0": "unknown"})
            self.assertEqual(ctrl2.panBrowserModel.unknownRowCount, 1)
            ctrl2.panSelectAllVisible(True)
            ctrl2.panDownloadSelected()
            self.assertEqual(reopens, [])
            ctrl2.panAcknowledgeUnknown()
            self.assertEqual(ctrl2.panBrowserModel.unknownRowCount, 0)
            self.assertEqual(wb.read_ledger()["shares"], {})
        finally:
            ctrl2.shutdown()

    # ---- close share / reopen same link --------------------------------
    def test_close_share_and_reopen_keeps_persisted_unknown(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        files = _files("C", 1)
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory({MEGA_A: files}, pending))
        try:
            self._submit_without_receipt(ctrl, eng, pending, files, MEGA_A)
            before = wb.ledger_path.read_bytes()
            ctrl.panCloseShare()
            self.assertEqual(ctrl.panBrowserModel._all_rows, [])
            # Closing the share page must not clear the persisted unknown.
            self.assertEqual(wb.ledger_path.read_bytes(), before)
            # Reopen the same link in the same process: the guard is back.
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            model = ctrl.panBrowserModel
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertEqual(rows["C0"]["lockState"], "unknown")
            self.assertFalse(rows["C0"]["selectable"])
            self.assertFalse(rows["C0"]["checked"])
            self.assertEqual(model.unknownRowCount, 1)
            self.assertEqual(model.restoredUnknownRowCount, 1)
            self.assertIn("上次提交回执不明", rows["C0"]["statusText"])
            self.assertEqual(wb.ledger_path.read_bytes(), before)
        finally:
            ctrl.shutdown()

    # ---- corrupt / unsupported files ----------------------------------
    def test_corrupt_json_does_not_crash_preserves_file_and_warns(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        corrupt_bytes = b'{"schemaVersion": 1, "shares": {'  # truncated JSON
        wb.ledger_path.write_bytes(corrupt_bytes)
        files = _files("K", 1)
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory({MEGA_A: files}, pending))
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            # The original corrupt file is still on disk after startup.
            self.assertEqual(wb.ledger_path.read_bytes(), corrupt_bytes)
            # The readable warning is exposed on the controller and the model.
            self.assertTrue(ctrl.panReceiptWarning)
            self.assertIn("损坏", ctrl.panReceiptWarning)
            self.assertEqual(ctrl.panBrowserModel.receiptWarning, ctrl.panReceiptWarning)
            self.assertTrue(wb.ledger_path.with_name(wb.ledger_path.name + ".corrupt").is_file())
            self.assertEqual(
                wb.ledger_path.with_name(wb.ledger_path.name + ".corrupt").read_bytes(),
                corrupt_bytes,
            )

            # Degraded to memory-only: the guard still works within this run.
            self._submit_without_receipt(ctrl, eng, pending, files, MEGA_A)
            self.assertTrue(
                any(level == "warning" and "损坏" in text for text, level in toasts),
                toasts,
            )
            model = ctrl.panBrowserModel
            self.assertEqual(model.unknown_entries(), {"K0"})
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertEqual(rows["K0"]["lockState"], "unknown")
            self.assertFalse(rows["K0"]["selectable"])
            before = len(pending)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), before)

            # Closing the page keeps the guard in memory while degraded.
            ctrl.panCloseShare()
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertEqual(rows["K0"]["lockState"], "unknown")
            self.assertFalse(rows["K0"]["selectable"])

            # The preserved corrupt backup still has the original bytes; the
            # main file was rewritten as a valid ledger by the new unknown.
            self.assertEqual(
                wb.ledger_path.with_name(wb.ledger_path.name + ".corrupt").read_bytes(),
                corrupt_bytes,
            )
            data = wb.read_ledger()
            self.assertEqual(data["schemaVersion"], SCHEMA_VERSION)
            self.assertIn("K0", data["shares"][share_identity(f"mega|{MEGA_A}")[0]]["entries"])
        finally:
            ctrl.shutdown()

    def test_unknown_schema_version_is_untouched_and_warns(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        newer = json.dumps(
            {
                "schemaVersion": 99,
                "futureField": {"keep": "me"},
                "shares": {
                    share_identity(f"mega|{MEGA_A}")[0]: {
                        "entries": {"A0": {"state": "unknown", "recordedAt": "x"}}
                    }
                },
            },
            ensure_ascii=False,
        ).encode("utf-8")
        wb.ledger_path.write_bytes(newer)
        files = _files("A", 1)
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory({MEGA_A: files}, pending))
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            model = ctrl.panBrowserModel
            # Unsupported version is not applied and the file is left intact.
            self.assertEqual(model.unknown_entries(), set())
            self.assertIn("版本", ctrl.panReceiptWarning)
            self.assertTrue(any("版本" in text and level == "warning" for text, level in toasts), toasts)
            self.assertEqual(wb.ledger_path.read_bytes(), newer)

            # Memory-only degraded ledger cannot durably record pending, so
            # a new batch must not be sent; the file stays byte-identical and
            # the never-sent selection remains retryable.
            toasts.clear()
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(pending, [])
            self.assertEqual(model.pending_entries(), set())
            self.assertEqual(model.unknown_entries(), set())
            self.assertEqual(model.selectedCount, 1)
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            self.assertTrue(rows["A0"]["checked"] and rows["A0"]["selectable"])
            self.assertEqual(rows["A0"]["lockState"], "none")
            self.assertTrue(any("账本写入失败" in text and level == "warning"
                                for text, level in toasts), toasts)
            self.assertEqual(wb.ledger_path.read_bytes(), newer)
            self.assertIn("版本", ctrl.panReceiptWarning)
        finally:
            ctrl.shutdown()

    # ---- secret hygiene ------------------------------------------------
    def test_no_sensitive_material_is_persisted(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        secret = "FakeKeyAbCdEfGhIjKlMnOpQrStUvWx"  # 31 chars, valid MEGA key shape
        url_with_secret = MEGA_A + "#" + secret
        files = _files("S", 1)
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory({url_with_secret: files}, pending))
        try:
            self._submit_without_receipt(ctrl, eng, pending, files, url_with_secret)
            raw = wb.ledger_path.read_text(encoding="utf-8")
            self.assertNotIn(secret, raw)
            self.assertNotIn(url_with_secret, raw)
            self.assertNotIn(MEGA_A, raw)
            secret_fragments = [
                secret,
                "pwd=",
                "password",
                "cookie",
                "Cookie",
                "token",
                "Token",
                "Authorization",
                "Set-Cookie",
                "#",
            ]
            for fragment in secret_fragments:
                self.assertNotIn(fragment, raw, f"sensitive fragment leaked: {fragment}")
            data = json.loads(raw)
            self.assertEqual(data["schemaVersion"], SCHEMA_VERSION)
            digest = share_identity(f"mega|{url_with_secret}")[0]
            self.assertIn(digest, data["shares"])
            share = data["shares"][digest]
            self.assertEqual(set(share), {"provider", "shareLabel", "entries"})
            self.assertEqual(share["provider"], "mega")
            self.assertEqual(share["shareLabel"], "mega.nz")
            record = share["entries"]["S0"]
            self.assertEqual(set(record), {"state", "recordedAt", "reason"})
            self.assertEqual(record["state"], "unknown")
            self.assertEqual(record["reason"], "unknown_receipt")
        finally:
            ctrl.shutdown()

    # ---- pending without receipt at restart ---------------------------
    def test_pending_record_at_restart_restores_conservatively_without_resend(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        files = _files("P", 2)
        files_by_url = {MEGA_A: files}
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory(files_by_url, pending))
        reopens: list = []
        try:
            # A request is sent and never answered: the app exits while it is
            # still in flight (pending on disk).
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            digest = share_identity(f"mega|{MEGA_A}")[0]
            data = wb.read_ledger()
            self.assertEqual(
                {e: r["state"] for e, r in data["shares"][digest]["entries"].items()},
                {"P0": "pending", "P1": "pending"},
            )
            # No acknowledgement, no reply: simulate the restart.
        finally:
            ctrl.shutdown()

        ctrl2, eng2 = wb.controller(_rpc_factory(files_by_url, reopens))
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            model = ctrl2.panBrowserModel
            rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
            for row in rows.values():
                self.assertEqual(row["lockState"], "unknown")
                self.assertFalse(row["selectable"])
                self.assertFalse(row["checked"])
                self.assertIn("上次提交回执不明", row["statusText"])
            # Restored from a pending record: conservative unknown semantics.
            self.assertEqual(model.restored_unknown(), {"P0": "pending", "P1": "pending"})
            self.assertEqual(model.pending_entries(), set())
            self.assertEqual(model.unknownRowCount, 2)
            self.assertEqual(model.selectedCount, 0)

            # Nothing is auto-resent and bulk submit cannot send the entries.
            self.assertEqual(len([1 for m, _p in eng2.calls if m == "addShareTasks"]), 0)
            ctrl2.panSelectAllVisible(True)
            ctrl2.panDownloadSelected()
            self.assertEqual(reopens, [])
            self.assertEqual(len([1 for m, _p in eng2.calls if m == "addShareTasks"]), 0)

            # The restored entries stay blocked on the final boundary too.
            self.assertFalse(model.set_row_checked("entry:P0", True))

            # After explicit acknowledgement they become retryable and the
            # pending records are cleared from disk.
            ctrl2.panAcknowledgeUnknown()
            self.assertEqual(wb.read_ledger()["shares"], {})
            ctrl2.panSetChecked("entry:P0", True)
            ctrl2.panDownloadSelected()
            self.assertEqual(len(reopens), 1)
            self.assertEqual([e["id"] for e in reopens[0][0]["entries"]], ["P0"])
            # The new batch is in flight -> pending on disk again.
            digest = share_identity(f"mega|{MEGA_A}")[0]
            data = wb.read_ledger()
            self.assertEqual(data["shares"][digest]["entries"]["P0"]["state"], "pending")
        finally:
            ctrl2.shutdown()
            del eng2
            del ctrl2

    def test_refused_request_clears_pending_so_restart_does_not_lock_retryable(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        files = _files("R", 1)
        files_by_url = {MEGA_A: files}
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory(files_by_url, pending))
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            ctrl.panSelectAllVisible(True)
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending), 1)
            digest = share_identity(f"mega|{MEGA_A}")[0]
            self.assertIn("R0", wb.read_ledger()["shares"][digest]["entries"])
            # Engine is online and rejects the request: nothing was queued, so
            # the in-flight marker must be cleared from disk as well.
            pending[0][1](None, "协议拒绝：会话失效")
            self.assertNotIn("R0", ctrl.panBrowserModel.unknown_entries())
            self.assertEqual(wb.read_ledger()["shares"], {})
        finally:
            ctrl.shutdown()

        reopens: list = []
        ctrl2, _eng2 = wb.controller(_rpc_factory(files_by_url, reopens))
        try:
            ctrl2.panLoadShare("mega", MEGA_A, "", False)
            rows = {r["entryId"]: r for r in ctrl2.panBrowserModel._all_rows if r.get("rowType") == "file"}
            self.assertEqual(rows["R0"]["lockState"], "none")
            self.assertTrue(rows["R0"]["selectable"])
            self.assertEqual(ctrl2.panBrowserModel.unknownRowCount, 0)
        finally:
            ctrl2.shutdown()

    # ---- ledger unit contract -----------------------------------------
    def test_ledger_atomic_write_and_partial_clear(self) -> None:
        root = self._tmp()
        path = root / RECEIPT_FILE_NAME
        ledger = ReceiptLedger(path)
        key_a = f"mega|{MEGA_A}"
        key_b = f"mega|{MEGA_B}"
        self.assertTrue(ledger.mark_unknown(key_a, {"e1", "e2"}))
        self.assertTrue(ledger.mark_unknown(key_b, {"e1"}))
        self.assertTrue(ledger.mark_pending(key_a, {"e1"}))  # never downgrades unknown
        self.assertEqual(ledger.unknown_entry_ids(key_a), {"e1", "e2"})
        self.assertEqual(ledger.unknown_records(key_a)["e1"]["state"], "unknown")

        # Only the released entries are removed; other shares and other
        # entries of the same share stay.
        self.assertTrue(ledger.clear_entries(key_a, {"e1"}))
        self.assertEqual(ledger.unknown_entry_ids(key_a), {"e2"})
        self.assertEqual(ledger.unknown_entry_ids(key_b), {"e1"})
        # clear_pending drops only pending records, never unknown ones.
        self.assertTrue(ledger.mark_pending(key_b, {"e2"}))
        self.assertTrue(ledger.clear_pending(key_b, {"e1", "e2"}))
        self.assertEqual(ledger.unknown_entry_ids(key_b), {"e1"})

        # The JSON is valid, versioned, and no temp file is left behind.
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["schemaVersion"], SCHEMA_VERSION)
        leftovers = [p.name for p in root.iterdir() if p.name.startswith(".pan-unknown-receipts-")]
        self.assertEqual(leftovers, [])
        self.assertEqual(ledger.warning, "")

    def test_workbench_default_file_stays_out_of_pan_engine_tasks(self) -> None:
        root = self._tmp()
        wb = _Workbench(root)
        files = _files("D", 1)
        pending: list = []
        ctrl, eng = wb.controller(_rpc_factory({MEGA_A: files}, pending))
        try:
            self._submit_without_receipt(ctrl, eng, pending, files, MEGA_A)
            # Ledger is beside settings.json, not inside the pan engine dir.
            self.assertEqual(ctrl._receipt_ledger.path, wb.data_dir / RECEIPT_FILE_NAME)
            self.assertNotIn("pan", ctrl._receipt_ledger.path.parts)
            self.assertTrue((wb.data_dir / RECEIPT_FILE_NAME).is_file())
            self.assertFalse((wb.data_dir / "pan" / RECEIPT_FILE_NAME).exists())
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
