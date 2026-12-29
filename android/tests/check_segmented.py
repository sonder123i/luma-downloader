"""Exercise controlled multi-connection Range downloads with a JVM-only HTTP fixture."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
jdk = Path(os.environ["JAVA_HOME"]) / "bin"
with tempfile.TemporaryDirectory() as folder:
    subprocess.run([jdk/"javac.exe", "-encoding", "UTF-8", "-d", folder,
                    root/"src/app/link/mobile/RetryBudget.java",
                    root/"src/app/link/mobile/RangeFile.java",
                    root/"src/app/link/mobile/SegmentedRangeDownloader.java",
                    root/"src/app/link/mobile/MediaFailover.java",
                    root/"tests/SegmentedRangeChecks.java"], check=True, timeout=60)
    subprocess.run([jdk/"java.exe", "-Xmx512m", "-cp", folder, "app.link.mobile.SegmentedRangeChecks"],
                   check=True, timeout=120)
