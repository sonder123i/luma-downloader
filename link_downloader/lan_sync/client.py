"""Minimal LAN-only HTTP client for zero-cloud collaboration (v0.5 L01–L04)."""

from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import socket
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from .crypto import compute_pair_proof, derive_pair_keys, generate_keypair, is_all_zero, x25519
from .protocol import (
    compute_signature,
    is_lan_ip,
    sanitize_filename,
    scrub_config_bundle,
    sha256_hex,
    transfer_meta_digest,
    validate_handoff_payload,
    validate_resolve_payload,
)
from .tls import build_pinned_client_ssl_context, is_valid_tls_pin, verify_peer_fingerprint


def _sha256_file(path: Path) -> tuple[int, str]:
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as f:
        while True:
            buf = f.read(65536)
            if not buf:
                break
            total += len(buf)
            h.update(buf)
    return total, h.hexdigest()


class _PinnedHTTPSConnection(http.client.HTTPConnection):
    """HTTP/1.1 over TLS that verifies the exact leaf cert SHA-256 BEFORE sending HTTP bytes."""

    def __init__(self, host: str, port: int, *, pin_sha256: str, timeout: float = 15.0) -> None:
        super().__init__(host, port, timeout=timeout)
        self._pin = pin_sha256
        self._ctx = build_pinned_client_ssl_context()

    def connect(self) -> None:
        raw_sock = socket.create_connection((self.host, self.port), self.timeout, self.source_address)
        try:
            tls_sock = self._ctx.wrap_socket(raw_sock, server_hostname=self.host)
        except Exception:
            raw_sock.close()
            raise
        try:
            verify_peer_fingerprint(tls_sock, self._pin)
        except Exception:
            tls_sock.close()
            raise
        self.sock = tls_sock


