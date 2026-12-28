"""Offline Android upgrade preflight. Does not load keystores or publish."""
import argparse
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from android import build
from link_downloader import update_manifest


def check_version(previous, code, name, plan, gradle):
    if type(code) is not int or not previous.version_code < code <= 2100000000:
        raise SystemExit("Candidate versionCode must increase")
    if not name or name == previous.version:
        raise SystemExit("Candidate needs a distinct version name")
    for field, value in (("versionCode", str(code)), ("versionName", json.dumps(name))):
        if re.findall(r"^\s*"+field+r"\s*=\s*(\S+)\s*$", gradle, re.MULTILINE) != [value]:
            raise SystemExit("Gradle identity mismatch")
    if (plan.get("app_version"), plan.get("version_code"), plan.get("release_tag")) != (
            name, code, "android-v"+name):
        raise SystemExit("Source release plan mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="APK for the signed stable manifest")
    parser.add_argument("--candidate", type=Path, help="Next release APK; omit for configuration only")
    args = parser.parse_args()
    stable = json.loads((build.here/"update/stable.json").read_text("utf8"))
    info = update_manifest.verify_manifest(stable, update_manifest.load_trusted_keys(),
                                           current_version_code=0, expected_channel="stable")
    update_manifest.verify_artifact_file(args.baseline, info)
    _, tools, _ = build.resolve_environment()
    cert = build.verify_identity(tools, args.baseline, build.APP_ID, build.RELEASE_CERT,
                                 info.version_code, info.version)
    print("PASS signed baseline", info.version, info.version_code, cert[:16], flush=True)
    plan = json.loads((build.here/"licenses/source-release-plan.json").read_text("utf8"))
    check_version(info, build.VERSION_CODE, build.VERSION_NAME, plan,
                  (build.here/"build.gradle.kts").read_text("utf8"))
    print("PASS candidate configuration", build.VERSION_NAME, build.VERSION_CODE, flush=True)
    if args.candidate is None:
        print("NOT TESTED: candidate APK signature and manifest")
        return
    build.verify_apk(tools, args.candidate, build.APP_ID, cert)
    print("PASS candidate APK identity and signer continuity")


if __name__ == "__main__":
    main()
