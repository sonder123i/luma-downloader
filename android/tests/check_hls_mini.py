"""Offline HLS checks, including loopback and optional generated H.264/AAC transport stream."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    java_home = Path(os.environ.get("JAVA_HOME", r"D:\jdk21"))
    javac = java_home / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    java = java_home / "bin" / ("java.exe" if os.name == "nt" else "java")
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    tests = ROOT / "android" / "tests"
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(
            [str(javac), "-encoding", "UTF-8", "-d", folder,
             str(src / "HlsMini.java"), str(src / "WebStreams.java"), str(src / "MiniJson.java"),
             str(tests / "WebStreamsChecks.java"), str(tests / "HlsMiniChecks.java")],
            check=True, timeout=60,
        )
        subprocess.run(
            [str(java), "-Xmx128m", "-cp", folder, "app.link.mobile.HlsMiniChecks"],
            check=True, timeout=30,
        )
        ffmpeg = ROOT / ".tools/bin/ffmpeg.exe"
        fixture = []
        if ffmpeg.is_file():
            subprocess.run(
                [str(ffmpeg), "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10",
                 "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "2", "-threads", "1",
                 "-c:v", "libx264", "-g", "10", "-bf", "0", "-c:a", "aac", "-f", "hls",
                 "-hls_time", "1", "-hls_list_size", "0", "clip.m3u8"],
                cwd=folder, check=True, timeout=15,
            )
            fixture = [folder]
        subprocess.run(
            [str(java), "-Xmx128m", "-cp", folder, "app.link.mobile.WebStreamsChecks", *fixture],
            check=True, timeout=30,
        )
        if fixture:
            subprocess.run(
                [str(ffmpeg), "-nostdin", "-v", "error", "-xerror", "-threads", "1", "-i", "result.ts",
                 "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
                cwd=folder, check=True, timeout=15,
            )
            print("PASS generated H.264/AAC TS, both tracks decoded")
    print("check_hls_mini: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
