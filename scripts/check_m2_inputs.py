"""Local M2 input inventory. No packaging, signing, network or Git writes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from android import build
from android.engine.prepare import prepare
from link_downloader import brand, update_manifest
from link_downloader import release_meta
from scripts import build_portable as portable, build_inno_setup as installer
from scripts.check_m2_android import check_version

COMMON = ".python-version pyproject.toml uv.lock LICENSE third_party/license_texts".split()
WINDOWS = """link_downloader extension engines.lock.json THIRD-PARTY-NOTICES.md scripts/build_portable.py
scripts/build_inno_setup.py scripts/build_modern_ui.py scripts/installer_strings.json
scripts/LumaInstallerUI.cs scripts/luma_installer.iss scripts/build_channels.ps1""".split()
ANDROID = """android/src android/compose android/res android/gradle android/engine
android/licenses android/AndroidManifest.xml android/gradlew android/gradlew.bat
android/build.gradle.kts android/settings.gradle.kts android/build.py android/gradle.properties
android/native-runtime/manifest.json android/proguard-rules.pro android/update/stable.json
android/tests/generate_license_bundle.py""".split()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=15).decode("utf8")


def inventory():
    paths = COMMON + WINDOWS + ANDROID
    tracked = set(git("ls-files", "-z", "--", *paths).split("\0"))
    items = {}
    extra = []
    for rel in paths:
        base = ROOT / rel
        if not base.exists():
            raise FileNotFoundError(rel)
        for path in base.rglob("*") if base.is_dir() else [base]:
            local = path.relative_to(ROOT)
            if any(portable.skip(p) for p in local.parts) or not path.is_file():
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError("Unexpected linked input")
            key = local.as_posix()
            if key not in tracked:
                extra.append(key)
            items[key] = portable.sha256(path)
    return items, sorted(extra)


def changed(old, new):
    return sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))


def extra_packages(installed, locked):
    expected = {release_meta._normalise_name(name) for name, _ in locked}
    return sorted(name for name in installed if release_meta._normalise_name(name) not in expected)


def inspect(args):
    files, extra = inventory()
    blocked = []
    win = portable.validate_build_inputs(
        ROOT/".tools/python/cpython-3.12.16-windows-x86_64-none",
        ROOT/".venv/Lib/site-packages", ROOT/".tools/bin", include_next_ui=True)
    installed = portable.package_versions(ROOT/".venv/Lib/site-packages")
    locked = release_meta.locked_dependencies((ROOT/"uv.lock").read_text("utf8"))
    if extra_packages(installed, locked):
        blocked.append("Windows: unlocked packages in bundled site-packages")
    if win["channels"]:
        for filename in portable.CHANNELS_FILES:
            files["channels/"+filename] = portable.sha256(win["channels"]/filename)
    else:
        blocked.append("Windows: missing WebView2 helpers")
    ui = installer.build_modern_ui
    for name in ("PresentationCore", "PresentationFramework", "WindowsBase", "System.Xaml"):
        files["WPF/"+name] = portable.sha256(ui.gac_dll(name))
    files["WPF/csc"] = portable.sha256(ui.compiler_path())
    iscc = installer.find_iscc(args.iscc)
    if iscc:
        files["Inno/ISCC"] = portable.sha256(iscc)
        if installer.detect_chinese_isl(iscc):
            files["Inno/ChineseSimplified.isl"] = portable.sha256(iscc.parent/"Languages/ChineseSimplified.isl")
    else:
        blocked.append("Windows installer: ISCC.exe not found")
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if not epoch or not epoch.isascii() or not epoch.isdecimal():
        raise ValueError("Set SOURCE_DATE_EPOCH per BUILDING.md")
    sdk, tools, java = build.resolve_environment()
    for tool in (tools/"aapt.exe", tools/"zipalign.exe", tools/"lib/apksigner.jar",
                 sdk/"platforms/android-37.2/android.jar", java/"bin/javac.exe"):
        files["toolchain/"+tool.name] = portable.sha256(tool)
    if not (java/"release").is_file() or 'JAVA_VERSION="21.' not in (java/"release").read_text(encoding="utf8"):
        blocked.append("Android: JDK 21 required")
    runtime = prepare(ROOT/"build/android-0.1.0-beta.1/native-linux/luma-ndk-r2.aar", None,
                      manifest_path=build.here/"native-runtime/manifest.json", check_only=True)
    files["runtime/aar"] = runtime["runtime_aar_sha256"]
    stable = update_manifest.verify_manifest(json.loads((build.here/"update/stable.json").read_text("utf8")),
                                             update_manifest.load_trusted_keys(), expected_channel="stable")
    plan = json.loads((build.here/"licenses/source-release-plan.json").read_text("utf8"))
    check_version(stable, build.VERSION_CODE, build.VERSION_NAME, plan,
                  (build.here/"build.gradle.kts").read_text("utf8"))
    try:
        build.release_pin(os.environ, build.APP_ID, ROOT)
    except SystemExit:
        blocked.append("Android release: signing configuration unavailable or invalid")
    if plan.get("github_release_uploaded") is not True or plan.get("public_release_gaps") != []:
        blocked.append("Android public release: source availability pending")
    if extra:
        blocked.append("Source: untracked build inputs")
    if git("status", "--porcelain", "--untracked-files=no", "--", *COMMON, *WINDOWS, *ANDROID):
        blocked.append("Source: working tree differs from HEAD")
    return dict(head=git("rev-parse", "HEAD").strip(), epoch=epoch, windows=brand.VERSION,
                android=build.VERSION_NAME, versionCode=build.VERSION_CODE,
                files=files, untracked=extra, blockers=blocked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iscc")
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    report = inspect(args)
    raw = json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False).encode("utf8")
    print("Inputs:", len(report["files"]), "untracked:", len(report["untracked"]))
    if args.record:
        folder = ROOT/"build/m2"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder/("inputs-"+hashlib.sha256(raw).hexdigest()[:16]+".json")
        if not path.exists():
            with path.open("xb") as out:
                out.write(raw)
        elif path.read_bytes() != raw:
            raise ValueError("Existing inventory differs")
        print(path.relative_to(ROOT))
    if args.compare:
        old = json.loads(args.compare.read_text("utf8"))
        delta = changed(old["files"], report["files"])
        if delta or old["epoch"] != report["epoch"]:
            print("Changed inputs:", len(delta), "epoch changed:", old["epoch"] != report["epoch"])
            for name in delta[:12]:
                print("Changed:", name)
            report["blockers"].append("Baseline drift")
    for issue in report["blockers"]:
        print("BLOCKED", issue)
    return 1 if report["blockers"] else 0


if __name__ == "__main__":
    sys.exit(main())
