"""Compile production restart rules without Android, credentials or network."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
sources = ["RecoveryPlan", "TaskIndex", "TaskSnapshot", "TransferQueue", "DirectBatch", "ShareParser"]
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="recovery-") as work:
    subprocess.run(["javac", "-encoding", "UTF-8", "-d", work,
                    *(src / (name + ".java") for name in sources),
                    root / "android/tests/RecoveryChecks.java"], check=True)
    subprocess.run(["java", "-ea", "-cp", work, "app.link.mobile.RecoveryChecks"], check=True)
