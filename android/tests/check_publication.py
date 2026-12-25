"""Run the durable publication state machine offline."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
(root / ".tmp").mkdir(exist_ok=True)
src = root / "android/src/app/link/mobile"
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="publication-") as work:
    subprocess.run(["javac", "-encoding", "UTF-8", "-d", work,
                    src / "Publication.java", src / "TaskSnapshot.java", src / "TransferQueue.java",
                    src / "TaskIndex.java",
                    root / "android/tests/PublicationChecks.java"], check=True)
    subprocess.run(["java", "-cp", work, "app.link.mobile.PublicationChecks", work], check=True)
