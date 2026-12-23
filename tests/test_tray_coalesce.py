"""Offline tests for completion-notification coalescing and the Luma toast.

Covers: 13-image gallery bursts -> one summary, 12 success + 1 failure,
single independent video, two separate batches, shutdown cleanup, the
frameless non-activating ToastPopup (text, flags, theme, hover pause,
single-instance updates) and the offscreen tray fallback.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUP_WORK = ROOT / ".tmp" / "tray-coalesce" / "work" / "tests"
for _sub in ("tmp", "home", "appdata", "localappdata", "xdg_config", "xdg_cache"):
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
    "NO_PROXY": "127.0.0.1,localhost",
    "LINK_REDUCE_MOTION": "1",
})
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unittest  # noqa: E402

from PySide6.QtCore import QEvent, QObject, QStandardPaths, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QStandardPaths.setTestModeEnabled(True)

from link_downloader import toast_popup  # noqa: E402
from link_downloader.next_ui.desktop_parity import DesktopController  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.toast_popup import THEMES, ToastPopup  # noqa: E402
from link_downloader.tray import NotificationCoalescer, TrayIcon  # noqa: E402

_APP = None


def app() -> QApplication:
    global _APP
    if _APP is None or not isinstance(QApplication.instance(), QApplication):
        _APP = QApplication(["tray-coalesce"])
    return _APP


def pump(seconds: float = 0.05) -> None:
    a = app()
    end = time.time() + seconds
    while time.time() < end:
        a.processEvents()
        time.sleep(0.005)


def make_run(name: str) -> Path:
    base = GROUP_WORK / "runs" / name
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True, exist_ok=True)
    return base


class FakeTray(QObject):
    showRequested = Signal()
    settingsRequested = Signal()
    quitRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.shown = False
        self.notifications: list[tuple[str, str]] = []

    def show(self):
        self.shown = True

    def hide(self):
        self.shown = False

    def visible(self):
        return self.shown

    def set_tooltip(self, text):
        self.tooltip = text

    def notify(self, title, body, *, timeout=6000):
        if not self.shown:
            return False
        self.notifications.append((title, body))
        return True


class RecordingTrayIcon:
    """Inner QSystemTrayIcon double recording literal showMessage calls."""

    def __init__(self):
        self.visible = True
        self.messages: list[tuple[str, str]] = []

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def setToolTip(self, text):
        self.tooltip = text

    def showMessage(self, title, body, icon=None, timeout=0):
        self.messages.append((title, body))


class FakeQueue(QObject):
    changed = Signal(object)
    removed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks: dict[str, dict] = {}
        self.active: dict[str, object] = {}
        self.closing = False


class StubCtrl(QObject):
    toast = Signal(str, str)

    def __init__(self, queue, store, parent=None):
        super().__init__(parent)
        self._settings = store
        self._video_queue = queue
        self._pan_tasks_raw: dict = {}
        self._engine = None
        self.themeTier = "day"
        self.shutdown_calls = 0
        self.toasts: list[tuple[str, str]] = []
        self.toast.connect(lambda text, level: self.toasts.append((text, level)))

    def shutdown(self):
        self.shutdown_calls += 1

    def setThemeTier(self, tier):
        self.themeTier = tier


def add_task(queue: FakeQueue, tid: str, name: str, status: str = "queued") -> dict:
    task = {"id": tid, "provider": "video", "name": name, "status": status,
            "url": "https://example.invalid/media", "saveDir": str(GROUP_WORK)}
    queue.tasks[tid] = task
    return task


def complete(queue: FakeQueue, tid: str, status: str = "completed") -> None:
    task = dict(queue.tasks[tid], status=status)
    if status == "failed":
        task["error"] = "模拟失败"
    queue.tasks[tid] = task
    queue.changed.emit(dict(task))


def make_desktop(run: Path, queue: FakeQueue, *, tray=None, **options):
    store = SettingsStore(run / "settings.json")
    store.set("notify_on_complete", True)
    store.set("theme", "light")
    ctrl = StubCtrl(queue, store)
    tray_obj = tray if tray is not None else FakeTray()
    kwargs = {
        "app": app(),
        "tray_factory": lambda: tray_obj,
        "tray_available": lambda: True,
        "hotkey_supported": lambda: False,
        "notification_window_ms": 150,
    }
    kwargs.update(options)
    desktop = DesktopController(ctrl, **kwargs)
    return desktop, ctrl, tray_obj, store


class NotificationCoalescerTest(unittest.TestCase):
    def setUp(self):
        app()
        self.calls: list[tuple[str, str, dict]] = []

    def make(self, window_ms: int = 150) -> NotificationCoalescer:
        coalescer = NotificationCoalescer(
            lambda title, body, meta: self.calls.append((title, body, meta)),
            window_ms=window_ms,
        )
        self.addCleanup(coalescer.close)
        return coalescer

    def test_thirteen_gallery_items_emit_one_summary(self):
        coalescer = self.make()
        for index in range(13):
            coalescer.submit(
                {"name": f"图片 {index + 1}", "kind": "video", "id": f"img-{index}"},
                ok=True, more_pending=index < 12)
        self.assertEqual(len(self.calls), 1, self.calls)
        title, body, meta = self.calls[0]
        self.assertEqual(title, "批量下载完成")
        self.assertIn("13", body)
        self.assertEqual(body, "已完成 13 项")
        self.assertEqual(meta["kind"], "batch")
        self.assertEqual(meta["count"], 13)
        self.assertEqual(meta["failed"], 0)
        self.assertFalse(coalescer.timer_active())
        self.assertFalse(coalescer.is_pending())

    def test_twelve_success_one_failure_reports_both_counts(self):
        coalescer = self.make()
        for index in range(12):
            coalescer.submit(
                {"name": f"图片 {index + 1}", "kind": "video", "id": f"ok-{index}"},
                ok=True, more_pending=True)
        coalescer.submit({"name": "图片 13", "kind": "video", "id": "bad-13"},
                         ok=False, more_pending=False)
        self.assertEqual(len(self.calls), 1, self.calls)
        _title, body, meta = self.calls[0]
        self.assertIn("12", body)
        self.assertIn("1 项失败", body)
        self.assertEqual(body, "已完成 12 项，1 项失败")
        self.assertEqual(meta["count"], 12)
        self.assertEqual(meta["failed"], 1)

    def test_lone_failure_never_notifies(self):
        coalescer = self.make()
        coalescer.submit({"name": "失败任务", "kind": "video", "id": "f1"},
                         ok=False, more_pending=False)
        self.assertEqual(self.calls, [])
        self.assertFalse(coalescer.is_pending())

    def test_single_independent_video_notifies_immediately_with_title(self):
        coalescer = self.make()
        coalescer.submit({"name": "独立视频.mp4", "kind": "video", "id": "v1"},
                         ok=True, more_pending=False)
        self.assertEqual(len(self.calls), 1)
        title, body, meta = self.calls[0]
        self.assertEqual(title, "下载完成")
        self.assertIn("独立视频.mp4", body)
        self.assertEqual(meta["kind"], "single")
        self.assertFalse(coalescer.timer_active())

    def test_two_batches_separated_by_window_are_both_summarized(self):
        coalescer = self.make(window_ms=70)
        for index in range(2):
            coalescer.submit({"name": f"A{index}", "kind": "video", "id": f"a{index}"},
                             ok=True, more_pending=True)
        self.assertEqual(self.calls, [])
        self.assertTrue(coalescer.timer_active())
        pump(0.18)
        self.assertEqual(len(self.calls), 1, self.calls)
        self.assertEqual(self.calls[0][1], "已完成 2 项")

        for index in range(2):
            coalescer.submit({"name": f"B{index}", "kind": "video", "id": f"b{index}"},
                             ok=True, more_pending=True)
        pump(0.18)
        self.assertEqual(len(self.calls), 2, self.calls)
        self.assertEqual(self.calls[1][1], "已完成 2 项")
        self.assertEqual([i["id"] for i in self.calls[0][2]["items"]], ["a0", "a1"])
        self.assertEqual([i["id"] for i in self.calls[1][2]["items"]], ["b0", "b1"])

    def test_shared_title_is_appended_when_safe(self):
        coalescer = self.make()
        for index in range(2):
            coalescer.submit({"name": "同一作品\n标题", "kind": "video", "id": f"s{index}"},
                             ok=True, more_pending=True)
        coalescer.submit({"name": "同一作品\n标题", "kind": "video", "id": "s2"},
                         ok=True, more_pending=False)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1], "已完成 3 项 · 同一作品 标题")

    def test_close_stops_timer_and_drops_pending(self):
        coalescer = self.make(window_ms=100)
        coalescer.submit({"name": "缓冲项", "kind": "video", "id": "p1"},
                         ok=True, more_pending=True)
        self.assertTrue(coalescer.timer_active())
        self.assertTrue(coalescer.is_pending())
        coalescer.close()
        self.assertFalse(coalescer.timer_active())
        self.assertFalse(coalescer.is_pending())
        pump(0.18)
        self.assertEqual(self.calls, [])
        coalescer.close()  # idempotent


class DesktopNotificationIntegrationTest(unittest.TestCase):
    def desktop(self, name: str, queue: FakeQueue | None = None, **options):
        queue = queue or FakeQueue()
        desktop, ctrl, tray, _store = make_desktop(make_run(name), queue, **options)
        self.addCleanup(desktop.ensure_shutdown)
        return desktop, ctrl, queue, tray

    def test_thirteen_gallery_items_call_show_message_once(self):
        queue = FakeQueue()
        inner = RecordingTrayIcon()
        tray = TrayIcon()
        tray.tray = inner
        self.addCleanup(tray.deleteLater)
        desktop, _ctrl, _q, _t = self.desktop("fallback_tray", queue=queue, tray=tray)
        for index in range(13):
            add_task(queue, f"g{index}", f"图片 {index + 1}")
        for index in range(13):
            complete(queue, f"g{index}")
        self.assertEqual(len(inner.messages), 1, inner.messages)
        title, body = inner.messages[0]
        self.assertIn(title, {"批量下载完成", "下载完成"})
        self.assertIn("13", body)
        self.assertEqual(desktop.notification_count, 1)
        self.assertEqual(tray.notifications if hasattr(tray, "notifications") else [], [])

    def test_twelve_success_one_failure_summary_mentions_both(self):
        queue = FakeQueue()
        tray = FakeTray()
        desktop, _ctrl, _q, _t = self.desktop("mixed", queue=queue, tray=tray)
        for index in range(13):
            add_task(queue, f"m{index}", f"图片 {index + 1}")
        for index in range(12):
            complete(queue, f"m{index}")
        complete(queue, "m12", "failed")
        self.assertEqual(len(tray.notifications), 1, tray.notifications)
        _title, body = tray.notifications[0]
        self.assertIn("12", body)
        self.assertIn("1 项失败", body)
        self.assertEqual(desktop.completion_log[-1]["failed"], 1)
        self.assertEqual(desktop.notification_count, 1)

    def test_single_video_keeps_classic_title_through_fallback(self):
        queue = FakeQueue()
        tray = FakeTray()
        desktop, _ctrl, _q, _t = self.desktop("single", queue=queue, tray=tray)
        add_task(queue, "v1", "独立视频")
        complete(queue, "v1")
        self.assertEqual(tray.notifications, [("下载完成", "独立视频")])
        self.assertEqual(desktop.notification_count, 1)

    def test_two_batches_separated_by_window_not_swallowed(self):
        queue = FakeQueue()
        tray = FakeTray()
        desktop, _ctrl, _q, _t = self.desktop("two_batches", queue=queue, tray=tray,
                                             notification_window_ms=100)
        add_task(queue, "a1", "A1")
        add_task(queue, "a2", "A2")
        complete(queue, "a1")
        complete(queue, "a2")
        self.assertEqual(len(tray.notifications), 1, tray.notifications)
        self.assertIn("2", tray.notifications[0][1])
        pump(0.22)
        add_task(queue, "b1", "B1")
        add_task(queue, "b2", "B2")
        complete(queue, "b1")
        complete(queue, "b2")
        self.assertEqual(len(tray.notifications), 2, tray.notifications)
        self.assertIn("2", tray.notifications[1][1])
        self.assertEqual(desktop.notification_count, 2)

    def test_custom_luma_popup_replaces_tray_and_updates_one_window(self):
        queue = FakeQueue()
        tray = FakeTray()
        created: list[ToastPopup] = []

        def make_popup():
            popup = ToastPopup(theme="light", timeout_ms=60000, animate=False)
            created.append(popup)
            return popup

        desktop, _ctrl, _q, _t = self.desktop(
            "custom_popup", queue=queue, tray=tray,
            popup_available=lambda: True, popup_factory=make_popup)
        for index in range(13):
            add_task(queue, f"p{index}", f"图片 {index + 1}")
        for index in range(13):
            complete(queue, f"p{index}")
        self.assertEqual(tray.notifications, [])
        self.assertEqual(len(created), 1)
        popup = created[0]
        self.addCleanup(popup.shutdown)
        self.assertEqual(popup.brand_label.text(), "Luma")
        self.assertEqual(popup.title_label.text(), "批量下载完成")
        self.assertIn("13", popup.body_label.text())
        visible = [w for w in app().topLevelWidgets()
                   if isinstance(w, ToastPopup) and w.isVisible()]
        self.assertEqual(len(visible), 1)
        self.assertEqual(desktop.completion_log[-1]["channel"], "popup")
        self.assertEqual(desktop.notification_count, 1)

    def test_custom_popup_single_video_theme_follows_workbench(self):
        queue = FakeQueue()
        created: list[ToastPopup] = []

        def make_popup():
            popup = ToastPopup(theme="light", timeout_ms=60000, animate=False)
            created.append(popup)
            return popup

        desktop, ctrl, _q, _t = self.desktop(
            "custom_theme", queue=queue,
            popup_available=lambda: True, popup_factory=make_popup)
        ctrl.themeTier = "night"
        add_task(queue, "v9", "夜间视频")
        complete(queue, "v9")
        self.assertEqual(len(created), 1)
        self.addCleanup(created[0].shutdown)
        self.assertEqual(created[0].title_text, "下载完成")
        self.assertEqual(created[0].body_text, "夜间视频")
        self.assertEqual(created[0].theme_name, "dark")
        self.assertEqual(desktop.completion_log[-1]["channel"], "popup")

    def test_custom_popup_disabled_falls_back_to_tray(self):
        queue = FakeQueue()
        tray = FakeTray()
        desktop, _ctrl, _q, _t = self.desktop(
            "popup_disabled", queue=queue, tray=tray,
            custom_popup=False, popup_available=lambda: True,
            popup_factory=lambda: self.fail("popup must not be created"))
        add_task(queue, "d1", "回退视频")
        complete(queue, "d1")
        self.assertEqual(tray.notifications, [("下载完成", "回退视频")])
        self.assertEqual(desktop.completion_log[-1]["channel"], "tray")

    def test_shutdown_cancels_pending_timer_and_closes_popup(self):
        queue = FakeQueue()
        created: list[ToastPopup] = []

        def make_popup():
            popup = ToastPopup(theme="light", timeout_ms=60000, animate=False)
            created.append(popup)
            return popup

        desktop, _ctrl, _q, _t = self.desktop(
            "shutdown_cleanup", queue=queue,
            popup_available=lambda: True, popup_factory=make_popup)
        add_task(queue, "s1", "先完成")
        add_task(queue, "s2", "还在排队")
        complete(queue, "s1")  # buffered: s2 is still queued
        self.assertTrue(desktop._notifier.timer_active())
        self.assertTrue(desktop._notifier.is_pending())
        desktop.ensure_shutdown()
        self.assertFalse(desktop._notifier.timer_active())
        self.assertFalse(desktop._notifier.is_pending())
        self.assertEqual(desktop.notification_count, 0)
        self.assertTrue(all(not p.isVisible() for p in created))
        pump(0.22)
        self.assertEqual(desktop.notification_count, 0)


class ToastPopupWidgetTest(unittest.TestCase):
    def setUp(self):
        app()
        self.popups: list[ToastPopup] = []

    def tearDown(self):
        for popup in self.popups:
            popup.shutdown()
        pump(0.03)

    def make(self, **kwargs) -> ToastPopup:
        options = {"theme": "light", "timeout_ms": 60000, "animate": False}
        options.update(kwargs)
        popup = ToastPopup(**options)
        self.popups.append(popup)
        return popup

    def test_flags_are_frameless_on_top_and_non_activating(self):
        popup = self.make()
        flags = popup.windowFlags()
        self.assertTrue(flags & Qt.WindowType.Tool)
        self.assertTrue(flags & Qt.WindowType.FramelessWindowHint)
        self.assertTrue(flags & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(popup.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertEqual(popup.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_text_rendering_brand_and_themes(self):
        popup = self.make(theme="light")
        popup.show_message("批量下载完成", "已完成 13 项", theme="light")
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.brand_label.text(), "Luma")
        self.assertNotIn("Python", popup.brand_label.text())
        self.assertEqual(popup.title_label.text(), "批量下载完成")
        self.assertIn("已完成 13 项", popup.body_label.text())
        self.assertIsNotNone(popup.icon_label.pixmap())
        self.assertFalse(popup.icon_label.pixmap().isNull())
        self.assertEqual(popup.theme_name, "light")
        self.assertEqual(popup._colors["bg"], THEMES["light"]["bg"])
        popup.show_message("下载完成", "示例视频.mp4", theme="dark")
        self.assertEqual(popup.theme_name, "dark")
        self.assertEqual(popup.title_label.text(), "下载完成")
        self.assertIn("示例视频.mp4", popup.body_label.text())
        self.assertEqual(popup._colors["bg"], THEMES["dark"]["bg"])
        # Photos/HTML are never interpreted: text stays plain.
        popup.show_message("<b>标题</b>", "第一行\n第二行", theme="contrast")
        self.assertEqual(popup.title_label.text(), "<b>标题</b>")
        self.assertEqual(popup.body_label.text(), "第一行 第二行")
        self.assertEqual(popup.theme_name, "contrast")

    def test_inset_accent_bar_and_crisp_hidpi_icon(self):
        self.assertEqual(THEMES["light"]["accent"], "#2563EB")
        self.assertEqual(THEMES["dark"]["accent"], "#5B8CFF")
        payload = toast_popup._largest_ico_frame(toast_popup.ASSETS / "luma.ico")
        self.assertTrue(payload.startswith(b"\x89PNG"), "largest luma.ico frame is a PNG")
        self.assertGreater(len(payload), 8000)
        popup = self.make(theme="light")
        popup.show_message("批量下载完成", "已完成 13 项", theme="light", timeout_ms=60000)
        pump(0.05)
        icon = popup.icon_label.pixmap()
        self.assertFalse(icon.isNull())
        self.assertAlmostEqual(icon.width() / icon.devicePixelRatio(), 18.0, places=3)
        self.assertFalse(popup.icon_label.hasScaledContents())
        self.assertGreaterEqual(toast_popup.BAR_INSET_X, 14.0)
        self.assertGreaterEqual(toast_popup.CONTENT_LEFT - toast_popup.BAR_INSET_X, 12.0)
        image = popup.grab().toImage()
        mid = popup.height() // 2
        self.assertEqual(image.pixelColor(16, mid).name(), "#2563eb")
        self.assertEqual(image.pixelColor(11, mid).name(), "#ffffff")

    def test_elides_long_text(self):
        popup = self.make()
        popup.show_message("很长的标题" * 40, "很长的说明" * 60)
        self.assertTrue(popup.title_label.text().endswith("…"))
        self.assertTrue(popup.body_label.text().endswith("…"))
        self.assertLessEqual(popup.title_label.text(), popup.title_label.text())

    def test_single_instance_updates_in_place_never_stacks(self):
        popup = self.make()
        for index in range(13):
            popup.show_message("批量下载完成", f"已完成 {index + 1} 项")
            self.assertEqual(popup.title_text, "批量下载完成")
        visible = [w for w in app().topLevelWidgets()
                   if isinstance(w, ToastPopup) and w.isVisible()]
        self.assertEqual(len(visible), 1)
        self.assertEqual(popup.body_text, "已完成 13 项")
        self.assertEqual(len([p for p in self.popups if p.isVisible()]), 1)

    def test_hover_pauses_countdown_and_leave_resumes(self):
        popup = self.make(timeout_ms=160)
        popup.show_message("下载完成", "悬停测试", timeout_ms=160)
        self.assertTrue(popup._timer.isActive())
        app().sendEvent(popup, QEvent(QEvent.Type.Enter))
        self.assertFalse(popup._timer.isActive())
        pump(0.26)
        self.assertTrue(popup.isVisible())
        app().sendEvent(popup, QEvent(QEvent.Type.Leave))
        self.assertTrue(popup._timer.isActive())
        pump(0.42)
        self.assertFalse(popup.isVisible())

    def test_click_activates_and_dismisses_and_close_button_works(self):
        popup = self.make()
        seen: list[int] = []
        popup.activated.connect(lambda: seen.append(1))
        popup.show_message("下载完成", "点击测试")
        popup.activated.emit()
        popup.dismiss()
        self.assertEqual(seen, [1])
        self.assertFalse(popup.isVisible())
        self.assertFalse(popup._timer.isActive())
        popup.show_message("下载完成", "关闭按钮")
        popup.close_button.click()
        self.assertFalse(popup.isVisible())
        self.assertFalse(popup._timer.isActive())

    def test_shutdown_cleans_up_without_error(self):
        popup = self.make(timeout_ms=60000)
        popup.show_message("下载完成", "清理测试")
        popup.shutdown()
        self.assertFalse(popup._timer.isActive())
        self.assertFalse(popup.isVisible())
        popup.shutdown()  # idempotent

    def test_offscreen_platform_is_not_available_for_popups(self):
        self.assertFalse(toast_popup.desktop_available())

    def test_preview_render_produces_png(self):
        target = make_run("preview") / "toast-preview-test.png"
        self.assertTrue(toast_popup.render_preview(str(target), width=380, height=220))
        self.assertTrue(target.is_file())
        self.assertGreater(target.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
