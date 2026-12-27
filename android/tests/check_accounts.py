"""Offline checks for account scope and QR protocol using cached org.json."""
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
    zxing = next((cache / "caches/modules-2/files-2.1/com.google.zxing/core/3.5.3").glob("*/core-3.5.3.jar"))
    if not platforms or not jars:
        raise SystemExit("Requires Android SDK and cached org.json:json")
    javac = resolve_tool("javac")
    java = resolve_tool("java")
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="accounts-") as work:
        names = ("Sources", "ShareParser", "JoinTracks", "SiteAuth", "BiliLoginApi", "PublicMedia",
                 "RecoveryPlan", "DocumentCopy", "DirectBatch", "LinkPlanner", "BiliMultiSelect")
        sources = [SRC / f"{name}.java" for name in names]
        subprocess.run(
            [javac, "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
             "-cp", os.pathsep.join(map(str, [jars[-1], zxing, platforms[-1]])),
             *sources, ROOT / "android/tests/AccountChecks.java"],
            check=True, timeout=60,
        )
        subprocess.run(
            [java, "-Xmx256m", "-cp", os.pathsep.join([work, str(jars[-1]), str(zxing)]),
             "app.link.mobile.AccountChecks"],
            check=True, timeout=20,
        )
    print("PASS check_accounts")


if __name__ == "__main__":
    main()
