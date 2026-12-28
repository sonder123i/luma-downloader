"""Fixed-candidate Windows core unittest probe (candidate evidence only).

Default (no arguments) is a side-effect-free preview that spawns zero
subprocesses. Only explicit ``--run`` executes modules, and only the statically
safe subset of the fixed seven-module whitelist. This script never adds tests
to CI, never accepts arbitrary modules/commands/output paths on the CLI, and
never modifies the parent process environment.

Per-module child invocation:
    sys.executable -B -c <fixed unittest.TestResult runner> <module>
with shell=False, cwd fixed to the repository root, a fresh copy of the
environment fixed to QT_QPA_PLATFORM=offscreen, UTF-8 and PYTHONNOUSERSITE=1.
TEMP/TMP and home/AppData paths point to a unique per-module directory under
the probe's own .tmp/batch-3/005B/probe-run-* directory (removed afterwards;
never a shared directory). C10_RENDER, PYTHONPATH and R2/signing credential
variables are stripped from the child environment copy.

Each child runs unittest.TestResult and prints one JSON summary line with
prefix RESULT_MARKER. Raw child stdout/stderr (tracebacks, user paths,
credentials) is never echoed or persisted; only structured counts and short
sanitized reason codes are reported.

Module statuses and exit-code classes:
  PASS           exit_class 0: rc=0, valid summary, testsRun>0, 0 failures,
                 0 errors, 0 unexpectedSuccesses, 0 skipped.
  FAIL           exit_class 1: valid summary with failures/errors/
                 unexpectedSuccesses > 0.
  TIMEOUT        exit_class 1: module exceeded its timeout (still continues
                 with remaining modules).
  LAUNCH_ERROR   exit_class 1: OSError starting the child interpreter.
  EXIT_NONZERO   exit_class 1: non-zero exit code (without a FAIL summary).
  BLOCKED_STATIC exit_class 3: statically unsafe per 005B review; never run.
  MISSING_MODULE exit_class 3: test file absent under root; never spawned.
  NO_SUMMARY     exit_class 3: rc=0 without structured summary (never PASS).
  INVALID_SUMMARY exit_class 3: rc=0 with malformed summary (never PASS).
  EMPTY_SUITE    exit_class 3: rc=0 with testsRun=0 (never PASS).
  EXPECTED_FAILURE exit_class 3: expected failures are incomplete.
  PARTIAL_SKIP   exit_class 3: rc=0 with skipped>0 (not a full pass).

CLI exit codes:
  0  preview/help succeeded, or --run where every module was PASS
  1  --run had any class-1 result (failure/timeout/launch/non-zero exit)
  2  invalid arguments (no subprocesses spawned)
  3  --run had no class-1 results but had class-3 (blocked or incomplete)
     results (or an empty result set)
  Failure (1) takes priority over blocked/incomplete (3). Preview returns 0
  and is labeled PREVIEW so it can never be mistaken for test PASS.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
RESULT_MARKER = "@@CORE_PROBE_RESULT@@"
DEFAULT_TIMEOUT = 120.0

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_INCOMPLETE = 3

USAGE = (
    "usage:\n"
    "  python -B scripts/probe_core_suites.py          # preview only, 0 subprocesses\n"
    "  python -B scripts/probe_core_suites.py --run    # run statically safe candidates\n"
    "  python -B scripts/probe_core_suites.py --help\n"
    "Exit codes: 0 all pass (or preview/help), 1 failure/timeout/abnormal exit, "
    "2 argument error, 3 only blocked/incomplete (not fully verified).\n"
)

_STRIPPED_CHILD_ENV_KEYS = (
    "C10_RENDER",
    "LUMA_TEST_MEDIA_BIN",
    "PYTHONOPTIMIZE",
    "LUMA_ANDROID_STORE_PASSWORD",
    "LUMA_ANDROID_KEY_PASSWORD",
    "PYTHONPATH",
    "LUMA_R2_SECRET_ACCESS_KEY",
    "LUMA_R2_ACCESS_KEY_ID",
    "LUMA_UPDATE_SIGNING_KEY_PEM",
    "LUMA_R2_SECURITY_TOKEN",
)

DEFAULT_FONT_DIR = r"C:\Windows\Fonts"


@dataclass(frozen=True)
class CandidateSpec:
    key: str
    module: str
    static_safe: bool
    static_note: str


# Fixed seven-module whitelist. Order is fixed; no CLI override exists.
CANDIDATES: tuple[CandidateSpec, ...] = (
    CandidateSpec(
        key="fault_injection",
        module="tests.test_fault_injection",
        static_safe=True,
        static_note="独占临时目录、令牌校验和离屏子进程 PID 校验；仅回环 HTTP 与合成故障。",
    ),
    CandidateSpec(
        key="queue_regression",
        module="tests.test_queue_regression",
        static_safe=True,
        static_note="仅合成队列与假引擎，真实恢复另由 pan_engine_recovery_smoke.py 显式运行。",
    ),
    CandidateSpec(
        key="business_audit_regressions",
        module="tests.test_business_audit_regressions",
        static_safe=True,
        static_note=(
            "RealStageController start_engine=False，_StubEngine/_NoopWorker 或 mock "
            "process.start；tempfile.TemporaryDirectory 走子环境 TEMP/TMP（已定向私有目录）；"
            "离屏 QApplication，无固定破坏性目录。"
        ),
    ),
    CandidateSpec(
        key="public_network",
        module="tests.test_public_network",
        static_safe=True,
        static_note=(
            "名称含 network 但为 SSRF 守卫离线测试：check_url 走 check_syntax 纯字面量校验"
            "（url_guard.py:14-16, public_network.py:61-78 无 DNS）；validate_url 测试替换 "
            "resolve_public_host（23-38 行）且不发起连接（public_network.py:81-91）；"
            "SingleVideoDL 仅构建内存 director。无文件/子进程/Qt。"
        ),
    ),
    CandidateSpec(
        key="output_pipeline",
        module="tests.test_output_pipeline",
        static_safe=True,
        static_note="根目录 tests.test_clip_download 导入；独占临时目录，依赖本机 FFmpeg、FFprobe 与回环 HTTP，不加入 fast。",
    ),
    CandidateSpec(
        key="core_update_prefs",
        module="tests.test_core_update_prefs",
        static_safe=True,
        static_note="桌面夹具延迟创建，独占目录与上下文恢复，离屏执行。",
    ),
    CandidateSpec(
        key="r2_mirror",
        module="tests.test_r2_mirror",
        static_safe=True,
        static_note=(
            "全程 FakeTransport 内存传输或注入 http=fake_http，无真实 R2/外网请求；"
            "mock.patch.dict(clear=True) 隔离凭据环境；临时目录走默认 TEMP（探针已定向私有目录）；"
            "只读 release.yml 与 r2-preflight.yml。依赖 venv 中 pycryptodomex 与相关脚本/工作流文件。"
        ),
    ),
)


class UsageError(Exception):
    """Invalid CLI arguments."""


_CHILD_RUNNER = r"""
import json
import os
import sys
import unittest

