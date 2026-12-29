"""Unit tests for android/tests/run_jvm.py using unittest and mocks only."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_jvm  # noqa: E402

BASE_TMP = run_jvm.ROOT / ".tmp" / "batch-1" / "003"
PARSER_OK_LINE = "PASS shared 10-line fixture and 6 routing cases"


def range_ok_output():
    lines = ["PASS Retry-After integer/HTTP-date/invalid parsing"] + [
        f'PASS mode {index} [full, bytes={300000 + index * 17}- "fixture-v1"]'
        for index in range(8)
    ]
    lines.extend([
        'PASS 429 HTTP-date and invalid Retry-After parsing/fallback',
        'PASS 416 complete verification, oversize stale reset and ETag-change redownload',
        'PASS crash snapshot, cancel verification and reuse [full, bytes=1234567- "fixture-v1"]',
        'PASS 65 MiB checkpoint spacing, largest gap 16777216',
        'PASS pause is not retried [full, bytes=300000- "fixture-v1"]',
        'PASS redirect keeps Range and checkpointProgress [full, bytes=300000- "fixture-v1", redir, bytes=300000- "fixture-v1"]',
        'PASS redirect downgrade and userinfo rejected',
        'PASS stable representation identity resumes across signed URL change [full, bytes=300000-]',
        'PASS SocketTimeout retries and probe timeout single-stream fallback',
        'PASS transient 503 retry vs non-retry 403/404/LowSpace',
        'PASS A01 delayed truncation preserves checkpoint on failed fallback and replaces cleanly',
    ])
    return "\n".join(lines) + "\n"


RANGE_OK = range_ok_output()
A09_SUITES = (
    ("core", 51, "PASS 51 A09 core checks"),
    ("batch", 33, "PASS 33 batch selection checks"),
    ("queue", 123, "PASS 123 queue state checks"),
    ("index", 16, "PASS 16 task index clearing checks"),
    ("exit", 27, "PASS 27 service exit checks"),
    ("document", 19, "PASS 19 document checks"),
)


def completed(stdout="", stderr="", code=0):
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)


def a09_ok_payload():
    return {
        "suites": [
            {"suite": name, "status": "passed", "output": line, "error": ""}
            for name, _count, line in A09_SUITES
        ],
        "passed": 6,
        "failed": 0,
    }


class RunJvmTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        BASE_TMP.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-", dir=str(BASE_TMP)))
        self.tmp_base = self.tmp / "task tmp space"
        patcher = mock.patch.object(run_jvm, "TMP_BASE", self.tmp_base)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    # -- helpers ---------------------------------------------------------

    def make_jdk(self, label):
        home = self.tmp / label
        bin_dir = home / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        names = ("java.exe", "javac.exe") if os.name == "nt" else ("java", "javac")
        for name in names:
            (bin_dir / name).write_text("", encoding="utf-8")
        return home

    def patch_versions(self, mapping, captured=None):
        def fake_version_run(cmd, **kwargs):
            if captured is not None:
                captured.append((list(cmd), kwargs))
            exe = Path(cmd[0]).resolve()
            home_label = exe.parent.parent.name
            if home_label not in mapping:
                raise AssertionError(f"unexpected version executable: {exe.name}")
            java_version, javac_version = mapping[home_label]
            if exe.name.lower() in ("java", "java.exe"):
                return completed(stderr=f'openjdk version "{java_version}" 2026-01-01\n')
            return completed(stdout=f"javac {javac_version}\n")
        return mock.patch("run_jvm.subprocess.run", side_effect=fake_version_run)

    def fake_selection(self, major=21, source="PATH"):
        home = str(self.tmp / "fake-jdk")
        chosen = run_jvm.JdkCandidate(
            source, ok=True, major=major, version=f"{major}.0.12.1", home=home)
        missing = run_jvm.JdkCandidate(
            "JAVA_HOME" if source == "PATH" else "PATH", reason="未设置")
        return run_jvm.EnvironmentSelection(
            java_home=chosen if source == "JAVA_HOME" else missing,
            path=chosen if source == "PATH" else missing,
            jdk=chosen,
            notes=[],
        )

    def fake_repo(self):
        root = self.tmp / "repo"
        android = root / "android"
        android.mkdir(parents=True, exist_ok=True)
        (android / "gradle/wrapper").mkdir(parents=True, exist_ok=True)
        for name in ("gradle/libs.versions.toml", "gradle/wrapper/gradle-wrapper.properties", "build.gradle.kts", "build.py", "gradle.properties", "settings.gradle.kts"):
            shutil.copy2(run_jvm.ROOT / "android" / name, android / name)
        return root

    def patch_script_runner(self, handlers, captured=None):
        def fake_run(cmd, **kwargs):
            if captured is not None:
                captured.append((list(cmd), kwargs))
            self.assertEqual(cmd[:2], [sys.executable, "-B"])
            script_name = Path(cmd[2]).name
            if script_name not in handlers:
                raise AssertionError(f"unexpected script execution: {script_name}")
            value = handlers[script_name]
            if isinstance(value, BaseException):
                raise value
            return value
        return mock.patch("run_jvm.subprocess.run", side_effect=fake_run)

    def run_cli(self, argv, env=None, root=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_jvm.main(argv, env=env, root=root)
        return code, out.getvalue(), err.getvalue()

    # -- CLI basics ------------------------------------------------------

    def test_list_needs_no_jdk_or_subprocess(self):
        with mock.patch.object(run_jvm, "probe_environment", side_effect=AssertionError("probed")), \
                mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            code, out, _ = self.run_cli(["--list"], env={})
        self.assertEqual(code, 0)
        positions = [out.index(name) for name in ("parser", "a09", "range")]
        self.assertEqual(positions, sorted(positions))

    def test_dry_run_plans_without_probing_or_spawning(self):
        with mock.patch.object(run_jvm, "probe_environment", side_effect=AssertionError("probed")), \
                mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            code, out, _ = self.run_cli(["--suite", "all", "--dry-run"], env={})
        self.assertEqual(code, 0)
        order = [out.index(name) for name in ("parser", "a09", "range")]
        self.assertEqual(order, sorted(order))
        self.assertIn("check_parser.py", out)
        self.assertIn("check_a09.py", out)
        self.assertIn("check_range.py", out)
        self.assertIn("127.0.0.1", out)

    def test_parameter_errors_exit_2(self):
        cases = [[], ["--dry-run"], ["--suite", "bogus"], ["--list", "--dry-run"]]
        with mock.patch.object(run_jvm, "probe_environment", side_effect=AssertionError("probed")), \
                mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            for argv in cases:
                with self.subTest(argv=argv):
                    code, _, err = self.run_cli(argv, env={})
                    self.assertEqual(code, 2)
                    self.assertTrue(err)

    # -- JDK probing and selection --------------------------------------

    def test_java_home_17_with_path_21_reports_difference_and_prefers_path(self):
        jh17 = self.make_jdk("jh17")
        path21 = self.make_jdk("jdk21")
        calls = []
        env = {"JAVA_HOME": str(jh17), "PATH": str(path21 / "bin")}
        with self.patch_versions({"jh17": ("17.0.16", "17.0.16"),
                                  "jdk21": ("21.0.12.1", "21.0.12.1")}, calls):
            selection = run_jvm.probe_environment(env)
        self.assertTrue(selection.java_home.ok)
        self.assertEqual(selection.java_home.major, 17)
        self.assertTrue(selection.path.ok)
        self.assertEqual(selection.path.major, 21)
        self.assertIs(selection.jdk, selection.path)
        self.assertEqual(selection.jdk.major, 21)
        self.assertTrue(selection.jvm_ready)
        self.assertTrue(selection.android_ready)
        notes = "；".join(selection.notes)
        self.assertIn("17", notes)
        self.assertIn("21", notes)
        self.assertEqual(len(calls), 4)
        for _cmd, kwargs in calls:
            self.assertIn("timeout", kwargs)
            self.assertEqual(kwargs["timeout"], run_jvm.TOOL_TIMEOUT)

    def test_wrong_java_home_and_usable_path_runs_scripts_with_path_jdk(self):
        path21 = self.make_jdk("jdk21")
        bin21 = path21 / "bin"
        env = {"JAVA_HOME": str(self.tmp / "missing-jdk"), "PATH": str(bin21)}
        captured = []

        def fake_run(cmd, **kwargs):
            if len(cmd) == 2 and cmd[1] == "-version":
                captured.append(("version", list(cmd), kwargs))
                exe = Path(cmd[0]).resolve()
                if exe.name.lower() in ("java", "java.exe"):
                    return completed(stderr='openjdk version "21.0.12.1" 2026-01-01\n')
                return completed(stdout="javac 21.0.12.1\n")
            captured.append(("script", list(cmd), kwargs))
            return completed(stdout=PARSER_OK_LINE + "\n")

        with mock.patch("run_jvm.subprocess.run", side_effect=fake_run):
            code, out, _ = self.run_cli(["--suite", "parser"], env=env)
        self.assertEqual(code, 0)
        script_calls = [item for item in captured if item[0] == "script"]
        self.assertEqual(len(script_calls), 1)
        child_env = script_calls[0][2]["env"]
        self.assertEqual(Path(child_env["JAVA_HOME"]).resolve(), path21.resolve())
        self.assertIn("JAVA_HOME 不可用", out)
        self.assertIn("PATH", out)
        version_calls = [item for item in captured if item[0] == "version"]
        self.assertEqual(len(version_calls), 2)
        self.assertTrue(all(Path(item[1][0]).resolve().parent == bin21.resolve()
                            for item in version_calls))

    def test_java_javac_mismatch_is_rejected(self):
        mixed = self.make_jdk("jdkMixed")
        with self.patch_versions({"jdkMixed": ("21.0.12.1", "17.0.16")}):
            selection = run_jvm.probe_environment({"JAVA_HOME": str(mixed), "PATH": ""})
        self.assertFalse(selection.java_home.ok)
        self.assertIn("不配套", selection.java_home.reason)
        self.assertIsNone(selection.jdk)
        self.assertFalse(selection.jvm_ready)
        with mock.patch.object(run_jvm, "probe_environment", return_value=selection), \
                mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            code, out, _ = self.run_cli(["--suite", "parser"], env={})
        self.assertEqual(code, 3)
        self.assertIn("BLOCKED", out)

    def test_path_java_and_javac_from_different_jdks_are_rejected(self):
        home_a = self.make_jdk("dirA")
        home_b = self.make_jdk("dirB")
        java_name, javac_name = (("java.exe", "javac.exe") if os.name == "nt" else ("java", "javac"))
        (home_a / "bin" / javac_name).unlink()
        (home_b / "bin" / java_name).unlink()
        env = {"PATH": os.pathsep.join([str(home_a / "bin"), str(home_b / "bin")])}
        with mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("version probe ran")):
            candidate = run_jvm.probe_path_jdk(env)
        self.assertFalse(candidate.ok)
        self.assertIn("不在同一 JDK", candidate.reason)

    def test_only_jdk_17_distinguishes_jvm_execution_from_android_build(self):
        jh17 = self.make_jdk("jh17")
        with self.patch_versions({"jh17": ("17.0.16", "17.0.16")}):
            selection = run_jvm.probe_environment({"JAVA_HOME": str(jh17), "PATH": ""})
        self.assertEqual(selection.jdk.major, 17)
        self.assertTrue(selection.jvm_ready)
        self.assertFalse(selection.android_ready)
        self.assertTrue(any("JDK 21" in note for note in selection.notes))

    def test_version_probe_timeout_marks_candidate_unusable(self):
        jh = self.make_jdk("jhSlow")
        with mock.patch("run_jvm.subprocess.run",
                        side_effect=subprocess.TimeoutExpired(cmd="java", timeout=1)):
            candidate = run_jvm.probe_java_home({"JAVA_HOME": str(jh)})
        self.assertFalse(candidate.ok)
        self.assertIn("超时", candidate.reason)

    def test_no_jdk_blocks_all_suites_exit_3(self):
        with mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            code, out, _ = self.run_cli(["--suite", "all"], env={"PATH": ""})
        self.assertEqual(code, 3)
        self.assertEqual(out.count("BLOCKED"), 4)  # 3 item lines + summary
        self.assertIn("0 PASS / 0 FAIL / 3 BLOCKED", out)

    # -- doctor ----------------------------------------------------------

    def test_doctor_without_sdk_reports_gap_but_jvm_runnable(self):
        repo = self.fake_repo()
        selection = self.fake_selection()
        with mock.patch.object(run_jvm, "probe_environment", return_value=selection), \
                mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            code, out, _ = self.run_cli(["--doctor"], env={"PATH": ""}, root=repo)
        self.assertEqual(code, 0)
        for text in ("== JVM 可用性 ==", "== Android 构建配置声明", "== 本机已发现条件",
                     "AGP 9.4.1", "compileSdk 37", "Gradle 9.6.0", "Build Tools 36.0.0",
                     "abortOnError=true（阻断）", "Gradle Wrapper: 缺失 3/4",
                     "Android SDK   : 未配置", "后续前置工作", "distributionSha256Sum",
                     "contents: read", "Lint", "仅只读探测", "不能据此声称构建通过"):
            self.assertIn(text, out)
        self.assertNotIn(str(repo), out)
        self.assertNotIn(str(run_jvm.ROOT), out)

    def test_legacy_lint_and_missing_wrapper_are_still_identified(self):
        repo = self.fake_repo()
        (repo / "android/gradle/wrapper/gradle-wrapper.properties").unlink()
        (repo / "android/build.gradle.kts").write_text("android { lint { abortOnError = false } }")
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()):
            code, out, _ = self.run_cli(["--doctor"], env={"PATH": ""}, root=repo)
        self.assertEqual(code, 0)
        self.assertIn("abortOnError=false（不阻断）", out)
        self.assertIn("Gradle Wrapper: 缺失 4/4", out)

    def test_doctor_without_any_jdk_still_completes(self):
        repo = self.fake_repo()
        with mock.patch("run_jvm.subprocess.run", side_effect=AssertionError("spawned")):
            code, out, _ = self.run_cli(["--doctor"], env={"PATH": ""}, root=repo)
        self.assertEqual(code, 0)
        self.assertIn("JVM 夹具  : 受阻", out)
        self.assertIn("子进程选择: 无可用 JDK", out)

    def test_probe_sdk_detects_platform_and_build_tools(self):
        sdk = self.tmp / "sdk"
        (sdk / "platforms" / "android-37").mkdir(parents=True)
        tools = sdk / "build-tools" / "36.0.0"
        tools.mkdir(parents=True)
        signer = "apksigner.bat" if os.name == "nt" else "apksigner"
        aligner = "zipalign.exe" if os.name == "nt" else "zipalign"
        (tools / signer).write_text("", encoding="utf-8")
        (tools / aligner).write_text("", encoding="utf-8")
        result = run_jvm.probe_sdk(self.fake_repo(), {"ANDROID_HOME": str(sdk)}, "37", "36.0.0")
        self.assertTrue(result["configured"])
        self.assertEqual(result["source"], "ANDROID_HOME")
        self.assertTrue(result["platform"])
        self.assertTrue(result["build_tools"])
        self.assertTrue(result["zipalign"])

        root = self.fake_repo()
        (root / "android" / "local.properties").write_text(
            "sdk.dir=" + str(sdk).replace("\\", "\\\\") + "\n", encoding="utf-8")
        result = run_jvm.probe_sdk(root, {}, "37", "36.0.0")
        self.assertTrue(result["configured"])
        self.assertEqual(result["source"], "android/local.properties")
        self.assertTrue(result["platform"])

    def test_missing_sdk_and_wrapper_do_not_block_jvm_suite(self):
        repo = self.fake_repo()
        handlers = {"check_parser.py": completed(stdout=PARSER_OK_LINE + "\n")}
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()):
            with self.patch_script_runner(handlers):
                code, out, _ = self.run_cli(["--suite", "parser"], env={"PATH": ""}, root=repo)
        self.assertEqual(code, 0)
        self.assertIn("PASS", out)

    # -- suite results and anomalies ------------------------------------

    def test_all_success_order_env_and_cleanup(self):
        captured = []
        handlers = {
            "check_parser.py": completed(stdout=PARSER_OK_LINE + "\n"),
            "check_a09.py": completed(stdout=json.dumps(a09_ok_payload())),
            "check_range.py": completed(stdout=RANGE_OK),
        }
        env = {"PATH": "", "JAVA_HOME": str(self.tmp / "old"), "CUSTOM_MARKER": "keep"}
        env_before = dict(env)
        os_before = dict(os.environ)
        selection = self.fake_selection()
        with mock.patch.object(run_jvm, "probe_environment", return_value=selection):
            with self.patch_script_runner(handlers, captured):
                code, out, _ = self.run_cli(["--suite", "all"], env=env)
        self.assertEqual(code, 0)
        self.assertEqual(env, env_before)
        self.assertEqual(dict(os.environ), os_before)
        self.assertIn("3 PASS / 0 FAIL / 0 BLOCKED", out)
        self.assertRegex(out, r"\(\d+\.\d{2}s\)")
        scripts = [Path(cmd[2]).name for cmd, _ in captured]
        self.assertEqual(scripts, ["check_parser.py", "check_a09.py", "check_range.py"])
        out_positions = [out.index(name) for name in ("parser:", "a09:", "range:")]
        self.assertEqual(out_positions, sorted(out_positions))
        task_dirs = []
        for cmd, kwargs in captured:
            self.assertEqual(cmd, [sys.executable, "-B",
                                   str(run_jvm.ROOT / "android/tests" / Path(cmd[2]).name)])
            self.assertEqual(kwargs["cwd"], str(run_jvm.ROOT))
            self.assertIs(kwargs["shell"], False)
            self.assertIsNot(kwargs["env"], env)
            child_env = kwargs["env"]
            for key in ("TEMP", "TMP", "TMPDIR"):
                self.assertEqual(child_env[key], child_env["TEMP"])
                self.assertTrue(child_env[key].startswith(str(self.tmp_base)))
                self.assertIn(" ", child_env[key])
            self.assertEqual(child_env["JAVA_HOME"], selection.jdk.home)
            self.assertEqual(child_env["PYTHONIOENCODING"], "utf-8")
            self.assertEqual(child_env["CUSTOM_MARKER"], "keep")
            task_dirs.append(child_env["TEMP"])
        self.assertEqual(len(set(task_dirs)), 1)
        self.assertFalse(Path(task_dirs[0]).exists())
        self.assertEqual(list(self.tmp_base.iterdir()) if self.tmp_base.exists() else [], [])

    def test_subprocess_nonzero_is_fail_and_redacts_paths(self):
        repo = run_jvm.ROOT
        secret_path = str(repo / "android" / "tests")
        handlers = {
            "check_parser.py": completed(
                code=2, stderr=f"error: boom at {secret_path}\nerror: second line at {self.tmp}\n"),
        }
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()):
            with self.patch_script_runner(handlers):
                code, out, _ = self.run_cli(["--suite", "parser"], env={"PATH": ""})
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
        self.assertIn("退出码 2", out)
        self.assertNotIn(secret_path, out)
        self.assertNotIn(str(repo), out)
        self.assertIn("<repo>", out)

    def test_a09_nonzero_reports_failed_suite(self):
        payload = a09_ok_payload()
        payload["suites"][2]["status"] = "failed"
        payload["suites"][2]["error"] = "AssertionError: case 7"
        payload["passed"] = 5
        payload["failed"] = 1
        handlers = {"check_a09.py": completed(stdout=json.dumps(payload), code=1)}
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()):
            with self.patch_script_runner(handlers):
                code, out, _ = self.run_cli(["--suite", "a09"], env={"PATH": ""})
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
        self.assertIn("退出码 1", out)
        self.assertIn("queue", out)

    def test_loopback_permission_denied_is_blocked_exit_3(self):
        handlers = {
            "check_range.py": completed(
                code=1, stderr='Exception in thread "main" java.net.BindException: Permission denied\n'
                               "\tat com.sun.net.httpserver.ServerImpl.bind(ServerImpl.java:100)\n"),
        }
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()):
            with self.patch_script_runner(handlers):
                code, out, _ = self.run_cli(["--suite", "range"], env={"PATH": ""})
        self.assertEqual(code, 3)
        self.assertIn("BLOCKED", out)
        self.assertIn("回环", out)
        self.assertIn("0 PASS / 0 FAIL / 1 BLOCKED", out)

    def test_ordinary_network_or_compile_failure_is_not_blocked(self):
        failures = (
            ("java.net.ConnectException: Connection refused", "FAIL"),
            ("java.lang.AssertionError: [full, bytes=1-]", "FAIL"),
            ("error: cannot find symbol\n  symbol: class RangeFile", "FAIL"),
            ("timeout: test did not finish", "FAIL"),
        )
        for stderr, expected in failures:
            with self.subTest(stderr=stderr):
                handlers = {"check_range.py": completed(code=1, stderr=stderr)}
                with mock.patch.object(run_jvm, "probe_environment",
                                       return_value=self.fake_selection()):
                    with self.patch_script_runner(handlers):
                        code, out, _ = self.run_cli(["--suite", "range"], env={"PATH": ""})
                self.assertEqual(code, 1)
                self.assertIn(expected, out)
                self.assertIn("0 PASS / 1 FAIL / 0 BLOCKED", out)
                self.assertNotIn("range: BLOCKED", out)

    def test_malformed_and_contradictory_outputs_are_anomalies(self):
        wrong_names = a09_ok_payload()
        wrong_names["suites"][0]["suite"] = "coreX"
        wrong_total = a09_ok_payload()
        wrong_total["suites"][0]["output"] = "PASS 50 A09 core checks"
        failed_but_exit_zero = a09_ok_payload()
        failed_but_exit_zero["suites"][1]["status"] = "failed"
        failed_but_exit_zero["suites"][1]["output"] = ""
        failed_but_exit_zero["passed"] = 6

        cases = (
            ("a09", "check_a09.py", completed(stdout="{not json"), "JSON"),
            ("a09", "check_a09.py", completed(stdout=""), "空输出"),
            ("a09", "check_a09.py", completed(stdout=json.dumps(wrong_names)), "套件名称"),
            ("a09", "check_a09.py", completed(stdout=json.dumps(wrong_total)), "参考"),
            ("a09", "check_a09.py", completed(stdout=json.dumps(failed_but_exit_zero)), "异常"),
            ("parser", "check_parser.py", completed(stdout=""), "空输出"),
            ("parser", "check_parser.py", completed(stdout="PASS shared 9-line fixture and 6 routing cases\n"), "参考"),
            ("parser", "check_parser.py", completed(stdout="something else\n"), "摘要"),
            ("range", "check_range.py", completed(stdout=""), "空输出"),
            ("range", "check_range.py", completed(stdout="\n".join(RANGE_OK.splitlines()[:13])), "参考"),
        )
        for suite, script, result, expected in cases:
            with self.subTest(suite=suite, expected=expected):
                with mock.patch.object(run_jvm, "probe_environment",
                                       return_value=self.fake_selection()):
                    with self.patch_script_runner({script: result}):
                        code, out, _ = self.run_cli(["--suite", suite], env={"PATH": ""})
                self.assertEqual(code, 1)
                self.assertIn("FAIL", out)
                self.assertIn("异常", out)
                self.assertIn(expected, out)

    def test_partial_failure_and_blocked_returns_1(self):
        handlers = {
            "check_parser.py": completed(code=1, stderr="java.lang.AssertionError: routing"),
            "check_a09.py": completed(stdout=json.dumps(a09_ok_payload())),
            "check_range.py": completed(code=1, stderr="java.net.BindException: Operation not permitted"),
        }
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()):
            with self.patch_script_runner(handlers):
                code, out, _ = self.run_cli(["--suite", "all"], env={"PATH": ""})
        self.assertEqual(code, 1)
        self.assertIn("1 PASS / 1 FAIL / 1 BLOCKED", out)

    def test_timeout_is_fail_not_blocked(self):
        def fake_run(cmd, **kwargs):
            self.assertEqual(kwargs["timeout"], run_jvm.SUITE_CONFIG["parser"]["timeout"])
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs["timeout"])
        with mock.patch.object(run_jvm, "probe_environment", return_value=self.fake_selection()), \
                mock.patch("run_jvm.subprocess.run", side_effect=fake_run):
            code, out, _ = self.run_cli(["--suite", "parser"], env={"PATH": ""})
        self.assertEqual(code, 1)
        self.assertIn("超时", out)
        self.assertIn("1 FAIL / 0 BLOCKED", out)
        self.assertNotIn("parser: BLOCKED", out)

    # -- rework counterexamples -----------------------------------------

    def test_range_requires_unique_ordered_scenario_identifiers(self):
        repeated = "PASS mode 0 []\n" * run_jvm.RANGE_REFERENCE
        lines = RANGE_OK.splitlines()
        cases = {
            "repeated_mode_0": repeated,
            "legacy_fake_loopback": "".join(
                f"PASS scenario {i} fake-loopback\n" for i in range(1, 20)),
            "duplicate_mode": "\n".join(
                [lines[0], lines[1], lines[1], *lines[3:]]) + "\n",
            "mode_10_not_mode_1": RANGE_OK.replace("PASS mode 1 ", "PASS mode 10 ", 1),
            "missing_one_duplicate_another": "\n".join([*lines[:-1], lines[0]]) + "\n",
            "reordered": "\n".join(list(reversed(lines))) + "\n",
            "unknown_line": "\n".join([*lines[:-1], "PASS scenario 19 fake-loopback"]) + "\n",
            "missing_one": "\n".join(lines[:-1]) + "\n",
        }
        for label, text in cases.items():
            with self.subTest(case=label):
                status, summary, _ = run_jvm.analyze_range_output(0, text, "")
                self.assertEqual(status, "FAIL")
                self.assertIn("异常", summary)
        dynamic = (RANGE_OK.replace("300000", "654321")
                   .replace("16777216", "13369344"))
        status, summary, _ = run_jvm.analyze_range_output(0, dynamic, "")
        self.assertEqual(status, "PASS")
        self.assertIn("脚本摘要", summary)

    def test_a09_requires_exact_labels_and_consistent_groups(self):
        wrong_label = a09_ok_payload()
        wrong_label["suites"][0]["output"] = "PASS 51 different checks"
        passed_with_error = a09_ok_payload()
        passed_with_error["suites"][0]["error"] = "AssertionError: stale failure"
        duplicate_group = a09_ok_payload()
        duplicate_group["suites"][1]["suite"] = "core"
        missing_group = a09_ok_payload()
        missing_group["suites"] = missing_group["suites"][:-1]
        missing_group["passed"] = 5
        wrong_group = a09_ok_payload()
        wrong_group["suites"][2]["suite"] = "queueX"
        unknown_output = a09_ok_payload()
        unknown_output["suites"][3]["output"] = "PASS 16 task index clearing checks extra"
        unknown_status = a09_ok_payload()
        unknown_status["suites"][3]["status"] = "skipped"
        wrong_count_label = a09_ok_payload()
        wrong_count_label["suites"][4]["output"] = "PASS 15 service exit checks"
        cases = {
            "same_count_wrong_label": wrong_label,
            "passed_with_nonempty_error": passed_with_error,
            "duplicate_group": duplicate_group,
            "missing_group": missing_group,
            "wrong_group": wrong_group,
            "unknown_output": unknown_output,
            "unknown_status": unknown_status,
            "same_label_wrong_count": wrong_count_label,
        }
        for label, payload in cases.items():
            with self.subTest(case=label):
                status, summary, _ = run_jvm.analyze_a09_output(
                    0, json.dumps(payload), "")
                self.assertEqual(status, "FAIL")
                self.assertIn("异常", summary)
        passed = run_jvm.analyze_a09_output(0, json.dumps(a09_ok_payload()), "")
        self.assertEqual(passed[0], "PASS")
        self.assertIn("脚本摘要", passed[1])

    def test_a09_malformed_json_shapes_are_rejected(self):
        suites = a09_ok_payload()["suites"]
        malformed = {
            "empty": "",
            "not_json": "{not json",
            "root_list": json.dumps([]),
            "suites_not_list": json.dumps({"suites": {}, "passed": 0, "failed": 0}),
            "entry_not_object": json.dumps({"suites": ["core"], "passed": 1, "failed": 0}),
            "passed_bool": json.dumps({"suites": suites, "passed": True, "failed": 0}),
            "output_not_string": json.dumps({
                "suites": [{**suites[0], "output": 51}, *suites[1:]],
                "passed": 6, "failed": 0}),
        }
        for label, text in malformed.items():
            with self.subTest(case=label):
                status, summary, _ = run_jvm.analyze_a09_output(0, text, "")
                self.assertEqual(status, "FAIL")
                self.assertIn("异常", summary)

    def test_range_failure_priority_and_permission_wording(self):
        mixed = (
            "java.lang.AssertionError: expected resume offset\n"
            'Exception in thread "main" java.net.SocketException: '
            "Permission denied: connect\n"
            "\tat sun.nio.ch.Net.connect0(Native Method)\n"
            "subprocess.CalledProcessError: Command '[...]' returned non-zero exit status 1.\n"
        )
        status, summary, _ = run_jvm.analyze_range_output(1, "", mixed)
        self.assertEqual(status, "FAIL")
        self.assertIn("退出码 1", summary)
        compile_mixed = (
            "RangeChecks.java:12: error: cannot find symbol\n"
            'Exception in thread "main" java.net.SocketException: '
            "Permission denied: connect\n"
        )
        self.assertEqual(
            run_jvm.analyze_range_output(1, "", compile_mixed)[0], "FAIL")

        connect_only = (
            'Exception in thread "main" java.net.SocketException: '
            "Permission denied: connect\n"
            "\tat sun.nio.ch.Net.connect0(Native Method)\n"
            "subprocess.CalledProcessError: Command '[...]' returned non-zero exit status 1.\n"
        )
        status, summary, _ = run_jvm.analyze_range_output(1, "", connect_only)
        self.assertEqual(status, "BLOCKED")
        self.assertIn("connect", summary)
        self.assertIn("连接", summary)
        self.assertNotIn("绑定", summary)
        self.assertNotIn("bind", summary)

        bind_only = (
            'Exception in thread "main" java.net.BindException: Permission denied\n'
            "\tat com.sun.net.httpserver.ServerImpl.bind(ServerImpl.java:100)\n"
            "subprocess.CalledProcessError: Command '[...]' returned non-zero exit status 1.\n"
        )
        status, summary, _ = run_jvm.analyze_range_output(1, "", bind_only)
        self.assertEqual(status, "BLOCKED")
        self.assertIn("bind", summary)
        self.assertIn("绑定", summary)

        ambiguous = (
            'Exception in thread "main" java.net.SocketException: Permission denied\n'
        )
        status, summary, _ = run_jvm.analyze_range_output(1, "", ambiguous)
        self.assertEqual(status, "BLOCKED")
        self.assertIn("回环权限受限", summary)

        parser_status = run_jvm.analyze_parser_output(1, "", connect_only)[0]
        self.assertEqual(parser_status, "FAIL")

    def test_mixed_range_business_failure_exits_1_not_blocked(self):
        mixed = (
            "java.lang.AssertionError: bad range\n"
            'Exception in thread "main" java.net.SocketException: '
            "Permission denied: connect\n"
        )
        handlers = {"check_range.py": completed(code=1, stderr=mixed)}
        with mock.patch.object(run_jvm, "probe_environment",
                               return_value=self.fake_selection()):
            with self.patch_script_runner(handlers):
                code, out, _ = self.run_cli(["--suite", "range"], env={"PATH": ""})
        self.assertEqual(code, 1)
        self.assertIn("range: FAIL", out)
        self.assertIn("0 PASS / 1 FAIL / 0 BLOCKED", out)
        self.assertNotIn("range: BLOCKED", out)

    def test_launch_missing_tool_blocked_but_general_io_error_fails(self):
        with mock.patch.object(run_jvm, "probe_environment",
                               return_value=self.fake_selection()):
            with mock.patch(
                    "run_jvm.subprocess.run",
                    side_effect=FileNotFoundError(2, "No such file", "SENTINEL-EXE")):
                code, out, err = self.run_cli(["--suite", "parser"], env={"PATH": ""})
        self.assertEqual(code, 3)
        self.assertIn("parser: BLOCKED", out)
        self.assertIn("1 BLOCKED", out)
        self.assertNotIn("SENTINEL-EXE", out + err)

        with mock.patch.object(run_jvm, "probe_environment",
                               return_value=self.fake_selection()):
            with mock.patch("run_jvm.subprocess.run",
                            side_effect=OSError(5, "simulated I/O error")):
                code, out, err = self.run_cli(["--suite", "parser"], env={"PATH": ""})
        self.assertEqual(code, 1)
        self.assertIn("parser: FAIL", out)
        self.assertIn("0 PASS / 1 FAIL / 0 BLOCKED", out)

    def test_redacts_synthetic_sentinels_for_all_path_forms(self):
        sentinel_root = Path(r"C:\SENTINEL-REPO Root\link")
        sentinel_temp = r"C:\SENTINEL-TMP Root\task tmp space\run-123"
        sentinel_home = r"C:\SENTINEL-HOME User\Profile"
        sentinel_old = r"C:\SENTINEL-OLD-JDK 17\jdk-17"
        sentinel_jdk = r"C:\SENTINEL-PATH-JDK 21\jdk-21"
        selection = run_jvm.EnvironmentSelection(
            java_home=run_jvm.JdkCandidate("JAVA_HOME", reason="未设置"),
            path=run_jvm.JdkCandidate("PATH", ok=True, major=21,
                                      version="21.0.12.1", home=sentinel_jdk),
            jdk=run_jvm.JdkCandidate("PATH", ok=True, major=21,
                                     version="21.0.12.1", home=sentinel_jdk),
            notes=[],
        )
        text = " ".join([
            sentinel_jdk + r"\bin\java.exe",
            sentinel_jdk.replace("\\", "/") + "/bin/javac.exe",
            sentinel_jdk.replace("\\", "\\\\") + r"\\bin\\java.exe",
            (sentinel_jdk.replace("\\", "/")).upper() + "/BIN/JAVA.EXE",
            sentinel_old + r"\bin\java.exe",
            str(sentinel_root) + r"\android\tests",
            sentinel_temp + r"\child",
            sentinel_home + r"\AppData",
        ])
        with mock.patch("run_jvm.Path.home", return_value=Path(sentinel_home)):
            redacted = run_jvm._redact_paths(
                text, sentinel_root, sentinel_temp,
                {"JAVA_HOME": sentinel_old}, selection)
        for marker in ("SENTINEL-PATH-JDK", "SENTINEL-OLD-JDK",
                       "SENTINEL-REPO", "SENTINEL-TMP", "SENTINEL-HOME"):
            self.assertNotIn(marker, redacted.upper())
        for label in ("<jdk>", "<JAVA_HOME>", "<repo>", "<tmp>", "~"):
            self.assertIn(label, redacted)

    def test_final_cli_output_redacts_selected_jdk_repo_temp_home_and_long_paths(self):
        sentinel_root = Path(r"C:\SENTINEL-REPO Root\link")
        sentinel_home = r"C:\SENTINEL-HOME User\Profile"
        sentinel_old = r"C:\SENTINEL-OLD-JDK 17\jdk-17"
        sentinel_jdk = (r"C:\SENTINEL-PATH-JDK 21 " + ("segment " * 30)
                        + r"\jdk-21")
        selection = run_jvm.EnvironmentSelection(
            java_home=run_jvm.JdkCandidate("JAVA_HOME", reason="不可用"),
            path=run_jvm.JdkCandidate("PATH", ok=True, major=21,
                                      version="21.0.12.1", home=sentinel_jdk),
            jdk=run_jvm.JdkCandidate("PATH", ok=True, major=21,
                                     version="21.0.12.1", home=sentinel_jdk),
            notes=[],
        )

        def fake_run(cmd, **kwargs):
            task_tmp = kwargs["env"]["TEMP"]
            escaped_jdk = sentinel_jdk.replace("\\", "\\\\")
            stderr = "\n".join([
                "error: raw at " + sentinel_jdk + r"\bin\javac.exe ; slash at "
                + sentinel_jdk.replace("\\", "/") + "/bin/javac.exe",
                "error: repr at " + escaped_jdk + r"\\bin\\java.exe ; case at "
                + sentinel_jdk.upper() + r"\BIN\JAVA.EXE",
                "error: selected fallback PATH JDK at " + sentinel_jdk
                + r"\bin\java.exe ; old at " + sentinel_old + r"\bin\java.exe",
                "error: repo at " + str(sentinel_root) + r"\android\tests ; temp at "
                + str(task_tmp) + r"\scratch",
                "error: home at " + sentinel_home + r"\AppData",
            ])
            return completed(code=1, stderr=stderr)

        with mock.patch("run_jvm.Path.home", return_value=Path(sentinel_home)), \
                mock.patch.object(run_jvm, "probe_environment", return_value=selection), \
                mock.patch("run_jvm.subprocess.run", side_effect=fake_run):
            code, out, err = self.run_cli(
                ["--suite", "parser"],
                env={"PATH": "", "JAVA_HOME": sentinel_old},
                root=sentinel_root)
        combined = (out + err).upper()
        self.assertEqual(code, 1)
        for marker in ("SENTINEL-PATH-JDK", "SENTINEL-OLD-JDK", "SENTINEL-REPO",
                       "SENTINEL-TMP", "SENTINEL-HOME"):
            self.assertNotIn(marker, combined)
        for label in ("<JDK>", "<JAVA_HOME>", "<REPO>", "<TMP>", "~"):
            self.assertIn(label, combined)

        # Failed a09 script errors also pass through the same redaction.
        payload = a09_ok_payload()
        payload["suites"][0]["status"] = "failed"
        payload["suites"][0]["output"] = ""
        payload["suites"][0]["error"] = (
            "AssertionError at " + sentinel_jdk + r"\bin\java.exe")
        payload["passed"] = 5
        payload["failed"] = 1
        handlers = {"check_a09.py": completed(code=1, stdout=json.dumps(payload))}
        with mock.patch("run_jvm.Path.home", return_value=Path(sentinel_home)), \
                mock.patch.object(run_jvm, "probe_environment", return_value=selection), \
                mock.patch("run_jvm.subprocess.run",
                           side_effect=lambda cmd, **kw: handlers[Path(cmd[2]).name]):
            code, out, err = self.run_cli(
                ["--suite", "a09"], env={"PATH": "", "JAVA_HOME": sentinel_old},
                root=sentinel_root)
        self.assertEqual(code, 1)
        self.assertNotIn("SENTINEL-PATH-JDK", (out + err).upper())


class JvmSourcesContractTest(unittest.TestCase):
    def test_shared_source_groups_exist_and_scripts_use_shared_manifest(self):
        import jvm_sources

        for group_name, entries in jvm_sources.GROUPS.items():
            resolved = jvm_sources.java_paths(entries)
            self.assertEqual(len(resolved), len(entries), group_name)
            for path in resolved:
                self.assertTrue(path.is_file(), f"{group_name}: missing {path}")

        self.assertEqual(
            jvm_sources.java_paths("RangeFile", "RangeFile.java"),
            jvm_sources.java_paths("RangeFile"),
        )
        with self.assertRaises(FileNotFoundError):
            jvm_sources.java_paths("DefinitelyMissingAndroidSourceClass")

        scripts_dir = Path(__file__).resolve().parent
        managed_scripts = (
            "check_range.py",
            "check_segmented.py",
            "check_general_download.py",
            "check_general_manager.py",
            "check_s01_general.py",
            "check_s01_live.py",
            "check_s02_general_policy.py",
            "check_s02_offline60.py",
            "check_s03_failover_identity.py",
        )
        for name in managed_scripts:
            text = (scripts_dir / name).read_text(encoding="utf-8")
            self.assertIn("from jvm_sources import", text, f"{name} should use shared jvm_sources")


if __name__ == "__main__":
    unittest.main()
