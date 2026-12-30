"""Run pure-JVM offline contract checks for Komiic, WeebCentral, Baozimh and Resume v2."""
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
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="comic-breeze-jvm-") as work:
        out = Path(work) / "classes"
        out.mkdir()
        files = [
            src / "Publication.java",
            src / "ComicPlan.java",
            src / "ComicSelection.java",
            src / "ComicImage.java",
            src / "ComicArchive.java",
            src / "ComicSource.java",
            src / "ComicResourceBudget.java",
            src / "ComicLanguage.java",
            src / "ComicHttpUtil.java",
            src / "ComicMangaDex.java",
            src / "ComicKomiic.java",
            src / "ComicWeebCentral.java",
            src / "ComicBaozimh.java",
            src / "ComicDirectSource.java",
            src / "ComicDownloadJob.java",
            tests / "ComicBreezeSourcesChecks.java",
        ]
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(out), *map(str, files)], check=True, timeout=120)
        work_dir = Path(work) / "run"
        work_dir.mkdir()
        proc = subprocess.run(
            ["java", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8",
             "-cp", str(out), "app.link.mobile.ComicBreezeSourcesChecks", str(work_dir)],
            timeout=120, capture_output=True,
        )
        sys.stdout.buffer.write(proc.stdout)
        sys.stderr.buffer.write(proc.stderr)
        if proc.returncode != 0:
            return proc.returncode
    print("check_comic_breeze_sources: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
