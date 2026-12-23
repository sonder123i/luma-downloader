"""Offline media-mode / cross-episode consistency regressions (parity127 batch 1).

The same file can be pointed at the frozen baseline controller through
``PARITY127_MEDIA_ROOT`` to prove each regression fails before the fix.
No network, real account, desktop or user directory is touched.
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

_OVERRIDE = os.environ.get("PARITY127_MEDIA_ROOT", "").strip()
if _OVERRIDE:
    _root = str(Path(_OVERRIDE).resolve())
    if _root in sys.path:
        sys.path.remove(_root)
    sys.path.insert(0, _root)
else:
    _root = str(Path(__file__).resolve().parents[1])
    if _root not in sys.path:
        sys.path.insert(0, _root)

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.next_ui.controller import RealStageController  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

WORK = Path(os.environ.get(
    "PARITY127_MEDIA_WORK",
    str(Path(__file__).resolve().parents[1] / ".tmp/parity127/媒体模式与跨集一致性/work/unit"),
))
WORK.mkdir(parents=True, exist_ok=True)

URL_A = "https://www.bilibili.com/video/BV1MainA0001/?p=1"
URL_B = "https://www.bilibili.com/video/BV1FocusB002/?p=1"
URL_C = "https://www.bilibili.com/video/BV1ThirdC003/?p=1"
URL_S = "https://www.bilibili.com/video/BV1SingleS04/?p=1"
URL_NEW = "https://www.bilibili.com/video/BV1NewLink05/?p=1"
TITLE_A = "我举办了一场串子大赛！"
TITLE_B = "上班打游戏被老板抓了！"
TITLE_C = "第三集新标题"
DUR_A = 620000
DUR_B = 467000
CID_A, CID_B, CID_C = 1110001, 2220002, 3330003


class Job(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started = []
        self.request = {}
        self.cancelled = False

    def start(self, op, url, *, preview=False, **kw):
        self.started.append((op, url, bool(preview)))
        self.request = {"operation": op, "url": url, "preview": bool(preview), **kw}

    def cancel(self):
        self.cancelled = True

    def deleteLater(self):
        super().deleteLater()


class NoopWorker(QObject):
    progress = Signal(dict)
    completed = Signal(dict)

    def start(self, *args, **kwargs):
        pass

    def cancel(self):
        pass


def pump(seconds=0.03):
    end = time.time() + seconds
    app = QApplication.instance()
    while time.time() < end:
        if app is not None:
            app.processEvents()
        time.sleep(0.004)


def pixels(rgb):
    return base64.b64encode(bytes(rgb + (255,)) * 4).decode("ascii")


def season_rows(n=60):
    rows = []
    for i in range(1, n + 1):
        if i == 1:
            url, title, dur, cid = URL_A, TITLE_A, DUR_A, CID_A
        elif i == 2:
            url, title, dur, cid = URL_B, TITLE_B, DUR_B, CID_B
        elif i == 3:
            url, title, dur, cid = URL_C, TITLE_C, 300000, CID_C
        else:
            url = f"https://www.bilibili.com/video/BV1Ep{i:06d}/?p=1"
            title, dur, cid = f"第 {i} 期", 300000 + i, 4000000 + i
        rows.append({"url": url, "title": title, "section": "第 1 组",
                     "seasonTitle": "串子大赛合集", "duration_ms": dur, "cid": cid})
    return rows


def frame_a(**extra):
    frame = {
        "title": TITLE_A, "platform": "哔哩哔哩", "author": "UP主", "duration_ms": DUR_A,
        "heights": [1080, 720], "quality_details": {}, "sizes": {},
        "audio_streams": [{"format_id": "30280", "codec": "AAC", "container": "M4A",
                           "kbps": 176, "size_kind": 2, "size_bytes": 1000}],
        "audio_available": True,
        "subtitle_tracks": [{"language": "zh", "kind": "manual"}],
        "cid": CID_A, "permission": "public", "bili_public": True,
    }
    frame.update(extra)
    return frame


def frame_b(**extra):
    frame = {
        "title": TITLE_B, "author": "UP主", "duration_ms": DUR_B,
        "heights": [480], "quality_details": {}, "sizes": {},
        "audio_streams": [{"format_id": "30232", "codec": "AAC", "container": "M4A",
                           "kbps": 93, "size_kind": 2, "size_bytes": 900}],
        "audio_available": True,
        "subtitle_tracks": [{"language": "en", "kind": "manual"}],
        "cid": CID_B, "permission": "public", "bili_public": True,
    }
    frame.update(extra)
    return frame


def frame_c(**extra):
    frame = {
        "title": TITLE_C, "author": "UP主", "duration_ms": 300000,
        "heights": [720], "quality_details": {}, "sizes": {},
        "audio_streams": [{"format_id": "30280", "codec": "AAC", "container": "M4A",
                           "kbps": 176, "size_kind": 2, "size_bytes": 1000}],
        "audio_available": True, "subtitle_tracks": [], "cid": CID_C,
    }
    frame.update(extra)
    return frame


class MediaCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, *, data_dir: Path | None = None, settings: dict | None = None):
        holder = None
        if data_dir is None:
            holder = tempfile.TemporaryDirectory(dir=str(WORK), prefix="case-")
            self.addCleanup(self._cleanup_holder, holder)
            base = Path(holder.name)
            data_dir = base / "data"
            dl_dir = base / "downloads"
            data_dir.mkdir(parents=True, exist_ok=True)
            dl_dir.mkdir(parents=True, exist_ok=True)
        else:
            data_dir = Path(data_dir)
            dl_dir = data_dir / "downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        for k, v in (settings or {}).items():
            store.set(k, v)
        worker = NoopWorker()
        vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        jobs: list[Job] = []

        def factory(parent):
            job = Job(parent)
            jobs.append(job)
            return job

        ctrl = RealStageController(
            data_dir=data_dir, settings_store=store, video_queue=vq, history_bridge=hb,
            job_factory=factory, enable_preview_jobs=True, start_engine=False,
        )
        ctrl.updateParams({"saveDirectory": str(dl_dir)})
        self._queues = getattr(self, "_queues", {})
        self._queues[id(ctrl)] = vq
        return ctrl, vq, jobs, store, data_dir

    @staticmethod
    def _cleanup_holder(holder):
        # Windows may still hold the task lock briefly if a stub task stayed active.
        time.sleep(0.02)
        try:
            holder.cleanup()
        except PermissionError:
            pass

    def close(self, ctrl):
        vq = getattr(self, "_queues", {}).pop(id(ctrl), None)
        try:
            ctrl.shutdown()
        finally:
            if vq is not None and vq.active:
                vq.active.clear()
                try:
                    vq.lock.unlock()
                except Exception:
                    pass
            pump(0.01)

    def finish_single(self, ctrl, jobs, url, frame, *, key="entry", cover=None):
        ctrl.submitMixedText(url)
        pump(0.02)
        job = next((j for j in reversed(jobs) if j.started and j.started[0][0] in {"inspect", "inspect_parts"}),
                   jobs[-1])
        if job.started and job.started[0][0] == "inspect_parts":
            job.completed.emit({"kind": "result", "title": frame.get("title", "单P"),
                                "parts": [{"page": 1, "title": frame.get("title", "单P"),
                                           "url": url, "duration_ms": frame.get("duration_ms", -1)}]})
            pump(0.02)
            job = next(j for j in reversed(jobs) if j.started and j.started[0][0] == "inspect")
        if cover:
            job.metadata_ready.emit({**frame, "cover_key": cover[0]})
            job.completed.emit({"kind": "result", "width": 2, "height": 2, "rgba": pixels(cover[1])})
        else:
            job.metadata_ready.emit(frame)
            job.completed.emit({"kind": "result"})
        pump(0.03)
        return ctrl.selectedEntryKey, job

    def setup_season(self, n=60, *, cover=True):
        ctrl, vq, jobs, store, data_dir = self.make()
        ctrl.submitMixedText(URL_A)
        pump(0.02)
        jobs[0].completed.emit({
            "kind": "result", "title": TITLE_A,
            "parts": [{"page": 1, "title": TITLE_A, "url": URL_A, "duration_ms": DUR_A}],
            "season": season_rows(n),
        })
        pump(0.03)
        inspect = next(j for j in jobs if j.started and j.started[0][0] == "inspect")
        if cover:
            inspect.metadata_ready.emit({**frame_a(), "cover_key": "covA"})
            inspect.completed.emit({"kind": "result", "width": 2, "height": 2, "rgba": pixels((200, 10, 10))})
        else:
            inspect.metadata_ready.emit(frame_a())
            inspect.completed.emit({"kind": "result"})
        pump(0.03)
        return ctrl, vq, jobs, store, ctrl.selectedEntryKey

    def select_only_b(self, ctrl, key):
        ctrl.setSubItemChecked(key, "season:1", False)
        ctrl.setSubItemChecked(key, "season:2", True)
        pump(0.02)

    def finish_check(self, job, frame, *, cover=None):
        if cover:
            job.metadata_ready.emit({**frame, "cover_key": cover[0]})
            job.completed.emit({"kind": "result", "width": 2, "height": 2, "rgba": pixels(cover[1])})
        else:
            job.metadata_ready.emit(frame)
            job.completed.emit({"kind": "result"})
        pump(0.04)

    def row(self, ctrl):
        return ctrl.parsedEntriesModel.activeEntry or {}

    # ------------------------------------------------------------------
    def test_single_selected_b_projects_main_card_and_exact_queue(self):
        ctrl, vq, jobs, store, key = self.setup_season(60)
        try:
            row = self.row(ctrl)
            self.assertEqual(row["title"], TITLE_A)
            self.assertEqual(row["durationMs"], DUR_A)
            self.assertEqual(len(row["subItems"]), 60)
            self.assertEqual(row["focusItemKey"], "season:1")
            self.assertEqual(row["selectedCount"], 1)
            self.select_only_b(ctrl, key)
            row = self.row(ctrl)
            self.assertEqual(row["title"], TITLE_B)
            self.assertEqual(row["durationMs"], DUR_B)
            self.assertEqual(row["focusItemKey"], "season:2")
            self.assertTrue(row["focusSingle"])
            self.assertIn("已勾选 1 / 60 集", row["focusSummary"])
            self.assertEqual(row["workId"], "BV1FocusB002")
            self.assertEqual(row["part"], 1)
            self.assertEqual(row["cid"], CID_B)
            self.assertEqual(row["coverKey"], "covA")  # primary fallback until B is read
            self.assertEqual(row["coverState"], "ready")
            before = len(jobs)
            ctrl.preflightSelected(key)
            pump(0.02)
            new_jobs = [j for j in jobs[before:] if j.started]
            self.assertEqual(len(new_jobs), 1, "only the checked episode B may be read")
            self.assertIn("BV1FocusB002", new_jobs[0].request["url"])
            self.finish_check(new_jobs[0], frame_b(), cover=("covB", (10, 10, 200)))
            row = self.row(ctrl)
            self.assertEqual(row["coverKey"], "covB")
            self.assertEqual(row["coverState"], "ready")
            self.assertIn(480, [q["value"] for q in row["qualities"]])
            self.assertEqual([str(r.get("format_id") or "") for r in row["audioStreams"]],
                             ["30232", ""])
            self.assertEqual(sorted((row["availableTracks"] or {}).keys()), ["manual:en"])
            self.assertIn("480P", row["permissionHint"])
            self.assertIn("仅音频", row["audioStreams"][-1]["label"])
            self.assertTrue(ctrl.updateParams({"qualityHeight": 480}))
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            task, = vq.tasks.values()
            self.assertEqual(task["url"], URL_B)
            self.assertEqual(task["name"], f"第 1 组 · {TITLE_B}")
            self.assertEqual(task["height"], 480)
            # Switching back restores the primary A view and its own evidence.
            ctrl.setSubItemChecked(key, "season:2", False)
            ctrl.setSubItemChecked(key, "season:1", True)
            pump(0.02)
            row = self.row(ctrl)
            self.assertEqual(row["title"], TITLE_A)
            self.assertEqual(row["durationMs"], DUR_A)
            self.assertEqual(row["focusItemKey"], "season:1")
            self.assertEqual(row["workId"], "BV1MainA0001")
            self.assertEqual(row["cid"], CID_A)
            self.assertEqual(row["coverKey"], "covA")
            self.assertIn("30280", [str(r.get("format_id") or "") for r in row["audioStreams"]])
        finally:
            self.close(ctrl)

    def test_multi_selection_focus_and_checked_scope_never_mix(self):
        ctrl, vq, jobs, store, key = self.setup_season(60)
        try:
            self.select_only_b(ctrl, key)
            # Explicitly re-check A: the last explicit check is the focus, the
            # checked scope stays both episodes.
            ctrl.setSubItemChecked(key, "season:1", True)
            pump(0.02)
            row = self.row(ctrl)
            self.assertEqual(row["selectedCount"], 2)
            self.assertEqual(row["focusItemKey"], "season:1")
            self.assertEqual(row["title"], TITLE_A)
            self.assertIn("已勾选 2 / 60 集", row["focusSummary"])
            self.assertEqual([q["value"] for q in row["qualities"]], [-1])
            # Explicitly focus B while A stays checked: the card follows B, the
            # queue scope remains both checked episodes.
            ctrl.setSubItemChecked(key, "season:2", False)
            ctrl.setSubItemChecked(key, "season:2", True)
            pump(0.02)
            row = self.row(ctrl)
            self.assertEqual(row["selectedCount"], 2)
            self.assertEqual(row["focusItemKey"], "season:2")
            self.assertEqual(row["title"], TITLE_B)
            self.assertEqual(row["durationMs"], DUR_B)
            # Reading the focused episode brings B's own tracks to the card.
            ctrl.preflightSelected(key)
            pump(0.02)
            check = next(j for j in jobs if j.started and "BV1FocusB002" in j.request["url"])
            self.finish_check(check, frame_b())
            row = self.row(ctrl)
            self.assertEqual([str(r.get("format_id") or "") for r in row["audioStreams"]],
                             ["30232", ""])
            self.assertEqual(row["selectedCount"], 2)
            self.assertEqual(row["focusItemKey"], "season:2")
            # B's stream is accepted on the focused card but must not be
            # guessed for A: the queue boundary refuses the whole batch.
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio",
                                               "audioFormatId": "30232"}))
            toasts = []
            ctrl.toast.connect(lambda text, level="info": toasts.append(text))
            self.assertFalse(ctrl.enqueueEntry(key))
            self.assertFalse(vq.tasks)
            self.assertTrue(any("不支持该音轨" in text for text in toasts), toasts)
            # A-only stream is refused at the parameter boundary for focus B.
            self.assertFalse(ctrl.updateParams({"audioFormatId": "30280"}))
            # Automatic original audio queues both checked episodes with their
            # own names and URLs (no swapped titles).
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio",
                                               "audioFormatId": ""}))
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            by_url = {t["url"]: t for t in vq.tasks.values()}
            self.assertEqual(set(by_url), {URL_A, URL_B})
            self.assertEqual(by_url[URL_A]["name"], TITLE_A)
            self.assertEqual(by_url[URL_B]["name"], f"第 1 组 · {TITLE_B}")
        finally:
            self.close(ctrl)

    def test_rapid_switch_cancels_stale_check_and_never_mis_sets_episode(self):
        ctrl, vq, jobs, store, key = self.setup_season(60)
        try:
            self.select_only_b(ctrl, key)
            ctrl.preflightSelected(key)
            pump(0.02)
            job_b = next(j for j in jobs if j.started and "BV1FocusB002" in j.request["url"])
            # Before B's reply arrives, switch the checked episode to C.
            ctrl.setSubItemChecked(key, "season:2", False)
            ctrl.setSubItemChecked(key, "season:3", True)
            pump(0.02)
            self.assertTrue(job_b.cancelled)
            ctrl.preflightSelected(key)
            pump(0.02)
            job_c = next(j for j in jobs if j is not job_b and j.started
                         and "BV1ThirdC003" in j.request["url"])
            # Late reply from the cancelled B job must not touch C or B.
            job_b.metadata_ready.emit(frame_b(title="迟到B"))
            job_b.completed.emit({"kind": "result"})
            pump(0.03)
            row = self.row(ctrl)
            items = {s["itemKey"]: s for s in row["subItems"]}
            self.assertEqual(items["season:2"].get("qualityState"), "unknown")
            self.assertEqual(items["season:3"].get("qualityState"), "loading")
            self.assertEqual(row["title"], TITLE_C)
            self.finish_check(job_c, frame_c())
            row = self.row(ctrl)
            items = {s["itemKey"]: s for s in row["subItems"]}
            self.assertEqual(items["season:3"].get("qualityState"), "ready")
            self.assertEqual(items["season:2"].get("qualityState"), "unknown")
            self.assertEqual(row["focusItemKey"], "season:3")
            self.assertEqual(row["title"], TITLE_C)
            self.assertEqual(row["cid"], CID_C)
            # Rapid toggling settles on the last checked item only.
            for i in range(4, 12):
                ctrl.setSubItemChecked(key, "season:3", False)
                ctrl.setSubItemChecked(key, f"season:{i}", True)
                ctrl.setSubItemChecked(key, f"season:{i}", False)
                ctrl.setSubItemChecked(key, "season:3", True)
            pump(0.02)
            row = self.row(ctrl)
            self.assertEqual([s["itemKey"] for s in row["subItems"] if s.get("checked")], ["season:3"])
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            task, = vq.tasks.values()
            self.assertEqual(task["url"], URL_C)
            self.assertIn("BV1ThirdC003", task["url"])
            self.assertNotIn("BV1FocusB002", task["url"])
        finally:
            self.close(ctrl)

    def test_trigger_parse_targets_focused_episode_without_corrupting_primary(self):
        ctrl, vq, jobs, store, key = self.setup_season(60)
        try:
            self.select_only_b(ctrl, key)
            before = len(jobs)
            ctrl.triggerParse(key)
            pump(0.02)
            first = next(j for j in jobs[before:] if j.started)
            self.assertEqual(first.started[0][0], "inspect_parts")
            self.assertIn("BV1FocusB002", first.request["url"])
            self.assertNotIn("BV1MainA0001", first.request["url"])
            first.completed.emit({"kind": "result", "title": TITLE_B,
                                  "parts": [{"page": 1, "title": TITLE_B, "url": URL_B,
                                             "duration_ms": DUR_B}]})
            pump(0.03)
            inspect = next(j for j in reversed(jobs) if j is not first and j.started
                           and j.started[0][0] == "inspect")
            self.assertIn("BV1FocusB002", inspect.request["url"])
            inspect.metadata_ready.emit(frame_b(title="B刷新标题", duration_ms=471000))
            inspect.completed.emit({"kind": "result"})
            pump(0.03)
            row = self.row(ctrl)
            self.assertEqual(row["title"], "B刷新标题")
            self.assertEqual(row["durationMs"], 471000)
            self.assertEqual(row["focusItemKey"], "season:2")
            self.assertEqual(ctrl._primary_media[key]["title"], TITLE_A)
            ctrl.setSubItemChecked(key, "season:2", False)
            ctrl.setSubItemChecked(key, "season:1", True)
            pump(0.02)
            row = self.row(ctrl)
            self.assertEqual(row["title"], TITLE_A)
            self.assertEqual(row["durationMs"], DUR_A)
            self.assertEqual(row["cid"], CID_A)
        finally:
            self.close(ctrl)

    def test_audio_preference_disabled_modes_and_no_sticky_new_link(self):
        ctrl, vq, jobs, store, data_dir = self.make()
        try:
            key, _ = self.finish_single(ctrl, jobs, URL_A, frame_a(), cover=("covA", (200, 10, 10)))
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio",
                                               "audioFormatId": "30280"}))
            self.assertEqual(ctrl.params["outputMode"], "original_audio")
            # A new link must not inherit the temporary audio mode / stream id.
            key2, _ = self.finish_single(ctrl, jobs, URL_NEW, frame_b(
                title="新链接", duration_ms=90000, subtitle_tracks=[]), cover=("covN", (5, 5, 5)))
            self.assertNotEqual(key2, key)
            self.assertEqual(ctrl.params["outputMode"], "video")
            self.assertEqual(ctrl.params["audioFormatId"], "")
            # Disabled modes are rejected with the real reason.
            rejects = []
            ctrl.paramRejected.connect(lambda k, m: rejects.append((k, m)))
            self.assertFalse(ctrl.updateParams({"outputMode": "subtitle"}))
            self.assertEqual(ctrl.params["outputMode"], "video")
            self.assertTrue(any(k == "outputMode" and "字幕" in m for k, m in rejects), rejects)
            # Explicit default preference (audio) applies to the active entry and
            # to a newly pasted link with audio.
            store.set("video_default_output", "audio")
            pump(0.02)
            self.assertEqual(ctrl.params["outputMode"], "audio")
            key3, _ = self.finish_single(ctrl, jobs, URL_S, frame_c(title="带音轨新链接"))
            self.assertEqual(ctrl.params["outputMode"], "audio")
            store.set("video_default_output", "video")
            pump(0.02)
            self.assertEqual(ctrl.params["outputMode"], "video")
            # No-audio resource: audio modes disabled with a real reason.
            key4, _ = self.finish_single(ctrl, jobs, "https://www.bilibili.com/video/BV1Mute00001/?p=1",
                                         frame_a(title="无声", audio_available=False, audio_streams=[],
                                                 heights=[720]))
            modes = {m["key"]: m for m in ctrl.paramOptions["outputModes"]}
            self.assertFalse(modes["audio"]["enabled"])
            self.assertFalse(modes["original_audio"]["enabled"])
            self.assertIn("音轨", modes["audio"]["reason"])
            self.assertFalse(ctrl.updateParams({"outputMode": "audio"}))
            self.assertEqual(ctrl.params["outputMode"], "video")
            self.assertEqual(self.row(ctrl)["audioStreams"], [])
        finally:
            self.close(ctrl)

    def test_pure_audio_and_missing_media_hints(self):
        ctrl, vq, jobs, store, data_dir = self.make()
        try:
            # Audio-only frame: explicit empty tier list + real audio row.
            key, _ = self.finish_single(ctrl, jobs, URL_A, {
                "title": "纯音频播客", "duration_ms": 60000, "heights": [],
                "audio_available": True,
                "audio_streams": [{"format_id": "30280", "codec": "AAC", "container": "M4A",
                                   "kbps": 100, "size_kind": 2, "size_bytes": 1000}],
                "subtitle_tracks": [],
            })
            row = self.row(ctrl)
            modes = {m["key"]: m for m in ctrl.paramOptions["outputModes"]}
            self.assertFalse(row["videoAvailable"])
            self.assertTrue(row["audioOnly"])
            self.assertIn("仅提供音频", row["statusText"])
            self.assertFalse(modes["video"]["enabled"])
            self.assertIn("仅提供音频", modes["video"]["reason"])
            self.assertTrue(modes["audio"]["enabled"])
            self.assertTrue(modes["original_audio"]["enabled"])
            self.assertIn(ctrl.params["outputMode"], {"original_audio", "audio"})
            self.assertFalse(ctrl.updateParams({"outputMode": "video"}))
            self.assertFalse(ctrl.updateParams({"outputMode": "danmaku"}))
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            task, = vq.tasks.values()
            self.assertEqual(task["operation"], "download_original_audio")
        finally:
            self.close(ctrl)
        ctrl, vq, jobs, store, data_dir = self.make()
        try:
            key, _ = self.finish_single(ctrl, jobs, URL_A, {
                "title": "空作品", "duration_ms": 1000, "heights": [],
                "audio_available": False, "audio_streams": [], "subtitle_tracks": [],
            })
            row = self.row(ctrl)
            modes = {m["key"]: m for m in ctrl.paramOptions["outputModes"]}
            self.assertEqual(row["status"], "failed")
            self.assertEqual(row["diagnostic"], "no_formats")
            self.assertIn("没有可用的视频档位", row["statusText"])
            self.assertIn("没有可用音轨", row["statusText"])
            self.assertFalse(row["canEnqueue"])
            self.assertFalse(modes["video"]["enabled"])
            self.assertFalse(modes["audio"]["enabled"])
            self.assertFalse(ctrl.enqueueEntry(key))
        finally:
            self.close(ctrl)

    def test_danmaku_area_honoured_and_multi_scope_rejected(self):
        ctrl, vq, jobs, store, data_dir = self.make()
        try:
            key, _ = self.finish_single(ctrl, jobs, URL_B, frame_b())
            self.assertTrue(ctrl.updateParams({"outputMode": "danmaku", "danmakuArea": 50.0}))
            self.assertEqual(ctrl.params["danmakuArea"], 50)
            self.assertFalse(ctrl.updateParams({"danmakuArea": 33}))
            self.assertFalse(ctrl.updateParams({"danmakuArea": 50.5}))
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            task, = vq.tasks.values()
            self.assertEqual(task["operation"], "download_danmaku")
            self.assertEqual(task["area"], 50)
            self.assertIn("BV1FocusB002", task["url"])
        finally:
            self.close(ctrl)
        ctrl, vq, jobs, store, key = self.setup_season(60)
        try:
            self.select_only_b(ctrl, key)
            ctrl.setSubItemChecked(key, "season:1", True)
            pump(0.02)
            rejects = []
            ctrl.paramRejected.connect(lambda k, m: rejects.append((k, m)))
            self.assertFalse(ctrl.updateParams({"outputMode": "danmaku"}))
            self.assertEqual(ctrl.params["outputMode"], "video")
            self.assertTrue(any(k == "outputMode" and "只勾选" in m for k, m in rejects), rejects)
            # Single focused B is the danmaku target.
            ctrl.setSubItemChecked(key, "season:1", False)
            pump(0.02)
            self.assertTrue(ctrl.updateParams({"outputMode": "danmaku", "danmakuArea": 50}))
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            task, = vq.tasks.values()
            self.assertEqual(task["url"], URL_B)
            self.assertEqual(task["operation"], "download_danmaku")
            self.assertEqual(task["area"], 50)
        finally:
            self.close(ctrl)

    def test_focused_episode_pending_and_failed_hints(self):
        ctrl, vq, jobs, store, key = self.setup_season(4)
        try:
            ctrl.setSubItemChecked(key, "season:1", False)
            ctrl.setSubItemChecked(key, "season:2", True)
            ctrl.setSubItemChecked(key, "season:3", True)
            ctrl.setSubItemChecked(key, "season:3", False)
            pump(0.02)
            row = self.row(ctrl)
            self.assertEqual(row["focusItemKey"], "season:2")
            self.assertTrue(row["focusPending"])
            self.assertIn("读取", row["focusHint"])
            modes = {m["key"]: m for m in ctrl.paramOptions["outputModes"]}
            self.assertFalse(modes["subtitle"]["enabled"])
            self.assertTrue(modes["danmaku"]["enabled"])
            self.assertTrue(modes["clip"]["enabled"])
            self.assertTrue(ctrl.updateParams({"outputMode": "danmaku", "danmakuArea": 25}))
            self.assertTrue(ctrl.enqueueEntry(key), vq.error)
            task, = vq.tasks.values()
            self.assertEqual((task["url"], task["operation"], task["area"]),
                             (URL_B, "download_danmaku", 25))
            # A failed check keeps the item checked but refuses enqueue with a hint.
            ctrl2, vq2, jobs2, store2, key2 = self.setup_season(4)
            try:
                ctrl2.setSubItemChecked(key2, "season:1", False)
                ctrl2.setSubItemChecked(key2, "season:2", True)
                pump(0.02)
                ctrl2.preflightSelected(key2)
                pump(0.02)
                check = next(j for j in jobs2 if j.started and "BV1FocusB002" in j.request["url"])
                check.metadata_ready.emit({"kind": "error", "diagnostic": "network", "text": "timeout"})
                check.completed.emit({"kind": "error", "diagnostic": "network", "text": "timeout"})
                pump(0.03)
                row2 = self.row(ctrl2)
                self.assertTrue(row2["focusFailed"])
                self.assertIn("失败", row2["focusHint"])
                self.assertEqual([s["itemKey"] for s in row2["subItems"] if s.get("checked")], ["season:2"])
                toasts = []
                ctrl2.toast.connect(lambda text, level="info": toasts.append(text))
                self.assertFalse(ctrl2.enqueueEntry(key2))
                self.assertFalse(vq2.tasks)
                self.assertTrue(any("读取失败" in t for t in toasts), toasts)
            finally:
                self.close(ctrl2)
        finally:
            self.close(ctrl)

    def test_preflight_cover_sync_and_save_cover_targets_focus(self):
        ctrl, vq, jobs, store, key = self.setup_season(60)
        try:
            self.select_only_b(ctrl, key)
            self.assertEqual(self.row(ctrl)["coverState"], "ready")
            ctrl.preflightSelected(key)
            pump(0.02)
            check = next(j for j in jobs if j.started and "BV1FocusB002" in j.request["url"])
            self.finish_check(check, frame_b(), cover=("covB", (10, 10, 200)))
            row = self.row(ctrl)
            self.assertEqual(row["coverKey"], "covB")
            self.assertEqual(row["coverState"], "ready")
            self.assertEqual(row["focusItemKey"], "season:2")
            ctrl.saveCurrentCover(key)
            pump(0.02)
            task, = vq.tasks.values()
            self.assertEqual(task["operation"], "download_cover")
            self.assertEqual(task["url"], URL_B)
            self.assertNotIn("BV1MainA0001", task["url"])
            self.assertEqual(task["name"], TITLE_B + " · 封面")
            self.assertEqual([s["itemKey"] for s in self.row(ctrl)["subItems"] if s.get("checked")],
                             ["season:2"])
        finally:
            self.close(ctrl)

    def test_option_memory_across_restart_and_temporary_audio_reset(self):
        chosen = {"outputMode": "original_audio", "namingTemplate": "{author} - {title}",
                  "videoCodec": "h264", "policy": "compatible", "withCover": True,
                  "withSubtitle": True, "withDanmaku": True, "embedSubtitle": True,
                  "danmakuArea": 50}
        ctrl, vq, jobs, store, data_dir = self.make()
        try:
            self.finish_single(ctrl, jobs, URL_A, frame_a())
            for key, value in chosen.items():
                self.assertTrue(ctrl.updateParams({key: value}), key)
            self.assertEqual({k: ctrl.params.get(k) for k in chosen}, chosen)
        finally:
            self.close(ctrl)
        ctrl2, vq2, jobs2, store2, _ = self.make(data_dir=data_dir)
        try:
            self.assertEqual({k: ctrl2.params.get(k) for k in chosen}, chosen)
            # Saved output mode is shown on restart, but a newly pasted link
            # still resets temporary audio mode to the explicit preference.
            self.finish_single(ctrl2, jobs2, URL_NEW, frame_b(title="重启新链接"))
            self.assertEqual(ctrl2.params["outputMode"], "video")
            self.assertEqual(ctrl2.params["audioFormatId"], "")
            self.assertEqual(ctrl2.params["namingTemplate"], "{author} - {title}")
        finally:
            self.close(ctrl2)

    def test_attachment_and_config_interfaces(self):
        try:
            from link_downloader.next_ui import media_parity
        except ImportError as error:
            self.skipTest(f"media_parity interface is new in this batch: {error}")

        self.assertTrue(set(media_parity.CONFIG_PARAM_KEYS) >= {
            "outputMode", "namingTemplate", "videoCodec", "policy", "withCover",
            "withSubtitle", "withDanmaku", "embedSubtitle", "danmakuArea"})
        tracks = {"manual:en": {"language": "en", "kind": "manual"}}
        params = {"withCover": True, "withSubtitle": True, "withDanmaku": True,
                  "embedSubtitle": True, "danmakuArea": 50, "subtitleTrack": "manual:en"}
        req = media_parity.build_attachment_request(
            params, single=True, tracks=tracks, bili_video=True, audio_ready=True)
        self.assertEqual(req["attachments"]["download_cover"], True)
        self.assertEqual(req["attachments"]["download_subtitle"]["language"], "en")
        self.assertEqual(req["attachments"]["download_danmaku"], True)
        self.assertTrue(req["embed"])
        self.assertEqual(req["area"], 50)
        with self.assertRaises(ValueError):
            media_parity.build_attachment_request(params, single=False, tracks=tracks, bili_video=True)
        with self.assertRaises(ValueError):
            media_parity.build_attachment_request(
                {**params, "subtitleTrack": ""}, single=True, tracks=tracks, bili_video=True)
        caps = media_parity.attachment_capabilities(single=True, tracks={}, bili_video=True,
                                                    cover_ready=True, audio_ready=True)
        self.assertTrue(caps["cover"]["enabled"])
        self.assertFalse(caps["subtitle"]["enabled"])
        self.assertIn("字幕", caps["subtitle"]["reason"])
        self.assertTrue(caps["danmaku"]["enabled"])
        # Controller exposes the same availability table for the UI boundary.
        ctrl, vq, jobs, store, data_dir = self.make()
        try:
            self.finish_single(ctrl, jobs, URL_A, frame_a(), cover=("covA", (200, 10, 10)))
            att = ctrl.paramOptions.get("attachments") or {}
            self.assertTrue(att.get("cover", {}).get("enabled"))
            self.assertTrue(att.get("subtitle", {}).get("enabled"))
            self.assertTrue(att.get("danmaku", {}).get("enabled"))
            self.assertTrue(att.get("area", {}).get("enabled"))
        finally:
            self.close(ctrl)
        ctrl, vq, jobs, store, key = self.setup_season(4)
        try:
            self.select_only_b(ctrl, key)
            ctrl.setSubItemChecked(key, "season:1", True)
            pump(0.02)
            att = ctrl.paramOptions.get("attachments") or {}
            self.assertFalse(att.get("subtitle", {}).get("enabled"))
            self.assertFalse(att.get("danmaku", {}).get("enabled"))
            self.assertIn("只勾选一集", att.get("danmaku", {}).get("reason", ""))
        finally:
            self.close(ctrl)


if __name__ == "__main__":
    unittest.main(verbosity=2)
