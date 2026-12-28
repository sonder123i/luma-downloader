"""Offline clock, real persisted queue/history, simulated source jobs and offscreen workbench."""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader import bilibili_space, product_check, subscriptions as subs
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.app import create_production_engine
from link_downloader.video_queue import VideoQueue

ROOT = Path(__file__).resolve().parents[1] / ".tmp" / "stage4-subs-20261220"
SPACE = "https://space.bilibili.com/123/video"
BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
TARGET = dict(kind="result", height=720, codec="h264", extension="mp4")


def part(i):
    return BV + "/?p=" + str(i)


def listing(*parts):
    return dict(kind="result", entries=[dict(url=part(i) + "&sign=privateValue", title="unsafeTitle") for i in parts])


class Job(QObject):
    completed = Signal(dict)

    def start(self, operation, url):
        self.request = operation, url

    def cancel(self):
        self.cancelled = True


class Subscriptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = int(datetime(2026, 12, 18, 12).timestamp())
        self.disk = SimpleNamespace(free=2*subs.RESERVE)
        disk = patch.object(subs.shutil, "disk_usage", return_value=self.disk)
        disk.start()
        self.addCleanup(disk.stop)
        self.open()
        self.addCleanup(self.close)

    def open(self):
        self.queue = VideoQueue(self.root)
        self.queue.schedule = lambda: None
        self.history = HistoryBridge(self.root/"history.sqlite3")
        self.s = subs.Subscriptions(self.root, self.queue, self.history, lambda: str(self.root),
                                    clock=lambda: self.now, factory=Job)
        self.s.timer.stop()

    def close(self):
        self.s.shutdown()
        self.queue.shutdown()
        self.history.close()

    def subscribe(self, baseline=False, start=0, end=0, batch=4, daily=10):
        self.assertEqual(self.s.subscribe(SPACE+"?token=privateValue", baseline, start, end, batch, daily), "")
        return self.s.feeds[SPACE]

    def reply(self, frame):
        self.assertIsNotNone(self.s.job)
        self.s.job.completed.emit(frame)

    def replay(self, *parts):
        self.s.action(SPACE, "check")
        self.reply(listing(*parts))
        while self.s.job:
            self.assertEqual(self.s.job.request[0], "inspect_subscription")
            self.reply(TARGET)

    def urls(self):
        return [t["url"] for t in self.queue.tasks.values()]

    def test_opt_in_sources_and_baseline_two_increments(self):
        self.s.tick()
        self.assertFalse(self.s.timer.isActive())
        self.assertFalse(self.s.path.exists())
        self.assertIsNone(self.s.job)
        for url, kind in ((SPACE, "space"), ("https://space.bilibili.com/123/lists/456", "collection"),
                          ("https://www.bilibili.com/medialist/detail/ml123", "favorites"),
                          ("https://www.douyin.com/series/123456", "douyin_series"), (BV, "parts")):
            self.assertEqual(subs.source(url+"?token=privateValue")[0], "inspect_"+kind)
            self.assertNotIn("privateValue", subs.source(url+"?token=privateValue")[1])
        for bad in ("http://space.bilibili.com/123", "https://example.org/path.mp4", SPACE.replace("//", "//x@")):
            self.assertTrue(self.s.subscribe(bad, True, 0, 0, 2, 4))
        f = self.subscribe(True)
        self.replay(3, 1, 3)
        self.assertEqual((f.state, self.urls()), ("baseline", []))
        self.replay(3, 2, 1, 2)
        self.assertEqual(f.fresh, 1)
        self.replay(5, 2, 1, 4, 5, 3)
        self.assertEqual(self.urls(), [part(2), part(5), part(4)])
        self.assertEqual(f.fresh, 2)

    def test_bounded_pagination_replay_and_count_change(self):
        def fetch(ref, pn, size):
            ids = [[3, 1], [3, 1], [4, 2]][pn-1]
            return dict(code=0, data=dict(page=dict(count=6, ps=2, pn=pn),
                                          list=dict(vlist=[dict(aid=i) for i in ids])))
        ref = bilibili_space.space_ref(SPACE)
        with patch.object(bilibili_space, "fetch_page", side_effect=fetch) as api:
            _, entries = bilibili_space.lookup_space(ref)
            self.assertEqual(api.call_count, 3)
        self.subscribe()
        self.s.tick()
        self.reply(dict(kind="result", entries=[e.as_result() for e in entries]))
        for _ in range(4):
            self.reply(TARGET)
        self.assertEqual(len(set(self.urls())), 4)
        second = fetch(ref, 2, 2)
        second["data"]["page"]["count"] = 7
        with patch.object(bilibili_space, "fetch_page", side_effect=[fetch(ref, 1, 2), second]):
            with self.assertRaises(bilibili_space.SpaceLookupError):
                bilibili_space.lookup_space(ref)

    def test_network_restart_backoff_and_safe_persistence(self):
        f = self.subscribe()
        self.s.tick()
        self.reply(listing(1, 2))
        self.reply(TARGET)
        self.reply(dict(kind="error", text="offline https://example.org/temp.mp4?token=privateValue"))
        self.assertEqual((f.state, f.used), ("network", 1))
        self.close()
        self.open()
        self.s.action(SPACE, "check")
        self.assertIsNone(self.s.job)
        self.now += 301
        self.replay(2, 1, 1)
        self.assertEqual(self.urls(), [part(1), part(2)])
        self.assertEqual(self.queue.tasks[next(iter(self.queue.tasks))]["status"], "paused")
        for path in self.root.iterdir():
            if path.is_file() and path.suffix != ".lock":
                for private in (b"privateValue", b"temp.mp4", b"unsafeTitle", b"token=", b"sign="):
                    self.assertNotIn(private, path.read_bytes(), path.name)

    def test_interrupt_between_queue_commit_and_receipt(self):
        self.subscribe()
        original = self.queue.enqueue
        captured = []
        def enqueue(**kwargs):
            captured.append(self.s.path.read_bytes())
            return original(**kwargs)
        self.queue.enqueue = enqueue
        with patch.object(self.history, "bind", return_value=False):
            self.replay(1)
        self.close()
        self.s.path.write_bytes(captured[0])
        self.open()
        product = self.root/"recovered.mp4"
        product.write_bytes(b"complete")
        task = next(iter(self.queue.tasks.values()))
        self.assertEqual(self.history.observe(dict(task, status="completed", filePath=str(product),
                         fileStamp=product_check.fingerprint(product), verified=True,
                         media=dict(height=720, codec="h264"))), "recorded")
        self.replay(1, 2)
        self.assertEqual(self.urls(), [part(1), part(2)])
        self.assertEqual(self.s.feeds[SPACE].used, 2)

    def test_manual_pending_and_separate_versions(self):
        f = self.subscribe()
        for n, kwargs in [(1, {}), (2, dict(operation="download_cover", height=None, policy=None, video_codec=None)),
                          (3, dict(video_codec="av1")), (4, dict(policy="compact"))]:
            args = dict(url=part(n), name="test", directory=str(self.root), height=720, video_codec="h264",
                        policy="quality")
            self.assertTrue(self.queue.enqueue(**dict(args, **kwargs)))
        self.replay(1, 2, 3, 4)
        self.assertEqual(self.urls()[4:], [part(2), part(3), part(4)])
        self.assertEqual(f.used, 3)
        keys = {subs.version_key(part(n), str(self.root/folder), height, codec, ext)
                for n in (1, 2) for folder in ("a", "b") for height in (720, 1080)
                for codec in ("h264", "av1") for ext in ("mp4", "webm")}
        self.assertEqual(len(keys), 32)

    def test_history_exact_and_independent_removal(self):
        path = self.root/"saved.mp4"
        path.write_bytes(b"product")
        hid = self.history.record_parsed("video", part(2))
        self.history.bind(hid, "saved")
        self.history.observe(dict(id="saved", provider="video", status="completed", url=part(2),
                                  filePath=str(path), fileStamp=product_check.fingerprint(path),
                                  media=dict(height=720, codec="h264"), verified=True, policy="quality"))
        self.subscribe()
        self.replay(1, 2)
        self.assertEqual(self.urls(), [part(1)])
        self.s.action(SPACE, "pause")
        self.assertTrue(path.is_file())
        self.assertTrue(self.history.remove(hid))
        self.assertIn(SPACE, self.s.feeds)
        self.s.action(SPACE, "remove")
        self.assertFalse(self.s.rows)
        self.assertEqual(path.read_bytes(), b"product")
        self.assertEqual(self.urls(), [part(1)])

    def test_quota_and_overnight_window(self):
        f = self.subscribe(start=22, end=6, batch=1, daily=2)
        self.s.tick()
        self.assertEqual(f.state, "window")
        self.assertIsNone(self.s.job)
        self.now += 10*3600
        self.replay(1, 2, 3)
        self.assertEqual(f.used, 1)
        self.s.tick()
        self.assertIsNone(self.s.job)
        self.replay(2, 3, 1)
        self.s.action(SPACE, "check")
        self.assertEqual((f.used, f.state), (2, "quota"))
        self.assertIsNone(self.s.job)
        self.now += 2*3600
        self.replay(3, 2, 1)
        self.assertEqual((self.urls(), f.used), ([part(1), part(2), part(3)], 1))

    def test_window_closing_during_resolution_and_failed_commit(self):
        f = self.subscribe(start=12, end=13)
        self.s.tick()
        self.reply(listing(1))
        self.now += 3600
        self.reply(TARGET)
        self.assertEqual((f.state, self.urls()), ("window", []))
        self.now += 23*3600
        with patch.object(self.queue, "save", side_effect=OSError):
            self.replay(1)
        self.assertEqual((f.enabled, f.state, f.used, self.urls()), (False, "store", 0, []))
        self.s.action(SPACE, "resume")
        self.reply(listing(1))
        self.reply(TARGET)
        self.assertEqual(self.urls(), [part(1)])

    def test_overlapping_feeds_and_do_not_skip_replaced_product(self):
        path = self.root/"old.mp4"
        path.write_bytes(b"old")
        self.history.bind(self.history.record_parsed("video", part(1)), "old")
        self.history.observe(dict(id="old", provider="video", status="completed", url=part(1),
            filePath=str(path), fileStamp=product_check.fingerprint(path), verified=True,
            policy="quality", media=dict(height=720, codec="h264")))
        path.write_bytes(b"replacement")
        self.subscribe()
        self.replay(1)
        url = "https://space.bilibili.com/123/lists/456"
        self.assertEqual(self.s.subscribe(url, False, 0, 0, 1, 2), "")
        self.s.tick()
        self.reply(listing(1))
        self.reply(TARGET)
        self.assertEqual(self.urls(), [part(1)])
        self.assertEqual(self.s.feeds[url].used, 0)

    def test_authorization_rate_limit_disk_and_resume(self):
        f = self.subscribe()
        self.s.tick()
        self.reply(listing(1, 2))
        self.reply(TARGET)
        self.reply(dict(kind="error", text="登录失效"))
        self.assertEqual((f.enabled, f.state), (False, "auth"))
        self.s.action(SPACE, "check")
        self.assertIsNone(self.s.job)
        self.s.action(SPACE, "resume")
        self.reply(dict(kind="error", text="403 未授权"))
        self.assertFalse(f.enabled)
        self.s.action(SPACE, "resume")
        self.reply(dict(kind="error", diagnostic="rate_limit"))
        self.s.action(SPACE, "check")
        self.assertEqual(f.state, "rate")
        self.assertIsNone(self.s.job)
        self.now = f.retry
        self.s.tick()
        self.reply(listing(1, 2))
        self.disk.free = 1
        self.reply(TARGET)
        self.assertEqual((f.enabled, f.state), (False, "disk"))
        self.assertEqual(self.urls(), [part(1)])
        self.disk.free = 2*subs.RESERVE
        self.s.action(SPACE, "resume")
        self.reply(listing(2, 1))
        self.reply(TARGET)
        self.assertEqual(self.urls(), [part(1), part(2)])

    def test_cancel_late_callback_unknown_format_and_queue_failure(self):
        f = self.subscribe()
        self.s.tick()
        old = self.s.job
        self.s.action(SPACE, "pause")
        self.assertTrue(old.cancelled)
        self.s.action(SPACE, "resume")
        old.completed.emit(listing(1))
        self.assertEqual(self.s.job.request, ("inspect_space", SPACE))
        self.reply(listing(2))
        self.reply(dict(TARGET, codec=""))
        self.assertEqual((f.state, self.urls()), ("format", []))
        self.s.action(SPACE, "resume")
        self.reply(listing(2, 3))
        self.reply(TARGET)
        task = next(iter(self.queue.tasks.values()))
        self.queue.commit_task(dict(task, status="failed", error="登录失效"))
        self.assertEqual(f.state, "queue_auth")
        self.assertFalse(f.enabled)
        self.assertIsNone(self.s.job)
        self.s.action(SPACE, "resume")
        self.assertFalse(f.enabled)
        self.queue.retry(task["id"])
        self.s.action(SPACE, "resume")
        self.reply(listing(2, 3))
        self.reply(TARGET)
        self.assertEqual(self.urls(), [part(2), part(3)])

    def test_series_and_part_boundary(self):
        self.assertEqual(subs.snapshot("inspect_douyin_series", "", dict(entries=[dict(id="123456")])),
                         ("https://www.douyin.com/video/123456",))
        self.assertEqual(subs.snapshot("inspect_parts", BV, dict(parts=[dict(url=part(2))])), (part(2),))
        for bad in (part(2)+"#clip", SPACE, "https://example.org/private.mp4"):
            with self.assertRaises(ValueError):
                subs.snapshot("inspect_parts", BV, dict(parts=[dict(url=bad)]))

    def test_fail_closed_on_corrupt_store(self):
        self.close()
        self.s.path.write_text('{"version":1,"feeds":[{"enabled":true}]}')
        self.open()
        self.assertTrue(self.s.problem)
        self.assertTrue(self.s.subscribe(SPACE, False, 0, 0, 2, 3))
        self.assertEqual(json.loads(self.s.path.read_text())["feeds"], [dict(enabled=True)])

    def test_worker_uses_concrete_quality_selector(self):
        from link_downloader import worker
        formats = [dict(format_id=str(h), height=h, vcodec="avc1", acodec="aac", ext="mp4",
                        url="https://example.org/private.mp4") for h in (1080, 720)]
        with patch.object(worker, "check_engines"), patch.object(worker.bilibili_login, "attach_session"), \
             patch.object(worker, "_video_source", return_value=dict(formats=formats)), patch.object(worker, "send") as send:
            worker.run(dict(operation="inspect_subscription", url=part(1)))
            send.assert_called_once_with("result", height=1080, codec="h264", extension="mp4")

    def test_production_qml_offscreen(self):
        engine, ctrl, win, provider, warnings = create_production_engine(
            data_dir=self.root/"workbench", start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=940, height=620, hide_offscreen_window=True)
        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)
        def click(name):
            QTest.qWait(35)
            item = next(i for i in walk(win.contentItem()) if i.objectName() == name and i.isVisible())
            scroll = win.findChild(QQuickItem, "settingsScroll")
            if scroll is not None:
                top = item.mapToItem(scroll.property("contentItem"), QPointF(0, 0)).y()
                content_h = float(scroll.property("contentHeight"))
                max_y = max(0.0, content_h - scroll.height())
                if top < float(scroll.property("contentY")) or top + item.height() > float(scroll.property("contentY")) + scroll.height():
                    scroll.setProperty("contentY", min(max_y, max(0.0, top - 80.0)))
                    QTest.qWait(35)
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2))
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
            QTest.qWait(35)
        try:
            ctrl.subscriptions.factory = Job
            ctrl.openSettings()
            click("subscriptionToggle")
            win.findChild(QQuickItem, "subscriptionSource").setProperty("text", SPACE)
            click("subscriptionAdd")
            self.assertTrue(ctrl.subscriptions.rows[0]["enabled"])
            click("subscriptionPause")
            self.assertFalse(ctrl.subscriptions.rows[0]["enabled"])
            ctrl.setThemeTier("day")
            click("subscriptionRemove")
            self.assertFalse(ctrl.subscriptions.rows)
            self.assertEqual(warnings, [])
        finally:
            ctrl.shutdown()
            win.close()
            engine.deleteLater()
            QTest.qWait(40)
