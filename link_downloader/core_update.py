"""SHA-256 verified hot update manager for paired yt-dlp + yt-dlp-ejs wheels.

Updates are staged in ``core_update.next``, validated file-by-file against a
``versions.json`` SHA-256 manifest, promoted atomically to ``core_update`` on
next startup while keeping ``core_update.prev`` for instant rollback.

Safety boundaries enforced before any wheel file hits disk:
- required 64-hex SHA-256 match on every wheel archive;
- reject zip-slip paths (``..``, absolute paths, drive letters, backslashes);
- reject symlinks and native executables/libraries (``.exe``, ``.dll``, ``.pyd``,
  ``.so``, ``.bat``, ``.cmd``, ``.ps1``, ``.vbs``);
- only allow ``yt_dlp/``, ``yt_dlp_ejs/``, and ``*.dist-info/`` entries;
- cap entry count and total uncompressed size.
"""

from __future__ import annotations

import hashlib
import importlib.machinery
import io
import json
import logging
import os
import re
import shutil
import stat
import sys
import time
import uuid
import zipfile
from pathlib import Path
from typing import Iterable, Sequence

PACKAGES = ("yt_dlp", "yt_dlp_ejs")
MANIFEST_NAME = "versions.json"
MAX_FILES = 4000
MAX_TOTAL_BYTES = 80 * 1024 * 1024
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_FORBIDDEN_EXTS = frozenset({".exe", ".dll", ".pyd", ".so", ".dylib", ".bat", ".cmd", ".ps1", ".vbs", ".scr"})
_VERSION_RE = re.compile(r"__version__\s*=\s*['\"]([^'\"]+)['\"]")

_LOG = logging.getLogger(__name__)


class UpdateError(RuntimeError):
    """Raised when a wheel update fails integrity or safety checks."""


class _OverrideFinder:
    """Meta-path finder serving ``yt_dlp`` and ``yt_dlp_ejs`` from one override dir."""

    def __init__(self, override_dir: Path):
        self.override_dir = override_dir.resolve()

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] not in PACKAGES:
            return None
        search = [str(self.override_dir)] if "." not in fullname else path
        if not search:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, search)
        if spec and spec.origin:
            try:
                Path(spec.origin).resolve().relative_to(self.override_dir)
                return spec
            except ValueError:
                return None
        return None


def _dirs(data_dir: Path | str) -> tuple[Path, Path, Path, Path]:
    base = Path(data_dir)
    active = base / "core_update"
    pending = base / "core_update.next"
    prev = base / "core_update.prev"
    reset = base / "core_update.reset"
    return active, pending, prev, reset


def parse_version_key(version: str | None) -> tuple[tuple[int, int, int, int], int, int]:
    """Compare stable (``2026.12.19``) and nightly (``2026.12.19.2330.dev0``) versions."""
    raw = str(version or "").strip()
    if not raw:
        return ((0, 0, 0, 0), 0, 0)
    dev_match = re.search(r"\.?dev(\d+)$", raw, re.I)
    is_stable = 0 if dev_match else 1
    dev_num = int(dev_match.group(1)) if dev_match else 0
    core = raw[: dev_match.start()] if dev_match else raw
    nums = [int(p) for p in re.findall(r"\d+", core)[:4]]
    while len(nums) < 4:
        nums.append(0)
    return ((nums[0], nums[1], nums[2], nums[3]), is_stable, dev_num)


def _read_version(init_file: Path) -> str | None:
    try:
        text = init_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    match = _VERSION_RE.search(text)
    return match.group(1) if match else None


