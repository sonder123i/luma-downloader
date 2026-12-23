"""P4 checks: Fixture Schema, Privacy (Z4), and WCAG Luminance/Contrast Math."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ui_next_poc.fixture_loader import (
    FIXTURES_DIR,
    FixtureValidationError,
    list_builtin_fixtures,
    load_fixture_by_id,
    validate_fixture_dict,
)
from ui_next_poc.theme_tokens import blend_srgb, contrast_ratio, enforce_ambient_palette, relative_luminance


class TestFixturesAndTokens(unittest.TestCase):
    def test_all_builtin_fixtures_valid(self) -> None:
        listed = list_builtin_fixtures()
        ids = {item["id"] for item in listed}
        expected = {
            "bili-parts",
            "youtube-playlist",
            "pan-quark",
            "pan-baidu",
            "pan-pan123",
            "mega",
            "queue-failed-retry",
            "queue-verified",
        }
        self.assertTrue(expected.issubset(ids), f"Missing fixtures: {expected - ids}")
        for fid in expected:
            data = load_fixture_by_id(fid)
            self.assertEqual(data["schemaVersion"], 1)
            self.assertEqual(data["fixtureId"], fid)

    def test_schema_rejects_bad_inputs(self) -> None:
        base = load_fixture_by_id("bili-parts")

        bad_key = copy.deepcopy(base)
        bad_key["unexpectedKey"] = True
        with self.assertRaises(FixtureValidationError):
            validate_fixture_dict(bad_key)

        bad_ver = copy.deepcopy(base)
        bad_ver["schemaVersion"] = 2
        with self.assertRaises(FixtureValidationError):
            validate_fixture_dict(bad_ver)

        bad_url = copy.deepcopy(base)
        bad_url["entries"][0]["displayHost"] = "https://example.invalid/video"
        with self.assertRaises(FixtureValidationError):
            validate_fixture_dict(bad_url)

        dup_sub = copy.deepcopy(base)
        dup_sub["entries"][0]["subItems"].append(copy.deepcopy(dup_sub["entries"][0]["subItems"][0]))
        with self.assertRaises(FixtureValidationError):
            validate_fixture_dict(dup_sub)

        bad_patch = copy.deepcopy(load_fixture_by_id("youtube-playlist"))
        bad_patch["timeline"][0]["patch"]["taskKey"] = "hacked"
        with self.assertRaises(FixtureValidationError):
            validate_fixture_dict(bad_patch)

    def test_wcag_ambient_luminance_clamp_and_matte_contrast(self) -> None:
        # Stress test extreme bright neon covers (pink, orange, pure white)
        for sample_hex in ("#FFFFFF", "#FF6B9D", "#FF8C3C", "#7A3B99", "#38BDF8"):
            pal = enforce_ambient_palette({"dominant": sample_hex, "secondary": sample_hex, "source": "cover"})
            self.assertLessEqual(relative_luminance(pal["dominant"]), 0.095)
            self.assertTrue(pal["contrastPassed"], f"Contrast failed for {sample_hex}: {pal}")
            self.assertGreaterEqual(contrast_ratio("#F5F7FA", pal["dominant"]), 6.4)
            self.assertGreaterEqual(contrast_ratio("#C4CCDC", pal["dominant"]), 4.5)

            # L2 matte composite guarantees > 9.8:1
            matte_bg = blend_srgb("#121826", 0.88, pal["dominant"])
            self.assertGreaterEqual(contrast_ratio("#F5F7FA", matte_bg), 12.0)
            self.assertGreaterEqual(contrast_ratio("#C4CCDC", matte_bg), 9.8)


if __name__ == "__main__":
    unittest.main()
