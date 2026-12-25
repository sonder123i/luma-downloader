"""Offline unit tests for scripts/probe_core_suites.py.

Never runs the seven candidate test modules to manufacture outcomes. All
adversarial cases use a temporary tree, an injected fake runner, or synthetic
test modules written by these tests into an isolated temporary tree under
.tmp/batch-3/005B. Never invokes gate.py suites (ci/release/tray).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "probe_core_suites.py"
TMP_PARENT = ROOT / ".tmp" / "batch-3" / "005B"

EXPECTED_MODULES = (
    "tests.test_fault_injection",
    "tests.test_queue_regression",
    "tests.test_business_audit_regressions",
    "tests.test_public_network",
    "tests.test_output_pipeline",
    "tests.test_core_update_prefs",
    "tests.test_r2_mirror",
)

EXPECTED_STATIC_SAFE = {
    "test_fault_injection": True,
    "test_queue_regression": True,
    "test_business_audit_regressions": True,
    "test_public_network": True,
    "test_output_pipeline": True,
    "test_core_update_prefs": True,
    "test_r2_mirror": True,
}

_spec = importlib.util.spec_from_file_location("probe_core_suites_under_test", SCRIPT_PATH)
probe = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = probe
_spec.loader.exec_module(probe)


def summary_text(
    tests_run: int = 2,
    *,
    failures: int = 0,
    errors: int = 0,
    skipped: int = 0,
    expected_failures: int = 0,
    unexpected_successes: int = 0,
    rc_unused: int | None = None,
) -> str:
    del rc_unused
    payload = {
        "v": 1,
        "testsRun": tests_run,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "expectedFailures": expected_failures,
        "unexpectedSuccesses": unexpected_successes,
    }
    return "child noise line\n" + probe.RESULT_MARKER + json.dumps(payload) + "\n"


def completed(stdout: str = "", rc: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr="")


def pass_completed() -> subprocess.CompletedProcess[str]:
    return completed(summary_text(2), 0)


def fail_completed() -> subprocess.CompletedProcess[str]:
    return completed(summary_text(2, failures=1), 1)


class ProbeTestBase(unittest.TestCase):
    def setUp(self) -> None:
        TMP_PARENT.mkdir(parents=True, exist_ok=True)
        self.base = Path(
            tempfile.mkdtemp(prefix="ut space ", dir=str(TMP_PARENT))
        )
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)

    def synth_spec(
        self,
        root: Path,
        key: str,
        *,
        static_safe: bool = True,
        create_file: bool = True,
    ) -> "probe.CandidateSpec":
        if create_file:
            path = root / "tests" / f"test_synth_{key}.py"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "# synthetic placeholder; not executed by fake runner tests\n",
                encoding="utf-8",
            )
        return probe.CandidateSpec(
            key=key,
            module=f"tests.test_synth_{key}",
            static_safe=static_safe,
            static_note="synthetic static note",
        )

    def call_main(self, argv: list[str]):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = probe.main(argv)
        return code, out.getvalue(), err.getvalue()


class StaticWhitelistTests(ProbeTestBase):
    def test_fixed_whitelist_exact_seven_modules_and_static_disposition(self) -> None:
        self.assertEqual(
            tuple(spec.module for spec in probe.CANDIDATES), EXPECTED_MODULES
        )
        self.assertEqual(len({spec.key for spec in probe.CANDIDATES}), 7)
        for spec in probe.CANDIDATES:
            stem = spec.module.rsplit(".", 1)[-1]
            self.assertEqual(spec.key, stem.removeprefix("test_"))
            self.assertEqual(
                spec.static_safe, EXPECTED_STATIC_SAFE[stem], spec.module
            )
            self.assertTrue(spec.static_note)
            self.assertNotIn("Users", spec.static_note)

    def test_preview_zero_subprocess_no_tmp_creation_and_no_pass_label(self) -> None:
        with mock.patch.object(
            probe.subprocess,
            "run",
            side_effect=AssertionError("preview must not spawn subprocesses"),
        ) as run_mock:
            with mock.patch.object(
                probe.tempfile,
                "mkdtemp",
                side_effect=AssertionError("preview must not create dirs"),
            ) as mkdtemp_mock:
                code, out, err = self.call_main([])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        run_mock.assert_not_called()
        mkdtemp_mock.assert_not_called()
        for module in EXPECTED_MODULES:
            self.assertIn(module, out)
        self.assertIn("PREVIEW", out)
        self.assertIn("0 subprocesses", out)
        self.assertNotIn(": PASS", out)
        for stem, safe in EXPECTED_STATIC_SAFE.items():
            if not safe:
                self.assertIn(stem, out)

    def test_unknown_or_out_of_scope_arguments_rejected_with_2(self) -> None:
        bad_argv = [
            ["tests.test_r2_mirror"],
            ["tests.test_public_network", "--run"],
            ["--module", "tests.test_r2_mirror"],
            ["--modules", "tests.test_r2_mirror"],
            ["--out", "report.json"],
            ["--output-dir", "somewhere"],
            ["--command", "echo hi"],
            ["--python", "other-python"],
            ["--run", "tests.test_r2_mirror"],
            ["--run=true"],
            ["--run", "--run"],
            ["--dry-run"],
            ["--suite", "ci"],
            ["ci"],
            ["release"],
            ["tray"],
            ["-x"],
        ]
        for args in bad_argv:
            with self.subTest(args=args):
                with mock.patch.object(
                    probe.subprocess, "run", side_effect=AssertionError("spawn")
                ) as run_mock:
                    code, out, err = self.call_main(args)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("usage:", err)
                run_mock.assert_not_called()

    def test_child_environment_isolated_and_parent_env_unchanged(self) -> None:
        overrides = {
            "QT_QPA_PLATFORM": "windows",
            "C10_RENDER": "1",
            "PYTHONPATH": "Z:/fake-path",
            "PYTHONNOUSERSITE": "0",
            "LUMA_R2_SECRET_ACCESS_KEY": "synthetic-secret-value",
            "LUMA_R2_ACCESS_KEY_ID": "synthetic-access-id",
            "LUMA_UPDATE_SIGNING_KEY_PEM": "synthetic-key-pem",
        }
        profile = self.base / "profile with spaces"
        with mock.patch.dict(os.environ, overrides, clear=False):
            os.environ.pop("QT_QPA_FONTDIR", None)
            before = dict(os.environ)
            env = probe.child_environment(profile)
            self.assertEqual(dict(os.environ), before)
        self.assertIsNot(env, os.environ)
        self.assertEqual(env["QT_QPA_PLATFORM"], "offscreen")
        self.assertEqual(env["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(env["PYTHONUTF8"], "1")
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(env["QT_QPA_FONTDIR"], r"C:\Windows\Fonts")
        for key in (
            "C10_RENDER",
            "PYTHONPATH",
            "LUMA_R2_SECRET_ACCESS_KEY",
            "LUMA_R2_ACCESS_KEY_ID",
            "LUMA_UPDATE_SIGNING_KEY_PEM",
        ):
            self.assertNotIn(key, env)
        for key in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            self.assertTrue(Path(env[key]).is_dir(), key)
            self.assertTrue(Path(env[key]).is_relative_to(profile), key)

        base_env = {"QT_QPA_FONTDIR": "Z:/custom fonts", "KEEP_ME": "1"}
        env2 = probe.child_environment(profile, base_env=base_env)
        self.assertEqual(base_env, {"QT_QPA_FONTDIR": "Z:/custom fonts", "KEEP_ME": "1"})
        self.assertEqual(env2["QT_QPA_FONTDIR"], "Z:/custom fonts")
        self.assertEqual(env2["KEEP_ME"], "1")


class FakeRunnerExecutionTests(ProbeTestBase):
    def test_command_and_spawn_kwargs_and_per_module_env(self) -> None:
        root = self.base / "repo tree with spaces"
        root.mkdir(parents=True)
        specs = (
            self.synth_spec(root, "alpha"),
            self.synth_spec(root, "beta"),
        )
        calls: list[tuple[list[str], dict]] = []

        def fake_runner(args, **kwargs):
            calls.append((list(args), dict(kwargs)))
            return pass_completed()

        cwd_before = Path.cwd()
        env_before = dict(os.environ)
        results = probe.execute_plan(
            specs=specs,
            execute=True,
            root=root,
            timeout=37.5,
            runner=fake_runner,
            tmp_base=self.base / "tmp base with spaces",
        )
        self.assertEqual(Path.cwd(), cwd_before)
        self.assertEqual(dict(os.environ), env_before)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["status"] == "PASS" for r in results))
        self.assertEqual(probe.overall_exit_code(results), 0)
        self.assertEqual(len(calls), 2)
        env_ids = set()
        for call_args, kwargs in calls:
            self.assertEqual(call_args[:3], [sys.executable, "-B", "-c"])
            self.assertEqual(len(call_args), 5)
            self.assertIs(kwargs["shell"], False)
            self.assertIs(kwargs["check"], False)
            self.assertEqual(kwargs["cwd"], str(root))
            self.assertEqual(kwargs["timeout"], 37.5)
            self.assertEqual(kwargs["encoding"], "utf-8")
            self.assertIs(kwargs["capture_output"], True)
            self.assertIsNot(kwargs["env"], os.environ)
            self.assertEqual(kwargs["env"]["QT_QPA_PLATFORM"], "offscreen")
            env_ids.add(id(kwargs["env"]))
            self.assertTrue(
                Path(kwargs["env"]["TEMP"]).is_relative_to(
                    self.base / "tmp base with spaces"
                )
            )
        self.assertEqual(len(env_ids), 2)
        self.assertEqual(calls[0][0][-1], "tests.test_synth_alpha")
        self.assertEqual(calls[1][0][-1], "tests.test_synth_beta")
        tmp_base = self.base / "tmp base with spaces"
        if tmp_base.exists():
            self.assertEqual(list(tmp_base.iterdir()), [])

    def test_failure_continues_to_remaining_modules(self) -> None:
        root = self.base / "repo"
        specs = tuple(self.synth_spec(root, k) for k in ("one", "two", "three"))
        queue = [fail_completed(), pass_completed(), pass_completed()]

        def fake_runner(args, **kwargs):
            del args, kwargs
            return queue.pop(0)

        results = probe.execute_plan(
            specs=specs, execute=True, root=root, runner=fake_runner, tmp_base=self.base
        )
        self.assertEqual(
            [r["status"] for r in results], ["FAIL", "PASS", "PASS"]
        )
        self.assertEqual(queue, [])
        self.assertEqual(results[0]["failures"], 1)
        self.assertEqual(probe.overall_exit_code(results), 1)

    def test_timeout_continues_and_never_leaks_partial_output(self) -> None:
        root = self.base / "repo"
        specs = tuple(self.synth_spec(root, k) for k in ("hang", "after"))
        calls = []

        def fake_runner(args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired(
                    cmd="synthetic",
                    timeout=kwargs["timeout"],
                    output=b"partial secret C:\\Users\\victim\\out",
                )
            return pass_completed()

        results = probe.execute_plan(
            specs=specs,
            execute=True,
            root=root,
            timeout=0.25,
            runner=fake_runner,
            tmp_base=self.base,
        )
        self.assertEqual([r["status"] for r in results], ["TIMEOUT", "PASS"])
        self.assertEqual(len(calls), 2)
        self.assertIsNone(results[0]["returncode"])
        rendered = json.dumps(results) + self.call_main_preview_text(results)
        self.assertNotIn("victim", rendered)
        self.assertNotIn("partial secret", rendered)
        self.assertEqual(probe.overall_exit_code(results), 1)

    def call_main_preview_text(self, results) -> str:
        return probe.format_results(results)

    def test_missing_module_file_not_spawned_exit_3_and_others_continue(self) -> None:
        root = self.base / "repo"
        missing = self.synth_spec(root, "absent", create_file=False)
        present = self.synth_spec(root, "present", create_file=True)
        with mock.patch.object(
            probe.subprocess, "run", return_value=pass_completed()
        ) as run_mock:
            results = probe.execute_plan(
                specs=(missing, present),
                execute=True,
                root=root,
                runner=None,
                tmp_base=self.base,
            )
            self.assertEqual(run_mock.call_count, 1)
        self.assertEqual(results[0]["status"], "MISSING_MODULE")
        self.assertFalse(results[0]["spawned"])
        self.assertEqual(results[1]["status"], "PASS")
        self.assertEqual(probe.overall_exit_code(results), 3)

    def test_import_or_missing_dependency_error_summary_is_fail(self) -> None:
        root = self.base / "repo"
        spec = self.synth_spec(root, "dep_missing")
        out = summary_text(1, errors=1)
        with mock.patch.object(
            probe.subprocess, "run", return_value=completed(out, rc=1)
        ):
            results = probe.execute_plan(
                specs=(spec,), execute=True, root=root, tmp_base=self.base
            )
        self.assertEqual(results[0]["status"], "FAIL")
        self.assertEqual(results[0]["errors"], 1)
        self.assertEqual(probe.overall_exit_code(results), 1)

    def test_launch_error_continues_and_does_not_leak_path(self) -> None:
        root = self.base / "repo"
        specs = tuple(self.synth_spec(root, k) for k in ("broken", "good"))
        calls = []

        def fake_runner(args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                raise OSError("cannot execute C:\\Users\\privateuser\\bin\\python.exe")
            return pass_completed()

        results = probe.execute_plan(
            specs=specs, execute=True, root=root, runner=fake_runner, tmp_base=self.base
        )
        self.assertEqual([r["status"] for r in results], ["LAUNCH_ERROR", "PASS"])
        self.assertEqual(len(calls), 2)
        text = probe.format_results(results)
        self.assertNotIn("privateuser", text)
        self.assertNotIn("C:\\Users", text)
        self.assertIn("OSError", results[0]["reason"])
        self.assertEqual(probe.overall_exit_code(results), 1)

    def test_skips_and_unexpected_success_not_plain_pass(self) -> None:
        root = self.base / "repo"
        specs = tuple(self.synth_spec(root, k) for k in ("some", "all", "ux"))
        outputs = [
            completed(summary_text(4, skipped=1), 0),
            completed(summary_text(2, skipped=2), 0),
            completed(summary_text(3, unexpected_successes=1), 0),
        ]
        def runner(args, **kwargs):
            del args, kwargs
            return outputs.pop(0)
        results = probe.execute_plan(
            specs=specs, execute=True, root=root, runner=runner, tmp_base=self.base
        )
        self.assertEqual(
            [r["status"] for r in results],
            ["PARTIAL_SKIP", "PARTIAL_SKIP", "FAIL"],
        )
        self.assertEqual([r["skipped"] for r in results[:2]], [1, 2])
        self.assertEqual(results[2]["unexpected_successes"], 1)
        self.assertEqual(probe.overall_exit_code(results), 1)

        only_skip_specs = (self.synth_spec(root, "onlyskip"),)
        with mock.patch.object(
            probe.subprocess,
            "run",
            return_value=completed(summary_text(2, skipped=1), 0),
        ):
            skip_results = probe.execute_plan(
                specs=only_skip_specs, execute=True, root=root, tmp_base=self.base
            )
        self.assertNotEqual(skip_results[0]["status"], "PASS")
        self.assertEqual(probe.overall_exit_code(skip_results), 3)

    def test_empty_suite_zero_tests_not_pass(self) -> None:
        root = self.base / "repo"
        spec = self.synth_spec(root, "empty")
        with mock.patch.object(
            probe.subprocess,
            "run",
            return_value=completed(summary_text(0), 0),
        ):
            results = probe.execute_plan(
                specs=(spec,), execute=True, root=root, tmp_base=self.base
            )
        self.assertEqual(results[0]["status"], "EMPTY_SUITE")
        self.assertNotEqual(results[0]["status"], "PASS")
        self.assertEqual(probe.overall_exit_code(results), 3)

    def test_no_summary_with_rc0_not_pass_and_human_ok_ignored(self) -> None:
        root = self.base / "repo"
        spec = self.synth_spec(root, "nosummary")
        human_ok = "....................\nRan 20 tests in 0.12s\n\nOK\n"
        with mock.patch.object(
            probe.subprocess, "run", return_value=completed(human_ok, 0)
        ):
            results = probe.execute_plan(
                specs=(spec,), execute=True, root=root, tmp_base=self.base
            )
        self.assertEqual(results[0]["status"], "NO_SUMMARY")
        self.assertNotEqual(results[0]["status"], "PASS")
        self.assertEqual(probe.overall_exit_code(results), 3)

        with mock.patch.object(
            probe.subprocess,
            "run",
            return_value=completed(probe.RESULT_MARKER + "{broken\n", 0),
        ):
            bad = probe.execute_plan(
                specs=(spec,), execute=True, root=root, tmp_base=self.base
            )
        self.assertEqual(bad[0]["status"], "INVALID_SUMMARY")
        self.assertEqual(probe.overall_exit_code(bad), 3)

    def test_invalid_summary_shapes_all_exit_3(self) -> None:
        root = self.base / "repo"
        spec = self.synth_spec(root, "shapes")
        invalid_payloads = [
            {"v": 0, "testsRun": 1, "failures": 0, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": True, "testsRun": 1, "failures": 0, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": 1, "testsRun": True, "failures": 0, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": 1, "testsRun": "1", "failures": 0, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": 1, "testsRun": 1.5, "failures": 0, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": 1, "testsRun": -1, "failures": 0, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": 1, "testsRun": 1, "failures": -1, "errors": 0, "skipped": 0, "expectedFailures": 0, "unexpectedSuccesses": 0},
            {"v": 1, "testsRun": 1},
            [1, 2, 3],
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                raw = probe.RESULT_MARKER + json.dumps(payload) + "\n"
                with mock.patch.object(
                    probe.subprocess, "run", return_value=completed(raw, 0)
                ):
                    results = probe.execute_plan(
                        specs=(spec,), execute=True, root=root, tmp_base=self.base
                    )
                self.assertEqual(results[0]["status"], "INVALID_SUMMARY")
                self.assertNotEqual(results[0]["status"], "PASS")
                self.assertEqual(probe.overall_exit_code(results), 3)

    def test_abnormal_exit_and_nonzero_rc_despite_pass_summary(self) -> None:
        root = self.base / "repo"
        spec = self.synth_spec(root, "abnormal")
        for rc, out in ((137, ""), (-1073741819, "boom"), (2, summary_text(4))):
            with self.subTest(rc=rc):
                with mock.patch.object(
                    probe.subprocess, "run", return_value=completed(out, rc)
                ):
                    results = probe.execute_plan(
                        specs=(spec,), execute=True, root=root, tmp_base=self.base
                    )
                self.assertEqual(results[0]["status"], "EXIT_NONZERO")
                self.assertNotEqual(results[0]["status"], "PASS")
                self.assertEqual(probe.overall_exit_code(results), 1)

    def test_mixed_exit_code_priority_and_blocked_never_spawned(self) -> None:
        root = self.base / "repo"
        ok = self.synth_spec(root, "ok")
        blocked = self.synth_spec(root, "blocked", static_safe=False)
        missing = self.synth_spec(root, "miss", create_file=False)
        skip = self.synth_spec(root, "skip")
        bad = self.synth_spec(root, "bad")

        def run_with(queue):
            calls = []

            def fake_runner(args, **kwargs):
                del args, kwargs
                calls.append(len(calls))
                item = queue.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item

            results = probe.execute_plan(
                specs=(ok, blocked, missing, skip, bad),
                execute=True,
                root=root,
                runner=fake_runner,
                tmp_base=self.base,
            )
            # Only ok, skip, bad have files and static_safe=True.
            self.assertEqual(len(calls), 3)
            return results

        pass_skip_results = run_with(
            [pass_completed(), completed(summary_text(2, skipped=1), 0), pass_completed()]
        )
        self.assertEqual(pass_skip_results[1]["status"], "BLOCKED_STATIC")
        self.assertFalse(pass_skip_results[1]["spawned"])
        self.assertEqual(pass_skip_results[2]["status"], "MISSING_MODULE")
        self.assertEqual(probe.overall_exit_code(pass_skip_results), 3)

        fail_results = run_with(
            [pass_completed(), completed(summary_text(2, skipped=1), 0), fail_completed()]
        )
        self.assertEqual(probe.overall_exit_code(fail_results), 1)
        self.assertEqual(
            probe.overall_exit_code(
                [dict(r, exit_class=3) for r in fail_results[:1]]
                + [dict(fail_results[-1], status="TIMEOUT", exit_class=1)]
            ),
            1,
        )
        self.assertEqual(probe.overall_exit_code([]), 3)

    def test_expected_failure_cannot_be_pass(self):
        result = probe.classify_outcome(0, stdout_text=summary_text(1, expected_failures=1))
        self.assertEqual(result[:2], ("EXPECTED_FAILURE", 3))

    def test_fixed_candidates_run_plan_only_spawns_static_safe(self) -> None:
        spawned_modules = []

        def fake_runner(args, **kwargs):
            spawned_modules.append(args[-1])
            self.assertEqual(kwargs["cwd"], str(ROOT))
            self.assertEqual(kwargs["env"]["QT_QPA_PLATFORM"], "offscreen")
            return pass_completed()

        with mock.patch.object(probe.subprocess, "run", side_effect=fake_runner) as m:
            results = probe.execute_plan(execute=True, root=ROOT, tmp_base=self.base)
            self.assertEqual(m.call_count, 7)
        expected_spawned = [
            s.module for s in probe.CANDIDATES if s.static_safe
        ]
        self.assertEqual(spawned_modules, expected_spawned)
        self.assertEqual(len(expected_spawned), 7)
        self.assertTrue(all(r["status"] == "PASS" for r in results))
        self.assertEqual(probe.overall_exit_code(results), 0)

    def test_conflicting_or_impossible_results_never_pass(self):
        for raw in (summary_text(1, expected_failures=2),
                    summary_text(1, failures=1) + summary_text(1)):
            with self.subTest(raw=raw):
                result = probe.classify_outcome(0, stdout_text=raw)
                self.assertEqual(result[:2], ("INVALID_SUMMARY", 3))


class RealSubprocessIntegrationTests(ProbeTestBase):
    def write_module(self, root: Path, stem: str, body: str) -> None:
        path = root / "tests" / f"{stem}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")

    def test_real_child_process_pass_fail_continue_and_env(self) -> None:
        root = self.base / "synthetic repo with spaces"
        root.mkdir(parents=True)
        self.write_module(
            root,
            "test_real_ok",
            (
                "import os, sys, unittest\n"
                "class OkTest(unittest.TestCase):\n"
                "    def test_env(self):\n"
                "        self.assertEqual(os.environ.get('QT_QPA_PLATFORM'), 'offscreen')\n"
                "        self.assertEqual(os.environ.get('PYTHONNOUSERSITE'), '1')\n"
                "        self.assertTrue(sys.flags.no_user_site)\n"
                "        self.assertEqual(os.environ.get('PYTHONUTF8'), '1')\n"
            ),
        )
        self.write_module(
            root,
            "test_real_fail",
            (
                "import unittest\n"
                "class FailTest(unittest.TestCase):\n"
                "    def test_fail(self):\n"
                "        self.fail('intended synthetic failure')\n"
            ),
        )
        ok_spec = probe.CandidateSpec("real_ok", "tests.test_real_ok", True, "synthetic")
        fail_spec = probe.CandidateSpec("real_fail", "tests.test_real_fail", True, "synthetic")
        env_before = dict(os.environ)
        tmp_base = self.base / "real tmp base"
        results = probe.execute_plan(
            specs=(fail_spec, ok_spec),
            execute=True,
            root=root,
            timeout=30,
            tmp_base=tmp_base,
        )
        self.assertEqual([r["status"] for r in results], ["FAIL", "PASS"])
        self.assertEqual(results[0]["tests_run"], 1)
        self.assertEqual(results[0]["failures"], 1)
        self.assertEqual(results[1]["tests_run"], 1)
        self.assertEqual(results[1]["failures"], 0)
        self.assertEqual(probe.overall_exit_code(results), 1)
        self.assertEqual(dict(os.environ), env_before)
        self.assertTrue(tmp_base.is_dir())
        self.assertEqual(list(tmp_base.iterdir()), [])

    def test_real_child_timeout_killed_and_next_module_runs(self) -> None:
        root = self.base / "timeout repo with spaces"
        root.mkdir(parents=True)
        self.write_module(
            root,
            "test_real_hang",
            (
                "import time, unittest\n"
                "class HangTest(unittest.TestCase):\n"
                "    def test_hang(self):\n"
                "        time.sleep(30)\n"
            ),
        )
        self.write_module(
            root,
            "test_real_after",
            (
                "import unittest\n"
                "class AfterTest(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n"
            ),
        )
        hang = probe.CandidateSpec("hang", "tests.test_real_hang", True, "synthetic")
        after = probe.CandidateSpec("after", "tests.test_real_after", True, "synthetic")
        started = time.perf_counter()
        results = probe.execute_plan(
            specs=(hang, after),
            execute=True,
            root=root,
            timeout=2.0,
            tmp_base=self.base / "timeout tmp base",
        )
        elapsed = time.perf_counter() - started
        self.assertEqual([r["status"] for r in results], ["TIMEOUT", "PASS"])
        self.assertLess(elapsed, 20.0)
        self.assertEqual(probe.overall_exit_code(results), 1)

    def test_real_cli_preview_bad_args_and_missing_tree_run(self) -> None:
        env = os.environ.copy()
        for args, want in (
            ([], 0),
            (["--help"], 0),
            (["--unknown"], 2),
            (["--run", "extra"], 2),
        ):
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPT_PATH), *args],
                cwd=str(self.base),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=30,
            )
            self.assertEqual(proc.returncode, want, proc.stderr)
            if want == 0 and not args:
                self.assertIn("PREVIEW", proc.stdout)
                self.assertIn("0 subprocesses", proc.stdout)
                self.assertNotIn(": PASS", proc.stdout)

        tree = self.base / "empty repo tree with spaces"
        (tree / "scripts").mkdir(parents=True)
        shutil.copyfile(SCRIPT_PATH, tree / "scripts" / "probe_core_suites.py")
        proc = subprocess.run(
            [sys.executable, "-B", str(tree / "scripts" / "probe_core_suites.py"), "--run"],
            cwd=str(tree),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertIn("MISSING_MODULE", proc.stdout)
        self.assertEqual(proc.stdout.count(": MISSING_MODULE "), 7)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
