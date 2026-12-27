"""Run the pure JDK S17 library receipt ledger checks."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def resolve_javac() -> Path:
    name = "javac.exe" if os.name == "nt" else "javac"
    home = os.environ.get("JAVA_HOME")
    if home:
        candidate = Path(home) / "bin" / name
        if candidate.is_file():
            return candidate
    return Path(shutil.which("javac") or Path("D:/jdk21/bin") / name)


ROOT = Path(__file__).resolve().parents[2]
javac = resolve_javac()
java = javac.with_name("java" + javac.suffix)
(ROOT / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="s17-ledger-") as work:
    subprocess.run(
        [
            str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8",
            "-d", work,
            str(ROOT / "android/src/app/link/mobile/LibraryReceiptLedger.java"),
            str(ROOT / "android/tests/LibraryReceiptChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.LibraryReceiptChecks"],
        check=True,
        timeout=20,
    )
print("PASS check_library_receipt")
