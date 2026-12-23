"""Offline contract tests for ``link_downloader.failure_help.failure_help()``.

Only the pure helper is covered: no Qt, no network, no clipboard, no real
task queue or download directory. Run this module alone:

    .venv/Scripts/python.exe -m unittest discover -s tests -p "test_failure_help.py" -v

Pinned behaviour:

- ``failure_help(task) -> (hint, details)``; both parts are ``str``.
- A non-``dict`` task, or a dict whose ``status`` is not ``"failed"``, gives
  ``("", "")``.
- ``hint`` is one static sentence picked by keyword: 目录 for disk space,
  登录 for login/HTTP 401, 稍后 for HTTP 429/rate limit, 网络 for timeouts,
  and a generic retry sentence for an unknown or non-text error.
- ``details`` is composed only of whitelisted labels ("任务类型" + task kind,
  "状态 失败", "可能原因" + a fixed category). It never echoes the error text,
  a URL, a path, a file name, an id, a token, the provider value or a raw
  operation name.
"""
import re
import unittest

from link_downloader.failure_help import failure_help

GENERIC_HINT = "请确认资源仍可访问，再重试。"
ASCII = re.compile(r"[A-Za-z0-9]")
LEAKS = ("http", "://", "token", "secret", ".mp4", "C:", "D:", "/", "\\",
         "provider", "operation", "error", "xyzzy", "9931", "abc123")


def failed(error=None, provider="video", operation="download", **extra):
    payload = {
        "status": "failed",
        "provider": provider,
        "operation": operation,
        "error": error,
    }
    payload.update(extra)
    return payload


def failed_pan(error=None):
    return {"status": "failed", "provider": "pan123", "error": error}


class FailureHelpCase(unittest.TestCase):
    def assertCleanDetails(self, details):
        """``details`` is labels only: no ASCII, no separators, no secrets."""
        self.assertIsNone(ASCII.search(details), details)
        for needle in ("\n", "\t") + LEAKS:
            self.assertNotIn(needle, details)


class EmptyResultTests(unittest.TestCase):
    def test_non_failed_or_invalid_task_gives_empty_pair(self):
        for value in (None, "", "failed", 0, 3.5, [], (), {},
                      {"status": "done"},
                      {"status": "running", "error": "timeout"},
                      {"error": "timeout"}):
            with self.subTest(value=value):
                self.assertEqual(failure_help(value), ("", ""))


class ShapeTests(unittest.TestCase):
    def test_both_parts_are_non_empty_strings(self):
        for value in (failed("timeout"), failed(), failed_pan("HTTP 401"),
                      {"status": "failed", "error": "boom"}):
            with self.subTest(value=value):
                result = failure_help(value)
                self.assertIsInstance(result, tuple)
                self.assertEqual(len(result), 2)
                for part in result:
                    self.assertIsInstance(part, str)
                    self.assertTrue(part.strip())


class KnownHintTests(FailureHelpCase):
    CASES = (
        ("磁盘空间不足，剩余 0 字节", "目录", "存储空间"),
        ("No space left on device (ENOSPC)", "目录", "存储空间"),
        ("登录过期，请重新登录", "登录", "登录或权限"),
        ("HTTP 401 Unauthorized", "登录", "登录或权限"),
        ("HTTP 429 Too Many Requests", "稍后", "请求受限"),
        ("请求过于频繁", "稍后", "请求受限"),
        ("连接超时，请重试", "网络", "网络连接"),
        ("read TIMEOUT while fetching", "网络", "网络连接"),
    )

    def test_known_errors_pick_their_hint_for_video_and_pan(self):
        for error, hint_word, category in self.CASES:
            for value in (failed(error), failed_pan(error)):
                with self.subTest(error=error, provider=value["provider"]):
                    hint, details = failure_help(value)
                    self.assertIn(hint_word, hint)
                    self.assertIn(category, details)
                    self.assertNotIn("未分类", details)
                    self.assertCleanDetails(details)


class KindTests(FailureHelpCase):
    def test_video_operation_labels(self):
        labels = {
            "download": "视频",
            "download_audio": "音频",
            "download_clip": "片段",
            "download_cover": "封面",
            "download_subtitle": "字幕",
            "download_danmaku": "弹幕",
            "download_web_media": "网页媒体",
        }
        for operation, label in labels.items():
            with self.subTest(operation=operation):
                _, details = failure_help(failed("timeout", operation=operation))
                self.assertIn("任务类型 本地 · " + label, details)
                self.assertCleanDetails(details)

    def test_unknown_or_non_text_operation_falls_back_to_media(self):
        for operation in ("download_xyzzy", 123, None):
            with self.subTest(operation=operation):
                _, details = failure_help(failed("timeout", operation=operation))
                self.assertIn("本地 · 媒体", details)
                self.assertNotIn("xyzzy", details)
                self.assertCleanDetails(details)

    def test_pan_source_uses_generic_kind(self):
        for provider in ("pan123", "mega", None, "unknown_xyzzy"):
            with self.subTest(provider=provider):
                _, details = failure_help(failed("timeout", provider=provider))
                self.assertIn("网盘", details)
                self.assertNotIn("pan123", details)
                self.assertNotIn("xyzzy", details)
                self.assertCleanDetails(details)


class LeakTests(FailureHelpCase):
    UNTRUSTED = (
        "boom https://example.invalid/v/secret_name.mp4?token=abc123 "
        "saved to D:/Users/vip/Downloads/secret_name.mp4 "
        "id=BV1xx411c7mD provider=pan_mega operation=download_xyzzy code=XYZ-9931"
    )

    def test_unknown_error_leaks_nothing(self):
        hint, details = failure_help(failed(
            self.UNTRUSTED, provider="pan_mega", operation="download_xyzzy"))
        self.assertEqual(hint, GENERIC_HINT)
        self.assertIn("网盘", details)
        self.assertIn("未分类", details)
        self.assertCleanDetails(details)

    def test_known_error_with_url_still_leaks_nothing(self):
        error = "HTTP 429 https://example.invalid/api?id=abc123 token=zzz secret_name.mp4"
        for value in (failed(error), failed_pan(error)):
            with self.subTest(provider=value["provider"]):
                hint, details = failure_help(value)
                self.assertIn("稍后", hint)
                self.assertCleanDetails(details)

    def test_details_shape_is_labels_only(self):
        _, details = failure_help(failed("磁盘空间不足"))
        self.assertTrue(details.startswith("任务类型 本地 · 视频"), details)
        self.assertIn("状态", details)
        self.assertIn("失败", details)
        self.assertIn("可能原因", details)
        self.assertCleanDetails(details)


class ErrorPayloadTests(FailureHelpCase):
    def test_dict_error_uses_its_message(self):
        hint, details = failure_help({
            "status": "failed",
            "provider": "video",
            "operation": "download",
            "error": {"message": "timed out", "url": "https://example.invalid/secret_name.mp4"},
        })
        self.assertIn("网络", hint)
        self.assertCleanDetails(details)

    def test_missing_or_non_text_error_is_generic(self):
        for error in (None, "", 123, 4.2, b"timeout", [], {},
                      {"code": 401}, {"message": None}):
            with self.subTest(error=error):
                hint, details = failure_help(failed(error))
                self.assertEqual(hint, GENERIC_HINT)
                self.assertIn("未分类", details)
                self.assertCleanDetails(details)

    def test_long_error_is_truncated_without_crash(self):
        hint, details = failure_help(failed("超时" * 40000))
        self.assertIn("网络", hint)
        self.assertCleanDetails(details)


if __name__ == "__main__":
    unittest.main()
