"""Single-use loopback TLS origin for the separate M1 instrumentation APK."""
import base64
import re
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path

SIZE = 8 << 20
DATA = (bytes(range(251)) * (SIZE // 251 + 1))[:SIZE]
PERM = "android.permission.POST_NOTIFICATIONS"


def headers(sock):
    data = b""
    while not data.endswith(b"\r\n\r\n"):
        chunk = sock.recv(4096)
        if not chunk or len(data) > 8192:
            raise ConnectionError()
        data += chunk
    return data.decode("ascii")


class Origin(socketserver.BaseRequestHandler):
    def handle(self):
        server = self.server
        self.request.settimeout(8)
        try:
            if not headers(self.request).startswith("CONNECT 192.0.2.1:443 HTTP/"):
                return
            self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            with server.tls.wrap_socket(self.request, server_side=True) as sock:
                req = headers(sock)
                if not req.startswith("GET /" + server.key + ".bin HTTP/"):
                    return
                match = re.search(r"(?im)^Range: bytes=(\d+)-\r$", req)
                offset = int(match[1]) if match else 0
                if offset >= SIZE:
                    return
                if offset and not re.search(r'(?im)^If-Range: "m1"\r$', req):
                    server.invalid = True
                    return
                server.offsets.append(offset)
                print("TLS GET offset", offset, flush=True)
                status = "206 Partial Content" if offset else "200 OK"
                span = f"Content-Range: bytes {offset}-{SIZE-1}/{SIZE}\r\n" if offset else ""
                sock.sendall((f'HTTP/1.1 {status}\r\n{span}Content-Length: {SIZE-offset}\r\n'
                              'Content-Type: application/octet-stream\r\nETag: "m1"\r\n'
                              'Accept-Ranges: bytes\r\nConnection: close\r\n\r\n').encode())
                for pos in range(offset, SIZE, 32768):
                    if server.mode == "wire" and len(server.offsets) == 1 and pos == 3 << 20:
                        server.cut = pos
                        return
                    sock.sendall(DATA[pos:pos+32768])
                    time.sleep(.075 if server.mode == "active" else .04)
        except OSError as exc:
            print("socket ended", type(exc).__name__, flush=True)


def permission_exit(info, pid, target):
    for record in re.split(r"ApplicationExitInfo #\d+:", info)[1:]:
        if re.search(r"\bpid="+re.escape(pid)+r"\b", record):
            assert "process="+target+" " in record
            assert "reason=8 (PERMISSION CHANGE)" in record, "unexpected exit reason"
            return
    raise AssertionError("missing process exit evidence")


class Fixture(socketserver.ThreadingTCPServer):
    daemon_threads = True
    invalid = False
    task = ""
    cut = 0
    self_kill = False

    def brief_outage(self):
        if self.avd or self.mode != "radio-usb":
            raise RuntimeError("Explicit USB radio test required")
        def state():
            return self.device("shell", "settings get global airplane_mode_on; "
                               "settings get global wifi_on; settings get global mobile_data")
        before = state()
        if before.splitlines()[0] != "0":
            raise RuntimeError("Airplane mode already on")
        try:
            # Restore locally even when the host stops reading the test stream.
            status = self.device("shell", "trap 'cmd connectivity airplane-mode disable' EXIT HUP TERM; "
                                 "cmd connectivity airplane-mode enable && sleep 2 && "
                                 "cmd connectivity airplane-mode && "
                                 "dumpsys connectivity | grep 'Active default network'; sleep 3", timeout=15)
            print("radio state", status, flush=True)
            assert "enabled" in status.splitlines()
            assert "Active default network: none" in status
        finally:
            if state().splitlines()[0] != "0":
                self.device("shell", "cmd connectivity airplane-mode disable")
            for _ in range(12):
                if state() == before and re.search(r"Active default network: \d+", self.device(
                        "shell", "dumpsys connectivity | grep 'Active default network' || true")):
                    print("radio restored", flush=True)
                    break
                time.sleep(.5)
            else:
                raise RuntimeError("Check network restoration")

    def options(self):
        opts = {"cert": self.cert, "port": str(self.server_address[1]),
                "route": "avd" if self.avd else "usb"}
        if self.task:
            opts["task"] = self.task
        return [part for name, value in opts.items() for part in ("-e", name, value)]

    def reclaim(self, task, size, pid):
        assert re.fullmatch("[a-zA-Z0-9_-]+", task) and pid.isdigit()
        self.task = task
        self.cut = int(size)
        self.pid = pid
        assert self.device("shell", "pidof", self.target) == pid
        if self.avd:
            self.device("shell", "pm", "revoke", self.target, PERM)
        else:
            self.device("shell", "am", "kill", self.target)


def check(mode, key, phase, device, target, avd, root):
    if (mode == "radio" and not avd) or (mode == "radio-usb" and avd):
        raise RuntimeError("Wrong radio target")
    with tempfile.TemporaryDirectory(dir=root/".tmp") as tmp, Fixture(("127.0.0.1", 0), Origin) as server:
        cert, private = Path(tmp)/"cert.pem", Path(tmp)/"key.pem"
        config = Path(tmp)/"openssl.cnf"
        config.write_text("[req]\ndistinguished_name=dn\n[dn]\n", encoding="ascii")
        subprocess.run(["openssl", "req", "-config", config, "-x509", "-newkey", "ec", "-pkeyopt",
                        "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1", "-subj", "/CN=fixture",
                        "-addext", "subjectAltName=IP:192.0.2.1", "-keyout", private, "-out", cert],
                       check=True, timeout=10, capture_output=True)
        server.cert = base64.b64encode(ssl.PEM_cert_to_DER_cert(cert.read_text())).decode()
        server.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.tls.load_cert_chain(cert, private)
        server.device, server.target, server.avd = device, target, avd
        server.mode, server.key, server.offsets = mode, key, []
        port = "tcp:" + str(server.server_address[1])
        if mode == "active" and avd:
            assert PERM+": granted=true" in device("shell","dumpsys","package",target)
        if not avd:
            device("reverse", "--no-rebind", port, port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            phase(mode, key, wire=server)
            if mode == "active":
                assert server.pid not in device("shell", "pidof "+target+" || true").split()
                if not avd:
                    print("probe self-termination", server.self_kill, flush=True)
                if avd:
                    info = device("shell","dumpsys","activity","exit-info",target)
                    permission_exit(info, server.pid, target)
                    print("system exit: permission change", flush=True)
                    device("shell","pm","grant",target,PERM)
                phase("wireResume", key, wire=server)
            assert not server.invalid and len(server.offsets) == 2 and server.offsets[0] == 0
            assert 0 < server.offsets[1] < SIZE
            if mode == "wire":
                assert server.cut == server.offsets[1] == 3 << 20
            print("PASS", mode, server.offsets, flush=True)
        finally:
            server.shutdown()
            thread.join(3)
            if not avd:
                device("reverse", "--remove", port)
            elif mode == "active":
                device("shell","pm","grant",target,PERM)
