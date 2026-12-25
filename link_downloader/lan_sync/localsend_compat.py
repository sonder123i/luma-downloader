"""Zero-dependency LocalSend v2 compatible sender (L09).

Independently implemented from the public LocalSend v2 REST protocol specification.
Allows Luma Desktop to send downloaded files directly to the official LocalSend app
on phones/tablets/PCs without requiring the Luma Android app.

Security invariants:
- Strictly RFC 1918 private LAN + loopback only (never public IPs or DNS SSRF).
- HTTPS by default; never silently downgrades to plaintext HTTP.
- Verifies peer TLS certificate SHA-256 fingerprint before sending any payload when known.
- Bounded response sizes, strict timeouts, and streaming uploads with cancellation.
"""

from __future__ import annotations

import http.client
import json
import mimetypes
import socket
import ssl
import struct
import threading
import time
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

from .protocol import is_lan_ip
from .tls import is_valid_tls_pin, verify_peer_fingerprint

LOCALSEND_MULTICAST_GROUP = "224.0.0.167"
LOCALSEND_DEFAULT_PORT = 53317
LOCALSEND_PROTOCOL_VERSION = "2.0"
MAX_RESPONSE_BYTES = 256 * 1024
UPLOAD_CHUNK_BYTES = 64 * 1024


def build_localsend_info(
    *,
    alias: str = "Luma Desktop",
    fingerprint: str = "",
    port: int = LOCALSEND_DEFAULT_PORT,
    protocol: str = "https",
    device_model: str = "Windows",
    device_type: str = "desktop",
) -> dict:
    return {
        "alias": str(alias or "Luma Desktop").strip()[:64],
        "version": LOCALSEND_PROTOCOL_VERSION,
        "deviceModel": str(device_model or "Windows").strip()[:64],
        "deviceType": str(device_type or "desktop").strip()[:32],
        "fingerprint": str(fingerprint or "").strip().lower(),
        "port": int(port),
        "protocol": "http" if protocol == "http" else "https",
        "download": False,
    }


def parse_localsend_peer(raw: bytes, source_ip: str, *, self_fp: str = "") -> dict | None:
    """Parse a LocalSend v2 UDP announcement or /register JSON body."""
    if not raw or len(raw) > 4096 or not is_lan_ip(source_ip):
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    fp = str(data.get("fingerprint") or "").strip().lower()
    if not fp:
        return None
    if self_fp and fp == self_fp.strip().lower():
        return None
    port = data.get("port", LOCALSEND_DEFAULT_PORT)
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        return None
    proto = str(data.get("protocol") or "https").strip().lower()
    if proto not in ("http", "https"):
        proto = "https"
    return {
        "ip": source_ip.strip(),
        "port": port,
        "alias": str(data.get("alias") or "LocalSend Device").strip()[:64],
        "deviceModel": str(data.get("deviceModel") or "").strip()[:64],
        "deviceType": str(data.get("deviceType") or "mobile").strip()[:32],
        "protocol": proto,
        "fingerprint": fp,
        "source": "localsend_multicast",
    }


def discover_localsend_peers(
    *,
    bind_host: str = "127.0.0.1",
    timeout: float = 1.5,
    multicast_group: str = LOCALSEND_MULTICAST_GROUP,
    port: int = LOCALSEND_DEFAULT_PORT,
    alias: str = "Luma Desktop",
) -> list[dict]:
    """Send a single LocalSend v2 multicast announcement and collect replies."""
    if not is_lan_ip(bind_host):
        raise ValueError("LocalSend 发现仅允许绑定 RFC 1918 内网或回环地址。")
    self_fp = uuid.uuid4().hex + uuid.uuid4().hex
    announce = build_localsend_info(alias=alias, fingerprint=self_fp, port=port, protocol="https")
    announce["announce"] = True
    payload = json.dumps(announce, ensure_ascii=False).encode("utf-8")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    joined = False
    peers: dict[str, dict] = {}
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.25)
        try:
            sock.bind(("", int(port)))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(bind_host))
            mreq = struct.pack("4s4s", socket.inet_aton(multicast_group), socket.inet_aton(bind_host))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            joined = True
        except OSError:
            # Port 53317 may already be held by an installed desktop LocalSend app; fall back to ephemeral port.
            sock.bind((bind_host, 0))
        sock.sendto(payload, (multicast_group, int(port)))
        deadline = time.monotonic() + max(0.2, float(timeout))
        while time.monotonic() < deadline:
            try:
                raw, addr = sock.recvfrom(4097)
            except socket.timeout:
                continue
            except OSError:
                break
            peer = parse_localsend_peer(raw, addr[0], self_fp=self_fp)
            if peer is not None:
                peers[peer["fingerprint"]] = peer
    finally:
        if joined:
            try:
                mreq = struct.pack("4s4s", socket.inet_aton(multicast_group), socket.inet_aton(bind_host))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP, mreq)
            except OSError:
                pass
        try:
            sock.close()
        except OSError:
            pass
    return list(peers.values())


