"""Offline tests for core_update channel selection, startup check, auto-download, and reset."""
from __future__ import annotations

import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from link_downloader import core_update


def _make_wheel(pkg: str, version: str) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{pkg}/__init__.py", f"__version__ = '{version}'\n")
        zf.writestr(f"{pkg}/version.py", f"__version__ = '{version}'\n")
    blob = buf.getvalue()
    return blob, hashlib.sha256(blob).hexdigest()


def _payload(entries: dict[str, list[dict]]) -> dict:
    return {"releases": entries}


class TestCoreUpdateRemote(unittest.TestCase):
    def test_select_wheel_stable_vs_nightly_and_security(self):
        stable_url = "https://files.pythonhosted.org/packages/yt_dlp-2026.12.20-py3-none-any.whl"
        nightly_url = "https://files.pythonhosted.org/packages/yt_dlp-2026.12.22.dev0-py3-none-any.whl"
        evil_url = "https://evil.example/yt_dlp-2099.01.01-py3-none-any.whl"
        sha = "a" * 64
        data = _payload({
            "2026.12.20": [{
                "filename": "yt_dlp-2026.12.20-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "url": stable_url,
                "digests": {"sha256": sha},
                "yanked": False,
            }],
            "2026.12.22.dev0": [{
                "filename": "yt_dlp-2026.12.22.dev0-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "url": nightly_url,
                "digests": {"sha256": sha},
                "yanked": False,
            }],
            "2099.01.01": [{
                "filename": "yt_dlp-2099.01.01-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "url": evil_url,
                "digests": {"sha256": sha},
                "yanked": False,
            }],
        })
        picked_stable = core_update.select_wheel_from_payload(data, channel="stable")
        self.assertIsNotNone(picked_stable)
        self.assertEqual(picked_stable[0], "2026.12.20")

        picked_nightly = core_update.select_wheel_from_payload(data, channel="nightly")
        self.assertIsNotNone(picked_nightly)
        self.assertEqual(picked_nightly[0], "2026.12.22.dev0")

    def test_check_and_stage_offline(self):
        blob, sha = _make_wheel("yt_dlp", "2026.12.25")
        url = "https://files.pythonhosted.org/packages/yt_dlp-2026.12.25-py3-none-any.whl"
        meta = _payload({
            "2026.12.25": [{
                "filename": "yt_dlp-2026.12.25-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "url": url,
                "digests": {"sha256": sha},
            }]
        })

        def fake_json(target_url: str):
            if "yt-dlp-ejs" in target_url:
                return _payload({})
            return meta

        res = core_update.check_remote_update("2026.12.12", channel="stable", fetch_json=fake_json)
        self.assertTrue(res["ok"])
        self.assertTrue(res["available"])
        self.assertEqual(res["latest"], "2026.12.25")

        with tempfile.TemporaryDirectory() as tmp:
            manifest = core_update.download_and_stage(
                tmp,
                res["wheels"],
                fetch_bytes=lambda _u: blob,
            )
            self.assertEqual(manifest["version"], "2026.12.25")
            self.assertTrue((Path(tmp) / "core_update.next" / "versions.json").is_file())

            # Tampered blob must be rejected.
            with self.assertRaises(core_update.UpdateError):
                core_update.download_and_stage(
                    tmp,
                    res["wheels"],
                    fetch_bytes=lambda _u: b"tampered",
                )

            # Disallowed host must be rejected.
            with self.assertRaises(core_update.UpdateError):
                core_update.download_and_stage(
                    tmp,
                    [("yt_dlp-1.whl", "https://example.invalid/x.whl", sha)],
                    fetch_bytes=lambda _u: blob,
                )

            # request_reset writes marker cleanly.
            marker = core_update.request_reset(tmp)
            self.assertTrue(marker.is_file())

    def test_desktop_bridge_honors_core_prefs(self):
        from tests.test_parity127_desktop import DesktopHarness, FakeHotkey, make_run

        blob, sha = _make_wheel("yt_dlp", "2026.12.25")
        url = "https://files.pythonhosted.org/packages/yt_dlp-2026.12.25-py3-none-any.whl"
        meta = _payload({
            "2026.12.25": [{
                "filename": "yt_dlp-2026.12.25-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "url": url,
                "digests": {"sha256": sha},
            }]
        })

        def fake_json(target_url: str):
            return _payload({}) if "yt-dlp-ejs" in target_url else meta

        run = make_run("core_prefs")
        h = DesktopHarness(run, tray_available=True, hotkey_supported=True, hotkey_factory=FakeHotkey())
        self.addCleanup(h.close)

        # Disabled startup check does nothing.
        h.desktop.setPref("core_check_on_start", False)
        self.assertFalse(h.desktop.maybeAutoCheckCoreUpdate(fetch_json=fake_json, background=False))

        # Enabled startup check runs once and respects core_auto_download=True.
        h.desktop.setPref("core_check_on_start", True)
        h.desktop.setPref("core_auto_download", True)
        h.desktop.setPref("core_update_channel", "stable")
        self.assertTrue(h.desktop.maybeAutoCheckCoreUpdate(fetch_json=fake_json, fetch_bytes=lambda _u: blob, background=False))
        self.assertIn("2026.12.25", h.desktop.coreUpdateMessage)
        self.assertTrue((Path(h.ctrl._data_dir) / "core_update.next" / "versions.json").is_file())
        # Second startup call in same session is deduplicated.
        self.assertFalse(h.desktop.maybeAutoCheckCoreUpdate(fetch_json=fake_json, background=False))

        # Reset writes core_update.reset marker rather than rmtree.
        msg = h.desktop.resetCoreToBuiltin()
        self.assertIn("重启", msg)
        self.assertTrue((Path(h.ctrl._data_dir) / "core_update.reset").is_file())

    def test_prune_saved_dirs_and_old_installers(self):
        import os
        import time
        from link_downloader.next_ui import updater_bridge

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Create 3 stale saved core_update backups; only 1 newest should remain.
            names = [
                "core_update.saved-aaa",
                "core_update.prev.saved-bbb",
                "core_update.saved-ccc",
            ]
            now = time.time()
            for idx, name in enumerate(names):
                d = base / name
                d.mkdir()
                os.utime(d, (now - (30 - idx * 10), now - (30 - idx * 10)))
            removed = core_update._prune_saved_dirs(base, keep_max=1)
            self.assertEqual(removed, 2)
            remaining = [p.name for p in base.iterdir() if p.is_dir() and ".saved-" in p.name]
            self.assertEqual(remaining, ["core_update.saved-ccc"])

            # Prune obsolete Luma-Setup-*.exe installers without touching unrelated files.
            old_exe = base / "Luma-Setup-0.1.0.exe"
            old_part = base / "Luma-Setup-0.1.0.exe.part"
            old_meta = base / "Luma-Setup-0.1.0.exe.part.json"
            new_exe = base / "Luma-Setup-0.2.0.exe"
            keep_other = base / "notes.txt"
            for f in (old_exe, old_part, old_meta, new_exe, keep_other):
                f.write_bytes(b"x")
            pruned = updater_bridge._prune_old_downloads(base, keep=new_exe)
            self.assertEqual(pruned, 3)
            self.assertTrue(new_exe.exists())
            self.assertTrue(keep_other.exists())
            self.assertFalse(old_exe.exists())
            self.assertFalse(old_part.exists())
            self.assertFalse(old_meta.exists())


if __name__ == "__main__":
    unittest.main()
