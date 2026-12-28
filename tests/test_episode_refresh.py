"""Offline regressions for filtered selections during episode refresh."""
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.models import EpisodeListModel


def episode(number, title, group="one", checked=False):
    return dict(itemKey=f"part:{number}", number=number, title=title, group=group,
                checked=checked, selectable=True, state="idle")


class EpisodeRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.model = EpisodeListModel()
        self.rows = [episode(1, "match"), episode(2, "other")]
        self.model.load_entry("entry", self.rows, ["one"], "one")

    def test_reordering_keeps_toggle_bound_to_key(self):
        rows = list(reversed(self.rows))
        self.model.sync_items("entry", rows)
        self.assertTrue(self.model.sync_checked("entry", "part:1", True))
        self.assertEqual(self.model.visibleCheckedKeys(), ["part:1"])
        self.assertFalse(rows[0]["checked"])

    def test_same_list_mutation_updates_search_and_group(self):
        self.model.setFilter("one", "match", False)
        self.rows[0]["title"] = "other"
        self.rows[1]["title"] = "match"
        self.model.sync_items("entry", self.rows)
        self.assertEqual(self.model.visibleKeys(), ["part:2"])
        self.model.sync_items("entry", self.rows, ["one", "two"])
        self.model.setFilter("one", "", False)
        self.rows[0]["group"] = "two"
        self.model.sync_items("entry", self.rows)
        self.assertEqual(self.model.visibleKeys(), ["part:2"])

    def test_size_change_preserves_query_and_hide_checked(self):
        self.model.setFilter("one", "match", True)
        rows = [*self.rows, episode(3, "match", checked=True), episode(4, "MATCH")]
        self.model.sync_items("entry", rows)
        self.assertEqual(self.model.visibleKeys(), ["part:1", "part:4"])
        self.assertEqual(self.model.hiddenSelected, 1)
        self.model.sync_items("other", [episode(5, "other")], ["one"])
        self.assertEqual(self.model.visibleKeys(), ["part:5"])

    def test_review_across_groups_restores_filter_and_survives_refresh(self):
        rows = [episode(1, "match"), episode(2, "match", checked=True),
                episode(3, "other", "two", True), episode(4, "other", "two")]
        self.model.load_entry("entry", rows, ["one", "two"], "one")
        self.model.setFilter("one", "match", True)
        self.assertEqual(self.model.visibleKeys(), ["part:1"])
        self.model.reviewSelection(True)
        self.assertEqual(self.model.visibleKeys(), ["part:2", "part:3"])
        self.model.sync_items("entry", list(reversed(rows)))
        self.assertEqual(self.model.visibleKeys(), ["part:3", "part:2"])
        self.model.sync_checked("entry", "part:3", False)
        self.assertEqual(self.model.visibleKeys(), ["part:2"])
        self.model.reviewSelection(False)
        self.assertEqual(self.model.visibleKeys(), ["part:1"])
        self.model.reviewSelection(True)
        self.model.load_entry("new", self.rows)
        self.assertFalse(self.model.reviewing)

    def test_status_only_does_not_reset_view(self):
        resets = []
        self.model.modelReset.connect(lambda: resets.append(True))
        self.model.sync_items("entry", [dict(row, checked=True) for row in self.rows])
        self.assertFalse(resets)
        self.assertEqual(self.model.selectedCount, 2)

    def test_picker_actions_follow_refreshed_search_results(self):
        root = Path(__file__).resolve().parents[1] / ".tmp"
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            ctrl = RealStageController(data_dir=Path(folder), start_engine=False, enable_preview_jobs=False)
            try:
                parsed = ctrl.parsedEntriesModel
                parsed.append_entries([dict(entryKey="entry", source="video", mode="parts", status="ready",
                                            title="fixture", episodeGroups=["one"], episodeGroup="one",
                                            subItems=self.rows)])
                ctrl.activateEntry("entry")
                model = ctrl.episodeListModel
                from PySide6.QtCore import QUrl
                from PySide6.QtQml import QQmlComponent, QQmlEngine
                from PySide6.QtQuick import QQuickItem

                qml = Path(__file__).resolve().parents[1] / "link_downloader/next_ui/qml"
                engine = QQmlEngine()
                theme = QQmlComponent(engine, QUrl.fromLocalFile(str(qml / "StageTokens.qml")))
                tokens = theme.create()
                component = QQmlComponent(engine, QUrl.fromLocalFile(str(qml / "EpisodePicker.qml")))
                self.assertTrue(component.isReady(), component.errorString())
                picker = component.createWithInitialProperties(dict(
                    stage=ctrl, tokens=tokens, available=640, width=960,
                    entry=dict(entryKey="entry", episodeGroups=["one"], episodeGroup="one")))
                self.assertIsInstance(picker, QQuickItem)
                picker.setProperty("query", "match")
                self.app.processEvents()
                parsed.update_entry("entry", {"subItems": list(reversed(self.rows))})
                picker.selectAllFiltered()
                self.assertEqual(model.selectedCount, 1)
                self.assertEqual(model.visibleCheckedKeys(), ["part:1"])
                self.assertEqual(ctrl.undoEpisodeSelection("entry"), 1)
                ctrl.setSubItemChecked("entry", "part:1", True)
                checked = [s["itemKey"] for s in parsed.raw_entry("entry")["subItems"] if s["checked"]]
                self.assertEqual(checked, ["part:1"])
                self.assertEqual(model.hiddenSelected, 0)
            finally:
                ctrl.shutdown()
