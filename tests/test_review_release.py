"""Offline regressions for review items E1, E2 and D4.

All fixtures are synthetic and disposable under ``.tmp/review-release``:
no real engine binaries, installed packages, existing portable archives or
user data are modified, and no network or bundled program is executed.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_portable as bp  # noqa: E402
import verify_portable as vp  # noqa: E402
from link_downloader import bilibili_login as bl  # noqa: E402
from link_downloader import release_meta as meta  # noqa: E402

BASE = ROOT / ".tmp" / "review-release"


def scratch_dir(test):
    BASE.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.TemporaryDirectory(dir=BASE, prefix="test-")
    test.addCleanup(tmp.cleanup)
    return Path(tmp.name)


def sha(data):
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------
# D4: independent session stores sharing one directory
# --------------------------------------------------------------------------

class _XorProtector:
    def protect(self, data):
        return b"P1" + bytes(byte ^ 0x5A for byte in data)

    def unprotect(self, blob):
        if not blob.startswith(b"P1"):
            raise ValueError("not synthetic protected data")
        return bytes(byte ^ 0x5A for byte in blob[2:])


class _SlowProtector(_XorProtector):
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def protect(self, data):
        self.entered.set()
        if not self.release.wait(8):
            raise RuntimeError("test protector was never released")
        return super().protect(data)


def _session(marker):
    return bl.BilibiliSession(
        cookies=(
            bl.SessionCookie(name="SESSDATA", value=marker, domain=".bilibili.com"),
            bl.SessionCookie(name="bili_jct", value="csrf-" + marker, domain=".bilibili.com"),
        ),
        saved_at=time.time(),
    )


def _marker(store):
    session = store.load()
    return session.cookie_value("SESSDATA") if session else None


class SessionStoreOrderingTest(unittest.TestCase):
    def test_two_stores_use_distinct_temp_files_and_both_save(self):
        directory = scratch_dir(self)
        first = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        second = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        staged = []
        original_replace = bl.os.replace

        def record_replace(src, dst):
            staged.append(Path(src).name)
            return original_replace(src, dst)

        with mock.patch.object(bl.os, "replace", side_effect=record_replace):
            first.save(_session("first-session"))
            second.save(_session("second-session"))
        self.assertEqual(len(staged), 2)
        self.assertNotEqual(staged[0], staged[1])
        self.assertTrue(all(name.endswith(".tmp") for name in staged))
        self.assertEqual(_marker(first), "second-session")
        self.assertEqual([path.name for path in directory.iterdir()],
                         [bl.SESSION_FILE])

    def test_concurrent_saves_from_two_stores_never_collide(self):
        directory = scratch_dir(self)
        stores = [
            bl.SessionStore(directory=str(directory), protector=_XorProtector()),
            bl.SessionStore(directory=str(directory), protector=_XorProtector()),
        ]
        errors = []
        barrier = threading.Barrier(2)

        def worker(index):
            barrier.wait(5)
            try:
                for round_number in range(15):
                    stores[index].save(_session(f"store-{index}-{round_number}"))
            except Exception as error:  # noqa: BLE001
                errors.append(repr(error))

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertEqual(errors, [])
        self.assertIn(_marker(stores[0]), {"store-0-14", "store-1-14"})
        leftovers = [path.name for path in directory.iterdir() if path.name != bl.SESSION_FILE]
        self.assertEqual(leftovers, [])

    def test_slow_save_started_before_clear_cannot_resurrect_session(self):
        directory = scratch_dir(self)
        protector = _SlowProtector()
        slow = bl.SessionStore(directory=str(directory), protector=protector)
        other = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        outcome = {}

        def old_save():
            try:
                slow.save(_session("old-session"))
                outcome["result"] = "saved"
            except bl.SessionStoreError as error:
                outcome["result"] = f"error: {error}"

        thread = threading.Thread(target=old_save)
        thread.start()
        self.assertTrue(protector.entered.wait(8))
        other.clear()
        protector.release.set()
        thread.join(10)
        self.assertTrue(outcome["result"].startswith("error:"))
        self.assertIsNone(other.load())
        self.assertEqual(list(directory.iterdir()), [])
        # A confirmation that starts after clear() is still saved normally.
        other.save(_session("new-session"))
        self.assertEqual(_marker(slow), "new-session")

    def test_save_that_reaches_clear_first_keeps_old_session_then_clear_wins(self):
        directory = scratch_dir(self)
        first = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        second = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        first.save(_session("first-session"))
        second.clear()
        self.assertIsNone(first.load())
        first.save(_session("second-session"))
        self.assertEqual(_marker(second), "second-session")

    def test_clear_removes_legacy_and_per_write_temp_files(self):
        directory = scratch_dir(self)
        store = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        store.save(_session("session"))
        legacy = directory / (bl.SESSION_FILE + ".tmp")
        orphan = directory / f"{bl.SESSION_FILE}.1234-deadbeef.tmp"
        unrelated = directory / "other.bin"
        legacy.write_bytes(b"legacy")
        orphan.write_bytes(b"orphan")
        unrelated.write_bytes(b"keep")
        store.clear()
        self.assertFalse(legacy.exists())
        self.assertFalse(orphan.exists())
        self.assertTrue(unrelated.is_file())
        self.assertFalse(store.path.exists())

    def test_existing_session_file_format_still_loads(self):
        directory = scratch_dir(self)
        store = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        store.save(_session("compat-session"))
        # A file written by the previous implementation: magic + protected JSON.
        legacy_marker = "legacy" + "-session"
        payload = {"version": bl.SESSION_VERSION, "saved_at": time.time(), "cookies": [{
            "name": "SESSDATA", "value": legacy_marker, "domain": ".bilibili.com",
            "path": "/", "secure": True, "expires": None}]}
        blob = bl.SESSION_MAGIC + _XorProtector().protect(
            json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        store.path.write_bytes(blob)
        self.assertEqual(_marker(store), legacy_marker)
        self.assertEqual(store.status(), "valid")


# --------------------------------------------------------------------------
# E1: build input validation before touching existing outputs
# --------------------------------------------------------------------------

def _make_runtime(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("python.exe", "pythonw.exe", "python312.dll"):
        (directory / name).write_bytes(b"synthetic runtime placeholder")
    return directory


def _make_site_packages(directory, packages=(("demo-pkg", "1.0.0"),)):
    directory.mkdir(parents=True, exist_ok=True)
    for name, version in packages:
        dist = directory / f"{name.replace('-', '_')}-{version}.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    return directory


def _uv_lock(packages=(("demo-pkg", "1.0.0"),)):
    rows = ['version = 1', '', '[[package]]', 'name = "link-download-desktop"',
            f'version = "{meta.VERSION}"', '']
    for name, version in packages:
        rows += ['[[package]]', f'name = "{name}"', f'version = "{version}"', '']
    return "\n".join(rows)


class BuildInputFixture:
    """Synthetic checkout root mirroring the layout build_portable reads."""

    def __init__(self, test, *, packages=(("demo-pkg", "1.0.0"),)):
        self.root = scratch_dir(test)
        for relative in ("link_downloader", "extension", ".tools/downloads",
                         ".tools/bin", "site-packages"):
            (self.root / relative).mkdir(parents=True, exist_ok=True)
        (self.root / "link_downloader" / "__init__.py").write_text("", encoding="utf-8")
        (self.root / "extension" / "manifest.json").write_text("{}", encoding="utf-8")
        (self.root / "pyproject.toml").write_text(
            f'[project]\nname = "link-download-desktop"\nversion = "{meta.VERSION}"\n', encoding="utf-8")
        (self.root / "uv.lock").write_text(_uv_lock(packages), encoding="utf-8")
        (self.root / ".python-version").write_text("3.12.16\n", encoding="utf-8")
        self.python_dir = _make_runtime(
            self.root / ".tools/python/cpython-3.12.16-windows-x86_64-none")
        self.site_packages = _make_site_packages(self.root / "site-packages", packages)
        self.bin_dir = self.root / ".tools/bin"
        self.archive = self.root / ".tools/downloads/tools.zip"
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("bin/tool.exe", b"good-engine")
        self.lock = self.root / "engines.lock.json"
        self.lock.write_text(json.dumps([{
            "name": "tools.zip",
            "url": "https://example.invalid/tools.zip",
            "sha256": sha(self.archive.read_bytes()),
            "members": ["bin/tool.exe"],
        }]), encoding="utf-8")
        (self.bin_dir / "tool.exe").write_bytes(b"good-engine")
        self.inputs = {name: sha((self.root / name).read_bytes())
                       for name in ("pyproject.toml", "uv.lock", "engines.lock.json")}
        self.runtime_info = {"version": "3.12.16",
                             "build": self.python_dir.name, "actual": "3.12.16"}

    def patches(self):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(bp, "ROOT", self.root))
        stack.enter_context(mock.patch.object(meta, "INPUTS", self.inputs))
        stack.enter_context(mock.patch.object(
            meta, "verify_runtime", return_value=(self.runtime_info, [])))
        return stack

    def validate(self, **kwargs):
        return bp.validate_build_inputs(
            kwargs.pop("python_dir", self.python_dir),
            kwargs.pop("site_packages", self.site_packages),
            kwargs.pop("bin_dir", self.bin_dir),
            **kwargs,
        )


class BuildInputValidationTest(unittest.TestCase):
    def test_valid_fixture_passes_and_reports_selected_inputs(self):
        fixture = BuildInputFixture(self)
        with fixture.patches():
            result = fixture.validate()
        self.assertEqual(result["python"]["actual"], "3.12.16")
        self.assertEqual(result["dependencies"], {
            "demo-pkg": {"locked": "1.0.0", "installed": "1.0.0"}})
        self.assertIsNone(result["channels"])

    def test_selected_site_packages_are_checked_not_current_interpreter(self):
        fixture = BuildInputFixture(self, packages=(("demo-pkg", "1.0.0"), ("other-pkg", "2.0.0")))
        shutil.rmtree(fixture.site_packages)
        _make_site_packages(fixture.site_packages, packages=(("demo-pkg", "0.9.0"),))
        with fixture.patches(), self.assertRaises(SystemExit) as caught:
            fixture.validate()
        message = str(caught.exception)
        self.assertIn("demo-pkg:version", message)
        self.assertIn("other-pkg:missing", message)

    def test_missing_site_packages_directory_fails(self):
        fixture = BuildInputFixture(self)
        shutil.rmtree(fixture.site_packages)
        with fixture.patches(), self.assertRaises(SystemExit) as caught:
            fixture.validate()
        self.assertIn("site-packages:missing_directory", str(caught.exception))

    def test_selected_runtime_is_checked_by_verify_runtime(self):
        fixture = BuildInputFixture(self)
        broken = scratch_dir(self) / "cpython-3.12.16-windows-x86_64-none"
        broken.mkdir()
        (broken / "python.exe").write_bytes(b"not a real executable")
        info, errors = meta.verify_runtime(broken, "3.12.16")
        self.assertIn("python:missing_pythonw", errors)
        self.assertIn("python:missing_python312.dll", errors)
        self.assertIn("python:unreadable", errors)
        self.assertIsNone(info["actual"])

    def test_real_locked_runtime_directory_passes(self):
        python_dir = ROOT / ".tools/python/cpython-3.12.16-windows-x86_64-none"
        if not (python_dir / "python.exe").is_file():
            self.skipTest("bundled CPython directory not present")
        expected = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
        info, errors = meta.verify_runtime(python_dir, expected)
        self.assertEqual(errors, [])
        self.assertEqual(info["actual"], expected)

    def test_runtime_version_drift_is_reported(self):
        python_dir = ROOT / ".tools/python/cpython-3.12.16-windows-x86_64-none"
        if not (python_dir / "python.exe").is_file():
            self.skipTest("bundled CPython directory not present")
        info, errors = meta.verify_runtime(python_dir, "3.12.99")
        self.assertEqual(info["actual"], "3.12.16")
        self.assertIn("python:version_3.12.16", errors)

    def test_engine_mismatch_archive_drift_and_missing_archive(self):
        fixture = BuildInputFixture(self)
        with fixture.patches():
            self.assertEqual(bp.engine_records(fixture.lock, fixture.bin_dir)[1][0]["sha256"],
                             sha(b"good-engine"))
            (fixture.bin_dir / "tool.exe").write_bytes(b"tampered-engine")
            with self.assertRaises(SystemExit) as caught:
                bp.engine_records(fixture.lock, fixture.bin_dir)
            self.assertIn("tool.exe:sha256", str(caught.exception))
            with self.assertRaises(SystemExit) as caught:
                fixture.validate()
            self.assertIn("tool.exe:sha256", str(caught.exception))
            (fixture.bin_dir / "tool.exe").write_bytes(b"good-engine")
            fixture.archive.write_bytes(b"tampered-archive")
            with self.assertRaises(SystemExit) as caught:
                fixture.validate()
            self.assertIn("tools.zip:sha256", str(caught.exception))
            fixture.archive.unlink()
            with self.assertRaises(SystemExit) as caught:
                fixture.validate()
            self.assertIn("tools.zip:missing", str(caught.exception))

    def test_optional_channels_partial_or_mismatched_fails(self):
        fixture = BuildInputFixture(self)
        channels = fixture.root / ".tools/channels"
        channels.mkdir(parents=True)
        nupkg = fixture.root / ".tools/downloads" / bp.CHANNELS_NUPKG
        members = {
            "lib/net462/Microsoft.Web.WebView2.Core.dll": b"core-dll",
            "lib/net462/Microsoft.Web.WebView2.WinForms.dll": b"forms-dll",
            "runtimes/win-x64/native/WebView2Loader.dll": b"loader-dll",
            "LICENSE.txt": b"licence",
            "NOTICE.txt": b"notice",
        }
        with zipfile.ZipFile(nupkg, "w") as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        for name, data in (("LumaChannels.exe", b"MZchannels"), ("LumaSites.exe", b"MZsites"),
                           ("Microsoft.Web.WebView2.Core.dll", b"core-dll"),
                           ("Microsoft.Web.WebView2.WinForms.dll", b"forms-dll"),
                           ("WebView2Loader.dll", b"loader-dll"),
                           ("LICENSE.txt", b"licence"), ("NOTICE.txt", b"notice")):
            (channels / name).write_bytes(data)
        with fixture.patches(), mock.patch.object(bp, "CHANNELS_NUPKG_SHA256", sha(nupkg.read_bytes())):
            self.assertEqual(fixture.validate(include_next_ui=True)["channels"], channels)
            # Optional component absent is fine when not requested.
            self.assertIsNone(fixture.validate(include_next_ui=False)["channels"])
            (channels / "WebView2Loader.dll").write_bytes(b"tampered")
            with self.assertRaises(SystemExit) as caught:
                fixture.validate(include_next_ui=True)
            self.assertIn("channels:WebView2Loader.dll:sha256", str(caught.exception))
            (channels / "WebView2Loader.dll").write_bytes(b"loader-dll")
            (channels / "LumaSites.exe").unlink()
            with self.assertRaises(SystemExit) as caught:
                fixture.validate(include_next_ui=True)
            self.assertIn("channels:missing_files:LumaSites.exe", str(caught.exception))
            (channels / "LumaSites.exe").write_bytes(b"not-a-pe")
            with self.assertRaises(SystemExit) as caught:
                fixture.validate(include_next_ui=True)
            self.assertIn("channels:LumaSites.exe:not_pe", str(caught.exception))
            nupkg.write_bytes(b"tampered-nupkg")
            with self.assertRaises(SystemExit) as caught:
                fixture.validate(include_next_ui=True)
            self.assertIn(f"channels:{bp.CHANNELS_NUPKG}:sha256", str(caught.exception))

    def test_bad_inputs_never_replace_existing_accepted_output(self):
        fixture = BuildInputFixture(self)
        out = scratch_dir(self) / "out"
        stage = out / f"LumaDownloader-{meta.VERSION}-win64-portable"
        stage.mkdir(parents=True)
        (stage / "accepted.txt").write_text("accepted package", encoding="utf-8")
        archive = out / f"LumaDownloader-{meta.VERSION}-win64-portable.zip"
        archive.write_bytes(b"ACCEPTED-ZIP")
        (fixture.bin_dir / "tool.exe").write_bytes(b"tampered-engine")
        with fixture.patches(), self.assertRaises(SystemExit):
            bp.build(out, fixture.python_dir, fixture.site_packages, fixture.bin_dir)
        self.assertEqual((stage / "accepted.txt").read_text(encoding="utf-8"),
                         "accepted package")
        self.assertEqual(archive.read_bytes(), b"ACCEPTED-ZIP")
        self.assertEqual(sorted(path.name for path in out.iterdir()),
                         [stage.name, archive.name])

    def test_successful_build_records_verified_runtime_and_engine_hashes(self):
        fixture = BuildInputFixture(self)
        out = scratch_dir(self) / "out"
        channels = fixture.root / ".tools/channels"
        channels.mkdir(parents=True)
        nupkg = fixture.root / ".tools/downloads" / bp.CHANNELS_NUPKG
        with zipfile.ZipFile(nupkg, "w") as archive:
            archive.writestr("lib/net462/Microsoft.Web.WebView2.Core.dll", b"core-dll")
            archive.writestr("lib/net462/Microsoft.Web.WebView2.WinForms.dll", b"forms-dll")
            archive.writestr("runtimes/win-x64/native/WebView2Loader.dll", b"loader-dll")
            archive.writestr("LICENSE.txt", b"licence")
            archive.writestr("NOTICE.txt", b"notice")
        for name, data in (("LumaChannels.exe", b"MZchannels"), ("LumaSites.exe", b"MZsites"),
                           ("Microsoft.Web.WebView2.Core.dll", b"core-dll"),
                           ("Microsoft.Web.WebView2.WinForms.dll", b"forms-dll"),
                           ("WebView2Loader.dll", b"loader-dll"),
                           ("LICENSE.txt", b"licence"), ("NOTICE.txt", b"notice")):
            (channels / name).write_bytes(data)
        with fixture.patches(), \
                mock.patch.object(bp, "CHANNELS_NUPKG_SHA256", sha(nupkg.read_bytes())), \
                contextlib.redirect_stdout(io.StringIO()):
            result = bp.build(out, fixture.python_dir, fixture.site_packages, fixture.bin_dir,
                              include_next_ui=True)
        stage = Path(result["tree"])
        manifest = json.loads((stage / "build-info.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["python"]["actual"], "3.12.16")
        self.assertEqual(manifest["engines"][0]["sha256"], sha(b"good-engine"))
        self.assertEqual(manifest["engines"][0]["bytes"], len(b"good-engine"))
        self.assertEqual(manifest["packages"], {"demo-pkg": "1.0.0"})
        self.assertTrue((stage / ".tools/channels/LumaChannels.exe").is_file())
        self.assertTrue((stage / ".tools/bin/tool.exe").is_file())
        self.assertTrue(Path(result["zip"]).is_file())


class VerifiedBaseTest(unittest.TestCase):
    def make_base(self, *, tamper_engine=None, lock_override=None, manifest_mutator=None,
                  lock_path=None):
        root = scratch_dir(self) / "base-root"
        base = root / "LumaDownloader-0.0.0-win64-portable"
        base.mkdir(parents=True)
        lock_bytes = Path(lock_path or (ROOT / "engines.lock.json")).read_bytes()
        if lock_override is not None:
            lock_bytes = lock_override
        (base / "engines.lock.json").write_bytes(lock_bytes)
        entries = json.loads(lock_bytes)
        engines = []
        for archive in entries:
            for member in archive["members"]:
                name = Path(member).name
                data = f"synthetic-{name}".encode()
                (base / ".tools/bin").mkdir(parents=True, exist_ok=True)
                (base / ".tools/bin" / name).write_bytes(data)
                engines.append({
                    "file": name, "bytes": len(data), "sha256": sha(data),
                    "archive": archive["name"], "archive_sha256": archive["sha256"],
                    "url": archive["url"], "version_hint": archive["name"],
                })
        manifest = {"engines": engines}
        if manifest_mutator is not None:
            manifest_mutator(manifest)
        (base / "build-info.json").write_text(json.dumps(manifest), encoding="utf-8")
        (base / "third_party").mkdir(parents=True, exist_ok=True)
        (base / "third_party/ffmpeg-LICENSE.txt").write_bytes(b"licence-text")
        if tamper_engine:
            (base / ".tools/bin" / tamper_engine).write_bytes(b"tampered")
        archive = root / "base.zip"
        with zipfile.ZipFile(archive, "w") as package:
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    package.write(path, path.relative_to(root).as_posix())
        return archive, sha(archive.read_bytes())

    def restore(self, archive, digest, target, *, root=None):
        patches = [mock.patch.object(bp, "VERIFIED_BASE_ZIP_SHA256", digest),
                   mock.patch.object(bp, "VERIFIED_BASE_ROOT",
                                     "LumaDownloader-0.0.0-win64-portable/")]
        if root is not None:
            patches.append(mock.patch.object(bp, "ROOT", root))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return bp.restore_engines(archive, target)

    def test_restores_verified_records_and_rejects_tampering(self):
        archive, digest = self.make_base()
        target = scratch_dir(self)
        licence, records = self.restore(archive, digest, target)
        self.assertEqual(licence, b"licence-text")
        self.assertEqual(len(records), 11)
        self.assertTrue(all(len(record["sha256"]) == 64 for record in records.values()))

        wrong_digest = scratch_dir(self)
        with self.assertRaises(SystemExit) as caught:
            self.restore(archive, "0" * 64, wrong_digest)
        self.assertIn("differs from portable-build-report.md", str(caught.exception))

        tampered, tampered_digest = self.make_base(tamper_engine="pan-engine.exe")
        with self.assertRaises(SystemExit) as caught:
            self.restore(tampered, tampered_digest, scratch_dir(self))
        self.assertIn("Base engine hash mismatch: pan-engine.exe", str(caught.exception))

        other_lock, other_digest = self.make_base(lock_override=b"[]")
        with self.assertRaises(SystemExit) as caught:
            self.restore(other_lock, other_digest, scratch_dir(self))
        self.assertIn("Base engine lock differs from this checkout", str(caught.exception))
        def drop_record(manifest):
            manifest["engines"] = manifest["engines"][1:]

        missing, missing_digest = self.make_base(manifest_mutator=drop_record)
        with self.assertRaises(SystemExit) as caught:
            self.restore(missing, missing_digest, scratch_dir(self))
        self.assertIn("Base engine manifest does not match the lock", str(caught.exception))

        def wrong_archive(manifest):
            manifest["engines"][0]["archive"] = "other.zip"

        wrong, wrong_digest = self.make_base(manifest_mutator=wrong_archive)
        with self.assertRaises(SystemExit) as caught:
            self.restore(wrong, wrong_digest, scratch_dir(self))
        self.assertIn("Base engine record differs from this checkout", str(caught.exception))

    def test_verified_base_records_are_enforced_before_output(self):
        fixture = BuildInputFixture(self)
        archive, digest = self.make_base(lock_path=fixture.lock)
        target = scratch_dir(self)
        licence, records = self.restore(archive, digest, target, root=fixture.root)
        self.assertEqual(records["tool.exe"], {"bytes": len(b"synthetic-tool.exe"),
                                               "sha256": sha(b"synthetic-tool.exe")})
        out = scratch_dir(self) / "out"
        stage = out / f"LumaDownloader-{meta.VERSION}-win64-portable"
        stage.mkdir(parents=True)
        (stage / "accepted.txt").write_text("accepted", encoding="utf-8")
        with fixture.patches(), contextlib.redirect_stdout(io.StringIO()):
            result = bp.build(out, fixture.python_dir, fixture.site_packages, target,
                              base_license=licence, base_records=records)
        self.assertTrue(Path(result["tree"]).is_dir())
        self.assertTrue((Path(result["tree"]) / "third_party/ffmpeg-LICENSE.txt").is_file())
        # A base record mismatch is refused and leaves a fresh accepted marker.
        other = scratch_dir(self) / "out2"
        accepted = other / f"LumaDownloader-{meta.VERSION}-win64-portable"
        accepted.mkdir(parents=True)
        (accepted / "accepted.txt").write_text("keep", encoding="utf-8")
        bad_records = dict(records)
        first = next(iter(bad_records))
        bad_records[first] = dict(bad_records[first], sha256="0" * 64)
        with fixture.patches(), self.assertRaises(SystemExit):
            bp.build(other, fixture.python_dir, fixture.site_packages, target,
                     base_license=licence, base_records=bad_records)
        self.assertEqual((accepted / "accepted.txt").read_text(encoding="utf-8"), "keep")
        with fixture.patches(), self.assertRaises(SystemExit):
            bp.build(other, fixture.python_dir, fixture.site_packages, target,
                     base_license=licence)
        self.assertEqual((accepted / "accepted.txt").read_text(encoding="utf-8"), "keep")


# --------------------------------------------------------------------------
# E2: verifier inventory, duplicates, path boundaries and fail-before-run
# --------------------------------------------------------------------------

def _write_bundle(root, files):
    root.mkdir(parents=True, exist_ok=True)
    lines = []
    for relative, data in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        lines.append(f"{sha(data)}  {relative}")
    (root / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


class ManifestVerificationTest(unittest.TestCase):
    def test_complete_clean_bundle_passes(self):
        root = _write_bundle(scratch_dir(self) / "bundle", {
            "a.txt": b"hello", "sub/b.txt": b"world"})
        self.assertEqual(vp.verify_sums(root), 2)

    def test_unlisted_file_missing_file_and_hash_mismatch_fail(self):
        root = _write_bundle(scratch_dir(self) / "bundle", {"a.txt": b"hello"})
        (root / "extra.txt").write_bytes(b"unlisted")
        with self.assertRaises(RuntimeError) as caught:
            vp.verify_sums(root)
        self.assertIn("file not listed", str(caught.exception))
        (root / "extra.txt").unlink()
        (root / "a.txt").write_bytes(b"changed")
        with self.assertRaises(RuntimeError) as caught:
            vp.verify_sums(root)
        self.assertIn("differ from SHA256SUMS.txt", str(caught.exception))
        (root / "a.txt").unlink()
        with self.assertRaises(RuntimeError) as caught:
            vp.verify_sums(root)
        self.assertIn("missing or non-regular file", str(caught.exception))

    def test_duplicate_and_malformed_manifest_lines_fail(self):
        root = scratch_dir(self) / "bundle"
        root.mkdir()
        (root / "a.txt").write_bytes(b"hello")
        digest = sha(b"hello")
        cases = {
            "duplicate": f"{digest}  a.txt\n{digest}  a.txt\n",
            "case duplicate": f"{digest}  a.txt\n{digest}  A.TXT\n",
            "malformed": f"{digest} a.txt\n",
            "short digest": f"{'0' * 63}  a.txt\n",
            "uppercase digest": f"{digest.upper()}  a.txt\n",
            "lists itself": f"{digest}  a.txt\n{digest}  SHA256SUMS.txt\n",
        }
        for label, text in cases.items():
            with self.subTest(label=label):
                (root / "SHA256SUMS.txt").write_text(text, encoding="utf-8")
                with self.assertRaises(RuntimeError):
                    vp.verify_sums(root)

    def test_path_boundaries_are_rejected(self):
        outside = scratch_dir(self)
        (outside / "secret.txt").write_bytes(b"outside")
        root = scratch_dir(self) / "bundle"
        root.mkdir()
        (root / "a.txt").write_bytes(b"hello")
        digest = sha(b"hello")
        for label, relative in {
            "parent": "../secret.txt",
            "nested parent": "sub/../../secret.txt",
            "absolute": "/a.txt",
            "drive": "C:/a.txt",
            "backslash": "sub\\a.txt",
            "double slash": "sub//a.txt",
            "current": "./a.txt",
        }.items():
            with self.subTest(label=label):
                (root / "SHA256SUMS.txt").write_text(
                    f"{digest}  a.txt\n{digest}  {relative}\n", encoding="utf-8")
                with self.assertRaises(RuntimeError):
                    vp.verify_sums(root)

    def test_zip_member_names_are_checked_before_extraction(self):
        work = scratch_dir(self)
        bad_entries = {
            "traversal": ["../evil.txt", "root/a.txt"],
            "absolute": ["/evil.txt", "root/a.txt"],
            "drive": ["C:/evil.txt", "root/a.txt"],
            "duplicate": ["root/a.txt", "root/a.txt"],
            "case collision": ["root/a.txt", "root/A.txt"],
        }
        for label, names in bad_entries.items():
            with self.subTest(label=label):
                archive = work / f"{label.replace(' ', '-')}.zip"
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    with zipfile.ZipFile(archive, "w") as package:
                        for name in names:
                            package.writestr(name, b"x")
                self.assertTrue(vp.validate_zip_members(archive))
        # zipfile rewrites backslashes to slashes on Windows, so the manifest
        # path check is exercised directly for that case.
        self.assertEqual(vp.manifest_path_problem("root\\evil.txt"), "backslash in path")
        self.assertEqual(vp.manifest_path_problem("root//evil.txt"), "empty, current or parent segment")
        clean = work / "clean.zip"
        with zipfile.ZipFile(clean, "w") as package:
            package.writestr("root/a.txt", b"x")
        self.assertEqual(vp.validate_zip_members(clean), [])


class VerifierGateTest(unittest.TestCase):
    def setUp(self):
        self.work = scratch_dir(self)
        self.before_failures = list(vp.FAILURES)
        self.before_blocked = list(vp.BLOCKED)
        vp.FAILURES.clear()
        vp.BLOCKED.clear()
        self.addCleanup(self.restore_state)

    def restore_state(self):
        vp.FAILURES[:] = self.before_failures
        vp.BLOCKED[:] = self.before_blocked

    def make_zip(self, files, *, extra_lines=None):
        path = self.work / "bundle.zip"
        top = "LumaDownloader-0.0.0-win64-portable/"
        with zipfile.ZipFile(path, "w") as package:
            for relative, data in files.items():
                package.writestr(top + relative, data)
            manifest = "".join(f"{sha(data)}  {relative}\n" for relative, data in files.items())
            package.writestr(top + "SHA256SUMS.txt", (extra_lines or manifest))
        return path

    def run_main(self, zip_path, *, spies):
        called = []

        def spy_run(command, **kwargs):
            called.append([str(part) for part in command])

            class Result:
                returncode = 1
                stdout = ""
                stderr = "spy executor"

            return Result()

        def spy(name):
            def record(*args, **kwargs):
                called.append([name])
            return record

        class DummyServer:
            def shutdown(self):
                pass

        class DummyThread:
            def join(self):
                pass

        patches = [mock.patch.object(vp, "run", side_effect=spy_run),
                   mock.patch.object(vp, "start_fixture",
                                     return_value=(DummyServer(), DummyThread(), None, None))]
        for name in ("check_static", "check_manifest", "check_no_user_data",
                     "check_check_launch", "check_runtime", "check_import_origin",
                     "check_engines", "check_worker", "check_gui", "check_workbench",
                     "check_pan123_suite", "check_media", "check_reopen",
                     "check_launchers"):
            patches.append(mock.patch.object(vp, name, side_effect=spy(name)))
        stream = io.StringIO()
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            with contextlib.redirect_stdout(stream):
                code = vp.main(["--zip", str(zip_path), "--work", str(self.work / "verify")])
        return code, called, stream.getvalue()

    def test_hash_mismatch_stops_before_any_bundled_program(self):
        zip_path = self.make_zip({"a.txt": b"hello"}, extra_lines=f"{'0' * 64}  a.txt\n")
        code, called, output = self.run_main(zip_path, spies=True)
        self.assertEqual(code, 1)
        self.assertEqual(called, [])
        self.assertIn("[FAIL] SHA256SUMS.txt", output)
        self.assertIn("no bundled program was started", output)
        report = json.loads((self.work / "verify" / "verify-report.json").read_text(encoding="utf-8"))
        self.assertIn("SHA256SUMS.txt", report["failures"])
        self.assertIn("a.txt", report["failures"][0] + output)

    def test_extra_unlisted_file_stops_before_any_bundled_program(self):
        path = self.work / "bundle.zip"
        top = "LumaDownloader-0.0.0-win64-portable/"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr(top + "a.txt", b"hello")
            package.writestr(top + "extra.txt", b"unlisted")
            package.writestr(top + "SHA256SUMS.txt", f"{sha(b'hello')}  a.txt\n")
        code, called, output = self.run_main(path, spies=True)
        self.assertEqual(code, 1)
        self.assertEqual(called, [])
        self.assertIn("extra.txt", output)

    def test_manifest_path_traversal_stops_before_any_bundled_program(self):
        zip_path = self.make_zip(
            {"a.txt": b"hello"},
            extra_lines=f"{sha(b'hello')}  a.txt\n{sha(b'hello')}  ../outside.txt\n")
        code, called, output = self.run_main(zip_path, spies=True)
        self.assertEqual(code, 1)
        self.assertEqual(called, [])
        self.assertIn("parent segment", output)

    def test_unsafe_zip_member_is_rejected_before_extraction(self):
        path = self.work / "unsafe.zip"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("../escape.txt", b"x")
            package.writestr("LumaDownloader-0.0.0-win64-portable/a.txt", b"x")
        code, called, output = self.run_main(path, spies=True)
        self.assertEqual(code, 1)
        self.assertEqual(called, [])
        self.assertFalse((self.work / "verify" / "解压 目录 空格").exists())
        self.assertFalse((self.work / "verify" / "escape.txt").exists())

    def test_clean_manifest_reaches_static_and_later_checks(self):
        zip_path = self.make_zip({"a.txt": b"hello"})
        code, called, output = self.run_main(zip_path, spies=True)
        names = [entry[0] for entry in called if len(entry) == 1]
        self.assertEqual(names[0], "check_static")
        self.assertIn("check_manifest", names)
        self.assertIn("[PASS] SHA256SUMS.txt", output)


class CrossProcessSessionTest(unittest.TestCase):
    """Two real processes share one session file with a simulated protector.

    Timing uses file barriers, never ``sleep``: a paused save signals a marker
    from inside ``protect()`` and waits for a release marker that the parent
    writes only after the competing process has finished its operation.
    """

    HELPER = """\
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, r"{root}")
from link_downloader import bilibili_login as bl

