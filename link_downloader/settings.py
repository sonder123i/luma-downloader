"""Persisted user preferences kept outside the download and history stores.

The file is small, plain JSON and written atomically so a crash cannot leave a
half-written configuration behind. Unknown keys are preserved on save, which
keeps older and newer builds from clobbering each other's settings.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QStandardPaths, Signal

from .ui.theme import normalize_mode

SETTINGS_FILE = "settings.json"
APP_FOLDER = "LinkDownloadDesktop"

DEFAULTS = {
    "theme": "system",
    "oled_pure_black": False,
    "show_hints": True,
    "font_scale": 100,
    "ui_font_family": "Microsoft YaHei UI",
    "clipboard_watch": False,
    "minimize_to_tray": True,
    "notify_on_complete": True,
    "notify_sound": True,
    "open_folder_on_complete": False,
    "default_download_dir": "",
    "video_download_dir": "",
    "video_default_output": "video",
    "auto_subfolder": False,
    "show_hdr": False,
    "douyin_live_photo": True,
    "save_cover": False,
    "embed_cover": False,
    "download_danmaku": False,
    "burn_danmaku": False,
    "danmaku_area": 50,
    "danmaku_fps": "source",
    "keep_original_after_danmaku": True,
    "download_subtitle": False,
    "subtitle_lang": "zh-Hans",
    "embed_subtitle": False,
    "proxy_mode": "system",
    "proxy_url": "",
    "core_update_channel": "stable",
    "core_check_on_start": True,
    "core_auto_download": False,
    "skip_app_version": "",
    "gdrive_enabled": False,
    "gdrive_keep_local": True,
    "gdrive_folder": "LumaDownloads",
    "gdrive_client_secret_path": "",
    "hotkey_enabled": False,
    "hotkey": "Ctrl+Alt+D",
    "first_run_done": False,
}

BOOL_KEYS = {
    "oled_pure_black",
    "show_hints",
    "clipboard_watch",
    "minimize_to_tray",
    "notify_on_complete",
    "notify_sound",
    "open_folder_on_complete",
    "auto_subfolder",
    "show_hdr",
    "douyin_live_photo",
    "save_cover",
    "embed_cover",
    "download_danmaku",
    "burn_danmaku",
    "keep_original_after_danmaku",
    "download_subtitle",
    "embed_subtitle",
    "core_check_on_start",
    "core_auto_download",
    "gdrive_enabled",
    "gdrive_keep_local",
    "hotkey_enabled",
    "first_run_done",
}


def settings_path() -> Path:
    """Return a stable config location even before the app name is applied.

    The app data root is taken from ``AppLocalDataLocation`` so the file sits
    beside the existing task and history data. The folder name is fixed
    instead of taken from Qt, which would otherwise depend on whether the
    application name had been set yet.
    """
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    if not base:
        return Path.home() / ".link-downloader" / SETTINGS_FILE
    return Path(base).parent / APP_FOLDER / SETTINGS_FILE


def valid_download_dir(value) -> str:
    """Resolve an existing absolute directory without creating or changing it."""
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        path = Path(value.strip())
        return str(path) if path.is_absolute() and path.is_dir() else ""
    except (OSError, ValueError):
        return ""


def _clean(key: str, value):
    if key in BOOL_KEYS:
        return bool(value)
    if key == "theme":
        return normalize_mode(value)
    if key == "hotkey":
        text = str(value or "").strip()
        return text or DEFAULTS["hotkey"]
    if key == "video_default_output":
        return value if value in ("audio", "cover") else "video"
    if key == "video_download_dir":
        return value.strip() if isinstance(value, str) and Path(value.strip()).is_absolute() else ""
    if key == "default_download_dir":
        return value if isinstance(value, str) else ""
    if key == "font_scale":
        try:
            n = int(value)
            return n if n in (90, 100, 110, 120) else 100
        except (TypeError, ValueError):
            return 100
    if key == "ui_font_family":
        text = str(value or "").strip()
        return text if text else DEFAULTS["ui_font_family"]
    if key == "danmaku_area":
        try:
            n = int(value)
            return n if n in (10, 25, 50, 75, 100) else 50
        except (TypeError, ValueError):
            return 50
    if key == "danmaku_fps":
        return value if value in ("source", "30", "60") else "source"
    if key == "subtitle_lang":
        return value if value in ("zh-Hans", "zh-Hant", "en", "orig") else "zh-Hans"
    if key == "proxy_mode":
        return value if value in ("system", "direct", "manual") else "system"
    if key == "proxy_url":
        return str(value or "").strip()[:240]
    if key == "core_update_channel":
        return value if value in ("stable", "nightly") else "stable"
    if key == "skip_app_version":
        return str(value or "").strip()[:40]
    if key == "gdrive_folder":
        return str(value or "").strip()[:120] or "LumaDownloads"
    if key == "gdrive_client_secret_path":
        return str(value or "").strip()[:300]
    return value


class SettingsStore(QObject):
    """Read and write the preference file, notifying listeners on change."""

    changed = Signal(str)

    def __init__(self, path=None, parent=None):
        super().__init__(parent)
        self.path = Path(path) if path else settings_path()
        self._values = dict(DEFAULTS)
        self._can_write = True
        self._corrupt_settled = False
        self._dirty_keys: set[str] = set()
        self.error = ""
        self._load()

    def _backup_corrupt(self) -> str | None:
        """Preserve a corrupt settings file as ``.corrupt`` before replacing it."""
        if not self.path.exists():
            return None
        try:
            original = self.path.read_bytes()
        except OSError:
            return None
        candidate = self.path.with_name(self.path.name + ".corrupt")
        counter = 1
        while candidate.exists():
            try:
                if candidate.read_bytes() == original:
                    return candidate.name
            except OSError:
                pass
            counter += 1
            candidate = self.path.with_name(f"{self.path.name}.corrupt.{counter}")
        try:
            shutil.copyfile(self.path, candidate)
            return candidate.name
        except OSError:
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                pass
            return None

    def _read_disk(self) -> tuple[dict | None, str]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}, "missing"
        except OSError as error:
            self.error = f"无法读取设置：{error.strerror or error}"
            return None, "error"
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return None, "corrupt"
        if not isinstance(data, dict):
            return None, "format"
        return data, "ok"

    def _load(self) -> None:
        data, status = self._read_disk()
        if status == "missing":
            return
        if status == "error":
            # Never overwrite an existing unreadable settings file.
            self._can_write = False
            return
        if status in ("corrupt", "format"):
            backup = self._backup_corrupt()
            if backup:
                self._corrupt_settled = True
                note = "设置文件内容损坏" if status == "corrupt" else "设置文件格式不正确"
                self.error = f"{note}，已备份为 {backup} 并使用默认设置。"
            else:
                self._can_write = False
                note = "设置文件内容损坏" if status == "corrupt" else "设置文件格式不正确"
                self.error = f"{note}且无法备份，已保留原文件并使用默认设置。"
            return
        for key, value in data.items():
            self._values[key] = _clean(key, value) if key in DEFAULTS else value

    def get(self, key, default=None):
        if key in self._values:
            return self._values[key]
        return DEFAULTS.get(key, default)

    def __getitem__(self, key):
        return self.get(key)

    def set(self, key, value, *, save: bool = True) -> bool:
        cleaned = _clean(key, value) if key in DEFAULTS else value
        had = key in self._values
        previous = self._values.get(key)
        if had and previous == cleaned:
            return False
        self._values[key] = cleaned
        was_dirty = key in self._dirty_keys
        self._dirty_keys.add(key)
        if save:
            if not self.save():
                if had:
                    self._values[key] = previous
                else:
                    self._values.pop(key, None)
                if not was_dirty:
                    self._dirty_keys.discard(key)
                return False
        self.changed.emit(key)
        return True

    def update(self, values: dict, *, save: bool = True) -> bool:
        touched = []
        rollback = {}
        for key, value in values.items():
            cleaned = _clean(key, value) if key in DEFAULTS else value
            had = key in self._values
            previous = self._values.get(key)
            if not had or previous != cleaned:
                rollback[key] = (had, previous, key in self._dirty_keys)
                self._values[key] = cleaned
                self._dirty_keys.add(key)
                touched.append(key)
        if touched:
            if save:
                if not self.save():
                    for key, (had, previous, was_dirty) in rollback.items():
                        if had:
                            self._values[key] = previous
                        else:
                            self._values.pop(key, None)
                        if not was_dirty:
                            self._dirty_keys.discard(key)
                    return False
            for key in touched:
                self.changed.emit(key)
        return True

    def as_dict(self) -> dict:
        return dict(self._values)

    def save(self) -> bool:
        if not self._can_write:
            if not self.error:
                self.error = "无法保存设置：原设置文件不可读取或无法备份，已保留原文件。"
            return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            self.error = f"无法保存设置：{error.strerror or error}"
            return False
        # Short-lived per-file lock only around read-merge-replace so concurrent
        # processes never clobber disjoint keys; never held across Qt signals.
        lock = QLockFile(str(self.path.with_name(self.path.name + ".lock")))
        lock.setStaleLockTime(5000)
        if not lock.tryLock(2000):
            if lock.error() == QLockFile.LockError.LockFailedError:
                self.error = "无法保存设置：配置文件正被其他进程写入，请稍后重试。"
            else:
                self.error = "无法保存设置：无法创建配置锁文件，请检查目录写入权限。"
            return False
        keys_to_write = set(self._dirty_keys)
        temp_name = ""
        try:
            merged = dict(self._values)
            disk_data, status = self._read_disk()
            if status == "ok" and disk_data is not None:
                self._corrupt_settled = False
                base = {}
                for key, value in disk_data.items():
                    base[key] = _clean(key, value) if key in DEFAULTS else value
                if keys_to_write:
                    for key in keys_to_write:
                        if key in self._values:
                            base[key] = self._values[key]
                        else:
                            base.pop(key, None)
                else:
                    base.update(self._values)
                merged = base
                for key, value in base.items():
                    if key not in keys_to_write:
                        self._values[key] = value
            elif status == "error":
                return False
            elif status in ("corrupt", "format") and not self._corrupt_settled:
                backup = self._backup_corrupt()
                if not backup:
                    self._can_write = False
                    self.error = "设置文件损坏且无法备份，已保留原文件。"
                    return False
                self._corrupt_settled = True
            data = json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True)
            handle, temp_name = tempfile.mkstemp(
                prefix=".settings-", suffix=".tmp", dir=str(self.path.parent)
            )
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            last_error: OSError | None = None
            for attempt in range(4):
                try:
                    os.replace(temp_name, self.path)
                    temp_name = ""
                    break
                except PermissionError as error:
                    last_error = error
                    time.sleep(0.02 * (attempt + 1))
            if temp_name:
                raise last_error if last_error is not None else OSError("replace failed")
        except OSError as error:
            self.error = f"无法保存设置：{error.strerror or error}"
            return False
        finally:
            if temp_name:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
            lock.unlock()
        self._dirty_keys.difference_update(keys_to_write)
        self._corrupt_settled = False
        self.error = ""
        return True

    def download_dir(self, fallback: str) -> str:
        """Return the configured download directory, or the system default."""
        value = str(self._values.get("default_download_dir") or "").strip()
        return value or fallback
