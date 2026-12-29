"""Compile and run S02 general-queue 15-minute offline grace and policy isolation checks in a fresh JVM."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"
sys.path.insert(0, str(TEST))
from check_s01_general import STUBS, GENERAL_STORE_DOUBLE  # noqa: E402


def main():
    (ROOT / ".tmp").mkdir(exist_ok=True)
    java_home = os.environ.get("JAVA_HOME") or r"D:\jdk21"
    jdk_bin = Path(java_home) / "bin"
    javac = jdk_bin / ("javac.exe" if os.name == "nt" else "javac")
    java = jdk_bin / ("java.exe" if os.name == "nt" else "java")
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="s02-gen-policy-") as work:
        sources = [SRC / (name + ".java") for name in (
            "GeneralDownloadManager", "TransferWakeLock", "NetPolicy", "NetHold", "GeneralFileTransfer",
            "GeneralFilePlan", "RetryBudget", "RangeFile", "DiskSpace", "SegmentedRangeDownloader", "Publication",
            "PublicationStoreSupport", "ComicResourceBudget", "TaskSnapshot", "TransferQueue", "TaskIndex",
        )]
        stubs = dict(STUBS)
        stubs["app.link.mobile.GeneralStore"] = GENERAL_STORE_DOUBLE
        for qualified, body in stubs.items():
            package, name = qualified.rsplit(".", 1)
            file = Path(work, name + ".java")
            if qualified == "android.database.Cursor":
                content = f"package {package}; public class {name} implements java.io.Closeable {{ {body} }}"
            elif qualified == "app.link.mobile.GeneralStore":
                content = body
            else:
                content = f"package {package}; public class {name} {{ {body} }}"
            file.write_text(content, encoding="utf-8")
            sources.append(file)
        subprocess.run(
            [str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
             *sources, TEST / "S02GeneralPolicyChecks.java"],
            check=True, timeout=60,
        )
        subprocess.run(
            [str(java), "-Xmx256m", "-cp", work, "app.link.mobile.S02GeneralPolicyChecks", work],
            check=True, timeout=60,
        )


if __name__ == "__main__":
    main()
