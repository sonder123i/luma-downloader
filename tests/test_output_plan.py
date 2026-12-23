"""Offline contract tests for ``link_downloader.output_plan``.

This file is the executable contract for ``render_stem()`` and ``plan_path()``.
Nothing here touches the network, accounts, the clipboard, Qt, or a real
download directory: every path lives under a temporary directory and
``disk_usage`` is mocked. Run it alone, never as part of a full suite:

    python -m unittest discover -s tests -p "test_output_plan.py" -v

Pinned choices where the brief leaves room:

``render_stem(template, fields, directory) -> str``
- Placeholders are ``{name}`` with ``name`` limited to
  ``title`` / ``author`` / ``collection`` / ``index``.
- Missing, ``None``, blank or whitespace-only values become ``未命名``.
- A non-empty template without placeholders is returned as literal text.
- Unknown names, attribute/index/format syntax (``{title.upper}``,
  ``{title[0]}``, ``{title!r}``, ``{title:>10}``), unbalanced braces, an empty
  or whitespace-only template, a literal path separator, or a drive letter in
  the template raise ``ValueError``.
- Illegal characters in *field values* are replaced one-for-one with ``_``;
  trailing spaces and dots are trimmed; Windows reserved device names get a
  ``_`` prefix; the result is capped at 120 code points on a character
  boundary.
- The return value is a single path component, never joined with ``directory``.

``plan_path(directory, stem, extension, conflict="rename", required_bytes=None)``
- ``extension`` already carries its dot; the result is
  ``directory / (stem + extension)``.
- ``conflict="rename"`` appends `` (1)``, `` (2)``, ... before the extension
  until the name is free; ``conflict="skip"`` returns ``None`` when the name
  exists.
- Empty or escaping stems, unknown conflict policies and negative
  ``required_bytes`` raise ``ValueError``.
- Known ``required_bytes`` larger than the mocked free space raises ``OSError``;
  ``None`` skips the free-space check.
"""
import tempfile
import unittest
from collections import namedtuple
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from link_downloader.output_plan import plan_path, render_stem

RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{number}" for prefix in ("COM", "LPT") for number in range(1, 10)
}
ILLEGAL = set('<>:"/\\|?*')
Usage = namedtuple("Usage", "total used free")


def is_reserved(stem):
    return stem.split(".")[0].upper() in RESERVED


class TemporaryDirectoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def make_files(self, *names):
        for name in names:
            (self.root / name).write_bytes(b"x")

    def mock_usage(self, free):
        """Patch every plausible import style of ``disk_usage``."""
        usage = Usage(total=free + 1024, used=1024, free=free)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("shutil.disk_usage", return_value=usage))
        if hasattr(__import__("link_downloader.output_plan", fromlist=["x"]), "disk_usage"):
            stack.enter_context(
                patch("link_downloader.output_plan.disk_usage", return_value=usage)
            )
        return usage



class RenderStemTest(TemporaryDirectoryTest):
    def render(self, template, **fields):
        return render_stem(template, fields, self.root)

    def test_all_fields_in_order(self):
        stem = self.render(
            "{author} - {title}", title="标题", author="作者", collection="合集", index=9
        )
        self.assertEqual(stem, "作者 - 标题")
        stem = self.render(
            "{collection} - {index} - {title}", title="视频", collection="合集", index=7
        )
        self.assertEqual(stem, "合集 - 7 - 视频")

    def test_literal_template_is_kept(self):
        self.assertEqual(self.render("固定名称"), "固定名称")

    def test_zero_index_is_not_missing(self):
        self.assertEqual(self.render("{index}", index=0), "0")
        self.assertEqual(self.render("{index}", index="03"), "03")

    def test_missing_values_become_unnamed(self):
        for fields in ({}, {"title": ""}, {"title": "   "}, {"title": None}):
            with self.subTest(fields=fields):
                self.assertEqual(render_stem("{title}", fields, self.root), "未命名")
        self.assertEqual(
            render_stem("{author} - {title}", {"author": "作者"}, self.root),
            "作者 - 未命名",
        )

    def test_unknown_field_is_rejected(self):
        for template in ("{subtitle}", "{Title}", "{ unknown }", "{0}", "{}"):
            with self.subTest(template=template):
                with self.assertRaises(ValueError):
                    render_stem(template, {"title": "t", "subtitle": "s"}, self.root)

    def test_empty_template_is_rejected(self):
        for template in ("", "   ", "\t\n"):
            with self.subTest(template=template):
                with self.assertRaises(ValueError):
                    render_stem(template, {"title": "t"}, self.root)

    def test_path_separators_in_template_are_rejected(self):
        for template in ("a/{title}", "a\\{title}", "{title}/b", "dir\\{title}"):
            with self.subTest(template=template):
                with self.assertRaises(ValueError):
                    render_stem(template, {"title": "t"}, self.root)

    def test_drive_letter_in_template_is_rejected(self):
        for template in ("C:", "C: {title}", "D:\\{title}", "c:/{title}"):
            with self.subTest(template=template):
                with self.assertRaises(ValueError):
                    render_stem(template, {"title": "t"}, self.root)

    def test_attribute_index_and_format_access_are_rejected(self):
        for template in (
            "{title.upper}",
            "{title.__class__}",
            "{title[0]}",
            "{title!r}",
            "{title:>10}",
            "{title:{width}}",
        ):
            with self.subTest(template=template):
                with self.assertRaises(ValueError):
                    render_stem(template, {"title": "标题"}, self.root)

    def test_malformed_braces_are_rejected(self):
        for template in ("{title", "title}", "{{title}}", "{ti{tle}}", "{title}}"):
            with self.subTest(template=template):
                with self.assertRaises(ValueError):
                    render_stem(template, {"title": "t"}, self.root)

    def test_illegal_characters_in_values_are_replaced(self):
        stem = self.render("{title}", title='a<b>c:d"e/f\\g|h?i*j')
        self.assertEqual(stem, "a_b_c_d_e_f_g_h_i_j")
        self.assertFalse(ILLEGAL & set(stem))
        stem = self.render("{title}", title="a\x00b\x1fc")
        self.assertEqual(stem, "a_b_c")
        self.assertFalse({c for c in stem if ord(c) < 32})

    def test_trailing_spaces_and_dots_are_trimmed(self):
        self.assertEqual(self.render("{title}", title="标题..."), "标题")
        self.assertEqual(self.render("{title}", title="标题 . . "), "标题")
        self.assertEqual(self.render("{title}", title="..."), "未命名")
        self.assertEqual(self.render("{title}.", title="标题"), "标题")

    def test_reserved_names_are_made_safe(self):
        for name in ("CON", "con", "NUL", "COM1", "LPT9", "CON.txt"):
            with self.subTest(name=name):
                stem = self.render("{title}", title=name)
                self.assertFalse(is_reserved(stem))
                self.assertIn(name.split(".")[0].upper(), stem.upper())
                self.assertNotEqual(stem.upper(), name.upper())

    def test_long_chinese_is_capped_without_mangling(self):
        stem = self.render("{title}", title="中" * 300)
        self.assertTrue(stem)
        self.assertLessEqual(len(stem), 120)
        self.assertTrue(stem.startswith("中"))
        self.assertNotIn("\ufffd", stem)
        stem.encode("utf-8")

    def test_long_emoji_is_capped_without_broken_surrogates(self):
        stem = self.render("{title}", title="\U0001f600" * 300)
        self.assertTrue(stem)
        self.assertLessEqual(len(stem), 120)
        self.assertTrue(stem.startswith("\U0001f600"))
        self.assertFalse(any(0xD800 <= ord(c) <= 0xDFFF for c in stem))
        stem.encode("utf-8")

    def test_directory_is_not_part_of_the_stem(self):
        stem = self.render("{title}", title="子目录/标题")
        self.assertEqual(Path(stem).name, stem)
        self.assertNotIn(str(self.root), stem)
        self.assertNotIn("/", stem)
        self.assertNotIn("\\", stem)


