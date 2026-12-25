"""Build the experimental A11 Android APK via Gradle and a configured Android SDK."""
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
    if not re.fullmatch("[A-F0-9]{64}", pin) or pin == DEV_CERT:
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
            or len(elements) != 1 or elements[0].get("versionCode") != 11
            or elements[0].get("versionName") != "0.11.0-a11"):
        raise SystemExit("Unexpected APK variant, identity, version or split count")
    name = elements[0]["outputFile"]
    if name != f"link-mobile-{variant}.apk" or not (folder / name).is_file():
        raise SystemExit("Missing or unexpected APK output")
    return folder / name


LICENSE_ASSET = "assets/third_party_licenses.txt"


def verify_license_asset(apk):
    try:
        with zipfile.ZipFile(apk) as z:
            raw = z.read(LICENSE_ASSET).decode("utf-8")
    except (KeyError, OSError, UnicodeDecodeError, zipfile.BadZipFile):
        raise SystemExit("Missing or unreadable bundled third-party license text")
    if "Version 2.0, January 2004" not in raw or "运行时依赖坐标总数" not in raw:
        raise SystemExit("Bundled license text is incomplete")


def verify_apk(tools, apk, app_id, pin):
    verify_license_asset(apk)
    result = subprocess.run([str(tools / "apksigner.bat"), "verify", "--verbose",
                             "--print-certs", str(apk)], capture_output=True, check=True)
    fingerprint = signer_digest(result.stdout.decode("utf8", "replace"), pin)
    subprocess.run([str(tools / "zipalign.exe"), "-c", "4", str(apk)], check=True)
    info = subprocess.check_output([str(tools / "aapt.exe"), "dump", "badging", str(apk)])
    if not info.startswith(f"package: name='{app_id}' versionCode='11' versionName='0.11.0-a11'".encode()):
        raise SystemExit("Manifest identity mismatch")
    if pin and (b"application-debuggable" in info or b"application-testOnly" in info):
        raise SystemExit("Refusing test APK")
    return fingerprint


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-id", default=APP_ID)
    ap.add_argument("--variant", default="Dev", choices=["Dev", "Release", "Debug"])
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--prompt", action="store_true", help="Read release passwords from a local terminal")
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", args.app_id):
        ap.error("Invalid application ID")
    release = args.variant == "Release"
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
    if args.offline:
        cmd.append("--offline")
    subprocess.run(cmd, check=True, cwd=here, env=env)
    variant = args.variant.lower()
    built = output_file(here / "build/outputs/apk" / variant, variant, args.app_id)
    out = project / "build/a11"
    if release:
        out /= "release"
    out.mkdir(parents=True, exist_ok=True)
    apk = out / ("Link-A11-android-release.apk" if release else "Link-A11-android.apk")
    # A previous export must stay untouched until every check succeeds.
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        candidate = Path(tmp) / apk.name
        shutil.copyfile(built, candidate)
        fingerprint = verify_apk(tools, candidate, args.app_id, pin)
        with candidate.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        os.replace(candidate, apk)
    print(f"{args.variant} {apk.name} SHA256={digest} signer={fingerprint}")


if __name__ == "__main__":
    main()
