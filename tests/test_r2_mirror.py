"""Offline tests for Cloudflare R2 mirror publishing guards and updater fallback."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import DSS

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import publish_r2_mirror as r2  # noqa: E402
from link_downloader import update_manifest  # noqa: E402

BASE = "https://luma-releases.example.r2.dev"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _signed_manifest(
    key: ECC.EccKey,
    key_id: str,
    artifact: Path,
    *,
    version: str = "0.2.0",
    tag: str = "v0.2.0",
    channel: str = "stable",
    base: str = BASE,
    prefix: str = "releases",
    include_r2: bool = True,
):
    data = artifact.read_bytes()
    mirrors = [
        {
            "id": "github",
            "name": "GitHub",
            "url": f"https://github.com/example/luma/releases/download/{tag}/Luma-Setup.exe",
        }
    ]
    if include_r2:
        mirrors.append({
            "id": "r2",
            "name": "Cloudflare R2 镜像",
            "url": f"{base.rstrip('/')}/{prefix}/{tag}/Luma-Setup.exe",
        })
    manifest = {
        "schemaVersion": 2,
        "channel": channel,
        "keyId": key_id,
        "version": version,
        "versionCode": update_manifest.parse_version_code(version),
        "size": len(data),
        "sha256": _sha(data),
        "sourceSha": "a339069",
        "publishedAt": "2026-12-23T00:00:00Z",
        "releaseNotes": "测试 R2 镜像发布",
        "forceUpdate": False,
        "mirrors": mirrors,
    }
    signer = DSS.new(key, "fips-186-3", encoding="der")
    manifest["signature"] = base64.b64encode(
        signer.sign(SHA256.new(update_manifest.canonical_payload_bytes(manifest)))
    ).decode("ascii")
    return manifest


def _config(**overrides):
    values = dict(
        endpoint="https://account.example.r2.cloudflarestorage.com",
        bucket="luma-releases",
        access_key_id="test-access-key",
        secret_access_key="test-secret-key",
        public_base_url=BASE,
        prefix="releases",
        max_object_bytes=64 * 1024,
        max_total_bytes=512 * 1024,
        warn_total_bytes=400 * 1024,
        retain_versions=3,
        upload_attempts=3,
        retry_base_seconds=0.5,
        retry_max_seconds=4.0,
        timeout_seconds=10.0,
    )
    values.update(overrides)
    return r2.R2Config(**values)


class FakeTransport:
    """In-memory R2 transport: list/head/put only, no delete method at all."""

    def __init__(self, initial: dict[str, bytes] | None = None):
        self.objects: dict[str, tuple[bytes, dict[str, str], str]] = {}
        for key, data in (initial or {}).items():
            self.objects[key] = (data, {"sha256": _sha(data)}, "STANDARD")
        self.methods: list[tuple[str, str]] = []
        self.list_error: Exception | None = None
        self.list_override: list[r2.ObjectInfo] | None = None
        self.fail_all_puts: r2.R2TransportError | None = None
        self.put_failures: dict[str, list[r2.R2TransportError]] = {}
        self.head_failures: dict[str, list[r2.R2TransportError]] = {}
        self.head_override: dict[str, r2.ObjectHead | None] = {}
        self.put_storage_class: list[str] = []

    def list_objects(self, prefix: str) -> list[r2.ObjectInfo]:
        self.methods.append(("LIST", prefix))
        if self.list_error is not None:
            raise self.list_error
        if self.list_override is not None:
            return list(self.list_override)
        return [
            r2.ObjectInfo(key=key, size=len(data), storage_class=storage)
            for key, (data, _meta, storage) in sorted(self.objects.items())
            if key.startswith(prefix)
        ]

    def head_object(self, key: str) -> r2.ObjectHead | None:
        self.methods.append(("HEAD", key))
        queued = self.head_failures.get(key)
        if queued:
            exc = queued.pop(0)
            if exc is not None:
                raise exc
        if key in self.head_override:
            return self.head_override[key]
        if key not in self.objects:
            return None
        data, meta, storage = self.objects[key]
        return r2.ObjectHead(key=key, size=len(data), metadata=dict(meta), storage_class=storage)

    def put_object(self, key, data, *, content_type, metadata, storage_class="STANDARD"):
        self.methods.append(("PUT", key))
        self.put_storage_class.append(storage_class)
        if self.fail_all_puts is not None:
            raise self.fail_all_puts
        queued = self.put_failures.get(key)
        if queued:
            exc = queued.pop(0)
            if exc is not None:
                raise exc
        if storage_class != "STANDARD":
            raise AssertionError("only STANDARD storage allowed")
        self.objects[key] = (data, {str(k).lower(): str(v) for k, v in metadata.items()}, storage_class)


class R2MirrorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="luma-r2-test-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.key = ECC.generate(curve="P-256")
        self.trusted = {"test-key": self.key.public_key().export_key(format="PEM")}
        self.artifact = self.base / "Luma-Setup.exe"
        self.artifact.write_bytes(b"verified-installer-payload-" * 20)
        self.manifest_path = self.base / "stable.r2.json"
        self.manifest = _signed_manifest(self.key, "test-key", self.artifact)
        self.manifest_path.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    def publish(self, transport, *, config=None, artifact=None, manifest_path=None, tag="v0.2.0", channel="stable", trusted=None, sleep=None):
        return r2.publish_mirror(
            artifact_path=artifact or self.artifact,
            manifest_path=manifest_path or self.manifest_path,
            tag=tag,
            channel=channel,
            config=config or _config(),
            trusted_keys=trusted if trusted is not None else self.trusted,
            transport=transport,
            sleep=sleep or (lambda _delay: None),
        )

    def test_publish_success_only_uploads_signed_manifest_and_verified_installer(self):
        transport = FakeTransport()
        result = self.publish(transport)
        self.assertTrue(result.published)
        self.assertEqual(result.status, "published")
        self.assertEqual(
            result.uploaded_keys,
            [
                "releases/v0.2.0/Luma-Setup.exe",
                "releases/v0.2.0/stable.json",
                "releases/stable.json",
            ],
        )
        self.assertEqual(set(transport.objects), set(result.uploaded_keys))
        self.assertEqual(transport.objects["releases/v0.2.0/Luma-Setup.exe"][0], self.artifact.read_bytes())
        self.assertEqual(transport.objects["releases/stable.json"][0], self.manifest_path.read_bytes())
        self.assertEqual(transport.put_storage_class, ["STANDARD", "STANDARD", "STANDARD"])
        self.assertTrue(all(method in {"LIST", "HEAD", "PUT"} for method, _key in transport.methods))
        self.assertFalse(hasattr(transport, "delete_object"))
        self.assertEqual(result.retained_versions, ["v0.2.0"])
        self.assertEqual(result.stale_versions, [])
        uploaded_manifest = json.loads(transport.objects["releases/stable.json"][0].decode("utf-8"))
        urls = [item["url"] for item in uploaded_manifest["mirrors"]]
        self.assertIn(f"{BASE}/releases/v0.2.0/Luma-Setup.exe", urls)
        self.assertTrue(any("github.com" in url for url in urls))

    def test_missing_credentials_skip_with_warning_and_cli_exits_zero(self):
        with self.assertRaises(r2.MirrorSkip):
            r2.R2Config.from_env({"LUMA_MIRROR_BASE_URL": BASE}, public_base_url=BASE)
        output = self.base / "github-output.txt"
        with mock.patch.dict(os.environ, {"LUMA_MIRROR_BASE_URL": BASE}, clear=True):
            code = r2.main([
                "--artifact", str(self.artifact),
                "--manifest", str(self.manifest_path),
                "--tag", "v0.2.0",
                "--channel", "stable",
                "--base-url", BASE,
                "--github-output", str(output),
            ])
        self.assertEqual(code, 0)
        self.assertIn("published=false", output.read_text(encoding="utf-8"))

    def test_signature_failure_aborts_before_any_network_call(self):
        transport = FakeTransport()
        tampered = dict(self.manifest, releaseNotes="tampered")
        self.manifest_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        result = self.publish(transport)
        self.assertFalse(result.published)
        self.assertEqual(result.status, "skipped")
        self.assertIn("验签失败", " ".join(result.warnings))
        self.assertEqual(transport.methods, [])
        self.assertEqual(transport.objects, {})

    def test_wrong_trusted_key_aborts_without_network(self):
        transport = FakeTransport()
        other = ECC.generate(curve="P-256")
        trusted = {"test-key": other.public_key().export_key(format="PEM")}
        result = self.publish(transport, trusted=trusted)
        self.assertFalse(result.published)
        self.assertIn("验签失败", " ".join(result.warnings))
        self.assertEqual(transport.methods, [])

    def test_corrupted_artifact_is_rejected_before_network(self):
        transport = FakeTransport()
        self.artifact.write_bytes(b"X" * self.artifact.stat().st_size)
        result = self.publish(transport)
        self.assertFalse(result.published)
        self.assertIn("校验失败", " ".join(result.warnings))
        self.assertEqual(transport.methods, [])

    def test_manifest_without_current_r2_mirror_is_skipped(self):
        transport = FakeTransport()
        manifest = _signed_manifest(self.key, "test-key", self.artifact, include_r2=False)
        self.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        result = self.publish(transport)
        self.assertFalse(result.published)
        self.assertIn("未包含当前 R2 镜像地址", " ".join(result.warnings))
        self.assertEqual(transport.methods, [])

    def test_usage_unverifiable_or_anomalous_skips_without_put(self):
        cases = []
        t1 = FakeTransport()
        t1.list_error = r2.R2TransportError("offline", transient=True)
        cases.append(("list-error", t1, "无法核实"))
        t2 = FakeTransport()
        t2.list_override = [r2.ObjectInfo(key="other/v0.1.0/Luma-Setup.exe", size=1)]
        cases.append(("outside-prefix", t2, "专用前缀之外"))
        t3 = FakeTransport()
        t3.list_override = [r2.ObjectInfo(key="releases/v0.1.0/Luma-Setup.exe", size=1, storage_class="INFREQUENT_ACCESS")]
        cases.append(("non-standard", t3, "非标准存储"))
        t4 = FakeTransport()
        t4.list_override = [r2.ObjectInfo(key="releases/v0.1.0/Luma-Setup.exe", size=-1)]
        cases.append(("negative-size", t4, "无效对象大小"))
        for label, transport, expected in cases:
            with self.subTest(label=label):
                result = self.publish(transport)
                self.assertFalse(result.published)
                self.assertIn(expected, " ".join(result.warnings))
                self.assertFalse(any(method == "PUT" for method, _key in transport.methods))

    def test_per_object_and_total_limits_stop_upload(self):
        transport = FakeTransport()
        result = self.publish(transport, config=_config(max_object_bytes=10))
        self.assertFalse(result.published)
        self.assertIn("单对象上限", " ".join(result.warnings))
        self.assertEqual(transport.methods, [])

        transport = FakeTransport({
            "releases/v0.1.0/Luma-Setup.exe": b"A" * 4000,
        })
        result = self.publish(
            transport,
            config=_config(max_object_bytes=64 * 1024, max_total_bytes=4096, warn_total_bytes=3000),
        )
        self.assertFalse(result.published)
        self.assertIn("超过总上限", " ".join(result.warnings))
        self.assertFalse(any(method == "PUT" for method, _key in transport.methods))

        transport = FakeTransport({
            "releases/v0.1.0/Luma-Setup.exe": b"A" * 5000,
        })
        result = self.publish(
            transport,
            config=_config(max_object_bytes=64 * 1024, max_total_bytes=4096, warn_total_bytes=3000),
        )
        self.assertFalse(result.published)
        self.assertIn("当前用量", " ".join(result.warnings))
        self.assertFalse(any(method == "PUT" for method, _key in transport.methods))

    def test_warning_threshold_warns_but_still_uploads_under_limit(self):
        transport = FakeTransport({
            "releases/v0.1.0/Luma-Setup.exe": b"A" * 2500,
        })
        result = self.publish(
            transport,
            config=_config(max_object_bytes=64 * 1024, max_total_bytes=64 * 1024, warn_total_bytes=2000),
        )
        self.assertTrue(result.published)
        self.assertIn("用量预警", " ".join(result.warnings))

    def _version_artifact(self, version: str, payload: bytes):
        folder = self.base / f"v{version}"
        folder.mkdir(exist_ok=True)
        artifact = folder / "Luma-Setup.exe"
        artifact.write_bytes(payload)
        manifest = _signed_manifest(self.key, "test-key", artifact, version=version, tag=f"v{version}")
        manifest_path = self.base / f"stable-{version}.json"
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        manifest_path.write_bytes(manifest_bytes)
        return artifact, manifest_path, manifest_bytes

    def _existing_versions(self, versions: dict[str, bytes]) -> dict[str, bytes]:
        initial = {}
        for version, payload in versions.items():
            initial[f"releases/v{version}/Luma-Setup.exe"] = payload
            initial[f"releases/v{version}/stable.json"] = b"{}"
        return initial

    def test_new_version_skipped_when_three_successful_versions_exist(self):
        transport = FakeTransport(self._existing_versions({"0.1.0": b"a", "0.2.0": b"b", "0.3.0": b"c"}))
        artifact, manifest_path, _mb = self._version_artifact("0.4.0", b"new-installer-v0.4.0")
        result = self.publish(transport, artifact=artifact, manifest_path=manifest_path, tag="v0.4.0")
        self.assertFalse(result.published)
        self.assertEqual(result.status, "skipped")
        joined = " ".join(result.warnings)
        self.assertIn("已有 3 个成功版本", joined)
        self.assertIn("在写入前跳过新增版本 v0.4.0", joined)
        self.assertIn("人工清理", joined)
        self.assertEqual(result.retained_versions, ["v0.3.0", "v0.2.0", "v0.1.0"])
        self.assertEqual(result.stale_versions, [])
        self.assertFalse(any(method == "PUT" for method, _key in transport.methods))
        self.assertFalse(any(method == "DELETE" for method, _key in transport.methods))
        self.assertNotIn("releases/v0.4.0/Luma-Setup.exe", transport.objects)

    def test_new_version_skipped_when_more_than_three_accumulated(self):
        transport = FakeTransport(self._existing_versions({
            "0.1.0": b"a", "0.2.0": b"b", "0.3.0": b"c", "0.4.0": b"d",
        }))
        artifact, manifest_path, _mb = self._version_artifact("0.5.0", b"new-installer-v0.5.0")
        result = self.publish(transport, artifact=artifact, manifest_path=manifest_path, tag="v0.5.0")
        self.assertFalse(result.published)
        joined = " ".join(result.warnings)
        self.assertIn("已有 4 个成功版本", joined)
        self.assertIn("在写入前跳过新增版本 v0.5.0", joined)
        self.assertIn("旧版本：v0.1.0", joined)
        self.assertEqual(result.stale_versions, ["v0.1.0"])
        self.assertFalse(any(method == "PUT" for method, _key in transport.methods))
        for tag in ("v0.1.0", "v0.2.0", "v0.3.0", "v0.4.0"):
            self.assertIn(f"releases/{tag}/Luma-Setup.exe", transport.objects)
        self.assertFalse(any(method == "DELETE" for method, _key in transport.methods))

    def test_third_successful_version_still_uploads_and_no_delete(self):
        transport = FakeTransport(self._existing_versions({"0.1.0": b"a", "0.2.0": b"b"}))
        artifact, manifest_path, _mb = self._version_artifact("0.3.0", b"new-installer-v0.3.0")
        result = self.publish(transport, artifact=artifact, manifest_path=manifest_path, tag="v0.3.0")
        self.assertTrue(result.published)
        self.assertEqual(result.retained_versions, ["v0.3.0", "v0.2.0", "v0.1.0"])
        self.assertEqual(result.stale_versions, [])
        self.assertEqual(transport.methods.count(("PUT", "releases/v0.3.0/Luma-Setup.exe")), 1)
        self.assertFalse(any(method == "DELETE" for method, _key in transport.methods))

    def test_existing_version_retry_is_not_counted_as_fourth(self):
        payload = b"retry-installer-v0.3.0"
        artifact, manifest_path, manifest_bytes = self._version_artifact("0.3.0", payload)
        initial = self._existing_versions({"0.1.0": b"a", "0.2.0": b"b"})
        initial["releases/v0.3.0/Luma-Setup.exe"] = payload
        initial["releases/v0.3.0/stable.json"] = manifest_bytes
        transport = FakeTransport(initial)
        result = self.publish(transport, artifact=artifact, manifest_path=manifest_path, tag="v0.3.0")
        self.assertTrue(result.published)
        self.assertEqual(result.retained_versions, ["v0.3.0", "v0.2.0", "v0.1.0"])
        self.assertEqual(result.stale_versions, [])
        self.assertNotIn("已有 3 个成功版本", " ".join(result.warnings))
        put_keys = [key for method, key in transport.methods if method == "PUT"]
        self.assertEqual(put_keys, ["releases/stable.json"])
        self.assertEqual(
            result.uploaded_keys,
            ["releases/v0.3.0/Luma-Setup.exe", "releases/v0.3.0/stable.json", "releases/stable.json"],
        )

    def test_existing_version_retry_allowed_when_bucket_already_over_limit(self):
        payload = b"retry-installer-v0.4.0"
        artifact, manifest_path, manifest_bytes = self._version_artifact("0.4.0", payload)
        initial = self._existing_versions({"0.1.0": b"a", "0.2.0": b"b", "0.3.0": b"c"})
        initial["releases/v0.4.0/Luma-Setup.exe"] = payload
        initial["releases/v0.4.0/stable.json"] = manifest_bytes
        transport = FakeTransport(initial)
        result = self.publish(transport, artifact=artifact, manifest_path=manifest_path, tag="v0.4.0")
        self.assertTrue(result.published)
        self.assertEqual(result.retained_versions, ["v0.4.0", "v0.3.0", "v0.2.0"])
        self.assertEqual(result.stale_versions, ["v0.1.0"])
        self.assertIn("不执行实际删除", " ".join(result.warnings))
        self.assertNotIn("在写入前跳过新增版本", " ".join(result.warnings))
        self.assertFalse(any(method == "DELETE" for method, _key in transport.methods))

    def test_smoke_objects_excluded_from_retention_and_usage(self):
        initial = self._existing_versions({"0.1.0": b"a", "0.2.0": b"b"})
        initial["smoke/run-1-1/Luma-Setup.exe"] = b"s" * 500
        initial["smoke/run-1-1/stable.json"] = b"{}"
        transport = FakeTransport(initial)
        transport.list_override = [
            r2.ObjectInfo(key=key, size=len(data), storage_class="STANDARD")
            for key, (data, _meta, _storage) in sorted(transport.objects.items())
        ]
        artifact, manifest_path, _mb = self._version_artifact("0.3.0", b"new-installer-v0.3.0")
        result = self.publish(
            transport,
            artifact=artifact,
            manifest_path=manifest_path,
            tag="v0.3.0",
            config=_config(max_total_bytes=1024 * 1024),
        )
        self.assertTrue(result.published)
        self.assertEqual(result.retained_versions, ["v0.3.0", "v0.2.0", "v0.1.0"])
        self.assertEqual(result.stale_versions, [])
        self.assertEqual(r2._successful_versions(transport.list_override, "releases"), {"v0.1.0", "v0.2.0"})
        self.assertNotIn("smoke/run-1-1/Luma-Setup.exe", result.uploaded_keys)
        self.assertIn("smoke/run-1-1/Luma-Setup.exe", transport.objects)

    def test_upload_retry_is_bounded_with_backoff(self):
        installer_key = "releases/v0.2.0/Luma-Setup.exe"
        transport = FakeTransport()
        transport.put_failures[installer_key] = [
            r2.R2TransportError("timeout", transient=True),
            r2.R2TransportError("HTTP 503", status=503, transient=True),
        ]
        sleeps = []
        result = self.publish(transport, sleep=sleeps.append)
        self.assertTrue(result.published)
        self.assertEqual(sleeps, [0.5, 1.0])
        self.assertEqual(transport.methods.count(("PUT", installer_key)), 3)
        self.assertIn("第 1 次失败", " ".join(result.warnings))
        self.assertIn("第 2 次失败", " ".join(result.warnings))

    def test_upload_failure_after_bounded_retries_skips_without_publishing_manifest(self):
        installer_key = "releases/v0.2.0/Luma-Setup.exe"
        transport = FakeTransport()
        transport.fail_all_puts = r2.R2TransportError("timeout", transient=True)
        sleeps = []
        result = self.publish(transport, sleep=sleeps.append)
        self.assertFalse(result.published)
        self.assertEqual(sleeps, [0.5, 1.0])
        self.assertEqual(transport.methods.count(("PUT", installer_key)), 3)
        self.assertEqual([method for method, _key in transport.methods if method == "PUT"], ["PUT"] * 3)
        self.assertNotIn("releases/stable.json", transport.objects)
        self.assertIn("上传", " ".join(result.warnings))

    def test_non_retryable_upload_error_is_not_retried(self):
        transport = FakeTransport()
        transport.fail_all_puts = r2.R2TransportError("HTTP 403", status=403, transient=False)
        sleeps = []
        result = self.publish(transport, sleep=sleeps.append)
        self.assertFalse(result.published)
        self.assertEqual(sleeps, [])
        self.assertEqual(len([m for m in transport.methods if m[0] == "PUT"]), 1)

    def test_upload_post_verification_failure_skips(self):
        installer_key = "releases/v0.2.0/Luma-Setup.exe"
        transport = FakeTransport()
        transport.head_override[installer_key] = r2.ObjectHead(
            key=installer_key,
            size=1,
            metadata={"sha256": "0" * 64},
            storage_class="STANDARD",
        )
        result = self.publish(transport)
        self.assertFalse(result.published)
        self.assertIn("上传后核验", " ".join(result.warnings))
        self.assertNotIn("releases/v0.2.0/stable.json", transport.objects)
        self.assertNotIn("releases/stable.json", transport.objects)

    def test_invalid_config_or_prefix_is_rejected_before_network(self):
        for overrides, expected in (
            ({"prefix": "../other"}, "专用前缀无效"),
            ({"prefix": "smoke"}, "保留给烟雾测试"),
            ({"endpoint": "http://account.example.r2.cloudflarestorage.com"}, "HTTPS"),
            ({"endpoint": "https://evil.example"}, "R2 S3 端点"),
            ({"endpoint": "https://account.r2.cloudflarestorage.com.evil.example"}, "R2 S3 端点"),
            ({"endpoint": "https://account.r2.cloudflarestorage.com/path"}, "R2 S3 端点"),
            ({"bucket": "other-bucket"}, "仅授权镜像到 luma-releases"),
            ({"public_base_url": "http://luma-releases.example.r2.dev"}, "HTTPS"),
            ({"public_base_url": "https://example.com"}, "r2.dev"),
            ({"public_base_url": "https://luma-releases.example.r2.dev/path"}, "r2.dev"),
            ({"retain_versions": 4}, "保留版本数"),
            ({"upload_attempts": 0}, "重试次数"),
            ({"warn_total_bytes": 0}, "预警阈值"),
        ):
            with self.subTest(overrides=overrides):
                transport = FakeTransport()
                result = self.publish(transport, config=_config(**overrides))
                self.assertFalse(result.published)
                self.assertIn(expected, " ".join(result.warnings))
                self.assertEqual(transport.methods, [])

    def test_config_repr_and_warnings_do_not_leak_credentials(self):
        config = _config(secret_access_key="test-secret-key", access_key_id="test-access-key")
        rendered = repr(config)
        self.assertNotIn("test-secret-key", rendered)
        self.assertNotIn("test-access-key", rendered)

        transport = FakeTransport()
        transport.list_error = r2.R2TransportError(
            "upstream echoed test-secret-key and test-access-key", transient=True
        )
        result = self.publish(transport)
        self.assertFalse(result.published)
        joined = " ".join(result.warnings) + " " + result.reason
        self.assertNotIn("test-secret-key", joined)
        self.assertNotIn("test-access-key", joined)

    def test_http_transport_refuses_redirects_and_proxies(self):
        handler = r2._NoRedirectHandler()
        self.assertIsNone(
            handler.redirect_request(
                object(), None, 302, "Found", {}, "https://evil.example/steal"
            )
        )
        opener = r2._build_direct_opener()
        self.assertTrue(any(isinstance(item, r2._NoRedirectHandler) for item in opener.handlers))
        self.assertFalse(any(type(item).__name__ == "ProxyHandler" for item in opener.handlers))

    def test_preflight_is_read_only_and_reports_usage(self):
        initial = {
            "releases/legacy.bin": b"A" * 100,
            "releases/v0.1.0/Luma-Setup.exe": b"old",
            "releases/v0.1.0/stable.json": b"{}",
        }
        transport = FakeTransport(initial)
        result = r2.preflight_mirror(
            _config(max_total_bytes=1024, warn_total_bytes=50),
            transport=transport,
        )
        self.assertFalse(result.published)
        self.assertEqual(result.status, "preflight")
        self.assertEqual(result.usage_bytes, 105)
        self.assertEqual(result.retained_versions, ["v0.1.0"])
        self.assertTrue(all(method == "LIST" for method, _key in transport.methods))
        self.assertIn("用量预警", " ".join(result.warnings))

        bad = FakeTransport()
        bad.list_error = r2.R2TransportError("offline", transient=True)
        skipped = r2.preflight_mirror(_config(), transport=bad)
        self.assertEqual(skipped.status, "skipped")
        self.assertIn("无法核实", " ".join(skipped.warnings))

    def test_cli_preflight_without_credentials_skips_and_writes_false(self):
        output = self.base / "preflight-output.txt"
        env = {
            "LUMA_MIRROR_BASE_URL": BASE,
            "LUMA_R2_ENDPOINT": "https://account.example.r2.cloudflarestorage.com",
            "LUMA_R2_ACCESS_KEY_ID": "synthetic-access-id",
            "LUMA_R2_SECRET_ACCESS_KEY": "synthetic-secret-key",
        }
        import contextlib
        import io
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = r2.main(["--preflight", "--base-url", BASE, "--github-output", str(output)])
        self.assertEqual(code, 0)
        self.assertIn("published=false", output.read_text(encoding="utf-8"))
        combined = out.getvalue() + err.getvalue()
        self.assertNotIn("synthetic-access-id", combined)
        self.assertNotIn("synthetic-secret-key", combined)

    def test_sigv4_signing_and_transport_are_offline_and_do_not_leak_secret(self):
        headers = r2.sign_sigv4_request(
            method="PUT",
            canonical_uri="/luma-releases/releases/v0.2.0/Luma-Setup.exe",
            canonical_query="",
            headers={"host": "account.example.r2.cloudflarestorage.com", "x-amz-storage-class": "STANDARD"},
            payload_hash=_sha(b"abc"),
            access_key_id="test-access-key",
            secret_access_key="test-secret-key",
            amz_date="20261223T000000Z",
        )
        self.assertIn("AWS4-HMAC-SHA256", headers["authorization"])
        self.assertIn("x-amz-storage-class", headers["authorization"])
        self.assertEqual(len(headers["authorization"].split("Signature=")[1]), 64)
        self.assertNotIn("test-secret-key", json.dumps(headers))
        self.assertEqual(
            headers["authorization"],
            r2.sign_sigv4_request(
                method="PUT",
                canonical_uri="/luma-releases/releases/v0.2.0/Luma-Setup.exe",
                canonical_query="",
                headers={"host": "account.example.r2.cloudflarestorage.com", "x-amz-storage-class": "STANDARD"},
                payload_hash=_sha(b"abc"),
                access_key_id="test-access-key",
                secret_access_key="test-secret-key",
                amz_date="20261223T000000Z",
            )["authorization"],
        )

        class FakeHttpResponse:
            def __init__(self, status=200, headers=None, body=b""):
                self.status = status
                self.code = status
                self.headers = headers or {}
                self._body = body

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        calls = []

        def fake_http(req, timeout=60):
            headers_lower = {k.lower(): v for k, v in req.header_items()}
            calls.append((req.get_method(), req.full_url, headers_lower))
            if req.get_method() == "PUT":
                return FakeHttpResponse(status=200, headers={})
            if req.get_method() == "HEAD":
                return FakeHttpResponse(
                    status=200,
                    headers={
                        "Content-Length": "3",
                        "x-amz-meta-sha256": _sha(b"abc"),
                        "x-amz-storage-class": "STANDARD",
                    },
                )
            return FakeHttpResponse(
                status=200,
                body=(
                    b"<ListBucketResult xmlns=\"http://s3.amazonaws.com/doc/2006-03-01/\">"
                    b"<IsTruncated>false</IsTruncated>"
                    b"<Contents><Key>releases/v0.2.0/Luma-Setup.exe</Key><Size>3</Size>"
                    b"<StorageClass>STANDARD</StorageClass></Contents></ListBucketResult>"
                ),
            )

        transport = r2.SigV4Transport(_config(), http=fake_http)
        transport.put_object(
            "releases/v0.2.0/Luma-Setup.exe",
            b"abc",
            content_type="application/octet-stream",
            metadata={"sha256": _sha(b"abc")},
            storage_class="STANDARD",
        )
        head = transport.head_object("releases/v0.2.0/Luma-Setup.exe")
        self.assertEqual(head.size, 3)
        self.assertEqual(head.metadata["sha256"], _sha(b"abc"))
        objects = transport.list_objects("releases/")
        self.assertEqual([(obj.key, obj.size) for obj in objects], [("releases/v0.2.0/Luma-Setup.exe", 3)])
        self.assertEqual(calls[0][0], "PUT")
        self.assertEqual(calls[0][2]["x-amz-storage-class"], "STANDARD")
        self.assertNotIn("test-secret-key", json.dumps(calls))
        self.assertFalse(hasattr(transport, "delete_object"))

    def test_release_workflow_wires_r2_guards_and_github_fallback(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("publish_r2_mirror.py", workflow)
        self.assertIn("continue-on-error: true", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("LUMA_R2_ACCESS_KEY_ID: ${{ secrets.LUMA_R2_ACCESS_KEY_ID }}", workflow)
        self.assertIn("LUMA_R2_SECRET_ACCESS_KEY: ${{ secrets.LUMA_R2_SECRET_ACCESS_KEY }}", workflow)
        self.assertIn("LUMA_R2_TIMEOUT_SECONDS: ${{ vars.LUMA_R2_TIMEOUT_SECONDS }}", workflow)
        self.assertIn("published=false", workflow)
        self.assertIn("Using signed manifest with verified R2 mirror URL", workflow)
        self.assertIn("publishing signed manifest without R2 URL", workflow)
        self.assertIn("build\\release\\$env:CHANNEL.r2.json", workflow)
        self.assertIn("build\\release\\$env:CHANNEL.json", workflow)
        r2_marker = "Publish verified mirror to Cloudflare R2"
        gh_marker = "Publish GitHub Release"
        self.assertLess(workflow.index(r2_marker), workflow.index(gh_marker))
        self.assertNotIn("aws s3 rm", workflow.lower())

        manifest_section = workflow[workflow.index("Sign update manifest") : workflow.index(r2_marker)]
        r2_section = workflow[workflow.index(r2_marker) : workflow.index(gh_marker)]
        gh_section = workflow[workflow.index(gh_marker) :]
        self.assertNotIn("LUMA_R2_ACCESS_KEY_ID", manifest_section)
        self.assertNotIn("LUMA_R2_SECRET_ACCESS_KEY", manifest_section)
        self.assertNotIn("LUMA_UPDATE_SIGNING_KEY_PEM", r2_section)
        self.assertNotIn("LUMA_R2_ACCESS_KEY_ID", gh_section)
        self.assertNotIn("LUMA_R2_SECRET_ACCESS_KEY", gh_section)
        self.assertNotIn("LUMA_UPDATE_SIGNING_KEY_PEM", gh_section)
        for line in workflow.splitlines():
            lowered = line.lower()
            if "write-output" in lowered or "write-host" in lowered or lowered.strip().startswith("echo "):
                self.assertNotIn("LUMA_R2_SECRET_ACCESS_KEY", line)
                self.assertNotIn("LUMA_R2_ACCESS_KEY_ID", line)

    def test_preflight_workflow_is_manual_read_only_main_only_and_isolated(self):
        path = ROOT / ".github" / "workflows" / "r2-preflight.yml"
        self.assertTrue(path.is_file())
        workflow = path.read_text(encoding="utf-8")
        self.assertIn("on:\n  workflow_dispatch:", workflow)
        for forbidden in (
            "push:",
            "pull_request:",
            "schedule:",
            "contents: write",
            "GH_TOKEN",
            "github.token",
            "LUMA_UPDATE_SIGNING_KEY_PEM",
            "continue-on-error",
            "gh release",
            "git push",
            "upload-artifact",
            "put_object",
            "aws s3",
            "setup.ps1",
            "build_portable",
        ):
            self.assertNotIn(forbidden, workflow, msg=forbidden)
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("github.ref_type == 'branch'", workflow)
        self.assertIn("scripts/publish_r2_mirror.py --preflight", workflow)
        self.assertIn("pycryptodomex==3.24.2", workflow)
        self.assertIn("Missing required R2 preflight configuration", workflow)
        self.assertIn("R2 preflight completed \\(read-only\\)", workflow)
        self.assertGreaterEqual(workflow.count("exit 1"), 3)

        marker = "R2 read-only preflight (ListObjectsV2 only)"
        self.assertEqual(workflow.count(marker), 1)
        before, after = workflow.split(marker, 1)
        self.assertNotIn("secrets.", before)
        for secret in ("LUMA_R2_ACCESS_KEY_ID", "LUMA_R2_SECRET_ACCESS_KEY"):
            self.assertNotIn(secret, before)
            self.assertEqual(after.count(f"secrets.{secret}"), 1)
        for line in workflow.splitlines():
            if "Write-Output" in line:
                self.assertNotIn("$env:LUMA_R2_SECRET_ACCESS_KEY", line)
                self.assertNotIn("$env:LUMA_R2_ACCESS_KEY_ID", line)


if __name__ == "__main__":
    unittest.main()
