"""Targeted regressions for the three Windows release-checkout fixes.

1. Pinned SHA-256 inputs keep LF bytes under Windows core.autocrlf=true.
2. Portable ZIP ships a root LICENSE matching licenses/LICENSE so
   build_inno_setup.py --zip works and verify_portable checks it.
3. Diagnostic launcher verification survives English Windows code pages by
   running a byte-identical ASCII-named copy of the real launcher.
"""
from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import build_portable as bp  # noqa: E402
import verify_portable as vp  # noqa: E402
from link_downloader import release_meta as meta  # noqa: E402
from test_review_release import BuildInputFixture, sha  # noqa: E402


class GitAttributesLineEndingTest(unittest.TestCase):
    def test_pinned_inputs_force_lf(self):
        rules = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
        # Compare each snapshot to its own pins while preparing an uncommitted version bump.
        head_source = subprocess.check_output(["git", "show", "HEAD:link_downloader/release_meta.py"], cwd=ROOT)
        head_pins = next(ast.literal_eval(node.value) for node in ast.parse(head_source).body
                         if isinstance(node, ast.Assign) and any(
                             isinstance(t, ast.Name) and t.id == "INPUTS" for t in node.targets))
        self.assertEqual(set(head_pins), set(meta.INPUTS))
        pinned = set(meta.INPUTS) | {".python-version"}
        for name in sorted(pinned):
            rule = next((line.strip() for line in rules
                         if line.strip().split()[0].lstrip("/") == name), None)
            self.assertIsNotNone(rule, f"missing .gitattributes rule for {name}")
            self.assertIn("text eol=lf", rule, f"{name} is not forced to LF")
            blob = subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=ROOT)
            self.assertNotIn(b"\r\n", blob, f"tracked {name} has CRLF in git")
            working = (ROOT / name).read_bytes()
            self.assertNotIn(b"\r\n", working, f"working {name} has CRLF")
            if name in meta.INPUTS:
                self.assertEqual(hashlib.sha256(blob).hexdigest(), head_pins[name])
                self.assertEqual(hashlib.sha256(working).hexdigest(), meta.INPUTS[name])


class RootLicenseBundleTest(unittest.TestCase):
    def test_build_stages_root_license_and_manifest_lists_it(self):
        fixture = BuildInputFixture(self)
        (fixture.root / "LICENSE").write_text("synthetic-root-license\n", encoding="utf-8")
        (fixture.root / "THIRD-PARTY-NOTICES.md").write_text("synthetic-notices\n", encoding="utf-8")
        target = fixture.bin_dir
        out = fixture.root / "out"
        with fixture.patches(), contextlib.redirect_stdout(io.StringIO()):
            result = bp.build(out, fixture.python_dir, fixture.site_packages, target)
        tree = Path(result["tree"])
        root_license = tree / "LICENSE"
        self.assertTrue(root_license.is_file())
        self.assertEqual(root_license.read_bytes(),
                         (tree / "licenses" / "LICENSE").read_bytes())
        sums = (tree / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn(f"{sha(root_license.read_bytes())}  LICENSE", sums)
        self.assertEqual(vp.verify_sums(tree), len(sums))

    def test_check_static_enforces_root_license_consistency(self):
        with tempfile.TemporaryDirectory(prefix="license-check-") as td:
            root = Path(td)
            for rel in ("LICENSE", "licenses/LICENSE", "build-info.json", "SHA256SUMS.txt",
                        "engines.lock.json", "link_downloader/__init__.py",
                        "link_downloader/__main__.py", "link_downloader/worker.py",
                        "link_downloader/download_job.py", "link_downloader/pan_engine.py",
                        "link_downloader/video_queue.py", "link_downloader/history.py",
                        "runtime/python/python.exe", "runtime/python/pythonw.exe",
                        "runtime/python/python312.dll", "runtime/python/Lib/site-packages/PySide6",
                        "runtime/python/Lib/site-packages/yt_dlp",
                        "runtime/python/Lib/site-packages/shiboken6",
                        "runtime/python/Lib/site-packages/curl_cffi",
                        "runtime/python/Lib/site-packages/PySide6/plugins/platforms/qwindows.dll",
                        ".tools/bin/ffmpeg.exe", ".tools/bin/ffprobe.exe",
                        ".tools/bin/deno.exe", ".tools/bin/pan-engine.exe",
                        "Luma.cmd", "Luma-Classic.cmd", "启动诊断.cmd", "使用说明.txt"):
                path = root / rel
                if rel.endswith("PySide6") or rel.endswith("yt_dlp") or rel.endswith("shiboken6") \
                        or rel.endswith("curl_cffi"):
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"x")
            (root / "engines.lock.json").write_text("[]", encoding="utf-8")
            (root / "licenses/LICENSE").write_bytes(b"project-license")
            (root / "LICENSE").write_bytes(b"project-license")
            vp.FAILURES.clear()
            with contextlib.redirect_stdout(io.StringIO()):
                vp.check_static(root)
            self.assertNotIn("bundle layout", vp.FAILURES)
            (root / "LICENSE").write_bytes(b"tampered-license")
            vp.FAILURES.clear()
            with contextlib.redirect_stdout(io.StringIO()):
                vp.check_static(root)
            self.assertIn("bundle layout", vp.FAILURES)
            (root / "LICENSE").unlink()
            vp.FAILURES.clear()
            with contextlib.redirect_stdout(io.StringIO()):
                vp.check_static(root)
            self.assertIn("bundle layout", vp.FAILURES)