class BarrierProtector:
    def protect(self, data):
        entered = os.environ.get("XPROC_ENTERED")
        released = os.environ.get("XPROC_RELEASE")
        if entered:
            Path(entered).write_text(str(time.time()), encoding="utf-8")
        if released:
            for _ in range(800):
                if Path(released).exists():
                    break
                time.sleep(0.01)
            else:
                raise RuntimeError("release marker missing")
        return b"X1" + bytes(b ^ 0x5A for b in data)
    def unprotect(self, blob):
        if not blob.startswith(b"X1"):
            raise ValueError("bad synthetic blob")
        return bytes(b ^ 0x5A for b in blob[2:])

bl.DpapiProtector = BarrierProtector
op = sys.argv[1]
store = bl.SessionStore()
if op == "save":
    marker = sys.argv[2]
    session = bl.BilibiliSession(
        cookies=(bl.SessionCookie(name="SESSDATA", value=marker,
                                  domain=".bilibili.com"),),
        saved_at=time.time())
    try:
        store.save(session)
    except bl.SessionStoreError as error:
        print("SAVE_FAILED " + str(error))
    else:
        print("SAVE_OK")
elif op == "clear":
    store.clear()
    print("CLEAR_OK")
elif op == "read":
    session = store.load()
    print("READ " + (session.cookie_value("SESSDATA") if session else "<missing>"))
