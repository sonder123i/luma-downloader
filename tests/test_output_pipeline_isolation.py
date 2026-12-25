import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP_BASE = ROOT / ".tmp" / "batch-4" / "005C"


def run_isolated_child(body, work):
    child_tmp = work / "tmp"
    child_tmp.mkdir(exist_ok=True)
    env = os.environ.copy()
    for key in ("PYTHONPATH", "C10_RENDER", "PYTHONOPTIMIZE"):
        env.pop(key, None)
    env.update({
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "TEMP": str(child_tmp),
        "TMP": str(child_tmp),
        "TMPDIR": str(child_tmp),
        "ISOLATION_REPO_ROOT": str(ROOT),
    })
    return subprocess.run(
        [sys.executable, "-B", "-c", body],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=60,
    )


class OutputPipelineIsolationTest(unittest.TestCase):
    def setUp(self):
        TMP_BASE.mkdir(parents=True, exist_ok=True)
        self.work = Path(tempfile.mkdtemp(prefix="isolation-", dir=str(TMP_BASE)))
        self.addCleanup(shutil.rmtree, self.work, True)

    def assert_child_ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)

    def test_root_module_import_ignores_top_level_fake_and_adds_no_screenshot(self):
        fake_dir = self.work / "fake"
        fake_dir.mkdir()
        (fake_dir / "test_clip_download.py").write_text(
            "from pathlib import Path\n"
            "Path(__file__).with_name('imported.txt').write_text('loaded', encoding='utf-8')\n"
            "raise RuntimeError('top-level fake module was imported')\n",
            encoding="utf-8",
        )
        script = r'''
import importlib.util
import os
import sys
import unittest
from pathlib import Path

root = Path(os.environ["ISOLATION_REPO_ROOT"]).resolve()
fixed_shot = root / ".tmp" / "c10-confirm.png"
before_fixed = fixed_shot.stat().st_mtime_ns if fixed_shot.exists() else None
tests_dir = str((root / "tests").resolve())
sys_paths = [str(Path(p).resolve()) for p in sys.path if p]
assert Path.cwd().resolve() == root
assert tests_dir not in sys_paths, sys_paths
assert "test_clip_download" not in sys.modules
assert "C10_RENDER" not in os.environ

fake_dir = Path(FAKE_DIR)
sys.path.insert(0, str(fake_dir))
spec = importlib.util.find_spec("tests.test_output_pipeline")
assert spec is not None and Path(spec.origin).resolve() == root / "tests" / "test_output_pipeline.py"

from tests.test_output_pipeline import Pipeline
result = unittest.TestResult()
Pipeline("test_four_output_confirmation").run(result)
assert result.testsRun == 1 and result.wasSuccessful(), (result.failures, result.errors)
assert not result.skipped and not result.expectedFailures
assert "test_clip_download" not in sys.modules
assert not (fake_dir / "imported.txt").exists()
import tests.test_clip_download as clip_module
assert Path(clip_module.__file__).resolve() == root / "tests" / "test_clip_download.py"
assert tests_dir not in [str(Path(p).resolve()) for p in sys.path if p]
after_fixed = fixed_shot.stat().st_mtime_ns if fixed_shot.exists() else None
assert before_fixed == after_fixed
assert not list(Path(os.environ["TEMP"]).rglob("*.png"))
'''
        result = run_isolated_child(f"FAKE_DIR = {str(fake_dir)!r}\n" + script, self.work)
        self.assert_child_ok(result)

    def test_two_instances_use_distinct_workdirs_and_confirmation_paths(self):
        script = r'''
import os
from pathlib import Path
from tests.test_output_pipeline import Pipeline

cases = [Pipeline("test_four_output_confirmation") for _ in range(2)]
try:
    for case in cases:
        case.setUp()
    roots = [case.root.resolve() for case in cases]
    shots = [case.root.resolve() / "c10-confirm.png" for case in cases]
    fixed = (Path.cwd() / ".tmp" / "c10-confirm.png").resolve()
    assert all(root.parent == Path(os.environ["TEMP"]).resolve() for root in roots)
    assert roots[0] != roots[1], roots
    assert shots[0] != shots[1], shots
    assert all(shot.parent == root and shot != fixed for shot, root in zip(shots, roots))
    assert "C10_RENDER" not in os.environ
    os.environ["C10_RENDER"] = "1"
    for case in cases:
        case.test_four_output_confirmation()
        assert len(case.queue.tasks) == 4
        assert (case.root / "c10-confirm.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    # The theme also caches checkbox and chevron PNGs under TEMP.
    assert set(Path(os.environ["TEMP"]).rglob("c10-confirm.png")) == set(shots)
finally:
    for case in reversed(cases):
        case.doCleanups()
assert all(not root.exists() for root in roots), roots
'''
        result = run_isolated_child(script, self.work)
        self.assert_child_ok(result)


if __name__ == "__main__":
    unittest.main()
