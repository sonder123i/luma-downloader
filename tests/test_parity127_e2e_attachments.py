"""Project entry for the two parity127 attachment scenarios (F-02 / L-13).

These cases were the last two pending targets; they verify that the Inspector
attachment switches exist for a single selected episode, enqueue the parent
video plus cover/subtitle/danmaku child tasks through the real queue/worker,
land the four real files, and disable the subtitle switch when the video has
no subtitle tracks.

    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_e2e_attachments -v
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

build_module(globals(), "attachments", module_name=__name__)

if __name__ == "__main__":
    unittest.main(verbosity=2)
