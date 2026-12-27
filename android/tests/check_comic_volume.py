"""Compile and run the offline comic volume planner checks on JDK 21."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    temp = ROOT / ".tmp"
    temp.mkdir(exist_ok=True)
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    with tempfile.TemporaryDirectory(dir=temp, prefix="comic-volume-") as work:
        subprocess.run(
            ["javac", "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8",
             "-d", work, str(src / "ComicVolumePlan.java"),
             str(ROOT / "android" / "tests" / "ComicVolumeChecks.java")],
            check=True, timeout=60,
        )
        subprocess.run(
            ["java", "-Xmx256m", "-cp", work, "app.link.mobile.ComicVolumeChecks"],
            check=True, timeout=20,
        )
    print("PASS check_comic_volume")


if __name__ == "__main__":
    main()
