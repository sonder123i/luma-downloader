"""Exercise controlled multi-connection Range downloads with a JVM-only HTTP fixture."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jvm_sources import RANGE_CORE, java_paths

root = Path(__file__).resolve().parents[1]
jdk = Path(os.environ["JAVA_HOME"]) / "bin"
with tempfile.TemporaryDirectory() as folder:
    subprocess.run([jdk/"javac.exe", "-encoding", "UTF-8", "-d", folder,
                    *java_paths(RANGE_CORE, "MediaFailover"),
                    root/"tests/SegmentedRangeChecks.java"], check=True, timeout=60)
    subprocess.run([jdk/"java.exe", "-Xmx512m", "-cp", folder, "app.link.mobile.SegmentedRangeChecks"],
                   check=True, timeout=120)
