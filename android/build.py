"""Build the experimental A11 Android APK via Gradle and a configured Android SDK."""
import argparse
import os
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


def find_gradle():
    wrapper = here / ("gradlew.bat" if os.name == "nt" else "gradlew")
    if wrapper.is_file():
        return wrapper
    gradle_home = os.environ.get("GRADLE_HOME")
    if gradle_home:
        candidate = Path(gradle_home) / "bin" / ("gradle.bat" if os.name == "nt" else "gradle")
        if candidate.is_file():
            return candidate
    # Only accept the exact pinned Gradle version from the local wrapper cache.
    exe = "gradle.bat" if os.name == "nt" else "gradle"
    for cand in sorted(Path.home().glob(f".gradle/wrapper/dists/gradle-9.4.1-bin/*/gradle-9.4.1/bin/{exe}")):
        return cand
    found = shutil.which("gradle.bat" if os.name == "nt" else "gradle")
    if found:
        return Path(found)
    raise FileNotFoundError(
        "Gradle 9.4.1 not found. Run `gradle wrapper --gradle-version 9.4.1` once, "
        "set GRADLE_HOME, or install Gradle 9.4.1 on PATH."
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-id", default="app.link.mobile")
    ap.add_argument("--variant", default="Release", choices=["Release", "Debug"])
    args = ap.parse_args()

    sdk, tools, java_home = resolve_environment()
    out = project / "build/a11"
    tmp = project / ".tmp/a01"
    out.mkdir(parents=True, exist_ok=True)
    tmp.mkdir(parents=True, exist_ok=True)

    # Ensure dev keystore exists cleanly outside Android assets
    key = tmp / "debug.keystore"
    if not key.exists():
        keytool = java_home / "bin/keytool.exe"
        subprocess.run([
            str(keytool), "-genkeypair", "-keystore", str(key), "-alias", "androiddebugkey",
            "-storepass", "android", "-keypass", "android", "-keyalg", "RSA", "-keysize", "2048",
            "-validity", "3650", "-dname", "CN=Android Debug,O=Link,C=CN",
        ], check=True)

    env = os.environ.copy()
    env["ANDROID_HOME"] = str(sdk)
    env["JAVA_HOME"] = str(java_home)

    gradle = find_gradle()
    task = f"assemble{args.variant}"
    cmd = [str(gradle), "--no-daemon", "--console=plain", f"-PlinkAppId={args.app_id}", task]
    subprocess.run(cmd, check=True, cwd=here, env=env)

    folder_name = args.variant.lower()
    candidates = sorted((here / f"build/outputs/apk/{folder_name}").glob("*.apk"))
    if not candidates:
        raise FileNotFoundError(f"No APK produced in build/outputs/apk/{folder_name}")
    built = candidates[0]

    apk = out / "Link-A11-android.apk"
    shutil.copy2(built, apk)
    idsig = built.with_name(built.name + ".idsig")
    if idsig.exists():
        shutil.copy2(idsig, apk.with_name(apk.name + ".idsig"))

    subprocess.run([str(tools / "apksigner.bat"), "verify", "--verbose", str(apk)], check=True)
    subprocess.run([str(tools / "zipalign.exe"), "-c", "4", str(apk)], check=True)
    print(apk)


if __name__ == "__main__":
    main()
