from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.publish_android_update import publish_android_update
from scripts.publish_r2_mirror import ObjectHead, ObjectInfo, R2Config

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "android/tests/fixtures/android-update-signed.json"


class FakeTransport:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, dict[str, str]]] = {}

    def list_objects(self, prefix: str) -> list[ObjectInfo]:
        return [
            ObjectInfo(key=key, size=len(data))
            for key, (data, _metadata) in self.objects.items()
            if key.startswith(prefix)
        ]

    def head_object(self, key: str) -> ObjectHead | None:
        item = self.objects.get(key)
        if item is None:
            return None
        data, metadata = item
        return ObjectHead(key=key, size=len(data), metadata=dict(metadata))

    def put_object(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str,
        metadata: dict[str, str],
        storage_class: str = "STANDARD",
    ) -> None:
        self.objects[key] = (data, dict(metadata))


class AndroidUpdateMirrorTests(unittest.TestCase):
    def test_publishes_immutable_apk_and_mutable_latest_manifest(self) -> None:
        config = R2Config(
            endpoint="https://example.r2.cloudflarestorage.com",
            bucket="luma-releases",
            access_key_id="test-access",
            secret_access_key="test-secret",
            public_base_url="https://pub-cc8d4c57db1e4b2b9e5ba601a1f96f1c.r2.dev",
            prefix="android",
        )
        transport = FakeTransport()
        with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as folder:
            apk = Path(folder) / "Luma-0.1.0-beta.2.apk"
            shutil.copyfile(ROOT / "LICENSE", apk)
            result = publish_android_update(
                artifact_path=apk,
                manifest_path=FIXTURE,
                config=config,
                transport=transport,
                sleep=lambda _seconds: None,
            )
            self.assertTrue(result.published, result.reason)
            self.assertEqual(
                result.uploaded_keys,
                [
                    "android/releases/0.1.0-beta.2/Luma-0.1.0-beta.2.apk",
                    "android/releases/0.1.0-beta.2/stable.json",
                    "android/stable.json",
                ],
            )
            self.assertEqual(
                transport.objects["android/stable.json"][0],
                FIXTURE.read_bytes(),
            )

            changed = bytearray(apk.read_bytes())
            changed[0] ^= 1
            apk.write_bytes(changed)
            rejected = publish_android_update(
                artifact_path=apk,
                manifest_path=FIXTURE,
                config=config,
                transport=transport,
                sleep=lambda _seconds: None,
            )
            self.assertFalse(rejected.published)
            self.assertIn("校验失败", rejected.reason)


if __name__ == "__main__":
    unittest.main()
