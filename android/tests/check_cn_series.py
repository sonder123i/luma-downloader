"""Compile and run CnSeriesParser and S12 incremental offline checks."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


def resolve_javac() -> Path:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = Path(java_home) / "bin" / ("javac.exe" if os.name == "nt" else "javac")
        if candidate.is_file():
            return candidate
    which_javac = shutil.which("javac")
    if which_javac:
        return Path(which_javac)
    return Path("D:/jdk21/bin") / ("javac.exe" if os.name == "nt" else "javac")


root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
tests = root / "android/tests"
javac = resolve_javac()
java = javac.with_name("java" + javac.suffix)
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="cn-series-") as work:
    subprocess.run(
        [
            str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
            str(src / "Sources.java"),
            str(src / "CnSeriesParser.java"),
            str(src / "CnIncrementalPlan.java"),
            str(tests / "CnSeriesChecks.java"),
            str(tests / "S12IncrementalChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    for main_class in ("app.link.mobile.CnSeriesChecks", "app.link.mobile.S12IncrementalChecks"):
        subprocess.run(
            [str(java), "-Xmx256m", "-ea", "-cp", work, main_class],
            check=True,
            timeout=20,
        )
print("PASS cn series and incremental ledger checks")
