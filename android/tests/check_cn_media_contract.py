"""Compile and run Android pure-JVM checks for Douyin, Xiaohongshu and Kuaishou."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOBILE = ROOT / "android" / "src" / "app" / "link" / "mobile"
TESTS = ROOT / "android" / "tests"

SOURCES = [
    MOBILE / "CnMediaModels.java",
    MOBILE / "SiteAuth.java", MOBILE / "CnMediaGuard.java",
    MOBILE / "CnMediaParser.java",
    MOBILE / "CnMediaDownloader.java",
    MOBILE / "ShareParser.java",
    MOBILE / "Sources.java",
    MOBILE / "LinkPlanner.java",
    MOBILE / "DocumentCopy.java",
    TESTS / "CnMediaChecks.java",
]


def _jdk_bin() -> Path:
    home = os.environ.get("JAVA_HOME")
    if home:
        cand = Path(home) / "bin"
        if (cand / "javac.exe").is_file() or (cand / "javac").is_file():
            return cand
    javac = shutil.which("javac")
    if javac:
        return Path(javac).resolve().parent
    raise RuntimeError("JDK javac not found")


def main() -> int:
    missing = [str(p) for p in SOURCES if not p.is_file()]
    if missing:
        print(f"FAIL missing sources: {missing}")
        return 1
    jdk = _jdk_bin()
    javac = jdk / ("javac.exe" if os.name == "nt" else "javac")
    java = jdk / ("java.exe" if os.name == "nt" else "java")

    with tempfile.TemporaryDirectory(prefix="cn-media-jvm-") as tmp:
        comp = subprocess.run(
            [str(javac), "-encoding", "UTF-8", "-d", tmp, *map(str, SOURCES)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
        )
        if comp.returncode != 0:
            print("FAIL compile:\n" + (comp.stderr or "")[-3000:])
            return 1
        run = subprocess.run(
            [str(java), "-Xmx256m", "-ea", "-cp", tmp, "app.link.mobile.CnMediaChecks"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
        )
        print((run.stdout or "").strip())
        if run.returncode != 0:
            print("FAIL run:\n" + (run.stderr or "")[-3000:])
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
