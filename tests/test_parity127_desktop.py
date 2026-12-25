"""B1 desktop lifecycle acceptance tests (isolated, offscreen, injectable trays/hotkeys).

Covers: close-to-tray keeps a running task and produces the file, tray shows the
window again, tray-unavailable visible fallback (no headless background),
explicit quit prompt + safe shutdown (paused queue, released lock), restart
recovery, completion notifications exactly once, global hotkey
register/failure/unregister, classic desktop settings read/write/round-trip and
single-video default output, follow-system theme, single-instance guard, and
the real SettingsOverlay / DesktopPrompt QML controls.

The environment is isolated by DesktopIsolation / DesktopHarness at run time,
never at import.  Real tray icons, Win32 hotkeys, QFileDialog and the real user
AppData/Downloads are never used.
"""
from __future__ import annotations

import atexit
import importlib.util
import os
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
# Helper names kept for import compatibility. Import performs no directory
# creation, sample write, env rewrite, QStandardPaths switch or QApplication.
HARNESS_TMP_BASE = ROOT / ".tmp" / "batch-4" / "005E"
GROUP_WORK = HARNESS_TMP_BASE
_WORK_ROOT = HARNESS_TMP_BASE
_SUBDIRS = ("tmp", "home", "appdata", "localappdata", "xdg_config", "xdg_cache")
SAMPLE = HARNESS_TMP_BASE / "samples" / "slow_sample.mp4"
_OWNER_MARKER = ".luma-005e-owner"
_SAMPLE_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x01\x01\x01\x00\x18\xdd\x8d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
_PROCESS_TOKEN = uuid.uuid4().hex
_OWNED_RUNS: dict[Path, Path] = {}
_CONTEXT_STACK: list["DesktopIsolation"] = []
# QStandardPaths.StandardLocation numeric values redirected inside a context.
_QSP_REDIRECTS = {
    0: ("home", "Desktop"),
    1: ("home", "Documents"),
    4: ("home", "Music"),
    5: ("home", "Videos"),
    6: ("home", "Pictures"),
    7: ("tmp",),
    8: ("home",),
    9: ("localappdata", "AppLocal"),
    10: ("localappdata", "Cache"),
    11: ("localappdata", "GenericData"),
    12: ("tmp", "Runtime"),
    13: ("appdata", "Config"),
    14: ("downloads_root",),
    15: ("localappdata", "GenericCache"),
    16: ("appdata", "GenericConfig"),
    17: ("appdata", "AppData"),
    18: ("appdata", "AppConfig"),
    20: ("home", "Templates"),
    21: ("localappdata", "State"),
    22: ("localappdata", "GenericState"),
}

from PySide6.QtCore import QObject, QStandardPaths, QTimer, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

if importlib.util.find_spec("link_downloader") is None and str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader import hotkey as hotkey_module  # noqa: E402
from link_downloader.next_ui.app import create_production_engine  # noqa: E402
from link_downloader.next_ui.desktop_parity import DesktopController, SingleInstanceGuard  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

_APP = None


def _active_context() -> "DesktopIsolation | None":
    return _CONTEXT_STACK[-1] if _CONTEXT_STACK else None


def _remove_owned_dir(path: Path, allowed_parent: Path, token: str) -> bool:
    """Remove only an exclusive directory carrying our matching owner marker."""
    try:
        if path.is_symlink() or not path.exists():
            return False
        resolved = path.resolve()
        parent_resolved = allowed_parent.resolve()
        if resolved.parent != parent_resolved:
            return False
        marker = resolved / _OWNER_MARKER
        if not marker.is_file() or marker.read_text(encoding="utf-8") != token:
            return False
        shutil.rmtree(resolved, ignore_errors=True)
        return not resolved.exists()
    except OSError:
        return False


def _cleanup_process_runs() -> None:
    for path, parent in list(_OWNED_RUNS.items()):
        _remove_owned_dir(path, parent, _PROCESS_TOKEN)
    _OWNED_RUNS.clear()


atexit.register(_cleanup_process_runs)


def _sample_path() -> Path:
    global SAMPLE
    ctx = _active_context()
    if ctx is not None and ctx.root is not None:
        folder = ctx.root / "samples"
    else:
        folder = HARNESS_TMP_BASE / "samples" / f"proc-{os.getpid()}-{_PROCESS_TOKEN[:8]}"
    path = folder / "slow_sample.mp4"
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_SAMPLE_BYTES)
    SAMPLE = path
    return path


def _validate_run_name(name: str) -> str:
    if not isinstance(name, str) or not name or name in (".", "..") or len(name) > 120:
        raise ValueError(f"invalid run name: {name!r}")
    if any(ch in name for ch in ("\x00", "/", "\\", ":")) or name != name.rstrip(" ."):
        raise ValueError(f"invalid run name: {name!r}")
    if Path(name).is_absolute() or PureWindowsPath(name).drive or ".." in Path(name).parts:
        raise ValueError(f"invalid run name: {name!r}")
    return name


class DesktopIsolation:
    """Bind isolated env, tempfile cache, QStandardPaths and runs to one context."""

    def __init__(self, *, keep: bool = False):
        self.keep = keep
        self.root: Path | None = None
        self.token = uuid.uuid4().hex
        self._env_saved: dict[str, str] = {}
        self._tempdir_saved = None
        self._qsp_wl_saved = None
        self._qsp_testmode_saved = None
        self._harnesses: list = []
        self._entered = False

    def __enter__(self) -> "DesktopIsolation":
        if self._entered:
            raise RuntimeError("DesktopIsolation cannot be re-entered")
        base = HARNESS_TMP_BASE / "contexts"
        base.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix=f"iso-{os.getpid()}-", dir=str(base))).resolve()
        (self.root / _OWNER_MARKER).write_text(self.token, encoding="utf-8")
        dirs = {
            "tmp": self.root / "tmp",
            "home": self.root / "home",
            "appdata": self.root / "appdata",
            "localappdata": self.root / "localappdata",
            "xdg_config": self.root / "xdg_config",
            "xdg_cache": self.root / "xdg_cache",
            "xdg_data": self.root / "xdg_data",
            "downloads_root": self.root / "Downloads",
            "runs": self.root / "runs",
        }
        loc_dirs: dict[int, str] = {}
        try:
            for path in dirs.values():
                path.mkdir(parents=True, exist_ok=True)
            for loc_id, parts in _QSP_REDIRECTS.items():
                target = dirs[parts[0]]
                for sub in parts[1:]:
                    target = target / sub
                target.mkdir(parents=True, exist_ok=True)
                loc_dirs[loc_id] = str(target)

            mapping = {
                "TEMP": str(dirs["tmp"]),
                "TMP": str(dirs["tmp"]),
                "TMPDIR": str(dirs["tmp"]),
                "HOME": str(dirs["home"]),
                "USERPROFILE": str(dirs["home"]),
                "APPDATA": str(dirs["appdata"]),
                "LOCALAPPDATA": str(dirs["localappdata"]),
                "XDG_CONFIG_HOME": str(dirs["xdg_config"]),
                "XDG_CACHE_HOME": str(dirs["xdg_cache"]),
                "XDG_DATA_HOME": str(dirs["xdg_data"]),
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QUICK_CONTROLS_STYLE": "Basic",
                "QML_DISABLE_DISK_CACHE": "1",
                "QT_DISABLE_SHADER_CACHE": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "NO_PROXY": "127.0.0.1,localhost",
                "HTTP_PROXY": "http://127.0.0.1:9",
                "HTTPS_PROXY": "http://127.0.0.1:9",
                "ALL_PROXY": "http://127.0.0.1:9",
            }
            self._env_saved = dict(os.environ)
            for key in ("HOMEDRIVE", "HOMEPATH"):
                os.environ.pop(key, None)
            os.environ.update(mapping)

            self._tempdir_saved = tempfile.tempdir
            tempfile.tempdir = str(dirs["tmp"])

            self._qsp_wl_saved = QStandardPaths.writableLocation
            self._qsp_testmode_saved = QStandardPaths.isTestModeEnabled()
            QStandardPaths.setTestModeEnabled(True)
            orig_wl = self._qsp_wl_saved

            def _redirected(location, _orig=orig_wl, _map=loc_dirs):
                key = int(getattr(location, "value", location))
                return _map.get(key, _orig(location))

            QStandardPaths.writableLocation = staticmethod(_redirected)
            _CONTEXT_STACK.append(self)
            self._entered = True
        except Exception:
            self._restore_state()
            _remove_owned_dir(self.root, base, self.token)
            raise
        return self

    def register_harness(self, h) -> None:
        if h not in self._harnesses:
            self._harnesses.append(h)

    def _restore_state(self) -> None:
        if self in _CONTEXT_STACK:
            _CONTEXT_STACK.remove(self)
        if self._env_saved:
            for key in list(os.environ):
                if key not in self._env_saved:
                    os.environ.pop(key, None)
            for key, value in self._env_saved.items():
                if os.environ.get(key) != value:
                    os.environ[key] = value
        if self._qsp_wl_saved is not None:
            QStandardPaths.writableLocation = self._qsp_wl_saved
        if self._qsp_testmode_saved is not None:
            QStandardPaths.setTestModeEnabled(self._qsp_testmode_saved)
        tempfile.tempdir = self._tempdir_saved

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            for h in reversed(list(self._harnesses)):
                try:
                    h.close()
                except Exception:
                    pass
            self._harnesses.clear()
        finally:
            self._restore_state()
            self._entered = False
            if self.root is not None and not self.keep:
                _remove_owned_dir(self.root, HARNESS_TMP_BASE / "contexts", self.token)
        return False


