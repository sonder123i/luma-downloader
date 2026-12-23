"""Project entry for the fixed parity127 acceptance cases (formerly pending).

Seven scenarios that passed on the 2026-12-21 16:37 live source are now part
of the continuous regression suite under ``tests/``:
main card follows selected B, inspect-only B metadata, save-cover targets B,
danmakuArea 50, audio-mode chips/hint, audio mode not sticky, option memory.

Run alone or with the other parity127 entries:

    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e_fixed -v

The two attachment scenarios (F-02) live in ``tests.test_parity127_e2e_attachments``.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _entry in (str(ROOT), str(ROOT / "tests")):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from parity127_fixtures.project_runner import build_module  # noqa: E402

build_module(globals(), "fixed", module_name=__name__)

if __name__ == "__main__":
    unittest.main(verbosity=2)
