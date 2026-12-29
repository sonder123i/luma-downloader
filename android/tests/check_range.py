"""Exercise resume and refusal to splice with a JVM-only HTTP fixture."""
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
                    root/"tests/RangeChecks.java"], check=True)
    subprocess.run([jdk/"java.exe", "-cp", folder, "app.link.mobile.RangeChecks"], check=True, timeout=30)
