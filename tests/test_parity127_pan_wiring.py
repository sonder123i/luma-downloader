"""Wiring contract tests for the pan parity bridge (parity127 H1/H2/M2).

These tests drive the real ``RealStageController`` with a simulated pan-engine
service and verify the behaviour the shared-controller wiring provides.  They
always run against the workspace controller; the pan parity wiring is applied
in the same main tree (see ``.tmp/parity127/网盘协议与路径修复/task2/patches/``).

Run:
    QT_QPA_PLATFORM=offscreen .venv/Scripts/python.exe -m unittest tests.test_parity127_pan_wiring
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.next_ui.controller import RealStageController  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

MAGNET = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
BTIH = "0123456789abcdef0123456789abcdef01234567"
BAIDU = "https://pan.baidu.com/s/1abcDEF"

BASE_SETTINGS = {
    "downloadDir": "", "maxConcurrent": 3, "connsPerTask": 8, "speedLimitKB": 0,
    "maxAutoRetries": 3, "proxy": "", "clipboardWatch": True, "closeAction": "", "theme": "",
}


class SimPanService:
    """Observed JSON-RPC behaviour of the pinned pan-engine 2.8.1 (simulated in process)."""

    def __init__(self):
        self.settings = dict(BASE_SETTINGS)
        self.reject_save = ""
        self.force_save_noop = False

    def detect(self, text: str) -> dict:
        if text.startswith("magnet:"):
            return {"shares": [{"provider": "torrent", "providerName": "BT 种子", "url": text,
                                "id": text.split("btih:")[-1][:40], "pwd": "", "extra": {"kind": "magnet"}}],
                    "direct": [], "unknown": []}
        if text.startswith("https://pan.baidu.com/s/"):
            return {"shares": [{"provider": "baidu", "providerName": "百度网盘", "url": text,
                                "id": text.rsplit("/s/", 1)[-1], "pwd": ""}], "direct": [], "unknown": []}
        return {"shares": [], "direct": [], "unknown": []}

    def open_share(self, link, pwd):
        if not isinstance(link, dict):
            return None, "缺少分享对象"
        provider = link.get("provider")
        url = str(link.get("url") or "")
        if provider == "torrent":
            if link.get("extra") != {"kind": "magnet"} or not link.get("id"):
                return None, f"不认识的种子链接：{url}"
            return {"sessionId": "S-BT", "provider": "torrent", "title": "BT 样例",
                    "entries": [{"id": "f:0", "name": "sample.bin", "isDir": False, "size": 2048}],
                    "needPassword": False, "passwordLabel": "", "wrongPassword": False, "downloadNote": ""}, ""
        if provider == "baidu":
            if not link.get("id"):
                return None, "缺少分享 ID"
            return {"sessionId": "S-BD", "provider": "baidu", "title": "百度样例",
                    "entries": [{"id": "bd1", "name": "doc.pdf", "isDir": False, "size": 1024}],
                    "needPassword": False, "passwordLabel": "", "wrongPassword": False, "downloadNote": ""}, ""
        return None, "暂不支持：" + str(provider)

    def save_settings(self, params):
        inner = params.get("settings") if isinstance(params, dict) else None
        if not isinstance(inner, dict):
            return None, "缺少设置"
        if self.reject_save:
            return None, self.reject_save
        fresh = {"downloadDir": self.settings.get("downloadDir", ""), "maxConcurrent": 0, "connsPerTask": 0,
                 "speedLimitKB": 0, "maxAutoRetries": 0, "proxy": "", "clipboardWatch": False,
                 "closeAction": "", "theme": ""}
        fresh.update(inner)
        if not self.force_save_noop:
            self.settings = fresh
        return copy.deepcopy(self.settings), ""


class SimEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self, service: SimPanService, parent=None):
        super().__init__(parent)
        self.online = True
        self.closing = False
        self.service = service
        self.calls: list[tuple[str, dict]] = []
        self.cancelled: list[int] = []
        self.next_id = 0

    def start(self):
        self.online = True
        self.ready.emit()

    def shutdown(self):
        self.online = False
        self.closing = True

    def cancel(self, rid):
        self.cancelled.append(rid)

    def request(self, method, params=None, callback=None):
        self.next_id += 1
        p = copy.deepcopy(params or {})
        self.calls.append((method, p))
        result, error = self._handle(method, p)
        if callback is not None:
            callback(copy.deepcopy(result), error)
        return self.next_id

    def _handle(self, method, p):
        svc = self.service
        if method == "detect":
            return svc.detect(str(p.get("text") or "")), ""
        if method == "openShare":
            return svc.open_share(p.get("link"), p.get("pwd"))
        if method == "getSettings":
            return copy.deepcopy(svc.settings), ""
        if method == "saveSettings":
            return svc.save_settings(p)
        if method in ("listTasks", "accounts", "pendingCaptchas"):
            return ({"tasks": []} if method == "listTasks" else [] if method == "accounts" else {"items": []}), ""
        if method == "addShareTasks":
            entries = p.get("entries") or []
            return {"added": [{"id": f"t{i}", "name": e.get("name"), "provider": "baidu"}
                              for i, e in enumerate(entries)], "errors": []}, ""
        return {}, ""


class WiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def _make(self, root: Path, svc: SimPanService | None = None, store: SettingsStore | None = None):
        data = root / "data"
        data.mkdir(parents=True, exist_ok=True)
        store = store or SettingsStore(data / "settings.json")
        eng = SimEngine(svc or SimPanService())
        ctrl = RealStageController(data_dir=data, settings_store=store,
                                   video_queue=VideoQueue(data, worker=None, web_worker=None),
                                   history_bridge=HistoryBridge(data / "history.sqlite3"),
                                   pan_engine_obj=eng, start_engine=False)
        return ctrl, eng

    def test_h1_magnet_confirm_then_detect_openShare_and_submit(self):
        with tempfile.TemporaryDirectory() as td:
            ctrl, eng = self._make(Path(td))
            toasts = []
            ctrl.toast.connect(lambda t, l: toasts.append((t, l)))
            try:
                ctrl.submitMixedText(MAGNET)
                ctrl.openInPan(ctrl.selectedEntryKey)
                self.assertEqual([m for m, _ in eng.calls if m in ("detect", "openShare")], [])
                confirm = ctrl.panConfirm
                self.assertIn("暴露网络地址", confirm["text"])
                self.assertEqual(confirm["label"], "BT 磁力链接")
                self.assertEqual(ctrl.activeRoute, "pan")
                self.assertTrue(ctrl.panConfirmOpen(int(confirm["token"])))
                self.assertEqual([m for m, _ in eng.calls if m in ("detect", "openShare")],
                                 ["detect", "openShare"])
                link = [p for m, p in eng.calls if m == "openShare"][0]["link"]
                self.assertEqual((link["provider"], link["extra"]), ("torrent", {"kind": "magnet"}))
                self.assertEqual(ctrl._private_pan_session, "S-BT")
                # duplicate confirmation: rejected, no second engine call
                self.assertFalse(ctrl.panConfirmOpen(int(confirm["token"])))
                self.assertEqual(len([m for m, _ in eng.calls if m == "openShare"]), 1)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                adds = [p for m, p in eng.calls if m == "addShareTasks"]
                self.assertEqual(adds[0]["sessionId"], "S-BT")
                self.assertFalse(any("打开分享失败" in t for t, _ in toasts))
            finally:
                ctrl.shutdown()

    def test_scan_collision_rejects_whole_selection_before_first_chunk(self):
        for path in ("Folder/File.bin", "folder/file.bin/child"):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as td, ExitStack() as stack:
                ctrl, eng = self._make(Path(td))
                stack.callback(ctrl.shutdown)
                messages = []
                ctrl.toast.connect(lambda msg, level: messages.append(msg))
                ctrl.panOpenText(MAGNET)
                ctrl.panConfirmOpen(int(ctrl.panConfirm["token"]))
                matches = [{"id": str(i), "name": "file.bin", "path": f"{i}/file.bin", "size": 20}
                           for i in range(51)]
                matches[0]["path"] = "folder/file.bin"
                matches[-1]["path"] = path
                with patch.object(ctrl._share_scanner, "matching_entries", return_value=matches):
                    ctrl.panBrowserModel.searchQuery = "file"
                    ctrl._apply_scanned_rows("file")
                ctrl.panSelectAllVisible(True)
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 51)
                ctrl.panDownloadSelected()
                self.assertIn("路径冲突", messages[-1])
                self.assertFalse(any(m == "addShareTasks" for m, _ in eng.calls))
                self.assertFalse(ctrl.panBrowserModel.unknown_entries())
                self.assertFalse(ctrl.panBrowserModel.pending_entries())
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 51)

    def test_submit_rechecks_space_and_unknown_space_keeps_selection_retryable(self):
        with tempfile.TemporaryDirectory() as td:
            ctrl, eng = self._make(Path(td))
            messages = []
            ctrl.toast.connect(lambda msg, level: messages.append(msg))
            try:
                ctrl.panOpenText(MAGNET)
                ctrl.panConfirmOpen(int(ctrl.panConfirm["token"]))
                ctrl.panSelectAllVisible(True)
                with patch("link_downloader.share_index.free_bytes", return_value=0):
                    ctrl.panDownloadSelected()
                self.assertIn("空间不足", messages[-1])
                self.assertEqual(ctrl.panBrowserModel.freeBytes, 0)
                self.assertFalse(any(m == "addShareTasks" for m, _ in eng.calls))
                self.assertFalse(ctrl.panBrowserModel.pending_entries())
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 1)
                with patch("link_downloader.share_index.free_bytes", return_value=None):
                    ctrl.panDownloadSelected()
                self.assertEqual(sum(m == "addShareTasks" for m, _ in eng.calls), 1)
            finally:
                ctrl.shutdown()

    def test_h1_normal_share_uses_detect_then_openShare(self):
        with tempfile.TemporaryDirectory() as td:
            ctrl, eng = self._make(Path(td))
            try:
                self.assertTrue(ctrl.panLoadShare("baidu", BAIDU, "", False))
                self.assertEqual([m for m, _ in eng.calls if m in ("detect", "openShare")],
                                 ["detect", "openShare"])
                det = [p for m, p in eng.calls if m == "detect"][0]
                self.assertEqual(det, {"text": BAIDU})
                link = [p for m, p in eng.calls if m == "openShare"][0]["link"]
                self.assertEqual((link["provider"], link["id"]), ("baidu", "1abcDEF"))
                self.assertEqual(ctrl._private_pan_session, "S-BD")
                # panOpenText routes through the same flow; a torrent waits for consent
                self.assertTrue(ctrl.panOpenText(MAGNET))
                self.assertTrue(ctrl.panConfirm)
            finally:
                ctrl.shutdown()

    def test_h2_settings_readback_receipt_and_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            svc = SimPanService()
            svc.settings.update({"maxConcurrent": 6, "speedLimitKB": 128, "maxAutoRetries": 4})
            ctrl, eng = self._make(Path(td), svc)
            toasts = []
            ctrl.toast.connect(lambda t, l: toasts.append((t, l)))
            try:
                ctrl._on_engine_ready()
                self.assertIn(("getSettings", {}), eng.calls)
                self.assertEqual((ctrl.params["engineMaxConcurrent"], ctrl.params["engineSpeedLimitKB"],
                                  ctrl.params["engineMaxAutoRetries"]), (6, 128, 4))
                eng.calls.clear()
                self.assertTrue(ctrl.updateParams({"engineMaxConcurrent": 9}))
                saves = [p for m, p in eng.calls if m == "saveSettings"]
                self.assertEqual(len(saves), 1)
                self.assertEqual(set(saves[0]), {"settings"})
                inner = saves[0]["settings"]
                self.assertEqual(inner["maxConcurrent"], 9)
                self.assertEqual(inner["connsPerTask"], 8)          # full snapshot kept
                self.assertTrue(inner["clipboardWatch"])
                self.assertEqual(svc.settings["maxConcurrent"], 9)
                # rejected write: params and engine stay at the confirmed value, failure toasted
                svc.reject_save = "磁盘只读"
                toasts.clear()
                ctrl.updateParams({"engineMaxConcurrent": 12})
                self.assertEqual(ctrl.params["engineMaxConcurrent"], 9)
                self.assertEqual(svc.settings["maxConcurrent"], 9)
                self.assertTrue(any("失败" in t for t, _ in toasts))
                svc.reject_save = ""
                # accepted but not reflected on read-back: rollback write restores 9
                eng.calls.clear()
                svc.force_save_noop = True
                toasts.clear()
                ctrl.updateParams({"engineMaxConcurrent": 15})
                saves = [p["settings"].get("maxConcurrent") for m, p in eng.calls if m == "saveSettings"]
                self.assertEqual(saves[0], 15)
                self.assertEqual(saves[-1], 9)
                self.assertEqual(ctrl.params["engineMaxConcurrent"], 9)
                self.assertTrue(any("读回" in t or "恢复" in t for t, _ in toasts))
                svc.force_save_noop = False
                # invalid values stay local
                eng.calls.clear()
                self.assertFalse(ctrl.updateParams({"engineMaxConcurrent": 0}))
                self.assertEqual([m for m, _ in eng.calls if m in ("getSettings", "saveSettings")], [])
            finally:
                ctrl.shutdown()

    def test_m2_two_directories_survive_restart(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "legacy"; vid = root / "video_out"; pan = root / "pan_out"
            for p in (legacy, vid, pan):
                p.mkdir()
            data = root / "data"; data.mkdir()
            store = SettingsStore(data / "settings.json")
            store.set("default_download_dir", str(legacy))
            ctrl, _ = self._make(root, store=store)
            try:
                with patch("link_downloader.next_ui.controller.QFileDialog.getExistingDirectory",
                           return_value=str(vid)):
                    ctrl.chooseDirectory("video")
                with patch("link_downloader.next_ui.controller.QFileDialog.getExistingDirectory",
                           return_value=str(pan)):
                    ctrl.panChooseDestination()
                self.assertEqual(ctrl.panParams["saveDirectory"], str(pan))
                self.assertEqual(ctrl.params["saveDirectory"], str(vid))
            finally:
                ctrl.shutdown()
            persisted = json.loads((data / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["pan_download_dir"], str(pan))
            self.assertEqual(persisted["video_download_dir"], str(vid))
            self.assertEqual(persisted["default_download_dir"], str(legacy))
            # restart
            store2 = SettingsStore(data / "settings.json")
            ctrl2, eng2 = self._make(root, store=store2)
            try:
                self.assertEqual(ctrl2.panParams["saveDirectory"], str(pan))
                self.assertEqual(ctrl2.params["saveDirectory"], str(vid))
                plain = RealStageController(data_dir=data, settings_store=store2,
                                            video_queue=VideoQueue(data, worker=None, web_worker=None),
                                            history_bridge=HistoryBridge(data / "history.sqlite3"),
                                            start_engine=False)
                try:
                    self.assertEqual(str(plain._engine.download_dir), str(pan))
                finally:
                    plain.shutdown()
                ctrl2._set_pan_login("baidu", True)
                ctrl2.panLoadShare("baidu", BAIDU, "", False)
                ctrl2.panSelectAllVisible(True)
                ctrl2.panDownloadSelected()
                adds = [p for m, p in eng2.calls if m == "addShareTasks"]
                self.assertEqual(adds[0]["saveDir"], str(pan))
            finally:
                ctrl2.shutdown()

    def test_extracted_code_echoed_in_title_is_not_persisted(self):
        class EchoTitleService(SimPanService):
            def open_share(self, link, pwd):
                result, error = super().open_share(link, pwd)
                if result and pwd:
                    result["title"] = "百度样例 " + pwd
                return result, error

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng = self._make(Path(td), EchoTitleService())
            try:
                self.assertTrue(ctrl.panLoadShare("baidu", BAIDU, "ab12", False))
                self.assertEqual(ctrl._private_pan_session, "S-BD")
                # the engine echoed the typed code inside the title: the
                # history record must fall back to the host label instead
                entries = ctrl._history_bridge.search("", source="baidu")
                self.assertEqual(len(entries), 1)
                self.assertNotIn("ab12", entries[0].title)
                self.assertEqual(entries[0].title, "pan.baidu.com")
                # a plain title (no code inside) is kept as before
                ctrl.panCloseShare()
                self.assertTrue(ctrl.panLoadShare("baidu", BAIDU, "", False))
                entries2 = ctrl._history_bridge.search("", source="baidu")
                self.assertTrue(entries2)
                self.assertTrue(any(entry.title == "百度样例" for entry in entries2))
            finally:
                ctrl.shutdown()

    def test_legacy_settings_file_from_classic_app(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "legacy"; legacy.mkdir()
            data = root / "data"; data.mkdir()
            (data / "settings.json").write_text(json.dumps({"default_download_dir": str(legacy)}),
                                                encoding="utf-8")
            store = SettingsStore(data / "settings.json")
            ctrl, _ = self._make(root, store=store)
            try:
                self.assertEqual(ctrl.panParams["saveDirectory"], str(legacy))
                self.assertEqual(ctrl.params["saveDirectory"], str(legacy))
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
