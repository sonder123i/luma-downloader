"""C27: the settings centre exposes an optional per-video download directory.

Offline-only acceptance: Qt is forced offscreen, settings live in a temporary
file under .tmp/c27/, and the directory dialog is a fake. No real application
data, desktop, network or download directory is touched. Screenshots are
written to .tmp/c27/.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Force, not setdefault: this module must never open a visible desktop.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from link_downloader import settings_page as sp  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.ui import theme as theme_module  # noqa: E402
from link_downloader.ui.media_card_format import ensure_cjk_fonts  # noqa: E402

SHOTS = ROOT / ".tmp" / "c27"
SHOTS.mkdir(parents=True, exist_ok=True)

_APP = None
_FONTS: tuple[str, ...] = ()


class FakeFileDialog:
    """Records calls and returns a fixture folder; never opens a real dialog."""

    chosen = ""
    calls: list = []

    @staticmethod
    def getExistingDirectory(*args, **kwargs):
        FakeFileDialog.calls.append((args, kwargs))
        return FakeFileDialog.chosen

    @classmethod
    def reset(cls, chosen=""):
        cls.chosen = chosen
        cls.calls = []


def setUpModule():
    global _APP, _FONTS
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("VideoDirectoryUiTest")
    theme_module.configure_application(_APP)
    _FONTS = ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


class VideoDirectoryUiTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="c27-", dir=str(SHOTS))
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name).resolve()
        self.global_dir = self.root / "global-downloads"
        self.video_dir = self.root / "video-downloads"
        self.global_dir.mkdir()
        self.video_dir.mkdir()
        self.file = self.root / "not-a-folder.txt"
        self.file.write_text("fixture", encoding="utf-8")

        self.store = SettingsStore(self.root / "settings.json")
        self.store.update({
            "theme": "light",
            "default_download_dir": str(self.global_dir),
            "video_download_dir": "",
            "clipboard_watch": True,
            "minimize_to_tray": False,
            "notify_on_complete": False,
            "hotkey_enabled": False,
            "hotkey": "Ctrl+Alt+V",
        })
        FakeFileDialog.reset()
        patch = mock.patch.object(sp, "QFileDialog", FakeFileDialog)
        patch.start()
        self.addCleanup(patch.stop)

        self.dialog = sp.SettingsDialog(self.store, hotkey_supported=True, tray_available=True)
        self.addCleanup(self.dialog.deleteLater)
        self.applied = []
        self.dialog.applied.connect(self.applied.append)

    def save_shot(self, widget, name):
        image = widget.grab().toImage()
        self.assertFalse(image.isNull(), f"empty screenshot {name}")
        path = SHOTS / name
        self.assertTrue(image.save(str(path), "PNG"), f"cannot save {path}")
        return path, (image.width(), image.height())

    # -- field and copy --------------------------------------------------

    def test_video_field_starts_empty_with_scope_note(self):
        field = self.dialog.video_directory
        self.assertEqual(field.text(), "")
        self.assertTrue(field.isReadOnly())
        self.assertIn("跟随全局", field.placeholderText())
        self.assertEqual(self.dialog.directory.text(), str(self.global_dir))
        video_label = self.dialog.findChild(QLabel, "videoFieldLabel")
        self.assertIsNotNone(video_label)
        self.assertIn("视频独立默认目录", video_label.text())
        notes = [label.text() for label in self.dialog.findChildren(QLabel)
                 if label.objectName() == "hint"]
        self.assertTrue(any(
            "统一入口" in text and "视频页" in text
            and "网盘" in text and "已入队任务" in text
            for text in notes
        ), notes)

    def test_values_keep_global_and_other_settings(self):
        values = self.dialog.values()
        self.assertEqual(values["default_download_dir"], str(self.global_dir))
        self.assertEqual(values["video_download_dir"], "")
        self.assertEqual(values["theme"], "light")
        self.assertTrue(values["clipboard_watch"])
        self.assertFalse(values["minimize_to_tray"])
        self.assertFalse(values["notify_on_complete"])
        self.assertEqual(values["hotkey"], "Ctrl+Alt+V")

    # -- browse / restore-follow ----------------------------------------

    def test_browse_starts_from_global_then_current_video_dir(self):
        FakeFileDialog.reset(str(self.video_dir))
        self.dialog.video_browse_button.click()
        self.assertEqual(len(FakeFileDialog.calls), 1)
        args = FakeFileDialog.calls[0][0]
        self.assertIn("视频", args[1])
        self.assertEqual(args[2], str(self.global_dir))
        self.assertEqual(self.dialog.video_directory.text(), str(self.video_dir))

        self.dialog.video_browse_button.click()
        self.assertEqual(FakeFileDialog.calls[1][0][2], str(self.video_dir))

    def test_restore_follow_clears_only_video_dir(self):
        self.dialog.video_directory.setText(str(self.video_dir))
        self.dialog.video_reset_button.click()
        self.assertEqual(self.dialog.video_directory.text(), "")
        self.assertEqual(self.dialog.directory.text(), str(self.global_dir))
        self.dialog.save_button.click()
        self.assertEqual(len(self.applied), 1)
        self.assertEqual(self.applied[0]["video_download_dir"], "")
        self.assertEqual(self.store.get("video_download_dir"), "")
        self.assertEqual(self.store.get("default_download_dir"), str(self.global_dir))

    # -- validation and persistence -------------------------------------

    def test_valid_video_dir_saved_and_reloaded(self):
        FakeFileDialog.reset(str(self.video_dir))
        self.dialog.video_browse_button.click()
        self.dialog.save_button.click()
        self.assertEqual(len(self.applied), 1)
        self.assertEqual(self.applied[0]["video_download_dir"], str(self.video_dir))
        self.assertEqual(self.store.get("video_download_dir"), str(self.video_dir))
        reloaded = SettingsStore(self.root / "settings.json")
        self.assertEqual(reloaded.get("video_download_dir"), str(self.video_dir))
        self.assertEqual(reloaded.get("default_download_dir"), str(self.global_dir))
        self.assertTrue(reloaded.get("clipboard_watch"))
        self.assertFalse(reloaded.get("minimize_to_tray"))
        self.assertEqual(reloaded.get("hotkey"), "Ctrl+Alt+V")

    def test_invalid_video_dir_is_not_saved(self):
        for bad in ("relative/videos", str(self.root / "missing"), str(self.file)):
            with self.subTest(bad=bad):
                self.dialog.video_directory.setText(bad)
                self.dialog.save_button.click()
                self.assertFalse(self.dialog.error.isHidden())
                self.assertIn("视频独立目录", self.dialog.error.text())
                self.assertEqual(self.applied, [])
                self.assertEqual(self.store.get("video_download_dir"), "")
                self.assertEqual(self.store.get("default_download_dir"), str(self.global_dir))
        # A global-directory error still wins when both fields are invalid.
        self.dialog.video_directory.setText(str(self.video_dir))
        self.dialog.directory.setText(str(self.file))
        self.dialog.save_button.click()
        self.assertIn("默认下载目录", self.dialog.error.text())
        self.assertEqual(self.applied, [])

    # -- narrow-window screenshots --------------------------------------

    def test_narrow_window_light_dark_screenshots(self):
        self.assertTrue(_FONTS, "offscreen CJK fonts were not loaded")
        self.addCleanup(theme_module.apply_theme, _APP, "light")
        FakeFileDialog.reset(str(self.video_dir))
        self.dialog.video_browse_button.click()

        theme_module.apply_theme(_APP, "light")
        self.dialog.resize(560, 660)
        self.dialog.show()
        _APP.processEvents()
        shallow_light = self.save_shot(self.dialog, "shallow_narrow_light.png")

        theme_module.apply_theme(_APP, "dark")
        _APP.processEvents()
        shallow_dark = self.save_shot(self.dialog, "shallow_narrow_dark.png")
        theme_module.apply_theme(_APP, "light")
        _APP.processEvents()

        # Deeper hierarchy: settings dialog hosted inside a narrow panel.
        host = QWidget()
        host.setObjectName("host")
        outer = QVBoxLayout(host)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        outer.addWidget(QLabel("设置中心 · 视频目录（窄窗）"))
        inner = sp.SettingsDialog(self.store)
        inner.setWindowFlags(Qt.WindowType.Widget)
        inner.video_directory.setText(str(self.video_dir))
        outer.addWidget(inner)
        outer.addWidget(QLabel("其他面板占位"))
        host.resize(600, 760)
        host.show()
        _APP.processEvents()
        deep_light = self.save_shot(host, "deep_narrow_light.png")

        theme_module.apply_theme(_APP, "dark")
        _APP.processEvents()
        deep_dark = self.save_shot(host, "deep_narrow_dark.png")
        theme_module.apply_theme(_APP, "light")
        _APP.processEvents()
        inner.deleteLater()
        host.deleteLater()

        self.assertEqual(
            [path.name for path, _ in (shallow_light, shallow_dark, deep_light, deep_dark)],
            ["shallow_narrow_light.png", "shallow_narrow_dark.png",
             "deep_narrow_light.png", "deep_narrow_dark.png"],
        )
        for path, size in (shallow_light, shallow_dark, deep_light, deep_dark):
            self.assertGreater(size[0], 0)
            self.assertLess(size[0], 900, f"{path.name} is not narrow")
        self.assertEqual(shallow_light[1][0], self.dialog.width())
        self.assertEqual(deep_light[1][0], host.width())
        self.assertGreaterEqual(deep_light[1][0], shallow_light[1][0])


if __name__ == "__main__":
    unittest.main()