class LocalSendError(RuntimeError):
    """Structured error from LocalSend v2 sender operations."""

    def __init__(self, code: str, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection verifying a LocalSend peer's self-signed SHA-256 fingerprint."""

    def __init__(self, host: str, port: int, *, expected_fp: str = "", timeout: float = 15.0) -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        super().__init__(host, port, timeout=timeout, context=ctx)
        self._expected_fp = (expected_fp or "").strip().lower()
        self.peer_fingerprint: str = ""

    def connect(self) -> None:
        super().connect()
        if not isinstance(self.sock, ssl.SSLSocket):
            raise ssl.SSLError("TLS socket missing")
        der = self.sock.getpeercert(binary_form=True)
        if not der:
            self.close()
            raise ssl.SSLError("peer did not present a TLS certificate")
        import hashlib
        actual_fp = hashlib.sha256(der).hexdigest().lower()
        self.peer_fingerprint = actual_fp
        if self._expected_fp and is_valid_tls_pin(self._expected_fp):
            if not verify_peer_fingerprint(self.sock, self._expected_fp):
                self.close()
                raise ssl.SSLError("LocalSend peer TLS fingerprint mismatch")


class LocalSendClient:
    """Minimal LocalSend v2 REST sender client (register / prepare-upload / upload / cancel)."""

    def __init__(
        self,
        host: str,
        port: int = LOCALSEND_DEFAULT_PORT,
        *,
        alias: str = "Luma Desktop",
        use_https: bool = True,
        allow_insecure_http: bool = False,
        expected_fingerprint: str = "",
        timeout: float = 15.0,
    ) -> None:
        if not is_lan_ip(host):
            raise ValueError("LocalSend 目标地址必须是 RFC 1918 内网或回环 IP。")
        if not use_https and not allow_insecure_http:
            raise ValueError("默认禁止明文 HTTP；如需连接未加密旧设备请显式确认。")
        if not (1 <= int(port) <= 65535):
            raise ValueError("端口号无效。")
        self.host = host.strip()
        self.port = int(port)
        self.alias = str(alias or "Luma Desktop").strip()[:64]
        self.use_https = bool(use_https)
        self.expected_fingerprint = (expected_fingerprint or "").strip().lower()
        self.timeout = float(timeout)
        self._self_fp = uuid.uuid4().hex + uuid.uuid4().hex
        self.last_peer_fingerprint: str = ""

    def _open_conn(self) -> http.client.HTTPConnection:
        if self.use_https:
            return _PinnedHTTPSConnection(
                self.host,
                self.port,
                expected_fp=self.expected_fingerprint,
                timeout=self.timeout,
            )
        return http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)

    def _read_json(self, resp: http.client.HTTPResponse) -> dict:
        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise LocalSendError("response_too_large", "对方响应过大。")
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise LocalSendError("invalid_json", "对方响应格式无效。") from exc
        return obj if isinstance(obj, dict) else {}

    def register(self) -> dict:
        """Exchange device info via POST /api/localsend/v2/register."""
        body = json.dumps(
            build_localsend_info(
                alias=self.alias,
                fingerprint=self._self_fp,
                port=self.port,
                protocol="https" if self.use_https else "http",
            ),
            ensure_ascii=False,
        ).encode("utf-8")
        conn = self._open_conn()
        try:
            conn.request(
                "POST",
                "/api/localsend/v2/register",
                body=body,
                headers={"Content-Type": "application/json; charset=utf-8", "Connection": "close"},
            )
            resp = conn.getresponse()
            if isinstance(conn, _PinnedHTTPSConnection):
                self.last_peer_fingerprint = conn.peer_fingerprint
            data = self._read_json(resp)
            if resp.status != 200:
                raise LocalSendError("register_failed", f"设备注册失败（HTTP {resp.status}）。", resp.status)
            return data
        finally:
            conn.close()

    def prepare_upload(self, file_paths: list[str | Path], *, pin: str = "") -> dict:
        """Request receiver confirmation via POST /api/localsend/v2/prepare-upload."""
        if not file_paths:
            raise ValueError("待发送文件列表为空。")
        files_meta: dict[str, dict] = {}
        id_to_path: dict[str, Path] = {}
        for idx, raw_path in enumerate(file_paths, start=1):
            p = Path(raw_path)
            if not p.is_file():
                raise FileNotFoundError(f"文件不存在：{p.name}")
            fid = f"f{idx}_{uuid.uuid4().hex[:8]}"
            mime, _ = mimetypes.guess_type(p.name)
            files_meta[fid] = {
                "id": fid,
                "fileName": p.name,
                "size": int(p.stat().st_size),
                "fileType": mime or "application/octet-stream",
            }
            id_to_path[fid] = p

        payload = {
            "info": build_localsend_info(
                alias=self.alias,
                fingerprint=self._self_fp,
                port=self.port,
                protocol="https" if self.use_https else "http",
            ),
            "files": files_meta,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        path = "/api/localsend/v2/prepare-upload"
        if pin:
            path = f"{path}?{urlencode({'pin': pin.strip()})}"

        conn = self._open_conn()
        try:
            conn.request(
                "POST",
                path,
                body=body,
                headers={"Content-Type": "application/json; charset=utf-8", "Connection": "close"},
            )
            resp = conn.getresponse()
            if isinstance(conn, _PinnedHTTPSConnection):
                self.last_peer_fingerprint = conn.peer_fingerprint
            if resp.status == 204:
                return {"sessionId": "", "files": {}, "paths": id_to_path, "noFilesNeeded": True}
            if resp.status == 401:
                raise LocalSendError("pin_required", "对方启用了 PIN 验证，请输入 PIN 后重试。", 401)
            if resp.status == 403:
                raise LocalSendError("rejected", "对方拒绝了本次接收请求。", 403)
            if resp.status == 409:
                raise LocalSendError("busy", "对方正在接收其他任务，请稍后再试。", 409)
            if resp.status == 429:
                raise LocalSendError("rate_limited", "请求过于频繁，请稍后再试。", 429)
            if resp.status != 200:
                raise LocalSendError("prepare_failed", f"准备发送失败（HTTP {resp.status}）。", resp.status)
            data = self._read_json(resp)
            session_id = str(data.get("sessionId") or "")
            tokens = data.get("files") if isinstance(data.get("files"), dict) else {}
            if not session_id or not tokens:
                raise LocalSendError("invalid_session", "对方未返回有效传输会话。")
            return {"sessionId": session_id, "files": tokens, "paths": id_to_path, "noFilesNeeded": False}
        finally:
            conn.close()

    def upload_file(
        self,
        session_id: str,
        file_id: str,
        token: str,
        file_path: str | Path,
        *,
        on_progress: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        """Stream a single accepted file to POST /api/localsend/v2/upload."""
        p = Path(file_path)
        total = int(p.stat().st_size)
        query = urlencode({"sessionId": session_id, "fileId": file_id, "token": token})
        path = f"/api/localsend/v2/upload?{query}"

        conn = self._open_conn()
        try:
            conn.putrequest("POST", path)
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Content-Length", str(total))
            conn.putheader("Connection", "close")
            conn.endheaders()
            sent = 0
            with p.open("rb") as fh:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise LocalSendError("cancelled", "用户已取消发送。")
                    chunk = fh.read(UPLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    conn.send(chunk)
                    sent += len(chunk)
                    if on_progress is not None:
                        on_progress(sent, total)
            resp = conn.getresponse()
            if isinstance(conn, _PinnedHTTPSConnection):
                self.last_peer_fingerprint = conn.peer_fingerprint
            resp.read(4096)
            if resp.status != 200:
                raise LocalSendError("upload_failed", f"上传失败（HTTP {resp.status}）。", resp.status)
        finally:
            conn.close()

    def cancel(self, session_id: str) -> None:
        """Best-effort cancellation via POST /api/localsend/v2/cancel."""
        if not session_id:
            return
        query = urlencode({"sessionId": session_id})
        conn = self._open_conn()
        try:
            conn.request("POST", f"/api/localsend/v2/cancel?{query}", headers={"Connection": "close"})
            resp = conn.getresponse()
            resp.read(1024)
        except (OSError, ssl.SSLError, http.client.HTTPException):
            pass
        finally:
            conn.close()
