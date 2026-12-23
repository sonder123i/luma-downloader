"""Offline tests for UpdaterBridge (signed manifest check, mirror pick, verify & install)."""

from __future__ import annotations

import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import DSS

from link_downloader import update_manifest
from link_downloader.next_ui.updater_bridge import UpdaterBridge


def _make_signed_manifest(key: ECC.EccKey, key_id: str, payload_bytes: bytes, *, version="0.2.0", channel="stable"):
    manifest = {
        "schemaVersion": 2,
        "channel": channel,
        "keyId": key_id,
        "version": version,
        "versionCode": update_manifest.parse_version_code(version),
        "size": len(payload_bytes),
        "sha256": hashlib.sha256(payload_bytes).hexdigest(),
        "sourceSha": "a339069",
        "publishedAt": "2026-12-23T00:00:00Z",
        "releaseNotes": "修复若干问题并优化体验",
        "forceUpdate": False,
        "mirrors": [
            {"id": "github", "name": "GitHub", "url": "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
            {"id": "gitee", "name": "Gitee 镜像", "url": "https://gitee.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
        ],
    }
    signer = DSS.new(key, "fips-186-3", encoding="der")
    manifest["signature"] = base64.b64encode(
        signer.sign(SHA256.new(update_manifest.canonical_payload_bytes(manifest)))
    ).decode("ascii")
    return manifest


class TestUpdaterBridge(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="luma-ub-test-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.key = ECC.generate(curve="P-256")
        self.keys_file = self.base / "update-keys.json"
        self.keys_file.write_text(
            json.dumps({
                "schemaVersion": 1,
                "keys": [{"keyId": "k1", "publicKeyPem": self.key.public_key().export_key(format="PEM")}],
            }),
            encoding="utf-8",
        )
        self.payload = b"fake-signed-setup-exe-content"
        self.dl_dir = self.base / "downloads"

    def test_unconfigured_keys_reports_politely_without_network(self):
        empty_keys = self.base / "empty.json"
        empty_keys.write_text('{"schemaVersion": 1, "keys": []}', encoding="utf-8")
        fetcher = MagicMock()
        bridge = UpdaterBridge(keys_path=empty_keys, fetcher=fetcher)
        self.assertFalse(bridge.check_now_sync())
        fetcher.assert_not_called()
        self.assertEqual(bridge.status, "idle")
        self.assertIn("尚未配置", bridge.message)

    def test_check_select_mirror_download_verify_and_launch(self):
        manifest = _make_signed_manifest(self.key, "k1", self.payload)
        used_urls = []

        def fake_dl(url, dest, expected_size, on_progress):
            used_urls.append(url)
            on_progress(50)
            dest.write_bytes(self.payload)
            on_progress(100)

        launcher = MagicMock()
        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=fake_dl,
            launcher=launcher,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertTrue(bridge.available)
        self.assertEqual(bridge.version, "0.2.0")
        self.assertEqual(len(bridge.mirrors), 2)

        bridge.selectMirror(1)
        self.assertEqual(bridge.selectedMirrorIndex, 1)
        self.assertTrue(bridge.download_now_sync())
        self.assertTrue(bridge.canInstall)
        self.assertIn("gitee.com", used_urls[0])

        # From a source checkout (non-hash16 dir), refuses silent replace safely.
        self.assertFalse(bridge.installUpdate())
        launcher.assert_not_called()

        # From a real hash16 install directory, launches --silent-update with relaunch=1.
        fake_install = self.base / "LumaDownloader" / "0123456789abcdef"
        fake_install.mkdir(parents=True)
        bridge._resolve_install_target = lambda app_dir=None: (fake_install.parent, self.base / "Menu")
        self.assertTrue(bridge.installUpdate())
        args = launcher.call_args.args[0]
        self.assertEqual(args[1], "--silent-update")
        self.assertEqual(args[2], str(fake_install.parent))
        self.assertEqual(args[4], "1")

    def test_corrupted_download_is_deleted_and_rejected(self):
        manifest = _make_signed_manifest(self.key, "k1", self.payload)

        def bad_dl(_url, dest, _size, _cb):
            dest.write_bytes(b"X" * len(self.payload))

        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=bad_dl,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertFalse(bridge.download_now_sync())
        self.assertFalse(bridge.canInstall)
        self.assertEqual(bridge.status, "error")
        self.assertFalse((self.dl_dir / "Luma-Setup-0.2.0.exe").exists())

    def test_up_to_date_and_bad_signature(self):
        same = _make_signed_manifest(self.key, "k1", self.payload, version="0.1.0")
        bridge = UpdaterBridge(current_version="0.1.0", keys_path=self.keys_file, fetcher=lambda _u: same)
        self.assertFalse(bridge.check_now_sync())
        self.assertEqual(bridge.status, "up_to_date")

        tampered = _make_signed_manifest(self.key, "k1", self.payload, version="0.3.0")
        tampered["releaseNotes"] = "tampered"
        bridge2 = UpdaterBridge(current_version="0.1.0", keys_path=self.keys_file, fetcher=lambda _u: tampered)
        self.assertFalse(bridge2.check_now_sync())
        self.assertEqual(bridge2.status, "error")
        self.assertFalse(bridge2.available)

    def test_manifest_fallback_on_network_error_and_fail_closed_on_tamper(self):
        manifest = _make_signed_manifest(self.key, "k1", self.payload, version="0.2.0")
        calls = []

        def flaky_fetch(url):
            calls.append(url)
            if "github.com" in url:
                raise ConnectionError("network timeout")
            return manifest

        bridge = UpdaterBridge(
            current_version="0.1.0",
            manifest_url="https://github.com/example/luma/releases/latest/download/stable.json",
            manifest_urls=["https://gitee.com/example/luma/raw/main/docs/update/stable.json"],
            keys_path=self.keys_file,
            fetcher=flaky_fetch,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertEqual(len(calls), 2)
        self.assertEqual(bridge.version, "0.2.0")
        self.assertEqual(bridge.sizeLabel, "0 KB")

        # Tampered manifest on URL #1 must fail closed and NEVER query URL #2.
        tampered = _make_signed_manifest(self.key, "k1", self.payload, version="0.3.0")
        tampered["releaseNotes"] = "evil"
        calls2 = []

        def tampered_fetch(url):
            calls2.append(url)
            return tampered if "github.com" in url else manifest

        bridge2 = UpdaterBridge(
            current_version="0.1.0",
            manifest_url="https://github.com/example/luma/releases/latest/download/stable.json",
            manifest_urls=["https://gitee.com/example/luma/raw/main/docs/update/stable.json"],
            keys_path=self.keys_file,
            fetcher=tampered_fetch,
            download_dir=self.dl_dir,
        )
        self.assertFalse(bridge2.check_now_sync())
        self.assertEqual(len(calls2), 1)
        self.assertEqual(bridge2.status, "error")

    def test_size_label_and_open_releases_https_guard(self):
        big = b"Z" * 1024
        opened = []
        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            releases_url="https://github.com/sonder123i/luma-downloader/releases",
            browser_opener=lambda u: opened.append(u),
            download_dir=self.dl_dir,
        )
        self.assertEqual(bridge.sizeLabel, "")
        self.assertTrue(bridge.openReleasesPage())
        self.assertEqual(opened, ["https://github.com/sonder123i/luma-downloader/releases"])

        insecure = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            releases_url="http://example.com/releases",
            browser_opener=lambda u: opened.append(u),
            download_dir=self.dl_dir,
        )
        self.assertFalse(insecure.openReleasesPage())
        self.assertEqual(len(opened), 1)
        self.assertIsNotNone(big)


if __name__ == "__main__":
    unittest.main()
