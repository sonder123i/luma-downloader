"""Compile and run the offline S15 model with the coordinator's serial lock."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def find_tool(name: str) -> Path:
    home = os.environ.get("JAVA_HOME", "").strip()
    if home:
        for suffix in ("", ".exe"):
            candidate = Path(home) / "bin" / (name + suffix)
            if candidate.is_file():
                return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    fallback = Path("D:/jdk21/bin") / (name + (".exe" if os.name == "nt" else ""))
    if fallback.is_file():
        return fallback
    raise SystemExit(f"JDK tool not found: {name}")


def run(args: list[str], timeout: int) -> None:
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    if result.returncode:
        print((result.stdout + result.stderr).decode("ascii", "backslashreplace"))
        raise SystemExit(result.returncode)
    if result.stdout:
        print(result.stdout.decode("ascii", "backslashreplace").strip())


if __name__ == "__main__":
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="bt-plan-") as work:
        run([
            str(find_tool("javac")), "-J-Duser.language=en", "-J-Xmx256m",
            "-encoding", "UTF-8", "-d", work,
            str(ROOT / "android/src/app/link/mobile/BtTaskPlan.java"),
            str(ROOT / "android/tests/BtTaskPlanChecks.java"),
        ], timeout=60)
        run([
            str(find_tool("java")), "-Xmx256m", "-ea", "-cp", work,
            "app.link.mobile.BtTaskPlanChecks",
        ], timeout=20)
