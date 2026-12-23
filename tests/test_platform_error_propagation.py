"""Regression: any PlatformError keeps its message in worker error frames."""
import io
import json
import sys
import unittest
from unittest import mock

from link_downloader import platform_errors, worker


class UnlistedPlatformError(platform_errors.PlatformError):
    pass


class PlatformErrorPropagationTest(unittest.TestCase):
    def test_unlisted_platform_error_is_not_replaced_by_generic_text(self):
        request = {"operation": "inspect", "url": "https://example.test/v"}
        err = UnlistedPlatformError("站点要求先完成验证，请按提示重试。")
        out = io.StringIO()
        with mock.patch.object(worker.sys, "stdin") as stdin, \
             mock.patch.object(worker, "run", side_effect=err):
            stdin.buffer.read.return_value = json.dumps(request).encode()
            with mock.patch("builtins.print") as printer:
                worker.main()
        frames = [json.loads(call.args[0]) for call in printer.call_args_list]
        final = [f for f in frames if f.get("kind") == "error"]
        self.assertEqual(len(final), 1, frames)
        self.assertEqual(final[0]["text"], str(err))
        self.assertEqual(final[0].get("diagnostic"), "verify")

    def test_xhs_login_required_sets_diagnostic_and_keeps_message(self):
        request = {"operation": "inspect_xiaohongshu_gallery", "url": "https://www.xiaohongshu.com/explore/6b000061000000002b012b79"}
        err = UnlistedPlatformError("该小红书笔记需要登录后才能查看。")
        with mock.patch.object(worker.sys, "stdin") as stdin, \
             mock.patch.object(worker, "run", side_effect=err):
            stdin.buffer.read.return_value = json.dumps(request).encode()
            with mock.patch("builtins.print") as printer:
                worker.main()
        frames = [json.loads(call.args[0]) for call in printer.call_args_list]
        final = [f for f in frames if f.get("kind") == "error"]
        self.assertEqual(len(final), 1, frames)
        self.assertEqual(final[0]["text"], "该小红书笔记需要登录后才能查看。")
        self.assertEqual(final[0].get("diagnostic"), "login_required")


if __name__ == "__main__":
    unittest.main()
