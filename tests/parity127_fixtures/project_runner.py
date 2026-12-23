"""Shared project-side runner for tests/test_parity127_e2e*.py wrappers.

Each test case runs in its own isolated interpreter via ``isolated_runner.py``.
Every run owns a unique directory below the group temp ``runs/`` tree with
separate ``logs/``, ``evidence/``, ``samples/`` and ``work/`` trees; direct
``unittest`` processes allocate their own directory too.  No product code or
Qt is imported in the parent process.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from . import runpaths
from . import suite_spec

ROOT = runpaths.ROOT
TESTS = runpaths.TESTS
RUNNER = runpaths.HERE / "isolated_runner.py"


def _under(path: Path, parent: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except (ValueError, OSError):
        return False


def _base_root_for(run_root: Path, suite: str) -> Path:
    return run_root / "work" / suite


def run_case(case: str, base: Path | None = None, *, cases_file: Path | None = None,
             base_root: Path | None = None, suite: str = "stable",
             timeout: int = 240) -> dict:
    """Run one case in a fresh isolated interpreter and record its evidence."""
    spec = suite_spec.SUITES.get(suite) or {}
    cases_path = Path(cases_file or spec.get("cases_file") or suite_spec.CASES_STABLE)
    if not cases_path.is_file():
        raise SystemExit(f"cases file not found: {cases_path}")
    run_root = runpaths.current_run_root(prefix=f"direct-{suite}")
    layout = runpaths.ensure_layout(run_root)

    legacy = False
    if base_root is None:
        base_root = _base_root_for(run_root, suite)
    else:
        base_root = Path(base_root)
        if not _under(base_root, run_root / "work"):
            # Compatibility for the preserved group pending entry, which pins its
            # base below the group's own work/ tree.
            if not runpaths.is_under_group_work(base_root):
                raise SystemExit(f"refusing base outside this run's work dir or group work: {base_root}")
            legacy = True
    base = Path(base or (base_root / case))
    if not (_under(base, run_root / "work") or (legacy and runpaths.is_under_group_work(base))):
        raise SystemExit(f"refusing base outside allowed isolation roots: {base}")

    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = f"{TESTS}{os.pathsep}{ROOT}"
    for key in list(env):
        if key.startswith("PARITY127_"):
            env.pop(key, None)
    child = runpaths.child_env(run_root)
    env.update(child)
    # Honor --snapshot only for a runner-owned, locked suite. Direct unittest
    # remains bound to the workspace even if a shell has a stale override.
    target = ROOT
    if (os.environ.get("PARITY127_RUN_ROOT") and os.environ.get("PARITY127_RUN_OWNER_PID")
            and os.environ.get("PARITY127_PRODUCT_ROOT")):
        runpaths.check_owner(run_root)
        target = Path(os.environ["PARITY127_PRODUCT_ROOT"]).resolve()
        if not (target / "link_downloader" / "__init__.py").is_file():
            raise ValueError("requested product package is missing")
        env["PARITY127_PRODUCT_ROOT"] = str(target)
    if legacy:
        # The legacy pending wrapper pins its own base; keep it outside the
        # run lock's work tree but still give it this run's sample copies.
        env.pop("PARITY127_RUN_ROOT", None)
        env.pop("PARITY127_RUN_OWNER_PID", None)

    t0 = time.time()
    proc = subprocess.run(
        [sys.executable, "-B", str(RUNNER), "--module-file", str(cases_path),
         "--case", case, "--base", str(base)],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    duration = round(time.time() - t0, 2)
    line = next((l for l in reversed((proc.stdout or "").splitlines()) if l.startswith("{")), "")
    if not line:
        result = {"ok": False, "case": case,
                  "error": f"isolated runner produced no result (rc={proc.returncode}):\n"
                           f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"}
    else:
        result = json.loads(line)
    if result.get("ok"):
        provenance = result.get("provenance") or {}
        modules = provenance.get("modules") or {}
        package = target / "link_downloader"
        actual = [Path(item["file"]) for item in modules.values()]
        for log in base.rglob("worker.jsonl"):
            for line in log.read_text(encoding="utf-8").splitlines():
                event = json.loads(line)
                if event.get("kind") == "worker_import":
                    actual.append(Path(event["worker_file"]))
        if ("link_downloader.next_ui.controller" not in modules
                or any(not _under(path, package) for path in actual)
                or Path(provenance.get("qml_main") or "").resolve() != package / "next_ui/qml/Main.qml"):
            result.update(ok=False, error=f"Product import or QML origin mismatch for {target}")
    result["returncode"] = proc.returncode
    result["duration_s"] = duration
    result["suite"] = suite
    result["base"] = str(base)
    result["cases_file"] = str(cases_path)
    result["legacy_base"] = legacy

    case_evidence = layout["evidence"] / "cases"
    case_evidence.mkdir(parents=True, exist_ok=True)
    evidence_path = case_evidence / f"{case}.json"
    evidence_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str),
                             encoding="utf-8")
    result["evidence"] = str(evidence_path)
    try:
        runpaths.record_case(run_root, case, {
            "suite": suite,
            "ok": bool(result.get("ok")),
            "error": result.get("error"),
            "returncode": proc.returncode,
            "duration_s": duration,
            "base": str(base),
            "evidence": str(evidence_path),
            "cases_file": str(cases_path),
            "legacy_base": legacy,
            "provenance": result.get("provenance"),
            "info": result.get("info"),
        })
    except OSError:
        pass
    return result


class CaseBase(unittest.TestCase):
    case = ""
    suite = "stable"
    cases_file = None

    def test_case(self) -> None:
        result = run_case(self.case, cases_file=type(self).cases_file, suite=self.suite)
        if not result.get("ok"):
            self.fail(f"{self.case} failed: {result.get('error')}\n{result.get('traceback', '')}")


def build_module(namespace: dict, suite: str, *, module_name: str) -> None:
    """Populate a wrapper module namespace with one class per registered case."""
    spec = suite_spec.SUITES[suite]
    for case in spec["cases"]:
        cls_name = suite_spec.class_name(case, suite)
        cls = type(cls_name, (CaseBase,), {
            "case": case,
            "suite": suite,
            "cases_file": spec["cases_file"],
            "__module__": module_name,
        })
        cls.__doc__ = f"isolated real-chain case {case}"
        namespace[cls_name] = cls
    namespace["CASES"] = tuple(spec["cases"])
    namespace.pop("_CaseBase", None)
