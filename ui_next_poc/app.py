"""Standalone runnable launcher for Optical Media Workbench PySide6 + Qt 6 QML prototype (P3)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

from .image_provider import MockImageProvider
from .mock_controller import MockStageController

QML_MAIN_PATH = Path(__file__).resolve().parent / "qml" / "Main.qml"

_WINDOWS_FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/msyhbd.ttc"),
    Path("C:/Windows/Fonts/seguisym.ttf"),
    Path("C:/Windows/Fonts/seguiemj.ttf"),
)


def register_cjk_fonts_if_needed() -> int:
    """Explicitly load Windows system CJK fonts for offscreen rendering if font db is empty."""
    added = 0
    if not QFontDatabase.families():
        for font_path in _WINDOWS_FONT_CANDIDATES:
            if font_path.exists():
                fid = QFontDatabase.addApplicationFont(str(font_path))
                if fid >= 0:
                    added += 1
    return added


def create_engine(
    *,
    fixture: str = "bili-parts",
    forced_render_tier: str = "",
    initial_route: str = "",
    theme_tier: str = "",
    width: int = 1200,
    height: int = 880,
    hide_offscreen_window: bool = False,
) -> tuple[QQmlApplicationEngine, MockStageController, QQuickWindow, list[str]]:
    controller = MockStageController(initial_fixture=fixture, forced_render_tier=forced_render_tier)
    if theme_tier:
        controller.setThemeTier(theme_tier)
    if initial_route:
        controller.navigate(initial_route)

    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.addImageProvider("stage", MockImageProvider())
    engine.rootContext().setContextProperty("stage", controller)
    engine.load(QUrl.fromLocalFile(str(QML_MAIN_PATH)))

    if not engine.rootObjects():
        raise RuntimeError(f"Failed to load {QML_MAIN_PATH}: {warnings}")

    root_obj = engine.rootObjects()[0]
    assert isinstance(root_obj, QQuickWindow)
    root_obj.resize(width, height)
    if hide_offscreen_window and os.environ.get("QT_QPA_PLATFORM", "windows") != "offscreen":
        root_obj.setPosition(-20000, -20000)

    def _on_sg_init() -> None:
        api = root_obj.rendererInterface().graphicsApi()
        api_name = api.name if hasattr(api, "name") else str(api)
        controller.notify_detected_graphics_api(api_name)

    root_obj.sceneGraphInitialized.connect(_on_sg_init)
    return engine, controller, root_obj, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Optical Media Workbench QML Prototype")
    parser.add_argument("--fixture", default="bili-parts")
    parser.add_argument("--route", default="")
    parser.add_argument("--theme", default="")
    parser.add_argument("--render-tier", default=os.environ.get("LINK_RENDER_TIER", ""))
    parser.add_argument("--width", type=int, default=1200)
    parser.add_argument("--height", type=int, default=880)
    parser.add_argument("--dock-expanded", action="store_true")
    parser.add_argument("--inspector", action="store_true")
    parser.add_argument("--island", action="store_true")
    parser.add_argument("--clipboard-demo", action="store_true")
    parser.add_argument("--grab", default="", help="Save frame PNG and exit cleanly")
    parser.add_argument("--quit-after-ms", type=int, default=0)
    args = parser.parse_args(argv)

    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen" and not os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"

    t0 = time.perf_counter()
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    register_cjk_fonts_if_needed()

    engine, controller, window, warnings = create_engine(
        fixture=args.fixture,
        forced_render_tier=args.render_tier,
        initial_route=args.route,
        theme_tier=args.theme,
        width=args.width,
        height=args.height,
        hide_offscreen_window=bool(args.grab or args.quit_after_ms),
    )

    if args.dock_expanded:
        controller.commandDockExpanded = True
    if args.inspector:
        controller.setInspectorOpen(True)
    if args.island:
        controller.setIslandExpanded(True)
    if args.clipboard_demo:
        controller.set_mock_clipboard_text("bilibili.com/video/BV0000000001 提取码 mock88", "1 条链接 · bilibili.com", 1)

    startup_ms = (time.perf_counter() - t0) * 1000.0

    # Process initial layout/render frames before capture
    for _ in range(35):
        app.processEvents()
        time.sleep(0.01)

    api_enum = window.rendererInterface().graphicsApi()
    api_name = api_enum.name if hasattr(api_enum, "name") else str(api_enum)
    controller.notify_detected_graphics_api(api_name)

    for _ in range(15):
        app.processEvents()
        time.sleep(0.01)

    if args.grab:
        grab_path = Path(args.grab)
        grab_path.parent.mkdir(parents=True, exist_ok=True)
        img = window.grabWindow()
        ok = img.save(str(grab_path))
        print(
            f"GRAB ok={ok} path={grab_path} size={img.width()}x{img.height()} "
            f"api={api_name} tier={controller.renderTier} theme={controller.themeTier} "
            f"startup_ms={startup_ms:.1f} warnings={len(warnings)}"
        )
        if warnings:
            print("QML_WARNINGS:", warnings)
        window.close()
        return 0 if ok and not warnings else 1

    if args.quit_after_ms > 0:
        QTimer.singleShot(args.quit_after_ms, app.quit)

    rc = app.exec()
    if warnings:
        print("QML_WARNINGS:", warnings)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
