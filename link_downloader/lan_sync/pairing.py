"""One-time pairing codes, paired device registry, and nonce replay guard (v0.5 L01)."""

from __future__ import annotations

import hmac
import math
import re
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import urlencode

from .crypto import compute_pair_proof, derive_pair_keys, generate_keypair, is_all_zero, x25519
from .protocol import PROTOCOL_VERSION, is_lan_ip

_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_NONCE_RE = re.compile(r"^[0-9a-fA-F]{16,64}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32,64}$")
_MAX_PENDING_PAIRS = 16
_PENDING_PAIR_TTL = 45.0
_MAX_PAIRED_DEVICES = 32


@dataclass
class PairedDevice:
    device_id: str
    device_name: str
    session_key_hex: str
    paired_at: float
    last_seen_at: float

    def public_dict(self) -> dict:
        return {
            "deviceId": self.device_id,
            "deviceName": self.device_name,
            "pairedAt": self.paired_at,
            "lastSeenAt": self.last_seen_at,
        }


class ReplayGuard:
    """Bounded timestamp-skew + nonce deduplication guard against replay attacks."""

    def __init__(self, *, clock=time.time, max_skew_sec: float = 60.0, max_entries: int = 4096) -> None:
        self._clock = clock
        self._max_skew = float(max_skew_sec)
        self._max_entries = max(64, int(max_entries))
        self._lock = threading.Lock()
        self._seen: OrderedDict[str, float] = OrderedDict()

    def validate_freshness(self, timestamp_raw: str, nonce: str) -> tuple[bool, str]:
        """Validate nonce syntax and finite timestamp window WITHOUT consuming the nonce."""
        if not isinstance(nonce, str) or not _NONCE_RE.fullmatch(nonce.strip()):
            return False, "invalid_nonce"
        try:
            ts = float(timestamp_raw)
        except (TypeError, ValueError):
            return False, "invalid_timestamp"
        if not math.isfinite(ts):
            return False, "invalid_timestamp"
        now = float(self._clock())
        if abs(now - ts) > self._max_skew:
            return False, "timestamp_expired"
        return True, "ok"

    def check_and_record(self, device_id: str, timestamp_raw: str, nonce: str) -> tuple[bool, str]:
        """Atomically record a nonce ONLY AFTER caller has verified the request signature."""
        ok, reason = self.validate_freshness(timestamp_raw, nonce)
        if not ok:
            return False, reason
        now = float(self._clock())
        key = f"{device_id}:{nonce.strip().lower()}"
        with self._lock:
            cutoff = now - self._max_skew * 2
            while self._seen:
                first_k, first_ts = next(iter(self._seen.items()))
                if first_ts < cutoff:
                    self._seen.popitem(last=False)
                else:
                    break
            if key in self._seen:
                return False, "nonce_replayed"
            self._seen[key] = now
            while len(self._seen) > self._max_entries:
                self._seen.popitem(last=False)
        return True, "ok"


