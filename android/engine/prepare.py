"""Build reproducible Android Python assets from the same pinned packages used by the desktop."""
import argparse
import hashlib
import importlib.metadata as md
import io
import json
from pathlib import Path
import platform
import stat
import sys
import zipfile
import zlib

RUNTIME_SHA256 = "579b5fb480892b1abc2b218c2089699d52759cc8d7ba256bf876453f0365faef"
ABIS = ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")
NATIVE_FILES = ("libpython.so", "libpython.zip.so", "libqjs.so")
PINNED_PACKAGES = (("yt_dlp", "2026.11.23"), ("yt_dlp_ejs", "0.8.0"))
FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)
REGULAR_FILE_ATTR = 0o100644 << 16
COMPRESS_LEVEL = 9


def _safe_arcname(name: str) -> str:
    arc = name.replace("\\", "/")
    if not arc or "\x00" in arc or "\r" in arc or "\n" in arc:
        raise ValueError(f"Invalid archive member name: {name!r}")
    if arc.startswith("/") or (len(arc) >= 2 and arc[1] == ":"):
        raise ValueError(f"Absolute archive member path forbidden: {name!r}")
    parts = arc.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Unsafe archive member path: {name!r}")
    return arc


def _collect_entries(entry_script: Path, packages=PINNED_PACKAGES):
    entries = {}
    def add(arcname: str, src: Path):
        arc = _safe_arcname(arcname)
        if arc in entries:
            raise ValueError(f"Duplicate archive member: {arc}")
        entries[arc] = src

    add("__main__.py", entry_script)
    for package, version in packages:
        dist = md.distribution(package)
        if dist.version != version:
            raise ValueError(f"Use the desktop lock for {package} {version}, got {dist.version}")
        for path in dist.files or ():
            if path.parts[0] == package and "__pycache__" not in path.parts and path.suffix != ".pyc":
                add("/".join(path.parts), Path(dist.locate_file(path)))
            elif "licenses" in path.parts and path.parts[0].endswith(".dist-info"):
                add("/".join(path.parts), Path(dist.locate_file(path)))
    return sorted(entries.items(), key=lambda item: item[0])


def _write_reproducible_zip(dest: Path, entries):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=COMPRESS_LEVEL) as app:
        for arc, src in entries:
            info = zipfile.ZipInfo(filename=arc, date_time=FIXED_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # Unix
            info.external_attr = REGULAR_FILE_ATTR
            if not arc.isascii():
                info.flag_bits |= 0x800
            app.writestr(info, src.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=COMPRESS_LEVEL)


def _load_manifest(manifest_path: Path):
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Native runtime manifest missing: {manifest_path}. "
            "Do not download or rebuild automatically; see docs/ANDROID-NATIVE-MAINTENANCE.md."
        )
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ValueError(f"Unsupported native runtime manifest schema_version: {data.get('schema_version')!r}")
    abis = data.get("abis")
    if not isinstance(abis, dict) or set(abis.keys()) != set(ABIS):
        raise ValueError(
            f"Native runtime manifest ABIs mismatch: expected {sorted(ABIS)}, got {sorted(abis.keys()) if isinstance(abis, dict) else type(abis).__name__}"
        )
    for abi in ABIS:
        if not isinstance(abis[abi], dict) or set(abis[abi].keys()) != set(NATIVE_FILES):
            raise ValueError(f"Native runtime manifest missing expected libraries for ABI {abi}")
    return data


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(
    aar: Path,
    dest: Path,
    entry_script: Path | None = None,
    report_path: Path | None = None,
    manifest_path: Path | None = None,
):
    aar = Path(aar)
    dest = Path(dest)
    entry_script = Path(entry_script) if entry_script is not None else Path(__file__).with_name("extract.py")

    if not aar.is_file():
        raise FileNotFoundError(
            f"Native runtime archive missing: {aar}. "
            "Auto-download and auto-rebuild are disabled; see docs/ANDROID-NATIVE-MAINTENANCE.md."
        )

    manifest = _load_manifest(Path(manifest_path)) if manifest_path is not None else None
    expected_aar_sha = manifest["source_aar"]["sha256"] if manifest is not None else RUNTIME_SHA256
    actual_aar_sha = _sha256(aar)
    if actual_aar_sha != expected_aar_sha:
        raise ValueError(
            f"Native runtime archive SHA-256 mismatch: expected {expected_aar_sha}, got {actual_aar_sha}. "
            "Refusing to use unverified runtime; see docs/ANDROID-NATIVE-MAINTENANCE.md."
        )

    assets = dest / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    links_report = {}
    native_report = {}

    with zipfile.ZipFile(aar) as archive:
        for abi in ABIS:
            folder = dest / "jni" / abi
            folder.mkdir(parents=True, exist_ok=True)
            native_report[abi] = {}
            for name in NATIVE_FILES:
                data = archive.read(f"jni/{abi}/{name}")
                actual_sha = hashlib.sha256(data).hexdigest()
                if manifest is not None:
                    expected_entry = manifest["abis"][abi][name]
                    if len(data) != expected_entry["bytes"] or actual_sha != expected_entry["sha256"]:
                        raise ValueError(
                            f"Native library integrity mismatch for {abi}/{name}: "
                            f"expected ({expected_entry['bytes']}, {expected_entry['sha256']}), "
                            f"got ({len(data)}, {actual_sha})."
                        )
                (folder / name).write_bytes(data)
                native_report[abi][name] = {"bytes": len(data), "sha256": actual_sha}
                if name == "libpython.zip.so":
                    with zipfile.ZipFile(io.BytesIO(data)) as runtime:
                        links = sorted(
                            _safe_arcname(item.filename)
                            for item in runtime.infolist()
                            if stat.S_ISLNK(item.external_attr >> 16)
                        )
                        if len(links) != len(set(links)):
                            raise ValueError(f"Duplicate symlink entry in {abi} libpython.zip.so")
                        links_file = assets / f"{abi}.links"
                        text = ("\n".join(links) + "\n") if links else ""
                        links_file.write_text(text, encoding="utf-8", newline="\n")
                        links_report[abi] = {"count": len(links), "sha256": _sha256(links_file)}

    entries = _collect_entries(entry_script)
    pyz_path = assets / "extractor.pyz"
    _write_reproducible_zip(pyz_path, entries)

    report = {
        "runtime_version": manifest["runtime_version"] if manifest is not None else "0.18.1-upstream-rev1",
        "rebuilt_from_source": bool(manifest["rebuilt_from_source"]) if manifest is not None else False,
        "runtime_aar_sha256": actual_aar_sha,
        "python_version": platform.python_version(),
        "zlib_version": zlib.ZLIB_VERSION,
        "fixed_date_time": list(FIXED_DATE_TIME),
        "compress_level": COMPRESS_LEVEL,
        "packages": dict(PINNED_PACKAGES),
        "native_libraries": native_report,
        "extractor_pyz": {
            "members": len(entries),
            "bytes": pyz_path.stat().st_size,
            "sha256": _sha256(pyz_path),
        },
        "links": links_report,
    }
    if report_path is not None:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build reproducible Android Python assets from pinned native runtime")
    parser.add_argument("aar", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--manifest", type=Path, default=None, help="Versioned native runtime manifest JSON")
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON build metadata output path")
    args = parser.parse_args(argv)
    prepare(args.aar, args.dest, report_path=args.report, manifest_path=args.manifest)


if __name__ == "__main__":
    main()
