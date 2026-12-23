"""Environment isolation performed BEFORE PySide6 is imported.

Every user-writable location (user profile, AppData, TEMP, XDG dirs, Qt
config/cache, default Downloads) is redirected below the given run base under
``<repo>/.tmp/parity127/独立成品验收套件/work/``.  The real desktop, the real
user ``Downloads`` and the real AppData are never addressed.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GROUP_WORK = ROOT / ".tmp" / "parity127" / "独立成品验收套件" / "work"
SUBDIRS = ("profile", "home", "appdata", "localappdata", "temp", "xdg-config",
           "xdg-cache", "xdg-data", "qt-config", "qt-cache", "Downloads")


def prepare(base: str | Path) -> dict:
    """Create the isolated directory layout and point every env var at it."""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    for sub in SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    mapping = {
        "USERPROFILE": str(base / "profile"),
        "HOME": str(base / "home"),
        "APPDATA": str(base / "appdata"),
        "LOCALAPPDATA": str(base / "localappdata"),
        "TEMP": str(base / "temp"),
        "TMP": str(base / "temp"),
        "TMPDIR": str(base / "temp"),
        "XDG_CONFIG_HOME": str(base / "xdg-config"),
        "XDG_CACHE_HOME": str(base / "xdg-cache"),
        "XDG_DATA_HOME": str(base / "xdg-data"),
        "QT_QPA_FONTDIR": "C:/Windows/Fonts",
        "QT_QPA_PLATFORM": "offscreen",
        "QT_QUICK_CONTROLS_STYLE": "Basic",
        "QML_DISABLE_DISK_CACHE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        # Loopback fixtures only; a dead proxy stops any accidental external call.
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1,localhost,::1",
    }
    os.environ.update(mapping)
    return {"base": str(base), "env": mapping}


def prefer_product_root() -> None:
    """Allow a frozen snapshot of the product tree to be tested instead.

    When ``PARITY127_PRODUCT_ROOT`` points at a directory that contains a
    ``link_downloader`` package, put it first on sys.path and export it to the
    fixture child worker.  Used only by the runner's baseline snapshot so the
    tests do not depend on files another group is editing concurrently.
    """
    override = os.environ.get("PARITY127_PRODUCT_ROOT", "").strip()
    if not override:
        return
    root = Path(override).resolve()
    if not (root / "link_downloader").is_dir():
        raise SystemExit(f"PARITY127_PRODUCT_ROOT has no link_downloader package: {root}")
    for name in list(sys.modules):
        if name == "link_downloader" or name.startswith("link_downloader."):
            del sys.modules[name]
    while str(root) in sys.path:
        sys.path.remove(str(root))
    sys.path.insert(0, str(root))
    os.environ["PARITY127_PRODUCT_ROOT"] = str(root)


def assert_base_under_group(base: str | Path) -> None:
    resolved = Path(base).resolve()
    work = GROUP_WORK.resolve()
    try:
        resolved.relative_to(work)
    except ValueError as error:
        raise SystemExit(f"refusing to run: base {resolved} is outside {work}") from error
