"""Exercise pause, a queue restart and final MP4 verification using only loopback.

Run with the selected app directory on PYTHONPATH and its Python interpreter.
The fixture and the task store live in an isolated temporary directory.
"""
import hashlib
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from link_downloader.video_queue import VideoQueue
from link_downloader.worker import ENGINE_DIR


class Feed(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        data = self.server.fixture
        start = self.headers.get("Range", "")
        a, b = start[6:].split("-") if start else ("", "")
        offset = int(a or 0)
        end = int(b)+1 if b else len(data)
        if b:
            self.server.ranges.append((self.path, offset, end))
        self.server.calls.append((offset, self.headers.get("If-Range")))
        self.send_response(206 if start else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(end - offset))
        self.send_header("ETag", '"sample"')
        self.send_header("Accept-Ranges", "bytes")
        if start:
            self.send_header("Content-Range", f"bytes {offset}-{end-1}/{len(data)}")
        self.end_headers()
        try:
            for i in range(offset, end, 65536):
                self.wfile.write(data[i:min(end, i+65536)])
                time.sleep(.012)
        except OSError:
            pass  # A paused worker closes its connection.


def wait_for(queue, task_id, expected):
    loop = QEventLoop()

    def observe(task):
        if task["id"] != task_id:
            return
        if (expected == "paused" and task["status"] == "running"
                and task.get("dashReady") and not queue.pausing):
            queue.pause(task_id)
        if task["status"] in {"paused", "completed", "failed", "cancelled"}:
            loop.quit()

    queue.changed.connect(observe)
    QTimer.singleShot(35000, loop, loop.quit)
    loop.exec()
    queue.changed.disconnect(observe)
    task = queue.tasks[task_id]
    if task["status"] != expected:
        raise RuntimeError((expected, task["status"], task.get("error")))


def check(root, server):
    out = root / "out"
    out.mkdir()
    url = f"http://127.0.0.1:{server.server_port}/fixture.mp4"
    queue = VideoQueue(out)
    queue.configure_transport(slots=2, connections=4, limit_kib=0)
    try:
        task_id = queue.enqueue(url=url, name="本地样片", directory=str(out), height=None)["id"]
        wait_for(queue, task_id, "paused")
    finally:
        queue.shutdown()
    queue = VideoQueue(out)
    queue.configure_transport(slots=2, connections=4, limit_kib=0)
    try:
        if not queue.tasks[task_id].get("dashReady"):
            raise RuntimeError("No persisted checkpoint")
        queue.retry(task_id)
        wait_for(queue, task_id, "completed")
        dest = Path(queue.tasks[task_id]["filePath"])
        if dest.read_bytes() != server.fixture:
            raise RuntimeError("Final video differs from fixture")
        if not any(n > 0 and tag == '"sample"' for n, tag in server.calls):
            raise RuntimeError("No validated Range request")
        if list(out.glob(".link-dash-*")):
            raise RuntimeError("Stale checkpoint after successful download")
        if not server.ranges:
            raise RuntimeError("No parallel ranges observed")
        print("Resume OK", server.calls, len(server.fixture), hashlib.sha256(server.fixture).hexdigest())
    finally:
        queue.shutdown()


def check_pool(root, server):
    out = root / "pool"
    out.mkdir()
    queue = VideoQueue(out)
    queue.configure_transport(slots=2, connections=4, limit_kib=4096)
    loop = QEventLoop()
    try:
        tasks = [queue.enqueue(url=f"http://127.0.0.1:{server.server_port}/{i}.mp4", name=str(i),
                               directory=str(out), height=None)["id"] for i in (1, 2)]
        queue.set_limit(tasks[0], 1024)
        samples = {}
        def observe(task):
            if task["status"] == "failed" or all(queue.tasks[k]["status"] == "completed" for k in tasks):
                loop.quit()
                return
            n = (task.get("transfer") or {}).get("downloaded_bytes", 0)
            if n:
                samples[task["id"]] = n
            if len(samples) == 2 and min(samples.values()) >= 2*1048576 and "elapsed" not in samples:
                samples["elapsed"] = time.monotonic()-begin
                queue.configure_transport(slots=2, connections=4, limit_kib=0)
                queue.set_limit(tasks[0], 0)

        queue.changed.connect(observe)
        QTimer.singleShot(35000, loop, loop.quit)
        begin = time.monotonic()
        loop.exec()
        for key in tasks:
            task = queue.tasks[key]
            if task["status"] != "completed" or Path(task["filePath"]).read_bytes() != server.fixture:
                raise RuntimeError(("pool", task["status"], task.get("error")))
        if not 1.9 <= samples.get("elapsed", 0) or queue._rates or time.monotonic()-begin > 14:
            raise RuntimeError(("live limits", samples))
        print("Two workers OK, changed live limits after %.2fs, finished in %.2fs" %
              (samples["elapsed"], time.monotonic()-begin))
    finally:
        queue.shutdown()


def main():
    app = QCoreApplication([])
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Feed) as server:
        root = Path(tmp)
        src = root / "sample.mp4"
        subprocess.run([str(ENGINE_DIR / "ffmpeg.exe"), "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=960x540:rate=24:duration=22", "-f", "lavfi", "-i",
                        "sine=duration=22", "-c:v", "mpeg4", "-q:v", "3", "-c:a", "aac",
                        str(src)], check=True, timeout=30)
        server.fixture, server.calls, server.ranges = src.read_bytes(), [], []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            check(root, server)
            check_pool(root, server)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
