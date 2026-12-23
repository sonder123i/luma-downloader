"""Start the real main window from an unpacked bundle with redirected data dirs.

Run with the bundled interpreter, cwd at the bundle root, and
``QT_QPA_PLATFORM=windows`` so the qwindows platform plugin is exercised. The
window is never shown; ``winId()`` still forces a native window to be created.
``QStandardPaths`` is redirected to a scratch directory so the user's real
``%LOCALAPPDATA%\\LinkDownloadDesktop`` is untouched.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QStandardPaths, Qt, qVersion
from PySide6.QtWidgets import QApplication


def main(argv):
    data_dir = Path(argv[1]).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    report_path = Path(argv[2]).resolve()

    original = QStandardPaths.writableLocation
    redirected = (
        QStandardPaths.StandardLocation.AppLocalDataLocation,
        QStandardPaths.StandardLocation.AppDataLocation,
    )
    QStandardPaths.writableLocation = staticmethod(
        lambda location: str(data_dir) if location in redirected else original(location)
    )

    from link_downloader.__main__ import VideoWindow

    app = QApplication([])
    app.setApplicationName("LinkDownloadDesktop")
    window = VideoWindow()
    # "Show" without mapping a real window: showEvent reaches the pages (which is
    # what starts pan-engine) but nothing appears on the user's desktop.
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    window.show()
    app.processEvents()
    handle = int(window.winId())

    report = {
        "platform": app.platformName(),
        "qt": qVersion(),
        "plugin_dir": QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath),
        "native_handle": handle,
        "tabs": [window.tabs.tabText(index) for index in range(window.tabs.count())],
        "data_dir": str(data_dir),
        "queue_writable": window.video_queue.writable,
        "history_available": window.history.available,
        "worker_program": window.job.process.program(),
        "worker_arguments": window.job.process.arguments(),
        "worker_cwd": window.job.process.workingDirectory(),
        "pan_binary": str(window.pan.engine.process.program() or ""),
    }

    # Opening the cloud tab starts pan-engine through the normal UI path.
    window.tabs.setCurrentIndex(2)
    app.processEvents()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not window.pan.engine.online:
        app.processEvents()
        time.sleep(0.05)
    report["pan_online"] = window.pan.engine.online
    report["pan_data_dir"] = str(window.pan.engine.data_dir)
    report["pan_program"] = window.pan.engine.process.program()

    # Closing the window can intentionally leave the tray and engine alive.
    # Exercise the actual Exit command on builds with a tray.
    getattr(window, "quit_app", window.close)()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and window.isVisible():
        app.processEvents()
        time.sleep(0.05)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and window.pan.engine.running:
        app.processEvents()
        time.sleep(0.05)
    report["pan_stopped"] = not window.pan.engine.running
    report["data_entries"] = sorted(path.name for path in data_dir.iterdir())

    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
