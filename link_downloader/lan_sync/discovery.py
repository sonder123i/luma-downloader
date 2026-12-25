"""Zero-dependency LAN device discovery (L07 UDP multicast + L08 bounded /24 scan).

Security invariants:
- Discover-only, never trust: discovery packets carry ONLY public metadata
  (alias, deviceType, port, tls, fp, deviceId). Never pairing codes, session keys,
  or paired device lists.
- Strictly RFC 1918 private LAN + loopback only.
- Bounded memory (max 64 peers), TTL (30s), per-IP rate limiting (5 pkt/s),
  and clean thread/socket teardown on stop().
"""

from __future__ import annotations

import ipaddress
import json
import socket
import ssl
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from .protocol import is_lan_ip
from .tls import is_valid_tls_pin

DEFAULT_MULTICAST_GROUP = "224.0.0.168"
DEFAULT_DISCOVERY_PORT = 53318
DISCOVERY_PROTO = "luma-lan-v2"
MAX_PACKET_BYTES = 1024
MAX_PEERS = 64
PEER_TTL_SEC = 30.0
RATE_LIMIT_PER_SEC = 5
ALLOWED_DEVICE_TYPES = frozenset({"desktop", "mobile", "web", "other"})
SCAN_MAX_WORKERS = 16
SCAN_TOTAL_BUDGET_SEC = 8.0
SCAN_CONNECT_TIMEOUT_SEC = 0.35


