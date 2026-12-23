"""Offline regression tests for Batch G security, Windows stability, pan errors, and wiring."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from link_downloader import (
    bilibili_tv_login,
    filename_safe,
    logsafe,
    pan_engine,
    subtitle_download,
    windows_job,
    worker,
)


class LogsafePrefixedSecretTests(unittest.TestCase):
    def test_masks_prefixed_secrets(self) -> None:
        raw = (
            "err auth_token=abc123 csrf_token=def456 "
            "tv_refresh_token=rt999 client_secret=shh "
            "session_id=sid789 x_api_key=key42"
        )
        cleaned = logsafe.redact(raw)
        for secret in ("abc123", "def456", "rt999", "shh", "sid789", "key42"):
            self.assertNotIn(secret, cleaned)
        self.assertIn("auth_token=***", cleaned)
        self.assertIn("csrf_token=***", cleaned)
        self.assertIn("tv_refresh_token=***", cleaned)
        self.assertIn("client_secret=***", cleaned)
        self.assertIn("session_id=***", cleaned)
        self.assertIn("x_api_key=***", cleaned)

    def test_url_preview_strips_query_and_fragment(self) -> None:
        preview = logsafe.redact_url_preview("https://example.com/v/123?token=secret#hash=abc")
        self.assertEqual(preview, "https://example.com/v/123?[REDACTED]#[REDACTED]")
        self.assertNotIn("secret", preview)
        self.assertNotIn("hash=abc", preview)


class WindowsJobHardeningTests(unittest.TestCase):
    def test_background_flags_only_targets_heavy_engines(self) -> None:
        self.assertEqual(
            windows_job.background_flags(["C:\\bin\\ffmpeg.exe", "-i", "a.mp4"], 0),
            windows_job.BELOW_NORMAL_PRIORITY_CLASS,
        )
        self.assertEqual(
            windows_job.background_flags("pan-engine.exe --stdio", 0),
            windows_job.BELOW_NORMAL_PRIORITY_CLASS,
        )
        # Preserve caller-supplied priority flag
        custom = 0x00000080  # HIGH_PRIORITY_CLASS
        self.assertEqual(windows_job.background_flags(["ffmpeg.exe"], custom), custom)
        # Do not alter ordinary tools
        self.assertEqual(windows_job.background_flags(["python.exe"], 0), 0)

    def test_free_children_clears_qt_and_dll_dir(self) -> None:
        with mock.patch.object(windows_job.sys, "_MEIPASS", "C:\\app\\bundle", create=True), \
             mock.patch.object(windows_job.sys, "platform", "win32"), \
             mock.patch.dict(os.environ, {
                 "QT_PLUGIN_PATH": "C:\\app\\bundle\\plugins",
                 "QML2_IMPORT_PATH": "C:\\app\\bundle\\qml",
                 "PATH": "C:\\app\\bundle;C:\\Windows\\System32",
             }, clear=False), \
             mock.patch.object(os, "add_dll_directory", create=True) as add_dir, \
             mock.patch.object(windows_job.kernel32, "SetDllDirectoryW") as set_dir:
            ok = windows_job.free_children()
            self.assertTrue(ok)
            add_dir.assert_called_once_with("C:\\app\\bundle")
            set_dir.assert_called_once_with(None)
            self.assertNotIn("QT_PLUGIN_PATH", os.environ)
            self.assertNotIn("QML2_IMPORT_PATH", os.environ)
            self.assertNotIn("C:\\app\\bundle", os.environ["PATH"])


class FilenameSafeTests(unittest.TestCase):
    def test_extended_windows_reserved_names(self) -> None:
        for bad in ("CONIN$", "CONOUT$", "COM¹", "COM²", "LPT³", "nul.txt", "CON"):
            safe = filename_safe.sanitize_windows_name(bad)
            self.assertTrue(safe.startswith("_"), f"expected underscore prefix for {bad}: {safe}")
        self.assertEqual(filename_safe.sanitize_windows_name("normal:name?.mp4"), "normal_name_.mp4")

    def test_length_prefixed_path_components(self) -> None:
        self.assertNotEqual(
            filename_safe.encode_path_components(["a/b"]),
            filename_safe.encode_path_components(["a", "b"]),
        )

    def test_windows_32bit_volume_serial_match(self) -> None:
        self.assertTrue(
            filename_safe.is_same_windows_file(0x1234_ABCD_0000_0001, 99, 0x0000_0001, 99, windows=True)
        )
        self.assertFalse(
            filename_safe.is_same_windows_file(0x1234_ABCD_0000_0001, 0, 0x0000_0001, 0, windows=True)
        )


class PanEngineDetailsTests(unittest.TestCase):
    def test_offline_vs_single_node_timeout(self) -> None:
        self.assertTrue(pan_engine.is_offline_error("connectex: error 10051 network unreachable"))
        self.assertTrue(pan_engine.is_offline_error("WSA error 10065 host unreachable"))
        self.assertFalse(pan_engine.is_offline_error("HTTP 503 service unavailable"))
        self.assertFalse(pan_engine.is_offline_error("proxyconnect tcp: dial timeout"))

    def test_http_412_and_quark_ok_and_telegram_rpcs(self) -> None:
        self.assertIn("412", pan_engine.friendly_transfer_error("HTTP 412 precondition failed", provider="quark"))
        self.assertTrue(pan_engine.quark_ok(200, 0))
        self.assertFalse(pan_engine.quark_ok(502, 0))
        self.assertFalse(pan_engine.quark_ok(200, 31001))
        self.assertIn("私有频道", pan_engine.friendly_transfer_error("CHANNEL_PRIVATE", provider="telegram"))
        self.assertIn("其他设备", pan_engine.friendly_transfer_error("SESSION_REVOKED", provider="telegram"))
        self.assertIn("邀请链接", pan_engine.friendly_transfer_error("INVITE_HASH_EXPIRED", provider="telegram"))
        self.assertIn("文件引用", pan_engine.friendly_transfer_error("FILE_REFERENCE_EXPIRED", provider="telegram"))


class WorkerWiringAndRetryTests(unittest.TestCase):
    def test_retry_and_file_access_backoff(self) -> None:
        self.assertEqual([worker._retry_sleep(i) for i in range(6)], [1, 2, 4, 8, 10, 10])
        self.assertEqual([worker._file_access_sleep(i) for i in range(6)], [0.3, 0.7, 1.5, 3.0, 5.0, 5.0])

    def test_quiet_logger_ignores_frag_and_stream_resumes(self) -> None:
        retries = []
        logger = worker.QuietLogger(stream_ids=("137", "140"), on_retry=lambda a, b: retries.append((a, b)))
        logger.debug("[download] video.mp4.part-Frag12 has already been downloaded")
        self.assertFalse(logger.already_downloaded)
        self.assertEqual(logger.fragment_resumes, 1)
        logger.debug("[download] clip.f137.mp4 has already been downloaded")
        self.assertFalse(logger.already_downloaded)
        logger.debug("[download] Retrying fragment 3 (2/5)")
        self.assertEqual(retries, [(2, 5)])
        logger.debug("[download] clip.mp4 has already been downloaded")
        self.assertTrue(logger.already_downloaded)

    def test_worker_operations_check_login_and_tv_and_core_status(self) -> None:
        frames = []
        with mock.patch.object(worker, "send", side_effect=lambda kind, **kw: frames.append((kind, kw))):
            worker.run({
                "operation": "check_login",
                "url": "https://www.bilibili.com/video/BV1xx411c7mD/",
                "cookies": [],
                "saved": True,
            })
            self.assertEqual(frames[-1][0], "result")
            self.assertEqual(frames[-1][1]["state"], "bad")

            with tempfile.TemporaryDirectory() as tmp:
                worker.run({"operation": "bili_tv_status", "store_dir": tmp})
                self.assertEqual(frames[-1][0], "result")
                self.assertFalse(frames[-1][1]["logged_in"])

                worker.run({"operation": "core_update_status", "data_dir": tmp})
                self.assertEqual(frames[-1][0], "result")
                self.assertFalse(frames[-1][1]["verified"])

    def test_subtitle_download_reexports_helpers(self) -> None:
        info = {"subtitles": {"zh-Hant": [{}], "zh-CN": [{}], "en": [{}]}, "language": "en"}
        human, auto = subtitle_download.pick_preferred_tracks(info, mode="zh_orig")
        self.assertEqual(human, ["zh-CN", "en"])
        self.assertEqual(auto, [])


if __name__ == "__main__":
    unittest.main()
