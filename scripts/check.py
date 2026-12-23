"""Verify the Windows development environment with disposable local fixtures."""

import functools
import hashlib
import http.server
import json
import os
import queue
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path
from threading import Thread

from PySide6.QtCore import qVersion
from PySide6.QtWidgets import QApplication, QLabel
from yt_dlp import YoutubeDL


ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".tools" / "bin"


def run(binary, *args):
    return subprocess.check_output(
        [BIN / f"{binary}.exe", *args], text=True, encoding="utf-8", timeout=20
    ).strip()


def check_qt():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication([])
    widget = QLabel("Download client smoke check")
    widget.show()
    app.processEvents()
    widget.close()
    print(f"OK PySide6 / Qt {qVersion()} (offscreen)")


def check_session_protection():
    """Exercise current-user encryption in memory without opening any session file."""
    sys.path.insert(0, str(ROOT))
    try:
        from link_downloader.bilibili_login import DpapiProtector, SessionStoreError
    finally:
        sys.path.pop(0)
    protector = DpapiProtector()
    sample = os.urandom(32)
    try:
        encrypted = protector.protect(sample)
        if encrypted == sample or protector.unprotect(encrypted) != sample:
            raise RuntimeError("DPAPI round trip returned inconsistent data")
    except SessionStoreError:
        print("BLOCKED Windows user DPAPI: Bilibili/YouTube session persistence unavailable")
        return
    print("OK Windows user DPAPI in-memory round trip")


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def check_video(work):
    if run("deno", "eval", "console.log(6 * 7)") != "42":
        raise RuntimeError("Deno did not execute the fixture")
    print(f"OK {run('deno', '--version').splitlines()[0]} / yt-dlp-ejs {version('yt-dlp-ejs')}")

    sample = work / "sample.mp4"
    run(
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=10",
        "-t", "0.4", "-c:v", "mpeg4", str(sample),
    )
    codec = run(
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=codec_name", "-of", "csv=p=0", str(sample),
    )
    if codec != "mpeg4":
        raise RuntimeError(f"Unexpected video fixture codec: {codec!r}")
    print(f"OK {run('ffmpeg', '-version').splitlines()[0]} / ffprobe")

    output = work / "downloaded.mp4"
    serve_fixture = functools.partial(FixtureHandler, directory=str(work))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), serve_fixture) as server:
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/{sample.name}"
            options = {
                "ffmpeg_location": str(BIN),
                "noprogress": True,
                "outtmpl": str(output),
                "proxy": "",
                "quiet": True,
                "retries": 0,
                "socket_timeout": 5,
            }
            with YoutubeDL(options) as downloader:
                downloader.extract_info(url, download=True)
        finally:
            server.shutdown()
            serving.join()
    if output.read_bytes() != sample.read_bytes():
        raise RuntimeError("The yt-dlp download did not match the fixture")
    print(f"OK yt-dlp {version('yt-dlp')} parsed and downloaded a local HTTP video")


def check_torrent(work, request):
    """Use a self-created torrent and its cached metadata; never add a P2P task."""
    content = b"link-test"
    info = (b"d6:lengthi9e4:name8:test.bin12:piece lengthi16384e6:pieces20:"
            + hashlib.sha1(content).digest() + b"e")
    digest = hashlib.sha1(info).hexdigest()
    path = work / "local sample.torrent"
    path.write_bytes(b"d4:info" + info + b"e")
    for i, source in enumerate((str(path.resolve()), "magnet:?xt=urn:btih:" + digest)):
        base = 10 + i * 3
        if i and not (work / "pan" / "torrent" / (digest + ".torrent")).is_file():
            raise RuntimeError("No cached test torrent; refusing online metadata lookup")
        links = request(base, "detect", text=source)["shares"]
        if len(links) != 1 or links[0]["provider"] != "torrent" or links[0]["url"] != source:
            raise RuntimeError("Unexpected torrent detection result")
        result = request(base + 1, "openShare", link=links[0], pwd="")
        entries = result["entries"]
        if [(e["name"], e["size"]) for e in entries] != [("test.bin", len(content))]:
            raise RuntimeError("Wrong torrent file listing")
        request(base + 2, "closeShare", sessionId=result["sessionId"])
    print("OK local torrent and cached magnet metadata")