cwd = os.getcwd()
if not sys.path or os.path.abspath(sys.path[0] or os.curdir) != cwd:
    sys.path.insert(0, cwd)

class ProbeResult(unittest.TestResult):
    def _location(self, err):
        # Report only project code locations, never exception messages or locals.
        tb = err[2]
        frames = []
        while tb:
            path = os.path.abspath(tb.tb_frame.f_code.co_filename)
            if path.startswith(cwd + os.sep) and path[len(cwd)+1:].split(os.sep)[0] in ("tests", "link_downloader"):
                frames.append(os.path.basename(path) + ":" + str(tb.tb_lineno))
            tb = tb.tb_next
        if frames:
            print("@@PROBE_LOCATION@@" + err[0].__name__ + " " + " ".join(frames[-5:]))

    def addError(self, test, err):
        self._location(err)
        super().addError(test, err)

    def addFailure(self, test, err):
        self._location(err)
        super().addFailure(test, err)

result = ProbeResult()
try:
    suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
    suite.run(result)
except Exception as exc:
    payload = {
        "v": 1,
        "testsRun": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors) + 1,
        "skipped": len(result.skipped),
        "expectedFailures": len(result.expectedFailures),
        "unexpectedSuccesses": len(result.unexpectedSuccesses),
        "loaderError": type(exc).__name__,
    }
    sys.stdout.write("@@CORE_PROBE_RESULT@@" + json.dumps(payload, ensure_ascii=True) + "\n")
    sys.stdout.flush()
    raise SystemExit(1)

