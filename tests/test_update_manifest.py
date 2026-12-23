"""Offline unit tests for signed update manifest verification and generation."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from Cryptodome.PublicKey import ECC

from link_downloader import update_manifest

ROOT = Path(__file__).resolve().parents[1]
MAKE_SCRIPT = ROOT / "scripts" / "make_update_manifest.py"


class TestUpdateManifest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="luma-upd-test-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.key = ECC.generate(curve="P-256")
        self.priv_path = self.base / "test-priv.pem"
        self.priv_path.write_text(self.key.export_key(format="PEM"), encoding="utf-8")
        self.pub_pem = self.key.public_key().export_key(format="PEM")
        self.trusted = {"test-key-1": self.pub_pem}
        self.artifact = self.base / "Luma-Setup.exe"
        self.artifact.write_bytes(b"synthetic-installer-payload-v1")
        self.out_json = self.base / "stable.json"

    def _sign_via_cli(self, *, version="0.2.0", channel="stable", mirrors=None, force=False):
        cmd = [
            sys.executable, str(MAKE_SCRIPT),
            "--artifact", str(self.artifact),
            "--version", version,
            "--channel", channel,
            "--key-file", str(self.priv_path),
            "--key-id", "test-key-1",
            "--notes", "新增一键升级",
            "--out", str(self.out_json),
        ]
        if force:
            cmd.append("--force-update")
        for m in (mirrors or [
            'github="GitHub Release"="https://github.com/example/luma-downloader/releases/download/v0.2.0/Luma-Setup.exe"',
            'gitee="Gitee 镜像"="https://gitee.com/example/luma-downloader/releases/download/v0.2.0/Luma-Setup.exe"',
        ]):
            cmd.extend(["--mirror", m])
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(res.returncode, 0, msg=(res.stderr or "") + "\n" + (res.stdout or ""))
        return json.loads(self.out_json.read_text(encoding="utf-8"))

    def test_valid_signed_manifest_and_artifact_roundtrip(self):
        manifest = self._sign_via_cli()
        info = update_manifest.verify_manifest(
            manifest, self.trusted, current_version_code=100, expected_channel="stable"
        )
        self.assertEqual(info.version, "0.2.0")
        self.assertEqual(info.version_code, 200)
        self.assertEqual(len(info.mirrors), 2)
        self.assertEqual(info.mirrors[0].id, "github")
        self.assertEqual(info.mirrors[1].id, "gitee")
        update_manifest.verify_artifact_file(self.artifact, info)

    def test_rejects_tampered_payload_and_bad_signature(self):
        manifest = self._sign_via_cli()
        tampered = dict(manifest, releaseNotes="被篡改的说明")
        with self.assertRaises(update_manifest.ManifestError):
            update_manifest.verify_manifest(tampered, self.trusted, current_version_code=0)
        bad_sig = dict(manifest, signature="AAAA")
        with self.assertRaises(update_manifest.ManifestError):
            update_manifest.verify_manifest(bad_sig, self.trusted, current_version_code=0)
        with self.assertRaises(update_manifest.ManifestError):
            update_manifest.verify_manifest(manifest, {"other-key": self.pub_pem}, current_version_code=0)

    def test_rejects_downgrade_and_channel_mismatch(self):
        manifest = self._sign_via_cli(version="0.2.0", channel="test")
        with self.assertRaises(update_manifest.ManifestError):
            update_manifest.verify_manifest(manifest, self.trusted, current_version_code=200)
        with self.assertRaises(update_manifest.ManifestError):
            update_manifest.verify_manifest(manifest, self.trusted, current_version_code=0, expected_channel="stable")

    def test_rejects_insecure_or_loopback_mirror_urls(self):
        for bad_url in (
            "http://example.com/Luma-Setup.exe",
            "https://127.0.0.1/Luma-Setup.exe",
            "https://user:pass@example.com/Luma-Setup.exe",
            "https://192.168.1.10/Luma-Setup.exe",
        ):
            with self.subTest(url=bad_url):
                cmd = [
                    sys.executable, str(MAKE_SCRIPT),
                    "--artifact", str(self.artifact),
                    "--version", "0.2.0",
                    "--key-file", str(self.priv_path),
                    "--key-id", "test-key-1",
                    "--mirror", f'bad="Bad"="{bad_url}"',
                    "--out", str(self.out_json),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
                self.assertNotEqual(res.returncode, 0, msg=f"Should reject {bad_url}")

    def test_verify_artifact_catches_sha256_mismatch(self):
        manifest = self._sign_via_cli()
        info = update_manifest.verify_manifest(manifest, self.trusted, current_version_code=0)
        corrupted = self.base / "bad.exe"
        corrupted.write_bytes(b"X" * self.artifact.stat().st_size)
        with self.assertRaises(update_manifest.ManifestError):
            update_manifest.verify_artifact_file(corrupted, info)

    def test_generate_key_pair_refuses_inside_repo(self):
        inside = ROOT / ".tmp" / "should-refuse-key"
        res = subprocess.run(
            [sys.executable, str(MAKE_SCRIPT), "--generate-key-pair", str(inside)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse(inside.exists())


if __name__ == "__main__":
    unittest.main()