def dir_version(folder: Path | str) -> str | None:
    root = Path(folder)
    if not (root / "yt_dlp" / "__init__.py").is_file():
        return None
    return _read_version(root / "yt_dlp" / "version.py")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str, chunk_size: int = 256 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def file_hashes(root: Path | str) -> dict[str, str]:
    base = Path(root)
    out: dict[str, str] = {}
    for pkg in PACKAGES:
        pkg_dir = base / pkg
        if not pkg_dir.is_dir():
            continue
        for current, dirs, files in os.walk(pkg_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                path = Path(current) / name
                rel = path.relative_to(base).as_posix()
                out[rel] = sha256_file(path)
    return out


def _safe_member_path(name: str) -> str | None:
    """Validate a zip entry path; return normalized POSIX path or None if directory."""
    if not name or "\x00" in name:
        raise UpdateError("更新包包含非法路径。")
    norm = name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise UpdateError("更新包包含绝对路径，已拒绝。")
    parts = norm.split("/")
    if any(part == ".." for part in parts):
        raise UpdateError("更新包包含越界路径，已拒绝。")
    clean_parts = [part for part in parts if part and part != "."]
    if not clean_parts:
        return None
    if norm.endswith("/"):
        return None
    top = clean_parts[0]
    if top not in PACKAGES and not top.endswith(".dist-info"):
        raise UpdateError(f"更新包包含未授权目录：{top}")
    ext = Path(clean_parts[-1]).suffix.lower()
    if ext in _FORBIDDEN_EXTS:
        raise UpdateError(f"更新包包含禁止的文件类型：{ext}")
    return "/".join(clean_parts)


def _extract_wheel(wheel_bytes: bytes, expected_sha256: str, dest: Path) -> None:
    digest = str(expected_sha256 or "").strip().lower()
    if not _HEX64.fullmatch(digest):
        raise UpdateError("缺少有效的 SHA-256 校验值。")
    actual = sha256_bytes(wheel_bytes)
    if actual != digest:
        raise UpdateError("更新包 SHA-256 校验不匹配，已拒绝安装。")

    total_bytes = 0
    count = 0
    dest_root = dest.resolve()
    try:
        archive = zipfile.ZipFile(io.BytesIO(wheel_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise UpdateError("更新包不是有效的 wheel 压缩文件。") from exc

    with archive:
        for info in archive.infolist():
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UpdateError("更新包包含符号链接，已拒绝。")
            rel = _safe_member_path(info.filename)
            if rel is None:
                continue
            count += 1
            if count > MAX_FILES:
                raise UpdateError("更新包文件数量超限，已拒绝。")
            total_bytes += info.file_size
            if total_bytes > MAX_TOTAL_BYTES:
                raise UpdateError("更新包解压体积超限，已拒绝。")
            target = (dest_root / rel).resolve()
            try:
                target.relative_to(dest_root)
            except ValueError as exc:
                raise UpdateError("更新包路径越界，已拒绝。") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info, "r") as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, length=65536)


def _rename_retry(src: Path, dst: Path) -> None:
    for delay in (0.05, 0.15, 0.3):
        try:
            os.rename(src, dst)
            return
        except PermissionError:
            time.sleep(delay)
    os.rename(src, dst)


def _retire_dir(folder: Path) -> None:
    if not folder.exists():
        return
    if verify_dir(folder):
        shutil.rmtree(folder, ignore_errors=True)
        return
    backup = folder.with_name(f"{folder.name}.saved-{uuid.uuid4().hex}")
    os.rename(folder, backup)
    _prune_saved_dirs(folder.parent, keep_max=1)


def _prune_saved_dirs(data_dir: Path | str, *, keep_max: int = 1) -> int:
    """Keep at most ``keep_max`` newest ``core_update*.saved-*`` backup directories."""
    base = Path(data_dir)
    if not base.is_dir():
        return 0
    try:
        saved = [
            p for p in base.iterdir()
            if p.is_dir() and p.name.startswith("core_update") and ".saved-" in p.name
        ]
    except OSError:
        return 0
    if len(saved) <= max(0, keep_max):
        return 0
    saved.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for stale in saved[max(0, keep_max):]:
        shutil.rmtree(stale, ignore_errors=True)
        if not stale.exists():
            removed += 1
    return removed


def stage_from_wheels(
    data_dir: Path | str,
    wheels: Sequence[tuple[str, bytes, str]],
    *,
    now: float | None = None,
) -> dict[str, object]:
    """Validate and extract paired wheel bytes into ``core_update.next``."""
    if not wheels:
        raise UpdateError("未提供任何更新包。")
    _active, pending, _prev, _reset = _dirs(data_dir)
    staging = pending.with_name(f"{pending.name}.{uuid.uuid4().hex}.tmp")
    staging.mkdir(parents=True, exist_ok=True)
    try:
        for _filename, blob, expected in wheels:
            _extract_wheel(blob, expected, staging)
        if not (staging / "yt_dlp" / "__init__.py").is_file():
            raise UpdateError("更新包缺少 yt_dlp 主模块。")
        version = dir_version(staging)
        if not version:
            raise UpdateError("无法读取更新包 yt_dlp 版本号。")
        manifest: dict[str, object] = {
            "version": version,
            "installed_at": time.time() if now is None else now,
            "files": file_hashes(staging),
        }
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if pending.exists():
            shutil.rmtree(pending, ignore_errors=True)
        _rename_retry(staging, pending)
        return manifest
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def verify_dir(folder: Path | str) -> bool:
    """Verify every file under ``yt_dlp/`` and ``yt_dlp_ejs/`` matches ``versions.json``."""
    root = Path(folder)
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.is_file():
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        want = manifest.get("files") if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return False
    if not isinstance(want, dict) or not want:
        return False
    have = file_hashes(root)
    return have == want


def promote_pending(data_dir: Path | str) -> bool:
    """Promote validated ``core_update.next`` to ``core_update``, saving ``.prev``."""
    active, pending, prev, _reset = _dirs(data_dir)
    if not (pending / MANIFEST_NAME).is_file():
        return False
    if not verify_dir(pending):
        _retire_dir(pending)
        return False
    if active.exists():
        if prev.exists():
            _retire_dir(prev)
        _rename_retry(active, prev)
    try:
        _rename_retry(pending, active)
    except OSError:
        if prev.exists() and not active.exists():
            _rename_retry(prev, active)
        raise
    return True


def rollback(data_dir: Path | str) -> bool:
    """Restore ``core_update.prev`` as the active override; return True if restored."""
    active, _pending, prev, _reset = _dirs(data_dir)
    if not prev.exists() or not verify_dir(prev):
        if active.exists():
            _retire_dir(active)
        return False
    if active.exists():
        _retire_dir(active)
    _rename_retry(prev, active)
    return True


def request_reset(data_dir: Path | str) -> Path:
    """Mark the next startup to remove the hot override and revert to bundled."""
    _active, _pending, _prev, reset = _dirs(data_dir)
    reset.parent.mkdir(parents=True, exist_ok=True)
    reset.write_text("reset\n", encoding="utf-8")
    return reset


def remove_finder() -> None:
    sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, _OverrideFinder)]


