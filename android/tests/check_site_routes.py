"""Compile and run SiteRouteChecks for LinkPlanner list/opus/series routing."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


def resolve_tool(name: str) -> Path:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = Path(java_home) / "bin" / (name + (".exe" if os.name == "nt" else ""))
        if candidate.is_file():
            return candidate
    which = shutil.which(name)
    if which:
        return Path(which)
    return Path("D:/jdk21/bin") / (name + (".exe" if os.name == "nt" else ""))


root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
tests = root / "android/tests"
javac = resolve_tool("javac")
java = resolve_tool("java")

names = (
    "LinkPlanner",
    "ShareParser",
    "Sources",
    "DocumentCopy",
    "BiliCollectionRoute",
    "BiliImageListPlan",
    "SiteAuth", "BiliListParser",
    "BiliOpusParser",
    "CnSeriesParser",
)

(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="site-routes-") as work:
    subprocess.run(
        [
            str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
            *[str(src / f"{n}.java") for n in names],
            str(tests / "SiteRouteChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [
            str(java), "-Xmx256m", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
            "-ea", "-cp", work, "app.link.mobile.SiteRouteChecks",
        ],
        check=True,
        timeout=30,
    )
print("PASS site routes checks")
