"""Offline picker actions with sparse numbers and subsequent manual changes."""
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.controller import RealStageController


class EpisodeActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.c = RealStageController(data_dir=Path(folder.name), start_engine=False, enable_preview_jobs=False)
        self.addCleanup(self.c.shutdown)
        self.rows = [dict(itemKey=f"parts:{n}", number=n, title=f"episode {n}", group="one",
                          selectable=True, checked=False, state="idle", qualityState="ready", qualities=[dict(value=720, label="720P", codecs=["h264"])],
                          workId="BV1ParityA02", part=n) for n in (1, 5, 9)]
        entry = dict(entryKey="fixture", source="video", mode="parts", status="ready",
                     title="fixture", canEnqueue=True, episodeGroups=["one"], episodeGroup="one",
                     subItems=self.rows)
        self.c.parsedEntriesModel.append_entries([entry])
        self.c.activateEntry("fixture")
        self.model = self.c.episodeListModel

    def picker(self):
        root = Path("link_downloader/next_ui/qml").resolve()
        self.engine = QQmlEngine()
        theme = QQmlComponent(self.engine, QUrl.fromLocalFile(str(root / "StageTokens.qml")))
        self.tokens = theme.create()
        component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(root / "EpisodePicker.qml")))
        self.components = (theme, component)
        self.assertTrue(component.isReady(), component.errorString())
        picker = component.createWithInitialProperties(dict(
            stage=self.c, tokens=self.tokens, available=640, width=960,
            entry=dict(entryKey="fixture", episodeGroups=["one"], episodeGroup="one")))
        self.assertIsInstance(picker, QQuickItem)
        self.app.processEvents()
        return picker

    def test_sparse_filtered_range_and_atomic_rejection(self):
        picker = self.picker()
        picker.setProperty("query", "episode 9")
        picker.setProperty("rangeText", "1-5，5—9")
        self.assertTrue(picker.applyRange())
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:9"])
        picker.setProperty("query", "")
        for invalid in ("1,10", "1,,5", "5-1", "0"):
            picker.setProperty("rangeText", invalid)
            self.assertFalse(picker.applyRange())
            self.assertEqual(picker.property("rangeState"), "error")
            self.assertEqual(self.model.visibleCheckedKeys(), ["parts:9"])

    def prepare_submission(self):
        self.c.updateParams({"saveDirectory": self.folder})
        self.c._video_queue.schedule = lambda: None
        base = "https://www.bilibili.com/video/BV1ParityA02"
        self.c._private_urls["fixture"] = base
        self.c._private_sub_urls["fixture"] = {f"parts:{n}": f"{base}?p={n}" for n in (1, 5, 9)}
        self.c.setSubItemsBatch("fixture", ["parts:1", "parts:5"], [])

    def test_missing_one_link_never_queues_a_subset(self):
        self.prepare_submission()
        del self.c._private_sub_urls["fixture"]["parts:5"]
        warnings = []
        self.c.toast.connect(lambda message, level: warnings.append(message))
        self.assertFalse(self.c.enqueueEntry("fixture"))
        self.assertIn("重新解析", warnings[-1])
        self.assertFalse(self.c._video_queue.tasks)
        self.assertEqual(self.model.selectedCount, 2)

    def test_swapped_valid_links_do_not_submit(self):
        self.prepare_submission()
        urls = self.c._private_sub_urls["fixture"]
        urls["parts:1"], urls["parts:5"] = urls["parts:5"], urls["parts:1"]
        self.assertFalse(self.c.enqueueEntry("fixture"))
        self.assertFalse(self.c._video_queue.tasks)
        self.assertEqual(self.model.selectedCount, 2)

    def test_sixty_rows_reorder_filter_and_undo_across_batch_boundary(self):
        parsed = self.c.parsedEntriesModel
        rows = [dict(self.rows[0], itemKey=f"parts:{n}", part=n, number=n, title=f"row-{n:02}")
                for n in range(1, 61)]
        parsed.update_entry("fixture", {"subItems": rows})
        self.c.setSubItemsBatch("fixture", ["parts:1", "parts:50", "parts:51"], [])
        self.c.setSubItemChecked("fixture", "parts:60", True)
        self.model.setFilter("one", "row-51", False)
        parsed.update_entry("fixture", {"subItems": list(reversed(parsed.raw_entry("fixture")["subItems"]))})
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:51"])
        self.assertEqual(self.model.hiddenSelected, 3)
        self.assertEqual(self.c.undoEpisodeSelection("fixture"), 3)
        self.model.setFilter("one", "", False)
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:60"])
        self.c.setSubItemChecked("fixture", "parts:60", False)
        self.assertEqual(self.model.selectedCount, 0)

    def test_wrong_work_or_page_cannot_open_confirmation(self):
        self.prepare_submission()
        self.c.setSubItemChecked("fixture", "parts:5", False)
        for target in ("BV1OtherA01?p=1", "BV1ParityA02?p=5", "BV1ParityA02?p=1&p=5"):
            with self.subTest(target=target):
                self.c._private_sub_urls["fixture"]["parts:1"] = "https://www.bilibili.com/video/" + target
                self.assertFalse(self.c.openOutputConfirmation("fixture"))
        self.assertFalse(self.c._video_queue.tasks)

    def test_duplicate_key_with_unchecked_row_is_ambiguous(self):
        self.prepare_submission()
        rows = self.c.parsedEntriesModel.raw_entry("fixture")["subItems"]
        rows.append(dict(rows[0], checked=False))
        self.assertFalse(self.c.enqueueEntry("fixture"))
        self.assertFalse(self.c._video_queue.tasks)

    def test_partial_acceptance_retries_only_rejected_episode(self):
        self.prepare_submission()
        self.c.setSubItemChecked("fixture", "parts:9", True)
        queue = self.c._video_queue
        original = queue.enqueue
        requests = []

        def reject_once(**kwargs):
            requests.append(kwargs["url"])
            return None if len(requests) == 3 else original(**kwargs)

        queue.enqueue = reject_once
        self.assertTrue(self.c.enqueueEntry("fixture"))
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:9"])
        self.assertTrue(self.c.enqueueEntry("fixture"))
        self.assertEqual(requests, [self.c._private_sub_urls["fixture"][f"parts:{n}"] for n in (1, 5, 9, 9)])
        self.assertEqual(len(queue.tasks), 3)
        self.assertFalse(self.c.enqueueEntry("fixture"))
        self.assertEqual(len(requests), 4)

    def test_empty_link_map_never_queues_the_parent(self):
        self.prepare_submission()
        self.c._private_sub_urls.clear()
        self.assertFalse(self.c.enqueueEntry("fixture"))
        self.assertFalse(self.c._video_queue.tasks)

    def test_confirmation_cannot_silently_drop_a_selection(self):
        self.prepare_submission()
        del self.c._private_sub_urls["fixture"]["parts:5"]
        self.assertFalse(self.c.openOutputConfirmation("fixture"))
        self.assertIn("重新解析", self.c.outputConfirm["error"])
        self.assertFalse(self.c.outputConfirm["token"])
        self.assertFalse(self.c._video_queue.tasks)

    def test_undo_invalidates_previous_confirmation(self):
        self.prepare_submission()
        self.c.setSubItemsBatch("fixture", [], ["parts:5"])
        self.assertTrue(self.c.openOutputConfirmation("fixture"))
        token = self.c.outputConfirm["token"]
        self.assertEqual(self.c.undoEpisodeSelection("fixture"), 1)
        self.assertFalse(self.c.submitOutputConfirmation(token))
        self.assertFalse(self.c._video_queue.tasks)

    def test_large_sparse_range_only_returns_existing_selectable_keys(self):
        rows = [dict(self.rows[0], selectable=False),
                dict(self.rows[1], itemKey="parts:1000000000", number=1000000000)]
        self.model.sync_items("fixture", rows)
        self.assertEqual(self.model.rangeUncheckedKeys("1-1000000000,2-999999999"), ["parts:1000000000"])

    def test_undo_preserves_later_single_pick(self):
        self.c.setSubItemsBatch("fixture", ["parts:5"], [])
        self.c.setSubItemChecked("fixture", "parts:9", True)
        self.assertEqual(self.c.undoEpisodeSelection("fixture"), 1)
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:9"])

    def test_undo_respects_manual_override_of_same_key(self):
        self.c.setGroupChecked("fixture", "one", True)
        self.c.setSubItemChecked("fixture", "parts:5", False)
        self.c.setSubItemChecked("fixture", "parts:5", True)
        self.assertEqual(self.c.undoEpisodeSelection("fixture"), 2)
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:5"])

    def test_undo_preserves_added_rows_after_refresh(self):
        self.c.setSubItemsBatch("fixture", ["parts:1"], [])
        subs = self.c.parsedEntriesModel.raw_entry("fixture")["subItems"]
        self.c.parsedEntriesModel.update_entry("fixture", {"subItems": [
            *subs, dict(self.rows[0], itemKey="parts:12", number=12, checked=True)]})
        self.assertEqual(self.c.undoEpisodeSelection("fixture"), 1)
        self.assertEqual(self.model.visibleCheckedKeys(), ["parts:12"])

    def test_auth_change_mid_episode_batch_stops_remaining_and_preserves_enqueued(self):
        self.prepare_submission()
        self.c.setSubItemsBatch("fixture", ["parts:1", "parts:5", "parts:9"], [])
        self.c.parsedEntriesModel.update_entry("fixture", {"site": "bilibili"})
        orig_enqueue = self.c._video_queue.enqueue
        seen_urls = []

        def enqueue_and_switch(**kwargs):
            seen_urls.append(kwargs["url"])
            result = orig_enqueue(**kwargs)
            if len(seen_urls) == 1:
                self.c.authorization_changed("bilibili")
            return result

        self.c._video_queue.enqueue = enqueue_and_switch
        toasts = []
        self.c.toast.connect(lambda msg, level: toasts.append((msg, level)))
        self.assertTrue(self.c.enqueueEntry("fixture"))
        # Only episode 1 submitted; episodes 5 & 9 stopped; already-accepted task preserved.
        self.assertEqual(len(seen_urls), 1)
        self.assertEqual(len(self.c._video_queue.tasks), 1)
        self.assertIn("账号状态已变化", toasts[-1][0])
        self.assertFalse(self.c.parsedEntriesModel.get_entry("fixture")["canEnqueue"])

    def test_auth_change_mid_add_all_ready_stops_remaining_entries(self):
        self.c.updateParams({"saveDirectory": self.folder})
        self.c._video_queue.schedule = lambda: None
        entries = []
        for idx in (1, 2, 3):
            key = f"single_{idx}"
            url = f"https://www.bilibili.com/video/BV1AuthBatch0{idx}"
            self.c._private_urls[key] = url
            entries.append(dict(
                entryKey=key, source="video", mode="single", status="ready", site="bilibili",
                title=f"video {idx}", canEnqueue=True, subItems=[],
                qualities=[dict(value=720, label="720P", codecs=["h264"])],
            ))
        self.c.parsedEntriesModel.append_entries(entries)
        orig_enqueue = self.c._video_queue.enqueue
        seen_urls = []

        def enqueue_and_switch(**kwargs):
            seen_urls.append(kwargs["url"])
            result = orig_enqueue(**kwargs)
            if len(seen_urls) == 1:
                self.c.authorization_changed("bilibili")
            return result

        self.c._video_queue.enqueue = enqueue_and_switch
        self.c.addAllReady()
        self.assertEqual(len(seen_urls), 1)
        self.assertEqual(len(self.c._video_queue.tasks), 1)
        self.assertIn("账号状态已变化", self.c._batch_report["skipped"])

    def test_output_confirmation_invalidated_on_auth_change(self):
        self.prepare_submission()
        self.c.setSubItemsBatch("fixture", [], ["parts:5"])
        self.c.parsedEntriesModel.update_entry("fixture", {"site": "bilibili"})
        self.assertTrue(self.c.openOutputConfirmation("fixture"))
        old_token = self.c.outputConfirm["token"]
        self.c.authorization_changed("bilibili")
        self.assertTrue(self.c.outputConfirm.get("stale"))
        self.assertFalse(self.c.submitOutputConfirmation(old_token))
        self.assertFalse(self.c._video_queue.tasks)

    def test_pan_login_state_transition_bumps_auth_generation_and_dismisses_confirm(self):
        gen0 = self.c._auth_generation
        # Initial snapshot population does not count as an account transition.
        self.c._set_pan_login("baidu", True, False)
        self.assertEqual(self.c._auth_generation, gen0)
        # Same state repeated is also a no-op.
        self.c._set_pan_login("baidu", True, False)
        self.assertEqual(self.c._auth_generation, gen0)
        # Transitioning to expired/logged out bumps auth generation & dismisses pending pan confirmation.
        dismissed = []
        orig_dismiss = self.c._pan_open_flow.dismiss_confirmation
        self.c._pan_open_flow.dismiss_confirmation = lambda: (dismissed.append(True) or True)
        try:
            self.c._set_pan_login("baidu", False, True)
        finally:
            self.c._pan_open_flow.dismiss_confirmation = orig_dismiss
        self.assertEqual(self.c._auth_generation, gen0 + 1)
        self.assertEqual(len(dismissed), 1)
