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
        from tests.test_parity127_desktop import DesktopHarness, FakeHotkey, desktop_isolation, make_run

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

        with desktop_isolation():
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

    def test_desktop_bridge_background_check_finishes(self):
        from tests.test_parity127_desktop import DesktopHarness, FakeHotkey, desktop_isolation, make_run, wait_until

        meta = _payload({
            "2026.12.12": [{
                "filename": "yt_dlp-2026.12.12-py3-none-any.whl",
                "packagetype": "bdist_wheel",
                "url": "https://files.pythonhosted.org/packages/yt_dlp-2026.12.12-py3-none-any.whl",
                "digests": {"sha256": "a" * 64},
            }]
        })

        def fake_json(target_url: str):
            return _payload({}) if "yt-dlp-ejs" in target_url else meta

        with desktop_isolation():
            run = make_run("core_bg")
            h = DesktopHarness(run, tray_available=True, hotkey_supported=True, hotkey_factory=FakeHotkey())
            self.addCleanup(h.close)
            h.desktop.setPref("core_update_channel", "stable")
            self.assertTrue(h.desktop.startCoreUpdateCheck(
                auto_download=False, fetch_json=fake_json, background=True
            ))
            self.assertTrue(wait_until(lambda: not h.desktop.coreUpdateBusy, 3.0))
            self.assertNotIn("正在检查", h.desktop.coreUpdateMessage)
            self.assertTrue(h.desktop.coreUpdateMessage)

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

    def test_smoke_proxy_notes_skip_and_install_confirm(self):
        import os
        import time
        from link_downloader.next_ui import updater_bridge

        # 1. Smoke test catches syntax errors safely.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "yt_dlp"
            pkg.mkdir()
            (pkg / "__init__.py").write_text("__version__ = '2026.12.25'\n", encoding="utf-8")
            (pkg / "version.py").write_text("__version__ = '2026.12.25'\n", encoding="utf-8")
            self.assertTrue(core_update.smoke_test_dir(root))
            (pkg / "__init__.py").write_text("def broken(:\n", encoding="utf-8")
            self.assertFalse(core_update.smoke_test_dir(root))

        # 2. Proxy resolution helper.
        class _FakeStore:
            def __init__(self, d): self._d = d
            def get(self, k): return self._d.get(k)
        self.assertEqual(core_update.resolve_proxy_from_settings(_FakeStore({"proxy_mode": "direct"})), "")
        self.assertEqual(
            core_update.resolve_proxy_from_settings(_FakeStore({"proxy_mode": "manual", "proxy_url": "http://127.0.0.1:7890"})),
            "http://127.0.0.1:7890",
        )
        self.assertIsNone(core_update.resolve_proxy_from_settings(_FakeStore({"proxy_mode": "system"})))
        self.assertIsNone(core_update.resolve_proxy_from_settings(_FakeStore({"proxy_mode": "manual", "proxy_url": "socks5://127.0.0.1:1080"})))

        # 3. Release notes grouping.
        sections = updater_bridge.parse_release_notes(
            "## 更新内容\n### 修复\n- 修了崩溃\n### 新功能\n- 加了设置中心\n### 改进\n- 速度更快"
        )
        self.assertEqual([s["title"] for s in sections], ["新功能", "改进", "修复"])
        self.assertEqual(sections[0]["items"], ["加了设置中心"])

        # 4. Startup stale download cleanup keeps recent .part and newest EXE.
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            now = time.time()
            old_part = d / "Luma-Setup-0.1.0.exe.part"
            fresh_part = d / "Luma-Setup-0.2.0.exe.part"
            old_exe = d / "Luma-Setup-0.1.0.exe"
            new_exe = d / "Luma-Setup-0.2.0.exe"
            for f in (old_part, fresh_part, old_exe, new_exe):
                f.write_bytes(b"data")
            os.utime(old_part, (now - 90000, now - 90000))
            os.utime(fresh_part, (now - 10, now - 10))
            os.utime(old_exe, (now - 1000, now - 1000))
            os.utime(new_exe, (now - 10, now - 10))
            updater_bridge.clean_stale_downloads(d, max_part_age_seconds=86400)
            self.assertFalse(old_part.exists())
            self.assertTrue(fresh_part.exists())
            self.assertFalse(old_exe.exists())
            self.assertTrue(new_exe.exists())

        # 5. Active-task confirmation before install + skip version.
        launched = []
        skipped_state = {"ver": ""}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Luma-Setup-0.2.0.exe"
            exe.write_bytes(b"exe")
            from link_downloader.update_manifest import UpdateInfo, UpdateMirror
            info = UpdateInfo(
                channel="stable",
                key_id="k1",
                version="0.2.0",
                version_code=200,
                size=3,
                sha256="a" * 64,
                source_sha="deadbeef",
                published_at="2026-12-23",
                release_notes="### 新功能\n- 体验优化",
                force_update=False,
                mirrors=(UpdateMirror(id="github", name="GitHub", url="https://github.com/sonder123i/luma-downloader/releases/download/v0.2.0/Luma-Setup-0.2.0.exe"),),
            )
            b = updater_bridge.UpdaterBridge(
                active_task_count=lambda: 2,
                launcher=lambda cmd: launched.append(cmd),
                skip_version_getter=lambda: skipped_state["ver"],
                skip_version_setter=lambda v: skipped_state.__setitem__("ver", v),
            )
            b._info = info
            b._downloaded_path = exe
            b._status = "ready"
            # First click asks confirmation instead of launching.
            self.assertFalse(b.installUpdate())
            self.assertTrue(b.confirmInstallPending)
            self.assertEqual(launched, [])
            # Cancel clears pending confirmation cleanly.
            b.cancelInstallConfirm()
            self.assertFalse(b.confirmInstallPending)
            # Re-confirm then second click proceeds (returns False in source dir, but clears pending).
            self.assertFalse(b.installUpdate())
            self.assertTrue(b.confirmInstallPending)
            b.installUpdate()
            self.assertFalse(b.confirmInstallPending)
            # Skip current update records version.
            b._info = info
            self.assertTrue(b.skipCurrentUpdate())
            self.assertEqual(skipped_state["ver"], "0.2.0")


if __name__ == "__main__":
    unittest.main()
