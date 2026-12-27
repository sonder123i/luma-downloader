"""Verify local Windows RC2 and Android single-APK payloads against saved draft receipts.

Offline only. A match does not attest to current remote state or authorize release.
"""
import argparse
import hashlib
import json
import re
import sys
import zipfile
from functools import partial
from pathlib import Path

BUILD = Path(__file__).resolve().parents[1] / "build"
SUMS = "SHA256SUMS.txt"


def candidates():
    """Keep paths independent of names supplied by receipts and checksum lists."""
    win = BUILD / "win020-rc2"
    base = BUILD / "android-0.1.0-beta.1"
    draft = base / "single-r4"
    uploads = draft / "upload"
    windows = [win / name for name in (
        SUMS, "Luma-Setup.exe", "Luma-0.2.0-release.json",
        "LumaDownloader-0.2.0-win64-portable.zip",
        "LumaDownloader-0.2.0-windows-source.zip",
        "ffmpeg-5993347a1b84a88892ac66a8ef981f7f18e9997c.zip",
        "pan-engine-55027f1f05deae12796dea7dd0111db15f23f673.zip",
    )]
    android = [uploads / name for name in (
        SUMS, "luma-android-0.1.0-beta.1-corresponding-sources-manifest.json",
        "Luma-android-0.1.0-beta.1-engine-source.zip",
        "Luma-android-0.1.0-beta.1-source.zip",
        "Luma-android-0.1.0-beta.1.bundle",
        "linux-evidence.json", "luma-ndk-r2.aar", "compact-inventory.json",
        "native-source-review-95007471e8d067ec.zip",
        "Luma-0.1.0-beta.1.apk", "ADDITIONAL-NOTICES.txt",
    )]
    return {"windows": (win, "v0.2.0", windows),
            "android": (draft, "android-v0.1.0-beta.1", android)}


def verify(receipt, tag, files):
    if (not isinstance(receipt, dict) or receipt.get("draft") is not True
            or receipt.get("prerelease") is not True or receipt.get("tag_name") != tag
            or receipt.get("published_at", False) is not None):
        raise ValueError("expected an unpublished prerelease draft for " + tag)
    assets = receipt.get("assets")
    if not isinstance(assets, list) or len(assets) != len(files):
        raise ValueError("unexpected asset count")
    expected = {}
    for asset in assets:
        name = asset.get("name") if isinstance(asset, dict) else None
        if not isinstance(name, str) or name not in files or name in expected:
            raise ValueError("unknown or duplicate asset")
        if asset.get("state") != "uploaded" or type(asset.get("size")) is not int:
            raise ValueError("invalid state or size for " + name)
        expected[name] = asset

    with files[SUMS]() as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("oversized checksum list")
    listed = {}
    for line in data.decode("utf-8-sig").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  (.+)", line)
        if not match or match[2] in listed:
            raise ValueError("invalid or duplicate checksum line")
        listed[match[2]] = match[1]
    if listed.keys() != files.keys() - {SUMS}:
        raise ValueError("checksum list does not cover exactly the expected files")

    for name, asset in expected.items():
        if name == SUMS:
            size, digest = len(data), hashlib.sha256(data)
        else:
            size, digest = 0, hashlib.sha256()
            with files[name]() as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
                    size += len(chunk)
        if size != asset["size"] or "sha256:" + digest.hexdigest() != asset.get("digest"):
            raise ValueError("receipt size or digest mismatch for " + name)
        if name != SUMS and listed[name] != digest.hexdigest():
            raise ValueError("checksum list mismatch for " + name)


ABIS = {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}
COMMON = {"libandroidx.graphics.path.so", "libdatastore_shared_counter.so",
          "libglasmio_liquid_menu_sdf.so"}


def expected_libraries(filename, manifest):
    lite = "-Lite-" in filename
    arches = ABIS if filename == "Luma-0.1.0-beta.1.apk" or filename.endswith("-universal.apk") else {
        abi for abi in ABIS if filename.endswith("-" + abi + ".apk")}
    if not arches or set(manifest["abis"]) != ABIS or manifest["runtime_version"] != "0.18.1-ndk-r2":
        raise ValueError("unexpected ABI or runtime for " + filename)
    expected = {}
    for abi in arches:
        prefix = "lib/" + abi + "/"
        expected.update({prefix + lib: None for lib in COMMON})
        if not lite:
            runtime = manifest["abis"][abi]
            if set(runtime) != {"libpython.so", "libpython.zip.so", "libqjs.so"}:
                raise ValueError("unexpected runtime library set for " + abi)
            expected.update({prefix + lib: meta["sha256"] for lib, meta in runtime.items()})
    return expected


def verify_apks(folder, paths):
    android = BUILD.parent / "android"
    inventory_path = folder / "upload/compact-inventory.json"
    receipt = json.loads((folder / "draft-verified.json").read_text("utf-8-sig"))
    manifest = json.loads((android / "native-runtime/manifest.json").read_text("utf-8"))
    apks = [p for p in paths if p.suffix == ".apk"]
    if set((folder / "upload").glob("*.apk")) != set(apks):
        raise ValueError("unexpected compact APK set")
    records = receipt["assets"]
    assets = {a["name"]: a for a in records}
    if len(assets) != len(records) or receipt["tag_name"] != "android-v0.1.0-beta.1":
        raise ValueError("duplicate asset or incorrect tag")
    raw = inventory_path.read_bytes()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != assets[inventory_path.name]["digest"]:
        raise ValueError("inventory differs from receipt")
    inventory = json.loads(raw)
    if set(inventory) != {p.name for p in apks}:
        raise ValueError("inventory APK set mismatch")
    count = 0
    for path in apks:
        record = inventory[path.name]
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != record["apk_sha256"] or "sha256:" + digest != assets[path.name]["digest"]:
            raise ValueError("APK digest mismatch for " + path.name)
        libs = expected_libraries(path.name, manifest)
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or set(record["libraries"]) != libs.keys() or {
                    n for n in names if n.endswith(".so")} != libs.keys():
                raise ValueError("library inventory mismatch for " + path.name)
            for name, pinned in libs.items():
                actual = hashlib.sha256(archive.read(name)).hexdigest()
                if actual != record["libraries"][name]["apk_sha256"] or (
                        pinned is not None and actual != pinned):
                    raise ValueError("library digest mismatch for " + path.name + "/" + name)
            count += len(libs)
    print(f"android: {len(apks)} APKs, {count} libraries match inventory and runtime pins")


def main():
    layouts = candidates()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=[*layouts, "apk"], help="apk checks only APKs and native inventory")
    args = parser.parse_args()
    if args.platform == "apk":
        folder, _, paths = layouts["android"]
        try:
            verify_apks(folder, paths)
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
            print(f"apk FAIL: {exc}", file=sys.stderr)
            return 1
        return 0
    failed = False
    for platform, (folder, tag, paths) in layouts.items():
        if args.platform and args.platform != platform:
            continue
        try:
            receipt = json.loads((folder / "draft-verified.json").read_text("utf-8-sig"))
            verify(receipt, tag, {p.name: partial(p.open, "rb") for p in paths})
        except (OSError, ValueError) as exc:
            print(f"{platform} FAIL: {exc}", file=sys.stderr)
            failed = True
        else:
            print(f"{platform} {tag}: {len(paths)} local assets match saved draft and checksums")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