def install_override(
    data_dir: Path | str,
    *,
    bundled_version: str | None = None,
    register_finder: bool = True,
) -> bool:
    """Apply reset/pending transitions and activate a verified override if newer."""
    active, _pending, _prev, reset = _dirs(data_dir)
    _prune_saved_dirs(data_dir, keep_max=1)
    if reset.exists():
        if active.exists():
            shutil.rmtree(active, ignore_errors=True)
        try:
            reset.unlink()
        except OSError:
            pass
    try:
        promote_pending(data_dir)
    except OSError:
        _LOG.exception("未能换上新内核，保留更新包")
        return False

    if not (active / "yt_dlp" / "__init__.py").is_file():
        return False
    if not verify_dir(active) or not smoke_test_dir(active):
        _LOG.warning("在线更新内核未通过完整性或冒烟自检，尝试回滚或回退到内置版本。")
        if not rollback(data_dir):
            return False

    override_ver = dir_version(active)
    if override_ver and bundled_version:
        if parse_version_key(override_ver) <= parse_version_key(bundled_version):
            shutil.rmtree(active, ignore_errors=True)
            return False

    if register_finder:
        remove_finder()
        sys.meta_path.insert(0, _OverrideFinder(active))
    return True


_ALLOWED_PYPI_HOSTS = frozenset({"pypi.org", "files.pythonhosted.org"})
_MAX_WHEEL_DOWNLOAD_BYTES = 25 * 1024 * 1024
_DEFAULT_TIMEOUT = 12


