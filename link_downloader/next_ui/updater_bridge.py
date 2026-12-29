"""Non-intrusive in-app update bridge backed by ECDSA P-256 signed manifests.

Strictly opt-in / user-triggered: no network request happens automatically in
offline harnesses or when no signing public key is pinned. Mirrors the UX of
MoyerZhang-Claude/link-downloader (subtle badge -> release notes + mirror pick
-> SHA-256 verify -> silent update) with capybara-course-helper's signed schema.
"""

from __future__ import annotations

from contextlib import ExitStack
import http.client
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.parse import urlsplit

from PySide6.QtCore import QTimer, Property, QObject, Signal, Slot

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


def _build_opener(proxy: str | None = None):
    if proxy == "":
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if proxy and proxy.lower().startswith(("http://", "https://")):
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener()


def _default_fetch_json(url: str, proxy: str | None = None) -> dict[str, Any]:
    public_network.validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": f"LumaDownloader/{VERSION}", "Accept": "application/json"})
    with _build_opener(proxy).open(req, timeout=15) as resp:
        data = resp.read(512 * 1024)
    obj = json.loads(data.decode("utf-8"))
    if not isinstance(obj, dict):
        raise update_manifest.ManifestError("远端更新清单格式无效。")
    return obj


_NOTE_GROUPS = ("新功能", "改进", "修复")


def parse_release_notes(notes: str) -> list[dict[str, Any]]:
    """Group markdown release notes into ``[{'title': '新功能', 'items': [...]}]``."""
    lines = [line.rstrip() for line in (notes or "").replace("\r\n", "\n").split("\n")]
    groups: list[dict[str, Any]] = []
    plain: list[str] = []
    cur: dict[str, Any] | None = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        hm = re.match(r"^###\s*(.+?)\s*#*$", line)
        if hm:
            cur = {"title": hm.group(1).strip(), "items": []}
            groups.append(cur)
            continue
        if re.match(r"^#{1,2}\s", line):
            continue
        bm = re.match(r"^(?:[-*+•]|\d+[.、])\s+(.*)$", line)
        text = (bm.group(1) if bm else line).strip()
        if not text:
            continue
        target = cur["items"] if cur is not None else plain
        if bm or not target:
            target.append(text)
        else:
            target[-1] += " " + text
    groups = [g for g in groups if g["items"]]
    if groups:
        order = {t: i for i, t in enumerate(_NOTE_GROUPS)}
        groups.sort(key=lambda g: order.get(g["title"], len(order)))
        if plain:
            groups.insert(0, {"title": "", "items": plain})
        return groups
    return [{"title": "", "items": plain}] if plain else []


_PART_SUFFIX = ".part"
_META_SUFFIX = ".part.json"
_CONTENT_RANGE_RE = re.compile(r"\Abytes\s+(\d+)-(\d+)/(\d+|\*)\Z", re.I)
_TRANSIENT_HTTP = frozenset({408, 425, 429, 500, 502, 503, 504})
_DEFAULT_BACKOFF = (0.5, 1.0, 2.0)


def _part_path(dest: Path) -> Path:
    return dest.with_name(dest.name + _PART_SUFFIX)


def _meta_path(dest: Path) -> Path:
    return dest.with_name(dest.name + _META_SUFFIX)


def _discard_partial(part: Path, meta: Path) -> None:
    for path in (part, meta):
        try:
            path.unlink()
        except OSError:
            pass


def _remove_download_files(dest: Path) -> None:
    for path in (dest, _part_path(dest), _meta_path(dest)):
        try:
            path.unlink()
        except OSError:
            pass


