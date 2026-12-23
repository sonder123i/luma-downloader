"""Shared helpers for the isolated parity127 acceptance cases.

Case modules (``cases_stable.py`` in tests/parity127_fixtures and
``cases_future.py`` in the group's pending_tests) define ``case_<name>(run_dir)``
functions.  ``isolated_runner.py`` calls exactly one of them inside a fresh
interpreter whose environment was redirected below the group temp directory
before PySide6 was imported.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from . import fixture_data as D
from . import scenario as S
from . import support as fs

ROOT = Path(__file__).resolve().parents[2]
GROUP = ROOT / ".tmp" / "parity127" / "独立成品验收套件"


def boot():
    """Create the QApplication after isolation and return (app, Workbench)."""
    from PySide6.QtCore import QStandardPaths
    from .harness import Workbench, ensure_app

    app = ensure_app()
    QStandardPaths.setTestModeEnabled(True)
    return app, Workbench


def assert_isolated(base: Path) -> dict:
    """Every user-writable location must live below ``base``."""
    from PySide6.QtCore import QStandardPaths

    locs = {
        "AppLocalDataLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation),
        "AppDataLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation),
        "DownloadLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation),
        "TempLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation),
        "CacheLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation),
        "ConfigLocation": QStandardPaths.writableLocation(QStandardPaths.StandardLocation.ConfigLocation),
        "Home": str(Path.home()),
    }
    prefix = str(Path(base).resolve()).replace("\\", "/").lower()
    for key, value in locs.items():
        norm = str(value).replace("\\", "/").lower()
        if not norm.startswith(prefix):
            raise AssertionError(f"{key} is outside the isolated directory: {value}")
        if "c:/users/" in norm:
            raise AssertionError(f"{key} points at a real user directory: {value}")
    for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
        norm = os.environ.get(key, "").replace("\\", "/").lower()
        if not norm.startswith(prefix):
            raise AssertionError(f"{key} env is not isolated: {os.environ.get(key)}")
    return locs


class Session:
    """Per-case helper owning fixtures, the workbench and the real-dir snapshot."""

    def __init__(self, run_dir: Path, *, season: bool = False):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.app, self.Workbench = boot()
        self.isolation = assert_isolated(self._isolated_base())
        self.real_before = fs.real_user_dirs_snapshot()
        self.fixtures = fs.start_fixtures()
        self.wb = None
        try:
            self.wb = self.Workbench(self.run_dir / "wb", season=season, app=self.app,
                                     fixtures=self.fixtures)
        except BaseException:
            self._close_fixtures()
            raise

    def _isolated_base(self) -> Path:
        # isolated_runner prepared the env for base = run_dir.parent; the
        # env vars point into base/{profile,home,...}.
        return Path(os.environ["USERPROFILE"]).parent

    def _close_fixtures(self) -> None:
        try:
            self.fixtures["view"].close()
            self.fixtures["tls"].close()
        except Exception:
            pass

    def close(self) -> None:
        try:
            if self.wb is not None:
                self.wb.close()
                self.wb = None
        finally:
            self._close_fixtures()
            after = fs.real_user_dirs_snapshot()
            for key, value in self.real_before.items():
                if after.get(key) != value:
                    raise AssertionError(
                        f"real user directory changed during the case: {key} {value} -> {after.get(key)}")

    def reopen(self):
        """Close and recreate the workbench on the same data/output dirs."""
        wb = self.wb
        data_dir, out_dir = wb.data, wb.out
        wb.close()
        self.wb = None
        new_dir = self.run_dir / "wb_restart"
        shutil.rmtree(new_dir, ignore_errors=True)
        self.wb = self.Workbench(new_dir, season=False, app=self.app,
                                 fixtures=self.fixtures, data=data_dir, out=out_dir)
        return self.wb

    # -- common setup -----------------------------------------------------------
    def base_wb(self):
        """The workbench created on the common Session init (no season)."""
        return self.wb

    def setup_season(self):
        S.setup_season(self.wb)
        return self.wb

    def open_single(self, url: str):
        wb = self.wb
        wb.ctrl.updateParams({"saveDirectory": str(wb.out)})
        wb.submit(url)
        if not wb.wait_entry(lambda r: r.get("status") == "ready" and r.get("coverState") == "ready", 30):
            raise AssertionError(f"single entry not ready: {wb.row().get('status')} toasts={wb.toasts}")
        return wb

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def expect(condition, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def info(**fields) -> dict:
    return fields
