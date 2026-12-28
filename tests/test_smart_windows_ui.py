"""Windows S08 offscreen UI acceptance for SmartWorkspace (QT_QPA_PLATFORM=offscreen).

Generates synthetic-only library files inside .tmp and saves representative
screenshots under build/smart-library/windows-ui/. Never touches real user dirs.
"""
from __future__ import annotations

import os
import time
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QSG_RHI_BACKEND", "software")
os.environ.setdefault("QML_DISABLE_DISK_CACHE", "1")

from PySide6.QtCore import QCoreApplication, QObject, Qt
from PySide6.QtGui import QFont, QFontDatabase, QImage
from PySide6.QtQuick import QQuickItem, QQuickWindow
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.app import create_production_engine
from link_downloader.smartlib.ingest import Ingester
from link_downloader.smartlib.identity import resource_identity

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".tmp" / "smart-library-ui"
SHOTS = ROOT / "build" / "smart-library" / "windows-ui"


def load_cjk_font(app: QApplication) -> None:
    for font_path in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf",
                      "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/Deng.ttf"):
        if Path(font_path).exists():
            fid = QFontDatabase.addApplicationFont(font_path)
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                app.setFont(QFont(fams[0], 10))
                return


class SmartWindowsUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TMP.mkdir(parents=True, exist_ok=True)
        SHOTS.mkdir(parents=True, exist_ok=True)
        cls.app = QApplication.instance() or QApplication([])
        load_cjk_font(cls.app)

    def test_smart_workspace_routes_and_screenshots(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir=TMP) as td:
            data_dir = Path(td)
            engine, ctrl, win, provider, warnings = create_production_engine(
                data_dir=data_dir, start_engine=False, enable_preview_jobs=False,
                forced_render_tier="safe", theme_tier="night", width=1280, height=880,
                hide_offscreen_window=True,
                desktop_options={"tray_available": lambda: False, "hotkey_supported": lambda: False,
                                 "onboarding_enabled": False, "onboarding_fresh": False},
            )
            try:
                self.assertTrue(engine.rootObjects())
                sb = ctrl.smartBridge
                self.assertIsNotNone(sb)

                # Seed synthetic media files (NOT user files; explicitly labelled in test data).
                media_dir = data_dir / "synthetic_media"
                media_dir.mkdir(parents=True, exist_ok=True)
                ing = Ingester(sb.rt.store)
                samples = [
                    ("bilibili", "BVTEST01", 1, "示例番剧 第1话", "up-main", 1080, "video", ".mp4"),
                    ("bilibili", "BVTEST01", 2, "示例番剧 第2话", "up-main", 1080, "video", ".mp4"),
                    ("bilibili", "BVTEST01", 3, "示例番剧 第3话", "up-main", 1080, "video", ".mp4"),
                    ("douyin", "DY9988", 1, "手机拍摄的风景", "摄影作者", 720, "video", ".mp4"),
                    ("local_music", "TRK01", 0, "轻音乐 午后", "乐队A", 0, "audio", ".mp3"),
                    ("local_music", "TRK02", 0, "夜行钢琴曲", "乐队A", 0, "audio", ".flac"),
                    ("gallery_x", "G-100", 1, "插画集 封面", "画师M", 0, "image", ".png"),
                    ("mangadex", "comic-alpha", 1, "异世界漫旅 第01话", "漫画家N", 0, "comic", ".cbz"),
                    ("mangadex", "comic-alpha", 2, "异世界漫旅 第02话", "漫画家N", 0, "comic", ".cbz"),
                    ("pan123", "PAN-5", 0, "离线安装包镜像.iso", "", 0, "pan", ".iso"),
                    ("web", "FILE-9", 0, "项目资料归档.zip", "", 0, "file", ".zip"),
                ]
                ids = []
                for src, wk, part, title, author, q, ct, ext in samples:
                    f = media_dir / f"{wk}-{part}{ext}"
                    if ext == ".png":
                        from tests.comic_helpers import make_png_bytes
                        f.write_bytes(make_png_bytes(160, 200))
                    else:
                        f.write_bytes(b"synthetic-media-payload-" + title.encode("utf-8"))
                    ik = f"ch:main/c{part}" if ct == "comic" else (f"p:{part}" if part else "main")
                    ident = resource_identity(source_id=src, work_key=wk, item_key=ik, content_type=ct,
                                              title=title, work_title=title.split(" 第")[0] if " 第" in title else title,
                                              chapter_title=title if ct == "comic" else "", author=author)
                    rid, aid, st = ing.ingest_artifact_record(ident=ident, path=str(f), quality=q or None, verified=True)
                    self.assertEqual(st, "ok")
                    ids.append(rid)
                # Mark episode 2 favorite + tag.
                sb.rt.store.set_favorite([ids[1]], True)
                sb.rt.store.set_tags([ids[1], ids[0]], add=["合集追更"])
                # Create a missing-file entry to demonstrate '文件异常' category.
                ing.ingest_artifact_record(
                    ident=resource_identity(source_id="bilibili", work_key="BVLOST", item_key="p:1",
                                            content_type="video", title="已丢失文件测试", author="up-lost"),
                    path=str(media_dir / "temporarily_removed.mp4"), verified=False)
                lost_f = media_dir / "temporarily_removed.mp4"
                lost_f.write_bytes(b"x" * 32)
                # Force ingest of existing then delete on disk to trigger missing on recheck.
                lost_rid, _, _ = ing.ingest_artifact_record(
                    ident=resource_identity(source_id="bilibili", work_key="BVLOST", item_key="p:1",
                                            content_type="video", title="已丢失文件测试", author="up-lost"),
                    path=str(lost_f), verified=True)
                lost_f.unlink()
                sb.rt.store.recheck_files([lost_rid])
                sb.refresh()

                # Navigate via real route API and click real NavTab objectName route-library.
                ctrl.navigate("library")
                QTest.qWait(250)
                self.assertEqual(ctrl.activeRoute, "library")
                win_obj = win
                self.assertIsNotNone(win_obj)
                ws_item = win_obj.findChild(QQuickItem, "smartWorkspace")
                self.assertIsNotNone(ws_item)
                nav_item = win_obj.findChild(QQuickItem, "navigation")
                route_item = next((c for c in nav_item.childItems() if c.objectName() == "route-library"), None)
                self.assertIsNotNone(route_item)
                self.assertTrue(route_item.isVisible())

                # 1) Grid view screenshot (with library results and detail sidebar).
                sb.selectResource(ids[0])
                QTest.qWait(150)
                self._grab(win_obj, "01_library_grid.png")
                # Switch to list view.
                sb.setViewMode("list")
                QTest.qWait(120)
                self._grab(win_obj, "02_library_list.png")
                sb.setViewMode("grid")

                # 2) Precheck view: run candidates overlapping seeded BVTEST01 parts 1,2 and new part 4.
                sb.setCategory("all")
                items = [
                    {"url": f"https://www.bilibili.com/video/BVTEST01?p={p}", "sourceId": "bilibili",
                     "workKey": "BVTEST01", "part": p, "title": f"示例番剧 第{p}话", "quality": 1080}
                    for p in (1, 2, 3, 4)
                ]
                # Seed exact matching identities for items 1..3 via URL mapping check:
                # Our seeded items used item_key p:1..3 and source work_key BVTEST01 -> identity matches URL identity.
                sb.precheckItems(items)
                QTest.qWait(100)
                ctrl_to_qml_precheck = ws_item
                # Set pageTab=1 via property (pageTab is plain QML property on SmartWorkspace root).
                self.assertIsNotNone(ctrl_to_qml_precheck)
                ctrl_to_qml_precheck.setProperty("pageTab", 1)
                QTest.qWait(120)
                self.assertEqual(sb.precheckSelectedCount, 1)  # only part 4 suggested!
                # Clear selection -> stays zero, even after filtering.
                sb.precheckClearAll()
                self.assertEqual(sb.precheckSelectedCount, 0)
                sb.setPrecheckFilter("第1话")
                self.assertEqual(sb.precheckSelectedCount, 0)
                # Batch mode missing_and_corrupt then undo to clear.
                sb.precheckUndoSelection()
                sb.precheckBatchMode("only_undownloaded")
                sb._precheck_filter = ""
                sb._apply_precheck_filter()
                self._grab(win_obj, "03_precheck_backfill.png")

                # 3) Organize preview view (dry-run preview only).
                sb.selectResource(ids[0])
                sb.previewOrganizeSelected("{作者}/{序号:03} - {标题}.{扩展名}", str(data_dir / "org_preview_target"), "author")
                self.assertGreaterEqual(sb.organizeModel.rowCount(), 1)
                ctrl_to_qml_precheck.setProperty("pageTab", 2)
                QTest.qWait(120)
                self._grab(win_obj, "04_organize_preview.png")
                # Source files were never moved during preview.
                self.assertTrue((media_dir / "BVTEST01-1.mp4").is_file())

                # 4) Bookshelf view: track synthetic comic book from DB works.
                wrow = sb.rt.store.conn.execute("SELECT source_id, work_key, title, author FROM works WHERE source_id='mangadex' LIMIT 1").fetchone()
                if wrow is not None:
                    sb.rt.bookshelf.ensure_placeholder_work(wrow["source_id"], wrow["work_key"], title=wrow["title"], author=wrow["author"], following=True)
                    # add catalog rows so downloadedCount reflects chapter receipts from library
                    cat = [
                        {"key": "main/c1", "chapterId": "c1", "groupId": "main", "title": "第01话", "order": 1, "sortIndex": 0},
                        {"key": "main/c2", "chapterId": "c2", "groupId": "main", "title": "第02话", "order": 2, "sortIndex": 1},
                        {"key": "main/c3", "chapterId": "c3", "groupId": "main", "title": "第03话", "order": 3, "sortIndex": 2},
                    ]
                    wid = sb.rt.bookshelf.ensure_placeholder_work("mangadex", wrow["work_key"])
                    import json as _j
                    with sb.rt.store.tx() as db:
                        db.execute("INSERT OR REPLACE INTO comic_catalogs VALUES(?,?,?,1,3,'{}')", (wid, _j.dumps(cat), time.time()))
                        # Note 6 columns check: comic_catalogs columns = work_id,chapters_json,fetched_at,complete,total_declared,reading_progress_json
                ctrl_to_qml_precheck.setProperty("pageTab", 3)
                QTest.qWait(120)
                self._grab(win_obj, "05_bookshelf.png")

                # 5) Subscription center view: add a baseline-only notify subscription (no network fetch triggered in test).
                # Add directly to store to avoid network DownloadJob; QML Add button network path tested separately with mock.
                sid, err = sb.rt.subscriptions.add("https://space.bilibili.com/12345678/video", mode="future_only",
                                                   action_mode="notify_only", auto_start=True, title="示例UP主投稿")
                self.assertEqual(err, "")
                sb.rt.subscriptions.apply_fetch_result(sid, {"status": "ok", "items": [
                    {"url": "https://www.bilibili.com/video/BVTEST01?p=1"}, {"url": "https://www.bilibili.com/video/BVTEST99"},
                ]})
                ctrl_to_qml_precheck.setProperty("pageTab", 4)
                QTest.qWait(120)
                self._grab(win_obj, "06_subscriptions.png")

                # 6) Presets view.
                ctrl_to_qml_precheck.setProperty("pageTab", 5)
                QTest.qWait(120)
                self.assertEqual(sb.presetModel.rowCount(), 8)
                self._grab(win_obj, "07_presets.png")

                # 7) Automation view: create 2 rules from templates, dry-run one.
                sb.createRuleFromTemplate("tpl.comic_new_cbz")
                rid2, err2 = sb.rt.automation.create_from_template("tpl.video_wifi_only")
                self.assertEqual(err2, "")
                sb.testRunRule(rid2)
                ctrl_to_qml_precheck.setProperty("pageTab", 6)
                QTest.qWait(120)
                self._grab(win_obj, "08_automation_rules.png")

                # Check zero QML warnings during the entire run.
                self.assertEqual(warnings, [], f"QML warnings detected: {warnings}")

                # Also test high-DPI 150% style compact window (960x680) does not crash.
                win_obj.resize(960, 680)
                ctrl_to_qml_precheck.setProperty("pageTab", 0)
                QTest.qWait(150)
                self._grab(win_obj, "09_library_compact_960.png")
                self.assertEqual(warnings, [], f"QML warnings on compact window: {warnings}")
            finally:
                ctrl.shutdown()
                engine.deleteLater()
                win_obj.setProperty("visible", False)
                import gc
                gc.collect()
                self.app.processEvents()
                QTest.qWait(50)

    def _grab(self, win: QQuickWindow, name: str) -> None:
        img: QImage = win.grabWindow()
        self.assertFalse(img.isNull(), f"grab failed for {name}")
        out = SHOTS / name
        self.assertTrue(img.save(str(out), "PNG"), f"save failed {out}")
        self.assertGreater(out.stat().st_size, 5000)


