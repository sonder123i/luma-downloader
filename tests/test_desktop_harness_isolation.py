"""Isolation tests for the desktop fixture lifecycle (batch-4 005E).

Verifies that importing tests.test_parity127_desktop has no filesystem, env,
sys.path, QStandardPaths or QApplication side effects; that make_run never
deletes shared or colliding run directories (including across concurrent
processes); and that DesktopIsolation / DesktopHarness restore env, tempfile
cache and QStandardPaths even on exceptions. All GUI work is offscreen with
FakeHotkey and FakeTray; no real tray, hotkey, network or engine is started.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP_BASE = ROOT / ".tmp" / "batch-4" / "005E"

TARGET_ENV_KEYS = (
    "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "HOMEDRIVE", "HOMEPATH",
    "QT_QPA_PLATFORM", "QT_QUICK_CONTROLS_STYLE", "QML_DISABLE_DISK_CACHE",
    "QT_DISABLE_SHADER_CACHE", "PYTHONDONTWRITEBYTECODE", "NO_PROXY",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
)


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    return env


def _run_child(code: str, *, timeout: float = 90.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(ROOT),
        env=_child_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _parse_report(stdout: str) -> dict:
    for line in reversed(stdout.splitlines()):
        if line.startswith("REPORT_JSON:"):
            return json.loads(line[len("REPORT_JSON:"):])
    raise AssertionError(f"child report missing; stdout tail={stdout[-500:]!r}")


class TestImportIsolation(unittest.TestCase):
    def test_parity127_import_has_no_side_effects_in_subprocess(self):
        code = r'''
import json, os, sys
from pathlib import Path
root = Path.cwd()
keys = %r
env_before = {k: os.environ.get(k) for k in keys}
sys_path_before = list(sys.path)
scope = root / ".tmp" / "batch-4" / "005E"
legacy = root / ".tmp" / "parity127" / "B1"
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication
tm_before = QStandardPaths.isTestModeEnabled()
qapp_before = QApplication.instance()
# Trace this interpreter only. A sibling may be creating its own runs.
new_entries = []
def audit(event, args):
    if event == "os.mkdir" or (event == "open" and args[2] & (os.O_CREAT | os.O_WRONLY | os.O_RDWR)):
        if isinstance(args[0], str):
            path = Path(args[0]).absolute()
            if path.is_relative_to(scope) or path.is_relative_to(legacy):
                new_entries.append(str(path))
sys.addaudithook(audit)
import tests.test_parity127_desktop as m
report = {
    "env_changed": sorted(k for k in keys if env_before[k] != os.environ.get(k)),
    "sys_path_changed": sys.path != sys_path_before,
    "tm_changed": QStandardPaths.isTestModeEnabled() != tm_before,
    "qapp_created": qapp_before is None and QApplication.instance() is not None,
    "new_entries": new_entries,
    "symbols_present": all(hasattr(m, n) for n in (
        "GROUP_WORK", "_WORK_ROOT", "SAMPLE", "make_run", "DesktopHarness",
        "app", "FakeHotkey", "FakeTray", "DesktopIsolation", "desktop_isolation",
    )),
}
print("REPORT_JSON:" + json.dumps(report))
''' % (list(TARGET_ENV_KEYS),)
        proc = _run_child(code, timeout=90.0)
        self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr[-800:]}")
        report = _parse_report(proc.stdout)
        self.assertEqual(report["env_changed"], [])
        self.assertFalse(report["sys_path_changed"])
        self.assertFalse(report["tm_changed"])
        self.assertFalse(report["qapp_created"])
        self.assertEqual(report["new_entries"], [])
        self.assertTrue(report["symbols_present"])

    def test_core_update_prefs_standalone_import_and_execution(self):
        code = r'''
import json, os, unittest
from PySide6.QtCore import QStandardPaths
keys = %r
before = {k: os.environ.get(k) for k in keys}
tm_before = QStandardPaths.isTestModeEnabled()
import tests.test_core_update_prefs as m
after_import = {k: os.environ.get(k) for k in keys}
tm_import = QStandardPaths.isTestModeEnabled()
suite = unittest.defaultTestLoader.loadTestsFromModule(m)
res = unittest.TestResult()
suite.run(res)
after_run = {k: os.environ.get(k) for k in keys}
print("REPORT_JSON:" + json.dumps({
    "testsRun": res.testsRun,
    "failures": len(res.failures),
    "errors": len(res.errors),
    "skipped": len(res.skipped),
    "unexpectedSuccesses": len(res.unexpectedSuccesses),
    "expectedFailures": len(res.expectedFailures),
    "env_import_diff": [k for k in keys if before[k] != after_import[k]],
    "env_run_diff": [k for k in keys if before[k] != after_run[k]],
    "tm_import_changed": tm_import != tm_before,
    "tm_run_changed": QStandardPaths.isTestModeEnabled() != tm_before,
    "failure_names": [str(t) for t, _ in res.failures + res.errors],
}))
''' % (list(TARGET_ENV_KEYS),)
        proc = _run_child(code, timeout=180.0)
        self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr[-800:]}")
        report = _parse_report(proc.stdout)
        self.assertEqual(report["testsRun"], 6)
        self.assertEqual(report["failures"], 0, report["failure_names"])
        self.assertEqual(report["errors"], 0, report["failure_names"])
        self.assertEqual(report["skipped"], 0)
        self.assertEqual(report["unexpectedSuccesses"], 0)
        self.assertEqual(report["expectedFailures"], 0)
        self.assertEqual(report["env_import_diff"], [])
        self.assertEqual(report["env_run_diff"], [])
        self.assertFalse(report["tm_import_changed"])
        self.assertFalse(report["tm_run_changed"])


class TestRunDirectorySafety(unittest.TestCase):
    def test_two_concurrent_processes_same_name_do_not_delete_each_other(self):
        child_code = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from tests.test_parity127_desktop import make_run, HARNESS_TMP_BASE
run = make_run("shared_name")
(run / "sentinel.txt").write_text(sys.argv[1], encoding="utf-8")
print("READY:" + json.dumps({"run": str(run), "base": str(HARNESS_TMP_BASE)}), flush=True)
sys.stdin.readline()
'''
        procs: list[subprocess.Popen] = []
        runs: list[Path] = []
        try:
            for tag in ("alpha", "beta"):
                p = subprocess.Popen(
                    [sys.executable, "-B", "-c", child_code, tag],
                    cwd=str(ROOT),
                    env=_child_env(),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
                procs.append(p)

            q: queue.Queue = queue.Queue()

            def _reader(idx: int, stream) -> None:
                try:
                    line = stream.readline()
                    q.put((idx, line, None))
                except Exception as exc:  # pragma: no cover - diagnostic only
                    q.put((idx, "", exc))

            threads = [
                threading.Thread(target=_reader, args=(i, p.stdout), daemon=True)
                for i, p in enumerate(procs)
            ]
            for t in threads:
                t.start()

            infos: dict[int, dict] = {}
            for _ in range(2):
                idx, line, err = q.get(timeout=40.0)
                self.assertIsNone(err, f"reader error: {err}")
                self.assertTrue(line.startswith("READY:"), f"unexpected child line: {line!r}")
                infos[idx] = json.loads(line[len("READY:"):])

            run0, run1 = Path(infos[0]["run"]), Path(infos[1]["run"])
            runs.extend([run0, run1])
            base = Path(infos[0]["base"]).resolve()
            self.assertEqual(base, TMP_BASE.resolve())
            self.assertNotEqual(run0.resolve(), run1.resolve())
            self.assertEqual(run0.resolve().parent, (TMP_BASE / "runs").resolve())
            self.assertEqual(run1.resolve().parent, (TMP_BASE / "runs").resolve())
            self.assertTrue(procs[0].poll() is None and procs[1].poll() is None)
            self.assertEqual((run0 / "sentinel.txt").read_text(encoding="utf-8"), "alpha")
            self.assertEqual((run1 / "sentinel.txt").read_text(encoding="utf-8"), "beta")

            # First process exits; second process and its sentinel must be untouched.
            assert procs[0].stdin is not None
            procs[0].stdin.write("exit\n")
            procs[0].stdin.flush()
            self.assertEqual(procs[0].wait(timeout=30.0), 0)
            self.assertIsNone(procs[1].poll())
            self.assertEqual((run1 / "sentinel.txt").read_text(encoding="utf-8"), "beta")

            assert procs[1].stdin is not None
            procs[1].stdin.write("exit\n")
            procs[1].stdin.flush()
            self.assertEqual(procs[1].wait(timeout=30.0), 0)
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait(timeout=10)
                for stream in (p.stdin, p.stdout, p.stderr):
                    if stream is not None:
                        stream.close()
            for r in runs:
                # Only clean leftover dirs that still carry our owner marker.
                marker = r / ".luma-005e-owner"
                if r.resolve().parent == (TMP_BASE / "runs").resolve() and marker.is_file():
                    shutil.rmtree(r, ignore_errors=True)

    def test_same_process_repeated_name_creates_distinct_runs(self):
        from tests.test_parity127_desktop import make_run

        r1 = make_run("legal_repeat_1.2")
        r2 = make_run("legal_repeat_1.2")
        try:
            self.assertNotEqual(r1.resolve(), r2.resolve())
            (r1 / "sentinel.txt").write_text("keep", encoding="utf-8")
            self.assertEqual((r1 / "sentinel.txt").read_text(encoding="utf-8"), "keep")
            self.assertTrue((r2 / "data").is_dir())
            self.assertTrue((r2 / "downloads").is_dir())
            self.assertFalse((r2 / "sentinel.txt").exists())
        finally:
            shutil.rmtree(r1, ignore_errors=True)
            shutil.rmtree(r2, ignore_errors=True)

    def test_make_run_rejects_path_escape_and_absolute_names(self):
        from tests.test_parity127_desktop import GROUP_WORK, HARNESS_TMP_BASE, make_run

        guard_parent = TMP_BASE / "guard"
        guard_parent.mkdir(parents=True, exist_ok=True)
        before_guard = sorted(p.name for p in guard_parent.iterdir())
        outside = TMP_BASE / f"escape_target_{uuid.uuid4().hex[:8]}"
        bad_names = [
            "..", ".", "../escape", "..\\escape", "a/../../b",
            "sub/dir", "sub\\dir", "C:\\temp\\x", "C:drive_relative", "D:",
            "c:foo", "/abs", str(TMP_BASE.resolve()), str(outside),
            "", "bad\x00name", "trailing. ", "trail. ",
        ]
        try:
            for bad in bad_names:
                with self.subTest(name=bad):
                    with self.assertRaises(ValueError):
                        make_run(bad)
            self.assertFalse(outside.exists())
            self.assertEqual(sorted(p.name for p in guard_parent.iterdir()), before_guard)
            # Legacy GROUP_WORK alias points into our isolated base and is never touched.
            self.assertTrue(str(GROUP_WORK.resolve()).startswith(str(HARNESS_TMP_BASE.resolve())))
        finally:
            shutil.rmtree(guard_parent, ignore_errors=True)


class TestLifecycleRestore(unittest.TestCase):
    def test_isolation_restores_env_tempdir_and_qsp_after_exception(self):
        from PySide6.QtCore import QStandardPaths
        from tests.test_parity127_desktop import desktop_isolation, make_run

        probe_var = "LUMA_005E_ABSENT_PROBE"
        had_probe = probe_var in os.environ
        old_probe = os.environ.get(probe_var)
        os.environ.pop(probe_var, None)
        try:
            env_before = {k: os.environ.get(k) for k in TARGET_ENV_KEYS}
            tempdir_before = tempfile.tempdir
            wl_before = QStandardPaths.writableLocation
            tm_before = QStandardPaths.isTestModeEnabled()
            ctx_root = None

            with self.assertRaises(RuntimeError):
                with desktop_isolation() as ctx:
                    ctx_root = ctx.root
                    self.assertIsNotNone(ctx_root)
                    self.assertEqual(probe_var in os.environ, False)
                    self.assertEqual(os.environ["TEMP"], str(ctx.root / "tmp"))
                    self.assertEqual(tempfile.gettempdir(), str(ctx.root / "tmp"))
                    self.assertNotEqual(Path(os.environ["APPDATA"]).resolve(), Path(env_before["APPDATA"] or "").resolve())
                    self.assertTrue(QStandardPaths.isTestModeEnabled())
                    dl = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
                    self.assertTrue(str(dl.resolve()).startswith(str(ctx.root.resolve())))
                    run = make_run("boom")
                    self.assertTrue(str(run.resolve()).startswith(str(ctx.root.resolve())))
                    (ctx.root / "marker.txt").write_text("x", encoding="utf-8")
                    os.environ[probe_var] = "created-inside"
                    raise RuntimeError("injected failure")

            self.assertIsNotNone(ctx_root)
            self.assertFalse(ctx_root.exists(), "owned context dir should be removed on exit")
            self.assertEqual({k: os.environ.get(k) for k in TARGET_ENV_KEYS}, env_before)
            self.assertNotIn(probe_var, os.environ)
            self.assertEqual(tempfile.tempdir, tempdir_before)
            self.assertIs(QStandardPaths.writableLocation, wl_before)
            self.assertEqual(QStandardPaths.isTestModeEnabled(), tm_before)
        finally:
            if had_probe and old_probe is not None:
                os.environ[probe_var] = old_probe
            else:
                os.environ.pop(probe_var, None)

    def test_make_run_inside_context_lives_under_context_root(self):
        from tests.test_parity127_desktop import desktop_isolation, make_run

        outer = make_run("outside_ctx")
        try:
            with desktop_isolation() as ctx:
                inner1 = make_run("dup")
                inner2 = make_run("dup")
                self.assertNotEqual(inner1, inner2)
                self.assertEqual(inner1.parent.resolve(), (ctx.root / "runs").resolve())
            self.assertTrue(outer.exists(), "context exit must not touch pre-existing outer run")
        finally:
            shutil.rmtree(outer, ignore_errors=True)


class TestHarnessFallbackIsolation(unittest.TestCase):
    def test_desktop_harness_without_outer_context_isolates_and_restores(self):
        from PySide6.QtCore import QStandardPaths
        from PySide6.QtWidgets import QApplication
        from tests.test_parity127_desktop import (
            DesktopHarness, FakeHotkey, FakeTray, make_run, pump,
        )

        env_before = {k: os.environ.get(k) for k in TARGET_ENV_KEYS}
        tempdir_before = tempfile.tempdir
        wl_before = QStandardPaths.writableLocation
        tm_before = QStandardPaths.isTestModeEnabled()
        qapp_before = QApplication.instance()

        run = make_run("harness_fallback")
        h = None
        try:
            h = DesktopHarness(
                run, tray_available=True, hotkey_supported=True, hotkey_factory=FakeHotkey()
            )
            self.assertEqual(os.environ.get("QT_QPA_PLATFORM"), "offscreen")
            self.assertTrue(str(Path(os.environ["TEMP"]).resolve()).startswith(str(TMP_BASE.resolve())))
            self.assertTrue(str(Path(os.environ["APPDATA"]).resolve()).startswith(str(TMP_BASE.resolve())))
            dl = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
            self.assertTrue(str(dl.resolve()).startswith(str(TMP_BASE.resolve())))
            self.assertIsInstance(h.tray, FakeTray)
            self.assertIsInstance(h.hotkey, FakeHotkey)
            self.assertIs(h.desktop._tray, h.tray)
            self.assertIsNotNone(h.desktop._hotkey)
            self.assertIsInstance(h.desktop._hotkey, FakeHotkey)
            self.assertTrue(h.hotkey.register("Ctrl+Alt+L"))
            self.assertFalse(h.hotkey.register("Ctrl+"))
            h.close()
            self.assertFalse(h._context.root.exists(), "owned fallback context should be cleaned up")

            self.assertEqual({k: os.environ.get(k) for k in TARGET_ENV_KEYS}, env_before)
            self.assertEqual(tempfile.tempdir, tempdir_before)
            self.assertIs(QStandardPaths.writableLocation, wl_before)
            self.assertEqual(QStandardPaths.isTestModeEnabled(), tm_before)
            if qapp_before is not None:
                self.assertIs(QApplication.instance(), qapp_before)
            pump(0.05)
        finally:
            if h is not None:
                h.close()
            shutil.rmtree(run, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
