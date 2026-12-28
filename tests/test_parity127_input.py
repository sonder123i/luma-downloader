"""B3 keyboard & input-boundary regressions (parity127 batch 3).

Offline only: every run redirects TEMP/HOME/APPDATA/Qt caches below
``.tmp/parity127/B3键盘与批量输入/work/tests`` before PySide6 is imported; no
real desktop, account, clipboard, network, download folder or user profile is
touched.  Upstream v2.9.2 (commit 3347acc5, GPL-3.0) was read for comparison
only; no upstream code is copied.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUP_WORK = ROOT / ".tmp" / "parity127" / "B3键盘与批量输入" / "work" / "tests"
for _sub in ("tmp", "home", "appdata", "localappdata", "xdg_config", "xdg_cache", "downloads"):
    (GROUP_WORK / _sub).mkdir(parents=True, exist_ok=True)
os.environ.update({
    "TEMP": str(GROUP_WORK / "tmp"),
    "TMP": str(GROUP_WORK / "tmp"),
    "HOME": str(GROUP_WORK / "home"),
    "USERPROFILE": str(GROUP_WORK / "home"),
    "APPDATA": str(GROUP_WORK / "appdata"),
    "LOCALAPPDATA": str(GROUP_WORK / "localappdata"),
    "XDG_CONFIG_HOME": str(GROUP_WORK / "xdg_config"),
    "XDG_CACHE_HOME": str(GROUP_WORK / "xdg_cache"),
    "QT_QPA_PLATFORM": "offscreen",
    "QT_QUICK_CONTROLS_STYLE": "Basic",
    "QML_DISABLE_DISK_CACHE": "1",
    "QT_DISABLE_SHADER_CACHE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONNOUSERSITE": "1",
    "NO_PROXY": "127.0.0.1,localhost,::1",
})
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, QStandardPaths, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

QStandardPaths.setTestModeEnabled(True)

from link_downloader.next_ui import input_parity  # noqa: E402
from link_downloader.next_ui.controller import RealStageController  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

VIDEO_A = "https://www.bilibili.com/video/BV1KbdA00001/"
VIDEO_B = "https://www.bilibili.com/video/BV1KbdB00002/"
BAIDU = "https://pan.baidu.com/s/1kbdFixture01"
WEB_PAGE = "https://example.org/watch?v=kbd"


class _NoopWorker(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False

    def start(self, *args, **kwargs):
        self.active = True

    def cancel(self):
        self.active = False


def _app():
    return QApplication.instance() or QApplication(["parity127-b3"])


def _pump(seconds: float = 0.03) -> None:
    a = _app()
    end = time.time() + seconds
    while time.time() < end:
        a.processEvents()
        time.sleep(0.004)


def _entry(key, *, source="video", mode="single", subs=None, can=True, status="ready", line=1):
    return {
        "entryKey": key, "line": line, "source": source, "sourceLabel": source,
        "displayHost": "bilibili.com", "title": f"条目 {key}", "subtitle": "",
        "status": status, "statusText": "", "statusLevel": "success", "issueCode": "",
        "mode": mode, "cardKind": "poster", "coverState": "empty", "coverKey": "",
        "accentRole": "src-video", "durationMs": 60000, "isLive": False,
        "platform": "哔哩哔哩", "author": "UP", "published": "", "qualities": [{"value": 720}],
        "audioStreams": [], "audioAvailable": True, "lockedQualities": [],
        "partCount": 0, "collectionCount": 0, "selectedCount": 0, "selectionSummary": "",
        "subItems": subs or [], "passwordState": "", "passwordLabel": "",
        "canEnqueue": can, "canReopen": False, "historyId": "", "updatedAtMs": 0,
        "active": False,
    }


def _sub(key, number, *, checked=False, selectable=True, state="idle", current=False):
    return {"itemKey": key, "number": number, "group": "默认", "title": f"第 {number} 集",
            "durationMs": 1000, "sizeBytes": -1, "mediaKind": "video", "current": current,
            "checked": checked, "selectable": selectable, "state": state}


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def make(self):
        holder = tempfile.TemporaryDirectory(dir=str(GROUP_WORK / "tmp"), prefix="b3-")
        self.addCleanup(holder.cleanup)
        base = Path(holder.name)
        data, dl = base / "data", base / "downloads"
        data.mkdir(parents=True)
        dl.mkdir(parents=True)
        store = SettingsStore(data / "settings.json")
        store.set("default_download_dir", str(dl))
        store.set("video_download_dir", str(dl))
        worker = _NoopWorker()
        vq = VideoQueue(data, worker=worker, web_worker=worker)
        ctrl = RealStageController(data_dir=data, settings_store=store, video_queue=vq,
                                   start_engine=False, enable_preview_jobs=False)
        ctrl.updateParams({"saveDirectory": str(dl)})
        self._queues = getattr(self, "_queues", {})
        self._queues[id(ctrl)] = vq
        return ctrl, vq, base

    def close(self, ctrl):
        vq = self._queues.pop(id(ctrl), None)
        try:
            ctrl.shutdown()
        finally:
            if vq is not None and vq.active:
                vq.active.clear()
                try:
                    vq.lock.unlock()
                except Exception:
                    pass
            _pump(0.01)


class TestInputHelpers(unittest.TestCase):
    def test_web_page_reasons_never_claim_dedicated_links(self):
        self.assertEqual(input_parity.web_page_problem(VIDEO_A), "")
        self.assertEqual(input_parity.web_page_problem(WEB_PAGE), "")
        self.assertIn("短视频分享链接", input_parity.web_page_problem("https://v.douyin.com/AbCdEf/"))
        self.assertIn("专用集合页面",
                      input_parity.web_page_problem("https://www.youtube.com/playlist?list=PL0123456789abcdefABCDEF"))
        self.assertIn("小红书笔记", input_parity.web_page_problem(
            "https://www.xiaohongshu.com/explore/0123456789abcdef01234567"))
        self.assertIn("X 帖子", input_parity.web_page_problem("https://x.com/user/status/0123456789012345678"))
        self.assertIn("Instagram 帖子", input_parity.web_page_problem("https://www.instagram.com/p/AbCdEf12345/"))
        self.assertTrue(input_parity.web_page_problem(""))
        self.assertTrue(input_parity.web_page_problem("not a url"))

    def test_handle_drop_accepts_only_local_paths_and_classifies(self):
        with tempfile.TemporaryDirectory(dir=str(GROUP_WORK / "tmp")) as td:
            base = Path(td)
            txt = base / "链接.txt"
            txt.write_text(f"{VIDEO_A}\n{BAIDU} 提取码 ab12\n", encoding="utf-8")
            bad = base / "坏.png"
            bad.write_bytes(b"not an image")
            # Minimal valid v1 torrent: 1 file of 1 byte, one 20-byte piece hash.
            torrent = base / "sample.torrent"
            torrent.write_bytes(b"d4:infod6:lengthi1e4:name1:a12:piece lengthi16384e6:pieces20:" + b"0" * 20 + b"ee")
            v2 = base / "v2.torrent"
            v2.write_bytes(b"d4:infod5:metav2:metaee")
            res = input_parity.handle_drop([str(txt), str(bad), "https://example.org/x", r"\\srv\share\x.txt"], "纯文本")
            self.assertTrue(VIDEO_A in res["text"] and BAIDU in res["text"] and "纯文本" in res["text"])
            # bad image + URL + UNC path are each reported, never read.
            self.assertEqual(len(res["errors"]), 3, res["errors"])
            self.assertEqual(res["torrents"], [])
            res2 = input_parity.handle_drop([str(torrent), str(v2)])
            self.assertEqual(res2["torrents"], [str(torrent)])
            self.assertEqual(len(res2["errors"]), 1)
            message, toasts = input_parity.summarize_import(res2)
            self.assertIn("种子", message)
            self.assertTrue(all("ab12" not in t["text"] for t in toasts))
            empty = input_parity.handle_drop([], "")
            self.assertEqual(empty["text"], "")
            self.assertTrue(input_parity.summarize_import(empty)[1])


class TestControllerKeys(_Base):
    def test_results_movement_space_return_and_multiline_cursor(self):
        ctrl, vq, _ = self.make()
        toasts = []
        ctrl.toast.connect(lambda t, l="info": toasts.append((t, l)))
        try:
            ctrl.submitMixedText(f"{VIDEO_A}\n{VIDEO_B}\n{BAIDU}\nnot a link")
            self.assertEqual(ctrl.parsedEntriesModel.count, 4)
            self.assertEqual(ctrl.focusRegion, "results")
            first = ctrl.selectedEntryKey
            self.assertTrue(ctrl.handleKey("Down", ""))
            second = ctrl.selectedEntryKey
            self.assertNotEqual(first, second)
            self.assertTrue(ctrl.handleKey("Up", ""))
            self.assertEqual(ctrl.selectedEntryKey, first)
            ctrl.handleKey("Up", "")
            self.assertEqual(ctrl.selectedEntryKey, first)  # clamped at top
            # Single entries have no sub-items: Space must not enqueue or toast.
            n_tasks = len(vq.tasks)
            self.assertTrue(ctrl.handleKey("Space", ""))
            self.assertEqual(len(vq.tasks), n_tasks)
            # Return on the issue row does nothing; on a share row it never enqueues.
            ctrl.activateEntry([e["entryKey"] for e in ctrl.parsedEntriesModel.all_entries() if e["status"] == "issue"][0])
            self.assertTrue(ctrl.handleKey("Return", ""))
            self.assertEqual(len(vq.tasks), n_tasks)
        finally:
            self.close(ctrl)

    def test_episode_cursor_moves_and_space_toggles_only_on_space(self):
        ctrl, vq, _ = self.make()
        try:
            subs = [_sub("season:1", 1, current=True), _sub("season:2", 2), _sub("season:3", 3),
                    _sub("season:4", 4), _sub("season:5", 5, selectable=False)]
            ctrl._private_urls["k"] = VIDEO_A
            entries = [_entry("k", mode="collection", subs=subs)]
            ctrl._parsed_model.load_entries(entries, selected_key="k")
            ctrl._selected_entry_key = "k"
            ctrl._parsed_model.set_active_key("k")
            ctrl.activateEntry("k")
            ctrl._sync_param_options_for_entry("k")
            ctrl.setFocusRegion("results")
            self.assertEqual(ctrl.episodeKeyboardKey, "season:1")
            self.assertTrue(ctrl.handleKey("Right", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:2")
            self.assertFalse(ctrl._parsed_model.get_entry("k")["subItems"][1]["checked"])
            self.assertTrue(ctrl.handleKey("Space", ""))
            row = ctrl._parsed_model.get_entry("k")
            self.assertTrue(row["subItems"][1]["checked"])
            self.assertFalse(row["subItems"][0]["checked"])
            self.assertEqual(ctrl.episodeKeyboardKey, "season:2")
            self.assertTrue(ctrl.handleKey("End", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:5")
            # Unselectable cursor item rejects Space.
            ctrl.handleKey("Space", "")
            self.assertFalse(ctrl._parsed_model.get_entry("k")["subItems"][4]["checked"])
            self.assertTrue(ctrl.handleKey("Home", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:1")
            self.assertTrue(ctrl.handleKey("Down", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:5")
            self.assertTrue(ctrl.handleKey("Up", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:1")
            self.assertTrue(ctrl.handleKey("PageDown", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:5")
            self.assertTrue(ctrl.handleKey("PageUp", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:1")
            self.assertTrue(ctrl.handleKey("Left", ""))
            self.assertEqual(ctrl.episodeKeyboardKey, "season:1")  # clamped
        finally:
            self.close(ctrl)

    def test_escape_layers_order_settings_auth_inspector_island_dock_and_never_quits(self):
        ctrl, vq, _ = self.make()
        try:
            ctrl.commandDockExpanded = True
            ctrl.setIslandExpanded(True)
            ctrl.setInspectorOpen(True)  # opens the pod (and collapses the island)
            ctrl.openSettings()
            self.assertTrue(ctrl.handleKey("Escape", ""))
            self.assertFalse(ctrl.settingsOpen)
            self.assertTrue(ctrl.inspectorOpen and ctrl.commandDockExpanded)
            self.assertTrue(ctrl.handleKey("Escape", ""))
            self.assertFalse(ctrl.inspectorOpen)
            self.assertTrue(ctrl.commandDockExpanded)
            ctrl.setIslandExpanded(True)
            self.assertTrue(ctrl.handleKey("Escape", ""))
            self.assertFalse(ctrl.islandExpanded)
            self.assertTrue(ctrl.commandDockExpanded)
            self.assertTrue(ctrl.handleKey("Escape", ""))
            self.assertFalse(ctrl.commandDockExpanded)
            for _ in range(3):
                self.assertTrue(ctrl.handleKey("Escape", ""))
            self.assertEqual(ctrl.activeRoute, "entry")
        finally:
            self.close(ctrl)

    def test_ctrl_shortcuts_f5_queue_and_history_regions(self):
        ctrl, vq, _ = self.make()
        try:
            ctrl.handleKey("3", "Ctrl")
            self.assertEqual(ctrl.activeRoute, "queue")
            self.assertEqual(ctrl.focusRegion, "queue")
            vq.tasks.update({
                "t1": {"id": "t1", "name": "a", "status": "paused", "url": VIDEO_A, "operation": "download"},
                "t2": {"id": "t2", "name": "b", "status": "paused", "url": VIDEO_B, "operation": "download"},
            })
            ctrl._rebuild_queue_model()
            order = [t["taskKey"] for t in ctrl._queue_model.visible_tasks()]
            self.assertEqual(len(order), 2)
            ctrl.setSelectedTask(order[0])
            self.assertTrue(ctrl.handleKey("Down", ""))
            self.assertEqual(ctrl.selectedTaskKey, order[1])
            self.assertTrue(ctrl.handleKey("Up", ""))
            self.assertEqual(ctrl.selectedTaskKey, order[0])
            self.assertTrue(ctrl.handleKey("Space", ""))
            self.assertEqual(vq.tasks[order[0].split(":", 1)[1]]["status"], "queued")  # paused -> resume
            ctrl.handleKey("4", "Ctrl")
            self.assertEqual(ctrl.activeRoute, "history")
            self.assertTrue(ctrl.handleKey("F5", ""))
            ctrl.handleKey("1", "Ctrl")
            self.assertFalse(ctrl.handleKey("F5", ""))
            self.assertFalse(ctrl.handleKey("Tab", ""))
            self.assertFalse(ctrl.handleKey("Z", ""))
        finally:
            self.close(ctrl)


class TestBatchAndWebEntry(_Base):
    def test_mixed_feedback_and_double_enqueue(self):
        ctrl, vq, _ = self.make()
        try:
            ctrl.submitMixedText(f"{VIDEO_A}\n{VIDEO_B}\n{VIDEO_A}\ninvalid text")
            model = ctrl.parsedEntriesModel
            self.assertEqual((model.readyCount, model.issueCount, model.count), (2, 1, 3))
            self.assertEqual(model.duplicateSummary, "重复 1 条 · 第 3 行")
            ctrl.addAllReady()
            ctrl.addAllReady()
            self.assertEqual(len(vq.tasks), 2)
            ctrl.submitMixedText(VIDEO_B)
            self.assertFalse(model.duplicateSummary)
            ctrl.appendMixedText(VIDEO_B)
            self.assertEqual(model.count, 1)
            self.assertEqual(model.duplicateSummary, "重复 1 条 · 第 1 行")
            ctrl.clearEntries()
            self.assertFalse(model.duplicateSummary)
        finally:
            self.close(ctrl)

    def test_add_all_ready_scope_summary_duplicate_and_manual_reasons(self):
        ctrl, vq, _ = self.make()
        toasts = []
        ctrl.toast.connect(lambda t, l="info": toasts.append((t, l)))
        try:
            ctrl.submitMixedText(f"{VIDEO_A}\n{VIDEO_B}\n{BAIDU}\nhttps://pan.quark.cn/s/abc123Def456")
            self.assertEqual(ctrl.parsedEntriesModel.count, 4)
            ctrl.updateParams({"outputMode": "audio"})
            ctrl.addAllReady()
            tasks = [t for t in vq.tasks.values()]
            self.assertEqual(len(tasks), 2)
            self.assertTrue(all(t.get("operation", "download") == "download" for t in tasks))
            self.assertTrue(any("已加入 2 条" in t and "网盘分享" in t for t, _ in toasts))
            ctrl.addAllReady()
            self.assertEqual(len(vq.tasks), 2)  # no duplicate enqueue
        finally:
            self.close(ctrl)

    def test_add_all_ready_empty_list_and_clip_guard(self):
        ctrl, vq, _ = self.make()
        toasts = []
        ctrl.toast.connect(lambda t, l="info": toasts.append(t))
        try:
            ctrl.addAllReady()
            self.assertEqual(len(vq.tasks), 0)
            self.assertTrue(any("请先粘贴或导入链接" in t for t in toasts))
            ctrl._params["outputMode"] = "clip"
            ctrl.addAllReady()
            self.assertTrue(any("片段和字幕需在对应视频中单独加入队列" in t for t in toasts))
        finally:
            self.close(ctrl)

    def test_web_page_trigger_only_for_ordinary_pages_and_force_web(self):
        ctrl, vq, _ = self.make()
        toasts = []
        ctrl.toast.connect(lambda t, l="info": toasts.append(t))
        calls = []
        ctrl._preview_bridge.start_inspect = lambda ek, url, **kw: calls.append((ek, url, kw)) or "inspect_web_media"
        try:
            ctrl.submitMixedText(f"{WEB_PAGE}\n{BAIDU}\nhttps://v.douyin.com/AbCdEf/")
            rows = ctrl.parsedEntriesModel.all_entries()
            self.assertEqual(len(rows), 3)
            ctrl.triggerParseWeb()
            self.assertEqual(len(calls), 1, calls)
            self.assertTrue(calls[0][2].get("force_web"))
            self.assertIn(WEB_PAGE, calls[0][1])
            joined = " ".join(toasts)
            self.assertIn("网页识别不支持", joined)
            self.assertIn("短视频分享链接", joined)
            # The ordinary parse path keeps its own routing (no force_web).
            calls.clear()
            ctrl.triggerParseAll()
            self.assertTrue(calls and all(not kw.get("force_web") for _, _, kw in calls))
        finally:
            self.close(ctrl)

    def test_drop_import_appends_without_losing_existing_entries_or_draft(self):
        ctrl, vq, base = self.make()
        toasts = []
        ctrl.toast.connect(lambda t, l="info": toasts.append((t, l)))
        try:
            ctrl.submitMixedText(VIDEO_A)
            before = ctrl.parsedEntriesModel.count
            txt = base / "more.txt"
            txt.write_text(f"{VIDEO_B}\n{BAIDU}", encoding="utf-8")
            ctrl.importDropped([str(txt)], "")
            self.assertEqual(ctrl.parsedEntriesModel.count, before + 2)
            self.assertTrue(any("已导入 more.txt" in t for t, _ in toasts))
            # Clipboard text via the non-editor entry point replaces previews normally.
            self.assertTrue(ctrl.importClipboardText(VIDEO_B))
            self.assertFalse(ctrl.importClipboardText("   "))
        finally:
            self.close(ctrl)


class TestQmlKeyboard(_Base):
    def _engine(self):
        from link_downloader.next_ui.app import create_production_engine
        holder = tempfile.TemporaryDirectory(dir=str(GROUP_WORK / "tmp"), prefix="b3q-")
        self.addCleanup(holder.cleanup)
        data = Path(holder.name) / "data"
        data.mkdir(parents=True)
        eng, ctrl, win, _prov, warnings = create_production_engine(
            data_dir=data, start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=1200, height=880, hide_offscreen_window=True)
        self._queues = getattr(self, "_queues", {})
        self._queues[id(ctrl)] = ctrl._video_queue
        return eng, ctrl, win, warnings

    def _close(self, eng, ctrl, win):
        vq = self._queues.pop(id(ctrl), None)
        try:
            ctrl.shutdown()
        finally:
            win.close()
            eng.deleteLater()
            if vq is not None and vq.active:
                vq.active.clear()
                try:
                    vq.lock.unlock()
                except Exception:
                    pass
            _pump(0.05)

    def _item(self, win, name):
        def walk(item):
            yield item
            for c in item.childItems():
                yield from walk(c)
        return next((i for i in walk(win.contentItem()) if i.objectName() == name), None)

    def test_qr_paste_is_draft_until_single_explicit_web_scan(self):
        from tests.test_qr_import import qr
        eng, ctrl, win, warnings = self._engine()
        calls = []
        ctrl._enable_preview_jobs = True
        ctrl._preview_bridge.start_inspect = lambda *a, **kw: calls.append((a, kw)) or "inspect_web_media"
        try:
            self.assertEqual(self.app.platformName(), "offscreen")
            ctrl.commandDockExpanded = True
            _pump(0.25)
            editor = self._item(win, "linkEditor")
            editor.forceActiveFocus()
            self.app.clipboard().setText("draft")
            QTest.keyClick(win, Qt.Key_V, Qt.ControlModifier)
            self.assertEqual(editor.property("text"), "draft")
            self.app.clipboard().setImage(qr("invalid"))
            QTest.keyClick(win, Qt.Key_V, Qt.ControlModifier)
            self.assertEqual(editor.property("text"), "draft")
            QTest.keyClick(win, Qt.Key_A, Qt.ControlModifier)
            self.app.clipboard().setImage(qr(WEB_PAGE))
            QTest.keyClick(win, Qt.Key_V, Qt.ControlModifier)
            self.assertEqual(editor.property("text"), WEB_PAGE)
            self.assertEqual(ctrl.parsedEntriesModel.count, 0)
            self.assertEqual(calls, [])
            button = self._item(win, "parseWebLink")
            self.assertTrue(button.isVisible())
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier,
                             button.mapToScene(button.boundingRect().center()).toPoint())
            _pump(0.15)
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][1]["force_web"])
            self.assertEqual(editor.property("text"), "")
            self.assertEqual(warnings, [])
        finally:
            if self.app.platformName() == "offscreen":
                self.app.clipboard().clear()
            self._close(eng, ctrl, win)

    def test_pan_keys_skip_breadcrumb_and_toggle_only_current_file(self):
        eng, ctrl, win, warnings = self._engine()
        try:
            ctrl.navigate("pan")
            pan = ctrl.panBrowserModel
            ctrl._load_pan_entries("baidu", "Share", [{"id": "root", "name": "root", "index": 0}],
                                   [{"id": str(i), "name": f"file{i}", "size": 23, "isDir": False}
                                    for i in range(3)])
            _pump(0.25)
            files = self._item(win, "panFiles")
            self.assertEqual(pan.visibleEntryCount, 3)
            win.contentItem().childItems()[0].forceActiveFocus()
            QTest.keyClick(win, Qt.Key_End)
            _pump(0.05)
            self.assertEqual(files.property("currentIndex"), pan.count - 1)
            QTest.keyClick(win, Qt.Key_Up)
            QTest.keyClick(win, Qt.Key_Space)
            self.assertEqual([r["name"] for r in pan._all_rows if r.get("checked")], ["file1"])
            QTest.keyClick(win, Qt.Key_Home)
            QTest.keyClick(win, Qt.Key_Up)
            self.assertEqual(files.property("currentIndex"), pan.count - 3)
            self.assertEqual(warnings, [])
        finally:
            self._close(eng, ctrl, win)

    def test_real_qml_keys_editor_protection_and_results_navigation(self):
        eng, ctrl, win, warnings = self._engine()
        try:
            _pump(0.2)
            self.assertEqual(warnings, [])
            editor = self._item(win, "linkEditor")
            self.assertIsNotNone(editor)
            # Ctrl+L focuses the editor; typing and arrows stay in the editor.
            QTest.keyClick(win, Qt.Key_L, Qt.KeyboardModifier.ControlModifier); _pump(0.15)
            self.assertTrue(editor.hasActiveFocus())
            editor.setProperty("text", f"{VIDEO_A}\n{VIDEO_B}\n{BAIDU}\n{VIDEO_A}")
            QTest.keyClick(win, Qt.Key_Left); _pump(0.05)
            self.assertEqual(ctrl.parsedEntriesModel.count, 0)
            # Ctrl+Return on a multi-line draft submits and yields to the results.
            QTest.keyClick(win, Qt.Key_Return, Qt.KeyboardModifier.ControlModifier); _pump(0.25)
            self.assertEqual(ctrl.parsedEntriesModel.count, 3)
            notice = self._item(win, "duplicateNotice")
            self.assertTrue(notice.isVisible())
            self.assertEqual(notice.property("text"), "重复 1 条 · 第 4 行")
            self.assertEqual(ctrl.focusRegion, "results")
            self.assertFalse(editor.hasActiveFocus())
            first = ctrl.selectedEntryKey
            QTest.keyClick(win, Qt.Key_Down); _pump(0.08)
            second = ctrl.selectedEntryKey
            self.assertNotEqual(first, second)
            QTest.keyClick(win, Qt.Key_Up); _pump(0.08)
            self.assertEqual(ctrl.selectedEntryKey, first)
            # Escape after expansion closes the dock only; app keeps running.
            ctrl.commandDockExpanded = True
            QTest.keyClick(win, Qt.Key_Escape); _pump(0.1)
            self.assertFalse(ctrl.commandDockExpanded)
            self.assertEqual(ctrl.activeRoute, "entry")
            self.assertEqual(warnings, [])
        finally:
            self._close(eng, ctrl, win)


if __name__ == "__main__":
    unittest.main()
