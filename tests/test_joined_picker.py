"""Exercise the final picker inside its real application dialog."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from link_downloader import bilibili, youtube_playlist
from link_downloader.ui.episode_picker import EpisodePicker, EpisodeRow
from link_downloader.ui.episode_picker_model import EpisodeSelection
import test_bilibili_parts as fixtures

setUpModule = fixtures.setUpModule


class JoinedPicker(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.BilibiliPartsWindowTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.window = self.case.make_window()
        self.page = self.window.link_page
        self.page.directory.setText(str(self.case.downloads))

    def test_sparse_range(self):
        model = EpisodeSelection([EpisodeRow("1",1,"A"), EpisodeRow("2",10**9,"B")])
        self.assertEqual(model.select_numbers("1-1000000000"),2)

    def test_durations(self):
        url = "https://www.bilibili.com/video/" + fixtures.MULTI_ID + "/"
        self.case.parse(self.window, url)
        entry = self.case.select_entry(self.window, 0)
        _, parts = bilibili.parse_view(bilibili.video_ref(url), dict(pages=[
            dict(page=1,part="A",duration=73), dict(page=2,part="B",duration=-1)]))
        result = self.page.clean_parts(entry,[p.as_result() for p in parts])
        self.assertEqual(result[0]["duration_ms"],73000)
        self.assertNotIn("duration_ms",result[1])
        _, videos = youtube_playlist.read_playlist(dict(_type="playlist",entries=[
            dict(id="abcdefghijk",title="A",duration=12.5)]))
        result = self.page.clean_youtube_playlist([v.as_result() for v in videos])
        self.assertEqual(result[0]["duration_ms"],12500)

    def test_apply_filtered_range_across_list_modes(self):
        p = self.page
        self.case.parse(self.window, fixtures.PLAIN_URL)
        entry = self.case.select_entry(self.window,0)
        for mode in ("collection","space","favorites","playlist"):
            with self.subTest(mode=mode):
                rows = [dict(index=i,title="甲" if i==2 else "乙",
                             url=f"https://video.example.test/{mode}/{i}") for i in (1,2,3)]
                entry.update(mode=mode, status="ready", collection=rows, checked_indexes={1},
                             entry_states={3:"done"})
                p.show_detail(entry)
                p.batch_quality.setCurrentIndex(p.batch_quality.findData(720))
                self.assertFalse(p.collection_picker.isHidden())
                states = []
                def interact():
                    dialog = QApplication.activeModalWidget()
                    try:
                        picker = dialog.findChild(EpisodePicker)
                        picker.set_query("甲")
                        picker.range_input.setText("1-3")
                        QTest.keyClick(picker.range_input,Qt.Key.Key_Return)
                        states.append((dialog.isVisible(),picker.stats().hidden_selected,
                                       picker.checked_count()))
                    finally:
                        dialog.accept()
                QTimer.singleShot(0,interact)
                p.collection_picker.click()
                self.assertEqual(states,[(True,1,2)])
                self.assertEqual(entry["checked_indexes"],{1,2})
                with patch.object(p.video,"schedule"):
                    p.add_button.click()
                tasks = list(p.video.tasks.values())[-2:]
                self.assertEqual([t["url"] for t in tasks],[r["url"] for r in rows[:2]])
                self.assertEqual([t["height_limit"] for t in tasks],[720,720])