payload = {
    "v": 1,
    "testsRun": result.testsRun,
    "failures": len(result.failures),
    "errors": len(result.errors),
    "skipped": len(result.skipped),
    "expectedFailures": len(result.expectedFailures),
    "unexpectedSuccesses": len(result.unexpectedSuccesses),
}
sys.stdout.write("@@CORE_PROBE_RESULT@@" + json.dumps(payload, ensure_ascii=True) + "\n")
sys.stdout.flush()
ok = not (result.failures or result.errors or result.unexpectedSuccesses)
raise SystemExit(0 if ok else 1)
"""


def parse_args(argv: Sequence[str]) -> str:
    args = list(argv)
    if not args:
        return "preview"
    if args in (["-h"], ["--help"]):
        return "help"
    if args == ["--run"]:
        return "run"
    raise UsageError("only no-arg preview, --run, or --help are accepted")


def build_command(module: str) -> list[str]:
    return [sys.executable, "-B", "-c", _CHILD_RUNNER, module]


def child_environment(
    profile_dir: Path,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return a fresh child-only environment; never mutate parent/input env."""
    profile = Path(profile_dir)
    subdirs = {
        "tmp": profile / "tmp",
        "home": profile / "home",
        "appdata": profile / "appdata",
        "localappdata": profile / "localappdata",
        "xdg_config": profile / "xdg_config",
        "xdg_cache": profile / "xdg_cache",
    }
    for path in subdirs.values():
        path.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ if base_env is None else base_env)
    for key in _STRIPPED_CHILD_ENV_KEYS:
        env.pop(key, None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QPA_FONTDIR"] = env.get("QT_QPA_FONTDIR") or DEFAULT_FONT_DIR
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TEMP"] = str(subdirs["tmp"])
    env["TMP"] = str(subdirs["tmp"])
    env["TMPDIR"] = str(subdirs["tmp"])
    env["HOME"] = str(subdirs["home"])
    env["USERPROFILE"] = str(subdirs["home"])
    env["APPDATA"] = str(subdirs["appdata"])
    env["LOCALAPPDATA"] = str(subdirs["localappdata"])
    env["XDG_CONFIG_HOME"] = str(subdirs["xdg_config"])
    env["XDG_CACHE_HOME"] = str(subdirs["xdg_cache"])
    return env


def parse_summary(stdout_text: str) -> tuple[str, dict[str, int] | None]:
    if not isinstance(stdout_text, str):
        return "missing", None
    idx = stdout_text.rfind(RESULT_MARKER)
    if idx < 0:
        return "missing", None
    if stdout_text.count(RESULT_MARKER) != 1:
        return "invalid", None
    tail = stdout_text[idx + len(RESULT_MARKER) :]
    lines = tail.splitlines()
    if not lines:
        return "invalid", None
    try:
        data = json.loads(lines[0])
    except (ValueError, json.JSONDecodeError):
        return "invalid", None
    if not isinstance(data, dict):
        return "invalid", None
    if type(data.get("v")) is not int or data.get("v") != 1:
        return "invalid", None
    fields = (
        "testsRun",
        "failures",
        "errors",
        "skipped",
        "expectedFailures",
        "unexpectedSuccesses",
    )
    for name in fields:
        value = data.get(name)
        if type(value) is not int or value < 0:
            return "invalid", None
    if data["expectedFailures"] > data["testsRun"]:
        return "invalid", None
    return "ok", {name: int(data[name]) for name in fields}


def classify_outcome(
    returncode: int | None,
    *,
    timed_out: bool = False,
    stdout_text: str = "",
    launch_error_type: str | None = None,
) -> tuple[str, int, str, dict[str, int] | None]:
    """Return (status, exit_class, reason_code, summary_counts)."""
    empty = {
        "testsRun": None,
        "failures": None,
        "errors": None,
        "skipped": None,
        "expectedFailures": None,
        "unexpectedSuccesses": None,
    }
    if launch_error_type is not None:
        return "LAUNCH_ERROR", EXIT_FAILED, f"launch_error:{launch_error_type}", empty
    if timed_out:
        return "TIMEOUT", EXIT_FAILED, "timeout", empty

    state, summary = parse_summary(stdout_text)
    if state == "ok" and summary is not None:
        if (
            summary["failures"] > 0
            or summary["errors"] > 0
            or summary["unexpectedSuccesses"] > 0
        ):
            return "FAIL", EXIT_FAILED, "test_failures_or_errors", summary

    if returncode != 0:
        reason = "nonzero_rc_with_summary" if state == "ok" else "nonzero_rc_no_summary"
        return "EXIT_NONZERO", EXIT_FAILED, reason, summary if state == "ok" else empty

    # returncode == 0 below; never PASS without a clean, non-zero, complete summary.
    if state == "missing":
        return "NO_SUMMARY", EXIT_INCOMPLETE, "rc0_missing_summary", empty
    if state != "ok" or summary is None:
        return "INVALID_SUMMARY", EXIT_INCOMPLETE, "rc0_invalid_summary", empty
    if summary["testsRun"] == 0:
        return "EMPTY_SUITE", EXIT_INCOMPLETE, "rc0_zero_tests", summary
    if summary["skipped"] > 0:
        return "PARTIAL_SKIP", EXIT_INCOMPLETE, "rc0_with_skipped_tests", summary
    if summary["expectedFailures"]:
        return "EXPECTED_FAILURE", EXIT_INCOMPLETE, "rc0_with_expected_failures", summary
    return "PASS", EXIT_OK, "ok", summary


def _result_record(
    spec: CandidateSpec,
    *,
    status: str,
    exit_class: int,
    reason: str,
    returncode: int | None,
    elapsed_s: float,
    timeout_s: float,
    spawned: bool,
    counts: dict[str, int | None],
) -> dict[str, Any]:
    return {
        "key": spec.key,
        "module": spec.module,
        "status": status,
        "exit_class": exit_class,
        "reason": reason,
        "returncode": returncode,
        "elapsed_s": round(max(0.0, elapsed_s), 3),
        "timeout_s": timeout_s,
        "spawned": spawned,
        "tests_run": counts["testsRun"],
        "failures": counts["failures"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
        "expected_failures": counts["expectedFailures"],
        "unexpected_successes": counts["unexpectedSuccesses"],
    }


def module_file_exists(root: Path, module: str) -> bool:
    rel = Path(*module.split(".")).with_suffix(".py")
    return (Path(root) / rel).is_file()


def run_one_module(
    spec: CandidateSpec,
    *,
    root: Path,
    mod_dir: Path,
    timeout: float,
    invoke: Callable[..., Any],
) -> dict[str, Any]:
    """Run one module in one child process. Cleans only its own mod_dir."""
    profile_dir = mod_dir / "profile"
    mod_dir.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    try:
        env = child_environment(profile_dir)
        args = build_command(spec.module)
        try:
            completed = invoke(
                args,
                cwd=str(root),
                env=env,
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            elapsed = time.perf_counter() - started
            status, cls, reason, counts = classify_outcome(None, timed_out=True)
            return _result_record(
                spec,
                status=status,
                exit_class=cls,
                reason=reason,
                returncode=None,
                elapsed_s=elapsed,
                timeout_s=timeout,
                spawned=True,
                counts=counts,
            )
        except OSError as exc:
            elapsed = time.perf_counter() - started
            status, cls, reason, counts = classify_outcome(
                None, launch_error_type=type(exc).__name__
            )
            return _result_record(
                spec,
                status=status,
                exit_class=cls,
                reason=reason,
                returncode=None,
                elapsed_s=elapsed,
                timeout_s=timeout,
                spawned=True,
                counts=counts,
            )

        elapsed = time.perf_counter() - started
        status, cls, reason, counts = classify_outcome(
            int(completed.returncode),
            stdout_text=completed.stdout or "",
        )
        if status == "FAIL" and os.environ.get("GITHUB_ACTIONS") == "true":
            for trace in re.findall(
                r"^@@PROBE_LOCATION@@([A-Za-z]{1,48}(?: [\w-]{1,80}\.py:\d{1,6}){1,5})$",
                completed.stdout or "", re.MULTILINE | re.ASCII,
            )[:5]:
                print("Test location:", trace)
        return _result_record(
            spec,
            status=status,
            exit_class=cls,
            reason=reason,
            returncode=int(completed.returncode),
            elapsed_s=elapsed,
            timeout_s=timeout,
            spawned=True,
            counts=counts,
        )
    finally:
        shutil.rmtree(mod_dir, ignore_errors=True)


def execute_plan(
    specs: Sequence[CandidateSpec] | None = None,
    *,
    execute: bool = False,
    root: Path | str = ROOT,
    timeout: float = DEFAULT_TIMEOUT,
    runner: Callable[..., Any] | None = None,
    tmp_base: Path | str | None = None,
) -> list[dict[str, Any]]:
    selected = list(CANDIDATES if specs is None else specs)
    root_path = Path(root)

    if not execute:
        results = []
        for spec in selected:
            results.append(
                _result_record(
                    spec,
                    status="PREVIEW",
                    exit_class=EXIT_OK,
                    reason="static_safe" if spec.static_safe else "static_blocked",
                    returncode=None,
                    elapsed_s=0.0,
                    timeout_s=timeout,
                    spawned=False,
                    counts={
                        "testsRun": None,
                        "failures": None,
                        "errors": None,
                        "skipped": None,
                        "expectedFailures": None,
                        "unexpectedSuccesses": None,
                    },
                )
            )
            results[-1]["static_safe"] = spec.static_safe
        return results

    invoke = runner if runner is not None else subprocess.run
    base = (
        Path(tmp_base)
        if tmp_base is not None
        else root_path / ".tmp" / "batch-3" / "005B"
    )
    run_root: Path | None = None
    results: list[dict[str, Any]] = []
    try:
        for spec in selected:
            if not spec.static_safe:
                results.append(
                    _result_record(
                        spec,
                        status="BLOCKED_STATIC",
                        exit_class=EXIT_INCOMPLETE,
                        reason="static_blocked",
                        returncode=None,
                        elapsed_s=0.0,
                        timeout_s=timeout,
                        spawned=False,
                        counts={
                            "testsRun": None,
                            "failures": None,
                            "errors": None,
                            "skipped": None,
                            "expectedFailures": None,
                            "unexpectedSuccesses": None,
                        },
                    )
                )
                continue
            if not module_file_exists(root_path, spec.module):
                results.append(
                    _result_record(
                        spec,
                        status="MISSING_MODULE",
                        exit_class=EXIT_INCOMPLETE,
                        reason="module_file_missing",
                        returncode=None,
                        elapsed_s=0.0,
                        timeout_s=timeout,
                        spawned=False,
                        counts={
                            "testsRun": None,
                            "failures": None,
                            "errors": None,
                            "skipped": None,
                            "expectedFailures": None,
                            "unexpectedSuccesses": None,
                        },
                    )
                )
                continue
            if run_root is None:
                base.mkdir(parents=True, exist_ok=True)
                run_root = Path(
                    tempfile.mkdtemp(prefix="probe-run-", dir=str(base))
                )
            results.append(
                run_one_module(
                    spec,
                    root=root_path,
                    mod_dir=run_root / spec.key,
                    timeout=timeout,
                    invoke=invoke,
                )
            )
    finally:
        if run_root is not None:
            shutil.rmtree(run_root, ignore_errors=True)
    return results


def overall_exit_code(results: Sequence[Mapping[str, Any]]) -> int:
    if not results:
        return EXIT_INCOMPLETE
    classes = {int(r["exit_class"]) for r in results}
    if EXIT_FAILED in classes:
        return EXIT_FAILED
    if EXIT_INCOMPLETE in classes:
        return EXIT_INCOMPLETE
    return EXIT_OK


def format_results(results: Sequence[Mapping[str, Any]]) -> str:
    lines: list[str] = []
    total = len(results)
    for index, item in enumerate(results, 1):
        counts = (
            f"tests={item['tests_run']} fail={item['failures']} "
            f"err={item['errors']} skip={item['skipped']} "
            f"xfail={item['expected_failures']} uexp={item['unexpected_successes']}"
        )
        lines.append(
            f"[{index}/{total}] {item['module']}: {item['status']} "
            f"{counts} rc={item['returncode']} elapsed={item['elapsed_s']:.3f}s "
            f"spawned={int(bool(item['spawned']))} reason={item['reason']}"
        )
    return "\n".join(lines)


def print_preview(results: Sequence[Mapping[str, Any]], notes: Mapping[str, str]) -> None:
    print(
        f"PREVIEW fixed whitelist: {len(results)} module(s), 0 subprocesses "
        "(no tests executed; not a PASS result)"
    )
    for item in results:
        static_flag = "safe" if item["static_safe"] else "blocked-static"
        print(
            f"PREVIEW {item['module']}: {static_flag} "
            f"timeout={item['timeout_s']:.1f}s"
        )
        print(f"  static: {notes.get(item['key'], '')}")


def main(argv: Sequence[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    try:
        mode = parse_args(raw)
    except UsageError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(USAGE, file=sys.stderr, end="")
        return EXIT_USAGE

    if mode == "help":
        print(USAGE, end="")
        return EXIT_OK

    if mode == "preview":
        results = execute_plan(execute=False)
        print_preview(results, {s.key: s.static_note for s in CANDIDATES})
        return EXIT_OK

    started = time.perf_counter()
    results = execute_plan(execute=True)
    print(format_results(results))
    for item in results:
        if item["status"] == "BLOCKED_STATIC":
            note = next(
                (s.static_note for s in CANDIDATES if s.key == item["key"]),
                "",
            )
            print(f"BLOCKED_REASON {item['module']}: {note}")
    code = overall_exit_code(results)
    counts: dict[str, int] = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    summary_parts = ", ".join(
        f"{k}={counts[k]}" for k in sorted(counts)
    )
    total_elapsed = time.perf_counter() - started
    print(
        f"SUMMARY modules={len(results)} ({summary_parts}) "
        f"elapsed={total_elapsed:.3f}s exit_code={code} (candidate-only, CI unverified)"
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
