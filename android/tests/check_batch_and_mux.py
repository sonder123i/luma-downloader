"""Compile JoinTracks (against SDK android.jar) and BiliMultiSelect, run pure-JVM gate/duration checks."""
from pathlib import Path
import os
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
sdk = Path(os.environ.get("ANDROID_HOME") or r"E:\AndroidSdk")
android_jar = sdk / "platforms/android-37/android.jar"
if not android_jar.is_file():
    candidates = sorted((sdk / "platforms").glob("*/android.jar"))
    if not candidates:
        raise SystemExit("android.jar not found")
    android_jar = candidates[-1]

(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="batch-mux-") as work:
    subprocess.run(
        ["javac", "-encoding", "UTF-8", "-cp", str(android_jar), "-d", work,
         str(src / "BiliMultiSelect.java"), str(src / "JoinTracks.java"), str(src / "TaskSnapshot.java"), str(src / "TransferQueue.java"), str(src / "RecoveryPlan.java"), str(src / "DirectBatch.java"),
         str(root / "android/tests/BatchAndMuxChecks.java")],
        check=True,
    )
    subprocess.run(["java", "-ea", "-cp", work, "app.link.mobile.BatchAndMuxChecks"], check=True)
