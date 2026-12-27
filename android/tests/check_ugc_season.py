"""Offline checks for ugc_season cross-BV part identity with cached org.json."""
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"


def main():
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ["ANDROID_SDK_ROOT"])
    platforms = sorted((sdk / "platforms").glob("android-*/android.jar"))
    cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))
    jars = sorted((cache / "caches/modules-2/files-2.1/org.json/json").glob("*/*/json-[0-9]*.jar"))
    if not platforms or not jars:
        raise SystemExit("Requires Android SDK and cached org.json:json")
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="ugc-season-") as work:
        names = ("Sources", "ShareParser", "JoinTracks", "SiteAuth", "PublicMedia", "RecoveryPlan", "DocumentCopy", "DirectBatch", "LinkPlanner", "BiliMultiSelect")
        sources = [SRC / f"{name}.java" for name in names]
        subprocess.run(["javac", "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work, "-cp",
                        os.pathsep.join(map(str, [jars[-1], platforms[-1]])), *sources,
                        Path(__file__).with_name("UgcSeasonChecks.java")], check=True, timeout=60)
        subprocess.run(["java", "-Xmx256m", "-cp", os.pathsep.join([work, str(jars[-1])]),
                        "app.link.mobile.UgcSeasonChecks"], check=True, timeout=20)


if __name__ == "__main__":
    main()
