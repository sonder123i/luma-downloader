"""Compile and run the real pure-JVM Android update manifest verifier."""
from pathlib import Path
import subprocess
import tempfile
import sys
import zipfile
import json

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"
FIXTURE = TEST / "fixtures/android-update-signed.json"


def main() -> None:
    sys.path.insert(0, str(ROOT))
    from scripts.make_update_manifest import android_reuse

    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="android-update-") as work:
        folder = Path(work)
        for index, name in enumerate(("base.apk", "target.apk")):
            with zipfile.ZipFile(folder / name, "w") as apk:
                apk.writestr("classes.dex", b"x" * (50 + index))
                apk.writestr("lib/engine.so", b"a" * 150000)
                apk.writestr("changes", bytes([index]) * 1000)
                apk.writestr("assets/runtime", b"b" * 100000)
        plan = android_reuse((folder / "base.apk").read_bytes(), (folder / "target.apk").read_bytes())
        assert plan and len(plan["ranges"]) == 2
        (folder / "reuse.json").write_text(json.dumps(plan), encoding="utf8")
        sources = [
            SRC / "MiniJson.java",
            SRC / "AndroidUpdateManifest.java",
            SRC / "AndroidUpdatePolicy.java",
            SRC / "AndroidUpdateDelta.java",
            SRC / "AndroidUpdateFiles.java",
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
                work,
            ],
            check=True,
            timeout=30,
        )


if __name__ == "__main__":
    main()
