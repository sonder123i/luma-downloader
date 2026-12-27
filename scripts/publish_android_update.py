#!/usr/bin/env python3
"""Publish a signed Android update notice and verified APK to Cloudflare R2.

The publisher reuses the Windows R2 safety rules: credentials never enter
logs, writes are confined to the ``android`` prefix, immutable release objects
cannot be replaced by different bytes, and no delete operation exists. The
public manifest is signed by the update key and lists R2 first with the GitHub
Release APK as fallback.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Callable, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader import update_manifest  # noqa: E402
from scripts.publish_r2_mirror import (  # noqa: E402
    MirrorSkip,
    ObjectHead,
    PublishResult,
    R2Config,
    SigV4Transport,
    _inspect_objects,
    _public_url,
    _redact,
    _retry,
    _sha256_hex,
    _validate_config,
)

ANDROID_PREFIX = "android"
MAX_MANIFEST_BYTES = 512 * 1024
_VERSION_RE = re.compile(r"\A\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?\Z")


def publish_android_update(
    *,
    artifact_path: Path,
    manifest_path: Path,
    config: R2Config,
    trusted_keys: Mapping[str, str] | None = None,
    transport: object | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> PublishResult:
    warnings: list[str] = []
    uploaded: list[str] = []

    def skipped(reason: str) -> PublishResult:
        safe = _redact(reason, config.access_key_id, config.secret_access_key)
        warnings.append(safe)
        return PublishResult(
            published=False,
            status="skipped",
            warnings=[_redact(item, config.access_key_id, config.secret_access_key) for item in warnings],
            uploaded_keys=uploaded,
            reason=safe,
        )

    try:
        _validate_config(config)
        if config.prefix != ANDROID_PREFIX:
            raise MirrorSkip(f"Android 更新只允许写入 {ANDROID_PREFIX}/ 前缀。")
        manifest_file = Path(manifest_path)
        artifact_file = Path(artifact_path)
        if not manifest_file.is_file():
            raise MirrorSkip("找不到 Android 更新签名清单。")
        if not artifact_file.is_file():
            raise MirrorSkip("找不到 Android APK。")
        manifest_bytes = manifest_file.read_bytes()
        if len(manifest_bytes) > MAX_MANIFEST_BYTES:
            raise MirrorSkip("Android 更新清单体积异常。")
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise MirrorSkip("Android 更新清单不是有效 JSON。") from exc
        if not isinstance(manifest, dict):
            raise MirrorSkip("Android 更新清单格式无效。")
        keys = dict(trusted_keys) if trusted_keys is not None else update_manifest.load_trusted_keys()
        try:
            info = update_manifest.verify_manifest(
                manifest,
                keys,
                current_version_code=0,
                expected_channel="stable",
                require_newer=True,
            )
        except update_manifest.ManifestError as exc:
            raise MirrorSkip(f"Android 更新清单验签失败：{exc}") from exc
        if not _VERSION_RE.match(info.version):
            raise MirrorSkip("Android 更新清单版本格式无效。")
        expected_name = f"Luma-{info.version}.apk"
        if artifact_file.name != expected_name:
            raise MirrorSkip(f"APK 文件名必须为 {expected_name}。")
        try:
            update_manifest.verify_artifact_file(artifact_file, info)
        except update_manifest.ManifestError as exc:
            raise MirrorSkip(f"APK 大小或 SHA-256 校验失败：{exc}") from exc

        release_prefix = f"{config.prefix}/releases/{info.version}"
        apk_key = f"{release_prefix}/{expected_name}"
        version_manifest_key = f"{release_prefix}/stable.json"
        latest_manifest_key = f"{config.prefix}/stable.json"
        apk_url = _public_url(config.public_base_url, apk_key)
        if not info.mirrors or info.mirrors[0].url != apk_url or info.mirrors[0].id != "r2":
            raise MirrorSkip("签名清单必须把当前 R2 APK 地址列为第一下载源。")
        if not any(item.id == "github" and "github.com/" in item.url for item in info.mirrors):
            raise MirrorSkip("签名清单缺少 GitHub Release 备用下载源。")

        artifact_bytes = artifact_file.read_bytes()
        if len(artifact_bytes) != info.size or _sha256_hex(artifact_bytes) != info.sha256:
            raise MirrorSkip("APK 读取后摘要不一致，拒绝上传。")
        manifest_sha = _sha256_hex(manifest_bytes)
        if max(len(artifact_bytes), len(manifest_bytes)) > config.max_object_bytes:
            raise MirrorSkip("APK 或更新清单超过单对象大小上限。")

        r2 = transport if transport is not None else SigV4Transport(config)
        try:
            objects = r2.list_objects(config.prefix + "/")
        except Exception as exc:
            raise MirrorSkip(f"无法核实 Android R2 用量：{exc}") from exc
        existing, total_usage = _inspect_objects(objects, config.prefix)
        targets = (apk_key, version_manifest_key, latest_manifest_key)
        old_target_bytes = sum(existing[key].size for key in targets if key in existing)
        new_bytes = len(artifact_bytes) + len(manifest_bytes) * 2
        projected = total_usage - old_target_bytes + new_bytes
        if total_usage > config.max_total_bytes or projected > config.max_total_bytes:
            raise MirrorSkip(
                f"Android R2 用量将超过上限 {config.max_total_bytes} 字节，已停止上传。"
            )
        if total_usage >= config.warn_threshold or projected >= config.warn_threshold:
            warnings.append("Android R2 用量达到预警阈值，请人工核对旧版本占用。")

        def ensure(
            key: str,
            data: bytes,
            *,
            content_type: str,
            metadata: dict[str, str],
            allow_overwrite: bool,
        ) -> None:
            if not key.startswith(ANDROID_PREFIX + "/") or ".." in key.split("/"):
                raise MirrorSkip(f"拒绝写入 Android 前缀之外的 key：{key}")
            digest = _sha256_hex(data)
            if key in existing and not allow_overwrite:
                head: ObjectHead | None = _retry(
                    f"HEAD {key}",
                    lambda: r2.head_object(key),
                    config=config,
                    sleep=sleep,
                    warnings=warnings,
                )
                if (
                    head is None
                    or head.size != len(data)
                    or head.metadata.get("sha256", "").lower() != digest
                ):
                    raise MirrorSkip(f"R2 已存在不同内容的不可变对象 {key}，拒绝覆盖。")
                if key not in uploaded:
                    uploaded.append(key)
                return
            _retry(
                f"PUT {key}",
                lambda: r2.put_object(
                    key,
                    data,
                    content_type=content_type,
                    metadata=metadata,
                    storage_class="STANDARD",
                ),
                config=config,
                sleep=sleep,
                warnings=warnings,
            )
            head = _retry(
                f"HEAD {key}",
                lambda: r2.head_object(key),
                config=config,
                sleep=sleep,
                warnings=warnings,
            )
            if (
                head is None
                or head.size != len(data)
                or head.metadata.get("sha256", "").lower() != digest
            ):
                raise MirrorSkip(f"上传后核验 {key} 失败。")
            if key not in uploaded:
                uploaded.append(key)

        common = {"version": info.version, "versionCode": str(info.version_code), "kind": "android"}
        ensure(
            apk_key,
            artifact_bytes,
            content_type="application/vnd.android.package-archive",
            metadata={**common, "sha256": info.sha256},
            allow_overwrite=False,
        )
        ensure(
            version_manifest_key,
            manifest_bytes,
            content_type="application/json; charset=utf-8",
            metadata={**common, "sha256": manifest_sha},
            allow_overwrite=False,
        )
        ensure(
            latest_manifest_key,
            manifest_bytes,
            content_type="application/json; charset=utf-8",
            metadata={**common, "sha256": manifest_sha},
            allow_overwrite=True,
        )
        return PublishResult(
            published=True,
            status="published",
            warnings=[_redact(item, config.access_key_id, config.secret_access_key) for item in warnings],
            uploaded_keys=uploaded,
            reason="ok",
            usage_bytes=total_usage,
        )
    except MirrorSkip as exc:
        return skipped(str(exc))
    except Exception as exc:  # noqa: BLE001 - mirror failures never replace GitHub delivery
        return skipped(f"Android R2 发布异常：{type(exc).__name__}: {exc}")


def _write_output(path: str, published: bool) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"published={'true' if published else 'false'}\n")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--base-url", default=os.environ.get("LUMA_MIRROR_BASE_URL", ""))
    parser.add_argument("--github-output", default="")
    args = parser.parse_args(argv)
    secrets = (
        os.environ.get("LUMA_R2_ACCESS_KEY_ID", ""),
        os.environ.get("LUMA_R2_SECRET_ACCESS_KEY", ""),
    )
    try:
        config = R2Config.from_env(os.environ, public_base_url=args.base_url, prefix=ANDROID_PREFIX)
        result = publish_android_update(
            artifact_path=Path(args.artifact),
            manifest_path=Path(args.manifest),
            config=config,
        )
    except MirrorSkip as exc:
        message = _redact(str(exc), *secrets)
        result = PublishResult(published=False, status="skipped", warnings=[message], reason=message)
    for warning in result.warnings:
        print(f"Warning: {_redact(warning, *secrets)}", file=sys.stderr)
    if result.published:
        print("Android R2 mirror published: " + ", ".join(result.uploaded_keys))
    else:
        print("Android R2 mirror skipped: " + _redact(result.reason, *secrets))
    _write_output(args.github_output, result.published)
    return 0 if result.published else 1


if __name__ == "__main__":
    raise SystemExit(main())