class PlanPathTest(TemporaryDirectoryTest):
    def plan(self, stem="标题", extension=".mp4", conflict="rename", required_bytes=None):
        return plan_path(self.root, stem, extension, conflict=conflict, required_bytes=required_bytes)

    def test_basic_plan(self):
        result = self.plan()
        self.assertIsInstance(result, Path)
        self.assertEqual(result, self.root / "标题.mp4")
        self.assertEqual(result.parent, self.root)
        self.assertEqual(result.suffix, ".mp4")
        self.assertFalse(result.exists())

    def test_extension_is_appended_verbatim(self):
        result = self.plan(stem="片段", extension=".info.json")
        self.assertEqual(result.name, "片段.info.json")

    def test_rename_adds_numbered_suffix(self):
        self.make_files("标题.mp4")
        self.assertEqual(self.plan().name, "标题 (1).mp4")
        self.make_files("标题 (1).mp4")
        self.assertEqual(self.plan().name, "标题 (2).mp4")
        self.make_files("标题 (2).mp4")
        self.assertEqual(self.plan().name, "标题 (3).mp4")

    def test_rename_without_collision_is_unchanged(self):
        self.make_files("别的文件.mp4")
        self.assertEqual(self.plan().name, "标题.mp4")

    def test_skip_returns_none_for_existing_name(self):
        self.make_files("标题.mp4")
        self.assertIsNone(self.plan(conflict="skip"))

    def test_skip_returns_path_for_free_name(self):
        self.assertEqual(self.plan(conflict="skip"), self.root / "标题.mp4")

    def test_unknown_conflict_policy_is_rejected(self):
        for conflict in ("prompt", "", "RENAME", "ask"):
            with self.subTest(conflict=conflict):
                with self.assertRaises(ValueError):
                    self.plan(conflict=conflict)

    def test_escaping_stems_are_rejected(self):
        for stem in ("../outside", "sub/inside", "sub\\inside", "..", ".", "C:\\outside", "C:relative"):
            with self.subTest(stem=stem):
                with self.assertRaises(ValueError):
                    self.plan(stem=stem)

    def test_empty_stem_is_rejected(self):
        for stem in ("", "   "):
            with self.subTest(stem=stem):
                with self.assertRaises(ValueError):
                    self.plan(stem=stem)

    def test_negative_required_bytes_is_rejected(self):
        for size in (-1, -1024):
            with self.subTest(size=size):
                with self.assertRaises(ValueError):
                    self.plan(required_bytes=size)

    def test_sufficient_space_is_allowed(self):
        self.mock_usage(free=500)
        self.assertEqual(self.plan(required_bytes=500), self.root / "标题.mp4")
        self.assertEqual(self.plan(required_bytes=0), self.root / "标题.mp4")

    def test_insufficient_space_raises_oserror(self):
        self.mock_usage(free=500)
        with self.assertRaises(OSError):
            self.plan(required_bytes=501)

    def test_unknown_size_ignores_reported_free_space(self):
        self.mock_usage(free=0)
        self.assertEqual(self.plan(required_bytes=None), self.root / "标题.mp4")


if __name__ == "__main__":
    unittest.main()
