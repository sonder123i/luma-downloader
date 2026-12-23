"""Signed update manifest verifier (schema v2, ECDSA P-256 + SHA-256).

Modeled after the ``capybara-course-helper`` dual-channel signed manifest format:
only public keys live in ``link_downloader/assets/update-keys.json``; signing
private keys never enter the repository. Reuses ``pycryptodomex`` (already
locked in ``pyproject.toml``) with zero extra runtime dependencies.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import DSS

from . import public_network

SCHEMA_VERSION = 2
VALID_CHANNELS = ("stable", "test")
DEFAULT_KEYS_PATH = Path(__file__).resolve().parent / "assets" / "update-keys.json"
_HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")
_KEY_ID = re.compile(r"\A[A-Za-z0-9._-]{1,64}\Z")
_MIRROR_ID = re.compile(r"\A[a-z0-9-]{1,32}\Z")
_VERSION_CORE = re.compile(r"\A(\d+)\.(\d+)\.(\d+)(?:[-+][A-Za-z0-9.-]+)?\Z")


class ManifestError(ValueError):
    """Raised when an update manifest fails structural, safety or signature checks."""


@dataclass(frozen=True)
class UpdateMirror:
    id: str
    name: str
    url: str


@dataclass(frozen=True)
class UpdateInfo:
    channel: str
    key_id: str
    version: str
    version_code: int
    size: int
    sha256: str
    source_sha: str
    published_at: str
    release_notes: str
    force_update: bool
    mirrors: tuple[UpdateMirror, ...]


def parse_version_code(version: str) -> int:
    match = _VERSION_CORE.match(str(version or "").strip())
    if not match:
        raise ManifestError(f"版本号格式无效：{version!r}")
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    if minor >= 100 or patch >= 100:
        raise ManifestError(f"次版本/修订号须小于 100：{version!r}")
    return major * 10000 + minor * 100 + patch


def canonical_payload_bytes(manifest: dict[str, Any]) -> bytes:
    payload = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def load_trusted_keys(path: Path | None = None) -> dict[str, str]:
    target = Path(path) if path is not None else DEFAULT_KEYS_PATH
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"无法读取更新公钥清单：{exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError("更新公钥清单格式无效。")
    keys: dict[str, str] = {}
    entries = data.get("keys")
    if not isinstance(entries, list):
        raise ManifestError("更新公钥清单缺少 keys 数组。")
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key_id = str(entry.get("keyId") or "").strip()
        pem = str(entry.get("publicKeyPem") or "").strip()
        if _KEY_ID.match(key_id) and "PUBLIC KEY" in pem:
            keys[key_id] = pem
    return keys


def _validate_mirror_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if not url:
        raise ManifestError("更新镜像地址为空。")
    parts = urlsplit(url)
    if parts.scheme.lower() != "https":
        raise ManifestError(f"更新镜像必须使用 HTTPS：{url}")
    if parts.username or parts.password:
        raise ManifestError("更新镜像地址不允许包含用户名或密码。")
    try:
        public_network.validate_url(url)
    except Exception as exc:
        raise ManifestError(f"更新镜像地址未通过公网安全校验：{exc}") from exc
    return url


def verify_manifest(
    manifest: dict[str, Any],
    trusted_keys: dict[str, str],
    *,
    current_version_code: int = 0,
    expected_channel: str | None = None,
    require_newer: bool = True,
) -> UpdateInfo:
    if not isinstance(manifest, dict):
        raise ManifestError("更新清单不是 JSON 对象。")
    if manifest.get("schemaVersion") != SCHEMA_VERSION:
        raise ManifestError(f"不支持的更新清单版本：{manifest.get('schemaVersion')!r}")

    channel = manifest.get("channel")
    if channel not in VALID_CHANNELS:
        raise ManifestError(f"无效的更新渠道：{channel!r}")
    if expected_channel is not None and channel != expected_channel:
        raise ManifestError(f"更新渠道不匹配：期望 {expected_channel}，收到 {channel}")

    key_id = manifest.get("keyId")
    if not isinstance(key_id, str) or not _KEY_ID.match(key_id):
        raise ManifestError("更新清单 keyId 无效。")
    if not trusted_keys or key_id not in trusted_keys:
        raise ManifestError(f"更新清单签名密钥不受信任：{key_id}")

    version = str(manifest.get("version") or "").strip()
    if not version:
        raise ManifestError("更新清单缺少 version。")
    version_code = manifest.get("versionCode")
    if type(version_code) is not int or version_code < 1:
        raise ManifestError("更新清单 versionCode 必须为正整数。")
    if require_newer and version_code <= current_version_code:
        raise ManifestError(f"当前已是最新版本（本地 {current_version_code}，远端 {version_code}）。")

    size = manifest.get("size")
    if type(size) is not int or size <= 0 or size > 2 * 1024 * 1024 * 1024:
        raise ManifestError("更新包大小字段无效。")

    sha256_hex = manifest.get("sha256")
    if not isinstance(sha256_hex, str) or not _HEX64.match(sha256_hex):
        raise ManifestError("更新清单 sha256 必须是 64 位小写十六进制。")

    source_sha = str(manifest.get("sourceSha") or "").strip()
    if source_sha and not re.match(r"\A[0-9a-f]{7,40}\Z", source_sha):
        raise ManifestError("更新清单 sourceSha 格式无效。")

    published_at = str(manifest.get("publishedAt") or "").strip()
    release_notes = str(manifest.get("releaseNotes") or "")
    force_update = manifest.get("forceUpdate")
    if type(force_update) is not bool:
        raise ManifestError("更新清单 forceUpdate 必须是布尔值。")

    raw_mirrors = manifest.get("mirrors")
    if not isinstance(raw_mirrors, list) or not (1 <= len(raw_mirrors) <= 8):
        raise ManifestError("更新清单镜像数量必须在 1 到 8 条之间。")
    mirrors: list[UpdateMirror] = []
    seen_ids: set[str] = set()
    for item in raw_mirrors:
        if not isinstance(item, dict):
            raise ManifestError("更新镜像项格式无效。")
        mid = str(item.get("id") or "").strip()
        mname = str(item.get("name") or "").strip()
        if not _MIRROR_ID.match(mid) or not (1 <= len(mname) <= 40):
            raise ManifestError(f"更新镜像元数据无效：{item!r}")
        if mid in seen_ids:
            raise ManifestError(f"更新镜像 id 重复：{mid}")
        seen_ids.add(mid)
        mirrors.append(UpdateMirror(id=mid, name=mname, url=_validate_mirror_url(str(item.get("url") or ""))))

    sig_b64 = manifest.get("signature")
    if not isinstance(sig_b64, str) or not sig_b64.strip():
        raise ManifestError("更新清单缺少 signature。")
    try:
        signature = base64.b64decode(sig_b64.encode("ascii"), validate=True)
    except Exception as exc:
        raise ManifestError("更新清单签名 Base64 格式无效。") from exc

    try:
        public_key = ECC.import_key(trusted_keys[key_id])
        verifier = DSS.new(public_key, "fips-186-3", encoding="der")
        digest = SHA256.new(canonical_payload_bytes(manifest))
        verifier.verify(digest, signature)
    except ValueError as exc:
        raise ManifestError("更新清单签名校验失败，已拒绝使用。") from exc
    except Exception as exc:
        raise ManifestError(f"更新清单验签出错：{exc}") from exc

    return UpdateInfo(
        channel=channel,
        key_id=key_id,
        version=version,
        version_code=version_code,
        size=size,
        sha256=sha256_hex,
        source_sha=source_sha,
        published_at=published_at,
        release_notes=release_notes,
        force_update=force_update,
        mirrors=tuple(mirrors),
    )


def verify_artifact_file(path: Path, info: UpdateInfo) -> None:
    file_path = Path(path)
    if not file_path.is_file():
        raise ManifestError("下载的更新文件不存在。")
    actual_size = file_path.stat().st_size
    if actual_size != info.size:
        raise ManifestError(f"更新包大小不匹配：期望 {info.size} 字节，实际 {actual_size} 字节。")
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    actual_sha = h.hexdigest().lower()
    if actual_sha != info.sha256:
        raise ManifestError("更新包 SHA-256 校验失败，已中止安装。")
