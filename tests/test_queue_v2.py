"""Offline queue interactions and recovery using isolated real queue storage."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.network_retry import eligible
from link_downloader.next_ui.models import DownloadQueueModel


class QueueV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.c = RealStageController(data_dir=Path(td.name), start_engine=False, enable_preview_jobs=False)
        self.addCleanup(self.c.shutdown)
        self.c.navigate("queue")
        self.m = self.c.downloadQueueModel
        self.q = self.c._video_queue
        self.base = dict(status="failed", provider="video", name="movie.mp4", url="https://example.org/movie",
                         percent=0, saveDir=td.name, error="网络连接超时", height=None)

    def video(self, tid, **kw):
        self.assertTrue(self.q.commit_task(dict(self.base,id=tid,**kw)))

    def test_live_scope_does_not_change_global_summary(self):
        self.video("v", status="running", transfer={"speed": 1000, "downloaded_bytes": 45, "eta": 1})
        self.c._on_engine_event("tasks", dict(updated=[
            dict(id="p", status="running", provider="quark", speed=42)]))
        self.m._sample_speed()
        self.m.scope = "pan"
        self.assertEqual(self.m.overview["rate"], 42)
        self.assertEqual(self.m.speedHistory[-1]["speed"], 42)
        self.assertEqual(self.m.visibleCount, 1)
        self.assertEqual(self.c.totalSpeedBytesPerSec, 1042)
        self.m.scope = "video"
        self.assertEqual(self.m.speedHistory[-1]["speed"], 1000)
        self.c._last_speed["video:v"] -= 7
        self.m._sample_speed()
        self.assertEqual(self.m.overview["rate"], 0)
        self.assertEqual(self.c.totalSpeedBytesPerSec, 42)
        self.assertEqual(self.m.get_task("video:v")["etaSeconds"], -1)
        self.assertEqual(self.m.get_task("video:v")["downloadedBytes"], 45)
        self.video("v",status="running",transfer={"speed":100})
        self.assertEqual(self.m.overview["rate"], 100)

    def test_time_window_and_engine_history(self):
        m = DownloadQueueModel()
        with patch("link_downloader.next_ui.models.time") as clock:
            clock.monotonic.return_value = 10
            m.load_tasks([dict(taskKey="pan:a", engine="pan", status="running", speedBytesPerSec=8192)])
            for sec in (60, 100, 311):
                clock.monotonic.return_value = sec
                m._sample_speed()
            self.assertEqual(len(m.speedHistory),1)
            m.windowSeconds = 300
            self.assertEqual([s["time"] for s in m.speedHistory],[60,100,311])
            m.scope = "video"
            self.assertEqual([p["speed"] for p in m.speedHistory],[0,0,0])
            m.windowSeconds = 123
            self.assertEqual(m.windowSeconds,300)

    def test_selection_never_expands_when_empty_or_filtered(self):
        self.video("1",name="one",status="queued")
        self.video("2",name="two",status="queued")
        self.m.picking = True
        self.assertEqual(self.m.batchCounts["pause"],0)
        self.m.toggleVisible()
        self.m.query = "one"
        self.assertEqual(self.m.pickedKeys,{"video:1":True})
        self.m.query = ""
        self.video("3",status="queued")
        self.c.queueBatch("pause")
        self.assertEqual([t["status"] for t in self.q.tasks.values()],["paused","queued","queued"])
        self.m.statusFilter = "queued"
        self.c.queueBatch("pause")
        self.assertEqual(self.m.batchCounts["pause"],0)
        self.assertEqual(self.q.tasks["2"]["status"],"queued")
        self.c.handleKey("Escape","")
        self.assertFalse(self.m.picking)
        self.assertEqual(self.m.batchCounts["pause"],2)

    def test_reparse_failed_video_preserves_workbench_and_successes(self):
        url = "https://www.bilibili.com/video/BV1KbdA00001/"
        self.c.appendMixedText("https://www.bilibili.com/video/BV1KbdB00002/")
        self.video("done", status="completed", error="")
        self.video("quality", error="所选清晰度不可用", url=url)
        self.video("expired", error="播放地址已过期", url=url)
        self.assertEqual(self.m.batchCounts["retry"], 0)
        with patch.object(self.c, "_start_entry_inspect") as inspect:
            self.c._enable_preview_jobs = True
            for tid in ("quality", "expired"):
                key = "video:" + tid
                self.assertEqual(self.m.get_task(key)["recoveryAction"], "reparse")
                self.c.recoverTask(key)
                self.assertEqual(self.c.activeRoute, "entry")
                self.assertEqual(len(self.c._parsed_model.all_entries()), 2)
                inspect.assert_called_once_with(self.c._selected_entry_key, url)
                inspect.reset_mock()
                self.c.navigate("queue")
        self.assertEqual([t["status"] for t in self.q.tasks.values()], ["completed", "failed", "failed"])

    def test_batch_rebuild_once_and_exclude_manual_cases(self):
        self.video("1")
        self.video("2")
        self.video("3", site_video=True, url="https://www.douyin.com/video/1234")
        self.video("4",error="磁盘空间不足")
        self.video("5",url="https://weixin.qq.com/sph/Example123")
        self.assertEqual(self.m.manualCount,3)
        self.assertEqual(self.m.batchCounts["retry"],2)
        with patch.object(self.m,"load_tasks",wraps=self.m.load_tasks) as publish:
            self.c.queueBatch("retry")
            publish.assert_called_once()
        self.assertEqual([t["status"] for t in self.q.tasks.values()],["queued"]*2 + ["failed"]*3)
        with patch.object(self.c,"retryTaskInDirectory") as choose:
            self.c.recoverTask("video:4")
            choose.assert_called_once_with("video:4")

    def test_removal_rechecks_ids_and_rolls_back_on_save_error(self):
        self.video("v",status="completed")
        self.video("w",status="completed")
        self.video("x",status="paused")
        self.m.picking = True
        self.m.toggleVisible()
        snapshot = self.c.removalSnapshot()
        self.assertEqual(self.m.removableCount,2)
        self.m.togglePick("video:w")
        self.c.removePickedCompleted(snapshot)
        self.assertEqual(len(self.q.tasks),3)
        self.m.togglePick("video:w")
        with patch.object(self.q,"save", side_effect=OSError("storage unavailable")):
            self.c.removePickedCompleted(snapshot)
        self.assertEqual(list(self.q.tasks),["v","w","x"])
        self.c.removePickedCompleted(snapshot)
        self.assertEqual(list(self.q.tasks),["x"])
        self.assertEqual(self.m.pickedKeys,{"video:x":True})

    def test_net_retry_countdown_and_budget(self):
        self.video("v")
        plan = self.c._network_retries
        with patch("link_downloader.next_ui.network_retry.time") as clock:
            now = 42
            clock.monotonic.return_value = now
            self.c.toggleNetworkRetry("video:v")
            for i, seconds in enumerate((10,30,90),1):
                self.assertEqual(plan.plans["v"],(i, now+seconds))
                self.assertEqual(self.m.batchCounts["retry"],0)
                now += seconds
                clock.monotonic.return_value = now-1
                plan.fire()
                self.assertEqual(self.q.tasks["v"]["status"],"failed")
                clock.monotonic.return_value = now
                plan.fire()
                self.assertEqual(self.q.tasks["v"]["status"],"queued")
                self.video("v",status="running")
                self.video("v")
            self.assertFalse(plan.plans)
            self.assertFalse(plan.timer.isActive())
            self.assertEqual(self.m.batchCounts["retry"],1)
            self.assertNotIn("autoAttempt",self.q.path.read_text(encoding="utf8"))

    def test_cancel_or_change_of_failure_stops_retry(self):
        self.video("v")
        plan = self.c._network_retries
        self.c.toggleNetworkRetry("video:v")
        self.c.recoverTask("video:v")
        self.assertFalse(plan.plans)
        self.c.toggleNetworkRetry("video:v")
        self.video("v",error="HTTP 401，请登录")
        self.assertFalse(plan.plans)
        self.video("v")
        self.c.toggleNetworkRetry("video:v")
        self.c.retryTask("video:v")
        self.assertFalse(plan.plans)

    def test_reject_auth_or_limited_errors(self):
        for change in [dict(error="HTTP 429，检查网络"),dict(error="请检查网络或登录"),
                       dict(error="无法建立安全连接，请检查网络"),dict(site_video=True),
                       dict(operation="record_live"),dict(url="https://weixin.qq.com/sph/Example123")]:
            self.assertFalse(eligible(dict(self.base, **change)))

    def test_cloud_recovery_and_engine_deferred_job(self):
        self.c._on_engine_event("tasks",dict(updated=[
            dict(id="1",status="failed",provider="baidu",error="登录已失效"),
            dict(id="2",status="failed",provider="mega",error="509",retryAt=int(time.time()+120)),
            dict(id="3",status="failed",provider="quark",error="网络连接超时")]))
        self.assertEqual(self.m.batchCounts["retry"],1)
        self.assertEqual(self.m.get_task("pan:2")["recoveryAction"],"scheduled")
        with patch.object(self.c._accounts,"choose") as choose:
            self.c.recoverTask("pan:1")
            choose.assert_called_once_with("baidu")
        with patch.object(self.c,"_engine_online",True),patch.object(self.c._engine,"request") as request:
            self.c.queueBatch("retry")
            request.assert_called_once_with("resumeMany",{"ids":["3"]})