def normalize_channel(channel: str | None) -> str:
    return "nightly" if str(channel or "").strip().lower() == "nightly" else "stable"


def _is_prerelease(version: str) -> bool:
    return bool(re.search(r"(?:a|b|rc|dev)\d*$", str(version or "").strip(), re.I))


def _validate_pypi_url(url: str) -> str:
    from urllib.parse import urlsplit
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_PYPI_HOSTS:
        raise UpdateError("更新源地址不在允许的 HTTPS 白名单内。")
    return parsed.geturl()


def smoke_test_dir(folder: Path | str) -> bool:
    """Lightweight offline sanity check before activating an override dir."""
    root = Path(folder)
    init_file = root / "yt_dlp" / "__init__.py"
    ver_file = root / "yt_dlp" / "version.py"
    if not init_file.is_file() or not ver_file.is_file():
        return False
    if not dir_version(root):
        return False
    try:
        for path in (init_file, ver_file):
            source = path.read_text(encoding="utf-8")
            compile(source, str(path), "exec")
    except (OSError, UnicodeError, SyntaxError, ValueError):
        return False
    return True


def resolve_proxy_from_settings(store) -> str | None:
    """Return ``""`` for direct, ``http(s)://...`` for manual, or ``None`` for system."""
    if store is None:
        return None
    mode = str(store.get("proxy_mode") or "system").strip().lower()
    if mode == "direct":
        return ""
    if mode == "manual":
        raw = str(store.get("proxy_url") or "").strip()
        if raw.lower().startswith(("http://", "https://")):
            return raw
    return None


def _build_opener(proxy: str | None = None):
    import urllib.request
    if proxy == "":
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if proxy and proxy.lower().startswith(("http://", "https://")):
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener()


def _default_fetch_json(url: str, timeout: int = _DEFAULT_TIMEOUT, proxy: str | None = None) -> dict[str, object]:
    import urllib.request
    safe_url = _validate_pypi_url(url)
    req = urllib.request.Request(safe_url, headers={"User-Agent": "LumaDownloader-CoreUpdater/1.0"})
    with _build_opener(proxy).open(req, timeout=timeout) as resp:
        raw = resp.read(8 * 1024 * 1024)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise UpdateError("更新元数据格式无效。")
    return data


def _default_fetch_bytes(url: str, timeout: int = _DEFAULT_TIMEOUT, proxy: str | None = None) -> bytes:
    import urllib.request
    safe_url = _validate_pypi_url(url)
    req = urllib.request.Request(safe_url, headers={"User-Agent": "LumaDownloader-CoreUpdater/1.0"})
    buf = bytearray()
    with _build_opener(proxy).open(req, timeout=timeout) as resp:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > _MAX_WHEEL_DOWNLOAD_BYTES:
                raise UpdateError("更新包下载体积超出安全上限。")
    return bytes(buf)


