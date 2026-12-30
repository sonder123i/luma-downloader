"""Offline positive and negative tests for Android license compliance gates."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "android"
TMP = ROOT / ".tmp"
SCRIPT = ANDROID / "tests/generate_license_bundle.py"

sys.path.insert(0, str(ANDROID / "tests"))
import generate_license_bundle as glb  # noqa: E402


class LicenseGateTest(unittest.TestCase):
    def setUp(self):
        TMP.mkdir(exist_ok=True)
        td = tempfile.TemporaryDirectory(dir=TMP, prefix="lic-gate-")
        self.addCleanup(td.cleanup)
        self.work = Path(td.name)

    def _cache_core(self, version, digest="hash", extra=""):
        aar = self.work / "androidx.core/core" / version / digest / f"core-{version}.aar"
        aar.parent.mkdir(parents=True)
        with zipfile.ZipFile(aar, "w") as archive:
            archive.writestr("META-INF/androidx/core/core/LICENSE.txt",
                             "Apache License\nVersion 2.0, January 2004\n" + version * 1800 + extra)

    def test_identical_cached_licenses(self):
        self._cache_core("1.20.0", "a")
        self._cache_core("1.20.0", "b")
        with patch.object(glb, "cache", self.work):
            self.assertIn("1.20.0" * 1800, glb.load_apache_text(["androidx.core:core:1.20.0"]))

    def test_conflicting_cached_licenses(self):
        self._cache_core("1.20.0", "a")
        self._cache_core("1.20.0", "b", "different")
        with patch.object(glb, "cache", self.work), self.assertRaisesRegex(SystemExit, "Conflicting LICENSE"):
            glb.load_apache_text(["androidx.core:core:1.20.0"])

    def test_multiple_core_versions(self):
        with self.assertRaisesRegex(SystemExit, "exactly one"):
            glb.load_apache_text(["androidx.core:core:1.19.1", "androidx.core:core:1.20.0"])

    def test_empty_inventory(self):
        inventory = self.work / "empty.txt"
        inventory.write_bytes(b"")
        with patch.object(sys, "argv", [str(SCRIPT), "--inventory", str(inventory)]):
            with self.assertRaisesRegex(SystemExit, "Invalid runtimeInventory"):
                glb.main()

    def test_bundle_uses_resolved_core_version(self):
        self._cache_core("1.20.0")
        inventory = self.work / "runtime.txt"
        inventory.write_text("androidx.core:core:1.20.0\n", encoding="utf8")
        out = self.work / "licenses.txt"
        argv = [str(SCRIPT), "--lite", "--internal-candidate", "--inventory", str(inventory), "--out", str(out)]
        with patch.object(glb, "cache", self.work), patch.object(sys, "argv", argv):
            glb.main()
        report = out.read_text("utf8")
        self.assertIn("androidx.core:core:1.20.0", report)
        self.assertIn("1.20.0" * 1800, report)

    def test_missing_resolved_core_aar_reports_coordinate(self):
        self._cache_core("1.19.1")
        with patch.object(glb, "cache", self.work):
            with self.assertRaisesRegex(SystemExit, r"Missing cached AAR for androidx\.core:core:1\.20\.0"):
                glb.load_apache_text(["androidx.core:core:1.20.0"])

    def test_missing_core_inventory_entry(self):
        with self.assertRaisesRegex(SystemExit, "androidx.core:core version in runtime inventory"):
            glb.load_apache_text(["androidx.core:core-ktx:1.19.1"])

    def _base_report(self):
        parts = list(glb.REQUIRED_REPORT_MARKERS)
        parts.append("https://github.com/sonder123i/luma-downloader")
        return "\n".join(parts)

    def test_real_workspace_internal_candidate_passes_and_public_blocked(self):
        out_ic = self.work / "internal_licenses.txt"
        ic = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--internal-candidate", "--out", str(out_ic)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(ic.returncode, 0, msg=ic.stderr + ic.stdout)
        text = out_ic.read_text("utf-8")
        self.assertTrue(text.startswith("INTERNAL RELEASE CANDIDATE |"))
        self.assertIn("https://github.com/sonder123i/luma-downloader/releases", text)

        # Public release MUST remain blocked while gaps are open / not uploaded
        pub = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--out", str(self.work / "pub_licenses.txt")],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertNotEqual(pub.returncode, 0)
        self.assertIn("Public release blocked by open compliance gaps", pub.stderr)
        self.assertIn("github_release_uploaded must be true", pub.stderr)

    def test_missing_gap_list_and_wrong_inventory_fail_closed(self):
        plan = json.loads((ANDROID / "licenses/source-release-plan.json").read_text("utf-8"))
        plan.pop("public_release_gaps")
        plan.update(github_release_uploaded=True, archive_count=0, archive_total_bytes=0)
        path = self.work / "incomplete.json"
        path.write_text(json.dumps(plan), encoding="utf8")
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--source-plan", str(path),
                               "--out", str(self.work / "invalid.txt")], capture_output=True, timeout=60)
        self.assertNotEqual(proc.returncode, 0)
        for reason in (b"public_release_gaps", b"archive count", b"archive byte count"):
            self.assertIn(reason, proc.stderr)
        self.assertFalse((self.work / "invalid.txt").exists())

    def test_public_release_passes_only_when_gaps_closed_and_uploaded(self):
        real_plan = json.loads((ANDROID / "licenses/source-release-plan.json").read_text("utf-8"))
        closed_plan = {
            **real_plan,
            "github_release_uploaded": True,
            "public_release_gaps": [],
        }
        plan_path = self.work / "closed_plan.json"
        plan_path.write_text(json.dumps(closed_plan), encoding="utf-8")
        out_pub = self.work / "closed_pub.txt"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--source-plan",
                str(plan_path),
                "--out",
                str(out_pub),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        first_line = out_pub.read_text("utf-8").splitlines()[0]
        self.assertFalse(first_line.startswith("INTERNAL "))

    def test_negative_missing_and_tampered_checks(self):
        manifest = ANDROID / "native-runtime/manifest.json"
        engine = ANDROID / "build/generated/webEngine"
        lock = ANDROID / "licenses/native-sources.json"
        sources = ROOT / "build/android-0.1.0-beta.1/native-review"
        plan = ANDROID / "licenses/source-release-plan.json"
        report = self._base_report()

        # Baseline passes
        errs, _ = glb.verify_native_compliance(manifest, engine, lock, sources, plan, report)
        self.assertEqual(errs, [])

        bad = json.loads(manifest.read_bytes())
        bad.update(rebuilt_from_source=False, evidence_sha256="0" * 64)
        fake = self.work / "fake.json"
        fake.write_text(json.dumps(bad), encoding="utf8")
        errs, _ = glb.verify_native_compliance(fake, engine, lock, sources, plan, report)
        self.assertIn("Native runtime not rebuilt from source", errs)
        self.assertIn("Native build evidence mismatch", errs)

        # Missing source archive directory
        errs, _ = glb.verify_native_compliance(manifest, engine, lock, self.work / "empty", plan, report)
        self.assertTrue(any("Missing source archive" in e for e in errs))

        # Tampered source archive SHA-256
        lock_data = json.loads(lock.read_text("utf-8"))
        first_key = next(iter(lock_data))
        lock_data[first_key]["sha256"] = "f" * 64
        bad_lock = self.work / "bad_lock.json"
        bad_lock.write_text(json.dumps(lock_data), encoding="utf-8")
        errs, _ = glb.verify_native_compliance(manifest, engine, bad_lock, sources, plan, report)
        self.assertTrue(any("Source archive SHA-256 mismatch" in e for e in errs))

        # Wrong runtime version between manifest and source-release plan
        plan_data = json.loads(plan.read_text("utf-8"))
        plan_data["runtime_version"] = "9.9.9-wrong"
        bad_plan = self.work / "bad_plan.json"
        bad_plan.write_text(json.dumps(plan_data), encoding="utf-8")
        errs, _ = glb.verify_native_compliance(manifest, engine, lock, sources, bad_plan, report)
        self.assertTrue(any("Runtime version mismatch" in e for e in errs))

        # Tampered native library digest
        man_data = json.loads(manifest.read_text("utf-8"))
        man_data["abis"]["arm64-v8a"]["libqjs.so"]["sha256"] = "0" * 64
        bad_man = self.work / "bad_man.json"
        bad_man.write_text(json.dumps(man_data), encoding="utf-8")
        errs, _ = glb.verify_native_compliance(bad_man, engine, lock, sources, plan, report)
        self.assertTrue(any("Native binary mismatch: arm64-v8a/libqjs.so" in e for e in errs))

        # Missing required license marker
        errs, _ = glb.verify_native_compliance(
            manifest, engine, lock, sources, plan, report.replace("certifi-2026.11.20", "omitted")
        )
        self.assertTrue(any("Missing required license/component notice marker: certifi-2026.11.20" in e for e in errs))

        # Missing source availability URL in report
        errs, _ = glb.verify_native_compliance(
            manifest, engine, lock, sources, plan, report.replace("https://github.com/sonder123i/luma-downloader", "")
        )
        self.assertTrue(any("Source availability URL missing" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
