"""Run S01-1 identity/plan/confirmation pure-JVM checks serially in a bounded child process."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
mobile = root / "android/src/app/link/mobile"
tests = root / "android/tests"
java_home = os.environ.get("JAVA_HOME") or r"D:\jdk21"
jdk_bin = Path(java_home) / "bin"
javac = jdk_bin / ("javac.exe" if os.name == "nt" else "javac")
java = jdk_bin / ("java.exe" if os.name == "nt" else "java")
if not javac.exists():
    javac = Path(shutil.which("javac") or "javac")
    java = Path(shutil.which("java") or "java")

sources = [
    "LinkPlanner.java", "ShareParser.java", "Sources.java", "DocumentCopy.java",
    "DirectBatch.java", "TaskIndex.java",
]
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="s01-identity-") as work:
    subprocess.run(
        [str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
         *[str(mobile / s) for s in sources], str(tests / "S01IdentityChecks.java")],
        check=True, timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.S01IdentityChecks"],
        check=True, timeout=60,
    )