def select_wheel_from_payload(
    payload: dict[str, object],
    *,
    channel: str = "stable",
) -> tuple[str, str, str, str] | None:
    """Return ``(version, filename, url, sha256)`` for the newest matching wheel."""
    ch = normalize_channel(channel)
    releases = payload.get("releases")
    if not isinstance(releases, dict):
        return None
    best: tuple[tuple[tuple[int, int, int, int], int, int], str, str, str, str] | None = None
    for ver, files in releases.items():
        if not isinstance(ver, str) or not isinstance(files, list):
            continue
        if ch == "stable" and _is_prerelease(ver):
            continue
        key = parse_version_key(ver)
        if key[0] == (0, 0, 0, 0):
            continue
        for entry in files:
            if not isinstance(entry, dict):
                continue
            if entry.get("yanked"):
                continue
            if entry.get("packagetype") != "bdist_wheel":
                continue
            filename = str(entry.get("filename") or "")
            if not filename.endswith(".whl"):
                continue
            url = str(entry.get("url") or "")
            digests = entry.get("digests")
            sha = str(digests.get("sha256") if isinstance(digests, dict) else "").strip().lower()
            if not _HEX64.fullmatch(sha):
                continue
            try:
                safe_url = _validate_pypi_url(url)
            except UpdateError:
                continue
            if best is None or key > best[0]:
                best = (key, ver, filename, safe_url, sha)
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


def check_remote_update(
    current_version: str | None,
    *,
    channel: str = "stable",
    proxy: str | None = None,
    fetch_json=None,
) -> dict[str, object]:
    """Check PyPI for a newer yt-dlp (+ optional yt-dlp-ejs) wheel on ``channel``."""
    ch = normalize_channel(channel)
    loader = fetch_json or (lambda u: _default_fetch_json(u, proxy=proxy))
    try:
        main_payload = loader("https://pypi.org/pypi/yt-dlp/json")
        picked = select_wheel_from_payload(main_payload, channel=ch)
        if picked is None:
            return {
                "ok": False,
                "channel": ch,
                "current": str(current_version or ""),
                "latest": "",
                "available": False,
                "wheels": [],
                "message": "未找到匹配的解析内核更新包。",
            }
        latest_ver, fname, url, sha = picked
        wheels: list[tuple[str, str, str]] = [(fname, url, sha)]
        available = parse_version_key(latest_ver) > parse_version_key(current_version)
        if available:
            try:
                ejs_payload = loader("https://pypi.org/pypi/yt-dlp-ejs/json")
                ejs_picked = select_wheel_from_payload(ejs_payload, channel=ch)
                if ejs_picked is not None:
                    _, e_fname, e_url, e_sha = ejs_picked
                    wheels.append((e_fname, e_url, e_sha))
            except Exception:
                # yt-dlp-ejs is best-effort companion; yt-dlp wheel still updates safely.
                pass
        label = "预览版" if ch == "nightly" else "稳定版"
        msg = (
            f"发现新内核 {latest_ver}（{label}），可下载并重启后生效。"
            if available
            else f"当前已是{label}最新内核（{current_version or latest_ver}）。"
        )
        return {
            "ok": True,
            "channel": ch,
            "current": str(current_version or ""),
            "latest": latest_ver,
            "available": available,
            "wheels": wheels,
            "message": msg,
        }
    except Exception as exc:
        return {
            "ok": False,
            "channel": ch,
            "current": str(current_version or ""),
            "latest": "",
            "available": False,
            "wheels": [],
            "message": f"检查解析内核更新失败：{type(exc).__name__}",
        }


def download_and_stage(
    data_dir: Path | str,
    wheels: Sequence[tuple[str, str, str]],
    *,
    proxy: str | None = None,
    fetch_bytes=None,
) -> dict[str, object]:
    """Download HTTPS wheels with SHA-256 verification and stage into ``core_update.next``."""
    loader = fetch_bytes or (lambda u: _default_fetch_bytes(u, proxy=proxy))
    blobs: list[tuple[str, bytes, str]] = []
    for filename, url, expected_sha256 in wheels:
        safe_url = _validate_pypi_url(url)
        data = loader(safe_url)
        blobs.append((filename, data, expected_sha256))
    return stage_from_wheels(data_dir, blobs)