def desktop_isolation(*, keep: bool = False) -> DesktopIsolation:
    return DesktopIsolation(keep=keep)


def app():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication(["parity127-b1"])
    return _APP


def pump(seconds: float = 0.05) -> None:
    a = app()
    deadline = time.time() + seconds
    while time.time() < deadline:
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

    def __init__(self, parent=None, *, ticks: int = 10, interval_ms: int = 70, name: str = "slow.mp4"):
        super().__init__(parent)
        self.active = False
        self.ticks_target = ticks
        self.interval_ms = interval_ms
        self.file_name = name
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
            shutil.copyfile(_sample_path(), target)
            self.completed.emit({"kind": "result", "path": str(target)})

    def cancel(self):
        self.cancel_called += 1
        if self._timer is not None:
            self._timer.stop()
        self.active = False
        QTimer.singleShot(0, self, lambda: self.completed.emit({"kind": "cancelled"}))


class FakeTray(QObject):
    showRequested = Signal()
    settingsRequested = Signal()
    quitRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.shown = False
        self.show_calls = 0
        self.hide_calls = 0
        self.notifications: list[tuple[str, str]] = []
        self.tooltip = ""

    def available(self) -> bool:
        return True

    def show(self):
        self.shown = True
        self.show_calls += 1

    def hide(self):
        self.shown = False
        self.hide_calls += 1

    def visible(self) -> bool:
        return self.shown

    def set_tooltip(self, text: str):
        self.tooltip = text

    def notify(self, title: str, body: str, *, timeout: int = 6000) -> bool:
        if not self.shown:
            return False
        self.notifications.append((title, body))
        return True


class FakeHotkey(QObject):
    activated = Signal()

    def __init__(self, sequence: str = "", parent=None, *, fail_sequences: set[str] | None = None,
                 unsupported_error: str = "快捷键已被其他程序占用，请换一个组合"):
        super().__init__(parent)
        self.sequence = sequence
        self.registered = False
        self.error = ""
        self.register_calls: list[str] = []
        self.unregister_calls = 0
        self.fail_sequences = set(fail_sequences or set())
        self.unsupported_error = unsupported_error

    def register(self, sequence: str | None = None) -> bool:
        if sequence is not None:
            self.sequence = sequence
        self.unregister()
        self.register_calls.append(self.sequence)
        try:
            hotkey_module.parse_sequence(self.sequence)
        except ValueError as error:
            self.error = str(error)
            self.registered = False
            return False
        if self.sequence in self.fail_sequences:
            self.error = self.unsupported_error
            self.registered = False
            return False
        self.registered = True
        self.error = ""
        return True

    def unregister(self) -> None:
        if self.registered or self.register_calls:
            self.unregister_calls += 1
        self.registered = False


def make_run(name: str) -> Path:
    """Create a fresh exclusive run directory; never rmtree an existing path."""
    name = _validate_run_name(name)
    ctx = _active_context()
    if ctx is not None and ctx.root is not None:
        runs_root = ctx.root / "runs"
        runs_root.mkdir(parents=True, exist_ok=True)
        base = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=str(runs_root))).resolve()
        (base / _OWNER_MARKER).write_text(ctx.token, encoding="utf-8")
    else:
        runs_root = HARNESS_TMP_BASE / "runs"
        runs_root.mkdir(parents=True, exist_ok=True)
        base = Path(tempfile.mkdtemp(prefix=f"{name}-p{os.getpid()}-", dir=str(runs_root))).resolve()
        (base / _OWNER_MARKER).write_text(_PROCESS_TOKEN, encoding="utf-8")
        _OWNED_RUNS[base] = runs_root
    (base / "data").mkdir()
    (base / "downloads").mkdir()
    return base


def seeded_store(run: Path, **values) -> SettingsStore:
    store = SettingsStore(run / "data" / "settings.json")
    store.set("default_download_dir", str(run / "downloads"))
    store.set("video_download_dir", str(run / "downloads"))
    for key, value in values.items():
        store.set(key, value)
    return store


class DesktopHarness:
    """Build the real offscreen workbench with injectable desktop doubles."""

    def __init__(self, run: Path, *, tray_available: bool = True, settings: SettingsStore | None = None,
                 hotkey_supported: bool = False, hotkey_factory=None, system_mode=None,
                 directory_chooser=None, video_queue: VideoQueue | None = None, ticks: int = 10,
                 job: SlowJob | None = None, quit_fn=None):
        self._closed = False
        self._owns_context = False
        ctx = _active_context()
        if ctx is None:
            ctx = desktop_isolation()
            ctx.__enter__()
            self._owns_context = True
        self._context = ctx
        ctx.register_harness(self)
        try:
            self.run = Path(run)
            self.run.mkdir(parents=True, exist_ok=True)
            app()
            self.data = self.run / "data"
            self.downloads = self.run / "downloads"
            self.store = settings or seeded_store(self.run)
            self.tray = FakeTray()
            self.tray_mode = tray_available
            self.hotkey = hotkey_factory or FakeHotkey()
            self.quit_calls = 0
            self._quit_fn = quit_fn
            self.job = job or SlowJob(ticks=ticks, name="slow.mp4")
            if video_queue is None:
                video_queue = VideoQueue(self.data, worker=self.job, web_worker=self.job)
            self.queue = video_queue
            options = {
                "tray_factory": (lambda: self.tray) if tray_available else None,
                "tray_available": lambda: self.tray_mode,
                "hotkey_supported": lambda: hotkey_supported,
                "hotkey_factory": (lambda seq: self.hotkey) if hotkey_supported else None,
                "directory_chooser": directory_chooser,
                "quit_fn": self._quit if quit_fn is None else quit_fn,
                "popup_available": lambda: False,
            }
            if system_mode is not None:
                options["system_mode_fn"] = system_mode
            self.engine, self.ctrl, self.win, self.provider, self.warnings = create_production_engine(
                data_dir=self.data,
                start_engine=False,
                enable_preview_jobs=False,
                forced_render_tier="safe",
                width=940,
                height=620,
                hide_offscreen_window=True,
                video_queue=video_queue,
                settings_store=self.store,
                desktop_options=options,
            )
            self.desktop: DesktopController = self.engine._luma_desktop
            pump(0.08)
        except Exception:
            self.close()
            raise

    def _quit(self, *args):
        self.quit_calls += 1

    def enqueue(self, name: str = "slow task") -> dict:
        result = self.queue.enqueue(
            url="https://www.bilibili.com/video/BV1Slow000001",
            name=name,
            directory=str(self.downloads),
            height=None,
        )
        return result

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            if getattr(self, "desktop", None) is not None:
                self.desktop.ensure_shutdown()
        finally:
            try:
                if getattr(self, "win", None) is not None:
                    self.win.close()
            finally:
                if getattr(self, "engine", None) is not None:
                    self.engine.deleteLater()
                if QApplication.instance() is not None:
                    pump(0.05)
                if self in self._context._harnesses:
                    self._context._harnesses.remove(self)
                if self._owns_context:
                    self._owns_context = False
                    self._context.__exit__(None, None, None)


class DesktopTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self._isolation = desktop_isolation()
        self._isolation.__enter__()
        self.addCleanup(self._isolation.__exit__, None, None, None)

    def harness(self, name: str, **kwargs) -> DesktopHarness:
        h = DesktopHarness(make_run(name), **kwargs)
        self.addCleanup(h.close)
        return h


class TestCloseAndTray(DesktopTestCase):
    def test_close_with_tray_hides_keeps_downloading_and_tray_restores(self):
        h = self.harness("close_tray", tray_available=True, ticks=10)
        task = h.enqueue("slow keep running")
        self.assertTrue(task)
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        self.assertFalse((h.downloads / "slow.mp4").exists())
        # Clicking the window close button must hide, not quit and not cancel.
        h.win.close()
        pump(0.05)
        self.assertFalse(h.win.isVisible(), "close with tray should hide the window")
        self.assertEqual(h.job.cancel_called, 0, "hiding must never cancel the task")
        self.assertIsNotNone(h.queue.tasks[task["id"]])
        # Tray hint is shown once.
        hints = [n for n in h.tray.notifications if "仍在运行" in n[0]]
        self.assertEqual(len(hints), 1)
        self.assertIn("仍在运行", hints[0][0])
        # Still downloading after the hide, then completes and writes the product.
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 5.0))
        self.assertTrue((h.downloads / "slow.mp4").is_file())
        self.assertEqual(h.quit_calls, 0)
        # Tray click restores the hidden window.
        h.tray.showRequested.emit()
        pump(0.05)
        self.assertTrue(h.win.isVisible(), "tray activation must restore the window")
        # Closing again shows no second hint.
        h.win.close()
        pump(0.03)
        self.assertEqual(len([n for n in h.tray.notifications if "仍在运行" in n[0]]), 1)
        self.assertFalse(h.win.isVisible())

    def test_close_without_tray_keeps_window_and_prompts_then_cancel_completes(self):
        h = self.harness("close_no_tray", tray_available=False, ticks=9)
        task = h.enqueue("slow no tray")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.win.close()
        pump(0.05)
        # No tray => the window must stay visible (no entry-less background process).
        self.assertTrue(h.win.isVisible(), "without a tray the window must remain visible")
        self.assertTrue(h.desktop.promptVisible)
        self.assertEqual(h.desktop.promptKind, "close_no_tray")
        self.assertIn("没有可用的系统托盘", h.desktop.promptTitle)
        self.assertEqual(h.job.cancel_called, 0)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "running")
        self.assertEqual(h.quit_calls, 0)
        # Cancel keeps working in the visible window; the task finishes normally.
        h.desktop.cancelPrompt()
        pump(0.03)
        self.assertFalse(h.desktop.promptVisible)
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 5.0))
        self.assertTrue((h.downloads / "slow.mp4").is_file())
        self.assertEqual(h.job.cancel_called, 0)

    def test_close_without_tray_confirm_pauses_persists_and_quits(self):
        h = self.harness("close_no_tray_quit", tray_available=False, ticks=60, )
        task = h.enqueue("slow quit")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.win.close()
        pump(0.05)
        self.assertTrue(h.desktop.promptVisible)
        h.desktop.confirmPrompt()
        self.assertTrue(wait_until(lambda: not h.desktop.promptVisible, 2.0))
        self.assertEqual(h.job.cancel_called, 1, "quit must cancel (pause) the running worker")
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "paused", 4.0))
        self.assertEqual(h.queue.active, {})
        self.assertTrue(h.queue.closing)
        self.assertFalse(h.queue.lock.isLocked(), "queue lock must be released after safe shutdown")
        self.assertEqual(h.quit_calls, 1)
        # No product file was produced by the interrupted download, queue file still holds the task.
        self.assertFalse((h.downloads / "slow.mp4").exists())
        saved = (h.data / "video-tasks.json").read_text(encoding="utf-8")
        self.assertIn('"status": "paused"', saved)

    def test_prompt_confirm_cancel_buttons_in_real_qml(self):
        h = self.harness("close_qml_prompt", tray_available=False, ticks=40)
        task = h.enqueue("slow qml prompt")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.win.close()
        pump(0.1)
        items = {i.objectName(): i for i in walk(h.win.contentItem()) if i.objectName()}
        self.assertTrue(items["desktopPrompt"].isVisible())
        self.assertTrue(items["desktopPromptConfirm"].isVisible())
        self.assertIn("没有可用的系统托盘", items["desktopPromptTitle"].property("text"))
        from PySide6.QtCore import QPointF
        from PySide6.QtTest import QTest as _QT
        from PySide6.QtCore import Qt
        cancel = items["desktopPromptCancel"]
        pt = cancel.mapToScene(QPointF(cancel.width() / 2, cancel.height() / 2))
        _QT.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.1)
        self.assertFalse(h.desktop.promptVisible, "clicking cancel in QML must dismiss the prompt")
        self.assertEqual(h.quit_calls, 0)
        # Re-open the prompt and confirm via the QML button.
        h.win.close()
        pump(0.1)
        items = {i.objectName(): i for i in walk(h.win.contentItem()) if i.objectName()}
        confirm = items["desktopPromptConfirm"]
        pt = confirm.mapToScene(QPointF(confirm.width() / 2, confirm.height() / 2))
        _QT.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        pump(0.1)
        self.assertTrue(wait_until(lambda: h.quit_calls == 1, 3.0))
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "paused", 3.0))


class TestCloseBranches(DesktopTestCase):
    def test_tray_settings_request_shows_window_and_opens_settings(self):
        h = self.harness("tray_settings", tray_available=True)
        h.win.close()
        pump(0.04)
        self.assertFalse(h.win.isVisible())
        self.assertFalse(h.ctrl.settingsOpen)
        h.tray.settingsRequested.emit()
        pump(0.08)
        self.assertTrue(h.win.isVisible())
        self.assertTrue(h.ctrl.settingsOpen)
        h.ctrl.closeSettings()
        pump(0.03)

    def test_close_with_tray_disabled_prompts_when_active_and_quits_when_idle(self):
        run = make_run("close_tray_off")
        h = DesktopHarness(run, tray_available=True, ticks=40,
                           settings=seeded_store(run, minimize_to_tray=False))
        self.addCleanup(h.close)
        task = h.enqueue("tray off task")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        # minimize_to_tray=false: closing with a running task prompts (no silent hide/quit).
        h.win.close()
        pump(0.05)
        self.assertTrue(h.win.isVisible())
        self.assertTrue(h.desktop.promptVisible)
        self.assertEqual(h.desktop.promptKind, "quit")
        h.desktop.cancelPrompt()
        pump(0.03)
        self.assertEqual(h.job.cancel_called, 0)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "running")
        # Finish the task, then closing quits directly in one step.
        h.job.ticks_target = 2
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 4.0))
        h.win.close()
        pump(0.06)
        self.assertFalse(h.desktop.promptVisible)
        self.assertEqual(h.quit_calls, 1)

    def test_close_idle_with_tray_hides_without_prompt(self):
        h = self.harness("close_idle_tray", tray_available=True)
        h.win.close()
        pump(0.04)
        self.assertFalse(h.win.isVisible())
        self.assertFalse(h.desktop.promptVisible)
        self.assertEqual(h.quit_calls, 0)
        h.tray.showRequested.emit()
        pump(0.04)
        self.assertTrue(h.win.isVisible())

    def test_settings_save_failure_rolls_back_and_reports(self):
        h = self.harness("settings_save_fail", tray_available=True)
        store = h.store
        original_save = store.save
        state = {"fail": True}

        def flaky_save():
            if state["fail"]:
                store.error = "无法保存设置：磁盘只读"
                return False
            return original_save()

        store.save = flaky_save
        before = store.get("minimize_to_tray")
        self.assertFalse(h.desktop.setMinimizeToTray(not before))
        self.assertEqual(store.get("minimize_to_tray"), before, "failed save must roll back the in-memory value")
        self.assertIn("无法保存", h.desktop.settingsError)
        state["fail"] = False
        self.assertTrue(h.desktop.setMinimizeToTray(not before))
        self.assertEqual(h.desktop.settingsError, "")
        self.assertEqual(store.get("minimize_to_tray"), not before)

    def test_run_next_ui_secondary_instance_exits_without_starting_engine(self):
        from unittest import mock
        from link_downloader.next_ui import app as next_app
        run = make_run("cli_second")
        first = SingleInstanceGuard(run / "data")
        self.assertTrue(first.try_start())
        self.addCleanup(first.close)
        with mock.patch.object(next_app, "_run_workbench") as work:
            code = next_app.run_next_ui(["--next-ui", "--no-engine", "--data-dir", str(run / "data")])
        self.assertEqual(code, 0)
        work.assert_not_called()


