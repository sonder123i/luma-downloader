"""Pure-stdlib RFC 7748 X25519 + RFC 5869 HKDF-SHA256 key agreement (v0.6).

Zero third-party dependencies (works identically in portable Windows builds
without `cryptography` and against pure-JVM Android API 29+ BigInteger X25519).
Eliminates plaintext sessionKey transmission on `/v1/pair` (v0.5 P1-2).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

_P = (1 << 255) - 19
_A24 = 121665
X25519_BASEPOINT = (9).to_bytes(32, "little")


def _clamp_scalar(k_bytes: bytes) -> int:
    if len(k_bytes) != 32:
        raise ValueError("X25519 scalar must be 32 bytes")
    b = bytearray(k_bytes)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def _decode_u(u_bytes: bytes) -> int:
    if len(u_bytes) != 32:
        raise ValueError("X25519 coordinate must be 32 bytes")
    b = bytearray(u_bytes)
    b[31] &= 127
    return int.from_bytes(b, "little")


def _cswap(swap: int, x2: int, x3: int) -> tuple[int, int]:
    dummy = (-swap) & (x2 ^ x3)
    return x2 ^ dummy, x3 ^ dummy


def x25519(scalar_bytes: bytes, u_bytes: bytes) -> bytes:
    """RFC 7748 scalar multiplication on Curve25519."""
    k = _clamp_scalar(scalar_bytes)
    x1 = _decode_u(u_bytes) % _P
    x2, z2 = 1, 0
    x3, z3 = x1, 1
    swap = 0
    p = _P
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        x2, x3 = _cswap(swap, x2, x3)
        z2, z3 = _cswap(swap, z2, z3)
        swap = kt

        A = (x2 + z2) % p
        AA = (A * A) % p
        B = (x2 - z2) % p
        BB = (B * B) % p
        E = (AA - BB) % p
        C = (x3 + z3) % p
        D = (x3 - z3) % p
        DA = (D * A) % p
        CB = (C * B) % p
        t1 = (DA + CB) % p
        t2 = (DA - CB) % p
        x3 = (t1 * t1) % p
        z3 = (x1 * ((t2 * t2) % p)) % p
        x2 = (AA * BB) % p
        z2 = (E * ((AA + _A24 * E) % p)) % p

    x2, x3 = _cswap(swap, x2, x3)
    z2, z3 = _cswap(swap, z2, z3)
    res = (x2 * pow(z2, p - 2, p)) % p
    return res.to_bytes(32, "little")


def generate_keypair() -> tuple[bytes, bytes]:
    """Return (private_key_32b, public_key_32b)."""
    priv = secrets.token_bytes(32)
    pub = x25519(priv, X25519_BASEPOINT)
    return priv, pub


def is_all_zero(data: bytes) -> bool:
    acc = 0
    for b in data:
        acc |= b
    return acc == 0


def hkdf_sha256(ikm: bytes, *, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """RFC 5869 HKDF using HMAC-SHA256."""
    if length < 1 or length > 255 * 32:
        raise ValueError("invalid HKDF output length")
    if not salt:
        salt = b"\x00" * 32
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    out = bytearray()
    prev = b""
    counter = 1
    while len(out) < length:
        prev = hmac.new(prk, prev + info + bytes([counter]), hashlib.sha256).digest()
        out.extend(prev)
        counter += 1
    return bytes(out[:length])


def derive_pair_keys(*, shared: bytes, client_id: str, server_id: str,
                     client_pub_hex: str, server_pub_hex: str,
                     client_nonce_hex: str, server_nonce_hex: str) -> tuple[str, bytes, str]:
    """Derive (session_key_hex, proof_key_bytes, transcript_hex) from X25519 shared secret."""
    if is_all_zero(shared):
        raise ValueError("rejected low-order X25519 public key")
    transcript_raw = "|".join((
        "luma-lan-v2",
        client_id.strip(),
        server_id.strip(),
        client_pub_hex.strip().lower(),
        server_pub_hex.strip().lower(),
        client_nonce_hex.strip().lower(),
        server_nonce_hex.strip().lower(),
    )).encode("utf-8")
    transcript_hex = hashlib.sha256(transcript_raw).hexdigest()
    salt = bytes.fromhex(client_nonce_hex.strip()) + bytes.fromhex(server_nonce_hex.strip())
    session_key = hkdf_sha256(
        shared, salt=salt,
        info=("luma-lan-v2-session|" + transcript_hex).encode("utf-8"), length=32,
    )
    proof_key = hkdf_sha256(
        shared, salt=salt,
        info=("luma-lan-v2-proof|" + transcript_hex).encode("utf-8"), length=32,
    )
    return session_key.hex(), proof_key, transcript_hex


def compute_pair_proof(proof_key: bytes, *, role: str, code: str, transcript_hex: str) -> str:
    msg = f"{role}|{code.strip()}|{transcript_hex.strip().lower()}".encode("utf-8")
    return hmac.new(proof_key, msg, hashlib.sha256).hexdigest()
