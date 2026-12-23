"""Thin unittest wrapper: each stable case runs in its own isolated interpreter.

The real work lives in ``tests/parity127_fixtures/cases_stable.py`` and is
executed by ``tests/parity127_fixtures/isolated_runner.py`` as a subprocess.
That keeps this module safe under ``unittest discover``: importing it neither
creates Qt objects nor mutates the parent process environment, and every
writable location (profile, AppData, TEMP, XDG, Qt cache, default Downloads)
is redirected below a fresh per-run directory under
``.tmp/parity127/独立成品验收套件/runs/`` BEFORE PySide6 is imported in the child.

Run:

    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e -v
    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e_fixed -v
    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e_attachments -v
    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e tests.test_parity127_e2e_fixed tests.test_parity127_e2e_attachments -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT), str(ROOT / "tests")):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from parity127_fixtures.project_runner import build_module, run_case  # noqa: E402
from parity127_fixtures.suite_spec import STABLE_CASES  # noqa: E402,F401

# Compatibility for the preserved group-side pending wrapper
# (.tmp/.../pending_tests/test_parity127_e2e_future.py), which imports
# ``_run_case``.  It pins its bases below the group work tree and still works.
_run_case = run_case

build_module(globals(), "stable", module_name=__name__)


if __name__ == "__main__":
    unittest.main(verbosity=2)