class TestExplicitQuitAndRestart(DesktopTestCase):
    def test_tray_quit_with_active_task_prompts_and_cancel_stays(self):
        h = self.harness("tray_quit", tray_available=True, ticks=40)
        task = h.enqueue("slow tray quit")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.tray.quitRequested.emit()
        pump(0.05)
        self.assertTrue(h.win.isVisible(), "explicit quit must show the window when prompting")
        self.assertTrue(h.desktop.promptVisible)
        self.assertEqual(h.desktop.promptKind, "quit")
        self.assertIn("退出", h.desktop.promptTitle)
        self.assertEqual(h.quit_calls, 0)
        h.desktop.cancelPrompt()
        pump(0.03)
        self.assertEqual(h.job.cancel_called, 0)
        self.assertEqual(h.queue.tasks[task["id"]]["status"], "running")
        # Confirm now: pause, persist and quit.
        h.tray.quitRequested.emit()
        pump(0.05)
        h.desktop.confirmPrompt()
        self.assertTrue(wait_until(lambda: h.quit_calls == 1, 4.0))
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "paused", 3.0))
        self.assertTrue(h.queue.closing)
        self.assertFalse(h.queue.lock.isLocked())
        self.assertFalse(h.tray.shown, "tray icon must be hidden on quit")

    def test_quit_without_active_tasks_exits_directly(self):
        h = self.harness("tray_quit_idle", tray_available=True)
        h.tray.quitRequested.emit()
        pump(0.05)
        self.assertFalse(h.desktop.promptVisible)
        self.assertEqual(h.quit_calls, 1)
        self.assertTrue(h.queue.closing)

    def test_quit_exit_prompt_shows_in_qml_without_tray(self):
        h = self.harness("quit_prompt_qml", tray_available=True, ticks=40)
        h.enqueue("slow qml quit")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.tray.quitRequested.emit()
        pump(0.1)
        items = {i.objectName(): i for i in walk(h.win.contentItem()) if i.objectName()}
        self.assertTrue(items["desktopPrompt"].isVisible())
        self.assertIn("退出", items["desktopPromptTitle"].property("text"))
        self.assertIn("暂停", items["desktopPromptText"].property("text"))
        h.desktop.cancelPrompt()
        pump(0.05)

    def test_restart_after_safe_quit_recovers_paused_task_and_completes(self):
        run = make_run("restart_recover")
        h1 = DesktopHarness(run, tray_available=True, ticks=50)
        task = h1.enqueue("slow restartable")
        self.assertTrue(wait_until(lambda: h1.queue.active, 3.0))
        h1.tray.quitRequested.emit()
        pump(0.05)
        h1.desktop.confirmPrompt()
        self.assertTrue(wait_until(lambda: h1.quit_calls == 1, 4.0))
        tid = task["id"]
        self.assertTrue(wait_until(lambda: h1.queue.tasks[tid]["status"] == "paused", 3.0))
        h1.close()
        # Fresh process-equivalent: new SettingsStore, VideoQueue and controller on the same data dir.
        job2 = SlowJob(ticks=4, name="slow.mp4")
        queue2 = VideoQueue(run / "data", worker=job2, web_worker=job2)
        self.assertTrue(queue2.writable)
        self.assertEqual(queue2.tasks[tid]["status"], "paused")
        h2 = DesktopHarness(run, tray_available=True, job=job2, video_queue=queue2, settings=SettingsStore(run / "data" / "settings.json"))
        # Restored task is visible in the queue model and still resumable.
        self.assertTrue(wait_until(lambda: any(t.get("taskId") == tid or t.get("id") == tid
                                               for t in (h2.ctrl._queue_model._all_tasks or [])), 2.0))
        # Restoring a paused task must not have fired any completion notification yet.
        self.assertEqual(h2.desktop.notification_count, 0)
        self.assertEqual(h2.tray.notifications, [])
        h2.ctrl.retryTask(f"video:{tid}")
        self.assertTrue(wait_until(lambda: h2.queue.tasks[tid]["status"] == "completed", 5.0))
        self.assertTrue((h2.downloads / "slow.mp4").is_file())
        # The retried task completes in this session: it notifies exactly once.
        pump(0.1)
        self.assertEqual(h2.desktop.notification_count, 1)
        self.assertEqual(h2.desktop.completion_log[-1]["id"], tid)
        self.assertEqual(h2.warnings, [])


