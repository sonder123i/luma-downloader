r"""Windows local unittest suite entry for Luma Downloader.

Covers only the Python unittest commands already present in
.github/workflows/ci.yml and release.yml. It is not a full acceptance,
build, release or packaging entry.

Usage:
    .\.venv\Scripts\python.exe -B scripts\gate.py --list
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite fast [--dry-run]
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite fault [--dry-run]
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite media [--dry-run]
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite ci [--dry-run]
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite release [--dry-run]
    .\.venv\Scripts\python.exe -B scripts\gate.py --suite tray [--dry-run]

Suites:
    fault    Isolated storage, owner crash and HTTP replay.
    media    Verify cached media archive and run synthetic offline pipeline.
    fast     Strict offline modules with isolated profiles and count checks.
    ci       Run the 4 unittest groups from the offline CI workflow.
    release  Run the 4 unittest groups from the release workflow (the
             installer group adds tests.test_installer_ui). Never builds
             or publishes anything.
    tray     Run only the isolated tray coalescing group as a real smoke.

Fast, fault and media use probe_core_suites and return 3 on incomplete evidence.
For ci, release and tray each group runs in its own child process:
    <python> -B -m unittest <group modules>
with shell disabled, a fixed repository-root cwd, a private copy of the
environment and PYTHONDONTWRITEBYTECODE=1. The entry sets
QT_QPA_PLATFORM=offscreen only for that direct child process; tests that
spawn their own child with an explicit platform (for example the windows
D3D11 check in tests.test_next_ui_integration) are outside this control.
An existing QT_QPA_FONTDIR is preserved; otherwise it defaults to
C:\Windows\Fonts. Child unittest output is shown as-is, including skip
summaries; gate reports process-level results only and does not aggregate
individual test counts.

Concurrency: do not run tray-containing suites (ci, release or tray)
concurrently in the same worktree. tests.test_tray_coalesce sets up and
recreates .tmp/tray-coalesce/work/tests by name, so process isolation here
does not serialize that shared directory; this entry adds no lock.

Exit codes:
    0  success (or list/help/dry-run preview)
    1  test or execution failure, including interruption
    2  invalid arguments or unknown suite
    3  confirmed missing run prerequisite (for example a missing test file)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_MISSING = 3

DEFAULT_FONT_DIR = r"C:\Windows\Fonts"

USAGE = (
    "usage:\n"
    "  python -B scripts/gate.py --list\n"
    "  python -B scripts/gate.py --suite {ci,release,tray,fast,fault,media} [--dry-run]\n"
    "  python -B scripts/gate.py --help\n"
    "Exit codes: 0 success/preview, 1 test or execution failure "
    "(including interruption), 2 argument error, 3 missing run prerequisite.\n"
)


@dataclass(frozen=True)
class GroupSpec:
    name: str
    purpose: str
    modules: tuple[str, ...]
    release_extra: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class GroupPlan:
    name: str
    purpose: str
    modules: tuple[str, ...]


# The single ordered, fixed grouping list. Shared groups reuse the same
# modules; Release extras name the anchor module they follow in that process.
GROUP_SPECS: tuple[GroupSpec, ...] = (
    GroupSpec(
        name="installer",
        purpose=(
            "installer, uninstall, Inno Setup, update manifest and updater "
            "bridge tests (Release adds installer UI)"
        ),
        modules=(
            "tests.test_setup_uninstall",
            "tests.test_inno_setup",
            "tests.test_update_manifest",
            "tests.test_updater_bridge",
        ),
        release_extra=(
            ("tests.test_inno_setup", "tests.test_installer_ui"),
        ),
    ),
    GroupSpec(
        name="core-ui",
        purpose="core QML UI contracts, motion and integration regressions",
        modules=(
            "tests.test_next_ui_contracts",
            "tests.test_next_ui_motion",
            "tests.test_next_ui_integration",
        ),
    ),
    GroupSpec(
        name="tray",
        purpose="tray notification coalescing (isolated QApplication process)",
        modules=(
            "tests.test_tray_coalesce",
        ),
    ),
    GroupSpec(
        name="parity",
        purpose="upstream parity parser regressions",
        modules=(
            "tests.test_upstream_parity_abc",
            "tests.test_upstream_parity_d",
            "tests.test_upstream_parity_e",
            "tests.test_upstream_parity_f",
            "tests.test_upstream_parity_g",
            "tests.test_upstream_parity_h",
            "tests.test_upstream_parity_i",
        ),
    ),
)

# Reviewed lower bounds. A disappearing class must not silently turn CI green.
FAST_MINIMUM = {
    "queue_regression": 19,
    "queue_engine_boundary": 10,
    "business_audit_regressions": 11,
    "public_network": 3,
    "core_update_prefs": 6,
    "desktop_harness_isolation": 8,
    "output_pipeline_isolation": 2,
    "r2_mirror": 27,
    "worker_dispatch_behavior": 24,
    "worker_dispatch_baseline": 22,
    "probe_core_suites": 22,
    "gate": 43,
    "worker_gallery_dispatch": 9,
    "windows_gates": 4,
    "download_checkpoint_quality": 31,
    "download_dispatch_quality": 10,
    "download_file_safety": 15,
    "general_download_bridge": 13,
}


def strict_suites():
    return {"fast": FAST_MINIMUM, "fault": {"fault_injection": 12},
            "media": {"output_pipeline": 7}}


SUITES: dict[str, str] = {
    "fault": "Isolated crash and loopback replay",
    "media": "Locked FFmpeg, FFprobe and Deno pipeline",
    "fast": "Strict isolated offline core checks",
    "ci": "CI offline workflow unittest groups",
    "release": (
        "Release workflow unittest groups (installer adds "
        "tests.test_installer_ui); never builds or publishes"
    ),
    "tray": "Tray coalescing group only (isolated process, real smoke)",
}

_ALL_GROUP_NAMES = tuple(spec.name for spec in GROUP_SPECS)
SUITE_GROUP_NAMES: dict[str, tuple[str, ...]] = {
    "ci": _ALL_GROUP_NAMES,
    "release": _ALL_GROUP_NAMES,
    "tray": ("tray",),
}


class UsageError(Exception):
    """Invalid command-line usage."""


def parse_args(argv: Sequence[str]) -> tuple[str, str | None, bool]:
    """Parse the fixed CLI. Return (action, suite, dry_run)."""
    args = list(argv)
    if not args:
        raise UsageError("no arguments")
    if args in (["--help"], ["-h"]):
        return "help", None, False

    list_requested = False
    dry_run = False
    suite: str | None = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--list":
            if list_requested:
                raise UsageError("duplicate --list")
            list_requested = True
            index += 1
        elif arg == "--dry-run":
            if dry_run:
                raise UsageError("duplicate --dry-run")
            dry_run = True
            index += 1
        elif arg == "--suite":
            if suite is not None:
                raise UsageError("duplicate --suite")
            if index + 1 >= len(args):
                raise UsageError("--suite requires a suite name")
            value = args[index + 1]
            if value.startswith("-"):
                raise UsageError("--suite requires a suite name")
            if value not in SUITES:
                raise UsageError(
                    f"unknown suite: {value!r} "
                    f"(choose from: {', '.join(SUITES)})"
                )
            suite = value
            index += 2
        else:
            raise UsageError(f"unsupported argument: {arg!r}")

    if list_requested:
        if suite is not None or dry_run:
            raise UsageError("--list cannot be combined with --suite or --dry-run")
        return "list", None, False
    if suite is None:
        raise UsageError("missing --suite (or use --list)")
    return "run", suite, dry_run


def build_plan(suite: str) -> tuple[GroupPlan, ...]:
    if suite in strict_suites():
        return tuple(GroupPlan(key, f"at least {minimum} tests", ("tests.test_" + key,))
                     for key, minimum in strict_suites()[suite].items())
    if suite not in SUITE_GROUP_NAMES:
        raise UsageError(f"unknown suite: {suite!r}")
    specs = {spec.name: spec for spec in GROUP_SPECS}
    plans: list[GroupPlan] = []
    for name in SUITE_GROUP_NAMES[suite]:
        spec = specs[name]
        modules = list(spec.modules)
        if suite == "release":
            for anchor, extra in spec.release_extra:
                if anchor not in modules:
                    raise RuntimeError(
                        f"release extra anchor {anchor!r} missing from group {name!r}"
                    )
                modules.insert(modules.index(anchor) + 1, extra)
        plans.append(GroupPlan(spec.name, spec.purpose, tuple(modules)))
    return tuple(plans)


def module_relative_path(module: str) -> Path:
    return Path(*module.split(".")).with_suffix(".py")


def missing_prerequisites(
    plans: tuple[GroupPlan, ...],
) -> list[tuple[str, str]]:
    missing: list[tuple[str, str]] = []
    for plan in plans:
        for module in plan.modules:
            rel_path = module_relative_path(module)
            if not (ROOT / rel_path).is_file():
                missing.append((plan.name, rel_path.as_posix()))
    return missing


def child_environment() -> dict[str, str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    if not env.get("QT_QPA_FONTDIR"):
        env["QT_QPA_FONTDIR"] = DEFAULT_FONT_DIR
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def unittest_command(modules: Sequence[str]) -> list[str]:
    return [sys.executable, "-B", "-m", "unittest", *modules]


def print_suites() -> None:
    print("Suites:")
    for name, purpose in SUITES.items():
        plan = build_plan(name)
        module_count = sum(len(group.modules) for group in plan)
        group_names = ", ".join(group.name for group in plan)
        print(f"  {name:<7} {purpose}")
        print(
            f"          groups: {group_names} "
            f"({len(plan)} groups, {module_count} modules)"
        )


def print_dry_run(suite: str, plans: tuple[GroupPlan, ...]) -> None:
    total_modules = sum(len(group.modules) for group in plans)
    print(
        f"DRY-RUN suite '{suite}': {len(plans)} group(s), "
        f"{total_modules} module(s), 0 subprocesses"
    )
    for index, plan in enumerate(plans, 1):
        print(
            f"\n[{index}/{len(plans)}] {plan.name}: "
            f"{len(plan.modules)} module(s) in one process"
        )
        print(f"  purpose: {plan.purpose}")
        for module in plan.modules:
            print(f"  - {module}")
        print(
            "  command: python -B -m unittest "
            + " ".join(plan.modules)
        )
        print(
            "  cwd: repository root; env: QT_QPA_PLATFORM=offscreen, "
            "QT_QPA_FONTDIR preserved or default, shell=False"
        )
    print("\nDRY-RUN complete: preview only, no tests executed.")


def _print_not_run(remaining: Sequence[GroupPlan]) -> None:
    for plan in remaining:
        print(
            f"NOT_RUN {plan.name}: skipped after earlier failure or interruption",
            flush=True,
        )


def run_suite(suite: str, plans: tuple[GroupPlan, ...]) -> int:
    total_modules = sum(len(group.modules) for group in plans)
    print(
        f"Suite '{suite}': {len(plans)} group(s), {total_modules} module(s)",
        flush=True,
    )
    print(
        "Note: process-level results only; raw child unittest output "
        "(including skipped summaries) is shown as-is.",
        flush=True,
    )
    started_all = time.perf_counter()
    passed = 0
    for index, plan in enumerate(plans, 1):
        print(
            f"\n=== [{index}/{len(plans)}] {plan.name}: "
            f"{len(plan.modules)} module(s) ===",
            flush=True,
        )
        print(f"purpose: {plan.purpose}", flush=True)
        print(
            "command: python -B -m unittest " + " ".join(plan.modules),
            flush=True,
        )
        args = unittest_command(plan.modules)
        env = child_environment()
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                args,
                cwd=str(ROOT),
                env=env,
                shell=False,
                check=False,
            )
        except KeyboardInterrupt:
            elapsed = time.perf_counter() - started
            print(
                f"RESULT {plan.name}: INTERRUPTED "
                f"(elapsed={elapsed:.2f}s, no exit code reported)",
                flush=True,
            )
            _print_not_run(plans[index:])
            total_elapsed = time.perf_counter() - started_all
            print(
                f"\nSUMMARY suite '{suite}': FAIL (interrupted; "
                f"passed={passed}, failed=1, not_run={len(plans) - index}, "
                f"elapsed={total_elapsed:.2f}s)",
                flush=True,
            )
            return EXIT_FAILED
        except OSError as exc:
            elapsed = time.perf_counter() - started
            print(
                f"RESULT {plan.name}: FAIL (launch error: "
                f"{type(exc).__name__}: {exc}; "
                f"elapsed={elapsed:.2f}s, exit_code=None)",
                flush=True,
            )
            _print_not_run(plans[index:])
            total_elapsed = time.perf_counter() - started_all
            print(
                f"\nSUMMARY suite '{suite}': FAIL (launch error; "
                f"passed={passed}, failed=1, not_run={len(plans) - index}, "
                f"elapsed={total_elapsed:.2f}s)",
                flush=True,
            )
            return EXIT_FAILED

        elapsed = time.perf_counter() - started
        returncode = completed.returncode
        if returncode != 0:
            print(
                f"RESULT {plan.name}: FAIL "
                f"(exit_code={returncode}, elapsed={elapsed:.2f}s)",
                flush=True,
            )
            _print_not_run(plans[index:])
            total_elapsed = time.perf_counter() - started_all
            print(
                f"\nSUMMARY suite '{suite}': FAIL "
                f"(passed={passed}, failed=1, not_run={len(plans) - index}, "
                f"elapsed={total_elapsed:.2f}s)",
                flush=True,
            )
            return EXIT_FAILED
        passed += 1
        print(
            f"RESULT {plan.name}: PASS "
            f"(exit_code=0, elapsed={elapsed:.2f}s)",
            flush=True,
        )

    total_elapsed = time.perf_counter() - started_all
    print(
        f"\nSUMMARY suite '{suite}': PASS "
        f"(groups={len(plans)}, modules={total_modules}, "
        f"elapsed={total_elapsed:.2f}s)",
        flush=True,
    )
    return EXIT_OK


def run_media() -> int:
    if __name__ == "__main__" and not __package__:
        import fetch_engines as engines
    else:
        from scripts import fetch_engines as engines
    archives = []
    for entry, members in engines.media_archives():
        archive = engines.TOOLS_DIR / "downloads" / entry["name"]
        if not archive.is_file():
            print("BLOCKED: missing archive. Prepare with scripts/fetch_engines.py --media-cache")
            return EXIT_MISSING
        if engines.sha256(archive) != entry["sha256"]:
            print("FAIL: media archive SHA-256 mismatch")
            return EXIT_FAILED
        archives.append((archive, members))

    base = ROOT / ".tmp"
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix="media-") as folder:
        for archive, members in archives:
            engines.extract(archive, members, Path(folder))

        def invoke(args, **kwargs):
            kwargs["env"]["LUMA_TEST_MEDIA_BIN"] = folder
            return subprocess.run(args, **kwargs)

        return run_strict("media", runner=invoke)


def run_strict(suite, runner=None) -> int:
    minimums = strict_suites()[suite]
    if __name__ == "__main__" and not __package__:
        import probe_core_suites as probe
    else:
        from scripts import probe_core_suites as probe

    reviewed = {s.key: s for s in probe.CANDIDATES}
    specs = [reviewed.get(key, probe.CandidateSpec(key, "tests.test_" + key, True, suite))
             for key in minimums]
    started = time.perf_counter()
    results = probe.execute_plan(specs, execute=True, root=ROOT, runner=runner)
    if [item["module"] for item in results] != ["tests.test_" + k for k in minimums]:
        print("INCOMPLETE: unexpected strict module list")
        return EXIT_FAILED
    for item, minimum in zip(results, minimums.values()):
        if item["status"] == "PASS" and item["tests_run"] < minimum:
            item.update(status="INCOMPLETE", reason=f"below_minimum_{minimum}",
                        exit_class=probe.EXIT_INCOMPLETE)
    print(probe.format_results(results))
    code = probe.overall_exit_code(results)
    total = sum(item["tests_run"] or 0 for item in results)
    print(f"SUMMARY {suite} modules={len(results)} tests={total} "
          f"elapsed={time.perf_counter() - started:.2f}s exit_code={code}")
    return code


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        action, suite, dry_run = parse_args(args)
    except UsageError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(USAGE, file=sys.stderr, end="")
        return EXIT_USAGE

    if action == "help":
        print((__doc__ or "").strip())
        return EXIT_OK
    if action == "list":
        print_suites()
        return EXIT_OK

    assert suite is not None
    plans = build_plan(suite)
    missing = missing_prerequisites(plans)
    if missing:
        print(
            "MISSING PREREQUISITE: required test file(s) not found:",
            file=sys.stderr,
        )
        for group_name, rel_path in missing:
            print(f"  [{group_name}] {rel_path}", file=sys.stderr)
        return EXIT_MISSING

    if dry_run:
        if suite in strict_suites():
            print(f"DRY-RUN {suite}: isolated probe, 0 subprocesses")
            for plan in plans:
                print(plan.modules[0], plan.purpose)
        else:
            print_dry_run(suite, plans)
        return EXIT_OK

    try:
        if suite == "media":
            return run_media()
        if suite in strict_suites():
            return run_strict(suite)
        return run_suite(suite, plans)
    except KeyboardInterrupt:
        print(
            "\nINTERRUPTED: suite stopped by keyboard interrupt; "
            "result is not success.",
            flush=True,
        )
        return EXIT_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
