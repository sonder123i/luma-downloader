"""Project entry for the B3 queue-retry / embedded-subtitle acceptance cases.

Added 2026-12-21 (round_b3_1812).  These four scenarios drive the real QML
controls end to end (embedded-subtitle MKV for the selected episode B,
explicit disabled state without subtitle capability, a controlled danmaku
failure followed by a real restart in a new process and a row-level retry of
only the failed child, and a cancelled child that is never revived).  They are
a separate suite (``B3_*``) so the original 16 scenario identities stay as-is.

    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e_b3 -v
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

build_module(globals(), "b3", module_name=__name__)

if __name__ == "__main__":
    unittest.main(verbosity=2)
