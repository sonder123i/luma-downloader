"""Phase 2 integration tests: RealStageController wired to VideoQueue, PanEngine, HistoryBridge & SettingsStore."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QMetaMethod, QObject, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tests import pan_detect_sim  # test-only: real engine detect echo shape
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController, stages_from_task
from link_downloader.next_ui.image_provider import StageImageProvider
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue
from scripts import build_portable
from ui_next_poc.mock_controller import MockStageController


class _StubWorker(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.started_tasks = []

    def start(self, task, on_progress, on_done):
        self.active = True
        self.started_tasks.append((task, on_progress, on_done))

    def cancel(self):
        self.active = False


class TestNextUiIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _make_controller(self, tmpdir: Path, *, job_factory=None):
        data_dir = tmpdir / "appdata"
        dl_dir = tmpdir / "downloads"
        data_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        worker = _StubWorker()
        vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        ctrl = RealStageController(
            data_dir=data_dir,
            settings_store=store,
            video_queue=vq,
            history_bridge=hb,
            job_factory=job_factory,
            enable_preview_jobs=job_factory is not None,
            start_engine=False,
        )
        return ctrl, store, vq, hb, worker, dl_dir

    def test_z6_exact_contract_parity_with_mock_controller(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            real_ctrl, *_ = self._make_controller(Path(td))
            try:
                mock_ctrl = MockStageController(initial_fixture="bili-parts")

                def props(obj):
                    mo = obj.metaObject()
                    return {mo.property(i).name() for i in range(mo.propertyCount())}

                def signals(obj):
                    mo = obj.metaObject()
                    out = set()
                    for i in range(mo.methodCount()):
                        m = mo.method(i)
                        if m.methodType() == QMetaMethod.MethodType.Signal:
                            out.add(m.methodSignature().data().decode())
                    return out

                # Exclude mock-only fixture preview helpers from required parity check
                mock_only_props = {"activeFixtureId", "availableFixtures", "renderTierLocked"}
                missing_props = (props(mock_ctrl) - mock_only_props) - props(real_ctrl)
                self.assertFalse(missing_props, f"RealStageController missing properties: {sorted(missing_props)}")

                contract_signals = {
                    "toast(QString,QString)",
                    "entryEnqueued(QString,QString)",
                    "paramRejected(QString,QString)",
                    "secretRejected(QString,QString)",
                    "focusTaskRequested(QString)",
                }
                self.assertTrue(contract_signals.issubset(signals(real_ctrl)))
                self.assertTrue(contract_signals.issubset(signals(mock_ctrl)))

                for model_attr in (
                    "parsedEntriesModel",
                    "panBrowserModel",
                    "downloadQueueModel",
                    "historyArchiveModel",
                    "focusedTaskStagesModel",
                ):
                    self.assertEqual(
                        getattr(real_ctrl, model_attr).roleNames(),
                        getattr(mock_ctrl, model_attr).roleNames(),
                        f"Role mismatch in {model_attr}",
                    )
            finally:
                real_ctrl.shutdown()

    def test_real_mixed_parse_and_secret_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctrl, *_ = self._make_controller(Path(td))
            try:
                ctrl.submitMixedText(
                    "https://www.bilibili.com/video/BV1xx411c7mD\n"
                    "https://pan.quark.cn/s/abcdef123456 提取码 z9x8\n"
                    "invalid text line here"
                )
                pm = ctrl.parsedEntriesModel
                self.assertEqual(pm.count, 3)
                self.assertEqual(pm.issueCount, 1)
                self.assertEqual(pm.readyCount, 2)

                roles = pm.roleNames()
                for r in range(pm.rowCount()):
                    idx = pm.index(r, 0)
                    row_str = repr({name.data().decode(): pm.data(idx, role) for role, name in roles.items()})
                    self.assertNotIn("z9x8", row_str)
                    self.assertNotIn("abcdef123456", row_str)
                    self.assertNotIn("https://", row_str)
            finally:
                ctrl.shutdown()

    def test_real_video_queue_enqueue_stages_and_history_bind(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctrl, store, vq, hb, worker, dl_dir = self._make_controller(tmp)
            try:
                ctrl.submitMixedText("https://www.bilibili.com/video/BV1xx411c7mD")
                ek = ctrl.selectedEntryKey
                self.assertTrue(ctrl.enqueueEntry(ek))
                self.assertEqual(len(vq.tasks), 1)
                self.assertTrue((tmp / "appdata" / "video-tasks.json").exists())

                tid = next(iter(vq.tasks))
                task = vq.tasks[tid]
                task_key = f"video:{tid}"
                # Simulate real running phase + speed sample -> waveform + stage LEDs
                running = dict(task, status="running", percent=65, phase="正在合并音视频…", transfer={"speed": 2048000, "downloaded_bytes": 6500000, "total_bytes": 10000000})
                vq.changed.emit(running)
                t_row = ctrl.downloadQueueModel.get_task(task_key)
                self.assertEqual(t_row["progressText"], "65%")
                self.assertGreater(len(t_row["waveform"]), 0)
                merge_stage = next(s for s in t_row["stages"] if s["stageKey"] == "merge")
                self.assertEqual(merge_stage["state"], "active")

                # Complete with a real file on disk -> history records present file & clears transferText
                out_file = dl_dir / "demo_result.mp4"
                out_file.write_bytes(b"ok")
                done_task = dict(task, status="completed", percent=100, verified=True, filePath=str(out_file), phase="已完成")
                vq.changed.emit(done_task)
                t_done = ctrl.downloadQueueModel.get_task(task_key)
                self.assertEqual(t_done["progressText"], "100% · 校验通过")
                self.assertEqual(t_done["transferText"], "")
                self.assertEqual(t_done["waveform"], [])
                self.assertEqual(t_done["speedBytesPerSec"], 0.0)

                ctrl.historyRefresh()
                self.assertGreaterEqual(ctrl.historyArchiveModel.totalCount, 1)
                entry = ctrl.historyArchiveModel.get_entry(
                    ctrl.historyArchiveModel.data(
                        ctrl.historyArchiveModel.index(0, 0),
                        ctrl.historyArchiveModel._key_to_role["historyId"],
                    )
                )
                self.assertEqual(entry["presentCount"], 1)
            finally:
                ctrl.shutdown()

    def test_real_settings_persistence_and_pan_engine_events(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctrl, store, vq, hb, worker, dl_dir = self._make_controller(tmp)
            try:
                ctrl.setThemeTier("day")
                self.assertEqual(store.get("theme"), "light")
                ctrl.setThemeTier("contrast")
                # contrast stays session-only without mutating settings.theme schema
                self.assertEqual(store.get("theme"), "light")
                ctrl.setClipboardWatch(True)
                self.assertTrue(store.get("clipboard_watch"))

                # Simulate PanEngine tasks + progress events
                ctrl._on_engine_event(
                    "tasks",
                    {
                        "updated": [
                            {
                                "id": "pt-1",
                                "provider": "quark",
                                "name": "夸克样片.mp4",
                                "status": "running",
                                "downloaded": 1024 * 1024,
                                "size": 4 * 1024 * 1024,
                                "speed": 512 * 1024,
                            }
                        ],
                        "removed": [],
                    },
                )
                pt = ctrl.downloadQueueModel.get_task("pan:pt-1")
                self.assertIsNotNone(pt)
                self.assertEqual(pt["provider"], "quark")
                self.assertEqual(pt["progressText"], "25%")
                self.assertGreater(len(pt["waveform"]), 0)

                # Verify real 123 account redaction & MEGA loginless
                ctrl._accounts_map["pan123"] = {"provider": "pan123", "loggedIn": True, "nickname": "SecretNick"}
                ctrl._load_pan_entries("pan123", "分享", [{"index": 0, "id": "", "name": "分享根"}], [])
                self.assertEqual(ctrl.panBrowserModel.accountLabel, "已登录")
                self.assertNotIn("SecretNick", ctrl.panBrowserModel.accountLabel)

                ctrl._load_pan_entries("mega", "MEGA", [{"index": 0, "id": "", "name": "分享根"}], [])
                self.assertEqual(ctrl.panBrowserModel.accountState, "loginless")
                self.assertFalse(ctrl.panBrowserModel.needsLogin)
            finally:
                ctrl.shutdown()

    def test_production_next_ui_cli_offscreen_and_d3d11_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            off_png = Path(td) / "prod_off.png"
            d3d_png = Path(td) / "prod_d3d.png"

            env_off = dict(os.environ)
            env_off["PYTHONPATH"] = str(ROOT_DIR)
            env_off["QT_QPA_PLATFORM"] = "offscreen"
            env_off["QT_QUICK_CONTROLS_STYLE"] = "Basic"
            env_off["QML_DISABLE_DISK_CACHE"] = "1"
            r1 = subprocess.run(
                [sys.executable, "-m", "link_downloader", "--next-ui", "--no-engine", "--data-dir", str(data_dir), "--render-tier", "safe", "--grab", str(off_png)],
                env=env_off,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertIn("warnings=0", r1.stdout)
            self.assertTrue(off_png.exists())

            env_d3d = dict(os.environ)
            env_d3d["PYTHONPATH"] = str(ROOT_DIR)
            env_d3d["QT_QPA_PLATFORM"] = "windows"
            env_d3d["QML_DISABLE_DISK_CACHE"] = "1"
            env_d3d.pop("QT_QUICK_BACKEND", None)
            r2 = subprocess.run(
                [sys.executable, "-m", "link_downloader", "--next-ui", "--no-engine", "--data-dir", str(data_dir), "--render-tier", "full", "--grab", str(d3d_png)],
                env=env_d3d,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertIn("api=Direct3D11", r2.stdout)
            self.assertIn("warnings=0", r2.stdout)
            self.assertTrue(d3d_png.exists())

    def test_stages_mapper_tracks_real_worker_phases(self) -> None:
        st_merge = stages_from_task({"operation": "download", "status": "running", "phase": "正在合并音视频…"})
        by_k = {s["stageKey"]: s["state"] for s in st_merge}
        self.assertEqual(by_k["download"], "done")
        self.assertEqual(by_k["merge"], "active")
        self.assertEqual(by_k["extract"], "skipped")

        st_fail = stages_from_task({"operation": "download_audio", "status": "failed", "phase": "正在提取音频…"})
        by_f = {s["stageKey"]: s["state"] for s in st_fail}
        self.assertEqual(by_f["extract"], "failed")

    def test_preview_bridge_metadata_cover_palette_cancel_and_clear(self) -> None:
        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            provider = StageImageProvider()
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                image_provider=provider,
                job_factory=_make_job,
                enable_preview_jobs=True,
                start_engine=False,
            )
            try:
                ctrl.submitMixedText("https://example.org/watch?v=alpha1")
                self.assertEqual(len(jobs), 1)
                self.assertEqual(jobs[0].started[0][0], "inspect")
                ek = ctrl.selectedEntryKey

                jobs[0].metadata_ready.emit(
                    {
                        "title": "真实元数据样片",
                        "platform": "ExampleVideo",
                        "author": "TestAuthor",
                        "duration_ms": 125000,
                        "heights": [1080, 720],
                        "sizes": {"1080": {"bytes": 42000000, "estimated": True}},
                        "cover_key": "cov-alpha-1",
                    }
                )
                row = ctrl.parsedEntriesModel.get_entry(ek)
                self.assertEqual(row["title"], "真实元数据样片")
                self.assertEqual(row["durationMs"], 125000)
                self.assertEqual(row["coverState"], "loading")
                self.assertEqual(len(row["qualities"]), 3)

                img = QImage(8, 8, QImage.Format.Format_RGBA8888)
                img.fill(QColor(210, 40, 120, 255))
                raw_b64 = base64.b64encode(bytes(img.constBits())).decode("ascii")
                jobs[0].completed.emit({"kind": "result", "width": 8, "height": 8, "rgba": raw_b64})

                row2 = ctrl.parsedEntriesModel.get_entry(ek)
                self.assertEqual(row2["coverState"], "ready")
                self.assertEqual(ctrl.ambientPalette["source"], "cover")
                self.assertTrue(ctrl.ambientPalette["contrastPassed"])
                fetched = provider.requestImage("cover/cov-alpha-1", None, QImage(16, 16, QImage.Format.Format_ARGB32).size())
                self.assertEqual(fetched.width(), 8)

                ctrl.clearCoverCache()
                after = provider.requestImage("cover/cov-alpha-1", None, QImage(16, 16, QImage.Format.Format_ARGB32).size())
                # Falls back to procedural art size (not cached 8x8)
                self.assertNotEqual(after.width(), 8)
            finally:
                ctrl.shutdown()

    def test_same_request_links_to_pending_task_once(self):
        with tempfile.TemporaryDirectory() as td:
            c, _, queue, *_ = self._make_controller(Path(td))
            try:
                hits = []
                c.entryEnqueued.connect(lambda key, tid: hits.append(tid))
                for i in range(2):
                    c.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6?p=1")
                    self.assertTrue(c.enqueueEntry(c.selectedEntryKey), queue.error)
                task, = queue.tasks.values()
                self.assertEqual(hits, ["video:" + task["id"]])
                self.assertIn("已在队列", c.parsedEntriesModel.activeEntry["statusText"])
                self.assertNotIn("already_pending", queue.path.read_text(encoding="utf-8"))
            finally:
                c.shutdown()

    def test_matching_keeps_part_quality_destination_and_clip(self):
        with tempfile.TemporaryDirectory() as td:
            c, _, q, *_ = self._make_controller(Path(td))
            try:
                req = dict(url="https://www.bilibili.com/video/BV1EHmZzcEP6?p=1",
                           name="样片", directory=td, height=720, reuse_pending=True)
                original = q.enqueue(**req)
                for status in ("queued", "running", "paused"):
                    original["status"] = status
                    self.assertTrue(q.enqueue(**req)["already_pending"])
                for change in (dict(height=1080), dict(url=req["url"][:-1]+"2"),
                               dict(directory=str(Path(td)/"other")), dict(output_stem="样片二"),
                               dict(operation="download_clip", clip_range=dict(start_ms=0, end_ms=1000)),
                               dict(operation="download_clip", clip_range=dict(start_ms=0, end_ms=2000))):
                    self.assertNotIn("already_pending", q.enqueue(**dict(req, **change)))
                original["status"] = "failed"
                self.assertNotEqual(q.enqueue(**req)["id"], original["id"])
                self.assertEqual(len(q.tasks), 8)
            finally:
                c.shutdown()

    def test_windows_output_choices_reach_real_queue(self):
        for mode, opts, expected in [
            ("subtitle", {"subtitleTrack": "automatic:en"},
             {"subtitle_track": {"language": "en", "kind": "automatic"}}),
            ("clip", {"clipStart": "0.500", "clipEnd": "00:00:08"},
             {"clip_range": {"start_ms": 500, "end_ms": 8000}}),
            ("danmaku", {}, {"area": 100}),
            ("video", {"namingTemplate": "{author} - {title}", "conflict": "skip"},
             {"skip_existing": True, "output_stem": "测试作者 - 第一_集"}),
        ]:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                c, _, queue, *_ = self._make_controller(Path(td))
                try:
                    c.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6")
                    key = c.selectedEntryKey
                    c._on_preview_metadata(key, {"title": "第一/集", "author": "测试作者",
                        "duration_ms": 9000, "subtitle_tracks": [
                            {"language": "zh", "kind": "manual"}, {"language": "en", "kind": "automatic"}]})
                    self.assertTrue(c.updateParams({"outputMode": mode, **opts}))
                    self.assertTrue(c.enqueueEntry(key), queue.error)
                    task, = queue.tasks.values()
                    self.assertEqual({k: task.get(k) for k in expected}, expected)
                finally:
                    c.shutdown()

    def test_windows_clip_bounds_and_active_options(self):
        with tempfile.TemporaryDirectory() as td:
            c, _, queue, *_ = self._make_controller(Path(td))
            try:
                c.submitMixedText("https://example.org/a\nhttps://example.org/b")
                a, b = [e["entryKey"] for e in c.parsedEntriesModel.all_entries()]
                c.activateEntry(a)
                c._on_preview_metadata(a, {"title": "A", "duration_ms": 4000, "subtitle_tracks": [
                    {"kind": "manual", "language": "zh", "url": "https://private.invalid/file"}]})
                c._on_preview_metadata(b, {"title": "B", "duration_ms": 3000})
                self.assertNotIn("private.invalid", str(c.paramOptions))
                self.assertEqual(c.paramOptions["subtitleTracks"][0]["value"], "manual:zh")
                c.updateParams({"outputMode": "clip", "clipStart": "2", "clipEnd": "5"})
                self.assertFalse(c.enqueueEntry(a))
                self.assertFalse(queue.tasks)
                c.activateEntry(b)
                self.assertFalse(c.paramOptions["subtitleTracks"])
                self.assertFalse(c.params["clipEnd"])
            finally:
                c.shutdown()

    def test_windows_replace_retires_old_entries_and_preserves_first_selection(self):
        jobs = []
        def factory(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]
        with tempfile.TemporaryDirectory() as td:
            c, *_ = self._make_controller(Path(td), job_factory=factory)
            try:
                c.submitMixedText("https://example.org/a\nhttps://example.org/b")
                old = c.parsedEntriesModel.all_entries()
                self.assertEqual(c.selectedEntryKey, old[0]["entryKey"])
                c.submitMixedText("https://example.org/new")
                self.assertEqual(list(c._private_urls), [c.selectedEntryKey])
                self.assertTrue(all(job.cancelled for job in jobs[:2]))
                jobs[0].metadata_ready.emit({"title": "已过期", "duration_ms": 3000})
                self.assertFalse(c.paramOptions["clipUsable"])
            finally:
                c.shutdown()

    def test_windows_web_limits_reach_worker_and_reset(self):
        with tempfile.TemporaryDirectory() as td:
            c, _, queue, *_ = self._make_controller(Path(td))
            try:
                self.assertTrue(c.updateParams({"webSpeedLimitKiB": 512}))
                self.assertEqual((queue.web_worker.web_limit_kib, queue.web_worker.web_connections), (512, 1))
                c.resetParams()
                self.assertEqual((queue.web_worker.web_limit_kib, queue.web_worker.web_connections), (0, 4))
            finally:
                c.shutdown()

    def test_mixed_mobile_shares_use_canonical_queue_and_block_empty_channels(self):
        jobs = []

        def make_job(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]

        wx = "https://weixin.qq.com/sph/Example123"
        canonical = "https://www.douyin.com/video/7123456789012345678"
        with tempfile.TemporaryDirectory() as td:
            ctrl, _, queue, *_ = self._make_controller(Path(td), job_factory=make_job)
            try:
                ctrl.submitMixedText(f"游艇 #旅行 https://v.douyin.com/AbCdEf/ 复制链接，[{wx}]({wx})")
                first, second = ctrl.parsedEntriesModel.all_entries()
                self.assertEqual(jobs[1].started, [("inspect_web_media", wx)])
                jobs[1].completed.emit({"kind": "result", "title": "视频号", "entries": []})
                self.assertFalse(ctrl.enqueueEntry(second["entryKey"]))
                jobs[0].completed.emit({"kind": "result", "media_type": "video", "inspect_url": canonical})
                self.assertEqual(jobs[2].started, [("inspect", canonical)])
                jobs[2].metadata_ready.emit({"title": "游艇", "douyin_share": True})
                jobs[2].completed.emit({"kind": "result"})
                self.assertTrue(ctrl.enqueueEntry(first["entryKey"]))
                self.assertEqual([t["url"] for t in queue.tasks.values()], [canonical])
            finally:
                ctrl.shutdown()

    def test_public_social_media_retry_queues_only_bound_selection(self):
        jobs = []

        def make_job(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]

        page = "https://mp.weixin.qq.com/s/abc"
        ref = page + "#link-social=video." + "a" * 64
        with tempfile.TemporaryDirectory() as td:
            ctrl, _, queue, *_ = self._make_controller(Path(td), job_factory=make_job)
            try:
                ctrl.submitMixedText(page)
                jobs[0].completed.emit({"kind": "error", "text": "无法解析"})
                self.assertEqual(jobs[1].started, [("inspect_web_media", page)])
                jobs[1].completed.emit({"kind": "result", "title": "文章", "entries": [
                    {"media_kind": "video", "url": "https://other.example/v.mp4"},
                    {"media_kind": "video", "url": ref},
                ]})
                row = ctrl.parsedEntriesModel.activeEntry
                self.assertEqual(len(row["subItems"]), 1)
                self.assertNotIn(ref, repr(row))
                self.assertTrue(ctrl.enqueueEntry(row["entryKey"]))
                self.assertEqual([(t["url"], t["operation"]) for t in queue.tasks.values()],
                                 [(ref, "download_web_media")])
            finally:
                ctrl.shutdown()

    def test_single_part_season_preserves_selection_and_enqueues_exact_episode(self):
        from link_downloader import bilibili

        current, other = "BV1EHmZzcEP6", "BV1xx411c7mD"
        episodes = bilibili.season_entries({"ugc_season": {"title": "周榜", "sections": [
            {"title": "2026年", "episodes": [{"bvid": current, "title": "第五十周", "page": {"page": 1, "duration": 2518}}]},
            {"title": "2025年", "episodes": [{"bvid": other, "title": "第一周"}]},
        ]}}, current)
        jobs = []

        def make_job(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]

        with tempfile.TemporaryDirectory() as td:
            ctrl, _, queue, *_ = self._make_controller(Path(td), job_factory=make_job)
            try:
                ctrl.submitMixedText(f"https://www.bilibili.com/video/{current}?vd_source=tracking")
                key = ctrl.selectedEntryKey
                jobs[0].completed.emit({"kind": "result", "title": "本期", "parts": [{"page": 1}], "season": episodes})
                self.assertEqual(jobs[1].started[0][0], "inspect")
                row = ctrl.parsedEntriesModel.activeEntry
                self.assertEqual(row["episodeGroups"], ["2026年", "2025年"])
                self.assertEqual(row["episodeTitle"], "周榜")
                self.assertEqual(row["selectedCount"], 1)
                self.assertTrue(row["subItems"][0]["current"])
                self.assertEqual(row["subItems"][0]["durationMs"], 2518000)
                self.assertNotIn("https://", repr(row["subItems"]))
                ctrl.setAllSubItemsChecked(key, False)
                ctrl.setGroupChecked(key, "2025年", True)
                jobs[1].metadata_ready.emit({"cover_key": "art", "title": "本期", "heights": [720]})
                jobs[1].completed.emit({"kind": "result", "width": 8, "height": 8,
                                        "rgba": base64.b64encode(bytes([255]*256)).decode("ascii")})
                self.assertEqual(ctrl.parsedEntriesModel.activeEntry["coverState"], "ready")
                self.assertTrue(ctrl.enqueueEntry(key))
                self.assertEqual([task["url"] for task in queue.tasks.values()], [bilibili.canonical_part_url(other, 1)])
                self.assertEqual(ctrl.parsedEntriesModel.activeEntry["selectedCount"], 0)
                self.assertFalse(ctrl.enqueueEntry(key))
            finally:
                ctrl.shutdown()

    def test_preview_bridge_parts_and_subitem_enqueue(self) -> None:
        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                job_factory=_make_job,
                enable_preview_jobs=True,
                start_engine=False,
            )
            try:
                ctrl.submitMixedText("https://www.bilibili.com/video/BV1xx411c7mD")
                self.assertEqual(jobs[0].started[0][0], "inspect_parts")
                ek = ctrl.selectedEntryKey
                jobs[0].completed.emit(
                    {
                        "kind": "result",
                        "title": "合集示例",
                        "parts": [
                            {"page": 1, "title": "P1 导言", "url": "https://www.bilibili.com/video/BV1xx411c7mD?p=1", "duration_ms": 60000},
                            {"page": 2, "title": "P2 实战", "url": "https://www.bilibili.com/video/BV1xx411c7mD?p=2", "duration_ms": 90000},
                        ],
                    }
                )
                row = ctrl.parsedEntriesModel.get_entry(ek)
                self.assertEqual(row["mode"], "parts")
                self.assertEqual(len(row["subItems"]), 2)
                self.assertEqual(jobs[1].started[0][0], "inspect")
                jobs[1].completed.emit({"kind": "error", "text": "封面不可用"})
                self.assertEqual(ctrl.parsedEntriesModel.activeEntry["status"], "ready")
                # Raw URLs must never leak into QML model rows
                self.assertNotIn("https://", str(row["subItems"]))

                ctrl.setSubItemChecked(ek, "parts:1", False)
                self.assertTrue(ctrl.enqueueEntry(ek))
                self.assertEqual(len(vq.tasks), 1)
                only_task = next(iter(vq.tasks.values()))
                self.assertEqual(only_task["name"], "P2 实战")
                row_after = ctrl.parsedEntriesModel.get_entry(ek)
                states = {s["itemKey"]: s["state"] for s in row_after["subItems"]}
                self.assertEqual(states["parts:1"], "idle")
                self.assertEqual(states["parts:2"], "done")
            finally:
                ctrl.shutdown()

    def test_clipboard_watcher_enable_offer_dismiss_and_accept(self) -> None:
        clip = _StubClipboard()
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                clipboard_watcher=clip,
                start_engine=False,
            )
            try:
                self.assertFalse(clip.is_enabled)
                ctrl.setClipboardWatch(True)
                self.assertTrue(clip.is_enabled)
                self.assertTrue(store.get("clipboard_watch"))

                secret_text = "https://pan.quark.cn/s/secret123456 提取码: ab99"
                clip.found.emit(secret_text, 1)
                self.assertTrue(ctrl.clipboardOfferVisible)
                self.assertEqual(ctrl.clipboardOfferCount, 1)
                self.assertNotIn("secret123456", ctrl.clipboardOfferPreview)
                self.assertNotIn("ab99", ctrl.clipboardOfferPreview)

                ctrl.dismissClipboardOffer()
                self.assertFalse(ctrl.clipboardOfferVisible)
                self.assertEqual(clip.forgotten[-1], secret_text)

                clip.found.emit("https://www.bilibili.com/video/BV1xx411c7mD", 1)
                ctrl.acceptClipboardOffer()
                self.assertFalse(ctrl.clipboardOfferVisible)
                self.assertEqual(ctrl.parsedEntriesModel.rowCount(), 1)
            finally:
                ctrl.shutdown()

    def test_pan_qr_login_and_captcha_modal_flow(self) -> None:
        eng = _StubPanEngine()
        provider = StageImageProvider()
        tiny_png = QImage(4, 4, QImage.Format.Format_ARGB32)
        tiny_png.fill(QColor(0, 0, 0))
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        tiny_png.save(buf, "PNG")
        png_b64 = "data:image/png;base64," + base64.b64encode(bytes(buf.data())).decode("ascii")

        def _rpc(method, params, cb):
            if method == "startQR" and cb:
                cb({"id": "qr-1", "image": png_b64}, "")
                return 11
            if method == "pollQR" and cb:
                cb({"state": "confirmed", "account": {"provider": "pan123", "nickname": "TOP_SECRET_NICK"}}, "")
                return 12
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare" and cb:
                cb({"sessionId": "sid-1", "title": "123测试", "entries": []}, "")
                return 13
            if cb:
                cb({}, "")
            return 14

        eng.handler = _rpc
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                pan_engine_obj=eng,
                image_provider=provider,
                start_engine=False,
            )
            try:
                eng.ready.emit()
                ctrl.panLoadShare("pan123", "https://www.123pan.com/s/test", "", False)
                self.assertEqual(ctrl.panBrowserModel.accountState, "logged_out")

                ctrl.panLogin("pan123")
                self.assertTrue(ctrl.panAuthOpen)
                self.assertEqual(ctrl.panAuthMode, "qr")
                self.assertTrue(ctrl.panAuthImageKey.startswith("qr-pan123-"))
                # Trigger poll directly without sleeping 500ms
                ctrl._poll_pan_qr()
                self.assertFalse(ctrl.panAuthOpen)
                self.assertEqual(ctrl.panBrowserModel.accountState, "logged_in")
                self.assertEqual(ctrl.panBrowserModel.accountLabel, "已登录")
                self.assertNotIn("TOP_SECRET_NICK", ctrl.panBrowserModel.accountLabel)

                # Captcha event opens modal, Escape cancels it cleanly before settings
                ctrl.openSettings()
                eng.engine_event.emit("captcha", {"id": "cap-99", "image": png_b64})
                self.assertTrue(ctrl.panAuthOpen)
                self.assertEqual(ctrl.panAuthMode, "captcha")
                ctrl.panSubmitCaptcha("", "42AB")
                self.assertFalse(ctrl.panAuthOpen)
                self.assertIn(("submitCaptcha", {"id": "cap-99", "code": "42AB"}), eng.calls)
                self.assertTrue(ctrl.settingsOpen)
                ctrl.handleKey("Escape", "")
                self.assertFalse(ctrl.settingsOpen)
            finally:
                ctrl.shutdown()

    def test_share_scanner_bfs_stop_resume_and_chunked_submit(self) -> None:
        eng = _StubPanEngine()
        fail_once = {"done": False}
        root_entries = [{"id": "d1", "name": "剧集", "isDir": True}, {"id": "d_bad", "name": "临时", "isDir": True}]
        d1_entries = [{"id": f"f{i}", "name": f"ep{i:02d}.mp4", "isDir": False, "size": 1024} for i in range(55)]

        def _rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare" and cb:
                cb({"sessionId": "sid-scan", "title": "大分享", "entries": root_entries}, "")
                return 21
            if method == "listDir" and cb:
                if params.get("dirId") == "d_bad" and not fail_once["done"]:
                    fail_once["done"] = True
                    cb(None, "网络抖动")
                    return 22
                if params.get("dirId") == "d1":
                    cb(d1_entries, "")
                    return 23
                cb([{"id": "f_extra", "name": "bonus.srt", "isDir": False, "size": 256}], "")
                return 24
            if method == "addShareTasks" and cb:
                entries = params.get("entries") or []
                # Real AddResult.Added is []queue.TaskView: task ids differ from entry ids.
                cb({"added": [
                    {"id": f"mega:task-{e.get('name')}", "name": e.get("name"), "provider": "mega"}
                    for e in entries
                ], "errors": []}, "")
                return 25
            if cb:
                cb({}, "")
            return 26

        eng.handler = _rpc
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                pan_engine_obj=eng,
                start_engine=False,
            )
            try:
                eng.ready.emit()
                ctrl.panLoadShare("mega", "https://mega.nz/folder/testtest", "", False)
                ctrl.panStartScan()
                self.assertEqual(ctrl.panBrowserModel.scanState, "partial")
                self.assertEqual(ctrl.panBrowserModel.unreadDirs, 1)

                ctrl.panSearch("ep0")
                # 1 breadcrumb row + 10 matched files (ep00.mp4 .. ep09.mp4)
                self.assertEqual(ctrl.panBrowserModel.rowCount(), 11)

                ctrl.panRetryUnreadDirs()
                self.assertEqual(ctrl.panBrowserModel.scanState, "done")
                self.assertEqual(ctrl.panBrowserModel.unreadDirs, 0)

                ctrl.panSearch("")
                ctrl.panSelectAllVisible(True)
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 56)
                ctrl.panDownloadSelected()
                add_calls = [p for m, p in eng.calls if m == "addShareTasks"]
                self.assertEqual([len(c["entries"]) for c in add_calls], [50, 6])
                for call in add_calls:
                    self.assertEqual(set(call), {"sessionId", "entries", "saveDir"})
                    for entry in call["entries"]:
                        self.assertIsInstance(entry, dict)
                        self.assertIn("id", entry)
                self.assertEqual(ctrl._pan_submit_done, 56)
                file_rows = [r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertTrue(file_rows)
                self.assertTrue(all(r.get("locked") and not r.get("checked") and not r.get("selectable") for r in file_rows))

                ctrl.panCloseShare()
                self.assertIn("closeShare", [m for m, _ in eng.calls])
            finally:
                ctrl.shutdown()

    def test_portable_qml_whitelist_prune_and_size(self) -> None:
        import PySide6

        site_packages = Path(PySide6.__file__).resolve().parent.parent
        qml_root = site_packages / "PySide6" / "qml"
        self.assertTrue(qml_root.is_dir())
        self.assertTrue(build_portable.qt_prune(qml_root, include_next_ui=False))
        self.assertFalse(build_portable.qt_prune(qml_root, include_next_ui=True))
        self.assertFalse(build_portable.qt_prune(qml_root / "builtins.qmltypes", include_next_ui=True))
        self.assertFalse(build_portable.qt_prune(qml_root / "QtQuick" / "Effects", include_next_ui=True))
        self.assertFalse(build_portable.qt_prune(qml_root / "QtQuick" / "Window", include_next_ui=True))
        self.assertFalse(build_portable.qt_prune(qml_root / "QtQuick" / "Controls" / "Basic", include_next_ui=True))
        self.assertTrue(build_portable.qt_prune(qml_root / "QtQuick" / "VirtualKeyboard", include_next_ui=True))
        self.assertTrue(build_portable.qt_prune(qml_root / "QtQuick" / "Controls" / "Material", include_next_ui=True))
        self.assertTrue(build_portable.qt_prune(qml_root / "QtQuick" / "Dialogs", include_next_ui=True))
        self.assertTrue(build_portable.qt_prune(qml_root / "QtTest", include_next_ui=True))

        # Walk keeping the same prune rule as copy_tree to measure kept footprint
        kept_bytes = 0
        kept_files = 0
        longest = 0

        def _walk(d: Path):
            nonlocal kept_bytes, kept_files, longest
            for entry in d.iterdir():
                if entry.name in build_portable.SKIP_DIRS or entry.name in build_portable.SKIP_FILES:
                    continue
                if build_portable.qt_prune(entry, include_next_ui=True):
                    continue
                if entry.is_dir():
                    _walk(entry)
                else:
                    kept_bytes += entry.stat().st_size
                    kept_files += 1
                    rel_len = len(entry.relative_to(site_packages).as_posix())
                    longest = max(longest, rel_len)

        _walk(qml_root)
        kept_mib = kept_bytes / (1024 * 1024)
        self.assertGreater(kept_files, 20)
        self.assertLess(kept_mib, 8.5, f"Pruned QML unexpectedly large: {kept_mib:.2f} MiB")
        self.assertLess(longest, 140)

    def test_gallery_routing_and_xiaohongshu_context_isolation(self) -> None:
        from link_downloader.next_ui.preview_bridge import pick_inspect_operation

        self.assertEqual(pick_inspect_operation("https://v.douyin.com/abc1234/"), "inspect_douyin_gallery")
        self.assertEqual(pick_inspect_operation("https://v.kuaishou.com/abc1234"), "inspect_kuaishou_gallery")
        self.assertEqual(pick_inspect_operation("https://xhslink.com/abc1234"), "inspect_xiaohongshu_gallery")
        self.assertEqual(pick_inspect_operation("https://www.instagram.com/p/CxYz12345/"), "inspect_instagram_gallery")
        self.assertEqual(pick_inspect_operation("https://x.com/user/status/1234567890"), "inspect_x_gallery")

        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        xhs_url = "https://www.xiaohongshu.com/explore/65aabbccdd11223344556677?xsec_token=SECRET_TOK_123&xsec_source=pc_share"
        canon_xhs = "https://www.xiaohongshu.com/explore/65aabbccdd11223344556677"
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                job_factory=_make_job,
                enable_preview_jobs=True,
                start_engine=False,
            )
            try:
                ctrl.submitMixedText(xhs_url)
                self.assertEqual(jobs[0].started[0][0], "inspect_xiaohongshu_gallery")
                ek = ctrl.selectedEntryKey
                jobs[0].completed.emit(
                    {
                        "kind": "result",
                        "title": "小红书图集样片",
                        "canonical_url": canon_xhs,
                        "entries": [
                            {
                                "index": 1,
                                "title": "图 1",
                                "media_kind": "image",
                                "selection": "image.1.aaaaaaaaaaaaaaaa",
                            },
                            {
                                "index": 2,
                                "title": "实况 2",
                                "media_kind": "live",
                                "selection": "live.2.bbbbbbbbbbbbbbbb",
                            },
                        ],
                    }
                )
                row = ctrl.parsedEntriesModel.get_entry(ek)
                self.assertEqual(row["mode"], "gallery")
                self.assertEqual(len(row["subItems"]), 2)
                self.assertNotIn("SECRET_TOK_123", str(row))
                self.assertTrue(ctrl.enqueueEntry(ek))
                self.assertEqual(len(vq.tasks), 2)
                ops = {t["operation"] for t in vq.tasks.values()}
                self.assertEqual(ops, {"download_xiaohongshu_media"})
                from link_downloader import xiaohongshu_gallery

                for task in vq.tasks.values():
                    self.assertIn("#media=", task["url"])
                    xiaohongshu_gallery._selection_request(task["url"])

                # Fallback when gallery inspect resolves to ordinary video
                ctrl.submitMixedText("https://v.douyin.com/vid9999/")
                jobs[1].completed.emit({"kind": "result", "media_type": "video", "inspect_url": "https://www.douyin.com/video/1234567890123456789"})
                self.assertEqual(jobs[2].started[0][0], "inspect")
            finally:
                ctrl.shutdown()

    def test_gallery_all_five_sites_use_real_selection_entries(self) -> None:
        from link_downloader import (
            douyin_gallery,
            instagram_gallery,
            kuaishou_gallery,
            x_gallery,
            xiaohongshu_gallery,
        )

        cases = [
            (
                "douyin",
                douyin_gallery,
                "https://www.douyin.com/note/7300000000000000000",
                [
                    {"index": 1, "title": "图 1", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "实况 2", "media_kind": "live", "selection": "live.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
            (
                "kuaishou",
                kuaishou_gallery,
                "https://www.kuaishou.com/short-video/3xabc1234567",
                [
                    {"index": 1, "title": "图 1", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "音乐", "media_kind": "audio", "selection": "audio.3.cccccccccccccccc"},
                ],
            ),
            (
                "instagram",
                instagram_gallery,
                "https://www.instagram.com/p/CxYz12345/",
                [
                    {"index": 1, "title": "Photo", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "Clip", "media_kind": "video", "selection": "video.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
            (
                "x",
                x_gallery,
                "https://x.com/user/status/1234567890",
                [
                    {"index": 1, "title": "Photo", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "Clip", "media_kind": "video", "selection": "video.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
            (
                "xiaohongshu",
                xiaohongshu_gallery,
                "https://www.xiaohongshu.com/explore/65aabbccdd11223344556677",
                [
                    {"index": 1, "title": "图 1", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "实况 2", "media_kind": "live", "selection": "live.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
        ]
        for site, module, canonical, entries in cases:
            with self.subTest(site=site), tempfile.TemporaryDirectory() as td:
                ctrl, _store, vq, _hb, _worker, _dl = self._make_controller(Path(td))
                try:
                    for entry in entries:
                        self.assertEqual(set(entry), {"index", "title", "media_kind", "selection"})
                    ek = f"e:gallery-{site}"
                    ctrl._private_urls[ek] = canonical
                    ctrl._parsed_model.load_entries(
                        [
                            {
                                "entryKey": ek,
                                "line": 1,
                                "source": "video",
                                "displayHost": site,
                                "title": f"{site} 图集",
                                "status": "ready",
                                "canEnqueue": True,
                            }
                        ],
                        selected_key=ek,
                    )
                    ctrl._on_preview_list(
                        ek,
                        "gallery",
                        {
                            "title": f"{site} 图集",
                            "gallery_site": site,
                            "canonical_url": canonical,
                            "entries": entries,
                        },
                    )
                    row = ctrl._parsed_model.get_entry(ek)
                    self.assertEqual(row["mode"], "gallery")
                    self.assertTrue(all(s["selectable"] and s["checked"] for s in row["subItems"]))
                    self.assertTrue(ctrl.enqueueEntry(ek))
                    self.assertEqual(len(vq.tasks), len(entries))
                    for task in vq.tasks.values():
                        self.assertEqual(task["operation"], f"download_{site}_media")
                        self.assertIn("#media=", task["url"])
                        module._selection_request(task["url"])
                finally:
                    ctrl.shutdown()

    def test_only_x_video_selector_accepts_gif_output_suffix(self):
        from link_downloader.queue_privacy import classify
        url = "https://x.com/user/status/1234567890#media=video.1.0123456789abcdef.gif"
        self.assertFalse(classify(url).private)
        for private in (url.replace("x.com", "example.org"), url.replace("video.", "image."),
                        url + ".secret", url.replace("#", "?token=secret#"),
                        url.replace("abcdef", "abcdef1234")):
            self.assertTrue(classify(private).private)
            self.assertNotIn("#media=", classify(private).stored)

    def test_x_animation_format_single_and_batch_keep_regular_video_unchanged(self):
        from link_downloader import x_gallery
        for batch in (False, True):
            for fmt in ("gif", "mp4"):
                with self.subTest(batch=batch, fmt=fmt), tempfile.TemporaryDirectory() as td:
                    ctrl, _store, vq, _hb, _worker, _dl = self._make_controller(Path(td))
                    try:
                        url = "https://x.com/user/status/1234567890"
                        ctrl.submitMixedText(url)
                        key = ctrl.selectedEntryKey
                        ctrl._on_preview_list(key, "gallery", {
                            "gallery_site": "x", "canonical_url": url,
                            "entries": [{"index": n, "title": f"item {n}", "media_kind": "video",
                                         "animated": n == 1, "selection": f"video.{n}.0123456789abcdef"}
                                        for n in (1, 2)],
                        })
                        self.assertEqual(ctrl.parsedEntriesModel.activeEntry["animationFormat"], "gif")
                        self.assertFalse(ctrl.setAnimationFormat(key, "unknown"))
                        self.assertTrue(ctrl.setAnimationFormat(key, fmt))
                        if batch:
                            self.assertEqual(ctrl.gallerySubmit("all"), 2)
                        else:
                            self.assertTrue(ctrl.enqueueEntry(key))
                        requests = [x_gallery._selection_request(t["url"])[1] for t in vq.tasks.values()]
                        self.assertCountEqual(requests, [
                            "video.1.0123456789abcdef" + (".gif" if fmt == "gif" else ""),
                            "video.2.0123456789abcdef",
                        ])
                    finally:
                        ctrl.shutdown()

    def test_live_capture_and_comments_gating_and_enqueue(self) -> None:
        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            data_dir = tmp / "appdata"
            dl_dir = tmp / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                job_factory=_make_job,
                enable_preview_jobs=True,
                start_engine=False,
            )
            try:
                # A live-looking URL alone must not enable timed live capture.
                ctrl.submitMixedText("https://live.bilibili.com/21452505")
                ek = ctrl.selectedEntryKey
                modes = {m["key"]: m["enabled"] for m in ctrl.paramOptions["outputModes"]}
                self.assertFalse(modes["live"])
                self.assertFalse(modes["comments"])
                # Only real worker metadata with is_live=True enables it.
                jobs[0].metadata_ready.emit(
                    {"title": "直播示例", "is_live": True, "cover_key": "", "heights": [1080]}
                )
                modes = {m["key"]: m["enabled"] for m in ctrl.paramOptions["outputModes"]}
                self.assertTrue(modes["live"])
                self.assertTrue(ctrl.paramOptions["isLive"])

                self.assertFalse(ctrl.updateParams({"liveSeconds": 90}))
                self.assertTrue(ctrl.updateParams({"outputMode": "live", "liveSeconds": 300}))
                self.assertTrue(ctrl.enqueueEntry(ctrl.selectedEntryKey))
                live_task = next(iter(vq.tasks.values()))
                self.assertEqual(live_task["operation"], "record_live")
                self.assertEqual(live_task["live_seconds"], 300)

                ctrl.submitMixedText("https://www.bilibili.com/video/BV1xx411c7mD")
                modes2 = {m["key"]: m["enabled"] for m in ctrl.paramOptions["outputModes"]}
                self.assertFalse(modes2["live"])
                self.assertTrue(modes2["comments"])
                self.assertTrue(ctrl.updateParams({"outputMode": "comments"}))
                self.assertTrue(ctrl.enqueueEntry(ctrl.selectedEntryKey))
                tasks_by_op = {t["operation"]: t for t in vq.tasks.values()}
                self.assertIn("download_comments", tasks_by_op)
                self.assertNotIn("live_seconds", tasks_by_op["download_comments"])
            finally:
                ctrl.shutdown()

    def test_gallery_to_parts_clears_stale_sub_op(self) -> None:
        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir,
                settings_store=store,
                video_queue=vq,
                history_bridge=hb,
                job_factory=_make_job,
                enable_preview_jobs=True,
                start_engine=False,
            )
            try:
                ctrl.submitMixedText("https://www.bilibili.com/video/BV1xx411c7mD")
                ek = ctrl.selectedEntryKey
                ctrl._private_sub_ops[ek] = "download_douyin_media"
                jobs[0].completed.emit(
                    {
                        "kind": "result",
                        "title": "普通分P",
                        "parts": [
                            {"page": 1, "title": "P1", "url": "https://www.bilibili.com/video/BV1xx411c7mD?p=1"},
                            {"page": 2, "title": "P2", "url": "https://www.bilibili.com/video/BV1xx411c7mD?p=2"},
                        ],
                    }
                )
                self.assertNotIn(ek, ctrl._private_sub_ops)
            finally:
                ctrl.shutdown()

    def test_bilibili_audio_streams_and_locked_qualities_reach_entry_and_queue(self) -> None:
        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir, settings_store=store, video_queue=vq,
                history_bridge=hb, job_factory=_make_job, enable_preview_jobs=True,
                start_engine=False)
            try:
                ctrl.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6")
                ek = ctrl.selectedEntryKey
                # The parts probe then the single-video inspect.
                self.assertEqual(jobs[0].started[0][0], "inspect_parts")
                jobs[0].completed.emit({"kind": "result", "title": "单P",
                                        "parts": [{"page": 1, "title": "P1",
                                                   "url": "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"}]})
                inspect = next(j for j in jobs if j.started[0][0] == "inspect")
                inspect.metadata_ready.emit({
                    "title": "样片", "heights": [1080, 720], "audio_available": True,
                    "bili_public": True,
                    "audio_streams": [
                        {"format_id": "30280", "codec": "AAC", "container": "M4A",
                         "kbps": 100, "size_kind": 2, "size_bytes": 1258291,
                         "label": "仅音频 · AAC · 100 kbps · M4A · 1.3 MB"},
                        {"format_id": "30216", "codec": "AAC", "container": "M4A",
                         "kbps": 56, "size_kind": 2, "size_bytes": 693248,
                         "label": "仅音频 · AAC · 56 kbps · M4A · 693 KB"},
                    ],
                    "locked_qualities": [
                        {"label": "4K 超高清", "reason": "需要大会员账号"},
                        {"label": "1080P 60帧", "reason": "需要大会员账号"},
                    ],
                })
                row = ctrl.parsedEntriesModel.activeEntry
                self.assertTrue(row["audioAvailable"])
                self.assertEqual([s["format_id"] for s in row["audioStreams"]],
                                 ["30280", "30216", ""])
                self.assertEqual(row["audioStreams"][-1]["label"], "仅音频 · 转为 MP3")
                self.assertEqual([q["label"] for q in row["lockedQualities"]],
                                 ["4K 超高清", "1080P 60帧"])
                self.assertEqual(row["lockedQualities"][0]["reason"], "需要大会员账号")
                self.assertNotIn("https://", str(row["audioStreams"]))
                self.assertNotIn("https://", str(row["lockedQualities"]))
                self.assertIn("未登录 B 站", row["statusText"])
                self.assertIn("480P", row["statusText"])
                self.assertIn("720P/1080P", row["statusText"])
                self.assertIn("以账号权益为准", row["statusText"])

                # Pick one AAC/M4A stream: it must enqueue download_original_audio
                # with the exact numeric audio_format_id.
                self.assertTrue(ctrl.updateParams(
                    {"outputMode": "original_audio", "audioFormatId": "30216"}))
                self.assertTrue(ctrl.enqueueEntry(ek), vq.error)
                task, = vq.tasks.values()
                self.assertEqual(task["operation"], "download_original_audio")
                self.assertEqual(task["audio_format_id"], "30216")
                self.assertIsNone(task["height"])
            finally:
                ctrl.shutdown()

    def test_bilibili_mp3_option_enqueues_download_audio_and_no_audio_disables_modes(self) -> None:
        jobs: list[_StubJob] = []

        def _make_job(parent):
            j = _StubJob(parent)
            jobs.append(j)
            return j

        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "appdata"
            dl_dir = Path(td) / "downloads"
            data_dir.mkdir(parents=True)
            dl_dir.mkdir(parents=True)
            store = SettingsStore(data_dir / "settings.json")
            store.set("default_download_dir", str(dl_dir))
            store.set("video_download_dir", str(dl_dir))
            worker = _StubWorker()
            vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
            hb = HistoryBridge(data_dir / "history.sqlite3")
            ctrl = RealStageController(
                data_dir=data_dir, settings_store=store, video_queue=vq,
                history_bridge=hb, job_factory=_make_job, enable_preview_jobs=True,
                start_engine=False)
            try:
                ctrl.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6")
                ek = ctrl.selectedEntryKey
                jobs[0].completed.emit({"kind": "result", "title": "单P",
                                        "parts": [{"page": 1, "title": "P1",
                                                   "url": "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"}]})
                inspect = next(j for j in jobs if j.started[0][0] == "inspect")
                # A resource without any audio track must disable both audio modes.
                inspect.metadata_ready.emit({
                    "title": "无声", "heights": [1080], "audio_available": False,
                    "audio_streams": [], "locked_qualities": [],
                })
                modes = {m["key"]: m for m in ctrl.paramOptions["outputModes"]}
                self.assertFalse(modes["audio"]["enabled"])
                self.assertFalse(modes["original_audio"]["enabled"])
                self.assertIn("音轨", modes["audio"]["reason"])
                self.assertEqual(ctrl.parsedEntriesModel.activeEntry["audioStreams"], [])
                self.assertFalse(ctrl.parsedEntriesModel.activeEntry["audioAvailable"])
                # Trying to switch to audio is refused; the mode stays video.
                self.assertFalse(ctrl.updateParams({"outputMode": "audio"}))
                self.assertEqual(ctrl.params["outputMode"], "video")
                # A later ready result with audio re-enables the modes and offers MP3.
                inspect.metadata_ready.emit({
                    "title": "有声", "heights": [1080], "audio_available": True,
                    "audio_streams": [], "locked_qualities": [],
                })
                modes = {m["key"]: m for m in ctrl.paramOptions["outputModes"]}
                self.assertTrue(modes["audio"]["enabled"])
                self.assertTrue(modes["original_audio"]["enabled"])
                self.assertEqual([s["label"] for s in ctrl.parsedEntriesModel.activeEntry["audioStreams"]],
                                 ["仅音频 · 转为 MP3"])
                self.assertTrue(ctrl.updateParams({"outputMode": "audio", "audioFormatId": ""}))
                self.assertTrue(ctrl.enqueueEntry(ek), vq.error)
                task, = vq.tasks.values()
                self.assertEqual(task["operation"], "download_audio")
                self.assertNotIn("audio_format_id", task)
            finally:
                ctrl.shutdown()

    def test_audio_format_id_validation_and_queue_rejections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctrl, _store, vq, _hb, _worker, _dl = self._make_controller(Path(td))
            try:
                self.assertTrue(ctrl.updateParams({"audioFormatId": "30280"}))
                self.assertTrue(ctrl.updateParams({"audioFormatId": ""}))
                for bad in ("abc", "30280; x", "1" * 13, "30280]/best"):
                    with self.subTest(bad=bad):
                        self.assertFalse(ctrl.updateParams({"audioFormatId": bad}))
                base = dict(url="https://www.bilibili.com/video/BV1EHmZzcEP6?p=1",
                            name="样片", directory=td, height=None)
                self.assertIsNone(vq.enqueue(**base, audio_format_id="30280"),
                                  "audio_format_id is only valid for download_original_audio")
                self.assertIsNone(vq.enqueue(**base, operation="download_audio",
                                             audio_format_id="30280"))
                for bad in ("abc", "30280; x", "", 30280):
                    with self.subTest(bad=bad):
                        self.assertIsNone(vq.enqueue(
                            **base, operation="download_original_audio",
                            audio_format_id=bad))
                task = vq.enqueue(**base, operation="download_original_audio",
                                  audio_format_id="30280")
                self.assertIsNotNone(task, vq.error)
                self.assertEqual(task["audio_format_id"], "30280")
            finally:
                ctrl.shutdown()


class _StubJob(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started: list[tuple[str, str]] = []
        self.preview_flags: list[bool] = []
        self.cancelled = False

    def start(self, op: str, url: str, *, preview: bool = False) -> None:
        self.started.append((op, url))
        self.preview_flags.append(bool(preview))

    def cancel(self) -> None:
        self.cancelled = True


class _StubClipboard(QObject):
    found = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.is_enabled = False
        self.forgotten: list[str] = []

    def set_enabled(self, enabled: bool) -> None:
        self.is_enabled = bool(enabled)

    def forget(self, text: str = "") -> None:
        self.forgotten.append(text)


class _StubPanEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.online = False
        self.closing = False
        self.calls: list[tuple[str, dict]] = []
        self.handler = None
        self.ready.connect(lambda: setattr(self, "online", True))

    def start(self) -> None:
        self.online = True
        self.ready.emit()

    def shutdown(self) -> None:
        self.online = False
        self.closing = True

    def cancel(self, request_id: int) -> None:
        pass

    def request(self, method: str, params=None, callback=None) -> int:
        p = dict(params or {})
        self.calls.append((method, p))
        if self.handler is not None:
            return self.handler(method, p, callback)
        if callback:
            callback({}, "")
        return len(self.calls)


if __name__ == "__main__":
    unittest.main()
