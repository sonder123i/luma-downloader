from pathlib import Path
import unittest
from tests import test_audio_extract as h
from link_downloader.settings import SettingsStore

setUpModule = h.setUpModule


class OutputPreferenceTest(unittest.TestCase):
    setUp = h.AudioUiOptionTest.setUp
    select = h.AudioUiOptionTest.select
    add = h.AudioUiOptionTest.add

    def test_stored_audio_reaches_queue(self):
        path = Path(self.temp.name) / "prefs.json"
        SettingsStore(path).set("video_default_output", "audio")
        self.page.default_output = SettingsStore(path).get("video_default_output")
        self.select(h.add_ready_entry(self.page, h.AUDIO_URL))
        self.add()
        self.assertEqual(self.video.calls[0]["operation"], "download_audio")

    def test_cover_can_be_overridden(self):
        self.page.default_output = "cover"
        self.select(h.add_ready_entry(self.page, h.AUDIO_URL))
        self.assertEqual(self.combo.currentData(), "cover")
        self.combo.setCurrentIndex(0)
        self.add()
        self.assertEqual(self.video.calls[0].get("operation", "download"), "download")

    def test_bulk_ignores_audio_preference(self):
        self.page.default_output = "audio"
        entry = h.add_ready_entry(self.page, h.AUDIO_URL)
        self.select(entry)
        self.assertEqual(self.combo.currentData(), "audio")
        self.page.add_entry(entry, bulk=True)
        self.assertEqual(self.video.calls[0].get("operation", "download"), "download")

    def test_invalid_defaults_fall_back(self):
        store = SettingsStore(Path(self.temp.name) / "prefs.json")
        for invalid in (None, [], "subtitle", "clip"):
            store.set("video_default_output", invalid)
            self.assertEqual(store.get("video_default_output"), "video")
