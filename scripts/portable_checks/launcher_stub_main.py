"""Stand-in module used only to verify the launcher wiring.

The verification copies the real launchers next to this stub so the launcher's
quoting, relative paths, interpreter resolution and worker entry can be checked
without opening a real window or touching user data.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def probe():
    worker = subprocess.run(
        [str(Path(sys.executable).with_name("python.exe")), "-m", "link_downloader.worker"],
        cwd=str(ROOT), input="", capture_output=True, text=True,
        encoding="utf-8", timeout=60,
    )
    ready = None
    for line in worker.stdout.splitlines():
        if line.strip():
            ready = json.loads(line)
            break
    return {
        "executable": sys.executable,
        "executable_name": Path(sys.executable).name,
        "prefix": sys.prefix,
        "cwd": os.getcwd(),
        "entry_arguments": list(sys.argv[1:]),
        "sys_path": sys.path[:6],
        "pythonpath": os.environ.get("PYTHONPATH", ""),
        "pythonhome": os.environ.get("PYTHONHOME", ""),
        "virtual_env": os.environ.get("VIRTUAL_ENV", ""),
        "path": os.environ.get("PATH", ""),
        "engines": sorted(path.name for path in (ROOT / ".tools" / "bin").iterdir()),
        "worker_ready": ready,
        "worker_exit": worker.returncode,
    }


def main():
    report = Path(os.environ.get("PORTABLE_LAUNCHER_REPORT", ROOT / "launcher-report.json"))
    try:
        payload = probe()
        status = 0
    except Exception:  # noqa: BLE001 - the verification report needs the traceback
        payload = {"error": traceback.format_exc()}
        status = 1
    report.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if sys.stdout is not None:
        print(json.dumps(payload, ensure_ascii=False))
    return status


if __name__ == "__main__":
    sys.exit(main())
