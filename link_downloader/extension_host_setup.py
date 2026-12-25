"""Deployable Native Messaging Host setup and user-level HKCU registration helper.

Defaults to dry-run preview mode. Writing files or touching Windows HKCU
requires explicit ``apply=True`` (CLI ``--apply``). Never touches HKLM,
browser profiles, or unrelated keys.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Mapping, Protocol

from . import extension_bridge as bridge

SUPPORTED_BROWSERS = ("chrome", "edge")
HKCU_KEYS = {
    "chrome": rf"Software\Google\Chrome\NativeMessagingHosts\{bridge.HOST}",
    "edge": rf"Software\Microsoft\Edge\NativeMessagingHosts\{bridge.HOST}",
}
LAUNCHER_NAME = "luma-native-host.cmd"
MANIFEST_NAME = f"{bridge.HOST}.json"
_UNSAFE_CMD_CHARS = re.compile(r'[\x00-\x1f\x7f"%!^&|<>]')


class RegistryAdapter(Protocol):
    def get_default(self, subkey: str) -> str | None: ...
    def set_default(self, subkey: str, value: str) -> None: ...
    def delete_key(self, subkey: str) -> bool: ...


class InMemoryRegistry:
    """Isolated HKCU simulator for offline unit tests."""

    def __init__(self, initial: Mapping[str, str] | None = None) -> None:
        self._store: dict[str, str] = dict(initial or {})

    def get_default(self, subkey: str) -> str | None:
        return self._store.get(subkey)

    def set_default(self, subkey: str, value: str) -> None:
        self._store[subkey] = str(value)

    def delete_key(self, subkey: str) -> bool:
        return self._store.pop(subkey, None) is not None

    def snapshot(self) -> dict[str, str]:
        return dict(self._store)


class WinRegRegistry:
    """User-level HKCU adapter only. Never opens HKLM."""

    def __init__(self) -> None:
        import winreg  # imported lazily for cross-platform unit tests

        self._winreg = winreg

    def get_default(self, subkey: str) -> str | None:
        self._assert_allowed_subkey(subkey)
        try:
            with self._winreg.OpenKey(self._winreg.HKEY_CURRENT_USER, subkey, 0, self._winreg.KEY_READ) as key:
                value, _kind = self._winreg.QueryValueEx(key, "")
                return str(value) if value is not None else None
        except FileNotFoundError:
            return None

    def set_default(self, subkey: str, value: str) -> None:
        self._assert_allowed_subkey(subkey)
        with self._winreg.CreateKeyEx(
            self._winreg.HKEY_CURRENT_USER, subkey, 0, self._winreg.KEY_WRITE
        ) as key:
            self._winreg.SetValueEx(key, "", 0, self._winreg.REG_SZ, str(value))

    def delete_key(self, subkey: str) -> bool:
        self._assert_allowed_subkey(subkey)
        try:
            self._winreg.DeleteKey(self._winreg.HKEY_CURRENT_USER, subkey)
            return True
        except FileNotFoundError:
            return False

    @staticmethod
    def _assert_allowed_subkey(subkey: str) -> None:
        if subkey not in HKCU_KEYS.values():
            raise ValueError("registry_key")


def _is_reparse_or_symlink(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400))


def _validate_abs_path(raw: str | Path, label: str, *, reject_cmd_chars: bool = True) -> Path:
    text = str(raw or "").strip()
    if not text:
        raise ValueError(label)
    if reject_cmd_chars and _UNSAFE_CMD_CHARS.search(text):
        raise ValueError(label)
    path = Path(text)
    if not path.is_absolute():
        raise ValueError(label)
    # Reject symlinks/reparse points on the target itself and any existing ancestor.
    for candidate in (path, *path.parents):
        if _is_reparse_or_symlink(candidate):
            raise ValueError(f"{label}_symlink")
    return path


def _validate_browsers(browsers: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    if not browsers:
        return SUPPORTED_BROWSERS
    out: list[str] = []
    for item in browsers:
        name = str(item or "").strip().lower()
        if name not in SUPPORTED_BROWSERS:
            raise ValueError("browser")
        if name not in out:
            out.append(name)
    return tuple(out)


def _norm_path_cmp(value: str | None) -> str:
    if not value:
        return ""
    return os.path.normcase(os.path.normpath(str(value)))


def validate_origin_for(extension_id: str, origin: str | None) -> str:
    expected = bridge.origin_for(extension_id)
    if origin is not None and origin != expected:
        raise ValueError("origin")
    return expected


def build_launcher_script(python_exe: Path, app_root: Path, data_dir: Path, extension_id: str) -> str:
    """Build a minimal Windows .cmd wrapper that pins --data-dir and --extension-id."""
    bridge.origin_for(extension_id)
    for label, p in (("python_exe", python_exe), ("app_root", app_root), ("data_dir", data_dir)):
        _validate_abs_path(p, label, reject_cmd_chars=True)
    # Forward only the first arg (Chrome's ORIGIN); pin --extension-id and --data-dir
    # so callers cannot override the configured extension or data directory.
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        'set "PYTHONHOME="\r\n'
        f'set "PYTHONPATH={app_root}"\r\n'
        'set "PYTHONNOUSERSITE=1"\r\n'
        'set "PYTHONDONTWRITEBYTECODE=1"\r\n'
        f'cd /d "{app_root}"\r\n'
        "if errorlevel 1 exit /b 1\r\n"
        f'"{python_exe}" -E -s -B -m link_downloader.extension_bridge "%~1" '
        f'--parent-window=0 --extension-id "{extension_id}" --data-dir "{data_dir}"\r\n'
    )


def plan_register(
    *,
    host_dir: str | Path,
    python_exe: str | Path,
    app_root: str | Path,
    data_dir: str | Path,
    extension_id: str,
    browsers: list[str] | tuple[str, ...] | None = None,
    origin: str | None = None,
    registry: RegistryAdapter | None = None,
) -> dict:
    """Build an idempotent dry-run registration plan without modifying disk or registry."""
    expected_origin = validate_origin_for(extension_id, origin)
    hdir = _validate_abs_path(host_dir, "host_dir")
    pexe = _validate_abs_path(python_exe, "python_exe")
    aroot = _validate_abs_path(app_root, "app_root")
    ddir = _validate_abs_path(data_dir, "data_dir")
    target_browsers = _validate_browsers(browsers)

    launcher_path = hdir / LAUNCHER_NAME
    manifest_path = hdir / MANIFEST_NAME
    if _is_reparse_or_symlink(launcher_path):
        raise ValueError("launcher_symlink")
    if _is_reparse_or_symlink(manifest_path):
        raise ValueError("manifest_symlink")

    manifest_data = bridge._manifest(launcher_path, extension_id)
    launcher_text = build_launcher_script(pexe, aroot, ddir, extension_id)

    launcher_matches = False
    if launcher_path.exists():
        try:
            launcher_matches = launcher_path.read_text("utf-8") == launcher_text.replace("\r\n", "\n") or (
                launcher_path.read_bytes() == launcher_text.encode("utf-8")
            )
        except OSError:
            launcher_matches = False

    manifest_matches = False
    manifest_conflict = False
    if manifest_path.exists():
        try:
            manifest_matches = json.loads(manifest_path.read_text("utf-8")) == manifest_data
            manifest_conflict = not manifest_matches
        except (OSError, ValueError):
            manifest_conflict = True

    reg_plan: dict[str, dict] = {}
    for b in target_browsers:
        subkey = HKCU_KEYS[b]
        existing = registry.get_default(subkey) if registry is not None else None
        if existing is None:
            action = "create"
        elif _norm_path_cmp(existing) == _norm_path_cmp(str(manifest_path)):
            action = "noop"
        else:
            action = "conflict"
        reg_plan[b] = {
            "hive": "HKCU",
            "subkey": subkey,
            "value": str(manifest_path),
            "existing": existing,
            "action": action,
        }

    return {
        "mode": "register",
        "dryRun": True,
        "host": bridge.HOST,
        "extensionId": extension_id,
        "origin": expected_origin,
        "hostDir": str(hdir),
        "launcherPath": str(launcher_path),
        "launcherAction": "noop" if launcher_matches else ("update" if launcher_path.exists() else "create"),
        "manifestPath": str(manifest_path),
        "manifestAction": "noop" if manifest_matches else ("conflict" if manifest_conflict else "create"),
        "manifest": manifest_data,
        "launcherText": launcher_text,
        "registry": reg_plan,
    }


def apply_register(
    *,
    host_dir: str | Path,
    python_exe: str | Path,
    app_root: str | Path,
    data_dir: str | Path,
    extension_id: str,
    browsers: list[str] | tuple[str, ...] | None = None,
    origin: str | None = None,
    apply: bool = False,
    registry: RegistryAdapter | None = None,
) -> dict:
    """Preview or apply Native Messaging Host launcher, manifest, and HKCU keys."""
    active_reg = registry if registry is not None else (WinRegRegistry() if apply else None)
    plan = plan_register(
        host_dir=host_dir,
        python_exe=python_exe,
        app_root=app_root,
        data_dir=data_dir,
        extension_id=extension_id,
        browsers=browsers,
        origin=origin,
        registry=active_reg,
    )
    if not apply:
        return plan

    if plan["manifestAction"] == "conflict":
        raise ValueError("manifest_mismatch")
    for info in plan["registry"].values():
        if info["action"] == "conflict":
            raise ValueError("registry_conflict")

    hdir = Path(plan["hostDir"])
    launcher_path = Path(plan["launcherPath"])
    manifest_path = Path(plan["manifestPath"])
    hdir.mkdir(parents=True, exist_ok=True)

    if plan["launcherAction"] != "noop":
        launcher_path.write_bytes(plan["launcherText"].encode("utf-8"))
    if plan["manifestAction"] == "create":
        bridge.write_host_manifest(hdir, launcher_path, extension_id)

    assert active_reg is not None
    for info in plan["registry"].values():
        if info["action"] == "create":
            active_reg.set_default(info["subkey"], info["value"])

    result = dict(plan)
    result["dryRun"] = False
    return result


def plan_uninstall(
    *,
    host_dir: str | Path,
    extension_id: str,
    browsers: list[str] | tuple[str, ...] | None = None,
    registry: RegistryAdapter | None = None,
) -> dict:
    """Build a dry-run uninstall plan verifying ownership before removing anything."""
    hdir = _validate_abs_path(host_dir, "host_dir")
    bridge.origin_for(extension_id)
    target_browsers = _validate_browsers(browsers)

    launcher_path = hdir / LAUNCHER_NAME
    manifest_path = hdir / MANIFEST_NAME
    if _is_reparse_or_symlink(launcher_path):
        raise ValueError("launcher_symlink")
    if _is_reparse_or_symlink(manifest_path):
        raise ValueError("manifest_symlink")

    manifest_action = "absent"
    if manifest_path.exists():
        expected = bridge._manifest(launcher_path, extension_id)
        try:
            current = json.loads(manifest_path.read_text("utf-8"))
        except (OSError, ValueError):
            manifest_action = "conflict"
        else:
            manifest_action = "remove" if current == expected else "conflict"

    reg_plan: dict[str, dict] = {}
    for b in target_browsers:
        subkey = HKCU_KEYS[b]
        existing = registry.get_default(subkey) if registry is not None else None
        if existing is None:
            action = "absent"
        elif _norm_path_cmp(existing) == _norm_path_cmp(str(manifest_path)):
            action = "remove"
        else:
            action = "conflict"
        reg_plan[b] = {
            "hive": "HKCU",
            "subkey": subkey,
            "expected": str(manifest_path),
            "existing": existing,
            "action": action,
        }

    return {
        "mode": "uninstall",
        "dryRun": True,
        "host": bridge.HOST,
        "extensionId": extension_id,
        "hostDir": str(hdir),
        "launcherPath": str(launcher_path),
        "launcherAction": "remove" if launcher_path.exists() else "absent",
        "manifestPath": str(manifest_path),
        "manifestAction": manifest_action,
        "registry": reg_plan,
    }


def apply_uninstall(
    *,
    host_dir: str | Path,
    extension_id: str,
    browsers: list[str] | tuple[str, ...] | None = None,
    apply: bool = False,
    registry: RegistryAdapter | None = None,
) -> dict:
    """Preview or remove only verified matching HKCU entries, manifest, and launcher."""
    active_reg = registry if registry is not None else (WinRegRegistry() if apply else None)
    plan = plan_uninstall(
        host_dir=host_dir,
        extension_id=extension_id,
        browsers=browsers,
        registry=active_reg,
    )
    if not apply:
        return plan

    if plan["manifestAction"] == "conflict":
        raise ValueError("manifest_mismatch")
    for info in plan["registry"].values():
        if info["action"] == "conflict":
            raise ValueError("registry_conflict")

    assert active_reg is not None
    for info in plan["registry"].values():
        if info["action"] == "remove":
            active_reg.delete_key(info["subkey"])

    if plan["manifestAction"] == "remove":
        bridge.remove_host_manifest(plan["hostDir"], plan["launcherPath"], extension_id)
    launcher_path = Path(plan["launcherPath"])
    if plan["launcherAction"] == "remove" and launcher_path.exists():
        launcher_path.unlink()

    result = dict(plan)
    result["dryRun"] = False
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m link_downloader.extension_host_setup",
        description="Preview (default --dry-run) or register/uninstall Luma Native Messaging Host in HKCU.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    reg = sub.add_parser("register", help="Generate host launcher/manifest and register HKCU keys.")
    reg.add_argument("--host-dir", required=True)
    reg.add_argument("--python-exe", default=sys.executable)
    reg.add_argument("--app-root", default=str(Path(__file__).resolve().parents[1]))
    reg.add_argument("--data-dir", required=True)
    reg.add_argument("--extension-id", required=True)
    reg.add_argument("--origin", default=None)
    reg.add_argument("--browser", dest="browsers", action="append", choices=SUPPORTED_BROWSERS)
    reg_mode = reg.add_mutually_exclusive_group()
    reg_mode.add_argument("--dry-run", action="store_true", default=True)
    reg_mode.add_argument("--apply", action="store_true", default=False)

    unreg = sub.add_parser("uninstall", help="Remove verified matching HKCU keys, manifest, and launcher.")
    unreg.add_argument("--host-dir", required=True)
    unreg.add_argument("--extension-id", required=True)
    unreg.add_argument("--browser", dest="browsers", action="append", choices=SUPPORTED_BROWSERS)
    unreg_mode = unreg.add_mutually_exclusive_group()
    unreg_mode.add_argument("--dry-run", action="store_true", default=True)
    unreg_mode.add_argument("--apply", action="store_true", default=False)

    args = parser.parse_args(argv)
    try:
        if args.command == "register":
            result = apply_register(
                host_dir=args.host_dir,
                python_exe=args.python_exe,
                app_root=args.app_root,
                data_dir=args.data_dir,
                extension_id=args.extension_id,
                browsers=args.browsers,
                origin=args.origin,
                apply=bool(args.apply),
            )
            result.pop("launcherText", None)
        else:
            result = apply_uninstall(
                host_dir=args.host_dir,
                extension_id=args.extension_id,
                browsers=args.browsers,
                apply=bool(args.apply),
            )
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": exc.args[0] if exc.args else "invalid"}, ensure_ascii=False))
        return 2

    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
