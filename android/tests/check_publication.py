"""Run the durable publication state machine & real adapter checks offline."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
(root / ".tmp").mkdir(exist_ok=True)
src = root / "android/src/app/link/mobile"
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="publication-") as work:
    subprocess.run(["javac", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
                    src / "Publication.java", src / "TaskSnapshot.java", src / "TransferQueue.java",
                    src / "TaskIndex.java",
                    root / "android/tests/PublicationChecks.java"], check=True, timeout=60)
    subprocess.run(["java", "-Xmx256m", "-cp", work, "app.link.mobile.PublicationChecks", work], check=True, timeout=30)

    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or r"E:\AndroidSdk")
    platforms = sorted((sdk / "platforms").glob("android-*/android.jar"))
    if platforms:
        adapter_work = Path(work) / "adapters"
        adapter_work.mkdir()
        adapter_sources = [
            src / f"{name}.java" for name in (
                "Publication", "PublicationStoreSupport", "TaskIndex",
                "Sources", "SiteAuth", "JoinTracks", "FastMp4",
                "DiskSpace", "RetryBudget", "RangeFile", "SegmentedRangeDownloader",
                "CnMediaModels", "CnMediaGuard", "TrackMerger",
                "GeneralFilePlan", "MediaPublication", "GeneralStore", "ComicStore",
            )
        ]
        subprocess.run([
            "javac", "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", str(adapter_work),
            "-cp", str(platforms[-1]),
            *adapter_sources,
            root / "android/tests/PublicationAdapterChecks.java",
        ], check=True, timeout=60)
        subprocess.run([
            "java", "-Xmx256m", "-cp", os.pathsep.join([str(adapter_work), str(platforms[-1])]),
            "app.link.mobile.PublicationAdapterChecks", str(adapter_work),
        ], check=True, timeout=30)
