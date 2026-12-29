"""Compile and run S01-2/S01-3 loopback live JVM checks with real RangeFile and TransferQueue."""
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

out_dir = root / ".tmp" / "android-alignment" / "S01"
out_dir.mkdir(parents=True, exist_ok=True)

sources = [
    "TransferQueue.java", "RetryBudget.java", "RangeFile.java", "SegmentedRangeDownloader.java",
    "TaskIndex.java", "ServiceExit.java",
]
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="s01-live-") as work:
    subprocess.run(
        [str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
         *[str(mobile / s) for s in sources], str(tests / "S01QueueLiveChecks.java")],
        check=True, timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.S01QueueLiveChecks", str(out_dir)],
        check=True, timeout=120,
    )
