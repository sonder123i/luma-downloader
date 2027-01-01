"""Compile and run NetPolicy, DiskSpace and CrashLog pure-JVM checks."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"


def main():
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="net-budget-") as work:
        sources = [SRC / (name + ".java") for name in ("NetPolicy", "DiskSpace", "NetHold", "RetryBudget", "RangeFile", "SegmentedRangeDownloader", "CrashLog")]
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", work, *sources, TEST / "NetAndBudgetChecks.java"],
                       check=True, timeout=60)
        subprocess.run(["java", "-Xmx256m", "-cp", work, "app.link.mobile.NetAndBudgetChecks"],
                       check=True, timeout=30)


if __name__ == "__main__":
    main()