class LanSyncClient:
    """Strictly LAN/loopback client — refuses to connect to public internet IPs."""

    def __init__(self, host: str, port: int, *, device_id: str, device_name: str = "Luma Peer",
                 session_key_hex: str = "", tls_pin_sha256: str = "",
                 timeout: float = 15.0) -> None:
        if not is_lan_ip(host):
            raise ValueError("仅允许连接回环或 RFC 1918 内网地址。")
        pin = str(tls_pin_sha256 or "").strip().lower()
        if pin and not is_valid_tls_pin(pin):
            raise ValueError("TLS 证书指纹格式无效（须为 64 位十六进制 SHA-256）。")
        self.host = host.strip()
        self.port = int(port)
        self.device_id = device_id
        self.device_name = device_name
        self.session_key_hex = session_key_hex
        self.tls_pin_sha256 = pin
        self.timeout = float(timeout)

    def _open_conn(self, timeout: float | None = None) -> http.client.HTTPConnection:
        effective = self.timeout if timeout is None else timeout
        if self.tls_pin_sha256:
            return _PinnedHTTPSConnection(
                self.host, self.port, pin_sha256=self.tls_pin_sha256, timeout=effective,
            )
        return http.client.HTTPConnection(self.host, self.port, timeout=effective)

    def _request(self, method: str, path: str, *, body: bytes = b"",
                 headers: dict[str, str] | None = None, signed: bool = True,
                 meta_digest: str = "", timeout: float | None = None) -> tuple[int, dict]:
        req_headers = dict(headers or {})
        if signed:
            if not self.session_key_hex:
                raise PermissionError("尚未配对，缺少会话密钥。")
            ts = str(int(time.time()))
            nonce = secrets.token_hex(16)
            body_sha = sha256_hex(body)
            sig = compute_signature(
                self.session_key_hex, method, path, ts, nonce, body_sha,
                device_id=self.device_id, meta_digest=meta_digest,
            )
            req_headers.update({
                "X-Luma-Device": self.device_id,
                "X-Luma-Ts": ts,
                "X-Luma-Nonce": nonce,
                "X-Luma-Sign": sig,
            })
        req_headers["Content-Length"] = str(len(body))
        conn = self._open_conn(timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=req_headers)
            resp = conn.getresponse()
            raw = resp.read(256 * 1024 + 1)
            if len(raw) > 256 * 1024:
                return 502, {"ok": False, "error": "response_too_large"}
            try:
                parsed = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                parsed = {"ok": False, "error": "invalid_response"}
            return resp.status, parsed
        finally:
            conn.close()

    def probe(self) -> tuple[int, dict]:
        return self._request("GET", "/v1/health", signed=False)

    def pair(self, code: str) -> tuple[int, dict]:
        """Two-step key-confirmed X25519 pairing.

        Client submits clientProof FIRST; server verifies & locks out after 5 wrong
        attempts and only returns serverProof on success (eliminates single-request
        offline oracle brute-force). sessionKey and code NEVER cross the wire.
        """
        code_str = str(code or "").strip()
        c_priv, c_pub = generate_keypair()
        c_pub_hex = c_pub.hex()
        c_nonce_hex = secrets.token_hex(16)
        init_body = json.dumps({
            "deviceId": self.device_id,
            "deviceName": self.device_name,
            "clientPub": c_pub_hex,
            "clientNonce": c_nonce_hex,
        }, ensure_ascii=False).encode("utf-8")
        st1, d1 = self._request(
            "POST", "/v1/pair/init", body=init_body,
            headers={"Content-Type": "application/json; charset=utf-8"}, signed=False,
        )
        if st1 != 200 or not d1.get("ok"):
            return st1, d1
        try:
            s_pub_hex = str(d1["serverPub"]).strip().lower()
            s_nonce_hex = str(d1["serverNonce"]).strip().lower()
            s_dev_id = str(d1["serverDeviceId"]).strip()
            pair_id = str(d1["pairId"]).strip()
            shared = x25519(c_priv, bytes.fromhex(s_pub_hex))
            if is_all_zero(shared):
                return 403, {"ok": False, "error": "invalid_server_key"}
            session_key_hex, proof_key, transcript_hex = derive_pair_keys(
                shared=shared,
                client_id=self.device_id,
                server_id=s_dev_id,
                client_pub_hex=c_pub_hex,
                server_pub_hex=s_pub_hex,
                client_nonce_hex=c_nonce_hex,
                server_nonce_hex=s_nonce_hex,
            )
            client_proof = compute_pair_proof(proof_key, role="client", code=code_str, transcript_hex=transcript_hex)
            exp_server = compute_pair_proof(proof_key, role="server", code=code_str, transcript_hex=transcript_hex)
        except (KeyError, ValueError):
            return 403, {"ok": False, "error": "invalid_pair_response"}
        confirm_body = json.dumps({"pairId": pair_id, "clientProof": client_proof}, ensure_ascii=False).encode("utf-8")
        st2, d2 = self._request(
            "POST", "/v1/pair/confirm", body=confirm_body,
            headers={"Content-Type": "application/json; charset=utf-8"}, signed=False,
        )
        if st2 != 200 or not d2.get("ok"):
            return st2, d2
        import hmac as _hmac
        s_proof = str(d2.get("serverProof", "")).strip().lower()
        if not _hmac.compare_digest(exp_server, s_proof):
            return 403, {"ok": False, "error": "server_proof_mismatch"}
        self.session_key_hex = session_key_hex
        return st2, d2

    def send_handoff(self, links: list[str], *, mode: str = "auto", note: str = "") -> tuple[int, dict]:
        ok, clean = validate_handoff_payload({"links": links, "mode": mode, "note": note})
        if not ok:
            raise ValueError(f"任务接力参数无效：{clean}")
        body = json.dumps(clean, ensure_ascii=False).encode("utf-8")
        return self._request(
            "POST", "/v1/handoff", body=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )

    def resolve_url(self, url: str) -> tuple[int, dict]:
        ok, clean = validate_resolve_payload({"url": url})
        if not ok:
            raise ValueError(f"解析链接参数无效：{clean}")
        body = json.dumps(clean, ensure_ascii=False).encode("utf-8")
        return self._request(
            "POST", "/v1/resolve", body=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=70.0,  # server allows up to 60s for resolution + transport margin
        )

    def send_config_bundle(self, bundle: dict) -> tuple[int, dict]:
        scrubbed = scrub_config_bundle(bundle)
        body = json.dumps(scrubbed, ensure_ascii=False).encode("utf-8")
        return self._request(
            "POST", "/v1/config", body=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )

    def transfer_status(self, transfer_id: str) -> tuple[int, dict]:
        return self._request("GET", f"/v1/transfer/{transfer_id}")

    def cancel_transfer(self, transfer_id: str) -> tuple[int, dict]:
        return self._request("DELETE", f"/v1/transfer/{transfer_id}")

    def upload_file(self, path: str | Path, *, transfer_id: str = "",
                    chunk_size: int = 256 * 1024, resume: bool = True,
                    cancel: Callable[[], bool] | None = None,
                    on_progress: Callable[[int, int], None] | None = None) -> dict:
        fp = Path(path)
        total_size, file_sha = _sha256_file(fp)
        tid = transfer_id or ("tr_" + secrets.token_hex(8))
        safe_name = sanitize_filename(fp.name)
        encoded_name = quote(safe_name, safe="")
        offset = 0
        if resume:
            st_code, st_data = self.transfer_status(tid)
            if st_code == 200 and st_data.get("ok"):
                tr = st_data["transfer"]
                if tr.get("status") == "completed":
                    return tr
                if tr.get("status") == "receiving":
                    offset = int(tr.get("receivedBytes", 0))
        with fp.open("rb") as f:
            f.seek(offset)
            while True:
                if cancel is not None and cancel():
                    self.cancel_transfer(tid)
                    raise RuntimeError("cancelled")
                chunk = f.read(max(1024, min(chunk_size, 2 * 1024 * 1024)))
                if not chunk and offset > 0:
                    break
                meta = transfer_meta_digest(str(offset), str(total_size), encoded_name, file_sha)
                code, res = self._request(
                    "PUT", f"/v1/transfer/{tid}", body=chunk,
                    headers={
                        "Content-Type": "application/octet-stream",
                        "X-Offset": str(offset),
                        "X-Total-Size": str(total_size),
                        "X-Filename": encoded_name,
                        "X-Sha256": file_sha,
                    },
                    meta_digest=meta,
                )
                if code != 200 or not res.get("ok"):
                    raise RuntimeError(f"upload_failed:{code}:{res.get('error', '')}")
                tr = res["transfer"]
                offset = int(tr["receivedBytes"])
                if on_progress is not None:
                    on_progress(offset, total_size)
                if total_size == 0 or offset >= total_size:
                    return tr
        raise RuntimeError("upload_incomplete")
