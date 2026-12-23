"""Isolated offline regressions for review items A5, A2 and D3.

Uses synthetic metadata frames and a synthetic pan engine only; no real
account, network, media or user data is touched.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parents[1]
import sys

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tests import pan_detect_sim  # test-only: real engine detect echo shape
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue

MEGA_A = "https://mega.nz/folder/revd3aaa"
MEGA_B = "https://mega.nz/folder/revd3bbb"
QUARK_A = "https://pan.quark.cn/s/reviewd3quark"


class _NoopWorker(QObject):
    def start(self, task, on_progress, on_done):
        pass

    def cancel(self):
        pass


class _StubEngine(QObject):
    ready = Signal()
    stopped = Signal(str)
    engine_event = Signal(str, object)

    def __init__(self, rpc=None):
        super().__init__()
        self.online = True
        self.closing = False
        self.calls: list[tuple[str, dict]] = []
        self._rpc = rpc

    def start(self):
        self.online = True
        self.ready.emit()

    def shutdown(self):
        self.online = False

    def cancel(self, request_id):
        pass

    def request(self, method, params=None, callback=None):
        p = dict(params or {})
        self.calls.append((method, p))
        if self._rpc is not None:
            if callback is not None:
                return self._rpc(method, p, callback)
            return len(self.calls)
        if callback is not None:
            callback({}, "")
        return len(self.calls)


class _StubJob(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started: list[tuple[str, str]] = []
        self.cancelled = False

    def start(self, op: str, url: str, *, preview: bool = False) -> None:
        self.started.append((op, url))

    def cancel(self) -> None:
        self.cancelled = True


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _tmp(self):
        holder = tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp" / "review-controller"))
        self.addCleanup(holder.cleanup)
        return Path(holder.name)

    def _controller(self, tmp: Path, rpc=None, job_factory=None):
        data_dir = tmp / "appdata"
        dl_dir = tmp / "downloads"
        data_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        worker = _NoopWorker()
        vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        eng = _StubEngine(rpc)
        ctrl = RealStageController(
            data_dir=data_dir,
            settings_store=store,
            video_queue=vq,
            history_bridge=hb,
            pan_engine_obj=eng,
            job_factory=job_factory,
            enable_preview_jobs=job_factory is not None,
            start_engine=False,
        )
        return ctrl, eng, vq, hb


class TestA5AudioSelection(_Base):
    def _two_entries(self):
        jobs: list[_StubJob] = []

        def make_job(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]

        tmp = self._tmp()
        ctrl, eng, vq, hb = self._controller(tmp, job_factory=make_job)
        ctrl.submitMixedText(
            "https://www.bilibili.com/video/BV1EHmZzcEP6\n"
            "https://www.bilibili.com/video/BV1xx411c7mD"
        )
        keys = [e["entryKey"] for e in ctrl.parsedEntriesModel.all_entries()]
        self.assertEqual(len(keys), 2)
        for job in list(jobs):
            url = job.started[0][1]
            if "BV1EHmZzcEP6" in url:
                job.completed.emit({"kind": "result", "title": "A", "heights": [1080],
                                    "parts": [{"page": 1, "title": "P1",
                                               "url": "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"}]})
            else:
                job.completed.emit({"kind": "result", "title": "B", "heights": [1080],
                                    "parts": [{"page": 1, "title": "P1",
                                               "url": "https://www.bilibili.com/video/BV1xx411c7mD?p=1"}]})
        inspects = [j for j in jobs if j.started and j.started[0][0] == "inspect"]
        by_key = {job: job.started[0][1] for job in inspects}
        ctrl.activateEntry(keys[0])
        for job, url in by_key.items():
            if "BV1EHmZzcEP6" in url:
                job.metadata_ready.emit({
                    "title": "A", "heights": [1080], "audio_available": True,
                    "audio_streams": [
                        {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                         "size_kind": 2, "size_bytes": 1258291},
                        {"format_id": "30216", "codec": "AAC", "container": "M4A", "kbps": 56,
                         "size_kind": 2, "size_bytes": 693248},
                    ],
                })
            else:
                job.metadata_ready.emit({
                    "title": "B", "heights": [1080], "audio_available": True,
                    "audio_streams": [
                        {"format_id": "30232", "codec": "AAC", "container": "M4A", "kbps": 132,
                         "size_kind": 2, "size_bytes": 1600000},
                    ],
                })
        return ctrl, vq, keys

    def test_switching_entry_clears_stale_audio_and_blocks_invalid_id(self) -> None:
        ctrl, vq, keys = self._two_entries()
        try:
            ctrl.activateEntry(keys[0])
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30216"}))
            self.assertEqual(ctrl.params["audioFormatId"], "30216")

            # Switching to another entry must not keep A's audio stream.
            ctrl.activateEntry(keys[1])
            self.assertEqual(ctrl.params["audioFormatId"], "")
            self.assertNotEqual(ctrl.params["audioFormatId"], "30216")

            # A stream id that is not offered by the active entry is refused.
            rejected: list[tuple[str, str]] = []
            ctrl.paramRejected.connect(lambda k, m: rejected.append((k, m)))
            self.assertFalse(ctrl.updateParams({"audioFormatId": "30216"}))
            self.assertEqual(ctrl.params["audioFormatId"], "")
            self.assertTrue(any(k == "audioFormatId" for k, _m in rejected))
            # B's own stream is accepted.
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30232"}))
            self.assertEqual(ctrl.params["audioFormatId"], "30232")
        finally:
            ctrl.shutdown()

    def test_refresh_of_same_entry_keeps_still_valid_selection(self) -> None:
        ctrl, vq, keys = self._two_entries()
        try:
            ctrl.activateEntry(keys[0])
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30216"}))
            # Same entry refreshed with the same streams: the choice survives.
            ctrl._on_preview_metadata(keys[0], {
                "title": "A", "heights": [1080], "audio_available": True,
                "audio_streams": [
                    {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                     "size_kind": 2, "size_bytes": 1258291},
                    {"format_id": "30216", "codec": "AAC", "container": "M4A", "kbps": 56,
                     "size_kind": 2, "size_bytes": 693248},
                ],
            })
            self.assertEqual(ctrl.params["audioFormatId"], "30216")
            self.assertEqual(ctrl.params["outputMode"], "original_audio")

            # Same entry refreshed without that stream: the stale id is dropped
            # before it can be submitted.
            ctrl._on_preview_metadata(keys[0], {
                "title": "A", "heights": [1080], "audio_available": True,
                "audio_streams": [
                    {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                     "size_kind": 2, "size_bytes": 1258291},
                ],
            })
            self.assertEqual(ctrl.params["audioFormatId"], "")

            # Refreshed without audio at all: stream id and audio mode reset.
            ctrl._on_preview_metadata(keys[0], {
                "title": "A", "heights": [1080], "audio_available": False,
                "audio_streams": [],
            })
            self.assertEqual(ctrl.params["audioFormatId"], "")
            self.assertEqual(ctrl.params["outputMode"], "video")
        finally:
            ctrl.shutdown()


class TestA2EpisodeAudio(_Base):
    def _parts_controller(self, frames):
        """Create a controller with a two-part Bilibili entry and per-part checks."""
        jobs: list[_StubJob] = []

        def make_job(parent):
            jobs.append(_StubJob(parent))
            return jobs[-1]

        tmp = self._tmp()
        ctrl, eng, vq, hb = self._controller(tmp, job_factory=make_job)
        ctrl.submitMixedText("https://www.bilibili.com/video/BV1EHmZzcEP6?p=1")
        jobs[0].completed.emit({"kind": "result", "title": "两P", "parts": [
            {"page": 1, "title": "P1", "url": "https://www.bilibili.com/video/BV1EHmZzcEP6?p=1"},
            {"page": 2, "title": "P2", "url": "https://www.bilibili.com/video/BV1EHmZzcEP6?p=2"},
        ]})
        ek = ctrl.selectedEntryKey
        row = ctrl.parsedEntriesModel.get_entry(ek)
        self.assertEqual(row["mode"], "parts")
        self.assertEqual(len(row["subItems"]), 2)
        inspect = next(j for j in jobs if j.started and j.started[0][0] == "inspect")
        inspect.metadata_ready.emit(frames.get("current") or {
            "title": "两P", "heights": [1080], "audio_available": True,
            "audio_streams": [
                {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                 "size_kind": 2, "size_bytes": 1258291},
                {"format_id": "30216", "codec": "AAC", "container": "M4A", "kbps": 56,
                 "size_kind": 2, "size_bytes": 693248},
            ],
        })
        return ctrl, vq, jobs, ek

    def _check_frames(self, jobs, mapping):
        # Each queued preflight check is an "inspect" job with force_single.
        checked = [j for j in jobs if j.started and j.started[0][0] == "inspect" and j is not jobs[-1]]
        pending = [j for j in jobs if j.started and j.started[0][0] == "inspect"]
        return pending

    def test_episode_with_stream_passes_only_its_own_audio_id(self) -> None:
        ctrl, vq, jobs, ek = self._parts_controller({})
        try:
            ctrl.activateEntry(ek)
            # Select the non-current episode too and read per-episode options.
            ctrl.setAllSubItemsChecked(ek, True)
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30216"}))
            ctrl.preflightSelected(ek)
            check_jobs = [j for j in jobs if j.started and j.started[0][0] == "inspect" and j.started[0][1].endswith("p=2")]
            self.assertEqual(len(check_jobs), 1, [(j.started) for j in jobs])
            # P2 offers the same two streams, including the chosen 30216.
            check_jobs[0].metadata_ready.emit({
                "title": "P2", "heights": [1080, 720],
                "audio_available": True,
                "audio_streams": [
                    {"format_id": "30280", "codec": "AAC", "container": "M4A", "kbps": 100,
                     "size_kind": 2, "size_bytes": 1258291},
                    {"format_id": "30216", "codec": "AAC", "container": "M4A", "kbps": 56,
                     "size_kind": 2, "size_bytes": 693248},
                ],
            })
            self.assertTrue(ctrl.enqueueEntry(ek), vq.error)
            tasks = list(vq.tasks.values())
            self.assertEqual(len(tasks), 2, tasks)
            by_name = {t["name"]: t for t in tasks}
            for name in ("P1", "P2"):
                task = by_name[name]
                self.assertEqual(task["operation"], "download_original_audio")
                self.assertEqual(task.get("audio_format_id"), "30216")
        finally:
            ctrl.shutdown()

    def test_episode_without_chosen_stream_is_not_blindly_given_it(self) -> None:
        ctrl, vq, jobs, ek = self._parts_controller({})
        try:
            ctrl.activateEntry(ek)
            ctrl.setAllSubItemsChecked(ek, True)
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30216"}))
            ctrl.preflightSelected(ek)
            check_jobs = [j for j in jobs if j.started and j.started[0][0] == "inspect" and j.started[0][1].endswith("p=2")]
            self.assertEqual(len(check_jobs), 1, [(j.started) for j in jobs])
            # P2 has a different stream set: the first episode's id must not be applied to it.
            check_jobs[0].metadata_ready.emit({
                "title": "P2", "heights": [1080],
                "audio_available": True,
                "audio_streams": [
                    {"format_id": "30232", "codec": "AAC", "container": "M4A", "kbps": 132,
                     "size_kind": 2, "size_bytes": 1600000},
                ],
            })
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            result = ctrl.enqueueEntry(ek)
            tasks = list(vq.tasks.values())
            self.assertFalse(result)
            self.assertEqual(tasks, [], "no episode may be submitted with a guessed audio id")
            self.assertTrue(any("音轨" in text and "不支持" in text for text, _l in toasts), toasts)
            # Choosing a stream that the current episode does not offer is
            # refused at the parameter boundary; nothing is submitted.
            self.assertFalse(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30232"}))
            self.assertEqual(ctrl.params["audioFormatId"], "30216")
            self.assertFalse(ctrl.enqueueEntry(ek))
            self.assertEqual(list(vq.tasks.values()), [])
        finally:
            ctrl.shutdown()

    def test_episode_without_audio_is_refused_with_explicit_message(self) -> None:
        ctrl, vq, jobs, ek = self._parts_controller({})
        try:
            ctrl.activateEntry(ek)
            ctrl.setAllSubItemsChecked(ek, True)
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30216"}))
            ctrl.preflightSelected(ek)
            check_jobs = [j for j in jobs if j.started and j.started[0][0] == "inspect" and j.started[0][1].endswith("p=2")]
            self.assertEqual(len(check_jobs), 1)
            check_jobs[0].metadata_ready.emit({
                "title": "P2", "heights": [1080], "audio_available": False, "audio_streams": [],
            })
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            self.assertFalse(ctrl.enqueueEntry(ek))
            tasks = list(vq.tasks.values())
            # Nothing is submitted with a guessed stream id; the user is told
            # which episodes do not support the chosen audio stream.
            self.assertEqual(tasks, [])
            self.assertTrue(any("音轨" in text and "不支持" in text for text, _l in toasts), toasts)
            # Dropping the audio-less episode lets the remaining one pass its own id.
            ctrl.setSubItemChecked(ek, "parts:2", False)
            self.assertTrue(ctrl.enqueueEntry(ek), vq.error)
            tasks = list(vq.tasks.values())
            self.assertEqual([t["name"] for t in tasks], ["P1"])
            self.assertEqual(tasks[0].get("audio_format_id"), "30216")
        finally:
            ctrl.shutdown()

    def test_unknown_episode_audio_is_not_submitted_with_guessed_id(self) -> None:
        ctrl, vq, jobs, ek = self._parts_controller({})
        try:
            ctrl.activateEntry(ek)
            ctrl.setAllSubItemsChecked(ek, True)
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30216"}))
            # Do not run preflight: P2's audio streams are unknown.
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            result = ctrl.enqueueEntry(ek)
            tasks = list(vq.tasks.values())
            self.assertEqual(result, False)
            self.assertEqual(tasks, [])
            self.assertTrue(any("读取" in text and ("音轨" in text or "画质" in text) for text, _l in toasts), toasts)
        finally:
            ctrl.shutdown()

    def test_automatic_audio_policy_is_preserved_for_all_episodes(self) -> None:
        ctrl, vq, jobs, ek = self._parts_controller({})
        try:
            ctrl.activateEntry(ek)
            ctrl.setAllSubItemsChecked(ek, True)
            # Automatic original audio: no explicit stream id is sent for any episode.
            self.assertTrue(ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": ""}))
            self.assertTrue(ctrl.enqueueEntry(ek), vq.error)
            tasks = list(vq.tasks.values())
            self.assertEqual(len(tasks), 2)
            for task in tasks:
                self.assertEqual(task["operation"], "download_original_audio")
                self.assertNotIn("audio_format_id", task)
        finally:
            ctrl.shutdown()


class TestD3LogoutIsolation(_Base):
    def _rpc(self, pending_adds: list, opened: list, logouts: list):
        files = {
            MEGA_A: [{"id": "q0", "name": "q0.bin", "isDir": False, "size": 10},
                     {"id": "q1", "name": "q1.bin", "isDir": False, "size": 10}],
            MEGA_B: [{"id": "b0", "name": "b0.bin", "isDir": False, "size": 10}],
            QUARK_A: [{"id": "k0", "name": "k0.bin", "isDir": False, "size": 10}],
        }
        sessions = {MEGA_A: "sid-mega-a", MEGA_B: "sid-mega-b", QUARK_A: "sid-quark-a"}

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                url = str(params["link"]["url"])
                opened.append((url, cb))
                return len(opened)
            if method == "addShareTasks":
                pending_adds.append((dict(params), cb))
                return 100 + len(pending_adds)
            if method == "listDir":
                cb([{"id": "f9", "name": "late.bin", "isDir": False, "size": 1}], "")
                return 50
            if method == "logout":
                logouts.append((dict(params), cb))
                return 90
            cb({}, "")
            return 1
        return rpc, files, sessions

    def test_logout_invalidates_only_that_platforms_share(self) -> None:
        pending_adds: list = []
        opened: list = []
        logouts: list = []
        rpc, files, sessions = self._rpc(pending_adds, opened, logouts)
        tmp = self._tmp()
        ctrl, eng, vq, hb = self._controller(tmp, rpc=rpc)
        toasts: list[tuple[str, str]] = []
        ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
        try:
            def open_(url, sid):
                ctrl.panLoadShare("mega" if "mega" in url else "quark", url, "", False)
                _u, cb = opened.pop(0)
                cb({"sessionId": sid, "title": "S", "entries": files[url]}, "")
                ctrl.panSelectAllVisible(True)

            # Quark share (other platform) stays untouched.
            ctrl._accounts_map["quark"] = dict(provider="quark", loggedIn=True, expired=False)
            ctrl.panAccountsChanged.emit()
            open_(QUARK_A, sessions[QUARK_A])
            # MEGA share with a pending add batch and a pending directory read.
            open_(MEGA_A, sessions[MEGA_A])
            ctrl.panDownloadSelected()
            self.assertEqual(len(pending_adds), 1)
            add_params, add_cb = pending_adds[0]
            # Start a directory navigation (not answered yet) on MEGA.
            ctrl._load_pan_entries("mega", "S", [{"index": 0, "id": "", "name": "根"},
                                                  {"index": 1, "id": "d1", "name": "子"}], files[MEGA_A])

            # Logout of the MEGA platform through the account center.
            ctrl._accounts._remove_drive("mega")
            logout_params, logout_cb = logouts[-1]
            self.assertEqual(logout_params, {"provider": "mega"})
            logout_cb(None, "")
            # Old MEGA session must be closed and its share invalidated.
            closes = [p for m, p in eng.calls if m == "closeShare"]
            self.assertIn({"sessionId": sessions[MEGA_A]}, closes)
            # The pending add batch now resolves late: it must be ignored, not
            # lock rows or continue the queue; the MEGA share is no longer effective.
            add_cb({"added": [{"id": "t0", "name": "q0.bin"}], "errors": []}, "")
            self.assertEqual(ctrl._private_pan_session, "")
            self.assertEqual(ctrl.panBrowserModel._all_rows, [])
            self.assertNotIn("mega", ctrl.panSignedInProviders)
            self.assertFalse(any("q0" in text for text, _l in toasts))

            # A late openShare reply for the invalidated MEGA share is ignored.
            ctrl.panLoadShare("mega", MEGA_B, "", False)
            late_mega_cb = opened.pop(0)[1]
            # Logout happened before this open; it is a new request and is valid.
            late_mega_cb({"sessionId": sessions[MEGA_B], "title": "B", "entries": files[MEGA_B]}, "")
            self.assertEqual(ctrl._private_pan_session, sessions[MEGA_B])

            # Other platform (quark) session and selection are intact.
            ctrl.panLoadShare("quark", QUARK_A, "", False)
            quark_cb = opened.pop(0)[1]
            quark_cb({"sessionId": sessions[QUARK_A], "title": "Q", "entries": files[QUARK_A]}, "")
            self.assertEqual(ctrl._private_pan_session, sessions[QUARK_A])
            self.assertIn("quark", ctrl.panSignedInProviders)
        finally:
            ctrl.shutdown()

    def test_late_directory_reply_after_logout_does_not_bind(self) -> None:
        logouts: list = []
        opened: list = []
        listed: list = []
        files = {MEGA_A: [{"id": "d1", "name": "子", "isDir": True}]}

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                opened.append(cb)
                return len(opened)
            if method == "listDir":
                listed.append((dict(params), cb))
                return 60 + len(listed)
            if method == "logout":
                logouts.append((dict(params), cb))
                return 90
            cb({}, "")
            return 1

        tmp = self._tmp()
        ctrl, eng, vq, hb = self._controller(tmp, rpc=rpc)
        try:
            ctrl.panLoadShare("mega", MEGA_A, "", False)
            opened.pop(0)({"sessionId": "sid-mega-a", "title": "S", "entries": files[MEGA_A]}, "")
            ctrl.panActivateRow("entry:d1")
            self.assertEqual(len(listed), 1)
            dir_params, dir_cb = listed[0]
            ctrl._accounts._remove_drive("mega")
            logout_params, logout_cb = logouts[-1]
            logout_cb(None, "")
            # Late directory reply from the old session must not bind to a new share.
            dir_cb([{"id": "late", "name": "late.bin", "isDir": False, "size": 1}], "")
            self.assertEqual(ctrl._private_pan_session, "")
            self.assertEqual(ctrl.panBrowserModel._all_rows, [])
            # The old session was closed at the engine.
            self.assertIn({"sessionId": "sid-mega-a"}, [p for m, p in eng.calls if m == "closeShare"])
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
