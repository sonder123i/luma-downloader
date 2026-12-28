"""M2 preflight regressions. Never invoke a compiler or install a package."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import check_m2_inputs as inputs


class CandidateInputs(unittest.TestCase):
    def test_drift_detects_added_removed_and_modified(self):
        self.assertEqual(inputs.changed({"a": "x", "b": "x", "d": "x"},
                                        {"b": "y", "c": "x", "d": "x"}), ["a", "b", "c"])

    def test_packages_match_lock_with_normalized_names(self):
        locked = [("pyside6-essentials", "6")]
        self.assertEqual(inputs.extra_packages(["PySide6_Essentials", "extra"], locked), ["extra"])

    def test_installer_requires_matching_portable(self):
        with tempfile.TemporaryDirectory(dir=inputs.ROOT/".tmp") as folder:
            base = Path(folder)
            for path in ("runtime/python/pythonw.exe", "link_downloader/assets/luma.ico", "LICENSE"):
                file = base/path
                file.parent.mkdir(exist_ok=True, parents=True)
                file.touch()
            verify = inputs.installer._verify_source_layout
            with self.assertRaises(FileNotFoundError):
                verify(base, "0.2.0")
            good = dict(version="0.2.0", format="portable-zip", target="windows-x64")
            info = base/"build-info.json"
            info.write_text(json.dumps(good))
            verify(base, "0.2.0")
            for invalid in ([], {}, dict(good, target="other"), dict(good, format="other"),
                            dict(good, version="0.1.0")):
                info.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    verify(base, "0.2.0")
            with patch.object(inputs.installer, "find_iscc", return_value=base/"ISCC.exe"), \
                    patch.object(inputs.installer.build_modern_ui, "main") as compile_ui:
                with self.assertRaisesRegex(ValueError, "build-info"):
                    inputs.installer.main(["--source-dir", folder, "--out-dir", folder,
                                           "--version", "0.2.0", "--ui-build-dir", folder])
                compile_ui.assert_not_called()
