"""Bounded, offline S11 media playlist checks using only the JDK."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def resolve_javac() -> Path:
    exe = "javac.exe" if os.name == "nt" else "javac"
    home = os.environ.get("JAVA_HOME")
    if home:
        candidate = Path(home) / "bin" / exe
        if candidate.is_file():
            return candidate
    return Path(shutil.which("javac") or Path("D:/jdk21/bin") / exe)


ROOT = Path(__file__).resolve().parents[2]
javac = resolve_javac()
java = javac.with_name("java" + javac.suffix)
(ROOT / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="s11-hls-fmp4-") as work:
    subprocess.run(
        [
            str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8",
            "-d", work, str(ROOT / "android/src/app/link/mobile/HlsFmp4Plan.java"),
            str(ROOT / "android/tests/HlsFmp4Checks.java"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.HlsFmp4Checks"],
        check=True,
        timeout=20,
    )
print("PASS check_hls_fmp4")
