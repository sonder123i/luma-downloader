"""Entry point for `python -m link_downloader --next-ui` (Optical Media Workbench)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QFontDatabase
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtWidgets import QApplication

from ..brand import PRODUCT, configure_brand
from ..diagnostics import run_with_recovery
from .controller import RealStageController, default_data_dir
from .desktop_parity import DesktopController, RewardImageProvider, SingleInstanceGuard
from .image_provider import StageImageProvider
from .win_frame import WinFrameController

QML_MAIN_PATH = Path(__file__).resolve().parent / "qml" / "Main.qml"

_WINDOWS_FONTS = (
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/msyhbd.ttc"),
    Path("C:/Windows/Fonts/seguisym.ttf"),
)


def _register_cjk_fonts_if_needed() -> None:
    if not QFontDatabase.families():
        for fp in _WINDOWS_FONTS:
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))


def apply_windows_caption_theme(window: QQuickWindow, theme_tier: str) -> bool:
    """Sync the native Windows title bar with Luma's day/night/contrast surface.

    Uses Windows DWM attributes (no frameless hacks), preserving native Snap
    Layouts, shadows, resize handles, DPI scaling and animations.  Returns False
    silently on non-Windows platforms or offscreen runs.
    """
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM", "windows").lower() == "offscreen":
        return False
    try:
        import ctypes
        hwnd = int(window.winId())
        if not hwnd:
            return False
        dwmapi = ctypes.windll.dwmapi
        is_day = (theme_tier == "day")
        is_contrast = (theme_tier == "contrast")
        dark = ctypes.c_int(0 if is_day else 1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win10 2004+/Win11, 19 on older Win10)
        hr = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        if hr != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark))
        # DWMWA_CAPTION_COLOR (35), DWMWA_TEXT_COLOR (36), DWMWA_BORDER_COLOR (34) — Win11+
        caption = ctypes.c_uint(0x00FFFFFF if is_day else 0x00000000)
        text_col = ctypes.c_uint(0x00414141 if is_day else (0x00FFFFFF if is_contrast else 0x00A8A8A8))
        # 0xFFFFFFFE == DWMWA_COLOR_NONE (remove harsh 1px seam between bar and app)
        border = ctypes.c_uint(0x00FFFFFF if is_contrast else 0xFFFFFFFE)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_col), ctypes.sizeof(text_col))
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), ctypes.sizeof(border))
        return True
    except Exception:
        return False


def create_production_engine(
    *,
    data_dir: Path | None = None,
    start_engine: bool = True,
    enable_preview_jobs: bool = True,
    forced_render_tier: str = "",
    theme_tier: str = "",
    width: int = 1200,
    height: int = 880,
    hide_offscreen_window: bool = False,
    video_queue: Any = None,
    settings_store: Any = None,
    desktop_options: dict[str, Any] | None = None,
) -> tuple[QQmlApplicationEngine, RealStageController, QQuickWindow, StageImageProvider, list[str]]:
    configure_brand(QApplication.instance())
    provider = StageImageProvider()
    ctrl = RealStageController(
        data_dir=data_dir,
        settings_store=settings_store,
        video_queue=video_queue,
        image_provider=provider,
        enable_preview_jobs=enable_preview_jobs,
        start_engine=start_engine,
        forced_render_tier=forced_render_tier,
    )
    if theme_tier:
        ctrl.setThemeTier(theme_tier)

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.addImageProvider("stage", provider)
    engine.rootContext().setContextProperty("stage", ctrl)
    from .comic_bridge import ComicBridge
    comic_bridge = ComicBridge(data_dir=data_dir if data_dir is not None else getattr(ctrl, "_data_dir", None), settings=getattr(ctrl, "_settings", None))
    ctrl._comic_bridge = comic_bridge
    engine.rootContext().setContextProperty("comic", comic_bridge)
    from link_downloader.downloads.bridge import DownloadBridge
    files_bridge = DownloadBridge(data_dir=data_dir if data_dir is not None else getattr(ctrl, "_data_dir", None), settings=getattr(ctrl, "_settings", None))
    ctrl._files_bridge = files_bridge
    engine.rootContext().setContextProperty("files", files_bridge)
    if getattr(ctrl, "_extension", None) is not None:
        files_bridge.attach_inbox(ctrl._extension)
    # S01–S08 unified resource library / bookshelf / subscriptions / automation bridge.
    smart_bridge = ctrl.smartBridge
    engine.rootContext().setContextProperty("smart", smart_bridge)
    smart_bridge.toast.connect(lambda msg, level="info": ctrl.toast.emit(msg, level))
    # v0.6 zero-cloud LAN collaboration bridge (disabled by default until user starts it).
    from .lan_bridge import LanSyncBridge
    raw_lan_base = data_dir if data_dir is not None else getattr(ctrl, "_data_dir", None)
    lan_recv = Path(raw_lan_base or (Path.home() / ".luma")) / "lan-received"
    lan_bridge = LanSyncBridge(receive_dir=lan_recv)
    ctrl._lan_bridge = lan_bridge
    def _on_lan_handoff(links, mode):
        if hasattr(ctrl, "appendMixedText"):
            ctrl.appendMixedText("\n".join(links))
        mode_label = {"video": "视频", "audio": "音频", "comic": "漫画", "files": "文件"}.get(str(mode), "自动")
        ctrl.toast.emit(f"已接收 {len(links)} 条局域网接力链接（建议模式：{mode_label}），请确认后下载。", "info")

    lan_bridge.handoffAccepted.connect(_on_lan_handoff)
    engine.rootContext().setContextProperty("lan", lan_bridge)
    app_inst = QApplication.instance()
    if app_inst is not None:
        app_inst.aboutToQuit.connect(lan_bridge.stopServer)
    desktop = DesktopController(
        ctrl,
        app=QApplication.instance(),
        **(desktop_options or {}),
    )
    win_frame = WinFrameController()
    engine.rootContext().setContextProperty("desktop", desktop)
    engine.rootContext().setContextProperty("winFrame", win_frame)
    engine.addImageProvider("desktopReward", RewardImageProvider(desktop))
    engine.load(QUrl.fromLocalFile(str(QML_MAIN_PATH)))

    if not engine.rootObjects():
        raise RuntimeError(f"Failed to load {QML_MAIN_PATH}: {warnings}")

    root_obj = engine.rootObjects()[0]
    assert isinstance(root_obj, QQuickWindow)
    desktop.attach_window(root_obj)
    try:
        engine._luma_desktop = desktop
        engine._luma_win_frame = win_frame
    except Exception:
        pass
    # Let Qt know the window has zero native frame margins BEFORE creating the
    # HWND/swapchain so QQuickWindow always paints 100% of the client rect
    # (prevents the 16px right / 39px bottom unpainted black L-border).
    if win_frame.is_supported():
        root_obj.setFlag(Qt.WindowType.FramelessWindowHint, True)
    root_obj.resize(width, height)
    if hide_offscreen_window and os.environ.get("QT_QPA_PLATFORM", "windows") != "offscreen":
        root_obj.setPosition(-20000, -20000)

    def _on_sg_init() -> None:
        api = root_obj.rendererInterface().graphicsApi()
        ctrl.notify_detected_graphics_api(api.name if hasattr(api, "name") else str(api))

    root_obj.sceneGraphInitialized.connect(_on_sg_init)

    def _sync_caption(*_args) -> None:
        if not win_frame.active:
            if not win_frame.attach(QApplication.instance(), root_obj, ctrl.themeTier):
                if root_obj.flags() & Qt.WindowType.FramelessWindowHint:
                    root_obj.setFlag(Qt.WindowType.FramelessWindowHint, False)
                apply_windows_caption_theme(root_obj, ctrl.themeTier)
        else:
            win_frame.apply_theme(ctrl.themeTier)

    ctrl.themeTierChanged.connect(_sync_caption)
    root_obj.visibleChanged.connect(_sync_caption)
    root_obj.sceneGraphInitialized.connect(_sync_caption)
    _sync_caption()
    return engine, ctrl, root_obj, provider, warnings


def run_next_ui(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{PRODUCT} · 微光下载器工作台")
    parser.add_argument("--next-ui", action="store_true", help="Accepted opt-in launcher flag")
    parser.add_argument("--data-dir", default="", help="Override isolated app data dir")
    parser.add_argument("--extension-id", default="", help="Accept browser previews from this extension")
    parser.add_argument("--render-tier", default=os.environ.get("LINK_RENDER_TIER", ""))
    parser.add_argument("--theme", default="")
    parser.add_argument("--no-engine", action="store_true")
    parser.add_argument("--route", default="")
    parser.add_argument("--grab", default="")
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--height", type=int, default=880)
    parser.add_argument("--quit-after-ms", type=int, default=0)
    args = parser.parse_args(argv)

    # The Windows bundle ships Controls.Basic, not Qt's native Windows style.
    # Select it before QApplication and QML imports, including shortcut launches.
    if (sys.platform == "win32" or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen") and not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"

    app = QApplication.instance() or QApplication(sys.argv[:1])
    _register_cjk_fonts_if_needed()
    root = Path(args.data_dir) if args.data_dir else default_data_dir()
    guard: SingleInstanceGuard | None = None
    if not (args.grab or args.quit_after_ms):
        guard = SingleInstanceGuard(root)
        if not guard.try_start():
            print("微光下载器工作台已在运行，已唤回现有窗口。")
            return 0
    try:
        return run_with_recovery(root, "workbench", lambda: _run_workbench(app, args, root, guard))
    finally:
        if guard is not None:
            guard.close()


def _desktop_options_for(root: Path, tool_mode: bool, app: Any) -> dict[str, Any]:
    """Desktop bridge options per launch mode.

    * Tool modes (--grab / --quit-after-ms) are non-interactive: no real tray,
      no real global hotkey, no onboarding.
    * Interactive launches show the first-run guide only for a brand-new profile
      (no settings.json yet).  Existing profiles and non-interactive modes are
      never interrupted; the classic first_run_done key is shared.
    """
    if tool_mode:
        return {
            "tray_available": lambda: False,
            "hotkey_supported": lambda: False,
            "onboarding_enabled": False,
            "quit_fn": app.quit,
        }
    return {
        "onboarding_enabled": True,
        "onboarding_fresh": not (Path(root) / "settings.json").exists(),
    }


def _run_workbench(app, args, root, guard: SingleInstanceGuard | None = None):
    t0 = time.perf_counter()
    # Tool modes (--grab / --quit-after-ms) are non-interactive: never create a
    # real system tray icon or register a real global hotkey during them.
    tool_mode = bool(args.grab or args.quit_after_ms)
    desktop_options = _desktop_options_for(root, tool_mode, app)
    engine, ctrl, win, provider, warnings = create_production_engine(
        data_dir=root,
        start_engine=not args.no_engine,
        forced_render_tier=args.render_tier,
        theme_tier=args.theme,
        width=args.width,
        height=args.height,
        hide_offscreen_window=tool_mode,
        desktop_options=desktop_options,
    )
    desktop = getattr(engine, "_luma_desktop", None)
    if desktop is not None and hasattr(ctrl, "updater"):
        ctrl.updater._quit_fn = desktop._finalize_quit
    if desktop is not None and guard is not None:
        desktop.bind_instance_guard(guard)
    if args.route:
        ctrl.navigate(args.route)
    if args.extension_id:
        ctrl.enable_extension(args.extension_id)
    if desktop is not None:
        app.aboutToQuit.connect(desktop.ensure_shutdown)
    else:
        app.aboutToQuit.connect(ctrl.shutdown)

    startup_ms = (time.perf_counter() - t0) * 1000.0
    if args.grab:
        for _ in range(30):
            app.processEvents()
            time.sleep(0.01)
        api = win.rendererInterface().graphicsApi()
        api_name = api.name if hasattr(api, "name") else str(api)
        ctrl.notify_detected_graphics_api(api_name)
        for _ in range(12):
            app.processEvents()
            time.sleep(0.01)
        out = Path(args.grab)
        out.parent.mkdir(parents=True, exist_ok=True)
        ok = win.grabWindow().save(str(out))
        print(f"NEXT_UI_GRAB ok={ok} api={api_name} tier={ctrl.renderTier} startup_ms={startup_ms:.1f} warnings={len(warnings)}")
        if warnings:
            print("QML_WARNINGS:", warnings)
        if desktop is not None:
            desktop.ensure_shutdown()
        else:
            ctrl.shutdown()
        win.close()
        return 0 if ok and not warnings else 1

    if args.quit_after_ms > 0:
        QTimer.singleShot(args.quit_after_ms, app.quit)
    elif desktop is not None and not tool_mode and not args.no_engine:
        from .updater_bridge import clean_stale_downloads
        upd = getattr(ctrl, "updater", None)
        if upd is not None and hasattr(upd, "_download_dir"):
            clean_stale_downloads(upd._download_dir)
        QTimer.singleShot(4000, desktop, desktop.maybeAutoCheckCoreUpdate)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(run_next_ui())
