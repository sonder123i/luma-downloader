"""C28: the settings centre exposes the unified-entry single-video default output.

Offline-only acceptance: Qt is forced offscreen, settings live in a temporary
file under .tmp/c28/, the directory dialog is a fake, and no real desktop,
network, clipboard or download path is touched. Screenshots (shallow/deep,
light/dark, narrow) are written to .tmp/c28/.
"""

from __future__ import annotations

import json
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

SHOTS = ROOT / ".tmp" / "c28"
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
    _APP.setApplicationName("DefaultOutputUiTest")
    theme_module.configure_application(_APP)
    _FONTS = ensure_cjk_fonts()
    theme_module.apply_theme(_APP, "light")


class DefaultOutputUiTest(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="c28-", dir=str(SHOTS))
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name).resolve()
        self.downloads = self.root / "downloads"
        self.downloads.mkdir()
        self.settings_path = self.root / "settings.json"

        self.store = SettingsStore(self.settings_path)
        self.store.update({
            "theme": "light",
            "default_download_dir": str(self.downloads),
            "video_download_dir": "",
            "clipboard_watch": False,
            "minimize_to_tray": True,
            "notify_on_complete": True,
            "hotkey_enabled": False,
            "hotkey": "Ctrl+Alt+D",
        })
        FakeFileDialog.reset(str(self.downloads))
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

    # -- control, choices and copy --------------------------------------

    def test_three_choices_default_video_and_batch_note(self):
        combo = self.dialog.video_default_output
        self.assertEqual([combo.itemData(i) for i in range(combo.count())],
                         ["video", "audio", "cover"])
        self.assertEqual([combo.itemText(i) for i in range(combo.count())],
                         ["视频", "仅音频（MP3）", "仅封面"])
        self.assertEqual(combo.currentData(), "video")
        self.assertEqual(combo.objectName(), "videoDefaultOutputCombo")
        self.assertEqual(combo.accessibleName(), "单视频默认输出")
        label = self.dialog.findChild(QLabel, "videoDefaultOutputLabel")
        self.assertIsNotNone(label)
        self.assertEqual(label.text(), "单视频默认输出")
        notes = [item.text() for item in self.dialog.findChildren(QLabel)
                 if item.objectName() == "hint"]
        self.assertTrue(any("统一入口" in text and "批量" in text and "视频" in text
                            for text in notes), notes)

    def test_other_settings_are_still_exposed(self):
        values = self.dialog.values()
        self.assertEqual(values["video_default_output"], "video")
        self.assertEqual(values["theme"], "light")
        self.assertEqual(values["default_download_dir"], str(self.downloads))
        self.assertEqual(values["video_download_dir"], "")
        self.assertFalse(values["clipboard_watch"])
        self.assertTrue(values["minimize_to_tray"])
        self.assertTrue(values["notify_on_complete"])
        self.assertFalse(values["hotkey_enabled"])
        self.assertEqual(values["hotkey"], "Ctrl+Alt+D")
        for widget in (self.dialog.theme, self.dialog.directory,
                       self.dialog.video_directory, self.dialog.clipboard,
                       self.dialog.tray, self.dialog.notify, self.dialog.hotkey_edit):
            self.assertTrue(widget.isEnabled(), widget.objectName() or type(widget).__name__)

    def test_missing_key_falls_back_to_video(self):
        legacy = self.root / "legacy.json"
        legacy.write_text(json.dumps({
            "theme": "light",
            "default_download_dir": str(self.downloads),
        }), encoding="utf-8")
        dialog = sp.SettingsDialog(SettingsStore(legacy))
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.video_default_output.currentData(), "video")

    def test_invalid_stored_value_falls_back_to_video(self):
        for bad in ("subtitle", "clip", ""):
            with self.subTest(bad=bad):
                self.store.set("video_default_output", bad)
                dialog = sp.SettingsDialog(self.store)
                self.addCleanup(dialog.deleteLater)
                self.assertEqual(dialog.video_default_output.currentData(), "video")

    # -- settings read-back --------------------------------------------

    def test_settings_readback_round_trip(self):
        for value in ("audio", "cover", "video"):
            with self.subTest(value=value):
                dialog = sp.SettingsDialog(self.store)
                self.addCleanup(dialog.deleteLater)
                combo = dialog.video_default_output
                combo.setCurrentIndex(combo.findData(value))
                seen = []
                dialog.applied.connect(seen.append)
                dialog.save_button.click()

                self.assertEqual(len(seen), 1)
                self.assertEqual(seen[0]["video_default_output"], value)
                self.assertEqual(self.store.get("video_default_output"), value)
                raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
                self.assertEqual(raw["video_default_output"], value)

                reopened = sp.SettingsDialog(SettingsStore(self.settings_path))
                self.addCleanup(reopened.deleteLater)
                self.assertEqual(reopened.video_default_output.currentData(), value)
                self.assertEqual(reopened.values()["default_download_dir"], str(self.downloads))
                self.assertEqual(reopened.values()["theme"], "light")
                self.assertEqual(reopened.values()["hotkey"], "Ctrl+Alt+D")
                self.assertTrue(reopened.notify.isChecked())
                self.assertEqual(FakeFileDialog.calls, [])

    def test_stored_choice_is_selected_on_open(self):
        for value in ("audio", "cover"):
            with self.subTest(value=value):
                self.store.set("video_default_output", value)
                dialog = sp.SettingsDialog(self.store)
                self.addCleanup(dialog.deleteLater)
                self.assertEqual(dialog.video_default_output.currentData(), value)
                self.assertEqual(dialog.values()["video_default_output"], value)

    # -- shallow / deep / narrow rendering ------------------------------

    def test_shallow_deep_narrow_render_screenshots(self):
        self.assertTrue(_FONTS, "offscreen CJK fonts were not loaded")
        self.addCleanup(theme_module.apply_theme, _APP, "light")
        combo = self.dialog.video_default_output
        combo.setCurrentIndex(combo.findData("cover"))
        self.assertEqual(combo.currentData(), "cover")

        theme_module.apply_theme(_APP, "light")
        self.dialog.resize(560, 660)
        self.dialog.show()
        _APP.processEvents()
        self.assertTrue(combo.isVisible())
        self.assertGreater(combo.width(), 0)
        shallow_light = self.save_shot(self.dialog, "c28_shallow_narrow_light.png")

        theme_module.apply_theme(_APP, "dark")
        _APP.processEvents()
        shallow_dark = self.save_shot(self.dialog, "c28_shallow_narrow_dark.png")
        theme_module.apply_theme(_APP, "light")
        _APP.processEvents()

        # Deeper hierarchy: settings dialog hosted inside a narrow panel.
        host = QWidget()
        outer = QVBoxLayout(host)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        outer.addWidget(QLabel("设置中心 · 单视频默认输出（窄窗）"))
        inner = sp.SettingsDialog(self.store)
        inner.setWindowFlags(Qt.WindowType.Widget)
        inner.video_default_output.setCurrentIndex(
            inner.video_default_output.findData("audio"))
        outer.addWidget(inner)
        outer.addWidget(QLabel("其他面板占位"))
        host.resize(600, 760)
        host.show()
        _APP.processEvents()
        self.assertTrue(inner.video_default_output.isVisible())
        self.assertEqual(inner.video_default_output.currentData(), "audio")
        deep_light = self.save_shot(host, "c28_deep_narrow_light.png")

        theme_module.apply_theme(_APP, "dark")
        _APP.processEvents()
        deep_dark = self.save_shot(host, "c28_deep_narrow_dark.png")
        theme_module.apply_theme(_APP, "light")
        _APP.processEvents()
        inner.deleteLater()
        host.deleteLater()

        shots = (shallow_light, shallow_dark, deep_light, deep_dark)
        self.assertEqual([path.name for path, _ in shots], [
            "c28_shallow_narrow_light.png", "c28_shallow_narrow_dark.png",
            "c28_deep_narrow_light.png", "c28_deep_narrow_dark.png",
        ])
        for path, size in shots:
            self.assertTrue(path.is_file() and path.stat().st_size > 0, path)
            self.assertGreater(size[0], 0)
            self.assertLess(size[0], 900, f"{path.name} is not narrow")
        self.assertEqual(shallow_light[1][0], self.dialog.width())
        self.assertEqual(deep_light[1][0], host.width())


if __name__ == "__main__":
    unittest.main()
