import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from link_downloader.settings import SettingsStore
from link_downloader.__main__ import VideoWindow


class VideoDirectoryTest(unittest.TestCase):
    def test_persistence(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/".tmp") as tmp:
            path = Path(tmp)/"prefs.json"
            store = SettingsStore(path)
            self.assertEqual(store.get("video_download_dir"), "")
            store.set("video_download_dir", tmp)
            self.assertEqual(SettingsStore(path).get("video_download_dir"), tmp)
            store.set("video_download_dir", "../relative")
            self.assertEqual(SettingsStore(path).get("video_download_dir"), "")

    def test_local_override_keeps_pan_and_manual_selection(self):
        w = MagicMock()
        w.default_folder = w.video_folder = "global"
        w.directory.text.return_value = "global"
        w.link_page.directory.text.return_value = "manual"
        w.pan.directory.text.return_value = "global"
        VideoWindow.apply_settings(w, dict(default_download_dir="global", video_download_dir="video"))
        w.directory.setText.assert_called_once_with("video")
        w.link_page.directory.setText.assert_not_called()
        w.pan.engine.set_download_dir.assert_not_called()
        w.pan.directory.setText.assert_called_once_with("global")

    def test_reset_to_new_default(self):
        w = MagicMock()
        w.default_folder, w.video_folder = "global", "video"
        w.directory.text.return_value = w.link_page.directory.text.return_value = "video"
        w.pan.directory.text.return_value = "global"
        VideoWindow.apply_settings(w, dict(default_download_dir="next", video_download_dir=""))
        for field in (w.directory, w.link_page.directory, w.pan.directory):
            field.setText.assert_called_once_with("next")
        w.pan.engine.set_download_dir.assert_called_once_with("next")
