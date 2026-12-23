"""Offline acceptance tests for mixed link input (spec A1-A5)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from link_downloader.link_input import (  # noqa: E402
    InputIssue,
    LinkCandidate,
    parse_links,
)


MIXED_FIXTURE = "\n".join([
    "https://www.bilibili.com/video/BV1Fixture/?p=2",
    "百度网盘：https://pan.baidu.com/s/1Fixture?pwd=Ab12，提取码：Ab12",
    "https://pan.baidu.com/s/1Fixture",
    "这一行没有链接",
    "夸克网盘：https://pan.quark.cn/s/fixture",
    "提取码: Qk34",
])


class MixedInputTests(unittest.TestCase):
    def test_a1_single_video_and_empty_input(self):
        result = parse_links(
            "https://www.bilibili.com/video/BV1Fixture/?p=2"
        )
        self.assertEqual(len(result), 1)
        candidate = result[0]
        self.assertIsInstance(candidate, LinkCandidate)
        self.assertEqual((candidate.line, candidate.source), (1, "video"))
        self.assertTrue(candidate.url.endswith("?p=2"), "query must be preserved")
        self.assertIsNone(candidate.password)

        self.assertEqual(parse_links(""), ())
        self.assertEqual(parse_links(" \t\r\n\u3000\n\n"), ())

    def test_a2_mixed_fixture(self):
        result = parse_links(MIXED_FIXTURE)
        self.assertEqual(len(result), 4)
        self.assertEqual([item.line for item in result], [1, 2, 4, 5])

        video, baidu, missing, quark = result
        self.assertIsInstance(video, LinkCandidate)
        self.assertEqual(video.source, "video")

        self.assertIsInstance(baidu, LinkCandidate)
        self.assertEqual(baidu.source, "baidu")
        self.assertTrue(
            baidu.url == "https://pan.baidu.com/s/1Fixture",
            "pwd must be removed from the candidate url",
        )
        self.assertTrue(baidu.password == "Ab12", "inline password was not kept")
        self.assertNotIn("Ab12", repr(baidu), "password must stay out of repr")

        self.assertIsInstance(missing, InputIssue)
        self.assertEqual(missing.code, "no_url")

        self.assertIsInstance(quark, LinkCandidate)
        self.assertEqual(quark.source, "quark")
        self.assertTrue(
            quark.password == "Qk34", "password from the next line was not kept"
        )

    def test_a3_two_links_on_one_line(self):
        line = (
            "https://pan.baidu.com/s/fixtureOne 提取码: Aa11 "
            "https://pan.quark.cn/s/fixtureTwo 访问码：Bb22"
        )
        result = parse_links(line)
        self.assertEqual(len(result), 2)
        first, second = result
        self.assertEqual((first.line, first.source), (1, "baidu"))
        self.assertTrue(first.password == "Aa11", "first password was misplaced")
        self.assertEqual((second.line, second.source), (1, "quark"))
        self.assertTrue(second.password == "Bb22", "second password was misplaced")

    def test_a3_single_password_line_after_two_links(self):
        text = "\n".join([
            "https://pan.baidu.com/s/fixtureOne https://pan.quark.cn/s/fixtureTwo",
            "提取码: Cc33",
        ])
        result = parse_links(text)
        self.assertEqual(len(result), 3)
        self.assertTrue(all(isinstance(item, LinkCandidate) for item in result[:2]))
        self.assertTrue(result[0].password is None, "ambiguous password must be ignored")
        self.assertTrue(result[1].password is None, "ambiguous password must be ignored")
        self.assertIsInstance(result[2], InputIssue)
        self.assertEqual((result[2].line, result[2].code), (2, "no_url"))

    def test_a4_merge_and_conflict(self):
        merged = parse_links("\n".join([
            "https://pan.baidu.com/s/1Fixture",
            "https://pan.baidu.com/s/1Fixture?pwd=Ab12",
        ]))
        self.assertEqual(len(merged), 1)
        self.assertIsInstance(merged[0], LinkCandidate)
        self.assertEqual(merged[0].line, 1)
        self.assertTrue(
            merged[0].password == "Ab12", "later password was not inherited"
        )

        conflicted = parse_links("\n".join([
            "https://pan.baidu.com/s/1Fixture",
            "https://pan.baidu.com/s/1Fixture?pwd=Ab12",
            "https://pan.baidu.com/s/1Fixture 提取码：Zz99",
            "https://pan.quark.cn/s/fixture 提取码：Qk34",
        ]))
        self.assertEqual(len(conflicted), 2)
        issue, quark = conflicted
        self.assertIsInstance(issue, InputIssue)
        self.assertEqual((issue.line, issue.code), (1, "conflicting_password"))
        self.assertIn("确认", issue.message)
        self.assertNotIn("Ab12", issue.message)
        self.assertNotIn("Zz99", issue.message)
        self.assertIsInstance(quark, LinkCandidate)
        self.assertTrue(quark.password == "Qk34", "later source must still route")

    def test_a5_invalid_scheme_and_lookalike_hosts(self):
        line = (
            "https:// file:///C:/test "
            "https://www.bilibili.com/video/BV1Fixture/?p=2"
        )
        result = parse_links(line)
        self.assertEqual(len(result), 3)
        self.assertEqual([item.line for item in result], [1, 1, 1])
        self.assertIsInstance(result[0], InputIssue)
        self.assertEqual(result[0].code, "invalid_url")
        self.assertIsInstance(result[1], InputIssue)
        self.assertEqual(result[1].code, "unsupported_scheme")
        self.assertIsInstance(result[2], LinkCandidate)
        self.assertEqual(result[2].source, "video")

        lookalike = parse_links("https://pan.baidu.com.example.test/s/1Fixture")
        self.assertEqual(len(lookalike), 1)
        self.assertEqual(lookalike[0].source, "video")

        variants = parse_links(
            "https://www.bilibili.com/video/BV1Fixture/?p=1 "
            "https://www.bilibili.com/video/BV1Fixture/?p=2"
        )
        self.assertEqual(len(variants), 2)
        self.assertNotEqual(variants[0].url, variants[1].url)

    def test_duplicates_ignore_scheme_host_case_and_default_port(self):
        result = parse_links("\n".join([
            "https://PAN.BAIDU.COM:443/s/1Fixture",
            "https://pan.baidu.com/s/1Fixture",
        ]))
        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], LinkCandidate)
        self.assertEqual(result[0].line, 1)

    def test_percent_encoded_pwd_parameter(self):
        result = parse_links(
            "https://pan.quark.cn/s/fixture?pw%64=Ab12&x=%41&b=2#%46"
        )
        self.assertEqual(len(result), 1)
        candidate = result[0]
        self.assertIsInstance(candidate, LinkCandidate)
        self.assertTrue(
            candidate.url == "https://pan.quark.cn/s/fixture?x=%41&b=2#%46",
            "encoded pwd must be removed while other encoding is preserved",
        )
        self.assertTrue(candidate.password == "Ab12", "encoded pwd was not read")

        merged = parse_links("\n".join([
            "https://pan.baidu.com/s/1Fixture?%70wd=Ab12",
            "https://pan.baidu.com/s/1Fixture",
        ]))
        self.assertEqual(len(merged), 1)
        self.assertIsInstance(merged[0], LinkCandidate)
        self.assertTrue(merged[0].password == "Ab12", "encoded pwd did not merge")

        conflicted = parse_links("\n".join([
            "https://pan.baidu.com/s/1Fixture?pw%64=Ab12",
            "https://pan.baidu.com/s/1Fixture?pwd=Zz99",
        ]))
        self.assertEqual(len(conflicted), 1)
        self.assertIsInstance(conflicted[0], InputIssue)
        self.assertEqual(conflicted[0].code, "conflicting_password")

    def test_glued_pan_marker_is_a_url_boundary(self):
        result = parse_links("夸克分享：https://pan.quark.cn/s/fixture提取码：Qk34")
        self.assertEqual(len(result), 1)
        candidate = result[0]
        self.assertIsInstance(candidate, LinkCandidate)
        self.assertTrue(
            candidate.url == "https://pan.quark.cn/s/fixture",
            "glued marker must not stay in the candidate url",
        )
        self.assertTrue(candidate.password == "Qk34", "glued marker was not read")

        baidu = parse_links("https://pan.baidu.com/s/1Fixture访问码:Ab12")
        self.assertEqual(len(baidu), 1)
        self.assertTrue(
            baidu[0].url == "https://pan.baidu.com/s/1Fixture",
            "glued access-code marker must not stay in the url",
        )
        self.assertTrue(baidu[0].password == "Ab12", "access-code marker was not read")

        video = parse_links("https://www.bilibili.com/video/BV1Fixture提取码：Qk34")
        self.assertEqual(len(video), 1)
        self.assertIsInstance(video[0], LinkCandidate)
        self.assertEqual(video[0].source, "video")
        self.assertIsNone(video[0].password)

        no_colon = parse_links("https://pan.quark.cn/s/fixture提取码Qk34")
        self.assertEqual(len(no_colon), 1)
        self.assertIsInstance(no_colon[0], LinkCandidate)
        self.assertIsNone(no_colon[0].password)


if __name__ == "__main__":
    unittest.main()
