"""Offline tests. Never sign an APK, read credentials, or use a real key."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

android = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(android))
import build as builder


class BuildPolicy(unittest.TestCase):
    def setUp(self):
        work = android.parent / ".tmp"
        work.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=work)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "workspace"
        self.root.mkdir()
        self.dummy = self.root.parent / "mock"
        self.dummy.write_text("placeholder")
        self.env = {"LUMA_ANDROID_"+k: "placeholder" for k in builder.SIGNING_KEYS}
        self.env.update(LUMA_ANDROID_KEYSTORE=str(self.dummy), LUMA_ANDROID_CERT_SHA256=builder.RELEASE_CERT)

    def test_required_inputs(self):
        self.assertEqual(builder.release_pin(self.env, builder.APP_ID, self.root), builder.RELEASE_CERT)
        for key in self.env:
            with self.subTest(key=key), self.assertRaises(SystemExit):
                builder.release_pin({**self.env, key: " "}, builder.APP_ID, self.root)

    def test_never_sign_fixture_or_dev_key(self):
        with self.assertRaises(SystemExit):
            builder.release_pin(self.env, builder.APP_ID+".fixture", self.root)
        for field, value in (("ALIAS","AndroidDebugKey"), ("CERT_SHA256",builder.DEV_CERT),
                             ("CERT_SHA256","Z"*64), ("CERT_SHA256","A"*64), ("KEYSTORE","relative.jks")):
            with self.subTest(field=field), self.assertRaises(SystemExit):
                builder.release_pin({**self.env,"LUMA_ANDROID_"+field:value}, builder.APP_ID, self.root)

    def test_workspace_key_rejected(self):
        fake = self.root / "local.jks"
        fake.touch()
        with self.assertRaises(SystemExit):
            builder.release_pin({**self.env,"LUMA_ANDROID_KEYSTORE":str(fake)}, builder.APP_ID, self.root)

    def test_certificate_pin_and_signer_count(self):
        cert = "Signer #1 certificate SHA-256 digest: " + "a"*64
        self.assertEqual(builder.signer_digest(cert, "A"*64), "A"*64)
        for report in ("",cert+"\n"+cert,cert[:-1],cert.replace("digest","other")):
            with self.assertRaises(SystemExit):
                builder.signer_digest(report, "A"*64)
        with self.assertRaises(SystemExit):
            builder.signer_digest(cert, "B"*64)

    def test_output_matches_exact_variant(self):
        apk = self.root/"link-mobile-release.apk"
        apk.touch()
        (self.root/"a-stale.apk").touch()
        entry = dict(versionName=builder.VERSION_NAME, versionCode=builder.VERSION_CODE, outputFile=apk.name)
        metadata = dict(applicationId=builder.APP_ID, variantName="release", elements=[entry])
        path = self.root/"output-metadata.json"
        path.write_text(json.dumps(metadata))
        self.assertEqual(builder.output_file(self.root,"release",builder.APP_ID), apk)
        for diff in (dict(variantName="debug"), dict(applicationId="wrong"), dict(elements=[]),
                     dict(elements=[entry,entry]), dict(elements=[dict(entry,outputFile="../other.apk")]),
                     dict(elements=[dict(entry,versionName="0.11.0-a11")]),
                     dict(elements=[dict(entry,versionCode=11)])):
            path.write_text(json.dumps({**metadata,**diff}))
            with self.assertRaises(SystemExit):
                builder.output_file(self.root,"release",builder.APP_ID)

    def test_default_is_dev_release_without_env_stops_before_build(self):
        with patch.dict(os.environ,{},clear=True), patch.object(sys,"argv",["build.py","--variant","Release"]), \
                patch.object(builder.subprocess,"run") as runner:
            with self.assertRaisesRegex(SystemExit,"not configured"):
                builder.main()
            runner.assert_not_called()
        with patch.dict(os.environ,self.env,clear=True), patch.object(sys,"argv",["build.py"]), \
                patch.object(builder,"resolve_environment",return_value=(self.root,)*3), \
                patch.object(builder.subprocess,"run",side_effect=RuntimeError("stop")) as runner:
            with self.assertRaisesRegex(RuntimeError,"stop"):
                builder.main()
            self.assertIn("assembleDev",runner.call_args.args[0])
            self.assertFalse(set(self.env) & runner.call_args.kwargs["env"].keys())

    def test_permission_inventory(self):
        permissions = builder.SYSTEM_PERMISSIONS | {builder.APP_ID + ".DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"}
        report = "".join(f"uses-permission: name='{name}'\n" for name in permissions)
        builder.verify_permissions(report, builder.APP_ID)
        for invalid in ("", report + "uses-permission: name='android.permission.CAMERA'",
                        report + "uses-permission-sdk-23: name='android.permission.READ_SMS'"):
            with self.assertRaises(SystemExit):
                builder.verify_permissions(invalid, builder.APP_ID)

    def test_license_asset_required(self):
        import zipfile
        apk = self.root / "sample.apk"
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("AndroidManifest.xml", b"manifest")
        with self.assertRaises(SystemExit):
            builder.verify_license_asset(apk)
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr(builder.LICENSE_ASSET, "incomplete")
        with self.assertRaises(SystemExit):
            builder.verify_license_asset(apk)
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr(builder.LICENSE_ASSET, "Version 2.0, January 2004 ... 运行时依赖坐标总数：106")
        builder.verify_license_asset(apk)
        builder.verify_license_asset(apk, release=True)

        # INTERNAL DRAFT is always forbidden for Release
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr(builder.LICENSE_ASSET, "INTERNAL DRAFT\nVersion 2.0, January 2004 ... 运行时依赖坐标总数：166")
        with self.assertRaises(SystemExit):
            builder.verify_license_asset(apk, release=True)
        with self.assertRaises(SystemExit):
            builder.verify_license_asset(apk, release=True, internal_candidate=True)

        # INTERNAL RELEASE CANDIDATE allowed only when explicitly requested
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr(builder.LICENSE_ASSET, "INTERNAL RELEASE CANDIDATE\nVersion 2.0, January 2004 ... 运行时依赖坐标总数：166")
        with self.assertRaises(SystemExit):
            builder.verify_license_asset(apk, release=True, internal_candidate=False)
        builder.verify_license_asset(apk, release=True, internal_candidate=True)

    def test_internal_candidate_flag_forwards_gradle_property(self):
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", ["build.py", "--variant", "Dev", "--internal-candidate"]):
            with self.assertRaises(SystemExit):
                builder.main()
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", ["build.py", "--variant", "Release", "--internal-candidate", "--offline"]), \
                patch.object(builder, "project", self.root), \
                patch.object(builder, "resolve_environment", return_value=(self.root,) * 3), \
                patch.object(builder.subprocess, "run", side_effect=RuntimeError("stop")) as runner:
            with self.assertRaisesRegex(RuntimeError, "stop"):
                builder.main()
            args = runner.call_args.args[0]
            self.assertIn("assembleRelease", args)
            self.assertIn("-PinternalCandidate=true", args)
            self.assertIn("--offline", args)

    def test_candidate_metadata_and_draft_guard(self):
        text = (android / "build.gradle.kts").read_text(encoding="utf8")
        self.assertIn(builder.RELEASE_CERT, text)
        self.assertIn(f"versionCode = {builder.VERSION_CODE}", text)
        self.assertIn(f'versionName = "{builder.VERSION_NAME}"', text)
        guard = text.split('tasks.register("verifyReleaseIdentity")', 1)[1].split('check(releaseReady)', 1)[0]
        self.assertIn('check(!notices.readText().startsWith("INTERNAL DRAFT"))', guard)

    def test_gradle_release_is_separate(self):
        text = (android/"build.gradle.kts").read_text(encoding="utf8")
        block = text.split("buildTypes {",1)[1].split('create("dev")',1)[0]
        self.assertIn('signingConfigs.findByName("production")',block)
        self.assertNotIn('getByName("dev")',block)
        self.assertIn("dependsOn(verifyReleaseIdentity)",text)
        self.assertIn('preReleaseBuild',text)
        props = (android/"gradle/wrapper/gradle-wrapper.properties").read_text()
        self.assertRegex(props,r"(?m)^distributionSha256Sum=[a-f0-9]{64}$")
        self.assertIn("validateDistributionUrl=true",props)

    def test_stage_release_flag_forwards_gradle_property(self):
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", ["build.py", "--variant", "Dev", "--stage-release"]):
            with self.assertRaises(SystemExit):
                builder.main()
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(sys, "argv", ["build.py", "--variant", "Release", "--stage-release", "--offline"]), \
                patch.object(builder, "project", self.root), \
                patch.object(builder, "resolve_environment", return_value=(self.root,) * 3), \
                patch.object(builder.subprocess, "run", side_effect=RuntimeError("stop")) as runner:
            with self.assertRaisesRegex(RuntimeError, "stop"):
                builder.main()
            args = runner.call_args.args[0]
            self.assertIn("assembleRelease", args)
            self.assertIn("-PstageRelease=true", args)
            self.assertIn("--offline", args)


if __name__=="__main__":
    unittest.main()
