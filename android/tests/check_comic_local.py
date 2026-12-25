"""Run pure-JVM comic local planner, archive and publication checks."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    (ROOT / ".tmp").mkdir(exist_ok=True)
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    tests = ROOT / "android" / "tests"
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="comic-jvm-") as work:
        out = Path(work) / "classes"
        out.mkdir()
        files = [
            src / "Publication.java",
            src / "ComicPlan.java",
            src / "ComicSelection.java",
            src / "ComicImage.java",
            src / "ComicArchive.java",
            tests / "ComicLocalChecks.java",
            tests / "ComicReviewChecks.java",
        ]
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(out), *map(str, files)], check=True, timeout=120)
        work_dir = Path(work) / "run"
        work_dir.mkdir()
        subprocess.run(["java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC", "-cp", str(out), "app.link.mobile.ComicLocalChecks", "selftest", str(work_dir)],
                       check=True, timeout=60)
        subprocess.run(["java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC", "-cp", str(out), "app.link.mobile.ComicReviewChecks"], check=True, timeout=90)
    print("check_comic_local: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
