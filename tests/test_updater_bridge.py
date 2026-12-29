"""Offline tests for UpdaterBridge (signed manifest check, mirror pick, verify & install)."""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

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

    def _offline_updater(self, downloader=None):
        manifest = _make_signed_manifest(self.key, "k1", self.payload)
        return UpdaterBridge(
            current_version="0.1.0", keys_path=self.keys_file,
            fetcher=lambda _: manifest, download_dir=self.dl_dir,
            downloader=downloader or (lambda url, path, size, progress: path.write_bytes(self.payload)),
            launcher=MagicMock(), active_task_count=lambda: 1,
        )

    @patch.object(updater_bridge.threading, "Thread")
    def test_slots_reserve_work_before_thread_runs(self, thread):
        bridge = self._offline_updater()
        bridge.checkForUpdates()
        bridge.checkForUpdates()
        self.assertEqual(thread.call_count, 1)
        self.assertEqual(bridge.status, "checking")
        thread.call_args.kwargs["target"]()
        self.assertEqual(bridge.status, "available")

        bridge.downloadUpdate()
        bridge.downloadUpdate()
        bridge.checkForUpdates()
        self.assertFalse(bridge.skipCurrentUpdate())
        self.assertFalse(bridge.installUpdate())
        bridge.selectMirror(1)
        self.assertEqual(bridge.selectedMirrorIndex, 0)
        self.assertEqual(bridge.status, "downloading")
        self.assertEqual(thread.call_count, 2)
        thread.call_args.kwargs["target"]()
        self.assertTrue(bridge.canInstall)
        self.assertFalse(bridge.installUpdate())
        self.assertTrue(bridge.confirmInstallPending)
        bridge.checkForUpdates()
        self.assertFalse(bridge.confirmInstallPending)
        self.assertFalse(bridge.available)
        thread.call_args.kwargs["target"]()
        self.assertEqual(bridge.status, "available")

    @patch.object(updater_bridge.threading, "Thread")
    def test_update_start_and_storage_failure_allow_retry(self, thread):
        bridge = self._offline_updater()
        thread.return_value.start.side_effect = RuntimeError("private-fixture")
        bridge.checkForUpdates()
        self.assertEqual(bridge.status, "error")
        self.assertNotIn("private-fixture", bridge.message)
        thread.return_value.start.side_effect = None
        bridge.checkForUpdates()
        with patch.object(update_manifest, "load_trusted_keys", side_effect=OSError("private-fixture")):
            thread.call_args.kwargs["target"]()
        self.assertEqual(bridge.status, "error")
        self.assertNotIn("private-fixture", bridge.message)
        bridge.checkForUpdates()
        thread.call_args.kwargs["target"]()
        bridge.downloadUpdate()
        with patch.object(Path, "mkdir", side_effect=PermissionError("private-fixture")):
            thread.call_args.kwargs["target"]()
        self.assertEqual(bridge.status, "error")
        self.assertTrue(bridge.available)
        self.assertNotIn("private-fixture", bridge.message)
        bridge.downloadUpdate()
        thread.call_args.kwargs["target"]()
        self.assertTrue(bridge.canInstall)

    def test_busy_download_with_live_worker(self):
        entered = threading.Event()
        release = threading.Event()
        workers = []

        def download(url, path, size, progress):
            workers.append(threading.current_thread())
            progress(40)
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test release timed out")
            path.write_bytes(self.payload)

        bridge = self._offline_updater(downloader=download)
        self.assertTrue(bridge.check_now_sync())
        bridge.downloadUpdate()
        try:
            self.assertTrue(entered.wait(5))
            bridge.downloadUpdate()
            bridge.checkForUpdates()
            self.assertFalse(bridge.installUpdate())
            self.assertFalse(bridge.skipCurrentUpdate())
            self.assertEqual(bridge.status, "downloading")
            self.assertEqual(bridge.progress, 40)
        finally:
            release.set()
            for worker in workers:
                worker.join(5)
        self.assertEqual(len(workers), 1)
        self.assertFalse(workers[0].is_alive())
        self.assertTrue(bridge.canInstall)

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

    def _ready_installer(self):
        bridge = self._offline_updater()
        self.assertTrue(bridge.check_now_sync())
        self.assertTrue(bridge.download_now_sync())
        bridge._resolve_install_command = lambda path: [str(path), "/VERYSILENT"]
        self.assertFalse(bridge.installUpdate())
        self.assertTrue(bridge.confirmInstallPending)
        return bridge

    def test_install_rechecks_same_size_change_after_confirmation(self):
        bridge = self._ready_installer()
        path = bridge._downloaded_path
        path.write_bytes(b"X" * len(self.payload))
        self.assertFalse(bridge.installUpdate())
        bridge._launcher.assert_not_called()
        self.assertFalse(bridge.confirmInstallPending)
        self.assertFalse(bridge.canInstall)
        self.assertTrue(bridge.available)
        self.assertEqual(bridge.status, "error")
        self.assertEqual(path.read_bytes(), b"X" * len(self.payload))
        self.assertTrue(bridge.download_now_sync())
        self.assertFalse(bridge.installUpdate())
        self.assertTrue(bridge.installUpdate())
        bridge._launcher.assert_called_once()

    def test_main_badge_opens_update_and_verifies_off_gui_thread(self):
        import os
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self.skipTest("Requires isolated offscreen Qt")
        from PySide6.QtCore import QObject, QEvent, QPointF, Qt, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from link_downloader.next_ui.controller import RealStageController
        from link_downloader.next_ui.image_provider import StageImageProvider

        app = QApplication.instance() or QApplication([])
        provider = StageImageProvider()
        stage = RealStageController(data_dir=self.base, start_engine=False,
                                    enable_preview_jobs=False, image_provider=provider)
        self.addCleanup(stage.shutdown)
        bridge = self._ready_installer()
        bridge.cancelInstallConfirm()
        stage._updater = bridge
        engine = QQmlApplicationEngine()
        engine.addImageProvider("stage", provider)
        engine.rootContext().setContextProperty("stage", stage)
        main = Path(__file__).resolve().parents[1] / "link_downloader/next_ui/qml/Main.qml"
        engine.load(QUrl.fromLocalFile(str(main)))
        win = engine.rootObjects()[0]
        win.resize(1280, 800)
        entered = threading.Event()
        release = threading.Event()
        verify = update_manifest.verify_artifact_file
        gui = threading.current_thread()

        def slow_verify(path, info):
            if threading.current_thread() is not gui:
                entered.set()
                if not release.wait(5):
                    raise TimeoutError()
            verify(path, info)

        def click(name):
            item = win.findChild(QObject, name)
            self.assertIsNotNone(item, name)
            self.assertTrue(item.isVisible(), name)
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(40)
            return item

        try:
            QTest.qWait(120)
            click("updateAvailableBadge")
            self.assertTrue(stage.settingsOpen)
            click("checkAppUpdateBtn")
            self.assertTrue(bridge.confirmInstallPending)
            with patch.object(update_manifest, "verify_artifact_file", slow_verify):
                button = click("checkAppUpdateBtn")
                self.assertTrue(entered.wait(1))
                self.assertEqual(bridge.status, "verifying")
                self.assertFalse(button.isEnabled())
                self.assertFalse(bridge.skipCurrentUpdate())
                bridge._launcher.assert_not_called()
                release.set()
                for _ in range(100):
                    QTest.qWait(10)
                    if bridge.status != "verifying":
                        break
            self.assertEqual(bridge.status, "installing")
            bridge._launcher.assert_called_once()
        finally:
            release.set()
            win.hide()
            engine.deleteLater()
            app.sendPostedEvents(engine, QEvent.DeferredDelete)

    @patch.object(updater_bridge.threading, "Thread")
    def test_install_rechecks_active_tasks_after_background_verification(self, thread):
        bridge = self._ready_installer()
        bridge.cancelInstallConfirm()
        bridge._active_task_count = MagicMock(side_effect=[0, 1, 1, 1])
        bridge.requestInstall()
        self.assertEqual(bridge.status, "verifying")
        thread.call_args.kwargs["target"]()
        self.assertTrue(bridge.confirmInstallPending)
        bridge._launcher.assert_not_called()
        bridge.requestInstall()
        thread.call_args.kwargs["target"]()
        bridge._launcher.assert_called_once()

    @patch.object(updater_bridge.threading, "Thread")
    def test_install_rejects_file_change_before_queued_launch(self, thread):
        bridge = self._ready_installer()
        bridge.requestInstall()
        stamp = bridge._verified_stamp(bridge._downloaded_path, bridge._info)
        self.assertIsNotNone(stamp)
        bridge._downloaded_path.write_bytes(b"changed-after-verification")
        bridge._on_verification_done(stamp, True)
        self.assertEqual(bridge.status, "error")
        bridge._launcher.assert_not_called()

    @patch.object(updater_bridge.threading, "Thread")
    def test_install_verifier_start_failure_is_retryable(self, thread):
        bridge = self._ready_installer()
        thread.return_value.start.side_effect = RuntimeError("fixture")
        bridge.requestInstall()
        self.assertTrue(bridge.canInstall)
        self.assertFalse(bridge.confirmInstallPending)
        bridge._launcher.assert_not_called()

    def test_missing_package_clears_confirmation(self):
        bridge = self._ready_installer()
        bridge._downloaded_path = self.base / "missing.exe"
        self.assertFalse(bridge.installUpdate())
        self.assertFalse(bridge.confirmInstallPending)
        self.assertEqual(bridge.status, "error")
        bridge._launcher.assert_not_called()

    def test_launch_failure_can_retry_once_without_redownload(self):
        bridge = self._ready_installer()
        bridge._launcher.side_effect = PermissionError("private-fixture")
        self.assertFalse(bridge.installUpdate())
        self.assertNotIn("private-fixture", bridge.message)
        self.assertTrue(bridge.canInstall)
        bridge._launcher.side_effect = None
        self.assertFalse(bridge.installUpdate())
        self.assertTrue(bridge.confirmInstallPending)
        self.assertTrue(bridge.installUpdate())
        self.assertEqual(bridge.status, "installing")
        self.assertFalse(bridge.installUpdate())
        self.assertFalse(bridge.skipCurrentUpdate())
        bridge.checkForUpdates()
        bridge.downloadUpdate()
        self.assertEqual(bridge.status, "installing")
        self.assertEqual(bridge._launcher.call_count, 2)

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

    def test_unreachable_fallback_preserves_primary_resume_on_retry(self):
        cut = 7
        size = len(self.payload)

        def handler(n, req, headers, timeout):
            if n == 1:
                return _FakeResponse(self.payload, headers={"ETag": '"primary"'}, fail_after=cut)
            if n == 2:
                raise ConnectionResetError("fallback unavailable")
            return _FakeResponse(self.payload[cut:], status=206, headers={
                "ETag": '"primary"', "Content-Range": f"bytes {cut}-{size - 1}/{size}",
            })

        opener = _FakeOpener(handler)
        bridge = self._offline_updater(downloader=functools.partial(
            updater_bridge._default_download, opener=opener, validator=_noop_validator, max_attempts=1,
        ))
        self.assertTrue(bridge.check_now_sync())
        bridge.selectMirror(1)
        self.assertFalse(bridge.download_now_sync())
        self.assertEqual(len(opener.requests), 2)
        self.assertNotEqual(opener.requests[0]["url"], opener.requests[1]["url"])
        self.assertNotIn("range", opener.requests[1]["headers"])
        self.assertNotIn("if-range", opener.requests[1]["headers"])
        target = self.dl_dir / f"Luma-Setup-{bridge.version}.exe"
        self.assertEqual(updater_bridge._part_path(target).read_bytes(), self.payload[:cut])
        self.assertTrue(bridge.download_now_sync())
        self.assertEqual(opener.requests[2]["headers"]["range"], f"bytes={cut}-")
        self.assertEqual(opener.requests[2]["headers"]["if-range"], '"primary"')
        self.assertTrue(bridge.canInstall)
        self.assertEqual(target.read_bytes(), self.payload)

    def test_empty_fallback_keeps_previous_bytes_and_validators(self):
        target = self.dl_dir / "Luma-Setup-test.exe"
        responses = iter([
            _FakeResponse(b"abcdef", headers={"ETag": '"primary"'}, fail_after=3),
            _FakeResponse(b"", headers={"ETag": '"fallback"'}),
            _FakeResponse(b"abcdef", headers={"ETag": '"fallback"'}, fail_after=0),
        ])
        opener = _FakeOpener(lambda *_: next(responses))
        download = functools.partial(
            updater_bridge._default_download, dest=target, expected_size=6, on_progress=lambda _: None,
            opener=opener, validator=_noop_validator, sleep=lambda _: None,
        )
        with self.assertRaises(RuntimeError):
            download("https://primary.invalid/setup", max_attempts=1)
        meta = updater_bridge._meta_path(target).read_bytes()
        with self.assertRaises(RuntimeError):
            download("https://fallback.invalid/setup", max_attempts=2)
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual(updater_bridge._part_path(target).read_bytes(), b"abc")
        self.assertEqual(updater_bridge._meta_path(target).read_bytes(), meta)
        self.assertFalse(target.exists())

    def test_fallback_restarts_then_resumes_only_its_own_bytes(self):
        target = self.dl_dir / "Luma-Setup-test.exe"
        primary = "https://primary.invalid/setup"
        fallback = "https://fallback.invalid/setup"
        responses = iter([
            _FakeResponse(b"xxxxxx", headers={"ETag": '"old"'}, fail_after=4),
            _FakeResponse(b"", status=503),
            _FakeResponse(b"abcdef", headers={"ETag": '"new"'}, fail_after=2),
            _FakeResponse(b"cdef", status=206, headers={"ETag": '"new"', "Content-Range": "bytes 2-5/6"}),
        ])
        opener = _FakeOpener(lambda *_: next(responses))
        download = functools.partial(
            updater_bridge._default_download, dest=target, expected_size=6, on_progress=lambda _: None,
            opener=opener, validator=_noop_validator, sleep=lambda _: None,
        )
        with self.assertRaises(RuntimeError):
            download(primary, max_attempts=1)
        download(fallback, max_attempts=3)
        for request in opener.requests[1:3]:
            self.assertNotIn("range", request["headers"])
            self.assertNotIn("if-range", request["headers"])
        self.assertEqual(opener.requests[3]["headers"]["range"], "bytes=2-")
        self.assertEqual(opener.requests[3]["headers"]["if-range"], '"new"')
        self.assertEqual(target.read_bytes(), b"abcdef")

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

    @patch.object(updater_bridge.threading, "Thread")
    def test_install_reconfirms_when_new_tasks_arrive_after_confirmation_or_during_verify(self, thread):
        bridge = self._ready_installer()
        bridge.cancelInstallConfirm()
        # 1st click: 1 task -> prompts confirm (snapshot 1)
        # 2nd click (user confirms): count already grew to 2 -> must re-prompt instead of verifying!
        # 3rd click (user confirms 2): starts verifying (snapshot 2)
        # verify finishes: count grew to 3 during verification -> must re-prompt instead of launching!
        # 4th click (user confirms 3): stays 3 before & after verify -> launches!
        bridge._active_task_count = MagicMock(side_effect=[1, 2, 2, 3, 3, 3])
        bridge.requestInstall()
        self.assertTrue(bridge.confirmInstallPending)
        self.assertIn("1 个任务", bridge.message)
        bridge.requestInstall()
        self.assertTrue(bridge.confirmInstallPending)
        self.assertIn("2 个任务", bridge.message)
        self.assertEqual(thread.call_count, 0)
        bridge.requestInstall()
        self.assertEqual(bridge.status, "verifying")
        thread.call_args.kwargs["target"]()
        self.assertTrue(bridge.confirmInstallPending)
        self.assertIn("3 个任务", bridge.message)
        bridge._launcher.assert_not_called()
        bridge.requestInstall()
        self.assertEqual(bridge.status, "verifying")
        thread.call_args.kwargs["target"]()
        bridge._launcher.assert_called_once()

    @patch.object(updater_bridge.threading, "Thread")
    def test_install_reconfirms_conservatively_when_count_fails_during_verify(self, thread):
        bridge = self._ready_installer()
        bridge.cancelInstallConfirm()
        calls = [1, 1, -1, -1, -1]
        bridge._active_task_count = MagicMock(side_effect=calls)
        bridge.requestInstall()
        self.assertTrue(bridge.confirmInstallPending)
        bridge.requestInstall()
        self.assertEqual(bridge.status, "verifying")
        thread.call_args.kwargs["target"]()
        # Count turned unknown (-1) while verifying a previously-confirmed count=1 -> must stop and prompt!
        self.assertTrue(bridge.confirmInstallPending)
        self.assertIn("暂时无法确认后台任务数量", bridge.message)
        bridge._launcher.assert_not_called()
        # User explicitly confirms unknown count -> allowed to proceed
        bridge.requestInstall()
        thread.call_args.kwargs["target"]()
        bridge._launcher.assert_called_once()

    def test_w09_controller_wiring_aggregates_all_queues_and_fails_closed(self):
        import os
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self.skipTest("Requires isolated offscreen Qt")
        from PySide6.QtWidgets import QApplication
        from link_downloader.downloads.bridge import DownloadBridge
        from link_downloader.next_ui.comic_bridge import ComicBridge
        from link_downloader.next_ui.controller import RealStageController
        from link_downloader.next_ui.image_provider import StageImageProvider

        _app = QApplication.instance() or QApplication([])
        provider = StageImageProvider()
        ctrl = RealStageController(
            data_dir=self.base / "ctrl_data",
            start_engine=False,
            enable_preview_jobs=False,
            image_provider=provider,
        )
        files_bridge = DownloadBridge(data_dir=self.base / "files_data")
        comic_bridge = ComicBridge(data_dir=self.base / "comic_data", enable_offline_jobs=False)
        ctrl._files_bridge = files_bridge
        ctrl._comic_bridge = comic_bridge
        self.addCleanup(ctrl.shutdown)

        # Configure real controller's updater with offline manifest + fake launcher + quit spy
        manifest = _make_signed_manifest(self.key, "k1", self.payload, version="0.9.0")
        launcher = MagicMock()
        quit_spy = MagicMock()
        upd = ctrl.updater
        upd._keys_path = self.keys_file
        upd._download_dir = self.dl_dir
        upd._fetcher = lambda _u: manifest
        upd._downloader = lambda _u, dest, _s, cb: (cb(100), dest.write_bytes(self.payload))
        upd._launcher = launcher
        upd._quit_fn = quit_spy
        upd._resolve_install_command = lambda path: [str(path), "/VERYSILENT"]
        self.assertTrue(upd.check_now_sync())
        self.assertTrue(upd.download_now_sync())

        # Baseline: 0 active across all queues
        self.assertEqual(ctrl.active_background_task_count(), 0)

        # 1) General files task alone blocks silent install
        files_bridge._mgr._tasks["f1"] = {"id": "f1", "status": "running", "url": "https://example.test/a.bin"}
        self.assertEqual(ctrl.active_background_task_count(), 1)
        self.assertFalse(upd.installUpdate())
        self.assertTrue(upd.confirmInstallPending)
        self.assertIn("1 个任务", upd.message)
        launcher.assert_not_called()
        upd.cancelInstallConfirm()
        files_bridge._mgr._tasks.clear()

        # 2) Comic download task alone blocks silent install
        comic_bridge._tasks["c1"] = {"row": {"taskId": "c1", "status": "downloading"}}
        self.assertEqual(ctrl.active_background_task_count(), 1)
        self.assertFalse(upd.installUpdate())
        self.assertTrue(upd.confirmInstallPending)
        launcher.assert_not_called()
        upd.cancelInstallConfirm()
        comic_bridge._tasks.clear()

        # 3) Video + Pan + Toolbox + SmartBridge aggregate properly
        ctrl._video_tasks_live["v1"] = {"id": "v1", "status": "merging"}
        ctrl._pan_tasks_raw["p1"] = {"id": "p1", "status": "queued"}
        ctrl._toolbox._job = object()
        self.assertEqual(ctrl.active_background_task_count(), 3)
        ctrl._toolbox._job = None
        ctrl._video_tasks_live.clear()
        ctrl._pan_tasks_raw.clear()

        # 4) Counting error (or files storage_error) returns -1 -> conservative prompt, NOT 0
        files_bridge._mgr.storage_error = "simulated unreadable queue"
        self.assertEqual(ctrl.active_background_task_count(), -1)
        self.assertFalse(upd.installUpdate())
        self.assertTrue(upd.confirmInstallPending)
        self.assertIn("暂时无法确认后台任务数量", upd.message)
        launcher.assert_not_called()
        upd.cancelInstallConfirm()
        files_bridge._mgr.storage_error = ""

        with patch.object(comic_bridge, "active_task_count", side_effect=RuntimeError("boom")):
            self.assertEqual(ctrl.active_background_task_count(), -1)
            self.assertFalse(upd.installUpdate())
            self.assertTrue(upd.confirmInstallPending)
            self.assertIn("暂时无法确认后台任务数量", upd.message)
            launcher.assert_not_called()
            upd.cancelInstallConfirm()

        # 5) Launcher failure preserves existing tasks & checkpoints and does not quit
        part_file = self.base / "files_data" / "keep.part"
        part_file.parent.mkdir(parents=True, exist_ok=True)
        part_file.write_bytes(b"checkpoint-bytes")
        files_bridge._mgr._tasks["f2"] = {"id": "f2", "status": "running", "url": "https://example.test/b.bin"}
        launcher.side_effect = PermissionError("denied")
        self.assertFalse(upd.installUpdate())
        self.assertTrue(upd.confirmInstallPending)
        self.assertFalse(upd.installUpdate())
        self.assertEqual(upd.status, "ready")
        quit_spy.assert_not_called()
        self.assertIn("f2", files_bridge._mgr._tasks)
        self.assertEqual(part_file.read_bytes(), b"checkpoint-bytes")


if __name__ == "__main__":
    unittest.main()
