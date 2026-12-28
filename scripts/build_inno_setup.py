"""Build the Luma Windows installer with Inno Setup 6 (solid LZMA2 compression).

Avoids ``lzma2/ultra64`` intentionally: its huge dictionary consumes heavy RAM
and triggers more heuristic false-positives (``ErrorRenamingTemp``) under
Chinese antivirus suites (360 / Huorong / PC Manager) during silent extraction.
Use ``lzma2/max`` (default) or ``lzma2/normal`` for the best balance.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISS_PATH = ROOT / "scripts" / "luma_installer.iss"
BUILDER_PATH = ROOT / "scripts" / "build_inno_setup.py"
sys.path.insert(0, str(ROOT / "scripts"))
import build_modern_ui  # noqa: E402
SAFE_COMPRESSIONS = ("lzma2/normal", "lzma2/max", "lzma2/fast")


def read_project_version(pyproject: Path | None = None) -> str:
    path = pyproject or (ROOT / "pyproject.toml")
    text = path.read_text(encoding="utf-8")
    match = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise ValueError(f"Could not read version from {path}")
    return match.group(1)


def validate_compression(mode: str) -> str:
    value = str(mode or "").strip().lower()
    if value not in SAFE_COMPRESSIONS:
        allowed = ", ".join(SAFE_COMPRESSIONS)
        raise ValueError(
            f"Unsupported or unsafe compression mode {mode!r}. "
            f"Allowed safe modes: {allowed} (lzma2/ultra* is disabled for AV safety)."
        )
    return value


def find_iscc(explicit: str | None = None) -> Path | None:
    if explicit:
        candidate = Path(explicit)
        return candidate if candidate.is_file() else None
    from_path = shutil.which("ISCC.exe") or shutil.which("iscc")
    if from_path:
        return Path(from_path)
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def detect_chinese_isl(iscc: Path) -> bool:
    return (iscc.parent / "Languages" / "ChineseSimplified.isl").is_file()


def _extract_zip_single_root(zip_path: Path, staging: Path) -> Path:
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(staging)
    entries = [p for p in staging.iterdir() if p.is_dir()]
    if len(entries) == 1:
        return entries[0]
    return staging


def _verify_source_layout(source_dir: Path, version: str) -> None:
    required = [
        source_dir / "runtime" / "python" / "pythonw.exe",
        source_dir / "link_downloader" / "assets" / "luma.ico",
        source_dir / "LICENSE",
        source_dir / "build-info.json",
    ]
    missing = [str(p.relative_to(source_dir)) for p in required if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"Source bundle missing required file(s): {', '.join(missing)}")
    info = json.loads((source_dir / "build-info.json").read_text(encoding="utf-8"))
    expected = {"version": version, "format": "portable-zip", "target": "windows-x64"}
    if not isinstance(info, dict) or any(info.get(k) != v for k, v in expected.items()):
        raise ValueError("Portable build-info.json does not match installer version or target")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_inno_command(
    iscc: Path,
    source_dir: Path,
    out_dir: Path,
    *,
    version: str,
    compression: str,
    output_name: str,
    use_chinese_isl: bool,
    iss_path: Path = ISS_PATH,
    ui_build_dir: Path | None = None,
) -> list[str]:
    safe_comp = validate_compression(compression)
    cmd = [
        str(iscc),
        f"/DSourceDir={source_dir.resolve()}",
        f"/DAppVersion={version}",
        f"/DCompressionMode={safe_comp}",
        f"/DOutputDir={out_dir.resolve()}",
        f"/DOutputBaseFilename={output_name}",
        f"/DUseChineseIsl={'1' if use_chinese_isl else '0'}",
    ]
    if ui_build_dir is not None:
        cmd.append(f"/DUiBuildDir={ui_build_dir.resolve()}")
    cmd.append(str(iss_path.resolve()))
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Luma Windows installer with Inno Setup 6.")
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--zip", type=Path, help="Portable ZIP bundle to extract and compile.")
    src_group.add_argument("--source-dir", type=Path, help="Already-extracted portable bundle directory.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for the installer EXE.")
    parser.add_argument("--output-name", default="Luma-Setup", help="Output EXE base name without .exe.")
    parser.add_argument("--version", default=None, help="App version override (defaults to pyproject.toml).")
    parser.add_argument(
        "--compression",
        default="lzma2/max",
        help=f"Safe compression mode ({', '.join(SAFE_COMPRESSIONS)}; default lzma2/max).",
    )
    parser.add_argument("--iscc", default=None, help="Explicit path to ISCC.exe.")
    parser.add_argument("--ui-build-dir", type=Path, default=None,
                        help="Directory for compiled modern WPF shells (defaults to a temporary dir).")
    parser.add_argument("--skip-layout-check", action="store_true", help="Only for synthetic CI smoke tests.")
    args = parser.parse_args(argv)

    compression = validate_compression(args.compression)
    iscc = find_iscc(args.iscc)
    if iscc is None:
        print("ERROR: Inno Setup 6 (ISCC.exe) not found.", file=sys.stderr)
        return 2

    version = args.version or read_project_version()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    use_zh = detect_chinese_isl(iscc)
    ui_ctx = tempfile.TemporaryDirectory(prefix="luma-ui-shell-") if args.ui_build_dir is None else None
    ui_dir = args.ui_build_dir.resolve() if args.ui_build_dir else Path(ui_ctx.name)
    ui_dir.mkdir(parents=True, exist_ok=True)

    input_size = args.zip.stat().st_size if args.zip else None

    tmp_ctx = tempfile.TemporaryDirectory(prefix="luma-inno-stage-") if args.zip else None
    try:
        if args.zip:
            zip_path = args.zip.resolve()
            if not zip_path.is_file():
                raise FileNotFoundError(f"ZIP not found: {zip_path}")
            source_dir = _extract_zip_single_root(zip_path, Path(tmp_ctx.name))
        else:
            source_dir = args.source_dir.resolve()
        if not args.skip_layout_check:
            _verify_source_layout(source_dir, version)

        print("Building modern WPF uninstaller shell ...", flush=True)
        ui_rc = build_modern_ui.main(["--out-dir", str(ui_dir), "--version", version, "--uninstaller-only"])
        if ui_rc != 0:
            return ui_rc

        kernel_name = args.output_name + "-kernel"
        cmd = build_inno_command(
            iscc,
            source_dir,
            out_dir,
            version=version,
            compression=compression,
            output_name=kernel_name,
            use_chinese_isl=use_zh,
            ui_build_dir=ui_dir,
        )
        print(f"ISCC: {iscc} (ChineseSimplified.isl={'yes' if use_zh else 'no'})", flush=True)
        print(f"Compression: {compression} (solid)", flush=True)
        proc = subprocess.run(cmd, check=False)
        if proc.returncode != 0:
            return proc.returncode

        kernel_exe = out_dir / f"{kernel_name}.exe"
        if not kernel_exe.is_file():
            print(f"ERROR: Silent kernel not produced: {kernel_exe}", file=sys.stderr)
            return 1
        final_exe = out_dir / f"{args.output_name}.exe"
        print("Embedding silent kernel into modern WPF installer ...", flush=True)
        shell_cmd = build_modern_ui.compile_shell(
            final_exe, version=version, uninstaller=False, kernel=kernel_exe, gen_dir=ui_dir
        )
        shell_proc = subprocess.run(shell_cmd, check=False)
        if shell_proc.returncode != 0:
            return shell_proc.returncode
        kernel_exe.unlink(missing_ok=True)
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
        if ui_ctx is not None:
            ui_ctx.cleanup()

    exe_path = out_dir / f"{args.output_name}.exe"
    if not exe_path.is_file():
        print(f"ERROR: Expected installer not produced: {exe_path}", file=sys.stderr)
        return 1
    exe_size = exe_path.stat().st_size
    digest = sha256_file(exe_path)
    print(f"OUTPUT: {exe_path}")
    print(f"SIZE: {exe_size} bytes ({exe_size / (1024 * 1024):.1f} MiB)")
    if input_size:
        diff = exe_size - input_size
        pct = diff * 100.0 / input_size
        print(f"VS_ZIP: {diff:+d} bytes ({pct:+.1f}%)")
    print(f"SHA256: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
