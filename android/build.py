"""Build the beta Android APK via Gradle and a configured Android SDK."""
import argparse
import getpass
import hashlib
import json
import re
import sys
import tempfile
import os
import zipfile
from pathlib import Path
import shutil
import subprocess

here = Path(__file__).resolve().parent
project = here.parent


def resolve_environment():
    sdk_raw = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    local_props = here / "local.properties"
    if not sdk_raw and local_props.is_file():
        for line in local_props.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("sdk.dir="):
                sdk_raw = line.split("=", 1)[1].strip().replace("\\:", ":").replace("\\\\", "\\")
                break
    if not sdk_raw:
        raise SystemExit("Set ANDROID_HOME (or sdk.dir in android/local.properties) to your Android SDK path.")
    sdk = Path(sdk_raw)
    tools = sdk / "build-tools/36.0.0"
    if not (tools / "apksigner.bat").is_file():
        raise SystemExit(f"Android SDK Build Tools 36.0.0 not found under {tools}")

    java_raw = os.environ.get("JAVA_HOME")
    if not java_raw:
        raise SystemExit("Set JAVA_HOME to a JDK 21 installation (required by AGP 9.1 / Gradle 9.4).")
    java_home = Path(java_raw)
    if not (java_home / "bin/java.exe").is_file():
        raise SystemExit(f"JDK not found at JAVA_HOME={java_home}")
    return sdk, tools, java_home


APP_ID = "app.link.mobile"
RELEASE_CERT = "8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A"
VERSION_CODE = 20
VERSION_NAME = "0.1.0-beta.9"
SIGNING_KEYS = ("KEYSTORE", "ALIAS", "STORE_PASSWORD", "KEY_PASSWORD", "CERT_SHA256")
DEV_CERT = "A9C2BF81F7472858A066AEFF1C727D7F2751FA24E4BBB28DA14082C616950F6C"


def find_gradle():
    wrapper = here / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if not wrapper.is_file():
        raise SystemExit("Missing project Gradle Wrapper. Restore android/gradle and gradlew scripts.")
    return wrapper


def release_pin(env, app_id, root):
    if app_id != APP_ID:
        raise SystemExit("Release application ID override forbidden")
    if any(not env.get("LUMA_ANDROID_" + name, "").strip() for name in SIGNING_KEYS):
        raise SystemExit("Release signing not configured. See android/RELEASE.md")
    store = Path(env["LUMA_ANDROID_KEYSTORE"])
    if not store.is_absolute() or not store.is_file() or store.resolve().is_relative_to(root.resolve()):
        raise SystemExit("Use an existing absolute keystore path outside the workspace")
    pin = env["LUMA_ANDROID_CERT_SHA256"].upper()
    if (not re.fullmatch("[A-F0-9]{64}", pin)
            or pin == DEV_CERT.upper() or pin != RELEASE_CERT.upper()):
        raise SystemExit("Invalid or development release certificate pin")
    if env["LUMA_ANDROID_ALIAS"].lower() == "androiddebugkey":
        raise SystemExit("Development alias forbidden")
    return pin


def signer_digest(report, expected):
    found = re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([a-fA-F0-9]{64})\s*$",
                       report, re.MULTILINE)
    if len(found) != 1 or (expected and found[0].upper() != expected):
        raise SystemExit("APK certificate SHA-256 mismatch or signer count invalid")
    return found[0].upper()


def output_file(folder, variant, app_id):
    metadata = json.loads((folder / "output-metadata.json").read_text(encoding="utf8"))
    elements = metadata.get("elements", [])
    if (metadata.get("applicationId") != app_id or metadata.get("variantName") != variant
            or len(elements) != 1 or elements[0].get("versionCode") != VERSION_CODE
            or elements[0].get("versionName") != VERSION_NAME):
        raise SystemExit("Unexpected APK variant, identity, version or split count")
    name = elements[0]["outputFile"]
    if name != f"link-mobile-{variant}.apk" or not (folder / name).is_file():
        raise SystemExit("Missing or unexpected APK output")
    return folder / name


LICENSE_ASSET = "assets/third_party_licenses.txt"


def verify_license_asset(apk, internal_candidate=False, release=False):
    try:
        with zipfile.ZipFile(apk) as z:
            raw = z.read(LICENSE_ASSET).decode("utf-8")
    except (KeyError, OSError, UnicodeDecodeError, zipfile.BadZipFile):
        raise SystemExit("Missing or unreadable bundled third-party license text")
    if "Version 2.0, January 2004" not in raw or "运行时依赖坐标总数" not in raw:
        raise SystemExit("Bundled license text is incomplete")
    if release:
        if raw.startswith("INTERNAL DRAFT"):
            raise SystemExit("INTERNAL DRAFT license text forbidden for Release")
        if not internal_candidate and raw.startswith("INTERNAL RELEASE CANDIDATE"):
            raise SystemExit("INTERNAL RELEASE CANDIDATE license text forbidden for public Release")


