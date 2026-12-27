"""Compile JoinTracks against SDK android.jar and run S04-3 pure-JVM tail/box checks."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


def resolve_javac() -> Path:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = Path(java_home) / "bin" / ("javac.exe" if os.name == "nt" else "javac")
        if candidate.is_file():
            return candidate
    which_javac = shutil.which("javac")
    if which_javac:
        return Path(which_javac)
    fallback = Path("D:/jdk21/bin") / ("javac.exe" if os.name == "nt" else "javac")
    return fallback


root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
sdk = Path(os.environ.get("ANDROID_HOME") or r"E:\AndroidSdk")
android_jar = sdk / "platforms/android-37/android.jar"
if not android_jar.is_file():
    candidates = sorted((sdk / "platforms").glob("*/android.jar"))
    if not candidates:
        raise SystemExit("android.jar not found")
    android_jar = candidates[-1]

javac = resolve_javac()
java = javac.with_name("java" + javac.suffix)
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="join-tail-") as work:
    subprocess.run(
        [
            str(javac), "-J-Xmx256m", "-encoding", "UTF-8",
            "-cp", str(android_jar), "-d", work,
            str(src / "JoinTracks.java"),
            str(root / "android/tests/JoinTracksTailChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    runtime_cp = os.pathsep.join([str(work), str(android_jar)])
    subprocess.run(
        [
            str(java), "-Xmx256m", "-ea", "-cp", runtime_cp,
            "app.link.mobile.JoinTracksTailChecks",
        ],
        check=True,
        timeout=60,
    )
print("PASS S04 JoinTracks tail, negative PTS and MP4 box checks")
