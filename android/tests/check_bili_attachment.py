"""Compile and run BiliAttachmentChecks (S08 pure output plan, subtitle and danmaku tests)."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
src = root / "android/src/app/link/mobile"
tests = root / "android/tests"
java_home = Path(os.environ.get("JAVA_HOME") or r"D:\jdk21")
javac = java_home / "bin" / ("javac.exe" if os.name == "nt" else "javac")
java = java_home / "bin" / ("java.exe" if os.name == "nt" else "java")

sources = [
    "BiliOutputPlan.java", "BiliSubtitle.java", "BiliDanmaku.java", "BiliSidecar.java", "BiliSubtitleJson.java", "MiniJson.java",
]

(root / ".tmp").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / ".tmp", prefix="bili-attach-") as work:
    subprocess.run(
        [str(javac), "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8", "-d", work,
         *[str(src / s) for s in sources], str(tests / "BiliAttachmentChecks.java")],
        check=True, timeout=60,
    )
    subprocess.run(
        [str(java), "-Xmx256m", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-ea",
         "-cp", work, "app.link.mobile.BiliAttachmentChecks"],
        check=True, timeout=60,
    )
print("PASS check_bili_attachment")
