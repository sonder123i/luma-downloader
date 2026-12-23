"""B1 follow-up acceptance tests: session-end/exit safety (no false cancel, bounded,
recoverable) and L-06 first-run guide / L-07 about, version, notice & optional
retribution entry.

Everything runs isolated and offscreen under ``.tmp/parity127/B1-followup``.
Real shutdown/logoff/lock, real tray icons, Win32 hotkeys, real AppData/Downloads
and external links are never touched; Qt session ending is simulated by calling
the handler / emitting ``aboutToQuit`` only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLLOW = ROOT / ".tmp" / "parity127" / "B1-followup"
GROUP_WORK = FOLLOW / "work" / "tests"
for _sub in ("tmp", "home", "appdata", "localappdata", "xdg_config", "xdg_cache"):
    (GROUP_WORK / _sub).mkdir(parents=True, exist_ok=True)
os.environ.update({
    "TEMP": str(GROUP_WORK / "tmp"), "TMP": str(GROUP_WORK / "tmp"),
    "HOME": str(GROUP_WORK / "home"), "USERPROFILE": str(GROUP_WORK / "home"),
    "APPDATA": str(GROUP_WORK / "appdata"), "LOCALAPPDATA": str(GROUP_WORK / "localappdata"),
    "XDG_CONFIG_HOME": str(GROUP_WORK / "xdg_config"),
    "XDG_CACHE_HOME": str(GROUP_WORK / "xdg_cache"),
    "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_CONTROLS_STYLE": "Basic",
    "QML_DISABLE_DISK_CACHE": "1", "QT_DISABLE_SHADER_CACHE": "1",
    "PYTHONDONTWRITEBYTECODE": "1", "NO_PROXY": "127.0.0.1,localhost",
})
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unittest  # noqa: E402

from PySide6.QtCore import QObject, QPointF, QStandardPaths, QTimer, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QStandardPaths.setTestModeEnabled(True)

from link_downloader import brand  # noqa: E402
from link_downloader import hotkey as hotkey_module  # noqa: E402
from link_downloader.about_dialog import COMPONENTS, NOTICE  # noqa: E402
from link_downloader.next_ui.app import QML_MAIN_PATH, create_production_engine  # noqa: E402
from link_downloader.next_ui.desktop_parity import DesktopController, SingleInstanceGuard  # noqa: E402
from link_downloader.onboarding import STEPS  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

SAMPLE = FOLLOW / "work" / "sample.png"
SAMPLE.parent.mkdir(parents=True, exist_ok=True)
if not SAMPLE.is_file():
    SAMPLE.write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
        b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x01\x01\x01\x00\x18\xdd\x8d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
_APP = None


def app():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication(["parity127-b1-followup"])
    return _APP


def pump(seconds: float = 0.05) -> None:
    a = app()
    end = time.time() + seconds
    while time.time() < end:
        a.processEvents()
        time.sleep(0.004)


def wait_until(pred, timeout: float = 8.0) -> bool:
    a = app()
    end = time.time() + timeout
    while time.time() < end:
        a.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    a.processEvents()
    return bool(pred())


def walk(item):
    yield item
    try:
        children = item.childItems()
    except Exception:
        children = []
    for child in children:
        yield from walk(child)


class SlowJob(QObject):
    """Controllable slow local download job (no network, no subprocess)."""

    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None, *, ticks: int = 10, interval_ms: int = 70, name: str = "slow.mp4",
                 cancel_delay_ms: int = 0, hang_cancel: bool = False, late_result_ms: int = 0,
                 sync_cancel: bool = False, ignore_cancel: bool = False):
        super().__init__(parent)
        self.active = False
        self.ticks_target = ticks
        self.interval_ms = interval_ms
        self.file_name = name
        self.cancel_delay_ms = cancel_delay_ms
        self.hang_cancel = hang_cancel
        self.late_result_ms = late_result_ms
        self.sync_cancel = sync_cancel
        self.ignore_cancel = ignore_cancel
        self.cancel_called = 0
        self.started = 0
        self.rate_word = None
        self.video_connections = 1
        self.web_connections = 1
        self.web_limit_kib = 0
        self.transport = ""
        self.stage_binding = None
        self.before_publish = None
        self.dash_ready = False
        self._timer = None
        self._dir = None
        self.tick_count = 0
        self._pending = []

    def start_video(self, url, *, directory, height, task_id, **kwargs):
        self.started += 1
        self.active = True
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)
        self.tick_count = 0
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
        self._timer.start(self.interval_ms)

    def _tick(self):
        if not self.active:
            return
        self.tick_count += 1
        self.progress.emit("正在下载…", min(95, self.tick_count * (95 // max(1, self.ticks_target)) + 5))
        if self.tick_count >= self.ticks_target:
            self._timer.stop()
            self.active = False
            target = self._dir / self.file_name
            shutil.copyfile(SAMPLE, target)
            self.completed.emit({"kind": "result", "path": str(target)})

    def cancel(self):
        self.cancel_called += 1
        if self.ignore_cancel:
            return
        if self.hang_cancel:
            if self._timer is not None:
                self._timer.stop()
            return
        if self.late_result_ms:
            # Worker ignores the cancel request for a while, then still reports
            # a real result (completion race with a bounded exit window).
            if self._timer is not None:
                self._timer.stop()
            QTimer.singleShot(self.late_result_ms, self, self._emit_result)
            return
        if self._timer is not None:
            self._timer.stop()
        if self.sync_cancel:
            self.active = False
            self.completed.emit({"kind": "cancelled"})
            return

        def emit():
            self.active = False
            self.completed.emit({"kind": "cancelled"})
        QTimer.singleShot(self.cancel_delay_ms, self, emit)

    def _emit_result(self):
        self.active = False
        target = self._dir / self.file_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SAMPLE, target)
        self.completed.emit({"kind": "result", "path": str(target)})


class FakeTray(QObject):
    showRequested = Signal()
    settingsRequested = Signal()
    quitRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.shown = False
        self.notifications: list[tuple[str, str]] = []

    def show(self):
        self.shown = True

    def hide(self):
        self.shown = False

    def visible(self):
        return self.shown

    def set_tooltip(self, text):
        pass

    def notify(self, title, body, *, timeout=6000):
        if not self.shown:
            return False
        self.notifications.append((title, body))
        return True


class FakeHotkey(QObject):
    activated = Signal()

    def __init__(self, sequence: str = "", parent=None):
        super().__init__(parent)
        self.sequence = sequence
        self.registered = False
        self.error = ""

    def register(self, sequence=None):
        if sequence is not None:
            self.sequence = sequence
        self.registered = True
        return True

    def unregister(self):
        self.registered = False


def make_run(name: str) -> Path:
    base = GROUP_WORK / "runs" / name
    if base.exists():
        shutil.rmtree(base)
    (base / "data").mkdir(parents=True)
    (base / "downloads").mkdir(parents=True)
    return base


def seeded_store(run: Path, **values) -> SettingsStore:
    store = SettingsStore(run / "data" / "settings.json")
    store.set("default_download_dir", str(run / "downloads"))
    store.set("video_download_dir", str(run / "downloads"))
    for key, value in values.items():
        store.set(key, value)
    return store


class Harness:
    """Real offscreen workbench with injectable desktop doubles."""

    def __init__(self, run: Path, *, tray_available: bool = False, settings: SettingsStore | None = None,
                 job: SlowJob | None = None, video_queue: VideoQueue | None = None,
                 quit_fn=None, exit_wait_ms: int = 2000, quit_wait_ms: int = 5000,
                 onboarding_enabled: bool = False, onboarding_fresh: bool = True,
                 reward_loader=None, hotkey_supported: bool = False):
        self.run = run
        self.data = run / "data"
        self.downloads = run / "downloads"
        app()
        self.store = settings or seeded_store(run)
        self.tray = FakeTray()
        self.tray_mode = tray_available
        self.job = job or SlowJob(ticks=10, name="slow.mp4")
        self.queue = video_queue or VideoQueue(self.data, worker=self.job, web_worker=self.job)
        self.quit_calls = 0
        self._quit_fn = quit_fn
        options = {
            "tray_factory": (lambda: self.tray) if tray_available else None,
            "tray_available": lambda: self.tray_mode,
            "hotkey_supported": lambda: hotkey_supported,
            "quit_fn": self._quit if quit_fn is None else quit_fn,
            "exit_wait_ms": int(exit_wait_ms),
            "quit_wait_ms": int(quit_wait_ms),
            "onboarding_enabled": bool(onboarding_enabled),
            "onboarding_fresh": bool(onboarding_fresh),
        }
        if reward_loader is not None:
            options["reward_loader"] = reward_loader
        self.engine, self.ctrl, self.win, self.provider, self.warnings = create_production_engine(
            data_dir=self.data, start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=940, height=620, hide_offscreen_window=True,
            video_queue=self.queue, settings_store=self.store, desktop_options=options,
        )
        self.desktop: DesktopController = self.engine._luma_desktop
        pump(0.08)

    def _quit(self, *args):
        self.quit_calls += 1

    def enqueue(self, name: str = "slow task") -> dict:
        return self.queue.enqueue(
            url="https://www.bilibili.com/video/BV1Slow000001", name=name,
            directory=str(self.downloads), height=None)

    def items(self) -> dict:
        return {i.objectName(): i for i in walk(self.win.contentItem()) if i.objectName()}

    def close(self):
        try:
            self.desktop.ensure_shutdown()
        finally:
            try:
                self.win.close()
            finally:
                self.engine.deleteLater()
                pump(0.05)


def own_warnings(warnings: list[str]) -> list[str]:
    """Warnings from this module's components only.

    Sibling groups may be editing other QML files concurrently (e.g. the pan
    page); only warnings mentioning our desktop files or non-PanOpticalAxis
    files count for this suite.
    """
    return [w for w in warnings if "PanOpticalAxis.qml" not in w and "PanLibrary.qml" not in w]


def disk_tasks(run: Path) -> dict[str, dict]:
    path = run / "data" / "video-tasks.json"
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8")).get("tasks", [])
    return {str(r.get("id")): r for r in rows}


class Base(unittest.TestCase):
    def harness(self, name: str, **kwargs) -> Harness:
        h = Harness(make_run(name), **kwargs)
        self.addCleanup(h.close)
        return h


class TestExitSafety(Base):
    """aboutToQuit / session end: running tasks become paused and recoverable."""

    def test_hooks_connected_and_abouttoquit_pauses_running_task(self):
        h = self.harness("exit_about", tray_available=True, job=SlowJob(ticks=80, interval_ms=30))
        self.assertTrue(h.desktop.exitHooked)
        self.assertTrue(h.desktop.sessionHooked)
        task = h.enqueue("about to quit")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "running")
        # Production wiring: aboutToQuit -> ensure_shutdown (no window close involved).
        h.desktop.ensure_shutdown()
        pump(0.1)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(h.job.cancel_called, 1)
        self.assertEqual(h.queue.active, {})
        self.assertTrue(h.queue.closing)
        self.assertFalse(h.queue.lock.isLocked(), "lock must be released so a new process can open the queue")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        self.assertEqual(h.quit_calls, 0)
        self.assertEqual(own_warnings(h.warnings), [])

    def test_session_end_handler_pauses_running_and_keeps_queued(self):
        h = self.harness("exit_session", job=SlowJob(ticks=80, interval_ms=30))
        t1 = h.enqueue("running one")
        t2 = h.enqueue("queued two")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        # Simulated Qt session end: call the same slot commitDataRequest invokes.
        h.desktop.sessionEnd()
        pump(0.1)
        self.assertEqual(h.queue.tasks[t1["id"]]["status"], "paused")
        self.assertEqual(h.queue.tasks[t2["id"]]["status"], "queued", "queued tasks must not be cancelled")
        self.assertEqual(disk_tasks(h.run)[t1["id"]]["status"], "paused")
        self.assertEqual(disk_tasks(h.run)[t2["id"]]["status"], "queued")
        self.assertEqual(h.desktop.exitStats["reason"], "session")
        self.assertFalse(h.desktop.exitStats["timed_out"])
        self.assertEqual(h.quit_calls, 0, "session end must not call the quit callback again")
        self.assertFalse(h.queue.lock.isLocked())

    def test_duplicate_signals_are_idempotent(self):
        h = self.harness("exit_duplicate", job=SlowJob(ticks=80, interval_ms=30))
        task = h.enqueue("dup")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        changed: list[dict] = []
        h.queue.changed.connect(lambda t: changed.append(dict(t)))
        h.desktop.sessionEnd()
        h.desktop.sessionEnd()
        h.desktop.ensure_shutdown()
        h.desktop._on_about_to_quit()
        h.desktop.requestQuit()
        h.desktop.confirmPrompt()
        pump(0.1)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(h.desktop.ctrlShutdownCalls, 1, "controller shutdown must run once")
        self.assertEqual(h.desktop.shutdownAttempts, 1)
        self.assertEqual(h.job.cancel_called, 1, "worker cancel must be requested once")
        self.assertEqual(h.quit_calls, 0)
        paused_events = [t for t in changed if t.get("id") == task["id"] and t.get("status") == "paused"]
        self.assertEqual(len(paused_events), 1)
        self.assertEqual(len(h.desktop.exitLog), 1)

    def test_late_cancel_reply_after_window_is_ignored_and_not_republished(self):
        # Worker answers 700 ms after cancel; the exit window is bounded to 120 ms.
        h = self.harness("exit_late", job=SlowJob(ticks=80, interval_ms=30, cancel_delay_ms=700),
                         exit_wait_ms=120)
        task = h.enqueue("late cancel")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        started = time.monotonic()
        h.desktop.ensure_shutdown()
        elapsed_ms = (time.monotonic() - started) * 1000
        self.assertLess(elapsed_ms, 700, "exit must not wait for the slow worker reply")
        self.assertGreaterEqual(elapsed_ms, 100)
        stats = h.desktop.exitStats
        self.assertTrue(stats["timed_out"])
        self.assertEqual(stats["forced"], [{"id": task["id"], "to": "paused"}])
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(h.queue.active, {})
        self.assertFalse(h.queue.lock.isLocked())
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        # The late worker reply arrives now; it must not flip the task or republish.
        time.sleep(0.75)
        pump(0.1)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        self.assertTrue(h.desktop.lateOutcomes, "late outcome should be recorded for diagnostics")
        self.assertEqual(h.desktop.lateOutcomes[-1]["outcome"], "cancelled")
        self.assertFalse(h.desktop.lateOutcomes[-1]["hadFile"])

    def test_late_real_result_does_not_replace_forced_paused_or_duplicate_publish(self):
        h = self.harness("exit_late_result", job=SlowJob(ticks=80, interval_ms=30, late_result_ms=500),
                         exit_wait_ms=100)
        task = h.enqueue("late result")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.desktop.ensure_shutdown()
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        time.sleep(0.6)
        pump(0.1)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertNotIn("filePath", h.queue.tasks[task["id"]])
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        # Late result reported "result" but was ignored; state is not completed/published twice.
        self.assertTrue(h.desktop.lateOutcomes)
        self.assertEqual(h.desktop.lateOutcomes[-1]["outcome"], "result")
        self.assertTrue(h.desktop.lateOutcomes[-1]["hadFile"])
        self.assertEqual(disk_tasks(h.run)[task["id"]].get("status"), "paused")
        self.assertEqual([i for i, r in disk_tasks(h.run).items() if r.get("status") == "completed"], [])

    def test_unresponsive_worker_exit_is_bounded(self):
        h = self.harness("exit_hang", job=SlowJob(ticks=80, interval_ms=30, hang_cancel=True),
                         exit_wait_ms=150)
        task = h.enqueue("hang")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        started = time.monotonic()
        h.desktop.ensure_shutdown()
        elapsed_ms = (time.monotonic() - started) * 1000
        self.assertLess(elapsed_ms, 1500, "system exit must not block on a stuck worker")
        self.assertTrue(h.desktop.exitStats["timed_out"])
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        self.assertFalse(h.queue.lock.isLocked())
        self.assertEqual(h.queue.active, {})

    def test_user_cancel_is_never_resurrected_as_paused(self):
        h = self.harness("exit_user_cancel", job=SlowJob(ticks=80, interval_ms=30, cancel_delay_ms=500),
                         exit_wait_ms=100)
        task = h.enqueue("user cancelled")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        # User explicitly cancels first: status becomes cancelling.
        h.ctrl.cancelTask(f"video:{task['id']}")
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "cancelling")
        h.desktop.ensure_shutdown()
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "cancelled")
        # Forced as cancelled (the user's explicit cancel), never as paused.
        self.assertEqual(h.desktop.exitStats["forced"], [{"id": task["id"], "to": "cancelled"}])
        time.sleep(0.55)
        pump(0.1)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "cancelled")

    def test_user_cancel_replied_before_exit_stays_cancelled(self):
        h = self.harness("exit_user_cancel_fast", job=SlowJob(ticks=80, interval_ms=30, cancel_delay_ms=0))
        task = h.enqueue("cancel soon")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.ctrl.cancelTask(f"video:{task['id']}")
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "cancelled", 2.0))
        h.desktop.ensure_shutdown()
        pump(0.05)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "cancelled")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "cancelled")

    def test_completion_race_before_exit_is_completed_not_paused(self):
        h = self.harness("exit_complete_race", job=SlowJob(ticks=3, interval_ms=100))
        task = h.enqueue("finishes quickly")
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 3.0))
        h.desktop.ensure_shutdown()
        pump(0.05)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "completed")
        self.assertTrue((h.downloads / "slow.mp4").is_file())
        self.assertEqual(h.desktop.exitStats["forced"], [])
        self.assertEqual(h.desktop.notification_count, 1)

    def test_save_failure_during_forced_persist_is_reported_and_bounded(self):
        h = self.harness("exit_save_fail", job=SlowJob(ticks=80, interval_ms=30, hang_cancel=True),
                         exit_wait_ms=80)
        task = h.enqueue("disk fails")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        original_commit = h.queue.commit_task
        attempts = {"n": 0}

        def failing_commit(task_dict):
            attempts["n"] += 1
            return False

        h.queue.commit_task = failing_commit
        started = time.monotonic()
        h.desktop.ensure_shutdown()
        elapsed = (time.monotonic() - started) * 1000
        self.assertLess(elapsed, 1500)
        self.assertTrue(h.desktop.exitStats["save_failed"])
        self.assertTrue(attempts["n"] >= 1)
        self.assertEqual(h.queue.active, {})
        self.assertFalse(h.queue.lock.isLocked())
        self.assertNotIn(task["id"], [f["id"] for f in h.desktop.exitStats["forced"]])
        h.queue.commit_task = original_commit

    def test_exit_waits_for_synchronous_cancel_and_completes_quickly(self):
        h = self.harness("exit_sync", job=SlowJob(ticks=80, interval_ms=30, sync_cancel=True),
                         exit_wait_ms=1500)
        task = h.enqueue("sync cancel")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        started = time.monotonic()
        h.desktop.ensure_shutdown()
        elapsed = (time.monotonic() - started) * 1000
        self.assertLess(elapsed, 800)
        self.assertFalse(h.desktop.exitStats["timed_out"])
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        self.assertEqual(h.desktop.exitStats["forced"], [])

    def test_explicit_quit_path_still_bounded_and_persists(self):
        h = self.harness("exit_quit", tray_available=True, job=SlowJob(ticks=80, interval_ms=30),
                         quit_wait_ms=500)
        task = h.enqueue("explicit quit")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.tray.quitRequested.emit()
        pump(0.05)
        self.assertTrue(h.desktop.promptVisible)
        h.desktop.confirmPrompt()
        self.assertEqual(h.quit_calls, 1)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertEqual(disk_tasks(h.run)[task["id"]]["status"], "paused")
        self.assertFalse(h.queue.lock.isLocked())
        self.assertEqual(own_warnings(h.warnings), [])

    def test_new_process_reads_back_paused_and_retry_finishes(self):
        run = make_run("exit_readback")
        h1 = Harness(run, job=SlowJob(ticks=80, interval_ms=30))
        task = h1.enqueue("restart me")
        self.assertTrue(wait_until(lambda: h1.queue.active, 3.0))
        h1.desktop.sessionEnd()
        self.assertEqual(h1.queue.tasks[task["id"]]["status"], "paused")
        tid = task["id"]
        h1.close()
        # Real second process reads the data dir and retries; proves no stale lock
        # and that a paused task completes exactly once into a real product.
        script = FOLLOW / "probes" / "readback_child.py"
        env = dict(os.environ)
        env.update({"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
                    "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_CONTROLS_STYLE": "Basic"})
        proc = subprocess.run([sys.executable, "-B", str(script), str(run), tid],
                              capture_output=True, text=True, env=env, timeout=40)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(data["writable"], data)
        self.assertEqual(data["loaded"][tid], "paused")
        self.assertEqual(data["after"][tid]["status"], "completed", data)
        self.assertTrue(data["product"], data)
        self.assertEqual(data["disk"][tid]["status"], "completed", data)

    def test_hard_interrupt_leaves_on_disk_running_and_new_process_recovers(self):
        # Hard kill (process killed, no graceful hook): disk still says running.
        kill_run = GROUP_WORK / "runs" / "exit_hard_kill"
        if kill_run.exists():
            shutil.rmtree(kill_run)
        (kill_run / "data").mkdir(parents=True)
        (kill_run / "downloads").mkdir(parents=True)
        script = FOLLOW / "probes" / "kill_child.py"
        env = dict(os.environ)
        env.update({"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
                    "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_CONTROLS_STYLE": "Basic"})
        proc = subprocess.Popen([sys.executable, "-B", str(script), str(kill_run)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        line = proc.stdout.readline()
        self.assertTrue(line.strip(), proc.stderr.read() if proc.stderr else "")
        tid = json.loads(line.strip())["id"]
        self.assertTrue(wait_until(lambda: (kill_run / "data" / "video-tasks.json").is_file(), 3.0))
        proc.kill()
        proc.wait(timeout=10)
        self.assertEqual(disk_tasks(kill_run)[tid]["status"], "running")
        # New process recovers it as paused (existing VideoQueue.load rule) and retries to a product.
        rb = subprocess.run([sys.executable, "-B", str(script), str(kill_run), "--readback", tid],
                            capture_output=True, text=True, env=env, timeout=40)
        self.assertEqual(rb.returncode, 0, rb.stdout + rb.stderr)
        data = json.loads(rb.stdout.strip().splitlines()[-1])
        self.assertTrue(data["writable"], data)
        self.assertEqual(data["loaded"][tid], "paused")
        self.assertEqual(data["after"][tid]["status"], "completed", data)
        self.assertTrue(data["product"])


class TestOnboarding(Base):
    """L-06: first-run guide once for a new profile, shared classic flag."""

    def test_new_profile_shows_three_classic_steps_and_start_writes_flag(self):
        run = make_run("onboard_new")
        h = Harness(run, onboarding_enabled=True, onboarding_fresh=True)
        self.addCleanup(h.close)
        self.assertTrue(h.desktop.onboardingVisible)
        self.assertEqual(h.store.get("first_run_done"), False, "flag written only when the guide closes")
        steps = h.desktop.onboardingSteps
        self.assertEqual(len(steps), 3)
        self.assertEqual([(s["glyph"], s["title"], s["detail"]) for s in steps],
                         [(g, t, d) for g, t, d in STEPS])
        self.assertIn("欢迎使用", h.desktop.welcomeTitle)
        items = h.items()
        self.assertTrue(items["desktopOnboarding"].isVisible())
        self.assertTrue(items["desktopOnboardingStart"].isVisible())
        self.assertTrue(items["desktopOnboardingSkip"].isVisible())
        self.assertEqual(len([i for i in walk(h.win.contentItem())
                              if i.objectName() == "desktopOnboardingStepTitle"]), 3)
        # QML click on 开始使用 closes and persists the shared classic flag.
        btn = items["desktopOnboardingStart"]
        pt = btn.mapToScene(QPointF(btn.width() / 2, btn.height() / 2))
        QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.1)
        self.assertFalse(h.desktop.onboardingVisible)
        self.assertFalse(h.items()["desktopOnboarding"].isVisible())
        self.assertEqual(h.store.get("first_run_done"), True)
        saved = json.loads((run / "data" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["first_run_done"], True)
        # Classic entry reads the same file/key and stays quiet.
        self.assertTrue(SettingsStore(run / "data" / "settings.json").get("first_run_done"))
        self.assertEqual(own_warnings(h.warnings), [])

    def test_second_launch_and_existing_flag_do_not_show(self):
        run = make_run("onboard_second")
        h1 = Harness(run, onboarding_enabled=True, onboarding_fresh=True)
        self.addCleanup(h1.close)
        self.assertTrue(h1.desktop.onboardingVisible)
        h1.desktop.skipOnboarding()
        self.assertFalse(h1.desktop.onboardingVisible)
        self.assertTrue(SettingsStore(run / "data" / "settings.json").get("first_run_done"))
        h1.close()
        # Fresh process-equivalent: new store says first_run_done=true -> hidden.
        h2 = Harness(run, onboarding_enabled=True, onboarding_fresh=False)
        self.addCleanup(h2.close)
        self.assertFalse(h2.desktop.onboardingVisible)
        self.assertFalse(h2.items()["desktopOnboarding"].isVisible())

    def test_existing_profile_without_flag_is_not_interrupted_or_rewritten(self):
        run = make_run("onboard_existing")
        store = seeded_store(run, theme="dark", minimize_to_tray=False)  # first_run_done stays false
        before = (run / "data" / "settings.json").read_text(encoding="utf-8")
        h = Harness(run, settings=store, onboarding_enabled=True, onboarding_fresh=False)
        self.addCleanup(h.close)
        self.assertFalse(h.desktop.onboardingVisible, "existing users must not be interrupted")
        self.assertEqual(store.get("first_run_done"), False)
        after = json.loads((run / "data" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(after.get("first_run_done", False), False)
        self.assertEqual(after["theme"], "dark")
        self.assertEqual(after["minimize_to_tray"], False)
        self.assertFalse(h.items()["desktopOnboarding"].isVisible())

    def test_onboarding_disabled_in_tool_mode_and_default_harness(self):
        run = make_run("onboard_tool")
        h = Harness(run, onboarding_enabled=False, onboarding_fresh=True)
        self.addCleanup(h.close)
        self.assertFalse(h.desktop.onboardingVisible)
        self.assertFalse(h.store.get("first_run_done"))
        # app.py options: tool modes disable onboarding; interactive modes only enable
        # for a profile without settings.json.
        from link_downloader.next_ui import app as next_app
        opts_tool = next_app._desktop_options_for(run, True, app())
        self.assertFalse(opts_tool["onboarding_enabled"])
        opts_new = next_app._desktop_options_for(run, False, app())
        self.assertTrue(opts_new["onboarding_enabled"])
        self.assertTrue(opts_new["onboarding_fresh"])
        (run / "settings.json").write_text("{}", encoding="utf-8")
        opts_existing = next_app._desktop_options_for(run, False, app())
        self.assertFalse(opts_existing["onboarding_fresh"])
        self.assertEqual(opts_tool["tray_available"](), False)

    def test_tool_mode_cli_does_not_show_guide_or_write_flag(self):
        run = make_run("onboard_cli_tool")
        env = dict(os.environ)
        env.update({"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"})
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "link_downloader", "--next-ui", "--no-engine",
             "--data-dir", str(run / "data"), "--quit-after-ms", "350"],
            capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        settings = run / "data" / "settings.json"
        if settings.is_file():
            saved = json.loads(settings.read_text(encoding="utf-8"))
            self.assertFalse(saved.get("first_run_done", False))
        # The tool mode did not consume the first-run guide for a later interactive launch.
        self.assertFalse((run / "data" / "workbench.instance.lock").exists())

    def test_hide_next_checkbox_and_esc_does_not_skip_guide(self):
        h = self.harness("onboard_checkbox", onboarding_enabled=True, onboarding_fresh=True)
        self.assertTrue(h.desktop.onboardingVisible)
        items = h.items()
        box = items["desktopOnboardingHideNext"]
        pt = box.mapToScene(QPointF(box.width() / 2, box.height() / 2))
        QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.08)
        self.assertTrue(h.desktop.onboardingHideNext)
        # Esc is swallowed while the guide is up: it must not dismiss without writing the flag.
        QTest.keyClick(h.win, Qt.Key_Escape)
        pump(0.08)
        self.assertTrue(h.desktop.onboardingVisible)
        # Closing the window dismisses the guide (classic modal behaviour) and writes the flag.
        h.win.close()
        pump(0.08)
        self.assertFalse(h.desktop.onboardingVisible)
        self.assertEqual(h.store.get("first_run_done"), True)

    def test_onboarding_persist_failure_is_reported_and_retried_next_launch(self):
        run = make_run("onboard_save_fail")
        h = Harness(run, onboarding_enabled=True, onboarding_fresh=True)
        self.addCleanup(h.close)
        original_save = h.store.save
        state = {"fail": True}

        def flaky():
            if state["fail"]:
                h.store.error = "无法保存设置：磁盘只读"
                return False
            return original_save()

        h.store.save = flaky
        h.desktop.dismissOnboarding()
        self.assertFalse(h.desktop.onboardingVisible)
        self.assertEqual(h.store.get("first_run_done"), False, "failed save must roll back")
        self.assertIn("无法保存", h.desktop.settingsError)
        # The app keeps working; guide will show again because the flag was not persisted.
        task = h.enqueue("after onboarding save failure")
        self.assertTrue(wait_until(lambda: h.queue.active or h.queue.tasks[task["id"]]["status"] in {"queued", "running", "completed"}, 2.0))
        state["fail"] = False
        h.close()
        h2 = Harness(run, onboarding_enabled=True, onboarding_fresh=True)
        self.addCleanup(h2.close)
        self.assertTrue(h2.desktop.onboardingVisible)

    def test_onboarding_while_task_running_exit_records_flag(self):
        run = make_run("onboard_exit")
        h = Harness(run, onboarding_enabled=True, onboarding_fresh=True, job=SlowJob(ticks=80, interval_ms=30))
        task = h.enqueue("guide open during exit")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.desktop.ensure_shutdown()
        self.assertEqual(h.store.get("first_run_done"), True)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "paused")
        self.assertTrue(disk_tasks(run)[task["id"]]["status"] == "paused")


class TestAboutAndReward(Base):
    """L-07: about/version/third-party notice entry and opt-in local reward entry."""

    def _open_about(self, h: Harness):
        h.ctrl.openSettings()
        pump(0.12)
        return h.items()

    def test_about_entry_in_header_and_settings_shows_version_components_notice(self):
        h = self.harness("about_open", tray_available=True)
        items = h.items()
        self.assertTrue(items["desktopAboutButton"].isVisible())
        btn = items["desktopAboutButton"]
        pt = btn.mapToScene(QPointF(btn.width() / 2, btn.height() / 2))
        QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.12)
        self.assertTrue(h.desktop.aboutOpen)
        items = h.items()
        self.assertTrue(items["desktopAboutPanel"].isVisible())
        self.assertIn("关于与第三方声明", items["desktopAboutTitle"].property("text"))
        version = items["desktopAboutVersion"].property("text")
        self.assertIn(f"版本 {brand.VERSION} · {brand.RELEASE_LABEL}", version)
        self.assertEqual(items["desktopAboutTagline"].property("text"), brand.TAGLINE)
        names = [i.property("text") for i in walk(h.win.contentItem())
                 if i.objectName() == "desktopAboutComponent"]
        self.assertEqual(len(names), len(COMPONENTS))
        for (name, lic, purpose), shown in zip(COMPONENTS, names):
            self.assertEqual(shown, f"{name} · {lic} · {purpose}")
        self.assertEqual(items["desktopAboutNotice"].property("text"), NOTICE)
        # Close via the panel button.
        close = items["desktopAboutClose"]
        pt = close.mapToScene(QPointF(close.width() / 2, close.height() / 2))
        QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.1)
        self.assertFalse(h.desktop.aboutOpen)
        self.assertFalse(h.items()["desktopAboutPanel"].isVisible())
        self.assertEqual(own_warnings(h.warnings), [])

    def test_settings_about_button_and_escape_close(self):
        h = self.harness("about_settings")
        items = self._open_about(h)
        flick = items["settingsScroll"]
        chip = items["desktopOpenAbout"]
        fh = float(flick.property("height"))
        fch = float(flick.property("contentHeight"))
        top = flick.mapToScene(QPointF(0, 0)).y()
        pt = chip.mapToScene(QPointF(chip.width() / 2, chip.height() / 2))
        if pt.y() < top + 24 or pt.y() > top + fh - 24:
            cy = float(flick.property("contentY")) + (pt.y() - (top + fh / 2))
            flick.setProperty("contentY", max(0.0, min(fch - fh, cy)))
            pump(0.1)
            pt = chip.mapToScene(QPointF(chip.width() / 2, chip.height() / 2))
        QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.12)
        self.assertTrue(h.desktop.aboutOpen)
        self.assertTrue(h.items()["desktopAboutPanel"].isVisible())
        # Esc closes the about panel (root focus).
        root = next(i for i in walk(h.win.contentItem()) if i.objectName() == "" and i.hasActiveFocus())
        h.win.requestActivate()
        pump(0.05)
        QTest.keyClick(h.win, Qt.Key_Escape)
        pump(0.12)
        self.assertFalse(h.desktop.aboutOpen)

    def test_about_does_not_touch_running_task_or_queue(self):
        h = self.harness("about_running", tray_available=True, job=SlowJob(ticks=8, interval_ms=60))
        task = h.enqueue("keep going")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.desktop.showAbout()
        pump(0.05)
        self.assertTrue(h.desktop.aboutOpen)
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 4.0))
        self.assertTrue((h.downloads / "slow.mp4").is_file())
        self.assertTrue(h.desktop.aboutOpen)
        h.desktop.closeAbout()
        self.assertEqual(h.job.cancel_called, 0)
        self.assertEqual(h.quit_calls, 0)

    def test_reward_entry_hidden_without_image_and_never_opens_external(self):
        called = {"n": 0}

        def loader():
            called["n"] += 1
            return None

        h = self.harness("reward_none", reward_loader=loader)
        self.assertFalse(h.desktop.rewardCredentialPresent)
        h.desktop.showAbout()
        pump(0.12)
        items = h.items()
        self.assertFalse(items["desktopRewardEntry"].isVisible())
        self.assertFalse(h.desktop.rewardVisible)
        h.desktop.showReward()
        pump(0.05)
        self.assertFalse(h.desktop.rewardVisible, "no valid image -> no reward panel")
        self.assertFalse(h.items()["desktopRewardPanel"].isVisible())
        self.assertEqual(called["n"], 1, "local image checked lazily once; nothing downloaded")

    def test_reward_entry_opt_in_click_opens_local_image_only(self):
        pixmap = QPixmap(120, 120)
        pixmap.fill(QColor("#123456"))
        calls = {"loader": 0}

        def loader():
            calls["loader"] += 1
            return pixmap

        h = self.harness("reward_local", reward_loader=loader)
        # Not opened automatically at startup or when about is merely opened.
        self.assertFalse(h.desktop.rewardVisible)
        self.assertTrue(h.desktop.rewardCredentialPresent)
        h.desktop.showAbout()
        pump(0.12)
        items = h.items()
        entry = items["desktopRewardEntry"]
        self.assertTrue(entry.isVisible())
        self.assertFalse(h.desktop.rewardVisible)
        self.assertFalse(h.items()["desktopRewardPanel"].isVisible())
        pt = entry.mapToScene(QPointF(entry.width() / 2, entry.height() / 2))
        QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.15)
        self.assertTrue(h.desktop.rewardVisible)
        self.assertTrue(h.items()["desktopRewardPanel"].isVisible())
        # The bundled image is served locally by the Qt image provider (no URL/file in QML).
        image = next(i for i in walk(h.win.contentItem())
                     if i.objectName() == "desktopRewardPanel")
        self.assertTrue(h.desktop.reward_pixmap() is not None)
        from link_downloader.next_ui.desktop_parity import RewardImageProvider
        provider = RewardImageProvider(h.desktop)
        served = provider.requestPixmap("reward", None, None)
        self.assertFalse(served.isNull())
        self.assertEqual((served.width(), served.height()), (120, 120))
        self.assertEqual(calls["loader"], 1, "image loaded once, lazily")
        # Close the reward panel; about stays open; no browser/external call happened.
        h.desktop.closeReward()
        pump(0.05)
        self.assertFalse(h.desktop.rewardVisible)
        self.assertTrue(h.desktop.aboutOpen)
        self.assertEqual(h.quit_calls, 0)

    def test_escape_closes_reward_then_about(self):
        pixmap = QPixmap(100, 100)
        pixmap.fill(QColor("#abcdef"))
        h = self.harness("reward_esc", reward_loader=lambda: pixmap)
        h.desktop.showAbout()
        h.desktop.showReward()
        pump(0.1)
        self.assertTrue(h.desktop.rewardVisible)
        QTest.keyClick(h.win, Qt.Key_Escape)
        pump(0.1)
        self.assertFalse(h.desktop.rewardVisible)
        self.assertTrue(h.desktop.aboutOpen)
        QTest.keyClick(h.win, Qt.Key_Escape)
        pump(0.1)
        self.assertFalse(h.desktop.aboutOpen)

    def test_no_desktop_context_hides_new_panels_without_warnings(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from link_downloader.brand import configure_brand
        from link_downloader.next_ui.controller import RealStageController
        from link_downloader.next_ui.image_provider import StageImageProvider
        run = make_run("followup_no_desktop")
        configure_brand(app())
        store = seeded_store(run)
        job = SlowJob(ticks=3)
        queue = VideoQueue(run / "data", worker=job, web_worker=job)
        provider = StageImageProvider()
        ctrl = RealStageController(data_dir=run / "data", settings_store=store, video_queue=queue,
                                   image_provider=provider, enable_preview_jobs=False,
                                   start_engine=False, forced_render_tier="safe")
        engine = QQmlApplicationEngine()
        warnings = []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        engine.addImageProvider("stage", provider)
        engine.rootContext().setContextProperty("stage", ctrl)
        engine.load(QUrl.fromLocalFile(str(QML_MAIN_PATH)))
        try:
            self.assertTrue(engine.rootObjects())
            self.assertEqual(warnings, [])
            obj = engine.rootObjects()[0]
            pump(0.1)
            items = {i.objectName(): i for i in walk(obj.contentItem()) if i.objectName()}
            for name in ("desktopAboutPanel", "desktopOnboarding", "desktopPrompt"):
                self.assertFalse(items[name].isVisible(), name)
            self.assertFalse(items["desktopAboutButton"].isVisible())
            self.assertEqual(warnings, [])
        finally:
            ctrl.shutdown()
            obj = engine.rootObjects()[0] if engine.rootObjects() else None
            if obj is not None:
                obj.close()
            engine.deleteLater()
            pump(0.05)


if __name__ == "__main__":
    unittest.main(verbosity=2)
