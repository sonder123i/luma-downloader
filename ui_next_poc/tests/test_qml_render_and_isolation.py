"""P4 checks: QML Object Tree, Render Tiers (T1-T3), Offscreen Smoke (O1-O3), and Zero-Pollution Audits (Z1-Z6)."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
POC_DIR = ROOT_DIR / "ui_next_poc"

sys.path.insert(0, str(ROOT_DIR))

from ui_next_poc.fixture_loader import list_builtin_fixtures
from ui_next_poc.mock_controller import MockStageController
from ui_next_poc.models import (
    DownloadQueueModel,
    HistoryArchiveModel,
    PanBrowserModel,
    ParsedEntriesModel,
    PostProcessStagesModel,
)


def _walk_qobjects(obj) -> list:
    out = [obj]
    for child in obj.children():
        out.extend(_walk_qobjects(child))
    # For QQuickWindow, also traverse visual QQuickItem hierarchy via contentItem()
    if hasattr(obj, "contentItem") and callable(obj.contentItem):
        ci = obj.contentItem()
        if ci is not None and ci not in out:
            out.extend(_walk_qquickitems(ci))
    return out


def _walk_qquickitems(item) -> list:
    out = [item]
    if hasattr(item, "childItems"):
        for ch in item.childItems():
            out.extend(_walk_qquickitems(ch))
    return out


class TestQmlRenderAndIsolation(unittest.TestCase):
    def test_z2_static_zero_link_downloader_imports(self) -> None:
        for py_file in POC_DIR.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name == "link_downloader" or alias.name.startswith("link_downloader."),
                            f"Forbidden import {alias.name} in {py_file}",
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(
                        node.module == "link_downloader" or node.module.startswith("link_downloader."),
                        f"Forbidden from-import {node.module} in {py_file}",
                    )

    def test_z4_and_no_inline_shader_static_scan(self) -> None:
        raw_url_re = re.compile(r"https?://", re.IGNORECASE)
        inline_glsl_re = re.compile(r"\bShaderEffect\s*\{")
        spinbox_re = re.compile(r"\b(?:Q?SpinBox)\s*\{")
        for path in POC_DIR.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix in {".qml", ".json"}:
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(raw_url_re.search(text), f"Raw URL found in {path}")
                if path.suffix == ".qml":
                    self.assertIsNone(inline_glsl_re.search(text), f"Forbidden ShaderEffect found in {path}")
                    self.assertIsNone(spinbox_re.search(text), f"Forbidden SpinBox found in {path}")

    def test_z6_controller_metaobject_and_model_role_completeness(self) -> None:
        ctrl = MockStageController(initial_fixture="bili-parts")
        mo = ctrl.metaObject()
        prop_names = {mo.property(i).name() for i in range(mo.propertyCount())}
        required_props = {
            "parsedEntriesModel",
            "panBrowserModel",
            "downloadQueueModel",
            "historyArchiveModel",
            "focusedTaskStagesModel",
            "themeTier",
            "renderTier",
            "ambientPalette",
            "activeRoute",
            "settingsOpen",
            "inspectorOpen",
            "islandExpanded",
            "selectedEntryKey",
            "selectedTaskKey",
            "selectedHistoryId",
            "selectedHistoryTaskId",
            "totalSpeedBytesPerSec",
            "activeTaskCount",
            "queuedTaskCount",
            "failedTaskCount",
            "islandSummary",
            "engineOnline",
            "engineState",
            "historyError",
            "busyOperation",
            "params",
            "paramOptions",
            "paramsError",
            "focusRegion",
            "clipboardOfferVisible",
            "clipboardOfferCount",
            "clipboardOfferPreview",
            "canEnqueueSelected",
        }
        missing = required_props - prop_names
        self.assertFalse(missing, f"Missing contract Q_PROPERTYs: {sorted(missing)}")

        self.assertEqual(len(ParsedEntriesModel().roleNames()), 37)
        self.assertEqual(len(PanBrowserModel().roleNames()), 19)
        self.assertEqual(len(DownloadQueueModel().roleNames()), 52)
        self.assertEqual(len(HistoryArchiveModel().roleNames()), 22)
        self.assertEqual(len(PostProcessStagesModel().roleNames()), 5)

    def test_t3_o1_o2_o3_offscreen_smoke_and_safe_tree(self) -> None:
        with tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp")) as td:
            out_png = Path(td) / "offscreen_smoke.png"
            env = dict(os.environ)
            env["PYTHONPATH"] = str(ROOT_DIR)
            env["QT_QPA_PLATFORM"] = "offscreen"
            env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
            env["LINK_RENDER_TIER"] = "safe"

            # Run complete offscreen tree + geometry + fixture switch check inside child process
            code = f"""
import os, sys
from pathlib import Path
from PySide6.QtGui import QGuiApplication
from ui_next_poc.app import create_engine, register_cjk_fonts_if_needed
from ui_next_poc.fixture_loader import list_builtin_fixtures

