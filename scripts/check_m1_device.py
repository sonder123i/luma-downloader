"""Run Android transfer code under ART in a disposable shell directory. No app install."""
from pathlib import Path
import subprocess
import tempfile
import uuid
import sys

from tests.download_helpers import SyntheticConfig, SyntheticHTTPServer

root = Path(__file__).resolve().parents[1]
sdk = Path(sys.argv[1])
adb = sdk / "platform-tools/adb.exe"


def call(*args, code=0, timeout=30):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, errors="replace")
    if p.returncode != code:
        raise RuntimeError((p.returncode, p.stdout[:200], p.stderr[:450]))
    return p.stdout.strip()


def device(*args, **kw):
    return call(adb, "-d", *args, **kw)


def run(work):
    src = root / "android/src/app/link/mobile"
    files = [src / (name + ".java") for name in
             ("GeneralFilePlan", "GeneralFileTransfer", "RangeFile", "SegmentedRangeDownloader")]
    call("javac", "-J-Xmx512m", "--release", "17", "-encoding", "UTF-8", "-d", work,
         *files, root / "android/tests/M1Device.java")
    call("java", "-Xmx512m", "-cp", sdk / "build-tools/36.0.0/lib/d8.jar", "com.android.tools.r8.D8",
         "--lib", sdk / "platforms/android-36/android.jar", "--min-api", "31",
         "--output", work, *work.rglob("*.class"))
    folder = "/data/local/tmp/luma-m1-" + uuid.uuid4().hex
    device("shell", "mkdir", folder)
    dex = folder + "/classes.dex"
    part = folder + "/sample.part"
    try:
        device("push", str(work / "classes.dex"), dex)
        device("shell", "chmod", "444", dex)
        for i in range(3):
            cfg = SyntheticConfig(size=8388608, filename="sample.bin", per_conn_rate_bps=4194304)
            with SyntheticHTTPServer(cfg) as srv:
                port = int(device("reverse", "tcp:0", "tcp:" + str(srv.port)))
                try:
                    args = ("shell", "CLASSPATH=" + dex, "app_process", "/system/bin",
                            "app.link.mobile.M1Device", part, srv.url.replace(":" + str(srv.port) + "/", f":{port}/"),
                            srv.state.expected_sha256)
                    print(device(*args, "stop", code=73), flush=True)
                    def hashes():
                        return device("shell", "sha256sum", part, part + ".gen-meta")
                    before = hashes()
                    device("shell", "chmod", "400", part)
                    try:
                        denied = device(*args, "denied", code=2)
                        print(denied, flush=True)
                        assert denied.startswith("failed checkpoint_failed ")
                        assert hashes() == before
                    finally:
                        device("shell", "chmod", "600", part)
                    n = len(srv.state.requests)
                    print(device(*args, "resume"), flush=True)
                    ranges = [r["range"] for r in srv.state.requests[n:]]
                    print("resume", ranges, flush=True)
                    assert ranges and ranges[0].startswith("bytes=") and int(ranges[0][6:].split("-")[0]) > 0
                    assert device("shell", "sha256sum", part).split()[0] == srv.state.expected_sha256
                    device("shell", "rm", part)
                finally:
                    device("reverse", "--remove", f"tcp:{port}")
    finally:
        device("shell", "rm", "-f", dex, part, part + ".gen-meta", part + ".gen-meta.tmp")
        device("shell", "rmdir", folder)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=root / ".tmp") as td:
        run(Path(td))