else:
    raise SystemExit("unknown operation")
"""

    def setUp(self):
        self.base = scratch_dir(self)
        self.helper = self.base / "xproc_helper.py"
        self.helper.write_text(self.HELPER.format(root=ROOT), encoding="utf-8")

    def env(self, session_dir, **extra):
        env = os.environ.copy()
        env["LINK_DOWNLOADER_BILIBILI_SESSION_DIR"] = str(session_dir)
        env.update(extra)
        return env

    def run_op(self, session_dir, op, *args, **extra):
        proc = subprocess.run(
            [sys.executable, "-B", str(self.helper), op, *args],
            env=self.env(session_dir, **extra),
            capture_output=True, text=True, timeout=30,
        )
        return proc

    def wait_marker(self, marker, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if marker.exists():
                return marker.read_text(encoding="utf-8")
            time.sleep(0.01)
        self.fail(f"marker not reached: {marker}")

    def read(self, session_dir):
        proc = self.run_op(session_dir, "read")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.split(" ", 1)[1].strip()

    @unittest.skipUnless(os.name == "nt", "Windows named mutex and mmap are required")
    def test_save_started_before_clear_cannot_resurrect(self):
        session_dir = self.base / "save-then-clear"
        session_dir.mkdir()
        entered = session_dir / "entered"
        release = session_dir / "release"
        proc = subprocess.Popen(
            [sys.executable, "-B", str(self.helper), "save", "old-session"],
            env=self.env(session_dir, XPROC_ENTERED=str(entered), XPROC_RELEASE=str(release)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        entered_at = self.wait_marker(entered)
        try:
            cleared = self.run_op(session_dir, "clear")
            self.assertEqual(cleared.returncode, 0, cleared.stderr)
            self.assertIn("CLEAR_OK", cleared.stdout)
            release.write_text("go\n", encoding="utf-8")
            out, err = proc.communicate(timeout=30)
        finally:
            if proc.poll() is None:
                release.write_text("go\n", encoding="utf-8")
                proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, err)
        self.assertIn("SAVE_FAILED", out)
        self.assertIn("登录状态已清除", out)
        self.assertEqual(self.read(session_dir), "<missing>")
        self.assertEqual([p.name for p in session_dir.iterdir()
                          if p.name not in {"entered", "release"}], [])
        print(f"  cross-process protect entered at {entered_at}")

    @unittest.skipUnless(os.name == "nt", "Windows named mutex and mmap are required")
    def test_new_login_after_clear_is_not_overwritten_by_old_save(self):
        session_dir = self.base / "clear-then-new"
        session_dir.mkdir()
        entered = session_dir / "entered"
        release = session_dir / "release"
        proc = subprocess.Popen(
            [sys.executable, "-B", str(self.helper), "save", "old-session"],
            env=self.env(session_dir, XPROC_ENTERED=str(entered), XPROC_RELEASE=str(release)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.wait_marker(entered)
        try:
            self.assertEqual(self.run_op(session_dir, "clear").returncode, 0)
            new_login = self.run_op(session_dir, "save", "new-session")
            self.assertEqual(new_login.returncode, 0, new_login.stderr)
            self.assertIn("SAVE_OK", new_login.stdout)
            release.write_text("go\n", encoding="utf-8")
            out, err = proc.communicate(timeout=30)
        finally:
            if proc.poll() is None:
                release.write_text("go\n", encoding="utf-8")
                proc.communicate(timeout=30)
        self.assertIn("SAVE_FAILED", out)
        self.assertEqual(self.read(session_dir), "new-session")

    @unittest.skipUnless(os.name == "nt", "Windows named mutex and mmap are required")
    def test_concurrent_cross_process_saves_keep_one_valid_session(self):
        session_dir = self.base / "concurrent"
        session_dir.mkdir()
        entered = [session_dir / "entered-a", session_dir / "entered-b"]
        release = [session_dir / "release-a", session_dir / "release-b"]
        procs = []
        for marker, gate in zip(("proc-A", "proc-B"), zip(entered, release)):
            procs.append(subprocess.Popen(
                [sys.executable, "-B", str(self.helper), "save", marker],
                env=self.env(session_dir, XPROC_ENTERED=str(gate[0]),
                             XPROC_RELEASE=str(gate[1])),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ))
        for marker in entered:
            self.wait_marker(marker)
        for gate in release:
            gate.write_text("go\n", encoding="utf-8")
        for proc in procs:
            out, err = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn("SAVE_OK", out)
        self.assertIn(self.read(session_dir), {"proc-A", "proc-B"})
        self.assertEqual(sorted(p.name for p in session_dir.iterdir()
                                if p.name not in {"entered-a", "entered-b",
                                                  "release-a", "release-b"}),
                         [bl.SESSION_FILE])

    @unittest.skipUnless(os.name == "nt", "Windows named mutex and mmap are required")
    def test_different_paths_are_isolated(self):
        first = self.base / "path-one"
        second = self.base / "path-two"
        first.mkdir()
        second.mkdir()
        entered = second / "entered"
        release = second / "release"
        own = self.run_op(first, "save", "own-session")
        self.assertIn("SAVE_OK", own.stdout)
        proc = subprocess.Popen(
            [sys.executable, "-B", str(self.helper), "save", "other-session"],
            env=self.env(second, XPROC_ENTERED=str(entered), XPROC_RELEASE=str(release)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.wait_marker(entered)
        self.assertEqual(self.run_op(first, "clear").returncode, 0)
        self.assertEqual(self.read(first), "<missing>")
        release.write_text("go\n", encoding="utf-8")
        out, err = proc.communicate(timeout=30)
        self.assertIn("SAVE_OK", out, err)
        self.assertEqual(self.read(second), "other-session")
        self.assertNotEqual(bl._win_object_names(first / bl.SESSION_FILE),
                            bl._win_object_names(second / bl.SESSION_FILE))

    @unittest.skipUnless(os.name == "nt", "Windows named mutex and mmap are required")
    def test_missing_file_clear_still_invalidates_and_new_login_works(self):
        session_dir = self.base / "missing-file"
        session_dir.mkdir()
        cleared = self.run_op(session_dir, "clear")
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        self.assertEqual(self.read(session_dir), "<missing>")
        saved = self.run_op(session_dir, "save", "fresh-session")
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(self.read(session_dir), "fresh-session")

    @unittest.skipUnless(os.name == "nt", "Windows named mutex and mmap are required")
    def test_lock_failure_never_falls_back_to_unlocked_write(self):
        directory = scratch_dir(self)
        store = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        with mock.patch.object(bl._WinEpoch, "acquire",
                               side_effect=bl.SessionStoreError("锁定失败")):
            with self.assertRaises(bl.SessionStoreError):
                store.save(_session("should-not-exist"))
            with self.assertRaises(bl.SessionStoreError):
                store.clear()
        self.assertEqual(list(directory.iterdir()), [])

    def test_replace_failure_cleans_only_this_temporary_file(self):
        directory = scratch_dir(self)
        store = bl.SessionStore(directory=str(directory), protector=_XorProtector())
        store.save(_session("previous-session"))
        original = bl.os.replace

        def fail_replace(src, dst):
            raise OSError("synthetic replace failure")

        with mock.patch.object(bl.os, "replace", side_effect=fail_replace):
            with self.assertRaises(bl.SessionStoreError):
                store.save(_session("new-session"))
        self.assertEqual(_marker(store), "previous-session")
        self.assertEqual([p.name for p in directory.iterdir()], [bl.SESSION_FILE])


if __name__ == "__main__":
    unittest.main()