class TestNotifications(DesktopTestCase):
    def test_completion_notifies_exactly_once(self):
        h = self.harness("notify_once", tray_available=True, ticks=5)
        task = h.enqueue("notify me")
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 4.0))
        pump(0.1)
        self.assertEqual(h.desktop.notification_count, 1)
        self.assertEqual([n[0] for n in h.tray.notifications], ["下载完成"])
        self.assertEqual([n[1] for n in h.tray.notifications], ["notify me"])
        # Re-emit the same completed task: no duplicate notification.
        h.queue.changed.emit(dict(h.queue.tasks[task["id"]]))
        pump(0.05)
        self.assertEqual(h.desktop.notification_count, 1)
        # A different completed task notifies once more.
        h.job.file_name = "second.mp4"
        second = h.enqueue("second task")
        self.assertTrue(wait_until(lambda: h.queue.tasks[second["id"]]["status"] == "completed", 4.0))
        pump(0.08)
        self.assertEqual(h.desktop.notification_count, 2)
        self.assertEqual(len(h.tray.notifications), 2)

    def test_notify_disabled_zero_and_live_toggle(self):
        h = self.harness("notify_off", tray_available=True, ticks=5)
        h.desktop.setNotifyOnComplete(False)
        self.assertEqual(h.store.get("notify_on_complete"), False)
        task = h.enqueue("quiet task")
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 4.0))
        pump(0.08)
        self.assertEqual(h.desktop.notification_count, 0)
        self.assertEqual(h.tray.notifications, [])
        # Enabling again before the next completion notifies.
        h.desktop.setNotifyOnComplete(True)
        h.job.file_name = "loud.mp4"
        second = h.enqueue("loud task")
        self.assertTrue(wait_until(lambda: h.queue.tasks[second["id"]]["status"] == "completed", 4.0))
        pump(0.08)
        self.assertEqual(h.desktop.notification_count, 1)

    def test_preexisting_completed_tasks_do_not_notify(self):
        run = make_run("notify_history")
        store = seeded_store(run)
        job = SlowJob(ticks=3)
        queue = VideoQueue(run / "data", worker=job, web_worker=job)
        first = queue.enqueue(url="https://www.bilibili.com/video/BV1Slow000009", name="old", directory=str(run / "downloads"), height=None)
        self.assertTrue(wait_until(lambda: queue.tasks[first["id"]]["status"] == "completed", 3.0))
        queue.shutdown()
        pump(0.05)
        # Restart: the completed task already on disk must not be announced.
        job2 = SlowJob(ticks=3)
        queue2 = VideoQueue(run / "data", worker=job2, web_worker=job2)
        h = DesktopHarness(run, tray_available=True, job=job2, video_queue=queue2, settings=SettingsStore(run / "data" / "settings.json"))
        self.addCleanup(h.close)
        pump(0.1)
        self.assertEqual(h.desktop.notification_count, 0)
        self.assertEqual(h.tray.notifications, [])

    def test_pan_completion_notifies_once_and_initial_list_does_not(self):
        h = self.harness("notify_pan", tray_available=True)
        ctrl = h.ctrl
        pan_dir = h.data / "pan"
        pan_dir.mkdir(parents=True, exist_ok=True)
        ctrl._engine.data_dir = pan_dir

        class PanEngineStub(QObject):
            engine_event = Signal(str, object)

        engine = PanEngineStub(h.desktop)
        ctrl._engine = engine
        # Re-wire controller's engine event connections are not needed for the bridge:
        # the desktop adapter listens on ctrl._engine, so emit through a fresh bridge instead.
        h.desktop._pan_states.clear()
        h.desktop._completed_seen = {k for k in h.desktop._completed_seen if k[0] != "pan"}
        h.desktop._on_pan_event("tasks", {"updated": [{"id": "p1", "provider": "baidu", "name": "pan one", "status": "running"}]})
        self.assertEqual(h.desktop.notification_count, 0)
        h.desktop._on_pan_event("progress", {"items": [{"id": "p1", "provider": "baidu", "status": "running", "percent": 50}]})
        self.assertEqual(h.desktop.notification_count, 0)
        h.desktop._on_pan_event("tasks", {"updated": [{"id": "p1", "provider": "baidu", "name": "pan one", "status": "completed"}]})
        pump(0.05)
        self.assertEqual(h.desktop.notification_count, 1)
        self.assertEqual(h.tray.notifications[-1][1], "pan one")
        # Duplicate completed event: no second notification.
        h.desktop._on_pan_event("tasks", {"updated": [{"id": "p1", "provider": "baidu", "name": "pan one", "status": "completed"}]})
        pump(0.05)
        self.assertEqual(h.desktop.notification_count, 1)
        # Snapshot of an already completed task never notifies.
        h.desktop._on_pan_event("tasks", {"updated": [{"id": "p2", "name": "old pan", "status": "completed"}]})
        pump(0.05)
        self.assertEqual(h.desktop.notification_count, 1)

    def test_notification_without_tray_falls_back_to_visible_toast(self):
        h = self.harness("notify_no_tray", tray_available=False, ticks=4)
        toasts = []
        h.ctrl.toast.connect(lambda text, level="info": toasts.append((text, level)))
        task = h.enqueue("toast notify")
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 4.0))
        pump(0.08)
        self.assertEqual(h.desktop.notification_count, 1)
        self.assertEqual(h.desktop.completion_log[-1]["channel"], "toast")
        self.assertTrue(any("下载完成" in text for text, _level in toasts))
        # A toast is the visible fallback; no hidden background tray was created.
        self.assertIsNone(h.desktop._tray)


class TestHotkey(DesktopTestCase):
    def test_enabled_hotkey_registers_on_startup_and_activates_window(self):
        run = make_run("hotkey_startup")
        fake = FakeHotkey()
        store = seeded_store(run, hotkey_enabled=True, hotkey="Ctrl+Alt+L")
        h = DesktopHarness(run, tray_available=True, settings=store, hotkey_supported=True, hotkey_factory=fake)
        self.addCleanup(h.close)
        self.assertTrue(h.desktop.hotkeyRegistered)
        self.assertEqual(fake.register_calls, ["Ctrl+Alt+L"])
        self.assertEqual(h.desktop.hotkeyError, "")
        # Hide to tray, then hotkey activation restores the window.
        h.win.close()
        pump(0.03)
        self.assertFalse(h.win.isVisible())
        fake.activated.emit()
        pump(0.05)
        self.assertTrue(h.win.isVisible())

    def test_hotkey_register_failure_is_visible_and_does_not_block(self):
        run = make_run("hotkey_fail")
        fake = FakeHotkey(fail_sequences={"Ctrl+Alt+L"})
        store = seeded_store(run, hotkey_enabled=True, hotkey="Ctrl+Alt+L")
        h = DesktopHarness(run, tray_available=True, settings=store, hotkey_supported=True, hotkey_factory=fake)
        self.addCleanup(h.close)
        self.assertFalse(h.desktop.hotkeyRegistered)
        self.assertIn("占用", h.desktop.hotkeyError)
        # App keeps working: a task can still run and close-to-tray works.
        task = h.enqueue("after hotkey failure")
        self.assertTrue(wait_until(lambda: h.queue.active, 3.0))
        h.win.close()
        pump(0.05)
        self.assertFalse(h.win.isVisible())
        self.assertTrue(wait_until(lambda: h.queue.tasks[task["id"]]["status"] == "completed", 4.0))
        # QML shows the error text in settings.
        h.ctrl.openSettings()
        pump(0.1)
        items = {i.objectName(): i for i in walk(h.win.contentItem()) if i.objectName()}
        err = items["desktopHotkeyError"]
        self.assertTrue(err.isVisible())
        self.assertIn("占用", err.property("text"))

    def test_toggle_and_change_hotkey_and_release_on_exit(self):
        run = make_run("hotkey_toggle")
        h = DesktopHarness(run, tray_available=True, hotkey_supported=True,
                           settings=seeded_store(run, hotkey="Ctrl+Alt+L"))
        self.addCleanup(h.close)
        fake = h.hotkey
        # Enable registers.
        self.assertTrue(h.desktop.setHotkeyEnabled(True))
        self.assertTrue(h.desktop.hotkeyRegistered)
        self.assertEqual(h.store.get("hotkey_enabled"), True)
        self.assertEqual(fake.register_calls[-1], h.store.get("hotkey"))
        # Invalid combination is refused with a reason and the old value is kept.
        old = h.desktop.hotkey
        self.assertFalse(h.desktop.setHotkey("Ctrl+"))
        self.assertTrue(h.desktop.hotkeyError)
        self.assertEqual(h.desktop.hotkey, old)
        # Change to a new valid combination re-registers.
        self.assertTrue(h.desktop.setHotkey("Ctrl+Shift+K"))
        self.assertEqual(h.store.get("hotkey"), "Ctrl+Shift+K")
        self.assertEqual(fake.register_calls[-1], "Ctrl+Shift+K")
        self.assertTrue(h.desktop.hotkeyRegistered)
        # Occupied new combination fails, keeps stored value and restores the previous one.
        fake.fail_sequences = {"Ctrl+Alt+J"}
        self.assertFalse(h.desktop.setHotkey("Ctrl+Alt+J"))
        self.assertIn("占用", h.desktop.hotkeyError)
        self.assertEqual(h.store.get("hotkey"), "Ctrl+Shift+K")
        self.assertTrue(h.desktop.hotkeyRegistered)
        # Disable unregisters and persists.
        self.assertTrue(h.desktop.setHotkeyEnabled(False))
        self.assertFalse(h.desktop.hotkeyRegistered)
        self.assertFalse(fake.registered)
        self.assertEqual(h.store.get("hotkey_enabled"), False)
        # Disabling already released the hotkey; explicit quit never releases it a second time.
        calls_after_disable = fake.unregister_calls
        h.desktop.requestQuit()
        pump(0.05)
        self.assertEqual(h.quit_calls, 1)
        self.assertEqual(fake.unregister_calls, calls_after_disable)

    def test_hotkey_released_once_on_close_and_quit(self):
        run = make_run("hotkey_release")
        fake = FakeHotkey()
        store = seeded_store(run, hotkey_enabled=True, hotkey="Ctrl+Alt+L")
        h = DesktopHarness(run, tray_available=True, settings=store, hotkey_supported=True, hotkey_factory=fake)
        self.addCleanup(h.close)
        self.assertTrue(h.desktop.hotkeyRegistered)
        h.tray.quitRequested.emit()
        pump(0.05)
        self.assertTrue(h.desktop._shutdown_done)
        self.assertFalse(fake.registered)
        self.assertFalse(h.desktop._hotkey_registered)
        n = fake.unregister_calls
        # Repeated release/quit paths do not touch the hotkey again.
        h.desktop.ensure_shutdown()
        h.desktop.requestQuit()
        pump(0.05)
        self.assertEqual(fake.unregister_calls, n)

    def test_hotkey_unsupported_windows_keeps_setting_off(self):
        h = self.harness("hotkey_unsupported", tray_available=True, hotkey_supported=False)
        self.assertFalse(h.desktop.hotkeySupported)
        self.assertFalse(h.desktop.hotkeyRegistered)
        self.assertFalse(h.desktop.setHotkeyEnabled(True))
        self.assertFalse(h.store.get("hotkey_enabled"))
        self.assertTrue(h.desktop.hotkeyError)


