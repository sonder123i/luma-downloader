"""Offline checks for BiliPgcPlan + PublicMedia.Stream using cached org.json."""
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"


def resolve_tool(name):
    java_home = os.environ.get("JAVA_HOME")
    if java_home and (Path(java_home) / "bin" / (name + ".exe")).is_file():
        return str(Path(java_home) / "bin" / (name + ".exe"))
    return name


def main():
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ["ANDROID_SDK_ROOT"])
    platforms = sorted((sdk / "platforms").glob("android-*/android.jar"))
    cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))
    jars = sorted((cache / "caches/modules-2/files-2.1/org.json/json").glob("*/*/json-[0-9]*.jar"))
    if not platforms or not jars:
        raise SystemExit("Requires Android SDK and cached org.json:json")
    javac = resolve_tool("javac")
    java = resolve_tool("java")
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="bili-pgc-") as work:
        names = ("Sources", "ShareParser", "JoinTracks", "SiteAuth", "PublicMedia",
                 "RecoveryPlan", "DocumentCopy", "DirectBatch", "LinkPlanner", "BiliMultiSelect")
        sources = [SRC / f"{name}.java" for name in names]
        subprocess.run(
            [javac, "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
             "-cp", os.pathsep.join(map(str, [jars[-1], platforms[-1]])),
             *sources, ROOT / "android/tests/BiliPgcPlanChecks.java"],
            check=True, timeout=60,
        )
        subprocess.run(
            [java, "-Xmx256m", "-cp", os.pathsep.join([work, str(jars[-1])]),
             "app.link.mobile.BiliPgcPlanChecks"],
            check=True, timeout=20,
        )
    print("PASS check_bili_pgc_plan")


if __name__ == "__main__":
    main()