app = QGuiApplication([])
register_cjk_fonts_if_needed()
eng, ctrl, win, warnings = create_engine(fixture='bili-parts', forced_render_tier='safe', width=940, height=620)
for _ in range(25):
    app.processEvents()

assert not warnings, f'QML warnings: {{warnings}}'
assert ctrl.renderTier == 'safe'

# Assert zero active MultiEffect or ShaderEffect nodes in live safe scene graph
def walk_items(item):
    res = [item]
    if hasattr(item, 'childItems'):
        for c in item.childItems():
            res.extend(walk_items(c))
    return res

items = walk_items(win.contentItem())
bad_fx = [type(x).__name__ for x in items if 'MultiEffect' in type(x).__name__ or 'ShaderEffect' in type(x).__name__ or 'SpinBox' in type(x).__name__]
assert not bad_fx, f'Forbidden active effects in safe mode: {{bad_fx}}'

# Cycle every fixture and route at 940x620 and 1200x880
for w, h in ((940, 620), (1200, 880)):
    win.resize(w, h)
    for fx in list_builtin_fixtures():
        ctrl.loadFixture(fx['id'])
        for rt in ('entry', 'pan', 'queue', 'history'):
            ctrl.navigate(rt)
            app.processEvents()

ctrl.loadFixture('bili-parts')
ctrl.navigate('entry')
ctrl.setInspectorOpen(True)
for _ in range(20):
    app.processEvents()
img = win.grabWindow()
assert img.width() == 1200 and img.height() == 880
# Check pixel variance (non-uniform blank/black/white)
c1 = img.pixelColor(80, 300).rgba()
c2 = img.pixelColor(600, 440).rgba()
c3 = img.pixelColor(1020, 840).rgba()
assert len({{c1, c2, c3}}) >= 2, 'Grabbed frame appears flat monochrome!'
assert img.save(r'{out_png}')
assert not warnings, f'Warnings after cycle: {{warnings}}'
win.close()
"""
            res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(res.returncode, 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
            self.assertTrue(out_png.exists())

    def test_t1_d3d11_and_software_fallback_coercion(self) -> None:
        with tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp")) as td:
            d3d_png = Path(td) / "d3d11.png"
            sw_png = Path(td) / "software.png"

            env_d3d = dict(os.environ)
            env_d3d["PYTHONPATH"] = str(ROOT_DIR)
            env_d3d["QT_QPA_PLATFORM"] = "windows"
            env_d3d.pop("QT_QUICK_BACKEND", None)
            r1 = subprocess.run(
                [sys.executable, "-m", "ui_next_poc.app", "--fixture", "youtube-playlist", "--render-tier", "full", "--island", "--grab", str(d3d_png)],
                env=env_d3d,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
            self.assertIn("api=Direct3D11", r1.stdout)
            self.assertIn("warnings=0", r1.stdout)

            # Force QT_QUICK_BACKEND=software with requested full tier -> must detect Software and coerce tier -> safe
            env_sw = dict(os.environ)
            env_sw["PYTHONPATH"] = str(ROOT_DIR)
            env_sw["QT_QPA_PLATFORM"] = "windows"
            env_sw["QT_QUICK_BACKEND"] = "software"
            r2 = subprocess.run(
                [sys.executable, "-m", "ui_next_poc.app", "--fixture", "youtube-playlist", "--render-tier", "full", "--grab", str(sw_png)],
                env=env_sw,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
            self.assertIn("api=Software", r2.stdout)
            self.assertIn("tier=safe", r2.stdout)
            self.assertIn("warnings=0", r2.stdout)

    def test_z3_no_appdata_writes_during_runtime(self) -> None:
        local_app = Path(os.environ.get("LOCALAPPDATA", "")) / "LinkDownloadDesktop"
        before: dict[str, tuple[int, int]] = {}
        if local_app.exists():
            for p in local_app.rglob("*"):
                if p.is_file():
                    st = p.stat()
                    before[str(p)] = (st.st_mtime_ns, st.st_size)

        with tempfile.TemporaryDirectory(dir=str(ROOT_DIR / ".tmp")) as td:
            png = Path(td) / "z3.png"
            env = dict(os.environ)
            env["PYTHONPATH"] = str(ROOT_DIR)
            env["QT_QPA_PLATFORM"] = "offscreen"
            r = subprocess.run(
                [sys.executable, "-m", "ui_next_poc.app", "--fixture", "queue-verified", "--route", "history", "--grab", str(png)],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        after: dict[str, tuple[int, int]] = {}
        if local_app.exists():
            for p in local_app.rglob("*"):
                if p.is_file():
                    st = p.stat()
                    after[str(p)] = (st.st_mtime_ns, st.st_size)
        self.assertEqual(before, after, "ui_next_poc must not touch real %LOCALAPPDATA%/LinkDownloadDesktop!")


if __name__ == "__main__":
    unittest.main()
