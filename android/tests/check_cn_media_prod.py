"""Run C5 production-pipeline integration checks against real Android classes on JDK 21."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOBILE = ROOT / "android" / "src" / "app" / "link" / "mobile"
TESTS = ROOT / "android" / "tests"

SOURCES = [
    MOBILE / "MiniJson.java",
    MOBILE / "CnMediaModels.java",
    MOBILE / "SiteAuth.java", MOBILE / "CnMediaGuard.java",
    MOBILE / "CnMediaParser.java",
    MOBILE / "RecoveryPlan.java",
    MOBILE / "DirectBatch.java",
    MOBILE / "MediaFailover.java",
    MOBILE / "RetryBudget.java",
    MOBILE / "RangeFile.java",
    MOBILE / "SegmentedRangeDownloader.java",
    MOBILE / "DocumentCopy.java",
    MOBILE / "Publication.java",
    TESTS / "CnMediaProdChecks.java",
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
    jdk = _jdk_bin()
    javac = jdk / ("javac.exe" if os.name == "nt" else "javac")
    java = jdk / ("java.exe" if os.name == "nt" else "java")

    with tempfile.TemporaryDirectory(prefix="cn-prod-jvm-") as tmp:
        comp = subprocess.run(
            [str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", tmp, *map(str, SOURCES)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
        )
        if comp.returncode != 0:
            print("FAIL compile:\n" + (comp.stderr or "")[-3000:])
            return 1
        run = subprocess.run(
            [str(java), "-Xmx256m", "-ea", "-cp", tmp, "app.link.mobile.CnMediaProdChecks"],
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
