"""Offline release checks. All destructive fixtures live under an isolated temporary root."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from link_downloader import brand, diagnostics as diag, release_meta as meta
from link_downloader.update_check import check_update, validate_manifest, version_key

ROOT = Path(__file__).resolve().parents[1]


class Isolated(unittest.TestCase):
    def setUp(self):
        base = ROOT / ".tmp" / "stage7-release-20261220"
        base.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class Preflight(Isolated):
    def test_snapshot(self):
        self.assertEqual((brand.CHANNEL, brand.RELEASE_LABEL), ("preview", "未签名测试版"))
        for name, digest in meta.INPUTS.items():
            self.assertEqual(sha256((ROOT / name).read_bytes()).hexdigest(), digest)
        with patch.object(meta, "_tools"), patch.object(meta.metadata, "version", return_value=None):
            result = meta.preflight(ROOT)
        self.assertEqual(len(result["dependencies"]), 19)
        self.assertEqual(set(result["errors"]), {f"{k}:missing" for k in result["dependencies"]})

    def test_version_and_dependency_drift(self):
        with patch.object(meta, "_tools"), patch.object(meta, "VERSION", "0.0.1"), \
                patch.object(meta.metadata, "version", return_value="0"):
            errors = meta.preflight(ROOT)["errors"]
        for key in ("pyproject.toml", "uv.lock", "yt-dlp"):
            self.assertIn(key + ":version", errors)

    def test_missing_and_changed_locks_never_followed(self):
        (self.root / "engines.lock.json").write_bytes(b"[{}]")
        (self.root / "uv.lock").write_bytes(b"bad")
        result = meta.preflight(self.root)
        self.assertCountEqual(result["errors"], [
            "pyproject.toml:missing_or_unreadable", "uv.lock:sha256", "engines.lock.json:sha256"])
        self.assertFalse(result["tools"])

    def test_tool_member_drift_and_missing_archive(self):
        folder = self.root / ".tools"
        archive = folder / "downloads" / "tools.zip"
        tool = folder / "bin" / "tool.exe"
        archive.parent.mkdir(parents=True)
        tool.parent.mkdir()
        with ZipFile(archive, "w") as z:
            z.writestr("前缀/bin/tool.exe", b"sample")
        lock = self.root / "engines.lock.json"
        lock.write_text(json.dumps([dict(name=archive.name, members=["bin/tool.exe"],
                                         sha256=sha256(archive.read_bytes()).hexdigest())]))
        with patch.object(meta, "INPUTS", {lock.name: sha256(lock.read_bytes()).hexdigest()}):
            def errors():
                return meta.preflight(self.root)["errors"]
            self.assertEqual(errors(), ["tool.exe:missing_or_unreadable"])
            tool.write_bytes(b"sample")
            self.assertEqual(errors(), [])
            tool.write_bytes(b"tamper")
            self.assertEqual(errors(), ["tool.exe:sha256"])
            archive.write_bytes(b"tamper")
            self.assertEqual(errors(), ["tools.zip:sha256"])
            archive.unlink()
            self.assertEqual(errors(), ["tools.zip:missing"])


class Diagnostics(Isolated):
    def setUp(self):
        super().setUp()
        self.marker = self.root / "diagnostics/classic.running.json"
        self.previous = self.marker.with_name("classic.previous.json")
        self.secret = ("Cookie Token Authorization Bearer password "
                       "https://media.invalid/file.mp4?signature=private "
                       "C:\\Users\\example\\secret /home/example")

    def run_classic(self, callback):
        return diag.run_with_recovery(self.root, "classic", callback)

    def test_allowlist(self):
        modules = {k: dict(status="ready", count=4, errors={"timeout": 2, self.secret: 1},
                           url=self.secret) for k in ("queue", "library", "subscriptions", "extension")}
        modules["extension"].update(status=self.secret, count=True, errors={"network": self.secret})
        modules[self.secret] = {}
        try:
            raise type("PrivateException", (RuntimeError,), {})(self.secret)
        except RuntimeError as error:
            report = diag.export_diagnostics(self.root, modules, error)
        text = report.read_text(encoding="utf-8")
        for value in (*self.secret.split(), "PrivateException", str(self.root), "test_release"):
            self.assertNotIn(value, text)
        data = json.loads(text)
        self.assertEqual(data["exception"]["type"], "RuntimeError")
        self.assertTrue(data["exception"]["frames"])
        self.assertEqual(data["modules"]["library"]["errors"], {"timeout": 2})
        self.assertEqual(data["modules"]["extension"], {
            "status": "unknown", "count": None, "errors": {"network": None}})

    def test_exit_and_recovery(self):
        def fail():
            self.assertTrue(self.marker.exists())
            raise RuntimeError(self.secret)
        with self.assertRaises(RuntimeError):
            self.run_classic(fail)
        self.assertNotIn("media.invalid", self.marker.read_text())
        self.assertEqual(self.run_classic(lambda: 0), 0)
        self.assertFalse(self.marker.exists())
        summary = json.loads(self.previous.read_text())
        self.assertEqual(summary["reason"], "unclean_exit")
        self.assertEqual(summary["exception"]["type"], "RuntimeError")

    def test_corrupt_and_untrusted_marker(self):
        self.run_classic(lambda: 3)
        self.marker.write_bytes(b"{")
        self.run_classic(lambda: 1)
        self.assertEqual(json.loads(self.previous.read_text())["reason"], "invalid_marker")
        self.marker.write_text(json.dumps({"started": self.secret, "exception": {
            "type": self.secret, "frames": [[self.secret, self.secret]]}}))
        self.run_classic(lambda: 0)
        self.assertNotIn("media.invalid", self.previous.read_text())

    def test_atomic_failure_preserves_previous_marker(self):
        self.run_classic(lambda: 1)
        before = self.marker.read_bytes()
        with patch.object(diag.os, "replace", side_effect=OSError):
            self.assertEqual(self.run_classic(lambda: 0), 0)
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertFalse(self.previous.exists())
        self.assertEqual(list(self.marker.parent.iterdir()), [self.marker])

    def test_abrupt_process_exit(self):
        script = (
            "import os, sys; from pathlib import Path; "
            "from link_downloader.diagnostics import run_with_recovery; "
            "run_with_recovery(Path(sys.argv[1]), 'classic', lambda: os._exit(9))"
        )
        process = subprocess.run([sys.executable, "-B", "-c", script, str(self.root)],
                                 cwd=ROOT, timeout=20)
        self.assertEqual(process.returncode, 9)
        self.assertTrue(self.marker.exists())
        self.run_classic(lambda: 0)
        self.assertFalse(self.marker.exists())
        self.assertEqual(json.loads(self.previous.read_text())["reason"], "unclean_exit")

    def test_concurrent_launch_and_separate_entries(self):
        def nested():
            before = self.marker.read_bytes()
            self.assertEqual(self.run_classic(lambda: 0), 0)
            self.assertEqual(diag.run_with_recovery(self.root, "workbench", lambda: 0), 0)
            self.assertEqual(self.marker.read_bytes(), before)
            self.assertFalse(self.previous.exists())
            return 0
        self.run_classic(nested)
        self.assertFalse(self.marker.exists())

    def test_unwritable_folder_does_not_block_startup(self):
        (self.root / "diagnostics").write_text("occupied")
        self.assertEqual(self.run_classic(lambda: 7), 7)


class Updates(unittest.TestCase):
    manifest = dict(schema=1, version="1.0.0", notes="测试", channel="preview",
                    url="https://release.example/app.zip", size=42, sha256="a" * 64,
                    min_data_version=2, signature="unsigned")

    def test_semver_precedence(self):
        versions = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
                    "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.10"]
        keys = list(map(version_key, versions))
        self.assertEqual(keys, sorted(set(keys)))
        self.assertEqual(version_key("1.0.0+001"), version_key("1.0.0+abc"))

    def test_no_downgrade_or_incompatible_offer(self):
        for current in ("2.0.0", "1.0.0", "1.0.0+abc"):
            self.assertFalse(check_update(self.manifest, current=current, data_version=2))
        self.assertFalse(check_update(self.manifest, data_version=1))
        self.assertTrue(check_update(self.manifest, data_version=2))

    def test_all_fields_required_and_closed(self):
        for key in self.manifest:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_manifest({k: v for k, v in self.manifest.items() if k != key})
        with self.assertRaises(ValueError):
            validate_manifest(dict(self.manifest, extra=True))

    def test_invalid_fields(self):
        for key, values in dict(schema=[True, 2], version=["v1", "1.00.0", "1.0.0-01", "1.0.0+"],
                                channel=["stable", "other"], size=[True, 0, -1, 4.0],
                                notes=[" ", None], min_data_version=[False, -1],
                                signature=["verified", True], sha256=["", "f" * 63, "x" * 64]).items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    validate_manifest({**self.manifest, key: value})

    def test_url_boundaries(self):
        for url in ("http://host.example/file", "file:///file", "https:///file",
                    "https://user@host.example/file", "https://host.example/a?b=c",
                    "https://host.example/../file", "https://host.example/fi\nle",
                    "https://host.example:99999/file", "https://host.example/file#f",
                    "https://-invalid.example/file", "https://host.example\\file"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_manifest(dict(self.manifest, url=url))

    def test_stable_requires_signature_claim_and_final_version(self):
        stable = dict(self.manifest, channel="stable")
        with self.assertRaises(ValueError):
            validate_manifest(stable, channel="stable")
        stable["signature"] = "signed"
        with self.assertRaises(ValueError):
            validate_manifest(stable)
        with self.assertRaises(ValueError):
            validate_manifest(dict(stable, version="1.0.0-rc.1"), channel="stable")
        self.assertEqual(validate_manifest(stable, channel="stable").version, "1.0.0")