def _prune_old_downloads(download_dir: Path, *, keep: Path) -> int:
    """Remove obsolete ``Luma-Setup-*.exe`` (and ``.part``) files, keeping ``keep``."""
    removed = 0
    keep_resolved = keep.resolve()
    try:
        entries = list(download_dir.iterdir())
    except OSError:
        return 0
    for entry in entries:
        if not entry.is_file():
            continue
        name = entry.name
        if not (name.startswith("Luma-Setup-") and (
            name.endswith(".exe") or name.endswith(".exe.part") or name.endswith(".exe.part.json")
        )):
            continue
        try:
            if entry.resolve() == keep_resolved:
                continue
            entry.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def clean_stale_downloads(download_dir: Path, *, max_part_age_seconds: int = 86400) -> int:
    """Startup cleanup: drop stale partial files and keep only the newest Setup EXE."""
    base = Path(download_dir)
    if not base.is_dir():
        return 0
    now = time.time()
    removed = 0
    exes: list[Path] = []
    try:
        entries = list(base.iterdir())
    except OSError:
        return 0
    for entry in entries:
        if not entry.is_file():
            continue
        name = entry.name
        if not name.startswith("Luma-Setup-"):
            continue
        if name.endswith(".exe"):
            exes.append(entry)
        elif name.endswith(".exe.part") or name.endswith(".exe.part.json"):
            try:
                if now - entry.stat().st_mtime >= max_part_age_seconds:
                    entry.unlink()
                    removed += 1
            except OSError:
                pass
    if len(exes) > 1:
        exes.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in exes[1:]:
            try:
                stale.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def _read_meta(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_meta(path: Path, data: dict[str, Any]) -> None:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _header_value(headers: Any, name: str) -> str | None:
    if headers is None:
        return None
    value = None
    try:
        value = headers.get(name)
    except Exception:
        value = None
    if value is None and hasattr(headers, "items"):
        try:
            for key, item in headers.items():
                if str(key).lower() == name.lower():
                    value = item
                    break
        except Exception:
            value = None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return int(getattr(exc, "code", 0) or 0) in _TRANSIENT_HTTP
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout, http.client.HTTPException)):
        return True
    return isinstance(exc, OSError)


def _sleep_backoff(sleep: Callable[[float], None], backoff: Sequence[float], retry_index: int) -> None:
    if not backoff:
        return
    delay = float(backoff[min(max(0, retry_index), len(backoff) - 1)])
    if delay > 0:
        sleep(delay)


