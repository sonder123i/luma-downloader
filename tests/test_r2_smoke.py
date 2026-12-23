"""Offline tests for the one-shot 64 KiB R2 smoke workflow and helper script."""

from __future__ import annotations

import hashlib
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import publish_r2_mirror as r2  # noqa: E402
import r2_smoke_test as smoke  # noqa: E402


class FakeUploadTransport:
    def __init__(self, initial: dict[str, bytes] | None = None):
        self.objects: dict[str, tuple[bytes, dict[str, str], str]] = {}
        for key, data in (initial or {}).items():
            self.objects[key] = (data, {"sha256": hashlib.sha256(data).hexdigest()}, "STANDARD")
        self.methods: list[tuple[str, str]] = []
        self.put_storage: list[str] = []

    def head_object(self, key: str):
        self.methods.append(("HEAD", key))
        if key not in self.objects:
            return None
        data, metadata, storage = self.objects[key]
        return r2.ObjectHead(key=key, size=len(data), metadata=dict(metadata), storage_class=storage)

    def put_object(self, key, data, *, content_type, metadata, storage_class="STANDARD"):
        self.methods.append(("PUT", key))
        self.put_storage.append(storage_class)
        if key in self.objects:
            raise AssertionError("smoke upload must not overwrite")
        self.objects[key] = (data, {str(k).lower(): str(v) for k, v in metadata.items()}, storage_class)


class FakePublicResponse:
    def __init__(self, status: int, headers: dict[str, str], body: bytes):
        self.status = status
        self.code = status
        self.headers = {str(k).lower(): str(v) for k, v in headers.items()}
        self._body = body
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        end = len(self._body) if size is None or size < 0 else min(len(self._body), self._pos + size)
        chunk = self._body[self._pos:end]
        self._pos = end
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def close(self) -> None:
        return None


class FakePublicOpener:
    def __init__(self, payload: bytes, *, mode: str = "ok"):
        self.payload = payload
        self.mode = mode
        self.requests: list[dict[str, object]] = []

    def __call__(self, req, timeout: int = 30):
        headers = {str(k).lower(): str(v) for k, v in req.header_items()}
        self.requests.append({"method": req.get_method(), "url": req.full_url, "headers": headers})
        range_header = headers.get("range")
        if range_header is None:
            if self.mode == "bad_full":
                return FakePublicResponse(200, {}, b"X" * len(self.payload))
            return FakePublicResponse(
                200,
                {"Content-Length": str(len(self.payload)), "ETag": '"smoke-v1"'},
                self.payload,
            )
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", range_header)
        if not match:
            raise AssertionError(f"unexpected Range header: {range_header}")
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else len(self.payload) - 1
        if self.mode == "range_200":
            return FakePublicResponse(200, {}, self.payload)
        body = self.payload[start:end + 1]
        content_range = f"bytes {start}-{end}/{len(self.payload)}"
        if self.mode == "bad_content_range":
            content_range = f"bytes {start + 1}-{end}/{len(self.payload)}"
        return FakePublicResponse(
            206,
            {
                "Content-Range": content_range,
                "Content-Length": str(len(body)),
                "ETag": '"smoke-v1"',
            },
            body,
        )


def _config():
    return r2.R2Config(
        endpoint="https://account.example.r2.cloudflarestorage.com",
        bucket="luma-releases",
        access_key_id="test-access-key",
        secret_access_key="test-secret-key",
        public_base_url="https://luma-releases.example.r2.dev",
        prefix="smoke",
        max_object_bytes=64 * 1024,
        max_total_bytes=1024 * 1024,
        warn_total_bytes=800 * 1024,
        retain_versions=3,
        upload_attempts=1,
        retry_base_seconds=0.0,
        retry_max_seconds=0.0,
        timeout_seconds=10.0,
    )


