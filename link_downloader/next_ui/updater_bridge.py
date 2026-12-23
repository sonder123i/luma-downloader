"""Non-intrusive in-app update bridge backed by ECDSA P-256 signed manifests.

Strictly opt-in / user-triggered: no network request happens automatically in
offline harnesses or when no signing public key is pinned. Mirrors the UX of
MoyerZhang-Claude/link-downloader (subtle badge -> release notes + mirror pick
-> SHA-256 verify -> silent update) with capybara-course-helper's signed schema.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from PySide6.QtCore import Property, QObject, Signal, Slot

from .. import public_network, update_manifest
from ..brand import VERSION

DEFAULT_MANIFEST_URL = "https://github.com/sonder123i/luma-downloader/releases/latest/download/stable.json"
DEFAULT_RELEASES_URL = "https://github.com/sonder123i/luma-downloader/releases"
DEFAULT_CHANNEL = "stable"
_HEX16 = re.compile(r"\A[0-9a-f]{16}\Z")


def _format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return ""
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _parse_manifest_urls(primary: str | None, fallbacks: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    urls: list[str] = []
    if primary:
        urls.append(primary.strip())
    env_list = os.environ.get("LUMA_UPDATE_MANIFEST_URLS", "")
    if env_list:
        for item in env_list.split(","):
            val = item.strip()
            if val:
                urls.append(val)
    if fallbacks:
        for item in fallbacks:
            val = str(item).strip()
            if val:
                urls.append(val)
    if not urls:
        urls.append(DEFAULT_MANIFEST_URL)
    dedup: list[str] = []
    for u in urls:
        if u not in dedup:
            dedup.append(u)
    return tuple(dedup)


def _default_fetch_json(url: str) -> dict[str, Any]:
    public_network.validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": f"LumaDownloader/{VERSION}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = resp.read(512 * 1024)
    obj = json.loads(data.decode("utf-8"))
    if not isinstance(obj, dict):
        raise update_manifest.ManifestError("远端更新清单格式无效。")
    return obj


def _default_download(url: str, dest: Path, expected_size: int, on_progress: Callable[[int], None]) -> None:
    public_network.validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": f"LumaDownloader/{VERSION}"})
    written = 0
    last_pct = -1
    with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(128 * 1024)
            if not chunk:
                break
            out.write(chunk)
            written += len(chunk)
            if expected_size > 0:
                pct = min(99, int(written * 100 / expected_size))
                if pct != last_pct:
                    last_pct = pct
                    on_progress(pct)
    on_progress(100)


class UpdaterBridge(QObject):
    stateChanged = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        current_version: str = VERSION,
        manifest_url: str | None = None,
        manifest_urls: list[str] | tuple[str, ...] | None = None,
        releases_url: str | None = None,
        keys_path: Path | None = None,
        expected_channel: str = DEFAULT_CHANNEL,
        fetcher: Callable[[str], dict[str, Any]] | None = None,
        downloader: Callable[[str, Path, int, Callable[[int], None]], None] | None = None,
        launcher: Callable[[list[str]], Any] | None = None,
        browser_opener: Callable[[str], Any] | None = None,
        download_dir: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._current_version = str(current_version or VERSION)
        self._current_code = update_manifest.parse_version_code(self._current_version)
        primary_url = (manifest_url or os.environ.get("LUMA_UPDATE_MANIFEST_URL") or DEFAULT_MANIFEST_URL).strip()
        self._manifest_urls = _parse_manifest_urls(primary_url, manifest_urls)
        self._manifest_url = self._manifest_urls[0]
        self._releases_url = (releases_url or DEFAULT_RELEASES_URL).strip()
        self._keys_path = keys_path
        self._expected_channel = expected_channel
        self._fetcher = fetcher or _default_fetch_json
        self._downloader = downloader or _default_download
        self._launcher = launcher or subprocess.Popen
        self._browser_opener = browser_opener or webbrowser.open
        self._download_dir = Path(download_dir) if download_dir is not None else Path(tempfile.gettempdir()) / "luma-updates"

        self._status = "idle"
        self._message = ""
        self._info: update_manifest.UpdateInfo | None = None
        self._selected_mirror = 0
        self._progress = 0
        self._downloaded_path: Path | None = None

    @Property(str, notify=stateChanged)
    def status(self) -> str:
        return self._status

    @Property(bool, notify=stateChanged)
    def available(self) -> bool:
        return self._info is not None

    @Property(str, notify=stateChanged)
    def version(self) -> str:
        return self._info.version if self._info else ""

    @Property(str, notify=stateChanged)
    def currentVersion(self) -> str:
        return self._current_version

    @Property(str, notify=stateChanged)
    def releaseNotes(self) -> str:
        return self._info.release_notes if self._info else ""

    @Property(str, notify=stateChanged)
    def message(self) -> str:
        return self._message

    @Property(int, notify=stateChanged)
    def progress(self) -> int:
        return self._progress

    @Property("QVariantList", notify=stateChanged)
    def mirrors(self) -> list[dict[str, str]]:
        if not self._info:
            return []
        return [{"id": m.id, "name": m.name, "url": m.url} for m in self._info.mirrors]

    @Property(int, notify=stateChanged)
    def selectedMirrorIndex(self) -> int:
        return self._selected_mirror

    @Property(bool, notify=stateChanged)
    def canInstall(self) -> bool:
        return self._status == "ready" and self._downloaded_path is not None and self._downloaded_path.is_file()

    @Property(str, notify=stateChanged)
    def sizeLabel(self) -> str:
        return _format_size(self._info.size) if self._info else ""

    @Property(str, constant=True)
    def releasesUrl(self) -> str:
        return self._releases_url

    @Slot(result=bool)
    def openReleasesPage(self) -> bool:
        parsed = urlsplit(self._releases_url)
        if parsed.scheme.lower() != "https" or not parsed.netloc:
            return False
        try:
            self._browser_opener(self._releases_url)
            return True
        except Exception:
            return False

    def _set_state(self, status: str, message: str = "") -> None:
        self._status = status
        self._message = message
        self.stateChanged.emit()

    @Slot(int)
    def selectMirror(self, index: int) -> None:
        if not self._info:
            return
        if 0 <= index < len(self._info.mirrors) and index != self._selected_mirror:
            self._selected_mirror = index
            self.stateChanged.emit()

    def check_now_sync(self) -> bool:
        """Synchronous check for unit tests and background threads.

        Tries configured manifest endpoints in order on *network* errors only.
        Any ManifestError (bad signature, channel mismatch, tampered schema,
        or already up-to-date) fails closed immediately without retrying other
        endpoints.
        """
        trusted = update_manifest.load_trusted_keys(self._keys_path)
        if not trusted:
            self._info = None
            self._set_state("idle", "当前内测版尚未配置更新签名公钥，请前往 GitHub Releases 手动获取。")
            return False
        self._set_state("checking", "正在检查更新…")
        last_exc: Exception | None = None
        for url in self._manifest_urls:
            try:
                raw = self._fetcher(url)
            except update_manifest.ManifestError as exc:
                self._info = None
                self._set_state("error", str(exc))
                return False
            except Exception as exc:
                last_exc = exc
                continue
            try:
                info = update_manifest.verify_manifest(
                    raw,
                    trusted,
                    current_version_code=self._current_code,
                    expected_channel=self._expected_channel,
                    require_newer=True,
                )
            except update_manifest.ManifestError as exc:
                msg = str(exc)
                self._info = None
                if "当前已是最新版本" in msg:
                    self._set_state("up_to_date", f"已是最新版本（v{self._current_version}）。")
                    return False
                self._set_state("error", msg)
                return False
            self._info = info
            self._selected_mirror = 0
            self._downloaded_path = None
            self._progress = 0
            self._set_state("available", f"发现新版本 v{info.version}，已通过签名校验。")
            return True

        self._info = None
        self._set_state("error", f"检查更新失败：{last_exc}")
        return False

    @Slot()
    def checkForUpdates(self) -> None:
        if self._status in ("checking", "downloading"):
            return
        threading.Thread(target=self.check_now_sync, daemon=True, name="luma-update-check").start()

    def download_now_sync(self) -> bool:
        if not self._info:
            self._set_state("error", "暂无可下载的已验证更新。")
            return False
        info = self._info
        mirror = info.mirrors[max(0, min(self._selected_mirror, len(info.mirrors) - 1))]
        self._download_dir.mkdir(parents=True, exist_ok=True)
        target = self._download_dir / f"Luma-Setup-{info.version}.exe"
        self._progress = 0
        self._set_state("downloading", f"正在从「{mirror.name}」下载 v{info.version}…")
        try:
            self._downloader(mirror.url, target, info.size, self._on_progress)
            update_manifest.verify_artifact_file(target, info)
        except Exception as exc:
            try:
                if target.exists():
                    target.unlink()
            except OSError:
                pass
            self._downloaded_path = None
            self._set_state("error", f"下载或校验失败：{exc}")
            return False
        self._downloaded_path = target
        self._progress = 100
        self._set_state("ready", f"v{info.version} 已下载并通过 SHA-256 校验，点击即可安装并重启。")
        return True

    def _on_progress(self, pct: int) -> None:
        val = max(0, min(100, int(pct)))
        if val != self._progress:
            self._progress = val
            self.stateChanged.emit()

    @Slot()
    def downloadUpdate(self) -> None:
        if self._status in ("checking", "downloading") or not self._info:
            return
        threading.Thread(target=self.download_now_sync, daemon=True, name="luma-update-dl").start()

    def _resolve_install_target(self, app_dir: Path | None = None) -> tuple[Path, Path] | None:
        """Return (install_root, start_menu_dir) only for real hash16 installs."""
        pkg_root = Path(app_dir) if app_dir is not None else Path(__file__).resolve().parents[2]
        if not _HEX16.match(pkg_root.name):
            return None
        install_root = pkg_root.parent
        appdata = os.environ.get("APPDATA", "")
        menu = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "LinkDesktop"
        return (install_root, menu)

    @staticmethod
    def _is_inno_install(pkg_root: Path) -> bool:
        """Detect an Inno Setup per-user installation via marker file or uninstaller."""
        marker = pkg_root / "luma-install.ini"
        if marker.is_file():
            try:
                text = marker.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return False
            return "kind=inno" in text.replace(" ", "").lower()
        return (pkg_root / "unins000.exe").is_file() and (pkg_root / "runtime" / "python" / "pythonw.exe").is_file()

    def _resolve_install_command(self, installer: Path, app_dir: Path | None = None) -> list[str] | None:
        """Build silent-update CLI args for Inno Setup or legacy WindowsSetup.cs installs."""
        target = self._resolve_install_target(app_dir)
        if target is not None:
            install_root, menu_dir = target
            return [str(installer), "--silent-update", str(install_root), str(menu_dir), "1"]
        pkg_root = Path(app_dir) if app_dir is not None else Path(__file__).resolve().parents[2]
        if self._is_inno_install(pkg_root):
            return [
                str(installer),
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/CLOSEAPPLICATIONS",
                f"/DIR={pkg_root}",
                "/LUMA_RELAUNCH=1",
            ]
        return None

    @Slot(result=bool)
    def installUpdate(self) -> bool:
        if not self.canInstall or self._downloaded_path is None:
            self._set_state("error", "请先完成更新包下载与校验。")
            return False
        cmd = self._resolve_install_command(self._downloaded_path)
        if cmd is None:
            self._set_state("ready", "当前为源码或便携版目录，请手动运行已校验的安装包完成升级。")
            return False
        try:
            self._launcher(cmd)
        except Exception as exc:
            self._set_state("error", f"启动更新安装器失败：{exc}")
            return False
        self._set_state("ready", "已启动静默更新程序，即将自动重启…")
        return True
