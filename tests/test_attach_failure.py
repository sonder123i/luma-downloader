"""Regression: a failed cancellable-job attach is not masked by cancel()."""
import unittest
from unittest import mock

from PySide6.QtCore import QProcess

from link_downloader import download_job


class AttachFailureTest(unittest.TestCase):
    def test_cancel_does_not_turn_start_error_into_cancelled(self):
        job = download_job.DownloadJob()
        job.active = True
        job.cancelled = False
        job._start_failed = False
        job.stage = None
        job.buffer = b""
        job.process = mock.MagicMock()
        job.process.state.return_value = QProcess.ProcessState.Running
        job.job_handle = None
        job.release_job = mock.MagicMock()
        with mock.patch.object(download_job, "attach_process", side_effect=OSError("no job")):
            job.send_request(1234)
        self.assertTrue(job._start_failed)
        self.assertIn("无法启动", job.outcome["text"])
        # A late cancel must not rewrite the startup error.
        job.cancel()
        outcomes = []
        job.completed.connect(lambda outcome: outcomes.append(outcome))
        job.process_finished(0, QProcess.ExitStatus.NormalExit)
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0]["kind"], "error")
        self.assertIn("无法启动", outcomes[0]["text"])


if __name__ == "__main__":
    unittest.main()
