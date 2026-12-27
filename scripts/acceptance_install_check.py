"""Full installer acceptance on a temporary GitHub Windows runner.

Scope: real silent install, launch, registered uninstall entry check, registered
uninstaller invocation, and verification that user data survives while installed
files are removed. No secrets, no upload, no release assets, no tag.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import winreg
import tomllib
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

APP_ID = "{B9D3A74E-6C12-4F5A-8B2E-4C7A1E8F9D01}"
APP_DISPLAY_NAME = "Luma Downloader · 微光下载器"
OFFICIAL_UNINSTALL_SUBKEY = APP_ID + "_is1"
UNINSTALL_HIVES = (
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, *, cwd=None, timeout=600, env=None):
    return subprocess.run(
        [str(x) for x in cmd], cwd=cwd, env=env, capture_output=True,
        text=True, errors="replace", timeout=timeout,
    )


def _norm_dir(value) -> str:
    raw = str(value or "").strip().strip('"')
    if not raw:
        return ""
    return os.path.normcase(os.path.abspath(raw.rstrip("\\/")))


def is_official_entry(sub: str, values: dict, install_dir: Path | None = None) -> bool:
    """True only for Inno's official <AppId>_is1 entry of this exact install."""
    if sub.lower() != OFFICIAL_UNINSTALL_SUBKEY.lower():
        return False
    if str(values.get("DisplayName") or "") != APP_DISPLAY_NAME:
        return False
    uninstall = str(values.get("UninstallString") or "")
    quiet = str(values.get("QuietUninstallString") or "")
    try:
        uninst_path = parse_exe(uninstall)
    except Exception:
        return False
    if uninst_path.name.lower() != "luma-uninstall.exe" or "/VERYSILENT" not in quiet:
        return False
    loc = _norm_dir(values.get("InstallLocation"))
    if install_dir is not None:
        expected = _norm_dir(install_dir)
        if loc != expected or _norm_dir(uninst_path.parent) != expected:
            return False
    elif not loc:
        return False
    return True


def find_uninstall_entry(install_dir: Path | None = None):
    for hive, root in UNINSTALL_HIVES:
        try:
            key = winreg.OpenKey(hive, root)
        except OSError:
            continue
        idx = 0
        while True:
            try:
                sub = winreg.EnumKey(key, idx)
            except OSError:
                break
            idx += 1
            try:
                with winreg.OpenKey(hive, root + "\\" + sub) as entry:
                    values = {}
                    for name in ("DisplayName", "DisplayVersion", "UninstallString",
                                 "InstallLocation", "Publisher", "QuietUninstallString"):
                        try:
                            values[name] = winreg.QueryValueEx(entry, name)[0]
                        except OSError:
                            pass
                if is_official_entry(sub, values, install_dir=install_dir):
                    return {"hive": "HKCU" if hive == winreg.HKEY_CURRENT_USER else "HKLM",
                            "key": root + "\\" + sub, "values": values}
            except OSError:
                continue
    return None


def find_stale_entries(install_dir: Path) -> list[str]:
    """Find bogus, legacy or foreign uninstall keys pointing at this install dir."""
    stale = []
    expected = _norm_dir(install_dir)
    for hive, root in UNINSTALL_HIVES:
        try:
            key = winreg.OpenKey(hive, root)
        except OSError:
            continue
        idx = 0
        while True:
            try:
                sub = winreg.EnumKey(key, idx)
            except OSError:
                break
            idx += 1
            try:
                with winreg.OpenKey(hive, root + "\\" + sub) as entry:
                    values = {}
                    for name in ("DisplayName", "UninstallString", "QuietUninstallString", "InstallLocation"):
                        try:
                            values[name] = winreg.QueryValueEx(entry, name)[0]
                        except OSError:
                            pass
                if is_official_entry(sub, values, install_dir=install_dir):
                    continue
                loc_match = bool(expected and _norm_dir(values.get("InstallLocation")) == expected)
                str_match = str(install_dir).lower() in (
                    str(values.get("UninstallString", "")) + str(values.get("QuietUninstallString", ""))
                ).lower()
                if loc_match or str_match or "{{b9d3a74e" in sub.lower():
                    stale.append(root + "\\" + sub)
            except OSError:
                continue
    return stale


