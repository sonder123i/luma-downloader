"""Offline contract tests for the Inno Setup 6 installer script, builder, and updater bridge."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

from link_downloader.next_ui.updater_bridge import UpdaterBridge

ROOT = Path(__file__).resolve().parents[1]
ISS_PATH = ROOT / "scripts" / "luma_installer.iss"
BUILDER_PATH = ROOT / "scripts" / "build_inno_setup.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_inno_setup", BUILDER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestInnoSetupContracts(unittest.TestCase):
    def test_iss_script_is_utf8_bom_and_safe(self):
        raw = ISS_PATH.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "ISS must use UTF-8 BOM for non-CJK Windows runners.")
        text = raw.decode("utf-8-sig")

        self.assertIn("PrivilegesRequired=lowest", text)
        self.assertIn("SolidCompression=yes", text)
        self.assertIn('CompressionMode "lzma2/max"', text)
        self.assertNotIn("lzma2/ultra", text.lower().split("#ifndef")[1].split("[messages]")[0])
        self.assertIn('AppUserModelID: "{#MyAumid}"', text)
        self.assertIn("LinkDownloadDesktop", text)  # comment-only warning; ensure no delete directive touches it
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("Type:", "Filename:")):
                self.assertNotIn("LinkDownloadDesktop", stripped)
        # Antivirus-friendly Chinese retry messages.
        self.assertIn("ErrorCreatingTemp=", text)
        self.assertIn("ErrorRenamingTemp=", text)
        self.assertIn("ErrorReplacingExistingFile=", text)
        self.assertIn("360", text)
        self.assertIn("重试", text)
        # Legacy path reuse + silent relaunch hook + updater marker.
        self.assertIn(r"Programs\LinkDesktop", text)
        self.assertIn(r"Programs\LumaDownloader", text)
        self.assertIn("LUMA_RELAUNCH", text)
        self.assertIn("luma-install.ini", text)
        self.assertIn("kind", text)
        self.assertIn('"inno"', text)

    def test_builder_validates_safe_compression_and_command(self):
        builder = _load_builder()
        self.assertEqual(builder.validate_compression("lzma2/max"), "lzma2/max")
        self.assertEqual(builder.validate_compression("LZMA2/NORMAL"), "lzma2/normal")
        self.assertEqual(builder.validate_compression("lzma2/fast"), "lzma2/fast")
        for unsafe in ("lzma2/ultra", "lzma2/ultra64", "lzma/ultra64", "none", ""):
            with self.assertRaises(ValueError):
                builder.validate_compression(unsafe)

        version = builder.read_project_version()
        self.assertRegex(version, r"^\d+\.\d+\.\d+")

        with tempfile.TemporaryDirectory(prefix="luma-inno-cmd-") as tmp:
            base = Path(tmp)
            cmd = builder.build_inno_command(
                base / "ISCC.exe",
                base / "src",
                base / "out",
                version="0.1.0",
                compression="lzma2/max",
                output_name="Luma-Setup",
                use_chinese_isl=False,
            )
            self.assertIn("/DCompressionMode=lzma2/max", cmd)
            self.assertIn("/DAppVersion=0.1.0", cmd)
            self.assertIn("/DUseChineseIsl=0", cmd)
            self.assertEqual(Path(cmd[-1]), ISS_PATH.resolve())

    def test_updater_bridge_detects_inno_install_marker_and_uninstaller(self):
        with tempfile.TemporaryDirectory(prefix="luma-inno-ub-") as tmp:
            base = Path(tmp)
            installer = base / "Luma-Setup-0.2.0.exe"
            installer.write_bytes(b"exe")
            bridge = UpdaterBridge(download_dir=base)

            # Plain/portable directory -> refuse silent replace.
            portable = base / "portable"
            portable.mkdir()
            self.assertIsNone(bridge._resolve_install_command(installer, app_dir=portable))

            # Inno Setup marker file -> silent Inno flags + relaunch.
            inno = base / "LumaDownloader"
            inno.mkdir()
            (inno / "luma-install.ini").write_text("[install]\nkind=inno\nversion=0.1.0\n", encoding="utf-8")
            cmd = bridge._resolve_install_command(installer, app_dir=inno)
            self.assertIsNotNone(cmd)
            self.assertEqual(cmd[0], str(installer))
            self.assertIn("/VERYSILENT", cmd)
            self.assertIn("/CLOSEAPPLICATIONS", cmd)
            self.assertIn(f"/DIR={inno}", cmd)
            self.assertIn("/LUMA_RELAUNCH=1", cmd)

            # Fallback unins000.exe detection without marker.
            inno2 = base / "LumaDownloader2"
            (inno2 / "runtime" / "python").mkdir(parents=True)
            (inno2 / "runtime" / "python" / "pythonw.exe").write_bytes(b"py")
            (inno2 / "unins000.exe").write_bytes(b"unins")
            cmd2 = bridge._resolve_install_command(installer, app_dir=inno2)
            self.assertIsNotNone(cmd2)
            self.assertIn("/VERYSILENT", cmd2)

            # Legacy hash16 directory upgrades via Inno into the parent root (not legacy flags).
            legacy = base / "LinkDesktop" / "0123456789abcdef"
            legacy.mkdir(parents=True)
            cmd3 = bridge._resolve_install_command(installer, app_dir=legacy)
            self.assertIsNotNone(cmd3)
            self.assertIn("/VERYSILENT", cmd3)
            self.assertIn("/CLOSEAPPLICATIONS", cmd3)
            self.assertIn(f"/DIR={legacy.parent}", cmd3)
            self.assertIn("/LUMA_RELAUNCH=1", cmd3)
            self.assertNotIn("--silent-update", cmd3)


if __name__ == "__main__":
    unittest.main()
