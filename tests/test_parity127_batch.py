"""B4 batch/episode-selection regressions on the current main tree.

Run:
    .venv/Scripts/python.exe -B -m unittest tests.test_parity127_batch -v

Every case, including the three controller wiring tests, imports the current
main tree without a snapshot or alternate source root.

Each case runs in a fresh interpreter whose profile/AppData/TEMP/Downloads/Qt
dirs are redirected below a per-run temp dir before PySide6 is imported; real
Downloads/AppData are snapshotted read-only.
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

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
# Per-run transient area under the workspace temp dir; no evidence is stored
# here and nothing points at a frozen product snapshot.
WORK = Path(os.environ.get("B4_TEST_WORK") or (ROOT / ".tmp" / "b4-test-work")).resolve()
REAL_DOWNLOADS = Path.home() / "Downloads"
REAL_APPDATA = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "LinkDownloadDesktop"
SUBDIRS = ("profile", "home", "appdata", "localappdata", "temp", "xdg-config",
           "xdg-cache", "xdg-data", "qt-config", "qt-cache", "Downloads")

# Main-tree cases only.  Wiring drills needing the shared-controller patch are
# in the group pending patch and are never auto-loaded from tests/.
CASES = (
    "batch_flow_wired", "batch_features", "expand_confirm",
    "pure_logic",
    "picker_qml_60",
    "picker_mixed_and_empty",
    "perf_1000",
    "perf_grouped_1000",
)



def _snapshot() -> dict:
    snap: dict = {}
    for key, folder in (("Downloads", REAL_DOWNLOADS), ("LinkDownloadDesktop", REAL_APPDATA)):
        try:
            info = folder.stat()
            snap[f"{key}_mtime"] = [info.st_size, info.st_mtime_ns]
        except OSError:
            pass
        try:
            snap[f"{key}_entries"] = len(list(folder.iterdir()))
        except OSError:
            pass
    return snap


def _isolated_env(base: Path) -> dict[str, str]:
    for sub in SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)
    return {
        "USERPROFILE": str(base / "profile"),
        "HOME": str(base / "home"),
        "APPDATA": str(base / "appdata"),
        "LOCALAPPDATA": str(base / "localappdata"),
        "TEMP": str(base / "temp"),
        "TMP": str(base / "temp"),
        "TMPDIR": str(base / "temp"),
        "XDG_CONFIG_HOME": str(base / "xdg-config"),
        "XDG_CACHE_HOME": str(base / "xdg-cache"),
        "XDG_DATA_HOME": str(base / "xdg-data"),
        "QT_QPA_FONTDIR": "C:/Windows/Fonts",
        "QT_QPA_PLATFORM": "offscreen",
        "QT_QUICK_CONTROLS_STYLE": "Basic",
        "QML_DISABLE_DISK_CACHE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1,localhost,::1",
    }


def _run_case(case: str, base: Path | None = None) -> dict:
    base = Path(base or (WORK / case))
    if not str(base.resolve()).lower().startswith(str(WORK.resolve()).lower()):
        raise SystemExit(f"refusing base outside group work dir: {base}")
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("PARITY127_PRODUCT_ROOT"):
            env.pop(key)
    env.update(_isolated_env(base))
    env["PYTHONPATH"] = f"{TESTS}{os.pathsep}{ROOT}"
    # Main-tree tests never inherit a snapshot/copy selection from the caller.
    before = _snapshot()
    proc = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--child", case, "--base", str(base)],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=360,
    )
    after = _snapshot()
    line = next((ln for ln in reversed((proc.stdout or "").splitlines()) if ln.startswith("B4:")), "")
    if not line:
        return {"ok": False, "case": case, "rc": proc.returncode,
                "error": f"no result\nSTDOUT:\n{proc.stdout[-3000:]}\nSTDERR:\n{proc.stderr[-3000:]}"}
    result = json.loads(line.removeprefix("B4:"))
    result["rc"] = proc.returncode
    result["real_dirs_unchanged"] = before == after
    result["before"] = before
    result["after"] = after
    return result


class TestB4(unittest.TestCase):
    __test__ = False
    case = ""

    def test_case(self) -> None:
        result = _run_case(self.case)
        if not result.get("ok"):
            self.fail(f"{self.case} failed: {result.get('error')}\n{result.get('stderr', '')}")
        self.assertTrue(result.get("real_dirs_unchanged", False),
                        f"real user dirs changed: {result.get('before')} -> {result.get('after')}")


def _make(case: str):
    name = "Case_" + case
    # Bypass the TestCase-collecting base name so only generated cases run.
    cls = type(name, (TestB4,), {"case": case, "test_case": TestB4.test_case})
    cls.__doc__ = f"B4 case {case}"
    return cls


for _case in CASES:
    globals()["B4_" + _case] = _make(_case)
del _case
del TestB4


# ---------------------------------------------------------------------------
# Child side
# ---------------------------------------------------------------------------
def _child(case: str, base: Path) -> dict:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(TESTS))
    from parity127_fixtures import envsetup

    envsetup.prepare(base)
    if os.environ.get("PARITY127_PRODUCT_ROOT"):
        envsetup.prefer_product_root()
    from test_parity127_batch_support import CASES as CHILD_CASES

    return CHILD_CASES[case](base)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--child", required=True)
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    try:
        info = _child(args.child, Path(args.base))
        print("B4:" + json.dumps({"ok": True, "case": args.child, "info": info}, ensure_ascii=False, default=str))
    except BaseException as error:  # noqa: BLE001
        import traceback

        print("B4:" + json.dumps({"ok": False, "case": args.child, "error": f"{type(error).__name__}: {error}",
                                 "stderr": traceback.format_exc()}, ensure_ascii=False))
        raise SystemExit(1)