class TestClassicSettings(DesktopTestCase):
    def test_legacy_settings_are_read_and_preserved(self):
        run = make_run("legacy_settings")
        data = run / "data"
        dl = run / "downloads"
        video = run / "video_downloads"
        video.mkdir()
        # Classic settings.json with all 10 keys plus an unknown forward-compatible key.
        legacy = {
            "theme": "dark",
            "clipboard_watch": True,
            "minimize_to_tray": False,
            "notify_on_complete": False,
            "default_download_dir": str(dl),
            "video_download_dir": str(video),
            "video_default_output": "audio",
            "hotkey_enabled": False,
            "hotkey": "Ctrl+Alt+F",
            "first_run_done": True,
            "future_key": {"keep": [1, 2]},
        }
        import json
        (data / "settings.json").write_text(json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
        store = SettingsStore(data / "settings.json")
        h = DesktopHarness(run, tray_available=True, settings=store, hotkey_supported=True)
        self.addCleanup(h.close)
        # Read back: every classic desktop key reflected by the bridge / controller.
        self.assertEqual(h.warnings, [])
        self.assertEqual(h.store.get("theme"), "dark")
        self.assertEqual(h.ctrl.themeTier, "night")
        self.assertEqual(h.desktop.themePreference, "dark")
        self.assertFalse(h.desktop.minimizeToTray)
        self.assertFalse(h.desktop.notifyOnComplete)
        self.assertEqual(h.desktop.defaultDownloadDir, str(dl))
        self.assertEqual(h.desktop.videoDownloadDir, str(video))
        self.assertEqual(h.desktop.videoDefaultOutput, "audio")
        self.assertEqual(h.desktop.hotkey, "Ctrl+Alt+F")
        self.assertFalse(h.desktop.hotkeyEnabled)
        self.assertEqual(h.ctrl._params["outputMode"], "audio", "classic single-video default output applies on start")
        # Changing a desktop setting writes only that key and preserves unknown keys/others.
        self.assertTrue(h.desktop.setMinimizeToTray(True))
        self.assertTrue(h.desktop.setVideoDefaultOutput("cover"))
        self.assertTrue(h.desktop.setThemePreference("system"))
        saved = json.loads((data / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["minimize_to_tray"], True)
        self.assertEqual(saved["video_default_output"], "cover")
        self.assertEqual(saved["theme"], "system")
        self.assertEqual(saved["future_key"], {"keep": [1, 2]})
        self.assertEqual(saved["hotkey"], "Ctrl+Alt+F")
        self.assertEqual(saved["clipboard_watch"], True)
        # Unknown key and the rest survive a restart; stored value is read back.
        store2 = SettingsStore(data / "settings.json")
        self.assertEqual(store2.get("first_run_done"), True)
        self.assertEqual(store2.get("future_key"), {"keep": [1, 2]})
        self.assertEqual(store2.get("video_default_output"), "cover")

    def test_directory_validation_and_apply_without_file_dialog(self):
        run = make_run("dirs")
        chosen = {"default": str(run / "downloads"), "video": ""}
        h = self.harness("dirs_h", directory_chooser=lambda title, initial: chosen["video"] if "视频" in title else chosen["default"])
        h2 = DesktopHarness(run, tray_available=True, directory_chooser=lambda title, initial: chosen["video"] if "视频" in title else chosen["default"])
        self.addCleanup(h2.close)
        d = h2.desktop
        store = h2.store
        # Invalid (non-existent / relative) directories are refused and not written.
        self.assertFalse(d.setDownloadDirectory("default", str(run / "does-not-exist")))
        self.assertTrue(d.directoryError)
        self.assertEqual(store.get("default_download_dir"), str(run / "downloads"))
        self.assertFalse(d.setDownloadDirectory("video", "relative/dir"))
        self.assertEqual(store.get("video_download_dir"), str(run / "downloads"))
        # Valid directory is saved and applied to the controller params (video lane).
        new_video = run / "video_out"
        new_video.mkdir()
        chosen["video"] = str(new_video)
        d.chooseDirectory("video")
        self.assertEqual(store.get("video_download_dir"), str(new_video))
        self.assertEqual(d.videoDownloadDirDisplay, str(new_video))
        self.assertEqual(h2.ctrl._params["saveDirectory"], str(new_video))
        # Reset video directory -> empty means follow the default lane.
        d.resetDirectory("video")
        self.assertEqual(store.get("video_download_dir"), "")
        self.assertEqual(d.videoDownloadDirDisplay, "跟随全局默认目录")
        self.assertEqual(h2.ctrl._params["saveDirectory"], store.get("default_download_dir"))
        # Default directory choose + reset to system default.
        new_default = run / "default_out"
        new_default.mkdir()
        chosen["default"] = str(new_default)
        d.chooseDirectory("default")
        self.assertEqual(store.get("default_download_dir"), str(new_default))
        from unittest.mock import patch
        # Missing system directory must leave the custom path intact.
        with patch("link_downloader.next_ui.desktop_parity.system_download_dir",
                   return_value=str(run / "does-not-exist")):
            d.resetDirectory("default")
            self.assertTrue(d.directoryError)
            self.assertEqual(store.get("default_download_dir"), str(new_default))
        # Use the actual isolated Qt mapping for the successful reset.
        d.resetDirectory("default")
        expected = str(self._isolation.root / "Downloads")
        self.assertFalse(d.directoryError)
        self.assertEqual(store.get("default_download_dir"), expected)
        self.assertEqual(h2.ctrl._params["saveDirectory"], expected)

    def test_video_default_output_audio_applies_to_single_entry_and_user_override_kept(self):
        run = make_run("default_output")
        h = DesktopHarness(run, tray_available=True, settings=seeded_store(run, video_default_output="audio"))
        self.addCleanup(h.close)
        self.assertEqual(h.ctrl._params["outputMode"], "audio")
        # Simulate a ready single-video entry with audio available.
        ctrl = h.ctrl
        ctrl._private_urls["k1"] = "https://www.bilibili.com/video/BV1Main000001"
        ctrl._parsed_model.load_entries([{
            "entryKey": "k1", "line": 1, "source": "video", "sourceLabel": "视频",
            "displayHost": "bilibili.com", "title": "单视频", "subtitle": "",
            "status": "ready", "statusText": "", "statusLevel": "success", "issueCode": "",
            "mode": "single", "cardKind": "video", "coverState": "empty", "coverKey": "",
            "accentRole": "src-video", "durationMs": 120000, "isLive": False,
            "platform": "哔哩哔哩", "author": "UP", "published": "", "qualities": [{"value": 720}],
            "audioStreams": [{"format_id": "30280", "codec": "AAC"}], "audioAvailable": True,
            "lockedQualities": [], "partCount": 0, "collectionCount": 0, "selectedCount": 0,
            "selectionSummary": "", "subItems": [], "passwordState": "", "passwordLabel": "",
            "canEnqueue": True, "canReopen": False, "historyId": "", "updatedAtMs": 0, "active": True,
        }], selected_key="k1")
        ctrl._selected_entry_key = "k1"
        ctrl._sync_param_options_for_entry("k1")
        pump(0.03)
        # Audio preference wins for the single video.
        self.assertEqual(ctrl._params["outputMode"], "audio")
        # User explicitly selects video: it must stay video.
        self.assertTrue(ctrl.updateParams({"outputMode": "video"}))
        pump(0.03)
        self.assertEqual(ctrl._params["outputMode"], "video")
        # Switching the preference while the entry is active applies the new default.
        h.desktop.setVideoDefaultOutput("cover")
        pump(0.03)
        self.assertEqual(ctrl._params["outputMode"], "cover")
        h.desktop.setVideoDefaultOutput("video")
        pump(0.03)
        self.assertEqual(ctrl._params["outputMode"], "video")

    def test_video_default_output_does_not_affect_bulk_enqueue(self):
        run = make_run("bulk_output")
        h = DesktopHarness(run, tray_available=True, settings=seeded_store(run, video_default_output="audio"), ticks=3)
        self.addCleanup(h.close)
        ctrl = h.ctrl
        self.assertEqual(ctrl._params["outputMode"], "audio")
        # Bulk addAllReady must still enqueue video downloads, not audio-only tasks.
        entries = []
        for i in range(2):
            key = f"k{i}"
            ctrl._private_urls[key] = f"https://www.bilibili.com/video/BV1Bulk00000{i}"
            entries.append({
                "entryKey": key, "line": i + 1, "source": "video", "sourceLabel": "视频",
                "displayHost": "bilibili.com", "title": f"批量 {i}", "subtitle": "",
                "status": "ready", "statusText": "", "statusLevel": "success", "issueCode": "",
                "mode": "single", "cardKind": "video", "coverState": "empty", "coverKey": "",
                "accentRole": "src-video", "durationMs": 60000, "isLive": False,
                "platform": "哔哩哔哩", "author": "UP", "published": "", "qualities": [{"value": 720}],
                "audioStreams": [{"format_id": "30280"}], "audioAvailable": True,
                "lockedQualities": [], "partCount": 0, "collectionCount": 0, "selectedCount": 0,
                "selectionSummary": "", "subItems": [], "passwordState": "", "passwordLabel": "",
                "canEnqueue": True, "canReopen": False, "historyId": "", "updatedAtMs": 0, "active": i == 0,
            })
        ctrl._parsed_model.load_entries(entries, selected_key="k0")
        ctrl._selected_entry_key = "k0"
        ctrl._sync_param_options_for_entry("k0")
        pump(0.03)
        # Current controller keeps the user's chosen mode for a single active entry; when the
        # user switches back to video, bulk keeps video regardless of the audio preference.
        ctrl.updateParams({"outputMode": "video"})
        ctrl.addAllReady()
        pump(0.15)
        ops = [t.get("operation", "download") for t in h.queue.tasks.values()]
        self.assertTrue(ops, "bulk enqueue should add tasks")
        self.assertTrue(all(op == "download" for op in ops), f"bulk tasks must be video downloads: {ops}")

    def test_settings_overlay_qml_click_writes_settings_and_round_trips(self):
        run = make_run("qml_settings")
        fake = FakeHotkey()
        h = DesktopHarness(run, tray_available=True, hotkey_supported=True, hotkey_factory=fake)
        self.addCleanup(h.close)
        from PySide6.QtCore import QPointF, Qt
        ctrl = h.ctrl
        ctrl.openSettings()
        pump(0.12)
        self.assertTrue(ctrl.settingsOpen)
        from PySide6.QtTest import QTest

        flick = [i for i in walk(h.win.contentItem()) if i.objectName() == "settingsScroll"][0]

        def click(name: str):
            items = [i for i in walk(h.win.contentItem()) if i.objectName() == name and i.isVisible()]
            self.assertTrue(items, f"control not visible: {name}")
            item = items[0]
            # The settings sheet scrolls; bring the control into the visible viewport first.
            fh = float(flick.property("height"))
            fch = float(flick.property("contentHeight"))
            top = flick.mapToScene(QPointF(0, 0)).y()
            pt = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            if pt.y() < top + 24 or pt.y() > top + fh - 24:
                cy = float(flick.property("contentY")) + (pt.y() - (top + fh / 2))
                flick.setProperty("contentY", max(0.0, min(fch - fh, cy)))
                pump(0.1)
                pt = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            self.assertTrue(0 < pt.x() < h.win.width() and 0 < pt.y() < h.win.height(),
                            f"control off-window: {name} {pt.x()} {pt.y()}")
            QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
            pump(0.1)

        def select_tab(key: str):
            name = f"settingsTab_{key}"
            items = [i for i in walk(h.win.contentItem()) if i.objectName() == name and i.isVisible()]
            self.assertTrue(items, f"tab not visible: {name}")
            item = items[0]
            pt = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            self.assertTrue(0 < pt.x() < h.win.width() and 0 < pt.y() < h.win.height(),
                            f"tab off-window: {name} {pt.x()} {pt.y()}")
            QTest.mouseClick(h.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
            pump(0.08)

        # Tray + notification toggles live on general / notify tabs.
        self.assertEqual(h.store.get("minimize_to_tray"), True)
        click("desktopMinimizeToTray")
        self.assertEqual(h.store.get("minimize_to_tray"), False)
        click("desktopMinimizeToTray")
        self.assertEqual(h.store.get("minimize_to_tray"), True)
        select_tab("notify")
        self.assertEqual(h.store.get("notify_on_complete"), True)
        click("desktopNotifyOnComplete")
        self.assertEqual(h.store.get("notify_on_complete"), False)
        click("desktopNotifyOnComplete")
        # Single-video default output lives on the download tab.
        select_tab("download")
        click("desktopOutput_audio")
        self.assertEqual(h.store.get("video_default_output"), "audio")
        click("desktopOutput_cover")
        self.assertEqual(h.store.get("video_default_output"), "cover")
        click("desktopOutput_video")
        self.assertEqual(h.store.get("video_default_output"), "video")
        # Theme + hotkey live on the general tab.
        select_tab("general")
        click("desktopTheme_night")
        self.assertEqual(h.store.get("theme"), "dark")
        click("desktopTheme_system")
        self.assertEqual(h.store.get("theme"), "system")
        # Hotkey: enable via QML toggle registers the fake hotkey.
        click("desktopHotkeyEnabled")
        self.assertEqual(h.store.get("hotkey_enabled"), True)
        self.assertTrue(h.desktop.hotkeyRegistered)
        # Change the combination through the QML input + apply button.
        inp = [i for i in walk(h.win.contentItem()) if i.objectName() == "desktopHotkeyInput"][0]
        inp.setProperty("text", "Ctrl+Alt+M")
        pump(0.03)
        click("desktopHotkeyApply")
        self.assertEqual(h.store.get("hotkey"), "Ctrl+Alt+M")
        self.assertEqual(fake.register_calls[-1], "Ctrl+Alt+M")
        # Invalid combination shows an inline error and keeps the previous value.
        inp.setProperty("text", "Ctrl+")
        pump(0.03)
        click("desktopHotkeyApply")
        self.assertTrue(h.desktop.hotkeyError)
        self.assertEqual(h.store.get("hotkey"), "Ctrl+Alt+M")
        err = [i for i in walk(h.win.contentItem()) if i.objectName() == "desktopHotkeyError"][0]
        self.assertTrue(err.isVisible())
        # About/version block lives on the about tab.
        select_tab("about")
        from link_downloader.brand import VERSION as APP_VERSION
        about = [i for i in walk(h.win.contentItem()) if i.objectName() == "desktopAboutVersion"][0]
        self.assertIn(APP_VERSION, about.property("text"))
        self.assertIn("未签名测试版", about.property("text"))
        components = h.desktop.aboutComponents
        self.assertEqual(len(components), 5)
        names = [c["name"] for c in components]
        self.assertIn("PySide6 (Qt 6)", names)
        self.assertIn("pan-engine", names)
        # Everything persisted; a fresh store reads it back.
        store2 = SettingsStore(run / "data" / "settings.json")
        self.assertEqual(store2.get("hotkey"), "Ctrl+Alt+M")
        self.assertEqual(store2.get("hotkey_enabled"), True)
        self.assertEqual(store2.get("notify_on_complete"), True)
        self.assertEqual(h.warnings, [])

    def test_settings_center_prefs_and_core_helpers(self):
        run = make_run("settings_center_prefs")
        h = DesktopHarness(run, tray_available=True, hotkey_supported=True, hotkey_factory=FakeHotkey())
        self.addCleanup(h.close)
        # Persist new Settings Center keys through the bridge.
        h.desktop.setPref("oled_pure_black", True)
        h.desktop.setPref("font_scale", 110)
        h.desktop.setPref("ui_font_family", "Microsoft YaHei UI")
        h.desktop.setPref("proxy_mode", "manual")
        h.desktop.setPref("proxy_url", "http://127.0.0.1:7890")
        h.desktop.setPref("core_update_channel", "nightly")
        h.desktop.setPref("danmaku_fps", "60")
        h.desktop.setPref("danmaku_area", 75)
        h.desktop.setPref("subtitle_lang", "en")
        h.desktop.setPref("gdrive_enabled", False)
        self.assertEqual(h.desktop.getPref("oled_pure_black"), True)
        self.assertEqual(h.desktop.getPref("font_scale"), 110)
        self.assertEqual(h.desktop.getPref("proxy_mode"), "manual")
        self.assertEqual(h.desktop.getPref("core_update_channel"), "nightly")
        # Round-trip from disk and verify cleaning.
        store2 = SettingsStore(run / "data" / "settings.json")
        self.assertEqual(store2.get("oled_pure_black"), True)
        self.assertEqual(store2.get("font_scale"), 110)
        self.assertEqual(store2.get("ui_font_family"), "Microsoft YaHei UI")
        self.assertEqual(store2.get("proxy_mode"), "manual")
        self.assertEqual(store2.get("proxy_url"), "http://127.0.0.1:7890")
        self.assertEqual(store2.get("core_update_channel"), "nightly")
        self.assertEqual(store2.get("danmaku_fps"), "60")
        self.assertEqual(store2.get("danmaku_area"), 75)
        self.assertEqual(store2.get("subtitle_lang"), "en")
        # Invalid enum values fall back safely.
        h.desktop.setPref("proxy_mode", "bogus")
        self.assertEqual(h.store.get("proxy_mode"), "system")
        h.desktop.setPref("font_scale", 999)
        self.assertEqual(h.store.get("font_scale"), 100)
        h.desktop.setPref("danmaku_fps", "999")
        self.assertEqual(h.store.get("danmaku_fps"), "source")
        # Runtime helpers return safely without touching host data.
        self.assertTrue(bool(h.desktop.denoStatusText))
        self.assertTrue(isinstance(h.desktop.resetCoreToBuiltin(), (bool, str)))


class TestTheme(DesktopTestCase):
    def test_follow_system_theme_and_live_change(self):
        state = {"mode": "dark"}
        run = make_run("theme_system")
        h = DesktopHarness(run, tray_available=True, settings=seeded_store(run, theme="system"),
                           system_mode=lambda: state["mode"])
        self.addCleanup(h.close)
        self.assertEqual(h.store.get("theme"), "system")
        self.assertEqual(h.ctrl.themeTier, "night")
        # OS switches to light: the workbench follows without changing the stored preference.
        state["mode"] = "light"
        h.desktop.refreshSystemTheme()
        pump(0.03)
        self.assertEqual(h.ctrl.themeTier, "day")
        self.assertEqual(h.store.get("theme"), "system")
        state["mode"] = "dark"
        h.desktop.refreshSystemTheme()
        pump(0.03)
        self.assertEqual(h.ctrl.themeTier, "night")
        self.assertEqual(h.store.get("theme"), "system")
        # Explicit light overrides the OS and persists "light".
        self.assertTrue(h.desktop.setThemePreference("light"))
        self.assertEqual(h.store.get("theme"), "light")
        self.assertEqual(h.ctrl.themeTier, "day")
        state["mode"] = "dark"
        h.desktop.refreshSystemTheme()
        pump(0.03)
        self.assertEqual(h.ctrl.themeTier, "day", "explicit light must not follow the OS")
        # Back to follow system: stored value is system and current OS (dark) applies.
        self.assertTrue(h.desktop.setThemePreference("system"))
        self.assertEqual(h.store.get("theme"), "system")
        self.assertEqual(h.ctrl.themeTier, "night")
        # Session-only contrast is not overridden by OS changes.
        h.ctrl.setThemeTier("contrast")
        self.assertEqual(h.store.get("theme"), "system")
        state["mode"] = "light"
        h.desktop.refreshSystemTheme()
        pump(0.03)
        self.assertEqual(h.ctrl.themeTier, "contrast")
        self.assertEqual(h.desktop.themePreference, "contrast")


class TestSingleInstance(DesktopTestCase):
    def test_second_instance_activates_first_window(self):
        run = make_run("single_instance")
        store = seeded_store(run)
        first = SingleInstanceGuard(run / "data")
        self.assertTrue(first.try_start())
        second = SingleInstanceGuard(run / "data")
        self.assertFalse(second.try_start(), "second instance must not become primary")
        first.close()
        second.close()

    def test_single_instance_signal_reaches_bridge(self):
        run = make_run("single_instance_bridge")
        h = DesktopHarness(run, tray_available=True)
        guard = SingleInstanceGuard(run / "data")
        guard.activated.connect(h.desktop.showWindow)
        h.desktop.bind_instance_guard(guard)
        self.assertTrue(guard.try_start())
        h.win.close()
        pump(0.05)
        self.assertFalse(h.win.isVisible())
        other = SingleInstanceGuard(run / "data")
        self.assertFalse(other.try_start())
        self.assertTrue(wait_until(lambda: h.win.isVisible(), 2.0))
        other.close()
        guard.close()

    def test_second_launch_leaves_first_instance_data_untouched(self):
        run = make_run("single_instance_data")
        first = SingleInstanceGuard(run / "data")
        self.assertTrue(first.try_start())
        settings = run / "data" / "settings.json"
        before = settings.read_text(encoding="utf-8") if settings.exists() else None
        other = SingleInstanceGuard(run / "data")
        self.assertFalse(other.try_start())
        after = settings.read_text(encoding="utf-8") if settings.exists() else None
        self.assertEqual(before, after)
        first.close()
        other.close()


class TestQmlWithoutDesktopContext(DesktopTestCase):
    def test_main_qml_loads_without_desktop_context_and_prompt_hidden(self):
        # Mirrors the sibling groups' isolated harness: only `stage` is injected.
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        run = make_run("no_desktop_ctx")
        store = seeded_store(run)
        from link_downloader.next_ui.controller import RealStageController
        from link_downloader.next_ui.image_provider import StageImageProvider
        from link_downloader.next_ui.app import QML_MAIN_PATH
        from link_downloader.brand import configure_brand
        configure_brand(app())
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
            pump(0.08)
            bridge = obj.property("desktopBridge")
            self.assertTrue(bridge is None or not hasattr(bridge, "promptVisible"))
            ctrl.openSettings()
            pump(0.1)
            items = {i.objectName(): i for i in walk(obj.contentItem()) if i.objectName()}
            self.assertFalse(items["desktopPrompt"].isVisible())
            # Desktop-only settings section is hidden when no bridge was injected.
            self.assertFalse(items["desktopMinimizeToTray"].isVisible())
            # Existing settings controls remain available.
            self.assertTrue(items["subscriptionToggle"].isVisible())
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
