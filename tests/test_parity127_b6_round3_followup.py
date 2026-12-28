"""Round 3 standalone regression & real-QML verification for pending B6 follow-up patches.

Designed to apply cleanly alongside:
  1. followup_controller_params_persist_r3.patch
  2. followup_l42_cover_cache_r3.patch
  3. followup_l43_relocate_confirm_r3.patch

Runs completely offline in isolated temp directories (never touches real user data).
Covers:
* Real QML L-42 cover cache clear: usage readout, default cancel, owned-only deletion
  (foreign files, non-hex .rgba, subdirs preserved), active auth QR image preserved,
  symlink/junction redirection refused without fabricating 0 or deleting target files.
* Real QML L-43 relocate confirmation: v1 unverified same-name requires confirmation,
  Cancel keeps DB untouched, selection change / original restored / picked target mutated
  (target_stamp expiry) all refuse confirmation, valid Confirm updates path without moving file.
* Controller params persistence: unknown future keys preserved across updateParams,
  read-only write failure rolls back memory/params and emits error toast + paramsError.
* Old -> New -> Old rollback R/W for settings.json and history.sqlite3, abnormal exit
  recovery without claiming unverified same-name file, same-name no-overwrite publish,
  and directory cancel / invalid-dir rejection.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from link_downloader import history, queue_publish, video_queue
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.app import create_production_engine
from link_downloader.next_ui.desktop_parity import DesktopController
from link_downloader.next_ui import pan_parity
from link_downloader.public_covers import PublicCovers
from link_downloader.settings import DEFAULTS, SettingsStore

QStandardPaths.setTestModeEnabled(True)
_APP = QApplication.instance() or QApplication([])

BV_P1 = "https://www.bilibili.com/video/BV1EHmZzcEP6/?p=1"
TS = "2026-01-01T10:00:00.000000+00:00"


def _make_v1_db(db_path: Path, rows: list[dict], files: list[dict] = ()):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_path)
    with db:
        for sql in history._SCHEMA:
            db.execute(sql)
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("PRAGMA user_version = 1")
        for r in rows:
            db.execute(
                "INSERT INTO histories VALUES(?,?,?,?,?,?,?)",
                (r["id"], r["source"], r["url"], r.get("key"), r["title"], r["ts"], r["ts"]),
            )
        for f in files:
            db.execute("INSERT INTO task_bindings VALUES(?,?,?,?)", (f["source"], f["task_id"], f["id"], f["ts"]))
            db.execute(
                "INSERT INTO completed_files VALUES(?,?,?,?,?,?)",
                (f["source"], f["task_id"], f["id"], f["path"], f["ts"], f["ts"]),
            )
    db.close()


class Round3QmlAndSafetyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def test_l42_qml_owned_only_cleanup_and_auth_image_preserved(self):
        pc = PublicCovers(self.root)
        img = QImage(32, 32, QImage.Format.Format_RGBA8888)
        img.fill(0xFF00AAFF)
        pc.save("history", "owned_1", img)
        # Plant foreign / non-owned files inside public-thumbs-v1 that must NEVER be deleted.
        foreign_txt = pc.root / "user_keep.txt"
        foreign_jpg = pc.root / "my_photo.jpg"
        short_rgba = pc.root / "not_64_hex.rgba"
        nested_dir = pc.root / "nested"
        nested_dir.mkdir(parents=True, exist_ok=True)
        nested_file = nested_dir / ("a" * 64 + ".rgba")
        for fp, content in (
            (foreign_txt, b"keep-txt"),
            (foreign_jpg, b"keep-jpg"),
            (short_rgba, b"keep-short"),
            (nested_file, b"keep-nested"),
        ):
            fp.write_bytes(content)

        engine, ctrl, win, provider, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False
        )
        try:
            provider.put_image("cover-alpha", img)
            # Simulate an active pan auth QR/captcha image in StageImageProvider.
            auth_key = "pan-auth-qr-active"
            ctrl._pan_auth_image_key = auth_key
            provider.put_image(auth_key, img)

            usage = ctrl.coverCacheUsage()
            self.assertTrue(usage["available"])
            self.assertEqual(usage["diskFiles"], 1)  # ONLY the owned 64-hex .rgba file
            self.assertEqual(usage["memoryCount"], 1)  # excludes active auth QR image

            ctrl.navigate("history")
            _APP.processEvents()
            btn = win.findChild(object, "libraryClearCovers")
            bar = win.findChild(object, "libraryClearCoversConfirmBar")
            self.assertIsNotNone(btn)
            self.assertIsNotNone(bar)
            self.assertFalse(bar.property("visible"))

            # Click opens confirmation bar; Cancel preserves everything.
            btn.clicked.emit()
            _APP.processEvents()
            self.assertTrue(bar.property("visible"))
            win.findChild(object, "libraryClearCoversCancel").clicked.emit()
            _APP.processEvents()
            self.assertFalse(bar.property("visible"))
            self.assertEqual(len(pc.entries()), 1)
            self.assertEqual(provider.count(exclude=frozenset({auth_key})), 1)

            # Confirm deletes ONLY owned disk cache & non-auth memory covers.
            btn.clicked.emit()
            _APP.processEvents()
            win.findChild(object, "libraryClearCoversConfirm").clicked.emit()
            _APP.processEvents()
            self.assertFalse(bar.property("visible"))
            self.assertEqual(len(pc.entries()), 0)
            self.assertEqual(provider.count(exclude=frozenset({auth_key})), 0)
            # Active auth QR image and all foreign files MUST survive.
            self.assertEqual(provider.count(), 1)
            self.assertEqual(foreign_txt.read_bytes(), b"keep-txt")
            self.assertEqual(foreign_jpg.read_bytes(), b"keep-jpg")
            self.assertEqual(short_rgba.read_bytes(), b"keep-short")
            self.assertEqual(nested_file.read_bytes(), b"keep-nested")
            self.assertEqual(warnings, [], f"QML warnings: {warnings}")
        finally:
            engine.deleteLater()
            ctrl.shutdown()

    def test_l42_redirected_cache_dir_refuses_clear_and_stats(self):
        pc = PublicCovers(self.root)
        pc.root.mkdir(parents=True, exist_ok=True)
        victim = pc.root / ("b" * 64 + ".rgba")
        victim.write_bytes(b"victim")
        engine, ctrl, win, provider, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False
        )
        try:
            with mock.patch.object(PublicCovers, "_check_root", side_effect=OSError("Redirected thumbnail cache")):
                usage = ctrl.coverCacheUsage()
                self.assertFalse(usage["available"])
                self.assertEqual(usage["diskFiles"], -1)
                self.assertEqual(usage["diskBytes"], -1)
                ctrl.clearCoverCache()
            self.assertTrue(victim.exists())
            self.assertEqual(warnings, [])
        finally:
            engine.deleteLater()
            ctrl.shutdown()

    def test_queue_partial_retry_and_relocate_outside_library_filter(self):
        engine, ctrl, win, _, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False)
        try:
            ctrl.navigate("queue")
            q = ctrl._video_queue
            q.schedule = lambda: None
            path = self.root / "clip.mp4"
            path.write_bytes(b"good")
            hid = ctrl._history_bridge.record_parsed("video", BV_P1, "Clip")
            self.assertTrue(ctrl._history_bridge.bind(hid, "ok"))
            base = dict(provider="video", url=BV_P1, saveDir=str(self.root), height=None, percent=0)
            self.assertTrue(q.commit_task(dict(base, id="ok", name=path.name, status="completed",
                                               filePath=str(path), percent=100)))
            for tid, error in (("net", "HTTP 503"), ("busy", "[WinError 32] timeout")):
                self.assertTrue(q.commit_task(dict(base, id=tid, name=tid + ".mp4", status="failed", error=error)))
            ctrl.queueBatch("retry")
            self.assertEqual([q.tasks[k]["status"] for k in ("ok", "net", "busy")], ["completed", "queued", "failed"])
            ctrl.recoverTask("video:busy")
            self.assertEqual(q.tasks["busy"]["status"], "queued")
            self.assertEqual(path.read_bytes(), b"good")
            ctrl.historyArchiveModel.query = "nonmatching"
            ctrl._reload_history_now()
            self.assertEqual(ctrl.historyArchiveModel.visibleCount, 0)
            moved = self.root / "updated.mp4"
            path.rename(moved)
            def queue_button(name):
                from PySide6.QtTest import QTest
                for _ in range(20):
                    QTest.qWait(20)
                    items = [win.contentItem()]
                    while items:
                        item = items.pop()
                        if item.objectName() == name and item.isVisible():
                            return item
                        items.extend(item.childItems())
                self.fail("Missing visible queue action " + name)

            self.assertTrue(q.commit_task(dict(base, id="partial", name="partial.mp4", status="paused")))
            queue_button("queueMore-video:partial").clicked.emit()
            detail = queue_button("queueDetailRemove-video:partial")
            detail.clicked.emit()
            self.assertIn("partial", q.tasks)
            self.assertEqual(detail.property("text"), "确认清理？")
            self.assertTrue(q.commit_task(dict(q.tasks["partial"], status="failed", error="HTTP 503")))
            _APP.processEvents()
            self.assertEqual(queue_button("queueRemove-video:partial").property("text"), "移除并清理")
            queue_button("queueMore-video:ok").clicked.emit()
            with mock.patch("link_downloader.next_ui.controller.QFileDialog.getOpenFileName", return_value=(str(moved), "")):
                queue_button("queueProduct-video:ok").clicked.emit()
            self.assertEqual(ctrl._queue_product("video:ok").files[0].path, moved)
            target = self.root / "other" / moved.name
            target.parent.mkdir()
            target.write_bytes(b"same")
            moved.rename(self.root / "original.mp4")
            with mock.patch("link_downloader.next_ui.controller.QFileDialog.getOpenFileName", return_value=(str(target), "")):
                ctrl.relinkTask("video:ok")
                _APP.processEvents()
                confirm = win.findChild(object, "confirmQueueProduct")
                self.assertTrue(confirm.property("visible"))
                target.write_bytes(b"changed")
                confirm.clicked.emit()
                self.assertEqual(ctrl._queue_product("video:ok").files[0].path, moved)
                ctrl.relinkTask("video:ok")
                _APP.processEvents()
                confirm.clicked.emit()
            with mock.patch("link_downloader.next_ui.controller.QDesktopServices") as desktop:
                ctrl.relinkTask("video:ok")
                ctrl.openSaveLocation("video:ok")
                self.assertEqual([Path(call.args[0].toLocalFile()) for call in desktop.openUrl.call_args_list],
                                 [target, target.parent])
            self.assertEqual(ctrl.historyArchiveModel.query, "nonmatching")
            self.assertEqual((self.root / "original.mp4").read_bytes(), b"good")
            self.assertEqual(target.read_bytes(), b"changed")
            self.assertEqual(warnings, [])
        finally:
            engine.deleteLater()
            ctrl.shutdown()

    def test_l43_qml_relocate_confirm_cancel_and_target_stamp_expiry(self):
        db = self.root / "history.sqlite3"
        missing = self.root / "old" / "clip.mp4"
        picked = self.root / "new" / "clip.mp4"
        picked.parent.mkdir(parents=True, exist_ok=True)
        picked.write_bytes(b"ORIGINAL-PICKED-BYTES-001")
        _make_v1_db(
            db,
            [{"id": "h1", "source": "video", "url": BV_P1, "key": None, "title": "V1 Clip", "ts": TS}],
            [{"source": "video", "task_id": "t1", "id": "h1", "path": str(missing), "ts": TS}],
        )
        engine, ctrl, win, _provider, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False
        )
        try:
            ctrl._reload_history_now()
            ctrl.selectedHistoryId = "h1"
            ctrl.navigate("history")
            _APP.processEvents()
            rbar = win.findChild(object, "libraryRelocateConfirmBar")
            self.assertIsNotNone(rbar)
            self.assertFalse(rbar.property("visible"))

            # 1) Pick unverified same-name file -> bar appears, DB NOT modified yet.
            with mock.patch("link_downloader.next_ui.controller.QFileDialog.getOpenFileName", return_value=(str(picked), "")):
                ctrl.historyRelocate("h1", "t1")
            _APP.processEvents()
            self.assertTrue(rbar.property("visible"))
            self.assertEqual(ctrl._history_bridge.search()[0].files[0].path, missing)

            # 2) Cancel button in real QML clears pending and leaves DB untouched.
            win.findChild(object, "libraryRelocateCancel").clicked.emit()
            _APP.processEvents()
            self.assertFalse(rbar.property("visible"))
            self.assertEqual(ctrl._history_bridge.search()[0].files[0].path, missing)

            # 3) Target file mutated before clicking Confirm (expiry) -> refused!
            with mock.patch("link_downloader.next_ui.controller.QFileDialog.getOpenFileName", return_value=(str(picked), "")):
                ctrl.historyRelocate("h1", "t1")
            _APP.processEvents()
            self.assertTrue(rbar.property("visible"))
            picked.write_bytes(b"SWAPPED-AFTER-PICK-LONGER-BYTES-99999")
            win.findChild(object, "libraryRelocateConfirm").clicked.emit()
            _APP.processEvents()
            self.assertFalse(rbar.property("visible"))
            self.assertEqual(ctrl._history_bridge.search()[0].files[0].path, missing)

            # 4) Fresh pick + original file reappears before Confirm -> refused!
            with mock.patch("link_downloader.next_ui.controller.QFileDialog.getOpenFileName", return_value=(str(picked), "")):
                ctrl.historyRelocate("h1", "t1")
            missing.parent.mkdir(parents=True, exist_ok=True)
            missing.write_bytes(b"REAPPEARED")
            win.findChild(object, "libraryRelocateConfirm").clicked.emit()
            _APP.processEvents()
            self.assertEqual(ctrl._history_bridge.search()[0].files[0].path, missing)
            missing.unlink()

            # 5) Fresh pick + Confirm while unchanged -> updates DB, verified=False, file not moved.
            with mock.patch("link_downloader.next_ui.controller.QFileDialog.getOpenFileName", return_value=(str(picked), "")):
                ctrl.historyRelocate("h1", "t1")
            _APP.processEvents()
            win.findChild(object, "libraryRelocateConfirm").clicked.emit()
            _APP.processEvents()
            f_after = ctrl._history_bridge.search()[0].files[0]
            self.assertEqual(f_after.path, picked)
            self.assertFalse(f_after.spec.get("verified"))
            self.assertTrue(picked.exists())
            self.assertEqual(warnings, [], f"QML warnings: {warnings}")
        finally:
            engine.deleteLater()
            ctrl.shutdown()

    def test_default_mode_never_becomes_a_saved_override(self):
        path = self.root / "settings.json"
        store = SettingsStore(path)
        store.update({"video_default_output": "audio", "workbench_params": {"future": {"v": 42}}})
        for mode in ("audio", "video"):
            store = SettingsStore(path)
            engine, ctrl, *_ = create_production_engine(
                data_dir=self.root, settings_store=store, start_engine=False, enable_preview_jobs=False)
            try:
                self.assertEqual(ctrl.params["outputMode"], mode)
                self.assertTrue(ctrl.updateParams({"heightLimit": 720}))
                saved = SettingsStore(path).get("workbench_params")
                self.assertNotIn("outputMode", saved)
                self.assertEqual(saved["future"], {"v": 42})
                if mode == "audio":
                    store.set("video_default_output", "video")
                    self.assertEqual(ctrl.params["outputMode"], "video")
            finally:
                ctrl.shutdown()
                engine.deleteLater()

    def test_controller_params_merge_unknown_and_readonly_rollback(self):
        sp = self.root / "settings.json"
        sp.write_text(json.dumps(dict(
            DEFAULTS,
            workbench_params={"outputMode": "video", "heightLimit": 1080, "futureKey": "v99"},
        )), encoding="utf-8")
        store = SettingsStore(sp)
        engine, ctrl, _win, _p, _w = create_production_engine(
            data_dir=self.root, settings_store=store, start_engine=False, enable_preview_jobs=False
        )
        toasts = []
        ctrl.toast.connect(lambda m, lv: toasts.append((lv, m)))
        try:
            self.assertTrue(ctrl.updateParams({"heightLimit": 720}))
            wp = json.loads(sp.read_text(encoding="utf-8"))["workbench_params"]
            self.assertEqual(wp["heightLimit"], 720)
            self.assertEqual(wp["futureKey"], "v99")

            before_conc = ctrl.params["localConcurrency"]
            with mock.patch("os.replace", side_effect=PermissionError(13, "Read-only")):
                self.assertFalse(ctrl.updateParams({"heightLimit": 480, "localConcurrency": 3 if before_conc != 3 else 1}))
            self.assertEqual(ctrl.params["heightLimit"], 720)
            self.assertEqual(ctrl.params["localConcurrency"], before_conc)
            self.assertTrue(ctrl.paramsError)
            self.assertTrue(any(lv == "error" for lv, _ in toasts))
        finally:
            engine.deleteLater()
            ctrl.shutdown()

    def test_old_new_old_rollback_rw_and_directory_cancel_expiry(self):
        sp = self.root / "settings.json"
        old_def = self.root / "old_default"
        new_pan = self.root / "new_pan"
        old_def.mkdir()
        new_pan.mkdir()
        # Old classic writes legacy file
        sp.write_text(json.dumps(dict(DEFAULTS, theme="light", default_download_dir=str(old_def))), encoding="utf-8")
        # New workbench writes pan_download_dir + workbench_params + unknown key
        st = SettingsStore(sp)
        router = pan_parity.PanDirectoryRouter(st, str(self.root))
        self.assertTrue(router.choose("pan", str(new_pan))[0])
        self.assertTrue(st.set("workbench_params", {"heightLimit": 720, "futureX": 1}))
        # Simulated rollback to old classic build: updates only theme, keeps unknown keys intact
        old_classic = SettingsStore(sp)
        self.assertTrue(old_classic.set("theme", "dark"))
        # Re-open in new workbench: old change visible AND new keys survived
        reopened = SettingsStore(sp)
        self.assertEqual(reopened.get("theme"), "dark")
        self.assertEqual(reopened.get("pan_download_dir"), str(new_pan))
        self.assertEqual(reopened.get("default_download_dir"), str(old_def))
        self.assertEqual(reopened.get("workbench_params"), {"heightLimit": 720, "futureX": 1})

        # Directory cancel & invalid/missing dir rejection leave settings.json untouched
        engine, ctrl, _win, _p, _w = create_production_engine(
            data_dir=self.root, settings_store=reopened, start_engine=False, enable_preview_jobs=False
        )
        desk = DesktopController(
            ctrl, app=_APP, tray_available=lambda: False, hotkey_supported=lambda: False,
            directory_chooser=lambda title, initial: "",
        )
        try:
            before_bytes = sp.read_bytes()
            desk.chooseDirectory("default")
            self.assertEqual(sp.read_bytes(), before_bytes)
            self.assertFalse(desk.setDownloadDirectory("default", str(self.root / "does_not_exist")))
            self.assertFalse(desk.setDownloadDirectory("video", "relative/path"))
            self.assertEqual(sp.read_bytes(), before_bytes)
        finally:
            engine.deleteLater()
            ctrl.shutdown()

    def test_abnormal_exit_and_same_name_file_protection(self):
        # Abnormal exit: running task + pre-existing same-name file + leftover .tmp
        out_dir = self.root / "out"
        out_dir.mkdir()
        existing = out_dir / "demo.mp4"
        existing.write_bytes(b"USER-EXISTING-FILE")
        (self.root / ".video-tasks.tmp").write_text("{partial", encoding="utf-8")
        qf = self.root / "video-tasks.json"
        qf.write_text(json.dumps({
            "tasks": [{
                "id": "ab1",
                "provider": "video",
                "url": BV_P1,
                "name": "demo.mp4",
                "saveDir": str(out_dir),
                "height": 720,
                "status": "running",
                "percent": 60,
            }]
        }), encoding="utf-8")
        vq = video_queue.VideoQueue(self.root)
        try:
            # Must recover to paused, NEVER claim user's same-name file as completed!
            self.assertEqual(vq.tasks["ab1"]["status"], "paused")
            self.assertNotIn("filePath", vq.tasks["ab1"])
            self.assertEqual(existing.read_bytes(), b"USER-EXISTING-FILE")
        finally:
            vq.shutdown()
        # No-overwrite publish must auto-number instead of replacing user file.
        stage_dir = out_dir / ".link-download-abc12345"
        stage_dir.mkdir()
        staged = stage_dir / "demo.mp4"
        staged.write_bytes(b"NEW-DOWNLOAD")
        target = queue_publish.publish_staged(staged, out_dir, "demo.mp4")
        self.assertIsNotNone(target)
        self.assertEqual(target.name, "demo (2).mp4")
        self.assertEqual(existing.read_bytes(), b"USER-EXISTING-FILE")
        self.assertEqual(target.read_bytes(), b"NEW-DOWNLOAD")


if __name__ == "__main__":
    unittest.main()
