"""Desktop lifecycle integration for the Optical Media Workbench (parity127 B1).

This module is an adapter around ``RealStageController``.  It does not modify
the shared controller, classic tray/hotkey modules or the queue: it observes
their signals and the shared ``SettingsStore`` and adds the classic desktop
behaviour to the workbench:

* close-to-tray that keeps running tasks alive (never cancels on hide),
* a visible fallback when no system tray is available (no headless background
  process without an entry point),
* explicit quit with a clear prompt when tasks are active and a safe shutdown
  that pauses running tasks, persists the queue and releases the hotkey,
* completion notifications (exactly once per task, honouring the setting),
* the global hotkey (register on start/enable, visible error on failure,
  unregister on disable/quit),
* the classic desktop settings (follow-system theme, default/video download
  directories, single-video default output, tray/notify/hotkey) read from and
  written back to the classic ``settings.json`` keys,
* a per-data-directory single-instance guard so a repeated launch activates
  the existing window instead of starting a second workbench.
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import (
    Property,
    QEvent,
    QLockFile,
    QObject,
    QStandardPaths,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtQuick import QQuickImageProvider
from PySide6.QtWidgets import QFileDialog

from .. import hotkey as hotkey_module
from .. import toast_popup as toast_popup_module
from .. import tray as tray_module
from ..about_dialog import COMPONENTS as ABOUT_COMPONENTS, NOTICE as ABOUT_NOTICE
from ..brand import DISPLAY_NAME, RELEASE_LABEL, TAGLINE, VERSION
from ..onboarding import STEPS as ONBOARDING_STEPS
from ..reward_dialog import load_code as _load_reward_code
from ..ui import theme as theme_module

ACTIVE_STATUSES = frozenset({"queued", "running", "cancelling"})
PAN_ACTIVE_STATUSES = frozenset({"queued", "running", "paused", "cancelling"})
SETTING_KEYS = (
    "theme",
    "clipboard_watch",
    "minimize_to_tray",
    "notify_on_complete",
    "default_download_dir",
    "video_download_dir",
    "video_default_output",
    "hotkey_enabled",
    "hotkey",
    "first_run_done",
)


def system_download_dir() -> str:
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    return location or str(Path.home())


class SingleInstanceGuard(QObject):
    """Per-data-directory single-instance guard.

    Windows allows several ``QLocalServer`` instances on the same pipe name, so
    primary ownership is decided with a lock file in the data directory and the
    local server is only used to deliver the "activate existing window" signal.
    """

    activated = Signal()

    def __init__(self, directory: Path | str | None = None, *, name: str | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._directory = Path(directory or ".").resolve()
        if name is None:
            resolved = str(self._directory).lower()
            digest = hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:16]
            name = f"LumaWorkbench-{digest}"
        self.name = name
        self.primary = False
        self._server: QLocalServer | None = None
        self._lock: QLockFile | None = None

    def _listen(self) -> bool:
        server = QLocalServer(self)
        server.newConnection.connect(self._on_new_connection)
        if server.listen(self.name):
            self._server = server
            return True
        server.deleteLater()
        return False

    def _send_activate(self) -> bool:
        socket = QLocalSocket(self)
        socket.connectToServer(self.name)
        if not socket.waitForConnected(600):
            return False
        socket.write(b"activate\n")
        socket.flush()
        sent = socket.waitForBytesWritten(600)
        socket.disconnectFromServer()
        return True

    def try_start(self) -> bool:
        """Return True for the primary instance, False after asking the primary to show."""
        self._directory.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self._directory / "workbench.instance.lock"))
        lock.setStaleLockTime(0)
        if lock.tryLock(0):
            self._lock = lock
            self.primary = True
            if not self._listen():
                QLocalServer.removeServer(self.name)
                self._listen()
            return True
        # Another live instance owns the data directory: ask it to show its window.
        self._send_activate()
        self.primary = False
        return False

    def _on_new_connection(self) -> None:
        server = self._server
        if server is None:
            return
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            if conn is None:
                continue
            conn.waitForReadyRead(80)
            data = bytes(conn.readAll())
            conn.disconnectFromServer()
            conn.deleteLater()
            if not data or b"activate" in data:
                self.activated.emit()

    def close(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except Exception:
                pass
            self._server = None
        if self.primary:
            try:
                QLocalServer.removeServer(self.name)
            except Exception:
                pass
        if self._lock is not None:
            try:
                self._lock.unlock()
            except Exception:
                pass
            self._lock = None
        self.primary = False


class DesktopController(QObject):
    """QObject exposed to QML as ``desktop`` (desktop lifecycle + settings)."""

    stateChanged = Signal()
    promptChanged = Signal()
    activeTasksChanged = Signal()

    def __init__(
        self,
        ctrl: Any,
        window: Any = None,
        *,
        app: Any = None,
        tray_factory: Callable[[], Any] | None = None,
        tray_available: Callable[[], bool] | None = None,
        hotkey_factory: Callable[[str], Any] | None = None,
        hotkey_supported: Callable[[], bool] | None = None,
        system_mode_fn: Callable[[], str] | None = None,
        directory_chooser: Callable[[str, str], str] | None = None,
        quit_fn: Callable[[], None] | None = None,
        instance_guard: SingleInstanceGuard | None = None,
        quit_wait_ms: int = 5000,
        exit_wait_ms: int = 2000,
        notification_window_ms: int = 2000,
        custom_popup: bool = True,
        popup_factory: Callable[[], Any] | None = None,
        popup_available: Callable[[], bool] | None = None,
        onboarding_enabled: bool = False,
        onboarding_fresh: bool = True,
        reward_loader: Callable[[], Any] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._ctrl = ctrl
        self._store = ctrl._settings
        self._core_update_busy = False
        self._core_update_message = ""
        self._core_auto_checked = False
        self._queue = getattr(ctrl, "_video_queue", None)
        self._app = app or QGuiApplication.instance()
        self._window = None
        self._tray_factory = tray_factory
        self._tray_available_fn = tray_available or tray_module.TrayIcon.available
        self._hotkey_factory = hotkey_factory
        self._hotkey_supported_fn = hotkey_supported or hotkey_module.GlobalHotkey.supported
        self._system_mode_fn = system_mode_fn
        self._directory_chooser = directory_chooser
        self._quit_fn = quit_fn
        self._guard = instance_guard
        self._quit_wait_ms = int(quit_wait_ms)
        self._exit_wait_ms = max(0, int(exit_wait_ms))
        self._notification_window_ms = max(0, int(notification_window_ms))
        self._popup_factory = popup_factory
        self._popup_available_fn = popup_available or toast_popup_module.desktop_available
        custom_env = os.environ.get("LUMA_CUSTOM_NOTIFY", "1").strip().lower()
        self._custom_popup = bool(custom_popup) and custom_env not in {"0", "false", "no", "off"}
        self._onboarding_enabled = bool(onboarding_enabled)
        self._onboarding_fresh = bool(onboarding_fresh)
        self._onboarding_visible = False
        self._onboarding_hide_next = False
        self._about_open = False
        self._reward_loader = reward_loader if reward_loader is not None else _load_reward_code
        self._reward_code: Any = None
        self._reward_loaded = False
        self._reward_dialog: Any = None
        self._reward_visible = False
        self._app_connections: list[tuple[Any, Any]] = []
        self._app_hook_names: list[str] = []
        self._exit_in_progress = False
        self._exit_reason = ""
        self._exit_stats: dict[str, Any] = {}
        self._exit_log: list[dict[str, Any]] = []
        self._shutdown_attempts = 0
        self._ctrl_shutdown_calls = 0
        self._force_persisted_ids: set[str] = set()
        self._timed_out_late_outcomes: list[dict[str, Any]] = []
        self._user_cancels: set[str] = set()

        self._tray: Any = None
        self._tray_available = False
        self._notifier: Any = None
        self._popup: Any = None
        self._failed_seen: set[tuple[str, str]] = set()
        self._tray_hint_shown = False
        self._hotkey: Any = None
        self._hotkey_registered = False
        self._hotkey_released = False
        self._hotkey_error = ""

        self._prompt: dict[str, str] = {}
        self._exiting = False
        self._shutdown_done = False
        self._applying_theme = False
        self._settings_error = ""
        self._directory_error = ""

        self._completed_seen: set[tuple[str, str]] = set()
        self._pan_states: dict[str, str] = {}
        self.completion_log: list[dict[str, Any]] = []
        self.notification_count = 0

        # Install an idempotent shutdown guard without editing controller.py:
        # existing tests call ctrl.shutdown() directly during teardown, and the
        # explicit quit path waits for active workers before calling it.
        original_shutdown = ctrl.shutdown

        def guarded_shutdown(*_args: Any, **_kwargs: Any) -> None:
            self._ctrl_shutdown_calls += 1
            if self._shutdown_done:
                return
            self._shutdown_done = True
            try:
                original_shutdown()
            finally:
                self._release_desktop()

        try:
            ctrl.shutdown = guarded_shutdown
        except Exception:
            self._original_shutdown = original_shutdown

        self._init_tray()
        self._init_hotkey()
        self._init_notifications()
        self._init_theme()
        self._init_onboarding()
        self._init_exit_hooks()
        try:
            self._store.changed.connect(self._on_store_changed)
        except Exception:
            pass

    # ------------------------------------------------------- session/exit hooks
    def _init_exit_hooks(self) -> None:
        """Listen for Qt session end and application quit (simulated in tests)."""
        app = self._app
        if app is None:
            return
        hooks = (
            ("aboutToQuit", self._on_about_to_quit),
            ("commitDataRequest", self._on_commit_data_request),
        )
        for signal_name, slot in hooks:
            signal = getattr(app, signal_name, None)
            if signal is None:
                continue
            try:
                connection = signal.connect(slot)
            except Exception:
                continue
            if connection is not None:
                self._app_connections.append((signal, connection))
                self._app_hook_names.append(signal_name)

    def _disconnect_app_hooks(self) -> None:
        for signal, connection in self._app_connections:
            try:
                signal.disconnect(connection)
            except Exception:
                pass
        self._app_connections = []
        self._app_hook_names = []

    @Slot()
    def _on_about_to_quit(self) -> None:
        self.ensure_shutdown()

    def _on_commit_data_request(self, manager: Any = None) -> None:
        """Windows session end (shutdown/logoff): Qt fires commitDataRequest.

        Tests never construct or emit a real QSessionManager; they call this
        handler with no manager (as a slot) and never log off/lock/shut down
        the machine.
        """
        self.sessionEnd()

    @Slot()
    def sessionEnd(self) -> None:
        """Session end (shutdown/logoff) entry: bounded shutdown that pauses tasks."""
        if self._shutdown_done or self._exit_in_progress:
            self._release_desktop()
            return
        self._clear_prompt()
        self._shutdown(self._exit_wait_ms, reason="session", allow_quit=False)

    def _init_onboarding(self) -> None:
        if not self._onboarding_enabled:
            return
        if bool(self._store.get("first_run_done")):
            return
        if not self._onboarding_fresh:
            # Existing profile from an older build: never interrupt it and do
            # not rewrite its configuration silently.
            return
        self._onboarding_visible = True
        self.stateChanged.emit()

    @Slot()
    def dismissOnboarding(self) -> None:
        """Close the first-run guide and write the shared classic flag."""
        if not self._onboarding_visible:
            return
        self._onboarding_visible = False
        self._persist("first_run_done", True)
        self.stateChanged.emit()

    @Slot()
    def startOnboarding(self) -> None:
        self.dismissOnboarding()

    @Slot()
    def skipOnboarding(self) -> None:
        self.dismissOnboarding()

    @Slot(bool)
    def setOnboardingHideNext(self, enabled: bool) -> None:
        self._onboarding_hide_next = bool(enabled)
        self.stateChanged.emit()

    @Property(bool, notify=stateChanged)
    def onboardingVisible(self) -> bool:
        return bool(self._onboarding_visible)

    @Property(bool, notify=stateChanged)
    def onboardingHideNext(self) -> bool:
        return bool(self._onboarding_hide_next)

    @Property("QVariantList", constant=True)
    def onboardingSteps(self) -> list[dict[str, str]]:
        return [
            {"glyph": str(glyph), "title": str(title), "detail": str(detail)}
            for glyph, title, detail in ONBOARDING_STEPS
        ]

    @Property(str, constant=True)
    def welcomeTitle(self) -> str:
        return f"欢迎使用 {DISPLAY_NAME}"

    @Property(str, constant=True)
    def welcomeSubtitle(self) -> str:
        return "三步开始，之后随时可以在设置中心调整。"

    # ------------------------------------------------------------ about/reward
    @Property(bool, notify=stateChanged)
    def aboutOpen(self) -> bool:
        return bool(self._about_open)

    @Slot()
    def showAbout(self) -> None:
        self._about_open = True
        self.stateChanged.emit()

    @Slot()
    def closeAbout(self) -> None:
        if self._about_open:
            self._about_open = False
            self.stateChanged.emit()

    @Property(bool, notify=stateChanged)
    def rewardCredentialPresent(self) -> bool:
        return self._reward_image() is not None

    def _reward_image(self) -> Any:
        if not self._reward_loaded:
            self._reward_loaded = True
            try:
                self._reward_code = self._reward_loader() if callable(self._reward_loader) else None
            except Exception:
                self._reward_code = None
        return self._reward_code

    @Property(bool, notify=stateChanged)
    def rewardVisible(self) -> bool:
        return bool(self._reward_visible)

    @Slot()
    def showReward(self) -> None:
        """Show the optional local reward image only on an explicit user click.

        Never opens a browser, payment API or external link; without a valid
        bundled image the entry stays hidden.  No code is embedded in QML.
        """
        if self._reward_image() is None:
            return
        self._reward_visible = True
        self.stateChanged.emit()

    @Slot()
    def closeReward(self) -> None:
        if self._reward_visible:
            self._reward_visible = False
            self.stateChanged.emit()

    def reward_pixmap(self) -> Any:
        """Return the loaded reward pixmap for the optional image provider (or None)."""
        return self._reward_image()

    @Property(str, constant=True)
    def tagline(self) -> str:
        return str(TAGLINE)

    @Property(dict, notify=stateChanged)
    def exitStats(self) -> dict[str, Any]:
        return dict(self._exit_stats)

    @Property("QVariantList", notify=stateChanged)
    def exitLog(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._exit_log]

    @Property(bool, notify=stateChanged)
    def sessionHooked(self) -> bool:
        return "commitDataRequest" in self._app_hook_names

    @Property(bool, notify=stateChanged)
    def exitHooked(self) -> bool:
        return "aboutToQuit" in self._app_hook_names

    @Property(int, notify=stateChanged)
    def ctrlShutdownCalls(self) -> int:
        return int(self._ctrl_shutdown_calls)

    @Property(int, notify=stateChanged)
    def shutdownAttempts(self) -> int:
        return int(self._shutdown_attempts)

    @Property("QVariantList", notify=stateChanged)
    def lateOutcomes(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._timed_out_late_outcomes]

    # ------------------------------------------------------------------ setup
    def _init_tray(self) -> None:
        try:
            available = bool(self._tray_available_fn())
        except Exception:
            available = False
        self._tray_available = available
        if not available:
            self._tray = None
            return
        try:
            if self._tray_factory is not None:
                tray = self._tray_factory()
            else:
                tray = tray_module.TrayIcon(self)
            if tray is None:
                self._tray = None
                self._tray_available = False
                return
            tray.showRequested.connect(self.showWindow)
            tray.settingsRequested.connect(self._on_tray_settings)
            tray.quitRequested.connect(self.requestQuit)
            tray.show()
            try:
                tray.set_tooltip(DISPLAY_NAME)
            except Exception:
                pass
            self._tray = tray
        except Exception:
            self._tray = None
            self._tray_available = False

    def _init_hotkey(self) -> None:
        try:
            supported = bool(self._hotkey_supported_fn())
        except Exception:
            supported = False
        if not supported:
            return
        try:
            sequence = str(self._store.get("hotkey") or "")
            if self._hotkey_factory is not None:
                self._hotkey = self._hotkey_factory(sequence)
            else:
                self._hotkey = hotkey_module.GlobalHotkey(sequence, self)
            if self._hotkey is not None:
                self._hotkey.activated.connect(self.showWindow)
        except Exception:
            self._hotkey = None
            return
        if self._hotkey is not None and bool(self._store.get("hotkey_enabled")):
            # The injected/real hotkey object was created but has never been
            # registered; release the flag so the startup registration below
            # is not skipped by the idempotent-release guard.
            self._hotkey_registered = False
            if not self._register_hotkey(str(self._store.get("hotkey") or "")):
                if not self._hotkey_error:
                    self._hotkey_error = "全局快捷键注册失败"

    def _init_notifications(self) -> None:
        self._notifier = tray_module.NotificationCoalescer(
            self._send_notification, window_ms=self._notification_window_ms, parent=self)
        if self._queue is not None:
            for tid, task in dict(getattr(self._queue, "tasks", {}) or {}).items():
                if isinstance(task, dict) and task.get("status") == "completed":
                    self._completed_seen.add(("video", str(tid)))
            try:
                self._queue.changed.connect(self._on_video_task_changed)
            except Exception:
                pass
            try:
                self._queue.removed.connect(self._on_video_task_removed)
            except Exception:
                pass
        raw = getattr(self._ctrl, "_pan_tasks_raw", None)
        if isinstance(raw, dict):
            for tid, task in raw.items():
                if isinstance(task, dict) and task.get("status") == "completed":
                    self._completed_seen.add(("pan", str(tid)))
                if isinstance(task, dict) and task.get("status"):
                    self._pan_states[str(tid)] = str(task["status"])
        engine = getattr(self._ctrl, "_engine", None)
        if engine is not None:
            signal = getattr(engine, "engine_event", None)
            if signal is None:
                signal = getattr(engine, "event", None)
            if signal is not None:
                try:
                    signal.connect(self._on_pan_event)
                except Exception:
                    pass

    def _init_theme(self) -> None:
        if self._system_mode_fn is None and self._app is not None:
            hints = QGuiApplication.styleHints() if QGuiApplication.instance() else None
            sig = getattr(hints, "colorSchemeChanged", None)
            if sig is not None:
                try:
                    sig.connect(self.refreshSystemTheme)
                except Exception:
                    pass
        self._apply_effective_theme(initial=True)

    def attach_window(self, window: Any) -> None:
        if self._window is window:
            return
        if self._window is not None:
            try:
                self._window.removeEventFilter(self)
            except Exception:
                pass
        self._window = window
        if window is not None:
            window.installEventFilter(self)

    def bind_instance_guard(self, guard: SingleInstanceGuard | None) -> None:
        self._guard = guard
        if guard is not None:
            try:
                guard.activated.connect(self.showWindow)
            except Exception:
                pass

    # --------------------------------------------------------------- helpers
    def _system_mode(self) -> str:
        try:
            if self._system_mode_fn is not None:
                mode = str(self._system_mode_fn() or "").strip().lower()
            else:
                mode = theme_module.system_mode()
        except Exception:
            mode = "light"
        return "dark" if mode == "dark" else "light"

    def _apply_effective_theme(self, *, initial: bool = False) -> None:
        pref = str(self._store.get("theme") or "system").strip().lower()
        if pref not in {"system", "light", "dark"}:
            pref = "system"
        if pref == "system":
            tier = "night" if self._system_mode() == "dark" else "day"
        else:
            tier = "night" if pref == "dark" else "day"
        if str(getattr(self._ctrl, "themeTier", "")) == tier and (
            pref != "system" or str(self._store.get("theme") or "") == "system"
        ):
            return
        self._applying_theme = True
        try:
            if str(getattr(self._ctrl, "themeTier", "")) != tier:
                self._ctrl.setThemeTier(tier)
            if pref == "system" and str(self._store.get("theme") or "") != "system":
                self._store.set("theme", "system")
        finally:
            self._applying_theme = False
        if not initial:
            self.stateChanged.emit()

    def _persist(self, key: str, value: Any) -> bool:
        old = self._store.get(key)
        if old == value:
            self._settings_error = ""
            return True
        self._store.error = ""
        self._store.set(key, value)
        if self._store.error:
            message = str(self._store.error)
            # Roll the in-memory value back so the UI never claims a failed save succeeded.
            self._store.set(key, old, save=False)
            self._settings_error = message
            try:
                self._ctrl.toast.emit(message, "error")
            except Exception:
                pass
            self.stateChanged.emit()
            return False
        self._settings_error = ""
        return True

    def _on_store_changed(self, key: str) -> None:
        if key == "theme" and not self._applying_theme:
            pref = str(self._store.get("theme") or "system").strip().lower()
            if pref == "system":
                self._apply_effective_theme()
            elif pref in {"light", "dark"}:
                tier = "night" if pref == "dark" else "day"
                if str(getattr(self._ctrl, "themeTier", "")) != tier:
                    self._apply_effective_theme()
        elif key == "hotkey_enabled" and not self._hotkey_released:
            pass
        self.stateChanged.emit()

    def _hide_tray(self) -> None:
        if self._tray is not None:
            try:
                self._tray.hide()
            except Exception:
                pass

    def _release_hotkey(self) -> None:
        if self._hotkey is None or self._hotkey_released:
            return
        self._hotkey_released = True
        self._hotkey_registered = False
        try:
            self._hotkey.unregister()
        except Exception:
            pass

    def _release_desktop(self) -> None:
        self._disconnect_app_hooks()
        self._clear_prompt()
        self._release_hotkey()
        notifier = getattr(self, "_notifier", None)
        if notifier is not None:
            try:
                notifier.close()
            except Exception:
                pass
        popup = getattr(self, "_popup", None)
        if popup is not None:
            try:
                if hasattr(popup, "shutdown"):
                    popup.shutdown()
                else:
                    popup.close()
            except Exception:
                pass
            try:
                popup.deleteLater()
            except Exception:
                pass
            self._popup = None
        self._hide_tray()
        if self._guard is not None:
            try:
                self._guard.close()
            except Exception:
                pass

    def _register_hotkey(self, sequence: str) -> bool:
        if self._hotkey is None:
            self._hotkey_error = "全局快捷键仅支持 Windows"
            self.stateChanged.emit()
            return False
        try:
            ok = bool(self._hotkey.register(sequence))
        except Exception as exc:
            ok = False
            self._hotkey_error = str(exc) or "全局快捷键注册失败"
        if ok:
            self._hotkey_registered = True
            self._hotkey_error = ""
        else:
            self._hotkey_registered = False
            self._hotkey_error = str(getattr(self._hotkey, "error", "") or self._hotkey_error or "全局快捷键注册失败")
        self.stateChanged.emit()
        return ok

    # ------------------------------------------------------------- window/tray
    def eventFilter(self, obj: Any, event: Any) -> bool:
        try:
            if obj is self._window and event.type() == QEvent.Type.Close:
                return self._handle_close()
        except Exception:
            pass
        return False

    def _minimize_to_tray(self) -> bool:
        return bool(self._store.get("minimize_to_tray"))

    def _notify_on_complete(self) -> bool:
        return bool(self._store.get("notify_on_complete"))

    def _hide_to_tray(self) -> None:
        window = self._window
        if window is not None:
            try:
                window.hide()
            except Exception:
                pass
        if self._tray is not None and not self._tray_hint_shown:
            self._tray_hint_shown = True
            try:
                self._tray.notify(f"{DISPLAY_NAME} 仍在运行", "窗口已收进托盘，右键托盘图标可以退出。")
            except Exception:
                pass
        self.stateChanged.emit()

    def _handle_close(self) -> bool:
        if self._exiting or self._shutdown_done:
            return False
        if self._onboarding_visible:
            # Classic shows the guide as a modal dialog: the first close ends
            # the guide and records the shared flag, then normal close policy.
            self.dismissOnboarding()
        if self._prompt:
            return True
        if self._minimize_to_tray() and self._tray is not None:
            self._hide_to_tray()
            return True
        count = self.active_task_count()
        if count > 0:
            self.showWindow()
            if self._minimize_to_tray() and self._tray is None:
                self._show_prompt(
                    "close_no_tray",
                    "当前没有可用的系统托盘",
                    f"当前桌面没有可用的系统托盘，窗口不会转入后台运行。"
                    f"仍有 {count} 个任务正在运行或等待：可以保持窗口打开继续下载，"
                    f"或暂停任务并安全退出（队列会保留，下次启动可继续）。",
                    "暂停任务并退出",
                    "继续下载",
                )
            else:
                self._show_prompt(
                    "quit",
                    "仍有任务正在进行",
                    f"有 {count} 个任务正在运行或等待。关闭窗口将退出并暂停这些任务；"
                    f"队列与可恢复进度会保留，下次启动可继续或重试。",
                    "暂停任务并退出",
                    "取消",
                )
            return True
        self._finalize_quit()
        return True

    @Slot()
    def showWindow(self) -> None:
        self._clear_prompt()
        window = self._window
        if window is None:
            return
        try:
            state = window.windowState() if hasattr(window, "windowState") else Qt.WindowState.WindowNoState
            if state & Qt.WindowState.WindowMinimized:
                window.showNormal()
            else:
                window.show()
            window.raise_()
            if hasattr(window, "requestActivate"):
                window.requestActivate()
            elif hasattr(window, "activateWindow"):
                window.activateWindow()
        except Exception:
            pass
        self.stateChanged.emit()

    @Slot()
    def _on_tray_settings(self) -> None:
        self.showWindow()
        try:
            self._ctrl.openSettings()
        except Exception:
            pass

    def active_task_count(self) -> int:
        count = 0
        queue = self._queue
        if queue is not None and not getattr(queue, "closing", False):
            seen: set[str] = set()
            for tid, task in dict(getattr(queue, "tasks", {}) or {}).items():
                if isinstance(task, dict) and task.get("status") in ACTIVE_STATUSES:
                    seen.add(str(tid))
                    count += 1
            for tid in dict(getattr(queue, "active", {}) or {}):
                if str(tid) not in seen:
                    count += 1
        raw = getattr(self._ctrl, "_pan_tasks_raw", None)
        if isinstance(raw, dict):
            for task in raw.values():
                if isinstance(task, dict) and task.get("status") in ACTIVE_STATUSES:
                    count += 1
        for attr in ("_files_bridge", "_comic_bridge"):
            bridge = getattr(self._ctrl, attr, None)
            if bridge is not None and hasattr(bridge, "active_task_count"):
                try:
                    n = int(bridge.active_task_count())
                    if n > 0:
                        count += n
                except Exception:
                    pass
        return count

    # ------------------------------------------------------------------ prompt
    def _show_prompt(self, kind: str, title: str, text: str, confirm: str, cancel: str) -> None:
        self._prompt = {"kind": kind, "title": title, "text": text, "confirm": confirm, "cancel": cancel}
        self.promptChanged.emit()

    def _clear_prompt(self) -> None:
        if self._prompt:
            self._prompt = {}
            self.promptChanged.emit()

    @Slot()
    def requestQuit(self) -> None:
        """Explicit quit entry (tray menu / QML button)."""
        if self._exiting or self._shutdown_done:
            return
        count = self.active_task_count()
        if count > 0:
            self.showWindow()
            self._show_prompt(
                "quit",
                "退出前确认",
                f"有 {count} 个任务正在运行或等待。退出将暂停正在运行的任务并保留队列与可恢复进度，"
                f"下次启动可以继续或重试。",
                "暂停任务并退出",
                "取消",
            )
            return
        self._finalize_quit()

    @Slot()
    def confirmPrompt(self) -> None:
        kind = str(self._prompt.get("kind") or "")
        self._clear_prompt()
        if kind in {"quit", "close_no_tray"}:
            self._finalize_quit()

    @Slot()
    def cancelPrompt(self) -> None:
        self._clear_prompt()

    def _finalize_quit(self) -> None:
        """Explicit quit (tray/settings/close without tray): prompt already handled."""
        if self._exiting or self._exit_in_progress or self._shutdown_done:
            return
        self._exiting = True
        self._clear_prompt()
        self._shutdown(self._quit_wait_ms, reason="quit", allow_quit=True)

    @Slot()
    def ensure_shutdown(self) -> None:
        """Idempotent bounded shutdown hook for aboutToQuit, session end and tool modes.

        Never calls the quit callback (the application is already quitting).
        """
        if self._shutdown_done or self._exit_in_progress:
            self._release_desktop()
            return
        self._clear_prompt()
        self._shutdown(self._exit_wait_ms, reason="shutdown", allow_quit=False)

    def _pump_events(self) -> None:
        app = self._app or QGuiApplication.instance()
        if app is not None:
            try:
                app.processEvents()
            except Exception:
                pass

    def _shutdown(self, wait_ms: int, *, reason: str = "shutdown", allow_quit: bool = False) -> None:
        """Bounded, idempotent exit that persists running tasks as paused.

        Uses the existing queue.shutdown() -> worker.cancel() -> finished()
        path first (closing=True maps an acknowledged cancel to 'paused', a
        user cancel to 'cancelled' and a real result to 'completed').  Event
        delivery is pumped only inside the bounded window so a late outcome is
        still recorded before exit.  When a worker does not answer within the
        bound, the remaining running tasks are committed as paused (or
        cancelled when the user had already cancelled them) through
        queue.commit_task, active entries are dropped so late callbacks are
        ignored, and the queue lock is released.  Never blocks past the bound.
        """
        if self._shutdown_done or self._exit_in_progress:
            self._release_desktop()
            return
        if self._onboarding_visible:
            self.dismissOnboarding()
        self._shutdown_attempts += 1
        self._exit_in_progress = True
        self._exiting = True
        self._exit_reason = reason
        self._clear_prompt()
        started = time.monotonic()
        queue = self._queue
        forced: list[dict[str, str]] = []
        errors: list[str] = []
        stats: dict[str, Any] = {
            "reason": reason, "bounded_ms": int(max(0, wait_ms)),
            "active_before": [], "forced": forced, "timed_out": False,
            "save_failed": False, "errors": errors, "elapsed_ms": 0.0,
        }
        if queue is not None:
            stats["active_before"] = [str(t) for t in list(getattr(queue, "active", {}) or {})]
        try:
            self._ctrl.shutdown()
        except Exception as exc:  # keep persisting even if a subsystem failed to close
            errors.append(f"shutdown:{type(exc).__name__}")
            self._shutdown_done = True
            self._release_desktop()
        deadline = started + max(0, int(wait_ms)) / 1000.0
        engine = getattr(self._ctrl, "_engine", None)

        def busy() -> bool:
            if queue is not None and getattr(queue, "active", None):
                return True
            try:
                if engine is not None and bool(getattr(engine, "running", False)):
                    return True
            except Exception:
                pass
            return False

        # 1) Bounded wait: let the existing cancel path deliver its outcome.
        while busy():
            if time.monotonic() >= deadline:
                break
            self._pump_events()
            time.sleep(0.005)
        if queue is not None and getattr(queue, "active", None):
            stats["timed_out"] = True
            # 2) Force-persist whatever is still active after the bound.
            for tid in list(queue.active):
                task = queue.tasks.get(tid)
                if not isinstance(task, dict):
                    queue.active.pop(tid, None)
                    continue
                status = str(task.get("status") or "")
                updated: dict[str, Any] | None = None
                target = ""
                if status == "cancelling":
                    # The user had already cancelled this task: never resurrect it as paused.
                    updated = dict(task, status="cancelled", phase="", error="")
                    updated.pop("dashReady", None)
                    try:
                        queue.clear_checkpoint(updated)
                    except Exception:
                        pass
                    target = "cancelled"
                elif status in {"running", "queued"}:
                    label = "已暂停，可重新下载"
                    paused_label = getattr(queue, "paused_label", None)
                    if callable(paused_label):
                        try:
                            label = paused_label(task)
                        except Exception:
                            pass
                    updated = dict(task, status="paused", percent=0, phase=label)
                    target = "paused"
                try:
                    worker = (queue.active.get(tid) or (None,))[0]
                    if worker is not None and hasattr(worker, "completed"):
                        worker.completed.connect(
                            lambda outcome, _tid=str(tid): self._record_late_outcome(_tid, outcome))
                except Exception:
                    pass
                if updated is not None:
                    ok = False
                    try:
                        ok = bool(queue.commit_task(updated))
                    except Exception as exc:
                        errors.append(f"commit:{type(exc).__name__}")
                    if ok:
                        forced.append({"id": str(tid), "to": target})
                    else:
                        stats["save_failed"] = True
                    self._force_persisted_ids.add(str(tid))
                # Drop the active entry before returning: any late worker reply
                # after the bound is ignored by VideoQueue.finished().
                queue.active.pop(tid, None)
            for _ in range(3):
                self._pump_events()
            if not queue.active:
                try:
                    if queue.lock.isLocked():
                        queue.lock.unlock()
                except Exception:
                    pass
        elif queue is not None:
            # No active worker left: make sure no lock remains held.
            try:
                if not getattr(queue, "active", None) and queue.lock.isLocked():
                    queue.lock.unlock()
            except Exception:
                pass
        self._pump_events()
        if self._window is not None:
            try:
                self._window.hide()
            except Exception:
                pass
        self._release_desktop()
        stats["elapsed_ms"] = round((time.monotonic() - started) * 1000.0, 1)
        self._exit_stats = stats
        self._exit_log.append(stats)
        self.stateChanged.emit()
        if allow_quit:
            try:
                if self._quit_fn is not None:
                    self._quit_fn()
                elif self._app is not None:
                    self._app.quit()
            except Exception:
                pass

    # ----------------------------------------------------------- notifications
    def _more_pending(self, kind: str, task_id: str) -> bool:
        """True while the same batch still has queued/running tasks."""
        if kind == "video":
            queue = self._queue
            if queue is None or getattr(queue, "closing", False):
                return False
            for tid, task in dict(getattr(queue, "tasks", {}) or {}).items():
                if str(tid) == str(task_id) or not isinstance(task, dict):
                    continue
                if task.get("status") in ACTIVE_STATUSES:
                    return True
            active = getattr(queue, "active", None)
            if isinstance(active, dict):
                return any(str(tid) != str(task_id) for tid in active)
            return False
        if kind == "pan":
            raw = getattr(self._ctrl, "_pan_tasks_raw", None)
            if isinstance(raw, dict):
                for tid, task in raw.items():
                    if (str(tid) != str(task_id) and isinstance(task, dict)
                            and task.get("status") in ACTIVE_STATUSES):
                        return True
            for tid, status in self._pan_states.items():
                if str(tid) != str(task_id) and status in ACTIVE_STATUSES:
                    return True
        return False

    def _send_notification(self, title: str, body: str, meta: dict[str, Any]) -> None:
        if self._shutdown_done or self._exit_in_progress:
            return
        items = [item for item in (meta.get("items") or []) if isinstance(item, dict)]
        batch = meta.get("kind") == "batch"
        last = items[-1] if items else {}
        entry: dict[str, Any] = {
            "title": title,
            "body": body,
            "kind": "batch" if batch else str(last.get("kind") or "video"),
            "id": str(last.get("id") or ""),
            "channel": "disabled",
            "sent": False,
        }
        if batch:
            entry["ids"] = [str(item.get("id") or "") for item in items]
            entry["count"] = int(meta.get("count") or len(items))
            entry["failed"] = int(meta.get("failed") or 0)
        if self._notify_on_complete():
            sent = False
            if self._show_popup(title, body):
                entry["channel"] = "popup"
                sent = True
            if not sent and self._tray is not None:
                try:
                    sent = bool(self._tray.notify(title, body))
                except Exception:
                    sent = False
            if sent:
                if entry["channel"] != "popup":
                    entry["channel"] = "tray"
            else:
                entry["channel"] = "toast"
                try:
                    text = f"{title}：{body}" if batch else f"下载完成：{body}"
                    self._ctrl.toast.emit(text, "success")
                    sent = True
                except Exception:
                    sent = False
            entry["sent"] = sent
            if sent:
                self.notification_count += 1
        self.completion_log.append(entry)

    def _popup_theme(self) -> str:
        tier = str(getattr(self._ctrl, "themeTier", "") or "").lower()
        if tier == "night":
            return "dark"
        if tier == "contrast":
            return "contrast"
        return "light"

    def _show_popup(self, title: str, body: str) -> bool:
        """Show the single in-process Luma toast; False means use fallback."""
        if not self._custom_popup or self._shutdown_done or self._exit_in_progress:
            return False
        popup = self._popup
        if popup is None:
            try:
                if not bool(self._popup_available_fn()):
                    return False
                popup = (self._popup_factory() if self._popup_factory is not None
                         else toast_popup_module.ToastPopup())
                if popup is None:
                    return False
                signal = getattr(popup, "activated", None)
                if signal is not None:
                    signal.connect(self.showWindow)
                self._popup = popup
            except Exception:
                self._popup = None
                return False
        try:
            popup.show_message(title, body, theme=self._popup_theme())
            return True
        except Exception:
            return False

    def _deliver_completion(self, name: str, kind: str, task_id: str) -> None:
        notifier = getattr(self, "_notifier", None)
        if notifier is None:
            return
        item = {"name": name, "kind": kind, "id": task_id}
        notifier.submit(item, ok=True, more_pending=self._more_pending(kind, task_id))

    def _deliver_failure(self, name: str, kind: str, task_id: str) -> None:
        """Count a failed task only while a coalesced batch is open."""
        notifier = getattr(self, "_notifier", None)
        if notifier is None or not notifier.is_pending():
            return
        key = (kind, task_id)
        if key in self._failed_seen:
            return
        self._failed_seen.add(key)
        item = {"name": name, "kind": kind, "id": task_id}
        notifier.submit(item, ok=False, more_pending=self._more_pending(kind, task_id))

    def _record_late_outcome(self, task_id: str, outcome: Any) -> None:
        """Remember a worker reply that arrived after the bounded exit window.

        Only observed for diagnostics; the task state was already persisted and
        is never rewritten or published again.
        """
        kind = outcome.get("kind") if isinstance(outcome, dict) else ""
        self._timed_out_late_outcomes.append({
            "id": str(task_id), "outcome": str(kind or ""),
            "hadFile": bool(isinstance(outcome, dict) and outcome.get("path")),
        })

    def _on_video_task_removed(self, task_id: Any) -> None:
        tid = str(task_id or "")
        if tid:
            self._force_persisted_ids.discard(tid)

    def _on_video_task_changed(self, task: Any) -> None:
        self.activeTasksChanged.emit()
        if not isinstance(task, dict):
            return
        task_id = str(task.get("id") or "")
        status = task.get("status")
        if task_id and status in {"cancelling", "cancelled"} and not self._exit_in_progress:
            self._user_cancels.add(task_id)
        if task_id and task_id in self._force_persisted_ids:
            # The exit window ended while this task was active and a final state
            # was already persisted for it: a late reply after the window must
            # never republish or rewrite it.
            self._timed_out_late_outcomes.append({"id": task_id, "status": status,
                                                  "filePath": task.get("filePath")})
            return
        if self._shutdown_done or self._exit_in_progress:
            return
        if status == "failed":
            self._deliver_failure(str(task.get("name") or "视频任务"), "video", task_id)
            return
        if status != "completed":
            return
        if not task_id:
            return
        key = ("video", task_id)
        if key in self._completed_seen:
            return
        self._completed_seen.add(key)
        self._deliver_completion(str(task.get("name") or "视频任务"), "video", task_id)

    def _on_pan_event(self, event: str, data: Any) -> None:
        self.activeTasksChanged.emit()
        if self._shutdown_done or not isinstance(data, dict):
            return
        if event == "tasks":
            updates = data.get("updated") or []
        elif event == "progress":
            updates = data.get("items") or []
        else:
            return
        if not isinstance(updates, list):
            return
        for task in updates:
            if not isinstance(task, dict) or task.get("provider") == "video":
                continue
            task_id = task.get("id")
            status = task.get("status")
            if not task_id or not status:
                continue
            tid = str(task_id)
            key = ("pan", tid)
            before = self._pan_states.get(tid)
            self._pan_states[tid] = str(status)
            if status != "completed":
                if (status == "failed" and before in PAN_ACTIVE_STATUSES
                        and self._notifier is not None and self._notifier.is_pending()):
                    self._deliver_failure(str(task.get("name") or "网盘任务"), "pan", tid)
                continue
            if key in self._completed_seen:
                continue
            if before not in PAN_ACTIVE_STATUSES:
                continue
            self._completed_seen.add(key)
            self._deliver_completion(str(task.get("name") or "网盘任务"), "pan", tid)

    # ------------------------------------------------------------ theme & UI
    @Slot()
    def refreshSystemTheme(self) -> None:
        pref = str(self._store.get("theme") or "system").strip().lower()
        if pref != "system":
            return
        if str(getattr(self._ctrl, "themeTier", "")) == "contrast":
            return  # session-only contrast is not overridden by OS changes
        self._apply_effective_theme()

    @Slot(str)
    def setThemePreference(self, mode: str) -> bool:
        text = str(mode or "").strip().lower()
        if text == "night":
            text = "dark"
        elif text == "day":
            text = "light"
        if text == "contrast":
            try:
                self._ctrl.setThemeTier("contrast")
            except Exception:
                return False
            self.stateChanged.emit()
            return True
        if text not in {"system", "light", "dark"}:
            return False
        ok = self._persist("theme", text)
        if not ok:
            return False
        if text == "system":
            self._applying_theme = True
            try:
                tier = "night" if self._system_mode() == "dark" else "day"
                if str(getattr(self._ctrl, "themeTier", "")) != tier:
                    self._ctrl.setThemeTier(tier)
                if str(self._store.get("theme") or "") != "system":
                    self._store.set("theme", "system")
            finally:
                self._applying_theme = False
        else:
            self._applying_theme = True
            try:
                self._ctrl.setThemeTier("day" if text == "light" else "night")
                if str(self._store.get("theme") or "") != text:
                    self._store.set("theme", text)
            finally:
                self._applying_theme = False
        self.stateChanged.emit()
        return True

    @Slot(bool)
    def setMinimizeToTray(self, enabled: bool) -> bool:
        ok = self._persist("minimize_to_tray", bool(enabled))
        self.stateChanged.emit()
        return ok

    @Slot(bool)
    def setNotifyOnComplete(self, enabled: bool) -> bool:
        ok = self._persist("notify_on_complete", bool(enabled))
        self.stateChanged.emit()
        return ok

    @Slot(str)
    def setVideoDefaultOutput(self, mode: str) -> bool:
        key = str(mode or "").strip().lower()
        if key not in {"video", "audio", "cover"}:
            return False
        ok = self._persist("video_default_output", key)
        if ok and hasattr(self._ctrl, "_default_output_pref"):
            try:
                self._ctrl._default_output_pref = key
            except Exception:
                pass
        self.stateChanged.emit()
        return ok

    # ------------------------------------------------------------- directories
    def _valid_dir(self, folder: str) -> bool:
        if not folder:
            return False
        path = Path(folder)
        try:
            return path.is_absolute() and path.is_dir()
        except OSError:
            return False

    def _effective_default_dir(self) -> str:
        stored = str(self._store.get("default_download_dir") or "").strip()
        return stored if stored else system_download_dir()

    def _effective_video_dir(self) -> str:
        stored = str(self._store.get("video_download_dir") or "").strip()
        if stored and self._valid_dir(stored):
            return stored
        default = str(self._store.get("default_download_dir") or "").strip()
        return default if self._valid_dir(default) else system_download_dir()

    def _apply_directories(self) -> None:
        video_dir = self._effective_video_dir()
        try:
            current = str(self._ctrl.params.get("saveDirectory") or "")
            if video_dir and video_dir != current:
                self._ctrl.updateParams({"saveDirectory": video_dir})
        except Exception:
            pass
        from .pan_parity import sync_engine_directory
        sync_engine_directory(getattr(self._ctrl, "_engine", None), self._store, system_download_dir())

    @Slot(str, str, result=bool)
    def setDownloadDirectory(self, target: str, folder: str) -> bool:
        lane = "video" if str(target) == "video" else "default"
        value = str(folder or "").strip()
        if lane == "video" and not value:
            if not self._persist("video_download_dir", ""):
                return False
            self._directory_error = ""
            self._apply_directories()
            self.stateChanged.emit()
            return True
        if not self._valid_dir(value):
            self._directory_error = (
                "视频独立目录请选择已存在的绝对目录；留空则跟随全局。"
                if lane == "video"
                else "请选择已存在的绝对目录，默认下载目录不能是文件。"
            )
            try:
                self._ctrl.toast.emit(self._directory_error, "warning")
            except Exception:
                pass
            self.stateChanged.emit()
            return False
        key = "video_download_dir" if lane == "video" else "default_download_dir"
        if not self._persist(key, value):
            return False
        self._directory_error = ""
        self._apply_directories()
        self.stateChanged.emit()
        return True

    @Slot(str)
    def chooseDirectory(self, target: str) -> None:
        lane = "video" if str(target) == "video" else "default"
        title = "选择视频独立默认目录" if lane == "video" else "选择默认下载目录"
        initial = (str(self._store.get("video_download_dir") or "").strip() or self._effective_default_dir()) \
            if lane == "video" else self._effective_default_dir()
        try:
            if self._directory_chooser is not None:
                folder = self._directory_chooser(title, initial)
            else:
                folder = QFileDialog.getExistingDirectory(self._window, title, initial)
        except Exception:
            folder = ""
        if folder:
            self.setDownloadDirectory(lane, str(folder))

    @Slot(str)
    def resetDirectory(self, target: str) -> None:
        lane = "video" if str(target) == "video" else "default"
        if lane == "video":
            self.setDownloadDirectory("video", "")
            return
        fallback = system_download_dir()
        if not self._valid_dir(fallback):
            self._directory_error = "未找到系统默认下载目录，请手动选择已存在的绝对目录。"
            self.stateChanged.emit()
            return
        self.setDownloadDirectory("default", fallback)

    # ----------------------------------------------------------------- hotkey
    @Slot(bool)
    def setHotkeyEnabled(self, enabled: bool) -> bool:
        flag = bool(enabled)
        if flag and self._hotkey is None:
            self._hotkey_error = "全局快捷键仅支持 Windows"
            self._persist("hotkey_enabled", False)
            try:
                self._ctrl.toast.emit(self._hotkey_error, "warning")
            except Exception:
                pass
            self.stateChanged.emit()
            return False
        if not self._persist("hotkey_enabled", flag):
            return False
        if flag:
            if not self._register_hotkey(str(self._store.get("hotkey") or "")):
                try:
                    self._ctrl.toast.emit(f"全局快捷键未生效：{self._hotkey_error}", "warning")
                except Exception:
                    pass
        else:
            if self._hotkey is not None:
                self._hotkey_released = True
                self._hotkey_registered = False
                try:
                    self._hotkey.unregister()
                except Exception:
                    pass
            self._hotkey_error = ""
        self.stateChanged.emit()
        return True

    @Slot(str, result=bool)
    def setHotkey(self, text: str) -> bool:
        raw = str(text or "").strip()
        try:
            hotkey_module.parse_sequence(raw)
        except ValueError as error:
            self._hotkey_error = str(error)
            self.stateChanged.emit()
            return False
        old = str(self._store.get("hotkey") or "")
        if raw == old:
            self._hotkey_error = ""
            self.stateChanged.emit()
            return True
        enabled = bool(self._store.get("hotkey_enabled"))
        if enabled and self._hotkey is not None:
            self._hotkey_released = False
            try:
                ok = bool(self._hotkey.register(raw))
            except Exception:
                ok = False
            if not ok:
                error = str(getattr(self._hotkey, "error", "") or "全局快捷键注册失败")
                # Restore the previous working combination and keep the old value.
                try:
                    restored = bool(self._hotkey.register(old))
                except Exception:
                    restored = False
                self._hotkey_registered = restored
                self._hotkey_error = error
                self.stateChanged.emit()
                return False
            self._hotkey_registered = True
        if not self._persist("hotkey", raw):
            return False
        self._hotkey_error = ""
        self.stateChanged.emit()
        return True

    # ------------------------------------------------------------- properties
    @Property(bool, notify=stateChanged)
    def trayAvailable(self) -> bool:
        return bool(self._tray_available)

    @Property(bool, notify=stateChanged)
    def minimizeToTray(self) -> bool:
        return bool(self._store.get("minimize_to_tray"))

    @Property(bool, notify=stateChanged)
    def notifyOnComplete(self) -> bool:
        return bool(self._store.get("notify_on_complete"))

    @Property(str, notify=stateChanged)
    def hotkey(self) -> str:
        return str(self._store.get("hotkey") or "")

    @Property(bool, notify=stateChanged)
    def hotkeyEnabled(self) -> bool:
        return bool(self._store.get("hotkey_enabled"))

    @Property(bool, notify=stateChanged)
    def hotkeyRegistered(self) -> bool:
        return bool(self._hotkey_registered)

    @Property(bool, notify=stateChanged)
    def hotkeySupported(self) -> bool:
        try:
            return bool(self._hotkey_supported_fn())
        except Exception:
            return False

    @Property(str, notify=stateChanged)
    def hotkeyError(self) -> str:
        return str(self._hotkey_error or "")

    @Property(str, notify=stateChanged)
    def themePreference(self) -> str:
        if str(getattr(self._ctrl, "themeTier", "")) == "contrast":
            return "contrast"
        pref = str(self._store.get("theme") or "system").strip().lower()
        return pref if pref in {"system", "light", "dark"} else "system"

    @Property(str, notify=stateChanged)
    def defaultDownloadDir(self) -> str:
        return self._effective_default_dir()

    @Property(str, notify=stateChanged)
    def videoDownloadDir(self) -> str:
        return str(self._store.get("video_download_dir") or "").strip()

    @Property(str, notify=stateChanged)
    def videoDownloadDirDisplay(self) -> str:
        stored = self.videoDownloadDir
        return stored if stored else "跟随全局默认目录"

    @Property(str, notify=stateChanged)
    def videoDefaultOutput(self) -> str:
        value = str(self._store.get("video_default_output") or "video").strip().lower()
        return value if value in {"video", "audio", "cover"} else "video"

    @Property(str, notify=stateChanged)
    def directoryError(self) -> str:
        return str(self._directory_error or "")

    @Property(str, notify=stateChanged)
    def settingsError(self) -> str:
        return str(self._settings_error or "")

    @Property(int, notify=activeTasksChanged)
    def activeTaskCount(self) -> int:
        return self.active_task_count()

    @Property(bool, notify=promptChanged)
    def promptVisible(self) -> bool:
        return bool(self._prompt)

    @Property(str, notify=promptChanged)
    def promptKind(self) -> str:
        return str(self._prompt.get("kind") or "")

    @Property(str, notify=promptChanged)
    def promptTitle(self) -> str:
        return str(self._prompt.get("title") or "")

    @Property(str, notify=promptChanged)
    def promptText(self) -> str:
        return str(self._prompt.get("text") or "")

    @Property(str, notify=promptChanged)
    def promptConfirmLabel(self) -> str:
        return str(self._prompt.get("confirm") or "确定")

    @Property(str, notify=promptChanged)
    def promptCancelLabel(self) -> str:
        return str(self._prompt.get("cancel") or "取消")

    @Property(str, constant=True)
    def versionText(self) -> str:
        return f"版本 {VERSION} · {RELEASE_LABEL}"

    @Property("QVariantList", constant=True)
    def aboutComponents(self) -> list[dict[str, str]]:
        return [
            {"name": str(name), "license": str(license_name), "purpose": str(purpose)}
            for name, license_name, purpose in ABOUT_COMPONENTS
        ]

    @Property(str, constant=True)
    def aboutNotice(self) -> str:
        return str(ABOUT_NOTICE)

    # ------------------------------------------------- unified extended prefs
    @Property("QVariantMap", notify=stateChanged)
    def prefs(self) -> dict[str, Any]:
        return dict(self._store._values)

    @Slot(str, result="QVariant")
    def getPref(self, key: str) -> Any:
        return self._store.get(str(key or ""))

    @Slot(str, "QVariant", result=bool)
    def setPref(self, key: str, value: Any) -> bool:
        k = str(key or "").strip()
        if not k:
            return False
        ok = self._persist(k, value)
        self.stateChanged.emit()
        return ok

    @Property(str, notify=stateChanged)
    def denoStatusText(self) -> str:
        import shutil
        if shutil.which("deno"):
            return "已检测到系统 Deno 运行时，YouTube 解析可直接调用。"
        if shutil.which("node"):
            return "已检测到电脑上的 Node.js，无需另外下载 Deno。"
        bundled = Path(__file__).resolve().parents[2] / ".tools" / "bin" / "deno.exe"
        if bundled.is_file():
            return "已检测到随包内置的 Deno 组件，YouTube 解析可直接使用。"
        return "未检测到 Deno 或 Node.js；首次解析 YouTube 高清视频时可能需要此组件。"

    @Property(bool, notify=stateChanged)
    def coreUpdateBusy(self) -> bool:
        return bool(self._core_update_busy)

    @Property(str, notify=stateChanged)
    def coreUpdateMessage(self) -> str:
        return self._core_update_message

    def _current_core_version(self) -> str:
        from .. import core_update
        base = Path(str(getattr(self._ctrl, "_data_dir", "") or self._store.path.parent))
        active = base / "core_update"
        if active.is_dir():
            ver = core_update.dir_version(active)
            if ver:
                return ver
        try:
            import yt_dlp
            return str(getattr(yt_dlp.version, "__version__", "") or "")
        except Exception:
            return ""

    @Slot(result=bool)
    def checkCoreUpdate(self) -> bool:
        return self.startCoreUpdateCheck(auto_download=None)

    def startCoreUpdateCheck(
        self,
        *,
        auto_download: bool | None = None,
        fetch_json=None,
        fetch_bytes=None,
        background: bool = True,
    ) -> bool:
        if self._core_update_busy:
            return False
        channel = str(self._store.get("core_update_channel") or "stable")
        do_download = bool(self._store.get("core_auto_download")) if auto_download is None else bool(auto_download)
        base = Path(str(getattr(self._ctrl, "_data_dir", "") or self._store.path.parent))
        current = self._current_core_version()
        self._core_update_busy = True
        self._core_update_message = "正在检查解析内核更新…"
        self.stateChanged.emit()

        def _finish(msg: str) -> None:
            self._core_update_busy = False
            self._core_update_message = msg
            try:
                if hasattr(self._ctrl, "refreshRuntimeDiagnostics"):
                    self._ctrl.refreshRuntimeDiagnostics()
            except Exception:
                pass
            self.stateChanged.emit()

        def _worker() -> None:
            from .. import core_update
            try:
                proxy = core_update.resolve_proxy_from_settings(self._store)
                res = core_update.check_remote_update(current, channel=channel, proxy=proxy, fetch_json=fetch_json)
                msg = str(res.get("message") or "")
                wheels = res.get("wheels") or []
                if res.get("ok") and res.get("available") and do_download and wheels:
                    manifest = core_update.download_and_stage(base, wheels, proxy=proxy, fetch_bytes=fetch_bytes)
                    staged_ver = str(manifest.get("version") or res.get("latest") or "")
                    msg = f"已下载校验新内核 {staged_ver}，重启软件后生效。"
            except Exception as exc:
                msg = f"解析内核更新失败：{type(exc).__name__}"
            if background:
                QTimer.singleShot(0, self, lambda m=msg: _finish(m))
            else:
                _finish(msg)

        if background:
            import threading
            t = threading.Thread(target=_worker, name="luma-core-update", daemon=True)
            t.start()
        else:
            _worker()
        return True

    def maybeAutoCheckCoreUpdate(self, *, fetch_json=None, fetch_bytes=None, background: bool = True) -> bool:
        """Run one startup core check only when ``core_check_on_start`` is enabled."""
        if self._core_auto_checked:
            return False
        if not bool(self._store.get("core_check_on_start")):
            return False
        self._core_auto_checked = True
        return self.startCoreUpdateCheck(
            auto_download=None,
            fetch_json=fetch_json,
            fetch_bytes=fetch_bytes,
            background=background,
        )

    @Slot(result=str)
    def resetCoreToBuiltin(self) -> str:
        try:
            from .. import core_update
            base = Path(str(getattr(self._ctrl, "_data_dir", "") or self._store.path.parent))
            core_update.request_reset(base)
            self._core_update_message = "已标记恢复内置解析内核，重启软件后生效。"
            if hasattr(self._ctrl, "refreshRuntimeDiagnostics"):
                self._ctrl.refreshRuntimeDiagnostics()
            self.stateChanged.emit()
            return self._core_update_message
        except Exception as exc:
            return f"恢复内置内核失败：{type(exc).__name__}"

    @Slot()
    def openDataFolder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        target = Path(str(getattr(self._ctrl, "_data_dir", "") or self._store.path.parent))
        if target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    @Slot()
    def reopenOnboarding(self) -> None:
        self._onboarding_visible = True
        self.stateChanged.emit()


class RewardImageProvider(QQuickImageProvider):
    """Serves the locally bundled reward image to QML (empty when none)."""

    def __init__(self, desktop: "DesktopController") -> None:
        super().__init__(QQuickImageProvider.ImageType.Pixmap)
        self._desktop = desktop

    def requestPixmap(self, request_id: str, size: Any, requested_size: Any) -> QPixmap:
        pixmap = None
        try:
            pixmap = self._desktop.reward_pixmap()
        except Exception:
            pixmap = None
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            return pixmap
        return QPixmap()
