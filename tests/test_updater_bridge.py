"""Offline tests for UpdaterBridge (signed manifest check, mirror pick, verify & install)."""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock

from Cryptodome.Hash import SHA256
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import DSS

from link_downloader import update_manifest
from link_downloader.next_ui import updater_bridge
from link_downloader.next_ui.updater_bridge import UpdaterBridge


def _make_signed_manifest(
    key: ECC.EccKey,
    key_id: str,
    payload_bytes: bytes,
    *,
    version="0.2.0",
    channel="stable",
    mirrors=None,
):
    manifest = {
        "schemaVersion": 2,
        "channel": channel,
        "keyId": key_id,
        "version": version,
        "versionCode": update_manifest.parse_version_code(version),
        "size": len(payload_bytes),
        "sha256": hashlib.sha256(payload_bytes).hexdigest(),
        "sourceSha": "a339069",
        "publishedAt": "2026-12-23T00:00:00Z",
        "releaseNotes": "修复若干问题并优化体验",
        "forceUpdate": False,
        "mirrors": mirrors or [
            {"id": "github", "name": "GitHub", "url": "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
            {"id": "gitee", "name": "Gitee 镜像", "url": "https://gitee.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
        ],
    }
    signer = DSS.new(key, "fips-186-3", encoding="der")
    manifest["signature"] = base64.b64encode(
        signer.sign(SHA256.new(update_manifest.canonical_payload_bytes(manifest)))
    ).decode("ascii")
    return manifest


def _noop_validator(_url: str):
    return _url


def _request_headers(req) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in req.header_items()}


class _FakeResponse:
    def __init__(self, body: bytes, *, status: int = 200, headers=None, fail_after: int | None = None):
        self._body = body
        self.status = status
        self.code = status
        self.headers = dict(headers or {})
        self._pos = 0
        self._fail_after = fail_after
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        if self._fail_after is not None and self._pos >= self._fail_after:
            raise ConnectionResetError("simulated network interruption")
        end = len(self._body) if size is None or size < 0 else min(len(self._body), self._pos + size)
        if self._fail_after is not None and end > self._fail_after:
            end = self._fail_after
        chunk = self._body[self._pos:end]
        self._pos = end
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True
        return False

    def close(self) -> None:
        self.closed = True


class _FakeOpener:
    def __init__(self, handler):
        self.requests: list[dict[str, object]] = []
        self._handler = handler

    def __call__(self, req, timeout: int = 60):
        headers = _request_headers(req)
        self.requests.append({"url": req.full_url, "headers": headers})
        return self._handler(len(self.requests), req, headers, timeout)


class TestUpdaterBridge(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="luma-ub-test-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.key = ECC.generate(curve="P-256")
        self.keys_file = self.base / "update-keys.json"
        self.keys_file.write_text(
            json.dumps({
                "schemaVersion": 1,
                "keys": [{"keyId": "k1", "publicKeyPem": self.key.public_key().export_key(format="PEM")}],
            }),
            encoding="utf-8",
        )
        self.payload = b"fake-signed-setup-exe-content"
        self.dl_dir = self.base / "downloads"

    def test_unconfigured_keys_reports_politely_without_network(self):
        empty_keys = self.base / "empty.json"
        empty_keys.write_text('{"schemaVersion": 1, "keys": []}', encoding="utf-8")
        fetcher = MagicMock()
        bridge = UpdaterBridge(keys_path=empty_keys, fetcher=fetcher)
        self.assertFalse(bridge.check_now_sync())
        fetcher.assert_not_called()
        self.assertEqual(bridge.status, "idle")
        self.assertIn("尚未配置", bridge.message)

    def test_check_select_mirror_download_verify_and_launch(self):
        manifest = _make_signed_manifest(self.key, "k1", self.payload)
        used_urls = []

        def fake_dl(url, dest, expected_size, on_progress):
            used_urls.append(url)
            on_progress(50)
            dest.write_bytes(self.payload)
            on_progress(100)

        launcher = MagicMock()
        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=fake_dl,
            launcher=launcher,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertTrue(bridge.available)
        self.assertEqual(bridge.version, "0.2.0")
        self.assertEqual(len(bridge.mirrors), 2)

        bridge.selectMirror(1)
        self.assertEqual(bridge.selectedMirrorIndex, 1)
        self.assertTrue(bridge.download_now_sync())
        self.assertTrue(bridge.canInstall)
        self.assertIn("gitee.com", used_urls[0])

        # From a source checkout (non-hash16 dir), refuses silent replace safely.
        self.assertFalse(bridge.installUpdate())
        launcher.assert_not_called()

        # From a real hash16 install directory, launches Inno silent install into the root with relaunch=1.
        fake_install = self.base / "LumaDownloader" / "0123456789abcdef"
        fake_install.mkdir(parents=True)
        bridge._resolve_install_target = lambda app_dir=None: (fake_install.parent, self.base / "Menu")
        self.assertTrue(bridge.installUpdate())
        args = launcher.call_args.args[0]
        self.assertEqual(args[1], "/VERYSILENT")
        self.assertIn(f"/DIR={fake_install.parent}", args)
        self.assertIn("/LUMA_RELAUNCH=1", args)

    def test_corrupted_download_is_deleted_and_rejected(self):
        manifest = _make_signed_manifest(self.key, "k1", self.payload)

        def bad_dl(_url, dest, _size, _cb):
            dest.write_bytes(b"X" * len(self.payload))

        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=bad_dl,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertFalse(bridge.download_now_sync())
        self.assertFalse(bridge.canInstall)
        self.assertEqual(bridge.status, "error")
        self.assertFalse((self.dl_dir / "Luma-Setup-0.2.0.exe").exists())

    def test_up_to_date_and_bad_signature(self):
        same = _make_signed_manifest(self.key, "k1", self.payload, version="0.1.0")
        bridge = UpdaterBridge(current_version="0.1.0", keys_path=self.keys_file, fetcher=lambda _u: same)
        self.assertFalse(bridge.check_now_sync())
        self.assertEqual(bridge.status, "up_to_date")

        tampered = _make_signed_manifest(self.key, "k1", self.payload, version="0.3.0")
        tampered["releaseNotes"] = "tampered"
        bridge2 = UpdaterBridge(current_version="0.1.0", keys_path=self.keys_file, fetcher=lambda _u: tampered)
        self.assertFalse(bridge2.check_now_sync())
        self.assertEqual(bridge2.status, "error")
        self.assertFalse(bridge2.available)

    def test_manifest_fallback_on_network_error_and_fail_closed_on_tamper(self):
        manifest = _make_signed_manifest(self.key, "k1", self.payload, version="0.2.0")
        calls = []

        def flaky_fetch(url):
            calls.append(url)
            if "github.com" in url:
                raise ConnectionError("network timeout")
            return manifest

        bridge = UpdaterBridge(
            current_version="0.1.0",
            manifest_url="https://github.com/example/luma/releases/latest/download/stable.json",
            manifest_urls=["https://gitee.com/example/luma/raw/main/docs/update/stable.json"],
            keys_path=self.keys_file,
            fetcher=flaky_fetch,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertEqual(len(calls), 2)
        self.assertEqual(bridge.version, "0.2.0")
        self.assertEqual(bridge.sizeLabel, "0 KB")

        # Tampered manifest on URL #1 must fail closed and NEVER query URL #2.
        tampered = _make_signed_manifest(self.key, "k1", self.payload, version="0.3.0")
        tampered["releaseNotes"] = "evil"
        calls2 = []

        def tampered_fetch(url):
            calls2.append(url)
            return tampered if "github.com" in url else manifest

        bridge2 = UpdaterBridge(
            current_version="0.1.0",
            manifest_url="https://github.com/example/luma/releases/latest/download/stable.json",
            manifest_urls=["https://gitee.com/example/luma/raw/main/docs/update/stable.json"],
            keys_path=self.keys_file,
            fetcher=tampered_fetch,
            download_dir=self.dl_dir,
        )
        self.assertFalse(bridge2.check_now_sync())
        self.assertEqual(len(calls2), 1)
        self.assertEqual(bridge2.status, "error")

    def test_size_label_and_open_releases_https_guard(self):
        big = b"Z" * 1024
        opened = []
        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            releases_url="https://github.com/sonder123i/luma-downloader/releases",
            browser_opener=lambda u: opened.append(u),
            download_dir=self.dl_dir,
        )
        self.assertEqual(bridge.sizeLabel, "")
        self.assertTrue(bridge.openReleasesPage())
        self.assertEqual(opened, ["https://github.com/sonder123i/luma-downloader/releases"])

        insecure = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            releases_url="http://example.com/releases",
            browser_opener=lambda u: opened.append(u),
            download_dir=self.dl_dir,
        )
        self.assertFalse(insecure.openReleasesPage())
        self.assertEqual(len(opened), 1)
        self.assertIsNotNone(big)

    def test_default_download_resumes_with_range_after_interruption(self):
        payload = b"0123456789abcdef" * 400
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        cut = 2345

        def handler(n, req, headers, _timeout):
            if n == 1:
                return _FakeResponse(
                    payload,
                    headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
                    fail_after=cut,
                )
            self.assertEqual(headers.get("range"), f"bytes={cut}-")
            self.assertEqual(headers.get("if-range"), '"v1"')
            return _FakeResponse(
                payload[cut:],
                status=206,
                headers={
                    "ETag": '"v1"',
                    "Content-Range": f"bytes {cut}-{len(payload) - 1}/{len(payload)}",
                    "Content-Length": str(len(payload) - cut),
                },
            )

        opener = _FakeOpener(handler)
        sleeps = []
        progress = []
        updater_bridge._default_download(
            url,
            dest,
            len(payload),
            progress.append,
            opener=opener,
            validator=_noop_validator,
            sleep=sleeps.append,
            max_attempts=3,
            backoff=(0.25, 0.5),
        )
        self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(sleeps, [0.25])
        self.assertEqual(progress[-1], 100)
        self.assertFalse(updater_bridge._part_path(dest).exists())
        self.assertFalse(updater_bridge._meta_path(dest).exists())

    def test_default_download_resumes_across_calls_after_retry_exhaustion(self):
        payload = b"resume-me-" * 400
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        cut = 999

        def first_handler(_n, _req, _headers, _timeout):
            return _FakeResponse(
                payload,
                headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
                fail_after=cut,
            )

        opener1 = _FakeOpener(first_handler)
        with self.assertRaises(RuntimeError):
            updater_bridge._default_download(
                url,
                dest,
                len(payload),
                lambda _p: None,
                opener=opener1,
                validator=_noop_validator,
                sleep=lambda _d: None,
                max_attempts=1,
                backoff=(),
            )
        self.assertTrue(updater_bridge._part_path(dest).exists())
        self.assertEqual(updater_bridge._part_path(dest).stat().st_size, cut)
        self.assertFalse(dest.exists())

        def second_handler(_n, _req, headers, _timeout):
            self.assertEqual(headers.get("range"), f"bytes={cut}-")
            self.assertEqual(headers.get("if-range"), '"v1"')
            return _FakeResponse(
                payload[cut:],
                status=206,
                headers={
                    "ETag": '"v1"',
                    "Content-Range": f"bytes {cut}-{len(payload) - 1}/{len(payload)}",
                    "Content-Length": str(len(payload) - cut),
                },
            )

        opener2 = _FakeOpener(second_handler)
        progress = []
        updater_bridge._default_download(
            url,
            dest,
            len(payload),
            progress.append,
            opener=opener2,
            validator=_noop_validator,
            sleep=lambda _d: None,
            max_attempts=2,
            backoff=(0.1,),
        )
        self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual(len(opener2.requests), 1)
        self.assertEqual(progress[-1], 100)
        self.assertFalse(updater_bridge._part_path(dest).exists())
        self.assertFalse(updater_bridge._meta_path(dest).exists())

    def test_default_download_200_ignoring_range_restarts_without_duplication(self):
        payload = b"ABCDEFGH" * 512
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        cut = 1000

        def handler(n, req, headers, _timeout):
            if n == 1:
                return _FakeResponse(
                    payload,
                    headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
                    fail_after=cut,
                )
            self.assertEqual(headers.get("range"), f"bytes={cut}-")
            return _FakeResponse(
                payload,
                status=200,
                headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
            )

        opener = _FakeOpener(handler)
        sleeps = []
        progress = []
        updater_bridge._default_download(
            url,
            dest,
            len(payload),
            progress.append,
            opener=opener,
            validator=_noop_validator,
            sleep=sleeps.append,
            max_attempts=3,
            backoff=(0.1, 0.2),
        )
        self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(sleeps, [0.1])
        self.assertEqual(progress[-1], 100)

    def test_default_download_416_discards_partial_and_restarts_without_range(self):
        payload = b"XYZ12345" * 512
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        cut = 1500

        def handler(n, req, headers, _timeout):
            if n == 1:
                return _FakeResponse(
                    payload,
                    headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
                    fail_after=cut,
                )
            if n == 2:
                self.assertEqual(headers.get("range"), f"bytes={cut}-")
                raise urllib.error.HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)
            self.assertNotIn("range", headers)
            return _FakeResponse(
                payload,
                status=200,
                headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
            )

        opener = _FakeOpener(handler)
        sleeps = []
        updater_bridge._default_download(
            url,
            dest,
            len(payload),
            lambda _p: None,
            opener=opener,
            validator=_noop_validator,
            sleep=sleeps.append,
            max_attempts=3,
            backoff=(0.1, 0.2),
        )
        self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual(sleeps, [0.1])
        self.assertFalse(updater_bridge._part_path(dest).exists())
        self.assertFalse(updater_bridge._meta_path(dest).exists())

    def test_default_download_416_on_fresh_request_fails_without_loop(self):
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"

        def handler(_n, req, _headers, _timeout):
            raise urllib.error.HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)

        opener = _FakeOpener(handler)
        with self.assertRaises(update_manifest.ManifestError):
            updater_bridge._default_download(
                url,
                dest,
                100,
                lambda _p: None,
                opener=opener,
                validator=_noop_validator,
                sleep=lambda _d: None,
                max_attempts=4,
                backoff=(0.1,),
            )
        self.assertEqual(len(opener.requests), 1)

    def test_default_download_resource_change_discards_partial(self):
        old = b"A" * 4096
        new = b"B" * 4096
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        cut = 1200

        def handler(n, req, headers, _timeout):
            if n == 1:
                return _FakeResponse(
                    old,
                    headers={"ETag": '"old"', "Content-Length": str(len(old))},
                    fail_after=cut,
                )
            if n == 2:
                self.assertEqual(headers.get("range"), f"bytes={cut}-")
                self.assertEqual(headers.get("if-range"), '"old"')
                return _FakeResponse(
                    new[cut:],
                    status=206,
                    headers={
                        "ETag": '"new"',
                        "Content-Range": f"bytes {cut}-{len(new) - 1}/{len(new)}",
                        "Content-Length": str(len(new) - cut),
                    },
                )
            self.assertNotIn("range", headers)
            return _FakeResponse(
                new,
                status=200,
                headers={"ETag": '"new"', "Content-Length": str(len(new))},
            )

        opener = _FakeOpener(handler)
        sleeps = []
        progress = []
        updater_bridge._default_download(
            url,
            dest,
            len(old),
            progress.append,
            opener=opener,
            validator=_noop_validator,
            sleep=sleeps.append,
            max_attempts=4,
            backoff=(0.1, 0.2, 0.4),
        )
        self.assertEqual(dest.read_bytes(), new)
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual(sleeps, [0.1])
        self.assertEqual(progress[-1], 100)

    def test_default_download_206_size_change_is_rejected(self):
        payload = b"Q" * 4096
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        cut = 1000

        def handler(n, _req, _headers, _timeout):
            if n == 1:
                return _FakeResponse(
                    payload,
                    headers={"ETag": '"v1"', "Content-Length": str(len(payload))},
                    fail_after=cut,
                )
            return _FakeResponse(
                b"",
                status=206,
                headers={
                    "ETag": '"v1"',
                    "Content-Range": "bytes 1000-2047/2048",
                    "Content-Length": "1048",
                },
            )

        opener = _FakeOpener(handler)
        with self.assertRaises(update_manifest.ManifestError):
            updater_bridge._default_download(
                url,
                dest,
                len(payload),
                lambda _p: None,
                opener=opener,
                validator=_noop_validator,
                sleep=lambda _d: None,
                max_attempts=3,
                backoff=(0.1,),
            )
        self.assertEqual(len(opener.requests), 2)
        self.assertFalse(updater_bridge._part_path(dest).exists())
        self.assertFalse(updater_bridge._meta_path(dest).exists())
        self.assertFalse(dest.exists())

    def test_default_download_retry_backoff_is_bounded(self):
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"
        error_factories = (
            ("network", lambda _url: urllib.error.URLError("offline")),
            ("http503", lambda url: urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)),
        )
        for label, make_error in error_factories:
            with self.subTest(label=label):
                def handler(_n, req, _headers, _timeout, _make=make_error):
                    raise _make(req.full_url)

                opener = _FakeOpener(handler)
                sleeps = []
                with self.assertRaises(RuntimeError) as ctx:
                    updater_bridge._default_download(
                        url,
                        dest,
                        100,
                        lambda _p: None,
                        opener=opener,
                        validator=_noop_validator,
                        sleep=sleeps.append,
                        max_attempts=4,
                        backoff=(0.1, 0.2, 0.4),
                    )
                self.assertEqual(len(opener.requests), 4)
                self.assertEqual(sleeps, [0.1, 0.2, 0.4])
                self.assertIn("已尝试 4 次", str(ctx.exception))
                self.assertFalse(dest.exists())

    def test_default_download_non_retryable_http_error_not_retried(self):
        url = "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"
        dest = self.dl_dir / "Luma-Setup-0.2.0.exe"

        def handler(_n, req, _headers, _timeout):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

        opener = _FakeOpener(handler)
        sleeps = []
        with self.assertRaises(update_manifest.ManifestError):
            updater_bridge._default_download(
                url,
                dest,
                100,
                lambda _p: None,
                opener=opener,
                validator=_noop_validator,
                sleep=sleeps.append,
                max_attempts=4,
                backoff=(0.1,),
            )
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(sleeps, [])

    def test_bridge_rejects_corrupted_default_download_and_cleans_partial(self):
        good = b"G" * 4096
        bad = b"B" * 4096
        manifest = _make_signed_manifest(self.key, "k1", good)

        def handler(_n, _req, _headers, _timeout):
            return _FakeResponse(
                bad,
                status=200,
                headers={"ETag": '"bad"', "Content-Length": str(len(bad))},
            )

        opener = _FakeOpener(handler)
        downloader = functools.partial(
            updater_bridge._default_download,
            opener=opener,
            validator=_noop_validator,
            sleep=lambda _d: None,
        )
        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=downloader,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertFalse(bridge.download_now_sync())
        self.assertFalse(bridge.canInstall)
        self.assertEqual(bridge.status, "error")
        target = self.dl_dir / "Luma-Setup-0.2.0.exe"
        for path in (target, updater_bridge._part_path(target), updater_bridge._meta_path(target)):
            self.assertFalse(path.exists(), msg=str(path))

    def test_bridge_rejects_resource_change_during_resume(self):
        old = b"O" * 4096
        new = b"N" * 4096
        cut = 1300
        manifest = _make_signed_manifest(self.key, "k1", old)

        def handler(n, req, headers, _timeout):
            if n == 1:
                return _FakeResponse(
                    old,
                    status=200,
                    headers={"ETag": '"old"', "Content-Length": str(len(old))},
                    fail_after=cut,
                )
            if n == 2:
                self.assertEqual(headers.get("range"), f"bytes={cut}-")
                self.assertEqual(headers.get("if-range"), '"old"')
                return _FakeResponse(
                    new[cut:],
                    status=206,
                    headers={
                        "ETag": '"new"',
                        "Content-Range": f"bytes {cut}-{len(new) - 1}/{len(new)}",
                        "Content-Length": str(len(new) - cut),
                    },
                )
            self.assertNotIn("range", headers)
            return _FakeResponse(
                new,
                status=200,
                headers={"ETag": '"new"', "Content-Length": str(len(new))},
            )

        opener = _FakeOpener(handler)
        downloader = functools.partial(
            updater_bridge._default_download,
            opener=opener,
            validator=_noop_validator,
            sleep=lambda _d: None,
        )
        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=downloader,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertFalse(bridge.download_now_sync())
        self.assertFalse(bridge.canInstall)
        self.assertEqual(bridge.status, "error")
        self.assertEqual(len(opener.requests), 3)
        target = self.dl_dir / "Luma-Setup-0.2.0.exe"
        for path in (target, updater_bridge._part_path(target), updater_bridge._meta_path(target)):
            self.assertFalse(path.exists(), msg=str(path))

    def test_download_falls_back_to_github_on_mirror_network_error(self):
        mirrors = [
            {"id": "r2", "name": "R2 镜像", "url": "https://luma-releases.example.r2.dev/releases/v0.2.0/Luma-Setup.exe"},
            {"id": "github", "name": "GitHub", "url": "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
        ]
        manifest = _make_signed_manifest(self.key, "k1", self.payload, mirrors=mirrors)
        used_urls = []

        def flaky_dl(url, dest, _size, on_progress):
            used_urls.append(url)
            if "r2.dev" in url:
                raise ConnectionError("mirror network timeout")
            on_progress(50)
            dest.write_bytes(self.payload)
            on_progress(100)

        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=flaky_dl,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertTrue(bridge.download_now_sync())
        self.assertEqual(len(used_urls), 2)
        self.assertIn("r2.dev", used_urls[0])
        self.assertIn("github.com", used_urls[1])
        self.assertTrue(bridge.canInstall)
        self.assertEqual(bridge.status, "ready")

    def test_download_does_not_fall_back_on_integrity_failure(self):
        mirrors = [
            {"id": "r2", "name": "R2 镜像", "url": "https://luma-releases.example.r2.dev/releases/v0.2.0/Luma-Setup.exe"},
            {"id": "github", "name": "GitHub", "url": "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
        ]
        manifest = _make_signed_manifest(self.key, "k1", self.payload, mirrors=mirrors)
        used_urls = []

        def corrupted_dl(url, dest, _size, _cb):
            used_urls.append(url)
            dest.write_bytes(b"X" * len(self.payload))

        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=corrupted_dl,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertFalse(bridge.download_now_sync())
        self.assertEqual(len(used_urls), 1)
        self.assertIn("r2.dev", used_urls[0])
        self.assertFalse(bridge.canInstall)
        self.assertEqual(bridge.status, "error")
        target = self.dl_dir / "Luma-Setup-0.2.0.exe"
        self.assertFalse(target.exists())

    def test_download_stops_when_default_downloader_reports_integrity_error(self):
        mirrors = [
            {"id": "r2", "name": "R2 镜像", "url": "https://luma-releases.example.r2.dev/releases/v0.2.0/Luma-Setup.exe"},
            {"id": "github", "name": "GitHub", "url": "https://github.com/example/luma/releases/download/v0.2.0/Luma-Setup.exe"},
        ]
        manifest = _make_signed_manifest(self.key, "k1", self.payload, mirrors=mirrors)
        used_urls = []

        def size_mismatch_dl(url, _dest, _size, _cb):
            used_urls.append(url)
            raise update_manifest.ManifestError("更新包大小与清单不一致")

        bridge = UpdaterBridge(
            current_version="0.1.0",
            keys_path=self.keys_file,
            fetcher=lambda _url: manifest,
            downloader=size_mismatch_dl,
            download_dir=self.dl_dir,
        )
        self.assertTrue(bridge.check_now_sync())
        self.assertFalse(bridge.download_now_sync())
        self.assertEqual(len(used_urls), 1)
        self.assertFalse(bridge.canInstall)
        self.assertEqual(bridge.status, "error")


if __name__ == "__main__":
    unittest.main()
