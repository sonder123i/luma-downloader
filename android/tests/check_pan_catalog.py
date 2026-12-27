"""Compile and run the offline S14 catalog model with a local JDK."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TESTS = ROOT / "android/tests"


def find_tool(name: str) -> Path:
    home = os.environ.get("JAVA_HOME", "").strip()
    exe = name + (".exe" if os.name == "nt" else "")
    if home:
        candidate = Path(home) / "bin" / exe
        if candidate.is_file():
            return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    fallback = Path("D:/jdk21/bin") / exe
    if fallback.is_file():
        return fallback
    raise SystemExit(f"JDK tool not found: {name}")


def main() -> None:
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="s14-pan-catalog-") as work:
        subprocess.run(
            [
                str(find_tool("javac")), "-J-Duser.language=en", "-J-Xmx256m",
                "-encoding", "UTF-8", "-d", work,
                str(SRC / "PanCatalogPlan.java"), str(TESTS / "PanCatalogChecks.java"),
            ],
            check=True,
            timeout=60,
        )
        subprocess.run(
            [
                str(find_tool("java")), "-Xmx256m", "-ea", "-cp", work,
                "app.link.mobile.PanCatalogChecks",
            ],
            check=True,
            timeout=20,
        )
    print("PASS check_pan_catalog")


if __name__ == "__main__":
    main()
