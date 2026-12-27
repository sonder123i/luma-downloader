"""Offline reproducibility and safety tests for android/engine/prepare.py."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "android"
AAR = ROOT / ".tools/downloads/youtubedl-android-0.18.1.aar"
TMP_PARENT = ROOT / ".tmp"

sys.path.insert(0, str(ANDROID / "engine"))
import prepare as prep  # noqa: E402


def tree_manifest(base: Path):
    items = {}
    for p in sorted(base.rglob("*")):
        if p.is_file():
            rel = p.relative_to(base).as_posix()
            with p.open("rb") as f:
                items[rel] = (p.stat().st_size, hashlib.file_digest(f, "sha256").hexdigest())
    return items


class PrepareReproducibilityTest(unittest.TestCase):
    def setUp(self):
        TMP_PARENT.mkdir(exist_ok=True)
        td = tempfile.TemporaryDirectory(dir=TMP_PARENT, prefix="repro-prep-")
        self.addCleanup(td.cleanup)
        self.work = Path(td.name)

    def test_safe_arcname_rejects_bad_paths(self):
        for bad in ("", "/etc/passwd", "C:/win", "../escape", "a/../b", "a//b", "a\x00b", "a\nb", "a\rb"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                prep._safe_arcname(bad)
        self.assertEqual(prep._safe_arcname("yt_dlp\\__init__.py"), "yt_dlp/__init__.py")

    def test_mtime_invariance_fixture(self):
        f1 = self.work / "s1.py"
        f2 = self.work / "s2.py"
        content = b"print('hello')\n"
        f1.write_bytes(content)
        f2.write_bytes(content)
        os.utime(f1, (1600000000, 1600000000))
        os.utime(f2, (1760000000, 1760000000))
        z1 = self.work / "out1.pyz"
        z2 = self.work / "out2.pyz"
        prep._write_reproducible_zip(z1, [("__main__.py", f1)])
        prep._write_reproducible_zip(z2, [("__main__.py", f2)])
        self.assertEqual(z1.read_bytes(), z2.read_bytes())

    def test_two_clean_builds_identical_and_valid(self):
        if not AAR.is_file():
            self.skipTest("Local AAR not present")
        out_a = self.work / "out_a"
        out_b = self.work / "out_b"
        rep_a = self.work / "rep_a.json"
        rep_b = self.work / "rep_b.json"

        prep.prepare(AAR, out_a, report_path=rep_a)
        prep.prepare(AAR, out_b, report_path=rep_b)

        man_a = tree_manifest(out_a)
        man_b = tree_manifest(out_b)
        self.assertEqual(man_a, man_b)
        self.assertEqual(rep_a.read_text("utf-8"), rep_b.read_text("utf-8"))

        meta = json.loads(rep_a.read_text("utf-8"))
        self.assertEqual(meta["fixed_date_time"], [1980, 1, 1, 0, 0, 0])
        self.assertEqual(meta["packages"], {"yt_dlp": "2026.11.23", "yt_dlp_ejs": "0.8.0"})

        # Verify .links files are LF-only, sorted, unique
        for abi in prep.ABIS:
            raw = (out_a / "assets" / f"{abi}.links").read_bytes()
            self.assertNotIn(b"\r", raw)
            if raw:
                self.assertTrue(raw.endswith(b"\n"))
                lines = raw.decode("utf-8").splitlines()
                self.assertEqual(lines, sorted(set(lines)))

        # Verify extractor.pyz metadata
        pyz = out_a / "assets/extractor.pyz"
        with zipfile.ZipFile(pyz) as z:
            infos = z.infolist()
            names = [i.filename for i in infos]
            self.assertEqual(names, sorted(set(names)))
            for info in infos:
                self.assertEqual(info.date_time, prep.FIXED_DATE_TIME)
                self.assertEqual(info.create_system, 3)
                self.assertEqual(info.external_attr, prep.REGULAR_FILE_ATTR)
                self.assertEqual(prep._safe_arcname(info.filename), info.filename)
            self.assertIn("__main__.py", names)
            self.assertIn("yt_dlp-2026.11.23.dist-info/licenses/LICENSE", names)
            self.assertIn("yt_dlp_ejs-0.8.0.dist-info/licenses/LICENSE", names)

        # Verify offline importability inside isolated Python process
        probe = (
            "import sys, types, zipfile\n"
            f"pyz = {str(pyz)!r}\n"
            "sys.path.insert(0, pyz)\n"
            "import yt_dlp, yt_dlp_ejs\n"
            "entry = types.ModuleType('extractor_entry')\n"
            "with zipfile.ZipFile(pyz) as z:\n"
            "    exec(compile(z.read('__main__.py'), '__main__.py', 'exec'), entry.__dict__)\n"
            "assert entry.select({'_type': 'video', 'extractor_key': 'Youtube', 'formats': []}) == []\n"
            "print('IMPORT_OK', yt_dlp.version.__version__, yt_dlp_ejs.version)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-S", "-s", "-c", probe],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("IMPORT_OK 2026.11.23", proc.stdout)

    def test_manifest_verification_and_failure_modes(self):
        if not AAR.is_file():
            self.skipTest("Local AAR not present")
        manifest = ANDROID / "native-runtime/upstream-manifest.json"
        out = self.work / "out_manifest"
        report = self.work / "rep_manifest.json"
        meta = prep.prepare(AAR, out, report_path=report, manifest_path=manifest)
        self.assertEqual(meta["runtime_version"], "0.18.1-upstream-rev1")
        self.assertFalse(meta["rebuilt_from_source"])

        # Missing runtime archive fails explicitly (never downloads)
        with self.assertRaises(FileNotFoundError):
            prep.prepare(self.work / "missing.aar", self.work / "out_missing", manifest_path=manifest)

        # Missing manifest fails explicitly
        with self.assertRaises(FileNotFoundError):
            prep.prepare(AAR, self.work / "out_nom", manifest_path=self.work / "missing.json")

        # Tampered library digest in manifest fails explicitly
        data = json.loads(manifest.read_text("utf-8"))
        data["abis"]["arm64-v8a"]["libpython.so"]["sha256"] = "0" * 64
        bad_manifest = self.work / "bad_manifest.json"
        bad_manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            prep.prepare(AAR, self.work / "out_bad_sha", manifest_path=bad_manifest)

        # Missing ABI in manifest fails explicitly
        data2 = json.loads(manifest.read_text("utf-8"))
        del data2["abis"]["x86"]
        bad_abi = self.work / "bad_abi.json"
        bad_abi.write_text(json.dumps(data2), encoding="utf-8")
        with self.assertRaises(ValueError):
            prep.prepare(AAR, self.work / "out_bad_abi", manifest_path=bad_abi)


if __name__ == "__main__":
    unittest.main()
