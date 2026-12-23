"""Build the modern WPF installer/uninstaller shells for Luma Downloader.

Uses the .NET Framework 4.x C# compiler already present on Windows 10/11; no
external runtime, NuGet package or third-party UI framework is required. The
installer shell embeds the Inno Setup silent payload as a binary resource so
the final ``Luma-Setup.exe`` remains a single self-contained executable.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_SOURCE = ROOT / "scripts" / "LumaInstallerUI.cs"
STRINGS_JSON = ROOT / "scripts" / "installer_strings.json"
ICON = ROOT / "link_downloader" / "assets" / "luma.ico"
LICENSE = ROOT / "LICENSE"


def compiler_path() -> Path:
    root = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64"
    candidates = sorted(root.glob("v4.0.*/csc.exe"), reverse=True)
    if not candidates:
        raise FileNotFoundError("No .NET Framework 4.x C# compiler found")
    return candidates[0]


def gac_dll(name: str) -> Path:
    base = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "assembly"
    preferred = "GAC_64" if name == "PresentationCore" else "GAC_MSIL"
    pattern = str(base / preferred / name / "v4.0*" / (name + ".dll"))
    hits = sorted(glob.glob(pattern, recursive=True))
    if not hits:
        hits = sorted(glob.glob(str(base / "**" / "v4.0*" / (name + ".dll")), recursive=True))
    if not hits:
        raise FileNotFoundError(f"WPF assembly not found: {name}")
    return Path(hits[0])


def csharp_literal(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def write_build_info(out_dir: Path, version: str) -> Path:
    info = out_dir / "LumaBuildInfo.cs"
    info.write_text(
        "internal static class LumaBuildInfo { public const string Version = "
        + csharp_literal(version.replace('"', ""))
        + "; }\n",
        encoding="utf-8",
    )
    return info


def write_strings_source(out_dir: Path, strings_path: Path = STRINGS_JSON) -> Path:
    data = json.loads(strings_path.read_text(encoding="utf-8"))
    zh = data["zh-CN"]
    en = data["en-US"]
    if set(zh) != set(en):
        raise ValueError("zh-CN and en-US installer string keys do not match")
    lines = ["using System.Collections.Generic;", "", "internal static class LumaStrings {",
             "  private static readonly Dictionary<string, string> Zh = new Dictionary<string, string> {"]
    for key in sorted(zh):
        lines.append(f'    {{"{key}", {csharp_literal(zh[key])}}},')
    lines += ["  };", "  private static readonly Dictionary<string, string> En = new Dictionary<string, string> {"]
    for key in sorted(en):
        lines.append(f'    {{"{key}", {csharp_literal(en[key])}}},')
    lines += [
        "  };",
        "  public static string Get(string lang, string key) {",
        '    var table = lang == "en-US" ? En : Zh;',
        "    string value;",
        "    return table.TryGetValue(key, out value) ? value : Zh[key];",
        "  }",
        "}",
        "",
    ]
    target = out_dir / "LumaStrings.cs"
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def compile_shell(
    out_path: Path,
    *,
    version: str,
    uninstaller: bool,
    kernel: Path | None = None,
    icon: Path = ICON,
    gen_dir: Path | None = None,
) -> list[str]:
    csc = compiler_path()
    gen = (gen_dir or out_path.parent).resolve()
    gen.mkdir(parents=True, exist_ok=True)
    build_info = write_build_info(gen, version)
    strings_source = write_strings_source(gen)
    refs = [
        "System.dll",
        "System.Core.dll",
        "System.Xml.dll",
        "System.Windows.Forms.dll",
        "System.Drawing.dll",
        "Microsoft.CSharp.dll",
        gac_dll("PresentationCore"),
        gac_dll("PresentationFramework"),
        gac_dll("WindowsBase"),
        gac_dll("System.Xaml"),
    ]
    cmd = [
        str(csc),
        "/nologo",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        "/codepage:65001",
        "/utf8output",
        "/langversion:5",
        f"/out:{out_path.resolve()}",
    ]
    if uninstaller:
        cmd.append("/define:MODE_UNINSTALL")
    if icon.is_file():
        cmd.append(f"/win32icon:{icon.resolve()}")
        cmd.append(f"/resource:{icon.resolve()},luma_icon")
    for ref in refs:
        cmd.append(f"/reference:{ref}")
    if kernel is not None:
        if not kernel.is_file():
            raise FileNotFoundError(f"Embedded kernel not found: {kernel}")
        cmd.append(f"/resource:{kernel.resolve()},payload")
    if LICENSE.is_file():
        cmd.append(f"/resource:{LICENSE.resolve()},license_text")
    cmd.append(str(build_info.resolve()))
    cmd.append(str(strings_source.resolve()))
    cmd.append(str(UI_SOURCE.resolve()))
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Luma modern WPF setup/uninstall shells.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory for built UI executables.")
    parser.add_argument("--version", default="0.1.0", help="Display/assembly version.")
    parser.add_argument("--kernel", type=Path, default=None, help="Inno silent payload to embed in Luma-Setup.exe.")
    parser.add_argument("--final-out", type=Path, default=None, help="Output path for the final installer EXE.")
    parser.add_argument("--uninstaller-only", action="store_true", help="Only build Luma-Uninstall.exe.")
    args = parser.parse_args(argv)

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    uninstaller = out_dir / "Luma-Uninstall.exe"
    cmd_u = compile_shell(uninstaller, version=args.version, uninstaller=True)
    print("Building Luma-Uninstall.exe ...", flush=True)
    proc = subprocess.run(cmd_u, check=False)
    if proc.returncode != 0:
        return proc.returncode

    if args.uninstaller_only:
        print(f"OUTPUT: {uninstaller} ({uninstaller.stat().st_size} bytes)")
        return 0

    final = (args.final_out or (out_dir / "Luma-Setup.exe")).resolve()
    final.parent.mkdir(parents=True, exist_ok=True)
    cmd_s = compile_shell(final, version=args.version, uninstaller=False, kernel=args.kernel)
    print("Building Luma-Setup.exe ...", flush=True)
    proc = subprocess.run(cmd_s, check=False)
    if proc.returncode != 0:
        return proc.returncode
    print(f"OUTPUT: {final} ({final.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