if __name__ == "__main__":
    unittest.main()


class SmartBridgeAsyncDeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        load_cjk_font(cls.app)

    def test_background_worker_callbacks_reach_qt_thread(self):
        """Regression: QTimer.singleShot(0) from plain Python thread never fired."""
        import tempfile
        from PySide6.QtCore import QThread
        from link_downloader.next_ui.smart_bridge import SmartBridge
        with tempfile.TemporaryDirectory(dir=TMP) as td:
            bridge = SmartBridge(Path(td))
            try:
                delivered = []
                bridge._run_worker(lambda: (QThread.currentThread() == self.app.thread(), 42), lambda payload: delivered.append(payload))
                for _ in range(100):
                    if delivered:
                        break
                    QTest.qWait(20)
                self.assertEqual(len(delivered), 1, "worker callback never delivered to Qt thread")
                self.assertEqual(delivered[0]["error"], "")
                # worker ran off main thread and result dict carried cleanly
                self.assertEqual(delivered[0]["result"], (False, 42))
            finally:
                bridge.close()

    def test_organize_stale_preview_duplicate_confirmation_and_undo(self):
        import tempfile
        from unittest.mock import patch
        from link_downloader.next_ui.smart_bridge import SmartBridge
        TMP.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TMP) as td:
            root = Path(td)
            bridge = SmartBridge(root)
            try:
                source = root / "input.mp4"
                source.write_bytes(b"fixture")
                ident = resource_identity(source_id="local", work_key="fixture", content_type="video", title="result")
                rid, _, _ = Ingester(bridge.rt.store).ingest_artifact_record(ident=ident, path=str(source))
                bridge.selectResource(rid)
                params = ("{标题}", str(root / "out"), "none")
                pending = []

                def finish():
                    fn, callback = pending.pop(0)
                    callback({"result": fn(), "error": ""})

                with patch.object(bridge, "_run_worker", side_effect=lambda fn, cb: pending.append((fn, cb))):
                    bridge.previewOrganizeSelected(*params)
                    self.assertFalse(bridge.canExecuteOrganize)
                    bridge.invalidateOrganizePreview()
                    finish()
                    self.assertFalse(bridge.canExecuteOrganize)
                    bridge.previewOrganizeSelected(*params)
                    finish()
                    self.assertTrue(bridge.canExecuteOrganize)
                    bridge.executeOrganizeConfirmed()
                    bridge.executeOrganizeConfirmed()
                    self.assertEqual(len(pending), 1)
                    finish()
                    self.assertFalse(source.exists())
                    self.assertTrue(bridge.canUndoOrganize)
                    bridge.undoOrganizeConfirmed()
                    bridge.undoOrganizeConfirmed()
                    self.assertEqual(len(pending), 1)
                    finish()
                    self.assertEqual(source.read_bytes(), b"fixture")
                    self.assertFalse(bridge.canUndoOrganize)
            finally:
                bridge.close()
