"""Offline S10 format choices. Run under the coordinator's serial lock."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def resolve_javac() -> Path:
    executable = "javac.exe" if os.name == "nt" else "javac"
    if home := os.environ.get("JAVA_HOME"):
        candidate = Path(home) / "bin" / executable
        if candidate.is_file():
            return candidate
    return Path(shutil.which(executable) or Path("D:/jdk21/bin") / executable)


javac = resolve_javac()
java = javac.with_name("java" + javac.suffix)
(ROOT / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="s10-format-") as work:
    subprocess.run(
        [
            str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8",
            "-d", work, str(ROOT / "android/src/app/link/mobile/YtdlpFormatPlan.java"),
            str(ROOT / "android/tests/YtdlpFormatChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.YtdlpFormatChecks"],
        check=True,
        timeout=20,
    )
print("PASS check_ytdlp_format")
