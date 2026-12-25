"""Zero-dependency self-signed ECDSA P-256 TLS certificate & pinning helpers (v0.7).

Generates an RFC 5280 X.509 v3 server certificate using pure Python stdlib
(no `cryptography` package or external `openssl` binary required in portable
Windows builds). Runtime TLS 1.2/1.3 handshakes are handled by Python's `ssl`
(OpenSSL) on desktop and `HttpsURLConnection` / Conscrypt on Android.

Security model:
- Certificates are strictly for RFC 1918 LAN / loopback endpoints and carry
  `subjectAltName = IP:<bind_host>`.
- Clients MUST verify the exact SHA-256 digest of the peer leaf certificate DER
  (passed out-of-band via the `fp` parameter of `luma-lan://pair?...`) using
  constant-time comparison BEFORE sending any HTTP bytes.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import ssl
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .protocol import is_lan_ip

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")

# NIST P-256 (secp256r1 / prime256v1) domain parameters (FIPS 186-4).
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_A = _P - 3
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (
    0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)


def _point_add(p1: tuple[int, int] | None, p2: tuple[int, int] | None) -> tuple[int, int] | None:
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2:
        if (y1 + y2) % _P == 0:
            return None
        s = ((3 * x1 * x1 + _A) * pow(2 * y1, _P - 2, _P)) % _P
    else:
        s = ((y2 - y1) * pow((x2 - x1) % _P, _P - 2, _P)) % _P
    x3 = (s * s - x1 - x2) % _P
    y3 = (s * (x1 - x3) - y1) % _P
    return x3, y3


def _scalar_mul(k: int, point: tuple[int, int] = _G) -> tuple[int, int]:
    result: tuple[int, int] | None = None
    addend: tuple[int, int] | None = point
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    if result is None:
        raise ValueError("point at infinity")
    return result


def _rfc6979_k(priv: int, msg_hash: bytes) -> int:
    """Deterministic ECDSA nonce per RFC 6979 §3.2 using HMAC-SHA256."""
    h1_int = int.from_bytes(msg_hash, "big")
    if h1_int >= _N:
        h1_int -= _N
    bx = priv.to_bytes(32, "big") + h1_int.to_bytes(32, "big")
    v = b"\x01" * 32
    k = b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + bx, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + bx, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        cand = int.from_bytes(v, "big")
        if 1 <= cand < _N:
            return cand
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def _ecdsa_sign_sha256(priv: int, data: bytes) -> tuple[int, int]:
    digest = hashlib.sha256(data).digest()
    z = int.from_bytes(digest, "big")
    k = _rfc6979_k(priv, digest)
    x, _y = _scalar_mul(k, _G)
    r = x % _N
    if r == 0:
        raise ValueError("invalid ECDSA signature r=0")
    s = (pow(k, _N - 2, _N) * (z + r * priv)) % _N
    if s == 0:
        raise ValueError("invalid ECDSA signature s=0")
    if s > _N // 2:
        s = _N - s
    return r, s


# --- Minimal ASN.1 DER encoder ---

def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der_tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(value)) + value


def _der_seq(*items: bytes) -> bytes:
    return _der_tlv(0x30, b"".join(items))


def _der_set(*items: bytes) -> bytes:
    return _der_tlv(0x31, b"".join(items))


def _der_int(val: int) -> bytes:
    if val < 0:
        raise ValueError("negative DER integer not supported")
    if val == 0:
        return _der_tlv(0x02, b"\x00")
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _der_tlv(0x02, raw)


def _der_oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.split(".")]
    out = bytearray([40 * parts[0] + parts[1]])
    for num in parts[2:]:
        if num == 0:
            out.append(0)
            continue
        buf = []
        while num:
            buf.append(num & 0x7F)
            num >>= 7
        buf.reverse()
        for i, b in enumerate(buf):
            out.append(b | (0x80 if i < len(buf) - 1 else 0))
    return _der_tlv(0x06, bytes(out))


def _der_bitstr(data: bytes, unused_bits: int = 0) -> bytes:
    return _der_tlv(0x03, bytes([unused_bits]) + data)


def _der_octet(data: bytes) -> bytes:
    return _der_tlv(0x04, data)


def _der_bool(val: bool) -> bytes:
    return _der_tlv(0x01, b"\xff" if val else b"\x00")


def _der_utf8(text: str) -> bytes:
    return _der_tlv(0x0C, text.encode("utf-8"))


def _der_utctime(ts: float) -> bytes:
    t = time.gmtime(ts)
    if 1950 <= t.tm_year <= 2049:
        return _der_tlv(0x17, time.strftime("%y%m%d%H%M%SZ", t).encode("ascii"))
    return _der_tlv(0x18, time.strftime("%Y%m%d%H%M%SZ", t).encode("ascii"))


def _der_ctx(tag_num: int, content: bytes, *, constructed: bool = True) -> bytes:
    tag = (0xA0 if constructed else 0x80) | tag_num
    return _der_tlv(tag, content)


def _der_extension(oid: str, value_der: bytes, *, critical: bool = False) -> bytes:
    items = [_der_oid(oid)]
    if critical:
        items.append(_der_bool(True))
    items.append(_der_octet(value_der))
    return _der_seq(*items)


def _to_pem(label: str, der: bytes) -> bytes:
    import base64

    b64 = base64.encodebytes(der).replace(b"\n", b"")
    lines = [b64[i : i + 64] for i in range(0, len(b64), 64)]
    body = b"\n".join(lines)
    return f"-----BEGIN {label}-----\n".encode("ascii") + body + f"\n-----END {label}-----\n".encode("ascii")


def is_valid_tls_pin(fp: str) -> bool:
    return isinstance(fp, str) and bool(_HEX64_RE.fullmatch(fp.strip()))


def cert_fingerprint_sha256(cert_der: bytes) -> str:
    return hashlib.sha256(cert_der).hexdigest()


@dataclass(frozen=True)
class SelfSignedCert:
    cert_der: bytes
    cert_pem: bytes
    key_pem: bytes
    fingerprint_sha256: str
    bind_host: str
    not_before: float
    not_after: float


def generate_self_signed_cert(
    bind_host: str,
    *,
    common_name: str = "Luma LAN Sync",
    validity_days: int = 365,
    now: float | None = None,
) -> SelfSignedCert:
    """Generate a self-signed ECDSA P-256 X.509 v3 certificate for a LAN/loopback IP."""
    host = (bind_host or "").strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not is_lan_ip(host):
        raise ValueError("仅允许为回环或 RFC 1918 内网地址生成自签 TLS 证书。")
    ip_obj = ipaddress.ip_address(host)
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_bytes = ip_obj.ipv4_mapped.packed
    else:
        ip_bytes = ip_obj.packed

    cn = re.sub(r"[\x00-\x1f]", "", (common_name or "Luma LAN Sync").strip())[:64] or "Luma LAN Sync"
    base_ts = float(time.time() if now is None else now)
    not_before = base_ts - 300.0
    not_after = base_ts + max(1, int(validity_days)) * 86400.0

    priv = secrets.randbelow(_N - 1) + 1
    pub_x, pub_y = _scalar_mul(priv, _G)
    pub_point = b"\x04" + pub_x.to_bytes(32, "big") + pub_y.to_bytes(32, "big")

    oid_ec_pubkey = _der_oid("1.2.840.10045.2.1")
    oid_secp256r1 = _der_oid("1.2.840.10045.3.1.7")
    oid_ecdsa_sha256 = _der_oid("1.2.840.10045.4.3.2")

    ec_alg = _der_seq(oid_ec_pubkey, oid_secp256r1)
    sig_alg = _der_seq(oid_ecdsa_sha256)
    spki = _der_seq(ec_alg, _der_bitstr(pub_point, 0))

    # PKCS#8 PrivateKeyInfo wrapping RFC 5915 ECPrivateKey
    ec_priv = _der_seq(
        _der_int(1),
        _der_octet(priv.to_bytes(32, "big")),
        _der_ctx(1, _der_bitstr(pub_point, 0)),
    )
    pkcs8 = _der_seq(_der_int(0), ec_alg, _der_octet(ec_priv))

    name = _der_seq(_der_set(_der_seq(_der_oid("2.5.4.3"), _der_utf8(cn))))
    serial = (secrets.randbits(127) | 1)
    validity = _der_seq(_der_utctime(not_before), _der_utctime(not_after))

    extensions = _der_seq(
        _der_extension("2.5.29.19", _der_seq(), critical=True),                         # basicConstraints: cA=FALSE
        _der_extension("2.5.29.15", _der_bitstr(b"\x80", unused_bits=7), critical=True),  # keyUsage: digitalSignature
        _der_extension("2.5.29.37", _der_seq(_der_oid("1.3.6.1.5.5.7.3.1"))),          # extKeyUsage: serverAuth
        _der_extension("2.5.29.17", _der_seq(_der_ctx(7, ip_bytes, constructed=False))),  # SAN: IPAddress
    )

    tbs = _der_seq(
        _der_ctx(0, _der_int(2)),  # X.509 v3
        _der_int(serial),
        sig_alg,
        name,
        validity,
        name,
        spki,
        _der_ctx(3, extensions),
    )
    r, s = _ecdsa_sign_sha256(priv, tbs)
    sig_der = _der_seq(_der_int(r), _der_int(s))
    cert_der = _der_seq(tbs, sig_alg, _der_bitstr(sig_der, 0))

    return SelfSignedCert(
        cert_der=cert_der,
        cert_pem=_to_pem("CERTIFICATE", cert_der),
        key_pem=_to_pem("PRIVATE KEY", pkcs8),
        fingerprint_sha256=cert_fingerprint_sha256(cert_der),
        bind_host=host,
        not_before=not_before,
        not_after=not_after,
    )


def create_server_ssl_context(cert: SelfSignedCert) -> tuple[ssl.SSLContext, Path]:
    """Write cert/key into a private temporary directory and return (SSLContext, temp_dir)."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="luma-lan-tls-"))
    try:
        try:
            os.chmod(tmp_dir, 0o700)
        except OSError:
            pass
        cert_path = tmp_dir / "server.crt"
        key_path = tmp_dir / "server.key"
        cert_path.write_bytes(cert.cert_pem)
        key_path.write_bytes(cert.key_pem)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
        return ctx, tmp_dir
    except Exception:
        cleanup_temp_dir(tmp_dir)
        raise


