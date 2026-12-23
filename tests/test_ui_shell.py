"""Offline checks for the presentation shell: theme, settings, clipboard, import.

These tests never touch the real user configuration: every store is created in
a temporary directory and the clipboard watcher runs against a stub clipboard.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QObject, QPoint, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QTreeWidgetItem  # noqa: E402

from link_downloader import settings as settings_module  # noqa: E402
from link_downloader.clipboard_watch import ClipboardWatcher  # noqa: E402
from link_downloader.hotkey import GlobalHotkey, parse_sequence  # noqa: E402
from link_downloader.link_input import parse_links  # noqa: E402
from link_downloader.import_links import (  # noqa: E402
    collect_dropped,
    decode_text,
    link_lines,
    read_text_file,
)
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.icons import pixmap  # noqa: E402

_APP = None

VIDEO = "https://www.bilibili.com/video/BV1xx411c7mD"
BAIDU = "https://pan.baidu.com/s/1AbCdEfGhIjK"


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])


class ThemeTest(unittest.TestCase):
    def test_both_modes_render_a_complete_stylesheet(self):
        light = theme_module.build_stylesheet(theme_module.LIGHT)
        dark = theme_module.build_stylesheet(theme_module.DARK)
        for css in (light, dark):
            self.assertIn("QPushButton#primary", css)
            self.assertIn("QToolButton#navButton", css)
            self.assertNotIn("$", css)
        self.assertNotEqual(light, dark)
        self.assertIn(theme_module.DARK.surface, dark)
        self.assertIn(theme_module.LIGHT.surface, light)

    def test_mode_normalisation_and_system_resolution(self):
        self.assertEqual(theme_module.normalize_mode("DARK"), "dark")
        self.assertEqual(theme_module.normalize_mode(""), "system")
        self.assertEqual(theme_module.normalize_mode("purple"), "system")
        self.assertIn(theme_module.resolved_mode("system"), {"light", "dark"})
        self.assertEqual(theme_module.resolved_mode("light"), "light")

    def test_palette_is_applied_to_the_application(self):
        palette = theme_module.apply_theme(_APP, "dark")
        self.assertEqual(palette.name, "dark")
        self.assertEqual(theme_module.current_mode(), "dark")
        self.assertIn(theme_module.DARK.bg, _APP.styleSheet())
        theme_module.apply_theme(_APP, "light")

    def test_icons_are_drawn_for_every_named_glyph(self):
        names = (
            "link", "video", "cloud", "queue", "history", "settings", "sun", "moon",
            "folder", "search", "download", "check", "warning", "info", "close",
            "tray", "keyboard", "clipboard", "file", "refresh", "play", "globe",
            "contrast", "open", "pause", "plus", "filter",
        )
        for name in names:
            canvas = pixmap(name, "#2f6fed", 20, 2.0)
            self.assertFalse(canvas.isNull(), name)
            self.assertEqual(canvas.width(), 40, name)

    def test_expressive_icons_and_gemini_qss_tokens_render(self):
        for name in ("sparkle", "sparkles", "sidebar-toggle"):
            canvas = pixmap(name, theme_module.LIGHT.accent, 20, 2.0)
            self.assertFalse(canvas.isNull(), name)
            self.assertEqual(canvas.width(), 40, name)
        for palette in (theme_module.LIGHT, theme_module.DARK):
            for field in (
                "tertiary",
                "tertiary_soft",
                "surface_container",
                "surface_container_high",
                "surface_container_highest",
            ):
                self.assertTrue(getattr(palette, field), field)
            css = theme_module.build_stylesheet(palette)
            for selector in (
                "QFrame#composerShell",
                "QFrame#heroBanner",
                "QToolButton#sidebarToggle",
                "QLabel#headerBadge",
            ):
                self.assertIn(selector, css)
            self.assertNotIn("$", css)


class SettingsStoreTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="ui-settings-")
        self.addCleanup(self._temp.cleanup)
        self.path = Path(self._temp.name) / "settings.json"

    def test_defaults_are_returned_without_a_file(self):
        store = SettingsStore(self.path)
        self.assertEqual(store.get("theme"), "system")
        self.assertFalse(store.get("clipboard_watch"))
        self.assertTrue(store.get("minimize_to_tray"))
        self.assertFalse(self.path.exists())

    def test_values_round_trip_and_are_sanitised(self):
        store = SettingsStore(self.path)
        store.set("theme", "DARK")
        store.set("clipboard_watch", 1)
        store.set("hotkey", "  ")
        self.assertEqual(store.get("theme"), "dark")
        self.assertTrue(store.get("clipboard_watch"))
        self.assertEqual(store.get("hotkey"), "Ctrl+Alt+D")
        again = SettingsStore(self.path)
        self.assertEqual(again.get("theme"), "dark")
        self.assertTrue(again.get("clipboard_watch"))

    def test_unknown_keys_survive_a_save(self):
        self.path.write_text(json.dumps({"theme": "light", "future": {"a": 1}}), encoding="utf-8")
        store = SettingsStore(self.path)
        store.set("theme", "dark")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["future"], {"a": 1})
        self.assertEqual(data["theme"], "dark")

    def test_corrupt_file_falls_back_to_defaults(self):
        self.path.write_text("{not json", encoding="utf-8")
        store = SettingsStore(self.path)
        self.assertEqual(store.get("theme"), "system")
        self.assertTrue(store.error)

    def test_download_dir_prefers_configured_value(self):
        store = SettingsStore(self.path)
        self.assertEqual(store.download_dir("C:/fallback"), "C:/fallback")
        store.set("default_download_dir", "C:/chosen")
        self.assertEqual(store.download_dir("C:/fallback"), "C:/chosen")

    def test_settings_path_uses_the_app_folder(self):
        path = settings_module.settings_path()
        self.assertEqual(path.name, "settings.json")
        self.assertEqual(path.parent.name, "LinkDownloadDesktop")


class StubClipboard:
    def __init__(self, text=""):
        self._text = text
        self.listeners = []

    def text(self):
        return self._text

    def set(self, text):
        self._text = text
        for listener in list(self.listeners):
            listener()

    class _Signal:
        def __init__(self, owner):
            self.owner = owner

        def connect(self, slot):
            self.owner.listeners.append(slot)

        def disconnect(self, slot):
            self.owner.listeners.remove(slot)

    @property
    def dataChanged(self):
        return self._Signal(self)


class ClipboardWatcherTest(unittest.TestCase):
    def make(self):
        clipboard = StubClipboard()
        watcher = ClipboardWatcher(delay=0)
        watcher.clipboard = clipboard
        found = []
        watcher.found.connect(lambda text, count: found.append((text, count)))
        return watcher, clipboard, found

    def test_disabled_watcher_never_emits(self):
        watcher, clipboard, found = self.make()
        watcher._scan()
        clipboard.set(f"看看这个 {VIDEO}")
        watcher._scan()
        self.assertEqual(found, [])

    def test_enabled_watcher_offers_each_text_once(self):
        watcher, clipboard, found = self.make()
        watcher._enabled = True
        watcher._last = ""
        clipboard.set(f"看看这个 {VIDEO}")
        watcher._scan()
        watcher._scan()
        self.assertEqual(found, [(f"看看这个 {VIDEO}", 1)])
        clipboard.set("普通文字，没有链接")
        watcher._scan()
        self.assertEqual(len(found), 1)

    def test_counts_mixed_links_and_ignores_oversized_text(self):
        watcher, clipboard, found = self.make()
        watcher._enabled = True
        watcher._last = ""
        clipboard.set(f"{VIDEO}\n{BAIDU}")
        watcher._scan()
        self.assertEqual(found[0][1], 2)
        clipboard.set("x" * 9000 + VIDEO)
        watcher._scan()
        self.assertEqual(len(found), 1)


class ImportLinksTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="ui-import-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)

    def test_decode_handles_utf8_bom_and_gb18030(self):
        self.assertEqual(decode_text("链接".encode("utf-8-sig")), "链接")
        self.assertEqual(decode_text("链接".encode("gb18030")), "链接")

    def test_read_text_file_reports_missing_and_large_files(self):
        text, error = read_text_file(self.root / "missing.txt")
        self.assertEqual(text, "")
        self.assertIn("无法读取", error)
        big = self.root / "big.txt"
        big.write_bytes(b"x" * (600 * 1024))
        text, error = read_text_file(big)
        self.assertEqual(text, "")
        self.assertIn("超过", error)

    def test_link_lines_deduplicate_and_keep_order(self):
        lines = link_lines(f"{VIDEO}\n{VIDEO}\n{BAIDU}")
        self.assertEqual(lines, [VIDEO, BAIDU])

    def test_collect_dropped_reads_text_files_and_skips_others(self):
        good = self.root / "links.txt"
        good.write_text(f"{VIDEO}\n", encoding="utf-8")
        binary = self.root / "image.png"
        binary.write_bytes(b"\x89PNG\r\n")
        merged, notes, errors = collect_dropped([good, binary], "拖入的链接")
        self.assertIn(VIDEO, merged)
        self.assertIn("拖入的链接", merged)
        self.assertIn("links.txt", notes)
        self.assertTrue(any("image.png" in message for message in errors))


class DialogTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="ui-dialog-")
        self.addCleanup(self._temp.cleanup)
        self.store = SettingsStore(Path(self._temp.name) / "settings.json")

    def test_settings_dialog_collects_and_saves_values(self):
        from link_downloader.settings_page import SettingsDialog

        dialog = SettingsDialog(self.store, hotkey_supported=True, tray_available=True)
        self.addCleanup(dialog.deleteLater)
        dialog.theme.setCurrentIndex(dialog.theme.findData("dark"))
        dialog.clipboard.setChecked(True)
        dialog.tray.setChecked(False)
        dialog.directory.setText(self._temp.name)
        applied = []
        dialog.applied.connect(applied.append)
        dialog.save()
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["theme"], "dark")
        self.assertTrue(self.store.get("clipboard_watch"))
        self.assertFalse(self.store.get("minimize_to_tray"))
        self.assertEqual(self.store.get("default_download_dir"), self._temp.name)

    def test_invalid_default_directory_is_not_saved(self):
        from link_downloader.settings_page import SettingsDialog

        dialog = SettingsDialog(self.store, hotkey_supported=True, tray_available=True)
        self.addCleanup(dialog.deleteLater)
        for path in (".", str(Path(self._temp.name) / "missing")):
            dialog.directory.setText(path)
            dialog.save()
            self.assertFalse(self.store.get("default_download_dir"))
            self.assertTrue(dialog.error.text())

    def test_settings_dialog_blocks_a_file_as_download_folder(self):
        from link_downloader.settings_page import SettingsDialog

        file_path = Path(self._temp.name) / "not-a-folder.txt"
        file_path.write_text("x", encoding="utf-8")
        dialog = SettingsDialog(self.store, hotkey_supported=False, tray_available=False)
        self.addCleanup(dialog.deleteLater)
        dialog.directory.setText(str(file_path))
        dialog.save()
        self.assertTrue(dialog.error.isVisibleTo(dialog))
        self.assertFalse(self.store.get("default_download_dir"))

    def test_onboarding_and_about_build(self):
        from link_downloader.about_dialog import AboutDialog
        from link_downloader.onboarding import OnboardingDialog

        onboarding = OnboardingDialog()
        self.addCleanup(onboarding.deleteLater)
        self.assertIn("欢迎", onboarding.windowTitle())
        about = AboutDialog()
        self.addCleanup(about.deleteLater)
        self.assertIn("关于", about.windowTitle())


class FakeTray:
    def __init__(self):
        self.notifications = []

    def notify(self, title, body, **kwargs):
        self.notifications.append((title, body))
        return True

    def hide(self):
        return None

    def show(self):
        return None


class StubEngine(QObject):
    """Stand-in for the cloud engine so the window builds without a process."""

    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self, data_dir, download_dir=""):
        super().__init__()
        self.data_dir = Path(data_dir)
        self.download_dir = download_dir
        self.running = False
        self.online = False
        self.closing = False

    def start(self):
        return None

    def shutdown(self):
        return None

    def request(self, method, params=None, callback=None):
        return None


class WindowIntegrationTest(unittest.TestCase):
    """The window keeps its old entry points while the shell is restyled."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="ui-window-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.store = SettingsStore(self.root / "settings.json")

    def make_window(self):
        from unittest import mock

        from link_downloader import __main__ as main_module
        from link_downloader import pan_page as pan_page_module

        with mock.patch.object(
            pan_page_module, "PanEngine", lambda *a, **k: StubEngine(self.root / "pan")
        ), mock.patch.object(main_module.TrayIcon, "available", return_value=False),              mock.patch.object(main_module.GlobalHotkey, "register", return_value=False):
            window = main_module.VideoWindow(self.store)
        window.tray = FakeTray()
        self.addCleanup(window.quit_app)
        return window

    def test_old_entry_points_and_navigation_still_work(self):
        window = self.make_window()
        self.assertEqual(window.tabs.count(), 5)
        self.assertIs(window.tabs.currentWidget(), window.link_page)
        for index, page in enumerate(
            (window.link_page, window.tabs.widget(1), window.pan, window.queue, window.history_page)
        ):
            window.tabs.setCurrentIndex(index)
            self.assertIs(window.tabs.currentWidget(), page)
            self.assertEqual(window.sidebar.current_index(), index)
        window.tabs.setCurrentWidget(window.pan)
        self.assertIs(window.tabs.currentWidget(), window.pan)
        window.tabs.setCurrentWidget(window.link_page)
        self.assertIs(window.tabs.currentWidget(), window.link_page)

    def test_default_folder_updates_all_pages_and_idle_engine(self):
        from link_downloader.pan_engine import PanEngine

        window = self.make_window()
        engine = window.pan.engine
        engine.probe = None
        engine.closing = False
        engine.set_download_dir = PanEngine.set_download_dir.__get__(engine)
        window.apply_settings({"default_download_dir": str(self.root)})
        for field in (window.directory, window.link_page.directory, window.pan.directory):
            self.assertEqual(field.text(), str(self.root))
        self.assertEqual(engine.download_dir, str(self.root))

    def test_pan_override_survives_classic_restart_and_default_change(self):
        pan = self.root / "pan-override"
        pan.mkdir()
        self.store.set("pan_download_dir", str(pan))
        self.store = SettingsStore(self.root / "settings.json")
        window = self.make_window()
        self.assertEqual(window.pan.directory.text(), str(pan))
        window.apply_settings({"default_download_dir": str(self.root)})
        self.assertEqual(window.pan.directory.text(), str(pan))
        self.assertEqual(window.link_page.directory.text(), str(self.root))

    def test_running_engine_keeps_folder_and_custom_pan_selection(self):
        from link_downloader.pan_engine import PanEngine

        window = self.make_window()
        engine = window.pan.engine
        engine.set_download_dir = PanEngine.set_download_dir.__get__(engine)
        engine.download_dir = window.default_folder
        previous = engine.download_dir
        window.pan.directory.setText("D:/custom")
        engine.running = True
        try:
            window.apply_settings({"default_download_dir": str(self.root)})
            self.assertEqual(engine.download_dir, previous)
            self.assertEqual(window.pan.directory.text(), "D:/custom")
            self.assertIn("重启", window.statusBar().currentMessage())
        finally:
            engine.running = False

    def test_theme_switch_updates_palette_and_persists(self):
        window = self.make_window()
        window.toggle_theme()
        self.assertEqual(window.theme_mode, "dark")
        self.assertEqual(self.store.get("theme"), "dark")
        self.assertIn("QPushButton#primary", window.styleSheet())
        window.toggle_theme()
        self.assertEqual(window.theme_mode, "light")

    def test_clipboard_banner_needs_a_confirmation(self):
        window = self.make_window()
        page = window.link_page
        page.offer_clipboard("https://www.bilibili.com/video/BV1xx411c7mD", 1)
        self.assertTrue(page.clip_banner.isVisibleTo(window))
        page.dismiss_clipboard()
        self.assertFalse(page.clip_banner.isVisibleTo(window))
        self.assertEqual(page.text.toPlainText(), "")
        page.offer_clipboard("https://www.bilibili.com/video/BV1xx411c7mD", 1)
        page.import_clipboard()
        self.assertIn("BV1xx411c7mD", page.text.toPlainText())
        self.assertFalse(page.clip_banner.isVisibleTo(window))

    def test_import_appends_to_the_input_and_reports_failures(self):
        window = self.make_window()
        page = window.link_page
        links = self.root / "links.txt"
        links.write_text(
            chr(10).join(["https://www.bilibili.com/video/BV1xx411c7mD", ""]) + chr(10), encoding="utf-8"
        )
        page.accept_drop([str(links)], "")
        self.assertIn("BV1xx411c7mD", page.text.toPlainText())
        binary = self.root / "image.png"
        binary.write_bytes(bytes([137, 80, 78, 71]))
        page.accept_drop([str(binary)], "")
        self.assertIn("image.png", page.notice.text())

    def test_pan_completion_notifies_once_from_live_events(self):
        window = self.make_window()
        window.settings.set("notify_on_complete", True)
        tray = window.tray
        task = {"id": "p1", "provider": "baidu", "status": "running", "name": "网盘.zip"}
        window.notify_pan_event("tasks", {"updated": [dict(task)]})
        self.assertEqual(tray.notifications, [])
        done = {**task, "status": "completed"}
        window.notify_pan_event("tasks", {"updated": [dict(done)]})
        window.notify_pan_event("progress", {"items": [dict(done)]})
        self.assertEqual(tray.notifications, [("下载完成", "网盘.zip")])

    def test_initial_and_restart_completions_are_silent(self):
        window = self.make_window()
        window.settings.set("notify_on_complete", True)
        window.notify_pan_event("tasks", {"updated": [
            {"id": "old", "provider": "quark", "status": "completed", "name": "旧任务"},
        ]})
        self.assertEqual(window.tray.notifications, [])

    def test_video_and_pan_ids_are_separate(self):
        window = self.make_window()
        window.settings.set("notify_on_complete", True)
        window.notify_video_task({"id": "1", "status": "completed", "name": "视频"})
        window.notify_pan_event("tasks", {"updated": [
            {"id": "1", "provider": "mega", "status": "running", "name": "网盘"},
            {"id": "1", "provider": "mega", "status": "completed", "name": "网盘"},
        ]})
        self.assertEqual(
            window.tray.notifications,
            [("下载完成", "视频"), ("下载完成", "网盘")],
        )

    def test_narrow_window_buttons_stay_inside_the_scroll_viewport(self):
        window = self.make_window()
        window.resize(940, 620)
        window.show()
        _APP.processEvents()
        _APP.processEvents()
        page = window.link_page
        viewport = page.scroll.viewport()
        names = (
            "login_button", "youtubeLoginButton", "import_button",
            "bulk_button", "clear_button", "inspect_web_button", "parse_button",
        )
        self.assertTrue(page.buttons_row2.isVisibleTo(page))
        for name in names:
            button = getattr(page, name)
            self.assertFalse(button.isHidden(), name)
            origin = button.mapTo(viewport, QPoint(0, 0))
            self.assertGreaterEqual(origin.x(), viewport.rect().left(), name)
            self.assertLessEqual(
                origin.x() + button.width(), viewport.rect().right(), name
            )

    def test_wide_window_keeps_one_action_row(self):
        window = self.make_window()
        window.resize(1200, 880)
        window.show()
        _APP.processEvents()
        _APP.processEvents()
        page = window.link_page
        self.assertFalse(page._buttons_compact)
        self.assertFalse(page.buttons_row2.isVisibleTo(page))
        viewport = page.scroll.viewport()
        origin = page.parse_button.mapTo(viewport, QPoint(0, 0))
        self.assertLessEqual(origin.x() + page.parse_button.width(), viewport.rect().right())

    def test_notification_switch_is_respected(self):
        window = self.make_window()
        window.settings.set("notify_on_complete", False)
        window.notify_video_task({"id": "v", "status": "completed", "name": "视频"})
        window.notify_pan_event("tasks", {"updated": [
            {"id": "p", "provider": "baidu", "status": "running", "name": "网盘"},
            {"id": "p", "provider": "baidu", "status": "completed", "name": "网盘"},
        ]})
        self.assertEqual(window.tray.notifications, [])

    def test_bulk_add_queues_simple_videos_and_reports_the_rest(self):
        window = self.make_window()
        page = window.link_page
        page.text.setPlainText(
            chr(10).join(["https://www.bilibili.com/video/BV1xx411c7mD", "https://pan.baidu.com/s/1AbCdEfGhIjK"]))
        for result in parse_links(page.text.toPlainText()):
            page.add_result(result)
        video_entry = page.entries[0]
        video_entry.update(status="ready", title="示例视频", heights=[720], duration_ms=1000)
        page.set_row_status(video_entry, "解析完成")
        page.add_all_ready()
        self.assertEqual(video_entry["status"], "queued")
        self.assertIn("网盘分享", page.notice.text())

    def test_select_all_toggles_every_row(self):
        window = self.make_window()
        page = window.link_page
        tree = page.parts_tree
        tree.clear()
        for index in range(3):
            item = QTreeWidgetItem(tree)
            item.setText(0, f"P{index + 1}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked)
        page.check_all(tree, True)
        self.assertTrue(all(
            tree.topLevelItem(index).checkState(0) == Qt.CheckState.Checked
            for index in range(3)
        ))
        page.check_all(tree, False)
        self.assertTrue(all(
            tree.topLevelItem(index).checkState(0) == Qt.CheckState.Unchecked
            for index in range(3)
        ))

    def test_minimize_to_tray_hides_instead_of_closing(self):
        window = self.make_window()
        window.show()
        app = _APP
        app.processEvents()
        window.close()
        self.assertFalse(window.isVisible())
        window.quit_app()
        app.processEvents()

    def test_manual_sidebar_toggle_overrides_auto_resize(self):
        window = self.make_window()
        window.resize(1200, 880)
        window.show()
        _APP.processEvents()
        self.assertFalse(window.sidebar.has_manual_override())
        self.assertEqual(window.sidebar.width(), 220)
        window.sidebar.collapse_button.click()
        _APP.processEvents()
        self.assertTrue(window.sidebar.has_manual_override())
        self.assertTrue(window.compact_sidebar)
        self.assertEqual(window.sidebar.width(), 68)
        window.resize(1260, 880)
        _APP.processEvents()
        self.assertEqual(window.sidebar.width(), 68)
        window.sidebar.collapse_button.click()
        _APP.processEvents()
        self.assertFalse(window.compact_sidebar)
        self.assertEqual(window.sidebar.width(), 220)

    def test_gemini_workspace_hero_badge_detail_and_focus_states(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QFocusEvent

        window = self.make_window()
        window.resize(1200, 880)
        window.show()
        _APP.processEvents()
        page = window.link_page
        self.assertTrue(page.hero_banner.isVisibleTo(window))
        self.assertFalse(page.detail.isVisibleTo(window))
        self.assertFalse(page.results_header.badge.isVisibleTo(window))
        self.assertFalse(page.notice.isVisibleTo(window))

        _APP.sendEvent(page.text, QFocusEvent(QEvent.Type.FocusIn))
        self.assertEqual(page.composer.property("focused"), "true")
        _APP.sendEvent(page.text, QFocusEvent(QEvent.Type.FocusOut))
        self.assertEqual(page.composer.property("focused"), "false")

        for result in parse_links(VIDEO):
            page.add_result(result)
        page.entries[0].update(status="ready", title="Gemini 状态切换测试", heights=[720])
        page.set_row_status(page.entries[0], "解析完成")
        page.summarize()
        _APP.processEvents()
        self.assertFalse(page.hero_banner.isVisibleTo(window))
        self.assertTrue(page.detail.isVisibleTo(window))
        self.assertTrue(page.results_header.badge.isVisibleTo(window))
        self.assertEqual(page.results_header.badge.text(), "1 条")
        self.assertTrue(page.notice.isVisibleTo(window))

        page.clear()
        _APP.processEvents()
        self.assertTrue(page.hero_banner.isVisibleTo(window))
        self.assertFalse(page.detail.isVisibleTo(window))
        self.assertFalse(page.results_header.badge.isVisibleTo(window))
        self.assertFalse(page.notice.isVisibleTo(window))

    def test_batch2_tabs_and_dialogs_theme_refresh(self):
        from link_downloader.settings_page import SettingsDialog

        window = self.make_window()
        window.resize(1200, 880)
        window.show()
        _APP.processEvents()

        window.toggle_theme()
        self.assertEqual(window.theme_mode, "dark")
        for index in range(5):
            window.tabs.setCurrentIndex(index)
            _APP.processEvents()
            self.assertEqual(window.sidebar.current_index(), index)
        self.assertEqual(window.pan.parse_button.objectName(), "primary")
        self.assertEqual(window.queue.resume_button.objectName(), "primary")
        self.assertEqual(window.history_page.reopen_button.objectName(), "primary")
        self.assertEqual(window.history_page.copy_path_button.objectName(), "copyPath")
        self.assertEqual(window.history_page.relocate_button.objectName(), "relocate")

        dlg = SettingsDialog(self.store, window, hotkey_supported=True, tray_available=True)
        self.addCleanup(dlg.deleteLater)
        dlg.theme.setCurrentIndex(dlg.theme.findData("light"))
        _APP.processEvents()
        self.assertEqual(window.theme_mode, "light")


class HotkeyTest(unittest.TestCase):
    def test_sequence_parsing(self):
        modifiers, key = parse_sequence("Ctrl+Alt+D")
        self.assertEqual(key, ord("D"))
        self.assertTrue(modifiers & 0x0002)
        self.assertTrue(modifiers & 0x0001)
        self.assertEqual(parse_sequence("Ctrl+F5")[1], 0x74)
        with self.assertRaises(ValueError):
            parse_sequence("")
        with self.assertRaises(ValueError):
            parse_sequence("Ctrl+")
        with self.assertRaises(ValueError):
            parse_sequence("D")
        with self.assertRaises(ValueError):
            parse_sequence("Ctrl+Nope")

    def test_unsupported_platform_reports_a_reason(self):
        hotkey = GlobalHotkey("Ctrl+Alt+D")
        self.assertEqual(GlobalHotkey.supported(), sys.platform.startswith("win"))
        hotkey.unregister()
        self.assertFalse(hotkey.registered)


if __name__ == "__main__":
    unittest.main()