class R2SmokeTest(unittest.TestCase):
    def test_payload_is_deterministic_64k_non_sensitive(self):
        first = smoke.build_smoke_payload()
        second = smoke.build_smoke_payload()
        self.assertEqual(len(first), 65536)
        self.assertEqual(first, second)
        self.assertEqual(hashlib.sha256(first).hexdigest(), hashlib.sha256(second).hexdigest())
        self.assertNotIn(b"token", first.lower())
        self.assertNotIn(b"secret", first.lower())

    def test_smoke_key_is_unique_and_strictly_under_smoke_prefix(self):
        key1 = smoke.smoke_key("51287942103", "1")
        key2 = smoke.smoke_key("51287942103", "2")
        self.assertEqual(key1, "smoke/run-51287942103-1/luma-r2-smoke-65536.bin")
        self.assertNotEqual(key1, key2)
        self.assertTrue(key1.startswith("smoke/"))
        for bad in ("../x", "1/2", "abc", "", "1 2"):
            with self.subTest(bad=bad), self.assertRaises(smoke.SmokeError):
                smoke.smoke_key(bad, "1")

    def test_upload_creates_one_object_without_overwrite_or_delete(self):
        transport = FakeUploadTransport()
        config = _config()
        result = smoke.upload_smoke(transport, config, "123", "1")
        key = "smoke/run-123-1/luma-r2-smoke-65536.bin"
        self.assertEqual(result["key"], key)
        self.assertEqual(result["size"], 65536)
        self.assertEqual(result["sha256"], hashlib.sha256(smoke.build_smoke_payload()).hexdigest())
        self.assertEqual(result["url"], f"{config.public_base_url}/{key}")
        self.assertEqual(transport.methods, [("HEAD", key), ("PUT", key), ("HEAD", key)])
        self.assertEqual(transport.put_storage, ["STANDARD"])
        data, metadata, storage = transport.objects[key]
        self.assertEqual(len(data), 65536)
        self.assertEqual(metadata["sha256"], result["sha256"])
        self.assertEqual(storage, "STANDARD")
        self.assertFalse(hasattr(transport, "delete_object"))

    def test_upload_refuses_existing_object_without_put_or_delete(self):
        key = "smoke/run-123-1/luma-r2-smoke-65536.bin"
        transport = FakeUploadTransport({key: b"existing"})
        with self.assertRaises(smoke.SmokeError) as ctx:
            smoke.upload_smoke(transport, _config(), "123", "1")
        self.assertIn("refusing to overwrite", str(ctx.exception))
        self.assertEqual(transport.methods, [("HEAD", key)])
        self.assertEqual(transport.objects[key][0], b"existing")

    def test_verify_public_full_range_and_segmented_without_credentials(self):
        payload = smoke.build_smoke_payload()
        opener = FakePublicOpener(payload)
        result = smoke.verify_smoke(opener, "https://luma-releases.example.r2.dev", "123", "1")
        self.assertEqual(result["size"], 65536)
        self.assertEqual(result["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(result["full_status"], 200)
        self.assertEqual(result["range_status"], 206)
        self.assertEqual(result["content_range"], "bytes 1000-4095/65536")
        self.assertEqual(result["segmented_sha256"], result["sha256"])
        self.assertEqual(result["request_count"], 4)
        self.assertEqual(len(opener.requests), 4)
        self.assertEqual(
            [item["headers"].get("range") for item in opener.requests],
            [None, "bytes=1000-4095", "bytes=0-32767", "bytes=32768-65535"],
        )
        for item in opener.requests:
            self.assertEqual(item["method"], "GET")
            self.assertTrue(str(item["url"]).startswith("https://luma-releases.example.r2.dev/smoke/"))
            self.assertNotIn("authorization", item["headers"])
            self.assertNotIn("cookie", item["headers"])

    def test_verify_rejects_bad_content_range_or_payload_without_retry(self):
        payload = smoke.build_smoke_payload()
        for mode, expected_calls in (("bad_full", 1), ("bad_content_range", 2), ("range_200", 2)):
            with self.subTest(mode=mode):
                opener = FakePublicOpener(payload, mode=mode)
                with self.assertRaises(smoke.SmokeError):
                    smoke.verify_smoke(opener, "https://luma-releases.example.r2.dev", "123", "1")
                self.assertEqual(len(opener.requests), expected_calls)

    def test_public_base_validation_and_url(self):
        self.assertEqual(
            smoke.public_url("https://luma-releases.example.r2.dev/", "smoke/run-1-1/a.bin"),
            "https://luma-releases.example.r2.dev/smoke/run-1-1/a.bin",
        )
        for bad in (
            "http://luma-releases.example.r2.dev",
            "https://example.com",
            "https://r2.dev",
            "https://luma-releases.example.r2.dev/path",
            "https://user@luma-releases.example.r2.dev",
        ):
            with self.subTest(bad=bad), self.assertRaises(smoke.SmokeError):
                smoke.validate_public_base(bad)

    def test_local_resume_uses_existing_updater_with_two_requests(self):
        payload = smoke.build_smoke_payload()
        opener = FakePublicOpener(payload)
        url = "https://luma-releases.example.r2.dev/smoke/run-123-1/luma-r2-smoke-65536.bin"
        with tempfile.TemporaryDirectory(prefix="luma-smoke-test-") as tmp:
            dest = Path(tmp) / "smoke.bin"
            result = smoke.resume_with_updater(
                url,
                dest,
                cut=20000,
                max_attempts=2,
                backoff=(0.0,),
                opener_factory=lambda: opener,
                validator=lambda _url: None,
                sleep=lambda _delay: None,
            )
            self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual(result["request_count"], 2)
        self.assertEqual(result["requests"][1]["range"], "bytes=20000-")
        self.assertEqual(result["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(len(opener.requests), 2)
        for item in opener.requests:
            self.assertNotIn("authorization", item["headers"])
            self.assertNotIn("cookie", item["headers"])

    def test_smoke_workflow_is_manual_main_only_readonly_and_isolated(self):
        path = ROOT / ".github" / "workflows" / "r2-smoke.yml"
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
            "LUMA_R2_PREFIX",
            "continue-on-error",
            "gh release",
            "git push",
            "upload-artifact",
            "aws s3",
            "--delete",
            "delete_object",
            "setup.ps1",
            "build_portable",
        ):
            self.assertNotIn(forbidden, workflow, msg=forbidden)
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("github.ref_type == 'branch'", workflow)
        self.assertIn("pycryptodomex==3.24.2", workflow)
        self.assertIn("scripts/r2_smoke_test.py upload", workflow)
        self.assertIn("scripts/r2_smoke_test.py verify", workflow)
        self.assertIn("--run-id", workflow)
        self.assertIn("--run-attempt", workflow)

        upload_marker = "Upload one 64 KiB synthetic smoke object under smoke/ only"
        verify_marker = "Verify public r2.dev (full GET, Range 206 Content-Range, segmented SHA-256)"
        self.assertEqual(workflow.count(upload_marker), 1)
        self.assertEqual(workflow.count(verify_marker), 1)
        before_upload, rest = workflow.split(upload_marker, 1)
        upload_section, verify_section = rest.split(verify_marker, 1)
        self.assertNotIn("secrets.", before_upload)
        for secret in ("LUMA_R2_ACCESS_KEY_ID", "LUMA_R2_SECRET_ACCESS_KEY"):
            self.assertNotIn(secret, before_upload)
            self.assertEqual(upload_section.count(f"secrets.{secret}"), 1)
            self.assertNotIn(secret, verify_section)
        self.assertNotIn("secrets.", verify_section)
        for line in workflow.splitlines():
            if "Write-Output" in line or "echo " in line:
                self.assertNotIn("LUMA_R2_SECRET_ACCESS_KEY", line)
                self.assertNotIn("LUMA_R2_ACCESS_KEY_ID", line)


if __name__ == "__main__":
    unittest.main()