SYSTEM_PERMISSIONS = frozenset("android.permission." + name for name in (
    "INTERNET", "WAKE_LOCK", "FOREGROUND_SERVICE", "FOREGROUND_SERVICE_DATA_SYNC",
    "FOREGROUND_SERVICE_SPECIAL_USE", "POST_NOTIFICATIONS", "ACCESS_NETWORK_STATE",
    "CHANGE_WIFI_MULTICAST_STATE", "REQUEST_INSTALL_PACKAGES",
))


def verify_permissions(report, app_id):
    expected = SYSTEM_PERMISSIONS | {app_id + ".DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"}
    actual = set()
    for line in report.splitlines():
        if line.strip().startswith("uses-permission"):
            match = re.match(r"uses-permission: name='([^']+)'", line.strip())
            if not match:
                raise SystemExit("Unrecognized permission declaration")
            actual.add(match[1])
    if actual != expected:
        raise SystemExit("APK permissions differ from reviewed inventory")


def verify_identity(tools, apk, app_id, pin, version_code, version_name):
    result = subprocess.run([str(tools / "apksigner.bat"), "verify", "--verbose",
                             "--print-certs", str(apk)], capture_output=True, check=True, timeout=40)
    fingerprint = signer_digest(result.stdout.decode("utf8", "replace"), pin)
    info = subprocess.check_output([str(tools / "aapt.exe"), "dump", "badging", str(apk)], timeout=15)
    if not info.startswith(f"package: name='{app_id}' versionCode='{version_code}' versionName='{version_name}'".encode()):
        raise SystemExit("Manifest identity mismatch")
    if pin and (b"application-debuggable" in info or b"application-testOnly" in info):
        raise SystemExit("Refusing test APK")
    return fingerprint


def verify_apk(tools, apk, app_id, pin, internal_candidate=False):
    verify_license_asset(apk, internal_candidate=internal_candidate, release=bool(pin))
    fingerprint = verify_identity(tools, apk, app_id, pin, VERSION_CODE, VERSION_NAME)
    subprocess.run([str(tools / "zipalign.exe"), "-c", "4", str(apk)], check=True, timeout=15)
    verify_permissions(subprocess.check_output(
        [str(tools / "aapt.exe"), "dump", "permissions", str(apk)], timeout=15).decode("utf8"), app_id)
    return fingerprint


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-id", default=APP_ID)
    ap.add_argument("--variant", default="Dev", choices=["Dev", "Release", "Debug"])
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--prompt", action="store_true", help="Read release passwords from a local terminal")
    ap.add_argument(
        "--internal-candidate",
        action="store_true",
        help="Allow local internal Release candidate license marker (never for public release)",
    )
    ap.add_argument(
        "--stage-release",
        action="store_true",
        help="Stage a public Release candidate while corresponding sources are being published",
    )
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", args.app_id):
        ap.error("Invalid application ID")
    release = args.variant == "Release"
    if args.internal_candidate and not release:
        ap.error("--internal-candidate requires --variant Release")
    if args.stage_release and not release:
        ap.error("--stage-release requires --variant Release")
    if args.stage_release and args.internal_candidate:
        ap.error("--stage-release conflicts with --internal-candidate")
    env = os.environ.copy()
    if args.prompt:
        if not release or not sys.stdin.isatty():
            ap.error("--prompt requires Release and an interactive terminal")
        env["LUMA_ANDROID_STORE_PASSWORD"] = getpass.getpass("Keystore password: ")
        env["LUMA_ANDROID_KEY_PASSWORD"] = getpass.getpass("Key password (empty = same): ") or env["LUMA_ANDROID_STORE_PASSWORD"]
    pin = release_pin(env, args.app_id, project) if release else None
    if not release:
        for key in SIGNING_KEYS:
            env.pop("LUMA_ANDROID_" + key, None)
    sdk, tools, java_home = resolve_environment()
    env["ANDROID_HOME"] = str(sdk)
    env["JAVA_HOME"] = str(java_home)
    cmd = [str(find_gradle()), "--no-daemon", "--no-configuration-cache", "--console=plain",
           f"-PlinkAppId={args.app_id}", "assemble" + args.variant]
    if args.internal_candidate:
        cmd.append("-PinternalCandidate=true")
    if args.stage_release:
        cmd.append("-PstageRelease=true")
    if args.offline:
        cmd.append("--offline")
    subprocess.run(cmd, check=True, cwd=here, env=env)
    variant = args.variant.lower()
    built = output_file(here / "build/outputs/apk" / variant, variant, args.app_id)
    out = project / "build" / f"android-{VERSION_NAME}"
    if release:
        out /= "release"
    out.mkdir(parents=True, exist_ok=True)
    suffix = "-internal-candidate" if args.internal_candidate else ""
    apk = out / f"Link-{VERSION_NAME}-android-{variant}{suffix}.apk"
    # A previous export must stay untouched until every check succeeds.
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        candidate = Path(tmp) / apk.name
        shutil.copyfile(built, candidate)
        fingerprint = verify_apk(tools, candidate, args.app_id, pin, internal_candidate=args.internal_candidate)
        with candidate.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        os.replace(candidate, apk)
    print(f"{args.variant} {apk.name} SHA256={digest} signer={fingerprint}")


if __name__ == "__main__":
    main()
