"""M2 candidate preflight, without building, signing or installing packages."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.check_m2_android import build, check_version


class UpgradePolicy(unittest.TestCase):
    def test_code_and_source_alignment(self):
        stable = SimpleNamespace(version_code=13, version="beta.2")
        plan = dict(app_version="beta.3", version_code=14, release_tag="android-vbeta.3")
        gradle = 'versionCode = 14\nversionName = "beta.3"'
        check_version(stable, 14, "beta.3", plan, gradle)
        for code in (13, 12, 14.0):
            with self.assertRaisesRegex(SystemExit, "versionCode"):
                check_version(stable, code, "beta.3", plan, gradle)
        for name, metadata, source in (("beta.2", plan, gradle), ("beta.3", {}, gradle),
                                        ("beta.3", plan, gradle.replace("14", "13"))):
            with self.assertRaises(SystemExit):
                check_version(stable, 14, name, metadata, source)

    def test_wrong_package_code_and_debuggable(self):
        signer = ("Signer #1 certificate SHA-256 digest: "+build.RELEASE_CERT).encode()
        header = b"package: name='app.link.mobile' versionCode='14' versionName='beta.3'"
        with patch.object(build.subprocess, "run", return_value=SimpleNamespace(stdout=signer)):
            for bad in (header.replace(b"mobile", b"mobile.m1verify"), header.replace(b"14", b"13"),
                        header+b"\napplication-debuggable", header+b"\napplication-testOnly"):
                with patch.object(build.subprocess, "check_output", return_value=bad):
                    with self.assertRaises(SystemExit):
                        build.verify_identity(build.here, "sample.apk", build.APP_ID,
                                              build.RELEASE_CERT, 14, "beta.3")
