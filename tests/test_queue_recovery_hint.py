"""C21 / E03: honest recovery hints for selected local interrupted tasks.

Offline only: the fake job and fake engine from test_queue_regression replace
every subprocess. Checkpoints are small local fixture files; no network,
account, desktop, clipboard or real engine is touched.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_fixture():
    path = Path(__file__).with_name("test_queue_regression.py")
    spec = importlib.util.spec_from_file_location("c21_queue_regression", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


h = _load_fixture()

from link_downloader.download_queue import recovery_text  # noqa: E402
from link_downloader.media_resume import Checkpoint, fingerprint  # noqa: E402

_APP = None


def setUpModule():
    global _APP
    h.setUpModule()
    _APP = h._APP
    if _APP.platformName() != "offscreen":
        raise RuntimeError(f"expected the offscreen Qt platform, got {_APP.platformName()!r}")


class RecoveryHintTest(unittest.TestCase):
    def setUp(self):
        self.case = h.QueueTestCase()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.video = self.case.make_video_queue()
        self.engine = self.case.make_pan_engine()
        self.engine.online = True
        self.panel = self.case.make_queue(self.video, self.engine)

    def select(self, key):
        self.panel.tasks.setCurrentItem(self.panel.rows[key][1])

    def write_web_checkpoint(self, task, *, source=None):
        url = task["url"]
        point = Checkpoint(task["saveDir"], task["id"], url)
        point.part.write_bytes(b"prefix")
        record = dict(
            source=source if source is not None else fingerprint(url),
            target=fingerprint(url), etag='"fixture"', size=100, offset=6,
            sha256=hashlib.sha256(b"prefix").hexdigest(),
        )
        point.meta.write_text(json.dumps(record), encoding="utf-8")
        return point

    def write_dash_checkpoint(self, task):
        path = Path(task["saveDir"]) / f".link-dash-{task['id']}-video.json"
        path.write_text("{}", encoding="utf-8")
        return path

    def reopen_video(self):
        """Simulate an offline restart with a fresh queue on the same directory."""
        self.case.close_video_queue(self.video)
        video = h.VideoQueue(self.case.dir)
        self.case.addCleanup(lambda: self.case.close_video_queue(video))
        panel = self.case.make_queue(video, self.engine)
        self.video, self.panel = video, panel
        return video, panel

    def test_progress_refresh_does_not_recheck_unchanged_selection(self):
        from unittest.mock import patch
        task = self.case.enqueue_video(self.video, "sample.mp4")
        self.video.commit_task(dict(task, status="paused"))
        self.select(("video", task["id"]))
        with patch("link_downloader.download_queue.recovery_text", return_value="") as check:
            self.panel.update_controls()
            check.assert_not_called()
            self.panel.update_recovery(dict(task, status="running"))
            check.assert_called_once()

    def test_paused_local_without_checkpoint_says_fresh_download(self):
        task = self.case.enqueue_video(self.video, "暂停.mp4")
        self.video.commit_task(dict(task, status="paused", phase=h.VideoQueue.paused_label(task)))
        self.select(("video", task["id"]))
        text = self.panel.recovery_hint.text()
        self.assertFalse(self.panel.recovery_hint.isHidden())
        self.assertIn("从头下载", text)
        self.assertNotIn("续传", text)

    def test_web_checkpoint_only_promises_a_validated_resume(self):
        task = self.case.enqueue_web(self.video)
        self.write_web_checkpoint(task)
        self.video.commit_task(dict(task, status="failed", error="模拟失败"))
        self.select(("video", task["id"]))
        text = self.panel.recovery_hint.text()
        self.assertIn("检测到断点", text)
        self.assertIn("校验", text)
        self.assertIn("一致才续传", text)
        self.assertIn("否则从头下载", text)

    def test_changed_web_source_asks_relink_instead_of_splicing(self):
        task = self.case.enqueue_web(self.video)
        self.write_web_checkpoint(task, source=fingerprint("https://old.example.test/movie.mp4"))
        self.video.commit_task(dict(task, status="failed", error="模拟失败"))
        self.select(("video", task["id"]))
        text = self.panel.recovery_hint.text()
        self.assertIn("源地址已变更", text)
        self.assertIn("重新解析", text)
        self.assertNotIn("一致才续传", text)

    def test_expired_error_uses_relink_and_keeps_failure_advice_and_buttons(self):
        task = self.case.enqueue_web(self.video)
        self.write_web_checkpoint(task)
        self.video.commit_task(dict(task, status="failed", error="链接过期，请重新解析"))
        self.select(("video", task["id"]))
        self.assertIn("重新解析", self.panel.recovery_hint.text())
        self.assertFalse(self.panel.failure_hint.isHidden())
        self.assertTrue(self.panel.failure_hint.text())
        self.assertTrue(self.panel.resume_button.isEnabled())
        self.assertTrue(self.panel.retry_directory_button.isEnabled())
        self.assertFalse(self.panel.diagnostic_button.isHidden())

    def test_dash_checkpoint_mentions_manifest_and_no_splicing(self):
        task = self.case.enqueue_video(self.video, "分片.mp4")
        self.write_dash_checkpoint(task)
        self.video.commit_task(dict(task, status="failed", error="模拟失败", dashReady=True))
        self.select(("video", task["id"]))
        text = self.panel.recovery_hint.text()
        self.assertIn("分片断点", text)
        self.assertIn("清单", text)
        self.assertIn("从头下载", text)
        self.assertIn("不拼接", text)

    def test_pan_and_running_tasks_show_no_recovery_hint(self):
        self.engine.event.emit("tasks", {"updated": [
            h.pan_task("baidu", "p1", "failed", error="链接过期"),
            h.pan_task("quark", "q1", "paused"),
        ]})
        self.select(("pan", "p1"))
        self.assertEqual(self.panel.recovery_hint.text(), "")
        self.assertTrue(self.panel.recovery_hint.isHidden())
        self.assertFalse(self.panel.failure_hint.isHidden(), "failure advice is kept for pan rows")

        running = self.case.enqueue_video(self.video, "运行.mp4")
        self.video.start_next()
        self.select(("video", running["id"]))
        self.assertTrue(self.panel.recovery_hint.isHidden())

    def test_switching_selection_clears_the_previous_hint(self):
        failed = self.case.enqueue_video(self.video, "失败.mp4")
        self.video.commit_task(dict(failed, status="failed", error="模拟失败"))
        self.select(("video", failed["id"]))
        self.assertIn("从头下载", self.panel.recovery_hint.text())

        waiting = self.case.enqueue_video(self.video, "等待.mp4")
        self.select(("video", waiting["id"]))
        self.assertEqual(self.panel.recovery_hint.text(), "")
        self.assertTrue(self.panel.recovery_hint.isHidden())

        self.panel.tasks.setCurrentItem(None)
        self.assertEqual(self.panel.recovery_hint.text(), "")
        self.assertTrue(self.panel.recovery_hint.isHidden())

    def test_offline_restart_keeps_the_checkpoint_hint(self):
        task_id = uuid4().hex
        url = "https://video.example.test/restarted"
        record = dict(id=task_id, provider="video", name="重开.mp4", status="running",
                      operation="download_web_media", url=url,
                      saveDir=str(self.case.dir), percent=42)
        (self.case.dir / "video-tasks.json").write_text(
            json.dumps({"tasks": [record]}, ensure_ascii=False), encoding="utf-8")
        self.write_web_checkpoint(record)

        video, panel = self.reopen_video()
        self.assertEqual(video.tasks[task_id]["status"], "paused")
        self.select(("video", task_id))
        self.assertIn("检测到断点", panel.recovery_hint.text())
        self.assertIn("校验", panel.recovery_hint.text())
        self.assertFalse(panel.resume_button.isHidden())

    def test_narrow_window_keeps_the_hint_visible(self):
        task = self.case.enqueue_web(self.video)
        self.write_web_checkpoint(task)
        self.video.commit_task(dict(task, status="paused"))
        self.select(("video", task["id"]))
        self.panel.show()
        self.panel.resize(800, 610)
        _APP.processEvents()
        self.assertTrue(self.panel.tasks.isColumnHidden(5))
        self.assertFalse(self.panel.recovery_hint.isHidden())
        self.assertGreater(self.panel.recovery_hint.width(), 100)

    def test_helper_never_echoes_urls_paths_ids_or_raw_errors(self):
        task = dict(provider="video", status="failed", id="secret-id",
                    url="https://secret.invalid/private.mp4?token=abc123",
                    saveDir="D:/private/folder", error="boom token=xyz")
        text = recovery_text(task)
        for secret in ("secret", "private", "token", "abc123", "xyz", "D:", ".mp4", "id"):
            self.assertNotIn(secret, text)
        self.assertIn("从头下载", text)


if __name__ == "__main__":
    unittest.main()
