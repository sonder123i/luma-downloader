"""Compile and run S11 media container and codec remux compatibility checks."""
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
javac = resolve_javac()
java = javac.with_name("java" + javac.suffix)
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="s11-container-rules-") as work:
    subprocess.run(
        [
            str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
            str(src / "MediaContainerRules.java"),
            str(root / "android/tests/S11ContainerRulesChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [
            str(java), "-Xmx256m", "-ea", "-cp", work,
            "app.link.mobile.S11ContainerRulesChecks",
        ],
        check=True,
        timeout=60,
    )
print("PASS S11 offline media container rules checks")
