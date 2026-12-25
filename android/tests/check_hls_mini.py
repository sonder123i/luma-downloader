"""Compile and run pure-JVM HLS prototype checks (includes local loopback HTTP fetch)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    java_home = Path(os.environ.get("JAVA_HOME", r"D:\jdk21"))
    javac = java_home / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    java = java_home / "bin" / ("java.exe" if os.name == "nt" else "java")
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    tests = ROOT / "android" / "tests"
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(
            [str(javac), "-encoding", "UTF-8", "-d", folder,
             str(src / "HlsMini.java"), str(tests / "HlsMiniChecks.java")],
            check=True, timeout=60,
        )
        subprocess.run(
            [str(java), "-Xmx128m", "-cp", folder, "app.link.mobile.HlsMiniChecks"],
            check=True, timeout=30,
        )
    print("check_hls_mini: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