def cleanup_temp_dir(tmp_dir: Path | None) -> None:
    if tmp_dir is None:
        return
    for name in ("server.key", "server.crt"):
        try:
            p = tmp_dir / name
            if p.exists():
                p.unlink()
        except OSError:
            pass
    try:
        tmp_dir.rmdir()
    except OSError:
        pass


def verify_peer_fingerprint(sslsock: ssl.SSLSocket, expected_pin_sha256: str) -> None:
    """Verify exact SHA-256 leaf DER fingerprint before transmitting any HTTP request."""
    pin = (expected_pin_sha256 or "").strip().lower()
    if not is_valid_tls_pin(pin):
        raise ssl.SSLError("invalid_tls_pin")
    der = sslsock.getpeercert(binary_form=True)
    if not der:
        raise ssl.SSLError("missing_peer_certificate")
    actual = cert_fingerprint_sha256(der)
    if not hmac.compare_digest(actual, pin):
        raise ssl.SSLError("tls_pin_mismatch")


def build_pinned_client_ssl_context() -> ssl.SSLContext:
    """Create a TLS 1.2+ client context for strict out-of-band leaf pin verification.

    Caller MUST invoke ``verify_peer_fingerprint(sslsock, expected_pin)`` immediately
    after the TLS handshake and close the socket on mismatch before sending any data.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx
