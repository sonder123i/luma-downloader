"""Build reproducible Android Python assets from the same pinned packages used by the desktop."""
import argparse
import hashlib
import importlib.metadata as md
import io
import json
from pathlib import Path
import platform
import shutil
import stat
import sys
import tempfile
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
        if not src.is_file():
            raise FileNotFoundError(f"Missing engine input: {src}")
        entries[arc] = src

    add("__main__.py", entry_script)
    for package, version in packages:
        dist = md.distribution(package)
        if dist.version != version:
            raise ValueError(f"Use the desktop lock for {package} {version}, got {dist.version}")
        has_license = False
        for path in dist.files or ():
            if path.parts[0] == package and "__pycache__" not in path.parts and path.suffix != ".pyc":
                add("/".join(path.parts), Path(dist.locate_file(path)))
            elif "licenses" in path.parts and path.parts[0].endswith(".dist-info"):
                add("/".join(path.parts), Path(dist.locate_file(path)))
                has_license = True
        if f"{package}/__init__.py" not in entries or not has_license:
            raise ValueError(f"{package} installation incomplete: restore dependencies from uv.lock")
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
    dest: Path | None,
    entry_script: Path | None = None,
    report_path: Path | None = None,
    manifest_path: Path | None = None,
    *,
    check_only: bool = False,
):
    aar = Path(aar)
    entry_script = Path(entry_script) if entry_script is not None else Path(__file__).with_name("extract.py")
    if check_only:
        if dest is not None or report_path is not None or manifest_path is None:
            raise ValueError("Preflight requires a manifest and no output paths")
        return _prepare_inputs(aar, None, entry_script, None, manifest_path)
    if dest is None:
        raise ValueError("Output directory required")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".engine-stage-", dir=dest.parent) as tmp:
        work = Path(tmp)
        generated = work / "generated"
        report = work / "report.json" if report_path is not None else None
        result = _prepare_inputs(aar, generated, entry_script, report, manifest_path)
        outputs = [(p, dest / p.relative_to(generated)) for p in sorted(generated.rglob("*")) if p.is_file()]
        if report is not None:
            outputs.append((report, Path(report_path)))
        inputs = {aar.resolve(), entry_script.resolve()}
        if manifest_path is not None:
            inputs.add(Path(manifest_path).resolve())
        targets = {target.resolve() for _, target in outputs}
        if len(targets) != len(outputs) or targets & inputs:
            raise ValueError("Engine inputs and outputs must not overlap")
        _publish_outputs(outputs, work)
        return result


def _publish_outputs(outputs, work):
    """Stage all backups before the first replacement. Install the report last."""
    # Keep this separate from the staging directory: if restoration fails,
    # the last usable copy must survive ordinary staging cleanup.
    backups = tempfile.TemporaryDirectory(prefix=".engine-restore-", dir=work.parent, delete=False)
    keep = False
    installed = []
    try:
        pending = []
        for source, target in outputs:
            if target.is_symlink() or target.is_junction() or (target.exists() and not target.is_file()):
                raise ValueError(f"Expected a regular output file: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            backup = None
            if target.exists():
                backup = Path(backups.name) / source.relative_to(work)
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)
            pending.append((source, target, backup))
        try:
            for source, target, backup in pending:
                source.replace(target)
                installed.append((source, target, backup))
        except BaseException as error:
            # A second interruption during rollback must not discard the originals.
            keep = True
            failures = []
            for source, target, backup in reversed(installed):
                try:
                    if backup is None:
                        target.replace(source)
                    else:
                        backup.replace(target)
                except OSError:
                    failures.append(str(target))
            if failures:
                raise OSError(f"Could not restore {failures}. Recovery files kept at {backups.name}") from error
            keep = False
            raise
    finally:
        if not keep:
            backups.cleanup()


def _prepare_inputs(aar, dest, entry_script, report_path, manifest_path):
    check_only = dest is None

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

    # Validate the full input set before touching the previous Gradle output.
    entries = _collect_entries(entry_script)
    if manifest is not None and (not manifest.get("runtime_version")
                                 or type(manifest.get("rebuilt_from_source")) is not bool):
        raise ValueError("Native runtime version or source status missing")
    links_data = {}
    links_report = {}
    native_report = {}

    with zipfile.ZipFile(aar) as archive:
        for abi in ABIS:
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
                        text = ("\n".join(links) + "\n") if links else ""
                        links_data[abi] = text.encode("utf-8")
                        links_report[abi] = {"count": len(links), "sha256": hashlib.sha256(links_data[abi]).hexdigest()}

        if check_only:
            return {"runtime_version": manifest["runtime_version"], "runtime_aar_sha256": actual_aar_sha,
                    "native_libraries": native_report, "packages": dict(PINNED_PACKAGES),
                    "members": len(entries)}

        # Re-read one verified member at a time to keep peak memory bounded.
        assets = Path(dest) / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        for abi in ABIS:
            folder = Path(dest) / "jni" / abi
            folder.mkdir(parents=True, exist_ok=True)
            for name in NATIVE_FILES:
                (folder / name).write_bytes(archive.read(f"jni/{abi}/{name}"))
            (assets / f"{abi}.links").write_bytes(links_data[abi])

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
    parser.add_argument("dest", type=Path, nargs="?")
    parser.add_argument("--check-only", action="store_true",
                        help="Validate the pinned runtime and Python inputs without writing outputs")
    parser.add_argument("--manifest", type=Path, default=None, help="Versioned native runtime manifest JSON")
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON build metadata output path")
    args = parser.parse_args(argv)
    if args.check_only and (args.dest or args.report or not args.manifest):
        parser.error("--check-only requires --manifest and forbids dest and --report")
    if not args.check_only and not args.dest:
        parser.error("dest is required unless using --check-only")
    try:
        result = prepare(args.aar, args.dest, report_path=args.report, manifest_path=args.manifest,
                         check_only=args.check_only)
    except (OSError, ValueError, KeyError, md.PackageNotFoundError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Engine preparation failed: {exc}\nSee BUILDING.md for prerequisites.\n")
    if args.check_only:
        count = sum(len(libs) for libs in result["native_libraries"].values())
        print(f"Engine inputs OK: {result['runtime_version']}, {count} native libraries, "
              f"{result['members']} extractor entries. No outputs written.")


if __name__ == "__main__":
    main()
