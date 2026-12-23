import os
import unittest
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import test_queue_regression as harness

setUpModule = harness.setUpModule


class TransferFlow(unittest.TestCase):
    def test_selected_stream_and_restart_boundary(self):
        case = harness.QueueTestCase()
        case.setUp()
        self.addCleanup(case.doCleanups)
        queue = case.make_video_queue()
        panel = case.make_queue(queue, case.make_pan_engine())
        task = case.enqueue_video(queue)["id"]
        queue.start_next()
        panel.tasks.setCurrentItem(panel.rows["video",task][1])
        queue.worker.transfer = dict(downloaded_bytes=1024, total_bytes=4096, speed=1024)
        queue.worker.progress.emit("下载视频", 25)
        self.assertIn("00:00:03", panel.transfer_label.text())
        self.assertIn("KiB/s", panel.tasks.currentItem().text(3))
        queue.save()
        self.assertNotIn('"transfer"',queue.path.read_text("utf8"))
        queue.worker.transfer = {}
        queue.worker.progress.emit("合并", None)
        self.assertEqual(panel.transfer_label.text(), "")
        queue.worker.completed.emit(dict(kind="result", path="video.mp4"))
        self.assertEqual(panel.tasks.currentItem().text(3), "100%")

    def test_worker_frame_whitelist_and_processing_reset(self):
        from unittest.mock import Mock
        from link_downloader.download_job import DownloadJob
        import json
        from PySide6.QtCore import QByteArray
        job = DownloadJob()
        job.request = {"operation":"download"}
        job.cancelled = False
        job.buffer = b""
        process = job.process
        job.process = Mock()
        frames = [dict(kind="progress", text="video",percent=25,
                       metrics=dict(speed=4096,downloaded_bytes=8192,secret="do not forward")),
                  dict(kind="progress",text="merge")]
        job.process.readAllStandardOutput.return_value = QByteArray(
            "".join(json.dumps(frame)+"\n" for frame in frames).encode())
        seen = []
        job.progress.connect(lambda *_: seen.append(job.transfer.copy()))
        job.read_messages()
        self.assertEqual(seen, [dict(speed=4096,downloaded_bytes=8192), {}])
        job.process = process
