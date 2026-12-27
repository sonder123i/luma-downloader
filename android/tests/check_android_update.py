"""Compile and run the real pure-JVM Android update manifest verifier."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"
FIXTURE = TEST / "fixtures/android-update-signed.json"


def main() -> None:
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="android-update-") as work:
        sources = [
            SRC / "MiniJson.java",
            SRC / "AndroidUpdateManifest.java",
            TEST / "AndroidUpdateManifestChecks.java",
        ]
        subprocess.run(
            ["javac", "-encoding", "UTF-8", "-d", work, *map(str, sources)],
            check=True,
            timeout=60,
        )
        subprocess.run(
            [
                "java",
                "-Xmx256m",
                "-cp",
                work,
                "app.link.mobile.AndroidUpdateManifestChecks",
                str(FIXTURE),
            ],
            check=True,
            timeout=30,
        )


if __name__ == "__main__":
    main()
