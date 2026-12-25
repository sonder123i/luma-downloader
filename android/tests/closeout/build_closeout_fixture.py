"""Build a disposable loopback fixture APK in an isolated copy (never app.link.mobile Release).

Usage (offline, JDK 21):
  python -B android/tests/closeout/build_closeout_fixture.py --work build/android-release-closeout/fixture-build

Only loopback host 10.0.2.2 (Android emulator host alias) and 127.0.0.1 are trusted in the fixture copy.
Package is fixed to app.link.mobile.fixture and signed with the existing local dev debug key.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[3]
ANDROID = ROOT / "android"
SDK = Path(os.environ.get("ANDROID_HOME") or r"E:\AndroidSdk")
JDK21 = Path(r"D:\jdk21")


def patch(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise RuntimeError(f"Ambiguous patch anchor ({text.count(old)}) in {path.name}: {old[:60]!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="build/android-release-closeout/fixture-build")
    args = ap.parse_args()
    work = (ROOT / args.work).resolve()
    dest = work / "android"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for sub in ("src", "compose", "res", "gradle"):
        shutil.copytree(ANDROID / sub, dest / sub)
    for name in ("AndroidManifest.xml", "build.py", "build.gradle.kts", "settings.gradle.kts",
                 "gradle.properties", "gradlew.bat", "lint-baseline.xml", "proguard-rules.pro"):
        shutil.copy2(ANDROID / name, dest / name)

    # Self-signed loopback cert valid 2 days, CN/SAN=10.0.2.2.
    cfg = work / "fixture.cnf"
    cfg.write_text("[req]\ndistinguished_name=dn\n[dn]\n", encoding="ascii")
    raw = dest / "res/raw"
    raw.mkdir(parents=True, exist_ok=True)
    (dest / "res/xml").mkdir(parents=True, exist_ok=True)
    cert_store = ROOT / ".tmp/android-release-closeout/fixture-cert-store"
    cert_store.mkdir(parents=True, exist_ok=True)
    store_key, store_crt = cert_store / "local.key", cert_store / "fixture.pem"
    openssl = shutil.which("openssl") or r"C:/Program Files/Git/usr/bin/openssl.exe"
    if not store_key.is_file() or not store_crt.is_file():
        subprocess.run([
            openssl, "req", "-config", str(cfg), "-addext", "basicConstraints=critical,CA:TRUE",
            "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
            "-subj", "/CN=10.0.2.2", "-addext", "subjectAltName=IP:10.0.2.2,DNS:localhost",
            "-keyout", str(store_key), "-out", str(store_crt),
        ], check=True, capture_output=True)
    shutil.copy2(store_key, work / "local.key")
    shutil.copy2(store_crt, raw / "fixture.pem")
    (dest / "res/xml/fixture.xml").write_text(
        '<network-security-config><base-config cleartextTrafficPermitted="false">'
        '<trust-anchors><certificates src="@raw/fixture"/></trust-anchors>'
        '</base-config></network-security-config>', encoding="utf-8")

    manifest = dest / "AndroidManifest.xml"
    mtext = manifest.read_text(encoding="utf-8")
    mtext = mtext.replace('android:name=".', 'android:name="app.link.mobile.')
    mtext = mtext.replace(
        'android:label="@string/app_name"',
        'android:label="Luma 收尾测试" android:networkSecurityConfig="@xml/fixture"',
    )
    mtext = mtext.replace(
        "</application>",
        '<provider android:name="app.link.mobile.SlowDocProvider" android:authorities="app.link.mobile.fixture.slowdoc" android:exported="true"/><activity android:name="app.link.mobile.CloseoutProbeActivity" '
        'android:exported="true" android:theme="@android:style/Theme.Material.Light.NoActionBar" android:excludeFromRecents="true"/></application>',
    )
    manifest.write_text(mtext, encoding="utf-8")
    shutil.copy2(Path(__file__).parent / "CloseoutProbeActivity.kt",
                 dest / "compose/app/link/mobile/CloseoutProbeActivity.kt")
    shutil.copy2(Path(__file__).parent / "SlowDocProvider.kt",
                 dest / "compose/app/link/mobile/SlowDocProvider.kt")

    # Loopback Bili API + media domain trust (fixture copy only).
    patch(dest / "src/app/link/mobile/PublicMedia.java",
          'static final String API="https://api.bilibili.com/x/";',
          'static final String API="https://10.0.2.2:18443/x/";')
    patch(dest / "src/app/link/mobile/Sources.java",
          'return "https".equals(u.getScheme()) && host!=null && (host.equals(domain)||host.endsWith("."+domain))',
          'if("https".equals(u.getScheme()) && "10.0.2.2".equals(host))return true;\n        return "https".equals(u.getScheme()) && host!=null && (host.equals(domain)||host.endsWith("."+domain))')
    gradle = (dest / "build.gradle.kts").read_text(encoding="utf-8").replace(
        'file("../.tmp/a01/debug.keystore")',
        f'file("{ROOT.as_posix()}/.tmp/a01/debug.keystore")',
    )
    (dest / "build.gradle.kts").write_text(gradle, encoding="utf-8")

    env = os.environ.copy()
    for key in ("KEYSTORE", "ALIAS", "STORE_PASSWORD", "KEY_PASSWORD", "CERT_SHA256"):
        env.pop("LUMA_ANDROID_" + key, None)
    env.update({
        "ANDROID_HOME": str(SDK), "ANDROID_SDK_ROOT": str(SDK), "JAVA_HOME": str(JDK21),
        "ANDROID_USER_HOME": str(work / "android-user"),
    })
    path_key = next((k for k in env if k.lower() == "path"), "PATH")
    env[path_key] = str(JDK21 / "bin") + os.pathsep + env.get(path_key, "")

    log_path = work / "build.log"
    with log_path.open("wb") as log:
        rc = subprocess.call([
            str(ROOT / ".venv/Scripts/python.exe"), "-B", str(dest / "build.py"),
            "--offline", "--variant", "Debug", "--app-id", "app.link.mobile.fixture",
        ], cwd=str(dest), env=env, stdout=log, stderr=subprocess.STDOUT)
    if rc != 0:
        raise SystemExit(f"Fixture build failed rc={rc}; see {log_path}")

    apk = work / "build/a11/Link-A11-android.apk"
    record = {
        "package": "app.link.mobile.fixture",
        "variant": "Debug",
        "bytes": apk.stat().st_size,
        "sha256": hashlib.sha256(apk.read_bytes()).hexdigest(),
        "apk_path": str(apk),
        "purpose": "loopback emulator acceptance ONLY (never distributed)",
    }
    (work / "fixture-record.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()
