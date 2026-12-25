"""Offline unit tests for L07 (UDP multicast discovery) and L08 (bounded /24 scan)."""

from __future__ import annotations

import json
import socket
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from link_downloader.lan_sync import (
    LanDiscoveryService,
    PairingManager,
    PeerCache,
    build_discovery_packet,
    parse_discovery_packet,
    scan_lan_subnet,
)
from link_downloader.lan_sync.server import LanSyncServer

FAKE_FP = "a" * 64
OTHER_FP = "b" * 64


class TestDiscoveryProtocol(unittest.TestCase):
    def test_roundtrip_and_self_filter(self) -> None:
        raw = build_discovery_packet(
            device_id="dev_1",
            alias="My PC",
            port=54321,
            device_type="desktop",
            tls=True,
            fp=FAKE_FP,
            announce=True,
        )
        peer = parse_discovery_packet(raw, "192.168.1.10", self_device_id="dev_other", self_fp=OTHER_FP)
        self.assertIsNotNone(peer)
        assert peer is not None
        self.assertEqual(peer["deviceId"], "dev_1")
        self.assertEqual(peer["port"], 54321)
        self.assertEqual(peer["fp"], FAKE_FP)
        self.assertTrue(peer["announce"])

        # Self deviceId and self fingerprint must be filtered out.
        self.assertIsNone(parse_discovery_packet(raw, "192.168.1.10", self_device_id="dev_1"))
        self.assertIsNone(parse_discovery_packet(raw, "192.168.1.10", self_fp=FAKE_FP))

    def test_rejects_public_ip_bad_fp_and_oversized(self) -> None:
        raw = build_discovery_packet(device_id="dev_1", alias="PC", port=54321, tls=True, fp=FAKE_FP)
        # Public / CGNAT / link-local rejected.
        self.assertIsNone(parse_discovery_packet(raw, "8.8.8.8"))
        self.assertIsNone(parse_discovery_packet(raw, "100.64.0.1"))
        self.assertIsNone(parse_discovery_packet(raw, "169.254.1.2"))

        # TLS=true requires valid 64-hex SHA-256 fingerprint.
        bad_fp = build_discovery_packet(device_id="dev_2", alias="PC", port=54321, tls=True, fp="not-a-pin")
        self.assertIsNone(parse_discovery_packet(bad_fp, "192.168.1.20"))

        # Oversized datagram rejected.
        self.assertIsNone(parse_discovery_packet(b"x" * 1025, "192.168.1.20"))

        # Wrong proto rejected.
        bad_proto = json.dumps({"proto": "other", "deviceId": "x", "port": 1234, "tls": False}).encode("utf-8")
        self.assertIsNone(parse_discovery_packet(bad_proto, "192.168.1.20"))

    def test_peer_cache_ttl_capacity_and_rate_limit(self) -> None:
        now = [100.0]
        cache = PeerCache(max_peers=2, ttl_sec=10.0, rate_limit_per_sec=2, clock=lambda: now[0])
        self.assertTrue(cache.allow_ip("192.168.1.5"))
        self.assertTrue(cache.allow_ip("192.168.1.5"))
        self.assertFalse(cache.allow_ip("192.168.1.5"))
        now[0] += 1.1
        self.assertTrue(cache.allow_ip("192.168.1.5"))

        for i in range(3):
            cache.upsert({
                "ip": f"192.168.1.{10 + i}",
                "port": 5000 + i,
                "deviceId": f"d{i}",
                "alias": f"D{i}",
                "deviceType": "desktop",
                "tls": True,
                "fp": FAKE_FP,
            })
            now[0] += 1.0
        peers = cache.list_peers()
        self.assertEqual(len(peers), 2)
        self.assertEqual({p["deviceId"] for p in peers}, {"d1", "d2"})

        now[0] += 15.0
        self.assertEqual(cache.list_peers(), [])


class TestLoopbackDiscoveryAndScan(unittest.TestCase):
    def test_loopback_udp_exchange_and_clean_stop(self) -> None:
        svc = LanDiscoveryService(
            bind_host="127.0.0.1",
            service_port=54321,
            device_id="srv_dev",
            alias="Luma Host",
            tls=True,
            fp=FAKE_FP,
            discovery_port=0,
        )
        port = svc.start()
        self.assertGreater(port, 0)
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        client.settimeout(2.0)
        try:
            announce = build_discovery_packet(
                device_id="cli_dev",
                alias="Phone",
                port=54322,
                device_type="mobile",
                tls=True,
                fp=OTHER_FP,
                announce=True,
            )
            client.sendto(announce, ("127.0.0.1", port))
            reply_raw, _ = client.recvfrom(2048)
            reply = parse_discovery_packet(reply_raw, "127.0.0.1", self_device_id="cli_dev")
            self.assertIsNotNone(reply)
            assert reply is not None
            self.assertEqual(reply["deviceId"], "srv_dev")
            self.assertFalse(reply["announce"])
            time.sleep(0.05)
            self.assertEqual(len(svc.list_peers()), 1)
        finally:
            client.close()
            svc.stop()
        self.assertEqual(svc.actual_port, 0)

    def test_discover_endpoint_and_loopback_scan(self) -> None:
        with TemporaryDirectory() as tmp:
            pairing = PairingManager(device_name="Luma TLS Host")
            srv = LanSyncServer(
                bind_host="127.0.0.1",
                port=0,
                receive_dir=Path(tmp),
                pairing=pairing,
                use_tls=True,
            )
            port = srv.start()
            try:
                found = scan_lan_subnet(
                    "127.0.0.1",
                    port,
                    use_tls=True,
                    timeout=1.5,
                    self_device_id="scanner_dev",
                    self_fp=OTHER_FP,
                )
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["deviceId"], pairing.device_id)
                self.assertEqual(found[0]["fp"], srv.tls_fingerprint)
                self.assertEqual(found[0]["source"], "scan")

                # Reject public IP scan target.
                with self.assertRaises(ValueError):
                    scan_lan_subnet("8.8.8.8", port)

                # Cancelled scan returns immediately.
                ev = threading.Event()
                ev.set()
                self.assertEqual(scan_lan_subnet("127.0.0.1", port, cancel_event=ev), [])
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main()
