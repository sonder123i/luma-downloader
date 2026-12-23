"""Entry-point defaults and portable launcher checks.

The default `python -m link_downloader` entry is the Luma workbench (Qt 6 QML);
`--next-ui` stays as an explicit alias and `--classic` opens the classic
five-page QWidget window. These tests never open a real window or touch user
data: `run_next_ui` and the QWidget classes are replaced with stubs.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from scripts import build_portable  # noqa: E402


class FakeCall:
    """Minimal stand-in for sys that records exit codes and captured stderr."""

    def __init__(self, argv):
        self.argv = argv
        self.stderr = io.StringIO()
        self.exits = []

    def exit(self, code=0):
        raise SystemExit(code)


def invoke_main(argv, fake_sys=None):
    """Invoke link_downloader.__main__.main() with isolated stubs."""
    from link_downloader import __main__ as main_module

    fake_sys = fake_sys or FakeCall(["python", *argv])
    with mock.patch.object(main_module, "sys", fake_sys):
        try:
            main_module.main()
        except SystemExit as exc:
            code = exc.code
        else:
            code = 0
    return code, fake_sys


def run_main(argv):
    return invoke_main(argv)[0]


class EntryDispatchTest(unittest.TestCase):
    def test_no_arguments_opens_workbench(self):
        from link_downloader.next_ui import app as next_app

        with mock.patch.object(next_app, "run_next_ui", return_value=0) as run:
            code = run_main([])
        self.assertEqual(code, 0)
        run.assert_called_once_with([])

    def test_next_ui_alias_opens_workbench_and_passes_flags_through(self):
        from link_downloader.next_ui import app as next_app

        argv = ["--next-ui", "--no-engine", "--data-dir", "x", "--grab", "y"]
        with mock.patch.object(next_app, "run_next_ui", return_value=0) as run:
            code = run_main(argv)
        self.assertEqual(code, 0)
        run.assert_called_once_with(["--no-engine", "--data-dir", "x", "--grab", "y"])

    def test_next_ui_not_first_still_selects_workbench(self):
        from link_downloader.next_ui import app as next_app

        with mock.patch.object(next_app, "run_next_ui", return_value=0) as run:
            code = run_main(["--no-engine", "--next-ui"])
        self.assertEqual(code, 0)
        run.assert_called_once_with(["--no-engine"])

    def test_classic_flag_opens_widget_window(self):
        from link_downloader import __main__ as main_module

        seen = {}

        class StubApp:
            def exec(self):
                return 0

        class StubStore:
            def get(self, key):
                return True

        class StubWindow:
            def __init__(self, store):
                seen["window"] = self

            def show(self):
                seen["shown"] = True

        fake_qt = types.SimpleNamespace(
            setHighDpiScaleFactorRoundingPolicy=lambda policy: seen.setdefault("policy", policy),
            HighDpiScaleFactorRoundingPolicy=types.SimpleNamespace(PassThrough="pass-through"),
        )
        fake_theme = types.SimpleNamespace(
            configure_application=lambda app: seen.setdefault("configured", True),
            apply_theme=lambda app, mode: seen.setdefault("theme", mode),
        )
        with mock.patch.object(main_module, "sys", FakeCall(["python", "--classic"])), \
                mock.patch.object(main_module, "QGuiApplication", fake_qt), \
                mock.patch.object(main_module, "QApplication", lambda argv: StubApp()), \
                mock.patch.object(main_module, "configure_brand", lambda app: None), \
                mock.patch.object(main_module, "theme_module", fake_theme), \
                mock.patch.object(main_module, "SettingsStore", lambda: StubStore()), \
                mock.patch.object(main_module, "VideoWindow", StubWindow), \
                mock.patch.object(main_module, "OnboardingDialog", lambda w: None):
            try:
                main_module.main()
            except SystemExit as exc:
                code = exc.code
            else:
                code = 0
        self.assertEqual(code, 0)
        self.assertIn("window", seen)
        self.assertTrue(seen.get("shown"))

    def test_classic_and_next_ui_are_mutually_exclusive(self):
        from link_downloader.next_ui import app as next_app

        with mock.patch.object(next_app, "run_next_ui", return_value=0) as run, \
                mock.patch("sys.stderr"):
            for argv in (["--classic", "--next-ui"], ["--next-ui", "--classic"]):
                code = run_main(argv)
                self.assertEqual(code, 2, argv)
        run.assert_not_called()

    def test_workbench_failure_is_reported_not_swallowed(self):
        from link_downloader.next_ui import app as next_app

        with mock.patch.object(next_app, "run_next_ui", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stderr", io.StringIO()) as stderr:
            code = run_main([])
        self.assertEqual(code, 1)
        text = stderr.getvalue()
        self.assertIn("boom", text)
        self.assertIn("Traceback", text)

    def test_workbench_failure_redacts_urls_and_secrets(self):
        from link_downloader.next_ui import app as next_app

        raw = "boom https://example.com/private?token=abc123 magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567 SESSDATA=xyz999"
        with mock.patch.object(next_app, "run_next_ui", side_effect=RuntimeError(raw)), \
                mock.patch("sys.stderr", io.StringIO()) as stderr:
            code = run_main([])
        self.assertEqual(code, 1)
        text = stderr.getvalue()
        self.assertIn("boom", text)
        self.assertIn("Traceback", text)
        self.assertIn("[REDACTED_URL]", text)
        self.assertNotIn("example.com/private", text)
        self.assertNotIn("abc123", text)
        self.assertNotIn("0123456789abcdef0123456789abcdef01234567", text)
        self.assertNotIn("xyz999", text)

    def test_help_works_for_default_and_classic(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT), QT_QPA_PLATFORM="offscreen")
        for argv in (["--help"], ["--next-ui", "--help"], ["--classic", "--help"]):
            completed = subprocess.run(
                [sys.executable, "-m", "link_downloader", *argv],
                env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(completed.returncode, 0, (argv, completed.stderr))
            self.assertIn("usage:", completed.stdout)
            if argv == ["--classic", "--help"]:
                self.assertIn("--classic", completed.stdout)
                self.assertIn("--next-ui", completed.stdout)


class PortableLauncherTest(unittest.TestCase):
    def test_portable_default_launcher_is_workbench(self):
        text = build_portable.LAUNCHER
        self.assertIn("-m link_downloader --next-ui", text)
        self.assertIn('runtime\\python\\pythonw.exe', text)
        self.assertIn("-E -s -B", text)
        self.assertIn('set "PYTHONHOME="', text)
        self.assertIn('set "PYTHONPATH="', text)
        self.assertIn('set "PYTHONNOUSERSITE=1"', text)
        self.assertIn('set "PYTHONDONTWRITEBYTECODE=1"', text)
        self.assertIn('cd /d "%APP_ROOT%"', text)

    def test_portable_classic_and_alias_launchers(self):
        self.assertIn("-m link_downloader --classic", build_portable.CLASSIC_LAUNCHER)
        self.assertIn("-E -s -B", build_portable.CLASSIC_LAUNCHER)
        self.assertIn("-m link_downloader --next-ui", build_portable.NEXT_UI_LAUNCHER)
        self.assertIn("-E -s -B", build_portable.NEXT_UI_LAUNCHER)
        for constant in (build_portable.LAUNCHER, build_portable.CLASSIC_LAUNCHER,
                         build_portable.NEXT_UI_LAUNCHER):
            self.assertTrue(constant.startswith("@echo off\r\n"))
            self.assertNotIn("E:\\", constant)
        for constant in (build_portable.LAUNCHER, build_portable.CLASSIC_LAUNCHER,
                         build_portable.NEXT_UI_LAUNCHER, build_portable.DIAGNOSTIC_LAUNCHER):
            self.assertIn('set "PYTHONDONTWRITEBYTECODE=1"', constant)
        self.assertIn('runtime\\python\\python.exe" -E -s -B -m link_downloader',
                      build_portable.DIAGNOSTIC_LAUNCHER)

    def test_write_launchers_with_next_ui_bundle(self):
        with tempfile.TemporaryDirectory(prefix="launcher-write-") as td:
            stage = Path(td)
            build_portable.write_launchers(stage, include_next_ui=True)
            self.assertIn("--next-ui", (stage / "Luma.cmd").read_text(encoding="utf-8"))
            self.assertIn("--classic", (stage / "Luma-Classic.cmd").read_text(encoding="utf-8"))
            self.assertIn("--next-ui", (stage / "Luma-Workbench.cmd").read_text(encoding="utf-8"))
            self.assertIn("-E -s -B -m link_downloader --next-ui",
                          (stage / "Luma.cmd").read_text(encoding="utf-8"))
            diagnostic = (stage / "启动诊断.cmd").read_text(encoding="utf-8")
            self.assertIn("runtime\\python\\python.exe", diagnostic)
            for name in ("Luma.cmd", "Luma-Classic.cmd", "Luma-Workbench.cmd", "启动诊断.cmd"):
                content = (stage / name).read_text(encoding="utf-8")
                self.assertIn('set "PYTHONDONTWRITEBYTECODE=1"', content, name)
                self.assertIn("-B -m link_downloader", content, name)
            readme = (stage / "使用说明.txt").read_text(encoding="utf-8")
            self.assertIn("Luma-Classic.cmd", readme)
            self.assertIn("Luma-Workbench.cmd", readme)

    def test_write_launchers_without_next_ui_is_classic_only(self):
        with tempfile.TemporaryDirectory(prefix="launcher-write-") as td:
            stage = Path(td)
            build_portable.write_launchers(stage, include_next_ui=False)
            luma = (stage / "Luma.cmd").read_text(encoding="utf-8")
            self.assertIn("--classic", luma)
            self.assertFalse((stage / "Luma-Workbench.cmd").exists())
            self.assertFalse((stage / "Luma-Classic.cmd").exists())
            diagnostic = (stage / "启动诊断.cmd").read_text(encoding="utf-8")
            self.assertIn("--classic", diagnostic)
            self.assertIn("-B -m link_downloader --classic", diagnostic)
            for content in (luma, diagnostic):
                self.assertIn('set "PYTHONDONTWRITEBYTECODE=1"', content)

    def test_source_tree_launchers(self):
        luma = (ROOT / "Luma.cmd").read_text(encoding="utf-8")
        classic = (ROOT / "Luma-Classic.cmd").read_text(encoding="utf-8")
        alias = (ROOT / "Link-Workbench.cmd").read_text(encoding="utf-8")
        self.assertIn(".venv\\Scripts\\python.exe", luma)
        self.assertIn("-m link_downloader", luma)
        self.assertIn("--next-ui", luma)
        self.assertIn("-m link_downloader --classic", classic)
        self.assertIn("Luma.cmd", alias)
        for text in (luma, classic):
            self.assertIn('set "PYTHONDONTWRITEBYTECODE=1"', text)
            self.assertIn("-E -s -B -m link_downloader", text)

    def test_verify_portable_launcher_selectors(self):
        from scripts import verify_portable as vp

        self.assertEqual(vp.launcher_selector("-m link_downloader --next-ui"),
                         "--next-ui")
        self.assertEqual(vp.launcher_selector("-m link_downloader --classic"),
                         "--classic")
        self.assertEqual(vp.launcher_selector("-m link_downloader"), "")
        self.assertTrue(vp.entry_selector_ok(["--next-ui"], "--next-ui"))
        self.assertTrue(vp.entry_selector_ok([], ""))
        self.assertFalse(vp.entry_selector_ok(["--classic"], "--next-ui"))
        with tempfile.TemporaryDirectory(prefix="verify-launchers-") as td:
            root = Path(td)
            (root / "Luma.cmd").write_text(build_portable.LAUNCHER, encoding="utf-8")
            (root / "Luma-Classic.cmd").write_text(build_portable.CLASSIC_LAUNCHER,
                                                   encoding="utf-8")
            (root / "Luma-Workbench.cmd").write_text(build_portable.NEXT_UI_LAUNCHER,
                                                     encoding="utf-8")
            (root / "启动诊断.cmd").write_text(build_portable.DIAGNOSTIC_LAUNCHER,
                                              encoding="utf-8")
            self.assertEqual(vp.default_launcher(root), "Luma.cmd")
            self.assertEqual(vp.classic_launcher(root), "Luma-Classic.cmd")
            self.assertEqual(vp.workbench_launcher(root), "Luma-Workbench.cmd")
            self.assertEqual(
                vp.launcher_names(root),
                ["Luma.cmd", "启动诊断.cmd", "Luma-Classic.cmd", "Luma-Workbench.cmd"],
            )

    def test_bundle_requirements_cover_extension_and_stage_modules(self):
        """Keep build_portable's asset list and verify_portable's required list in step."""
        from scripts import verify_portable as vp

        required = set(vp.REQUIRED_BUNDLE_FILES)
        for path in sorted((ROOT / "extension").rglob("*")):
            if path.is_file():
                relative = path.relative_to(ROOT).as_posix()
                self.assertIn(relative, required, f"extension asset not verified: {relative}")
        self.assertIn(("extension", "extension"), build_portable.EXTRA_ASSETS)
        # Every path the verifier demands must exist in this checkout, so a
        # renamed module is caught before a package is built.
        for relative in sorted(required):
            self.assertTrue((ROOT / relative).is_file(), f"missing source file: {relative}")
        # Stage 1-11 modules that previously fell outside the packaged tree.
        for relative in ("link_downloader/next_ui/receipt_ledger.py",
                         "link_downloader/library.py",
                         "link_downloader/subscriptions.py",
                         "link_downloader/extension_bridge.py",
                         "link_downloader/toolbox.py",
                         "link_downloader/next_ui/toolbox.py",
                         "link_downloader/release_meta.py",
                         "link_downloader/diagnostics.py",
                         "link_downloader/update_check.py",
                         "link_downloader/clipboard_watch.py",
                         "link_downloader/next_ui/qml/ToolboxPanel.qml",
                         "link_downloader/next_ui/qml/SubscriptionPanel.qml"):
            self.assertIn(relative, required)

    def test_copy_assets_ships_extension_directory(self):
        with tempfile.TemporaryDirectory(prefix="asset-copy-") as td:
            stage = Path(td)
            build_portable.copy_assets(stage)
            copied = sorted(p.relative_to(stage).as_posix()
                            for p in (stage / "extension").rglob("*") if p.is_file())
            expected = sorted(p.relative_to(ROOT).as_posix()
                              for p in (ROOT / "extension").rglob("*") if p.is_file())
            self.assertEqual(copied, expected)
            self.assertIn("extension/manifest.json", copied)


if __name__ == "__main__":
    unittest.main()
