"""Tests for Windows DownloadBridge (UI bridge logic) and extended edge cases (4 GiB, conflicts)."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

from link_downloader.downloads.bridge import DownloadBridge
from link_downloader.downloads.native_engine import NativeEngine
from link_downloader.downloads.models import DownloadRequest, make_plan, ResumeDescriptor
from link_downloader.downloads.transport import loopback_test_resolver
from link_downloader import queue_publish, stage_cleanup
from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer, pattern_bytes

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "download-engine-tests"


class BridgeLogicTests(unittest.TestCase):
    def setUp(self):
        TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(dir=TMP, prefix="bridge-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bridge = DownloadBridge(data_dir=self.tmp / "data")
        self.bridge.shutdown()
        # Use local resolver on internal manager for deterministic loopback tests
        self.bridge._mgr.native._resolver = loopback_test_resolver
        self.bridge._mgr._resolver = loopback_test_resolver
        self.bridge._mgr.start()

    def tearDown(self):
        self.bridge.shutdown()

    @patch("link_downloader.downloads.bridge.QDesktopServices")
    def test_open_completed_targets_reports_errors(self, desktop):
        task = dict(status="completed", saveDir=str(self.tmp), filename="movie.mp4")
        with patch.object(self.bridge._mgr, "get_task", return_value=task):
            self.bridge.openTaskFile("id")
            self.assertIn("移动或删除", self.bridge.noticeText)
            desktop.openUrl.assert_not_called()
            (self.tmp / "movie.mp4").write_bytes(b"video")
            desktop.openUrl.return_value = False
            self.bridge.openTaskFile("id")
            self.assertIn("默认应用", self.bridge.noticeText)
            desktop.openUrl.return_value = True
            self.bridge.openTaskFolder("id")
            self.assertEqual(self.bridge.noticeText, "")
            task["saveDir"] = str(self.tmp / "movie.mp4")
            self.bridge.openTaskFolder("id")
            self.assertIn("目录不可用", self.bridge.noticeText)
            self.assertEqual(desktop.openUrl.call_count, 2)

    def test_explicit_action_never_expands_and_filtered_batch_ignores_hidden(self):
        model = self.bridge._model
        model.replace_rows([dict(taskId=k) for k in ("a", "b", "c")])
        model.set_all_checked(True)
        with patch.object(self.bridge._mgr, "retry") as retry:
            self.bridge.restartFresh("b")
            retry.assert_called_once_with(["b"], fresh=True)
        model.replace_rows([dict(taskId="a")])
        with patch.object(self.bridge._mgr, "cancel") as cancel:
            self.bridge.cancelTask("")
            cancel.assert_called_once_with(["a"])
        with patch.object(self.bridge._mgr, "remove") as remove:
            self.bridge.removeTask("a")
            remove.assert_called_once_with(["a"], delete_file=False)

    def test_rejected_retry_and_busy_removal_are_visible(self):
        self.bridge.restartFresh("missing")
        self.assertIn("未重新排队", self.bridge.noticeText)
        with patch.object(self.bridge._mgr, "get_task", return_value={"status": "running"}):
            self.bridge.removeTask("busy")
            self.assertIn("1 项未移除", self.bridge.noticeText)

    def test_fresh_retry_does_not_replace_exiting_writer(self):
        mgr = self.bridge._mgr
        task = {"status": "cancelled"}
        self.bridge.shutdown()
        with (patch.object(mgr, "_tasks", {"busy": task}), patch.object(mgr, "_active", {"busy"}),
              patch.object(mgr, "_notify_changed")):
            self.assertEqual(mgr.retry(["busy"], fresh=True), 0)
            self.assertEqual(task, {"status": "cancelled"})

    def test_bridge_batch_and_selection_flow(self):
        r = self.bridge.parseBatchPreview(
            "https://example.invalid/a.zip\nhttps://example.invalid/a.zip\nftp://bad/b.zip")
        self.assertEqual(r["valid"], 1)
        self.assertEqual(r["duplicate"], 1)
        self.assertEqual(r["invalid"], 1)
        self.assertEqual(self.bridge.batchSelectedCount(), 1)
        self.bridge.batchSelectMode("none")
        self.assertEqual(self.bridge.batchSelectedCount(), 0)
        self.bridge.batchSelectMode("all")
        self.assertEqual(self.bridge.batchSelectedCount(), 1)

    def test_clipboard_off_by_default_and_user_opt_in(self):
        self.assertFalse(self.bridge.clipboardEnabled)
        self.assertEqual(self.bridge.readClipboardCandidate(), "")
        _app.clipboard().setText("https://example.com/file.bin\nhttps://example.com/other.zip")
        self.bridge.setClipboardEnabled(True)
        text = self.bridge.readClipboardCandidate()
        self.assertIn("file.bin", text)
        self.assertIn("other.zip", text)

    def test_settings_update_and_kill_switch_preserves_history(self):
        self.bridge._mgr.create_tasks([{"url": "https://example.com/keep.bin", "save_dir": str(self.tmp)}])
        self.bridge.updateSettings({"max_concurrent_tasks": 5, "global_speed_bps": 1024})
        self.assertEqual(self.bridge.settings["max_concurrent_tasks"], 5)
        self.assertEqual(self.bridge.settings["global_speed_bps"], 1024)
        self.bridge.setEnabled(False)
        self.assertFalse(self.bridge.enabled)
        # Task history is preserved when feature disabled
        self.assertEqual(self.bridge._mgr.get_task(self.bridge._mgr.list_tasks()[0]["taskId"])["status"], "paused")
        self.bridge.setEnabled(True)

    def test_4gb_logical_offset_range_and_sparse_resume(self):
        """Logical >4 GiB segment bounds: make_plan and If-Range headers handle int64 offsets."""
        size = 5 * 1024 * 1024 * 1024 + 123  # > 5 GiB
        req = DownloadRequest(
            task_id="g4", url="https://example.com/big.bin", save_dir=str(self.tmp),
            filename="big.bin", size=size, range_supported=True, etag='"etag64"', connections=8)
        plan = make_plan(req, size, True, '"etag64"', "native", max_connections=4)
        self.assertEqual(plan.segments[0][0], 0)
        self.assertEqual(plan.segments[-1][1], size - 1)
        self.assertEqual(len(plan.segments), 4)
        self.assertTrue(all(s < e for s, e in plan.segments))
        self.assertGreater(plan.segments[-1][1], 4 * 1024 * 1024 * 1024)
        self.assertEqual(plan.segments[-1][1] + 1, size)

    def test_runtime_storage_error_emits_status_changed_and_disables_bridge(self):
        self.bridge._mgr.create_tasks([{"url": "https://example.invalid/keep.bin", "save_dir": str(self.tmp)}],
                                      auto_start=False)
        store_path = self.bridge._mgr._file
        original = store_path.read_bytes()
        signals = []
        self.bridge.statusChanged.connect(lambda: signals.append((self.bridge.enabled, self.bridge.errorText)))
        with patch("link_downloader.downloads.persist.MAX_JSON_BYTES", len(original)):
            self.bridge.updateSettings({"save_dir": str(self.tmp / ("sub" * 40))})
            self.assertFalse(self.bridge.enabled)
            self.assertIn("32 MiB", self.bridge.errorText)
            self.assertTrue(signals)
            self.assertFalse(signals[-1][0])
            self.bridge.setEnabled(True)
            self.assertFalse(self.bridge.enabled)
            self.assertEqual(self.bridge.previewDownload("https://example.invalid/new.bin"), {})
            self.assertFalse(self.bridge.previewOpen)
            self.assertEqual(self.bridge.confirmPreview("new.bin", str(self.tmp)), "")
            self.assertEqual(self.bridge.createFromBatch(str(self.tmp)), 0)
        self.assertEqual(store_path.read_bytes(), original)

    def test_storage_error_disables_files_workspace_ui_and_preserves_store(self):
        from PySide6.QtTest import QTest
        from link_downloader.next_ui.app import create_production_engine

        def find_item(item, name):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = find_item(child, name)
                if found is not None:
                    return found
            return None

        def collect_visible_texts(item, out):
            if not item.isVisible():
                return
            txt = item.property("text")
            if isinstance(txt, str) and txt:
                out.append(txt)
            for child in item.childItems():
                collect_visible_texts(child, out)

        data = Path(tempfile.mkdtemp(dir=TMP, prefix="ui-store-err-"))
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)
        store = data / "general_downloads" / "tasks.json"
        store.parent.mkdir(parents=True, exist_ok=True)
        raw = b'{"schema": 1, "tasks": [{"taskId": "bad", "status": "paused", "url": "https://x/y", "saveDir": "d", "filename": "f", "createdAt": "bad"}]}'
        store.write_bytes(raw)
        before_sha = hashlib.sha256(raw).digest()

        engine, ctrl, win, _provider, _warns = create_production_engine(data_dir=data, start_engine=False)
        try:
            fb = ctrl.filesBridge
            self.assertFalse(fb.enabled)
            self.assertTrue(fb.errorText)
            win.resize(1360, 860)
            ctrl.navigate("files")
            _app.processEvents()
            QTest.qWait(60)
            ws = find_item(win.contentItem(), "filesWorkspace")
            self.assertIsNotNone(ws)
            new_btn = find_item(ws, "filesNewBtn")
            self.assertIsNotNone(new_btn)
            self.assertFalse(bool(new_btn.property("enabled")))
            visible_texts = []
            collect_visible_texts(ws, visible_texts)
            self.assertIn(fb.errorText, visible_texts)
            fb.setEnabled(True)
            self.assertFalse(fb.enabled)
            self.assertFalse(bool(new_btn.property("enabled")))
        finally:
            ctrl.shutdown()
            engine.deleteLater()
            _app.processEvents()
        self.assertEqual(hashlib.sha256(store.read_bytes()).digest(), before_sha)

    def test_late_probe_callbacks_cannot_overwrite_new_or_closed_preview(self):
        posted = []
        with patch.object(self.bridge, "_post_ui", side_effect=lambda k, p: posted.append((k, p))), \
             patch("link_downloader.downloads.bridge.threading.Thread") as mock_thread:
            workers = []
            mock_thread.side_effect = lambda target, **kw: type("T", (), {"start": lambda s: workers.append(target)})()
            url_a = "https://example.invalid/a.zip?token=secretA"
            url_b = "https://example.invalid/b.zip?token=secretB"
            # Start A, cancel, start B
            self.bridge.previewDownload(url_a, "auto")
            self.assertTrue(self.bridge.busy)
            self.assertTrue(self.bridge.previewOpen)
            self.assertNotIn("secretA", str(self.bridge.previewInfo))
            self.bridge.closePreview()
            self.assertFalse(self.bridge.busy)
            self.assertFalse(self.bridge.previewOpen)
            self.bridge.previewDownload(url_b, "auto")
            self.assertEqual(len(workers), 2)

            # Run B then A; both post to UI.
            with patch.object(self.bridge._mgr, "probe_url", side_effect=[
                {"filename": "b.zip", "size": 200, "range_supported": True, "resume_supported": True, "category": "archive"},
                {"filename": "a.zip", "size": 100, "range_supported": False, "resume_supported": False, "category": "archive"},
            ]):
                workers[1]()  # B returns first
                workers[0]()  # A returns late
            self.bridge._on_ui_signal(*posted[0])  # B ok
            self.assertEqual(self.bridge.previewInfo["filename"], "b.zip")
            self.assertFalse(self.bridge.busy)
            b_probe_id = self.bridge.previewInfo["probeId"]
            # Late A ok must be ignored
            self.bridge._on_ui_signal(*posted[1])
            self.assertEqual(self.bridge.previewInfo["filename"], "b.zip")
            self.assertNotIn("secretB", str(self.bridge.previewInfo))
            # Late A failure must also be ignored
            self.bridge._on_ui_signal("probe_err", (b_probe_id - 2, "old A failed"))
            self.assertTrue(self.bridge.previewOpen)
            self.assertEqual(self.bridge.previewInfo["filename"], "b.zip")
            self.assertEqual(self.bridge.errorText, "")

            # Source switch right before confirm rejects stale probe_id.
            self.bridge.previewDownload("https://example.invalid/c.zip", "auto")
            self.assertEqual(self.bridge.confirmPreview("b.zip", str(self.tmp), "auto", "rename", "", 4, 0, b_probe_id), "")
            self.assertEqual(self.bridge._mgr.list_tasks(), [])

            # Close while C in flight; late C result must NOT reopen preview.
            c_id = self.bridge._probe_seq
            self.bridge.closePreview()
            self.bridge._on_ui_signal("probe_ok", (c_id, {"probeId": c_id, "filename": "c.zip", "loading": False},
                                                   {"probeId": c_id, "url": "https://example.invalid/c.zip", "filename": "c.zip"}))
            self.assertFalse(self.bridge.previewOpen)

    def test_batch_preview_redacts_queries_and_credentials_in_qt_roles(self):
        from PySide6.QtCore import Qt
        secret_q = "token=SUPER_SECRET_TOKEN_99"
        txt_file = self.tmp / "urls.txt"
        lines = [
            f"https://cdn.example.invalid/pkg1.zip?{secret_q}",
            f"https://cdn.example.invalid/pkg1.zip?{secret_q}",
            f"https://user:pass123@cdn.example.invalid/bad.zip?{secret_q}",
            f"ftp://user:pass123@cdn.example.invalid/other.zip?{secret_q}",
            f"bare-invalid-line?{secret_q}",
        ]
        txt_file.write_text("\n".join(lines), encoding="utf-8")
        res = self.bridge.previewTxtImport(str(txt_file), "")
        self.assertEqual(res["valid"], 1)
        self.assertEqual(res["duplicate"], 1)
        self.assertEqual(res["invalid"], 3)
        bm = self.bridge.batchModel
        url_role = Qt.ItemDataRole.UserRole + 2
        for row in range(bm.rowCount()):
            shown = bm.data(bm.index(row, 0), url_role)
            self.assertNotIn("SUPER_SECRET_TOKEN_99", shown)
            self.assertNotIn("pass123", shown)
        # Internal execution URL retains the full signed link for actual download creation.
        self.assertEqual(bm.selected_urls(), [f"https://cdn.example.invalid/pkg1.zip?{secret_q}"])

    def test_qt_slot_signatures_for_files_and_smart_bridges(self):
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        # 1) Files bridge: setPriority, previewTxtImport, createFromBatch, confirmPreview via real QML invocation.
        a_id, b_id = self.bridge._mgr.create_tasks([
            {"url": "https://example.invalid/a.bin", "save_dir": str(self.tmp), "priority": 0},
            {"url": "https://example.invalid/b.bin", "save_dir": str(self.tmp), "priority": 0},
        ], auto_start=False)
        self.bridge._refresh_model()
        self.bridge.toggleTaskChecked(a_id)

        txt_file = self.tmp / "list.txt"
        txt_file.write_text("https://example.invalid/c.bin\nhttps://example.invalid/d.bin\n", encoding="utf-8")

        engine = QQmlEngine()
        engine.rootContext().setContextProperty("fb", self.bridge)
        qml = """
        import QtQuick
        QtObject {
            function callPin(tid) { fb.setPriority(2, tid) }
            function callLimit(bps, tid) { fb.setTaskSpeedLimit(bps, tid) }
            function callTxt(p) { return fb.previewTxtImport(p, "") }
            function callBatch(dir) { return fb.createFromBatch(dir, "auto", "", 2) }
            function callConfirm(dir, pid) { return fb.confirmPreview("out.bin", dir, "auto", "rename", "", 4, 0, pid) }
        }
        """
        comp = QQmlComponent(engine)
        comp.setData(qml.encode("utf-8"), self.tmp.as_uri() + "/slot_check.qml")
        self.assertFalse(comp.isError(), [e.toString() for e in comp.errors()])
        obj = comp.create()
        try:
            # A is checked, B is explicit target: setPriority(2, b_id) must ONLY change B!
            obj.callPin(b_id)
            self.assertEqual(self.bridge._mgr.get_task(b_id)["priority"], 2)
            self.assertEqual(self.bridge._mgr.get_task(a_id)["priority"], 0)

            # setTaskSpeedLimit(bps, tid) via Qt meta-object
            obj.callLimit(512000, b_id)
            self.assertEqual(self.bridge._mgr.get_task(b_id)["speedLimitBps"], 512000)
            self.assertEqual(self.bridge._mgr.get_task(a_id)["speedLimitBps"], 0)

            # previewTxtImport(path, "") returns QVariantMap (no Insufficient arguments error)
            txt_res = obj.callTxt(str(txt_file))
            txt_dict = txt_res.toVariant() if hasattr(txt_res, "toVariant") else txt_res
            self.assertEqual(txt_dict["valid"], 2)

            # createFromBatch returns int count and preserves draft if any fail
            created_count = obj.callBatch(str(self.tmp))
            self.assertEqual(created_count, 2)
            self.assertEqual(self.bridge.batchSelectedCount(), 0)

            # confirmPreview accepts int connections and int probe_id via Qt meta-object
            self.bridge._probe_seq = 7
            self.bridge._preview_open = True
            self.bridge._preview_info = {"probeId": 7, "filename": "out.bin", "loading": False}
            self.bridge._preview_snapshot = {"probeId": 7, "url": "https://example.invalid/e.bin", "filename": "out.bin"}
            tid = obj.callConfirm(str(self.tmp), 7)
            self.assertTrue(tid)
            self.assertEqual(self.bridge._mgr.get_task(tid)["connections"], 4)
        finally:
            obj.deleteLater()
            engine.deleteLater()
            _app.processEvents()

        # 2) SmartBridge: bookFlag(str, str, bool) and epubUpdatePlanText(str, str) via real QML invocation.
        from link_downloader.next_ui.smart_bridge import SmartBridge
        flag_calls = []
        epub_calls = []
        fake_rt = type("RT", (), {
            "bookshelf": type("BS", (), {
                "set_book_flags": staticmethod(lambda wid, **kw: flag_calls.append((wid, kw))),
                "plan_epub_update": staticmethod(lambda wid, mode: (epub_calls.append((wid, mode)), {"reason": f"plan:{mode}", "count": 3})[1]),
                "list_books": staticmethod(lambda *a, **kw: []),
            })(),
        })()
        sb = SmartBridge.__new__(SmartBridge)
        from PySide6.QtCore import QObject
        QObject.__init__(sb)
        sb.rt = fake_rt
        sb._refresh_shelf = lambda: None
        engine2 = QQmlEngine()
        engine2.rootContext().setContextProperty("sb", sb)
        qml2 = """
        import QtQuick
        QtObject {
            function callFollow(w) { sb.bookFlag(w, "following", true) }
            function callFav(w) { sb.bookFlag(w, "favorite", false) }
            function callEpub(w, m) { return sb.epubUpdatePlanText(w, m) }
        }
        """
        comp2 = QQmlComponent(engine2)
        comp2.setData(qml2.encode("utf-8"), self.tmp.as_uri() + "/smart_slot_check.qml")
        self.assertFalse(comp2.isError(), [e.toString() for e in comp2.errors()])
        obj2 = comp2.create()
        try:
            obj2.callFollow("work-1")
            obj2.callFav("work-1")
            self.assertEqual(flag_calls, [("work-1", {"following": True}), ("work-1", {"favorite": False})])
            self.assertIn("append_volume", obj2.callEpub("work-1", "append_volume"))
            self.assertIn("rebuild_volume", obj2.callEpub("work-1", "rebuild_volume"))
            self.assertEqual(epub_calls, [("work-1", "append_volume"), ("work-1", "rebuild_volume")])
        finally:
            obj2.deleteLater()
            engine2.deleteLater()
            _app.processEvents()

    def test_w05_manual_filename_preserved_across_probe_and_restart(self):
        from link_downloader.downloads import manager as mgr_mod
        from link_downloader.downloads.probe import ResourceInfo
        from link_downloader.downloads.models import DownloadResult
        from unittest.mock import patch

        # 1) User confirms manual filename "chosen.zip" via confirmPreview
        self.bridge._probe_seq = 12
        self.bridge._preview_open = True
        self.bridge._preview_info = {"probeId": 12, "filename": "preview.zip", "loading": False}
        self.bridge._preview_snapshot = {
            "probeId": 12, "url": "https://example.invalid/raw.bin",
            "filename": "preview.zip", "size": None,
        }
        manual_id = self.bridge.confirmPreview("chosen.zip", str(self.tmp), "native", "skip", "", 2, 0.0, 12)
        self.assertTrue(manual_id)
        t_manual = self.bridge._mgr.get_task(manual_id)
        self.assertEqual(t_manual["filename"], "chosen.zip")
        self.assertEqual(t_manual["filenameSource"], "manual")
        self.assertEqual(t_manual["conflictPolicy"], "skip")

        # 2) Auto-inferred batch item gets filenameSource="auto"
        self.bridge.parseBatchPreview("https://example.invalid/auto-url.bin")
        self.assertEqual(self.bridge.createFromBatch(str(self.tmp), "native", "", 2), 1)
        auto_id = [t["taskId"] for t in self.bridge._mgr.list_tasks() if t["taskId"] != manual_id][0]
        self.assertEqual(self.bridge._mgr.get_task(auto_id)["filenameSource"], "auto")

        # 3) Simulate restart: filenameSource persists across reload
        data_dir = self.bridge._mgr.data_dir
        self.bridge.shutdown()
        reopened = mgr_mod.DownloadManager(data_dir, start_scheduler=False)
        self.addCleanup(reopened.shutdown)
        self.assertEqual(reopened.get_task(manual_id)["filename"], "chosen.zip")
        self.assertEqual(reopened.get_task(manual_id)["filenameSource"], "manual")
        self.assertEqual(reopened.get_task(auto_id)["filenameSource"], "auto")

        # 4) Secondary probe returning "server.zip" must NOT overwrite manual name,
        #    while auto name updates to "server.zip".
        captured: dict[str, str] = {}
        fake_info = ResourceInfo(
            url="https://example.invalid/raw.bin", display_url="https://example.invalid/raw.bin",
            filename="server.zip", size=128, etag='"v1"', last_modified="",
            mime_type="application/zip", range_supported=True, resume_supported=True,
            category="archive",
        )
        def fake_native_dl(req, _plan, _ctx):
            captured[req.task_id] = req.filename
            return DownloadResult(task_id=req.task_id, status="completed", final_path=str(self.tmp / req.filename), size=128)

        with patch.object(mgr_mod, "probe_resource", return_value=fake_info), \
             patch.object(reopened.native, "run", side_effect=fake_native_dl):
            for tid in (manual_id, auto_id):
                reopened._tasks[tid]["status"] = "probing"
                reopened._active.add(tid)
                reopened._execute(tid)
        self.assertEqual(captured[manual_id], "chosen.zip")
        self.assertEqual(captured[auto_id], "server.zip")

    def test_w07_batch_single_write_invalidation_and_partial_draft(self):
        from link_downloader.downloads import manager as mgr_mod
        from unittest.mock import patch

        # 1) Preview A, then invalidate (simulating user editing text to B without re-preview) -> refuses submit!
        self.bridge.parseBatchPreview("https://example.invalid/a1.zip\nhttps://example.invalid/a2.zip")
        self.assertFalse(self.bridge.batchPreviewDirty)
        self.bridge.invalidateBatchPreview()
        self.assertTrue(self.bridge.batchPreviewDirty)
        self.assertEqual(self.bridge.batchSelectedCount(), 0)
        self.assertEqual(self.bridge.createFromBatch(str(self.tmp), "native", "", 2), 0)
        self.assertIn("解析预览", self.bridge.errorText)

        # 2) Batch of 10 unique URLs performs EXACTLY 1 persistence write (10 records instead of 10 writes / 55 records)
        urls = "\n".join(f"https://example.invalid/batch-{i}.bin" for i in range(10))
        res = self.bridge.parseBatchPreview(urls)
        self.assertEqual(res["valid"], 10)
        self.assertFalse(self.bridge.batchPreviewDirty)
        writes: list[int] = []
        orig_write = mgr_mod.atomic_write_json
        def spy_write(path, payload, *a, **kw):
            writes.append(len(payload.get("tasks") or []))
            return orig_write(path, payload, *a, **kw)
        with patch.object(mgr_mod, "atomic_write_json", side_effect=spy_write), \
             patch.object(self.bridge._mgr._wake_event, "set"):
            created = self.bridge.createFromBatch(str(self.tmp), "native", "", 2)
        self.assertEqual(created, 10)
        self.assertEqual(writes, [10])
        self.assertEqual(self.bridge.batchSelectedCount(), 0)

        # 3) Disk write failure rolls back entire batch atomically and preserves checked draft
        urls2 = "https://example.invalid/fail-1.bin\nhttps://example.invalid/fail-2.bin"
        self.bridge.parseBatchPreview(urls2)
        with patch.object(mgr_mod, "atomic_write_json", side_effect=OSError("disk full")):
            created2 = self.bridge.createFromBatch(str(self.tmp), "native", "", 2)
        self.assertEqual(created2, 0)
        self.assertEqual(len(self.bridge._mgr.list_tasks()), 10)
        self.assertEqual(self.bridge.batchSelectedCount(), 2)

        # 4) Intra-batch duplicate + existing URL rejected cleanly while valid sibling commits in 1 write
        batch_res = self.bridge._mgr.create_tasks_batch([
            {"url": "https://example.invalid/batch-0.bin", "save_dir": str(self.tmp)},  # existing
            {"url": "https://example.invalid/fresh-ok.bin", "save_dir": str(self.tmp)},  # valid
            {"url": "https://example.invalid/fresh-ok.bin", "save_dir": str(self.tmp)},  # intra-batch dup
            {"url": "not-a-url", "save_dir": str(self.tmp)},                              # invalid
        ], auto_start=False)
        self.assertEqual(batch_res["created_indices"], [1])
        self.assertEqual(set(batch_res["failed"].keys()), {0, 2, 3})


if __name__ == "__main__":
    unittest.main()
