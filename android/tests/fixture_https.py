"""Build an isolated emulator fixture, or serve deterministic synthetic samples.

The A07 sample keeps its exact name, size and SHA-256 so earlier steps stay repeatable.
The A08/A09 samples have distinct names, sizes and digests for batch, queue and fault checks.
A09 adds /redir/<name>, /transient503/<name>, /denied403.mp4 and /missing404.mp4.
"""
import argparse
import hashlib
import http.server
import json
import shutil
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

android = Path(__file__).resolve().parents[1]

# name -> (size in bytes, seed, ETag). The first entry is the A07 sample, unchanged.
SAMPLES = {
    "A07-synthetic.mp4": (96 * 1024 * 1024, b"link-fixture-07", '"link-07-96"'),
    "A08-batch-one.mp4": (1 * 1024 * 1024, b"link-fixture-08-one", '"link-08-1m"'),
    "A08-batch-two.mp3": (2 * 1024 * 1024 + 4096, b"link-fixture-08-two", '"link-08-2m"'),
    "A08-queue-three.webm": (8 * 1024 * 1024, b"link-fixture-08-three", '"link-08-8m"'),
}

# Seconds to pause per 64 KiB chunk.
RATES = {"A07-synthetic.mp4": 0.06}
DEFAULT_RATE = 0.028

STATE_LOCK = threading.Lock()
TRANSIENT_SEEN = set()


def content(seed, size):
    """Deterministic bytes built from a 64 KiB block, so a range can resume at any offset."""
    block = hashlib.shake_256(seed).digest(65536)
    repeat = size // len(block) + 1
    return (block * repeat)[:size]


def sha256(seed, size):
    return hashlib.sha256(content(seed, size)).hexdigest()


def manifest():
    return [
        {"name": name, "size": size, "sha256": sha256(seed, size), "etag": tag}
        for name, (size, seed, tag) in SAMPLES.items()
    ]


def build(work):
    dest = work / "android"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(
        android,
        dest,
        ignore=shutil.ignore_patterns("build", ".gradle", ".kotlin", "__pycache__", "local.properties"),
    )
    raw = dest / "res/raw"
    raw.mkdir(parents=True, exist_ok=True)
    xml = dest / "res/xml"
    xml.mkdir(parents=True, exist_ok=True)
    cfg = work / "fixture.cnf"
    cfg.write_text("[req]\ndistinguished_name=dn\n[dn]\n", encoding="ascii")
    subprocess.run(["openssl", "req", "-config", cfg, "-addext", "basicConstraints=critical,CA:TRUE",
                    "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=10.0.2.2", "-addext", "subjectAltName=IP:10.0.2.2",
                    "-keyout", work / "local.key", "-out", raw / "fixture.pem"], check=True)
    (xml / "fixture.xml").write_text(
        '<network-security-config><base-config cleartextTrafficPermitted="false">'
        '<trust-anchors><certificates src="@raw/fixture"/></trust-anchors>'
        '</base-config></network-security-config>', encoding="utf8")
    manifest_path = dest / "AndroidManifest.xml"
    text = manifest_path.read_text(encoding="utf8")
    text = text.replace('android:name=".', 'android:name="app.link.mobile.')
    for label in ('android:label="Link 下载"', 'android:label="@string/app_name"'):
        if label in text:
            text = text.replace(label, 'android:label="Luma 测试" android:networkSecurityConfig="@xml/fixture"')
            break
    else:
        raise SystemExit("fixture manifest label not recognised")
    manifest_path.write_text(text, encoding="utf8")
    # Point fixture build at root dev keystore so upgrade / signing stays uniform cleanly
    gradle_file = dest / "build.gradle.kts"
    gradle_file.write_text(
        gradle_file.read_text(encoding="utf8").replace(
            'file("../.tmp/a01/debug.keystore")',
            f'file("{ (android.parent / ".tmp/a01/debug.keystore").as_posix() }")',
        ),
        encoding="utf8",
    )
    write_manifest(work)
    subprocess.run([sys.executable, str(dest / "build.py"), "--app-id", "app.link.mobile.fixture"], check=True)


def write_manifest(work):
    work.mkdir(parents=True, exist_ok=True)
    (work / "samples.json").write_text(json.dumps(manifest(), ensure_ascii=False, indent=2), encoding="utf8")


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (OSError, ConnectionError):
            self.close_connection = True

    def do_GET(self):
        path = self.path.split("?", 1)[0].lstrip("/")
        if path == "denied403.mp4":
            print("denied403", flush=True)
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", "9")
            self.end_headers()
            self.wfile.write(b"forbidden")
            return
        if path == "missing404.mp4":
            print("missing404", flush=True)
            self.send_error(404)
            return
        if path.startswith("redir/"):
            target = path[len("redir/"):]
            if target not in SAMPLES:
                self.send_error(404)
                return
            print("redir", target, "range", self.headers.get("Range"), "if_range", self.headers.get("If-Range"), flush=True)
            self.send_response(302)
            self.send_header("Location", "/" + target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("transient503/"):
            target = path[len("transient503/"):]
            if target not in SAMPLES:
                self.send_error(404)
                return
            with STATE_LOCK:
                first = target not in TRANSIENT_SEEN
                if first:
                    TRANSIENT_SEEN.add(target)
            if first:
                print("transient503", target, flush=True)
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            name = target
        else:
            name = path

        if name not in SAMPLES:
            self.send_error(404)
            return
        size, seed, tag = SAMPLES[name]
        data = content(seed, size)
        header = self.headers.get("Range", "")
        offset = int(header[6:-1]) if header.startswith("bytes=") else 0
        if offset and self.headers.get("If-Range") != tag:
            self.send_error(412)
            return
        print(name, "offset", offset, "if_range", self.headers.get("If-Range"), "ts", round(time.monotonic(), 3), flush=True)
        self.send_response(206 if offset else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("ETag", tag)
        self.send_header("Content-Length", str(size - offset))
        if offset:
            self.send_header("Content-Range", f"bytes {offset}-{size - 1}/{size}")
        self.end_headers()
        try:
            step = 65536
            pause = RATES.get(name, DEFAULT_RATE)
            while offset < size:
                part = data[offset:offset + step]
                self.wfile.write(part)
                offset += len(part)
                time.sleep(pause)
            print("finished", name, offset, "ts", round(time.monotonic(), 3), flush=True)
        except (OSError, ConnectionError):
            print("interrupted", name, offset, "ts", round(time.monotonic(), 3), flush=True)


def serve(work):
    (work / "stop").unlink(missing_ok=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(work / "android/res/raw/fixture.pem", work / "local.key")
    with http.server.ThreadingHTTPServer(("127.0.0.1", 18443), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.timeout = 1
        for item in manifest():
            print("SHA256", item["name"], item["size"], item["sha256"], flush=True)
        end = time.monotonic() + 1800
        while time.monotonic() < end and not (work / "stop").exists():
            server.handle_request()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["build", "serve", "list"])
    ap.add_argument("--work", default=".tmp/a08/fixture")
    args = ap.parse_args()
    work_dir = (android.parent / args.work).resolve()
    if args.command == "build":
        build(work_dir)
    elif args.command == "serve":
        serve(work_dir)
    elif args.command == "list":
        write_manifest(work_dir)
        for item in manifest():
            print(item["name"], item["size"], item["sha256"])
