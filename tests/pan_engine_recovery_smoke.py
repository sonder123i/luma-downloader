"""Real pan-engine recovery smoke test (explicit opt-in only, never auto-discovered).

This file is deliberately named without a ``test*.py`` prefix so unittest's default
discovery never collects it. The real ``.tools/bin/pan-engine.exe`` process is
spawned ONLY when this script is executed directly with ``--run-real-engine``::

    .venv/Scripts/python.exe -B tests/pan_engine_recovery_smoke.py --run-real-engine

Migration from ``tests/test_queue_regression.py``:
- Old single-test path:
  ``python -B -m unittest tests.test_queue_regression.PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart``
  (that class no longer exists in ``test_queue_regression``).
- New path: ``tests.pan_engine_recovery_smoke.PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart``,
  run only via ``python -B tests/pan_engine_recovery_smoke.py --run-real-engine``.

Safety contract:
- No arguments: print this notice only, never run tests or spawn any process.
- ``--run-real-engine`` with missing binary: exit non-zero (2) with ``BLOCKED`` on
  stderr; never report a skipped run as PASS.
- Loading via ``python -m unittest`` / ``loadTestsFromModule`` or setting environment
  variables never enables the real process; tests then skip without spawning.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAN_BINARY = ROOT / ".tools" / "bin" / "pan-engine.exe"
REAL_ENGINE_FLAG = "--run-real-engine"

_REAL_ENGINE_ENABLED = False

DISABLED_NOTICE = (
    "Real pan-engine recovery smoke is DISABLED (0 engine processes spawned). "
    "Run 'python -B tests/pan_engine_recovery_smoke.py --run-real-engine' explicitly "
    "to execute it against .tools/bin/pan-engine.exe. Environment variables and "
    "direct unittest module loading never enable the real engine."
)


def _scratch():
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return str(path)


class PanEngineRecoveryTest(unittest.TestCase):
    """Start the pinned engine locally, but only read a synthetic task file."""

    def setUp(self):
        if not _REAL_ENGINE_ENABLED:
            raise unittest.SkipTest(DISABLED_NOTICE)
        if not PAN_BINARY.is_file():
            raise RuntimeError(f"BLOCKED: pan-engine.exe is not available at {PAN_BINARY}")
        self._temp = tempfile.TemporaryDirectory(prefix="queue-engine-", dir=_scratch())
        self.addCleanup(self._temp.cleanup)
        self.dir = Path(self._temp.name)

    def _run_engine(self, data, download):
        requests = [{"id": 1, "method": "listTasks"}, {"id": 2, "method": "shutdown"}]
        completed = subprocess.run(
            [str(PAN_BINARY), "-data", str(data), "-download", str(download)],
            input="".join(json.dumps(request) + "\n" for request in requests),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        frames = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        replies = {frame.get("id"): frame.get("result") for frame in frames if "id" in frame}
        self.assertTrue(replies.get(2), "pan-engine did not acknowledge shutdown")
        return replies.get(1) or []

    def test_two_provider_tasks_survive_engine_restart(self):
        data = self.dir / "pan"
        data.mkdir()
        download = self.dir / "downloads"
        fixture = {"tasks": [
            {"id": "baidu-1", "provider": "baidu", "name": "baidu.bin",
             "status": "paused", "size": 100, "downloaded": 10, "state": {"size": -1}},
            {"id": "quark-1", "provider": "quark", "name": "quark.bin",
             "status": "failed", "size": 200, "downloaded": 20, "state": {"size": -1}},
        ]}
        (data / "tasks.json").write_text(
            json.dumps(fixture, ensure_ascii=False), encoding="utf-8"
        )

        first = self._run_engine(data, download)
        self.assertEqual(
            {(task["id"], task["provider"], task["status"]) for task in first},
            {("baidu-1", "baidu", "paused"), ("quark-1", "quark", "failed")},
        )
        self.assertFalse((data / "tasks.json.tmp").exists())
        snapshot = json.loads((data / "tasks.json").read_text(encoding="utf-8"))["tasks"]
        self.assertEqual(
            {task["id"]: task["status"] for task in snapshot},
            {"baidu-1": "paused", "quark-1": "failed"},
        )

        second = self._run_engine(data, download)
        self.assertEqual(
            {task["id"]: task["status"] for task in second},
            {"baidu-1": "paused", "quark-1": "failed"},
        )


def main(argv=None):
    global _REAL_ENGINE_ENABLED
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__)
        print(DISABLED_NOTICE)
        return 0
    if args != [REAL_ENGINE_FLAG]:
        print(f"usage error: only {REAL_ENGINE_FLAG} is accepted.", file=sys.stderr)
        return 2
    if not PAN_BINARY.is_file():
        print(
            f"BLOCKED: pan-engine.exe is not available at {PAN_BINARY}; "
            "real engine recovery smoke did NOT run and is NOT a PASS.",
            file=sys.stderr,
        )
        return 2
    _REAL_ENGINE_ENABLED = True
    try:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(PanEngineRecoveryTest)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful():
            return 1
        if result.testsRun != 1 or result.skipped or result.expectedFailures:
            print("BLOCKED: incomplete real engine recovery smoke", file=sys.stderr)
            return 2
        return 0
    finally:
        _REAL_ENGINE_ENABLED = False


if __name__ == "__main__":
    raise SystemExit(main())
