"""Isolated unit tests for extension_host_setup (never touches real HKCU or browser profiles)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from link_downloader import extension_bridge as bridge
from link_downloader import extension_host_setup as setup

ROOT = Path(__file__).resolve().parents[1]
TEMP = ROOT / ".tmp" / "ext-host-setup-tests"
EXT_ID = "abcdefghijklmnop" * 2
OTHER_ID = "ponmlkjihgfedcba" * 2


class ExtensionHostSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        TEMP.mkdir(parents=True, exist_ok=True)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(dir=TEMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.host_dir = self.root / "host"
        self.data_dir = self.root / "data"
        self.app_root = self.root / "app"
        self.python_exe = self.root / "runtime" / "python.exe"
        self.reg = setup.InMemoryRegistry()

    def _register_kwargs(self, **overrides):
        kw = dict(
            host_dir=self.host_dir,
            python_exe=self.python_exe,
            app_root=self.app_root,
            data_dir=self.data_dir,
            extension_id=EXT_ID,
            browsers=["chrome", "edge"],
            registry=self.reg,
        )
        kw.update(overrides)
        return kw

    def test_dry_run_writes_nothing(self) -> None:
        plan = setup.apply_register(**self._register_kwargs(apply=False))
        self.assertTrue(plan["dryRun"])
        self.assertEqual(plan["launcherAction"], "create")
        self.assertEqual(plan["manifestAction"], "create")
        self.assertEqual(plan["registry"]["chrome"]["hive"], "HKCU")
        self.assertEqual(plan["registry"]["chrome"]["action"], "create")
        self.assertEqual(plan["registry"]["edge"]["action"], "create")
        self.assertFalse(self.host_dir.exists())
        self.assertEqual(self.reg.snapshot(), {})

    def test_apply_idempotent_and_launcher_pins_args(self) -> None:
        first = setup.apply_register(**self._register_kwargs(apply=True))
        self.assertFalse(first["dryRun"])
        launcher = self.host_dir / setup.LAUNCHER_NAME
        manifest = self.host_dir / setup.MANIFEST_NAME
        self.assertTrue(launcher.is_file())
        self.assertTrue(manifest.is_file())

        cmd = launcher.read_text("utf-8")
        self.assertIn(f'--extension-id "{EXT_ID}"', cmd)
        self.assertIn(f'--data-dir "{self.data_dir}"', cmd)
        self.assertIn('"%~1"', cmd)
        self.assertNotIn("%*", cmd)

        data = json.loads(manifest.read_text("utf-8"))
        self.assertEqual(data["name"], bridge.HOST)
        self.assertEqual(data["type"], "stdio")
        self.assertEqual(data["allowed_origins"], [bridge.origin_for(EXT_ID)])
        self.assertEqual(data["path"], str(launcher))

        # Re-run: fully idempotent noop
        second = setup.plan_register(**self._register_kwargs())
        self.assertEqual(second["launcherAction"], "noop")
        self.assertEqual(second["manifestAction"], "noop")
        self.assertEqual(second["registry"]["chrome"]["action"], "noop")
        self.assertEqual(second["registry"]["edge"]["action"], "noop")

    def test_rejects_invalid_params_and_origin(self) -> None:
        with self.assertRaisesRegex(ValueError, "extension_id"):
            setup.plan_register(**self._register_kwargs(extension_id="bad-id"))
        with self.assertRaisesRegex(ValueError, "origin"):
            setup.plan_register(**self._register_kwargs(origin=bridge.origin_for(OTHER_ID)))
        with self.assertRaisesRegex(ValueError, "host_dir"):
            setup.plan_register(**self._register_kwargs(host_dir="relative/host"))
        with self.assertRaisesRegex(ValueError, "data_dir"):
            setup.plan_register(**self._register_kwargs(data_dir="relative/data"))
        with self.assertRaisesRegex(ValueError, "python_exe"):
            setup.plan_register(**self._register_kwargs(python_exe=str(self.root / "bad&cmd" / "python.exe")))
        with self.assertRaisesRegex(ValueError, "browser"):
            setup.plan_register(**self._register_kwargs(browsers=["firefox"]))

    def test_rejects_symlink_or_reparse_point(self) -> None:
        target = self.host_dir / setup.MANIFEST_NAME
        with mock.patch.object(setup, "_is_reparse_or_symlink", side_effect=lambda p: Path(p) == target):
            with self.assertRaisesRegex(ValueError, "manifest_symlink"):
                setup.plan_register(**self._register_kwargs())
            with self.assertRaisesRegex(ValueError, "manifest_symlink"):
                setup.plan_uninstall(host_dir=self.host_dir, extension_id=EXT_ID, registry=self.reg)

    def test_conflict_detection_blocks_overwrite_and_uninstall(self) -> None:
        other_manifest = str(self.root / "other" / setup.MANIFEST_NAME)
        self.reg.set_default(setup.HKCU_KEYS["chrome"], other_manifest)

        reg_plan = setup.plan_register(**self._register_kwargs())
        self.assertEqual(reg_plan["registry"]["chrome"]["action"], "conflict")
        with self.assertRaisesRegex(ValueError, "registry_conflict"):
            setup.apply_register(**self._register_kwargs(apply=True))

        un_plan = setup.plan_uninstall(host_dir=self.host_dir, extension_id=EXT_ID, registry=self.reg)
        self.assertEqual(un_plan["registry"]["chrome"]["action"], "conflict")
        with self.assertRaisesRegex(ValueError, "registry_conflict"):
            setup.apply_uninstall(host_dir=self.host_dir, extension_id=EXT_ID, apply=True, registry=self.reg)
        # Existing unrelated key must survive untouched.
        self.assertEqual(self.reg.get_default(setup.HKCU_KEYS["chrome"]), other_manifest)

    def test_uninstall_removes_only_matching_entries(self) -> None:
        setup.apply_register(**self._register_kwargs(apply=True))
        dry = setup.apply_uninstall(
            host_dir=self.host_dir, extension_id=EXT_ID, apply=False, registry=self.reg
        )
        self.assertTrue(dry["dryRun"])
        self.assertEqual(dry["manifestAction"], "remove")
        self.assertEqual(dry["registry"]["chrome"]["action"], "remove")
        self.assertTrue((self.host_dir / setup.MANIFEST_NAME).exists())

        done = setup.apply_uninstall(
            host_dir=self.host_dir, extension_id=EXT_ID, apply=True, registry=self.reg
        )
        self.assertFalse(done["dryRun"])
        self.assertFalse((self.host_dir / setup.MANIFEST_NAME).exists())
        self.assertFalse((self.host_dir / setup.LAUNCHER_NAME).exists())
        self.assertEqual(self.reg.snapshot(), {})

    def test_cli_defaults_to_dry_run(self) -> None:
        with mock.patch("sys.stdout") as fake_out:
            rc = setup.main([
                "register",
                "--host-dir", str(self.host_dir),
                "--python-exe", str(self.python_exe),
                "--app-root", str(self.app_root),
                "--data-dir", str(self.data_dir),
                "--extension-id", EXT_ID,
            ])
        self.assertEqual(rc, 0)
        self.assertFalse(self.host_dir.exists())


if __name__ == "__main__":
    unittest.main()
