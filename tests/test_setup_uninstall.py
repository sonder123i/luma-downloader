"""Isolated Windows setup install / uninstall verification tests.

Compiles scripts/WindowsSetup.cs into a temporary directory using the built-in
.NET Framework 4 csc.exe compiler, verifies headless install -> uninstall safety
boundaries (preserving user data, downloads, foreign shortcuts, unknown files,
and junction targets), and confirms idempotency without touching HKCU or real
Start Menu folders.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / r"Microsoft.NET\Framework64\v4.0.30319\csc.exe"
SETUP_CS = ROOT / "scripts" / "WindowsSetup.cs"


def _make_bundle(zip_path: Path, version_tag: str) -> str:
    payload = {
        "runtime/python/pythonw.exe": b"fake-pythonw-" + version_tag.encode("ascii"),
        "link_downloader/__main__.py": b"# entry " + version_tag.encode("ascii") + b"\n",
    }
    sums = []
    for rel, data in sorted(payload.items()):
        sums.append(f"{hashlib.sha256(data).hexdigest()}  {rel.replace('/', os.sep)}")
    sums_bytes = ("\n".join(sums) + "\n").encode("utf-8")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, data in sorted(payload.items()):
            zf.writestr(f"bundle/{rel}", data)
        zf.writestr("bundle/SHA256SUMS.txt", sums_bytes)
    return hashlib.sha256(zip_path.read_bytes()).hexdigest().lower()


@unittest.skipUnless(sys.platform == "win32" and CSC.is_file(), "Requires Windows .NET csc.exe")
class TestWindowsSetupUninstall(unittest.TestCase):
    def _compile_setup(self, out_dir: Path, bundle_zip: Path, bundle_hash: str, exe_name: str) -> Path:
        hash_file = out_dir / f"{exe_name}.sha256.txt"
        hash_file.write_text(bundle_hash, encoding="ascii")
        exe = out_dir / exe_name
        cmd = [
            str(CSC),
            "/nologo",
            "/target:exe",
            "/platform:x64",
            "/codepage:65001",
            "/utf8output",
            "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            "/reference:Microsoft.CSharp.dll",
            f"/resource:{bundle_zip},bundle",
            f"/resource:{hash_file},sha256",
            f"/out:{exe}",
            str(SETUP_CS),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, msg=f"csc failed:\n{res.stdout}\n{res.stderr}")
        return exe

    def test_install_upgrade_uninstall_preserves_user_data_foreign_links_and_junctions(self):
        with tempfile.TemporaryDirectory(prefix="luma-setup-test-") as td:
            base = Path(td)
            zip_v1 = base / "v1.zip"
            h1 = _make_bundle(zip_v1, "v1")
            exe1 = self._compile_setup(base, zip_v1, h1, "SetupTest-v1.exe")

            scratch = base / "install_root"
            err_file = Path(str(scratch) + ".error.txt")
            res = subprocess.run([str(exe1), "--verify-install-desktop", str(scratch)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=(err_file.read_text(encoding="utf-8")
                                                      if err_file.exists() else res.stderr))

            programs = scratch / "Programs"
            menu = scratch / "Menu"
            desktop = scratch / "Desktop"
            ver1_dir = programs / h1[:16]
            self.assertTrue(ver1_dir.is_dir())
            self.assertTrue((programs / "install-manifest.txt").is_file())
            self.assertTrue((menu / "Luma.lnk").is_file())
            self.assertTrue((menu / "Luma 经典界面.lnk").is_file())
            self.assertTrue((desktop / "Luma.lnk").is_file())
            foreign_desk = desktop / "Other.lnk"
            foreign_desk.write_bytes(b"foreign-desktop-sentinel")

            # Silent update mode to v2 (no GUI, relaunch=0) using distinct EXE name.
            zip_v2 = base / "v2.zip"
            h2 = _make_bundle(zip_v2, "v2")
            exe2 = self._compile_setup(base, zip_v2, h2, "SetupTest-v2.exe")
            res = subprocess.run([str(exe2), "--silent-update", str(programs), str(menu), "0"], capture_output=True, text=True)
            upd_err = programs / "update-error.txt"
            self.assertEqual(res.returncode, 0, msg=(upd_err.read_text(encoding="utf-8")
                                                      if upd_err.exists() else res.stderr))
            ver2_dir = programs / h2[:16]
            self.assertTrue(ver2_dir.is_dir())
            self.assertTrue((menu / "previous.bak").is_dir())

            # Plant sentinels that MUST survive uninstall.
            user_data = scratch / "user_data"
            user_data.mkdir()
            (user_data / "history.sqlite3").write_bytes(b"sqlite-sentinel")
            downloads = scratch / "downloads"
            downloads.mkdir()
            (downloads / "movie.mp4").write_bytes(b"video-sentinel")
            unknown_note = programs / "my-note.txt"
            unknown_note.write_text("keep me", encoding="utf-8")
            foreign_link = menu / "OtherApp.lnk"
            foreign_link.write_bytes(b"foreign-link-sentinel")

            # Plant a directory junction under staging prefix tmp-junction -> external sentinel.
            external = base / "external_keep"
            external.mkdir()
            (external / "keep.txt").write_text("must not be deleted", encoding="utf-8")
            junction = programs / "tmp-junction"
            subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(junction), str(external)],
                           capture_output=True, check=True)
            self.assertTrue(junction.exists())

            # Uninstall in isolated headless mode (removeRegistry=false).
            res = subprocess.run([str(exe2), "--verify-uninstall", str(scratch)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=(Path(str(scratch) + ".error.txt").read_text(encoding="utf-8")
                                                      if Path(str(scratch) + ".error.txt").exists() else res.stderr))

            # Managed artifacts must be gone (including owned desktop shortcut).
            self.assertFalse(ver1_dir.exists())
            self.assertFalse(ver2_dir.exists())
            self.assertFalse((programs / "install-manifest.txt").exists())
            self.assertFalse((menu / "Luma.lnk").exists())
            self.assertFalse((menu / "Luma 经典界面.lnk").exists())
            self.assertFalse((menu / "previous.bak").exists())
            self.assertFalse((desktop / "Luma.lnk").exists())
            self.assertFalse(junction.exists())

            # All sentinels, foreign desktop shortcut and junction target MUST remain intact.
            self.assertEqual(foreign_desk.read_bytes(), b"foreign-desktop-sentinel")
            self.assertEqual((user_data / "history.sqlite3").read_bytes(), b"sqlite-sentinel")
            self.assertEqual((downloads / "movie.mp4").read_bytes(), b"video-sentinel")
            self.assertEqual(unknown_note.read_text(encoding="utf-8"), "keep me")
            self.assertEqual(foreign_link.read_bytes(), b"foreign-link-sentinel")
            self.assertEqual((external / "keep.txt").read_text(encoding="utf-8"), "must not be deleted")

            # Re-running uninstall must be completely idempotent.
            res2 = subprocess.run([str(exe2), "--verify-uninstall", str(scratch)], capture_output=True, text=True)
            self.assertEqual(res2.returncode, 0, msg=res2.stderr)


if __name__ == "__main__":
    unittest.main()
