"""Pure model checks for output options: no Qt, no disk, no network."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from link_downloader.ui.output_options_model import (  # noqa: E402
    CONFLICT_RENAME,
    CONFLICT_SKIP,
    EXTRA_KEYS,
    PRIMARY_KEYS,
    TEMPLATES,
    OutputChoice,
    OutputPreview,
    Resource,
    available_keys,
    display_size,
    empty_choice,
    first_available,
    normalize_choice,
    space_warning,
    unavailable,
)


def res(key, reason=""):
    return Resource(key, key, reason)


ALL = tuple(res(key) for key in PRIMARY_KEYS)


class FrozenDataclassTests(unittest.TestCase):
    def test_resource_is_frozen_and_fields_in_order(self):
        r = Resource("video", "完整视频", "")
        self.assertEqual((r.key, r.label, r.reason), ("video", "完整视频", ""))
        with self.assertRaises(Exception):
            r.key = "audio"

    def test_choice_is_frozen_and_fields_in_order(self):
        c = OutputChoice("video", ("cover",), "{title}", "rename")
        self.assertEqual(c.primary, "video")
        self.assertEqual(c.extras, ("cover",))
        self.assertEqual(c.template, "{title}")
        self.assertEqual(c.conflict, "rename")
        self.assertIsInstance(c.extras, tuple)
        with self.assertRaises(Exception):
            c.primary = "audio"

    def test_preview_is_frozen_and_names_is_tuple(self):
        p = OutputPreview("d", ["a", "b"], 2, None, None)
        self.assertIsInstance(p.names, tuple)
        self.assertEqual(p.names, ("a", "b"))
        with self.assertRaises(Exception):
            p.count = 3

    def test_preview_defaults(self):
        p = OutputPreview("d", (), 0, 0, 0)
        self.assertEqual((p.warning, p.error), ("", ""))

    def test_choice_extras_accepts_tuple_only_via_constructor_order(self):
        # The dataclass itself does not coerce; the normaliser does (checked below).
        c = OutputChoice("video", ("cover", "danmaku"), "{title}", "rename")
        self.assertEqual(len(c.extras), 2)


class AvailabilityTests(unittest.TestCase):
    def test_available_keys_fixed_order(self):
        self.assertEqual(available_keys(reversed(ALL)), PRIMARY_KEYS)

    def test_reason_disables(self):
        resources = [res("video"), res("audio", "需要会员")]
        self.assertEqual(available_keys(resources), ("video",))
        self.assertEqual(unavailable(resources)[0].reason, "需要会员")

    def test_unknown_key_not_available(self):
        resources = [res("unknown")]
        self.assertEqual(available_keys(resources), ())
        self.assertEqual(first_available(resources), "")

    def test_all_disabled_first_available_empty(self):
        resources = [res(key, "不可用") for key in PRIMARY_KEYS]
        self.assertEqual(first_available(resources), "")

    def test_single_resource(self):
        self.assertEqual(first_available([res("audio")]), "audio")

    def test_empty_choice_uses_first_available(self):
        c = empty_choice([res("audio"), res("video")])
        self.assertEqual(c.primary, "video")
        self.assertEqual(c.extras, ())
        self.assertEqual(c.conflict, CONFLICT_RENAME)
        self.assertEqual(c.template, TEMPLATES[0][0])


class NormalizeChoiceTests(unittest.TestCase):
    def test_all_available_keeps_primary(self):
        c = normalize_choice(ALL, OutputChoice("audio", (), "{title}", CONFLICT_SKIP))
        self.assertEqual(c.primary, "audio")
        self.assertEqual(c.conflict, CONFLICT_SKIP)

    def test_unavailable_primary_falls_back(self):
        resources = [res("video"), res("audio", "无音频")]
        c = normalize_choice(resources, OutputChoice("audio", (), "", "rename"))
        self.assertEqual(c.primary, "video")

    def test_all_disabled_primary_empty(self):
        resources = [res(key, "无") for key in PRIMARY_KEYS]
        c = normalize_choice(resources, OutputChoice("video", ("cover",), "{title}", "rename"))
        self.assertEqual(c.primary, "")
        self.assertEqual(c.extras, ())

    def test_extras_fixed_order_and_dedup(self):
        c = normalize_choice(
            ALL,
            OutputChoice("video", ("danmaku", "cover", "cover", "subtitle"), "{title}", "rename"),
        )
        self.assertEqual(c.extras, EXTRA_KEYS)

    def test_extras_cleared_without_video(self):
        c = normalize_choice(
            ALL, OutputChoice("audio", ("cover", "danmaku"), "{title}", "rename")
        )
        self.assertEqual(c.extras, ())

    def test_disabled_extra_dropped(self):
        resources = [res("video"), res("cover", "无封面"), res("subtitle"), res("danmaku")]
        c = normalize_choice(
            resources,
            OutputChoice("video", ("cover", "subtitle", "danmaku"), "{title}", "rename"),
        )
        self.assertEqual(c.extras, ("subtitle", "danmaku"))

    def test_unknown_extra_dropped(self):
        c = normalize_choice(
            ALL, OutputChoice("video", ("cover", "track"), "{title}", "rename")
        )
        self.assertEqual(c.extras, ("cover",))

    def test_invalid_conflict_falls_back(self):
        c = normalize_choice(ALL, OutputChoice("video", (), "", "delete"))
        self.assertEqual(c.conflict, "rename")

    def test_template_forwarded_verbatim(self):
        template = "自定义 前缀 / \\ ? * {author} 后缀"
        c = normalize_choice(ALL, OutputChoice("video", (), template, "rename"))
        self.assertEqual(c.template, template)

    def test_empty_template_kept(self):
        c = normalize_choice(ALL, OutputChoice("video", (), "", "rename"))
        self.assertEqual(c.template, "")

    def test_normalise_is_idempotent(self):
        once = normalize_choice(ALL, OutputChoice("video", ("danmaku", "cover"), "", "x"))
        self.assertEqual(normalize_choice(ALL, once), once)


class DisplayAndWarningTests(unittest.TestCase):
    def test_unknown_not_zero(self):
        self.assertEqual(display_size(None), "未知")
        self.assertEqual(display_size(0), "0 B")
        self.assertEqual(display_size(-1), "未知")
        self.assertEqual(display_size(True), "未知")

    def test_sizes(self):
        self.assertEqual(display_size(1023), "1023 B")
        self.assertTrue(display_size(2048).endswith("KB"))
        self.assertTrue(display_size(5 * 1024 * 1024).endswith("MB"))

    def test_space_warning(self):
        preview = OutputPreview("d", (), 1, 1000, 500)
        self.assertEqual(space_warning(preview), "可用空间不足，请更换目录")

    def test_no_warning_when_unknown(self):
        self.assertEqual(space_warning(OutputPreview("d", (), 1, 1000, None)), "")
        self.assertEqual(space_warning(OutputPreview("d", (), 1, None, 0)), "")

    def test_core_message_takes_precedence(self):
        preview = OutputPreview("d", (), 1, 1000, 500, warning="核心警告")
        self.assertEqual(space_warning(preview), "")

    def test_zero_free_not_insufficient_for_zero_required(self):
        self.assertEqual(space_warning(OutputPreview("d", (), 1, 0, 0)), "")


if __name__ == "__main__":
    unittest.main()
