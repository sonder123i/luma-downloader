"""Offline interaction tests for the production QML workbench."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPointF, QSize, Qt
from PySide6.QtGui import QShader
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests import pan_detect_sim  # test-only: real engine detect echo shape
from link_downloader.next_ui.app import QML_MAIN_PATH, create_production_engine


class TestWorkbenchInteraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine, self.ctrl, self.win, self.provider, self.warnings = create_production_engine(
            data_dir=Path(tmp.name), start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=940, height=620, hide_offscreen_window=True,
        )
        self.addCleanup(self.close_engine)
        QTest.qWait(60)

    def close_engine(self):
        self.ctrl.shutdown()
        self.win.close()
        self.engine.deleteLater()
        QTest.qWait(25)
        self.assertFalse(self.warnings, self.warnings)

    def item(self, name):
        obj = self.win.findChild(QQuickItem, name)
        self.assertIsNotNone(obj, name)
        return obj

    def click(self, name):
        # Flush the preceding model change before mapping the button's position.
        QTest.qWait(45)
        target = self.item(name)
        self.assertTrue(target.isVisible() and target.isEnabled(), name)
        point = target.mapToScene(QPointF(target.width()/2, target.height()/2))
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
        QTest.qWait(25)

    def key(self, key, modifiers=Qt.NoModifier):
        QTest.keyClick(self.win, key, modifiers)
        QTest.qWait(30)

    def test_output_inspector_clip_bounds_and_subtitle_selection(self):
        self.ctrl.submitMixedText("https://example.org/watch")
        self.ctrl._on_preview_metadata(self.ctrl.selectedEntryKey, {
            "title": "演示", "duration_ms": 30000, "subtitle_tracks": [
                {"kind": "manual", "language": "zh"}, {"kind": "automatic", "language": "en"}
            ]})
        self.ctrl.setInspectorOpen(True)
        QTest.qWait(250)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def press(name):
            target = next(i for i in walk(self.win.contentItem()) if i.objectName() == name and i.isVisible())
            point = target.mapToScene(QPointF(target.width()/2, target.height()/2))
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
            QTest.qWait(65)

        press("outputMode_clip")
        self.assertFalse(self.item("outputDone").isEnabled())
        press("clipStart")
        self.key(Qt.Key_5)
        press("clipEnd")
        self.key(Qt.Key_4)
        self.assertFalse(self.item("outputDone").isEnabled())
        self.key(Qt.Key_Backspace)
        self.key(Qt.Key_8)
        self.assertEqual(self.ctrl.clipFeedback["message"], "已选 3 秒")
        self.assertTrue(self.item("outputDone").isEnabled())
        press("outputMode_subtitle")
        press("track_automatic:en")
        self.assertEqual(self.ctrl.params["subtitleTrack"], "automatic:en")
        press("outputDone")
        self.assertFalse(self.ctrl.inspectorOpen)

    def test_luma_identity_keeps_existing_profile(self):
        self.assertEqual(self.app.applicationName(), "LinkDownloadDesktop")
        self.assertEqual(self.win.title(), "Luma Downloader · 微光下载器")
        for size in (16, 32, 256):
            self.assertIn(QSize(size, size), self.app.windowIcon().availableSizes())
            self.assertFalse(self.app.windowIcon().pixmap(size).isNull())
        for theme in ("day", "night", "contrast"):
            self.ctrl.setThemeTier(theme)
            QTest.qWait(35)
            self.assertEqual(self.item("brandMark").property("source").fileName(), f"luma-{theme}.svg")
            self.assertTrue(self.item("brandLockup").isVisible())

    def test_nav_liquid_pill_is_concentric_and_instant_on_safe_tier(self):
        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def tab(route):
            return next(i for i in walk(self.win.contentItem())
                        if i.objectName() == "route-" + route)

        nav = self.item("navSlot")
        pill = self.item("navFloat")
        self.assertEqual(self.ctrl.renderTier, "safe")
        self.assertEqual(nav.property("height"), 42)
        self.assertEqual(nav.property("radius"), 21)
        self.assertEqual(pill.property("height"), 34)
        self.assertEqual(pill.property("radius"), 17)
        self.assertEqual(pill.property("y"), 4)
        self.assertAlmostEqual((nav.property("height") - pill.property("height")) / 2, 4)
        self.assertAlmostEqual(pill.property("radius"),
                               (nav.property("height") - 8) / 2)
        for route in ("pan", "queue", "history", "entry"):
            self.ctrl.navigate(route)
            self.app.processEvents()
            button = tab(route)
            self.assertTrue(button.property("selected"), route)
            self.assertTrue(button.isVisible(), route)
            target = button.mapToScene(QPointF(0, 0))
            self.assertAlmostEqual(pill.mapToScene(QPointF(0, 0)).x(), target.x(), places=3)
            self.assertAlmostEqual(pill.mapToScene(QPointF(0, 0)).y(), target.y(), places=3)
            self.assertAlmostEqual(pill.width(), button.width(), places=3)
            # Safe tier never starts the stretch rebound or a slide animation.
            self.assertEqual(pill.property("stretch"), 0)
            QTest.qWait(30)
            self.assertAlmostEqual(pill.mapToScene(QPointF(0, 0)).x(), target.x(), places=3)
            self.assertEqual(pill.property("stretch"), 0)
        queue = tab("queue")
        self.assertFalse(queue.property("showDot"))
        self.ctrl.downloadQueueModel.load_tasks([self.ctrl._normalize_real_task({
            "id": "demo", "name": "sample.mp4", "provider": "video",
            "status": "running", "percent": 30, "transfer": {"speed": 1048576},
        }, "video")])
        self.app.processEvents()
        self.assertTrue(queue.property("showDot"))
        self.ctrl.navigate("queue")
        self.app.processEvents()
        self.assertAlmostEqual(pill.mapToScene(QPointF(0, 0)).x(),
                               queue.mapToScene(QPointF(0, 0)).x(), places=3)
        self.assertAlmostEqual(pill.width(), queue.width(), places=3)
        self.assertEqual(pill.property("stretch"), 0)

    def test_inspector_pod_stays_hidden_offscreen_when_closed(self):
        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        pod = next(i for i in walk(self.win.contentItem())
                   if i.objectName() == "inspectorPod")
        surface = next(i for i in walk(pod) if i.objectName() == "inspectorSurface")
        self.assertFalse(self.ctrl.inspectorOpen)
        self.assertFalse(pod.isVisible())
        self.assertEqual(pod.property("slide"), 1.0)
        # The closed pod is parked past the right edge, never a visible sliver,
        # even right after startup layout and after waiting.
        for _ in range(4):
            self.assertGreaterEqual(surface.mapToScene(QPointF(0, 0)).x(),
                                    self.win.width() - 16)
            self.assertFalse(surface.isVisible())
            QTest.qWait(90)
        self.ctrl.setInspectorOpen(True)
        self.app.processEvents()
        self.assertTrue(pod.isVisible())
        self.assertEqual(pod.property("slide"), 0.0)
        self.assertTrue(surface.isVisible())
        self.assertLess(surface.mapToScene(QPointF(0, 0)).x(), self.win.width())
        self.ctrl.setInspectorOpen(False)
        self.app.processEvents()
        self.assertFalse(pod.isVisible())
        self.assertEqual(pod.property("slide"), 1.0)
        self.assertGreaterEqual(surface.mapToScene(QPointF(0, 0)).x(),
                                self.win.width() - 16)

    def test_canvas_stays_neutral_with_media_and_downloads(self):
        self.ctrl.submitMixedText("https://example.org/design.mp4")
        self.ctrl.downloadQueueModel.load_tasks([self.ctrl._normalize_real_task({
            "id": "demo", "name": "example", "provider": "video",
            "status": "running", "percent": 47, "transfer": {"speed": 3145728},
        }, "video")])
        self.ctrl._sync_queue_derived()
        for theme, expected in (("day", "#f5f5f6"), ("night", "#0b0b0c"),
                                ("contrast", "#000000")):
            self.ctrl.setThemeTier(theme)
            for route in ("entry", "queue", "pan", "history"):
                with self.subTest(theme=theme, route=route):
                    self.ctrl.navigate(route)
                    QTest.qWait(45)
                    frame = self.win.grabWindow()
                    self.assertFalse(frame.isNull())
                    # Repeater delegates belong to the visual tree.
                    header = self.item("brandLockup").parentItem()
                    history = next(button for row in header.childItems() for button in row.childItems()
                                   if button.objectName() == "route-history")
                    island = self.item("transferSummary").parentItem().parentItem()
                    self.assertLess(history.mapToScene(QPointF(history.width(), 0)).x(),
                                    island.mapToScene(QPointF(0, 0)).x())
                    for x, y in [(3, 3), (frame.width() - 4, frame.height() // 2),
                                 (frame.width() // 2, frame.height() - 4)]:
                        self.assertEqual(frame.pixelColor(x, y).name(), expected)

    def test_channel_rail_cycles_and_respects_workbench_state(self):
        rail = self.item("channelRail")
        caption = self.item("channelCaption")
        self.assertTrue(rail.isVisible())
        self.assertLess(rail.width(), self.item("commandDock").width() / 2)
        self.assertEqual(caption.opacity(), 0)
        self.assertTrue(rail.property("reduced"))
        self.assertFalse(rail.property("autoPlay"))
        self.assertLess(self.item("pasteLink").mapToScene(QPointF(0, self.item("pasteLink").height())).y(),
                        rail.mapToScene(QPointF(0, 0)).y())
        rail.forceActiveFocus()
        QTest.qWait(30)
        self.assertEqual(caption.opacity(), 1)
        names = set()
        for _ in range(rail.property("count")):
            names.add(caption.property("text").split("·")[0].strip())
            self.key(Qt.Key_Right)
        self.assertEqual(len(names), 18)
        self.assertTrue({"哔哩哔哩", "YouTube", "百度网盘", "小红书", "BT", "Telegram"} <= names)
        self.assertEqual(rail.property("centerIndex"), 0)
        self.key(Qt.Key_Left)
        self.assertIn("抖音", caption.property("text"))
        self.key(Qt.Key_L, Qt.ControlModifier)
        self.assertFalse(rail.property("idle"))
        self.item("linkEditor").setProperty("text", "https://example.org/file.mp4")
        rail.forceActiveFocus()
        self.assertFalse(rail.property("idle"))
        self.ctrl.commandDockExpanded = True
        QTest.qWait(30)
        self.assertFalse(rail.isVisible())
        self.ctrl.commandDockExpanded = False
        self.ctrl.navigate("queue")
        self.assertFalse(rail.isVisible())
        self.ctrl.navigate("entry")
        self.ctrl.submitMixedText("https://example.org/file.mp4")
        self.assertFalse(rail.isVisible())

    def test_channel_inspection_never_replaces_a_draft(self):
        editor = self.item("linkEditor")
        editor.setProperty("text", "my draft")
        rail = self.item("channelRail")
        pos = rail.mapToScene(QPointF(rail.width() / 2 + rail.property("pitch"), 23)).toPoint()
        QTest.mouseMove(self.win, pos)
        QTest.qWait(40)
        self.assertIn("YouTube", self.item("channelCaption").property("text"))
        self.assertEqual(self.item("channelCaption").opacity(), 1)
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(30)
        self.assertEqual(rail.property("centerIndex"), 1)
        self.assertEqual(editor.property("text"), "my draft")
        self.assertFalse(self.ctrl.parsedEntriesModel.count)

    def test_editor_keeps_multiline_draft_then_docks(self):
        dock = self.item("commandDock")
        start = dock.y()
        self.assertGreater(start, 100)
        self.assertFalse(self.item("transferSummary").isVisible())
        self.key(Qt.Key_L, Qt.ControlModifier)
        editor = self.item("linkEditor")
        self.assertTrue(editor.hasActiveFocus())
        draft = "https://www.youtube.com/watch?v=aqz-KE-bpKQ\nnot-a-link"
        editor.setProperty("text", draft)
        self.key(Qt.Key_Escape)
        self.assertFalse(self.ctrl.commandDockExpanded)
        self.assertEqual(editor.property("text"), draft)
        self.click("toggleMultiline")
        self.key(Qt.Key_Return, Qt.ControlModifier)
        self.assertFalse(self.ctrl.commandDockExpanded)
        self.assertEqual(editor.property("text"), "")
        self.assertEqual(self.ctrl.parsedEntriesModel.count, 2)
        self.assertEqual(self.ctrl.parsedEntriesModel.issueCount, 1)
        self.assertLess(dock.y(), 20)
        self.click("clearResults")
        self.assertEqual(dock.y(), start)

    def test_cover_ripple_includes_windows_shader(self):
        path = QML_MAIN_PATH.with_name("CoverRipple.frag.qsb")
        shader = QShader.fromSerialized(path.read_bytes())
        self.assertTrue(shader.isValid())
        self.assertEqual(shader.stage(), QShader.Stage.FragmentStage)
        self.assertIn(QShader.Source.HlslShader, [key.source() for key in shader.availableShaders()])

    def test_delayed_feedback_cancel_retry_and_late_cover(self):
        self.ctrl.submitMixedText("https://www.youtube.com/watch?v=aqz-KE-bpKQ")
        key = self.ctrl.selectedEntryKey
        with patch.object(self.ctrl._preview_bridge, "start_inspect") as inspect:
            self.ctrl.triggerParse(key)
            rim = self.item("entryRim")
            ripple = self.item("coverRipple")
            self.assertEqual(ripple.property("requestKey"), key)
            self.assertFalse(ripple.property("sustained"))
            self.assertFalse(rim.property("busy"))
            QTest.qWait(220)
            self.assertTrue(ripple.property("sustained"))
            self.assertFalse(ripple.property("active"))  # no GPU surface on safe tier
            self.assertTrue(rim.property("busy"))
            self.assertFalse(rim.property("drawLight"))  # safe tier
            self.click("cancelRead")
            self.assertFalse(ripple.property("waiting"))
            self.assertFalse(ripple.property("sustained"))
            self.assertFalse(rim.property("busy"))
            self.assertTrue(self.item("enqueueEntry").isEnabled())
            self.ctrl.triggerParse(key)
            self.ctrl._on_preview_failed(key, "连接超时")
            self.click("retryEntry")
            self.assertEqual(inspect.call_count, 3)
            self.ctrl._on_preview_metadata(key, {"title": "测试", "cover_key": "late"})
            self.assertEqual(self.ctrl.parsedEntriesModel.activeEntry["coverState"], "loading")
            self.assertTrue(self.item("enqueueEntry").isEnabled())
            QTest.qWait(200)
            self.assertFalse(rim.property("busy"))
            self.assertTrue(ripple.property("sustained"))
            self.ctrl._on_preview_cover_failed(key, "late")
            QTest.qWait(25)
            self.assertFalse(ripple.property("sustained"))
            self.assertTrue(self.item("enqueueEntry").isEnabled())

    def test_repeat_enter_does_not_submit_result(self):
        editor = self.item("linkEditor")
        editor.forceActiveFocus()
        editor.setProperty("text", "https://example.org/watch")
        self.key(Qt.Key_Return)
        self.key(Qt.Key_Return)
        self.assertEqual(self.ctrl.parsedEntriesModel.count, 1)
        self.assertEqual(self.ctrl.downloadQueueModel.totalCount, 0)

    def test_rejected_enqueue_stays_actionable(self):
        self.ctrl.submitMixedText("https://example.org/watch")
        key = self.ctrl.selectedEntryKey
        self.ctrl._on_preview_metadata(key, {"title": "单条", "duration_ms": 30000})
        receipts = []
        self.ctrl.entryEnqueued.connect(lambda *args: receipts.append(args))
        with patch.object(self.ctrl._video_queue, "enqueue", return_value=None):
            self.click("enqueueEntry")
        self.assertFalse(receipts)
        self.assertEqual(self.ctrl.downloadQueueModel.totalCount, 0)
        self.assertTrue(self.item("downloadActionBar").property("failure"))
        self.assertTrue(self.item("enqueueEntry").isEnabled())
        self.assertEqual(self.ctrl.selectedEntryKey, key)

    def test_layer_escape_returns_to_launcher(self):
        for route, launcher in (("entry", "settingsLaunch"), ("history", "librarySite"),
                                ("history", "libraryTools"), ("pan", "panCompose")):
            self.ctrl.navigate(route)
            self.click(launcher)
            self.assertNotEqual(self.win.activeFocusItem().objectName(), launcher)
            self.key(Qt.Key_Escape)
            self.assertEqual(self.win.activeFocusItem().objectName(), launcher)
            self.assertEqual(self.ctrl.activeRoute, route)

    def test_fixed_bar_and_confirmation_keyboard(self):
        from tests.test_parity127_batch_support import rows
        season = rows()
        url = season[0]["url"]
        editor = self.item("linkEditor")
        editor.forceActiveFocus()
        editor.setProperty("text", url)
        self.key(Qt.Key_Return)
        key = self.ctrl.selectedEntryKey
        self.ctrl._on_preview_list(key, "parts", {
            "title": "摄影课堂", "parts": [{"page": 1, "title": "第一课", "url": url}],
            "season": season})
        self.app.processEvents()
        bar = self.item("downloadActionBar")
        scroll = self.item("resultScroll")
        before = bar.mapToScene(QPointF())
        bottom = scroll.property("contentHeight") - scroll.height()
        self.assertGreater(bottom, 0)
        scroll.setProperty("contentY", bottom)
        self.app.processEvents()
        self.assertEqual(before, bar.mapToScene(QPointF()))
        self.assertLessEqual(scroll.mapToScene(QPointF(0, scroll.height())).y(), before.y())
        self.assertLessEqual(before.y() + bar.height(), self.win.height())
        self.assertEqual(len(self.win.findChildren(QQuickItem, "enqueueEntry")), 1)
        self.key(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertTrue(self.ctrl.outputConfirmOpen)
        self.assertEqual(self.win.activeFocusItem().objectName(), "outputConfirmBack")
        self.key(Qt.Key_Tab)
        self.assertEqual(self.win.activeFocusItem().objectName(), "outputConfirmSubmit")
        self.key(Qt.Key_Escape)
        self.assertFalse(self.ctrl.outputConfirmOpen)
        self.assertEqual(self.ctrl.downloadQueueModel.totalCount, 0)

    def test_confirm_second_episode_keeps_cursor_and_one_receipt(self):
        from tests.test_output_confirmation_parity import _StubWorker
        from tests.test_parity127_batch_support import rows

        season = rows()
        editor = self.item("linkEditor")
        editor.forceActiveFocus()
        editor.setProperty("text", season[0]["url"])
        self.key(Qt.Key_Return)
        key = self.ctrl.selectedEntryKey
        self.ctrl._on_preview_list(key, "parts", {
            "title": "摄影课堂", "parts": [{"page": 1, "title": "第一课", "url": season[0]["url"]}],
            "season": season})
        for button in (Qt.Key_Space, Qt.Key_Space, Qt.Key_Right, Qt.Key_Space):
            self.key(button)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def positions():
            row = next(i for i in walk(self.win.contentItem()) if i.objectName() == "episodeRow-season:2")
            scroll = self.item("resultScroll")
            top = scroll.mapToScene(QPointF()).y()
            y = row.mapToScene(QPointF()).y()
            self.assertGreaterEqual(y, top)
            self.assertLessEqual(y + row.height(), top + scroll.height())
            return self.item("downloadActionBar").mapToScene(QPointF()).y(), scroll.height(), y

        before = positions()
        notices = []
        self.ctrl.toast.connect(lambda msg, level: notices.append((msg, level)))
        self.key(Qt.Key_Return, Qt.ControlModifier | Qt.ShiftModifier)
        self.key(Qt.Key_Tab)
        worker = _StubWorker()
        with patch.object(self.ctrl._video_queue, "worker", worker):
            try:
                self.key(Qt.Key_Return)
                self.assertEqual(len(worker.calls), 1)
                self.assertIn("BV1ParityB02", worker.calls[0][1])
                self.assertIn("已入队", self.item("transferSummary").property("text"))
                self.assertFalse(notices)
                self.assertEqual(self.ctrl._parsed_model.get_entry(key)["selectedCount"], 0)
                self.assertEqual(positions(), before)
                self.assertEqual(self.ctrl.episodeKeyboardKey, "season:2")
                self.assertEqual(self.ctrl._parsed_model.get_entry(key)["durationMs"], 467000)
                def cursor_rows():
                    return [i.objectName() for i in walk(self.win.contentItem())
                            if i.objectName().startswith("episodeRow-") and i.property("cursorHere")]
                self.assertEqual(cursor_rows(), ["episodeRow-season:2"])
                self.key(Qt.Key_Space)
                self.assertEqual(self.ctrl._parsed_model.get_entry(key)["selectedCount"], 0)
                self.key(Qt.Key_Right)
                self.assertEqual(cursor_rows(), ["episodeRow-season:3"])
                self.key(Qt.Key_Space)
                checked = [s["itemKey"] for s in self.ctrl._parsed_model.get_entry(key)["subItems"] if s["checked"]]
                self.assertEqual(checked, ["season:3"])
                self.assertEqual(len(worker.calls), 1)
            finally:
                worker.completed.emit({"kind": "cancelled"})

    def test_destination_and_keyboard_island(self):
        self.assertTrue(self.item("pasteDraftButton").isVisible())
        self.ctrl.submitMixedText("https://example.org/watch")
        self.ctrl._on_preview_metadata(self.ctrl.selectedEntryKey, {
            "title": "单条", "duration_ms": 30000})
        self.app.processEvents()
        info = self.item("destinationSummary")
        self.assertTrue(info.isVisible())
        self.assertIn(self.ctrl.params["saveDirectory"], info.property("text"))
        info.forceActiveFocus(Qt.TabFocusReason)
        self.app.processEvents()
        self.assertTrue(self.item("fullDestination").isVisible())
        self.assertEqual(self.item("fullDestination").property("text"), self.ctrl.params["saveDirectory"])
        self.ctrl.downloadQueueModel.load_tasks([self.ctrl._normalize_real_task(
            {"id": "1", "name": "单条", "provider": "video", "status": "queued"}, "video")])
        self.ctrl._sync_queue_derived()
        self.app.processEvents()
        island = self.item("queueReceiptIsland")
        island.forceActiveFocus()
        self.key(Qt.Key_Space)
        self.assertTrue(self.ctrl.islandExpanded)
        self.key(Qt.Key_Escape)
        self.assertFalse(self.ctrl.islandExpanded)
        self.assertFalse(self.warnings)

    def test_receipt_tracks_acknowledged_task_only(self):
        model = self.ctrl.downloadQueueModel
        model.load_tasks([self.ctrl._normalize_real_task(
            {"id": n, "name": title, "provider": "video", "status": "queued"}, "video")
            for n, title in (("1", "第一课"), ("2", "第二课"))])
        self.ctrl._sync_queue_derived()
        summary = self.item("transferSummary")
        self.assertNotIn("已入队", summary.property("text"))
        for task in reversed(model.all_tasks()):
            self.ctrl.entryEnqueued.emit("sample", task["taskKey"])
            self.app.processEvents()
            self.assertIn(task["name"], summary.property("text"))
        self.ctrl.entryEnqueued.emit("sample", "unknown")
        self.assertNotIn("已入队", summary.property("text"))
        self.assertFalse(self.warnings)

    def test_transfer_summary_follows_queue(self):
        summary = self.item("transferSummary")
        for state, expected in (("queued", "等待中"), ("running", "下载中"),
                                ("paused", "已暂停"), ("failed", "需处理"), ("completed", "已完成")):
            raw = {"id": "sample", "name": "示例", "provider": "video", "status": state,
                   "percent": 42, "transfer": {"speed": 5242880}}
            task = self.ctrl._normalize_real_task(raw, "video")
            self.ctrl.downloadQueueModel.load_tasks([task])
            self.ctrl.islandSummaryChanged.emit()
            QTest.qWait(25)
            self.assertTrue(summary.isVisible())
            self.assertIn(expected, summary.property("text"))
            if state == "running":
                self.assertIn("5.0 MiB/s", summary.property("text"))
            elif state == "queued":
                self.assertNotIn("/s", summary.property("text"))

    def test_queue_samples_follow_clock_across_filters_and_expire(self):
        self.ctrl.navigate("queue")
        model = self.ctrl.downloadQueueModel
        chart = self.item("queueChart")
        row = self.ctrl._normalize_real_task({
            "id": "a", "name": "a.bin", "status": "running", "speed": 1024,
        }, "pan")
        with patch("link_downloader.next_ui.models.time") as clock:
            clock.monotonic.return_value = 10
            model.load_tasks([row])
            self.assertTrue(model._sample_timer.isActive())
            model.statusFilter = "failed"
            self.assertEqual(model.visibleCount, 0)
            model.update_task("pan:a", {"speedBytesPerSec": 3072})
            clock.monotonic.return_value = 11
            model._sample_speed()
            self.assertEqual(chart.property("peak"), 3072)
            self.assertEqual(chart.property("average"), 2048)
            self.assertEqual(model.speedHistory[0]["time"], 10)
            clock.monotonic.return_value = 12
            model.update_task("pan:a", {"status": "paused"})
            self.assertEqual(model.speedHistory[-1]["speed"], 0)
            clock.monotonic.return_value = 72
            model._sample_speed()
            self.assertFalse(model.speedHistory)
            self.assertFalse(model._sample_timer.isActive())

    def _queue_click(self, name):
        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        QTest.qWait(70)
        item = next((i for i in walk(self.win.contentItem())
                     if i.objectName() == name and i.isVisible()), None)
        self.assertIsNotNone(item, name)
        pos = item.mapToScene(item.boundingRect().center()).toPoint()
        self.assertTrue(self.win.contentItem().boundingRect().contains(QPointF(pos)), name)
        if name.startswith(("queueDiagnostic-", "queueCopyDiagnostic-")):
            view = self.item("queueTasks")
            local = view.mapFromScene(QPointF(pos))
            self.assertTrue(view.boundingRect().contains(local), (name, local, view.boundingRect()))
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.qWait(55)
        return item

    def test_queue_provider_combines_with_search_scope_status_and_batch(self):
        self.ctrl.navigate("queue")
        model = self.ctrl.downloadQueueModel
        providers = ("video", "baidu", "quark", "pan123", "mega", "torrent", "telegram", "pikpak")
        rows = [self.ctrl._normalize_real_task(
            {"id": p, "provider": p, "name": p + "-sample", "status": "running"},
            "video" if p == "video" else "pan") for p in providers]
        model.load_tasks(rows)
        for p in providers:
            self._queue_click("queueSource")
            self._queue_click("queueSource-" + p)
            self.assertEqual(model.sourceFilter, p)
            self.assertEqual(model.visibleCount, 1)
            self.assertEqual(model.overview["all"], 1)
        model.scope = "video"
        self.assertEqual(model.visibleCount, 0)
        model.scope = "pan"
        model.query = "missing"
        self.assertEqual(model.visibleCount, 0)
        model.query = "sample"
        model.statusFilter = "failed"
        self.assertEqual(model.visibleCount, 0)
        model.statusFilter = "running"
        self.assertEqual(model.visibleCount, 1)
        model.picking = True
        model.toggleVisible()
        self.assertEqual(set(model.pickedKeys), {"pan:pikpak"})
        self.assertEqual([r["provider"] for r in model.batch_rows("pause")], ["pikpak"])
        model.sourceFilter = "mega"
        self.assertEqual(model.pickedCount, 0)
        self.assertEqual(model.batch_rows("pause"), [])

    def test_queue_diagnostic_shows_same_safe_text_as_copy(self):
        self.ctrl.navigate("queue")
        model = self.ctrl.downloadQueueModel
        secret = "hidden-file-name"
        row = self.ctrl._normalize_real_task({
            "id": "err", "name": secret, "status": "failed",
            "error": "timeout https://example.org/" + secret}, "video")
        model.load_tasks([row])
        self._queue_click("queueMore-video:err")
        toggle = self._queue_click("queueDiagnostic-video:err")
        self.assertEqual(toggle.property("text"), "收起诊断")
        shown = toggle.property("diagnosticSummary")
        self.assertIn(row["diagnosticText"], shown)
        self.assertNotIn(secret, shown)
        self.assertNotIn("https://", shown)
        self.assertEqual(self.app.platformName(), "offscreen")
        self._queue_click("queueCopyDiagnostic-video:err")
        self.assertEqual(self.app.clipboard().text(), shown)
        self.app.clipboard().clear()
        self._queue_click("queueDiagnostic-video:err")
        self.assertEqual(toggle.property("text"), "查看诊断")

    def test_pan_recovery_only_selected_stops_on_error_and_close(self):
        self.ctrl.navigate("queue")
        self.assertFalse(self.item("queueRecovery").isEnabled())
        tasks = [{"provider": "baidu", "id": str(i), "name": f"sample {i}", "status": status}
                 for i, status in enumerate(("paused", "failed", "paused", "completed", "cancelled"))]
        calls = []

        def send(method, params, callback=None):
            if method == "resume":
                calls.append((params["id"], callback))
            elif method == "listTasks":
                callback({"tasks": tasks}, "")
            else:
                self.fail(method)
            return 1

        with patch.object(self.ctrl._engine, "request", side_effect=send):
            self.ctrl._engine.online = self.ctrl._engine_online = True
            self.ctrl.engineOnlineChanged.emit()
            self.ctrl._on_pan_list_tasks({"tasks": tasks}, "")
            self._queue_click("queueRecovery")
            bridge = self.ctrl.panRecovery
            self.assertEqual(len(bridge.rows), 3)
            self._queue_click("recoveryPaused")
            self.assertEqual([r["checked"] for r in bridge.rows], [True, False, True])
            self._queue_click("recoverySubmit")
            bridge.submit()
            self.assertEqual([i for i, cb in calls], ["0"])
            calls[0][1]({}, "")
            calls[0][1]({}, "")
            QTest.qWait(25)
            self.assertEqual([i for i, cb in calls], ["0", "2"])
            calls[1][1](None, "https://example.org/SECRET")
            self.assertIn("未确认", bridge.message)
            self.assertNotIn("SECRET", bridge.message)
            self._queue_click("recoveryClose")
            self._queue_click("queueRecovery")
            self._queue_click("recoveryRow-1")
            self._queue_click("recoverySubmit")
            self._queue_click("recoveryClose")
            calls[-1][1]({}, "")
            QTest.qWait(20)
            self.assertEqual([i for i, cb in calls], ["0", "2", "1"])
            self.assertFalse(bridge.visible)
            self.assertEqual(bridge.rows, [])
            self.ctrl._engine.online = self.ctrl._engine_online = False

    def test_queue_progress_preserves_open_details_and_unknown_size(self):
        self.ctrl.navigate("queue")
        model = self.ctrl.downloadQueueModel
        row = self.ctrl._normalize_real_task({
            "id": "demo", "name": "movie.mp4", "status": "running",
            "transfer": {"speed": 1048576},
        }, "video")
        model.load_tasks([row])
        QTest.qWait(70)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def find(name):
            return next(i for i in walk(self.item("queueTasks")) if i.objectName() == name)

        button = find("queueMore-video:demo")
        pos = button.mapToScene(QPointF(button.width()/2, button.height()/2))
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, pos.toPoint())
        QTest.qWait(50)
        delegate = find("queueRow-video:demo")
        self.assertTrue(delegate.property("expanded"))
        self.assertFalse(find("transferProgress").isVisible())
        resets = []
        model.modelReset.connect(lambda: resets.append(True))
        model.load_tasks([dict(row, progress=.45, speedBytesPerSec=2097152)])
        QTest.qWait(30)
        self.assertFalse(resets)
        self.assertTrue(delegate.property("expanded"))
        self.assertTrue(find("transferProgress").isVisible())
        self.assertEqual(self.item("queueRate").property("text"), "2.0")
        self.assertFalse(self.item("transferSummary").isVisible())
        self.click("queueAdd")
        self.assertEqual(self.ctrl.activeRoute, "entry")
        self.assertTrue(self.ctrl.commandDockExpanded)

    def test_queue_disconnect_drops_stale_pan_speed(self):
        self.ctrl.navigate("queue")
        self.ctrl._on_engine_event("tasks", {"updated": [{
            "id": "demo", "name": "cloud.bin", "provider": "quark", "status": "running",
            "speed": 2097152, "downloaded": 4096, "size": 16384,
        }]})
        model = self.ctrl.downloadQueueModel
        self.assertEqual(model.totalSpeedBytesPerSec, 2097152)
        self.ctrl._on_engine_stopped("")
        self.assertEqual(model.totalSpeedBytesPerSec, 0)
        task = model.get_task("pan:demo")
        self.assertEqual(task["progress"], .25)
        self.assertFalse(task["waveform"])
        self.assertIn("已断开", task["statusText"])

    def test_queue_batches_only_act_on_matching_eligible_tasks(self):
        model = self.ctrl.downloadQueueModel
        rows = [self.ctrl._normalize_real_task({
            "id": str(i), "name": name, "status": state, "provider": "quark",
        }, "pan") for i, (name, state) in enumerate([
            ("keep.zip", "paused"), ("keep.mp4", "running"), ("hide.mp4", "running"),
            ("keep.pdf", "failed"), ("hide.pdf", "failed"), ("keep.png", "queued"),
        ])]
        model.load_tasks(rows)
        model.query = "keep"
        self.assertEqual([t["queueGroup"] for t in model.visible_tasks()],
                         ["running", "failed", "queued", "paused"])
        self.assertEqual(model.batchCounts, {"pause": 2, "resume": 1, "retry": 1})
        with patch.object(self.ctrl, "_engine_online", True), patch.object(self.ctrl._engine, "request") as send:
            self.ctrl.queueBatch("pause")
            send.assert_called_once_with("pauseMany", {"ids": ["1", "5"]})
            self.ctrl.queueBatch("resume")
            send.assert_called_with("resumeMany", {"ids": ["0"]})
            self.ctrl.queueBatch("retry")
            send.assert_called_with("resumeMany", {"ids": ["3"]})
            model.statusFilter = "paused"
            self.ctrl.queueBatch("pause")
            self.assertEqual(send.call_count, 3)

    def test_bilibili_audio_and_locked_controls_in_poster_stage(self):
        c = self.ctrl
        c.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6")
        key = c.selectedEntryKey
        from link_downloader.next_ui.preview_bridge import (
            _audio_streams_from_frame, _locked_qualities_from_frame, _qualities_from_frame)
        frame = {
            "title": "竖屏样片", "heights": [1080, 720, 480, 360],
            "quality_details": {
                "auto": {"height": 1080, "width": 1920, "vcodec": "H.264", "acodec": "AAC",
                         "kbps": 598, "tier": "1080P 高清", "size_kind": 1, "size_bytes": 7100000},
                "1080": {"height": 1080, "width": 1920, "vcodec": "H.264", "acodec": "AAC",
                         "kbps": 598, "tier": "1080P 高清", "size_kind": 1, "size_bytes": 7100000},
                "720": {"height": 720, "width": 1280, "vcodec": "H.264", "acodec": "AAC",
                        "kbps": 354, "tier": "720P 准高清", "size_kind": 1, "size_bytes": 4200000},
                "480": {"height": 480, "width": 640, "vcodec": "H.264", "acodec": "AAC",
                        "kbps": 242, "tier": "480P 标清", "size_kind": 1, "size_bytes": 2900000},
                "360": {"height": 360, "width": 640, "vcodec": "H.264", "acodec": "AAC",
                        "kbps": 194, "tier": "360P 流畅", "size_kind": 1, "size_bytes": 2300000},
            },
            "sizes": {"auto": 7100000, "1080": 7100000, "720": 4200000, "480": 2900000, "360": 2300000},
            "audio_available": True,
            "audio_streams": [
                {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                 "size_kind": 2, "size_bytes": 1258291,
                 "label": "仅音频 · AAC · 100 kbps · M4A · 1.3 MB"},
                {"format_id": "30216", "codec": "AAC", "container": "M4A", "kbps": 56,
                 "size_kind": 2, "size_bytes": 693248,
                 "label": "仅音频 · AAC · 56 kbps · M4A · 693 KB"},
            ],
            "locked_qualities": [
                {"label": "4K 超高清", "reason": "需要大会员账号"},
                {"label": "1080P 60帧", "reason": "需要大会员账号"},
            ],
        }
        frame["qualities"] = _qualities_from_frame(frame)
        frame["audio_streams"] = _audio_streams_from_frame(frame)
        frame["locked_qualities"] = _locked_qualities_from_frame(frame)
        c._on_preview_metadata(key, frame)
        QTest.qWait(60)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def find(name):
            return next((i for i in walk(self.win.contentItem())
                         if i.objectName() == name and i.isVisible()), None)

        # Vertical 480x640 is labelled by its tier name, never "640p".
        self.assertIsNotNone(find("quality-480"))
        self.assertIsNone(find("quality-640"))
        quality480 = find("quality-480")
        self.assertEqual(quality480.property("text"), "480P 标清")
        self.assertEqual(find("quality-1080").property("text"), "1080P 高清")
        self.assertEqual(find("audio-30280").property("text"),
                         "仅音频 · AAC · 100 kbps · M4A · 1.3 MB")
        self.assertEqual(find("audio-30216").property("text"),
                         "仅音频 · AAC · 56 kbps · M4A · 693 KB")
        self.assertEqual(find("audio-mp3").property("text"), "仅音频 · 转为 MP3")
        self.assertIsNotNone(find("lockedQualities"))
        self.assertEqual(find("enqueueEntry").property("text"), "下载")
        self.assertGreater(find("audioOptions").width(), self.win.width() * .67)

        # Clicking an AAC row switches the output mode and exact stream.
        target = find("audio-30216")
        point = target.mapToScene(QPointF(target.width() / 2, target.height() / 2))
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
        QTest.qWait(60)
        self.assertEqual(c.params["outputMode"], "original_audio")
        self.assertEqual(c.params["audioFormatId"], "30216")

        # Clicking MP3 switches to the conversion path and clears the stream id.
        target = find("audio-mp3")
        point = target.mapToScene(QPointF(target.width() / 2, target.height() / 2))
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
        QTest.qWait(60)
        self.assertEqual(c.params["outputMode"], "audio")
        self.assertEqual(c.params["audioFormatId"], "")

        # Back to video: the full parameter line is rendered.
        c.updateParams({"outputMode": "video", "qualityHeight": 480})
        QTest.qWait(60)
        detail = find("qualityDetail")
        self.assertIsNotNone(detail)
        self.assertIn("480P 标清", detail.property("text"))
        self.assertIn("H.264", detail.property("text"))
        self.assertIn("242 kb/s", detail.property("text"))
        self.assertIn("2.9 MB", detail.property("text"))

    def test_search_shortcuts_return_to_editor(self):
        self.key(Qt.Key_3, Qt.ControlModifier)
        self.key(Qt.Key_F, Qt.ControlModifier)
        self.key(Qt.Key_A)
        self.assertEqual(self.ctrl.downloadQueueModel.query, "a")
        self.key(Qt.Key_4, Qt.ControlModifier)
        self.key(Qt.Key_F, Qt.ControlModifier)
        self.key(Qt.Key_B)
        self.assertEqual(self.ctrl.historyArchiveModel.query, "b")
        self.key(Qt.Key_L, Qt.ControlModifier)
        self.assertTrue(self.item("linkEditor").hasActiveFocus())

    def test_pan_library_opens_share_without_replacing_workbench(self):
        c = self.ctrl
        editor = self.item("linkEditor")
        editor.setProperty("text", "draft")
        c.navigate("pan")
        c._engine_online = True
        c.engineOnlineChanged.emit()
        self.assertFalse(self.item("commandDock").isVisible())
        self.key(Qt.Key_F, Qt.ControlModifier)
        self.assertTrue(self.item("panRecentSearch").hasActiveFocus())
        self.click("panCompose")
        self.item("panShareEditor").setProperty("text", "https://pan.quark.cn/s/abcdef123456 提取码 z9x8")
        with patch.object(c._engine, "request") as request:
            self.assertFalse(c.panOpenText("https://example.org/movie.mp4"))
            request.assert_not_called()
            self.click("panOpenShare")
            # Every share is resolved through detect first; openShare then gets
            # the exact share object returned by detect and the typed code.
            self.assertEqual(request.call_count, 1)
            detect_call = request.call_args_list[0]
            self.assertEqual(detect_call.args[0], "detect")
            self.assertEqual(detect_call.args[1], {"text": "https://pan.quark.cn/s/abcdef123456"})
            detect_call.args[2](pan_detect_sim.detect(detect_call.args[1]["text"]), "")
            self.assertEqual(request.call_count, 2)
            open_call = request.call_args_list[1]
            self.assertEqual(open_call.args[0], "openShare")
            self.assertEqual(open_call.args[1]["pwd"], "z9x8")
            link = open_call.args[1]["link"]
            self.assertEqual((link["provider"], link["url"], link["id"]),
                             ("quark", "https://pan.quark.cn/s/abcdef123456", "abcdef123456"))
            open_call.args[2]({"sessionId": "demo", "title": "影像素材", "entries": [
                {"id": str(i), "name": f"clip{i}.mp4", "size": 2048, "isDir": False}
                for i in range(4)
            ]}, "")
            QTest.qWait(200)
            self.assertTrue(self.item("panFiles").isVisible())
            self.assertEqual(editor.property("text"), "draft")
            model = c.panBrowserModel
            with patch("link_downloader.next_ui.controller.share_index.free_bytes", return_value=2048):
                # The pan destination follows its own persisted lane key (M2);
                # a video saveDirectory override must not move it.
                c._settings.set("pan_download_dir", str(c._data_dir))
                c.paramsChanged.emit()
                self.assertEqual(model.freeBytes, 2048)
                self.assertEqual(model.destination, str(c._data_dir))
            model.lock_submitted_rows({"0"})
            model.release_unknown_rows({"1"})
            model.mark_pending_rows({"2"})
            self.click("panAll")
            self.assertEqual(model.selectedCount, 1)
            self.assertEqual(model.visibleSelectableCount, 1)
            self.assertTrue(self.item("panAcknowledge").isVisible())
            self.key(Qt.Key_F, Qt.ControlModifier)
            self.assertTrue(self.item("panSearchInput").hasActiveFocus())
            self.click("panMore")
            self.click("panClose")
            self.assertFalse(model.sessionActive)
            recent = c.historyArchiveModel.recentShares
            self.assertEqual(recent[0]["displayTitle"], "影像素材")
            self.assertNotIn("z9x8", repr(recent))
            self.assertNotIn("abcdef123456", repr(recent))

    def test_command_dock_aurora_mist_is_static_and_concentric_on_safe_tier(self):
        dock = self.item("commandDock")
        mist = self.item("auroraMist")
        surface = self.item("inputSurface")
        paste = self.item("pasteDraftButton")
        parse = self.item("parseLink")
        editor = self.item("linkEditor")
        self.assertEqual(self.ctrl.renderTier, "safe")
        self.assertTrue(mist.isVisible())
        self.assertFalse(self.win.findChild(QObject, "auroraMistDrift").property("running"))
        self.assertEqual(dock.property("height"), 62)
        self.assertEqual(surface.property("radius"), 31)
        self.assertTrue(paste.isVisible())
        self.assertFalse(parse.isVisible())
        self.assertEqual(paste.property("text"), "粘贴解析")
        self.assertEqual(parse.property("text"), "解析")
        # Outer aurora mist lives strictly behind and extends beyond the solid capsule.
        self.assertLess(mist.z(), surface.z())
        self.assertGreater(mist.width(), surface.width())
        self.assertGreater(mist.height(), surface.height())
        # Strict concentricity: sleek 40px primary capsule shares the outer center.
        self.assertAlmostEqual(paste.mapToScene(QPointF(0, 0)).y() + paste.height() / 2,
                               dock.mapToScene(QPointF(0, 0)).y() + dock.height() / 2, places=2)
        self.assertAlmostEqual(paste.height(), 40)

        drift = self.win.findChild(QObject, "auroraMistDrift")
        self.assertIsNotNone(drift)
        self.assertFalse(drift.property("running"))
        phase_before = mist.property("phase")
        QTest.qWait(150)
        self.assertEqual(mist.property("phase"), phase_before)
        self.ctrl.submitMixedText("https://example.org/watch")
        key = self.ctrl.selectedEntryKey
        self.ctrl._on_preview_metadata(key, {"title": "单条", "duration_ms": 30000})
        QTest.qWait(60)
        bar = self.item("downloadActionBar")
        bottom_before = bar.mapToScene(QPointF(0, bar.height())).y()
        editor.forceActiveFocus()
        QTest.qWait(80)
        self.assertFalse(drift.property("running"))
        self.assertEqual(mist.property("phase"), phase_before)
        editor.setProperty("text", "https://example.org/draft")
        QTest.qWait(80)
        self.assertFalse(drift.property("running"))
        self.assertEqual(mist.property("phase"), phase_before)
        self.assertTrue(parse.isVisible())
        self.assertAlmostEqual(bar.mapToScene(QPointF(0, bar.height())).y(), bottom_before, places=2)
        editor.clear()
        QTest.qWait(80)
        self.assertFalse(drift.property("running"))
        self.assertTrue(paste.isVisible())
        self.assertAlmostEqual(bar.mapToScene(QPointF(0, bar.height())).y(), bottom_before, places=2)

    def test_command_dock_keeps_paste_parse_and_multiline_contracts(self):
        editor = self.item("linkEditor")
        editor.forceActiveFocus()
        self.assertTrue(editor.hasActiveFocus())
        self.app.clipboard().clear()
        self.app.clipboard().setText("https://example.org/clip")
        self.click("pasteDraftButton")
        QTest.qWait(30)
        self.assertEqual(editor.property("text"), "https://example.org/clip")
        self.assertTrue(self.item("parseLink").isVisible())
        self.click("parseLink")
        QTest.qWait(60)
        self.assertEqual(editor.property("text"), "")
        self.assertEqual(self.ctrl.parsedEntriesModel.count, 1)
        self.click("toggleMultiline")
        self.assertTrue(self.ctrl.commandDockExpanded)
        self.key(Qt.Key_Escape)
        self.assertFalse(self.ctrl.commandDockExpanded)
        self.app.clipboard().clear()

    def test_recent_shares_preserve_distinct_shares_on_the_same_host(self):
        archive = self.ctrl.historyArchiveModel
        archive.load_history([{"historyId": str(i), "source": "quark", "title": f"素材{i}",
                               "reopenDisplay": "pan.quark.cn", "lastParsedAtMs": i}
                              for i in range(3)])
        archive.query = "unrelated"
        self.assertEqual([r["historyId"] for r in archive.recentShares], ["2", "1", "0"])

    def test_nav_liquid_pill_starts_immediately_and_pauses_hidden_mist_on_full_tier(self):
        with tempfile.TemporaryDirectory(prefix="luma-nav-full-") as td:
            eng, ctrl, win, _provider, warnings = create_production_engine(
                data_dir=Path(td), start_engine=False, enable_preview_jobs=False,
                forced_render_tier="full", width=1200, height=880, hide_offscreen_window=False,
            )
            try:
                QTest.qWait(160)

                def walk(item):
                    yield item
                    for child in item.childItems():
                        yield from walk(child)

                pill = next(i for i in walk(win.contentItem()) if i.objectName() == "navFloat")
                pan_tab = next(i for i in walk(win.contentItem()) if i.objectName() == "route-pan")
                drift = win.findChild(QObject, "auroraMistDrift")
                self.assertEqual(ctrl.renderTier, "full")
                self.assertEqual(warnings, [])
                self.assertTrue(drift.property("running"))

                x0 = float(pill.property("baseX"))
                target_x = float(pan_tab.property("x"))
                self.assertGreater(target_x - x0, 40.0)

                # Regression for R18 365-386ms startup freeze where stretchAnim
                # restarted Behavior on x/width on every single frame.
                ctrl.navigate("pan")
                self.app.processEvents()
                self.assertFalse(drift.property("running"))
                QTest.qWait(70)
                early_progress = float(pill.property("baseX")) - x0
                self.assertGreater(early_progress, (target_x - x0) * 0.25)

                QTest.qWait(360)
                self.assertAlmostEqual(float(pill.property("baseX")), target_x, delta=1.0)
                self.assertAlmostEqual(float(pill.property("x")), 4.0 + target_x, delta=1.0)

                ctrl.navigate("entry")
                self.app.processEvents()
                self.assertTrue(drift.property("running"))
                QTest.qWait(420)
                self.assertAlmostEqual(float(pill.property("baseX")), x0, delta=1.0)
            finally:
                ctrl.shutdown()
                win.close()
                eng.deleteLater()
                self.app.processEvents()
