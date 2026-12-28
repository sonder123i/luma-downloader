"""Loopback/RFC-1918-only HTTP server for zero-cloud LAN collaboration (v0.5 L01–L04)."""

from __future__ import annotations

import json
import re
import ssl
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from .pairing import PairingManager, ReplayGuard
from .protocol import (
    MAX_CONFIG_BYTES,
    MAX_HANDOFF_BYTES,
    MAX_RESOLVE_BYTES,
    RESOLVE_ERROR_CODES,
    ResolveError,
    is_lan_ip,
    sanitize_resolve_result,
    scrub_config_bundle,
    sha256_hex,
    transfer_meta_digest,
    validate_handoff_payload,
    validate_resolve_payload,
    verify_signature,
)
from .tls import cleanup_temp_dir, create_server_ssl_context, generate_self_signed_cert
from .transfer import DEFAULT_MAX_CHUNK_BYTES, TransferManager

_TRANSFER_PATH_RE = re.compile(r"^/v1/transfer/([A-Za-z0-9_-]{8,64})$")
_HANDOFF_PATH_RE = re.compile(r"^/v1/handoff/(ho_[A-Za-z0-9]{6,32})$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


class LanSyncServer:
    """Thread-safe local LAN HTTP server (disabled by default; never binds 0.0.0.0 or public IPs)."""

    def __init__(self, *, bind_host: str = "127.0.0.1", port: int = 0,
                 receive_dir: str | Path,
                 pairing: PairingManager | None = None,
                 replay_guard: ReplayGuard | None = None,
                 transfers: TransferManager | None = None,
                 on_event: Callable[[str, dict], None] | None = None,
                 resolver_fn: Callable[[str], dict] | None = None,
                 allow_legacy_pair: bool = False,
                 use_tls: bool = False,
                 clock=time.time) -> None:
        if not is_lan_ip(bind_host):
            raise ValueError("局域网服务仅允许绑定回环或 RFC 1918 内网地址。")
        self.bind_host = bind_host.strip()
        self.requested_port = int(port)
        self.pairing = pairing if pairing is not None else PairingManager(clock=clock)
        self.replay_guard = replay_guard if replay_guard is not None else ReplayGuard(clock=clock)
        self.transfers = transfers if transfers is not None else TransferManager(receive_dir, clock=clock)
        self._on_event = on_event
        self._resolver_fn = resolver_fn
        self._resolve_sem = threading.BoundedSemaphore(2)
        self._stop_event = threading.Event()
        self._allow_legacy_pair = bool(allow_legacy_pair)
        self.use_tls = bool(use_tls)
        self.tls_fingerprint: str = ""
        self._tls_temp_dir: Path | None = None
        self._clock = clock
        self._lock = threading.Lock()
        self._handoff_inbox: list[dict] = []
        self._config_inbox: list[dict] = []
        self._conn_sem = threading.BoundedSemaphore(16)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.actual_port: int = 0

    def start(self) -> int:
        if self._httpd is not None:
            return self.actual_port
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 10.0

            def log_message(self, format, *args):  # noqa: A002 - suppress raw URL/header logs
                return

            def handle(self):
                if not owner._conn_sem.acquire(blocking=False):
                    try:
                        self.send_response(503)
                        self.send_header("Content-Length", "0")
                        self.send_header("Connection", "close")
                        self.end_headers()
                    except OSError:
                        pass
                    return
                try:
                    if isinstance(self.connection, ssl.SSLSocket):
                        self.connection.settimeout(self.timeout)
                        self.connection.do_handshake()
                    super().handle()
                except (ssl.SSLError, OSError):
                    return
                finally:
                    owner._conn_sem.release()

            def _send_json(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def _read_body(self, max_bytes: int) -> tuple[bytes | None, int]:
                te = (self.headers.get("Transfer-Encoding") or "").lower()
                if "chunked" in te:
                    return None, 411
                cl = self.headers.get("Content-Length")
                if cl is None:
                    return b"", 200
                try:
                    n = int(cl)
                except ValueError:
                    return None, 400
                if n < 0:
                    return None, 400
                if n > max_bytes:
                    return None, 413
                data = self.rfile.read(n) if n > 0 else b""
                if len(data) != n:
                    return None, 400
                return data, 200

            def _preauth_check(self) -> tuple[object | None, str]:
                peer_id = (self.headers.get("X-Luma-Device") or "").strip()
                dev = owner.pairing.get_device(peer_id)
                if dev is None:
                    return None, "unpaired_device"
                ts = (self.headers.get("X-Luma-Ts") or "").strip()
                nonce = (self.headers.get("X-Luma-Nonce") or "").strip()
                ok_fresh, reason = owner.replay_guard.validate_freshness(ts, nonce)
                if not ok_fresh:
                    return None, reason
                return dev, "ok"

            def _authenticate(self, method: str, path: str, body: bytes, *,
                              meta_digest: str = "", prechecked_dev=None) -> tuple[bool, str, str]:
                peer_id = (self.headers.get("X-Luma-Device") or "").strip()
                ts = (self.headers.get("X-Luma-Ts") or "").strip()
                nonce = (self.headers.get("X-Luma-Nonce") or "").strip()
                sig = (self.headers.get("X-Luma-Sign") or "").strip()
                dev = prechecked_dev if prechecked_dev is not None else owner.pairing.get_device(peer_id)
                if dev is None:
                    return False, "unpaired_device", ""
                ok_fresh, reason = owner.replay_guard.validate_freshness(ts, nonce)
                if not ok_fresh:
                    return False, reason, ""
                body_sha = sha256_hex(body)
                if not verify_signature(dev.session_key_hex, method, path, ts, nonce, body_sha, sig,
                                        device_id=peer_id, meta_digest=meta_digest):
                    return False, "bad_signature", ""
                # Record nonce ONLY AFTER signature verification passes (blocks nonce-eviction DoS).
                ok_replay, reason = owner.replay_guard.check_and_record(peer_id, ts, nonce)
                if not ok_replay:
                    return False, reason, ""
                owner.pairing.touch_device(peer_id)
                return True, "ok", peer_id

            def do_GET(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/v1/health":
                    self._send_json(200, {
                        "protocolVersion": 2,
                        "deviceId": owner.pairing.device_id,
                        "deviceName": owner.pairing.device_name,
                        "tls": bool(owner.tls_fingerprint),
                        "capabilities": ["pair_x25519", "handoff", "transfer", "config", "discover", "resolve"] + (["tls_pin"] if owner.tls_fingerprint else []),
                    })
                    return
                if path == "/v1/discover":
                    self._send_json(200, {
                        "proto": "luma-lan-v2",
                        "deviceId": owner.pairing.device_id,
                        "alias": owner.pairing.device_name,
                        "deviceType": "desktop",
                        "port": owner.actual_port,
                        "tls": bool(owner.tls_fingerprint),
                        "fp": owner.tls_fingerprint,
                        "announce": False,
                    })
                    return
                m = _TRANSFER_PATH_RE.fullmatch(path)
                if m:
                    ok, reason, peer_id = self._authenticate("GET", path, b"")
                    if not ok:
                        self._send_json(401, {"ok": False, "error": reason})
                        return
                    st = owner.transfers.status(m.group(1), peer_id=peer_id)
                    if st is None:
                        self._send_json(404, {"ok": False, "error": "not_found"})
                        return
                    self._send_json(200, {"ok": True, "transfer": st})
                    return
                hm = _HANDOFF_PATH_RE.fullmatch(path)
                if hm:
                    ok, reason, peer_id = self._authenticate("GET", path, b"")
                    if not ok:
                        self._send_json(401, {"ok": False, "error": reason})
                        return
                    st = owner.get_handoff_status(hm.group(1), peer_id=peer_id)
                    if st is None:
                        self._send_json(404, {"ok": False, "error": "not_found"})
                        return
                    self._send_json(200, {"ok": True, "handoff": st})
                    return
                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_POST(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/v1/pair/init":
                    body, err_code = self._read_body(4096)
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                        return
                    try:
                        data = json.loads(body.decode("utf-8")) if body else {}
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    if not isinstance(data, dict):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    ok, res = owner.pairing.init_ecdh_pair(
                        data.get("deviceId", ""), data.get("deviceName", ""),
                        data.get("clientPub", ""), data.get("clientNonce", ""),
                    )
                    if not ok:
                        code = 429 if res == "too_many_pending_pairs" else 403
                        self._send_json(code, {"ok": False, "error": res})
                        return
                    self._send_json(200, {"ok": True, **res})
                    return

                if path == "/v1/pair/confirm":
                    body, err_code = self._read_body(4096)
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                        return
                    try:
                        data = json.loads(body.decode("utf-8")) if body else {}
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    if not isinstance(data, dict):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    ok, res = owner.pairing.confirm_ecdh_pair(
                        data.get("pairId", ""), data.get("clientProof", ""),
                    )
                    if not ok:
                        code = 429 if res == "code_locked" else 403
                        self._send_json(code, {"ok": False, "error": res})
                        return
                    owner._emit("paired", {"deviceId": res["peerId"]})
                    self._send_json(200, {"ok": True, **res})
                    return

                if path == "/v1/pair":
                    if not owner._allow_legacy_pair:
                        self._send_json(410, {"ok": False, "error": "use_x25519_pair"})
                        return
                    body, err_code = self._read_body(4096)
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                        return
                    try:
                        data = json.loads(body.decode("utf-8")) if body else {}
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    if not isinstance(data, dict):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    ok, res = owner.pairing.exchange_pair(
                        data.get("code", ""), data.get("deviceId", ""), data.get("deviceName", "")
                    )
                    if not ok:
                        code = 429 if res == "code_locked" else 403
                        self._send_json(code, {"ok": False, "error": res})
                        return
                    owner._emit("paired", {"deviceId": res["peerId"]})
                    self._send_json(200, {"ok": True, **res})
                    return

                if path == "/v1/handoff":
                    dev, pre_err = self._preauth_check()
                    if dev is None:
                        self._send_json(401, {"ok": False, "error": pre_err})
                        return
                    body, err_code = self._read_body(MAX_HANDOFF_BYTES)
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                        return
                    ok, reason, peer_id = self._authenticate("POST", path, body, prechecked_dev=dev)
                    if not ok:
                        self._send_json(401, {"ok": False, "error": reason})
                        return
                    try:
                        data = json.loads(body.decode("utf-8")) if body else {}
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    valid, clean = validate_handoff_payload(data)
                    if not valid:
                        self._send_json(400, {"ok": False, "error": clean})
                        return
                    raw_req_id = (self.headers.get("X-Luma-Request-Id") or str(data.get("requestId") or "")).strip()
                    req_id = raw_req_id if _REQUEST_ID_RE.fullmatch(raw_req_id) else ""
                    if req_id:
                        with owner._lock:
                            for existing in owner._handoff_inbox:
                                if existing.get("peerId") == peer_id and existing.get("requestId") == req_id:
                                    self._send_json(200, {
                                        "ok": True, "status": existing["status"],
                                        "id": existing["id"], "duplicate": True,
                                    })
                                    return
                    entry = {
                        "id": "ho_" + uuid.uuid4().hex[:12],
                        "peerId": peer_id,
                        "receivedAt": float(owner._clock()),
                        "status": "pending",
                        **({"requestId": req_id} if req_id else {}),
                        **clean,
                    }
                    with owner._lock:
                        if req_id:
                            for existing in owner._handoff_inbox:
                                if existing.get("peerId") == peer_id and existing.get("requestId") == req_id:
                                    self._send_json(200, {
                                        "ok": True, "status": existing["status"],
                                        "id": existing["id"], "duplicate": True,
                                    })
                                    return
                        owner._handoff_inbox.insert(0, entry)
                        owner._handoff_inbox = owner._handoff_inbox[:100]
                    owner._emit("handoff", {"id": entry["id"], "count": len(clean["links"])})
                    # Never auto-download: strictly queued for explicit user preview/confirm.
                    self._send_json(202, {"ok": True, "status": "pending", "id": entry["id"]})
                    return

                if path == "/v1/resolve":
                    dev, pre_err = self._preauth_check()
                    if dev is None:
                        self._send_json(401, {"ok": False, "error": pre_err})
                        return
                    body, err_code = self._read_body(MAX_RESOLVE_BYTES)
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                        return
                    ok, reason, _peer_id = self._authenticate("POST", path, body, prechecked_dev=dev)
                    if not ok:
                        self._send_json(401, {"ok": False, "error": reason})
                        return
                    try:
                        data = json.loads(body.decode("utf-8")) if body else {}
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    valid, clean = validate_resolve_payload(data)
                    if not valid:
                        self._send_json(400, {"ok": False, "error": clean})
                        return
                    resolver = owner._resolver_fn
                    if resolver is None:
                        self._send_json(503, {"ok": False, "error": "resolver_unavailable"})
                        return
                    if not owner._resolve_sem.acquire(blocking=False):
                        self._send_json(503, {"ok": False, "error": "resolver_unavailable"})
                        return
                    result: object = None
                    error_code = ""
                    try:
                        if owner._stop_event.is_set():
                            raise ResolveError("resolver_unavailable")
                        # Prefer passing the server stop event so resolvers with tree-kill cleanup can
                        # abort immediately when the server shuts down; fall back to 1-arg callables.
                        try:
                            import inspect as _inspect
                            accepts_cancel = any(p.kind in (_inspect.Parameter.POSITIONAL_OR_KEYWORD, _inspect.Parameter.VAR_POSITIONAL)
                                                 for p in list(_inspect.signature(resolver).parameters.values())[1:])
                        except (TypeError, ValueError):
                            accepts_cancel = False
                        if accepts_cancel:
                            result = resolver(clean["url"], owner._stop_event)
                        else:
                            result = resolver(clean["url"])
                    except ResolveError as exc:
                        error_code = exc.code
                    except Exception:
                        error_code = "resolve_failed"
                    finally:
                        owner._resolve_sem.release()
                    if not error_code and isinstance(result, dict) and result.get("ok") is False:
                        raw_err = result.get("error")
                        error_code = raw_err if raw_err in RESOLVE_ERROR_CODES else "resolve_failed"
                    if not error_code and not isinstance(result, dict):
                        error_code = "resolve_failed"
                    if error_code:
                        status = {
                            "invalid_url": 400,
                            "unsupported_site": 422,
                            "resolve_failed": 422,
                            "resolver_unavailable": 503,
                        }.get(error_code, 422)
                        self._send_json(status, {"ok": False, "error": error_code})
                        return
                    sanitized = sanitize_resolve_result(result)
                    self._send_json(200, {"ok": True, **sanitized})
                    return

                if path == "/v1/config":
                    dev, pre_err = self._preauth_check()
                    if dev is None:
                        self._send_json(401, {"ok": False, "error": pre_err})
                        return
                    body, err_code = self._read_body(MAX_CONFIG_BYTES)
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                        return
                    ok, reason, peer_id = self._authenticate("POST", path, body, prechecked_dev=dev)
                    if not ok:
                        self._send_json(401, {"ok": False, "error": reason})
                        return
                    try:
                        data = json.loads(body.decode("utf-8")) if body else {}
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    if not isinstance(data, dict):
                        self._send_json(400, {"ok": False, "error": "invalid_json"})
                        return
                    scrubbed = scrub_config_bundle(data)
                    entry = {
                        "id": "cfg_" + uuid.uuid4().hex[:12],
                        "peerId": peer_id,
                        "receivedAt": float(owner._clock()),
                        "status": "pending",
                        "bundle": scrubbed,
                    }
                    with owner._lock:
                        owner._config_inbox.insert(0, entry)
                        owner._config_inbox = owner._config_inbox[:50]
                    owner._emit("config", {"id": entry["id"]})
                    self._send_json(202, {"ok": True, "status": "pending", "id": entry["id"]})
                    return

                self._send_json(404, {"ok": False, "error": "not_found"})

            def do_PUT(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                m = _TRANSFER_PATH_RE.fullmatch(path)
                if not m:
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                dev, pre_err = self._preauth_check()
                if dev is None:
                    self._send_json(401, {"ok": False, "error": pre_err})
                    return
                body, err_code = self._read_body(DEFAULT_MAX_CHUNK_BYTES)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "invalid_body"})
                    return
                raw_offset = (self.headers.get("X-Offset") or "0").strip()
                raw_total = (self.headers.get("X-Total-Size") or "0").strip()
                raw_enc_name = (self.headers.get("X-Filename") or "lan_file.bin").strip()
                exp_sha = (self.headers.get("X-Sha256") or "").strip()
                meta_digest = transfer_meta_digest(raw_offset, raw_total, raw_enc_name, exp_sha)
                ok, reason, peer_id = self._authenticate("PUT", path, body,
                                                         meta_digest=meta_digest, prechecked_dev=dev)
                if not ok:
                    self._send_json(401, {"ok": False, "error": reason})
                    return
                try:
                    offset = int(raw_offset)
                    total_size = int(raw_total)
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "invalid_range_headers"})
                    return
                # Percent-decode UTF-8 filename header after signature verification.
                from urllib.parse import unquote
                raw_name = unquote(raw_enc_name)
                ok_put, res = owner.transfers.put_chunk(
                    transfer_id=m.group(1), peer_id=peer_id, filename=raw_name,
                    offset=offset, total_size=total_size, expected_sha256=exp_sha, data=body,
                )
                if not ok_put:
                    code = 409 if res == "offset_mismatch" else 400
                    self._send_json(code, {"ok": False, "error": res})
                    return
                owner._emit("transfer", {"transferId": m.group(1), "status": res["status"]})
                self._send_json(200, {"ok": True, "transfer": res})

            def do_DELETE(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                m = _TRANSFER_PATH_RE.fullmatch(path)
                if not m:
                    self._send_json(404, {"ok": False, "error": "not_found"})
                    return
                ok, reason, peer_id = self._authenticate("DELETE", path, b"")
                if not ok:
                    self._send_json(401, {"ok": False, "error": reason})
                    return
                ok_del, res = owner.transfers.cancel(m.group(1), peer_id=peer_id)
                if not ok_del:
                    self._send_json(400, {"ok": False, "error": res})
                    return
                owner._emit("transfer", {"transferId": m.group(1), "status": "cancelled"})
                self._send_json(200, {"ok": True, "status": res})

        httpd = ThreadingHTTPServer((self.bind_host, self.requested_port), _Handler)
        httpd.daemon_threads = True
        if self.use_tls:
            try:
                cert = generate_self_signed_cert(self.bind_host)
                ssl_ctx, tmp_dir = create_server_ssl_context(cert)
                httpd.socket = ssl_ctx.wrap_socket(
                    httpd.socket, server_side=True, do_handshake_on_connect=False,
                )
                self._tls_temp_dir = tmp_dir
                self.tls_fingerprint = cert.fingerprint_sha256
            except Exception:
                httpd.server_close()
                cleanup_temp_dir(self._tls_temp_dir)
                self._tls_temp_dir = None
                self.tls_fingerprint = ""
                raise
        self._stop_event.clear()
        self._httpd = httpd
        self.actual_port = int(httpd.server_address[1])
        t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True, name="luma-lan-sync")
        self._thread = t
        t.start()
        return self.actual_port

    def stop(self) -> None:
        self._stop_event.set()
        httpd, thread = self._httpd, self._thread
        tls_dir = self._tls_temp_dir
        self._httpd = None
        self._thread = None
        self._tls_temp_dir = None
        self.tls_fingerprint = ""
        self.actual_port = 0
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None:
            thread.join(timeout=2.0)
        cleanup_temp_dir(tls_dir)

    def _emit(self, kind: str, payload: dict) -> None:
        cb = self._on_event
        if cb is not None:
            try:
                cb(kind, payload)
            except Exception:
                pass

    def list_handoff_inbox(self) -> list[dict]:
        with self._lock:
            return [dict(x) for x in self._handoff_inbox]

    def get_handoff_status(self, entry_id: str, *, peer_id: str) -> dict | None:
        with self._lock:
            for item in self._handoff_inbox:
                if item["id"] == entry_id and item.get("peerId") == peer_id:
                    return {
                        "id": item["id"],
                        "status": item["status"],
                        "receivedAt": item["receivedAt"],
                        "linkCount": len(item.get("links") or ()),
                    }
        return None

    def resolve_handoff(self, entry_id: str, status: str) -> dict | None:
        if status not in ("accepted", "dismissed"):
            return None
        with self._lock:
            for item in self._handoff_inbox:
                if item["id"] == entry_id and item["status"] == "pending":
                    item["status"] = status
                    return dict(item)
        return None

    def list_config_inbox(self) -> list[dict]:
        with self._lock:
            return [dict(x) for x in self._config_inbox]

    def resolve_config(self, entry_id: str, status: str) -> dict | None:
        if status not in ("accepted", "dismissed"):
            return None
        with self._lock:
            for item in self._config_inbox:
                if item["id"] == entry_id and item["status"] == "pending":
                    item["status"] = status
                    return dict(item)
        return None
