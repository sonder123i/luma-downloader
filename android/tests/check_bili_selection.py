"""Compile BiliMultiSelect and run pure-JVM multi-select / hidden-selection checks."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="bili-selection-") as work:
    subprocess.run(
        ["javac", "-encoding", "UTF-8", "-d", work, str(src / "BiliMultiSelect.java"),
         str(root / "android/tests/BiliSelectionChecks.java")],
        check=True, timeout=60,
    )
    subprocess.run(["java", "-ea", "-cp", work, "app.link.mobile.BiliSelectionChecks"], check=True, timeout=40)
