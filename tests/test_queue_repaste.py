"""Local recovery of private URLs after reopening the Windows queue."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from link_downloader.next_ui.controller import RealStageController


class RepasteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = Path(__file__).resolve().parents[1] / ".tmp"
        root.mkdir(exist_ok=True)
        td = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(td.cleanup)
        self.c = RealStageController(data_dir=Path(td.name), start_engine=False, enable_preview_jobs=False)
        self.addCleanup(lambda: self.c and self.c.shutdown())
        self.c.navigate("queue")
        self.model = self.c.downloadQueueModel
        self.q = self.c._video_queue
        self.task = dict(provider="video", name="sample.mp4", percent=0, saveDir=td.name,
                         authRequired=True, url="https://example.invalid/movie", error="timeout")

    def add(self, tid, status, **extra):
        self.assertTrue(self.q.commit_task(dict(self.task, id=tid, status=status, **extra)))
        return self.model.get_task("video:" + tid)

    def test_missing_link_is_not_a_network_failure(self):
        for status in ("failed", "paused", "cancelled"):
            row = self.add(status, status)
            self.assertEqual(row["recoveryAction"], "repaste")
            self.assertFalse(row["canAutoRetry"])
            self.assertFalse(row["canRetryInDirectory"])
        self.assertEqual(self.model.batchCounts["retry"], 0)
        self.assertEqual(self.model.batchCounts["resume"], 0)
        self.c.toggleNetworkRetry("video:failed")
        self.assertFalse(self.c._network_retries.plans)
        self.c.queueBatch("retry")
        self.c.queueBatch("resume")
        with patch.object(self.q, "retry") as retry:
            self.c.recoverTask("video:failed")
            self.assertEqual(self.c.activeRoute, "entry")
            self.c.navigate("queue")
            self.c.resumeTask("video:paused")
            self.assertEqual(self.c.activeRoute, "entry")
            retry.assert_not_called()
        self.assertEqual(self.q.tasks["failed"]["status"], "failed")
        self.assertEqual(self.q.tasks["paused"]["status"], "paused")

    def test_live_session_still_allows_network_retry(self):
        self.q.private_urls["live"] = "https://example.invalid/movie?token=fixture-only"
        row = self.add("live", "failed")
        self.assertTrue(row["canAutoRetry"])
        self.assertNotIn("fixture-only", str(row))
        self.assertNotIn("fixture-only", self.q.path.read_text("utf8"))
        self.c.toggleNetworkRetry("video:live")
        self.assertIn("live", self.c._network_retries.plans)
        self.q.private_urls.clear()
        self.c._network_retries.plans["live"] = (1, 0)
        with patch.object(self.q, "retry") as retry:
            self.c._network_retries.fire()
            retry.assert_not_called()
        self.assertEqual(self.model.get_task("video:live")["recoveryAction"], "repaste")

    def test_reopen_and_click_primary_action(self):
        import os
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self.skipTest("Requires an isolated offscreen Qt session")
        from PySide6.QtCore import QEvent, QUrl, QPointF, Qt
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtTest import QTest
        from link_downloader.next_ui.image_provider import StageImageProvider

        self.q.private_urls["saved"] = "https://example.invalid/movie?token=fixture-only"
        self.add("saved", "failed")
        self.c.shutdown()
        self.c = None
        provider = StageImageProvider()
        reopened = RealStageController(data_dir=Path(self.task["saveDir"]), start_engine=False,
                                       enable_preview_jobs=False, image_provider=provider)
        self.addCleanup(reopened.shutdown)
        reopened.navigate("queue")
        self.assertEqual(reopened.downloadQueueModel.get_task("video:saved")["recoveryAction"], "repaste")
        engine = QQmlApplicationEngine()
        engine.addImageProvider("stage", provider)
        engine.rootContext().setContextProperty("stage", reopened)
        main = Path(__file__).resolve().parents[1] / "link_downloader/next_ui/qml/Main.qml"
        engine.load(QUrl.fromLocalFile(str(main)))
        self.assertTrue(engine.rootObjects())
        win = engine.rootObjects()[0]
        win.resize(1280, 800)

        def find_button(item):
            if item.objectName() == "queuePrimary-video:saved" and item.isVisible():
                return item
            for child in item.childItems():
                found = find_button(child)
                if found is not None:
                    return found
            return None

        try:
            for _ in range(40):
                QTest.qWait(25)
                button = find_button(win.contentItem())
                if button is not None and button.width() > 0:
                    break
            self.assertIsNotNone(button)
            self.assertEqual(button.property("text"), "重新粘贴")
            pos = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, pos)
            self.assertEqual(reopened.activeRoute, "entry")
            self.assertEqual(reopened._video_queue.tasks["saved"]["status"], "failed")
        finally:
            win.hide()
            engine.deleteLater()
            self.app.sendPostedEvents(engine, QEvent.DeferredDelete)

    def test_reopened_placeholder_does_not_absorb_clean_url_or_move_checkpoint(self):
        folder = Path(self.task["saveDir"])
        args = dict(name="fixture", directory=str(folder), height=None, reuse_pending=True)
        public = "https://example.invalid/movie.mp4"
        private = public + "?token=fixture-only"
        with patch.object(self.q, "schedule"):
            old = self.q.enqueue(url=private, **args)
            self.assertEqual(old["url"], public)
            self.assertTrue(old["authRequired"])
            self.assertTrue(self.q.commit_task(dict(old, status="paused")))
        part = self.q._checkpoint_paths(old, folder)[0]
        part.write_bytes(b"original partial bytes")
        self.c.shutdown()
        self.c = None
        reopened = RealStageController(data_dir=folder, start_engine=False, enable_preview_jobs=False)
        self.addCleanup(reopened.shutdown)
        queue = reopened._video_queue
        with patch.object(queue, "schedule"):
            clean = queue.enqueue(url=public, **args)
            self.assertNotEqual(clean["id"], old["id"])
            self.assertEqual(queue.enqueue(url=public, **args)["id"], clean["id"])
            fresh = queue.enqueue(url=private, **args)
            self.assertNotIn(fresh["id"], {old["id"], clean["id"]})
            self.assertEqual(queue.enqueue(url=private, **args)["id"], fresh["id"])
        self.assertEqual(queue.tasks[old["id"]]["status"], "paused")
        self.assertNotIn(old["id"], queue.private_urls)
        self.assertNotIn("fixture-only", queue.path.read_text("utf8"))
        self.assertEqual(part.read_bytes(), b"original partial bytes")
        self.assertNotIn(part, queue._checkpoint_paths(fresh, folder))

    def test_attachment_needs_the_same_private_link_as_parent(self):
        with patch.object(self.q, "schedule"):
            parent = self.q.enqueue(url="https://example.invalid/movie.mp4?token=fixture-only",
                                    name="fixture", directory=self.task["saveDir"], height=None,
                                    attachments={"download_cover": True})
        child, = [t for t in self.q.tasks.values() if t.get("parent_id") == parent["id"]]
        self.assertTrue(child.get("authRequired"))
        self.assertIn(child["id"], self.q.private_urls)
        self.assertNotIn("fixture-only", self.q.path.read_text("utf8"))
        self.q.private_urls.clear()
        self.assertTrue(self.q.commit_task(dict(child, status="paused")))
        row = self.model.get_task("video:" + child["id"])
        self.assertEqual(row["recoveryAction"], "repaste")

    def test_entry_does_not_select_paused_placeholder(self):
        url = "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"
        self.assertTrue(self.c.updateParams({"saveDirectory": self.task["saveDir"]}))
        self.c.navigate("entry")
        hits = []
        self.c.entryEnqueued.connect(lambda entry, task: hits.append(task))
        with patch.object(self.q, "schedule"):
            self.c.submitMixedText(url)
            self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
            first, = self.q.tasks.values()
            # Simulate a restored private task with the same canonical address
            # and output options as the newly submitted public page.
            self.assertTrue(self.q.commit_task(dict(first, status="paused", authRequired=True)))
            self.c.navigate("queue")
            self.c.recoverTask("video:" + first["id"])
            self.assertEqual(self.c.activeRoute, "entry")
            for _ in range(2):
                self.c.submitMixedText(url)
                self.assertTrue(self.c.enqueueEntry(self.c.selectedEntryKey))
        self.assertEqual(len(hits), 2)
        self.assertNotEqual(hits[0], hits[1])
        self.assertEqual(len(self.q.tasks), 2)
        self.assertEqual(self.q.tasks[first["id"]]["status"], "paused")
        self.assertNotIn("already_pending", self.q.path.read_text("utf8"))

    def reopen_fixture(self, records):
        import json
        path = self.q.path
        self.c.shutdown()
        self.c = None
        doc = {"fixture": "preserve", "tasks": records}
        data = json.dumps(doc, indent=2).encode("utf8")
        path.write_bytes(data)
        self.c = RealStageController(data_dir=path.parent, start_engine=False, enable_preview_jobs=False)
        self.c.navigate("queue")
        self.q = self.c._video_queue
        self.model = self.c.downloadQueueModel
        self.assertTrue(self.q.writable, self.q.error)
        self.assertEqual(path.read_bytes(), data)

    def test_legacy_child_before_parent_recovers_without_rewriting(self):
        import json
        parent = dict(self.task, id="parent", status="completed")
        child = dict(parent, id="cover", parent_id="parent", status="paused", operation="download_cover")
        child.pop("authRequired")
        self.reopen_fixture([child, parent])
        self.assertEqual(self.model.get_task("video:cover")["recoveryAction"], "repaste")
        self.assertEqual(self.model.batchCounts["resume"], 0)
        self.c.recoverTask("video:cover")
        self.assertEqual(self.c.activeRoute, "entry")
        self.assertEqual(self.q.tasks["cover"]["status"], "paused")
        self.q.save()
        stored = json.loads(self.q.path.read_text("utf8"))
        self.assertEqual(stored["fixture"], "preserve")
        self.assertEqual(stored["tasks"], [dict(child, authRequired=True), parent])

    def test_legacy_matching_requires_parent_and_same_locator(self):
        parent = dict(self.task, id="parent", status="paused")
        child = dict(parent, id="audio", parent_id="parent", status="failed",
                     operation="download_original_audio")
        child.pop("authRequired")
        cases = [dict(child, id="orphan", parent_id="missing"),
                 dict(child, id="different", url="https://example.invalid/other"),
                 dict(child, id="unrelated", operation="download"),
                 dict(child, id="plain-child", parent_id="plain")]
        plain = dict(parent, id="plain")
        plain.pop("authRequired")
        self.reopen_fixture([parent, plain, child, *cases])
        self.assertTrue(self.q.tasks["audio"].get("authRequired"))
        for record in cases:
            self.assertNotIn("authRequired", self.q.tasks[record["id"]])

    def test_batch_rechecks_missing_link_before_mutating_queue(self):
        self.add("paused", "paused")
        self.add("failed", "failed")
        self.q.private_urls["live"] = "https://example.invalid/movie?token=fixture-only"
        self.add("live", "paused")
        with patch.object(self.q, "schedule"):
            self.assertEqual(self.q.batch_waiting(["paused", "live"], resume=True), {"live"})
            self.assertEqual(self.q.retry_failed(["failed"]), set())
        self.assertEqual(self.q.tasks["paused"]["status"], "paused")
        self.assertEqual(self.q.tasks["failed"]["status"], "failed")
        self.assertEqual(self.q.tasks["live"]["status"], "queued")
        self.assertNotIn("fixture-only", self.q.path.read_text("utf8"))

    def test_staged_product_keeps_single_item_recovery(self):
        row = self.add("stage", "paused", stageHold=True)
        self.assertNotEqual(row["recoveryAction"], "repaste")
        with patch.object(self.q, "retry") as retry:
            self.c.resumeTask("video:stage")
            retry.assert_called_once_with("stage")