def check_pan(work):
    with subprocess.Popen(
        [BIN / "pan-engine.exe", "-data", work / "pan", "-download", work / "downloads"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    ) as engine:
        messages = queue.Queue()

        def read_output():
            for line in engine.stdout:
                messages.put(line)
            messages.put(None)

        Thread(target=read_output, daemon=True).start()

        def receive(key, value):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    line = messages.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty:
                    break
                if line is None:
                    raise RuntimeError(f"pan-engine closed stdout while waiting for {key}={value!r}")
                message = json.loads(line)
                if message.get("event") == "fatal":
                    raise RuntimeError(f"pan-engine startup failed: {message.get('data')}")
                if message.get(key) == value:
                    return message
            raise TimeoutError(f"pan-engine did not send {key}={value!r}")

        def request(request_id, method, **params):
            payload = {"id": request_id, "method": method, "params": params}
            engine.stdin.write(json.dumps(payload) + "\n")
            engine.stdin.flush()
            reply = receive("id", request_id)
            if reply.get("error"):
                raise RuntimeError(f"pan-engine {method}: {reply['error']}")
            return reply.get("result")

        try:
            ready = receive("event", "ready")
            engine_version = request(1, "ping")
            if not engine_version or engine_version != ready["data"]["version"]:
                raise RuntimeError("pan-engine did not return a consistent version")
            shares = request(
                2, "detect", text="https://pan.baidu.com/s/1Fixture https://pan.quark.cn/s/fixture"
            )["shares"]
            if {share["provider"] for share in shares} != {"baidu", "quark"}:
                raise RuntimeError(f"Unexpected providers: {shares!r}")
            check_torrent(work, request)
            status = request(80, "tgStatus")
            if status.get("loggedIn") is not False or not isinstance(status.get("hasApi"), bool):
                raise RuntimeError("Unexpected Telegram status for a fresh data directory")
            print("OK Telegram status in an isolated, signed-out session")
            if request(3, "shutdown") is not True or engine.wait(timeout=10) != 0:
                raise RuntimeError("pan-engine did not shut down cleanly")
        finally:
            if engine.poll() is None:
                engine.kill()
    print(f"OK pan-engine {engine_version} startup, JSON IPC, Baidu/Quark recognition and shutdown")

    data = work / "pan"
    snapshot = data / "tasks.json"
    partial = data / "tasks.json.tmp"
    if not snapshot.is_file() or partial.exists() or json.loads(snapshot.read_text(encoding="utf-8")).get("tasks") != []:
        raise RuntimeError("pan-engine did not persist a valid task file on shutdown")

    sample = {"tasks": [{"id": "persistence-fixture", "provider": "baidu", "name": "check",
                         "status": "paused", "size": 32, "downloaded": 0, "state": {"size": -1}}]}
    previous = (json.dumps(sample) + "\n").encode("utf-8")
    snapshot.write_bytes(previous)
    requests = [{"id": 1, "method": "listTasks"}, {"id": 2, "method": "shutdown"}]
    restarted = subprocess.run(
        [BIN / "pan-engine.exe", "-data", data, "-download", work / "downloads"],
        input="".join(f"{json.dumps(request)}\n" for request in requests),
        capture_output=True, encoding="utf-8", timeout=20, check=True,
    )
    replies = {frame.get("id"): frame.get("result") for frame in map(json.loads, restarted.stdout.splitlines())}
    loaded = replies.get(1) or []
    persisted = json.loads(snapshot.read_text(encoding="utf-8")).get("tasks") or []
    if (
        replies.get(2) is not True or partial.exists() or snapshot.read_bytes() == previous
        or any(len(tasks) != 1 or tasks[0].get("id") != "persistence-fixture"
               or tasks[0].get("status") != "paused" for tasks in (loaded, persisted))
    ):
        raise RuntimeError("pan-engine did not restore and replace the persisted task file")
    print("OK pan-engine task persistence, atomic replacement and restart recovery")


def main():
    for binary in ("ffmpeg", "ffprobe", "deno", "pan-engine"):
        if not (BIN / f"{binary}.exe").is_file():
            raise SystemExit(f"Missing {binary}.exe; run setup.ps1 first")
    print(f"Python {sys.version.split()[0]}")
    check_qt()
    check_session_protection()
    scratch = ROOT / ".tmp"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        work = Path(directory)
        check_video(work)
        check_pan(work)


if __name__ == "__main__":
    main()
