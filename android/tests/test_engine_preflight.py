"""Offline checks for contributor builds. No SDK, signing material or Gradle required."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from android.engine import prepare as prep


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(__file__).resolve().parents[2] / ".tmp"
        tmp.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.aar = root / "fixture.aar"
        self.manifest = root / "manifest.json"
        self.out = root / "generated"
        self.report = root / "report.json"
        runtime = io.BytesIO()
        with zipfile.ZipFile(runtime, "w") as z:
            z.writestr("lib/example.py", b"")
        abis = {}
        with zipfile.ZipFile(self.aar, "w") as z:
            for abi in prep.ABIS:
                abis[abi] = {}
                for name in prep.NATIVE_FILES:
                    data = runtime.getvalue() if name.endswith(".zip.so") else b"fixture"
                    z.writestr(f"jni/{abi}/{name}", data)
                    abis[abi][name] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.spec = dict(schema_version=1, runtime_version="fixture", rebuilt_from_source=True,
                         source_aar=dict(sha256=prep._sha256(self.aar)), abis=abis)
        self.manifest.write_text(json.dumps(self.spec), encoding="utf8")

    def build(self):
        return prep.prepare(self.aar, self.out, manifest_path=self.manifest, report_path=self.report)

    def test_late_library_mismatch_preserves_previous_outputs(self):
        old = self.out / "jni" / prep.ABIS[0] / "libpython.so"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"existing")
        self.report.write_bytes(b"previous report")
        self.spec["abis"][prep.ABIS[-1]]["libqjs.so"]["sha256"] = "0" * 64
        self.manifest.write_text(json.dumps(self.spec), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            self.build()
        self.assertEqual(old.read_bytes(), b"existing")
        self.assertEqual(self.report.read_bytes(), b"previous report")
        self.assertFalse((self.out / "assets").exists())

    def test_invalid_package_writes_nothing(self):
        with patch.object(prep, "_collect_entries", side_effect=ValueError("package mismatch")):
            with self.assertRaisesRegex(ValueError, "package mismatch"):
                self.build()
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())

    def test_incomplete_distribution_is_rejected(self):
        with patch.object(prep.md, "distribution") as dist:
            dist.return_value.version = "1"
            dist.return_value.files = []
            with self.assertRaisesRegex(ValueError, "incomplete"):
                prep._collect_entries(Path(__file__), [("fixture", "1")])

    def test_missing_extractor_fails_before_output(self):
        with self.assertRaises(FileNotFoundError):
            prep.prepare(self.aar, self.out, entry_script=self.out / "missing.py",
                         manifest_path=self.manifest)
        self.assertFalse(self.out.exists())

    def test_check_only_never_creates_output(self):
        with patch.object(prep, "_collect_entries", return_value=[("__main__.py", Path(__file__))]):
            prep.main([str(self.aar), "--manifest", str(self.manifest), "--check-only"])
        self.assertFalse(self.out.exists())
        self.assertEqual(set(self.aar.parent.iterdir()), {self.aar, self.manifest})

    def test_preflight_rejects_ambiguous_cli_arguments(self):
        from contextlib import redirect_stderr
        base = [str(self.aar), "--manifest", str(self.manifest)]
        for args in (base, [str(self.aar), "--check-only"],
                     [*base, "--check-only", "--report", str(self.report)],
                     [str(self.aar), str(self.out), "--manifest", str(self.manifest), "--check-only"]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
                prep.main(args)
            self.assertEqual(err.exception.code, 2)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())

    def test_check_only_rejects_wrong_aar_with_actionable_error(self):
        from contextlib import redirect_stderr
        self.spec["source_aar"]["sha256"] = "0" * 64
        self.manifest.write_text(json.dumps(self.spec), encoding="utf8")
        message = io.StringIO()
        with redirect_stderr(message), self.assertRaises(SystemExit) as err:
            prep.main([str(self.aar), "--manifest", str(self.manifest), "--check-only"])
        self.assertEqual(err.exception.code, 1)
        self.assertIn("SHA-256 mismatch", message.getvalue())
        self.assertIn("BUILDING.md", message.getvalue())
        self.assertFalse(self.out.exists())

    def seed_outputs(self):
        old = self.out / "jni" / prep.ABIS[0] / "libpython.so"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"previous library")
        (self.out / "assets").mkdir()
        (self.out / "assets/extractor.pyz").write_bytes(b"previous extractor")
        (self.out / "local-note.txt").write_bytes(b"unmanaged")
        self.report.write_bytes(b"previous report")
        return self.snapshot()

    def snapshot(self):
        return {p.relative_to(self.out.parent): p.read_bytes()
                for p in self.out.parent.rglob("*") if p.is_file()}

    def test_zip_write_failure_preserves_resources_and_report(self):
        before = self.seed_outputs()

        def fail_after_write(path, entries):
            path.write_bytes(b"incomplete")
            raise OSError("simulated full disk")

        with patch.object(prep, "_write_reproducible_zip", side_effect=fail_after_write):
            with self.assertRaisesRegex(OSError, "simulated full disk"):
                self.build()
        self.assertEqual(self.snapshot(), before)

    def test_report_replace_failure_rolls_back_every_resource(self):
        before = self.seed_outputs()
        replace = Path.replace
        installed = []

        def fail_report(src, target):
            if target == self.report:
                raise PermissionError("simulated report lock")
            if self.out in target.parents:
                installed.append(target)
            return replace(src, target)

        with patch.object(Path, "replace", fail_report):
            with self.assertRaisesRegex(PermissionError, "simulated report lock"):
                self.build()
        self.assertEqual(len(set(installed)), 17)
        self.assertEqual(self.snapshot(), before)

    def test_conflicting_report_rejected_before_publication(self):
        before = self.seed_outputs()
        with self.assertRaisesRegex(ValueError, "overlap"):
            prep.prepare(self.aar, self.out, manifest_path=self.manifest,
                         report_path=self.out / "assets/extractor.pyz")
        self.assertEqual(self.snapshot(), before)

    def test_normal_replacement_keeps_unmanaged_file(self):
        self.seed_outputs()
        report = self.build()
        self.assertEqual(json.loads(self.report.read_bytes()), report)
        self.assertEqual((self.out / "local-note.txt").read_bytes(), b"unmanaged")
        self.assertEqual(len(self.snapshot()), 21)

    def test_backup_failure_precedes_any_replacement(self):
        before = self.seed_outputs()
        with patch.object(prep.shutil, "copy2", side_effect=OSError("simulated backup failure")), \
                patch.object(Path, "replace") as replace:
            with self.assertRaisesRegex(OSError, "simulated backup failure"):
                self.build()
            replace.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_failed_restore_keeps_the_recoverable_copy(self):
        self.seed_outputs()
        replace = Path.replace
        old = self.out / "assets/extractor.pyz"

        def fail_twice(src, target):
            if target == self.report:
                raise PermissionError("simulated report lock")
            if target == old and any(p.startswith(".engine-restore-") for p in src.parts):
                raise PermissionError("simulated restore lock")
            return replace(src, target)

        with patch.object(Path, "replace", fail_twice):
            with self.assertRaisesRegex(OSError, "Recovery files kept") as exc:
                self.build()
        recovery, = self.out.parent.glob(".engine-restore-*")
        self.assertIn(str(recovery), str(exc.exception))
        self.assertEqual((recovery / "generated/assets/extractor.pyz").read_bytes(), b"previous extractor")
        self.assertEqual(self.report.read_bytes(), b"previous report")
        self.assertEqual((self.out / "jni" / prep.ABIS[0] / "libpython.so").read_bytes(), b"previous library")
        self.assertEqual((self.out / "local-note.txt").read_bytes(), b"unmanaged")
        self.assertFalse(list(self.out.parent.glob(".engine-stage-*")))

    def test_report_cannot_replace_input_manifest(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "overlap"):
            prep.prepare(self.aar, self.out, manifest_path=self.manifest, report_path=self.manifest)
        self.assertEqual(self.snapshot(), before)

    def test_success_writes_matching_report(self):
        with patch.object(prep, "_collect_entries", return_value=[("__main__.py", Path(__file__))]):
            report = self.build()
        self.assertEqual(report["native_libraries"], self.spec["abis"])
        self.assertEqual(json.loads(self.report.read_text("utf8")), report)
        for abi in prep.ABIS:
            for name in prep.NATIVE_FILES:
                path = self.out / "jni" / abi / name
                self.assertEqual(prep._sha256(path), self.spec["abis"][abi][name]["sha256"])
        self.assertEqual(prep._sha256(self.out / "assets/extractor.pyz"), report["extractor_pyz"]["sha256"])
