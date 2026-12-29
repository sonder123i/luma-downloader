"""Exercise resume and refusal to splice with a JVM-only HTTP fixture."""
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
                    *java_paths(RANGE_CORE),
                    root/"tests/RangeChecks.java"], check=True)
    subprocess.run([jdk/"java.exe", "-cp", folder, "app.link.mobile.RangeChecks"], check=True, timeout=30)