class DiagnosticLauncherProbeTest(unittest.TestCase):
    def test_ascii_probe_runs_byte_identical_diagnostic_launcher(self):
        with tempfile.TemporaryDirectory(prefix="launcher-probe-check-") as td:
            work = Path(td)
            root = work / "bundle"
            root.mkdir()
            diagnostic = root / "启动诊断.cmd"
            diagnostic.write_bytes(b"@echo off\r\necho DIAG\r\nexit /b 0\r\n")
            (root / "Luma.cmd").write_bytes(b"@echo off\r\necho DEFAULT\r\n")
            (root / "Luma-Classic.cmd").write_bytes(b"@echo off\r\necho CLASSIC\r\n")
            (root / "link_downloader" / "__main__.py").parent.mkdir(parents=True)
            (root / "link_downloader" / "__main__.py").write_bytes(b"")
            calls = []

            def fake_run(command, **kwargs):
                calls.append((list(command), kwargs.get("cwd")))
                report = Path(kwargs["env"]["PORTABLE_LAUNCHER_REPORT"])
                report.write_text(json.dumps({
                    "executable": str(Path(kwargs["cwd"]) / "runtime" / "python" / "pythonw.exe"),
                    "executable_name": "pythonw.exe",
                    "prefix": str(Path(kwargs["cwd"]) / "runtime" / "python"),
                    "cwd": str(kwargs["cwd"]), "entry_arguments": [],
                    "sys_path": [], "pythonpath": "", "pythonhome": "",
                    "virtual_env": "", "path": "C:\\Windows\\system32;C:\\Windows",
                    "engines": ["pan-engine.exe", "ffmpeg.exe"],
                    "worker_ready": {"kind": "ready", "pid": 1234}, "worker_exit": 0,
                }), encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "Exit code: 0", "")

            with mock.patch.object(vp, "run", side_effect=fake_run), \
                 mock.patch.object(vp, "make_junction"), \
                 contextlib.redirect_stdout(io.StringIO()):
                vp.check_launchers(root, work)
            self.assertTrue(calls)
            first_cmd, first_cwd = calls[0]
            self.assertEqual(first_cmd, ["cmd", "/d", "/c", "diagnostic.cmd"])
            self.assertTrue(str(first_cwd).isascii())
            self.assertEqual((first_cwd / "diagnostic.cmd").read_bytes(), diagnostic.read_bytes())
            self.assertNotIn("launcher (diagnostic)", vp.FAILURES)


if __name__ == "__main__":
    unittest.main()