def build_discovery_packet(
    *,
    device_id: str,
    alias: str,
    port: int,
    device_type: str = "desktop",
    tls: bool = True,
    fp: str = "",
    announce: bool = True,
) -> bytes:
    """Serialize a bounded Luma discovery announcement or reply packet."""
    clean_type = device_type if device_type in ALLOWED_DEVICE_TYPES else "other"
    clean_fp = fp.strip().lower() if isinstance(fp, str) else ""
    payload = {
        "proto": DISCOVERY_PROTO,
        "deviceId": str(device_id or "").strip()[:64],
        "alias": str(alias or "Luma Device").strip()[:64],
        "deviceType": clean_type,
        "port": int(port),
        "tls": bool(tls),
        "fp": clean_fp,
        "announce": bool(announce),
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_PACKET_BYTES:
        raise ValueError("discovery packet exceeds max size")
    return raw


def parse_discovery_packet(
    raw: bytes,
    source_ip: str,
    *,
    self_device_id: str = "",
    self_fp: str = "",
    source: str = "multicast",
) -> dict | None:
    """Validate and normalize a discovery payload. Returns None if invalid or self."""
    if not raw or len(raw) > MAX_PACKET_BYTES:
        return None
    if not is_lan_ip(source_ip):
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("proto") != DISCOVERY_PROTO:
        return None

    device_id = str(data.get("deviceId") or "").strip()
    if not device_id or len(device_id) > 64:
        return None

    port = data.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
        return None

    use_tls = bool(data.get("tls", True))
    fp = str(data.get("fp") or "").strip().lower()
    if use_tls and not is_valid_tls_pin(fp):
        return None
    if not use_tls and fp and not is_valid_tls_pin(fp):
        return None

    if self_device_id and device_id == self_device_id:
        return None
    norm_self_fp = (self_fp or "").strip().lower()
    if norm_self_fp and fp and fp == norm_self_fp:
        return None

    alias = str(data.get("alias") or "").strip()[:64] or "Luma Device"
    device_type = str(data.get("deviceType") or "other").strip().lower()
    if device_type not in ALLOWED_DEVICE_TYPES:
        device_type = "other"

    return {
        "ip": source_ip.strip(),
        "port": port,
        "deviceId": device_id,
        "alias": alias,
        "deviceType": device_type,
        "tls": use_tls,
        "fp": fp,
        "source": source,
        "announce": bool(data.get("announce", False)),
    }


class PeerCache:
    """Thread-safe bounded discovery cache with TTL eviction and per-IP rate limiting."""

    def __init__(
        self,
        *,
        max_peers: int = MAX_PEERS,
        ttl_sec: float = PEER_TTL_SEC,
        rate_limit_per_sec: int = RATE_LIMIT_PER_SEC,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._max_peers = max(1, int(max_peers))
        self._ttl_sec = max(1.0, float(ttl_sec))
        self._rate_limit = max(1, int(rate_limit_per_sec))
        self._clock = clock
        self._lock = threading.Lock()
        self._peers: dict[str, dict] = {}
        self._rate_buckets: dict[str, list[float]] = {}

    def allow_ip(self, source_ip: str) -> bool:
        """Return True if source_ip is within the per-second datagram rate limit."""
        now = float(self._clock())
        with self._lock:
            hits = [t for t in self._rate_buckets.get(source_ip, []) if now - t < 1.0]
            if len(hits) >= self._rate_limit:
                self._rate_buckets[source_ip] = hits
                return False
            hits.append(now)
            if len(self._rate_buckets) > 256 and source_ip not in self._rate_buckets:
                # Prune oldest empty buckets to keep memory bounded.
                stale = [k for k, v in self._rate_buckets.items() if not v or now - v[-1] >= 1.0]
                for k in stale:
                    self._rate_buckets.pop(k, None)
            self._rate_buckets[source_ip] = hits
            return True

    def upsert(self, peer: dict) -> bool:
        """Insert or refresh a peer entry. Returns True if newly added or changed."""
        now = float(self._clock())
        key = f"{peer['deviceId']}"
        entry = {
            "ip": peer["ip"],
            "port": peer["port"],
            "deviceId": peer["deviceId"],
            "alias": peer["alias"],
            "deviceType": peer["deviceType"],
            "tls": bool(peer["tls"]),
            "fp": peer["fp"],
            "source": peer.get("source", "multicast"),
            "lastSeen": now,
        }
        with self._lock:
            self._prune_locked(now)
            prev = self._peers.get(key)
            changed = prev is None or any(
                prev.get(f) != entry.get(f) for f in ("ip", "port", "alias", "tls", "fp", "source")
            )
            if prev is None and len(self._peers) >= self._max_peers:
                oldest_key = min(self._peers, key=lambda k: self._peers[k]["lastSeen"])
                self._peers.pop(oldest_key, None)
            self._peers[key] = entry
            return changed

    def list_peers(self) -> list[dict]:
        now = float(self._clock())
        with self._lock:
            self._prune_locked(now)
            return [dict(v) for v in sorted(self._peers.values(), key=lambda x: (-x["lastSeen"], x["alias"]))]

    def clear(self) -> None:
        with self._lock:
            self._peers.clear()
            self._rate_buckets.clear()

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, v in self._peers.items() if now - v["lastSeen"] > self._ttl_sec]
        for k in expired:
            self._peers.pop(k, None)


def _is_loopback_ip(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip.strip()).is_loopback
    except ValueError:
        return False


class LanDiscoveryService:
    """UDP multicast discovery responder/announcer for Luma lan_sync v2."""

    def __init__(
        self,
        *,
        bind_host: str,
        service_port: int,
        device_id: str,
        alias: str,
        device_type: str = "desktop",
        tls: bool = True,
        fp: str = "",
        multicast_group: str = DEFAULT_MULTICAST_GROUP,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        on_change: Callable[[list[dict]], None] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not is_lan_ip(bind_host):
            raise ValueError("设备发现仅允许绑定回环或 RFC 1918 内网地址。")
        self.bind_host = bind_host.strip()
        self.service_port = int(service_port)
        self.device_id = str(device_id or "").strip()
        self.alias = str(alias or "Luma Desktop").strip()[:64]
        self.device_type = device_type if device_type in ALLOWED_DEVICE_TYPES else "desktop"
        self.tls = bool(tls)
        self.fp = (fp or "").strip().lower()
        self.multicast_group = multicast_group
        self.discovery_port = int(discovery_port)
        self._on_change = on_change
        self.cache = PeerCache(clock=clock)
        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._joined_mcast = False
        self.actual_port: int = 0

    def start(self) -> int:
        if self._thread is not None:
            return self.actual_port
        self._stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(0.4)
            is_lo = _is_loopback_ip(self.bind_host)
            if is_lo:
                sock.bind((self.bind_host, self.discovery_port))
            else:
                # Bind on the wildcard UDP port to receive multicast datagrams on Windows,
                # while restricting outbound multicast strictly to the selected RFC 1918 NIC.
                sock.bind(("", self.discovery_port))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.bind_host))
                mreq = struct.pack("4s4s", socket.inet_aton(self.multicast_group), socket.inet_aton(self.bind_host))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                self._joined_mcast = True
        except OSError:
            sock.close()
            raise

        self._sock = sock
        self.actual_port = int(sock.getsockname()[1])
        self._thread = threading.Thread(target=self._loop, name="luma-lan-discovery", daemon=True)
        self._thread.start()
        if not _is_loopback_ip(self.bind_host):
            self.announce()
        return self.actual_port

    def announce(self, target: tuple[str, int] | None = None) -> None:
        sock = self._sock
        if sock is None:
            return
        pkt = build_discovery_packet(
            device_id=self.device_id,
            alias=self.alias,
            port=self.service_port,
            device_type=self.device_type,
            tls=self.tls,
            fp=self.fp,
            announce=True,
        )
        dest = target if target is not None else (self.multicast_group, self.actual_port or self.discovery_port)
        try:
            sock.sendto(pkt, dest)
        except OSError:
            pass

    def list_peers(self) -> list[dict]:
        return self.cache.list_peers()

    def stop(self) -> None:
        self._stop_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            if self._joined_mcast:
                try:
                    mreq = struct.pack("4s4s", socket.inet_aton(self.multicast_group), socket.inet_aton(self.bind_host))
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP, mreq)
                except OSError:
                    pass
                self._joined_mcast = False
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=2.0)
        self.actual_port = 0

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            sock = self._sock
            if sock is None:
                break
            try:
                raw, addr = sock.recvfrom(MAX_PACKET_BYTES + 1)
            except socket.timeout:
                continue
            except OSError:
                break
            src_ip, src_port = addr[0], addr[1]
            if not is_lan_ip(src_ip):
                continue
            if not self.cache.allow_ip(src_ip):
                continue
            peer = parse_discovery_packet(
                raw,
                src_ip,
                self_device_id=self.device_id,
                self_fp=self.fp,
                source="multicast",
            )
            if peer is None:
                continue
            changed = self.cache.upsert(peer)
            if peer["announce"]:
                self._send_reply(src_ip, src_port)
            if changed and self._on_change is not None:
                try:
                    self._on_change(self.cache.list_peers())
                except Exception:
                    pass

    def _send_reply(self, dest_ip: str, dest_port: int) -> None:
        sock = self._sock
        if sock is None:
            return
        try:
            reply = build_discovery_packet(
                device_id=self.device_id,
                alias=self.alias,
                port=self.service_port,
                device_type=self.device_type,
                tls=self.tls,
                fp=self.fp,
                announce=False,
            )
            sock.sendto(reply, (dest_ip, dest_port))
        except OSError:
            pass


