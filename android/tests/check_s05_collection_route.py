"""Compile and run pure-JVM S05/S09 Bilibili multi-form link routing checks."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
tests = root / "android/tests"


def find_tool(name: str) -> Path:
    """Prefer JAVA_HOME, then PATH, then the local JDK 21 fallback."""
    home = os.environ.get("JAVA_HOME", "").strip()
    if home:
        bin_dir = Path(home) / "bin"
        for candidate in (bin_dir / name, bin_dir / f"{name}.exe"):
            if candidate.is_file():
                return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    suffix = ".exe" if os.name == "nt" else ""
    fallback = Path("D:/jdk21/bin") / f"{name}{suffix}"
    if fallback.is_file():
        return fallback
    raise SystemExit(f"JDK tool not found: {name}")


javac = find_tool("javac")
java = find_tool("java")
(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="s05-collection-route-") as work:
    subprocess.run(
        [
            str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
            str(src / "BiliCollectionRoute.java"),
            str(tests / "S05CollectionRouteChecks.java"),
        ],
        check=True,
        timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-ea", "-cp", work, "app.link.mobile.S05CollectionRouteChecks"],
        check=True,
        timeout=60,
    )
print("PASS S05/S09 Bilibili multi-form collection route checks")
