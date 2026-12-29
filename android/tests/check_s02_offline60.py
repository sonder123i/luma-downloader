"""Compile and run the real 60-second outage S02-1 loopback check (bounded <115s child timeout)."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
mobile = root / "android/src/app/link/mobile"
tests = root / "android/tests"
java_home = os.environ.get("JAVA_HOME") or r"D:\jdk21"
jdk_bin = Path(java_home) / "bin"
javac = jdk_bin / ("javac.exe" if os.name == "nt" else "javac")
java = jdk_bin / ("java.exe" if os.name == "nt" else "java")

(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="s02-offline60-") as work:
    subprocess.run(
        [str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
         str(mobile / "TransferQueue.java"), str(mobile / "RetryBudget.java"), str(mobile / "RangeFile.java"), str(mobile / "SegmentedRangeDownloader.java"),
         str(mobile / "NetPolicy.java"), str(mobile / "NetHold.java"), str(tests / "S02OfflineRangeChecks.java")],
        check=True, timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.S02OfflineRangeChecks"],
        check=True, timeout=115,
    )