class PairingManager:
    """Manages one-time 6-digit pairing codes and revocable paired devices."""

    def __init__(self, *, device_id: str = "", device_name: str = "Luma Desktop",
                 code_ttl_sec: float = 120.0, max_attempts: int = 5,
                 clock=time.time) -> None:
        self._clock = clock
        self._code_ttl = float(code_ttl_sec)
        self._max_attempts = max(1, int(max_attempts))
        self._lock = threading.Lock()
        self.device_id = device_id if _DEVICE_ID_RE.fullmatch(device_id or "") else ("desk_" + secrets.token_hex(8))
        self.device_name = (device_name or "Luma Desktop").strip()[:64]
        self._active_code: str = ""
        self._code_expires_at: float = 0.0
        self._failed_attempts: int = 0
        self._devices: dict[str, PairedDevice] = {}
        self._pending_pairs: dict[str, dict] = {}

    def generate_code(self) -> dict:
        code = f"{secrets.randbelow(1_000_000):06d}"
        now = float(self._clock())
        with self._lock:
            self._active_code = code
            self._code_expires_at = now + self._code_ttl
            self._failed_attempts = 0
            self._pending_pairs.clear()
            expires = self._code_expires_at
        return {"code": code, "expiresAt": expires, "ttlSec": self._code_ttl}

    def current_code_info(self) -> dict:
        now = float(self._clock())
        with self._lock:
            active = bool(self._active_code) and now < self._code_expires_at
            rem = max(0.0, self._code_expires_at - now) if active else 0.0
            return {
                "code": self._active_code if active else "",
                "expiresInSec": round(rem, 1),
                "active": active,
            }

    def build_pairing_uri(self, host: str, port: int, *, tls_fp: str = "") -> str:
        """Build a QR-encodable pairing URI containing only temporary one-time code and optional TLS pin."""
        if not is_lan_ip(host):
            raise ValueError("仅允许局域网或回环地址生成配对二维码。")
        if not (1 <= int(port) <= 65535):
            raise ValueError("端口无效。")
        info = self.current_code_info()
        if not info["active"]:
            raise ValueError("当前没有有效的配对码，请先生成。")
        params = {
            "v": str(PROTOCOL_VERSION),
            "host": host.strip(),
            "port": str(int(port)),
            "code": info["code"],
            "id": self.device_id,
            "name": self.device_name,
        }
        fp = str(tls_fp or "").strip().lower()
        if fp:
            if not _HEX64_RE.fullmatch(fp):
                raise ValueError("TLS 证书指纹无效。")
            params["fp"] = fp
        qs = urlencode(params)
        return f"luma-lan://pair?{qs}"

    def init_ecdh_pair(self, peer_id: str, peer_name: str, client_pub_hex: str,
                       client_nonce_hex: str) -> tuple[bool, dict | str]:
        """Step 1 of key-confirmed X25519 pairing.

        Security: NEVER returns serverProof before the client proves knowledge of
        the 6-digit pairing code (prevents single-request offline oracle brute-force).
        Rejects new init requests when pending slots are full instead of evicting
        legitimate in-flight handshakes.
        """
        pid = str(peer_id or "").strip()
        if not _DEVICE_ID_RE.fullmatch(pid):
            return False, "invalid_device_id"
        if not _HEX64_RE.fullmatch(str(client_pub_hex or "").strip()):
            return False, "invalid_public_key"
        if not _HEX32_RE.fullmatch(str(client_nonce_hex or "").strip()):
            return False, "invalid_nonce"
        pname = re.sub(r"[\x00-\x1f]", "", str(peer_name or "Peer Device").strip())[:64] or "Peer Device"
        now = float(self._clock())
        with self._lock:
            if not self._active_code or now >= self._code_expires_at:
                self._active_code = ""
                return False, "code_expired"
            code = self._active_code
            # Prune expired pending handshakes; refuse instead of evicting live ones.
            self._pending_pairs = {k: v for k, v in self._pending_pairs.items() if v["expiresAt"] > now}
            if len(self._pending_pairs) >= _MAX_PENDING_PAIRS:
                return False, "too_many_pending_pairs"
        s_priv, s_pub = generate_keypair()
        c_pub_bytes = bytes.fromhex(client_pub_hex.strip().lower())
        try:
            shared = x25519(s_priv, c_pub_bytes)
            if is_all_zero(shared):
                return False, "invalid_public_key"
            s_pub_hex = s_pub.hex()
            s_nonce_hex = secrets.token_hex(16)
            session_key_hex, proof_key, transcript_hex = derive_pair_keys(
                shared=shared,
                client_id=pid,
                server_id=self.device_id,
                client_pub_hex=client_pub_hex.strip().lower(),
                server_pub_hex=s_pub_hex,
                client_nonce_hex=client_nonce_hex.strip().lower(),
                server_nonce_hex=s_nonce_hex,
            )
        except ValueError:
            return False, "invalid_public_key"
        server_proof = compute_pair_proof(proof_key, role="server", code=code, transcript_hex=transcript_hex)
        expected_client_proof = compute_pair_proof(proof_key, role="client", code=code, transcript_hex=transcript_hex)
        pair_id = "pr_" + secrets.token_hex(8)
        now2 = float(self._clock())
        with self._lock:
            if not self._active_code or self._active_code != code or now2 >= self._code_expires_at:
                return False, "code_expired"
            if len(self._pending_pairs) >= _MAX_PENDING_PAIRS:
                return False, "too_many_pending_pairs"
            self._pending_pairs[pair_id] = {
                "peerId": pid,
                "peerName": pname,
                "sessionKeyHex": session_key_hex,
                "expectedClientProof": expected_client_proof,
                "serverProof": server_proof,
                "code": code,
                "expiresAt": min(self._code_expires_at, now2 + _PENDING_PAIR_TTL),
            }
        # NOTE: serverProof is intentionally withheld until confirm_ecdh_pair verifies clientProof!
        return True, {
            "protocolVersion": 2,
            "pairId": pair_id,
            "serverDeviceId": self.device_id,
            "serverDeviceName": self.device_name,
            "serverPub": s_pub_hex,
            "serverNonce": s_nonce_hex,
        }

    def confirm_ecdh_pair(self, pair_id: str, client_proof: str) -> tuple[bool, dict | str]:
        """Step 2: verify client proof FIRST, burn one-time code, activate sessionKey,
        and only then return serverProof (never returns sessionKey)."""
        pid_key = str(pair_id or "").strip()
        proof = str(client_proof or "").strip().lower()
        if not _HEX64_RE.fullmatch(proof):
            return False, "invalid_proof"
        now = float(self._clock())
        with self._lock:
            pend = self._pending_pairs.pop(pid_key, None)
            if pend is None or now >= pend["expiresAt"]:
                return False, "pair_expired"
            if not self._active_code or self._active_code != pend["code"] or now >= self._code_expires_at:
                return False, "code_expired"
            if not hmac.compare_digest(proof, pend["expectedClientProof"]):
                self._failed_attempts += 1
                if self._failed_attempts >= self._max_attempts:
                    self._active_code = ""
                    self._code_expires_at = 0.0
                    self._pending_pairs.clear()
                    return False, "code_locked"
                return False, "invalid_proof"
            # Burn one-time code and all competing pending handshakes immediately.
            self._active_code = ""
            self._code_expires_at = 0.0
            self._failed_attempts = 0
            self._pending_pairs.clear()
            peer_id = pend["peerId"]
            if peer_id not in self._devices and len(self._devices) >= _MAX_PAIRED_DEVICES:
                oldest = min(self._devices, key=lambda k: self._devices[k].last_seen_at)
                self._devices.pop(oldest, None)
            self._devices[peer_id] = PairedDevice(
                device_id=peer_id,
                device_name=pend["peerName"],
                session_key_hex=pend["sessionKeyHex"],
                paired_at=now,
                last_seen_at=now,
            )
            server_proof = pend["serverProof"]
        return True, {
            "protocolVersion": 2,
            "deviceId": self.device_id,
            "deviceName": self.device_name,
            "peerId": peer_id,
            "serverProof": server_proof,
        }

    def exchange_pair(self, code: str, peer_id: str, peer_name: str) -> tuple[bool, dict | str]:
        """Verify one-time code, burn it immediately, and return a new session key."""
        pid = str(peer_id or "").strip()
        if not _DEVICE_ID_RE.fullmatch(pid):
            return False, "invalid_device_id"
        pname = re.sub(r"[\x00-\x1f]", "", str(peer_name or "Peer Device").strip())[:64] or "Peer Device"
        candidate = str(code or "").strip()
        now = float(self._clock())
        with self._lock:
            if not self._active_code or now >= self._code_expires_at:
                self._active_code = ""
                return False, "code_expired"
            if not re.fullmatch(r"[0-9]{6}", candidate) or not hmac.compare_digest(candidate, self._active_code):
                self._failed_attempts += 1
                if self._failed_attempts >= self._max_attempts:
                    self._active_code = ""
                    self._code_expires_at = 0.0
                    return False, "code_locked"
                return False, "invalid_code"
            # Burn one-time code immediately upon success.
            self._active_code = ""
            self._code_expires_at = 0.0
            self._failed_attempts = 0
            session_key_hex = secrets.token_hex(32)
            dev = PairedDevice(
                device_id=pid, device_name=pname, session_key_hex=session_key_hex,
                paired_at=now, last_seen_at=now,
            )
            self._devices[pid] = dev
        return True, {
            "protocolVersion": PROTOCOL_VERSION,
            "deviceId": self.device_id,
            "deviceName": self.device_name,
            "peerId": pid,
            "sessionKey": session_key_hex,
        }

    def get_device(self, device_id: str) -> PairedDevice | None:
        with self._lock:
            return self._devices.get(str(device_id or "").strip())

    def touch_device(self, device_id: str) -> None:
        now = float(self._clock())
        with self._lock:
            dev = self._devices.get(str(device_id or "").strip())
            if dev is not None:
                dev.last_seen_at = now

    def revoke_device(self, device_id: str) -> bool:
        with self._lock:
            return self._devices.pop(str(device_id or "").strip(), None) is not None

    def list_devices(self) -> list[dict]:
        with self._lock:
            return [d.public_dict() for d in sorted(self._devices.values(), key=lambda x: x.paired_at)]