def _default_download(
    url: str,
    dest: Path,
    expected_size: int,
    on_progress: Callable[[int], None],
    *,
    opener: Callable[..., Any] | None = None,
    validator: Callable[[str], Any] | None = None,
    sleep: Callable[[float], None] | None = None,
    max_attempts: int = 4,
    backoff: Sequence[float] = _DEFAULT_BACKOFF,
) -> None:
    """Download with Range-safe resume and bounded exponential backoff.

    A sidecar ``.part.json`` records the URL, expected size and HTTP validators
    (ETag / Last-Modified). Interrupted transfers resume with ``Range`` +
    ``If-Range``; a 200 response that ignores Range truncates and restarts;
    416 and validator/size changes discard the partial file. Final size and
    SHA-256 verification remain in :func:`update_manifest.verify_artifact_file`.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    validate = validator or public_network.validate_url
    open_url = opener or urllib.request.urlopen
    sleep_fn = sleep or time.sleep
    attempts_limit = max(1, int(max_attempts))
    delays = tuple(float(x) for x in backoff)

    part = _part_path(dest)
    meta_path = _meta_path(dest)
    other_mirror = False
    meta = _read_meta(meta_path) if part.exists() else None
    if not part.exists() and meta_path.exists():
        _discard_partial(part, meta_path)
        meta = None
    if part.exists():
        try:
            offset = part.stat().st_size
        except OSError:
            offset = 0
        valid_meta = (
            isinstance(meta, dict)
            and isinstance(meta.get("url"), str)
            and meta.get("expected_size") == expected_size
        )
        if not valid_meta or (expected_size > 0 and offset > expected_size):
            _discard_partial(part, meta_path)
            meta = None
            offset = 0
        elif meta["url"] != url:
            # Keep the previous mirror's bytes until this one sends data.
            # Never forward its validators or append across URLs.
            other_mirror = True
            meta = None
            offset = 0
        elif expected_size > 0 and offset == expected_size:
            os.replace(part, dest)
            _discard_partial(part, meta_path)
            on_progress(100)
            return
    else:
        offset = 0

    validate(url)

    last_pct = -1

    def emit(written: int) -> None:
        nonlocal last_pct
        if expected_size <= 0:
            return
        pct = min(99, int(written * 100 / expected_size))
        if pct != last_pct:
            last_pct = pct
            on_progress(pct)

    if offset > 0:
        emit(offset)

    attempt = 0
    last_error: BaseException | None = None
    while attempt < attempts_limit:
        attempt += 1
        offset = part.stat().st_size if not other_mirror and part.exists() else 0
        if expected_size > 0 and offset > expected_size:
            _discard_partial(part, meta_path)
            meta = None
            offset = 0
        headers = {
            "User-Agent": f"LumaDownloader/{VERSION}",
            "Accept-Encoding": "identity",
        }
        sent_range = offset > 0
        if sent_range:
            headers["Range"] = f"bytes={offset}-"
            if isinstance(meta, dict):
                etag = str(meta.get("etag") or "").strip()
                last_mod = str(meta.get("last_modified") or "").strip()
                if etag and not etag.startswith("W/"):
                    headers["If-Range"] = etag
                elif last_mod:
                    headers["If-Range"] = last_mod
        req = urllib.request.Request(url, headers=headers)
        try:
            resp = open_url(req, timeout=60)
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            try:
                exc.close()
            except Exception:
                pass
            if code == 416:
                if sent_range and attempt < attempts_limit:
                    _discard_partial(part, meta_path)
                    meta = None
                    last_error = exc
                    continue
                _discard_partial(part, meta_path)
                raise update_manifest.ManifestError("下载服务器拒绝续传请求（HTTP 416），已中止。") from exc
            if code in _TRANSIENT_HTTP:
                last_error = exc
                if attempt < attempts_limit:
                    _sleep_backoff(sleep_fn, delays, attempt - 1)
                    continue
                break
            raise update_manifest.ManifestError(f"下载更新包失败：HTTP {code}") from exc
        except Exception as exc:
            if _is_transient(exc):
                last_error = exc
                if attempt < attempts_limit:
                    _sleep_backoff(sleep_fn, delays, attempt - 1)
                    continue
                break
            raise

        should_retry = False
        with resp:
            status = int(getattr(resp, "status", None) or getattr(resp, "code", None) or 0)
            resp_headers = getattr(resp, "headers", None)
            if status == 416:
                if sent_range and attempt < attempts_limit:
                    _discard_partial(part, meta_path)
                    meta = None
                    last_error = RuntimeError("HTTP 416")
                    continue
                _discard_partial(part, meta_path)
                raise update_manifest.ManifestError("下载服务器拒绝续传请求（HTTP 416），已中止。")
            if status not in (200, 206):
                if status in _TRANSIENT_HTTP:
                    last_error = RuntimeError(f"HTTP {status}")
                    should_retry = True
                else:
                    raise update_manifest.ManifestError(f"下载更新包失败：HTTP {status}")
            else:
                etag = _header_value(resp_headers, "ETag")
                last_mod = _header_value(resp_headers, "Last-Modified")
                if status == 206:
                    content_range = _header_value(resp_headers, "Content-Range") or ""
                    match = _CONTENT_RANGE_RE.match(content_range)
                    valid_range = bool(match)
                    start = end = 0
                    total: int | None = None
                    if match:
                        start = int(match.group(1))
                        end = int(match.group(2))
                        total_raw = match.group(3)
                        total = None if total_raw == "*" else int(total_raw)
                        if end < start or (total is not None and end >= total):
                            valid_range = False
                    if not valid_range:
                        if attempt < attempts_limit:
                            _discard_partial(part, meta_path)
                            meta = None
                            last_error = RuntimeError("无效的 Content-Range")
                            continue
                        _discard_partial(part, meta_path)
                        raise update_manifest.ManifestError("更新包续传响应无效，已中止。")
                    if expected_size > 0 and total is not None and total != expected_size:
                        _discard_partial(part, meta_path)
                        raise update_manifest.ManifestError(
                            f"更新包大小与清单不一致：期望 {expected_size} 字节，远端 {total} 字节。"
                        )
                    if start != offset:
                        if attempt < attempts_limit:
                            _discard_partial(part, meta_path)
                            meta = None
                            last_error = RuntimeError("Content-Range 起点不匹配")
                            continue
                        _discard_partial(part, meta_path)
                        raise update_manifest.ManifestError("更新包续传范围不匹配，已中止。")
                    if offset > 0 and isinstance(meta, dict):
                        old_etag = str(meta.get("etag") or "").strip()
                        old_last_mod = str(meta.get("last_modified") or "").strip()
                        etag_changed = bool(old_etag) and etag != old_etag
                        mod_changed = bool(old_last_mod) and last_mod != old_last_mod
                        if etag_changed or mod_changed:
                            if attempt < attempts_limit:
                                _discard_partial(part, meta_path)
                                meta = None
                                last_error = RuntimeError("远端资源已变化")
                                continue
                            _discard_partial(part, meta_path)
                            raise update_manifest.ManifestError("远端更新资源在下载期间发生变化，已中止。")
                    mode = "ab"
                    written = offset
                else:
                    content_length = _header_value(resp_headers, "Content-Length")
                    if expected_size > 0 and content_length is not None:
                        try:
                            remote_size = int(content_length)
                        except ValueError:
                            remote_size = None
                        if remote_size is not None and remote_size != expected_size:
                            _discard_partial(part, meta_path)
                            raise update_manifest.ManifestError(
                                f"更新包大小与清单不一致：期望 {expected_size} 字节，远端 {remote_size} 字节。"
                            )
                    mode = "wb"
                    written = 0
                    if offset > 0:
                        last_pct = -1
                        emit(0)
                response_meta = {
                    "url": url,
                    "expected_size": expected_size,
                    "etag": etag or "",
                    "last_modified": last_mod or "",
                }
                oversize = False
                with ExitStack() as stack:
                    out = None
                    while True:
                        try:
                            chunk = resp.read(128 * 1024)
                        except Exception as exc:
                            if _is_transient(exc):
                                last_error = exc
                                should_retry = True
                                break
                            raise
                        if not chunk:
                            break
                        if out is None:
                            out = stack.enter_context(open(part, mode))
                            if other_mirror:
                                meta_path.unlink(missing_ok=True)
                                other_mirror = False
                            meta = response_meta
                            _write_meta(meta_path, meta)
                        out.write(chunk)
                        written += len(chunk)
                        if expected_size > 0 and written > expected_size:
                            oversize = True
                            break
                        emit(written)
                if oversize:
                    _discard_partial(part, meta_path)
                    raise update_manifest.ManifestError(
                        f"更新包大小超出清单限制：期望 {expected_size} 字节。"
                    )
                if should_retry:
                    pass
                elif out is not None and (expected_size <= 0 or written == expected_size):
                    os.replace(part, dest)
                    _discard_partial(part, meta_path)
                    on_progress(100)
                    return
                else:
                    last_error = RuntimeError(f"下载中断，仅收到 {written}/{expected_size} 字节")
                    should_retry = True

        if should_retry:
            if attempt < attempts_limit:
                _sleep_backoff(sleep_fn, delays, attempt - 1)
                continue
            break

    detail = f"：{last_error}" if last_error else ""
    raise RuntimeError(f"更新包下载失败（已尝试 {attempts_limit} 次）{detail}")


class UpdaterBridge(QObject):
    stateChanged = Signal()
    _verificationDone = Signal(object, object)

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
        active_task_count: Callable[[], int] | None = None,
        proxy_getter: Callable[[], str | None] | None = None,
        skip_version_getter: Callable[[], str] | None = None,
        skip_version_setter: Callable[[str], Any] | None = None,
        quit_fn: Callable[[], Any] | None = None,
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
        self._fetcher = fetcher
        self._downloader = downloader
        self._launcher = launcher or subprocess.Popen
        self._browser_opener = browser_opener or webbrowser.open
        self._download_dir = Path(download_dir) if download_dir is not None else Path(tempfile.gettempdir()) / "luma-updates"
        self._active_task_count = active_task_count
        self._proxy_getter = proxy_getter
        self._skip_version_getter = skip_version_getter
        self._skip_version_setter = skip_version_setter
        self._quit_fn = quit_fn

        self._verificationDone.connect(self._on_verification_done)
        self._status = "idle"
        self._message = ""
        self._info: update_manifest.UpdateInfo | None = None
        self._selected_mirror = 0
        self._progress = 0
        self._downloaded_path: Path | None = None
        self._confirm_install_pending = False
        self._confirm_snapshot: tuple[bool, int] | None = None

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

    @Property("QVariantList", notify=stateChanged)
    def notesSections(self) -> list[dict[str, Any]]:
        return parse_release_notes(self._info.release_notes) if self._info else []

    @Property(bool, notify=stateChanged)
    def confirmInstallPending(self) -> bool:
        return bool(self._confirm_install_pending)

    @Slot()
    def cancelInstallConfirm(self) -> None:
        if self._confirm_install_pending:
            self._confirm_install_pending = False
            self._confirm_snapshot = None
            self._set_state(self._status, "已暂缓安装，已校验安装包已保留，下次点击可直接安装。")

    @Slot(result=bool)
    def skipCurrentUpdate(self) -> bool:
        if self._busy or not self._info:
            return False
        ver = self._info.version
        if self._skip_version_setter is not None:
            self._skip_version_setter(ver)
        self._info = None
        self._confirm_install_pending = False
        self._confirm_snapshot = None
        self._set_state("idle", f"已跳过 v{ver}，有更新版本时会再提示。")
        return True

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
        if self._busy or not self._info:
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
        proxy = self._proxy_getter() if self._proxy_getter is not None else None
        for url in self._manifest_urls:
            try:
                raw = self._fetcher(url) if self._fetcher is not None else _default_fetch_json(url, proxy=proxy)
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
            self._confirm_install_pending = False
            self._confirm_snapshot = None
            skipped = self._skip_version_getter() if self._skip_version_getter is not None else ""
            if skipped and skipped == info.version:
                self._info = None
                self._set_state("up_to_date", f"已跳过 v{info.version}。")
                return False
            self._set_state("available", f"发现新版本 v{info.version}，已通过签名校验。")
            return True

        self._info = None
        self._set_state("error", f"检查更新失败：{last_exc}")
        return False

    @property
    def _busy(self) -> bool:
        return self._status in ("checking", "downloading", "verifying", "installing")

    def _start_update_task(self, status: str, message: str, name: str, work: Callable[[], bool]) -> None:
        # Reserve the operation in the GUI slot before another click can arrive.
        self._confirm_install_pending = False
        self._confirm_snapshot = None
        self._progress = 0
        self._downloaded_path = None
        self._set_state(status, message)

        def run() -> None:
            try:
                work()
            except Exception:
                # Unexpected setup errors can include local paths or proxy details.
                if status == "checking":
                    self._info = None
                    self._set_state("error", "无法完成更新检查，请检查更新配置后重试。")
                else:
                    self._set_state("error", "无法完成更新包下载，请重试。")

        try:
            threading.Thread(target=run, daemon=True, name=name).start()
        except (RuntimeError, OSError):
            self._set_state("error", "无法启动更新任务，请稍后重试。")

    @Slot()
    def checkForUpdates(self) -> None:
        if self._busy:
            return
        self._info = None
        self._start_update_task("checking", "正在检查更新…", "luma-update-check", self.check_now_sync)

    def _mirror_attempt_order(self, info: update_manifest.UpdateInfo) -> list[update_manifest.UpdateMirror]:
        """Selected mirror first, then GitHub fallback, then any remaining mirrors."""
        if not info.mirrors:
            return []
        selected = info.mirrors[max(0, min(self._selected_mirror, len(info.mirrors) - 1))]
        order = [selected]
        for mirror in info.mirrors:
            if mirror is selected:
                continue
            host = (urlsplit(mirror.url).hostname or "").lower()
            if mirror.id == "github" or host == "github.com" or host.endswith(".githubusercontent.com"):
                if mirror not in order:
                    order.append(mirror)
        for mirror in info.mirrors:
            if mirror not in order:
                order.append(mirror)
        return order

    def download_now_sync(self) -> bool:
        if not self._info:
            self._set_state("error", "暂无可下载的已验证更新。")
            return False
        info = self._info
        candidates = self._mirror_attempt_order(info)
        try:
            self._download_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._set_state("error", "无法创建更新目录，请检查磁盘空间和写入权限后重试。")
            return False
        target = self._download_dir / f"Luma-Setup-{info.version}.exe"
        errors: list[str] = []
        for index, mirror in enumerate(candidates):
            self._progress = 0
            self._set_state("downloading", f"正在从「{mirror.name}」下载 v{info.version}…")
            try:
                if self._downloader is not None:
                    self._downloader(mirror.url, target, info.size, self._on_progress)
                else:
                    proxy = self._proxy_getter() if self._proxy_getter is not None else None
                    opener = _build_opener(proxy).open if proxy is not None else None
                    _default_download(mirror.url, target, info.size, self._on_progress, opener=opener)
            except update_manifest.ManifestError as exc:
                _remove_download_files(target)
                self._downloaded_path = None
                self._set_state("error", f"下载或校验失败：{exc}")
                return False
            except Exception as exc:
                try:
                    if target.exists():
                        target.unlink()
                except OSError:
                    pass
                errors.append(f"{mirror.name}: {exc}")
                continue
            try:
                update_manifest.verify_artifact_file(target, info)
            except Exception as exc:
                _remove_download_files(target)
                self._downloaded_path = None
                self._set_state("error", f"下载或校验失败：{exc}")
                return False
            _prune_old_downloads(self._download_dir, keep=target)
            self._downloaded_path = target
            self._progress = 100
            if index > 0:
                self._set_state(
                    "ready",
                    f"v{info.version} 已通过「{mirror.name}」下载并通过 SHA-256 校验，点击即可安装并重启。",
                )
            else:
                self._set_state("ready", f"v{info.version} 已下载并通过 SHA-256 校验，点击即可安装并重启。")
            return True
        self._downloaded_path = None
        detail = "；".join(errors) if errors else "无可用镜像"
        self._set_state("error", f"下载或校验失败：{detail}")
        return False

    def _on_progress(self, pct: int) -> None:
        val = max(0, min(100, int(pct)))
        if val != self._progress:
            self._progress = val
            self.stateChanged.emit()

    @Slot()
    def downloadUpdate(self) -> None:
        if self._busy or not self._info:
            return
        self._start_update_task("downloading", "正在准备下载更新包…", "luma-update-dl", self.download_now_sync)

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
        """Build Inno Setup silent-update args for Inno and legacy hash16 installs alike.

        Legacy hash16 roots (``<root>/<hash16>``) are upgraded in place by installing
        into ``<root>``; the modern WPF/Inno installer also accepts the older
        ``--silent-update <root> <menu> <relaunch>`` form for older installed clients.
        """
        target = self._resolve_install_target(app_dir)
        if target is not None:
            install_root = target[0]
            return [
                str(installer),
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/CLOSEAPPLICATIONS",
                f"/DIR={install_root}",
                "/LUMA_RELAUNCH=1",
            ]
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

    @Slot()
    def requestInstall(self) -> None:
        self._begin_install(background=True)

    def installUpdate(self) -> bool:
        return self._begin_install(background=False)

    def _begin_install(self, *, background: bool) -> bool:
        if self._busy:
            return False
        if not self.canInstall or self._downloaded_path is None or self._info is None:
            self._confirm_install_pending = False
            self._confirm_snapshot = None
            self._downloaded_path = None
            self._set_state("error", "更新包不可用，请重新下载。")
            return False
        confirmed = self._confirm_install_pending
        confirmed_snapshot = self._confirm_snapshot if confirmed else None
        if self._needs_confirmation(confirmed_snapshot):
            return False
        verify_snapshot = confirmed_snapshot if confirmed else (True, 0)
        self._confirm_install_pending = False
        self._confirm_snapshot = None
        path, info = self._downloaded_path, self._info
        if not background:
            return self._finish_install(self._verified_stamp(path, info), verify_snapshot)

        def verify() -> None:
            self._verificationDone.emit(self._verified_stamp(path, info), verify_snapshot)

        self._set_state("verifying", "正在复核安装包，请稍候…")
        try:
            threading.Thread(target=verify, daemon=True, name="luma-install-verify").start()
        except (RuntimeError, OSError):
            self._set_state("ready", "无法启动安装包校验，请稍后重试。")
        return False

    @staticmethod
    def _file_stamp(path: Path) -> tuple[int, ...]:
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

    @classmethod
    def _verified_stamp(cls, path: Path, info: update_manifest.UpdateInfo) -> tuple[int, ...] | None:
        try:
            stamp = cls._file_stamp(path)
            update_manifest.verify_artifact_file(path, info)
            return stamp
        except Exception:
            return None

    @Slot(object, object)
    def _on_verification_done(self, stamp, confirmed) -> None:
        if self._status == "verifying":
            self._finish_install(stamp, confirmed)

    def _finish_install(self, stamp, confirmed) -> bool:
        # The Qt event queue can delay launch after hashing finishes.
        try:
            unchanged = self._downloaded_path is not None and stamp == self._file_stamp(self._downloaded_path)
        except OSError:
            unchanged = False
        if not unchanged:
            self._downloaded_path = None
            self._set_state("error", "无法读取更新包或文件已变化，已停止安装。请重新下载。")
            return False
        if isinstance(confirmed, tuple) and len(confirmed) == 2:
            snapshot: tuple[bool, int] | None = (bool(confirmed[0]), int(confirmed[1]))
        elif confirmed is True:
            snapshot = None
        else:
            snapshot = (True, 0)
        if self._status == "verifying" and snapshot is not None and self._needs_confirmation(snapshot):
            return False
        return self._launch_install()

    def _query_active_tasks(self) -> tuple[bool, int]:
        if self._active_task_count is None:
            return True, 0
        try:
            raw = self._active_task_count()
            if raw is None:
                return False, 0
            count = int(raw)
            if count < 0:
                return False, 0
            return True, count
        except Exception:
            return False, 0

    def _needs_confirmation(self, confirmed_snapshot: tuple[bool, int] | None = None) -> bool:
        count_known, active = self._query_active_tasks()
        increased = False
        if confirmed_snapshot is not None:
            prev_known, prev_active = confirmed_snapshot
            if not prev_known:
                return False
            if count_known and active <= prev_active:
                return False
            increased = count_known and active > prev_active
        else:
            if count_known and active == 0:
                return False
        self._confirm_install_pending = True
        self._confirm_snapshot = (count_known, active)
        if not count_known:
            detail = "暂时无法确认后台任务数量，"
        elif increased:
            detail = f"校验期间新增了后台任务，当前有 {active} 个任务正在下载，"
        else:
            detail = f"还有 {active} 个任务正在下载，"
        self._set_state(
            "ready",
            f"{detail}再次点击「确认安装」将退出并安装更新（进行中的任务会安全暂停并保留断点）。",
        )
        return True

    def _launch_install(self) -> bool:
        cmd = self._resolve_install_command(self._downloaded_path)
        if cmd is None:
            self._set_state("ready", "当前为源码或便携版目录，请手动运行已校验的安装包完成升级。")
            return False
        try:
            self._launcher(cmd)
        except Exception:
            self._set_state("ready", "未能启动安装器，请检查运行权限后重试安装。")
            return False
        self._set_state("installing", "已启动静默更新程序，应用即将退出以完成安装并自动重启…")
        # Let the current process release queue locks and worker files; app.py
        # wires quit_fn to desktop parity's bounded shutdown which pauses tasks.
        if self._quit_fn is not None:
            QTimer.singleShot(300, self._quit_for_update)
        return True

    def _quit_for_update(self) -> None:
        if self._quit_fn is not None:
            self._quit_fn()