def _probe_single_host(
    ip: str,
    port: int,
    *,
    use_tls: bool,
    timeout: float,
    self_device_id: str,
    self_fp: str,
) -> dict | None:
    """Probe GET /v1/discover on a single RFC 1918/loopback IP. Sends zero credentials."""
    if not is_lan_ip(ip):
        return None
    raw_sock = None
    sock = None
    try:
        raw_sock = socket.create_connection((ip, port), timeout=timeout)
        raw_sock.settimeout(timeout)
        if use_tls:
            # Read-only public discovery metadata probe (no secrets sent).
            # Actual pairing still strictly enforces pinned SHA-256 fingerprint.
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            sock = ctx.wrap_socket(raw_sock, server_hostname=ip)
        else:
            sock = raw_sock
        req = f"GET /v1/discover HTTP/1.1\r\nHost: {ip}:{port}\r\nConnection: close\r\n\r\n".encode("ascii")
        sock.sendall(req)
        chunks = []
        total = 0
        while total <= 4096:
            buf = sock.recv(1024)
            if not buf:
                break
            chunks.append(buf)
            total += len(buf)
        data = b"".join(chunks)
        if b"\r\n\r\n" not in data:
            return None
        head, body = data.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0]
        if b" 200 " not in status_line:
            return None
        return parse_discovery_packet(
            body,
            ip,
            self_device_id=self_device_id,
            self_fp=self_fp,
            source="scan",
        )
    except (OSError, ssl.SSLError, ValueError):
        return None
    finally:
        for s in (sock, raw_sock):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass


def scan_lan_subnet(
    bind_host: str,
    port: int,
    *,
    use_tls: bool = True,
    timeout: float = SCAN_CONNECT_TIMEOUT_SEC,
    max_workers: int = SCAN_MAX_WORKERS,
    total_budget_sec: float = SCAN_TOTAL_BUDGET_SEC,
    cancel_event: threading.Event | None = None,
    self_device_id: str = "",
    self_fp: str = "",
    on_found: Callable[[dict], None] | None = None,
) -> list[dict]:
    """Bounded manual /24 HTTP(S) fallback scan strictly inside the selected RFC 1918 NIC."""
    if not is_lan_ip(bind_host):
        raise ValueError("网段扫描仅允许针对回环或 RFC 1918 内网网卡。")
    if not (1 <= int(port) <= 65535):
        raise ValueError("端口号无效。")

    ip_obj = ipaddress.ip_address(bind_host.strip())
    if ip_obj.is_loopback:
        targets = [str(ip_obj)]
    elif isinstance(ip_obj, ipaddress.IPv4Address):
        net = ipaddress.IPv4Network(f"{ip_obj}/24", strict=False)
        targets = [str(h) for h in net.hosts() if str(h) != str(ip_obj)]
    else:
        return []

    deadline = time.monotonic() + max(0.5, float(total_budget_sec))
    found: list[dict] = []
    workers = max(1, min(SCAN_MAX_WORKERS, int(max_workers)))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for ip in targets:
            if cancel_event is not None and cancel_event.is_set():
                break
            if time.monotonic() >= deadline:
                break
            fut = pool.submit(
                _probe_single_host,
                ip,
                int(port),
                use_tls=bool(use_tls),
                timeout=float(timeout),
                self_device_id=self_device_id,
                self_fp=self_fp,
            )
            futures[fut] = ip
        for fut in as_completed(futures, timeout=max(0.5, deadline - time.monotonic()) if futures else None):
            if cancel_event is not None and cancel_event.is_set():
                break
            try:
                peer = fut.result()
            except Exception:
                continue
            if peer is not None:
                found.append(peer)
                if on_found is not None:
                    try:
                        on_found(peer)
                    except Exception:
                        pass
    return found
