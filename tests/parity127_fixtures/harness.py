"""In-process QML workbench harness for parity127 acceptance scenarios.

Builds the production workbench exactly like ``create_production_engine`` but
injects a real ``VideoQueue`` whose worker is the fixture DownloadJob and a
preview job factory that is also the fixture job, so both the preview chain
(QML -> PreviewBridge -> DownloadJob -> worker.py) and the download chain run
the real product code with only the network/extractor seam replaced.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QFontDatabase
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader.brand import configure_brand
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.image_provider import StageImageProvider
from link_downloader.video_queue import VideoQueue

from . import fixture_data as D
from . import support as fs

def _qml_main():
    override = os.environ.get("PARITY127_PRODUCT_ROOT", "").strip()
    base = Path(override) if override else fs.ROOT
    return base / "link_downloader" / "next_ui" / "qml" / "Main.qml"


MAIN_QML = _qml_main()

_FONT_FILES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/Deng.ttf",
)


def ensure_app() -> QApplication:
    """Create the QApplication after the caller isolated the environment."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    if not QFontDatabase.families():
        for fp in _FONT_FILES:
            if Path(fp).exists():
                QFontDatabase.addApplicationFont(fp)
    return app


def walk(item):
    yield item
    try:
        children = item.childItems()
    except Exception:
        children = []
    for child in children:
        yield from walk(child)


def _wait(pred, timeout: float = 30.0, tick: float = 0.02) -> bool:
    app = QApplication.instance()
    end = time.time() + timeout
    while time.time() < end:
        if app is not None:
            app.processEvents()
        if pred():
            return True
        time.sleep(tick)
    if app is not None:
        app.processEvents()
    return bool(pred())


class Workbench:
    """One real workbench instance bound to an isolated run directory."""

    def __init__(self, run_dir: Path, *, season: bool = False,
                 extra_season: list[dict] | None = None,
                 extra_view: dict[str, dict] | None = None,
                 width: int = 1200, height: int = 910,
                 fixtures: dict | None = None, app: QApplication | None = None,
                 reuse_view: bool = True, data: Path | None = None,
                 out: Path | None = None):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.data = Path(data) if data is not None else self.run_dir / "data"
        self.out = Path(out) if out is not None else self.run_dir / "out"
        self.data.mkdir(parents=True, exist_ok=True)
        self.out.mkdir(parents=True, exist_ok=True)
        self.log = self.run_dir / "worker.jsonl"
        self.log.write_text("", encoding="utf-8")
        self.app = app or ensure_app()

        self.fixtures = fixtures or fs.start_fixtures()
        self.owns_fixtures = fixtures is None
        if season:
            self.fixtures["view"].fixtures[D.BV_A]["data"]["ugc_season"] = {
                "title": D.SEASON_TITLE,
                "sections": [{"title": D.SECTION_A, "episodes": [
                    {"bvid": D.BV_A, "title": D.TITLE_A,
                     "page": {"page": 1, "duration": D.DURATION_A_MS // 1000},
                     "arc": {"duration": D.DURATION_A_MS // 1000}},
                    {"bvid": D.BV_B, "title": D.TITLE_B,
                     "page": {"page": 1, "duration": D.DURATION_B_MS // 1000},
                     "arc": {"duration": D.DURATION_B_MS // 1000}},
                ]}],
            }
        if extra_season:
            self.fixtures["view"].fixtures[D.BV_A]["data"]["ugc_season"] = {
                "title": D.SEASON_TITLE,
                "sections": [{"title": D.SECTION_A, "episodes": list(extra_season)}],
            }
        if extra_view:
            for bv, data in extra_view.items():
                self.fixtures["view"].fixtures[bv] = data

        self.cfg = fs.write_worker_cfg(self.fixtures, self.log)
        fs.configure_child_env(self.cfg)
        job_cls = fs.make_fixture_job_class()
        self.job_cls = job_cls
        self.queue = VideoQueue(self.data, worker=job_cls())
        self.provider = StageImageProvider()
        from PySide6.QtQml import QQmlApplicationEngine
        from link_downloader.settings import SettingsStore
        configure_brand(self.app)
        self.store = SettingsStore(self.data / "settings.json")
        self.ctrl = RealStageController(
            data_dir=self.data,
            settings_store=self.store,
            video_queue=self.queue,
            image_provider=self.provider,
            job_factory=lambda parent: job_cls(parent),
            enable_preview_jobs=True,
            start_engine=False,
            forced_render_tier="safe",
        )
        self.ctrl.setThemeTier("night")
        self.engine = QQmlApplicationEngine()
        self.warnings: list[str] = []
        self.engine.warnings.connect(lambda ws: self.warnings.extend(w.toString() for w in ws))
        self.engine.addImageProvider("stage", self.provider)
        self.engine.rootContext().setContextProperty("stage", self.ctrl)
        self.engine.load(QUrl.fromLocalFile(str(MAIN_QML)))
        if not self.engine.rootObjects():
            raise RuntimeError(f"QML failed to load: {self.warnings}")
        self.win = self.engine.rootObjects()[0]
        self.win.resize(width, height)
        self.width = width
        self.height = height
        self.toasts: list[dict] = []
        self.rejects: list[dict] = []
        self.ctrl.toast.connect(lambda text, level="info": self.toasts.append({"text": text, "level": level}))
        self.ctrl.paramRejected.connect(lambda key, reason: self.rejects.append({"key": key, "reason": reason}))
        self.pump(0.15)

    # -- lifecycle -----------------------------------------------------------
    def pump(self, seconds: float = 0.1) -> None:
        fs.pump(self.app, seconds)

    def wait(self, pred, timeout: float = 30.0) -> bool:
        return _wait(pred, timeout)

    def close(self) -> None:
        try:
            self.ctrl.shutdown()
        finally:
            try:
                self.win.close()
            finally:
                self.engine.deleteLater()
                self.pump(0.1)
                if self.owns_fixtures:
                    self.fixtures["view"].close()
                    self.fixtures["tls"].close()

    # -- QML helpers ---------------------------------------------------------
    def items(self):
        return list(walk(self.win.contentItem()))

    def find(self, name: str) -> list:
        return [i for i in self.items() if i.objectName() == name]

    def visible(self, name: str) -> list:
        out = []
        for i in self.find(name):
            try:
                if i.isVisible():
                    out.append(i)
            except Exception:
                pass
        return out

    def click(self, name: str, index: int = 0) -> dict:
        items = self.visible(name)
        if not items:
            return {"clicked": False, "reason": "not visible", "name": name}
        item = items[min(index, len(items) - 1)]
        w, h = float(item.width()), float(item.height())
        pt = item.mapToScene(QPointF(w / 2, h / 2))
        info = {"clicked": True, "name": name, "x": round(pt.x(), 1), "y": round(pt.y(), 1),
                "w": round(w, 1), "h": round(h, 1), "text": str(item.property("text") or "")}
        QTest.mouseClick(self.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        self.pump(0.15)
        return info

    def visible_texts(self) -> list[dict]:
        """Visible Text/QQuickText items with their text and font pixel size."""
        out = []
        for i in self.items():
            try:
                if not i.isVisible():
                    continue
            except Exception:
                continue
            text = i.property("text")
            if not isinstance(text, str) or not text:
                continue
            size = None
            try:
                font = i.property("font")
                if font is not None and hasattr(font, "pixelSize"):
                    size = font.pixelSize()
            except Exception:
                pass
            out.append({"text": text, "pixelSize": size, "objectName": i.objectName() or ""})
        return out

    def has_visible_text(self, predicate) -> bool:
        return any(predicate(row["text"], row) for row in self.visible_texts())

    def qml_object_summary(self, prefixes: tuple[str, ...] = ()) -> dict[str, dict]:
        summary: dict[str, dict] = {}
        for i in self.items():
            name = i.objectName()
            if not name:
                continue
            try:
                vis = bool(i.isVisible())
            except Exception:
                vis = None
            e = summary.setdefault(name, {"count": 0, "visible": 0, "text": ""})
            e["count"] += 1
            e["visible"] += int(bool(vis))
            if not e["text"]:
                text = i.property("text")
                if isinstance(text, str) and text:
                    e["text"] = text
        if prefixes:
            return {k: v for k, v in summary.items() if k.startswith(prefixes)}
        return summary

    # -- controller / queue helpers ------------------------------------------
    def submit(self, url: str) -> None:
        self.ctrl.submitMixedText(url)

    def row(self) -> dict:
        return self.ctrl.parsedEntriesModel.activeEntry or {}

    def wait_entry(self, predicate, timeout: float = 35.0) -> bool:
        return self.wait(lambda: predicate(self.row()), timeout)

    def wait_cover_ready(self, timeout: float = 20.0) -> bool:
        return self.wait_entry(lambda r: r.get("coverState") == "ready", timeout)

    def tasks(self) -> list[dict]:
        return [dict(t) for t in self.queue.tasks.values()]

    def wait_tasks(self, timeout: float = 90.0) -> None:
        fs.wait_tasks(self.app, self.queue, timeout)

    def params_snapshot(self) -> dict:
        return dict(self.ctrl._params)

    def worker_log(self) -> list[dict]:
        import json
        if not self.log.is_file():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def output_files(self) -> list[Path]:
        return sorted(p for p in self.out.rglob("*") if p.is_file())

    def describe_outputs(self) -> list[dict]:
        return [fs.describe_output_file(p) for p in self.output_files()]


def default_params(ctrl: RealStageController) -> dict:
    return dict(ctrl._params)