def parse_exe(uninstall_string: str) -> Path:
    parts = shlex.split(uninstall_string, posix=False)
    for part in parts:
        cleaned = part.strip('"')
        low = cleaned.lower()
        if low.endswith("luma-uninstall.exe") or low.endswith("unins000.exe"):
            return Path(cleaned)
    raise RuntimeError(f"Could not locate uninstaller in UninstallString: {uninstall_string!r}")


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        raise SystemExit("usage: acceptance_install_check.py <setup.exe> <portable.zip> <work-dir>")
    setup_exe = Path(argv[1]).resolve()
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    expected = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    portable_zip = Path(argv[2]).resolve()
    work = Path(argv[3]).resolve()
    install_dir = work / "installed"
    install_log = work / "install.log"
    uninstall_log = work / "uninstall.log"
    user_downloads = work / "user-downloads"
    user_downloads.mkdir(parents=True, exist_ok=True)
    report_path = work / "acceptance-report.json"

    report: dict = {
        "setup": {"path": str(setup_exe), "bytes": setup_exe.stat().st_size,
                  "sha256": sha256(setup_exe)},
        "portable_zip": {"path": str(portable_zip), "bytes": portable_zip.stat().st_size,
                         "sha256": sha256(portable_zip)},
        "checks": {},
        "data_hashes": {},
    }
    try:
        # 1) Real silent install of the complete package.
        install_cmd = [
            setup_exe, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
            f"/DIR={install_dir}", "/MERGETASKS=!desktopicon,!startmenuicon",
            f"/LOG={install_log}",
        ]
        t0 = time.monotonic()
        inst = run(install_cmd, timeout=900)
        report["install"] = {"command": " ".join(str(x) for x in install_cmd),
                             "exit_code": inst.returncode,
                             "seconds": round(time.monotonic() - t0, 1),
                             "stdout_tail": inst.stdout[-600:],
                             "stderr_tail": inst.stderr[-600:],
                             "log_exists": install_log.is_file()}
        required = [
            install_dir / "runtime" / "python" / "pythonw.exe",
            install_dir / "link_downloader" / "brand.py",
            install_dir / "link_downloader" / "assets" / "luma.ico",
            install_dir / ".tools" / "bin" / "pan-engine.exe",
            install_dir / ".tools" / "bin" / "ffmpeg.exe",
            install_dir / "luma-install.ini",
            install_dir / "unins000.exe",
            install_dir / "unins000.dat",
            install_dir / "Luma-Uninstall.exe",
        ]
        missing = [str(p.relative_to(install_dir)) for p in required if not p.is_file()]
        ini = (install_dir / "luma-install.ini").read_text(encoding="utf-8", errors="replace") \
            if (install_dir / "luma-install.ini").is_file() else ""
        app_py = install_dir / "runtime" / "python" / "python.exe"
        version_probe = run(
            [app_py, "-E", "-s", "-B", "-c",
             "import sys,json; from PySide6.QtWidgets import QApplication; "
             "from link_downloader.brand import VERSION, CHANNEL, RELEASE_LABEL, configure_brand; "
             "a=QApplication([]); configure_brand(a); "
             "print(json.dumps({'version':VERSION,'qt_version':a.applicationVersion(),"
             "'channel':CHANNEL,'label':RELEASE_LABEL},ensure_ascii=True))"],
            cwd=str(install_dir), timeout=120,
        )
        version_info = {}
        if version_probe.returncode == 0 and version_probe.stdout.strip():
            version_info = json.loads(version_probe.stdout.strip().splitlines()[-1])
        report["installed_payload"] = {
            "file_count": sum(1 for p in install_dir.rglob("*") if p.is_file()),
            "missing_required": missing,
            "luma_install_ini": ini.strip(),
            "version": version_info,
            "version_probe_exit": version_probe.returncode,
            "version_probe_stderr_tail": version_probe.stderr[-400:],
        }
        report["checks"]["silent_install_ok"] = (
            inst.returncode == 0 and not missing
            and f"version={expected}" in ini.splitlines()
            and version_info.get("version") == expected
            and version_info.get("qt_version") == expected
        )

        # 2) Registered uninstall entry (Inno Setup uses HKCU for per-user installs).
        entry = find_uninstall_entry(install_dir)
        stale_keys = find_stale_entries(install_dir)
        report["registered_uninstall"] = entry
        report["stale_uninstall_entries_after_install"] = stale_keys
        report["checks"]["uninstall_registered"] = bool(entry and not stale_keys)
        if not report["checks"]["uninstall_registered"]:
            raise RuntimeError("Registered uninstall entry missing after silent install")

        # 3) Launch installed app with fully isolated app data (never touch real profile).
        local_base = work / "localappdata"
        roam_base = work / "roaming"
        data_dir = local_base / "LinkDownloadDesktop"
        for folder in (local_base, roam_base, data_dir):
            folder.mkdir(parents=True, exist_ok=True)
        app_env = dict(os.environ, LOCALAPPDATA=str(local_base), APPDATA=str(roam_base),
                       TEMP=str(work / "tmp"), TMP=str(work / "tmp"))
        Path(app_env["TEMP"]).mkdir(parents=True, exist_ok=True)
        launch = run(
            [install_dir / "runtime" / "python" / "python.exe", "-E", "-s", "-B",
             "-m", "link_downloader", "--next-ui", "--data-dir", str(data_dir),
             "--quit-after-ms", "2500"],
            cwd=str(install_dir), timeout=180, env=app_env,
        )
        report["launch"] = {"exit_code": launch.returncode,
                            "stdout_tail": launch.stdout[-400:],
                            "stderr_tail": launch.stderr[-400:]}
        report["checks"]["installed_launch_ok"] = launch.returncode == 0

        # 4) Seed isolated user data that must survive uninstall.
        data_dir.mkdir(parents=True, exist_ok=True)
        settings_file = data_dir / "settings.json"
        queue_file = data_dir / "video-tasks.json"
        history_file = data_dir / "history.sqlite3"
        sentinel = user_downloads / "user_kept_sample.bin"
        sentinel.write_bytes(b"LUMA-ACCEPTANCE-KEEP-DATA" * 64)
        settings_file.write_text(json.dumps({
            "theme": "dark", "video_default_output": "audio",
            "default_download_dir": str(user_downloads), "first_run_done": True,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        queue_file.write_text(json.dumps({"tasks": [{
            "id": "acceptance-keep-001", "provider": "video",
            "url": "http://fixture.public.test/acceptance-keep.mp4",
            "name": "验收保留任务", "saveDir": str(user_downloads),
            "status": "completed", "percent": 100,
            "filePath": str(sentinel), "verified": True,
        }]}, ensure_ascii=False, indent=2), encoding="utf-8")
        # Launch once more so the app creates/opens its real history database.
        relaunch = run(
            [install_dir / "runtime" / "python" / "python.exe", "-E", "-s", "-B",
             "-m", "link_downloader", "--next-ui", "--data-dir", str(data_dir),
             "--quit-after-ms", "2000"],
            cwd=str(install_dir), timeout=180, env=app_env,
        )
        report["relaunch_after_seed"] = {"exit_code": relaunch.returncode,
                                          "stderr_tail": relaunch.stderr[-400:]}
        report["checks"]["relaunch_after_seed_ok"] = relaunch.returncode == 0
        for label, path in (("settings", settings_file), ("video_tasks", queue_file),
                            ("history", history_file), ("user_media", sentinel)):
            report["data_hashes"][label] = {"path": str(path), "exists": path.is_file(),
                                            "sha256": sha256(path) if path.is_file() else None}

        # 5) Invoke the registered quiet uninstaller (modern WPF shell -> Inno kernel).
        uninstaller = parse_exe(entry["values"]["UninstallString"])
        quiet = entry["values"].get("QuietUninstallString", "")
        uninst_cmd = shlex.split(quiet, posix=False) if quiet else [str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
        uninst_cmd = [str(x).strip('"') for x in uninst_cmd]
        uninst_cmd.append(f"/LOG={uninstall_log}")
        t0 = time.monotonic()
        uninst = run(uninst_cmd, timeout=600)
        report["uninstall"] = {"command": " ".join(str(x) for x in uninst_cmd),
                               "exit_code": uninst.returncode,
                               "seconds": round(time.monotonic() - t0, 1),
                               "stdout_tail": uninst.stdout[-600:],
                               "stderr_tail": uninst.stderr[-600:],
                               "log_exists": uninstall_log.is_file()}
        leftovers = sorted(
            str(p.relative_to(install_dir)).replace("\\", "/")
            for p in install_dir.rglob("*") if p.is_file()
        ) if install_dir.is_dir() else []
        entry_after = find_uninstall_entry(install_dir)
        stale_after = find_stale_entries(install_dir)
        data_after = {}
        for label, path in (("settings", settings_file), ("video_tasks", queue_file),
                            ("history", history_file), ("user_media", sentinel)):
            data_after[label] = sha256(path) if path.is_file() else None
        report["after_uninstall"] = {
            "install_dir_exists": install_dir.is_dir(),
            "leftover_files": leftovers[:30],
            "leftover_count": len(leftovers),
            "uninstall_entry_after": entry_after,
            "data_hashes_after": data_after,
        }
        # Inno Setup cannot delete its own running unins000.exe during uninstall;
        # that single file may remain until the next reboot, while the registered
        # uninstall entry and all application payload are removed.
        report["checks"]["uninstall_removed_app"] = (
            uninst.returncode == 0 and not (install_dir / "runtime" / "python" / "pythonw.exe").is_file()
            and not (install_dir / "unins000.dat").is_file()
            and not (install_dir / "Luma-Uninstall.exe").is_file()
            and set(leftovers) <= {"unins000.exe"}
            and entry_after is None
            and not stale_after
        )
        report["checks"]["uninstall_preserved_data"] = (
            all(report["data_hashes"][k]["exists"] and report["data_hashes"][k]["sha256"] == data_after[k]
                for k in ("settings", "video_tasks", "history", "user_media"))
        )
        report["pass"] = all(report["checks"].values())
    except Exception as exc:  # noqa: BLE001 - report failure clearly in the public log
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["pass"] = False
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=== ACCEPTANCE REPORT BEGIN ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("=== ACCEPTANCE REPORT END ===")
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
