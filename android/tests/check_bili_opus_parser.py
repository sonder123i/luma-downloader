"""Compile and run BiliOpusParserChecks with pure JDK (no org.json or Android SDK)."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TESTS = ROOT / "android/tests"


def resolve_tool(name):
    exe = name + (".exe" if os.name == "nt" else "")
    java_home = os.environ.get("JAVA_HOME")
    candidates = []
    if java_home:
        candidates.append(Path(java_home) / "bin" / exe)
    candidates.append(Path(r"D:\jdk21") / "bin" / exe)
    on_path = shutil.which(name)
    if on_path:
        candidates.insert(0, Path(on_path))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise SystemExit(f"找不到 {name}，请设置 JAVA_HOME")


def main():
    javac = resolve_tool("javac")
    java = resolve_tool("java")
    sources = [
        SRC / "BiliCollectionRoute.java",
        SRC / "BiliImageListPlan.java",
        SRC / "SiteAuth.java", SRC / "BiliListParser.java",
        SRC / "BiliOpusParser.java",
        TESTS / "BiliOpusParserChecks.java",
    ]
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="bili-opus-parser-") as work:
        subprocess.run(
            [
                javac, "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8",
                "-d", work, *[str(p) for p in sources],
            ],
            check=True,
            timeout=60,
        )
        subprocess.run(
            [
                java, "-Xmx256m", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
                "-ea", "-cp", work, "app.link.mobile.BiliOpusParserChecks",
            ],
            check=True,
            timeout=60,
        )
    print("PASS check_bili_opus_parser")


if __name__ == "__main__":
    main()
