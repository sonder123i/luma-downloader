"""Run pure-JVM smart-library shared contract and local index checks.

Reads tests/fixtures/contracts/smart-library-v1.json (generated from the Windows
Python implementation) and runs SmartLibraryChecks on a plain JDK with no Android
SDK, no org.json and no network. Never installs APKs or touches devices.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    tests = ROOT / "android" / "tests"
    fixture = ROOT / "tests" / "fixtures" / "contracts" / "smart-library-v1.json"
    tmp_base = ROOT / ".tmp"
    tmp_base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp_base, prefix="smartlib-jvm-") as work_s:
        work = Path(work_s)
        classes = work / "classes"
        classes.mkdir()
        files = [
            src / "MiniJson.java",
            src / "SmartLibraryContract.java",
            src / "SmartLibraryIndex.java",
            tests / "SmartLibraryChecks.java",
        ]
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(classes), *map(str, files)], check=True, timeout=120)
        subprocess.run([
            "java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC",
            "-Duser.timezone=Asia/Shanghai",
            "-cp", str(classes), "app.link.mobile.SmartLibraryChecks", str(fixture), str(work / "run"),
        ], check=True, timeout=60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
