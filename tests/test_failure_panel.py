"""C16 queue integration. Never call the desktop clipboard."""
import unittest
from unittest.mock import patch
from tests import test_queue_regression as h

setUpModule = h.setUpModule


class FailurePanelTest(unittest.TestCase):
    def setUp(self):
        case = h.QueueTestCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        q = self.queue = case.make_video_queue()
        panel = self.panel = case.make_queue(q, case.make_pan_engine())
        self.addCleanup(panel.close)
        for name in ("private.mp4", "other.mp4"):
            task = case.enqueue_video(q, name)
            q.commit_task(dict(task, status="failed", error="HTTP 429 https://private/token"))
            panel.tasks.setCurrentItem(panel.rows["video", task["id"]][1])
        self.assertTrue(panel.copy_diagnostic_button.isHidden())
        panel.diagnostic_button.click()
        self.assertFalse(panel.copy_diagnostic_button.isHidden())

    @patch("link_downloader.download_queue.QApplication")
    def test_only_explicit_copy_uses_safe_labels(self, app):
        self.panel.copy_diagnostic_button.click()
        write = app.clipboard.return_value.setText
        write.assert_called_once()
        text = write.call_args.args[0]
        self.assertIn("稍后", text)
        for secret in ("private", "token", ".mp4", "https", self.panel.selected()["id"]):
            self.assertNotIn(secret, text)

    @patch("link_downloader.download_queue.QApplication")
    def test_changing_selection_collapses_and_filtering_clears(self, app):
        p = self.panel
        other = next(key for key in self.queue.tasks if key != p.selected()["id"])
        p.tasks.setCurrentItem(p.rows["video", other][1])
        self.assertFalse(p.diagnostic_button.isChecked())
        p.diagnostic_button.click()
        p.query.setText("no-such-file")
        self.assertTrue(p.diagnostic_button.isHidden())
        self.assertEqual(p.diagnostic_text.text(), "")
        p.copy_diagnostic()
        app.clipboard.assert_not_called()

    def test_recovery_clears_diagnostic(self):
        p = self.panel
        self.queue.commit_task(dict(p.selected(), status="queued", error=""))
        self.assertTrue(p.copy_diagnostic_button.isHidden())
        self.assertEqual(p.failure_hint.text(), "")
