"""Build the Stage 2 (Kotlin + Jetpack Compose + Material 3 Expressive) APK via local Gradle & SDK."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
project = here.parent
sdk = Path(os.environ.get("ANDROID_HOME", "E:/AndroidSdk"))
tools = sdk / "build-tools/36.0.0"

# Prefer JDK 21 for AGP 9.1 / Gradle 9.4; fallback to existing JAVA_HOME.
jdk21 = Path("C:/Program Files/Eclipse Adoptium/jdk-21.0.12.101-hotspot")
java_home = jdk21 if jdk21.is_dir() else Path(os.environ["JAVA_HOME"])

# Locate cached Gradle 9.4.1 wrapper binary on Windows (falls back to PATH gradle).
def find_gradle():
    dists = Path.home() / ".gradle/wrapper/dists"
    for cand in sorted(dists.glob("gradle-9.4.*/**/bin/gradle.bat")):
        return cand
    found = shutil.which("gradle.bat") or shutil.which("gradle")
    if not found:
        raise FileNotFoundError("Gradle 9.4+ binary not found in ~/.gradle/wrapper/dists or PATH")
    return Path(found)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-id", default="app.link.mobile")
    ap.add_argument("--variant", default="Release", choices=["Release", "Debug"])
    args = ap.parse_args()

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
