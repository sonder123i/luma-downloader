"""Run the offline S05 selection checks in two bounded, sequential JDK processes."""
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
javac = Path(shutil.which("javac") or "D:/jdk21/bin/javac.exe")
java = javac.with_name("java" + javac.suffix)
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="s05-selection-") as work:
    subprocess.run(
        [str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
         str(src / "BiliMultiSelect.java"), str(src / "BiliSelectionSession.java"),
         str(root / "android/tests/S05SelectionChecks.java")],
        check=True, timeout=90,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.S05SelectionChecks"],
        check=True, timeout=90,
    )
print("PASS S05 offline selection and pagination")
