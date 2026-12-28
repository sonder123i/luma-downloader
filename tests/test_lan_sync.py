"""Tests for v0.5 zero-cloud LAN collaboration (L01-L06)."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from yt_dlp import YoutubeDL

from link_downloader.lan_sync.client import LanSyncClient
from link_downloader.lan_sync.pairing import PairingManager, ReplayGuard
from link_downloader.lan_sync.protocol import (
    ResolveError,
    compute_signature,
    is_lan_ip,
    sanitize_filename,
    sanitize_handoff_url,
    sanitize_resolve_result,
    scrub_config_bundle,
    validate_handoff_payload,
    validate_resolve_payload,
    verify_signature,
)
from link_downloader.lan_sync.server import LanSyncServer

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "contracts" / "lan-sync-v1.json"


class _FakeClock:
    def __init__(self, start: float = 1_767_225_600.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class LanSyncProtocolTests(unittest.TestCase):
    def test_rfc7748_x25519_vector_and_prune_stale(self):
        from link_downloader.lan_sync.crypto import X25519_BASEPOINT, x25519
        from link_downloader.lan_sync.transfer import TransferManager

        a_priv = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
        a_pub = bytes.fromhex("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
        b_priv = bytes.fromhex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
        b_pub = bytes.fromhex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
        expected_shared = bytes.fromhex("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")

        self.assertEqual(x25519(a_priv, X25519_BASEPOINT), a_pub)
        self.assertEqual(x25519(b_priv, X25519_BASEPOINT), b_pub)
        self.assertEqual(x25519(a_priv, b_pub), expected_shared)
        self.assertEqual(x25519(b_priv, a_pub), expected_shared)

        clk = _FakeClock(10_000.0)
        with tempfile.TemporaryDirectory() as td:
            tm = TransferManager(td, clock=clk)
            orphan = Path(td) / ".luma-lan-oldorphan.part"
            orphan.write_bytes(b"stale")
            os.utime(orphan, (clk.now - 90000, clk.now - 90000))
            ok, _ = tm.put_chunk(
                transfer_id="tr_olddone1", peer_id="p1", filename="x.bin",
                offset=0, total_size=2, expected_sha256=hashlib.sha256(b"hi").hexdigest(), data=b"hi",
            )
            self.assertTrue(ok)
            clk.now += 90000.0
            removed = tm.prune_stale(max_age_sec=86400.0)
            self.assertGreaterEqual(removed, 2)
            self.assertFalse(orphan.exists())
            self.assertEqual(tm.list_transfers(), [])
            # Orphan unused lock for unknown ID must be cleaned too.
            tm.cancel("tr_unknown_99", peer_id="p1")
            self.assertIn("tr_unknown_99", tm._item_locks)
            tm.prune_stale(max_age_sec=86400.0)
            self.assertNotIn("tr_unknown_99", tm._item_locks)

    def test_shared_contract_fixture(self):
        fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for case in fx["lanIpCases"]:
            self.assertEqual(is_lan_ip(case["ip"]), case["allowed"], case)
        for case in fx["urlCases"]:
            self.assertEqual(sanitize_handoff_url(case["url"]) is not None, case["allowed"], case)
        for case in fx["filenameCases"]:
            self.assertEqual(sanitize_filename(case["raw"]), case["expectedSafe"], case)
        hv = fx["hmacVector"]
        sig = compute_signature(
            hv["sessionKeyHex"], hv["method"], hv["path"],
            hv["timestamp"], hv["nonce"], hv["bodySha256"],
            device_id=hv["deviceId"], meta_digest=hv["metaDigest"],
        )
        self.assertEqual(len(sig), 64)
        self.assertTrue(verify_signature(
            hv["sessionKeyHex"], hv["method"], hv["path"],
            hv["timestamp"], hv["nonce"], hv["bodySha256"], sig,
            device_id=hv["deviceId"], meta_digest=hv["metaDigest"],
        ))
        self.assertFalse(verify_signature(
            hv["sessionKeyHex"], hv["method"], "/other",
            hv["timestamp"], hv["nonce"], hv["bodySha256"], sig,
            device_id=hv["deviceId"], meta_digest=hv["metaDigest"],
        ))
        # NaN timestamp must be rejected by ReplayGuard.
        rg = ReplayGuard()
        ok_nan, reason_nan = rg.validate_freshness("nan", "abcdef0123456789")
        self.assertFalse(ok_nan)
        self.assertEqual(reason_nan, "invalid_timestamp")

    def test_pairing_one_time_lockout_expiry_and_revoke(self):
        clk = _FakeClock()
        pm = PairingManager(device_id="desk_12345678", device_name="PC", code_ttl_sec=60.0, max_attempts=3, clock=clk)
        info = pm.generate_code()
        code = info["code"]
        uri = pm.build_pairing_uri("127.0.0.1", 12345)
        self.assertTrue(uri.startswith("luma-lan://pair?"))
        with self.assertRaises(ValueError):
            pm.build_pairing_uri("8.8.8.8", 12345)

        ok, res = pm.exchange_pair(code, "phone_12345678", "Phone")
        self.assertTrue(ok)
        self.assertEqual(len(res["sessionKey"]), 64)
        # Reused one-time code must fail.
        ok2, err2 = pm.exchange_pair(code, "phone_87654321", "Phone2")
        self.assertFalse(ok2)
        self.assertEqual(err2, "code_expired")

        # 3 wrong attempts lock out code.
        pm.generate_code()
        for i in range(2):
            ok_w, err_w = pm.exchange_pair("000000", "phone_11111111", "Bad")
            self.assertFalse(ok_w)
            self.assertIn(err_w, ("invalid_code", "code_locked"))
        ok_w3, err_w3 = pm.exchange_pair("000000", "phone_11111111", "Bad")
        self.assertFalse(ok_w3)
        self.assertIn(err_w3, ("code_locked", "code_expired"))

        # TTL expiry.
        exp_code = pm.generate_code()["code"]
        clk.now += 61.0
        ok_e, err_e = pm.exchange_pair(exp_code, "phone_22222222", "Late")
        self.assertFalse(ok_e)
        self.assertEqual(err_e, "code_expired")

        # Revoke.
        self.assertTrue(pm.revoke_device("phone_12345678"))
        self.assertIsNone(pm.get_device("phone_12345678"))

    def test_scrub_config_and_handoff_validation(self):
        dirty = {
            "presetName": "漫画收藏",
            "format": "cbz",
            "cookie": "sid=secret",
            "saveDir": "C:\\Users\\Me\\Private",
            "nested": {"token": "abc", "headers": {"Authorization": "Bearer X"}, "keep": 1},
        }
        clean = scrub_config_bundle(dirty)
        self.assertEqual(clean["presetName"], "漫画收藏")
        self.assertNotIn("cookie", clean)
        self.assertNotIn("saveDir", clean)
        self.assertEqual(clean["nested"], {"keep": 1})

        ok, _ = validate_handoff_payload({"links": ["https://example.com/a.zip?%74oken=1"], "mode": "files"})
        self.assertFalse(ok)
        ok2, _ = validate_handoff_payload({"links": ["https://example.com/a.zip"], "mode": "shell"})
        self.assertFalse(ok2)

    def test_default_resolver_public_file_from_preview(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from link_downloader.next_ui.lan_bridge import _default_resolve_url
        from link_downloader.preview_worker import deliver

        public = "https://media.example.org/sample.mp4"
        fmt = dict(url=public, height=720, ext="mp4", protocol="https",
                   vcodec="avc1", acodec="mp4a", filesize=5632)
        info = dict(title="sample", availability="public", formats=[fmt])
        result = dict(title="sample", permission="public", heights=[720])
        def frames(request):
            rows = []
            deliver(info, result, request, lambda kind, **data: rows.append(dict(kind=kind, **data)))
            return rows

        self.assertNotIn("lan_files", frames({"preview": True})[0])
        class FakeProc:
            pid = 43210
            returncode = 0
            def communicate(self, input=None, timeout=None):
                request = json.loads(input)
                assert request["operation"] == "inspect" and request["preview"]
                return b"".join(json.dumps(row).encode() + b"\n" for row in frames(request)), b""
            def poll(self):
                return self.returncode
            def kill(self):
                self.returncode = -9

        with patch("link_downloader.next_ui.lan_bridge.subprocess.Popen", side_effect=lambda *a, **k: FakeProc()):
            def resolve():
                return sanitize_resolve_result(_default_resolve_url("https://example.org/watch"))["formats"][0]
            self.assertEqual(resolve()["url"], public)
            self.assertEqual(resolve()["size_bytes"], 5632)
            for change in (dict(acodec="none"), dict(vcodec="none"), dict(has_drm=True),
                           dict(protocol="m3u8_native"), dict(url=public + "?sig=private"),
                           dict(url="https://127.0.0.1/video.mp4"),
                           dict(http_headers={"Cookie": "placeholder-token"}),
                           dict(http_headers={"Referer": "https://example.org/watch"}),
                           dict(http_headers={"Origin": "https://example.org"}),
                           dict(http_headers={"User-Agent": "Custom/1.0"})):
                info["formats"] = [dict(fmt, **change)]
                self.assertNotIn("url", resolve(), change)
            info["formats"] = [fmt]
            result["permission"] = "session"
            self.assertNotIn("url", resolve())

    def test_lan_files_allow_only_engine_default_headers(self):
        from unittest.mock import patch
        from link_downloader.preview_worker import _lan_direct_files

        public = "https://media.example.org/sample.mp4"
        fmt = dict(url=public, height=720, ext="mp4", protocol="https",
                   vcodec="avc1", acodec="mp4a", filesize=5632)
        info = dict(id="sample", title="sample", availability="public", formats=[fmt])
        result = dict(permission="public", heights=[720])
        with YoutubeDL({"quiet": True, "format": "best"}, auto_init=False) as engine:
            with patch.object(engine, "urlopen", side_effect=AssertionError("unexpected network")):
                info = engine.process_video_result(info, download=False)
        fmt = info["formats"][0]
        defaults = {k.lower(): v for k, v in fmt["http_headers"].items()}
        self.assertIn("user-agent", defaults)
        info["http_headers"] = defaults
        self.assertEqual(_lan_direct_files(info, result), {"720": {"url": public, "size": 5632}})
        for layer, record in (("info", info), ("format", fmt)):
            for name in ("cOoKiE", "Authorization", "Referer", "Origin", "X-Token",
                         "user-agent", "accept", "accept-language", "sec-fetch-mode"):
                with self.subTest(layer=layer, header=name), patch.dict(
                        record, http_headers={**defaults, name: "custom"}):
                    self.assertEqual(_lan_direct_files(info, result), {})
            for field in ("cookies", "cookiejar"):
                with self.subTest(layer=layer, field=field), patch.dict(record, {field: "present"}):
                    self.assertEqual(_lan_direct_files(info, result), {})
        with patch.dict(result, permission="session"):
            self.assertEqual(_lan_direct_files(info, result), {})
        for url in (public + "?grant=value", "https://127.0.0.1/sample.mp4",
                    "https://user@media.example.org/sample.mp4", "http://media.example.org/sample.mp4"):
            with self.subTest(url=url), patch.dict(fmt, url=url):
                self.assertEqual(_lan_direct_files(info, result), {})

    def test_resolver_timeout_kills_subprocess_tree_without_leaking(self):
        import subprocess, tempfile
        from unittest.mock import patch
        from link_downloader.lan_sync.protocol import ResolveError
        from link_downloader.next_ui import lan_bridge

        timer_fns = []
        class FakeTimer:
            def __init__(self, delay, fn, *a, **k):
                timer_fns.append(fn)
            def start(self): pass
            def cancel(self): pass

        class SlowProc:
            pid = 99999
            returncode = None
            killed = False
            def communicate(self, input=None, timeout=None):
                if not self.killed:
                    # First call (with real 10s grace budget): timeout fires -> tree killed
                    for fn in list(timer_fns):
                        fn()
                    raise subprocess.TimeoutExpired(["python"], timeout)
                return b"", b""
            def poll(self):
                return -9 if self.killed else self.returncode
            def kill(self):
                self.killed = True
                self.returncode = -9

        created = []
        def make_proc(*a, **k):
            p = SlowProc()
            created.append(p)
            return p

        with patch.object(lan_bridge, "_RESOLVE_TIMEOUT_SEC", 0.02),              patch.object(lan_bridge.subprocess, "Popen", side_effect=make_proc),              patch.object(lan_bridge.threading, "Timer", FakeTimer):
            with self.assertRaises(ResolveError):
                lan_bridge._default_resolve_url("https://example.org/watch")
            self.assertTrue(created[0].killed, "timed-out resolver process must be killed")

    def test_resolver_stop_before_launch_and_during_job_attachment(self):
        import threading
        from unittest.mock import patch
        from link_downloader.lan_sync.protocol import ResolveError
        from link_downloader.next_ui import lan_bridge

        stop = threading.Event()
        stop.set()
        url = "https://example.org/watch"
        with patch.object(lan_bridge.subprocess, "Popen") as launch:
            with self.assertRaises(ResolveError):
                lan_bridge._default_resolve_url(url, stop)
            launch.assert_not_called()

        stop.clear()
        handle = object()
        def attach(pid):
            stop.set()
            return handle

        with (patch.object(lan_bridge.sys, "platform", "win32"),
              patch.object(lan_bridge.subprocess, "Popen") as launch,
              patch.object(lan_bridge.subprocess, "run") as kill_tree,
              patch("link_downloader.windows_job.attach_process", side_effect=attach),
              patch("link_downloader.windows_job.close_job") as close,
              patch.object(lan_bridge.threading, "Timer"),
              patch.object(lan_bridge.threading, "Thread") as watcher):
            proc = launch.return_value
            proc.poll.return_value = None
            proc.returncode = 0
            proc.communicate.return_value = (b'{"kind":"metadata","heights":[720]}', b"")
            # Run the watcher before communicate, without depending on OS scheduling.
            watcher.return_value.start.side_effect = lambda: watcher.call_args.kwargs["target"]()
            with self.assertRaises(ResolveError):
                lan_bridge._default_resolve_url(url, stop)
            kill_tree.assert_called_once()
            proc.kill.assert_called_once()
            close.assert_called_once_with(handle)

    def test_resolver_server_stop_cancels_running_resolve(self):
        from link_downloader.lan_sync.server import LanSyncServer
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path as _P
            srv = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=_P(tmp))
            srv.start()
            try:
                self.assertFalse(srv._stop_event.is_set())
                srv.stop()
                self.assertTrue(srv._stop_event.is_set(), "server stop must set its cancellation event")
            finally:
                srv.stop()

    def test_resolve_payload_validation_and_result_sanitization(self):
        ok, clean = validate_resolve_payload({"url": "https://www.bilibili.com/video/BV1xx411c7mD"})
        self.assertTrue(ok)
        self.assertEqual(clean["url"], "https://www.bilibili.com/video/BV1xx411c7mD")
        for bad in (
            {"url": "http://127.0.0.1/secret"},
            {"url": "http://192.168.1.10/a.mp4"},
            {"url": "file:///C:/secret.txt"},
            {"url": "javascript:alert(1)"},
            {"url": "https://example.com/a?token=abc"},
            {"url": "https://u:p@example.com/a"},
            {"url": "https://example.com/a", "cookie": "sid=1"},
            {"url": 123},
            "not-a-dict",
        ):
            ok_bad, _ = validate_resolve_payload(bad)
            self.assertFalse(ok_bad, bad)

        raw = {
            "ok": True,
            "title": "  测试\u0007视频  ",
            "author": "UP主",
            "duration_sec": 123.9,
            "cover_url": "http://example.com/insecure.jpg",
            "site": "bilibili",
            "cookie": "SESSDATA=secret",
            "save_path": "C:\\Users\\Me\\private.mp4",
            "formats": [
                {"id": "1080p", "label": "1080P MP4", "size_bytes": 123456,
                 "url": "https://cdn.example.com/v.mp4", "headers": {"Cookie": "x"}},
                {"id": "720p", "label": "720P MP4", "size_bytes": -1,
                 "url": "http://127.0.0.1/private.mp4"},
                {"id": "bad", "label": "x", "size_bytes": True},
                "junk",
            ],
        }
        clean_res = sanitize_resolve_result(raw)
        self.assertEqual(set(clean_res.keys()),
                         {"title", "author", "duration_sec", "cover_url", "site", "formats"})
        self.assertEqual(clean_res["title"], "测试 视频")
        self.assertEqual(clean_res["duration_sec"], 123)
        self.assertEqual(clean_res["cover_url"], "")
        self.assertNotIn("cookie", json.dumps(clean_res, ensure_ascii=False).lower())
        self.assertNotIn("private.mp4", json.dumps(clean_res, ensure_ascii=False))
        self.assertEqual(len(clean_res["formats"]), 3)
        self.assertEqual(clean_res["formats"][0]["url"], "https://cdn.example.com/v.mp4")
        self.assertNotIn("headers", clean_res["formats"][0])
        self.assertNotIn("url", clean_res["formats"][1])
        self.assertEqual(clean_res["formats"][2]["size_bytes"], -1)
        # https cover passes through only when public.
        ok_cover = sanitize_resolve_result({"cover_url": "https://i0.hdslb.com/a.jpg"})
        self.assertEqual(ok_cover["cover_url"], "https://i0.hdslb.com/a.jpg")


class LanSyncLoopbackTests(unittest.TestCase):
    def test_server_refuses_public_and_wildcard_bind(self):
        with tempfile.TemporaryDirectory() as td:
            for bad in ("0.0.0.0", "::", "8.8.8.8", "100.64.0.1"):
                with self.assertRaises(ValueError, msg=bad):
                    LanSyncServer(bind_host=bad, receive_dir=td)
            with self.assertRaises(ValueError):
                LanSyncClient("8.8.8.8", 8080, device_id="peer_12345678")

    def test_full_pair_handoff_resume_checksum_conflict_cancel_and_config(self):
        with tempfile.TemporaryDirectory() as td:
            recv_dir = Path(td) / "recv"
            src_dir = Path(td) / "src"
            src_dir.mkdir()
            srv = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=recv_dir)
            port = srv.start()
            try:
                client = LanSyncClient("127.0.0.1", port, device_id="phone_12345678", device_name="Test Phone")
                st_h, health = client.probe()
                self.assertEqual(st_h, 200)
                self.assertEqual(health["protocolVersion"], 2)

                # Unpaired handoff rejected (missing session key raises client-side; raw unsigned gets 401).
                st_u, _ = client._request("POST", "/v1/handoff", body=b"{}", signed=False)
                self.assertEqual(st_u, 401)

                # Legacy plaintext /v1/pair is disabled by default (410 Gone).
                st_leg, _ = client._request(
                    "POST", "/v1/pair",
                    body=b'{"code":"000000","deviceId":"phone_12345678","deviceName":"Old"}',
                    headers={"Content-Type": "application/json"}, signed=False,
                )
                self.assertEqual(st_leg, 410)

                # Verify /v1/pair/init NEVER returns serverProof (prevents single-request offline oracle).
                code = srv.pairing.generate_code()["code"]
                from link_downloader.lan_sync.crypto import generate_keypair
                import secrets as _s2
                _, _cp = generate_keypair()
                st_init, d_init = client._request(
                    "POST", "/v1/pair/init",
                    body=json.dumps({
                        "deviceId": "probe_12345678", "deviceName": "Probe",
                        "clientPub": _cp.hex(), "clientNonce": _s2.token_hex(16),
                    }).encode(),
                    headers={"Content-Type": "application/json"}, signed=False,
                )
                self.assertEqual(st_init, 200)
                self.assertNotIn("serverProof", d_init)
                self.assertNotIn("sessionKey", d_init)

                # Pair with two-step X25519 + HKDF key-confirmed handshake (no sessionKey on wire).
                st_p, pair_res = client.pair(code)
                self.assertEqual(st_p, 200)
                self.assertTrue(pair_res["ok"])
                self.assertNotIn("sessionKey", pair_res)
                self.assertIn("serverProof", pair_res)
                self.assertEqual(pair_res["protocolVersion"], 2)

                # Handoff enters pending inbox (never auto-downloads).
                st_ho, ho = client.send_handoff(["https://www.bilibili.com/video/BV1xx411c7mD"], mode="video")
                self.assertEqual(st_ho, 202)
                self.assertEqual(ho["status"], "pending")
                self.assertEqual(len(srv.list_handoff_inbox()), 1)

                # Config bundle scrubbed server-side even if sent directly.
                raw_cfg = json.dumps({"name": "P1", "cookie": "SECRET_VAL", "saveDir": "C:\\private"}).encode()
                st_c, _ = client._request("POST", "/v1/config", body=raw_cfg,
                                          headers={"Content-Type": "application/json"}, signed=True)
                self.assertEqual(st_c, 202)
                inbox_cfg = srv.list_config_inbox()[0]["bundle"]
                self.assertEqual(inbox_cfg, {"name": "P1"})

                # Upload with collision protection (existing file MUST NOT be overwritten).
                existing = recv_dir / "book.cbz"
                recv_dir.mkdir(parents=True, exist_ok=True)
                existing.write_bytes(b"original-user-book")
                payload = b"NEW-COMIC-BYTES-" * 2000
                sample = src_dir / "book.cbz"
                sample.write_bytes(payload)
                res_tr = client.upload_file(sample, chunk_size=8192)
                self.assertEqual(res_tr["status"], "completed")
                self.assertEqual(existing.read_bytes(), b"original-user-book")
                self.assertNotEqual(Path(res_tr["finalPath"]), existing)
                self.assertEqual(Path(res_tr["finalPath"]).read_bytes(), payload)

                # Resumable upload: write chunk 1, query status, upload chunk 2.
                part1, part2 = b"HELLO-", b"RESUME!"
                full = part1 + part2
                sha = hashlib.sha256(full).hexdigest()
                ok1, st1 = srv.transfers.put_chunk(
                    transfer_id="tr_resume001", peer_id="phone_12345678", filename="../中文.cbz",
                    offset=0, total_size=len(full), expected_sha256=sha, data=part1,
                )
                self.assertTrue(ok1)
                self.assertEqual(st1["receivedBytes"], len(part1))
                sc, q = client.transfer_status("tr_resume001")
                self.assertEqual(sc, 200)
                self.assertEqual(q["transfer"]["receivedBytes"], len(part1))
                ok2, st2 = srv.transfers.put_chunk(
                    transfer_id="tr_resume001", peer_id="phone_12345678", filename="../中文.cbz",
                    offset=len(part1), total_size=len(full), expected_sha256=sha, data=part2,
                )
                self.assertTrue(ok2)
                self.assertEqual(st2["status"], "completed")
                self.assertEqual(Path(st2["finalPath"]).read_bytes(), full)

                # SHA-256 mismatch cleans temp .part and fails truthfully.
                bad_ok, bad_err = srv.transfers.put_chunk(
                    transfer_id="tr_badsha01", peer_id="phone_12345678", filename="bad.cbz",
                    offset=0, total_size=4, expected_sha256="0" * 64, data=b"test",
                )
                self.assertFalse(bad_ok)
                self.assertEqual(bad_err, "checksum_mismatch")
                self.assertFalse((recv_dir / ".luma-lan-tr_badsha01.part").exists())

                # Cancel cleans temp .part.
                ok_c, _ = srv.transfers.put_chunk(
                    transfer_id="tr_cancel01", peer_id="phone_12345678", filename="c.cbz",
                    offset=0, total_size=10, expected_sha256="a" * 64, data=b"1234",
                )
                self.assertTrue(ok_c)
                dc, _ = client.cancel_transfer("tr_cancel01")
                self.assertEqual(dc, 200)
                self.assertFalse((recv_dir / ".luma-lan-tr_cancel01.part").exists())

                # Tampering with X-Filename header without re-signing must fail 401.
                from link_downloader.lan_sync.protocol import transfer_meta_digest
                good_meta = transfer_meta_digest("0", "4", "good.cbz", hashlib.sha256(b"test").hexdigest())
                st_tamp, _ = client._request(
                    "PUT", "/v1/transfer/tr_tamper01", body=b"test",
                    headers={
                        "X-Offset": "0", "X-Total-Size": "4",
                        "X-Filename": "evil.exe",
                        "X-Sha256": hashlib.sha256(b"test").hexdigest(),
                    },
                    meta_digest=good_meta,
                )
                self.assertEqual(st_tamp, 401)
                self.assertFalse((recv_dir / "evil.exe").exists())

                # Bogus signature must NOT consume/record the nonce (prevents eviction DoS).
                import secrets as _sec, time as _time
                fixed_nonce = _sec.token_hex(16)
                fixed_ts = str(int(_time.time()))
                st_bad_sig, _ = client._request(
                    "POST", "/v1/handoff", body=b'{"links":["https://www.bilibili.com/video/BV1xx411c7mD"]}',
                    headers={
                        "X-Luma-Device": "phone_12345678",
                        "X-Luma-Ts": fixed_ts,
                        "X-Luma-Nonce": fixed_nonce,
                        "X-Luma-Sign": "0" * 64,
                    },
                    signed=False,
                )
                self.assertEqual(st_bad_sig, 401)
                ok_still, _ = srv.replay_guard.check_and_record("phone_12345678", fixed_ts, fixed_nonce)
                self.assertTrue(ok_still)

                # Revoke device -> subsequent requests rejected with 401.
                srv.pairing.revoke_device("phone_12345678")
                st_rev, _ = client.transfer_status("tr_resume001")
                self.assertEqual(st_rev, 401)
            finally:
                srv.stop()

    def test_resolve_endpoint_auth_validation_errors_and_sanitization(self):
        seen_urls = []

        def mock_resolver(url):
            seen_urls.append(url)
            if "unsupported" in url:
                raise ResolveError("unsupported_site")
            if "boom" in url:
                raise RuntimeError("secret stack trace C:\\Users\\Me")
            if "none" in url:
                return None
            if "okfalse" in url:
                return {"ok": False, "error": "resolve_failed"}
            return {
                "ok": True,
                "title": "示例视频",
                "author": "作者",
                "duration_sec": 65,
                "cover_url": "https://i0.hdslb.com/cover.jpg",
                "site": "bilibili",
                "formats": [
                    {"id": "1080p", "label": "1080P MP4", "size_bytes": 2048,
                     "url": "https://cdn.example.com/1080.mp4"},
                    {"id": "720p", "label": "720P MP4", "size_bytes": -1,
                     "url": "http://192.168.1.5/private.mp4"},
                ],
                "cookie": "SESSDATA=leak",
                "local_path": "C:\\Users\\Me\\private.mp4",
            }

        with tempfile.TemporaryDirectory() as td:
            srv = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=td, resolver_fn=mock_resolver)
            port = srv.start()
            try:
                client = LanSyncClient("127.0.0.1", port, device_id="phone_12345678", device_name="Phone")
                # Unpaired request rejected with 401.
                st_u, _ = client._request("POST", "/v1/resolve", body=b"{}", signed=False)
                self.assertEqual(st_u, 401)
                code = srv.pairing.generate_code()["code"]
                self.assertEqual(client.pair(code)[0], 200)
                st_h, health = client.probe()
                self.assertEqual(st_h, 200)
                self.assertIn("resolve", health["capabilities"])

                # Invalid URL rejected client-side, and server-side too when sent directly.
                with self.assertRaises(ValueError):
                    client.resolve_url("http://192.168.1.10/secret")
                st_bad, bad = client._request(
                    "POST", "/v1/resolve",
                    body=json.dumps({"url": "http://192.168.1.10/secret"}).encode(),
                    headers={"Content-Type": "application/json"}, signed=True,
                )
                self.assertEqual(st_bad, 400)
                self.assertEqual(bad["error"], "invalid_url")
                self.assertEqual(seen_urls, [])

                # Valid resolve returns sanitized whitelisted metadata only.
                st_ok, ok = client.resolve_url("https://www.bilibili.com/video/BV1xx411c7mD")
                self.assertEqual(st_ok, 200)
                self.assertTrue(ok["ok"])
                self.assertEqual(ok["title"], "示例视频")
                self.assertEqual(ok["duration_sec"], 65)
                self.assertEqual(ok["cover_url"], "https://i0.hdslb.com/cover.jpg")
                self.assertEqual(len(ok["formats"]), 2)
                self.assertEqual(ok["formats"][0]["url"], "https://cdn.example.com/1080.mp4")
                self.assertNotIn("url", ok["formats"][1])
                self.assertNotIn("cookie", ok)
                self.assertNotIn("local_path", ok)
                self.assertNotIn("private.mp4", json.dumps(ok, ensure_ascii=False))

                # Resolver error codes map to clear HTTP statuses without stack traces.
                st_unsup, unsup = client.resolve_url("https://example.com/unsupported")
                self.assertEqual(st_unsup, 422)
                self.assertEqual(unsup, {"ok": False, "error": "unsupported_site"})
                st_boom, boom = client.resolve_url("https://example.com/boom")
                self.assertEqual(st_boom, 422)
                self.assertEqual(boom, {"ok": False, "error": "resolve_failed"})
                self.assertNotIn("secret", json.dumps(boom))
                st_none, none = client.resolve_url("https://example.com/none")
                self.assertEqual(st_none, 422)
                self.assertEqual(none["error"], "resolve_failed")
                st_okf, okf = client.resolve_url("https://example.com/okfalse")
                self.assertEqual(st_okf, 422)
                self.assertEqual(okf["error"], "resolve_failed")

                # Oversized body rejected with 413.
                big = json.dumps({"url": "https://example.com/" + "a" * 20000}).encode()
                st_big, big_res = client._request(
                    "POST", "/v1/resolve", body=big,
                    headers={"Content-Type": "application/json"}, signed=True,
                )
                self.assertEqual(st_big, 413)
                self.assertEqual(big_res["error"], "invalid_body")

                # Tampered signature rejected and nonce not consumed.
                import secrets as _sec, time as _time
                nonce = _sec.token_hex(16)
                ts = str(int(_time.time()))
                body = b'{"url":"https://example.com/a"}'
                st_tamp, tamp = client._request(
                    "POST", "/v1/resolve", body=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Luma-Device": "phone_12345678",
                        "X-Luma-Ts": ts, "X-Luma-Nonce": nonce,
                        "X-Luma-Sign": "0" * 64,
                    },
                    signed=False,
                )
                self.assertEqual(st_tamp, 401)
                self.assertEqual(tamp["error"], "bad_signature")
                self.assertTrue(srv.replay_guard.check_and_record("phone_12345678", ts, nonce)[0])
            finally:
                srv.stop()

            # Server without a resolver returns 503 resolver_unavailable.
            srv2 = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=td)
            port2 = srv2.start()
            try:
                c2 = LanSyncClient("127.0.0.1", port2, device_id="phone_87654321", device_name="Phone2")
                code2 = srv2.pairing.generate_code()["code"]
                self.assertEqual(c2.pair(code2)[0], 200)
                st_nr, nr = c2.resolve_url("https://example.com/a")
                self.assertEqual(st_nr, 503)
                self.assertEqual(nr, {"ok": False, "error": "resolver_unavailable"})
            finally:
                srv2.stop()

    def test_tls_self_signed_pinning_pair_handoff_and_mismatch_rejection(self):
        import ssl
        from link_downloader.lan_sync.tls import generate_self_signed_cert, is_valid_tls_pin

        with self.assertRaises(ValueError):
            generate_self_signed_cert("8.8.8.8")
        cert = generate_self_signed_cert("127.0.0.1")
        self.assertTrue(is_valid_tls_pin(cert.fingerprint_sha256))

        with tempfile.TemporaryDirectory() as td:
            recv_dir = Path(td) / "recv"
            srv = LanSyncServer(bind_host="127.0.0.1", port=0, receive_dir=recv_dir, use_tls=True)
            port = srv.start()
            tmp_dir = srv._tls_temp_dir
            try:
                fp = srv.tls_fingerprint
                self.assertTrue(is_valid_tls_pin(fp))
                code = srv.pairing.generate_code()["code"]
                uri = srv.pairing.build_pairing_uri("127.0.0.1", port, tls_fp=fp)
                self.assertIn(f"fp={fp}", uri)

                # Invalid pin format rejected immediately at client construction.
                with self.assertRaises(ValueError):
                    LanSyncClient("127.0.0.1", port, device_id="tls_bad_1234", tls_pin_sha256="not-hex")

                # Wrong pin MUST abort TLS handshake BEFORE any HTTP request reaches server.
                wrong_fp = ("0" if fp[0] != "0" else "1") + fp[1:]
                bad_client = LanSyncClient(
                    "127.0.0.1", port, device_id="tls_evil_1234", tls_pin_sha256=wrong_fp,
                )
                with self.assertRaises(ssl.SSLError):
                    bad_client.probe()
                # Pairing code must NOT have been touched or locked.
                self.assertTrue(srv.pairing.current_code_info()["active"])

                # Exact pin succeeds over HTTPS/TLS 1.2+.
                good_client = LanSyncClient(
                    "127.0.0.1", port, device_id="tls_good_1234", device_name="TLS Phone",
                    tls_pin_sha256=fp,
                )
                st_h, health = good_client.probe()
                self.assertEqual(st_h, 200)
                self.assertTrue(health["tls"])
                self.assertIn("tls_pin", health["capabilities"])

                st_p, pres = good_client.pair(code)
                self.assertEqual(st_p, 200)
                self.assertTrue(pres["ok"])
                st_ho, ho = good_client.send_handoff(["https://www.bilibili.com/video/BV1xx411c7mD"], mode="video")
                self.assertEqual(st_ho, 202)
                self.assertEqual(ho["status"], "pending")
            finally:
                srv.stop()
            # Ephemeral cert/key directory MUST be deleted on stop().
            self.assertEqual(srv.tls_fingerprint, "")
            self.assertIsNotNone(tmp_dir)
            self.assertFalse(tmp_dir.exists())

    def test_lan_panel_qml_loads_offscreen_and_bridge_works(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QUrl, qInstallMessageHandler
        # The same test process may create QWidget previews after this QML panel.
        from PySide6.QtWidgets import QApplication
        from PySide6.QtQml import QQmlComponent, QQmlEngine
        from link_downloader.next_ui.lan_bridge import LanSyncBridge

        warnings = []
        prev = qInstallMessageHandler(lambda mode, ctx, msg: warnings.append(msg) if "warning" in str(mode).lower() or "Error" in msg else None)
        app = QApplication.instance() or QApplication([])
        try:
            with tempfile.TemporaryDirectory() as td:
                bridge = LanSyncBridge(td)
                self.assertFalse(bridge.running)
                bridge.startServer("127.0.0.1")
                self.assertTrue(bridge.running)
                self.assertTrue(bridge.tlsEnabled)
                self.assertEqual(len(bridge.tlsFingerprint), 64)
                bridge.refreshPairingCode()
                self.assertEqual(len(bridge.pairingCode), 6)
                self.assertIn(f"fp={bridge.tlsFingerprint}", bridge.pairingUri)
                bridge.stopServer()
                self.assertFalse(bridge.running)
                self.assertFalse(bridge.tlsEnabled)
                self.assertEqual(bridge.tlsFingerprint, "")

                engine = QQmlEngine()
                comp = QQmlComponent(engine, QUrl.fromLocalFile(str(Path(__file__).resolve().parents[1] / "link_downloader/next_ui/qml/LanSyncPanel.qml")))
                self.assertEqual(comp.status(), QQmlComponent.Status.Ready, comp.errorString())
                # Filter out known pre-existing ComicButton warning only.
                new_warns = [w for w in warnings if "ComicButton_QMLTYPE" not in w]
                self.assertEqual(new_warns, [])
        finally:
            qInstallMessageHandler(prev)

    def test_handoff_idempotency_status_query_and_isolation(self):
        import json as _json
        import time
        import urllib.request
        import urllib.error
        import uuid as _uuid
        from link_downloader.lan_sync.protocol import compute_signature, sha256_hex
        from link_downloader.lan_sync.server import LanSyncServer

        events = []
        with tempfile.TemporaryDirectory() as td:
            srv = LanSyncServer(
                bind_host="127.0.0.1", port=0, receive_dir=Path(td),
                on_event=lambda k, p: events.append((k, p)),
            )
            port = srv.start()
            try:
                # Pair two distinct phones via X25519
                from link_downloader.lan_sync.client import LanSyncClient
                code1 = srv.pairing.generate_code()["code"]
                c1 = LanSyncClient("127.0.0.1", port, device_id="phone_aaa111", device_name="Phone A")
                self.assertEqual(c1.pair(code1)[0], 200)
                code2 = srv.pairing.generate_code()["code"]
                c2 = LanSyncClient("127.0.0.1", port, device_id="phone_bbb222", device_name="Phone B")
                self.assertEqual(c2.pair(code2)[0], 200)

                def signed_req(client, method, path, body=b"", extra_headers=None):
                    ts = str(int(time.time()))
                    nonce = _uuid.uuid4().hex
                    sig = compute_signature(client.session_key_hex, method, path, ts, nonce, sha256_hex(body),
                                            device_id=client.device_id)
                    headers = {
                        "X-Luma-Device": client.device_id,
                        "X-Luma-Ts": ts,
                        "X-Luma-Nonce": nonce,
                        "X-Luma-Sign": sig,
                    }
                    if body:
                        headers["Content-Type"] = "application/json"
                    if extra_headers:
                        headers.update(extra_headers)
                    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body or None,
                                                 headers=headers, method=method)
                    try:
                        with urllib.request.urlopen(req, timeout=5) as r:
                            return r.status, _json.loads(r.read().decode("utf-8"))
                    except urllib.error.HTTPError as e:
                        return e.code, _json.loads(e.read().decode("utf-8"))

                payload = _json.dumps({"links": ["https://www.bilibili.com/video/BV1xx411c7mD"], "mode": "auto"}).encode("utf-8")
                st1, r1 = signed_req(c1, "POST", "/v1/handoff", payload, {"X-Luma-Request-Id": "req-idem-001"})
                self.assertEqual(st1, 202)
                self.assertEqual(r1["status"], "pending")
                hid = r1["id"]

                # Replay with identical requestId from same peer -> 200 duplicate=True, single inbox item & event
                st2, r2 = signed_req(c1, "POST", "/v1/handoff", payload, {"X-Luma-Request-Id": "req-idem-001"})
                self.assertEqual(st2, 200)
                self.assertTrue(r2.get("duplicate"))
                self.assertEqual(r2["id"], hid)
                self.assertEqual(len(srv.list_handoff_inbox()), 1)
                self.assertEqual(sum(1 for k, _ in events if k == "handoff"), 1)

                # Same requestId from a different peer is independent
                st3, r3 = signed_req(c2, "POST", "/v1/handoff", payload, {"X-Luma-Request-Id": "req-idem-001"})
                self.assertEqual(st3, 202)
                self.assertNotEqual(r3["id"], hid)
                self.assertEqual(len(srv.list_handoff_inbox()), 2)

                # Owner queries status: pending -> accepted
                sg1, g1 = signed_req(c1, "GET", f"/v1/handoff/{hid}")
                self.assertEqual(sg1, 200)
                self.assertEqual(g1["handoff"]["status"], "pending")
                self.assertEqual(g1["handoff"]["linkCount"], 1)
                self.assertNotIn("links", g1["handoff"])  # no raw URL leak

                self.assertIsNotNone(srv.resolve_handoff(hid, "accepted"))
                sg2, g2 = signed_req(c1, "GET", f"/v1/handoff/{hid}")
                self.assertEqual(sg2, 200)
                self.assertEqual(g2["handoff"]["status"], "accepted")

                # Other peer cannot read phone A's handoff status
                sg_other, _ = signed_req(c2, "GET", f"/v1/handoff/{hid}")
                self.assertEqual(sg_other, 404)

                # Revoked peer is immediately denied
                srv.pairing.revoke_device("phone_aaa111")
                sg_rev, g_rev = signed_req(c1, "GET", f"/v1/handoff/{hid}")
                self.assertEqual(sg_rev, 401)
                self.assertEqual(g_rev["error"], "unpaired_device")
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main()
